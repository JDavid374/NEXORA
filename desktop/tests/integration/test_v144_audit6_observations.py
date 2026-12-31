"""Suite de verificacion de observaciones v1.4.4 (OBS-01 a OBS-05 y coherencia de versionado).

Cubre de forma objetiva:
- OBS-01: Sensibilidad progresiva y desplazamiento completo en Release Notes (`Main.qml`).
- OBS-02: Preservacion integra de adjuntos al reenviar mensajes en AssisGo (0, 1 y multiples
  adjuntos, nombres, tipos, contenido real, deduplicacion, archivos inexistentes e inaccesibles).
- OBS-03: Ejecucion silenciosa sin consola CMD en subprocesos OCR (`CREATE_NO_WINDOW` + `SW_HIDE`)
  preservando el funcionamiento offline del Tesseract portable.
- OBS-04: Transicion de estado del boton de actualizacion (`Descargando...` -> `Iniciando instalador...`),
  bloqueo de ejecuciones duplicadas y manejo de errores al iniciar el instalador.
- OBS-05: Control de cierre del actualizador (permanece abierto al finalizar, reinicio unico
  al pulsar «Cerrar» o la X de Windows, cero reinicios ante error).
- Versionado coherente `1.4.4` en codigo, metadatos, empaquetado e interfaz.
"""

from __future__ import annotations

import hashlib
import importlib.metadata
import os
import re
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx
import pytest
import respx
from PIL import Image, ImageDraw, ImageFont
from PySide6.QtCore import QObject
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtWidgets import QApplication

import nexora
from nexora.application.ports.ai_provider_port import (
    AIChatCompletionResponse,
    AITokenAccounting,
)
from nexora.bootstrap import build_app_container, teardown_qml_engine, wire_qml_engine
from nexora.domain.enums.domain_enums import AIMode
from nexora.infrastructure.pdf import ocr_fallback
from nexora.infrastructure.pdf.ocr_fallback import (
    PyTesseractOcrAdapter,
    _silent_pytesseract_subprocess,
    _windows_no_window_subprocess_kwargs,
)
from nexora.infrastructure.updates.github_updater import ReleaseInfo, UpdateCheckResult
from nexora.updater import app as updater_app
from nexora.updater.app import InstallerBridge

DESKTOP_DIR = Path(__file__).resolve().parents[2]
PACKAGING_DIR = DESKTOP_DIR / "packaging"
QML_INSTALLER = (
    DESKTOP_DIR / "src" / "nexora" / "presentation" / "qml" / "components" / "NexoraInstallerWindow.qml"
)


def _ensure_qapp() -> QApplication:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    os.environ.setdefault("QT_QUICK_CONTROLS_STYLE", "Basic")
    app = QApplication.instance()
    if isinstance(app, QApplication):
        return app
    return QApplication([])


def _pump_until(predicate: Callable[[], bool], *, timeout_s: float = 5.0) -> bool:
    app = _ensure_qapp()
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        app.processEvents()
        if predicate():
            return True
        time.sleep(0.02)
    app.processEvents()
    return bool(predicate())


class _RecordingFakeAIService:
    """Servicio IA determinista que registra cada payload enviado por AssisGo."""

    def __init__(self) -> None:
        self.calls: list[list[dict[str, Any]]] = []
        self.mode = AIMode.CLOUD
        self.ai_enabled = True
        self.active_provider_label = "FakeCloud"
        self.active_model_name = "fake-gpt"
        self.is_eco_local_profile = False

    def needs_usage_notice(self) -> bool:
        return False

    def usage_notice_message(self) -> str:
        return ""

    def acknowledge_usage_notice(self) -> None:
        return None

    def get_effective_system_prompt(self) -> str:
        return "Eres NEXORA AssisGo."

    def chat_turn_step(
        self,
        *,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        max_tokens: int = 900,
        stream: bool = False,
        on_text_chunk: Callable[[str], None] | None = None,
        cancel_check: Callable[[], bool] | None = None,
    ) -> tuple[AIChatCompletionResponse, str, str]:
        _ = (tools, max_tokens, stream, cancel_check)
        # Ignorar llamadas auxiliares de generacion de titulo
        if messages and "Genera un título muy breve" in str(messages[0].get("content", "")):
            return (
                AIChatCompletionResponse(
                    content="Consulta con adjuntos",
                    usage=AITokenAccounting(10, 5),
                ),
                "fake",
                "fake-gpt",
            )
        self.calls.append(list(messages))
        reply = f"Respuesta turno #{len(self.calls)}"
        if on_text_chunk is not None:
            on_text_chunk(reply)
        return (
            AIChatCompletionResponse(
                content=reply,
                usage=AITokenAccounting(50, 20),
            ),
            "fake",
            "fake-gpt",
        )


# ===========================================================================
# OBS-01 — Velocidad progresiva de scroll en Release Notes
# ===========================================================================


def test_obs01_release_notes_scroll_is_progressive_and_covers_full_content(
    tmp_path: Path,
) -> None:
    """Verifica desplazamiento progresivo por paso de rueda y cobertura vertical completa."""
    app = _ensure_qapp()
    container = build_app_container(
        config_dir_override=tmp_path / "cfg",
        data_dir_override=tmp_path / "data",
    )
    engine = QQmlApplicationEngine()
    try:
        wire_qml_engine(engine, container)
        root = engine.rootObjects()[0]

        long_notes = "## NEXORA v1.4.4\n\n" + "\n".join(
            f"- Punto de mejora número {i}: corrección verificada con detalle extenso para scroll."
            for i in range(1, 55)
        )
        rel = ReleaseInfo(
            tag_name="desktop-v1.4.4",
            version="1.4.4",
            release_notes=long_notes,
            published_at="2026-12-28T16:00:00Z",
            installer_url="https://example.invalid/NEXORA-Setup.exe",
            checksums_url="https://example.invalid/SHA256SUMS.txt",
        )
        container.settings_vm.apply_startup_update_result(
            UpdateCheckResult(
                checked=True,
                update_available=True,
                current_version="1.4.3",
                latest_release=rel,
            )
        )
        app.processEvents()

        popup = root.findChild(QObject, "updateAvailablePopup")
        assert popup is not None
        popup.open()  # type: ignore[attr-defined]
        app.processEvents()

        flick = root.findChild(QObject, "releaseNotesFlickable")
        wheel = root.findChild(QObject, "releaseNotesWheelHandler")
        assert flick is not None, "Debe existir releaseNotesFlickable en Main.qml"
        assert wheel is not None, "Debe existir releaseNotesWheelHandler en Main.qml"

        content_h = float(flick.property("contentHeight"))
        view_h = float(flick.property("height"))
        assert content_h > view_h + 150.0, f"Release notes deben desbordar: {content_h} vs {view_h}"
        max_y = content_h - view_h

        step_px = float(flick.property("wheelStepPx"))
        assert 20.0 <= step_px <= 48.0, f"Paso de rueda fuera de rango suave: {step_px}"
        assert float(flick.property("contentY")) == 0.0

        # Un paso estandar de rueda hacia abajo (angleDeltaY = -120)
        flick.scrollByWheelDelta(-120, 0)  # type: ignore[attr-defined]
        app.processEvents()
        y_after_one = float(flick.property("contentY"))
        assert 20.0 <= y_after_one <= 48.0, f"Desplazamiento excesivo en 1 paso: {y_after_one}px"

        # Un paso hacia arriba debe regresar exactamente a 0 sin cruzar el limite superior
        flick.scrollByWheelDelta(120, 0)  # type: ignore[attr-defined]
        app.processEvents()
        assert float(flick.property("contentY")) == pytest.approx(0.0, abs=0.5)

        # Multiples pasos deben alcanzar el final completo del documento y detenerse en max_y
        for _ in range(120):
            flick.scrollByWheelDelta(-120, 0)  # type: ignore[attr-defined]
        app.processEvents()
        assert float(flick.property("contentY")) == pytest.approx(max_y, abs=1.0)
    finally:
        teardown_qml_engine(engine)
        container.shutdown()


# ===========================================================================
# OBS-02 — Preservacion integra de adjuntos al reenviar mensajes en AssisGo
# ===========================================================================


def test_obs02_resend_without_and_with_single_attachment_preserves_content_and_metadata(
    tmp_path: Path,
) -> None:
    """Valida criterios 1, 2, 4, 5 y 6 de OBS-02 (0 y 1 adjunto, contenido, nombre, tipo y copia gestionada)."""
    _ensure_qapp()
    container = build_app_container(
        config_dir_override=tmp_path / "cfg",
        data_dir_override=tmp_path / "data",
    )
    try:
        fake_ai = _RecordingFakeAIService()
        container.execute_assisgo_turn_uc._ai_service = fake_ai  # type: ignore[assignment]
        container.assisgo_vm._ai_service = fake_ai  # type: ignore[assignment]
        vm = container.assisgo_vm

        # 1) Reenvio correcto de mensaje SIN adjuntos
        vm.sendMessage("Resume mis pendientes de la semana")
        assert _pump_until(lambda: not vm.isStreaming and len(fake_ai.calls) >= 1)
        user_msgs = [m for m in vm.messages if m["rol"] == "user"]
        assert len(user_msgs) == 1
        assert user_msgs[0]["adjuntos"] == []
        mid_plain = int(user_msgs[0]["id"])

        vm.resendMessage(mid_plain, "Resume mis pendientes urgentes")
        assert _pump_until(lambda: not vm.isStreaming and len(fake_ai.calls) >= 2)
        user_msgs_after = [m for m in vm.messages if m["rol"] == "user"]
        assert len(user_msgs_after) == 1
        assert user_msgs_after[0]["texto_usuario"] == "Resume mis pendientes urgentes"
        assert user_msgs_after[0]["adjuntos"] == []

        # 2) Mensaje con 1 adjunto: adjuntar, enviar, borrar archivo externo original y reenviar
        vm.newConversation()
        ext_doc = tmp_path / "guia_calculo.txt"
        ext_doc.write_text("ENTREGA_FINAL_CALCULO_30_DIC: resolver problemas 1 al 5.", encoding="utf-8")

        vm.attachFile(str(ext_doc))
        assert _pump_until(lambda: not vm.busy and len(vm.attachedFiles) == 1)
        vm.sendMessage("Crea la actividad según esta guía")
        assert _pump_until(lambda: not vm.isStreaming and len(fake_ai.calls) >= 3)

        # Verificar persistencia real del adjunto y copia gestionada
        cid = vm.activeConversationId
        detail_1 = container.manage_assisgo_convs_uc.get_conversation_detail(cid)
        assert detail_1 is not None
        u_msg_1 = [m for m in detail_1.messages if m.rol.value == "user"][0]
        assert len(u_msg_1.adjuntos) == 1
        ref_1 = u_msg_1.adjuntos[0]
        assert ref_1.filename == "guia_calculo.txt"
        assert ref_1.kind == "document"
        assert ref_1.mime_type == "text/plain"
        assert ref_1.size_bytes == ext_doc.stat().st_size
        assert ref_1.sha256 == hashlib.sha256(ext_doc.read_bytes()).hexdigest()
        assert Path(ref_1.source_path).is_file()

        # Eliminar el archivo fuente original en tmp_path: la copia gestionada en NEXORA debe sostener el reenvio
        ext_doc.unlink()
        assert not ext_doc.exists()

        # Reenviar (incluso pasando el texto con prefijo visual como respaldo)
        vm.resendMessage(int(u_msg_1.id or -1), "Crea la actividad cambiando la fecha al 31 de diciembre")
        assert _pump_until(lambda: not vm.isStreaming and not vm.busy and len(fake_ai.calls) >= 4)

        # Verificar que el turno reenviado recibio el contenido REAL del archivo en el payload de IA
        resent_payload = fake_ai.calls[-1]
        joined_user_payload = "\n".join(
            str(m.get("content", "")) for m in resent_payload if m.get("role") == "user"
        )
        assert "ENTREGA_FINAL_CALCULO_30_DIC" in joined_user_payload
        assert "guia_calculo.txt" in joined_user_payload
        assert "31 de diciembre" in joined_user_payload

        # Verificar que el nuevo mensaje persistido conserva exactamente 1 referencia y sin prefijos duplicados
        detail_2 = container.manage_assisgo_convs_uc.get_conversation_detail(cid)
        assert detail_2 is not None
        u_msg_2 = [m for m in detail_2.messages if m.rol.value == "user"][0]
        assert len(u_msg_2.adjuntos) == 1
        assert u_msg_2.adjuntos[0].filename == "guia_calculo.txt"
        assert u_msg_2.adjuntos[0].sha256 == ref_1.sha256
        assert u_msg_2.contenido.count("📎 guia_calculo.txt") == 1
    finally:
        container.shutdown()


def test_obs02_resend_multiple_attachments_deduplication_and_composer_isolation(
    tmp_path: Path,
) -> None:
    """Valida criterios 3, 9 y 10: multiples adjuntos, 0 duplicaciones, reenvio repetido e independencia."""
    _ensure_qapp()
    container = build_app_container(
        config_dir_override=tmp_path / "cfg",
        data_dir_override=tmp_path / "data",
    )
    try:
        fake_ai = _RecordingFakeAIService()
        container.execute_assisgo_turn_uc._ai_service = fake_ai  # type: ignore[assignment]
        container.assisgo_vm._ai_service = fake_ai  # type: ignore[assignment]
        vm = container.assisgo_vm

        doc_a = tmp_path / "rubrica.md"
        doc_a.write_text("# Rubrica\nCONTENIDO_ALPHA_111", encoding="utf-8")
        doc_b = tmp_path / "clase_audio.srt"
        doc_b.write_text("1\n00:00:01,000 --> 00:00:04,000\nCONTENIDO_BETA_222\n", encoding="utf-8")
        doc_composer = tmp_path / "borrador_nuevo.txt"
        doc_composer.write_text("CONTENIDO_COMPOSITOR_333", encoding="utf-8")

        # Adjuntar 2 archivos + intento duplicado del primero -> solo deben quedar 2
        vm.attachFiles([str(doc_a), str(doc_b), str(doc_a)])
        assert _pump_until(lambda: not vm.busy and len(vm.attachedFiles) == 2)
        assert [a["filename"] for a in vm.attachedFiles] == ["rubrica.md", "clase_audio.srt"]

        vm.sendMessage("Analiza ambos archivos")
        assert _pump_until(lambda: not vm.isStreaming and len(fake_ai.calls) >= 1)

        # Dejar un archivo distinto en el compositor para probar que el reenvio NO lo mezcla ni lo pierde
        vm.attachFile(str(doc_composer))
        assert _pump_until(lambda: not vm.busy and len(vm.attachedFiles) == 1)

        # Reenviar 2 veces consecutivas
        for idx in range(2):
            u_msgs = [m for m in vm.messages if m["rol"] == "user"]
            assert len(u_msgs) == 1
            assert len(u_msgs[0]["adjuntos"]) == 2
            expected_calls = len(fake_ai.calls) + 1
            vm.resendMessage(int(u_msgs[0]["id"]), f"Analiza ambos archivos intento {idx + 1}")
            assert _pump_until(
                lambda target=expected_calls: not vm.isStreaming and not vm.busy and len(fake_ai.calls) >= target
            )
            payload_text = "\n".join(str(m.get("content", "")) for m in fake_ai.calls[-1])
            assert "CONTENIDO_ALPHA_111" in payload_text
            assert "CONTENIDO_BETA_222" in payload_text
            assert "CONTENIDO_COMPOSITOR_333" not in payload_text

        # Verificar 0 duplicaciones en disco gestionado y que el compositor sigue intacto
        managed_files = list((container.paths.attachments_dir / "assisgo").glob("*"))
        assert len(managed_files) == 3  # rubrica.md, clase_audio.srt, borrador_nuevo.txt (sin duplicados)
        assert [a["filename"] for a in vm.attachedFiles] == ["borrador_nuevo.txt"]
    finally:
        container.shutdown()


def test_obs02_resend_missing_and_inaccessible_attachments_handled_safely(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Valida criterios 7 y 8: archivo inexistente o inaccesible informa error y preserva el hilo original."""
    _ensure_qapp()
    container = build_app_container(
        config_dir_override=tmp_path / "cfg",
        data_dir_override=tmp_path / "data",
    )
    try:
        fake_ai = _RecordingFakeAIService()
        container.execute_assisgo_turn_uc._ai_service = fake_ai  # type: ignore[assignment]
        container.assisgo_vm._ai_service = fake_ai  # type: ignore[assignment]
        vm = container.assisgo_vm

        toasts: list[tuple[str, str]] = []
        container.notifier.register_listener(lambda t, m, _lvl: toasts.append((t, m)))

        src = tmp_path / "documento_critico.txt"
        src.write_text("TEXTO_IMPORTANTE_OBS02", encoding="utf-8")
        vm.attachFile(str(src))
        assert _pump_until(lambda: not vm.busy and len(vm.attachedFiles) == 1)
        vm.sendMessage("Guarda este análisis")
        assert _pump_until(lambda: not vm.isStreaming and len(fake_ai.calls) == 1)

        cid = vm.activeConversationId
        detail = container.manage_assisgo_convs_uc.get_conversation_detail(cid)
        assert detail is not None
        orig_u_msg = [m for m in detail.messages if m.rol.value == "user"][0]
        managed_path = Path(orig_u_msg.adjuntos[0].source_path)
        assert managed_path.is_file()

        # Caso A: archivo inaccesible (PermissionError al abrir)
        orig_open = Path.open

        def _deny_managed(self: Path, *args: Any, **kwargs: Any) -> Any:
            if self.resolve() == managed_path.resolve():
                raise PermissionError("Acceso denegado al archivo")
            return orig_open(self, *args, **kwargs)

        monkeypatch.setattr(Path, "open", _deny_managed)
        prep_inacc = container.manage_assisgo_convs_uc.prepare_resend_message(
            cid, int(orig_u_msg.id or -1), "Reintentar"
        )
        assert prep_inacc.ok is False
        assert prep_inacc.inaccessible_files == ("documento_critico.txt",)

        toasts.clear()
        vm.resendMessage(int(orig_u_msg.id or -1), "Reintentar")
        assert _pump_until(lambda: not vm.busy and len(toasts) >= 1)
        assert any("Inaccesibles: documento_critico.txt" in msg for _t, msg in toasts)
        # El hilo original NO debe haberse truncado ni enviado a IA
        assert len(fake_ai.calls) == 1
        assert container.manage_assisgo_convs_uc.get_message(cid, int(orig_u_msg.id or -1)) is not None

        # Caso B: archivo inexistente (eliminado fisicamente)
        monkeypatch.undo()
        managed_path.unlink()
        prep_miss = container.manage_assisgo_convs_uc.prepare_resend_message(
            cid, int(orig_u_msg.id or -1), "Reintentar"
        )
        assert prep_miss.ok is False
        assert prep_miss.missing_files == ("documento_critico.txt",)

        toasts.clear()
        vm.resendMessage(int(orig_u_msg.id or -1), "Reintentar")
        assert _pump_until(lambda: not vm.busy and len(toasts) >= 1)
        assert any("No encontrados: documento_critico.txt" in msg for _t, msg in toasts)
        assert len(fake_ai.calls) == 1
        assert container.manage_assisgo_convs_uc.get_message(cid, int(orig_u_msg.id or -1)) is not None
    finally:
        container.shutdown()


# ===========================================================================
# OBS-03 — Ejecucion OCR sin ventana CMD visible en Windows
# ===========================================================================


def test_obs03_ocr_subprocesses_hide_console_and_preserve_portable_offline_ocr(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verifica CREATE_NO_WINDOW + SW_HIDE en --list-langs y pytesseract, mas OCR portable offline."""
    if sys.platform == "win32":
        kw = _windows_no_window_subprocess_kwargs()
        assert kw["creationflags"] == subprocess.CREATE_NO_WINDOW
        assert kw["startupinfo"].wShowWindow == 0
        assert bool(kw["startupinfo"].dwFlags & subprocess.STARTF_USESHOWWINDOW)

    # 1) Verificar que get_available_languages pasa CREATE_NO_WINDOW y SW_HIDE
    portable_exe = PACKAGING_DIR / "tesseract" / "tesseract.exe"
    portable_tessdata = PACKAGING_DIR / "tesseract" / "tessdata"
    assert portable_exe.is_file()

    seen_run_kwargs: list[dict[str, Any]] = []
    real_run = subprocess.run

    def _spied_run(cmd: Any, *args: Any, **kwargs: Any) -> Any:
        seen_run_kwargs.append(dict(kwargs))
        return real_run(cmd, *args, **kwargs)

    monkeypatch.setattr(ocr_fallback.subprocess, "run", _spied_run)
    adapter = PyTesseractOcrAdapter(
        tesseract_cmd=portable_exe,
        tessdata_dir=portable_tessdata,
        preferred_languages=("spa", "eng"),
    )
    langs = adapter.get_available_languages()
    assert "spa" in langs and "eng" in langs
    assert seen_run_kwargs
    if sys.platform == "win32":
        assert seen_run_kwargs[-1]["creationflags"] == subprocess.CREATE_NO_WINDOW
        assert seen_run_kwargs[-1]["startupinfo"].wShowWindow == 0

    # 2) Verificar que _silent_pytesseract_subprocess inyecta CREATE_NO_WINDOW y restaura al salir
    import pytesseract

    orig_fn = pytesseract.pytesseract.subprocess_args
    with _silent_pytesseract_subprocess(pytesseract):
        patched_kwargs = pytesseract.pytesseract.subprocess_args()
        if sys.platform == "win32":
            assert bool(patched_kwargs["creationflags"] & subprocess.CREATE_NO_WINDOW)
            assert patched_kwargs["startupinfo"] is not None
            assert patched_kwargs["startupinfo"].wShowWindow == 0
    assert pytesseract.pytesseract.subprocess_args is orig_fn

    # 3) OCR real offline sin PATH del sistema (bundle portable)
    monkeypatch.undo()
    monkeypatch.setenv("PATH", "")
    img_path = tmp_path / "obs03_silent_ocr.png"
    img = Image.new("RGB", (900, 220), color="white")
    draw = ImageDraw.Draw(img)
    font_path = DESKTOP_DIR / "src" / "nexora" / "resources" / "fonts" / "Inter-Regular.ttf"
    font = ImageFont.truetype(str(font_path), 44) if font_path.is_file() else ImageFont.load_default()
    draw.text((40, 75), "NEXORA V144 SILENT OCR", fill="black", font=font)
    img.save(img_path)

    extracted = adapter.extract_image_text(img_path).upper()
    assert "NEXORA" in extracted and "OCR" in extracted


# ===========================================================================
# OBS-04 — Estado del boton en la transicion al instalador
# ===========================================================================


def test_obs04_update_button_transitions_to_preparing_installer_blocks_duplicates_and_handles_errors(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Valida transicion visual, bloqueo de duplicados y gestion de fallos al lanzar el instalador."""
    app = _ensure_qapp()
    container = build_app_container(
        config_dir_override=tmp_path / "cfg",
        data_dir_override=tmp_path / "data",
    )
    engine = QQmlApplicationEngine()
    try:
        wire_qml_engine(engine, container)
        root = engine.rootObjects()[0]
        svm = container.settings_vm

        installer_bytes = b"MZ-NEXORA-SETUP-144-BINARY"
        good_sha = hashlib.sha256(installer_bytes).hexdigest()
        rel = ReleaseInfo(
            tag_name="desktop-v1.4.4",
            version="1.4.4",
            release_notes="## v1.4.4\n- Transición limpia",
            published_at="2026-12-28T16:00:00Z",
            installer_url="https://example.invalid/NEXORA-Setup.exe",
            checksums_url="https://example.invalid/SHA256SUMS.txt",
        )
        svm.apply_startup_update_result(
            UpdateCheckResult(checked=True, update_available=True, current_version="1.4.3", latest_release=rel)
        )
        app.processEvents()

        action_btn = root.findChild(QObject, "updateActionButton")
        skip_btn = root.findChild(QObject, "updateSkipButton")
        later_btn = root.findChild(QObject, "updateLaterButton")
        assert action_btn is not None and skip_btn is not None and later_btn is not None
        assert str(action_btn.property("text")) == "Actualizar ahora"
        assert bool(action_btn.property("enabled")) is True

        class _RunningProc:
            def __init__(self) -> None:
                self.rc: int | None = None

            def poll(self) -> int | None:
                return self.rc

        fake_proc = _RunningProc()
        spawned: list[list[str]] = []
        monkeypatch.setattr(
            "nexora.presentation.viewmodels.settings_vm.subprocess.Popen",
            lambda cmd, **_kw: (spawned.append(list(cmd)), fake_proc)[1],
        )

        with respx.mock(assert_all_called=True) as router:
            router.get("https://example.invalid/SHA256SUMS.txt").mock(
                return_value=httpx.Response(200, text=f"{good_sha}  NEXORA-Setup.exe\n")
            )
            router.get("https://example.invalid/NEXORA-Setup.exe").mock(
                return_value=httpx.Response(
                    200,
                    content=installer_bytes,
                    headers={"content-length": str(len(installer_bytes))},
                )
            )
            svm.downloadAndLaunchUpdater()
            assert _pump_until(lambda: svm.preparingInstaller, timeout_s=5.0)

        # 1) Al finalizar descarga NO vuelve a «Actualizar ahora»: muestra «Iniciando instalador...» deshabilitado
        assert svm.downloadingUpdate is False
        assert svm.preparingInstaller is True
        assert svm.updateBusy is True
        assert str(action_btn.property("text")) == "Iniciando instalador..."
        assert bool(action_btn.property("enabled")) is False
        assert bool(skip_btn.property("enabled")) is False
        assert bool(later_btn.property("enabled")) is False
        assert len(spawned) == 1

        # 2) Llamadas duplicadas durante la transicion se ignoran completamente
        svm.downloadAndLaunchUpdater()
        svm.checkForUpdatesNow()
        assert svm.runPeriodicUpdateCheckIfDue() is False
        assert len(spawned) == 1

        # 3) Si el proceso del instalador termina con codigo != 0, informa error y re-habilita el boton
        toasts: list[tuple[str, str]] = []
        container.notifier.register_listener(lambda t, m, _lvl: toasts.append((t, m)))
        fake_proc.rc = 7
        svm._poll_spawned_updater()
        app.processEvents()
        assert svm.preparingInstaller is False
        assert svm.updateBusy is False
        assert str(action_btn.property("text")) == "Actualizar ahora"
        assert bool(action_btn.property("enabled")) is True
        assert any("código 7" in msg for _t, msg in toasts)

        # 4) Fallo directo al lanzar el actualizador (OSError) informa error y libera el boton
        toasts.clear()

        def _fail_popen(*_a: Any, **_k: Any) -> Any:
            raise OSError("Permiso denegado al ejecutar instalador")

        monkeypatch.setattr("nexora.presentation.viewmodels.settings_vm.subprocess.Popen", _fail_popen)
        with respx.mock(assert_all_called=True) as router:
            router.get("https://example.invalid/SHA256SUMS.txt").mock(
                return_value=httpx.Response(200, text=f"{good_sha}  NEXORA-Setup.exe\n")
            )
            router.get("https://example.invalid/NEXORA-Setup.exe").mock(
                return_value=httpx.Response(200, content=installer_bytes)
            )
            svm.downloadAndLaunchUpdater()
            assert _pump_until(lambda: not svm.updateBusy and len(toasts) >= 1, timeout_s=5.0)
        assert svm.preparingInstaller is False
        assert str(action_btn.property("text")) == "Actualizar ahora"
        assert bool(action_btn.property("enabled")) is True
        assert any("Permiso denegado" in msg for _t, msg in toasts)
    finally:
        teardown_qml_engine(engine)
        container.shutdown()


# ===========================================================================
# OBS-05 — Control del cierre del Updater y reinicio unico de NEXORA
# ===========================================================================


def test_obs05_updater_stays_open_and_relaunches_once_on_close_or_x_never_on_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Valida que el actualizador no se cierra solo, reinicia 1 sola vez con Cerrar o X, y 0 veces ante error."""
    app = _ensure_qapp()
    payload = tmp_path / "NEXORA-Payload.exe"
    payload.write_bytes(b"MZ-PAYLOAD-144")
    install_dir = tmp_path / "Programs" / "NEXORA"
    install_dir.mkdir(parents=True)
    (install_dir / "NEXORA.exe").write_bytes(b"MZ-NEXORA")

    # Caso A: Exito + boton «Cerrar» -> permanece abierto hasta pulsar Cerrar, reinicia exactamente 1 vez
    launched_a: list[list[str]] = []
    bridge_a = InstallerBridge(
        mode="update",
        target_version="1.4.4",
        installer_path=payload,
        expected_sha256="",
        is_dark=True,
        install_dir=install_dir,
    )
    monkeypatch.setattr(bridge_a, "_is_nexora_running", lambda: False)
    monkeypatch.setattr(bridge_a, "_run_payload_with_progress", lambda *_a, **_k: 0)
    monkeypatch.setattr(
        updater_app.subprocess,
        "Popen",
        lambda cmd, **_kw: launched_a.append(list(cmd)),
    )

    eng = QQmlApplicationEngine()
    try:
        eng.rootContext().setContextProperty("installerBridge", bridge_a)
        eng.load(str(QML_INSTALLER))
        assert eng.rootObjects()
        root = eng.rootObjects()[0]
        close_btn = root.findChild(QObject, "installerCloseButton")
        assert close_btn is not None

        bridge_a.startInstallOrUpdate()
        assert _pump_until(lambda: bridge_a.done, timeout_s=5.0)
        # Esperar brevemente bombeando eventos: no debe cerrarse solo ni reiniciar NEXORA todavia
        for _ in range(10):
            app.processEvents()
            time.sleep(0.02)
        assert bridge_a.done is True
        assert bool(close_btn.property("visible")) is True
        assert launched_a == [], "No debe reiniciar NEXORA automaticamente mientras la ventana sigue abierta"

        # Pulsar «Cerrar» y simular evento concurrente de la X -> exactamente 1 reinicio
        monkeypatch.setattr(updater_app.QCoreApplication, "instance", staticmethod(lambda: None))
        bridge_a.closeApp()
        bridge_a.onWindowClosing()
        bridge_a.finalize_close_and_relaunch()
        assert len(launched_a) == 1
        assert launched_a[0][0] == str(install_dir / "NEXORA.exe")
    finally:
        monkeypatch.undo()
        teardown_qml_engine(eng)

    # Caso B: Cierre mediante el boton X de Windows -> mismo flujo, 1 solo reinicio
    monkeypatch.undo()
    launched_b: list[list[str]] = []
    bridge_b = InstallerBridge(
        mode="update",
        target_version="1.4.4",
        installer_path=payload,
        expected_sha256="",
        is_dark=False,
        install_dir=install_dir,
    )
    monkeypatch.setattr(bridge_b, "_is_nexora_running", lambda: False)
    monkeypatch.setattr(bridge_b, "_run_payload_with_progress", lambda *_a, **_k: 0)
    monkeypatch.setattr(
        updater_app.subprocess,
        "Popen",
        lambda cmd, **_kw: launched_b.append(list(cmd)),
    )
    monkeypatch.setattr(updater_app.QCoreApplication, "instance", staticmethod(lambda: None))
    bridge_b._execute_install_or_update()
    app.processEvents()
    assert bridge_b.done is True and launched_b == []

    bridge_b.onWindowClosing()
    bridge_b.closeApp()
    assert len(launched_b) == 1
    assert launched_b[0][0] == str(install_dir / "NEXORA.exe")

    # Caso C: En flujo administrado por main(), closeApp/onWindowClosing difieren el reinicio hasta finalize_close_and_relaunch
    launched_c: list[list[str]] = []
    bridge_c = InstallerBridge(
        mode="update",
        target_version="1.4.4",
        installer_path=payload,
        expected_sha256="",
        is_dark=True,
        install_dir=install_dir,
    )
    bridge_c._managed_by_main = True
    monkeypatch.setattr(bridge_c, "_is_nexora_running", lambda: False)
    monkeypatch.setattr(bridge_c, "_run_payload_with_progress", lambda *_a, **_k: 0)
    monkeypatch.setattr(
        updater_app.subprocess,
        "Popen",
        lambda cmd, **_kw: launched_c.append(list(cmd)),
    )
    bridge_c._execute_install_or_update()
    app.processEvents()
    bridge_c.closeApp()
    assert launched_c == [], "En main(), NEXORA debe iniciar solo despues de cerrar la ventana/engine"
    bridge_c.finalize_close_and_relaunch()
    bridge_c.finalize_close_and_relaunch()
    assert len(launched_c) == 1

    # Caso D: Actualizacion fallida -> ni «Cerrar» ni la X deben reiniciar NEXORA
    launched_err: list[list[str]] = []
    bridge_err = InstallerBridge(
        mode="update",
        target_version="1.4.4",
        installer_path=payload,
        expected_sha256="",
        is_dark=True,
        install_dir=install_dir,
    )
    monkeypatch.setattr(bridge_err, "_is_nexora_running", lambda: False)
    monkeypatch.setattr(bridge_err, "_run_payload_with_progress", lambda *_a, **_k: 2)
    monkeypatch.setattr(
        updater_app.subprocess,
        "Popen",
        lambda cmd, **_kw: launched_err.append(list(cmd)),
    )
    bridge_err._execute_install_or_update()
    app.processEvents()
    assert bridge_err.done is False
    assert "código 2" in bridge_err.errorText
    bridge_err.closeApp()
    bridge_err.onWindowClosing()
    bridge_err.finalize_close_and_relaunch()
    assert launched_err == [], "Un fallo de actualizacion jamas debe reiniciar NEXORA como si hubiera sido exitosa"


# ===========================================================================
# Coherencia integral de versionado v1.4.4
# ===========================================================================


def test_v144_version_coherence_across_code_packaging_and_metadata(tmp_path: Path) -> None:
    """Verifica que todas las fuentes de version reportan la version vigente sin contradicciones."""
    _ensure_qapp()
    expected = nexora.__version__
    assert expected == "1.4.6"
    assert importlib.metadata.version("nexora") == expected

    pyproject_txt = (DESKTOP_DIR / "pyproject.toml").read_text(encoding="utf-8")
    assert f'version = "{expected}"' in pyproject_txt

    iss_txt = (PACKAGING_DIR / "NEXORA_Setup.iss").read_text(encoding="utf-8")
    assert f'#define MyAppVersion "{expected}"' in iss_txt
    assert "VersionInfoVersion={#MyAppVersion}.0" in iss_txt

    ps1_txt = (PACKAGING_DIR / "build_windows.ps1").read_text(encoding="utf-8")
    assert f'[string]$Version = "{expected}"' in ps1_txt

    # Comprobar que TasksShellPage.qml ya no tiene versiones fijas y que los ViewModels reportan la version vigente
    tasks_qml = (
        DESKTOP_DIR / "src" / "nexora" / "presentation" / "qml" / "pages" / "tasks" / "TasksShellPage.qml"
    ).read_text(encoding="utf-8")
    assert not re.search(r'"v1\.4\.\d+"', tasks_qml)

    container = build_app_container(
        config_dir_override=tmp_path / "cfg",
        data_dir_override=tmp_path / "data",
    )
    try:
        assert container.shell_vm.appVersion == expected
        assert container.settings_vm.appVersion == expected
    finally:
        container.shutdown()
