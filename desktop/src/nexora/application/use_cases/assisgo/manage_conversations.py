"""Caso de uso: gestion de hilos de conversacion y adjuntos seguros para AssisGo (Fase 7)."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from nexora.application.dto.assisgo_dto import AssisGoConversationDetail
from nexora.application.ports.ai_provider_port import DocumentCondenserPort
from nexora.application.ports.ocr_port import OcrPort
from nexora.application.ports.unit_of_work import UnitOfWorkPort
from nexora.domain.entities.assisgo import (
    AssisGoAttachmentContext,
    Conversacion,
)
from nexora.domain.exceptions.errors import DomainValidationError

_VIDEO_EXTENSIONS = frozenset({".mp4", ".mkv", ".avi", ".mov", ".webm", ".wmv", ".m4v"})
_IMAGE_EXTENSIONS = frozenset({".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff"})
_BINARY_DOC_EXTENSIONS = frozenset({".pdf", ".docx"})
_TEXT_DOC_EXTENSIONS = frozenset({".txt", ".md", ".csv", ".json"})
_DOCUMENT_EXTENSIONS = _BINARY_DOC_EXTENSIONS | _TEXT_DOC_EXTENSIONS
_TRANSCRIPT_EXTENSIONS = frozenset({".vtt", ".srt"})

# Limites explicitos de tamano antes de leer/procesar en memoria (Auditoria 5)
MAX_DOCUMENT_BYTES = 15 * 1024 * 1024  # 15 MB para PDF / DOCX
MAX_IMAGE_BYTES = 10 * 1024 * 1024  # 10 MB para imagenes OCR
MAX_TEXT_BYTES = 2 * 1024 * 1024  # 2 MB para TXT / MD / CSV / JSON / SRT / VTT


class ManageAssisGoConversationsUseCase:
    """Administra el ciclo de vida de conversaciones y lectura segura de adjuntos para AssisGo."""

    def __init__(
        self,
        *,
        uow_factory: Callable[[], UnitOfWorkPort],
        document_condenser: DocumentCondenserPort | None = None,
        ocr_adapter: OcrPort | None = None,
    ) -> None:
        self._uow_factory = uow_factory
        self._condenser = document_condenser
        self._ocr_adapter = ocr_adapter

    def list_conversations(self, *, limit: int = 30) -> list[Conversacion]:
        with self._uow_factory() as uow:
            return uow.assisgo_repo.list_conversations(limit=limit)

    def get_conversation_detail(self, conversation_id: int) -> AssisGoConversationDetail | None:
        with self._uow_factory() as uow:
            conv = uow.assisgo_repo.get_conversation(conversation_id)
            if conv is None:
                return None
            msgs = uow.assisgo_repo.list_messages(
                conversation_id, include_tool_messages=False, limit=200
            )
            ops = uow.assisgo_repo.list_operations(conversation_id, only_pending=False, limit=100)
            return AssisGoConversationDetail(
                conversation=conv,
                messages=tuple(msgs),
                operations=tuple(ops),
            )

    def create_conversation(
        self,
        *,
        titulo: str = "Nueva conversación",
        contexto_modulo: str = "dashboard",
    ) -> Conversacion:
        with self._uow_factory() as uow:
            uid = uow.assisgo_repo.get_default_user_id()
            created = uow.assisgo_repo.create_conversation(
                Conversacion(
                    id=None,
                    usuario_id=uid,
                    titulo=titulo,
                    contexto_modulo=contexto_modulo,
                )
            )
            uow.commit()
            return created

    def delete_conversation(self, conversation_id: int) -> bool:
        with self._uow_factory() as uow:
            deleted = uow.assisgo_repo.delete_conversation(conversation_id)
            uow.commit()
            return deleted

    def extract_attachment_context(self, file_path: Path) -> AssisGoAttachmentContext:
        """Extrae texto condensado de PDF/DOCX/TXT/MD, imagen (OCR) o transcripcion de audio.

        Rechaza archivos de video explicitamente conforme al alcance de v1.3 (Seccion 4.13.2).
        """
        if not file_path.exists() or not file_path.is_file():
            raise DomainValidationError(f"El archivo adjunto no existe: {file_path.name}")

        ext = file_path.suffix.lower()
        if ext in _VIDEO_EXTENSIONS:
            raise DomainValidationError(
                "La interpretación de archivos de video está fuera del alcance de AssisGo v1.3. "
                "Puedes adjuntar documentos (PDF, DOCX, TXT, MD), imágenes o transcripciones."
            )

        # Validar tamano ANTES de cargar el archivo en memoria o invocar OCR/parser
        size_bytes = file_path.stat().st_size
        if size_bytes <= 0:
            raise DomainValidationError(f"El archivo «{file_path.name}» está vacío.")
        if ext in _IMAGE_EXTENSIONS and size_bytes > MAX_IMAGE_BYTES:
            raise DomainValidationError(
                f"La imagen «{file_path.name}» supera el límite máximo permitido de "
                f"{MAX_IMAGE_BYTES // (1024 * 1024)} MB para AssisGo."
            )
        if ext in _BINARY_DOC_EXTENSIONS and size_bytes > MAX_DOCUMENT_BYTES:
            raise DomainValidationError(
                f"El documento «{file_path.name}» supera el límite máximo permitido de "
                f"{MAX_DOCUMENT_BYTES // (1024 * 1024)} MB para AssisGo."
            )
        if (ext in _TEXT_DOC_EXTENSIONS or ext in _TRANSCRIPT_EXTENSIONS) and size_bytes > MAX_TEXT_BYTES:
            raise DomainValidationError(
                f"El archivo de texto/transcripción «{file_path.name}» supera el límite máximo "
                f"permitido de {MAX_TEXT_BYTES // (1024 * 1024)} MB para AssisGo."
            )

        if ext in _IMAGE_EXTENSIONS:
            if self._ocr_adapter is None or not self._ocr_adapter.is_available():
                raise DomainValidationError(
                    "No se detectó Tesseract OCR instalado para leer texto de imágenes."
                )
            extracted = self._extract_image_ocr(file_path)
            if not extracted.strip():
                raise DomainValidationError(
                    f"No se pudo reconocer texto legible en la imagen «{file_path.name}»."
                )
            return AssisGoAttachmentContext(
                filename=file_path.name,
                kind="image_ocr",
                extracted_text=extracted[:2400],
            )

        if ext in _TRANSCRIPT_EXTENSIONS:
            raw = file_path.read_text(encoding="utf-8", errors="replace").strip()
            if not raw:
                raise DomainValidationError(f"La transcripción «{file_path.name}» está vacía.")
            condensed = (
                self._condenser.condense_raw_text_for_ai(
                    raw, max_chars=2200, source_name=file_path.name
                )
                if self._condenser is not None
                else raw[:2200]
            )
            return AssisGoAttachmentContext(
                filename=file_path.name,
                kind="audio_transcript",
                extracted_text=condensed,
            )

        if ext in _DOCUMENT_EXTENSIONS:
            if self._condenser is not None:
                text = self._condenser.condense_document_for_ai(file_path, max_chars=2200)
            else:
                text = file_path.read_text(encoding="utf-8", errors="replace")[:2200]
            if not text.strip():
                raise DomainValidationError(
                    f"No se pudo extraer texto legible de «{file_path.name}»."
                )
            return AssisGoAttachmentContext(
                filename=file_path.name,
                kind="document",
                extracted_text=text,
            )

        raise DomainValidationError(
            f"Formato de adjunto no soportado ({ext or 'sin extensión'}). "
            "Usa PDF, DOCX, TXT, MD, imagen o transcripción (.srt/.vtt)."
        )

    def _extract_image_ocr(self, image_path: Path) -> str:
        assert self._ocr_adapter is not None
        extract_fn = getattr(self._ocr_adapter, "extract_image_text", None)
        if callable(extract_fn):
            return str(extract_fn(image_path))
        return ""
