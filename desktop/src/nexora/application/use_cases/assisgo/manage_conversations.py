"""Caso de uso: gestion de hilos de conversacion y adjuntos seguros para AssisGo (Fase 7)."""

from __future__ import annotations

import html
import json
import re
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

from nexora.application.dto.assisgo_dto import AssisGoConversationDetail
from nexora.application.ports.ai_provider_port import DocumentCondenserPort
from nexora.application.ports.ocr_port import OcrPort
from nexora.application.ports.unit_of_work import UnitOfWorkPort
from nexora.domain.entities.assisgo import (
    AssisGoAttachmentContext,
    Conversacion,
    MensajeConversacion,
)
from nexora.domain.enums.domain_enums import AssisGoMessageRole
from nexora.domain.exceptions.errors import DomainValidationError

NEXORA_CHAT_SCHEMA_VERSION = 1
NEXORA_CHAT_FORMAT = "nexora-chat"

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

    def rename_conversation(self, conversation_id: int, titulo: str) -> Conversacion | None:
        clean = " ".join(titulo.strip().split())[:80]
        if not clean:
            return None
        with self._uow_factory() as uow:
            conv = uow.assisgo_repo.get_conversation(conversation_id)
            if conv is None:
                return None
            conv.titulo = clean
            updated = uow.assisgo_repo.update_conversation(conv)
            uow.commit()
            return updated

    def truncate_from_message(self, conversation_id: int, from_message_id: int) -> int:
        with self._uow_factory() as uow:
            count = uow.assisgo_repo.delete_messages_from(conversation_id, from_message_id)
            uow.commit()
            return count

    def export_conversation_html(self, conversation_id: int, target_path: Path) -> Path:
        """Exporta una conversacion como archivo HTML autocontenido (100% offline, sin dependencias)."""
        detail = self.get_conversation_detail(conversation_id)
        if detail is None or not detail.messages:
            raise DomainValidationError("No hay mensajes en esta conversación para exportar.")

        out_path = target_path
        if out_path.suffix.lower() not in (".html", ".htm"):
            out_path = out_path.with_suffix(".html")
        out_path.parent.mkdir(parents=True, exist_ok=True)

        title_esc = html.escape(detail.conversation.titulo)
        exported_label = datetime.now().strftime("%d/%m/%Y %H:%M")

        bubble_parts: list[str] = []
        for msg in detail.messages:
            if msg.rol not in (AssisGoMessageRole.USER, AssisGoMessageRole.ASSISTANT):
                continue
            is_user = msg.rol == AssisGoMessageRole.USER
            role_cls = "user" if is_user else "assistant"
            author = "Tú" if is_user else "NEXORA AssisGo"
            body_html = (
                html.escape(msg.contenido).replace("\n", "<br>")
                if is_user
                else _render_safe_inline_markdown(msg.contenido)
            )
            hora = (
                msg.created_at.astimezone().strftime("%d/%m/%Y %H:%M")
                if msg.created_at
                else ""
            )
            meta = f'<div class="meta">{html.escape(author)}' + (
                f" · {html.escape(hora)}" if hora else ""
            ) + "</div>"
            bubble_parts.append(
                f'<div class="row {role_cls}"><div class="bubble">{meta}'
                f'<div class="body">{body_html}</div></div></div>'
            )

        doc_html = f"""<!DOCTYPE html>
<html lang="es">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>{title_esc} — NEXORA AssisGo</title>
<style>
  :root {{
    --bg: #f5f8fd; --surface: #ffffff; --text: #152238; --muted: #65758b;
    --border: #dce5f0; --user-bg: #2563eb; --user-fg: #ffffff;
  }}
  @media (prefers-color-scheme: dark) {{
    :root {{
      --bg: #0b1220; --surface: #18263b; --text: #f2f6fc; --muted: #a7b6cb;
      --border: #2a3b53; --user-bg: #78a9ff; --user-fg: #0b1220;
    }}
  }}
  * {{ box-sizing: border-box; }}
  body {{ margin: 0; font-family: system-ui, -apple-system, 'Segoe UI', Roboto, sans-serif;
         background: var(--bg); color: var(--text); line-height: 1.55; }}
  .wrap {{ max-width: 820px; margin: 0 auto; padding: 28px 18px 48px; }}
  header {{ border-bottom: 1px solid var(--border); padding-bottom: 14px; margin-bottom: 22px; }}
  header h1 {{ margin: 0 0 4px; font-size: 1.3rem; }}
  header p {{ margin: 0; font-size: 0.85rem; color: var(--muted); }}
  .chat {{ display: flex; flex-direction: column; gap: 12px; }}
  .row {{ display: flex; }}
  .row.user {{ justify-content: flex-end; }}
  .row.assistant {{ justify-content: flex-start; }}
  .bubble {{ max-width: 82%; padding: 11px 14px; border-radius: 14px;
            background: var(--surface); border: 1px solid var(--border); word-wrap: break-word; }}
  .row.user .bubble {{ background: var(--user-bg); color: var(--user-fg); border: none; }}
  .meta {{ font-size: 0.72rem; opacity: 0.75; margin-bottom: 4px; font-weight: 600; }}
  .body code {{ font-family: ui-monospace, Consolas, monospace; font-size: 0.9em;
               padding: 1px 5px; border-radius: 5px; background: rgba(127,127,127,0.18); }}
  .body ul {{ margin: 6px 0; padding-left: 20px; }}
  footer {{ margin-top: 28px; text-align: center; font-size: 0.78rem; color: var(--muted); }}
</style>
</head>
<body>
  <div class="wrap">
    <header>
      <h1>{title_esc}</h1>
      <p>Conversación compartida desde NEXORA AssisGo · {html.escape(exported_label)}</p>
    </header>
    <main class="chat">
      {"".join(bubble_parts)}
    </main>
    <footer>NEXORA — Everything in sync.</footer>
  </div>
</body>
</html>
"""
        out_path.write_text(doc_html, encoding="utf-8")
        return out_path

    def export_conversation_package(self, conversation_id: int, target_path: Path) -> Path:
        """Exporta una conversacion portable (.nexora-chat) sin secretos para importar en NEXORA."""
        detail = self.get_conversation_detail(conversation_id)
        if detail is None or not detail.messages:
            raise DomainValidationError("No hay mensajes en esta conversación para exportar.")

        out_path = target_path
        if out_path.suffix.lower() != ".nexora-chat":
            out_path = out_path.with_suffix(".nexora-chat")
        out_path.parent.mkdir(parents=True, exist_ok=True)

        payload = {
            "app": "NEXORA",
            "format": NEXORA_CHAT_FORMAT,
            "schema_version": NEXORA_CHAT_SCHEMA_VERSION,
            "exported_at_utc": datetime.now(UTC).isoformat(),
            "conversation": {
                "titulo": detail.conversation.titulo,
                "contexto_modulo": detail.conversation.contexto_modulo,
            },
            "messages": [
                {
                    "rol": msg.rol.value,
                    "contenido": msg.contenido,
                    "created_at": msg.created_at.isoformat() if msg.created_at else None,
                }
                for msg in detail.messages
                if msg.rol in (AssisGoMessageRole.USER, AssisGoMessageRole.ASSISTANT)
            ],
        }
        out_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        return out_path

    def import_conversation_package(self, source_path: Path) -> Conversacion:
        """Importa un archivo .nexora-chat creando un nuevo hilo listo para continuar."""
        if not source_path.exists() or not source_path.is_file():
            raise DomainValidationError(f"El archivo no existe: {source_path.name}")
        size_bytes = source_path.stat().st_size
        if size_bytes <= 0 or size_bytes > MAX_TEXT_BYTES:
            raise DomainValidationError(
                "El archivo de conversación está vacío o supera el tamaño máximo permitido (2 MB)."
            )
        try:
            data = json.loads(source_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise DomainValidationError(
                "El archivo seleccionado no es un archivo de conversación válido de NEXORA."
            ) from exc

        if (
            not isinstance(data, dict)
            or data.get("format") != NEXORA_CHAT_FORMAT
            or data.get("schema_version") != NEXORA_CHAT_SCHEMA_VERSION
        ):
            raise DomainValidationError(
                "Formato de conversación no reconocido. Selecciona un archivo .nexora-chat válido."
            )

        raw_messages = data.get("messages")
        if not isinstance(raw_messages, list) or not raw_messages:
            raise DomainValidationError("El archivo no contiene mensajes para importar.")

        parsed_messages: list[tuple[AssisGoMessageRole, str, datetime]] = []
        for item in raw_messages:
            if not isinstance(item, dict):
                continue
            rol_str = str(item.get("rol") or "").strip().lower()
            if rol_str not in (AssisGoMessageRole.USER.value, AssisGoMessageRole.ASSISTANT.value):
                continue
            contenido = str(item.get("contenido") or "").strip()
            if not contenido:
                continue
            created_at = datetime.now(UTC)
            raw_dt = item.get("created_at")
            if isinstance(raw_dt, str) and raw_dt.strip():
                try:
                    created_at = datetime.fromisoformat(raw_dt)
                except ValueError:
                    created_at = datetime.now(UTC)
            parsed_messages.append((AssisGoMessageRole(rol_str), contenido, created_at))

        if not parsed_messages:
            raise DomainValidationError("No se encontraron mensajes válidos en el archivo.")

        raw_conv = data.get("conversation")
        conv_meta: dict[str, object] = raw_conv if isinstance(raw_conv, dict) else {}
        raw_title = str(conv_meta.get("titulo") or "Conversación importada").strip()[:80]
        raw_mod = str(conv_meta.get("contexto_modulo") or "dashboard").strip()[:32]

        with self._uow_factory() as uow:
            uid = uow.assisgo_repo.get_default_user_id()
            created = uow.assisgo_repo.create_conversation(
                Conversacion(
                    id=None,
                    usuario_id=uid,
                    titulo=raw_title or "Conversación importada",
                    contexto_modulo=raw_mod or "dashboard",
                )
            )
            assert created.id is not None
            for rol, contenido, created_at in parsed_messages:
                uow.assisgo_repo.add_message(
                    MensajeConversacion(
                        id=None,
                        conversacion_id=created.id,
                        rol=rol,
                        contenido=contenido,
                        created_at=created_at,
                    )
                )
            uow.commit()
            return created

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


def _render_safe_inline_markdown(text: str) -> str:
    """Convierte Markdown basico a HTML seguro tras escapar todo el texto fuente."""
    escaped = html.escape(text)
    lines = escaped.splitlines()
    out: list[str] = []
    in_list = False
    for line in lines:
        stripped = line.lstrip()
        is_bullet = stripped.startswith("- ") or stripped.startswith("* ")
        if is_bullet:
            if not in_list:
                out.append("<ul>")
                in_list = True
            item_html = _format_inline_md(stripped[2:])
            out.append(f"<li>{item_html}</li>")
        else:
            if in_list:
                out.append("</ul>")
                in_list = False
            out.append(_format_inline_md(line) + "<br>")
    if in_list:
        out.append("</ul>")
    return "".join(out)


def _format_inline_md(escaped_line: str) -> str:
    line = re.sub(r"`([^`]+)`", r"<code>\1</code>", escaped_line)
    line = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", line)
    line = re.sub(r"\*([^*]+)\*", r"<em>\1</em>", line)
    return line
