# -*- coding: utf-8 -*-
"""
================================================================================
 LAS DIRECCIONES DE UNA MISMA CAJA, COMPARADAS CON CODIGO  --  03/12/2026
================================================================================
El usuario, sobre el censo de una caja llena: «que la IA compare si las
direcciones tienen alguna similitud». Lo hace el CODIGO, no el modelo
(CLAUDE.md §4: el modelo compone, el codigo calcula): es comparar texto, y
tiene que dar lo mismo cada vez y poder medirse.

Los clientes de una caja viven en la misma cuadra o en las de al lado. Una
direccion que no se parece a NINGUNA de las demas es una señal de que ese
precinto esta mal leido o es de otra caja. Es una señal: no decide nada
(ver censo_de_caja.py).

NO SALE NADA DE ACA. Se reciben direcciones y se devuelven numeros. Ninguna
direccion se registra en el log ni se guarda (CLAUDE.md §5).

COMO SE COMPARA. Las palabras de cada direccion, normalizadas (sin tildes ni
signos, con las abreviaturas de siempre unificadas: «Cra» y «carrera» son la
misma), y la similitud de Jaccard entre los dos conjuntos. Es simple a
proposito: el umbral que decide «no se parece» se elige midiendo censos
reales, no adivinando (`medir_direcciones_del_censo`).
================================================================================
"""
from __future__ import annotations

import re
import unicodedata

#: Las abreviaturas que se escriben de varias formas, a una sola.
ABREVIATURAS = {
    **dict.fromkeys(("cra", "kra", "carrera", "kr", "cr"), "cr"),
    **dict.fromkeys(("calle", "cll", "cl"), "cl"),
    **dict.fromkeys(("diagonal", "dg"), "dg"),
    **dict.fromkeys(("transversal", "tv", "tr"), "tv"),
    **dict.fromkeys(("avenida", "av"), "av"),
    **dict.fromkeys(("manzana", "mz"), "mz"),
    **dict.fromkeys(("casa", "cs"), "cs"),
    **dict.fromkeys(("barrio", "br"), "br"),
}
#: Lo que no dice nada de DONDE: «No», «#», «N°».
RELLENO = frozenset({"no", "numero", "n"})
#: Con menos direcciones que esto en la caja no hay con que comparar.
MINIMO_DE_DIRECCIONES = 3


def normalizar(direccion: str | None) -> frozenset[str]:
    """Las palabras de una direccion, listas para comparar. Vacia si no dice
    nada (None, «», o solo signos)."""
    t = unicodedata.normalize("NFKD", str(direccion or ""))
    t = "".join(ch for ch in t if not unicodedata.combining(ch)).lower()
    palabras = re.sub(r"[^a-z0-9]+", " ", t).split()
    return frozenset(ABREVIATURAS.get(p, p) for p in palabras if p not in RELLENO)


def similitud(a: frozenset[str], b: frozenset[str]) -> float:
    """Jaccard: lo que comparten sobre lo que tienen entre las dos. Dos vacias
    dan 0, no 1: no saber no es parecerse."""
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def parecidos(direcciones: list[str | None],
              grupos: list | None = None) -> list[float | None]:
    """Por cada direccion, cuanto se parece a la MAS parecida de las demas.

    Con `grupos` (uno por direccion), solo se compara contra las de OTRO
    grupo, y el minimo se cuenta en grupos: en el censo, un grupo es un
    precinto, y sus filas son el mismo puerto (auditoria independiente,
    03/12/2026: un cliente recontratado en la misma casa se parecia a si
    mismo, 1,0, y ensuciaba la medicion del umbral).

    None para una direccion vacia, y para todas si hay menos de
    `MINIMO_DE_DIRECCIONES` (o grupos) que digan algo.
    """
    grupos = list(range(len(direcciones))) if grupos is None else list(grupos)
    normales = [normalizar(d) for d in direcciones]
    utiles = [i for i, n in enumerate(normales) if n]
    if len({grupos[i] for i in utiles}) < MINIMO_DE_DIRECCIONES:
        return [None] * len(direcciones)
    salida: list[float | None] = [None] * len(direcciones)
    for i in utiles:
        salida[i] = max(similitud(normales[i], normales[j])
                        for j in utiles if grupos[j] != grupos[i])
    return salida
