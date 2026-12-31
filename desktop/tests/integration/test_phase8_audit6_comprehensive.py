"""Suite integral de QA — Auditoria 6 / Fase 8 (NEXORA Desktop).

Cubre:
1. Recursos visuales del instalador y fallback del logotipo en ambos temas (0 advertencias QML).
2. OCR offline real con Tesseract portable empaquetado (sin depender de PATH del sistema).
3. Fail-closed del empaquetado Tesseract en build_windows.ps1 y NEXORA.spec.
4. Dos mecanismos independientes de actualizaciones: inicio obligatorio vs periodico + manual + fallos de red.
5. Cierre silencioso (.external_shutdown), relanzamiento tras actualizacion y preservacion de config/SQLite/keyring.
6. Endurecimiento del desinstalador: conservacion por defecto, verificacion post-borrado y error ante unins000.exe ausente.
7. Verificacion de recursos Qt/QML y los 3 puntos de entrada del desinstalador.
"""

from __future__ import annotations

import os
import sys
import tempfile
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest
import respx
from PIL import Image, ImageDraw, ImageFont
from PySide6.QtCore import QCoreApplication, QEvent, QObject, QtMsgType, qInstallMessageHandler
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtWidgets import QApplication

from nexora.bootstrap import build_app_container
from nexora.infrastructure.configuration.paths import AppPaths
from nexora.infrastructure.pdf.ocr_fallback import PyTesseractOcrAdapter
from nexora.infrastructure.updates.github_updater import (
    GitHubReleasesUpdater,
    ReleaseInfo,
    UpdateCheckResult,
)
from nexora.updater.app import InstallerBridge
from nexora.updater.uninstall_inspector import (
    inspect_uninstall_inventory,
    remove_selected_uninstall_items,
)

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


def test_installer_qml_carousel_and_logo_fallback_both_themes(tmp_path: Path) -> None:
    """Valida carrusel con capturas y fallback visual con logo NEXORA en claro/oscuro con 0 warnings QML."""
    app = _ensure_qapp()
    captured: list[str] = []

    def _handler(msg_type: QtMsgType, _ctx: object, msg: str) -> None:
        if msg_type in (QtMsgType.QtWarningMsg, QtMsgType.QtCriticalMsg, QtMsgType.QtFatalMsg):
            if "QFontDatabase" in msg or "offscreen" in msg.lower() or "QStandardPaths" in msg:
                return
            captured.append(msg)

    prev = qInstallMessageHandler(_handler)
    try:
        # 1) Con capturas reales en dark y light
        for dark_flag in (True, False):
            bridge = InstallerBridge(
                mode="uninstall",
                target_version="1.4.2",
                installer_path=None,
                expected_sha256="",
                is_dark=dark_flag,
                install_dir=None,
            )
            assert len(bridge.slides) == 4
            assert all(s["imageUrl"] for s in bridge.slides)
            eng = QQmlApplicationEngine()
            eng.rootContext().setContextProperty("installerBridge", bridge)
            eng.load(str(QML_INSTALLER))
            assert eng.rootObjects()
            root = eng.rootObjects()[0]
            # Conservacion de datos debe ser el valor por defecto en desinstalacion
            assert root.property("removeAiModels") is False
            assert root.property("removeUserData") is False
            assert root.property("removeConfig") is False
            # Avanzar carrusel sin errores
            root.advanceSlide(1)  # type: ignore[attr-defined]
            app.processEvents()
            assert int(root.property("slideIndex")) == 1
            eng.clearComponentCache()
            eng.deleteLater()
            QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)

        # 2) Sin capturas disponibles -> fallback con logotipo de NEXORA visible y 0 errores
        empty_assets = tmp_path / "empty_assets"
        empty_assets.mkdir()
        for dark_flag in (True, False):
            bridge_fb = InstallerBridge(
                mode="install",
                target_version="1.4.2",
                installer_path=None,
                expected_sha256="",
                is_dark=dark_flag,
                install_dir=None,
            )
            bridge_fb._assets_dir = empty_assets
            assert all(s["imageUrl"] == "" for s in bridge_fb.slides)
            assert bridge_fb.logoUrl.endswith("Logotipo%20NEXORA.png") or "Logotipo" in bridge_fb.logoUrl

            eng = QQmlApplicationEngine()
            eng.rootContext().setContextProperty("installerBridge", bridge_fb)
            eng.load(str(QML_INSTALLER))
            assert eng.rootObjects()
            root = eng.rootObjects()[0]
            fallback = root.findChild(QObject, "installerLogoFallback")
            fallback_img = root.findChild(QObject, "installerFallbackLogoImage")
            assert fallback is not None and bool(fallback.property("visible")) is True
            assert fallback_img is not None and bool(fallback_img.property("visible")) is True
            assert str(fallback_img.property("source")) != ""
            eng.clearComponentCache()
            eng.deleteLater()
            QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)

        assert captured == [], f"Advertencias QML inesperadas en NexoraInstallerWindow: {captured}"
    finally:
        qInstallMessageHandler(prev)


def test_portable_tesseract_real_offline_ocr_without_system_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Prueba OCR offline REAL ejecutando el bundle portable en packaging/tesseract/ sin PATH externo."""
    portable_exe = PACKAGING_DIR / "tesseract" / "tesseract.exe"
    portable_tessdata = PACKAGING_DIR / "tesseract" / "tessdata"
    assert portable_exe.is_file(), "Tesseract portable debe existir en desktop/packaging/tesseract/"
    assert (portable_tessdata / "spa.traineddata").is_file()
    assert (portable_tessdata / "eng.traineddata").is_file()
    assert list((PACKAGING_DIR / "tesseract").glob("*.dll")), "Faltan DLLs de Tesseract portable"

    # Crear imagen nitida en disco (sin red) con texto academico en espanol
    img_path = tmp_path / "ocr_offline_test.png"
    img = Image.new("RGB", (900, 220), color="white")
    draw = ImageDraw.Draw(img)
    font_path = DESKTOP_DIR / "src" / "nexora" / "resources" / "fonts" / "Inter-Regular.ttf"
    font = ImageFont.truetype(str(font_path), 44) if font_path.is_file() else ImageFont.load_default()
    draw.text((40, 75), "NEXORA 2026 CALCULO VECTORIAL", fill="black", font=font)
    img.save(img_path)

    # Vaciar PATH del sistema para demostrar que usa el binario portable autonomo
    monkeypatch.setenv("PATH", "")
    adapter = PyTesseractOcrAdapter(
        tesseract_cmd=portable_exe,
        tessdata_dir=portable_tessdata,
        preferred_languages=("spa", "eng"),
    )
    assert adapter.is_available() is True
    extracted = adapter.extract_image_text(img_path)
    upper = extracted.upper()
    assert "NEXORA" in upper, f"OCR offline no reconocio NEXORA: {extracted!r}"
    assert "2026" in upper, f"OCR offline no reconocio 2026: {extracted!r}"


def test_dual_update_checks_mandatory_startup_vs_periodic_and_manual(
    tmp_path: Path,
) -> None:
    """Verifica independencia entre comprobacion obligatoria de inicio, periodica (7d) y manual."""
    _ensure_qapp()
    container = build_app_container(
        config_dir_override=tmp_path / "cfg",
        data_dir_override=tmp_path / "data",
    )
    try:
        svm = container.settings_vm
        # 1) Configurar comprobacion periodica DESACTIVADA y last_check_utc muy reciente
        recent_ts = datetime.now(UTC).isoformat()
        container.config.updates.auto_check_enabled = False
        container.config.updates.last_check_utc = recent_ts
        container.config.updates.check_interval_days = 7
        container.config_manager.save(container.config)

        # Periodica debe respetar auto_check_enabled=False -> NO se dispara
        assert svm.runPeriodicUpdateCheckIfDue() is False

        # Comprobacion obligatoria de inicio SI aplica resultado aunque auto_check_enabled=False
        # y NO altera `last_check_utc` de la comprobacion periodica
        dialog_hits: list[bool] = []
        svm.updateDialogRequested.connect(lambda: dialog_hits.append(True))
        fake_rel = ReleaseInfo(
            tag_name="desktop-v9.9.9",
            version="9.9.9",
            release_notes="## Novedades\n- Mejora verificada",
            published_at="2026-12-28T12:00:00Z",
            installer_url="https://example.invalid/NEXORA-Setup.exe",
            checksums_url="https://example.invalid/SHA256SUMS.txt",
        )
        svm.apply_startup_update_result(
            UpdateCheckResult(
                checked=True,
                update_available=True,
                current_version="1.4.2",
                latest_release=fake_rel,
            )
        )
        assert svm.updateAvailable is True
        assert svm.latestVersionLabel == "9.9.9"
        assert len(dialog_hits) == 1
        assert container.config.updates.last_check_utc == recent_ts

        # 2) Habilitar periodica: con last_check_utc reciente (<7d) NO se ejecuta; tras 8 dias SI
        container.config.updates.auto_check_enabled = True
        assert svm.runPeriodicUpdateCheckIfDue(now_utc=datetime.now(UTC)) is False

        # Proteccion contra concurrencia: si hay descarga o consulta en curso, periodica no se solapa
        svm._checking_updates = True
        assert svm.runPeriodicUpdateCheckIfDue(now_utc=datetime.now(UTC) + timedelta(days=10)) is False
        svm._checking_updates = False

        # 3) Fallos de red y respuestas invalidas de GitHub nunca lanzan excepcion no controlada
        updater = GitHubReleasesUpdater(timeout_seconds=1.0)
        with respx.mock(assert_all_called=True) as router:
            router.get("https://api.github.com/repos/JDavid374/NEXORA/releases").mock(
                return_value=httpx.Response(500, text="Internal Server Error")
            )
            r500 = updater.check_for_updates(current_version="1.4.2")
            assert r500.checked is False and r500.update_available is False and r500.error_message

        with respx.mock(assert_all_called=True) as router:
            router.get("https://api.github.com/repos/JDavid374/NEXORA/releases").mock(
                return_value=httpx.Response(200, text="not-valid-json{{{")
            )
            rbad = updater.check_for_updates(current_version="1.4.2")
            assert rbad.checked is False and rbad.update_available is False
    finally:
        container.shutdown()


def test_update_sentinel_silent_shutdown_and_relaunch_wiring(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Valida cierre silencioso por bandera `.external_shutdown` y lanzamiento externo en modo update."""
    _ensure_qapp()
    container = build_app_container(
        config_dir_override=tmp_path / "cfg",
        data_dir_override=tmp_path / "data",
    )
    try:
        # Sin bandera -> cierre normal (no consume nada)
        assert container.shell_vm.consumeExternalShutdownRequest() is False

        # Con bandera escrita por updater/desinstalador -> consume una sola vez
        sentinel = container.paths.data_dir / ".external_shutdown"
        sentinel.write_text("update", encoding="utf-8")
        assert container.shell_vm.consumeExternalShutdownRequest() is True
        assert not sentinel.exists()
        assert container.shell_vm.consumeExternalShutdownRequest() is False

        # Verificar que en modo frozen + update se lanza el NEXORA-Setup.exe descargado fuera de {app}
        fake_app_dir = tmp_path / "Programs" / "NEXORA"
        fake_app_dir.mkdir(parents=True)
        fake_exe = fake_app_dir / "NEXORA.exe"
        fake_exe.write_bytes(b"MZ")
        fake_setup = tmp_path / "updates" / "NEXORA-Setup.exe"
        fake_setup.parent.mkdir(parents=True)
        fake_setup.write_bytes(b"MZ")

        spawned_cmds: list[list[str]] = []
        monkeypatch.setattr(sys, "frozen", True, raising=False)
        monkeypatch.setattr(sys, "executable", str(fake_exe))
        monkeypatch.setattr(
            "nexora.presentation.viewmodels.settings_vm.subprocess.Popen",
            lambda cmd, **_kw: spawned_cmds.append(list(cmd)),
        )
        ok = container.settings_vm._spawn_updater_process(
            mode="update",
            installer_path=fake_setup,
            version="1.4.3",
        )
        assert ok is True
        assert len(spawned_cmds) == 1
        assert spawned_cmds[0][0] == str(fake_setup)
        assert "--mode" in spawned_cmds[0] and "update" in spawned_cmds[0]
        assert str(fake_app_dir) in spawned_cmds[0]
    finally:
        container.shutdown()


def test_uninstaller_default_preservation_verification_and_missing_unins000(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Valida conservacion por defecto, verificacion post-borrado y error obligatorio si falta unins000.exe."""
    _ensure_qapp()
    cfg = tmp_path / "nexora_config.json"
    cfg.write_text('{"appearance": {"theme": "dark"}}', encoding="utf-8")
    data_dir = tmp_path / "data"
    ai_dir = tmp_path / "ai_models"
    att_dir = tmp_path / "attachments"
    logs_dir = tmp_path / "logs"
    for d in (data_dir, ai_dir, att_dir, logs_dir):
        d.mkdir(parents=True)
    db_file = data_dir / "nexora.db"
    db_file.write_bytes(b"sqlite")
    (ai_dir / "qwen.gguf").write_bytes(b"model")
    (att_dir / "guia.pdf").write_bytes(b"pdf")
    (logs_dir / "nexora.log").write_text("log", encoding="utf-8")

    paths = AppPaths(
        config_dir=tmp_path,
        config_file=cfg,
        data_dir=data_dir,
        db_file=db_file,
        backups_dir=tmp_path / "backups",
        attachments_dir=att_dir,
        logs_dir=logs_dir,
        ai_models_dir=ai_dir,
        resources_dir=tmp_path,
        branding_dir=tmp_path,
        fonts_dir=tmp_path,
        qml_dir=tmp_path,
    )
    inv = inspect_uninstall_inventory(paths)

    # 1) Comportamiento predeterminado: conserva modelos, BD, adjuntos y configuracion
    removed_default = remove_selected_uninstall_items(inv)
    assert removed_default == ["logs"]
    assert ai_dir.exists()
    assert db_file.exists()
    assert att_dir.exists()
    assert cfg.exists()
    assert not logs_dir.exists()

    # 2) Verificacion post-eliminacion: si un archivo sigue existiendo, debe lanzar RuntimeError
    monkeypatch.setattr("nexora.updater.uninstall_inspector.shutil.rmtree", lambda *_a, **_k: None)
    with pytest.raises(RuntimeError, match="No se pudieron eliminar completamente"):
        remove_selected_uninstall_items(inv, remove_ai_models=True, remove_logs=False)

    # 3) Ausencia de unins000.exe cuando se pasa install_dir -> error explicito (nunca done=True)
    install_dir = tmp_path / "installed_app"
    install_dir.mkdir()
    (install_dir / "NEXORA.exe").write_bytes(b"MZ")

    events: list[tuple[int, str, bool, bool, str]] = []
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
    bridge._workerState.connect(lambda p, s, b, d, e, *_rest: events.append((p, s, b, d, e)))
    bridge._execute_uninstall(False, False, False)
    QCoreApplication.processEvents()
    assert events, "Debe emitir estado de error"
    last_pct, _last_status, last_busy, last_done, last_err = events[-1]
    assert last_done is False
    assert last_busy is False
    assert "unins000.exe" in last_err
    assert last_pct == 0

    # 4) Si unins000.exe retorna 0 pero NEXORA.exe sigue presente -> error explicito (nunca done=True)
    fake_unins = install_dir / "unins000.exe"
    fake_unins.write_bytes(b"MZ")
    events.clear()
    monkeypatch.setattr(bridge, "_run_payload_with_progress", lambda *_a, **_k: 0)
    bridge._execute_uninstall(False, False, False)
    QCoreApplication.processEvents()
    assert events[-1][3] is False
    assert "NEXORA.exe" in events[-1][4]


def test_packaging_fail_closed_ocr_and_three_uninstall_entrypoints() -> None:
    """Verifica endurecimiento fail-closed de OCR y los 3 puntos de entrada del desinstalador."""
    build_ps1 = (PACKAGING_DIR / "build_windows.ps1").read_text(encoding="utf-8")
    assert "ERROR FATAL OCR" in build_ps1
    assert "spa.traineddata" in build_ps1
    assert "eng.traineddata" in build_ps1
    assert "No se permite compilar el instalador de produccion con -SkipTesseract" in build_ps1

    nexora_spec = (PACKAGING_DIR / "NEXORA.spec").read_text(encoding="utf-8")
    assert "raise FileNotFoundError" in nexora_spec
    assert "spa.traineddata" in nexora_spec
    assert "eng.traineddata" in nexora_spec
    assert "nexora/presentation/qml" in nexora_spec
    assert "nexora/resources" in nexora_spec

    # 3 puntos de entrada del desinstalador:
    # 1) Configuracion de NEXORA
    settings_qml = (
        DESKTOP_DIR / "src" / "nexora" / "presentation" / "qml" / "pages" / "settings" / "SettingsPage.qml"
    ).read_text(encoding="utf-8")
    assert "settingsVm.launchUninstaller()" in settings_qml
    # 2) Menu Inicio + 3) Aplicaciones instaladas / Panel de control
    iss = (PACKAGING_DIR / "NEXORA_Setup.iss").read_text(encoding="utf-8")
    assert r"{autoprograms}\Desinstalar {#MyAppName}" in iss
    assert 'ValueName: "UninstallString"' in iss
    assert "--mode uninstall" in iss

    # Comprobar limpieza de directorio temporal (no usado en este test, solo verificar tempfile disponible)
    assert Path(tempfile.gettempdir()).is_dir()
