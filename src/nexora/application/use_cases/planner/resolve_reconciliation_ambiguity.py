"""Caso de uso: resolver ambiguedades de reconciliacion (Etapa 3) preservando trazabilidad."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from nexora.application.dto.planner_dto import ResolveReconciliationAmbiguityCommand
from nexora.application.ports.unit_of_work import UnitOfWorkPort
from nexora.application.services.event_bus import DomainEvent, EventBus

RECONCILIATION_RESOLVED_EVENT = "planner.reconciliation_resolved"


class ResolveReconciliationAmbiguityUseCase:
    """Aplica la decision humana sobre sesiones en estado pendiente_revision sin duplicados."""

    def __init__(
        self,
        uow_factory: Callable[[], UnitOfWorkPort],
        event_bus: EventBus,
    ) -> None:
        self._uow_factory = uow_factory
        self._event_bus = event_bus

    def execute(self, cmd: ResolveReconciliationAmbiguityCommand) -> dict[str, Any]:
        with self._uow_factory() as uow:
            summary = uow.academic_repo.resolve_ambiguous_group(cmd.grupo_id, cmd.resolution)
            uow.commit()

        self._event_bus.publish(
            DomainEvent(
                name=RECONCILIATION_RESOLVED_EVENT,
                payload=summary,
            )
        )
        return summary
