"""DTOs de aplicacion para Fase 5: Intelligence (Recomendaciones, Analitica y What-If)."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

from nexora.domain.entities.intelligence import (
    ProductivityAnalytics,
    Recomendacion,
    WhatIfScenarioResult,
)


@dataclass(frozen=True, slots=True)
class EvaluateRecommendationsResult:
    recommendations: tuple[Recomendacion, ...]
    active_count: int
    critical_count: int
    warning_message: str | None = None


@dataclass(frozen=True, slots=True)
class ApplyWhatIfResult:
    applied: bool
    scenario_type: str
    message: str
    affected_entity_id: int | None = None


@dataclass(frozen=True, slots=True)
class IntelligenceOverviewSnapshot:
    recommendations: tuple[Recomendacion, ...] = ()
    analytics: ProductivityAnalytics | None = None
    last_what_if: WhatIfScenarioResult | None = None
    reference_date: date | None = None
    warnings: tuple[str, ...] = field(default_factory=tuple)
