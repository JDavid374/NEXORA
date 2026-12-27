"""Puerto de parseo offline de archivos iCalendar (.ics) para la capa Application."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Protocol

from nexora.domain.entities.calendar import EventoCalendario


@dataclass(frozen=True, slots=True)
class IcsParseOutcome:
    """Resultado detallado de parseo `.ics` con eventos validos y rechazos individuales (A5-08)."""

    events: list[EventoCalendario] = field(default_factory=list)
    rejected_details: list[str] = field(default_factory=list)


@dataclass(frozen=True, slots=True)
class IcsExportItem:
    """Elemento normalizado para exportacion estandar RFC 5545 (.ics)."""

    uid: str
    summary: str
    start_utc: datetime
    end_utc: datetime
    all_day: bool = False
    description: str = ""
    location: str = ""
    rrule: str | None = None
    exdates: tuple[date, ...] = ()
    blocks_availability: bool = True
    reminder_minutes: int | None = 5


class IcsParserPort(Protocol):
    """Contrato para leer archivos `.ics` locales (100% offline, sin red)."""

    def parse_ics_file(
        self,
        ics_path: Path,
        *,
        timezone_name: str = "America/Bogota",
    ) -> list[EventoCalendario]: ...

    def parse_ics_file_detailed(
        self,
        ics_path: Path,
        *,
        timezone_name: str = "America/Bogota",
    ) -> IcsParseOutcome: ...

    def parse_ics_bytes_detailed(
        self,
        raw_bytes: bytes,
        *,
        source_name: str = "feed.ics",
        timezone_name: str = "America/Bogota",
    ) -> IcsParseOutcome: ...


class IcsExporterPort(Protocol):
    """Contrato para exportar eventos a `.ics` RFC 5545 con VTIMEZONE, EXDATE y VALARM."""

    def export_events_to_ics(
        self,
        items: Sequence[IcsExportItem],
        destination: Path,
        *,
        timezone_name: str = "America/Bogota",
        calendar_name: str = "NEXORA",
    ) -> Path: ...
