# -*- coding: utf-8 -*-
"""
La API del inventario: lo que hace la OFICINA, no el tecnico.

QUIEN PUEDE Y QUIEN NO
----------------------
Estas rutas son de gestion: despachar material, recibir una devolucion, dar de
alta una entrada. Ninguna la usa la app del tecnico --el tecnico consume y
devuelve desde `materiales_views.py`, con su propia sesion--.

Se agrega el rol BODEGA a los que pueden. No entra a ROLES_GESTION: un bodeguero
despacha y recibe, y NO valida ordenes de trabajo ni cierra casos. Dos permisos
distintos que se veian iguales porque no existia el primero.
"""

from __future__ import annotations

from decimal import Decimal, InvalidOperation
from uuid import UUID

from django.http import Http404
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from campo.inventario import (
    ActivoSerializado,
    UbicacionDeActivo,
    UbicacionInventario,
)
from campo.models import MaterialCatalogo
from campo.permissions import IsCampoAuthenticated, ROLES_GESTION
from campo.services import catalogo as cat
from campo.services import inventario as inv
from common.models import Profile

#: Quien puede mover inventario. Es ROLES_GESTION mas el bodeguero, y el orden
#: importa al leerlo: un bodeguero NO hereda lo que puede un supervisor.
ROLES_INVENTARIO = ROLES_GESTION | {"BODEGA"}


def _exigir_inventario(request):
    """403 si quien pide no puede mover inventario."""
    rol = (getattr(request.profile, "role", "") or "").upper()
    if rol in ROLES_INVENTARIO or request.user.is_superuser:
        return
    from rest_framework.exceptions import PermissionDenied
    raise PermissionDenied(
        "Para mover inventario hace falta un rol de gestion o de bodega."
    )


def _ubicacion(org, valor):
    if not valor:
        return None
    u = UbicacionInventario.objects.filter(org=org, id=valor).first()
    if u is None:
        raise Http404("Esa ubicacion no existe en esta empresa.")
    return u


def _material(org, valor):
    """Acepta el id o el CODIGO del material, y por eso el orden importa.

    Buscar por `id` primero parece natural y revienta: el campo es UUID y un
    codigo como 'CON-SC-APC' lanza ValidationError DENTRO del filter, antes de
    que el fallback por codigo pueda correr. Medido el 28/09/2026:

        ValueError: badly formed hexadecimal UUID string

    Asi que se prueba por codigo primero --que es como lo escribe una persona-- y
    el id se intenta solo si el valor tiene forma de UUID.
    """
    if not valor:
        raise Http404("Hace falta decir de que material se trata.")
    m = MaterialCatalogo.objects.filter(org=org, codigo=str(valor)).first()
    if m is None:
        try:
            UUID(str(valor))
        except (ValueError, AttributeError, TypeError):
            raise Http404(f"El material '{valor}' no esta en el catalogo.")
        m = MaterialCatalogo.objects.filter(org=org, id=valor).first()
    if m is None:
        raise Http404(f"El material '{valor}' no esta en el catalogo.")
    return m


def _numeros_de(incidencia, lineas) -> dict:
    """El esperado y el recibido de la linea que origino esta incidencia.

    Se busca por material y serie, que es lo que identifica una linea dentro de
    una devolucion. Si no se encuentra --no deberia pasar-- se devuelve vacio en
    vez de un cero: un cero diria que no volvio nada.
    """
    for linea in lineas:
        if linea["material"].id != incidencia.material_id:
            continue
        if (linea.get("serie") or "") != (incidencia.serie or ""):
            continue
        return {"esperado": str(linea.get("esperado", "")),
                "recibido": str(linea.get("cantidad", ""))}
    return {}


def _decimal(valor, campo):
    try:
        return Decimal(str(valor))
    except (InvalidOperation, TypeError):
        raise ValueError(f"'{campo}' tiene que ser un numero: llego '{valor}'.")


class PersonasView(APIView):
    """``GET`` a quien se le puede despachar.

    POR QUE ESTA RUTA EXISTE, si el CRM ya lista gente
    -------------------------------------------------
    `/users/get-teams-and-users/` devuelve 403 "Organization context is required"
    con el mismo JWT que estas rutas aceptan sin problema. Medido el 28/09/2026:
    la pantalla del inventario quedaba con el selector de personas vacio, o sea
    sin poder despachar, por un endpoint ajeno.

    Se expone lo minimo --id, nombre, rol-- y nada mas: un selector no necesita
    telefono ni email de nadie. Es la misma regla de las listas blancas del
    motor, aplicada a una pantalla interna.
    """

    permission_classes = [IsCampoAuthenticated]

    def get(self, request):
        org = request.profile.org
        filas = [
            {"id": str(p.id), "nombre": inv.nombre_de(p), "rol": p.role or ""}
            for p in Profile.objects.filter(org=org, is_active=True)
                                    .select_related("user")
        ]
        return Response({"personas": sorted(filas, key=lambda f: f["nombre"])})


class UbicacionesView(APIView):
    """``GET`` las ubicaciones · ``POST`` una nueva bodega o vehiculo."""

    permission_classes = [IsCampoAuthenticated]

    def get(self, request):
        org = request.profile.org
        filas = []
        for u in UbicacionInventario.objects.filter(org=org, activa=True):
            filas.append({
                "id": str(u.id),
                "tipo": u.tipo,
                "nombre": u.nombre,
                "notas": u.notas,
                "profile": str(u.profile_id) if u.profile_id else None,
            })
        return Response({"ubicaciones": filas})

    def post(self, request):
        _exigir_inventario(request)
        org = request.profile.org
        tipo = (request.data.get("tipo") or "").strip() or UbicacionInventario.BODEGA
        nombre = (request.data.get("nombre") or "").strip()
        if not nombre:
            return Response({"detail": "Hace falta el nombre."},
                            status=status.HTTP_400_BAD_REQUEST)
        if tipo == UbicacionInventario.TECNICO:
            # La custodia de una persona la crea el despacho, no un formulario:
            # asi no puede quedar una custodia sin dueño ni dos para el mismo.
            return Response(
                {"detail": "La custodia de un tecnico se crea al despacharle "
                           "material, no a mano."},
                status=status.HTTP_400_BAD_REQUEST)
        u = UbicacionInventario.objects.create(org=org, tipo=tipo, nombre=nombre)
        return Response({"id": str(u.id), "tipo": u.tipo, "nombre": u.nombre},
                        status=status.HTTP_201_CREATED)


def _por_que_no_se_da_de_baja(u) -> str:
    """Lo que impide sacar una ubicacion de la operacion, o "" si nada.

    Una ubicacion dada de baja desaparece de Existencias, de los desplegables
    y del conteo (todas leen `activa=True`). Si todavia tiene material, ese
    material deja de verse sin haberse movido: el libro diria que esta y la
    pantalla que no. Por eso primero se vacia --trasladando o contando--.
    """
    from campo.inventario_operacion import ConteoFisico, ReservaDeMaterial

    con_saldo = [m for m, n in inv.saldos_de(u).items() if n != 0]
    if con_saldo:
        n = len(con_saldo)
        return (f"Todavia tiene {n} {'material' if n == 1 else 'materiales'} con "
                "existencia. Trasladalos o contalos en cero antes de darla de baja.")
    if UbicacionDeActivo.objects.filter(ubicacion=u).exists():
        return "Todavia hay equipos con serie ubicados aca."
    if ReservaDeMaterial.objects.filter(ubicacion=u, resuelta_en__isnull=True).exists():
        return "Tiene material apartado: liberalo antes de darla de baja."
    if ConteoFisico.objects.filter(ubicacion=u, estado=ConteoFisico.BORRADOR).exists():
        return "Tiene un conteo abierto: cerralo o descartalo antes."
    return ""


class UbicacionView(APIView):
    """``PATCH /api/campo/inventario/ubicaciones/<id>/`` (04/12/2026)

    Corregir el nombre o las notas de una bodega o vehiculo, o darla de baja.
    Antes no habia forma: una ubicacion cargada por error («XXX48») quedaba
    para siempre en todos los desplegables.

    NO HAY DELETE, por lo mismo que con los materiales: los movimientos la
    referencian. La baja la saca de la operacion y la deja en el libro, y solo
    se permite VACIA (`_por_que_no_se_da_de_baja`). La custodia de un tecnico
    no se toca aca: su nombre sale de la persona y nace y vive con ella.
    """

    permission_classes = [IsCampoAuthenticated]

    def patch(self, request, pk):
        _exigir_inventario(request)
        org = request.profile.org
        u = UbicacionInventario.objects.filter(org=org, id=pk).first()
        if u is None:
            raise Http404("No hay ninguna ubicacion con ese id en esta empresa.")
        if u.tipo == UbicacionInventario.TECNICO:
            return Response(
                {"detail": "La custodia de un tecnico no se edita: nace y vive con la persona."},
                status=status.HTTP_400_BAD_REQUEST)

        cambios = []
        if "nombre" in request.data:
            nombre = (request.data.get("nombre") or "").strip()
            if not nombre:
                return Response({"detail": "El nombre no puede quedar vacio."},
                                status=status.HTTP_400_BAD_REQUEST)
            u.nombre = nombre[:120]
            cambios.append("nombre")
        if "notas" in request.data:
            u.notas = (request.data.get("notas") or "").strip()
            cambios.append("notas")
        if "activa" in request.data:
            activa = request.data.get("activa") in (True, "true", "1", 1)
            if not activa and u.activa:
                motivo = _por_que_no_se_da_de_baja(u)
                if motivo:
                    # 409: el pedido esta bien escrito; lo que no lo permite es
                    # el estado del inventario.
                    return Response({"detail": motivo}, status=status.HTTP_409_CONFLICT)
            u.activa = activa
            cambios.append("activa")
        if cambios:
            u.save()
        return Response({"id": str(u.id), "tipo": u.tipo, "nombre": u.nombre,
                         "notas": u.notas, "activa": u.activa})


class SeriesDisponiblesView(APIView):
    """``GET /api/campo/inventario/series/?ubicacion=<id>&material=<id|codigo>``

    QUE SERIES HAY AHI, para poder ELEGIRLAS en vez de escribirlas.

    Despachar una ONT pedia teclear su numero a mano teniendo la bodega el dato:
    doce caracteres sin separadores, leidos de una etiqueta, y un error de tipeo
    no se nota hasta que el aparato aparece "en otra custodia". La bodega sabe
    cuales tiene; la pantalla no podia preguntarselo.

    SALE DEL INDICE, NO DEL LIBRO. `UbicacionDeActivo` guarda donde esta cada
    aparato hoy, asi que esto es una consulta y no un recorrido de movimientos.
    El indice puede discrepar del libro --para eso existe
    `posicion_recalculada`-- y aca se usa igual a proposito: lo que esta
    pantalla necesita es "que deberia poder despachar", que es exactamente lo
    que el indice contesta. Una discrepancia la caza el despacho mismo, que
    valida contra el libro antes de mover nada.
    """

    permission_classes = [IsCampoAuthenticated]

    def get(self, request):
        org = request.profile.org
        u = _ubicacion(org, request.query_params.get("ubicacion"))
        if u is None:
            return Response({"detail": "Hace falta la ubicacion."},
                            status=status.HTTP_400_BAD_REQUEST)
        try:
            material = _material(org, request.query_params.get("material"))
        except ValueError as e:
            return Response({"detail": str(e)},
                            status=status.HTTP_400_BAD_REQUEST)

        if not material.es_serializado:
            # No es un error: un consumible no tiene series y la pantalla puede
            # preguntar igual. Devolver la lista vacia evita que tenga que saber
            # de antemano que clase es.
            return Response({"series": []})

        filas = (
            UbicacionDeActivo.objects
            .filter(ubicacion=u, activo__org=org, activo__material=material)
            .select_related("activo")
            .order_by("activo__serie")
        )
        return Response({"series": [f.activo.serie for f in filas]})


class ExistenciasView(APIView):
    """``GET /api/campo/inventario/existencias/?ubicacion=<id>``

    Sin `ubicacion` devuelve TODAS las ubicaciones con sus existencias, que es lo
    que la pantalla necesita para pintar la vista general de un vistazo.
    """

    permission_classes = [IsCampoAuthenticated]

    def get(self, request):
        org = request.profile.org
        pedida = request.query_params.get("ubicacion")
        if pedida:
            u = _ubicacion(org, pedida)
            return Response({
                "ubicacion": {"id": str(u.id), "nombre": u.nombre, "tipo": u.tipo,
                              "notas": u.notas},
                "materiales": inv.existencias_de(u),
            })

        bloques = []
        for u in UbicacionInventario.objects.filter(org=org, activa=True):
            bloques.append({
                # `notas` viaja porque la pantalla la usa como subtitulo de cada
                # panel --"Deposito principal", "Zona Oeste"--. El campo existia en
                # el modelo desde el principio y no se serializaba, asi que la
                # pantalla no tenia de donde sacarlo y el diseno lo pedia.
                "ubicacion": {"id": str(u.id), "nombre": u.nombre, "tipo": u.tipo,
                              "notas": u.notas},
                "materiales": inv.existencias_de(u),
            })
        return Response({"ubicaciones": bloques})


class CatalogoView(APIView):
    """``GET`` el catalogo de materiales. Lo necesita el formulario de despacho."""

    permission_classes = [IsCampoAuthenticated]

    def get(self, request):
        org = request.profile.org
        filas = [
            {"id": str(m.id), "codigo": m.codigo, "nombre": m.nombre,
             "categoria": m.categoria, "clase": m.clase, "unidad": m.unidad,
             "es_serializado": m.es_serializado}
            for m in MaterialCatalogo.objects.filter(org=org, activo=True)
        ]
        return Response({"materiales": filas})


class EntradasView(APIView):
    """``POST`` material que entra al sistema: una compra, o un equipo retirado."""

    permission_classes = [IsCampoAuthenticated]

    def post(self, request):
        _exigir_inventario(request)
        org = request.profile.org
        try:
            material = _material(org, request.data.get("material"))
            destino = _ubicacion(org, request.data.get("ubicacion_destino"))
            cantidad = _decimal(request.data.get("cantidad") or 0, "cantidad")
        except ValueError as e:
            return Response({"detail": str(e)}, status=status.HTTP_400_BAD_REQUEST)

        try:
            mov = inv.registrar_entrada(
                org=org, material=material, cantidad=cantidad,
                ubicacion_destino=destino,
                serie=(request.data.get("serie") or "").strip(),
                origen_ref=(request.data.get("origen_ref") or "").strip(),
                profile=request.profile,
            )
        except inv.DespachoInvalido as e:
            return Response({"detail": str(e)}, status=status.HTTP_400_BAD_REQUEST)

        return Response({
            "movimiento": str(mov.id),
            "existencia": str(inv.existencia(destino, material)
                              .quantize(inv.PRECISION)),
        }, status=status.HTTP_201_CREATED)


class DespachosView(APIView):
    """``POST`` el kit que sale de la bodega hacia un tecnico.

    El eslabon que faltaba: hasta ahora `KitView` solo tenia `get`, asi que nadie
    podia crear una entrega y el modulo entero colgaba de una tabla que nada
    llenaba.
    """

    permission_classes = [IsCampoAuthenticated]

    def post(self, request):
        _exigir_inventario(request)
        org = request.profile.org

        destino_id = request.data.get("profile_destino")
        tecnico = Profile.objects.filter(org=org, id=destino_id).first()
        if tecnico is None:
            return Response({"detail": "Esa persona no esta en esta empresa."},
                            status=status.HTTP_404_NOT_FOUND)

        try:
            origen = _ubicacion(org, request.data.get("ubicacion_origen"))
            lineas = []
            for cruda in (request.data.get("lineas") or []):
                lineas.append({
                    "material": _material(org, cruda.get("material")),
                    "cantidad": cruda.get("cantidad") or 0,
                    "serie": (cruda.get("serie") or "").strip(),
                })
        except ValueError as e:
            return Response({"detail": str(e)}, status=status.HTTP_400_BAD_REQUEST)

        try:
            entrega, movs = inv.despachar(
                org=org, ubicacion_origen=origen, profile_destino=tecnico,
                lineas=lineas, despachado_por=request.profile,
                acta=(request.data.get("acta") or "").strip(),
                notas=(request.data.get("notas") or "").strip(),
            )
        except inv.DespachoInvalido as e:
            # 409 y no 400: no es un formulario mal llenado, es que el estado del
            # inventario no permite ese despacho AHORA. La distincion le dice a
            # la pantalla si corregir el dato o mirar donde esta el aparato.
            return Response({"detail": str(e)}, status=status.HTTP_409_CONFLICT)

        return Response({
            "entrega": str(entrega.id),
            "acta": entrega.acta,
            "movimientos": [str(m.id) for m in movs],
        }, status=status.HTTP_201_CREATED)


class DevolucionesView(APIView):
    """``POST`` lo que un tecnico devuelve a la bodega."""

    permission_classes = [IsCampoAuthenticated]

    def post(self, request):
        _exigir_inventario(request)
        org = request.profile.org

        tecnico = Profile.objects.filter(
            org=org, id=request.data.get("profile_origen")
        ).first()
        if tecnico is None:
            return Response({"detail": "Esa persona no esta en esta empresa."},
                            status=status.HTTP_404_NOT_FOUND)

        try:
            destino = _ubicacion(org, request.data.get("ubicacion_destino"))
            lineas = [
                {"material": _material(org, c.get("material")),
                 "cantidad": c.get("cantidad") or 0,
                 "serie": (c.get("serie") or "").strip(),
                 # `esperado` LLEGA AL SERVICIO, y antes se perdia aca.
                 #
                 # El servicio lo usa para abrir una incidencia por lo que falta;
                 # esta vista armaba la linea sin el campo, asi que por la API
                 # web NUNCA se abria una: la pantalla lo mandaba, el serializador
                 # lo tiraba, y el resultado era un 201 silencioso sobre una
                 # devolucion que no cuadraba. Medido el 29/09/2026 al portar la
                 # pantalla de Stitch, que pide mostrar esa diferencia.
                 #
                 # Se manda solo si vino: `None` significa "no se sabe cuanto
                 # debia volver", y en ese caso el servicio no supone un faltante.
                 **({"esperado": c["esperado"]}
                    if str(c.get("esperado") or "").strip() else {})}
                for c in (request.data.get("lineas") or [])
            ]
        except ValueError as e:
            return Response({"detail": str(e)}, status=status.HTTP_400_BAD_REQUEST)

        try:
            movs, incidencias = inv.recibir_devolucion(
                org=org, profile_origen=tecnico, ubicacion_destino=destino,
                lineas=lineas, recibida_por=request.profile,
                notas=(request.data.get("notas") or "").strip(),
                # El numero del acta de devolucion, si existe. Es lo que hace
                # idempotente la recepcion: sin el, dos envios del mismo
                # formulario registran dos devoluciones.
                referencia=(request.data.get("referencia") or "").strip(),
            )
        except inv.DespachoInvalido as e:
            return Response({"detail": str(e)}, status=status.HTTP_409_CONFLICT)

        # Las incidencias viajan de vuelta a proposito: quien recibio tiene que
        # VER que quedo una diferencia abierta, no enterarse despues. Un 201
        # silencioso sobre una devolucion que no cuadra es exactamente esconder
        # lo que falta.
        return Response({
            "movimientos": [str(m.id) for m in movs],
            # Cada incidencia viaja con el par de numeros que la origino, para que
            # la pantalla pueda mostrar "esperado 18 / recibido 15 / falta 3" sin
            # tener que leerlo del texto del motivo.
            "incidencias": [
                {"id": str(i.id), "material": i.material.codigo,
                 "cantidad": str(i.cantidad), "motivo": i.motivo,
                 **_numeros_de(i, lineas)}
                for i in incidencias
            ],
        }, status=status.HTTP_201_CREATED)


class HistoriaDeSerieView(APIView):
    """``GET /api/campo/inventario/serie/<serie>/``

    La pregunta que justifica el modulo entero: esta ONT, quien la tuvo, donde
    esta, cuando salio y por que. Con un solo libro es una consulta.
    """

    permission_classes = [IsCampoAuthenticated]

    def get(self, request, serie):
        org = request.profile.org
        serie = (serie or "").strip()
        activos = ActivoSerializado.objects.filter(org=org, serie=serie)
        if not activos.exists():
            # SIN DISTINGUIR MAYUSCULAS (04/12): la pantalla muestra el campo
            # en mayusculas pero manda lo que se tipeo, asi que «hwtc…» daba
            # «no esta en el sistema» con el aparato en la bodega.
            activos = ActivoSerializado.objects.filter(org=org, serie__iexact=serie)
        if not activos.exists():
            # Y si no esta, las que se le parecen: quien tiene el aparato en la
            # mano suele leer los ultimos digitos de la etiqueta, no los doce.
            parecidas = []
            if len(serie) >= 4:
                parecidas = [
                    {"serie": a.serie, "material": a.material.nombre}
                    for a in ActivoSerializado.objects.filter(
                        org=org, serie__icontains=serie
                    ).select_related("material").order_by("serie")[:8]
                ]
            return Response(
                {"detail": "No hay ningun aparato con esa serie en esta empresa.",
                 "parecidas": parecidas},
                status=status.HTTP_404_NOT_FOUND,
            )

        salida = []
        for activo in activos.select_related("material"):
            pos = inv.posicion_de(activo)
            recalc, _ = inv.posicion_recalculada(activo)
            salida.append({
                "serie": activo.serie,
                "material": {"codigo": activo.material.codigo,
                             "nombre": activo.material.nombre},
                "donde_esta": pos.ubicacion.nombre if (pos and pos.ubicacion)
                              else "fuera de custodia",
                # Se expone a proposito: si el indice y el libro no coinciden, la
                # pantalla lo tiene que poder decir en vez de elegir uno.
                "cuadra_con_el_libro": (
                    (pos.ubicacion_id if pos else None)
                    == (recalc.id if recalc else None)
                ),
                "historia": inv.historia_de(org, activo.material, activo.serie),
            })
        return Response({"activos": salida})


class MaterialesView(APIView):
    """``GET`` el catalogo completo · ``POST`` un material nuevo.

    Es el MAESTRO del catalogo, y contesta otra pregunta que las existencias:
    "que cosas maneja esta empresa" en vez de "cuanto hay y donde".

    A diferencia de `CatalogoView` --que sirve los desplegables y devuelve solo
    los activos-- esta ruta devuelve TODO, incluidos los dados de baja, porque
    administrarlos es justamente para lo que existe.
    """

    permission_classes = [IsCampoAuthenticated]

    def get(self, request):
        org = request.profile.org
        return Response({"materiales": cat.materiales_de(org)})

    def post(self, request):
        _exigir_inventario(request)
        try:
            m = cat.crear_material(
                org=request.profile.org,
                codigo=request.data.get("codigo"),
                nombre=request.data.get("nombre"),
                clase=request.data.get("clase") or "",
                unidad=request.data.get("unidad") or "",
                categoria=request.data.get("categoria") or "",
                se_entrega_de_a=request.data.get("se_entrega_de_a"),
            )
        except cat.MaterialInvalido as e:
            # 409 y no 400: el dato esta bien escrito; lo que no se puede es
            # tener dos materiales con el mismo codigo en la misma empresa.
            return Response({"detail": str(e)}, status=status.HTTP_409_CONFLICT)
        return Response({"id": str(m.id), "codigo": m.codigo},
                        status=status.HTTP_201_CREATED)


class MaterialView(APIView):
    """``PATCH`` corrige un material o lo da de baja.

    NO HAY DELETE, Y NO ES UN OLVIDO. Un material con historial no se puede
    borrar sin romper el libro: sus movimientos lo referencian y esos movimientos
    son lo que explica una existencia. Dar de baja lo saca de las operaciones
    nuevas y lo deja intacto en los registros viejos.
    """

    permission_classes = [IsCampoAuthenticated]

    def patch(self, request, pk):
        _exigir_inventario(request)
        org = request.profile.org
        material = MaterialCatalogo.objects.filter(org=org, id=pk).first()
        if material is None:
            # 404 y no 403: un material de otra empresa no existe para esta. Que
            # la respuesta no distinga entre "no esta" y "es de otro" es lo que
            # evita que alguien averigue los codigos ajenos probando.
            raise Http404("Ese material no existe en esta empresa.")

        try:
            cat.editar_material(
                material,
                codigo=request.data.get("codigo"),
                nombre=request.data.get("nombre"),
                clase=request.data.get("clase"),
                unidad=request.data.get("unidad"),
                categoria=request.data.get("categoria"),
                activo=request.data.get("activo"),
                se_entrega_de_a=request.data.get("se_entrega_de_a"),
            )
        except cat.MaterialInvalido as e:
            return Response({"detail": str(e)}, status=status.HTTP_409_CONFLICT)

        return Response({
            "id": str(material.id),
            "codigo": material.codigo,
            "activo": material.activo,
            "tiene_movimientos": cat.tiene_movimientos(material),
        })


class MaterialFichaView(APIView):
    """``GET /api/campo/inventario/materiales/<id>/ficha/``

    Lo que la ficha lateral de Existencias muestra y la matriz no sabe: los
    ultimos movimientos (quien, de donde, a donde, para que orden) y lo que
    esta apartado. Lectura, como las existencias: la ve cualquiera de campo.
    """

    permission_classes = [IsCampoAuthenticated]

    def get(self, request, pk):
        org = request.profile.org
        material = MaterialCatalogo.objects.filter(org=org, id=pk).first()
        if material is None:
            # Igual que en MaterialView: de otra empresa es «no existe».
            raise Http404("No hay ningun material con ese id en esta empresa.")
        return Response(inv.ficha_de_material(org, material))


class MaterialImagenView(APIView):
    """``POST`` pone o reemplaza la foto de un material · ``DELETE`` la quita.

    ACA SI HAY DELETE, Y NO CONTRADICE LO ANTERIOR. Lo que no se borra es el
    material --sus movimientos lo referencian y son los que explican una
    existencia--; la foto es ilustrativa y quitarla no deja ningun registro sin
    sentido.

    Va por su propia ruta y no dentro del PATCH porque una subida es multipart y
    el resto del formulario es JSON: mezclarlas obligaria a que toda edicion de
    nombre viajara como multipart.
    """

    permission_classes = [IsCampoAuthenticated]

    def _material(self, request, pk):
        m = MaterialCatalogo.objects.filter(org=request.profile.org, id=pk).first()
        if m is None:
            raise Http404("Ese material no existe en esta empresa.")
        return m

    def get(self, request, pk):
        """Sirve la foto a quien tiene sesion en esta empresa.

        No se publica en `/media/`: ese prefijo solo existe en desarrollo y una
        foto del catalogo es un dato de la empresa como cualquier otro.
        """
        material = self._material(request, pk)
        archivo = cat.leer_imagen(material)
        if archivo is None:
            raise Http404("Este material no tiene foto.")
        ruta, tipo = archivo
        from django.http import FileResponse
        return FileResponse(open(ruta, "rb"), content_type=tipo)

    def post(self, request, pk):
        _exigir_inventario(request)
        material = self._material(request, pk)
        archivo = request.FILES.get("imagen")
        if archivo is None:
            return Response({"detail": "No llego ningun archivo."},
                            status=status.HTTP_400_BAD_REQUEST)
        try:
            cat.guardar_imagen(
                material,
                nombre=archivo.name,
                contenido=archivo.read(),
                mime=archivo.content_type,
            )
        except cat.MaterialInvalido as e:
            return Response({"detail": str(e)}, status=status.HTTP_409_CONFLICT)
        return Response({"id": str(material.id),
                         "tiene_imagen": cat.tiene_imagen(material)})

    def delete(self, request, pk):
        _exigir_inventario(request)
        material = self._material(request, pk)
        cat.quitar_imagen(material)
        return Response({"id": str(material.id), "tiene_imagen": False})
