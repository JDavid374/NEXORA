"""Caso de uso: exportar una version de horario academico a PDF matriz horas x dias."""

from __future__ import annotations

import re
from collections.abc import Callable
from pathlib import Path

from nexora.application.dto.schedule_dto import ExportSchedulePdfCommand
from nexora.application.ports.pdf_exporter_port import (
    PdfExporterPort,
    SchedulePdfExportRequest,
)
from nexora.application.ports.unit_of_work import UnitOfWorkPort
from nexora.domain.exceptions.errors import PersistenceError


def build_suggested_schedule_pdf_filename(
    periodo_codigo: str,
    numero_version: int = 1,
    *,
    timezone_name: str = "America/Bogota",
) -> str:
    """Genera nombre sugerido limpio en Windows: 'Horario de Clases <Periodo>.pdf'."""
    _ = (numero_version, timezone_name)
    safe_period = re.sub(r'[<>:"/\\|?*]+', "-", periodo_codigo.strip()).strip()
    if safe_period:
        return f"Horario de Clases {safe_period}.pdf"
    return "Horario de Clases.pdf"


class ExportSchedulePdfUseCase:
    """Carga el horario y version desde SQLite y delega el renderizado corporativo a ReportLab."""

    def __init__(
        self,
        pdf_exporter: PdfExporterPort,
        uow_factory: Callable[[], UnitOfWorkPort],
    ) -> None:
        self._pdf_exporter = pdf_exporter
        self._uow_factory = uow_factory

    def execute(self, cmd: ExportSchedulePdfCommand) -> Path:
        with self._uow_factory() as uow:
            repo = uow.schedule_repo
            horario = repo.get_schedule(cmd.horario_id)
            if horario is None:
                raise PersistenceError(f"Horario no encontrado: id={cmd.horario_id}")
            target_vid = cmd.version_id or horario.version_activa_id
            if target_vid is None:
                raise PersistenceError(f"El horario id={cmd.horario_id} no tiene versión activa.")
            version = repo.get_version_detailed(target_vid)
            if version is None:
                raise PersistenceError(f"Versión de horario no encontrada: id={target_vid}")

        if cmd.output_path is not None:
            out_path = cmd.output_path
        else:
            fname = build_suggested_schedule_pdf_filename(
                horario.periodo_codigo,
                version.numero_version,
                timezone_name=cmd.timezone_name,
            )
            base_dir = cmd.output_dir if cmd.output_dir is not None else Path.home() / "Documents"
            out_path = base_dir / fname

        req = SchedulePdfExportRequest(
            horario=horario,
            version=version,
            output_path=out_path,
            page_format=cmd.page_format,
            timezone_name=cmd.timezone_name,
        )
        return self._pdf_exporter.export_schedule_matrix_pdf(req)
