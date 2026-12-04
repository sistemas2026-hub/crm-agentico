# -*- coding: utf-8 -*-
"""
El inventario: existencias, despacho y recepcion.

UNA SOLA FUNCION CALCULA EXISTENCIA, Y ES LA REGLA QUE ORDENA TODO
------------------------------------------------------------------
No hay columna de stock. La existencia de CUALQUIER ubicacion --una bodega, una
camioneta, la mochila de un tecnico-- sale de la misma resta:

    existencia(ubicacion, material) = SUM(destino = ubicacion)
                                    - SUM(origen  = ubicacion)

`saldo_de(tecnico)` de services/materiales.py es un caso particular de esto, no
otro calculo. Que sean dos codigos distintos es exactamente el defecto que se
evito al descartar los dos libros: el dia que difieran, nadie sabe cual de los
dos numeros es el bueno.

LO QUE SE VALIDA ANTES Y LO QUE NO
---------------------------------
`services/materiales.py` no valida para rechazar: valida para clasificar, porque
un consumo YA PASO en la calle y rechazarlo solo borraria el registro de que
paso. Este modulo tiene una excepcion y conviene entender por que no la
contradice:

    un consumo   ya paso: el conector esta ponchado  -> se clasifica
    un despacho  NO paso todavia: el material esta sobre el mostrador
                 -> es el UNICO acto del ciclo que se puede impedir a tiempo

Rechazar un despacho imposible no borra ningun hecho: evita que nazca uno falso.
Nada de lo ya ocurrido se bloquea jamas.
"""

from __future__ import annotations

import hashlib
import uuid
from decimal import Decimal

from django.db import transaction
from django.db.models import Sum

from campo.inventario import ActivoSerializado, UbicacionDeActivo, UbicacionInventario
from campo.models import (
    EntregaDeKit,
    IncidenciaDeMaterial,
    ItemDeKit,
    MaterialCatalogo,
    MovimientoDeMaterial,
)

CERO = Decimal("0")

#: La precision del DecimalField de `cantidad` (3 decimales). Se cuantiza al
#: presentar porque un `Sum` devuelve el Decimal que le sale --"40" o
#: "40.000" segun los operandos-- y un formato que varia obliga a cada
#: consumidor a normalizar. Un solo formato, predecible; como mostrarlo lo
#: decide la pantalla, que ya recibe `clase` y `unidad`.
PRECISION = Decimal("0.001")

#: Los movimientos que NO cuentan para una existencia. Un conflicto por
#: definicion no ocurrio --alguien mas ya habia consumido esa serie-- y contarlo
#: descuadraria la existencia de quien no hizo nada malo. Mismo criterio que
#: `movido_por` en services/materiales.py.
_NO_CUENTAN = (MovimientoDeMaterial.CONFLICTO,)


class DespachoInvalido(Exception):
    """Lo que se niega ANTES de que el material salga de la bodega.

    Lista corta a proposito: solo lo que todavia no paso y que, si pasara,
    dejaria el inventario afirmando algo falso sobre un objeto fisico.
    """


# ---------------------------------------------------------------------------
# Existencias
# ---------------------------------------------------------------------------

def saldos_de(ubicacion, material=None) -> dict:
    """{material_id: existencia} en esa ubicacion: LA cuenta de la existencia.

    Lo que entro menos lo que salio, sin los movimientos en conflicto. Es la
    unica aritmetica de existencia del sistema: `existencia` la pide para un
    material y `existencias_de` para todos.

    POR UBICACION Y NO POR MATERIAL (30/11/2026): `existencia` hacia dos
    consultas por material, y el material del dia la pedia por cada linea de
    cada kit de cada cuadrilla -- 168 consultas medidas al cargar Programacion.
    Agrupada, son dos por ubicacion. Un material sin movimientos que cuenten
    no aparece: vale CERO.
    """
    total: dict = {}
    for campo, signo in (("ubicacion_destino", 1), ("ubicacion_origen", -1)):
        filas = MovimientoDeMaterial.objects.filter(**{campo: ubicacion})
        if material is not None:
            filas = filas.filter(material=material)
        for material_id, suma in (
                filas.exclude(estado__in=_NO_CUENTAN)
                .order_by()
                .values("material_id")
                .annotate(total=Sum("cantidad"))
                .values_list("material_id", "total")):
            if suma is not None:
                total[material_id] = total.get(material_id, CERO) + signo * Decimal(suma)
    return total


def existencia(ubicacion, material) -> Decimal:
    """Cuanto de este material hay en esta ubicacion, ahora.

    Puede dar negativo, y que pueda es el punto: un negativo es justo lo que hay
    que poder ver. Taparlo con un `max(0, ...)` haria que el descuadre
    desapareciera de la pantalla sin haberse resuelto.
    """
    return saldos_de(ubicacion, material).get(material.id, CERO)


def existencias_de(ubicacion) -> list[dict]:
    """Una fila por material que haya pasado por esta ubicacion.

    Incluye los que quedaron en cero: que un material haya estado y ya no este
    es informacion, y esconderlo obliga a adivinar si nunca hubo o si se acabo.
    """
    ids = set(
        MovimientoDeMaterial.objects.filter(ubicacion_destino=ubicacion)
        .values_list("material_id", flat=True)
    ) | set(
        MovimientoDeMaterial.objects.filter(ubicacion_origen=ubicacion)
        .values_list("material_id", flat=True)
    )
    saldos = saldos_de(ubicacion)
    filas = []
    for material in MaterialCatalogo.objects.filter(id__in=ids):
        filas.append({
            "material_id": str(material.id),
            "codigo": material.codigo,
            "nombre": material.nombre,
            "categoria": material.categoria,
            "clase": material.clase,
            "unidad": material.unidad,
            # STRING y no Decimal: DRF serializa un Decimal como float, y un
            # float pierde precision justo donde este modulo la cuida --una
            # bobina se consume en metros con tres decimales--. Medido: 40.000
            # llegaba como 40.0 al JSON.
            "existencia": str(saldos.get(material.id, CERO).quantize(PRECISION)),
        })
    return sorted(filas, key=lambda f: (f["categoria"], f["nombre"]))


def ubicacion_de_tecnico(profile, org, *, crear: bool = True):
    """La custodia de una persona, que es una sola.

    Se crea al vuelo la primera vez que se le despacha algo: pedirle a alguien
    que cree la ubicacion antes de poder entregarle material seria un paso que
    no aporta y que se olvida.
    """
    existente = UbicacionInventario.objects.filter(
        org=org, tipo=UbicacionInventario.TECNICO, profile=profile
    ).first()
    if existente or not crear:
        return existente
    return UbicacionInventario.objects.create(
        org=org,
        tipo=UbicacionInventario.TECNICO,
        profile=profile,
        nombre=f"Custodia de {nombre_de(profile)}",
    )


def nombre_de(profile) -> str:
    """Como se llama una persona, para que la pantalla no muestre un UUID.

    El nombre NO esta en `Profile` --no tiene campo `name`-- sino en `User.name`.
    La primera version probaba `profile.name` y caia al `id`, asi que la pantalla
    decia "Custodia de 47905efd-4009-4861-91a9-4f29785d7f36". Se vio al abrirla,
    no al leer el codigo: para el compilador un UUID es un nombre perfectamente
    valido.

    El email es el ultimo recurso antes del id porque identifica a una persona
    real; el id no le dice nada a nadie.
    """
    user = getattr(profile, "user", None)
    return (
        (getattr(user, "name", "") or "").strip()
        or (getattr(user, "email", "") or "").strip()
        or str(getattr(profile, "id", "sin nombre"))
    )


# ---------------------------------------------------------------------------
# Activos serializados: donde esta cada aparato
# ---------------------------------------------------------------------------

def activo_de(org, material, serie: str, *, crear: bool = True):
    """La identidad de un aparato. Se da de alta al verlo por primera vez."""
    serie = (serie or "").strip()
    if not serie:
        return None
    existente = ActivoSerializado.objects.filter(
        org=org, material=material, serie=serie
    ).first()
    if existente or not crear:
        return existente
    return ActivoSerializado.objects.create(
        org=org, material=material, serie=serie
    )


def posicion_de(activo):
    """Donde esta este activo segun el indice. Puede no tener fila todavia."""
    return UbicacionDeActivo.objects.filter(activo=activo).first()


def posicion_recalculada(activo):
    """Donde deberia estar, reconstruido DESDE EL LIBRO.

    Es la contraparte de `posicion_de`, y existe para que las dos se puedan
    comparar. Sin esta funcion, `UbicacionDeActivo` seria un contador guardado
    con otro nombre: un dato que nadie puede verificar.
    """
    ultimo = (
        MovimientoDeMaterial.objects.filter(
            org=activo.org, material=activo.material, serie=activo.serie
        )
        .exclude(estado__in=_NO_CUENTAN)
        .order_by("-ocurrido_en", "-created_at")
        .first()
    )
    if ultimo is None:
        return None, None
    # El destino del ultimo movimiento ES la posicion. `None` es una posicion
    # legitima: se consumio, se instalo o se dio de baja.
    return ultimo.ubicacion_destino, ultimo


def _mover_activo(activo, ubicacion, movimiento) -> None:
    """Actualiza el indice en la MISMA transaccion que el movimiento.

    Si esto se hiciera aparte, entre las dos escrituras existiria una ventana
    donde el libro dice una cosa y el indice otra -- y es justo la ventana que
    el indice existe para cerrar.
    """
    UbicacionDeActivo.objects.update_or_create(
        activo=activo,
        defaults={"ubicacion": ubicacion, "movimiento": movimiento},
    )


# ---------------------------------------------------------------------------
# Las tres operaciones del ciclo
# ---------------------------------------------------------------------------

#: Lo que aguanta `MovimientoDeMaterial.idempotency_key`.
LARGO_CLAVE = 128


def _clave(prefijo: str, *partes) -> str:
    """Clave idempotente ESTABLE, derivada de algo durable, y que CABE.

    Un uuid nuevo por intento es un identificador unico, no una clave
    idempotente -- invariante congelado del proyecto. Por eso sale del acta y la
    linea, nunca de la hora ni de un random.

    POR QUE SE HASHEA EN VEZ DE CONCATENAR
    Concatenar las partes en claro era legible y no cabia: cuatro UUID mas el
    prefijo dan ~134 caracteres contra un campo de 128. Medido el 28/09/2026
    contra PostgreSQL real:

        DataError: value too long for type character varying(128)

    Y las pruebas de este modulo NO lo cazaron: corren sobre SQLite, que no
    impone la longitud de un varchar. Es la razon por la que este proyecto exige
    probar persistencia contra PostgreSQL de verdad, y aca se cobro.

    El prefijo queda en claro a proposito: al mirar la tabla se ve de que
    operacion es cada fila sin tener que reconstruir el hash.
    """
    crudo = ":".join(str(p) for p in partes if p is not None)
    resumen = hashlib.sha256(crudo.encode("utf-8")).hexdigest()[:48]
    clave = f"{prefijo}:{resumen}"
    assert len(clave) <= LARGO_CLAVE, (
        f"la clave idempotente mide {len(clave)} y el campo aguanta "
        f"{LARGO_CLAVE}: revisar el prefijo '{prefijo}'"
    )
    return clave


def _clave_de_hecho(prefijo: str, referencia, *partes) -> str:
    """La clave de un hecho QUE YA OCURRIO, y por que a veces no puede ser estable.

    EL DEFECTO QUE ESTO ARREGLA, MEDIDO EL 28/09/2026
    -------------------------------------------------
    La clave de una entrada salia de (org, material, cantidad, referencia). Sin
    referencia --que es el caso normal: llegan diez conectores sin remision-- dos
    entradas legitimas producen la MISMA clave:

        llegan 10 el lunes     -> entrada:ab3f...
        llegan 10 el miercoles -> entrada:ab3f...   IntegrityError, no entra

    Y eso rompe la regla que ordena todo el modulo: un hecho que ya ocurrio no se
    rechaza. El material estaba sobre la mesa y el sistema decia que no habia
    llegado.

    LA SALIDA NO ES INVENTAR UNA CLAVE ESTABLE
    Una clave nueva por intento es un identificador unico, no una clave
    idempotente -- invariante congelado del proyecto. Asi que no se finge: si hay
    un documento durable (una remision, una factura, un acta, un numero de
    conteo) la clave sale de ahi y protege de verdad. Si no lo hay, la clave es
    unica Y LO DICE EN SU PROPIO VALOR -- el prefijo queda `<algo>-libre`, asi que
    al mirar la tabla se ve cual fila estaba protegida y cual no, sin tener que
    reconstruir nada.

    Donde SI hace falta idempotencia de verdad, la da quien puede darla: el
    llamador, con la cabecera `Idempotency-Key` de su peticion, que viaja hasta
    aca como `referencia`.
    """
    if referencia:
        return _clave(prefijo, referencia, *partes)
    return _clave(f"{prefijo}-libre", uuid.uuid4())


@transaction.atomic
def _exigir_cantidad_positiva(cantidad, que: str) -> None:
    """Una cantidad cero o negativa no es una entrada ni una devolucion.

    Se aceptaban (auditoria de custodia, D9, 13/10/2026): una ENTRADA de -50 le
    restaba 50 a la bodega con la etiqueta «entrada» -- un ajuste sin conteo ni
    motivo --, y una devolucion negativa movia material de la bodega al tecnico
    disfrazada de devolucion. Restar existe, y tiene su nombre: un conteo.
    """
    try:
        valor = Decimal(str(cantidad))
    except Exception:  # noqa: BLE001
        raise DespachoInvalido(f"La cantidad de {que} no es un numero.")
    if not valor.is_finite() or valor <= CERO:
        raise DespachoInvalido(
            f"La cantidad de {que} tiene que ser mayor que cero. Para descontar "
            f"material de una ubicacion se usa un conteo, que deja su motivo.")


def registrar_entrada(*, org, material, cantidad, ubicacion_destino,
                      serie="", origen_ref="", profile=None, orden=None,
                      ocurrido_en=None):
    """Material que ENTRA al sistema: una compra, o un equipo retirado.

    Es el unico movimiento sin origen, y ese null es la frontera del sistema.
    No se inventa una ubicacion PROVEEDOR para evitarlo: ver campo/inventario.py.
    """
    if ubicacion_destino is None:
        raise DespachoInvalido("Una entrada necesita decir a que ubicacion entra.")

    serie = (serie or "").strip()
    if not serie:
        _exigir_cantidad_positiva(cantidad, "una entrada")
    activo = activo_de(org, material, serie) if serie else None

    datos = {"origen_ref": origen_ref} if origen_ref else {}
    extra = {"ocurrido_en": ocurrido_en} if ocurrido_en else {}
    mov = MovimientoDeMaterial.objects.create(
        org=org,
        profile=profile,
        material=material,
        orden=orden,
        tipo=MovimientoDeMaterial.ENTRADA,
        cantidad=Decimal("1") if serie else Decimal(str(cantidad)),
        serie=serie,
        ubicacion_origen=None,
        ubicacion_destino=ubicacion_destino,
        idempotency_key=_clave_de_hecho("entrada", origen_ref, org.id,
                                        material.id, serie or cantidad,
                                        ubicacion_destino.id),
        datos=datos,
        **extra,
    )
    if activo is not None:
        _mover_activo(activo, ubicacion_destino, mov)
    return mov


def _comprobar_serie_libre(org, material, serie, ubicacion_origen) -> None:
    """A4: una serie no puede estar en dos custodias a la vez.

    Se comprueba ANTES de escribir porque el despacho todavia no ocurrio. Y con
    `select_for_update` sobre el indice, no con un select suelto: dos despachos
    concurrentes de la misma serie llegarian los dos a la misma conclusion y los
    dos escribirian. Ahi vive la carrera.
    """
    activo = activo_de(org, material, serie, crear=False)
    if activo is None:
        # Nunca se vio esta serie. Puede entrar: alguien la esta dando de alta al
        # despacharla, que es como llega el material que nadie registro antes.
        return
    pos = UbicacionDeActivo.objects.select_for_update().filter(activo=activo).first()
    if pos is None:
        return
    if pos.ubicacion is None:
        #  INSTALADO NO ES LIBRE. Un consumo deja el indice en «ninguna
        #  ubicacion», y esto lo leia como «libre»: una ONT puesta en la casa
        #  de un cliente volvia a salir de bodega sin rechazo -- la letra misma
        #  de A4 (auditoria de frontera, 13/10/2026). Si el aparato volvio del
        #  cliente, primero se registra su entrada, que lo pone en bodega.
        ultimo = pos.movimiento
        if (ultimo is not None
                and ultimo.tipo == MovimientoDeMaterial.CONSUMO
                and ultimo.estado == MovimientoDeMaterial.ACEPTADO):
            orden = f" (OT #{ultimo.orden.numero})" if ultimo.orden_id else ""
            raise DespachoInvalido(
                "La serie " + serie + " figura instalada" + orden + ". Si volvio "
                "del cliente, primero hay que registrar su entrada a bodega."
            )
        return
    if ubicacion_origen is not None and pos.ubicacion_id == ubicacion_origen.id:
        return
    raise DespachoInvalido(
        "La serie " + serie + " figura en '" + pos.ubicacion.nombre + "' y no en "
        "el origen de este despacho. Un aparato no puede estar en dos manos a la "
        "vez: primero hay que registrar su devolucion."
    )


@transaction.atomic
def despachar(*, org, ubicacion_origen, profile_destino, lineas,
              despachado_por=None, acta="", notas=""):
    """Bodega -> tecnico. Deja el ACTA y los MOVIMIENTOS.

    El acta (EntregaDeKit + ItemDeKit) es el documento que dos personas firman;
    los movimientos son la verdad de la que sale la existencia. Los dos se
    escriben en la misma transaccion: un acta sin movimientos seria un papel que
    nadie puede cuadrar, y movimientos sin acta seria material sin responsable.

    `lineas`: [{material, cantidad, serie}]. Una serie, una unidad.
    """
    if ubicacion_origen is None:
        raise DespachoInvalido("Un despacho necesita decir de que bodega sale.")
    if not lineas:
        raise DespachoInvalido("Un despacho sin lineas no es un despacho.")

    # EL MISMO ACTA DOS VECES ES EL MISMO HECHO, NO DOS DESPACHOS.
    #
    # Medido el 28/09/2026: la clave idempotente de cada movimiento llevaba
    # `entrega.id`, y la entrega se creaba en ESA MISMA llamada -- asi que la
    # clave era nueva en cada intento y no habia idempotencia ninguna. Un doble
    # clic o el reintento de un proxy despachaba dos veces, y la bodega quedaba
    # descontada de mas. Con serie quedaba tapado por `_comprobar_serie_libre`;
    # todo el material NO serializado --que es la mayoria del volumen-- estaba
    # expuesto.
    #
    # El acta es la clave porque es el documento que las dos personas firman: es
    # durable, existe antes de la peticion y no la inventa el servidor.
    if acta:
        ya = EntregaDeKit.objects.filter(org=org, acta=acta).first()
        if ya is not None:
            return ya, list(
                MovimientoDeMaterial.objects.filter(
                    org=org, tipo=MovimientoDeMaterial.DESPACHO, datos__acta=acta
                ).order_by("created_at")
            )

    destino = ubicacion_de_tecnico(profile_destino, org)
    entrega = EntregaDeKit.objects.create(
        org=org,
        profile=profile_destino,
        despachado_por=despachado_por,
        acta=acta,
        notas=notas,
    )

    movimientos = []
    for i, linea in enumerate(lineas):
        material = linea["material"]
        serie = (linea.get("serie") or "").strip()
        cantidad = Decimal("1") if serie else Decimal(str(linea.get("cantidad") or 0))
        if cantidad <= CERO:
            raise DespachoInvalido(
                "La linea " + str(i + 1) + " (" + material.codigo + ") no dice "
                "cuanto se entrega."
            )
        if material.es_serializado and not serie:
            raise DespachoInvalido(
                material.codigo + " es serializado: sin el numero de serie no se "
                "puede saber que aparato se entrego."
            )

        # LA GARANTIA, antes de escribir nada de esta linea.
        if serie:
            _comprobar_serie_libre(org, material, serie, ubicacion_origen)

        ItemDeKit.objects.create(
            entrega=entrega, material=material, cantidad=cantidad, serie=serie
        )
        mov = MovimientoDeMaterial.objects.create(
            org=org,
            profile=profile_destino,
            material=material,
            tipo=MovimientoDeMaterial.DESPACHO,
            cantidad=cantidad,
            serie=serie,
            ubicacion_origen=ubicacion_origen,
            ubicacion_destino=destino,
            idempotency_key=_clave_de_hecho("despacho", acta, org.id, i,
                                            material.id, serie or cantidad),
            #  El id de la entrega SIEMPRE (28/10/2026): sin acta, el reporte
            #  de entregas no podia decir de que bodega salio.
            datos={"entrega": str(entrega.id), **({"acta": acta} if acta else {})},
        )
        movimientos.append(mov)
        if serie:
            _mover_activo(activo_de(org, material, serie), destino, mov)

        # LO DESPACHADO DEJA DE ESTAR COMPROMETIDO.
        #
        # Medido: se reservan 10, se despachan esos 10, la existencia baja a 90 y
        # `reservado` seguia diciendo 10 -- asi que `libre` decia 80 cuando habia
        # 90. El mismo material quedaba descontado dos veces y el error era
        # PERMANENTE: nada volvia a mirar esa reserva nunca.
        from campo.services.inventario_operacion import consumir_reservas
        consumir_reservas(org=org, ubicacion=ubicacion_origen, material=material,
                          cantidad=cantidad, serie=serie, movimiento=mov,
                          para=profile_destino)

    return entrega, movimientos


@transaction.atomic
def _declarado_sin_recibir(org, profile, material, custodia, serie="") -> Decimal:
    """Lo que el tecnico devolvio POR LA APP y la bodega todavia no firmo.

    Declarado = DEVOLUCION `custodia -> (ninguna)`, que es lo que escribe el
    telefono. Recibido de lo declarado = DEVOLUCION `(ninguna) -> bodega`, que
    es lo que escribe `recibir_devolucion` al consumirlo. La resta se calcula y
    no se guarda: un contador guardado diria «pendiente 0» el dia que alguien
    corrija una fila a mano.
    """
    base = (MovimientoDeMaterial.objects
            .filter(org=org, profile=profile, material=material,
                    tipo=MovimientoDeMaterial.DEVOLUCION)
            .exclude(estado=MovimientoDeMaterial.CONFLICTO))
    if serie:
        base = base.filter(serie=serie)
    declarado = Decimal(str(base.filter(
        ubicacion_origen=custodia, ubicacion_destino__isnull=True,
    ).aggregate(t=Sum("cantidad"))["t"] or 0))
    recibido = Decimal(str(base.filter(
        ubicacion_origen__isnull=True, ubicacion_destino__isnull=False,
    ).aggregate(t=Sum("cantidad"))["t"] or 0))
    return max(CERO, declarado - recibido)


#  ATOMICA desde el 13/10/2026: si la tercera linea fallaba, las dos primeras
#  quedaban escritas -- media devolucion, y un reintento duplicaba esas dos.
@transaction.atomic
def recibir_devolucion(*, org, profile_origen, ubicacion_destino, lineas,
                       recibida_por=None, notas="", referencia=""):
    """Tecnico -> bodega. El material vuelve a existir en la bodega.

    Es lo que faltaba del ciclo: antes `saldo_de` le restaba la devolucion al
    tecnico y ahi terminaba el rastro, porque no habia bodega donde sumarla.

    LO QUE FALTA NO SE ESCONDE: SE NOMBRA
    -------------------------------------
    Una linea puede traer `esperado`: cuanto DEBIA volver. Si vuelve menos, la
    diferencia NO se absorbe en la devolucion -- se abre una
    `IncidenciaDeMaterial` por lo que falta, y la devolucion registra lo que de
    verdad llego. Son dos hechos distintos y los dos tienen que poder explicarse
    despues.

    Sin `esperado` no se adivina: devolver 12 de 18 es legitimo --al tecnico le
    quedan 6 y sigue trabajando-- y tratarlo como faltante abriria una incidencia
    por cada devolucion parcial, que es la forma mas rapida de que nadie las mire.
    Quien recibe es el que sabe si esto es un cierre o una entrega parcial.

    `referencia` es lo que hace idempotente a esta recepcion: el numero del acta
    de devolucion, o el `Idempotency-Key` de la peticion. Las `notas` NO sirven
    para eso --dos devoluciones distintas pueden decir "cierre de jornada"-- y
    usarlas como clave rechazaria la segunda. Sin referencia se registra igual,
    porque el material ya volvio, y la fila queda marcada como no protegida
    (ver `_clave_de_hecho`).
    """
    #  Adentro y no arriba: `materiales` importa este modulo, y un
    #  import arriba cerraria el ciclo. Ver `saldo_de`.
    from campo.services.materiales import a_texto

    if ubicacion_destino is None:
        raise DespachoInvalido("Una devolucion necesita decir a que bodega vuelve.")

    origen = ubicacion_de_tecnico(profile_origen, org, crear=False)
    if origen is None:
        raise DespachoInvalido(
            "Esta persona no tiene custodia abierta: no hay nada que devolver."
        )

    #  Todas las lineas se validan ANTES de escribir la primera.
    for linea in lineas:
        if not (linea.get("serie") or "").strip():
            _exigir_cantidad_positiva(linea.get("cantidad"), "una devolucion")

    movimientos = []
    incidencias = []
    for i, linea in enumerate(lineas):
        material = linea["material"]
        serie = (linea.get("serie") or "").strip()
        cantidad = Decimal("1") if serie else Decimal(str(linea.get("cantidad") or 0))
        partes = (org.id, origen.id, i, material.id, serie or cantidad)

        #  UN REINTENTO DEVUELVE LO YA REGISTRADO. Con referencia, la clave es
        #  estable; antes un segundo envio chocaba contra el unique y terminaba
        #  en un 500. Ahora, ademas, la linea puede haberse escrito de DOS formas
        #  (abajo), y un reintento tiene que reconocer las dos.
        if referencia:
            previos = list(MovimientoDeMaterial.objects.filter(
                org=org, idempotency_key__in=[
                    _clave("devolucion", referencia, *partes),
                    _clave("devolucion-declarada", referencia, *partes)]))
            if previos:
                movimientos.extend(previos)
                continue

        #  LA RECEPCION CONSUME LO QUE EL TECNICO YA DECLARO (13/10/2026).
        #
        #  Hay dos caminos para devolver y no se conocian. La app declara
        #  `custodia -> (ninguna)`: el telefono no sabe si llego, y suponerlo
        #  seria inventar una recepcion que nadie firmo. Esta funcion restaba
        #  OTRA VEZ de la custodia. Sin recepcion, el material salia del
        #  sistema; con recepcion, se restaba dos veces y el tecnico no podia
        #  cerrar su jornada (auditoria de custodia, D1).
        #
        #  Ahora lo que ya estaba declarado entra a bodega DESDE «ninguna», y
        #  solo lo que no se habia declarado sale de la custodia. Cada parte con
        #  su propia fila: son dos hechos y los dos se explican despues.
        declarado = _declarado_sin_recibir(org, profile_origen, material, origen,
                                           serie)
        cubierto = min(cantidad, declarado)
        directo = cantidad - cubierto
        for parte, desde, prefijo in ((cubierto, None, "devolucion-declarada"),
                                      (directo, origen, "devolucion")):
            if parte <= CERO:
                continue
            mov = MovimientoDeMaterial.objects.create(
                org=org,
                profile=profile_origen,
                material=material,
                tipo=MovimientoDeMaterial.DEVOLUCION,
                cantidad=parte,
                serie=serie,
                ubicacion_origen=desde,
                ubicacion_destino=ubicacion_destino,
                idempotency_key=_clave_de_hecho(prefijo, referencia, *partes),
                motivo=notas,
                datos=({"recibe_lo_declarado": True} if desde is None else {}),
            )
            movimientos.append(mov)
            if serie:
                _mover_activo(activo_de(org, material, serie), ubicacion_destino, mov)

        # Lo que falta se NOMBRA. La devolucion registra lo que llego; la
        # diferencia es un hecho aparte, con su motivo, y NO se absorbe en un
        # ajuste silencioso: "faltan 3 conectores" y "se dañaron 3 al retirarlos"
        # son cosas distintas y la empresa necesita saber cual de las dos tiene.
        esperado = linea.get("esperado")
        if esperado is not None:
            falta = Decimal(str(esperado)) - cantidad
            if falta > CERO:
                incidencias.append(IncidenciaDeMaterial.objects.create(
                    org=org,
                    profile=profile_origen,
                    material=material,
                    tipo=IncidenciaDeMaterial.OTRO,
                    cantidad=falta,
                    serie=serie,
                    motivo=(
                        f"Al recibir se esperaban {a_texto(esperado)} y "
                        f"volvieron {a_texto(cantidad)}. Falta por "
                        f"explicar: {a_texto(falta)}."
                        + (f" Nota de quien recibio: {notas}" if notas else "")
                    ),
                    idempotency_key=_clave_de_hecho(
                        "faltante", referencia, org.id, origen.id, i,
                        material.id, serie or cantidad, esperado),
                ))

    return movimientos, incidencias


def historia_de(org, material, serie) -> list:
    """Por donde paso este aparato, en orden. La pregunta que justifica todo.

    "Esta ONT con esta serie, quien la tuvo, donde esta, cuando salio y por que"
    -- con un solo libro es una consulta ordenada por ocurrido_en, y es la
    diferencia entre esto y un contador de conectores.
    """
    movs = (
        MovimientoDeMaterial.objects.filter(org=org, material=material, serie=serie)
        .select_related("ubicacion_origen", "ubicacion_destino", "orden")
        .order_by("ocurrido_en", "created_at")
    )
    salida = []
    for m in movs:
        salida.append({
            "en": m.ocurrido_en.isoformat() if m.ocurrido_en else None,
            "tipo": m.tipo,
            "estado": m.estado,
            "desde": m.ubicacion_origen.nombre if m.ubicacion_origen else None,
            "hacia": m.ubicacion_destino.nombre if m.ubicacion_destino else None,
            "orden": str(m.orden_id) if m.orden_id else None,
            #  El numero, para dibujar «OT-n» como enlace (12/11/2026): la
            #  pantalla recibia el id y lo descartaba porque no tenia que
            #  mostrar ni a donde ir.
            "orden_numero": m.orden.numero if m.orden_id else None,
            "motivo": m.motivo or "",
        })
    return salida


def ficha_de_material(org, material, *, limite: int = 25) -> dict:
    """Los ultimos movimientos de un material y lo que tiene apartado (03/12).

    Es lo que la ficha lateral de Existencias necesita y no tenia de donde
    sacar: la matriz dice CUANTO hay en cada lado, pero no por que hay eso
    ni quien lo movio. «Donde esta» NO se repite aca: la pantalla ya tiene las
    existencias de todas las ubicaciones y pedirlas de nuevo seria otra
    consulta por cada ficha abierta.

    Tres consultas fijas (cuenta, movimientos, reservas), sin importar cuantos
    movimientos tenga el material: lo relacionado viaja con select_related.
    """
    from campo.inventario_operacion import ReservaDeMaterial

    base = MovimientoDeMaterial.objects.filter(org=org, material=material)
    total = base.count()
    movs = (
        base.select_related("ubicacion_origen", "ubicacion_destino", "orden",
                            "profile__user")
        .order_by("-ocurrido_en", "-created_at")[:limite]
    )
    movimientos = [{
        "en": m.ocurrido_en.isoformat() if m.ocurrido_en else None,
        "tipo": m.tipo,
        "estado": m.estado,
        "cantidad": str(m.cantidad.quantize(PRECISION)),
        "serie": m.serie,
        "desde": m.ubicacion_origen.nombre if m.ubicacion_origen else None,
        "hacia": m.ubicacion_destino.nombre if m.ubicacion_destino else None,
        "quien": nombre_de(m.profile) if m.profile_id else None,
        "orden_numero": m.orden.numero if m.orden_id else None,
        "referencia": (m.datos or {}).get("origen_ref") or (m.datos or {}).get("acta") or "",
        "motivo": m.motivo or "",
    } for m in movs]

    reservas = [{
        "ubicacion": r.ubicacion.nombre,
        "cantidad": str(r.cantidad.quantize(PRECISION)),
        "serie": r.serie,
        "orden_numero": r.orden.numero if r.orden_id else None,
        "vence_en": r.vence_en.isoformat() if r.vence_en else None,
    } for r in (
        ReservaDeMaterial.objects.filter(org=org, material=material,
                                         resuelta_en__isnull=True)
        .select_related("ubicacion", "orden")
        .order_by("vence_en", "created_at")
    )]

    return {
        "material": {"id": str(material.id), "codigo": material.codigo,
                     "nombre": material.nombre},
        "movimientos": movimientos,
        "total_movimientos": total,
        "reservas": reservas,
    }
