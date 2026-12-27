"""Exportador offline RFC 5545 de archivos iCalendar (.ics) con VTIMEZONE, EXDATE y VALARM."""

from __future__ import annotations

import contextlib
import os
import tempfile
from collections.abc import Sequence
from datetime import UTC, datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from nexora.application.ports.ics_port import IcsExportItem
from nexora.domain.exceptions.errors import PersistenceError


def _parse_rrule_dict(rrule_str: str) -> dict[str, object]:
    """Convierte una cadena RRULE RFC 5545 en diccionario compatible con `icalendar.Event`."""
    cleaned = rrule_str.strip()
    if cleaned.upper().startswith("RRULE:"):
        cleaned = cleaned[6:].strip()
    out: dict[str, object] = {}
    for token in cleaned.split(";"):
        token = token.strip()
        if not token or "=" not in token:
            continue
        k, v = token.split("=", 1)
        ku = k.strip().upper()
        vu = v.strip().upper()
        if not ku or not vu:
            continue
        if ku in ("COUNT", "INTERVAL"):
            out[ku] = int(vu)
        elif ku in ("BYMONTH", "BYMONTHDAY", "BYYEARDAY", "BYWEEKNO", "BYSETPOS"):
            vals = [int(part.strip()) for part in vu.split(",") if part.strip()]
            out[ku] = vals if len(vals) > 1 else vals[0]
        elif ku == "UNTIL":
            if "T" in vu:
                fmt = "%Y%m%dT%H%M%SZ" if vu.endswith("Z") else "%Y%m%dT%H%M%S"
                dt = datetime.strptime(vu, fmt)
                out[ku] = dt.replace(tzinfo=UTC) if vu.endswith("Z") else dt
            else:
                out[ku] = datetime.strptime(vu[:8], "%Y%m%d").date()
        elif "," in vu:
            out[ku] = [part.strip() for part in vu.split(",") if part.strip()]
        else:
            out[ku] = vu
    return out


class ICalendarOfflineExporter:
    """Implementa `IcsExporterPort` con carga perezosa de `icalendar` y escritura atomica."""

    def export_events_to_ics(
        self,
        items: Sequence[IcsExportItem],
        destination: Path,
        *,
        timezone_name: str = "America/Bogota",
        calendar_name: str = "Mi Calendario - NEXORA",
    ) -> Path:
        from icalendar import Alarm, Calendar, Event, Timezone

        tz = ZoneInfo(timezone_name)
        now_utc = datetime.now(UTC)

        cal = Calendar()
        cal.add("prodid", "-//NEXORA//Everything in sync 1.2//ES")
        cal.add("version", "2.0")
        cal.add("calscale", "GREGORIAN")
        cal.add("method", "PUBLISH")
        cal.add("x-wr-calname", calendar_name.strip() or "Mi Calendario - NEXORA")
        cal.add("x-wr-timezone", timezone_name)

        with contextlib.suppress(Exception):
            vtz = Timezone.from_tzinfo(tz)
            cal.add_component(vtz)

        for item in items:
            ev = Event()
            ev.add("uid", item.uid.strip())
            ev.add("dtstamp", now_utc)
            ev.add("summary", item.summary.strip() or "Evento NEXORA")
            if item.description.strip():
                ev.add("description", item.description.strip())
            if item.location.strip():
                ev.add("location", item.location.strip())

            start_u = (
                item.start_utc.replace(tzinfo=UTC)
                if item.start_utc.tzinfo is None
                else item.start_utc.astimezone(UTC)
            )
            end_u = (
                item.end_utc.replace(tzinfo=UTC)
                if item.end_utc.tzinfo is None
                else item.end_utc.astimezone(UTC)
            )
            if item.all_day:
                s_date = start_u.astimezone(tz).date()
                e_date = end_u.astimezone(tz).date()
                if e_date <= s_date:
                    e_date = s_date + timedelta(days=1)
                ev.add("dtstart", s_date)
                ev.add("dtend", e_date)
            else:
                ev.add("dtstart", start_u.astimezone(tz))
                ev.add("dtend", end_u.astimezone(tz))

            if item.rrule:
                rrule_map = _parse_rrule_dict(item.rrule)
                if rrule_map:
                    ev.add("rrule", rrule_map)

            if item.exdates:
                start_local_t = start_u.astimezone(tz).time()
                for ex_d in sorted(set(item.exdates)):
                    if item.all_day:
                        ev.add("exdate", ex_d)
                    else:
                        ev.add("exdate", datetime.combine(ex_d, start_local_t or time(0, 0), tzinfo=tz))

            ev.add("transp", "OPAQUE" if item.blocks_availability else "TRANSPARENT")
            ev.add("status", "CONFIRMED")

            if item.reminder_minutes is not None and int(item.reminder_minutes) >= 0:
                alarm = Alarm()
                alarm.add("action", "DISPLAY")
                alarm.add("description", f"Recordatorio NEXORA: {item.summary.strip()}")
                alarm.add("trigger", timedelta(minutes=-int(item.reminder_minutes)))
                ev.add_component(alarm)

            cal.add_component(ev)

        payload_bytes = cal.to_ical()
        destination.parent.mkdir(parents=True, exist_ok=True)
        tmp_path: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="wb",
                dir=str(destination.parent),
                prefix=f".{destination.name}.",
                suffix=".tmp",
                delete=False,
            ) as tmp:
                tmp.write(payload_bytes)
                tmp.flush()
                os.fsync(tmp.fileno())
                tmp_path = Path(tmp.name)
            os.replace(tmp_path, destination)
            return destination
        except OSError as exc:
            if tmp_path is not None and tmp_path.exists():
                with contextlib.suppress(OSError):
                    tmp_path.unlink()
            raise PersistenceError(f"No se pudo exportar el archivo .ics: {exc}") from exc
