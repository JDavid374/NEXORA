"""Entidades puras del dominio para Tasks (metodologia SIGA), planes versionados y trazabilidad."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from nexora.domain.enums.domain_enums import (
    AttachmentStorageMode,
    JourneyStatus,
    OverdueStatus,
    PlanGenerationOrigin,
    StateChangeOrigin,
    TaskCategory,
    TaskPriority,
    TaskStatus,
    WorkSessionStatus,
)


def compute_overdue_status(
    fecha_entrega: date,
    hora_entrega: time | None = None,
    *,
    now_local: datetime | None = None,
    timezone_name: str = "America/Bogota",
    soon_threshold_hours: int = 48,
) -> OverdueStatus:
    """Calcula indicador independiente de vencimiento usando reloj local (America/Bogota).

    Regla critica: `overdue_status` es 100% independiente de `Actividad.estado`
    (`pendiente` / `en_desarrollo` / `finalizado`).
    """
    tz = ZoneInfo(timezone_name)
    now = (
        now_local.astimezone(tz)
        if now_local is not None and now_local.tzinfo is not None
        else (now_local.replace(tzinfo=tz) if now_local is not None else datetime.now(tz))
    )
    deadline_time = hora_entrega if hora_entrega is not None else time(23, 59)
    deadline_dt = datetime.combine(fecha_entrega, deadline_time, tzinfo=tz)
    if now > deadline_dt:
        return OverdueStatus.VENCIDA
    if (deadline_dt - now) <= timedelta(hours=max(1, soon_threshold_hours)):
        return OverdueStatus.POR_VENCER
    return OverdueStatus.A_TIEMPO


@dataclass(frozen=True, slots=True)
class SubtareaActividad:
    id: int | None
    actividad_id: int
    orden: int
    titulo: str
    completada: bool = False


@dataclass(frozen=True, slots=True)
class AdjuntoActividad:
    id: int | None
    actividad_id: int
    modo_almacenamiento: AttachmentStorageMode
    ruta_relativa: str
    nombre_original: str
    tamano_bytes: int
    sha256: str
    creado_en: datetime | None = None


@dataclass(frozen=True, slots=True)
class HistorialEstado:
    id: int | None
    entidad_tipo: str  # actividad | jornada | sesion
    entidad_id: int
    estado_anterior: str
    estado_nuevo: str
    origen: StateChangeOrigin = StateChangeOrigin.MANUAL
    nota: str = ""
    registrado_at: datetime | None = None


@dataclass(frozen=True, slots=True)
class InstruccionPlan:
    id: int | None
    jornada_id: int
    orden: int
    contenido: str
    completada: bool = False


@dataclass(frozen=True, slots=True)
class SesionTrabajo:
    id: int | None
    jornada_id: int
    evento_calendario_id: int | None
    inicio_utc: datetime
    fin_utc: datetime
    duracion_min: int
    estado: WorkSessionStatus = WorkSessionStatus.PROGRAMADA
    tiempo_real_min: int = 0

    @property
    def es_registro_fuera_calendario(self) -> bool:
        """True cuando representa tiempo trabajado fuera de un bloque programado en calendario."""
        return self.evento_calendario_id is None and self.estado == WorkSessionStatus.COMPLETADA


@dataclass(frozen=True, slots=True)
class RegistroTiempoTrabajo:
    """Registro independiente y auditable de tiempo ejecutado sin intervalos sinteticos (A5-02/A5-04)."""

    id: int | None
    actividad_id: int
    minutos: int
    origen: str = "fuera_calendario"
    version_plan_id: int | None = None
    jornada_id: int | None = None
    sesion_id: int | None = None
    registrado_at: datetime | None = None
    nota: str = ""


@dataclass(frozen=True, slots=True)
class JornadaPlan:
    id: int | None
    version_plan_id: int
    etapa_id: int | None
    orden: int
    titulo: str
    fecha_sugerida: date | None
    duracion_estimada_min: int
    resultado_esperado: str = ""
    estado: JourneyStatus = JourneyStatus.PENDIENTE
    notas: str = ""
    completada_at: datetime | None = None
    tiempo_real_min: int = 0
    instrucciones: tuple[InstruccionPlan, ...] = ()
    sesiones: tuple[SesionTrabajo, ...] = ()
    registros_tiempo: tuple[RegistroTiempoTrabajo, ...] = ()

    @property
    def esfuerzo_estimado_min(self) -> int:
        return int(self.duracion_estimada_min)

    @property
    def esfuerzo_programado_min(self) -> int:
        """Capacidad futura realmente disponible en sesiones activas no consumidas (A5-03)."""
        if self.estado == JourneyStatus.COMPLETADA:
            return 0
        return sum(
            max(0, int(s.duracion_min) - int(s.tiempo_real_min))
            for s in self.sesiones
            if not s.es_registro_fuera_calendario
            and s.estado in (WorkSessionStatus.PROGRAMADA, WorkSessionStatus.EN_CURSO)
        )

    @property
    def tiempo_fuera_calendario_min(self) -> int:
        return sum(
            int(r.minutos) for r in self.registros_tiempo if r.sesion_id is None
        ) + sum(
            int(s.tiempo_real_min) for s in self.sesiones if s.es_registro_fuera_calendario
        )

    @property
    def tiempo_contabilizado_min(self) -> int:
        return (
            sum(int(s.tiempo_real_min) for s in self.sesiones if not s.es_registro_fuera_calendario)
            + self.tiempo_fuera_calendario_min
        )

    @property
    def esfuerzo_ejecutado_min(self) -> int:
        return int(self.tiempo_real_min)

    @property
    def esfuerzo_pendiente_min(self) -> int:
        if self.estado == JourneyStatus.COMPLETADA:
            return 0
        return max(0, int(self.duracion_estimada_min) - int(self.tiempo_real_min))

    @property
    def esfuerzo_sin_horario_min(self) -> int:
        if self.estado == JourneyStatus.COMPLETADA:
            return 0
        return max(0, self.esfuerzo_pendiente_min - self.esfuerzo_programado_min)


@dataclass(frozen=True, slots=True)
class EtapaPlan:
    id: int | None
    version_plan_id: int
    orden: int
    titulo: str
    descripcion: str = ""
    resultado_esperado: str = ""


@dataclass(frozen=True, slots=True)
class VersionPlan:
    id: int | None
    plan_id: int
    numero_version: int
    version_origen_id: int | None
    motivo_cambio: str
    margen_aplicado_dias: int
    fecha_meta_planificacion: date
    creado_en: datetime | None = None
    tiempo_global_aplicado_min: int = 0
    etapas: tuple[EtapaPlan, ...] = ()
    jornadas: tuple[JornadaPlan, ...] = ()

    @property
    def esfuerzo_estimado_min(self) -> int:
        return sum(j.esfuerzo_estimado_min for j in self.jornadas) + int(
            self.tiempo_global_aplicado_min
        )

    @property
    def esfuerzo_programado_min(self) -> int:
        return sum(j.esfuerzo_programado_min for j in self.jornadas)

    @property
    def esfuerzo_ejecutado_min(self) -> int:
        return sum(j.esfuerzo_ejecutado_min for j in self.jornadas) + int(
            self.tiempo_global_aplicado_min
        )

    @property
    def esfuerzo_pendiente_min(self) -> int:
        return sum(j.esfuerzo_pendiente_min for j in self.jornadas)

    @property
    def esfuerzo_sin_horario_min(self) -> int:
        return sum(j.esfuerzo_sin_horario_min for j in self.jornadas)

    @property
    def progreso_porcentaje(self) -> float:
        if not self.jornadas:
            return 0.0
        done = sum(1 for j in self.jornadas if j.estado == JourneyStatus.COMPLETADA)
        return round((done / len(self.jornadas)) * 100.0, 1)


@dataclass(frozen=True, slots=True)
class PlanDesarrollo:
    id: int | None
    actividad_id: int
    objetivo_general: str
    version_vigente_id: int | None
    origen_generacion: PlanGenerationOrigin = PlanGenerationOrigin.PLANTILLA
    versiones: tuple[VersionPlan, ...] = ()

    @property
    def active_version(self) -> VersionPlan | None:
        if not self.versiones:
            return None
        if self.version_vigente_id is not None:
            matched = next((v for v in self.versiones if v.id == self.version_vigente_id), None)
            if matched is not None:
                return matched
        return self.versiones[-1]


@dataclass(frozen=True, slots=True)
class Actividad:
    """Actividad academica o personal independiente de su PlanDesarrollo versionado."""

    id: int | None
    usuario_id: int
    nombre: str
    fecha_entrega: date
    asignatura_id: int | None = None
    asignatura_codigo: str | None = None
    asignatura_nombre: str | None = None
    objetivos: str = ""
    categoria: TaskCategory = TaskCategory.TALLER
    prioridad: TaskPriority = TaskPriority.NORMAL
    estado: TaskStatus = TaskStatus.PENDING
    hora_entrega: time | None = None
    tiempo_estimado_min: int = 90
    tiempo_registrado_min: int = 0
    notas: str = ""
    duracion_sesion_preferida_min: int | None = None
    confirmacion_cierre_at: datetime | None = None
    creado_en: datetime | None = None
    actualizado_en: datetime | None = None
    subtareas: tuple[SubtareaActividad, ...] = ()
    adjuntos: tuple[AdjuntoActividad, ...] = ()
    plan: PlanDesarrollo | None = None
    historial: tuple[HistorialEstado, ...] = ()
    registros_tiempo: tuple[RegistroTiempoTrabajo, ...] = ()

    @property
    def tiempo_global_sin_jornada_min(self) -> int:
        """Minutos registrados directamente sobre la actividad (sin jornada asignada — A5-02)."""
        return sum(int(r.minutos) for r in self.registros_tiempo if r.jornada_id is None)

    @property
    def progreso_porcentaje(self) -> float:
        """Porcentaje de avance real basado en jornadas/instrucciones o estado de cierre."""
        if self.estado == TaskStatus.COMPLETED:
            return 100.0
        active_ver = self.plan.active_version if self.plan is not None else None
        if active_ver is not None:
            return active_ver.progreso_porcentaje
        if self.subtareas:
            done = sum(1 for st in self.subtareas if st.completada)
            return round((done / len(self.subtareas)) * 100.0, 1)
        return 0.0

    def overdue_status(
        self,
        *,
        now_local: datetime | None = None,
        timezone_name: str = "America/Bogota",
    ) -> OverdueStatus:
        return compute_overdue_status(
            self.fecha_entrega,
            self.hora_entrega,
            now_local=now_local,
            timezone_name=timezone_name,
        )


@dataclass(frozen=True, slots=True)
class MarginBand:
    min_days: int
    max_days: int


@dataclass(frozen=True, slots=True)
class MarginPolicyTable:
    over_21_days: MarginBand = field(default_factory=lambda: MarginBand(7, 14))
    days_8_to_21: MarginBand = field(default_factory=lambda: MarginBand(3, 7))
    days_3_to_7: MarginBand = field(default_factory=lambda: MarginBand(1, 2))
    days_1_to_2: MarginBand = field(default_factory=lambda: MarginBand(0, 1))
    same_day: MarginBand = field(default_factory=lambda: MarginBand(0, 0))


@dataclass(frozen=True, slots=True)
class MarginCalculationResult:
    """Separacion estricta de fecha_entrega, margen_seguridad_dias y fecha_meta_planificacion."""

    fecha_entrega: date
    dias_restantes: int
    margen_seguridad_dias: int
    fecha_meta_planificacion: date
    banda_aplicada: str
    es_urgente: bool
    advertencia: str | None = None


@dataclass(frozen=True, slots=True)
class PlanDraftJourney:
    etapa_orden: int
    orden: int
    titulo: str
    duracion_estimada_min: int
    resultado_esperado: str
    instrucciones: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class PlanDraftStage:
    orden: int
    titulo: str
    descripcion: str
    resultado_esperado: str


@dataclass(frozen=True, slots=True)
class PlanDraft:
    objetivo_general: str
    etapas: tuple[PlanDraftStage, ...]
    jornadas: tuple[PlanDraftJourney, ...]
    origen: PlanGenerationOrigin = PlanGenerationOrigin.PLANTILLA


@dataclass(frozen=True, slots=True)
class ExtractedActivityDraft:
    """Resultado de extraccion offline 'Desde archivo'; campos no detectados quedan vacios."""

    source_path: str
    source_name: str
    nombre: str = ""
    objetivos: str = ""
    categoria: TaskCategory | None = None
    fecha_entrega: date | None = None
    hora_entrega: time | None = None
    tiempo_estimado_min: int | None = None
    notas_extraccion: str = ""
