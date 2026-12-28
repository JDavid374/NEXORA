"""Deteccion de tema Claro/Oscuro antes de cargar la UI del Instalador, Updater o Desinstalador."""

from __future__ import annotations

import json
import sys
from pathlib import Path

from nexora.infrastructure.configuration.paths import resolve_app_paths


def read_windows_apps_light_theme() -> bool:
    """Consulta `AppsUseLightTheme` en Windows; devuelve True si el sistema usa modo claro."""
    if sys.platform != "win32":
        return True
    try:
        import winreg

        reg_path = r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize"
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, reg_path) as key:
            val, _kind = winreg.QueryValueEx(key, "AppsUseLightTheme")
            return bool(int(val) == 1)
    except OSError:
        return True


def detect_effective_theme_is_dark(
    config_file: Path | None = None,
    *,
    system_is_light_provider: bool | None = None,
) -> bool:
    """Lee el tema de `nexora_config.json`; si no existe o es `system`, consulta Windows."""
    cfg_path = config_file if config_file is not None else resolve_app_paths().config_file
    if cfg_path.is_file():
        try:
            raw = json.loads(cfg_path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                app_sec = raw.get("appearance")
                if isinstance(app_sec, dict):
                    mode = str(app_sec.get("theme") or "system").strip().lower()
                    if mode == "dark":
                        return True
                    if mode == "light":
                        return False
        except (OSError, json.JSONDecodeError):
            pass

    if system_is_light_provider is not None:
        return not system_is_light_provider
    return not read_windows_apps_light_theme()
