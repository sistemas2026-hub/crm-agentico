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


def _coordenada(valor, tope: float):
    """El numero si es una coordenada valida (|valor| <= tope), o None."""
    if isinstance(valor, bool) or not isinstance(valor, (int, float)):
        return None
    v = float(valor)
    return v if v == v and -tope <= v <= tope else None


class UbicacionDeBarrioView(APIView):
    """``PUT`` donde queda un barrio en el mapa (11/12/2026): `{barrio, lat,
    lng}` la pone o la cambia; `{barrio, lat: null, lng: null}` la quita. Solo
    gestion. Ver `campo.zonas.UbicacionDeBarrio`."""

    permission_classes = [IsCampoAuthenticated]

    def put(self, request):
        from campo.zonas import UbicacionDeBarrio, normalizar_localidad

        _exigir_gestion(request)
        org = getattr(request, "org", None)
        if org is None:
            raise Http404
        cuerpo = request.data if isinstance(request.data, dict) else {}
        barrio = normalizar_localidad(str(cuerpo.get("barrio") or ""))[:128]
        if not barrio:
            return Response({"detail": "Falta el barrio."}, status=400)
        if cuerpo.get("lat") is None and cuerpo.get("lng") is None and "lat" in cuerpo:
            UbicacionDeBarrio.objects.filter(org=org, localidad=barrio).delete()
            return Response({"barrio": barrio, "ubicacion": None})
        lat, lng = _coordenada(cuerpo.get("lat"), 90), _coordenada(cuerpo.get("lng"), 180)
        if lat is None or lng is None:
            return Response({"detail": "Escribe la ubicación como «latitud, longitud» "
                                       "(por ejemplo 10.9123, -74.8012)."}, status=400)
        UbicacionDeBarrio.objects.update_or_create(
            org=org, localidad=barrio,
            defaults={"lat": lat, "lng": lng, "puesta_por": getattr(request, "profile", None)})
        return Response({"barrio": barrio, "ubicacion": {"lat": lat, "lng": lng}})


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
