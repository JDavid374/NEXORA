"""Expansor determinista de recurrencias (RRULE + excepciones) y proyeccion de clases activas.

Operacion 100% pura en dominio (stdlib `datetime` y `zoneinfo`), sin dependencias externas.
"""

from __future__ import annotations

import calendar as py_calendar
import re
from collections.abc import Sequence
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from nexora.domain.entities.calendar import CalendarOccurrence, EventoCalendario
from nexora.domain.entities.schedule import CandidateGroup, GroupOverride
from nexora.domain.enums.domain_enums import CalendarEventType
from nexora.domain.exceptions.errors import DomainValidationError

_BYDAY_TO_ISOWEEKDAY = {
    "MO": 1,
    "TU": 2,
    "WE": 3,
    "TH": 4,
    "FR": 5,
    "SA": 6,
    "SU": 7,
}
_SUPPORTED_FREQS = frozenset({"DAILY", "WEEKLY", "MONTHLY", "YEARLY"})
_SUPPORTED_RRULE_KEYS = frozenset(
    {"FREQ", "INTERVAL", "COUNT", "UNTIL", "BYDAY", "BYMONTHDAY", "BYMONTH", "WKST"}
)
_BYDAY_TOKEN_RE = re.compile(r"^([+-]?\d+)?(MO|TU|WE|TH|FR|SA|SU)$")

DEFAULT_EVENT_COLORS: dict[CalendarEventType, str] = {
    CalendarEventType.CLASE: "#2563EB",
    CalendarEventType.SESION_TRABAJO: "#7C3AED",
    CalendarEventType.ENTREGA: "#DC2626",
    CalendarEventType.PERSONAL: "#0E7490",
    CalendarEventType.ICS_IMPORTADO: "#D97706",
    CalendarEventType.EXTERNO_SYNC: "#475569",
}


def ensure_utc(dt: datetime) -> datetime:
    """Normaliza un datetime a UTC aware."""
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def parse_rrule(rrule_str: str) -> dict[str, str]:
    """Parsea y valida sintacticamente una cadena RFC 5545 RRULE a diccionario normalizado."""
    cleaned = rrule_str.strip()
    if cleaned.upper().startswith("RRULE:"):
        cleaned = cleaned[6:].strip()
    if not cleaned:
        raise DomainValidationError("La regla RRULE no puede estar vacía.")
    parts: dict[str, str] = {}
    for token in cleaned.split(";"):
        token = token.strip()
        if not token:
            continue
        if "=" not in token:
            raise DomainValidationError(f"Cláusula RRULE malformada (falta '='): {token!r}")
        k, v = token.split("=", 1)
        ku = k.strip().upper()
        vu = v.strip().upper()
        if not ku or not vu:
            raise DomainValidationError(f"Cláusula RRULE vacía o incompleta: {token!r}")
        if ku in parts:
            raise DomainValidationError(f"Cláusula RRULE duplicada: {ku!r}")
        parts[ku] = vu
    return parts


def _parse_byday_tokens(
    raw_byday: str,
    *,
    allow_ordinals: bool,
) -> list[tuple[int | None, int]]:
    out: list[tuple[int | None, int]] = []
    for tok in raw_byday.split(","):
        clean = tok.strip().upper()
        m = _BYDAY_TOKEN_RE.match(clean)
        if not m:
            raise DomainValidationError(f"Valor BYDAY inválido en RRULE: {tok!r}")
        ord_raw, wd_code = m.group(1), m.group(2)
        ord_val: int | None = None
        if ord_raw is not None:
            if not allow_ordinals:
                raise DomainValidationError(
                    f"BYDAY con prefijo ordinal ({tok!r}) solo es válido en frecuencias MONTHLY o YEARLY."
                )
            ord_val = int(ord_raw)
            if ord_val == 0 or not (-53 <= ord_val <= 53):
                raise DomainValidationError(f"Ordinal BYDAY fuera de rango en RRULE: {tok!r}")
        out.append((ord_val, _BYDAY_TO_ISOWEEKDAY[wd_code]))
    if not out:
        raise DomainValidationError("BYDAY en RRULE no puede estar vacío.")
    return out


def _parse_bymonthday_tokens(raw_bmd: str) -> list[int]:
    out: list[int] = []
    for tok in raw_bmd.split(","):
        clean = tok.strip()
        try:
            val = int(clean)
        except ValueError as exc:
            raise DomainValidationError(f"Valor BYMONTHDAY inválido en RRULE: {tok!r}") from exc
        if val == 0 or not (-31 <= val <= 31):
            raise DomainValidationError(f"BYMONTHDAY fuera de rango (-31..-1, 1..31): {val}")
        out.append(val)
    if not out:
        raise DomainValidationError("BYMONTHDAY en RRULE no puede estar vacío.")
    return out


def _parse_bymonth_tokens(raw_bm: str) -> list[int]:
    out: list[int] = []
    for tok in raw_bm.split(","):
        clean = tok.strip()
        try:
            val = int(clean)
        except ValueError as exc:
            raise DomainValidationError(f"Valor BYMONTH inválido en RRULE: {tok!r}") from exc
        if not (1 <= val <= 12):
            raise DomainValidationError(f"BYMONTH fuera de rango (1..12): {val}")
        if val not in out:
            out.append(val)
    if not out:
        raise DomainValidationError("BYMONTH en RRULE no puede estar vacío.")
    return sorted(out)


def _parse_until_bound(raw_until: str, tz: ZoneInfo) -> tuple[date, datetime | None]:
    """Parsea UNTIL conservando fecha y hora cuando incluye componente horario (A4-06)."""
    raw = raw_until.strip().upper()
    try:
        if len(raw) == 8 and raw.isdigit():
            return date(int(raw[0:4]), int(raw[4:6]), int(raw[6:8])), None
        if "T" in raw:
            base = raw.rstrip("Z")
            dt = datetime.strptime(base, "%Y%m%dT%H%M%S")
            dt_local = (
                dt.replace(tzinfo=UTC).astimezone(tz)
                if raw.endswith("Z")
                else dt.replace(tzinfo=tz)
            )
            return dt_local.date(), dt_local
    except ValueError as exc:
        raise DomainValidationError(f"Valor UNTIL inválido en RRULE: {raw_until!r}") from exc
    raise DomainValidationError(f"Formato UNTIL no soportado en RRULE: {raw_until!r}")


def validate_rrule(rrule_str: str, *, timezone_name: str = "America/Bogota") -> dict[str, str]:
    """Valida todos los componentes de una regla RRULE rechazando reglas no soportadas (A3-07/A4-06)."""
    params = parse_rrule(rrule_str)
    unknown_keys = sorted(set(params) - _SUPPORTED_RRULE_KEYS)
    if unknown_keys:
        raise DomainValidationError(
            f"Cláusula(s) RRULE no soportadas: {', '.join(unknown_keys)}."
        )
    freq = params.get("FREQ", "")
    if freq not in _SUPPORTED_FREQS:
        raise DomainValidationError(
            f"Frecuencia RRULE no soportada: {freq!r} (soportadas: DAILY, WEEKLY, MONTHLY, YEARLY)."
        )
    if "COUNT" in params and "UNTIL" in params:
        raise DomainValidationError("RRULE inválido: COUNT y UNTIL son mutuamente excluyentes (RFC 5545).")
    if "INTERVAL" in params:
        try:
            iv = int(params["INTERVAL"])
        except ValueError as exc:
            raise DomainValidationError(f"INTERVAL inválido en RRULE: {params['INTERVAL']!r}") from exc
        if iv < 1:
            raise DomainValidationError(f"INTERVAL debe ser >= 1 en RRULE: {iv}")
    if "COUNT" in params:
        try:
            cnt = int(params["COUNT"])
        except ValueError as exc:
            raise DomainValidationError(f"COUNT inválido en RRULE: {params['COUNT']!r}") from exc
        if cnt < 1:
            raise DomainValidationError(f"COUNT debe ser >= 1 en RRULE: {cnt}")
    if "UNTIL" in params:
        _parse_until_bound(params["UNTIL"], ZoneInfo(timezone_name))
    if "WKST" in params and params["WKST"] not in _BYDAY_TO_ISOWEEKDAY:
        raise DomainValidationError(f"WKST inválido en RRULE: {params['WKST']!r}")
    if "BYMONTH" in params:
        _parse_bymonth_tokens(params["BYMONTH"])
    if "BYDAY" in params:
        _parse_byday_tokens(params["BYDAY"], allow_ordinals=freq in {"MONTHLY", "YEARLY"})
    if "BYMONTHDAY" in params:
        if freq == "WEEKLY":
            raise DomainValidationError(
                "BYMONTHDAY no es válido cuando FREQ=WEEKLY (RFC 5545 sección 3.3.10)."
            )
        _parse_bymonthday_tokens(params["BYMONTHDAY"])
    return params


def _month_dates_for_byday(
    year: int,
    month: int,
    byday_specs: Sequence[tuple[int | None, int]],
) -> list[date]:
    """Resuelve todas las fechas en (year, month) que coinciden con BYDAY (con o sin ordinal)."""
    last_day = py_calendar.monthrange(year, month)[1]
    by_wd: dict[int, list[date]] = {wd: [] for wd in range(1, 8)}
    for day_num in range(1, last_day + 1):
        d = date(year, month, day_num)
        by_wd[d.isoweekday()].append(d)

    matched: set[date] = set()
    for ord_val, iso_wd in byday_specs:
        wds = by_wd[iso_wd]
        if ord_val is None:
            matched.update(wds)
        elif ord_val > 0 and ord_val <= len(wds):
            matched.add(wds[ord_val - 1])
        elif ord_val < 0 and abs(ord_val) <= len(wds):
            matched.add(wds[ord_val])
    return sorted(matched)


def _month_dates_for_bymonthday(year: int, month: int, monthdays: Sequence[int]) -> list[date]:
    """Resuelve fechas en (year, month) segun BYMONTHDAY (omitiendo dias inexistentes, RFC 5545)."""
    last_day = py_calendar.monthrange(year, month)[1]
    matched: set[date] = set()
    for md in monthdays:
        if md > 0 and md <= last_day:
            matched.add(date(year, month, md))
        elif md < 0:
            resolved = last_day + 1 + md
            if 1 <= resolved <= last_day:
                matched.add(date(year, month, resolved))
    return sorted(matched)


def _year_dates_for_byday(
    year: int,
    byday_specs: Sequence[tuple[int | None, int]],
) -> list[date]:
    """Resuelve fechas en todo el ano para BYDAY (ordinal anual en FREQ=YEARLY sin BYMONTH, RFC 5545)."""
    by_wd: dict[int, list[date]] = {wd: [] for wd in range(1, 8)}
    cursor = date(year, 1, 1)
    end_y = date(year, 12, 31)
    while cursor <= end_y:
        by_wd[cursor.isoweekday()].append(cursor)
        cursor += timedelta(days=1)

    matched: set[date] = set()
    for ord_val, iso_wd in byday_specs:
        wds = by_wd[iso_wd]
        if ord_val is None:
            matched.update(wds)
        elif ord_val > 0 and ord_val <= len(wds):
            matched.add(wds[ord_val - 1])
        elif ord_val < 0 and abs(ord_val) <= len(wds):
            matched.add(wds[ord_val])
    return sorted(matched)


def _month_candidates(
    year: int,
    month: int,
    *,
    default_day: int,
    byday_specs: Sequence[tuple[int | None, int]],
    bymonthdays: Sequence[int],
) -> list[date]:
    """Combina BYDAY y BYMONTHDAY en (year, month) respetando interseccion RFC 5545 (A4-06)."""
    if byday_specs and bymonthdays:
        bd_set = set(_month_dates_for_byday(year, month, byday_specs))
        bmd_set = set(_month_dates_for_bymonthday(year, month, bymonthdays))
        return sorted(bd_set & bmd_set)
    if byday_specs:
        return _month_dates_for_byday(year, month, byday_specs)
    if bymonthdays:
        return _month_dates_for_bymonthday(year, month, bymonthdays)
    last_day = py_calendar.monthrange(year, month)[1]
    return [date(year, month, default_day)] if default_day <= last_day else []


def _iter_rrule_dates(
    start_date: date,
    rrule_str: str,
    window_start: date,
    window_end: date,
    tz: ZoneInfo,
    *,
    start_time_local: time = time(0, 0),
) -> list[date]:
    """Genera fechas de inicio locales para un RRULE valido dentro de [window_start, window_end] (A3-07/A4-06)."""
    params = validate_rrule(rrule_str, timezone_name=str(tz.key))
    freq = params["FREQ"]
    interval = int(params.get("INTERVAL", "1"))
    max_count = int(params["COUNT"]) if "COUNT" in params else None
    until_date: date | None = None
    until_dt_local: datetime | None = None
    if "UNTIL" in params:
        until_date, until_dt_local = _parse_until_bound(params["UNTIL"], tz)
    effective_end = min(window_end, until_date) if until_date is not None else window_end
    if effective_end < start_date:
        return []

    byday_specs = (
        _parse_byday_tokens(params["BYDAY"], allow_ordinals=freq in {"MONTHLY", "YEARLY"})
        if "BYDAY" in params
        else []
    )
    bymonthdays = (
        _parse_bymonthday_tokens(params["BYMONTHDAY"]) if "BYMONTHDAY" in params else []
    )
    bymonths = _parse_bymonth_tokens(params["BYMONTH"]) if "BYMONTH" in params else []
    allowed_months = set(bymonths) if bymonths else None
    wkst_iso = _BYDAY_TO_ISOWEEKDAY.get(params.get("WKST", "MO"), 1)

    def _exceeds_until(cand: date) -> bool:
        if cand > effective_end:
            return True
        if until_dt_local is not None:
            cand_dt = datetime.combine(cand, start_time_local, tzinfo=tz)
            if cand_dt > until_dt_local:
                return True
        return False

    results: list[date] = []
    emitted_count = 0

    if freq == "DAILY":
        allowed_wds = {wd for _, wd in byday_specs} if byday_specs else None
        cursor = start_date
        if (
            max_count is None
            and allowed_wds is None
            and allowed_months is None
            and not bymonthdays
            and cursor < window_start
        ):
            delta_days = (window_start - cursor).days
            jumps = delta_days // interval
            cursor = cursor + timedelta(days=jumps * interval)
            if cursor < window_start:
                cursor += timedelta(days=interval)
        while cursor <= effective_end:
            if _exceeds_until(cursor):
                break
            month_ok = allowed_months is None or cursor.month in allowed_months
            wd_ok = allowed_wds is None or cursor.isoweekday() in allowed_wds
            bmd_ok = True
            if bymonthdays:
                bmd_ok = cursor in _month_dates_for_bymonthday(
                    cursor.year, cursor.month, bymonthdays
                )
            if month_ok and wd_ok and bmd_ok:
                emitted_count += 1
                if max_count is not None and emitted_count > max_count:
                    break
                if cursor >= window_start:
                    results.append(cursor)
            cursor += timedelta(days=interval)
        return results

    if freq == "WEEKLY":
        target_wds = sorted({wd for _, wd in byday_specs}) if byday_specs else [start_date.isoweekday()]
        # Inicio de semana respetando WKST
        offset_from_wkst = (start_date.isoweekday() - wkst_iso) % 7
        week_start = start_date - timedelta(days=offset_from_wkst)
        # Ordenar dias objetivo en el orden de la semana que comienza en WKST
        ordered_offsets = sorted((wd - wkst_iso) % 7 for wd in target_wds)
        if max_count is None and week_start < window_start - timedelta(days=7):
            delta_weeks = (window_start - week_start).days // 7
            jumps = max(0, (delta_weeks // interval) - 1)
            week_start += timedelta(weeks=jumps * interval)
        while week_start <= effective_end:
            for day_off in ordered_offsets:
                cand = week_start + timedelta(days=day_off)
                if cand < start_date:
                    continue
                if _exceeds_until(cand):
                    return results
                if allowed_months is not None and cand.month not in allowed_months:
                    continue
                emitted_count += 1
                if max_count is not None and emitted_count > max_count:
                    return results
                if cand >= window_start:
                    results.append(cand)
            week_start += timedelta(weeks=interval)
        return results

    if freq == "MONTHLY":
        start_ym = start_date.year * 12 + (start_date.month - 1)
        end_ym = effective_end.year * 12 + (effective_end.month - 1)
        step = 0
        if max_count is None:
            win_ym = window_start.year * 12 + (window_start.month - 1)
            if win_ym > start_ym:
                step = (win_ym - start_ym) // interval
        while True:
            ym = start_ym + step * interval
            step += 1
            if ym > end_ym:
                break
            year = ym // 12
            month = (ym % 12) + 1
            if allowed_months is not None and month not in allowed_months:
                continue
            cands = _month_candidates(
                year,
                month,
                default_day=start_date.day,
                byday_specs=byday_specs,
                bymonthdays=bymonthdays,
            )
            for cand in cands:
                if cand < start_date:
                    continue
                if _exceeds_until(cand):
                    return results
                emitted_count += 1
                if max_count is not None and emitted_count > max_count:
                    return results
                if cand >= window_start:
                    results.append(cand)
        return results

    # YEARLY (RFC 5545 seccion 3.3.10 completo para BYMONTH, BYDAY, BYMONTHDAY y sus combinaciones)
    year_step = 0
    if max_count is None and window_start.year > start_date.year:
        year_step = (window_start.year - start_date.year) // interval
    while True:
        year = start_date.year + year_step * interval
        year_step += 1
        if year > effective_end.year:
            break

        cands_year: list[date] = []
        if bymonths:
            for m in bymonths:
                cands_year.extend(
                    _month_candidates(
                        year,
                        m,
                        default_day=start_date.day,
                        byday_specs=byday_specs,
                        bymonthdays=bymonthdays,
                    )
                )
            cands_year = sorted(set(cands_year))
        elif byday_specs:
            # Sin BYMONTH: BYDAY se expande sobre TODO el ano (ordinales anuales o todos los dias)
            bd_dates = _year_dates_for_byday(year, byday_specs)
            if bymonthdays:
                bmd_all: set[date] = set()
                for m in range(1, 13):
                    bmd_all.update(_month_dates_for_bymonthday(year, m, bymonthdays))
                cands_year = sorted(set(bd_dates) & bmd_all)
            else:
                cands_year = bd_dates
        elif bymonthdays:
            # RFC 5545 seccion 3.3.10 (A5-05): BYMONTHDAY en YEARLY sin BYMONTH expande
            # sobre todos los meses del ano (omitiendo meses donde el dia no existe, ej. 29/31)
            bmd_year: set[date] = set()
            for m in range(1, 13):
                bmd_year.update(_month_dates_for_bymonthday(year, m, bymonthdays))
            cands_year = sorted(bmd_year)
        else:
            last_day = py_calendar.monthrange(year, start_date.month)[1]
            cands_year = (
                [date(year, start_date.month, start_date.day)]
                if start_date.day <= last_day
                else []
            )

        for cand in cands_year:
            if cand < start_date:
                continue
            if _exceeds_until(cand):
                return results
            emitted_count += 1
            if max_count is not None and emitted_count > max_count:
                return results
            if cand >= window_start:
                results.append(cand)
    return results


def _split_occurrence_by_local_day(
    *,
    base_key: str,
    source_event_id: int | None,
    tipo_evento: CalendarEventType,
    titulo: str,
    descripcion: str,
    ubicacion_texto: str,
    start_local: datetime,
    end_local: datetime,
    instance_date: date,
    todo_el_dia: bool,
    bloquea_disponibilidad: bool,
    is_recurring: bool,
    is_rescheduled_exception: bool,
    is_virtual_class: bool,
    referencia_entidad_id: int | None,
    color_hex: str,
    window_start: date,
    window_end: date,
    tz: ZoneInfo,
) -> list[CalendarOccurrence]:
    """Recorta eventos que cruzan medianoche o varios dias en segmentos diarios exactos."""
    if todo_el_dia:
        # En todo_el_dia, end_local suele ser medianoche exclusiva del dia siguiente
        end_date_inclusive = end_local.date()
        if end_local.hour == 0 and end_local.minute == 0 and end_local.second == 0:
            end_date_inclusive = max(start_local.date(), end_local.date() - timedelta(days=1))
        cursor_day = max(start_local.date(), window_start)
        last_day = min(end_date_inclusive, window_end)
        out: list[CalendarOccurrence] = []
        while cursor_day <= last_day:
            seg_start = datetime.combine(cursor_day, time(0, 0), tzinfo=tz)
            seg_end = datetime.combine(cursor_day, time(23, 59), tzinfo=tz)
            out.append(
                CalendarOccurrence(
                    occurrence_key=f"{base_key}:{cursor_day.isoformat()}",
                    source_event_id=source_event_id,
                    tipo_evento=tipo_evento,
                    titulo=titulo,
                    descripcion=descripcion,
                    ubicacion_texto=ubicacion_texto,
                    inicio_local=seg_start,
                    fin_local=seg_end,
                    inicio_utc=seg_start.astimezone(UTC),
                    fin_utc=seg_end.astimezone(UTC),
                    instance_date=instance_date,
                    todo_el_dia=True,
                    bloquea_disponibilidad=bloquea_disponibilidad,
                    is_recurring=is_recurring,
                    is_rescheduled_exception=is_rescheduled_exception,
                    is_virtual_class=is_virtual_class,
                    referencia_entidad_id=referencia_entidad_id,
                    color_hex=color_hex,
                    original_inicio_local=start_local,
                    original_fin_local=end_local,
                    is_continuation_segment=cursor_day > start_local.date(),
                )
            )
            cursor_day += timedelta(days=1)
        return out

    if end_local <= start_local:
        return []

    out_timed: list[CalendarOccurrence] = []
    cursor = start_local
    while cursor < end_local:
        cur_day = cursor.date()
        next_midnight = datetime.combine(cur_day + timedelta(days=1), time(0, 0), tzinfo=tz)
        seg_end = min(end_local, next_midnight)
        if window_start <= cur_day <= window_end and seg_end > cursor:
            out_timed.append(
                CalendarOccurrence(
                    occurrence_key=f"{base_key}:{cur_day.isoformat()}",
                    source_event_id=source_event_id,
                    tipo_evento=tipo_evento,
                    titulo=titulo,
                    descripcion=descripcion,
                    ubicacion_texto=ubicacion_texto,
                    inicio_local=cursor,
                    fin_local=seg_end,
                    inicio_utc=cursor.astimezone(UTC),
                    fin_utc=seg_end.astimezone(UTC),
                    instance_date=instance_date,
                    todo_el_dia=False,
                    bloquea_disponibilidad=bloquea_disponibilidad,
                    is_recurring=is_recurring,
                    is_rescheduled_exception=is_rescheduled_exception,
                    is_virtual_class=is_virtual_class,
                    referencia_entidad_id=referencia_entidad_id,
                    color_hex=color_hex,
                    original_inicio_local=start_local,
                    original_fin_local=end_local,
                    is_continuation_segment=cursor > start_local,
                )
            )
        cursor = seg_end
    return out_timed


def expand_calendar_events(
    events: Sequence[EventoCalendario],
    window_start: date,
    window_end: date,
    *,
    timezone_name: str = "America/Bogota",
) -> list[CalendarOccurrence]:
    """Expande eventos persistidos (unicos, recurrentes con exdates e instancias reprogramadas)."""
    tz = ZoneInfo(timezone_name)

    # Indexar fechas sustituidas por hijos reprogramados (recurrencia_padre_id -> set[date])
    overridden_dates_by_parent: dict[int, set[date]] = {}
    for ev in events:
        if ev.recurrencia_padre_id is not None and ev.recurrence_instance_date is not None:
            overridden_dates_by_parent.setdefault(ev.recurrencia_padre_id, set()).add(
                ev.recurrence_instance_date
            )

    occurrences: list[CalendarOccurrence] = []

    for ev in events:
        # Las marcas de cancelacion pura de clase (bloquea=False + descripcion='__class_cancel__')
        # no se muestran como evento visible; solo cancelan la proyeccion virtual de clase.
        if (
            ev.tipo_evento == CalendarEventType.CLASE
            and not ev.bloquea_disponibilidad
            and ev.descripcion == "__class_cancel__"
        ):
            continue

        start_local = ensure_utc(ev.inicio_utc).astimezone(tz)
        end_local = ensure_utc(ev.fin_utc).astimezone(tz)
        duration = end_local - start_local
        color_hex = ev.color_hex or DEFAULT_EVENT_COLORS.get(ev.tipo_evento, "#2563EB")

        if ev.recurrencia_rrule and ev.recurrencia_padre_id is None:
            excluded = set(ev.exdates)
            if ev.id is not None:
                excluded.update(overridden_dates_by_parent.get(ev.id, set()))

            # Expandir ligeramente hacia atras si el evento dura varios dias y cruza hacia window_start
            duration_days = max(0, (end_local.date() - start_local.date()).days)
            search_start = window_start - timedelta(days=duration_days)
            inst_dates = _iter_rrule_dates(
                start_local.date(),
                ev.recurrencia_rrule,
                search_start,
                window_end,
                tz,
                start_time_local=start_local.timetz().replace(tzinfo=None),
            )
            for inst_d in inst_dates:
                if inst_d in excluded:
                    continue
                inst_start = datetime.combine(inst_d, start_local.timetz().replace(tzinfo=None), tzinfo=tz)
                inst_end = inst_start + duration
                occurrences.extend(
                    _split_occurrence_by_local_day(
                        base_key=f"ev:{ev.id}:{inst_d.isoformat()}",
                        source_event_id=ev.id,
                        tipo_evento=ev.tipo_evento,
                        titulo=ev.titulo,
                        descripcion=ev.descripcion,
                        ubicacion_texto=ev.ubicacion_texto,
                        start_local=inst_start,
                        end_local=inst_end,
                        instance_date=inst_d,
                        todo_el_dia=ev.todo_el_dia,
                        bloquea_disponibilidad=ev.bloquea_disponibilidad,
                        is_recurring=True,
                        is_rescheduled_exception=False,
                        is_virtual_class=False,
                        referencia_entidad_id=ev.referencia_entidad_id,
                        color_hex=color_hex,
                        window_start=window_start,
                        window_end=window_end,
                        tz=tz,
                    )
                )
        else:
            is_resched = ev.recurrencia_padre_id is not None or ev.recurrence_instance_date is not None
            inst_d = ev.recurrence_instance_date or start_local.date()
            occurrences.extend(
                _split_occurrence_by_local_day(
                    base_key=f"ev:{ev.id}:{start_local.isoformat()}",
                    source_event_id=ev.id,
                    tipo_evento=ev.tipo_evento,
                    titulo=ev.titulo,
                    descripcion=ev.descripcion,
                    ubicacion_texto=ev.ubicacion_texto,
                    start_local=start_local,
                    end_local=end_local,
                    instance_date=inst_d,
                    todo_el_dia=ev.todo_el_dia,
                    bloquea_disponibilidad=ev.bloquea_disponibilidad,
                    is_recurring=False,
                    is_rescheduled_exception=is_resched,
                    is_virtual_class=False,
                    referencia_entidad_id=ev.referencia_entidad_id,
                    color_hex=color_hex,
                    window_start=window_start,
                    window_end=window_end,
                    tz=tz,
                )
            )

    occurrences.sort(key=lambda o: (o.inicio_local, o.fin_local, o.titulo))
    return occurrences


def project_active_schedule_classes(
    groups: Sequence[CandidateGroup],
    overrides: dict[int, GroupOverride],
    persisted_events: Sequence[EventoCalendario],
    window_start: date,
    window_end: date,
    *,
    timezone_name: str = "America/Bogota",
) -> list[CalendarOccurrence]:
    """Proyecta sesiones del horario activo dentro de [window_start, window_end] respetando excepciones.

    Respeta:
    - Vigencia `[fecha_inicio, fecha_fin]` de cada `CandidateSession` cuando exista.
    - Cancelaciones puntuales (p. ej. festivos) o reprogramaciones persistidas como `EventoCalendario`
      con `tipo_evento == CLASE`, `referencia_entidad_id == sesion_id` y `recurrence_instance_date == fecha`.
    """
    tz = ZoneInfo(timezone_name)

    # Fechas canceladas o sustituidas por sesion de clase: (sesion_id, fecha_original)
    suppressed_class_dates: set[tuple[int, date]] = set()
    for ev in persisted_events:
        if (
            ev.tipo_evento == CalendarEventType.CLASE
            and ev.referencia_entidad_id is not None
            and ev.recurrence_instance_date is not None
        ):
            suppressed_class_dates.add((int(ev.referencia_entidad_id), ev.recurrence_instance_date))
            for ex_d in ev.exdates:
                suppressed_class_dates.add((int(ev.referencia_entidad_id), ex_d))

    occurrences: list[CalendarOccurrence] = []
    for grp in groups:
        ov = overrides.get(grp.grupo_id)
        for ses in grp.sesiones:
            if ses.hora_inicio_min >= ses.hora_fin_min:
                continue
            eff_start = max(window_start, ses.fecha_inicio) if ses.fecha_inicio else window_start
            eff_end = min(window_end, ses.fecha_fin) if ses.fecha_fin else window_end
            if eff_end < eff_start:
                continue

            # Alinear al primer dia del rango que coincida con ses.dia_semana (1..7)
            delta = (ses.dia_semana - eff_start.isoweekday()) % 7
            cursor = eff_start + timedelta(days=delta)

            docente_txt = (
                ov.docente_override
                if ov and ov.docente_override
                else (
                    " / ".join(ses.docentes_oficiales)
                    if ses.docentes_oficiales
                    else (grp.docente_inferido_nombre or "Sin docente oficial")
                )
            )
            ubic_txt = (
                ov.ubicacion_override
                if ov and ov.ubicacion_override
                else ses.ubicacion_canonica
            )
            titulo = f"{grp.asignatura_codigo} · {grp.asignatura_nombre}"
            desc = f"Grupo {grp.codigo_canonico} · {docente_txt}"

            start_t = time(ses.hora_inicio_min // 60, ses.hora_inicio_min % 60)
            end_h = ses.hora_fin_min // 60
            end_m = ses.hora_fin_min % 60
            is_midnight_end = end_h == 24 and end_m == 0

            while cursor <= eff_end:
                if (ses.sesion_id, cursor) not in suppressed_class_dates:
                    s_local = datetime.combine(cursor, start_t, tzinfo=tz)
                    if is_midnight_end:
                        e_local = datetime.combine(cursor + timedelta(days=1), time(0, 0), tzinfo=tz)
                    else:
                        e_local = datetime.combine(cursor, time(end_h, end_m), tzinfo=tz)
                    occurrences.append(
                        CalendarOccurrence(
                            occurrence_key=f"cls:{ses.sesion_id}:{cursor.isoformat()}",
                            source_event_id=None,
                            tipo_evento=CalendarEventType.CLASE,
                            titulo=titulo,
                            descripcion=desc,
                            ubicacion_texto=ubic_txt,
                            inicio_local=s_local,
                            fin_local=e_local,
                            inicio_utc=s_local.astimezone(UTC),
                            fin_utc=e_local.astimezone(UTC),
                            instance_date=cursor,
                            todo_el_dia=False,
                            bloquea_disponibilidad=True,
                            is_recurring=True,
                            is_rescheduled_exception=False,
                            is_virtual_class=True,
                            referencia_entidad_id=ses.sesion_id,
                            color_hex=DEFAULT_EVENT_COLORS[CalendarEventType.CLASE],
                        )
                    )
                cursor += timedelta(days=7)

    occurrences.sort(key=lambda o: (o.inicio_local, o.fin_local, o.titulo))
    return occurrences
