"""DTOs y comandos de la capa Application para NEXORA AssisGo (Fase 7)."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from nexora.application.dto.calendar_dto import DailyLoadSettingsSnapshot
from nexora.domain.entities.assisgo import (
    AssisGoAttachmentContext,
    AssisGoContextRef,
    Conversacion,
    MensajeConversacion,
    OperacionAsistente,
)
from nexora.domain.entities.tasks import MarginPolicyTable


@dataclass(frozen=True, slots=True)
class SendAssisGoMessageCommand:
    user_message: str
    conversation_id: int | None = None
    context_module: str = "dashboard"
    context_ref: AssisGoContextRef | None = None
    attachments: tuple[AssisGoAttachmentContext, ...] = ()
    daily_load: DailyLoadSettingsSnapshot = field(default_factory=DailyLoadSettingsSnapshot)
    margin_table: MarginPolicyTable = field(default_factory=MarginPolicyTable)
    timezone_name: str = "America/Bogota"
    stream: bool = True
    reference_now: datetime | None = None


@dataclass(frozen=True, slots=True)
class AssisGoTurnResult:
    conversation: Conversacion | None
    user_message: MensajeConversacion | None
    assistant_message: MensajeConversacion | None
    pending_operations: tuple[OperacionAsistente, ...] = ()
    read_tools_executed: tuple[str, ...] = ()
    blocked_reason: str = ""
    needs_usage_notice: bool = False
    usage_notice_message: str = ""
    tokens_used: int = 0
    cancelled: bool = False


@dataclass(frozen=True, slots=True)
class ConfirmAssisGoOperationCommand:
    operation_id: int
    daily_load: DailyLoadSettingsSnapshot = field(default_factory=DailyLoadSettingsSnapshot)
    margin_table: MarginPolicyTable = field(default_factory=MarginPolicyTable)
    timezone_name: str = "America/Bogota"
    reference_now: datetime | None = None
    idempotency_key: str | None = None


@dataclass(frozen=True, slots=True)
class ConfirmAssisGoOperationResult:
    operation: OperacionAsistente
    executed: bool
    stale_or_expired: bool = False
    summary_message: str = ""
    result_payload: dict[str, Any] = field(default_factory=dict)
    idempotent_replay: bool = False


@dataclass(frozen=True, slots=True)
class AssisGoConversationDetail:
    conversation: Conversacion
    messages: tuple[MensajeConversacion, ...]
    operations: tuple[OperacionAsistente, ...]
