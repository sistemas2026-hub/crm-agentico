# -*- coding: utf-8 -*-
"""
El censo de una caja llena (02/12/2026): que puerto se puede ocupar.

    py -3.13 tests/test_censo_de_caja.py

Corre SIN RED: el proveedor es un ejecutor falso que contesta por precinto.
Afirma sobre el VEREDICTO de cada precinto y sobre lo que SALE del motor, no
sobre que las funciones existan. Ver nucleo/seguimiento/censo_de_caja.py.
"""
from __future__ import annotations

import copy
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))
if sys.stdout.encoding != "utf-8":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from nucleo.config import cargar_config, schema               # noqa: E402
from nucleo.herramientas import http as ejecutor_http          # noqa: E402
from nucleo.seguimiento import censo_de_caja as C              # noqa: E402

fallos: list[str] = []


def afirmar(cond: bool, que: str, detalle: str = "") -> None:
    print(f"  {'ok   ' if cond else 'FALLA'}  {que}" + ("" if cond else f"\n         {detalle}"))
    if not cond:
        fallos.append(que)


CONFIG = cargar_config(RAIZ / "tenants" / "rapilink.config.yaml")
CAJA = "CTO - 2 LA CANDELARIA 2"

#: Lo que «tiene» el proveedor, por precinto. Cada fila trae lo que trae una
#: fila del listado real: id, estado, caja, y datos que NO pueden salir.
PROVEEDOR = {
    "9429": [{"id_servicio": 101, "estado": "Cancelado", "password_cpe": "CTO - 2 LA CANDELARIA 2",
              "cedula": "1098765432", "nombre": "Juan Perez", "password_servicio": "secreto1"}],
    "0123": [{"id_servicio": 102, "estado": "Activo", "password_cpe": CAJA, "cedula": "1"}],
    "5555": [{"id_servicio": 103, "estado": "Suspendido", "password_cpe": CAJA}],
    "7777": [{"id_servicio": 104, "estado": "Cancelado", "password_cpe": "CTO 9 OTRO BARRIO"}],
    "8888": [{"id_servicio": 105, "estado": "Cancelado", "password_cpe": ""}],
    "8889": [{"id_servicio": 106, "estado": "Cancelado", "PASSWORD_CPE": "CAJA NO MARCADA"}],
    "6666": [{"id_servicio": 107, "estado": "Activo", "password_cpe": CAJA},
             {"id_servicio": 108, "estado": "Cancelado", "password_cpe": CAJA}],
    "4444": [{"id_servicio": 109, "estado": "Cancelado", "password_cpe": CAJA},
             {"id_servicio": 110, "estado": "cancelado", "password_cpe": ""}],
    "3333": [{"id_servicio": 111, "estado": "Gratis", "password_cpe": CAJA}],
}
pedidos: list[dict] = []


def _falso(herr, args, tenant, variables_tenant=None):
    pedidos.append(dict(args))
    p = args.get("usuario_cpe")
    if p == "ROMPE":
        raise TimeoutError("el proveedor no contesto")
    if p == "IGNORADO":
        #  Un filtro ignorado: vuelve la lista entera.
        return {"count": 7749, "results": [{"id_servicio": i, "estado": "Cancelado"} for i in range(50)]}
    filas = PROVEEDOR.get(p, [])
    return {"count": len(filas), "results": copy.deepcopy(filas)}


ejecutor_http.ejecutar = _falso


def veredictos(precintos, caja=CAJA, config=CONFIG):
    r = C.censar(config, "rapilink", caja, precintos)
    return {x["precinto"]: (x["veredicto"], x["motivo"]) for x in r["precintos"]}


print("1. la configuracion de la empresa lo declara y lo habilita")
afirmar(C.herramienta(CONFIG) is not None, "la herramienta se encuentra POR SU MARCA")
afirmar(C.disponible(CONFIG), "con estados que liberan, el censo esta disponible")
afirmar(CONFIG.censo_de_caja.estados_que_liberan == ["Cancelado"], "solo «Cancelado» libera en la semilla")

print("\n2. el veredicto de cada precinto")
v = veredictos(["9429", "0123", "5555", "7777", "8888", "8889", "6666", "4444", "3333", "1111"])
afirmar(v["9429"] == ("libre", "cancelado"), "cancelado en ESTA caja: libre", str(v["9429"]))
afirmar(v["0123"] == ("ocupado", "en_uso"), "activo: ocupado")
afirmar(v["5555"] == ("ocupado", "en_uso"), "SUSPENDIDO no libera: sigue siendo cliente")
afirmar(v["3333"] == ("ocupado", "en_uso"), "un estado que no está en la lista no libera")
afirmar(v["7777"] == ("revisar", "otra_caja"), "cancelado pero con OTRA caja cargada: revisa la oficina")
afirmar(v["8888"] == ("libre", "cancelado"), "cancelado SIN caja cargada: libre (44 % no la tiene)")
afirmar(v["8889"] == ("libre", "cancelado"), "«CAJA NO MARCADA» (y en mayúsculas el campo) no es otra caja")
afirmar(v["6666"] == ("revisar", "varios"), "repetido entre un activo y un cancelado: revisa la oficina")
afirmar(v["4444"] == ("libre", "cancelado"), "repetido, pero todos cancelados: libre")
afirmar(v["1111"] == ("revisar", "sin_cliente"), "sin cliente con ese precinto: revisa la oficina")

print("\n3. la caja se compara sin signos ni mayúsculas, pero completa")
afirmar(veredictos(["9429"], caja="cto 2 la candelaria 2")["9429"] == ("libre", "cancelado"),
        "«cto 2 la candelaria 2» es la misma caja que «CTO - 2 LA CANDELARIA 2»")
afirmar(veredictos(["9429"], caja="CTO 2")["9429"] == ("revisar", "otra_caja"),
        "«CTO 2» NO es «CTO - 2 LA CANDELARIA 2»: un prefijo no alcanza")

print("\n4. el precinto viaja tal cual: el filtro compara texto")
pedidos.clear()
veredictos(["0123", " 0123 ", "0123"])
afirmar([p["usuario_cpe"] for p in pedidos] == ["0123"],
        "con su cero adelante, sin espacios, y una sola vez", str(pedidos))

print("\n5. lo que no se pudo leer no se inventa")
v = veredictos(["ROMPE", "IGNORADO", "9429"])
afirmar(v["ROMPE"] == ("no_se_pudo", "no_se_pudo_leer"), "el proveedor no contestó: no_se_pudo")
afirmar(v["IGNORADO"] == ("no_se_pudo", "no_se_pudo_leer"),
        "una respuesta con la lista entera no es la de un precinto (filtro ignorado)")
afirmar(v["9429"] == ("libre", "cancelado"), "y los demás se siguen leyendo")

print("\n6. lo que SALE del motor")
r = C.censar(CONFIG, "rapilink", CAJA, ["9429"])
texto = repr(r)
for dato in ("1098765432", "Juan Perez", "secreto1", "LA CANDELARIA"):
    afirmar(dato not in texto, f"no sale «{dato}»", texto)
afirmar(r["precintos"][0]["servicios"] == ["101"], "sale el id del cliente, para la oficina")

print("\n7. falla CERRADO")
sin_estados = CONFIG.model_copy(deep=True)
sin_estados.censo_de_caja.estados_que_liberan = []
afirmar(C.censar(sin_estados, "rapilink", CAJA, ["9429"]) == {"disponible": False, "precintos": []},
        "sin estados que liberan, no hay censo: ningún puerto sale libre por omisión")
sin_herr = CONFIG.model_copy(deep=True)
sin_herr.herramientas = [h for h in sin_herr.herramientas if not h.busca_cliente_por_precinto]
afirmar(not C.disponible(sin_herr), "sin la herramienta, tampoco")
for caja, precintos, dice in (("", ["9429"], "caja"), (CAJA, [], "precinto"),
                              (CAJA, ["  "], "precinto"), (CAJA, [{"x": 1}], "texto"),
                              (CAJA, [str(i) for i in range(49)], "hasta 48")):
    try:
        C.censar(CONFIG, "rapilink", caja, precintos)
        afirmar(False, f"rechaza un censo mal formado ({dice})")
    except C.CensoInvalido as e:
        afirmar(dice in str(e), f"rechaza un censo mal formado ({dice})", str(e))

print("\n8. el esquema no la deja salir por otra puerta")
base = next(h for h in CONFIG.herramientas if h.busca_cliente_por_precinto).model_dump()
for cambio, dice in (({"invocable_por_servicio": True}, "invocable_por_servicio"),
                     #  Con confirmacion, para llegar a ESTA regla y no a la
                     #  general de «toda escritura se confirma».
                     ({"solo_lectura": False, "requiere_confirmacion": True}, "solo lectura"),
                     ({"parametros_de_busqueda_por_precinto": None}, "van juntos")):
    try:
        schema.Herramienta.model_validate({**base, **cambio})
        afirmar(False, f"el esquema rechaza {cambio}")
    except Exception as e:                                       # noqa: BLE001
        afirmar(dice in str(e), f"el esquema rechaza {cambio}", str(e)[:200])
try:
    schema.CensoDeCaja(estados_que_liberan=["Cancelado", "cancelado"])
    afirmar(False, "estados repetidos se rechazan")
except Exception:                                                # noqa: BLE001
    afirmar(True, "estados repetidos se rechazan")
try:
    schema.Herramienta.model_validate({**base, "metodo": "POST"})
    afirmar(False, "la búsqueda por precinto solo va por GET")
except Exception as e:                                           # noqa: BLE001
    afirmar("no es GET" in str(e), "la búsqueda por precinto solo va por GET", str(e)[:200])
#  Ningun agente la puede tener (medido por la auditoria de frontera: quitar
#  la marca de la lista `del_alta` dejaba este archivo en verde).
crudo = CONFIG.model_dump()
rol = next(iter(crudo["roles"]))
crudo["roles"][rol]["puede_consultar"] = [*crudo["roles"][rol]["puede_consultar"],
                                          "buscar_cliente_por_precinto"]
try:
    schema.TenantConfig.model_validate(crudo)
    afirmar(False, "ningún rol del modelo la puede consultar")
except Exception as e:                                           # noqa: BLE001
    afirmar("buscar_cliente_por_precinto" in str(e), "ningún rol del modelo la puede consultar",
            str(e)[:300])

print("\n9. lo que al compararse queda VACIO no libera (auditoria de frontera)")
for raro in (["-"], ["Cancelado", "?"], ["取消"]):
    try:
        schema.CensoDeCaja(estados_que_liberan=raro)
        afirmar(False, f"el esquema rechaza {raro}")
    except Exception as e:                                       # noqa: BLE001
        afirmar("letras ni numeros" in str(e), f"el esquema rechaza {raro}", str(e)[:200])
pb = next(h for h in CONFIG.herramientas if h.busca_cliente_por_precinto).parametros_de_busqueda_por_precinto
colado = schema.CensoDeCaja.model_construct(estados_que_liberan=["-"], cajas_sin_dato=[])
for fila in ({"id_servicio": 1, "password_cpe": CAJA}, {"id_servicio": 1, "estado": None,
                                                        "password_cpe": CAJA}):
    afirmar(C.clasificar([fila], CAJA, pb, colado) == ("ocupado", "en_uso"),
            "aunque se cuele un «-», una fila sin estado NO sale libre", str(fila))
afirmar(C.clasificar([{"id_servicio": 1, "estado": "Cancelado"}], CAJA, pb, CONFIG.censo_de_caja)
        == ("no_se_pudo", "no_se_pudo_leer"),
        "la fila SIN el campo de la caja no es una caja vacía: no se pudo comparar")
afirmar(C.clasificar([{"id_servicio": 1, "estado": "Cancelado", "password_cpe": None}], CAJA, pb,
                     CONFIG.censo_de_caja) == ("libre", "cancelado"),
        "y el campo presente pero vacío sí es caja vacía (44 % medido)")

print("\n10. la configuración del PON y de la dirección (03/12/2026)")
afirmar(CONFIG.censo_de_caja.estados_con_onu == ["Activo", "Suspendido"],
        "en la semilla, activos y suspendidos tienen ONU")
afirmar(CONFIG.censo_de_caja.umbral_de_direccion is None,
        "el aviso de dirección sale APAGADO: sin umbral por defecto")
herr_pon = next((h for h in CONFIG.herramientas if h.lee_pon_de_onu), None)
afirmar(herr_pon is not None and herr_pon.parametros_de_pon.campo_tarjeta == "board",
        "la herramienta del PON se encuentra por su marca y sabe dónde viene la tarjeta")
afirmar(C.herramienta_de_pon(CONFIG) is herr_pon, "y el motor la encuentra por la marca")
afirmar(pb.campo_sn_onu == "sn_onu" and pb.campo_direccion == "direccion",
        "la búsqueda por precinto sabe dónde vienen el serial y la dirección")
base_pon = herr_pon.model_dump() if herr_pon else {}
for cambio, dice in (({"parametros_de_pon": None}, "van juntos"),
                     ({"metodo": "POST"}, "no es GET"),
                     ({"solo_lectura": False, "requiere_confirmacion": True}, "solo lectura")):
    try:
        schema.Herramienta.model_validate({**base_pon, **cambio})
        afirmar(False, f"el esquema rechaza la del PON con {cambio}")
    except Exception as e:                                       # noqa: BLE001
        afirmar(dice in str(e), f"el esquema rechaza la del PON con {cambio}", str(e)[:200])
crudo = CONFIG.model_dump()
rol = next(iter(crudo["roles"]))
crudo["roles"][rol]["puede_consultar"] = [*crudo["roles"][rol]["puede_consultar"], "leer_pon_de_onu"]
try:
    schema.TenantConfig.model_validate(crudo)
    afirmar(False, "ningún rol del modelo puede leer el PON del censo")
except Exception as e:                                           # noqa: BLE001
    afirmar("leer_pon_de_onu" in str(e), "ningún rol del modelo puede leer el PON del censo",
            str(e)[:300])
for umbral, vale in ((0, True), (0.25, True), (1, True), (1.5, False), (-0.1, False)):
    try:
        schema.CensoDeCaja(umbral_de_direccion=umbral)
        afirmar(vale, f"umbral {umbral} {'se acepta' if vale else 'se rechaza'}")
    except Exception:                                            # noqa: BLE001
        afirmar(not vale, f"umbral {umbral} {'se acepta' if vale else 'se rechaza'}")
try:
    schema.CensoDeCaja(estados_con_onu=["Activo", "activo"])
    afirmar(False, "estados con ONU repetidos se rechazan")
except Exception:                                                # noqa: BLE001
    afirmar(True, "estados con ONU repetidos se rechazan")
from nucleo.config import editor                                 # noqa: E402
doc: dict = {}
editor._mutar_censo_de_caja(doc, {"umbral_de_direccion": 0.25, "estados_con_onu": ["Activo"]})
afirmar(doc["censo_de_caja"] == {"umbral_de_direccion": 0.25, "estados_con_onu": ["Activo"]},
        "el editor guarda el umbral y los estados con ONU", str(doc))
editor._mutar_censo_de_caja(doc, {"umbral_de_direccion": None})
afirmar(doc["censo_de_caja"]["umbral_de_direccion"] is None, "y el umbral se puede apagar")
for valores, dice in (({"umbral_de_direccion": "x"}, "numero"), ({"otra": 1}, "no se pueden cambiar"),
                      ({"umbral_de_direccion": True}, "numero")):
    try:
        editor._mutar_censo_de_caja({}, valores)
        afirmar(False, f"el editor rechaza {valores}")
    except editor.ErrorEdicion as e:
        afirmar(dice in str(e), f"el editor rechaza {valores}", str(e))

print()
if fallos:
    print(f"[FALLA] {len(fallos)} comprobacion(es) no pasaron.")
    raise SystemExit(1)
print("[OK] El censo libera solo lo cancelado de esa caja, y no saca la ficha.")
