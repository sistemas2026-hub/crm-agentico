# -*- coding: utf-8 -*-
"""
LO ADICIONAL DE TV SE COBRA SOLO  --  01/12/2026. Ver `campo/puntos_de_tv.py`.

El usuario: «que calcule automatico los gastos adicionales como puntos de tv y
metraje extra de cable coaxial»; «el sistema le muestra al tecnico y el
confirma si es correcto, y en caso de que no sea correcto se pide el correcto
con su explicacion»; «los adicionales se suman pero llevan su etiqueta
diferente: valor instalacion y adicional»; «tiene que quedar configurable desde
la plataforma».

  A  LA TARIFA -- la guarda la empresa, viaja a la app solo si cobra algo.
  B  LA CUENTA -- la misma que hace la app.
  C  LO QUE MANDA EL TELEFONO -- distinto del calculado, con explicacion.
  D  POR HTTP -- la ruta de los datos de la orden lo acepta o lo rechaza.
  E  LO QUE VE LA OFICINA -- dos etiquetas, la suma, y por que se cambio.
"""
from decimal import Decimal

import pytest

from campo import plantillas as P
from campo import puntos_de_tv as TV
from campo.dinero import por_tecnico
from campo.models import (AsignacionTrabajo, MaterialCatalogo, OrdenTrabajo, WorkType,
                          WorkTypeVersion)
from campo.revision_del_cierre import _de_la_instalacion

pytestmark = pytest.mark.django_db

CON_DINERO = {
    "campos": [
        {"titulo": "Valor de la instalación", "tipo": "numero", "dinero": True},
        {"titulo": "Serial de la ONU", "tipo": "texto"},
    ],
    "evidencias": [{"titulo": "ONU instalada"}],
}

MATERIAL = {"activo": True, "conector": "CONCOAX", "conectores_por_punto": 2,
            "conectores_de_entrada": 2, "maximo_de_puntos": 5, "cable": "RG6",
            "spliters": [{"codigo": "SPL2", "salidas": 2}, {"codigo": "SPL4", "salidas": 4}]}

TARIFA = {**MATERIAL, "cobro_etiqueta": "Adicional", "puntos_incluidos": 1,
          "precio_punto_adicional": "20.000", "metros_incluidos": "20",
          "precio_metro_adicional": "1500"}


@pytest.fixture
def catalogo(org_a):
    for codigo, nombre in (("CONCOAX", "Conector coaxial"), ("SPL2", "Spliter 2"),
                           ("SPL4", "Spliter 4"), ("RG6", "Cable coaxial RG6")):
        MaterialCatalogo.objects.create(org=org_a, codigo=codigo, nombre=nombre, unidad="u")


def _tipo(org, definicion=None, codigo="instalacion_fibra"):
    wt = WorkType.objects.create(org=org, codigo=codigo, nombre="Instalación", labor="instalacion")
    WorkTypeVersion.objects.create(
        work_type=wt, version=1, schema_version=1, estado=WorkTypeVersion.PUBLICADA,
        esquema=P.componer(definicion) if definicion else {"campos": [], "evidencias": []})
    return wt


@pytest.fixture
def tipo(org_a, catalogo):
    return _tipo(org_a, CON_DINERO)


def _orden(org, wt, tecnico, numero, datos):
    o = OrdenTrabajo.objects.create(org=org, numero=numero, tipo_trabajo_version=wt.versions.first(),
                                    cliente_nombre=f"CLIENTE {numero}",
                                    estado_operativo=OrdenTrabajo.ASIGNADA, revision=1, datos=datos)
    AsignacionTrabajo.objects.create(orden=o, profile=tecnico, rol="tecnico_lider", es_principal=True)
    return o


def _cobro(puntos=3, metros=35, calculado=62500, adicional=62500, explicacion=""):
    return {TV.PUNTOS: puntos, TV.METROS: metros, TV.CALCULADO: calculado,
            TV.ADICIONAL: adicional, TV.EXPLICACION: explicacion}


# =========================================================================== #
#  A. LA TARIFA
# =========================================================================== #
def test_a1_se_guarda_desde_la_plataforma_y_VIAJA_A_LA_APP(org_a, tipo):
    TV.guardar(org_a, tipo, TARIFA)
    assert TV.de_tipo(org_a, tipo)["cobro"] == {
        "etiqueta": "Adicional", "puntos_incluidos": 1, "precio_punto_adicional": 20000,
        "tramos_de_metros": [{"desde": 20, "precio": 1500}]}, \
        "«20.000» es veinte mil, no veinte; la regla simple es UN tramo"
    e = TV.para_el_editor(org_a, tipo)
    assert (e["precio_punto_adicional"], e["tramos_de_metros"]) == (20000, [{"desde": 20, "precio": 1500}])


DOS_TRAMOS = {**MATERIAL, "puntos_incluidos": 1, "precio_punto_adicional": "20.000",
              "tramos_de_metros": [{"desde": "50", "precio": "2.000"}, {"desde": "", "precio": ""},
                                   {"desde": "30", "precio": "1500"}]}


def test_a6_POR_TRAMOS_se_guardan_en_orden_y_viajan(org_a, tipo):
    TV.guardar(org_a, tipo, DOS_TRAMOS)
    assert TV.de_tipo(org_a, tipo)["cobro"]["tramos_de_metros"] == [
        {"desde": 30, "precio": 1500}, {"desde": 50, "precio": 2000}], "ordenados, sin la fila vacía"
    #  Las columnas de la regla simple quedan con el primer tramo.
    from campo.models import PuntosDeTv
    c = PuntosDeTv.objects.get(work_type=tipo)
    assert (c.metros_incluidos, c.precio_metro_adicional) == (30, 1500)


def test_a7_SOLO_TRAMOS_sin_precio_por_punto_igual_cobra(org_a, tipo):
    TV.guardar(org_a, tipo, {**DOS_TRAMOS, "precio_punto_adicional": "0"})
    assert TV.de_tipo(org_a, tipo)["cobro"] is not None


@pytest.mark.parametrize("tramos,dice", [
    ([{"desde": 30, "precio": 1}, {"desde": "30", "precio": 2}], "Dos tramos empiezan en 30"),
    ([{"desde": i * 10, "precio": 1} for i in range(6)], "hasta 5 tramos"),
    ([{"desde": "treinta", "precio": 1}], "tiene que ser un número"),
    ([{"desde": 30, "precio": -1}], "va de 0 a"),
    ("30:1500", "no se entienden"),
])
def test_a8_tramos_mal_escritos_se_rechazan(org_a, tipo, tramos, dice):
    with pytest.raises(TV.PuntosDeTvInvalido, match=dice):
        TV.guardar(org_a, tipo, {**DOS_TRAMOS, "tramos_de_metros": tramos})


def test_a9_un_tramo_con_precio_SIN_CABLE_se_rechaza(org_a, tipo):
    with pytest.raises(TV.PuntosDeTvInvalido, match="elige el cable"):
        TV.guardar(org_a, tipo, {**DOS_TRAMOS, "cable": ""})


def test_a10_la_MIGRACION_pasa_la_regla_simple_a_un_tramo(org_a, tipo):
    import importlib

    from django.apps import apps

    from campo.models import PuntosDeTv
    PuntosDeTv.objects.create(org=org_a, work_type=tipo, conector="CONCOAX", cable="RG6",
                              metros_incluidos=Decimal("20"), precio_metro_adicional=Decimal("1500"))
    otro = _tipo(org_a, codigo="sin_precio")
    PuntosDeTv.objects.create(org=org_a, work_type=otro, conector="CONCOAX")
    m = importlib.import_module("campo.migrations.0071_tramos_de_metros_de_tv")
    m._copiar_la_regla_simple(apps, None)
    assert PuntosDeTv.objects.get(work_type=tipo).tramos_de_metros == [{"desde": 20, "precio": 1500}]
    assert PuntosDeTv.objects.get(work_type=otro).tramos_de_metros == [], "sin precio, sin tramo"


def test_a2_SIN_PRECIOS_no_se_cobra_nada_y_la_app_no_lo_ve(org_a, tipo):
    TV.guardar(org_a, tipo, MATERIAL)
    assert TV.de_tipo(org_a, tipo)["cobro"] is None
    assert TV.para_el_editor(org_a, tipo)["cobro_etiqueta"] == "Adicional"


def test_a3_la_etiqueta_es_de_la_empresa(org_a, tipo):
    TV.guardar(org_a, tipo, {**TARIFA, "cobro_etiqueta": "Puntos y cable extra"})
    assert TV.de_tipo(org_a, tipo)["cobro"]["etiqueta"] == "Puntos y cable extra"


@pytest.mark.parametrize("cambio,dice", [
    ({"precio_punto_adicional": "-1"}, "va de 0 a"),
    ({"precio_punto_adicional": "veinte"}, "tiene que ser un número"),
    ({"metros_incluidos": True}, "no se entiende"),
    ({"puntos_incluidos": 11}, "va de 0 a 10"),
    ({"cobro_etiqueta": "x" * 41}, "hasta 40"),
    ({"cable": ""}, "elige el cable"),
])
def test_a4_lo_mal_escrito_se_rechaza(org_a, tipo, cambio, dice):
    with pytest.raises(TV.PuntosDeTvInvalido, match=dice):
        TV.guardar(org_a, tipo, {**TARIFA, **cambio})


def test_a5_por_http_la_guarda_gestion(admin_client, user_client, tipo):
    url = f"/api/campo/plantillas/{tipo.id}/puntos-de-tv/"
    assert user_client.put(url, TARIFA, format="json").status_code == 403
    r = admin_client.put(url, TARIFA, format="json")
    assert r.status_code == 200, r.content
    assert r.json()["puntos_de_tv"]["tramos_de_metros"] == [{"desde": 20, "precio": 1500}]
    r = admin_client.put(url, DOS_TRAMOS, format="json")
    assert [t["desde"] for t in r.json()["puntos_de_tv"]["tramos_de_metros"]] == [30, 50]


# =========================================================================== #
#  B. LA CUENTA -- los mismos casos que prueba la app (puntos_de_tv_test.dart)
# =========================================================================== #
@pytest.mark.parametrize("puntos,metros,total", [
    (3, 35, 62500),     # 2 puntos x 20.000 + 15 m x 1.500
    (1, 20, 0),         # lo incluido no se cobra
    (1, 10, 0),         # menos de lo incluido no da negativo
    (0, 0, 0),
    (2, 20.5, 20750),   # medio metro tambien se cobra
])
def test_b1_la_cuenta(org_a, tipo, puntos, metros, total):
    TV.guardar(org_a, tipo, TARIFA)
    assert TV.calcular(TV.de_tipo(org_a, tipo)["cobro"], puntos, metros) == Decimal(str(total))


@pytest.mark.parametrize("puntos,metros,total", [
    (1, 60, 50000),     # 20 m x 1.500 (de 30 a 50) + 10 m x 2.000 (de 50 a 60)
    (1, 45, 22500),     # todo en el primer tramo
    (1, 50, 30000),     # justo en el borde: nada del segundo
    (1, 30, 0),         # hasta el primer tramo es lo incluido
    (3, 60, 90000),     # 2 puntos x 20.000 + los 50.000 de los metros
])
def test_b2_la_cuenta_POR_TRAMOS(org_a, tipo, puntos, metros, total):
    TV.guardar(org_a, tipo, DOS_TRAMOS)
    assert TV.calcular(TV.de_tipo(org_a, tipo)["cobro"], puntos, metros) == Decimal(str(total))


# =========================================================================== #
#  C. LO QUE MANDA EL TELEFONO
# =========================================================================== #
def test_c1_CONFIRMADO_se_guarda_y_una_explicacion_vieja_no_queda_pegada(org_a, tipo):
    TV.guardar(org_a, tipo, TARIFA)
    limpio = TV.validar_cobro(org_a, tipo, _cobro(explicacion="texto de un intento anterior"))
    assert limpio == {TV.PUNTOS: 3, TV.METROS: 35, TV.CALCULADO: 62500, TV.ADICIONAL: 62500,
                      TV.EXPLICACION: ""}


def test_c2_DISTINTO_DEL_CALCULADO_sin_explicacion_NO_SE_GUARDA(org_a, tipo):
    TV.guardar(org_a, tipo, TARIFA)
    for explicacion in ("", "   ", "ok"):
        with pytest.raises(TV.CobroInvalido, match="escribe por qué"):
            TV.validar_cobro(org_a, tipo, _cobro(adicional=50000, explicacion=explicacion))
    limpio = TV.validar_cobro(org_a, tipo, _cobro(adicional=50000,
                                                  explicacion=" Un punto quedó sin cable nuevo "))
    assert (limpio[TV.ADICIONAL], limpio[TV.EXPLICACION]) == (50000, "Un punto quedó sin cable nuevo")


@pytest.mark.parametrize("cobro,dice", [
    ({**_cobro(), "_tv_otra": 1}, "no se conocen"),
    ({k: v for k, v in _cobro().items() if k != TV.CALCULADO}, "completo"),
    (_cobro(adicional=-1), "fuera de rango"),
    (_cobro(puntos=2.5), "entero"),
    (_cobro(metros="mucho"), "no es un número"),
    (_cobro(adicional=None), "Falta"),
    (_cobro(adicional=1, explicacion="x" * 301), "hasta 300"),
])
def test_c3_lo_mal_formado_se_rechaza(org_a, tipo, cobro, dice):
    TV.guardar(org_a, tipo, TARIFA)
    with pytest.raises(TV.CobroInvalido, match=dice):
        TV.validar_cobro(org_a, tipo, cobro)


def test_c4_un_trabajo_SIN_PUNTOS_DE_TV_no_acepta_cobro(org_a, tipo):
    with pytest.raises(TV.CobroInvalido, match="no tiene puntos de TV"):
        TV.validar_cobro(org_a, tipo, _cobro())


# =========================================================================== #
#  D. POR HTTP, por la ruta de los datos de la orden
# =========================================================================== #
def test_d1_la_ruta_de_datos_lo_GUARDA_o_lo_RECHAZA(user_client, user_profile, org_a, tipo):
    TV.guardar(org_a, tipo, TARIFA)
    o = _orden(org_a, tipo, user_profile, 701, {})
    url = f"/api/campo/trabajos/{o.id}/datos/"
    r = user_client.patch(url, {"revision_base": 1, "valores": _cobro(adicional=50000)},
                          format="json", HTTP_IDEMPOTENCY_KEY="tv-1")
    assert r.status_code == 400 and "escribe por qué" in r.json()["errores"][TV.ADICIONAL]
    o.refresh_from_db()
    assert TV.ADICIONAL not in (o.datos or {}), "rechazado = nada guardado"

    valor = next(c["id"] for c in tipo.versions.first().esquema["campos"]
                 if c["titulo"] == "Valor de la instalación")
    r = user_client.patch(url, {"revision_base": 1, "valores": {
        valor: 80000, **_cobro(adicional=50000, explicacion="Un punto lo dejó el cliente")}},
        format="json", HTTP_IDEMPOTENCY_KEY="tv-2")
    assert r.status_code == 200, r.content
    o.refresh_from_db()
    assert (o.datos[valor], o.datos[TV.ADICIONAL], o.datos[TV.CALCULADO]) == (80000, 50000, 62500)


def test_d2_una_clave_tv_NO_PASA_por_la_plantilla_ni_al_reves(user_client, user_profile, org_a,
                                                              tipo):
    """Sin `separar`, la plantilla rechazaria `_tv_*` por desconocida; y un dato
    de la plantilla con un nombre raro no se cuela como cobro."""
    TV.guardar(org_a, tipo, TARIFA)
    o = _orden(org_a, tipo, user_profile, 702, {})
    r = user_client.patch(f"/api/campo/trabajos/{o.id}/datos/",
                          {"revision_base": 1, "valores": {"tv_adicional": 5}},
                          format="json", HTTP_IDEMPOTENCY_KEY="tv-3")
    assert r.status_code == 400 and "no existe en la plantilla" in r.json()["errores"]["tv_adicional"]


# =========================================================================== #
#  E. LO QUE VE LA OFICINA
# =========================================================================== #
def test_e1_DOS_ETIQUETAS_y_la_suma(org_a, tipo, user_profile):
    TV.guardar(org_a, tipo, TARIFA)
    valor = next(c["id"] for c in tipo.versions.first().esquema["campos"] if c.get("dinero"))
    _orden(org_a, tipo, user_profile, 711, {valor: 80000, **TV.validar_cobro(org_a, tipo, _cobro())})
    orden = por_tecnico(org_a)["tecnicos"][0]["ordenes"][0]
    assert orden["conceptos"] == [{"titulo": "Valor de la instalación", "valor": 80000},
                                  {"titulo": "Adicional", "valor": 62500}]
    assert orden["cobrado"] == 142500


def test_e2_si_lo_CAMBIO_la_oficina_lee_cuanto_era_y_por_que(org_a, tipo, user_profile):
    TV.guardar(org_a, tipo, TARIFA)
    _orden(org_a, tipo, user_profile, 712, TV.validar_cobro(
        org_a, tipo, _cobro(adicional=50000, explicacion="Un punto lo dejó el cliente")))
    concepto = por_tecnico(org_a)["tecnicos"][0]["ordenes"][0]["conceptos"][0]
    assert concepto == {"titulo": "Adicional", "valor": 50000,
                        "nota": "Calculado $62.500: Un punto lo dejó el cliente"}


def test_e3_una_plantilla_SIN_CAMPOS_DE_DINERO_igual_muestra_lo_adicional(org_a, catalogo,
                                                                         user_profile):
    wt = _tipo(org_a, codigo="punto_tv_adicional")
    TV.guardar(org_a, wt, TARIFA)
    _orden(org_a, wt, user_profile, 713, TV.validar_cobro(org_a, wt, _cobro()))
    d = por_tecnico(org_a)
    assert d["configurado"] is True
    assert d["tecnicos"][0]["pendiente"] == 62500


def test_e4_en_cero_no_aparece(org_a, tipo, user_profile):
    TV.guardar(org_a, tipo, TARIFA)
    _orden(org_a, tipo, user_profile, 714, TV.validar_cobro(
        org_a, tipo, _cobro(puntos=1, metros=10, calculado=0, adicional=0)))
    assert por_tecnico(org_a)["tecnicos"] == []


def test_e5_la_REVISION_DEL_CIERRE_lo_suma_con_su_etiqueta(org_a, tipo, user_profile,
                                                          monkeypatch):
    #  Una instalacion que valida una persona, sin preguntarle nada al motor.
    monkeypatch.setattr("campo.instalacion.requiere_validacion_humana", lambda o: True)
    monkeypatch.setattr("campo.contrato.configuracion_de", lambda org: {})
    TV.guardar(org_a, tipo, TARIFA)
    valor = next(c["id"] for c in tipo.versions.first().esquema["campos"] if c.get("dinero"))
    o = _orden(org_a, tipo, user_profile, 715, {valor: 80000, **TV.validar_cobro(
        org_a, tipo, _cobro(adicional=50000, explicacion="Un punto lo dejó el cliente"))})
    dinero = next(p for p in _de_la_instalacion(o) if p["clave"] == "dinero")
    assert "$130.000" in dinero["texto"]
    assert "Valor de la instalación $80.000 · Adicional $50.000" in dinero["texto"]
    assert "El técnico cambió adicional calculado: el motivo está en Dinero." in dinero["texto"]
    assert "Un punto lo dejó" not in dinero["texto"], "texto libre: no se copia a la revisión"


def test_e6_el_COTEJO_con_el_ticket_NO_LLEVA_el_cobro(org_a, tipo, user_profile, monkeypatch):
    """La explicacion es texto libre sobre plata y el cliente: iria al modelo
    sin redactar (revisor de PII, 01/12/2026)."""
    from campo import cotejo_del_reporte as CR
    from campo import revision_del_cierre as RC

    TV.guardar(org_a, tipo, TARIFA)
    o = _orden(org_a, tipo, user_profile, 716, {"solucion": "Se instalaron 3 puntos", **TV.validar_cobro(
        org_a, tipo, _cobro(adicional=50000, explicacion="Juan pidió descuento, tel 3001234567"))})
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
        "asunto": "Instalación", "caso": "Instalar internet y TV", "diagnostico_previo": ""})
    monkeypatch.setattr(RC, "_cierre_de_esta_vuelta", lambda orden: None)
    #  Lo que el tecnico dejo escrito es TODO `datos`, `_tv_*` incluidas: es lo
    #  que hace hoy `_lo_que_escribio_el_tecnico` (no filtra por esquema).
    monkeypatch.setattr(RC, "_lo_que_escribio_el_tecnico", lambda orden, cierre: dict(orden.datos))
    CR.cotejar(o)
    assert "Se instalaron 3 puntos" in enviado.get("que_hizo", ""), \
        f"el cotejo tiene que haber salido: {enviado}"
    assert "_tv_" not in enviado["que_hizo"]
    assert "3001234567" not in enviado["que_hizo"]
