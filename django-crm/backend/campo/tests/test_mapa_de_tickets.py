# -*- coding: utf-8 -*-
"""El mapa de barrios del supervisor (11/12/2026). Ver SPEC/objetivos/mapa-de-barrios.md.

El usuario: «poner el nombre del barrio y al lado las coordenadas, y que esa
región se pueda ver en el mapa, así el supervisor sabe organizar por barrios
cercanos y no por dirección»; «todos, y que se diferencie un color despachado
y un color en espera».

  A  QUÉ ES CADA PUNTO -- despachado (con cuadrilla) o en espera; lo terminado no va.
  B  SIN COORDENADAS NO SE INVENTA -- se cuenta en su barrio, no se pone en el centro.
  C  LOS BARRIOS -- centro, envolvente y cuentas, calculados acá.
  D  QUIÉN LO VE Y QUÉ VIAJA -- solo gestión, solo su empresa, sin datos del cliente.
"""
import pytest

from campo import mapa_de_tickets as M
from campo.models import AsignacionTrabajo, OrdenTrabajo, WorkType, WorkTypeVersion

pytestmark = pytest.mark.django_db

URL = "/api/campo/mapa-de-tickets/"


@pytest.fixture
def version(org_a):
    wt = WorkType.objects.create(org=org_a, codigo="soporte_fibra", nombre="Soporte de fibra",
                                 labor="soporte")
    return WorkTypeVersion.objects.create(work_type=wt, version=1, schema_version=1,
                                          estado=WorkTypeVersion.PUBLICADA,
                                          esquema={"campos": [], "evidencias": []})


@pytest.fixture
def orden_de(org_a, version, user_profile):
    numero = [700]

    def _orden(barrio="VILLA ESTADIO", lat=10.91, lng=-74.80, estado=OrdenTrabajo.ASIGNADA,
               con_cuadrilla=True, org=None):
        numero[0] += 1
        o = OrdenTrabajo.objects.create(
            org=org or org_a, numero=numero[0], tipo_trabajo_version=version,
            cliente_nombre="LAURA GOMEZ", cliente_direccion="Cra 21 # 45-12",
            cliente_telefono="3000000000", zona=barrio, gps_lat=lat, gps_lng=lng,
            origen_sistema="wisphub", origen_tipo="ticket", origen_ref=f"#9{numero[0]}",
            estado_operativo=estado, revision=1)
        if con_cuadrilla:
            AsignacionTrabajo.objects.create(orden=o, profile=user_profile,
                                             rol="tecnico_lider", es_principal=True)
        return o

    return _orden


@pytest.fixture
def sin_cola(monkeypatch):
    """Sin casos en la cola de Despacho: cada prueba carga los que necesite."""
    monkeypatch.setattr(M, "_casos_en_espera", lambda org: [])


def _mapa(cliente):
    r = cliente.get(URL)
    assert r.status_code == 200, r.content
    return r.json()


# =========================================================================== #
#  A. Qué es cada punto
# =========================================================================== #
def test_a1_con_cuadrilla_es_despachado_y_sin_cuadrilla_en_espera(orden_de, admin_client, sin_cola):
    orden_de(con_cuadrilla=True)
    orden_de(con_cuadrilla=False, lat=10.92, lng=-74.81)
    tipos = sorted(p["tipo"] for p in _mapa(admin_client)["puntos"])
    assert tipos == ["despachado", "en_espera"]


def test_a2_lo_terminado_o_cancelado_no_va(orden_de, admin_client, sin_cola):
    for estado in (OrdenTrabajo.COMPLETADA_CAMPO, OrdenTrabajo.CERRADA, OrdenTrabajo.CANCELADA):
        orden_de(estado=estado)
    assert _mapa(admin_client)["puntos"] == []


def test_a3_el_barrio_va_normalizado_y_el_caso_de_la_cola_cuenta_en_espera(
        orden_de, admin_client, monkeypatch):
    orden_de(barrio="Villa Estadio")
    monkeypatch.setattr(M, "_casos_en_espera", lambda org: [
        {"barrio": "VILLA ESTADIO", "numero": "Ticket 101112"}])
    d = _mapa(admin_client)
    assert {p["barrio"] for p in d["puntos"]} == {"VILLA ESTADIO"}
    b = next(x for x in d["barrios"] if x["barrio"] == "VILLA ESTADIO")
    assert b["despachados"] == 1 and b["en_espera"] == 1 and b["sin_ubicacion"] == 1


# =========================================================================== #
#  B. Sin coordenadas no se inventa
# =========================================================================== #
def test_b1_sin_coordenadas_no_es_punto_y_se_cuenta_en_su_barrio(orden_de, admin_client, sin_cola):
    orden_de(barrio="LAS MORAS", lat=None, lng=None)
    d = _mapa(admin_client)
    assert d["puntos"] == []
    b = next(x for x in d["barrios"] if x["barrio"] == "LAS MORAS")
    assert b["sin_ubicacion"] == 1 and b["centro"] is None and b["despachados"] == 1


def test_b2_sin_barrio_va_en_un_grupo_propio(orden_de, admin_client, sin_cola):
    orden_de(barrio="")
    d = _mapa(admin_client)
    assert any(x["barrio"] == M.SIN_BARRIO for x in d["barrios"])


# =========================================================================== #
#  C. Los barrios: centro, envolvente y cuentas
# =========================================================================== #
def test_c1_centro_y_envolvente_calculados_aca(orden_de, admin_client, sin_cola):
    for lat, lng in ((10.0, -74.0), (10.0, -74.2), (10.2, -74.2), (10.2, -74.0), (10.1, -74.1)):
        orden_de(barrio="SOLEDAD 2000", lat=lat, lng=lng)
    b = next(x for x in _mapa(admin_client)["barrios"] if x["barrio"] == "SOLEDAD 2000")
    assert b["centro"] == {"lat": pytest.approx(10.1), "lng": pytest.approx(-74.1)}
    assert len(b["envolvente"]) == 4, "el punto del medio no es borde"
    assert b["despachados"] == 5


def test_c2_con_uno_o_dos_puntos_no_hay_poligono():
    assert M.envolvente([(10.0, -74.0)]) == [(10.0, -74.0)]
    assert len(M.envolvente([(10.0, -74.0), (10.1, -74.1), (10.0, -74.0)])) == 2


# =========================================================================== #
#  D. Quién lo ve y qué viaja
# =========================================================================== #
def test_d1_solo_gestion(user_client, sin_cola):
    assert user_client.get(URL).status_code == 403


def test_d2_solo_su_empresa(orden_de, admin_client, org_b, sin_cola):
    orden_de(barrio="DE LA OTRA", org=org_b)
    orden_de(barrio="DE ESTA")
    assert {b["barrio"] for b in _mapa(admin_client)["barrios"]} == {"DE ESTA"}


def test_d3_no_viajan_datos_del_cliente(orden_de, admin_client, sin_cola):
    orden_de()
    texto = str(_mapa(admin_client))
    for dato in ("LAURA", "Cra 21", "3000000000"):
        assert dato not in texto


def test_d4_la_cola_de_despacho_se_lee_de_verdad_sin_caer_en_el_error(org_a, caplog):
    #  Sin simular `_casos_en_espera`: con la cola vacía devuelve [] porque no
    #  hay casos, no porque algo reventó (eso dejaría un aviso en el log).
    with caplog.at_level("WARNING", logger="campo.mapa_de_tickets"):
        assert M._casos_en_espera(org_a) == []
    assert "no se pudo leer la cola" not in caplog.text


# =========================================================================== #
#  E. Un punto lejos del resto no estira la zona (el usuario, al ver el mapa)
# =========================================================================== #
#  En el mapa real salían líneas grises cruzándolo: un barrio con uno o dos
#  tickets con coordenadas lejos del grueso estiraba su zona hasta ellos.
def test_e1_un_punto_lejano_queda_en_el_mapa_pero_fuera_de_la_zona_y_del_centro(
        orden_de, admin_client, sin_cola):
    for lat, lng in ((10.900, -74.800), (10.901, -74.801), (10.902, -74.800), (10.901, -74.799)):
        orden_de(barrio="VILLA SOL", lat=lat, lng=lng)
    orden_de(barrio="VILLA SOL", lat=10.990, lng=-74.700)      # ~15 km
    d = _mapa(admin_client)
    b = next(x for x in d["barrios"] if x["barrio"] == "VILLA SOL")
    assert [10.99, -74.7] not in b["envolvente"], "no estira la zona"
    assert b["centro"]["lat"] == pytest.approx(10.901, abs=0.001), "ni corre el centro"
    assert b["lejanos"] == 1
    assert sum(1 for p in d["puntos"] if p["barrio"] == "VILLA SOL") == 5, "pero se ve en el mapa"


def test_e2_un_barrio_parejo_no_pierde_ningun_punto():
    pts = [(10.90, -74.80), (10.91, -74.81), (10.92, -74.80), (10.91, -74.79)]
    assert M.los_del_grueso(pts) == pts
    assert M.los_del_grueso(pts[:3]) == pts[:3], "con pocos puntos no se descarta nada"
