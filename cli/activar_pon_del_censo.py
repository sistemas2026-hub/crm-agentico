# -*- coding: utf-8 -*-
"""
Carga en la BASE lo que el censo necesita para leer el PON y la dirección (03/12/2026).

    python cli/activar_pon_del_censo.py rapilink            simulacro: dice que haria
    python cli/activar_pon_del_censo.py rapilink --aplicar  lo escribe

El hermano de `activar_censo_de_caja.py`, por lo mismo: el editor de la
interfaz no sabe crear una herramienta, y `cargar_config.py` sube el YAML
entero y se llevaria lo que solo vive en la base. Esto, por `editor._editar`
(fila bloqueada, validado contra el esquema, la version sube una vez), agrega
SOLO lo que falta, copiado de la semilla del repo:

  - la herramienta `leer_pon_de_onu`, si no esta;
  - `campo_sn_onu`, `campo_direccion` y `campo_nombre` en la busqueda por
    precinto, si no estan;
  - `estados_con_onu` en `censo_de_caja`, si no esta. Si ya esta NO se pisa: la
    pudo cambiar la oficina desde la pantalla. El umbral de direccion no se
    toca: sale apagado y se elige midiendo (medir_direcciones_del_censo).

El CODIGO va antes que esto: correrlo despues de que el deploy salio.
Necesita RAMA_DESPLIEGUE=fix/integracion-wisphub (ver editor._editar).
"""
from __future__ import annotations

import argparse
import copy
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))
if sys.stdout.encoding != "utf-8":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

HERRAMIENTA = "leer_pon_de_onu"
#: `campo_nombre` llego despues (03/12/2026, la columna del cliente en la
#: pantalla de censos): correrlo otra vez sobre la v388 agrega solo ese.
CAMPOS_DE_LA_FILA = ("campo_sn_onu", "campo_direccion", "campo_nombre")


class _Simulacro(Exception):
    """Corta la transaccion sin escribir: el simulacro ya valido y conto."""


def mutar(doc: dict, semilla: dict) -> list[str]:
    """Agrega a `doc` lo que falta, copiado de `semilla`. Devuelve que hizo.
    Pura: no toca la base (se prueba en tests/test_censo_de_caja.py §13)."""
    cambios: list[str] = []
    herramientas = doc.setdefault("herramientas", [])
    nueva = next((h for h in semilla.get("herramientas") or [] if h.get("nombre") == HERRAMIENTA),
                 None)
    if any(h.get("nombre") == HERRAMIENTA for h in herramientas):
        cambios.append(f"herramienta '{HERRAMIENTA}': ya estaba, no se toca")
    elif nueva is None:
        cambios.append(f"herramienta '{HERRAMIENTA}': la semilla no la trae")
    else:
        herramientas.append(copy.deepcopy(nueva))
        cambios.append(f"herramienta '{HERRAMIENTA}': SE AGREGA")

    de_semilla = next((h.get("parametros_de_busqueda_por_precinto") or {}
                       for h in semilla.get("herramientas") or []
                       if h.get("busca_cliente_por_precinto")), {})
    for h in herramientas:
        pb = h.get("parametros_de_busqueda_por_precinto")
        if not h.get("busca_cliente_por_precinto") or not isinstance(pb, dict):
            continue
        for campo in CAMPOS_DE_LA_FILA:
            if pb.get(campo):
                cambios.append(f"{h.get('nombre')}.{campo}: ya estaba ({pb[campo]}), no se pisa")
            elif de_semilla.get(campo):
                pb[campo] = de_semilla[campo]
                cambios.append(f"{h.get('nombre')}.{campo}: SE AGREGA {de_semilla[campo]}")

    censo = doc.setdefault("censo_de_caja", {})
    estados = (semilla.get("censo_de_caja") or {}).get("estados_con_onu")
    if censo.get("estados_con_onu"):
        cambios.append(f"censo_de_caja.estados_con_onu: ya estaba ({censo['estados_con_onu']}), "
                       "no se pisa")
    elif estados:
        censo["estados_con_onu"] = list(estados)
        cambios.append(f"censo_de_caja.estados_con_onu: SE AGREGA {estados}")
    return cambios


def main() -> int:
    import yaml

    from nucleo.config import editor

    p = argparse.ArgumentParser(description=__doc__.split("\n")[1])
    p.add_argument("tenant")
    p.add_argument("--aplicar", action="store_true", help="escribe en la base")
    a = p.parse_args()

    semilla = yaml.safe_load((RAIZ / "tenants" / f"{a.tenant}.config.yaml").read_text(encoding="utf-8"))
    cambios: list[str] = []

    def aplicar(doc: dict) -> None:
        cambios.extend(mutar(doc, semilla))
        if not a.aplicar:
            editor._validar(a.tenant, doc)         # que el resultado pase el esquema
            raise _Simulacro()

    try:
        editor._editar(a.tenant, aplicar)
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
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
