# -*- coding: utf-8 -*-
"""
================================================================================
 EL REPARTO DE LA MADRUGADA  --  que proponga lo mismo dos veces, y nada mas
================================================================================

Se afirma sobre el EFECTO: que el orden sea el declarado, que la zona de verdad
acote, que lo que no se puede repartir quede NOMBRADO en vez de desaparecer, y
que dos corridas con los mismos datos den el mismo resultado.

Y sobre lo que NO hace: no escribe asignaciones ni publica nada.
"""

import datetime as dt

import pytest

from campo.cuadrillas import Cuadrilla, JornadaDeCuadrilla
from campo.models import AsignacionTrabajo, OrdenTrabajo, WorkType, WorkTypeVersion
from campo.reparto import proponer
from campo.zonas import AliasDeZona, ZonaOperativa

pytestmark = pytest.mark.django_db

LUNES = dt.date(2026, 10, 5)


# --- un plazo inyectado, para no depender del calendario de la empresa ------
def plazo_falso(minutos_por_numero):
    """Devuelve un `plazo_de` que lee el riesgo de un dict por numero de orden."""
    def _plazo(orden, ahora=None, **kw):
        m = minutos_por_numero.get(orden.numero)
        if m is None:
            return {"minutos_restantes": None, "minutos_atraso": None}
        if m < 0:
            return {"minutos_restantes": None, "minutos_atraso": -m}
        return {"minutos_restantes": m, "minutos_atraso": None}
    return _plazo


@pytest.fixture
def version(org_a):
    #  CON SU LABOR, la misma que `_jornada` le pone a la cuadrilla: desde el
    #  08/10/2026 el reparto filtra por labor, y un tipo sin clasificar queda
    #  en `sin_clasificar` sin llegar a ninguna cuadrilla. Sin esto, todas las
    #  pruebas de abajo fallarian por un motivo que no es el que prueban.
    wt = WorkType.objects.create(org=org_a, codigo="ftth", nombre="FTTH",
                                 labor=JornadaDeCuadrilla.INSTALACION)
    return WorkTypeVersion.objects.create(
        work_type=wt, version=1, estado=WorkTypeVersion.PUBLICADA,
        esquema={"campos": []},
    )


@pytest.fixture
def norte(org_a):
    z = ZonaOperativa.objects.create(org=org_a, nombre="Norte")
    AliasDeZona.objects.create(org=org_a, zona=z, localidad="MARTHA GISELA")
    return z


@pytest.fixture
def sur(org_a):
    z = ZonaOperativa.objects.create(org=org_a, nombre="Sur")
    AliasDeZona.objects.create(org=org_a, zona=z, localidad="EL CARMEN")
    return z


def _orden(org, version, numero, localidad, estado=OrdenTrabajo.ASIGNADA):
    return OrdenTrabajo.objects.create(
        org=org, numero=numero, tipo_trabajo_version=version,
        estado_operativo=estado, zona=localidad,
    )


def _jornada(org, nombre, zonas, fecha=LUNES):
    c = Cuadrilla.objects.create(org=org, nombre=nombre)
    j = JornadaDeCuadrilla.objects.create(
        org=org, cuadrilla=c, fecha=fecha,
        labor=JornadaDeCuadrilla.INSTALACION,
    )
    j.zonas.set(zonas)
    return j


def _de(propuesta, nombre):
    for a in propuesta["asignaciones"]:
        if a["cuadrilla"].nombre == nombre:
            return [o.numero for o in a["ordenes"]]
    return None


# ---------------------------------------------------------------------------
# A · el orden
# ---------------------------------------------------------------------------

def test_a_lo_vencido_va_primero_y_despues_lo_que_menos_tiempo_tiene(
    org_a, version, norte
):
    _jornada(org_a, "Cuadrilla 1", [norte])
    for n in (10, 20, 30):
        _orden(org_a, version, n, "MARTHA GISELA")

    p = proponer(org_a, LUNES, plazo_de=plazo_falso({
        10: 600,     # diez horas por delante
        20: -90,     # vencida hace hora y media
        30: 30,      # media hora
    }))
    assert _de(p, "Cuadrilla 1") == [20, 30, 10]


def test_b_entre_dos_iguales_manda_el_numero_y_el_reparto_es_reproducible(
    org_a, version, norte
):
    """Sin un desempate estable, dos corridas pueden repartir distinto."""
    _jornada(org_a, "Cuadrilla 1", [norte])
    for n in (30, 10, 20):
        _orden(org_a, version, n, "MARTHA GISELA")

    plazo = plazo_falso({10: 100, 20: 100, 30: 100})
    primera = _de(proponer(org_a, LUNES, plazo_de=plazo), "Cuadrilla 1")
    segunda = _de(proponer(org_a, LUNES, plazo_de=plazo), "Cuadrilla 1")

    assert primera == [10, 20, 30]
    assert primera == segunda


def test_c_una_orden_sin_plazo_no_se_cuela_adelante(org_a, version, norte):
    """De las que tienen plazo se sabe que urgen; de esta no se sabe nada."""
    _jornada(org_a, "Cuadrilla 1", [norte])
    for n in (10, 20):
        _orden(org_a, version, n, "MARTHA GISELA")

    p = proponer(org_a, LUNES, plazo_de=plazo_falso({10: 500}))
    assert _de(p, "Cuadrilla 1") == [10, 20]


# ---------------------------------------------------------------------------
# B · la zona, que es dura
# ---------------------------------------------------------------------------

def test_d_una_cuadrilla_NO_recibe_ordenes_de_otra_zona(
    org_a, version, norte, sur
):
    _jornada(org_a, "Cuadrilla 1", [norte])
    _jornada(org_a, "Cuadrilla 2", [sur])
    _orden(org_a, version, 10, "MARTHA GISELA")
    _orden(org_a, version, 20, "EL CARMEN")

    p = proponer(org_a, LUNES, plazo_de=plazo_falso({10: 100, 20: 100}))
    assert _de(p, "Cuadrilla 1") == [10]
    assert _de(p, "Cuadrilla 2") == [20]


def test_e_un_barrio_SIN_MAPEAR_queda_nombrado_y_no_se_reparte(
    org_a, version, norte
):
    """Repartirla la mandaria a cualquier lado; esconderla la dejaria sin hacer."""
    _jornada(org_a, "Cuadrilla 1", [norte])
    _orden(org_a, version, 10, "MARTHA GISELA")
    _orden(org_a, version, 20, "VILLA NUEVA")

    p = proponer(org_a, LUNES, plazo_de=plazo_falso({10: 100, 20: 50}))
    assert _de(p, "Cuadrilla 1") == [10]
    assert [o.numero for o in p["sin_zona"]] == [20]


def test_f_una_zona_que_nadie_cubre_hoy_queda_nombrada(org_a, version, norte, sur):
    """No es lo mismo que «sin zona»: ésta tiene zona, falta quien la trabaje."""
    _jornada(org_a, "Cuadrilla 1", [norte])
    _orden(org_a, version, 20, "EL CARMEN")

    p = proponer(org_a, LUNES, plazo_de=plazo_falso({20: 100}))
    assert [o.numero for o in p["sin_cuadrilla"]] == [20]
    assert p["sin_zona"] == []


def test_g_una_cuadrilla_SIN_zonas_no_recibe_nada(org_a, version, norte):
    """Vacío es «sin zona asignada», nunca «cubre todas»."""
    _jornada(org_a, "Cuadrilla 1", [])
    _orden(org_a, version, 10, "MARTHA GISELA")

    p = proponer(org_a, LUNES, plazo_de=plazo_falso({10: 100}))
    assert _de(p, "Cuadrilla 1") == []
    assert [o.numero for o in p["sin_cuadrilla"]] == [10]


# ---------------------------------------------------------------------------
# C · el reparto
# ---------------------------------------------------------------------------

def test_h_se_reparte_entre_las_que_cubren_la_misma_zona(org_a, version, norte):
    _jornada(org_a, "Cuadrilla 1", [norte])
    _jornada(org_a, "Cuadrilla 2", [norte])
    for n in (10, 20, 30, 40):
        _orden(org_a, version, n, "MARTHA GISELA")

    p = proponer(org_a, LUNES, plazo_de=plazo_falso(
        {10: 100, 20: 200, 30: 300, 40: 400}))
    assert _de(p, "Cuadrilla 1") == [10, 30]
    assert _de(p, "Cuadrilla 2") == [20, 40]


def test_i_lo_que_pasa_el_tope_queda_nombrado(org_a, version, norte):
    """Sin esto, el reparto le volcaria treinta visitas a una cuadrilla."""
    _jornada(org_a, "Cuadrilla 1", [norte])
    for n in (10, 20, 30):
        _orden(org_a, version, n, "MARTHA GISELA")

    p = proponer(org_a, LUNES, tope=2,
                 plazo_de=plazo_falso({10: 100, 20: 200, 30: 300}))
    assert _de(p, "Cuadrilla 1") == [10, 20]
    assert [o.numero for o in p["sobrantes"]] == [30]


def test_j_una_orden_asignada_pero_que_NADIE_EMPEZO_vuelve_al_reparto(
    org_a, version, norte, admin_profile
):
    """CAMBIO DE CRITERIO del 08/10/2026.

    Antes se excluia TODA orden con asignacion, asi que una de ayer que nadie
    visito se quedaba pegada a su cuadrilla aunque esa cuadrilla hoy no
    cubriera su zona ni su labor. El SLA no podia moverla y nadie veia por que.

    La linea se corre a donde de verdad esta --la vuelta empezada,
    `reparto.vueltas_empezadas` (23/10/2026: antes era `trabajo_iniciado`, que
    nadie escribe)-- y el caso contrario lo cubre la prueba siguiente.
    """
    _jornada(org_a, "Cuadrilla 1", [norte])
    ya = _orden(org_a, version, 10, "MARTHA GISELA")
    AsignacionTrabajo.objects.create(
        orden=ya, profile=admin_profile, rol="tecnico", es_principal=True
    )
    _orden(org_a, version, 20, "MARTHA GISELA")

    p = proponer(org_a, LUNES, plazo_de=plazo_falso({10: 10, 20: 999}))
    #  La 10 vence antes, asi que vuelve Y entra primero.
    assert _de(p, "Cuadrilla 1") == [10, 20]


def test_j2_pero_la_que_YA_SE_EMPEZO_no_cambia_de_manos(
    org_a, version, norte, admin_profile
):
    """Quien fue al sitio y hablo con el cliente sabe algo que el reparto no."""
    from campo.services.transiciones import ejecutar_accion_operativa

    _jornada(org_a, "Cuadrilla 1", [norte])
    empezada = _orden(org_a, version, 10, "MARTHA GISELA")
    AsignacionTrabajo.objects.create(
        orden=empezada, profile=admin_profile, rol="tecnico", es_principal=True
    )
    ejecutar_accion_operativa(empezada, "marcar_en_camino", profile=admin_profile)
    _orden(org_a, version, 20, "MARTHA GISELA")

    p = proponer(org_a, LUNES, plazo_de=plazo_falso({10: 10, 20: 999}))
    assert _de(p, "Cuadrilla 1") == [20]


def test_k_una_orden_BLOQUEADA_no_entra(org_a, version, norte):
    """Esta detenida por algo que no se resuelve repartiendola de nuevo."""
    _jornada(org_a, "Cuadrilla 1", [norte])
    _orden(org_a, version, 10, "MARTHA GISELA", estado=OrdenTrabajo.BLOQUEADA)

    p = proponer(org_a, LUNES, plazo_de=plazo_falso({10: 10}))
    assert _de(p, "Cuadrilla 1") == []


def test_l_una_CORRECCION_REQUERIDA_si_entra(org_a, version, norte):
    """El supervisor la devolvio: vuelve a necesitar a alguien."""
    _jornada(org_a, "Cuadrilla 1", [norte])
    _orden(org_a, version, 10, "MARTHA GISELA",
           estado=OrdenTrabajo.CORRECCION_REQUERIDA)

    p = proponer(org_a, LUNES, plazo_de=plazo_falso({10: 10}))
    assert _de(p, "Cuadrilla 1") == [10]


# ---------------------------------------------------------------------------
# D · lo que NO hace
# ---------------------------------------------------------------------------

def test_m_proponer_no_escribe_NINGUNA_asignacion(org_a, version, norte):
    """Shadow mode: recomienda, nunca hace. Una persona publica."""
    _jornada(org_a, "Cuadrilla 1", [norte])
    _orden(org_a, version, 10, "MARTHA GISELA")

    antes = AsignacionTrabajo.objects.count()
    proponer(org_a, LUNES, plazo_de=plazo_falso({10: 100}))
    assert AsignacionTrabajo.objects.count() == antes


def test_n_tampoco_toca_el_estado_de_la_orden(org_a, version, norte):
    _jornada(org_a, "Cuadrilla 1", [norte])
    o = _orden(org_a, version, 10, "MARTHA GISELA")

    proponer(org_a, LUNES, plazo_de=plazo_falso({10: 100}))
    o.refresh_from_db()
    assert o.estado_operativo == OrdenTrabajo.ASIGNADA


def test_o_las_ordenes_de_OTRA_empresa_no_entran(
    org_a, org_b, version, norte
):
    _jornada(org_a, "Cuadrilla 1", [norte])
    wt = WorkType.objects.create(org=org_b, codigo="x", nombre="X")
    v = WorkTypeVersion.objects.create(
        work_type=wt, version=1, estado=WorkTypeVersion.PUBLICADA,
        esquema={"campos": []},
    )
    _orden(org_b, v, 10, "MARTHA GISELA")

    p = proponer(org_a, LUNES, plazo_de=plazo_falso({10: 10}))
    assert _de(p, "Cuadrilla 1") == []
    assert p["sin_zona"] == []


# ---------------------------------------------------------------------------
# E · la API: proponer no escribe, publicar escribe lo que se vio
# ---------------------------------------------------------------------------

REPARTO = "/api/campo/cuadrillas/reparto/"


def _con_gente(org, jornada, profile, rol="tecnico"):
    """Anota a alguien en la jornada.

    Toma un `Profile` y resuelve su `PersonaDeCampo`, porque el integrante ya
    no es una cuenta: un auxiliar sin celular tambien integra la cuadrilla.
    Ver `campo.cuadrillas.PersonaDeCampo`.
    """
    from campo.cuadrillas import IntegranteDeJornada, PersonaDeCampo

    persona, _ = PersonaDeCampo.objects.get_or_create(
        org=org, profile=profile,
        defaults={"nombre": getattr(profile.user, "name", "") or "Sin nombre"},
    )
    IntegranteDeJornada.objects.create(
        org=org, jornada=jornada, persona=persona, rol=rol
    )
    return jornada


def test_p_proponer_devuelve_la_jornada_y_no_escribe(
    admin_client, org_a, version, norte, admin_profile
):
    j = _con_gente(org_a, _jornada(org_a, "Cuadrilla 1", [norte]), admin_profile)
    _orden(org_a, version, 10, "MARTHA GISELA")

    antes = AsignacionTrabajo.objects.count()
    r = admin_client.get(REPARTO, {"fecha": LUNES.isoformat()})

    assert r.status_code == 200, r.content
    d = r.json()
    assert d["asignaciones"][0]["cuadrilla"]["nombre"] == "Cuadrilla 1"
    assert [o["numero"] for o in d["asignaciones"][0]["ordenes"]] == [10]
    assert AsignacionTrabajo.objects.count() == antes, "proponer no escribe"
    assert j.id


def test_q_lo_que_no_se_reparte_viaja_nombrado(
    admin_client, org_a, version, norte, admin_profile
):
    _con_gente(org_a, _jornada(org_a, "Cuadrilla 1", [norte]), admin_profile)
    _orden(org_a, version, 20, "VILLA NUEVA")

    d = admin_client.get(REPARTO, {"fecha": LUNES.isoformat()}).json()
    assert [o["numero"] for o in d["sin_zona"]] == [20]


def test_r_publicar_crea_UNA_asignacion_por_integrante(
    admin_client, org_a, version, norte, admin_profile, user_profile
):
    j = _jornada(org_a, "Cuadrilla 1", [norte])
    _con_gente(org_a, j, admin_profile, "tecnico_lider")
    _con_gente(org_a, j, user_profile, "ayudante")
    o = _orden(org_a, version, 10, "MARTHA GISELA")

    r = admin_client.post(REPARTO, {
        "asignaciones": [{"jornada": str(j.id), "ordenes": [str(o.id)]}],
    }, format="json")

    assert r.status_code == 200, r.content
    assert r.json()["publicadas"] == 1
    assert o.asignaciones.count() == 2, "una por cada integrante del dia"
    assert set(o.asignaciones.values_list("rol", flat=True)) == {
        "tecnico_lider", "ayudante"
    }


def test_s_una_orden_ASIGNADA_pero_que_nadie_empezo_SE_REASIGNA(
    admin_client, org_a, version, norte, admin_profile, user_profile
):
    """CAMBIO DE CRITERIO del 09/10/2026.

    Antes se salteaba toda orden con asignacion. Eso quedo desalineado con el
    reparto el dia que `proponer()` empezo a devolver las de ayer que nadie
    visito: el reparto las ofrecia, publicar no hacia nada, y la unica señal
    era un numero en `ya_tenian` que nadie relacionaba con eso.

    La linea esta donde el reparto la puso: la vuelta empezada
    (`reparto.vueltas_empezadas`). El caso contrario lo cubre la prueba
    siguiente.
    """
    j = _con_gente(org_a, _jornada(org_a, "Cuadrilla 1", [norte]), admin_profile)
    o = _orden(org_a, version, 10, "MARTHA GISELA")
    AsignacionTrabajo.objects.create(
        orden=o, profile=user_profile, rol="tecnico", es_principal=True
    )

    r = admin_client.post(REPARTO, {
        "asignaciones": [{"jornada": str(j.id), "ordenes": [str(o.id)]}],
    }, format="json")

    assert r.json()["publicadas"] == 1
    assert r.json()["reasignadas"] == [10], "se nombra: alguien puede estar esperandola"
    assert [a.profile_id for a in o.asignaciones.all()] == [admin_profile.id]


def test_s2_pero_la_que_YA_SE_EMPEZO_no_se_pisa(
    admin_client, org_a, version, norte, admin_profile, user_profile
):
    """Quien fue al sitio y hablo con el cliente sabe algo que el reparto no."""
    from campo.services.transiciones import ejecutar_accion_operativa

    j = _con_gente(org_a, _jornada(org_a, "Cuadrilla 1", [norte]), admin_profile)
    o = _orden(org_a, version, 10, "MARTHA GISELA")
    AsignacionTrabajo.objects.create(
        orden=o, profile=user_profile, rol="tecnico", es_principal=True
    )
    #  Entre mirar y publicar, el tecnico sale para alla.
    ejecutar_accion_operativa(o, "marcar_en_camino", profile=user_profile)

    r = admin_client.post(REPARTO, {
        "asignaciones": [{"jornada": str(j.id), "ordenes": [str(o.id)]}],
    }, format="json")

    assert r.json()["publicadas"] == 0
    assert r.json()["ya_tenian"] == [10]
    assert [a.profile_id for a in o.asignaciones.all()] == [user_profile.id]


def test_t_una_cuadrilla_sin_gente_no_recibe_trabajo(
    admin_client, org_a, version, norte
):
    """La orden quedaria asignada a nadie."""
    j = _jornada(org_a, "Cuadrilla 1", [norte])     # sin integrantes
    o = _orden(org_a, version, 10, "MARTHA GISELA")

    r = admin_client.post(REPARTO, {
        "asignaciones": [{"jornada": str(j.id), "ordenes": [str(o.id)]}],
    }, format="json")

    assert r.json()["publicadas"] == 0
    assert o.asignaciones.count() == 0


def test_u_un_tecnico_puede_PROPONER_pero_no_publicar(
    user_client, org_a, version, norte
):
    _jornada(org_a, "Cuadrilla 1", [norte])
    assert user_client.get(REPARTO, {"fecha": LUNES.isoformat()}).status_code == 200
    r = user_client.post(REPARTO, {"asignaciones": [{"jornada": "x", "ordenes": []}]},
                         format="json")
    assert r.status_code == 403


# ---------------------------------------------------------------------------
# F · el precio del plan, como desempate DESPUES del SLA
# ---------------------------------------------------------------------------

def _con_plan(org, version, numero, localidad, plan_id, precios=None):
    o = _orden(org, version, numero, localidad)
    o.contexto = {"cliente": {"plan_id": plan_id}}
    o.save(update_fields=["contexto"])
    return o


PRECIOS = {
    "197391": {"nombre": "PLAN ELITE", "precio": "199900.00"},
    "100000": {"nombre": "PLAN HOGAR", "precio": "59900.00"},
}


def test_v_entre_dos_con_el_mismo_riesgo_pesa_el_plan_mas_caro(
    org_a, version, norte
):
    _jornada(org_a, "Cuadrilla 1", [norte])
    _con_plan(org_a, version, 10, "MARTHA GISELA", 100000)   # barato
    _con_plan(org_a, version, 20, "MARTHA GISELA", 197391)   # caro

    p = proponer(org_a, LUNES, precios_por_plan=PRECIOS,
                 plazo_de=plazo_falso({10: 100, 20: 100}))
    assert _de(p, "Cuadrilla 1") == [20, 10], "el caro primero"


def test_w_pero_el_SLA_le_gana_al_precio(org_a, version, norte):
    """Lo primero compromete la relacion; lo segundo ya se incumplio."""
    _jornada(org_a, "Cuadrilla 1", [norte])
    _con_plan(org_a, version, 10, "MARTHA GISELA", 100000)   # barato, vencido
    _con_plan(org_a, version, 20, "MARTHA GISELA", 197391)   # caro, con tiempo

    p = proponer(org_a, LUNES, precios_por_plan=PRECIOS,
                 plazo_de=plazo_falso({10: -60, 20: 500}))
    assert _de(p, "Cuadrilla 1") == [10, 20]


def test_x_sin_precio_NO_se_supone_cero(org_a, version, norte):
    """Un plan sin precio conocido no es el mas barato de todos."""
    _jornada(org_a, "Cuadrilla 1", [norte])
    _con_plan(org_a, version, 10, "MARTHA GISELA", 100000)   # barato conocido
    _orden(org_a, version, 20, "MARTHA GISELA")              # sin plan

    p = proponer(org_a, LUNES, precios_por_plan=PRECIOS,
                 plazo_de=plazo_falso({10: 100, 20: 100}))
    # El que tiene precio va primero; el desconocido queda despues, no al
    # fondo por suponerlo gratis ni adelante por suponerlo caro.
    assert _de(p, "Cuadrilla 1") == [10, 20]


def test_y_el_precio_se_cruza_por_ID_y_no_por_nombre(org_a, version, norte):
    """Renombrar el plan no puede romper el cruce en silencio."""
    _jornada(org_a, "Cuadrilla 1", [norte])
    o = _con_plan(org_a, version, 10, "MARTHA GISELA", 197391)
    # El nombre guardado es viejo; el id sigue siendo el mismo.
    o.contexto = {"cliente": {"plan": "PLAN ELITE 700", "plan_id": 197391}}
    o.save(update_fields=["contexto"])
    _con_plan(org_a, version, 20, "MARTHA GISELA", 100000)

    p = proponer(org_a, LUNES, precios_por_plan=PRECIOS,
                 plazo_de=plazo_falso({10: 100, 20: 100}))
    assert _de(p, "Cuadrilla 1") == [10, 20], "cruza por id, no por nombre"


def test_z_sin_tabla_de_precios_el_reparto_sigue_andando(
    org_a, version, norte
):
    """El precio es un refinamiento: su ausencia no puede frenar el reparto."""
    _jornada(org_a, "Cuadrilla 1", [norte])
    _con_plan(org_a, version, 10, "MARTHA GISELA", 197391)

    p = proponer(org_a, LUNES, plazo_de=plazo_falso({10: 100}))
    assert _de(p, "Cuadrilla 1") == [10]


def test_zz_el_calendario_se_busca_UNA_vez_por_empresa(
    org_a, version, norte, monkeypatch
):
    """01/12/2026: Programacion tardaba ~16 s en produccion. La clave buscaba
    el calendario (y sus festivos) en la base una vez POR ORDEN: con 382
    esperando, 764 consultas repetidas. Se busca una vez y se reutiliza."""
    from campo.reparto import clave_de_reparto
    from operaciones import sla

    llamadas = []
    original = sla._calendario_de

    def contar(o):
        llamadas.append(o.org_id)
        return original(o)

    monkeypatch.setattr(sla, "_calendario_de", contar)
    ordenes = [_orden(org_a, version, n, "MARTHA GISELA") for n in (10, 20, 30, 40)]
    clave = clave_de_reparto()
    con_cache = sorted(ordenes, key=clave)
    assert llamadas == [org_a.id], f"una busqueda para la empresa, no {len(llamadas)}"

    #  Y ordena igual que buscandolo en cada orden, como antes.
    sin_cache = sorted(ordenes, key=clave_de_reparto(plazo_de=sla.plazo_de))
    assert [o.numero for o in con_cache] == [o.numero for o in sin_cache]
