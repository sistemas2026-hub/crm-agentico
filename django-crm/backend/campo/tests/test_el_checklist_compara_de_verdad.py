# -*- coding: utf-8 -*-
"""
EL CHECKLIST LLAMA A LA COMPARACIÓN, Y ESO SE MIDE APARTE

Las pruebas de `test_coincidencia_de_datos.py` miden la regla con un objeto
falso: son rápidas, no tocan la base y cazan cualquier error DENTRO de
`coincidencia.py`. Lo que NO pueden ver es que el checklist la llame.

Es exactamente la trampa que apareció el 02/12 con la palomita de entrega: las
seis pruebas del módulo seguían en verde con la plantilla desconectada, porque
ninguna pasaba por la plantilla. Si `verificar_checklist_completo` dejara de
hacer `extend(verificar_coincidencias(...))`, los 27 casos puros seguirían
pasando y una orden con la cédula equivocada se completaría sin que nadie se
enterara.

Esta prueba es la que muere con esa mutación. Es la única acá que pide base de
datos, y es el precio de medir la conexión y no solo las dos puntas.
"""

from __future__ import annotations

import pytest

from campo.models import OrdenTrabajo, WorkType, WorkTypeVersion
from campo.services.validador import verificar_checklist_completo

ESQUEMA = {
    "pasos": [{"id": "paso_1", "titulo": "Contrato"}],
    "campos": [
        {
            "id": "cedula_firmante",
            "titulo": "Cédula del firmante",
            "tipo": "texto",
            "reglas": {"required": True, "coincide_con": "contexto.cedula",
                       "comparacion": "documento"},
        },
        {
            "id": "nombre_firmante",
            "titulo": "Nombre del firmante",
            "tipo": "texto",
            "reglas": {"required": True, "coincide_con": "cliente.nombre",
                       "comparacion": "nombre"},
        },
    ],
    "evidencias": [],
}


@pytest.fixture
def version_contrato(org_a):
    wt = WorkType.objects.create(
        org=org_a, codigo="alta_contrato", nombre="Alta con contrato")
    return WorkTypeVersion.objects.create(
        work_type=wt, version=1, schema_version=1,
        estado=WorkTypeVersion.PUBLICADA, esquema=ESQUEMA)


def _orden(org, version, datos, contexto):
    return OrdenTrabajo.objects.create(
        org=org,
        numero=9100,
        tipo_trabajo_version=version,
        cliente_nombre="José Pérez Gómez",
        cliente_direccion="Calle 50 # 10-20",
        estado_operativo=OrdenTrabajo.EN_SITIO,
        datos=datos,
        contexto=contexto,
        revision=1,
    )


@pytest.mark.django_db
def test_el_checklist_frena_una_cedula_que_no_es_la_del_cliente(org_a, version_contrato):
    """
    LA PRUEBA QUE CAZA LA DESCONEXIÓN.

    Sacale el `extend(verificar_coincidencias(...))` de
    `verificar_checklist_completo` y esta se pone roja sola. Las 27 puras no.
    """
    orden = _orden(
        org_a, version_contrato,
        datos={"cedula_firmante": "9999999999",
               "nombre_firmante": "José Pérez Gómez"},
        contexto={"cedula": "1.098.765-432"})

    codigos = {e["codigo"] for e in verificar_checklist_completo(orden)}
    assert "NO_COINCIDE" in codigos


@pytest.mark.django_db
def test_el_checklist_pasa_cuando_los_dos_datos_cuadran(org_a, version_contrato):
    """Con puntos, tildes y mayúsculas distintas, pero el mismo cliente."""
    orden = _orden(
        org_a, version_contrato,
        datos={"cedula_firmante": "1098765432",
               "nombre_firmante": "JOSE PEREZ GOMEZ"},
        contexto={"cedula": "1.098.765-432"})

    assert verificar_checklist_completo(orden) == []


@pytest.mark.django_db
def test_el_checklist_frena_un_nombre_que_no_es_el_del_cliente(org_a, version_contrato):
    orden = _orden(
        org_a, version_contrato,
        datos={"cedula_firmante": "1098765432",
               "nombre_firmante": "Carlos Ramírez"},
        contexto={"cedula": "1098765432"})

    errores = [e for e in verificar_checklist_completo(orden)
               if e["codigo"] == "NO_COINCIDE"]
    assert len(errores) == 1
    assert errores[0]["campo_id"] == "nombre_firmante"


@pytest.mark.django_db
def test_sin_la_cedula_en_el_contexto_la_orden_se_traba_en_vez_de_pasar(
        org_a, version_contrato):
    """
    El caso que no puede fallar abierto, medido a través del checklist.

    La plantilla pide comparar contra `contexto.cedula` y esta orden se
    despachó sin ese dato. Si el checklist devolviera [] la orden se
    completaría sin verificación y nadie lo sabría.
    """
    orden = _orden(
        org_a, version_contrato,
        datos={"cedula_firmante": "1098765432",
               "nombre_firmante": "José Pérez Gómez"},
        contexto={})

    codigos = {e["codigo"] for e in verificar_checklist_completo(orden)}
    assert "NO_SE_PUEDE_COMPARAR" in codigos
