"""
================================================================================
 ARRANCAR EL INVENTARIO EN LIMPIO  --  04/12/2026
================================================================================
`manage.py arrancar_inventario`: deja en cero el inventario de UNA organizacion
para cargar las cantidades reales. Se arma un inventario de prueba que pasa por
todas las tablas --entrada, compra, despacho con serie, consumo en una orden,
devolucion, reserva, conteo cerrado, pedido a bodega-- y se afirma sobre el
EFECTO:

  S  sin --aplicar no borra nada, y dice que borraria y que conserva.
  C  --aplicar sin el nombre exacto de la organizacion no borra nada.
  A  con --aplicar: todo en cero, y se conserva catalogo, ubicaciones,
     plantillas, proveedores y la orden misma.
  R  despues se puede cargar lo real: la MISMA serie de prueba entra de nuevo
     y un conteo sobre cero deja la existencia inicial.
  N  no toca a otra organizacion.

    pytest campo/tests/test_arrancar_inventario.py
================================================================================
"""
import io
from decimal import Decimal

import pytest
from django.core.management import CommandError, call_command

from campo.inventario import ActivoSerializado, UbicacionDeActivo, UbicacionInventario
from campo.inventario_operacion import (
    Compra,
    ConteoFisico,
    PlantillaDeKit,
    Proveedor,
    ReservaDeMaterial,
)
from campo.models import (
    ActaDeDevolucion,
    EntregaDeKit,
    MaterialCatalogo,
    MovimientoDeMaterial,
    OrdenTrabajo,
    WorkType,
    WorkTypeVersion,
)
from campo.pedidos import PedidoDeMaterial
from campo.services import inventario as inv
from campo.services import inventario_operacion as op
from campo.services.materiales import registrar_movimiento

pytestmark = pytest.mark.django_db


def _materiales(org):
    conector = MaterialCatalogo.objects.create(
        org=org, codigo="CON-UPC", nombre="Conector UPC",
        clase=MaterialCatalogo.CONSUMIBLE, unidad="unidades")
    onu = MaterialCatalogo.objects.create(
        org=org, codigo="ONU-WIFI", nombre="ONU WIFI",
        clase=MaterialCatalogo.SERIALIZADO, unidad="unidades")
    return conector, onu


def _inventario_de_prueba(org, tecnico):
    """Un poco de todo, como lo que dejaron las pruebas en produccion."""
    bodega = UbicacionInventario.objects.create(
        org=org, tipo=UbicacionInventario.BODEGA, nombre="Bodega Central")
    UbicacionInventario.objects.create(
        org=org, tipo=UbicacionInventario.VEHICULO, nombre="Camioneta 1")
    conector, onu = _materiales(org)
    proveedor = Proveedor.objects.create(org=org, nombre="Distribuidora Ejemplo")
    op.guardar_plantilla(org=org, nombre="Kit instalación",
                         lineas=[{"material": conector, "cantidad": 10}])
    wt = WorkType.objects.create(org=org, codigo="ftth", nombre="Instalacion")
    v = WorkTypeVersion.objects.create(
        work_type=wt, version=1, schema_version=1, estado=WorkTypeVersion.PUBLICADA,
        esquema={"pasos": [], "campos": [], "evidencias": []})
    orden = OrdenTrabajo.objects.create(org=org, numero=4832, tipo_trabajo_version=v,
                                        estado_operativo=OrdenTrabajo.ASIGNADA)

    inv.registrar_entrada(org=org, material=conector, cantidad=100, ubicacion_destino=bodega)
    op.registrar_compra(org=org, ubicacion_destino=bodega, proveedor=proveedor,
                        lineas=[{"material": onu, "cantidad": 1, "serie": "PRUEBA-S1",
                                 "costo_unitario": 90000},
                                {"material": onu, "cantidad": 1, "serie": "PRUEBA-S2",
                                 "costo_unitario": 90000}])
    inv.despachar(org=org, ubicacion_origen=bodega, profile_destino=tecnico, acta="K-1",
                  lineas=[{"material": conector, "cantidad": 30},
                          {"material": onu, "serie": "PRUEBA-S1"}])
    registrar_movimiento(org=org, profile=tecnico, material=conector,
                         tipo=MovimientoDeMaterial.CONSUMO, cantidad=5,
                         idempotency_key="c-1", orden=orden)
    inv.recibir_devolucion(org=org, profile_origen=tecnico, ubicacion_destino=bodega,
                           lineas=[{"material": conector, "cantidad": 20}])
    op.reservar(org=org, ubicacion=bodega, material=conector, cantidad=4, orden=orden)
    conteo = op.abrir_conteo(org=org, ubicacion=bodega)
    op.anotar_conteo(conteo, material=conector, cantidad=80)
    op.cerrar_conteo(conteo)
    PedidoDeMaterial.objects.create(org=org, profile=tecnico, material=conector,
                                    cantidad=10, idempotency_key="p-1")
    #  El acta del cierre de jornada: la deja el telefono, no la bodega.
    ActaDeDevolucion.objects.create(org=org, profile=tecnico, jornada="2026-11-20")
    return {"bodega": bodega, "conector": conector, "onu": onu, "orden": orden}


def _correr(org, *extra):
    salida = io.StringIO()
    call_command("arrancar_inventario", "--org", str(org.id), *extra, stdout=salida)
    return salida.getvalue()


def _hechos(org) -> dict:
    return {
        "movimientos": MovimientoDeMaterial.objects.filter(org=org).count(),
        "series": ActivoSerializado.objects.filter(org=org).count(),
        "indices": UbicacionDeActivo.objects.filter(activo__org=org).count(),
        "reservas": ReservaDeMaterial.objects.filter(org=org).count(),
        "conteos": ConteoFisico.objects.filter(org=org).count(),
        "compras": Compra.objects.filter(org=org).count(),
        "actas": EntregaDeKit.objects.filter(org=org).count(),
        "devoluciones": ActaDeDevolucion.objects.filter(org=org).count(),
        "pedidos": PedidoDeMaterial.objects.filter(org=org).count(),
    }


@pytest.fixture
def escenario(org_a, user_profile):
    return _inventario_de_prueba(org_a, user_profile)


def test_s_el_simulacro_no_borra_y_dice_que_haria(org_a, escenario):
    antes = _hechos(org_a)
    assert all(antes.values()), antes  # el escenario toca todas las tablas

    salida = _correr(org_a)

    assert _hechos(org_a) == antes
    assert "SIMULACRO" in salida
    assert "#4832" in salida
    assert "Bodega Central (bodega)" in salida
    assert "materiales del catálogo: 2" in salida
    assert f'--confirmo "{org_a.name}"' in salida


@pytest.mark.parametrize("confirmo", [None, "", "otra empresa"])
def test_c_sin_el_nombre_exacto_no_borra(org_a, escenario, confirmo):
    antes = _hechos(org_a)
    extra = ["--aplicar"] + ([] if confirmo is None else ["--confirmo", confirmo])

    with pytest.raises(CommandError, match="nombre exacto"):
        _correr(org_a, *extra)

    assert _hechos(org_a) == antes


def test_a_aplicar_deja_todo_en_cero_y_conserva_la_configuracion(org_a, escenario):
    _correr(org_a, "--aplicar", "--confirmo", org_a.name)

    assert not any(_hechos(org_a).values()), _hechos(org_a)
    assert inv.saldos_de(escenario["bodega"]) == {}
    #  Lo que se armo a mano sigue ahi.
    assert MaterialCatalogo.objects.filter(org=org_a).count() == 2
    assert UbicacionInventario.objects.filter(org=org_a).count() == 3  # + la custodia
    assert PlantillaDeKit.objects.filter(org=org_a).count() == 1
    assert Proveedor.objects.filter(org=org_a).count() == 1
    #  La orden no se toca: pierde solo el registro de material.
    assert OrdenTrabajo.objects.filter(pk=escenario["orden"].pk).exists()
    #  Una segunda vez no tiene nada que hacer.
    assert "ya está en cero" in _correr(org_a, "--aplicar", "--confirmo", org_a.name)


def test_r_despues_se_carga_lo_real(org_a, escenario):
    _correr(org_a, "--aplicar", "--confirmo", org_a.name)
    bodega, conector, onu = escenario["bodega"], escenario["conector"], escenario["onu"]

    #  La serie que se uso para probar es la de un equipo de verdad: entra.
    inv.registrar_entrada(org=org_a, material=onu, cantidad=1, ubicacion_destino=bodega,
                          serie="PRUEBA-S1")
    #  Un conteo sobre cero deja la existencia inicial.
    conteo = op.abrir_conteo(org=org_a, ubicacion=bodega)
    op.anotar_conteo(conteo, material=conector, cantidad=250)
    op.cerrar_conteo(conteo)

    assert inv.existencia(bodega, conector) == Decimal("250")
    assert inv.existencia(bodega, onu) == Decimal("1")


def test_n_no_toca_otra_organizacion(org_a, org_b, escenario, django_user_model):
    from common.models import Profile

    u = django_user_model.objects.create_user(email="tecnico-b@test.com", password="x1234567")
    tecnico_b = Profile.objects.create(user=u, org=org_b, role="USER", is_active=True)
    _inventario_de_prueba(org_b, tecnico_b)
    antes_b = _hechos(org_b)

    _correr(org_a, "--aplicar", "--confirmo", org_a.name)

    assert _hechos(org_b) == antes_b
    assert not any(_hechos(org_a).values())
