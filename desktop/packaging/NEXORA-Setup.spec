# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec (onefile, console=False) para el instalador grafico propio `NEXORA-Setup.exe` (Opcion A).

Envuelve nuestra ventana QML de NEXORA (`updater/app.py`, modo `--mode install` por defecto) junto
con el payload silencioso `NEXORA-Payload.exe` generado por Inno Setup en `dist_payload/`.
- Doble clic -> muestra el instalador propio con diseño diagonal, carrusel y seleccion de accesos directos.
- Invocado con `/VERYSILENT` (desde auto-actualizacion) -> delega en silencio al payload sin abrir segunda ventana.
"""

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

payload_exe = PACKAGING_DIR / "dist_payload" / "NEXORA-Payload.exe"
if not payload_exe.is_file():
    raise FileNotFoundError(
        f"No se encontro {payload_exe}. Compila primero packaging/NEXORA_Setup.iss con Inno Setup."
    )

datas = [
    (str(NEXORA_DIR / "presentation" / "qml" / "components" / "NexoraInstallerWindow.qml"), "nexora/presentation/qml/components"),
    (str(NEXORA_DIR / "resources" / "branding"), "nexora/resources/branding"),
    (str(NEXORA_DIR / "resources" / "fonts"), "nexora/resources/fonts"),
    (str(payload_exe), "payload"),
]

ui_assets_dir = PACKAGING_DIR / "ui_assets"
if ui_assets_dir.is_dir():
    datas.append((str(ui_assets_dir), "ui_assets"))

binaries = []
abi3t_dll = Path(sys.base_prefix) / "abi3t-compat" / "python3t.dll"
if abi3t_dll.is_file():
    binaries.append((str(abi3t_dll), "."))

excludes = [
    "PySide6.QtWebEngineCore",
    "PySide6.QtWebEngineQuick",
    "PySide6.QtWebEngineWidgets",
    "PySide6.QtWebChannel",
    "PySide6.QtWebSockets",
    "PySide6.QtWebView",
    "PySide6.Qt3DCore",
    "PySide6.Qt3DRender",
    "PySide6.QtQuick3D",
    "PySide6.QtMultimedia",
    "PySide6.QtDesigner",
    "PySide6.QtBluetooth",
    "PySide6.QtPositioning",
    "PySide6.QtLocation",
    "PySide6.QtCharts",
    "PySide6.QtGraphs",
    "PySide6.QtDataVisualization",
    "PySide6.QtPdf",
    "PySide6.QtSensors",
    "PySide6.QtSql",
    "PySide6.QtTest",
    "PySide6.QtTextToSpeech",
    "PySide6.QtRemoteObjects",
    "PySide6.QtScxml",
    "sqlalchemy",
    "alembic",
    "highspy",
    "pdfplumber",
    "pypdfium2",
    "reportlab",
    "cryptography",
    "PIL",
    "numpy",
    "tkinter",
]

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
    a.binaries,
    a.zipfiles,
    a.datas,
    [],
    name="NEXORA-Setup",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    icon=str(NEXORA_DIR / "resources" / "branding" / "nexora.ico"),
    version=build_vs_version_info(
        internal_name="NEXORA-Setup",
        original_filename="NEXORA-Setup.exe",
        file_description="NEXORA — Instalador para Windows",
    ),
)
