"""Programacion se lee con POCAS consultas (01/12/2026).

    pytest campo/tests/test_programacion_lee_poco.py

Medido en produccion: Programacion tardaba 15-18 s y Despacho 8-10 s. Con la
base lejos del servidor (~18 ms por viaje), lo que pesa no es lo que se
calcula sino CUANTAS veces se le pregunta a la base. Aca queda fijado lo que
se corrigio:

  - `destinatarios` sobre una jornada traida con `con_destinatarios` no vuelve
    a la base (antes: dos consultas por jornada, tres veces por visita, desde
    tres lugares que cargaban las jornadas cada uno por su lado);
  - sin la precarga sigue funcionando igual, para quien la llame suelta;
  - el material del dia ya no vuelve a armar TODO el dia publicado para sumar
    prioridades (antes: unas cien consultas de mas por visita), y el peso que
    le sale es el mismo.
"""

import datetime as dt

import pytest

from campo import dia_publicado
from campo import material_del_dia as M
from campo.cuadrillas import Cuadrilla, JornadaDeCuadrilla, con_destinatarios, destinatarios
from campo.models import AsignacionTrabajo, OrdenTrabajo, WorkType, WorkTypeVersion

pytestmark = pytest.mark.django_db

HOY = dt.date(2026, 12, 1)


@pytest.fixture
def lider(org_a, django_user_model):
    from common.models import Profile

    u = django_user_model.objects.create_user(email="lider@test.com", password="x1234567")
    return Profile.objects.create(user=u, org=org_a, role="USER", is_active=True)


@pytest.fixture
def version(org_a):
    wt = WorkType.objects.create(org=org_a, codigo="sop", nombre="Soporte",
                                 labor="correctivo")
    return WorkTypeVersion.objects.create(work_type=wt, version=1,
                                          estado=WorkTypeVersion.PUBLICADA,
                                          esquema={"campos": []})


def _jornada(org, nombre, lider):
    c = Cuadrilla.objects.create(org=org, nombre=nombre, lider=lider)
    return JornadaDeCuadrilla.objects.create(org=org, cuadrilla=c, fecha=HOY,
                                            labor="correctivo")


def _orden(org, version, numero, de, prioridad):
    o = OrdenTrabajo.objects.create(org=org, numero=numero, tipo_trabajo_version=version,
                                    estado_operativo=OrdenTrabajo.ASIGNADA,
                                    prioridad=prioridad)
    AsignacionTrabajo.objects.create(orden=o, profile=de, rol="tecnico", es_principal=True)
    return o


def _quienes(d) -> list:
    return [r["profile"].id for r in d["reciben"]]


def test_a_destinatarios_no_vuelve_a_la_base_si_la_jornada_vino_completa(
    org_a, lider, django_assert_num_queries
):
    _jornada(org_a, "Cuadrilla 1", lider)
    jornadas = list(con_destinatarios(JornadaDeCuadrilla.objects.filter(org=org_a, fecha=HOY)))

    with django_assert_num_queries(0):
        d = destinatarios(jornadas[0])

    assert _quienes(d) == [lider.id]
    assert d["reciben"][0]["nombre"], "el nombre de la cuenta tambien vino precargado"
    assert d["motivo"] == "ok"


def test_b_sin_la_precarga_dice_exactamente_lo_mismo(org_a, lider):
    j = _jornada(org_a, "Cuadrilla 1", lider)

    suelta = destinatarios(JornadaDeCuadrilla.objects.get(id=j.id))
    completa = destinatarios(list(con_destinatarios(JornadaDeCuadrilla.objects.filter(id=j.id)))[0])

    assert _quienes(suelta) == _quienes(completa) == [lider.id]
    assert suelta["motivo"] == completa["motivo"] == "ok"
    assert suelta["reciben"][0]["nombre"] == completa["reciben"][0]["nombre"]


def test_c_el_material_no_vuelve_a_armar_todo_el_dia_y_pesa_igual(
    org_a, lider, version, monkeypatch
):
    _jornada(org_a, "Cuadrilla 1", lider)
    _orden(org_a, version, 10, lider, "alta")
    _orden(org_a, version, 11, lider, "")
    _orden(org_a, version, 12, lider, "media")

    #  Lo que daba antes, con el dia entero.
    de_antes = {
        c["jornada"]: sum(M.PESO_POR_PRIORIDAD.get(o["prioridad"], M.PESO_SIN_PRIORIDAD)
                          for o in c["ordenes"]
                          if o["estado"] not in ("completada_campo", "cerrada"))
        for c in dia_publicado.del_dia(org_a, HOY, con_revision=False)["cuadrillas"]}
    assert de_antes and all(v > 0 for v in de_antes.values()), "la escena tiene trabajo con peso"

    def no_se_arma(*a, **k):
        raise AssertionError("el material volvio a armar el dia publicado entero")

    monkeypatch.setattr(dia_publicado, "del_dia", no_se_arma)
    p = M.propuesta(org_a, HOY)

    assert {c["jornada"]: c["peso"] for c in p["cuadrillas"]} == de_antes
