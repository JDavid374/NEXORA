"""ViewModel del Calendario unificado, disponibilidad y control de carga diaria (Fase 3)."""

from __future__ import annotations

import calendar as py_calendar
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from PySide6.QtCore import Property, QObject, QUrl, Signal, Slot

from nexora.application.dto.calendar_dto import (
    CancelOccurrenceCommand,
    CreateCalendarEventCommand,
    DailyLoadSettingsSnapshot,
    ImportIcsCommand,
    ImportIcsResult,
    RescheduleOccurrenceCommand,
    UpdateCalendarEventCommand,
    UpsertDailyCapacityCommand,
)
from nexora.application.services.event_bus import DomainEvent
from nexora.application.use_cases.calendar.import_ics_calendar import ImportIcsCalendarUseCase
from nexora.application.use_cases.calendar.manage_calendar_events import (
    CALENDAR_UPDATED_EVENT,
    ManageCalendarEventsUseCase,
)
from nexora.application.use_cases.calendar.manage_daily_capacity import ManageDailyCapacityUseCase
from nexora.application.use_cases.calendar.query_calendar_availability import (
    QueryCalendarAvailabilityUseCase,
)
from nexora.domain.entities.calendar import CalendarOccurrence, DailyAvailabilitySummary
from nexora.domain.enums.domain_enums import CalendarEventType, NotificationLevel
from nexora.infrastructure.configuration.schema import NexoraConfig
from nexora.infrastructure.notifications.in_app_notifier import InAppNotifier
from nexora.presentation.qt_event_bridge import QtEventBusBridge
from nexora.presentation.viewmodels.app_shell_vm import AppShellViewModel
from nexora.presentation.viewmodels.base_viewmodel import BaseViewModel, WorkerPool

_DAY_SHORT = {1: "Lun", 2: "Mar", 3: "Mié", 4: "Jue", 5: "Vie", 6: "Sáb", 7: "Dom"}
_DAY_FULL = {
    1: "Lunes",
    2: "Martes",
    3: "Miércoles",
    4: "Jueves",
    5: "Viernes",
    6: "Sábado",
    7: "Domingo",
}
_MONTH_NAMES = {
    1: "Enero",
    2: "Febrero",
    3: "Marzo",
    4: "Abril",
    5: "Mayo",
    6: "Junio",
    7: "Julio",
    8: "Agosto",
    9: "Septiembre",
    10: "Octubre",
    11: "Noviembre",
    12: "Diciembre",
}
_MONTH_SHORT = {
    1: "ene",
    2: "feb",
    3: "mar",
    4: "abr",
    5: "may",
    6: "jun",
    7: "jul",
    8: "ago",
    9: "sep",
    10: "oct",
    11: "nov",
    12: "dic",
}
_EVENT_TYPE_LABELS = {
    CalendarEventType.CLASE: "Clase",
    CalendarEventType.PERSONAL: "Personal",
    CalendarEventType.ICS_IMPORTADO: "Externo (.ics)",
    CalendarEventType.SESION_TRABAJO: "Sesión Tasks",
    CalendarEventType.ENTREGA: "Entrega",
    CalendarEventType.EXTERNO_SYNC: "Sync",
}


def build_daily_load_settings_snapshot(config: NexoraConfig) -> DailyLoadSettingsSnapshot:
    """Convierte NexoraConfig en una instantanea pura para los casos de uso de Fase 3."""
    return DailyLoadSettingsSnapshot(
        max_daily_work_hours=float(config.daily_load.max_daily_work_hours),
        max_daily_sessions=int(config.daily_load.max_daily_sessions),
        min_session_minutes=int(config.daily_load.min_session_minutes),
        max_session_minutes=int(config.daily_load.max_session_minutes),
        break_between_sessions_minutes=int(config.daily_load.break_between_sessions_minutes),
        max_consecutive_sessions=int(config.daily_load.max_consecutive_sessions),
        reserved_free_buffer_minutes=int(config.daily_load.reserved_free_buffer_minutes),
        rest_days=tuple(config.planner.rest_days),
        preferred_study_windows=tuple(
            (w.start, w.end) for w in config.daily_load.preferred_study_windows
        ),
        day_start_hhmm="06:00",
        day_end_hhmm="22:00",
        timezone_name=config.locale.timezone,
        include_external_sync=True,
    )


def _parse_hhmm(hhmm: str) -> time:
    parts = hhmm.strip().split(":")
    if len(parts) != 2:
        raise ValueError(f"Formato de hora inválido (use HH:MM): {hhmm!r}")
    h = int(parts[0])
    m = int(parts[1])
    if not (0 <= h <= 23 and 0 <= m <= 59):
        raise ValueError(f"Hora fuera de rango (00:00–23:59): {hhmm!r}")
    return time(h, m)


def _build_rrule_str(kind: str, until_iso: str) -> str | None:
    k = kind.strip().upper()
    if k not in {"DAILY", "WEEKLY", "MONTHLY"}:
        return None
    parts = [f"FREQ={k}"]
    clean_until = until_iso.strip()
    if clean_until:
        d = date.fromisoformat(clean_until[:10])
        parts.append(f"UNTIL={d.strftime('%Y%m%d')}T235959")
    return ";".join(parts)


def _serialize_occurrence(occ: CalendarOccurrence) -> dict[str, Any]:
    start_min = 0 if occ.todo_el_dia else occ.inicio_local.hour * 60 + occ.inicio_local.minute
    end_min = 1440 if occ.todo_el_dia else occ.fin_local.hour * 60 + occ.fin_local.minute
    if not occ.todo_el_dia and occ.fin_local.date() > occ.inicio_local.date():
        end_min = 1440
    start_hhmm = "Todo el día" if occ.todo_el_dia else occ.inicio_local.strftime("%H:%M")
    end_hhmm = "" if occ.todo_el_dia else occ.fin_local.strftime("%H:%M")
    time_label = "Todo el día" if occ.todo_el_dia else f"{start_hhmm} – {end_hhmm}"
    return {
        "occurrence_key": occ.occurrence_key,
        "source_event_id": occ.source_event_id if occ.source_event_id is not None else -1,
        "tipo_evento": occ.tipo_evento.value,
        "tipo_label": _EVENT_TYPE_LABELS.get(occ.tipo_evento, occ.tipo_evento.value),
        "titulo": occ.titulo,
        "descripcion": occ.descripcion,
        "ubicacion": occ.ubicacion_texto,
        "date_iso": occ.inicio_local.date().isoformat(),
        "instance_date": occ.instance_date.isoformat(),
        "start_min": start_min,
        "end_min": max(start_min + 15, end_min),
        "start_hhmm": start_hhmm,
        "end_hhmm": end_hhmm,
        "time_label": time_label,
        "todo_el_dia": occ.todo_el_dia,
        "bloquea_disponibilidad": occ.bloquea_disponibilidad,
        "is_recurring": occ.is_recurring,
        "is_rescheduled": occ.is_rescheduled_exception,
        "is_virtual_class": occ.is_virtual_class,
        "is_task_session": occ.tipo_evento == CalendarEventType.SESION_TRABAJO,
        "is_external_sync": occ.tipo_evento == CalendarEventType.EXTERNO_SYNC,
        "referencia_entidad_id": (
            occ.referencia_entidad_id if occ.referencia_entidad_id is not None else -1
        ),
        "color_hex": occ.color_hex,
    }


def _serialize_day_occurrences(occurrences: list[CalendarOccurrence] | tuple[CalendarOccurrence, ...]) -> list[dict[str, Any]]:
    """Serializa las ocurrencias de un dia asignando columnas lado a lado cuando se superponen."""
    items = [_serialize_occurrence(o) for o in occurrences]
    for it in items:
        it["col_index"] = 0
        it["col_count"] = 1

    timed = [it for it in items if not it["todo_el_dia"]]
    timed.sort(key=lambda it: (int(it["start_min"]), -int(it["end_min"])))

    # Agrupar en clusters conexos de solapamiento (minimo visual 30 min)
    clusters: list[list[dict[str, Any]]] = []
    cur_cluster: list[dict[str, Any]] = []
    cur_cluster_end = -1
    for it in timed:
        s_min = int(it["start_min"])
        e_min = max(int(it["end_min"]), s_min + 30)
        if not cur_cluster or s_min < cur_cluster_end:
            cur_cluster.append(it)
            cur_cluster_end = max(cur_cluster_end, e_min)
        else:
            clusters.append(cur_cluster)
            cur_cluster = [it]
            cur_cluster_end = e_min
    if cur_cluster:
        clusters.append(cur_cluster)

    for cluster in clusters:
        col_ends: list[int] = []
        for it in cluster:
            s_min = int(it["start_min"])
            e_min = max(int(it["end_min"]), s_min + 30)
            placed_col = -1
            for ci, c_end in enumerate(col_ends):
                if c_end <= s_min:
                    placed_col = ci
                    col_ends[ci] = e_min
                    break
            if placed_col < 0:
                placed_col = len(col_ends)
                col_ends.append(e_min)
            it["col_index"] = placed_col
        total_cols = max(1, len(col_ends))
        for it in cluster:
            it["col_count"] = total_cols

    return items


class CalendarViewModel(BaseViewModel):
    """Expone vistas Diaria/Semanal/Mensual, CRUD de eventos, excepciones, .ics y disponibilidad."""

    calendarChanged = Signal()

    def __init__(
        self,
        query_uc: QueryCalendarAvailabilityUseCase,
        manage_events_uc: ManageCalendarEventsUseCase,
        import_ics_uc: ImportIcsCalendarUseCase,
        manage_capacity_uc: ManageDailyCapacityUseCase,
        config: NexoraConfig,
        event_bus: QtEventBusBridge,
        shell_vm: AppShellViewModel,
        notifier: InAppNotifier,
        worker_pool: WorkerPool,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(worker_pool=worker_pool, parent=parent)
        self._query_uc = query_uc
        self._manage_events_uc = manage_events_uc
        self._import_ics_uc = import_ics_uc
        self._manage_capacity_uc = manage_capacity_uc
        self._config = config
        self._event_bus = event_bus
        self._shell_vm = shell_vm
        self._notifier = notifier

        self._view_mode: str = "week"  # day | week | month
        tz = ZoneInfo(self._config.locale.timezone)
        self._selected_date: date = datetime.now(tz).date()

        self._range_title: str = ""
        self._active_schedule_banner: str = ""
        self._preview_schedule_id: int = -1
        self._available_schedules: list[dict[str, Any]] = []
        self._week_days: list[dict[str, Any]] = []
        self._month_cells: list[dict[str, Any]] = []
        self._selected_day_summary: dict[str, Any] = {}
        self._selected_day_occurrences: list[dict[str, Any]] = []
        self._selected_day_free_slots: list[dict[str, Any]] = []
        self._selected_day_warnings: list[dict[str, Any]] = []
        self._capacity_overrides: list[dict[str, Any]] = []

        for topic in (
            CALENDAR_UPDATED_EVENT,
            "planner.schedule_updated",
            "planner.schedule_preview_selected",
            "planner.offer_imported",
            "planner.period_deleted",
            "settings.daily_load_updated",
        ):
            self._event_bus.subscribe(topic, self._on_domain_event)

        self.refresh()

    def _on_domain_event(self, evt: DomainEvent) -> None:
        if evt.name == "planner.schedule_preview_selected":
            hid = evt.payload.get("horario_id")
            if isinstance(hid, int) and hid > 0:
                self._preview_schedule_id = hid
        self.refresh()

    def reload_from_config(self, config: NexoraConfig) -> None:
        self._config = config
        self.refresh()

    # --- Propiedades observables ---

    @Property(str, notify=calendarChanged)
    def viewMode(self) -> str:
        return self._view_mode

    @Property(str, notify=calendarChanged)
    def firstDayOfWeek(self) -> str:
        return str(self._config.locale.first_day_of_week)

    @Property(list, notify=calendarChanged)
    def monthDayHeaders(self) -> list[str]:
        if self._config.locale.first_day_of_week == "sunday":
            return ["Dom", "Lun", "Mar", "Mié", "Jue", "Vie", "Sáb"]
        return ["Lun", "Mar", "Mié", "Jue", "Vie", "Sáb", "Dom"]

    @Property(str, notify=calendarChanged)
    def selectedDateIso(self) -> str:
        return self._selected_date.isoformat()

    @Property(str, notify=calendarChanged)
    def rangeTitle(self) -> str:
        return self._range_title

    @Property(str, notify=calendarChanged)
    def activeScheduleBanner(self) -> str:
        return self._active_schedule_banner

    @Property(list, notify=calendarChanged)
    def availableSchedules(self) -> list[dict[str, Any]]:
        return self._available_schedules

    @Property(int, notify=calendarChanged)
    def selectedPreviewScheduleId(self) -> int:
        return self._preview_schedule_id

    @Property(int, notify=calendarChanged)
    def selectedPreviewScheduleIndex(self) -> int:
        for idx, item in enumerate(self._available_schedules):
            if int(item["id"]) == self._preview_schedule_id:
                return idx
        return 0

    @Slot(int)
    def selectScheduleForPreview(self, horario_id: int) -> None:
        target = int(horario_id)
        if target == self._preview_schedule_id:
            return
        self._preview_schedule_id = target
        self.refresh()

    @Property(list, notify=calendarChanged)
    def weekDays(self) -> list[dict[str, Any]]:
        return self._week_days

    @Property(list, notify=calendarChanged)
    def monthCells(self) -> list[dict[str, Any]]:
        return self._month_cells

    @Property(dict, notify=calendarChanged)
    def selectedDaySummary(self) -> dict[str, Any]:
        return self._selected_day_summary

    @Property(list, notify=calendarChanged)
    def selectedDayOccurrences(self) -> list[dict[str, Any]]:
        return self._selected_day_occurrences

    @Property(list, notify=calendarChanged)
    def selectedDayFreeSlots(self) -> list[dict[str, Any]]:
        return self._selected_day_free_slots

    @Property(list, notify=calendarChanged)
    def selectedDayWarnings(self) -> list[dict[str, Any]]:
        return self._selected_day_warnings

    @Property(list, notify=calendarChanged)
    def capacityOverrides(self) -> list[dict[str, Any]]:
        return self._capacity_overrides

    # --- Navegacion y refresco ---

    @Slot(str)
    def setViewMode(self, mode: str) -> None:
        clean = mode.strip().lower()
        if clean not in {"day", "week", "month"} or clean == self._view_mode:
            return
        self._view_mode = clean
        self.refresh()

    @Slot(str)
    def selectDate(self, date_iso: str) -> None:
        try:
            target = date.fromisoformat(date_iso.strip()[:10])
        except ValueError:
            return
        if target == self._selected_date:
            return
        self._selected_date = target
        self.refresh()

    @Slot()
    def goToday(self) -> None:
        tz = ZoneInfo(self._config.locale.timezone)
        self._selected_date = datetime.now(tz).date()
        self.refresh()

    @Slot()
    def goPrevious(self) -> None:
        if self._view_mode == "day":
            self._selected_date -= timedelta(days=1)
        elif self._view_mode == "week":
            self._selected_date -= timedelta(days=7)
        else:
            first_prev = (self._selected_date.replace(day=1) - timedelta(days=1)).replace(day=1)
            last_day = py_calendar.monthrange(first_prev.year, first_prev.month)[1]
            self._selected_date = first_prev.replace(day=min(self._selected_date.day, last_day))
        self.refresh()

    @Slot()
    def goNext(self) -> None:
        if self._view_mode == "day":
            self._selected_date += timedelta(days=1)
        elif self._view_mode == "week":
            self._selected_date += timedelta(days=7)
        else:
            days_in_m = py_calendar.monthrange(self._selected_date.year, self._selected_date.month)[1]
            next_first = self._selected_date.replace(day=days_in_m) + timedelta(days=1)
            last_day = py_calendar.monthrange(next_first.year, next_first.month)[1]
            self._selected_date = next_first.replace(day=min(self._selected_date.day, last_day))
        self.refresh()

    @Slot()
    def refresh(self) -> None:
        tz = ZoneInfo(self._config.locale.timezone)
        today = datetime.now(tz).date()
        settings = build_daily_load_settings_snapshot(self._config)

        # Determinar rango a consultar cubriendo siempre semana actual y mes visible (6x7)
        starts_sunday = self._config.locale.first_day_of_week == "sunday"

        def _days_since_week_start(d: date) -> int:
            return d.isoweekday() % 7 if starts_sunday else (d.isoweekday() - 1)

        week_monday = self._selected_date - timedelta(
            days=_days_since_week_start(self._selected_date)
        )
        week_sunday = week_monday + timedelta(days=6)

        first_of_month = self._selected_date.replace(day=1)
        month_grid_start = first_of_month - timedelta(
            days=_days_since_week_start(first_of_month)
        )
        month_grid_end = month_grid_start + timedelta(days=41)

        query_start = min(week_monday, month_grid_start)
        query_end = max(week_sunday, month_grid_end)

        override_id = self._preview_schedule_id if self._preview_schedule_id > 0 else None
        snap = self._query_uc.query_range(
            query_start,
            query_end,
            settings,
            horario_id_override=override_id,
        )
        valid_sched_ids = {opt.horario_id for opt in snap.available_schedules}
        if self._preview_schedule_id > 0 and self._preview_schedule_id not in valid_sched_ids:
            self._preview_schedule_id = -1

        self._available_schedules = [
            {
                "id": -1,
                "label": "Automático (Matriculado / Vigente)",
                "tipo_estado": "auto",
            },
            *[
                {
                    "id": opt.horario_id,
                    "label": f"{opt.nombre} ({opt.periodo_codigo}) [{opt.tipo_estado.upper()}]",
                    "tipo_estado": opt.tipo_estado,
                }
                for opt in snap.available_schedules
            ],
        ]
        summary_by_day: dict[date, DailyAvailabilitySummary] = {
            s.fecha: s for s in snap.daily_summaries
        }

        if self._view_mode == "day":
            wd = _DAY_FULL[self._selected_date.isoweekday()]
            mn = _MONTH_NAMES[self._selected_date.month].lower()
            self._range_title = f"{wd} {self._selected_date.day} de {mn} {self._selected_date.year}"
        elif self._view_mode == "week":
            if week_monday.month == week_sunday.month:
                self._range_title = (
                    f"{week_monday.day} – {week_sunday.day} "
                    f"{_MONTH_SHORT[week_sunday.month]} {week_sunday.year}"
                )
            else:
                self._range_title = (
                    f"{week_monday.day} {_MONTH_SHORT[week_monday.month]} – "
                    f"{week_sunday.day} {_MONTH_SHORT[week_sunday.month]} {week_sunday.year}"
                )
        else:
            self._range_title = (
                f"{_MONTH_NAMES[self._selected_date.month]} {self._selected_date.year}"
            )

        if snap.active_schedule_name:
            status_tag = (
                f" [{snap.active_schedule_status.upper()}]" if snap.active_schedule_status else ""
            )
            prefix = "Vista previa" if self._preview_schedule_id > 0 else "Horario activo"
            self._active_schedule_banner = (
                f"{prefix}: {snap.active_schedule_name} ({snap.active_period_code}){status_tag}"
            )
        else:
            self._active_schedule_banner = (
                "Sin horario guardado activo (mostrando eventos locales e .ics)"
            )

        # Construir los 7 dias de la semana
        week_out: list[dict[str, Any]] = []
        for idx in range(7):
            d = week_monday + timedelta(days=idx)
            s = summary_by_day[d]
            week_out.append(
                {
                    "date_iso": d.isoformat(),
                    "day_short": _DAY_SHORT[d.isoweekday()],
                    "day_full": _DAY_FULL[d.isoweekday()],
                    "day_num": d.day,
                    "is_today": d == today,
                    "is_selected": d == self._selected_date,
                    "is_rest_day": s.policy.es_dia_descanso,
                    "occupancy_percent": s.occupancy_percent,
                    "class_hours": round(s.class_minutes / 60.0, 1),
                    "personal_hours": round(s.personal_blocking_minutes / 60.0, 1),
                    "ics_hours": round(s.ics_blocking_minutes / 60.0, 1),
                    "work_hours": round(s.work_session_minutes / 60.0, 1),
                    "free_usable_hours": round(s.usable_free_minutes / 60.0, 1),
                    "occurrences": _serialize_day_occurrences(s.occurrences),
                }
            )
        self._week_days = week_out

        # Construir grilla mensual 6x7 (42 celdas)
        month_out: list[dict[str, Any]] = []
        for idx in range(42):
            d = month_grid_start + timedelta(days=idx)
            s = summary_by_day[d]
            previews = [
                {
                    "titulo": o.titulo,
                    "color_hex": o.color_hex,
                    "start_hhmm": "Día" if o.todo_el_dia else o.inicio_local.strftime("%H:%M"),
                }
                for o in s.occurrences[:3]
            ]
            month_out.append(
                {
                    "date_iso": d.isoformat(),
                    "day_num": d.day,
                    "in_month": d.month == self._selected_date.month,
                    "is_today": d == today,
                    "is_selected": d == self._selected_date,
                    "is_rest_day": s.policy.es_dia_descanso,
                    "occupancy_percent": s.occupancy_percent,
                    "events_count": len(s.occurrences),
                    "extra_count": max(0, len(s.occurrences) - 3),
                    "preview_events": previews,
                }
            )
        self._month_cells = month_out

        # Resumen detallado del dia seleccionado
        sel_s = summary_by_day[self._selected_date]
        self._selected_day_summary = {
            "date_iso": self._selected_date.isoformat(),
            "date_label": (
                f"{_DAY_FULL[self._selected_date.isoweekday()]} "
                f"{self._selected_date.day} {_MONTH_SHORT[self._selected_date.month]}"
            ),
            "is_rest_day": sel_s.policy.es_dia_descanso,
            "override_source": sel_s.policy.override_source,
            "class_minutes": sel_s.class_minutes,
            "personal_minutes": sel_s.personal_blocking_minutes,
            "ics_minutes": sel_s.ics_blocking_minutes,
            "work_minutes": sel_s.work_session_minutes,
            "raw_free_minutes": sel_s.raw_free_minutes,
            "usable_free_minutes": sel_s.usable_free_minutes,
            "remaining_work_minutes": sel_s.remaining_work_capacity_minutes,
            "reserved_free_minutes": sel_s.policy.reserved_free_buffer_minutes,
            "max_daily_work_hours": sel_s.policy.max_daily_work_hours,
            "max_daily_sessions": sel_s.policy.max_daily_sessions,
            "remaining_sessions": sel_s.remaining_session_slots,
            "occupancy_percent": sel_s.occupancy_percent,
        }
        self._selected_day_occurrences = _serialize_day_occurrences(sel_s.occurrences)
        self._selected_day_free_slots = [
            {
                "time_label": (
                    f"{slot.inicio_local.strftime('%H:%M')} – {slot.fin_local.strftime('%H:%M')}"
                ),
                "duracion_min": slot.duracion_min,
                "in_preferred_window": slot.in_preferred_window,
                "usable_for_work": slot.usable_for_work,
            }
            for slot in sel_s.free_slots
        ]
        self._selected_day_warnings = [
            {
                "code": w.code.value,
                "message": w.message,
                "alternatives": list(w.alternatives),
            }
            for w in sel_s.warnings
        ]

        self._capacity_overrides = [
            {
                "id": int(c.id or 0),
                "scope_label": (
                    f"Fecha {c.fecha_especifica.isoformat()}"
                    if c.fecha_especifica is not None
                    else f"Todos los {_DAY_FULL.get(c.dia_semana or 1, '')}"
                ),
                "max_horas": c.max_horas,
                "max_sesiones": c.max_sesiones,
                "descanso_min": c.descanso_min,
                "reserva_libre_min": c.reserva_libre_min,
                "es_dia_descanso": c.es_dia_descanso,
            }
            for c in snap.capacity_overrides
        ]

        self.calendarChanged.emit()

    # --- CRUD de eventos, excepciones de recurrencia e importacion .ics ---

    @Slot(str, str, str, str, str, str, str, bool, bool, str, str)
    def createEvent(
        self,
        titulo: str,
        date_iso: str,
        start_hhmm: str,
        end_hhmm: str,
        tipo_evento: str,
        descripcion: str,
        ubicacion: str,
        todo_el_dia: bool,
        bloquea_disponibilidad: bool,
        recurrence_kind: str,
        recurrence_until_iso: str,
    ) -> None:
        try:
            ev_date = date.fromisoformat(date_iso.strip()[:10])
            if todo_el_dia:
                start_dt = datetime.combine(ev_date, time(0, 0))
                end_dt = datetime.combine(ev_date + timedelta(days=1), time(0, 0))
            else:
                start_dt = datetime.combine(ev_date, _parse_hhmm(start_hhmm))
                end_dt = datetime.combine(ev_date, _parse_hhmm(end_hhmm))
            rrule = _build_rrule_str(recurrence_kind, recurrence_until_iso)
            ev_type = CalendarEventType(tipo_evento) if tipo_evento else CalendarEventType.PERSONAL
            self._manage_events_uc.create_event(
                CreateCalendarEventCommand(
                    titulo=titulo,
                    inicio_local=start_dt,
                    fin_local=end_dt,
                    tipo_evento=ev_type,
                    descripcion=descripcion,
                    ubicacion_texto=ubicacion,
                    todo_el_dia=todo_el_dia,
                    bloquea_disponibilidad=bloquea_disponibilidad,
                    recurrencia_rrule=rrule,
                    timezone_name=self._config.locale.timezone,
                )
            )
            self._notifier.notify(
                "Evento creado",
                f"'{titulo.strip()}' agregado al calendario ({ev_date.isoformat()}).",
                NotificationLevel.SUCCESS,
            )
        except Exception as exc:
            self._notifier.notify("Error al crear evento", str(exc), NotificationLevel.ERROR)

    @Slot(int, str, str, str, str, str, str, str, bool, bool, str, str)
    def updateEvent(
        self,
        event_id: int,
        titulo: str,
        date_iso: str,
        start_hhmm: str,
        end_hhmm: str,
        tipo_evento: str,
        descripcion: str,
        ubicacion: str,
        todo_el_dia: bool,
        bloquea_disponibilidad: bool,
        recurrence_kind: str,
        recurrence_until_iso: str,
    ) -> None:
        try:
            ev_date = date.fromisoformat(date_iso.strip()[:10])
            if todo_el_dia:
                start_dt = datetime.combine(ev_date, time(0, 0))
                end_dt = datetime.combine(ev_date + timedelta(days=1), time(0, 0))
            else:
                start_dt = datetime.combine(ev_date, _parse_hhmm(start_hhmm))
                end_dt = datetime.combine(ev_date, _parse_hhmm(end_hhmm))
            rrule = _build_rrule_str(recurrence_kind, recurrence_until_iso)
            ev_type = CalendarEventType(tipo_evento) if tipo_evento else CalendarEventType.PERSONAL
            self._manage_events_uc.update_event(
                UpdateCalendarEventCommand(
                    event_id=int(event_id),
                    titulo=titulo,
                    inicio_local=start_dt,
                    fin_local=end_dt,
                    tipo_evento=ev_type,
                    descripcion=descripcion,
                    ubicacion_texto=ubicacion,
                    todo_el_dia=todo_el_dia,
                    bloquea_disponibilidad=bloquea_disponibilidad,
                    recurrencia_rrule=rrule,
                    timezone_name=self._config.locale.timezone,
                )
            )
            self._notifier.notify(
                "Evento actualizado",
                f"Se guardaron los cambios de '{titulo.strip()}'.",
                NotificationLevel.SUCCESS,
            )
        except Exception as exc:
            self._notifier.notify("Error al actualizar evento", str(exc), NotificationLevel.ERROR)

    @Slot(int)
    def deleteEvent(self, event_id: int) -> None:
        if int(event_id) < 0:
            return
        try:
            deleted = self._manage_events_uc.delete_event(int(event_id))
            if deleted:
                self._notifier.notify(
                    "Evento eliminado",
                    "El evento fue eliminado y la disponibilidad se recalculó.",
                    NotificationLevel.INFO,
                )
        except Exception as exc:
            self._notifier.notify("Error al eliminar evento", str(exc), NotificationLevel.ERROR)

    @Slot(int, str, bool, int, str)
    def cancelOccurrence(
        self,
        event_id: int,
        instance_date_iso: str,
        is_virtual_class: bool,
        class_session_id: int,
        class_title: str,
    ) -> None:
        try:
            inst_d = date.fromisoformat(instance_date_iso.strip()[:10])
            self._manage_events_uc.cancel_occurrence(
                CancelOccurrenceCommand(
                    instance_date=inst_d,
                    event_id=int(event_id) if int(event_id) >= 0 else None,
                    is_virtual_class=bool(is_virtual_class),
                    class_session_id=int(class_session_id) if int(class_session_id) >= 0 else None,
                    class_title=class_title,
                    timezone_name=self._config.locale.timezone,
                )
            )
            self._notifier.notify(
                "Fecha cancelada (excepción)",
                f"Se liberó la disponibilidad del {inst_d.isoformat()} sin alterar el resto de la serie.",
                NotificationLevel.SUCCESS,
            )
        except Exception as exc:
            self._notifier.notify("Error al cancelar fecha", str(exc), NotificationLevel.ERROR)

    @Slot(int, str, str, str, str, bool, int, str, str, str)
    def rescheduleOccurrence(
        self,
        event_id: int,
        original_date_iso: str,
        new_date_iso: str,
        new_start_hhmm: str,
        new_end_hhmm: str,
        is_virtual_class: bool,
        class_session_id: int,
        titulo: str,
        descripcion: str,
        ubicacion: str,
    ) -> None:
        try:
            orig_d = date.fromisoformat(original_date_iso.strip()[:10])
            new_d = date.fromisoformat(new_date_iso.strip()[:10])
            new_start = datetime.combine(new_d, _parse_hhmm(new_start_hhmm))
            new_end = datetime.combine(new_d, _parse_hhmm(new_end_hhmm))
            self._manage_events_uc.reschedule_occurrence(
                RescheduleOccurrenceCommand(
                    original_date=orig_d,
                    new_inicio_local=new_start,
                    new_fin_local=new_end,
                    event_id=int(event_id) if int(event_id) >= 0 else None,
                    is_virtual_class=bool(is_virtual_class),
                    class_session_id=int(class_session_id) if int(class_session_id) >= 0 else None,
                    titulo=titulo,
                    descripcion=descripcion,
                    ubicacion_texto=ubicacion,
                    timezone_name=self._config.locale.timezone,
                )
            )
            self._notifier.notify(
                "Instancia reprogramada",
                f"Movida del {orig_d.isoformat()} al {new_d.isoformat()} ({new_start_hhmm}–{new_end_hhmm}).",
                NotificationLevel.SUCCESS,
            )
        except Exception as exc:
            self._notifier.notify(
                "Error al reprogramar instancia", str(exc), NotificationLevel.ERROR
            )

    @Slot(str)
    def importIcsFile(self, file_url_or_path: str) -> None:
        """Importa compromisos externos desde un archivo `.ics` local en hilo secundario."""
        if self.busy or not file_url_or_path.strip():
            return
        url = QUrl(file_url_or_path)
        local_path = Path(url.toLocalFile()) if url.isLocalFile() else Path(file_url_or_path)
        if not local_path.exists():
            self._notifier.notify(
                "Archivo .ics no encontrado",
                f"No se pudo acceder a '{local_path}'.",
                NotificationLevel.ERROR,
            )
            return

        self._set_busy(True)
        self._shell_vm.showLoading(f"Importando calendario offline ({local_path.name})...", -1)
        cmd = ImportIcsCommand(
            ics_path=local_path,
            timezone_name=self._config.locale.timezone,
        )

        def _work() -> ImportIcsResult:
            return self._import_ics_uc.execute(cmd)

        def _on_ok(res: ImportIcsResult) -> None:
            self._set_busy(False)
            self._shell_vm.hideLoading()
            rej_note = (
                f" · {res.rejected_count} rechazado(s): {res.rejected_details[0]}"
                if res.rejected_count > 0
                else "."
            )
            self._notifier.notify(
                "Archivo .ics importado",
                f"{res.file_name}: {res.created_count} nuevo(s), {res.updated_count} actualizado(s){rej_note}",
                NotificationLevel.WARNING if res.rejected_count > 0 else NotificationLevel.SUCCESS,
            )

        def _on_err(err: str) -> None:
            self._set_busy(False)
            self._shell_vm.hideLoading()
            self._set_error(err)
            self._notifier.notify("Error al importar .ics", err, NotificationLevel.ERROR)

        self._worker_pool.submit(_work, on_success=_on_ok, on_error=_on_err)

    @Slot(str, int, str, float, int, int, int, bool)
    def saveCapacityOverride(
        self,
        scope_type: str,
        weekday_int: int,
        date_iso: str,
        max_horas: float,
        max_sesiones: int,
        descanso_min: int,
        reserva_libre_min: int,
        es_dia_descanso: bool,
    ) -> None:
        try:
            is_date = scope_type.strip().lower() == "date"
            cmd = UpsertDailyCapacityCommand(
                dia_semana=None if is_date else int(weekday_int),
                fecha_especifica=date.fromisoformat(date_iso.strip()[:10]) if is_date else None,
                max_horas=float(max_horas),
                max_sesiones=int(max_sesiones),
                duracion_min_min=int(self._config.daily_load.min_session_minutes),
                duracion_max_min=int(self._config.daily_load.max_session_minutes),
                descanso_min=int(descanso_min),
                max_consecutivas=int(self._config.daily_load.max_consecutive_sessions),
                es_dia_descanso=bool(es_dia_descanso),
                reserva_libre_min=int(reserva_libre_min),
            )
            self._manage_capacity_uc.upsert_capacity(cmd)
            self._notifier.notify(
                "Excepción de carga guardada",
                "La capacidad diaria se aplicó y recalculó la disponibilidad.",
                NotificationLevel.SUCCESS,
            )
        except Exception as exc:
            self._notifier.notify("Error en capacidad diaria", str(exc), NotificationLevel.ERROR)

    @Slot(int)
    def deleteCapacityOverride(self, capacity_id: int) -> None:
        try:
            if self._manage_capacity_uc.delete_capacity(int(capacity_id)):
                self._notifier.notify(
                    "Excepción eliminada",
                    "Se restauró la regla global para ese día.",
                    NotificationLevel.INFO,
                )
        except Exception as exc:
            self._notifier.notify("Error al eliminar excepción", str(exc), NotificationLevel.ERROR)
