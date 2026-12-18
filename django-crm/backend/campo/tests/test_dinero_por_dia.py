# -*- coding: utf-8 -*-
"""EL DINERO, POR DIA, CON LOS DIAS ANTERIORES (02/12/2026). Ver campo/dinero.py.

El usuario: «en la parte de dinero del tecnico debe ser separado por dia y debe
quedar guardado el registro de dias anteriores».

  A  EL DIA DE UN COBRO -- el de la empresa, no el del servidor; y de donde sale.
  B  LO QUE SE DEBE, POR DIA -- y recibir un dia deja los otros.
  C  EL HISTORIAL -- los dias ya entregados siguen ahi; el rango y sus topes.
  D  POR HTTP -- solo gestion.
"""
import datetime as dt

import pytest

from campo.dinero import RangoInvalido, historial, por_tecnico
from campo.tests.test_dinero_de_los_tecnicos import (  # noqa: F401  (fixtures)
    URL_RECIBIR, _orden, otro_tecnico, version)

pytestmark = pytest.mark.django_db

URL = "/api/campo/dinero/historial/"


def _utc(texto):
    return dt.datetime.fromisoformat(texto).replace(tzinfo=dt.timezone.utc)


@pytest.fixture
def bogota(org_a):
    org_a.timezone = "America/Bogota"
    org_a.save(update_fields=["timezone"])
    return org_a


def _el_dia(orden, **cuando):
    for k, v in cuando.items():
        setattr(orden, k, v)
    orden.save(update_fields=list(cuando))
    return orden


# =========================================================================== #
#  A. EL DIA DE UN COBRO
# =========================================================================== #
def test_a1_es_el_dia_DE_LA_EMPRESA_no_el_del_servidor(bogota, version, user_profile):
    #  22:00 en Bogota del 1 de diciembre son las 03:00 UTC del 2.
    _el_dia(_orden(bogota, version, user_profile, 801, instalacion=80000),
            completada_campo_en=_utc("2026-12-02T03:00:00"))
    assert por_tecnico(bogota)["tecnicos"][0]["dias"][0]["fecha"] == "2026-12-01"

    bogota.timezone = "UTC"
    bogota.save(update_fields=["timezone"])
    assert por_tecnico(bogota)["tecnicos"][0]["dias"][0]["fecha"] == "2026-12-02"


def test_a2_de_donde_sale_el_dia_y_NUNCA_de_la_ultima_edicion(bogota, version, user_profile):
    o = _orden(bogota, version, user_profile, 802, instalacion=80000)
    _el_dia(o, programada_para=_utc("2026-11-20T15:00:00"))
    assert por_tecnico(bogota)["tecnicos"][0]["dias"][0]["fecha"] == "2026-11-20"
    _el_dia(o, iniciada_en=_utc("2026-11-21T15:00:00"))
    assert por_tecnico(bogota)["tecnicos"][0]["dias"][0]["fecha"] == "2026-11-21"
    _el_dia(o, cerrada_en=_utc("2026-11-23T15:00:00"))
    assert por_tecnico(bogota)["tecnicos"][0]["dias"][0]["fecha"] == "2026-11-23"
    _el_dia(o, completada_campo_en=_utc("2026-11-22T15:00:00"))
    assert por_tecnico(bogota)["tecnicos"][0]["dias"][0]["fecha"] == "2026-11-22", \
        "manda cuando terminó en la casa, aunque se haya cerrado después"
    o.cliente_nombre = "OTRO NOMBRE"
    o.save()    # una edicion cualquiera mueve updated_at, no el dia
    assert por_tecnico(bogota)["tecnicos"][0]["dias"][0]["fecha"] == "2026-11-22"


# =========================================================================== #
#  B. LO QUE SE DEBE, POR DIA
# =========================================================================== #
def test_b1_SEPARADO_POR_DIA_el_mas_viejo_primero_con_su_suma(bogota, version, user_profile):
    _el_dia(_orden(bogota, version, user_profile, 811, instalacion=80000),
            completada_campo_en=_utc("2026-12-01T15:00:00"))
    _el_dia(_orden(bogota, version, user_profile, 812, instalacion=50000, extra=10000),
            completada_campo_en=_utc("2026-11-30T15:00:00"))
    _el_dia(_orden(bogota, version, user_profile, 813, instalacion=70000),
            completada_campo_en=_utc("2026-12-01T18:00:00"))
    t = por_tecnico(bogota)["tecnicos"][0]
    assert [(d["fecha"], d["pendiente"], [o["numero"] for o in d["ordenes"]]) for d in t["dias"]] == [
        ("2026-11-30", 60000, [812]),
        ("2026-12-01", 150000, [811, 813]),
    ]
    assert t["pendiente"] == 210000 and len(t["ordenes"]) == 3, "el total y la lista entera siguen"


def test_b2_RECIBIR_UN_DIA_deja_los_otros(admin_client, bogota, version, user_profile):
    viejo = _el_dia(_orden(bogota, version, user_profile, 821, instalacion=60000),
                    completada_campo_en=_utc("2026-11-30T15:00:00"))
    _el_dia(_orden(bogota, version, user_profile, 822, instalacion=80000),
            completada_campo_en=_utc("2026-12-01T15:00:00"))
    r = admin_client.post(URL_RECIBIR, {"tecnico_id": str(user_profile.id), "ordenes": [
        {"orden_id": str(viejo.id), "monto": 60000}]}, format="json")
    assert r.status_code == 200, r.content
    t = por_tecnico(bogota)["tecnicos"][0]
    assert [d["fecha"] for d in t["dias"]] == ["2026-12-01"]


# =========================================================================== #
#  C. EL HISTORIAL
# =========================================================================== #
def test_c1_UN_DIA_YA_ENTREGADO_sigue_en_el_registro(admin_client, bogota, version, user_profile,
                                                    otro_tecnico):
    a = _el_dia(_orden(bogota, version, user_profile, 831, instalacion=60000),
                completada_campo_en=_utc("2026-11-30T15:00:00"))
    _el_dia(_orden(bogota, version, otro_tecnico, 832, instalacion=40000),
            completada_campo_en=_utc("2026-11-30T16:00:00"))
    _el_dia(_orden(bogota, version, user_profile, 833, instalacion=80000),
            completada_campo_en=_utc("2026-12-01T15:00:00"))
    admin_client.post(URL_RECIBIR, {"tecnico_id": str(user_profile.id), "ordenes": [
        {"orden_id": str(a.id), "monto": 60000}]}, format="json")

    h = historial(bogota, "2026-11-25", "2026-12-01")
    assert [(d["fecha"], d["cobrado"], d["entregado"], d["pendiente"]) for d in h["dias"]] == [
        ("2026-12-01", 80000, 0, 80000),
        ("2026-11-30", 100000, 60000, 40000),
    ], "el más nuevo primero, y el 30 sigue aunque una parte ya se entregó"
    dia30 = {g["tecnico"]["nombre"]: g for g in h["dias"][1]["tecnicos"]}
    assert dia30["Dilan Moreno"]["pendiente"] == 40000
    entregado = [g for g in h["dias"][1]["tecnicos"] if g["entregado"] == 60000]
    assert entregado and entregado[0]["pendiente"] == 0, "entregado entero, y sigue en el registro"
    #  Y ya no aparece en lo que se debe.
    assert all(d["fecha"] != "2026-11-30" for t in por_tecnico(bogota)["tecnicos"]
               if t["tecnico"]["id"] == str(user_profile.id) for d in t["dias"])


def test_c2_el_RANGO_deja_afuera_lo_demas(bogota, version, user_profile):
    _el_dia(_orden(bogota, version, user_profile, 841, instalacion=10000),
            completada_campo_en=_utc("2026-11-10T15:00:00"))
    _el_dia(_orden(bogota, version, user_profile, 842, instalacion=20000),
            completada_campo_en=_utc("2026-11-20T15:00:00"))
    assert [d["fecha"] for d in historial(bogota, "2026-11-15", "2026-11-30")["dias"]] == ["2026-11-20"]


def test_c3_sin_fechas_son_los_ULTIMOS_30_DIAS_de_la_empresa(bogota):
    h = historial(bogota)
    desde, hasta = dt.date.fromisoformat(h["desde"]), dt.date.fromisoformat(h["hasta"])
    assert (hasta - desde).days == 29


@pytest.mark.parametrize("desde,hasta,dice", [
    ("2026-12-01", "2026-11-01", "posterior"),
    ("2026-01-01", "2026-12-01", "hasta 92 días"),
    ("01/12/2026", "", "AAAA-MM-DD"),
])
def test_c4_un_rango_imposible_se_rechaza(bogota, desde, hasta, dice):
    with pytest.raises(RangoInvalido, match=dice):
        historial(bogota, desde, hasta)


# =========================================================================== #
#  D. POR HTTP
# =========================================================================== #
def test_d1_solo_gestion_y_lo_mal_escrito_es_400(admin_client, user_client, bogota):
    assert user_client.get(URL).status_code == 403
    r = admin_client.get(URL, {"desde": "2026-11-01", "hasta": "2026-11-30"})
    assert r.status_code == 200 and r.json()["desde"] == "2026-11-01"
    r = admin_client.get(URL, {"desde": "ayer"})
    assert r.status_code == 400 and "AAAA-MM-DD" in r.json()["detail"]
