"""ViewModel real del Dashboard (Fases 1–3: agenda de hoy, proximas clases, carga y anillo)."""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import Property, QObject, QTimer, Signal, Slot

from nexora.application.services.event_bus import DomainEvent
from nexora.application.use_cases.calendar.manage_calendar_events import CALENDAR_UPDATED_EVENT
from nexora.application.use_cases.calendar.query_calendar_availability import (
    QueryCalendarAvailabilityUseCase,
)
from nexora.application.use_cases.tasks.generate_development_plan import (
    PLAN_SESSIONS_CREATED_EVENT,
)
from nexora.application.use_cases.tasks.manage_activities import (
    TASKS_UPDATED_EVENT,
    ManageActivitiesUseCase,
)
from nexora.application.use_cases.tasks.reorganize_development_plan import (
    PLAN_REORGANIZED_EVENT,
)
from nexora.domain.enums.domain_enums import OverdueStatus, TaskStatus
from nexora.infrastructure.configuration.schema import NexoraConfig
from nexora.presentation.qt_event_bridge import QtEventBusBridge
from nexora.presentation.viewmodels.base_viewmodel import BaseViewModel, WorkerPool
from nexora.presentation.viewmodels.calendar_vm import build_daily_load_settings_snapshot

_DAY_SHORT = {1: "Lun", 2: "Mar", 3: "Mié", 4: "Jue", 5: "Vie", 6: "Sáb", 7: "Dom"}


class DashboardViewModel(BaseViewModel):
    """Provee datos reales de Planner, Calendario y Disponibilidad para el Dashboard."""

    dashboardDataChanged = Signal()

    def __init__(
        self,
        config: NexoraConfig,
        worker_pool: WorkerPool,
        query_calendar_uc: QueryCalendarAvailabilityUseCase | None = None,
        manage_activities_uc: ManageActivitiesUseCase | None = None,
        event_bus: QtEventBusBridge | None = None,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(worker_pool=worker_pool, parent=parent)
        self._config = config
        self._query_calendar_uc = query_calendar_uc
        self._manage_activities_uc = manage_activities_uc
        self._event_bus = event_bus

        self._active_period_label: str = "Sin periodo importado"
        self._active_schedule_label: str = "Sin horario guardado activo"
        self._occupancy_percent_label: str = "0%"
        self._today_availability_label: str = "Sin datos"
        self._today_free_capacity_label: str = ""
        self._active_activities_count_label: str = "0"
        self._activity_status_slices: list[dict[str, Any]] = [
            {"label": "Pendiente", "value": 0, "color": "#64748B"},
            {"label": "En desarrollo", "value": 0, "color": "#2563EB"},
            {"label": "Finalizado", "value": 0, "color": "#15803D"},
        ]
        self._upcoming_deliveries: list[dict[str, Any]] = []
        self._weekly_load_bars: list[dict[str, Any]] = [
            {"day": _DAY_SHORT[d], "hours": 0.0} for d in range(1, 8)
        ]
        self._time_distribution_slices: list[dict[str, Any]] = [
            {"label": "Clases", "value": 0.0, "color": "#2563EB"},
            {"label": "Sesiones Tasks", "value": 0.0, "color": "#7C3AED"},
            {"label": "Eventos / .ics", "value": 0.0, "color": "#0E7490"},
            {"label": "Disponible", "value": 100.0, "color": "#64748B"},
        ]
        self._today_availability_slices: list[dict[str, Any]] = [
            {"label": "Ocupado", "value": 0.0, "color": "#2563EB"},
            {"label": "Reserva libre", "value": 10.0, "color": "#0E7490"},
            {"label": "Útil disponible", "value": 90.0, "color": "#15803D"},
        ]
        self._today_agenda: list[dict[str, Any]] = []
        self._upcoming_classes: list[dict[str, Any]] = []

        if self._event_bus is not None:
            for topic in (
                CALENDAR_UPDATED_EVENT,
                "planner.schedule_updated",
                "planner.offer_imported",
                "planner.period_deleted",
                "settings.daily_load_updated",
                TASKS_UPDATED_EVENT,
                PLAN_SESSIONS_CREATED_EVENT,
                PLAN_REORGANIZED_EVENT,
            ):
                self._event_bus.subscribe(topic, self._on_domain_event)

        self._deferred_refresh_timer = QTimer(self)
        self._deferred_refresh_timer.setSingleShot(True)
        self._deferred_refresh_timer.setInterval(400)
        self._deferred_refresh_timer.timeout.connect(self.refresh)

        self.refresh()

    def _on_domain_event(self, evt: DomainEvent) -> None:
        action = str(evt.payload.get("action") or "") if isinstance(evt.payload, dict) else ""
        if (
            evt.name == TASKS_UPDATED_EVENT
            and action in ("instruction_toggled", "journey_instructions_toggled")
        ):
            self._deferred_refresh_timer.start()
            return
        self.refresh()

    @Property(str, notify=dashboardDataChanged)
    def greetingTitle(self) -> str:
        return "Bienvenido a NEXORA"

    @Property(str, notify=dashboardDataChanged)
    def activePeriodLabel(self) -> str:
        return self._active_period_label

    @Property(str, notify=dashboardDataChanged)
    def activeScheduleLabel(self) -> str:
        return self._active_schedule_label

    @Property(float, notify=dashboardDataChanged)
    def dailyWorkLimitHours(self) -> float:
        return float(self._config.daily_load.max_daily_work_hours)

    @Property(str, notify=dashboardDataChanged)
    def occupancyPercentLabel(self) -> str:
        return self._occupancy_percent_label

    @Property(str, notify=dashboardDataChanged)
    def todayAvailabilityLabel(self) -> str:
        return self._today_availability_label

    @Property(str, notify=dashboardDataChanged)
    def todayFreeCapacityLabel(self) -> str:
        return self._today_free_capacity_label

    @Property(list, notify=dashboardDataChanged)
    def timeDistributionSlices(self) -> list[dict[str, Any]]:
        """Datos reales para grafico de anillo (Donut) de distribucion semanal."""
        return self._time_distribution_slices

    @Property(list, notify=dashboardDataChanged)
    def todayAvailabilitySlices(self) -> list[dict[str, Any]]:
        """Datos reales para el anillo de disponibilidad de hoy."""
        return self._today_availability_slices

    @Property(str, notify=dashboardDataChanged)
    def activeActivitiesCountLabel(self) -> str:
        return self._active_activities_count_label

    @Property(list, notify=dashboardDataChanged)
    def activityStatusSlices(self) -> list[dict[str, Any]]:
        """Datos reales para grafico circular/anillo de actividades por estado."""
        return self._activity_status_slices

    @Property(list, notify=dashboardDataChanged)
    def weeklyLoadBars(self) -> list[dict[str, Any]]:
        """Datos reales de carga horaria comprometida semanal (Lunes–Domingo)."""
        return self._weekly_load_bars

    @Property(list, notify=dashboardDataChanged)
    def todayAgenda(self) -> list[dict[str, Any]]:
        """Agenda real de hoy (clases, eventos personales, .ics y sesiones)."""
        return self._today_agenda

    @Property(list, notify=dashboardDataChanged)
    def upcomingClasses(self) -> list[dict[str, Any]]:
        """Proximas clases del horario activo en los proximos 7 dias."""
        return self._upcoming_classes

    @Property(list, notify=dashboardDataChanged)
    def upcomingDeliveries(self) -> list[dict[str, Any]]:
        """Filas reales para la tabla compacta de entregas proximas (Tasks)."""
        return self._upcoming_deliveries

    @Slot()
    def refresh(self) -> None:
        if self._query_calendar_uc is None:
            self.dashboardDataChanged.emit()
            return

        settings = build_daily_load_settings_snapshot(self._config)
        overview = self._query_calendar_uc.query_dashboard_overview(
            settings,
            first_day_of_week=self._config.locale.first_day_of_week,
        )

        self._active_period_label = overview.active_period_label
        self._active_schedule_label = overview.active_schedule_label

        # Barras de carga semanal real (horas comprometidas totales por dia)
        bars: list[dict[str, Any]] = []
        tot_class = 0
        tot_work = 0
        tot_pers_ics = 0
        tot_free = 0

        for s in overview.weekly_summaries:
            committed_min = (
                s.class_minutes
                + s.personal_blocking_minutes
                + s.ics_blocking_minutes
                + s.work_session_minutes
            )
            bars.append(
                {
                    "day": _DAY_SHORT[s.fecha.isoweekday()],
                    "hours": round(committed_min / 60.0, 1),
                }
            )
            tot_class += s.class_minutes
            tot_work += s.work_session_minutes
            tot_pers_ics += s.personal_blocking_minutes + s.ics_blocking_minutes
            tot_free += s.raw_free_minutes

        self._weekly_load_bars = bars

        total_span = max(1, tot_class + tot_work + tot_pers_ics + tot_free)
        occ_pct = round(((tot_class + tot_work + tot_pers_ics) / total_span) * 100.0)
        self._occupancy_percent_label = f"{occ_pct}%"
        self._time_distribution_slices = [
            {"label": "Clases", "value": round(tot_class / 60.0, 1), "color": "#2563EB"},
            {"label": "Sesiones Tasks", "value": round(tot_work / 60.0, 1), "color": "#7C3AED"},
            {
                "label": "Eventos / .ics",
                "value": round(tot_pers_ics / 60.0, 1),
                "color": "#0E7490",
            },
            {"label": "Disponible", "value": round(tot_free / 60.0, 1), "color": "#64748B"},
        ]

        # Anillo de disponibilidad de hoy
        ts = overview.today_summary
        today_occ_min = (
            ts.class_minutes
            + ts.personal_blocking_minutes
            + ts.ics_blocking_minutes
            + ts.work_session_minutes
        )
        reserve_min = min(ts.raw_free_minutes, ts.policy.reserved_free_buffer_minutes)
        usable_min = ts.usable_free_minutes
        self._today_availability_label = (
            "Descanso"
            if ts.policy.es_dia_descanso
            else f"{round(ts.remaining_work_capacity_minutes / 60.0, 1)}h"
        )
        self._today_free_capacity_label = (
            "Día configurado como descanso"
            if ts.policy.es_dia_descanso
            else (
                f"Capacidad útil hoy: {round(ts.remaining_work_capacity_minutes / 60.0, 1)} h "
                f"(tope {ts.policy.max_daily_work_hours:.1f} h · "
                f"{ts.policy.reserved_free_buffer_minutes} min de reserva libre)"
            )
        )
        self._today_availability_slices = [
            {"label": "Ocupado hoy", "value": round(today_occ_min / 60.0, 1), "color": "#2563EB"},
            {"label": "Reserva libre", "value": round(reserve_min / 60.0, 1), "color": "#D97706"},
            {
                "label": "Disponible útil",
                "value": round(usable_min / 60.0, 1),
                "color": "#15803D",
            },
        ]

        self._today_agenda = [
            {
                "titulo": o.titulo,
                "time_label": (
                    "Todo el día"
                    if o.todo_el_dia
                    else f"{o.inicio_local.strftime('%H:%M')} – {o.fin_local.strftime('%H:%M')}"
                ),
                "ubicacion": o.ubicacion_texto or "Sin ubicación",
                "tipo_evento": o.tipo_evento.value,
                "color_hex": o.color_hex,
            }
            for o in overview.today_agenda
        ]

        self._upcoming_classes = [
            {
                "titulo": o.titulo,
                "day_label": (
                    f"{_DAY_SHORT[o.inicio_local.isoweekday()]} {o.inicio_local.strftime('%d/%m')}"
                ),
                "time_label": (
                    f"{o.inicio_local.strftime('%H:%M')} – {o.fin_local.strftime('%H:%M')}"
                ),
                "ubicacion": o.ubicacion_texto or "Sin aula",
                "descripcion": o.descripcion,
            }
            for o in overview.upcoming_classes
        ]

        # Integracion real con Tasks (Fase 4): entregas proximas y estados
        if self._manage_activities_uc is not None:
            acts = self._manage_activities_uc.list_activities()
            n_pend = sum(1 for a in acts if a.estado == TaskStatus.PENDING)
            n_prog = sum(1 for a in acts if a.estado == TaskStatus.IN_PROGRESS)
            n_done = sum(1 for a in acts if a.estado == TaskStatus.COMPLETED)
            self._active_activities_count_label = str(n_pend + n_prog)
            self._activity_status_slices = [
                {"label": "Pendiente", "value": n_pend, "color": "#64748B"},
                {"label": "En desarrollo", "value": n_prog, "color": "#2563EB"},
                {"label": "Finalizado", "value": n_done, "color": "#15803D"},
            ]
            ov_lbl = {
                OverdueStatus.A_TIEMPO: "A tiempo",
                OverdueStatus.POR_VENCER: "Por vencer",
                OverdueStatus.VENCIDA: "Vencida",
            }
            active_acts = [a for a in acts if a.estado != TaskStatus.COMPLETED]
            active_acts.sort(key=lambda a: a.fecha_entrega)
            self._upcoming_deliveries = [
                {
                    "id": int(a.id or -1),
                    "nombre": a.nombre,
                    "asignatura": a.asignatura_codigo or "General",
                    "fecha_entrega": a.fecha_entrega.strftime("%d/%m/%Y"),
                    "estado": a.estado.value,
                    "overdue_status": a.overdue_status(
                        timezone_name=self._config.locale.timezone
                    ).value,
                    "overdue_label": ov_lbl[
                        a.overdue_status(timezone_name=self._config.locale.timezone)
                    ],
                }
                for a in active_acts[:6]
            ]

        self.dashboardDataChanged.emit()

    def reload_from_config(self, config: NexoraConfig) -> None:
        self._config = config
        self.refresh()
