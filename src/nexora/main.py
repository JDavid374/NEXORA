"""Punto de entrada ejecutable de la aplicacion de escritorio NEXORA."""

from __future__ import annotations

import argparse
import atexit
import logging
import os
import shutil
import sys
import time
from collections.abc import Sequence

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QGuiApplication, QIcon, QWindow
from PySide6.QtQml import QQmlApplicationEngine, QQmlComponent

from nexora import __app_name__, __version__
from nexora.infrastructure.configuration.paths import resolve_app_paths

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


def main(argv: Sequence[str] | None = None) -> int:
    cli_args, qt_argv = parse_cli_args(argv)

    os.environ.setdefault("QT_QUICK_CONTROLS_STYLE", "Basic")
    app = QGuiApplication(qt_argv)
    app.setApplicationName(__app_name__)
    app.setApplicationVersion(__version__)
    app.setOrganizationName(__app_name__)

    paths = resolve_app_paths()

    icon_path = paths.branding_dir / "nexora.png"
    if icon_path.exists():
        app.setWindowIcon(QIcon(str(icon_path)))

    engine = QQmlApplicationEngine()

    # Mostrar Splash Screen de inmediato (~300 ms) antes de importar bootstrap/SQLAlchemy/Alembic
    t_start = time.monotonic()
    splash_obj: object | None = None
    splash_qml = paths.qml_dir / "components" / "NexoraSplash.qml"
    if splash_qml.exists():
        comp = QQmlComponent(engine, QUrl.fromLocalFile(str(splash_qml)))
        splash_obj = comp.create()
        if splash_obj is not None:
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
    if isinstance(root_window, QWindow):
        was_maximized = bool(
            container.config.window.maximized
            or (root_window.windowState() & Qt.WindowState.WindowMaximized)
        )
        if was_maximized:
            root_window.showMaximized()
        else:
            root_window.show()
        root_window.raise_()
        root_window.requestActivate()
        if sys.platform == "win32":
            try:
                import ctypes

                ctypes.windll.user32.SetForegroundWindow(int(root_window.winId()))
            except Exception:
                pass

    app.aboutToQuit.connect(container.shutdown)
    return int(app.exec())


if __name__ == "__main__":
    raise SystemExit(main())
