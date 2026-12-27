"""DTOs y comandos de la capa Application para el generador y editor de horarios (Fase 2)."""

from __future__ import annotations

import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from nexora.domain.entities.schedule import (
    CandidateGroup,
    ConflictDetail,
    ForbiddenTimeWindow,
    GroupOverride,
    Horario,
    ScheduleAlternative,
    SchedulePreferences,
    VersionHorario,
)
from nexora.domain.enums.domain_enums import ScheduleStatus


@dataclass(slots=True)
class GenerateSchedulesCommand:
    preferences: SchedulePreferences
    cancel_event: threading.Event | None = None


@dataclass(slots=True)
class SaveAlternativeAsScheduleCommand:
    periodo_id: int
    nombre: str
    alternative: ScheduleAlternative
    preferences_snapshot: dict[str, Any] = field(default_factory=dict)
    tipo_estado: ScheduleStatus = ScheduleStatus.PLANIFICADO
    existing_horario_id: int | None = None
    overrides: dict[int, GroupOverride] = field(default_factory=dict)
    allow_conflicts: bool = False


@dataclass(frozen=True, slots=True)
class PendingManualGroupSpec:
    """Especificacion temporal en memoria de una asignatura manual aun no confirmada en SQLite."""

    temp_group_id: int
    codigo: str
    nombre: str
    grupo_codigo: str
    sessions_spec: tuple[tuple[int, int, int], ...] = ()
    docente_nombre: str = ""
    ubicacion_nombre: str = ""


@dataclass(slots=True)
class PreviewScheduleEditCommand:
    periodo_id: int
    group_ids: list[int]
    min_gap_between_classes_minutes: int = 0
    campus_transition_buffer_minutes: int = 30
    excluded_days: list[int] = field(default_factory=list)
    hard_start_min: int | None = None
    hard_end_min: int | None = None
    forbidden_windows: list[ForbiddenTimeWindow] = field(default_factory=list)
    pending_manual_groups: list[PendingManualGroupSpec] = field(default_factory=list)


@dataclass(slots=True)
class EditPreviewResult:
    is_valid: bool
    grupos: list[CandidateGroup]
    conflicts: list[ConflictDetail]
    suggested_replacements: dict[str, list[CandidateGroup]] = field(default_factory=dict)


@dataclass(slots=True)
class CommitScheduleEditCommand:
    horario_id: int
    group_ids: list[int]
    overrides: dict[int, GroupOverride] = field(default_factory=dict)
    nuevo_estado: ScheduleStatus | None = None
    motivo_nota: str = "Edición manual de horario"
    allow_conflicts: bool = False
    min_gap_between_classes_minutes: int = 0
    campus_transition_buffer_minutes: int = 30
    excluded_days: list[int] = field(default_factory=list)
    hard_start_min: int | None = None
    hard_end_min: int | None = None
    forbidden_windows: list[ForbiddenTimeWindow] = field(default_factory=list)
    pending_manual_groups: list[PendingManualGroupSpec] = field(default_factory=list)


@dataclass(slots=True)
class SavedScheduleResult:
    horario: Horario
    version: VersionHorario


@dataclass(slots=True)
class ExportSchedulePdfCommand:
    horario_id: int
    version_id: int | None = None
    output_path: Path | None = None
    output_dir: Path | None = None
    page_format: str = "LETTER"
    timezone_name: str = "America/Bogota"


@dataclass(frozen=True, slots=True)
class ParsedImportedSession:
    """Sesion horaria normalizada extraida de un PDF de horario (Academusoft o NEXORA)."""

    dia_semana: int
    hora_inicio_min: int
    hora_fin_min: int
    ubicacion_nombre: str = "NREF"
    docente_identificacion: str = ""
    docente_nombre: str = ""


@dataclass(frozen=True, slots=True)
class ParsedImportedSubjectGroup:
    """Asignatura + grupo + sesiones extraidos desde un PDF de horario."""

    asignatura_codigo: str
    asignatura_nombre: str
    codigo_canonico: str
    sesiones: tuple[ParsedImportedSession, ...] = ()


@dataclass(frozen=True, slots=True)
class ParsedSchedulePdfDocument:
    """Resultado estructurado del parser de horarios PDF (Academusoft Horario Estudiante / NEXORA)."""

    source_format: str  # "academusoft_student_schedule" | "nexora_schedule_matrix"
    titulo_sugerido: str
    programa: str = ""
    periodo_codigo: str = ""
    estudiante_nombre: str = ""
    grupos: tuple[ParsedImportedSubjectGroup, ...] = ()
    warnings: tuple[str, ...] = ()


@dataclass(slots=True)
class ImportScheduleFromPdfCommand:
    pdf_path: Path
    periodo_id: int | None = None
    nombre_horario: str = ""
    tipo_estado: ScheduleStatus = ScheduleStatus.PLANIFICADO


@dataclass(slots=True)
class ImportScheduleFromPdfResult:
    horario: Horario
    version: VersionHorario
    source_format: str
    imported_subjects_count: int
    imported_sessions_count: int
    matched_existing_groups_count: int
    created_groups_count: int
    warnings: tuple[str, ...] = ()
