# -*- coding: utf-8 -*-
"""
================================================================================
 LA COLA LLEVA SU MARCA, Y SE PUEDE PEDIR SOLO LA MARCA
================================================================================
    py -3.13 tests/test_cola_marca.py

Corre sin base y sin red. 01/12/2026: la Bandeja volvia a pedir la cola
ENTERA (450 KB) cada 8 s por pestaña aunque nada hubiera cambiado. Ahora
GET /conversaciones devuelve ademas `marca` --la huella de todo lo que
viaja-- y con `solo_marca=1` devuelve solo eso. La pantalla compara y
recarga unicamente si la marca cambio.

Lo que no puede pasar, y por eso se prueba:
  * que dos respuestas iguales tengan marcas distintas (recargaria siempre);
  * que una fila cambiada deje la misma marca (no recargaria nunca);
  * que `solo_marca` calcule una marca distinta de la de la respuesta entera.
================================================================================
"""
from __future__ import annotations

import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))

from nucleo.canales import api                                      # noqa: E402
from nucleo.config import cargar_config                             # noqa: E402

fallos: list[str] = []


def comprobar(condicion: bool, que: str) -> None:
    print(f"  {'[ok]  ' if condicion else '[FALLA]'} {que}")
    if not condicion:
        fallos.append(que)


yamls = [p for p in sorted((RAIZ / "tenants").glob("*.config.yaml"))
         if not p.name.startswith("tenant.config.example")]
CFG = cargar_config(yamls[0])

import datetime as dt                                               # noqa: E402

FILAS: list[dict] = []


def fila(numero: str, ultimo: str, cuando: dt.datetime) -> dict:
    return {"id": f"id-{numero}", "usuario_externo": numero, "canal": "whatsapp",
            "estado": "abierta", "ultimo_mensaje": ultimo, "ultimo_mensaje_en": cuando,
            "actualizado_en": cuando, "creado_en": cuando, "ultimo_rol": "user"}


def falsa(tenant, canal=None, cerradas_dias=None):
    return [dict(f) for f in FILAS]


reales = (api._config_de, api.persistencia.ultima_actividad,
          api.persistencia.salud_canal_whatsapp)
api._config_de = lambda tenant: CFG
api.persistencia.ultima_actividad = falsa
api.persistencia.salud_canal_whatsapp = lambda tenant: None

try:
    print("\n" + "=" * 78 + "\n  LA COLA LLEVA SU MARCA\n" + "=" * 78)
    hora = dt.datetime(2026, 12, 1, 15, 0, tzinfo=dt.timezone.utc)
    FILAS[:] = [fila("573000000001", "hola", hora), fila("573000000002", "buenas", hora)]
    with api.app.test_client() as c:
        U = "/conversaciones?tenant=prueba&por_numero=1&cerradas_dias=30"
        r1 = c.get(U).get_json()
        r2 = c.get(U).get_json()
        comprobar(isinstance(r1.get("marca"), str) and len(r1["marca"]) == 40,
                  "la respuesta entera trae `marca` (40 hex)")
        comprobar(r1["marca"] == r2["marca"] and r1["conversaciones"] == r2["conversaciones"],
                  "dos respuestas iguales, la misma marca")

        s = c.get(U + "&solo_marca=1").get_json()
        comprobar(set(s.keys()) == {"tenant", "marca"},
                  f"con solo_marca=1 viaja solo la marca: {sorted(s.keys())}")
        comprobar(s["marca"] == r1["marca"], "y es LA MISMA marca que la de la respuesta entera")

        FILAS[1]["ultimo_mensaje"] = "buenas, tengo un problema"
        s2 = c.get(U + "&solo_marca=1").get_json()
        comprobar(s2["marca"] != r1["marca"], "un mensaje nuevo en una fila cambia la marca")

        FILAS[:] = FILAS[:1]
        s3 = c.get(U + "&solo_marca=1").get_json()
        comprobar(s3["marca"] not in (r1["marca"], s2["marca"]), "una fila menos cambia la marca")

        r4 = c.get("/conversaciones?tenant=prueba&cerradas_dias=30").get_json()
        comprobar(r4["marca"] != s3["marca"],
                  "sin `por_numero` es otra respuesta y otra marca (la pantalla pide siempre igual)")
finally:
    api._config_de, api.persistencia.ultima_actividad, api.persistencia.salud_canal_whatsapp = reales

print()
if fallos:
    print(f"FALLAN {len(fallos)}:")
    for f in fallos:
        print("  -", f)
    sys.exit(1)
print("TODO OK")
