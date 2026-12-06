# -*- coding: utf-8 -*-
"""
================================================================================
 EL MODO ENTRENAMIENTO DE LAS FOTOS  --  05/12/2026
================================================================================

El usuario, practicando con el evaluador de fotos en su Dexter local: «como
hago en modo entrenamiento para que sepa que una foto esta bien». Hasta hoy no
habia como: el evaluador decia «pide una mirada» y nadie podia contestarle.

TRES COSAS, Y NINGUNA ES NUEVA DEL TODO
---------------------------------------
1. **La correccion es una FILA NUEVA** en `AnalisisDeEvidencia`, con
   `origen = persona` -- el lugar que esa tabla dejo reservado desde el
   31/10/2026 («sin el par (lo que dijo la IA, lo que dijo la persona) no hay
   con que medir si acierta»). Nunca se toca la fila del evaluador.

   Y como es la ULTIMA con texto, es la que vale (`la_que_vale`): una foto
   que una persona marco «Esta bien» deja de pedir una mirada en la revision,
   y una marcada «Esta mal» la pide. Lo dejo escrito asi la revision del
   cierre desde el 31/10: «una correccion de una persona es una fila nueva y
   posterior, y es la que vale».

2. **Cuanto acierta, por foto de la plantilla** (`como_va`): de las fotos que
   una persona corrigio, en cuantas el evaluador ya habia dicho lo mismo.
   Una falsa alarma (dudo de una buena) y una que se le paso (no dudo de una
   mala) se cuentan aparte: se arreglan distinto.

3. **Ensenarle** NO pasa por aca: la razon que escribe la persona se suma a
   las instrucciones de esa foto con «Probar con esta foto» y «Guardar en la
   plantilla» (`probar_instruccion_de_foto.py`), que es el camino que ya
   existe y que aprueba una persona. Una correccion no cambia ninguna
   instruccion sola.

LO QUE ESTO NO ES
-----------------
No es un dataset para entrenar un modelo (ver el encabezado de
`analisis_de_evidencia.py`): es el registro operativo de quien miro la foto y
que dijo, igual que el del evaluador.
================================================================================
"""
from __future__ import annotations

import re

from rest_framework.response import Response
from rest_framework.views import APIView

from campo.permissions import IsCampoAuthenticated

BIEN = "bien"
MAL = "mal"
VEREDICTOS = (BIEN, MAL)

#: Tope de la razon: una frase, no un informe.
MAX_RAZON = 300
#: Cuantas correcciones (las mas recientes) entran en «cuanto acierta».
MAX_HISTORIA = 300

#: Como empieza el texto de una correccion. La razon va despues.
PREFIJO = {BIEN: "Corrección de una persona: la foto está bien.",
           MAL: "Corrección de una persona: la foto está mal."}

#: Las marcas que el codigo lee del texto del evaluador. Si una persona las
#: escribiera en su razon, `muestra_lo_pedido` o `es_de_catalogo` las leerian
#: como si las hubiera puesto el modelo.
#:
#: SIN LIMITE DE PALABRA Y CON LOS DOS PUNTOS REPETIDOS (auditoria del
#: 05/12/2026). La primera version quitaba UN «:» despues de la palabra
#: suelta: «MUESTRA:: no» quedaba en «MUESTRA: no», y «_MUESTRA: no» ni se
#: tocaba; `muestra_lo_pedido` busca «muestra:» en cualquier parte del texto y
#: las leia las dos.
_MARCAS = re.compile(r"(MUESTRA|ATENCI[OÓ]N|CAT[AÁ]LOGO)(?:\s*:)+", re.IGNORECASE)


class NoHayQueCorregir(Exception):
    """La foto no tiene todavia lo que dijo el evaluador."""


def razon_limpia(razon) -> str:
    """Una frase: sin saltos ni espacios de mas, sin las marcas del evaluador,
    con tope."""
    texto = " ".join(str(razon or "").split())
    while True:
        limpio = _MARCAS.sub(lambda m: m.group(1), texto)
        if limpio == texto:
            break
        texto = limpio
    return texto[:MAX_RAZON].strip()


def la_marco(fila) -> bool | None:
    """Si el evaluador dudo de la foto: pidio atencion, dijo que no es lo que
    se pidio, o que es una imagen de catalogo. Lo mismo que hace saltar el
    punto de las fotos en la revision. None si no la miro."""
    from campo.tasks import es_de_catalogo, muestra_lo_pedido

    if fila is None or not (fila.texto or "").strip():
        return None
    return bool(fila.pide_atencion
                or muestra_lo_pedido(fila.texto) is False
                or es_de_catalogo(fila.texto) is True)


#: Por que dudo el evaluador, del mas grave al menos.
CATALOGO = "catalogo"
NO_ES_LO_PEDIDO = "no_es_lo_pedido"
ATENCION = "atencion"


def por_que_dudo(fila) -> str | None:
    """Por que dudo el evaluador de la foto, o None si no dudo (o no la miro).

    IMPORTA PARA ENSENARLE (05/12/2026, medido en la primera practica). El
    usuario marco «Esta bien» una medicion de potencia que era una imagen de
    PRODUCTO bajada de internet --el evaluador lo dijo: «recortado sobre
    fondo blanco: imagen de producto»--, y la frase que propuso para
    ensenarle hacia que la aceptara. Detectar una imagen de catalogo es lo
    que frena una foto descargada: eso no se ensena a dejar pasar."""
    from campo.tasks import es_de_catalogo, muestra_lo_pedido

    if la_marco(fila) is not True:
        return None
    if es_de_catalogo(fila.texto) is True:
        return CATALOGO
    if muestra_lo_pedido(fila.texto) is False:
        return NO_ES_LO_PEDIDO
    return ATENCION


def dudaria(texto) -> bool | None:
    """Si un texto del evaluador haria dudar de la foto, con las MISMAS reglas
    que al guardarlo (`tasks._pide_atencion`) mas las del punto de la
    revision. Para «Probar con esta foto»: ensenarle sirve si deja de dudar
    de una buena, o empieza a dudar de una mala. None sin texto."""
    from campo.tasks import _pide_atencion, es_de_catalogo, muestra_lo_pedido

    if not (texto or "").strip():
        return None
    return bool(_pide_atencion(texto) or muestra_lo_pedido(texto) is False
                or es_de_catalogo(texto) is True)


def por_que_del_texto(texto) -> str | None:
    """Lo mismo que `por_que_dudo`, de un texto que todavia no es una fila
    (el examen de una leccion vuelve a mirar sin escribir)."""
    from campo.tasks import es_de_catalogo, muestra_lo_pedido

    if dudaria(texto) is not True:
        return None
    if es_de_catalogo(texto) is True:
        return CATALOGO
    if muestra_lo_pedido(texto) is False:
        return NO_ES_LO_PEDIDO
    return ATENCION


def separar(filas):
    """`(la del evaluador que vale, la ultima correccion)` de las filas de UNA
    foto, en orden cronologico."""
    from campo.analisis_de_evidencia import AnalisisDeEvidencia, la_que_vale

    del_evaluador = [a for a in filas if a.origen != AnalisisDeEvidencia.PERSONA]
    correcciones = [a for a in filas if a.origen == AnalisisDeEvidencia.PERSONA]
    return la_que_vale(del_evaluador), (correcciones[-1] if correcciones else None)


def texto_para_las_marcas(filas) -> str:
    """El texto del que el CODIGO lee las marcas de UNA foto (`MUESTRA: no`,
    `CATALOGO: si`), contando la correccion de una persona.

      · sin correccion  -> el del evaluador que vale, como siempre;
      · «esta bien»     -> "": la persona dijo que la foto sirve;
      · «esta mal»      -> el del EVALUADOR.

    EL TERCER CASO ES EL QUE IMPORTA (auditoria del 05/12/2026). La fila de
    una persona no trae marcas: si reemplazara a la del evaluador, confirmar
    con «✗ Esta mal» una foto que el evaluador ya habia señalado como imagen
    de catalogo le quitaba la marca, y con ella la devolucion automatica.
    Decir que esta mal no puede dejarla mejor parada que no decir nada.

    Nunca se leen marcas del texto de la persona: es texto libre.
    """
    del_evaluador, correccion = separar(filas)
    if correccion is not None and not correccion.pide_atencion:
        return ""
    return (del_evaluador.texto or "") if del_evaluador is not None else ""


def como_se_dice(correccion) -> dict | None:
    """La correccion como la ve la pantalla."""
    if correccion is None:
        return None
    from campo.services.inventario import nombre_de

    texto = correccion.texto or ""
    veredicto = MAL if correccion.pide_atencion else BIEN
    razon = texto[len(PREFIJO[veredicto]):].strip() if texto.startswith(PREFIJO[veredicto]) else ""
    return {"veredicto": veredicto, "razon": razon,
            "quien": nombre_de(correccion.profile) if correccion.profile else "",
            "cuando": correccion.created_at.isoformat() if correccion.created_at else None}


def corregir(evidencia, profile, veredicto: str, razon: str = ""):
    """Anota lo que dijo una persona de una foto. Fila nueva; la del
    evaluador no se toca. `NoHayQueCorregir` si el evaluador no la miro."""
    from campo.analisis_de_evidencia import AnalisisDeEvidencia

    if veredicto not in VEREDICTOS:
        raise ValueError(veredicto)
    filas = list(AnalisisDeEvidencia.objects.filter(evidencia=evidencia).order_by("created_at"))
    del_evaluador, _ = separar(filas)
    if la_marco(del_evaluador) is None:
        raise NoHayQueCorregir()
    razon = razon_limpia(razon)
    return AnalisisDeEvidencia.objects.create(
        org=evidencia.org, evidencia=evidencia,
        #  LA MISMA VUELTA que la lectura que corrige: el punto de las fotos
        #  de la revision filtra por la vuelta de la orden.
        vuelta=del_evaluador.vuelta,
        origen=AnalisisDeEvidencia.PERSONA,
        texto=PREFIJO[veredicto] + (f" {razon}" if razon else ""),
        pide_atencion=(veredicto == MAL),
        profile=profile)


def como_va(org, work_type_id, requisitos) -> dict:
    """Por cada foto de la plantilla (`requisito`): cuantas corrigio una
    persona, en cuantas el evaluador acerto, cuantas falsas alarmas y cuantas
    se le pasaron. Cuenta la ULTIMA correccion de cada foto contra lo que el
    evaluador habia dicho de esa misma foto. Dos consultas, no una por foto."""
    from campo.analisis_de_evidencia import AnalisisDeEvidencia, la_que_vale

    requisitos = [r for r in requisitos if r]
    if not requisitos or not work_type_id:
        return {}
    #  LAS MAS RECIENTES, CON TOPE: esto corre con la revision de cada orden
    #  que tenga correcciones, y el historial de un tipo de trabajo crece sin
    #  parar (CLAUDE.md 3.4).
    recientes = list(
        AnalisisDeEvidencia.objects
        .filter(org=org, origen=AnalisisDeEvidencia.PERSONA,
                evidencia__requisito_id__in=requisitos,
                evidencia__orden_trabajo__tipo_trabajo_version__work_type_id=work_type_id)
        .select_related("evidencia").order_by("-created_at")[:MAX_HISTORIA])
    ultima = {}
    for c in reversed(recientes):
        ultima[c.evidencia_id] = c
    if not ultima:
        return {}
    del_evaluador = {}
    for a in (AnalisisDeEvidencia.objects
              .filter(org=org, evidencia_id__in=list(ultima))
              .exclude(origen=AnalisisDeEvidencia.PERSONA).order_by("created_at")):
        del_evaluador.setdefault(a.evidencia_id, []).append(a)
    salida: dict = {}
    for evidencia_id, c in ultima.items():
        dijo = la_marco(la_que_vale(del_evaluador.get(evidencia_id, [])))
        if dijo is None:
            continue
        persona = bool(c.pide_atencion)
        n = salida.setdefault(c.evidencia.requisito_id, {
            "total": 0, "aciertos": 0, "falsas_alarmas": 0, "se_le_pasaron": 0})
        n["total"] += 1
        if dijo == persona:
            n["aciertos"] += 1
        elif dijo:
            n["falsas_alarmas"] += 1
        else:
            n["se_le_pasaron"] += 1
    return salida


class CorregirFotoView(APIView):
    """POST campo/evidencias/<id>/correccion/  {veredicto: bien|mal, razon}

    Las mismas puertas que probar y guardar una instruccion: quien gestiona, y
    solo fotos de su empresa."""

    permission_classes = [IsCampoAuthenticated]

    def post(self, request, pk):
        from campo.cuadrillas_views import _exigir_gestion
        from campo.models import EvidenciaTrabajo

        negado = _exigir_gestion(request)
        if negado:
            return negado
        veredicto = str(request.data.get("veredicto") or "").strip().lower()
        if veredicto not in VEREDICTOS:
            return Response({"detalle": "El veredicto es «bien» o «mal»."}, status=400)
        razon = request.data.get("razon") or ""
        if not isinstance(razon, str) or len(razon) > MAX_RAZON * 2:
            return Response({"detalle": f"La razón es una frase de hasta {MAX_RAZON} caracteres."},
                            status=400)
        evidencia = (EvidenciaTrabajo.objects
                     .select_related("orden_trabajo__tipo_trabajo_version", "org")
                     .filter(org=request.org, pk=pk).first())
        if evidencia is None:
            return Response({"detail": "No encontrada."}, status=404)
        try:
            fila = corregir(evidencia, request.profile, veredicto, razon)
        except NoHayQueCorregir:
            return Response({"detalle": "El evaluador todavía no miró esta foto: no hay nada que "
                                        "corregir."}, status=409)
        version = evidencia.orden_trabajo.tipo_trabajo_version
        conteo = como_va(request.org, getattr(version, "work_type_id", None),
                         [evidencia.requisito_id]).get(evidencia.requisito_id)
        return Response({"correccion": como_se_dice(fila), "aciertos": conteo,
                         "pide_atencion": fila.pide_atencion})
