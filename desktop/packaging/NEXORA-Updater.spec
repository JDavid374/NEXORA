# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec (onedir, console=False) para NEXORA-Updater.exe (Instalador/Updater/Desinstalador)."""

import sys
from pathlib import Path

PACKAGING_DIR = Path(SPECPATH).resolve()
if str(PACKAGING_DIR) not in sys.path:
    sys.path.insert(0, str(PACKAGING_DIR))
from qt_prune import prune_qt_toc  # noqa: E402
from version_info import build_vs_version_info  # noqa: E402

block_cipher = None

DESKTOP_DIR = PACKAGING_DIR.parent
SRC_DIR = DESKTOP_DIR / "src"
NEXORA_DIR = SRC_DIR / "nexora"

datas = [
    (str(NEXORA_DIR / "presentation" / "qml" / "components" / "NexoraInstallerWindow.qml"), "nexora/presentation/qml/components"),
    (str(NEXORA_DIR / "resources" / "branding"), "nexora/resources/branding"),
    (str(NEXORA_DIR / "resources" / "fonts"), "nexora/resources/fonts"),
]

ui_assets_dir = PACKAGING_DIR / "ui_assets"
if ui_assets_dir.is_dir():
    datas.append((str(ui_assets_dir), "ui_assets"))

excludes = [
    "PySide6.QtWebEngineCore",
    "PySide6.QtWebEngineQuick",
    "PySide6.QtWebEngineWidgets",
    "PySide6.Qt3DCore",
    "PySide6.QtMultimedia",
    "PySide6.QtDesigner",
    "sqlalchemy",
    "alembic",
    "highspy",
    "pdfplumber",
    "pypdfium2",
    "reportlab",
    "tkinter",
]

binaries = []
abi3t_dll = Path(sys.base_prefix) / "abi3t-compat" / "python3t.dll"
if abi3t_dll.is_file():
    binaries.append((str(abi3t_dll), "."))

a = Analysis(
    [str(NEXORA_DIR / "updater" / "app.py")],
    pathex=[str(SRC_DIR)],
    binaries=binaries,
    datas=datas,
    hiddenimports=["nexora.updater.theme_detect", "nexora.updater.uninstall_inspector"],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=excludes,
    cipher=block_cipher,
    noarchive=False,
)

a.binaries = prune_qt_toc(a.binaries)
a.datas = prune_qt_toc(a.datas)

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="NEXORA-Updater",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    icon=str(NEXORA_DIR / "resources" / "branding" / "nexora.ico"),
    version=build_vs_version_info(
        internal_name="NEXORA-Updater",
        original_filename="NEXORA-Updater.exe",
        file_description="NEXORA — Actualizador y Desinstalador",
    ),
)

coll = COLLECT(
    exe,
    a.binaries,
    a.zipfiles,
    a.datas,
    strip=False,
    upx=False,
    name="NEXORA-Updater",
)
