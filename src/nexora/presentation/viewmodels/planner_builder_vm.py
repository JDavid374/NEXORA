"""ViewModel de Fase 2: generador optimo de horarios HiGHS MILP, preferencias y Plan B adaptativo."""

from __future__ import annotations

import threading
from collections import defaultdict
from collections.abc import Callable
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from PySide6.QtCore import Property, QObject, Signal, Slot

from nexora.application.dto.schedule_dto import (
    GenerateSchedulesCommand,
    SaveAlternativeAsScheduleCommand,
    SavedScheduleResult,
)
from nexora.application.ports.unit_of_work import UnitOfWorkPort
from nexora.application.services.event_bus import DomainEvent, EventBus
from nexora.application.use_cases.planner.generate_schedules import GenerateSchedulesUseCase
from nexora.application.use_cases.planner.save_schedule_version import SaveScheduleVersionUseCase
from nexora.domain.entities.schedule import (
    CandidateGroup,
    ForbiddenTimeWindow,
    GroupOverride,
    InfeasibilitySuggestion,
    ScheduleAlternative,
    ScheduleGenerationResult,
    SchedulePreferences,
    ScheduleSolveOutcome,
    TeacherPreference,
    format_minutes_hhmm,
)
from nexora.domain.enums.domain_enums import (
    FeasibilityStatus,
    GroupCategory,
    NotificationLevel,
    ScheduleStatus,
    SolverTerminationStatus,
    TeacherPreferenceLevel,
)
from nexora.domain.rules.overlap_rules import DAY_NAMES_ES
from nexora.domain.rules.upc_grouping_rules import (
    UPC_DISCIPLINE_CODES,
    group_effective_discipline,
    group_matches_selected_disciplines,
)
from nexora.infrastructure.configuration.schema import NexoraConfig
from nexora.infrastructure.notifications.in_app_notifier import InAppNotifier
from nexora.infrastructure.pdf.reportlab_exporter import compute_dynamic_schedule_axes
from nexora.presentation.qt_event_bridge import QtEventBusBridge
from nexora.presentation.viewmodels.app_shell_vm import AppShellViewModel
from nexora.presentation.viewmodels.base_viewmodel import BaseViewModel, WorkerPool

_DAY_SHORT = {1: "Lun", 2: "Mar", 3: "Mié", 4: "Jue", 5: "Vie", 6: "Sáb", 7: "Dom"}
_COLOR_HEX = (
    "#2563EB",
    "#059669",
    "#7C3AED",
    "#D97706",
    "#E11D48",
    "#0891B2",
    "#16A34A",
    "#4F46E5",
    "#EA580C",
    "#475569",
)


def _parse_hhmm_to_hour(hhmm: str, fallback: int) -> int:
    try:
        return max(5, min(23, int(hhmm.split(":")[0])))
    except Exception:
        return fallback


class PlannerBuilderViewModel(BaseViewModel):
    """Expone configuracion de restricciones/preferencias, ejecucion HiGHS Top-K y Plan B a QML."""

    catalogChanged = Signal()
    preferencesChanged = Signal()
    resultsChanged = Signal()
    planBChanged = Signal()
    goToMyScheduleRequested = Signal()

    def __init__(
        self,
        generate_uc: GenerateSchedulesUseCase,
        save_uc: SaveScheduleVersionUseCase,
        uow_factory: Callable[[], UnitOfWorkPort],
        config: NexoraConfig,
        event_bus: EventBus | QtEventBusBridge,
        shell_vm: AppShellViewModel,
        notifier: InAppNotifier,
        worker_pool: WorkerPool,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(worker_pool=worker_pool, parent=parent)
        self._generate_uc = generate_uc
        self._save_uc = save_uc
        self._uow_factory = uow_factory
        self._config = config
        self._event_bus = event_bus
        self._shell_vm = shell_vm
        self._notifier = notifier

        self._active_period_id: int = -1
        self._active_period_code: str = ""
        self._subject_catalog: list[dict[str, Any]] = []
        self._groups_by_subject: dict[str, list[CandidateGroup]] = {}
        self._teachers_by_subject: dict[str, list[dict[str, Any]]] = {}
        self._disciplines_by_subject: dict[str, list[dict[str, Any]]] = {}
        self._selected_subjects: list[str] = []
        self._selected_disciplines: dict[str, list[str]] = {}
        self._subject_search: str = ""
        # Lista ordenada de docentes seleccionados por asignatura: [{id, nombre, nivel}]
        # Permite 1 preferido principal + 0..N docentes alternativos (HALLAZGO-05).
        self._teacher_prefs: dict[str, list[dict[str, str]]] = {}
        # Grupo preferido (prioridad blanda Nivel 1) por asignatura (Caso 4)
        self._preferred_group_by_subject: dict[str, int] = {}

        # Preferencias y restricciones inicializadas desde nexora_config.json
        self._soft_start_hour: int = _parse_hhmm_to_hour(config.planner.preferred_start, 6)
        self._soft_end_hour: int = _parse_hhmm_to_hour(config.planner.preferred_end, 20)
        self._hard_start_enabled: bool = False
        self._hard_start_hour: int = 6
        self._hard_end_enabled: bool = False
        self._hard_end_hour: int = 22
        self._forbidden_windows: list[dict[str, Any]] = []

        self._allow_saturdays: bool = bool(config.planner.allow_saturdays)
        self._avoid_saturdays_soft: bool = config.planner.avoid_saturdays_weight > 0
        self._exclude_regional: bool = bool(config.planner.exclude_regional_groups_by_default)
        self._exclude_admin: bool = bool(config.planner.exclude_admin_groups_by_default)
        self._campus_buffer_min: int = int(config.planner.campus_transition_buffer_minutes)
        self._min_gap_min: int = int(config.planner.min_gap_between_classes_minutes)
        self._upc_exclusive_day: bool = True
        self._prefer_compact: bool = bool(config.planner.prefer_compact_schedule)
        self._preferred_days: int = int(config.planner.preferred_attendance_days)
        self._max_alternatives: int = 5
        self._time_limit_seconds: float = 5.0

        # Plan B adaptativo: grupos fijados (matriculados) y sin cupo (descartados)
        self._locked_group_ids: list[int] = []
        self._excluded_group_ids: list[int] = []

        # Estado de ejecucion y resultados HiGHS (cacheado por periodo para no perderlo al cambiar)
        self._cancel_event: threading.Event | None = None
        self._last_result: ScheduleGenerationResult | None = None
        self._selected_alt_index: int = 0
        self._period_states: dict[int, dict[str, Any]] = {}
        self._is_generation_locked: bool = False
        self._generation_lock_message: str = ""

        self._event_bus.subscribe("planner.offer_imported", self._on_offer_event)
        self._event_bus.subscribe("planner.historical_matching_completed", self._on_offer_event)
        self._event_bus.subscribe("planner.historical_match_validated", self._on_offer_event)
        self._event_bus.subscribe("planner.reconciliation_resolved", self._on_offer_event)
        self._event_bus.subscribe("planner.schedule_updated", self._on_offer_event)
        self._event_bus.subscribe("planner.period_deleted", self._on_period_deleted)
        self.refreshCatalog()

    def _on_offer_event(self, _evt: DomainEvent) -> None:
        self.refreshCatalog()

    def _on_period_deleted(self, evt: DomainEvent) -> None:
        deleted_id = int(evt.payload.get("periodo_id", -1))
        self._period_states.pop(deleted_id, None)
        if self._active_period_id == deleted_id:
            self._active_period_id = -1
            self._active_period_code = ""
            self._selected_subjects = []
            self._preferred_group_by_subject = {}
            self._locked_group_ids = []
            self._excluded_group_ids = []
            self._last_result = None
            self._selected_alt_index = 0
            self.resultsChanged.emit()
        self.refreshCatalog()

    # --- Propiedades de catalogo y seleccion ---

    @Property(int, notify=catalogChanged)
    def activePeriodId(self) -> int:
        return self._active_period_id

    @Property(str, notify=catalogChanged)
    def activePeriodCode(self) -> str:
        return self._active_period_code

    @Property(bool, notify=catalogChanged)
    def isGenerationLocked(self) -> bool:
        return self._is_generation_locked

    @Property(str, notify=catalogChanged)
    def generationLockMessage(self) -> str:
        return self._generation_lock_message

    @Slot()
    def openMyScheduleTab(self) -> None:
        self.goToMyScheduleRequested.emit()

    @Property(str, notify=catalogChanged)
    def subjectSearch(self) -> str:
        return self._subject_search

    @Property(list, notify=catalogChanged)
    def availableSubjects(self) -> list[dict[str, Any]]:
        q = self._subject_search.strip().lower()
        selected_set = set(self._selected_subjects)
        out: list[dict[str, Any]] = []
        for s in self._subject_catalog:
            code = str(s["codigo"])
            name = str(s["nombre"])
            if q and q not in code.lower() and q not in name.lower():
                continue
            tp_list = self._teacher_prefs.get(code, [])
            primary_tp = next((p for p in tp_list if p["nivel"] == "preferido"), None)
            if primary_tp is None and tp_list:
                primary_tp = tp_list[0]
            out.append(
                {
                    "codigo": code,
                    "nombre": name,
                    "grupos_count": int(s["grupos_count"]),
                    "selected": code in selected_set,
                    "preferred_teacher": primary_tp["nombre"] if primary_tp else "",
                    "preferred_level": primary_tp["nivel"] if primary_tp else "indiferente",
                    "teachers": self._teachers_by_subject.get(code, []),
                }
            )
        return out

    def _teachers_for_subject_filtered(self, code: str) -> list[dict[str, Any]]:
        """Retorna docentes de una asignatura filtrados estrictamente por sus disciplinas elegidas."""
        has_discs = bool(self._disciplines_by_subject.get(code))
        chosen_discs = self._selected_disciplines.get(code, [])
        if has_discs and not chosen_discs:
            return []
        if not has_discs:
            return self._teachers_by_subject.get(code, [])

        tmap: dict[str, dict[str, Any]] = {}
        for g in self._groups_by_subject.get(code, []):
            if not group_matches_selected_disciplines(g, chosen_discs):
                continue
            for s in g.sesiones:
                for did, dname in zip(
                    s.docente_ids_oficiales, s.docentes_oficiales, strict=False
                ):
                    tmap.setdefault(
                        did,
                        {
                            "identificacion": did,
                            "nombre": dname,
                            "es_oficial": True,
                            "confianza": "oficial",
                        },
                    )
            if g.docente_inferido_id and g.docente_inferido_id not in tmap:
                tmap[g.docente_inferido_id] = {
                    "identificacion": g.docente_inferido_id,
                    "nombre": g.docente_inferido_nombre or g.docente_inferido_id,
                    "es_oficial": False,
                    "confianza": g.inferencia_confianza or "media",
                }
        return sorted(
            tmap.values(), key=lambda t: (0 if t["es_oficial"] else 1, str(t["nombre"]))
        )

    def _teachers_grouped_by_discipline(self, code: str) -> list[dict[str, Any]]:
        """Agrupa docentes por cada disciplina seleccionada para mostrarlos separados en QML."""
        chosen_discs = self._selected_disciplines.get(code, [])
        if not chosen_discs:
            return []

        groups_for_subj = self._groups_by_subject.get(code, [])
        grouped: list[dict[str, Any]] = []
        for disc_name in chosen_discs:
            tmap: dict[str, dict[str, Any]] = {}
            for g in groups_for_subj:
                if not group_matches_selected_disciplines(g, [disc_name]):
                    continue
                for s in g.sesiones:
                    for did, dname in zip(
                        s.docente_ids_oficiales, s.docentes_oficiales, strict=False
                    ):
                        tmap.setdefault(
                            did,
                            {
                                "identificacion": did,
                                "nombre": dname,
                                "es_oficial": True,
                                "confianza": "oficial",
                            },
                        )
                if g.docente_inferido_id and g.docente_inferido_id not in tmap:
                    tmap[g.docente_inferido_id] = {
                        "identificacion": g.docente_inferido_id,
                        "nombre": g.docente_inferido_nombre or g.docente_inferido_id,
                        "es_oficial": False,
                        "confianza": g.inferencia_confianza or "media",
                    }
            grouped.append(
                {
                    "discipline": disc_name,
                    "teachers": sorted(
                        tmap.values(),
                        key=lambda t: (0 if t["es_oficial"] else 1, str(t["nombre"])),
                    ),
                }
            )
        return grouped

    @staticmethod
    def _primary_teacher_for_group(g: CandidateGroup) -> tuple[str, str] | None:
        for s in g.sesiones:
            for did, dname in zip(s.docente_ids_oficiales, s.docentes_oficiales, strict=False):
                if did.strip():
                    return did.strip(), dname.strip() or did.strip()
        if g.docente_inferido_id:
            return (
                g.docente_inferido_id.strip(),
                (g.docente_inferido_nombre or g.docente_inferido_id).strip(),
            )
        return None

    def _groups_for_subject_filtered(self, code: str) -> list[dict[str, Any]]:
        has_discs = bool(self._disciplines_by_subject.get(code))
        chosen_discs = self._selected_disciplines.get(code, [])
        if has_discs and not chosen_discs:
            return []
        pref_gid = self._preferred_group_by_subject.get(code, -1)
        out: list[dict[str, Any]] = []
        for g in sorted(
            self._groups_by_subject.get(code, []), key=lambda item: item.codigo_canonico
        ):
            if not g.activo_en_ultima_oferta:
                continue
            if has_discs and not group_matches_selected_disciplines(g, chosen_discs):
                continue
            is_selected = g.grupo_id == pref_gid or g.grupo_id in self._locked_group_ids
            if not is_selected:
                if self._exclude_regional and g.categoria_grupo == GroupCategory.REGIONAL:
                    continue
                if self._exclude_admin and g.categoria_grupo == GroupCategory.ADMINISTRATIVO:
                    continue
            t_info = self._primary_teacher_for_group(g)
            ses_short = " · ".join(
                f"{_DAY_SHORT.get(s.dia_semana, str(s.dia_semana))} "
                f"{format_minutes_hhmm(s.hora_inicio_min)}–{format_minutes_hhmm(s.hora_fin_min)}"
                for s in g.sesiones
            )
            mode = (
                "fijado"
                if g.grupo_id in self._locked_group_ids
                else ("preferido" if g.grupo_id == pref_gid else "ninguno")
            )
            out.append(
                {
                    "grupo_id": g.grupo_id,
                    "codigo_canonico": g.codigo_canonico,
                    "docente_id": t_info[0] if t_info else "",
                    "docente_nombre": t_info[1] if t_info else "Sin docente",
                    "sesiones_corto": ses_short or "Sin horario fijo",
                    "mode": mode,
                    "is_preferred": mode == "preferido",
                    "is_locked": mode == "fijado",
                }
            )
        return out

    @Property(list, notify=catalogChanged)
    def selectedSubjectCards(self) -> list[dict[str, Any]]:
        by_code = {str(s["codigo"]): s for s in self._subject_catalog}
        out: list[dict[str, Any]] = []
        for code in self._selected_subjects:
            s = by_code.get(code)
            if s is None:
                continue
            tp_list = self._teacher_prefs.get(code, [])
            primary_tp = next((p for p in tp_list if p["nivel"] == "preferido"), None)
            if primary_tp is None and tp_list:
                primary_tp = tp_list[0]
            alt_ids = [p["id"] for p in tp_list if p["nivel"] == "alternativo"]
            level_by_tid = {p["id"]: p["nivel"] for p in tp_list}
            chosen_discs = set(self._selected_disciplines.get(code, []))
            raw_discs = self._disciplines_by_subject.get(code, [])
            discs_ui = [
                {
                    "name": d["name"],
                    "is_official": bool(d["is_official"]),
                    "selected": d["name"] in chosen_discs,
                }
                for d in raw_discs
            ]
            has_discs = len(discs_ui) > 0
            filtered_teachers = self._teachers_for_subject_filtered(code)
            filtered_groups = self._groups_for_subject_filtered(code)
            pref_gid = self._preferred_group_by_subject.get(code, -1)
            locked_gid = next(
                (int(g["grupo_id"]) for g in filtered_groups if g["is_locked"]),
                -1,
            )
            selected_gid = locked_gid if locked_gid > 0 else pref_gid
            selected_g_code = next(
                (str(g["codigo_canonico"]) for g in filtered_groups if int(g["grupo_id"]) == selected_gid),
                "",
            )
            out.append(
                {
                    "codigo": code,
                    "nombre": str(s["nombre"]),
                    "grupos_count": int(s["grupos_count"]),
                    "preferred_teacher_id": primary_tp["id"] if primary_tp else "",
                    "preferred_teacher_name": primary_tp["nombre"] if primary_tp else "Indiferente",
                    "preferred_level": primary_tp["nivel"] if primary_tp else "indiferente",
                    "alternative_teacher_ids": alt_ids,
                    "selected_teacher_levels": level_by_tid,
                    "teachers": filtered_teachers,
                    "teachers_by_discipline": self._teachers_grouped_by_discipline(code),
                    "disciplines": discs_ui,
                    "has_disciplines": has_discs,
                    "needs_discipline_selection": has_discs and len(chosen_discs) == 0,
                    "groups": filtered_groups,
                    "selected_group_id": selected_gid,
                    "selected_group_code": selected_g_code,
                    "selected_group_mode": (
                        "fijado"
                        if locked_gid > 0
                        else ("preferido" if pref_gid > 0 else "ninguno")
                    ),
                }
            )
        return out

    @Property(int, notify=catalogChanged)
    def selectedSubjectsCount(self) -> int:
        return len(self._selected_subjects)

    # --- Propiedades de preferencias duras vs blandas ---

    @Property(int, notify=preferencesChanged)
    def softStartHour(self) -> int:
        return self._soft_start_hour

    @Property(int, notify=preferencesChanged)
    def softEndHour(self) -> int:
        return self._soft_end_hour

    @Property(bool, notify=preferencesChanged)
    def hardStartEnabled(self) -> bool:
        return self._hard_start_enabled

    @Property(int, notify=preferencesChanged)
    def hardStartHour(self) -> int:
        return self._hard_start_hour

    @Property(bool, notify=preferencesChanged)
    def hardEndEnabled(self) -> bool:
        return self._hard_end_enabled

    @Property(int, notify=preferencesChanged)
    def hardEndHour(self) -> int:
        return self._hard_end_hour

    @Property(bool, notify=preferencesChanged)
    def noSixAmActive(self) -> bool:
        return any(
            w["dia_semana"] == 0 and w["start_hour"] == 6 and w["end_hour"] == 8
            for w in self._forbidden_windows
        )

    @Property(bool, notify=preferencesChanged)
    def noLunchActive(self) -> bool:
        return any(
            w["dia_semana"] == 0 and w["start_hour"] == 12 and w["end_hour"] == 14
            for w in self._forbidden_windows
        )

    @Property(list, notify=preferencesChanged)
    def forbiddenWindows(self) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for idx, w in enumerate(self._forbidden_windows):
            day_i = int(w["dia_semana"])
            day_lbl = "Todos los días" if day_i == 0 else DAY_NAMES_ES.get(day_i, f"Día {day_i}")
            out.append(
                {
                    "index": idx,
                    "dia_semana": day_i,
                    "dia_label": day_lbl,
                    "start_hour": int(w["start_hour"]),
                    "end_hour": int(w["end_hour"]),
                    "rango_texto": f"{int(w['start_hour']):02d}:00–{int(w['end_hour']):02d}:00",
                    "etiqueta": str(w.get("etiqueta", "")),
                }
            )
        return out

    @Property(bool, notify=preferencesChanged)
    def allowSaturdays(self) -> bool:
        return self._allow_saturdays

    @Property(bool, notify=preferencesChanged)
    def avoidSaturdaysSoft(self) -> bool:
        return self._avoid_saturdays_soft

    @Property(bool, notify=preferencesChanged)
    def excludeRegional(self) -> bool:
        return self._exclude_regional

    @Property(bool, notify=preferencesChanged)
    def excludeAdmin(self) -> bool:
        return self._exclude_admin

    @Property(int, notify=preferencesChanged)
    def campusBufferMinutes(self) -> int:
        return self._campus_buffer_min

    @Property(int, notify=preferencesChanged)
    def minGapMinutes(self) -> int:
        return self._min_gap_min

    @Property(bool, notify=preferencesChanged)
    def upcExclusiveDay(self) -> bool:
        return self._upc_exclusive_day

    @Property(bool, notify=preferencesChanged)
    def preferCompact(self) -> bool:
        return self._prefer_compact

    @Property(int, notify=preferencesChanged)
    def preferredAttendanceDays(self) -> int:
        return self._preferred_days

    @Property(int, notify=preferencesChanged)
    def maxAlternatives(self) -> int:
        return self._max_alternatives

    @Property(float, notify=preferencesChanged)
    def timeLimitSeconds(self) -> float:
        return self._time_limit_seconds

    # --- Propiedades Plan B adaptativo ---

    @Property(int, notify=planBChanged)
    def lockedCount(self) -> int:
        return len(self._locked_group_ids)

    @Property(int, notify=planBChanged)
    def excludedCount(self) -> int:
        return len(self._excluded_group_ids)

    @Property(bool, notify=planBChanged)
    def hasPlanBConstraints(self) -> bool:
        return bool(self._locked_group_ids or self._excluded_group_ids)

    # --- Propiedades de resultado HiGHS (`ScheduleSolveOutcome`) ---

    @Property(bool, notify=resultsChanged)
    def hasResult(self) -> bool:
        return self._last_result is not None

    @Property(str, notify=resultsChanged)
    def outcomeLabel(self) -> str:
        return self._last_result.outcome.ui_status_label if self._last_result else ""

    @Property(str, notify=resultsChanged)
    def outcomeDetail(self) -> str:
        return self._last_result.outcome.ui_detail_message if self._last_result else ""

    @Property(str, notify=resultsChanged)
    def outcomeTermination(self) -> str:
        return (
            self._last_result.outcome.termination_status.value if self._last_result else ""
        )

    @Property(str, notify=resultsChanged)
    def outcomeFeasibility(self) -> str:
        return (
            self._last_result.outcome.feasibility_status.value if self._last_result else ""
        )

    @Property(bool, notify=resultsChanged)
    def outcomeIsOptimal(self) -> bool:
        return bool(self._last_result.outcome.is_proven_optimal) if self._last_result else False

    @Property(str, notify=resultsChanged)
    def solveTimeText(self) -> str:
        if not self._last_result:
            return ""
        return f"{self._last_result.total_solve_time_ms:.0f} ms"

    @Property(list, notify=resultsChanged)
    def diagnostics(self) -> list[str]:
        return list(self._last_result.diagnostico_conflictos) if self._last_result else []

    @Property(list, notify=resultsChanged)
    def diagnosticActions(self) -> list[dict[str, Any]]:
        if not self._last_result or not self._last_result.sugerencias_correccion:
            return []
        return [
            {
                "index": idx,
                "codigo_accion": s.codigo_accion,
                "mensaje_problema": s.mensaje_problema,
                "sugerencia_texto": s.sugerencia_texto,
            }
            for idx, s in enumerate(self._last_result.sugerencias_correccion)
        ]

    @Property(list, notify=resultsChanged)
    def selectedAlternativeActions(self) -> list[dict[str, Any]]:
        alt = self._current_alternative()
        if alt is None or not alt.sugerencias_accion:
            return []
        return [
            {
                "index": idx,
                "codigo_accion": s.codigo_accion,
                "mensaje_problema": s.mensaje_problema,
                "sugerencia_texto": s.sugerencia_texto,
            }
            for idx, s in enumerate(alt.sugerencias_accion)
        ]

    @Property(int, notify=resultsChanged)
    def selectedAlternativeIndex(self) -> int:
        return self._selected_alt_index

    def _serialize_group(self, g: CandidateGroup) -> dict[str, Any]:
        ses_lines: list[str] = []
        for s in g.sesiones:
            day_lbl = _DAY_SHORT.get(s.dia_semana, str(s.dia_semana))
            rng = f"{format_minutes_hhmm(s.hora_inicio_min)}–{format_minutes_hhmm(s.hora_fin_min)}"
            ubi = (
                s.ubicacion_canonica
                if not s.es_nref
                else (
                    f"{g.ubicacion_inferida_nombre} (Inf.)"
                    if g.ubicacion_inferida_nombre
                    else "NREF"
                )
            )
            ses_lines.append(f"{day_lbl} {rng} · {ubi}")

        official_docs: list[str] = []
        for s in g.sesiones:
            for d in s.docentes_oficiales:
                if d not in official_docs:
                    official_docs.append(d)

        if official_docs:
            doc_display = " / ".join(official_docs)
            es_inf = False
        elif g.docente_inferido_nombre:
            tag = "Validado" if g.inferencia_estado == "confirmada" else "Inf. histórica"
            doc_display = f"{g.docente_inferido_nombre} ({tag})"
            es_inf = True
        else:
            doc_display = "NDOC (sin docente)"
            es_inf = False

        eff_disc, eff_disc_official = group_effective_discipline(g)
        disc_txt = (
            f"{eff_disc}" + ("" if eff_disc_official else " (Inf.)")
            if eff_disc
            else ""
        )
        return {
            "grupo_id": g.grupo_id,
            "asignatura_codigo": g.asignatura_codigo,
            "asignatura_nombre": g.asignatura_nombre,
            "codigo_canonico": g.codigo_canonico,
            "categoria_grupo": g.categoria_grupo.value,
            "disciplina_detectada": disc_txt,
            "docente_display": doc_display,
            "es_docente_inferido": es_inf,
            "sesiones_resumen": "  |  ".join(ses_lines),
            "is_locked": g.grupo_id in self._locked_group_ids,
            "is_excluded": g.grupo_id in self._excluded_group_ids,
        }

    @Property(list, notify=resultsChanged)
    def alternatives(self) -> list[dict[str, Any]]:
        if not self._last_result:
            return []
        out: list[dict[str, Any]] = []
        for alt in self._last_result.alternativas:
            gap_txt = (
                f"{alt.outcome.mip_relative_gap * 100:.1f}%"
                if alt.outcome.mip_relative_gap is not None
                else "N/A"
            )
            out.append(
                {
                    "rank": alt.rank,
                    "puntaje": alt.puntaje_compatibilidad,
                    "es_parcial": alt.es_parcial,
                    "status_label": alt.outcome.ui_status_label,
                    "termination_status": alt.outcome.termination_status.value,
                    "feasibility_status": alt.outcome.feasibility_status.value,
                    "is_proven_optimal": alt.outcome.is_proven_optimal,
                    "gap_text": gap_txt,
                    "resumen": alt.resumen_explicable,
                    "sacrificios": list(alt.sacrificios),
                    "asignaturas_no_ubicadas": list(alt.asignaturas_no_ubicadas),
                    "dias_asistencia": int(alt.metricas.get("dias_asistencia", 0)),
                    "horas_hueco": float(alt.metricas.get("horas_hueco", 0.0)),
                    "tiene_sabado": bool(alt.metricas.get("tiene_sabado", False)),
                    "upc_mismo_dia": bool(alt.metricas.get("upc08_upc09_mismo_dia", False)),
                    "grupos": [self._serialize_group(g) for g in alt.grupos],
                }
            )
        return out

    @Property(list, notify=resultsChanged)
    def selectedAlternativeGroups(self) -> list[dict[str, Any]]:
        alt = self._current_alternative()
        if alt is None:
            return []
        return [self._serialize_group(g) for g in alt.grupos]

    @Property(dict, notify=resultsChanged)
    def selectedAlternativePreviewGrid(self) -> dict[str, Any]:
        """Estructura de grilla semanal proporcional para previsualizar en QML la alternativa seleccionada."""
        alt = self._current_alternative()
        if alt is None:
            return {
                "days": [],
                "slots": [],
                "rows": [],
                "day_columns": [],
                "grid_start_min": 360,
                "grid_end_min": 1080,
                "slot_minutes": 120,
            }

        all_ses = [s for g in alt.grupos for s in g.sesiones]
        days, slots = compute_dynamic_schedule_axes(all_ses)
        grid_start_min = slots[0][0] if slots else 360
        grid_end_min = slots[-1][1] if slots else 1080
        subject_colors = {
            code: _COLOR_HEX[idx % len(_COLOR_HEX)]
            for idx, code in enumerate(sorted({g.asignatura_codigo for g in alt.grupos}))
        }

        day_columns: list[dict[str, Any]] = []
        for d in days:
            blocks: list[dict[str, Any]] = []
            for g in alt.grupos:
                for s in g.sesiones:
                    if s.dia_semana == d:
                        blocks.append(
                            {
                                "asignatura_codigo": g.asignatura_codigo,
                                "grupo": g.codigo_canonico,
                                "hora_inicio_min": s.hora_inicio_min,
                                "hora_fin_min": s.hora_fin_min,
                                "hora_exacta": (
                                    f"{format_minutes_hhmm(s.hora_inicio_min)}–"
                                    f"{format_minutes_hhmm(s.hora_fin_min)}"
                                ),
                                "ubicacion": s.ubicacion_canonica,
                                "color": subject_colors[g.asignatura_codigo],
                                "top_ratio": round((s.hora_inicio_min - grid_start_min) / 120.0, 4),
                                "span_ratio": round(
                                    max(30, s.hora_fin_min - s.hora_inicio_min) / 120.0, 4
                                ),
                            }
                        )
            blocks.sort(key=lambda b: (int(b["hora_inicio_min"]), str(b["asignatura_codigo"])))
            day_columns.append(
                {
                    "day": d,
                    "label": DAY_NAMES_ES.get(d, str(d)),
                    "blocks": blocks,
                }
            )

        rows: list[dict[str, Any]] = []
        for slot_start, slot_end in slots:
            cells: list[list[dict[str, Any]]] = []
            for d in days:
                entries: list[dict[str, Any]] = []
                for g in alt.grupos:
                    for s in g.sesiones:
                        if s.dia_semana == d and s.hora_inicio_min < slot_end and slot_start < s.hora_fin_min:
                            entries.append(
                                {
                                    "asignatura_codigo": g.asignatura_codigo,
                                    "grupo": g.codigo_canonico,
                                    "hora_exacta": (
                                        f"{format_minutes_hhmm(s.hora_inicio_min)}–"
                                        f"{format_minutes_hhmm(s.hora_fin_min)}"
                                    ),
                                    "ubicacion": s.ubicacion_canonica,
                                    "color": subject_colors[g.asignatura_codigo],
                                }
                            )
                entries.sort(key=lambda x: str(x["hora_exacta"]))
                cells.append(entries)
            rows.append(
                {
                    "slot_label": f"{format_minutes_hhmm(slot_start)}–{format_minutes_hhmm(slot_end)}",
                    "cells": cells,
                }
            )

        return {
            "days": [{"day": d, "label": DAY_NAMES_ES.get(d, str(d))} for d in days],
            "rows": rows,
            "day_columns": day_columns,
            "grid_start_min": grid_start_min,
            "grid_end_min": grid_end_min,
            "slot_minutes": 120,
        }

    def _current_alternative(self) -> ScheduleAlternative | None:
        if not self._last_result or not self._last_result.alternativas:
            return None
        idx = max(0, min(self._selected_alt_index, len(self._last_result.alternativas) - 1))
        return self._last_result.alternativas[idx]

    # --- Acciones / Slots ---

    @Slot()
    def refreshCatalog(self) -> None:
        self._load_period_catalog(self._active_period_id)

    def _save_current_period_state(self) -> None:
        if self._active_period_id < 0:
            return
        self._period_states[self._active_period_id] = {
            "selected_subjects": list(self._selected_subjects),
            "selected_disciplines": {k: list(v) for k, v in self._selected_disciplines.items()},
            "teacher_prefs": {
                k: [dict(item) for item in v] for k, v in self._teacher_prefs.items()
            },
            "preferred_group_by_subject": dict(self._preferred_group_by_subject),
            "locked_group_ids": list(self._locked_group_ids),
            "excluded_group_ids": list(self._excluded_group_ids),
            "last_result": self._last_result,
            "selected_alt_index": self._selected_alt_index,
        }

    def _serialize_outcome(self, out: ScheduleSolveOutcome) -> dict[str, Any]:
        return {
            "termination_status": out.termination_status.value,
            "has_incumbent_solution": out.has_incumbent_solution,
            "feasibility_status": out.feasibility_status.value,
            "is_proven_optimal": out.is_proven_optimal,
            "mip_relative_gap": out.mip_relative_gap,
            "solve_time_ms": out.solve_time_ms,
            "ui_status_label": out.ui_status_label,
            "ui_detail_message": out.ui_detail_message,
        }

    def _deserialize_outcome(self, raw: dict[str, Any]) -> ScheduleSolveOutcome:
        return ScheduleSolveOutcome(
            termination_status=SolverTerminationStatus(str(raw["termination_status"])),
            has_incumbent_solution=bool(raw.get("has_incumbent_solution", False)),
            feasibility_status=FeasibilityStatus(str(raw["feasibility_status"])),
            is_proven_optimal=bool(raw.get("is_proven_optimal", False)),
            mip_relative_gap=(
                float(raw["mip_relative_gap"])
                if raw.get("mip_relative_gap") is not None
                else None
            ),
            solve_time_ms=float(raw.get("solve_time_ms", 0.0)),
            ui_status_label=str(raw.get("ui_status_label", "")),
            ui_detail_message=str(raw.get("ui_detail_message", "")),
        )

    def _serialize_suggestions(
        self, suggs: list[InfeasibilitySuggestion]
    ) -> list[dict[str, Any]]:
        return [
            {
                "codigo_accion": s.codigo_accion,
                "mensaje_problema": s.mensaje_problema,
                "sugerencia_texto": s.sugerencia_texto,
                "parametros": dict(s.parametros),
            }
            for s in suggs
        ]

    def _deserialize_suggestions(
        self, raw_list: Any
    ) -> list[InfeasibilitySuggestion]:
        if not isinstance(raw_list, list):
            return []
        out: list[InfeasibilitySuggestion] = []
        for item in raw_list:
            if not isinstance(item, dict):
                continue
            params = item.get("parametros")
            out.append(
                InfeasibilitySuggestion(
                    codigo_accion=str(item.get("codigo_accion", "")),
                    mensaje_problema=str(item.get("mensaje_problema", "")),
                    sugerencia_texto=str(item.get("sugerencia_texto", "")),
                    parametros=dict(params) if isinstance(params, dict) else {},
                )
            )
        return out

    def _persist_generation_draft(self) -> None:
        """Persiste en SQLite la configuracion y los resultados de generacion del periodo activo (Caso 5)."""
        if self._active_period_id <= 0:
            return
        self._save_current_period_state()
        result_payload: dict[str, Any] | None = None
        if self._last_result is not None:
            result_payload = {
                "outcome": self._serialize_outcome(self._last_result.outcome),
                "diagnostico_conflictos": list(self._last_result.diagnostico_conflictos),
                "sugerencias_correccion": self._serialize_suggestions(
                    self._last_result.sugerencias_correccion
                ),
                "total_solve_time_ms": self._last_result.total_solve_time_ms,
                "alternativas": [
                    {
                        "rank": alt.rank,
                        "group_ids": [g.grupo_id for g in alt.grupos],
                        "outcome": self._serialize_outcome(alt.outcome),
                        "puntaje_compatibilidad": alt.puntaje_compatibilidad,
                        "es_parcial": alt.es_parcial,
                        "asignaturas_no_ubicadas": list(alt.asignaturas_no_ubicadas),
                        "sacrificios": list(alt.sacrificios),
                        "resumen_explicable": alt.resumen_explicable,
                        "metricas": dict(alt.metricas),
                        "sugerencias_accion": self._serialize_suggestions(alt.sugerencias_accion),
                    }
                    for alt in self._last_result.alternativas
                ],
            }

        payload: dict[str, Any] = {
            "selected_subjects": list(self._selected_subjects),
            "selected_disciplines": {k: list(v) for k, v in self._selected_disciplines.items()},
            "teacher_prefs": {
                k: [dict(item) for item in v] for k, v in self._teacher_prefs.items()
            },
            "preferred_group_by_subject": dict(self._preferred_group_by_subject),
            "locked_group_ids": list(self._locked_group_ids),
            "excluded_group_ids": list(self._excluded_group_ids),
            "selected_alt_index": self._selected_alt_index,
            "preferences": {
                "soft_start_hour": self._soft_start_hour,
                "soft_end_hour": self._soft_end_hour,
                "hard_start_enabled": self._hard_start_enabled,
                "hard_start_hour": self._hard_start_hour,
                "hard_end_enabled": self._hard_end_enabled,
                "hard_end_hour": self._hard_end_hour,
                "forbidden_windows": [dict(w) for w in self._forbidden_windows],
                "allow_saturdays": self._allow_saturdays,
                "avoid_saturdays_soft": self._avoid_saturdays_soft,
                "exclude_regional": self._exclude_regional,
                "exclude_admin": self._exclude_admin,
                "campus_buffer_min": self._campus_buffer_min,
                "min_gap_min": self._min_gap_min,
                "upc_exclusive_day": self._upc_exclusive_day,
                "prefer_compact": self._prefer_compact,
                "preferred_days": self._preferred_days,
                "max_alternatives": self._max_alternatives,
                "time_limit_seconds": self._time_limit_seconds,
            },
            "last_result": result_payload,
        }
        try:
            with self._uow_factory() as uow:
                uow.schedule_repo.save_generation_draft(self._active_period_id, payload)
                uow.commit()
        except Exception:
            pass

    def _restore_generation_draft_from_db(
        self,
        periodo_id: int,
        groups: list[CandidateGroup],
        valid_subject_codes: set[str],
    ) -> bool:
        """Restaura desde SQLite la ultima generacion guardada del periodo al iniciar/cambiar periodo."""
        try:
            with self._uow_factory() as uow:
                raw = uow.schedule_repo.load_generation_draft(periodo_id)
        except Exception:
            return False
        if not raw:
            return False

        by_gid = {g.grupo_id: g for g in groups}
        raw_subjs = raw.get("selected_subjects")
        if isinstance(raw_subjs, list):
            self._selected_subjects = [
                str(c).strip().upper()
                for c in raw_subjs
                if str(c).strip().upper() in valid_subject_codes
            ]
        raw_discs = raw.get("selected_disciplines")
        if isinstance(raw_discs, dict):
            self._selected_disciplines = {
                str(k).upper(): [str(v) for v in vals]
                for k, vals in raw_discs.items()
                if isinstance(vals, list) and str(k).upper() in valid_subject_codes
            }
        raw_tprefs = raw.get("teacher_prefs")
        if isinstance(raw_tprefs, dict):
            self._teacher_prefs = {
                str(k).upper(): [
                    {
                        "id": str(item.get("id", "")),
                        "nombre": str(item.get("nombre", "")),
                        "nivel": str(item.get("nivel", "preferido")),
                    }
                    for item in vals
                    if isinstance(item, dict)
                ]
                for k, vals in raw_tprefs.items()
                if isinstance(vals, list) and str(k).upper() in valid_subject_codes
            }
        raw_pgroups = raw.get("preferred_group_by_subject")
        if isinstance(raw_pgroups, dict):
            self._preferred_group_by_subject = {
                str(k).upper(): int(v)
                for k, v in raw_pgroups.items()
                if int(v) in by_gid and str(k).upper() in valid_subject_codes
            }
        raw_locked = raw.get("locked_group_ids")
        if isinstance(raw_locked, list):
            self._locked_group_ids = [int(g) for g in raw_locked if int(g) in by_gid]
        raw_excl = raw.get("excluded_group_ids")
        if isinstance(raw_excl, list):
            self._excluded_group_ids = [int(g) for g in raw_excl if int(g) in by_gid]

        prefs_d = raw.get("preferences")
        if isinstance(prefs_d, dict):
            self._soft_start_hour = int(prefs_d.get("soft_start_hour", self._soft_start_hour))
            self._soft_end_hour = int(prefs_d.get("soft_end_hour", self._soft_end_hour))
            self._hard_start_enabled = bool(
                prefs_d.get("hard_start_enabled", self._hard_start_enabled)
            )
            self._hard_start_hour = int(prefs_d.get("hard_start_hour", self._hard_start_hour))
            self._hard_end_enabled = bool(prefs_d.get("hard_end_enabled", self._hard_end_enabled))
            self._hard_end_hour = int(prefs_d.get("hard_end_hour", self._hard_end_hour))
            raw_fw = prefs_d.get("forbidden_windows")
            if isinstance(raw_fw, list):
                self._forbidden_windows = [dict(w) for w in raw_fw if isinstance(w, dict)]
            self._allow_saturdays = bool(prefs_d.get("allow_saturdays", self._allow_saturdays))
            self._avoid_saturdays_soft = bool(
                prefs_d.get("avoid_saturdays_soft", self._avoid_saturdays_soft)
            )
            self._exclude_regional = bool(prefs_d.get("exclude_regional", self._exclude_regional))
            self._exclude_admin = bool(prefs_d.get("exclude_admin", self._exclude_admin))
            self._campus_buffer_min = int(
                prefs_d.get("campus_buffer_min", self._campus_buffer_min)
            )
            self._min_gap_min = int(prefs_d.get("min_gap_min", self._min_gap_min))
            self._upc_exclusive_day = bool(
                prefs_d.get("upc_exclusive_day", self._upc_exclusive_day)
            )
            self._prefer_compact = bool(prefs_d.get("prefer_compact", self._prefer_compact))
            self._preferred_days = int(prefs_d.get("preferred_days", self._preferred_days))
            self._max_alternatives = int(prefs_d.get("max_alternatives", self._max_alternatives))
            self._time_limit_seconds = float(
                prefs_d.get("time_limit_seconds", self._time_limit_seconds)
            )

        raw_res = raw.get("last_result")
        self._last_result = None
        self._selected_alt_index = 0
        if isinstance(raw_res, dict) and isinstance(raw_res.get("outcome"), dict):
            try:
                alts: list[ScheduleAlternative] = []
                for alt_d in raw_res.get("alternativas") or []:
                    if not isinstance(alt_d, dict):
                        continue
                    gids = [int(gid) for gid in (alt_d.get("group_ids") or [])]
                    if not gids or any(gid not in by_gid for gid in gids):
                        continue
                    alts.append(
                        ScheduleAlternative(
                            rank=int(alt_d.get("rank", len(alts) + 1)),
                            grupos=[by_gid[gid] for gid in gids],
                            outcome=self._deserialize_outcome(alt_d["outcome"]),
                            puntaje_compatibilidad=float(alt_d.get("puntaje_compatibilidad", 0.0)),
                            es_parcial=bool(alt_d.get("es_parcial", False)),
                            asignaturas_no_ubicadas=[
                                str(x) for x in (alt_d.get("asignaturas_no_ubicadas") or [])
                            ],
                            sacrificios=[str(x) for x in (alt_d.get("sacrificios") or [])],
                            resumen_explicable=str(alt_d.get("resumen_explicable", "")),
                            metricas=dict(alt_d.get("metricas") or {}),
                            sugerencias_accion=self._deserialize_suggestions(
                                alt_d.get("sugerencias_accion")
                            ),
                        )
                    )
                self._last_result = ScheduleGenerationResult(
                    outcome=self._deserialize_outcome(raw_res["outcome"]),
                    alternativas=alts,
                    diagnostico_conflictos=[
                        str(x) for x in (raw_res.get("diagnostico_conflictos") or [])
                    ],
                    sugerencias_correccion=self._deserialize_suggestions(
                        raw_res.get("sugerencias_correccion")
                    ),
                    total_solve_time_ms=float(raw_res.get("total_solve_time_ms", 0.0)),
                )
                saved_idx = int(raw.get("selected_alt_index", 0))
                self._selected_alt_index = (
                    max(0, min(saved_idx, len(alts) - 1)) if alts else 0
                )
            except Exception:
                self._last_result = None
                self._selected_alt_index = 0
        return True

    @Slot(int)
    def setActivePeriod(self, periodo_id: int) -> None:
        if periodo_id == self._active_period_id and self._subject_catalog:
            return
        self._save_current_period_state()
        saved = self._period_states.get(periodo_id)
        if saved is not None:
            self._selected_subjects = list(saved["selected_subjects"])
            self._selected_disciplines = {
                k: list(v) for k, v in saved["selected_disciplines"].items()
            }
            self._teacher_prefs = {
                k: [dict(item) for item in v] for k, v in saved["teacher_prefs"].items()
            }
            self._preferred_group_by_subject = dict(saved.get("preferred_group_by_subject", {}))
            self._locked_group_ids = list(saved["locked_group_ids"])
            self._excluded_group_ids = list(saved["excluded_group_ids"])
            self._last_result = saved["last_result"]
            self._selected_alt_index = int(saved["selected_alt_index"])
        else:
            self._selected_subjects = []
            self._selected_disciplines = {}
            self._teacher_prefs = {}
            self._preferred_group_by_subject = {}
            self._locked_group_ids = []
            self._excluded_group_ids = []
            self._last_result = None
            self._selected_alt_index = 0
        self._load_period_catalog(periodo_id)
        self.planBChanged.emit()
        self.resultsChanged.emit()

    @Slot()
    def clearResults(self) -> None:
        """Reinicia unicamente los resultados generados actuales para empezar una nueva corrida limpia."""
        self._last_result = None
        self._selected_alt_index = 0
        self._persist_generation_draft()
        self.resultsChanged.emit()

    def _load_period_catalog(self, preferred_period_id: int) -> None:
        with self._uow_factory() as uow:
            ac_repo = uow.academic_repo
            sc_repo = uow.schedule_repo
            periods = ac_repo.list_periods()
            if not periods:
                self._active_period_id = -1
                self._active_period_code = ""
                self._subject_catalog = []
                self._teachers_by_subject = {}
                self.catalogChanged.emit()
                return

            chosen = next((p for p in periods if int(p["id"]) == preferred_period_id), None)
            if chosen is None:
                chosen = next((p for p in periods if p["es_objetivo"]), periods[0])

            self._active_period_id = int(chosen["id"])
            self._active_period_code = str(chosen["codigo"])
            groups = sc_repo.load_candidate_groups(self._active_period_id)

            # Evaluar bloqueo de generacion si existe horario MATRICULADO vigente (hasta fin de semestre)
            self._is_generation_locked = False
            self._generation_lock_message = ""
            enrolled_sched = next(
                (
                    s
                    for s in sc_repo.list_schedules(self._active_period_id)
                    if s.tipo_estado == ScheduleStatus.MATRICULADO
                ),
                None,
            )
            if enrolled_sched is not None and enrolled_sched.version_activa_id is not None:
                ver_enr = sc_repo.get_version_detailed(enrolled_sched.version_activa_id)
                end_dates = [
                    ses.fecha_fin
                    for g in (ver_enr.grupos if ver_enr is not None else ())
                    for ses in g.sesiones
                    if ses.fecha_fin is not None
                ]
                max_end = max(end_dates) if end_dates else None
                today_local = datetime.now(ZoneInfo(self._config.locale.timezone)).date()
                if max_end is None or today_local <= max_end:
                    self._is_generation_locked = True
                    if max_end is not None:
                        self._generation_lock_message = (
                            f"Ya tienes un horario matriculado vigente hasta el "
                            f"{max_end.strftime('%d/%m/%Y')}. La generación de horarios "
                            f"permanecerá bloqueada hasta que finalice el semestre. "
                            f"Si deseas modificar tu horario matriculado, puedes hacerlo desde "
                            f"la pestaña «Mi horario»."
                        )
                    else:
                        self._generation_lock_message = (
                            "Ya tienes un horario matriculado activo en este periodo. "
                            "Si deseas modificarlo, puedes hacerlo desde la pestaña «Mi horario»."
                        )

            by_subj: dict[str, dict[str, Any]] = {}
            groups_map: dict[str, list[CandidateGroup]] = defaultdict(list)
            teachers_map: dict[str, dict[str, dict[str, Any]]] = defaultdict(dict)
            discs_map: dict[str, dict[str, dict[str, Any]]] = defaultdict(dict)
            for g in groups:
                code = g.asignatura_codigo
                groups_map[code].append(g)
                if code not in by_subj:
                    by_subj[code] = {
                        "codigo": code,
                        "nombre": g.asignatura_nombre,
                        "grupos_count": 0,
                    }
                by_subj[code]["grupos_count"] += 1

                if g.disciplina_detectada and g.disciplina_detectada.strip():
                    dname = g.disciplina_detectada.strip()
                    discs_map[code][dname.upper()] = {"name": dname, "is_official": True}
                if g.disciplina_inferida and g.disciplina_inferida.strip():
                    dname_inf = g.disciplina_inferida.strip()
                    discs_map[code].setdefault(
                        dname_inf.upper(), {"name": dname_inf, "is_official": False}
                    )

                for s in g.sesiones:
                    for did, dname in zip(
                        s.docente_ids_oficiales, s.docentes_oficiales, strict=False
                    ):
                        teachers_map[code].setdefault(
                            did,
                            {
                                "identificacion": did,
                                "nombre": dname,
                                "es_oficial": True,
                                "confianza": "oficial",
                            },
                        )
                if g.docente_inferido_id and g.docente_inferido_id not in teachers_map[code]:
                    teachers_map[code][g.docente_inferido_id] = {
                        "identificacion": g.docente_inferido_id,
                        "nombre": g.docente_inferido_nombre or g.docente_inferido_id,
                        "es_oficial": False,
                        "confianza": g.inferencia_confianza or "media",
                    }

            self._subject_catalog = [by_subj[k] for k in sorted(by_subj)]
            self._groups_by_subject = dict(groups_map)
            self._teachers_by_subject = {
                code: sorted(
                    tmap.values(), key=lambda t: (0 if t["es_oficial"] else 1, str(t["nombre"]))
                )
                for code, tmap in teachers_map.items()
            }
            self._disciplines_by_subject = {
                code: sorted(
                    dmap.values(), key=lambda d: (0 if d["is_official"] else 1, str(d["name"]))
                )
                for code, dmap in discs_map.items()
            }

            # Restaurar estado persistido desde SQLite la primera vez que se carga el periodo (Caso 5)
            valid_subj_codes = {str(s["codigo"]).upper() for s in self._subject_catalog}
            restored_from_db = False
            if self._active_period_id not in self._period_states:
                restored_from_db = self._restore_generation_draft_from_db(
                    self._active_period_id,
                    groups,
                    valid_subj_codes,
                )
                self._save_current_period_state()

            # Depurar preferencias de docente y grupo obsoletas si una inferencia fue rechazada o cambiada
            valid_gids_all = {g.grupo_id for g in groups}
            for code in list(self._preferred_group_by_subject):
                if self._preferred_group_by_subject[code] not in valid_gids_all:
                    self._preferred_group_by_subject.pop(code, None)

            for code in list(self._teacher_prefs):
                valid_tids = {
                    str(t["identificacion"]) for t in self._teachers_by_subject.get(code, [])
                }
                kept = [
                    tp
                    for tp in self._teacher_prefs[code]
                    if not tp.get("id") or tp["id"] in valid_tids
                ]
                if kept:
                    self._teacher_prefs[code] = kept
                else:
                    self._teacher_prefs.pop(code, None)

        self.catalogChanged.emit()
        if restored_from_db:
            self.preferencesChanged.emit()
            self.planBChanged.emit()
            self.resultsChanged.emit()

    @Slot(str)
    def setSubjectSearch(self, text: str) -> None:
        if self._subject_search == text:
            return
        self._subject_search = text
        self.catalogChanged.emit()

    @Slot(str)
    def toggleSubject(self, subject_code: str) -> None:
        code = subject_code.strip().upper()
        if not code:
            return
        if code in self._selected_subjects:
            self._selected_subjects.remove(code)
            self._selected_disciplines.pop(code, None)
            self._teacher_prefs.pop(code, None)
            old_gid = self._preferred_group_by_subject.pop(code, None)
            if old_gid is not None and old_gid in self._locked_group_ids:
                self._locked_group_ids.remove(old_gid)
            self._locked_group_ids = [
                gid
                for gid in self._locked_group_ids
                if all(g.grupo_id != gid for g in self._groups_by_subject.get(code, []))
            ]
        else:
            self._selected_subjects.append(code)
        self.catalogChanged.emit()
        self.planBChanged.emit()

    @Slot()
    def clearSelectedSubjects(self) -> None:
        self._selected_subjects.clear()
        self._selected_disciplines.clear()
        self._teacher_prefs.clear()
        self._preferred_group_by_subject.clear()
        self._locked_group_ids.clear()
        self.catalogChanged.emit()
        self.planBChanged.emit()

    @Slot(str, str)
    def toggleDiscipline(self, subject_code: str, discipline_name: str) -> None:
        code = subject_code.strip().upper()
        disc = discipline_name.strip()
        if not code or not disc:
            return
        cur = list(self._selected_disciplines.get(code, []))
        if disc in cur:
            cur.remove(disc)
        else:
            cur.append(disc)
        if cur:
            self._selected_disciplines[code] = cur
        else:
            self._selected_disciplines.pop(code, None)

        # Limpiar docentes que ya no dictan ninguna de las disciplinas seleccionadas
        current_tps = self._teacher_prefs.get(code)
        if current_tps:
            valid_teacher_ids = {
                str(t["identificacion"]) for t in self._teachers_for_subject_filtered(code)
            }
            kept = [tp for tp in current_tps if tp["id"] in valid_teacher_ids]
            if kept:
                self._teacher_prefs[code] = kept
            else:
                self._teacher_prefs.pop(code, None)

        self.catalogChanged.emit()

    def _promote_first_alternative_teacher(self, code: str) -> None:
        """Si ya no existe docente preferido pero hay alternativos, asciende el primero a preferido."""
        cur = self._teacher_prefs.get(code, [])
        if not cur:
            self._teacher_prefs.pop(code, None)
            return
        if not any(tp["nivel"] == "preferido" for tp in cur):
            cur[0] = {**cur[0], "nivel": "preferido"}
            self._teacher_prefs[code] = cur

    def _clear_subject_group_selection(self, code: str) -> None:
        self._preferred_group_by_subject.pop(code, None)
        subj_gids = {g.grupo_id for g in self._groups_by_subject.get(code, [])}
        if subj_gids:
            self._locked_group_ids = [gid for gid in self._locked_group_ids if gid not in subj_gids]

    @Slot(str, int, str)
    def selectSubjectGroup(self, subject_code: str, group_id: int, mode: str) -> None:
        """Selecciona/deselecciona un grupo especifico con sincronizacion bidireccional Docente <-> Grupo (Caso 4)."""
        code = subject_code.strip().upper()
        gid = int(group_id)
        clean_mode = mode.strip().lower()
        if not code:
            return

        subj_groups = self._groups_by_subject.get(code, [])
        grp = next((g for g in subj_groups if g.grupo_id == gid), None)

        if clean_mode == "ninguno" or grp is None:
            # Al deseleccionar el grupo, quitar su docente preferido y ascender el alternativo si existe
            prev_gid = self._preferred_group_by_subject.get(code)
            if prev_gid is None:
                prev_gid = next(
                    (g.grupo_id for g in subj_groups if g.grupo_id in self._locked_group_ids),
                    None,
                )
            prev_grp = next((g for g in subj_groups if g.grupo_id == prev_gid), grp)
            self._clear_subject_group_selection(code)
            if prev_grp is not None:
                t_info = self._primary_teacher_for_group(prev_grp)
                if t_info is not None:
                    tid = t_info[0]
                    remaining = [
                        tp for tp in self._teacher_prefs.get(code, []) if tp["id"] != tid
                    ]
                    if remaining:
                        self._teacher_prefs[code] = remaining
                        self._promote_first_alternative_teacher(code)
                    else:
                        self._teacher_prefs.pop(code, None)
            self.catalogChanged.emit()
            self.planBChanged.emit()
            return

        # Seleccionar grupo como preferido (blando Nivel 1) o fijado (duro)
        self._clear_subject_group_selection(code)
        self._preferred_group_by_subject[code] = gid
        if clean_mode == "fijado":
            if gid in self._excluded_group_ids:
                self._excluded_group_ids.remove(gid)
            if gid not in self._locked_group_ids:
                self._locked_group_ids.append(gid)

        # Sincronizacion automatica: fijar como docente preferido al docente del grupo elegido,
        # conservando cualquier otro docente que el usuario tenga como alternativo.
        t_info = self._primary_teacher_for_group(grp)
        if t_info is not None:
            tid, tname = t_info
            cur = [
                tp
                for tp in self._teacher_prefs.get(code, [])
                if tp["id"] != tid and tp["nivel"] != "preferido"
            ]
            cur.insert(0, {"id": tid, "nombre": tname, "nivel": "preferido"})
            self._teacher_prefs[code] = cur

        self.catalogChanged.emit()
        self.planBChanged.emit()

    @Slot(str, str, str, str)
    def setTeacherPreference(
        self, subject_code: str, teacher_id: str, teacher_name: str, level: str
    ) -> None:
        code = subject_code.strip().upper()
        if not code:
            return
        if level == "indiferente":
            if not teacher_id:
                self._teacher_prefs.pop(code, None)
                self._clear_subject_group_selection(code)
            else:
                was_preferred = any(
                    tp["id"] == teacher_id and tp["nivel"] == "preferido"
                    for tp in self._teacher_prefs.get(code, [])
                )
                remaining = [
                    tp for tp in self._teacher_prefs.get(code, []) if tp["id"] != teacher_id
                ]
                if remaining:
                    self._teacher_prefs[code] = remaining
                    if was_preferred:
                        self._promote_first_alternative_teacher(code)
                else:
                    self._teacher_prefs.pop(code, None)
                # Si se deselecciona el docente vinculado al grupo elegido, deseleccionar el grupo tambien
                sel_gid = self._preferred_group_by_subject.get(code)
                if sel_gid is not None:
                    sel_grp = next(
                        (g for g in self._groups_by_subject.get(code, []) if g.grupo_id == sel_gid),
                        None,
                    )
                    t_info = self._primary_teacher_for_group(sel_grp) if sel_grp else None
                    if was_preferred or (t_info is not None and t_info[0] == teacher_id):
                        self._clear_subject_group_selection(code)
        elif not teacher_id:
            self._teacher_prefs.pop(code, None)
            self._clear_subject_group_selection(code)
        elif level == "preferido":
            cur = [tp for tp in self._teacher_prefs.get(code, []) if tp["id"] != teacher_id]
            cur = [tp for tp in cur if tp["nivel"] != "preferido"]
            cur.insert(0, {"id": teacher_id, "nombre": teacher_name, "nivel": "preferido"})
            self._teacher_prefs[code] = cur
            # Si el grupo seleccionado no pertenece al nuevo docente preferido, limpiarlo
            sel_gid = self._preferred_group_by_subject.get(code)
            if sel_gid is not None:
                sel_grp = next(
                    (g for g in self._groups_by_subject.get(code, []) if g.grupo_id == sel_gid),
                    None,
                )
                t_info = self._primary_teacher_for_group(sel_grp) if sel_grp else None
                if t_info is None or t_info[0] != teacher_id:
                    self._clear_subject_group_selection(code)
        elif level == "alternativo":
            was_preferred = any(
                tp["id"] == teacher_id and tp["nivel"] == "preferido"
                for tp in self._teacher_prefs.get(code, [])
            )
            cur = [tp for tp in self._teacher_prefs.get(code, []) if tp["id"] != teacher_id]
            cur.append({"id": teacher_id, "nombre": teacher_name, "nivel": "alternativo"})
            self._teacher_prefs[code] = cur
            if was_preferred:
                self._clear_subject_group_selection(code)
        self.catalogChanged.emit()
        self.planBChanged.emit()

    # --- Slots de preferencias duras/blandas ---

    @Slot(int)
    def setSoftStartHour(self, hour: int) -> None:
        clamped = max(6, min(21, int(hour)))
        if clamped >= self._soft_end_hour:
            self._soft_end_hour = min(22, clamped + 1)
        self._soft_start_hour = clamped
        self.preferencesChanged.emit()

    @Slot(int)
    def setSoftEndHour(self, hour: int) -> None:
        clamped = max(7, min(22, int(hour)))
        if clamped <= self._soft_start_hour:
            self._soft_start_hour = max(6, clamped - 1)
        self._soft_end_hour = clamped
        self.preferencesChanged.emit()

    @Slot(bool)
    def setHardStartEnabled(self, enabled: bool) -> None:
        self._hard_start_enabled = bool(enabled)
        self.preferencesChanged.emit()

    @Slot(int)
    def setHardStartHour(self, hour: int) -> None:
        self._hard_start_hour = max(6, min(21, int(hour)))
        self.preferencesChanged.emit()

    @Slot(bool)
    def setHardEndEnabled(self, enabled: bool) -> None:
        self._hard_end_enabled = bool(enabled)
        self.preferencesChanged.emit()

    @Slot(int)
    def setHardEndHour(self, hour: int) -> None:
        self._hard_end_hour = max(7, min(22, int(hour)))
        self.preferencesChanged.emit()

    @Slot()
    def toggleNoSixAm(self) -> None:
        existing = [
            i
            for i, w in enumerate(self._forbidden_windows)
            if w["dia_semana"] == 0 and w["start_hour"] == 6 and w["end_hour"] == 8
        ]
        if existing:
            for idx in reversed(existing):
                self._forbidden_windows.pop(idx)
        else:
            self._forbidden_windows.append(
                {
                    "dia_semana": 0,
                    "start_hour": 6,
                    "end_hour": 8,
                    "etiqueta": "Sin clases a las 6:00 a.m.",
                }
            )
        self.preferencesChanged.emit()

    @Slot()
    def toggleNoLunch(self) -> None:
        existing = [
            i
            for i, w in enumerate(self._forbidden_windows)
            if w["dia_semana"] == 0 and w["start_hour"] == 12 and w["end_hour"] == 14
        ]
        if existing:
            for idx in reversed(existing):
                self._forbidden_windows.pop(idx)
        else:
            self._forbidden_windows.append(
                {
                    "dia_semana": 0,
                    "start_hour": 12,
                    "end_hour": 14,
                    "etiqueta": "Sin clases 12:00–14:00 (almuerzo)",
                }
            )
        self.preferencesChanged.emit()

    @Slot(int, int, int, str)
    def addForbiddenWindow(self, day: int, start_hour: int, end_hour: int, label: str) -> None:
        sh = max(6, min(21, int(start_hour)))
        eh = max(sh + 1, min(22, int(end_hour)))
        d = max(0, min(7, int(day)))
        self._forbidden_windows.append(
            {
                "dia_semana": d,
                "start_hour": sh,
                "end_hour": eh,
                "etiqueta": label.strip() or f"Bloqueo {sh:02d}:00–{eh:02d}:00",
            }
        )
        self.preferencesChanged.emit()

    @Slot(int)
    def removeForbiddenWindow(self, index: int) -> None:
        if 0 <= index < len(self._forbidden_windows):
            self._forbidden_windows.pop(index)
            self.preferencesChanged.emit()

    @Slot(bool)
    def setAllowSaturdays(self, allow: bool) -> None:
        self._allow_saturdays = bool(allow)
        self.preferencesChanged.emit()

    @Slot(bool)
    def setAvoidSaturdaysSoft(self, avoid: bool) -> None:
        self._avoid_saturdays_soft = bool(avoid)
        self.preferencesChanged.emit()

    @Slot(bool)
    def setExcludeRegional(self, exclude: bool) -> None:
        self._exclude_regional = bool(exclude)
        self.preferencesChanged.emit()

    @Slot(bool)
    def setExcludeAdmin(self, exclude: bool) -> None:
        self._exclude_admin = bool(exclude)
        self.preferencesChanged.emit()

    @Slot(int)
    def setCampusBufferMinutes(self, minutes: int) -> None:
        self._campus_buffer_min = max(0, min(180, int(minutes)))
        self.preferencesChanged.emit()

    @Slot(int)
    def setMinGapMinutes(self, minutes: int) -> None:
        self._min_gap_min = max(0, min(120, int(minutes)))
        self.preferencesChanged.emit()

    @Slot(bool)
    def setUpcExclusiveDay(self, enabled: bool) -> None:
        self._upc_exclusive_day = bool(enabled)
        self.preferencesChanged.emit()

    @Slot(bool)
    def setPreferCompact(self, enabled: bool) -> None:
        self._prefer_compact = bool(enabled)
        self.preferencesChanged.emit()

    @Slot(int)
    def setMaxAlternatives(self, count: int) -> None:
        self._max_alternatives = max(1, min(10, int(count)))
        self.preferencesChanged.emit()

    @Slot(float)
    def setTimeLimitSeconds(self, seconds: float) -> None:
        self._time_limit_seconds = max(0.5, min(60.0, float(seconds)))
        self.preferencesChanged.emit()

    # --- Slots de Plan B adaptativo ---

    @Slot(int)
    def toggleLockGroup(self, group_id: int) -> None:
        gid = int(group_id)
        if gid in self._locked_group_ids:
            self._locked_group_ids.remove(gid)
        else:
            if gid in self._excluded_group_ids:
                self._excluded_group_ids.remove(gid)
            self._locked_group_ids.append(gid)
        self.planBChanged.emit()
        self.resultsChanged.emit()

    @Slot(int)
    def toggleExcludeGroup(self, group_id: int) -> None:
        gid = int(group_id)
        if gid in self._excluded_group_ids:
            self._excluded_group_ids.remove(gid)
        else:
            if gid in self._locked_group_ids:
                self._locked_group_ids.remove(gid)
            self._excluded_group_ids.append(gid)
        self.planBChanged.emit()
        self.resultsChanged.emit()

    @Slot()
    def clearPlanBConstraints(self) -> None:
        self._locked_group_ids.clear()
        self._excluded_group_ids.clear()
        self.planBChanged.emit()
        self.resultsChanged.emit()

    def seed_plan_b_from_schedule(
        self,
        *,
        periodo_id: int,
        subject_codes: list[str],
        locked_group_ids: list[int],
        excluded_group_ids: list[int],
    ) -> None:
        """Precarga estado de Plan B adaptativo desde Mi horario y dispara el recalculo."""
        self.setActivePeriod(periodo_id)
        self._selected_subjects = [c.strip().upper() for c in subject_codes if c.strip()]
        self._locked_group_ids = list(dict.fromkeys(int(g) for g in locked_group_ids))
        self._excluded_group_ids = [
            int(g) for g in dict.fromkeys(excluded_group_ids) if int(g) not in self._locked_group_ids
        ]
        self.catalogChanged.emit()
        self.planBChanged.emit()
        self.generateSchedules()

    # --- Ejecucion HiGHS MILP en hilo secundario ---

    def build_preferences(self) -> SchedulePreferences:
        excluded_days = [7]
        if not self._allow_saturdays:
            excluded_days.append(6)

        forbidden = [
            ForbiddenTimeWindow(
                hora_inicio_min=int(w["start_hour"]) * 60,
                hora_fin_min=int(w["end_hour"]) * 60,
                dia_semana=None if int(w["dia_semana"]) == 0 else int(w["dia_semana"]),
                etiqueta=str(w.get("etiqueta", "")),
            )
            for w in self._forbidden_windows
        ]

        teacher_prefs = [
            TeacherPreference(
                asignatura_codigo=code,
                docente_identificacion=tp["id"],
                docente_nombre=tp["nombre"],
                nivel=TeacherPreferenceLevel(tp["nivel"]),
            )
            for code, tp_list in self._teacher_prefs.items()
            for tp in tp_list
        ]

        return SchedulePreferences(
            periodo_id=self._active_period_id,
            asignaturas_codigos=list(self._selected_subjects),
            docentes_preferidos=teacher_prefs,
            exclude_regional=self._exclude_regional,
            exclude_admin=self._exclude_admin,
            excluded_days=excluded_days,
            hard_start_min=self._hard_start_hour * 60 if self._hard_start_enabled else None,
            hard_end_min=self._hard_end_hour * 60 if self._hard_end_enabled else None,
            forbidden_windows=forbidden,
            min_gap_between_classes_minutes=self._min_gap_min,
            campus_transition_buffer_minutes=self._campus_buffer_min,
            upc09_exclusive_day=self._upc_exclusive_day,
            selected_disciplines={k: list(v) for k, v in self._selected_disciplines.items()},
            preferred_group_ids=list(self._preferred_group_by_subject.values()),
            locked_group_ids=list(self._locked_group_ids),
            excluded_group_ids=list(self._excluded_group_ids),
            soft_start_min=self._soft_start_hour * 60,
            soft_end_min=self._soft_end_hour * 60,
            avoid_saturdays=self._avoid_saturdays_soft,
            avoid_saturdays_weight=int(self._config.planner.avoid_saturdays_weight),
            prefer_compact_schedule=self._prefer_compact,
            preferred_attendance_days=self._preferred_days,
            max_alternatives=self._max_alternatives,
            time_limit_seconds=self._time_limit_seconds,
        )

    @Slot()
    def generateSchedules(self) -> None:
        if self.busy:
            return
        if self._is_generation_locked:
            self._notifier.notify(
                "Generación bloqueada (semestre matriculado)",
                self._generation_lock_message,
                NotificationLevel.INFO,
            )
            return
        if self._active_period_id < 0:
            self._notifier.notify(
                "Sin periodo cargado",
                "Importa primero un PDF de oferta académica en la pestaña Catálogo.",
                NotificationLevel.WARNING,
            )
            return
        if not self._selected_subjects and not self._locked_group_ids:
            self._notifier.notify(
                "Selecciona asignaturas",
                "Marca al menos una asignatura objetivo antes de ejecutar el optimizador.",
                NotificationLevel.WARNING,
            )
            return

        # Exigir seleccion explicita de disciplina en UPC08/UPC09 cuando existan disciplinas detectadas
        missing_disc_subjects = [
            code
            for code in self._selected_subjects
            if code in UPC_DISCIPLINE_CODES
            and self._disciplines_by_subject.get(code)
            and not self._selected_disciplines.get(code)
        ]
        if missing_disc_subjects:
            self._notifier.notify(
                "Elige tu disciplina deportiva/cultural",
                f"Selecciona el tipo de clase para {', '.join(missing_disc_subjects)} "
                "(p. ej. Fútbol, Voleibol, Dibujo, Música) en el paso 2 antes de generar.",
                NotificationLevel.WARNING,
            )
            return

        prefs = self.build_preferences()
        self._cancel_event = threading.Event()
        cancel_ref = self._cancel_event
        self._set_busy(True)
        msg = (
            "Recalculando Plan B sobre grupos fijados (HiGHS MILP)..."
            if self.hasPlanBConstraints
            else f"Optimizando {len(prefs.asignaturas_codigos)} asignaturas con HiGHS MILP..."
        )
        self._shell_vm.showLoading(msg, -1)

        def _work() -> ScheduleGenerationResult:
            return self._generate_uc.execute(
                GenerateSchedulesCommand(preferences=prefs, cancel_event=cancel_ref)
            )

        def _on_ok(res: ScheduleGenerationResult) -> None:
            self._set_busy(False)
            self._shell_vm.hideLoading()
            self._cancel_event = None
            self._last_result = res
            self._selected_alt_index = 0
            self._persist_generation_draft()
            self.resultsChanged.emit()

            if res.alternativas and not res.alternativas[0].es_parcial:
                self._notifier.notify(
                    f"{len(res.alternativas)} alternativa(s) generada(s)",
                    f"{res.outcome.ui_status_label} en {res.total_solve_time_ms:.0f} ms.",
                    NotificationLevel.SUCCESS,
                )
            elif res.alternativas and res.alternativas[0].es_parcial:
                self._notifier.notify(
                    "Solo soluciones parciales disponibles",
                    res.outcome.ui_detail_message,
                    NotificationLevel.WARNING,
                )
            else:
                self._notifier.notify(
                    res.outcome.ui_status_label,
                    res.outcome.ui_detail_message,
                    NotificationLevel.WARNING,
                )

        def _on_err(err: str) -> None:
            self._set_busy(False)
            self._shell_vm.hideLoading()
            self._cancel_event = None
            self._set_error(err)
            self._notifier.notify("Error del optimizador HiGHS", err, NotificationLevel.ERROR)

        self._worker_pool.submit(_work, on_success=_on_ok, on_error=_on_err)

    @Slot()
    def cancelGeneration(self) -> None:
        if self._cancel_event is not None:
            self._cancel_event.set()

    @Slot(int)
    def selectAlternative(self, index: int) -> None:
        if not self._last_result or not self._last_result.alternativas:
            return
        clamped = max(0, min(int(index), len(self._last_result.alternativas) - 1))
        if clamped != self._selected_alt_index:
            self._selected_alt_index = clamped
            self._persist_generation_draft()
            self.resultsChanged.emit()

    def _execute_suggestion(self, sugg: InfeasibilitySuggestion) -> None:
        """Aplica una sugerencia accionable del Caso 3 / Caso 4 y relanza la generacion."""
        act = sugg.codigo_accion
        params = sugg.parametros
        if act == "ALLOW_SATURDAYS":
            self._allow_saturdays = True
            self.preferencesChanged.emit()
        elif act == "REMOVE_FORBIDDEN_WINDOW":
            d = int(params.get("dia_semana", 0))  # type: ignore[call-overload]
            sh = int(params.get("hora_inicio_min", 0)) // 60  # type: ignore[call-overload]
            eh = int(params.get("hora_fin_min", 0)) // 60  # type: ignore[call-overload]
            self._forbidden_windows = [
                w
                for w in self._forbidden_windows
                if not (
                    int(w["dia_semana"]) == d
                    and int(w["start_hour"]) == sh
                    and int(w["end_hour"]) == eh
                )
            ]
            self.preferencesChanged.emit()
        elif act == "RELAX_HARD_RANGE":
            self._hard_start_enabled = False
            self._hard_end_enabled = False
            self.preferencesChanged.emit()
        elif act == "RELAX_TEACHER_FILTER":
            subj = str(params.get("asignatura_codigo", "")).strip().upper()
            if subj:
                self._teacher_prefs.pop(subj, None)
                self._clear_subject_group_selection(subj)
                self.catalogChanged.emit()
                self.planBChanged.emit()
        elif act == "RELAX_DISCIPLINE_FILTER":
            subj = str(params.get("asignatura_codigo", "")).strip().upper()
            if subj:
                all_discs = [d["name"] for d in self._disciplines_by_subject.get(subj, [])]
                if all_discs:
                    self._selected_disciplines[subj] = all_discs
                else:
                    self._selected_disciplines.pop(subj, None)
                self.catalogChanged.emit()
        elif act == "DISABLE_UPC09_EXCLUSIVE_DAY":
            self._upc_exclusive_day = False
            self.preferencesChanged.emit()
        elif act == "UNLOCK_GROUP":
            gid = int(params.get("grupo_id", -1))  # type: ignore[call-overload]
            if gid in self._locked_group_ids:
                self._locked_group_ids.remove(gid)
            for sc, pgid in list(self._preferred_group_by_subject.items()):
                if pgid == gid:
                    self._preferred_group_by_subject.pop(sc, None)
            self.catalogChanged.emit()
            self.planBChanged.emit()
        elif act == "DOWNGRADE_LOCKED_TO_PREFERRED":
            gid = int(params.get("grupo_id", -1))  # type: ignore[call-overload]
            subj = str(params.get("asignatura_codigo", "")).strip().upper()
            if gid in self._locked_group_ids:
                self._locked_group_ids.remove(gid)
            if subj and gid > 0:
                self._preferred_group_by_subject[subj] = gid
            self.catalogChanged.emit()
            self.planBChanged.emit()
        elif act == "LOCK_PREFERRED_GROUP":
            gid = int(params.get("grupo_id", -1))  # type: ignore[call-overload]
            if gid > 0 and gid not in self._locked_group_ids:
                self._locked_group_ids.append(gid)
            self.catalogChanged.emit()
            self.planBChanged.emit()
        elif act == "INCLUDE_REGIONAL":
            self._exclude_regional = False
            self.preferencesChanged.emit()
            self.catalogChanged.emit()
        elif act == "INCLUDE_ADMIN":
            self._exclude_admin = False
            self.preferencesChanged.emit()
            self.catalogChanged.emit()
        elif act == "REDUCE_CAMPUS_BUFFER":
            self._campus_buffer_min = max(0, int(params.get("minutes", 0)))  # type: ignore[call-overload]
            self.preferencesChanged.emit()
        elif act == "CLEAR_EXCLUDED_GROUPS":
            subj = str(params.get("asignatura_codigo", "")).strip().upper()
            if subj:
                subj_gids = {g.grupo_id for g in self._groups_by_subject.get(subj, [])}
                self._excluded_group_ids = [
                    gid for gid in self._excluded_group_ids if gid not in subj_gids
                ]
            else:
                self._excluded_group_ids.clear()
            self.planBChanged.emit()
        else:
            return

        self._persist_generation_draft()
        self.generateSchedules()

    @Slot(int)
    def applyDiagnosticSuggestion(self, index: int) -> None:
        if not self._last_result or not self._last_result.sugerencias_correccion:
            return
        idx = int(index)
        if 0 <= idx < len(self._last_result.sugerencias_correccion):
            self._execute_suggestion(self._last_result.sugerencias_correccion[idx])

    @Slot(int)
    def applyAlternativeSuggestion(self, index: int) -> None:
        alt = self._current_alternative()
        if alt is None or not alt.sugerencias_accion:
            return
        idx = int(index)
        if 0 <= idx < len(alt.sugerencias_accion):
            self._execute_suggestion(alt.sugerencias_accion[idx])

    @Slot(str, bool)
    def saveSelectedAlternative(self, custom_name: str, mark_as_enrolled: bool) -> None:
        alt = self._current_alternative()
        if alt is None or self._active_period_id < 0:
            self._notifier.notify(
                "Sin alternativa seleccionada",
                "Genera primero al menos una alternativa de horario.",
                NotificationLevel.WARNING,
            )
            return

        status = ScheduleStatus.MATRICULADO if mark_as_enrolled else ScheduleStatus.PLANIFICADO
        name = (
            custom_name.strip()
            or f"Horario {self._active_period_code} · Opción #{alt.rank}"
            + (" (Parcial)" if alt.es_parcial else "")
        )
        overrides = {
            gid: GroupOverride(grupo_id=gid, es_fijado_matriculado=True)
            for gid in self._locked_group_ids
            if any(g.grupo_id == gid for g in alt.grupos)
        }
        excluded_days = [7]
        if not self._allow_saturdays:
            excluded_days.append(6)
        prefs_snap: dict[str, Any] = {
            "asignaturas": list(self._selected_subjects),
            "soft_start": f"{self._soft_start_hour:02d}:00",
            "soft_end": f"{self._soft_end_hour:02d}:00",
            "allow_saturdays": self._allow_saturdays,
            "excluded_days": excluded_days,
            "hard_start_min": (self._hard_start_hour * 60) if self._hard_start_enabled else None,
            "hard_end_min": (self._hard_end_hour * 60) if self._hard_end_enabled else None,
            "min_gap_min": self._min_gap_min,
            "campus_buffer_min": self._campus_buffer_min,
            "forbidden_windows": [
                {
                    "hora_inicio_min": int(w["start_hour"]) * 60,
                    "hora_fin_min": int(w["end_hour"]) * 60,
                    "dia_semana": None if int(w["dia_semana"]) == 0 else int(w["dia_semana"]),
                    "etiqueta": str(w.get("etiqueta", "")),
                }
                for w in self._forbidden_windows
            ],
            "upc09_exclusive_day": self._upc_exclusive_day,
            "locked_group_ids": list(self._locked_group_ids),
            "excluded_group_ids": list(self._excluded_group_ids),
        }

        try:
            saved: SavedScheduleResult = self._save_uc.execute(
                SaveAlternativeAsScheduleCommand(
                    periodo_id=self._active_period_id,
                    nombre=name,
                    alternative=alt,
                    preferences_snapshot=prefs_snap,
                    tipo_estado=status,
                    overrides=overrides,
                )
            )
        except Exception as exc:
            self._notifier.notify("Error al guardar horario", str(exc), NotificationLevel.ERROR)
            return

        self._notifier.notify(
            "Horario guardado",
            f"'{saved.horario.nombre}' (v{saved.version.numero_version} · {saved.horario.tipo_estado.value.upper()}) listo en Mi horario.",
            NotificationLevel.SUCCESS,
        )
