"""Entidades y objetos de valor del dominio para Calendario, Disponibilidad y Carga Diaria (Fase 3)."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime

from nexora.domain.enums.domain_enums import CalendarEventType, DailyLoadWarningCode


@dataclass(frozen=True, slots=True)
class EventoCalendario:
    """Evento unificado del calendario (clase, personal, bloqueo, .ics o sesion de trabajo)."""

    id: int | None
    usuario_id: int
    tipo_evento: CalendarEventType
    titulo: str
    inicio_utc: datetime
    fin_utc: datetime
    descripcion: str = ""
    ubicacion_texto: str = ""
    todo_el_dia: bool = False
    bloquea_disponibilidad: bool = True
    referencia_entidad_id: int | None = None
    recurrencia_rrule: str | None = None
    exdates: tuple[date, ...] = ()
    recurrencia_padre_id: int | None = None
    recurrence_instance_date: date | None = None
    external_uid: str | None = None
    color_hex: str | None = None
    editado_localmente: bool = False
    eliminado_localmente: bool = False
    is_cancelled: bool = False
    parent_external_uid: str | None = None
    legacy_external_uids: tuple[str, ...] = ()
    legacy_parent_external_uids: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class CalendarOccurrence:
    """Instancia materializada de un evento en una fecha concreta en zona horaria local."""

    occurrence_key: str
    source_event_id: int | None
    tipo_evento: CalendarEventType
    titulo: str
    descripcion: str
    ubicacion_texto: str
    inicio_local: datetime
    fin_local: datetime
    inicio_utc: datetime
    fin_utc: datetime
    instance_date: date
    todo_el_dia: bool
    bloquea_disponibilidad: bool
    is_recurring: bool = False
    is_rescheduled_exception: bool = False
    is_virtual_class: bool = False
    referencia_entidad_id: int | None = None
    color_hex: str = "#2563EB"
    original_inicio_local: datetime | None = None
    original_fin_local: datetime | None = None
    is_continuation_segment: bool = False

    @property
    def effective_inicio_local(self) -> datetime:
        """Inicio real de la ocurrencia (preserva el inicio original en segmentos divididos por dia)."""
        return self.original_inicio_local if self.original_inicio_local is not None else self.inicio_local

    @property
    def effective_fin_local(self) -> datetime:
        """Fin real de la ocurrencia (preserva el fin original en segmentos divididos por dia)."""
        return self.original_fin_local if self.original_fin_local is not None else self.fin_local


@dataclass(frozen=True, slots=True)
class CapacidadDiaria:
    """Regla de excepcion de capacidad diaria por dia de semana (1..7) o fecha puntual."""

    id: int | None
    usuario_id: int
    dia_semana: int | None = None  # 1=Lun .. 7=Dom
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
class StudyTimeWindow:
    """Ventana horaria preferida para estudio/trabajo (minutos desde medianoche 0..1440)."""

    start_min: int
    end_min: int


@dataclass(frozen=True, slots=True)
class EffectiveDailyPolicy:
    """Politica efectiva de carga diaria resuelta para una fecha concreta."""

    fecha: date
    max_daily_work_hours: float
    max_daily_sessions: int
    min_session_minutes: int
    max_session_minutes: int
    break_between_sessions_minutes: int
    max_consecutive_sessions: int
    reserved_free_buffer_minutes: int
    es_dia_descanso: bool
    day_start_min: int = 360  # 06:00
    day_end_min: int = 1320  # 22:00
    preferred_study_windows: tuple[StudyTimeWindow, ...] = field(
        default_factory=lambda: (
            StudyTimeWindow(480, 720),
            StudyTimeWindow(840, 1080),
        )
    )
    override_source: str = "global"  # global | weekday | date


@dataclass(frozen=True, slots=True)
class FreeSlot:
    """Bloque libre disponible en una fecha tras aplicar jerarquia de disponibilidad."""

    fecha: date
    inicio_min: int
    fin_min: int
    inicio_local: datetime
    fin_local: datetime
    duracion_min: int
    in_preferred_window: bool
    usable_for_work: bool


@dataclass(frozen=True, slots=True)
class DailyLoadWarning:
    """Advertencia estructurada cuando se alcanza un limite de carga o disponibilidad."""

    code: DailyLoadWarningCode
    fecha: date
    message: str
    alternatives: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class DailyAvailabilitySummary:
    """Resumen completo de disponibilidad, ocupacion y limites de un dia."""

    fecha: date
    policy: EffectiveDailyPolicy
    class_minutes: int
    personal_blocking_minutes: int
    ics_blocking_minutes: int
    work_session_minutes: int
    work_session_count: int
    raw_free_minutes: int
    usable_free_minutes: int
    remaining_work_capacity_minutes: int
    remaining_session_slots: int
    occupancy_percent: float
    occurrences: tuple[CalendarOccurrence, ...]
    free_slots: tuple[FreeSlot, ...]
    warnings: tuple[DailyLoadWarning, ...]


@dataclass(frozen=True, slots=True)
class SlotProposal:
    """Propuesta determinista de sesion de trabajo sobre un hueco valido."""

    fecha: date
    inicio_min: int
    fin_min: int
    inicio_local: datetime
    fin_local: datetime
    duracion_min: int
    in_preferred_window: bool


@dataclass(frozen=True, slots=True)
class LoadBalanceResult:
    """Resultado de asignar bloques de trabajo respetando los 6 niveles de disponibilidad."""

    requested_minutes: int
    scheduled_minutes: int
    remaining_unscheduled_minutes: int
    proposals: tuple[SlotProposal, ...]
    warnings: tuple[DailyLoadWarning, ...]

    @property
    def is_complete(self) -> bool:
        return self.remaining_unscheduled_minutes <= 0
