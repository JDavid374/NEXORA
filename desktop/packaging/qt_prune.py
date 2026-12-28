"""Filtro seguro de binarios y modulos QML de PySide6 no utilizados por NEXORA (Fase 8).

Reduce el tamano del bundle PySide6 de ~385 MB a ~95-115 MB eliminando QtWebEngine (195 MB),
Qt3D, QtQuick3D, QtMultimedia, QtCharts, QtGraphs, estilos QML no usados (solo usamos Basic)
y traducciones de WebEngine, preservando integramente QtQuick, Controls/Basic, Dialogs,
Layouts, Shapes, Svg, OpenGL/opengl32sw y d3dcompiler_47.
"""

from __future__ import annotations

from typing import Any

UNUSED_QT_BINARY_TOKENS: tuple[str, ...] = (
    "qt6webengine",
    "qtwebengineprocess",
    "qt6quick3d",
    "qt63d",
    "qt6multimedia",
    "qt6charts",
    "qt6graphs",
    "qt6datavisualization",
    "qt6location",
    "qt6positioning",
    "qt6designer",
    "qt6bluetooth",
    "qt6nfc",
    "qt6sensors",
    "qt6webview",
    "qt6webchannel",
    "qt6websockets",
    "qt6virtualkeyboard",
    "qt6remoteobjects",
    "qt6scxml",
    "qt6texttospeech",
    "qt6spatialaudio",
    "qt6opcua",
    "qt6statemachine",
    "qt6serialport",
    "qt6serialbus",
    "qt6httpserver",
    "qt6help",
    "qt6pdf",
    "qt6sql",
    "qt6test",
    "qt6uitools",
    "qt6labsstylekit",
    "qt6quickcontrols2fluentwinui3",
    "qt6quickcontrols2imagine",
    "qt6quickcontrols2material",
    "qt6quickcontrols2universal",
    "qt6quickcontrols2fusion",
    "qt6quickcontrols2windowsstyleimpl",
    "qtwebengine",
    "qtquick3d",
    "qt3d",
    "qtmultimedia",
    "qtcharts",
    "qtgraphs",
    "qtdatavisualization",
    "qtlocation",
    "qtpositioning",
    "qtdesigner",
    "qtbluetooth",
    "qtnfc",
    "qtsensors",
    "qtwebview",
    "qtwebchannel",
    "qtwebsockets",
    "qtvirtualkeyboard",
    "qtremoteobjects",
    "qtscxml",
    "qttexttospeech",
    "qtspatialaudio",
    "qtopcua",
    "qtstatemachine",
    "qtserialport",
    "qtserialbus",
    "qthttpserver",
    "qthelp",
    "qtpdf",
    "qtsql",
    "qttest",
    "qtuitools",
)

UNUSED_QML_SUBPATHS: tuple[str, ...] = (
    "pyside6/qml/qtwebengine",
    "pyside6/qml/qt3d",
    "pyside6/qml/qtquick3d",
    "pyside6/qml/qtmultimedia",
    "pyside6/qml/qtcharts",
    "pyside6/qml/qtgraphs",
    "pyside6/qml/qtgraphs2d",
    "pyside6/qml/qtdatavisualization",
    "pyside6/qml/qtlocation",
    "pyside6/qml/qtpositioning",
    "pyside6/qml/qtsensors",
    "pyside6/qml/qtwebchannel",
    "pyside6/qml/qtwebsockets",
    "pyside6/qml/qtwebview",
    "pyside6/qml/qtremoteobjects",
    "pyside6/qml/qtscxml",
    "pyside6/qml/qttest",
    "pyside6/qml/qttexttospeech",
    "pyside6/qml/qt5compat",
    "pyside6/qml/qtquick/controls/fluentwinui3",
    "pyside6/qml/qtquick/controls/imagine",
    "pyside6/qml/qtquick/controls/material",
    "pyside6/qml/qtquick/controls/universal",
    "pyside6/qml/qtquick/controls/fusion",
    "pyside6/qml/qtquick/controls/windows",
    "pyside6/translations/qtwebengine_locales",
    "pyside6/resources/qtwebengine",
    "pyside6/resources/icudtl.dat",
)


def _should_drop_entry(dest_name: str, src_path: str) -> bool:
    dest_norm = dest_name.replace("\\", "/").lower()
    src_norm = src_path.replace("\\", "/").lower()
    for sub in UNUSED_QML_SUBPATHS:
        if sub in dest_norm or sub in src_norm:
            return True
    base = dest_norm.rsplit("/", 1)[-1]
    if "pyside6" in dest_norm or "pyside6" in src_norm or base.startswith("qt6"):
        for tok in UNUSED_QT_BINARY_TOKENS:
            if tok in base:
                return True
    return False


def prune_qt_toc(toc: Any) -> list[Any]:
    """Filtra una lista TOC de PyInstaller (`a.binaries` o `a.datas`) eliminando bloat de Qt6."""
    return [entry for entry in toc if not _should_drop_entry(str(entry[0]), str(entry[1]))]
