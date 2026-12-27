"""Enumeraciones puras del dominio de NEXORA (sin dependencias externas)."""

from __future__ import annotations

from enum import StrEnum


class ThemeMode(StrEnum):
    SYSTEM = "system"
    LIGHT = "light"
    DARK = "dark"


class EffectiveTheme(StrEnum):
    LIGHT = "light"
    DARK = "dark"


class UiDensity(StrEnum):
    COMPACT = "compact"
    COMFORTABLE = "comfortable"


class ModuleId(StrEnum):
    DASHBOARD = "dashboard"
    PLANNER = "planner"
    TASKS = "tasks"
    SYNC = "sync"
    INTELLIGENCE = "intelligence"
    SETTINGS = "settings"


class NotificationLevel(StrEnum):
    INFO = "info"
    SUCCESS = "success"
    WARNING = "warning"
    ERROR = "error"


class GroupZone(StrEnum):
    CAMPUS = "CAMPUS"
    BELLAS_ARTES = "BELLAS_ARTES"
    DEPORTIVO = "DEPORTIVO"
    REGIONAL = "REGIONAL"
    VIRTUAL_REMOTO = "VIRTUAL_REMOTO"
    ADMINISTRATIVO = "ADMINISTRATIVO"


class TaskPriority(StrEnum):
    LOW = "baja"
    NORMAL = "normal"
    HIGH = "alta"
    CRITICAL = "critica"


class TaskCategory(StrEnum):
    CONSULTA = "consulta"
    TALLER = "taller"
    INVESTIGACION = "investigacion"
    ESTUDIO = "estudio"
    EXPOSICION = "exposicion"
    PROYECTO = "proyecto"
    LECTURA = "lectura"
    PERSONALIZADA = "personalizada"


class TaskStatus(StrEnum):
    PENDING = "pendiente"
    IN_PROGRESS = "en_desarrollo"
    COMPLETED = "finalizado"


class SyncConflictPolicy(StrEnum):
    ASK_USER = "ask_user"
    KEEP_LOCAL = "keep_local"
    KEEP_REMOTE = "keep_remote"


class AIProviderType(StrEnum):
    OPENAI_COMPATIBLE = "openai_compatible"
    GEMINI = "gemini"


class LocationZone(StrEnum):
    CAMPUS_PRINCIPAL = "CAMPUS_PRINCIPAL"
    BELLAS_ARTES = "BELLAS_ARTES"
    DEPORTIVO_INTERNO = "DEPORTIVO_INTERNO"
    PARQUE_LA_VALLENATA = "PARQUE_LA_VALLENATA"
    VIRTUAL = "VIRTUAL"
    SIN_RECURSO = "SIN_RECURSO"


class GroupCategory(StrEnum):
    CAMPUS = "CAMPUS"
    BELLAS_ARTES = "BELLAS_ARTES"
    DEPORTIVO = "DEPORTIVO"
    REGIONAL = "REGIONAL"
    VIRTUAL_REMOTO = "VIRTUAL_REMOTO"
    ADMINISTRATIVO = "ADMINISTRATIVO"


class ExtractionMethod(StrEnum):
    VECTORIAL = "vectorial"
    OCR = "ocr"
    HIBRIDO = "hibrido"


class ReconciliationStatus(StrEnum):
    CONCILIADA = "conciliada"
    NUEVA = "nueva"
    PENDIENTE_REVISION = "pendiente_revision"
    AUSENTE_EN_ULTIMA_OFERTA = "ausente_en_ultima_oferta"


class ConfidenceLevel(StrEnum):
    ALTA = "alta"
    MEDIA = "media"
    BAJA = "baja"
    CONFLICTIVA = "conflictiva"
    SIN_COINCIDENCIA = "sin_coincidencia"


class ValidationStatus(StrEnum):
    SUGERIDA = "sugerida"
    CONFIRMADA = "confirmada"
    RECHAZADA = "rechazada"


class ScheduleStatus(StrEnum):
    PLANIFICADO = "planificado"
    MATRICULADO = "matriculado"
    ARCHIVADO = "archivado"


class TeacherPreferenceLevel(StrEnum):
    PREFERIDO = "preferido"
    ALTERNATIVO = "alternativo"
    INDIFERENTE = "indiferente"


class SolverTerminationStatus(StrEnum):
    OPTIMAL = "OPTIMAL"
    TIME_LIMIT = "TIME_LIMIT"
    ITERATION_LIMIT = "ITERATION_LIMIT"
    MEMORY_LIMIT = "MEMORY_LIMIT"
    INTERRUPTED = "INTERRUPTED"
    INFEASIBLE = "INFEASIBLE"
    UNBOUNDED_OR_INDETERMINATE = "UNBOUNDED_OR_INDETERMINATE"
    SOLVER_ERROR = "SOLVER_ERROR"


class FeasibilityStatus(StrEnum):
    FEASIBLE_COMPLETE = "FEASIBLE_COMPLETE"
    FEASIBLE_PARTIAL = "FEASIBLE_PARTIAL"
    NO_SOLUTION = "NO_SOLUTION"


class CalendarEventType(StrEnum):
    CLASE = "clase"
    SESION_TRABAJO = "sesion_trabajo"
    ENTREGA = "entrega"
    PERSONAL = "personal"
    ICS_IMPORTADO = "ics_importado"
    EXTERNO_SYNC = "externo_sync"


class DailyLoadWarningCode(StrEnum):
    REST_DAY = "rest_day"
    MAX_DAILY_HOURS_EXCEEDED = "max_daily_hours_exceeded"
    MAX_DAILY_SESSIONS_EXCEEDED = "max_daily_sessions_exceeded"
    MAX_CONSECUTIVE_SESSIONS_EXCEEDED = "max_consecutive_sessions_exceeded"
    INSUFFICIENT_FREE_BUFFER = "insufficient_free_buffer"
    NO_AVAILABLE_SLOT = "no_available_slot"
    OUTSIDE_PREFERRED_WINDOW = "outside_preferred_window"


class OverdueStatus(StrEnum):
    A_TIEMPO = "a_tiempo"
    POR_VENCER = "por_vencer"
    VENCIDA = "vencida"


class PlanGenerationOrigin(StrEnum):
    PLANTILLA = "plantilla"
    MANUAL = "manual"
    IA = "ia"


class JourneyStatus(StrEnum):
    PENDIENTE = "pendiente"
    EN_DESARROLLO = "en_desarrollo"
    COMPLETADA = "completada"
    REPROGRAMADA = "reprogramada"


class WorkSessionStatus(StrEnum):
    PROGRAMADA = "programada"
    EN_CURSO = "en_curso"
    COMPLETADA = "completada"
    REPROGRAMADA = "reprogramada"
    CANCELADA = "cancelada"


class AttachmentStorageMode(StrEnum):
    COPIA_GESTIONADA = "copia_gestionada"
    ENLACE_EXTERNO = "enlace_externo"


class StateChangeOrigin(StrEnum):
    MANUAL = "manual"
    AUTOMATICO = "automatico"
    REPLANIFICACION = "replanificacion"
    ASSISGO = "assisgo"


class AIMode(StrEnum):
    """Selector unico mutuamente excluyente de modo IA (Seccion 4.12.4)."""

    DISABLED = "disabled"
    LOCAL_SIDECAR = "local_sidecar"
    CLOUD = "cloud"


class LocalRamProfile(StrEnum):
    """Perfil de RAM para el sidecar local llama-server.exe (Qwen 2.5 GGUF)."""

    AUTO = "auto"
    ECO = "eco"
    STANDARD = "standard"


class CloudAIProvider(StrEnum):
    """Proveedores nube soportados por el adaptador unificado OpenAI-compatible."""

    GEMINI = "gemini"
    OPENAI = "openai"
    GROQ = "groq"
    OPENROUTER = "openrouter"
    CUSTOM = "custom"


class RecommendationStatus(StrEnum):
    ACTIVA = "activa"
    APLICADA = "aplicada"
    DESCARTADA = "descartada"
    EXPIRADA = "expirada"


class RecommendationCategory(StrEnum):
    ENTREGAS_PROXIMAS = "entregas_proximas"
    ACUMULACION_CRITICA = "acumulacion_critica"
    JORNADAS_ATRASADAS = "jornadas_atrasadas"
    SOBRECARGA_DIARIA = "sobrecarga_diaria"
    BLOQUES_LIBRES = "bloques_libres"
    SIN_PLAN = "sin_plan"
    CONFLICTOS_HORARIO = "conflictos_horario"
    REORGANIZAR_PLAN = "reorganizar_plan"


class RecommendationPriority(StrEnum):
    BAJA = "baja"
    MEDIA = "media"
    ALTA = "alta"
    CRITICA = "critica"


# --- Fase 6: Modulo Sync (Suscripciones iCalendar HTTPS, exportacion .ics y recordatorios) ---


class SyncProvider(StrEnum):
    GOOGLE_ICAL = "google_ical"
    OUTLOOK_ICAL = "outlook_ical"
    APPLE_ICAL = "apple_ical"
    ICS_URL = "ics_url"


class SyncConnectionStatus(StrEnum):
    ACTIVA = "activa"
    PAUSADA = "pausada"
    ERROR = "error"


class SyncRunStatus(StrEnum):
    RUNNING = "running"
    SUCCESS = "success"
    NOT_MODIFIED = "not_modified"
    PARTIAL = "partial"
    FAILED = "failed"


class NotificationChannel(StrEnum):
    GOOGLE_POPUP = "google_popup"
    DESKTOP = "desktop"
    AMBOS = "ambos"


# --- Fase 7: NEXORA AssisGo (Asistente conversacional transversal) ---


class AssisGoMessageRole(StrEnum):
    USER = "user"
    ASSISTANT = "assistant"
    TOOL = "tool"


class AssisGoToolPermission(StrEnum):
    READ = "read"
    WRITE = "write"


class AssisGoOperationStatus(StrEnum):
    EXECUTED = "executed"
    PENDING_CONFIRMATION = "pending_confirmation"
    EXECUTING = "executing"
    CONFIRMED = "confirmed"
    REJECTED = "rejected"
    EXPIRED_STALE = "expired_stale"
    FAILED = "failed"

