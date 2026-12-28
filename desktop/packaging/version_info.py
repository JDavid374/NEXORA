"""Generador de metadatos Win32 PE (`VSVersionInfo`) sincronizado con `nexora.__version__`."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from PyInstaller.utils.win32.versioninfo import (
    FixedFileInfo,
    StringFileInfo,
    StringStruct,
    StringTable,
    VarFileInfo,
    VarStruct,
    VSVersionInfo,
)

_INIT_FILE = Path(__file__).resolve().parent.parent / "src" / "nexora" / "__init__.py"


def read_nexora_version() -> str:
    """Lee `__version__` directamente desde `src/nexora/__init__.py` (fuente unica de verdad)."""
    text = _INIT_FILE.read_text(encoding="utf-8")
    match = re.search(r'^__version__\s*=\s*"(\d+\.\d+\.\d+)"', text, flags=re.MULTILINE)
    if match is None:
        raise ValueError(f"No se pudo leer __version__ en {_INIT_FILE}")
    return match.group(1)


def build_vs_version_info(
    *,
    internal_name: str,
    original_filename: str,
    file_description: str,
) -> Any:
    """Construye `VSVersionInfo` de Windows con FileVersion y ProductVersion de `nexora.__version__`."""
    version_str = read_nexora_version()
    major, minor, patch = (int(part) for part in version_str.split("."))
    ver_tuple = (major, minor, patch, 0)
    file_ver_str = f"{major}.{minor}.{patch}.0"
    return VSVersionInfo(
        ffi=FixedFileInfo(
            filevers=ver_tuple,
            prodvers=ver_tuple,
            mask=0x3F,
            flags=0x0,
            OS=0x40004,
            fileType=0x1,
            subtype=0x0,
            date=(0, 0),
        ),
        kids=[
            StringFileInfo(
                [
                    StringTable(
                        "040904B0",
                        [
                            StringStruct("CompanyName", "NEXORA Project"),
                            StringStruct("FileDescription", file_description),
                            StringStruct("FileVersion", file_ver_str),
                            StringStruct("InternalName", internal_name),
                            StringStruct("OriginalFilename", original_filename),
                            StringStruct("ProductName", "NEXORA"),
                            StringStruct("ProductVersion", version_str),
                        ],
                    )
                ]
            ),
            VarFileInfo([VarStruct("Translation", [1033, 1200])]),
        ],
    )
