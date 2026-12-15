"""Comandos y DTOs de la capa Application para el modulo Tasks (SIGA — Fase 4)."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, time
from pathlib import Path

from nexora.application.dto.calendar_dto import DailyLoadSettingsSnapshot
from nexora.domain.entities.calendar import DailyLoadWarning
from nexora.domain.entities.tasks import (
    Actividad,
    MarginCalculationResult,
    MarginPolicyTable,
    PlanDesarrollo,
    VersionPlan,
)
from nexora.domain.enums.domain_enums import (
    AttachmentStorageMode,
    JourneyStatus,
    StateChangeOrigin,
    TaskCategory,
    TaskPriority,
    TaskStatus,
)


@dataclass(frozen=True, slots=True)
class CreateActivityCommand:
    nombre: str
    fecha_entrega: date
    asignatura_id: int | None = None
    objetivos: str = ""
    categoria: TaskCategory = TaskCategory.TALLER
    prioridad: TaskPriority = TaskPriority.NORMAL
    hora_entrega: time | None = None
    tiempo_estimado_min: int = 90
    notas: str = ""
    duracion_sesion_preferida_min: int | None = None
    subtareas_iniciales: tuple[str, ...] = ()
    adjunto_inicial_path: Path | None = None
    adjunto_inicial_modo: AttachmentStorageMode = AttachmentStorageMode.COPIA_GESTIONADA
    timezone_name: str = "America/Bogota"


@dataclass(frozen=True, slots=True)
class UpdateActivityCommand:
    activity_id: int
    nombre: str
    fecha_entrega: date
    asignatura_id: int | None = None
    objetivos: str = ""
    categoria: TaskCategory = TaskCategory.TALLER
    prioridad: TaskPriority = TaskPriority.NORMAL
    hora_entrega: time | None = None
    tiempo_estimado_min: int = 90
    notas: str = ""
    duracion_sesion_preferida_min: int | None = None
    timezone_name: str = "America/Bogota"


@dataclass(frozen=True, slots=True)
class ChangeActivityStatusCommand:
    activity_id: int
    new_status: TaskStatus
    confirmed_by_user: bool = False
    origin: StateChangeOrigin = StateChangeOrigin.MANUAL
    nota: str = ""


@dataclass(frozen=True, slots=True)
class AddAttachmentCommand:
    actividad_id: int
    source_path: Path
    modo: AttachmentStorageMode = AttachmentStorageMode.COPIA_GESTIONADA


@dataclass(frozen=True, slots=True)
class GeneratePlanCommand:
    actividad_id: int
    daily_load: DailyLoadSettingsSnapshot = field(default_factory=DailyLoadSettingsSnapshot)
    margin_table: MarginPolicyTable = field(default_factory=MarginPolicyTable)
    override_margin_days: int | None = None
    motivo_cambio: str = "Plan inicial determinista (SIGA)"
    reference_today: date | None = None
    use_ai: bool = False
    attachment_context_text: str = ""


@dataclass(frozen=True, slots=True)
class PlanOperationResult:
    actividad: Actividad
    plan: PlanDesarrollo
    version: VersionPlan
    margin_info: MarginCalculationResult
    sessions_created: int
    warnings: tuple[DailyLoadWarning, ...] = ()
    margin_was_relaxed: bool = False
    esfuerzo_estimado_min: int = 0
    esfuerzo_programado_min: int = 0
    esfuerzo_ejecutado_min: int = 0
    esfuerzo_pendiente_min: int = 0
    esfuerzo_sin_horario_min: int = 0
    ai_used: bool = False
    ai_notes: str = ""


@dataclass(frozen=True, slots=True)
class ReorganizePlanCommand:
    actividad_id: int
    motivo_cambio: str = "Reorganización determinista de plan de desarrollo"
    daily_load: DailyLoadSettingsSnapshot = field(default_factory=DailyLoadSettingsSnapshot)
    margin_table: MarginPolicyTable = field(default_factory=MarginPolicyTable)
    override_margin_days: int | None = None
    completed_instruction_ids: tuple[int, ...] = ()
    completed_journey_ids: tuple[int, ...] = ()
    extra_logged_minutes: int = 0
    extra_logged_jornada_id: int | None = None
    extra_notes: str = ""
    reference_today: date | None = None
    use_ai: bool = False


@dataclass(frozen=True, slots=True)
class UpdateJourneyProgressCommand:
    jornada_id: int
    estado: JourneyStatus
    notas: str | None = None
    tiempo_real_delta_min: int = 0
    auto_start_activity: bool = True


@dataclass(frozen=True, slots=True)
class ExportPlanPdfCommand:
    actividad_id: int
    version_id: int | None = None
    output_path: Path | None = None
    output_dir: Path | None = None
    page_format: str = "LETTER"
    timezone_name: str = "America/Bogota"
    include_schedule_table: bool = True
    include_version_history: bool = True
    include_historical_watermark: bool = True
