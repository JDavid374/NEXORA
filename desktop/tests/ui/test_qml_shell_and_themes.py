"""Pruebas UI (pytest-qt) del Shell QML, ThemeController en caliente y persistencia de ventana."""

from __future__ import annotations

import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QUICK_CONTROLS_STYLE", "Basic")

from dataclasses import replace
from unittest.mock import patch

import pytest
from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QFont, QFontInfo
from PySide6.QtQml import QQmlApplicationEngine, QQmlComponent

from nexora.bootstrap import (
    REQUIRED_FONT_FAMILIES,
    build_app_container,
    load_embedded_fonts,
    wire_qml_engine,
)
from nexora.domain.exceptions.errors import ConfigurationError
from nexora.infrastructure.configuration.manager import ConfigManager
from nexora.infrastructure.configuration.paths import resolve_app_paths
from nexora.presentation.theme_controller import ThemeController
from tests.conftest import teardown_qml_session


def test_main_qml_loads_without_warnings_and_hot_switches_themes(
    qapp: object, tmp_path: Path
) -> None:
    cfg_dir = tmp_path / "cfg"
    data_dir = tmp_path / "data"

    container = build_app_container(config_dir_override=cfg_dir, data_dir_override=data_dir)
    engine = QQmlApplicationEngine()
    warnings: list[str] = []
    engine.warnings.connect(lambda ws: warnings.extend([w.toString() for w in ws]))

    try:
        wire_qml_engine(engine, container)
        roots = engine.rootObjects()
        assert len(roots) == 1
        assert warnings == [], f"Advertencias QML inesperadas: {warnings}"
        # El menu lateral inicia expandido por defecto y no se colapsa automaticamente al arrancar
        assert container.shell_vm.sidebarCollapsed is False

        # Cambio en caliente de los 3 temas sin reiniciar
        container.theme_controller.setThemeMode("dark")
        assert container.theme_controller.themeMode == "dark"
        assert container.theme_controller.isDark is True

        container.theme_controller.setThemeMode("light")
        assert container.theme_controller.themeMode == "light"
        assert container.theme_controller.isDark is False

        container.theme_controller.setThemeMode("dark")
        # Navegacion entre modulos
        container.router.navigate("planner")
        assert container.router.currentModule == "planner"
        container.router.navigate("settings")
        assert container.router.currentModule == "settings"

        # Persistencia de geometria normal independiente del modo maximizado
        container.shell_vm.updateWindowGeometry(150, 90, 1280, 760, False)
        container.shell_vm.updateWindowGeometry(0, 0, 1920, 1080, True)
        container.shell_vm.prepareShutdown()

        # Verificar persistencia tras reinicio simulado
        reloaded = ConfigManager(cfg_dir / "nexora_config.json").load()
        assert reloaded.appearance.theme.value == "dark"
        assert reloaded.window.last_module.value == "settings"
        assert reloaded.window.maximized is True
        assert (reloaded.window.width, reloaded.window.height) == (1280, 760)
        assert (reloaded.window.x, reloaded.window.y) == (150, 90)
    finally:
        teardown_qml_session(engine, container)


def test_system_theme_reacts_to_os_color_scheme_changes(qapp: object, tmp_path: Path) -> None:
    cfg_file = tmp_path / "nexora_config.json"
    manager = ConfigManager(cfg_file)
    config = manager.load()

    current_os_scheme = [Qt.ColorScheme.Dark]
    controller = ThemeController(
        config=config,
        config_manager=manager,
        system_scheme_provider=lambda: current_os_scheme[0],
    )
    assert controller.themeMode == "system"
    assert controller.isDark is True

    current_os_scheme[0] = Qt.ColorScheme.Light
    controller._on_system_scheme_changed(Qt.ColorScheme.Light)
    assert controller.isDark is False


def test_embedded_fonts_registered_and_resolved_in_qml(qapp: object, tmp_path: Path) -> None:
    paths = resolve_app_paths()
    registered = load_embedded_fonts(paths.fonts_dir, strict=True)
    for fam in REQUIRED_FONT_FAMILIES:
        assert fam in registered
        info = QFontInfo(QFont(fam))
        assert info.family() == fam
        assert info.exactMatch() is True

    container = build_app_container(
        config_dir_override=tmp_path / "cfg",
        data_dir_override=tmp_path / "data",
    )
    engine = QQmlApplicationEngine()
    try:
        engine.addImportPath(str(paths.qml_dir))
        engine.rootContext().setContextProperty("themeController", container.theme_controller)

        qml_probe = b"""
import QtQuick
import themes 1.0

Item {
    property string displayResolved: tDisplay.fontInfo.family
    property string bodyResolved: tBody.fontInfo.family
    property string monoResolved: tMono.fontInfo.family

    Text { id: tDisplay; text: "NEXORA"; font.family: Theme.fontDisplay }
    Text { id: tBody; text: "Body"; font.family: Theme.fontBody }
    Text { id: tMono; text: "08:00"; font.family: Theme.fontMono }
}
"""
        comp = QQmlComponent(engine)
        comp.setData(qml_probe, QUrl("qrc:/test/FontProbe.qml"))
        obj = comp.create()
        assert obj is not None, f"Errores QML FontProbe: {[e.toString() for e in comp.errors()]}"
        assert obj.property("displayResolved") == "Space Grotesk"
        assert obj.property("bodyResolved") == "Inter"
        assert obj.property("monoResolved") == "JetBrains Mono"
        obj.deleteLater()
    finally:
        teardown_qml_session(engine, container)


def test_reduced_motion_and_settings_reset_in_qml(qapp: object, tmp_path: Path) -> None:
    cfg_dir = tmp_path / "cfg"
    data_dir = tmp_path / "data"
    container = build_app_container(config_dir_override=cfg_dir, data_dir_override=data_dir)
    engine = QQmlApplicationEngine()
    try:
        engine.addImportPath(str(container.paths.qml_dir))
        engine.rootContext().setContextProperty("themeController", container.theme_controller)

        motion_probe = b"""
import QtQuick
import themes 1.0

QtObject {
    property bool isReduced: Motion.reduced
    property int modDur: Motion.moduleTransition
    property int tabDur: Motion.tabTransition
    property int toastIn: Motion.toastEnter
    property int toastHold: Motion.toastHold
    property int toastOut: Motion.toastExit
}
"""
        comp = QQmlComponent(engine)
        comp.setData(motion_probe, QUrl("qrc:/test/MotionProbe.qml"))
        probe = comp.create()
        assert probe is not None

        assert probe.property("isReduced") is False
        assert probe.property("modDur") == 240
        assert probe.property("tabDur") == 240
        assert probe.property("toastIn") == 800
        assert probe.property("toastHold") == 3000
        assert probe.property("toastOut") == 800

        container.theme_controller.setReducedMotion(True)
        assert probe.property("isReduced") is True
        assert probe.property("modDur") == 0
        assert probe.property("tabDur") == 0
        assert probe.property("toastIn") == 0
        assert probe.property("toastOut") == 0

        # Restablecer configuracion a defaults desde SettingsViewModel y validar persistencia
        container.theme_controller.setThemeMode("dark")
        container.settings_vm.setMaxDailyWorkHours(6.5)
        container.settings_vm.resetToDefaults()

        assert container.theme_controller.themeMode == "system"
        assert container.theme_controller.reducedMotion is False
        assert container.settings_vm.maxDailyWorkHours == 4.0
        assert probe.property("isReduced") is False
        assert probe.property("modDur") == 240

        reloaded = ConfigManager(cfg_dir / "nexora_config.json").load()
        assert reloaded.appearance.theme.value == "system"
        assert reloaded.appearance.reduced_motion is False
        assert reloaded.daily_load.max_daily_work_hours == 4.0
        probe.deleteLater()
    finally:
        teardown_qml_session(engine, container)


def test_wire_qml_engine_aborts_qml_load_when_mandatory_font_missing(
    qapp: object, tmp_path: Path
) -> None:
    """wire_qml_engine() debe exigir fuentes con strict=True e interrumpir la carga de Main.qml si faltan."""
    empty_fonts = tmp_path / "missing_fonts"
    empty_fonts.mkdir()

    container = build_app_container(
        config_dir_override=tmp_path / "cfg",
        data_dir_override=tmp_path / "data",
    )
    container.paths = replace(container.paths, fonts_dir=empty_fonts)
    engine = QQmlApplicationEngine()
    try:
        with pytest.raises(ConfigurationError) as exc_info:
            wire_qml_engine(engine, container)
        assert exc_info.value.code == "MISSING_FONTS"
        assert engine.rootObjects() == []
    finally:
        teardown_qml_session(engine, container)


def test_wire_qml_engine_registers_fonts_before_loading_main_qml(
    qapp: object, tmp_path: Path
) -> None:
    """Verifica el orden estricto: load_embedded_fonts(..., strict=True) se ejecuta antes de engine.load()."""
    container = build_app_container(
        config_dir_override=tmp_path / "cfg",
        data_dir_override=tmp_path / "data",
    )
    engine = QQmlApplicationEngine()
    call_order: list[str] = []

    orig_load_fonts = load_embedded_fonts
    orig_engine_load = engine.load

    def tracked_load_fonts(fonts_dir: Path, *, strict: bool = True) -> list[str]:
        assert strict is True
        call_order.append("load_embedded_fonts")
        return orig_load_fonts(fonts_dir, strict=strict)

    def tracked_engine_load(path: str) -> None:
        call_order.append("engine.load")
        orig_engine_load(path)

    try:
        with (
            patch("nexora.bootstrap.load_embedded_fonts", side_effect=tracked_load_fonts),
            patch.object(engine, "load", side_effect=tracked_engine_load),
        ):
            wire_qml_engine(engine, container)

        assert call_order == ["load_embedded_fonts", "engine.load"]
        assert len(engine.rootObjects()) == 1
    finally:
        teardown_qml_session(engine, container)


def test_planner_import_vm_catalog_filters_and_qml_zero_warnings(
    qapp: object, tmp_path: Path
) -> None:
    """Valida PlannerShellPage.qml + PlannerImportViewModel (catalogo, filtros e historico) sin warnings."""
    from nexora.application.dto.planner_dto import (
        ImportOfferCommand,
        RunHistoricalMatchCommand,
    )

    fixtures = Path(__file__).resolve().parents[1] / "fixtures" / "pdfs"
    container = build_app_container(
        config_dir_override=tmp_path / "cfg",
        data_dir_override=tmp_path / "data",
    )
    engine = QQmlApplicationEngine()
    warnings: list[str] = []
    engine.warnings.connect(lambda ws: warnings.extend([w.toString() for w in ws]))

    try:
        container.import_offer_uc.execute(
            ImportOfferCommand(
                fixtures / "Consultar-Horario_2026-2.pdf",
                es_objetivo=False,
                es_historico=True,
            )
        )
        res_271 = container.import_offer_uc.execute(
            ImportOfferCommand(
                fixtures / "Consultar-Horario_2027-1.pdf",
                es_objetivo=True,
                es_historico=False,
            )
        )
        container.historical_match_uc.execute(
            RunHistoricalMatchCommand(target_periodo_id=res_271.periodo_id)
        )

        vm = container.planner_import_vm
        vm.refreshAll()
        assert len(vm.periods) == 2
        assert vm.selectedPeriodId == res_271.periodo_id
        assert len(vm.filteredSubjects) == 29

        vm.setSearchQuery("UPC09")
        assert len(vm.filteredSubjects) == 1
        vm.selectSubject("UPC09")
        assert len(vm.selectedSubjectGroups) == 9
        assert len(vm.filteredHistoricalMatches) >= 9

        vm.setSearchQuery("")
        vm.setConfidenceFilter("alta")
        assert all(m["nivel_confianza"] == "alta" for m in vm.filteredHistoricalMatches)

        first_match_id = int(vm.filteredHistoricalMatches[0]["id"])
        vm.validateMatch(first_match_id, "confirmada")
        assert any(
            m["id"] == first_match_id and m["estado_validacion"] == "confirmada"
            for m in vm.filteredHistoricalMatches
        )

        wire_qml_engine(engine, container)
        container.router.navigate("planner")
        assert len(engine.rootObjects()) == 1
        assert warnings == [], f"Warnings QML en PlannerShellPage: {warnings}"
    finally:
        teardown_qml_session(engine, container)


def test_phase2_builder_and_my_schedule_viewmodels_and_qml_zero_warnings(
    qapp: object, tmp_path: Path
) -> None:
    """Valida PlannerBuilderViewModel, MyScheduleViewModel, guardado y carga QML sin warnings."""
    from nexora.application.dto.planner_dto import ImportOfferCommand
    from nexora.application.dto.schedule_dto import (
        GenerateSchedulesCommand,
        SaveAlternativeAsScheduleCommand,
    )
    from nexora.domain.entities.schedule import SchedulePreferences
    from nexora.domain.enums.domain_enums import ScheduleStatus

    fixtures = Path(__file__).resolve().parents[1] / "fixtures" / "pdfs"
    container = build_app_container(
        config_dir_override=tmp_path / "cfg",
        data_dir_override=tmp_path / "data",
    )
    engine = QQmlApplicationEngine()
    warnings: list[str] = []
    engine.warnings.connect(lambda ws: warnings.extend([w.toString() for w in ws]))

    try:
        res_271 = container.import_offer_uc.execute(
            ImportOfferCommand(
                fixtures / "Consultar-Horario_2027-1.pdf",
                es_objetivo=True,
                es_historico=False,
            )
        )
        builder_vm = container.planner_builder_vm
        builder_vm.setActivePeriod(res_271.periodo_id)
        assert builder_vm.activePeriodId == res_271.periodo_id
        assert len(builder_vm.availableSubjects) == 29

        # Seleccionar 3 materias + bloqueo 6am
        builder_vm.toggleNoSixAm()
        assert builder_vm.noSixAmActive is True
        builder_vm.toggleSubject("UPC08")
        builder_vm.toggleSubject("UPC09")
        assert builder_vm.selectedSubjectsCount == 2

        # Generar y guardar un horario para que MyScheduleViewModel cargue datos reales
        gen = container.generate_schedules_uc.execute(
            GenerateSchedulesCommand(
                preferences=SchedulePreferences(
                    periodo_id=res_271.periodo_id,
                    asignaturas_codigos=["UPC08", "UPC09"],
                    max_alternatives=2,
                )
            )
        )
        assert gen.alternativas
        container.save_schedule_uc.execute(
            SaveAlternativeAsScheduleCommand(
                periodo_id=res_271.periodo_id,
                nombre="Horario UI Test",
                alternative=gen.alternativas[0],
                tipo_estado=ScheduleStatus.PLANIFICADO,
            )
        )

        my_vm = container.my_schedule_vm
        my_vm.refreshAll()
        assert len(my_vm.schedules) == 1
        assert len(my_vm.versions) == 1
        assert len(my_vm.detailedGroups) == 2
        assert len(my_vm.weeklyGrid["days"]) >= 1

        wire_qml_engine(engine, container)
        container.router.navigate("planner")
        assert len(engine.rootObjects()) == 1
        assert warnings == [], f"Warnings QML en Fase 2 Planner: {warnings}"
    finally:
        teardown_qml_session(engine, container)


def test_interactive_module_tutorials_persist_in_config_and_only_run_once(
    qapp: object, tmp_path: Path
) -> None:
    """Valida el sistema de tutoriales con foco por modulo y persistencia en nexora_config.json."""
    from PySide6.QtCore import QMetaObject, QObject
    from PySide6.QtTest import QTest

    _ = qapp
    cfg_dir = tmp_path / "cfg"
    data_dir = tmp_path / "data"

    container = build_app_container(config_dir_override=cfg_dir, data_dir_override=data_dir)
    engine = QQmlApplicationEngine()
    warnings: list[str] = []
    engine.warnings.connect(lambda ws: warnings.extend([w.toString() for w in ws]))

    try:
        # 1. Por defecto todos los tutoriales y sub-tutoriales inician en False
        for mod in (
            "dashboard",
            "planner",
            "planner_historical",
            "planner_builder",
            "planner_results",
            "tasks",
            "tasks_plan",
            "sync",
            "intelligence",
            "settings",
        ):
            assert container.shell_vm.shouldShowTutorial(mod) is True

        wire_qml_engine(engine, container)
        root = engine.rootObjects()[0]
        assert isinstance(root, QObject)
        root.show()  # type: ignore[attr-defined]

        # Esperar el disparo automatico del tutorial de Dashboard al abrir por primera vez
        overlay = root.findChild(QObject, "nexoraTutorialOverlay")
        assert overlay is not None
        QTest.qWait(400)
        assert overlay.property("active") is True
        assert overlay.property("activeModule") == "dashboard"
        assert overlay.property("hasSpotlight") is True

        # Recorrer todos los pasos del Dashboard hasta el ultimo (panel izquierdo) sin cambiar de modulo
        raw_steps = overlay.property("steps")
        steps_list = raw_steps.toVariant() if hasattr(raw_steps, "toVariant") else raw_steps
        assert len(steps_list) == 6
        for _ in range(len(steps_list) - 1):
            QMetaObject.invokeMethod(overlay, "nextStep")
            QTest.qWait(30)
        assert overlay.property("isLastStep") is True
        assert container.router.currentModule == "dashboard"
        raw_cur = overlay.property("currentStep")
        cur_step = raw_cur.toVariant() if hasattr(raw_cur, "toVariant") else raw_cur
        assert cur_step["target"] == "tutorialSidebar"

        # Finalizar tutorial del Dashboard -> persiste dashboard=True en nexora_config.json
        QMetaObject.invokeMethod(overlay, "finish")
        QTest.qWait(30)
        assert overlay.property("active") is False

        reloaded = ConfigManager(cfg_dir / "nexora_config.json").load()
        assert reloaded.tutorials.dashboard is True
        assert reloaded.tutorials.planner is False
        assert reloaded.tutorials.tasks is False
        assert reloaded.tutorials.sync is False
        assert reloaded.tutorials.intelligence is False
        assert reloaded.tutorials.settings is False

        # Entrar a Planner por primera vez -> activa su propio tutorial y al omitir guarda True
        container.router.navigate("planner")
        QTest.qWait(400)
        assert overlay.property("active") is True
        assert overlay.property("activeModule") == "planner"
        QMetaObject.invokeMethod(overlay, "skip")
        QTest.qWait(30)
        assert overlay.property("active") is False

        reloaded2 = ConfigManager(cfg_dir / "nexora_config.json").load()
        assert reloaded2.tutorials.planner is True

        # Volver a Dashboard y luego a Planner -> ya no se muestran nuevamente
        container.router.navigate("dashboard")
        QTest.qWait(380)
        assert overlay.property("active") is False
        container.router.navigate("planner")
        QTest.qWait(380)
        assert overlay.property("active") is False

        # Entrar a Configuracion -> 5 pasos con auto-scroll por todos los apartados
        container.router.navigate("settings")
        QTest.qWait(400)
        assert overlay.property("active") is True
        assert overlay.property("activeModule") == "settings"
        raw_set_steps = overlay.property("steps")
        set_steps = raw_set_steps.toVariant() if hasattr(raw_set_steps, "toVariant") else raw_set_steps
        assert len(set_steps) == 5
        for _ in range(len(set_steps) - 1):
            QMetaObject.invokeMethod(overlay, "nextStep")
            QTest.qWait(30)
        assert overlay.property("isLastStep") is True
        QMetaObject.invokeMethod(overlay, "finish")
        QTest.qWait(30)
        assert ConfigManager(cfg_dir / "nexora_config.json").load().tutorials.settings is True

        # Sub-tutorial de Generar horario (planner_builder) al cambiar a subvista 2
        container.router.navigate("planner")
        QTest.qWait(60)
        container.shell_vm.requestTutorialIfNeeded("planner_builder")
        QTest.qWait(380)
        assert overlay.property("active") is True
        assert overlay.property("activeModule") == "planner_builder"
        QMetaObject.invokeMethod(overlay, "finish")
        QTest.qWait(30)
        assert ConfigManager(cfg_dir / "nexora_config.json").load().tutorials.planner_builder is True

        # Ventanita flotante sin oscurecimiento al abrir AssisGo por primera vez
        intro_card = root.findChild(QObject, "nexoraAssisGoIntroCard")
        assert intro_card is not None
        assert intro_card.property("active") is False
        container.shell_vm.toggleAssisGoDrawer()
        QTest.qWait(40)
        assert intro_card.property("active") is True
        intro_card.setProperty("active", False)
        intro_card.acknowledged.emit()  # type: ignore[attr-defined]
        QTest.qWait(30)
        assert ConfigManager(cfg_dir / "nexora_config.json").load().tutorials.assisgo is True

        # Reiniciar tutoriales vuelve todos a False en nexora_config.json
        container.shell_vm.resetAllTutorials()
        reloaded3 = ConfigManager(cfg_dir / "nexora_config.json").load()
        assert reloaded3.tutorials.dashboard is False
        assert reloaded3.tutorials.planner is False
        assert reloaded3.tutorials.planner_builder is False
        assert reloaded3.tutorials.settings is False
        assert reloaded3.tutorials.assisgo is False

        assert warnings == [], f"Warnings QML inesperados en tutoriales: {warnings}"
    finally:
        teardown_qml_session(engine, container)
