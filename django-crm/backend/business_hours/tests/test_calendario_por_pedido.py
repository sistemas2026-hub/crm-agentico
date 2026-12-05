"""El calendario se lee una vez por peticion, no una por caso (30/11/2026).

Programacion y Despacho tardaban 1,3 a 2,3 s: cada orden pedia el calendario
de la empresa y sus feriados (764 de las 1.155 consultas de /dia-publicado/).
`CalendarioPorPedido` guarda la respuesta lo que dura UNA peticion.

Lo que no puede pasar, y por eso se prueba:
  * que fuera de una peticion (Celery, un comando) quede algo guardado;
  * que un calendario o un feriado cambiado en la misma peticion se siga
    leyendo viejo;
  * que dos empresas compartan la respuesta.
"""

from datetime import date

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext

from business_hours import calendar as C


def _dentro_de_un_pedido(funcion):
    """Corre `funcion` como lo haria una vista, detras del middleware."""
    return C.CalendarioPorPedido(lambda _request: funcion())(None)


@pytest.mark.django_db
def test_a_dentro_de_un_pedido_se_lee_una_sola_vez(calendar_a, org_a):
    def tres_veces():
        with CaptureQueriesContext(connection) as q:
            cals = [C.get_default_calendar(org_a.id) for _ in range(3)]
        return cals, len(q.captured_queries)

    cals, consultas = _dentro_de_un_pedido(tres_veces)
    assert all(c.id == calendar_a.id for c in cals)
    #  El calendario y sus feriados: dos consultas, no seis.
    assert consultas == 2


@pytest.mark.django_db
def test_b_fuera_de_un_pedido_no_guarda_nada(calendar_a, org_a):
    with CaptureQueriesContext(connection) as q:
        C.get_default_calendar(org_a.id)
        C.get_default_calendar(org_a.id)
    assert len(q.captured_queries) == 4
    assert C._del_pedido.get() is None


@pytest.mark.django_db
def test_c_al_terminar_el_pedido_se_olvida(calendar_a, org_a):
    _dentro_de_un_pedido(lambda: C.get_default_calendar(org_a.id))
    assert C._del_pedido.get() is None


@pytest.mark.django_db
def test_d_un_feriado_nuevo_en_el_mismo_pedido_se_ve(calendar_a, org_a, holiday_factory):
    def con_feriado_en_el_medio():
        antes = {h.date for h in C.get_default_calendar(org_a.id).holidays.all()}
        holiday_factory(calendar_a, date=date(2026, 12, 8))
        despues = {h.date for h in C.get_default_calendar(org_a.id).holidays.all()}
        return antes, despues

    antes, despues = _dentro_de_un_pedido(con_feriado_en_el_medio)
    assert date(2026, 12, 8) not in antes
    assert date(2026, 12, 8) in despues


@pytest.mark.django_db
def test_e_cada_empresa_lee_el_suyo(calendar_a, org_a, org_b):
    def las_dos():
        return C.get_default_calendar(org_a.id), C.get_default_calendar(org_b.id)

    del_a, del_b = _dentro_de_un_pedido(las_dos)
    assert del_a is not None and del_a.id == calendar_a.id
    #  org_b no tiene calendario: None, no el de org_a.
    assert del_b is None
