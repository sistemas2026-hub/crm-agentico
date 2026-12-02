# -*- coding: utf-8 -*-
"""
================================================================================
 WHATSAPP EN EL MES: LO QUE COBRA META Y LO QUE MANDO DEXTER  --  01/12/2026
================================================================================
    py -3.13 tests/test_consumo_whatsapp.py

Corre sin base y sin red. Dos piezas:

  whatsapp.uso_del_mes   lee 'pricing_analytics' de Meta (formato copiado de su
                         documentacion, 02/12/2026) y lo junta por categoria y
                         tipo. Un costo que Meta no manda es None, no 0.
  GET /consumo/whatsapp  arma la pantalla: Meta (o por que no hay dato), lo que
                         salio desde Dexter este mes por quien lo escribio, y
                         cuantos mensajes lleva cada tipo de caso.
================================================================================
"""
from __future__ import annotations

import contextlib
import sys
from pathlib import Path
from types import SimpleNamespace

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))

from nucleo.canales import api, whatsapp                            # noqa: E402

fallos: list[str] = []


def comprobar(condicion: bool, que: str, detalle="") -> None:
    print(f"  {'[ok]  ' if condicion else '[FALLA]'} {que}")
    if not condicion:
        fallos.append(f"{que} {detalle}")


class Respuesta:
    def __init__(self, status, cuerpo):
        self.status_code, self._cuerpo = status, cuerpo

    def json(self):
        return self._cuerpo


#  La forma de la respuesta, como la muestra la documentacion de Meta.
META = {"pricing_analytics": {"data": [{"data_points": [
    {"start": 1, "end": 2, "pricing_type": "FREE_CUSTOMER_SERVICE", "pricing_category": "SERVICE",
     "volume": 40, "cost": 0},
    {"start": 2, "end": 3, "pricing_type": "FREE_CUSTOMER_SERVICE", "pricing_category": "SERVICE",
     "volume": 60, "cost": 0},
    {"start": 2, "end": 3, "pricing_type": "REGULAR", "pricing_category": "SERVICE",
     "volume": 5, "cost": 0.04},
    {"start": 2, "end": 3, "pricing_type": "REGULAR", "pricing_category": "UTILITY",
     "volume": 3, "cost": 0.03},
]}]}}

pedidos: list = []
CFG_WA = SimpleNamespace(canales=SimpleNamespace(whatsapp=SimpleNamespace(
    activo=True, api_base="https://graph.example", version_api="v23.0",
    waba_id_ref="WABA", token_ref="TOKEN", phone_number_id_ref="PHONE")))

reales = (whatsapp.requests.get, whatsapp._secreto)
whatsapp._secreto = lambda tenant, ref, que: f"<{ref}>"
try:
    print("\n" + "=" * 78 + "\n  1. LO QUE META CUENTA Y COBRA\n" + "=" * 78)

    def get(url, headers=None, params=None, timeout=None):
        pedidos.append((url, params))
        return Respuesta(200, META)
    whatsapp.requests.get = get
    u = whatsapp.uso_del_mes(CFG_WA, "prueba", 1700000000, 1700500000)
    url, params = pedidos[-1]
    comprobar(url == "https://graph.example/v23.0/<WABA>", "pide a la cuenta (waba), en la version del canal", url)
    comprobar(params["fields"] == "pricing_analytics.start(1700000000).end(1700500000)"
              ".granularity(DAILY).dimensions(PRICING_CATEGORY,PRICING_TYPE)",
              "con el campo y la sintaxis de la documentacion", params["fields"])
    comprobar(u["servicio_gratis"] == 100 and u["servicio_cobrado"] == 5,
              "junta los dias: 100 de servicio gratis y 5 cobrados", str(u))
    comprobar(u["volumen"] == 108 and abs(u["costo"] - 0.07) < 1e-9, "totales: 108 mensajes, 0,07", str(u))
    comprobar({(f["categoria"], f["tipo"]) for f in u["filas"]} ==
              {("SERVICE", "FREE_CUSTOMER_SERVICE"), ("SERVICE", "REGULAR"), ("UTILITY", "REGULAR")},
              "una fila por categoria y tipo")

    sin_costo = {"pricing_analytics": {"data": [{"data_points": [
        {"pricing_type": "REGULAR", "pricing_category": "SERVICE", "volume": 7}]}]}}
    whatsapp.requests.get = lambda *a, **k: Respuesta(200, sin_costo)
    u = whatsapp.uso_del_mes(CFG_WA, "prueba", 1, 2)
    comprobar(u["costo"] is None and u["filas"][0]["costo"] is None,
              "sin costo en la respuesta (linea de credito de un proveedor): None, no 0", str(u))

    whatsapp.requests.get = lambda *a, **k: Respuesta(400, {"error": {"code": 100, "message": "x"}})
    try:
        whatsapp.uso_del_mes(CFG_WA, "prueba", 1, 2)
        comprobar(False, "un error de Meta levanta ErrorWhatsApp")
    except whatsapp.ErrorWhatsApp:
        comprobar(True, "un error de Meta levanta ErrorWhatsApp")
finally:
    whatsapp.requests.get, whatsapp._secreto = reales


print("\n" + "=" * 78 + "\n  2. LA RUTA DE LA PANTALLA\n" + "=" * 78)


class Cursor:
    """Devuelve, en orden, lo que la ruta lee: salientes y entrantes del mes,
    avisos, encuestas y tipos de caso."""

    def __init__(self):
        self.consultas: list = []
        self.respuestas = [
            [{"rol": "assistant", "origen": "ia", "n": 50}, {"rol": "assistant", "origen": "humano", "n": 12},
             {"rol": "assistant", "origen": "sistema", "n": 3}, {"rol": "user", "origen": "cliente", "n": 70}],
            [{"evento": "ticket_creado_cliente", "n": 4}, {"evento": "pago_confirmado", "n": 2}],
            {"n": 1},
            [{"tipo": "soporte_tecnico", "conversaciones": 10, "del_cliente": 47, "de_la_ia": 48,
              "de_personas": 6, "escaladas": 4},
             {"tipo": "facturacion", "conversaciones": 0, "del_cliente": 0, "de_la_ia": 0,
              "de_personas": 0, "escaladas": 0}],
        ]

    def execute(self, sql, params=None):
        self.consultas.append(sql)

    def fetchall(self):
        return self.respuestas.pop(0)

    def fetchone(self):
        return self.respuestas.pop(0)


cursor = Cursor()


@contextlib.contextmanager
def sesion_falsa(tenant):
    yield cursor, "org-1"


CONFIG = SimpleNamespace(identidad=SimpleNamespace(zona_horaria="America/Bogota"),
                         canales=SimpleNamespace(whatsapp=None))
reales = (api._config_de, api.persistencia.sesion, api.whatsapp.uso_del_mes)
llamadas_meta: list = []
api._config_de = lambda t: CONFIG
api.persistencia.sesion = sesion_falsa
api.whatsapp.uso_del_mes = lambda *a, **k: llamadas_meta.append(a) or {"volumen": 1}
api._uso_whatsapp.clear()
try:
    with api.app.test_client() as c:
        r = c.get("/consumo/whatsapp?tenant=prueba")
        d = r.get_json()
    comprobar(r.status_code == 200, "responde 200", str(r.status_code))
    comprobar(d["meta"] == {"disponible": False, "motivo": "canal_apagado"} and not llamadas_meta,
              "con el canal apagado: lo dice, y no se le pregunta a Meta", str(d["meta"]))
    p = d["propios"]
    comprobar((p["respuestas_ia"], p["respuestas_personas"], p["del_sistema"], p["mensajes_del_cliente"])
              == (50, 12, 3, 70), "lo que salio este mes, por quien lo escribio", str(p))
    comprobar(p["avisos_automaticos"] == 6 and p["encuestas"] == 1, "avisos y encuestas del mes", str(p))
    filas = d["por_tipo"]["filas"]
    comprobar(len(filas) == 1 and filas[0]["tipo"] == "soporte_tecnico"
              and filas[0]["respuestas"] == 5.4 and filas[0]["del_cliente"] == 4.7
              and filas[0]["de_personas"] == 0.6 and filas[0]["escaladas"] == 4,
              "por tipo de caso: promedios por conversacion, sin tipos vacios", str(filas))
    comprobar(d["cupo_servicio_gratis"] == whatsapp.CUPO_SERVICIO_GRATIS_MES,
              "viaja el cupo gratis para dibujar el medidor")
    comprobar(d["desde"].endswith("-05:00") and "T00:00:00" in d["desde"],
              "el mes empieza el dia 1 a medianoche EN LA ZONA DE LA EMPRESA", d["desde"])

    #  Con el canal encendido, Meta se consulta una vez y se recuerda.
    CONFIG.canales.whatsapp = SimpleNamespace(activo=True)
    for _ in range(2):
        cursor.__init__()
        with api.app.test_client() as c:
            d = c.get("/consumo/whatsapp?tenant=prueba").get_json()
    comprobar(d["meta"]["disponible"] is True and d["meta"]["volumen"] == 1 and len(llamadas_meta) == 1,
              "con el canal encendido: el dato de Meta, y la segunda visita no vuelve a preguntar",
              f"{d['meta']} {len(llamadas_meta)}")

    api._uso_whatsapp.clear()

    def rompe(*a, **k):
        raise whatsapp.ErrorWhatsApp("x", codigo=100)
    api.whatsapp.uso_del_mes = rompe
    cursor.__init__()
    with api.app.test_client() as c:
        d = c.get("/consumo/whatsapp?tenant=prueba").get_json()
    comprobar(d["meta"] == {"disponible": False, "motivo": "meta_no_contesta"} and "propios" in d,
              "Meta no contesta: lo dice, y lo propio se muestra igual", str(d["meta"]))
finally:
    api._config_de, api.persistencia.sesion, api.whatsapp.uso_del_mes = reales
    api._uso_whatsapp.clear()

print()
if fallos:
    print(f"FALLAN {len(fallos)}:")
    for f in fallos:
        print("  -", f)
    sys.exit(1)
print("TODO OK")
