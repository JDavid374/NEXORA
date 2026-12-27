"""Pruebas UI headless de Fase 7 (NEXORA AssisGo): 0 warnings QML, Drawer, Intelligence Tab y flujo."""

from __future__ import annotations

import os
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QUICK_CONTROLS_STYLE", "Basic")

from PySide6.QtCore import QObject, Qt, QtMsgType, qInstallMessageHandler
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtQuick import QQuickWindow
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from nexora.application.dto.assisgo_dto import SendAssisGoMessageCommand
from nexora.application.ports.ai_provider_port import (
    AIChatCompletionResponse,
    AITokenAccounting,
    AIToolCall,
)
from nexora.application.use_cases.assisgo.execute_assisgo_turn import ExecuteAssisGoTurnUseCase
from nexora.bootstrap import build_app_container, wire_qml_engine
from nexora.domain.enums.domain_enums import AIMode, CloudAIProvider
from tests.conftest import teardown_qml_session


def _find_by_object_name(root: QObject, name: str) -> QObject | None:
    if root.objectName() == name:
        return root
    for child in root.findChildren(QObject):
        if child.objectName() == name:
            return child
    return None


def test_phase7_assisgo_drawer_and_intelligence_tab_zero_qml_warnings(tmp_path: Path) -> None:
    """Valida Main.qml + AssisGoDrawer expandido + Intelligence Tab 4 (AssisGo) con 0 warnings QML."""
    app = QApplication.instance() or QApplication([])
    captured_warnings: list[str] = []

    def _msg_handler(msg_type: QtMsgType, _ctx: object, message: str) -> None:
        if msg_type in (
            QtMsgType.QtWarningMsg,
            QtMsgType.QtCriticalMsg,
            QtMsgType.QtFatalMsg,
        ):
            if (
                "QStandardPaths" in message
                or "offscreen" in message.lower()
                or "QFontDatabase: Cannot find font directory" in message
            ):
                return
            captured_warnings.append(message)

    prev_handler = qInstallMessageHandler(_msg_handler)
    container = build_app_container(
        config_dir_override=tmp_path / "cfg",
        data_dir_override=tmp_path / "data",
    )
    engine = QQmlApplicationEngine()
    qml_warnings: list[str] = []
    engine.warnings.connect(lambda ws: qml_warnings.extend(w.toString() for w in ws))

    try:
        wire_qml_engine(engine, container)
        app.processEvents()
        assert engine.rootObjects(), "Main.qml no cargó correctamente."
        root = engine.rootObjects()[0]

        # 1. Estado IA desactivada: abrir drawer AssisGo y verificar propiedades
        assert container.assisgo_vm.aiEnabled is False
        container.shell_vm.toggleAssisGoDrawer()
        app.processEvents()
        assert container.shell_vm.assisgoDrawerOpen is True

        # 2. Abrir recordatorio contextual -> adjunta context_ref limpio
        container.assisgo_vm.register_incoming_reminder(
            "Entrega próxima en 10 min",
            "«Taller 1» vence a las 18:00.",
            "actividad",
            42,
            "due:act:42",
        )
        assert container.assisgo_vm.hasLatestReminder is True
        container.assisgo_vm.useLatestReminderAsContext()
        app.processEvents()
        assert container.assisgo_vm.hasContextRef is True
        assert "Taller 1" in container.assisgo_vm.contextRefLabel

        # 3. Activar IA (estado Cloud en memoria) y verificar cambio reactivo + tarjeta de confirmacion
        container.config.intelligence.mode = AIMode.CLOUD
        container.config.intelligence.cloud_provider = CloudAIProvider.GEMINI
        container.config.intelligence.cloud_model = "gemini-2.5-flash"
        container.config.intelligence.usage_notice_acknowledged = True
        container.config_manager.save(container.config)
        container.assisgo_vm.refreshAiState()
        app.processEvents()
        assert container.assisgo_vm.aiEnabled is True

        # Simular una propuesta pendiente de confirmacion para validar renderizado de tarjeta
        class _FakeAI:
            ai_enabled = True
            mode = AIMode.CLOUD
            is_eco_local_profile = False
            active_provider_label = "Gemini"
            active_model_name = "gemini-2.5-flash"

            def needs_usage_notice(self) -> bool:
                return False

            def usage_notice_message(self) -> str:
                return ""

            def acknowledge_usage_notice(self) -> None:
                pass

            def get_effective_system_prompt(self) -> str:
                return "AssisGo"

            def __init__(self) -> None:
                self._step = 0

            def chat_turn_step(self, **_kw: object) -> tuple[AIChatCompletionResponse, str, str]:
                self._step += 1
                if self._step == 1:
                    return (
                        AIChatCompletionResponse(
                            tool_calls=(
                                AIToolCall(
                                    id="ui_w1",
                                    name="prepare_create_activity",
                                    arguments_json='{"nombre":"Parcial Cálculo","fecha_entrega":"2026-12-28"}',
                                ),
                            ),
                            usage=AITokenAccounting(10, 10, 20),
                        ),
                        "gemini",
                        "gemini-2.5-flash",
                    )
                return (
                    AIChatCompletionResponse(
                        content="Confirma la creación de Parcial Cálculo en la tarjeta.",
                        usage=AITokenAccounting(15, 10, 25),
                    ),
                    "gemini",
                    "gemini-2.5-flash",
                )

        uc = ExecuteAssisGoTurnUseCase(
            uow_factory=container.create_uow,
            ai_service=_FakeAI(),
            context_builder=container.execute_assisgo_turn_uc._context_builder,
            tool_registry=container.execute_assisgo_turn_uc._tool_registry,
            event_bus=container.event_bus,
        )
        turn = uc.execute(
            SendAssisGoMessageCommand(
                user_message="Registra Parcial Cálculo para el 28 de diciembre",
                reference_now=datetime(2026, 12, 21, 10, 0, tzinfo=ZoneInfo("America/Bogota")),
            )
        )
        assert len(turn.pending_operations) == 1
        container.assisgo_vm.refreshAll()
        app.processEvents()
        assert container.assisgo_vm.pendingConfirmationCount == 1

        # 4. Navegar a Intelligence -> Tab 4 (AssisGo vista completa) y verificar 0 warnings
        container.router.navigate("intelligence")
        container.router.setSubTab("intelligence", 4)
        app.processEvents()

        # Verificar que el input existe y es editable (protegido frente al atajo Tab de Main.qml)
        prompt_input = _find_by_object_name(root, "assisgoPromptInput")
        assert prompt_input is not None
        assert prompt_input.property("readOnly") is False

        # Rechazar operacion desde ViewModel y comprobar actualizacion inmediata
        op_id = turn.pending_operations[0].id
        assert op_id is not None
        container.assisgo_vm.rejectOperation(op_id)
        app.processEvents()
        assert container.assisgo_vm.pendingConfirmationCount == 0

        assert qml_warnings == [], f"Warnings QML inesperados: {qml_warnings}"
        assert captured_warnings == [], f"Warnings Qt inesperados: {captured_warnings}"
    finally:
        try:
            teardown_qml_session(engine, container)
        finally:
            qInstallMessageHandler(prev_handler)


def test_audit5_global_shortcuts_tab_and_ctrl_j_across_all_modules_and_input_safety(
    tmp_path: Path,
) -> None:
    """Auditoria 5 (#10): Tab y Ctrl+J abren/cierran AssisGo en los 6 modulos sin romper campos de texto."""
    app = QApplication.instance() or QApplication([])
    container = build_app_container(
        config_dir_override=tmp_path / "cfg",
        data_dir_override=tmp_path / "data",
    )
    engine = QQmlApplicationEngine()
    try:
        wire_qml_engine(engine, container)
        app.processEvents()
        root = engine.rootObjects()[0]
        assert isinstance(root, QQuickWindow)
        root.show()
        root.requestActivate()
        app.processEvents()

        # Asegurar drawer cerrado inicialmente
        if container.shell_vm.assisgoDrawerOpen:
            container.shell_vm.toggleAssisGoDrawer()
            app.processEvents()

        # 1. Probar Ctrl+J y Tab en TODOS los 6 modulos de la aplicacion
        for mod in ("dashboard", "planner", "tasks", "sync", "intelligence", "settings"):
            container.router.navigate(mod)
            app.processEvents()
            focused_item = root.activeFocusItem()
            if focused_item is not None:
                focused_item.setFocus(False)
                app.processEvents()

            # Ctrl+J abre y cierra AssisGo
            assert container.shell_vm.assisgoDrawerOpen is False
            QTest.keyClick(root, Qt.Key.Key_J, Qt.KeyboardModifier.ControlModifier)
            app.processEvents()
            assert container.shell_vm.assisgoDrawerOpen is True, f"Ctrl+J no abrió en {mod}"

            QTest.keyClick(root, Qt.Key.Key_J, Qt.KeyboardModifier.ControlModifier)
            app.processEvents()
            assert container.shell_vm.assisgoDrawerOpen is False, f"Ctrl+J no cerró en {mod}"

            # Tab (fuera de campos de texto) abre y cierra AssisGo
            QTest.keyClick(root, Qt.Key.Key_Tab)
            app.processEvents()
            assert container.shell_vm.assisgoDrawerOpen is True, f"Tab no abrió en {mod}"

            QTest.keyClick(root, Qt.Key.Key_Tab)
            app.processEvents()
            assert container.shell_vm.assisgoDrawerOpen is False, f"Tab no cerró en {mod}"

        # 2. Activar IA, abrir AssisGo, enfocar el TextArea de chat y verificar que Tab NO cierra el drawer
        container.config.intelligence.mode = AIMode.CLOUD
        container.config.intelligence.cloud_provider = CloudAIProvider.GEMINI
        container.config.intelligence.cloud_model = "gemini-2.5-flash"
        container.config_manager.save(container.config)
        container.assisgo_vm.refreshAiState()
        container.shell_vm.toggleAssisGoDrawer()
        drawer_panel = _find_by_object_name(root, "assisgoDrawerPanel")
        assert drawer_panel is not None
        prompt_input = _find_by_object_name(drawer_panel, "assisgoPromptInput")
        assert prompt_input is not None

        # Esperar deterministicamente a que la animacion del drawer termine y el input reciba foco activo
        for _ in range(60):
            app.processEvents()
            prompt_input.forceActiveFocus()  # type: ignore[attr-defined]
            app.processEvents()
            if prompt_input.property("activeFocus") is True:
                break
            QTest.qWait(25)

        assert container.shell_vm.assisgoDrawerOpen is True
        assert prompt_input.property("activeFocus") is True
        assert root.property("_tabBlockedByControl") is True

        # Pulsar Tab estando dentro del campo de texto NO debe cerrar el drawer
        QTest.keyClick(root, Qt.Key.Key_Tab)
        app.processEvents()
        assert container.shell_vm.assisgoDrawerOpen is True

        # Pero Ctrl+J SI sigue cerrando el drawer incluso con el foco en el input
        QTest.keyClick(root, Qt.Key.Key_J, Qt.KeyboardModifier.ControlModifier)
        app.processEvents()
        assert container.shell_vm.assisgoDrawerOpen is False
    finally:
        teardown_qml_session(engine, container)
