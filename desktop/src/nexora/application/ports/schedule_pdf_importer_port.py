"""Puerto de aplicacion para importar un horario ya estructurado desde PDF (Caso 6)."""

from __future__ import annotations

from pathlib import Path
from typing import Protocol

from nexora.application.dto.schedule_dto import ParsedSchedulePdfDocument


class SchedulePdfImporterPort(Protocol):
    """Extrae asignaturas, grupos y sesiones desde PDF de Horario Estudiante o PDF NEXORA."""

    def parse_schedule_pdf(self, pdf_path: Path) -> ParsedSchedulePdfDocument: ...
