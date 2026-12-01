"""EL RECORDATORIO DE PAGO A LOS SUSPENDIDOS  --  01/12/2026.

El motor decide a quien, cuanto y cuando (nucleo/seguimiento/aviso_de_suspension.py,
con su propia prueba). Lo que el CRM tiene que hacer bien, y se prueba aca:

  - estar en el reloj de celery-beat, lejos de las rafagas de :00/:05/:07/:20;
  - pedir UN lote por empresa con tenant, con el token de servicio, y solo
    con el tenant en el cuerpo (quien pide no elige destinatarios);
  - NO pedir en un festivo del calendario laboral de la empresa;
  - una empresa cuyo motor no contesta no deja sin lote a las demas;
  - el resumen lleva conteos y nada de lo que el motor no deberia mandar.
"""
from datetime import date, datetime
from zoneinfo import ZoneInfo

import pytest

from common import recordatorio_a_suspendidos as rec


def test_a_esta_en_el_reloj_de_celery():
    from celery.schedules import crontab

    from crm.celery import app

    entrada = app.conf.beat_schedule.get("recordar-pago-a-suspendidos")
    assert entrada, "sin entrada en beat_schedule nadie pide los recordatorios"
    assert entrada["task"] == "common.tasks.recordar_pago_a_suspendidos"
    assert entrada["schedule"] == crontab(minute="11,26,41,56")


class _Respuesta:
    def __init__(self, cuerpo):
        self._cuerpo = cuerpo
        self.content = b"x"

    def json(self):
        return self._cuerpo


@pytest.fixture
def motor(monkeypatch, org_a, org_b):
    import requests

    from operaciones import areas_del_tenant

    estado = {"pedidos": [], "caido": set(),
              "respuesta": {"enviados": 3, "revisados": 5, "motivos": {"sin_deuda": 2},
                            "quedan": True, "modo_prueba": False,
                            "telefono": "3001234567"}}
    tenants = {org_a.id: "empresa-a", org_b.id: "empresa-b"}
    monkeypatch.setattr(areas_del_tenant, "tenant_de", lambda org: tenants.get(org.id, ""))
    monkeypatch.setenv("MOTOR_SERVICE_TOKEN", "token-de-prueba")

    def post(url, json=None, headers=None, timeout=None):
        estado["pedidos"].append({"ruta": url.rsplit("/", 3)[-3:], "cuerpo": json,
                                  "headers": headers, "timeout": timeout})
        if json["tenant"] in estado["caido"]:
            raise requests.ConnectionError("motor caido")
        return _Respuesta(estado["respuesta"])

    monkeypatch.setattr(requests, "post", post)
    return estado


def test_b_un_lote_por_empresa_con_token_y_solo_el_tenant(motor, org_a, org_b):
    salida = rec.avisar_a_todas()
    pedidos = {p["cuerpo"]["tenant"]: p for p in motor["pedidos"]}
    assert set(pedidos) == {"empresa-a", "empresa-b"}
    p = pedidos["empresa-a"]
    assert p["ruta"] == ["avisos", "suspension", "lote"]
    assert p["cuerpo"] == {"tenant": "empresa-a"}, "quien pide no elige a quien se le escribe"
    assert p["headers"] == {"X-Servicio-Token": "token-de-prueba"}
    assert p["timeout"] == rec.ESPERA_DEL_LOTE_S
    lote = next(x for x in salida["lotes"] if x["tenant"] == "empresa-a")
    assert lote["enviados"] == 3 and lote["motivos"] == {"sin_deuda": 2}
    assert "telefono" not in lote, "el resumen solo copia conteos conocidos"


def test_c_en_festivo_no_se_pide(motor, org_a, org_b):
    from business_hours.models import BusinessCalendar, BusinessHoliday

    org_a.timezone = "America/Bogota"
    org_a.save(update_fields=["timezone"])
    cal = BusinessCalendar.objects.create(org=org_a, timezone="America/Bogota")
    BusinessHoliday.objects.create(org=org_a, calendar=cal, date=date(2026, 12, 8),
                                   name="Inmaculada Concepcion")
    festivo = datetime(2026, 12, 8, 10, tzinfo=ZoneInfo("America/Bogota"))
    salida = rec.avisar_a_todas(ahora=festivo)
    assert [p["cuerpo"]["tenant"] for p in motor["pedidos"]] == ["empresa-b"]
    assert salida["festivo"] == 1

    motor["pedidos"].clear()
    rec.avisar_a_todas(ahora=datetime(2026, 12, 9, 10, tzinfo=ZoneInfo("America/Bogota")))
    assert {p["cuerpo"]["tenant"] for p in motor["pedidos"]} == {"empresa-a", "empresa-b"}


def test_d_un_motor_que_no_contesta_no_frena_a_las_demas(motor, org_a, org_b):
    motor["caido"].add("empresa-a")
    salida = rec.avisar_a_todas()
    assert [e["error"] for e in salida["errores"]] == ["motor_no_contesta"]
    assert [x["tenant"] for x in salida["lotes"]] == ["empresa-b"]


def test_e_la_tarea_llama_a_avisar_a_todas(monkeypatch):
    from common import tasks

    monkeypatch.setattr(rec, "avisar_a_todas", lambda: {"lotes": ["ok"]})
    assert tasks.recordar_pago_a_suspendidos() == {"lotes": ["ok"]}
