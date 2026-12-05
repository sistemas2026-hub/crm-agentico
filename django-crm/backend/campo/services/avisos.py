# -*- coding: utf-8 -*-
"""Mandar el aviso por los canales que la empresa configuro.

LO QUE ESTE ARCHIVO NO PUEDE HACER, Y ES LA PARTE IMPORTANTE
------------------------------------------------------------
**No puede romper el hecho que avisa.** Si el webhook esta caido, la devolucion
ocurrio igual: el supervisor la hizo, la orden subio su vuelta y la bitacora lo
registro. Un aviso que falla es un aviso que falla, no una devolucion que no
pasa.

**No puede correr dentro de la transaccion.** `requerir_correccion` es
`@transaction.atomic`, y el proyecto tiene una decision congelada: *ninguna
transaccion de base abierta mientras se espera una operacion externa*. Un webhook
lento dejaria filas bloqueadas durante segundos. Por eso quien avisa se engancha
con `transaction.on_commit`, que ademas da la garantia que uno quiere: **si la
devolucion se deshace, el aviso no sale**.

**No manda datos del cliente.** Ver el encabezado de `campo/avisos.py`.

UN PROVEEDOR NUEVO ES UNA LINEA, NO UNA CLASE
---------------------------------------------
Google Chat, Slack, Teams y Discord son el mismo gesto: un POST con un JSON de
una clave. La diferencia --como se llama esa clave-- esta en una tabla del
modelo. Agregar Mattermost manana es agregar una fila ahi.
"""

from __future__ import annotations

import json
import logging
from urllib import error as urlerror
from urllib import request as urlrequest

from django.core.mail import send_mail
from django.db import IntegrityError, transaction
from django.utils import timezone

from campo.services import push_fcm

from campo.avisos import (
    AvisoEnviado,
    CanalDeAvisos,
    ConfiguracionDeAvisos,
    DispositivoDeTecnico,
)

log = logging.getLogger(__name__)

#: Cuanto se espera a un webhook. Corto a proposito: esto corre despues de que el
#: supervisor ya vio su pantalla responder, pero sigue ocupando un worker.
SEGUNDOS_DE_ESPERA = 6


def avisar_devolucion(orden, requisitos: list[str], observacion: str = "") -> None:
    """Le avisa a la cuadrilla que un trabajo volvio, y QUE hay que rehacer.

    El «que» es la diferencia con el mensaje que hoy alguien escribe a mano: el
    chat dice que te devolvieron un trabajo, y la app sabe que evidencia hay que
    tomar de nuevo. Aca van las dos cosas juntas.
    """
    titulos = _titulos_de(orden, requisitos)
    lineas = [f"🔁 Te devolvieron la OT #{orden.numero} (vuelta {orden.vuelta})"]
    if observacion:
        # Lo que escribio el supervisor. Es sobre el TRABAJO, no sobre el
        # cliente, y es lo primero que el tecnico quiere leer.
        lineas.append(f"«{observacion}»")
    if titulos:
        lineas.append("Hay que volver a tomar: " + ", ".join(titulos))

    perfiles = _asignados(orden)

    # El contenido del aviso, construido UNA vez. Lo escribe la notificacion de
    # la plataforma y VIAJA TAMBIEN EN EL PUSH, y eso no es duplicacion: el
    # telefono espeja la fila al recibirla, y una fila espejada a medias se
    # queda a medias. `guardarNotificaciones` inserta sin pisar --para no
    # perder un «leida» que todavia no subio--, asi que la sincronizacion
    # posterior NO la completaria.
    contenido = {
        "vuelta": orden.vuelta,
        "observacion": observacion,
        "rehacer": titulos,
        "orden_numero": orden.numero,
    }

    # 1. LA NOTIFICACION, QUE ES EL HECHO
    # -----------------------------------
    # Va DENTRO de la transaccion, al reves que el envio de abajo. No es una
    # inconsistencia: la notificacion es parte del hecho --si la devolucion se
    # deshace, la notificacion tiene que deshacerse con ella-- mientras que
    # mandarla por un canal externo es una ENTREGA, y una entrega no puede
    # bloquear filas esperando a un tercero.
    #
    # Es la misma distincion que el proyecto ya tiene escrita para los mensajes:
    # `aceptado != entregado != leido`.
    avisos_por_perfil = _notificar_en_la_app(orden, perfiles, contenido)

    # 2. LAS ENTREGAS, que son opcionales y van despues del commit.
    _despachar(
        org=orden.org,
        # La clave describe el HECHO: devolver la vuelta 2 de esta orden pasa una
        # sola vez. Un reintento no vuelve a avisar.
        clave=f"devolucion|{orden.id}|{orden.vuelta}",
        asunto=f"OT #{orden.numero} devuelta",
        texto="\n".join(lineas),
        enlace_a=orden.id,
        perfiles=perfiles,
        # El push necesita DOS cosas que los canales externos no: el enlace
        # relativo --el telefono no navega a un dominio-- y el id de la
        # notificacion de cada persona, para que el aviso que llega por push sea
        # LA MISMA fila que despues baja la sincronizacion y no una copia.
        enlace_interno=f"/ot/{orden.id}",
        avisos_por_perfil=avisos_por_perfil,
        contenido=contenido,
    )


#: El trabajo estaba detenido y alguien lo destrabo (20/11/2026).
VERBO_INSTALACION_APROBADA = "instalacion_aprobada"


def avisar_instalacion_aprobada(orden) -> bool:
    """La instalacion quedo aprobada y activada: el tecnico valida el servicio
    y la entrega al cliente (26/11/2026). Solo al telefono, sin datos del
    cliente. Devuelve si habia a quien avisarle."""
    perfiles = [p for p in _asignados(orden) if p is not None]
    if not perfiles:
        return False
    contenido = {"orden_numero": orden.numero, "que_sigue": "validar_y_entregar"}
    avisos_por_perfil = _notificar(
        perfiles, VERBO_INSTALACION_APROBADA, entity=orden,
        entity_name=f"OT #{orden.numero}", link=f"/ot/{orden.id}", contenido=contenido)
    _despachar(
        org=orden.org,
        clave=f"instalacion_aprobada|{orden.id}|{orden.vuelta}",
        asunto=f"OT #{orden.numero}: instalación aprobada",
        texto=(f"✅ La OT #{orden.numero} quedó aprobada y activada. Valida que el "
               f"servicio funcione, entrégalo al cliente y toca «Finalizar trabajo» en la app."),
        enlace_a=orden.id,
        perfiles=perfiles,
        enlace_interno=f"/ot/{orden.id}",
        avisos_por_perfil=avisos_por_perfil,
        contenido=contenido,
        verbo=VERBO_INSTALACION_APROBADA,
        solo_telefono=True,
    )
    return True


VERBO_DESTRABADO = "trabajo_destrabado"


def avisar_destrabe(orden, bloqueo, aclaracion: str, *, quien=None) -> bool:
    """Le dice a la cuadrilla que la orden ya no esta detenida, y POR QUE.

    EL CASO  --  OT #328, 20/11/2026. El tecnico reporto un bloqueo y la orden
    quedo detenida dias: la app no ofrece ninguna accion sobre una orden
    bloqueada (a proposito: se destraba desde la oficina) y destrabarla no le
    avisaba a nadie. Quien la paro se enteraba recien si abria la app y la
    volvia a mirar.

    LA ACLARACION LA ESCRIBE UNA PERSONA y es lo que el tecnico necesita leer:
    que cambio para que ahora si pueda seguir.

    SOLO AL TELEFONO, NO AL CHAT DE LA EMPRESA, y sin los identificadores que
    alguien haya escrito ahi: es texto libre que sale del sistema hacia un
    push. Mismo criterio que el motivo de `mover_la_orden`.

    NO SE LE AVISA A QUIEN LO DESTRABO: ya lo sabe.

    Devuelve si quedo alguien a quien avisarle, para que la pantalla no
    afirme un aviso que no salio.
    """
    from operaciones.razonamiento import sin_identificadores

    aclaracion = sin_identificadores((aclaracion or "").strip())
    perfiles = [p for p in _asignados(orden)
                if p is not None and (quien is None or p.id != quien.id)]
    if not perfiles:
        return False

    contenido = {
        "orden_numero": orden.numero,
        "aclaracion": aclaracion,
        "volvio_a": orden.estado_operativo,
    }
    avisos_por_perfil = _notificar(
        perfiles, VERBO_DESTRABADO, entity=orden,
        entity_name=f"OT #{orden.numero}", link=f"/ot/{orden.id}",
        contenido=contenido)
    lineas = [f"▶️ La OT #{orden.numero} ya no está detenida: podés continuar."]
    if aclaracion:
        lineas.append(f"«{aclaracion}»")
    _despachar(
        org=orden.org,
        #  La clave describe el HECHO: este bloqueo se destraba una sola vez.
        clave=f"destrabe|{bloqueo.id}",
        asunto=f"OT #{orden.numero}: ya podés continuar",
        texto="\n".join(lineas),
        enlace_a=orden.id,
        perfiles=perfiles,
        enlace_interno=f"/ot/{orden.id}",
        avisos_por_perfil=avisos_por_perfil,
        contenido=contenido,
        verbo=VERBO_DESTRABADO,
        solo_telefono=True,
    )
    return True


def _notificar_en_la_app(orden, perfiles, contenido: dict):
    """Escribe una notificacion por persona, con el despachador que YA existe.

    POR QUE NO SE CONSTRUYO UNO NUEVO
    ---------------------------------
    `common/notifications.py` es el unico punto de llamada de toda la plataforma
    --watchers, menciones, escalamientos-- y su propio encabezado dice «y futuras
    apps». Campo era la unica parte que no lo usaba: se habia ido a buscar un
    canal hacia afuera teniendo el mecanismo adentro.

    Con esto el supervisor la ve en su campanita y el tecnico en su aplicacion,
    sin que ninguna empresa configure nada. Los canales externos --chat, correo--
    quedan como lo que son: ENTREGAS opcionales de esto.

    QUE VA EN `data`, Y QUE NO
    --------------------------
    Lo que hace falta para actuar: la vuelta, que hay que rehacer y lo que
    escribio el supervisor. **Ni nombre, ni direccion, ni telefono del cliente**:
    una notificacion se sincroniza al telefono y se queda ahi, y el detalle del
    cliente ya vive en la ficha, detras de la sesion.

    Devuelve `{profile_id: notificacion_id}`. Lo usa el push: sin el id, el
    aviso que llega al telefono seria una fila nueva, y la sincronizacion
    traeria la misma notificacion otra vez, sin leer.
    """
    # Relativo: quien lo abre ya esta autenticado, y el dominio lo pone cada
    # cliente. Un absoluto obligaria a que la notificacion sepa si la lee la
    # web o el telefono.
    return _notificar(perfiles, VERBO_DEVUELTO, entity=orden,
                      entity_name=f"OT #{orden.numero}",
                      link=f"/ot/{orden.id}", contenido=contenido)


def _notificar(perfiles, verbo: str, *, entity, entity_name: str, link: str,
               contenido: dict) -> dict:
    """Una notificacion de la plataforma por persona. `{profile_id: id}`.

    La comparten la devolucion y la asignacion (27/10/2026): el aviso que llega
    por push tiene que ser LA MISMA fila que despues baja la sincronizacion, y
    eso depende de que las dos la escriban igual.
    """
    from common import notifications

    ids: dict = {}
    for perfil in perfiles:
        notificacion = notifications.create(
            perfil, verbo, entity=entity, entity_name=entity_name, link=link,
            data=contenido)
        # Puede devolver None: a una persona desactivada no se le notifica. Ese
        # caso no se filtra aca --el perfil sigue en la lista para los canales
        # externos-- pero tampoco entra al push, porque no hay fila que espejar.
        if notificacion is not None:
            ids[perfil.id] = str(notificacion.id)
    return ids


# =============================================================================
#  LA ASIGNACION  --  27/10/2026, fase 3.1 de
#  SPEC/objetivos/supervisor-arma-la-jornada.md
# =============================================================================
#
#  Decision del usuario del 21/10: aviso al telefono del tecnico CADA VEZ que le
#  asignan una visita, la asigne el Supervisor o una persona. Hasta hoy la veia
#  recien cuando la app sincronizaba.
#
#  SOLO AL TELEFONO, NO AL CHAT DE LA EMPRESA: una devolucion es un hecho raro
#  que conviene que vea todo el mundo; una asignacion pasa decenas de veces por
#  dia, y una por mensaje taparia el canal.
#
#  UN AVISO POR PERSONA Y POR PUBLICACION, no uno por orden: publicar el
#  reparto le da ocho visitas a un tecnico de una vez, y ocho avisos seguidos
#  son ocho vibraciones para decir una sola cosa. Cuando es UNA orden --la de
#  Despachar con su cuadrilla, la de agregar un integrante-- el aviso la nombra
#  y abre esa orden.
#
#  Sin datos del cliente, como todo aviso: el numero de la orden y la fecha.

VERBO_DEVUELTO = "trabajo_devuelto"
VERBO_ASIGNADO = "trabajo_asignado"
VERBO_JORNADA = "jornada_asignada"
VERBO_SIN_REPORTE = "sin_reporte"

#: El comienzo de la clave de un recordatorio. La lee el log del dia
#: (`tiempos_del_dia.log_del_dia`) para decir que el Supervisor lo mando.
CLAVE_SIN_REPORTE = "sin_reporte"

_DIAS = ("lunes", "martes", "miércoles", "jueves", "viernes", "sábado",
         "domingo")


def _el_dia(fecha) -> str:
    """«el martes 27/10»: lo que dice el aviso, sin año ni hora."""
    return f"el {_DIAS[fecha.weekday()]} {fecha.day:02d}/{fecha.month:02d}"


def avisar_asignacion(orden, perfiles) -> None:
    """A quien le asignaron UNA orden: «Te asignaron la OT #N».

    Llamar DENTRO de la transaccion que asigna: la notificacion es parte del
    hecho y el envio sale despues del commit (`_despachar`).
    """
    perfiles = [p for p in perfiles if p is not None]
    if not perfiles:
        return
    contenido = {"orden_numero": orden.numero}
    avisos_por_perfil = _notificar(
        perfiles, VERBO_ASIGNADO, entity=orden,
        entity_name=f"OT #{orden.numero}", link=f"/ot/{orden.id}",
        contenido=contenido)
    _despachar(
        org=orden.org,
        #  La clave es la ASIGNACION: la revision sube con cada una, asi que
        #  volver a asignar la misma orden es otro hecho y otro aviso.
        clave=f"asignacion|{orden.id}|{orden.revision}",
        asunto=f"OT #{orden.numero} asignada",
        texto=f"📋 Te asignaron la OT #{orden.numero}",
        enlace_a=orden.id,
        perfiles=perfiles,
        enlace_interno=f"/ot/{orden.id}",
        avisos_por_perfil=avisos_por_perfil,
        contenido=contenido,
        verbo=VERBO_ASIGNADO,
        solo_telefono=True,
    )


def avisar_jornada_publicada(org, nuevas_por_perfil: dict, fecha) -> None:
    """Un aviso por persona: «Te asignaron N visitas para el martes 27/10».

    `nuevas_por_perfil` = {Profile: [OrdenTrabajo, ...]}, SOLO lo que esta
    publicacion le asigno: lo que ya tenia no se vuelve a avisar. Con una sola
    orden, el aviso la nombra y abre esa orden.
    """
    import hashlib

    for perfil, ordenes in nuevas_por_perfil.items():
        ordenes = [o for o in (ordenes or []) if o is not None]
        if perfil is None or not ordenes:
            continue
        ordenes.sort(key=lambda o: o.numero)
        cuando = _el_dia(fecha)
        if len(ordenes) == 1:
            uno = ordenes[0]
            asunto = f"OT #{uno.numero} asignada"
            texto = f"📋 Te asignaron la OT #{uno.numero} para {cuando}"
            enlace = f"/ot/{uno.id}"
            nombre = f"OT #{uno.numero}"
        else:
            asunto = f"{len(ordenes)} visitas asignadas"
            texto = f"📋 Te asignaron {len(ordenes)} visitas para {cuando}"
            #  Sin `/ot/`: la app abre su inicio, que es la lista del dia.
            enlace = ""
            nombre = f"{len(ordenes)} visitas"
        contenido = {"cantidad": len(ordenes), "fecha": fecha.isoformat(),
                     "ordenes": [o.numero for o in ordenes]}
        avisos_por_perfil = _notificar(
            [perfil], VERBO_JORNADA, entity=ordenes[0], entity_name=nombre,
            link=enlace, contenido=contenido)
        #  La clave es ESTA publicacion para ESTA persona: las mismas ordenes
        #  publicadas dos veces son un solo aviso. Con la REVISION de cada una:
        #  una orden que va de A a B y vuelve a A es otra asignacion, y A tiene
        #  que enterarse (auditoria independiente, 27/10/2026).
        huella = hashlib.sha1(",".join(sorted(
            f"{o.id}:{o.revision}" for o in ordenes)).encode()).hexdigest()[:20]
        _despachar(
            org=org,
            clave=f"jornada|{perfil.id}|{fecha.isoformat()}|{huella}",
            asunto=asunto,
            texto=texto,
            enlace_a=ordenes[0].id if len(ordenes) == 1 else None,
            perfiles=[perfil],
            enlace_interno=enlace,
            avisos_por_perfil=avisos_por_perfil,
            contenido=contenido,
            verbo=VERBO_JORNADA,
            solo_telefono=True,
        )


def avisar_sin_reporte(orden, minutos, referencia: str, *, cual: int = 1,
                       cada: int = 0) -> bool:
    """El recordatorio al tecnico (30/10/2026, `campo/recordatorio_de_reporte.py`):
    «⏱ OT #12: 38 min sin reportar». Devuelve si ESTA llamada lo mando.

    UNO POR ATRASO Y POR RECORDATORIO. La clave lleva la referencia de la
    regla y CUAL recordatorio es, y se reclama ANTES de escribir la
    notificacion y en la misma transaccion: la tarea mira cada 5 minutos, y
    sin el reclamo cada vuelta dejaria otra notificacion igual en la
    campanita del tecnico. El push sale despues, fuera de la transaccion, con
    la misma fila (`registro`).

    `cual` LO CALCULA `recordatorio_de_reporte.cual_recordatorio` y es lo que
    hace que el aviso se repita: la referencia no se mueve hasta que el
    tecnico reporta, asi que sin este numero la clave era siempre la misma y
    solo salia el primer aviso (11/11/2026, pedido del usuario).

    EL PRIMERO CONSERVA LA CLAVE VIEJA, sin sufijo. No es cosmetica: el dia
    del deploy hay ordenes vencidas que YA recibieron su aviso con esa clave,
    y ponerle sufijo a todas haria que el primer recordatorio saliera de
    nuevo para cada una. Un duplicado en el telefono de cada tecnico, el
    mismo minuto, por una migracion.

    `cada` VA EN LA CLAVE, Y ESO ARREGLA UN APAGON (12/11/2026)
    ----------------------------------------------------------
    La primera version puso solo el ordinal. El ordinal depende de `cada`
    --es `1 + (minutos - ventana) // cada`-- asi que SUBIR la cadencia lo
    hace BAJAR, de vuelta al rango que la cadencia vieja ya gasto, y el
    reclamo rechaza todo como repetido.

    Medido por el auditor de frontera: una orden vencida desde las 7:00 con
    cadencia 15 lleva 23 avisos al mediodia; el supervisor pone 60 esperando
    uno por hora y recibe **cero por el resto del dia**, porque los ordinales
    7, 8, 9... que la rejilla de 60 emite ya estan tomados. Al dia siguiente
    la referencia ya no es de hoy y no vuelve nunca. La pantalla, mientras
    tanto, contestaba «Vuelve a avisarle cada 60 minutos hasta que reporte».

    Con `cada` en la clave, cada cadencia tiene su propio espacio y el
    cambio no colisiona con nada. Volver a una cadencia anterior tampoco: el
    ordinal crece con el reloj, asi que al volver ya es mayor que el ultimo
    que se gasto en ese espacio.
    """
    perfiles = _asignados(orden)
    if not perfiles:
        return False
    contenido = {"orden_numero": orden.numero, "minutos": minutos,
                 "recordatorio": cual}
    #  El `@{cada}` es lo que impide el apagon al cambiar la cadencia; ver el
    #  docstring. `cada=0` (un solo aviso por atraso) nunca llega aca con
    #  `cual > 1`, asi que no necesita caso propio.
    sufijo = "" if cual <= 1 else f"|{cual}@{int(cada)}"
    try:
        with transaction.atomic():
            registro = AvisoEnviado.objects.create(
                org=orden.org,
                clave=f"{CLAVE_SIN_REPORTE}|{orden.id}|{referencia}{sufijo}"[:200])
            avisos_por_perfil = _notificar(
                perfiles, VERBO_SIN_REPORTE, entity=orden,
                entity_name=f"OT #{orden.numero}", link=f"/ot/{orden.id}",
                contenido=contenido)
    except IntegrityError:
        return False
    _enviar_ahora(
        org=orden.org,
        clave=registro.clave,
        asunto=f"OT #{orden.numero} sin reporte",
        texto=f"⏱ OT #{orden.numero}: {minutos} min sin reportar. Mandá un avance desde la app.",
        enlace_a=orden.id,
        perfiles=perfiles,
        enlace_interno=f"/ot/{orden.id}",
        avisos_por_perfil=avisos_por_perfil,
        contenido=contenido,
        verbo=VERBO_SIN_REPORTE,
        solo_telefono=True,
        registro=registro,
    )
    return True


def _titulos_de(orden, requisitos: list[str]) -> list[str]:
    """«Fotografia de la medicion», no `foto_medicion`.

    El id es como se llama el campo; el titulo es como se lo nombra a una
    persona. Sale de la plantilla INMUTABLE de la orden, asi que un cambio
    posterior del tipo de trabajo no reescribe lo que se pidio ese dia.
    """
    try:
        evidencias = (orden.tipo_trabajo_version.esquema or {}).get("evidencias", [])
    except AttributeError:
        return list(requisitos)
    por_id = {
        e.get("id"): (e.get("titulo") or e.get("id"))
        for e in evidencias
        if isinstance(e, dict)
    }
    return [por_id.get(r, r) for r in requisitos]


def _asignados(orden) -> list:
    """Los perfiles a los que les toca este trabajo."""
    return [a.profile for a in orden.asignaciones.select_related("profile").all()]


def _despachar(
    *,
    org,
    clave: str,
    asunto: str,
    texto: str,
    enlace_a,
    perfiles,
    enlace_interno: str = "",
    avisos_por_perfil=None,
    contenido=None,
    verbo: str = VERBO_DEVUELTO,
    solo_telefono: bool = False,
):
    """Programa el envio para DESPUES del commit. Nunca antes.

    Ver el encabezado: dentro de la transaccion esto bloquearia filas esperando a
    un tercero, y ademas avisaria de algo que todavia se puede deshacer.
    """
    transaction.on_commit(
        lambda: _enviar_ahora(
            org=org,
            clave=clave,
            asunto=asunto,
            texto=texto,
            enlace_a=enlace_a,
            perfiles=perfiles,
            enlace_interno=enlace_interno,
            avisos_por_perfil=avisos_por_perfil or {},
            contenido=contenido or {},
            verbo=verbo,
            solo_telefono=solo_telefono,
        )
    )


def _enviar_ahora(
    *, org, clave, asunto, texto, enlace_a, perfiles,
    enlace_interno="", avisos_por_perfil=None, contenido=None,
    verbo=VERBO_DEVUELTO, solo_telefono=False, registro=None,
):
    """El envio de verdad. Fuera de toda transaccion, y nunca lanza.

    Si algo aca explota, lo peor que puede pasar es que no llegue un aviso. Dejar
    que una excepcion suba desde un `on_commit` ensucia el log con un fallo que
    el supervisor ya no puede ver -- su peticion termino hace rato.
    """
    try:
        #  Una asignacion va solo al telefono: ver «LA ASIGNACION» arriba.
        canales = ([] if solo_telefono else
                   list(CanalDeAvisos.objects.filter(org=org, activo=True)))
        perfiles_reales = [p for p in perfiles if p is not None]
        hay_push = (
            DispositivoDeTecnico.objects.filter(
                org=org, activo=True, profile__in=perfiles_reales
            ).exists()
            if perfiles_reales
            else False
        )
        if not canales and not hay_push:
            # Ninguna empresa nace con esto configurado. No avisar es el estado
            # por defecto y no es un error.
            return

        # IDEMPOTENCIA POR CLAVE PRIMARIA, no por un `select` previo: ahi vive la
        # carrera. Si la fila ya estaba, alguien mas ya aviso y esto no hace nada.
        # Con `registro`, quien llama ya reclamo la clave (el recordatorio:
        # tenia que reclamarla antes de escribir la notificacion).
        if registro is None:
            try:
                with transaction.atomic():
                    registro = AvisoEnviado.objects.create(org=org, clave=clave)
            except IntegrityError:
                return

        enlace = _enlace_de(org, enlace_a) if enlace_a else ""
        cuerpo = texto if not enlace else f"{texto}\n{enlace}"

        usados = []
        for canal in canales:
            if enviar_por(canal, asunto=asunto, texto=cuerpo):
                usados.append(canal.tipo)
        # Al telefono va el enlace INTERNO, no el del dominio: la app abre
        # `/ot/<id>` en su propia pantalla. Si le llegara el absoluto, tocar el
        # aviso abriria el navegador --y pediria iniciar sesion en la web--.
        if _notificar_a_telefonos(
            org=org,
            perfiles=perfiles,
            titulo=asunto,
            texto=texto,
            enlace=enlace_interno or enlace,
            avisos_por_perfil=avisos_por_perfil or {},
            contenido=contenido or {},
            verbo=verbo,
        ):
            usados.append("push")

        # Se guarda QUE canales funcionaron. Una lista vacia dice «se intento y no
        # llego por ninguno», que es distinto de «no se intento».
        registro.canales = usados
        registro.save(update_fields=["canales", "updated_at"])
    except Exception:  # noqa: BLE001 -- ver el docstring
        log.warning("aviso_no_enviado", exc_info=False)


def _enlace_de(org, orden_id) -> str:
    """El enlace a la orden, segun el dominio que configuro la empresa."""
    config = ConfiguracionDeAvisos.objects.filter(org=org).first()
    return config.enlace_a(orden_id) if config else ""


def enviar_por(canal, *, asunto: str, texto: str) -> bool:
    """Manda por UN canal. Devuelve si llego.

    Publica a proposito --sin guion bajo--: la pantalla de configuracion la usa
    para el boton de probar. Probar y avisar tienen que recorrer exactamente el
    mismo camino, o la prueba deja de probar lo que importa.
    """
    if canal.tipo == CanalDeAvisos.CORREO:
        return _mandar_correo(canal.destino, asunto, texto)
    clave = CanalDeAvisos.CLAVE_DEL_TEXTO.get(canal.tipo, "text")
    return _publicar_en_webhook(canal.destino, clave, texto)


def _publicar_en_webhook(url: str, clave: str, texto: str) -> bool:
    """Un POST con un JSON de una clave. Eso es todo lo que piden.

    Sin dependencias nuevas: traer un cliente HTTP entero para esto seria pagar
    una dependencia por una linea.
    """
    datos = json.dumps({clave: texto}).encode("utf-8")
    peticion = urlrequest.Request(
        url,
        data=datos,
        headers={"Content-Type": "application/json; charset=UTF-8"},
        method="POST",
    )
    try:
        with urlrequest.urlopen(peticion, timeout=SEGUNDOS_DE_ESPERA) as r:
            return 200 <= r.status < 300
    except (urlerror.URLError, OSError, ValueError):
        # El webhook puede estar mal pegado, vencido o el espacio borrado. Nada
        # de eso es culpa de quien devolvio el trabajo.
        log.warning("webhook_no_publicado")
        return False


def _mandar_correo(direccion: str, asunto: str, texto: str) -> bool:
    """El minimo comun denominador: funciona sin configurar nada del otro lado."""
    try:
        enviados = send_mail(
            subject=asunto,
            message=texto,
            from_email=None,  # usa DEFAULT_FROM_EMAIL
            recipient_list=[direccion],
            fail_silently=False,
        )
        return bool(enviados)
    except Exception:  # noqa: BLE001 -- un correo caido no rompe nada
        log.warning("correo_no_enviado")
        return False


def probar(canal) -> tuple[bool, str]:
    """Manda un mensaje de prueba y deja escrito como fue.

    POR QUE LA PANTALLA TIENE ESTE BOTON
    ------------------------------------
    Pegar una URL y no saber si sirve es como se pudren estas configuraciones:
    alguien la carga, nadie la prueba, y el dia que hay una devolucion el aviso
    no llega y nadie sabe desde cuando.

    Recorre el MISMO camino que un aviso de verdad. Una prueba que usa otro
    camino prueba otra cosa.
    """
    ok = enviar_por(
        canal,
        asunto="Prueba de avisos",
        texto=(
            "✅ Prueba de Dexter Campo.\n"
            "Si estás leyendo esto, los avisos de trabajos devueltos van a "
            "llegar acá."
        ),
    )
    canal.probado_en = timezone.now()
    canal.ultimo_error = "" if ok else "No se pudo entregar."
    canal.save(update_fields=["probado_en", "ultimo_error", "updated_at"])
    return ok, canal.ultimo_error


def _notificar_a_telefonos(
    *, org, perfiles, titulo, texto, enlace, avisos_por_perfil=None, contenido=None,
    verbo=VERBO_DEVUELTO,
) -> bool:
    """Manda la notificacion a los telefonos registrados de esos perfiles.

    EL TOKEN QUE NO SIRVE SE DA DE BAJA ACA MISMO
    ---------------------------------------------
    FCM distingue «no llego» de «este telefono no existe mas», y la diferencia
    importa: lo primero se puede reintentar, lo segundo no. Un token muerto que
    se deja activo hace que cada aviso futuro pague un viaje a Google para que lo
    rechacen, y deja a `AvisoEnviado` contando intentos que no podian funcionar.
    Se desactiva, no se borra, por lo mismo que en `DispositivoDeCampoView`: que
    dejo de servir y CUANDO es lo que permite contestar por que un aviso no
    llego.

    DEVUELVE SI LLEGO A ALGUNO, NO SI LLEGO A TODOS
    -----------------------------------------------
    Un tecnico puede tener dos telefonos registrados y uno apagado. Que el aviso
    haya entrado por uno ya cumple el proposito; exigir los dos marcaria como
    fallido un aviso que la persona recibio.
    """
    ids = [p.id for p in perfiles if p is not None]
    if not ids:
        return False

    telefonos = list(
        DispositivoDeTecnico.objects.filter(
            org=org, profile_id__in=ids, activo=True
        ).values_list("token", "profile_id")
    )
    if not telefonos:
        return False

    if not push_fcm.esta_configurado():
        # Sin credencial no se intenta: un viaje a Google que va a fallar seguro
        # solo demora el aviso por los canales que SI estan configurados.
        log.info("push_sin_proveedor")
        return False

    por_perfil = avisos_por_perfil or {}
    llego = False
    muertos = []
    for token, profile_id in telefonos:
        resultado = _enviar_una(
            token,
            titulo,
            texto,
            enlace,
            por_perfil.get(profile_id, ""),
            contenido or {},
            verbo=verbo,
        )
        if resultado == push_fcm.ENTREGADO:
            llego = True
        elif resultado == push_fcm.TOKEN_MUERTO:
            muertos.append(token)

    if muertos:
        DispositivoDeTecnico.objects.filter(org=org, token__in=muertos).update(
            activo=False, updated_at=timezone.now()
        )

    return llego


def _enviar_una(
    token: str,
    titulo: str,
    texto: str,
    enlace: str,
    aviso_id: str = "",
    contenido: dict | None = None,
    verbo: str = VERBO_DEVUELTO,
) -> str:
    """Un envio al proveedor. Devuelve el resultado de `push_fcm`, sin traducir.

    Sigue existiendo como funcion propia --y no una llamada directa-- porque es
    el unico punto donde se sustituye el proveedor en una prueba. Traducir el
    resultado a un booleano aca borraria justo la distincion que hace falta mas
    arriba: un token muerto no es un envio fallido.
    """
    return push_fcm.mandar_a_un_telefono(
        token,
        titulo,
        texto,
        enlace,
        aviso_id=aviso_id,
        verbo=verbo,
        contenido=contenido or {},
    )


def avisar_alta_trabada(contrato) -> None:
    """La instalacion no quedo creada en el proveedor, o no se sabe si quedo
    (27/11/2026). El usuario: «que reporte este error y el encargado revise, y
    con un boton permita volver a crear». El boton esta en Instalaciones → Por
    activar; esto es para que alguien vaya a mirarlo.

    Por los canales de la oficina, como el pedido de material. **Sin datos del
    cliente**: la OT y que paso. El porque esta en la pantalla."""
    numero = getattr(contrato.orden, "numero", None) if contrato.orden_id else None
    ot = f"OT #{numero}" if numero is not None else f"Contrato {contrato.numero}"
    if contrato.alta_estado == "por_revisar" and contrato.alta_codigo == "cedula_existente":
        #  30/11/2026: no se pidio nada; ya hay un cliente con esa cedula.
        texto = (f"⚠️ {ot}: en el proveedor ya hay un cliente con esa cédula, y no se "
                 f"creó la instalación. Di en Instalaciones → Por activar si es el "
                 f"mismo cliente u otro servicio.")
    elif contrato.alta_estado == "por_revisar":
        texto = (f"⚠️ {ot}: no se sabe si la instalación quedó creada en el proveedor. "
                 f"Búscala en el proveedor y dilo en Instalaciones → Por activar.")
    else:
        texto = (f"⚠️ {ot}: la instalación NO quedó creada en el proveedor. En "
                 f"Instalaciones → Por activar está el motivo y el botón para volver a crearla.")
    _despachar(
        org=contrato.org,
        #  El HECHO: este contrato, este pedido, este estado. Una vuelta de la
        #  tarea que lo vuelve a anotar no avisa dos veces.
        clave=f"alta_trabada|{contrato.id}|{contrato.alta_intento}|{contrato.alta_estado}",
        asunto=f"{ot}: la instalación no quedó creada",
        texto=texto,
        enlace_a=contrato.orden_id,
        perfiles=[],
        enlace_interno="/instalaciones?vista=por_activar",
    )


def avisar_pedido_de_material(pedido) -> None:
    """Le avisa a bodega que un tecnico esta pidiendo material.

    POR QUE POR LOS MISMOS CANALES Y NO POR UNA BANDEJA NUEVA
    ---------------------------------------------------------
    Bodega ya recibe los avisos de esta empresa por donde los configuro --el
    chat, el correo--. Construirle una pantalla aparte seria pedirle que mire
    dos lugares, y la que mira menos es siempre la nueva.

    QUE LLEVA, Y QUE NO
    -------------------
    El material, cuanto, quien lo pide y para que orden si la hay. **Ningun dato
    del cliente**: a bodega no le hace falta saber a quien se le instala para
    sacar veinte conectores de una caja, y este mensaje sale del sistema igual
    que todos los demas.

    No puede romper el pedido. Si el chat esta caido, el pedido existe igual --y
    el tecnico lo ve en su lista-- porque el hecho es la fila, no el mensaje.
    """
    # `profile` es obligatorio en el modelo, asi que se nombra directo. La
    # version anterior tenia un `and pedido.profile_id` que no protegia nada y
    # si podia imprimir «None pide material»: un f-string con un `and` adentro
    # no evita el caso, lo escribe.
    lineas = [f"📦 {_nombre_de(pedido.profile)} pide material"]
    lineas.append(f"{_cantidad_legible(pedido.cantidad)} de {pedido.material.nombre}")
    if pedido.orden_id is not None:
        lineas.append(f"Para la OT #{pedido.orden.numero}")
    if pedido.motivo:
        #  El motivo es TEXTO LIBRE que escribe el tecnico, y este mensaje sale
        #  del sistema. «Para la casa de doña Marta, 3001234567» se escribe
        #  rapido parado en una escalera. Se tapa lo que un patron puede ver
        #  --celular, documento, correo--, con la MISMA funcion que tapa la
        #  descripcion de los tickets antes de ir al modelo. Un nombre en prosa
        #  no lo ve ningun patron: es un limite declarado, no una promesa
        #  (revision de PII de custodia, 13/10/2026).
        from operaciones.lectura_de_ticket import tapar

        motivo = tapar(pedido.motivo)
        if motivo:
            lineas.append(f"«{motivo}»")

    _despachar(
        org=pedido.org,
        # La clave describe el HECHO: este pedido, una vez. Un reintento de la
        # cola no vuelve a avisar.
        clave=f"pedido_material|{pedido.id}",
        asunto=f"Pedido de material: {pedido.material.nombre}",
        texto="\n".join(lineas),
        enlace_a=pedido.orden_id,
        perfiles=[],
    )


def _nombre_de(profile) -> str:
    """El nombre de quien pide. Es un COMPAÑERO, no un cliente, y por eso va.

    Bodega tiene que saber a quien entregarle. Sin nombre, el pedido es una
    cantidad flotando.
    """
    try:
        return (profile.user.name or profile.user.email or "Un técnico").strip()
    except AttributeError:
        return "Un técnico"


def _cantidad_legible(valor) -> str:
    """Sin ceros de relleno: «20», no «20.000».

    PostgreSQL devuelve el Decimal con la escala de la columna, y en Colombia el
    punto separa MILES: «20.000 conectores» se lee como veinte mil.
    """
    texto = str(valor)
    if "." not in texto:
        return texto
    return texto.rstrip("0").rstrip(".") or "0"
