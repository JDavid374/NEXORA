"""Caso de uso: consulta unificada de calendario, disponibilidad y resumen del Dashboard."""

from __future__ import annotations

from collections.abc import Callable
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from nexora.application.dto.calendar_dto import (
    CalendarRangeSnapshot,
    CalendarScheduleOption,
    DailyLoadSettingsSnapshot,
    DashboardOverviewSnapshot,
)
from nexora.application.ports.unit_of_work import UnitOfWorkPort
from nexora.domain.entities.calendar import CalendarOccurrence, StudyTimeWindow
from nexora.domain.entities.schedule import CandidateGroup, GroupOverride, Horario
from nexora.domain.enums.domain_enums import CalendarEventType, ScheduleStatus
from nexora.domain.services.availability_engine import AvailabilityEngine, hhmm_to_minutes
from nexora.domain.services.rrule_expander import (
    expand_calendar_events,
    project_active_schedule_classes,
)


def build_availability_engine(settings: DailyLoadSettingsSnapshot) -> AvailabilityEngine:
    """Construye un AvailabilityEngine a partir de una instantanea de configuracion."""
    windows = tuple(
        StudyTimeWindow(hhmm_to_minutes(s), hhmm_to_minutes(e))
        for s, e in settings.preferred_study_windows
    )
    return AvailabilityEngine(
        max_daily_work_hours=settings.max_daily_work_hours,
        max_daily_sessions=settings.max_daily_sessions,
        min_session_minutes=settings.min_session_minutes,
        max_session_minutes=settings.max_session_minutes,
        break_between_sessions_minutes=settings.break_between_sessions_minutes,
        max_consecutive_sessions=settings.max_consecutive_sessions,
        reserved_free_buffer_minutes=settings.reserved_free_buffer_minutes,
        rest_days=settings.rest_days,
        preferred_study_windows=windows,
        day_start_min=hhmm_to_minutes(settings.day_start_hhmm),
        day_end_min=hhmm_to_minutes(settings.day_end_hhmm),
        timezone_name=settings.timezone_name,
        include_external_sync=bool(settings.include_external_sync),
    )


class QueryCalendarAvailabilityUseCase:
    """Combina horario activo + eventos + excepciones + CapacidadDiaria para Calendario y Dashboard."""

    def __init__(self, uow_factory: Callable[[], UnitOfWorkPort]) -> None:
        self._uow_factory = uow_factory

    def _select_active_schedule(
        self,
        schedules: list[Horario],
        horario_id_override: int | None = None,
    ) -> Horario | None:
        if not schedules:
            return None
        if horario_id_override is not None:
            matched = next((s for s in schedules if s.id == horario_id_override), None)
            if matched is not None:
                return matched
        enrolled = [s for s in schedules if s.tipo_estado == ScheduleStatus.MATRICULADO]
        if enrolled:
            return enrolled[0]
        planned = [s for s in schedules if s.tipo_estado == ScheduleStatus.PLANIFICADO]
        if planned:
            return planned[0]
        return schedules[0]

    def query_range(
        self,
        start_day: date,
        end_day: date,
        settings: DailyLoadSettingsSnapshot,
        *,
        horario_id_override: int | None = None,
    ) -> CalendarRangeSnapshot:
        """Retorna ocurrencias unificadas y disponibilidad diaria en [start_day, end_day]."""
        with self._uow_factory() as uow:
            schedules = uow.schedule_repo.list_schedules()
            active_sched = self._select_active_schedule(
                schedules, horario_id_override=horario_id_override
            )
            active_groups: list[CandidateGroup] = []
            active_overrides: dict[int, GroupOverride] = {}
            active_schedule_name = ""
            active_period_code = ""
            active_schedule_id: int | None = None
            active_schedule_status = ""

            if active_sched is not None and active_sched.version_activa_id is not None:
                ver = uow.schedule_repo.get_version_detailed(active_sched.version_activa_id)
                if ver is not None:
                    active_groups = list(ver.grupos)
                    active_overrides = dict(ver.overrides)
                    active_schedule_name = active_sched.nombre
                    active_period_code = active_sched.periodo_codigo
                    active_schedule_id = active_sched.id
                    active_schedule_status = active_sched.tipo_estado.value

            schedule_options = tuple(
                CalendarScheduleOption(
                    horario_id=int(s.id),
                    nombre=s.nombre,
                    periodo_codigo=s.periodo_codigo,
                    tipo_estado=s.tipo_estado.value,
                )
                for s in schedules
                if s.id is not None
            )

            persisted_events = uow.calendar_repo.list_events()
            capacities = uow.calendar_repo.list_daily_capacities()

        class_occs = project_active_schedule_classes(
            active_groups,
            active_overrides,
            persisted_events,
            start_day,
            end_day,
            timezone_name=settings.timezone_name,
        )
        event_occs = expand_calendar_events(
            persisted_events,
            start_day,
            end_day,
            timezone_name=settings.timezone_name,
        )
        all_occs = sorted(
            [*class_occs, *event_occs],
            key=lambda o: (o.inicio_local, o.fin_local, o.titulo),
        )

        engine = build_availability_engine(settings)
        summaries = engine.evaluate_range(start_day, end_day, all_occs, capacities)

        return CalendarRangeSnapshot(
            start_day=start_day,
            end_day=end_day,
            active_schedule_name=active_schedule_name,
            active_period_code=active_period_code,
            occurrences=tuple(all_occs),
            daily_summaries=tuple(summaries),
            capacity_overrides=tuple(capacities),
            active_schedule_id=active_schedule_id,
            active_schedule_status=active_schedule_status,
            available_schedules=schedule_options,
        )

    def query_dashboard_overview(
        self,
        settings: DailyLoadSettingsSnapshot,
        *,
        reference_now: datetime | None = None,
        first_day_of_week: str = "sunday",
    ) -> DashboardOverviewSnapshot:
        """Calcula datos reales del Dashboard: semana actual, agenda de hoy y proximas clases."""
        tz = ZoneInfo(settings.timezone_name)
        now_local = (
            reference_now.astimezone(tz)
            if reference_now is not None and reference_now.tzinfo is not None
            else (
                reference_now.replace(tzinfo=tz)
                if reference_now is not None
                else datetime.now(tz)
            )
        )
        today = now_local.date()
        if first_day_of_week == "sunday":
            week_start = today - timedelta(days=today.isoweekday() % 7)
        else:
            week_start = today - timedelta(days=today.isoweekday() - 1)
        week_end = week_start + timedelta(days=6)
        lookahead_end = max(week_end, today + timedelta(days=7))

        with self._uow_factory() as uow:
            periods = uow.academic_repo.list_periods()

        target_period = next((p for p in periods if bool(p["es_objetivo"])), None)
        if target_period is not None:
            active_period_label = f"{target_period['codigo']} ({target_period['programa']})"
        elif periods:
            active_period_label = f"{periods[0]['codigo']} (Histórico)"
        else:
            active_period_label = "Sin periodo importado"

        snap = self.query_range(week_start, lookahead_end, settings)

        weekly_summaries = tuple(
            s for s in snap.daily_summaries if week_start <= s.fecha <= week_end
        )
        today_summary = next(
            (s for s in snap.daily_summaries if s.fecha == today),
            weekly_summaries[0],
        )

        upcoming_classes: list[CalendarOccurrence] = [
            o
            for o in snap.occurrences
            if o.tipo_evento == CalendarEventType.CLASE and o.fin_local >= now_local
        ][:6]

        sched_label = (
            f"{snap.active_schedule_name} ({snap.active_period_code})"
            if snap.active_schedule_name
            else "Sin horario guardado activo"
        )

        return DashboardOverviewSnapshot(
            active_period_label=active_period_label,
            active_schedule_label=sched_label,
            today_date=today,
            today_summary=today_summary,
            weekly_summaries=weekly_summaries,
            upcoming_classes=tuple(upcoming_classes),
            today_agenda=today_summary.occurrences,
        )
