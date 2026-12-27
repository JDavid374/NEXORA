"""Caso de uso: exportacion corporativa de Plan de Desarrollo (vigente o historico) a PDF."""

from __future__ import annotations

import re
from collections.abc import Callable
from pathlib import Path

from nexora.application.dto.tasks_dto import ExportPlanPdfCommand
from nexora.application.ports.pdf_exporter_port import PdfExporterPort, PlanPdfExportRequest
from nexora.application.ports.unit_of_work import UnitOfWorkPort
from nexora.domain.exceptions.errors import PersistenceError

_INVALID_FILENAME_RE = re.compile(r'[<>:"/\\|?*\x00-\x1f]+')
_MULTISPACE_RE = re.compile(r"\s+")


def build_suggested_plan_pdf_filename(
    subject_code: str | None,
    activity_name: str,
    numero_version: int,
    *,
    timezone_name: str = "America/Bogota",
) -> str:
    """Genera un nombre natural de archivo: `Plan de desarrollo - <Actividad> (v<N>).pdf`."""
    _ = (subject_code, timezone_name)
    cleaned = _INVALID_FILENAME_RE.sub(" ", activity_name.strip())
    cleaned = _MULTISPACE_RE.sub(" ", cleaned).strip(" .")[:64] or "Actividad"
    return f"Plan de desarrollo - {cleaned} (v{int(numero_version)}).pdf"


class ExportPlanPdfUseCase:
    """Exporta cualquier version (vigente o historica) de un PlanDesarrollo a PDF via ReportLab."""

    def __init__(
        self,
        pdf_exporter: PdfExporterPort,
        uow_factory: Callable[[], UnitOfWorkPort],
    ) -> None:
        self._pdf_exporter = pdf_exporter
        self._uow_factory = uow_factory

    def execute(self, cmd: ExportPlanPdfCommand) -> Path:
        with self._uow_factory() as uow:
            act = uow.tasks_repo.get_activity(cmd.actividad_id)
            if act is None:
                raise PersistenceError(f"Actividad #{cmd.actividad_id} no encontrada.")
            if act.plan is None:
                raise PersistenceError("La actividad no tiene un Plan de Desarrollo para exportar.")
            target_vid = cmd.version_id or act.plan.version_vigente_id
            if target_vid is None:
                raise PersistenceError("El plan no tiene una versión válida seleccionada.")
            ver = next((v for v in act.plan.versiones if v.id == target_vid), None)
            if ver is None:
                raise PersistenceError(f"Versión de plan #{target_vid} no encontrada.")

        if cmd.output_path is not None:
            out_path = cmd.output_path
        else:
            fname = build_suggested_plan_pdf_filename(
                act.asignatura_codigo,
                act.nombre,
                ver.numero_version,
                timezone_name=cmd.timezone_name,
            )
            base_dir = cmd.output_dir if cmd.output_dir is not None else Path.home() / "Documents"
            out_path = base_dir / fname

        req = PlanPdfExportRequest(
            actividad=act,
            plan=act.plan,
            version=ver,
            output_path=out_path,
            page_format=cmd.page_format,
            timezone_name=cmd.timezone_name,
            include_schedule_table=cmd.include_schedule_table,
            include_version_history=cmd.include_version_history,
            include_historical_watermark=cmd.include_historical_watermark,
        )
        return self._pdf_exporter.export_plan_pdf(req)
