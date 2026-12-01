"""
================================================================================
 PEDIR LOS RECORDATORIOS DE PAGO A LOS SUSPENDIDOS  --  01/12/2026
================================================================================
El recordatorio lo decide el motor (nucleo/seguimiento/aviso_de_suspension.py):
a quien, cuanto debe, cada cuanto y en que horario. El CRM solo es el reloj:
cada tanto le pide un lote por empresa, y NO lo pide en los festivos del
calendario laboral de la empresa (un puente, un dia propio). Los festivos del
pais los calcula el motor; en Colombia la Ley 2300 de 2023 no deja cobrar en
festivo.

Un lote por empresa y por vuelta: el motor ya corta en 'lote' envios y un
techo diario, y una empresa que no contesta no deja sin lote a las demas.
Nada de lo que vuelve va al log salvo conteos: el motor no devuelve servicios
ni telefonos, y aca tampoco se escriben.

Si el aviso esta apagado o sin plantilla, el motor contesta 'no_listo' sin
leer nada: pedir cada 15 minutos a una empresa que no lo usa no cuesta.
================================================================================
"""
import logging
from datetime import datetime
from zoneinfo import ZoneInfo

logger = logging.getLogger(__name__)

#: Cuanto se espera al motor. El lote se corta solo a los 120 s
#: (aviso_de_suspension.SEGUNDOS_MAXIMOS_DEL_LOTE); esto deja margen.
ESPERA_DEL_LOTE_S = 170


def hoy_es_festivo(org, ahora=None) -> bool:
    """Si hoy, en la zona de la empresa, es festivo en ALGUNO de sus
    calendarios: el de cuadrillas se crea con is_default=False y un festivo
    cargado ahi tambien es festivo. Sin festivos cargados no es festivo, y
    por eso no es la unica guarda: el motor calcula los del pais
    ('aviso_de_suspension.festivos_pais')."""
    from business_hours.models import BusinessHoliday

    try:
        zona = ZoneInfo(org.timezone or "UTC")
    except Exception:  # noqa: BLE001 -- una zona mal escrita no frena el resto
        zona = ZoneInfo("UTC")
    hoy = (ahora or datetime.now(tz=zona)).astimezone(zona).date()
    return BusinessHoliday.objects.filter(org=org, date=hoy).exists()


def pedir_lote(base, cabeceras, tenant):
    """Lo que contesto el motor, o None si no contesto."""
    import requests

    try:
        r = requests.post(f"{base}/avisos/suspension/lote", json={"tenant": tenant},
                          headers=cabeceras, timeout=ESPERA_DEL_LOTE_S)
        return r.json() if r.content else {}
    except Exception:  # noqa: BLE001 -- un motor caido no rompe a las demas empresas
        return None


def avisar_a_todas(ahora=None) -> dict:
    """Un lote por empresa activa. Lo llama la tarea de celery-beat."""
    from campo.services.ips_libres import _motor
    from common.models import Org
    from common.tasks import clear_rls_context, set_rls_context
    from operaciones.areas_del_tenant import tenant_de

    base, cabeceras = _motor()
    salida = {"lotes": [], "festivo": 0, "sin_tenant": 0, "errores": []}
    try:
        for org in Org.objects.filter(is_active=True):
            set_rls_context(org.id)
            try:
                tenant = tenant_de(org)
                if not tenant:
                    salida["sin_tenant"] += 1
                    continue
                if hoy_es_festivo(org, ahora):
                    salida["festivo"] += 1
                    continue
                datos = pedir_lote(base, cabeceras, tenant)
                if datos is None:
                    salida["errores"].append({"org": str(org.id), "error": "motor_no_contesta"})
                    continue
                resumen = {k: datos.get(k) for k in
                           ("no_listo", "enviados", "revisados", "motivos", "quedan", "motivo",
                            "modo_prueba", "error")
                           if datos.get(k) is not None}
                salida["lotes"].append({"tenant": tenant, **resumen})
                logger.info("recordatorio a suspendidos: tenant=%s %s", tenant, resumen)
            except Exception as e:  # noqa: BLE001
                salida["errores"].append({"org": str(org.id), "error": type(e).__name__})
    finally:
        clear_rls_context()
    return salida
