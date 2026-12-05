# -*- coding: utf-8 -*-
"""UN CAMBIO DE VERSIÓN NO TRABA LO QUE EL TELÉFONO TIENE SIN SUBIR  --  04/12/2026.

Desde el 04/12/2026 una orden abierta pasa a la versión nueva de su plantilla
al publicarla (PRD §8.65), también las empezadas. La revisión independiente
midió el riesgo: el teléfono puede tener, sin subir, una respuesta o una foto
que la versión nueva ya no acepta. El servidor rechazaba el LOTE entero, el
teléfono lo reintentaba para siempre, y la orden no se podía completar.

Lo que era válido en una versión ANTERIOR de la misma plantilla se acepta. Lo
que no fue válido nunca se sigue rechazando.
"""
import pytest

from campo.models import AsignacionTrabajo, OrdenTrabajo, WorkType, WorkTypeVersion

pytestmark = pytest.mark.django_db

V1 = {"campos": [
    {"id": "quitar", "titulo": "Quitar", "tipo": "texto", "reglas": {"required": False}},
    {"id": "revisado", "titulo": "Revisado", "tipo": "seleccion",
     "reglas": {"required": False, "options": ["Hecho", "No aplica"]}},
], "evidencias": [
    {"id": "foto_ont", "titulo": "ONT", "tipo": "foto", "obligatorio": True},
    {"id": "fachada", "titulo": "Fachada", "tipo": "foto", "obligatorio": False},
]}
#  La versión nueva: sin «Quitar», sin «No aplica», sin la foto de la fachada.
V2 = {"campos": [
    {"id": "revisado", "titulo": "Revisado", "tipo": "seleccion",
     "reglas": {"required": False, "options": ["Hecho"]}},
], "evidencias": [
    {"id": "foto_ont", "titulo": "ONT", "tipo": "foto", "obligatorio": True},
]}


@pytest.fixture
def orden(org_a, user_profile):
    wt = WorkType.objects.create(org=org_a, codigo="ftth_version", nombre="Instalación")
    WorkTypeVersion.objects.create(work_type=wt, version=1, schema_version=1,
                                   estado=WorkTypeVersion.PUBLICADA, esquema=V1)
    v2 = WorkTypeVersion.objects.create(work_type=wt, version=2, schema_version=1,
                                        estado=WorkTypeVersion.PUBLICADA, esquema=V2)
    o = OrdenTrabajo.objects.create(org=org_a, numero=9301, tipo_trabajo_version=v2,
                                    cliente_nombre="Cliente", estado_operativo=OrdenTrabajo.EN_SITIO,
                                    revision=1)
    AsignacionTrabajo.objects.create(orden=o, profile=user_profile, rol="tecnico_lider",
                                     es_principal=True)
    return o


def _datos(client, orden, valores, clave):
    return client.patch(f"/api/campo/trabajos/{orden.id}/datos/",
                        {"revision_base": orden.revision, "valores": valores},
                        format="json", HTTP_IDEMPOTENCY_KEY=clave)


def test_a1_lo_valido_en_la_version_anterior_SE_GUARDA(user_client, orden):
    """Lo que el técnico respondió sin señal con el formulario viejo."""
    r = _datos(user_client, orden, {"quitar": "x", "revisado": "No aplica"}, "v-1")
    assert r.status_code == 200, r.content
    orden.refresh_from_db()
    assert orden.datos == {"quitar": "x", "revisado": "No aplica"}


def test_a2_lo_que_no_fue_valido_NUNCA_se_sigue_rechazando(user_client, orden):
    r = _datos(user_client, orden, {"revisado": "Cualquier cosa"}, "v-2")
    assert r.status_code == 400
    r = _datos(user_client, orden, {"inventado": "x"}, "v-3")
    assert r.status_code == 400


def test_b1_una_foto_de_un_requisito_que_la_version_nueva_quito_SE_REGISTRA(user_client, orden):
    r = user_client.post(f"/api/campo/trabajos/{orden.id}/evidencias/", {
        "requisito_id": "fachada", "nombre": "f.jpg", "mime_type": "image/jpeg",
        "bytes": 2048, "sha256": "bb" * 32}, format="json")
    assert r.status_code == 200, r.content


#  TERMINADA SIN SEÑAL CON EL FORMULARIO VIEJO (revisión, 04/12/2026; el
#  usuario: «arreglalo»). La versión nueva agrega un dato obligatorio mientras
#  el técnico, sin señal, ya terminó con el formulario de antes. La app no deja
#  finalizar si falta algo DEL FORMULARIO QUE TIENE: si el «completar» cumple
#  la versión de antes, se hizo con esa. Se acepta.
SIN_FOTOS_V1 = {"campos": [
    {"id": "potencia", "titulo": "Potencia", "tipo": "texto", "reglas": {"required": True}},
], "evidencias": []}
SIN_FOTOS_V2 = {"campos": [
    {"id": "potencia", "titulo": "Potencia", "tipo": "texto", "reglas": {"required": True}},
    {"id": "nuevo", "titulo": "Nuevo obligatorio", "tipo": "texto", "reglas": {"required": True}},
], "evidencias": []}


@pytest.fixture
def terminada_sin_senal(org_a, user_profile):
    from campo.management.commands.repuntar_plantilla import al_publicar

    wt = WorkType.objects.create(org=org_a, codigo="ftth_offline", nombre="Instalación")
    v1 = WorkTypeVersion.objects.create(work_type=wt, version=1, schema_version=1,
                                        estado=WorkTypeVersion.PUBLICADA, esquema=SIN_FOTOS_V1)
    o = OrdenTrabajo.objects.create(org=org_a, numero=9302, tipo_trabajo_version=v1,
                                    cliente_nombre="Cliente", estado_operativo=OrdenTrabajo.EN_SITIO,
                                    revision=1, datos={"potencia": "-20"})
    AsignacionTrabajo.objects.create(orden=o, profile=user_profile, rol="tecnico_lider",
                                     es_principal=True)
    WorkTypeVersion.objects.create(work_type=wt, version=2, schema_version=1,
                                   estado=WorkTypeVersion.PUBLICADA, esquema=SIN_FOTOS_V2)
    al_publicar(wt)        # la orden pasa a la v2, con su evento en la bitácora
    o.refresh_from_db()
    assert o.tipo_trabajo_version.version == 2
    return o


def _completar(client, orden, clave):
    return client.post(f"/api/campo/trabajos/{orden.id}/completar/", {}, format="json",
                       HTTP_IDEMPOTENCY_KEY=clave, HTTP_X_REVISION_BASE=str(orden.revision))


def test_c1_lo_terminado_con_el_formulario_de_antes_SE_COMPLETA(user_client, terminada_sin_senal):
    r = _completar(user_client, terminada_sin_senal, "c-1")
    assert r.status_code == 200, r.content
    terminada_sin_senal.refresh_from_db()
    assert terminada_sin_senal.estado_operativo == OrdenTrabajo.COMPLETADA_CAMPO


def test_c2_sin_haber_cambiado_de_version_el_obligatorio_se_sigue_exigiendo(
        user_client, org_a, user_profile):
    wt = WorkType.objects.create(org=org_a, codigo="ftth_sin_mover", nombre="Instalación")
    v2 = WorkTypeVersion.objects.create(work_type=wt, version=1, schema_version=1,
                                        estado=WorkTypeVersion.PUBLICADA, esquema=SIN_FOTOS_V2)
    o = OrdenTrabajo.objects.create(org=org_a, numero=9303, tipo_trabajo_version=v2,
                                    cliente_nombre="Cliente", estado_operativo=OrdenTrabajo.EN_SITIO,
                                    revision=1, datos={"potencia": "-20"})
    AsignacionTrabajo.objects.create(orden=o, profile=user_profile, rol="tecnico_lider",
                                     es_principal=True)
    r = _completar(user_client, o, "c-2")
    assert r.status_code == 400
    assert r.json()["error"] == "CHECKLIST_INCOMPLETO"


def test_c3_si_no_cumple_NINGUNA_version_se_rechaza(user_client, terminada_sin_senal):
    OrdenTrabajo.objects.filter(pk=terminada_sin_senal.pk).update(datos={})
    terminada_sin_senal.refresh_from_db()
    r = _completar(user_client, terminada_sin_senal, "c-3")
    assert r.status_code == 400
    assert r.json()["error"] == "CHECKLIST_INCOMPLETO"


def test_b2_un_requisito_que_no_existio_nunca_se_sigue_rechazando(user_client, orden):
    r = user_client.post(f"/api/campo/trabajos/{orden.id}/evidencias/", {
        "requisito_id": "inventada", "nombre": "f.jpg", "mime_type": "image/jpeg",
        "bytes": 2048, "sha256": "cc" * 32}, format="json")
    assert r.status_code == 400
    assert r.json()["error"] == "REQUISITO_INVALIDO"
