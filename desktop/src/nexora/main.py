"""Punto de entrada ejecutable de la aplicacion de escritorio NEXORA."""

from __future__ import annotations

import argparse
import atexit
import contextlib
import logging
import os
import shutil
import sys
import time
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import TYPE_CHECKING

import shiboken6
from PySide6.QtCore import QCoreApplication, QEvent, QObject, Qt, QUrl
from PySide6.QtGui import QGuiApplication, QIcon, QWindow
from PySide6.QtQml import QQmlApplicationEngine, QQmlComponent
from PySide6.QtWidgets import QApplication

from nexora import __app_name__, __version__
from nexora.infrastructure.configuration.paths import resolve_app_paths

if TYPE_CHECKING:
    from nexora.bootstrap import AppContainer
    from nexora.infrastructure.configuration.schema import WindowConfig
    from nexora.presentation.tray_controller import SystemTrayController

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


WINDOWS_APP_USER_MODEL_ID = "NEXORA.Desktop"


def _set_windows_app_user_model_id(branding_dir: Path | None = None) -> None:
    """Asigna y registra un AppUserModelID en Windows con nombre visible 'NEXORA' e icono."""
    if sys.platform != "win32":
        return
    try:
        import ctypes
        import winreg

        reg_path = rf"Software\Classes\AppUserModelId\{WINDOWS_APP_USER_MODEL_ID}"
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, reg_path) as key:
            winreg.SetValueEx(key, "DisplayName", 0, winreg.REG_SZ, __app_name__)
            if branding_dir is not None:
                png_icon = branding_dir / "nexora.png"
                ico_icon = branding_dir / "nexora.ico"
                icon_file = png_icon if png_icon.exists() else ico_icon
                if icon_file.exists():
                    winreg.SetValueEx(key, "IconUri", 0, winreg.REG_SZ, str(icon_file.resolve()))
                    winreg.SetValueEx(key, "IconBackgroundColor", 0, winreg.REG_SZ, "FF0F172A")

        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(WINDOWS_APP_USER_MODEL_ID)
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
    paths = resolve_app_paths()
    _set_windows_app_user_model_id(paths.branding_dir)
    app = QApplication(qt_argv)
    app.styleHints().setWheelScrollLines(8)
    app.setApplicationName(__app_name__)
    app.setApplicationVersion(__version__)
    app.setOrganizationName(__app_name__)

    app_icon = _load_app_icon(paths.branding_dir)
    if not app_icon.isNull():
        app.setWindowIcon(app_icon)

    qml_engine = QQmlApplicationEngine()
    engine: QQmlApplicationEngine | None = qml_engine
    splash_obj: object | None = None
    tray_exit_obj: object | None = None
    root_window: object | None = None
    container: AppContainer | None = None
    tray_controller: SystemTrayController | None = None
    teardown_qml_fn: Callable[[QQmlApplicationEngine | None], None] | None = None
    disconnect_callbacks: list[Callable[[], object]] = []

    def _teardown_runtime() -> None:
        nonlocal engine, splash_obj, tray_exit_obj, root_window, tray_controller

        # 1. Desconectar senales registradas en main() para evitar retencion de closures
        callbacks = list(disconnect_callbacks)
        disconnect_callbacks.clear()
        for disconnect_cb in callbacks:
            with contextlib.suppress(RuntimeError, TypeError):
                disconnect_cb()

        # 2. Cerrar/destruir splash y dialogo de salida desde bandeja si aun siguen validos
        for transient in (splash_obj, tray_exit_obj):
            if transient is not None and isinstance(transient, QObject) and shiboken6.isValid(transient):
                if isinstance(transient, QWindow):
                    transient.hide()
                transient.deleteLater()
        splash_obj = None
        tray_exit_obj = None

        # 3. Destruir ventana raiz y motor QML ANTES de apagar/liberar el AppContainer
        current_engine = engine
        engine = None
        root_window = None
        if current_engine is not None:
            if teardown_qml_fn is not None:
                teardown_qml_fn(current_engine)
            elif shiboken6.isValid(current_engine):
                for obj in list(current_engine.rootObjects()):
                    if shiboken6.isValid(obj):
                        if isinstance(obj, QWindow):
                            obj.hide()
                        obj.deleteLater()
                current_engine.clearComponentCache()
                current_engine.deleteLater()
                QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
                app.processEvents()
                QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)

        # 4. Limpiar controlador de bandeja del sistema
        current_tray = tray_controller
        tray_controller = None
        if current_tray is not None:
            current_tray.cleanup()
            if shiboken6.isValid(current_tray):
                current_tray.deleteLater()
                QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)

        # 5. Apagar AppContainer (idempotente) solo despues de destruido el motor QML
        if container is not None:
            container.shutdown()

    try:
        # Mostrar Splash Screen de inmediato (~300 ms) antes de importar bootstrap/SQLAlchemy/Alembic
        t_start = time.monotonic()
        splash_qml = paths.qml_dir / "components" / "NexoraSplash.qml"
        if splash_qml.exists():
            comp = QQmlComponent(qml_engine, QUrl.fromLocalFile(str(splash_qml)))
            splash_obj = comp.create()
            if splash_obj is not None:
                if isinstance(splash_obj, QWindow) and not app_icon.isNull():
                    splash_obj.setIcon(app_icon)
                logo_path = paths.branding_dir / "Logotipo NEXORA.png"
                if logo_path.exists():
                    splash_obj.setProperty(
                        "logoUrl", QUrl.fromLocalFile(str(logo_path)).toString()
                    )
                start_msg = (
                    "Iniciando en modo desarrollador (sin persistencia)..."
                    if cli_args.dev_ephemeral
                    else "Iniciando aplicación..."
                )
                _pump_splash(app, splash_obj, start_msg, 10)

        _pump_splash(app, splash_obj, "Cargando motor de la aplicación...", 22)
        from nexora.bootstrap import (
            build_app_container,
            load_embedded_fonts,
            teardown_qml_engine,
            wire_qml_engine,
        )
        from nexora.infrastructure.logging.logger_config import close_logging_handlers

        teardown_qml_fn = teardown_qml_engine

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
            wire_qml_engine(qml_engine, container)
        except Exception:
            logger.exception("Error critico al inicializar recursos/QML de NEXORA.")
            return 1

        if not qml_engine.rootObjects():
            logger.error("No se pudo cargar Main.qml (rootObjects vacio).")
            return 1

        _pump_splash(app, splash_obj, "Listo", 100)
        # Minimo suave de 450 ms para evitar parpadeo brusco si el arranque fue instantaneo
        while (time.monotonic() - t_start) < 0.45:
            app.processEvents()
            time.sleep(0.015)

        # A) Comprobacion OBLIGATORIA al iniciar (en cada arranque no-efimero, independiente de
        #    `auto_check_enabled`, `last_check_utc` y `check_interval_days`, con timeout corto 2.5s
        #    para no bloquear jamas el arranque offline).
        startup_update_res = None
        if not cli_args.dev_ephemeral:
            from nexora.infrastructure.updates.github_updater import GitHubReleasesUpdater

            _pump_splash(app, splash_obj, "Comprobando actualizaciones...", 96)
            try:
                startup_updater = GitHubReleasesUpdater(timeout_seconds=2.5)
                startup_update_res = startup_updater.check_for_updates(
                    current_version=__version__,
                    skipped_version=container.config.updates.skipped_version,
                    timeout_seconds=2.5,
                )
            except Exception:
                logger.warning("Comprobacion de actualizaciones al inicio omitida por error de red.", exc_info=True)

        if splash_obj is not None:
            if isinstance(splash_obj, QObject) and shiboken6.isValid(splash_obj):
                if isinstance(splash_obj, QWindow):
                    splash_obj.close()
                splash_obj.deleteLater()
            splash_obj = None

        root_window = qml_engine.rootObjects()[0]
        window_was_maximized = bool(container.config.window.maximized)
        if isinstance(root_window, QWindow):
            if not app_icon.isNull():
                root_window.setIcon(app_icon)
            apply_saved_window_geometry(
                root_window,
                container.config.window,
                maximized=window_was_maximized,
            )

        if startup_update_res is not None:
            from PySide6.QtCore import QTimer

            _pending_update_res = startup_update_res
            _settings_vm_ref = container.settings_vm
            QTimer.singleShot(
                350,
                lambda: _settings_vm_ref.apply_startup_update_result(_pending_update_res),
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
            active_container = container
            active_tray = tray_controller

            def _restore_main_window() -> None:
                if isinstance(root_window, QWindow) and shiboken6.isValid(root_window):
                    reduced = bool(active_container.config.appearance.reduced_motion)
                    if not reduced:
                        root_window.setOpacity(0.0)
                    apply_saved_window_geometry(
                        root_window,
                        active_container.config.window,
                        maximized=window_was_maximized,
                    )
                    if not reduced:
                        from PySide6.QtCore import QMetaObject

                        QMetaObject.invokeMethod(root_window, "playRestoreAnimation")
                    else:
                        root_window.setOpacity(1.0)

            def _minimize_to_tray() -> None:
                nonlocal window_was_maximized
                if isinstance(root_window, QWindow) and shiboken6.isValid(root_window):
                    is_max_now = bool(
                        root_window.windowState()
                        & (Qt.WindowState.WindowMaximized | Qt.WindowState.WindowFullScreen)
                    )
                    window_was_maximized = is_max_now
                    active_container.config.window.maximized = is_max_now
                    active_container.config_manager.save(active_container.config)
                    root_window.hide()
                    active_tray.notify_minimized_once()

            def _toggle_pause_from_tray() -> None:
                new_paused = not active_container.config.notifications.notifications_paused
                active_container.settings_vm.setNotificationsPaused(new_paused)
                active_tray.set_notifications_paused(new_paused)

            def _quit_from_tray() -> None:
                nonlocal tray_exit_obj
                active_tray.cleanup()
                tray_exit_qml = paths.qml_dir / "components" / "NexoraTrayExitSplash.qml"
                if tray_exit_qml.exists() and shiboken6.isValid(qml_engine):
                    comp_exit = QQmlComponent(qml_engine, QUrl.fromLocalFile(str(tray_exit_qml)))
                    exit_win = comp_exit.create()
                    if exit_win is not None:
                        tray_exit_obj = exit_win
                        if isinstance(exit_win, QWindow) and not app_icon.isNull():
                            exit_win.setIcon(app_icon)

                        def _finish_tray_quit() -> None:
                            nonlocal tray_exit_obj
                            if isinstance(exit_win, QObject) and shiboken6.isValid(exit_win):
                                if isinstance(exit_win, QWindow):
                                    exit_win.hide()
                                exit_win.deleteLater()
                                QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
                                app.processEvents()
                            tray_exit_obj = None
                            active_container.shell_vm.prepareShutdown()
                            app.quit()

                        exit_win.shutdownReady.connect(_finish_tray_quit)  # type: ignore[attr-defined]
                        return

                active_container.shell_vm.prepareShutdown()
                app.quit()

            def _on_settings_changed_for_tray() -> None:
                active_tray.set_notifications_paused(
                    active_container.config.notifications.notifications_paused
                )

            def _on_reminder_for_tray(
                title: str,
                msg: str,
                _etype: str,
                _eid: int,
                _key: str,
            ) -> None:
                active_tray.show_desktop_notification(title, msg)

            active_tray.restoreRequested.connect(_restore_main_window)
            active_tray.togglePauseRequested.connect(_toggle_pause_from_tray)
            active_tray.quitRequested.connect(_quit_from_tray)
            active_container.shell_vm.minimizeToTrayRequested.connect(_minimize_to_tray)
            active_container.settings_vm.settingsChanged.connect(_on_settings_changed_for_tray)
            active_container.reminder_scheduler.reminderTriggered.connect(_on_reminder_for_tray)
            disconnect_callbacks.extend(
                [
                    lambda: active_tray.restoreRequested.disconnect(_restore_main_window),
                    lambda: active_tray.togglePauseRequested.disconnect(_toggle_pause_from_tray),
                    lambda: active_tray.quitRequested.disconnect(_quit_from_tray),
                    lambda: active_container.shell_vm.minimizeToTrayRequested.disconnect(
                        _minimize_to_tray
                    ),
                    lambda: active_container.settings_vm.settingsChanged.disconnect(
                        _on_settings_changed_for_tray
                    ),
                    lambda: active_container.reminder_scheduler.reminderTriggered.disconnect(
                        _on_reminder_for_tray
                    ),
                ]
            )

        def _on_about_to_quit() -> None:
            _teardown_runtime()

        app.aboutToQuit.connect(_on_about_to_quit)
        disconnect_callbacks.append(lambda: app.aboutToQuit.disconnect(_on_about_to_quit))
        return int(app.exec())
    finally:
        _teardown_runtime()


if __name__ == "__main__":
    raise SystemExit(main())
