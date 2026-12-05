# -*- coding: utf-8 -*-
"""
Las direcciones de los clientes de una caja, comparadas con codigo (03/12/2026).

    py -3.13 tests/test_direcciones.py

El usuario pidio «que la IA compare si las direcciones tienen alguna
similitud»: lo hace el CODIGO (CLAUDE.md §4), y esto afirma sobre lo que
devuelve. Ver nucleo/seguimiento/direcciones.py.
"""
from __future__ import annotations

import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))
if sys.stdout.encoding != "utf-8":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from nucleo.seguimiento import direcciones as D                # noqa: E402

fallos: list[str] = []


def afirmar(cond: bool, que: str, detalle: str = "") -> None:
    print(f"  {'ok   ' if cond else 'FALLA'}  {que}" + ("" if cond else f"\n         {detalle}"))
    if not cond:
        fallos.append(que)


print("1. normalizar")
afirmar(D.normalizar("Cra 10 # 20-30 Barrio Centro") == D.normalizar("carrera 10 no 20 30 br centro"),
        "«Cra 10 # 20-30 Barrio Centro» es «carrera 10 no 20 30 br centro»",
        f"{D.normalizar('Cra 10 # 20-30 Barrio Centro')} / {D.normalizar('carrera 10 no 20 30 br centro')}")
afirmar(D.normalizar("CALLE 5") == D.normalizar("cl 5"), "«CALLE 5» es «cl 5»")
afirmar(D.normalizar("Transversal 3 Mz 4 Casa 2") == D.normalizar("tv 3 manzana 4 cs 2"),
        "transversal, manzana y casa se unifican")
afirmar(D.normalizar("Diagonal 8 Avenida") == D.normalizar("dg 8 av"), "diagonal y avenida se unifican")
afirmar(D.normalizar("Calle Ñandú Peñón") == D.normalizar("calle nandu penon"), "sin tildes ni eñes")
for vacia in ("", None, "# - .", "  ", "N° No #"):
    afirmar(D.normalizar(vacia) == frozenset(), f"{vacia!r} es una dirección vacía")

print("\n2. similitud")
a = D.normalizar("calle 5 # 10-20 la candelaria")
afirmar(D.similitud(a, a) == 1.0, "una dirección contra sí misma: 1")
afirmar(D.similitud(frozenset(), frozenset()) == 0.0, "dos vacías: 0, no 1")
afirmar(D.similitud(a, frozenset()) == 0.0, "contra una vacía: 0")
afirmar(0 < D.similitud(a, D.normalizar("calle 5 # 10-34 la candelaria")) < 1,
        "misma cuadra, otra casa: parecidas pero no iguales")

print("\n3. parecidos: la mayor similitud de cada una contra las demás")
afirmar(D.parecidos(["calle 5 # 10-20", "calle 5 # 10-30"]) == [None, None],
        "con menos de 3 direcciones no se decide")
afirmar(D.parecidos(["calle 5 # 10-20", "", None, "calle 5 # 10-30"]) == [None, None, None, None],
        "las vacías no cuentan para el mínimo de 3")
zona = ["Calle 5 # 10-20 La Candelaria", "cl 5 no 10 34 la candelaria",
        "Calle 5 # 10-50 Barrio La Candelaria", "Carrera 11 # 5-12 La Candelaria",
        "Carrera 80 # 120-15 Villa del Rey"]
p = D.parecidos(zona)
afirmar(len(p) == 5 and all(isinstance(x, float) for x in p), "un número por dirección", str(p))
afirmar(p[4] == min(p) and p[4] < 0.25, "la de OTRA zona es la que menos se parece, y menos de 0,25",
        str(p))
afirmar(all(x >= 0.25 for x in p[:4]), "las de la misma zona se parecen (0,25 o más)", str(p))
p = D.parecidos(["calle 5 # 10-20", "", "calle 5 # 10-30", "calle 5 # 10-40"])
afirmar(p[1] is None and all(isinstance(x, float) for x in (p[0], p[2], p[3])),
        "una vacía entre otras: ella None, las demás con número", str(p))

print("\n4. con grupos: las del mismo grupo (el mismo precinto) no se comparan entre sí")
dirs = ["calle 5 # 10-20 la candelaria", "calle 5 # 10-30 la candelaria",
        "cr 80 # 120-15 villa del rey", "cr 80 # 120-15 villa del rey"]
p = D.parecidos(dirs, grupos=["1", "2", "MAL", "MAL"])
afirmar(p[2] < 0.25 and p[3] < 0.25, "dos filas iguales del mismo precinto no se parecen a sí mismas",
        str(p))
afirmar(D.parecidos(dirs[:3] + [dirs[1]], grupos=["1", "2", "2", "2"]) == [None] * 4,
        "dos grupos no alcanzan, aunque sean cuatro filas")

print()
if fallos:
    print(f"[FALLA] {len(fallos)} comprobacion(es) no pasaron.")
    raise SystemExit(1)
print("[OK] Las direcciones se comparan con código, y lo vacío no cuenta.")
