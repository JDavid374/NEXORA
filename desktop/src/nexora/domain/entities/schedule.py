"""Entidades y modelos puros de dominio para generacion, edicion y versionado de horarios."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime

from nexora.domain.enums.domain_enums import (
    FeasibilityStatus,
    GroupCategory,
    LocationZone,
    ScheduleStatus,
    SolverTerminationStatus,
    TeacherPreferenceLevel,
)


def format_minutes_hhmm(minutes: int) -> str:
    """Formatea minutos desde medianoche en formato HH:MM (24h)."""
    clamped = max(0, min(1440, int(minutes)))
    hours, mins = divmod(clamped, 60)
    return f"{hours:02d}:{mins:02d}"


@dataclass(frozen=True, slots=True)
class ForbiddenTimeWindow:
    """Franja horaria estrictamente prohibida (restriccion dura)."""

    hora_inicio_min: int
    hora_fin_min: int
    dia_semana: int | None = None  # None = aplica a todos los dias; 1..7 = dia especifico
    etiqueta: str = ""

    def __post_init__(self) -> None:
        if not (0 <= self.hora_inicio_min < self.hora_fin_min <= 1440):
            raise ValueError(
                f"Franja prohibida invalida: {self.hora_inicio_min}-{self.hora_fin_min}"
            )
        if self.dia_semana is not None and not (1 <= self.dia_semana <= 7):
            raise ValueError(f"Dia de semana invalido en franja prohibida: {self.dia_semana}")


@dataclass(frozen=True, slots=True)
class TeacherPreference:
    """Preferencia de docente para una asignatura objetivo."""

    asignatura_codigo: str
    docente_identificacion: str
    docente_nombre: str
    nivel: TeacherPreferenceLevel = TeacherPreferenceLevel.PREFERIDO


@dataclass(slots=True)
class SchedulePreferences:
    """Configuracion completa de restricciones duras y preferencias blandas para HiGHS MILP."""

    periodo_id: int
    asignaturas_codigos: list[str]
    docentes_preferidos: list[TeacherPreference] = field(default_factory=list)
    accept_inferred_teachers: bool = True
    min_inferred_confidence: str = "alta"  # confirmada_solo | alta | media

    # --- Restricciones duras (100% garantizadas) ---
    exclude_regional: bool = True
    exclude_admin: bool = True
    excluded_days: list[int] = field(default_factory=lambda: [7])  # 7 = Domingo
    hard_start_min: int | None = None
    hard_end_min: int | None = None
    forbidden_windows: list[ForbiddenTimeWindow] = field(default_factory=list)
    min_gap_between_classes_minutes: int = 0
    campus_transition_buffer_minutes: int = 30

    # --- Reglas especificas UPC08 (Deporte) y UPC09 (Cultura - Bellas Artes) ---
    upc09_exclusive_day: bool = True
    selected_disciplines: dict[str, list[str]] = field(default_factory=dict)

    # --- Plan B adaptativo y priorizacion de grupos ---
    preferred_group_ids: list[int] = field(default_factory=list)
    locked_group_ids: list[int] = field(default_factory=list)
    excluded_group_ids: list[int] = field(default_factory=list)

    # --- Preferencias blandas (ponderadas, nunca fuerzan infactibilidad) ---
    soft_start_min: int | None = 360  # 06:00
    soft_end_min: int | None = 1200  # 20:00
    avoid_saturdays: bool = True
    avoid_saturdays_weight: int = 60
    prefer_compact_schedule: bool = True
    preferred_attendance_days: int = 5
    max_daily_academic_hours: float = 8.0

    # --- Control de solver ---
    max_alternatives: int = 5
    time_limit_seconds: float = 5.0


@dataclass(frozen=True, slots=True)
class CandidateSession:
    """Sesion de clase normalizada para evaluacion de cruces, MILP y exportacion PDF."""

    sesion_id: int
    grupo_id: int
    asignatura_codigo: str
    asignatura_nombre: str
    codigo_canonico: str
    categoria_grupo: GroupCategory
    disciplina_detectada: str | None
    dia_semana: int
    hora_inicio_min: int
    hora_fin_min: int
    hora_texto_raw: str
    fecha_inicio: date | None
    fecha_fin: date | None
    ubicacion_canonica: str
    zona_sede: LocationZone
    es_nref: bool
    docentes_oficiales: tuple[str, ...] = ()
    docente_ids_oficiales: tuple[str, ...] = ()
    docente_inferido_nombre: str | None = None
    docente_inferido_id: str | None = None
    inferencia_confianza: str | None = None
    inferencia_validada: bool = False


@dataclass(frozen=True, slots=True)
class CandidateGroup:
    """Grupo elegible del periodo objetivo con sus sesiones y metadatos de inferencia."""

    grupo_id: int
    periodo_id: int
    asignatura_id: int
    asignatura_codigo: str
    asignatura_nombre: str
    codigo_canonico: str
    categoria_grupo: GroupCategory
    disciplina_detectada: str | None
    activo_en_ultima_oferta: bool
    sesiones: tuple[CandidateSession, ...]
    docente_inferido_nombre: str | None = None
    docente_inferido_id: str | None = None
    inferencia_confianza: str | None = None
    inferencia_estado: str | None = None
    ubicacion_inferida_nombre: str | None = None
    ubicacion_inferida_zona: LocationZone | None = None
    disciplina_inferida: str | None = None
    es_override_manual: bool = False

    @property
    def days(self) -> frozenset[int]:
        return frozenset(s.dia_semana for s in self.sesiones)

    @property
    def total_weekly_minutes(self) -> int:
        return sum(max(0, s.hora_fin_min - s.hora_inicio_min) for s in self.sesiones)


@dataclass(frozen=True, slots=True)
class ConflictDetail:
    """Detalle estructurado de un conflicto horario o violacion de restriccion dura."""

    tipo: str  # SOLAPAMIENTO_HORARIO | BUFFER_ZONA | DIA_EXCLUIDO | FRANJA_PROHIBIDA | RANGO_DURO
    asignatura_a: str
    grupo_a: str
    asignatura_b: str | None
    grupo_b: str | None
    dia_semana: int
    franja_texto: str
    mensaje: str


@dataclass(frozen=True, slots=True)
class ScheduleSolveOutcome:
    """Resultado estructurado del solver separando las 5 dimensiones ortogonales del Plan Maestro."""

    termination_status: SolverTerminationStatus
    has_incumbent_solution: bool
    feasibility_status: FeasibilityStatus
    is_proven_optimal: bool
    mip_relative_gap: float | None
    solve_time_ms: float
    ui_status_label: str
    ui_detail_message: str


@dataclass(frozen=True, slots=True)
class InfeasibilitySuggestion:
    """Sugerencia accionable en 1 clic ante infactibilidad o sacrificio de grupo preferido."""

    codigo_accion: str
    mensaje_problema: str
    sugerencia_texto: str
    parametros: dict[str, object] = field(default_factory=dict)


@dataclass(slots=True)
class ScheduleAlternative:
    """Alternativa de horario producida por HiGHS MILP (completa o parcial)."""

    rank: int
    grupos: list[CandidateGroup]
    outcome: ScheduleSolveOutcome
    puntaje_compatibilidad: float
    es_parcial: bool = False
    asignaturas_no_ubicadas: list[str] = field(default_factory=list)
    sacrificios: list[str] = field(default_factory=list)
    resumen_explicable: str = ""
    metricas: dict[str, float | int | bool] = field(default_factory=dict)
    sugerencias_accion: list[InfeasibilitySuggestion] = field(default_factory=list)


@dataclass(slots=True)
class ScheduleGenerationResult:
    """Resultado consolidado de la generacion Top-K (o recuperacion parcial ante infactibilidad)."""

    outcome: ScheduleSolveOutcome
    alternativas: list[ScheduleAlternative] = field(default_factory=list)
    diagnostico_conflictos: list[str] = field(default_factory=list)
    sugerencias_correccion: list[InfeasibilitySuggestion] = field(default_factory=list)
    total_solve_time_ms: float = 0.0


@dataclass(slots=True)
class GroupOverride:
    """Ajuste manual o estado de fijacion (matriculado) de un grupo dentro de una VersionHorario."""

    grupo_id: int
    docente_override: str | None = None
    ubicacion_override: str | None = None
    notas: str | None = None
    es_fijado_matriculado: bool = False


@dataclass(slots=True)
class VersionHorario:
    """Instantanea inmutable de una version de horario guardada en SQLite."""

    id: int | None
    horario_id: int
    numero_version: int
    termination_status: SolverTerminationStatus
    feasibility_status: FeasibilityStatus
    is_proven_optimal: bool
    mip_relative_gap: float | None
    puntaje_optimizacion: float
    es_parcial: bool
    sacrificios: list[str] = field(default_factory=list)
    preferencias_usadas: dict[str, object] = field(default_factory=dict)
    grupos: list[CandidateGroup] = field(default_factory=list)
    overrides: dict[int, GroupOverride] = field(default_factory=dict)
    creado_en: datetime | None = None


@dataclass(slots=True)
class Horario:
    """Entidad raiz de horario universitario versionado (Planificado / Matriculado / Archivado)."""

    id: int | None
    usuario_id: int
    periodo_id: int
    periodo_codigo: str
    nombre: str
    tipo_estado: ScheduleStatus
    version_activa_id: int | None = None
    versiones_count: int = 0
    creado_en: datetime | None = None
    actualizado_en: datetime | None = None
