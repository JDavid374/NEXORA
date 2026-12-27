"""Enrutador tipado para navegacion entre modulos principales de NEXORA."""

from __future__ import annotations

import logging

from PySide6.QtCore import Property, QObject, Signal, Slot

from nexora.domain.enums.domain_enums import ModuleId
from nexora.infrastructure.configuration.manager import ConfigManager
from nexora.infrastructure.configuration.schema import NexoraConfig

logger = logging.getLogger(__name__)

_MODULE_TITLES: dict[ModuleId, str] = {
    ModuleId.DASHBOARD: "Dashboard",
    ModuleId.PLANNER: "Planner",
    ModuleId.TASKS: "Tasks",
    ModuleId.SYNC: "Sync",
    ModuleId.INTELLIGENCE: "Intelligence",
    ModuleId.SETTINGS: "Configuración",
}


class AppRouter(QObject):
    """Administra el modulo activo, historial de navegacion (retroceso) y sub-pestanas."""

    currentModuleChanged = Signal()
    navigationHistoryChanged = Signal()

    def __init__(
        self,
        config: NexoraConfig,
        config_manager: ConfigManager,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._config = config
        self._config_manager = config_manager
        # Al iniciar en frio tras cierre completo, abre siempre en Dashboard.
        # Durante la sesion (incluido segundo plano / bandeja), conserva modulo, pestana y sub-pestana.
        self._current_module: ModuleId = ModuleId.DASHBOARD
        self._module_sub_tabs: dict[str, int] = {}
        self._history: list[tuple[ModuleId, dict[str, int]]] = []

    @Property(str, notify=currentModuleChanged)
    def currentModule(self) -> str:
        return str(self._current_module.value)

    @Property(str, notify=currentModuleChanged)
    def currentTitle(self) -> str:
        return _MODULE_TITLES[self._current_module]

    @Property(bool, notify=navigationHistoryChanged)
    def canGoBack(self) -> bool:
        return len(self._history) > 0

    @Property(str, notify=navigationHistoryChanged)
    def backLabel(self) -> str:
        if not self._history:
            return ""
        prev_mod = self._history[-1][0]
        return f"← {_MODULE_TITLES[prev_mod]}"

    @Slot(str)
    def navigate(self, module_id: str) -> None:
        try:
            target = ModuleId(module_id)
        except ValueError:
            logger.warning("Intento de navegacion a modulo inexistente: %r", module_id)
            return
        if target == self._current_module:
            return
        self._history.append((self._current_module, dict(self._module_sub_tabs)))
        if len(self._history) > 30:
            self._history.pop(0)
        self._current_module = target
        self._config.window.last_module = target
        self._config_manager.save(self._config)
        self.currentModuleChanged.emit()
        self.navigationHistoryChanged.emit()

    @Slot()
    def goBack(self) -> None:
        """Regresa al modulo y sub-pestana inmediatamente anteriores en el historial de la sesion."""
        if not self._history:
            return
        prev_mod, prev_tabs = self._history.pop()
        self._module_sub_tabs = dict(prev_tabs)
        self._current_module = prev_mod
        self._config.window.last_module = prev_mod
        self._config_manager.save(self._config)
        self.currentModuleChanged.emit()
        self.navigationHistoryChanged.emit()

    @Slot(str, result=int)
    def getSubTab(self, module_key: str) -> int:
        """Devuelve la ultima sub-pestana activa de un modulo durante la sesion."""
        return int(self._module_sub_tabs.get(str(module_key), 0))

    @Slot(str, int)
    def setSubTab(self, module_key: str, tab_index: int) -> None:
        """Recuerda la sub-pestana activa de un modulo mientras la app esta abierta."""
        self._module_sub_tabs[str(module_key)] = max(0, int(tab_index))

    def reload_from_config(self, config: NexoraConfig) -> None:
        self._config = config
        self._history.clear()
        self.navigationHistoryChanged.emit()
        if self._current_module != config.window.last_module:
            self._current_module = config.window.last_module
            self.currentModuleChanged.emit()
