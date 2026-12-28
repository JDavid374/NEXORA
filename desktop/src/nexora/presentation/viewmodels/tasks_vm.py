"""ViewModel del modulo Tasks (SIGA): Lista/Kanban, extraccion offline, planes, replan y PDF."""

from __future__ import annotations

from datetime import date, datetime, time
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from PySide6.QtCore import Property, QObject, QTimer, QUrl, Signal, Slot
from PySide6.QtGui import QDesktopServices

from nexora.application.dto.tasks_dto import (
    AddAttachmentCommand,
    ChangeActivityStatusCommand,
    CreateActivityCommand,
    ExportPlanPdfCommand,
    GeneratePlanCommand,
    PlanOperationResult,
    ReorganizePlanCommand,
    UpdateActivityCommand,
    UpdateJourneyProgressCommand,
)
from nexora.application.ports.ai_provider_port import DocumentCondenserPort
from nexora.application.services.event_bus import DomainEvent
from nexora.application.use_cases.tasks.export_plan_pdf import (
    ExportPlanPdfUseCase,
    build_suggested_plan_pdf_filename,
)
from nexora.application.use_cases.tasks.generate_development_plan import (
    PLAN_SESSIONS_CREATED_EVENT,
    GenerateDevelopmentPlanUseCase,
)
from nexora.application.use_cases.tasks.manage_activities import (
    TASKS_UPDATED_EVENT,
    ManageActivitiesUseCase,
)
from nexora.application.use_cases.tasks.reorganize_development_plan import (
    PLAN_REORGANIZED_EVENT,
    ReorganizeDevelopmentPlanUseCase,
)
from nexora.domain.entities.tasks import (
    Actividad,
    ExtractedActivityDraft,
    MarginBand,
    MarginPolicyTable,
    VersionPlan,
)
from nexora.domain.enums.domain_enums import (
    AIMode,
    AttachmentStorageMode,
    JourneyStatus,
    NotificationLevel,
    OverdueStatus,
    TaskCategory,
    TaskPriority,
    TaskStatus,
    WorkSessionStatus,
)
from nexora.domain.services.plan_lifecycle_rules import evaluate_plan_lifecycle
from nexora.infrastructure.ai.ai_orchestrator import IntelligenceAIService
from nexora.infrastructure.configuration.schema import NexoraConfig
from nexora.infrastructure.notifications.in_app_notifier import InAppNotifier
from nexora.presentation.navigation.router import AppRouter
from nexora.presentation.qt_event_bridge import QtEventBusBridge
from nexora.presentation.viewmodels.app_shell_vm import AppShellViewModel
from nexora.presentation.viewmodels.base_viewmodel import BaseViewModel, WorkerPool
from nexora.presentation.viewmodels.calendar_vm import (
    CalendarViewModel,
    build_daily_load_settings_snapshot,
)

_OVERDUE_LABELS = {
    OverdueStatus.A_TIEMPO: "A tiempo",
    OverdueStatus.POR_VENCER: "Por vencer",
    OverdueStatus.VENCIDA: "Vencida",
}
_STATUS_LABELS = {
    TaskStatus.PENDING: "Pendiente",
    TaskStatus.IN_PROGRESS: "En desarrollo",
    TaskStatus.COMPLETED: "Finalizado",
}


def build_margin_policy_table(config: NexoraConfig) -> MarginPolicyTable:
    m = config.tasks.safety_margins_days
    return MarginPolicyTable(
        over_21_days=MarginBand(m.over_21_days.min, m.over_21_days.max),
        days_8_to_21=MarginBand(m.days_8_to_21.min, m.days_8_to_21.max),
        days_3_to_7=MarginBand(m.days_3_to_7.min, m.days_3_to_7.max),
        days_1_to_2=MarginBand(m.days_1_to_2.min, m.days_1_to_2.max),
        same_day=MarginBand(m.same_day.min, m.same_day.max),
    )


def _parse_optional_time(hhmm: str) -> time | None:
    clean = hhmm.strip()
    if not clean:
        return None
    parts = clean.split(":")
    if len(parts) != 2:
        raise ValueError(f"Formato de hora inválido (use HH:MM): {hhmm!r}")
    return time(int(parts[0]), int(parts[1]))


def _resolve_local_path(url_or_path: str) -> Path:
    u = QUrl(url_or_path)
    return Path(u.toLocalFile()) if u.isLocalFile() else Path(url_or_path)


class TasksViewModel(BaseViewModel):
    """Expone el modulo completo Tasks (SIGA) hacia TasksShellPage.qml."""

    tasksChanged = Signal()
    selectionChanged = Signal()
    instructionStatesChanged = Signal()
    draftExtracted = Signal()
    jumpToCalendarRequested = Signal(str)
    aiEstimateReady = Signal(int, str, str)

    def __init__(
        self,
        manage_uc: ManageActivitiesUseCase,
        generate_plan_uc: GenerateDevelopmentPlanUseCase,
        reorganize_plan_uc: ReorganizeDevelopmentPlanUseCase,
        export_pdf_uc: ExportPlanPdfUseCase,
        calendar_vm: CalendarViewModel,
        router: AppRouter,
        config: NexoraConfig,
        event_bus: QtEventBusBridge,
        shell_vm: AppShellViewModel,
        notifier: InAppNotifier,
        worker_pool: WorkerPool,
        ai_service: IntelligenceAIService | None = None,
        document_condenser: DocumentCondenserPort | None = None,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(worker_pool=worker_pool, parent=parent)
        self._manage_uc = manage_uc
        self._generate_plan_uc = generate_plan_uc
        self._reorganize_plan_uc = reorganize_plan_uc
        self._export_pdf_uc = export_pdf_uc
        self._calendar_vm = calendar_vm
        self._router = router
        self._config = config
        self._event_bus = event_bus
        self._shell_vm = shell_vm
        self._notifier = notifier
        self._ai_service = ai_service
        self._document_condenser = document_condenser

        self._view_mode: str = config.tasks.default_view
        self._search_query: str = ""
        self._category_filter: str = "TODAS"
        self._priority_filter: str = "TODAS"
        self._overdue_filter: str = "TODAS"

        self._all_activities: list[Actividad] = []
        self._subjects_catalog: list[dict[str, Any]] = []
        self._selected_activity_id: int = -1
        self._selected_plan_version_id: int = -1
        self._extracted_draft: dict[str, Any] = {}
        self._filtered_cards_cache: list[dict[str, Any]] = []
        self._kanban_pending_cache: list[dict[str, Any]] = []
        self._kanban_in_progress_cache: list[dict[str, Any]] = []
        self._kanban_completed_cache: list[dict[str, Any]] = []
        self._selected_activity_cache: dict[str, Any] = {}
        self._instruction_completion_map: dict[str, bool] = {}
        self._journey_state_map: dict[str, str] = {}

        for topic in (
            TASKS_UPDATED_EVENT,
            PLAN_SESSIONS_CREATED_EVENT,
            PLAN_REORGANIZED_EVENT,
            "planner.schedule_updated",
            "planner.offer_imported",
            "planner.period_deleted",
        ):
            self._event_bus.subscribe(topic, self._on_domain_event)

        self._last_sync_date: date = datetime.now(ZoneInfo(config.locale.timezone)).date()
        self._daily_timer = QTimer(self)
        self._daily_timer.setInterval(60_000)
        self._daily_timer.timeout.connect(self._check_day_rollover)
        self._daily_timer.start()

        self.refresh()

    def _check_day_rollover(self) -> None:
        today_now = datetime.now(ZoneInfo(self._config.locale.timezone)).date()
        if today_now != self._last_sync_date:
            self._last_sync_date = today_now
            self.refresh()

    def _rebuild_filtered_cache(self) -> None:
        cards = self._filtered_cards()
        self._filtered_cards_cache = cards
        self._kanban_pending_cache = [c for c in cards if c["estado"] == TaskStatus.PENDING.value]
        self._kanban_in_progress_cache = [
            c for c in cards if c["estado"] == TaskStatus.IN_PROGRESS.value
        ]
        self._kanban_completed_cache = [
            c for c in cards if c["estado"] == TaskStatus.COMPLETED.value
        ]

    def _rebuild_selection_cache(self) -> None:
        sel = self._compute_selected_activity()
        self._selected_activity_cache = sel
        ins_map: dict[str, bool] = {}
        j_map: dict[str, str] = {}
        ver = sel.get("selected_plan_version")
        if isinstance(ver, dict):
            for j in ver.get("jornadas") or []:
                if not isinstance(j, dict):
                    continue
                j_map[str(j.get("id"))] = str(j.get("estado") or "")
                for ins in j.get("instrucciones") or []:
                    if isinstance(ins, dict):
                        ins_map[str(ins.get("id"))] = bool(ins.get("completada"))
        self._instruction_completion_map = ins_map
        self._journey_state_map = j_map

    def _refresh_single_activity(self, activity_id: int, *, instruction_only: bool = False) -> bool:
        """Recarga unicamente una actividad puntual en memoria sin re-escanear toda la BD."""
        updated = self._manage_uc.get_activity(int(activity_id))
        if updated is None:
            return False
        prev_status: TaskStatus | None = None
        replaced = False
        new_list: list[Actividad] = []
        for item in self._all_activities:
            if item.id == updated.id:
                prev_status = item.estado
                new_list.append(updated)
                replaced = True
            else:
                new_list.append(item)
        if not replaced:
            return False
        self._all_activities = new_list
        self._rebuild_filtered_cache()
        self._rebuild_selection_cache()
        self.tasksChanged.emit()
        if instruction_only and prev_status == updated.estado:
            # Actualizacion in-place de checkboxes/badges sin destruir ni reconstruir el Repeater QML
            self.instructionStatesChanged.emit()
        else:
            self.selectionChanged.emit()
            self.instructionStatesChanged.emit()
        return True

    def _on_domain_event(self, evt: DomainEvent) -> None:
        action = str(evt.payload.get("action") or "") if isinstance(evt.payload, dict) else ""
        if (
            evt.name == TASKS_UPDATED_EVENT
            and action in ("instruction_toggled", "journey_instructions_toggled")
        ):
            aid = evt.payload.get("activity_id")
            if isinstance(aid, int) and aid > 0 and self._refresh_single_activity(
                aid, instruction_only=True
            ):
                return
        self.refresh()

    def reload_from_config(self, config: NexoraConfig) -> None:
        self._config = config
        self.refresh()

    # --- Propiedades de filtros y vistas ---

    @Property(str, notify=tasksChanged)
    def viewMode(self) -> str:
        return self._view_mode

    @Property(str, notify=tasksChanged)
    def searchQuery(self) -> str:
        return self._search_query

    @Property(str, notify=tasksChanged)
    def categoryFilter(self) -> str:
        return self._category_filter

    @Property(str, notify=tasksChanged)
    def priorityFilter(self) -> str:
        return self._priority_filter

    @Property(str, notify=tasksChanged)
    def overdueFilter(self) -> str:
        return self._overdue_filter

    @Property(list, notify=tasksChanged)
    def subjectsCatalog(self) -> list[dict[str, Any]]:
        return self._subjects_catalog

    @Property(dict, notify=draftExtracted)
    def extractedDraft(self) -> dict[str, Any]:
        return self._extracted_draft

    @Property(int, notify=selectionChanged)
    def selectedActivityId(self) -> int:
        return self._selected_activity_id

    @Property(int, notify=selectionChanged)
    def selectedPlanVersionId(self) -> int:
        return self._selected_plan_version_id

    def _serialize_activity_card(self, act: Actividad) -> dict[str, Any]:
        tz_name = self._config.locale.timezone
        today_local = datetime.now(ZoneInfo(tz_name)).date()
        ov = act.overdue_status(timezone_name=tz_name)
        done_sub = sum(1 for s in act.subtareas if s.completada)
        total_sub = len(act.subtareas)

        progress_pct = 0
        plan_ver_label = "Sin plan"
        current_journey_short = ""
        if act.plan is not None and act.plan.version_vigente_id is not None:
            v_cur = next(
                (v for v in act.plan.versiones if v.id == act.plan.version_vigente_id), None
            )
            if v_cur is not None:
                plan_ver_label = f"Plan v{v_cur.numero_version}"
                life = evaluate_plan_lifecycle(
                    act, today=today_local, timezone_name=tz_name, version=v_cur
                )
                if life.total_journeys > 0:
                    if life.all_journeys_completed:
                        current_journey_short = f"Jornadas {life.total_journeys}/{life.total_journeys}"
                    else:
                        current_journey_short = (
                            f"Jornada {life.current_journey_orden}/{life.total_journeys}"
                        )
                all_ins = [i for j in v_cur.jornadas for i in j.instrucciones]
                if all_ins:
                    progress_pct = round(
                        (sum(1 for i in all_ins if i.completada) / len(all_ins)) * 100
                    )
                elif v_cur.jornadas:
                    progress_pct = round(
                        (
                            sum(1 for j in v_cur.jornadas if j.estado == JourneyStatus.COMPLETADA)
                            / len(v_cur.jornadas)
                        )
                        * 100
                    )
        elif total_sub > 0:
            progress_pct = round((done_sub / total_sub) * 100)
        if act.estado == TaskStatus.COMPLETED:
            progress_pct = 100

        return {
            "id": int(act.id or -1),
            "nombre": act.nombre,
            "objetivos": act.objetivos,
            "asignatura_id": int(act.asignatura_id) if act.asignatura_id is not None else -1,
            "asignatura_label": (
                f"{act.asignatura_codigo} · {act.asignatura_nombre}"
                if act.asignatura_codigo
                else "Personal / General"
            ),
            "categoria": act.categoria.value,
            "prioridad": act.prioridad.value,
            "estado": act.estado.value,
            "estado_label": _STATUS_LABELS.get(act.estado, act.estado.value),
            "overdue_status": ov.value,
            "overdue_label": _OVERDUE_LABELS.get(ov, ov.value),
            "fecha_entrega": act.fecha_entrega.isoformat(),
            "hora_entrega": act.hora_entrega.strftime("%H:%M") if act.hora_entrega else "",
            "tiempo_estimado_min": act.tiempo_estimado_min,
            "current_journey_short": current_journey_short,
            "tiempo_registrado_min": act.tiempo_registrado_min,
            "notas": act.notas,
            "has_plan": act.plan is not None,
            "plan_version_label": plan_ver_label,
            "progress_percent": progress_pct,
            "subtasks_done": done_sub,
            "subtasks_total": total_sub,
            "attachments_count": len(act.adjuntos),
        }

    def _filtered_cards(self) -> list[dict[str, Any]]:
        q = self._search_query.strip().lower()
        cat = self._category_filter.lower()
        pri = self._priority_filter.lower()
        ov_flt = self._overdue_filter.lower()
        out: list[dict[str, Any]] = []
        for act in self._all_activities:
            card = self._serialize_activity_card(act)
            if cat != "todas" and card["categoria"] != cat:
                continue
            if pri != "todas" and card["prioridad"] != pri:
                continue
            if ov_flt != "todas" and card["overdue_status"] != ov_flt:
                continue
            if q and (
                q not in card["nombre"].lower()
                and q not in card["asignatura_label"].lower()
                and q not in card["objetivos"].lower()
            ):
                continue
            out.append(card)
        return out

    @Property(list, notify=tasksChanged)
    def filteredActivities(self) -> list[dict[str, Any]]:
        return self._filtered_cards_cache

    @Property(list, notify=tasksChanged)
    def kanbanPending(self) -> list[dict[str, Any]]:
        return self._kanban_pending_cache

    @Property(list, notify=tasksChanged)
    def kanbanInProgress(self) -> list[dict[str, Any]]:
        return self._kanban_in_progress_cache

    @Property(list, notify=tasksChanged)
    def kanbanCompleted(self) -> list[dict[str, Any]]:
        return self._kanban_completed_cache

    @Property(dict, notify=instructionStatesChanged)
    def instructionCompletionMap(self) -> dict[str, bool]:
        return self._instruction_completion_map

    @Property(dict, notify=instructionStatesChanged)
    def journeyStateMap(self) -> dict[str, str]:
        return self._journey_state_map

    @Property(dict, notify=selectionChanged)
    def selectedActivity(self) -> dict[str, Any]:
        return self._selected_activity_cache

    def _compute_selected_activity(self) -> dict[str, Any]:
        act = next((a for a in self._all_activities if a.id == self._selected_activity_id), None)
        if act is None:
            return {}
        tz = ZoneInfo(self._config.locale.timezone)
        base = self._serialize_activity_card(act)
        base["subtareas"] = [
            {
                "id": int(s.id or -1),
                "titulo": s.titulo,
                "completada": s.completada,
            }
            for s in act.subtareas
        ]
        base["adjuntos"] = [
            {
                "id": int(a.id or -1),
                "nombre_original": a.nombre_original,
                "modo": a.modo_almacenamiento.value,
                "tamano_kb": round(a.tamano_bytes / 1024.0, 1),
                "ruta_relativa": a.ruta_relativa,
            }
            for a in act.adjuntos
        ]
        base["historial"] = [
            {
                "estado_anterior": h.estado_anterior,
                "estado_nuevo": h.estado_nuevo,
                "origen": h.origen.value,
                "nota": h.nota,
                "fecha": (
                    h.registrado_at.astimezone(tz).strftime("%d/%m/%Y %H:%M")
                    if h.registrado_at
                    else ""
                ),
            }
            for h in act.historial
        ]

        plan_versions: list[dict[str, Any]] = []
        selected_ver_dict: dict[str, Any] = {}
        if act.plan is not None:
            for v in act.plan.versiones:
                is_cur = v.id == act.plan.version_vigente_id
                plan_versions.append(
                    {
                        "id": int(v.id or -1),
                        "numero_version": v.numero_version,
                        "is_current": is_cur,
                        "label": f"v{v.numero_version}" + (" · Vigente" if is_cur else " · Histórica"),
                        "motivo_cambio": v.motivo_cambio,
                        "fecha_meta": v.fecha_meta_planificacion.isoformat(),
                        "margen_dias": v.margen_aplicado_dias,
                    }
                )
            chosen_v: VersionPlan | None = next(
                (v for v in act.plan.versiones if v.id == self._selected_plan_version_id),
                next(
                    (v for v in act.plan.versiones if v.id == act.plan.version_vigente_id),
                    act.plan.versiones[0] if act.plan.versiones else None,
                ),
            )
            if chosen_v is not None:
                is_cur = chosen_v.id == act.plan.version_vigente_id
                today_local = datetime.now(tz).date()
                life = evaluate_plan_lifecycle(
                    act,
                    today=today_local,
                    timezone_name=self._config.locale.timezone,
                    version=chosen_v,
                )
                jornadas_list: list[dict[str, Any]] = []
                for j in chosen_v.jornadas:
                    ses_text = "Sin horario asignado"
                    ses_date_iso = j.fecha_sugerida.isoformat() if j.fecha_sugerida else ""
                    sched_sessions = [
                        s
                        for s in j.sesiones
                        if not s.es_registro_fuera_calendario
                        and s.estado != WorkSessionStatus.REPROGRAMADA
                    ]
                    if sched_sessions:
                        s0 = sched_sessions[0]
                        sl = s0.inicio_utc.astimezone(tz)
                        el = s0.fin_utc.astimezone(tz)
                        ses_date_iso = sl.date().isoformat()
                        ses_text = f"{sl.strftime('%d/%m/%Y %H:%M')}–{el.strftime('%H:%M')}"
                        if len(sched_sessions) > 1:
                            ses_text += f" (+{len(sched_sessions) - 1} bloque(s))"
                    is_current_j = (
                        is_cur
                        and j.id is not None
                        and j.id == life.current_journey_id
                        and not life.all_journeys_completed
                    )
                    jornadas_list.append(
                        {
                            "id": int(j.id or -1),
                            "orden": j.orden,
                            "etapa_id": int(j.etapa_id) if j.etapa_id is not None else -1,
                            "titulo": j.titulo,
                            "fecha_sugerida": ses_date_iso,
                            "horario_label": ses_text,
                            "duracion_estimada_min": j.duracion_estimada_min,
                            "esfuerzo_programado_min": j.esfuerzo_programado_min,
                            "esfuerzo_ejecutado_min": j.esfuerzo_ejecutado_min,
                            "esfuerzo_pendiente_min": j.esfuerzo_pendiente_min,
                            "esfuerzo_sin_horario_min": j.esfuerzo_sin_horario_min,
                            "tiempo_real_min": j.tiempo_real_min,
                            "estado": j.estado.value,
                            "is_current": is_current_j,
                            "resultado_esperado": j.resultado_esperado,
                            "notas": j.notas,
                            "instrucciones": [
                                {
                                    "id": int(i.id or -1),
                                    "orden": i.orden,
                                    "contenido": i.contenido,
                                    "completada": i.completada,
                                }
                                for i in j.instrucciones
                            ],
                        }
                    )
                etapas_list = [
                    {
                        "id": int(st.id or -1),
                        "orden": st.orden,
                        "titulo": st.titulo,
                        "descripcion": st.descripcion,
                        "resultado_esperado": st.resultado_esperado,
                        "journeys_count": sum(
                            1 for j in chosen_v.jornadas if j.etapa_id == st.id
                        ),
                    }
                    for st in chosen_v.etapas
                ]
                if life.total_journeys == 0:
                    cur_banner = ""
                elif life.all_journeys_completed:
                    cur_banner = f"Todas las jornadas completadas ({life.total_journeys}/{life.total_journeys})"
                else:
                    cur_banner = (
                        f"Jornada actual: J{life.current_journey_orden} de {life.total_journeys}"
                        f" · {life.current_journey_title}"
                    )
                selected_ver_dict = {
                    "id": int(chosen_v.id or -1),
                    "numero_version": chosen_v.numero_version,
                    "is_current": is_cur,
                    "motivo_cambio": chosen_v.motivo_cambio,
                    "fecha_meta": chosen_v.fecha_meta_planificacion.isoformat(),
                    "margen_dias": chosen_v.margen_aplicado_dias,
                    "objetivo_general": act.plan.objetivo_general,
                    "esfuerzo_estimado_min": chosen_v.esfuerzo_estimado_min,
                    "esfuerzo_programado_min": chosen_v.esfuerzo_programado_min,
                    "esfuerzo_ejecutado_min": chosen_v.esfuerzo_ejecutado_min,
                    "esfuerzo_pendiente_min": chosen_v.esfuerzo_pendiente_min,
                    "esfuerzo_sin_horario_min": chosen_v.esfuerzo_sin_horario_min,
                    "current_journey_id": int(life.current_journey_id or -1),
                    "current_journey_orden": life.current_journey_orden,
                    "total_journeys": life.total_journeys,
                    "current_journey_banner": cur_banner,
                    "all_journeys_completed": life.all_journeys_completed,
                    "etapas": etapas_list,
                    "jornadas": jornadas_list,
                }
        base["plan_versions"] = plan_versions
        base["selected_plan_version"] = selected_ver_dict
        return base

    # --- Slots de filtro y navegacion ---

    @Slot(str)
    def setViewMode(self, mode: str) -> None:
        clean = mode.strip().lower()
        if clean in {"list", "kanban"} and clean != self._view_mode:
            self._view_mode = clean
            self.tasksChanged.emit()

    @Slot(str)
    def setSearchQuery(self, q: str) -> None:
        if self._search_query != q:
            self._search_query = q
            self._rebuild_filtered_cache()
            self.tasksChanged.emit()

    @Slot(str)
    def setCategoryFilter(self, cat: str) -> None:
        if self._category_filter != cat:
            self._category_filter = cat
            self._rebuild_filtered_cache()
            self.tasksChanged.emit()

    @Slot(str)
    def setPriorityFilter(self, pri: str) -> None:
        if self._priority_filter != pri:
            self._priority_filter = pri
            self._rebuild_filtered_cache()
            self.tasksChanged.emit()

    @Slot(str)
    def setOverdueFilter(self, ov: str) -> None:
        if self._overdue_filter != ov:
            self._overdue_filter = ov
            self._rebuild_filtered_cache()
            self.tasksChanged.emit()

    @Slot(int)
    def selectActivity(self, activity_id: int) -> None:
        self._selected_activity_id = int(activity_id)
        act = next((a for a in self._all_activities if a.id == self._selected_activity_id), None)
        if act is not None and act.plan is not None and act.plan.version_vigente_id is not None:
            self._selected_plan_version_id = int(act.plan.version_vigente_id)
        else:
            self._selected_plan_version_id = -1
        self._rebuild_selection_cache()
        self.selectionChanged.emit()
        self.instructionStatesChanged.emit()

    @Slot(int)
    def selectPlanVersion(self, version_id: int) -> None:
        self._selected_plan_version_id = int(version_id)
        self._rebuild_selection_cache()
        self.selectionChanged.emit()
        self.instructionStatesChanged.emit()

    @Slot()
    def refresh(self) -> None:
        self._last_sync_date = datetime.now(ZoneInfo(self._config.locale.timezone)).date()
        self._manage_uc.sync_plan_lifecycles(timezone_name=self._config.locale.timezone)
        self._all_activities = self._manage_uc.list_activities()
        raw_subjs = self._manage_uc.list_subjects()
        self._subjects_catalog = [{"id": -1, "label": "Sin asignatura (personal)"}] + [
            {"id": int(s["id"]), "label": f"{s['codigo']} · {s['nombre']}"}
            for s in raw_subjs
        ]
        if self._selected_activity_id >= 0:
            still_there = any(a.id == self._selected_activity_id for a in self._all_activities)
            if not still_there:
                self._selected_activity_id = -1
                self._selected_plan_version_id = -1
        if self._selected_activity_id < 0 and self._all_activities:
            first = self._all_activities[0]
            self._selected_activity_id = int(first.id or -1)
            if first.plan is not None and first.plan.version_vigente_id is not None:
                self._selected_plan_version_id = int(first.plan.version_vigente_id)

        self._rebuild_filtered_cache()
        self._rebuild_selection_cache()
        self.tasksChanged.emit()
        self.selectionChanged.emit()
        self.instructionStatesChanged.emit()

    # --- Extraccion offline "Desde archivo" ---

    @Slot(str)
    def extractActivityFromFile(self, file_url_or_path: str) -> None:
        if self.busy or not file_url_or_path.strip():
            return
        local_path = _resolve_local_path(file_url_or_path)
        self._set_busy(True)
        self._shell_vm.showLoading(f"Analizando documento ({local_path.name})...", -1)

        def _work() -> ExtractedActivityDraft:
            return self._manage_uc.extract_from_file(local_path)

        def _on_ok(draft: ExtractedActivityDraft) -> None:
            self._set_busy(False)
            self._shell_vm.hideLoading()
            self._extracted_draft = {
                "source_path": draft.source_path,
                "source_name": draft.source_name,
                "nombre": draft.nombre,
                "objetivos": draft.objetivos,
                "categoria": draft.categoria.value if draft.categoria is not None else "",
                "fecha_entrega": (
                    draft.fecha_entrega.isoformat() if draft.fecha_entrega is not None else ""
                ),
                "hora_entrega": (
                    draft.hora_entrega.strftime("%H:%M") if draft.hora_entrega is not None else ""
                ),
                "tiempo_estimado_min": (
                    str(draft.tiempo_estimado_min) if draft.tiempo_estimado_min is not None else ""
                ),
                "notas_extraccion": draft.notas_extraccion,
            }
            self.draftExtracted.emit()
            self._notifier.notify(
                "Datos extraídos del archivo",
                draft.notas_extraccion,
                NotificationLevel.INFO,
            )

        def _on_err(err: str) -> None:
            self._set_busy(False)
            self._shell_vm.hideLoading()
            self._notifier.notify("Error al leer archivo", err, NotificationLevel.ERROR)

        self._worker_pool.submit(_work, on_success=_on_ok, on_error=_on_err)

    # --- CRUD Actividad, Subtareas, Adjuntos, Tiempo, Estados ---

    @Slot(str, str, int, str, str, str, str, int, str, str, str, bool)
    def createActivity(
        self,
        nombre: str,
        objetivos: str,
        asignatura_id: int,
        categoria: str,
        prioridad: str,
        fecha_entrega_iso: str,
        hora_entrega_hhmm: str,
        tiempo_estimado_min: int,
        notas: str,
        adjunto_path: str,
        adjunto_modo: str,
        generate_plan_now: bool,
    ) -> None:
        self.createActivityWithPlanMode(
            nombre,
            objetivos,
            asignatura_id,
            categoria,
            prioridad,
            fecha_entrega_iso,
            hora_entrega_hhmm,
            tiempo_estimado_min,
            notas,
            adjunto_path,
            adjunto_modo,
            "deterministic" if generate_plan_now else "none",
            adjunto_path,
        )

    @Slot(str, str, int, str, str, str, str, int, str, str, str, str, str)
    def createActivityWithPlanMode(
        self,
        nombre: str,
        objetivos: str,
        asignatura_id: int,
        categoria: str,
        prioridad: str,
        fecha_entrega_iso: str,
        hora_entrega_hhmm: str,
        tiempo_estimado_min: int,
        notas: str,
        adjunto_path: str,
        adjunto_modo: str,
        plan_mode: str,
        source_doc_path: str = "",
    ) -> None:
        try:
            due_d = date.fromisoformat(fecha_entrega_iso.strip()[:10])
            due_t = _parse_optional_time(hora_entrega_hhmm)
            att_p = _resolve_local_path(adjunto_path) if adjunto_path.strip() else None
            att_m = (
                AttachmentStorageMode(adjunto_modo)
                if adjunto_modo
                else AttachmentStorageMode.COPIA_GESTIONADA
            )
            created = self._manage_uc.create_activity(
                CreateActivityCommand(
                    nombre=nombre,
                    objetivos=objetivos,
                    asignatura_id=int(asignatura_id) if int(asignatura_id) >= 0 else None,
                    categoria=TaskCategory(categoria or self._config.tasks.default_category.value),
                    prioridad=TaskPriority(prioridad or self._config.tasks.default_priority.value),
                    fecha_entrega=due_d,
                    hora_entrega=due_t,
                    tiempo_estimado_min=max(
                        15,
                        int(tiempo_estimado_min)
                        if int(tiempo_estimado_min) > 0
                        else self._config.tasks.default_session_duration_minutes,
                    ),
                    notas=notas,
                    adjunto_inicial_path=att_p,
                    adjunto_inicial_modo=att_m,
                    timezone_name=self._config.locale.timezone,
                )
            )
            assert created.id is not None
            self._selected_activity_id = int(created.id)
            self.selectionChanged.emit()
            self._notifier.notify(
                "Actividad registrada",
                f"'{created.nombre}' creada (entrega {created.fecha_entrega.isoformat()}).",
                NotificationLevel.SUCCESS,
            )
            mode_clean = plan_mode.strip().lower()
            if mode_clean == "ai":
                # Si el usuario no conservo el archivo como adjunto pero si lo cargo desde archivo,
                # condensamos su contenido para pasarlo a la IA sin perder el contexto del documento.
                extra_doc_ctx = ""
                if (
                    att_p is None
                    and source_doc_path.strip()
                    and self._document_condenser is not None
                ):
                    src_p = _resolve_local_path(source_doc_path)
                    budget = (
                        2200
                        if (self._ai_service is not None and self._ai_service.mode == AIMode.LOCAL_SIDECAR)
                        else 4500
                    )
                    extra_doc_ctx = self._document_condenser.condense_document_for_ai(
                        src_p,
                        max_chars=budget,
                    )
                self._generate_plan_internal(
                    created.id,
                    use_ai=True,
                    attachment_context_text=extra_doc_ctx,
                )
            elif mode_clean == "deterministic":
                self._generate_plan_internal(created.id, use_ai=False)
        except Exception as exc:
            self._notifier.notify("Error al crear actividad", str(exc), NotificationLevel.ERROR)

    @Slot(int, str, str, int, str, str, str, str, int, str)
    def updateActivity(
        self,
        activity_id: int,
        nombre: str,
        objetivos: str,
        asignatura_id: int,
        categoria: str,
        prioridad: str,
        fecha_entrega_iso: str,
        hora_entrega_hhmm: str,
        tiempo_estimado_min: int,
        notas: str,
    ) -> None:
        try:
            prev_act = next(
                (a for a in self._all_activities if a.id == int(activity_id)),
                None,
            )
            due_d = date.fromisoformat(fecha_entrega_iso.strip()[:10])
            due_t = _parse_optional_time(hora_entrega_hhmm)
            self._manage_uc.update_activity(
                UpdateActivityCommand(
                    activity_id=int(activity_id),
                    nombre=nombre,
                    objetivos=objetivos,
                    asignatura_id=int(asignatura_id) if int(asignatura_id) >= 0 else None,
                    categoria=TaskCategory(categoria),
                    prioridad=TaskPriority(prioridad),
                    fecha_entrega=due_d,
                    hora_entrega=due_t,
                    tiempo_estimado_min=max(15, int(tiempo_estimado_min)),
                    notas=notas,
                    timezone_name=self._config.locale.timezone,
                )
            )
            due_changed_with_plan = (
                prev_act is not None
                and prev_act.plan is not None
                and prev_act.fecha_entrega != due_d
            )
            msg = (
                f"Cambios guardados en '{nombre.strip()}'. Si cambiaste la fecha de entrega, "
                "puedes usar «Reorganizar plan» para ajustar las jornadas."
                if due_changed_with_plan
                else f"Cambios guardados en '{nombre.strip()}'."
            )
            self._notifier.notify(
                "Actividad actualizada",
                msg,
                NotificationLevel.SUCCESS,
            )
        except Exception as exc:
            self._notifier.notify("Error al actualizar actividad", str(exc), NotificationLevel.ERROR)

    @Slot(int)
    def deleteActivity(self, activity_id: int) -> None:
        try:
            if self._manage_uc.delete_activity(int(activity_id)):
                self._notifier.notify(
                    "Actividad eliminada",
                    "Se eliminaron la actividad, su plan y las sesiones agendadas.",
                    NotificationLevel.INFO,
                )
            else:
                # Si la actividad ya habia sido eliminada en BD, sincronizamos la lista en pantalla
                self.refresh()
        except Exception as exc:
            self.refresh()
            self._notifier.notify("Error al eliminar actividad", str(exc), NotificationLevel.ERROR)

    @Slot(int, str, bool, str)
    def changeActivityStatus(
        self,
        activity_id: int,
        new_status: str,
        confirmed_by_user: bool,
        nota: str = "",
    ) -> None:
        try:
            st = TaskStatus(new_status)
            act = self._manage_uc.change_status(
                ChangeActivityStatusCommand(
                    activity_id=int(activity_id),
                    new_status=st,
                    confirmed_by_user=bool(confirmed_by_user),
                    nota=nota,
                )
            )
            self._notifier.notify(
                "Estado actualizado",
                f"'{act.nombre}' ahora está en estado {_STATUS_LABELS.get(st, st.value)}.",
                NotificationLevel.SUCCESS,
            )
        except Exception as exc:
            self._notifier.notify("Cambio de estado bloqueado", str(exc), NotificationLevel.WARNING)

    @Slot(int, str)
    def addSubtask(self, activity_id: int, titulo: str) -> None:
        try:
            self._manage_uc.add_subtask(int(activity_id), titulo)
        except Exception as exc:
            self._notifier.notify("Error en subtarea", str(exc), NotificationLevel.ERROR)

    @Slot(int, bool)
    def toggleSubtask(self, subtask_id: int, completada: bool) -> None:
        try:
            self._manage_uc.toggle_subtask(int(subtask_id), bool(completada))
        except Exception as exc:
            self._notifier.notify("Error en subtarea", str(exc), NotificationLevel.ERROR)

    @Slot(int, int)
    def deleteSubtask(self, subtask_id: int, activity_id: int) -> None:
        try:
            self._manage_uc.delete_subtask(int(subtask_id), int(activity_id))
        except Exception as exc:
            self._notifier.notify("Error al eliminar subtarea", str(exc), NotificationLevel.ERROR)

    @Slot(int, str, str)
    def addAttachment(self, activity_id: int, file_url_or_path: str, modo: str) -> None:
        if not file_url_or_path.strip():
            return
        try:
            att = self._manage_uc.add_attachment(
                AddAttachmentCommand(
                    actividad_id=int(activity_id),
                    source_path=_resolve_local_path(file_url_or_path),
                    modo=AttachmentStorageMode(modo or AttachmentStorageMode.COPIA_GESTIONADA.value),
                )
            )
            self._notifier.notify(
                "Adjunto agregado",
                f"'{att.nombre_original}' guardado ({att.modo_almacenamiento.value}).",
                NotificationLevel.SUCCESS,
            )
        except Exception as exc:
            self._notifier.notify("Error al adjuntar archivo", str(exc), NotificationLevel.ERROR)

    @Slot(int)
    def deleteAttachment(self, attachment_id: int) -> None:
        try:
            if self._manage_uc.delete_attachment(int(attachment_id)):
                self._notifier.notify(
                    "Adjunto eliminado",
                    "Archivo desvinculado correctamente.",
                    NotificationLevel.INFO,
                )
        except Exception as exc:
            self._notifier.notify("Error al eliminar adjunto", str(exc), NotificationLevel.ERROR)

    @Slot(int)
    def openAttachment(self, attachment_id: int) -> None:
        act = next((a for a in self._all_activities if a.id == self._selected_activity_id), None)
        if act is None:
            return
        att = next((x for x in act.adjuntos if x.id == int(attachment_id)), None)
        if att is None:
            return
        try:
            resolved = self._manage_uc.resolve_attachment_path(att)
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(resolved)))
        except Exception as exc:
            self._notifier.notify("No se pudo abrir adjunto", str(exc), NotificationLevel.ERROR)

    @Slot(int, int, int)
    def logTime(self, activity_id: int, minutes: int, jornada_id: int = -1) -> None:
        if not self._guard_current_version("registrar tiempo"):
            return
        try:
            self._manage_uc.log_time(
                int(activity_id),
                int(minutes),
                jornada_id=int(jornada_id) if int(jornada_id) >= 0 else None,
                auto_start_activity=bool(self._config.tasks.auto_start_on_first_session),
            )
            self._notifier.notify(
                "Tiempo registrado",
                f"+{int(minutes)} min sumados al registro de trabajo.",
                NotificationLevel.SUCCESS,
            )
        except Exception as exc:
            self._notifier.notify("Error al registrar tiempo", str(exc), NotificationLevel.ERROR)

    # --- Estimacion de esfuerzo (determinista u opt-in IA) ---

    @Slot(str, str, str, str, bool)
    def estimateWorkloadWithAi(
        self,
        nombre: str,
        categoria: str,
        objetivos: str,
        notas: str,
        use_ai: bool,
    ) -> None:
        self.estimateWorkloadWithFile(nombre, categoria, objetivos, notas, "", use_ai)

    @Slot(str, str, str, str, str, bool)
    def estimateWorkloadWithFile(
        self,
        nombre: str,
        categoria: str,
        objetivos: str,
        notas: str,
        attachment_path: str,
        use_ai: bool,
    ) -> None:
        if self.busy or not nombre.strip():
            return
        try:
            cat_enum = TaskCategory(categoria.strip().lower())
        except ValueError:
            cat_enum = TaskCategory.TALLER

        self._set_busy(True)
        label = "Estimando carga académica con IA..." if use_ai else "Calculando carga estimada..."
        self._shell_vm.showLoading(label, -1)

        def _work() -> tuple[int, str, str, str]:
            condensed_doc = ""
            if attachment_path.strip() and self._document_condenser is not None:
                budget = (
                    2200
                    if (self._ai_service is not None and self._ai_service.mode == AIMode.LOCAL_SIDECAR)
                    else 4500
                )
                condensed_doc = self._document_condenser.condense_document_for_ai(
                    _resolve_local_path(attachment_path),
                    max_chars=budget,
                )
            if self._ai_service is not None:
                est = self._ai_service.estimate_workload(
                    nombre=nombre.strip(),
                    categoria=cat_enum,
                    descripcion=notas.strip(),
                    objetivos=objetivos.strip(),
                    texto_adjunto=condensed_doc,
                    use_ai=bool(use_ai),
                )
                return est.minutos_estimados, est.complejidad, est.justificacion, est.origen
            from nexora.infrastructure.ai.ai_orchestrator import deterministic_estimate_workload

            est = deterministic_estimate_workload(
                nombre=nombre.strip(),
                categoria=cat_enum,
                descripcion=notas.strip(),
                objetivos=objetivos.strip(),
                texto_adjunto=condensed_doc,
            )
            return est.minutos_estimados, est.complejidad, est.justificacion, est.origen

        def _on_ok(res: tuple[int, str, str, str]) -> None:
            self._set_busy(False)
            self._shell_vm.hideLoading()
            minutos, complejidad, justif, origen = res
            self.aiEstimateReady.emit(minutos, complejidad, justif)
            self._notifier.notify(
                f"Carga estimada ({'con IA' if origen == 'ia' else 'automática'}): {minutos} min",
                f"Complejidad {complejidad} · {justif}",
                NotificationLevel.INFO,
            )

        def _on_err(err: str) -> None:
            self._set_busy(False)
            self._shell_vm.hideLoading()
            self._notifier.notify("Error al estimar carga", err, NotificationLevel.ERROR)

        self._worker_pool.submit(_work, on_success=_on_ok, on_error=_on_err)

    # --- Plan de desarrollo, Reorganizacion 12 pasos y Exportacion PDF ---

    @Slot(int)
    def generatePlan(self, activity_id: int) -> None:
        self.generatePlanWithAi(int(activity_id), False)

    @Slot(int, bool)
    def generatePlanWithAi(self, activity_id: int, use_ai: bool) -> None:
        self._generate_plan_internal(int(activity_id), use_ai=bool(use_ai))

    def _generate_plan_internal(
        self,
        activity_id: int,
        *,
        use_ai: bool,
        attachment_context_text: str = "",
    ) -> None:
        if self.busy or int(activity_id) < 0:
            return
        self._set_busy(True)
        loading_msg = (
            "Organizando plan con IA y agendando tus sesiones..."
            if use_ai
            else "Creando plan de desarrollo y agendando tus sesiones..."
        )
        self._shell_vm.showLoading(loading_msg, -1)
        cmd = GeneratePlanCommand(
            actividad_id=int(activity_id),
            daily_load=build_daily_load_settings_snapshot(self._config),
            margin_table=build_margin_policy_table(self._config),
            use_ai=bool(use_ai),
            attachment_context_text=attachment_context_text,
        )

        def _work() -> PlanOperationResult:
            return self._generate_plan_uc.execute(cmd)

        def _on_ok(res: PlanOperationResult) -> None:
            self._set_busy(False)
            self._shell_vm.hideLoading()
            self._selected_plan_version_id = int(res.version.id or -1)
            self.refresh()
            warn_txt = (
                f" · {len(res.warnings)} advertencia(s) de carga."
                if res.warnings
                else ""
            )
            ai_tag = " (IA)" if res.ai_used else ""
            extra_ai = f" · {res.ai_notes}" if res.ai_notes else ""
            self._notifier.notify(
                f"Plan v{res.version.numero_version}{ai_tag} generado",
                f"{len(res.version.jornadas)} jornada(s), {res.sessions_created} sesión(es) "
                f"agendada(s) (meta {res.margin_info.fecha_meta_planificacion.isoformat()}){warn_txt}{extra_ai}",
                NotificationLevel.WARNING if res.warnings else NotificationLevel.SUCCESS,
            )

        def _on_err(err: str) -> None:
            self._set_busy(False)
            self._shell_vm.hideLoading()
            self._notifier.notify("Error al generar plan", err, NotificationLevel.ERROR)

        self._worker_pool.submit(_work, on_success=_on_ok, on_error=_on_err)

    @Slot(int, str, int, int, str, list, list)
    def reorganizePlanDetailed(
        self,
        activity_id: int,
        motivo: str,
        extra_logged_minutes: int,
        extra_logged_jornada_id: int,
        extra_notes: str,
        completed_journey_ids: list[Any],
        completed_instruction_ids: list[Any],
    ) -> None:
        self.reorganizePlanDetailedWithAi(
            int(activity_id),
            motivo,
            int(extra_logged_minutes),
            int(extra_logged_jornada_id),
            extra_notes,
            completed_journey_ids,
            completed_instruction_ids,
            False,
        )

    @Slot(int, str, int, int, str, list, list, bool)
    def reorganizePlanDetailedWithAi(
        self,
        activity_id: int,
        motivo: str,
        extra_logged_minutes: int,
        extra_logged_jornada_id: int,
        extra_notes: str,
        completed_journey_ids: list[Any],
        completed_instruction_ids: list[Any],
        use_ai: bool,
    ) -> None:
        if self.busy or int(activity_id) < 0:
            return
        if not self._guard_current_version("reorganizar el plan"):
            return
        self._set_busy(True)
        loading_msg = (
            "Reorganizando plan con diagnóstico IA y preservando avances..."
            if use_ai
            else "Reorganizando plan (preservando avances y versiones)..."
        )
        self._shell_vm.showLoading(loading_msg, -1)
        cmd = ReorganizePlanCommand(
            actividad_id=int(activity_id),
            motivo_cambio=motivo.strip() or "Reorganización automática del plan",
            daily_load=build_daily_load_settings_snapshot(self._config),
            margin_table=build_margin_policy_table(self._config),
            completed_instruction_ids=tuple(int(x) for x in completed_instruction_ids),
            completed_journey_ids=tuple(int(x) for x in completed_journey_ids),
            extra_logged_minutes=max(0, int(extra_logged_minutes)),
            extra_logged_jornada_id=(
                int(extra_logged_jornada_id) if int(extra_logged_jornada_id) >= 0 else None
            ),
            extra_notes=extra_notes,
            use_ai=bool(use_ai),
        )

        def _work() -> PlanOperationResult:
            return self._reorganize_plan_uc.execute(cmd)

        def _on_ok(res: PlanOperationResult) -> None:
            self._set_busy(False)
            self._shell_vm.hideLoading()
            self._selected_plan_version_id = int(res.version.id or -1)
            self.refresh()
            unsched_txt = (
                f" · {res.esfuerzo_sin_horario_min} min pendientes de horario."
                if res.esfuerzo_sin_horario_min > 0
                else "."
            )
            ai_suffix = f" · {res.ai_notes}" if res.ai_notes else ""
            self._notifier.notify(
                f"Plan reorganizado a v{res.version.numero_version}",
                f"Avances preservados · {res.sessions_created} sesión(es) reprogramada(s) "
                f"(meta {res.margin_info.fecha_meta_planificacion.isoformat()}){unsched_txt}{ai_suffix}",
                NotificationLevel.WARNING if res.esfuerzo_sin_horario_min > 0 else NotificationLevel.SUCCESS,
            )

        def _on_err(err: str) -> None:
            self._set_busy(False)
            self._shell_vm.hideLoading()
            self._notifier.notify("Error al reorganizar plan", err, NotificationLevel.ERROR)

        self._worker_pool.submit(_work, on_success=_on_ok, on_error=_on_err)

    @Slot(int, str, int, str)
    def reorganizePlan(
        self,
        activity_id: int,
        motivo: str,
        extra_logged_minutes: int,
        extra_notes: str,
    ) -> None:
        self.reorganizePlanDetailed(
            int(activity_id),
            motivo,
            int(extra_logged_minutes),
            -1,
            extra_notes,
            [],
            [],
        )

    def _guard_current_version(self, action_label: str) -> bool:
        act = next((a for a in self._all_activities if a.id == self._selected_activity_id), None)
        if (
            act is not None
            and act.plan is not None
            and act.plan.version_vigente_id is not None
            and self._selected_plan_version_id >= 0
            and int(self._selected_plan_version_id) != int(act.plan.version_vigente_id)
        ):
            self._notifier.notify(
                "Versión histórica (solo lectura)",
                f"No se puede {action_label} en una versión histórica del plan.",
                NotificationLevel.WARNING,
            )
            return False
        return True

    @Slot(int, bool)
    def toggleInstruction(self, instruction_id: int, completada: bool) -> None:
        if not self._guard_current_version("modificar instrucciones"):
            return
        try:
            self._manage_uc.toggle_instruction(
                int(instruction_id),
                bool(completada),
                auto_start_activity=bool(self._config.tasks.auto_start_on_first_session),
            )
        except Exception as exc:
            self._notifier.notify("Error en instrucción", str(exc), NotificationLevel.ERROR)

    @Slot(int, bool)
    def toggleAllJourneyInstructions(self, jornada_id: int, completada: bool) -> None:
        if not self._guard_current_version("modificar instrucciones"):
            return
        try:
            self._manage_uc.toggle_all_journey_instructions(
                int(jornada_id),
                bool(completada),
                auto_start_activity=bool(self._config.tasks.auto_start_on_first_session),
            )
        except Exception as exc:
            self._notifier.notify("Error en instrucciones", str(exc), NotificationLevel.ERROR)

    @Slot(int, str, str, str)
    def addPlanStage(
        self,
        activity_id: int,
        titulo: str,
        descripcion: str = "",
        resultado_esperado: str = "",
    ) -> None:
        if not self._guard_current_version("añadir etapas"):
            return
        try:
            self._manage_uc.add_plan_stage(
                int(activity_id),
                titulo,
                descripcion=descripcion,
                resultado_esperado=resultado_esperado,
            )
        except Exception as exc:
            self._notifier.notify("Error al añadir etapa", str(exc), NotificationLevel.ERROR)

    @Slot(int, str, str, str)
    def updatePlanStage(
        self,
        stage_id: int,
        titulo: str,
        descripcion: str = "",
        resultado_esperado: str = "",
    ) -> None:
        if not self._guard_current_version("editar etapas"):
            return
        try:
            self._manage_uc.update_plan_stage(
                int(stage_id),
                titulo,
                descripcion=descripcion,
                resultado_esperado=resultado_esperado,
            )
        except Exception as exc:
            self._notifier.notify("Error al editar etapa", str(exc), NotificationLevel.ERROR)

    @Slot(int)
    def deletePlanStage(self, stage_id: int) -> None:
        self.deletePlanStageReassign(int(stage_id), -1)

    @Slot(int, int)
    def deletePlanStageReassign(self, stage_id: int, reassign_to_stage_id: int = -1) -> None:
        if not self._guard_current_version("eliminar etapas"):
            return
        try:
            self._manage_uc.delete_plan_stage(
                int(stage_id),
                reassign_to_stage_id=(
                    int(reassign_to_stage_id) if int(reassign_to_stage_id) >= 0 else None
                ),
            )
        except Exception as exc:
            self._notifier.notify("Error al eliminar etapa", str(exc), NotificationLevel.ERROR)

    @Slot(int, str)
    def addPlanInstruction(self, jornada_id: int, contenido: str) -> None:
        if not self._guard_current_version("añadir instrucciones"):
            return
        try:
            self._manage_uc.add_plan_instruction(int(jornada_id), contenido)
        except Exception as exc:
            self._notifier.notify("Error al añadir instrucción", str(exc), NotificationLevel.ERROR)

    @Slot(int, str)
    def updatePlanInstruction(self, instruction_id: int, contenido: str) -> None:
        if not self._guard_current_version("editar instrucciones"):
            return
        try:
            self._manage_uc.update_plan_instruction(int(instruction_id), contenido)
        except Exception as exc:
            self._notifier.notify("Error al editar instrucción", str(exc), NotificationLevel.ERROR)

    @Slot(int)
    def deletePlanInstruction(self, instruction_id: int) -> None:
        if not self._guard_current_version("eliminar instrucciones"):
            return
        try:
            self._manage_uc.delete_plan_instruction(int(instruction_id))
        except Exception as exc:
            self._notifier.notify("Error al eliminar instrucción", str(exc), NotificationLevel.ERROR)

    @Slot(int, int)
    def setActiveJourney(self, activity_id: int, jornada_id: int) -> None:
        if not self._guard_current_version("cambiar jornada activa"):
            return
        try:
            self._manage_uc.set_active_journey(
                int(activity_id),
                int(jornada_id),
                auto_start_activity=bool(self._config.tasks.auto_start_on_first_session),
            )
            self._notifier.notify(
                "Jornada activa actualizada",
                "El plan se ubicó en la jornada seleccionada.",
                NotificationLevel.INFO,
            )
        except Exception as exc:
            self._notifier.notify("Error al cambiar jornada", str(exc), NotificationLevel.ERROR)

    @Slot(int, str, int)
    def setJourneyStatus(
        self,
        jornada_id: int,
        status_str: str,
        tiempo_delta_min: int = 0,
    ) -> None:
        if not self._guard_current_version("actualizar jornadas"):
            return
        try:
            self._manage_uc.update_journey_progress(
                UpdateJourneyProgressCommand(
                    jornada_id=int(jornada_id),
                    estado=JourneyStatus(status_str),
                    tiempo_real_delta_min=max(0, int(tiempo_delta_min)),
                    auto_start_activity=bool(self._config.tasks.auto_start_on_first_session),
                )
            )
            self._notifier.notify(
                "Jornada actualizada",
                f"Estado cambiado a '{status_str}'.",
                NotificationLevel.SUCCESS,
            )
        except Exception as exc:
            self._notifier.notify("Error al actualizar jornada", str(exc), NotificationLevel.ERROR)

    @Slot(int, int, result=str)
    def suggestedPlanPdfFilename(self, activity_id: int, version_id: int) -> str:
        act = next((a for a in self._all_activities if a.id == int(activity_id)), None)
        if act is None or act.plan is None:
            return "NEXORA_Plan.pdf"
        ver = next((v for v in act.plan.versiones if v.id == int(version_id)), None)
        v_num = ver.numero_version if ver is not None else 1
        return build_suggested_plan_pdf_filename(
            act.asignatura_codigo,
            act.nombre,
            v_num,
            timezone_name=self._config.locale.timezone,
        )

    @Slot(int, int, str, bool, bool)
    def exportPlanPdf(
        self,
        activity_id: int,
        version_id: int,
        output_url_or_path: str,
        include_tables: bool = True,
        include_history: bool = True,
    ) -> None:
        if self.busy or int(activity_id) < 0:
            return
        out_path = _resolve_local_path(output_url_or_path) if output_url_or_path.strip() else None
        out_dir = (
            Path(self._config.tasks.pdf_export_default_dir)
            if self._config.tasks.pdf_export_default_dir
            else None
        )
        self._set_busy(True)
        self._shell_vm.showLoading("Generando PDF corporativo del Plan de Desarrollo...", -1)
        cmd = ExportPlanPdfCommand(
            actividad_id=int(activity_id),
            version_id=int(version_id) if int(version_id) >= 0 else None,
            output_path=out_path,
            output_dir=out_dir,
            timezone_name=self._config.locale.timezone,
            include_schedule_table=bool(include_tables),
            include_version_history=bool(include_history),
        )

        def _work() -> Path:
            return self._export_pdf_uc.execute(cmd)

        def _on_ok(pdf_path: Path) -> None:
            self._set_busy(False)
            self._shell_vm.hideLoading()
            self._notifier.notify(
                "PDF del plan exportado",
                f"Guardado en '{pdf_path.name}' y abierto automáticamente.",
                NotificationLevel.SUCCESS,
            )
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(pdf_path)))

        def _on_err(err: str) -> None:
            self._set_busy(False)
            self._shell_vm.hideLoading()
            self._notifier.notify("Error al exportar PDF", err, NotificationLevel.ERROR)

        self._worker_pool.submit(_work, on_success=_on_ok, on_error=_on_err)

    @Slot(str)
    def jumpToCalendarDate(self, date_iso: str) -> None:
        if date_iso.strip():
            self._calendar_vm.selectDate(date_iso.strip())
            self._calendar_vm.setViewMode("day")
        self._router.navigate("planner")
        self.jumpToCalendarRequested.emit(date_iso.strip())
