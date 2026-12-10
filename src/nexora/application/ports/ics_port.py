"""Puerto de parseo offline de archivos iCalendar (.ics) para la capa Application."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

from nexora.domain.entities.calendar import EventoCalendario


@dataclass(frozen=True, slots=True)
class IcsParseOutcome:
    """Resultado detallado de parseo `.ics` con eventos validos y rechazos individuales (A5-08)."""

    events: list[EventoCalendario] = field(default_factory=list)
    rejected_details: list[str] = field(default_factory=list)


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
