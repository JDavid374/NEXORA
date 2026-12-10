"""Objeto de valor para vigencia de fechas de una sesion academica."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from nexora.domain.exceptions.errors import DomainValidationError


@dataclass(frozen=True, slots=True)
class DateValidity:
    """Rango cerrado [start_date, end_date] de vigencia de una sesion de clase."""

    start_date: date
    end_date: date

    def __post_init__(self) -> None:
        if self.start_date > self.end_date:
            raise DomainValidationError(
                f"Vigencia invalida: {self.start_date} es posterior a {self.end_date}"
            )

    def overlaps(self, other: DateValidity) -> bool:
        return self.start_date <= other.end_date and other.start_date <= self.end_date
