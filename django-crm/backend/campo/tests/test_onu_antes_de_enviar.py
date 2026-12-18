# -*- coding: utf-8 -*-
"""LA ONU SE ACTIVA ANTES DE ENVIAR A VALIDACION  --  06/12/2026.

El usuario: «como se hace si el tecnico se le olvido activar la onu». La app
no deja enviar sin activarla, con una salida («No pude activarla», con su
motivo) que le avisa a la oficina. Ver `campo/onu_antes_de_enviar.py`.

  A  EL DETALLE -- el servidor le dice a la app si esta orden la pide y si ya
     quedo activada, por el camino real (el endpoint del detalle).
  B  EL AVISO DEL TELEFONO -- llega por el endpoint de los datos, se guarda
     limpio y NUNCA se rechaza: un rechazo deja sin subir todas las respuestas
     de la orden.
  C  LO QUE VE LA OFICINA -- el punto de la ONU dice el motivo; activada, el
     aviso ya no importa.
  D  LA LIMPIEZA -- cada forma rara de aviso, a que queda.
"""
import pytest

from campo import onu_antes_de_enviar as O
from campo import plantillas as P
from campo.activacion_onu import ActivacionDeOnu
from campo.contrato import ConfiguracionDeContrato
from campo.models import AsignacionTrabajo, OrdenTrabajo, WorkType, WorkTypeVersion
from campo.tests.test_instalacion_validada import SERVIDORES, _contrato  # noqa: F401

pytestmark = pytest.mark.django_db

CON_BOTON = {"campos": [{"titulo": "Serial de la ONU", "paso": "Instalación"},
                        {"titulo": "Observaciones", "paso": "Cierre"}],
             "evidencias": [],
             "botones_por_paso": {"Instalación": ["onu"]}}
SIN_BOTON = {"campos": CON_BOTON["campos"], "evidencias": []}


def _orden(org, profile, definicion, numero=601):
    wt = WorkType.objects.create(org=org, codigo=f"traslado_servicio_{numero}",
                                 nombre="Instalación", labor="instalacion")
    v = WorkTypeVersion.objects.create(work_type=wt, version=1, schema_version=1,
                                       estado=WorkTypeVersion.PUBLICADA,
                                       esquema=P.componer(definicion))
    o = OrdenTrabajo.objects.create(
        org=org, numero=numero, tipo_trabajo_version=v, cliente_nombre="LAURA",
        cliente_direccion="Cra 21 # 45-12", cliente_telefono="3000000000",
        origen_sistema="wisphub", origen_tipo="ticket", origen_ref="#91301",
        estado_operativo=OrdenTrabajo.EN_SITIO, revision=1)
    AsignacionTrabajo.objects.create(orden=o, profile=profile, rol="tecnico_lider",
                                     es_principal=True)
    return o


@pytest.fixture
def config(org_a):
    return ConfiguracionDeContrato.objects.create(
        org=org_a, nit="900", servidores=SERVIDORES, crear_en_el_isp=True,
        validar_antes_de_activar=True, activar_onu=True)


@pytest.fixture
def orden(org_a, user_profile):
    return _orden(org_a, user_profile, CON_BOTON)


def _tipo(client, orden):
    r = client.get(f"/api/campo/trabajos/{orden.id}/")
    assert r.status_code == 200, r.content
    return r.json()["tipo"]


def _activacion(orden, estado, **kw):
    return ActivacionDeOnu.objects.create(org=orden.org, orden=orden, serial="FHTT1",
                                          estado=estado, **kw)


def _mandar(client, orden, valores, clave, revision_base=None):
    orden.refresh_from_db()
    return client.patch(f"/api/campo/trabajos/{orden.id}/datos/",
                        {"revision_base": revision_base or orden.revision, "valores": valores},
                        format="json", HTTP_IDEMPOTENCY_KEY=clave)


def _campo(orden, titulo):
    return next(c["id"] for c in orden.tipo_trabajo_version.esquema["campos"]
                if c["titulo"] == titulo)


def _punto(orden):
    from campo.revision_del_cierre import _de_la_instalacion

    orden.refresh_from_db()
    return {p["clave"]: p for p in _de_la_instalacion(orden)}["onu"]


# --------------------------------------------------------------------------- #
#  A. EL DETALLE
# --------------------------------------------------------------------------- #
def test_a1_la_pide_y_dice_si_ya_quedo_activada(user_client, orden, config):
    tipo = _tipo(user_client, orden)
    assert tipo["pide_activar_onu"] is True and tipo["onu_activada"] is False

    _activacion(orden, "fallida")
    assert _tipo(user_client, orden)["onu_activada"] is False, "un intento fallido no es activarla"
    _activacion(orden, "pedida")
    assert _tipo(user_client, orden)["onu_activada"] is False, "pedirla tampoco: todavía no quedó"
    _activacion(orden, "activada")
    tipo = _tipo(user_client, orden)
    assert tipo["pide_activar_onu"] is True and tipo["onu_activada"] is True


def test_a2_la_que_ya_estaba_activada_en_la_red_tambien_cuenta(user_client, orden, config):
    _activacion(orden, "ya_estaba")
    assert _tipo(user_client, orden)["onu_activada"] is True


def test_a3_con_la_empresa_APAGADA_no_la_pide_aunque_la_plantilla_tenga_el_boton(
        user_client, orden, config):
    ConfiguracionDeContrato.objects.filter(pk=config.pk).update(activar_onu=False)
    _activacion(orden, "activada")
    tipo = _tipo(user_client, orden)
    assert tipo["pide_activar_onu"] is False
    assert tipo["onu_activada"] is False, "si no la pide, no afirma nada de la activación"


def test_a4_SIN_el_boton_en_la_plantilla_no_la_pide(user_client, org_a, user_profile, config):
    """Sin el botón el técnico no tendría dónde activarla: exigírsela lo trabaría."""
    otra = _orden(org_a, user_profile, SIN_BOTON, numero=602)
    assert _tipo(user_client, otra)["pide_activar_onu"] is False


def test_a5_sin_configuracion_de_la_empresa_no_la_pide(user_client, orden):
    assert _tipo(user_client, orden)["pide_activar_onu"] is False


def test_a6_si_no_se_puede_saber_NO_tumba_el_detalle(user_client, orden, config, monkeypatch):
    import campo.contrato as C

    def roto(_org):
        raise RuntimeError("la base no contesto")

    monkeypatch.setattr(C, "configuracion_de", roto)
    tipo = _tipo(user_client, orden)
    assert tipo["pide_activar_onu"] is False and tipo["onu_activada"] is False


def test_a7_si_falla_leer_la_activacion_no_la_da_por_activada(user_client, orden, config,
                                                              monkeypatch):
    from campo import activacion_onu

    def roto(_orden):
        raise RuntimeError("la base no contesto")

    monkeypatch.setattr(activacion_onu, "ultima", roto)
    tipo = _tipo(user_client, orden)
    assert tipo["pide_activar_onu"] is True and tipo["onu_activada"] is False


def test_a8_la_configuracion_se_lee_UNA_vez_por_orden(orden, config, monkeypatch):
    """El detalle se pide por cada orden en cada sincronización del teléfono."""
    import campo.contrato as C
    from campo.serializers import OrdenTrabajoDetailSerializer

    real, veces = C.configuracion_de, []
    monkeypatch.setattr(C, "configuracion_de", lambda org: veces.append(1) or real(org))
    tipo = OrdenTrabajoDetailSerializer(orden).data["tipo"]
    assert tipo["pide_activar_onu"] is True and tipo["valida_una_persona"] is True
    assert len(veces) == 1, veces


# --------------------------------------------------------------------------- #
#  B. EL AVISO DEL TELEFONO
# --------------------------------------------------------------------------- #
def test_b1_el_aviso_llega_junto_con_las_respuestas_y_se_guarda(user_client, orden, config):
    serial = _campo(orden, "Serial de la ONU")
    r = _mandar(user_client, orden, {serial: "FHTT12345678",
                                     O.CLAVE: {"motivo": "sin_senal", "detalle": ""}}, "o-1")
    assert r.status_code == 200, r.content
    assert O.CLAVE in r.json()["validaciones"], "el teléfono borra de su cola lo que se confirmó"
    orden.refresh_from_db()
    assert orden.datos == {serial: "FHTT12345678",
                           O.CLAVE: {"motivo": "sin_senal", "detalle": ""}}
    assert O.declarado(orden)["texto"] == "no había señal en el sitio"


@pytest.mark.parametrize("crudo, guardado", [
    ({"motivo": "inventado", "detalle": "x"}, {"motivo": "otro", "detalle": "x"}),
    ({"motivo": "no_aparece", "detalle": "a" * 500}, {"motivo": "no_aparece", "detalle": "a" * 200}),
    ("sin_senal", {"motivo": "sin_senal", "detalle": ""}),
    ("la caja no tenía luz", {"motivo": "otro", "detalle": "la caja no tenía luz"}),
    (["sin_senal"], {"motivo": "otro", "detalle": ""}),
    ({"motivo": 7, "detalle": ["x"]}, {"motivo": "otro", "detalle": ""}),
    (True, {"motivo": "otro", "detalle": ""}),
])
def test_b2_un_aviso_mal_formado_NUNCA_se_rechaza(user_client, orden, config, crudo, guardado):
    """Un rechazo deja en el teléfono, sin subir, TODAS las respuestas de la orden."""
    serial = _campo(orden, "Serial de la ONU")
    r = _mandar(user_client, orden, {serial: "FHTT1", O.CLAVE: crudo}, "o-2")
    assert r.status_code == 200, r.content
    orden.refresh_from_db()
    assert orden.datos[serial] == "FHTT1", "la respuesta que venía con el aviso se guardó"
    assert orden.datos[O.CLAVE] == guardado


def test_b3_el_tecnico_puede_QUITAR_el_aviso(user_client, orden, config):
    assert _mandar(user_client, orden, {O.CLAVE: {"motivo": "dio_error"}}, "o-3").status_code == 200
    assert O.declarado(OrdenTrabajo.objects.get(pk=orden.pk))["motivo"] == "dio_error"
    assert _mandar(user_client, orden, {O.CLAVE: None}, "o-4").status_code == 200
    orden.refresh_from_db()
    assert orden.datos[O.CLAVE] is None and O.declarado(orden) is None


def test_b4_solo_ESA_clave_pasa_sin_ser_de_la_plantilla(user_client, orden, config):
    """El control: otra clave que la plantilla no conoce se sigue rechazando."""
    r = _mandar(user_client, orden, {"_onu_otra_cosa": {"motivo": "sin_senal"}}, "o-5")
    assert r.status_code == 400, r.content
    r = _mandar(user_client, orden, {"inventado": "x", O.CLAVE: {"motivo": "sin_senal"}}, "o-6")
    assert r.status_code == 400, "un dato inventado sigue rechazando el lote"
    orden.refresh_from_db()
    assert not orden.datos, "y con el lote rechazado no se guarda nada, tampoco el aviso"


def test_b5_reenviar_el_aviso_con_la_revision_vieja_NO_choca(user_client, orden, config):
    """Lo guardado está LIMPIO y puede no ser idéntico a lo que el teléfono
    vuelve a mandar: si chocara, la cola del teléfono no se vaciaría nunca."""
    obs = _campo(orden, "Observaciones")
    largo = {"motivo": "no_aparece", "detalle": "  la  ONU   no prende  "}
    assert _mandar(user_client, orden, {O.CLAVE: largo}, "o-7", revision_base=1).status_code == 200
    orden.refresh_from_db()
    assert orden.revision == 2 and orden.datos[O.CLAVE]["detalle"] == "la ONU no prende"
    r = _mandar(user_client, orden, {O.CLAVE: largo, obs: "listo"}, "o-8", revision_base=1)
    assert r.status_code == 200, r.content
    #  El control: un dato de la plantilla que cambió por debajo SÍ choca.
    r = _mandar(user_client, orden, {O.CLAVE: largo, obs: "otra cosa"}, "o-9", revision_base=1)
    assert r.status_code == 409, r.content


# --------------------------------------------------------------------------- #
#  C. LO QUE VE LA OFICINA
# --------------------------------------------------------------------------- #
def test_c1_sin_aviso_el_punto_dice_lo_de_siempre(orden, config, user_profile):
    _contrato(orden, user_profile)
    p = _punto(orden)
    assert p["ok"] is None and "no aparece activada desde la app" in p["texto"]
    assert "aviso_del_tecnico" not in p


def test_c2_con_el_aviso_el_punto_dice_EL_MOTIVO_y_que_hacer(user_client, orden, config,
                                                             user_profile):
    _contrato(orden, user_profile)
    assert _mandar(user_client, orden, {O.CLAVE: {"motivo": "sin_senal"}}, "o-10").status_code == 200
    p = _punto(orden)
    assert p["ok"] is None, "sigue en duda: lo resuelve la persona, no frena sola la orden"
    assert p["aviso_del_tecnico"] is True
    assert p["texto"] == ("El técnico avisó que no pudo activar la ONU: no había señal en el "
                          "sitio. Actívala en SmartOLT antes de aprobar, o devuélvele el trabajo.")


def test_c3_el_motivo_escrito_por_el_tecnico_se_lee_tal_cual(user_client, orden, config,
                                                             user_profile):
    _contrato(orden, user_profile)
    _mandar(user_client, orden, {O.CLAVE: {"motivo": "otro",
                                           "detalle": "El cliente no dejó entrar al cuarto."}}, "o-11")
    assert ("no pudo activar la ONU: El cliente no dejó entrar al cuarto. Actívala"
            in _punto(orden)["texto"])
    _mandar(user_client, orden, {O.CLAVE: {"motivo": "no_aparece", "detalle": "probé 3 veces"}}, "o-12")
    assert "la ONU no apareció en la red (probé 3 veces). Actívala" in _punto(orden)["texto"]


def test_c4_ACTIVADA_el_aviso_ya_no_importa(user_client, orden, config, user_profile):
    """Avisó sin señal, caminó dos cuadras y la activó: manda lo que pasó en la red."""
    _contrato(orden, user_profile)
    _mandar(user_client, orden, {O.CLAVE: {"motivo": "sin_senal"}}, "o-13")
    _activacion(orden, "activada", olt="3", placa="3", puerto="15")
    p = _punto(orden)
    assert p["ok"] is True and "ONU activada en la red" in p["texto"]
    assert "avisó" not in p["texto"] and "aviso_del_tecnico" not in p


def test_c5_ACTIVANDOSE_tampoco_se_dice_el_aviso(user_client, orden, config, user_profile):
    _contrato(orden, user_profile)
    _mandar(user_client, orden, {O.CLAVE: {"motivo": "sin_senal"}}, "o-14")
    _activacion(orden, "en_curso")
    assert _punto(orden)["texto"] == "La ONU se está activando en la red."


def test_c6_un_intento_FALLIDO_con_aviso_dice_el_aviso(user_client, orden, config, user_profile):
    _contrato(orden, user_profile)
    _activacion(orden, "fallida")
    _mandar(user_client, orden, {O.CLAVE: {"motivo": "dio_error"}}, "o-15")
    assert "avisó que no pudo activar la ONU: la activación dio error." in _punto(orden)["texto"]


def test_c6b_la_que_YA_ESTABA_activada_no_se_dice_como_un_no_pude(user_client, orden, config,
                                                                 user_profile):
    """Buscar solo lee: no deja ningún pedido. La app avisa sola que la encontró
    ya activada, y la oficina la mira: puede no ser la ONU de este cliente."""
    from campo.services.formulario_del_trabajo import formulario_del_trabajo

    _contrato(orden, user_profile)
    _mandar(user_client, orden, {O.CLAVE: {"motivo": "ya_estaba",
                                           "detalle": "serial FHTT12345678"}}, "o-18")
    p = _punto(orden)
    assert p["ok"] is None, "la persona la mira igual: no se da por buena sola"
    assert p["texto"] == ("El técnico avisó que la ONU ya estaba activada en la red (serial "
                          "FHTT12345678): revisa en SmartOLT que sea la de este cliente antes "
                          "de aprobar.")
    assert "no pudo" not in p["texto"]
    fila = next(c for c in formulario_del_trabajo(orden)["campos"] if c["id"] == O.CLAVE)
    assert fila["titulo"] == "La ONU"
    assert fila["valor"] == "ya estaba activada en la red (serial FHTT12345678)"


def test_c7_en_el_formulario_del_trabajo_sale_con_SUS_PALABRAS_no_con_la_clave(
        user_client, orden, config):
    from campo.services.formulario_del_trabajo import formulario_del_trabajo

    orden.refresh_from_db()
    assert O.CLAVE not in {c["id"] for c in formulario_del_trabajo(orden)["campos"]}
    _mandar(user_client, orden, {O.CLAVE: {"motivo": "no_aparece"}}, "o-16")
    orden.refresh_from_db()
    fila = [c for c in formulario_del_trabajo(orden)["campos"] if c["id"] == O.CLAVE]
    assert fila == [{"id": O.CLAVE, "titulo": "No pudo activar la ONU", "tipo": None,
                     "valor": "la ONU no apareció en la red",
                     "obligatorio": False, "sin_responder": False}]
    #  Quitado el aviso, no queda ni la fila ni la clave cruda.
    _mandar(user_client, orden, {O.CLAVE: None}, "o-17")
    orden.refresh_from_db()
    assert O.CLAVE not in {c["id"] for c in formulario_del_trabajo(orden)["campos"]}


@pytest.mark.parametrize("guardado", [
    {"motivo": "otro", "detalle": "El cliente Juan, tel 3001234567, no dejó entrar"},
    #  Con otra forma (un texto suelto, escrito por fuera de la limpieza) tampoco.
    "El cliente Juan, tel 3001234567, no dejó entrar",
])
def test_c8_el_COTEJO_con_el_ticket_NO_LLEVA_el_aviso_al_modelo(orden, config, monkeypatch,
                                                                guardado):
    """El aviso es texto libre del técnico para la oficina: no dice qué se hizo
    para atender el ticket, y al modelo iría sin redactar."""
    from campo import cotejo_del_reporte as CR
    from campo import revision_del_cierre as RC

    obs = _campo(orden, "Observaciones")
    OrdenTrabajo.objects.filter(pk=orden.pk).update(
        datos={obs: "Se instaló la ONU y quedó navegando", O.CLAVE: guardado})
    orden.refresh_from_db()
    enviado = {}

    class _Respuesta:
        status_code = 200

        def json(self):
            return {"veredicto": "coincide", "motivo": ""}

    def _post(url, params=None, headers=None, json=None, timeout=None):
        enviado.update(json or {})
        return _Respuesta()

    monkeypatch.setattr("requests.post", _post)
    monkeypatch.setattr(CR, "_motor", lambda: ("http://motor", {}))
    monkeypatch.setattr(CR, "_tenant_de", lambda org: "empresa")
    monkeypatch.setattr(RC, "el_ticket", lambda orden: {
        "asunto": "Instalación", "caso": "Instalar internet", "diagnostico_previo": ""})
    monkeypatch.setattr(RC, "_cierre_de_esta_vuelta", lambda orden: None)
    CR.cotejar(orden)
    assert "Se instaló la ONU y quedó navegando" in enviado.get("que_hizo", ""), \
        f"el cotejo tiene que haber salido: {enviado}"
    assert O.CLAVE not in enviado["que_hizo"]
    assert "3001234567" not in enviado["que_hizo"] and "no dejó entrar" not in enviado["que_hizo"]


# --------------------------------------------------------------------------- #
#  D. LA LIMPIEZA
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("crudo", [None, "", False, 0, {}, []])
def test_d1_lo_vacio_es_que_NO_hay_aviso(crudo):
    assert O.limpiar(crudo) is None


def test_d2_el_detalle_se_acota_y_se_le_quitan_los_saltos():
    limpio = O.limpiar({"motivo": " SIN_SENAL ", "detalle": "  no\nhabía \t señal  " + "x" * 400})
    assert limpio["motivo"] == "sin_senal"
    assert limpio["detalle"].startswith("no había señal x") and len(limpio["detalle"]) == O.MAX_DETALLE


def test_d3_separar_no_toca_un_envio_que_no_trae_el_aviso():
    valores = {"serial": "X"}
    resto, aviso = O.separar(valores)
    assert resto is valores and aviso == {}
    resto, aviso = O.separar({"serial": "X", O.CLAVE: {"motivo": "otro", "detalle": "y"}})
    assert resto == {"serial": "X"} and aviso == {O.CLAVE: {"motivo": "otro", "detalle": "y"}}
