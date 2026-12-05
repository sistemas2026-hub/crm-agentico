# -*- coding: utf-8 -*-
"""
Cada aviso por plantilla, una sola vez por (evento, motivo)  --  28/10/2026.
Ver supabase/202610290900_mensajes_automaticos.sql.
"""

from __future__ import annotations

from nucleo.persistencia.db import sesion


def reservar(tenant: str, evento: str, clave: str, plantilla: str) -> str | None:
    """El id de la reserva, o None si ese motivo ya disparo este aviso."""
    with sesion(tenant) as (cur, org):
        cur.execute(
            """insert into asistente.mensajes_automaticos (organization_id, evento, clave, plantilla)
               values (%s, %s, %s, %s)
               on conflict (organization_id, evento, clave) do nothing
               returning id""",
            (org, evento, clave, plantilla))
        fila = cur.fetchone()
        return str(fila["id"]) if fila else None


def marcar(tenant: str, reserva_id: str, estado: str, wamid: str | None = None) -> None:
    """'enviado' (con el wamid) o 'fallido'. Solo desde 'reservado'."""
    with sesion(tenant) as (cur, org):
        cur.execute(
            """update asistente.mensajes_automaticos
                  set estado = %s, wamid = %s,
                      enviado_en = case when %s::text = 'enviado' then now() else enviado_en end
                where organization_id = %s and id = %s and estado = 'reservado'""",
            (estado, wamid, estado, org, reserva_id))


def ya_escribio(tenant: str, numero: str) -> bool:
    """Si este numero tiene alguna conversacion de WhatsApp con la empresa.
    Desempata a quien escribirle cuando el ISP guarda varios moviles."""
    with sesion(tenant) as (cur, org):
        cur.execute(
            """select 1 from asistente.conversations
                where organization_id = %s and canal = 'whatsapp' and usuario_externo = %s
                limit 1""", (org, numero))
        return cur.fetchone() is not None


def ultimo_mensaje_del_cliente(tenant: str, numero: str):
    """Cuando escribio por ultima vez este numero por WhatsApp, o None.

    Es lo que abre la ventana de 24 h (whatsapp.estado_de_ventana): solo los
    mensajes DEL CLIENTE, nunca una respuesta nuestra ni una plantilla. Se
    compara con el numero tal como llega y solo con sus digitos: el aviso lo
    toma de la ficha del ISP, y WhatsApp lo guarda sin '+' ni espacios.
    """
    digitos = "".join(ch for ch in str(numero or "") if ch.isdigit())
    with sesion(tenant) as (cur, org):
        cur.execute(
            """select max(m.creado_en) as ultimo
                 from asistente.messages m
                 join asistente.conversations c
                   on c.id = m.conversation_id and c.organization_id = m.organization_id
                where c.organization_id = %s and c.canal = 'whatsapp'
                  and c.usuario_externo in (%s, %s)
                  and m.rol = 'user'""", (org, str(numero or ""), digitos))
        fila = cur.fetchone()
        return (fila or {}).get("ultimo") if fila else None


def caidas_avisadas(tenant: str, servicios: list[str], dias: int) -> dict[str, str]:
    """
    {servicio: hora en que cayo} de los servicios a los que el aviso de caida
    SALIO de verdad (estado 'enviado') en los ultimos 'dias' -- la ultima
    caida avisada de cada uno. Lo lee de la clave 'caida:<servicio>:<hora>'
    (nucleo/seguimiento/aviso_de_caida.clave): el "ya volvio" se le manda a
    quien recibio el "se cayo", no a una lista que alguien mande (30/10/2026).
    """
    if not servicios:
        return {}
    with sesion(tenant) as (cur, org):
        cur.execute(
            """select clave from asistente.mensajes_automaticos
                where organization_id = %s and evento = 'caida_masiva' and estado = 'enviado'
                  and creado_en >= now() - make_interval(days => %s::int)
                  and split_part(clave, ':', 2) = any(%s::text[])
                order by creado_en""", (org, int(dias), list(servicios)))
        salida: dict[str, str] = {}
        for fila in cur.fetchall():
            _, servicio, cayo = str(fila["clave"]).split(":", 2)
            salida[servicio] = cayo
        return salida


def avisos_de_suspension(tenant: str, dias: int) -> dict[str, list[dict]]:
    """
    {servicio: [{deuda, numero, creado_en}]} de los recordatorios a suspendidos
    de los ultimos 'dias', EN CUALQUIER ESTADO: uno reservado sin confirmar o
    uno que Meta rechazo tambien cuentan como intento, para no insistir mas de
    lo que la empresa permite (aviso_de_suspension.py, 01/12/2026). Lo lee de
    la clave 'suspension:<servicio>:<deuda>:<n>:<resumen del numero>'.
    """
    with sesion(tenant) as (cur, org):
        cur.execute(
            """select clave, creado_en from asistente.mensajes_automaticos
                where organization_id = %s and evento = 'suspension'
                  and creado_en >= now() - make_interval(days => %s::int)
                order by creado_en""", (org, int(dias)))
        salida: dict[str, list[dict]] = {}
        for fila in cur.fetchall():
            partes = str(fila["clave"]).split(":")
            if len(partes) != 5:
                continue
            salida.setdefault(partes[1], []).append(
                {"deuda": partes[2], "numero": partes[4], "creado_en": fila["creado_en"]})
        return salida


def cuantos_desde(tenant: str, evento: str, desde) -> int:
    """Cuantos avisos de 'evento' se reservaron desde 'desde' (un datetime con
    zona). Para el techo diario del recordatorio a suspendidos."""
    with sesion(tenant) as (cur, org):
        cur.execute(
            """select count(*) as n from asistente.mensajes_automaticos
                where organization_id = %s and evento = %s and creado_en >= %s""",
            (org, evento, desde))
        fila = cur.fetchone()
        return int(fila["n"] if fila else 0)
