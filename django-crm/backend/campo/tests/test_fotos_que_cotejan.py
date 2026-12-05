# -*- coding: utf-8 -*-
"""LA FOTO COTEJA LO ESCRITO  --  04/12/2026. Ver SPEC/objetivos/cotejo-foto-datos.md.

Cada foto de la plantilla puede marcarse `cotejar`: la cedula contra el
documento y el nombre del contrato, el recibo contra la direccion, el precinto
contra el dato «precinto del cliente». La lectura y la comparacion son de la
app; aca se prueba que la marca se valide, se escriba y se vuelva a leer.

  A  se escribe y se lee de vuelta; sin marca no hay clave.
  B  lo que no se puede: un valor raro, dos recibos, precinto sin su dato.
  C  guardar sin tocar no cambia nada.
"""
import pytest

from campo import plantillas as P

PRECINTO = {"titulo": "Precinto", "tipo": "texto", "al_proveedor": "precinto_del_cliente"}


def _definicion(*fotos, campos=(PRECINTO,)):
    return {"campos": [dict(c) for c in campos], "evidencias": [dict(f) for f in fotos]}


COMPLETA = _definicion(
    {"titulo": "Cédula por delante", "cotejar": "documento"},
    {"titulo": "Cédula por detrás", "cotejar": "documento"},
    {"titulo": "Recibo público", "cotejar": "direccion"},
    {"titulo": "Foto del precinto", "cotejar": "precinto"},
    {"titulo": "ONU instalada"},
)


# --------------------------------------------------------------------------- A
def test_a1_componer_escribe_la_marca_y_leer_la_devuelve():
    esquema = P.componer(COMPLETA)
    marcas = {e["titulo"]: e.get("cotejar") for e in esquema["evidencias"]}
    assert marcas == {"Cédula por delante": "documento", "Cédula por detrás": "documento",
                      "Recibo público": "direccion", "Foto del precinto": "precinto",
                      "ONU instalada": None}
    definicion, motivos = P.leer_definicion(esquema)
    assert motivos == []
    leidas = {e["titulo"]: e["cotejar"] for e in definicion["evidencias"]}
    assert leidas == {**marcas, "ONU instalada": ""}


def test_a2_sin_marca_no_aparece_la_clave():
    esquema = P.componer(_definicion({"titulo": "ONU"}, {"titulo": "Otra", "cotejar": ""}))
    assert all("cotejar" not in e for e in esquema["evidencias"])


# --------------------------------------------------------------------------- B
def test_b1_un_valor_desconocido_es_COTEJAR_INVALIDO():
    with pytest.raises(P.ErrorPlantilla) as e:
        P.componer(_definicion({"titulo": "Cédula", "cotejar": "cedula"}))
    assert e.value.codigo == "COTEJAR_INVALIDO"
    assert "Cédula" in e.value.mensaje


@pytest.mark.parametrize("marca", ["direccion", "precinto"])
def test_b2_dos_fotos_con_la_misma_marca_es_COTEJAR_REPETIDO(marca):
    with pytest.raises(P.ErrorPlantilla) as e:
        P.componer(_definicion({"titulo": "Una", "cotejar": marca},
                               {"titulo": "Otra", "cotejar": marca}))
    assert e.value.codigo == "COTEJAR_REPETIDO"


def test_b2b_dos_fotos_de_documento_SI_se_puede():
    esquema = P.componer(_definicion({"titulo": "Delante", "cotejar": "documento"},
                                     {"titulo": "Detrás", "cotejar": "documento"}))
    assert [e["cotejar"] for e in esquema["evidencias"]] == ["documento", "documento"]


def test_b3_precinto_sin_dato_precinto_del_cliente_es_COTEJAR_SIN_PRECINTO():
    with pytest.raises(P.ErrorPlantilla) as e:
        P.componer(_definicion({"titulo": "Foto del precinto", "cotejar": "precinto"},
                               campos=({"titulo": "Precinto", "tipo": "texto"},)))
    assert e.value.codigo == "COTEJAR_SIN_PRECINTO"


# --------------------------------------------------------------------------- C
def test_c1_guardar_sin_tocar_no_cambia_nada():
    esquema = P.componer(COMPLETA)
    definicion, _ = P.leer_definicion(esquema)
    otra_vez = P.componer(definicion)
    assert otra_vez["evidencias"] == esquema["evidencias"]
    assert P._para_comparar(otra_vez) == P._para_comparar(esquema)
