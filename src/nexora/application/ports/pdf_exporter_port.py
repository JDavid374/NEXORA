"""Puerto abstracto para exportacion corporativa de documentos PDF (ReportLab)."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from nexora.domain.entities.schedule import Horario, VersionHorario
from nexora.domain.entities.tasks import Actividad, PlanDesarrollo, VersionPlan


@dataclass(frozen=True, slots=True)
class SchedulePdfExportRequest:
    """Parametros para exportar un horario academico en matriz semanal horas x dias."""

    horario: Horario
    version: VersionHorario
    output_path: Path
    page_format: str = "LETTER"  # LETTER | A4
    timezone_name: str = "America/Bogota"


@dataclass(frozen=True, slots=True)
class PlanPdfExportRequest:
    """Parametros para exportar un Plan de Desarrollo SIGA (version vigente o historica)."""

    actividad: Actividad
    plan: PlanDesarrollo
    version: VersionPlan
    output_path: Path
    page_format: str = "LETTER"  # LETTER | A4
    timezone_name: str = "America/Bogota"
    include_schedule_table: bool = True
    include_version_history: bool = True
    include_historical_watermark: bool = True


class PdfExporterPort(Protocol):
    """Contrato de generacion de PDFs corporativos de NEXORA."""

    def export_schedule_matrix_pdf(self, request: SchedulePdfExportRequest) -> Path: ...

    def export_plan_pdf(self, request: PlanPdfExportRequest) -> Path: ...
