"""Controlador nativo de Bandeja del Sistema (QSystemTrayIcon) para ejecucion en segundo plano."""

from __future__ import annotations

import logging

from PySide6.QtCore import QObject, Signal
from PySide6.QtGui import QAction, QIcon
from PySide6.QtWidgets import QApplication, QMenu, QSystemTrayIcon

logger = logging.getLogger("nexora.presentation.tray")


class SystemTrayController(QObject):
    """Administra el icono en la bandeja del sistema, menu contextual y notificaciones nativas."""

    restoreRequested = Signal()
    togglePauseRequested = Signal()
    quitRequested = Signal()

    def __init__(
        self,
        *,
        app_icon: QIcon,
        tooltip: str = "NEXORA — Everything in sync.",
        notifications_paused: bool = False,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._tray: QSystemTrayIcon | None = None
        self._menu: QMenu | None = None
        self._pause_action: QAction | None = None
        self._notifications_paused = bool(notifications_paused)
        self._minimized_hint_shown = False

        app = QApplication.instance()
        if not isinstance(app, QApplication) or not QSystemTrayIcon.isSystemTrayAvailable():
            return

        tray = QSystemTrayIcon(app_icon, self)
        tray.setToolTip(tooltip)

        menu = QMenu()
        open_action = QAction("Abrir NEXORA", menu)
        open_action.triggered.connect(self.restoreRequested.emit)
        menu.addAction(open_action)

        pause_action = QAction(self._pause_label(), menu)
        pause_action.triggered.connect(self.togglePauseRequested.emit)
        menu.addAction(pause_action)

        menu.addSeparator()

        quit_action = QAction("Salir de NEXORA", menu)
        quit_action.triggered.connect(self.quitRequested.emit)
        menu.addAction(quit_action)

        tray.setContextMenu(menu)
        tray.activated.connect(self._on_activated)
        tray.show()

        self._tray = tray
        self._menu = menu
        self._pause_action = pause_action

    @property
    def is_available(self) -> bool:
        return self._tray is not None

    def _pause_label(self) -> str:
        return "Reanudar notificaciones" if self._notifications_paused else "Pausar notificaciones"

    def set_notifications_paused(self, paused: bool) -> None:
        self._notifications_paused = bool(paused)
        if self._pause_action is not None:
            self._pause_action.setText(self._pause_label())

    def _on_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason in (
            QSystemTrayIcon.ActivationReason.Trigger,
            QSystemTrayIcon.ActivationReason.DoubleClick,
        ):
            self.restoreRequested.emit()

    def show_desktop_notification(
        self,
        title: str,
        message: str,
        *,
        duration_ms: int = 6000,
        is_error: bool = False,
    ) -> bool:
        if self._tray is None or not self._tray.isVisible():
            return False
        icon = (
            QSystemTrayIcon.MessageIcon.Warning
            if is_error
            else QSystemTrayIcon.MessageIcon.Information
        )
        self._tray.showMessage(
            title,
            message,
            icon,
            max(2000, int(duration_ms)),
        )
        return True

    def notify_minimized_once(self) -> None:
        if not self._minimized_hint_shown:
            self._minimized_hint_shown = True
            self.show_desktop_notification(
                "NEXORA en segundo plano",
                "La aplicación sigue activa en la bandeja del sistema para enviarte recordatorios.",
                duration_ms=4500,
            )

    def cleanup(self) -> None:
        if self._tray is not None:
            try:
                self._tray.hide()
                self._tray.deleteLater()
            except Exception as exc:
                logger.debug("Error menor limpiando QSystemTrayIcon: %s", exc)
            self._tray = None
        if self._menu is not None:
            self._menu.deleteLater()
            self._menu = None
