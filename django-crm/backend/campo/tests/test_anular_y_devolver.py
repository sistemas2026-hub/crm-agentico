# -*- coding: utf-8 -*-
# ruff: noqa: F811 -- los fixtures se importan de otras pruebas y se usan como parámetros
"""Anular y devolver al técnico un contrato cuyo servicio se borró en el
proveedor (11/12/2026). Ver SPEC/objetivos/anular-contrato-borrado-en-el-proveedor.md.

Caso real: la OT-576 creó el servicio 8096 y alguien lo borró a mano en
WispHub. El contrato quedó trabado y la plataforma no ofrecía salida.

  A  SOLO SI EL MOTOR DICE «NO EXISTE»: anula, devuelve la orden, deja el evento
     y desmarca la verificación del contrato.
  B  CON «EXISTE», CON «NO SE PUDO» O CON ALGO EN VUELO: no se toca nada.
  C  SOLO GESTIÓN, y solo un contrato que ya está en el proveedor.
  D  REINICIAR LOS INTENTOS del contrato del proveedor: otra ronda, y queda quién.

El motor es de mentira (el de test_alta_en_el_isp): contesta lo que cada prueba
le carga. Lo que el motor comprueba de verdad está en tests/test_alta_de_cliente.py.
"""
import pytest

from campo.contrato import ContratoDeServicio
from campo.models import EventoTrabajo, OrdenTrabajo
from campo.tests.test_alta_en_el_isp import (  # noqa: F401
    _correr,
    _fila,
    cola,
    encendida,
    firmar,
    motor,
)
from campo.tests.test_contrato_de_servicio import (  # noqa: F401
    TRES_SERVIDORES,
    _cuerpo,
    _solicitud,
    _url,
    orden,
)

pytestmark = pytest.mark.django_db

VERIFICACION = {"id": "contrato_firmado", "titulo": "Contrato creado y firmado",
                "tipo": "seleccion", "presentacion": "checklist", "se_marca_con": "contrato",
                "reglas": {"required": True, "options": ["Hecho", "No aplica"]}}
OTRO_DATO = {"id": "potencia", "titulo": "Potencia", "tipo": "texto", "reglas": {}}
CREADO_9021 = {"estado": "creado", "id_cliente": "9021", "emitido": True}


@pytest.fixture
def version_instalacion(org_a):  # noqa: F811 -- la de aquí, con la verificación del contrato
    """La plantilla de instalación CON la verificación que se marca con el
    contrato. Una versión publicada no deja cambiar su esquema, así que nace así."""
    from campo.models import WorkType, WorkTypeVersion

    wt = WorkType.objects.create(org=org_a, codigo="instalacion_fibra",
                                 nombre="Instalación de fibra", labor="instalacion")
    return WorkTypeVersion.objects.create(
        work_type=wt, version=1, schema_version=1, estado=WorkTypeVersion.PUBLICADA,
        esquema={"campos": [VERIFICACION, OTRO_DATO], "evidencias": []})


def _url_anular(contrato_id):
    return f"/api/campo/contratos/{contrato_id}/anular-y-devolver/"


def _url_reiniciar(contrato_id):
    return f"/api/campo/contratos/{contrato_id}/reiniciar-intentos/"


@pytest.fixture
def en_el_isp(firmar, encendida, cola, motor, orden, version_instalacion):
    """Un contrato que ya creó al cliente (N.º 9021), con la orden aprobada y
    la verificación del contrato marcada, como quedó la OT-576."""
    motor(CREADO_9021)
    c = firmar()
    _correr(cola[0])
    assert _fila(c["id"]).estado == ContratoDeServicio.EN_EL_ISP
    OrdenTrabajo.objects.filter(pk=orden.pk).update(
        estado_operativo=OrdenTrabajo.COMPLETADA_CAMPO,
        estado_validacion=OrdenTrabajo.APROBADO,
        datos={"contrato_firmado": "Hecho", "potencia": "-19"})
    return c


def _anular(cliente, contrato_id, motivo="El servicio 9021 se borró en WispHub", revisado=True):
    cuerpo = {"motivo": motivo}
    if revisado is not None:
        cuerpo["revisado"] = revisado
    return cliente.post(_url_anular(contrato_id), cuerpo, format="json")


#  AUDITORIA DE FRONTERA (11/12/2026): la comprobación automática no ve una
#  instalación a la que le cambiaron la IP (la lista de instalaciones no se
#  revisa por cédula en la empresa real). Una persona de gestión confirma que
#  miró en el proveedor; sin eso, ni siquiera se pregunta.
@pytest.mark.parametrize("revisado", [None, False, "si"])
def test_a0_sin_que_gestion_confirme_que_miro_no_se_anula_ni_se_pregunta(
        en_el_isp, motor, admin_client, revisado):
    m = motor({"estado": "no_existe", "id_cliente": "9021"})
    antes = len(m.pedidos)
    r = _anular(admin_client, en_el_isp["id"], revisado=revisado)
    assert r.status_code == 400, r.content
    assert "Revisé" in r.json()["detail"] or "revisaste" in r.json()["detail"]
    assert len(m.pedidos) == antes
    assert _fila(en_el_isp["id"]).estado == ContratoDeServicio.EN_EL_ISP


@pytest.mark.parametrize("estado", [OrdenTrabajo.EN_SITIO, OrdenTrabajo.ASIGNADA])
def test_a4_con_la_orden_en_curso_no_se_ofrece_ni_se_pregunta(en_el_isp, motor, admin_client,
                                                              orden, estado):
    OrdenTrabajo.objects.filter(pk=orden.pk).update(estado_operativo=estado)
    assert _fila(en_el_isp["id"]).como_dict()["se_puede_anular_y_devolver"] is False
    m = motor({"estado": "no_existe", "id_cliente": "9021"})
    antes = len(m.pedidos)
    r = _anular(admin_client, en_el_isp["id"])
    assert r.status_code == 409, r.content
    assert len(m.pedidos) == antes, "se niega antes de preguntar al proveedor"


# =========================================================================== #
#  A. «NO EXISTE»: anula y devuelve
# =========================================================================== #
def test_a1_con_NO_EXISTE_anula_devuelve_y_deja_el_evento(en_el_isp, motor, admin_client,
                                                           admin_profile, orden):
    m = motor({"estado": "no_existe", "id_cliente": "9021"})
    r = _anular(admin_client, en_el_isp["id"])
    assert r.status_code == 200, r.content

    fila = _fila(en_el_isp["id"])
    assert fila.estado == ContratoDeServicio.ANULADO
    assert fila.anulado_por_id == admin_profile.id and "borró" in fila.motivo_anulacion
    o = OrdenTrabajo.objects.get(pk=orden.pk)
    assert o.estado_operativo == OrdenTrabajo.CORRECCION_REQUERIDA
    assert o.estado_validacion == OrdenTrabajo.REQUIERE_CORRECCION
    ev = EventoTrabajo.objects.filter(orden=orden,
                                      tipo="contrato_anulado_borrado_en_el_proveedor").first()
    assert ev is not None and ev.profile_id == admin_profile.id
    assert ev.datos.get("servicio_isp") == "9021" and ev.datos.get("contrato") == fila.numero
    assert m.rutas()[-1] == "sigue-en-el-proveedor"
    assert m.pedidos[-1]["json"]["id_servicio"] == "9021"


def test_a2_la_verificacion_del_contrato_queda_SIN_marcar_y_lo_demas_igual(
        en_el_isp, motor, admin_client, orden):
    motor({"estado": "no_existe", "id_cliente": "9021"})
    assert _anular(admin_client, en_el_isp["id"]).status_code == 200
    datos = OrdenTrabajo.objects.get(pk=orden.pk).datos
    assert "contrato_firmado" not in datos, "si no, el técnico la vería marcada por la vuelta anterior"
    assert datos.get("potencia") == "-19"


def test_a3_la_orden_puede_firmar_un_contrato_nuevo(en_el_isp, motor, admin_client, orden):
    motor({"estado": "no_existe", "id_cliente": "9021"})
    assert _anular(admin_client, en_el_isp["id"]).status_code == 200
    assert not ContratoDeServicio.objects.filter(orden=orden).exclude(
        estado=ContratoDeServicio.ANULADO).exists()


# =========================================================================== #
#  B. «EXISTE», «NO SE PUDO» o algo en vuelo: no se toca nada
# =========================================================================== #
@pytest.mark.parametrize("respuesta", [
    {"estado": "existe", "id_cliente": "9021"},
    {"estado": "no_se_pudo_comprobar"},
    ConnectionError("el motor no contesta"),
])
def test_b1_sin_un_NO_EXISTE_no_se_anula_ni_se_devuelve(en_el_isp, motor, admin_client,
                                                         orden, respuesta):
    motor(respuesta)
    r = _anular(admin_client, en_el_isp["id"])
    assert r.status_code == 409, r.content
    assert r.json()["detail"]
    assert _fila(en_el_isp["id"]).estado == ContratoDeServicio.EN_EL_ISP
    o = OrdenTrabajo.objects.get(pk=orden.pk)
    assert o.estado_validacion == OrdenTrabajo.APROBADO
    assert o.datos.get("contrato_firmado") == "Hecho"


@pytest.mark.parametrize("campo,valor", [
    ("activacion_estado", ContratoDeServicio.ACTIVACION_EN_CURSO),
    ("firma_proveedor_estado", ContratoDeServicio.FIRMA_PROVEEDOR_PEDIDA),
    ("completar_estado", ContratoDeServicio.COMPLETAR_PEDIDO),
    ("fotos_proveedor_estado", ContratoDeServicio.FOTOS_PEDIDAS),
])
def test_b2_con_algo_EN_VUELO_no_se_anula_ni_se_pregunta(en_el_isp, motor, admin_client,
                                                         campo, valor):
    ContratoDeServicio.objects.filter(pk=en_el_isp["id"]).update(**{campo: valor})
    m = motor({"estado": "no_existe"})
    antes = len(m.pedidos)
    r = _anular(admin_client, en_el_isp["id"])
    assert r.status_code == 409, r.content
    assert len(m.pedidos) == antes, "ni siquiera se pregunta al proveedor"
    assert _fila(en_el_isp["id"]).estado == ContratoDeServicio.EN_EL_ISP


def test_b3_sin_motivo_no_se_anula(en_el_isp, motor, admin_client):
    motor({"estado": "no_existe"})
    r = _anular(admin_client, en_el_isp["id"], motivo="  ")
    assert r.status_code == 400
    assert _fila(en_el_isp["id"]).estado == ContratoDeServicio.EN_EL_ISP


# =========================================================================== #
#  C. Solo gestión, y solo uno que ya está en el proveedor
# =========================================================================== #
def test_c1_el_tecnico_no_puede(en_el_isp, motor, user_client):
    motor({"estado": "no_existe"})
    assert _anular(user_client, en_el_isp["id"]).status_code == 403
    assert _fila(en_el_isp["id"]).estado == ContratoDeServicio.EN_EL_ISP


def test_c2_otra_empresa_no_lo_ve(en_el_isp, motor, org_b_client):
    motor({"estado": "no_existe"})
    assert _anular(org_b_client, en_el_isp["id"]).status_code in (403, 404)


def test_c3_uno_solo_FIRMADO_no_va_por_aca(firmar, apagada_o_sin_alta, motor, admin_client):
    c = apagada_o_sin_alta
    motor({"estado": "no_existe"})
    r = _anular(admin_client, c["id"])
    assert r.status_code == 409 and "Anular" in r.json()["detail"]


@pytest.fixture
def apagada_o_sin_alta(firmar, org_a):
    from campo.contrato import ConfiguracionDeContrato

    ConfiguracionDeContrato.objects.create(org=org_a, servidores=TRES_SERVIDORES,
                                           texto_condiciones="Primera...")
    return firmar()


def test_c4_la_pantalla_lee_si_se_puede(en_el_isp):
    d = _fila(en_el_isp["id"]).como_dict()
    assert d["se_puede_anular_y_devolver"] is True
    ContratoDeServicio.objects.filter(pk=en_el_isp["id"]).update(
        activacion_estado=ContratoDeServicio.ACTIVACION_EN_CURSO)
    assert _fila(en_el_isp["id"]).como_dict()["se_puede_anular_y_devolver"] is False


# =========================================================================== #
#  D. Reiniciar los intentos del contrato del proveedor
# =========================================================================== #
def _al_tope(contrato_id):
    from campo.contrato_del_proveedor import PEDIDOS_POR_CONTRATO

    ContratoDeServicio.objects.filter(pk=contrato_id).update(
        firma_en_el_proveedor=True,
        firma_proveedor_estado=ContratoDeServicio.FIRMA_PROVEEDOR_FALLIDA,
        firma_proveedor_intento=PEDIDOS_POR_CONTRATO,
        firma_proveedor_detalle="Se pidió demasiadas veces: revísalo en el proveedor.")


def test_d1_gestion_reinicia_y_es_otra_ronda(en_el_isp, admin_client, admin_profile,
                                              monkeypatch, django_capture_on_commit_callbacks):
    from campo import tasks

    encoladas = []
    monkeypatch.setattr(tasks.preparar_contrato_del_proveedor, "delay",
                        lambda *a: encoladas.append(a))
    _al_tope(en_el_isp["id"])
    assert _fila(en_el_isp["id"]).como_dict()["firma_proveedor"]["se_puede_reiniciar"] is True
    with django_capture_on_commit_callbacks(execute=True):
        r = admin_client.post(_url_reiniciar(en_el_isp["id"]), {}, format="json")
    assert r.status_code in (200, 202), r.content
    fila = _fila(en_el_isp["id"])
    assert fila.firma_proveedor_ronda == 2
    assert fila.firma_proveedor_intento == 1, "y sale el primer pedido de la ronda nueva"
    assert fila.firma_proveedor_estado == ContratoDeServicio.FIRMA_PROVEEDOR_PEDIDA
    assert fila.firma_proveedor_pedida_por_id == admin_profile.id
    assert encoladas, "se encola el pedido"


def test_d2_el_tecnico_no_reinicia_ni_se_reinicia_sin_tope(en_el_isp, admin_client, user_client):
    _al_tope(en_el_isp["id"])
    assert user_client.post(_url_reiniciar(en_el_isp["id"]), {}, format="json").status_code == 403
    ContratoDeServicio.objects.filter(pk=en_el_isp["id"]).update(firma_proveedor_intento=2)
    assert admin_client.post(_url_reiniciar(en_el_isp["id"]), {}, format="json").status_code == 409
    assert _fila(en_el_isp["id"]).firma_proveedor_ronda == 1


@pytest.mark.parametrize("ronda,viaja", [(3, 3), (1, None)])
def test_d3_la_ronda_viaja_al_motor_solo_desde_la_segunda(en_el_isp, motor, monkeypatch,
                                                         ronda, viaja):
    #  Desde la 2: con la 1 el cuerpo queda como siempre, y un motor que todavía
    #  no conoce la ronda (durante un despliegue) no lo rechaza.
    from campo import contrato_del_proveedor as cdp

    monkeypatch.setattr(cdp, "documentos_de", lambda orden: [
        {"nombre": "cedula.jpg", "titulo": "Cédula por delante", "base64": "eA=="}])
    ContratoDeServicio.objects.filter(pk=en_el_isp["id"]).update(
        firma_en_el_proveedor=True, firma_proveedor_intento=1, firma_proveedor_ronda=ronda,
        firma_proveedor_estado=ContratoDeServicio.FIRMA_PROVEEDOR_PEDIDA)
    m = motor({"estado": "preparado", "contrato_id": "4928", "usuario": "u@e"})
    cdp.preparar(_fila(en_el_isp["id"]))
    assert m.rutas()[-1] == "preparar-contrato-proveedor"
    assert m.pedidos[-1]["json"].get("ronda") == viaja


# =========================================================================== #
#  E. Sin contrato nuevo, la orden devuelta no se finaliza (lo frena el servidor)
# =========================================================================== #
#  En el teléfono, la verificación del contrato puede seguir marcada por la
#  vuelta anterior (vive en el borrador local) y subir con el cierre. Eso no
#  puede bastar: sin un contrato vigente, el servidor no deja finalizar.
def test_e1_devuelta_sin_contrato_nuevo_no_se_finaliza_aunque_suba_el_hecho(
        en_el_isp, motor, admin_client, user_client, orden):
    motor({"estado": "no_existe", "id_cliente": "9021"})
    assert _anular(admin_client, en_el_isp["id"]).status_code == 200
    OrdenTrabajo.objects.filter(pk=orden.pk).update(
        estado_operativo=OrdenTrabajo.EN_SITIO,
        datos={"contrato_firmado": "Hecho", "potencia": "-19"})
    o = OrdenTrabajo.objects.get(pk=orden.pk)
    r = user_client.post(f"/api/campo/trabajos/{orden.pk}/completar/", {}, format="json",
                         HTTP_IDEMPOTENCY_KEY="cierre-e1", HTTP_X_REVISION_BASE=str(o.revision))
    assert r.status_code == 400, r.content
    assert any(e.get("campo_id") == "contrato" for e in r.json().get("errores", [])), r.json()
    assert "contrato nuevo" in str(r.json())
    assert OrdenTrabajo.objects.get(pk=orden.pk).estado_operativo == OrdenTrabajo.EN_SITIO


def test_e2_una_orden_sin_esa_anulacion_no_se_frena_por_esto():
    from campo.contrato import falta_contrato_nuevo

    class _Orden:
        pk = None
    #  Sin el evento de la anulación no hay nada que exigir: la guarda no
    #  toca las órdenes de siempre.
    assert falta_contrato_nuevo(_Orden()) is False
