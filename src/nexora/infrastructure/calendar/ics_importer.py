"""Importador offline de archivos iCalendar (.ics) sobre `icalendar` (carga perezosa)."""

from __future__ import annotations

import hashlib
import re
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from nexora.application.ports.ics_port import IcsParseOutcome
from nexora.domain.entities.calendar import EventoCalendario
from nexora.domain.enums.domain_enums import CalendarEventType
from nexora.domain.exceptions.errors import DomainValidationError, PersistenceError
from nexora.domain.services.rrule_expander import validate_rrule

_UID_SLUG_RE = re.compile(r"[^A-Za-z0-9._-]+")


def _normalize_dt_to_utc(raw_val: Any, tz: ZoneInfo) -> tuple[datetime, bool]:
    """Convierte un valor DTSTART/DTEND de icalendar en `(datetime_utc, todo_el_dia)`."""
    if isinstance(raw_val, datetime):
        if raw_val.tzinfo is None:
            return raw_val.replace(tzinfo=tz).astimezone(UTC), False
        return raw_val.astimezone(UTC), False
    if isinstance(raw_val, date):
        return datetime.combine(raw_val, time(0, 0), tzinfo=tz).astimezone(UTC), True
    raise DomainValidationError(f"Valor temporal ICS no soportado: {raw_val!r}")


def _extract_exdates(component: Any, tz: ZoneInfo) -> tuple[date, ...]:
    raw_ex = component.get("EXDATE")
    if raw_ex is None:
        return ()
    entries = raw_ex if isinstance(raw_ex, list) else [raw_ex]
    out: set[date] = set()
    for prop in entries:
        dts = getattr(prop, "dts", None)
        if not dts:
            continue
        for item in dts:
            val = getattr(item, "dt", None)
            if isinstance(val, datetime):
                loc = val.replace(tzinfo=tz) if val.tzinfo is None else val.astimezone(tz)
                out.add(loc.date())
            elif isinstance(val, date):
                out.add(val)
    return tuple(sorted(out))


def _extract_rrule(component: Any) -> str | None:
    raw = component.get("RRULE")
    if raw is None:
        return None
    if hasattr(raw, "to_ical"):
        return str(raw.to_ical().decode("utf-8", errors="ignore")).strip() or None
    return str(raw).strip() or None


def _build_ics_external_uids(
    raw_uid: str,
    rec_instance_date: date | None,
) -> tuple[str, str | None]:
    """Genera claves inequivocas sin colisiones entre maestros, excepciones y UID largos (A5-06).

    - Maestro / evento normal: `ics:m:<sha256_64>:<slug_60>` (max 131 chars).
    - Excepcion RECURRENCE-ID: `ics:e:<sha256_64>:<slug_60>#YYYY-MM-DD` (max 142 chars).
    El prefijo distinto (`ics:m:` vs `ics:e:`) mas el hash completo SHA-256 garantizan
    cero colisiones incluso si un UID normal contiene `#YYYY-MM-DD` o supera 255 caracteres.
    """
    digest = hashlib.sha256(raw_uid.encode("utf-8")).hexdigest()
    safe_slug = _UID_SLUG_RE.sub("_", raw_uid).strip("_")[:60] or "uid"
    master_uid = f"ics:m:{digest}:{safe_slug}"
    if rec_instance_date is not None:
        return f"ics:e:{digest}:{safe_slug}#{rec_instance_date.isoformat()}", master_uid
    return master_uid, None


def _build_legacy_ics_external_uids(
    raw_uid: str,
    rec_instance_date: date | None,
) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """Calcula claves historicas (Ronda 1/2) para migrar eventos existentes sin duplicarlos (A5-06)."""
    digest = hashlib.sha256(raw_uid.encode("utf-8")).hexdigest()
    legacy_masters = [f"ics:{raw_uid}"[:255]]
    if len(raw_uid) > 236:
        legacy_masters.append(f"ics:h:{raw_uid[:120]}:{digest}")
    master_tuple = tuple(dict.fromkeys(legacy_masters))

    if rec_instance_date is None:
        return master_tuple, ()

    iso_d = rec_instance_date.isoformat()
    legacy_excs = [f"ics:{raw_uid}#{iso_d}"[:255]]
    if len(raw_uid) > 236:
        legacy_excs.append(f"ics:h:{raw_uid[:120]}:{digest}#{iso_d}")
    return tuple(dict.fromkeys(legacy_excs)), master_tuple


class ICalendarOfflineParser:
    """Implementa `IcsParserPort` leyendo `.ics` locales con carga perezosa de `icalendar`."""

    def parse_ics_file_detailed(
        self,
        ics_path: Path,
        *,
        timezone_name: str = "America/Bogota",
    ) -> IcsParseOutcome:
        if not ics_path.exists() or not ics_path.is_file():
            raise PersistenceError(f"Archivo .ics no encontrado: {ics_path}")
        return self.parse_ics_bytes_detailed(
            ics_path.read_bytes(),
            source_name=ics_path.name,
            timezone_name=timezone_name,
        )

    def parse_ics_bytes_detailed(
        self,
        raw_bytes: bytes,
        *,
        source_name: str = "feed.ics",
        timezone_name: str = "America/Bogota",
    ) -> IcsParseOutcome:
        from icalendar import Calendar

        tz = ZoneInfo(timezone_name)
        normalized_bytes = raw_bytes.replace(b"\r\r\n", b"\r\n")
        try:
            cal = Calendar.from_ical(normalized_bytes)
        except Exception as exc:
            raise DomainValidationError(f"Archivo .ics inválido ({source_name}): {exc}") from exc

        masters: list[EventoCalendario] = []
        overrides: list[EventoCalendario] = []
        rejected: list[str] = []

        for idx, comp in enumerate(cal.walk("VEVENT")):
            summary = str(comp.get("SUMMARY", "")).strip() or f"Evento ICS #{idx + 1}"
            raw_uid = str(comp.get("UID", "")).strip()
            status = str(comp.get("STATUS", "")).strip().upper()
            is_cancelled = status == "CANCELLED"

            # Detectar RECURRENCE-ID y validar parametro RANGE (A3-06 / A5-08)
            rec_id_prop = comp.get("RECURRENCE-ID")
            rec_instance_date: date | None = None
            if rec_id_prop is not None:
                params_map = getattr(rec_id_prop, "params", None) or {}
                raw_range = str(params_map.get("RANGE", "")).strip().upper()
                if raw_range:
                    rejected.append(
                        f"'{summary}' (UID={raw_uid or 'sin-uid'}): "
                        f"RECURRENCE-ID con RANGE={raw_range} no está soportado; "
                        "no se puede importar parcialmente sin distorsionar la serie."
                    )
                    continue
                rec_val = getattr(rec_id_prop, "dt", None)
                if isinstance(rec_val, datetime):
                    rec_loc = (
                        rec_val.replace(tzinfo=tz)
                        if rec_val.tzinfo is None
                        else rec_val.astimezone(tz)
                    )
                    rec_instance_date = rec_loc.date()
                elif isinstance(rec_val, date):
                    rec_instance_date = rec_val

            dtstart_prop = comp.get("DTSTART")
            if dtstart_prop is None:
                if is_cancelled and raw_uid:
                    ref_date = rec_instance_date or date(1970, 1, 1)
                    start_utc = datetime.combine(ref_date, time(0, 0), tzinfo=tz).astimezone(UTC)
                    end_utc = start_utc + timedelta(hours=1)
                    is_all_day = False
                else:
                    rejected.append(
                        f"'{summary}' (UID={raw_uid or 'sin-uid'}): evento sin DTSTART."
                    )
                    continue
            else:
                try:
                    start_utc, is_all_day = _normalize_dt_to_utc(dtstart_prop.dt, tz)
                    dtend_prop = comp.get("DTEND")
                    duration_prop = comp.get("DURATION")
                    if dtend_prop is not None:
                        end_utc, _ = _normalize_dt_to_utc(dtend_prop.dt, tz)
                    elif duration_prop is not None and isinstance(duration_prop.dt, timedelta):
                        end_utc = start_utc + duration_prop.dt
                    else:
                        end_utc = start_utc + (
                            timedelta(days=1) if is_all_day else timedelta(hours=1)
                        )
                except DomainValidationError as exc:
                    rejected.append(f"'{summary}' (UID={raw_uid or 'sin-uid'}): {exc}")
                    continue

                if is_all_day and end_utc < start_utc:
                    end_utc = start_utc
                elif not is_all_day and end_utc <= start_utc:
                    end_utc = start_utc + timedelta(minutes=30)

            rrule = None if rec_instance_date is not None else _extract_rrule(comp)
            if rrule is not None and not is_cancelled:
                try:
                    validate_rrule(rrule, timezone_name=timezone_name)
                except DomainValidationError as exc:
                    rejected.append(
                        f"'{summary}' (UID={raw_uid or 'sin-uid'}): RRULE inválida/no soportada ({exc})"
                    )
                    continue

            description = str(comp.get("DESCRIPTION", "")).strip()
            location = str(comp.get("LOCATION", "")).strip()
            transp = str(comp.get("TRANSP", "OPAQUE")).strip().upper()
            blocks = transp != "TRANSPARENT"

            parent_ext_uid: str | None = None
            legacy_ext_uids: tuple[str, ...] = ()
            legacy_parent_uids: tuple[str, ...] = ()
            if raw_uid:
                external_uid, parent_ext_uid = _build_ics_external_uids(raw_uid, rec_instance_date)
                legacy_ext_uids, legacy_parent_uids = _build_legacy_ics_external_uids(
                    raw_uid, rec_instance_date
                )
            else:
                digest = hashlib.sha256(
                    f"{source_name}|{summary}|{start_utc.isoformat()}|{end_utc.isoformat()}".encode()
                ).hexdigest()[:24]
                external_uid = f"ics:gen:{digest}"

            exdates = _extract_exdates(comp, tz)

            ev_obj = EventoCalendario(
                id=None,
                usuario_id=0,
                tipo_evento=CalendarEventType.ICS_IMPORTADO,
                titulo=summary[:220],
                descripcion=description,
                ubicacion_texto=location[:200],
                inicio_utc=start_utc,
                fin_utc=end_utc,
                todo_el_dia=is_all_day,
                bloquea_disponibilidad=blocks,
                recurrencia_rrule=rrule,
                exdates=exdates,
                recurrence_instance_date=rec_instance_date,
                external_uid=external_uid,
                is_cancelled=is_cancelled,
                parent_external_uid=parent_ext_uid,
                legacy_external_uids=legacy_ext_uids,
                legacy_parent_external_uids=legacy_parent_uids,
            )
            if parent_ext_uid is not None:
                overrides.append(ev_obj)
            else:
                masters.append(ev_obj)

        return IcsParseOutcome(events=[*masters, *overrides], rejected_details=rejected)

    def parse_ics_file(
        self,
        ics_path: Path,
        *,
        timezone_name: str = "America/Bogota",
    ) -> list[EventoCalendario]:
        outcome = self.parse_ics_file_detailed(ics_path, timezone_name=timezone_name)
        if outcome.rejected_details and not outcome.events:
            raise DomainValidationError(
                f"No se pudieron importar eventos válidos de '{ics_path.name}': "
                + "; ".join(outcome.rejected_details)
            )
        return outcome.events
