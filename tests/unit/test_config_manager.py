"""Pruebas unitarias de ConfigManager, esquema Pydantic v2 y redaccion de secretos."""

from __future__ import annotations

import json
from pathlib import Path

from nexora.domain.enums.domain_enums import ThemeMode
from nexora.infrastructure.configuration.manager import ConfigManager
from nexora.infrastructure.logging.logger_config import redact_secrets


def test_config_creates_defaults_with_maximized_window(tmp_path: Path) -> None:
    cfg_file = tmp_path / "nexora_config.json"
    manager = ConfigManager(cfg_file)

    cfg = manager.load()
    assert cfg_file.exists()
    assert cfg.schema_version == 1
    assert cfg.appearance.theme == ThemeMode.SYSTEM
    assert cfg.window.maximized is True
    assert cfg.window.x is None and cfg.window.y is None
    assert cfg.locale.timezone == "America/Bogota"
    assert cfg.locale.first_day_of_week == "sunday"
    assert manager.recovery_warning is None


def test_config_persists_theme_and_window_state_atomically(tmp_path: Path) -> None:
    cfg_file = tmp_path / "nexora_config.json"
    manager = ConfigManager(cfg_file)
    cfg = manager.load()

    cfg.appearance.theme = ThemeMode.DARK
    cfg.window.maximized = False
    cfg.window.width = 1280
    cfg.window.height = 760
    cfg.window.x = 120
    cfg.window.y = 80
    manager.save(cfg)

    reloaded = ConfigManager(cfg_file).load()
    assert reloaded.appearance.theme == ThemeMode.DARK
    assert reloaded.window.maximized is False
    assert (reloaded.window.width, reloaded.window.height) == (1280, 760)
    assert (reloaded.window.x, reloaded.window.y) == (120, 80)


def test_config_recovers_from_corrupt_json_and_creates_backup(tmp_path: Path) -> None:
    cfg_file = tmp_path / "nexora_config.json"
    cfg_file.write_text("{json roto :::", encoding="utf-8")

    manager = ConfigManager(cfg_file)
    cfg = manager.load()

    assert cfg.appearance.theme == ThemeMode.SYSTEM
    assert manager.recovery_warning is not None
    backups = list(tmp_path.glob("nexora_config.corrupt.*.bak"))
    assert len(backups) == 1
    assert backups[0].read_text(encoding="utf-8") == "{json roto :::"


def test_config_recovers_partial_invalid_fields_preserving_valid_ones(tmp_path: Path) -> None:
    cfg_file = tmp_path / "nexora_config.json"
    broken_payload = {
        "schema_version": 1,
        "appearance": {"theme": "dark", "reduced_motion": True, "ui_density": "INVALIDA"},
        "daily_load": {"max_daily_work_hours": 5.5, "max_daily_sessions": 999},
    }
    cfg_file.write_text(json.dumps(broken_payload), encoding="utf-8")

    manager = ConfigManager(cfg_file)
    cfg = manager.load()

    assert cfg.appearance.theme == ThemeMode.DARK
    assert cfg.appearance.reduced_motion is True
    assert cfg.appearance.ui_density.value == "comfortable"
    assert cfg.daily_load.max_daily_work_hours == 5.5
    assert cfg.daily_load.max_daily_sessions == 4
    assert manager.recovery_warning is not None
    assert len(list(tmp_path.glob("nexora_config.partial.*.bak"))) == 1


def test_secret_redaction_masks_tokens_and_keys() -> None:
    raw = "Authorization: Bearer eyJhbGciOiJIUzI1NiJ9.abc | key=sk-proj1234567890abcdef | AIzaSyDummyKeyValue1234567890"
    sanitized = redact_secrets(raw)
    assert "eyJhbGciOiJIUzI1NiJ9" not in sanitized
    assert "sk-proj1234567890abcdef" not in sanitized
    assert "AIzaSyDummyKeyValue1234567890" not in sanitized
    assert "[REDACTED" in sanitized


def test_config_persists_all_three_theme_modes_across_reloads(tmp_path: Path) -> None:
    cfg_file = tmp_path / "nexora_config.json"
    manager = ConfigManager(cfg_file)
    cfg = manager.load()

    for mode in (ThemeMode.LIGHT, ThemeMode.DARK, ThemeMode.SYSTEM):
        cfg.appearance.theme = mode
        manager.save(cfg)
        reloaded = ConfigManager(cfg_file).load()
        assert reloaded.appearance.theme == mode


def test_config_persists_defaults_after_reset(tmp_path: Path) -> None:
    cfg_file = tmp_path / "nexora_config.json"
    manager = ConfigManager(cfg_file)
    cfg = manager.load()

    cfg.appearance.theme = ThemeMode.DARK
    cfg.appearance.reduced_motion = True
    cfg.daily_load.max_daily_work_hours = 7.5
    cfg.window.maximized = False
    manager.save(cfg)

    reset_cfg = manager.reset_to_defaults()
    assert reset_cfg.appearance.theme == ThemeMode.SYSTEM
    assert reset_cfg.appearance.reduced_motion is False
    assert reset_cfg.daily_load.max_daily_work_hours == 4.0
    assert reset_cfg.window.maximized is True

    reloaded = ConfigManager(cfg_file).load()
    assert reloaded.appearance.theme == ThemeMode.SYSTEM
    assert reloaded.appearance.reduced_motion is False
    assert reloaded.daily_load.max_daily_work_hours == 4.0
    assert reloaded.window.maximized is True
    assert len(list(tmp_path.glob("nexora_config.reset.*.bak"))) == 1


def test_config_ignores_deprecated_group_upc_same_day_without_warning(tmp_path: Path) -> None:
    cfg_file = tmp_path / "nexora_config.json"
    legacy_payload = {
        "schema_version": 1,
        "planner": {"group_upc08_upc09_same_day": True, "allow_saturdays": False},
    }
    cfg_file.write_text(json.dumps(legacy_payload), encoding="utf-8")

    manager = ConfigManager(cfg_file)
    cfg = manager.load()
    assert cfg.planner.allow_saturdays is False
    assert manager.recovery_warning is None
    assert not hasattr(cfg.planner, "group_upc08_upc09_same_day")
