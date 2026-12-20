"""Punto de entrada ejecutable de la aplicacion de escritorio NEXORA."""

from __future__ import annotations

import argparse
import atexit
import logging
import os
import shutil
import sys
import time
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import TYPE_CHECKING

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QGuiApplication, QIcon, QWindow
from PySide6.QtQml import QQmlApplicationEngine, QQmlComponent
from PySide6.QtWidgets import QApplication

from nexora import __app_name__, __version__
from nexora.infrastructure.configuration.paths import resolve_app_paths

if TYPE_CHECKING:
    from nexora.infrastructure.configuration.schema import WindowConfig

logger = logging.getLogger(__name__)


def parse_cli_args(argv: Sequence[str] | None = None) -> tuple[argparse.Namespace, list[str]]:
    """Analiza banderas CLI de NEXORA preservando argumentos de Qt (ej. -platform)."""
    raw_argv = list(sys.argv if argv is None else argv)
    prog = raw_argv[0] if raw_argv else "nexora"
    parser = argparse.ArgumentParser(
        prog="nexora",
        description="NEXORA — Everything in sync.",
    )
    parser.add_argument(
        "--dev-ephemeral",
        "--dev-sandbox",
        action="store_true",
        dest="dev_ephemeral",
        help=(
            "Modo desarrollador aislado sin persistencia real: ejecuta NEXORA en un "
            "entorno temporal (BD, configuracion, logs y credenciales) que se elimina al cerrar."
        ),
    )
    parser.add_argument(
        "--dev-copy-data",
        action="store_true",
        dest="dev_copy_data",
        help=(
            "Solo con --dev-ephemeral: clona en solo lectura la BD y configuracion reales "
            "al entorno temporal para probar sobre datos existentes sin alterarlos."
        ),
    )
    args, qt_extra = parser.parse_known_args(raw_argv[1:])
    if args.dev_copy_data and not args.dev_ephemeral:
        parser.error("--dev-copy-data requiere activar --dev-ephemeral (o --dev-sandbox).")
    return args, [prog, *qt_extra]


def _pump_splash(
    app: QGuiApplication,
    splash: object | None,
    status: str,
    progress: int,
) -> None:
    if splash is not None:
        splash.setProperty("statusText", status)  # type: ignore[attr-defined]
        splash.setProperty("progressValue", progress)  # type: ignore[attr-defined]
    app.processEvents()


def _set_windows_app_user_model_id() -> None:
    """Asigna AppUserModelID explicito en Windows para mostrar el icono propio en la barra de tareas."""
    if sys.platform != "win32":
        return
    try:
        import ctypes

        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("NEXORA.Desktop.App.1")
    except Exception:
        pass


def _load_app_icon(branding_dir: Path) -> QIcon:
    """Carga el icono multi-resolucion (.ico en Windows, con respaldo .png)."""
    ico_path = branding_dir / "nexora.ico"
    png_path = branding_dir / "nexora.png"
    if sys.platform == "win32" and ico_path.exists():
        icon = QIcon(str(ico_path))
        if not icon.isNull():
            return icon
    if png_path.exists():
        return QIcon(str(png_path))
    if ico_path.exists():
        return QIcon(str(ico_path))
    return QIcon()


def bring_window_to_front(win: QWindow) -> None:
    """Eleva y activa la ventana principal (con SetForegroundWindow en Windows)."""
    win.raise_()
    win.requestActivate()
    if sys.platform == "win32":
        try:
            import ctypes

            ctypes.windll.user32.SetForegroundWindow(int(win.winId()))
        except Exception:
            pass


def apply_saved_window_geometry(
    win: QWindow,
    w_cfg: WindowConfig,
    *,
    maximized: bool,
    bring_to_front: Callable[[QWindow], None] = bring_window_to_front,
) -> None:
    """Aplica la geometria y estado guardados sin desincronizar WS_MAXIMIZE en Windows (O03-H07).

    - Si `maximized=True` y la ventana ya esta visible y maximizada (arranque tras Main.qml),
      NO vuelve a invocar `setGeometry()` ni `resize()`, evitando encoger el HWND manteniendo
      el bit nativo `WS_MAXIMIZE=1`.
    - Si `maximized=True` y la ventana esta oculta o no maximizada (restauracion desde bandeja),
      limpia cualquier estado maximizado residual, aplica la geometria normal guardada y llama
      a `showMaximized()`.
    - Si `maximized=False`, asegura estado normal, aplica la geometria guardada y llama a
      `showNormal()`.
    """
    state = win.windowState()
    is_visibly_maximized = bool(
        win.isVisible()
        and win.visibility() == QWindow.Visibility.Maximized
        and bool(state & Qt.WindowState.WindowMaximized)
        and not bool(state & (Qt.WindowState.WindowMinimized | Qt.WindowState.WindowFullScreen))
    )

    if maximized:
        if is_visibly_maximized:
            bring_to_front(win)
            return
        if win.windowState() & (Qt.WindowState.WindowMaximized | Qt.WindowState.WindowFullScreen):
            win.setWindowStates(Qt.WindowState.WindowNoState)
        if w_cfg.x is not None and w_cfg.y is not None:
            win.setGeometry(int(w_cfg.x), int(w_cfg.y), int(w_cfg.width), int(w_cfg.height))
        else:
            win.resize(int(w_cfg.width), int(w_cfg.height))
        win.showMaximized()
        bring_to_front(win)
        return

    if win.windowState() & (Qt.WindowState.WindowMaximized | Qt.WindowState.WindowFullScreen):
        win.setWindowStates(Qt.WindowState.WindowNoState)
    if w_cfg.x is not None and w_cfg.y is not None:
        win.setGeometry(int(w_cfg.x), int(w_cfg.y), int(w_cfg.width), int(w_cfg.height))
    else:
        win.resize(int(w_cfg.width), int(w_cfg.height))
    win.showNormal()
    bring_to_front(win)


def main(argv: Sequence[str] | None = None) -> int:
    cli_args, qt_argv = parse_cli_args(argv)

    os.environ.setdefault("QT_QUICK_CONTROLS_STYLE", "Basic")
    _set_windows_app_user_model_id()
    app = QApplication(qt_argv)
    app.styleHints().setWheelScrollLines(8)
    app.setApplicationName(__app_name__)
    app.setApplicationVersion(__version__)
    app.setOrganizationName(__app_name__)

    paths = resolve_app_paths()

    app_icon = _load_app_icon(paths.branding_dir)
    if not app_icon.isNull():
        app.setWindowIcon(app_icon)

    engine = QQmlApplicationEngine()

    # Mostrar Splash Screen de inmediato (~300 ms) antes de importar bootstrap/SQLAlchemy/Alembic
    t_start = time.monotonic()
    splash_obj: object | None = None
    splash_qml = paths.qml_dir / "components" / "NexoraSplash.qml"
    if splash_qml.exists():
        comp = QQmlComponent(engine, QUrl.fromLocalFile(str(splash_qml)))
        splash_obj = comp.create()
        if splash_obj is not None:
            if isinstance(splash_obj, QWindow) and not app_icon.isNull():
                splash_obj.setIcon(app_icon)
            logo_path = paths.branding_dir / "Logotipo NEXORA.png"
            if logo_path.exists():
                splash_obj.setProperty("logoUrl", QUrl.fromLocalFile(str(logo_path)).toString())
            start_msg = (
                "Iniciando en modo desarrollador (sin persistencia)..."
                if cli_args.dev_ephemeral
                else "Iniciando aplicación..."
            )
            _pump_splash(app, splash_obj, start_msg, 10)

    _pump_splash(app, splash_obj, "Cargando motor de la aplicación...", 22)
    from nexora.bootstrap import build_app_container, load_embedded_fonts, wire_qml_engine
    from nexora.infrastructure.logging.logger_config import close_logging_handlers

    _pump_splash(app, splash_obj, "Cargando tipografías...", 28)
    load_embedded_fonts(paths.fonts_dir, strict=True)

    container = build_app_container(
        ephemeral=bool(cli_args.dev_ephemeral),
        ephemeral_copy_existing=bool(cli_args.dev_copy_data),
        on_progress=lambda msg, pct: _pump_splash(app, splash_obj, msg, pct),
    )

    if container.ephemeral_root is not None:
        ephemeral_dir = container.ephemeral_root

        def _cleanup_ephemeral_atexit() -> None:
            close_logging_handlers()
            shutil.rmtree(ephemeral_dir, ignore_errors=True)

        atexit.register(_cleanup_ephemeral_atexit)

    _pump_splash(app, splash_obj, "Cargando interfaz principal...", 88)
    try:
        wire_qml_engine(engine, container)
    except Exception:
        logger.exception("Error critico al inicializar recursos/QML de NEXORA.")
        if splash_obj is not None:
            splash_obj.close()  # type: ignore[attr-defined]
        container.shutdown()
        return 1

    if not engine.rootObjects():
        logger.error("No se pudo cargar Main.qml (rootObjects vacio).")
        if splash_obj is not None:
            splash_obj.close()  # type: ignore[attr-defined]
        container.shutdown()
        return 1

    _pump_splash(app, splash_obj, "Listo", 100)
    # Minimo suave de 450 ms para evitar parpadeo brusco si el arranque fue instantaneo
    while (time.monotonic() - t_start) < 0.45:
        app.processEvents()
        time.sleep(0.015)

    if splash_obj is not None:
        splash_obj.close()  # type: ignore[attr-defined]
        splash_obj.deleteLater()  # type: ignore[attr-defined]

    root_window = engine.rootObjects()[0]
    window_was_maximized = bool(container.config.window.maximized)
    if isinstance(root_window, QWindow):
        if not app_icon.isNull():
            root_window.setIcon(app_icon)
        apply_saved_window_geometry(
            root_window,
            container.config.window,
            maximized=window_was_maximized,
        )

    from nexora.presentation.tray_controller import SystemTrayController

    tray_controller = SystemTrayController(
        app_icon=app_icon,
        tooltip=f"{__app_name__} — Everything in sync.",
        notifications_paused=container.config.notifications.notifications_paused,
        parent=app,
    )
    container.shell_vm.set_tray_available(tray_controller.is_available)
    if tray_controller.is_available:
        app.setQuitOnLastWindowClosed(False)

        def _restore_main_window() -> None:
            if isinstance(root_window, QWindow):
                reduced = bool(container.config.appearance.reduced_motion)
                if not reduced:
                    root_window.setOpacity(0.0)
                apply_saved_window_geometry(
                    root_window,
                    container.config.window,
                    maximized=window_was_maximized,
                )
                if not reduced:
                    from PySide6.QtCore import QMetaObject

                    QMetaObject.invokeMethod(root_window, "playRestoreAnimation")
                else:
                    root_window.setOpacity(1.0)

        def _minimize_to_tray() -> None:
            nonlocal window_was_maximized
            if isinstance(root_window, QWindow):
                is_max_now = bool(
                    root_window.windowState()
                    & (Qt.WindowState.WindowMaximized | Qt.WindowState.WindowFullScreen)
                )
                window_was_maximized = is_max_now
                container.config.window.maximized = is_max_now
                container.config_manager.save(container.config)
                root_window.hide()
                tray_controller.notify_minimized_once()

        def _toggle_pause_from_tray() -> None:
            new_paused = not container.config.notifications.notifications_paused
            container.settings_vm.setNotificationsPaused(new_paused)
            tray_controller.set_notifications_paused(new_paused)

        def _quit_from_tray() -> None:
            container.shell_vm.prepareShutdown()
            tray_controller.cleanup()
            app.quit()

        tray_controller.restoreRequested.connect(_restore_main_window)
        tray_controller.togglePauseRequested.connect(_toggle_pause_from_tray)
        tray_controller.quitRequested.connect(_quit_from_tray)
        container.shell_vm.minimizeToTrayRequested.connect(_minimize_to_tray)
        container.settings_vm.settingsChanged.connect(
            lambda: tray_controller.set_notifications_paused(
                container.config.notifications.notifications_paused
            )
        )
        container.reminder_scheduler.reminderTriggered.connect(
            lambda title, msg, _etype, _eid, _key: tray_controller.show_desktop_notification(
                title, msg
            )
        )

    def _on_about_to_quit() -> None:
        tray_controller.cleanup()
        container.shutdown()

    app.aboutToQuit.connect(_on_about_to_quit)
    return int(app.exec())


if __name__ == "__main__":
    raise SystemExit(main())
