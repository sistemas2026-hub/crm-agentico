# -*- coding: utf-8 -*-
"""
================================================================================
 QUIEN PUEDE APROBAR UNA ACCION  --  /acciones/propuestas/<id>/aprobar (17/12/2026)
================================================================================
Aprobar es EJECUTAR una escritura en los sistemas de la empresa. Hasta el
17/12 lo podia hacer cualquier sesion del CRM, bodega incluida: el proxy no
miraba el rol. La regla nueva es la de reiniciar el equipo:

  - un jefe (ADMIN, SUPERVISOR, OPERACIONES) aprueba cualquiera;
  - cualquier otro rol, solo si TOMO la conversacion de la accion;
  - el dueño sale de la base, y la conversacion es la de la ACCION;
  - un pedido sin 'autor_rol' (llamador anterior a la regla) no cambia.

Sin base ni red: la accion, la conversacion y la ejecucion se sustituyen.
    py -3.13 tests/test_aprobar_quien_puede.py
================================================================================
"""
from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

from nucleo.canales import api                              # noqa: E402

fallos: list[str] = []


def comprobar(condicion: bool, que: str, detalle: str = "") -> None:
    print(f"  {'[ok]  ' if condicion else '[FALLA]'} {que}" + (f" ({detalle})" if not condicion else ""))
    if not condicion:
        fallos.append(que)


api._TOKEN_SERVICIO = None
api._config_de = lambda tenant: SimpleNamespace()

ACCIONES = {
    "a-de-ana": {"id": "a-de-ana", "estado": "pendiente", "conversation_id": "conv-ana"},
    "a-libre": {"id": "a-libre", "estado": "pendiente", "conversation_id": "conv-libre"},
    "a-sin-conv": {"id": "a-sin-conv", "estado": "pendiente", "conversation_id": None},
}
DUENOS = {"conv-ana": "u-ana", "conv-libre": None}

api.persistencia.accion_propuesta_de = lambda tenant, id_accion: ACCIONES.get(id_accion)
api.persistencia.es_accion_de_legado = lambda accion: False
api.persistencia.identidad_de_conversacion = (
    lambda tenant, conv: {"id": conv, "asignada_a_usuario_id": DUENOS.get(conv)})

ejecutadas: list[tuple] = []


def falso_ejecutar(config, tenant, id_accion, quien):
    ejecutadas.append((id_accion, quien))
    return api.jsonify({"estado": "aprobada"}), 200


api._aprobar_y_ejecutar = falso_ejecutar

http = api.app.test_client()


def aprobar(accion: str, **extra):
    antes = len(ejecutadas)
    r = http.post(f"/acciones/propuestas/{accion}/aprobar",
                  json={"tenant": "rapilink", "revisado_por": "Alguien", **extra})
    return r, len(ejecutadas) > antes


print("\nun jefe aprueba cualquiera, sin haberla tomado")
for rol in ("ADMIN", "SUPERVISOR", "OPERACIONES", "admin"):
    r, ejecuto = aprobar("a-de-ana", autor_rol=rol, autor_usuario_id="u-jefe")
    comprobar(r.status_code == 200 and ejecuto, f"{rol} aprueba la conversacion de otra persona",
              f"{r.status_code} {r.get_json()}")

print("\nlos demas, solo si la tomaron")
r, ejecuto = aprobar("a-de-ana", autor_rol="USER", autor_usuario_id="u-ana")
comprobar(r.status_code == 200 and ejecuto, "la duena de la conversacion aprueba",
          f"{r.status_code} {r.get_json()}")

r, ejecuto = aprobar("a-de-ana", autor_rol="USER", autor_usuario_id="u-pedro")
comprobar(r.status_code == 403 and not ejecuto, "otra persona no aprueba una conversacion ajena",
          f"{r.status_code} {r.get_json()}")
comprobar("otra persona" in (r.get_json() or {}).get("error", ""),
          "y se le dice por que", str(r.get_json()))

r, ejecuto = aprobar("a-de-ana", autor_rol="BODEGA", autor_usuario_id="u-bodega")
comprobar(r.status_code == 403 and not ejecuto, "bodega no aprueba", f"{r.status_code}")

r, ejecuto = aprobar("a-libre", autor_rol="USER", autor_usuario_id="u-pedro")
comprobar(r.status_code == 403 and not ejecuto,
          "una conversacion sin dueño hay que tomarla antes de aprobar", f"{r.status_code}")
comprobar("Toma la conversación" in (r.get_json() or {}).get("error", ""),
          "y el aviso dice que hacer", str(r.get_json()))

r, ejecuto = aprobar("a-sin-conv", autor_rol="USER", autor_usuario_id="u-ana")
comprobar(r.status_code == 403 and not ejecuto,
          "una accion sin conversacion solo la aprueba un jefe", f"{r.status_code}")

r, ejecuto = aprobar("a-de-ana", autor_rol="USER")
comprobar(r.status_code == 403 and not ejecuto,
          "sin usuario de la sesion no se aprueba", f"{r.status_code}")

r, ejecuto = aprobar("a-de-ana", autor_rol="", autor_usuario_id="u-pedro")
comprobar(r.status_code == 403 and not ejecuto,
          "un rol vacio no cuenta como jefe", f"{r.status_code}")

print("\nla conversacion es la de la accion, no la que diga el pedido")
r, ejecuto = aprobar("a-de-ana", autor_rol="USER", autor_usuario_id="u-pedro",
                     conversation_id="conv-de-pedro")
comprobar(r.status_code == 403 and not ejecuto,
          "pasar otra conversacion en el cuerpo no cambia el dueño", f"{r.status_code}")

print("\nsi no se puede leer la conversacion, no se ejecuta")
original = api.persistencia.identidad_de_conversacion


def rota(tenant, conv):
    raise RuntimeError("base caida")


api.persistencia.identidad_de_conversacion = rota
r, ejecuto = aprobar("a-de-ana", autor_rol="USER", autor_usuario_id="u-ana")
comprobar(r.status_code == 500 and not ejecuto, "base caida: 500 y nada ejecutado", f"{r.status_code}")
api.persistencia.identidad_de_conversacion = original

print("\nun llamador sin 'autor_rol' sigue como antes")
r, ejecuto = aprobar("a-de-ana")
comprobar(r.status_code == 200 and ejecuto, "sin autor_rol no se decide aca", f"{r.status_code}")

print()
if fallos:
    print(f"FALLARON {len(fallos)}:")
    for f in fallos:
        print(f"  - {f}")
    sys.exit(1)
print("todo en verde")
