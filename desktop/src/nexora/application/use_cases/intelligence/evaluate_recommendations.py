"""Caso de uso: evaluar, sincronizar y gestionar recomendaciones proactivas (8 reglas)."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from nexora.application.dto.calendar_dto import DailyLoadSettingsSnapshot
from nexora.application.dto.intelligence_dto import EvaluateRecommendationsResult
from nexora.application.ports.ai_provider_port import AIServicePort
from nexora.application.ports.unit_of_work import UnitOfWorkPort
from nexora.application.use_cases.calendar.query_calendar_availability import (
    QueryCalendarAvailabilityUseCase,
)
from nexora.domain.entities.intelligence import Recomendacion
from nexora.domain.enums.domain_enums import (
    RecommendationPriority,
    RecommendationStatus,
)
from nexora.domain.services.recommendation_engine import RecommendationEngine


class EvaluateRecommendationsUseCase:
    """Evalua las 8 reglas deterministicas, sincroniza SQLite y gestiona aplicar/descartar."""

    def __init__(
        self,
        uow_factory: Callable[[], UnitOfWorkPort],
        query_calendar_uc: QueryCalendarAvailabilityUseCase,
        *,
        ai_service: AIServicePort | None = None,
        engine: RecommendationEngine | None = None,
    ) -> None:
        self._uow_factory = uow_factory
        self._query_calendar_uc = query_calendar_uc
        self._ai_service = ai_service
        self._engine = engine or RecommendationEngine()

    def evaluate_and_sync(
        self,
        settings: DailyLoadSettingsSnapshot,
        *,
        reference_now: datetime | None = None,
        enrich_with_ai: bool = False,
        horario_id_override: int | None = None,
    ) -> EvaluateRecommendationsResult:
        tz = ZoneInfo(settings.timezone_name)
        now_local = reference_now.astimezone(tz) if reference_now is not None else datetime.now(tz)
        start_day = now_local.date()
        end_day = start_day + timedelta(days=7)

        cal_snapshot = self._query_calendar_uc.query_range(
            start_day,
            end_day,
            settings,
            horario_id_override=horario_id_override,
        )

        with self._uow_factory() as uow:
            activities = uow.tasks_repo.list_activities()

        candidates = self._engine.evaluate(
            activities=activities,
            daily_summaries=cal_snapshot.daily_summaries,
            occurrences=cal_snapshot.occurrences,
            reference_now=now_local,
            timezone_name=settings.timezone_name,
        )

        warning: str | None = None
        if enrich_with_ai and self._ai_service is not None and self._ai_service.ai_enabled and candidates:
            candidates, warning = self._ai_service.enrich_recommendations(candidates)

        with self._uow_factory() as uow:
            synced = uow.intelligence_repo.sync_active_recommendations(candidates)
            uow.commit()

        critical_count = sum(
            1 for r in synced if r.prioridad in (RecommendationPriority.CRITICA, RecommendationPriority.ALTA)
        )
        return EvaluateRecommendationsResult(
            recommendations=tuple(synced),
            active_count=len(synced),
            critical_count=critical_count,
            warning_message=warning,
        )

    def list_recommendations(self, *, include_inactive: bool = False) -> list[Recomendacion]:
        with self._uow_factory() as uow:
            return uow.intelligence_repo.list_recommendations(include_inactive=include_inactive)

    def mark_status(
        self,
        recommendation_id: int,
        status: RecommendationStatus,
    ) -> Recomendacion:
        with self._uow_factory() as uow:
            updated = uow.intelligence_repo.set_recommendation_status(recommendation_id, status)
            uow.commit()
            return updated
