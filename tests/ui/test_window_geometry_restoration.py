"""Pruebas de regresion O03-H07: restauracion de estado maximizado/normal y geometria de ventana."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QUICK_CONTROLS_STYLE", "Basic")

from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication, QWindow
from PySide6.QtQml import QQmlApplicationEngine

from nexora.bootstrap import build_app_container, wire_qml_engine
from nexora.infrastructure.configuration.manager import ConfigManager
from nexora.infrastructure.configuration.schema import WindowConfig
from nexora.main import apply_saved_window_geometry
from tests.conftest import teardown_qml_session


class _RecordingWindow:
    """Doble instrumentado con interfaz QWindow para verificar orden exacto de operaciones Win32-safe."""

    def __init__(
        self,
        *,
        visible: bool,
        visibility: QWindow.Visibility,
        window_state: Qt.WindowState,
    ) -> None:
        self._visible = visible
        self._visibility = visibility
        self._window_state = window_state
        self.geometry_rect: tuple[int, int, int, int] | None = None
        self.resized_to: tuple[int, int] | None = None
        self.calls: list[tuple[Any, ...]] = []

    def isVisible(self) -> bool:
        return self._visible

    def visibility(self) -> QWindow.Visibility:
        return self._visibility

    def windowState(self) -> Qt.WindowState:
        return self._window_state

    def setWindowStates(self, state: Qt.WindowState) -> None:
        self.calls.append(("setWindowStates", state))
        self._window_state = state

    def setGeometry(self, x: int, y: int, width: int, height: int) -> None:
        self.calls.append(("setGeometry", x, y, width, height))
        self.geometry_rect = (x, y, width, height)

    def resize(self, width: int, height: int) -> None:
        self.calls.append(("resize", width, height))
        self.resized_to = (width, height)

    def showMaximized(self) -> None:
        self.calls.append(("showMaximized",))
        self._visible = True
        self._visibility = QWindow.Visibility.Maximized
        self._window_state = Qt.WindowState.WindowMaximized

    def showNormal(self) -> None:
        self.calls.append(("showNormal",))
        self._visible = True
        self._visibility = QWindow.Visibility.Windowed
        self._window_state = Qt.WindowState.WindowNoState


def test_o03_h07_startup_already_maximized_never_calls_set_geometry_or_resize() -> None:
    """O03-H07: si Main.qml ya mostro la ventana maximizada, main.py NO debe encogerla con setGeometry."""
    w_cfg = WindowConfig(x=150, y=90, width=1280, height=760, maximized=True)
    win = _RecordingWindow(
        visible=True,
        visibility=QWindow.Visibility.Maximized,
        window_state=Qt.WindowState.WindowMaximized,
    )
    brought: list[object] = []

    apply_saved_window_geometry(
        win,  # type: ignore[arg-type]
        w_cfg,
        maximized=True,
        bring_to_front=brought.append,
    )

    assert win.calls == [], f"No se deben emitir mutaciones sobre ventana ya maximizada: {win.calls}"
    assert win.visibility() == QWindow.Visibility.Maximized
    assert win.windowState() == Qt.WindowState.WindowMaximized
    assert brought == [win]


def test_o03_h07_contradictory_visual_vs_internal_state_triggers_clean_recovery() -> None:
    """Estados contradictorios entre visibility() y windowState() NO se consideran maximizados validos."""
    w_cfg = WindowConfig(x=150, y=90, width=1280, height=760, maximized=True)

    # Caso 1 (escenario exacto de revision): visible + Windowed + bit interno WindowMaximized
    win_windowed_with_max_flag = _RecordingWindow(
        visible=True,
        visibility=QWindow.Visibility.Windowed,
        window_state=Qt.WindowState.WindowMaximized,
    )
    brought_1: list[object] = []
    apply_saved_window_geometry(
        win_windowed_with_max_flag,  # type: ignore[arg-type]
        w_cfg,
        maximized=True,
        bring_to_front=brought_1.append,
    )
    assert win_windowed_with_max_flag.calls == [
        ("setWindowStates", Qt.WindowState.WindowNoState),
        ("setGeometry", 150, 90, 1280, 760),
        ("showMaximized",),
    ]
    assert win_windowed_with_max_flag.visibility() == QWindow.Visibility.Maximized
    assert win_windowed_with_max_flag.windowState() == Qt.WindowState.WindowMaximized
    assert brought_1 == [win_windowed_with_max_flag]

    # Caso 2: visible + visibility=Maximized pero windowState=WindowNoState (incoherencia inversa)
    win_max_vis_no_flag = _RecordingWindow(
        visible=True,
        visibility=QWindow.Visibility.Maximized,
        window_state=Qt.WindowState.WindowNoState,
    )
    brought_2: list[object] = []
    apply_saved_window_geometry(
        win_max_vis_no_flag,  # type: ignore[arg-type]
        w_cfg,
        maximized=True,
        bring_to_front=brought_2.append,
    )
    assert win_max_vis_no_flag.calls == [
        ("setGeometry", 150, 90, 1280, 760),
        ("showMaximized",),
    ]
    assert win_max_vis_no_flag.visibility() == QWindow.Visibility.Maximized
    assert win_max_vis_no_flag.windowState() == Qt.WindowState.WindowMaximized
    assert brought_2 == [win_max_vis_no_flag]

    # Caso 3: visible + Minimized con bit combinado WindowMinimized|WindowMaximized
    win_min_max = _RecordingWindow(
        visible=True,
        visibility=QWindow.Visibility.Minimized,
        window_state=Qt.WindowState.WindowMinimized | Qt.WindowState.WindowMaximized,
    )
    brought_3: list[object] = []
    apply_saved_window_geometry(
        win_min_max,  # type: ignore[arg-type]
        w_cfg,
        maximized=True,
        bring_to_front=brought_3.append,
    )
    assert win_min_max.calls == [
        ("setWindowStates", Qt.WindowState.WindowNoState),
        ("setGeometry", 150, 90, 1280, 760),
        ("showMaximized",),
    ]
    assert win_min_max.visibility() == QWindow.Visibility.Maximized
    assert win_min_max.windowState() == Qt.WindowState.WindowMaximized
    assert brought_3 == [win_min_max]


def test_o03_h07_startup_and_tray_restore_windowed_apply_saved_geometry_cleanly() -> None:
    """Arranque restaurado y restauracion desde bandeja en modo normal aplican geometria sin estado maximizado."""
    w_cfg = WindowConfig(x=160, y=95, width=1280, height=760, maximized=False)
    brought: list[object] = []

    # 1. Arranque restaurado normal con posicion guardada
    win_normal = _RecordingWindow(
        visible=True,
        visibility=QWindow.Visibility.Windowed,
        window_state=Qt.WindowState.WindowNoState,
    )
    apply_saved_window_geometry(
        win_normal,  # type: ignore[arg-type]
        w_cfg,
        maximized=False,
        bring_to_front=brought.append,
    )
    assert win_normal.calls == [
        ("setGeometry", 160, 95, 1280, 760),
        ("showNormal",),
    ]
    assert win_normal.visibility() == QWindow.Visibility.Windowed
    assert win_normal.windowState() == Qt.WindowState.WindowNoState

    # 2. Restauracion desde bandeja (oculta) en estado normal (incluyendo limpieza de maximizado residual)
    win_hidden = _RecordingWindow(
        visible=False,
        visibility=QWindow.Visibility.Hidden,
        window_state=Qt.WindowState.WindowMaximized,
    )
    apply_saved_window_geometry(
        win_hidden,  # type: ignore[arg-type]
        w_cfg,
        maximized=False,
        bring_to_front=brought.append,
    )
    assert win_hidden.calls == [
        ("setWindowStates", Qt.WindowState.WindowNoState),
        ("setGeometry", 160, 95, 1280, 760),
        ("showNormal",),
    ]
    assert win_hidden.isVisible() is True
    assert win_hidden.visibility() == QWindow.Visibility.Windowed
    assert win_hidden.windowState() == Qt.WindowState.WindowNoState

    # 3. Sin posicion x/y guardada: usa resize() + showNormal()
    w_cfg_no_pos = WindowConfig(x=None, y=None, width=1366, height=768, maximized=False)
    win_no_pos = _RecordingWindow(
        visible=False,
        visibility=QWindow.Visibility.Hidden,
        window_state=Qt.WindowState.WindowNoState,
    )
    apply_saved_window_geometry(
        win_no_pos,  # type: ignore[arg-type]
        w_cfg_no_pos,
        maximized=False,
        bring_to_front=brought.append,
    )
    assert win_no_pos.calls == [
        ("resize", 1366, 768),
        ("showNormal",),
    ]
    assert len(brought) == 3


def test_o03_h07_tray_restore_maximized_prepares_normal_geometry_then_maximizes() -> None:
    """Restauracion desde bandeja (oculta) con estado maximizado limpia estado, fija geometria y maximiza."""
    w_cfg = WindowConfig(x=140, y=85, width=1240, height=740, maximized=True)
    win_hidden_max = _RecordingWindow(
        visible=False,
        visibility=QWindow.Visibility.Hidden,
        window_state=Qt.WindowState.WindowMaximized,
    )
    brought: list[object] = []

    apply_saved_window_geometry(
        win_hidden_max,  # type: ignore[arg-type]
        w_cfg,
        maximized=True,
        bring_to_front=brought.append,
    )

    assert win_hidden_max.calls == [
        ("setWindowStates", Qt.WindowState.WindowNoState),
        ("setGeometry", 140, 85, 1240, 740),
        ("showMaximized",),
    ]
    assert win_hidden_max.isVisible() is True
    assert win_hidden_max.visibility() == QWindow.Visibility.Maximized
    assert win_hidden_max.windowState() == Qt.WindowState.WindowMaximized
    assert brought == [win_hidden_max]


def test_o03_h07_real_qwindow_transitions_and_qml_persistence_roundtrip(
    qapp: object,
    tmp_path: Path,
) -> None:
    """Valida transiciones reales en QWindow + persistencia Main.qml/AppShellViewModel sin desincronizacion."""
    _ = qapp
    app = QGuiApplication.instance()
    assert app is not None

    cfg_dir = tmp_path / "cfg"
    data_dir = tmp_path / "data"

    # 1. Sesion 1: guardar geometria normal, maximizar y cerrar (simulando cierre maximizado)
    c1 = build_app_container(config_dir_override=cfg_dir, data_dir_override=data_dir)
    try:
        c1.shell_vm.updateWindowGeometry(180, 110, 1320, 780, False)
        c1.shell_vm.updateWindowGeometry(0, 0, 1920, 1080, True)
        c1.shell_vm.prepareShutdown()
    finally:
        c1.shutdown()

    reloaded = ConfigManager(cfg_dir / "nexora_config.json").load()
    assert reloaded.window.maximized is True
    assert (reloaded.window.x, reloaded.window.y) == (180, 110)
    assert (reloaded.window.width, reloaded.window.height) == (1320, 780)

    # 2. Sesion 2: cargar Main.qml real con maximized=True y ejecutar apply_saved_window_geometry()
    c2 = build_app_container(config_dir_override=cfg_dir, data_dir_override=data_dir)
    engine = QQmlApplicationEngine()
    try:
        wire_qml_engine(engine, c2)
        app.processEvents()
        root_win = engine.rootObjects()[0]
        assert isinstance(root_win, QWindow)
        assert root_win.visibility() == QWindow.Visibility.Maximized

        # Aplicar exactamente el paso de arranque de main.py
        apply_saved_window_geometry(
            root_win,
            c2.config.window,
            maximized=bool(c2.config.window.maximized),
            bring_to_front=lambda _w: None,
        )
        app.processEvents()
        assert root_win.isVisible() is True
        assert root_win.visibility() == QWindow.Visibility.Maximized
        assert bool(root_win.windowState() & Qt.WindowState.WindowMaximized) is True

        # 3. Simular minimizar a bandeja (hide) -> restaurar maximizada
        root_win.hide()
        app.processEvents()
        assert root_win.isVisible() is False

        apply_saved_window_geometry(
            root_win,
            c2.config.window,
            maximized=True,
            bring_to_front=lambda _w: None,
        )
        app.processEvents()
        assert root_win.isVisible() is True
        assert root_win.visibility() == QWindow.Visibility.Maximized

        # 4. Transicion a modo restaurado (normal) -> ocultar -> restaurar en modo normal
        apply_saved_window_geometry(
            root_win,
            c2.config.window,
            maximized=False,
            bring_to_front=lambda _w: None,
        )
        app.processEvents()
        assert root_win.isVisible() is True
        assert root_win.visibility() == QWindow.Visibility.Windowed
        assert not bool(root_win.windowState() & Qt.WindowState.WindowMaximized)

        root_win.hide()
        app.processEvents()
        apply_saved_window_geometry(
            root_win,
            c2.config.window,
            maximized=False,
            bring_to_front=lambda _w: None,
        )
        app.processEvents()
        assert root_win.isVisible() is True
        assert root_win.visibility() == QWindow.Visibility.Windowed

        # Confirmar que la geometria normal previa a la maximizacion sigue intacta en configuracion
        assert (c2.config.window.x, c2.config.window.y) == (180, 110)
        assert (c2.config.window.width, c2.config.window.height) == (1320, 780)
    finally:
        teardown_qml_session(engine, c2)
