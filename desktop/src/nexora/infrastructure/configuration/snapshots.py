"""Constructores puros de instantaneas de configuracion para capas Application e Infrastructure."""

from __future__ import annotations

from nexora.application.dto.calendar_dto import DailyLoadSettingsSnapshot
from nexora.infrastructure.configuration.schema import NexoraConfig


def build_daily_load_settings_snapshot(config: NexoraConfig) -> DailyLoadSettingsSnapshot:
    """Convierte NexoraConfig en una instantanea pura para los casos de uso de Calendario/Tasks."""
    return DailyLoadSettingsSnapshot(
        max_daily_work_hours=float(config.daily_load.max_daily_work_hours),
        max_daily_sessions=int(config.daily_load.max_daily_sessions),
        min_session_minutes=int(config.daily_load.min_session_minutes),
        max_session_minutes=int(config.daily_load.max_session_minutes),
        break_between_sessions_minutes=int(config.daily_load.break_between_sessions_minutes),
        max_consecutive_sessions=int(config.daily_load.max_consecutive_sessions),
        reserved_free_buffer_minutes=int(config.daily_load.reserved_free_buffer_minutes),
        rest_days=tuple(config.planner.rest_days),
        preferred_study_windows=tuple(
            (w.start, w.end) for w in config.daily_load.preferred_study_windows
        ),
        day_start_hhmm="06:00",
        day_end_hhmm="22:00",
        timezone_name=config.locale.timezone,
        include_external_sync=True,
    )
