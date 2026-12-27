"""Pruebas de regresion de ciclo de vida Qt/QML y cierre determinista (QML-01, QML-02, QML-03)."""

from __future__ import annotations

import gc
import os
import subprocess
import sys
import textwrap
import weakref
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QUICK_CONTROLS_STYLE", "Basic")

import shiboken6
from PySide6.QtCore import QCoreApplication
from PySide6.QtQml import QQmlApplicationEngine

from nexora.application.services.event_bus import DomainEvent
from nexora.bootstrap import (
    build_app_container,
    teardown_qml_engine,
    wire_qml_engine,
)
from tests.conftest import teardown_qml_session

REPO_ROOT = Path(__file__).resolve().parents[2]


def _subprocess_env() -> dict[str, str]:
    env = os.environ.copy()
    env["QT_QPA_PLATFORM"] = "offscreen"
    env["QT_QUICK_CONTROLS_STYLE"] = "Basic"
    env["QT_FORCE_STDERR_LOGGING"] = "1"
    src_path = str(REPO_ROOT / "src")
    root_path = str(REPO_ROOT)
    existing = env.get("PYTHONPATH", "")
    parts = [p for p in (src_path, root_path, existing) if p]
    env["PYTHONPATH"] = os.pathsep.join(parts)
    return env


def _run_python_subprocess(code: str, *, timeout: int = 60) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-c", textwrap.dedent(code)],
        cwd=str(REPO_ROOT),
        env=_subprocess_env(),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        check=False,
    )


# ---------------------------------------------------------------------------
# QML-01: Cierre determinista de QQmlApplicationEngine y 0 errores en Py_Finalize
# ---------------------------------------------------------------------------


def test_qml01_teardown_qml_engine_destroys_engine_and_roots_synchronously_and_is_idempotent(
    qapp: object, tmp_path: Path
) -> None:
    """Verifica que teardown_qml_engine() destruye root y engine en C++ antes de shutdown()."""
    _ = qapp
    container = build_app_container(
        config_dir_override=tmp_path / "cfg",
        data_dir_override=tmp_path / "data",
    )
    engine = QQmlApplicationEngine()
    try:
        wire_qml_engine(engine, container)
        roots = engine.rootObjects()
        assert len(roots) == 1
        root = roots[0]
        assert shiboken6.isValid(engine) is True
        assert shiboken6.isValid(root) is True

        # Destruccion determinista antes de apagar el contenedor
        teardown_qml_engine(engine)
        assert shiboken6.isValid(root) is False
        assert shiboken6.isValid(engine) is False

        # Idempotencia: llamadas repetidas y con None no lanzan errores ni referencias invalidas
        teardown_qml_engine(engine)
        teardown_qml_engine(None)
    finally:
        teardown_qml_session(engine, container)
        # Segunda llamada a shutdown debe seguir siendo idempotente
        assert container.shutdown() is True


def test_qml01_subprocess_stderr_has_zero_qml_null_errors_through_py_finalize(
    tmp_path: Path,
) -> None:
    """Comprueba en subproceso real que stderr tiene 0 TypeError QML incluso tras Py_Finalize."""
    cfg_dir = tmp_path / "cfg"
    data_dir = tmp_path / "data"
    script = f"""
    from pathlib import Path
    import shiboken6
    from PySide6.QtWidgets import QApplication
    from PySide6.QtQml import QQmlApplicationEngine
    from nexora.bootstrap import build_app_container, wire_qml_engine
    from tests.conftest import teardown_qml_session

    app = QApplication([])
    c = build_app_container(
        config_dir_override=Path({str(cfg_dir)!r}),
        data_dir_override=Path({str(data_dir)!r}),
    )
    eng = QQmlApplicationEngine()
    wire_qml_engine(eng, c)
    root = eng.rootObjects()[0]
    for mod in ("dashboard", "planner", "tasks", "sync", "intelligence", "settings"):
        c.router.navigate(mod)
        app.processEvents()

    teardown_qml_session(eng, c)
    assert not shiboken6.isValid(root), "rootWindow siguio valido tras teardown_qml_session"
    assert not shiboken6.isValid(eng), "QQmlApplicationEngine siguio valido tras teardown_qml_session"
    print("SUBPROCESS_CLEAN_EXIT_OK")
    """
    proc = _run_python_subprocess(script)
    assert proc.returncode == 0, f"Subproceso fallo ({proc.returncode}):\n{proc.stderr}"
    assert "SUBPROCESS_CLEAN_EXIT_OK" in proc.stdout
    assert "TypeError" not in proc.stderr, f"TypeError detectado en stderr:\n{proc.stderr}"
    assert "Cannot read property" not in proc.stderr, (
        f"Error null QML detectado en stderr tras Py_Finalize:\n{proc.stderr}"
    )


# ---------------------------------------------------------------------------
# QML-02: Recoleccion de AppContainer y ViewModels (weakref) + callbacks previos
# ---------------------------------------------------------------------------


def test_qml02_callbacks_and_signal_wiring_work_before_shutdown_and_collect_after(
    qapp: object, tmp_path: Path
) -> None:
    """Valida que callbacks/senales operan antes del cierre y luego todo el grafo es recolectable."""
    _ = qapp
    app = QCoreApplication.instance()
    assert app is not None

    cfg_dir = tmp_path / "cfg"
    data_dir = tmp_path / "data"
    container = build_app_container(config_dir_override=cfg_dir, data_dir_override=data_dir)
    engine = QQmlApplicationEngine()

    # 1. Verificar que los callbacks y conexiones cruzadas funcionan antes de shutdown()
    container.theme_controller.setThemeMode("dark")
    container.settings_vm.setMaxDailyWorkHours(6.5)
    assert container.config.daily_load.max_daily_work_hours == 6.5

    # _on_config_reset actualiza container.config y refresca ViewModels + _get_live_config()
    container.settings_vm.resetToDefaults()
    assert container.config.daily_load.max_daily_work_hours == 4.0
    assert container.theme_controller.themeMode == "system"
    assert container.ai_service._config_getter().daily_load.max_daily_work_hours == 4.0

    # _on_rec_action conecta intelligence_vm -> calendar_vm
    container.intelligence_vm.recommendationActionRequested.emit("open_calendar", -1, "2026-12-22")
    assert container.calendar_vm.selectedDateIso == "2026-12-22"

    # reminderTriggered conecta reminder_scheduler -> assisgo_vm y notifier
    container.reminder_scheduler.reminderTriggered.emit(
        "Recordatorio Prueba",
        "Revision en 10 min",
        "evento",
        101,
        "rem-key-1",
    )
    assert container.assisgo_vm.hasLatestReminder is True
    assert container.assisgo_vm.latestReminderTitle == "Revision en 10 min"

    # event_bus conecta settings.notifications_updated -> shell_vm.trayStateChanged
    tray_signals: list[bool] = []
    container.shell_vm.trayStateChanged.connect(lambda: tray_signals.append(True))
    container.event_bus.publish(DomainEvent(name="settings.notifications_updated", payload={}))
    assert len(tray_signals) == 1

    # 2. Cargar Main.qml, navegar por los 6 modulos y registrar weakrefs
    wire_qml_engine(engine, container)
    for mod in ("planner", "tasks", "sync", "intelligence", "settings", "dashboard"):
        container.router.navigate(mod)
        app.processEvents()

    refs: dict[str, weakref.ReferenceType[object]] = {
        "container": weakref.ref(container),
        "engine": weakref.ref(engine),
        "theme_controller": weakref.ref(container.theme_controller),
        "router": weakref.ref(container.router),
        "shell_vm": weakref.ref(container.shell_vm),
        "dashboard_vm": weakref.ref(container.dashboard_vm),
        "settings_vm": weakref.ref(container.settings_vm),
        "planner_import_vm": weakref.ref(container.planner_import_vm),
        "planner_builder_vm": weakref.ref(container.planner_builder_vm),
        "my_schedule_vm": weakref.ref(container.my_schedule_vm),
        "calendar_vm": weakref.ref(container.calendar_vm),
        "tasks_vm": weakref.ref(container.tasks_vm),
        "intelligence_vm": weakref.ref(container.intelligence_vm),
        "sync_vm": weakref.ref(container.sync_vm),
        "assisgo_vm": weakref.ref(container.assisgo_vm),
    }

    # 3. Teardown ordenado: primero motor QML, luego prepareShutdown() -> shutdown() idempotente
    teardown_qml_engine(engine)
    container.shell_vm.prepareShutdown()
    assert container.shutdown_clean is True
    # Segunda invocacion de shutdown() es idempotente
    assert container.shutdown() is True

    # 4. Soltar referencias locales y verificar recoleccion por GC
    del engine
    del container
    gc.collect()
    gc.collect()

    still_alive = [name for name, ref in refs.items() if ref() is not None]
    assert still_alive == [], f"Objetos retenidos tras shutdown() + gc.collect(): {still_alive}"


# ---------------------------------------------------------------------------
# QML-03: Orden determinista de cierre en main.py (normal y ante excepciones)
# ---------------------------------------------------------------------------


def test_qml03_main_normal_exit_destroys_window_and_engine_before_container_shutdown(
    tmp_path: Path,
) -> None:
    """Valida en subproceso que main() destruye ventana y engine antes de container.shutdown()."""
    cfg_dir = tmp_path / "cfg"
    data_dir = tmp_path / "data"
    script = f"""
    from pathlib import Path
    import shiboken6
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication
    import nexora.bootstrap as bootstrap
    import nexora.main as main_mod
    from nexora.infrastructure.configuration.paths import resolve_app_paths

    order = []
    captured = {{"engine": None, "root": None, "container": None}}
    orig_paths = resolve_app_paths
    orig_wire = bootstrap.wire_qml_engine
    orig_teardown = bootstrap.teardown_qml_engine
    orig_build = bootstrap.build_app_container

    def patched_paths():
        return orig_paths(
            config_dir_override=Path({str(cfg_dir)!r}),
            data_dir_override=Path({str(data_dir)!r}),
        )

    def patched_build(*args, **kwargs):
        c = orig_build(*args, **kwargs)
        captured["container"] = c
        orig_shutdown = c.shutdown

        def tracked_shutdown(*s_args, **s_kwargs):
            eng = captured["engine"]
            root = captured["root"]
            order.append(
                (
                    "container.shutdown",
                    eng is not None and shiboken6.isValid(eng),
                    root is not None and shiboken6.isValid(root),
                )
            )
            return orig_shutdown(*s_args, **s_kwargs)

        c.shutdown = tracked_shutdown
        return c

    def patched_wire(eng, c):
        captured["engine"] = eng
        orig_wire(eng, c)
        captured["root"] = eng.rootObjects()[0] if eng.rootObjects() else None

    def patched_teardown(eng):
        order.append(("teardown_qml_engine.start", shiboken6.isValid(eng)))
        orig_teardown(eng)
        root = captured["root"]
        order.append(
            (
                "teardown_qml_engine.end",
                shiboken6.isValid(eng),
                root is not None and shiboken6.isValid(root),
            )
        )

    main_mod.resolve_app_paths = patched_paths
    bootstrap.build_app_container = patched_build
    bootstrap.wire_qml_engine = patched_wire
    bootstrap.teardown_qml_engine = patched_teardown

    orig_exec = QApplication.exec

    def auto_quit_exec():
        c = captured["container"]
        app = QApplication.instance()
        for mod in ("planner", "tasks", "sync", "intelligence", "settings", "dashboard"):
            c.router.navigate(mod)
            app.processEvents()
        QTimer.singleShot(30, app.quit)
        return orig_exec()

    QApplication.exec = staticmethod(auto_quit_exec)
    rc = main_mod.main(["nexora"])
    assert rc == 0, f"main() devolvio {{rc}}"
    assert order[0] == ("teardown_qml_engine.start", True), order
    assert order[1] == ("teardown_qml_engine.end", False, False), order
    assert order[2] == ("container.shutdown", False, False), order
    print("MAIN_NORMAL_EXIT_VERIFIED", order)
    """
    proc = _run_python_subprocess(script)
    assert proc.returncode == 0, f"Subproceso fallo ({proc.returncode}):\n{proc.stderr}"
    assert "MAIN_NORMAL_EXIT_VERIFIED" in proc.stdout
    assert "TypeError" not in proc.stderr, f"TypeError detectado en stderr:\n{proc.stderr}"
    assert "Cannot read property" not in proc.stderr, (
        f"Error null QML detectado en cierre normal de main():\n{proc.stderr}"
    )


def test_qml03_main_exception_during_exec_destroys_engine_before_container_with_zero_stderr(
    tmp_path: Path,
) -> None:
    """Valida que ante una excepcion en app.exec(), main() destruye QML antes de shutdown sin TypeErrors."""
    cfg_dir = tmp_path / "cfg"
    data_dir = tmp_path / "data"
    script = f"""
    from pathlib import Path
    import shiboken6
    from PySide6.QtWidgets import QApplication
    import nexora.bootstrap as bootstrap
    import nexora.main as main_mod
    from nexora.infrastructure.configuration.paths import resolve_app_paths

    order = []
    captured = {{"engine": None, "root": None}}
    orig_paths = resolve_app_paths
    orig_wire = bootstrap.wire_qml_engine
    orig_teardown = bootstrap.teardown_qml_engine
    orig_build = bootstrap.build_app_container

    def patched_paths():
        return orig_paths(
            config_dir_override=Path({str(cfg_dir)!r}),
            data_dir_override=Path({str(data_dir)!r}),
        )

    def patched_build(*args, **kwargs):
        c = orig_build(*args, **kwargs)
        orig_shutdown = c.shutdown

        def tracked_shutdown(*s_args, **s_kwargs):
            eng = captured["engine"]
            root = captured["root"]
            order.append(
                (
                    "container.shutdown",
                    eng is not None and shiboken6.isValid(eng),
                    root is not None and shiboken6.isValid(root),
                )
            )
            return orig_shutdown(*s_args, **s_kwargs)

        c.shutdown = tracked_shutdown
        return c

    def patched_wire(eng, c):
        captured["engine"] = eng
        orig_wire(eng, c)
        captured["root"] = eng.rootObjects()[0] if eng.rootObjects() else None

    def patched_teardown(eng):
        orig_teardown(eng)
        root = captured["root"]
        order.append(
            (
                "teardown_qml_engine.end",
                shiboken6.isValid(eng),
                root is not None and shiboken6.isValid(root),
            )
        )

    main_mod.resolve_app_paths = patched_paths
    bootstrap.build_app_container = patched_build
    bootstrap.wire_qml_engine = patched_wire
    bootstrap.teardown_qml_engine = patched_teardown

    def failing_exec():
        raise RuntimeError("Fallo simulado en app.exec()")

    QApplication.exec = staticmethod(failing_exec)

    caught = False
    try:
        main_mod.main(["nexora"])
    except RuntimeError as exc:
        caught = "Fallo simulado en app.exec()" in str(exc)

    assert caught is True
    assert order == [
        ("teardown_qml_engine.end", False, False),
        ("container.shutdown", False, False),
    ], f"Orden inesperado ante excepcion: {{order}}"
    print("MAIN_EXCEPTION_EXIT_VERIFIED")
    """
    proc = _run_python_subprocess(script)
    assert proc.returncode == 0, f"Subproceso fallo ({proc.returncode}):\n{proc.stderr}"
    assert "MAIN_EXCEPTION_EXIT_VERIFIED" in proc.stdout
    assert "TypeError" not in proc.stderr, f"TypeError detectado en stderr:\n{proc.stderr}"
    assert "Cannot read property" not in proc.stderr, (
        f"Error null QML detectado tras excepcion en main():\n{proc.stderr}"
    )


def test_qml03_main_wire_qml_failure_cleans_engine_before_shutdown_and_returns_1(
    tmp_path: Path,
) -> None:
    """Valida que si wire_qml_engine() falla, main() retorna 1 y destruye engine antes de shutdown."""
    cfg_dir = tmp_path / "cfg"
    data_dir = tmp_path / "data"
    script = f"""
    from pathlib import Path
    import shiboken6
    import nexora.bootstrap as bootstrap
    import nexora.main as main_mod
    from nexora.infrastructure.configuration.paths import resolve_app_paths

    order = []
    captured = {{"engine": None}}
    orig_paths = resolve_app_paths
    orig_teardown = bootstrap.teardown_qml_engine
    orig_build = bootstrap.build_app_container

    def patched_paths():
        return orig_paths(
            config_dir_override=Path({str(cfg_dir)!r}),
            data_dir_override=Path({str(data_dir)!r}),
        )

    def patched_build(*args, **kwargs):
        c = orig_build(*args, **kwargs)
        orig_shutdown = c.shutdown

        def tracked_shutdown(*s_args, **s_kwargs):
            eng = captured["engine"]
            order.append(("container.shutdown", eng is not None and shiboken6.isValid(eng)))
            return orig_shutdown(*s_args, **s_kwargs)

        c.shutdown = tracked_shutdown
        return c

    def failing_wire(eng, _c):
        captured["engine"] = eng
        raise RuntimeError("Fallo simulado en wire_qml_engine()")

    def patched_teardown(eng):
        orig_teardown(eng)
        order.append(("teardown_qml_engine.end", shiboken6.isValid(eng)))

    main_mod.resolve_app_paths = patched_paths
    bootstrap.build_app_container = patched_build
    bootstrap.wire_qml_engine = failing_wire
    bootstrap.teardown_qml_engine = patched_teardown

    rc = main_mod.main(["nexora"])
    assert rc == 1, f"Se esperaba rc=1, obtenido {{rc}}"
    assert order == [
        ("teardown_qml_engine.end", False),
        ("container.shutdown", False),
    ], f"Orden inesperado ante fallo de wire_qml_engine: {{order}}"
    print("MAIN_WIRE_FAILURE_VERIFIED")
    """
    proc = _run_python_subprocess(script)
    assert proc.returncode == 0, f"Subproceso fallo ({proc.returncode}):\n{proc.stderr}"
    assert "MAIN_WIRE_FAILURE_VERIFIED" in proc.stdout
    assert "TypeError" not in proc.stderr, f"TypeError detectado en stderr:\n{proc.stderr}"
    assert "Cannot read property" not in proc.stderr
