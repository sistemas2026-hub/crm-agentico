# -*- coding: utf-8 -*-
"""
La API de Fase 2 y 3, y los codigos que devuelve.

POR QUE LAS PRUEBAS MIRAN EL CODIGO HTTP Y NO SOLO EL CUERPO
------------------------------------------------------------
    400  el dato esta mal escrito                 -> corregilo
    409  el estado del inventario no lo permite   -> mira el numero o el aparato

Con 400 para las dos cosas la pantalla no puede distinguir "escribiste mal la
cantidad" de "no queda material libre", y termina mostrando "no se pudo" para
todo. La distincion es la que hace que un mensaje sirva.
"""

from decimal import Decimal

import pytest

from campo.inventario import UbicacionInventario
from campo.inventario_operacion import Proveedor, ReservaDeMaterial
from campo.models import MaterialCatalogo
from campo.services import inventario as inv
from campo.services import inventario_operacion as op

pytestmark = pytest.mark.django_db

LIBRE = "/api/campo/inventario/libre/"
RESERVAS = "/api/campo/inventario/reservas/"
TRASLADOS = "/api/campo/inventario/traslados/"
CONTEOS = "/api/campo/inventario/conteos/"
PROVEEDORES = "/api/campo/inventario/proveedores/"
COMPRAS = "/api/campo/inventario/compras/"
VALORIZACION = "/api/campo/inventario/valorizacion/"
REPORTES = "/api/campo/inventario/reportes/"


@pytest.fixture
def bodega(org_a):
    return UbicacionInventario.objects.create(
        org=org_a, tipo=UbicacionInventario.BODEGA, nombre="Bodega Central"
    )


@pytest.fixture
def bodega_norte(org_a):
    return UbicacionInventario.objects.create(
        org=org_a, tipo=UbicacionInventario.BODEGA, nombre="Bodega Norte"
    )


@pytest.fixture
def conector(org_a):
    return MaterialCatalogo.objects.create(
        org=org_a, codigo="CON-SC-APC", nombre="Conector SC/APC", unidad="unidades"
    )


@pytest.fixture
def con_cien(org_a, bodega, conector):
    inv.registrar_entrada(
        org=org_a, material=conector, cantidad=100, ubicacion_destino=bodega
    )
    return conector


# ---------------------------------------------------------------------------
# Reservas y libre
# ---------------------------------------------------------------------------

def test_libre_devuelve_las_tres_cifras_juntas(admin_client, org_a, bodega,
                                               con_cien):
    """"Quedan 70" sin decir que hay 100 y 30 comprometidos no se entiende."""
    op.reservar(org=org_a, ubicacion=bodega, material=con_cien, cantidad=30)

    r = admin_client.get(LIBRE, {"ubicacion": str(bodega.id)})
    assert r.status_code == 200
    fila = r.json()["materiales"][0]
    # Se compara el VALOR y no su texto: Postgres serializa 30 como "30.000"
    # --la columna tiene decimal_places=3-- y SQLite como "30". Afirmar sobre el
    # formato mide el motor de base, no el comportamiento. Encontrado el
    # 30/09/2026, al correr campo/ entera contra Postgres real por primera vez.
    assert Decimal(fila["existencia"]) == Decimal("100")
    assert Decimal(fila["reservado"]) == Decimal("30")
    assert Decimal(fila["libre"]) == Decimal("70")


def test_reservar_por_la_api(admin_client, org_a, bodega, con_cien):
    r = admin_client.post(RESERVAS, {
        "ubicacion": str(bodega.id), "material": "CON-SC-APC", "cantidad": "25",
        "motivo": "instalaciones de mañana",
    }, format="json")
    assert r.status_code == 201, r.content
    assert Decimal(r.json()["libre_ahora"]) == Decimal("75")


def test_reservar_mas_de_lo_libre_da_409(admin_client, org_a, bodega, con_cien):
    """409 y no 400: el dato esta bien, el material no alcanza."""
    admin_client.post(RESERVAS, {
        "ubicacion": str(bodega.id), "material": "CON-SC-APC", "cantidad": "90",
    }, format="json")
    r = admin_client.post(RESERVAS, {
        "ubicacion": str(bodega.id), "material": "CON-SC-APC", "cantidad": "30",
    }, format="json")
    assert r.status_code == 409, r.content
    assert "quedan 10" in r.json()["detail"]


def test_liberar_por_la_api_no_borra_la_reserva(admin_client, org_a, bodega,
                                                con_cien):
    reserva = op.reservar(org=org_a, ubicacion=bodega, material=con_cien,
                          cantidad=30)
    r = admin_client.post(
        f"{RESERVAS}{reserva.id}/liberar/", {"motivo": "se cayo la orden"},
        format="json")
    assert r.status_code == 200, r.content
    assert Decimal(r.json()["libre_ahora"]) == Decimal("100")
    assert ReservaDeMaterial.objects.filter(org=org_a).count() == 1


def test_las_reservas_se_listan_por_ubicacion(admin_client, org_a, bodega,
                                              con_cien):
    op.reservar(org=org_a, ubicacion=bodega, material=con_cien, cantidad=12)
    r = admin_client.get(RESERVAS, {"ubicacion": str(bodega.id)})
    assert r.status_code == 200
    assert len(r.json()["reservas"]) == 1
    assert r.json()["reservas"][0]["cantidad"] == "12.000"


# ---------------------------------------------------------------------------
# Traslados
# ---------------------------------------------------------------------------

def test_trasladar_por_la_api(admin_client, org_a, bodega, bodega_norte,
                              con_cien):
    r = admin_client.post(TRASLADOS, {
        "ubicacion_origen": str(bodega.id),
        "ubicacion_destino": str(bodega_norte.id),
        "lineas": [{"material": "CON-SC-APC", "cantidad": "20"}],
        "motivo": "reparto",
    }, format="json")
    assert r.status_code == 201, r.content
    assert inv.existencia(bodega, con_cien) == Decimal("80")
    assert inv.existencia(bodega_norte, con_cien) == Decimal("20")


def test_trasladar_al_mismo_sitio_da_409(admin_client, org_a, bodega, con_cien):
    r = admin_client.post(TRASLADOS, {
        "ubicacion_origen": str(bodega.id),
        "ubicacion_destino": str(bodega.id),
        "lineas": [{"material": "CON-SC-APC", "cantidad": "5"}],
    }, format="json")
    assert r.status_code == 409, r.content


# ---------------------------------------------------------------------------
# Conteo fisico
# ---------------------------------------------------------------------------

def test_el_ciclo_de_un_conteo_por_la_api(admin_client, org_a, bodega, con_cien):
    abierto = admin_client.post(CONTEOS, {"ubicacion": str(bodega.id)},
                                format="json")
    assert abierto.status_code == 201, abierto.content
    cid = abierto.json()["id"]

    anotado = admin_client.post(f"{CONTEOS}{cid}/anotar/", {
        "material": "CON-SC-APC", "cantidad": "93",
        "motivo": "faltaban siete",
    }, format="json")
    assert anotado.status_code == 201, anotado.content

    cerrado = admin_client.post(f"{CONTEOS}{cid}/cerrar/", {}, format="json")
    assert cerrado.status_code == 200, cerrado.content
    cuerpo = cerrado.json()
    assert cuerpo["ajustes"] == 1
    linea = cuerpo["lineas"][0]
    assert linea["contado"] == "93.000"
    assert linea["segun_sistema"] == "100.000"
    assert linea["diferencia"] == "-7.000"
    assert linea["ajuste"] is not None

    # El saldo quedo en lo contado, y por un movimiento.
    assert inv.existencia(bodega, con_cien) == Decimal("93")


def test_dos_conteos_abiertos_dan_409(admin_client, org_a, bodega):
    admin_client.post(CONTEOS, {"ubicacion": str(bodega.id)}, format="json")
    r = admin_client.post(CONTEOS, {"ubicacion": str(bodega.id)}, format="json")
    assert r.status_code == 409, r.content


# --- La planilla entera (02/12/2026) ----------------------------------------

@pytest.fixture
def grapa(org_a, bodega):
    m = MaterialCatalogo.objects.create(
        org=org_a, codigo="GRAPA", nombre="Grapa", unidad="unidades"
    )
    inv.registrar_entrada(org=org_a, material=m, cantidad=500,
                          ubicacion_destino=bodega)
    return m


def _abrir(admin_client, bodega):
    r = admin_client.post(CONTEOS, {"ubicacion": str(bodega.id)}, format="json")
    assert r.status_code == 201, r.content
    return r.json()["id"]


def test_la_planilla_se_guarda_de_una_vez_y_se_relee(admin_client, org_a,
                                                    bodega, con_cien, grapa):
    """Lo anotado en un borrador se puede volver a ver: antes la API decía
    cuántas líneas había y no cuáles."""
    cid = _abrir(admin_client, bodega)
    r = admin_client.post(f"{CONTEOS}{cid}/anotar/", {"lineas": [
        {"material": "CON-SC-APC", "cantidad": "98", "motivo": "dos rotos"},
        {"material": "GRAPA", "cantidad": "500"},
    ]}, format="json")
    assert r.status_code == 201, r.content
    assert r.json() == {"anotadas": 2, "quitadas": 0}

    d = admin_client.get(f"{CONTEOS}{cid}/").json()
    assert d["estado"] == "borrador"
    assert d["ubicacion_id"] == str(bodega.id)
    por_codigo = {l["material"]: l for l in d["lineas"]}
    assert Decimal(por_codigo["CON-SC-APC"]["contado"]) == Decimal("98")
    assert por_codigo["CON-SC-APC"]["motivo"] == "dos rotos"
    # En borrador el sistema todavía no quedó congelado.
    assert por_codigo["GRAPA"]["segun_sistema"] is None

    # Una casilla que se vacía quita lo anotado de ese material.
    r = admin_client.post(f"{CONTEOS}{cid}/anotar/", {"lineas": [
        {"material": "GRAPA", "cantidad": ""},
    ]}, format="json")
    assert r.json() == {"anotadas": 0, "quitadas": 1}
    d = admin_client.get(f"{CONTEOS}{cid}/").json()
    assert [l["material"] for l in d["lineas"]] == ["CON-SC-APC"]

    # Lo no anotado no se toca al cerrar.
    admin_client.post(f"{CONTEOS}{cid}/cerrar/", {}, format="json")
    assert inv.existencia(bodega, con_cien) == Decimal("98")
    assert inv.existencia(bodega, grapa) == Decimal("500")

    # Y lo cerrado se puede releer con lo que decía el sistema congelado.
    d = admin_client.get(f"{CONTEOS}{cid}/").json()
    assert d["estado"] == "cerrado"
    linea = d["lineas"][0]
    assert Decimal(linea["segun_sistema"]) == Decimal("100")
    assert Decimal(linea["diferencia"]) == Decimal("-2")
    assert linea["ajuste"] is not None

    lista = admin_client.get(CONTEOS).json()["conteos"]
    assert lista[0]["lineas"] == 1 and lista[0]["ajustes"] == 1
    assert lista[0]["ubicacion_id"] == str(bodega.id)


def test_una_cantidad_negativa_no_deja_la_planilla_a_medias(admin_client, org_a,
                                                            bodega, con_cien,
                                                            grapa):
    cid = _abrir(admin_client, bodega)
    r = admin_client.post(f"{CONTEOS}{cid}/anotar/", {"lineas": [
        {"material": "CON-SC-APC", "cantidad": "98"},
        {"material": "GRAPA", "cantidad": "-3"},
    ]}, format="json")
    assert r.status_code == 409, r.content
    assert admin_client.get(f"{CONTEOS}{cid}/").json()["lineas"] == []

    r = admin_client.post(f"{CONTEOS}{cid}/anotar/", {"lineas": [
        {"material": "CON-SC-APC", "cantidad": "noventa"},
    ]}, format="json")
    assert r.status_code == 400, r.content


def test_descartar_un_borrador_libera_la_ubicacion(admin_client, org_a, bodega,
                                                   con_cien):
    """El mensaje de abrir decía «cerralo o descartalo» y no había cómo."""
    cid = _abrir(admin_client, bodega)
    admin_client.post(f"{CONTEOS}{cid}/anotar/", {"lineas": [
        {"material": "CON-SC-APC", "cantidad": "1"},
    ]}, format="json")

    r = admin_client.delete(f"{CONTEOS}{cid}/")
    assert r.status_code == 204, r.content
    assert admin_client.get(f"{CONTEOS}{cid}/").status_code == 404
    # Descartar no escribió nada en el libro.
    assert inv.existencia(bodega, con_cien) == Decimal("100")
    # Y se puede abrir otro.
    _abrir(admin_client, bodega)


def test_un_conteo_cerrado_no_se_descarta(admin_client, org_a, bodega, con_cien):
    cid = _abrir(admin_client, bodega)
    admin_client.post(f"{CONTEOS}{cid}/anotar/", {"lineas": [
        {"material": "CON-SC-APC", "cantidad": "90"},
    ]}, format="json")
    admin_client.post(f"{CONTEOS}{cid}/cerrar/", {}, format="json")

    r = admin_client.delete(f"{CONTEOS}{cid}/")
    assert r.status_code == 409, r.content
    assert inv.existencia(bodega, con_cien) == Decimal("90")


# ---------------------------------------------------------------------------
# FASE 3
# ---------------------------------------------------------------------------

def test_crear_proveedor_y_registrar_una_compra(admin_client, org_a, bodega,
                                                conector):
    p = admin_client.post(PROVEEDORES, {
        "nombre": "Fibras del Norte", "identificacion": "900123456-7",
    }, format="json")
    assert p.status_code == 201, p.content

    c = admin_client.post(COMPRAS, {
        "ubicacion_destino": str(bodega.id),
        "proveedor": p.json()["id"],
        "referencia": "FAC-8891",
        "lineas": [{"material": "CON-SC-APC", "cantidad": "200",
                    "costo_unitario": "1500"}],
    }, format="json")
    assert c.status_code == 201, c.content
    assert inv.existencia(bodega, conector) == Decimal("200")


def test_la_misma_factura_dos_veces_da_409(admin_client, org_a, bodega, conector):
    p = admin_client.post(PROVEEDORES, {"nombre": "Fibras del Sur"},
                          format="json")
    cuerpo = {
        "ubicacion_destino": str(bodega.id),
        "proveedor": p.json()["id"],
        "referencia": "F-777",
        "lineas": [{"material": "CON-SC-APC", "cantidad": "10",
                    "costo_unitario": "1"}],
    }
    assert admin_client.post(COMPRAS, cuerpo, format="json").status_code == 201
    r = admin_client.post(COMPRAS, cuerpo, format="json")
    assert r.status_code == 409, r.content
    assert "ya se registró" in r.json()["detail"]


def test_la_valorizacion_avisa_de_lo_que_no_puede_valorizar(
    admin_client, org_a, bodega, conector
):
    op.registrar_compra(
        org=org_a, ubicacion_destino=bodega, referencia="F-V",
        lineas=[{"material": conector, "cantidad": 100, "costo_unitario": "1500"}],
    )
    otro = MaterialCatalogo.objects.create(
        org=org_a, codigo="ONT-X", nombre="ONT sin costo"
    )
    inv.registrar_entrada(org=org_a, material=otro, cantidad=3,
                          ubicacion_destino=bodega)

    r = admin_client.get(VALORIZACION, {"ubicacion": str(bodega.id)})
    assert r.status_code == 200
    cuerpo = r.json()
    assert cuerpo["total"] == "150000.00"
    assert len(cuerpo["sin_costo_conocido"]) == 1
    assert "no entran en el total" in cuerpo["advertencia"]


# ---------------------------------------------------------------------------
# Reportes
# ---------------------------------------------------------------------------

def test_los_tres_reportes_responden(admin_client, org_a, bodega, con_cien):
    for cual in ("consumo", "tecnicos", "descuadres"):
        r = admin_client.get(REPORTES, {"de": cual})
        assert r.status_code == 200, (cual, r.content)
        assert r.json()["de"] == cual
        assert isinstance(r.json()["filas"], list)


def test_un_reporte_que_no_existe_lo_dice_y_lista_los_que_hay(admin_client):
    """Un 400 mudo obliga a adivinar el nombre correcto."""
    r = admin_client.get(REPORTES, {"de": "inventado"})
    assert r.status_code == 400
    assert "consumo, tecnicos, descuadres" in r.json()["detail"]


# ---------------------------------------------------------------------------
# Permisos y aislamiento
# ---------------------------------------------------------------------------

def test_un_tecnico_raso_no_puede_reservar(user_client, org_a, bodega, con_cien):
    r = user_client.post(RESERVAS, {
        "ubicacion": str(bodega.id), "material": "CON-SC-APC", "cantidad": "5",
    }, format="json")
    assert r.status_code == 403, r.content


def test_un_tecnico_raso_SI_puede_leer_un_reporte(user_client, org_a):
    """Saber en que se fue el material no mueve nada."""
    r = user_client.get(REPORTES, {"de": "consumo"})
    assert r.status_code == 200, r.content


def test_otra_empresa_no_ve_las_reservas(org_b_client, org_a, bodega, con_cien):
    op.reservar(org=org_a, ubicacion=bodega, material=con_cien, cantidad=30)
    # La ubicacion es de org_a: para org_b no existe.
    r = org_b_client.get(RESERVAS, {"ubicacion": str(bodega.id)})
    assert r.status_code == 404, r.content
