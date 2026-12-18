# -*- coding: utf-8 -*-
# ruff: noqa: F811 -- los fixtures se importan de otras pruebas y se usan como parámetros
"""LO QUE APRENDIÓ DEXTER (11/12/2026). El usuario: «cuando uno lo corrige, ¿a
dónde va esa corrección y cómo puedo verla?», y «haz la pantalla de lo que
aprendió Dexter». Junta lo que ya existe; no escribe nada.

  A  POR FOTO DE LA PLANTILLA -- cuánto acierta, las lecciones vigentes y las quitadas.
  B  LAS CORRECCIONES RECIENTES -- qué dijo Dexter y qué dijo la persona.
  C  QUIÉN LO VE -- solo gestión, solo su empresa, solo lectura.
"""
import pytest

from campo import correccion_de_foto as CF
from campo.leccion_de_foto import LeccionDeFoto
from campo.models import AnalisisDeEvidencia
from campo.tests.test_modo_entrenamiento_fotos import (  # noqa: F401
    DUDOSA,
    LIMPIA,
    _ev,
    _foto,
    _orden,
    orden,
    tipo,
)

pytestmark = pytest.mark.django_db

URL = "/api/campo/aprendizaje-de-fotos/"


def _ver(cliente):
    r = cliente.get(URL)
    assert r.status_code == 200, r.content
    return r.json()


def _de(fotos, requisito):
    return next(f for f in fotos if f["requisito_id"] == requisito)


# =========================================================================== #
#  A. Por foto de la plantilla
# =========================================================================== #
def test_a1_una_correccion_cuenta_en_cuanto_acierta_su_foto(admin_client, orden, admin_profile):
    CF.corregir(_ev(orden, "onu_instalada"), admin_profile, CF.BIEN, "se ven los tornillos")
    d = _ver(admin_client)
    f = _de(d["fotos"], "onu_instalada")
    assert f["titulo"] == "ONU instalada"
    assert f["tipo_de_trabajo"] == "Instalación"
    assert f["aciertos"] == {"total": 1, "aciertos": 0, "falsas_alarmas": 1, "se_le_pasaron": 0}


def test_a2_las_lecciones_vigentes_con_su_examen_y_las_quitadas_contadas(
        admin_client, orden, tipo, admin_profile, org_a):
    LeccionDeFoto.objects.create(org=org_a, work_type=tipo.work_type, requisito_id="fachada",
                                 veredicto="bien", texto="la sombra no es motivo",
                                 profile=admin_profile, examen={"total": 3, "aciertos": 3})
    LeccionDeFoto.objects.create(org=org_a, work_type=tipo.work_type, requisito_id="fachada",
                                 veredicto="mal", texto="vieja", activa=False)
    f = _de(_ver(admin_client)["fotos"], "fachada")
    assert [lec["texto"] for lec in f["lecciones"]] == ["la sombra no es motivo"]
    assert f["lecciones"][0]["examen"] == {"total": 3, "aciertos": 3}
    assert f["retiradas"] == 1
    assert f["aciertos"] is None, "sin correcciones no se inventa un porcentaje"


def test_a3_sin_correcciones_ni_lecciones_no_hay_fotos(admin_client, orden):
    assert _ver(admin_client)["fotos"] == []


# =========================================================================== #
#  B. Las correcciones recientes
# =========================================================================== #
def test_b1_cada_correccion_dice_que_dijo_dexter_y_que_dijo_la_persona(
        admin_client, orden, admin_profile):
    CF.corregir(_ev(orden, "onu_instalada"), admin_profile, CF.BIEN, "se ven los tornillos")
    CF.corregir(_ev(orden, "fachada"), admin_profile, CF.MAL, "falta la nomenclatura")
    c = {x["requisito_id"]: x for x in _ver(admin_client)["correcciones"]}
    assert c["onu_instalada"]["dexter"] == "pidio_mirada" and c["onu_instalada"]["persona"] == "bien"
    assert c["onu_instalada"]["razon"] == "se ven los tornillos"
    assert c["fachada"]["dexter"] == "bien" and c["fachada"]["persona"] == "mal"
    assert c["fachada"]["orden"] == "OT-901" and c["fachada"]["titulo"] == "Fachada"
    assert c["fachada"]["quien"]


def test_b2_las_mas_recientes_primero_y_con_tope(admin_client, org_a, tipo, admin_profile):
    for n in range(M_TOPE + 3):
        o = _orden(org_a, tipo, 2000 + n)
        CF.corregir(_foto(o, "fachada", LIMPIA), admin_profile, CF.BIEN)
    lista = _ver(admin_client)["correcciones"]
    assert len(lista) == M_TOPE
    assert lista[0]["orden"] == f"OT-{2000 + M_TOPE + 2}"


# =========================================================================== #
#  C. Quién lo ve
# =========================================================================== #
def test_c1_solo_gestion(user_client):
    assert user_client.get(URL).status_code == 403


def test_c2_solo_su_empresa(admin_client, org_b, admin_profile):
    from campo.models import WorkType, WorkTypeVersion

    wt = WorkType.objects.create(org=org_b, codigo="otra", nombre="Otra", labor="instalacion")
    v = WorkTypeVersion.objects.create(work_type=wt, version=1, schema_version=1,
                                       estado=WorkTypeVersion.PUBLICADA,
                                       esquema={"pasos": [], "campos": [], "evidencias": []})
    o = _orden(org_b, v, 5000)
    ev = _foto(o, "fachada", DUDOSA)
    AnalisisDeEvidencia.objects.create(org=org_b, evidencia=ev, vuelta=1,
                                       origen=AnalisisDeEvidencia.PERSONA,
                                       texto="Una persona dijo: está bien", pide_atencion=False)
    d = _ver(admin_client)
    assert d["fotos"] == [] and d["correcciones"] == []


def test_c3_leer_no_escribe(admin_client, orden, admin_profile):
    CF.corregir(_ev(orden, "onu_instalada"), admin_profile, CF.BIEN)
    antes = (AnalisisDeEvidencia.objects.count(), LeccionDeFoto.objects.count())
    _ver(admin_client)
    assert (AnalisisDeEvidencia.objects.count(), LeccionDeFoto.objects.count()) == antes


M_TOPE = 30
