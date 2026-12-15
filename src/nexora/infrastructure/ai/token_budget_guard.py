"""Control de presupuesto mensual de tokens IA respaldado en SQLite (`uso_tokens_ia`)."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime

from nexora.application.ports.unit_of_work import UnitOfWorkPort
from nexora.domain.entities.intelligence import AITokenUsageSnapshot
from nexora.domain.exceptions.errors import NexoraError as DomainError


class TokenBudgetExceededError(DomainError):
    """Se lanza cuando se alcanza el limite mensual configurado de tokens IA."""


class TokenBudgetGuard:
    """Verifica y registra el consumo mensual de tokens IA en SQLite."""

    def __init__(self, uow_factory: Callable[[], UnitOfWorkPort]) -> None:
        self._uow_factory = uow_factory

    @staticmethod
    def current_year_month(reference_utc: datetime | None = None) -> str:
        now = reference_utc or datetime.now(UTC)
        return now.strftime("%Y-%m")

    def get_snapshot(
        self,
        *,
        monthly_limit: int,
        year_month: str | None = None,
    ) -> AITokenUsageSnapshot:
        ym = year_month or self.current_year_month()
        safe_limit = max(1, int(monthly_limit))
        with self._uow_factory() as uow:
            used_tokens, calls = uow.intelligence_repo.get_monthly_token_usage(ym)
        pct = round(min(100.0, (used_tokens / safe_limit) * 100.0), 1)
        return AITokenUsageSnapshot(
            anio_mes=ym,
            tokens_usados_mes=used_tokens,
            limite_mensual=safe_limit,
            porcentaje_usado=pct,
            limite_alcanzado=used_tokens >= safe_limit,
            llamadas_mes=calls,
        )

    def assert_within_budget(
        self,
        *,
        monthly_limit: int,
        year_month: str | None = None,
    ) -> AITokenUsageSnapshot:
        snapshot = self.get_snapshot(monthly_limit=monthly_limit, year_month=year_month)
        if snapshot.limite_alcanzado:
            raise TokenBudgetExceededError(
                f"Se alcanzo el limite mensual de tokens IA ({snapshot.tokens_usados_mes:,} / "
                f"{snapshot.limite_mensual:,} en {snapshot.anio_mes}). "
                "Puedes ampliar el limite en Configuracion > Inteligencia Artificial o continuar en modo determinista."
            )
        return snapshot

    def record_usage(
        self,
        *,
        modo: str,
        proveedor: str,
        modelo: str,
        operacion: str,
        prompt_tokens: int,
        completion_tokens: int,
        total_tokens: int,
        year_month: str | None = None,
    ) -> int:
        ym = year_month or self.current_year_month()
        computed_total = max(
            0,
            int(total_tokens) if total_tokens > 0 else int(prompt_tokens) + int(completion_tokens),
        )
        with self._uow_factory() as uow:
            row_id = uow.intelligence_repo.record_token_usage(
                anio_mes=ym,
                modo=modo,
                proveedor=proveedor,
                modelo=modelo,
                operacion=operacion,
                prompt_tokens=max(0, int(prompt_tokens)),
                completion_tokens=max(0, int(completion_tokens)),
                total_tokens=computed_total,
            )
            uow.commit()
            return row_id
