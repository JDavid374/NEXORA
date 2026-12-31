"""ViewModel del shell principal: ventana maximizada/centrada, sidebar, toast, carga y cierre seguro."""

from __future__ import annotations

import contextlib
import logging
from collections.abc import Callable
from datetime import datetime
from zoneinfo import ZoneInfo

from PySide6.QtCore import Property, QObject, QTimer, QUrl, Signal, Slot

from nexora import __app_name__, __slogan__, __version__
from nexora.domain.enums.domain_enums import NotificationLevel
from nexora.infrastructure.configuration.manager import ConfigManager
from nexora.infrastructure.configuration.paths import AppPaths
from nexora.infrastructure.configuration.schema import NexoraConfig
from nexora.infrastructure.notifications.in_app_notifier import InAppNotifier
from nexora.presentation.viewmodels.base_viewmodel import BaseViewModel, WorkerPool

logger = logging.getLogger(__name__)


class AppShellViewModel(BaseViewModel):
    """Expone estado global de ventana, branding, toasts, overlay de carga y cierre controlado."""

    windowStateChanged = Signal()
    sidebarCollapsedChanged = Signal()
    assisgoDrawerOpenChanged = Signal()
    loadingStateChanged = Signal()
    clockChanged = Signal()
    toastRequested = Signal(str, str, str)
    trayStateChanged = Signal()
    minimizeToTrayRequested = Signal()
    tutorialsChanged = Signal()
    tutorialRequested = Signal(str)

    _TUTORIAL_MODULES: frozenset[str] = frozenset(
        {
            "dashboard",
            "planner",
            "planner_historical",
            "planner_builder",
            "planner_results",
            "tasks",
            "tasks_plan",
            "sync",
            "intelligence",
            "settings",
            "assisgo",
        }
    )

    def __init__(
        self,
        config: NexoraConfig,
        config_manager: ConfigManager,
        paths: AppPaths,
        notifier: InAppNotifier,
        worker_pool: WorkerPool,
        shutdown_callback: Callable[[], None] | None = None,
        dev_ephemeral: bool = False,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(worker_pool=worker_pool, parent=parent)
        self._config = config
        self._config_manager = config_manager
        self._paths = paths
        self._notifier = notifier
        self._shutdown_callback = shutdown_callback
        self._dev_ephemeral = dev_ephemeral

        self._loading_visible = False
        self._loading_message = ""
        self._loading_progress = -1
        self._tray_available = False
        self._initial_window_visible = True

        self._save_timer = QTimer(self)
        self._save_timer.setSingleShot(True)
        self._save_timer.setInterval(300)
        self._save_timer.timeout.connect(self._flush_window_config)

        self._now_formatted: str = self._format_current_datetime()
        self._clock_timer = QTimer(self)
        self._clock_timer.setInterval(1000)
        self._clock_timer.timeout.connect(self._tick_clock)
        self._clock_timer.start()

        self._notifier.register_listener(self._on_in_app_notification)

    def _format_current_datetime(self) -> str:
        tz = ZoneInfo(self._config.locale.timezone)
        return datetime.now(tz).strftime("%d/%m/%Y · %H:%M:%S")

    def _tick_clock(self) -> None:
        fresh = self._format_current_datetime()
        if fresh != self._now_formatted:
            self._now_formatted = fresh
            self.clockChanged.emit()

    def _on_in_app_notification(
        self, title: str, message: str, level: NotificationLevel
    ) -> None:
        self.toastRequested.emit(title, message, str(level.value))

    def _flush_window_config(self) -> None:
        self._config_manager.save(self._config)

    # --- Metadatos y branding ---

    @Property(str, constant=True)
    def appName(self) -> str:
        return __app_name__

    @Property(str, constant=True)
    def appVersion(self) -> str:
        return __version__

    @Property(str, constant=True)
    def appSlogan(self) -> str:
        return __slogan__

    @Property(bool, constant=True)
    def devEphemeral(self) -> bool:
        return self._dev_ephemeral

    @Property(str, constant=True)
    def windowTitle(self) -> str:
        if self._dev_ephemeral:
            return f"{__app_name__} [DEV · SIN PERSISTENCIA] — {__slogan__}"
        return f"{__app_name__} — {__slogan__}"

    @Property(str, constant=True)
    def brandingLogoUrl(self) -> str:
        logo = self._paths.branding_dir / "Logotipo NEXORA.png"
        return QUrl.fromLocalFile(str(logo)).toString() if logo.exists() else ""

    @Property(str, constant=True)
    def brandingIconUrl(self) -> str:
        icon = self._paths.branding_dir / "nexora.png"
        return QUrl.fromLocalFile(str(icon)).toString() if icon.exists() else ""

    @Property(str, notify=clockChanged)
    def todayFormatted(self) -> str:
        return self._now_formatted

    # --- Geometria de ventana y paneles ---

    @Property(int, notify=windowStateChanged)
    def windowWidth(self) -> int:
        return int(self._config.window.width)

    @Property(int, notify=windowStateChanged)
    def windowHeight(self) -> int:
        return int(self._config.window.height)

    @Property(int, notify=windowStateChanged)
    def windowX(self) -> int:
        return int(self._config.window.x) if self._config.window.x is not None else -1

    @Property(int, notify=windowStateChanged)
    def windowY(self) -> int:
        return int(self._config.window.y) if self._config.window.y is not None else -1

    @Property(bool, notify=windowStateChanged)
    def hasCustomPosition(self) -> bool:
        return self._config.window.x is not None and self._config.window.y is not None

    @Property(bool, notify=windowStateChanged)
    def windowMaximized(self) -> bool:
        return bool(self._config.window.maximized)

    @Slot(int, int, int, int, bool)
    def updateWindowGeometry(
        self, x: int, y: int, width: int, height: int, maximized: bool
    ) -> None:
        """Persiste modo maximizado y geometria normal sin sobrescribir tamanos al maximizar."""
        changed = False
        if self._config.window.maximized != maximized:
            self._config.window.maximized = maximized
            changed = True

        if (
            not maximized
            and width >= 960
            and height >= 600
            and (
                self._config.window.width != width
                or self._config.window.height != height
                or self._config.window.x != x
                or self._config.window.y != y
            )
        ):
            self._config.window.width = width
            self._config.window.height = height
            self._config.window.x = x
            self._config.window.y = y
            changed = True

        if changed:
            self._save_timer.start()

    @Property(bool, notify=sidebarCollapsedChanged)
    def sidebarCollapsed(self) -> bool:
        return bool(self._config.window.sidebar_collapsed)

    @Slot()
    def toggleSidebar(self) -> None:
        self._config.window.sidebar_collapsed = not self._config.window.sidebar_collapsed
        self._config_manager.save(self._config)
        self.sidebarCollapsedChanged.emit()

    @Slot(bool)
    def setSidebarCollapsed(self, collapsed: bool) -> None:
        if self._config.window.sidebar_collapsed == collapsed:
            return
        self._config.window.sidebar_collapsed = collapsed
        self._config_manager.save(self._config)
        self.sidebarCollapsedChanged.emit()

    @Property(bool, notify=assisgoDrawerOpenChanged)
    def assisgoDrawerOpen(self) -> bool:
        return bool(self._config.window.assisgo_drawer_open)

    @Slot()
    def toggleAssisGoDrawer(self) -> None:
        self._config.window.assisgo_drawer_open = not self._config.window.assisgo_drawer_open
        self._config_manager.save(self._config)
        self.assisgoDrawerOpenChanged.emit()

    # --- Overlay global de carga ---

    @Property(bool, notify=loadingStateChanged)
    def loadingVisible(self) -> bool:
        return self._loading_visible

    @Property(str, notify=loadingStateChanged)
    def loadingMessage(self) -> str:
        return self._loading_message

    @Property(int, notify=loadingStateChanged)
    def loadingProgress(self) -> int:
        return self._loading_progress

    @Slot(str, int)
    def showLoading(self, message: str, progress: int = -1) -> None:
        self._loading_visible = True
        self._loading_message = message
        self._loading_progress = progress
        self.loadingStateChanged.emit()

    @Slot()
    def hideLoading(self) -> None:
        self._loading_visible = False
        self._loading_message = ""
        self._loading_progress = -1
        self.loadingStateChanged.emit()

    @Property(bool, notify=windowStateChanged)
    def initialWindowVisible(self) -> bool:
        return self._initial_window_visible

    def set_initial_window_visible(self, visible: bool) -> None:
        val = bool(visible)
        if self._initial_window_visible != val:
            self._initial_window_visible = val
            self.windowStateChanged.emit()

    @Property(bool, notify=trayStateChanged)
    def trayAvailable(self) -> bool:
        return self._tray_available

    @Property(bool, notify=trayStateChanged)
    def minimizeToTrayOnClose(self) -> bool:
        return bool(self._config.notifications.minimize_to_tray_on_close)

    def set_tray_available(self, available: bool) -> None:
        val = bool(available)
        if self._tray_available != val:
            self._tray_available = val
            self.trayStateChanged.emit()

    def notify_tray_settings_changed(self) -> None:
        self.trayStateChanged.emit()

    @Slot()
    def requestMinimizeToTray(self) -> None:
        self.minimizeToTrayRequested.emit()

    @Slot(str, str, str)
    def showToast(self, title: str, message: str = "", level: str = "info") -> None:
        try:
            lvl = NotificationLevel(level)
        except ValueError:
            lvl = NotificationLevel.INFO
        self._notifier.notify(title, message, lvl)

    @Slot(result=bool)
    def consumeExternalShutdownRequest(self) -> bool:
        """Devuelve True si el actualizador/desinstalador solicito cierre limpio sin dialogo."""
        sentinel = self._paths.data_dir / ".external_shutdown"
        if not sentinel.is_file():
            return False
        with contextlib.suppress(OSError):
            sentinel.unlink(missing_ok=True)
        return True

    @Slot()
    def prepareShutdown(self) -> None:
        """Guarda configuracion pendiente y ejecuta liberacion ordenada de recursos."""
        if self._save_timer.isActive():
            self._save_timer.stop()
        self._config_manager.save(self._config)
        if self._shutdown_callback is not None:
            self._shutdown_callback()

    @Slot(str, result=bool)
    def shouldShowTutorial(self, module_key: str) -> bool:
        """Indica si el tutorial del modulo aun no ha sido completado (false en nexora_config.json)."""
        key = module_key.strip().lower()
        if key not in self._TUTORIAL_MODULES:
            return False
        return not bool(getattr(self._config.tutorials, key, True))

    @Slot(str)
    def requestTutorialIfNeeded(self, tutorial_key: str) -> None:
        """Solicita a la ventana principal mostrar un tutorial/sub-tutorial si aun esta en false."""
        key = tutorial_key.strip().lower()
        if self.shouldShowTutorial(key):
            self.tutorialRequested.emit(key)

    @Slot(str)
    def markTutorialCompleted(self, module_key: str) -> None:
        """Marca el tutorial del modulo como completado (true) y lo guarda en nexora_config.json."""
        key = module_key.strip().lower()
        if key not in self._TUTORIAL_MODULES:
            return
        if bool(getattr(self._config.tutorials, key, False)):
            return
        setattr(self._config.tutorials, key, True)
        self._config_manager.save(self._config)
        self.tutorialsChanged.emit()

    @Slot()
    def resetAllTutorials(self) -> None:
        """Restablece todos los tutoriales a false para volver a mostrarlos al entrar a cada modulo."""
        for key in self._TUTORIAL_MODULES:
            setattr(self._config.tutorials, key, False)
        self._config_manager.save(self._config)
        self.tutorialsChanged.emit()
        self._notifier.notify(
            "Tutoriales reiniciados",
            "Volverás a ver la guía interactiva la próxima vez que entres a cada sección.",
            NotificationLevel.INFO,
        )

    def reload_from_config(self, config: NexoraConfig) -> None:
        self._config = config
        self.windowStateChanged.emit()
        self.sidebarCollapsedChanged.emit()
        self.assisgoDrawerOpenChanged.emit()
        self.trayStateChanged.emit()
        self.tutorialsChanged.emit()
