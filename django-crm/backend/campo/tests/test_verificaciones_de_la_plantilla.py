# -*- coding: utf-8 -*-
"""LAS VERIFICACIONES DE LA PLANTILLA, MÁS CLARAS  --  04/12/2026.
Ver SPEC/objetivos/pasos-de-instalacion-mas-claros.md.

El usuario, con la orden de instalación en el teléfono: quitar el «No aplica»,
«un solo botón de informado», el equipo configurado como checklist de cuatro
que se marca solo al terminar, y el contrato que se marca solo al llenarlo.

  A  las cuatro claves se escriben y se vuelven a leer; sin ellas, igual que hoy.
  B  lo que no se puede.
  C  el validador del servidor: sin «No aplica» no se acepta «No aplica».
  D  «Comprobar conexión» es un bloque que se ubica por paso.
"""
import pytest

from campo import plantillas as P
from campo.services.validador import validar_campos_tecnicos


def _con(**dato):
    return {"campos": [{"titulo": "Verificación", "tipo": "checklist", **dato}], "evidencias": []}


def _campo(esquema):
    return esquema["campos"][0]


# --------------------------------------------------------------------------- A
def test_a1_sin_claves_nuevas_es_igual_que_hoy():
    c = _campo(P.componer(_con()))
    assert c["reglas"]["options"] == ["Hecho", "No aplica"]
    for clave in ("sin_no_aplica", "texto_del_boton", "lista", "se_marca_con"):
        assert clave not in c


def test_a2_las_cuatro_claves_van_y_vuelven():
    lista = ["WAN configurada", "WiFi configurado", "Acceso remoto activo", "Clave de acceso cambiada"]
    for dato in ({"sin_no_aplica": True, "texto_del_boton": "Informado"},
                 {"sin_no_aplica": True, "lista": lista},
                 {"sin_no_aplica": True, "se_marca_con": "contrato"}):
        esquema = P.componer(_con(**dato))
        c = _campo(esquema)
        for k, v in dato.items():
            assert c[k] == v, (k, c)
        assert c["reglas"]["options"] == ["Hecho"]
        definicion, motivos = P.leer_definicion(esquema)
        assert motivos == []
        leido = definicion["campos"][0]
        for k, v in dato.items():
            assert leido[k] == v, (k, leido)
        assert P._para_comparar(P.componer(definicion)) == P._para_comparar(esquema), \
            "guardar sin tocar no cambia nada"


# --------------------------------------------------------------------------- B
@pytest.mark.parametrize("lista", [["Uno"], [f"Item {i}" for i in range(9)]])
def test_b1_una_lista_de_1_o_de_9_no_se_puede(lista):
    with pytest.raises(P.ErrorPlantilla) as e:
        P.componer(_con(lista=lista))
    assert e.value.codigo == "LISTA_INVALIDA"


@pytest.mark.parametrize("dato", [
    {"lista": ["A", "B"], "se_marca_con": "contrato"},
    {"se_marca_con": "otra_cosa"},
])
def test_b2_lista_con_contrato_o_algo_que_no_existe(dato):
    with pytest.raises(P.ErrorPlantilla) as e:
        P.componer(_con(**dato))
    assert e.value.codigo == "VERIFICACION_INVALIDA"


# --------------------------------------------------------------------------- C
def test_c1_sin_no_aplica_el_servidor_rechaza_no_aplica():
    esquema = P.componer({"campos": [{"titulo": "Contrato", "tipo": "checklist", "id": "contrato",
                                      "sin_no_aplica": True}], "evidencias": []})
    limpios, errores = validar_campos_tecnicos(esquema, {"contrato": "Hecho"})
    assert limpios == {"contrato": "Hecho"} and errores == {}
    _, errores = validar_campos_tecnicos(esquema, {"contrato": "No aplica"})
    assert "contrato" in errores


# --------------------------------------------------------------------------- D
def test_d1_comprobar_conexion_se_ubica_por_paso():
    esquema = P.componer({
        "campos": [{"titulo": "Potencia", "tipo": "texto", "paso": "Pruebas"}],
        "evidencias": [],
        "botones_por_paso": {"Pruebas": ["conexion"]},
    })
    assert esquema["pasos"][0].get("botones") == ["conexion"], esquema["pasos"]
