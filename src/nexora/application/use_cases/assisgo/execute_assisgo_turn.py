"""Caso de uso: ejecutar un turno conversacional de NEXORA AssisGo con tool-calling y streaming.

Garantias del Plan Maestro (Seccion 4.13):
- Si `mode == disabled`: bloquea limpiamente sin llamar IA ni fallar.
- Antes del primer turno: valida `usage_notice_acknowledged`.
- `context_ref` de notificaciones se inyecta solo en el contexto interno, nunca en el mensaje visible.
- Herramientas de lectura se ejecutan libremente; herramientas de escritura SOLO crean
  `OperacionAsistente(PENDING_CONFIRMATION)` con `preview_json`, `state_fingerprint` y TTL.
- Soporta tool-calling nativo (`--jinja` en local / OpenAI-compatible en nube) y fallback
  JSON estructurado validado con Pydantic para el perfil Eco 0.5B.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from pydantic import BaseModel, Field, ValidationError

from nexora.application.dto.assisgo_dto import (
    AssisGoTurnResult,
    SendAssisGoMessageCommand,
)
from nexora.application.ports.ai_provider_port import (
    AIChatCompletionResponse,
    AIToolCall,
    AssisGoAIServicePort,
)
from nexora.application.ports.unit_of_work import UnitOfWorkPort
from nexora.application.services.assisgo_context_builder import AssisGoContextBuilder
from nexora.application.services.assisgo_tool_registry import AssisGoToolRegistry
from nexora.application.services.event_bus import DomainEvent, EventBus
from nexora.domain.entities.assisgo import (
    Conversacion,
    MensajeConversacion,
    OperacionAsistente,
)
from nexora.domain.enums.domain_enums import (
    AIMode,
    AssisGoMessageRole,
    AssisGoOperationStatus,
    AssisGoToolPermission,
)
from nexora.domain.exceptions.errors import DomainValidationError, NexoraError

ASSISGO_TURN_COMPLETED_EVENT = "assisgo.turn_completed"

_MAX_TOOL_ROUNDS = 5
_JSON_BLOCK_RE = re.compile(r"```(?:json)?\s*(\{.*?\})\s*```", re.DOTALL | re.IGNORECASE)


class _EcoToolCallPayload(BaseModel):
    name: str = Field(min_length=2, max_length=80)
    arguments: dict[str, Any] = Field(default_factory=dict)


class _EcoToolCallEnvelope(BaseModel):
    tool_call: _EcoToolCallPayload


def parse_eco_json_tool_call(raw_content: str) -> AIToolCall | None:
    """Fallback guiado JSON-estructurado (validado con Pydantic) para perfil local Eco 0.5B."""
    text = (raw_content or "").strip()
    if not text or "tool_call" not in text:
        return None
    candidates: list[str] = [text]
    m = _JSON_BLOCK_RE.search(text)
    if m:
        candidates.insert(0, m.group(1))
    start = text.find("{")
    end = text.rfind("}")
    if start != -1 and end > start:
        candidates.append(text[start : end + 1])

    for cand in candidates:
        try:
            obj = json.loads(cand)
            if not isinstance(obj, dict) or "tool_call" not in obj:
                continue
            env = _EcoToolCallEnvelope.model_validate(obj)
            return AIToolCall(
                id="eco_json_call_1",
                name=env.tool_call.name.strip(),
                arguments_json=json.dumps(env.tool_call.arguments, ensure_ascii=False),
            )
        except (json.JSONDecodeError, ValidationError, TypeError, ValueError):
            continue
    return None


def _auto_title_from_message(text: str) -> str:
    clean = " ".join(text.strip().split())
    if len(clean) <= 56:
        return clean or "Nueva conversación"
    return clean[:53].rstrip() + "..."


class ExecuteAssisGoTurnUseCase:
    """Orquesta un turno completo de AssisGo respetando aislamiento, confirmacion y presupuesto."""

    def __init__(
        self,
        *,
        uow_factory: Callable[[], UnitOfWorkPort],
        ai_service: AssisGoAIServicePort,
        context_builder: AssisGoContextBuilder,
        tool_registry: AssisGoToolRegistry,
        event_bus: EventBus,
    ) -> None:
        self._uow_factory = uow_factory
        self._ai_service = ai_service
        self._context_builder = context_builder
        self._tool_registry = tool_registry
        self._event_bus = event_bus

    def execute(
        self,
        cmd: SendAssisGoMessageCommand,
        *,
        on_text_chunk: Callable[[str], None] | None = None,
        cancel_check: Callable[[], bool] | None = None,
    ) -> AssisGoTurnResult:
        user_text = cmd.user_message.strip()
        if not user_text:
            raise DomainValidationError("Escribe un mensaje antes de enviarlo a AssisGo.")

        # 1. Requisito obligatorio de IA activa (Plan Maestro 4.13.2)
        if not self._ai_service.ai_enabled:
            return AssisGoTurnResult(
                conversation=None,
                user_message=None,
                assistant_message=None,
                blocked_reason=(
                    "AssisGo requiere tener IA activa (IA Local o IA en la Nube). "
                    "Configúrala desde Configuración → Inteligencia Artificial."
                ),
            )

        # 2. Aviso de consumo unico antes del primer turno conversacional
        if self._ai_service.needs_usage_notice():
            return AssisGoTurnResult(
                conversation=None,
                user_message=None,
                assistant_message=None,
                needs_usage_notice=True,
                usage_notice_message=self._ai_service.usage_notice_message(),
            )

        # 3. Cargar o crear conversacion y persistir mensaje limpio del usuario (SIN context_ref)
        with self._uow_factory() as uow:
            conv: Conversacion | None = None
            if cmd.conversation_id is not None:
                conv = uow.assisgo_repo.get_conversation(cmd.conversation_id)
            if conv is None:
                uid = uow.assisgo_repo.get_default_user_id()
                conv = uow.assisgo_repo.create_conversation(
                    Conversacion(
                        id=None,
                        usuario_id=uid,
                        titulo=_auto_title_from_message(user_text),
                        contexto_modulo=cmd.context_module or "dashboard",
                    )
                )
            assert conv.id is not None
            prior_messages = uow.assisgo_repo.list_messages(
                conv.id, include_tool_messages=False, limit=120
            )
            if conv.titulo == "Nueva conversación" and not prior_messages:
                conv.titulo = _auto_title_from_message(user_text)
                conv.contexto_modulo = cmd.context_module or conv.contexto_modulo
                conv = uow.assisgo_repo.update_conversation(conv)

            assert conv.id is not None
            conv_id = int(conv.id)
            user_msg = uow.assisgo_repo.add_message(
                MensajeConversacion(
                    id=None,
                    conversacion_id=conv_id,
                    rol=AssisGoMessageRole.USER,
                    contenido=user_text,
                )
            )
            uow.commit()

        assert conv.id is not None
        is_local = self._ai_service.mode == AIMode.LOCAL_SIDECAR
        # 4. Construir contexto acotado (+ context_ref implicito invisible al historial)
        messages_payload = self._context_builder.build_messages(
            base_system_prompt=self._ai_service.get_effective_system_prompt(),
            conversation=conv,
            recent_messages=prior_messages,
            user_message=user_text,
            context_module=cmd.context_module,
            daily_load=cmd.daily_load,
            timezone_name=cmd.timezone_name,
            context_ref=cmd.context_ref,
            attachments=cmd.attachments,
            eco_json_fallback=self._ai_service.is_eco_local_profile,
            compact_context=is_local,
            reference_now=cmd.reference_now,
        )

        tools_schema = self._tool_registry.get_openai_tools_schema(compact=is_local)
        pending_ops: list[OperacionAsistente] = []
        read_tools_executed: list[str] = []
        all_tool_calls_audit: list[dict[str, Any]] = []
        total_in = 0
        total_out = 0
        last_provider = ""
        last_model = ""
        final_text = ""
        was_cancelled = False

        # 5. Bucle acotado de tool-calling (max 5 rondas)
        for _round in range(_MAX_TOOL_ROUNDS):
            if cancel_check is not None and cancel_check():
                was_cancelled = True
                break

            resp, provider_id, model_name = self._ai_service.chat_turn_step(
                messages=messages_payload,
                tools=tools_schema,
                max_tokens=900,
                stream=cmd.stream,
                on_text_chunk=on_text_chunk,
                cancel_check=cancel_check,
            )
            last_provider = provider_id
            last_model = model_name
            total_in += resp.usage.prompt_tokens
            total_out += resp.usage.completion_tokens

            if resp.cancelled:
                was_cancelled = True
                final_text = resp.content.strip() or "Respuesta cancelada por el usuario."
                break

            effective_tool_calls = self._resolve_effective_tool_calls(resp)
            if not effective_tool_calls:
                final_text = resp.content.strip()
                break

            # Anadir mensaje del asistente con tool_calls al contexto del bucle
            assistant_tc_payload = [
                {
                    "id": tc.id,
                    "type": "function",
                    "function": {"name": tc.name, "arguments": tc.arguments_json},
                }
                for tc in effective_tool_calls
            ]
            messages_payload.append(
                {
                    "role": "assistant",
                    "content": resp.content or "",
                    "tool_calls": assistant_tc_payload,
                }
            )

            for tc in effective_tool_calls:
                tool_result_dict, created_pending = self._dispatch_tool_call(
                    conversation_id=conv.id,
                    tool_call=tc,
                    cmd=cmd,
                )
                all_tool_calls_audit.append(
                    {
                        "id": tc.id,
                        "name": tc.name,
                        "permission": (
                            "write" if created_pending is not None else "read"
                        ),
                    }
                )
                if created_pending is not None:
                    pending_ops.append(created_pending)
                else:
                    read_tools_executed.append(tc.name)

                tool_json = json.dumps(tool_result_dict, ensure_ascii=False, default=str)
                messages_payload.append(
                    {
                        "role": "tool",
                        "tool_call_id": tc.id,
                        "name": tc.name,
                        "content": tool_json,
                    }
                )
                # Persistir traza tool auditable (oculta en vista limpia)
                with self._uow_factory() as uow:
                    uow.assisgo_repo.add_message(
                        MensajeConversacion(
                            id=None,
                            conversacion_id=conv.id,
                            rol=AssisGoMessageRole.TOOL,
                            contenido=tool_json[:4000],
                            tool_calls_json=json.dumps(
                                [{"id": tc.id, "name": tc.name}], ensure_ascii=False
                            ),
                        )
                    )
                    uow.commit()

        if not final_text:
            if pending_ops:
                titles = ", ".join(
                    str(op.preview.get("title") or op.tool_name) for op in pending_ops
                )
                final_text = (
                    f"Preparé la propuesta de confirmación ({titles}). "
                    "Revísala en la tarjeta y pulsa Confirmar para aplicarla o Cancelar para descartarla."
                )
            else:
                final_text = "Listo."

        # 6. Persistir respuesta final del asistente, vincular operaciones y comprimir historial si aplica
        tokens_turn = total_in + total_out
        with self._uow_factory() as uow:
            assistant_msg = uow.assisgo_repo.add_message(
                MensajeConversacion(
                    id=None,
                    conversacion_id=conv.id,
                    rol=AssisGoMessageRole.ASSISTANT,
                    contenido=final_text,
                    tool_calls_json=json.dumps(all_tool_calls_audit, ensure_ascii=False),
                    tokens_in=total_in,
                    tokens_out=total_out,
                    proveedor=last_provider,
                    modelo=last_model,
                )
            )
            linked_ops: list[OperacionAsistente] = []
            for op in pending_ops:
                op.mensaje_id = assistant_msg.id
                linked_ops.append(uow.assisgo_repo.update_operation(op))

            all_visible = uow.assisgo_repo.list_messages(
                conv.id, include_tool_messages=False, limit=200
            )
            conv.tokens_acumulados += tokens_turn
            conv.resumen_comprimido = self._context_builder.compress_older_messages(
                conv.resumen_comprimido, all_visible
            )
            conv = uow.assisgo_repo.update_conversation(conv)
            uow.commit()

        self._event_bus.publish(
            DomainEvent(
                name=ASSISGO_TURN_COMPLETED_EVENT,
                payload={
                    "conversation_id": conv.id,
                    "pending_count": len(linked_ops),
                    "tokens_used": tokens_turn,
                },
            )
        )

        return AssisGoTurnResult(
            conversation=conv,
            user_message=user_msg,
            assistant_message=assistant_msg,
            pending_operations=tuple(linked_ops),
            read_tools_executed=tuple(read_tools_executed),
            tokens_used=tokens_turn,
            cancelled=was_cancelled,
        )

    def _resolve_effective_tool_calls(
        self, resp: AIChatCompletionResponse
    ) -> tuple[AIToolCall, ...]:
        if resp.tool_calls:
            return resp.tool_calls
        if self._ai_service.is_eco_local_profile:
            eco_tc = parse_eco_json_tool_call(resp.content)
            if eco_tc is not None:
                return (eco_tc,)
        return ()

    def _dispatch_tool_call(
        self,
        *,
        conversation_id: int,
        tool_call: AIToolCall,
        cmd: SendAssisGoMessageCommand,
    ) -> tuple[dict[str, Any], OperacionAsistente | None]:
        try:
            raw_args = json.loads(tool_call.arguments_json or "{}")
            if not isinstance(raw_args, dict):
                raise DomainValidationError("Los argumentos de la herramienta deben ser un objeto JSON.")
        except (json.JSONDecodeError, DomainValidationError) as exc:
            return {"ok": False, "error": str(exc)}, None

        defn = self._tool_registry.get_definition(tool_call.name)
        if defn is None:
            return {"ok": False, "error": f"Herramienta desconocida: {tool_call.name}"}, None

        try:
            if defn.permission == AssisGoToolPermission.READ:
                result = self._tool_registry.execute_read_tool(
                    defn.name,
                    raw_args,
                    daily_load=cmd.daily_load,
                    timezone_name=cmd.timezone_name,
                    reference_now=cmd.reference_now,
                )
                with self._uow_factory() as uow:
                    uow.assisgo_repo.create_operation(
                        OperacionAsistente(
                            id=None,
                            conversacion_id=conversation_id,
                            mensaje_id=None,
                            tool_name=defn.name,
                            tipo_permiso=AssisGoToolPermission.READ,
                            parametros=raw_args,
                            preview={},
                            state_fingerprint="",
                            expires_at=None,
                            estado=AssisGoOperationStatus.EXECUTED,
                            resultado={"ok": True},
                            confirmado_at=datetime.now(UTC),
                        )
                    )
                    uow.commit()
                return {"ok": True, "data": result}, None

            # Herramienta de escritura: NUNCA muta BD aqui; crea propuesta confirmable + anti-stale
            proposal = self._tool_registry.prepare_write_tool(
                defn.name,
                raw_args,
                daily_load=cmd.daily_load,
                timezone_name=cmd.timezone_name,
                reference_now=cmd.reference_now,
            )
            with self._uow_factory() as uow:
                op = uow.assisgo_repo.create_operation(
                    OperacionAsistente(
                        id=None,
                        conversacion_id=conversation_id,
                        mensaje_id=None,
                        tool_name=proposal.tool_name,
                        tipo_permiso=AssisGoToolPermission.WRITE,
                        parametros=proposal.validated_params,
                        preview=proposal.preview,
                        state_fingerprint=proposal.state_fingerprint,
                        expires_at=proposal.expires_at,
                        estado=AssisGoOperationStatus.PENDING_CONFIRMATION,
                    )
                )
                uow.commit()
            return (
                {
                    "ok": True,
                    "status": "PENDING_CONFIRMATION",
                    "operation_id": op.id,
                    "preview": proposal.preview,
                    "note": (
                        "La acción NO se ha ejecutado aún. Informa brevemente al usuario que "
                        "revise la tarjeta de confirmación y pulse Confirmar para aplicarla."
                    ),
                },
                op,
            )
        except NexoraError as exc:
            return {"ok": False, "error": str(exc)}, None
