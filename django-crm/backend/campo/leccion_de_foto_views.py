# -*- coding: utf-8 -*-
"""Las rutas de las lecciones de las fotos (05/12/2026). La logica, con su por
que, en `campo/leccion_de_foto.py`.

Las mismas puertas que corregir una foto o afinar una instruccion: quien
gestiona, y solo lo de su empresa.

    POST evidencias/<id>/leccion/probar/     {veredicto, razon}  -> el examen
    POST evidencias/<id>/leccion/            {pase}              -> la guarda
    POST lecciones-de-foto/<id>/retirar/                         -> la quita
    GET  trabajos/<id>/lecciones-de-foto/                        -> las vigentes
"""
from __future__ import annotations

from django.db import transaction
from django.utils import timezone
from rest_framework.response import Response
from rest_framework.views import APIView

from campo import leccion_de_foto as LF
from campo.permissions import IsCampoAuthenticated


def _evidencia_de(request, pk):
    from campo.models import EvidenciaTrabajo

    return (EvidenciaTrabajo.objects
            .select_related("org", "orden_trabajo__tipo_trabajo_version")
            .filter(org=request.org, pk=pk).first())


def _no(e: LF.NoSePuedeEnsenar) -> Response:
    return Response({"error": e.codigo, "detalle": e.detalle}, status=e.estado)


def _vigentes_de(evidencia) -> list[dict]:
    return [LF.como_se_dice(leccion) for leccion in LF.de_la_foto(evidencia)]


class ProbarLeccionView(APIView):
    """Que pasaria si Dexter aprendiera esto: esta foto y el examen.

    NO GUARDA NADA: ni la leccion ni ningun analisis. Si el examen sale bien
    devuelve el `pase` que deja guardarla.

    CUESTA VARIAS LLAMADAS AL MODELO, que se cobran: dos de esta foto, una
    por cada foto del examen (hasta `MAX_EXAMEN + MAX_GUARDIAS`) y hasta dos
    mas por cada una que falle. El tope de gasto de la empresa las frena como
    a cualquier otra, en la ruta del motor.
    """

    permission_classes = [IsCampoAuthenticated]

    def post(self, request, pk):
        from campo import correccion_de_foto as CF
        from campo.cuadrillas_views import _exigir_gestion

        negado = _exigir_gestion(request)
        if negado:
            return negado
        veredicto = str(request.data.get("veredicto") or "").strip().lower()
        razon = request.data.get("razon") or ""
        if not isinstance(razon, str) or len(razon) > CF.MAX_RAZON * 2:
            return Response({"error": "LECCION_LARGA",
                             "detalle": f"La razón es una frase de hasta {CF.MAX_RAZON} "
                                        f"caracteres."}, status=400)
        texto = CF.razon_limpia(razon)
        evidencia = _evidencia_de(request, pk)
        if evidencia is None:
            return Response({"detail": "No encontrada."}, status=404)
        try:
            actuales = LF.puede_ensenarse(evidencia, veredicto, texto)
        except LF.NoSePuedeEnsenar as e:
            return _no(e)

        r = LF.examinar(evidencia, veredicto, texto, actuales)
        r["leccion"] = {"veredicto": veredicto, "texto": texto,
                        "frase": LF.frase(veredicto, texto)}
        r["pase"] = (LF.firmar(evidencia, request.profile, veredicto, texto, actuales,
                               r["examen"] or {})
                     if r["se_puede_guardar"] else None)
        return Response(r)


class GuardarLeccionView(APIView):
    """Guarda una leccion que paso su examen. Solo viaja el `pase`.

    EL PASE ES DE ESTA FOTO, DE ESTA PERSONA Y DE ESTAS LECCIONES: si mientras
    tanto alguien enseno o quito otra, el examen ya no dice nada de la
    combinacion que quedaria, y hay que volver a probar.
    """

    permission_classes = [IsCampoAuthenticated]

    def post(self, request, pk):
        from campo.cuadrillas_views import _exigir_gestion
        from campo.models import WorkType

        negado = _exigir_gestion(request)
        if negado:
            return negado
        evidencia = _evidencia_de(request, pk)
        if evidencia is None:
            return Response({"detail": "No encontrada."}, status=404)
        try:
            pase = LF.leer_pase(request.data.get("pase"))
        except LF.NoSePuedeEnsenar as e:
            return _no(e)
        if pase["e"] != str(evidencia.id) or pase["p"] != str(request.profile.id):
            return Response({"error": "PASE_INVALIDO",
                             "detalle": "Primero prueba la lección."}, status=400)

        tipo = LF._tipo_de(evidencia)
        with transaction.atomic():
            #  DOS PERSONAS A LA VEZ: la fila del tipo de trabajo hace de
            #  cerrojo, para que las dos no guarden contra las mismas vigentes.
            WorkType.objects.select_for_update().filter(pk=tipo).first()
            try:
                actuales = LF.puede_ensenarse(evidencia, pase["v"], pase["t"])
            except LF.NoSePuedeEnsenar as e:
                return _no(e)
            if sorted(str(l.id) for l in actuales) != list(pase["l"]):
                return Response(
                    {"error": "CAMBIARON",
                     "detalle": "Las lecciones de esta foto cambiaron desde la prueba: "
                                "vuelve a probar."}, status=409)
            leccion = LF.LeccionDeFoto.objects.create(
                org=evidencia.org, work_type_id=tipo,
                requisito_id=evidencia.requisito_id, veredicto=pase["v"],
                texto=pase["t"], evidencia=evidencia, profile=request.profile,
                examen=pase.get("x") if isinstance(pase.get("x"), dict) else {})
        return Response({"guardada": True, "leccion": LF.como_se_dice(leccion),
                         "lecciones": _vigentes_de(evidencia)})


class RetirarLeccionView(APIView):
    """Quita una leccion: el evaluador deja de recibirla. La fila queda, con
    quien la quito y cuando."""

    permission_classes = [IsCampoAuthenticated]

    def post(self, request, pk):
        from campo.cuadrillas_views import _exigir_gestion

        negado = _exigir_gestion(request)
        if negado:
            return negado
        leccion = LF.LeccionDeFoto.objects.filter(org=request.org, pk=pk).first()
        if leccion is None:
            return Response({"detail": "No encontrada."}, status=404)
        if leccion.activa:
            leccion.activa = False
            leccion.retirada_por = request.profile
            leccion.retirada_en = timezone.now()
            leccion.save(update_fields=["activa", "retirada_por", "retirada_en",
                                        "updated_at"])
        return Response({
            "retirada": True, "requisito": leccion.requisito_id,
            "lecciones": [LF.como_se_dice(l) for l in LF.vigentes(
                leccion.org_id, leccion.work_type_id, leccion.requisito_id)]})


class LeccionesDeLaOrdenView(APIView):
    """Las lecciones vigentes de las fotos de la plantilla de una orden. La
    pide la pantalla al abrir el entrenamiento, no la revision de cada orden."""

    permission_classes = [IsCampoAuthenticated]

    def get(self, request, pk):
        from campo.cuadrillas_views import _exigir_gestion
        from campo.models import OrdenTrabajo

        negado = _exigir_gestion(request)
        if negado:
            return negado
        orden = (OrdenTrabajo.objects.select_related("tipo_trabajo_version")
                 .filter(org=request.org, pk=pk).first())
        if orden is None:
            return Response({"detail": "No encontrada."}, status=404)
        return Response({"por_foto": LF.de_la_orden(orden), "tope": LF.MAX_VIGENTES})
