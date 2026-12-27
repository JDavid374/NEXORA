"""Controlador reactivo de tema (Sistema / Claro / Oscuro), movimiento y densidad."""

from __future__ import annotations

import logging
from collections.abc import Callable

from PySide6.QtCore import Property, QObject, Qt, Signal, Slot
from PySide6.QtGui import QGuiApplication

from nexora.domain.enums.domain_enums import EffectiveTheme, NotificationLevel, ThemeMode, UiDensity
from nexora.infrastructure.configuration.manager import ConfigManager
from nexora.infrastructure.configuration.schema import NexoraConfig
from nexora.infrastructure.notifications.in_app_notifier import InAppNotifier

logger = logging.getLogger(__name__)


class ThemeController(QObject):
    """Puente entre `QStyleHints.colorSchemeChanged`, `nexora_config.json` y `Theme.qml`."""

    themeModeChanged = Signal()
    effectiveThemeChanged = Signal()
    reducedMotionChanged = Signal()
    uiDensityChanged = Signal()

    def __init__(
        self,
        config: NexoraConfig,
        config_manager: ConfigManager,
        notifier: InAppNotifier | None = None,
        system_scheme_provider: Callable[[], Qt.ColorScheme] | None = None,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._config = config
        self._config_manager = config_manager
        self._notifier = notifier
        self._system_scheme_provider = system_scheme_provider or self._read_qt_color_scheme
        self._effective_theme: EffectiveTheme = self._compute_effective_theme()

        app = QGuiApplication.instance()
        if isinstance(app, QGuiApplication):
            style_hints = app.styleHints()
            if style_hints is not None:
                style_hints.colorSchemeChanged.connect(self._on_system_scheme_changed)

    @staticmethod
    def _read_qt_color_scheme() -> Qt.ColorScheme:
        app = QGuiApplication.instance()
        if isinstance(app, QGuiApplication):
            hints = app.styleHints()
            if hints is not None:
                return hints.colorScheme()
        return Qt.ColorScheme.Light

    def _compute_effective_theme(self) -> EffectiveTheme:
        mode = self._config.appearance.theme
        if mode == ThemeMode.DARK:
            return EffectiveTheme.DARK
        if mode == ThemeMode.LIGHT:
            return EffectiveTheme.LIGHT
        scheme = self._system_scheme_provider()
        if scheme == Qt.ColorScheme.Dark:
            return EffectiveTheme.DARK
        return EffectiveTheme.LIGHT

    def _on_system_scheme_changed(self, _scheme: Qt.ColorScheme) -> None:
        if self._config.appearance.theme != ThemeMode.SYSTEM:
            return
        self._refresh_effective_theme()

    def _refresh_effective_theme(self) -> None:
        new_effective = self._compute_effective_theme()
        if new_effective != self._effective_theme:
            self._effective_theme = new_effective
            self.effectiveThemeChanged.emit()

    @Property(str, notify=themeModeChanged)
    def themeMode(self) -> str:
        return str(self._config.appearance.theme.value)

    @Property(str, notify=effectiveThemeChanged)
    def effectiveTheme(self) -> str:
        return str(self._effective_theme.value)

    @Property(bool, notify=effectiveThemeChanged)
    def isDark(self) -> bool:
        return self._effective_theme == EffectiveTheme.DARK

    @Property(bool, notify=reducedMotionChanged)
    def reducedMotion(self) -> bool:
        return bool(self._config.appearance.reduced_motion)

    @Property(str, notify=uiDensityChanged)
    def uiDensity(self) -> str:
        return str(self._config.appearance.ui_density.value)

    @Slot(str)
    def setThemeMode(self, mode: str) -> None:
        try:
            parsed = ThemeMode(mode)
        except ValueError:
            logger.warning("Modo de tema no reconocido: %r", mode)
            return
        if self._config.appearance.theme == parsed:
            return
        self._config.appearance.theme = parsed
        self._config_manager.save(self._config)
        self.themeModeChanged.emit()
        self._refresh_effective_theme()
        if self._notifier is not None:
            labels = {
                ThemeMode.SYSTEM: "Sistema",
                ThemeMode.LIGHT: "Claro",
                ThemeMode.DARK: "Oscuro",
            }
            self._notifier.notify(
                "Tema actualizado",
                f"Modo visual cambiado a {labels[parsed]}.",
                NotificationLevel.SUCCESS,
            )

    @Slot(bool)
    def setReducedMotion(self, enabled: bool) -> None:
        if self._config.appearance.reduced_motion == enabled:
            return
        self._config.appearance.reduced_motion = enabled
        self._config_manager.save(self._config)
        self.reducedMotionChanged.emit()
        if self._notifier is not None:
            state = "activada" if enabled else "desactivada"
            self._notifier.notify(
                "Animaciones actualizadas",
                f"Reduccion de movimiento {state}.",
                NotificationLevel.INFO,
            )

    @Slot(str)
    def setUiDensity(self, density: str) -> None:
        try:
            parsed = UiDensity(density)
        except ValueError:
            logger.warning("Densidad de interfaz no reconocida: %r", density)
            return
        if self._config.appearance.ui_density == parsed:
            return
        self._config.appearance.ui_density = parsed
        self._config_manager.save(self._config)
        self.uiDensityChanged.emit()
        if self._notifier is not None:
            self._notifier.notify(
                "Densidad actualizada",
                f"Densidad visual ajustada a '{parsed.value}'.",
                NotificationLevel.INFO,
            )

    def reload_from_config(self, config: NexoraConfig) -> None:
        self._config = config
        self.themeModeChanged.emit()
        self.reducedMotionChanged.emit()
        self.uiDensityChanged.emit()
        self._refresh_effective_theme()
