"""Motor ligero de recordatorios locales 100% offline para clases, sesiones y entregas."""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from PySide6.QtCore import QObject, QTimer, Signal

from nexora.application.use_cases.calendar.query_calendar_availability import (
    QueryCalendarAvailabilityUseCase,
)
from nexora.application.use_cases.tasks.manage_activities import ManageActivitiesUseCase
from nexora.domain.enums.domain_enums import CalendarEventType, TaskStatus
from nexora.infrastructure.configuration.schema import NexoraConfig
from nexora.infrastructure.configuration.snapshots import build_daily_load_settings_snapshot

logger = logging.getLogger("nexora.notifications.reminders")


@dataclass(frozen=True, slots=True)
class ReminderAlert:
    """Recordatorio local con metadatos `context_ref` listos para AssisGo (Fase 7)."""

    reminder_key: str
    title: str
    message: str
    entity_type: str  # "actividad" | "sesion_trabajo" | "clase" | "evento"
    entity_id: int
    scheduled_at_iso: str


class LocalReminderScheduler(QObject):
    """Revisa periodicamente SQLite (sin red) y dispara recordatorios deduplicados."""

    reminderTriggered = Signal(str, str, str, int, str)  # title, message, entity_type, entity_id, key

    def __init__(
        self,
        *,
        config_getter: Callable[[], NexoraConfig],
        query_calendar_uc: QueryCalendarAvailabilityUseCase,
        manage_activities_uc: ManageActivitiesUseCase,
        poll_interval_ms: int = 30_000,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._config_getter = config_getter
        self._query_calendar_uc = query_calendar_uc
        self._manage_activities_uc = manage_activities_uc
        self._notified_keys: set[str] = set()
        self._snoozed_until: dict[str, datetime] = {}

        self._timer = QTimer(self)
        self._timer.setInterval(max(5_000, int(poll_interval_ms)))
        self._timer.timeout.connect(self.check_and_emit)

    def start(self) -> None:
        if not self._timer.isActive():
            self._timer.start()

    def stop(self) -> None:
        if self._timer.isActive():
            self._timer.stop()

    def snooze(self, reminder_key: str, *, minutes: int = 15, reference_now: datetime | None = None) -> None:
        cfg = self._config_getter()
        tz = ZoneInfo(cfg.locale.timezone)
        now = reference_now.astimezone(tz) if reference_now is not None else datetime.now(tz)
        self._notified_keys.discard(reminder_key)
        self._snoozed_until[reminder_key] = now + timedelta(minutes=max(1, int(minutes)))

    def reset_notified(self) -> None:
        self._notified_keys.clear()
        self._snoozed_until.clear()

    def collect_due_reminders(
        self,
        *,
        reference_now: datetime | None = None,
    ) -> list[ReminderAlert]:
        """Calcula los recordatorios que deben dispararse en este instante (100% offline)."""
        cfg = self._config_getter()
        notif = cfg.notifications
        if not notif.desktop_reminders_enabled or notif.notifications_paused:
            return []

        tz = ZoneInfo(cfg.locale.timezone)
        now_local = reference_now.astimezone(tz) if reference_now is not None else datetime.now(tz)
        today = now_local.date()
        lead_min = max(1, int(notif.reminder_lead_minutes))
        horizon = now_local + timedelta(minutes=lead_min)
        horizon_day = horizon.date()

        due: list[ReminderAlert] = []
        settings = build_daily_load_settings_snapshot(cfg)

        # 1. Clases, sesiones de trabajo y eventos personales/ICS en [today, horizon_day] (AUD4-F06 / AUD4-NEW-01)
        try:
            cal_snap = self._query_calendar_uc.query_range(today, horizon_day, settings)
            seen_in_cycle: set[str] = set()
            for occ in cal_snap.occurrences:
                if (
                    occ.todo_el_dia
                    or occ.tipo_evento == CalendarEventType.ENTREGA
                    or occ.is_continuation_segment
                ):
                    continue
                orig_start = occ.effective_inicio_local
                orig_end = occ.effective_fin_local
                if not (now_local < orig_start <= horizon):
                    continue
                rem_key = f"occ:{occ.occurrence_key}:{orig_start.strftime('%Y%m%d%H%M')}"
                if rem_key in seen_in_cycle or self._is_suppressed(rem_key, now_local):
                    continue
                seen_in_cycle.add(rem_key)
                mins_left = max(1, int(round((orig_start - now_local).total_seconds() / 60.0)))
                if occ.tipo_evento == CalendarEventType.CLASE:
                    ent_type = "clase"
                    prefix = "Próxima clase"
                elif occ.tipo_evento == CalendarEventType.SESION_TRABAJO:
                    ent_type = "sesion_trabajo"
                    prefix = "Sesión de estudio"
                else:
                    ent_type = "evento"
                    prefix = "Recordatorio de calendario"
                ent_id = int(occ.referencia_entidad_id or occ.source_event_id or -1)
                due.append(
                    ReminderAlert(
                        reminder_key=rem_key,
                        title=f"{prefix} en {mins_left} min",
                        message=(
                            f"{occ.titulo} ({orig_start.strftime('%H:%M')}–"
                            f"{orig_end.strftime('%H:%M')})"
                            + (f" · {occ.ubicacion_texto}" if occ.ubicacion_texto else "")
                        ),
                        entity_type=ent_type,
                        entity_id=ent_id,
                        scheduled_at_iso=orig_start.isoformat(),
                    )
                )
        except Exception as exc:
            logger.debug("Error consultando calendario en LocalReminderScheduler: %s", exc)

        # 2. Entregas de actividades dentro de la ventana de anticipacion (incluyendo cruce de medianoche)
        try:
            activities = self._manage_activities_uc.list_activities()
            for act in activities:
                if act.estado == TaskStatus.COMPLETED or act.fecha_entrega not in (
                    today,
                    horizon_day,
                ):
                    continue
                if act.hora_entrega is None:
                    continue
                due_dt = datetime.combine(act.fecha_entrega, act.hora_entrega, tzinfo=tz)
                if not (now_local < due_dt <= horizon):
                    continue
                rem_key = f"due:act:{act.id}:{due_dt.strftime('%Y%m%d%H%M')}"
                if self._is_suppressed(rem_key, now_local):
                    continue
                mins_left = max(1, int(round((due_dt - now_local).total_seconds() / 60.0)))
                due.append(
                    ReminderAlert(
                        reminder_key=rem_key,
                        title=f"Entrega próxima en {mins_left} min",
                        message=f"«{act.nombre}» vence a las {act.hora_entrega.strftime('%H:%M')}.",
                        entity_type="actividad",
                        entity_id=int(act.id or -1),
                        scheduled_at_iso=due_dt.isoformat(),
                    )
                )
        except Exception as exc:
            logger.debug("Error consultando actividades en LocalReminderScheduler: %s", exc)

        return due

    def _is_suppressed(self, reminder_key: str, now_local: datetime) -> bool:
        if reminder_key in self._notified_keys:
            return True
        snooze_until = self._snoozed_until.get(reminder_key)
        return bool(snooze_until is not None and now_local < snooze_until)

    def check_and_emit(self, *, reference_now: datetime | None = None) -> list[ReminderAlert]:
        alerts = self.collect_due_reminders(reference_now=reference_now)
        for alert in alerts:
            self._notified_keys.add(alert.reminder_key)
            self._snoozed_until.pop(alert.reminder_key, None)
            self.reminderTriggered.emit(
                alert.title,
                alert.message,
                alert.entity_type,
                alert.entity_id,
                alert.reminder_key,
            )
        return alerts
