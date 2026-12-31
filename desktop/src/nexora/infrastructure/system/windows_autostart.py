"""Gestion del inicio automatico de NEXORA en Windows via HKCU\\...\\Run (sin UAC/admin)."""

from __future__ import annotations

import contextlib
import logging
import os
import sys
from pathlib import Path

logger = logging.getLogger(__name__)

_RUN_SUBKEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
_VALUE_NAME = "NEXORA"
AUTOSTART_CLI_FLAG = "--autostart"


def resolve_autostart_command(
    executable_path: Path | None = None,
    *,
    silent_autostart: bool = True,
) -> str:
    """Construye el comando seguro para registrar NEXORA al iniciar sesion en Windows."""
    suffix = f" {AUTOSTART_CLI_FLAG}" if silent_autostart else ""
    if executable_path is not None:
        return f'"{executable_path}"{suffix}'
    if getattr(sys, "frozen", False):
        return f'"{Path(sys.executable).resolve()}"{suffix}'
    local_app = os.environ.get("LOCALAPPDATA", "").strip()
    if local_app:
        installed_exe = Path(local_app) / "Programs" / "NEXORA" / "NEXORA.exe"
        if installed_exe.is_file():
            return f'"{installed_exe}"{suffix}'
    py_exe = Path(sys.executable).resolve()
    pyw = py_exe.with_name("pythonw.exe")
    runner = pyw if pyw.is_file() else py_exe
    return f'"{runner}" -m nexora.main{suffix}'


def get_windows_autostart_command() -> str:
    """Devuelve el valor actual registrado en HKCU\\...\\Run para NEXORA (o cadena vacia)."""
    if sys.platform != "win32":
        return ""
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _RUN_SUBKEY, 0, winreg.KEY_READ) as key:
            val, _kind = winreg.QueryValueEx(key, _VALUE_NAME)
            return str(val or "").strip()
    except FileNotFoundError:
        return ""
    except OSError:
        logger.debug("No se pudo leer clave de inicio automatico de Windows", exc_info=True)
        return ""


def is_windows_autostart_enabled() -> bool:
    """Consulta si NEXORA esta registrado en HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\Run."""
    return bool(get_windows_autostart_command())


def sync_windows_autostart_entry(
    enabled: bool,
    *,
    executable_path: Path | None = None,
) -> bool:
    """Sincroniza la clave HKCU\\...\\Run para apuntar al ejecutable vigente con `--autostart`."""
    if not enabled:
        return set_windows_autostart(False)
    expected = resolve_autostart_command(executable_path, silent_autostart=True)
    current = get_windows_autostart_command()
    if current == expected:
        return True
    return set_windows_autostart(True, executable_path=executable_path)


def set_windows_autostart(enabled: bool, *, executable_path: Path | None = None) -> bool:
    """Activa o desactiva el inicio automatico de NEXORA en Windows (HKCU, sin privilegios admin)."""
    if sys.platform != "win32":
        return False
    try:
        import winreg

        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, _RUN_SUBKEY) as key:
            if enabled:
                cmd = resolve_autostart_command(executable_path)
                winreg.SetValueEx(key, _VALUE_NAME, 0, winreg.REG_SZ, cmd)
            else:
                with contextlib.suppress(FileNotFoundError):
                    winreg.DeleteValue(key, _VALUE_NAME)
        return True
    except OSError:
        logger.warning("No se pudo actualizar el inicio automatico de Windows", exc_info=True)
        return False
