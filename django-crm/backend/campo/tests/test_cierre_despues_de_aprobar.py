# -*- coding: utf-8 -*-
"""EL MATERIAL Y EL CIERRE VAN DESPUES DE APROBAR, Y LA CIERRA EL TECNICO  --  27/11/2026.

El usuario, al terminar la prueba vigilada de la OT-502: «enviar a validación»
sin el material ni el reporte de cierre; «después de aprobar se registra el
material y el cierre, y ahí finaliza»; y la oficina no tendría que tocar
«Cerrar»: en Programación aparecía «Lista para cerrar», y ese cierre no toca
el proveedor, así que dejaba el ticket abierto.

  A  FINALIZAR -- sin el reporte de cierre de esta vuelta no se cierra; con
     él, la nota que cierra el ticket lleva el reporte y el material.
  B  EL «CERRAR» DE LA OFICINA -- no cierra una instalación que valida una
     persona; cualquier otra orden aprobada, sí.
  C  LA REVISIÓN -- antes de aprobar, que falten el reporte y el material no
     es una falta en estas instalaciones.
"""
import pytest

from campo.contrato import ContratoDeServicio
from campo.models import EventoTrabajo, OrdenTrabajo
from campo.revision_del_cierre import revisar
from campo.services import cierre_en_isp
from campo.tests.test_instalacion_validada import (  # noqa: F401
    _contrato, _finalizada, config, orden, version)

pytestmark = pytest.mark.django_db


def _aprobada(orden, user_profile):
    _contrato(_finalizada(orden), user_profile, estado=ContratoDeServicio.EN_EL_ISP,
              servicio_isp="7000")
    OrdenTrabajo.objects.filter(pk=orden.pk).update(estado_validacion=OrdenTrabajo.APROBADO)
    orden.refresh_from_db()
    return orden


@pytest.fixture
def cierres(monkeypatch):
    vistos = []
    monkeypatch.setattr(cierre_en_isp, "cerrar_ticket_al_validar",
                        lambda orden, profile, extra="": vistos.append(extra) or {"estado": "cerrado"})
    #  28/11/2026: la nota de cierre lleva SOLO el material; el proceso ya
    #  llego al ticket al enviarla a validacion.
    monkeypatch.setattr(cierre_en_isp, "material_de",
                        lambda orden: "MATERIAL Y CANTIDAD\n• CON-APC: 2")
    monkeypatch.setattr(cierre_en_isp, "resumen_de",
                        lambda *a, **k: "NO-DEBE-IR: el proceso entero")
    return vistos


# --------------------------------------------------------------------------- #
#  A. FINALIZAR
# --------------------------------------------------------------------------- #
def test_a1_sin_el_reporte_de_cierre_NO_se_finaliza(user_client, orden, config, user_profile,
                                                    cierres):
    _aprobada(orden, user_profile)
    r = user_client.post(f"/api/campo/trabajos/{orden.id}/instalacion-entregada/", {},
                         format="json")
    assert r.status_code == 409 and "Material y cierre" in r.json()["detail"]
    orden.refresh_from_db()
    assert orden.estado_operativo == OrdenTrabajo.COMPLETADA_CAMPO and cierres == []


def test_a2_con_el_reporte_se_cierra_y_la_nota_lleva_el_material(user_client, orden, config,
                                                                 user_profile, cierres):
    _aprobada(orden, user_profile)
    EventoTrabajo.objects.create(org=orden.org, orden=orden, tipo="cierre_campo", datos={})
    r = user_client.post(f"/api/campo/trabajos/{orden.id}/instalacion-entregada/", {},
                         format="json")
    assert r.status_code == 200, r.content
    orden.refresh_from_db()
    assert orden.estado_operativo == OrdenTrabajo.CERRADA
    assert cierres and cierres[0].startswith("Instalación validada, activada y entregada")
    assert cierres[0] == ("Instalación validada, activada y entregada al cliente.\n\n"
                          "MATERIAL Y CANTIDAD\n• CON-APC: 2")
    assert "NO-DEBE-IR" not in cierres[0], "el proceso no se repite en el cierre"


def test_a3_el_reporte_de_una_vuelta_ANTERIOR_no_cuenta(user_client, orden, config, user_profile,
                                                        cierres):
    _aprobada(orden, user_profile)
    EventoTrabajo.objects.create(org=orden.org, orden=orden, tipo="cierre_campo", datos={})
    EventoTrabajo.objects.create(org=orden.org, orden=orden, tipo="reapertura_correccion", datos={})
    r = user_client.post(f"/api/campo/trabajos/{orden.id}/instalacion-entregada/", {},
                         format="json")
    assert r.status_code == 409


# --------------------------------------------------------------------------- #
#  B. EL «CERRAR» DE LA OFICINA
# --------------------------------------------------------------------------- #
def test_b1_la_oficina_no_cierra_una_instalacion_que_valida_una_persona(
        admin_client, orden, config, user_profile):
    _aprobada(orden, user_profile)
    r = admin_client.post(f"/api/campo/trabajos/{orden.id}/cerrar/", {"observacion": "x"},
                          format="json", HTTP_IDEMPOTENCY_KEY=f"cerrar|{orden.id}|1")
    assert r.status_code == 409 and r.json()["error"] == "LA_CIERRA_EL_TECNICO"
    orden.refresh_from_db()
    assert orden.estado_operativo == OrdenTrabajo.COMPLETADA_CAMPO


def test_b2_sin_la_validacion_de_una_persona_la_oficina_si_cierra(
        admin_client, orden, config, user_profile):
    _aprobada(orden, user_profile)
    config.validar_antes_de_activar = False
    config.save()
    r = admin_client.post(f"/api/campo/trabajos/{orden.id}/cerrar/", {"observacion": "x"},
                          format="json", HTTP_IDEMPOTENCY_KEY=f"cerrar|{orden.id}|1")
    assert r.status_code == 200, r.content


# --------------------------------------------------------------------------- #
#  C. LA REVISIÓN QUE VE QUIEN APRUEBA
# --------------------------------------------------------------------------- #
#  Se prueba la regla de los dos puntos y no `revisar` entero: el resto de la
#  revision usa la busqueda `contains`, que la base de pruebas (SQLite) no tiene.
def test_c1_antes_de_aprobar_el_reporte_y_el_material_se_piden_al_finalizar(
        orden, config, user_profile):
    from campo.revision_del_cierre import _reporte_y_material

    _contrato(_finalizada(orden), user_profile, estado=ContratoDeServicio.INSTALACION)
    reporte, material = _reporte_y_material(orden, None)
    #  04/12/2026, el usuario, mirando «Lo que revisó Dexter»: «no deberían
    #  salir porque aún no se ha cerrado: este es un checklist de verificación
    #  de la instalación». Antes se listaban como «?» (duda); no lo son.
    assert reporte is None and material is None


def test_c2_en_otra_orden_falta_el_reporte_sigue_siendo_una_falta(orden, config, user_profile):
    from campo.revision_del_cierre import _reporte_y_material

    config.validar_antes_de_activar = False
    config.save()
    _contrato(_finalizada(orden), user_profile, estado=ContratoDeServicio.INSTALACION)
    reporte, _ = _reporte_y_material(orden, None)
    assert reporte["ok"] is False


def test_c3_con_el_cierre_ya_registrado_cuenta_como_siempre(orden, config, user_profile):
    from campo.revision_del_cierre import _reporte_y_material

    _contrato(_finalizada(orden), user_profile, estado=ContratoDeServicio.EN_EL_ISP)
    cierre = EventoTrabajo.objects.create(org=orden.org, orden=orden, tipo="cierre_campo",
                                          datos={"sin_material_confirmado": True})
    reporte, material = _reporte_y_material(orden, cierre)
    assert reporte["ok"] is True and material["ok"] is True


# --------------------------------------------------------------------------- #
#  D. EL MATERIAL, UNO POR RENGLON (28/11/2026)
#     El usuario, viendo la nota en WispHub: «el material uno debajo del otro
#     con su cantidad y serial».
# --------------------------------------------------------------------------- #
def test_d1_el_material_va_uno_por_renglon_con_su_cantidad_y_su_serie(orden, monkeypatch):
    from campo.services import materiales_de_orden as M

    monkeypatch.setattr(M, "materiales_de_orden", lambda o: {"consumido": [
        {"material": {"nombre": "ONU CATV"}, "cantidad": "1.000", "serie": "CDTC505AE4AB"},
        {"material": {"nombre": "TENSOR"}, "cantidad": "2"},
        {"material": {"codigo": "GRAPA"}, "cantidad": "5.000"},
    ]})
    assert cierre_en_isp.material_de(orden) == (
        "MATERIAL Y CANTIDAD\n"
        "• ONU CATV: 1 (serie CDTC505AE4AB)\n"
        "• TENSOR: 2\n"
        "• GRAPA: 5")


def test_d2_sin_material_no_hay_bloque(orden, monkeypatch):
    from campo.services import materiales_de_orden as M

    monkeypatch.setattr(M, "materiales_de_orden", lambda o: {"consumido": []})
    assert cierre_en_isp.material_de(orden) == ""


# --------------------------------------------------------------------------- #
#  E. EL MATERIAL NO SE REPITE (05/12/2026)
#     Medido en produccion en la OT-609: el telefono sincronizo el material
#     31 s antes de enviarla a validacion, la nota del proceso lo incluyo y la
#     de cierre lo repitio. El usuario habia pedido el proceso en una
#     respuesta y el material en otra.
# --------------------------------------------------------------------------- #
@pytest.fixture
def con_material(monkeypatch):
    from campo.services import materiales_de_orden as M

    monkeypatch.setattr(M, "materiales_de_orden", lambda o: {"consumido": [
        {"material": {"nombre": "CONECTOR APC"}, "cantidad": "2"}]})
    monkeypatch.setattr(cierre_en_isp, "numero_de_ticket", lambda contexto: "101476")


def _nota_del_proceso(orden, monkeypatch):
    from campo.services import nota_al_isp

    pedidos = []
    monkeypatch.setattr(nota_al_isp, "_pedir",
                        lambda orden, cuerpo, profile=None: pedidos.append(cuerpo) or {})
    nota_al_isp.anotar_reporte_del_tecnico(orden)
    return pedidos[0]["texto"]


def test_e1_instalacion_que_valida_una_persona_el_material_va_SOLO_en_el_cierre(
        orden, config, user_profile, con_material, monkeypatch):
    _contrato(_finalizada(orden), user_profile, estado=ContratoDeServicio.INSTALACION)
    assert cierre_en_isp.material_va_en_el_cierre(orden) is True
    texto = _nota_del_proceso(orden, monkeypatch)
    assert texto.startswith("Reporte de campo de la OT")
    assert "MATERIAL Y CANTIDAD" not in texto and "CONECTOR APC" not in texto
    assert cierre_en_isp.material_de(orden) == "MATERIAL Y CANTIDAD\n• CONECTOR APC: 2"


def test_e2_sin_la_validacion_de_una_persona_el_material_sigue_en_el_proceso(
        orden, config, user_profile, con_material, monkeypatch):
    config.validar_antes_de_activar = False
    config.save()
    _contrato(_finalizada(orden), user_profile, estado=ContratoDeServicio.INSTALACION)
    assert cierre_en_isp.material_va_en_el_cierre(orden) is False
    assert "• CONECTOR APC: 2" in _nota_del_proceso(orden, monkeypatch)


def test_e3_ante_la_duda_el_material_se_queda_en_el_proceso(orden, monkeypatch):
    from campo import instalacion

    def _rompe(org):
        raise RuntimeError("sin base")

    monkeypatch.setattr(instalacion, "_config", _rompe)
    assert cierre_en_isp.material_va_en_el_cierre(orden) is False
