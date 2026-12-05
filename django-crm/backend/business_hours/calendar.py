"""Business-hours forward walker.

Walks forward from ``start_dt`` adding ``hours`` of working time, skipping
non-working windows and holidays as configured on a ``BusinessCalendar``.

Falls back to 24/7 wall-clock arithmetic when no calendar is supplied so the
helper is backward compatible with code that hasn't been migrated yet.
"""

from __future__ import annotations

import contextvars
from datetime import datetime, time, timedelta
from typing import Optional
from zoneinfo import ZoneInfo

# Hard cap on how many calendar days the walker is allowed to traverse before
# giving up. 5 years is more than enough for any realistic SLA target while
# still keeping pathological inputs (e.g. a calendar with every weekday closed
# but a pruned-fallback bug) from looping forever.
_MAX_DAYS = 366 * 5

_UTC = ZoneInfo("UTC")


def _resolve_tz(name: str) -> ZoneInfo:
    try:
        return ZoneInfo(name)
    except Exception:
        return _UTC


def _next_midnight(tz: ZoneInfo, current_local: datetime) -> datetime:
    """Return next-day local midnight in ``tz``, DST-safe."""
    next_date = current_local.date() + timedelta(days=1)
    return datetime.combine(next_date, time(0, 0), tzinfo=tz)


def _has_any_open_window(windows) -> bool:
    return any(o is not None and c is not None and c > o for (o, c) in windows)


def add_business_hours(start_dt: datetime, hours: float, calendar) -> datetime:
    """Return the datetime ``hours`` working hours after ``start_dt``.

    ``calendar`` is a ``BusinessCalendar`` instance, or ``None`` to fall back
    to 24/7 wall-clock arithmetic. Holidays attached to the calendar are
    skipped (full days off, in the calendar's timezone). The result preserves
    the input timezone. A UTC ``start_dt`` returns a UTC-aware datetime even
    if the calendar lives in another zone.
    """
    if hours is None:
        return start_dt
    if start_dt is None:
        return None

    if start_dt.tzinfo is None:
        start_dt = start_dt.replace(tzinfo=_UTC)

    if calendar is None or hours <= 0:
        return start_dt + timedelta(hours=float(hours or 0))

    windows = calendar.windows_by_weekday()
    if not _has_any_open_window(windows):
        return start_dt + timedelta(hours=float(hours))

    tz = _resolve_tz(calendar.timezone or "UTC")
    # .all(), no .values_list(): values_list arma una consulta nueva y se salta
    # el prefetch_related("holidays") de get_default_calendar. Medido el
    # 29/10/2026: el resumen de escalamiento hacia 2 consultas POR CASO de los
    # ultimos 30 dias (408 con 200 casos), y Configuracion esperaba por eso.
    # Sin prefetch, .all() consulta igual que antes.
    holidays = {h.date for h in calendar.holidays.all()}

    cur = start_dt.astimezone(tz)
    remaining = timedelta(hours=float(hours))
    out_tz = start_dt.tzinfo

    for _ in range(_MAX_DAYS):
        weekday = cur.weekday()  # 0=Mon..6=Sun
        open_t, close_t = windows[weekday]
        date_local = cur.date()

        is_closed = (
            open_t is None
            or close_t is None
            or close_t <= open_t
            or date_local in holidays
        )
        if is_closed:
            cur = _next_midnight(tz, cur)
            continue

        day_open = datetime.combine(date_local, open_t, tzinfo=tz)
        day_close = datetime.combine(date_local, close_t, tzinfo=tz)

        if cur >= day_close:
            cur = _next_midnight(tz, cur)
            continue
        if cur < day_open:
            cur = day_open

        available = day_close - cur
        if remaining <= available:
            return (cur + remaining).astimezone(out_tz)
        remaining -= available
        cur = _next_midnight(tz, cur)

    # Defensive: if we somehow exhausted the day cap (calendar with every day
    # closed, slipping past _has_any_open_window), return what we've got
    # rather than spinning forever.
    return cur.astimezone(out_tz)


#  UN CALENDARIO POR PETICION, NO UNO POR CASO (30/11/2026).
#
#  Cada caso y cada orden calcula su plazo, y cada calculo pedia el calendario
#  de la empresa: dos consultas (el calendario y sus feriados) POR FILA.
#  Medido sobre la copia de produccion: /campo/dia-publicado/ hacia 1.155
#  consultas, 764 de ellas este mismo calendario; /campo/material-del-dia/
#  1.374 y /campo/cuadrillas/reparto/ 877. Programacion y Despacho tardaban
#  1,3 a 2,3 s en aparecer, y el usuario lo noto: «cada vez que uno sale y
#  vuelve a entrar demora en aparecer».
#
#  Vive LO QUE DURA UNA PETICION y nada mas (`CalendarioPorPedido`, en
#  MIDDLEWARE). No es un cache con vencimiento: no hay un calendario viejo
#  que pueda sobrevivir a la peticion, ni otro proceso que tenga una copia
#  distinta. Fuera de una peticion -- Celery, un comando, una prueba que
#  llama a la funcion directo -- no hay memoria y se consulta como siempre.
#  Si la misma peticion cambia el calendario o un feriado, las senales de
#  `apps.py` la vacian.
_del_pedido: contextvars.ContextVar = contextvars.ContextVar(
    "calendarios_del_pedido", default=None)


def get_default_calendar(org_id) -> Optional["BusinessCalendar"]:  # noqa: F821
    """Return the org's default BusinessCalendar with holidays prefetched.

    Returns ``None`` if the org has no calendar yet (helper falls back to
    24/7 wall-clock, matching pre-feature behavior). Within a request the
    answer is read once per org (see ``_del_pedido``).
    """
    from business_hours.models import BusinessCalendar

    memoria = _del_pedido.get()
    clave = str(org_id)
    if memoria is not None and clave in memoria:
        return memoria[clave]
    calendario = (
        BusinessCalendar.objects.filter(org_id=org_id, is_default=True)
        .prefetch_related("holidays")
        .first()
    )
    if memoria is not None:
        memoria[clave] = calendario
    return calendario


def olvidar_calendarios(**_kwargs) -> None:
    """Vacia lo leido en esta peticion. Receptor de las senales de apps.py."""
    memoria = _del_pedido.get()
    if memoria is not None:
        memoria.clear()


class CalendarioPorPedido:
    """Middleware: abre la memoria del calendario al empezar la peticion y la
    descarta al terminar, salga como salga."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        ficha = _del_pedido.set({})
        try:
            return self.get_response(request)
        finally:
            _del_pedido.reset(ficha)
