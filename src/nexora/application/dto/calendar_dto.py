"""Comandos y DTOs de la capa Application para Calendario, Disponibilidad y Carga Diaria (Fase 3)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path

from nexora.domain.entities.calendar import (
    CalendarOccurrence,
    CapacidadDiaria,
    DailyAvailabilitySummary,
    LoadBalanceResult,
)
from nexora.domain.enums.domain_enums import CalendarEventType


@dataclass(frozen=True, slots=True)
class CreateCalendarEventCommand:
    titulo: str
    inicio_local: datetime
    fin_local: datetime
    tipo_evento: CalendarEventType = CalendarEventType.PERSONAL
    descripcion: str = ""
    ubicacion_texto: str = ""
    todo_el_dia: bool = False
    bloquea_disponibilidad: bool = True
    recurrencia_rrule: str | None = None
    color_hex: str | None = None
    timezone_name: str = "America/Bogota"


@dataclass(frozen=True, slots=True)
class UpdateCalendarEventCommand:
    event_id: int
    titulo: str
    inicio_local: datetime
    fin_local: datetime
    tipo_evento: CalendarEventType = CalendarEventType.PERSONAL
    descripcion: str = ""
    ubicacion_texto: str = ""
    todo_el_dia: bool = False
    bloquea_disponibilidad: bool = True
    recurrencia_rrule: str | None = None
    color_hex: str | None = None
    timezone_name: str = "America/Bogota"


@dataclass(frozen=True, slots=True)
class CancelOccurrenceCommand:
    """Cancela una ocurrencia puntual (evento recurrente via exdate o clase del horario activo)."""

    instance_date: date
    event_id: int | None = None
    is_virtual_class: bool = False
    class_session_id: int | None = None
    class_title: str = ""
    timezone_name: str = "America/Bogota"


@dataclass(frozen=True, slots=True)
class RescheduleOccurrenceCommand:
    """Reprograma una instancia puntual conservando intacta la serie recurrente o clase."""

    original_date: date
    new_inicio_local: datetime
    new_fin_local: datetime
    event_id: int | None = None
    is_virtual_class: bool = False
    class_session_id: int | None = None
    titulo: str = ""
    descripcion: str = ""
    ubicacion_texto: str = ""
    timezone_name: str = "America/Bogota"


@dataclass(frozen=True, slots=True)
class ImportIcsCommand:
    ics_path: Path
    timezone_name: str = "America/Bogota"


@dataclass(frozen=True, slots=True)
class ImportIcsResult:
    file_name: str
    total_parsed: int
    created_count: int
    updated_count: int
    rejected_count: int = 0
    rejected_details: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class UpsertDailyCapacityCommand:
    dia_semana: int | None = None
    fecha_especifica: date | None = None
    max_horas: float = 4.0
    max_sesiones: int = 4
    duracion_min_min: int = 30
    duracion_max_min: int = 120
    descanso_min: int = 15
    max_consecutivas: int = 2
    es_dia_descanso: bool = False
    reserva_libre_min: int = 60


@dataclass(frozen=True, slots=True)
class DailyLoadSettingsSnapshot:
    """Instantanea pura (sin dependencias de infraestructura) de reglas de carga diaria."""

    max_daily_work_hours: float = 4.0
    max_daily_sessions: int = 4
    min_session_minutes: int = 30
    max_session_minutes: int = 120
    break_between_sessions_minutes: int = 15
    max_consecutive_sessions: int = 2
    reserved_free_buffer_minutes: int = 60
    rest_days: tuple[str, ...] = ("sunday",)
    preferred_study_windows: tuple[tuple[str, str], ...] = (("08:00", "12:00"), ("14:00", "18:00"))
    day_start_hhmm: str = "06:00"
    day_end_hhmm: str = "22:00"
    timezone_name: str = "America/Bogota"
    include_external_sync: bool = True


@dataclass(frozen=True, slots=True)
class CalendarScheduleOption:
    horario_id: int
    nombre: str
    periodo_codigo: str
    tipo_estado: str


@dataclass(frozen=True, slots=True)
class CalendarRangeSnapshot:
    start_day: date
    end_day: date
    active_schedule_name: str
    active_period_code: str
    occurrences: tuple[CalendarOccurrence, ...]
    daily_summaries: tuple[DailyAvailabilitySummary, ...]
    capacity_overrides: tuple[CapacidadDiaria, ...]
    active_schedule_id: int | None = None
    active_schedule_status: str = ""
    available_schedules: tuple[CalendarScheduleOption, ...] = ()


@dataclass(frozen=True, slots=True)
class DashboardOverviewSnapshot:
    active_period_label: str
    active_schedule_label: str
    today_date: date
    today_summary: DailyAvailabilitySummary
    weekly_summaries: tuple[DailyAvailabilitySummary, ...]
    upcoming_classes: tuple[CalendarOccurrence, ...]
    today_agenda: tuple[CalendarOccurrence, ...]
    sample_load_balance: LoadBalanceResult | None = None
