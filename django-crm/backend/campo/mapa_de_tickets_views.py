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


def _contorno(valor):
    """El contorno si es una zona: lista de 3 a MAX_CONTORNO pares [lat, lng]
    validos. [] = borrar el dibujo. None si no se entiende."""
    from campo.zonas import MAX_CONTORNO

    if not isinstance(valor, list):
        return None
    if not valor:
        return []
    if not 3 <= len(valor) <= MAX_CONTORNO:
        return None
    salida = []
    for p in valor:
        if not (isinstance(p, (list, tuple)) and len(p) == 2):
            return None
        lat, lng = _coordenada(p[0], 90), _coordenada(p[1], 180)
        if lat is None or lng is None:
            return None
        salida.append([lat, lng])
    return salida


class UbicacionDeBarrioView(APIView):
    """``PUT`` donde queda un barrio en el mapa (11/12/2026), solo gestion:

      * `{barrio, lat, lng}` pone o cambia su ubicacion (la burbuja);
      * `{barrio, contorno: [[lat, lng], ...]}` guarda su contorno dibujado a
        mano (si no tenia ubicacion, toma el centro del dibujo); `contorno: []`
        borra el dibujo y deja la ubicacion;
      * `{barrio, lat: null, lng: null}` quita todo.

    ``GET`` (12/12/2026, para Configuracion) lo guardado de todos los barrios
    de la empresa, tengan o no tickets hoy, y el centro de las ordenes de cada
    barrio para llevar el mapa hasta el (nunca los puntos de los clientes).

    Ver `campo.zonas.UbicacionDeBarrio`."""

    permission_classes = [IsCampoAuthenticated]

    def get(self, request):
        from campo.mapa_de_tickets import centros_de_barrios
        from campo.zonas import UbicacionDeBarrio

        _exigir_gestion(request)
        org = getattr(request, "org", None)
        if org is None:
            raise Http404
        barrios = [{"barrio": u.localidad, "ubicacion": {"lat": u.lat, "lng": u.lng},
                    "contorno": list(u.contorno or [])}
                   for u in UbicacionDeBarrio.objects.filter(org=org).order_by("localidad")]
        return Response({"barrios": barrios, "centros": centros_de_barrios(org)})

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
        if "lat" in cuerpo and cuerpo.get("lat") is None and cuerpo.get("lng") is None:
            UbicacionDeBarrio.objects.filter(org=org, localidad=barrio).delete()
            return Response({"barrio": barrio, "ubicacion": None, "contorno": []})

        contorno = None
        if "contorno" in cuerpo:
            contorno = _contorno(cuerpo.get("contorno"))
            if contorno is None:
                return Response({"detail": "El dibujo del barrio necesita al menos 3 puntos "
                                           "en el mapa."}, status=400)
        actual = UbicacionDeBarrio.objects.filter(org=org, localidad=barrio).first()
        if "lat" in cuerpo or "lng" in cuerpo:
            lat, lng = _coordenada(cuerpo.get("lat"), 90), _coordenada(cuerpo.get("lng"), 180)
            if lat is None or lng is None:
                return Response({"detail": "Escribe la ubicación como «latitud, longitud» "
                                           "(por ejemplo 10.9123, -74.8012)."}, status=400)
        elif actual is not None:
            lat, lng = actual.lat, actual.lng          # dibujar no mueve la ubicacion puesta
        elif contorno:
            lat = sum(p[0] for p in contorno) / len(contorno)
            lng = sum(p[1] for p in contorno) / len(contorno)
        else:
            return Response({"detail": "Escribe la ubicación o dibuja el barrio."}, status=400)

        valores = {"lat": lat, "lng": lng, "puesta_por": getattr(request, "profile", None)}
        if contorno is not None:
            valores["contorno"] = contorno
        u, _ = UbicacionDeBarrio.objects.update_or_create(org=org, localidad=barrio,
                                                          defaults=valores)
        return Response({"barrio": barrio, "ubicacion": {"lat": u.lat, "lng": u.lng},
                         "contorno": u.contorno or []})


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
