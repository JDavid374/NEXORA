"""ViewModel de Fase 2: Mi horario (semanal/diaria/detallada), editor manual versionado y PDF."""

from __future__ import annotations

import os
from collections.abc import Callable
from pathlib import Path
from typing import Any

from PySide6.QtCore import Property, QObject, QUrl, Signal, Slot
from PySide6.QtGui import QDesktopServices

from nexora.application.dto.schedule_dto import (
    CommitScheduleEditCommand,
    EditPreviewResult,
    ExportSchedulePdfCommand,
    PendingManualGroupSpec,
    PreviewScheduleEditCommand,
)
from nexora.application.ports.unit_of_work import UnitOfWorkPort
from nexora.application.services.event_bus import DomainEvent, EventBus
from nexora.application.use_cases.planner.edit_schedule import EditScheduleUseCase
from nexora.application.use_cases.planner.export_schedule_pdf import (
    ExportSchedulePdfUseCase,
    build_suggested_schedule_pdf_filename,
)
from nexora.application.use_cases.planner.save_schedule_version import SCHEDULE_UPDATED_EVENT
from nexora.domain.entities.schedule import (
    CandidateGroup,
    ForbiddenTimeWindow,
    GroupOverride,
    Horario,
    VersionHorario,
    format_minutes_hhmm,
)
from nexora.domain.enums.domain_enums import NotificationLevel, ScheduleStatus
from nexora.domain.rules.overlap_rules import DAY_NAMES_ES
from nexora.infrastructure.configuration.schema import NexoraConfig
from nexora.infrastructure.notifications.in_app_notifier import InAppNotifier
from nexora.infrastructure.pdf.reportlab_exporter import compute_dynamic_schedule_axes
from nexora.presentation.qt_event_bridge import QtEventBusBridge
from nexora.presentation.viewmodels.app_shell_vm import AppShellViewModel
from nexora.presentation.viewmodels.base_viewmodel import BaseViewModel, WorkerPool
from nexora.presentation.viewmodels.planner_builder_vm import PlannerBuilderViewModel

_DAY_SHORT = {1: "Lun", 2: "Mar", 3: "Mié", 4: "Jue", 5: "Vie", 6: "Sáb", 7: "Dom"}
_DAY_NAME_TO_NUM = {
    "monday": 1,
    "tuesday": 2,
    "wednesday": 3,
    "thursday": 4,
    "friday": 5,
    "saturday": 6,
    "sunday": 7,
}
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


class MyScheduleViewModel(BaseViewModel):
    """Gestiona horarios guardados, historial de versiones, editor manual con conflictos en vivo y PDF."""

    schedulesChanged = Signal()
    detailChanged = Signal()
    draftChanged = Signal()
    planBRequested = Signal()

    def __init__(
        self,
        edit_uc: EditScheduleUseCase,
        export_pdf_uc: ExportSchedulePdfUseCase,
        builder_vm: PlannerBuilderViewModel,
        uow_factory: Callable[[], UnitOfWorkPort],
        config: NexoraConfig,
        event_bus: EventBus | QtEventBusBridge,
        shell_vm: AppShellViewModel,
        notifier: InAppNotifier,
        worker_pool: WorkerPool,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(worker_pool=worker_pool, parent=parent)
        self._edit_uc = edit_uc
        self._export_pdf_uc = export_pdf_uc
        self._builder_vm = builder_vm
        self._uow_factory = uow_factory
        self._config = config
        self._event_bus = event_bus
        self._shell_vm = shell_vm
        self._notifier = notifier

        self._schedules: list[Horario] = []
        self._selected_schedule_id: int = -1
        self._versions: list[VersionHorario] = []
        self._selected_version_id: int = -1
        self._selected_day: int = 1
        self._period_candidates: list[CandidateGroup] = []

        # Borrador de edicion manual en vivo
        self._draft_group_ids: list[int] = []
        self._draft_overrides: dict[int, GroupOverride] = {}
        self._pending_manual_specs: dict[int, PendingManualGroupSpec] = {}
        self._next_temp_manual_id: int = -1
        self._draft_dirty: bool = False
        self._draft_preview: EditPreviewResult | None = None

        self._event_bus.subscribe(SCHEDULE_UPDATED_EVENT, self._on_schedule_updated)
        self.refreshAll()

    def _on_schedule_updated(self, evt: DomainEvent) -> None:
        hid = evt.payload.get("horario_id")
        vid = evt.payload.get("version_id")
        if isinstance(hid, int):
            self._selected_schedule_id = hid
        if isinstance(vid, int):
            self._selected_version_id = vid
        self.refreshAll()

    def _current_schedule(self) -> Horario | None:
        return next((h for h in self._schedules if h.id == self._selected_schedule_id), None)

    def _current_version(self) -> VersionHorario | None:
        return next((v for v in self._versions if v.id == self._selected_version_id), None)

    def _active_groups_for_display(self) -> tuple[list[CandidateGroup], dict[int, GroupOverride]]:
        if self._draft_dirty and self._draft_preview is not None:
            return self._draft_preview.grupos, self._draft_overrides
        ver = self._current_version()
        if ver is None:
            return [], {}
        return ver.grupos, ver.overrides

    # --- Propiedades observables ---

    @Property(list, notify=schedulesChanged)
    def schedules(self) -> list[dict[str, Any]]:
        return [
            {
                "id": int(h.id or -1),
                "nombre": h.nombre,
                "periodo_id": h.periodo_id,
                "periodo_codigo": h.periodo_codigo,
                "tipo_estado": h.tipo_estado.value,
                "versiones_count": h.versiones_count,
                "version_activa_id": int(h.version_activa_id or -1),
            }
            for h in self._schedules
        ]

    @Property(int, notify=schedulesChanged)
    def selectedScheduleId(self) -> int:
        return self._selected_schedule_id

    @Property(str, notify=detailChanged)
    def currentScheduleName(self) -> str:
        h = self._current_schedule()
        return h.nombre if h else ""

    @Property(str, notify=detailChanged)
    def currentScheduleStatus(self) -> str:
        h = self._current_schedule()
        return h.tipo_estado.value if h else "planificado"

    @Property(str, notify=detailChanged)
    def currentPeriodCode(self) -> str:
        h = self._current_schedule()
        return h.periodo_codigo if h else ""

    @Property(list, notify=detailChanged)
    def versions(self) -> list[dict[str, Any]]:
        h = self._current_schedule()
        active_vid = h.version_activa_id if h else None
        out: list[dict[str, Any]] = []
        for v in self._versions:
            out.append(
                {
                    "id": int(v.id or -1),
                    "numero_version": v.numero_version,
                    "termination_status": v.termination_status.value,
                    "feasibility_status": v.feasibility_status.value,
                    "is_proven_optimal": v.is_proven_optimal,
                    "puntaje": v.puntaje_optimizacion,
                    "es_parcial": v.es_parcial,
                    "is_active": v.id == active_vid,
                    "sacrificios": list(v.sacrificios),
                    "creado_en": v.creado_en.strftime("%d/%m/%Y %H:%M") if v.creado_en else "",
                }
            )
        return out

    @Property(int, notify=detailChanged)
    def selectedVersionId(self) -> int:
        return self._selected_version_id

    @Property(int, notify=detailChanged)
    def selectedVersionNumber(self) -> int:
        v = self._current_version()
        return v.numero_version if v else 0

    @Property(bool, notify=detailChanged)
    def selectedVersionIsPartial(self) -> bool:
        v = self._current_version()
        return bool(v.es_parcial) if v else False

    def _compute_suggested_pdf_filename(self) -> str:
        h = self._current_schedule()
        v = self._current_version()
        if h is None or v is None:
            return "Horario de Clases.pdf"
        return build_suggested_schedule_pdf_filename(
            h.periodo_codigo,
            v.numero_version,
            timezone_name=self._config.locale.timezone,
        )

    @Property(str, notify=detailChanged)
    def suggestedPdfFilename(self) -> str:
        return self._compute_suggested_pdf_filename()

    @Property(str, notify=detailChanged)
    def suggestedPdfFileUrl(self) -> str:
        default_dir = (
            Path(self._config.tasks.pdf_export_default_dir)
            if self._config.tasks.pdf_export_default_dir
            else Path.home() / "Documents"
        )
        return QUrl.fromLocalFile(
            str(default_dir / self._compute_suggested_pdf_filename())
        ).toString()

    @Property(dict, notify=draftChanged)
    def weeklyGrid(self) -> dict[str, Any]:
        grupos, overrides = self._active_groups_for_display()
        if not grupos:
            return {"days": [], "rows": []}
        all_ses = [s for g in grupos for s in g.sesiones]
        days, slots = compute_dynamic_schedule_axes(all_ses)
        subject_colors = {
            code: _COLOR_HEX[idx % len(_COLOR_HEX)]
            for idx, code in enumerate(sorted({g.asignatura_codigo for g in grupos}))
        }

        rows: list[dict[str, Any]] = []
        for slot_start, slot_end in slots:
            cells: list[list[dict[str, Any]]] = []
            for d in days:
                entries: list[dict[str, Any]] = []
                for g in grupos:
                    ov = overrides.get(g.grupo_id)
                    for s in g.sesiones:
                        if s.dia_semana == d and s.hora_inicio_min < slot_end and slot_start < s.hora_fin_min:
                            doc_txt = (
                                f"{ov.docente_override} (Manual)"
                                if (ov and ov.docente_override)
                                else (
                                    " / ".join(s.docentes_oficiales)
                                    if s.docentes_oficiales
                                    else (
                                        f"{g.docente_inferido_nombre} (Inf.)"
                                        if g.docente_inferido_nombre
                                        else "NDOC"
                                    )
                                )
                            )
                            ubi_txt = (
                                f"{ov.ubicacion_override} (Manual)"
                                if (ov and ov.ubicacion_override)
                                else (
                                    s.ubicacion_canonica
                                    if not s.es_nref
                                    else (
                                        f"{g.ubicacion_inferida_nombre} (Inf.)"
                                        if g.ubicacion_inferida_nombre
                                        else "NREF"
                                    )
                                )
                            )
                            entries.append(
                                {
                                    "grupo_id": g.grupo_id,
                                    "asignatura_codigo": g.asignatura_codigo,
                                    "asignatura_nombre": g.asignatura_nombre,
                                    "grupo": g.codigo_canonico,
                                    "hora_exacta": (
                                        f"{format_minutes_hhmm(s.hora_inicio_min)}–"
                                        f"{format_minutes_hhmm(s.hora_fin_min)}"
                                    ),
                                    "ubicacion": ubi_txt,
                                    "docente": doc_txt,
                                    "zona": s.zona_sede.value,
                                    "fijado": bool(ov and ov.es_fijado_matriculado),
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
        }

    @Property(int, notify=detailChanged)
    def selectedDay(self) -> int:
        return self._selected_day

    @Property(list, notify=draftChanged)
    def dailySessions(self) -> list[dict[str, Any]]:
        grupos, overrides = self._active_groups_for_display()
        out: list[dict[str, Any]] = []
        for g in grupos:
            ov = overrides.get(g.grupo_id)
            for s in g.sesiones:
                if s.dia_semana != self._selected_day:
                    continue
                doc_txt = (
                    f"{ov.docente_override} (Manual)"
                    if (ov and ov.docente_override)
                    else (
                        " / ".join(s.docentes_oficiales)
                        if s.docentes_oficiales
                        else (
                            f"{g.docente_inferido_nombre} (Inf. histórica)"
                            if g.docente_inferido_nombre
                            else "NDOC"
                        )
                    )
                )
                ubi_txt = (
                    f"{ov.ubicacion_override} (Manual)"
                    if (ov and ov.ubicacion_override)
                    else s.ubicacion_canonica
                )
                vig = (
                    f"{s.fecha_inicio.isoformat()} a {s.fecha_fin.isoformat()}"
                    if (s.fecha_inicio and s.fecha_fin)
                    else "Todo el periodo"
                )
                out.append(
                    {
                        "hora_inicio_min": s.hora_inicio_min,
                        "hora_exacta": (
                            f"{format_minutes_hhmm(s.hora_inicio_min)}–"
                            f"{format_minutes_hhmm(s.hora_fin_min)}"
                        ),
                        "asignatura_codigo": g.asignatura_codigo,
                        "asignatura_nombre": g.asignatura_nombre,
                        "grupo": g.codigo_canonico,
                        "ubicacion": ubi_txt,
                        "zona": s.zona_sede.value,
                        "docente": doc_txt,
                        "vigencia": vig,
                        "fijado": bool(ov and ov.es_fijado_matriculado),
                    }
                )
        out.sort(key=lambda x: int(x["hora_inicio_min"]))
        return out

    @Property(list, notify=draftChanged)
    def detailedGroups(self) -> list[dict[str, Any]]:
        grupos, overrides = self._active_groups_for_display()
        out: list[dict[str, Any]] = []
        for g in sorted(grupos, key=lambda x: x.asignatura_codigo):
            ov = overrides.get(g.grupo_id)
            alt_groups = [
                {
                    "grupo_id": c.grupo_id,
                    "codigo_canonico": c.codigo_canonico,
                    "resumen": " | ".join(
                        f"{_DAY_SHORT.get(s.dia_semana, str(s.dia_semana))} "
                        f"{format_minutes_hhmm(s.hora_inicio_min)}–{format_minutes_hhmm(s.hora_fin_min)}"
                        for s in c.sesiones
                    ),
                }
                for c in self._period_candidates
                if c.asignatura_codigo == g.asignatura_codigo
            ]
            ses_lines = [
                f"{_DAY_SHORT.get(s.dia_semana, str(s.dia_semana))} "
                f"{format_minutes_hhmm(s.hora_inicio_min)}–{format_minutes_hhmm(s.hora_fin_min)} "
                f"· {s.ubicacion_canonica} [{s.zona_sede.value}]"
                for s in g.sesiones
            ]
            official_docs = [
                d for s in g.sesiones for d in s.docentes_oficiales
            ]
            doc_base = (
                " / ".join(dict.fromkeys(official_docs))
                if official_docs
                else (
                    f"{g.docente_inferido_nombre} (Inf. histórica)"
                    if g.docente_inferido_nombre
                    else "NDOC"
                )
            )
            out.append(
                {
                    "grupo_id": g.grupo_id,
                    "asignatura_codigo": g.asignatura_codigo,
                    "asignatura_nombre": g.asignatura_nombre,
                    "codigo_canonico": g.codigo_canonico,
                    "categoria_grupo": g.categoria_grupo.value,
                    "disciplina": g.disciplina_detectada or "",
                    "docente_base": doc_base,
                    "docente_override": (ov.docente_override or "") if ov else "",
                    "ubicacion_override": (ov.ubicacion_override or "") if ov else "",
                    "notas": (ov.notas or "") if ov else "",
                    "es_fijado_matriculado": bool(ov and ov.es_fijado_matriculado),
                    "sesiones_resumen": "\n".join(ses_lines),
                    "horas_semanales": round(g.total_weekly_minutes / 60.0, 1),
                    "alternative_groups": alt_groups,
                }
            )
        return out

    @Property(list, notify=draftChanged)
    def addableSubjects(self) -> list[dict[str, Any]]:
        grupos, _ = self._active_groups_for_display()
        present = {g.asignatura_codigo for g in grupos}
        seen: dict[str, dict[str, Any]] = {}
        for c in self._period_candidates:
            if c.asignatura_codigo not in present and c.asignatura_codigo not in seen:
                seen[c.asignatura_codigo] = {
                    "codigo": c.asignatura_codigo,
                    "nombre": c.asignatura_nombre,
                    "label": f"{c.asignatura_codigo} - {c.asignatura_nombre}",
                }
        return [seen[k] for k in sorted(seen)]

    @Property(bool, notify=draftChanged)
    def hasDraftChanges(self) -> bool:
        return self._draft_dirty

    @Property(list, notify=draftChanged)
    def liveConflicts(self) -> list[dict[str, Any]]:
        if not self._draft_preview:
            return []
        return [
            {
                "tipo": c.tipo,
                "asignatura_a": c.asignatura_a,
                "asignatura_b": c.asignatura_b or "",
                "franja": c.franja_texto,
                "mensaje": c.mensaje,
            }
            for c in self._draft_preview.conflicts
        ]

    @Property(list, notify=draftChanged)
    def liveSuggestions(self) -> list[dict[str, Any]]:
        if not self._draft_preview or not self._draft_preview.suggested_replacements:
            return []
        out: list[dict[str, Any]] = []
        current_by_subj = {g.asignatura_codigo: g.grupo_id for g in self._draft_preview.grupos}
        for subj, cands in self._draft_preview.suggested_replacements.items():
            old_gid = current_by_subj.get(subj, -1)
            for c in cands[:3]:
                out.append(
                    {
                        "asignatura_codigo": subj,
                        "old_grupo_id": old_gid,
                        "new_grupo_id": c.grupo_id,
                        "codigo_canonico": c.codigo_canonico,
                        "resumen": " | ".join(
                            f"{_DAY_SHORT.get(s.dia_semana, str(s.dia_semana))} "
                            f"{format_minutes_hhmm(s.hora_inicio_min)}–{format_minutes_hhmm(s.hora_fin_min)}"
                            for s in c.sesiones
                        ),
                    }
                )
        return out

    # --- Acciones / Slots ---

    @Slot()
    def refreshAll(self) -> None:
        with self._uow_factory() as uow:
            repo = uow.schedule_repo
            self._schedules = repo.list_schedules()
            if not self._schedules:
                self._selected_schedule_id = -1
                self._versions = []
                self._selected_version_id = -1
                self._period_candidates = []
                self._reset_draft_from_current_version()
                self.schedulesChanged.emit()
                self.detailChanged.emit()
                self.draftChanged.emit()
                return

            valid_ids = {int(h.id or -1) for h in self._schedules}
            if self._selected_schedule_id not in valid_ids:
                enrolled = next(
                    (h for h in self._schedules if h.tipo_estado == ScheduleStatus.MATRICULADO),
                    self._schedules[0],
                )
                self._selected_schedule_id = int(enrolled.id or -1)

            cur_h = self._current_schedule()
            assert cur_h is not None and cur_h.id is not None
            self._versions = repo.list_versions(cur_h.id)
            valid_vids = {int(v.id or -1) for v in self._versions}
            if self._selected_version_id not in valid_vids:
                if cur_h.version_activa_id in valid_vids:
                    self._selected_version_id = int(cur_h.version_activa_id or -1)
                elif self._versions:
                    self._selected_version_id = int(self._versions[0].id or -1)
                else:
                    self._selected_version_id = -1

            self._period_candidates = repo.load_candidate_groups(cur_h.periodo_id)

        self._reset_draft_from_current_version()
        self.schedulesChanged.emit()
        self.detailChanged.emit()
        self.draftChanged.emit()

    def _reset_draft_from_current_version(self) -> None:
        self._pending_manual_specs.clear()
        ver = self._current_version()
        if ver is None:
            self._draft_group_ids = []
            self._draft_overrides = {}
            self._draft_dirty = False
            self._draft_preview = None
            return
        self._draft_group_ids = [g.grupo_id for g in ver.grupos]
        self._draft_overrides = {
            gid: GroupOverride(
                grupo_id=gid,
                docente_override=ov.docente_override,
                ubicacion_override=ov.ubicacion_override,
                notas=ov.notas,
                es_fijado_matriculado=ov.es_fijado_matriculado,
            )
            for gid, ov in ver.overrides.items()
        }
        self._draft_dirty = False
        self._draft_preview = None

    def _active_edit_constraints(
        self,
    ) -> tuple[int, int, list[int], int | None, int | None, list[ForbiddenTimeWindow]]:
        """Deriva las restricciones duras vigentes para preview_edit() y commit_edit()."""
        v = self._current_version()
        prefs: dict[str, Any] = v.preferencias_usadas if v is not None else {}

        min_gap = int(
            prefs.get(
                "min_gap_between_classes_minutes",
                prefs.get(
                    "min_gap_min",
                    self._config.planner.min_gap_between_classes_minutes,
                ),
            )
            or 0
        )
        campus_buffer = int(
            prefs.get(
                "campus_transition_buffer_minutes",
                prefs.get(
                    "campus_buffer_min",
                    self._config.planner.campus_transition_buffer_minutes,
                ),
            )
            or 0
        )

        excluded_set: set[int] = set()
        raw_excl = prefs.get("excluded_days")
        if isinstance(raw_excl, list):
            for d in raw_excl:
                if isinstance(d, int) and 1 <= d <= 7:
                    excluded_set.add(d)
        else:
            for name in self._config.planner.rest_days:
                num = _DAY_NAME_TO_NUM.get(str(name).strip().lower())
                if num is not None:
                    excluded_set.add(num)
            allowed_nums = {
                _DAY_NAME_TO_NUM[str(name).strip().lower()]
                for name in self._config.planner.allowed_days
                if str(name).strip().lower() in _DAY_NAME_TO_NUM
            }
            if allowed_nums:
                for day_num in range(1, 8):
                    if day_num not in allowed_nums:
                        excluded_set.add(day_num)
            if not self._config.planner.allow_saturdays:
                excluded_set.add(6)

        if "allow_saturdays" in prefs and prefs.get("allow_saturdays") is False:
            excluded_set.add(6)

        raw_hstart = prefs.get("hard_start_min")
        raw_hend = prefs.get("hard_end_min")
        hard_start_min = int(raw_hstart) if isinstance(raw_hstart, int) else None
        hard_end_min = int(raw_hend) if isinstance(raw_hend, int) else None

        forbidden: list[ForbiddenTimeWindow] = []
        raw_wins = prefs.get("forbidden_windows")
        if isinstance(raw_wins, list):
            for w in raw_wins:
                if isinstance(w, dict) and "hora_inicio_min" in w and "hora_fin_min" in w:
                    try:
                        forbidden.append(
                            ForbiddenTimeWindow(
                                hora_inicio_min=int(w["hora_inicio_min"]),
                                hora_fin_min=int(w["hora_fin_min"]),
                                dia_semana=(
                                    int(w["dia_semana"])
                                    if w.get("dia_semana") is not None
                                    else None
                                ),
                                etiqueta=str(w.get("etiqueta") or ""),
                            )
                        )
                    except ValueError:
                        continue

        return (
            min_gap,
            campus_buffer,
            sorted(excluded_set),
            hard_start_min,
            hard_end_min,
            forbidden,
        )

    def _run_live_preview(self) -> None:
        h = self._current_schedule()
        if h is None:
            return
        self._draft_dirty = True
        min_gap, campus_buf, excl_days, h_start, h_end, forb_wins = self._active_edit_constraints()
        self._draft_preview = self._edit_uc.preview_edit(
            PreviewScheduleEditCommand(
                periodo_id=h.periodo_id,
                group_ids=list(self._draft_group_ids),
                min_gap_between_classes_minutes=min_gap,
                campus_transition_buffer_minutes=campus_buf,
                excluded_days=excl_days,
                hard_start_min=h_start,
                hard_end_min=h_end,
                forbidden_windows=forb_wins,
                pending_manual_groups=list(self._pending_manual_specs.values()),
            )
        )
        self.draftChanged.emit()

    @Slot(int)
    def selectSchedule(self, horario_id: int) -> None:
        if horario_id == self._selected_schedule_id:
            return
        self._selected_schedule_id = int(horario_id)
        self._selected_version_id = -1
        self.refreshAll()

    @Slot(int)
    def selectVersion(self, version_id: int) -> None:
        if version_id == self._selected_version_id:
            return
        self._selected_version_id = int(version_id)
        self._reset_draft_from_current_version()
        self.detailChanged.emit()
        self.draftChanged.emit()

    @Slot(int)
    def selectDay(self, day: int) -> None:
        clamped = max(1, min(7, int(day)))
        if clamped != self._selected_day:
            self._selected_day = clamped
            self.detailChanged.emit()
            self.draftChanged.emit()

    @Slot(str)
    def setScheduleStatus(self, status_str: str) -> None:
        h = self._current_schedule()
        if h is None or h.id is None:
            return
        try:
            st = ScheduleStatus(status_str)
        except ValueError:
            return
        updated = self._edit_uc.change_status(h.id, st)
        self._notifier.notify(
            "Estado actualizado",
            f"'{updated.nombre}' ahora está marcado como {updated.tipo_estado.value.upper()}.",
            NotificationLevel.SUCCESS,
        )

    @Slot()
    def activateSelectedVersion(self) -> None:
        h = self._current_schedule()
        v = self._current_version()
        if h is None or h.id is None or v is None or v.id is None:
            return
        self._edit_uc.activate_version(h.id, v.id)
        self._notifier.notify(
            "Versión activada",
            f"Versión v{v.numero_version} establecida como vigente.",
            NotificationLevel.INFO,
        )

    @Slot()
    def deleteCurrentSchedule(self) -> None:
        h = self._current_schedule()
        if h is None or h.id is None:
            return
        name = h.nombre
        self._edit_uc.delete_schedule(h.id)
        self._selected_schedule_id = -1
        self._selected_version_id = -1
        self.refreshAll()
        self._notifier.notify("Horario eliminado", f"Se eliminó '{name}'.", NotificationLevel.INFO)

    # --- Slots de edicion manual con validacion en vivo ---

    @Slot(int, int)
    def swapGroupInDraft(self, old_group_id: int, new_group_id: int) -> None:
        old_id, new_id = int(old_group_id), int(new_group_id)
        if old_id == new_id:
            return
        if old_id in self._draft_group_ids:
            idx = self._draft_group_ids.index(old_id)
            self._draft_group_ids[idx] = new_id
            old_ov = self._draft_overrides.pop(old_id, None)
            if old_ov is not None:
                self._draft_overrides[new_id] = GroupOverride(
                    grupo_id=new_id,
                    docente_override=old_ov.docente_override,
                    ubicacion_override=old_ov.ubicacion_override,
                    notas=old_ov.notas,
                    es_fijado_matriculado=False,
                )
            self._run_live_preview()

    @Slot(int)
    def removeGroupFromDraft(self, group_id: int) -> None:
        gid = int(group_id)
        if gid in self._draft_group_ids:
            self._draft_group_ids.remove(gid)
            self._draft_overrides.pop(gid, None)
            self._pending_manual_specs.pop(gid, None)
            self._run_live_preview()

    @Slot(str)
    def addSubjectToDraft(self, subject_code: str) -> None:
        code = subject_code.strip().upper()
        cands = [c for c in self._period_candidates if c.asignatura_codigo == code]
        if not cands:
            return
        # Elegir el primer grupo disponible (el preview detectara de inmediato si hay cruce y sugerira otros)
        self._draft_group_ids.append(cands[0].grupo_id)
        self._run_live_preview()

    @Slot(str, str, str, bool, int, int, int, bool, int, int, int, str, str)
    def addManualSubjectToDraft(
        self,
        codigo: str,
        nombre: str,
        grupo_codigo: str,
        has_fixed_schedule: bool,
        day1: int,
        start_hour1: int,
        end_hour1: int,
        has_second_session: bool,
        day2: int,
        start_hour2: int,
        end_hour2: int,
        docente_nombre: str,
        ubicacion_nombre: str,
    ) -> None:
        """Crea una asignatura/grupo manual (ej. electiva o proyecto de grado) y la añade al borrador."""
        h = self._current_schedule()
        if h is None:
            return
        clean_code = codigo.strip().upper()
        clean_name = nombre.strip()
        clean_group = grupo_codigo.strip().upper()
        if not clean_code or not clean_name or not clean_group:
            self._notifier.notify(
                "Datos obligatorios",
                "Ingresa el código (ID), el nombre y el grupo de la asignatura.",
                NotificationLevel.WARNING,
            )
            return

        sessions_spec: list[tuple[int, int, int]] = []
        if has_fixed_schedule:
            s1_ini = max(6, min(21, int(start_hour1))) * 60
            s1_fin = max(s1_ini + 60, min(22, int(end_hour1)) * 60)
            sessions_spec.append((max(1, min(7, int(day1))), s1_ini, s1_fin))
            if has_second_session:
                s2_ini = max(6, min(21, int(start_hour2))) * 60
                s2_fin = max(s2_ini + 60, min(22, int(end_hour2)) * 60)
                sessions_spec.append((max(1, min(7, int(day2))), s2_ini, s2_fin))

        # Mantener en borrador en memoria (sin escribir a SQLite hasta confirmar la version - HALLAZGO-08)
        temp_id = self._next_temp_manual_id
        self._next_temp_manual_id -= 1
        spec = PendingManualGroupSpec(
            temp_group_id=temp_id,
            codigo=clean_code,
            nombre=clean_name,
            grupo_codigo=clean_group,
            sessions_spec=tuple(sessions_spec),
            docente_nombre=docente_nombre.strip(),
            ubicacion_nombre=ubicacion_nombre.strip(),
        )
        self._pending_manual_specs[temp_id] = spec
        self._draft_group_ids.append(temp_id)
        self._run_live_preview()
        self._notifier.notify(
            "Asignatura manual añadida",
            f"{clean_code} - {clean_name} agregada al borrador. Guarda la nueva versión para confirmarla.",
            NotificationLevel.SUCCESS,
        )

    @Slot(int, str, str, str, bool)
    def updateDraftOverride(
        self,
        group_id: int,
        docente_override: str,
        ubicacion_override: str,
        notas: str,
        es_fijado: bool,
    ) -> None:
        gid = int(group_id)
        self._draft_overrides[gid] = GroupOverride(
            grupo_id=gid,
            docente_override=docente_override.strip() or None,
            ubicacion_override=ubicacion_override.strip() or None,
            notas=notas.strip() or None,
            es_fijado_matriculado=bool(es_fijado),
        )
        self._run_live_preview()

    @Slot(str)
    def commitDraftEdit(self, motivo_nota: str = "Edición manual de horario") -> None:
        h = self._current_schedule()
        if h is None or h.id is None:
            return
        min_gap, campus_buf, excl_days, h_start, h_end, forb_wins = self._active_edit_constraints()
        try:
            saved = self._edit_uc.commit_edit(
                CommitScheduleEditCommand(
                    horario_id=h.id,
                    group_ids=list(self._draft_group_ids),
                    overrides=dict(self._draft_overrides),
                    motivo_nota=motivo_nota.strip() or "Edición manual de horario",
                    allow_conflicts=False,
                    min_gap_between_classes_minutes=min_gap,
                    campus_transition_buffer_minutes=campus_buf,
                    excluded_days=excl_days,
                    hard_start_min=h_start,
                    hard_end_min=h_end,
                    forbidden_windows=forb_wins,
                    pending_manual_groups=list(self._pending_manual_specs.values()),
                )
            )
        except Exception as exc:
            self._notifier.notify("Conflicto en edición manual", str(exc), NotificationLevel.ERROR)
            return

        self._pending_manual_specs.clear()
        self._notifier.notify(
            "Nueva versión guardada",
            f"Se creó v{saved.version.numero_version} preservando el historial anterior.",
            NotificationLevel.SUCCESS,
        )

    @Slot()
    def discardDraftEdit(self) -> None:
        self._reset_draft_from_current_version()
        self.draftChanged.emit()

    @Slot(int)
    def triggerPlanBForUnavailableGroup(self, unavailable_group_id: int) -> None:
        """Toma los grupos fijados/matriculados del horario actual, excluye el grupo sin cupo y recalcula Plan B."""
        h = self._current_schedule()
        if h is None:
            return
        grupos, overrides = self._active_groups_for_display()
        if not grupos:
            return
        subject_codes = [g.asignatura_codigo for g in grupos]
        locked_ids = [
            g.grupo_id
            for g in grupos
            if g.grupo_id != int(unavailable_group_id)
            and overrides.get(g.grupo_id) is not None
            and overrides[g.grupo_id].es_fijado_matriculado
        ]
        self._builder_vm.seed_plan_b_from_schedule(
            periodo_id=h.periodo_id,
            subject_codes=subject_codes,
            locked_group_ids=locked_ids,
            excluded_group_ids=[int(unavailable_group_id)],
        )
        self.planBRequested.emit()

    # --- Exportacion PDF Matriz Horas x Dias ---

    @Slot(str, str)
    def exportCurrentSchedulePdf(self, file_url_or_path: str, page_format: str = "LETTER") -> None:
        h = self._current_schedule()
        v = self._current_version()
        if h is None or h.id is None or v is None or v.id is None:
            self._notifier.notify(
                "Sin horario activo",
                "Guarda o selecciona un horario antes de exportar a PDF.",
                NotificationLevel.WARNING,
            )
            return
        if not file_url_or_path.strip() or self.busy:
            return

        url = QUrl(file_url_or_path)
        out_path = Path(url.toLocalFile()) if url.isLocalFile() else Path(file_url_or_path)
        if out_path.suffix.lower() != ".pdf":
            out_path = out_path.with_suffix(".pdf")

        self._set_busy(True)
        self._shell_vm.showLoading("Generando PDF matriz semanal (ReportLab)...", -1)
        cmd = ExportSchedulePdfCommand(
            horario_id=h.id,
            version_id=v.id,
            output_path=out_path,
            page_format=page_format,
            timezone_name=self._config.locale.timezone,
        )

        def _work() -> Path:
            return self._export_pdf_uc.execute(cmd)

        def _on_ok(pdf_path: Path) -> None:
            self._set_busy(False)
            self._shell_vm.hideLoading()
            if os.environ.get("QT_QPA_PLATFORM") != "offscreen":
                QDesktopServices.openUrl(QUrl.fromLocalFile(str(pdf_path)))
            self._notifier.notify(
                "PDF de horario exportado",
                f"Guardado y abierto desde {pdf_path}",
                NotificationLevel.SUCCESS,
            )

        def _on_err(err: str) -> None:
            self._set_busy(False)
            self._shell_vm.hideLoading()
            self._set_error(err)
            self._notifier.notify("Error al exportar PDF", err, NotificationLevel.ERROR)

        self._worker_pool.submit(_work, on_success=_on_ok, on_error=_on_err)
