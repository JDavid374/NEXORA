"""Caso de uso: importar o re-importar una oferta academica PDF de Academusoft."""

from __future__ import annotations

import re
from collections.abc import Callable

from nexora.application.dto.planner_dto import ImportOfferCommand
from nexora.application.ports.pdf_extractor_port import PdfExtractorPort
from nexora.application.ports.unit_of_work import UnitOfWorkPort
from nexora.application.services.event_bus import DomainEvent, EventBus
from nexora.domain.entities.ingestion import ParsedOfferDocument, ReconciliationSummary
from nexora.domain.exceptions.errors import DomainValidationError

_VALID_PERIOD_CODE_RE = re.compile(r"^((?:19|20)\d{2})-([12])$")


def _validate_parsed_offer_for_persistence(parsed_doc: ParsedOfferDocument) -> None:
    """Impide persistir periodos fantasma o vacios ante PDFs escaneados sin OCR o ilegibles (O-02 / O02-H01)."""
    warning_codes = {w.code for w in parsed_doc.warnings}
    has_sessions = any(bool(subj.sessions) for subj in parsed_doc.subjects)
    if not parsed_doc.subjects or not has_sessions:
        if "SCANNED_PDF_NO_OCR" in warning_codes:
            raise DomainValidationError(
                "El archivo PDF es un documento escaneado sin capa de texto y el motor OCR opcional "
                "(Tesseract + `requirements-ocr.txt`) no está disponible. "
                "No se registró ningún periodo ni dato incompleto.",
                code="SCANNED_PDF_NO_OCR",
            )
        if "OCR_EXECUTION_ERROR" in warning_codes:
            detail = next(
                (w.message for w in parsed_doc.warnings if w.code == "OCR_EXECUTION_ERROR"),
                "Error interno del motor OCR.",
            )
            raise DomainValidationError(
                f"No se pudo completar el reconocimiento OCR del PDF escaneado ({detail}). "
                "No se registró ningún periodo ni dato incompleto.",
                code="OCR_EXECUTION_ERROR",
            )
        if "OCR_FALLBACK_USED" in warning_codes:
            raise DomainValidationError(
                "Se ejecutó OCR sobre el PDF escaneado, pero el documento resultó ilegible o no "
                "contiene una oferta académica válida de Academusoft. "
                "No se registró ningún periodo ni dato incompleto.",
                code="UNREADABLE_SCANNED_PDF",
            )
        raise DomainValidationError(
            "No se detectaron asignaturas ni sesiones académicas válidas en el PDF seleccionado. "
            "Verifica que sea un reporte de oferta de Academusoft válido.",
            code="EMPTY_ACADEMIC_OFFER",
        )

    # Validar identidad del periodo academico antes de abrir cualquier transaccion SQLite (O02-H01)
    period_code = (parsed_doc.periodo_codigo or "").strip().upper()
    period_match = _VALID_PERIOD_CODE_RE.match(period_code)
    period_is_valid = (
        period_match is not None
        and parsed_doc.anio == int(period_match.group(1))
        and parsed_doc.semestre == int(period_match.group(2))
    )
    if not period_is_valid:
        ocr_context = (
            " durante la extracción OCR del PDF escaneado"
            if "OCR_FALLBACK_USED" in warning_codes
            else ""
        )
        detected = period_code or "<vacío>"
        raise DomainValidationError(
            f"No se pudo identificar un periodo académico válido{ocr_context} "
            f"(valor detectado: '{detected}', esperado formato 'YYYY-1' o 'YYYY-2'). "
            "No se registró ningún periodo ni dato incompleto.",
            code="INVALID_ACADEMIC_PERIOD",
        )


class ImportAcademicOfferUseCase:
    """Extrae un PDF de Academusoft, lo reconcilia en SQLite y publica evento de dominio."""

    def __init__(
        self,
        pdf_extractor: PdfExtractorPort,
        uow_factory: Callable[[], UnitOfWorkPort],
        event_bus: EventBus,
    ) -> None:
        self._extractor = pdf_extractor
        self._uow_factory = uow_factory
        self._event_bus = event_bus

    def execute(self, cmd: ImportOfferCommand) -> ReconciliationSummary:
        parsed_doc = self._extractor.extract_academusoft_offer(cmd.pdf_path)
        _validate_parsed_offer_for_persistence(parsed_doc)

        with self._uow_factory() as uow:
            summary = uow.academic_repo.ingest_offer(
                parsed_doc,
                es_objetivo=cmd.es_objetivo,
                es_historico=cmd.es_historico,
            )
            uow.commit()

        self._event_bus.publish(
            DomainEvent(
                name="planner.offer_imported",
                payload={
                    "periodo_id": summary.periodo_id,
                    "periodo_codigo": parsed_doc.periodo_codigo,
                    "es_reimportacion": summary.es_reimportacion,
                    "asignaturas": summary.asignaturas_procesadas,
                    "grupos": summary.grupos_procesados,
                    "sesiones": summary.sesiones_totales,
                },
            )
        )
        return summary
