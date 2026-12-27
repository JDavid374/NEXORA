"""Pruebas UI interactivas (O-03): cobertura global qInstallMessageHandler y flujos de Planner."""

from __future__ import annotations

import os
from datetime import date, timedelta
from pathlib import Path
from typing import Any

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QUICK_CONTROLS_STYLE", "Basic")

from PySide6.QtCore import QObject, Qt, QtMsgType, qInstallMessageHandler
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtQuick import QQuickItem, QQuickWindow  # noqa: F401
from PySide6.QtTest import QTest

from nexora.application.dto.planner_dto import ImportOfferCommand, RunHistoricalMatchCommand
from nexora.application.dto.schedule_dto import (
    GenerateSchedulesCommand,
    SaveAlternativeAsScheduleCommand,
)
from nexora.application.dto.tasks_dto import CreateActivityCommand, GeneratePlanCommand
from nexora.bootstrap import build_app_container, wire_qml_engine
from nexora.domain.entities.schedule import SchedulePreferences
from nexora.domain.enums.domain_enums import ScheduleStatus, TaskCategory, TaskPriority
from tests.conftest import teardown_qml_session

FIXTURES_PDF_DIR = Path(__file__).resolve().parents[1] / "fixtures" / "pdfs"


def _walk_qobjects(root: QObject) -> list[QObject]:
    out: list[QObject] = []
    stack: list[QObject] = [root]
    while stack:
        node = stack.pop()
        out.append(node)
        stack.extend(node.children())
    return out


def _find_stack_view(root: QObject) -> QObject:
    for obj in _walk_qobjects(root):
        if obj.property("depth") is not None and obj.property("currentItem") is not None:
            return obj
    raise AssertionError("No se encontro StackView principal en Main.qml")


def _find_exit_flow(root: QObject) -> QObject:
    for obj in _walk_qobjects(root):
        if obj.property("forceClosing") is not None and obj.property("isOpen") is not None:
            return obj
    raise AssertionError("No se encontro NexoraExitDialog en Main.qml")


def _install_strict_qml_handler(captured: list[str]) -> Any:
    def _handler(msg_type: QtMsgType, _ctx: object, message: str) -> None:
        if msg_type in (
            QtMsgType.QtWarningMsg,
            QtMsgType.QtCriticalMsg,
            QtMsgType.QtFatalMsg,
        ):
            if "QFontDatabase: Cannot find font directory" in message:
                return
            captured.append(f"{msg_type.name}: {message}")

    return qInstallMessageHandler(_handler)


def _seed_planner_and_phase3_to_6_data(
    container: Any,
    *,
    schedule_status: ScheduleStatus = ScheduleStatus.MATRICULADO,
) -> dict[str, int]:
    container.import_offer_uc.execute(
        ImportOfferCommand(
            FIXTURES_PDF_DIR / "Consultar-Horario_2026-2.pdf",
            es_objetivo=False,
            es_historico=True,
        )
    )
    r271 = container.import_offer_uc.execute(
        ImportOfferCommand(
            FIXTURES_PDF_DIR / "Consultar-Horario_2027-1.pdf",
            es_objetivo=True,
            es_historico=False,
        )
    )
    container.historical_match_uc.execute(
        RunHistoricalMatchCommand(target_periodo_id=r271.periodo_id)
    )
    gen = container.generate_schedules_uc.execute(
        GenerateSchedulesCommand(
            preferences=SchedulePreferences(
                periodo_id=r271.periodo_id,
                asignaturas_codigos=["UPC08", "UPC09", "FS202"],
                max_alternatives=2,
            )
        )
    )
    assert gen.alternativas
    saved = container.save_schedule_uc.execute(
        SaveAlternativeAsScheduleCommand(
            periodo_id=r271.periodo_id,
            nombre="Horario UI O03",
            alternative=gen.alternativas[0],
            tipo_estado=schedule_status,
        )
    )
    assert saved.horario.id is not None

    act = container.manage_activities_uc.create_activity(
        CreateActivityCommand(
            nombre="Taller UI Desktop O03",
            objetivos="Validar convivencia Planner + Tasks + Calendario",
            categoria=TaskCategory.TALLER,
            prioridad=TaskPriority.HIGH,
            fecha_entrega=date.today() + timedelta(days=5),
            tiempo_estimado_min=120,
        )
    )
    assert act.id is not None
    container.generate_plan_uc.execute(GeneratePlanCommand(actividad_id=act.id))

    container.dashboard_vm.refresh()
    container.planner_import_vm.refreshAll()
    container.planner_builder_vm.setActivePeriod(r271.periodo_id)
    container.my_schedule_vm.refreshAll()
    container.calendar_vm.refresh()
    container.tasks_vm.refresh()
    container.intelligence_vm.refreshAll()
    container.sync_vm.refreshAll()
    return {"periodo_id": int(r271.periodo_id), "horario_id": int(saved.horario.id)}


def test_o03_global_qml_message_handler_sweep_all_modules_tabs_subviews_and_popups(
    qapp: object,
    tmp_path: Path,
) -> None:
    """Barrido global con qInstallMessageHandler sobre los 6 modulos (incl. Planner), pestanas y popups."""
    _ = qapp
    app = QGuiApplication.instance()
    assert app is not None

    qt_msgs: list[str] = []
    engine_warnings: list[str] = []
    prev_handler = _install_strict_qml_handler(qt_msgs)

    container = build_app_container(
        config_dir_override=tmp_path / "cfg",
        data_dir_override=tmp_path / "data",
    )
    engine = QQmlApplicationEngine()
    engine.warnings.connect(lambda ws: engine_warnings.extend([w.toString() for w in ws]))

    try:
        _seed_planner_and_phase3_to_6_data(container)
        wire_qml_engine(engine, container)
        roots = engine.rootObjects()
        assert len(roots) == 1
        root = roots[0]
        root.show()  # type: ignore[attr-defined]
        root.requestActivate()  # type: ignore[attr-defined]
        container.theme_controller.setReducedMotion(True)
        QTest.qWait(60)

        stack = _find_stack_view(root)
        swept_modules: list[str] = []
        swept_popups = 0

        for mod in ("dashboard", "planner", "tasks", "sync", "intelligence", "settings"):
            container.router.navigate(mod)
            QTest.qWait(50)
            page = stack.property("currentItem")
            assert page is not None, f"No se monto el modulo '{mod}'"
            swept_modules.append(mod)

            if page.property("activeTab") is not None:
                for tab_idx in (0, 1, 2):
                    page.setProperty("activeTab", tab_idx)
                    QTest.qWait(30)
            if page.property("builderSubView") is not None:
                page.setProperty("activeTab", 0)
                for sub_idx in (0, 1, 2):
                    page.setProperty("builderSubView", sub_idx)
                    QTest.qWait(30)

            for obj in _walk_qobjects(page):
                if "NexoraPopup" in obj.metaObject().className():
                    swept_popups += 1
                    obj.open()  # type: ignore[attr-defined]
                    QTest.qWait(20)
                    assert bool(obj.property("visible")) is True
                    obj.close()  # type: ignore[attr-defined]
                    QTest.qWait(20)

        assert swept_modules == ["dashboard", "planner", "tasks", "sync", "intelligence", "settings"]
        assert swept_popups >= 20
        assert engine_warnings == [], f"Advertencias QQmlApplicationEngine: {engine_warnings}"
        assert qt_msgs == [], f"Mensajes Qt/QML inesperados en runtime: {qt_msgs}"
    finally:
        try:
            teardown_qml_session(engine, container)
        finally:
            qInstallMessageHandler(prev_handler)


def test_o03_planner_interactive_tabs_subviews_popups_signals_and_state_persistence(
    qtbot: Any,
    tmp_path: Path,
) -> None:
    """Valida flujos interactivos de Planner (Fases 1-2), senales cruzadas, popups y persistencia de estado."""
    app = QGuiApplication.instance()
    assert app is not None

    qt_msgs: list[str] = []
    engine_warnings: list[str] = []
    prev_handler = _install_strict_qml_handler(qt_msgs)

    container = build_app_container(
        config_dir_override=tmp_path / "cfg",
        data_dir_override=tmp_path / "data",
    )
    engine = QQmlApplicationEngine()
    engine.warnings.connect(lambda ws: engine_warnings.extend([w.toString() for w in ws]))

    try:
        seeded = _seed_planner_and_phase3_to_6_data(
            container,
            schedule_status=ScheduleStatus.PLANIFICADO,
        )
        wire_qml_engine(engine, container)
        root = engine.rootObjects()[0]
        root.show()  # type: ignore[attr-defined]
        root.requestActivate()  # type: ignore[attr-defined]
        container.theme_controller.setReducedMotion(True)
        container.router.navigate("planner")
        QTest.qWait(80)

        stack = _find_stack_view(root)
        exit_flow = _find_exit_flow(root)
        planner_page = stack.property("currentItem")
        assert planner_page is not None
        assert planner_page.property("activeTab") == 0
        assert planner_page.property("builderSubView") == 0

        # 1. Fase 1: Catalogo -> filtro + seleccion + Validacion historica
        container.planner_import_vm.setSearchQuery("UPC08")
        assert len(container.planner_import_vm.filteredSubjects) == 1
        container.planner_import_vm.selectSubject("UPC08")
        assert len(container.planner_import_vm.selectedSubjectGroups) >= 1
        container.planner_import_vm.setSearchQuery("")

        planner_page.setProperty("builderSubView", 1)
        QTest.qWait(40)
        assert container.router.getSubTab("planner:builder") == 1

        # 2. Fase 2: Generador HiGHS + generacion real + senal goToMyScheduleRequested
        planner_page.setProperty("builderSubView", 2)
        QTest.qWait(40)
        assert container.router.getSubTab("planner:builder") == 2

        container.planner_builder_vm.toggleSubject("FS202")
        container.planner_builder_vm.toggleSubject("MT104")
        container.planner_builder_vm.generateSchedules()
        qtbot.waitUntil(
            lambda: not container.planner_builder_vm.busy
            and len(container.planner_builder_vm.alternatives) >= 1,
            timeout=15000,
        )
        assert len(container.planner_builder_vm.alternatives) >= 1

        container.planner_builder_vm.goToMyScheduleRequested.emit()
        QTest.qWait(40)
        assert planner_page.property("activeTab") == 1
        assert container.router.getSubTab("planner") == 1

        # 3. Mi horario: Semanal -> Diaria -> Detalle/Editor manual y botones destructivos (O03-H02)
        my_sched = next(
            o
            for o in _walk_qobjects(planner_page)
            if o.property("viewMode") is not None and o.property("pdfPageFormat") is not None
        )
        for mode in (0, 1, 2):
            my_sched.setProperty("viewMode", mode)
            QTest.qWait(30)
            assert container.router.getSubTab("planner:my_schedule") == mode

        # Confirmar O03-H02: localizar inequivocamente `deleteSchedulePopup` y verificar su boton 'Eliminar'
        def _popup_descendants(pop: QObject) -> list[QObject]:
            nodes = list(_walk_qobjects(pop))
            content_item = pop.property("contentItem")
            if isinstance(content_item, QObject):
                nodes.extend(_walk_qobjects(content_item))
            return nodes

        delete_schedule_popups = [
            pop
            for pop in _walk_qobjects(my_sched)
            if "NexoraPopup" in pop.metaObject().className()
            and any(
                child.property("text") == "Eliminar horario guardado"
                for child in _popup_descendants(pop)
            )
        ]
        assert len(delete_schedule_popups) == 1, (
            f"Se esperaba localizar exactamente 1 deleteSchedulePopup, encontrados: {len(delete_schedule_popups)}"
        )
        delete_schedule_popup = delete_schedule_popups[0]
        delete_confirm_buttons = [
            child
            for child in _popup_descendants(delete_schedule_popup)
            if child.property("text") == "Eliminar" and child.property("variant") is not None
        ]
        # Deduplicar por identidad de QObject si aparece tanto en children como en contentItem
        unique_confirm_buttons = list({id(b): b for b in delete_confirm_buttons}.values())
        assert len(unique_confirm_buttons) == 1
        assert unique_confirm_buttons[0].property("variant") == "danger"

        # 4. Todos los NexoraPopup modales de Planner cierran con Escape sin abrir exitDialog ni AssisGoDrawer
        planner_popups = [
            o for o in _walk_qobjects(planner_page) if "NexoraPopup" in o.metaObject().className()
        ]
        assert len(planner_popups) >= 7
        for pop in planner_popups:
            pop.open()  # type: ignore[attr-defined]
            QTest.qWait(40)
            assert bool(pop.property("visible")) is True
            drawer_before = container.shell_vm.assisgoDrawerOpen
            QTest.keyClick(root, Qt.Key.Key_Tab)  # type: ignore[arg-type]
            QTest.qWait(30)
            assert container.shell_vm.assisgoDrawerOpen is drawer_before
            QTest.keyClick(root, Qt.Key.Key_Escape)  # type: ignore[arg-type]
            QTest.qWait(40)
            assert bool(pop.property("visible")) is False
            assert bool(exit_flow.property("isOpen")) is False

        # 5. Senales cruzadas Plan B, Ver en Calendario (Fase 3) y salto desde Tasks (Fase 4)
        container.my_schedule_vm.planBRequested.emit()
        QTest.qWait(40)
        assert planner_page.property("activeTab") == 0
        assert planner_page.property("builderSubView") == 2

        container.my_schedule_vm.viewInCalendarRequested.emit(seeded["horario_id"])
        QTest.qWait(40)
        assert planner_page.property("activeTab") == 2

        planner_page.setProperty("activeTab", 0)
        QTest.qWait(30)
        container.tasks_vm.jumpToCalendarRequested.emit(date.today().isoformat())
        QTest.qWait(40)
        assert planner_page.property("activeTab") == 2

        # 6. Persistencia de subpestanas al salir y regresar con router.goBack() (Atras)
        planner_page.setProperty("activeTab", 1)
        my_sched.setProperty("viewMode", 2)
        QTest.qWait(40)

        container.router.navigate("dashboard")
        QTest.qWait(50)
        assert container.router.currentModule == "dashboard"
        assert container.router.canGoBack is True

        container.router.goBack()
        QTest.qWait(60)
        assert container.router.currentModule == "planner"
        restored_planner = stack.property("currentItem")
        assert restored_planner is not None
        assert restored_planner.property("activeTab") == 1
        restored_my_sched = next(
            o
            for o in _walk_qobjects(restored_planner)
            if o.property("viewMode") is not None and o.property("pdfPageFormat") is not None
        )
        assert restored_my_sched.property("viewMode") == 2

        # 7. Cambio de tema en caliente y alternancia de reducedMotion dentro de Planner
        for mode_name in ("dark", "light", "system"):
            container.theme_controller.setThemeMode(mode_name)
            QTest.qWait(25)
        container.theme_controller.setReducedMotion(False)
        QTest.qWait(25)
        container.theme_controller.setReducedMotion(True)
        QTest.qWait(25)

        assert engine_warnings == [], f"Advertencias QML: {engine_warnings}"
        assert qt_msgs == [], f"Mensajes Qt/QML en runtime: {qt_msgs}"
    finally:
        try:
            teardown_qml_session(engine, container)
        finally:
            qInstallMessageHandler(prev_handler)


def test_o03_desktop_shortcuts_loading_modal_scroll_and_focus_safety(
    qapp: object,
    tmp_path: Path,
) -> None:
    """Verifica atajos de teclado, proteccion de foco en TextField, NexoraLoadingModal (O03-H01) y scroll."""
    _ = qapp
    app = QGuiApplication.instance()
    assert app is not None

    qt_msgs: list[str] = []
    engine_warnings: list[str] = []
    prev_handler = _install_strict_qml_handler(qt_msgs)

    container = build_app_container(
        config_dir_override=tmp_path / "cfg",
        data_dir_override=tmp_path / "data",
    )
    engine = QQmlApplicationEngine()
    engine.warnings.connect(lambda ws: engine_warnings.extend([w.toString() for w in ws]))

    try:
        wire_qml_engine(engine, container)
        root = engine.rootObjects()[0]
        root.show()  # type: ignore[attr-defined]
        root.requestActivate()  # type: ignore[attr-defined]
        container.theme_controller.setReducedMotion(True)
        QTest.qWait(80)

        stack = _find_stack_view(root)
        exit_flow = _find_exit_flow(root)

        # 1. Atajos globales de navegacion (Ctrl+2..5, Ctrl+1, Alt+Left)
        QTest.keyClick(root, Qt.Key.Key_2, Qt.KeyboardModifier.ControlModifier)  # type: ignore[arg-type]
        QTest.qWait(50)
        assert container.router.currentModule == "planner"

        QTest.keyClick(root, Qt.Key.Key_3, Qt.KeyboardModifier.ControlModifier)  # type: ignore[arg-type]
        QTest.qWait(50)
        assert container.router.currentModule == "tasks"

        QTest.keyClick(root, Qt.Key.Key_Left, Qt.KeyboardModifier.AltModifier)  # type: ignore[arg-type]
        QTest.qWait(50)
        assert container.router.currentModule == "planner"

        # 2. Tab fuera de campo editable alterna AssisGoDrawer; Escape lo cierra sin abrir exitDialog
        assert container.shell_vm.assisgoDrawerOpen is False
        QTest.keyClick(root, Qt.Key.Key_Tab)  # type: ignore[arg-type]
        QTest.qWait(40)
        assert container.shell_vm.assisgoDrawerOpen is True

        QTest.keyClick(root, Qt.Key.Key_Escape)  # type: ignore[arg-type]
        QTest.qWait(40)
        assert container.shell_vm.assisgoDrawerOpen is False
        assert bool(exit_flow.property("isOpen")) is False

        # Ctrl+J tambien alterna AssisGoDrawer
        QTest.keyClick(root, Qt.Key.Key_J, Qt.KeyboardModifier.ControlModifier)  # type: ignore[arg-type]
        QTest.qWait(40)
        assert container.shell_vm.assisgoDrawerOpen is True
        QTest.keyClick(root, Qt.Key.Key_J, Qt.KeyboardModifier.ControlModifier)  # type: ignore[arg-type]
        QTest.qWait(40)
        assert container.shell_vm.assisgoDrawerOpen is False

        # 3. Foco en TextField editable dentro de Planner: Tab NO debe abrir AssisGoDrawer
        planner_page = stack.property("currentItem")
        assert planner_page is not None
        planner_page.setProperty("activeTab", 0)
        planner_page.setProperty("builderSubView", 2)
        QTest.qWait(40)
        text_fields = [
            o
            for o in _walk_qobjects(planner_page)
            if o.property("cursorPosition") is not None
            and o.property("readOnly") is False
            and bool(o.property("visible"))
        ]
        assert text_fields, "Debe existir al menos un TextField editable visible en Planner"
        text_fields[0].forceActiveFocus()  # type: ignore[attr-defined]
        QTest.qWait(30)
        QTest.keyClick(root, Qt.Key.Key_Tab)  # type: ignore[arg-type]
        QTest.qWait(40)
        assert container.shell_vm.assisgoDrawerOpen is False

        # 4. Verificar contenedores de scroll en Planner (Flickable / ListView montados con geometria valida)
        scrollables = [
            o
            for o in _walk_qobjects(planner_page)
            if o.property("contentHeight") is not None and o.property("contentY") is not None
        ]
        assert len(scrollables) >= 4

        # 5. O03-H01: NexoraLoadingModal asociado al Overlay global, con foco y bloqueo de Escape/Tab/Ctrl+1
        loading_modals = [
            o
            for o in _walk_qobjects(root)
            if "NexoraLoadingModal" in o.metaObject().className()
        ]
        assert len(loading_modals) == 1
        loading_modal = loading_modals[0]
        assert bool(loading_modal.property("modal")) is True
        assert bool(loading_modal.property("focus")) is True
        modal_parent = loading_modal.property("parent")
        assert modal_parent is not None, "NexoraLoadingModal debe estar asociado a Overlay.overlay"
        assert "Overlay" in modal_parent.metaObject().className(), (
            f"Se esperaba QQuickOverlay como parent de NexoraLoadingModal, "
            f"obtenido: {modal_parent.metaObject().className()}"
        )

        container.shell_vm.showLoading("Probando carga modal...", 45)
        QTest.qWait(50)
        assert bool(loading_modals[0].property("visible")) is True
        QTest.keyClick(root, Qt.Key.Key_Escape)  # type: ignore[arg-type]
        QTest.keyClick(root, Qt.Key.Key_Tab)  # type: ignore[arg-type]
        QTest.keyClick(root, Qt.Key.Key_1, Qt.KeyboardModifier.ControlModifier)  # type: ignore[arg-type]
        QTest.qWait(50)
        assert bool(exit_flow.property("isOpen")) is False
        assert container.shell_vm.assisgoDrawerOpen is False
        assert container.router.currentModule == "planner"
        container.shell_vm.hideLoading()
        QTest.qWait(40)
        assert bool(loading_modals[0].property("visible")) is False

        assert engine_warnings == [], f"Advertencias QML: {engine_warnings}"
        assert qt_msgs == [], f"Mensajes Qt/QML en runtime: {qt_msgs}"
    finally:
        try:
            teardown_qml_session(engine, container)
        finally:
            qInstallMessageHandler(prev_handler)


def test_o03_h06_crud_time_picker_scroll_precision_one_row_per_wheel_tick(
    qapp: object,
    tmp_path: Path,
) -> None:
    """O03-H06: el selector horario CRUD (hourScrollList/minuteScrollList) avanza 1 fila (32 px) por tic."""
    _ = qapp
    from PySide6.QtCore import QPoint, QPointF
    from PySide6.QtGui import QWheelEvent

    app = QGuiApplication.instance()
    assert app is not None

    qt_msgs: list[str] = []
    engine_warnings: list[str] = []
    prev_handler = _install_strict_qml_handler(qt_msgs)

    container = build_app_container(
        config_dir_override=tmp_path / "cfg",
        data_dir_override=tmp_path / "data",
    )
    engine = QQmlApplicationEngine()
    engine.warnings.connect(lambda ws: engine_warnings.extend([w.toString() for w in ws]))

    try:
        wire_qml_engine(engine, container)
        root = engine.rootObjects()[0]
        root.show()  # type: ignore[attr-defined]
        root.requestActivate()  # type: ignore[attr-defined]
        container.theme_controller.setReducedMotion(True)
        container.router.navigate("tasks")
        QTest.qWait(80)

        stack = _find_stack_view(root)
        tasks_page = stack.property("currentItem")
        assert tasks_page is not None

        def _popup_descendants(pop: QObject) -> list[QObject]:
            nodes = list(_walk_qobjects(pop))
            ci = pop.property("contentItem")
            if isinstance(ci, QObject):
                nodes.extend(_walk_qobjects(ci))
            return nodes

        time_popups = [
            pop
            for pop in _walk_qobjects(tasks_page)
            if "NexoraPopup" in pop.metaObject().className()
            and any(
                ch.property("text") == "Seleccionar hora de entrega"
                for ch in _popup_descendants(pop)
            )
        ]
        assert len(time_popups) == 1
        time_popup = time_popups[0]
        time_popup.open()  # type: ignore[attr-defined]
        QTest.qWait(60)
        assert bool(time_popup.property("visible")) is True

        # Localizar las dos listas del selector horario (model=24 y model=60)
        list_views = [
            ch
            for ch in _popup_descendants(time_popup)
            if ch.property("contentY") is not None
            and ch.property("model") in (24, 60)
        ]
        unique_lists = list({id(lv): lv for lv in list_views}.values())
        assert len(unique_lists) == 2

        for lv in unique_lists:
            wheel_handlers = [
                ch for ch in _walk_qobjects(lv) if "WheelHandler" in ch.metaObject().className()
            ]
            assert len(wheel_handlers) == 1, "Cada lista horaria debe tener su propio WheelHandler"
            lv.setProperty("contentY", 0.0)
            QTest.qWait(20)

            # Enviar 1 tic de rueda hacia abajo (angleDelta.y = -120) al centro de la lista
            center = lv.mapToScene(QPointF(lv.width() / 2.0, lv.height() / 2.0))  # type: ignore[attr-defined]
            wheel_ev = QWheelEvent(
                center,
                center,
                QPoint(0, 0),
                QPoint(0, -120),
                Qt.MouseButton.NoButton,
                Qt.KeyboardModifier.NoModifier,
                Qt.ScrollPhase.NoScrollPhase,
                False,
            )
            QGuiApplication.sendEvent(root, wheel_ev)
            QTest.qWait(30)
            after_y = float(lv.property("contentY"))
            assert after_y == 32.0, (
                f"Se esperaba desplazamiento exacto de 32.0 px (1 fila) por tic, obtenido: {after_y}"
            )

        time_popup.close()  # type: ignore[attr-defined]
        QTest.qWait(30)
        assert engine_warnings == [], f"Advertencias QML: {engine_warnings}"
        assert qt_msgs == [], f"Mensajes Qt/QML en runtime: {qt_msgs}"
    finally:
        try:
            teardown_qml_session(engine, container)
        finally:
            qInstallMessageHandler(prev_handler)
