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
import json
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


def _activo(i: int, sn: str, estado: str = "Activo") -> list[dict]:
    return [{"id_servicio": 200 + i, "estado": estado, "password_cpe": CAJA, "sn_onu": sn,
             "direccion": ""}]


def _onu(olt: str, tarjeta: str, puerto: str, caja: str = "CTO 56") -> dict:
    #  Lo que devuelve get_onu_details YA extraido de `onu_details`, con el
    #  nombre del cliente que NO puede salir.
    return {"olt_id": olt, "olt_name": f"OLT-X{olt}", "board": tarjeta, "port": puerto,
            "odb_name": caja, "name": "NOMBRE SECRETO", "sn": "no sale"}


#: El PON (03/12/2026): cuatro activos en 3/1/3, uno en 3/2/7, un cancelado,
#: un activo sin serial, un precinto con dos clientes en PON distintos.
PROVEEDOR.update({
    "A1": _activo(1, "HWTC00000001"), "A2": _activo(2, "HWTC00000002"),
    "A3": _activo(3, "HWTC00000003", "Suspendido"), "A4": _activo(4, "HWTC00000004"),
    "B1": _activo(5, "HWTC00000005"), "B2": _activo(6, "HWTC00000007"),
    "C1": [{"id_servicio": 207, "estado": "Cancelado", "password_cpe": CAJA, "sn_onu": "",
            "direccion": ""}],
    "D1": _activo(8, ""),
    "E1": _activo(9, "HWTC00000001") + _activo(10, "HWTC00000005"),
    "F1": _activo(11, "HWTC00000006"),
    "G1": _activo(12, "ROMPE_ONU"),
})
ONUS = {"HWTC00000001": _onu("3", "1", "3"), "HWTC00000002": _onu("3", "1", "3"),
        "HWTC00000003": _onu("3", "1", "3"), "HWTC00000004": _onu("3", "1", "3", ""),
        "HWTC00000005": _onu("3", "2", "7", "CTO 9"), "HWTC00000007": _onu("3", "2", "7"),
        "HWTC00000006": {**_onu("3", "1", "3"), "board": ""}}
llamadas_onu: list[str] = []


def _falso(herr, args, tenant, variables_tenant=None):
    if getattr(herr, "lee_pon_de_onu", False):
        sn = args.get("sn_onu")
        llamadas_onu.append(sn)
        if sn == "ROMPE_ONU":
            #  Como un cliente HTTP de verdad: el mensaje trae la URL, y en
            #  ella el serial.
            raise TimeoutError(f"no contesto https://x.smartolt.com/api/onu/get_onu_details/{sn}")
        if sn not in ONUS:
            raise ValueError("400 Invalid parameters")
        return copy.deepcopy(ONUS[sn])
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
#  EL NOMBRE SALE, y solo en `nombres` (03/12/2026, el usuario: «otra columna
#  que aparezca el nombre del cliente»). Es para la pantalla de la oficina;
#  la cedula, las claves y la caja siguen sin salir.
afirmar(r["precintos"][0].get("nombres") == ["Juan Perez"], "sale el nombre, para la oficina",
        str(r["precintos"][0]))
texto = repr({**r, "precintos": [{k: v for k, v in x.items() if k != "nombres"}
                                 for x in r["precintos"]]})
for dato in ("1098765432", "Juan Perez", "secreto1", "LA CANDELARIA"):
    afirmar(dato not in texto, f"no sale «{dato}» fuera de `nombres`", texto)
afirmar(r["precintos"][0]["servicios"] == ["101"], "sale el id del cliente, para la oficina")
SIN_NOMBRE = CONFIG.model_copy(deep=True)
for h in SIN_NOMBRE.herramientas:
    if h.parametros_de_busqueda_por_precinto is not None:
        h.parametros_de_busqueda_por_precinto.campo_nombre = ""
r = C.censar(SIN_NOMBRE, "rapilink", CAJA, ["9429"])
afirmar("Juan Perez" not in repr(r) and r["precintos"][0].get("nombres") == [],
        "sin `campo_nombre` el nombre no sale", repr(r)[:300])
#  Revisor de PII (03/12/2026): `campo_nombre` mal puesto mostraria una
#  credencial en la columna «Cliente». El esquema lo rechaza...
pb_dump = next(h for h in CONFIG.herramientas
               if h.parametros_de_busqueda_por_precinto is not None
               ).parametros_de_busqueda_por_precinto.model_dump()
for malo in ("password_cpe", "password_servicio", "cedula", "Clave_WiFi", "api_token"):
    try:
        schema.ParametrosDeBusquedaPorPrecinto.model_validate({**pb_dump, "campo_nombre": malo})
        afirmar(False, f"el esquema rechaza campo_nombre={malo}")
    except ValueError as e:
        afirmar("campo_nombre" in str(e), f"el esquema rechaza campo_nombre={malo}", str(e)[:200])
#  ...y un valor que no es texto (un objeto anidado arrastra lo que trae) no sale.
PROVEEDOR["NOMBRE_OBJETO"] = [{"id_servicio": 120, "estado": "Activo", "password_cpe": CAJA,
                               "nombre": {"id": 1, "password": "secreto9"}}]
r = C.censar(CONFIG, "rapilink", CAJA, ["NOMBRE_OBJETO"])
afirmar(r["precintos"][0]["nombres"] == [""] and "secreto9" not in repr(r),
        "un nombre que no es texto sale vacío", repr(r)[:300])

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
from nucleo.config.editor import _es_de_sistema as editor_es_de_sistema  # noqa: E402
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
afirmar(editor_es_de_sistema(herr_pon),
        "/agentes NO la ofrece para un agente: es una herramienta del sistema (revisión de PII)")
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

print("\n11. el PON de la caja y la señal de cada precinto (03/12/2026)")
SIN_ONU = CONFIG.model_copy(deep=True)
SIN_ONU.censo_de_caja.estados_con_onu = []


def pones(precintos, config=CONFIG):
    r = C.censar(config, "rapilink", CAJA, precintos)
    return r, {x["precinto"]: x.get("pon") for x in r["precintos"]}


r, p = pones(["A1", "A2", "A3", "A4", "B1", "C1", "D1"])
afirmar(r.get("pon_de_la_caja") == {"olt": "3", "nombre_olt": "OLT-X3", "tarjeta": "1",
                                    "puerto": "3", "caja": "CTO 56"},
        "el PON de la caja es el de la mayoría, con el nombre de caja más repetido",
        str(r.get("pon_de_la_caja")))
afirmar(all(p[x] == "coincide" for x in ("A1", "A2", "A3", "A4")),
        "activos y suspendidos en ese PON: coincide", str(p))
afirmar(p["B1"] == "otro_pon", "el que está en otro PON: otro_pon", str(p))
afirmar(p["C1"] == "sin_dato" and p["D1"] == "sin_dato",
        "cancelado y activo sin serial: sin_dato, nunca otro_pon", str(p))
mismos = ["A1", "A2", "A3", "A4", "B1", "C1", "D1", "9429", "7777", "6666", "1111"]
afirmar(veredictos(mismos) == veredictos(mismos, config=SIN_ONU),
        "LOS VEREDICTOS SON LOS MISMOS con y sin SmartOLT, precinto por precinto")
_, p = pones(["A1", "A2", "A3", "E1"])
afirmar(p["E1"] == "otro_pon", "un precinto con dos clientes toma la peor señal", str(p))
#  EN CUAL PUERTO FIGURA (03/12/2026): la oficina veia «otro puerto» sin saber
#  cual. Es topologia de la red, como el PON de la caja; el nombre del cliente
#  que trae SmartOLT no sale.
r, _ = pones(["A1", "A2", "A3", "A4", "B1", "E1"])
donde = {x["precinto"]: x.get("pon_donde_figura") for x in r["precintos"]}
otro = {"olt": "3", "nombre_olt": "OLT-X3", "tarjeta": "2", "puerto": "7", "caja": "CTO 9"}
afirmar(donde["B1"] == otro, "el de otro PON dice en cual figura", str(donde["B1"]))
afirmar(donde["E1"] == otro, "con dos clientes, el PON que NO es el de la caja", str(donde["E1"]))
afirmar(donde["A1"] is None, "el que coincide no trae otro PON", str(donde["A1"]))
afirmar("NOMBRE SECRETO" not in json.dumps(r, ensure_ascii=False),
        "el nombre del cliente de SmartOLT no sale en el censo")
_, p = pones(["A1", "C1"])
r1, _ = pones(["A1", "C1"])
afirmar(r1["pon_de_la_caja"] is None and p["A1"] == "sin_dato",
        "con un solo PON leído no hay PON de la caja", str(r1["pon_de_la_caja"]))
r2, p = pones(["A1", "A2", "B1", "B2"])
afirmar(r2["pon_de_la_caja"] is None and set(p.values()) == {"sin_dato"},
        "dos contra dos: sin PON de la caja", str(p))
import contextlib                                                # noqa: E402
import io                                                        # noqa: E402

log = io.StringIO()
with contextlib.redirect_stdout(log), contextlib.redirect_stderr(log):
    _, p = pones(["A1", "A2", "A3", "G1", "F1"])
afirmar("no se pudo leer el PON" in log.getvalue(), "el fallo de SmartOLT queda en el log",
        log.getvalue()[:200])
afirmar("ROMPE_ONU" not in log.getvalue() and "smartolt.com" not in log.getvalue(),
        "y el log NO lleva el serial ni la URL (revisión de PII)", log.getvalue()[:300])
afirmar(p["G1"] == "sin_dato" and p["A1"] == "coincide",
        "SmartOLT no contesta para uno: ese queda sin_dato y los demás siguen", str(p))
afirmar(p["F1"] == "sin_dato", "una ONU sin tarjeta es sin_dato, no un PON roto que coincida", str(p))
#  La tarjeta 0 existe (medido el 03/12/2026: la ONU de prueba esta en la
#  tarjeta «0»). Si un dia llega como NUMERO, `0 or ""` la borraria.
for i, sn in enumerate(("HWTCN0000001", "HWTCN0000002", "HWTCN0000003")):
    PROVEEDOR[f"N{i}"] = _activo(500 + i, sn)
    ONUS[sn] = {**_onu("4", "0", "10"), "olt_id": 4, "board": 0, "port": 10}
r, p = pones(["N0", "N1", "N2"])
afirmar(r["pon_de_la_caja"] is not None and r["pon_de_la_caja"]["tarjeta"] == "0"
        and set(p.values()) == {"coincide"},
        "la tarjeta 0 que llega como número es la tarjeta «0», no un PON a medias",
        str(r["pon_de_la_caja"]))
llamadas_onu.clear()
pones(["A1", "E1", "A2", "A3"])
afirmar(llamadas_onu.count("HWTC00000001") == 1, "el mismo serial se consulta UNA vez",
        str(llamadas_onu))
for i in range(30):
    PROVEEDOR[f"T{i}"] = _activo(300 + i, f"HWTCT{i:07d}")
    ONUS[f"HWTCT{i:07d}"] = _onu("3", "1", "3")
llamadas_onu.clear()
pones([f"T{i}" for i in range(30)])
#  PETICIONES, NO LLAMADAS (auditoria independiente, 03/12/2026): con el
#  reintento en hexadecimal cada llamada puede ser DOS peticiones a SmartOLT.
afirmar(len(llamadas_onu) * 2 <= C.MAXIMO_DE_PETICIONES_ONU == 24,
        "como mucho 24 PETICIONES a SmartOLT por censo, contando el reintento hexadecimal",
        str(len(llamadas_onu)))
llamadas_onu.clear()
r, p = pones(["A1", "A2", "A3"], config=SIN_ONU)
afirmar(not llamadas_onu and r["pon_de_la_caja"] is None,
        "sin estados con ONU no se consulta SmartOLT")
r, _ = pones(["A1", "A2", "A3", "B1"])
texto = repr(r)
for dato in ("HWTC0000000", "NOMBRE SECRETO", "no sale"):
    afirmar(dato not in texto, f"no sale «{dato}»", texto[:300])

print("\n11b. lo que encontró la auditoría independiente (03/12/2026)")
herr_pon_cfg = C.herramienta_de_pon(CONFIG)
afirmar(herr_pon_cfg.timeout_segundos == 5,
        "cada petición del PON espera como mucho 5 s (no los 15 del ejecutor)")
#  C1: SmartOLT COLGADO (no caido rapido). Un reloj falso avanza 10 s por
#  consulta: el censo corta por presupuesto y los veredictos salen igual.
reloj = [0.0]
ahora_real = C._ahora
C._ahora = lambda: reloj[0]
ejecutar_lento = ejecutor_http.ejecutar


def _lento(herr, args, tenant, variables_tenant=None):
    if getattr(herr, "lee_pon_de_onu", False):
        reloj[0] += 10
    return ejecutar_lento(herr, args, tenant, variables_tenant)


ejecutor_http.ejecutar = _lento
llamadas_onu.clear()
r = C.censar(CONFIG, "rapilink", CAJA, [f"T{i}" for i in range(30)])
ejecutor_http.ejecutar = ejecutar_lento
C._ahora = ahora_real
afirmar(len(llamadas_onu) <= C.PRESUPUESTO_SMARTOLT_SEGUNDOS // 10 + 1,
        "con SmartOLT lento se corta por TIEMPO TOTAL, no se espera a 24", str(len(llamadas_onu)))
afirmar(len(r["precintos"]) == 30 and all(x["veredicto"] == "ocupado" for x in r["precintos"]),
        "y los 30 veredictos de WispHub salen igual")
#  Y si SmartOLT no reconoce nada, 3 fallos seguidos cortan.
for i in range(10):
    PROVEEDOR[f"U{i}"] = _activo(600 + i, f"DESCONOCIDA{i:04d}")
llamadas_onu.clear()
pones([f"U{i}" for i in range(10)])
afirmar(len(llamadas_onu) == 3, "3 fallos seguidos de SmartOLT cortan las consultas",
        str(len(llamadas_onu)))
#  I2: la mayoria cuenta PRECINTOS (puertos de la caja), no ONUs. Un precinto
#  mal leido con 4 clientes de otra caja no impone su PON.
for i, sn in enumerate(("HWTCP0000001", "HWTCP0000002", "HWTCP0000003")):
    PROVEEDOR[f"P{i}"] = _activo(700 + i, sn)
    ONUS[sn] = _onu("3", "1", "3")
PROVEEDOR["MAL"] = sum((_activo(710 + i, f"HWTCM000000{i}") for i in range(4)), [])
for i in range(4):
    ONUS[f"HWTCM000000{i}"] = _onu("3", "1", "9")
r, p = pones(["P0", "P1", "P2", "MAL"])
afirmar((r["pon_de_la_caja"] or {}).get("puerto") == "3",
        "el PON de la caja lo deciden 3 precintos, no las 4 ONUs de uno solo",
        str(r["pon_de_la_caja"]))
afirmar(p["MAL"] == "otro_pon" and p["P0"] == "coincide", "y el mal leído es el marcado", str(p))

print("\n12. la dirección, entre los clientes de la caja (03/12/2026)")


def _con_direccion(i: int, estado: str, direccion: str) -> list[dict]:
    return [{"id_servicio": 400 + i, "estado": estado, "password_cpe": CAJA, "sn_onu": "",
             "direccion": direccion}]


PROVEEDOR.update({
    "Z1": _con_direccion(1, "Activo", "Calle 5 # 10-20 La Candelaria"),
    "Z2": _con_direccion(2, "Cancelado", "cl 5 no 10 34 la candelaria"),
    "Z3": _con_direccion(3, "Activo", "Calle 5 # 10-50 Barrio La Candelaria"),
    "Z4": _con_direccion(4, "Suspendido", "Carrera 11 # 5-12 La Candelaria"),
    #  Cancelado y LIBRE, de otra zona: el precinto mal leido que sale libre.
    "Z5": _con_direccion(5, "Cancelado", "Carrera 80 # 120-15 Villa del Rey"),
})
CON_UMBRAL = CONFIG.model_copy(deep=True)
CON_UMBRAL.censo_de_caja.umbral_de_direccion = 0.25
ZONA = ["Z1", "Z2", "Z3", "Z4", "Z5"]


def direcciones(config):
    r = C.censar(config, "rapilink", CAJA, ZONA)
    return r, {x["precinto"]: (x.get("direccion"), x.get("similitud_de_direccion"))
               for x in r["precintos"]}


r, d = direcciones(CON_UMBRAL)
afirmar(d["Z5"][0] == "no_se_parece", "la de otra zona: no_se_parece", str(d))
afirmar(all(d[z][0] == "se_parece" for z in ("Z1", "Z2", "Z3", "Z4")), "las de la zona: se_parece",
        str(d))
afirmar({x["precinto"]: x["veredicto"] for x in r["precintos"]}["Z5"] == "libre",
        "la señal llega TAMBIÉN al precinto libre, y no le cambia el veredicto")
_, d = direcciones(CONFIG)
afirmar(all(v[0] == "sin_dato" for v in d.values()), "sin umbral (la semilla): ningún aviso", str(d))
afirmar(all(isinstance(v[1], float) for v in d.values()),
        "pero la similitud se calcula igual, para medirla", str(d))
CERO = CONFIG.model_copy(deep=True)
CERO.censo_de_caja.umbral_de_direccion = 0
_, d = direcciones(CERO)
afirmar("no_se_parece" not in {v[0] for v in d.values()}, "con umbral 0 nadie «no se parece»", str(d))
#  M1 (auditoria): dos filas del MISMO precinto no se comparan entre si. Un
#  cliente recontratado en la misma casa no «se parece» a si mismo.
PROVEEDOR["ZZ"] = (_con_direccion(6, "Cancelado", "Carrera 80 # 120-15 Villa del Rey")
                   + _con_direccion(7, "Activo", "Carrera 80 # 120-15 Villa del Rey"))
r = C.censar(CON_UMBRAL, "rapilink", CAJA, ["Z1", "Z2", "Z3", "ZZ"])
dz = {x["precinto"]: (x["direccion"], x["similitud_de_direccion"]) for x in r["precintos"]}
afirmar(dz["ZZ"][0] == "no_se_parece", "un precinto con dos filas de otra zona: no_se_parece",
        str(dz))
r = C.censar(CON_UMBRAL, "rapilink", CAJA, ["Z1", "ZZ"])
afirmar(all(x["similitud_de_direccion"] is None for x in r["precintos"]),
        "dos precintos son dos, aunque sean tres filas: no se decide")
r = C.censar(CON_UMBRAL, "rapilink", CAJA, ["Z1", "Z2"])
afirmar(all(x["direccion"] == "sin_dato" and x["similitud_de_direccion"] is None
            for x in r["precintos"]), "con dos direcciones no se decide")
r, _ = direcciones(CON_UMBRAL)
texto = repr(r)
for dato in ("Candelaria", "candelaria", "Villa del Rey", "Carrera 80"):
    afirmar(dato not in texto, f"no sale «{dato}»", texto[:300])

print("\n13. cargar el PON en la base: solo lo nuevo, sin pisar (cli/activar_pon_del_censo.py)")
import importlib.util                                            # noqa: E402

import yaml                                                      # noqa: E402

_spec = importlib.util.spec_from_file_location("activar_pon", RAIZ / "cli" / "activar_pon_del_censo.py")
activar_pon = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(activar_pon)
semilla = yaml.safe_load((RAIZ / "tenants" / "rapilink.config.yaml").read_text(encoding="utf-8"))
base = copy.deepcopy(semilla)
#  Como esta HOY la base de produccion: sin la herramienta ni los campos.
base["herramientas"] = [h for h in base["herramientas"] if h["nombre"] != "leer_pon_de_onu"]
for h in base["herramientas"]:
    for k in ("campo_sn_onu", "campo_direccion"):
        (h.get("parametros_de_busqueda_por_precinto") or {}).pop(k, None)
base["censo_de_caja"] = {"estados_que_liberan": ["Cancelado", "Retirado"],
                         "cajas_sin_dato": ["CAJA NO MARCADA"]}
cambios = activar_pon.mutar(base, semilla)
schema.TenantConfig.model_validate(base)
afirmar(any(h["nombre"] == "leer_pon_de_onu" for h in base["herramientas"]),
        "agrega la herramienta del PON", str(cambios))
pbb = next(h for h in base["herramientas"] if h.get("busca_cliente_por_precinto"))
afirmar(pbb["parametros_de_busqueda_por_precinto"]["campo_sn_onu"] == "sn_onu"
        and pbb["parametros_de_busqueda_por_precinto"]["campo_direccion"] == "direccion",
        "agrega dónde vienen el serial y la dirección")
afirmar(base["censo_de_caja"]["estados_con_onu"] == ["Activo", "Suspendido"]
        and base["censo_de_caja"]["estados_que_liberan"] == ["Cancelado", "Retirado"],
        "agrega los estados con ONU SIN pisar lo que la oficina cambió", str(base["censo_de_caja"]))
base["censo_de_caja"]["estados_con_onu"] = ["Activo"]
cambios = activar_pon.mutar(base, semilla)
afirmar(base["censo_de_caja"]["estados_con_onu"] == ["Activo"]
        and sum(h["nombre"] == "leer_pon_de_onu" for h in base["herramientas"]) == 1,
        "correrlo dos veces no duplica ni pisa", str(cambios))
#  Como esta la base DESPUES de la v388: todo menos el nombre (03/12/2026).
v388 = copy.deepcopy(semilla)
for h in v388["herramientas"]:
    (h.get("parametros_de_busqueda_por_precinto") or {}).pop("campo_nombre", None)
cambios = activar_pon.mutar(v388, semilla)
pbv = next(h for h in v388["herramientas"] if h.get("busca_cliente_por_precinto"))
afirmar(pbv["parametros_de_busqueda_por_precinto"].get("campo_nombre") == "nombre"
        and any("campo_nombre: SE AGREGA" in c for c in cambios),
        "sobre la v388 agrega solo dónde viene el nombre", str(cambios))

print()
if fallos:
    print(f"[FALLA] {len(fallos)} comprobacion(es) no pasaron.")
    raise SystemExit(1)
print("[OK] El censo libera solo lo cancelado de esa caja, y no saca la ficha.")
