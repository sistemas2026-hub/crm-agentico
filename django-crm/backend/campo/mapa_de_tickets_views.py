"""El mapa de barrios del supervisor (11/12/2026). Ver campo/mapa_de_tickets.py."""
from django.http import Http404
from rest_framework.response import Response
from rest_framework.views import APIView

from campo.cuadrillas_views import _exigir_gestion
from campo.permissions import IsCampoAuthenticated


class MapaDeTicketsView(APIView):
    """``GET`` los tickets abiertos de la empresa por barrio: los puntos
    (despachado / en espera) y, por barrio, el centro, la envolvente y las
    cuentas. Solo gestion; solo lectura."""

    permission_classes = [IsCampoAuthenticated]

    def get(self, request):
        from campo.mapa_de_tickets import mapa

        _exigir_gestion(request)
        org = getattr(request, "org", None)
        if org is None:
            raise Http404
        return Response(mapa(org))


class AprendizajeDeFotosView(APIView):
    """``GET`` lo que aprendio Dexter de las fotos (11/12/2026): por foto de la
    plantilla, cuanto acierta, sus lecciones y las correcciones recientes.
    Solo gestion; solo lectura. Ver campo/aprendizaje_de_fotos.py."""

    permission_classes = [IsCampoAuthenticated]

    def get(self, request):
        from campo.aprendizaje_de_fotos import aprendizaje

        _exigir_gestion(request)
        org = getattr(request, "org", None)
        if org is None:
            raise Http404
        respuesta = Response(aprendizaje(org))
        #  Lleva texto libre de la oficina: que no quede en cache (como las
        #  rutas de las lecciones).
        respuesta["Cache-Control"] = "no-store"
        return respuesta
