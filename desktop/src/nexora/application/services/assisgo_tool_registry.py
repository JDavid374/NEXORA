"""Registro tipado de herramientas de NEXORA AssisGo (Seccion 4.13.2).

Principios arquitectonicos inviolables:
- CERO conexiones SQL ni acceso directo a repositorios: solo invoca casos de uso de Application.
- Herramientas de lectura (12): ejecucion libre inmediata, cero mutaciones, nunca inventa datos.
- Herramientas de escritura (11): validacion estricta Pydantic, NUNCA mutan datos al invocarse;
  generan tarjeta preview estructurada + `state_fingerprint` SHA-256 anti-stale + TTL.
- La ejecucion efectiva ocurre EXCLUSIVAMENTE desde `ConfirmAssistantOpUseCase` tras verificar
  TTL y coincidencia exacta de `state_fingerprint`.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from typing import Any, Literal
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field, ValidationError

from nexora.application.dto.calendar_dto import (
    CreateCalendarEventCommand,
    DailyLoadSettingsSnapshot,
    RescheduleOccurrenceCommand,
    UpdateCalendarEventCommand,
)
from nexora.application.dto.tasks_dto import (
    ChangeActivityStatusCommand,
    CreateActivityCommand,
    GeneratePlanCommand,
    ReorganizePlanCommand,
    UpdateActivityCommand,
)
from nexora.application.ports.unit_of_work import UnitOfWorkPort
from nexora.application.use_cases.calendar.manage_calendar_events import (
    ManageCalendarEventsUseCase,
)
from nexora.application.use_cases.calendar.query_calendar_availability import (
    QueryCalendarAvailabilityUseCase,
)
from nexora.application.use_cases.intelligence.evaluate_recommendations import (
    EvaluateRecommendationsUseCase,
)
from nexora.application.use_cases.intelligence.simulate_what_if import SimulationService
from nexora.application.use_cases.sync.manage_ics_subscriptions import (
    ManageIcsSubscriptionsUseCase,
)
from nexora.application.use_cases.sync.sync_ics_subscriptions import (
    SyncIcsSubscriptionsUseCase,
    compute_single_subscription_fingerprint,
    derive_batch_subscription_idempotency_key,
    serialize_external_event_for_fingerprint,
    serialize_subscription_for_fingerprint,
)
from nexora.application.use_cases.tasks.generate_development_plan import (
    GenerateDevelopmentPlanUseCase,
)
from nexora.application.use_cases.tasks.manage_activities import ManageActivitiesUseCase
from nexora.application.use_cases.tasks.reorganize_development_plan import (
    ReorganizeDevelopmentPlanUseCase,
)
from nexora.domain.entities.assisgo import OperacionAsistenteAuditoria
from nexora.domain.entities.intelligence import WhatIfScenarioRequest
from nexora.domain.entities.tasks import MarginPolicyTable
from nexora.domain.enums.domain_enums import (
    AssisGoToolPermission,
    CalendarEventType,
    StateChangeOrigin,
    SyncRunStatus,
    TaskCategory,
    TaskPriority,
    TaskStatus,
)
from nexora.domain.exceptions.errors import (
    DomainValidationError,
    SyncNetworkUncertainError,
)

_WEEKDAY_ES = (
    "lunes",
    "martes",
    "miércoles",
    "jueves",
    "viernes",
    "sábado",
    "domingo",
)

OPERATION_TTL_MINUTES = 15


def _parse_iso_date(raw: str) -> date:
    cleaned = raw.strip()
    if "/" in cleaned and len(cleaned) == 10:
        parts = cleaned.split("/")
        if len(parts) == 3 and len(parts[0]) == 2 and len(parts[2]) == 4:
            return date(int(parts[2]), int(parts[1]), int(parts[0]))
    try:
        return date.fromisoformat(cleaned[:10])
    except ValueError as exc:
        raise DomainValidationError(
            f"Fecha inválida {raw!r}. Usa formato YYYY-MM-DD (ej. 2026-12-24)."
        ) from exc


def _parse_hhmm(raw: str | None) -> time | None:
    if raw is None or not raw.strip():
        return None
    cleaned = raw.strip()
    try:
        parts = cleaned.split(":")
        return time(int(parts[0]), int(parts[1]))
    except (ValueError, IndexError) as exc:
        raise DomainValidationError(
            f"Hora inválida {raw!r}. Usa formato HH:mm de 24 horas (ej. 14:30)."
        ) from exc


def _parse_local_datetime(raw: str, tz_name: str) -> datetime:
    cleaned = raw.strip().replace("T", " ")
    tz = ZoneInfo(tz_name)
    for fmt in ("%Y-%m-%d %H:%M", "%Y-%m-%d %H:%M:%S"):
        try:
            return datetime.strptime(cleaned[:19], fmt).replace(tzinfo=tz)
        except ValueError:
            continue
    try:
        dt = datetime.fromisoformat(raw.strip())
        return dt.astimezone(tz) if dt.tzinfo is not None else dt.replace(tzinfo=tz)
    except ValueError as exc:
        raise DomainValidationError(
            f"Fecha y hora inválidas {raw!r}. Usa formato YYYY-MM-DD HH:mm."
        ) from exc


def _hash_fingerprint(payload: dict[str, Any]) -> str:
    canonical = json.dumps(payload, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


# =====================================================================
# ESQUEMAS PYDANTIC DE HERRAMIENTAS (12 LECTURA + 11 ESCRITURA)
# =====================================================================


class GetCurrentDatetimeArgs(BaseModel):
    pass


class SearchCalendarEventsArgs(BaseModel):
    start_date: str = Field(description="Fecha inicio YYYY-MM-DD")
    end_date: str = Field(description="Fecha fin YYYY-MM-DD")
    query: str = Field(default="", description="Filtro opcional por texto en título o ubicación")


class ListActivitiesArgs(BaseModel):
    estado: Literal["todas", "pendiente", "en_desarrollo", "finalizado"] = Field(default="todas")
    categoria: str = Field(default="")
    search: str = Field(default="")


class GetActivityDetailsArgs(BaseModel):
    activity_id: int = Field(ge=1)


class GetDevelopmentPlanArgs(BaseModel):
    activity_id: int = Field(ge=1)


class GetPendingActivitiesArgs(BaseModel):
    limit: int = Field(default=15, ge=1, le=50)


class GetUpcomingDeadlinesArgs(BaseModel):
    days_ahead: int = Field(default=7, ge=1, le=60)


class GetScheduleSummaryArgs(BaseModel):
    horario_id: int | None = Field(default=None)


class GetFreeSlotsArgs(BaseModel):
    start_date: str = Field(description="Fecha inicio YYYY-MM-DD")
    end_date: str = Field(default="", description="Fecha fin YYYY-MM-DD (opcional)")
    min_duration_min: int = Field(default=45, ge=15, le=240)


class GetDailyLoadStatusArgs(BaseModel):
    target_date: str = Field(default="", description="Fecha YYYY-MM-DD (vacío = hoy)")
    days: int = Field(default=3, ge=1, le=14)


class GetSyncStatusArgs(BaseModel):
    pass


class ExplainRecommendationArgs(BaseModel):
    recommendation_id: int | None = Field(default=None)


# --- Escritura (todas preparan preview + fingerprint sin mutar BD) ---


class PrepareCreateActivityArgs(BaseModel):
    nombre: str = Field(min_length=2, max_length=200)
    fecha_entrega: str = Field(description="Fecha de entrega YYYY-MM-DD")
    hora_entrega: str | None = Field(default=None, description="Hora opcional HH:mm")
    categoria: Literal[
        "consulta",
        "taller",
        "investigacion",
        "estudio",
        "exposicion",
        "proyecto",
        "lectura",
        "personalizada",
    ] = Field(default="taller")
    prioridad: Literal["baja", "normal", "alta", "critica"] = Field(default="normal")
    tiempo_estimado_min: int = Field(default=90, ge=15, le=2400)
    objetivos: str = Field(default="", max_length=2000)
    notas: str = Field(default="", max_length=1000)
    asignatura_id: int | None = Field(default=None)


class PrepareEditActivityArgs(BaseModel):
    activity_id: int = Field(ge=1)
    nombre: str | None = Field(default=None, min_length=2, max_length=200)
    fecha_entrega: str | None = Field(default=None, description="YYYY-MM-DD")
    hora_entrega: str | None = Field(default=None, description="HH:mm o vacío")
    categoria: str | None = Field(default=None)
    prioridad: str | None = Field(default=None)
    tiempo_estimado_min: int | None = Field(default=None, ge=15, le=2400)
    objetivos: str | None = Field(default=None, max_length=2000)
    notas: str | None = Field(default=None, max_length=1000)


class PrepareCompleteActivityArgs(BaseModel):
    activity_id: int = Field(ge=1)
    nota: str = Field(default="Finalizada mediante confirmación en AssisGo", max_length=300)


class PrepareCreateReminderEventArgs(BaseModel):
    titulo: str = Field(min_length=2, max_length=200)
    inicio: str = Field(description="Inicio local YYYY-MM-DD HH:mm")
    fin: str = Field(description="Fin local YYYY-MM-DD HH:mm")
    descripcion: str = Field(default="", max_length=1000)
    ubicacion: str = Field(default="", max_length=200)
    bloquea_disponibilidad: bool = Field(default=True)


class PrepareEditEventArgs(BaseModel):
    event_id: int = Field(ge=1)
    titulo: str | None = Field(default=None, min_length=2, max_length=200)
    inicio: str | None = Field(default=None, description="YYYY-MM-DD HH:mm")
    fin: str | None = Field(default=None, description="YYYY-MM-DD HH:mm")
    descripcion: str | None = Field(default=None, max_length=1000)
    ubicacion: str | None = Field(default=None, max_length=200)
    bloquea_disponibilidad: bool | None = Field(default=None)


class PrepareDeleteEventArgs(BaseModel):
    event_id: int = Field(ge=1)


class PrepareDevelopmentPlanArgs(BaseModel):
    activity_id: int = Field(ge=1)
    override_margin_days: int | None = Field(default=None, ge=0, le=30)
    use_ai: bool = Field(default=False)


class PreparePlanReorganizationArgs(BaseModel):
    activity_id: int = Field(ge=1)
    motivo: str = Field(default="Reorganización solicitada vía AssisGo", max_length=300)
    override_margin_days: int | None = Field(default=None, ge=0, le=30)
    use_ai: bool = Field(default=False)


class PrepareScheduleSimulationArgs(BaseModel):
    scenario_type: Literal["swap_group", "move_deadline", "insert_hypothetical_activity"]
    horario_id: int | None = Field(default=None)
    old_group_id: int | None = Field(default=None)
    new_group_id: int | None = Field(default=None)
    activity_id: int | None = Field(default=None)
    new_deadline: str | None = Field(default=None, description="YYYY-MM-DD")
    hypothetical_name: str = Field(default="Actividad simulada")
    hypothetical_category: str = Field(default="taller")
    hypothetical_priority: str = Field(default="alta")
    hypothetical_estimated_min: int = Field(default=120, ge=30, le=1200)
    hypothetical_deadline: str | None = Field(default=None, description="YYYY-MM-DD")


class PrepareCalendarSyncArgs(BaseModel):
    subscription_id: int | None = Field(
        default=None, description="ID de suscripción puntual o vacío para sincronizar todas"
    )


class PrepareSessionRescheduleArgs(BaseModel):
    event_id: int = Field(ge=1, description="ID del evento de calendario a reprogramar")
    original_date: str = Field(description="Fecha original YYYY-MM-DD")
    new_inicio: str = Field(description="Nuevo inicio local YYYY-MM-DD HH:mm")
    new_fin: str = Field(description="Nuevo fin local YYYY-MM-DD HH:mm")


@dataclass(frozen=True, slots=True)
class ToolDefinition:
    name: str
    description: str
    permission: AssisGoToolPermission
    args_model: type[BaseModel]


@dataclass(frozen=True, slots=True)
class PreparedWriteProposal:
    tool_name: str
    validated_params: dict[str, Any]
    preview: dict[str, Any]
    state_fingerprint: str
    expires_at: datetime


class AssisGoToolRegistry:
    """Registro unificado de herramientas de lectura y escritura confirmable de AssisGo."""

    def __init__(
        self,
        *,
        manage_activities_uc: ManageActivitiesUseCase,
        generate_plan_uc: GenerateDevelopmentPlanUseCase,
        reorganize_plan_uc: ReorganizeDevelopmentPlanUseCase,
        manage_calendar_events_uc: ManageCalendarEventsUseCase,
        query_calendar_uc: QueryCalendarAvailabilityUseCase,
        evaluate_recommendations_uc: EvaluateRecommendationsUseCase,
        simulation_service: SimulationService,
        manage_ics_subscriptions_uc: ManageIcsSubscriptionsUseCase,
        sync_ics_subscriptions_uc: SyncIcsSubscriptionsUseCase,
        uow_factory: Callable[[], UnitOfWorkPort] | None = None,
    ) -> None:
        self._uow_factory: Callable[[], UnitOfWorkPort] = (
            uow_factory if uow_factory is not None else manage_activities_uc._uow_factory
        )
        self._activities_uc = manage_activities_uc
        self._generate_plan_uc = generate_plan_uc
        self._reorganize_plan_uc = reorganize_plan_uc
        self._calendar_events_uc = manage_calendar_events_uc
        self._query_calendar_uc = query_calendar_uc
        self._recommendations_uc = evaluate_recommendations_uc
        self._simulation_service = simulation_service
        self._sync_subs_uc = manage_ics_subscriptions_uc
        self._sync_run_uc = sync_ics_subscriptions_uc

        self._tools: dict[str, ToolDefinition] = {
            # --- 12 herramientas de lectura libre ---
            "get_current_datetime": ToolDefinition(
                name="get_current_datetime",
                description=(
                    "Obtiene fecha y hora local exacta actual, día de la semana y calendario de "
                    "los próximos 7 días. Invócala SIEMPRE antes de resolver fechas relativas."
                ),
                permission=AssisGoToolPermission.READ,
                args_model=GetCurrentDatetimeArgs,
            ),
            "search_calendar_events": ToolDefinition(
                name="search_calendar_events",
                description="Busca eventos del calendario en un rango de fechas consolidando eventos repetidos por título.",
                permission=AssisGoToolPermission.READ,
                args_model=SearchCalendarEventsArgs,
            ),
            "list_activities": ToolDefinition(
                name="list_activities",
                description="Lista actividades de Tasks filtrables por estado, categoría o texto.",
                permission=AssisGoToolPermission.READ,
                args_model=ListActivitiesArgs,
            ),
            "get_activity_details": ToolDefinition(
                name="get_activity_details",
                description="Obtiene detalles completos de una actividad específica por ID.",
                permission=AssisGoToolPermission.READ,
                args_model=GetActivityDetailsArgs,
            ),
            "get_development_plan": ToolDefinition(
                name="get_development_plan",
                description="Consulta el plan de desarrollo vigente (etapas, jornadas, instrucciones y sesiones) de una actividad.",
                permission=AssisGoToolPermission.READ,
                args_model=GetDevelopmentPlanArgs,
            ),
            "get_pending_activities": ToolDefinition(
                name="get_pending_activities",
                description="Lista actividades pendientes o en desarrollo ordenadas por fecha de entrega.",
                permission=AssisGoToolPermission.READ,
                args_model=GetPendingActivitiesArgs,
            ),
            "get_upcoming_deadlines": ToolDefinition(
                name="get_upcoming_deadlines",
                description="Lista próximas entregas dentro de los siguientes N días con estado de vencimiento.",
                permission=AssisGoToolPermission.READ,
                args_model=GetUpcomingDeadlinesArgs,
            ),
            "get_schedule_summary": ToolDefinition(
                name="get_schedule_summary",
                description="Resume el horario académico activo y las clases programadas esta semana.",
                permission=AssisGoToolPermission.READ,
                args_model=GetScheduleSummaryArgs,
            ),
            "get_free_slots": ToolDefinition(
                name="get_free_slots",
                description="Consulta huecos libres reales en el calendario respetando clases, eventos y carga diaria.",
                permission=AssisGoToolPermission.READ,
                args_model=GetFreeSlotsArgs,
            ),
            "get_daily_load_status": ToolDefinition(
                name="get_daily_load_status",
                description="Consulta el estado de carga diaria (horas programadas, límite, descanso y advertencias).",
                permission=AssisGoToolPermission.READ,
                args_model=GetDailyLoadStatusArgs,
            ),
            "get_sync_status": ToolDefinition(
                name="get_sync_status",
                description="Consulta el estado de las suscripciones de calendario externo (.ics) sin exponer URLs secretas.",
                permission=AssisGoToolPermission.READ,
                args_model=GetSyncStatusArgs,
            ),
            "explain_recommendation": ToolDefinition(
                name="explain_recommendation",
                description="Explica recomendaciones activas del motor de Intelligence y su acción sugerida.",
                permission=AssisGoToolPermission.READ,
                args_model=ExplainRecommendationArgs,
            ),
            # --- 11 herramientas de escritura confirmable (preview + anti-stale) ---
            "prepare_create_activity": ToolDefinition(
                name="prepare_create_activity",
                description="Prepara una tarjeta de confirmación para registrar una nueva actividad en Tasks.",
                permission=AssisGoToolPermission.WRITE,
                args_model=PrepareCreateActivityArgs,
            ),
            "prepare_edit_activity": ToolDefinition(
                name="prepare_edit_activity",
                description="Prepara una tarjeta de confirmación Antes/Después para editar una actividad existente.",
                permission=AssisGoToolPermission.WRITE,
                args_model=PrepareEditActivityArgs,
            ),
            "prepare_complete_activity": ToolDefinition(
                name="prepare_complete_activity",
                description="Prepara confirmación explícita para marcar una actividad como Finalizada (RF-14).",
                permission=AssisGoToolPermission.WRITE,
                args_model=PrepareCompleteActivityArgs,
            ),
            "prepare_create_reminder_event": ToolDefinition(
                name="prepare_create_reminder_event",
                description="Prepara confirmación para crear un evento personal o recordatorio en el calendario.",
                permission=AssisGoToolPermission.WRITE,
                args_model=PrepareCreateReminderEventArgs,
            ),
            "prepare_edit_event": ToolDefinition(
                name="prepare_edit_event",
                description="Prepara confirmación Antes/Después para editar un evento personal existente del calendario.",
                permission=AssisGoToolPermission.WRITE,
                args_model=PrepareEditEventArgs,
            ),
            "prepare_delete_event": ToolDefinition(
                name="prepare_delete_event",
                description="Prepara confirmación para eliminar un evento personal del calendario.",
                permission=AssisGoToolPermission.WRITE,
                args_model=PrepareDeleteEventArgs,
            ),
            "prepare_development_plan": ToolDefinition(
                name="prepare_development_plan",
                description="Prepara confirmación para generar el plan de desarrollo y agendar sesiones de una actividad.",
                permission=AssisGoToolPermission.WRITE,
                args_model=PrepareDevelopmentPlanArgs,
            ),
            "prepare_plan_reorganization": ToolDefinition(
                name="prepare_plan_reorganization",
                description="Prepara confirmación para reorganizar el plan de desarrollo preservando jornadas completadas.",
                permission=AssisGoToolPermission.WRITE,
                args_model=PreparePlanReorganizationArgs,
            ),
            "prepare_schedule_simulation": ToolDefinition(
                name="prepare_schedule_simulation",
                description="Ejecuta simulación What-If sin mutar BD y prepara tarjeta de confirmación para aplicarla.",
                permission=AssisGoToolPermission.WRITE,
                args_model=PrepareScheduleSimulationArgs,
            ),
            "prepare_calendar_sync": ToolDefinition(
                name="prepare_calendar_sync",
                description="Prepara confirmación para ejecutar la sincronización de calendarios externos (.ics).",
                permission=AssisGoToolPermission.WRITE,
                args_model=PrepareCalendarSyncArgs,
            ),
            "prepare_session_reschedule": ToolDefinition(
                name="prepare_session_reschedule",
                description="Prepara confirmación para reprogramar una ocurrencia puntual de un evento del calendario.",
                permission=AssisGoToolPermission.WRITE,
                args_model=PrepareSessionRescheduleArgs,
            ),
        }

    def get_definition(self, tool_name: str) -> ToolDefinition | None:
        return self._tools.get(tool_name.strip())

    def list_tool_names(self) -> tuple[str, ...]:
        return tuple(self._tools.keys())

    @staticmethod
    def _clean_json_schema(schema: dict[str, Any], *, compact: bool) -> dict[str, Any]:
        """Simplifica el esquema Pydantic para reducir tokens sin perder tipado ni campos requeridos."""
        raw_props = schema.get("properties")
        props_out: dict[str, Any] = {}
        if isinstance(raw_props, dict):
            for prop_name, prop_def in raw_props.items():
                if not isinstance(prop_def, dict):
                    continue
                clean_p: dict[str, Any] = {}
                if "type" in prop_def:
                    clean_p["type"] = prop_def["type"]
                elif isinstance(prop_def.get("anyOf"), list):
                    non_null = [
                        opt for opt in prop_def["anyOf"]
                        if isinstance(opt, dict) and opt.get("type") != "null"
                    ]
                    if non_null and "type" in non_null[0]:
                        clean_p["type"] = non_null[0]["type"]
                        if "enum" in non_null[0]:
                            clean_p["enum"] = non_null[0]["enum"]
                    else:
                        clean_p["type"] = "string"
                if "enum" in prop_def:
                    clean_p["enum"] = prop_def["enum"]
                if not compact and prop_def.get("description"):
                    clean_p["description"] = str(prop_def["description"])[:90]
                props_out[prop_name] = clean_p

        result: dict[str, Any] = {"type": "object", "properties": props_out}
        required = schema.get("required")
        if isinstance(required, list) and required:
            result["required"] = list(required)
        return result

    def get_openai_tools_schema(self, *, compact: bool = False) -> list[dict[str, Any]]:
        """Genera el arreglo `tools` estándar OpenAI-compatible optimizado en tokens."""
        schemas: list[dict[str, Any]] = []
        for tool in self._tools.values():
            raw_schema = tool.args_model.model_json_schema()
            clean_params = self._clean_json_schema(raw_schema, compact=compact)
            desc = tool.description
            if compact and len(desc) > 58:
                desc = desc[:55].rstrip() + "..."
            schemas.append(
                {
                    "type": "function",
                    "function": {
                        "name": tool.name,
                        "description": desc,
                        "parameters": clean_params,
                    },
                }
            )
        return schemas

    def validate_arguments(self, tool_name: str, raw_args: dict[str, Any]) -> BaseModel:
        defn = self.get_definition(tool_name)
        if defn is None:
            raise DomainValidationError(f"Herramienta desconocida en AssisGo: {tool_name!r}.")
        try:
            return defn.args_model.model_validate(raw_args)
        except ValidationError as exc:
            raise DomainValidationError(
                f"Parámetros inválidos para {tool_name}: {exc.errors()[0].get('msg', str(exc))}"
            ) from exc

    # =====================================================================
    # EJECUCIÓN DE HERRAMIENTAS DE LECTURA (INMEDIATA, CERO MUTACIONES)
    # =====================================================================

    def execute_read_tool(
        self,
        tool_name: str,
        raw_args: dict[str, Any],
        *,
        daily_load: DailyLoadSettingsSnapshot,
        timezone_name: str,
        reference_now: datetime | None = None,
    ) -> dict[str, Any]:
        defn = self.get_definition(tool_name)
        if defn is None or defn.permission != AssisGoToolPermission.READ:
            raise DomainValidationError(f"La herramienta {tool_name!r} no es una herramienta de lectura.")
        parsed = self.validate_arguments(tool_name, raw_args)
        tz = ZoneInfo(timezone_name)
        now_local = reference_now.astimezone(tz) if reference_now is not None else datetime.now(tz)

        if tool_name == "get_current_datetime":
            upcoming = [
                {
                    "fecha": (now_local.date() + timedelta(days=offset)).isoformat(),
                    "dia_semana": _WEEKDAY_ES[(now_local.date() + timedelta(days=offset)).weekday()],
                }
                for offset in range(7)
            ]
            return {
                "fecha_iso": now_local.date().isoformat(),
                "hora_local": now_local.strftime("%H:%M"),
                "datetime_local": now_local.strftime("%Y-%m-%d %H:%M"),
                "dia_semana": _WEEKDAY_ES[now_local.weekday()],
                "zona_horaria": timezone_name,
                "proximos_7_dias": upcoming,
            }

        if tool_name == "search_calendar_events":
            assert isinstance(parsed, SearchCalendarEventsArgs)
            start_d = _parse_iso_date(parsed.start_date)
            end_d = _parse_iso_date(parsed.end_date)
            if end_d < start_d:
                end_d = start_d
            if (end_d - start_d).days > 60:
                end_d = start_d + timedelta(days=60)
            snap = self._query_calendar_uc.query_range(start_d, end_d, daily_load)
            q_low = parsed.query.strip().lower()
            grouped: dict[tuple[str, str], dict[str, Any]] = {}
            for occ in snap.occurrences:
                if occ.is_continuation_segment:
                    continue
                if q_low and q_low not in occ.titulo.lower() and q_low not in occ.ubicacion_texto.lower():
                    continue
                key = (occ.titulo.strip(), occ.tipo_evento.value)
                st = occ.effective_inicio_local
                en = occ.effective_fin_local
                entry = grouped.get(key)
                slot_str = f"{st.strftime('%Y-%m-%d %H:%M')}–{en.strftime('%H:%M')}"
                if entry is None:
                    grouped[key] = {
                        "event_id": occ.source_event_id,
                        "titulo": occ.titulo,
                        "tipo": occ.tipo_evento.value,
                        "ubicacion": occ.ubicacion_texto or None,
                        "primer_inicio": st.strftime("%Y-%m-%d %H:%M"),
                        "ultimo_fin": en.strftime("%Y-%m-%d %H:%M"),
                        "ocurrencias_count": 1,
                        "horarios": [slot_str],
                    }
                else:
                    entry["ocurrencias_count"] += 1
                    entry["ultimo_fin"] = max(entry["ultimo_fin"], en.strftime("%Y-%m-%d %H:%M"))
                    if len(entry["horarios"]) < 8:
                        entry["horarios"].append(slot_str)
            return {
                "rango": f"{start_d.isoformat()} a {end_d.isoformat()}",
                "total_grupos": len(grouped),
                "eventos": list(grouped.values())[:25],
            }

        if tool_name == "list_activities":
            assert isinstance(parsed, ListActivitiesArgs)
            acts = self._activities_uc.list_activities()
            if parsed.estado != "todas":
                acts = [a for a in acts if a.estado.value == parsed.estado]
            if parsed.categoria.strip():
                cat_low = parsed.categoria.strip().lower()
                acts = [a for a in acts if a.categoria.value.lower() == cat_low]
            if parsed.search.strip():
                s_low = parsed.search.strip().lower()
                acts = [
                    a
                    for a in acts
                    if s_low in a.nombre.lower() or s_low in a.objetivos.lower()
                ]
            return {
                "total": len(acts),
                "actividades": [self._serialize_activity_brief(a, now_local.date()) for a in acts[:25]],
            }

        if tool_name == "get_activity_details":
            assert isinstance(parsed, GetActivityDetailsArgs)
            act = self._activities_uc.get_activity(parsed.activity_id)
            if act is None:
                return {"encontrada": False, "mensaje": f"No existe actividad con ID #{parsed.activity_id}."}
            return {
                "encontrada": True,
                "id": act.id,
                "nombre": act.nombre,
                "estado": act.estado.value,
                "categoria": act.categoria.value,
                "prioridad": act.prioridad.value,
                "fecha_entrega": act.fecha_entrega.isoformat(),
                "hora_entrega": act.hora_entrega.strftime("%H:%M") if act.hora_entrega else None,
                "tiempo_estimado_min": act.tiempo_estimado_min,
                "tiempo_registrado_min": act.tiempo_registrado_min,
                "objetivos": act.objetivos or None,
                "notas": act.notas or None,
                "tiene_plan": act.plan is not None,
                "subtareas": [
                    {"id": st.id, "titulo": st.titulo, "completada": st.completada}
                    for st in act.subtareas
                ],
                "adjuntos": [att.nombre_original for att in act.adjuntos],
            }

        if tool_name == "get_development_plan":
            assert isinstance(parsed, GetDevelopmentPlanArgs)
            act = self._activities_uc.get_activity(parsed.activity_id)
            if act is None:
                return {"encontrado": False, "mensaje": f"No existe la actividad #{parsed.activity_id}."}
            if act.plan is None or act.plan.version_vigente_id is None:
                return {
                    "encontrado": False,
                    "actividad": act.nombre,
                    "mensaje": "Esta actividad aún no tiene un plan de desarrollo generado.",
                }
            ver = self._activities_uc.get_plan_version(act.plan.version_vigente_id)
            if ver is None:
                return {"encontrado": False, "mensaje": "Versión vigente del plan no encontrada."}
            return {
                "encontrado": True,
                "actividad_id": act.id,
                "actividad": act.nombre,
                "version_numero": ver.numero_version,
                "origen": act.plan.origen_generacion.value,
                "fecha_meta_planificacion": ver.fecha_meta_planificacion.isoformat(),
                "margen_aplicado_dias": ver.margen_aplicado_dias,
                "objetivo_general": act.plan.objetivo_general,
                "jornadas": [
                    {
                        "id": j.id,
                        "orden": j.orden,
                        "titulo": j.titulo,
                        "estado": j.estado.value,
                        "duracion_estimada_min": j.duracion_estimada_min,
                        "tiempo_real_min": j.tiempo_real_min,
                        "fecha_sugerida": j.fecha_sugerida.isoformat() if j.fecha_sugerida else None,
                        "instrucciones_completadas": sum(1 for ins in j.instrucciones if ins.completada),
                        "instrucciones_totales": len(j.instrucciones),
                    }
                    for j in ver.jornadas
                ],
            }

        if tool_name == "get_pending_activities":
            assert isinstance(parsed, GetPendingActivitiesArgs)
            acts = [
                a
                for a in self._activities_uc.list_activities()
                if a.estado != TaskStatus.COMPLETED
            ]
            acts.sort(key=lambda a: (a.fecha_entrega, a.id or 0))
            return {
                "total_pendientes": len(acts),
                "actividades": [
                    self._serialize_activity_brief(a, now_local.date())
                    for a in acts[: parsed.limit]
                ],
            }

        if tool_name == "get_upcoming_deadlines":
            assert isinstance(parsed, GetUpcomingDeadlinesArgs)
            today = now_local.date()
            limit_day = today + timedelta(days=parsed.days_ahead)
            acts = [
                a
                for a in self._activities_uc.list_activities()
                if a.estado != TaskStatus.COMPLETED and a.fecha_entrega <= limit_day
            ]
            acts.sort(key=lambda a: (a.fecha_entrega, a.hora_entrega or time(23, 59)))
            return {
                "hoy": today.isoformat(),
                "hasta": limit_day.isoformat(),
                "total": len(acts),
                "entregas": [self._serialize_activity_brief(a, today) for a in acts[:25]],
            }

        if tool_name == "get_schedule_summary":
            assert isinstance(parsed, GetScheduleSummaryArgs)
            today = now_local.date()
            monday = today - timedelta(days=today.weekday())
            sunday = monday + timedelta(days=6)
            snap = self._query_calendar_uc.query_range(
                monday,
                sunday,
                daily_load,
                horario_id_override=parsed.horario_id,
            )
            classes_by_day: dict[str, list[dict[str, Any]]] = {}
            for occ in snap.occurrences:
                if occ.tipo_evento != CalendarEventType.CLASE or occ.is_continuation_segment:
                    continue
                d_lbl = _WEEKDAY_ES[occ.effective_inicio_local.weekday()]
                classes_by_day.setdefault(d_lbl, []).append(
                    {
                        "titulo": occ.titulo,
                        "inicio": occ.effective_inicio_local.strftime("%H:%M"),
                        "fin": occ.effective_fin_local.strftime("%H:%M"),
                        "ubicacion": occ.ubicacion_texto or None,
                    }
                )
            return {
                "horario_id": snap.active_schedule_id,
                "nombre": snap.active_schedule_name or None,
                "periodo": snap.active_period_code or None,
                "estado": snap.active_schedule_status or None,
                "clases_semana": classes_by_day,
                "horarios_disponibles": [
                    {
                        "id": opt.horario_id,
                        "nombre": opt.nombre,
                        "periodo": opt.periodo_codigo,
                        "estado": opt.tipo_estado,
                    }
                    for opt in snap.available_schedules
                ],
            }

        if tool_name == "get_free_slots":
            assert isinstance(parsed, GetFreeSlotsArgs)
            start_d = _parse_iso_date(parsed.start_date)
            end_d = _parse_iso_date(parsed.end_date) if parsed.end_date.strip() else start_d + timedelta(days=2)
            if end_d < start_d:
                end_d = start_d
            if (end_d - start_d).days > 14:
                end_d = start_d + timedelta(days=14)
            snap = self._query_calendar_uc.query_range(start_d, end_d, daily_load)
            days_out: list[dict[str, Any]] = []
            for ds in snap.daily_summaries:
                slots = [
                    {
                        "inicio": f"{s.inicio_min // 60:02d}:{s.inicio_min % 60:02d}",
                        "fin": f"{s.fin_min // 60:02d}:{s.fin_min % 60:02d}",
                        "duracion_min": s.duracion_min,
                        "preferido": s.in_preferred_window,
                    }
                    for s in ds.free_slots
                    if s.duracion_min >= parsed.min_duration_min
                ]
                days_out.append(
                    {
                        "fecha": ds.fecha.isoformat(),
                        "dia_semana": _WEEKDAY_ES[ds.fecha.weekday()],
                        "es_descanso": ds.policy.es_dia_descanso,
                        "capacidad_restante_min": ds.remaining_work_capacity_minutes,
                        "huecos": slots,
                    }
                )
            return {"dias": days_out}

        if tool_name == "get_daily_load_status":
            assert isinstance(parsed, GetDailyLoadStatusArgs)
            start_d = (
                _parse_iso_date(parsed.target_date)
                if parsed.target_date.strip()
                else now_local.date()
            )
            end_d = start_d + timedelta(days=parsed.days - 1)
            snap = self._query_calendar_uc.query_range(start_d, end_d, daily_load)
            return {
                "dias": [
                    {
                        "fecha": ds.fecha.isoformat(),
                        "dia_semana": _WEEKDAY_ES[ds.fecha.weekday()],
                        "es_descanso": ds.policy.es_dia_descanso,
                        "minutos_estudio_programados": ds.work_session_minutes,
                        "tope_diario_min": int(round(ds.policy.max_daily_work_hours * 60)),
                        "sesiones_programadas": ds.work_session_count,
                        "tope_sesiones": ds.policy.max_daily_sessions,
                        "capacidad_restante_min": ds.remaining_work_capacity_minutes,
                        "advertencias": [w.message for w in ds.warnings],
                    }
                    for ds in snap.daily_summaries
                ]
            }

        if tool_name == "get_sync_status":
            subs = self._sync_subs_uc.list_subscriptions()
            return {
                "total_suscripciones": len(subs),
                "suscripciones": [
                    {
                        "id": s.id,
                        "nombre": s.nombre,
                        "proveedor": s.proveedor.value,
                        "url_enmascarada": s.url_masked,
                        "habilitada": s.habilitada,
                        "estado": s.estado.value,
                        "ultima_sincronizacion": s.last_sync_at.isoformat() if s.last_sync_at else None,
                        "ultimo_error": s.last_error or None,
                    }
                    for s in subs
                ],
            }

        if tool_name == "explain_recommendation":
            assert isinstance(parsed, ExplainRecommendationArgs)
            recs = self._recommendations_uc.list_recommendations(include_inactive=False)
            if parsed.recommendation_id is not None:
                matched = [r for r in recs if r.id == parsed.recommendation_id]
                if not matched:
                    return {"encontradas": 0, "mensaje": "Recomendación no encontrada o ya inactiva."}
                recs = matched
            return {
                "encontradas": len(recs),
                "recomendaciones": [
                    {
                        "id": r.id,
                        "categoria": r.categoria.value,
                        "prioridad": r.prioridad.value,
                        "titulo": r.titulo,
                        "explicacion": r.explicacion,
                        "accion_sugerida": r.accion_sugerida,
                    }
                    for r in recs[:10]
                ],
            }

        raise DomainValidationError(f"Herramienta de lectura no implementada: {tool_name}")

    # =====================================================================
    # PREPARACIÓN DE ESCRITURAS (CERO MUTACIONES + PREVIEW + FINGERPRINT)
    # =====================================================================

    def prepare_write_tool(
        self,
        tool_name: str,
        raw_args: dict[str, Any],
        *,
        daily_load: DailyLoadSettingsSnapshot,
        timezone_name: str,
        reference_now: datetime | None = None,
    ) -> PreparedWriteProposal:
        defn = self.get_definition(tool_name)
        if defn is None or defn.permission != AssisGoToolPermission.WRITE:
            raise DomainValidationError(f"La herramienta {tool_name!r} no es una herramienta de escritura.")
        parsed = self.validate_arguments(tool_name, raw_args)
        params = parsed.model_dump()
        tz = ZoneInfo(timezone_name)
        now_local = reference_now.astimezone(tz) if reference_now is not None else datetime.now(tz)
        anchor_date = now_local.date()
        now_utc = now_local.astimezone(UTC)
        expires_at = now_utc + timedelta(minutes=OPERATION_TTL_MINUTES)

        preview = self._build_write_preview(
            tool_name,
            parsed,
            daily_load=daily_load,
            timezone_name=timezone_name,
            reference_now=reference_now,
        )
        preview["fingerprint_anchor_date"] = anchor_date.isoformat()
        preview.update(
            self._capture_precondition_metadata(
                tool_name,
                parsed,
                timezone_name=timezone_name,
            )
        )

        fingerprint = self.compute_state_fingerprint(
            tool_name,
            params,
            daily_load=daily_load,
            timezone_name=timezone_name,
            anchor_date=anchor_date,
        )
        if not fingerprint.strip():
            raise DomainValidationError(
                f"No se pudo calcular huella anti-stale válida para {tool_name}."
            )
        return PreparedWriteProposal(
            tool_name=tool_name,
            validated_params=params,
            preview=preview,
            state_fingerprint=fingerprint,
            expires_at=expires_at,
        )

    @staticmethod
    def _serialize_daily_load_for_fp(daily_load: DailyLoadSettingsSnapshot) -> dict[str, Any]:
        return {
            "max_daily_work_hours": daily_load.max_daily_work_hours,
            "max_daily_sessions": daily_load.max_daily_sessions,
            "min_session_minutes": daily_load.min_session_minutes,
            "max_session_minutes": daily_load.max_session_minutes,
            "break_between_sessions_minutes": daily_load.break_between_sessions_minutes,
            "max_consecutive_sessions": daily_load.max_consecutive_sessions,
            "reserved_free_buffer_minutes": daily_load.reserved_free_buffer_minutes,
            "rest_days": list(daily_load.rest_days),
            "preferred_study_windows": [list(w) for w in daily_load.preferred_study_windows],
            "day_start_hhmm": daily_load.day_start_hhmm,
            "day_end_hhmm": daily_load.day_end_hhmm,
            "timezone_name": daily_load.timezone_name,
            "include_external_sync": bool(daily_load.include_external_sync),
        }

    def _serialize_calendar_window_for_fp(
        self,
        start_d: date,
        end_d: date,
        daily_load: DailyLoadSettingsSnapshot,
        *,
        horario_id_override: int | None = None,
    ) -> dict[str, Any]:
        safe_end = max(start_d, min(end_d, start_d + timedelta(days=90)))
        snap = self._query_calendar_uc.query_range(
            start_d,
            safe_end,
            daily_load,
            horario_id_override=horario_id_override,
        )
        occurrences_sig = [
            (
                o.tipo_evento.value,
                o.source_event_id,
                o.titulo,
                o.effective_inicio_local.isoformat(),
                o.effective_fin_local.isoformat(),
                o.bloquea_disponibilidad,
            )
            for o in snap.occurrences
            if not o.is_continuation_segment
        ]
        availability_sig = [
            (
                ds.fecha.isoformat(),
                ds.policy.es_dia_descanso,
                ds.policy.max_daily_work_hours,
                ds.policy.max_daily_sessions,
                ds.class_minutes,
                ds.personal_blocking_minutes,
                ds.ics_blocking_minutes,
                ds.work_session_minutes,
                ds.remaining_work_capacity_minutes,
                [(fs.inicio_min, fs.fin_min, fs.usable_for_work) for fs in ds.free_slots],
            )
            for ds in snap.daily_summaries
        ]
        return {
            "active_schedule": (
                snap.active_schedule_id,
                snap.active_schedule_name,
                snap.active_schedule_status,
            ),
            "occurrences": occurrences_sig,
            "availability": availability_sig,
        }

    def compute_state_fingerprint(
        self,
        tool_name: str,
        params: dict[str, Any],
        *,
        daily_load: DailyLoadSettingsSnapshot,
        timezone_name: str,
        anchor_date: date | None = None,
    ) -> str:
        """Calcula huella SHA-256 determinista del estado subyacente para las 11 herramientas de escritura."""
        tz = ZoneInfo(timezone_name)
        ref_day = anchor_date or datetime.now(tz).date()

        if tool_name == "prepare_create_activity":
            acts = self._activities_uc.list_activities()
            subjects = self._activities_uc.list_subjects()
            asig_id = params.get("asignatura_id")
            asig_present = any(s.get("id") == asig_id for s in subjects) if asig_id is not None else None
            return _hash_fingerprint(
                {
                    "tool": tool_name,
                    "asignatura_present": asig_present,
                    "existing_activities": sorted(
                        (
                            a.id,
                            a.nombre.strip().lower(),
                            a.fecha_entrega.isoformat(),
                            a.hora_entrega.isoformat() if a.hora_entrega else None,
                            a.estado.value,
                        )
                        for a in acts
                    ),
                }
            )

        if tool_name in ("prepare_edit_activity", "prepare_complete_activity"):
            act_id = int(params["activity_id"])
            act = self._activities_uc.get_activity(act_id)
            if act is None:
                return _hash_fingerprint({"tool": tool_name, "activity_id": act_id, "exists": False})
            plan_ver_id = act.plan.version_vigente_id if act.plan is not None else None
            return _hash_fingerprint(
                {
                    "tool": tool_name,
                    "activity_id": act.id,
                    "asignatura_id": act.asignatura_id,
                    "nombre": act.nombre,
                    "estado": act.estado.value,
                    "categoria": act.categoria.value,
                    "prioridad": act.prioridad.value,
                    "fecha_entrega": act.fecha_entrega.isoformat(),
                    "hora_entrega": act.hora_entrega.isoformat() if act.hora_entrega else None,
                    "tiempo_estimado_min": act.tiempo_estimado_min,
                    "tiempo_registrado_min": act.tiempo_registrado_min,
                    "duracion_sesion_preferida_min": act.duracion_sesion_preferida_min,
                    "objetivos": act.objetivos,
                    "notas": act.notas,
                    "subtareas": [(st.id, st.titulo, st.completada) for st in act.subtareas],
                    "plan_version_id": plan_ver_id,
                }
            )

        if tool_name in ("prepare_development_plan", "prepare_plan_reorganization"):
            act_id = int(params["activity_id"])
            act = self._activities_uc.get_activity(act_id)
            if act is None:
                return _hash_fingerprint({"tool": tool_name, "activity_id": act_id, "exists": False})
            plan_ver_id = act.plan.version_vigente_id if act.plan is not None else None
            journeys_sig: list[tuple[Any, ...]] = []
            if plan_ver_id is not None:
                ver = self._activities_uc.get_plan_version(plan_ver_id)
                if ver is not None:
                    journeys_sig = [
                        (
                            j.id,
                            j.estado.value,
                            j.tiempo_real_min,
                            j.duracion_estimada_min,
                            j.fecha_sugerida.isoformat() if j.fecha_sugerida else None,
                            sum(1 for ins in j.instrucciones if ins.completada),
                            len(j.instrucciones),
                        )
                        for j in ver.jornadas
                    ]
            window_start = min(ref_day, act.fecha_entrega)
            window_end = max(ref_day, act.fecha_entrega)
            return _hash_fingerprint(
                {
                    "tool": tool_name,
                    "activity_id": act.id,
                    "nombre": act.nombre,
                    "estado": act.estado.value,
                    "categoria": act.categoria.value,
                    "prioridad": act.prioridad.value,
                    "fecha_entrega": act.fecha_entrega.isoformat(),
                    "hora_entrega": act.hora_entrega.isoformat() if act.hora_entrega else None,
                    "tiempo_estimado_min": act.tiempo_estimado_min,
                    "tiempo_registrado_min": act.tiempo_registrado_min,
                    "objetivos": act.objetivos,
                    "plan_version_id": plan_ver_id,
                    "journeys": journeys_sig,
                    "daily_load": self._serialize_daily_load_for_fp(daily_load),
                    "calendar_window": self._serialize_calendar_window_for_fp(
                        window_start, window_end, daily_load
                    ),
                }
            )

        if tool_name == "prepare_create_reminder_event":
            start_dt = _parse_local_datetime(str(params["inicio"]), timezone_name)
            end_dt = _parse_local_datetime(str(params["fin"]), timezone_name)
            return _hash_fingerprint(
                {
                    "tool": tool_name,
                    "daily_load": self._serialize_daily_load_for_fp(daily_load),
                    "calendar_window": self._serialize_calendar_window_for_fp(
                        start_dt.date(), end_dt.date(), daily_load
                    ),
                }
            )

        if tool_name in ("prepare_edit_event", "prepare_delete_event", "prepare_session_reschedule"):
            ev_id = int(params["event_id"])
            ev = self._calendar_events_uc.get_event(ev_id)
            if ev is None:
                return _hash_fingerprint({"tool": tool_name, "event_id": ev_id, "exists": False})
            payload: dict[str, Any] = {
                "tool": tool_name,
                "event_id": ev.id,
                "titulo": ev.titulo,
                "tipo": ev.tipo_evento.value,
                "inicio_utc": ev.inicio_utc.isoformat(),
                "fin_utc": ev.fin_utc.isoformat(),
                "descripcion": ev.descripcion,
                "ubicacion": ev.ubicacion_texto,
                "todo_el_dia": ev.todo_el_dia,
                "bloquea": ev.bloquea_disponibilidad,
                "rrule": ev.recurrencia_rrule,
                "exdates": [d.isoformat() for d in ev.exdates],
                "color_hex": ev.color_hex,
            }
            if tool_name == "prepare_session_reschedule":
                orig_d = _parse_iso_date(str(params["original_date"]))
                new_s = _parse_local_datetime(str(params["new_inicio"]), timezone_name)
                new_e = _parse_local_datetime(str(params["new_fin"]), timezone_name)
                payload["daily_load"] = self._serialize_daily_load_for_fp(daily_load)
                payload["calendar_window"] = self._serialize_calendar_window_for_fp(
                    min(orig_d, new_s.date()),
                    max(orig_d, new_e.date()),
                    daily_load,
                )
            elif tool_name == "prepare_edit_event" and (params.get("inicio") or params.get("fin")):
                cur_s = ev.inicio_utc.astimezone(tz)
                cur_e = ev.fin_utc.astimezone(tz)
                new_s = _parse_local_datetime(str(params["inicio"]), timezone_name) if params.get("inicio") else cur_s
                new_e = _parse_local_datetime(str(params["fin"]), timezone_name) if params.get("fin") else cur_e
                payload["daily_load"] = self._serialize_daily_load_for_fp(daily_load)
                payload["calendar_window"] = self._serialize_calendar_window_for_fp(
                    min(cur_s.date(), new_s.date()),
                    max(cur_e.date(), new_e.date()),
                    daily_load,
                )
            return _hash_fingerprint(payload)

        if tool_name == "prepare_schedule_simulation":
            scenario = str(params["scenario_type"])
            state: dict[str, Any] = {
                "tool": tool_name,
                "scenario_type": scenario,
                "daily_load": self._serialize_daily_load_for_fp(daily_load),
            }
            window_end = ref_day + timedelta(days=14)
            if params.get("activity_id"):
                act = self._activities_uc.get_activity(int(params["activity_id"]))
                if act is not None:
                    state["activity"] = (
                        act.id,
                        act.nombre,
                        act.fecha_entrega.isoformat(),
                        act.estado.value,
                        act.tiempo_estimado_min,
                        act.plan.version_vigente_id if act.plan else None,
                    )
                    window_end = max(window_end, act.fecha_entrega)
                else:
                    state["activity"] = None
            if params.get("new_deadline"):
                window_end = max(window_end, _parse_iso_date(str(params["new_deadline"])))
            if params.get("hypothetical_deadline"):
                window_end = max(window_end, _parse_iso_date(str(params["hypothetical_deadline"])))
            state["calendar_window"] = self._serialize_calendar_window_for_fp(
                ref_day,
                window_end,
                daily_load,
                horario_id_override=params.get("horario_id"),
            )
            return _hash_fingerprint(state)

        if tool_name == "prepare_calendar_sync":
            subs = self._sync_subs_uc.list_subscriptions()
            target_id = params.get("subscription_id")
            if target_id is not None:
                subs = [s for s in subs if s.id == int(target_id)]
            target_prefixes = tuple(f"icsurl:{s.id}:" for s in subs if s.id is not None)
            ext_events = [
                serialize_external_event_for_fingerprint(ev)
                for ev in self._calendar_events_uc.list_events()
                if ev.tipo_evento == CalendarEventType.EXTERNO_SYNC
                and (
                    not target_prefixes
                    or any((ev.external_uid or "").startswith(pfx) for pfx in target_prefixes)
                )
            ]
            ext_events.sort(
                key=lambda item: (
                    str(item["external_uid"]),
                    str(item["inicio_utc"]),
                    str(item["fin_utc"]),
                    str(item["recurrence_instance_date"] or ""),
                    str(item["titulo"]),
                )
            )
            return _hash_fingerprint(
                {
                    "tool": tool_name,
                    "subs": [serialize_subscription_for_fingerprint(s) for s in subs],
                    "external_sync_events": ext_events,
                }
            )

        return _hash_fingerprint({"tool": tool_name, "params": params})

    def _capture_precondition_metadata(
        self,
        tool_name: str,
        parsed: BaseModel,
        *,
        timezone_name: str,
    ) -> dict[str, Any]:
        """Captura instantaneas previas completas para las 11 herramientas de escritura (Auditoria 5 R3 H-01)."""
        _ = timezone_name
        if tool_name == "prepare_create_activity":
            acts = self._activities_uc.list_activities()
            return {"_audit_pre_activity_ids": [a.id for a in acts if a.id is not None]}

        if tool_name == "prepare_edit_activity":
            assert isinstance(parsed, PrepareEditActivityArgs)
            act = self._activities_uc.get_activity(parsed.activity_id)
            if act is None:
                return {}
            return {
                "_audit_pre_activity_state": {
                    "nombre": act.nombre,
                    "fecha_entrega": act.fecha_entrega.isoformat(),
                    "hora_entrega": act.hora_entrega.strftime("%H:%M") if act.hora_entrega else None,
                    "categoria": act.categoria.value,
                    "prioridad": act.prioridad.value,
                    "tiempo_estimado_min": act.tiempo_estimado_min,
                    "objetivos": act.objetivos,
                    "notas": act.notas,
                    "estado": act.estado.value,
                }
            }

        if tool_name == "prepare_complete_activity":
            assert isinstance(parsed, PrepareCompleteActivityArgs)
            act = self._activities_uc.get_activity(parsed.activity_id)
            if act is None:
                return {}
            return {"_audit_pre_activity_status": act.estado.value}

        if tool_name == "prepare_create_reminder_event":
            evs = self._calendar_events_uc.list_events()
            return {"_audit_pre_event_ids": [ev.id for ev in evs if ev.id is not None]}

        if tool_name == "prepare_edit_event":
            assert isinstance(parsed, PrepareEditEventArgs)
            ev = self._calendar_events_uc.get_event(parsed.event_id)
            if ev is None:
                return {}
            return {
                "_audit_pre_event_state": {
                    "titulo": ev.titulo,
                    "inicio_utc": ev.inicio_utc.isoformat(),
                    "fin_utc": ev.fin_utc.isoformat(),
                    "descripcion": ev.descripcion,
                    "ubicacion_texto": ev.ubicacion_texto,
                    "bloquea_disponibilidad": ev.bloquea_disponibilidad,
                }
            }

        if tool_name == "prepare_delete_event":
            assert isinstance(parsed, PrepareDeleteEventArgs)
            ev = self._calendar_events_uc.get_event(parsed.event_id)
            if ev is None:
                return {"_audit_pre_event_exists": False}
            return {
                "_audit_pre_event_exists": True,
                "_audit_pre_event_title": ev.titulo,
                "_audit_pre_event_inicio_utc": ev.inicio_utc.isoformat(),
            }

        if tool_name in ("prepare_development_plan", "prepare_plan_reorganization"):
            assert isinstance(parsed, (PrepareDevelopmentPlanArgs, PreparePlanReorganizationArgs))
            act_id = int(parsed.activity_id)
            act = self._activities_uc.get_activity(act_id)
            ver_id = act.plan.version_vigente_id if act and act.plan else None
            ver = self._activities_uc.get_plan_version(ver_id) if ver_id is not None else None
            return {
                "_audit_pre_plan_version_id": ver_id,
                "_audit_pre_plan_version_number": ver.numero_version if ver else 0,
            }

        if tool_name == "prepare_schedule_simulation":
            assert isinstance(parsed, PrepareScheduleSimulationArgs)
            if parsed.scenario_type == "insert_hypothetical_activity":
                acts = self._activities_uc.list_activities()
                return {"_audit_pre_activity_ids": [a.id for a in acts if a.id is not None]}
            if parsed.scenario_type == "move_deadline" and parsed.activity_id is not None:
                act = self._activities_uc.get_activity(parsed.activity_id)
                ver_id = act.plan.version_vigente_id if act and act.plan else None
                return {
                    "_audit_pre_deadline": act.fecha_entrega.isoformat() if act else None,
                    "_audit_pre_plan_version_id": ver_id,
                }
            if parsed.scenario_type == "swap_group" and parsed.horario_id is not None:
                with self._uow_factory() as uow:
                    sched = uow.schedule_repo.get_schedule(parsed.horario_id)
                    ver = (
                        uow.schedule_repo.get_version_detailed(sched.version_activa_id)
                        if sched and sched.version_activa_id is not None
                        else None
                    )
                    return {
                        "_audit_pre_schedule_version_id": (
                            sched.version_activa_id if sched else None
                        ),
                        "_audit_pre_schedule_group_ids": (
                            [g.grupo_id for g in ver.grupos] if ver else []
                        ),
                    }
            return {}

        if tool_name == "prepare_calendar_sync":
            assert isinstance(parsed, PrepareCalendarSyncArgs)
            subs = [s for s in self._sync_subs_uc.list_subscriptions() if s.habilitada]
            if parsed.subscription_id is not None:
                subs = [s for s in subs if s.id == parsed.subscription_id]
            pre_run_ids: dict[str, list[int]] = {}
            pre_sub_fps: dict[str, str] = {}
            target_ids: list[int] = []
            with self._uow_factory() as uow:
                for s in subs:
                    if s.id is not None:
                        target_ids.append(s.id)
                        runs = uow.sync_repo.list_sync_runs(conexion_id=s.id, limit=50)
                        pre_run_ids[str(s.id)] = [r.id for r in runs if r.id is not None]
                        pre_sub_fps[str(s.id)] = compute_single_subscription_fingerprint(uow, s.id)
            return {
                "_audit_is_batch_sync": parsed.subscription_id is None,
                "_audit_target_subscription_ids": target_ids,
                "_audit_pre_sub_fingerprints": pre_sub_fps,
                "_audit_pre_sync_timestamps": {
                    str(s.id): (s.last_sync_at.isoformat() if s.last_sync_at else None)
                    for s in subs
                    if s.id is not None
                },
                "_audit_pre_sync_run_ids": pre_run_ids,
            }

        if tool_name == "prepare_session_reschedule":
            assert isinstance(parsed, PrepareSessionRescheduleArgs)
            ev = self._calendar_events_uc.get_event(parsed.event_id)
            if ev is None:
                return {}
            return {
                "_audit_pre_exdates": [d.isoformat() for d in ev.exdates],
                "_audit_pre_inicio_utc": ev.inicio_utc.isoformat(),
                "_audit_pre_fin_utc": ev.fin_utc.isoformat(),
                "_audit_has_rrule": bool(ev.recurrencia_rrule),
            }

        return {}

    def _is_domain_unmodified_for_tool(
        self,
        tool_name: str,
        parsed: BaseModel,
        preview: dict[str, Any],
        timezone_name: str,
    ) -> bool:
        """Determina si el dominio conserva exactamente el estado previo (sin cambios ni externos)."""
        if tool_name == "prepare_create_activity":
            assert isinstance(parsed, PrepareCreateActivityArgs)
            if "_audit_pre_activity_ids" not in preview:
                return False
            pre_ids = set(preview.get("_audit_pre_activity_ids") or ())
            due_d = _parse_iso_date(parsed.fecha_entrega)
            due_t = _parse_hhmm(parsed.hora_entrega)
            matches = [
                a
                for a in self._activities_uc.list_activities()
                if a.id is not None
                and a.id not in pre_ids
                and a.nombre.strip() == parsed.nombre.strip()
                and a.fecha_entrega == due_d
                and a.hora_entrega == due_t
            ]
            return len(matches) == 0

        if tool_name == "prepare_edit_activity":
            assert isinstance(parsed, PrepareEditActivityArgs)
            act = self._activities_uc.get_activity(parsed.activity_id)
            pre = preview.get("_audit_pre_activity_state")
            if act is None or not isinstance(pre, dict):
                return False
            cur_matches_proposal = True
            has_check = False
            if parsed.nombre is not None:
                has_check = True
                cur_matches_proposal = cur_matches_proposal and (
                    act.nombre.strip() == parsed.nombre.strip()
                )
            if parsed.fecha_entrega is not None:
                has_check = True
                cur_matches_proposal = cur_matches_proposal and (
                    act.fecha_entrega == _parse_iso_date(parsed.fecha_entrega)
                )
            if parsed.hora_entrega is not None:
                has_check = True
                cur_matches_proposal = cur_matches_proposal and (
                    act.hora_entrega == _parse_hhmm(parsed.hora_entrega)
                )
            if parsed.categoria is not None:
                has_check = True
                cur_matches_proposal = cur_matches_proposal and (
                    act.categoria.value == parsed.categoria
                )
            if parsed.prioridad is not None:
                has_check = True
                cur_matches_proposal = cur_matches_proposal and (
                    act.prioridad.value == parsed.prioridad
                )
            if parsed.tiempo_estimado_min is not None:
                has_check = True
                cur_matches_proposal = cur_matches_proposal and (
                    act.tiempo_estimado_min == parsed.tiempo_estimado_min
                )
            if parsed.objetivos is not None:
                has_check = True
                cur_matches_proposal = cur_matches_proposal and (
                    act.objetivos == parsed.objetivos
                )
            if parsed.notas is not None:
                has_check = True
                cur_matches_proposal = cur_matches_proposal and (act.notas == parsed.notas)
            return has_check and not cur_matches_proposal

        if tool_name == "prepare_complete_activity":
            assert isinstance(parsed, PrepareCompleteActivityArgs)
            act = self._activities_uc.get_activity(parsed.activity_id)
            return act is not None and act.estado != TaskStatus.COMPLETED

        if tool_name == "prepare_create_reminder_event":
            assert isinstance(parsed, PrepareCreateReminderEventArgs)
            if "_audit_pre_event_ids" not in preview:
                return False
            pre_ev_ids = set(preview.get("_audit_pre_event_ids") or ())
            start_utc = _parse_local_datetime(parsed.inicio, timezone_name).astimezone(UTC)
            end_utc = _parse_local_datetime(parsed.fin, timezone_name).astimezone(UTC)
            matches_ev = [
                ev
                for ev in self._calendar_events_uc.list_events()
                if ev.id is not None
                and ev.id not in pre_ev_ids
                and ev.titulo.strip() == parsed.titulo.strip()
                and ev.inicio_utc == start_utc
                and ev.fin_utc == end_utc
            ]
            return len(matches_ev) == 0

        if tool_name == "prepare_edit_event":
            assert isinstance(parsed, PrepareEditEventArgs)
            ev = self._calendar_events_uc.get_event(parsed.event_id)
            if ev is None or not isinstance(preview.get("_audit_pre_event_state"), dict):
                return False
            cur_matches = True
            has_check = False
            if parsed.titulo is not None:
                has_check = True
                cur_matches = cur_matches and (ev.titulo.strip() == parsed.titulo.strip())
            if parsed.inicio is not None:
                has_check = True
                cur_matches = cur_matches and (
                    ev.inicio_utc == _parse_local_datetime(parsed.inicio, timezone_name).astimezone(UTC)
                )
            if parsed.fin is not None:
                has_check = True
                cur_matches = cur_matches and (
                    ev.fin_utc == _parse_local_datetime(parsed.fin, timezone_name).astimezone(UTC)
                )
            if parsed.descripcion is not None:
                has_check = True
                cur_matches = cur_matches and (ev.descripcion == parsed.descripcion)
            if parsed.ubicacion is not None:
                has_check = True
                cur_matches = cur_matches and (ev.ubicacion_texto == parsed.ubicacion)
            if parsed.bloquea_disponibilidad is not None:
                has_check = True
                cur_matches = cur_matches and (
                    ev.bloquea_disponibilidad == parsed.bloquea_disponibilidad
                )
            return has_check and not cur_matches

        if tool_name == "prepare_delete_event":
            assert isinstance(parsed, PrepareDeleteEventArgs)
            return self._calendar_events_uc.get_event(parsed.event_id) is not None

        if tool_name in ("prepare_development_plan", "prepare_plan_reorganization"):
            assert isinstance(parsed, (PrepareDevelopmentPlanArgs, PreparePlanReorganizationArgs))
            act_id = int(parsed.activity_id)
            act = self._activities_uc.get_activity(act_id)
            if "_audit_pre_plan_version_id" not in preview:
                return False
            cur_ver_id = act.plan.version_vigente_id if act and act.plan else None
            return cur_ver_id == preview.get("_audit_pre_plan_version_id")

        if tool_name == "prepare_schedule_simulation":
            assert isinstance(parsed, PrepareScheduleSimulationArgs)
            if parsed.scenario_type == "move_deadline" and parsed.activity_id and parsed.new_deadline:
                act = self._activities_uc.get_activity(parsed.activity_id)
                return act is not None and act.fecha_entrega != _parse_iso_date(parsed.new_deadline)
            if parsed.scenario_type == "insert_hypothetical_activity":
                if "_audit_pre_activity_ids" not in preview:
                    return False
                pre_ids = set(preview.get("_audit_pre_activity_ids") or ())
                return not any(
                    a.id is not None
                    and a.id not in pre_ids
                    and a.nombre.strip() == parsed.hypothetical_name.strip()
                    for a in self._activities_uc.list_activities()
                )
            if parsed.scenario_type == "swap_group" and parsed.horario_id is not None:
                with self._uow_factory() as uow:
                    sched = uow.schedule_repo.get_schedule(parsed.horario_id)
                    return (
                        sched is not None
                        and sched.version_activa_id
                        == preview.get("_audit_pre_schedule_version_id")
                    )
            return False

        if tool_name == "prepare_calendar_sync":
            pre_ts_map = preview.get("_audit_pre_sync_timestamps")
            if not isinstance(pre_ts_map, dict) or not pre_ts_map:
                return False
            by_id = {
                str(s.id): s for s in self._sync_subs_uc.list_subscriptions() if s.id is not None
            }
            for sid_str, old_iso in pre_ts_map.items():
                sub = by_id.get(sid_str)
                cur_iso = (
                    sub.last_sync_at.astimezone(UTC).isoformat()
                    if sub is not None and sub.last_sync_at is not None
                    else None
                )
                if cur_iso != old_iso:
                    return False
            return True

        if tool_name == "prepare_session_reschedule":
            assert isinstance(parsed, PrepareSessionRescheduleArgs)
            ev = self._calendar_events_uc.get_event(parsed.event_id)
            if ev is None:
                return False
            if preview.get("_audit_has_rrule"):
                return _parse_iso_date(parsed.original_date) not in ev.exdates
            return (
                ev.inicio_utc.isoformat() == preview.get("_audit_pre_inicio_utc")
                and ev.fin_utc.isoformat() == preview.get("_audit_pre_fin_utc")
            )

        return False

    def verify_write_postcondition(
        self,
        tool_name: str,
        params: dict[str, Any],
        *,
        operation_id: int | None = None,
        idempotency_key: str | None = None,
        preview: dict[str, Any],
        claimed_at_utc: datetime | None,
        timezone_name: str,
    ) -> tuple[bool | None, str]:
        """Verifica de forma inequivoca la ejecucion de ESTA operacion concreta (Auditoria 5 R3 H-01).

        Exige obligatoriamente correlacion transaccional persistida en `operaciones_asistente_auditoria`
        vinculada a `operation_id` (+ `idempotency_key`) Y verificacion de pre/postcondicion sobre
        la entidad exacta. Ningun cambio externo equivalente puede satisfacer la recuperacion.

        Retorna:
        - `(True, motivo)`: recibo transaccional valido + postcondicion verificada para ESTA operacion.
        - `(False, motivo)`: sin recibo y dominio sin cambios respecto al estado previo (no aplicada).
        - `(None, motivo)`: sin recibo inequivoco o estado ambiguo/modificado externamente -> FAILED incierto.
        """
        _ = claimed_at_utc
        parsed = self.validate_arguments(tool_name, params)

        receipt: OperacionAsistenteAuditoria | None = None
        if operation_id is not None:
            with self._uow_factory() as uow:
                receipt = uow.assisgo_repo.get_execution_audit(operation_id)

        if receipt is None:
            if self._is_domain_unmodified_for_tool(tool_name, parsed, preview, timezone_name):
                return (
                    False,
                    "Sin registro transaccional de auditoría para esta operación y el dominio conserva su estado previo.",
                )
            return (
                None,
                "No existe registro transaccional de auditoría para esta operación; "
                "cualquier coincidencia en el dominio puede provenir de un actor externo o de un estado previo.",
            )

        if receipt.tool_name != tool_name:
            return (
                None,
                f"El registro de auditoría pertenece a '{receipt.tool_name}', no a '{tool_name}'.",
            )
        clean_idem = (idempotency_key or "").strip()
        if clean_idem and receipt.idempotency_key != clean_idem:
            return (
                None,
                "La clave de idempotencia del registro de auditoría no coincide con la operación.",
            )

        pre_state = receipt.pre_state or {}
        post_state = receipt.post_state or {}

        if tool_name == "prepare_create_activity":
            assert isinstance(parsed, PrepareCreateActivityArgs)
            created_id = receipt.entidad_id
            pre_ids = set(pre_state.get("_audit_pre_activity_ids") or preview.get("_audit_pre_activity_ids") or ())
            if created_id is None or created_id in pre_ids:
                return None, "El recibo de creación no identifica una nueva actividad válida."
            act = self._activities_uc.get_activity(created_id)
            if act is not None and act.nombre.strip() == parsed.nombre.strip():
                return (
                    True,
                    f"Recibo transaccional #{receipt.id} confirma creación de actividad #{act.id} («{act.nombre}»).",
                )
            return None, f"La actividad auditada #{created_id} no coincide con el estado actual."

        if tool_name == "prepare_edit_activity":
            assert isinstance(parsed, PrepareEditActivityArgs)
            if receipt.entidad_id != parsed.activity_id:
                return None, "El recibo de edición no corresponde a la actividad objetivo."
            act = self._activities_uc.get_activity(parsed.activity_id)
            if act is None:
                return None, f"La actividad auditada #{parsed.activity_id} ya no existe."
            pre_act = pre_state.get("_audit_pre_activity_state") or preview.get("_audit_pre_activity_state")
            if not isinstance(pre_act, dict):
                return None, "Sin estado previo registrado para verificar la transición de edición."
            checks: list[bool] = []
            if parsed.nombre is not None:
                checks.append(act.nombre.strip() == parsed.nombre.strip())
            if parsed.fecha_entrega is not None:
                checks.append(act.fecha_entrega == _parse_iso_date(parsed.fecha_entrega))
            if parsed.hora_entrega is not None:
                checks.append(act.hora_entrega == _parse_hhmm(parsed.hora_entrega))
            if parsed.categoria is not None:
                checks.append(act.categoria.value == parsed.categoria)
            if parsed.prioridad is not None:
                checks.append(act.prioridad.value == parsed.prioridad)
            if parsed.tiempo_estimado_min is not None:
                checks.append(act.tiempo_estimado_min == parsed.tiempo_estimado_min)
            if parsed.objetivos is not None:
                checks.append(act.objetivos == parsed.objetivos)
            if parsed.notas is not None:
                checks.append(act.notas == parsed.notas)
            if checks and all(checks):
                return (
                    True,
                    f"Recibo transaccional #{receipt.id} confirma edición de actividad #{act.id}.",
                )
            return None, f"Estado actual de actividad #{act.id} diverge del recibo transaccional."

        if tool_name == "prepare_complete_activity":
            assert isinstance(parsed, PrepareCompleteActivityArgs)
            if receipt.entidad_id != parsed.activity_id:
                return None, "El recibo de finalización no corresponde a la actividad objetivo."
            pre_status = pre_state.get("_audit_pre_activity_status") or preview.get(
                "_audit_pre_activity_status"
            )
            if not pre_status or pre_status == TaskStatus.COMPLETED.value:
                return (
                    None,
                    "No se demuestra que la actividad estuviera en un estado distinto de Finalizado antes de esta operación.",
                )
            act = self._activities_uc.get_activity(parsed.activity_id)
            if act is not None and act.estado == TaskStatus.COMPLETED:
                return (
                    True,
                    f"Recibo transaccional #{receipt.id} confirma transición {pre_status} -> {act.estado.value} en actividad #{act.id}.",
                )
            return None, f"La actividad #{parsed.activity_id} no se encuentra en estado Finalizado."

        if tool_name == "prepare_create_reminder_event":
            assert isinstance(parsed, PrepareCreateReminderEventArgs)
            ev_id = receipt.entidad_id
            pre_ev_ids = set(pre_state.get("_audit_pre_event_ids") or preview.get("_audit_pre_event_ids") or ())
            if ev_id is None or ev_id in pre_ev_ids:
                return None, "El recibo no identifica un nuevo evento creado."
            ev = self._calendar_events_uc.get_event(ev_id)
            if ev is not None and ev.titulo.strip() == parsed.titulo.strip():
                return (
                    True,
                    f"Recibo transaccional #{receipt.id} confirma creación de evento #{ev.id} («{ev.titulo}»).",
                )
            return None, f"El evento auditado #{ev_id} no coincide con el estado actual."

        if tool_name == "prepare_edit_event":
            assert isinstance(parsed, PrepareEditEventArgs)
            if receipt.entidad_id != parsed.event_id:
                return None, "El recibo de edición no corresponde al evento objetivo."
            ev = self._calendar_events_uc.get_event(parsed.event_id)
            if ev is None:
                return None, f"El evento auditado #{parsed.event_id} ya no existe."
            pre_ev = pre_state.get("_audit_pre_event_state") or preview.get("_audit_pre_event_state")
            if not isinstance(pre_ev, dict):
                return None, "Sin estado previo registrado para verificar la edición del evento."
            ev_checks: list[bool] = []
            if parsed.titulo is not None:
                ev_checks.append(ev.titulo.strip() == parsed.titulo.strip())
            if parsed.inicio is not None:
                ev_checks.append(
                    ev.inicio_utc == _parse_local_datetime(parsed.inicio, timezone_name).astimezone(UTC)
                )
            if parsed.fin is not None:
                ev_checks.append(
                    ev.fin_utc == _parse_local_datetime(parsed.fin, timezone_name).astimezone(UTC)
                )
            if parsed.descripcion is not None:
                ev_checks.append(ev.descripcion == parsed.descripcion)
            if parsed.ubicacion is not None:
                ev_checks.append(ev.ubicacion_texto == parsed.ubicacion)
            if parsed.bloquea_disponibilidad is not None:
                ev_checks.append(ev.bloquea_disponibilidad == parsed.bloquea_disponibilidad)
            if ev_checks and all(ev_checks):
                return (
                    True,
                    f"Recibo transaccional #{receipt.id} confirma edición del evento #{ev.id}.",
                )
            return None, f"Estado actual del evento #{ev.id} diverge del recibo transaccional."

        if tool_name == "prepare_delete_event":
            assert isinstance(parsed, PrepareDeleteEventArgs)
            if receipt.entidad_id != parsed.event_id:
                return None, "El recibo de eliminación no corresponde al evento objetivo."
            existed_before = pre_state.get("_audit_pre_event_exists", preview.get("_audit_pre_event_exists"))
            if existed_before is not True:
                return None, "No consta existencia previa del evento antes de la operación."
            if self._calendar_events_uc.get_event(parsed.event_id) is None:
                return (
                    True,
                    f"Recibo transaccional #{receipt.id} confirma eliminación del evento #{parsed.event_id}.",
                )
            return None, f"El evento #{parsed.event_id} sigue existiendo pese al recibo."

        if tool_name in ("prepare_development_plan", "prepare_plan_reorganization"):
            act_id = int(params["activity_id"])
            audited_ver_id = receipt.entidad_id or post_state.get("version_id")
            pre_ver_id = pre_state.get("_audit_pre_plan_version_id", preview.get("_audit_pre_plan_version_id"))
            pre_ver_num = int(
                pre_state.get(
                    "_audit_pre_plan_version_number",
                    preview.get("_audit_pre_plan_version_number") or 0,
                )
            )
            if not isinstance(audited_ver_id, int) or audited_ver_id == pre_ver_id:
                return None, "El recibo no identifica una nueva versión de plan distinta de la previa."
            ver = self._activities_uc.get_plan_version(audited_ver_id)
            act = self._activities_uc.get_activity(act_id)
            if (
                ver is not None
                and act is not None
                and act.plan is not None
                and ver.numero_version > pre_ver_num
            ):
                return (
                    True,
                    f"Recibo transaccional #{receipt.id} confirma creación de plan v{ver.numero_version} (#{ver.id}).",
                )
            return None, "La versión de plan auditada no se encuentra consistente en SQLite."

        if tool_name == "prepare_schedule_simulation":
            assert isinstance(parsed, PrepareScheduleSimulationArgs)
            if parsed.scenario_type == "insert_hypothetical_activity":
                new_id = receipt.entidad_id
                pre_ids = set(pre_state.get("_audit_pre_activity_ids") or preview.get("_audit_pre_activity_ids") or ())
                if new_id is not None and new_id not in pre_ids and self._activities_uc.get_activity(new_id) is not None:
                    return (
                        True,
                        f"Recibo transaccional #{receipt.id} confirma inserción de actividad #{new_id}.",
                    )
                return None, "La actividad hipotética auditada no coincide en SQLite."
            if parsed.scenario_type == "move_deadline" and parsed.activity_id and parsed.new_deadline:
                act = self._activities_uc.get_activity(parsed.activity_id)
                if (
                    receipt.entidad_id == parsed.activity_id
                    and act is not None
                    and act.fecha_entrega == _parse_iso_date(parsed.new_deadline)
                ):
                    return (
                        True,
                        f"Recibo transaccional #{receipt.id} confirma cambio de fecha límite a {parsed.new_deadline}.",
                    )
                return None, "La fecha de entrega auditada no coincide con el estado actual."
            if parsed.scenario_type == "swap_group" and parsed.horario_id is not None:
                pre_sv = pre_state.get(
                    "_audit_pre_schedule_version_id",
                    preview.get("_audit_pre_schedule_version_id"),
                )
                post_sv = post_state.get("schedule_version_id")
                with self._uow_factory() as uow:
                    sched = uow.schedule_repo.get_schedule(parsed.horario_id)
                if (
                    sched is not None
                    and isinstance(post_sv, int)
                    and post_sv != pre_sv
                    and uow.schedule_repo is not None
                ):
                    return (
                        True,
                        f"Recibo transaccional #{receipt.id} confirma cambio de grupo en horario #{parsed.horario_id} (versión #{post_sv}).",
                    )
                return None, "La versión de horario auditada tras swap_group no es verificable."
            return None, "Tipo de simulación no verificable."

        if tool_name == "prepare_calendar_sync":
            assert isinstance(parsed, PrepareCalendarSyncArgs)
            if operation_id is None:
                return None, "Falta operation_id para verificar correlación de sincronización."
            audited_run_ids = set(
                int(rid) for rid in (post_state.get("sync_run_ids") or ()) if rid is not None
            )
            with self._uow_factory() as uow:
                op_runs = uow.sync_repo.list_sync_runs_by_operation(operation_id)
            if any(
                r.estado
                not in (SyncRunStatus.SUCCESS, SyncRunStatus.NOT_MODIFIED, SyncRunStatus.PARTIAL)
                for r in op_runs
            ):
                return (
                    None,
                    "Existen corridas Sync pendientes o fallidas vinculadas a esta operación.",
                )
            valid_runs = [
                r
                for r in op_runs
                if r.id is not None
                and r.estado
                in (SyncRunStatus.SUCCESS, SyncRunStatus.NOT_MODIFIED, SyncRunStatus.PARTIAL)
                and (not audited_run_ids or r.id in audited_run_ids)
            ]
            if parsed.subscription_id is None:
                raw_targets: Any = None
                if "_audit_target_subscription_ids" in pre_state:
                    raw_targets = pre_state["_audit_target_subscription_ids"]
                elif "_audit_target_subscription_ids" in preview:
                    raw_targets = preview["_audit_target_subscription_ids"]
                elif "target_subscription_ids" in post_state:
                    raw_targets = post_state["target_subscription_ids"]

                if not isinstance(raw_targets, list):
                    return None, "Faltan metadatos válidos de suscripciones objetivo del lote."
                target_sub_ids: list[int] = []
                for item in raw_targets:
                    if isinstance(item, bool) or not isinstance(item, int) or item < 1:
                        return None, "Metadatos corruptos en suscripciones objetivo del lote."
                    target_sub_ids.append(item)

                if not target_sub_ids:
                    if (
                        not op_runs
                        and post_state.get("batch") is True
                        and post_state.get("subscription_ids") == []
                        and post_state.get("sync_run_ids") == []
                    ):
                        return (
                            True,
                            f"Recibo transaccional #{receipt.id} confirma lote vacío de sincronización.",
                        )
                    return None, "Estado incoherente para lote vacío de sincronización."
                covered_subs: set[int] = set()
                for r in valid_runs:
                    if clean_idem:
                        expected_k = derive_batch_subscription_idempotency_key(
                            clean_idem, r.conexion_id
                        )
                        if r.idempotency_key != expected_k:
                            continue
                    covered_subs.add(r.conexion_id)
                if not all(sid in covered_subs for sid in target_sub_ids):
                    return (
                        None,
                        f"Lote incompleto: {len(covered_subs)}/{len(target_sub_ids)} suscripciones verificadas.",
                    )
                return (
                    True,
                    f"Recibo transaccional #{receipt.id} confirma lote completo ({len(target_sub_ids)}/{len(target_sub_ids)} suscripciones).",
                )
            if valid_runs:
                return (
                    True,
                    f"Recibo transaccional #{receipt.id} confirma {len(valid_runs)} corrida(s) Sync vinculadas a la operación #{operation_id}.",
                )
            return None, "No existen corridas Sync exitosas vinculadas a esta operación."

        if tool_name == "prepare_session_reschedule":
            assert isinstance(parsed, PrepareSessionRescheduleArgs)
            if receipt.entidad_id != parsed.event_id:
                return None, "El recibo de reprogramación no corresponde al evento objetivo."
            ev = self._calendar_events_uc.get_event(parsed.event_id)
            if ev is None:
                return None, f"El evento #{parsed.event_id} no existe."
            orig_d = _parse_iso_date(parsed.original_date)
            new_s_utc = _parse_local_datetime(parsed.new_inicio, timezone_name).astimezone(UTC)
            new_e_utc = _parse_local_datetime(parsed.new_fin, timezone_name).astimezone(UTC)
            has_rrule = pre_state.get("_audit_has_rrule", preview.get("_audit_has_rrule"))
            if has_rrule:
                if orig_d in ev.exdates:
                    return (
                        True,
                        f"Recibo transaccional #{receipt.id} confirma reprogramación de ocurrencia {orig_d.isoformat()}.",
                    )
                return None, f"La fecha {orig_d.isoformat()} no figura en exdates."
            if ev.inicio_utc == new_s_utc and ev.fin_utc == new_e_utc:
                return (
                    True,
                    f"Recibo transaccional #{receipt.id} confirma reprogramación del evento #{ev.id}.",
                )
            return None, f"El evento #{ev.id} no refleja el nuevo horario auditado."

        return None, f"Sin verificador de postcondición para {tool_name}."

    def _build_write_preview(
        self,
        tool_name: str,
        parsed: BaseModel,
        *,
        daily_load: DailyLoadSettingsSnapshot,
        timezone_name: str,
        reference_now: datetime | None,
    ) -> dict[str, Any]:
        tz = ZoneInfo(timezone_name)
        today = (reference_now.astimezone(tz) if reference_now is not None else datetime.now(tz)).date()

        if tool_name == "prepare_create_activity":
            assert isinstance(parsed, PrepareCreateActivityArgs)
            due_d = _parse_iso_date(parsed.fecha_entrega)
            due_t = _parse_hhmm(parsed.hora_entrega)
            return {
                "title": "Registrar nueva actividad en Tasks",
                "summary": f"Crear «{parsed.nombre.strip()}» para el {due_d.isoformat()}"
                + (f" a las {due_t.strftime('%H:%M')}" if due_t else ""),
                "before": None,
                "after": {
                    "Nombre": parsed.nombre.strip(),
                    "Entrega": due_d.isoformat() + (f" {due_t.strftime('%H:%M')}" if due_t else ""),
                    "Categoría": parsed.categoria,
                    "Prioridad": parsed.prioridad,
                    "Esfuerzo estimado": f"{parsed.tiempo_estimado_min} min",
                },
                "danger": False,
            }

        if tool_name == "prepare_edit_activity":
            assert isinstance(parsed, PrepareEditActivityArgs)
            act = self._activities_uc.get_activity(parsed.activity_id)
            if act is None:
                raise DomainValidationError(f"No existe la actividad #{parsed.activity_id}.")
            new_date = _parse_iso_date(parsed.fecha_entrega) if parsed.fecha_entrega else act.fecha_entrega
            new_time = _parse_hhmm(parsed.hora_entrega) if parsed.hora_entrega is not None else act.hora_entrega
            return {
                "title": f"Editar actividad #{act.id}",
                "summary": f"Actualizar datos de «{act.nombre}».",
                "before": {
                    "Nombre": act.nombre,
                    "Entrega": act.fecha_entrega.isoformat()
                    + (f" {act.hora_entrega.strftime('%H:%M')}" if act.hora_entrega else ""),
                    "Prioridad": act.prioridad.value,
                    "Esfuerzo": f"{act.tiempo_estimado_min} min",
                },
                "after": {
                    "Nombre": (parsed.nombre or act.nombre).strip(),
                    "Entrega": new_date.isoformat()
                    + (f" {new_time.strftime('%H:%M')}" if new_time else ""),
                    "Prioridad": parsed.prioridad or act.prioridad.value,
                    "Esfuerzo": f"{parsed.tiempo_estimado_min or act.tiempo_estimado_min} min",
                },
                "danger": False,
            }

        if tool_name == "prepare_complete_activity":
            assert isinstance(parsed, PrepareCompleteActivityArgs)
            act = self._activities_uc.get_activity(parsed.activity_id)
            if act is None:
                raise DomainValidationError(f"No existe la actividad #{parsed.activity_id}.")
            return {
                "title": "Confirmar cierre de actividad (RF-14)",
                "summary": f"Marcar «{act.nombre}» como Finalizada.",
                "before": {"Estado": act.estado.value},
                "after": {"Estado": TaskStatus.COMPLETED.value, "Nota": parsed.nota},
                "danger": False,
            }

        if tool_name == "prepare_create_reminder_event":
            assert isinstance(parsed, PrepareCreateReminderEventArgs)
            start_dt = _parse_local_datetime(parsed.inicio, timezone_name)
            end_dt = _parse_local_datetime(parsed.fin, timezone_name)
            if end_dt <= start_dt:
                raise DomainValidationError("La hora de fin del evento debe ser posterior al inicio.")
            return {
                "title": "Crear evento / recordatorio en Calendario",
                "summary": f"Agendar «{parsed.titulo.strip()}» el {start_dt.strftime('%Y-%m-%d %H:%M')}–{end_dt.strftime('%H:%M')}.",
                "before": None,
                "after": {
                    "Título": parsed.titulo.strip(),
                    "Inicio": start_dt.strftime("%Y-%m-%d %H:%M"),
                    "Fin": end_dt.strftime("%Y-%m-%d %H:%M"),
                    "Bloquea disponibilidad": "Sí" if parsed.bloquea_disponibilidad else "No",
                },
                "danger": False,
            }

        if tool_name == "prepare_edit_event":
            assert isinstance(parsed, PrepareEditEventArgs)
            ev = self._calendar_events_uc.get_event(parsed.event_id)
            if ev is None:
                raise DomainValidationError(f"No existe el evento #{parsed.event_id}.")
            if ev.tipo_evento in (CalendarEventType.EXTERNO_SYNC, CalendarEventType.SESION_TRABAJO):
                raise DomainValidationError(
                    "Este evento es de solo lectura o pertenece a una sesión de Tasks y no puede editarse directamente."
                )
            cur_s = ev.inicio_utc.astimezone(tz)
            cur_e = ev.fin_utc.astimezone(tz)
            new_s = _parse_local_datetime(parsed.inicio, timezone_name) if parsed.inicio else cur_s
            new_e = _parse_local_datetime(parsed.fin, timezone_name) if parsed.fin else cur_e
            if new_e <= new_s:
                raise DomainValidationError("La nueva hora de fin debe ser posterior al inicio.")
            return {
                "title": f"Editar evento #{ev.id}",
                "summary": f"Modificar «{ev.titulo}» en Calendario.",
                "before": {
                    "Título": ev.titulo,
                    "Horario": f"{cur_s.strftime('%Y-%m-%d %H:%M')}–{cur_e.strftime('%H:%M')}",
                },
                "after": {
                    "Título": (parsed.titulo or ev.titulo).strip(),
                    "Horario": f"{new_s.strftime('%Y-%m-%d %H:%M')}–{new_e.strftime('%H:%M')}",
                },
                "danger": False,
            }

        if tool_name == "prepare_delete_event":
            assert isinstance(parsed, PrepareDeleteEventArgs)
            ev = self._calendar_events_uc.get_event(parsed.event_id)
            if ev is None:
                raise DomainValidationError(f"No existe el evento #{parsed.event_id}.")
            if ev.tipo_evento in (CalendarEventType.EXTERNO_SYNC, CalendarEventType.SESION_TRABAJO):
                raise DomainValidationError(
                    "No se puede eliminar un evento externo sincronizado o vinculado a Tasks."
                )
            cur_s = ev.inicio_utc.astimezone(tz)
            return {
                "title": f"Eliminar evento #{ev.id}",
                "summary": f"Eliminar «{ev.titulo}» ({cur_s.strftime('%Y-%m-%d %H:%M')}).",
                "before": {"Título": ev.titulo, "Inicio": cur_s.strftime("%Y-%m-%d %H:%M")},
                "after": {"Acción": "Eliminación definitiva del evento personal"},
                "danger": True,
            }

        if tool_name == "prepare_development_plan":
            assert isinstance(parsed, PrepareDevelopmentPlanArgs)
            act = self._activities_uc.get_activity(parsed.activity_id)
            if act is None:
                raise DomainValidationError(f"No existe la actividad #{parsed.activity_id}.")
            return {
                "title": "Generar plan de desarrollo",
                "summary": f"Crear plan y distribuir sesiones en calendario para «{act.nombre}».",
                "before": {
                    "Actividad": act.nombre,
                    "Plan actual": "Sí" if act.plan is not None else "Sin plan",
                },
                "after": {
                    "Entrega": act.fecha_entrega.isoformat(),
                    "Esfuerzo estimado": f"{act.tiempo_estimado_min} min",
                    "Modo": "Asistido por IA + calendario determinista" if parsed.use_ai else "Determinista (SIGA)",
                },
                "danger": False,
            }

        if tool_name == "prepare_plan_reorganization":
            assert isinstance(parsed, PreparePlanReorganizationArgs)
            act = self._activities_uc.get_activity(parsed.activity_id)
            if act is None or act.plan is None or act.plan.version_vigente_id is None:
                raise DomainValidationError("La actividad no tiene un plan vigente para reorganizar.")
            ver = self._activities_uc.get_plan_version(act.plan.version_vigente_id)
            completed_j = sum(1 for j in ver.jornadas if j.estado.value == "completada") if ver else 0
            pending_j = sum(1 for j in ver.jornadas if j.estado.value != "completada") if ver else 0
            return {
                "title": "Reorganizar plan de desarrollo",
                "summary": f"Crear nueva versión v{(ver.numero_version if ver else 1) + 1} para «{act.nombre}» preservando {completed_j} jornada(s) completadas.",
                "before": {
                    "Versión actual": f"v{ver.numero_version if ver else 1}",
                    "Jornadas completadas": str(completed_j),
                    "Jornadas pendientes": str(pending_j),
                },
                "after": {
                    "Nueva versión": f"v{(ver.numero_version if ver else 1) + 1}",
                    "Motivo": parsed.motivo,
                    "Inmutabilidad": "Conserva jornadas completadas, tiempo registrado e historial",
                },
                "danger": False,
            }

        if tool_name == "prepare_schedule_simulation":
            assert isinstance(parsed, PrepareScheduleSimulationArgs)
            req = self._build_what_if_request(parsed, today)
            sim_result = self._simulation_service.preview(
                req, daily_load, horario_id_override=parsed.horario_id
            )
            return {
                "title": f"Simulación What-If ({sim_result.scenario_type})",
                "summary": sim_result.resumen,
                "before": {
                    "Aplicable": "Sí" if sim_result.puede_aplicarse else "No",
                    "Conflictos detectados": str(len(sim_result.conflictos_nuevos)),
                },
                "after": {
                    "Cambio ocupación promedio": f"{sim_result.cambio_ocupacion_promedio_pct:+.1f}%",
                    "Minutos programables": f"{sim_result.sesiones_programables_min} min",
                    "Advertencias": "; ".join(sim_result.advertencias[:3]) or "Ninguna",
                },
                "applicable": sim_result.puede_aplicarse,
                "danger": False,
            }

        if tool_name == "prepare_calendar_sync":
            assert isinstance(parsed, PrepareCalendarSyncArgs)
            subs = [s for s in self._sync_subs_uc.list_subscriptions() if s.habilitada]
            if parsed.subscription_id is not None:
                subs = [s for s in subs if s.id == parsed.subscription_id]
                if not subs:
                    raise DomainValidationError(
                        f"No existe una suscripción habilitada con ID #{parsed.subscription_id}."
                    )
            return {
                "title": "Sincronizar calendarios externos (.ics)",
                "summary": f"Actualizar {len(subs)} suscripción(es) iCalendar habilitada(s).",
                "before": {"Suscripciones objetivo": ", ".join(s.nombre for s in subs) or "Ninguna"},
                "after": {"Acción": "Descarga condicional HTTPS (ETag / Last-Modified)"},
                "danger": False,
            }

        if tool_name == "prepare_session_reschedule":
            assert isinstance(parsed, PrepareSessionRescheduleArgs)
            ev = self._calendar_events_uc.get_event(parsed.event_id)
            if ev is None:
                raise DomainValidationError(f"No existe el evento #{parsed.event_id}.")
            orig_d = _parse_iso_date(parsed.original_date)
            new_s = _parse_local_datetime(parsed.new_inicio, timezone_name)
            new_e = _parse_local_datetime(parsed.new_fin, timezone_name)
            if new_e <= new_s:
                raise DomainValidationError("La nueva hora de fin debe ser posterior al inicio.")
            return {
                "title": f"Reprogramar ocurrencia de «{ev.titulo}»",
                "summary": f"Mover instancia del {orig_d.isoformat()} a {new_s.strftime('%Y-%m-%d %H:%M')}–{new_e.strftime('%H:%M')}.",
                "before": {"Fecha original": orig_d.isoformat()},
                "after": {"Nuevo horario": f"{new_s.strftime('%Y-%m-%d %H:%M')}–{new_e.strftime('%H:%M')}"},
                "danger": False,
            }

        raise DomainValidationError(f"Preview no soportado para {tool_name}.")

    # =====================================================================
    # EJECUCIÓN CONFIRMADA DE ESCRITURAS (SOLO DESDE ConfirmAssistantOpUseCase)
    # =====================================================================

    def _record_audit_receipt(
        self,
        *,
        operation_id: int | None,
        idempotency_key: str | None,
        tool_name: str,
        entidad_tipo: str,
        entidad_id: int | None,
        pre_state: dict[str, Any],
        post_state: dict[str, Any],
    ) -> None:
        if operation_id is None:
            return
        idem = (idempotency_key or f"op_{operation_id}").strip()[:64]
        with self._uow_factory() as uow:
            if uow.assisgo_repo.get_execution_audit(operation_id) is None:
                uow.assisgo_repo.record_execution_audit(
                    OperacionAsistenteAuditoria(
                        id=None,
                        operacion_id=operation_id,
                        idempotency_key=idem,
                        tool_name=tool_name,
                        entidad_tipo=entidad_tipo,
                        entidad_id=entidad_id,
                        pre_state=dict(pre_state),
                        post_state=dict(post_state),
                        executed_at=datetime.now(UTC),
                    )
                )
                uow.commit()

    def execute_confirmed_write(
        self,
        tool_name: str,
        params: dict[str, Any],
        *,
        daily_load: DailyLoadSettingsSnapshot,
        margin_table: MarginPolicyTable,
        timezone_name: str,
        reference_now: datetime | None = None,
        operation_id: int | None = None,
        idempotency_key: str | None = None,
        pre_state: dict[str, Any] | None = None,
        pre_commit_guard: Callable[[UnitOfWorkPort], None] | None = None,
    ) -> tuple[str, dict[str, Any]]:
        parsed = self.validate_arguments(tool_name, params)
        tz = ZoneInfo(timezone_name)
        today = (reference_now.astimezone(tz) if reference_now is not None else datetime.now(tz)).date()
        clean_idem = (idempotency_key or "").strip()[:64] or None

        # H-02: Deduplicacion de extremo a extremo en el limite de ejecucion real
        if clean_idem:
            with self._uow_factory() as uow:
                prev_audit = uow.assisgo_repo.get_execution_audit_by_idempotency_key(clean_idem)
                if prev_audit is not None:
                    prev_payload = dict(prev_audit.post_state)
                    prev_payload["idempotent_replay"] = True
                    return (
                        f"Efecto ya aplicado previamente (idempotencia '{clean_idem}', "
                        f"operación #{prev_audit.operacion_id}).",
                        prev_payload,
                    )

        # Capturar instantanea previa fresca combinada con metadatos del preview
        audit_pre: dict[str, Any] = dict(pre_state or {})
        fresh_pre = self._capture_precondition_metadata(
            tool_name, parsed, timezone_name=timezone_name
        )
        for k, v in fresh_pre.items():
            audit_pre.setdefault(k, v)

        if tool_name == "prepare_create_activity":
            assert isinstance(parsed, PrepareCreateActivityArgs)
            created = self._activities_uc.create_activity(
                CreateActivityCommand(
                    nombre=parsed.nombre.strip(),
                    fecha_entrega=_parse_iso_date(parsed.fecha_entrega),
                    hora_entrega=_parse_hhmm(parsed.hora_entrega),
                    categoria=TaskCategory(parsed.categoria),
                    prioridad=TaskPriority(parsed.prioridad),
                    tiempo_estimado_min=parsed.tiempo_estimado_min,
                    objetivos=parsed.objetivos,
                    notas=parsed.notas,
                    asignatura_id=parsed.asignatura_id,
                    timezone_name=timezone_name,
                )
            )
            payload: dict[str, Any] = {"activity_id": created.id, "nombre": created.nombre}
            self._record_audit_receipt(
                operation_id=operation_id,
                idempotency_key=clean_idem,
                tool_name=tool_name,
                entidad_tipo="actividad",
                entidad_id=created.id,
                pre_state=audit_pre,
                post_state=payload,
            )
            return (
                f"Actividad «{created.nombre}» (#{created.id}) creada correctamente.",
                payload,
            )

        if tool_name == "prepare_edit_activity":
            assert isinstance(parsed, PrepareEditActivityArgs)
            existing = self._activities_uc.get_activity(parsed.activity_id)
            if existing is None:
                raise DomainValidationError(f"Actividad #{parsed.activity_id} ya no existe.")
            updated = self._activities_uc.update_activity(
                UpdateActivityCommand(
                    activity_id=parsed.activity_id,
                    nombre=(parsed.nombre or existing.nombre).strip(),
                    fecha_entrega=(
                        _parse_iso_date(parsed.fecha_entrega)
                        if parsed.fecha_entrega
                        else existing.fecha_entrega
                    ),
                    hora_entrega=(
                        _parse_hhmm(parsed.hora_entrega)
                        if parsed.hora_entrega is not None
                        else existing.hora_entrega
                    ),
                    categoria=(
                        TaskCategory(parsed.categoria)
                        if parsed.categoria
                        else existing.categoria
                    ),
                    prioridad=(
                        TaskPriority(parsed.prioridad)
                        if parsed.prioridad
                        else existing.prioridad
                    ),
                    tiempo_estimado_min=(
                        parsed.tiempo_estimado_min
                        if parsed.tiempo_estimado_min is not None
                        else existing.tiempo_estimado_min
                    ),
                    objetivos=parsed.objetivos if parsed.objetivos is not None else existing.objetivos,
                    notas=parsed.notas if parsed.notas is not None else existing.notas,
                    asignatura_id=existing.asignatura_id,
                    duracion_sesion_preferida_min=existing.duracion_sesion_preferida_min,
                    timezone_name=timezone_name,
                )
            )
            payload = {"activity_id": updated.id, "nombre": updated.nombre}
            self._record_audit_receipt(
                operation_id=operation_id,
                idempotency_key=clean_idem,
                tool_name=tool_name,
                entidad_tipo="actividad",
                entidad_id=updated.id,
                pre_state=audit_pre,
                post_state=payload,
            )
            return (
                f"Actividad «{updated.nombre}» (#{updated.id}) actualizada.",
                payload,
            )

        if tool_name == "prepare_complete_activity":
            assert isinstance(parsed, PrepareCompleteActivityArgs)
            updated = self._activities_uc.change_status(
                ChangeActivityStatusCommand(
                    activity_id=parsed.activity_id,
                    new_status=TaskStatus.COMPLETED,
                    confirmed_by_user=True,
                    origin=StateChangeOrigin.ASSISGO,
                    nota=parsed.nota,
                )
            )
            payload = {"activity_id": updated.id, "estado": updated.estado.value}
            self._record_audit_receipt(
                operation_id=operation_id,
                idempotency_key=clean_idem,
                tool_name=tool_name,
                entidad_tipo="actividad",
                entidad_id=updated.id,
                pre_state=audit_pre,
                post_state=payload,
            )
            return (
                f"Actividad «{updated.nombre}» marcada como Finalizada.",
                payload,
            )

        if tool_name == "prepare_create_reminder_event":
            assert isinstance(parsed, PrepareCreateReminderEventArgs)
            ev = self._calendar_events_uc.create_event(
                CreateCalendarEventCommand(
                    titulo=parsed.titulo.strip(),
                    inicio_local=_parse_local_datetime(parsed.inicio, timezone_name),
                    fin_local=_parse_local_datetime(parsed.fin, timezone_name),
                    tipo_evento=CalendarEventType.PERSONAL,
                    descripcion=parsed.descripcion,
                    ubicacion_texto=parsed.ubicacion,
                    bloquea_disponibilidad=parsed.bloquea_disponibilidad,
                    timezone_name=timezone_name,
                )
            )
            payload = {"event_id": ev.id, "titulo": ev.titulo}
            self._record_audit_receipt(
                operation_id=operation_id,
                idempotency_key=clean_idem,
                tool_name=tool_name,
                entidad_tipo="evento_calendario",
                entidad_id=ev.id,
                pre_state=audit_pre,
                post_state=payload,
            )
            return (
                f"Evento «{ev.titulo}» (#{ev.id}) creado en el calendario.",
                payload,
            )

        if tool_name == "prepare_edit_event":
            assert isinstance(parsed, PrepareEditEventArgs)
            existing_ev = self._calendar_events_uc.get_event(parsed.event_id)
            if existing_ev is None:
                raise DomainValidationError(f"Evento #{parsed.event_id} ya no existe.")
            cur_s = existing_ev.inicio_utc.astimezone(tz)
            cur_e = existing_ev.fin_utc.astimezone(tz)
            updated_ev_edit = self._calendar_events_uc.update_event(
                UpdateCalendarEventCommand(
                    event_id=parsed.event_id,
                    titulo=(parsed.titulo or existing_ev.titulo).strip(),
                    inicio_local=(
                        _parse_local_datetime(parsed.inicio, timezone_name)
                        if parsed.inicio
                        else cur_s
                    ),
                    fin_local=(
                        _parse_local_datetime(parsed.fin, timezone_name)
                        if parsed.fin
                        else cur_e
                    ),
                    tipo_evento=existing_ev.tipo_evento,
                    descripcion=(
                        parsed.descripcion
                        if parsed.descripcion is not None
                        else existing_ev.descripcion
                    ),
                    ubicacion_texto=(
                        parsed.ubicacion
                        if parsed.ubicacion is not None
                        else existing_ev.ubicacion_texto
                    ),
                    todo_el_dia=existing_ev.todo_el_dia,
                    bloquea_disponibilidad=(
                        parsed.bloquea_disponibilidad
                        if parsed.bloquea_disponibilidad is not None
                        else existing_ev.bloquea_disponibilidad
                    ),
                    recurrencia_rrule=existing_ev.recurrencia_rrule,
                    color_hex=existing_ev.color_hex,
                    timezone_name=timezone_name,
                )
            )
            payload = {"event_id": updated_ev_edit.id, "titulo": updated_ev_edit.titulo}
            self._record_audit_receipt(
                operation_id=operation_id,
                idempotency_key=clean_idem,
                tool_name=tool_name,
                entidad_tipo="evento_calendario",
                entidad_id=updated_ev_edit.id,
                pre_state=audit_pre,
                post_state=payload,
            )
            return (
                f"Evento «{updated_ev_edit.titulo}» (#{updated_ev_edit.id}) actualizado.",
                payload,
            )

        if tool_name == "prepare_delete_event":
            assert isinstance(parsed, PrepareDeleteEventArgs)
            deleted = self._calendar_events_uc.delete_event(parsed.event_id)
            if not deleted:
                raise DomainValidationError(f"El evento #{parsed.event_id} no existía.")
            payload = {"event_id": parsed.event_id, "deleted": True}
            self._record_audit_receipt(
                operation_id=operation_id,
                idempotency_key=clean_idem,
                tool_name=tool_name,
                entidad_tipo="evento_calendario",
                entidad_id=parsed.event_id,
                pre_state=audit_pre,
                post_state=payload,
            )
            return (
                f"Evento #{parsed.event_id} eliminado del calendario.",
                payload,
            )

        if tool_name == "prepare_development_plan":
            assert isinstance(parsed, PrepareDevelopmentPlanArgs)
            res = self._generate_plan_uc.execute(
                GeneratePlanCommand(
                    actividad_id=parsed.activity_id,
                    daily_load=daily_load,
                    margin_table=margin_table,
                    override_margin_days=parsed.override_margin_days,
                    motivo_cambio="Plan generado con confirmación en AssisGo",
                    reference_today=today,
                    use_ai=parsed.use_ai,
                )
            )
            payload = {
                "activity_id": res.actividad.id,
                "version_id": res.version.id,
                "version_numero": res.version.numero_version,
                "sessions_created": res.sessions_created,
            }
            self._record_audit_receipt(
                operation_id=operation_id,
                idempotency_key=clean_idem,
                tool_name=tool_name,
                entidad_tipo="plan_desarrollo",
                entidad_id=res.version.id,
                pre_state=audit_pre,
                post_state=payload,
            )
            return (
                f"Plan v{res.version.numero_version} generado para «{res.actividad.nombre}» "
                f"con {res.sessions_created} sesión(es) agendadas.",
                payload,
            )

        if tool_name == "prepare_plan_reorganization":
            assert isinstance(parsed, PreparePlanReorganizationArgs)
            res = self._reorganize_plan_uc.execute(
                ReorganizePlanCommand(
                    actividad_id=parsed.activity_id,
                    motivo_cambio=parsed.motivo,
                    daily_load=daily_load,
                    margin_table=margin_table,
                    override_margin_days=parsed.override_margin_days,
                    reference_today=today,
                    use_ai=parsed.use_ai,
                )
            )
            payload = {
                "activity_id": res.actividad.id,
                "version_id": res.version.id,
                "version_numero": res.version.numero_version,
                "sessions_created": res.sessions_created,
            }
            self._record_audit_receipt(
                operation_id=operation_id,
                idempotency_key=clean_idem,
                tool_name=tool_name,
                entidad_tipo="plan_desarrollo",
                entidad_id=res.version.id,
                pre_state=audit_pre,
                post_state=payload,
            )
            return (
                f"Plan reorganizado a v{res.version.numero_version} con {res.sessions_created} sesión(es).",
                payload,
            )

        if tool_name == "prepare_schedule_simulation":
            assert isinstance(parsed, PrepareScheduleSimulationArgs)
            req = self._build_what_if_request(parsed, today)
            applied = self._simulation_service.apply_scenario(
                req, daily_load, horario_id_override=parsed.horario_id
            )
            payload = {"ok": applied.applied, "affected_entity_id": applied.affected_entity_id}
            if parsed.scenario_type == "swap_group" and parsed.horario_id is not None:
                with self._uow_factory() as uow:
                    sched_after = uow.schedule_repo.get_schedule(parsed.horario_id)
                    payload["schedule_version_id"] = (
                        sched_after.version_activa_id if sched_after else None
                    )
            self._record_audit_receipt(
                operation_id=operation_id,
                idempotency_key=clean_idem,
                tool_name=tool_name,
                entidad_tipo="simulacion_what_if",
                entidad_id=applied.affected_entity_id,
                pre_state=audit_pre,
                post_state=payload,
            )
            return (applied.message, payload)

        if tool_name == "prepare_calendar_sync":
            assert isinstance(parsed, PrepareCalendarSyncArgs)
            if parsed.subscription_id is not None:
                res_one = self._sync_run_uc.sync_subscription(
                    parsed.subscription_id,
                    trigger="assisgo",
                    timezone_name=timezone_name,
                    idempotency_key=clean_idem,
                    assisgo_operation_id=operation_id,
                    pre_commit_guard=pre_commit_guard,
                    pre_state=audit_pre,
                )
                if res_one.run.estado == SyncRunStatus.FAILED:
                    err_detail = "; ".join(res_one.errors) or "Error de sincronización externa."
                    raise SyncNetworkUncertainError(
                        f"La sincronización de «{res_one.subscription.nombre}» falló o quedó "
                        f"en estado incierto: {err_detail}"
                    )
                return (
                    f"Suscripción «{res_one.subscription.nombre}» sincronizada "
                    f"({res_one.run.estado.value}: {res_one.run.creados} creados, "
                    f"{res_one.run.actualizados} actualizados, {res_one.run.eliminados} eliminados).",
                    {
                        "subscription_id": res_one.subscription.id,
                        "sync_run_id": res_one.run.id,
                        "status": res_one.run.estado.value,
                        "created": res_one.run.creados,
                        "updated": res_one.run.actualizados,
                        "deleted": res_one.run.eliminados,
                    },
                )
            raw_sub_fps = audit_pre.get("_audit_pre_sub_fingerprints")
            expected_sub_fps: dict[int, str] | None = None
            if isinstance(raw_sub_fps, dict) and raw_sub_fps:
                expected_sub_fps = {
                    int(k): str(v) for k, v in raw_sub_fps.items() if v
                }
            raw_target_ids = audit_pre.get("_audit_target_subscription_ids")
            target_sub_ids: list[int] | None = (
                [int(x) for x in raw_target_ids if x is not None]
                if isinstance(raw_target_ids, list)
                else None
            )
            res_all = self._sync_run_uc.sync_all_active(
                trigger="assisgo",
                timezone_name=timezone_name,
                idempotency_key=clean_idem,
                assisgo_operation_id=operation_id,
                pre_commit_guard=pre_commit_guard,
                pre_state=audit_pre,
                expected_sub_fingerprints=expected_sub_fps,
                target_subscription_ids=target_sub_ids,
            )
            if res_all.results and res_all.total_errors > 0:
                raise SyncNetworkUncertainError(
                    f"El lote de sincronización quedó incompleto ({res_all.total_errors}/"
                    f"{len(res_all.results)} suscripción(es) con error o estado incierto)."
                )
            return (
                f"Sincronización finalizada ({len(res_all.results)} suscripción(es), "
                f"{res_all.total_created} creados, {res_all.total_updated} actualizados).",
                {
                    "subscriptions": len(res_all.results),
                    "sync_run_ids": [r.run.id for r in res_all.results if r.run.id is not None],
                    "created": res_all.total_created,
                    "updated": res_all.total_updated,
                    "deleted": res_all.total_deleted,
                },
            )

        if tool_name == "prepare_session_reschedule":
            assert isinstance(parsed, PrepareSessionRescheduleArgs)
            updated_ev = self._calendar_events_uc.reschedule_occurrence(
                RescheduleOccurrenceCommand(
                    original_date=_parse_iso_date(parsed.original_date),
                    new_inicio_local=_parse_local_datetime(parsed.new_inicio, timezone_name),
                    new_fin_local=_parse_local_datetime(parsed.new_fin, timezone_name),
                    event_id=parsed.event_id,
                    timezone_name=timezone_name,
                )
            )
            payload = {"event_id": updated_ev.id, "titulo": updated_ev.titulo}
            self._record_audit_receipt(
                operation_id=operation_id,
                idempotency_key=clean_idem,
                tool_name=tool_name,
                entidad_tipo="evento_calendario",
                entidad_id=updated_ev.id,
                pre_state=audit_pre,
                post_state=payload,
            )
            return (
                f"Ocurrencia de «{updated_ev.titulo}» reprogramada correctamente.",
                payload,
            )

        raise DomainValidationError(f"Ejecución no implementada para {tool_name}.")

    @staticmethod
    def _build_what_if_request(
        parsed: PrepareScheduleSimulationArgs,
        today: date,
    ) -> WhatIfScenarioRequest:
        return WhatIfScenarioRequest(
            scenario_type=parsed.scenario_type,
            horario_id=parsed.horario_id,
            old_group_id=parsed.old_group_id,
            new_group_id=parsed.new_group_id,
            actividad_id=parsed.activity_id,
            new_fecha_entrega=_parse_iso_date(parsed.new_deadline) if parsed.new_deadline else None,
            hypothetical_nombre=parsed.hypothetical_name,
            hypothetical_minutos=parsed.hypothetical_estimated_min,
            hypothetical_fecha_entrega=(
                _parse_iso_date(parsed.hypothetical_deadline)
                if parsed.hypothetical_deadline
                else today + timedelta(days=5)
            ),
            reference_today=today,
        )

    @staticmethod
    def _serialize_activity_brief(act: Any, today: date) -> dict[str, Any]:
        days_left = (act.fecha_entrega - today).days
        return {
            "id": act.id,
            "nombre": act.nombre,
            "estado": act.estado.value,
            "categoria": act.categoria.value,
            "prioridad": act.prioridad.value,
            "fecha_entrega": act.fecha_entrega.isoformat(),
            "hora_entrega": act.hora_entrega.strftime("%H:%M") if act.hora_entrega else None,
            "dias_restantes": days_left,
            "vencida": act.estado != TaskStatus.COMPLETED and days_left < 0,
            "tiene_plan": act.plan is not None,
        }
