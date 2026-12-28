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


def resolve_autostart_command(executable_path: Path | None = None) -> str:
    """Construye el comando seguro para registrar NEXORA al iniciar sesion en Windows."""
    if executable_path is not None:
        return f'"{executable_path}"'
    if getattr(sys, "frozen", False):
        return f'"{Path(sys.executable).resolve()}"'
    local_app = os.environ.get("LOCALAPPDATA", "").strip()
    if local_app:
        installed_exe = Path(local_app) / "Programs" / "NEXORA" / "NEXORA.exe"
        if installed_exe.is_file():
            return f'"{installed_exe}"'
    py_exe = Path(sys.executable).resolve()
    pyw = py_exe.with_name("pythonw.exe")
    runner = pyw if pyw.is_file() else py_exe
    return f'"{runner}" -m nexora.main'


def is_windows_autostart_enabled() -> bool:
    """Consulta si NEXORA esta registrado en HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\Run."""
    if sys.platform != "win32":
        return False
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _RUN_SUBKEY, 0, winreg.KEY_READ) as key:
            val, _kind = winreg.QueryValueEx(key, _VALUE_NAME)
            return bool(str(val or "").strip())
    except FileNotFoundError:
        return False
    except OSError:
        logger.debug("No se pudo leer clave de inicio automatico de Windows", exc_info=True)
        return False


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
