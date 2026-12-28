# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec unificado (onedir, console=False) para NEXORA.exe + NEXORA-Updater.exe (Fase 8).

Garantiza:
- Un solo `_internal/` compartido entre `NEXORA.exe` y `NEXORA-Updater.exe` (0 MB duplicados).
- Poda segura de modulos Qt6 no usados (elimina ~260 MB incluyendo Qt6WebEngineCore.dll).
- Enlace dinamico de DLLs Qt (cumplimiento LGPL-3.0) y cero ventana de consola CMD.
- Inclusion de QML, fuentes OFL, iconos, branding, migraciones Alembic, tzdata, Tesseract portable,
  `cryptography` + `abi3t-compat/python3t.dll` (Python 3.15+) y licencias.
"""

import os
import sys
from pathlib import Path
from PyInstaller.utils.hooks import collect_all, collect_data_files, collect_submodules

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
    (str(NEXORA_DIR / "presentation" / "qml"), "nexora/presentation/qml"),
    (str(NEXORA_DIR / "resources"), "nexora/resources"),
    (str(NEXORA_DIR / "infrastructure" / "persistence" / "migrations"), "nexora/infrastructure/persistence/migrations"),
    (str(DESKTOP_DIR / "alembic.ini"), "."),
]

licenses_file = PACKAGING_DIR / "THIRD_PARTY_LICENSES.txt"
if licenses_file.is_file():
    datas.append((str(licenses_file), "."))

# Tesseract OCR portable (Apache 2.0) — OBLIGATORIO en empaquetado de produccion (fail-closed)
tesseract_dir = PACKAGING_DIR / "tesseract"
allow_missing_tess = os.environ.get("NEXORA_ALLOW_MISSING_TESSERACT") == "1"
tess_exe = tesseract_dir / "tesseract.exe"
tess_spa = tesseract_dir / "tessdata" / "spa.traineddata"
tess_eng = tesseract_dir / "tessdata" / "eng.traineddata"
tess_dlls = list(tesseract_dir.glob("*.dll")) if tesseract_dir.is_dir() else []

if not allow_missing_tess:
    missing_ocr: list[str] = []
    if not tess_exe.is_file():
        missing_ocr.append("tesseract/tesseract.exe")
    if not tess_dlls:
        missing_ocr.append("tesseract/*.dll")
    if not tess_spa.is_file():
        missing_ocr.append("tesseract/tessdata/spa.traineddata")
    if not tess_eng.is_file():
        missing_ocr.append("tesseract/tessdata/eng.traineddata")
    if missing_ocr:
        raise FileNotFoundError(
            "Compilacion abortada (OCR incompleto): faltan artefactos obligatorios de "
            f"Tesseract portable en {tesseract_dir}: {', '.join(missing_ocr)}"
        )

if tesseract_dir.is_dir() and tess_exe.is_file():
    datas.append((str(tesseract_dir), "tesseract"))

# Activos por tema del updater/desinstalador (light/ y dark/)
ui_assets_dir = PACKAGING_DIR / "ui_assets"
if ui_assets_dir.is_dir():
    datas.append((str(ui_assets_dir), "ui_assets"))

datas += collect_data_files("tzdata")
datas += collect_data_files("pypdfium2")
datas += collect_data_files("highspy")

crypto_datas, crypto_binaries, crypto_hidden = collect_all("cryptography")
datas += crypto_datas

binaries = list(crypto_binaries)

# Python 3.15+ abi3t compatibility DLL (requerida por cryptography._rust y ruedas abi3t)
abi3t_dll = Path(sys.base_prefix) / "abi3t-compat" / "python3t.dll"
if abi3t_dll.is_file():
    binaries.append((str(abi3t_dll), "."))

hiddenimports = [
    "logging.config",
    "logging.handlers",
    "configparser",
    "sqlite3",
    "sqlalchemy.dialects.sqlite",
    "sqlalchemy.sql.default_comparator",
    "alembic.config",
    "alembic.command",
    "alembic.context",
    "alembic.op",
    "alembic.script",
    "alembic.runtime.migration",
    "alembic.ddl.sqlite",
    "keyring.backends.Windows",
    "zoneinfo",
    "pytesseract",
    "_cffi_backend",
]
hiddenimports += collect_submodules("nexora.updater")
hiddenimports += crypto_hidden

excludes = [
    "PySide6.QtWebEngineCore",
    "PySide6.QtWebEngineQuick",
    "PySide6.QtWebEngineWidgets",
    "PySide6.QtWebChannel",
    "PySide6.QtWebSockets",
    "PySide6.QtWebView",
    "PySide6.Qt3DCore",
    "PySide6.Qt3DRender",
    "PySide6.Qt3DInput",
    "PySide6.Qt3DLogic",
    "PySide6.Qt3DAnimation",
    "PySide6.Qt3DExtras",
    "PySide6.QtQuick3D",
    "PySide6.QtMultimedia",
    "PySide6.QtMultimediaWidgets",
    "PySide6.QtDesigner",
    "PySide6.QtBluetooth",
    "PySide6.QtNfc",
    "PySide6.QtPositioning",
    "PySide6.QtLocation",
    "PySide6.QtCharts",
    "PySide6.QtGraphs",
    "PySide6.QtDataVisualization",
    "PySide6.QtPdf",
    "PySide6.QtPdfWidgets",
    "PySide6.QtSensors",
    "PySide6.QtSql",
    "PySide6.QtTest",
    "PySide6.QtTextToSpeech",
    "PySide6.QtRemoteObjects",
    "PySide6.QtScxml",
    "PySide6.QtSpatialAudio",
    "PySide6.QtSerialPort",
    "PySide6.QtSerialBus",
    "PySide6.QtHttpServer",
    "PySide6.QtHelp",
    "PySide6.QtUiTools",
    "tkinter",
]

# 1) Analisis principal de NEXORA.exe
a_app = Analysis(
    [str(NEXORA_DIR / "main.py")],
    pathex=[str(SRC_DIR)],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=excludes,
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)

# 2) Analisis liviano de NEXORA-Updater.exe (compartira exactamente el mismo `_internal/`)
a_upd = Analysis(
    [str(NEXORA_DIR / "updater" / "app.py")],
    pathex=[str(SRC_DIR)],
    binaries=[],
    datas=[],
    hiddenimports=["nexora.updater.theme_detect", "nexora.updater.uninstall_inspector"],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=excludes + ["sqlalchemy", "alembic", "highspy", "pdfplumber", "pypdfium2", "reportlab"],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)

# Podar modulos Qt6 no usados en ambos analisis
a_app.binaries = prune_qt_toc(a_app.binaries)
a_app.datas = prune_qt_toc(a_app.datas)
a_upd.binaries = prune_qt_toc(a_upd.binaries)
a_upd.datas = prune_qt_toc(a_upd.datas)

# Incorporar cualquier binario/dato exclusivo de a_upd sin duplicar entradas de a_app
existing_bin_keys = {str(e[0]).replace("\\", "/").lower() for e in a_app.binaries}
for entry in a_upd.binaries:
    key = str(entry[0]).replace("\\", "/").lower()
    if key not in existing_bin_keys:
        a_app.binaries.append(entry)
        existing_bin_keys.add(key)

existing_data_keys = {str(e[0]).replace("\\", "/").lower() for e in a_app.datas}
for entry in a_upd.datas:
    key = str(entry[0]).replace("\\", "/").lower()
    if key not in existing_data_keys:
        a_app.datas.append(entry)
        existing_data_keys.add(key)

pyz_app = PYZ(a_app.pure, a_app.zipped_data, cipher=block_cipher)
pyz_upd = PYZ(a_upd.pure, a_upd.zipped_data, cipher=block_cipher)

exe_app = EXE(
    pyz_app,
    a_app.scripts,
    [],
    exclude_binaries=True,
    name="NEXORA",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=str(NEXORA_DIR / "resources" / "branding" / "nexora.ico"),
    version=build_vs_version_info(
        internal_name="NEXORA",
        original_filename="NEXORA.exe",
        file_description="NEXORA — Everything in sync.",
    ),
)

exe_upd = EXE(
    pyz_upd,
    a_upd.scripts,
    [],
    exclude_binaries=True,
    name="NEXORA-Updater",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=str(NEXORA_DIR / "resources" / "branding" / "nexora.ico"),
    version=build_vs_version_info(
        internal_name="NEXORA-Updater",
        original_filename="NEXORA-Updater.exe",
        file_description="NEXORA — Actualizador y Desinstalador",
    ),
)

# Un solo COLLECT compartido -> dist/NEXORA/ con NEXORA.exe + NEXORA-Updater.exe + un unico _internal/
coll = COLLECT(
    exe_app,
    exe_upd,
    a_app.binaries,
    a_app.zipfiles,
    a_app.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="NEXORA",
)
