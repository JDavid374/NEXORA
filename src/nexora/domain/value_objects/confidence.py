"""Objeto de valor para evaluacion de confianza en inferencia historica."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from nexora.domain.enums.domain_enums import ConfidenceLevel


@dataclass(frozen=True, slots=True)
class ConfidenceAssessment:
    """Puntuacion multifactorial (0..100) y nivel de confianza de una coincidencia historica."""

    score: float
    level: ConfidenceLevel
    evidence: dict[str, Any] = field(default_factory=dict)
