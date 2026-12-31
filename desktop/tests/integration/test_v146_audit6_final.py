"""Suite de verificación integral — NEXORA Desktop v1.4.6.

Cubre el alcance autorizado de v1.4.6:
- OBS-06: Eliminación de duplicación visual del mensaje «¡NEXORA se ha instalado correctamente!»
  (y mensajes finales/de error equivalentes en modos install, update y uninstall).
- OBS-07: Inicio automático completamente silencioso con Windows (--autostart) sin splash,
  sin parpadeo del dashboard incluso cuando window.maximized=True, disponibilidad operativa en
  bandeja y restauración correcta a maximizado, preservando el arranque manual normal.
- Gestión e información de almacenamiento:
  - Modelos de IA, Adjuntos, Copias de seguridad, Caché, Base de datos/configuración,
    total utilizado por NEXORA y espacio disponible real en disco.
  - Cero doble conteo ante rutas solapadas o enlaces duros.
  - Tolerancia a carpetas inexistentes (sin crearlas), vacías y PermissionError.
  - Garantía estricta de solo lectura durante el cálculo y limpieza explícita segura de caché.
  - Cálculo asíncrono en SettingsViewModel + renderizado limpio en SettingsPage.qml.
- Coherencia integral de versionado 1.4.6.
"""

from __future__ import annotations

import hashlib
import importlib.metadata
import json
import os
import subprocess
import sys
import textwrap
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from PySide6.QtCore import QObject
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtWidgets import QApplication

import nexora
from nexora.application.use_cases.settings.storage_management import (
    ClearSafeCacheUseCase,
    GetStorageSummaryUseCase,
)
from nexora.bootstrap import build_app_container, teardown_qml_engine, wire_qml_engine
from nexora.domain.entities.storage import (
    CacheCleanupResult,
    StorageCategoryUsage,
    format_storage_bytes,
)
from nexora.infrastructure.configuration.paths import resolve_app_paths
from nexora.infrastructure.system.storage_inspector import LocalStorageInspector
from nexora.updater.app import InstallerBridge

DESKTOP_DIR = Path(__file__).resolve().parents[2]
PACKAGING_DIR = DESKTOP_DIR / "packaging"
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


def _subprocess_env() -> dict[str, str]:
    env = os.environ.copy()
    env["QT_QPA_PLATFORM"] = "offscreen"
    env["QT_QUICK_CONTROLS_STYLE"] = "Basic"
    src_path = str(DESKTOP_DIR / "src")
    root_path = str(DESKTOP_DIR)
    existing = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = os.pathsep.join(p for p in (src_path, root_path, existing) if p)
    return env


def _collect_visible_qml_texts(root: QObject) -> list[str]:
    """Recorre todos los ítems QML visibles (incluyendo ancestros visibles) y extrae sus textos."""
    results: list[str] = []

    def _is_effectively_visible(obj: QObject) -> bool:
        cur: Any = obj
        while cur is not None:
            vis = cur.property("visible")
            if vis is False:
                return False
            parent_item = cur.parentItem() if hasattr(cur, "parentItem") else None
            cur = parent_item
        return True

    for child in root.findChildren(QObject):
        txt = child.property("text")
        if isinstance(txt, str) and txt.strip() and _is_effectively_visible(child):
            results.append(txt.strip())
    return results


# ===========================================================================
# OBS-06 — MENSAJE ÚNICO DE INSTALACIÓN EXITOSA (SIN DUPLICACIÓN)
# ===========================================================================


def test_obs06_installer_shows_single_success_and_error_messages(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verifica que el mensaje de éxito/error aparece exactamente una vez en install/uninstall/update."""
    app = _ensure_qapp()
    payload = tmp_path / "NEXORA-Payload.exe"
    payload_bytes = b"MZ-NEXORA-146-PAYLOAD"
    payload.write_bytes(payload_bytes)
    good_sha = hashlib.sha256(payload_bytes).hexdigest()
    install_dir = tmp_path / "Programs" / "NEXORA"
    install_dir.mkdir(parents=True)
    (install_dir / "NEXORA.exe").write_bytes(b"MZ-NEXORA")

    # 1) Modo INSTALL exitoso -> "¡NEXORA se ha instalado correctamente!" aparece EXACTAMENTE una vez
    bridge_install = InstallerBridge(
        mode="install",
        target_version="1.4.6",
        installer_path=payload,
        expected_sha256="",
        is_dark=False,
        install_dir=install_dir,
    )
    monkeypatch.setattr(bridge_install, "_is_nexora_running", lambda: False)
    monkeypatch.setattr(bridge_install, "_run_payload_with_progress", lambda *_a, **_k: 0)
    monkeypatch.setattr(
        "nexora.infrastructure.system.windows_autostart.set_windows_autostart",
        lambda _enabled: True,
    )

    warnings_qml: list[str] = []
    eng_inst = QQmlApplicationEngine()
    eng_inst.warnings.connect(lambda ws: warnings_qml.extend(w.toString() for w in ws))
    try:
        eng_inst.rootContext().setContextProperty("installerBridge", bridge_install)
        eng_inst.load(str(QML_INSTALLER))
        assert eng_inst.rootObjects()
        root_inst = eng_inst.rootObjects()[0]

        status_lbl = root_inst.findChild(QObject, "installerStatusText")
        banner = root_inst.findChild(QObject, "updaterResultBanner")
        assert status_lbl is not None and banner is not None
        assert bool(status_lbl.property("visible")) is True
        assert bool(banner.property("visible")) is False

        bridge_install.runInstall(True, True, False)
        assert _pump_until(lambda: bridge_install.done, timeout_s=5.0)
        app.processEvents()

        assert bool(status_lbl.property("visible")) is False
        assert bool(banner.property("visible")) is True
        assert bool(root_inst.property("showProgressBar")) is False
        visible_texts = _collect_visible_qml_texts(root_inst)
        success_hits = [t for t in visible_texts if "NEXORA se ha instalado correctamente" in t]
        assert len(success_hits) == 1, f"Se esperaba 1 confirmación visible, encontradas: {success_hits}"
    finally:
        teardown_qml_engine(eng_inst)

    # 2) Modo UPDATE con error de SHA-256 -> el error aparece EXACTAMENTE una vez
    bridge_err = InstallerBridge(
        mode="update",
        target_version="1.4.6",
        installer_path=payload,
        expected_sha256="0" * 64,
        is_dark=True,
        install_dir=install_dir,
    )
    eng_err = QQmlApplicationEngine()
    eng_err.warnings.connect(lambda ws: warnings_qml.extend(w.toString() for w in ws))
    try:
        eng_err.rootContext().setContextProperty("installerBridge", bridge_err)
        eng_err.load(str(QML_INSTALLER))
        assert eng_err.rootObjects()
        root_err = eng_err.rootObjects()[0]

        bridge_err._execute_install_or_update()
        app.processEvents()
        assert bool(root_err.property("showProgressBar")) is False
        status_err = root_err.findChild(QObject, "installerStatusText")
        assert status_err is not None and bool(status_err.property("visible")) is False
        visible_err_texts = _collect_visible_qml_texts(root_err)
        err_hits = [t for t in visible_err_texts if "verificación de seguridad" in t.lower()]
        assert len(err_hits) == 1, f"Error duplicado en UI: {err_hits}"
    finally:
        teardown_qml_engine(eng_err)

    # 3) Modo UPDATE exitoso -> banner único y stepper completado
    bridge_upd = InstallerBridge(
        mode="update",
        target_version="1.4.6",
        installer_path=payload,
        expected_sha256=good_sha,
        is_dark=True,
        install_dir=install_dir,
    )
    monkeypatch.setattr(bridge_upd, "_is_nexora_running", lambda: False)
    monkeypatch.setattr(bridge_upd, "_run_payload_with_progress", lambda *_a, **_k: 0)
    eng_upd = QQmlApplicationEngine()
    eng_upd.warnings.connect(lambda ws: warnings_qml.extend(w.toString() for w in ws))
    try:
        eng_upd.rootContext().setContextProperty("installerBridge", bridge_upd)
        eng_upd.load(str(QML_INSTALLER))
        assert eng_upd.rootObjects()
        root_upd = eng_upd.rootObjects()[0]

        bridge_upd.startInstallOrUpdate()
        assert _pump_until(lambda: bridge_upd.done, timeout_s=5.0)
        app.processEvents()
        status_upd = root_upd.findChild(QObject, "installerStatusText")
        banner_upd = root_upd.findChild(QObject, "updaterResultBanner")
        assert status_upd is not None and bool(status_upd.property("visible")) is False
        assert banner_upd is not None and bool(banner_upd.property("visible")) is True
    finally:
        teardown_qml_engine(eng_upd)

    assert not warnings_qml, f"Advertencias QML en NexoraInstallerWindow: {warnings_qml}"


# ===========================================================================
# OBS-07 — INICIO AUTOMÁTICO SILENCIOSO SIN PARPADEO DEL DASHBOARD
# ===========================================================================


def test_obs07_autostart_never_flashes_maximized_dashboard_and_restores_cleanly(
    tmp_path: Path,
) -> None:
    """Demuestra cero transiciones visibles durante --autostart incluso con window.maximized=True."""
    cfg_dir = tmp_path / "cfg"
    data_dir = tmp_path / "data"
    cfg_dir.mkdir(parents=True)
    # Configurar explícitamente window.maximized=True (el disparador del parpadeo en v1.4.5)
    (cfg_dir / "nexora_config.json").write_text(
        json.dumps(
            {
                "window": {
                    "width": 1280,
                    "height": 760,
                    "maximized": True,
                }
            }
        ),
        encoding="utf-8",
    )

    script = textwrap.dedent(
        f"""
        import json
        from pathlib import Path
        from PySide6.QtCore import QTimer
        from PySide6.QtGui import QWindow
        from PySide6.QtWidgets import QApplication
        import nexora.main as main_mod
        import nexora.bootstrap as boot_mod
        from nexora.infrastructure.configuration.paths import resolve_app_paths
        from nexora.infrastructure.updates.github_updater import GitHubReleasesUpdater, UpdateCheckResult
        from nexora.presentation.tray_controller import SystemTrayController

        orig_resolve = boot_mod.resolve_app_paths
        def _fake_paths(**kwargs):
            return orig_resolve(
                config_dir_override=Path({str(cfg_dir)!r}),
                data_dir_override=Path({str(data_dir)!r}),
            )
        boot_mod.resolve_app_paths = _fake_paths
        main_mod.resolve_app_paths = _fake_paths

        GitHubReleasesUpdater.check_for_updates = lambda self, **kw: UpdateCheckResult(
            checked=True, update_available=False, current_version="1.4.6"
        )

        # Garantizar bandeja disponible en offscreen para ejercitar el flujo real de Windows
        tray_holder = {{}}
        orig_tray_init = SystemTrayController.__init__
        def _patched_tray_init(self, *args, **kwargs):
            orig_tray_init(self, *args, **kwargs)
            tray_holder["tray"] = self
        SystemTrayController.__init__ = _patched_tray_init
        SystemTrayController.is_available = property(lambda _self: True)

        state = {{
            "splash_created": False,
            "visible_during_load": None,
            "visibility_transitions_before_restore": [],
            "visible_true_events_before_restore": 0,
            "visible_at_exec": None,
            "visible_after_restore": None,
            "maximized_after_restore": None,
            "initial_visible_prop_after_restore": None,
        }}
        restoring = {{"active": False}}

        orig_pump = main_mod._pump_splash
        def _spy_pump(app_inst, splash_obj, msg, pct):
            if splash_obj is not None:
                state["splash_created"] = True
            return orig_pump(app_inst, splash_obj, msg, pct)
        main_mod._pump_splash = _spy_pump

        orig_wire = boot_mod.wire_qml_engine
        root_holder = {{}}
        container_holder = {{}}
        def _spy_wire(engine, container):
            container_holder["c"] = container
            orig_wire(engine, container)
            if engine.rootObjects():
                rw = engine.rootObjects()[0]
                root_holder["rw"] = rw
                state["visible_during_load"] = bool(rw.isVisible()) if isinstance(rw, QWindow) else None
                if isinstance(rw, QWindow):
                    def _on_vis(val):
                        if not restoring["active"]:
                            state["visibility_transitions_before_restore"].append(("visible", bool(val)))
                            if val:
                                state["visible_true_events_before_restore"] += 1
                    def _on_visibility(vis):
                        if not restoring["active"]:
                            state["visibility_transitions_before_restore"].append(("visibility", int(vis)))
                            if vis != QWindow.Visibility.Hidden:
                                state["visible_true_events_before_restore"] += 1
                    rw.visibleChanged.connect(_on_vis)
                    rw.visibilityChanged.connect(_on_visibility)
        boot_mod.wire_qml_engine = _spy_wire

        orig_exec = QApplication.exec
        def _spy_exec(*_args):
            rw = root_holder.get("rw")
            state["visible_at_exec"] = bool(rw.isVisible()) if isinstance(rw, QWindow) else None

            def _do_restore():
                restoring["active"] = True
                tray_holder["tray"].restoreRequested.emit()
                QApplication.processEvents()
                if isinstance(rw, QWindow):
                    state["visible_after_restore"] = bool(rw.isVisible())
                    state["maximized_after_restore"] = (
                        rw.visibility() == QWindow.Visibility.Maximized
                    )
                state["initial_visible_prop_after_restore"] = bool(
                    container_holder["c"].shell_vm.initialWindowVisible
                )
                QApplication.instance().quit()

            # Esperar 450 ms (superior al timer de tutoriales 320 ms) para verificar cero ventanas transitorias
            QTimer.singleShot(450, _do_restore)
            return orig_exec()
        QApplication.exec = staticmethod(_spy_exec)

        rc = main_mod.main(["nexora", "--autostart"])
        state["rc"] = rc
        print("OBS07_JSON:" + json.dumps(state))
        """
    )

    proc = subprocess.run(
        [sys.executable, "-c", script],
        capture_output=True,
        text=True,
        env=_subprocess_env(),
        timeout=60,
        check=False,
    )
    assert proc.returncode == 0, f"STDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
    line = next(ln for ln in proc.stdout.splitlines() if ln.startswith("OBS07_JSON:"))
    res = json.loads(line.split("OBS07_JSON:", 1)[1])
    assert res["rc"] == 0
    assert res["splash_created"] is False
    assert res["visible_during_load"] is False
    assert res["visible_true_events_before_restore"] == 0, (
        f"Se detectó parpadeo de ventana durante --autostart: {res['visibility_transitions_before_restore']}"
    )
    assert res["visible_at_exec"] is False
    assert res["visible_after_restore"] is True
    assert res["maximized_after_restore"] is True
    assert res["initial_visible_prop_after_restore"] is True


def test_obs07_manual_launch_still_shows_maximized_window_normally(tmp_path: Path) -> None:
    """Verifica que iniciar NEXORA manualmente sigue mostrando el splash y la ventana maximizada."""
    cfg_dir = tmp_path / "cfg_manual"
    data_dir = tmp_path / "data_manual"
    cfg_dir.mkdir(parents=True)
    (cfg_dir / "nexora_config.json").write_text(
        json.dumps({"window": {"width": 1280, "height": 760, "maximized": True}}),
        encoding="utf-8",
    )

    script = textwrap.dedent(
        f"""
        import json
        from pathlib import Path
        from PySide6.QtCore import QTimer
        from PySide6.QtGui import QWindow
        from PySide6.QtWidgets import QApplication
        import nexora.main as main_mod
        import nexora.bootstrap as boot_mod
        from nexora.infrastructure.updates.github_updater import GitHubReleasesUpdater, UpdateCheckResult

        orig_resolve = boot_mod.resolve_app_paths
        def _fake_paths(**kwargs):
            return orig_resolve(
                config_dir_override=Path({str(cfg_dir)!r}),
                data_dir_override=Path({str(data_dir)!r}),
            )
        boot_mod.resolve_app_paths = _fake_paths
        main_mod.resolve_app_paths = _fake_paths
        GitHubReleasesUpdater.check_for_updates = lambda self, **kw: UpdateCheckResult(
            checked=True, update_available=False, current_version="1.4.6"
        )

        state = {{"splash_created": False, "visible_at_exec": False, "maximized_at_exec": False}}
        orig_pump = main_mod._pump_splash
        def _spy_pump(app_inst, splash_obj, msg, pct):
            if splash_obj is not None:
                state["splash_created"] = True
            return orig_pump(app_inst, splash_obj, msg, pct)
        main_mod._pump_splash = _spy_pump

        orig_wire = boot_mod.wire_qml_engine
        root_holder = {{}}
        def _spy_wire(engine, container):
            orig_wire(engine, container)
            if engine.rootObjects():
                root_holder["rw"] = engine.rootObjects()[0]
        boot_mod.wire_qml_engine = _spy_wire

        orig_exec = QApplication.exec
        def _spy_exec(*_args):
            rw = root_holder.get("rw")
            if isinstance(rw, QWindow):
                state["visible_at_exec"] = bool(rw.isVisible())
                state["maximized_at_exec"] = rw.visibility() == QWindow.Visibility.Maximized
            QTimer.singleShot(50, QApplication.instance().quit)
            return orig_exec()
        QApplication.exec = staticmethod(_spy_exec)

        state["rc"] = main_mod.main(["nexora"])
        print("OBS07_MANUAL:" + json.dumps(state))
        """
    )

    proc = subprocess.run(
        [sys.executable, "-c", script],
        capture_output=True,
        text=True,
        env=_subprocess_env(),
        timeout=60,
        check=False,
    )
    assert proc.returncode == 0, f"STDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
    line = next(ln for ln in proc.stdout.splitlines() if ln.startswith("OBS07_MANUAL:"))
    res = json.loads(line.split("OBS07_MANUAL:", 1)[1])
    assert res["rc"] == 0
    assert res["splash_created"] is True
    assert res["visible_at_exec"] is True
    assert res["maximized_at_exec"] is True


# ===========================================================================
# GESTIÓN E INFORMACIÓN DE ALMACENAMIENTO (#2)
# ===========================================================================


def test_storage_domain_formatting_and_invariants() -> None:
    """Valida el formateo determinista de bytes y validaciones del dominio de almacenamiento."""
    assert format_storage_bytes(-50) == "0 B"
    assert format_storage_bytes(0) == "0 B"
    assert format_storage_bytes(512) == "512 B"
    assert format_storage_bytes(1536) == "1.50 KB"
    assert format_storage_bytes(12 * 1024 * 1024) == "12.0 MB"
    assert format_storage_bytes(250 * 1024 * 1024) == "250 MB"
    assert format_storage_bytes(2 * 1024**3) == "2.00 GB"
    assert format_storage_bytes(3 * 1024**4) == "3.00 TB"

    with pytest.raises(ValueError):
        StorageCategoryUsage(
            key="ai_models", label="IA", description="desc", size_bytes=-1, file_count=0
        )

    cleanup = CacheCleanupResult(removed_files=2, freed_bytes=4096)
    assert cleanup.freed_label == "4.00 KB"


def test_storage_inspector_real_sizes_deduplication_and_readonly_guarantee(tmp_path: Path) -> None:
    """Verifica cálculo real exacto por categoría, cero doble conteo (hardlinks) y solo lectura."""
    cfg_dir = tmp_path / "cfg"
    base_data = tmp_path / "local"
    paths = resolve_app_paths(config_dir_override=cfg_dir, data_dir_override=base_data)
    paths.ensure_runtime_dirs()
    paths.ai_models_dir.mkdir(parents=True, exist_ok=True)
    (paths.data_dir / "updates").mkdir(parents=True, exist_ok=True)
    paths.exports_dir.mkdir(parents=True, exist_ok=True)

    # Sembrar tamaños exactos conocidos
    (paths.ai_models_dir / "qwen-eco.gguf").write_bytes(b"A" * 5000)
    att_file = paths.attachments_dir / "assisgo_doc.pdf"
    att_file.write_bytes(b"B" * 2000)
    (paths.backups_dir / "backup_1.zip").write_bytes(b"C" * 3000)
    (paths.data_dir / "updates" / "NEXORA-Setup.exe").write_bytes(b"D" * 1500)
    (paths.exports_dir / "calendario.ics").write_bytes(b"E" * 500)
    (paths.logs_dir / "nexora.log").write_bytes(b"F" * 400)
    paths.db_file.write_bytes(b"G" * 1200)
    paths.config_file.write_bytes(b"H" * 300)

    # Crear enlace duro en backups apuntando al mismo archivo de adjuntos -> NO debe contarse dos veces
    hardlink_path = paths.backups_dir / "hardlink_same_inode.pdf"
    os.link(att_file, hardlink_path)

    # Capturar estado previo para demostrar solo lectura
    before_snapshot = sorted(
        (str(p.relative_to(tmp_path)), p.stat().st_size, p.stat().st_mtime_ns)
        for p in tmp_path.rglob("*")
        if p.is_file()
    )

    uc = GetStorageSummaryUseCase(LocalStorageInspector(paths))
    summary = uc.execute()

    # Verificar que no se modificó, creó ni eliminó ningún archivo
    after_snapshot = sorted(
        (str(p.relative_to(tmp_path)), p.stat().st_size, p.stat().st_mtime_ns)
        for p in tmp_path.rglob("*")
        if p.is_file()
    )
    assert after_snapshot == before_snapshot

    cat_ai = summary.get_category("ai_models")
    cat_att = summary.get_category("attachments")
    cat_bkp = summary.get_category("backups")
    cat_cache = summary.get_category("cache")
    cat_core = summary.get_category("core_data")
    assert cat_ai and cat_att and cat_bkp and cat_cache and cat_core

    assert cat_ai.size_bytes == 5000 and cat_ai.file_count == 1
    assert cat_att.size_bytes == 2000 and cat_att.file_count == 1
    # El hardlink en backups apunta al mismo inodo ya contado en attachments -> solo cuenta backup_1.zip (3000)
    assert cat_bkp.size_bytes == 3000 and cat_bkp.file_count == 1
    assert cat_cache.size_bytes == 1500 + 500 + 400 and cat_cache.file_count == 3
    assert summary.cleanable_cache_bytes == 1500 + 500 and summary.cleanable_cache_files == 2
    assert cat_core.size_bytes == 1200 + 300 and cat_core.file_count == 2

    expected_total = 5000 + 2000 + 3000 + 2400 + 1500
    assert summary.total_nexora_bytes == expected_total
    assert summary.total_nexora_bytes == sum(c.size_bytes for c in summary.categories)
    assert summary.total_file_count == 8
    assert summary.disk_total_bytes > 0
    assert summary.disk_available_bytes > 0
    assert summary.disk_available_bytes <= summary.disk_total_bytes
    assert summary.inaccessible_entries == 0
    assert summary.warnings == ()

    # Comprobar representación de vista (porcentajes suman ~100%)
    view = summary.to_view_dict()
    assert len(view["categories"]) == 5
    assert sum(c["sharePercent"] for c in view["categories"]) == pytest.approx(100.0, abs=0.5)


def test_storage_inspector_handles_nonexistent_and_empty_dirs_without_creating_them(
    tmp_path: Path,
) -> None:
    """Carpetas inexistentes o vacías devuelven 0 B sin fallar y sin crear directorios."""
    cfg_dir = tmp_path / "missing_cfg"
    base_data = tmp_path / "missing_local"
    paths = resolve_app_paths(config_dir_override=cfg_dir, data_dir_override=base_data)

    summary = GetStorageSummaryUseCase(LocalStorageInspector(paths)).execute()
    assert summary.total_nexora_bytes == 0
    assert summary.total_file_count == 0
    assert summary.inaccessible_entries == 0
    assert summary.disk_available_bytes > 0
    assert all(not c.exists and c.size_bytes == 0 for c in summary.categories)
    # No debe crear carpetas inexistentes durante una consulta
    assert not cfg_dir.exists()
    assert not base_data.exists()


def test_storage_inspector_handles_permission_errors_resiliently(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Ante PermissionError en una carpeta o archivo, reporta advertencia y continúa el resto."""
    cfg_dir = tmp_path / "cfg_perm"
    base_data = tmp_path / "local_perm"
    paths = resolve_app_paths(config_dir_override=cfg_dir, data_dir_override=base_data)
    paths.ensure_runtime_dirs()
    paths.ai_models_dir.mkdir(parents=True, exist_ok=True)
    (paths.ai_models_dir / "ok_model.gguf").write_bytes(b"X" * 4096)
    (paths.backups_dir / "locked_backup.zip").write_bytes(b"Y" * 1024)
    paths.db_file.write_bytes(b"Z" * 512)

    orig_scandir = os.scandir

    def _patched_scandir(target: Any) -> Any:
        if Path(target).resolve() == paths.backups_dir.resolve():
            raise PermissionError("Acceso denegado simulado en backups")
        return orig_scandir(target)

    monkeypatch.setattr(os, "scandir", _patched_scandir)

    summary = GetStorageSummaryUseCase(LocalStorageInspector(paths)).execute()
    cat_ai = summary.get_category("ai_models")
    cat_bkp = summary.get_category("backups")
    cat_core = summary.get_category("core_data")
    assert cat_ai is not None and cat_ai.size_bytes == 4096
    assert cat_bkp is not None and cat_bkp.inaccessible_count == 1 and cat_bkp.size_bytes == 0
    assert cat_core is not None and cat_core.size_bytes == 512
    assert summary.inaccessible_entries == 1
    assert any("backups" in w.lower() or "acceso denegado" in w.lower() for w in summary.warnings)


def test_storage_viewmodel_async_explicit_cleanup_and_settings_qml_integration(
    tmp_path: Path,
) -> None:
    """Valida cálculo asíncrono, limpieza explícita segura de caché y renderizado en SettingsPage.qml."""
    app = _ensure_qapp()
    cfg_dir = tmp_path / "cfg_ui"
    data_dir = tmp_path / "local_ui"
    container = build_app_container(
        config_dir_override=cfg_dir,
        data_dir_override=data_dir,
    )
    paths = container.paths
    paths.ai_models_dir.mkdir(parents=True, exist_ok=True)
    (paths.ai_models_dir / "modelo_prueba.gguf").write_bytes(b"M" * 8192)
    (paths.attachments_dir / "apunte.txt").write_bytes(b"T" * 2048)
    (paths.backups_dir / "respaldo.zip").write_bytes(b"B" * 4096)
    (paths.data_dir / "updates").mkdir(parents=True, exist_ok=True)
    upd_tmp = paths.data_dir / "updates" / "installer_viejo.exe"
    upd_tmp.write_bytes(b"U" * 6000)
    paths.exports_dir.mkdir(parents=True, exist_ok=True)
    exp_tmp = paths.exports_dir / "temp.ics"
    exp_tmp.write_bytes(b"E" * 1000)

    engine = QQmlApplicationEngine()
    qml_warnings: list[str] = []
    engine.warnings.connect(lambda ws: qml_warnings.extend(w.toString() for w in ws))
    try:
        wire_qml_engine(engine, container)
        root = engine.rootObjects()[0]
        container.router.navigate("settings")
        app.processEvents()

        # Esperar a que termine el cálculo asíncrono disparado al entrar en Configuración
        assert _pump_until(
            lambda: container.settings_vm.storageLoaded and not container.settings_vm.storageLoading,
            timeout_s=5.0,
        )
        app.processEvents()

        svm = container.settings_vm
        assert len(svm.storageCategories) == 5
        assert svm.storageTotalBytes >= 8192 + 2048 + 4096 + 7000
        assert svm.storageAvailableBytes > 0
        assert svm.storageCleanableCacheBytes == 7000
        assert svm.storageCleanableCacheFiles == 2

        # Comprobar nodos QML visibles y sin errores
        storage_card = root.findChild(QObject, "settingsStorageCard")
        total_txt = root.findChild(QObject, "storageTotalLabelText")
        avail_txt = root.findChild(QObject, "storageAvailableLabelText")
        clear_btn = root.findChild(QObject, "storageClearCacheButton")
        confirm_popup = root.findChild(QObject, "confirmClearCachePopup")
        assert storage_card is not None
        assert total_txt is not None and total_txt.property("text") == svm.storageTotalLabel
        assert avail_txt is not None and avail_txt.property("text") == svm.storageAvailableLabel
        assert clear_btn is not None and bool(clear_btn.property("enabled")) is True
        assert confirm_popup is not None

        # Antes de confirmar explícitamente, ningún archivo temporal ha sido borrado
        assert upd_tmp.exists() and exp_tmp.exists()

        # Ejecutar limpieza explícita tras confirmación
        svm.clearSafeCache()
        assert _pump_until(
            lambda: (
                not svm.storageCleaning
                and not svm.storageLoading
                and svm.storageCleanableCacheBytes == 0
            ),
            timeout_s=5.0,
        )

        # Solo se eliminaron archivos temporales regenerables; todos los datos de usuario siguen intactos
        assert not upd_tmp.exists()
        assert not exp_tmp.exists()
        assert (paths.ai_models_dir / "modelo_prueba.gguf").exists()
        assert (paths.attachments_dir / "apunte.txt").exists()
        assert (paths.backups_dir / "respaldo.zip").exists()
        assert paths.db_file.exists()
        assert paths.config_file.exists()

        # Comprobar caso de uso ClearSafeCacheUseCase cuando ya está limpia
        empty_res = ClearSafeCacheUseCase(LocalStorageInspector(paths)).execute()
        assert empty_res.removed_files == 0 and empty_res.freed_bytes == 0
    finally:
        teardown_qml_engine(engine)
        container.shutdown()

    assert not qml_warnings, f"Advertencias QML en SettingsPage almacenamiento: {qml_warnings}"


# ===========================================================================
# COHERENCIA DE VERSIONADO 1.4.6
# ===========================================================================


def test_v146_version_coherence_all_sources(tmp_path: Path) -> None:
    """Verifica coherencia estricta de versión 1.4.6 en código, empaquetado y ViewModels."""
    _ensure_qapp()
    assert nexora.__version__ == "1.4.6"
    assert importlib.metadata.version("nexora") == "1.4.6"
    assert 'version = "1.4.6"' in (DESKTOP_DIR / "pyproject.toml").read_text(encoding="utf-8")
    assert '#define MyAppVersion "1.4.6"' in (PACKAGING_DIR / "NEXORA_Setup.iss").read_text(
        encoding="utf-8"
    )
    assert '[string]$Version = "1.4.6"' in (PACKAGING_DIR / "build_windows.ps1").read_text(
        encoding="utf-8"
    )

    container = build_app_container(
        config_dir_override=tmp_path / "cfg_v146",
        data_dir_override=tmp_path / "data_v146",
    )
    try:
        assert container.shell_vm.appVersion == "1.4.6"
        assert container.settings_vm.appVersion == "1.4.6"
    finally:
        container.shutdown()
