"""Puertos de repositorios de persistencia para la capa Application."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from typing import Any, Protocol

from nexora.domain.entities.assisgo import (
    Conversacion,
    MensajeConversacion,
    OperacionAsistente,
    OperacionAsistenteAuditoria,
)
from nexora.domain.entities.calendar import CapacidadDiaria, EventoCalendario
from nexora.domain.entities.ingestion import (
    CoincidenciaHistorica,
    ParsedOfferDocument,
    ReconciliationSummary,
)
from nexora.domain.entities.intelligence import Recomendacion
from nexora.domain.entities.schedule import (
    CandidateGroup,
    GroupOverride,
    Horario,
    VersionHorario,
)
from nexora.domain.entities.sync import (
    ConfiguracionNotificacion,
    RegistroSincronizacion,
    SuscripcionCalendario,
    SyncOverviewSummary,
)
from nexora.domain.entities.tasks import (
    Actividad,
    AdjuntoActividad,
    EtapaPlan,
    HistorialEstado,
    InstruccionPlan,
    JornadaPlan,
    PlanDesarrollo,
    SubtareaActividad,
    VersionPlan,
)
from nexora.domain.enums.domain_enums import (
    FeasibilityStatus,
    JourneyStatus,
    PlanGenerationOrigin,
    RecommendationStatus,
    ScheduleStatus,
    SolverTerminationStatus,
    StateChangeOrigin,
    SyncConnectionStatus,
    SyncProvider,
    TaskStatus,
    ValidationStatus,
    WorkSessionStatus,
)


class AcademicRepositoryPort(Protocol):
    """Contrato de acceso y reconciliacion para periodos, ofertas academicas e historico."""

    def ingest_offer(
        self,
        doc: ParsedOfferDocument,
        *,
        es_objetivo: bool,
        es_historico: bool,
    ) -> ReconciliationSummary: ...

    def list_periods(self) -> list[dict[str, Any]]: ...

    def list_period_groups_detailed(self, periodo_id: int) -> list[dict[str, Any]]: ...

    def list_all_teachers(self) -> list[dict[str, Any]]: ...

    def save_historical_matches(
        self,
        target_periodo_id: int,
        matches: list[CoincidenciaHistorica],
    ) -> int: ...

    def list_historical_matches(self, target_periodo_id: int) -> list[dict[str, Any]]: ...

    def list_ambiguous_reconciliations(self, periodo_id: int) -> list[dict[str, Any]]: ...

    def resolve_ambiguous_group(self, grupo_id: int, resolution: str) -> dict[str, Any]: ...

    def update_match_validation(
        self,
        match_id: int,
        status: ValidationStatus,
        *,
        override_teacher_name: str | None = None,
        override_teacher_id: str | None = None,
    ) -> dict[str, Any]: ...

    def delete_period(self, periodo_id: int) -> dict[str, Any]: ...


class ScheduleRepositoryPort(Protocol):
    """Contrato de persistencia para horarios versionados, grupos candidatos y overrides."""

    def load_candidate_groups(
        self,
        periodo_id: int,
        subject_codes: Sequence[str] | None = None,
        *,
        include_inactive: bool = False,
    ) -> list[CandidateGroup]: ...

    def load_groups_by_ids(self, group_ids: Sequence[int]) -> list[CandidateGroup]: ...

    def list_subject_teachers(
        self,
        periodo_id: int,
        subject_code: str,
    ) -> list[dict[str, Any]]: ...

    def create_schedule_with_version(
        self,
        *,
        periodo_id: int,
        nombre: str,
        tipo_estado: ScheduleStatus,
        group_ids: Sequence[int],
        overrides: dict[int, GroupOverride] | None,
        termination_status: SolverTerminationStatus,
        feasibility_status: FeasibilityStatus,
        is_proven_optimal: bool,
        mip_relative_gap: float | None,
        puntaje_optimizacion: float,
        sacrificios: Sequence[str],
        preferencias_usadas: dict[str, Any],
        es_parcial: bool,
        allow_conflicts: bool = False,
        min_gap_min: int = 0,
        campus_buffer_min: int = 0,
    ) -> tuple[Horario, VersionHorario]: ...

    def add_schedule_version(
        self,
        *,
        horario_id: int,
        group_ids: Sequence[int],
        overrides: dict[int, GroupOverride] | None,
        termination_status: SolverTerminationStatus,
        feasibility_status: FeasibilityStatus,
        is_proven_optimal: bool,
        mip_relative_gap: float | None,
        puntaje_optimizacion: float,
        sacrificios: Sequence[str],
        preferencias_usadas: dict[str, Any],
        es_parcial: bool,
        nuevo_estado: ScheduleStatus | None = None,
        allow_conflicts: bool = False,
        min_gap_min: int = 0,
        campus_buffer_min: int = 0,
    ) -> tuple[Horario, VersionHorario]: ...

    def set_schedule_status(
        self,
        horario_id: int,
        status: ScheduleStatus,
    ) -> Horario: ...

    def activate_version(self, horario_id: int, version_id: int) -> Horario: ...

    def list_schedules(self, periodo_id: int | None = None) -> list[Horario]: ...

    def get_schedule(self, horario_id: int) -> Horario | None: ...

    def list_versions(self, horario_id: int) -> list[VersionHorario]: ...

    def get_version_detailed(self, version_id: int) -> VersionHorario | None: ...

    def delete_schedule(self, horario_id: int) -> None: ...

    def create_manual_group(
        self,
        *,
        periodo_id: int,
        codigo: str,
        nombre: str,
        grupo_codigo: str = "",
        sessions_spec: Sequence[tuple[int, int, int]] = (),
        docente_nombre: str = "",
        ubicacion_nombre: str = "",
        session_details: Sequence[tuple[int, int, int, str, str, str]] | None = None,
    ) -> CandidateGroup: ...

    def ensure_period_for_schedule_import(
        self,
        *,
        periodo_codigo: str,
        programa: str = "",
    ) -> int: ...

    def delete_manual_group(self, grupo_id: int) -> dict[str, Any]: ...

    def save_generation_draft(self, periodo_id: int, state: dict[str, Any]) -> None: ...

    def load_generation_draft(self, periodo_id: int) -> dict[str, Any] | None: ...

    def delete_generation_draft(self, periodo_id: int) -> None: ...


class CalendarRepositoryPort(Protocol):
    """Contrato de persistencia para eventos unificados del calendario y capacidades diarias."""

    def get_default_user_id(self) -> int: ...

    def create_event(self, event: EventoCalendario) -> EventoCalendario: ...

    def update_event(self, event: EventoCalendario) -> EventoCalendario: ...

    def get_event(self, event_id: int) -> EventoCalendario | None: ...

    def is_event_linked_to_task_session(self, event_id: int) -> bool: ...

    def is_external_sync_event(self, event_id: int) -> bool: ...

    def delete_event(self, event_id: int) -> bool: ...

    def upsert_external_sync_event(self, event: EventoCalendario) -> tuple[EventoCalendario, bool]: ...

    def upsert_subscription_events(
        self,
        subscription_id: int,
        events: Sequence[EventoCalendario],
        *,
        color_hex: str = "#0E7490",
        usuario_id: int | None = None,
    ) -> tuple[int, int, int]: ...

    def list_external_sync_events(
        self,
        *,
        subscription_id: int | None = None,
        usuario_id: int | None = None,
    ) -> list[EventoCalendario]: ...

    def delete_external_sync_events_by_prefix(
        self,
        uid_prefix: str,
        *,
        keep_external_uids: Sequence[str] | None = None,
        usuario_id: int | None = None,
    ) -> int: ...

    def list_events(
        self,
        *,
        usuario_id: int | None = None,
        include_superseded_plan_events: bool = False,
    ) -> list[EventoCalendario]: ...

    def add_exdate(self, event_id: int, exdate_iso: str) -> EventoCalendario: ...

    def upsert_ics_events(
        self,
        events: Sequence[EventoCalendario],
        *,
        usuario_id: int | None = None,
    ) -> tuple[int, int]: ...

    def list_daily_capacities(self, *, usuario_id: int | None = None) -> list[CapacidadDiaria]: ...

    def upsert_daily_capacity(self, capacity: CapacidadDiaria) -> CapacidadDiaria: ...

    def delete_daily_capacity(self, capacity_id: int) -> bool: ...


class TasksRepositoryPort(Protocol):
    """Contrato de persistencia para actividades SIGA, subtareas, adjuntos, planes y sesiones."""

    def get_default_user_id(self) -> int: ...

    def list_subjects_catalog(self) -> list[dict[str, Any]]: ...

    def create_activity(self, activity: Actividad) -> Actividad: ...

    def update_activity(self, activity: Actividad) -> Actividad: ...

    def get_activity(self, activity_id: int) -> Actividad | None: ...

    def list_activities(self, *, usuario_id: int | None = None) -> list[Actividad]: ...

    def delete_activity(self, activity_id: int) -> bool: ...

    def set_activity_status(
        self,
        activity_id: int,
        new_status: TaskStatus,
        *,
        origin: StateChangeOrigin = StateChangeOrigin.MANUAL,
        nota: str = "",
        confirmed_close: bool = False,
    ) -> Actividad: ...

    def add_logged_time(
        self,
        activity_id: int,
        minutes_delta: int,
        *,
        jornada_id: int | None = None,
        reference_now_utc: Any = None,
        nota: str = "",
        record_global_log: bool = True,
    ) -> Actividad: ...

    def add_subtask(self, actividad_id: int, titulo: str) -> SubtareaActividad: ...

    def toggle_subtask(self, subtask_id: int, completada: bool) -> SubtareaActividad: ...

    def delete_subtask(self, subtask_id: int) -> bool: ...

    def add_attachment(self, attachment: AdjuntoActividad) -> AdjuntoActividad: ...

    def delete_attachment(self, attachment_id: int) -> AdjuntoActividad | None: ...

    def create_or_add_plan_version(
        self,
        *,
        actividad_id: int,
        objetivo_general: str,
        origen_generacion: PlanGenerationOrigin,
        motivo_cambio: str,
        margen_aplicado_dias: int,
        fecha_meta_planificacion: Any,
        version_origen_id: int | None,
        stages_payload: Sequence[dict[str, Any]],
        journeys_payload: Sequence[dict[str, Any]],
        tiempo_global_aplicado_min: int = 0,
    ) -> tuple[PlanDesarrollo, VersionPlan]: ...

    def get_plan_version(self, version_id: int) -> VersionPlan | None: ...

    def toggle_instruction(
        self,
        instruction_id: int,
        completada: bool,
    ) -> tuple[InstruccionPlan, int, int]: ...

    def toggle_all_journey_instructions(
        self,
        jornada_id: int,
        completada: bool,
    ) -> tuple[int, int, str, int, str]: ...

    def get_journey_instruction_summary(
        self,
        jornada_id: int,
    ) -> tuple[int, int, str, int, str]: ...

    def add_stage(
        self,
        actividad_id: int,
        titulo: str,
        *,
        descripcion: str = "",
        resultado_esperado: str = "",
    ) -> EtapaPlan: ...

    def update_stage(
        self,
        stage_id: int,
        titulo: str,
        *,
        descripcion: str | None = None,
        resultado_esperado: str | None = None,
    ) -> tuple[EtapaPlan, int]: ...

    def delete_stage(
        self,
        stage_id: int,
        *,
        reassign_to_stage_id: int | None = None,
    ) -> tuple[bool, int]: ...

    def add_instruction(
        self,
        jornada_id: int,
        contenido: str,
    ) -> tuple[InstruccionPlan, int]: ...

    def update_instruction(
        self,
        instruction_id: int,
        contenido: str,
    ) -> tuple[InstruccionPlan, int]: ...

    def delete_instruction(self, instruction_id: int) -> tuple[bool, int]: ...

    def update_journey_state(
        self,
        jornada_id: int,
        estado: JourneyStatus,
        *,
        notas: str | None = None,
        tiempo_real_delta_min: int = 0,
        origin: StateChangeOrigin = StateChangeOrigin.MANUAL,
    ) -> tuple[JornadaPlan, int]: ...

    def mark_session_status(
        self,
        session_id: int,
        estado: WorkSessionStatus,
        *,
        unlink_calendar_event: bool = False,
    ) -> int | None: ...

    def add_state_history(
        self,
        *,
        entidad_tipo: str,
        entidad_id: int,
        estado_anterior: str,
        estado_nuevo: str,
        origen: StateChangeOrigin = StateChangeOrigin.MANUAL,
        nota: str = "",
    ) -> HistorialEstado: ...


class IntelligenceRepositoryPort(Protocol):
    """Contrato de persistencia para recomendaciones proactivas y uso mensual de tokens IA."""

    def get_default_user_id(self) -> int: ...

    def list_recommendations(
        self,
        *,
        usuario_id: int | None = None,
        include_inactive: bool = False,
    ) -> list[Recomendacion]: ...

    def get_recommendation(self, recommendation_id: int) -> Recomendacion | None: ...

    def sync_active_recommendations(
        self,
        candidates: Sequence[Recomendacion],
        *,
        usuario_id: int | None = None,
    ) -> list[Recomendacion]: ...

    def set_recommendation_status(
        self,
        recommendation_id: int,
        status: RecommendationStatus,
    ) -> Recomendacion: ...

    def record_token_usage(
        self,
        *,
        anio_mes: str,
        modo: str,
        proveedor: str,
        modelo: str,
        operacion: str,
        prompt_tokens: int,
        completion_tokens: int,
        total_tokens: int,
    ) -> int: ...

    def get_monthly_token_usage(
        self,
        anio_mes: str,
        *,
        modo: str | None = None,
    ) -> tuple[int, int]: ...


class SyncRepositoryPort(Protocol):
    """Contrato de persistencia para suscripciones ICS HTTPS, historial de sincronizacion y recordatorios."""

    def get_default_user_id(self) -> int: ...

    def list_subscriptions(
        self,
        *,
        proveedor: SyncProvider | None = None,
        usuario_id: int | None = None,
    ) -> list[SuscripcionCalendario]: ...

    def get_subscription(self, subscription_id: int) -> SuscripcionCalendario | None: ...

    def create_subscription(self, sub: SuscripcionCalendario) -> SuscripcionCalendario: ...

    def update_subscription(self, sub: SuscripcionCalendario) -> SuscripcionCalendario: ...

    def delete_subscription(self, subscription_id: int) -> bool: ...

    def set_subscription_status(
        self,
        subscription_id: int,
        estado: SyncConnectionStatus,
        *,
        last_error: str | None = None,
    ) -> SuscripcionCalendario: ...

    def summarize_overview(self, *, usuario_id: int | None = None) -> SyncOverviewSummary: ...

    def create_sync_run(self, run: RegistroSincronizacion) -> RegistroSincronizacion: ...

    def get_sync_run(self, run_id: int) -> RegistroSincronizacion | None: ...

    def update_sync_run(self, run: RegistroSincronizacion) -> RegistroSincronizacion: ...

    def persist_sync_run_response(
        self,
        run_id: int,
        *,
        status_code: int,
        not_modified: bool,
        etag: str | None,
        last_modified: str | None,
        payload_bytes: bytes | None,
        persisted_at_utc: datetime,
    ) -> RegistroSincronizacion: ...

    def clear_sync_run_response_payload(self, run_id: int) -> None: ...

    def list_abandoned_runs_with_persisted_response(
        self,
        *,
        exclude_run_ids: Sequence[int] = (),
        older_than_utc: datetime | None = None,
    ) -> list[RegistroSincronizacion]: ...

    def list_sync_runs(
        self,
        *,
        conexion_id: int | None = None,
        limit: int = 40,
    ) -> list[RegistroSincronizacion]: ...

    def get_sync_run_by_idempotency_key(
        self,
        idempotency_key: str,
    ) -> RegistroSincronizacion | None: ...

    def list_sync_runs_by_operation(
        self,
        operation_id: int,
    ) -> list[RegistroSincronizacion]: ...

    def recover_abandoned_sync_runs(
        self,
        *,
        reason_message: str,
        exclude_run_ids: Sequence[int] = (),
        older_than_utc: datetime | None = None,
        finished_at_utc: datetime | None = None,
    ) -> list[RegistroSincronizacion]: ...

    def list_notification_prefs(self) -> list[ConfiguracionNotificacion]: ...

    def get_notification_pref(
        self,
        entidad_tipo: str,
        entidad_id: int,
    ) -> ConfiguracionNotificacion | None: ...

    def upsert_notification_pref(
        self,
        pref: ConfiguracionNotificacion,
    ) -> ConfiguracionNotificacion: ...

    def delete_notification_pref(self, pref_id: int) -> bool: ...


class AssisGoRepositoryPort(Protocol):
    """Contrato de persistencia para conversaciones, mensajes y operaciones confirmables de AssisGo."""

    def get_default_user_id(self) -> int: ...

    def list_conversations(
        self,
        *,
        usuario_id: int | None = None,
        limit: int = 30,
    ) -> list[Conversacion]: ...

    def get_conversation(self, conversation_id: int) -> Conversacion | None: ...

    def create_conversation(self, conversation: Conversacion) -> Conversacion: ...

    def update_conversation(self, conversation: Conversacion) -> Conversacion: ...

    def delete_conversation(self, conversation_id: int) -> bool: ...

    def add_message(self, message: MensajeConversacion) -> MensajeConversacion: ...

    def list_messages(
        self,
        conversation_id: int,
        *,
        include_tool_messages: bool = False,
        limit: int = 200,
    ) -> list[MensajeConversacion]: ...

    def get_message(
        self,
        conversation_id: int,
        message_id: int,
    ) -> MensajeConversacion | None: ...
    def delete_messages_from(
        self,
        conversation_id: int,
        from_message_id: int,
    ) -> int: ...

    def create_operation(self, operation: OperacionAsistente) -> OperacionAsistente: ...

    def get_operation(self, operation_id: int) -> OperacionAsistente | None: ...

    def update_operation(self, operation: OperacionAsistente) -> OperacionAsistente: ...

    def list_operations(
        self,
        conversation_id: int,
        *,
        only_pending: bool = False,
        limit: int = 100,
    ) -> list[OperacionAsistente]: ...

    def acquire_operation_write_lock(self, operation_id: int) -> OperacionAsistente | None: ...

    def get_operation_by_idempotency_key(
        self,
        idempotency_key: str,
    ) -> OperacionAsistente | None: ...

    def claim_operation_for_execution(
        self,
        operation_id: int,
        *,
        expected_fingerprint: str,
        now_utc: datetime,
        override_idempotency_key: str | None = None,
    ) -> OperacionAsistente | None: ...

    def list_executing_operations(
        self,
        *,
        exclude_operation_ids: Sequence[int] = (),
        older_than_utc: datetime | None = None,
    ) -> list[OperacionAsistente]: ...

    def record_execution_audit(
        self,
        audit: OperacionAsistenteAuditoria,
    ) -> OperacionAsistenteAuditoria: ...

    def get_execution_audit(
        self,
        operation_id: int,
    ) -> OperacionAsistenteAuditoria | None: ...

    def get_execution_audit_by_idempotency_key(
        self,
        idempotency_key: str,
    ) -> OperacionAsistenteAuditoria | None: ...

