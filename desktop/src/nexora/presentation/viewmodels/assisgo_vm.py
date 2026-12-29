"""ViewModel MVVM transversal para NEXORA AssisGo (Fase 7)."""

from __future__ import annotations

import logging
import tempfile
import threading
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from PySide6.QtCore import Property, QObject, QUrl, Signal, Slot
from PySide6.QtGui import QGuiApplication

from nexora.application.dto.assisgo_dto import (
    AssisGoTurnResult,
    ConfirmAssisGoOperationCommand,
    ConfirmAssisGoOperationResult,
    SendAssisGoMessageCommand,
)
from nexora.application.ports.ai_provider_port import AssisGoAIServicePort
from nexora.application.use_cases.assisgo.confirm_assistant_op import (
    ConfirmAssistantOpUseCase,
)
from nexora.application.use_cases.assisgo.execute_assisgo_turn import (
    ExecuteAssisGoTurnUseCase,
)
from nexora.application.use_cases.assisgo.manage_conversations import (
    ManageAssisGoConversationsUseCase,
    ResendPreparationResult,
    strip_attachment_header,
)
from nexora.domain.entities.assisgo import (
    AssisGoAttachmentContext,
    AssisGoContextRef,
    Conversacion,
    MensajeConversacion,
    OperacionAsistente,
)
from nexora.domain.enums.domain_enums import (
    AssisGoToolPermission,
    NotificationLevel,
)
from nexora.domain.exceptions.errors import NexoraError
from nexora.infrastructure.configuration.schema import NexoraConfig
from nexora.infrastructure.configuration.snapshots import build_daily_load_settings_snapshot
from nexora.infrastructure.notifications.in_app_notifier import InAppNotifier
from nexora.presentation.navigation.router import AppRouter
from nexora.presentation.viewmodels.app_shell_vm import AppShellViewModel
from nexora.presentation.viewmodels.base_viewmodel import BaseViewModel, WorkerPool
from nexora.presentation.viewmodels.tasks_vm import build_margin_policy_table

logger = logging.getLogger("nexora.presentation.assisgo_vm")


def _format_local_dt(dt: datetime, tz_name: str, fmt: str = "%d/%m/%Y %H:%M") -> str:
    aware = dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC)
    try:
        local_dt = aware.astimezone(ZoneInfo(tz_name))
    except (ZoneInfoNotFoundError, KeyError, ValueError):
        local_dt = aware.astimezone()
    return local_dt.strftime(fmt)


def _conv_to_dict(c: Conversacion, tz_name: str = "America/Bogota") -> dict[str, Any]:
    return {
        "id": int(c.id or -1),
        "titulo": c.titulo,
        "contexto_modulo": c.contexto_modulo,
        "tokens_acumulados": int(c.tokens_acumulados),
        "updated_at": _format_local_dt(c.updated_at, tz_name, "%d/%m/%Y %H:%M"),
    }


def _msg_to_dict(m: MensajeConversacion, tz_name: str = "America/Bogota") -> dict[str, Any]:
    return {
        "id": int(m.id or -1),
        "rol": m.rol.value,
        "contenido": m.contenido,
        "texto_usuario": strip_attachment_header(m.contenido, m.adjuntos),
        "adjuntos": [
            {"filename": a.filename, "kind": a.kind, "mime_type": a.mime_type}
            for a in m.adjuntos
        ],
        "tokens_total": int(m.tokens_in + m.tokens_out),
        "proveedor": m.proveedor,
        "modelo": m.modelo,
        "hora": _format_local_dt(m.created_at, tz_name, "%d/%m/%Y %H:%M"),
    }


def _op_to_dict(op: OperacionAsistente) -> dict[str, Any]:
    preview = dict(op.preview)
    before_items = [
        {"key": str(k), "value": str(v)}
        for k, v in (preview.get("before") or {}).items()
    ]
    after_items = [
        {"key": str(k), "value": str(v)}
        for k, v in (preview.get("after") or {}).items()
    ]
    return {
        "id": int(op.id or -1),
        "mensaje_id": int(op.mensaje_id or -1),
        "tool_name": op.tool_name,
        "estado": op.estado.value,
        "title": str(preview.get("title") or op.tool_name),
        "summary": str(preview.get("summary") or ""),
        "before_items": before_items,
        "after_items": after_items,
        "danger": bool(preview.get("danger", False)),
        "result_summary": str(
            op.resultado.get("summary")
            or op.resultado.get("stale_reason")
            or op.resultado.get("error")
            or ""
        ),
    }


def _build_margin_table(cfg: NexoraConfig) -> Any:
    return build_margin_policy_table(cfg)


class AssisGoViewModel(BaseViewModel):
    """Gestiona conversaciones, streaming SSE, tarjetas de confirmacion y context_ref de AssisGo."""

    aiStateChanged = Signal()
    conversationsChanged = Signal()
    messagesChanged = Signal()
    operationsChanged = Signal()
    streamingChanged = Signal()
    contextRefChanged = Signal()
    attachmentsChanged = Signal()
    latestReminderChanged = Signal()
    usageNoticeRequired = Signal(str)
    _streamChunkBridge = Signal(str)

    def __init__(
        self,
        *,
        execute_turn_uc: ExecuteAssisGoTurnUseCase,
        confirm_op_uc: ConfirmAssistantOpUseCase,
        manage_convs_uc: ManageAssisGoConversationsUseCase,
        ai_service: AssisGoAIServicePort,
        config_getter: Callable[[], NexoraConfig],
        router: AppRouter,
        shell_vm: AppShellViewModel,
        notifier: InAppNotifier,
        worker_pool: WorkerPool,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(worker_pool=worker_pool, parent=parent)
        self._execute_turn_uc = execute_turn_uc
        self._confirm_op_uc = confirm_op_uc
        self._manage_convs_uc = manage_convs_uc
        self._ai_service = ai_service
        self._config_getter = config_getter
        self._router = router
        self._shell_vm = shell_vm
        self._notifier = notifier

        self._conversations: list[dict[str, Any]] = []
        self._active_conversation_id: int = -1
        self._active_conversation_title: str = "Nueva conversación"
        self._messages: list[dict[str, Any]] = []
        self._write_operations: list[dict[str, Any]] = []

        self._is_streaming: bool = False
        self._streaming_text: str = ""
        self._cancel_event = threading.Event()
        self._pending_prompt_after_notice: str = ""
        self._pending_title_user_prompt: str = ""
        self._is_first_turn_for_title: bool = False

        self._active_context_ref: AssisGoContextRef | None = None
        self._latest_reminder: dict[str, Any] = {}
        self._attachments: list[AssisGoAttachmentContext] = []

        self._streamChunkBridge.connect(self._append_stream_chunk)
        self._router.currentModuleChanged.connect(self.aiStateChanged.emit)

        self.refreshAll()

    # --- Propiedades de estado IA ---

    @Property(bool, notify=aiStateChanged)
    def aiEnabled(self) -> bool:
        return bool(self._ai_service.ai_enabled)

    @Property(str, notify=aiStateChanged)
    def aiMode(self) -> str:
        return str(self._ai_service.mode.value)

    @Property(str, notify=aiStateChanged)
    def activeProviderLabel(self) -> str:
        return str(self._ai_service.active_provider_label)

    @Property(str, notify=aiStateChanged)
    def activeModelName(self) -> str:
        return str(self._ai_service.active_model_name)

    @Property(bool, notify=aiStateChanged)
    def needsUsageNotice(self) -> bool:
        return bool(self._ai_service.needs_usage_notice())

    @Property(str, notify=aiStateChanged)
    def usageNoticeMessage(self) -> str:
        return str(self._ai_service.usage_notice_message())

    @Property(list, notify=aiStateChanged)
    def quickSuggestions(self) -> list[str]:
        mod = self._router.currentModule
        if mod == "tasks":
            return [
                "¿Qué actividades tengo pendientes esta semana?",
                "¿Cuál es mi próxima entrega más urgente?",
                "Prepárame una actividad de taller para el viernes",
            ]
        if mod == "planner":
            return [
                "Resume mi horario de clases de esta semana",
                "¿Qué huecos libres tengo mañana para estudiar?",
                "¿Cómo está mi carga diaria hoy y mañana?",
            ]
        if mod == "sync":
            return [
                "¿Cómo está el estado de mis calendarios sincronizados?",
                "Sincroniza mis suscripciones externas",
                "Busca mis eventos de los próximos 5 días",
            ]
        return [
            "¿Qué tengo pendiente hoy y esta semana?",
            "¿Qué huecos libres tengo mañana?",
            "Explícame mis recomendaciones activas",
        ]

    # --- Propiedades de conversacion, mensajes, operaciones y streaming ---

    @Property(list, notify=conversationsChanged)
    def conversations(self) -> list[dict[str, Any]]:
        return list(self._conversations)

    @Property(int, notify=conversationsChanged)
    def activeConversationId(self) -> int:
        return int(self._active_conversation_id)

    @Property(str, notify=conversationsChanged)
    def activeConversationTitle(self) -> str:
        return self._active_conversation_title

    @Property(str, notify=conversationsChanged)
    def defaultShareBaseName(self) -> str:
        raw = self._active_conversation_title or "Conversacion"
        safe = "".join(ch if ch.isalnum() or ch in (" ", "-", "_") else " " for ch in raw)
        compact = " ".join(safe.split())[:50] or "Conversacion"
        return f"Chat NEXORA - {compact}"

    @Property(list, notify=messagesChanged)
    def messages(self) -> list[dict[str, Any]]:
        return list(self._messages)

    @Property(list, notify=operationsChanged)
    def writeOperations(self) -> list[dict[str, Any]]:
        return list(self._write_operations)

    @Property(int, notify=operationsChanged)
    def pendingConfirmationCount(self) -> int:
        return sum(1 for op in self._write_operations if op.get("estado") == "pending_confirmation")

    @Property(bool, notify=streamingChanged)
    def isStreaming(self) -> bool:
        return self._is_streaming

    @Property(str, notify=streamingChanged)
    def streamingText(self) -> str:
        return self._streaming_text

    # --- Contexto implicito de recordatorios y adjuntos ---

    @Property(bool, notify=contextRefChanged)
    def hasContextRef(self) -> bool:
        return self._active_context_ref is not None

    @Property(str, notify=contextRefChanged)
    def contextRefLabel(self) -> str:
        if self._active_context_ref is None:
            return ""
        extra = (
            f" · {self._active_context_ref.horario_o_entrega}"
            if self._active_context_ref.horario_o_entrega
            else ""
        )
        return f"{self._active_context_ref.titulo}{extra}"

    @Property(bool, notify=latestReminderChanged)
    def hasLatestReminder(self) -> bool:
        return bool(self._latest_reminder)

    @Property(str, notify=latestReminderChanged)
    def latestReminderTitle(self) -> str:
        return str(self._latest_reminder.get("titulo") or "")

    @Property(list, notify=attachmentsChanged)
    def attachedFiles(self) -> list[dict[str, str]]:
        return [{"filename": a.filename, "kind": a.kind} for a in self._attachments]

    # --- Acciones y Slots ---

    @Slot()
    def refreshAiState(self) -> None:
        self.aiStateChanged.emit()

    @Slot()
    def refreshAll(self) -> None:
        tz_name = self._config_getter().locale.timezone
        convs = self._manage_convs_uc.list_conversations(limit=30)
        self._conversations = [_conv_to_dict(c, tz_name) for c in convs]
        if self._active_conversation_id > 0:
            exists = any(c["id"] == self._active_conversation_id for c in self._conversations)
            if not exists:
                self._active_conversation_id = -1
        if self._active_conversation_id <= 0 and self._conversations:
            self._active_conversation_id = int(self._conversations[0]["id"])
        self._load_active_conversation()
        self.conversationsChanged.emit()
        self.aiStateChanged.emit()

    def _load_active_conversation(self) -> None:
        if self._active_conversation_id <= 0:
            self._active_conversation_title = "Nueva conversación"
            self._messages = []
            self._write_operations = []
            self.messagesChanged.emit()
            self.operationsChanged.emit()
            return
        detail = self._manage_convs_uc.get_conversation_detail(self._active_conversation_id)
        if detail is None:
            self._active_conversation_id = -1
            self._active_conversation_title = "Nueva conversación"
            self._messages = []
            self._write_operations = []
        else:
            tz_name = self._config_getter().locale.timezone
            self._active_conversation_title = detail.conversation.titulo
            self._messages = [_msg_to_dict(m, tz_name) for m in detail.messages]
            self._write_operations = [
                _op_to_dict(op)
                for op in detail.operations
                if op.tipo_permiso == AssisGoToolPermission.WRITE
            ]
        self.messagesChanged.emit()
        self.operationsChanged.emit()

    @Slot()
    def newConversation(self) -> None:
        self._active_conversation_id = -1
        self._active_conversation_title = "Nueva conversación"
        self._messages = []
        self._write_operations = []
        self._streaming_text = ""
        self.conversationsChanged.emit()
        self.messagesChanged.emit()
        self.operationsChanged.emit()
        self.streamingChanged.emit()

    @Slot(int)
    def selectConversation(self, conversation_id: int) -> None:
        self._active_conversation_id = int(conversation_id)
        self._load_active_conversation()
        self.conversationsChanged.emit()

    @Slot(int)
    def deleteConversation(self, conversation_id: int) -> None:
        cid = int(conversation_id)
        if cid <= 0:
            return
        self._manage_convs_uc.delete_conversation(cid)
        if self._active_conversation_id == cid:
            self._active_conversation_id = -1
        self.refreshAll()

    @Slot()
    def openAiSettings(self) -> None:
        self._router.setSubTab("settings", 3)
        self._router.navigate("settings")

    @Slot()
    def acknowledgeUsageNoticeAndSendPending(self) -> None:
        self._ai_service.acknowledge_usage_notice()
        self.aiStateChanged.emit()
        pending = self._pending_prompt_after_notice
        self._pending_prompt_after_notice = ""
        if pending:
            self.sendMessage(pending)

    @Slot(str, int, str, str)
    def attachContextRef(
        self,
        entity_type: str,
        entity_id: int,
        title: str,
        schedule_or_due: str = "",
    ) -> None:
        try:
            self._active_context_ref = AssisGoContextRef(
                entidad_tipo=entity_type,
                entidad_id=int(entity_id),
                titulo=title.strip() or "Elemento seleccionado",
                horario_o_entrega=schedule_or_due.strip(),
            )
            self.contextRefChanged.emit()
        except NexoraError as exc:
            logger.warning("ContextRef inválido ignorado: %s", exc)

    @Slot()
    def clearContextRef(self) -> None:
        if self._active_context_ref is not None:
            self._active_context_ref = None
            self.contextRefChanged.emit()

    @Slot(str, int, str, str)
    def openFromReminder(
        self,
        entity_type: str,
        entity_id: int,
        title: str,
        schedule_or_due: str = "",
    ) -> None:
        self.attachContextRef(entity_type, entity_id, title, schedule_or_due)
        if not self._shell_vm.assisgoDrawerOpen:
            self._shell_vm.toggleAssisGoDrawer()

    def register_incoming_reminder(
        self,
        title: str,
        message: str,
        entity_type: str,
        entity_id: int,
        _reminder_key: str,
    ) -> None:
        """Recibe recordatorios locales del scheduler para habilitar consulta rapida contextual."""
        self._latest_reminder = {
            "entidad_tipo": entity_type,
            "entidad_id": int(entity_id),
            "titulo": message.strip() or title.strip(),
            "horario_o_entrega": title.strip(),
        }
        self.latestReminderChanged.emit()

    @Slot()
    def useLatestReminderAsContext(self) -> None:
        if not self._latest_reminder:
            return
        self.attachContextRef(
            str(self._latest_reminder["entidad_tipo"]),
            int(self._latest_reminder["entidad_id"]),
            str(self._latest_reminder["titulo"]),
            str(self._latest_reminder["horario_o_entrega"]),
        )
        self._latest_reminder = {}
        self.latestReminderChanged.emit()

    @Slot()
    def dismissLatestReminder(self) -> None:
        if self._latest_reminder:
            self._latest_reminder = {}
            self.latestReminderChanged.emit()

    @Slot(str)
    def attachFile(self, file_url_or_path: str) -> None:
        raw = file_url_or_path.strip()
        if not raw:
            return
        self.attachFiles([raw])

    @Slot("QVariantList")
    def attachFiles(self, file_urls_or_paths: list[Any]) -> None:
        paths: list[Path] = []
        for item in file_urls_or_paths:
            raw = str(item or "").strip()
            if not raw:
                continue
            p = Path(QUrl(raw).toLocalFile()) if raw.startswith("file:") else Path(raw)
            if p.is_file():
                paths.append(p)
        if not paths or self.busy:
            return

        image_exts = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff"}
        has_image = any(p.suffix.lower() in image_exts for p in paths)
        loading_msg = (
            "Leyendo texto de la imagen..."
            if has_image and len(paths) == 1
            else (
                "Procesando imágenes y documentos adjuntos..."
                if has_image
                else "Analizando archivo adjunto..."
            )
        )
        self._set_busy(True)
        self._shell_vm.showLoading(loading_msg, -1)

        def _work() -> tuple[list[AssisGoAttachmentContext], list[str]]:
            ok_items: list[AssisGoAttachmentContext] = []
            errs: list[str] = []
            for p in paths:
                try:
                    ok_items.append(self._manage_convs_uc.extract_attachment_context(p))
                except NexoraError as exc:
                    errs.append(f"{p.name}: {exc}")
            return ok_items, errs

        def _on_ok(res: tuple[list[AssisGoAttachmentContext], list[str]]) -> None:
            self._set_busy(False)
            self._shell_vm.hideLoading()
            ok_items, errs = res
            if ok_items:
                existing_keys = {
                    (a.sha256 or a.source_path, a.filename) for a in self._attachments
                }
                added: list[AssisGoAttachmentContext] = []
                for item in ok_items:
                    key = (item.sha256 or item.source_path, item.filename)
                    if key in existing_keys:
                        continue
                    existing_keys.add(key)
                    self._attachments.append(item)
                    added.append(item)
                if added:
                    self.attachmentsChanged.emit()
                    names = ", ".join(f"«{a.filename}»" for a in added)
                    self._notifier.notify(
                        "Adjunto listo para AssisGo",
                        f"Se incorporó {names} al próximo mensaje.",
                        NotificationLevel.INFO,
                    )
            if errs:
                self._notifier.notify(
                    "No se pudo adjuntar el archivo",
                    " · ".join(errs),
                    NotificationLevel.WARNING,
                )

        def _on_err(err: str) -> None:
            self._set_busy(False)
            self._shell_vm.hideLoading()
            self._notifier.notify(
                "No se pudo adjuntar el archivo",
                err,
                NotificationLevel.WARNING,
            )

        self._worker_pool.submit(_work, on_success=_on_ok, on_error=_on_err)

    @Slot(result=bool)
    def pasteFromClipboard(self) -> bool:
        """Pega imagenes o archivos desde el portapapeles de Windows; devuelve False si es texto normal."""
        if self._is_streaming or self.busy:
            return False
        clipboard = QGuiApplication.clipboard()
        if clipboard is None:
            return False
        mime = clipboard.mimeData()
        if mime is None:
            return False

        # 1) Priorizar archivos copiados desde el Explorador de Windows (Ctrl+C -> Ctrl+V)
        if mime.hasUrls():
            local_files = [
                u.toLocalFile()
                for u in mime.urls()
                if u.isLocalFile() and Path(u.toLocalFile()).is_file()
            ]
            if local_files:
                self.attachFiles(local_files)
                return True

        # 2) Imagenes copiadas al portapapeles (capturas de pantalla, navegador, etc.)
        if mime.hasImage():
            img = clipboard.image()
            if img.isNull():
                raw_img = mime.imageData()
                if raw_img is not None and hasattr(raw_img, "isNull") and not raw_img.isNull():
                    img = raw_img
            if img.isNull():
                pm = clipboard.pixmap()
                if not pm.isNull():
                    img = pm.toImage()
            if not img.isNull():
                stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
                tmp_path = Path(tempfile.gettempdir()) / f"nexora_captura_{stamp}.png"
                if img.save(str(tmp_path)):
                    self.attachFile(str(tmp_path))
                    return True

        return False

    @Slot(int)
    def removeAttachment(self, index: int) -> None:
        if 0 <= index < len(self._attachments):
            self._attachments.pop(index)
            self.attachmentsChanged.emit()

    @Slot()
    def clearAttachments(self) -> None:
        if self._attachments:
            self._attachments.clear()
            self.attachmentsChanged.emit()

    @Slot(str)
    def sendMessage(self, text: str) -> None:
        self._enqueue_send_message(text, attachments_override=None, preserve_composer_attachments=False)

    def _enqueue_send_message(
        self,
        text: str,
        *,
        attachments_override: tuple[AssisGoAttachmentContext, ...] | None,
        preserve_composer_attachments: bool,
    ) -> None:
        prompt = text.strip()
        if not prompt or self._is_streaming:
            return
        if not self._ai_service.ai_enabled:
            self._notifier.notify(
                "IA desactivada",
                "Activa IA Local o IA en la Nube en Configuración → Inteligencia Artificial para usar AssisGo.",
                NotificationLevel.WARNING,
            )
            return
        if self._ai_service.needs_usage_notice():
            self._pending_prompt_after_notice = prompt
            self.usageNoticeRequired.emit(self._ai_service.usage_notice_message())
            return

        cfg = self._config_getter()
        daily_load = build_daily_load_settings_snapshot(cfg)
        margin_table = _build_margin_table(cfg)
        conv_id = self._active_conversation_id if self._active_conversation_id > 0 else None
        self._is_first_turn_for_title = conv_id is None
        self._pending_title_user_prompt = prompt if conv_id is None else ""
        context_ref = self._active_context_ref
        attachments = (
            tuple(attachments_override)
            if attachments_override is not None
            else tuple(self._attachments)
        )

        # Limpiar chips de un solo turno tras encolar (preservando compositor en reenvios)
        self._active_context_ref = None
        self.contextRefChanged.emit()
        if not preserve_composer_attachments and self._attachments:
            self._attachments.clear()
            self.attachmentsChanged.emit()

        # Mostrar de inmediato el mensaje del usuario en UI (optimista) mientras llega el stream
        optimistic_text = prompt
        if attachments:
            att_labels = " · ".join(f"📎 {a.filename}" for a in attachments)
            optimistic_text = f"{att_labels}\n\n{prompt}"
        self._messages = [
            *self._messages,
            {
                "id": -1,
                "rol": "user",
                "contenido": optimistic_text,
                "texto_usuario": prompt,
                "adjuntos": [
                    {"filename": a.filename, "kind": a.kind, "mime_type": a.mime_type}
                    for a in attachments
                ],
                "tokens_total": 0,
                "proveedor": "",
                "modelo": "",
                "hora": _format_local_dt(datetime.now(UTC), cfg.locale.timezone, "%d/%m/%Y %H:%M"),
            },
        ]
        self.messagesChanged.emit()

        self._cancel_event.clear()
        self._is_streaming = True
        self._streaming_text = ""
        self._set_busy(True)
        self._set_error("")
        self.streamingChanged.emit()

        cmd = SendAssisGoMessageCommand(
            user_message=prompt,
            conversation_id=conv_id,
            context_module=str(self._router.currentModule),
            context_ref=context_ref,
            attachments=attachments,
            daily_load=daily_load,
            margin_table=margin_table,
            timezone_name=cfg.locale.timezone,
            stream=True,
        )

        def _worker() -> AssisGoTurnResult:
            return self._execute_turn_uc.execute(
                cmd,
                on_text_chunk=lambda ch: self._streamChunkBridge.emit(ch),
                cancel_check=self._cancel_event.is_set,
            )

        self._worker_pool.submit(
            _worker,
            on_success=self._on_turn_finished,
            on_error=self._on_turn_error,
        )

    @Slot()
    def cancelStreaming(self) -> None:
        if self._is_streaming:
            self._cancel_event.set()

    def _append_stream_chunk(self, chunk: str) -> None:
        if not self._is_streaming:
            return
        self._streaming_text += chunk
        self.streamingChanged.emit()

    def _on_turn_finished(self, result: AssisGoTurnResult) -> None:
        self._is_streaming = False
        self._streaming_text = ""
        self._set_busy(False)
        self.streamingChanged.emit()

        if result.needs_usage_notice:
            self.usageNoticeRequired.emit(result.usage_notice_message)
            self._load_active_conversation()
            return
        if result.blocked_reason:
            self._set_error(result.blocked_reason)
            self._notifier.notify("AssisGo", result.blocked_reason, NotificationLevel.WARNING)
            self._load_active_conversation()
            return

        if result.conversation is not None and result.conversation.id is not None:
            self._active_conversation_id = int(result.conversation.id)
        self.refreshAll()

        if (
            self._is_first_turn_for_title
            and result.conversation is not None
            and result.conversation.id is not None
            and self._ai_service.ai_enabled
        ):
            cid = int(result.conversation.id)
            first_user_msg = self._pending_title_user_prompt
            first_assistant_msg = (
                result.assistant_message.contenido if result.assistant_message is not None else ""
            )
            self._is_first_turn_for_title = False
            self._pending_title_user_prompt = ""
            self._generate_conversation_title_async(cid, first_user_msg, first_assistant_msg)
        else:
            self._is_first_turn_for_title = False
            self._pending_title_user_prompt = ""

    def _generate_conversation_title_async(
        self,
        conversation_id: int,
        user_prompt: str,
        assistant_reply: str,
    ) -> None:
        """Genera un titulo breve (3-6 palabras) con IA en segundo plano tras el 1er turno."""
        snippet_user = user_prompt.strip()[:300]
        snippet_asst = assistant_reply.strip()[:300]
        if not snippet_user:
            return

        def _work() -> str:
            resp, _prov, _model = self._ai_service.chat_turn_step(
                messages=[
                    {
                        "role": "system",
                        "content": (
                            "Genera un título muy breve en español (3 a 6 palabras) que resuma "
                            "esta conversación. Responde únicamente con el título, sin comillas, "
                            "sin prefijos y sin punto final."
                        ),
                    },
                    {
                        "role": "user",
                        "content": f"Usuario: {snippet_user}\nAsistente: {snippet_asst}",
                    },
                ],
                tools=None,
                max_tokens=28,
                stream=False,
            )
            raw = (resp.content or "").strip().splitlines()[0] if resp.content else ""
            cleaned = raw.strip(" \"'«»*#:-.").strip()
            return cleaned[:64]

        def _on_ok(generated_title: str) -> None:
            if not generated_title:
                return
            try:
                self._manage_convs_uc.rename_conversation(conversation_id, generated_title)
                self.refreshAll()
            except Exception as exc:
                logger.debug("No se pudo guardar título generado por IA: %s", exc)

        def _on_err(err: str) -> None:
            logger.debug("Título automático con IA omitido (se conserva título base): %s", err)

        self._worker_pool.submit(_work, on_success=_on_ok, on_error=_on_err)

    @Slot(str)
    def copyMessageText(self, text: str) -> None:
        """Copia el contenido del mensaje seleccionado al portapapeles del sistema."""
        content = text.strip()
        if not content:
            return
        clipboard = QGuiApplication.clipboard()
        if clipboard is not None:
            clipboard.setText(content)
            self._notifier.notify(
                "Mensaje copiado",
                "El texto se copió al portapapeles.",
                NotificationLevel.INFO,
            )

    @Slot(int, str)
    def resendMessage(self, message_id: int, new_text: str) -> None:
        """Recupera adjuntos reales, trunca el hilo desde `message_id` y reenvia preservando todo."""
        prompt = new_text.strip()
        if not prompt or self._is_streaming or self.busy:
            return
        cid = self._active_conversation_id
        mid = int(message_id)
        if cid <= 0 or mid <= 0:
            self._enqueue_send_message(
                prompt,
                attachments_override=(),
                preserve_composer_attachments=True,
            )
            return

        # Verificar existencia y validar adjuntos reales ANTES de truncar el hilo original
        orig_msg = self._manage_convs_uc.get_message(cid, mid)
        if orig_msg is None:
            self._notifier.notify(
                "No se pudo reenviar",
                "El mensaje seleccionado ya no se encuentra disponible.",
                NotificationLevel.WARNING,
            )
            return

        if not orig_msg.adjuntos:
            clean_prompt = strip_attachment_header(prompt, orig_msg.adjuntos).strip()
            if not clean_prompt:
                return
            self._manage_convs_uc.truncate_from_message(cid, mid)
            self._load_active_conversation()
            self._enqueue_send_message(
                clean_prompt,
                attachments_override=(),
                preserve_composer_attachments=True,
            )
            return

        self._set_busy(True)
        self._shell_vm.showLoading("Preparando adjuntos para reenviar...", -1)

        def _prepare() -> ResendPreparationResult:
            return self._manage_convs_uc.prepare_resend_message(cid, mid, prompt)

        def _on_prepared(prep: ResendPreparationResult) -> None:
            self._set_busy(False)
            self._shell_vm.hideLoading()
            if not prep.ok:
                details: list[str] = []
                if prep.missing_files:
                    details.append("No encontrados: " + ", ".join(prep.missing_files))
                if prep.inaccessible_files:
                    details.append("Inaccesibles: " + ", ".join(prep.inaccessible_files))
                self._notifier.notify(
                    "No se pudo reenviar con los adjuntos",
                    " · ".join(details) + ". Se conservó el mensaje original sin cambios.",
                    NotificationLevel.WARNING,
                )
                return
            self._manage_convs_uc.truncate_from_message(cid, mid)
            self._load_active_conversation()
            self._enqueue_send_message(
                prep.clean_text,
                attachments_override=prep.attachments,
                preserve_composer_attachments=True,
            )

        def _on_prepare_err(err: str) -> None:
            self._set_busy(False)
            self._shell_vm.hideLoading()
            self._notifier.notify(
                "No se pudo reenviar el mensaje",
                err,
                NotificationLevel.WARNING,
            )

        self._worker_pool.submit(_prepare, on_success=_on_prepared, on_error=_on_prepare_err)

    @Slot(str)
    def exportActiveConversationHtml(self, file_url_or_path: str) -> None:
        """Exporta la conversacion activa como archivo HTML autocontenido para lectura en cualquier navegador."""
        if self._active_conversation_id <= 0:
            return
        raw = file_url_or_path.strip()
        if not raw:
            return
        path = Path(QUrl(raw).toLocalFile()) if raw.startswith("file:") else Path(raw)
        try:
            out = self._manage_convs_uc.export_conversation_html(self._active_conversation_id, path)
            self._notifier.notify(
                "Conversación exportada",
                f"Se guardó «{out.name}». Puedes abrirlo o compartirlo sin necesitar NEXORA.",
                NotificationLevel.SUCCESS,
            )
        except NexoraError as exc:
            self._notifier.notify("No se pudo exportar", str(exc), NotificationLevel.WARNING)

    @Slot(str)
    def exportActiveConversationChatFile(self, file_url_or_path: str) -> None:
        """Exporta la conversacion activa en formato portable .nexora-chat para abrir/continuar en NEXORA."""
        if self._active_conversation_id <= 0:
            return
        raw = file_url_or_path.strip()
        if not raw:
            return
        path = Path(QUrl(raw).toLocalFile()) if raw.startswith("file:") else Path(raw)
        try:
            out = self._manage_convs_uc.export_conversation_package(
                self._active_conversation_id, path
            )
            self._notifier.notify(
                "Chat guardado para compartir",
                f"Se guardó «{out.name}». Quien tenga NEXORA podrá importarlo y continuar el chat.",
                NotificationLevel.SUCCESS,
            )
        except NexoraError as exc:
            self._notifier.notify("No se pudo exportar", str(exc), NotificationLevel.WARNING)

    @Slot(str)
    def importConversationChatFile(self, file_url_or_path: str) -> None:
        """Importa un archivo .nexora-chat y lo abre como conversacion activa lista para continuar."""
        if self._is_streaming:
            return
        raw = file_url_or_path.strip()
        if not raw:
            return
        path = Path(QUrl(raw).toLocalFile()) if raw.startswith("file:") else Path(raw)
        try:
            created = self._manage_convs_uc.import_conversation_package(path)
            if created.id is not None:
                self._active_conversation_id = int(created.id)
            self.refreshAll()
            self._notifier.notify(
                "Conversación importada",
                f"Se importó «{created.titulo}». Ya puedes leerla o continuar escribiendo.",
                NotificationLevel.SUCCESS,
            )
        except NexoraError as exc:
            self._notifier.notify("No se pudo importar", str(exc), NotificationLevel.WARNING)

    def _on_turn_error(self, error_msg: str) -> None:
        self._is_streaming = False
        self._streaming_text = ""
        self._set_busy(False)
        self._set_error(error_msg)
        self.streamingChanged.emit()
        self._load_active_conversation()

        low = error_msg.lower()
        if any(tok in low for tok in ("429", "402", "cuota", "saldo", "presupuesto", "límite temporal")):
            title, level = "Límite o cuota de IA", NotificationLevel.WARNING
        elif any(tok in low for tok in ("contexto", "413", "tamaño máximo")):
            title, level = "Mensaje o contexto muy largo", NotificationLevel.WARNING
        elif any(tok in low for tok in ("sin conexión", "internet", "tiempo de espera", "408", "504")):
            title, level = "Conexión con IA interrumpida", NotificationLevel.WARNING
        else:
            title, level = "Error en AssisGo", NotificationLevel.ERROR
        self._notifier.notify(title, error_msg, level)

    @Slot(int)
    def confirmOperation(self, operation_id: int) -> None:
        if self.busy:
            return
        cfg = self._config_getter()
        cmd = ConfirmAssisGoOperationCommand(
            operation_id=int(operation_id),
            daily_load=build_daily_load_settings_snapshot(cfg),
            margin_table=_build_margin_table(cfg),
            timezone_name=cfg.locale.timezone,
        )
        self._set_busy(True)

        def _worker() -> ConfirmAssisGoOperationResult:
            return self._confirm_op_uc.confirm(cmd)

        def _done(res: ConfirmAssisGoOperationResult) -> None:
            self._set_busy(False)
            self._load_active_conversation()
            if res.executed:
                self._notifier.notify(
                    "Acción confirmada",
                    res.summary_message,
                    NotificationLevel.SUCCESS,
                )
            elif res.stale_or_expired:
                self._notifier.notify(
                    "Propuesta desactualizada",
                    res.summary_message,
                    NotificationLevel.WARNING,
                )
            else:
                self._notifier.notify(
                    "Acción no aplicada",
                    res.summary_message,
                    NotificationLevel.ERROR,
                )

        def _err(msg: str) -> None:
            self._set_busy(False)
            self._notifier.notify("Error al confirmar", msg, NotificationLevel.ERROR)

        self._worker_pool.submit(_worker, on_success=_done, on_error=_err)

    @Slot(int)
    def rejectOperation(self, operation_id: int) -> None:
        try:
            self._confirm_op_uc.reject(int(operation_id))
            self._load_active_conversation()
            self._notifier.notify(
                "Propuesta cancelada",
                "No se realizó ningún cambio en tus datos.",
                NotificationLevel.INFO,
            )
        except NexoraError as exc:
            self._notifier.notify("Error", str(exc), NotificationLevel.ERROR)

    @Slot(int)
    def regenerateOperation(self, operation_id: int) -> None:
        cfg = self._config_getter()
        try:
            self._confirm_op_uc.regenerate_preview(
                int(operation_id),
                daily_load=build_daily_load_settings_snapshot(cfg),
                timezone_name=cfg.locale.timezone,
            )
            self._load_active_conversation()
            self._notifier.notify(
                "Propuesta regenerada",
                "Se generó una tarjeta actualizada con el estado vigente.",
                NotificationLevel.INFO,
            )
        except NexoraError as exc:
            self._notifier.notify("No se pudo regenerar", str(exc), NotificationLevel.WARNING)
