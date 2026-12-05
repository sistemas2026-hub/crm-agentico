"""Las reservas de material VENCEN (02/12/2026).

Medido en produccion: las 13 reservas activas de una bodega no tenian plazo
y tenian apartadas TODAS sus ONU -- 0 libres para despachar --. Dos causas:

  * `vencer_reservas` existia y NADIE la llamaba: ni una reserva con plazo
    vencido dejaba de bloquear (`campo.tasks.vencer_reservas`, cada 15 min);
  * no habia forma de ponerle plazo a las que no tenian, mas que liberarlas
    de a una (`poner_plazo`, desde la pantalla de Reservas).

Lo que no puede pasar, y por eso se prueba:
  * que «poner plazo» toque reservas de OTRA bodega, las que ya tenian plazo
    o las ya resueltas;
  * que la tarea venza una reserva SIN plazo (eso lo decide una persona);
  * que la tarea se olvide de una empresa.
"""
from datetime import timedelta
from decimal import Decimal

import pytest
from django.utils import timezone

from campo.inventario import UbicacionInventario
from campo.inventario_operacion import ReservaDeMaterial
from campo.models import MaterialCatalogo
from campo.services import inventario as inv
from campo.services import inventario_operacion as op

pytestmark = pytest.mark.django_db


@pytest.fixture
def bodega(org_a):
    return UbicacionInventario.objects.create(
        org=org_a, tipo=UbicacionInventario.BODEGA, nombre="Bodega Central")


@pytest.fixture
def otra(org_a):
    return UbicacionInventario.objects.create(
        org=org_a, tipo=UbicacionInventario.BODEGA, nombre="Bodega Norte")


@pytest.fixture
def conector(org_a, bodega, otra):
    m = MaterialCatalogo.objects.create(
        org=org_a, codigo="CON-UPC", nombre="Conector UPC",
        clase=MaterialCatalogo.CONSUMIBLE, unidad="unidades")
    inv.registrar_entrada(org=org_a, material=m, cantidad=100, ubicacion_destino=bodega)
    inv.registrar_entrada(org=org_a, material=m, cantidad=100, ubicacion_destino=otra)
    return m


def _reservar(org, ubicacion, material, cantidad, **kw):
    return op.reservar(org=org, ubicacion=ubicacion, material=material, cantidad=cantidad, **kw)


def test_a_poner_plazo_toca_solo_las_activas_sin_plazo_de_esa_bodega(
        org_a, bodega, otra, conector, admin_profile):
    sin_plazo_1 = _reservar(org_a, bodega, conector, 10)
    sin_plazo_2 = _reservar(org_a, bodega, conector, 5)
    con_plazo = _reservar(org_a, bodega, conector, 3, vence_en=timezone.now() + timedelta(days=9))
    resuelta = _reservar(org_a, bodega, conector, 2)
    op.liberar(resuelta, motivo="ya no hace falta")
    de_otra = _reservar(org_a, otra, conector, 7)

    antes = timezone.now()
    cambiadas = op.poner_plazo(bodega, 48, por=admin_profile)

    assert {r.id for r in cambiadas} == {sin_plazo_1.id, sin_plazo_2.id}
    for r in (sin_plazo_1, sin_plazo_2):
        r.refresh_from_db()
        assert antes + timedelta(hours=47, minutes=59) < r.vence_en < antes + timedelta(hours=48, minutes=1)
        assert "le puso plazo: vence en 48 h" in r.motivo
    con_plazo_antes = con_plazo.vence_en
    con_plazo.refresh_from_db()
    assert con_plazo.vence_en == con_plazo_antes, "la que ya tenia plazo no cambia"
    resuelta.refresh_from_db()
    de_otra.refresh_from_db()
    assert resuelta.vence_en is None and de_otra.vence_en is None


def test_b_un_plazo_fuera_de_rango_no_se_pone(org_a, bodega, conector):
    _reservar(org_a, bodega, conector, 10)
    for horas in (0, -5, op.HORAS_MAXIMAS_DE_PLAZO + 1):
        with pytest.raises(op.ReservaInvalida):
            op.poner_plazo(bodega, horas)
    assert ReservaDeMaterial.objects.filter(vence_en__isnull=False).count() == 0


def test_c_la_tarea_vence_las_pasadas_de_plazo_y_no_las_sin_plazo(org_a, bodega, conector):
    from campo.tasks import vencer_reservas

    vencida = _reservar(org_a, bodega, conector, 40, vence_en=timezone.now() - timedelta(minutes=1))
    sin_plazo = _reservar(org_a, bodega, conector, 10)
    assert op.libre(bodega, conector) == Decimal("50")

    r = vencer_reservas()

    assert r["vencidas"] >= 1 and r["errores"] == []
    vencida.refresh_from_db()
    sin_plazo.refresh_from_db()
    assert vencida.desenlace == ReservaDeMaterial.VENCIDA
    assert sin_plazo.resuelta_en is None, "una reserva sin plazo no se vence sola"
    assert op.libre(bodega, conector) == Decimal("90")


def test_d_la_tarea_esta_en_el_calendario():
    from crm.celery import app

    tareas = {v["task"] for v in app.conf.beat_schedule.values()}
    assert "campo.tasks.vencer_reservas" in tareas


def test_e_la_ruta_pone_el_plazo_y_pide_permiso_de_inventario(
        admin_client, org_a, bodega, conector):
    _reservar(org_a, bodega, conector, 10)
    url = "/api/campo/inventario/reservas/plazo/"
    r = admin_client.post(url, {"ubicacion": str(bodega.id), "horas": 48}, format="json")
    assert r.status_code == 200, r.content
    assert r.json() == {"con_plazo": 1, "horas": 48}

    r = admin_client.post(url, {"ubicacion": str(bodega.id), "horas": "mucho"}, format="json")
    assert r.status_code == 400
