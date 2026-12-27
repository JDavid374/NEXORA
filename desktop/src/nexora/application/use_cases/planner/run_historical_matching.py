"""Caso de uso: ejecutar comparacion historica multifactorial sobre el periodo objetivo."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from nexora.application.dto.planner_dto import RunHistoricalMatchCommand
from nexora.application.ports.unit_of_work import UnitOfWorkPort
from nexora.application.services.event_bus import DomainEvent, EventBus
from nexora.application.services.historical_matcher_service import HistoricalMatcherService
from nexora.domain.enums.domain_enums import ConfidenceLevel


@dataclass(frozen=True, slots=True)
class HistoricalMatchRunResult:
    target_periodo_id: int
    historical_periods_used: int
    total_matches: int
    alta_count: int
    media_count: int
    baja_count: int
    conflictiva_count: int
    sin_coincidencia_count: int


class RunHistoricalMatchingUseCase:
    """Cruza grupos del periodo objetivo contra periodos historicos y persiste sugerencias."""

    def __init__(
        self,
        matcher: HistoricalMatcherService,
        uow_factory: Callable[[], UnitOfWorkPort],
        event_bus: EventBus,
    ) -> None:
        self._matcher = matcher
        self._uow_factory = uow_factory
        self._event_bus = event_bus

    def execute(self, cmd: RunHistoricalMatchCommand) -> HistoricalMatchRunResult:
        with self._uow_factory() as uow:
            repo = uow.academic_repo
            all_periods = repo.list_periods()

            if cmd.historical_periodo_ids is not None:
                hist_ids = [
                    pid for pid in cmd.historical_periodo_ids if pid != cmd.target_periodo_id
                ]
            else:
                hist_ids = [
                    int(p["id"])
                    for p in all_periods
                    if int(p["id"]) != cmd.target_periodo_id and bool(p["es_historico"])
                ]

            target_groups = repo.list_period_groups_detailed(cmd.target_periodo_id)
            historical_groups = []
            for hid in hist_ids:
                historical_groups.extend(repo.list_period_groups_detailed(hid))

            matches = self._matcher.compute_matches(
                target_groups=target_groups,
                historical_groups=historical_groups,
            )
            repo.save_historical_matches(cmd.target_periodo_id, matches)
            uow.commit()

        counts = {lvl: 0 for lvl in ConfidenceLevel}
        for m in matches:
            counts[m.nivel_confianza] += 1

        result = HistoricalMatchRunResult(
            target_periodo_id=cmd.target_periodo_id,
            historical_periods_used=len(hist_ids),
            total_matches=len(matches),
            alta_count=counts[ConfidenceLevel.ALTA],
            media_count=counts[ConfidenceLevel.MEDIA],
            baja_count=counts[ConfidenceLevel.BAJA],
            conflictiva_count=counts[ConfidenceLevel.CONFLICTIVA],
            sin_coincidencia_count=counts[ConfidenceLevel.SIN_COINCIDENCIA],
        )
        self._event_bus.publish(
            DomainEvent(
                name="planner.historical_matching_completed",
                payload={
                    "target_periodo_id": cmd.target_periodo_id,
                    "total_matches": result.total_matches,
                    "alta": result.alta_count,
                    "conflictiva": result.conflictiva_count,
                },
            )
        )
        return result
