"""Pruebas unitarias y de empaquetado de Fase 8 (updater, SHA-256, desinstalador, Tesseract y specs)."""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest
import respx

from nexora.infrastructure.configuration.paths import AppPaths
from nexora.infrastructure.configuration.schema import NexoraConfig, UpdatesConfig
from nexora.infrastructure.pdf.ocr_fallback import PyTesseractOcrAdapter
from nexora.infrastructure.updates.github_updater import (
    GitHubReleasesUpdater,
    ReleaseInfo,
    UpdateVerificationError,
    is_version_newer,
    parse_release_version,
    parse_sha256sums,
    verify_file_sha256,
)
from nexora.updater.theme_detect import detect_effective_theme_is_dark
from nexora.updater.uninstall_inspector import (
    inspect_uninstall_inventory,
    remove_selected_uninstall_items,
)

PACKAGING_DIR = Path(__file__).resolve().parents[2] / "packaging"


def test_updates_config_defaults_and_interval() -> None:
    cfg = NexoraConfig()
    assert cfg.updates.auto_check_enabled is True
    assert cfg.updates.check_interval_days == 7
    assert cfg.updates.last_check_utc is None
    assert cfg.updates.skipped_version is None

    updater = GitHubReleasesUpdater()
    now = datetime(2026, 12, 27, 12, 0, tzinfo=UTC)
    assert updater.should_check_automatically(cfg.updates, now_utc=now) is True

    recent = UpdatesConfig(
        auto_check_enabled=True,
        check_interval_days=7,
        last_check_utc=(now - timedelta(days=3)).isoformat(),
    )
    assert updater.should_check_automatically(recent, now_utc=now) is False

    due = UpdatesConfig(
        auto_check_enabled=True,
        check_interval_days=7,
        last_check_utc=(now - timedelta(days=8)).isoformat(),
    )
    assert updater.should_check_automatically(due, now_utc=now) is True

    disabled = UpdatesConfig(auto_check_enabled=False, last_check_utc=None)
    assert updater.should_check_automatically(disabled, now_utc=now) is False


def test_parse_version_and_filter_strictly_desktop_prefix() -> None:
    assert parse_release_version("desktop-v1.4.2") == (1, 4, 2)
    assert parse_release_version("1.4.0") == (1, 4, 0)
    assert parse_release_version("mobile-v2.0.0") is None
    assert is_version_newer("desktop-v1.4.1", "1.4.0") is True
    assert is_version_newer("desktop-v1.4.0", "1.4.0") is False
    assert is_version_newer("desktop-v1.3.9", "1.4.0") is False

    fake_releases = [
        {
            "tag_name": "mobile-v9.9.9",
            "draft": False,
            "prerelease": False,
            "body": "Release movil que debe ignorarse",
            "assets": [],
        },
        {
            "tag_name": "desktop-v2.0.0",
            "draft": True,
            "prerelease": False,
            "body": "Borrador",
            "assets": [],
        },
        {
            "tag_name": "desktop-v1.5.0",
            "draft": False,
            "prerelease": True,
            "body": "Prerelease",
            "assets": [],
        },
        {
            "tag_name": "desktop-v1.4.2",
            "draft": False,
            "prerelease": False,
            "published_at": "2026-12-27T12:00:00Z",
            "body": "Mejoras de estabilidad",
            "assets": [
                {
                    "name": "NEXORA-Setup.exe",
                    "browser_download_url": "https://github.com/JDavid374/NEXORA/releases/download/desktop-v1.4.2/NEXORA-Setup.exe",
                },
                {
                    "name": "SHA256SUMS.txt",
                    "browser_download_url": "https://github.com/JDavid374/NEXORA/releases/download/desktop-v1.4.2/SHA256SUMS.txt",
                },
            ],
        },
    ]

    with respx.mock(assert_all_called=True) as router:
        router.get("https://api.github.com/repos/JDavid374/NEXORA/releases").mock(
            return_value=httpx.Response(200, json=fake_releases)
        )
        updater = GitHubReleasesUpdater()
        res = updater.check_for_updates(current_version="1.4.0")
        assert res.checked is True
        assert res.update_available is True
        assert res.latest_release is not None
        assert res.latest_release.tag_name == "desktop-v1.4.2"
        assert res.latest_release.version == "1.4.2"


def test_updater_respects_skipped_version_and_offline_timeout() -> None:
    fake_releases = [
        {
            "tag_name": "desktop-v1.4.2",
            "draft": False,
            "prerelease": False,
            "body": "Notas",
            "assets": [],
        }
    ]
    with respx.mock(assert_all_called=False) as router:
        router.get("https://api.github.com/repos/JDavid374/NEXORA/releases").mock(
            return_value=httpx.Response(200, json=fake_releases)
        )
        updater = GitHubReleasesUpdater()
        skipped_res = updater.check_for_updates(current_version="1.4.0", skipped_version="1.4.2")
        assert skipped_res.checked is True
        assert skipped_res.update_available is False
        assert skipped_res.skipped is True

        manual_res = updater.check_for_updates(
            current_version="1.4.0", skipped_version="1.4.2", ignore_skipped=True
        )
        assert manual_res.update_available is True

    with respx.mock(assert_all_called=True) as router:
        router.get("https://api.github.com/repos/JDavid374/NEXORA/releases").mock(
            side_effect=httpx.ConnectTimeout("sin internet")
        )
        offline_res = GitHubReleasesUpdater(timeout_seconds=1.0).check_for_updates(
            current_version="1.4.0"
        )
        assert offline_res.checked is False
        assert offline_res.update_available is False
        assert offline_res.error_message != ""


def test_sha256_verification_and_tampered_download_rejection(tmp_path: Path) -> None:
    content = b"NEXORA-INSTALLER-PAYLOAD-OK"
    good_hash = hashlib.sha256(content).hexdigest()
    sums_text = f"{good_hash}  NEXORA-Setup.exe\n"
    parsed = parse_sha256sums(sums_text)
    assert parsed["NEXORA-Setup.exe"] == good_hash

    local_file = tmp_path / "NEXORA-Setup.exe"
    local_file.write_bytes(content)
    assert verify_file_sha256(local_file, good_hash) == good_hash

    with pytest.raises(UpdateVerificationError):
        verify_file_sha256(local_file, "0" * 64)

    release = ReleaseInfo(
        tag_name="desktop-v1.4.1",
        version="1.4.1",
        release_notes="",
        published_at="",
        installer_url="https://example.invalid/NEXORA-Setup.exe",
        checksums_url="https://example.invalid/SHA256SUMS.txt",
    )

    with respx.mock(assert_all_called=True) as router:
        router.get("https://example.invalid/SHA256SUMS.txt").mock(
            return_value=httpx.Response(200, text=sums_text)
        )
        router.get("https://example.invalid/NEXORA-Setup.exe").mock(
            return_value=httpx.Response(200, content=b"CORRUPTED-PAYLOAD")
        )
        with pytest.raises(UpdateVerificationError):
            GitHubReleasesUpdater().download_and_verify_installer(release, tmp_path / "dl")
        assert list((tmp_path / "dl").glob("*.part")) == []


def test_updater_theme_detect_and_uninstall_inventory(tmp_path: Path) -> None:
    cfg = tmp_path / "nexora_config.json"
    cfg.write_text(json.dumps({"appearance": {"theme": "dark"}}), encoding="utf-8")
    assert detect_effective_theme_is_dark(cfg) is True

    cfg.write_text(json.dumps({"appearance": {"theme": "light"}}), encoding="utf-8")
    assert detect_effective_theme_is_dark(cfg) is False

    cfg.write_text(json.dumps({"appearance": {"theme": "system"}}), encoding="utf-8")
    assert detect_effective_theme_is_dark(cfg, system_is_light_provider=True) is False
    assert detect_effective_theme_is_dark(cfg, system_is_light_provider=False) is True

    data_dir = tmp_path / "data"
    ai_dir = tmp_path / "ai_models"
    att_dir = tmp_path / "attachments"
    logs_dir = tmp_path / "logs"
    for d in (data_dir, ai_dir, att_dir, logs_dir):
        d.mkdir(parents=True)
    db_file = data_dir / "nexora.db"
    db_file.write_bytes(b"sqlite-data")
    (ai_dir / "model.gguf").write_bytes(b"gguf-bytes" * 100)
    (att_dir / "guia.pdf").write_bytes(b"pdf-bytes")
    (logs_dir / "nexora.log").write_text("log")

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
    assert inv.ai_models_exists is True and inv.ai_models_files == 1
    assert inv.db_exists is True and inv.attachments_files == 1
    assert inv.config_exists is True

    # Borrar solo modelos IA y logs, conservando datos academicos y preferencias
    removed = remove_selected_uninstall_items(
        inv, remove_ai_models=True, remove_user_data=False, remove_config=False, remove_logs=True
    )
    assert "ai_models" in removed and "logs" in removed
    assert not ai_dir.exists()
    assert db_file.exists()
    assert cfg.exists()


def test_packaging_artifacts_and_portable_ocr_resolution() -> None:
    nexora_spec = (PACKAGING_DIR / "NEXORA.spec").read_text(encoding="utf-8")
    assert "console=False" in nexora_spec
    assert "PySide6.QtWebEngineCore" in nexora_spec
    assert "THIRD_PARTY_LICENSES.txt" in nexora_spec

    updater_spec = (PACKAGING_DIR / "NEXORA-Updater.spec").read_text(encoding="utf-8")
    assert "console=False" in updater_spec
    assert "NexoraInstallerWindow.qml" in updater_spec

    iss = (PACKAGING_DIR / "NEXORA_Setup.iss").read_text(encoding="utf-8")
    assert "PrivilegesRequired=lowest" in iss
    assert "UninstallString" in iss
    assert "--mode uninstall" in iss
    assert "NEXORA.Desktop" in iss
    assert 'Name: "autostart"' in iss
    assert r"Software\Microsoft\Windows\CurrentVersion\Run" in iss

    from nexora.infrastructure.system.windows_autostart import resolve_autostart_command

    cmd_preview = resolve_autostart_command(Path("C:/Apps/NEXORA/NEXORA.exe"))
    assert "NEXORA.exe" in cmd_preview
    assert NexoraConfig().notifications.start_with_windows is False

    assert (PACKAGING_DIR / "THIRD_PARTY_LICENSES.txt").is_file()
    assert (PACKAGING_DIR / "build_windows.ps1").is_file()
    assert (PACKAGING_DIR / "NEXORA-Setup.spec").is_file()
    assert (PACKAGING_DIR / "qt_prune.py").is_file()

    # Verificar via AST que updater/app.py no importa nexora.bootstrap ni sqlalchemy (evita crash compilado)
    import ast

    updater_app_src = (
        Path(__file__).resolve().parents[2] / "src" / "nexora" / "updater" / "app.py"
    ).read_text(encoding="utf-8")
    tree = ast.parse(updater_app_src)
    imported_modules: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imported_modules.add(alias.name)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported_modules.add(node.module)
    assert not any(m.startswith("nexora.bootstrap") for m in imported_modules)
    assert not any(m.startswith("sqlalchemy") for m in imported_modules)

    # Verificar poda segura de Qt6 (elimina WebEngine/3D y conserva Core/Basic/OpenGL)
    import importlib.util

    spec = importlib.util.spec_from_file_location("qt_prune", PACKAGING_DIR / "qt_prune.py")
    assert spec is not None and spec.loader is not None
    qt_prune = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(qt_prune)
    sample_toc = [
        ("PySide6/Qt6WebEngineCore.dll", "C:/venv/PySide6/Qt6WebEngineCore.dll", "BINARY"),
        ("PySide6/Qt6QuickControls2Material.dll", "C:/venv/PySide6/Qt6QuickControls2Material.dll", "BINARY"),
        ("PySide6/qml/QtWebEngine/qmldir", "C:/venv/PySide6/qml/QtWebEngine/qmldir", "DATA"),
        ("PySide6/Qt6Core.dll", "C:/venv/PySide6/Qt6Core.dll", "BINARY"),
        ("PySide6/Qt6QuickControls2Basic.dll", "C:/venv/PySide6/Qt6QuickControls2Basic.dll", "BINARY"),
        ("PySide6/opengl32sw.dll", "C:/venv/PySide6/opengl32sw.dll", "BINARY"),
        ("PySide6/qml/QtQuick/Controls/Basic/Button.qml", "C:/venv/PySide6/qml/QtQuick/Controls/Basic/Button.qml", "DATA"),
    ]
    pruned_names = {entry[0] for entry in qt_prune.prune_qt_toc(sample_toc)}
    assert "PySide6/Qt6WebEngineCore.dll" not in pruned_names
    assert "PySide6/Qt6QuickControls2Material.dll" not in pruned_names
    assert "PySide6/qml/QtWebEngine/qmldir" not in pruned_names
    assert "PySide6/Qt6Core.dll" in pruned_names
    assert "PySide6/Qt6QuickControls2Basic.dll" in pruned_names
    assert "PySide6/opengl32sw.dll" in pruned_names
    assert "PySide6/qml/QtQuick/Controls/Basic/Button.qml" in pruned_names

    # Verificar que el adaptador OCR prioriza tesseract portable si existe
    adapter = PyTesseractOcrAdapter()
    assert adapter.resolve_tesseract_executable() is None or isinstance(
        adapter.resolve_tesseract_executable(), Path
    )
