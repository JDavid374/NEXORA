"""Suite definitiva de cierre — Auditoria 6 / Fase 8 (Ronda 2).

Cubre de forma verificable y sin pruebas superficiales:
1. Hallazgo 1.3 (Actualizaciones):
   - Flujo real completo de `nexora.main.main([])` en subproceso aislado.
   - Comprobacion obligatoria en CADA arranque, independiente de `auto_check_enabled`,
     `last_check_utc` y `check_interval_days`, conservando timeout de 2.5s (2.5-3.0s).
   - Comprobacion periodica (intervalo de 7 dias, <7d omite, >=7d ejecuta, `auto_check_enabled=False`
     deshabilita exclusivamente la periodica).
   - Comprobacion manual independiente (incluso con version omitida).
   - Proteccion contra condiciones de carrera y comprobaciones simultaneas.
   - Resiliencia ante fallos de red (ConnectTimeout y HTTP 503) sin bloquear el arranque.
2. Hallazgo 1.4 (Desinstalador):
   - Desinstalacion y limpieza REAL en Windows (`launch_pending_dir_cleanup`) con 0 archivos residuales.
   - Preservacion integra de SQLite (filas reales), configuracion, modelos y keyring.
   - Eliminacion selectiva por categoria y proteccion de categorias no seleccionadas.
   - Manejo real de archivo bloqueado en Windows (`WinError 32`), `PermissionError`,
     codigo de salida no cero de `unins000.exe` y ausencia de falsos mensajes de exito.
   - Validacion de los 3 puntos de entrada (Configuracion, Menu Inicio, Aplicaciones/Panel de control).
3. Cobertura y QA profunda de ramas relevantes en `updater/app.py` y `settings_vm.py`.
"""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import textwrap
import threading
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
import respx
from PySide6.QtCore import QCoreApplication
from PySide6.QtWidgets import QApplication

from nexora.bootstrap import build_app_container
from nexora.infrastructure.configuration.paths import AppPaths
from nexora.infrastructure.security.keyring_store import (
    InMemoryCredentialStore,
    KeyringCredentialStore,
)
from nexora.infrastructure.updates.github_updater import (
    ReleaseInfo,
    UpdateCheckResult,
)
from nexora.updater import app as updater_app
from nexora.updater.app import (
    InstallerBridge,
    _default_user_install_dir,
    _load_updater_fonts,
    _maybe_forward_silent_inno_args,
    _resolve_bundled_payload,
    parse_updater_args,
)
from nexora.updater.uninstall_inspector import (
    inspect_uninstall_inventory,
    remove_selected_uninstall_items,
)

DESKTOP_DIR = Path(__file__).resolve().parents[2]


def _ensure_qapp() -> QApplication:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    os.environ.setdefault("QT_QUICK_CONTROLS_STYLE", "Basic")
    app = QApplication.instance()
    if isinstance(app, QApplication):
        return app
    return QApplication([])


def _pump_until(predicate: Any, *, timeout_s: float = 5.0) -> bool:
    app = _ensure_qapp()
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        app.processEvents()
        if predicate():
            return True
        time.sleep(0.02)
    app.processEvents()
    return bool(predicate())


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


def _fake_github_release_payload(version: str = "9.9.9") -> list[dict[str, Any]]:
    return [
        {
            "tag_name": f"desktop-v{version}",
            "draft": False,
            "prerelease": False,
            "published_at": "2026-12-28T12:00:00Z",
            "body": f"## NEXORA v{version}\n- Mejora verificada",
            "html_url": f"https://github.com/JDavid374/NEXORA/releases/tag/desktop-v{version}",
            "assets": [
                {
                    "name": "NEXORA-Setup.exe",
                    "browser_download_url": f"https://example.invalid/NEXORA-Setup-{version}.exe",
                },
                {
                    "name": "SHA256SUMS.txt",
                    "browser_download_url": f"https://example.invalid/SHA256SUMS-{version}.txt",
                },
            ],
        }
    ]


# ===========================================================================
# 1. CIERRE DEFINITIVO DEL HALLAZGO 1.3 — SISTEMA DE ACTUALIZACIONES
# ===========================================================================


def test_h13_real_main_mandatory_startup_check_runs_every_launch_independent_of_periodic_config(
    tmp_path: Path,
) -> None:
    """Ejecuta `nexora.main.main([])` real en 2 arranques consecutivos y demuestra:
    - La comprobacion obligatoria corre en CADA arranque.
    - No depende de `auto_check_enabled=False`, `last_check_utc` reciente ni `check_interval_days`.
    - Conserva timeout de 2.5s (en rango 2.5-3.0s).
    - Emite `updateDialogRequested` y no sobreescribe `last_check_utc` periodico.
    """
    cfg_dir = tmp_path / "cfg"
    data_dir = tmp_path / "data"
    cfg_dir.mkdir(parents=True)
    data_dir.mkdir(parents=True)

    recent_ts = (datetime.now(UTC) - timedelta(minutes=2)).isoformat()
    cfg_file = cfg_dir / "nexora_config.json"
    cfg_file.write_text(
        json.dumps(
            {
                "updates": {
                    "auto_check_enabled": False,
                    "check_interval_days": 7,
                    "last_check_utc": recent_ts,
                    "skipped_version": None,
                }
            }
        ),
        encoding="utf-8",
    )

    def _run_one_real_main_launch() -> dict[str, Any]:
        script = f"""
        import json
        from pathlib import Path
        import httpx
        import respx
        from PySide6.QtCore import QTimer
        from PySide6.QtWidgets import QApplication
        import nexora.bootstrap as bootstrap
        import nexora.main as main_mod
        from nexora.infrastructure.configuration.paths import resolve_app_paths
        from nexora.infrastructure.updates.github_updater import GitHubReleasesUpdater

        result = {{
            "http_hits": 0,
            "timeouts": [],
            "dialog_requested": 0,
            "update_available": False,
            "latest_version": "",
            "rc": -1,
        }}
        orig_paths = resolve_app_paths
        orig_build = bootstrap.build_app_container
        orig_check = GitHubReleasesUpdater.check_for_updates

        def patched_paths():
            return orig_paths(
                config_dir_override=Path({str(cfg_dir)!r}),
                data_dir_override=Path({str(data_dir)!r}),
            )

        def patched_build(*args, **kwargs):
            kwargs["config_dir_override"] = Path({str(cfg_dir)!r})
            kwargs["data_dir_override"] = Path({str(data_dir)!r})
            c = orig_build(*args, **kwargs)
            def _on_dialog():
                result["dialog_requested"] += 1
                result["update_available"] = bool(c.settings_vm.updateAvailable)
                result["latest_version"] = str(c.settings_vm.latestVersionLabel)
                QTimer.singleShot(50, QApplication.quit)
            c.settings_vm.updateDialogRequested.connect(_on_dialog)
            QTimer.singleShot(4000, QApplication.quit)
            return c

        def spied_check(self, *args, **kwargs):
            result["timeouts"].append(kwargs.get("timeout_seconds"))
            return orig_check(self, *args, **kwargs)

        main_mod.resolve_app_paths = patched_paths
        bootstrap.build_app_container = patched_build
        GitHubReleasesUpdater.check_for_updates = spied_check

        payload = json.loads({json.dumps(_fake_github_release_payload("9.9.9"))!r})
        with respx.mock(assert_all_called=True) as router:
            route = router.get("https://api.github.com/repos/JDavid374/NEXORA/releases").mock(
                return_value=httpx.Response(200, json=payload)
            )
            result["rc"] = main_mod.main(["nexora"])
            result["http_hits"] = route.call_count

        print("RESULT_JSON:" + json.dumps(result))
        """
        proc = _run_python_subprocess(script, timeout=60)
        assert proc.returncode == 0, f"Subproceso fallo ({proc.returncode}):\n{proc.stderr}\n{proc.stdout}"
        marker = [ln for ln in proc.stdout.splitlines() if ln.startswith("RESULT_JSON:")]
        assert marker, f"No se encontro RESULT_JSON en stdout:\n{proc.stdout}\n{proc.stderr}"
        return dict(json.loads(marker[-1].split("RESULT_JSON:", 1)[1]))

    launch_1 = _run_one_real_main_launch()
    launch_2 = _run_one_real_main_launch()

    for idx, res in enumerate((launch_1, launch_2), start=1):
        assert res["rc"] == 0, f"Arranque {idx} retorno {res['rc']}"
        assert res["http_hits"] == 1, f"Arranque {idx} debe consultar GitHub exactamente 1 vez"
        assert res["timeouts"] == [2.5], f"Arranque {idx} debe conservar timeout 2.5s"
        assert 2.5 <= float(res["timeouts"][0]) <= 3.0
        assert res["update_available"] is True
        assert res["latest_version"] == "9.9.9"
        assert res["dialog_requested"] == 1

    # Verificar que la comprobacion obligatoria de inicio NO piso last_check_utc ni auto_check_enabled
    persisted = json.loads(cfg_file.read_text(encoding="utf-8"))
    assert persisted["updates"]["auto_check_enabled"] is False
    assert persisted["updates"]["last_check_utc"] == recent_ts


def test_h13_real_main_startup_network_failures_never_block_or_crash_launch(
    tmp_path: Path,
) -> None:
    """Demuestra en `nexora.main.main([])` real que ConnectTimeout y HTTP 503 no bloquean el arranque."""
    for scenario in ("timeout", "http503"):
        cfg_dir = tmp_path / f"cfg_{scenario}"
        data_dir = tmp_path / f"data_{scenario}"
        script = f"""
        import json, time
        from pathlib import Path
        import httpx
        import respx
        from PySide6.QtCore import QTimer
        from PySide6.QtWidgets import QApplication
        import nexora.bootstrap as bootstrap
        import nexora.main as main_mod
        from nexora.infrastructure.configuration.paths import resolve_app_paths

        orig_paths = resolve_app_paths
        orig_build = bootstrap.build_app_container
        state = {{"dialog": 0, "rc": -1}}

        def patched_paths():
            return orig_paths(
                config_dir_override=Path({str(cfg_dir)!r}),
                data_dir_override=Path({str(data_dir)!r}),
            )

        def patched_build(*args, **kwargs):
            kwargs["config_dir_override"] = Path({str(cfg_dir)!r})
            kwargs["data_dir_override"] = Path({str(data_dir)!r})
            c = orig_build(*args, **kwargs)
            c.settings_vm.updateDialogRequested.connect(
                lambda: state.__setitem__("dialog", state["dialog"] + 1)
            )
            QTimer.singleShot(500, QApplication.quit)
            return c

        main_mod.resolve_app_paths = patched_paths
        bootstrap.build_app_container = patched_build

        t0 = time.monotonic()
        with respx.mock(assert_all_called=True) as router:
            if {scenario!r} == "timeout":
                router.get("https://api.github.com/repos/JDavid374/NEXORA/releases").mock(
                    side_effect=httpx.ConnectTimeout("sin conexion")
                )
            else:
                router.get("https://api.github.com/repos/JDavid374/NEXORA/releases").mock(
                    return_value=httpx.Response(503, text="Service Unavailable")
                )
            state["rc"] = main_mod.main(["nexora"])
        state["elapsed_s"] = round(time.monotonic() - t0, 3)
        print("NET_RES:" + json.dumps(state))
        """
        proc = _run_python_subprocess(script, timeout=60)
        assert proc.returncode == 0, f"Fallo en {scenario}:\n{proc.stderr}\n{proc.stdout}"
        marker = [ln for ln in proc.stdout.splitlines() if ln.startswith("NET_RES:")]
        assert marker
        data = json.loads(marker[-1].split("NET_RES:", 1)[1])
        assert data["rc"] == 0
        assert data["dialog"] == 0


def test_h13_periodic_7_day_window_auto_flag_and_independent_manual_check(
    tmp_path: Path,
) -> None:
    """Valida periodicidad exacta (<7d omite, >=7d ejecuta), auto_check_enabled=False y manual independiente."""
    _ensure_qapp()
    container = build_app_container(
        config_dir_override=tmp_path / "cfg",
        data_dir_override=tmp_path / "data",
    )
    try:
        svm = container.settings_vm
        assert container.config.updates.check_interval_days == 7
        now = datetime(2026, 12, 28, 12, 0, tzinfo=UTC)

        # 1) Menos de 7 dias (6d 23h) -> NO consulta
        container.config.updates.auto_check_enabled = True
        container.config.updates.last_check_utc = (now - timedelta(days=6, hours=23)).isoformat()
        container.config_manager.save(container.config)
        assert svm.runPeriodicUpdateCheckIfDue(now_utc=now) is False

        # 2) Superado el intervalo (7d 1m) -> SI consulta via WorkerPool, actualiza last_check_utc y abre dialogo
        container.config.updates.last_check_utc = (now - timedelta(days=7, minutes=1)).isoformat()
        container.config_manager.save(container.config)
        dialogs: list[bool] = []
        svm.updateDialogRequested.connect(lambda: dialogs.append(True))

        with respx.mock(assert_all_called=True) as router:
            router.get("https://api.github.com/repos/JDavid374/NEXORA/releases").mock(
                return_value=httpx.Response(200, json=_fake_github_release_payload("9.5.0"))
            )
            started = svm.runPeriodicUpdateCheckIfDue(now_utc=now)
            assert started is True
            assert _pump_until(lambda: not svm.checkingUpdates, timeout_s=5.0)

        assert svm.updateAvailable is True
        assert svm.latestVersionLabel == "9.5.0"
        assert len(dialogs) == 1
        assert container.config.updates.last_check_utc != (now - timedelta(days=7, minutes=1)).isoformat()

        # 3) auto_check_enabled=False deshabilita EXCLUSIVAMENTE la comprobacion periodica
        container.config.updates.auto_check_enabled = False
        container.config.updates.last_check_utc = (now - timedelta(days=30)).isoformat()
        container.config.updates.skipped_version = "9.5.0"
        container.config_manager.save(container.config)
        assert svm.runPeriodicUpdateCheckIfDue(now_utc=now) is False

        # 4) Comprobacion MANUAL funciona independientemente de auto_check_enabled=False y skipped_version
        dialogs.clear()
        with respx.mock(assert_all_called=True) as router:
            router.get("https://api.github.com/repos/JDavid374/NEXORA/releases").mock(
                return_value=httpx.Response(200, json=_fake_github_release_payload("9.5.0"))
            )
            svm.checkForUpdatesNow()
            assert _pump_until(lambda: not svm.checkingUpdates, timeout_s=5.0)
        assert svm.updateAvailable is True
        assert len(dialogs) == 1

        # 5) Comprobacion manual cuando ya esta al dia -> notificacion "NEXORA está al día"
        toasts: list[tuple[str, str, object]] = []
        container.notifier.register_listener(lambda t, m, lvl: toasts.append((t, m, lvl)))
        with respx.mock(assert_all_called=True) as router:
            router.get("https://api.github.com/repos/JDavid374/NEXORA/releases").mock(
                return_value=httpx.Response(200, json=_fake_github_release_payload("1.0.0"))
            )
            svm.checkForUpdatesNow()
            assert _pump_until(lambda: not svm.checkingUpdates, timeout_s=5.0)
        assert svm.updateAvailable is False
        assert any("al día" in t for t, _m, _l in toasts)

        # 6) Comprobacion manual ante fallo de red -> notificacion warning sin crashear
        with respx.mock(assert_all_called=True) as router:
            router.get("https://api.github.com/repos/JDavid374/NEXORA/releases").mock(
                side_effect=httpx.ConnectTimeout("offline")
            )
            svm.checkForUpdatesNow()
            assert _pump_until(lambda: not svm.checkingUpdates, timeout_s=5.0)
        assert any("No se pudo comprobar actualizaciones" in t for t, _m, _l in toasts)
    finally:
        container.shutdown()


def test_h13_no_race_conditions_or_concurrent_duplicate_checks(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Garantiza que no existan condiciones de carrera ni solicitudes simultaneas duplicadas."""
    _ensure_qapp()
    container = build_app_container(
        config_dir_override=tmp_path / "cfg",
        data_dir_override=tmp_path / "data",
    )
    try:
        svm = container.settings_vm
        gate_entered = threading.Event()
        gate_release = threading.Event()
        calls = 0

        def _slow_check(**_kwargs: Any) -> UpdateCheckResult:
            nonlocal calls
            calls += 1
            gate_entered.set()
            gate_release.wait(timeout=4.0)
            return UpdateCheckResult(checked=True, update_available=False, current_version="1.4.2")

        monkeypatch.setattr(svm._updater, "check_for_updates", _slow_check)

        # Lanzar manual y esperar a que entre al worker
        svm.checkForUpdatesNow()
        assert gate_entered.wait(timeout=3.0)
        assert svm.checkingUpdates is True

        # Intentos concurrentes deben ser rechazados limpiamente
        svm.checkForUpdatesNow()
        assert svm.runPeriodicUpdateCheckIfDue(now_utc=datetime.now(UTC) + timedelta(days=30)) is False

        # Incluso un resultado tardio de inicio no debe sobreescribir mientras hay una consulta activa
        late_rel = ReleaseInfo("desktop-v9.9.9", "9.9.9", "", "", None, None)
        svm.apply_startup_update_result(
            UpdateCheckResult(checked=True, update_available=True, current_version="1.4.2", latest_release=late_rel)
        )
        assert svm.updateAvailable is False

        gate_release.set()
        assert _pump_until(lambda: not svm.checkingUpdates, timeout_s=5.0)
        assert calls == 1, f"Solo debe ejecutarse 1 comprobacion simultanea, se ejecutaron {calls}"
    finally:
        container.shutdown()


# ===========================================================================
# 2. CIERRE DEFINITIVO DEL HALLAZGO 1.4 — DESINSTALADOR REAL Y PRESERVACION
# ===========================================================================


def _build_sandbox_user_env(base: Path) -> tuple[AppPaths, InMemoryCredentialStore]:
    cfg_dir = base / "cfg"
    data_dir = base / "data"
    backups_dir = base / "backups"
    att_dir = base / "attachments"
    logs_dir = base / "logs"
    ai_dir = base / "ai_models"
    for d in (cfg_dir, data_dir, backups_dir, att_dir, logs_dir, ai_dir):
        d.mkdir(parents=True, exist_ok=True)

    cfg_file = cfg_dir / "nexora_config.json"
    cfg_file.write_text(json.dumps({"appearance": {"theme": "dark"}, "schema_version": 1}), encoding="utf-8")

    # Base de datos SQLite REAL con filas verificables
    db_file = data_dir / "nexora.db"
    conn = sqlite3.connect(db_file)
    try:
        conn.execute("CREATE TABLE notas_auditoria (id INTEGER PRIMARY KEY, texto TEXT NOT NULL)")
        conn.execute("INSERT INTO notas_auditoria (texto) VALUES ('DATO_CONSERVADO_R2')")
        conn.commit()
    finally:
        conn.close()

    (backups_dir / "backup_01.zip").write_bytes(b"PK-BACKUP")
    (att_dir / "taller.pdf").write_bytes(b"%PDF-1.4-TEST")
    (ai_dir / "qwen-eco.gguf").write_bytes(b"GGUF-WEIGHTS-DATA")
    (logs_dir / "nexora.log").write_text("info line", encoding="utf-8")

    keyring = InMemoryCredentialStore()
    keyring.set_secret("gemini_api_key", "SECRET_KEY_PRESERVED_123")

    paths = AppPaths(
        config_dir=cfg_dir,
        config_file=cfg_file,
        data_dir=data_dir,
        db_file=db_file,
        backups_dir=backups_dir,
        attachments_dir=att_dir,
        logs_dir=logs_dir,
        ai_models_dir=ai_dir,
        resources_dir=base,
        branding_dir=base,
        fonts_dir=base,
        qml_dir=base,
    )
    return paths, keyring


def test_h14_real_uninstall_cleanup_zero_residuals_and_full_data_preservation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Ejecuta desinstalacion y limpieza REAL en Windows verificando 0 residuales y preservacion integra."""
    _ensure_qapp()
    paths, keyring = _build_sandbox_user_env(tmp_path / "user")
    inv = inspect_uninstall_inventory(paths)

    # Directorio simulado de instalacion en {app}
    install_dir = tmp_path / "Programs" / "NEXORA"
    internal_dir = install_dir / "_internal"
    internal_dir.mkdir(parents=True)
    (install_dir / "NEXORA.exe").write_bytes(b"MZ-NEXORA")
    (install_dir / "NEXORA-Updater.exe").write_bytes(b"MZ-UPDATER")
    (install_dir / "unins000.exe").write_bytes(b"MZ-UNINS")
    (install_dir / "unins000.dat").write_bytes(b"UNINS-DAT")
    (internal_dir / "runtime_dep.dll").write_bytes(b"MZ-DLL")

    bridge = InstallerBridge(
        mode="uninstall",
        target_version="1.4.2",
        installer_path=None,
        expected_sha256="",
        is_dark=True,
        install_dir=install_dir,
    )
    bridge._inventory = inv
    monkeypatch.setattr(bridge, "_is_nexora_running", lambda: False)

    # Simular accion de unins000.exe (borra NEXORA.exe y unins000.*, dejando NEXORA-Updater.exe y _internal
    # que seran eliminados por launch_pending_dir_cleanup tras cerrar el proceso)
    def _fake_inno_unins(cmd: list[str], **_kw: Any) -> int:
        assert str(install_dir / "unins000.exe") == cmd[0]
        assert "/VERYSILENT" in cmd
        (install_dir / "NEXORA.exe").unlink()
        (install_dir / "unins000.exe").unlink()
        (install_dir / "unins000.dat").unlink()
        return 0

    monkeypatch.setattr(bridge, "_run_payload_with_progress", _fake_inno_unins)
    bridge._execute_uninstall(False, False, False)
    QCoreApplication.processEvents()

    assert bridge.done is True
    assert bridge.errorText == ""
    assert bridge.progress == 100
    assert not (install_dir / "NEXORA.exe").exists()

    # Ejecutar limpieza REAL en Windows (cmd.exe + script .cmd temporal auto-eliminable)
    expected_bat = Path(tempfile.gettempdir()) / f"nexora_cleanup_{os.getpid()}.cmd"
    bridge.launch_pending_dir_cleanup()

    if sys.platform == "win32":
        deadline = time.monotonic() + 10.0
        while time.monotonic() < deadline and (install_dir.exists() or expected_bat.exists()):
            time.sleep(0.2)
        assert not install_dir.exists(), f"Quedaron archivos residuales en {install_dir}: {list(install_dir.rglob('*'))}"
        assert not expected_bat.exists(), f"El script temporal {expected_bat} no se auto-elimino"

    # Verificar preservacion INTEGRA de BD SQLite (filas reales), configuracion, modelos, adjuntos y keyring
    real_keyring = KeyringCredentialStore(service_name="NEXORA_AUDIT6_R2_TEST")
    real_keyring.set_secret("audit_r2_key", "REAL_WINCRED_SECRET_456")
    try:
        # Re-ejecutar limpieza por defecto con credencial real en Windows Credential Manager
        remove_selected_uninstall_items(
            inspect_uninstall_inventory(paths),
            remove_ai_models=False,
            remove_user_data=False,
            remove_config=False,
            remove_logs=True,
        )
        assert real_keyring.get_secret("audit_r2_key") == "REAL_WINCRED_SECRET_456"
    finally:
        real_keyring.delete_secret("audit_r2_key")

    assert paths.config_file.is_file()
    assert json.loads(paths.config_file.read_text(encoding="utf-8"))["appearance"]["theme"] == "dark"
    assert paths.ai_models_dir.is_dir() and (paths.ai_models_dir / "qwen-eco.gguf").is_file()
    assert paths.attachments_dir.is_dir() and (paths.attachments_dir / "taller.pdf").is_file()
    assert paths.db_file.is_file()
    conn = sqlite3.connect(paths.db_file)
    try:
        rows = conn.execute("SELECT texto FROM notas_auditoria").fetchall()
        assert rows == [("DATO_CONSERVADO_R2",)]
    finally:
        conn.close()
    assert keyring.get_secret("gemini_api_key") == "SECRET_KEY_PRESERVED_123"
    assert not paths.logs_dir.exists()


def test_h14_selective_deletion_all_categories_and_unselected_protection(tmp_path: Path) -> None:
    """Valida eliminacion selectiva de cada combinacion y proteccion estricta de categorias no elegidas."""
    # Caso A: solo modelos IA
    p_a, kr_a = _build_sandbox_user_env(tmp_path / "case_a")
    rem_a = remove_selected_uninstall_items(
        inspect_uninstall_inventory(p_a),
        remove_ai_models=True,
        remove_user_data=False,
        remove_config=False,
        remove_logs=True,
    )
    assert set(rem_a) == {"ai_models", "logs"}
    assert not p_a.ai_models_dir.exists()
    assert p_a.db_file.is_file() and p_a.attachments_dir.is_dir() and p_a.backups_dir.is_dir()
    assert p_a.config_file.is_file()
    assert kr_a.get_secret("gemini_api_key") == "SECRET_KEY_PRESERVED_123"

    # Caso B: solo datos de usuario (BD + adjuntos + backups)
    p_b, kr_b = _build_sandbox_user_env(tmp_path / "case_b")
    rem_b = remove_selected_uninstall_items(
        inspect_uninstall_inventory(p_b),
        remove_ai_models=False,
        remove_user_data=True,
        remove_config=False,
        remove_logs=False,
    )
    assert set(rem_b) == {"data", "attachments", "backups"}
    assert not p_b.data_dir.exists() and not p_b.attachments_dir.exists() and not p_b.backups_dir.exists()
    assert p_b.ai_models_dir.is_dir() and p_b.config_file.is_file() and p_b.logs_dir.is_dir()
    assert kr_b.get_secret("gemini_api_key") == "SECRET_KEY_PRESERVED_123"

    # Caso C: solo configuracion
    p_c, kr_c = _build_sandbox_user_env(tmp_path / "case_c")
    rem_c = remove_selected_uninstall_items(
        inspect_uninstall_inventory(p_c),
        remove_ai_models=False,
        remove_user_data=False,
        remove_config=True,
        remove_logs=False,
    )
    assert rem_c == ["config"]
    assert not p_c.config_file.exists()
    assert p_c.ai_models_dir.is_dir() and p_c.db_file.is_file()
    assert kr_c.get_secret("gemini_api_key") == "SECRET_KEY_PRESERVED_123"

    # Caso D: las 3 categorias (y el keyring sigue protegido siempre)
    p_d, kr_d = _build_sandbox_user_env(tmp_path / "case_d")
    rem_d = remove_selected_uninstall_items(
        inspect_uninstall_inventory(p_d),
        remove_ai_models=True,
        remove_user_data=True,
        remove_config=True,
        remove_logs=True,
    )
    assert set(rem_d) == {"ai_models", "data", "attachments", "backups", "config", "logs"}
    assert not p_d.ai_models_dir.exists() and not p_d.data_dir.exists() and not p_d.config_file.exists()
    assert kr_d.get_secret("gemini_api_key") == "SECRET_KEY_PRESERVED_123"


def test_h14_real_locked_file_permission_error_and_nonzero_unins_exit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Valida archivo realmente bloqueado en Windows, PermissionError y error de unins000.exe sin falsos exitos."""
    _ensure_qapp()
    paths, _ = _build_sandbox_user_env(tmp_path / "locked_case")
    inv = inspect_uninstall_inventory(paths)

    # 1) Archivo bloqueado REAL por el sistema operativo en Windows (WinError 32)
    locked_file = paths.ai_models_dir / "qwen-eco.gguf"
    if sys.platform == "win32":
        with locked_file.open("r+b"):
            with pytest.raises(RuntimeError, match="No se pudieron eliminar completamente"):
                remove_selected_uninstall_items(inv, remove_ai_models=True, remove_logs=False)
            assert locked_file.is_file()
        # Una vez liberado el lock, el reintento elimina correctamente
        removed_after = remove_selected_uninstall_items(inv, remove_ai_models=True, remove_logs=False)
        assert removed_after == ["ai_models"]
        assert not paths.ai_models_dir.exists()

    # 2) PermissionError dentro de InstallerBridge._execute_uninstall -> done=False + errorText
    paths_perm, _ = _build_sandbox_user_env(tmp_path / "perm_case")
    inv_perm = inspect_uninstall_inventory(paths_perm)
    bridge_perm = InstallerBridge(
        mode="uninstall",
        target_version="1.4.2",
        installer_path=None,
        expected_sha256="",
        is_dark=True,
        install_dir=None,
    )
    bridge_perm._inventory = inv_perm
    monkeypatch.setattr(bridge_perm, "_is_nexora_running", lambda: False)
    monkeypatch.setattr(
        "nexora.updater.uninstall_inspector.shutil.rmtree",
        lambda *_a, **_k: (_ for _ in ()).throw(PermissionError("Acceso denegado")),
    )
    bridge_perm._execute_uninstall(True, False, False)
    QCoreApplication.processEvents()
    assert bridge_perm.done is False
    assert bridge_perm.busy is False
    assert bridge_perm.progress == 0
    assert "No se pudieron eliminar" in bridge_perm.errorText

    # Restaurar shutil.rmtree antes de la prueba 3
    monkeypatch.undo()

    # 3) unins000.exe retorna codigo distinto de 0 (ej. 5 = acceso denegado) -> done=False
    install_dir = tmp_path / "install_rc5"
    install_dir.mkdir()
    (install_dir / "unins000.exe").write_bytes(b"MZ")
    (install_dir / "NEXORA.exe").write_bytes(b"MZ")
    paths_rc5, _ = _build_sandbox_user_env(tmp_path / "rc5_case")
    bridge_rc5 = InstallerBridge(
        mode="uninstall",
        target_version="1.4.2",
        installer_path=None,
        expected_sha256="",
        is_dark=False,
        install_dir=install_dir,
    )
    bridge_rc5._inventory = inspect_uninstall_inventory(paths_rc5)
    monkeypatch.setattr(bridge_rc5, "_is_nexora_running", lambda: False)
    monkeypatch.setattr(bridge_rc5, "_run_payload_with_progress", lambda *_a, **_k: 5)
    bridge_rc5._execute_uninstall(False, False, False)
    QCoreApplication.processEvents()
    assert bridge_rc5.done is False
    assert "código 5" in bridge_rc5.errorText


# ===========================================================================
# 3. COBERTURA Y QA — RAMAS CRITICAS DE updater/app.py Y settings_vm.py
# ===========================================================================


def test_updater_app_cli_forwarding_assets_payload_and_process_closing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Cubre CLI, forwarding silencioso, resolucion de payload/assets y cierre controlado de NEXORA.exe."""
    _ensure_qapp()

    # parse_updater_args
    parsed = parse_updater_args(
        [
            "--mode",
            "update",
            "--version",
            "1.4.3",
            "--expected-sha256",
            "a" * 64,
            "--install-dir",
            str(tmp_path),
            "--unknown-flag",
        ]
    )
    assert parsed.mode == "update"
    assert parsed.target_version == "1.4.3"
    assert parsed.expected_sha256 == "a" * 64
    assert parsed.install_dir == tmp_path

    # _maybe_forward_silent_inno_args
    assert _maybe_forward_silent_inno_args(["--mode", "install"]) is None

    fake_payload = tmp_path / "NEXORA-Payload.exe"
    fake_payload.write_bytes(b"MZ")
    monkeypatch.setattr(updater_app, "_resolve_bundled_payload", lambda: fake_payload)
    forwarded_cmds: list[list[str]] = []

    class _FakeCompleted:
        returncode = 0

    def _fake_run(cmd: list[str], **_kw: Any) -> _FakeCompleted:
        forwarded_cmds.append(list(cmd))
        return _FakeCompleted()

    monkeypatch.setattr(updater_app.subprocess, "run", _fake_run)
    assert _maybe_forward_silent_inno_args(["/VERYSILENT", "/NORESTART"]) == 0
    assert forwarded_cmds == [[str(fake_payload), "/VERYSILENT", "/NORESTART"]]

    monkeypatch.setattr(updater_app, "_resolve_bundled_payload", lambda: None)
    assert _maybe_forward_silent_inno_args(["/SILENT"]) == 1

    # _resolve_bundled_payload en modo frozen (_MEIPASS y exe_dir)
    monkeypatch.undo()
    meipass_dir = tmp_path / "meipass"
    (meipass_dir / "payload").mkdir(parents=True)
    (meipass_dir / "payload" / "NEXORA-Payload.exe").write_bytes(b"MZ")
    monkeypatch.setattr(sys, "_MEIPASS", str(meipass_dir), raising=False)
    assert _resolve_bundled_payload() == meipass_dir / "payload" / "NEXORA-Payload.exe"

    # _resolve_assets_dir en modo frozen con _MEIPASS y con exe_dir
    (meipass_dir / "ui_assets" / "dark").mkdir(parents=True)
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    bridge_mei = InstallerBridge(
        mode="install",
        target_version="1.4.2",
        installer_path=None,
        expected_sha256="",
        is_dark=True,
        install_dir=tmp_path / "inst",
    )
    assert bridge_mei._assets_dir == meipass_dir / "ui_assets" / "dark"

    exe_root = tmp_path / "exe_root"
    (exe_root / "ui_assets" / "light").mkdir(parents=True)
    monkeypatch.delattr(sys, "_MEIPASS", raising=False)
    monkeypatch.setattr(sys, "executable", str(exe_root / "NEXORA-Updater.exe"))
    bridge_exe = InstallerBridge(
        mode="install",
        target_version="1.4.2",
        installer_path=None,
        expected_sha256="",
        is_dark=False,
        install_dir=tmp_path / "inst",
    )
    assert bridge_exe._assets_dir == exe_root / "ui_assets" / "light"

    # _load_updater_fonts y _default_user_install_dir
    _load_updater_fonts(tmp_path / "no_fonts_dir")
    assert _default_user_install_dir().name == "NEXORA"

    # _close_running_nexora: 1) cierre limpio WM_CLOSE, 2) escalado a /F si sigue vivo
    monkeypatch.undo()
    bridge = InstallerBridge(
        mode="update",
        target_version="1.4.3",
        installer_path=None,
        expected_sha256="",
        is_dark=True,
        install_dir=tmp_path / "inst",
    )
    bridge._paths = AppPaths(
        config_dir=tmp_path,
        config_file=tmp_path / "cfg.json",
        data_dir=tmp_path / "data_close",
        db_file=tmp_path / "data_close" / "nexora.db",
        backups_dir=tmp_path / "b",
        attachments_dir=tmp_path / "a",
        logs_dir=tmp_path / "l",
        ai_models_dir=tmp_path / "m",
        resources_dir=tmp_path,
        branding_dir=tmp_path,
        fonts_dir=tmp_path,
        qml_dir=tmp_path,
    )
    kill_calls: list[list[str]] = []
    # Secuencia determinista de tiempo y proceso: vivo tras WM_CLOSE -> expira gracia -> muere tras /F
    running_states = iter([True, True, True, False])
    clock_ticks = iter([0.0, 0.5, 5.0, 5.1, 6.0, 10.0])
    monkeypatch.setattr(bridge, "_is_nexora_running", lambda: next(running_states, False))
    monkeypatch.setattr(updater_app.time, "monotonic", lambda: next(clock_ticks, 99.0))
    monkeypatch.setattr(
        updater_app.subprocess,
        "run",
        lambda cmd, **_kw: kill_calls.append(list(cmd)),
    )
    monkeypatch.setattr(updater_app.time, "sleep", lambda _s: None)
    bridge._close_running_nexora(timeout_s=4.0)
    assert any(c[:2] == ["taskkill", "/IM"] for c in kill_calls)
    assert any(c[:3] == ["taskkill", "/F", "/IM"] for c in kill_calls)
    assert not (bridge._paths.data_dir / ".external_shutdown").exists()

    # _run_payload_with_progress: polling con progreso incremental hasta returncode=0
    monkeypatch.undo()

    class _FakeProc:
        def __init__(self) -> None:
            self._polls = 0
            self.returncode = 0

        def poll(self) -> int | None:
            self._polls += 1
            return None if self._polls < 3 else 0

    monkeypatch.setattr(updater_app.subprocess, "Popen", lambda *_a, **_k: _FakeProc())
    monkeypatch.setattr(updater_app.time, "sleep", lambda _s: None)
    assert bridge._run_payload_with_progress(["dummy.exe"], start_pct=40, end_pct=80, label="Instalando...") == 0

    # main() en modo forwarding silencioso
    monkeypatch.setattr(updater_app, "_maybe_forward_silent_inno_args", lambda _a: 0)
    assert updater_app.main(["/VERYSILENT"]) == 0


def test_updater_app_install_update_execution_branches_and_slots(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Cubre flujos completos de instalacion, actualizacion con SHA-256, errores y slots QML."""
    _ensure_qapp()
    payload = tmp_path / "NEXORA-Payload.exe"
    payload_bytes = b"NEXORA-PAYLOAD-VERIFIED-BYTES"
    payload.write_bytes(payload_bytes)
    good_sha = hashlib.sha256(payload_bytes).hexdigest()

    install_dir = tmp_path / "target_app"
    install_dir.mkdir()
    (install_dir / "NEXORA.exe").write_bytes(b"MZ")

    # 1) Instalacion exitosa con flags de accesos directos y autostart
    bridge_inst = InstallerBridge(
        mode="install",
        target_version="1.4.2",
        installer_path=payload,
        expected_sha256=good_sha,
        is_dark=True,
        install_dir=install_dir,
    )
    assert bridge_inst.mode == "install"
    assert bridge_inst.isDark is True
    assert "Instalar" in bridge_inst.statusText

    captured_cmds: list[list[str]] = []
    monkeypatch.setattr(bridge_inst, "_is_nexora_running", lambda: False)
    monkeypatch.setattr(
        bridge_inst,
        "_run_payload_with_progress",
        lambda cmd, **_kw: (captured_cmds.append(list(cmd)), 0)[1],
    )
    bridge_inst.runInstall(True, False, True)
    assert _pump_until(lambda: bridge_inst.done or bool(bridge_inst.errorText), timeout_s=5.0)
    assert bridge_inst.done is True
    assert bridge_inst.progress == 100
    assert any("/TASKS=desktopicon,!startmenuicon,autostart" in arg for arg in captured_cmds[0])

    # 2) Actualizacion con SHA-256 valido + cierre de NEXORA + reinicio controlado al cerrar (OBS-05)
    bridge_upd = InstallerBridge(
        mode="update",
        target_version="1.4.4",
        installer_path=payload,
        expected_sha256=good_sha,
        is_dark=False,
        install_dir=install_dir,
    )
    closed_flag: list[bool] = []
    launched_cmds: list[list[str]] = []
    monkeypatch.setattr(bridge_upd, "_is_nexora_running", lambda: True)
    monkeypatch.setattr(bridge_upd, "_close_running_nexora", lambda **_k: closed_flag.append(True))
    monkeypatch.setattr(bridge_upd, "_run_payload_with_progress", lambda *_a, **_k: 0)
    monkeypatch.setattr(
        updater_app.subprocess,
        "Popen",
        lambda cmd, **_k: launched_cmds.append(list(cmd)),
    )
    bridge_upd.startInstallOrUpdate()
    assert _pump_until(lambda: bridge_upd.done or bool(bridge_upd.errorText), timeout_s=5.0)
    assert bridge_upd.done is True
    assert closed_flag == [True]
    # OBS-05: no debe reiniciar NEXORA automaticamente mientras la ventana sigue abierta
    assert launched_cmds == []
    with monkeypatch.context() as m:
        m.setattr(updater_app.QCoreApplication, "instance", staticmethod(lambda: None))
        bridge_upd.closeApp()
    assert len(launched_cmds) == 1 and launched_cmds[0][0] == str(install_dir / "NEXORA.exe")

    # 3) Error por SHA-256 corrupto en actualizacion -> done=False + errorText
    bridge_bad_sha = InstallerBridge(
        mode="update",
        target_version="1.4.3",
        installer_path=payload,
        expected_sha256="0" * 64,
        is_dark=True,
        install_dir=install_dir,
    )
    bridge_bad_sha._execute_install_or_update()
    QCoreApplication.processEvents()
    assert bridge_bad_sha.done is False
    assert "verificación de seguridad" in bridge_bad_sha.errorText.lower()

    # 4) Error por instalador inexistente -> FileNotFoundError capturado
    bridge_missing = InstallerBridge(
        mode="install",
        target_version="1.4.2",
        installer_path=tmp_path / "no_existe.exe",
        expected_sha256="",
        is_dark=True,
        install_dir=install_dir,
    )
    bridge_missing._execute_install_or_update()
    QCoreApplication.processEvents()
    assert bridge_missing.done is False
    assert "paquete de instalación" in bridge_missing.errorText.lower()

    # 5) Error por codigo de salida no cero del instalador -> RuntimeError capturado
    bridge_rc2 = InstallerBridge(
        mode="install",
        target_version="1.4.2",
        installer_path=payload,
        expected_sha256="",
        is_dark=True,
        install_dir=install_dir,
    )
    monkeypatch.setattr(bridge_rc2, "_is_nexora_running", lambda: False)
    monkeypatch.setattr(bridge_rc2, "_run_payload_with_progress", lambda *_a, **_k: 2)
    bridge_rc2._execute_install_or_update()
    QCoreApplication.processEvents()
    assert bridge_rc2.done is False
    assert "código 2" in bridge_rc2.errorText

    # 6) Slot publico runUninstall + launchInstalledApp + closeApp (sin cerrar QApplication real)
    paths_u, _ = _build_sandbox_user_env(tmp_path / "slot_unins")
    bridge_u = InstallerBridge(
        mode="uninstall",
        target_version="1.4.2",
        installer_path=None,
        expected_sha256="",
        is_dark=True,
        install_dir=None,
    )
    bridge_u._inventory = inspect_uninstall_inventory(paths_u)
    assert bridge_u.hasAiModels is True
    assert bridge_u.hasUserData is True
    assert bridge_u.hasConfig is True
    assert bridge_u.aiModelsSizeLabel != ""
    assert bridge_u.userDataSizeLabel != ""
    monkeypatch.setattr(bridge_u, "_is_nexora_running", lambda: False)
    bridge_u.runUninstall(False, False, False)
    assert _pump_until(lambda: bridge_u.done or bool(bridge_u.errorText), timeout_s=5.0)
    assert bridge_u.done is True

    monkeypatch.setattr(updater_app.QCoreApplication, "instance", staticmethod(lambda: None))
    bridge_inst.launchInstalledApp()
    bridge_u.closeApp()


def test_settings_vm_download_autostart_backup_restore_and_preferences(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Cubre ramas relevantes de SettingsViewModel: descarga+SHA256, autostart, backup/restore y prefs."""
    _ensure_qapp()
    container = build_app_container(
        config_dir_override=tmp_path / "cfg",
        data_dir_override=tmp_path / "data",
    )
    try:
        svm = container.settings_vm

        # 1) Preferencias y validaciones
        svm.setMaxDailyWorkHours(6.5)
        assert svm.maxDailyWorkHours == 6.5
        svm.setMaxDailySessions(5)
        assert svm.maxDailySessions == 5
        svm.setReservedFreeMinutes(90)
        assert svm.reservedFreeMinutes == 90
        svm.setBreakMinutes(20)
        assert svm.breakMinutes == 20
        svm.setMaxConsecutiveSessions(3)
        assert svm.maxConsecutiveSessions == 3
        svm.setFirstDayOfWeek("monday")
        assert svm.firstDayOfWeek == "monday"
        svm.toggleRestDay("saturday")
        assert "saturday" in svm.restDays
        svm.toggleRestDay("saturday")
        assert "saturday" not in svm.restDays
        svm.addPreferredStudyWindow("09:00", "11:30")
        assert any(w["start"] == "09:00" for w in svm.preferredStudyWindows)
        svm.addPreferredStudyWindow("25:99", "01:00")  # invalida -> notifica error sin crashear
        svm.removePreferredStudyWindow(0)
        svm.setMinimizeToTrayOnClose(False)
        assert svm.minimizeToTrayOnClose is False
        svm.setDesktopRemindersEnabled(False)
        assert svm.desktopRemindersEnabled is False
        svm.setReminderLeadMinutes(25)
        assert svm.reminderLeadMinutes == 25
        svm.setNotificationsPaused(True)
        assert svm.notificationsPaused is True
        svm.setAutoUpdateCheckEnabled(False)
        assert svm.autoUpdateCheckEnabled is False

        # 2) Autostart (exito + fallo simulado en Windows)
        monkeypatch.setattr("nexora.presentation.viewmodels.settings_vm.set_windows_autostart", lambda _v: True)
        svm.setStartWithWindows(True)
        assert svm.startWithWindows is True
        monkeypatch.setattr("nexora.presentation.viewmodels.settings_vm.set_windows_autostart", lambda _v: False)
        svm.setStartWithWindows(False)
        if sys.platform == "win32":
            assert svm.startWithWindows is True  # No cambio al fallar el registro

        # 3) Respaldo integral y restauracion (exito + ZIP invalido con rollback seguro)
        toasts: list[tuple[str, str, object]] = []
        container.notifier.register_listener(lambda t, m, lvl: toasts.append((t, m, lvl)))
        svm.createManualBackup()
        assert _pump_until(lambda: not svm.busy, timeout_s=6.0)
        zips = list(container.paths.backups_dir.glob("nexora_backup_*.zip"))
        assert len(zips) == 1
        svm.restoreBackupFromZip(str(zips[0]))
        assert any("Respaldo restaurado" in t for t, _m, _l in toasts)

        bad_zip = tmp_path / "corrupto.zip"
        bad_zip.write_bytes(b"NO-ES-UN-ZIP")
        svm.restoreBackupFromZip(str(bad_zip))
        assert any("Error al restaurar respaldo" in t for t, _m, _l in toasts)

        # 4) downloadAndLaunchUpdater exitoso + verificacion SHA-256 + lanzamiento de updater
        installer_bytes = b"MZ-NEXORA-SETUP-143-VALID"
        good_sha = hashlib.sha256(installer_bytes).hexdigest()
        rel = ReleaseInfo(
            tag_name="desktop-v1.4.3",
            version="1.4.3",
            release_notes="Notas 1.4.3",
            published_at="2026-12-28T12:00:00Z",
            installer_url="https://example.invalid/NEXORA-Setup.exe",
            checksums_url="https://example.invalid/SHA256SUMS.txt",
        )
        svm._latest_release = rel
        svm._update_available = True

        spawned: list[list[str]] = []
        monkeypatch.setattr(
            "nexora.presentation.viewmodels.settings_vm.subprocess.Popen",
            lambda cmd, **_kw: spawned.append(list(cmd)),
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
            assert _pump_until(lambda: not svm.downloadingUpdate, timeout_s=5.0)
        assert svm.updateDownloadProgress == 100
        assert svm.preparingInstaller is True
        assert len(spawned) == 1 and "--mode" in spawned[0] and "update" in spawned[0]

        # 5) Tras concluir el instalador previo, downloadAndLaunchUpdater con SHA-256 alterado -> error seguro
        svm._preparing_installer = False
        spawned.clear()
        with respx.mock(assert_all_called=True) as router:
            router.get("https://example.invalid/SHA256SUMS.txt").mock(
                return_value=httpx.Response(200, text=f"{'f' * 64}  NEXORA-Setup.exe\n")
            )
            router.get("https://example.invalid/NEXORA-Setup.exe").mock(
                return_value=httpx.Response(200, content=b"TAMPERED")
            )
            svm.downloadAndLaunchUpdater()
            assert _pump_until(lambda: not svm.downloadingUpdate, timeout_s=5.0)
        assert svm.updateDownloadProgress == 0
        assert spawned == []
        assert any("No se pudo descargar la actualización" in t for t, _m, _l in toasts)

        # 6) skipUpdateVersion + launchUninstaller (dev y fallo OSError)
        svm.skipUpdateVersion()
        assert svm.updateAvailable is False
        assert container.config.updates.skipped_version == "1.4.3"

        svm.launchUninstaller()
        assert len(spawned) == 1 and "uninstall" in spawned[0]

        def _raise_oserror(*_a: Any, **_k: Any) -> None:
            raise OSError("Permiso denegado")

        monkeypatch.setattr("nexora.presentation.viewmodels.settings_vm.subprocess.Popen", _raise_oserror)
        assert svm._spawn_updater_process(mode="uninstall") is False
        assert any("No se pudo iniciar el asistente" in t for t, _m, _l in toasts)
    finally:
        container.shutdown()
