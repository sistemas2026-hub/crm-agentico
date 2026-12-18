# -*- coding: utf-8 -*-
"""Máquina de estados y transiciones operativas de OrdenTrabajo."""

from __future__ import annotations

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from campo.models import EventoTrabajo, OrdenTrabajo


class TransicionInvalidaError(ValidationError):
    """Excepción para saltos de estado no permitidos."""
    pass


class OrdenYaNoAsignadaError(Exception):
    """Quien marca la accion ya no esta asignado: la orden cambio de manos
    entre que se la leyo y que se la bloqueo (ver ejecutar_accion_operativa)."""


# Matriz de transiciones operativas válidas
#: Desde donde se puede DETENER un trabajo.
#:
#: Quedan afuera a proposito `completada_campo`, `cerrada` y `cancelada`: un
#: trabajo que ya se hizo no se puede "bloquear" -- lo que haya pasado despues es
#: otra cosa (una correccion, un reclamo) y tiene su propio camino. Bloquear algo
#: terminado dejaria una orden detenida que nadie va a destrabar porque no hay
#: nada que hacer.
SE_PUEDE_BLOQUEAR_DESDE = frozenset({
    OrdenTrabajo.ASIGNADA,
    OrdenTrabajo.EN_CAMINO,
    OrdenTrabajo.EN_SITIO,
    OrdenTrabajo.CORRECCION_REQUERIDA,
})

TRANSICIONES_PERMITIDAS = {
    OrdenTrabajo.ASIGNADA: {OrdenTrabajo.EN_CAMINO, OrdenTrabajo.EN_SITIO,
                            OrdenTrabajo.BLOQUEADA, OrdenTrabajo.CANCELADA},
    OrdenTrabajo.EN_CAMINO: {OrdenTrabajo.EN_SITIO, OrdenTrabajo.BLOQUEADA,
                             OrdenTrabajo.CANCELADA},
    OrdenTrabajo.EN_SITIO: {OrdenTrabajo.COMPLETADA_CAMPO, OrdenTrabajo.BLOQUEADA,
                            OrdenTrabajo.CANCELADA},
    # De un bloqueo se vuelve a donde se estaba, y ese estado lo guarda la fila
    # del bloqueo al abrirse (campo/bloqueos.py). Los cuatro estan declarados
    # porque se puede bloquear desde los cuatro; el servicio PROPONE el anterior y
    # esta maquina sigue siendo la que dice si ese retorno es legal.
    #
    # `cancelada` tambien: un trabajo que quedo trabado semanas se cancela sin
    # tener que destrabarlo primero.
    OrdenTrabajo.BLOQUEADA: {OrdenTrabajo.ASIGNADA,
                             OrdenTrabajo.EN_CAMINO,
                             OrdenTrabajo.EN_SITIO,
                             OrdenTrabajo.CORRECCION_REQUERIDA,
                             OrdenTrabajo.CANCELADA},
    # El unico camino de vuelta del ciclo. Antes 'completada_campo' solo podia
    # ir a 'cerrada': una ejecucion mal hecha no tenia forma de volver al
    # tecnico, asi que la unica salida era corregirla desde la oficina, que no
    # puede fabricar una foto ni repetir una medicion.
    OrdenTrabajo.COMPLETADA_CAMPO: {OrdenTrabajo.CERRADA,
                                    OrdenTrabajo.CORRECCION_REQUERIDA},
    OrdenTrabajo.CORRECCION_REQUERIDA: {OrdenTrabajo.EN_CAMINO,
                                        OrdenTrabajo.EN_SITIO,
                                        OrdenTrabajo.BLOQUEADA,
                                        OrdenTrabajo.CANCELADA},
    OrdenTrabajo.CERRADA: set(),
    OrdenTrabajo.CANCELADA: set(),
}

# La maquina de VALIDACION, que hasta hoy no existia: 'estado_validacion' tenia
# seis valores declarados y ningun codigo que los moviera, asi que toda orden
# completada quedaba en 'sin_evaluar' para siempre.
#
# Es una segunda maquina y no un campo mas de la primera porque responden
# preguntas distintas: la operativa dice DONDE ESTA el trabajo, esta dice SI
# ALGUIEN LO DIO POR BUENO. Un trabajo puede estar completado en campo y
# rechazado, y las dos cosas son ciertas a la vez.
#
# 'aprobable' queda declarado y sin uso a proposito: nadie lo escribia y no
# esta claro que significaba. Inventarle una semantica ahora seria peor que
# dejarlo quieto.
TRANSICIONES_VALIDACION = {
    OrdenTrabajo.SIN_EVALUAR: {OrdenTrabajo.PENDIENTE},
    OrdenTrabajo.PENDIENTE: {OrdenTrabajo.APROBADO,
                             OrdenTrabajo.REQUIERE_CORRECCION,
                             OrdenTrabajo.REQUIERE_REVISION},
    OrdenTrabajo.REQUIERE_CORRECCION: {OrdenTrabajo.PENDIENTE},
    OrdenTrabajo.REQUIERE_REVISION: {OrdenTrabajo.APROBADO,
                                     OrdenTrabajo.REQUIERE_CORRECCION},
    OrdenTrabajo.APROBADO: set(),
    OrdenTrabajo.APROBABLE: set(),
}

# Mapa de nombres de acciones intermedias permitidas en /acciones/
ACCIONES_OPERATIVAS = {
    "marcar_en_camino": OrdenTrabajo.EN_CAMINO,
    "marcar_llegada": OrdenTrabajo.EN_SITIO,
    "iniciar": OrdenTrabajo.EN_SITIO,
    "cancelar": OrdenTrabajo.CANCELADA,
}


@transaction.atomic
def ejecutar_accion_operativa(
    orden: OrdenTrabajo,
    accion: str,
    profile=None,
    metadatos: dict | None = None,
    exigir_asignado: bool = False,
) -> OrdenTrabajo:
    """
    Ejecuta una acción intermedia (/acciones/).
    IMPORTANTE: 'completar_campo' no pasa por acá; tiene su propio validador y endpoint.

    Con `exigir_asignado`, `profile` tiene que seguir asignado a la orden
    cuando se la bloquea; si no, `OrdenYaNoAsignadaError` y no se escribe nada.
    """
    if accion not in ACCIONES_OPERATIVAS:
        raise TransicionInvalidaError(
            f"Acción '{accion}' no permitida en este endpoint. Acciones válidas: {list(ACCIONES_OPERATIVAS.keys())}"
        )

    nuevo_estado = ACCIONES_OPERATIVAS[accion]
    #  SE RELEE BAJO BLOQUEO, Y SE VUELVE A PREGUNTAR DE QUIEN ES (23/10/2026,
    #  heredado de la fase 2.2 de SPEC/objetivos/supervisor-arma-la-jornada.md).
    #
    #  La vista comprueba la asignacion al LEER la orden, sin bloqueo. Si en ese
    #  momento `reparto.publicar` --que bloquea la orden y le cambia las manos--
    #  todavia no habia confirmado, el «en camino» se escribia despues sobre una
    #  orden que ya era de otra cuadrilla: el tecnico salia hacia un trabajo que
    #  no era suyo y la otra cuadrilla lo encontraba empezado. Ahora la accion
    #  espera a que publicar termine, relee, y si quien la marca ya no esta
    #  asignado no escribe nada.
    #
    #  Y la transicion se calcula sobre la fila releida, no sobre la que leyo la
    #  vista: con el estado viejo, un «en camino» que llega despues de un «en
    #  sitio» hacia retroceder la orden.
    fresca = OrdenTrabajo.objects.select_for_update().get(pk=orden.pk)
    if exigir_asignado and not fresca.asignaciones.filter(profile=profile).exists():
        raise OrdenYaNoAsignadaError(
            f"La orden {fresca.numero} ya no esta asignada a quien marca la accion.")
    fresca = _aplicar_transicion(
        orden=fresca,
        nuevo_estado=nuevo_estado,
        tipo_evento=f"accion_{accion}",
        profile=profile,
        metadatos=metadatos or {},
    )
    #  El objeto que llego queda igual que la fila: quien lo paso lo sigue
    #  usando (una prueba, o completar_campo despues de marcar la llegada).
    for campo in ("estado_operativo", "revision", "iniciada_en", "completada_campo_en",
                  "cerrada_en", "updated_at"):
        setattr(orden, campo, getattr(fresca, campo))
    return orden


@transaction.atomic
def completar_campo(
    orden: OrdenTrabajo,
    profile=None,
    metadatos: dict | None = None,
) -> OrdenTrabajo:
    """
    Finaliza el trabajo técnico en campo (transición a COMPLETADA_CAMPO).
    Invocada EXCLUSIVAMENTE tras verificar checklist y evidencias.
    """
    # El cable que faltaba. Completar el trabajo pasa la orden a PENDIENTE de
    # validacion; sin esto la orden quedaba completada y 'sin_evaluar' para
    # siempre, o sea invisible para cualquier bandeja de supervision.
    #
    # Vale igual para la primera presentacion (sin_evaluar -> pendiente) que
    # para una re-presentacion despues de una devolucion
    # (requiere_correccion -> pendiente): las dos estan en el mapa.
    metadatos = dict(metadatos or {})
    metadatos["vuelta"] = orden.vuelta
    orden = _aplicar_transicion(
        orden=orden,
        nuevo_estado=OrdenTrabajo.COMPLETADA_CAMPO,
        tipo_evento="trabajo_completado_campo",
        profile=profile,
        metadatos=metadatos,
        establecer_fecha_completada=True,
    )
    return _aplicar_validacion(
        orden=orden,
        nuevo_estado=OrdenTrabajo.PENDIENTE,
        tipo_evento="presentado_a_validacion",
        profile=profile,
        metadatos={"vuelta": orden.vuelta},
    )


@transaction.atomic
def aprobar(
    orden: OrdenTrabajo,
    profile=None,
    observacion: str = "",
) -> OrdenTrabajo:
    """
    El supervisor da el trabajo por bueno.

    NO toca 'estado_operativo': la orden sigue 'completada_campo', que es
    donde esta. Aprobar es un juicio sobre el trabajo, no un movimiento del
    trabajo -- mezclarlos haria imposible responder "cuantas completadas estan
    sin revisar".
    """
    return _aplicar_validacion(
        orden=orden,
        nuevo_estado=OrdenTrabajo.APROBADO,
        tipo_evento="validacion_aprobada",
        profile=profile,
        metadatos={"vuelta": orden.vuelta, "observacion": observacion},
    )


@transaction.atomic
def requerir_correccion(
    orden: OrdenTrabajo,
    requisitos: list[str],
    profile=None,
    observacion: str = "",
) -> OrdenTrabajo:
    """
    El supervisor devuelve el trabajo, diciendo QUE hay que rehacer.

    Las tres cosas pasan juntas o no pasa ninguna: sube la vuelta, la orden
    vuelve a estar disponible para el tecnico y la validacion queda en
    'requiere_correccion'. Si se hicieran por separado, una caida en el medio
    dejaria una orden devuelta que el tecnico no puede tomar, o una vuelta
    contada sin devolucion.

    'requisitos' no se guarda en una columna: vive en los datos de ESTE evento.
    La bitacora ya es append-only y ordenada por fecha, asi que el evento es
    una fuente de verdad determinista -- y ademas conserva lo que se pidio en
    CADA vuelta, que una columna sobrescribiria.

    La lista se valida contra la plantilla inmutable de la orden: devolver un
    requisito que no existe dejaria un trabajo imposible de completar, porque
    el checklist esperaria para siempre una evidencia que nadie puede subir.
    """
    esquema = orden.tipo_trabajo_version.esquema
    validos = {e["id"] for e in esquema.get("evidencias", [])}
    desconocidos = [r for r in requisitos if r not in validos]
    if desconocidos:
        raise TransicionInvalidaError(
            f"Estos requisitos no existen en la plantilla de esta orden: "
            f"{desconocidos}. Validos: {sorted(validos)}"
        )
    if not requisitos:
        raise TransicionInvalidaError(
            "Hay que decir QUE se devuelve. Una devolucion sin requisitos "
            "deja al tecnico adivinando, y el checklist no exigiria nada nuevo."
        )

    vuelta_anterior = orden.vuelta
    orden.vuelta = vuelta_anterior + 1
    orden.save(update_fields=["vuelta", "updated_at"])

    orden = _aplicar_validacion(
        orden=orden,
        nuevo_estado=OrdenTrabajo.REQUIERE_CORRECCION,
        tipo_evento="correccion_requerida",
        profile=profile,
        metadatos={
            "vuelta_anterior": vuelta_anterior,
            "vuelta_nueva": orden.vuelta,
            "requisitos_a_corregir": sorted(set(requisitos)),
            "observacion": observacion,
        },
    )
    orden = _aplicar_transicion(
        orden=orden,
        nuevo_estado=OrdenTrabajo.CORRECCION_REQUERIDA,
        tipo_evento="reapertura_correccion",
        profile=profile,
        metadatos={"vuelta": orden.vuelta},
    )

    # AVISARLE AL TECNICO, QUE HOY SE ENTERA POR FUERA DEL SISTEMA
    # ------------------------------------------------------------
    # Hasta el 04/10/2026 una devolucion se le comunicaba por Google Chat, a
    # mano, porque la aplicacion no tiene forma de decirle nada: no hay push y la
    # cola solo corre cuando el tecnico toca la pantalla.
    #
    # Y el mensaje escrito a mano dice MENOS que lo que la app ya sabe: que
    # evidencia hay que volver a tomar esta en la ficha. Esto manda las dos cosas
    # juntas.
    #
    # El envio NO ocurre aca: `avisar_devolucion` se engancha a `on_commit`. Esta
    # funcion es atomica, y hay una decision congelada --ninguna transaccion
    # abierta esperando a un tercero--. De paso da la garantia correcta: si la
    # devolucion se deshace, el aviso no sale.
    from campo.services.avisos import avisar_devolucion

    avisar_devolucion(orden, sorted(set(requisitos)), observacion)
    return orden


@transaction.atomic
def devolver_por_contrato_anulado(
    orden: OrdenTrabajo,
    profile,
    contrato,
    motivo: str,
    servicio_isp: str,
) -> OrdenTrabajo:
    """
    La orden vuelve al tecnico porque gestion anulo su contrato: el servicio
    se borro en el proveedor (11/12/2026, caso OT-576). La llama SOLO
    `contrato.anular_borrado_en_el_proveedor`, dentro de su transaccion y
    despues de anular.

    `aprobado` NO DEJA DE SER TERMINAL en el mapa de validacion: este es el
    unico camino que sale de ahi, explicito y con su evento. El motivo es que
    lo aprobado era un trabajo con un contrato que ya no vale; el trabajo de
    campo sigue, pero hay que firmar otro contrato.

    Lo que se pide no es una evidencia (la plantilla no tiene «contrato»): se
    borra la respuesta de las verificaciones `se_marca_con: contrato`, que el
    checklist vuelve a exigir, y la app las marca sola cuando haya contrato
    nuevo. El resto de lo respondido se queda.
    """
    #  SOBRE LA FILA BLOQUEADA (auditoria de frontera, 11/12/2026): sin esto,
    #  un cierre que entra entre la lectura y la escritura quedaba pisado y la
    #  orden cerrada se reabria; y `datos` pisaba lo que subio una sincronizacion.
    orden = OrdenTrabajo.objects.select_for_update().select_related(
        "tipo_trabajo_version", "org").get(pk=orden.pk)
    if orden.estado_operativo in (OrdenTrabajo.CERRADA, OrdenTrabajo.CANCELADA):
        raise TransicionInvalidaError(
            "La orden ya está cerrada: no se puede devolver al técnico.")

    esquema = orden.tipo_trabajo_version.esquema or {}
    del_contrato = [c.get("id") for c in esquema.get("campos", [])
                    if isinstance(c, dict) and c.get("se_marca_con") == "contrato" and c.get("id")]
    datos = dict(orden.datos or {})
    desmarcados = [i for i in del_contrato if i in datos]
    for i in desmarcados:
        datos.pop(i, None)

    vuelta_anterior = orden.vuelta
    orden.vuelta = vuelta_anterior + 1
    orden.datos = datos
    orden.save(update_fields=["vuelta", "datos", "updated_at"])

    EventoTrabajo.objects.create(
        org=orden.org, orden=orden, tipo="contrato_anulado_borrado_en_el_proveedor",
        profile=profile,
        datos={"contrato": contrato.numero, "servicio_isp": servicio_isp, "motivo": motivo,
               "campos_desmarcados": desmarcados, "vuelta_anterior": vuelta_anterior,
               "vuelta_nueva": orden.vuelta})

    actual = orden.estado_validacion
    if actual != OrdenTrabajo.REQUIERE_CORRECCION:
        orden.estado_validacion = OrdenTrabajo.REQUIERE_CORRECCION
        orden.revision += 1
        orden.save(update_fields=["estado_validacion", "revision", "updated_at"])
        EventoTrabajo.objects.create(
            org=orden.org, orden=orden, tipo="correccion_requerida", profile=profile,
            datos={"vuelta_anterior": vuelta_anterior, "vuelta_nueva": orden.vuelta,
                   "requisitos_a_corregir": [], "contrato_nuevo": True,
                   "observacion": motivo, "estado_validacion_anterior": actual,
                   "estado_validacion_nuevo": OrdenTrabajo.REQUIERE_CORRECCION})
    if orden.estado_operativo != OrdenTrabajo.CORRECCION_REQUERIDA:
        orden = _aplicar_transicion(
            orden=orden, nuevo_estado=OrdenTrabajo.CORRECCION_REQUERIDA,
            tipo_evento="reapertura_correccion", profile=profile,
            metadatos={"vuelta": orden.vuelta, "contrato_nuevo": True})

    from campo.services.avisos import avisar_devolucion

    avisar_devolucion(orden, [], f"La oficina anuló el contrato: firma uno nuevo. {motivo}")
    return orden


def _aplicar_validacion(
    orden: OrdenTrabajo,
    nuevo_estado: str,
    tipo_evento: str,
    profile,
    metadatos: dict,
) -> OrdenTrabajo:
    """Mueve 'estado_validacion' contra su mapa, y lo anota en la bitacora."""
    actual = orden.estado_validacion
    if actual == nuevo_estado:
        return orden

    permitidos = TRANSICIONES_VALIDACION.get(actual, set())
    if nuevo_estado not in permitidos:
        raise TransicionInvalidaError(
            f"Validacion no permitida: de '{actual}' a '{nuevo_estado}'."
        )

    orden.estado_validacion = nuevo_estado
    orden.revision += 1
    orden.save(update_fields=["estado_validacion", "revision", "updated_at"])

    EventoTrabajo.objects.create(
        org=orden.org,
        orden=orden,
        tipo=tipo_evento,
        profile=profile,
        datos={**metadatos, "estado_validacion_anterior": actual,
               "estado_validacion_nuevo": nuevo_estado},
    )
    return orden


@transaction.atomic
def cerrar_orden(
    orden: OrdenTrabajo,
    profile=None,
    metadatos: dict | None = None,
) -> OrdenTrabajo:
    """Cierre definitivo de la orden (por supervisor o conciliación posterior).

    Y DEVUELVE AL TICKET lo que pasó en campo (02/11/2026). Va acá dentro y no
    en quien llama, a propósito: hay dos caminos que cierran una orden —la
    pantalla y el Supervisor— y cualquiera nuevo heredaría el olvido. El
    usuario encontró el defecto con dos pantallas abiertas: la orden cerrada
    en Supervisor y el ticket «Nuevo» hacía 26 días.

    Si eso falla, la orden queda cerrada igual: `devolver` nunca levanta. Un
    ticket sin actualizar es un problema; una orden que no se puede cerrar
    porque el CRM tuvo un hipo es uno peor.
    """
    from campo.devolver_al_ticket import devolver

    cerrada = _aplicar_transicion(
        orden=orden,
        nuevo_estado=OrdenTrabajo.CERRADA,
        tipo_evento="orden_cerrada",
        profile=profile,
        metadatos=metadatos or {},
        establecer_fecha_cierre=True,
    )
    devolver(cerrada, profile=profile)
    return cerrada


def aplicar_transicion(
    orden: OrdenTrabajo,
    nuevo_estado: str,
    tipo_evento: str,
    profile=None,
    metadatos: dict | None = None,
) -> OrdenTrabajo:
    """Mueve el estado operativo por la maquina, para OTRO servicio del modulo.

    Existe para que quien necesite una transicion --por ejemplo el servicio de
    bloqueos-- no tenga que tocar una funcion privada ni, peor, escribir
    `orden.estado_operativo = ...` por su cuenta. La validacion y el evento son los
    mismos: lo unico que cambia es que el nombre no empieza con guion bajo.
    """
    return _aplicar_transicion(
        orden=orden,
        nuevo_estado=nuevo_estado,
        tipo_evento=tipo_evento,
        profile=profile,
        metadatos=metadatos or {},
    )


def _aplicar_transicion(
    orden: OrdenTrabajo,
    nuevo_estado: str,
    tipo_evento: str,
    profile,
    metadatos: dict,
    establecer_fecha_completada: bool = False,
    establecer_fecha_cierre: bool = False,
) -> OrdenTrabajo:
    estado_actual = orden.estado_operativo

    if estado_actual == nuevo_estado:
        # Idempotente a nivel de estado: si ya está en ese estado, no falla
        return orden

    permitidos = TRANSICIONES_PERMITIDAS.get(estado_actual, set())
    if nuevo_estado not in permitidos:
        raise TransicionInvalidaError(
            f"Transición no permitida: de '{estado_actual}' a '{nuevo_estado}'."
        )

    ahora = timezone.now()
    orden.estado_operativo = nuevo_estado
    orden.revision += 1

    if nuevo_estado in (OrdenTrabajo.EN_SITIO, OrdenTrabajo.EN_CAMINO) and not orden.iniciada_en:
        orden.iniciada_en = ahora

    if establecer_fecha_completada:
        orden.completada_campo_en = ahora

    if establecer_fecha_cierre:
        orden.cerrada_en = ahora

    orden.save(
        update_fields=[
            "estado_operativo",
            "revision",
            "iniciada_en",
            "completada_campo_en",
            "cerrada_en",
            "updated_at",
        ]
    )

    # UNA ORDEN QUE TERMINA SUELTA LO QUE TENIA APARTADO
    # ---------------------------------------------------
    # Sin esto, una reserva atada a una orden cancelada bloquea material PARA
    # SIEMPRE: `vencer_reservas` solo toca las que tienen plazo --y es a
    # proposito, "una reserva sin plazo es una decision de quien la hizo"-- y
    # nadie mas vuelve a mirarlas. El sintoma no apunta a la causa: un dia falta
    # material que esta en la bodega, comprometido para un trabajo que no existe.
    #
    # Se libera, no se borra. La fila queda con su desenlace y su motivo, que es
    # lo que permite contestar despues por que se solto.
    liberadas = _soltar_reservas_si_la_orden_termino(orden, nuevo_estado)

    # Registrar evento en la bitácora append-only
    EventoTrabajo.objects.create(
        org=orden.org,
        orden=orden,
        tipo=tipo_evento,
        profile=profile,
        datos={
            "estado_anterior": estado_actual,
            "nuevo_estado": nuevo_estado,
            "revision": orden.revision,
            # Cuantas promesas de material dejo de haber. Se escribe en la
            # bitacora y no solo en un log porque es un efecto sobre el
            # inventario: quien lea esta orden dentro de un año tiene que poder
            # ver que al cancelarla se soltaron tres reservas.
            **({"reservas_liberadas": liberadas} if liberadas else {}),
            **metadatos,
        },
    )

    return orden


#: Los estados en los que una orden ya no va a consumir material. `CERRADA` no
#: entra: el material ya se consumio al despacharse, y lo que quede apartado para
#: una orden cerrada se suelta igual --por eso tambien esta--.
_ESTADOS_TERMINALES = (OrdenTrabajo.CANCELADA, OrdenTrabajo.CERRADA)


def _soltar_reservas_si_la_orden_termino(orden, nuevo_estado) -> int:
    """Libera las reservas abiertas de una orden que llego a su final.

    Devuelve cuantas soltó. Cero cuando no corresponde, que es el caso normal.

    No usa `consumir_reservas`: eso dice "esto se despacho". Acá no se despacho
    nada --la orden murio-- y escribir CONSUMIDA seria afirmar un hecho que no
    ocurrio. El desenlace es LIBERADA, con el motivo adentro.
    """
    if nuevo_estado not in _ESTADOS_TERMINALES:
        return 0

    # Import local: `inventario_operacion` importa modelos de campo y esto corre
    # dentro de una transaccion ya abierta. Arriba del archivo seria un ciclo.
    from campo.inventario_operacion import ReservaDeMaterial
    from campo.services.inventario_operacion import liberar

    abiertas = list(
        ReservaDeMaterial.objects.select_for_update().filter(
            org=orden.org, orden=orden, resuelta_en__isnull=True
        )
    )
    for reserva in abiertas:
        liberar(
            reserva,
            desenlace=ReservaDeMaterial.LIBERADA,
            motivo=(
                f"La orden #{orden.numero} paso a '{nuevo_estado}': lo apartado "
                "para ella se solto."
            ),
        )
    return len(abiertas)
