"""Caso de uso: validar manualmente (confirmar o rechazar) una inferencia historica."""

from __future__ import annotations

from collections.abc import Callable

from nexora.application.dto.planner_dto import ValidateHistoricalMatchCommand
from nexora.application.ports.unit_of_work import UnitOfWorkPort
from nexora.application.services.event_bus import DomainEvent, EventBus


class ValidateHistoricalMatchUseCase:
    """Registra la validacion humana de una coincidencia historica sin volverla dato oficial."""

    def __init__(
        self,
        uow_factory: Callable[[], UnitOfWorkPort],
        event_bus: EventBus,
    ) -> None:
        self._uow_factory = uow_factory
        self._event_bus = event_bus

    def execute(self, cmd: ValidateHistoricalMatchCommand) -> None:
        with self._uow_factory() as uow:
            meta = uow.academic_repo.update_match_validation(
                cmd.match_id,
                cmd.status,
                override_teacher_name=cmd.override_teacher_name,
                override_teacher_id=cmd.override_teacher_id,
            )
            uow.commit()

        self._event_bus.publish(
            DomainEvent(
                name="planner.historical_match_validated",
                payload={
                    "match_id": cmd.match_id,
                    "status": cmd.status.value,
                    "periodo_id": meta["periodo_id"],
                    "asignatura_codigo": meta["asignatura_codigo"],
                },
            )
        )
