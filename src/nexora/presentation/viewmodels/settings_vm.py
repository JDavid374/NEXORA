"""ViewModel de la pantalla de Configuracion general de Fase 0."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any

from PySide6.QtCore import Property, QObject, QUrl, Signal, Slot

from nexora.application.services.event_bus import DomainEvent, EventBus
from nexora.domain.enums.domain_enums import NotificationLevel
from nexora.infrastructure.configuration.manager import ConfigManager
from nexora.infrastructure.configuration.paths import AppPaths
from nexora.infrastructure.configuration.schema import NexoraConfig, TimeWindowConfig
from nexora.infrastructure.notifications.in_app_notifier import InAppNotifier
from nexora.infrastructure.persistence.database.backup_archive import (
    BackupArchiveResult,
    create_integral_backup_zip,
    restore_integral_backup_zip,
)
from nexora.presentation.viewmodels.base_viewmodel import BaseViewModel, WorkerPool


class SettingsViewModel(BaseViewModel):
    """Gestiona preferencias de apariencia, carga diaria, rutas y respaldo manual WAL."""

    settingsChanged = Signal()

    def __init__(
        self,
        config: NexoraConfig,
        config_manager: ConfigManager,
        paths: AppPaths,
        notifier: InAppNotifier,
        worker_pool: WorkerPool,
        event_bus: EventBus | None = None,
        on_reset_callback: Callable[[NexoraConfig], None] | None = None,
        on_restore_backup_callback: Callable[[Path], dict[str, Any]] | None = None,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(worker_pool=worker_pool, parent=parent)
        self._config = config
        self._config_manager = config_manager
        self._paths = paths
        self._notifier = notifier
        self._event_bus = event_bus
        self._on_reset_callback = on_reset_callback
        self._on_restore_backup_callback = on_restore_backup_callback

    def _emit_daily_load_updated(self) -> None:
        self.settingsChanged.emit()
        if self._event_bus is not None:
            self._event_bus.publish(DomainEvent(name="settings.daily_load_updated", payload={}))

    @Property(str, constant=True)
    def configFilePath(self) -> str:
        return str(self._paths.config_file)

    @Property(str, constant=True)
    def databaseFilePath(self) -> str:
        return str(self._paths.db_file)

    @Property(str, constant=True)
    def backupsDirPath(self) -> str:
        return str(self._paths.backups_dir)

    @Property(str, notify=settingsChanged)
    def timezoneName(self) -> str:
        return self._config.locale.timezone

    @Property(str, notify=settingsChanged)
    def firstDayOfWeek(self) -> str:
        return str(self._config.locale.first_day_of_week)

    @Property(float, notify=settingsChanged)
    def maxDailyWorkHours(self) -> float:
        return float(self._config.daily_load.max_daily_work_hours)

    @Property(int, notify=settingsChanged)
    def maxDailySessions(self) -> int:
        return int(self._config.daily_load.max_daily_sessions)

    @Property(int, notify=settingsChanged)
    def reservedFreeMinutes(self) -> int:
        return int(self._config.daily_load.reserved_free_buffer_minutes)

    @Property(int, notify=settingsChanged)
    def breakMinutes(self) -> int:
        return int(self._config.daily_load.break_between_sessions_minutes)

    @Property(int, notify=settingsChanged)
    def maxConsecutiveSessions(self) -> int:
        return int(self._config.daily_load.max_consecutive_sessions)

    @Property(int, notify=settingsChanged)
    def minSessionMinutes(self) -> int:
        return int(self._config.daily_load.min_session_minutes)

    @Property(int, notify=settingsChanged)
    def maxSessionMinutes(self) -> int:
        return int(self._config.daily_load.max_session_minutes)

    @Property(list, notify=settingsChanged)
    def restDays(self) -> list[str]:
        return list(self._config.planner.rest_days)

    @Property(list, notify=settingsChanged)
    def preferredStudyWindows(self) -> list[dict[str, str]]:
        return [
            {"start": w.start, "end": w.end}
            for w in self._config.daily_load.preferred_study_windows
        ]

    @Property(bool, notify=settingsChanged)
    def autoStartOnFirstSession(self) -> bool:
        return bool(self._config.tasks.auto_start_on_first_session)

    @Property(bool, notify=settingsChanged)
    def minimizeToTrayOnClose(self) -> bool:
        return bool(self._config.notifications.minimize_to_tray_on_close)

    @Property(bool, notify=settingsChanged)
    def desktopRemindersEnabled(self) -> bool:
        return bool(self._config.notifications.desktop_reminders_enabled)

    @Property(int, notify=settingsChanged)
    def reminderLeadMinutes(self) -> int:
        return int(self._config.notifications.reminder_lead_minutes)

    @Property(bool, notify=settingsChanged)
    def notificationsPaused(self) -> bool:
        return bool(self._config.notifications.notifications_paused)

    @Slot(float)
    def setMaxDailyWorkHours(self, hours: float) -> None:
        clamped = max(1.0, min(12.0, round(hours, 1)))
        if self._config.daily_load.max_daily_work_hours == clamped:
            return
        self._config.daily_load.max_daily_work_hours = clamped
        self._config_manager.save(self._config)
        self._emit_daily_load_updated()
        self._notifier.notify(
            "Carga diaria guardada",
            f"Tope diario actualizado a {clamped:.1f} h.",
            NotificationLevel.SUCCESS,
        )

    @Slot(int)
    def setMaxDailySessions(self, sessions: int) -> None:
        clamped = max(1, min(10, sessions))
        if self._config.daily_load.max_daily_sessions == clamped:
            return
        self._config.daily_load.max_daily_sessions = clamped
        self._config_manager.save(self._config)
        self._emit_daily_load_updated()
        self._notifier.notify(
            "Sesiones diarias guardadas",
            f"Maximo de sesiones actualizado a {clamped}.",
            NotificationLevel.SUCCESS,
        )

    @Slot(int)
    def setReservedFreeMinutes(self, minutes: int) -> None:
        clamped = max(0, min(360, int(minutes)))
        if self._config.daily_load.reserved_free_buffer_minutes == clamped:
            return
        self._config.daily_load.reserved_free_buffer_minutes = clamped
        self._config_manager.save(self._config)
        self._emit_daily_load_updated()
        self._notifier.notify(
            "Reserva libre actualizada",
            f"Reserva mínima de tiempo libre fijada en {clamped} min.",
            NotificationLevel.SUCCESS,
        )

    @Slot(int)
    def setBreakMinutes(self, minutes: int) -> None:
        clamped = max(0, min(120, int(minutes)))
        if self._config.daily_load.break_between_sessions_minutes == clamped:
            return
        self._config.daily_load.break_between_sessions_minutes = clamped
        self._config_manager.save(self._config)
        self._emit_daily_load_updated()
        self._notifier.notify(
            "Descanso entre sesiones guardado",
            f"Descanso obligatorio actualizado a {clamped} min.",
            NotificationLevel.SUCCESS,
        )

    @Slot(int)
    def setMaxConsecutiveSessions(self, count: int) -> None:
        clamped = max(1, min(6, int(count)))
        if self._config.daily_load.max_consecutive_sessions == clamped:
            return
        self._config.daily_load.max_consecutive_sessions = clamped
        self._config_manager.save(self._config)
        self._emit_daily_load_updated()
        self._notifier.notify(
            "Sesiones consecutivas guardadas",
            f"Máximo de sesiones seguidas actualizado a {clamped}.",
            NotificationLevel.SUCCESS,
        )

    @Slot(str)
    def setFirstDayOfWeek(self, day_key: str) -> None:
        clean = day_key.strip().lower()
        if clean not in {"sunday", "monday"}:
            return
        if self._config.locale.first_day_of_week == clean:
            return
        self._config.locale.first_day_of_week = clean
        self._config_manager.save(self._config)
        self._emit_daily_load_updated()
        label = "Domingo" if clean == "sunday" else "Lunes"
        self._notifier.notify(
            "Primer día de la semana guardado",
            f"El calendario ahora inicia en {label}.",
            NotificationLevel.SUCCESS,
        )

    @Slot(str)
    def toggleRestDay(self, day_key: str) -> None:
        clean = day_key.strip().lower()
        current = list(self._config.planner.rest_days)
        if clean in current:
            current.remove(clean)
        else:
            current.append(clean)
        try:
            self._config.planner.rest_days = current
            self._config_manager.save(self._config)
            self._emit_daily_load_updated()
            self._notifier.notify(
                "Días de descanso actualizados",
                f"Días configurados: {', '.join(current) if current else 'Ninguno'}.",
                NotificationLevel.SUCCESS,
            )
        except Exception as exc:
            self._notifier.notify("Error en días de descanso", str(exc), NotificationLevel.ERROR)

    @Slot(str, str)
    def addPreferredStudyWindow(self, start_hhmm: str, end_hhmm: str) -> None:
        try:
            win = TimeWindowConfig(start=start_hhmm.strip(), end=end_hhmm.strip())
            windows = list(self._config.daily_load.preferred_study_windows)
            if any(w.start == win.start and w.end == win.end for w in windows):
                return
            windows.append(win)
            windows.sort(key=lambda w: w.start)
            self._config.daily_load.preferred_study_windows = windows
            self._config_manager.save(self._config)
            self._emit_daily_load_updated()
            self._notifier.notify(
                "Ventana preferida añadida",
                f"Franja {win.start}–{win.end} agregada a ventanas preferidas.",
                NotificationLevel.SUCCESS,
            )
        except Exception as exc:
            self._notifier.notify("Ventana inválida", str(exc), NotificationLevel.ERROR)

    @Slot(int)
    def removePreferredStudyWindow(self, index: int) -> None:
        windows = list(self._config.daily_load.preferred_study_windows)
        if not (0 <= index < len(windows)):
            return
        removed = windows.pop(index)
        self._config.daily_load.preferred_study_windows = windows
        self._config_manager.save(self._config)
        self._emit_daily_load_updated()
        self._notifier.notify(
            "Ventana preferida eliminada",
            f"Se quitó la franja {removed.start}–{removed.end}.",
            NotificationLevel.INFO,
        )

    @Slot()
    def createManualBackup(self) -> None:
        """Ejecuta un respaldo integral ZIP (SQLite WAL + adjuntos gestionados + SHA-256) en segundo plano."""
        if self.busy:
            return
        self._set_busy(True)
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        target = self._paths.backups_dir / f"nexora_backup_{stamp}.zip"

        def _do_backup() -> BackupArchiveResult:
            return create_integral_backup_zip(
                db_path=self._paths.db_file,
                attachments_dir=self._paths.attachments_dir,
                target_zip=target,
                config_path=self._paths.config_file,
            )

        def _on_ok(res: BackupArchiveResult) -> None:
            self._set_busy(False)
            ext_note = (
                f" ({res.external_links_not_copied_count} enlace(s) externo(s) no copiado(s))."
                if res.external_links_not_copied_count > 0
                else "."
            )
            self._notifier.notify(
                "Respaldo integral creado",
                f"BD + {res.managed_attachments_count} adjunto(s) gestionado(s) verificados en "
                f"'{res.archive_path.name}'{ext_note}",
                NotificationLevel.SUCCESS,
            )

        def _on_err(err: str) -> None:
            self._set_busy(False)
            self._set_error(err)
            self._notifier.notify(
                "Error al respaldar",
                err,
                NotificationLevel.ERROR,
            )

        self._worker_pool.submit(_do_backup, on_success=_on_ok, on_error=_on_err)

    @Slot(str)
    def restoreBackupFromZip(self, zip_url_or_path: str) -> None:
        """Restaura un respaldo integral ZIP (BD + adjuntos + config) con verificacion y rollback (A4-09)."""
        raw = zip_url_or_path.strip()
        if not raw or self.busy:
            return
        qurl = QUrl(raw)
        zip_path = Path(qurl.toLocalFile()) if qurl.isLocalFile() else Path(raw)

        self._set_busy(True)
        try:
            if self._on_restore_backup_callback is not None:
                manifest = self._on_restore_backup_callback(zip_path)
            else:
                manifest = restore_integral_backup_zip(
                    zip_path=zip_path,
                    target_db_path=self._paths.db_file,
                    target_attachments_dir=self._paths.attachments_dir,
                    target_config_path=self._paths.config_file,
                )
            fresh = self._config_manager.load()
            self._config = fresh
            if self._on_reset_callback is not None:
                self._on_reset_callback(fresh)
            self.settingsChanged.emit()
            if self._event_bus is not None:
                self._event_bus.publish(
                    DomainEvent(
                        name="settings.backup_restored",
                        payload={"zip_name": zip_path.name},
                    )
                )
            att_count = len(manifest.get("managed_attachments", []))
            self._notifier.notify(
                "Respaldo restaurado",
                f"Se restauraron la base de datos y {att_count} adjunto(s) gestionado(s) desde "
                f"'{zip_path.name}'.",
                NotificationLevel.SUCCESS,
            )
        except Exception as exc:
            self._set_error(str(exc))
            self._notifier.notify(
                "Error al restaurar respaldo",
                f"{exc} Se conservó intacto el estado anterior.",
                NotificationLevel.ERROR,
            )
        finally:
            self._set_busy(False)

    @Slot(bool)
    def setMinimizeToTrayOnClose(self, enabled: bool) -> None:
        val = bool(enabled)
        if self._config.notifications.minimize_to_tray_on_close == val:
            return
        self._config.notifications.minimize_to_tray_on_close = val
        self._config_manager.save(self._config)
        self.settingsChanged.emit()
        if self._event_bus is not None:
            self._event_bus.publish(DomainEvent(name="settings.notifications_updated", payload={}))

    @Slot(bool)
    def setDesktopRemindersEnabled(self, enabled: bool) -> None:
        val = bool(enabled)
        if self._config.notifications.desktop_reminders_enabled == val:
            return
        self._config.notifications.desktop_reminders_enabled = val
        self._config_manager.save(self._config)
        self.settingsChanged.emit()
        if self._event_bus is not None:
            self._event_bus.publish(DomainEvent(name="settings.notifications_updated", payload={}))

    @Slot(int)
    def setReminderLeadMinutes(self, minutes: int) -> None:
        clamped = max(1, min(120, int(minutes)))
        if self._config.notifications.reminder_lead_minutes == clamped:
            return
        self._config.notifications.reminder_lead_minutes = clamped
        self._config_manager.save(self._config)
        self.settingsChanged.emit()
        if self._event_bus is not None:
            self._event_bus.publish(DomainEvent(name="settings.notifications_updated", payload={}))

    @Slot(bool)
    def setNotificationsPaused(self, paused: bool) -> None:
        val = bool(paused)
        if self._config.notifications.notifications_paused == val:
            return
        self._config.notifications.notifications_paused = val
        self._config_manager.save(self._config)
        self.settingsChanged.emit()
        if self._event_bus is not None:
            self._event_bus.publish(DomainEvent(name="settings.notifications_updated", payload={}))

    @Slot()
    def resetToDefaults(self) -> None:
        """Restaura `nexora_config.json` a defaults conservando respaldo .bak."""
        fresh = self._config_manager.reset_to_defaults()
        self._config = fresh
        if self._on_reset_callback is not None:
            self._on_reset_callback(fresh)
        self.settingsChanged.emit()
        self._notifier.notify(
            "Configuración restablecida",
            "Se restauraron los valores predeterminados y se guardó respaldo.",
            NotificationLevel.WARNING,
        )
