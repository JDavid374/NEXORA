"""Caso de uso: importar o re-importar una oferta academica PDF de Academusoft."""

from __future__ import annotations

from collections.abc import Callable

from nexora.application.dto.planner_dto import ImportOfferCommand
from nexora.application.ports.pdf_extractor_port import PdfExtractorPort
from nexora.application.ports.unit_of_work import UnitOfWorkPort
from nexora.application.services.event_bus import DomainEvent, EventBus
from nexora.domain.entities.ingestion import ReconciliationSummary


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
