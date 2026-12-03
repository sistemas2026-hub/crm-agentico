# -*- coding: utf-8 -*-
"""EL CENSO DE UNA CAJA LLENA, del lado de la orden (02/12/2026).

Ver campo/censo_de_caja.py. El motor se reemplaza por uno falso: lo que se
prueba aca es lo que se guarda, lo que ve cada uno y quien puede que.

  A  PEDIR -- se guarda y se encola; lo mal anotado no.
  B  CONSULTAR -- una linea por precinto; un veredicto raro no es «libre».
  C  LO QUE VE EL TECNICO -- nunca el cliente.
  D  USAR UN PUERTO -- solo uno libre, uno por orden, y avisa a la oficina.
  E  LA OFICINA -- lo por limpiar no se pierde; limpiar; solo gestion.
"""
import pytest

from campo import censo_de_caja as C
from campo.models import AsignacionTrabajo, OrdenTrabajo, WorkType, WorkTypeVersion

pytestmark = pytest.mark.django_db

CAJA = "CTO - 2 LA CANDELARIA 2"
RESPUESTA = {"disponible": True, "precintos": [
    {"precinto": "9429", "veredicto": "libre", "motivo": "cancelado",
     "servicios": ["SRV-901"], "estados": ["Cancelado"]},
    {"precinto": "0123", "veredicto": "ocupado", "motivo": "en_uso",
     "servicios": ["SRV-902"], "estados": ["Activo"]},
    {"precinto": "7777", "veredicto": "revisar", "motivo": "otra_caja",
     "servicios": ["SRV-904"], "estados": ["Cancelado"]},
]}


@pytest.fixture
def orden(org_a, user_profile):
    wt = WorkType.objects.create(org=org_a, codigo="instalacion", nombre="Instalación",
                                 labor="instalacion")
    v = WorkTypeVersion.objects.create(work_type=wt, version=1, schema_version=1,
                                       estado=WorkTypeVersion.PUBLICADA,
                                       esquema={"campos": [], "evidencias": []})
    o = OrdenTrabajo.objects.create(org=org_a, numero=901, tipo_trabajo_version=v,
                                    cliente_nombre="CLIENTE", revision=1,
                                    estado_operativo=OrdenTrabajo.EN_EJECUCION
                                    if hasattr(OrdenTrabajo, "EN_EJECUCION") else OrdenTrabajo.ASIGNADA)
    AsignacionTrabajo.objects.create(orden=o, profile=user_profile, rol="tecnico_lider",
                                     es_principal=True)
    return o


@pytest.fixture
def motor(monkeypatch):
    """El motor falso: contesta lo que se le diga y anota lo que se le pidio."""
    estado = {"respuesta": (200, RESPUESTA), "pedidos": [], "encolados": [],
              "config": (200, {"disponible": True, "estados_que_liberan": ["Cancelado"]})}

    def llamar(org_id, ruta, *, metodo="POST", cuerpo=None, espera=0):
        estado["pedidos"].append((metodo, ruta, cuerpo))
        if ruta.endswith("/configuracion"):
            return estado["config"]
        return estado["respuesta"]

    monkeypatch.setattr(C, "_llamar", llamar)
    from campo import tasks
    monkeypatch.setattr(tasks.consultar_censo_de_caja, "delay",
                        lambda *a: estado["encolados"].append(a))
    return estado


def _pedir_y_consultar(orden, user_profile, motor, precintos=("9429", "0123", "7777")):
    c = C.pedir(orden, user_profile, caja=CAJA, precintos=list(precintos))
    _, _, lista = motor["encolados"][-1]
    C.consultar(c, lista)
    c.refresh_from_db()
    return c


# =========================================================================== #
#  A. PEDIR
# =========================================================================== #
def test_a1_se_guarda_CONSULTANDO_y_se_encola_tal_cual(orden, user_profile, motor):
    c = C.pedir(orden, user_profile, caja="  CTO - 2   LA CANDELARIA 2 ", precintos=["0123", "9429"])
    assert (c.estado, c.caja) == (C.CensoDeCaja.CONSULTANDO, CAJA)
    assert motor["encolados"] == [(str(orden.org_id), str(c.id), ["0123", "9429"])], \
        "el precinto viaja tal cual: con su cero adelante"


@pytest.mark.parametrize("caja,precintos,dice", [
    ("", ["9429"], "caja"), (CAJA, [], "precinto"), (CAJA, ["  "], "precinto"),
    (CAJA, "9429", "precinto"),
])
def test_a2_lo_mal_anotado_no_se_guarda(orden, user_profile, motor, caja, precintos, dice):
    with pytest.raises(C.CensoInvalido, match=dice):
        C.pedir(orden, user_profile, caja=caja, precintos=precintos)
    assert not C.CensoDeCaja.objects.exists()


def test_a3_si_no_se_puede_encolar_lo_dice(orden, user_profile, motor, monkeypatch):
    from campo import tasks

    def rompe(*a):
        raise ConnectionError("sin broker")

    monkeypatch.setattr(tasks.consultar_censo_de_caja, "delay", rompe)
    c = C.pedir(orden, user_profile, caja=CAJA, precintos=["9429"])
    assert c.estado == C.CensoDeCaja.NO_SE_PUDO


# =========================================================================== #
#  B. CONSULTAR
# =========================================================================== #
def test_b1_una_linea_por_precinto_en_orden(orden, user_profile, motor):
    c = _pedir_y_consultar(orden, user_profile, motor)
    assert c.estado == C.CensoDeCaja.LISTO
    assert [(l.precinto, l.veredicto, l.motivo) for l in c.lineas.all()] == [
        ("9429", "libre", "cancelado"), ("0123", "ocupado", "en_uso"), ("7777", "revisar", "otra_caja")]
    assert motor["pedidos"][-1] == ("POST", "/interno/censo/precintos",
                                    {"caja": CAJA, "precintos": ["9429", "0123", "7777"]})


def test_b2_UN_VEREDICTO_QUE_NO_SE_RECONOCE_no_es_libre(orden, user_profile, motor):
    motor["respuesta"] = (200, {"disponible": True, "precintos": [
        {"precinto": "9429", "veredicto": "LIBRE!!", "motivo": "cancelado"}]})
    c = _pedir_y_consultar(orden, user_profile, motor, ["9429"])
    linea = c.lineas.get()
    assert (linea.veredicto, linea.motivo) == ("no_se_pudo", "no_se_pudo_leer")


@pytest.mark.parametrize("respuesta,estado", [
    (None, "no_se_pudo"),
    ((500, {"error": "x"}), "no_se_pudo"),
    ((200, {"disponible": False, "precintos": []}), "no_disponible"),
])
def test_b3_sin_motor_o_sin_censo_encendido_lo_dice(orden, user_profile, motor, respuesta, estado):
    motor["respuesta"] = respuesta
    c = _pedir_y_consultar(orden, user_profile, motor, ["9429"])
    assert c.estado == estado and not c.lineas.exists()


# =========================================================================== #
#  C. LO QUE VE EL TECNICO
# =========================================================================== #
def test_c1_POR_HTTP_el_tecnico_ve_el_veredicto_y_NUNCA_el_cliente(user_client, orden, user_profile,
                                                                  motor):
    url = f"/api/campo/trabajos/{orden.id}/censo-de-caja/"
    r = user_client.post(url, {"caja": CAJA, "precintos": ["9429", "0123", "7777"]},
                         format="json", HTTP_IDEMPOTENCY_KEY="censo-1")
    assert r.status_code == 202, r.content
    c = C.CensoDeCaja.objects.get()
    C.consultar(c, motor["encolados"][-1][2])
    d = user_client.get(url).json()
    assert d["disponible"] is True
    assert [(p["precinto"], p["veredicto"]) for p in d["censo"]["precintos"]] == [
        ("9429", "libre"), ("0123", "ocupado"), ("7777", "revisar")]
    assert "puedes usar este puerto" in d["censo"]["precintos"][0]["motivo"]
    texto = str(d)
    for dato in ("SRV-90", "Cancelado", "Activo", "servicios", "estados"):
        assert dato not in texto, f"«{dato}» no le llega al técnico"


def test_c2_sin_motor_disponible_es_NONE_no_false(user_client, orden, motor):
    motor["config"] = None
    d = user_client.get(f"/api/campo/trabajos/{orden.id}/censo-de-caja/").json()
    assert d["disponible"] is None, "no saber no es «tu empresa no lo tiene»"


# =========================================================================== #
#  D. USAR UN PUERTO
# =========================================================================== #
def test_d1_USAR_un_puerto_libre_queda_por_limpiar_y_avisa(user_client, orden, user_profile,
                                                           admin_profile, motor):
    from common.models import Notification

    c = _pedir_y_consultar(orden, user_profile, motor)
    libre = c.lineas.get(precinto="9429")
    r = user_client.post(f"/api/campo/trabajos/{orden.id}/censo-de-caja/usar/",
                         {"linea_id": str(libre.id)}, format="json", HTTP_IDEMPOTENCY_KEY="usar-1")
    assert r.status_code == 200, r.content
    libre.refresh_from_db()
    assert libre.usada and libre.limpieza == "por_limpiar"
    assert Notification.objects.filter(recipient=admin_profile,
                                       verb="censo_de_caja_puerto_usado").exists()


@pytest.mark.parametrize("precinto,dice", [("0123", "salió libre"), ("7777", "salió libre")])
def test_d2_NO_SE_USA_un_puerto_ocupado_o_por_revisar(orden, user_profile, motor, precinto, dice):
    c = _pedir_y_consultar(orden, user_profile, motor)
    with pytest.raises(C.CensoInvalido, match=dice):
        C.usar(orden, user_profile, c.lineas.get(precinto=precinto).id)


def test_d3_UN_PUERTO_POR_ORDEN_y_repetir_no_duplica(orden, user_profile, motor):
    motor["respuesta"] = (200, {"disponible": True, "precintos": [
        {"precinto": "9429", "veredicto": "libre", "motivo": "cancelado"},
        {"precinto": "8888", "veredicto": "libre", "motivo": "cancelado"}]})
    c = _pedir_y_consultar(orden, user_profile, motor, ["9429", "8888"])
    a, b = c.lineas.all()
    C.usar(orden, user_profile, a.id)
    C.usar(orden, user_profile, a.id)   # repetir el mismo: no falla, no duplica
    with pytest.raises(C.CensoInvalido, match="Ya usaste otro puerto"):
        C.usar(orden, user_profile, b.id)


def test_d4_una_linea_de_OTRA_orden_o_un_id_raro_no_se_usa(orden, user_profile, motor, org_a):
    with pytest.raises(C.CensoInvalido):
        C.usar(orden, user_profile, "no-es-un-id")
    import uuid
    with pytest.raises(C.CensoInvalido):
        C.usar(orden, user_profile, uuid.uuid4())
    #  Una linea REAL y libre, pero de otra orden (la auditoria de frontera
    #  midio que sin esto, quitar el filtro por orden quedaba en verde).
    otra = OrdenTrabajo.objects.create(org=org_a, numero=902, tipo_trabajo_version=orden.tipo_trabajo_version,
                                       cliente_nombre="OTRO", revision=1,
                                       estado_operativo=orden.estado_operativo)
    ajena = _pedir_y_consultar(otra, user_profile, motor).lineas.get(precinto="9429")
    with pytest.raises(C.CensoInvalido, match="no es de un censo de esta orden"):
        C.usar(orden, user_profile, ajena.id)


def test_d5_SOLO_EL_ULTIMO_CENSO_vale(orden, user_profile, motor):
    viejo = _pedir_y_consultar(orden, user_profile, motor)
    _pedir_y_consultar(orden, user_profile, motor)
    with pytest.raises(C.CensoInvalido, match="ya no es el último"):
        C.usar(orden, user_profile, viejo.lineas.get(precinto="9429").id)


def test_d6_un_censo_de_MAS_DE_4_HORAS_no_vale(orden, user_profile, motor):
    import datetime as dt

    c = _pedir_y_consultar(orden, user_profile, motor)
    C.CensoDeCaja.objects.filter(pk=c.pk).update(
        created_at=c.created_at - dt.timedelta(hours=4, minutes=1))
    with pytest.raises(C.CensoInvalido, match="más de 4 horas"):
        C.usar(orden, user_profile, c.lineas.get(precinto="9429").id)


# =========================================================================== #
#  E. LA OFICINA
# =========================================================================== #
def test_e1_la_oficina_ve_el_cliente_y_lo_por_limpiar_y_LO_LIMPIA(admin_client, user_client, orden,
                                                                  user_profile, motor):
    c = _pedir_y_consultar(orden, user_profile, motor)
    libre = c.lineas.get(precinto="9429")
    C.usar(orden, user_profile, libre.id)
    assert user_client.get("/api/campo/censos-de-caja/").status_code == 403
    d = admin_client.get("/api/campo/censos-de-caja/").json()
    assert d["censos"][0]["precintos"][0]["servicios"] == ["SRV-901"], "la oficina sí ve el cliente"
    assert [p["precinto"] for p in d["por_limpiar"]] == ["9429"]
    r = admin_client.post(f"/api/campo/censos-de-caja/lineas/{libre.id}/limpiada/")
    assert r.status_code == 200, r.content
    assert admin_client.get("/api/campo/censos-de-caja/").json()["por_limpiar"] == []
    r = admin_client.post(f"/api/campo/censos-de-caja/lineas/{libre.id}/limpiada/")
    assert r.status_code == 400, "dos veces no"


def test_e2_LO_POR_LIMPIAR_no_se_pierde_aunque_haya_muchos_censos(orden, user_profile, motor, org_a):
    c = _pedir_y_consultar(orden, user_profile, motor)
    C.usar(orden, user_profile, c.lineas.get(precinto="9429").id)
    for _ in range(3):
        _pedir_y_consultar(orden, user_profile, motor)
    d = C.para_la_oficina(org_a, limite=2)
    #  Los dos ultimos son de la misma orden: van juntos (03/12/2026).
    assert len(d["censos"]) == 1 and len(d["censos"][0]["anteriores"]) == 1
    assert [p["precinto"] for p in d["por_limpiar"]] == ["9429"]


def test_e3_la_configuracion_la_ve_gestion_y_LA_CAMBIA_SOLO_ADMIN(admin_client, user_client,
                                                                user_profile, motor):
    url = "/api/campo/censos-de-caja/configuracion/"
    assert user_client.get(url).status_code == 403
    assert admin_client.get(url).json()["estados_que_liberan"] == ["Cancelado"]
    #  Un SUPERVISOR la ve, pero no la cambia: decide que cables se
    #  desconectan (auditoria de frontera, 02/12/2026).
    user_profile.role = "SUPERVISOR"
    user_profile.save(update_fields=["role"])
    assert user_client.get(url).status_code == 200
    assert user_client.put(url, {"estados_que_liberan": ["Suspendido"]}, format="json").status_code == 403
    assert not any(m == "PUT" for m, _, _ in motor["pedidos"])
    motor["config"] = (200, {"estados_que_liberan": ["Cancelado", "Retirado"], "disponible": True})
    r = admin_client.put(url, {"estados_que_liberan": ["Cancelado", "Retirado"]}, format="json")
    assert r.status_code == 200
    metodo, ruta, cuerpo = motor["pedidos"][-1]
    assert (metodo, ruta) == ("PUT", "/interno/censo/configuracion")
    assert cuerpo["estados_que_liberan"] == ["Cancelado", "Retirado"]
    assert cuerpo.get("autor"), "queda quién lo cambió en el historial de la config"
    assert admin_client.put(url, {"otra_cosa": 1}, format="json").status_code == 400


# =========================================================================== #
#  F. LA CAJA SIN MARCA  --  03/12/2026
# =========================================================================== #
@pytest.mark.parametrize("caja", [C.CAJA_SIN_MARCA, "  SIN   marca "])
def test_f1_SIN_MARCA_el_otra_caja_dice_por_que_va_a_la_oficina(orden, user_profile, motor, caja):
    c = C.pedir(orden, user_profile, caja=caja, precintos=["9429", "0123", "7777"])
    C.consultar(c, motor["encolados"][-1][2])
    lineas = {l.precinto: l.para_el_tecnico() for l in c.lineas.all()}
    assert lineas["7777"]["motivo"] == C.MOTIVO_SIN_MARCA
    assert lineas["7777"]["veredicto"] == "revisar", "sin marca NO libera: sigue a la oficina"
    #  Los otros motivos no cambian.
    assert "puedes usar este puerto" in lineas["9429"]["motivo"]
    assert "no lo toques" in lineas["0123"]["motivo"]


def test_f2_CON_MARCA_el_otra_caja_sigue_como_siempre(orden, user_profile, motor):
    c = _pedir_y_consultar(orden, user_profile, motor)
    linea = c.lineas.get(precinto="7777").para_el_tecnico()
    assert linea["motivo"] == C.LineaDeCenso.MOTIVOS["otra_caja"]


def test_e4_la_config_del_PON_y_la_direccion_LLEGA_al_motor(admin_client, motor):
    """03/12/2026: sin esto la pantalla las mandaba y el backend las tiraba."""
    url = "/api/campo/censos-de-caja/configuracion/"
    motor["config"] = (200, {"estados_con_onu": ["Activo"], "umbral_de_direccion": 0.25,
                             "disponible": True})
    r = admin_client.put(url, {"estados_con_onu": ["Activo"], "umbral_de_direccion": 0.25},
                         format="json")
    assert r.status_code == 200
    _, _, cuerpo = motor["pedidos"][-1]
    assert cuerpo["estados_con_onu"] == ["Activo"]
    assert cuerpo["umbral_de_direccion"] == 0.25


# =========================================================================== #
#  G. EL PON Y LA DIRECCION  --  03/12/2026
# =========================================================================== #
PON = {"olt": "3", "nombre_olt": "OLT-X7", "tarjeta": "1", "puerto": "3", "caja": "CTO 56"}
CON_SEÑALES = {"disponible": True, "pon_de_la_caja": PON, "precintos": [
    {"precinto": "9429", "veredicto": "libre", "motivo": "cancelado", "pon": "sin_dato",
     "direccion": "no_se_parece", "similitud_de_direccion": 0.08, "servicios": ["1"]},
    {"precinto": "0123", "veredicto": "ocupado", "motivo": "en_uso", "pon": "otro_pon",
     "direccion": "se_parece", "similitud_de_direccion": 0.5, "servicios": ["2"]},
    {"precinto": "5555", "veredicto": "revisar", "motivo": "sin_cliente", "pon": "raro",
     "direccion": "???", "similitud_de_direccion": "x"},
]}


def test_g1_se_guardan_las_señales_y_lo_raro_queda_SIN_DATO(orden, user_profile, motor):
    motor["respuesta"] = (200, CON_SEÑALES)
    c = _pedir_y_consultar(orden, user_profile, motor, ["9429", "0123", "5555"])
    assert c.pon_de_la_caja == PON
    lineas = {l.precinto: l for l in c.lineas.all()}
    assert (lineas["9429"].pon, lineas["9429"].direccion, lineas["9429"].similitud_de_direccion) == (
        "sin_dato", "no_se_parece", 0.08)
    assert lineas["0123"].pon == "otro_pon"
    assert (lineas["5555"].pon, lineas["5555"].direccion, lineas["5555"].similitud_de_direccion) == (
        "sin_dato", "sin_dato", None), "un valor que no reconozco no es una señal"


def test_g2_el_tecnico_ve_el_aviso_y_el_PON_pero_NO_la_similitud(orden, user_profile, motor):
    motor["respuesta"] = (200, CON_SEÑALES)
    c = _pedir_y_consultar(orden, user_profile, motor, ["9429", "0123", "5555"])
    d = c.para_el_tecnico()
    assert d["pon_de_la_caja"] == "Puerto PON de la caja: OLT-X7 · tarjeta 1 · puerto 3 (CTO 56)"
    avisos = {p["precinto"]: p["aviso"] for p in d["precintos"]}
    assert avisos["0123"] == C.AVISO_OTRO_PON
    assert avisos["9429"] == C.AVISO_DIRECCION, "también en el precinto libre"
    assert avisos["5555"] == ""
    assert "similitud" not in str(d)


def test_g3_la_oficina_sabe_DONDE_BUSCAR_el_precinto_sin_cliente(orden, user_profile, motor):
    motor["respuesta"] = (200, CON_SEÑALES)
    c = _pedir_y_consultar(orden, user_profile, motor, ["9429", "0123", "5555"])
    lineas = {p["precinto"]: p for p in c.para_la_oficina()["precintos"]}
    assert lineas["5555"]["donde_buscar"] == (
        "Búscalo en OLT-X7 · tarjeta 1 · puerto 3: es el cliente de ese puerto que no "
        "tiene precinto cargado.")
    assert lineas["9429"]["donde_buscar"] == "", "solo en el que no tiene cliente"
    sin_pon = {**CON_SEÑALES, "pon_de_la_caja": None}
    motor["respuesta"] = (200, sin_pon)
    c = _pedir_y_consultar(orden, user_profile, motor, ["9429", "0123", "5555"])
    assert {p["precinto"]: p["donde_buscar"] for p in c.para_la_oficina()["precintos"]}["5555"] == ""
    assert c.para_el_tecnico()["pon_de_la_caja"] == ""


OTRO = {"olt": "3", "nombre_olt": "OLT-X7", "tarjeta": "2", "puerto": "7", "caja": "CTO 9"}


def test_g6_la_oficina_ve_EN_CUAL_PUERTO_figura_el_de_otro_PON(orden, user_profile, motor):
    """03/12/2026, el usuario con el 2816 en pantalla: «otro puerto», pero cual."""
    precintos = [{**CON_SEÑALES["precintos"][1], "pon_donde_figura": OTRO},
                 #  Coincide pero el motor manda un PON: no se dice nada.
                 {**CON_SEÑALES["precintos"][0], "pon": "coincide", "pon_donde_figura": OTRO},
                 #  Uno a medias (sin OLT) no es un PON.
                 {**CON_SEÑALES["precintos"][2], "pon": "otro_pon",
                  "pon_donde_figura": {"tarjeta": "2"}}]
    motor["respuesta"] = (200, {**CON_SEÑALES, "precintos": precintos})
    c = _pedir_y_consultar(orden, user_profile, motor, ["0123", "9429", "5555"])
    oficina = {p["precinto"]: p for p in c.para_la_oficina()["precintos"]}
    assert oficina["0123"]["donde_figura"] == "Figura en OLT-X7 · tarjeta 2 · puerto 7 (CTO 9)."
    assert oficina["9429"]["donde_figura"] == ""
    assert oficina["5555"]["donde_figura"] == ""
    tecnico = {p["precinto"]: p for p in c.para_el_tecnico()["precintos"]}
    assert "donde_figura" not in tecnico["0123"] and "tarjeta 2" not in str(tecnico)


def test_g7_los_censos_de_UNA_ORDEN_van_juntos_el_ultimo_arriba(orden, user_profile, motor, org_a):
    """03/12/2026: seis «Consultar» de la OT-575 eran seis filas iguales."""
    primero = _pedir_y_consultar(orden, user_profile, motor)
    segundo = _pedir_y_consultar(orden, user_profile, motor)
    ultimo = _pedir_y_consultar(orden, user_profile, motor)
    otra = OrdenTrabajo.objects.create(org=org_a, numero=902, tipo_trabajo_version=orden.tipo_trabajo_version,
                                       cliente_nombre="OTRO", revision=1,
                                       estado_operativo=orden.estado_operativo)
    de_otra = C.CensoDeCaja.objects.create(org=org_a, orden=otra, caja=CAJA,
                                           estado=C.CensoDeCaja.LISTO)
    d = C.para_la_oficina(org_a)
    assert [c["id"] for c in d["censos"]] == [str(de_otra.id), str(ultimo.id)]
    assert [c["id"] for c in d["censos"][1]["anteriores"]] == [str(segundo.id), str(primero.id)]
    assert d["censos"][0]["anteriores"] == []
    assert d["censos"][1]["anteriores"][0]["precintos"], "el anterior conserva sus líneas"


def test_g8_la_oficina_ve_el_NOMBRE_del_cliente_y_el_tecnico_NO(orden, user_profile, motor,
                                                                admin_client):
    """03/12/2026, el usuario: «otra columna que aparezca el nombre del cliente»."""
    con_nombre = {"disponible": True, "precintos": [
        {**RESPUESTA["precintos"][0], "nombres": ["  JUAN   PEREZ ", "x" * 300]},
        {**RESPUESTA["precintos"][1]},          # un motor viejo no manda nombres
        {**RESPUESTA["precintos"][2], "nombres": "no es una lista"}]}
    motor["respuesta"] = (200, con_nombre)
    c = _pedir_y_consultar(orden, user_profile, motor)
    oficina = {p["precinto"]: p for p in c.para_la_oficina()["precintos"]}
    assert oficina["9429"]["nombres"] == ["JUAN PEREZ", "x" * 120]
    assert oficina["0123"]["nombres"] == [] and oficina["7777"]["nombres"] == []
    assert "PEREZ" not in str(c.para_el_tecnico()), "el nombre no va al teléfono"
    r = admin_client.get("/api/campo/censos-de-caja/").json()
    assert r["censos"][0]["precintos"][0]["nombres"] == ["JUAN PEREZ"] + ["x" * 120]


def test_g4_el_texto_del_PON_sin_caja_ni_nombre_de_OLT():
    assert C.texto_del_pon(None) == ""
    assert C.texto_del_pon({"olt": "3", "nombre_olt": "", "tarjeta": "1", "puerto": "3",
                            "caja": ""}) == "OLT 3 · tarjeta 1 · puerto 3"


def test_g5_medir_direcciones_imprime_cortes_y_NINGUNA_direccion(orden, user_profile, motor):
    from io import StringIO

    from django.core.management import call_command

    salida = StringIO()
    call_command("medir_direcciones_del_censo", stdout=salida)
    assert "sin censos con dirección" in salida.getvalue()
    motor["respuesta"] = (200, CON_SEÑALES)
    _pedir_y_consultar(orden, user_profile, motor, ["9429", "0123", "5555"])
    salida = StringIO()
    call_command("medir_direcciones_del_censo", stdout=salida)
    texto = salida.getvalue()
    for corte in ("0.20", "0.25", "0.30"):
        assert corte in texto
    assert "usados" in texto and "resto" in texto
    assert "Candelaria" not in texto and "9429" not in texto


def test_g6_BUSCALO_EN_no_pierde_tarjeta_y_puerto_si_la_OLT_tiene_parentesis(orden, user_profile,
                                                                            motor):
    """Auditoria independiente: se armaba cortando el texto en el primer « («."""
    motor["respuesta"] = (200, {**CON_SEÑALES, "pon_de_la_caja": {
        **PON, "nombre_olt": "OLT-RAPILINK (SEDE 2)"}})
    c = _pedir_y_consultar(orden, user_profile, motor, ["9429", "0123", "5555"])
    lineas = {p["precinto"]: p for p in c.para_la_oficina()["precintos"]}
    assert lineas["5555"]["donde_buscar"].startswith(
        "Búscalo en OLT-RAPILINK (SEDE 2) · tarjeta 1 · puerto 3:")
