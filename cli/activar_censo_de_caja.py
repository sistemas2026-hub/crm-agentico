# -*- coding: utf-8 -*-
"""
Carga en la BASE lo que el censo de una caja llena necesita (02/12/2026).

    py -3.13 cli/activar_censo_de_caja.py rapilink            simulacro: dice que haria
    py -3.13 cli/activar_censo_de_caja.py rapilink --aplicar  lo escribe

POR QUE UN SCRIPT Y NO `cargar_config.py`. El editor de la interfaz no sabe
crear una herramienta nueva, y `cargar_config.py` sube el YAML entero: se
llevaria lo que solo vive en la base (`importacion_tickets`, por ejemplo; ver
la memoria del proyecto). Esto es quirurgico: por `editor._editar` --la fila
bloqueada, todo validado contra el esquema, la version sube una vez-- agrega
SOLO dos cosas, copiadas de la semilla del repo:

  - la herramienta `buscar_cliente_por_precinto`, si no esta;
  - la seccion `censo_de_caja`, si no esta (si ya esta, NO la pisa: la pudo
    haber cambiado la oficina desde la pantalla).

El CODIGO va antes que esto: el esquema rechaza los campos que el motor
desplegado no conoce. Correrlo despues de que el deploy salio.
Necesita RAMA_DESPLIEGUE=fix/integracion-wisphub (ver editor._editar).
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))
if sys.stdout.encoding != "utf-8":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

import yaml                                                    # noqa: E402

from nucleo.config import editor                               # noqa: E402

HERRAMIENTA = "buscar_cliente_por_precinto"


class _Simulacro(Exception):
    """Corta la transaccion sin escribir: el simulacro ya valido y conto."""


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[1])
    p.add_argument("tenant")
    p.add_argument("--aplicar", action="store_true", help="escribe en la base")
    a = p.parse_args()

    semilla = yaml.safe_load((RAIZ / "tenants" / f"{a.tenant}.config.yaml").read_text(encoding="utf-8"))
    herr = next((h for h in semilla.get("herramientas") or [] if h.get("nombre") == HERRAMIENTA), None)
    censo = semilla.get("censo_de_caja")
    if herr is None or not censo:
        print(f"La semilla de '{a.tenant}' no trae '{HERRAMIENTA}' o 'censo_de_caja'. Nada que cargar.")
        return 1

    cambios: list[str] = []

    def mutar(doc: dict) -> None:
        hs = doc.setdefault("herramientas", [])
        if any(h.get("nombre") == HERRAMIENTA for h in hs):
            cambios.append(f"herramienta '{HERRAMIENTA}': ya estaba, no se toca")
        else:
            hs.append(herr)
            cambios.append(f"herramienta '{HERRAMIENTA}': SE AGREGA")
        if doc.get("censo_de_caja"):
            cambios.append(f"censo_de_caja: ya estaba ({doc['censo_de_caja']}), no se pisa")
        else:
            doc["censo_de_caja"] = censo
            cambios.append(f"censo_de_caja: SE AGREGA {censo}")
        if not a.aplicar:
            editor._validar(a.tenant, doc)         # que el resultado pase el esquema
            raise _Simulacro()

    try:
        editor._editar(a.tenant, mutar)
    except _Simulacro:
        print("SIMULACRO (no se escribio nada). La config resultante pasa el esquema.")
        print("\n".join(f"  - {c}" for c in cambios))
        print("\nPara escribirlo: agregar --aplicar")
        return 0
    except editor.ErrorEdicion as e:
        print(f"No se pudo: {e}")
        return 1
    print("APLICADO.")
    print("\n".join(f"  - {c}" for c in cambios))
    print("\nAhora: py -3.13 cli/diferencias_config.py " + a.tenant)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
