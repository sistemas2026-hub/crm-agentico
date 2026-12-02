# -*- coding: utf-8 -*-
"""
================================================================================
 LA PESTANA EQUIPO BUSCA EL SERIAL COMO LA FICHA DEL CLIENTE
================================================================================
    py -3.13 tests/test_optica_busca_como_la_ficha.py

Corre sin base y sin red. 01/12/2026, visto en produccion con el servicio
1283: la conversacion era del 13/08 --antes de que el serial se guardara al
verificar-- y la pestana Equipo decia «no se identifico el equipo», mientras
la ficha completa del mismo cliente lo leia de WispHub y mostraba la senal
fuera de rango que explicaba el reclamo.

Lo que se afirma es el EFECTO sobre GET /conversaciones/<id>/optica:
  * con serial guardado, se usa ese y no se le pregunta al ISP;
  * sin serial guardado, el de la ficha del ISP AHORA;
  * sin serial en el ISP, el de la ONU detras de la MAC del router;
  * con la busqueda por MAC recien pedida, lo dice ('buscando_por_mac');
  * SIN CLIENTE IDENTIFICADO no se le pregunta nada a nadie;
  * la lectura sale con el serial encontrado y dice de donde salio.
================================================================================
"""
from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))

from nucleo.canales import api                                      # noqa: E402
from nucleo.herramientas import onu_por_mac                         # noqa: E402

fallos: list[str] = []


def comprobar(condicion: bool, que: str) -> None:
    print(f"  {'[ok]  ' if condicion else '[FALLA]'} {que}")
    if not condicion:
        fallos.append(que)


CONFIG = SimpleNamespace(
    herramientas=[SimpleNamespace(nombre="consultar_estado_ont"),
                  SimpleNamespace(nombre="consultar_senal_ont")],
    variables_tenant={"SMARTOLT_SUBDOMINIO": "https://olt.example"},
    umbral_rx_dbm=-27.0,
)

IDENTIDAD: dict = {}
FICHA: dict = {}
POR_MAC: dict = {}
pedidos = {"ficha": [], "mac": [], "olt": []}


def ficha_falsa(config, id_cliente, tenant):
    pedidos["ficha"].append(id_cliente)
    return dict(FICHA)


def por_mac_falso(config, tenant, ficha):
    pedidos["mac"].append(ficha.get("mac_cpe"))
    return dict(POR_MAC)


def ejecutar_falso(herramienta, argumentos, tenant=None, variables_tenant=None):
    pedidos["olt"].append((herramienta.nombre, argumentos.get("sn_onu")))
    if herramienta.nombre == "consultar_estado_ont":
        return {"onu_status": "Online"}
    return {"onu_signal_1490": "-28.86"}


reales = (api.persistencia.identidad_de_conversacion, api._config_de, api._ficha_cliente,
          api._serial_por_mac, api.ejecutor_http.ejecutar)
api.persistencia.identidad_de_conversacion = lambda tenant, cid: dict(IDENTIDAD)
api._config_de = lambda tenant: CONFIG
api._ficha_cliente = ficha_falsa
api._serial_por_mac = por_mac_falso
api.ejecutor_http.ejecutar = ejecutar_falso


def pedir(forzar=True):
    for k in pedidos:
        pedidos[k].clear()
    api._optica.clear()
    with api.app.test_client() as c:
        return c.get(f"/conversaciones/c1/optica?tenant=prueba{'&forzar=1' if forzar else ''}").get_json()


try:
    print("\n" + "=" * 78 + "\n  LA PESTANA EQUIPO BUSCA EL SERIAL COMO LA FICHA\n" + "=" * 78)

    IDENTIDAD.update(id_cliente="1283", datos_sesion={"sn_onu": "GUARDADO01"})
    FICHA.update(sn_onu="DELISP0001", mac_cpe="AA:BB:CC:DD:EE:FF")
    r = pedir()
    comprobar(r["disponible"] and r["optica"]["serial"] == "GUARDADO01"
              and r["serial_origen"] == "conversacion",
              "con serial guardado, se usa ese")
    comprobar(pedidos["ficha"] == [], "y no se le pregunta al ISP")

    IDENTIDAD.update(datos_sesion={})
    r = pedir()
    comprobar(r["disponible"] and r["optica"]["serial"] == "DELISP0001"
              and r["serial_origen"] == "isp",
              "EL CASO DEL 1283: sin serial guardado, el de la ficha del ISP ahora")
    comprobar(("consultar_senal_ont", "DELISP0001") in pedidos["olt"],
              "y la OLT se consulta con ESE serial")
    comprobar(pedidos["mac"] == [], "sin llegar a buscar por MAC")

    IDENTIDAD.update(datos_sesion='{"sn_onu": null}')
    r = pedir()
    comprobar(r["disponible"] and r["serial_origen"] == "isp",
              "datos_sesion como texto con el serial en null: tambien va al ISP")

    FICHA.update(sn_onu="")
    POR_MAC.update(sn="PORMAC0001", como=onu_por_mac.UNA)
    r = pedir()
    comprobar(r["disponible"] and r["optica"]["serial"] == "PORMAC0001"
              and r["serial_origen"] == "mac",
              "sin serial en el ISP, el de la ONU detras de la MAC del router")

    POR_MAC.clear()
    POR_MAC.update(sn="", como=onu_por_mac.PENDIENTE)
    r = pedir()
    comprobar(not r["disponible"] and r["motivo"] == "buscando_por_mac",
              "con la busqueda por MAC recien pedida, lo dice")
    comprobar(pedidos["olt"] == [], "y no consulta la OLT sin serial")

    POR_MAC.update(sn="", como=onu_por_mac.NINGUNA)
    r = pedir()
    comprobar(not r["disponible"] and r["motivo"] == "sin_equipo",
              "si la OLT no ve esa MAC, 'sin_equipo' como antes")

    IDENTIDAD.clear()
    IDENTIDAD.update(id_cliente=None, datos_sesion={})
    r = pedir()
    comprobar(not r["disponible"] and r["motivo"] == "sin_equipo",
              "SIN CLIENTE IDENTIFICADO: sin_equipo")
    comprobar(pedidos["ficha"] == [] and pedidos["mac"] == [] and pedidos["olt"] == [],
              "y no se le pregunta nada a nadie")

    IDENTIDAD.update(id_cliente="1283", datos_sesion={})
    FICHA.clear()
    r = pedir()
    comprobar(not r["disponible"] and r["motivo"] == "sin_equipo" and pedidos["mac"] == [],
              "si la ficha del ISP no se pudo leer, no se busca por MAC (no se sabe si hay)")
finally:
    (api.persistencia.identidad_de_conversacion, api._config_de, api._ficha_cliente,
     api._serial_por_mac, api.ejecutor_http.ejecutar) = reales

print()
if fallos:
    print(f"FALLAN {len(fallos)}:")
    for f in fallos:
        print("  -", f)
    sys.exit(1)
print("TODO OK")
