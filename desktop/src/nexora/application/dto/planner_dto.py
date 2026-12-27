"""Comandos y DTOs de la capa Application para el modulo Planner (Fase 1)."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from nexora.domain.enums.domain_enums import ValidationStatus


@dataclass(frozen=True, slots=True)
class ImportOfferCommand:
    pdf_path: Path
    es_objetivo: bool = False
    es_historico: bool = True


@dataclass(frozen=True, slots=True)
class RunHistoricalMatchCommand:
    target_periodo_id: int
    historical_periodo_ids: list[int] | None = None


@dataclass(frozen=True, slots=True)
class ValidateHistoricalMatchCommand:
    match_id: int
    status: ValidationStatus
    override_teacher_name: str | None = None
    override_teacher_id: str | None = None


@dataclass(frozen=True, slots=True)
class ResolveReconciliationAmbiguityCommand:
    grupo_id: int
    resolution: str  # adopt_incoming | keep_existing | keep_both


@dataclass(frozen=True, slots=True)
class DeleteAcademicPeriodCommand:
    periodo_id: int
