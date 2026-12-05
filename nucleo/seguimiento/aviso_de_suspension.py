# -*- coding: utf-8 -*-
"""
================================================================================
 EL RECORDATORIO DE PAGO A LOS SUSPENDIDOS  --  01/12/2026
================================================================================

Hasta hoy se lo mandaba al cliente un CRM conectado al sistema del ISP, y ese
CRM se va a apagar. Desde ahora lo manda Dexter: a quien tiene el servicio
SUSPENDIDO y debe, le dice cuanto debe -- la cifra exacta, decision del
usuario el 01/12/2026 -- y que al pagar se lo reactivan.

QUIEN DISPARA Y QUIEN DECIDE
----------------------------
El CRM pide un lote cada tanto (celery-beat, cada 15 minutos, salteando los
festivos que la empresa cargo en su calendario). El motor decide todo lo
demas, porque es quien tiene la credencial del ISP y la puerta comun de avisos:

  1. CUANDO: horario de COBRANZA de la empresa (aviso_de_suspension en la
     config: lunes a viernes 7-19, sabado 8-15, nunca domingo ni festivo del
     pais -- Ley 2300 de 2023 en Colombia). Se vuelve a mirar ANTES DE CADA
     ENVIO, no solo al empezar: un lote lento que arranca a las 18:56 no
     cobra a las 19:05. Y el lote entero tiene un tope de tiempo.
  2. CUANTOS: 'lote' por pedido y 'maximo_por_dia' en total. El limite de
     Meta es de personas nuevas por dia para toda la empresa.
  3. A QUIEN: los suspendidos del padron son CANDIDATOS -- el padron tiene
     horas. A cada uno se le vuelve a leer la ficha EN VIVO: si ya no esta
     suspendido (pago, promesa con reactivacion), no se le escribe.
  4. CUANTO DEBE: herramientas/cuenta.py, la misma cuenta que da el agente
     en el chat: la suma de sus facturas pendientes, NO el 'saldo' de la
     ficha (que no es lo que debe: medido el 07/11/2026). Si esa cuenta no
     se puede afirmar -- el ISP no filtro, hay saldo arrastrado entre varias
     facturas, falta un monto --, NO SALE: un recordatorio con una cifra
     equivocada es peor que ninguno.
  5. CADA CUANTO: nunca dos veces al mismo servicio NI AL MISMO NUMERO en
     menos de 'cada_dias' (7 como minimo), y como mucho 'maximo_avisos' por la
     misma deuda. La deuda se identifica por el vencimiento de su factura
     pendiente mas antigua: cuando paga y vuelve a deber, es otra deuda y la
     cuenta empieza de nuevo. Una mora de mas de 'max_dias_en_mora' no se
     recuerda: lo mas probable es que ese cliente ya se fue.
  6. A QUE NUMERO: el movil de la FICHA del ISP, nunca uno que solo aparece
     en una conversacion -- el mensaje lleva la deuda. Con varios moviles,
     gana el que ya le escribio a la empresa (destino.py). Y UN NUMERO QUE YA
     RECIBIO LA DEUDA DE OTRO SERVICIO NO SE USA (revision independiente,
     01/12/2026): el telefono de la oficina o de un vendedor escrito en
     muchas fichas recibiria la deuda de cada una, y un titular con dos
     servicios que comparten cuenta leeria dos veces el mismo total.
  7. SI SALE: la puerta comun (avisos.avisar -> mensajes_automaticos.enviar):
     baja (Ley 1581), modo prueba, plantilla aprobada y UNA vez por clave.

LA CLAVE: 'suspension:<servicio>:<deuda>:<n>:<numero>'. Dos pedidos que se
pisan calculan la misma clave y la base deja pasar uno solo. <numero> es un
resumen (sha256, 16 hex) del movil elegido, no el movil: alcanza para saber
que dos recordatorios fueron al mismo telefono sin escribir el telefono en
una clave que se lee en cada lote.

LO QUE YA SE MIRO HOY NO SE VUELVE A MIRAR
------------------------------------------
Cada revision cuesta tres lecturas al ISP (ficha, ficha de la cuenta,
facturas). Un servicio que hoy no corresponde (mora vieja, sin deuda, de baja)
se anota en memoria hasta que cambie el dia, y el proximo lote sigue con el
siguiente. Sin eso, los primeros de la lista se releerian cada vez y los
ultimos no llegarian nunca. Tambien se anota el que hizo fallar al ISP: si
su falla es suya y no del ISP, no traba la cola para todos los demas. La
memoria es del proceso: un reinicio solo hace que se relean, no que se
repita un envio -- eso lo cuida la base.

Nada de esto escribe en el ISP ni reactiva un servicio.
================================================================================
"""

from __future__ import annotations

import hashlib
import threading
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from zoneinfo import ZoneInfo

from nucleo.seguimiento import destino as destinos
from nucleo.seguimiento import festivos
from nucleo.seguimiento.avisos import partes_del_nombre, servicios_sin_titular

EVENTO = "suspension"

#: Cuantos servicios se revisan por cada envio posible del lote. Revisar cuesta
#: lecturas al ISP.
REVISION_POR_ENVIO = 3

#: Cuanto puede durar un lote. El CRM espera 170 s; el motor corre con hilos
#: (gthread), y ahi el --timeout de gunicorn NO corta un pedido largo: el
#: tope tiene que ponerlo el lote mismo (revision independiente, 01/12/2026).
SEGUNDOS_MAXIMOS_DEL_LOTE = 120

#: Motivos que dicen que el problema es de AFUERA y momentaneo: se corta el lote
#: y se vuelve mas tarde.
CORTAN_EL_LOTE = {"isp_no_contesta": 15 * 60, "meta_no_contesta": 5 * 60}

#: Lo que contesta cuenta.estado_de_cuenta cuando NO es la cuenta del cliente
#: sino el ISP (o la config) que no contesto: no dice nada de este cliente.
CUENTA_SIN_RESPUESTA = frozenset({"no se pudo consultar al cliente",
                                  "no se pudieron consultar las facturas",
                                  "no se pudo leer la configuracion"})


def resumen_del_numero(numero: str) -> str:
    return hashlib.sha256(str(numero).encode()).hexdigest()[:16]


def clave(servicio: str, deuda: str, n: int, numero: str) -> str:
    return f"{EVENTO}:{servicio}:{deuda}:{n}:{resumen_del_numero(numero)}"


def segundos_hasta_poder(cfg, zona: str, ahora: datetime) -> int:
    """0 si 'ahora' cae en el horario de cobranza; si no, cuanto falta.
    Saltea domingos y los festivos del pais ('festivos_pais')."""
    local = ahora.astimezone(ZoneInfo(zona))

    def tramo(dia: date):
        if festivos.es_festivo(getattr(cfg, "festivos_pais", ""), dia):
            return None
        wd = dia.weekday()
        if wd <= 4:
            return cfg.horario_semana
        if wd == 5:
            return cfg.horario_sabado
        return None

    for i in range(15):
        dia = local.date() + timedelta(days=i)
        t = tramo(dia)
        if t is None:
            continue
        abre = datetime(dia.year, dia.month, dia.day, t.desde, tzinfo=local.tzinfo)
        cierra = (datetime(dia.year, dia.month, dia.day, tzinfo=local.tzinfo)
                  + timedelta(hours=t.hasta))
        if i == 0 and abre <= local < cierra:
            return 0
        if abre > local:
            return int((abre - local).total_seconds())
    return 24 * 3600


def monto_en_texto(monto) -> str | None:
    """'85000.00' -> '$ 85.000'; '85000.5' -> '$ 85.000,50'. None si no es un monto."""
    try:
        n = Decimal(str(monto))
    except (InvalidOperation, ValueError):
        return None
    if not n.is_finite() or n <= 0:
        return None
    n = n.quantize(Decimal("0.01"))
    entero, centavos = divmod(n, 1)
    miles = f"{int(entero):,}".replace(",", ".")
    if centavos:
        return f"$ {miles},{int(centavos * 100):02d}"
    return f"$ {miles}"


def herramienta_de_cuenta(config):
    """La herramienta interna que calcula el estado de cuenta, o None."""
    return next((h for h in config.herramientas
                 if getattr(h, "calcula_estado_de_cuenta", False)), None)


def no_listo(config, tenant: str, listo) -> str | None:
    """
    Por que el recordatorio no podria salir, ANTES de leer el ISP. 'listo' es
    mensajes_automaticos.listo (apagado, canal, plantilla aprobada); lo demas
    es propio de este aviso.
    """
    motivo = listo(config, tenant, EVENTO)
    if motivo:
        return motivo
    if not config.aviso_de_suspension.estados:
        return "sin_estados"
    if herramienta_de_cuenta(config) is None:
        return "sin_estado_de_cuenta"
    if not str(getattr(config.autenticacion, "indicativo_pais", "") or "").strip():
        return "sin_indicativo"
    return None


def reciente(previos: list[dict] | None, ahora: datetime, cada_dias: int) -> bool:
    """Si alguno de estos recordatorios salio hace menos de 'cada_dias'."""
    limite = ahora - timedelta(days=cada_dias)
    return any(p["creado_en"] > limite for p in (previos or []))


def numero_siguiente(previos: list[dict] | None, deuda: str, maximo: int) -> int | None:
    """El <n> del proximo recordatorio por esta deuda, o None si ya se llego al tope."""
    hechos = sum(1 for p in (previos or []) if p["deuda"] == deuda)
    return hechos + 1 if hechos < maximo else None


def por_numero(previos: dict[str, list[dict]]) -> dict[str, list[dict]]:
    """{resumen del numero: [{servicio, creado_en}]} desde los previos por servicio."""
    salida: dict[str, list[dict]] = {}
    for servicio, filas in (previos or {}).items():
        for p in filas:
            if p.get("numero"):
                salida.setdefault(p["numero"], []).append(
                    {"servicio": servicio, "creado_en": p["creado_en"]})
    return salida


# --- lo que ya se miro hoy, por empresa ------------------------------------
_MEMO: dict[str, tuple[date, dict[str, str]]] = {}
_CANDADO = threading.Lock()


def memo_del_dia(tenant: str, hoy: date) -> dict[str, str]:
    """{servicio: motivo} de lo revisado hoy en este proceso. Se vacia al cambiar el dia."""
    with _CANDADO:
        dia, memo = _MEMO.get(tenant, (None, None))
        if dia != hoy or memo is None:
            memo = {}
            _MEMO[tenant] = (hoy, memo)
        return memo


def revisar(config, servicio: str, hoy: date, ahora: datetime, *, ficha_de, cuenta_de,
            ya_escribio, previos, numeros: dict[str, list[dict]]) -> dict:
    """
    Si a este servicio le corresponde un recordatorio ahora. Devuelve
    {'motivo'} si no, o {'clave', 'numero', 'contexto'} si si.
    ficha_de(servicio) -> {nombre, telefono, estado} | None (puede lanzar);
    cuenta_de(servicio) -> lo que devuelve cuenta.estado_de_cuenta;
    ya_escribio(numero) -> bool; numeros = por_numero(previos de todos).
    """
    c = config.aviso_de_suspension
    if servicio in servicios_sin_titular(config):
        return {"motivo": "servicio_sin_titular"}
    try:
        ficha = ficha_de(servicio)
    except Exception:                                           # noqa: BLE001
        return {"motivo": "isp_no_contesta"}
    if not ficha:
        return {"motivo": "no_existe"}
    estados = {str(e).strip().lower() for e in c.estados}
    if str(ficha.get("estado") or "").strip().lower() not in estados:
        return {"motivo": "ya_no_suspendido"}

    try:
        cuenta = cuenta_de(servicio) or {}
    except Exception:                                           # noqa: BLE001
        return {"motivo": "isp_no_contesta"}
    if not cuenta.get("disponible"):
        if cuenta.get("motivo") in CUENTA_SIN_RESPUESTA:
            return {"motivo": "isp_no_contesta"}
        return {"motivo": "cuenta_no_disponible"}
    if not cuenta.get("facturas_pendientes"):
        return {"motivo": "sin_deuda"}
    if cuenta.get("completo") is False:
        return {"motivo": "cuenta_incompleta"}
    total = monto_en_texto(cuenta.get("monto_pendiente"))
    if total is None:
        return {"motivo": "cuenta_no_disponible"}
    try:
        vence = date.fromisoformat(str(cuenta.get("vencimiento_mas_antiguo") or ""))
    except ValueError:
        return {"motivo": "sin_vencimiento"}
    if (hoy - vence).days > c.max_dias_en_mora:
        return {"motivo": "mora_vieja"}

    deuda = vence.isoformat()
    n = numero_siguiente(previos, deuda, c.maximo_avisos)
    if n is None:
        return {"motivo": "tope_de_avisos"}

    #  El numero se elige ACA y no dentro de la puerta comun: hace falta
    #  saberlo antes para no escribirle dos veces en la semana, ni la deuda
    #  de otro servicio. Solo la ficha del ISP: ninguna conversacion.
    numero, por_que = destinos.elegir(config, conversacion=None,
                                      telefono_crudo=ficha.get("telefono"),
                                      ya_escribio=ya_escribio)
    if not numero:
        return {"motivo": por_que}
    usado = numeros.get(resumen_del_numero(numero)) or []
    if any(u["servicio"] != str(servicio) for u in usado):
        return {"motivo": "numero_de_otro_servicio"}
    if reciente(usado, ahora, c.cada_dias):
        return {"motivo": "numero_reciente"}

    contexto = {"servicio": str(servicio), "total": total,
                **partes_del_nombre(ficha.get("nombre"))}
    if cuenta.get("link_de_pago"):
        contexto["enlace_pago"] = cuenta["link_de_pago"]
    return {"clave": clave(servicio, deuda, n, numero), "numero": numero, "contexto": contexto}


def _ahora_utc() -> datetime:
    return datetime.now(timezone.utc)


def lote(config, ahora: datetime, *, candidatos: list[str], previos: dict[str, list[dict]],
         enviados_hoy: int, memo: dict[str, str], ficha_de, cuenta_de, ya_escribio,
         avisar_uno, reloj=_ahora_utc) -> dict:
    """
    Un lote de recordatorios. Las lecturas y el envio se inyectan:
    avisar_uno(clave, numero, contexto, ahora) -> lo que contesta avisos.avisar.
    reloj() es la hora de cada paso: el horario se mira antes de cada envio.

    {'enviados', 'revisados', 'motivos', 'quedan'[, 'motivo', 'reintentar_en']}.
    """
    c = config.aviso_de_suspension
    zona = config.identidad.zona_horaria
    base = {"enviados": 0, "revisados": 0, "motivos": {}, "quedan": False}
    espera = segundos_hasta_poder(c, zona, ahora)
    if espera:
        return {**base, "quedan": True, "motivo": "todavia_no", "reintentar_en": espera}
    cupo = min(c.lote, c.maximo_por_dia - enviados_hoy)
    if cupo <= 0:
        return {**base, "quedan": True, "motivo": "techo_del_dia"}
    hoy = ahora.astimezone(ZoneInfo(zona)).date()
    numeros = por_numero(previos)

    enviados, revisados, motivos = 0, 0, {}

    def cortar(motivo=None, reintentar_en=None):
        salida = {"enviados": enviados, "revisados": revisados, "motivos": motivos, "quedan": True}
        if motivo:
            salida.update(motivo=motivo, reintentar_en=reintentar_en)
        return salida

    for servicio in candidatos:
        if servicio in memo or reciente(previos.get(servicio), ahora, c.cada_dias):
            continue
        if enviados >= cupo or revisados >= c.lote * REVISION_POR_ENVIO:
            return cortar()
        momento = reloj()
        if (momento - ahora).total_seconds() > SEGUNDOS_MAXIMOS_DEL_LOTE:
            return cortar("tiempo_del_lote")
        espera = segundos_hasta_poder(c, zona, momento)
        if espera:
            return cortar("todavia_no", espera)
        revisados += 1
        r = revisar(config, servicio, hoy, momento, ficha_de=ficha_de, cuenta_de=cuenta_de,
                    ya_escribio=ya_escribio, previos=previos.get(servicio), numeros=numeros)
        if "clave" in r:
            numero = r["numero"]
            r = avisar_uno(r["clave"], numero, r["contexto"], reloj()) or {}
            if r.get("enviado"):
                enviados += 1
                memo[servicio] = "enviado"
                #  Dentro del mismo lote tambien: el siguiente servicio con
                #  este numero ya no lo usa.
                numeros.setdefault(resumen_del_numero(numero), []).append(
                    {"servicio": str(servicio), "creado_en": momento})
                continue
        motivo = str(r.get("motivo") or "desconocido")
        motivos[motivo] = motivos.get(motivo, 0) + 1
        if motivo == "todavia_no":
            #  El horario general de avisos es mas corto que el de cobranza:
            #  espera el lote entero, y este servicio sigue pendiente.
            return cortar("todavia_no", r.get("reintentar_en"))
        #  Se anota TAMBIEN el que hizo fallar al ISP o a Meta: si la falla es
        #  suya, no traba la cola de todos los demas cada 15 minutos.
        memo[servicio] = motivo
        if motivo in CORTAN_EL_LOTE:
            return cortar(motivo, CORTAN_EL_LOTE[motivo])
    return {"enviados": enviados, "revisados": revisados, "motivos": motivos, "quedan": False}
