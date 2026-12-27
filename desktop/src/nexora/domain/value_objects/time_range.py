"""Objeto de valor para franjas horarias academicas con normalizacion :59 -> :00."""

from __future__ import annotations

from dataclasses import dataclass

from nexora.domain.exceptions.errors import DomainValidationError


@dataclass(frozen=True, slots=True)
class ClassTimeRange:
    """Intervalo semiabierto [start_min, end_min) en minutos desde 00:00."""

    start_min: int
    end_min: int
    raw_text: str
    is_atypical_end: bool = False

    def __post_init__(self) -> None:
        if not (0 <= self.start_min < self.end_min <= 1440):
            raise DomainValidationError(
                f"Rango horario invalido: [{self.start_min}, {self.end_min}) ({self.raw_text!r})"
            )

    @property
    def duration_minutes(self) -> int:
        return self.end_min - self.start_min

    @property
    def start_hhmm(self) -> str:
        return f"{self.start_min // 60:02d}:{self.start_min % 60:02d}"

    @property
    def end_hhmm(self) -> str:
        return f"{self.end_min // 60:02d}:{self.end_min % 60:02d}"

    def overlaps(self, other: ClassTimeRange, min_gap_minutes: int = 0) -> bool:
        return (
            self.start_min < other.end_min + min_gap_minutes
            and other.start_min < self.end_min + min_gap_minutes
        )
