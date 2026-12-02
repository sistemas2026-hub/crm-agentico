# -*- coding: utf-8 -*-
"""
================================================================================
 LOS PUNTOS DE TV DE UN TIPO DE TRABAJO
================================================================================
El usuario, el 26/11/2026: «para saber cuanto gastaron en material para TV, se
pueden poner unos botones, primero preguntando cuantos puntos de TV, y cada uno
ya tendria el material utilizado: conectores, spliter y cable». La regla que
eligio:

    1 punto            2 conectores coaxiales, sin spliter
    n puntos (n >= 2)  2 por punto + 2 de entrada (2 = 6, 3 = 8, 4 = 10, 5 = 12)
                       y un spliter: el mas chico que alcance ENTRE LOS QUE TIENE
                       ASIGNADOS EL TECNICO
    cable              se pregunta si uso el de la empresa, y cuantos metros
    maximo             5 puntos

EL CODIGO CALCULA, LA EMPRESA CONFIGURA. Aca se guardan los numeros y los
materiales de cada empresa; la cuenta la hace la app, sin señal, con el kit del
tecnico delante (`lib/features/ejecucion/puntos_de_tv.dart`). Lo que el tecnico
registra son consumos comunes: el servidor no sabe que salieron de aca.

LO ADICIONAL SE COBRA SOLO  --  01/12/2026
------------------------------------------
El usuario: «que calcule automatico los gastos adicionales como puntos de tv y
metraje extra de cable coaxial». Decidio que el tecnico VE el calculo y
confirma si es correcto; si no lo es, escribe el correcto CON SU EXPLICACION; y
que en el dinero «lleven su etiqueta diferente: valor instalacion y adicional».

    adicional = max(0, puntos - incluidos) x precio por punto
              + los metros de cable de la empresa de CADA TRAMO x su precio

LOS METROS VAN POR TRAMOS (01/12/2026, el usuario: «si, agregalo por
tramos»). Cada tramo dice DESDE que metro rige y su precio por metro, hasta
donde empieza el siguiente; antes del primero es lo incluido. Con tramos desde
30 a $1.500 y desde 50 a $2.000, 60 m son 20 x 1.500 + 10 x 2.000 = $50.000.
Un solo tramo es la regla simple de antes («despues de tantos metros, tanto
por metro»).

La tarifa es de la empresa, por tipo de trabajo, en este mismo modelo. Sin
ningun precio = no se cobra nada. Lo cobrado viaja en los datos de la orden con
claves `_tv_*`, que no pueden chocar con un dato de la plantilla (sus ids
empiezan siempre con una letra, `plantillas._Ids`). Aca se exige la regla
--valor distinto del calculado, con explicacion--, no solo en la app.
================================================================================
"""
from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation

MAXIMO_DE_SPLITERS = 10
TOPE_DE_PUNTOS = 10

#: Las claves del cobro en los datos de la orden. Van juntas, en un solo envio.
PREFIJO = "_tv_"
PUNTOS, METROS, CALCULADO, ADICIONAL, EXPLICACION = (
    "_tv_puntos", "_tv_metros", "_tv_calculado", "_tv_adicional", "_tv_explicacion")
CLAVES = (PUNTOS, METROS, CALCULADO, ADICIONAL, EXPLICACION)
MIN_EXPLICACION = 5
MAX_EXPLICACION = 300
TOPE_DE_PLATA = Decimal("100000000")
TOPE_DE_METROS = Decimal("10000")
ETIQUETA_POR_DEFECTO = "Adicional"
MAXIMO_DE_TRAMOS = 5


class PuntosDeTvInvalido(ValueError):
    """Lo que mando quien edita no se puede guardar. El texto es para el."""


class CobroInvalido(ValueError):
    """Lo que mando el telefono sobre lo adicional no se guarda. El texto va tal cual."""


def _plata(d) -> int | float:
    d = Decimal(d)
    return int(d) if d == d.to_integral_value() else float(d)


def tramos_de(c) -> list[dict]:
    """Los tramos de metros, del primero al ultimo: `[{desde, precio}]`."""
    return [{"desde": _plata(t["desde"]), "precio": _plata(t["precio"])}
            for t in sorted(c.tramos_de_metros or [], key=lambda t: Decimal(str(t["desde"])))]


def cobro_de(c) -> dict | None:
    """La tarifa de lo adicional que viaja a la app, o `None` si no se cobra."""
    if c is None:
        return None
    tramos = tramos_de(c)
    if not c.precio_punto_adicional and not any(t["precio"] for t in tramos):
        return None
    return {"etiqueta": c.cobro_etiqueta or ETIQUETA_POR_DEFECTO,
            "puntos_incluidos": c.puntos_incluidos,
            "precio_punto_adicional": _plata(c.precio_punto_adicional),
            "tramos_de_metros": tramos}


def metros_por_tramo(tramos: list[dict], metros) -> list[tuple[Decimal, Decimal]]:
    """Cuantos metros caen en cada tramo, con su precio: `[(metros, precio)]`.
    Un tramo rige desde su `desde` hasta el `desde` del siguiente."""
    m = Decimal(str(metros))
    salida = []
    for i, t in enumerate(tramos):
        desde = Decimal(str(t["desde"]))
        hasta = Decimal(str(tramos[i + 1]["desde"])) if i + 1 < len(tramos) else None
        tope = m if hasta is None else min(m, hasta)
        salida.append((max(Decimal(0), tope - desde), Decimal(str(t["precio"]))))
    return salida


def calcular(cobro: dict | None, puntos, metros) -> Decimal:
    """La misma cuenta que hace la app (`cobroDeTv` en `puntos_de_tv.dart`)."""
    if not cobro:
        return Decimal(0)
    p = max(0, int(puntos) - int(cobro["puntos_incluidos"]))
    return (p * Decimal(str(cobro["precio_punto_adicional"]))
            + sum((m * precio for m, precio in metros_por_tramo(cobro["tramos_de_metros"], metros)),
                  Decimal(0)))

def de_tipo(org, work_type) -> dict | None:
    """La configuracion que viaja a la app, o `None` si el tipo no tiene."""
    from campo.models import MaterialCatalogo, PuntosDeTv

    if work_type is None:
        return None
    c = PuntosDeTv.objects.filter(org=org, work_type=work_type, activo=True).first()
    if c is None or not c.conector:
        return None
    nombres = dict(MaterialCatalogo.objects.filter(org=org).values_list("codigo", "nombre"))
    return {
        "conector": {"codigo": c.conector, "nombre": nombres.get(c.conector, c.conector)},
        "conectores_por_punto": c.conectores_por_punto,
        "conectores_de_entrada": c.conectores_de_entrada,
        "maximo_de_puntos": c.maximo_de_puntos,
        "cable": ({"codigo": c.cable, "nombre": nombres.get(c.cable, c.cable)}
                  if c.cable else None),
        "spliters": [{"codigo": s["codigo"], "nombre": nombres.get(s["codigo"], s["codigo"]),
                      "salidas": s["salidas"]}
                     for s in sorted(c.spliters or [], key=lambda s: s["salidas"])],
        #  Lo adicional que se cobra (01/12/2026). `None`: no se cobra nada.
        "cobro": cobro_de(c),
    }


def para_el_editor(org, work_type) -> dict:
    """Lo que ve el editor de la plantilla, este activo o no."""
    from campo.models import PuntosDeTv

    c = PuntosDeTv.objects.filter(org=org, work_type=work_type).first()
    if c is None:
        return {"activo": False, "conector": "", "conectores_por_punto": 2,
                "conectores_de_entrada": 2, "maximo_de_puntos": 5, "cable": "",
                "spliters": [], "cobro_etiqueta": ETIQUETA_POR_DEFECTO,
                "puntos_incluidos": 1, "precio_punto_adicional": 0,
                "tramos_de_metros": []}
    return {"activo": c.activo, "conector": c.conector,
            "conectores_por_punto": c.conectores_por_punto,
            "conectores_de_entrada": c.conectores_de_entrada,
            "maximo_de_puntos": c.maximo_de_puntos, "cable": c.cable,
            "spliters": list(c.spliters or []),
            "cobro_etiqueta": c.cobro_etiqueta or ETIQUETA_POR_DEFECTO,
            "puntos_incluidos": c.puntos_incluidos,
            "precio_punto_adicional": _plata(c.precio_punto_adicional),
            "tramos_de_metros": tramos_de(c)}


def _decimal(valor, nombre, tope: Decimal) -> Decimal:
    """Un numero de la tarifa. Acepta «20.000» (punto de miles, como se escribe
    la plata aca) y «1,5» (coma decimal). Vacio es 0. Nunca negativo."""
    if isinstance(valor, bool):
        raise PuntosDeTvInvalido(f"{nombre} no se entiende.")
    texto = str(valor if valor is not None else "").strip().replace("$", "").replace(" ", "")
    if not texto:
        return Decimal(0)
    if re.fullmatch(r"\d{1,3}(\.\d{3})+", texto):
        texto = texto.replace(".", "")
    texto = texto.replace(",", ".")
    try:
        d = Decimal(texto)
    except (InvalidOperation, ValueError):
        raise PuntosDeTvInvalido(f"{nombre} tiene que ser un número.") from None
    if not d.is_finite() or d < 0 or d > tope:
        raise PuntosDeTvInvalido(f"{nombre} va de 0 a {_plata(tope):,}.".replace(",", "."))
    return d.quantize(Decimal("0.01"))


def _entero(valor, nombre, minimo, maximo):
    if isinstance(valor, bool):
        raise PuntosDeTvInvalido(f"{nombre} no se entiende.")
    try:
        n = int(str(valor).strip())
    except (TypeError, ValueError):
        raise PuntosDeTvInvalido(f"{nombre} tiene que ser un número entero.")
    if not minimo <= n <= maximo:
        raise PuntosDeTvInvalido(f"{nombre} va de {minimo} a {maximo}.")
    return n


def _tramos_del_editor(datos: dict) -> list[dict]:
    """Los tramos que mando quien edita, limpios y en orden. Una fila sin
    nada escrito se ignora; «desde» repetido no se entiende. Si no vienen
    tramos pero si la regla simple (`metros_incluidos` + `precio_metro_
    adicional`, la forma del primer dia), es un tramo solo."""
    crudos = datos.get("tramos_de_metros")
    if crudos is None and ("metros_incluidos" in datos or "precio_metro_adicional" in datos):
        crudos = [{"desde": datos.get("metros_incluidos"),
                   "precio": datos.get("precio_metro_adicional")}]
    crudos = crudos or []
    if not isinstance(crudos, list):
        raise PuntosDeTvInvalido("Los tramos de metros no se entienden.")
    tramos, vistos = [], set()
    for i, t in enumerate(crudos, 1):
        if not isinstance(t, dict):
            raise PuntosDeTvInvalido(f"El tramo {i} no se entiende.")
        if all(str(t.get(k) if t.get(k) is not None else "").strip() == "" for k in ("desde", "precio")):
            continue        # la fila que se agrego y no se lleno
        desde = _decimal(t.get("desde"), f"El «desde» del tramo {i}", TOPE_DE_METROS)
        precio = _decimal(t.get("precio"), f"El precio del tramo {i}", TOPE_DE_PLATA)
        if desde in vistos:
            raise PuntosDeTvInvalido(f"Dos tramos empiezan en {_plata(desde)} m.")
        vistos.add(desde)
        tramos.append({"desde": desde, "precio": precio})
    if len(tramos) > MAXIMO_DE_TRAMOS:
        raise PuntosDeTvInvalido(f"Van hasta {MAXIMO_DE_TRAMOS} tramos de metros.")
    return sorted(tramos, key=lambda t: t["desde"])


def guardar(org, work_type, datos) -> dict:
    """Guarda la configuracion de ese tipo de trabajo. Devuelve la del editor."""
    from campo.models import MaterialCatalogo, PuntosDeTv

    if not isinstance(datos, dict):
        raise PuntosDeTvInvalido("La configuración de TV no se entiende.")
    activo = bool(datos.get("activo"))
    conector = str(datos.get("conector") or "").strip()
    cable = str(datos.get("cable") or "").strip()
    por_punto = _entero(datos.get("conectores_por_punto", 2), "Los conectores por punto", 0, 10)
    entrada = _entero(datos.get("conectores_de_entrada", 2), "Los conectores de entrada", 0, 10)
    maximo = _entero(datos.get("maximo_de_puntos", 5), "El máximo de puntos", 1, TOPE_DE_PUNTOS)

    spliters_in = datos.get("spliters") or []
    if not isinstance(spliters_in, list) or len(spliters_in) > MAXIMO_DE_SPLITERS:
        raise PuntosDeTvInvalido(f"Los spliters van en una lista de hasta {MAXIMO_DE_SPLITERS}.")
    spliters, vistos = [], set()
    for i, s in enumerate(spliters_in, 1):
        if not isinstance(s, dict):
            raise PuntosDeTvInvalido(f"El spliter {i} no se entiende.")
        codigo = str(s.get("codigo") or "").strip()
        if not codigo:
            continue        # la fila que se agrego y no se lleno
        if codigo.lower() in vistos:
            raise PuntosDeTvInvalido(f"El spliter {codigo} está dos veces.")
        vistos.add(codigo.lower())
        spliters.append({"codigo": codigo,
                         "salidas": _entero(s.get("salidas"), f"Las salidas de {codigo}", 2, 32)})

    if activo and not conector:
        raise PuntosDeTvInvalido("Falta el conector coaxial.")
    catalogo = {c.lower(): c for c in
                MaterialCatalogo.objects.filter(org=org).values_list("codigo", flat=True)}
    faltan = [c for c in [conector, cable, *[s["codigo"] for s in spliters]]
              if c and c.lower() not in catalogo]
    if faltan:
        raise PuntosDeTvInvalido(
            "Estos materiales no están en el catálogo de la empresa: " + ", ".join(faltan) + ".")

    def real(c):
        return catalogo[c.lower()] if c else ""

    #  LO ADICIONAL (01/12/2026). Los metros se cobran sobre el cable de la
    #  empresa: sin cable elegido arriba, la app no pregunta metros, y un
    #  precio por metro no tendria sobre que contarse.
    etiqueta = str(datos.get("cobro_etiqueta") or "").strip() or ETIQUETA_POR_DEFECTO
    if len(etiqueta) > 40:
        raise PuntosDeTvInvalido("La etiqueta de lo adicional va hasta 40 letras.")
    incluidos = _entero(datos.get("puntos_incluidos", 1), "Los puntos incluidos", 0, TOPE_DE_PUNTOS)
    precio_punto = _decimal(datos.get("precio_punto_adicional"), "El precio por punto adicional",
                            TOPE_DE_PLATA)
    tramos = _tramos_del_editor(datos)
    if any(t["precio"] for t in tramos) and not cable:
        raise PuntosDeTvInvalido(
            "Para cobrar los metros adicionales elige el cable: sin él no se le preguntan los metros "
            "al técnico.")

    PuntosDeTv.objects.update_or_create(org=org, work_type=work_type, defaults={
        "activo": activo, "conector": real(conector), "cable": real(cable),
        "conectores_por_punto": por_punto, "conectores_de_entrada": entrada,
        "maximo_de_puntos": maximo,
        "spliters": [{"codigo": real(s["codigo"]), "salidas": s["salidas"]} for s in spliters],
        "cobro_etiqueta": etiqueta, "puntos_incluidos": incluidos,
        "precio_punto_adicional": precio_punto,
        "tramos_de_metros": [{"desde": _plata(t["desde"]), "precio": _plata(t["precio"])}
                             for t in tramos],
        #  Las dos columnas de la regla simple (0070) quedan con el primer
        #  tramo: ya no se leen, pero no mienten si alguien las mira.
        "metros_incluidos": tramos[0]["desde"] if tramos else Decimal(0),
        "precio_metro_adicional": tramos[0]["precio"] if tramos else Decimal(0),
    })
    return para_el_editor(org, work_type)


# =============================================================================
#  LO QUE MANDA EL TELEFONO
# =============================================================================
def separar(valores: dict) -> tuple[dict, dict]:
    """(los datos de la plantilla, los del cobro de TV)."""
    tv = {k: v for k, v in valores.items() if str(k).startswith(PREFIJO)}
    return {k: v for k, v in valores.items() if k not in tv}, tv


def _numero_del_telefono(valor, nombre, tope: Decimal) -> Decimal:
    if isinstance(valor, bool) or valor in (None, ""):
        raise CobroInvalido(f"Falta {nombre}.")
    try:
        d = Decimal(str(valor).strip().replace(",", "."))
    except (InvalidOperation, ValueError):
        raise CobroInvalido(f"{nombre[0].upper()}{nombre[1:]} no es un número.") from None
    if not d.is_finite() or d < 0 or d > tope:
        raise CobroInvalido(f"{nombre[0].upper()}{nombre[1:]} está fuera de rango.")
    return d


def validar_cobro(org, work_type, tv: dict) -> dict:
    """Los datos del cobro de TV, limpios, o `CobroInvalido`.

    LA REGLA QUE PIDIO EL USUARIO SE EXIGE ACA: un valor distinto del calculado
    lleva su explicacion. Que lo pida la app no alcanza: una app vieja, o una
    que se equivoque, guardaria un cobro distinto sin decir por que, y es
    justo lo que la oficina necesita leer al recibir la plata.
    """
    from campo.models import PuntosDeTv

    raras = sorted(k for k in tv if k not in CLAVES)
    if raras:
        raise CobroInvalido(f"Datos de TV que no se conocen: {', '.join(raras)}.")
    if not PuntosDeTv.objects.filter(org=org, work_type=work_type).exists():
        raise CobroInvalido("Este trabajo no tiene puntos de TV.")
    faltan = [k for k in CLAVES if k not in tv and k != EXPLICACION]
    if faltan:
        raise CobroInvalido("El cobro de TV va completo en un solo envío.")

    puntos = _numero_del_telefono(tv[PUNTOS], "los puntos", Decimal(TOPE_DE_PUNTOS))
    if puntos != puntos.to_integral_value():
        raise CobroInvalido("Los puntos van en número entero.")
    metros = _numero_del_telefono(tv[METROS], "los metros", TOPE_DE_METROS)
    calculado = _numero_del_telefono(tv[CALCULADO], "el valor calculado", TOPE_DE_PLATA)
    adicional = _numero_del_telefono(tv[ADICIONAL], "el valor cobrado", TOPE_DE_PLATA)
    explicacion = str(tv.get(EXPLICACION) or "").strip()
    if adicional != calculado:
        if len(explicacion) < MIN_EXPLICACION:
            raise CobroInvalido("El valor no es el calculado: escribe por qué.")
        if len(explicacion) > MAX_EXPLICACION:
            raise CobroInvalido(f"La explicación va hasta {MAX_EXPLICACION} letras.")
    else:
        #  Confirmado como correcto: no hay nada que explicar, y un texto
        #  viejo de un intento anterior no puede quedar pegado al valor nuevo.
        explicacion = ""
    return {PUNTOS: int(puntos), METROS: _plata(metros), CALCULADO: _plata(calculado),
            ADICIONAL: _plata(adicional), EXPLICACION: explicacion}


def etiqueta_de(org, work_type) -> str:
    from campo.models import PuntosDeTv

    c = PuntosDeTv.objects.filter(org=org, work_type=work_type).only("cobro_etiqueta").first()
    return (c.cobro_etiqueta if c else "") or ETIQUETA_POR_DEFECTO
