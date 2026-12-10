"""Caso de uso: guardar una alternativa generada como Horario / nueva VersionHorario."""

from __future__ import annotations

from collections.abc import Callable

from nexora.application.dto.schedule_dto import (
    SaveAlternativeAsScheduleCommand,
    SavedScheduleResult,
)
from nexora.application.ports.unit_of_work import UnitOfWorkPort
from nexora.application.services.event_bus import DomainEvent, EventBus
from nexora.domain.exceptions.errors import DomainValidationError

SCHEDULE_UPDATED_EVENT = "planner.schedule_updated"


def make_schedule_updated_event(
    *,
    horario_id: int,
    version_id: int,
    periodo_id: int,
    tipo_estado: str,
) -> DomainEvent:
    """Construye el evento de dominio estandar emitido al crear o versionar un horario."""
    return DomainEvent(
        name=SCHEDULE_UPDATED_EVENT,
        payload={
            "horario_id": horario_id,
            "version_id": version_id,
            "periodo_id": periodo_id,
            "tipo_estado": tipo_estado,
        },
    )


class SaveScheduleVersionUseCase:
    """Persiste una alternativa de horario en SQLite (nueva o version vN+1) y notifica via EventBus."""

    def __init__(
        self,
        uow_factory: Callable[[], UnitOfWorkPort],
        event_bus: EventBus,
    ) -> None:
        self._uow_factory = uow_factory
        self._event_bus = event_bus

    def execute(self, cmd: SaveAlternativeAsScheduleCommand) -> SavedScheduleResult:
        alt = cmd.alternative
        group_ids = [g.grupo_id for g in alt.grupos]

        if alt.es_parcial and alt.outcome.is_proven_optimal:
            raise DomainValidationError(
                "Una alternativa parcial nunca puede persistirse con optimalidad demostrada.",
                code="INVALID_OPTIMAL_PARTIAL_STATE",
            )

        snap = cmd.preferences_snapshot or {}
        min_gap_min = int(
            snap.get(
                "min_gap_between_classes_minutes",
                snap.get("min_gap_min", 0),
            )
            or 0
        )
        campus_buffer_min = int(
            snap.get(
                "campus_transition_buffer_minutes",
                snap.get("campus_buffer_min", 0),
            )
            or 0
        )

        with self._uow_factory() as uow:
            repo = uow.schedule_repo
            if cmd.existing_horario_id is not None:
                existing = repo.get_schedule(cmd.existing_horario_id)
                if existing is not None and existing.periodo_id != cmd.periodo_id:
                    raise DomainValidationError(
                        f"El horario id={cmd.existing_horario_id} pertenece al periodo "
                        f"id={existing.periodo_id} y no al periodo id={cmd.periodo_id}.",
                        code="CROSS_PERIOD_SCHEDULE",
                    )
                horario, version = repo.add_schedule_version(
                    horario_id=cmd.existing_horario_id,
                    group_ids=group_ids,
                    overrides=cmd.overrides,
                    termination_status=alt.outcome.termination_status,
                    feasibility_status=alt.outcome.feasibility_status,
                    is_proven_optimal=alt.outcome.is_proven_optimal,
                    mip_relative_gap=alt.outcome.mip_relative_gap,
                    puntaje_optimizacion=alt.puntaje_compatibilidad,
                    sacrificios=alt.sacrificios,
                    preferencias_usadas=cmd.preferences_snapshot,
                    es_parcial=alt.es_parcial,
                    nuevo_estado=cmd.tipo_estado,
                    allow_conflicts=cmd.allow_conflicts,
                    min_gap_min=min_gap_min,
                    campus_buffer_min=campus_buffer_min,
                )
            else:
                horario, version = repo.create_schedule_with_version(
                    periodo_id=cmd.periodo_id,
                    nombre=cmd.nombre,
                    tipo_estado=cmd.tipo_estado,
                    group_ids=group_ids,
                    overrides=cmd.overrides,
                    termination_status=alt.outcome.termination_status,
                    feasibility_status=alt.outcome.feasibility_status,
                    is_proven_optimal=alt.outcome.is_proven_optimal,
                    mip_relative_gap=alt.outcome.mip_relative_gap,
                    puntaje_optimizacion=alt.puntaje_compatibilidad,
                    sacrificios=alt.sacrificios,
                    preferencias_usadas=cmd.preferences_snapshot,
                    es_parcial=alt.es_parcial,
                    allow_conflicts=cmd.allow_conflicts,
                    min_gap_min=min_gap_min,
                    campus_buffer_min=campus_buffer_min,
                )
            uow.commit()

        assert horario.id is not None and version.id is not None
        self._event_bus.publish(
            make_schedule_updated_event(
                horario_id=horario.id,
                version_id=version.id,
                periodo_id=horario.periodo_id,
                tipo_estado=horario.tipo_estado.value,
            )
        )
        return SavedScheduleResult(horario=horario, version=version)
