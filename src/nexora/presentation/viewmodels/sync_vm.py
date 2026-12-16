"""ViewModel MVVM del modulo Sync (Fase 6 — v1.2: Suscripciones ICS HTTPS, centro .ics e historial)."""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlparse
from zoneinfo import ZoneInfo

from PySide6.QtCore import Property, QObject, QTimer, QUrl, Signal, Slot
from PySide6.QtGui import QDesktopServices

from nexora.application.dto.calendar_dto import ImportIcsCommand, ImportIcsResult
from nexora.application.dto.sync_dto import (
    AddIcsSubscriptionCommand,
    DeleteIcsSubscriptionCommand,
    DeleteIcsSubscriptionResult,
    ExportIcsCommand,
    ExportIcsResult,
    SyncAllSubscriptionsResult,
    SyncSubscriptionResult,
    UpdateIcsSubscriptionCommand,
    UpsertNotificationPrefCommand,
)
from nexora.application.use_cases.calendar.import_ics_calendar import ImportIcsCalendarUseCase
from nexora.application.use_cases.sync.export_ics_calendar import ExportIcsCalendarUseCase
from nexora.application.use_cases.sync.manage_ics_subscriptions import (
    SYNC_COMPLETED_EVENT,
    SYNC_CONNECTION_UPDATED_EVENT,
    ManageIcsSubscriptionsUseCase,
)
from nexora.application.use_cases.sync.sync_ics_subscriptions import SyncIcsSubscriptionsUseCase
from nexora.domain.entities.sync import SuscripcionCalendario, SyncOverviewSummary
from nexora.domain.enums.domain_enums import (
    NotificationChannel,
    NotificationLevel,
    SyncConnectionStatus,
    SyncProvider,
)
from nexora.infrastructure.configuration.manager import ConfigManager
from nexora.infrastructure.configuration.paths import AppPaths
from nexora.infrastructure.configuration.schema import NexoraConfig
from nexora.infrastructure.logging.logger_config import redact_secrets
from nexora.infrastructure.notifications.in_app_notifier import InAppNotifier
from nexora.infrastructure.persistence.repositories.uow import SqlAlchemyUnitOfWork
from nexora.presentation.qt_event_bridge import QtEventBusBridge
from nexora.presentation.viewmodels.app_shell_vm import AppShellViewModel
from nexora.presentation.viewmodels.base_viewmodel import BaseViewModel, WorkerPool

_PROVIDER_LABELS: dict[str, str] = {
    SyncProvider.GOOGLE_ICAL.value: "Google Calendar",
    SyncProvider.OUTLOOK_ICAL.value: "Outlook / Microsoft 365",
    SyncProvider.APPLE_ICAL.value: "Apple iCloud",
    SyncProvider.ICS_URL.value: "Enlace iCal (.ics)",
}

_STATUS_LABELS: dict[str, str] = {
    SyncConnectionStatus.ACTIVA.value: "Activa",
    SyncConnectionStatus.PAUSADA.value: "Pausada",
    SyncConnectionStatus.ERROR.value: "Error",
}


def _resolve_local_path(file_url_or_path: str) -> Path:
    raw = file_url_or_path.strip()
    if raw.lower().startswith("file://"):
        parsed = urlparse(raw)
        path_str = unquote(parsed.path)
        if len(path_str) >= 3 and path_str[0] == "/" and path_str[2] == ":":
            path_str = path_str[1:]
        return Path(path_str)
    return Path(raw)


def _format_dt_local(dt: datetime | None, tz_name: str) -> str:
    if dt is None:
        return "Nunca"
    try:
        return dt.astimezone(ZoneInfo(tz_name)).strftime("%d/%m/%Y %H:%M")
    except Exception:
        return dt.strftime("%d/%m/%Y %H:%M")


class SyncViewModel(BaseViewModel):
    """Expone suscripciones iCalendar HTTPS, eventos externos, centro .ics e historial."""

    syncChanged = Signal()

    def __init__(
        self,
        *,
        uow_factory: Callable[[], SqlAlchemyUnitOfWork],
        subscription_uc: ManageIcsSubscriptionsUseCase,
        sync_uc: SyncIcsSubscriptionsUseCase,
        import_ics_uc: ImportIcsCalendarUseCase,
        export_ics_uc: ExportIcsCalendarUseCase,
        config_manager: ConfigManager,
        config_getter: Callable[[], NexoraConfig],
        paths: AppPaths,
        event_bus: QtEventBusBridge,
        shell_vm: AppShellViewModel,
        notifier: InAppNotifier,
        worker_pool: WorkerPool,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(worker_pool=worker_pool, parent=parent)
        self._uow_factory = uow_factory
        self._sub_uc = subscription_uc
        self._sync_uc = sync_uc
        self._import_ics_uc = import_ics_uc
        self._export_ics_uc = export_ics_uc
        self._config_manager = config_manager
        self._config_getter = config_getter
        self._paths = paths
        self._event_bus = event_bus
        self._shell_vm = shell_vm
        self._notifier = notifier

        self._summary = SyncOverviewSummary()
        self._subscriptions: list[dict[str, Any]] = []
        self._external_events: list[dict[str, Any]] = []
        self._history: list[dict[str, Any]] = []
        self._last_sync_label: str = "Nunca"

        self._auto_timer = QTimer(self)
        self._auto_timer.timeout.connect(self._on_auto_sync_tick)

        self._event_bus.subscribe(SYNC_CONNECTION_UPDATED_EVENT, lambda _e: self.refreshAll())
        self._event_bus.subscribe(SYNC_COMPLETED_EVENT, lambda _e: self.refreshAll())

        self.refreshAll()

    def _cfg(self) -> NexoraConfig:
        return self._config_getter()

    def _sync_auto_timer(self) -> None:
        cfg = self._cfg()
        should_run = bool(cfg.sync.auto_sync_enabled) and self._summary.active_subscriptions > 0
        interval_ms = max(5, int(cfg.sync.auto_sync_interval_minutes)) * 60 * 1000
        if should_run:
            if self._auto_timer.interval() != interval_ms:
                self._auto_timer.setInterval(interval_ms)
            if not self._auto_timer.isActive():
                self._auto_timer.start()
        elif self._auto_timer.isActive():
            self._auto_timer.stop()

    def stop_background_tasks(self) -> None:
        if self._auto_timer.isActive():
            self._auto_timer.stop()

    def _on_auto_sync_tick(self) -> None:
        if self.busy or self._summary.active_subscriptions <= 0:
            return
        self._run_sync_all(trigger="automatico", silent_on_success=True)

    # --- Propiedades reactivas ---

    @Property(bool, notify=syncChanged)
    def hasActiveSubscriptions(self) -> bool:
        return self._summary.active_subscriptions > 0

    @Property(bool, notify=syncChanged)
    def hasErrorSubscriptions(self) -> bool:
        return self._summary.error_subscriptions > 0

    @Property(int, notify=syncChanged)
    def activeSubscriptionCount(self) -> int:
        return self._summary.active_subscriptions

    @Property(int, notify=syncChanged)
    def totalExternalEventsCount(self) -> int:
        return self._summary.total_external_events

    @Property(str, notify=syncChanged)
    def lastSyncLabel(self) -> str:
        return self._last_sync_label

    @Property(bool, notify=syncChanged)
    def autoSyncEnabled(self) -> bool:
        return bool(self._cfg().sync.auto_sync_enabled)

    @Property(int, notify=syncChanged)
    def autoSyncIntervalMinutes(self) -> int:
        return int(self._cfg().sync.auto_sync_interval_minutes)

    @Property(int, notify=syncChanged)
    def defaultReminderMinutes(self) -> int:
        return int(self._cfg().notifications.default_reminder_minutes)

    @Property("QVariantMap", notify=syncChanged)  # type: ignore[arg-type]
    def summary(self) -> dict[str, int]:
        s = self._summary
        return {
            "total_subscriptions": s.total_subscriptions,
            "active_subscriptions": s.active_subscriptions,
            "paused_subscriptions": s.paused_subscriptions,
            "error_subscriptions": s.error_subscriptions,
            "total_external_events": s.total_external_events,
        }

    @Property("QVariantList", notify=syncChanged)  # type: ignore[arg-type]
    def subscriptions(self) -> list[dict[str, Any]]:
        return self._subscriptions

    @Property("QVariantList", notify=syncChanged)  # type: ignore[arg-type]
    def externalEvents(self) -> list[dict[str, Any]]:
        return self._external_events

    @Property("QVariantList", notify=syncChanged)  # type: ignore[arg-type]
    def history(self) -> list[dict[str, Any]]:
        return self._history

    @Property(str, notify=syncChanged)
    def dashboardStatusBadge(self) -> str:
        if self._summary.error_subscriptions > 0:
            return f"Sync · {self._summary.error_subscriptions} con error"
        if self._summary.active_subscriptions > 0:
            return f"Sync · {self._summary.active_subscriptions} calendario(s)"
        return "Sync · Sin suscripciones"

    @Property(str, notify=syncChanged)
    def dashboardStatusSummary(self) -> str:
        if self._summary.error_subscriptions > 0:
            return (
                f"{self._summary.error_subscriptions} suscripción(es) reportan error · "
                f"{self._summary.total_external_events} eventos externos activos."
            )
        if self._summary.active_subscriptions > 0:
            return (
                f"{self._summary.active_subscriptions} calendario(s) conectado(s) por enlace .ics · "
                f"{self._summary.total_external_events} bloque(s) externos · Última sync: {self._last_sync_label}"
            )
        return "Conecta Google, Outlook o Apple iCloud pegando tu enlace iCal (.ics) o exporta tu agenda en 1 clic."

    # --- Refresco ---

    @Slot()
    def refreshAll(self) -> None:
        tz_name = self._cfg().locale.timezone
        with self._uow_factory() as uow:
            subs = uow.sync_repo.list_subscriptions()
            self._summary = uow.sync_repo.summarize_overview()
            ext_events = uow.calendar_repo.list_external_sync_events()
            runs = uow.sync_repo.list_sync_runs(limit=40)

        sub_by_id: dict[int, SuscripcionCalendario] = {
            int(s.id): s for s in subs if s.id is not None
        }
        count_by_sub: dict[int, int] = {}
        for ev in ext_events:
            if ev.referencia_entidad_id is not None:
                sid = int(ev.referencia_entidad_id)
                count_by_sub[sid] = count_by_sub.get(sid, 0) + 1

        latest_sync: datetime | None = None
        serialized_subs: list[dict[str, Any]] = []
        for s in subs:
            if s.last_sync_at is not None and (latest_sync is None or s.last_sync_at > latest_sync):
                latest_sync = s.last_sync_at
            sid = int(s.id or -1)
            serialized_subs.append(
                {
                    "id": sid,
                    "nombre": s.nombre,
                    "proveedor": s.proveedor.value,
                    "proveedor_label": _PROVIDER_LABELS.get(s.proveedor.value, s.proveedor.value),
                    "url_masked": s.url_masked,
                    "color_hex": s.color_hex,
                    "habilitada": s.habilitada,
                    "estado": s.estado.value,
                    "estado_label": _STATUS_LABELS.get(s.estado.value, s.estado.value),
                    "last_error": s.last_error,
                    "last_sync_label": _format_dt_local(s.last_sync_at, tz_name),
                    "events_count": count_by_sub.get(sid, 0),
                }
            )
        self._subscriptions = serialized_subs
        self._last_sync_label = _format_dt_local(latest_sync, tz_name)

        tz = ZoneInfo(tz_name)
        serialized_ext: list[dict[str, Any]] = []
        for ev in ext_events[:150]:
            s_loc = ev.inicio_utc.astimezone(tz)
            e_loc = ev.fin_utc.astimezone(tz)
            when = (
                s_loc.strftime("%d/%m/%Y · Todo el día")
                if ev.todo_el_dia
                else f"{s_loc.strftime('%d/%m/%Y %H:%M')}–{e_loc.strftime('%H:%M')}"
            )
            src_sub = sub_by_id.get(int(ev.referencia_entidad_id or -1))
            serialized_ext.append(
                {
                    "id": int(ev.id or -1),
                    "titulo": ev.titulo,
                    "cuando": when,
                    "ubicacion": ev.ubicacion_texto,
                    "fuente": src_sub.nombre if src_sub is not None else "Calendario externo",
                    "color_hex": ev.color_hex or (src_sub.color_hex if src_sub else "#475569"),
                    "bloquea": ev.bloquea_disponibilidad,
                    "recurrente": bool(ev.recurrencia_rrule),
                }
            )
        self._external_events = serialized_ext

        serialized_runs: list[dict[str, Any]] = []
        for r in runs:
            try:
                errs = json.loads(r.detalle_errores_json) if r.detalle_errores_json else []
                if not isinstance(errs, list):
                    errs = []
            except json.JSONDecodeError:
                errs = []
            src_sub = sub_by_id.get(int(r.conexion_id))
            serialized_runs.append(
                {
                    "id": int(r.id or -1),
                    "suscripcion_nombre": src_sub.nombre if src_sub else f"Suscripción #{r.conexion_id}",
                    "tipo_disparo": r.tipo_disparo,
                    "iniciado_label": _format_dt_local(r.iniciado_at, tz_name),
                    "estado": r.estado.value,
                    "creados": r.creados,
                    "actualizados": r.actualizados,
                    "eliminados": r.eliminados,
                    "rechazados": r.rechazados,
                    "omitidos": r.omitidos,
                    "errores": [str(e) for e in errs],
                    "error_count": len(errs),
                }
            )
        self._history = serialized_runs

        self._sync_auto_timer()
        self.syncChanged.emit()

    # --- Acciones de suscripciones ---

    @Slot(str, str, str, str)
    def addSubscription(self, nombre: str, proveedor: str, url: str, color_hex: str) -> None:
        if self.busy:
            return
        prov_enum: SyncProvider | None = None
        if proveedor.strip():
            try:
                prov_enum = SyncProvider(proveedor.strip().lower())
            except ValueError:
                prov_enum = None

        try:
            created = self._sub_uc.add_subscription(
                AddIcsSubscriptionCommand(
                    nombre=nombre.strip(),
                    url=url.strip(),
                    proveedor=prov_enum,
                    color_hex=color_hex.strip() or "#0E7490",
                )
            )
        except Exception as exc:
            self._notifier.notify(
                "Enlace iCal inválido",
                redact_secrets(str(exc)),
                NotificationLevel.ERROR,
            )
            return

        assert created.id is not None
        self.refreshAll()
        # Sincronizar inmediatamente para validar conectividad y traer los bloques externos
        self.syncSubscription(int(created.id))

    @Slot(int, bool)
    def toggleSubscriptionEnabled(self, subscription_id: int, enabled: bool) -> None:
        try:
            self._sub_uc.update_subscription(
                UpdateIcsSubscriptionCommand(
                    subscription_id=int(subscription_id),
                    habilitada=bool(enabled),
                )
            )
            self.refreshAll()
        except Exception as exc:
            self._notifier.notify("Error actualizando suscripción", str(exc), NotificationLevel.ERROR)

    @Slot(int, bool)
    def deleteSubscription(self, subscription_id: int, remove_local_events: bool = True) -> None:
        if self.busy:
            return
        try:
            res: DeleteIcsSubscriptionResult = self._sub_uc.delete_subscription(
                DeleteIcsSubscriptionCommand(
                    subscription_id=int(subscription_id),
                    remove_local_events=bool(remove_local_events),
                )
            )
            self.refreshAll()
            if res.deleted:
                self._notifier.notify(
                    "Suscripción eliminada",
                    f"Enlace borrado del almacén seguro · {res.removed_local_events} bloque(s) externos retirados.",
                    NotificationLevel.INFO,
                )
        except Exception as exc:
            self._notifier.notify("Error eliminando suscripción", str(exc), NotificationLevel.ERROR)

    @Slot(int)
    def syncSubscription(self, subscription_id: int) -> None:
        if self.busy or int(subscription_id) < 0:
            return
        self._set_busy(True)
        self._shell_vm.showLoading("Sincronizando calendario externo (.ics)...", -1)
        tz_name = self._cfg().locale.timezone
        sid = int(subscription_id)

        def _work() -> SyncSubscriptionResult:
            return self._sync_uc.sync_subscription(sid, trigger="manual", timezone_name=tz_name)

        def _on_ok(res: SyncSubscriptionResult) -> None:
            self._set_busy(False)
            self._shell_vm.hideLoading()
            self.refreshAll()
            r = res.run
            if r.estado.value == "failed":
                self._notifier.notify(
                    f"Error sincronizando «{res.subscription.nombre}»",
                    res.subscription.last_error or "No se pudo leer el enlace .ics.",
                    NotificationLevel.ERROR,
                )
            elif res.not_modified:
                self._notifier.notify(
                    f"«{res.subscription.nombre}» al día",
                    "Sin cambios desde la última sincronización (HTTP 304).",
                    NotificationLevel.INFO,
                )
            else:
                rej = f" · {r.rechazados} omitido(s)/inválido(s)" if r.rechazados else ""
                self._notifier.notify(
                    f"«{res.subscription.nombre}» sincronizado",
                    f"+{r.creados} creados · ~{r.actualizados} actualizados · -{r.eliminados} eliminados{rej}.",
                    NotificationLevel.WARNING if r.rechazados else NotificationLevel.SUCCESS,
                )

        def _on_err(err: str) -> None:
            self._set_busy(False)
            self._shell_vm.hideLoading()
            self.refreshAll()
            self._notifier.notify("Error al sincronizar", redact_secrets(err), NotificationLevel.ERROR)

        self._worker_pool.submit(_work, on_success=_on_ok, on_error=_on_err)

    @Slot()
    def syncAllNow(self) -> None:
        if self.busy:
            return
        if self._summary.active_subscriptions == 0 and self._summary.error_subscriptions == 0:
            self._notifier.notify(
                "Sin calendarios activos",
                "Agrega al menos un enlace iCal (.ics) en la pestaña Conexiones para sincronizar.",
                NotificationLevel.INFO,
            )
            return
        self._run_sync_all(trigger="manual", silent_on_success=False)

    def _run_sync_all(self, *, trigger: str, silent_on_success: bool) -> None:
        self._set_busy(True)
        if not silent_on_success:
            self._shell_vm.showLoading("Sincronizando calendarios suscritos...", -1)
        tz_name = self._cfg().locale.timezone

        def _work() -> SyncAllSubscriptionsResult:
            return self._sync_uc.sync_all_active(trigger=trigger, timezone_name=tz_name)

        def _on_ok(res: SyncAllSubscriptionsResult) -> None:
            self._set_busy(False)
            if not silent_on_success:
                self._shell_vm.hideLoading()
            self.refreshAll()
            if res.total_errors > 0:
                self._notifier.notify(
                    "Sincronización finalizada con errores",
                    f"{len(res.results)} calendario(s) revisados · {res.total_errors} con error · "
                    f"+{res.total_created} creados · ~{res.total_updated} actualizados.",
                    NotificationLevel.WARNING,
                )
            elif not silent_on_success:
                self._notifier.notify(
                    "Calendarios sincronizados",
                    f"{len(res.results)} calendario(s) · +{res.total_created} creados · "
                    f"~{res.total_updated} actualizados · -{res.total_deleted} eliminados · "
                    f"{res.total_not_modified} sin cambios.",
                    NotificationLevel.SUCCESS,
                )

        def _on_err(err: str) -> None:
            self._set_busy(False)
            if not silent_on_success:
                self._shell_vm.hideLoading()
            self.refreshAll()
            self._notifier.notify("Error en sincronización", redact_secrets(err), NotificationLevel.ERROR)

        self._worker_pool.submit(_work, on_success=_on_ok, on_error=_on_err)

    # --- Preferencias ---

    @Slot(bool, int, int)
    def updateSyncPreferences(
        self,
        auto_sync_enabled: bool,
        auto_sync_interval_minutes: int,
        default_reminder_minutes: int,
    ) -> None:
        try:
            live_cfg = self._cfg()
            live_cfg.sync.auto_sync_enabled = bool(auto_sync_enabled)
            live_cfg.sync.auto_sync_interval_minutes = max(5, min(1440, int(auto_sync_interval_minutes)))
            live_cfg.notifications.default_reminder_minutes = max(
                0, min(1440, int(default_reminder_minutes))
            )
            self._config_manager.save(live_cfg)
            self._sync_auto_timer()
            self.syncChanged.emit()
            self._notifier.notify(
                "Preferencias guardadas",
                "Actualización automática y recordatorios VALARM actualizados.",
                NotificationLevel.SUCCESS,
            )
        except Exception as exc:
            self._notifier.notify("Error guardando preferencias", str(exc), NotificationLevel.ERROR)

    # --- Centro ICS (Importar / Exportar / Abrir en Calendario del sistema) ---

    @Slot(str)
    def importIcsFile(self, file_url_or_path: str) -> None:
        if self.busy or not file_url_or_path.strip():
            return
        local_path = _resolve_local_path(file_url_or_path)
        self._set_busy(True)
        tz_name = self._cfg().locale.timezone

        def _work() -> ImportIcsResult:
            return self._import_ics_uc.execute(
                ImportIcsCommand(ics_path=local_path, timezone_name=tz_name)
            )

        def _on_ok(res: ImportIcsResult) -> None:
            self._set_busy(False)
            rej = f" · {res.rejected_count} rechazado(s)" if res.rejected_count else ""
            self._notifier.notify(
                f"ICS importado ({res.file_name})",
                f"{res.created_count} creado(s), {res.updated_count} actualizado(s){rej}.",
                NotificationLevel.WARNING if res.rejected_count else NotificationLevel.SUCCESS,
            )

        def _on_err(err: str) -> None:
            self._set_busy(False)
            self._notifier.notify("Error importando ICS", err, NotificationLevel.ERROR)

        self._worker_pool.submit(_work, on_success=_on_ok, on_error=_on_err)

    @Slot(result=str)
    def suggestedExportIcsFilename(self) -> str:
        """Nombre predeterminado sugerido al exportar el calendario .ics."""
        return "Mi Calendario - NEXORA.ics"

    @Slot(str, bool, bool, bool, bool, int)
    def exportIcsFile(
        self,
        file_url_or_path: str,
        include_classes: bool,
        include_work_sessions: bool,
        include_personal: bool,
        include_deadlines: bool,
        days_ahead: int = 150,
    ) -> None:
        if self.busy or not file_url_or_path.strip():
            return
        dest = _resolve_local_path(file_url_or_path)
        if dest.suffix.lower() != ".ics":
            dest = dest.with_suffix(".ics")
        self._run_export_ics(
            dest=dest,
            include_classes=include_classes,
            include_work_sessions=include_work_sessions,
            include_personal=include_personal,
            include_deadlines=include_deadlines,
            days_ahead=days_ahead,
            open_in_system=False,
        )

    @Slot(bool, bool, bool, bool, int)
    def openExportedIcsInSystemCalendar(
        self,
        include_classes: bool,
        include_work_sessions: bool,
        include_personal: bool,
        include_deadlines: bool,
        days_ahead: int = 150,
    ) -> None:
        if self.busy:
            return
        dest = self._paths.exports_dir / "Mi Calendario - NEXORA.ics"
        self._run_export_ics(
            dest=dest,
            include_classes=include_classes,
            include_work_sessions=include_work_sessions,
            include_personal=include_personal,
            include_deadlines=include_deadlines,
            days_ahead=days_ahead,
            open_in_system=True,
        )

    def _run_export_ics(
        self,
        *,
        dest: Path,
        include_classes: bool,
        include_work_sessions: bool,
        include_personal: bool,
        include_deadlines: bool,
        days_ahead: int,
        open_in_system: bool,
    ) -> None:
        cfg = self._cfg()
        self._set_busy(True)
        cmd = ExportIcsCommand(
            destination=dest,
            timezone_name=cfg.locale.timezone,
            include_classes=bool(include_classes),
            include_work_sessions=bool(include_work_sessions),
            include_personal=bool(include_personal),
            include_deadlines=bool(include_deadlines),
            default_reminder_minutes=int(cfg.notifications.default_reminder_minutes),
            lookahead_days=max(7, min(365, int(days_ahead))),
        )

        def _work() -> ExportIcsResult:
            return self._export_ics_uc.execute(cmd)

        def _on_ok(res: ExportIcsResult) -> None:
            self._set_busy(False)
            if open_in_system:
                QDesktopServices.openUrl(QUrl.fromLocalFile(str(res.file_path)))
                self._notifier.notify(
                    "Abriendo en tu calendario",
                    f"Se exportaron {res.exported_count} evento(s) con recordatorios VALARM en {res.file_path.name}.",
                    NotificationLevel.SUCCESS,
                )
            else:
                self._notifier.notify(
                    "Archivo .ics exportado",
                    f"{res.exported_count} evento(s) guardados en {res.file_path.name} "
                    "(con VTIMEZONE y recordatorios VALARM).",
                    NotificationLevel.SUCCESS,
                )

        def _on_err(err: str) -> None:
            self._set_busy(False)
            self._notifier.notify("Error exportando ICS", err, NotificationLevel.ERROR)

        self._worker_pool.submit(_work, on_success=_on_ok, on_error=_on_err)

    # --- Overrides individuales de recordatorios ---

    @Slot(str, int, bool, int, str)
    def saveNotificationOverride(
        self,
        entidad_tipo: str,
        entidad_id: int,
        habilitada: bool,
        anticipacion_min: int,
        canal: str,
    ) -> None:
        try:
            self._sub_uc.upsert_notification_pref(
                UpsertNotificationPrefCommand(
                    entidad_tipo=entidad_tipo.strip().lower(),
                    entidad_id=int(entidad_id),
                    habilitada=bool(habilitada),
                    anticipacion_min=int(anticipacion_min),
                    canal=NotificationChannel(canal.strip().lower()),
                )
            )
            self.refreshAll()
        except Exception as exc:
            self._notifier.notify("Error en recordatorio", str(exc), NotificationLevel.ERROR)
