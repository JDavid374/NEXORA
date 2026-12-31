"""Suite de verificacion integral — NEXORA Desktop v1.4.5.

Cubre el alcance autorizado de v1.4.5:
- Observacion Critica #0: Proteccion de compatibilidad de versiones y migraciones Alembic
  (reproduccion exacta 20261228_0018 vs grafo 20261227_0017, cero escrituras/backups/restauraciones,
  apertura normal por version compatible, prioridad del grafo sobre app_metadata, BD historica sin
  alembic_version, limpieza segura de sidecars .tmp-wal/.tmp-shm, y manejo claro en main.py).
- Observacion #1: Inicio automatico silencioso de Windows (--autostart sin splash ni ventana principal,
  disponibilidad operativa desde bandeja con restauracion a ventana, fallback sin bandeja, y
  sincronizacion de clave HKCU Run frente a inicio manual normal).
- Mejora #2: Release Notes (progreso de lectura, boton Volver al inicio y desplazamiento suave
  preservando OBS-01).
- Mejora #3: Mejoras visuales del Actualizador (etapas claras en Main.qml y NexoraInstallerWindow.qml,
  transiciones coherentes y manejo de errores preservando OBS-04 y OBS-05).
- Coherencia de versionado 1.4.5 y verificacion de inclusion de migraciones.
"""

from __future__ import annotations

import hashlib
import importlib.metadata
import json
import logging
import os
import shutil
import sqlite3
import subprocess
import sys
import textwrap
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx
import pytest
import respx
from PySide6.QtCore import QObject
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtWidgets import QApplication

import nexora
from nexora.bootstrap import build_app_container, teardown_qml_engine, wire_qml_engine
from nexora.domain.exceptions.errors import DatabaseVersionIncompatibleError
from nexora.infrastructure.persistence.database.engine import (
    backup_sqlite_database,
    check_database_schema_compatibility,
    run_safe_migrations,
    verify_sqlite_integrity,
)
from nexora.infrastructure.system import windows_autostart
from nexora.infrastructure.updates.github_updater import ReleaseInfo, UpdateCheckResult
from nexora.main import parse_cli_args
from nexora.updater.app import InstallerBridge

DESKTOP_DIR = Path(__file__).resolve().parents[2]
PACKAGING_DIR = DESKTOP_DIR / "packaging"
MIGRATIONS_SRC_DIR = (
    DESKTOP_DIR / "src" / "nexora" / "infrastructure" / "persistence" / "migrations"
)
QML_INSTALLER = (
    DESKTOP_DIR / "src" / "nexora" / "presentation" / "qml" / "components" / "NexoraInstallerWindow.qml"
)


def _ensure_qapp() -> QApplication:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    os.environ.setdefault("QT_QUICK_CONTROLS_STYLE", "Basic")
    app = QApplication.instance()
    if isinstance(app, QApplication):
        return app
    return QApplication([])


def _pump_until(predicate: Callable[[], bool], *, timeout_s: float = 5.0) -> bool:
    app = _ensure_qapp()
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        app.processEvents()
        if predicate():
            return True
        time.sleep(0.02)
    app.processEvents()
    return bool(predicate())


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _subprocess_env() -> dict[str, str]:
    env = os.environ.copy()
    env["QT_QPA_PLATFORM"] = "offscreen"
    env["QT_QUICK_CONTROLS_STYLE"] = "Basic"
    src_path = str(DESKTOP_DIR / "src")
    root_path = str(DESKTOP_DIR)
    existing = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = os.pathsep.join(p for p in (src_path, root_path, existing) if p)
    return env


def _run_python_subprocess(code: str, *, timeout: int = 60) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-c", textwrap.dedent(code)],
        cwd=str(DESKTOP_DIR),
        env=_subprocess_env(),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        check=False,
    )


def _build_truncated_migrations_dir(dest: Path, *, exclude_prefix: str = "20261228_0018") -> Path:
    """Clona el directorio de migraciones excluyendo la revision futura (simula NEXORA v1.4.3)."""
    shutil.copytree(MIGRATIONS_SRC_DIR, dest)
    versions_dir = dest / "versions"
    for py_file in list(versions_dir.glob("*.py")):
        if py_file.name.startswith(exclude_prefix):
            py_file.unlink()
    pycache = versions_dir / "__pycache__"
    if pycache.exists():
        shutil.rmtree(pycache, ignore_errors=True)
    return dest


# ===========================================================================
# #0 OBSERVACION CRITICA — Compatibilidad de versiones y migraciones Alembic
# ===========================================================================


def test_v145_future_revision_20261228_0018_blocked_by_older_graph_with_zero_writes(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """Reproduce exactamente el incidente detectado: BD en 20261228_0018 abierta por grafo <= 20261227_0017.

    Demuestra:
    - Bloqueo con DatabaseVersionIncompatibleError antes de respaldar o escribir.
    - 0 bytes modificados en nexora.db (hash SHA-256 identico).
    - 0 respaldos creados y 0 restauraciones ejecutadas.
    - Registro detallado en logs con diagnostico completo.
    - Apertura exitosa y conservacion total de datos al abrirla con version compatible.
    """
    db_path = tmp_path / "data" / "nexora.db"
    backups_dir = tmp_path / "backups"

    # 1) Crear BD real en revision 20261228_0018 con datos de usuario y app_version='1.4.4'
    run_safe_migrations(db_path, backups_dir)
    conn = sqlite3.connect(db_path)
    try:
        conn.execute(
            "INSERT INTO usuarios (nombre, zona_horaria, creado_en, actualizado_en) "
            "VALUES ('Estudiante Real', 'America/Bogota', "
            "'2026-12-28T12:00:00+00:00', '2026-12-28T12:00:00+00:00')"
        )
        conn.execute(
            "INSERT OR REPLACE INTO app_metadata (clave, valor, actualizado_en) "
            "VALUES ('app_version', '1.4.4', '2026-12-28T12:00:00+00:00')"
        )
        conn.commit()
    finally:
        conn.close()

    verify_sqlite_integrity(db_path)
    hash_before = _sha256_file(db_path)
    backups_before = sorted(p.name for p in backups_dir.glob("*"))

    # 2) Simular ejecutable anterior (v1.4.3) cuyo grafo solo conoce hasta 20261227_0017
    old_migs = _build_truncated_migrations_dir(tmp_path / "migs_143", exclude_prefix="20261228_0018")

    with (
        caplog.at_level(logging.ERROR, logger="nexora.infrastructure.persistence.database.engine"),
        pytest.raises(DatabaseVersionIncompatibleError) as exc_info,
    ):
        run_safe_migrations(db_path, backups_dir, migrations_dir=old_migs)

    err = exc_info.value
    assert err.code == "DATABASE_VERSION_INCOMPATIBLE"
    assert err.db_revisions == ("20261228_0018",)
    assert err.supported_head == "20261227_0017"
    assert err.recorded_app_version == "1.4.4"
    assert "versión más reciente" in err.message
    assert "20261228_0018" in err.message
    assert "1.4.4" in err.message

    # CERO modificaciones sobre nexora.db y CERO backups innecesarios creados
    assert _sha256_file(db_path) == hash_before
    assert sorted(p.name for p in backups_dir.glob("*")) == backups_before
    assert any("20261228_0018" in rec.message and "20261227_0017" in rec.message for rec in caplog.records)

    # 3) Version compatible (grafo completo v1.4.5) abre la MISMA BD sin errores y preserva 100% los datos
    backup_when_already_head = run_safe_migrations(db_path, backups_dir)
    assert backup_when_already_head is None  # Ya en head -> 0 backups redundantes
    verify_sqlite_integrity(db_path)

    conn_check = sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro", uri=True)
    try:
        assert conn_check.execute("SELECT version_num FROM alembic_version").fetchall() == [
            ("20261228_0018",)
        ]
        assert conn_check.execute("SELECT nombre FROM usuarios").fetchall() == [
            ("Estudiante Real",)
        ]
    finally:
        conn_check.close()


def test_v145_compatibility_relies_on_alembic_graph_and_preserves_legacy_db_and_clean_backups(
    tmp_path: Path,
) -> None:
    """Valida precisiones 1, 2 y 5:
    - app_metadata solo es informativo (si la revision Alembic existe en el grafo, la BD es compatible).
    - BD historica sin alembic_version conserva su ruta legitima de migracion.
    - backup_sqlite_database() no deja archivos temporales .tmp-wal/.tmp-shm residuales.
    """
    db_path = tmp_path / "data" / "nexora.db"
    backups_dir = tmp_path / "backups"
    run_safe_migrations(db_path, backups_dir)

    # Precision 1: app_metadata con version distinta (9.9.9) NO bloquea si la revision Alembic es conocida
    conn = sqlite3.connect(db_path)
    try:
        conn.execute(
            "INSERT OR REPLACE INTO app_metadata (clave, valor, actualizado_en) "
            "VALUES ('app_version', '9.9.9', '2026-12-29T12:00:00+00:00')"
        )
        conn.commit()
    finally:
        conn.close()

    revs, head = check_database_schema_compatibility(db_path)
    assert revs == ("20261228_0018",)
    assert head == "20261228_0018"

    # Precision 5: backup WAL consistente no deja sidecars .tmp-wal / .tmp-shm ni toca BD activa
    bak = backup_sqlite_database(db_path, backups_dir / "manual_check.db")
    assert bak.is_file()
    verify_sqlite_integrity(bak)
    leftover_tmp = [p.name for p in backups_dir.glob("*.tmp*")]
    assert leftover_tmp == [], f"Quedaron sidecars temporales en backups_dir: {leftover_tmp}"
    verify_sqlite_integrity(db_path)

    # Precision 2: BD historica valida sin tabla alembic_version no se bloquea como futura
    legacy_db = tmp_path / "legacy" / "nexora.db"
    legacy_db.parent.mkdir(parents=True)
    lconn = sqlite3.connect(legacy_db)
    try:
        lconn.execute("CREATE TABLE legacy_marker (id INTEGER PRIMARY KEY)")
        lconn.commit()
    finally:
        lconn.close()
    legacy_revs, _legacy_head = check_database_schema_compatibility(legacy_db)
    assert legacy_revs == ()
    # Debe poder migrar hacia adelante sin bloqueo artificial
    run_safe_migrations(legacy_db, tmp_path / "legacy_backups")
    verify_sqlite_integrity(legacy_db)


def test_v145_main_shows_clear_dialog_and_exits_cleanly_on_incompatible_db(tmp_path: Path) -> None:
    """Verifica en subproceso real que main.py atrapa DatabaseVersionIncompatibleError sin traceback."""
    cfg_dir = tmp_path / "cfg"
    data_dir = tmp_path / "data"
    db_file = data_dir / "data" / "nexora.db"
    backups_dir = data_dir / "backups"
    run_safe_migrations(db_file, backups_dir)

    # Simular revision futura 20991231_9999 en la BD de pruebas aislada
    conn = sqlite3.connect(db_file)
    try:
        conn.execute("UPDATE alembic_version SET version_num = '20991231_9999'")
        conn.execute(
            "INSERT OR REPLACE INTO app_metadata (clave, valor, actualizado_en) "
            "VALUES ('app_version', '2.0.0', '2026-12-29T12:00:00+00:00')"
        )
        conn.commit()
    finally:
        conn.close()
    hash_before = _sha256_file(db_file)

    script = f"""
    import json
    from pathlib import Path
    import nexora.bootstrap as bootstrap
    import nexora.main as main_mod
    from nexora.infrastructure.configuration.paths import resolve_app_paths

    shown = []
    orig_paths = resolve_app_paths
    orig_build = bootstrap.build_app_container

    def patched_paths():
        return orig_paths(
            config_dir_override=Path({str(cfg_dir)!r}),
            data_dir_override=Path({str(data_dir)!r}),
        )

    def patched_build(*args, **kwargs):
        kwargs["config_dir_override"] = Path({str(cfg_dir)!r})
        kwargs["data_dir_override"] = Path({str(data_dir)!r})
        return orig_build(*args, **kwargs)

    main_mod.resolve_app_paths = patched_paths
    bootstrap.build_app_container = patched_build
    main_mod._show_startup_error_dialog = lambda title, msg: shown.append((title, msg))

    rc = main_mod.main(["nexora"])
    print("INCOMPAT_RES:" + json.dumps({{"rc": rc, "shown": shown}}))
    """
    proc = _run_python_subprocess(script, timeout=60)
    assert proc.returncode == 0, f"Subproceso fallo inesperadamente:\n{proc.stderr}"
    marker = [ln for ln in proc.stdout.splitlines() if ln.startswith("INCOMPAT_RES:")]
    assert marker
    data = json.loads(marker[-1].split("INCOMPAT_RES:", 1)[1])
    assert data["rc"] == 2
    assert len(data["shown"]) == 1
    assert "versión más reciente" in data["shown"][0][0].lower()
    assert "20991231_9999" in data["shown"][0][1]
    assert "2.0.0" in data["shown"][0][1]
    # La BD no fue alterada ni un solo byte
    assert _sha256_file(db_file) == hash_before


# ===========================================================================
# #1 OBSERVACION — Inicio automatico silencioso de Windows (--autostart)
# ===========================================================================


def test_v145_autostart_command_uses_flag_and_syncs_legacy_registry_entry(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verifica generacion de comando con --autostart, migracion de clave heredada y script Inno Setup."""
    args_manual, _ = parse_cli_args(["nexora"])
    assert args_manual.autostart is False
    args_auto, _ = parse_cli_args(["nexora", "--autostart"])
    assert args_auto.autostart is True

    fake_exe = tmp_path / "Programs" / "NEXORA" / "NEXORA.exe"
    cmd = windows_autostart.resolve_autostart_command(fake_exe)
    assert cmd == f'"{fake_exe}" --autostart'

    # Sincronizacion: clave heredada sin --autostart se actualiza automaticamente al formato silencioso
    written: list[tuple[bool, Path | None]] = []
    monkeypatch.setattr(
        windows_autostart,
        "get_windows_autostart_command",
        lambda: f'"{fake_exe}"',  # Formato viejo v1.4.3 sin --autostart
    )
    monkeypatch.setattr(
        windows_autostart,
        "set_windows_autostart",
        lambda enabled, *, executable_path=None: (written.append((enabled, executable_path)), True)[1],
    )
    assert windows_autostart.sync_windows_autostart_entry(True, executable_path=fake_exe) is True
    assert written == [(True, fake_exe)]

    # Si ya coincide exactamente con el formato silencioso, no reescribe el registro
    written.clear()
    monkeypatch.setattr(
        windows_autostart,
        "get_windows_autostart_command",
        lambda: f'"{fake_exe}" --autostart',
    )
    assert windows_autostart.sync_windows_autostart_entry(True, executable_path=fake_exe) is True
    assert written == []

    # Inno Setup debe registrar --autostart en HKCU Run
    iss_txt = (PACKAGING_DIR / "NEXORA_Setup.iss").read_text(encoding="utf-8")
    assert '--autostart"' in iss_txt


def test_v145_main_differentiates_manual_launch_vs_silent_autostart_with_tray_restore(
    tmp_path: Path,
) -> None:
    """Demuestra en subprocesos reales de main.py la diferencia entre inicio manual y --autostart."""

    def _run_launch(argv: list[str], *, tray_available: bool) -> dict[str, Any]:
        cfg_dir = tmp_path / f"cfg_{'_'.join(argv)}_{tray_available}"
        data_dir = tmp_path / f"data_{'_'.join(argv)}_{tray_available}"
        script = f"""
        import json
        from pathlib import Path
        import httpx
        import respx
        from PySide6.QtCore import QObject, QTimer, Signal
        from PySide6.QtWidgets import QApplication
        import nexora.bootstrap as bootstrap
        import nexora.main as main_mod
        import nexora.presentation.tray_controller as tray_mod
        from nexora.infrastructure.configuration.paths import resolve_app_paths

        obs = {{
            "splash_created": False,
            "initial_visible_before_restore": None,
            "visible_after_tray_restore": None,
            "tray_notifications": [],
            "rc": -1,
        }}
        orig_paths = resolve_app_paths
        orig_build = bootstrap.build_app_container
        orig_comp = main_mod.QQmlComponent

        class _TrackedComponent(orig_comp):
            def create(self, *args, **kwargs):
                obs["splash_created"] = True
                return super().create(*args, **kwargs)

        class _FakeTray(QObject):
            restoreRequested = Signal()
            togglePauseRequested = Signal()
            quitRequested = Signal()

            def __init__(self, **_kw):
                super().__init__()
                self.is_available = {tray_available!r}
                obs["_tray_instance"] = self

            def set_notifications_paused(self, _p):
                pass

            def notify_minimized_once(self):
                pass

            def show_desktop_notification(self, title, msg, **_kw):
                obs["tray_notifications"].append((title, msg))
                return True

            def cleanup(self):
                pass

        captured_engine = {{}}
        orig_wire = bootstrap.wire_qml_engine

        def patched_paths():
            return orig_paths(
                config_dir_override=Path({str(cfg_dir)!r}),
                data_dir_override=Path({str(data_dir)!r}),
            )

        def patched_build(*args, **kwargs):
            kwargs["config_dir_override"] = Path({str(cfg_dir)!r})
            kwargs["data_dir_override"] = Path({str(data_dir)!r})
            return orig_build(*args, **kwargs)

        def patched_wire(eng, container):
            orig_wire(eng, container)
            captured_engine["root"] = eng.rootObjects()[0] if eng.rootObjects() else None

            def _inspect_and_restore():
                root = captured_engine.get("root")
                obs["initial_visible_before_restore"] = bool(root.isVisible()) if root else None
                tray_inst = obs.get("_tray_instance")
                if {tray_available!r} and tray_inst is not None:
                    tray_inst.restoreRequested.emit()
                    QApplication.processEvents()
                    obs["visible_after_tray_restore"] = bool(root.isVisible()) if root else None
                QApplication.quit()

            QTimer.singleShot(550, _inspect_and_restore)

        main_mod.resolve_app_paths = patched_paths
        main_mod.QQmlComponent = _TrackedComponent
        bootstrap.build_app_container = patched_build
        bootstrap.wire_qml_engine = patched_wire
        tray_mod.SystemTrayController = _FakeTray

        with respx.mock(assert_all_called=False) as router:
            router.get("https://api.github.com/repos/JDavid374/NEXORA/releases").mock(
                return_value=httpx.Response(200, json=[])
            )
            obs["rc"] = main_mod.main({argv!r})

        obs.pop("_tray_instance", None)
        print("LAUNCH_OBS:" + json.dumps(obs))
        """
        proc = _run_python_subprocess(script, timeout=60)
        assert proc.returncode == 0, f"Subproceso fallo ({argv}):\n{proc.stderr}\n{proc.stdout}"
        marker = [ln for ln in proc.stdout.splitlines() if ln.startswith("LAUNCH_OBS:")]
        assert marker
        return dict(json.loads(marker[-1].split("LAUNCH_OBS:", 1)[1]))

    # 1) Inicio MANUAL: muestra splash y ventana principal normalmente
    manual = _run_launch(["nexora"], tray_available=True)
    assert manual["rc"] == 0
    assert manual["splash_created"] is True
    assert manual["initial_visible_before_restore"] is True

    # 2) Inicio AUTOMATICO SILENCIOSO (--autostart) con bandeja disponible:
    #    0 splash, ventana oculta inicialmente, y al abrir desde bandeja se restaura operativa
    silent = _run_launch(["nexora", "--autostart"], tray_available=True)
    assert silent["rc"] == 0
    assert silent["splash_created"] is False
    assert silent["initial_visible_before_restore"] is False
    assert silent["visible_after_tray_restore"] is True

    # 3) Inicio AUTOMATICO sin bandeja disponible: 0 splash y respaldo mostrando ventana para no bloquear acceso
    fallback = _run_launch(["nexora", "--autostart"], tray_available=False)
    assert fallback["rc"] == 0
    assert fallback["splash_created"] is False
    assert fallback["initial_visible_before_restore"] is True


# ===========================================================================
# #2 MEJORAS FUNCIONALES — RELEASE NOTES
# ===========================================================================


def test_v145_release_notes_reading_progress_back_to_top_and_controlled_scroll(
    tmp_path: Path,
) -> None:
    """Valida progreso de lectura, boton Volver al inicio y preservacion de OBS-01 en Release Notes."""
    app = _ensure_qapp()
    container = build_app_container(
        config_dir_override=tmp_path / "cfg",
        data_dir_override=tmp_path / "data",
    )
    engine = QQmlApplicationEngine()
    try:
        wire_qml_engine(engine, container)
        root = engine.rootObjects()[0]

        long_notes = "## NEXORA v1.4.5\n\n" + "\n".join(
            f"- Mejora detallada número {i}: compatibilidad de migraciones, inicio silencioso y UX."
            for i in range(1, 60)
        )
        rel = ReleaseInfo(
            tag_name="desktop-v1.4.5",
            version="1.4.5",
            release_notes=long_notes,
            published_at="2026-12-29T12:00:00Z",
            installer_url="https://example.invalid/NEXORA-Setup.exe",
            checksums_url="https://example.invalid/SHA256SUMS.txt",
        )
        container.settings_vm.apply_startup_update_result(
            UpdateCheckResult(
                checked=True,
                update_available=True,
                current_version="1.4.4",
                latest_release=rel,
            )
        )
        app.processEvents()

        popup = root.findChild(QObject, "updateAvailablePopup")
        assert popup is not None
        popup.open()  # type: ignore[attr-defined]
        app.processEvents()

        flick = root.findChild(QObject, "releaseNotesFlickable")
        prog_bar = root.findChild(QObject, "releaseNotesProgressBar")
        prog_txt = root.findChild(QObject, "releaseNotesProgressText")
        top_btn = root.findChild(QObject, "releaseNotesBackToTopButton")
        assert flick is not None and prog_bar is not None and prog_txt is not None and top_btn is not None

        # Estado inicial: 0%, boton Volver al inicio oculto, paso suave OBS-01 preservado
        assert int(flick.property("readingProgressPercent")) == 0
        assert "0%" in str(prog_txt.property("text"))
        assert bool(top_btn.property("visible")) is False
        assert float(flick.property("wheelStepPx")) == 36.0

        # Desplazamiento progresivo (1 paso de rueda = 36px, sin salto excesivo)
        flick.scrollByWheelDelta(-120, 0)  # type: ignore[attr-defined]
        app.processEvents()
        assert float(flick.property("contentY")) == pytest.approx(36.0, abs=0.5)
        assert bool(top_btn.property("visible")) is True
        assert int(flick.property("readingProgressPercent")) > 0

        # Desplazamiento hasta el final -> 100%
        for _ in range(150):
            flick.scrollByWheelDelta(-120, 0)  # type: ignore[attr-defined]
        app.processEvents()
        assert int(flick.property("readingProgressPercent")) == 100
        assert "100%" in str(prog_txt.property("text"))
        assert bool(top_btn.property("visible")) is True

        # Boton «Volver al inicio» regresa al comienzo del documento (contentY == 0, 0%)
        flick.scrollToTop(True)  # type: ignore[attr-defined]
        app.processEvents()
        assert float(flick.property("contentY")) == pytest.approx(0.0, abs=0.5)
        assert int(flick.property("readingProgressPercent")) == 0
        assert bool(top_btn.property("visible")) is False
    finally:
        teardown_qml_engine(engine)
        container.shutdown()


# ===========================================================================
# #3 MEJORAS VISUALES — ACTUALIZADOR
# ===========================================================================


def test_v145_updater_visual_stages_transitions_and_error_handling(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Valida indicadores visuales de etapas y errores en Main.qml y NexoraInstallerWindow.qml."""
    app = _ensure_qapp()
    container = build_app_container(
        config_dir_override=tmp_path / "cfg",
        data_dir_override=tmp_path / "data",
    )
    engine = QQmlApplicationEngine()
    try:
        wire_qml_engine(engine, container)
        root = engine.rootObjects()[0]
        svm = container.settings_vm

        stage_panel = root.findChild(QObject, "updateStagePanel")
        stage_txt = root.findChild(QObject, "updateStageStatusText")
        assert stage_panel is not None and stage_txt is not None
        assert svm.updateStage == "idle"
        assert bool(stage_panel.property("visible")) is False

        installer_bytes = b"MZ-NEXORA-145-VALID-PACKAGE"
        good_sha = hashlib.sha256(installer_bytes).hexdigest()
        rel = ReleaseInfo(
            tag_name="desktop-v1.4.5",
            version="1.4.5",
            release_notes="## v1.4.5",
            published_at="2026-12-29T12:00:00Z",
            installer_url="https://example.invalid/NEXORA-Setup.exe",
            checksums_url="https://example.invalid/SHA256SUMS.txt",
        )
        svm.apply_startup_update_result(
            UpdateCheckResult(checked=True, update_available=True, current_version="1.4.4", latest_release=rel)
        )

        # Verificar transicion intermedia a etapa "verifying" al llegar a 99% de descarga
        svm._downloading_update = True
        svm._set_dl_progress(50)
        assert svm.updateStage == "downloading"
        assert "50%" in svm.updateStageLabel
        svm._set_dl_progress(99)
        assert svm.updateStage == "verifying"
        assert "SHA-256" in svm.updateStageLabel
        svm._downloading_update = False
        svm._update_stage = "idle"

        # Flujo completo: descarga -> integridad SHA-256 -> preparing ("Iniciando instalador...")
        class _AliveProc:
            def __init__(self) -> None:
                self.rc: int | None = None

            def poll(self) -> int | None:
                return self.rc

        proc = _AliveProc()
        monkeypatch.setattr(
            "nexora.presentation.viewmodels.settings_vm.subprocess.Popen",
            lambda _cmd, **_kw: proc,
        )
        with respx.mock(assert_all_called=True) as router:
            router.get("https://example.invalid/SHA256SUMS.txt").mock(
                return_value=httpx.Response(200, text=f"{good_sha}  NEXORA-Setup.exe\n")
            )
            router.get("https://example.invalid/NEXORA-Setup.exe").mock(
                return_value=httpx.Response(
                    200,
                    content=installer_bytes,
                    headers={"content-length": str(len(installer_bytes))},
                )
            )
            svm.downloadAndLaunchUpdater()
            assert _pump_until(lambda: svm.updateStage == "preparing", timeout_s=5.0)
        app.processEvents()
        assert bool(stage_panel.property("visible")) is True
        assert "Iniciando el instalador" in str(stage_txt.property("text"))

        # Error al terminar el instalador con codigo != 0 -> etapa "error" visible con mensaje claro
        proc.rc = 9
        svm._poll_spawned_updater()
        app.processEvents()
        assert svm.updateStage == "error"
        assert "código 9" in svm.updateErrorMessage
        assert "código 9" in str(stage_txt.property("text"))
    finally:
        teardown_qml_engine(engine)
        container.shutdown()

    # Ventana del Actualizador (NexoraInstallerWindow.qml): stepper de etapas y banner de resultado/error
    payload = tmp_path / "NEXORA-Payload.exe"
    payload_bytes = b"MZ-PAYLOAD-145"
    payload.write_bytes(payload_bytes)
    good_payload_sha = hashlib.sha256(payload_bytes).hexdigest()
    install_dir = tmp_path / "Programs" / "NEXORA"
    install_dir.mkdir(parents=True)
    (install_dir / "NEXORA.exe").write_bytes(b"MZ-NEXORA")

    bridge = InstallerBridge(
        mode="update",
        target_version="1.4.5",
        installer_path=payload,
        expected_sha256=good_payload_sha,
        is_dark=True,
        install_dir=install_dir,
    )
    seen_stages: list[str] = []
    bridge._workerState.connect(lambda _p, _s, _b, _d, _e, st: seen_stages.append(st) if st else None)
    monkeypatch.setattr(bridge, "_is_nexora_running", lambda: False)
    monkeypatch.setattr(bridge, "_run_payload_with_progress", lambda *_a, **_k: 0)

    upd_eng = QQmlApplicationEngine()
    try:
        upd_eng.rootContext().setContextProperty("installerBridge", bridge)
        upd_eng.load(str(QML_INSTALLER))
        assert upd_eng.rootObjects()
        upd_root = upd_eng.rootObjects()[0]
        stepper = upd_root.findChild(QObject, "updaterStagesStepper")
        banner = upd_root.findChild(QObject, "updaterResultBanner")
        assert stepper is not None and banner is not None
        assert bool(stepper.property("visible")) is True
        assert bool(banner.property("visible")) is False

        bridge.startInstallOrUpdate()
        assert _pump_until(lambda: bridge.done, timeout_s=5.0)
        app.processEvents()
        assert bridge.stageKey == "done"
        assert "verifying" in seen_stages and "installing" in seen_stages and "done" in seen_stages
        assert bool(banner.property("visible")) is True
    finally:
        teardown_qml_engine(upd_eng)

    # Error de SHA-256 en el actualizador -> stageKey == "error" y banner de error visible
    bridge_err = InstallerBridge(
        mode="update",
        target_version="1.4.5",
        installer_path=payload,
        expected_sha256="0" * 64,
        is_dark=False,
        install_dir=install_dir,
    )
    bridge_err._execute_install_or_update()
    app.processEvents()
    assert bridge_err.done is False
    assert bridge_err.stageKey == "error"
    assert "verificación de seguridad" in bridge_err.errorText.lower()


def test_v145_version_and_bundled_migrations_integrity() -> None:
    """Comprueba coherencia de version vigente y que todas las 18 migraciones existen en el grafo."""
    assert nexora.__version__ == "1.4.6"
    assert importlib.metadata.version("nexora") == "1.4.6"
    versions = sorted(p.name for p in (MIGRATIONS_SRC_DIR / "versions").glob("*.py"))
    assert len(versions) == 18
    assert versions[0].startswith("20261206_0001")
    assert versions[-1].startswith("20261228_0018")
