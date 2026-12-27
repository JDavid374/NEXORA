"""Entidades puras de dominio para Fase 5: Intelligence, Productividad, What-If e IA desacoplada."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime

from nexora.domain.enums.domain_enums import (
    AIMode,
    RecommendationCategory,
    RecommendationPriority,
    RecommendationStatus,
)


@dataclass(slots=True)
class Recomendacion:
    """Recomendacion proactiva generada por el motor determinista (opcionalmente enriquecida con IA)."""

    id: int | None
    clave_dedup: str
    categoria: RecommendationCategory
    prioridad: RecommendationPriority
    titulo: str
    explicacion: str
    motivo_estructurado: dict[str, object] = field(default_factory=dict)
    accion_sugerida: str = ""
    accion_tipo: str = ""  # open_activity | generate_plan | reorganize_plan | open_calendar | open_schedule
    accion_payload: dict[str, object] = field(default_factory=dict)
    estado: RecommendationStatus = RecommendationStatus.ACTIVA
    enriquecida_con_ia: bool = False
    creada_en: datetime | None = None
    actualizada_en: datetime | None = None


@dataclass(frozen=True, slots=True)
class DailyProductivityPoint:
    fecha: date
    dia_label: str
    horas_clase: float
    horas_planificadas: float
    horas_reales: float
    horas_eventos: float
    ocupacion_pct: float


@dataclass(frozen=True, slots=True)
class SubjectProductivityPoint:
    asignatura_label: str
    actividades_total: int
    actividades_completadas: int
    minutos_estimados: int
    minutos_registrados: int
    progreso_pct: float


@dataclass(frozen=True, slots=True)
class ProductivityAnalytics:
    """Analitica real de productividad calculada 100% desde SQLite (offline)."""

    rango_inicio: date
    rango_fin: date
    horas_clase_semana: float
    horas_estudio_planificadas: float
    horas_estudio_reales: float
    sesiones_totales: int
    sesiones_completadas: int
    tasa_cumplimiento_sesiones_pct: float
    actividades_pendientes: int
    actividades_en_desarrollo: int
    actividades_vencidas: int
    actividades_completadas: int
    distribucion_diaria: tuple[DailyProductivityPoint, ...] = ()
    distribucion_asignaturas: tuple[SubjectProductivityPoint, ...] = ()


@dataclass(frozen=True, slots=True)
class WhatIfDayDelta:
    fecha: date
    dia_label: str
    ocupacion_antes_pct: float
    ocupacion_despues_pct: float
    libre_util_antes_min: int
    libre_util_despues_min: int
    advertencias_nuevas: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class WhatIfScenarioRequest:
    """Escenario hipotetico aislado en memoria (cero mutacion en BD hasta aprobar)."""

    scenario_type: str  # "swap_group" | "move_deadline" | "insert_hypothetical_activity"
    # Para swap_group:
    horario_id: int | None = None
    old_group_id: int | None = None
    new_group_id: int | None = None
    # Para move_deadline:
    actividad_id: int | None = None
    new_fecha_entrega: date | None = None
    # Para insert_hypothetical_activity:
    hypothetical_nombre: str = ""
    hypothetical_fecha_entrega: date | None = None
    hypothetical_minutos: int = 120
    reference_today: date | None = None


@dataclass(frozen=True, slots=True)
class WhatIfScenarioResult:
    """Impacto simulado antes vs. despues sin tocar SQLite."""

    scenario_type: str
    resumen: str
    es_factible: bool
    puede_aplicarse: bool
    conflictos_nuevos: tuple[str, ...] = ()
    advertencias: tuple[str, ...] = ()
    sesiones_programables_min: int = 0
    esfuerzo_sin_horario_min: int = 0
    cambio_ocupacion_promedio_pct: float = 0.0
    cambio_libre_util_total_min: int = 0
    deltas_diarios: tuple[WhatIfDayDelta, ...] = ()


@dataclass(frozen=True, slots=True)
class AIWorkloadEstimate:
    """Estimacion estructurada de carga academica real y esfuerzo en minutos."""

    minutos_estimados: int
    complejidad: str  # "baja" | "media" | "alta"
    jornadas_sugeridas: int
    justificacion: str
    origen: str  # "ia" | "determinista"
    tokens_usados: int = 0


@dataclass(frozen=True, slots=True)
class AIStageProposal:
    titulo: str
    descripcion: str
    resultado_esperado: str
    jornadas: tuple[AIJourneyProposal, ...] = ()


@dataclass(frozen=True, slots=True)
class AIJourneyProposal:
    titulo: str
    duracion_estimada_min: int
    resultado_esperado: str
    instrucciones: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class AIPlanProposal:
    objetivo_general: str
    minutos_estimados: int
    complejidad: str
    etapas: tuple[AIStageProposal, ...]
    origen: str = "ia"
    tokens_usados: int = 0


@dataclass(frozen=True, slots=True)
class AIReplanSuggestion:
    resumen_diagnostico: str
    acciones_sugeridas: tuple[str, ...]
    ajuste_instrucciones: dict[str, tuple[str, ...]] = field(default_factory=dict)
    tokens_usados: int = 0


@dataclass(frozen=True, slots=True)
class AITokenUsageSnapshot:
    anio_mes: str
    tokens_usados_mes: int
    limite_mensual: int
    porcentaje_usado: float
    limite_alcanzado: bool
    llamadas_mes: int


@dataclass(frozen=True, slots=True)
class AIConnectionTestResult:
    ok: bool
    mode: AIMode
    provider: str
    endpoint_checked: str
    status_code: int | None
    message: str
    models_detected: tuple[str, ...] = ()
    tokens_consumed: int = 0
