"""Caso de uso: eliminar un periodo academico importado (objetivo o historico)."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from nexora.application.dto.planner_dto import DeleteAcademicPeriodCommand
from nexora.application.ports.unit_of_work import UnitOfWorkPort
from nexora.application.services.event_bus import DomainEvent, EventBus

PERIOD_DELETED_EVENT = "planner.period_deleted"
SCHEDULE_UPDATED_EVENT = "planner.schedule_updated"


class DeleteAcademicPeriodUseCase:
    """Elimina un periodo importado y todos sus registros dependientes de forma atomica."""

    def __init__(
        self,
        uow_factory: Callable[[], UnitOfWorkPort],
        event_bus: EventBus,
    ) -> None:
        self._uow_factory = uow_factory
        self._event_bus = event_bus

    def execute(self, cmd: DeleteAcademicPeriodCommand) -> dict[str, Any]:
        with self._uow_factory() as uow:
            result = uow.academic_repo.delete_period(int(cmd.periodo_id))
            uow.commit()

        self._event_bus.publish(
            DomainEvent(
                name=PERIOD_DELETED_EVENT,
                payload={
                    "periodo_id": result["periodo_id"],
                    "codigo": result["codigo"],
                    "es_objetivo": result["es_objetivo"],
                    "grupos_eliminados": result["grupos_eliminados"],
                    "horarios_eliminados": result["horarios_eliminados"],
                },
            )
        )
        if int(result.get("horarios_eliminados", 0)) > 0:
            self._event_bus.publish(
                DomainEvent(
                    name=SCHEDULE_UPDATED_EVENT,
                    payload={"periodo_id": result["periodo_id"], "action": "period_deleted"},
                )
            )
        return result
