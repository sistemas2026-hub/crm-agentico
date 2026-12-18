"""EL MAPA DE BARRIOS DEL SUPERVISOR  --  11/12/2026

El usuario: «poner el nombre del barrio y al lado las coordenadas, y que esa
region se pueda ver en el mapa, asi el supervisor sabe organizar por barrios
cercanos y no por direccion»; «todos, y que se diferencie un color despachado
y un color en espera». Ver SPEC/objetivos/mapa-de-barrios.md.

Que es cada ticket:
  * DESPACHADO: orden vigente con cuadrilla asignada.
  * EN ESPERA: orden vigente sin cuadrilla, o caso en la cola de Despacho que
    todavia no tiene orden.

SIN COORDENADAS NO SE INVENTA UNA UBICACION: el ticket se cuenta en su barrio
como «sin ubicacion», nunca se pone en el centro del barrio (ver
`coordenadas_del_cliente`). Los casos de la cola sin orden no tienen
coordenadas guardadas: van solo en la cuenta de su barrio.

EL CODIGO CALCULA (CLAUDE.md §4): el centro, la envolvente y las cuentas de
cada barrio salen de aca; la pantalla solo dibuja.

QUE VIAJA: tipo, barrio, coordenadas, el numero de la orden o del ticket y el
tipo de trabajo. Ni nombre, ni telefono, ni direccion, ni cedula, ni el asunto
(un asunto puede traer el nombre del cliente).
"""
from __future__ import annotations

import logging

logger = logging.getLogger(__name__)

DESPACHADO = "despachado"
EN_ESPERA = "en_espera"
#: El grupo de los tickets que no dicen su barrio.
SIN_BARRIO = "SIN BARRIO"


def envolvente(puntos: list[tuple[float, float]]) -> list[tuple[float, float]]:
    """La envolvente convexa de los puntos (lat, lng), en orden. Con menos de
    tres puntos distintos devuelve los que hay: no hay poligono."""
    unicos = sorted(set(puntos))
    if len(unicos) < 3:
        return unicos

    def giro(o, a, b):
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])

    abajo, arriba = [], []
    for p in unicos:
        while len(abajo) >= 2 and giro(abajo[-2], abajo[-1], p) <= 0:
            abajo.pop()
        abajo.append(p)
    for p in reversed(unicos):
        while len(arriba) >= 2 and giro(arriba[-2], arriba[-1], p) <= 0:
            arriba.pop()
        arriba.append(p)
    return abajo[:-1] + arriba[:-1]


#: Un punto queda fuera de la zona de su barrio si esta mas lejos del centro
#: que VECES la distancia tipica de los demas, y a mas de MINIMO_KM (un barrio
#: chico no pierde puntos por unos metros). Con menos de MIN_PUNTOS no se
#: descarta nada: no hay grueso contra que comparar.
VECES = 3.0
MINIMO_KM = 1.0
MIN_PUNTOS = 4


def _km(a: tuple[float, float], b: tuple[float, float]) -> float:
    """Distancia aproximada en km (equirrectangular: alcanza para un barrio)."""
    import math

    lat = math.radians((a[0] + b[0]) / 2)
    dx = math.radians(b[1] - a[1]) * math.cos(lat)
    dy = math.radians(b[0] - a[0])
    return 6371.0 * math.hypot(dx, dy)


def los_del_grueso(puntos: list[tuple[float, float]]) -> list[tuple[float, float]]:
    """Los puntos que forman la zona del barrio: sin los que quedan muy lejos
    del resto (el usuario, al ver el mapa: una o dos coordenadas lejanas
    estiraban la zona y la cruzaban de lado a lado). El centro de referencia
    es la MEDIANA, que un punto lejano no arrastra."""
    if len(puntos) < MIN_PUNTOS:
        return list(puntos)

    def mediana(valores):
        v = sorted(valores)
        m = len(v) // 2
        return v[m] if len(v) % 2 else (v[m - 1] + v[m]) / 2

    centro = (mediana(p[0] for p in puntos), mediana(p[1] for p in puntos))
    distancias = [_km(centro, p) for p in puntos]
    tipica = mediana(distancias)
    limite = max(VECES * tipica, MINIMO_KM)
    return [p for p, d in zip(puntos, distancias) if d <= limite]


def _numero_de(valor) -> float | None:
    try:
        n = float(valor)
    except (TypeError, ValueError):
        return None
    return n if n == n else None


def _ordenes(org) -> list[dict]:
    """Las ordenes vigentes de la empresa, despachadas o en espera."""
    from campo.dia_publicado import _activas
    from campo.models import OrdenTrabajo
    from campo.reparto import _localidad_de

    filas = []
    ordenes = (OrdenTrabajo.objects.filter(org=org, estado_operativo__in=_activas())
               .select_related("tipo_trabajo_version__work_type")
               .prefetch_related("asignaciones"))
    for o in ordenes:
        lat, lng = _numero_de(o.gps_lat), _numero_de(o.gps_lng)
        trabajo = getattr(getattr(o.tipo_trabajo_version, "work_type", None), "nombre", "") or ""
        filas.append({
            "tipo": DESPACHADO if o.asignaciones.all() else EN_ESPERA,
            "barrio": _localidad_de(o) or "",
            "lat": lat if lat is not None and lng is not None else None,
            "lng": lng if lat is not None and lng is not None else None,
            "numero": f"OT-{o.numero}",
            "trabajo": trabajo,
        })
    return filas


def _casos_en_espera(org) -> list[dict]:
    """Los casos de la cola de Despacho que todavia no tienen orden, con su
    barrio (la misma composicion que usa Despacho: la localidad guardada del
    cliente, o la que nombra el ticket en una obra de red). Sin coordenadas:
    no estan guardadas. Nunca rompe el mapa: si falla, la lista va vacia."""
    try:
        from campo.zonas import AliasDeZona, MapaDeBarrios, normalizar_localidad
        from cases.models import Case
        from operaciones import armado_de_jornadas as adj
        from operaciones import paso_a_despacho as pad
        from operaciones import ubicacion_del_caso as ub
        from operaciones.ordenes_de_despacho import _ordenes_por_caso

        propuestas = adj.propuestas_en_despacho(org)
        if not propuestas:
            return []
        casos = {str(c.id): c for c in Case.objects.filter(org=org, id__in=list(propuestas))}
        vivas, _ = _ordenes_por_caso(org, list(propuestas))
        zona_de_barrio = MapaDeBarrios({
            a.localidad: a.zona.nombre
            for a in AliasDeZona.objects.filter(org=org, zona__activa=True).select_related("zona")
        })
        buscables = ub.preparar(zona_de_barrio)
        filas = []
        for caso_id, p in propuestas.items():
            caso = casos.get(caso_id)
            if caso is None or caso_id in vivas:
                continue                      # la orden viva ya va como orden
            pieza = adj.localidad_guardada(p) or {}
            lectura = pad._ultima_lectura_con_grupo(p) or {}
            obra = ub.es_obra_de_red(lectura, es_corte=False)
            barrio, _ = ub.barrio_del_caso(
                normalizar_localidad(pieza.get("localidad") or ""),
                f"{caso.name or ''} {getattr(caso, 'description', '') or ''}",
                es_obra=obra, buscables=buscables)
            ticket = (getattr(caso, "external_ticket_id", "") or "").strip()
            filas.append({"barrio": barrio or "",
                          "numero": f"Ticket {ticket}" if ticket else "Caso sin ticket"})
        return filas
    except Exception as e:                                       # noqa: BLE001
        logger.warning("mapa_de_tickets: no se pudo leer la cola de despacho (%s)",
                       type(e).__name__)
        return []


def centros_de_barrios(org) -> dict[str, dict]:
    """{barrio: {lat, lng}}: el centro de las ordenes vigentes de cada barrio
    con coordenadas (sin los puntos lejanos). Solo el centro, nunca los puntos
    de cada cliente: lo usa Configuracion para llevar el mapa al barrio que se
    va a dibujar (el usuario: «solo deben aparecer las regiones, sin puntos de
    los clientes»)."""
    from campo.zonas import normalizar_localidad

    por_barrio: dict[str, list] = {}
    for f in _ordenes(org):
        if f["lat"] is None:
            continue
        nombre = normalizar_localidad(f["barrio"] or "")
        if nombre:
            por_barrio.setdefault(nombre, []).append((f["lat"], f["lng"]))
    centros = {}
    for nombre, todos in por_barrio.items():
        pts = los_del_grueso(todos)
        centros[nombre] = {"lat": sum(p[0] for p in pts) / len(pts),
                           "lng": sum(p[1] for p in pts) / len(pts)}
    return centros


def mapa(org) -> dict:
    """Los puntos y los barrios del mapa del supervisor. Ver el encabezado."""
    from campo.zonas import normalizar_localidad

    filas = _ordenes(org) + [
        {"tipo": EN_ESPERA, "barrio": c.get("barrio") or "", "lat": None, "lng": None,
         "numero": c.get("numero") or "", "trabajo": ""}
        for c in _casos_en_espera(org)]
    barrios: dict[str, dict] = {}
    puntos = []
    for f in filas:
        nombre = normalizar_localidad(f["barrio"] or "") or SIN_BARRIO
        b = barrios.setdefault(nombre, {"barrio": nombre, "en_espera": 0, "despachados": 0,
                                         "sin_ubicacion": 0, "_puntos": []})
        b["despachados" if f["tipo"] == DESPACHADO else "en_espera"] += 1
        if f["lat"] is None:
            b["sin_ubicacion"] += 1
            continue
        b["_puntos"].append((f["lat"], f["lng"]))
        puntos.append({**f, "barrio": nombre})
    #  LA UBICACION DEL BARRIO, puesta por la oficina (11/12/2026): la burbuja
    #  del barrio va ahi, y en ella cuentan todos sus tickets.
    from campo.zonas import UbicacionDeBarrio

    ubicadas = {u.localidad: u
                for u in UbicacionDeBarrio.objects.filter(org=org, localidad__in=list(barrios))}
    salida = []
    for b in barrios.values():
        u = ubicadas.get(b["barrio"])
        b["ubicacion"] = {"lat": u.lat, "lng": u.lng} if u else None
        #  El contorno dibujado a mano: se pinta siempre, sin «Ver cada ticket».
        b["contorno"] = list(u.contorno or []) if u else []
        todos = b.pop("_puntos")
        #  La zona y el centro, con el grueso del barrio: un punto lejano se
        #  sigue viendo en el mapa, pero no estira la zona (y se cuenta).
        pts = los_del_grueso(todos)
        b["lejanos"] = len(todos) - len(pts)
        b["centro"] = ({"lat": sum(p[0] for p in pts) / len(pts),
                        "lng": sum(p[1] for p in pts) / len(pts)} if pts else None)
        b["envolvente"] = [[lat, lng] for lat, lng in envolvente(pts)]
        salida.append(b)
    salida.sort(key=lambda b: (b["barrio"] == SIN_BARRIO, -(b["en_espera"] + b["despachados"]),
                               b["barrio"]))
    return {"puntos": puntos, "barrios": salida}
