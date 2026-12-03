# -*- coding: utf-8 -*-
"""
Fase 2 y 3: reservas, conteo fisico, traslados, compras y valorizacion.

LAS TRES CUENTAS NUEVAS, Y NINGUNA ES UNA COLUMNA
-------------------------------------------------
    reservado(ubicacion, material)   SUM de reservas sin resolver
    libre(ubicacion, material)       existencia - reservado
    valorizacion(ubicacion)          SUM(cantidad x costo) de lo que entro

`libre` es la unica de las tres que la operacion mira todos los dias, y es la que
mas facil se convertiria en un contador guardado: "para no recalcular en cada
pantalla". No se guarda, y la guarda de test_inventario_una_sola_verdad.py lo
impide.

EL CONTEO NO CORRIGE: PRODUCE UN AJUSTE
---------------------------------------
"El sistema dice 50 y tengo 48" no es un error del sistema: es un hecho nuevo que
alguien tiene que explicar. Cerrar un conteo escribe un AJUSTE por cada diferencia
--con su motivo y su responsable-- y deja la diferencia visible. Un conteo que
sobreescribiera el saldo perderia lo unico interesante que tiene.

EL COSTO NO SE PROPAGA A LAS SALIDAS
------------------------------------
Entra con la compra y se queda en el movimiento de entrada. El costo de lo que
sale se calcula por promedio ponderado sobre lo que entro; copiarlo a cada consumo
seria guardar un derivado. Y el promedio se declara: no es FIFO ni LIFO, y decirlo
importa porque los tres dan numeros distintos sobre los mismos datos.
"""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal

from django.db import transaction
from django.db.models import Q, Sum
from django.utils import timezone

from campo.inventario_operacion import (
    Compra,
    ConteoFisico,
    LineaDeConteo,
    LineaDePlantilla,
    PlantillaDeKit,
    ReservaDeMaterial,
)
from campo.models import MaterialCatalogo, MovimientoDeMaterial
from campo.services.inventario import (
    CERO,
    PRECISION,
    DespachoInvalido,
    UbicacionInventario,
    _clave,
    _clave_de_hecho,
    _mover_activo,
    activo_de,
    existencia,
)


class ReservaInvalida(Exception):
    """Lo que se niega antes de comprometer material que no hay."""


class ConteoInvalido(Exception):
    """Lo que se niega antes de escribir ajustes."""


# ---------------------------------------------------------------------------
# Reservas
# ---------------------------------------------------------------------------

def reservados_de(ubicacion, material=None) -> dict:
    """{material_id: reservado} en esa ubicacion: LA cuenta de lo comprometido.

    Agrupada por material (30/11/2026) por la misma razon que
    `inventario.saldos_de`: el material del dia la pedia de a una.
    """
    filas = ReservaDeMaterial.objects.filter(ubicacion=ubicacion, resuelta_en__isnull=True)
    if material is not None:
        filas = filas.filter(material=material)
    return {material_id: Decimal(suma)
            for material_id, suma in (filas.order_by().values("material_id")
                                      .annotate(total=Sum("cantidad"))
                                      .values_list("material_id", "total"))
            if suma is not None}


def reservado(ubicacion, material) -> Decimal:
    """Cuanto de este material esta comprometido y todavia no salio."""
    return reservados_de(ubicacion, material).get(material.id, CERO)


def libre(ubicacion, material) -> Decimal:
    """Lo que se puede prometer hoy: lo que hay menos lo comprometido.

    Es la pregunta que la operacion hace de verdad. "Hay cien ONT" no sirve para
    decidir si se puede aceptar la instalacion de manana; "quedan setenta libres",
    si.

    Puede dar negativo si alguien reservo mas de lo que hay --y que pueda es el
    punto, igual que con la existencia: un negativo aca significa que se prometio
    material que no existe, y eso hay que verlo antes de que un tecnico viaje.
    """
    return existencia(ubicacion, material) - reservado(ubicacion, material)


@transaction.atomic
def reservar(*, org, ubicacion, material, cantidad=None, serie="", orden=None,
             reservada_por=None, vence_en=None, motivo=""):
    """Compromete material para un trabajo que todavia no salio.

    SE VALIDA ANTES, y por el mismo motivo que el despacho: reservar no es un
    hecho que ya ocurrio en la calle. Es una promesa, y una promesa que no se
    puede cumplir es peor que no hacerla -- el tecnico se entera en la bodega.
    """
    #  Adentro y no arriba: `materiales` importa este modulo, y un
    #  import arriba cerraria el ciclo. Ver `saldo_de`.
    from campo.services.materiales import a_texto

    serie = (serie or "").strip()
    cant = Decimal("1") if serie else Decimal(str(cantidad or 0))
    if cant <= CERO:
        raise ReservaInvalida("Una reserva sin cantidad no reserva nada.")

    # SE BLOQUEA LA UBICACION ANTES DE LEER LO LIBRE.
    #
    # `libre` es una suma sobre dos tablas, no una fila: no hay nada que bloquear
    # ahi. Dos despachadores que reservan 60 de 100 al mismo tiempo leen los dos
    # `libre = 100`, los dos pasan la validacion, y `reservado` queda en 120 sobre
    # una existencia de 100 -- exactamente el caso que esta tabla existe para
    # evitar. El candado va sobre la fila de la ubicacion, que es lo unico estable
    # que todas las reservas de esa bodega comparten: serializa las reservas de
    # una bodega entre si y no toca las de las demas.
    #
    # `_comprobar_serie_libre` ya razonaba sobre esta misma carrera; esta no.
    UbicacionInventario.objects.select_for_update().filter(
        pk=ubicacion.pk
    ).first()

    if serie:
        # Una serie reservada esta reservada una vez. El constraint lo garantiza;
        # esto da el mensaje util antes de que Postgres tire IntegrityError.
        ya = ReservaDeMaterial.objects.filter(
            org=org, material=material, serie=serie, resuelta_en__isnull=True
        ).first()
        if ya is not None:
            raise ReservaInvalida(
                f"La serie {serie} ya esta reservada"
                + (f" para la orden {ya.orden_id}." if ya.orden_id else ".")
            )

    disponible = libre(ubicacion, material)
    if cant > disponible:
        raise ReservaInvalida(
            f"No alcanza: en '{ubicacion.nombre}' quedan "
            f"{a_texto(disponible)} libres de {material.codigo} y se piden "
            f"{a_texto(cant)}. Hay "
            f"{a_texto(existencia(ubicacion, material))} en total, "
            f"{a_texto(reservado(ubicacion, material))} ya comprometidos."
        )

    return ReservaDeMaterial.objects.create(
        org=org, ubicacion=ubicacion, material=material, cantidad=cant,
        serie=serie, orden=orden, reservada_por=reservada_por,
        vence_en=vence_en, motivo=motivo,
    )


@transaction.atomic
def liberar(reserva, *, motivo="", desenlace=ReservaDeMaterial.LIBERADA,
            movimiento=None):
    """Una reserva deja de estar activa. La fila NO se borra.

    Marcar en vez de borrar es lo que permite contestar "por que faltaron ONT el
    martes": las reservas liberadas de ese dia siguen ahi, con quien las hizo y
    por que se cayeron.
    """
    if reserva.resuelta_en is not None:
        return reserva
    reserva.resuelta_en = timezone.now()
    reserva.desenlace = desenlace
    reserva.movimiento = movimiento
    if motivo:
        reserva.motivo = (reserva.motivo + "\n" + motivo).strip()
    reserva.save(update_fields=["resuelta_en", "desenlace", "movimiento",
                                "motivo", "updated_at"])
    return reserva


@transaction.atomic
def consumir_reservas(*, org, ubicacion, material, cantidad, serie="",
                      movimiento=None, orden=None, para=None) -> list:
    """Lo que se despacho deja de estar comprometido.

    `para` (28/10/2026): a quien se le despacha. Dentro de cada grupo se cierra
    primero la reserva apartada A SU NOMBRE (`reservada_por`): el Supervisor
    reserva las ONT del dia a nombre del lider de cada cuadrilla, y cuando uno
    escanea la suya no puede cerrarse la del otro solo por ser mas antigua.
    Una reserva comun la hace alguien de bodega, que no es quien recibe: para
    esas nada cambia.

    EL DEFECTO QUE ESTO ARREGLA, MEDIDO EL 28/09/2026
    -------------------------------------------------
    `ReservaDeMaterial.CONSUMIDA` existia en el modelo y ningun codigo de
    produccion lo escribia nunca. Consecuencia: se reservan 10, se despachan esos
    10, la existencia baja a 90 y `reservado` sigue diciendo 10. `libre` contesta
    80 cuando hay 90, el mismo material queda descontado dos veces, y el error es
    PERMANENTE porque nada vuelve a mirar esa reserva -- ni `vencer_reservas`, que
    solo toca las que tienen plazo.

    COMO SE ELIGE CUAL RESERVA SE CIERRA
    La mas antigua primero: es la que llevaba mas tiempo bloqueando material, y
    cerrar la mas nueva dejaria viva una promesa que nadie va a cumplir. Si la
    reserva es mas grande que lo despachado se REDUCE en vez de cerrarse -- una
    reserva de 50 de la que salieron 10 sigue comprometiendo 40, y cerrarla
    entera liberaria material que sigue prometido. Reducir una reserva es
    legitimo justamente porque una reserva no es un hecho ocurrido: es una
    promesa, y se anota por que cambio.

    Con serie se busca primero la reserva de ESA serie. Si no hay, se usa una
    generica del mismo material: reservar "una ONT" y despachar la ONT con serie
    tal es cumplir esa reserva, no otra distinta.

    LO QUE SE APARTO PARA UNA ORDEN NO SE CONSUME POR CUALQUIER DESPACHO
    -------------------------------------------------------------------
    Medido el 02/10/2026, al ir a conectar las reservas por orden desde el CRM.
    `ReservaDeMaterial` acepta una `orden` desde siempre y esta funcion la
    ignoraba: elegia por ubicacion y material, la mas antigua primero.

    Consecuencia, si hubiera reservas por orden: la bodega aparta 100 m para la
    OT-1843 y 50 para la OT-1844; sale un DESPACHO DE KIT --que por decision
    congelada no nombra ninguna orden, porque el kit es a la custodia del tecnico
    y no a un trabajo-- y se cierra la reserva de la 1843. El bloque
    `comprometido` de la ficha diria lo contrario de la realidad, y el ajuste
    quedaria escrito en el libro como un hecho.

    Por eso el ambito ahora es explicito:

      sin `orden`  -- solo las reservas SIN orden. Un despacho de kit no puede
                      cumplir una promesa hecha para un trabajo concreto.
      con `orden`  -- primero las de ESA orden; si no alcanzan, las genericas.
                      Mismo criterio que la serie, por la misma razon: cumplir lo
                      especifico antes que lo generico, nunca al reves.
    """
    restante = Decimal(str(cantidad))
    # `select_for_update` por la misma razon que en `reservar`: dos despachos del
    # mismo material a la vez podrian cerrar LA MISMA reserva cada uno y bajar
    # `reservado` dos veces por un solo compromiso. `liberar` es idempotente, pero
    # decide mirando el objeto que ya tiene en memoria, y ahi la carrera ya paso.
    activas = ReservaDeMaterial.objects.select_for_update().filter(
        org=org, ubicacion=ubicacion, material=material, resuelta_en__isnull=True
    )

    # El ambito, antes que nada: ver el encabezado. `orden__isnull=True` no es
    # una optimizacion, es la garantia de que un despacho de kit no se lleve por
    # delante lo apartado para un trabajo.
    if orden is None:
        activas = activas.filter(orden__isnull=True)
    else:
        activas = activas.filter(Q(orden=orden) | Q(orden__isnull=True))

    def _ordenadas(qs):
        """Primero las de ESTA orden, despues las genericas; dentro de cada
        grupo, primero las apartadas para quien recibe (`para`) y despues la
        mas antigua. Cumplir lo especifico antes que lo generico."""
        def clave(r):
            ajena = para is not None and r.reservada_por_id != para.id
            return (ajena, r.created_at)

        todas = list(qs)
        propias = sorted([r for r in todas if r.orden_id], key=clave)
        genericas = sorted([r for r in todas if not r.orden_id], key=clave)
        return propias + genericas

    if serie:
        de_la_serie = _ordenadas(activas.filter(serie=serie))
        candidatas = de_la_serie or _ordenadas(activas.filter(serie=""))
    else:
        candidatas = _ordenadas(activas.filter(serie=""))

    tocadas = []
    for reserva in candidatas:
        if restante <= CERO:
            break
        if reserva.cantidad <= restante:
            restante -= reserva.cantidad
            tocadas.append(liberar(
                reserva, desenlace=ReservaDeMaterial.CONSUMIDA,
                movimiento=movimiento,
                motivo="Se despacho y dejo de estar comprometido.",
            ))
        else:
            antes = reserva.cantidad
            reserva.cantidad = antes - restante
            reserva.motivo = (
                reserva.motivo
                + f" Se despacharon {restante} de {antes}: la reserva "
                + f"queda en {reserva.cantidad}."
            ).strip()
            reserva.save(update_fields=["cantidad", "motivo", "updated_at"])
            restante = CERO
            tocadas.append(reserva)
    return tocadas


def vencer_reservas(org) -> list:
    """Las reservas pasadas de plazo dejan de bloquear material.

    Sin esto una orden que se cayo deja material comprometido para siempre, y el
    que la reservo ya se fue a su casa. Es el mismo criterio que T20 del proyecto
    aplica a las acciones pendientes: un plazo vencido es un desenlace, no un
    limbo.

    NO libera las que no tienen plazo: una reserva sin `vence_en` es una decision
    de quien la hizo, y vencerla por una regla que nadie declaro seria romper una
    promesa por cuenta propia.
    """
    ahora = timezone.now()
    vencidas = []
    for r in ReservaDeMaterial.objects.filter(
        org=org, resuelta_en__isnull=True, vence_en__lt=ahora
    ):
        vencidas.append(liberar(
            r, desenlace=ReservaDeMaterial.VENCIDA,
            motivo=f"Vencio el plazo ({r.vence_en.isoformat()}) sin despacharse.",
        ))
    return vencidas


#: Cuantas horas se le dan, como maximo, a una reserva que no tenia plazo.
HORAS_MAXIMAS_DE_PLAZO = 24 * 30


def poner_plazo(ubicacion, horas: int, *, por=None) -> list:
    """A las reservas ACTIVAS de esta ubicacion que no tienen plazo, se les pone
    uno: vencen dentro de `horas`. Devuelve las que cambiaron (02/12/2026).

    POR QUE: una reserva sin plazo no vence nunca (`vencer_reservas` solo toca
    las que tienen, a proposito: el plazo lo decide una persona). Medido en
    produccion: 13 reservas activas en una bodega, todas sin plazo, tenian
    TODAS sus ONU apartadas. Esto no vence ninguna por su cuenta: lo decide
    quien aprieta el boton, que es la misma persona que podria liberarlas una
    por una. Queda escrito en cada una quien se lo puso y cuando vence.
    """
    horas = int(horas)
    if horas < 1 or horas > HORAS_MAXIMAS_DE_PLAZO:
        raise ReservaInvalida(
            f"El plazo va de 1 hora a {HORAS_MAXIMAS_DE_PLAZO // 24} dias.")
    vence = timezone.now() + timedelta(hours=horas)
    quien = (getattr(getattr(por, "user", None), "name", "") or "").strip() or "alguien de bodega"
    cambiadas = []
    with transaction.atomic():
        for r in ReservaDeMaterial.objects.select_for_update().filter(
                ubicacion=ubicacion, resuelta_en__isnull=True, vence_en__isnull=True):
            r.vence_en = vence
            r.motivo = (r.motivo + f"\n{quien} le puso plazo: vence en {horas} h.").strip()
            r.save(update_fields=["vence_en", "motivo", "updated_at"])
            cambiadas.append(r)
    return cambiadas


def reservas_de(ubicacion, *, solo_activas: bool = True) -> list[dict]:
    """Que hay comprometido en esta ubicacion, y para que."""
    qs = ReservaDeMaterial.objects.filter(ubicacion=ubicacion).select_related(
        "material", "orden"
    )
    if solo_activas:
        qs = qs.filter(resuelta_en__isnull=True)
    return [{
        "id": str(r.id),
        "material": r.material.codigo,
        "nombre": r.material.nombre,
        "cantidad": str(r.cantidad.quantize(PRECISION)),
        "serie": r.serie,
        "orden": str(r.orden_id) if r.orden_id else None,
        "vence_en": r.vence_en.isoformat() if r.vence_en else None,
        "activa": r.activa,
        "desenlace": r.desenlace,
    } for r in qs]


# ---------------------------------------------------------------------------
# Traslados entre ubicaciones internas
# ---------------------------------------------------------------------------

@transaction.atomic
def trasladar(*, org, ubicacion_origen, ubicacion_destino, lineas,
              profile=None, motivo="", referencia=""):
    """Bodega -> bodega, o bodega -> vehiculo. El material cambia de sitio.

    Es el movimiento mas simple de todos y el que hace util tener mas de una
    bodega: sin traslado, dos bodegas son dos sistemas separados.

    Se valida igual que un despacho --una serie no puede salir de donde no
    esta-- porque tampoco ocurrio todavia.
    """
    if ubicacion_origen is None or ubicacion_destino is None:
        raise DespachoInvalido("Un traslado necesita origen y destino.")
    if ubicacion_origen.id == ubicacion_destino.id:
        raise DespachoInvalido(
            "El origen y el destino son la misma ubicacion: eso no es un "
            "traslado."
        )

    movimientos = []
    for i, linea in enumerate(lineas):
        material = linea["material"]
        serie = (linea.get("serie") or "").strip()
        cant = Decimal("1") if serie else Decimal(str(linea.get("cantidad") or 0))
        if cant <= CERO:
            raise DespachoInvalido(
                f"La linea {i + 1} ({material.codigo}) no dice cuanto se traslada."
            )
        if serie:
            from campo.services.inventario import _comprobar_serie_libre
            _comprobar_serie_libre(org, material, serie, ubicacion_origen)

        mov = MovimientoDeMaterial.objects.create(
            org=org, profile=profile, material=material,
            tipo=MovimientoDeMaterial.TRASLADO,
            cantidad=cant, serie=serie,
            ubicacion_origen=ubicacion_origen,
            ubicacion_destino=ubicacion_destino,
            idempotency_key=_clave_de_hecho(
                "traslado", referencia, org.id, ubicacion_origen.id,
                ubicacion_destino.id, i, material.id, serie or cant),
            motivo=motivo,
        )
        movimientos.append(mov)
        if serie:
            _mover_activo(activo_de(org, material, serie), ubicacion_destino, mov)
    return movimientos


# ---------------------------------------------------------------------------
# Conteo fisico
# ---------------------------------------------------------------------------

@transaction.atomic
def abrir_conteo(*, org, ubicacion, contado_por=None, notas=""):
    """Empieza un conteo. Uno por ubicacion a la vez."""
    ya = ConteoFisico.objects.filter(
        org=org, ubicacion=ubicacion, estado=ConteoFisico.BORRADOR
    ).first()
    if ya is not None:
        raise ConteoInvalido(
            f"Ya hay un conteo abierto de '{ubicacion.nombre}' desde "
            f"{ya.iniciado_en.date()}. Cerralo o descartalo antes de abrir otro: "
            f"dos conteos abiertos producen dos verdades sobre lo mismo."
        )
    return ConteoFisico.objects.create(
        org=org, ubicacion=ubicacion, contado_por=contado_por, notas=notas
    )


def anotar_conteo(conteo, *, material, cantidad, motivo=""):
    """Lo que se conto de un material. Se puede corregir mientras es borrador."""
    if conteo.estado != ConteoFisico.BORRADOR:
        raise ConteoInvalido(
            "Este conteo esta cerrado: sus numeros ya produjeron ajustes y "
            "cambiarlos ahora reescribiria la historia. Abri uno nuevo."
        )
    linea, _ = LineaDeConteo.objects.update_or_create(
        conteo=conteo, material=material,
        defaults={"cantidad_contada": Decimal(str(cantidad)), "motivo": motivo},
    )
    return linea


@transaction.atomic
def anotar_lote(conteo, lineas):
    """La planilla entera de una vez (02/12/2026).

    Contar una bodega es recorrerla con la lista en la mano: son quince o
    veinte materiales, y anotarlos de a uno --una llamada, una recarga y un
    formulario vacío por material-- es lo que hacía que nadie contara.

    `lineas` es una lista de `{"material", "cantidad", "motivo"}`. Una cantidad
    `None` QUITA lo anotado de ese material: alguien escribió un número, se dio
    cuenta de que era otro estante y borró la casilla. Todo o nada: una línea
    con una cantidad negativa no deja guardadas las anteriores a medias.

    Devuelve `(anotadas, quitadas)`.
    """
    if conteo.estado != ConteoFisico.BORRADOR:
        raise ConteoInvalido(
            "Este conteo esta cerrado: sus numeros ya produjeron ajustes y "
            "cambiarlos ahora reescribiria la historia. Abri uno nuevo."
        )
    anotadas = quitadas = 0
    for l in lineas:
        material = l["material"]
        cantidad = l.get("cantidad")
        if cantidad is None:
            quitadas += LineaDeConteo.objects.filter(
                conteo=conteo, material=material
            ).delete()[0]
            continue
        cantidad = Decimal(str(cantidad))
        if cantidad < CERO:
            raise ConteoInvalido(
                f"'{material.nombre}': lo contado no puede ser negativo. Si no "
                f"hay ninguno, es 0."
            )
        anotar_conteo(conteo, material=material, cantidad=cantidad,
                      motivo=(l.get("motivo") or "").strip())
        anotadas += 1
    return anotadas, quitadas


@transaction.atomic
def descartar_conteo(conteo):
    """Tira un borrador entero (02/12/2026).

    El mensaje de `abrir_conteo` decía «cerralo o descartalo» y no había cómo
    descartar: un conteo abierto por error trababa esa ubicación para siempre,
    o obligaba a cerrarlo y escribir ajustes que nadie quería.

    Solo un BORRADOR: todavía no escribió nada en el libro, así que borrarlo no
    pierde ningún hecho. Uno cerrado ya produjo ajustes y es historia.
    """
    if conteo.estado != ConteoFisico.BORRADOR:
        raise ConteoInvalido(
            "Un conteo cerrado no se descarta: ya escribio sus ajustes en el "
            "libro. Si estaba mal, abri un conteo nuevo de esa ubicacion."
        )
    conteo.lineas.all().delete()
    conteo.delete()


@transaction.atomic
def cerrar_conteo(conteo, *, profile=None):
    """Congela las diferencias y escribe un AJUSTE por cada una.

    Devuelve `(lineas, ajustes)`. Una linea que cuadra no genera movimiento, y eso
    se ve en que su `ajuste` queda vacio: el conteo dice tambien lo que estaba
    bien, que es informacion.
    """
    #  Adentro y no arriba: `materiales` importa este modulo, y un
    #  import arriba cerraria el ciclo. Ver `saldo_de`.
    from campo.services.materiales import a_texto

    if conteo.estado != ConteoFisico.BORRADOR:
        raise ConteoInvalido("Este conteo ya estaba cerrado.")

    lineas = list(conteo.lineas.select_related("material"))
    if not lineas:
        raise ConteoInvalido(
            "Un conteo sin lineas no se puede cerrar: no dice nada sobre la "
            "bodega, y cerrarlo dejaria constancia de que se conto cuando no."
        )

    ajustes = []
    for linea in lineas:
        material = linea.material
        # Se congela lo que el sistema decia AHORA, no lo que dira despues. Si se
        # recalculara al leer, la diferencia cambiaria sola con cada movimiento
        # posterior y el conteo dejaria de ser un hecho.
        segun_sistema = existencia(conteo.ubicacion, material)
        linea.existencia_sistema = segun_sistema
        diferencia = linea.cantidad_contada - segun_sistema

        if diferencia != CERO:
            # El ajuste entra al libro como cualquier movimiento, con direccion.
            # Sobra material -> entra a la ubicacion; falta -> sale de ella.
            entra = diferencia > CERO
            ajuste = MovimientoDeMaterial.objects.create(
                org=conteo.org,
                profile=profile or conteo.contado_por,
                material=material,
                tipo=MovimientoDeMaterial.AJUSTE,
                cantidad=abs(diferencia),
                ubicacion_origen=None if entra else conteo.ubicacion,
                ubicacion_destino=conteo.ubicacion if entra else None,
                idempotency_key=_clave("conteo", conteo.org_id, conteo.id,
                                       material.id),
                motivo=(
                    f"Conteo fisico del {conteo.iniciado_en.date()}: contado "
                    f"{a_texto(linea.cantidad_contada)}, el sistema decia "
                    f"{a_texto(segun_sistema)}. "
                    f"Diferencia {a_texto(diferencia)}."
                    + (f" Motivo de quien conto: {linea.motivo}"
                       if linea.motivo else
                       " SIN MOTIVO DECLARADO: la diferencia quedo sin explicar.")
                ),
            )
            linea.ajuste = ajuste
            ajustes.append(ajuste)

        linea.save(update_fields=["existencia_sistema", "ajuste", "updated_at"])

    conteo.estado = ConteoFisico.CERRADO
    conteo.cerrado_en = timezone.now()
    conteo.save(update_fields=["estado", "cerrado_en", "updated_at"])
    return lineas, ajustes


# ---------------------------------------------------------------------------
# FASE 3 -- compras y costo
# ---------------------------------------------------------------------------

@transaction.atomic
def registrar_compra(*, org, ubicacion_destino, lineas, proveedor=None,
                     referencia="", moneda="COP", recibida_por=None, notas=""):
    """Un lote que llego: crea la compra y una ENTRADA por linea, con su costo.

    `lineas`: [{material, cantidad, serie, costo_unitario}]

    Es la unica via por la que entra un costo al sistema. Y es una `entrada` del
    libro comun, no un movimiento de otra clase: la existencia sigue saliendo de
    la misma resta.
    """
    if ubicacion_destino is None:
        raise DespachoInvalido("Una compra necesita decir a que bodega entra.")
    if not lineas:
        raise DespachoInvalido("Una compra sin lineas no es una compra.")

    compra = Compra.objects.create(
        org=org, proveedor=proveedor, referencia=referencia, moneda=moneda,
        recibida_por=recibida_por, notas=notas,
    )

    movimientos = []
    for i, linea in enumerate(lineas):
        material = linea["material"]
        serie = (linea.get("serie") or "").strip()
        cant = Decimal("1") if serie else Decimal(str(linea.get("cantidad") or 0))
        if cant <= CERO:
            raise DespachoInvalido(
                f"La linea {i + 1} ({material.codigo}) no dice cuanto llego."
            )
        costo = linea.get("costo_unitario")
        mov = MovimientoDeMaterial.objects.create(
            org=org, profile=recibida_por, material=material,
            tipo=MovimientoDeMaterial.ENTRADA,
            cantidad=cant, serie=serie,
            ubicacion_origen=None,
            ubicacion_destino=ubicacion_destino,
            costo_unitario=Decimal(str(costo)) if costo is not None else None,
            compra=compra,
            idempotency_key=_clave_de_hecho("compra", referencia, org.id, i,
                                            material.id, serie or cant),
            motivo=f"Compra {referencia}" if referencia else "Compra",
        )
        movimientos.append(mov)
        if serie:
            _mover_activo(activo_de(org, material, serie), ubicacion_destino, mov)
    return compra, movimientos


def costo_promedio(org, material) -> Decimal | None:
    """Promedio PONDERADO de lo que costo este material al entrar.

    Se declara el metodo a proposito: no es FIFO ni LIFO, y los tres dan numeros
    distintos sobre los mismos datos. Elegir uno sin decirlo es la forma mas
    facil de que dos informes no cuadren y nadie sepa por que.

    Devuelve `None` cuando ninguna entrada trae costo -- que es distinto de cero.
    Cero diria que es gratis.
    """
    filas = MovimientoDeMaterial.objects.filter(
        org=org, material=material, tipo=MovimientoDeMaterial.ENTRADA,
        costo_unitario__isnull=False,
    ).values_list("cantidad", "costo_unitario")
    total_cant = CERO
    total_valor = CERO
    for cant, costo in filas:
        total_cant += cant
        total_valor += cant * costo
    if total_cant == CERO:
        return None
    return (total_valor / total_cant).quantize(Decimal("0.0001"))


def valorizacion(ubicacion) -> dict:
    """Cuanto vale lo que hay en esta ubicacion, y de que no se sabe.

    LO QUE NO SE PUEDE VALORIZAR SE NOMBRA. Un material sin costo conocido no se
    cuenta como cero: se lista aparte, con su cantidad. Un total que se come en
    silencio lo que no sabe valorizar es la forma mas rapida de que alguien tome
    una decision con un numero que parece completo y no lo es.
    """
    from campo.services.inventario import existencias_de

    total = CERO
    con_costo = []
    sin_costo = []
    for fila in existencias_de(ubicacion):
        material = MaterialCatalogo.objects.get(id=fila["material_id"])
        cant = Decimal(fila["existencia"])
        costo = costo_promedio(ubicacion.org, material)
        if costo is None:
            sin_costo.append({**fila, "costo_unitario": None, "valor": None})
            continue
        valor = (cant * costo).quantize(Decimal("0.01"))
        total += valor
        con_costo.append({**fila, "costo_unitario": str(costo), "valor": str(valor)})

    return {
        "ubicacion": {"id": str(ubicacion.id), "nombre": ubicacion.nombre},
        "total": str(total.quantize(Decimal("0.01"))),
        "materiales": con_costo,
        # Nombrado, no absorbido.
        "sin_costo_conocido": sin_costo,
        "advertencia": (
            f"{len(sin_costo)} material(es) sin costo conocido no entran en el "
            f"total." if sin_costo else ""
        ),
    }


# ---------------------------------------------------------------------------
# Reportes
# ---------------------------------------------------------------------------

def consumo_por_material(org, *, desde=None, hasta=None) -> list[dict]:
    """En que se fue el material. Ordenado por lo que mas se consumio.

    Cuenta por `ocurrido_en` y no por `created_at`: lo que importa es cuando paso
    en la calle, no cuando llego el dato. Un movimiento sin señal puede llegar
    horas despues y agruparlo por el dia en que sincronizo pondria el consumo del
    martes en el miercoles.
    """
    qs = MovimientoDeMaterial.objects.filter(
        org=org, tipo=MovimientoDeMaterial.CONSUMO
    ).exclude(estado=MovimientoDeMaterial.CONFLICTO)
    #  «Hasta el 18» incluye el 18 (18/10/2026): leido como las 00:00 dejaba
    #  afuera justo el ultimo dia del rango.
    qs = _rango(qs, "ocurrido_en", desde, hasta)

    filas = (
        qs.values("material__codigo", "material__nombre", "material__unidad")
        .annotate(total=Sum("cantidad"))
        .order_by("-total")
    )
    salida = []
    for f in filas:
        salida.append({
            "codigo": f["material__codigo"],
            "nombre": f["material__nombre"],
            "unidad": f["material__unidad"],
            "consumido": str(Decimal(f["total"]).quantize(PRECISION)),
        })
    return salida


def consumo_por_tecnico(org, *, desde=None, hasta=None) -> list[dict]:
    """Quien consumio cuanto. Para una conversacion, no para un ranking.

    Se devuelve tal cual y sin "eficiencia" calculada: dos tecnicos con distinto
    tipo de trabajo no son comparables por metros de fibra, y un numero que
    parece comparable se usa como si lo fuera.
    """
    from campo.services.inventario import nombre_de

    qs = MovimientoDeMaterial.objects.filter(
        org=org, tipo=MovimientoDeMaterial.CONSUMO, profile__isnull=False
    ).exclude(estado=MovimientoDeMaterial.CONFLICTO)
    #  «Hasta el 18» incluye el 18 (18/10/2026): leido como las 00:00 dejaba
    #  afuera justo el ultimo dia del rango.
    qs = _rango(qs, "ocurrido_en", desde, hasta)

    por_persona = {}
    for mov in qs.select_related("profile__user", "material"):
        clave = str(mov.profile_id)
        entrada = por_persona.setdefault(clave, {
            "profile": clave,
            "nombre": nombre_de(mov.profile),
            "materiales": {},
        })
        m = entrada["materiales"].setdefault(mov.material.codigo, CERO)
        entrada["materiales"][mov.material.codigo] = m + mov.cantidad

    salida = []
    for entrada in por_persona.values():
        salida.append({
            "profile": entrada["profile"],
            "nombre": entrada["nombre"],
            "materiales": [
                {"codigo": c, "consumido": str(v.quantize(PRECISION))}
                for c, v in sorted(entrada["materiales"].items())
            ],
        })
    return sorted(salida, key=lambda e: e["nombre"])


def _tapar(texto):
    from operaciones.lectura_de_ticket import tapar

    return tapar(texto or "")


def descuadres_abiertos(org) -> list[dict]:
    """Los movimientos que quedaron en descuadre o conflicto.

    Es la lista que alguien tiene que mirar, y por eso existe como consulta y no
    como un numero en un tablero: un contador de descuadres se mira una vez y se
    ignora; una lista con el material, la persona y el motivo se puede resolver.
    """
    qs = MovimientoDeMaterial.objects.filter(
        org=org,
        estado__in=(MovimientoDeMaterial.DESCUADRE, MovimientoDeMaterial.CONFLICTO),
    ).select_related("material", "profile__user").order_by("-ocurrido_en")

    from campo.services.inventario import nombre_de
    return [{
        "id": str(m.id),
        "en": m.ocurrido_en.isoformat() if m.ocurrido_en else None,
        "estado": m.estado,
        "tipo": m.tipo,
        "material": m.material.codigo,
        "cantidad": str(m.cantidad.quantize(PRECISION)),
        "serie": m.serie,
        "persona": nombre_de(m.profile) if m.profile_id else None,
        "motivo": m.motivo,
        #  Texto libre del tecnico: viaja TAPADO (celular, documento, correo).
        #  Le sirve a quien resuelve el descuadre, y antes llegaba crudo al
        #  navegador de cualquier sesion de campo (auditoria de custodia, P2).
        "motivo_tecnico": _tapar(m.motivo_tecnico),
    } for m in qs]


# ---------------------------------------------------------------------------
# Lo que el tecnico escribe y la oficina no veia (18/10/2026)
# ---------------------------------------------------------------------------
#
# Los pedidos a bodega, las explicaciones de un faltante y el acta del cierre
# de jornada se guardaban y ninguna pantalla de la web los mostraba: el pedido
# llegaba solo si la empresa tenia un canal de avisos configurado, y la
# explicacion de por que faltaban tres conectores quedaba escrita sin que
# nadie en la oficina pudiera leerla. El texto libre viaja TAPADO, como el de
# los descuadres.

#: Cuantas filas devuelve cada uno. Es una lista para revisar, no un archivo.
LIMITE_DE_FILAS = 200


def _rango(qs, campo, desde, hasta):
    """`hasta` sin hora cuenta el dia entero.

    «Hasta el 18» es hasta el final del 18. Leido como las 00:00 dejaba ese
    dia afuera, que es justo el que alguien acaba de pedir.
    """
    from datetime import timedelta

    if desde:
        qs = qs.filter(**{f"{campo}__gte": desde})
    if hasta:
        if (hasta.hour, hasta.minute, hasta.second, hasta.microsecond) == (0, 0, 0, 0):
            qs = qs.filter(**{f"{campo}__lt": hasta + timedelta(days=1)})
        else:
            qs = qs.filter(**{f"{campo}__lte": hasta})
    return qs


def _numero(valor) -> str:
    return format(Decimal(str(valor)).normalize(), "f") if valor is not None else "0"


def pedidos_a_bodega(org, *, desde=None, hasta=None) -> list[dict]:
    """Lo que los tecnicos pidieron a bodega, el mas nuevo primero."""
    from campo.models import PedidoDeMaterial
    from campo.services.inventario import nombre_de

    qs = _rango(PedidoDeMaterial.objects.filter(org=org), "created_at", desde, hasta)
    return [{
        "id": str(p.id),
        "en": p.created_at.isoformat() if p.created_at else None,
        "estado": p.estado,
        "material": p.material.codigo,
        "material_nombre": p.material.nombre,
        "cantidad": _numero(p.cantidad),
        "unidad": p.material.unidad,
        "persona": nombre_de(p.profile) if p.profile_id else None,
        "orden_numero": p.orden.numero if p.orden_id else None,
        #  El id viaja para que «OT-n» sea un enlace a la pagina de la orden
        #  (12/11/2026): con el numero solo, la pantalla no tiene a donde ir.
        "orden_id": str(p.orden_id) if p.orden_id else None,
        "motivo": _tapar(p.motivo),
        "resuelto_por": nombre_de(p.resuelto_por) if p.resuelto_por_id else None,
        "resuelto_en": p.resuelto_en.isoformat() if p.resuelto_en else None,
        "nota_de_bodega": _tapar(p.nota_de_bodega),
    } for p in qs.select_related("material", "profile__user", "orden",
                                 "resuelto_por__user")
                 .order_by("-created_at")[:LIMITE_DE_FILAS]]


def faltantes_explicados(org, *, desde=None, hasta=None) -> list[dict]:
    """Lo que el tecnico dijo que no tenia, y por que."""
    from campo.models import IncidenciaDeMaterial
    from campo.services.inventario import nombre_de

    tipos = dict(IncidenciaDeMaterial.TIPOS)
    qs = _rango(IncidenciaDeMaterial.objects.filter(org=org), "ocurrido_en", desde, hasta)
    return [{
        "id": str(i.id),
        "en": i.ocurrido_en.isoformat() if i.ocurrido_en else None,
        "tipo": i.tipo,
        "tipo_texto": tipos.get(i.tipo, i.tipo),
        "material": i.material.codigo,
        "material_nombre": i.material.nombre,
        "cantidad": _numero(i.cantidad),
        "unidad": i.material.unidad,
        "serie": i.serie,
        "persona": nombre_de(i.profile) if i.profile_id else None,
        "motivo": _tapar(i.motivo),
        #  La jornada que cerro con esta explicacion, si ya cerro.
        "jornada": i.acta.jornada.isoformat() if i.acta_id else None,
    } for i in qs.select_related("material", "profile__user", "acta")
                 .order_by("-ocurrido_en")[:LIMITE_DE_FILAS]]


def cierres_de_jornada(org, *, desde=None, hasta=None) -> list[dict]:
    """Las actas firmadas, con los numeros que se congelaron ese dia.

    Se muestra el resumen GUARDADO, no uno recalculado: el acta es lo que se
    acordo ese dia, y recalcularla contaria otra historia si algo cambio
    despues.
    """
    from campo.models import ActaDeDevolucion
    from campo.services.inventario import nombre_de

    qs = ActaDeDevolucion.objects.filter(org=org, estado=ActaDeDevolucion.CONFIRMADA)
    if desde:
        qs = qs.filter(jornada__gte=desde.date())
    if hasta:
        qs = qs.filter(jornada__lte=hasta.date())
    salida = []
    for a in (qs.select_related("profile__user", "recibida_por__user")
                .order_by("-jornada", "-confirmada_en")[:LIMITE_DE_FILAS]):
        resumen = a.resumen or {}
        salida.append({
            "id": str(a.id),
            "jornada": a.jornada.isoformat(),
            "persona": nombre_de(a.profile) if a.profile_id else None,
            "confirmada_en": a.confirmada_en.isoformat() if a.confirmada_en else None,
            "recibida_por": nombre_de(a.recibida_por) if a.recibida_por_id else None,
            "ordenes": resumen.get("ordenes") or {},
            "por_unidad": (resumen.get("material") or {}).get("por_unidad") or [],
            "materiales": [
                {k: d.get(k) for k in ("codigo", "nombre", "unidad", "entregado",
                                       "consumido", "esperado_devolver", "devuelto",
                                       "diferencia")}
                for d in resumen.get("detalle") or [] if isinstance(d, dict)
            ],
            "notas": _tapar(a.notas),
        })
    return salida


def entregas_a_tecnicos(org, *, desde=None, hasta=None) -> list[dict]:
    """Cada acta de entrega: lo que salio de una bodega hacia un tecnico.

    Pedido del usuario el 28/10/2026: «¿donde puedo ver el registro de lo
    entregado a los tecnicos? Se tiene que guardar por entrega». Se guardaba
    desde siempre --cada despacho deja su acta (`EntregaDeKit`), sus lineas
    (`ItemDeKit`) y sus movimientos--, pero ninguna pantalla la mostraba.

    Se muestra el acta TAL COMO QUEDO, no un recalculo. Las fechas se cortan en
    el dia de la EMPRESA: una entrega a las 20:00 de Bogota es de ese dia, no
    del siguiente en UTC. La bodega sale de los movimientos del despacho: desde
    el 28/10/2026 llevan el id de la entrega; antes, solo el acta si tenia.
    """
    import datetime as dt

    from campo.material_del_dia import PREFIJO_DE_ACTA
    from campo.models import EntregaDeKit, MovimientoDeMaterial
    from campo.reparto import _zona_de
    from campo.services.inventario import nombre_de

    zona = _zona_de(org)
    qs = EntregaDeKit.objects.filter(org=org)
    if desde:
        qs = qs.filter(entregado_en__gte=dt.datetime.combine(desde.date(), dt.time.min,
                                                            tzinfo=zona))
    if hasta:
        qs = qs.filter(entregado_en__lt=dt.datetime.combine(
            hasta.date() + dt.timedelta(days=1), dt.time.min, tzinfo=zona))
    entregas = list(qs.select_related("profile__user", "despachado_por__user")
                    .prefetch_related("items__material")
                    .order_by("-entregado_en")[:LIMITE_DE_FILAS])

    #  DE QUE BODEGA SALIO: los movimientos del despacho, por id de entrega o
    #  por acta. Una entrega vieja sin acta no se puede atar: se dice.
    ids = [str(e.id) for e in entregas]
    actas = [e.acta for e in entregas if e.acta]
    bodega_de = {}
    for datos, origen in (MovimientoDeMaterial.objects
                          .filter(org=org, tipo=MovimientoDeMaterial.DESPACHO)
                          .filter(Q(datos__entrega__in=ids) | Q(datos__acta__in=actas))
                          .values_list("datos", "ubicacion_origen__nombre")):
        datos = datos or {}
        if datos.get("entrega"):
            bodega_de.setdefault(datos["entrega"], origen)
        if datos.get("acta"):
            bodega_de.setdefault(("acta", datos["acta"]), origen)

    salida = []
    for e in entregas:
        salida.append({
            "id": str(e.id),
            "acta": e.acta,
            "entregado_en": e.entregado_en.astimezone(zona).isoformat(),
            "tecnico": nombre_de(e.profile) if e.profile_id else None,
            #  Las que cargo el Supervisor (fase 3 del material del dia) no
            #  tienen persona: lo dicen por su acta.
            "despachado_por": (nombre_de(e.despachado_por) if e.despachado_por_id
                               else "el Supervisor"
                               if (e.acta or "").startswith(PREFIJO_DE_ACTA)
                               else None),
            "bodega": bodega_de.get(str(e.id)) or bodega_de.get(("acta", e.acta)) or None,
            "confirmado_en": (e.confirmado_en.astimezone(zona).isoformat()
                              if e.confirmado_en else None),
            "lineas": [{"material": i.material.nombre, "unidad": i.material.unidad,
                        "cantidad": f"{i.cantidad.normalize():f}", "serie": i.serie}
                       for i in sorted(e.items.all(),
                                       key=lambda i: (i.material.nombre, i.serie))],
            "notas": _tapar(e.notas),
        })
    return salida


# ---------------------------------------------------------------------------
# Plantillas de kit
# ---------------------------------------------------------------------------

def plantillas_de(org, *, solo_activas: bool = True) -> list[dict]:
    """Las plantillas de esta empresa, listas para la pantalla.

    Cada una con sus lineas: son pocas y chicas, y traerlas por separado
    obligaria a una consulta por plantilla para pintar un desplegable.
    """
    qs = PlantillaDeKit.objects.filter(org=org)
    if solo_activas:
        qs = qs.filter(activa=True)
    salida = []
    for p in qs.prefetch_related("lineas__material"):
        salida.append({
            "id": str(p.id),
            "nombre": p.nombre,
            "descripcion": p.descripcion,
            "activa": p.activa,
            "lineas": [
                {
                    "material": l.material.codigo,
                    "nombre": l.material.nombre,
                    "clase": l.material.clase,
                    "unidad": l.material.unidad,
                    "es_serializado": l.material.es_serializado,
                    "cantidad": str(l.cantidad.quantize(PRECISION)),
                }
                for l in p.lineas.all()
            ],
        })
    return salida


@transaction.atomic
def guardar_plantilla(*, org, nombre, lineas, descripcion="", plantilla=None):
    """Crea o reescribe una plantilla. `lineas`: [{material, cantidad}].

    LAS LINEAS SE REEMPLAZAN ENTERAS, no se van parcheando. Una plantilla es
    una lista corta que alguien reescribe cuando cambia el kit; llevar el detalle
    de que linea se agrego o se quito seria un historial que nadie va a leer, y
    lo que de verdad importa --que salio ese dia-- ya queda en el acta de entrega.

    No guarda series: una plantilla dice "una ONT", nunca cual. Ver el modelo.
    """
    nombre = (nombre or "").strip()
    if not nombre:
        raise ConteoInvalido("Una plantilla necesita un nombre para poder elegirla.")

    limpias = []
    for i, linea in enumerate(lineas or []):
        material = linea["material"]
        cant = Decimal(str(linea.get("cantidad") or 0))
        if cant <= CERO:
            raise ConteoInvalido(
                f"La linea {i + 1} ({material.codigo}) no dice cuanto lleva el kit."
            )
        limpias.append((material, cant))

    if not limpias:
        raise ConteoInvalido(
            "Una plantilla sin materiales no sirve para armar una entrega."
        )

    vistos = set()
    for material, _ in limpias:
        if material.id in vistos:
            raise ConteoInvalido(
                f"{material.codigo} esta dos veces en la plantilla: poné la "
                f"cantidad total en una sola linea."
            )
        vistos.add(material.id)

    if plantilla is None:
        if PlantillaDeKit.objects.filter(org=org, nombre=nombre).exists():
            raise ConteoInvalido(f"Ya hay una plantilla que se llama «{nombre}».")
        plantilla = PlantillaDeKit.objects.create(
            org=org, nombre=nombre, descripcion=(descripcion or "").strip()
        )
    else:
        chocan = PlantillaDeKit.objects.filter(org=org, nombre=nombre).exclude(
            pk=plantilla.pk
        )
        if chocan.exists():
            raise ConteoInvalido(f"Ya hay otra plantilla que se llama «{nombre}».")
        plantilla.nombre = nombre
        plantilla.descripcion = (descripcion or "").strip()
        plantilla.save(update_fields=["nombre", "descripcion", "updated_at"])
        plantilla.lineas.all().delete()

    for material, cant in limpias:
        LineaDePlantilla.objects.create(
            plantilla=plantilla, material=material, cantidad=cant
        )
    return plantilla


@transaction.atomic
def desactivar_plantilla(plantilla):
    """Se desactiva, no se borra.

    Una plantilla que se deja de usar sigue explicando por que un despacho de
    hace tres meses llevaba lo que llevaba. Borrarla no libera nada -- son dos
    filas -- y si el nombre se necesita otra vez, se crea uno nuevo.
    """
    plantilla.activa = False
    plantilla.save(update_fields=["activa", "updated_at"])
    return plantilla
