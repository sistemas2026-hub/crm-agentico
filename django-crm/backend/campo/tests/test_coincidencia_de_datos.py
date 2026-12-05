# -*- coding: utf-8 -*-
"""
Un dato escrito en campo contra el dato con el que se despachó la orden.

POR QUÉ ESTAS PRUEBAS NO TOCAN LA BASE
--------------------------------------
`coincidencia.py` no importa Django ni el ORM a propósito, y por eso la regla
se mide con un objeto falso en vez de una orden real. Lo mismo que se hizo con
la palomita de entrega: la regla sale del lugar donde solo se puede medir
levantando toda la infraestructura, y entonces se puede medir rompiéndola.

Las que sí piden `django_db` son las del esquema, porque `validar_esquema_plantilla`
levanta `ValidationError` de Django -- pero tampoco escriben nada.

LO QUE CADA PRUEBA TIENE QUE CAZAR
----------------------------------
Los nombres van a mano y no salen de la constante que se mide. Esa fue una de
las tres trampas del arreglo anterior: `it.each(SIN_PALOMITA)` sacaba su
entrada de la misma lista que verificaba, así que vaciarla dejaba la prueba
iterando cero casos y pasando en verde.
"""

from __future__ import annotations

import pytest
from django.core.exceptions import ValidationError

from campo.services.coincidencia import (
    MODOS_PERMITIDOS,
    coinciden,
    normalizar,
    resolver_referencia,
    ruta_valida,
    verificar_coincidencias,
)
from campo.services.validador import validar_esquema_plantilla


class OrdenFalsa:
    """Lo mínimo que `coincidencia` toca de una orden."""

    def __init__(self, nombre="", telefono="", direccion="", contexto=None):
        self.cliente_nombre = nombre
        self.cliente_telefono = telefono
        self.cliente_direccion = direccion
        self.contexto = contexto if contexto is not None else {}


def esquema_con(cid="cedula_firmante", **reglas):
    return {
        "campos": [{
            "id": cid,
            "titulo": "Cédula del firmante",
            "tipo": "texto",
            "reglas": reglas,
        }],
        "evidencias": [],
    }


# ---------------------------------------------------------------- normalizar

def test_la_cedula_con_puntos_es_la_misma_cedula():
    """«1.098.765-432» y «1098765432» tienen que ser el mismo documento."""
    assert normalizar("1.098.765-432", "documento") == "1098765432"
    assert coinciden("1.098.765-432", "1098765432", "documento")


def test_el_nombre_con_tildes_y_mayusculas_es_la_misma_persona():
    assert coinciden("José Pérez Gómez", "JOSE PEREZ GOMEZ", "nombre")
    assert coinciden("  María  del Carmen ", "maria del carmen", "nombre")


def test_el_nombre_invertido_NO_es_la_misma_persona():
    """
    El orden de las palabras sí distingue. Un nombre invertido en un contrato
    es justo lo que una persona tiene que mirar: igualarlo sería inventar un
    «cumple» que nadie verificó.
    """
    assert not coinciden("Pérez José", "José Pérez", "nombre")


def test_el_telefono_con_indicativo_es_el_mismo_telefono():
    assert coinciden("+57 310 555 1234", "3105551234", "telefono")
    assert coinciden("57 3105551234", "310 555 1234", "telefono")


def test_un_fijo_corto_no_se_recorta_y_sigue_comparandose():
    """Recortar a diez un fijo de siete lo volvería irreconocible."""
    assert normalizar("6012345", "telefono") == "6012345"
    assert coinciden("601-2345", "6012345", "telefono")


def test_telefonos_distintos_no_coinciden():
    assert not coinciden("3105551234", "3105559999", "telefono")


def test_modo_exacta_perdona_espacios_y_caja_y_nada_mas():
    assert coinciden("Casa  Verde", "casa verde", "exacta")
    assert not coinciden("Cra 7 # 12-34", "Carrera 7 No 12-34", "exacta")


# -------------------------------------------------- falla cerrada al comparar

def test_dos_vacios_NO_coinciden():
    """
    La prueba que sostiene todo lo demás.

    Si dos vacíos coincidieran, un campo sin llenar contra una referencia
    ausente daría «cumple»: la afirmación más fuerte salida de la menor
    información posible, que es exactamente el defecto que esto viene a tapar.
    """
    assert not coinciden("", "", "documento")
    assert not coinciden(None, None, "nombre")
    assert not coinciden("   ", "", "exacta")


def test_una_referencia_ausente_no_se_puede_resolver():
    orden = OrdenFalsa(nombre="")
    _, se_pudo = resolver_referencia(orden, "cliente.nombre")
    assert se_pudo is False


def test_una_referencia_en_blanco_tampoco():
    orden = OrdenFalsa(nombre="   ")
    _, se_pudo = resolver_referencia(orden, "cliente.nombre")
    assert se_pudo is False


def test_la_referencia_presente_se_resuelve():
    orden = OrdenFalsa(nombre="Ana Díaz")
    valor, se_pudo = resolver_referencia(orden, "cliente.nombre")
    assert se_pudo is True and valor == "Ana Díaz"


def test_la_cedula_sale_del_contexto_congelado():
    orden = OrdenFalsa(contexto={"cedula": "1098765432"})
    valor, se_pudo = resolver_referencia(orden, "contexto.cedula")
    assert se_pudo is True and valor == "1098765432"


def test_una_ruta_fuera_de_la_lista_blanca_no_resuelve_nada():
    """
    `coincide_con: "org.api_key"` en una plantilla leería un secreto si esto
    hiciera `getattr` sobre una ruta arbitraria.
    """
    orden = OrdenFalsa()
    orden.org = type("X", (), {"api_key": "sk-secreto"})()
    valor, se_pudo = resolver_referencia(orden, "org.api_key")
    assert se_pudo is False and valor is None


# ------------------------------------------------------ verificar_coincidencias

def test_el_dato_que_coincide_no_produce_error():
    orden = OrdenFalsa(contexto={"cedula": "1.098.765-432"})
    esquema = esquema_con(coincide_con="contexto.cedula", comparacion="documento")
    assert verificar_coincidencias(esquema, {"cedula_firmante": "1098765432"}, orden) == []


def test_el_dato_que_no_coincide_produce_NO_COINCIDE():
    orden = OrdenFalsa(contexto={"cedula": "1098765432"})
    esquema = esquema_con(coincide_con="contexto.cedula", comparacion="documento")
    errores = verificar_coincidencias(esquema, {"cedula_firmante": "9999999999"}, orden)
    assert len(errores) == 1
    assert errores[0]["codigo"] == "NO_COINCIDE"
    assert errores[0]["campo_id"] == "cedula_firmante"


def test_una_referencia_que_la_orden_no_trae_traba_en_vez_de_aprobar():
    """
    El caso que no puede fallar abierto: la plantilla pide comparar contra algo
    que esta orden no tiene. Si esto devolviera [] la orden se completaría sin
    verificación alguna, y nadie se enteraría.
    """
    orden = OrdenFalsa(contexto={})
    esquema = esquema_con(coincide_con="contexto.cedula", comparacion="documento")
    errores = verificar_coincidencias(esquema, {"cedula_firmante": "1098765432"}, orden)
    assert len(errores) == 1
    assert errores[0]["codigo"] == "NO_SE_PUEDE_COMPARAR"


def test_un_campo_sin_llenar_no_se_declara_coincidente():
    """
    Vacío no es «no coincide» (eso lo reporta `required`), pero tampoco es
    «cumple». No tiene que aparecer un NO_COINCIDE, y tampoco un pase.
    """
    orden = OrdenFalsa(contexto={"cedula": "1098765432"})
    esquema = esquema_con(coincide_con="contexto.cedula", comparacion="documento")
    assert verificar_coincidencias(esquema, {"cedula_firmante": ""}, orden) == []
    assert not coinciden("", "1098765432", "documento")


def test_un_campo_sin_coincide_con_se_ignora():
    orden = OrdenFalsa(nombre="Ana Díaz")
    esquema = esquema_con(required=True)
    assert verificar_coincidencias(esquema, {"cedula_firmante": "lo que sea"}, orden) == []


def test_sin_comparacion_declarada_usa_exacta():
    orden = OrdenFalsa(nombre="Ana Díaz")
    esquema = esquema_con(cid="nombre_firmante", coincide_con="cliente.nombre")
    assert verificar_coincidencias(esquema, {"nombre_firmante": "ana  díaz"}, orden) == []
    errores = verificar_coincidencias(esquema, {"nombre_firmante": "Ana Diaz"}, orden)
    assert errores and errores[0]["codigo"] == "NO_COINCIDE"


# ------------------------------------------------------------------ privacidad

def test_el_mensaje_no_arrastra_el_dato_del_cliente():
    """
    Un `mensaje` termina en logs y trazas. El valor esperado viaja aparte para
    que la app lo muestre al técnico asignado sin que el texto registrado lo
    lleve adentro.
    """
    orden = OrdenFalsa(contexto={"cedula": "1098765432"})
    esquema = esquema_con(coincide_con="contexto.cedula", comparacion="documento")
    error = verificar_coincidencias(esquema, {"cedula_firmante": "9999999999"}, orden)[0]

    assert "1098765432" not in error["mensaje"]
    assert "9999999999" not in error["mensaje"]
    assert error["valor_esperado"] == "1098765432"
    assert error["valor_escrito"] == "9999999999"


# ------------------------------------------------------- el esquema al publicar

def test_una_ruta_inventada_no_se_puede_publicar():
    """
    Publicar es la última oportunidad: una versión publicada es inmutable, y
    una ruta inventada dejaría la orden trabada para siempre sin forma de
    arreglar la plantilla.
    """
    with pytest.raises(ValidationError):
        validar_esquema_plantilla(esquema_con(coincide_con="cliente.inventado"))


def test_una_ruta_de_secreto_no_se_puede_publicar():
    with pytest.raises(ValidationError):
        validar_esquema_plantilla(esquema_con(coincide_con="org.api_key"))


def test_un_modo_inexistente_no_se_puede_publicar():
    with pytest.raises(ValidationError):
        validar_esquema_plantilla(
            esquema_con(coincide_con="cliente.nombre", comparacion="telepatia"))


def test_no_hay_modo_direccion_y_es_a_proposito():
    """Ninguna normalización determinista iguala «Cra 7 # 12-34» con «Carrera 7 No 12-34»."""
    assert "direccion" not in MODOS_PERMITIDOS
    with pytest.raises(ValidationError):
        validar_esquema_plantilla(
            esquema_con(coincide_con="cliente.direccion", comparacion="direccion"))


def test_comparacion_sin_coincide_con_no_se_puede_publicar():
    """Un modo sin referencia no compara nada, y una plantilla así parece verificar."""
    with pytest.raises(ValidationError):
        validar_esquema_plantilla(esquema_con(comparacion="documento"))


def test_las_rutas_validas_se_publican():
    for ruta in ("cliente.nombre", "cliente.telefono",
                 "cliente.direccion", "contexto.cedula"):
        validar_esquema_plantilla(esquema_con(coincide_con=ruta, comparacion="exacta"))
        assert ruta_valida(ruta)


def test_contexto_a_secas_no_nombra_nada():
    assert not ruta_valida("contexto.")
    with pytest.raises(ValidationError):
        validar_esquema_plantilla(esquema_con(coincide_con="contexto."))
