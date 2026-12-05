"""
Recorta Material Symbols Outlined a los iconos que usa la aplicacion (02/12/2026).

POR QUE: la fuente entera pesa 4 MB (4.319 iconos); en produccion tardaba 13,6 s
en bajar y mientras tanto cada icono se veia como su nombre en texto. La app usa
unos 140. Ver el comentario de la @font-face en static/fuentes/fuentes.css.

CUANDO CORRERLO: al usar un icono nuevo con la clase 'material-symbols-outlined'
(src/lib/iconos-de-la-fuente.test.js lo avisa si es un nombre escrito en el
marcado; los elegidos por codigo los encuentra este script).

COMO (sin instalar nada en la maquina, desde django-crm/frontend):

    # la fuente COMPLETA sale del historial: era el archivo anterior a este recorte
    git show 8a9fc0bc:django-crm/frontend/static/fuentes/material-symbols-outlined-18.woff2 > /tmp/completa.woff2
    docker run --rm -v "$PWD:/fe" -v /tmp:/tmp -w /fe python:3.12-slim sh -c \
      "pip install -q fonttools brotli && python scripts/recortar-iconos.py /tmp/completa.woff2"

Deja static/fuentes/material-symbols-outlined-iconos.woff2 y scripts/iconos-material.txt,
y comprueba que cada nombre usado siga resolviendo a su icono.

LOS NOMBRES se buscan en TODO archivo que use la clase, como texto o dentro de
strings (ICONO = { bodega: 'home_work' }), cruzados con las ligaduras de la
fuente: sobran algunos (palabras que tambien son iconos), no falta ninguno.
"""
import pathlib
import re
import sys

from fontTools.subset import Options, Subsetter
from fontTools.ttLib import TTFont

RAIZ = pathlib.Path(__file__).resolve().parents[1]
SALIDA = RAIZ / "static" / "fuentes" / "material-symbols-outlined-iconos.woff2"
LISTA = RAIZ / "scripts" / "iconos-material.txt"


def ligaduras(f) -> dict:
    """nombre del icono -> glifo, desde las ligaduras de GSUB."""
    cm = {g: chr(c) for c, g in f.getBestCmap().items()}
    salida = {}
    for lookup in f["GSUB"].table.LookupList.Lookup:
        for st in lookup.SubTable:
            sub = st.ExtSubTable if lookup.LookupType == 7 else st
            if not hasattr(sub, "ligatures"):
                continue
            for primero, ligs in sub.ligatures.items():
                for lig in ligs:
                    partes = [primero, *lig.Component]
                    if all(p in cm for p in partes):
                        salida["".join(cm[p] for p in partes)] = lig.LigGlyph
    return salida


def usados(todas: dict) -> set:
    nombres = set()
    for p in (RAIZ / "src").rglob("*"):
        if p.suffix not in (".svelte", ".js", ".ts", ".css", ".html") or not p.is_file():
            continue
        texto = p.read_text(encoding="utf-8", errors="ignore")
        if "material-symbols" in texto:
            nombres |= {t for t in re.findall(r"[a-z][a-z0-9_]{1,40}", texto) if t in todas}
    return nombres


def main(completa: str) -> int:
    f = TTFont(completa)
    todas = ligaduras(f)
    nombres = usados(todas)
    letras = {g for c, g in f.getBestCmap().items() if re.fullmatch(r"[a-z0-9_]", chr(c))}
    glifos = (letras | {todas[n] for n in nombres} | {".notdef", "space"}) & set(f.getGlyphOrder())

    op = Options()
    op.flavor = "woff2"
    op.layout_features = ["liga", "rlig", "calt", "ccmp", "locl"]
    op.layout_closure = False   # sin esto, las letras arrastran las 4.000+ ligaduras
    op.notdef_outline = True
    op.name_IDs = ["*"]
    s = Subsetter(options=op)
    s.populate(glyphs=sorted(glifos), unicodes=[ord(" ")])
    s.subset(f)
    f.flavor = "woff2"
    f.save(str(SALIDA))

    faltan = sorted(nombres - set(ligaduras(TTFont(str(SALIDA)))))
    LISTA.write_text("\n".join(sorted(nombres)) + "\n", encoding="utf-8")
    print(f"{len(nombres)} iconos · {SALIDA.stat().st_size} bytes · faltan: {faltan or 'ninguno'}")
    return 1 if faltan else 0


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("uso: python scripts/recortar-iconos.py <fuente completa .woff2>")
    sys.exit(main(sys.argv[1]))
