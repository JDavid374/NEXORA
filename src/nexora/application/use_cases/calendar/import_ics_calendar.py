"""Caso de uso: importacion manual offline de archivos iCalendar (.ics)."""

from __future__ import annotations

from collections.abc import Callable

from nexora.application.dto.calendar_dto import ImportIcsCommand, ImportIcsResult
from nexora.application.ports.ics_port import IcsParserPort
from nexora.application.ports.unit_of_work import UnitOfWorkPort
from nexora.application.services.event_bus import DomainEvent, EventBus
from nexora.application.use_cases.calendar.manage_calendar_events import CALENDAR_UPDATED_EVENT


class ImportIcsCalendarUseCase:
    """Importa compromisos externos desde un archivo `.ics` local (100% offline, idempotente)."""

    def __init__(
        self,
        ics_parser: IcsParserPort,
        uow_factory: Callable[[], UnitOfWorkPort],
        event_bus: EventBus,
    ) -> None:
        self._ics_parser = ics_parser
        self._uow_factory = uow_factory
        self._event_bus = event_bus

    def execute(self, cmd: ImportIcsCommand) -> ImportIcsResult:
        outcome = self._ics_parser.parse_ics_file_detailed(
            cmd.ics_path,
            timezone_name=cmd.timezone_name,
        )
        parsed_events = outcome.events
        created = 0
        updated = 0
        if parsed_events:
            with self._uow_factory() as uow:
                created, updated = uow.calendar_repo.upsert_ics_events(parsed_events)
                uow.commit()

        result = ImportIcsResult(
            file_name=cmd.ics_path.name,
            total_parsed=len(parsed_events),
            created_count=created,
            updated_count=updated,
            rejected_count=len(outcome.rejected_details),
            rejected_details=tuple(outcome.rejected_details),
        )
        self._event_bus.publish(
            DomainEvent(
                name=CALENDAR_UPDATED_EVENT,
                payload={
                    "action": "ics_imported",
                    "file_name": result.file_name,
                    "created": created,
                    "updated": updated,
                    "rejected": result.rejected_count,
                },
            )
        )
        return result
