# -*- coding: utf-8 -*-
"""EL TECNICO EN LA FICHA DEL PROVEEDOR  --  28/11/2026.

El usuario, viendo la ficha de un cliente recien instalado en WispHub: «esta
parte que registre el tecnico, ¿se puede poner?» (quedaba la cuenta de la
API). Decidio que la oficina elige una vez que usuario del proveedor es cada
tecnico. Que ese usuario exista lo comprueba el motor antes de escribir
(tests/test_completar_cliente.py seccion 6); aca, lo de este lado:

  A  LA TABLA -- quienes son los tecnicos de campo; se valida, una fila sin
     usuario se descarta, y un guardado sin ella no la borra.
  B  QUE VIAJA -- el usuario del tecnico PRINCIPAL de la orden, o nada.
  C  LA CADENA -- de la tabla al pedido al motor, y el aviso de vuelta.
"""
import pytest

from campo import instalacion
from campo.contrato import ConfiguracionDeContrato, ContratoDeServicio
from campo.cuadrillas import PersonaDeCampo
from campo.services import alta_en_el_isp
from campo.tecnico_en_el_proveedor import usuario_del_tecnico
from campo.tests.test_instalacion_validada import _contrato, config, orden, version  # noqa: F401

pytestmark = pytest.mark.django_db

URL = "/api/campo/contrato/configuracion/"


def _persona(org, profile, nombre="Mario Vasquez", activa=True):
    return PersonaDeCampo.objects.create(org=org, nombre=nombre, profile=profile, activa=activa)


# --------------------------------------------------------------------------- #
#  A. LA TABLA
# --------------------------------------------------------------------------- #
def test_a1_la_lectura_trae_a_los_tecnicos_de_campo_con_cuenta(admin_client, org_a,
                                                                user_profile, admin_profile):
    _persona(org_a, user_profile, "Mario Vasquez")
    _persona(org_a, admin_profile, "Dada de baja", activa=False)
    PersonaDeCampo.objects.create(org=org_a, nombre="Auxiliar sin cuenta")
    r = admin_client.get(URL)
    assert r.status_code == 200
    assert r.json()["tecnicos_de_campo"] == [
        {"profile": str(user_profile.id), "nombre": "Mario Vasquez"}]
    assert r.json()["tecnicos_en_el_proveedor"] == []


def test_a2_se_guarda_limpia_y_una_fila_sin_usuario_se_descarta(admin_client, user_profile,
                                                                admin_profile):
    r = admin_client.put(URL, {"tecnicos_en_el_proveedor": [
        {"profile": str(user_profile.id), "id": " 1428053 ", "nombre": "  Mario   Vasquez "},
        {"profile": str(admin_profile.id), "id": "", "nombre": ""}]}, format="json")
    assert r.status_code == 200, r.content
    assert r.json()["tecnicos_en_el_proveedor"] == [
        {"profile": str(user_profile.id), "id": "1428053", "nombre": "Mario Vasquez"}]


@pytest.mark.parametrize("malo", [
    "1428053",
    [{"profile": "no-es-una-cuenta", "id": "1"}],
    [{"profile": "{p}", "id": "MARIO"}],
    [{"profile": "{p}", "id": "1"}, {"profile": "{p}", "id": "2"}],
])
def test_a3_lo_que_no_se_acepta(admin_client, user_profile, malo):
    if isinstance(malo, list):
        malo = [{k: (v.format(p=user_profile.id) if isinstance(v, str) else v)
                 for k, v in f.items()} for f in malo]
    assert admin_client.put(URL, {"tecnicos_en_el_proveedor": malo},
                            format="json").status_code == 400


def test_a4_una_cuenta_de_OTRA_empresa_no_se_acepta(admin_client, profile_b):
    r = admin_client.put(URL, {"tecnicos_en_el_proveedor": [
        {"profile": str(profile_b.id), "id": "1428053"}]}, format="json")
    assert r.status_code == 400 and "no es de esta empresa" in r.json()["detail"]


def test_a5_un_guardado_SIN_la_tabla_no_la_borra(admin_client, user_profile):
    tabla = [{"profile": str(user_profile.id), "id": "1428053", "nombre": "Mario Vasquez"}]
    admin_client.put(URL, {"tecnicos_en_el_proveedor": tabla}, format="json")
    r = admin_client.put(URL, {"nit": "900"}, format="json")
    assert r.status_code == 200 and r.json()["tecnicos_en_el_proveedor"] == tabla


# --------------------------------------------------------------------------- #
#  B. QUE VIAJA
# --------------------------------------------------------------------------- #
def test_b1_el_usuario_del_tecnico_PRINCIPAL(orden, user_profile, admin_profile, config):
    from campo.models import AsignacionTrabajo

    assert usuario_del_tecnico(orden) == "", "sin tabla: nada"
    ConfiguracionDeContrato.objects.filter(pk=config.pk).update(tecnicos_en_el_proveedor=[
        {"profile": str(admin_profile.id), "id": "999", "nombre": "Otro"},
        {"profile": str(user_profile.id), "id": "1428053", "nombre": "Mario Vasquez"}])
    assert usuario_del_tecnico(orden) == "1428053"
    #  Un ayudante en la orden no cambia nada: va el principal.
    AsignacionTrabajo.objects.create(orden=orden, profile=admin_profile, rol="ayudante")
    assert usuario_del_tecnico(orden) == "1428053"


def test_b2_el_tecnico_principal_sin_usuario_elegido_no_viaja(orden, admin_profile, config):
    ConfiguracionDeContrato.objects.filter(pk=config.pk).update(tecnicos_en_el_proveedor=[
        {"profile": str(admin_profile.id), "id": "999", "nombre": "Otro"}])
    assert usuario_del_tecnico(orden) == ""
    assert "tecnico" not in instalacion.valores_para_completar(orden)


# --------------------------------------------------------------------------- #
#  C. LA CADENA: de la tabla al pedido al motor, y el aviso de vuelta
# --------------------------------------------------------------------------- #
def _completar(orden, user_profile, monkeypatch, respuesta):
    llamadas = []
    monkeypatch.setattr(alta_en_el_isp, "_llamar", lambda contrato, ruta, cuerpo, espera: (
        llamadas.append((ruta, cuerpo)) or (respuesta["estado"], respuesta)))
    c = _contrato(orden, user_profile, estado=ContratoDeServicio.EN_EL_ISP, servicio_isp="8039",
                  activado_por=user_profile, completar_estado="pedido", completar_intento=1)
    instalacion.completar(c)
    c.refresh_from_db()
    return llamadas, c


def test_c1_el_tecnico_elegido_llega_al_motor_al_completar(orden, user_profile, config,
                                                           monkeypatch):
    ConfiguracionDeContrato.objects.filter(pk=config.pk).update(tecnicos_en_el_proveedor=[
        {"profile": str(user_profile.id), "id": "1428053", "nombre": "Mario Vasquez"}])
    llamadas, c = _completar(orden, user_profile, monkeypatch,
                             {"estado": "completado", "avisos": []})
    ruta, cuerpo = llamadas[0]
    assert ruta == "completar-cliente" and cuerpo["valores"]["tecnico"] == "1428053"
    assert c.completar_estado == ContratoDeServicio.COMPLETAR_HECHO and c.completar_detalle == ""


def test_c2_el_aviso_del_motor_queda_anotado(orden, user_profile, config, monkeypatch):
    ConfiguracionDeContrato.objects.filter(pk=config.pk).update(tecnicos_en_el_proveedor=[
        {"profile": str(user_profile.id), "id": "1428053", "nombre": "Mario Vasquez"}])
    aviso = "Sin el técnico: el usuario elegido para él ya no está en el proveedor."
    _, c = _completar(orden, user_profile, monkeypatch,
                      {"estado": "completado", "avisos": [aviso]})
    assert c.completar_estado == ContratoDeServicio.COMPLETAR_HECHO
    assert c.completar_detalle == aviso
