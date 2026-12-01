# -*- coding: utf-8 -*-
"""
================================================================================
 LOS FESTIVOS DE UN PAIS, CALCULADOS  --  01/12/2026
================================================================================

El recordatorio de pago a suspendidos no puede salir en festivo (en Colombia,
Ley 2300 de 2023). El calendario laboral del CRM tiene festivos, pero son
fechas sueltas que alguien carga a mano: si nadie carga el año que viene, el
1 de enero se cobra. La revision independiente del 01/12/2026 lo marco como
falla ABIERTA. Por eso el motor los calcula, por pais, y el CRM ademas saltea
los que la empresa haya cargado (dias propios, un puente de la empresa).

COLOMBIA (Ley 51 de 1983, "Ley Emiliani"):
  - fijos: 1 ene, 1 may, 20 jul, 7 ago, 8 dic, 25 dic;
  - se corren al lunes siguiente si no caen en lunes: 6 ene, 19 mar, 29 jun,
    15 ago, 12 oct, 1 nov, 11 nov;
  - de la Pascua: jueves y viernes santo (no se corren), y en lunes: Ascension
    (Pascua + 43), Corpus Christi (+ 64) y Sagrado Corazon (+ 71).

Un pais que no esta aca no se adivina: la configuracion lo rechaza.
================================================================================
"""

from __future__ import annotations

from datetime import date, timedelta
from functools import lru_cache


def pascua(anio: int) -> date:
    """Domingo de Pascua (algoritmo anonimo gregoriano)."""
    a, b, c = anio % 19, anio // 100, anio % 100
    d, e = b // 4, b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = c // 4, c % 4
    l = (32 + 2 * e + 2 * i - h - k) % 7                        # noqa: E741
    m = (a + 11 * h + 22 * l) // 451
    mes = (h + l - 7 * m + 114) // 31
    dia = (h + l - 7 * m + 114) % 31 + 1
    return date(anio, mes, dia)


def _al_lunes(d: date) -> date:
    return d + timedelta(days=(7 - d.weekday()) % 7)


@lru_cache(maxsize=64)
def colombia(anio: int) -> frozenset[date]:
    fijos = [date(anio, 1, 1), date(anio, 5, 1), date(anio, 7, 20), date(anio, 8, 7),
             date(anio, 12, 8), date(anio, 12, 25)]
    corridos = [_al_lunes(date(anio, m, d)) for m, d in
                ((1, 6), (3, 19), (6, 29), (8, 15), (10, 12), (11, 1), (11, 11))]
    p = pascua(anio)
    de_pascua = [p - timedelta(days=3), p - timedelta(days=2), p + timedelta(days=43),
                 p + timedelta(days=64), p + timedelta(days=71)]
    return frozenset(fijos + corridos + de_pascua)


#: Pais (ISO 3166-1 alfa-2) -> festivos de un año.
PAISES = {"CO": colombia}


def es_festivo(pais: str, dia: date) -> bool:
    """Si 'dia' es festivo en 'pais'. Sin pais, ningun dia lo es."""
    calcular = PAISES.get(str(pais or "").upper())
    return bool(calcular) and dia in calcular(dia.year)
