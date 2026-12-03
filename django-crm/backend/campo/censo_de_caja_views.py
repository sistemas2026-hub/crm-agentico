# -*- coding: utf-8 -*-
"""El censo de una caja llena (02/12/2026). Ver campo/censo_de_caja.py.

DEL TECNICO DE LA ORDEN (la misma puerta que la ONU y el contrato):
    GET  /api/campo/trabajos/<id>/censo-de-caja/          si se puede censar, y el ultimo censo
    POST /api/campo/trabajos/<id>/censo-de-caja/          {caja, precintos: [...]}
    POST /api/campo/trabajos/<id>/censo-de-caja/usar/     {linea_id}: ocupa ese puerto

DE LA OFICINA (solo gestion):
    GET  /api/campo/censos-de-caja/                       los ultimos y lo que hay por limpiar
    POST /api/campo/censos-de-caja/lineas/<id>/limpiada/  ya se limpio la ficha del cancelado
    GET/PUT /api/campo/censos-de-caja/configuracion/      que estados liberan un puerto
"""
from __future__ import annotations

from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from campo.cuadrillas_views import _exigir_gestion
from campo.permissions import IsCampoAuthenticated
from campo.services.idempotencia import manejar_idempotencia


class CensoDeLaOrdenView(APIView):
    permission_classes = [IsCampoAuthenticated]

    def get(self, request, pk):
        from campo import censo_de_caja as C
        from campo.views import _obtener_orden_o_404

        orden = _obtener_orden_o_404(request, pk)
        conf = C.configuracion(orden.org)
        u = C.ultimo(orden)
        return Response({
            #  None = no se pudo saber (sin motor): la app lo dice, no esconde
            #  el boton como si la empresa no lo tuviera.
            "disponible": None if conf is None else bool(conf.get("disponible")),
            "censo": u.para_el_tecnico() if u else None})

    @manejar_idempotencia
    def post(self, request, pk):
        from campo import censo_de_caja as C
        from campo.views import _obtener_orden_o_404

        orden = _obtener_orden_o_404(request, pk)
        datos = request.data if isinstance(request.data, dict) else {}
        try:
            c = C.pedir(orden, request.profile, caja=datos.get("caja"),
                        precintos=datos.get("precintos"))
        except C.CensoInvalido as e:
            return Response({"detail": str(e)}, status=status.HTTP_400_BAD_REQUEST)
        return Response({"censo": c.para_el_tecnico()}, status=status.HTTP_202_ACCEPTED)


class UsarPuertoView(APIView):
    permission_classes = [IsCampoAuthenticated]

    @manejar_idempotencia
    def post(self, request, pk):
        from campo import censo_de_caja as C
        from campo.views import _obtener_orden_o_404

        orden = _obtener_orden_o_404(request, pk)
        datos = request.data if isinstance(request.data, dict) else {}
        try:
            linea = C.usar(orden, request.profile, str(datos.get("linea_id") or ""))
        except (C.CensoInvalido, ValueError) as e:
            mensaje = str(e) if isinstance(e, C.CensoInvalido) else "Ese precinto no se entiende."
            return Response({"detail": mensaje}, status=status.HTTP_400_BAD_REQUEST)
        return Response({"precinto": linea.para_el_tecnico()})


class CensosDeLaOficinaView(APIView):
    permission_classes = [IsCampoAuthenticated]

    def get(self, request):
        from campo import censo_de_caja as C

        _exigir_gestion(request)
        return Response(C.para_la_oficina(request.profile.org))


class LineaLimpiadaView(APIView):
    permission_classes = [IsCampoAuthenticated]

    def post(self, request, pk):
        from campo import censo_de_caja as C

        _exigir_gestion(request)
        try:
            linea = C.limpiada(request.profile.org, request.profile, str(pk))
        except C.CensoInvalido as e:
            return Response({"detail": str(e)}, status=status.HTTP_400_BAD_REQUEST)
        return Response({"linea": linea.para_la_oficina()})


class ConfiguracionDelCensoView(APIView):
    permission_classes = [IsCampoAuthenticated]

    def get(self, request):
        from campo import censo_de_caja as C

        _exigir_gestion(request)
        conf = C.configuracion(request.profile.org)
        if conf is None:
            return Response({"detail": "No se pudo leer la configuración del motor."},
                            status=status.HTTP_503_SERVICE_UNAVAILABLE)
        return Response(conf)

    def put(self, request):
        """SOLO ADMIN (auditoria de frontera, 02/12/2026): esta lista decide
        que cables se desconectan, y escribe la config del tenant. Mismo
        criterio que el otro lugar de Django que la escribe
        (`solicitudes/gestion.py::_no_es_admin`)."""
        from campo import censo_de_caja as C
        from campo.services.inventario import nombre_de
        from solicitudes.gestion import _no_es_admin

        prohibido = _no_es_admin(request)
        if prohibido is not None:
            return prohibido
        datos = request.data if isinstance(request.data, dict) else {}
        valores = {k: datos[k] for k in ("estados_que_liberan", "cajas_sin_dato",
                                         "estados_con_onu", "umbral_de_direccion")
                   if k in datos}
        if not valores:
            return Response({"detail": "No llegó nada que guardar."},
                            status=status.HTTP_400_BAD_REQUEST)
        try:
            return Response(C.guardar_configuracion(request.profile.org, valores,
                                                    autor=nombre_de(request.profile) or ""))
        except C.CensoInvalido as e:
            return Response({"detail": str(e)}, status=status.HTTP_400_BAD_REQUEST)
