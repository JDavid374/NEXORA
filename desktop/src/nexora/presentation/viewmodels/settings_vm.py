"""ViewModel de la pantalla de Configuracion general de Fase 0."""

from __future__ import annotations

import contextlib
import subprocess
import sys
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from PySide6.QtCore import Property, QObject, QTimer, QUrl, Signal, Slot

from nexora import __version__
from nexora.application.services.event_bus import DomainEvent, EventBus
from nexora.application.use_cases.settings.storage_management import (
    ClearSafeCacheUseCase,
    GetStorageSummaryUseCase,
)
from nexora.domain.entities.storage import CacheCleanupResult, StorageSummary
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
from nexora.infrastructure.system.storage_inspector import LocalStorageInspector
from nexora.infrastructure.system.windows_autostart import set_windows_autostart
from nexora.infrastructure.updates.github_updater import (
    GitHubReleasesUpdater,
    ReleaseInfo,
    UpdateCheckResult,
)
from nexora.presentation.viewmodels.base_viewmodel import BaseViewModel, WorkerPool


class SettingsViewModel(BaseViewModel):
    """Gestiona preferencias de apariencia, carga diaria, rutas, respaldos y actualizaciones."""

    settingsChanged = Signal()
    updatesStateChanged = Signal()
    updateDialogRequested = Signal()
    storageChanged = Signal()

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
        get_storage_summary_uc: GetStorageSummaryUseCase | None = None,
        clear_safe_cache_uc: ClearSafeCacheUseCase | None = None,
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
        if get_storage_summary_uc is None or clear_safe_cache_uc is None:
            default_inspector = LocalStorageInspector(paths)
            self._get_storage_summary_uc = (
                get_storage_summary_uc
                if get_storage_summary_uc is not None
                else GetStorageSummaryUseCase(default_inspector)
            )
            self._clear_safe_cache_uc = (
                clear_safe_cache_uc
                if clear_safe_cache_uc is not None
                else ClearSafeCacheUseCase(default_inspector)
            )
        else:
            self._get_storage_summary_uc = get_storage_summary_uc
            self._clear_safe_cache_uc = clear_safe_cache_uc

        self._storage_loading = False
        self._storage_cleaning = False
        self._storage_loaded = False
        self._shutting_down = False
        self._storage_view: dict[str, Any] = {
            "categories": [],
            "totalBytes": 0,
            "totalLabel": "0 B",
            "totalFiles": 0,
            "diskTotalBytes": 0,
            "diskTotalLabel": "0 B",
            "diskAvailableBytes": 0,
            "diskAvailableLabel": "0 B",
            "diskPath": str(paths.data_dir),
            "nexoraDiskSharePercent": 0.0,
            "inaccessibleEntries": 0,
            "warnings": [],
            "cleanableCacheBytes": 0,
            "cleanableCacheFiles": 0,
            "cleanableCacheLabel": "0 B",
        }
        self._updater = GitHubReleasesUpdater()
        self._checking_updates = False
        self._downloading_update = False
        self._preparing_installer = False
        self._update_stage = "idle"
        self._update_error_message = ""
        self._update_download_progress = 0
        self._latest_release: ReleaseInfo | None = None
        self._update_available = False
        self._spawned_updater_proc: subprocess.Popen[Any] | None = None

        # B) Temporizador de comprobacion PERIODICA durante la ejecucion (respeta auto_check_enabled,
        #    last_check_utc y check_interval_days sin interferir con la comprobacion obligatoria de inicio).
        self._periodic_update_timer = QTimer(self)
        self._periodic_update_timer.setInterval(3_600_000)  # Evalua cada 60 min si toca revision periodica
        self._periodic_update_timer.timeout.connect(self.runPeriodicUpdateCheckIfDue)
        self._periodic_update_timer.start()

        # Monitor ligero del proceso del instalador durante la transicion (OBS-04, creacion perezosa)
        self._updater_proc_timer: QTimer | None = None

    def _ensure_updater_proc_timer(self) -> QTimer:
        if self._updater_proc_timer is None:
            timer = QTimer(self)
            timer.setInterval(800)
            timer.timeout.connect(self._poll_spawned_updater)
            self._updater_proc_timer = timer
        return self._updater_proc_timer

    def stop_background_tasks(self) -> None:
        """Detiene el temporizador periodico de actualizaciones antes del cierre del contenedor."""
        self._shutting_down = True
        self._periodic_update_timer.stop()
        with contextlib.suppress(RuntimeError, TypeError):
            self._periodic_update_timer.timeout.disconnect(self.runPeriodicUpdateCheckIfDue)
        if self._updater_proc_timer is not None:
            self._updater_proc_timer.stop()
            with contextlib.suppress(RuntimeError, TypeError):
                self._updater_proc_timer.timeout.disconnect(self._poll_spawned_updater)
            self._updater_proc_timer = None
        self._spawned_updater_proc = None
        self._on_reset_callback = None
        self._on_restore_backup_callback = None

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
            if self._storage_loaded:
                self.refreshStorageUsage()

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

    @Property(bool, notify=settingsChanged)
    def startWithWindows(self) -> bool:
        return bool(self._config.notifications.start_with_windows)

    @Slot(bool)
    def setStartWithWindows(self, enabled: bool) -> None:
        val = bool(enabled)
        if self._config.notifications.start_with_windows == val:
            return
        ok = set_windows_autostart(val)
        if sys.platform == "win32" and not ok:
            self._notifier.notify(
                "No se pudo cambiar el inicio automático",
                "Windows no permitió actualizar la clave de inicio del usuario.",
                NotificationLevel.WARNING,
            )
            return
        self._config.notifications.start_with_windows = val
        self._config_manager.save(self._config)
        self.settingsChanged.emit()
        self._notifier.notify(
            "Inicio con Windows actualizado",
            (
                "NEXORA se iniciará automáticamente al encender el equipo."
                if val
                else "Inicio automático con Windows desactivado."
            ),
            NotificationLevel.SUCCESS,
        )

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

    @Property(str, constant=True)
    def appVersion(self) -> str:
        return __version__

    @Property(bool, notify=settingsChanged)
    def autoUpdateCheckEnabled(self) -> bool:
        return bool(self._config.updates.auto_check_enabled)

    @Property(bool, notify=updatesStateChanged)
    def checkingUpdates(self) -> bool:
        return self._checking_updates

    @Property(bool, notify=updatesStateChanged)
    def downloadingUpdate(self) -> bool:
        return self._downloading_update

    @Property(bool, notify=updatesStateChanged)
    def preparingInstaller(self) -> bool:
        return self._preparing_installer

    @Property(bool, notify=updatesStateChanged)
    def updateBusy(self) -> bool:
        return self._downloading_update or self._preparing_installer

    @Property(str, notify=updatesStateChanged)
    def updateActionLabel(self) -> str:
        if self._downloading_update:
            return "Descargando..."
        if self._preparing_installer:
            return "Iniciando instalador..."
        return "Actualizar ahora"

    @Property(str, notify=updatesStateChanged)
    def updateStage(self) -> str:
        return self._update_stage

    @Property(str, notify=updatesStateChanged)
    def updateStageLabel(self) -> str:
        if self._update_stage == "downloading":
            return f"Descargando nueva versión ({self._update_download_progress}%)..."
        if self._update_stage == "verifying":
            return "Verificando integridad de seguridad (SHA-256)..."
        if self._update_stage == "preparing":
            return "Integridad verificada. Iniciando el instalador de NEXORA..."
        if self._update_stage == "error":
            return self._update_error_message or "No se pudo completar la actualización."
        return ""

    @Property(str, notify=updatesStateChanged)
    def updateErrorMessage(self) -> str:
        return self._update_error_message

    @Property(int, notify=updatesStateChanged)
    def updateDownloadProgress(self) -> int:
        return self._update_download_progress

    @Property(bool, notify=updatesStateChanged)
    def updateAvailable(self) -> bool:
        return self._update_available

    @Property(str, notify=updatesStateChanged)
    def latestVersionLabel(self) -> str:
        return self._latest_release.version if self._latest_release is not None else ""

    @Property(str, notify=updatesStateChanged)
    def latestReleaseNotes(self) -> str:
        return self._latest_release.release_notes if self._latest_release is not None else ""

    @Slot(bool)
    def setAutoUpdateCheckEnabled(self, enabled: bool) -> None:
        val = bool(enabled)
        if self._config.updates.auto_check_enabled == val:
            return
        self._config.updates.auto_check_enabled = val
        self._config_manager.save(self._config)
        self.settingsChanged.emit()

    def apply_startup_update_result(
        self,
        result: UpdateCheckResult,
        *,
        open_dialog: bool = True,
    ) -> None:
        """Aplica el resultado de la comprobacion obligatoria de inicio sin alterar `last_check_utc` periodico."""
        if not result.checked or self._checking_updates or self._downloading_update or self._preparing_installer:
            return
        self._latest_release = result.latest_release
        self._update_available = bool(result.update_available and result.latest_release is not None)
        self.updatesStateChanged.emit()
        if self._update_available and open_dialog:
            self.updateDialogRequested.emit()

    @Slot(result=bool)
    def runPeriodicUpdateCheckIfDue(self, now_utc: datetime | None = None) -> bool:
        """Ejecuta la comprobacion PERIODICA si esta habilitada, vencida y no hay otra consulta activa."""
        if self._checking_updates or self._downloading_update or self._preparing_installer:
            return False
        if not self._updater.should_check_automatically(self._config.updates, now_utc=now_utc):
            return False

        self._checking_updates = True
        self.updatesStateChanged.emit()

        def _work() -> UpdateCheckResult:
            return self._updater.check_for_updates(
                current_version=__version__,
                skipped_version=self._config.updates.skipped_version,
                ignore_skipped=False,
                timeout_seconds=4.0,
            )

        def _on_ok(res: UpdateCheckResult) -> None:
            self._checking_updates = False
            if res.checked:
                self._config.updates.last_check_utc = datetime.now(UTC).isoformat()
                self._config_manager.save(self._config)
                self._latest_release = res.latest_release
                self._update_available = bool(
                    res.update_available and res.latest_release is not None
                )
            self.updatesStateChanged.emit()
            if self._update_available and res.latest_release is not None:
                self.updateDialogRequested.emit()

        def _on_err(_err: str) -> None:
            self._checking_updates = False
            self.updatesStateChanged.emit()

        self._worker_pool.submit(_work, on_success=_on_ok, on_error=_on_err)
        return True

    @Slot()
    def checkForUpdatesNow(self) -> None:
        """Comprueba manualmente si hay una nueva version `desktop-v*` en GitHub Releases."""
        if self._checking_updates or self._downloading_update or self._preparing_installer:
            return
        self._checking_updates = True
        self.updatesStateChanged.emit()

        def _work() -> UpdateCheckResult:
            return self._updater.check_for_updates(
                current_version=__version__,
                skipped_version=self._config.updates.skipped_version,
                ignore_skipped=True,
                timeout_seconds=5.0,
            )

        def _on_ok(res: UpdateCheckResult) -> None:
            self._checking_updates = False
            if res.checked:
                self._config.updates.last_check_utc = datetime.now(UTC).isoformat()
                self._config_manager.save(self._config)
            self._latest_release = res.latest_release
            self._update_available = bool(res.update_available and res.latest_release is not None)
            self.updatesStateChanged.emit()

            if self._update_available and res.latest_release is not None:
                self.updateDialogRequested.emit()
            elif res.checked:
                self._notifier.notify(
                    "NEXORA está al día",
                    f"Ya tienes instalada la versión más reciente (v{__version__}).",
                    NotificationLevel.SUCCESS,
                )
            else:
                self._notifier.notify(
                    "No se pudo comprobar actualizaciones",
                    res.error_message or "Revisa tu conexión a internet e inténtalo de nuevo.",
                    NotificationLevel.WARNING,
                )

        def _on_err(err: str) -> None:
            self._checking_updates = False
            self.updatesStateChanged.emit()
            self._notifier.notify(
                "No se pudo comprobar actualizaciones",
                err,
                NotificationLevel.WARNING,
            )

        self._worker_pool.submit(_work, on_success=_on_ok, on_error=_on_err)

    @Slot()
    def skipUpdateVersion(self) -> None:
        """Omite la version anunciada actualmente para no volver a insistir en el arranque."""
        if self._latest_release is None or self._downloading_update or self._preparing_installer:
            return
        self._config.updates.skipped_version = self._latest_release.version
        self._config_manager.save(self._config)
        self._update_available = False
        self.updatesStateChanged.emit()

    def _poll_spawned_updater(self) -> None:
        """Detecta si el instalador lanzado termino sin cerrar NEXORA (cancelacion o error)."""
        proc = self._spawned_updater_proc
        if proc is None:
            if self._updater_proc_timer is not None:
                self._updater_proc_timer.stop()
            return
        rc = proc.poll() if hasattr(proc, "poll") else None
        if rc is None:
            return
        if self._updater_proc_timer is not None:
            self._updater_proc_timer.stop()
        self._spawned_updater_proc = None
        if rc != 0:
            err_msg = (
                f"El instalador se cerró inesperadamente (código {rc}). Puedes intentarlo de nuevo."
            )
            self._preparing_installer = False
            self._update_download_progress = 0
            self._update_stage = "error"
            self._update_error_message = err_msg
            self.updatesStateChanged.emit()
            self._notifier.notify(
                "No se pudo iniciar el actualizador",
                err_msg,
                NotificationLevel.ERROR,
            )
        elif self._preparing_installer:
            self._preparing_installer = False
            self._update_download_progress = 0
            self._update_stage = "idle"
            self._update_error_message = ""
            self.updatesStateChanged.emit()

    @Slot()
    def downloadAndLaunchUpdater(self) -> None:
        """Descarga el instalador, verifica SHA-256 y transiciona a `NEXORA-Updater.exe` sin duplicados."""
        release = self._latest_release
        if release is None or self._downloading_update or self._preparing_installer:
            return
        self._downloading_update = True
        self._preparing_installer = False
        self._update_stage = "downloading"
        self._update_error_message = ""
        self._update_download_progress = 0
        self.updatesStateChanged.emit()

        target_dir = self._paths.data_dir / "updates"

        def _work() -> tuple[Path, str]:
            path = self._updater.download_and_verify_installer(
                release,
                target_dir,
                progress_callback=lambda pct: self._set_dl_progress(pct),
            )
            expected = self._updater.fetch_expected_sha256(release)
            return path, expected

        def _on_ok(result: tuple[Path, str]) -> None:
            installer_path, expected_sha = result
            self._downloading_update = False
            self._preparing_installer = True
            self._update_stage = "preparing"
            self._update_error_message = ""
            self._update_download_progress = 100
            self.updatesStateChanged.emit()
            launched = self._spawn_updater_process(
                mode="update",
                installer_path=installer_path,
                expected_sha=expected_sha,
                version=release.version,
            )
            if not launched:
                self._preparing_installer = False
                self._update_stage = "error"
                self._update_error_message = (
                    "No se pudo iniciar el instalador de NEXORA. Inténtalo de nuevo."
                )
                self._update_download_progress = 0
                self.updatesStateChanged.emit()
            elif self._spawned_updater_proc is not None and hasattr(
                self._spawned_updater_proc, "poll"
            ):
                self._ensure_updater_proc_timer().start()

        def _on_err(err: str) -> None:
            self._downloading_update = False
            self._preparing_installer = False
            self._update_stage = "error"
            self._update_error_message = err
            self._update_download_progress = 0
            self.updatesStateChanged.emit()
            self._notifier.notify(
                "No se pudo descargar la actualización",
                err,
                NotificationLevel.ERROR,
            )

        self._worker_pool.submit(_work, on_success=_on_ok, on_error=_on_err)

    def _set_dl_progress(self, pct: int) -> None:
        clamped = max(0, min(100, int(pct)))
        self._update_download_progress = clamped
        if self._downloading_update:
            self._update_stage = "verifying" if clamped >= 99 else "downloading"
        self.updatesStateChanged.emit()

    def _spawn_updater_process(
        self,
        *,
        mode: str,
        installer_path: Path | None = None,
        expected_sha: str = "",
        version: str = "",
    ) -> bool:
        """Lanza el instalador/actualizador grafico o el modulo Python equivalente en desarrollo."""
        if getattr(sys, "frozen", False):
            exe_dir = Path(sys.executable).resolve().parent
            if (
                mode == "update"
                and installer_path is not None
                and installer_path.is_file()
                and installer_path.suffix.lower() == ".exe"
            ):
                # Lanzar directamente el NEXORA-Setup.exe descargado fuera de `{app}` para que
                # Inno Setup no cierre el actualizador mientras reemplaza `{app}` y reinicie NEXORA.exe.
                cmd = [
                    str(installer_path),
                    "--mode",
                    "update",
                    "--install-dir",
                    str(exe_dir),
                ]
                if version:
                    cmd.extend(["--version", version])
                try:
                    self._spawned_updater_proc = subprocess.Popen(cmd)
                    return True
                except OSError as exc:
                    self._spawned_updater_proc = None
                    self._notifier.notify(
                        "No se pudo iniciar el actualizador",
                        str(exc),
                        NotificationLevel.ERROR,
                    )
                    return False

            updater_exe = exe_dir / "NEXORA-Updater.exe"
            if not updater_exe.is_file():
                self._notifier.notify(
                    "Asistente no encontrado",
                    "No se encontró NEXORA-Updater.exe junto a la aplicación.",
                    NotificationLevel.ERROR,
                )
                return False
            cmd = [str(updater_exe), "--mode", mode, "--install-dir", str(exe_dir)]
        else:
            cmd = [sys.executable, "-m", "nexora.updater.app", "--mode", mode]

        if installer_path is not None:
            cmd.extend(["--installer", str(installer_path)])
        if expected_sha:
            cmd.extend(["--expected-sha256", expected_sha])
        if version:
            cmd.extend(["--version", version])

        try:
            proc = subprocess.Popen(cmd)
            if mode == "update":
                self._spawned_updater_proc = proc
            return True
        except OSError as exc:
            if mode == "update":
                self._spawned_updater_proc = None
            self._notifier.notify(
                "No se pudo iniciar el asistente",
                str(exc),
                NotificationLevel.ERROR,
            )
            return False

    @Slot()
    def launchUninstaller(self) -> None:
        """Abre la ventana propia de desinstalacion de NEXORA (punto de entrada desde Configuracion)."""
        if self._spawn_updater_process(mode="uninstall"):
            self._notifier.notify(
                "Abriendo desinstalador",
                "Se abrió el asistente de desinstalación de NEXORA.",
                NotificationLevel.INFO,
            )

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

    # --- Gestion e informacion de almacenamiento real (v1.4.6) ---

    @Property(bool, notify=storageChanged)
    def storageLoading(self) -> bool:
        return self._storage_loading

    @Property(bool, notify=storageChanged)
    def storageCleaning(self) -> bool:
        return self._storage_cleaning

    @Property(bool, notify=storageChanged)
    def storageLoaded(self) -> bool:
        return self._storage_loaded

    @Property(list, notify=storageChanged)
    def storageCategories(self) -> list[dict[str, Any]]:
        return list(self._storage_view.get("categories", []))

    @Property(float, notify=storageChanged)
    def storageTotalBytes(self) -> float:
        return float(self._storage_view.get("totalBytes", 0))

    @Property(str, notify=storageChanged)
    def storageTotalLabel(self) -> str:
        return str(self._storage_view.get("totalLabel", "0 B"))

    @Property(int, notify=storageChanged)
    def storageTotalFiles(self) -> int:
        return int(self._storage_view.get("totalFiles", 0))

    @Property(float, notify=storageChanged)
    def storageAvailableBytes(self) -> float:
        return float(self._storage_view.get("diskAvailableBytes", 0))

    @Property(str, notify=storageChanged)
    def storageAvailableLabel(self) -> str:
        return str(self._storage_view.get("diskAvailableLabel", "0 B"))

    @Property(str, notify=storageChanged)
    def storageDiskTotalLabel(self) -> str:
        return str(self._storage_view.get("diskTotalLabel", "0 B"))

    @Property(str, notify=storageChanged)
    def storageDiskPath(self) -> str:
        return str(self._storage_view.get("diskPath", ""))

    @Property(float, notify=storageChanged)
    def storageNexoraDiskSharePercent(self) -> float:
        return float(self._storage_view.get("nexoraDiskSharePercent", 0.0))

    @Property(int, notify=storageChanged)
    def storageInaccessibleEntries(self) -> int:
        return int(self._storage_view.get("inaccessibleEntries", 0))

    @Property(list, notify=storageChanged)
    def storageWarnings(self) -> list[str]:
        return list(self._storage_view.get("warnings", []))

    @Property(float, notify=storageChanged)
    def storageCleanableCacheBytes(self) -> float:
        return float(self._storage_view.get("cleanableCacheBytes", 0))

    @Property(int, notify=storageChanged)
    def storageCleanableCacheFiles(self) -> int:
        return int(self._storage_view.get("cleanableCacheFiles", 0))

    @Property(str, notify=storageChanged)
    def storageCleanableCacheLabel(self) -> str:
        return str(self._storage_view.get("cleanableCacheLabel", "0 B"))

    @Slot()
    def refreshStorageUsage(self) -> None:
        """Calcula en segundo plano el almacenamiento real de NEXORA sin bloquear la UI."""
        if self._storage_loading or self._shutting_down or self._worker_pool.is_shutting_down:
            return
        self._storage_loading = True
        self.storageChanged.emit()

        def _work() -> StorageSummary:
            return self._get_storage_summary_uc.execute()

        def _on_ok(summary: StorageSummary) -> None:
            if self._shutting_down:
                return
            self._storage_loading = False
            self._storage_loaded = True
            self._storage_view = summary.to_view_dict()
            self.storageChanged.emit()

        def _on_err(err: str) -> None:
            if self._shutting_down:
                return
            self._storage_loading = False
            warnings = list(self._storage_view.get("warnings", []))
            warnings.append(f"No se pudo completar el cálculo de almacenamiento: {err}")
            self._storage_view = {**self._storage_view, "warnings": warnings}
            self.storageChanged.emit()
            self._notifier.notify(
                "Error al consultar almacenamiento",
                err,
                NotificationLevel.WARNING,
            )

        self._worker_pool.submit(_work, on_success=_on_ok, on_error=_on_err)

    @Slot()
    def clearSafeCache(self) -> None:
        """Limpia únicamente caché temporal regenerable tras confirmación explícita del usuario."""
        if self._storage_cleaning or self._storage_loading:
            return
        self._storage_cleaning = True
        self.storageChanged.emit()

        def _work() -> CacheCleanupResult:
            return self._clear_safe_cache_uc.execute()

        def _on_ok(result: CacheCleanupResult) -> None:
            self._storage_cleaning = False
            self.storageChanged.emit()
            if result.removed_files > 0:
                msg = (
                    f"Se liberaron {result.freed_label} ({result.removed_files} archivo(s) temporal(es))."
                )
                if result.failed_entries > 0:
                    msg += f" {result.failed_entries} elemento(s) no pudieron eliminarse por estar en uso."
                self._notifier.notify(
                    "Caché temporal limpiada",
                    msg,
                    NotificationLevel.SUCCESS if result.failed_entries == 0 else NotificationLevel.WARNING,
                )
            elif result.failed_entries > 0:
                self._notifier.notify(
                    "Caché parcialmente en uso",
                    f"{result.failed_entries} elemento(s) temporal(es) no pudieron eliminarse.",
                    NotificationLevel.WARNING,
                )
            else:
                self._notifier.notify(
                    "Caché ya limpia",
                    "No se encontraron archivos temporales pendientes por limpiar.",
                    NotificationLevel.INFO,
                )
            self.refreshStorageUsage()

        def _on_err(err: str) -> None:
            self._storage_cleaning = False
            self.storageChanged.emit()
            self._notifier.notify(
                "No se pudo limpiar la caché temporal",
                err,
                NotificationLevel.ERROR,
            )

        self._worker_pool.submit(_work, on_success=_on_ok, on_error=_on_err)
