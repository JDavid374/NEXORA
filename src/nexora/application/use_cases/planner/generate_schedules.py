"""Caso de uso: generar alternativas optimas de horario con HiGHS MILP (incluye Plan B adaptativo)."""

from __future__ import annotations

from collections.abc import Callable

from nexora.application.dto.schedule_dto import GenerateSchedulesCommand
from nexora.application.ports.schedule_solver_port import ScheduleSolverPort
from nexora.application.ports.unit_of_work import UnitOfWorkPort
from nexora.domain.entities.schedule import ScheduleGenerationResult


class GenerateSchedulesUseCase:
    """Carga grupos candidatos del periodo objetivo y ejecuta el solver MILP determinista."""

    def __init__(
        self,
        solver: ScheduleSolverPort,
        uow_factory: Callable[[], UnitOfWorkPort],
    ) -> None:
        self._solver = solver
        self._uow_factory = uow_factory

    def execute(self, cmd: GenerateSchedulesCommand) -> ScheduleGenerationResult:
        prefs = cmd.preferences
        with self._uow_factory() as uow:
            repo = uow.schedule_repo
            # Cargar todos los grupos activos del periodo (mas cualquier grupo fijado especifico)
            candidates = repo.load_candidate_groups(
                prefs.periodo_id,
                subject_codes=None,
                include_inactive=False,
            )
            if prefs.locked_group_ids:
                existing_ids = {g.grupo_id for g in candidates}
                missing_locked = [gid for gid in prefs.locked_group_ids if gid not in existing_ids]
                if missing_locked:
                    candidates.extend(repo.load_groups_by_ids(missing_locked))

        return self._solver.solve(
            candidates,
            prefs,
            cancel_event=cmd.cancel_event,
        )
