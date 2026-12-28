"""ViewModel unificado del modulo Intelligence y gobernanza IA de 3 modos (Fase 5)."""

from __future__ import annotations

from collections.abc import Callable
from datetime import date
from typing import Any

from PySide6.QtCore import Property, QObject, QTimer, Signal, Slot

from nexora.application.dto.intelligence_dto import (
    ApplyWhatIfResult,
    EvaluateRecommendationsResult,
)
from nexora.application.ports.ai_provider_port import (
    DEFAULT_NEXORA_SYSTEM_PROMPT,
    list_cloud_provider_presets,
    resolve_cloud_preset,
)
from nexora.application.ports.unit_of_work import UnitOfWorkPort
from nexora.application.services.event_bus import DomainEvent
from nexora.application.use_cases.calendar.manage_calendar_events import CALENDAR_UPDATED_EVENT
from nexora.application.use_cases.intelligence.compute_productivity_analytics import (
    ComputeProductivityAnalyticsUseCase,
)
from nexora.application.use_cases.intelligence.evaluate_recommendations import (
    EvaluateRecommendationsUseCase,
)
from nexora.application.use_cases.intelligence.simulate_what_if import SimulationService
from nexora.application.use_cases.tasks.generate_development_plan import (
    PLAN_SESSIONS_CREATED_EVENT,
)
from nexora.application.use_cases.tasks.manage_activities import TASKS_UPDATED_EVENT
from nexora.application.use_cases.tasks.reorganize_development_plan import PLAN_REORGANIZED_EVENT
from nexora.domain.entities.intelligence import (
    AIConnectionTestResult,
    AITokenUsageSnapshot,
    ProductivityAnalytics,
    Recomendacion,
    WhatIfScenarioRequest,
    WhatIfScenarioResult,
)
from nexora.domain.enums.domain_enums import (
    CloudAIProvider,
    LocalRamProfile,
    NotificationLevel,
    RecommendationStatus,
)
from nexora.infrastructure.ai.ai_orchestrator import IntelligenceAIService
from nexora.infrastructure.ai.local_sidecar_manager import LocalSidecarStatus
from nexora.infrastructure.configuration.schema import NexoraConfig
from nexora.infrastructure.notifications.in_app_notifier import InAppNotifier
from nexora.presentation.navigation.router import AppRouter
from nexora.presentation.qt_event_bridge import QtEventBusBridge
from nexora.presentation.viewmodels.app_shell_vm import AppShellViewModel
from nexora.presentation.viewmodels.base_viewmodel import BaseViewModel, WorkerPool
from nexora.presentation.viewmodels.calendar_vm import build_daily_load_settings_snapshot

_CATEGORY_LABELS: dict[str, str] = {
    "entregas_proximas": "Entrega próxima",
    "acumulacion_critica": "Acumulación crítica",
    "jornadas_atrasadas": "Jornada atrasada",
    "sobrecarga_diaria": "Sobrecarga diaria",
    "bloques_libres": "Bloque libre",
    "sin_plan": "Sin plan",
    "conflictos_horario": "Conflicto horario",
    "reorganizar_plan": "Reorganizar plan",
}


def _rec_to_dict(rec: Recomendacion) -> dict[str, Any]:
    return {
        "id": int(rec.id or -1),
        "clave_dedup": rec.clave_dedup,
        "categoria": rec.categoria.value,
        "categoria_label": _CATEGORY_LABELS.get(rec.categoria.value, rec.categoria.value),
        "prioridad": rec.prioridad.value,
        "titulo": rec.titulo,
        "explicacion": rec.explicacion,
        "accion_sugerida": rec.accion_sugerida,
        "accion_tipo": rec.accion_tipo,
        "accion_payload": dict(rec.accion_payload),
        "estado": rec.estado.value,
        "enriquecida_con_ia": bool(rec.enriquecida_con_ia),
    }


def _analytics_to_dict(a: ProductivityAnalytics | None) -> dict[str, Any]:
    if a is None:
        return {
            "rango_label": "",
            "horas_clase_semana": 0.0,
            "horas_estudio_planificadas": 0.0,
            "horas_estudio_reales": 0.0,
            "sesiones_totales": 0,
            "sesiones_completadas": 0,
            "tasa_cumplimiento_sesiones_pct": 0.0,
            "actividades_pendientes": 0,
            "actividades_en_desarrollo": 0,
            "actividades_vencidas": 0,
            "actividades_completadas": 0,
            "distribucion_diaria": [],
            "distribucion_asignaturas": [],
        }
    return {
        "rango_label": f"{a.rango_inicio.strftime('%d/%m')} – {a.rango_fin.strftime('%d/%m/%Y')}",
        "horas_clase_semana": a.horas_clase_semana,
        "horas_estudio_planificadas": a.horas_estudio_planificadas,
        "horas_estudio_reales": a.horas_estudio_reales,
        "sesiones_totales": a.sesiones_totales,
        "sesiones_completadas": a.sesiones_completadas,
        "tasa_cumplimiento_sesiones_pct": a.tasa_cumplimiento_sesiones_pct,
        "actividades_pendientes": a.actividades_pendientes,
        "actividades_en_desarrollo": a.actividades_en_desarrollo,
        "actividades_vencidas": a.actividades_vencidas,
        "actividades_completadas": a.actividades_completadas,
        "distribucion_diaria": [
            {
                "fecha": p.fecha.isoformat(),
                "dia_label": p.dia_label,
                "horas_clase": p.horas_clase,
                "horas_planificadas": p.horas_planificadas,
                "horas_reales": p.horas_reales,
                "horas_eventos": p.horas_eventos,
                "ocupacion_pct": p.ocupacion_pct,
            }
            for p in a.distribucion_diaria
        ],
        "distribucion_asignaturas": [
            {
                "asignatura_label": sp.asignatura_label,
                "actividades_total": sp.actividades_total,
                "actividades_completadas": sp.actividades_completadas,
                "minutos_estimados": sp.minutos_estimados,
                "minutos_registrados": sp.minutos_registrados,
                "progreso_pct": sp.progreso_pct,
            }
            for sp in a.distribucion_asignaturas
        ],
    }


def _what_if_to_dict(res: WhatIfScenarioResult | None) -> dict[str, Any]:
    if res is None:
        return {"has_result": False}
    return {
        "has_result": True,
        "scenario_type": res.scenario_type,
        "resumen": res.resumen,
        "es_factible": res.es_factible,
        "puede_aplicarse": res.puede_aplicarse,
        "conflictos_nuevos": list(res.conflictos_nuevos),
        "advertencias": list(res.advertencias),
        "sesiones_programables_min": res.sesiones_programables_min,
        "esfuerzo_sin_horario_min": res.esfuerzo_sin_horario_min,
        "cambio_ocupacion_promedio_pct": res.cambio_ocupacion_promedio_pct,
        "cambio_libre_util_total_min": res.cambio_libre_util_total_min,
        "deltas_diarios": [
            {
                "fecha": d.fecha.isoformat(),
                "dia_label": d.dia_label,
                "ocupacion_antes_pct": d.ocupacion_antes_pct,
                "ocupacion_despues_pct": d.ocupacion_despues_pct,
                "libre_util_antes_min": d.libre_util_antes_min,
                "libre_util_despues_min": d.libre_util_despues_min,
                "advertencias_nuevas": list(d.advertencias_nuevas),
            }
            for d in res.deltas_diarios
        ],
    }


class IntelligenceViewModel(BaseViewModel):
    """Expone Intelligence (Recomendaciones, Analitica, What-If) y gobernanza IA de 3 modos."""

    intelligenceChanged = Signal()
    aiConfigChanged = Signal()
    whatIfChanged = Signal()
    downloadProgressChanged = Signal()
    recommendationActionRequested = Signal(str, int, str)  # accion_tipo, entity_id, extra_str

    def __init__(
        self,
        *,
        uow_factory: Callable[[], UnitOfWorkPort],
        evaluate_recs_uc: EvaluateRecommendationsUseCase,
        analytics_uc: ComputeProductivityAnalyticsUseCase,
        simulation_service: SimulationService,
        ai_service: IntelligenceAIService,
        router: AppRouter,
        config_getter: Callable[[], NexoraConfig],
        event_bus: QtEventBusBridge,
        shell_vm: AppShellViewModel,
        notifier: InAppNotifier,
        worker_pool: WorkerPool,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(worker_pool=worker_pool, parent=parent)
        self._uow_factory = uow_factory
        self._evaluate_recs_uc = evaluate_recs_uc
        self._analytics_uc = analytics_uc
        self._simulation_service = simulation_service
        self._ai_service = ai_service
        self._router = router
        self._config_getter = config_getter
        self._event_bus = event_bus
        self._shell_vm = shell_vm
        self._notifier = notifier

        self._recommendations: list[dict[str, Any]] = []
        self._critical_count: int = 0
        self._analytics_dict: dict[str, Any] = _analytics_to_dict(None)
        self._last_what_if_req: WhatIfScenarioRequest | None = None
        self._last_what_if_res: dict[str, Any] = _what_if_to_dict(None)
        self._schedules_catalog: list[dict[str, Any]] = []
        self._activities_catalog: list[dict[str, Any]] = []

        self._last_connection_test: dict[str, Any] = {
            "tested": False,
            "ok": False,
            "message": "",
            "endpoint": "",
            "models": [],
        }
        self._local_downloading: bool = False
        self._local_download_pct: int = 0
        self._local_download_stage: str = ""
        self._token_snapshot: AITokenUsageSnapshot = self._ai_service.get_token_usage_snapshot()
        self._local_status: LocalSidecarStatus = self._ai_service.get_local_sidecar_status()

        for topic in (
            TASKS_UPDATED_EVENT,
            PLAN_SESSIONS_CREATED_EVENT,
            PLAN_REORGANIZED_EVENT,
            CALENDAR_UPDATED_EVENT,
            "planner.schedule_updated",
            "planner.offer_imported",
            "planner.period_deleted",
        ):
            self._event_bus.subscribe(topic, self._on_domain_event)

        self._deferred_refresh_timer = QTimer(self)
        self._deferred_refresh_timer.setSingleShot(True)
        self._deferred_refresh_timer.setInterval(450)
        self._deferred_refresh_timer.timeout.connect(self.refreshAll)

        self.refreshAll()

    def _on_domain_event(self, evt: DomainEvent) -> None:
        action = str(evt.payload.get("action") or "") if isinstance(evt.payload, dict) else ""
        if (
            evt.name == TASKS_UPDATED_EVENT
            and action in ("instruction_toggled", "journey_instructions_toggled")
        ):
            self._deferred_refresh_timer.start()
            return
        self.refreshAll()

    # --- Propiedades de Recomendaciones y Analitica ---

    @Property(list, notify=intelligenceChanged)
    def recommendations(self) -> list[dict[str, Any]]:
        return self._recommendations

    @Property(int, notify=intelligenceChanged)
    def activeRecommendationCount(self) -> int:
        return len(self._recommendations)

    @Property(int, notify=intelligenceChanged)
    def criticalRecommendationCount(self) -> int:
        return self._critical_count

    @Property(dict, notify=intelligenceChanged)
    def featuredRecommendation(self) -> dict[str, Any]:
        if not self._recommendations:
            return {"has_item": False}
        top = dict(self._recommendations[0])
        top["has_item"] = True
        return top

    @Property(dict, notify=intelligenceChanged)
    def analytics(self) -> dict[str, Any]:
        return self._analytics_dict

    @Property(list, notify=intelligenceChanged)
    def whatIfSchedulesCatalog(self) -> list[dict[str, Any]]:
        return self._schedules_catalog

    @Property(list, notify=intelligenceChanged)
    def whatIfActivitiesCatalog(self) -> list[dict[str, Any]]:
        return self._activities_catalog

    @Property(dict, notify=whatIfChanged)
    def whatIfResult(self) -> dict[str, Any]:
        return self._last_what_if_res

    # --- Propiedades de Gobernanza IA (3 modos exclusivos) ---

    @Property(str, notify=aiConfigChanged)
    def aiMode(self) -> str:
        return self._ai_service.mode.value

    @Property(bool, notify=aiConfigChanged)
    def aiEnabled(self) -> bool:
        return self._ai_service.ai_enabled

    @Property(bool, notify=aiConfigChanged)
    def needsUsageNotice(self) -> bool:
        return self._ai_service.needs_usage_notice()

    @Property(str, notify=aiConfigChanged)
    def usageNoticeMessage(self) -> str:
        return self._ai_service.usage_notice_message()

    @Property(list, constant=True)
    def cloudPresets(self) -> list[dict[str, Any]]:
        return list_cloud_provider_presets()

    @Property(str, notify=aiConfigChanged)
    def cloudProvider(self) -> str:
        return self._ai_service.intelligence_config.cloud_provider.value

    @Property(str, notify=aiConfigChanged)
    def cloudConnectionName(self) -> str:
        return self._ai_service.intelligence_config.cloud_connection_name

    @Property(str, notify=aiConfigChanged)
    def cloudModel(self) -> str:
        return self._ai_service.intelligence_config.cloud_model

    @Property(str, notify=aiConfigChanged)
    def cloudCustomBaseUrl(self) -> str:
        return self._ai_service.intelligence_config.cloud_custom_base_url or ""

    @Property(str, notify=aiConfigChanged)
    def maskedCloudApiKey(self) -> str:
        return self._ai_service.get_masked_cloud_api_key()

    @Property(bool, notify=aiConfigChanged)
    def hasCloudApiKey(self) -> bool:
        return self._ai_service.has_cloud_api_key()

    @Property(float, notify=aiConfigChanged)
    def localRamGb(self) -> float:
        return self._local_status.ram_gb

    @Property(str, notify=aiConfigChanged)
    def localRamProfile(self) -> str:
        return self._ai_service.intelligence_config.local_ram_profile.value

    @Property(str, notify=aiConfigChanged)
    def localEffectiveProfile(self) -> str:
        return self._local_status.effective_profile.value

    @Property(str, notify=aiConfigChanged)
    def localModelLabel(self) -> str:
        return self._local_status.model_spec.display_name

    @Property(bool, notify=aiConfigChanged)
    def localBinaryInstalled(self) -> bool:
        return self._local_status.binary_installed

    @Property(bool, notify=aiConfigChanged)
    def localModelInstalled(self) -> bool:
        return self._local_status.model_installed

    @Property(float, notify=aiConfigChanged)
    def localModelSizeMb(self) -> float:
        return self._local_status.installed_model_size_mb

    @Property(bool, notify=aiConfigChanged)
    def localIsRunning(self) -> bool:
        return self._local_status.is_running

    @Property(int, notify=aiConfigChanged)
    def localIdleShutdownSeconds(self) -> int:
        return self._ai_service.intelligence_config.local_idle_shutdown_seconds

    @Property(bool, notify=downloadProgressChanged)
    def localDownloading(self) -> bool:
        return self._local_downloading

    @Property(int, notify=downloadProgressChanged)
    def localDownloadProgress(self) -> int:
        return self._local_download_pct

    @Property(str, notify=downloadProgressChanged)
    def localDownloadStage(self) -> str:
        return self._local_download_stage

    @Property(int, notify=aiConfigChanged)
    def monthlyTokenLimit(self) -> int:
        return self._ai_service.intelligence_config.monthly_token_limit

    @Property(int, notify=aiConfigChanged)
    def tokensUsedMonth(self) -> int:
        return self._token_snapshot.tokens_usados_mes

    @Property(float, notify=aiConfigChanged)
    def tokensPctUsed(self) -> float:
        return self._token_snapshot.porcentaje_usado

    @Property(bool, notify=aiConfigChanged)
    def tokenLimitReached(self) -> bool:
        return self._token_snapshot.limite_alcanzado

    @Property(int, notify=aiConfigChanged)
    def tokenCallsMonth(self) -> int:
        return self._token_snapshot.llamadas_mes

    @Property(bool, notify=aiConfigChanged)
    def proactiveRecommendationsEnabled(self) -> bool:
        return self._ai_service.intelligence_config.proactive_recommendations_enabled

    @Property(str, notify=aiConfigChanged)
    def customSystemPrompt(self) -> str:
        return self._ai_service.intelligence_config.custom_system_prompt or ""

    @Property(str, constant=True)
    def defaultSystemPrompt(self) -> str:
        return DEFAULT_NEXORA_SYSTEM_PROMPT

    @Property(dict, notify=aiConfigChanged)
    def lastConnectionTest(self) -> dict[str, Any]:
        return self._last_connection_test

    # --- Slots de refresco y recomendaciones ---

    def _refresh_ai_state(self) -> None:
        self._token_snapshot = self._ai_service.get_token_usage_snapshot()
        self._local_status = self._ai_service.get_local_sidecar_status()
        self.aiConfigChanged.emit()

    @Slot()
    def refreshAll(self) -> None:
        cfg = self._config_getter()
        settings = build_daily_load_settings_snapshot(cfg)
        try:
            if cfg.intelligence.proactive_recommendations_enabled:
                res = self._evaluate_recs_uc.evaluate_and_sync(settings, enrich_with_ai=False)
                self._recommendations = [_rec_to_dict(r) for r in res.recommendations]
                self._critical_count = res.critical_count
            else:
                existing = self._evaluate_recs_uc.list_recommendations(include_inactive=False)
                self._recommendations = [_rec_to_dict(r) for r in existing]
                self._critical_count = sum(
                    1 for r in self._recommendations if r["prioridad"] in ("critica", "alta")
                )

            analytics = self._analytics_uc.execute(settings)
            self._analytics_dict = _analytics_to_dict(analytics)

            with self._uow_factory() as uow:
                scheds = uow.schedule_repo.list_schedules()
                acts = uow.tasks_repo.list_activities()

            self._schedules_catalog = [
                {
                    "id": int(s.id),
                    "label": f"{s.nombre} ({s.periodo_codigo} · {s.tipo_estado.value.upper()})",
                    "periodo_id": int(s.periodo_id),
                }
                for s in scheds
                if s.id is not None
            ]
            self._activities_catalog = [
                {
                    "id": int(a.id),
                    "label": f"{a.nombre} (entrega {a.fecha_entrega.isoformat()})",
                    "fecha_entrega": a.fecha_entrega.isoformat(),
                }
                for a in acts
                if a.id is not None and a.estado.value not in ("finalizado", "archivado")
            ]
        except Exception as exc:
            self._notifier.notify("Error refrescando Intelligence", str(exc), NotificationLevel.WARNING)
        self.intelligenceChanged.emit()
        self._refresh_ai_state()

    @Slot(bool)
    def evaluateRecommendations(self, enrich_with_ai: bool = False) -> None:
        if self.busy:
            return
        cfg = self._config_getter()
        settings = build_daily_load_settings_snapshot(cfg)
        if not enrich_with_ai:
            self.refreshAll()
            return

        self._set_busy(True)
        self._shell_vm.showLoading("Enriqueciendo recomendaciones con IA...", -1)

        def _work() -> EvaluateRecommendationsResult:
            return self._evaluate_recs_uc.evaluate_and_sync(settings, enrich_with_ai=True)

        def _on_ok(res: EvaluateRecommendationsResult) -> None:
            self._set_busy(False)
            self._shell_vm.hideLoading()
            self._recommendations = [_rec_to_dict(r) for r in res.recommendations]
            self._critical_count = res.critical_count
            self.intelligenceChanged.emit()
            self._refresh_ai_state()
            self._notifier.notify(
                "Recomendaciones actualizadas",
                res.warning_message or f"{res.active_count} recomendación(es) activa(s).",
                NotificationLevel.WARNING if res.warning_message else NotificationLevel.SUCCESS,
            )

        def _on_err(err: str) -> None:
            self._set_busy(False)
            self._shell_vm.hideLoading()
            self._notifier.notify("Error evaluando recomendaciones", err, NotificationLevel.ERROR)

        self._worker_pool.submit(_work, on_success=_on_ok, on_error=_on_err)

    @Slot(int)
    def dismissRecommendation(self, rec_id: int) -> None:
        try:
            self._evaluate_recs_uc.mark_status(int(rec_id), RecommendationStatus.DESCARTADA)
            self.refreshAll()
        except Exception as exc:
            self._notifier.notify("Error al descartar", str(exc), NotificationLevel.ERROR)

    @Slot(int)
    def applyRecommendation(self, rec_id: int) -> None:
        rec = next((r for r in self._recommendations if int(r["id"]) == int(rec_id)), None)
        try:
            self._evaluate_recs_uc.mark_status(int(rec_id), RecommendationStatus.APLICADA)
        except Exception as exc:
            self._notifier.notify("Error al aplicar recomendación", str(exc), NotificationLevel.ERROR)
            return
        self.refreshAll()
        if rec is None:
            return
        accion = str(rec.get("accion_tipo") or "")
        payload = rec.get("accion_payload") or {}
        if accion in ("open_activity", "generate_plan", "reorganize_plan"):
            act_id = int(payload.get("actividad_id") or -1)
            self._router.navigate("tasks")
            self.recommendationActionRequested.emit(accion, act_id, "")
        elif accion == "open_calendar":
            fecha = str(payload.get("fecha") or "")
            self._router.navigate("planner")
            self.recommendationActionRequested.emit(accion, -1, fecha)
        elif accion == "open_schedule":
            self._router.navigate("planner")
            self.recommendationActionRequested.emit(accion, -1, "")

    # --- Slots de Simulador What-If ---

    @Slot(int, result="QVariantMap")
    def getSwapGroupsForSchedule(self, horario_id: int) -> dict[str, Any]:
        """Devuelve los grupos actuales del horario y los grupos alternativos disponibles del periodo."""
        if int(horario_id) < 0:
            return {"current": [], "alternatives": []}
        try:
            with self._uow_factory() as uow:
                sched = uow.schedule_repo.get_schedule(int(horario_id))
                if sched is None or sched.version_activa_id is None:
                    return {"current": [], "alternatives": []}
                ver = uow.schedule_repo.get_version_detailed(sched.version_activa_id)
                if ver is None:
                    return {"current": [], "alternatives": []}
                all_groups = uow.schedule_repo.load_candidate_groups(sched.periodo_id)
            current_ids = {g.grupo_id for g in ver.grupos}
            current_list = [
                {
                    "id": g.grupo_id,
                    "subject_code": g.asignatura_codigo,
                    "label": f"{g.asignatura_codigo} · {g.codigo_canonico} ({g.docente_inferido_nombre or 'Sin docente'})",
                }
                for g in ver.grupos
            ]
            alt_list = [
                {
                    "id": g.grupo_id,
                    "subject_code": g.asignatura_codigo,
                    "label": f"{g.asignatura_codigo} · {g.codigo_canonico} ({g.docente_inferido_nombre or 'Sin docente'})",
                }
                for g in all_groups
                if g.grupo_id not in current_ids
            ]
            return {"current": current_list, "alternatives": alt_list}
        except Exception:
            return {"current": [], "alternatives": []}

    @Slot(int, int, int)
    def previewSwapGroup(self, horario_id: int, old_group_id: int, new_group_id: int) -> None:
        req = WhatIfScenarioRequest(
            scenario_type="swap_group",
            horario_id=int(horario_id),
            old_group_id=int(old_group_id),
            new_group_id=int(new_group_id),
        )
        self._run_what_if_preview(req)

    @Slot(int, str)
    def previewMoveDeadline(self, actividad_id: int, new_date_iso: str) -> None:
        try:
            target = date.fromisoformat(new_date_iso.strip())
        except ValueError:
            self._notifier.notify("Fecha inválida", "Usa formato YYYY-MM-DD.", NotificationLevel.WARNING)
            return
        req = WhatIfScenarioRequest(
            scenario_type="move_deadline",
            actividad_id=int(actividad_id),
            new_fecha_entrega=target,
        )
        self._run_what_if_preview(req)

    @Slot(str, str, int)
    def previewHypotheticalActivity(self, nombre: str, date_iso: str, minutos: int) -> None:
        try:
            target = date.fromisoformat(date_iso.strip())
        except ValueError:
            self._notifier.notify("Fecha inválida", "Usa formato YYYY-MM-DD.", NotificationLevel.WARNING)
            return
        req = WhatIfScenarioRequest(
            scenario_type="insert_hypothetical_activity",
            hypothetical_nombre=nombre.strip() or "Actividad hipotética",
            hypothetical_fecha_entrega=target,
            hypothetical_minutos=max(30, int(minutos)),
        )
        self._run_what_if_preview(req)

    def _run_what_if_preview(self, req: WhatIfScenarioRequest) -> None:
        settings = build_daily_load_settings_snapshot(self._config_getter())
        try:
            res = self._simulation_service.preview(req, settings)
            self._last_what_if_req = req
            self._last_what_if_res = _what_if_to_dict(res)
            self.whatIfChanged.emit()
        except Exception as exc:
            self._notifier.notify("Error en simulación What-If", str(exc), NotificationLevel.ERROR)

    @Slot()
    def applyLastWhatIf(self) -> None:
        if self._last_what_if_req is None or self.busy:
            return
        req = self._last_what_if_req
        settings = build_daily_load_settings_snapshot(self._config_getter())
        self._set_busy(True)
        self._shell_vm.showLoading("Aplicando escenario What-If aprobado...", -1)

        def _work() -> ApplyWhatIfResult:
            return self._simulation_service.apply_scenario(req, settings)

        def _on_ok(res: ApplyWhatIfResult) -> None:
            self._set_busy(False)
            self._shell_vm.hideLoading()
            self._last_what_if_req = None
            self._last_what_if_res = _what_if_to_dict(None)
            self.whatIfChanged.emit()
            self.refreshAll()
            self._notifier.notify("Escenario aplicado", res.message, NotificationLevel.SUCCESS)

        def _on_err(err: str) -> None:
            self._set_busy(False)
            self._shell_vm.hideLoading()
            self._notifier.notify("No se pudo aplicar escenario", err, NotificationLevel.ERROR)

        self._worker_pool.submit(_work, on_success=_on_ok, on_error=_on_err)

    @Slot()
    def clearWhatIf(self) -> None:
        self._last_what_if_req = None
        self._last_what_if_res = _what_if_to_dict(None)
        self.whatIfChanged.emit()

    # --- Slots de Gobernanza IA (3 modos + aviso unico + sidecar + cloud) ---

    @Slot()
    def acknowledgeUsageNotice(self) -> None:
        self._ai_service.acknowledge_usage_notice()
        self._refresh_ai_state()

    @Slot()
    def setModeDisabled(self) -> None:
        self._ai_service.set_mode_disabled()
        self._refresh_ai_state()
        self._notifier.notify(
            "IA Desactivada",
            "Modo sin conexión activo (no usa internet ni memoria adicional de IA).",
            NotificationLevel.INFO,
        )

    @Slot(str, result=str)
    def getMaskedApiKeyForProvider(self, provider_id: str) -> str:
        try:
            prov = CloudAIProvider(provider_id.strip().lower())
        except ValueError:
            prov = CloudAIProvider.GEMINI
        return self._ai_service.get_masked_cloud_api_key(prov)

    @Slot(str, str, str, str, str)
    def saveAndTestCloudConnection(
        self,
        provider_id: str,
        connection_name: str,
        api_key_input: str,
        model_override: str,
        custom_base_url: str,
    ) -> None:
        if self.busy:
            return
        try:
            provider = CloudAIProvider(provider_id.strip().lower())
        except ValueError:
            provider = CloudAIProvider.GEMINI

        self._set_busy(True)
        self._shell_vm.showLoading("Probando conexión Cloud (0 tokens)...", -1)

        def _work() -> AIConnectionTestResult:
            return self._ai_service.save_and_test_cloud_connection(
                provider=provider,
                connection_name=connection_name,
                api_key_input=api_key_input,
                model_override=model_override,
                custom_base_url=custom_base_url,
                activate=True,
            )

        def _on_ok(res: AIConnectionTestResult) -> None:
            self._set_busy(False)
            self._shell_vm.hideLoading()
            self._last_connection_test = {
                "tested": True,
                "ok": res.ok,
                "provider": res.provider,
                "message": res.message,
                "endpoint": res.endpoint_checked,
                "models": list(res.models_detected[:25]),
            }
            self._refresh_ai_state()
            self._notifier.notify(
                "Conexión IA Cloud verificada" if res.ok else "Fallo de conexión IA Cloud",
                res.message,
                NotificationLevel.SUCCESS if res.ok else NotificationLevel.ERROR,
            )

        def _on_err(err: str) -> None:
            self._set_busy(False)
            self._shell_vm.hideLoading()
            self._last_connection_test = {
                "tested": True,
                "ok": False,
                "message": err,
                "endpoint": "",
                "models": [],
            }
            self._refresh_ai_state()
            self._notifier.notify("Error probando IA Cloud", err, NotificationLevel.ERROR)

        self._worker_pool.submit(_work, on_success=_on_ok, on_error=_on_err)

    @Slot(str)
    def deleteCloudApiKey(self, provider_id: str) -> None:
        try:
            provider = CloudAIProvider(provider_id.strip().lower())
        except ValueError:
            provider = CloudAIProvider.GEMINI
        self._ai_service.delete_cloud_api_key(provider)
        self._refresh_ai_state()
        self._notifier.notify(
            "API Key eliminada",
            f"Se borró la credencial de {provider.value} del almacén seguro del sistema.",
            NotificationLevel.INFO,
        )

    @Slot(str)
    def downloadLocalSidecar(self, ram_profile_id: str) -> None:
        if self._local_downloading or self.busy:
            return
        try:
            profile = LocalRamProfile(ram_profile_id.strip().lower())
        except ValueError:
            profile = LocalRamProfile.AUTO

        self._local_downloading = True
        self._local_download_pct = 0
        self._local_download_stage = "Iniciando descarga segura..."
        self.downloadProgressChanged.emit()

        def _progress(stage: str, done: int, total: int) -> None:
            self._local_download_stage = stage
            self._local_download_pct = int((done / total) * 100) if total > 0 else 0
            self.downloadProgressChanged.emit()

        def _work() -> LocalSidecarStatus:
            status = self._ai_service.download_local_sidecar(profile, progress_callback=_progress)
            self._ai_service.configure_local_sidecar(ram_profile=profile, activate=True)
            return status

        def _on_ok(status: LocalSidecarStatus) -> None:
            self._local_downloading = False
            self._local_download_pct = 100
            self._local_download_stage = "Instalado y activo"
            self._local_status = status
            self.downloadProgressChanged.emit()
            self._refresh_ai_state()
            self._notifier.notify(
                "IA Local lista",
                f"Se instaló {status.model_spec.display_name}. Se iniciará solo bajo demanda.",
                NotificationLevel.SUCCESS,
            )

        def _on_err(err: str) -> None:
            self._local_downloading = False
            self._local_download_stage = f"Error: {err}"
            self.downloadProgressChanged.emit()
            self._refresh_ai_state()
            self._notifier.notify("Error descargando IA Local", err, NotificationLevel.ERROR)

        self._worker_pool.submit(_work, on_success=_on_ok, on_error=_on_err)

    @Slot(str, int)
    def activateLocalSidecar(self, ram_profile_id: str, idle_seconds: int) -> None:
        try:
            profile = LocalRamProfile(ram_profile_id.strip().lower())
        except ValueError:
            profile = LocalRamProfile.AUTO
        try:
            self._ai_service.configure_local_sidecar(
                ram_profile=profile,
                idle_shutdown_seconds=int(idle_seconds),
                activate=True,
            )
            self._refresh_ai_state()
            self._notifier.notify(
                "IA Local activada",
                f"Perfil '{profile.value}' activo con auto-apagado tras {idle_seconds}s de inactividad.",
                NotificationLevel.SUCCESS,
            )
        except Exception as exc:
            self._notifier.notify("No se pudo activar IA Local", str(exc), NotificationLevel.WARNING)

    @Slot()
    def stopLocalSidecar(self) -> None:
        stopped = self._ai_service.stop_local_sidecar()
        self._refresh_ai_state()
        if stopped:
            self._notifier.notify(
                "Motor local detenido",
                "llama-server.exe detenido correctamente (0 MB RAM).",
                NotificationLevel.INFO,
            )

    @Slot(str)
    def deleteLocalModel(self, ram_profile_id: str) -> None:
        try:
            profile = LocalRamProfile(ram_profile_id.strip().lower())
        except ValueError:
            profile = LocalRamProfile.AUTO
        removed = self._ai_service.delete_local_model(profile)
        self._refresh_ai_state()
        self._notifier.notify(
            "Modelo local eliminado" if removed else "Sin archivos por eliminar",
            "Se liberó el espacio en disco del modelo de IA local."
            if removed
            else "No había archivos locales descargados para este perfil.",
            NotificationLevel.INFO,
        )

    @Slot(str, result=list)
    def getModelsForProvider(self, provider_id: str) -> list[str]:
        """Devuelve catalogo de modelos recomendados + detectados en vivo para el ComboBox."""
        try:
            prov = CloudAIProvider(provider_id.strip().lower())
        except ValueError:
            prov = CloudAIProvider.GEMINI
        if prov == CloudAIProvider.CUSTOM:
            return []
        preset = resolve_cloud_preset(prov)
        ordered: list[str] = list(preset.recommended_models)
        # Incluir modelo guardado si pertenece a este proveedor
        cfg = self._ai_service.intelligence_config
        saved_model = cfg.cloud_model.strip()
        if cfg.cloud_provider == prov and saved_model and saved_model not in ordered:
            ordered.insert(0, saved_model)
        # Fusionar modelos detectados en la ultima prueba de conexion si corresponden
        if (
            self._last_connection_test.get("ok")
            and self._last_connection_test.get("provider") == prov.value
        ):
            for detected in self._last_connection_test.get("models") or []:
                clean = str(detected).strip()
                if clean and clean not in ordered:
                    ordered.append(clean)
        ordered.append("Otro modelo (escribir manualmente)...")
        return ordered

    @Slot(str)
    def saveCustomSystemPrompt(self, prompt_text: str) -> None:
        cleaned = prompt_text.strip()
        self._ai_service.update_governance_settings(custom_system_prompt=cleaned)
        self._refresh_ai_state()
        self._notifier.notify(
            "System Prompt actualizado",
            "Se aplicará tu System Prompt personalizado en las consultas de IA."
            if cleaned
            else "Se restauró el System Prompt predeterminado de NEXORA.",
            NotificationLevel.SUCCESS,
        )

    @Slot(int, bool)
    def updateGovernance(self, monthly_token_limit: int, proactive_enabled: bool) -> None:
        self._ai_service.update_governance_settings(
            monthly_token_limit=int(monthly_token_limit),
            proactive_recommendations_enabled=bool(proactive_enabled),
        )
        self.refreshAll()
        self._notifier.notify(
            "Gobernanza IA guardada",
            f"Tope mensual: {int(monthly_token_limit):,} tokens · Recomendaciones proactivas: "
            f"{'activas' if proactive_enabled else 'pausadas'}.",
            NotificationLevel.SUCCESS,
        )

    @Slot()
    def openAiSettings(self) -> None:
        self._router.navigate("settings")
