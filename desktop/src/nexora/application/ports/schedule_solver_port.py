"""Puerto abstracto del motor de optimizacion de horarios (Application -> Infrastructure)."""

from __future__ import annotations

import threading
from collections.abc import Sequence
from typing import Protocol

from nexora.domain.entities.schedule import (
    CandidateGroup,
    ScheduleGenerationResult,
    SchedulePreferences,
)


class ScheduleSolverPort(Protocol):
    """Contrato para el solver MILP de generacion de horarios Top-K y recuperacion parcial."""

    def solve(
        self,
        candidate_groups: Sequence[CandidateGroup],
        preferences: SchedulePreferences,
        *,
        cancel_event: threading.Event | None = None,
    ) -> ScheduleGenerationResult: ...
