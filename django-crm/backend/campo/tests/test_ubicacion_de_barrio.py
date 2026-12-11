# -*- coding: utf-8 -*-
# ruff: noqa: F811 -- los fixtures se importan de otras pruebas y se usan como parámetros
"""LA UBICACIÓN DE CADA BARRIO (11/12/2026). El usuario, al ver el mapa: «yo
quería poner las coordenadas de un barrio, y el supervisor lee el barrio del
cliente y lo agrega a la región o burbuja del barrio». Aprobado el mismo día.

  A  PONERLA -- la escribe gestión, una por barrio y empresa, normalizada.
  B  EN EL MAPA -- cada barrio trae su ubicación, y en él cuentan todos sus
     tickets (también los en espera sin coordenadas propias).
  C  QUIÉN -- solo gestión, solo su empresa.
"""
import pytest

from campo import mapa_de_tickets as M
from campo.tests.test_mapa_de_tickets import orden_de, sin_cola, version  # noqa: F401
from campo.zonas import UbicacionDeBarrio

pytestmark = pytest.mark.django_db

URL = "/api/campo/ubicacion-de-barrio/"


def _poner(cliente, **cuerpo):
    return cliente.put(URL, cuerpo, format="json")


# =========================================================================== #
#  A. Ponerla
# =========================================================================== #
def test_a1_se_pone_y_se_cambia_una_por_barrio_y_normalizada(admin_client, org_a):
    assert _poner(admin_client, barrio="villa  sol", lat=10.9, lng=-74.8).status_code == 200
    assert _poner(admin_client, barrio="VILLA SOL", lat=10.91, lng=-74.81).status_code == 200
    filas = list(UbicacionDeBarrio.objects.filter(org=org_a))
    assert len(filas) == 1
    assert filas[0].localidad == "VILLA SOL" and (filas[0].lat, filas[0].lng) == (10.91, -74.81)


def test_a2_sin_coordenadas_se_quita(admin_client, org_a):
    _poner(admin_client, barrio="VILLA SOL", lat=10.9, lng=-74.8)
    assert _poner(admin_client, barrio="VILLA SOL", lat=None, lng=None).status_code == 200
    assert not UbicacionDeBarrio.objects.filter(org=org_a).exists()


@pytest.mark.parametrize("cuerpo", [
    {"barrio": "", "lat": 10.9, "lng": -74.8},
    {"barrio": "VILLA SOL", "lat": 95, "lng": -74.8},
    {"barrio": "VILLA SOL", "lat": 10.9, "lng": -200},
    {"barrio": "VILLA SOL", "lat": "diez", "lng": -74.8},
    {"barrio": "VILLA SOL", "lat": 10.9},
    {"barrio": "VILLA SOL", "lat": True, "lng": -74.8},
])
def test_a3_lo_que_no_es_una_ubicacion_se_rechaza(admin_client, org_a, cuerpo):
    assert _poner(admin_client, **cuerpo).status_code == 400
    assert not UbicacionDeBarrio.objects.filter(org=org_a).exists()


# =========================================================================== #
#  B. En el mapa
# =========================================================================== #
def test_b1_el_barrio_trae_su_ubicacion_y_cuenta_todos_sus_tickets(
        admin_client, orden_de, monkeypatch, org_a):
    UbicacionDeBarrio.objects.create(org=org_a, localidad="VILLA SOL", lat=10.9, lng=-74.8)
    orden_de(barrio="Villa Sol", lat=None, lng=None)
    monkeypatch.setattr(M, "_casos_en_espera", lambda org: [{"barrio": "VILLA SOL", "numero": "Ticket 1"}])
    d = admin_client.get("/api/campo/mapa-de-tickets/").json()
    b = next(x for x in d["barrios"] if x["barrio"] == "VILLA SOL")
    assert b["ubicacion"] == {"lat": 10.9, "lng": -74.8}
    assert b["despachados"] == 1 and b["en_espera"] == 1


def test_b2_sin_ubicacion_cargada_lo_dice(admin_client, orden_de, sin_cola):
    orden_de(barrio="LAS MORAS")
    b = next(x for x in admin_client.get("/api/campo/mapa-de-tickets/").json()["barrios"]
             if x["barrio"] == "LAS MORAS")
    assert b["ubicacion"] is None


# =========================================================================== #
#  C. Quién
# =========================================================================== #
def test_c1_solo_gestion(user_client, org_a):
    assert _poner(user_client, barrio="VILLA SOL", lat=10.9, lng=-74.8).status_code == 403
    assert not UbicacionDeBarrio.objects.filter(org=org_a).exists()


def test_c2_la_de_otra_empresa_no_cuenta(admin_client, orden_de, org_b, sin_cola):
    UbicacionDeBarrio.objects.create(org=org_b, localidad="VILLA SOL", lat=1.0, lng=1.0)
    orden_de(barrio="VILLA SOL")
    b = next(x for x in admin_client.get("/api/campo/mapa-de-tickets/").json()["barrios"]
             if x["barrio"] == "VILLA SOL")
    assert b["ubicacion"] is None


# =========================================================================== #
#  D. El contorno del barrio, dibujado a mano (aprobado el 11/12/2026)
# =========================================================================== #
#  El usuario, mostrando cómo Google Maps marca Villa Sol: «cómo se hace para
#  que se ponga la región así». Eligió dibujarlo a mano en la pantalla.
CONTORNO = [[10.90, -74.80], [10.90, -74.78], [10.88, -74.78], [10.88, -74.80]]


def test_d1_se_guarda_el_contorno_y_sin_ubicacion_se_toma_su_centro(admin_client, org_a):
    assert _poner(admin_client, barrio="VILLA SOL", contorno=CONTORNO).status_code == 200
    u = UbicacionDeBarrio.objects.get(org=org_a, localidad="VILLA SOL")
    assert u.contorno == CONTORNO
    assert (u.lat, u.lng) == (pytest.approx(10.89), pytest.approx(-74.79))


def test_d2_dibujar_no_mueve_una_ubicacion_ya_puesta(admin_client, org_a):
    _poner(admin_client, barrio="VILLA SOL", lat=10.895, lng=-74.785)
    _poner(admin_client, barrio="VILLA SOL", contorno=CONTORNO)
    u = UbicacionDeBarrio.objects.get(org=org_a, localidad="VILLA SOL")
    assert (u.lat, u.lng) == (10.895, -74.785) and u.contorno == CONTORNO


def test_d3_borrar_el_dibujo_deja_la_ubicacion(admin_client, org_a):
    _poner(admin_client, barrio="VILLA SOL", lat=10.895, lng=-74.785, contorno=CONTORNO)
    assert _poner(admin_client, barrio="VILLA SOL", contorno=[]).status_code == 200
    u = UbicacionDeBarrio.objects.get(org=org_a, localidad="VILLA SOL")
    assert u.contorno == [] and (u.lat, u.lng) == (10.895, -74.785)


@pytest.mark.parametrize("contorno", [
    [[10.9, -74.8], [10.8, -74.7]],                       # dos puntos: no es una zona
    [[10.9, -74.8], [10.8, -74.7], [95, -74.7]],          # una latitud imposible
    [[10.9, -74.8], [10.8, -74.7], ["a", "b"]],
    [[10.9, -74.8]] * 201,                                 # demasiados puntos
    "no es una lista",
])
def test_d4_un_contorno_que_no_es_una_zona_se_rechaza(admin_client, org_a, contorno):
    assert _poner(admin_client, barrio="VILLA SOL", contorno=contorno).status_code == 400
    assert not UbicacionDeBarrio.objects.filter(org=org_a).exists()


def test_d5_el_mapa_trae_el_contorno(admin_client, orden_de, sin_cola, org_a):
    UbicacionDeBarrio.objects.create(org=org_a, localidad="VILLA SOL", lat=10.89, lng=-74.79,
                                     contorno=CONTORNO)
    orden_de(barrio="VILLA SOL")
    b = next(x for x in admin_client.get("/api/campo/mapa-de-tickets/").json()["barrios"]
             if x["barrio"] == "VILLA SOL")
    assert b["contorno"] == CONTORNO
