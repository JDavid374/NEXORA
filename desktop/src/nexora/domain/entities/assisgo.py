"""Entidades puras del dominio para NEXORA AssisGo (Fase 7).

Sin dependencias de PySide6, SQLAlchemy ni infraestructura externa.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from nexora.domain.enums.domain_enums import (
    AssisGoMessageRole,
    AssisGoOperationStatus,
    AssisGoToolPermission,
)
from nexora.domain.exceptions.errors import DomainValidationError


def _utcnow() -> datetime:
    return datetime.now(UTC)


@dataclass(frozen=True, slots=True)
class AssisGoContextRef:
    """Contexto implicito de recordatorio o notificacion inyectado al turno sin contaminar el chat."""

    entidad_tipo: str  # "actividad" | "sesion_trabajo" | "clase" | "evento" | "recomendacion"
    entidad_id: int
    titulo: str
    horario_o_entrega: str = ""
    extra: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        allowed = {"actividad", "sesion_trabajo", "clase", "evento", "recomendacion"}
        if self.entidad_tipo not in allowed:
            raise DomainValidationError(
                f"Tipo de entidad no soportado en context_ref: {self.entidad_tipo!r}."
            )
        if not self.titulo.strip():
            raise DomainValidationError("El titulo de context_ref no puede estar vacio.")


@dataclass(frozen=True, slots=True)
class AssisGoMessageAttachmentRef:
    """Referencia persistida de un archivo adjunto asociado a un mensaje de AssisGo."""

    filename: str
    kind: str  # "document" | "image_ocr" | "audio_transcript"
    source_path: str
    mime_type: str = ""
    sha256: str = ""
    size_bytes: int = 0

    def __post_init__(self) -> None:
        if self.kind not in {"document", "image_ocr", "audio_transcript"}:
            raise DomainValidationError(
                f"Tipo de adjunto no soportado por AssisGo: {self.kind!r}."
            )
        if not self.filename.strip():
            raise DomainValidationError("El nombre de archivo del adjunto no puede estar vacio.")


@dataclass(frozen=True, slots=True)
class AssisGoAttachmentContext:
    """Contenido condensado de un adjunto (documento, imagen OCR o transcripcion de audio)."""

    filename: str
    kind: str  # "document" | "image_ocr" | "audio_transcript"
    extracted_text: str
    source_path: str = ""
    mime_type: str = ""
    sha256: str = ""
    size_bytes: int = 0

    def __post_init__(self) -> None:
        if self.kind not in {"document", "image_ocr", "audio_transcript"}:
            raise DomainValidationError(
                f"Tipo de adjunto no soportado por AssisGo: {self.kind!r}."
            )

    def to_message_ref(self) -> AssisGoMessageAttachmentRef:
        return AssisGoMessageAttachmentRef(
            filename=self.filename,
            kind=self.kind,
            source_path=self.source_path,
            mime_type=self.mime_type,
            sha256=self.sha256,
            size_bytes=max(0, int(self.size_bytes)),
        )


@dataclass(slots=True)
class Conversacion:
    """Hilo persistente de conversacion de NEXORA AssisGo (entidad 29 del Plan Maestro)."""

    id: int | None
    usuario_id: int
    titulo: str
    contexto_modulo: str = "dashboard"
    resumen_comprimido: str = ""
    tokens_acumulados: int = 0
    created_at: datetime = field(default_factory=_utcnow)
    updated_at: datetime = field(default_factory=_utcnow)

    def __post_init__(self) -> None:
        self.titulo = self.titulo.strip() or "Nueva conversación"
        if self.tokens_acumulados < 0:
            raise DomainValidationError("tokens_acumulados no puede ser negativo.")


@dataclass(slots=True)
class MensajeConversacion:
    """Mensaje auditable dentro de una conversacion de AssisGo (entidad 30)."""

    id: int | None
    conversacion_id: int
    rol: AssisGoMessageRole
    contenido: str
    tool_calls_json: str = "[]"
    tokens_in: int = 0
    tokens_out: int = 0
    proveedor: str = ""
    modelo: str = ""
    created_at: datetime = field(default_factory=_utcnow)
    adjuntos: tuple[AssisGoMessageAttachmentRef, ...] = ()

    def __post_init__(self) -> None:
        if self.tokens_in < 0 or self.tokens_out < 0:
            raise DomainValidationError("Los contadores de tokens no pueden ser negativos.")


@dataclass(slots=True)
class OperacionAsistente:
    """Registro auditable de lectura o escritura confirmable con proteccion anti-stale (entidad 31)."""

    id: int | None
    conversacion_id: int
    mensaje_id: int | None
    tool_name: str
    tipo_permiso: AssisGoToolPermission
    parametros: dict[str, Any] = field(default_factory=dict)
    preview: dict[str, Any] = field(default_factory=dict)
    state_fingerprint: str = ""
    expires_at: datetime | None = None
    estado: AssisGoOperationStatus = AssisGoOperationStatus.PENDING_CONFIRMATION
    resultado: dict[str, Any] = field(default_factory=dict)
    confirmado_at: datetime | None = None
    created_at: datetime = field(default_factory=_utcnow)
    idempotency_key: str = ""
    claimed_at: datetime | None = None

    def __post_init__(self) -> None:
        if not self.tool_name.strip():
            raise DomainValidationError("tool_name es obligatorio en OperacionAsistente.")

    @property
    def is_pending_confirmation(self) -> bool:
        return self.estado == AssisGoOperationStatus.PENDING_CONFIRMATION

    def is_expired(self, now_utc: datetime | None = None) -> bool:
        if self.expires_at is None:
            return False
        ref = now_utc or _utcnow()
        exp = self.expires_at if self.expires_at.tzinfo is not None else self.expires_at.replace(tzinfo=UTC)
        ref_utc = ref.astimezone(UTC) if ref.tzinfo is not None else ref.replace(tzinfo=UTC)
        return ref_utc > exp


@dataclass(slots=True)
class OperacionAsistenteAuditoria:
    """Recibo transaccional inequivoco de ejecucion de una mutacion de AssisGo (entidad 32)."""

    id: int | None
    operacion_id: int
    idempotency_key: str
    tool_name: str
    entidad_tipo: str
    entidad_id: int | None = None
    pre_state: dict[str, Any] = field(default_factory=dict)
    post_state: dict[str, Any] = field(default_factory=dict)
    executed_at: datetime = field(default_factory=_utcnow)

    def __post_init__(self) -> None:
        if not self.idempotency_key.strip():
            raise DomainValidationError(
                "idempotency_key es obligatorio en OperacionAsistenteAuditoria."
            )
        if not self.tool_name.strip():
            raise DomainValidationError(
                "tool_name es obligatorio en OperacionAsistenteAuditoria."
            )
