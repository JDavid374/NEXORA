"""Pruebas E2E de integracion de Fase 7 (NEXORA AssisGo).

Cubre:
- Bloqueo guiado con IA desactivada y aviso de consumo unico (`usage_notice_acknowledged`).
- Ejecucion libre de herramientas de lectura (datos reales de SQLite, Zero-Leak Sync).
- Escritura con tarjeta preview obligatoria: cero mutaciones antes de confirmar, rechazo sin
  mutaciones, confirmacion atomica en SQLite y proteccion anti-stale (`EXPIRED_STALE`) por
  cambio de estado y por TTL vencido + regeneracion de preview.
- Contexto implicito `context_ref` invisible al historial visible del chat.
- Fallback JSON estructurado del perfil local Eco 0.5B.
- Aislamiento de presupuesto mensual Cloud vs IA Local (AUD4-F04).
- Streaming SSE real en `OpenAICompatibleAIProvider.chat_with_tools` + cancelacion cooperativa.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import httpx
import pytest

from nexora.application.dto.assisgo_dto import (
    ConfirmAssisGoOperationCommand,
    SendAssisGoMessageCommand,
)
from nexora.application.dto.calendar_dto import DailyLoadSettingsSnapshot
from nexora.application.dto.sync_dto import AddIcsSubscriptionCommand
from nexora.application.dto.tasks_dto import CreateActivityCommand, UpdateActivityCommand
from nexora.application.ports.ai_provider_port import (
    AIChatCompletionResponse,
    AIProviderCallConfig,
    AITokenAccounting,
    AIToolCall,
)
from nexora.application.use_cases.assisgo.execute_assisgo_turn import ExecuteAssisGoTurnUseCase
from nexora.bootstrap import build_app_container
from nexora.domain.entities.assisgo import AssisGoContextRef
from nexora.domain.enums.domain_enums import (
    AIMode,
    AssisGoOperationStatus,
    CloudAIProvider,
    LocalRamProfile,
    TaskCategory,
    TaskPriority,
    TaskStatus,
)
from nexora.infrastructure.ai.ai_orchestrator import IntelligenceAIService
from nexora.infrastructure.ai.local_sidecar_manager import LOCAL_MODEL_CATALOG
from nexora.infrastructure.ai.openai_compatible_provider import OpenAICompatibleAIProvider
from nexora.infrastructure.ai.token_budget_guard import TokenBudgetExceededError


class _ScriptedAssisGoAIService:
    """Fake determinista de AssisGoAIServicePort para probar flujos de tool-calling E2E."""

    def __init__(
        self,
        responses: list[AIChatCompletionResponse],
        *,
        ai_enabled: bool = True,
        mode: AIMode = AIMode.CLOUD,
        eco_local: bool = False,
        needs_notice: bool = False,
    ) -> None:
        self._responses = list(responses)
        self._ai_enabled = ai_enabled
        self._mode = mode
        self._eco_local = eco_local
        self._needs_notice = needs_notice
        self.received_messages: list[list[dict[str, Any]]] = []
        self.call_count = 0

    @property
    def ai_enabled(self) -> bool:
        return self._ai_enabled

    @property
    def mode(self) -> AIMode:
        return self._mode

    @property
    def is_eco_local_profile(self) -> bool:
        return self._eco_local

    @property
    def active_provider_label(self) -> str:
        return "Fake Provider"

    @property
    def active_model_name(self) -> str:
        return "fake-model-1"

    def needs_usage_notice(self) -> bool:
        return self._needs_notice

    def usage_notice_message(self) -> str:
        return "Aviso de prueba de consumo de IA."

    def acknowledge_usage_notice(self) -> None:
        self._needs_notice = False

    def get_effective_system_prompt(self) -> str:
        return "Eres AssisGo de prueba."

    def chat_turn_step(
        self,
        *,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        max_tokens: int = 900,
        stream: bool = True,
        on_text_chunk: Callable[[str], None] | None = None,
        cancel_check: Callable[[], bool] | None = None,
    ) -> tuple[AIChatCompletionResponse, str, str]:
        self.call_count += 1
        self.received_messages.append([dict(m) for m in messages])
        resp = self._responses.pop(0)
        if resp.content and on_text_chunk is not None:
            on_text_chunk(resp.content)
        return resp, "fake_cloud", "fake-model-1"


def test_assisgo_blocks_when_ai_disabled_and_requires_usage_notice_once(tmp_path: Path) -> None:
    """Si IA esta desactivada bloquea limpiamente; si esta activa pide aviso unico antes del 1er turno."""
    container = build_app_container(
        config_dir_override=tmp_path / "cfg",
        data_dir_override=tmp_path / "data",
    )
    try:
        # 1. Por defecto mode == disabled
        res_disabled = container.execute_assisgo_turn_uc.execute(
            SendAssisGoMessageCommand(user_message="¿Qué tareas tengo hoy?")
        )
        assert res_disabled.conversation is None
        assert "IA activa" in res_disabled.blocked_reason

        # 2. Con IA activa pero usage_notice_acknowledged=False
        fake_ai = _ScriptedAssisGoAIService(
            responses=[
                AIChatCompletionResponse(
                    content="No tienes tareas pendientes.",
                    usage=AITokenAccounting(prompt_tokens=20, completion_tokens=10, total_tokens=30),
                )
            ],
            needs_notice=True,
        )
        uc = ExecuteAssisGoTurnUseCase(
            uow_factory=container.create_uow,
            ai_service=fake_ai,
            context_builder=container.execute_assisgo_turn_uc._context_builder,
            tool_registry=container.execute_assisgo_turn_uc._tool_registry,
            event_bus=container.event_bus,
        )
        res_notice = uc.execute(SendAssisGoMessageCommand(user_message="Hola"))
        assert res_notice.needs_usage_notice is True
        assert fake_ai.call_count == 0

        # Tras aceptar el aviso, el turno ejecuta normalmente
        fake_ai.acknowledge_usage_notice()
        res_ok = uc.execute(SendAssisGoMessageCommand(user_message="Hola"))
        assert res_ok.needs_usage_notice is False
        assert res_ok.assistant_message is not None
        assert "No tienes tareas" in res_ok.assistant_message.contenido
        assert fake_ai.call_count == 1
    finally:
        container.shutdown()


def test_assisgo_read_tools_and_zero_leak_sync_status(tmp_path: Path) -> None:
    """Herramientas de lectura consultan datos reales de SQLite sin exponer secretos ICS."""
    container = build_app_container(
        config_dir_override=tmp_path / "cfg",
        data_dir_override=tmp_path / "data",
    )
    try:
        container.manage_activities_uc.create_activity(
            CreateActivityCommand(
                nombre="Proyecto Final Redes",
                fecha_entrega=date(2026, 12, 24),
                hora_entrega=time(18, 0),
                categoria=TaskCategory.PROYECTO,
                prioridad=TaskPriority.HIGH,
            )
        )
        secret_token = "private-supersecret-token-998877"
        container.manage_ics_subscriptions_uc.add_subscription(
            AddIcsSubscriptionCommand(
                nombre="Calendario Personal",
                url=f"https://calendar.google.com/calendar/ical/user%40gmail.com/{secret_token}/basic.ics",
            )
        )

        fake_ai = _ScriptedAssisGoAIService(
            responses=[
                AIChatCompletionResponse(
                    tool_calls=(
                        AIToolCall(id="tc_1", name="get_current_datetime", arguments_json="{}"),
                        AIToolCall(id="tc_2", name="get_pending_activities", arguments_json="{}"),
                        AIToolCall(id="tc_3", name="get_sync_status", arguments_json="{}"),
                    ),
                    usage=AITokenAccounting(prompt_tokens=40, completion_tokens=20, total_tokens=60),
                ),
                AIChatCompletionResponse(
                    content="Tienes pendiente Proyecto Final Redes para el 24 de diciembre y 1 suscripción Sync activa.",
                    usage=AITokenAccounting(prompt_tokens=80, completion_tokens=25, total_tokens=105),
                ),
            ]
        )
        uc = ExecuteAssisGoTurnUseCase(
            uow_factory=container.create_uow,
            ai_service=fake_ai,
            context_builder=container.execute_assisgo_turn_uc._context_builder,
            tool_registry=container.execute_assisgo_turn_uc._tool_registry,
            event_bus=container.event_bus,
        )

        streamed: list[str] = []
        res = uc.execute(
            SendAssisGoMessageCommand(
                user_message="¿Qué tengo pendiente y cómo está Sync?",
                reference_now=datetime(2026, 12, 21, 10, 0, tzinfo=ZoneInfo("America/Bogota")),
            ),
            on_text_chunk=streamed.append,
        )
        assert res.read_tools_executed == (
            "get_current_datetime",
            "get_pending_activities",
            "get_sync_status",
        )
        assert res.pending_operations == ()
        assert res.tokens_used == 165
        assert "".join(streamed) == res.assistant_message.contenido

        # Verificar que el tool message enviado al LLM contiene datos reales y CERO secreto ICS
        second_call_msgs = fake_ai.received_messages[1]
        tool_msgs = [m["content"] for m in second_call_msgs if m.get("role") == "tool"]
        joined_tools = "\n".join(tool_msgs)
        assert "Proyecto Final Redes" in joined_tools
        assert "Calendario Personal" in joined_tools
        assert secret_token not in joined_tools
    finally:
        container.shutdown()


def test_assisgo_write_confirmation_reject_and_anti_stale_protection(tmp_path: Path) -> None:
    """Toda escritura exige confirmacion explicita, no muta antes, y bloquea EXPIRED_STALE."""
    container = build_app_container(
        config_dir_override=tmp_path / "cfg",
        data_dir_override=tmp_path / "data",
    )
    try:
        ref_now = datetime(2026, 12, 21, 10, 0, tzinfo=ZoneInfo("America/Bogota"))
        fake_ai = _ScriptedAssisGoAIService(
            responses=[
                # Turno 1: preparar creacion de actividad
                AIChatCompletionResponse(
                    tool_calls=(
                        AIToolCall(
                            id="w_1",
                            name="prepare_create_activity",
                            arguments_json=json.dumps(
                                {
                                    "nombre": "Laboratorio SQL",
                                    "fecha_entrega": "2026-12-27",
                                    "hora_entrega": "20:00",
                                    "categoria": "taller",
                                    "prioridad": "alta",
                                    "tiempo_estimado_min": 120,
                                }
                            ),
                        ),
                    ),
                    usage=AITokenAccounting(prompt_tokens=30, completion_tokens=20, total_tokens=50),
                ),
                AIChatCompletionResponse(
                    content="Preparé la tarjeta para registrar Laboratorio SQL. Confírmala cuando estés listo.",
                    usage=AITokenAccounting(prompt_tokens=50, completion_tokens=15, total_tokens=65),
                ),
            ]
        )
        uc = ExecuteAssisGoTurnUseCase(
            uow_factory=container.create_uow,
            ai_service=fake_ai,
            context_builder=container.execute_assisgo_turn_uc._context_builder,
            tool_registry=container.execute_assisgo_turn_uc._tool_registry,
            event_bus=container.event_bus,
        )

        # 1. Al ejecutar el turno NO debe existir ninguna actividad creada en SQLite
        turn1 = uc.execute(
            SendAssisGoMessageCommand(
                user_message="Registra un taller llamado Laboratorio SQL para el 27 de diciembre",
                reference_now=ref_now,
            )
        )
        assert len(turn1.pending_operations) == 1
        op_create = turn1.pending_operations[0]
        assert op_create.id is not None
        assert op_create.estado == AssisGoOperationStatus.PENDING_CONFIRMATION
        assert op_create.state_fingerprint != ""
        assert container.manage_activities_uc.list_activities() == []

        # 2. Confirmar ejecuta realmente CreateActivityUseCase en SQLite
        conf_res = container.confirm_assisgo_op_uc.confirm(
            ConfirmAssisGoOperationCommand(
                operation_id=op_create.id,
                reference_now=ref_now + timedelta(minutes=2),
            )
        )
        assert conf_res.executed is True
        assert conf_res.operation.estado == AssisGoOperationStatus.CONFIRMED
        acts = container.manage_activities_uc.list_activities()
        assert len(acts) == 1
        act_id = acts[0].id
        assert act_id is not None
        assert acts[0].nombre == "Laboratorio SQL"

        # 3. Preparar edicion de actividad y simular mutacion externa ANTES de confirmar -> EXPIRED_STALE
        fake_ai_edit = _ScriptedAssisGoAIService(
            responses=[
                AIChatCompletionResponse(
                    tool_calls=(
                        AIToolCall(
                            id="w_2",
                            name="prepare_edit_activity",
                            arguments_json=json.dumps(
                                {"activity_id": act_id, "nombre": "Laboratorio SQL Avanzado"}
                            ),
                        ),
                    ),
                ),
                AIChatCompletionResponse(content="Revisa el cambio de nombre en la tarjeta."),
            ]
        )
        uc_edit = ExecuteAssisGoTurnUseCase(
            uow_factory=container.create_uow,
            ai_service=fake_ai_edit,
            context_builder=container.execute_assisgo_turn_uc._context_builder,
            tool_registry=container.execute_assisgo_turn_uc._tool_registry,
            event_bus=container.event_bus,
        )
        turn2 = uc_edit.execute(
            SendAssisGoMessageCommand(
                conversation_id=turn1.conversation.id if turn1.conversation else None,
                user_message="Renombra Laboratorio SQL a Laboratorio SQL Avanzado",
                reference_now=ref_now,
            )
        )
        op_edit = turn2.pending_operations[0]
        assert op_edit.id is not None

        # Mutacion externa sobre la actividad antes de confirmar
        container.manage_activities_uc.update_activity(
            UpdateActivityCommand(
                activity_id=act_id,
                nombre="Laboratorio SQL Editado Manualmente",
                fecha_entrega=date(2026, 12, 28),
                categoria=TaskCategory.TALLER,
                prioridad=TaskPriority.CRITICAL,
            )
        )

        # Intentar confirmar la tarjeta obsoleta -> EXPIRED_STALE y CERO mutaciones
        stale_res = container.confirm_assisgo_op_uc.confirm(
            ConfirmAssisGoOperationCommand(
                operation_id=op_edit.id,
                reference_now=ref_now + timedelta(minutes=1),
            )
        )
        assert stale_res.executed is False
        assert stale_res.stale_or_expired is True
        assert stale_res.operation.estado == AssisGoOperationStatus.EXPIRED_STALE
        reloaded = container.manage_activities_uc.get_activity(act_id)
        assert reloaded is not None
        assert reloaded.nombre == "Laboratorio SQL Editado Manualmente"

        # Regenerar preview sobre estado fresco y confirmar ahora si debe funcionar
        regen_op = container.confirm_assisgo_op_uc.regenerate_preview(
            op_edit.id,
            daily_load=DailyLoadSettingsSnapshot(),
            timezone_name="America/Bogota",
            reference_now=ref_now + timedelta(minutes=3),
        )
        assert regen_op.id is not None
        assert regen_op.state_fingerprint != op_edit.state_fingerprint

        # Probar TTL vencido (pasados > 15 min) -> EXPIRED_STALE sin mutar
        ttl_res = container.confirm_assisgo_op_uc.confirm(
            ConfirmAssisGoOperationCommand(
                operation_id=regen_op.id,
                reference_now=ref_now + timedelta(minutes=30),
            )
        )
        assert ttl_res.executed is False
        assert ttl_res.stale_or_expired is True
        assert ttl_res.operation.estado == AssisGoOperationStatus.EXPIRED_STALE

        # Probar rechazo explicito -> REJECTED sin mutar
        regen_op2 = container.confirm_assisgo_op_uc.regenerate_preview(
            op_edit.id,
            daily_load=DailyLoadSettingsSnapshot(),
            timezone_name="America/Bogota",
            reference_now=ref_now + timedelta(minutes=31),
        )
        assert regen_op2.id is not None
        rejected = container.confirm_assisgo_op_uc.reject(regen_op2.id)
        assert rejected.estado == AssisGoOperationStatus.REJECTED
        reloaded2 = container.manage_activities_uc.get_activity(act_id)
        assert reloaded2 is not None
        assert reloaded2.nombre == "Laboratorio SQL Editado Manualmente"
        assert reloaded2.estado == TaskStatus.PENDING
    finally:
        container.shutdown()


def test_assisgo_context_ref_invisible_in_visible_chat_and_eco_json_fallback(
    tmp_path: Path,
) -> None:
    """context_ref no contamina mensajes visibles y Eco 0.5B despacha tool_call JSON."""
    container = build_app_container(
        config_dir_override=tmp_path / "cfg",
        data_dir_override=tmp_path / "data",
    )
    try:
        act = container.manage_activities_uc.create_activity(
            CreateActivityCommand(
                nombre="Ensayo Ética Profesional",
                fecha_entrega=date(2026, 12, 25),
                hora_entrega=time(16, 0),
                objetivos="Analizar dilema ético en IA",
            )
        )
        assert act.id is not None

        fake_eco_ai = _ScriptedAssisGoAIService(
            responses=[
                # Eco 0.5B emite tool_call en contenido JSON sin tool_calls nativos
                AIChatCompletionResponse(
                    content='{"tool_call": {"name": "get_current_datetime", "arguments": {}}}',
                    tool_calls=(),
                ),
                AIChatCompletionResponse(
                    content="Debes entregar el Ensayo Ética Profesional el 25 de diciembre a las 16:00.",
                ),
            ],
            mode=AIMode.LOCAL_SIDECAR,
            eco_local=True,
        )
        uc = ExecuteAssisGoTurnUseCase(
            uow_factory=container.create_uow,
            ai_service=fake_eco_ai,
            context_builder=container.execute_assisgo_turn_uc._context_builder,
            tool_registry=container.execute_assisgo_turn_uc._tool_registry,
            event_bus=container.event_bus,
        )

        res = uc.execute(
            SendAssisGoMessageCommand(
                user_message="¿A qué hora se entrega?",
                context_ref=AssisGoContextRef(
                    entidad_tipo="actividad",
                    entidad_id=act.id,
                    titulo=act.nombre,
                    horario_o_entrega="2026-12-25 16:00",
                ),
                reference_now=datetime(2026, 12, 21, 9, 0, tzinfo=ZoneInfo("America/Bogota")),
            )
        )
        assert res.read_tools_executed == ("get_current_datetime",)
        assert res.conversation is not None and res.conversation.id is not None

        # El historial visible SOLO tiene el mensaje limpio del usuario + respuesta asistente
        detail = container.manage_assisgo_convs_uc.get_conversation_detail(res.conversation.id)
        assert detail is not None
        assert [m.contenido for m in detail.messages] == [
            "¿A qué hora se entrega?",
            "Debes entregar el Ensayo Ética Profesional el 25 de diciembre a las 16:00.",
        ]
        # Pero el LLM SI recibio la actividad contextualizada internamente
        first_system = fake_eco_ai.received_messages[0][0]["content"]
        assert "Ensayo Ética Profesional" in first_system
        assert "Analizar dilema ético en IA" in first_system
    finally:
        container.shutdown()


def test_openai_compatible_provider_sse_streaming_and_cancellation() -> None:
    """Verifica streaming SSE real (chunks + tool_calls incrementales + usage + cancelacion)."""
    sse_payload = (
        'data: {"choices":[{"delta":{"content":"Hola "},"finish_reason":null}]}\n\n'
        'data: {"choices":[{"delta":{"content":"estudiante"},"finish_reason":null}]}\n\n'
        'data: {"choices":[{"delta":{"tool_calls":[{"index":0,"id":"call_99","function":{"name":"get_pending","arguments":"{\\"lim"}}]},"finish_reason":null}]}\n\n'
        'data: {"choices":[{"delta":{"tool_calls":[{"index":0,"function":{"name":"_activities","arguments":"it\\":5}"}}]},"finish_reason":"tool_calls"}]}\n\n'
        'data: {"choices":[],"usage":{"prompt_tokens":12,"completion_tokens":8,"total_tokens":20}}\n\n'
        "data: [DONE]\n\n"
    )

    def _handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path.endswith("/chat/completions")
        return httpx.Response(
            200,
            headers={"content-type": "text/event-stream; charset=utf-8"},
            content=sse_payload.encode("utf-8"),
        )

    provider = OpenAICompatibleAIProvider(transport=httpx.MockTransport(_handler))
    cfg = AIProviderCallConfig(
        mode=AIMode.CLOUD,
        provider_id="openai",
        base_url="https://api.openai.com/v1",
        model="gpt-4o-mini",
        api_key="sk-test-token-1234567890",
    )
    chunks: list[str] = []
    resp = provider.chat_with_tools(
        cfg,
        messages=[{"role": "user", "content": "hola"}],
        stream=True,
        on_text_chunk=chunks.append,
    )
    assert chunks == ["Hola ", "estudiante"]
    assert resp.content == "Hola estudiante"
    assert len(resp.tool_calls) == 1
    assert resp.tool_calls[0].id == "call_99"
    assert resp.tool_calls[0].name == "get_pending_activities"
    assert resp.tool_calls[0].arguments_json == '{"limit":5}'
    assert resp.usage.total_tokens == 20
    assert resp.cancelled is False

    # Cancelacion cooperativa tras primer chunk
    seen_cancel: list[str] = []
    resp_cancel = provider.chat_with_tools(
        cfg,
        messages=[{"role": "user", "content": "hola"}],
        stream=True,
        on_text_chunk=seen_cancel.append,
        cancel_check=lambda: len(seen_cancel) >= 1,
    )
    assert resp_cancel.cancelled is True
    assert seen_cancel == ["Hola "]


def test_assisgo_cloud_budget_exhaustion_does_not_block_local_sidecar(tmp_path: Path) -> None:
    """AUD4-F04 aplicado a Fase 7: cuota Cloud agotada bloquea Cloud pero NO IA Local."""
    container = build_app_container(
        config_dir_override=tmp_path / "cfg",
        data_dir_override=tmp_path / "data",
    )
    try:
        ai_svc: IntelligenceAIService = container.ai_service
        ai_svc.update_governance_settings(monthly_token_limit=1000)

        # Agotar presupuesto mensual Cloud
        ai_svc._budget_guard.record_usage(
            modo=AIMode.CLOUD.value,
            proveedor="openai",
            modelo="gpt-4o-mini",
            operacion="assisgo_chat_turn",
            prompt_tokens=600,
            completion_tokens=450,
            total_tokens=1050,
        )

        # Configurar Cloud y verificar bloqueo por presupuesto
        container.credential_store.set_secret("ai.cloud.openai.api_key", "sk-dummy-1234567890")
        container.config.intelligence.mode = AIMode.CLOUD
        container.config.intelligence.cloud_provider = CloudAIProvider.OPENAI
        container.config.intelligence.cloud_model = "gpt-4o-mini"
        container.config.intelligence.usage_notice_acknowledged = True
        container.config_manager.save(container.config)

        with pytest.raises(TokenBudgetExceededError):
            ai_svc.chat_turn_step(
                messages=[{"role": "user", "content": "hola"}],
                stream=False,
            )

        # Cambiar a Local Sidecar simulado -> NO debe bloquearse por la cuota Cloud agotada
        spec = LOCAL_MODEL_CATALOG[LocalRamProfile.ECO]
        bin_path = container.local_sidecar.binary_path()
        bin_path.parent.mkdir(parents=True, exist_ok=True)
        bin_path.write_bytes(b"MZ")
        gguf_path = container.paths.ai_models_dir / "models" / spec.filename
        gguf_path.parent.mkdir(parents=True, exist_ok=True)
        gguf_path.write_bytes(b"GGUF" + b"\x00" * 16)

        container.config.intelligence.mode = AIMode.LOCAL_SIDECAR
        container.config.intelligence.local_ram_profile = LocalRamProfile.ECO
        container.config.intelligence.usage_notice_acknowledged = True
        container.config_manager.save(container.config)

        # Mockear ensure_running + provider HTTP local
        def _fake_local_handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(
                200,
                json={
                    "choices": [
                        {"message": {"content": "Respuesta local libre de cuota Cloud"}, "finish_reason": "stop"}
                    ],
                    "usage": {"prompt_tokens": 10, "completion_tokens": 8, "total_tokens": 18},
                },
            )

        ai_svc._provider = OpenAICompatibleAIProvider(
            transport=httpx.MockTransport(_fake_local_handler)
        )
        ai_svc._local_sidecar.ensure_running = lambda **_kw: (  # type: ignore[method-assign]
            "http://127.0.0.1:41234/v1",
            spec.model_id,
        )
        resp, prov, _model = ai_svc.chat_turn_step(
            messages=[{"role": "user", "content": "hola local"}],
            stream=False,
        )
        assert prov == "local_sidecar"
        assert "libre de cuota Cloud" in resp.content
    finally:
        container.shutdown()


@pytest.mark.parametrize(
    ("status_code", "body", "headers", "expected_code", "expected_snippet"),
    [
        (
            400,
            {"error": {"message": "request (5000 tokens) exceeds the available context size (4096 tokens)"}},
            {},
            "AI_CONTEXT_EXCEEDED",
            "límite de contexto",
        ),
        (401, {"error": {"message": "Invalid API key"}}, {}, "AI_UNAUTHORIZED", "API Key inválida"),
        (402, {"error": {"message": "Insufficient credits"}}, {}, "AI_PAYMENT_REQUIRED", "Saldo agotado"),
        (403, {"error": {"message": "Region not supported"}}, {}, "AI_FORBIDDEN", "Acceso bloqueado"),
        (404, {"error": {"message": "model_not_found"}}, {}, "AI_MODEL_NOT_FOUND", "no existe"),
        (408, {"error": {"message": "Request timeout"}}, {}, "AI_TIMEOUT", "tardó demasiado"),
        (413, {"error": {"message": "Payload too large"}}, {}, "AI_PAYLOAD_TOO_LARGE", "tamaño máximo"),
        (422, {"error": {"message": "Invalid parameter"}}, {}, "AI_UNPROCESSABLE_ENTITY", "no soporta"),
        (
            429,
            {"error": {"message": "Rate limit reached"}},
            {"Retry-After": "12"},
            "AI_RATE_LIMITED",
            "~12 s",
        ),
        (
            429,
            {"error": {"code": "credit_balance_exhausted", "message": "No credits left"}},
            {},
            "AI_QUOTA_EXHAUSTED",
            "Cuota diaria o saldo",
        ),
        (500, {"error": {"message": "Internal error"}}, {}, "AI_SERVER_UNAVAILABLE", "HTTP 500"),
        (502, {"error": {"message": "Bad gateway"}}, {}, "AI_SERVER_UNAVAILABLE", "HTTP 502"),
        (503, {"error": {"message": "Service overloaded"}}, {}, "AI_SERVER_UNAVAILABLE", "HTTP 503"),
        (504, {"error": {"message": "Gateway timeout"}}, {}, "AI_TIMEOUT", "HTTP 504"),
    ],
)
def test_openai_compatible_provider_maps_all_documented_api_errors(
    status_code: int,
    body: dict[str, Any],
    headers: dict[str, str],
    expected_code: str,
    expected_snippet: str,
) -> None:
    """Verifica el mapeo oficial de todos los codigos HTTP (400..504) y Retry-After."""
    from nexora.infrastructure.ai.openai_compatible_provider import AIProviderError

    def _handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(status_code, json=body, headers=headers)

    provider = OpenAICompatibleAIProvider(transport=httpx.MockTransport(_handler))
    cfg = AIProviderCallConfig(
        mode=AIMode.CLOUD,
        provider_id="gemini",
        base_url="https://generativelanguage.googleapis.com/v1beta/openai",
        model="gemini-2.5-flash",
        api_key="AIzaDummyKeyForTest12345",
    )
    with pytest.raises(AIProviderError) as exc_info:
        provider.chat_with_tools(cfg, messages=[{"role": "user", "content": "hola"}], stream=True)
    assert exc_info.value.code == expected_code
    assert expected_snippet in str(exc_info.value)
    assert "AIzaDummyKeyForTest12345" not in str(exc_info.value)


def test_openai_compatible_provider_handles_embedded_200_error_and_connect_error() -> None:
    """Verifica deteccion de error embebido en 200 OK (OpenRouter) y fallo sin internet (ConnectError)."""
    from nexora.infrastructure.ai.openai_compatible_provider import AIProviderError

    cfg = AIProviderCallConfig(
        mode=AIMode.CLOUD,
        provider_id="openrouter",
        base_url="https://openrouter.ai/api/v1",
        model="openai/gpt-4o-mini",
        api_key="sk-or-v1-dummy-secret-99999",
    )

    # 1. Error embebido en HTTP 200 OK (OpenRouter upstream)
    def _embedded_handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={"error": {"code": 502, "message": "Upstream provider crashed"}},
        )

    provider_emb = OpenAICompatibleAIProvider(transport=httpx.MockTransport(_embedded_handler))
    with pytest.raises(AIProviderError) as exc_emb:
        provider_emb.chat_with_tools(cfg, messages=[{"role": "user", "content": "hola"}], stream=False)
    assert exc_emb.value.code == "AI_SERVER_UNAVAILABLE"

    # 2. Sin red (ConnectError)
    def _offline_handler(_request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("Network unreachable")

    provider_off = OpenAICompatibleAIProvider(transport=httpx.MockTransport(_offline_handler))
    with pytest.raises(AIProviderError) as exc_off:
        provider_off.chat_with_tools(cfg, messages=[{"role": "user", "content": "hola"}], stream=True)
    assert exc_off.value.code == "AI_NO_NETWORK"
    assert "Sin conexión a internet" in str(exc_off.value)


# =============================================================================
# PRUEBAS OBLIGATORIAS AUDITORÍA 5 (Atomicidad, Idempotencia, Anti-Stale, Historial, Eco Stream)
# =============================================================================


def test_audit5_concurrent_confirmations_execute_exactly_once(tmp_path: Path) -> None:
    """Auditoria 5 (#1): dos confirmaciones simultaneas ejecutan exactamente UNA mutacion."""
    import threading

    container = build_app_container(
        config_dir_override=tmp_path / "cfg",
        data_dir_override=tmp_path / "data",
    )
    try:
        ref_now = datetime(2026, 12, 24, 10, 0, tzinfo=ZoneInfo("America/Bogota"))
        proposal = container.execute_assisgo_turn_uc._tool_registry.prepare_write_tool(
            "prepare_create_activity",
            {
                "nombre": "Actividad Concurrente Única",
                "fecha_entrega": "2026-12-29",
                "categoria": "taller",
                "prioridad": "alta",
                "tiempo_estimado_min": 90,
            },
            daily_load=DailyLoadSettingsSnapshot(),
            timezone_name="America/Bogota",
            reference_now=ref_now,
        )
        with container.create_uow() as uow:
            uid = uow.assisgo_repo.get_default_user_id()
            from nexora.domain.entities.assisgo import Conversacion, OperacionAsistente
            from nexora.domain.enums.domain_enums import AssisGoToolPermission

            conv = uow.assisgo_repo.create_conversation(
                Conversacion(id=None, usuario_id=uid, titulo="Concurrencia")
            )
            assert conv.id is not None
            op = uow.assisgo_repo.create_operation(
                OperacionAsistente(
                    id=None,
                    conversacion_id=conv.id,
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
        assert op.id is not None

        barrier = threading.Barrier(2)
        results: list[Any] = []
        errors: list[Exception] = []

        def _worker() -> None:
            try:
                barrier.wait(timeout=5.0)
                res = container.confirm_assisgo_op_uc.confirm(
                    ConfirmAssisGoOperationCommand(
                        operation_id=op.id,
                        reference_now=ref_now + timedelta(minutes=1),
                    )
                )
                results.append(res)
            except Exception as exc:
                errors.append(exc)

        t1 = threading.Thread(target=_worker)
        t2 = threading.Thread(target=_worker)
        t1.start()
        t2.start()
        t1.join(timeout=10.0)
        t2.join(timeout=10.0)

        assert errors == []
        assert len(results) == 2
        executed_count = sum(1 for r in results if r.executed)
        assert executed_count == 1
        assert len(container.manage_activities_uc.list_activities()) == 1

        # Re-confirmar una operacion ya confirmada nunca vuelve a ejecutar
        third = container.confirm_assisgo_op_uc.confirm(
            ConfirmAssisGoOperationCommand(
                operation_id=op.id,
                reference_now=ref_now + timedelta(minutes=2),
            )
        )
        assert third.executed is False
        assert len(container.manage_activities_uc.list_activities()) == 1
    finally:
        container.shutdown()


def test_audit5_interrupted_execution_never_duplicates_and_recovers_safely(tmp_path: Path) -> None:
    """Auditoria 5 (#2): interrupcion tras aplicar escritura y antes de marcar confirmed no duplica."""
    container = build_app_container(
        config_dir_override=tmp_path / "cfg",
        data_dir_override=tmp_path / "data",
    )
    try:
        ref_now = datetime(2026, 12, 24, 10, 0, tzinfo=ZoneInfo("America/Bogota"))
        proposal = container.execute_assisgo_turn_uc._tool_registry.prepare_write_tool(
            "prepare_create_activity",
            {
                "nombre": "Actividad Interrumpida",
                "fecha_entrega": "2026-12-30",
                "categoria": "proyecto",
                "prioridad": "alta",
                "tiempo_estimado_min": 120,
            },
            daily_load=DailyLoadSettingsSnapshot(),
            timezone_name="America/Bogota",
            reference_now=ref_now,
        )
        with container.create_uow() as uow:
            uid = uow.assisgo_repo.get_default_user_id()
            from nexora.domain.entities.assisgo import Conversacion, OperacionAsistente
            from nexora.domain.enums.domain_enums import AssisGoToolPermission

            conv = uow.assisgo_repo.create_conversation(
                Conversacion(id=None, usuario_id=uid, titulo="Interrupcion")
            )
            assert conv.id is not None
            op = uow.assisgo_repo.create_operation(
                OperacionAsistente(
                    id=None,
                    conversacion_id=conv.id,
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
        assert op.id is not None

        # Simular reclamacion atomica + mutacion aplicada + caida abrupta ANTES de marcar confirmed
        with container.create_uow() as uow:
            claimed = uow.assisgo_repo.claim_operation_for_execution(
                op.id,
                expected_fingerprint=op.state_fingerprint,
                now_utc=ref_now,
            )
            assert claimed is not None
            uow.commit()
        container.execute_assisgo_turn_uc._tool_registry.execute_confirmed_write(
            op.tool_name,
            op.parametros,
            daily_load=DailyLoadSettingsSnapshot(),
            margin_table=container.confirm_assisgo_op_uc._tool_registry._build_what_if_request
            and __import__(
                "nexora.domain.entities.tasks", fromlist=["MarginPolicyTable"]
            ).MarginPolicyTable(),
            timezone_name="America/Bogota",
            reference_now=ref_now,
            operation_id=op.id,
            idempotency_key=claimed.idempotency_key,
            pre_state=dict(op.preview),
        )
        assert len(container.manage_activities_uc.list_activities()) == 1

        # Reintento de confirmacion mientras esta en `executing`: NO debe ejecutar segunda mutacion
        retry = container.confirm_assisgo_op_uc.confirm(
            ConfirmAssisGoOperationCommand(
                operation_id=op.id,
                reference_now=ref_now + timedelta(minutes=1),
            )
        )
        assert retry.executed is False
        assert retry.operation.estado == AssisGoOperationStatus.EXECUTING
        assert len(container.manage_activities_uc.list_activities()) == 1

        # Recuperacion al reiniciar: detecta que la escritura ya se aplico y reconcilia a CONFIRMED sin duplicar
        recovered = container.confirm_assisgo_op_uc.recover_interrupted_operations(
            daily_load=DailyLoadSettingsSnapshot(),
            timezone_name="America/Bogota",
            startup=True,
        )
        assert len(recovered) == 1
        assert recovered[0].estado == AssisGoOperationStatus.CONFIRMED
        assert recovered[0].resultado.get("recovered_after_interruption") is True
        assert len(container.manage_activities_uc.list_activities()) == 1
    finally:
        container.shutdown()


def test_audit5_regenerate_restrictions_and_empty_fingerprint_rejection(tmp_path: Path) -> None:
    """Auditoria 5 (#3 y #5): regeneracion restringida a expired_stale y rechazo de fingerprint vacio."""
    from nexora.domain.entities.assisgo import Conversacion, OperacionAsistente
    from nexora.domain.enums.domain_enums import AssisGoToolPermission
    from nexora.domain.exceptions.errors import DomainValidationError

    container = build_app_container(
        config_dir_override=tmp_path / "cfg",
        data_dir_override=tmp_path / "data",
    )
    try:
        ref_now = datetime(2026, 12, 24, 10, 0, tzinfo=ZoneInfo("America/Bogota"))
        proposal = container.execute_assisgo_turn_uc._tool_registry.prepare_write_tool(
            "prepare_create_activity",
            {"nombre": "Actividad Restringida", "fecha_entrega": "2026-12-29"},
            daily_load=DailyLoadSettingsSnapshot(),
            timezone_name="America/Bogota",
            reference_now=ref_now,
        )
        with container.create_uow() as uow:
            uid = uow.assisgo_repo.get_default_user_id()
            conv = uow.assisgo_repo.create_conversation(
                Conversacion(id=None, usuario_id=uid, titulo="Regeneracion")
            )
            assert conv.id is not None
            op_pending = uow.assisgo_repo.create_operation(
                OperacionAsistente(
                    id=None,
                    conversacion_id=conv.id,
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
            op_empty_fp = uow.assisgo_repo.create_operation(
                OperacionAsistente(
                    id=None,
                    conversacion_id=conv.id,
                    mensaje_id=None,
                    tool_name=proposal.tool_name,
                    tipo_permiso=AssisGoToolPermission.WRITE,
                    parametros=proposal.validated_params,
                    preview=proposal.preview,
                    state_fingerprint="",
                    expires_at=proposal.expires_at,
                    estado=AssisGoOperationStatus.PENDING_CONFIRMATION,
                )
            )
            op_read = uow.assisgo_repo.create_operation(
                OperacionAsistente(
                    id=None,
                    conversacion_id=conv.id,
                    mensaje_id=None,
                    tool_name="get_current_datetime",
                    tipo_permiso=AssisGoToolPermission.READ,
                    estado=AssisGoOperationStatus.EXECUTED,
                )
            )
            uow.commit()

        assert op_pending.id is not None and op_empty_fp.id is not None and op_read.id is not None

        # #5: Fingerprint vacio debe rechazarse de forma segura sin mutar datos
        res_empty = container.confirm_assisgo_op_uc.confirm(
            ConfirmAssisGoOperationCommand(operation_id=op_empty_fp.id, reference_now=ref_now)
        )
        assert res_empty.executed is False
        assert res_empty.stale_or_expired is True
        assert res_empty.operation.estado == AssisGoOperationStatus.EXPIRED_STALE
        assert container.manage_activities_uc.list_activities() == []

        # #3: No se permite regenerar operacion PENDING, READ, REJECTED ni CONFIRMED
        with pytest.raises(DomainValidationError, match="expired_stale"):
            container.confirm_assisgo_op_uc.regenerate_preview(
                op_pending.id,
                daily_load=DailyLoadSettingsSnapshot(),
                timezone_name="America/Bogota",
                reference_now=ref_now,
            )
        with pytest.raises(DomainValidationError, match="escritura"):
            container.confirm_assisgo_op_uc.regenerate_preview(
                op_read.id,
                daily_load=DailyLoadSettingsSnapshot(),
                timezone_name="America/Bogota",
                reference_now=ref_now,
            )

        # Rechazar op_pending -> tampoco puede regenerarse
        container.confirm_assisgo_op_uc.reject(op_pending.id)
        with pytest.raises(DomainValidationError, match="expired_stale"):
            container.confirm_assisgo_op_uc.regenerate_preview(
                op_pending.id,
                daily_load=DailyLoadSettingsSnapshot(),
                timezone_name="America/Bogota",
                reference_now=ref_now,
            )

        # Regenerar op_empty_fp (ahora EXPIRED_STALE) -> SI debe permitirse y generar fingerprint valido
        fresh = container.confirm_assisgo_op_uc.regenerate_preview(
            op_empty_fp.id,
            daily_load=DailyLoadSettingsSnapshot(),
            timezone_name="America/Bogota",
            reference_now=ref_now,
        )
        assert fresh.id is not None
        assert len(fresh.state_fingerprint) == 64

        # Confirmar fresh -> CONFIRMED tampoco puede regenerarse
        ok = container.confirm_assisgo_op_uc.confirm(
            ConfirmAssisGoOperationCommand(operation_id=fresh.id, reference_now=ref_now)
        )
        assert ok.executed is True
        with pytest.raises(DomainValidationError, match="expired_stale"):
            container.confirm_assisgo_op_uc.regenerate_preview(
                fresh.id,
                daily_load=DailyLoadSettingsSnapshot(),
                timezone_name="America/Bogota",
                reference_now=ref_now,
            )
    finally:
        container.shutdown()


def test_audit5_anti_stale_detects_calendar_availability_and_load_changes(tmp_path: Path) -> None:
    """Auditoria 5 (#4): cambios en calendario, disponibilidad o carga diaria invalidan el preview."""
    from nexora.application.dto.calendar_dto import CreateCalendarEventCommand
    from nexora.domain.entities.assisgo import Conversacion, OperacionAsistente
    from nexora.domain.enums.domain_enums import AssisGoToolPermission

    container = build_app_container(
        config_dir_override=tmp_path / "cfg",
        data_dir_override=tmp_path / "data",
    )
    try:
        ref_now = datetime(2026, 12, 24, 9, 0, tzinfo=ZoneInfo("America/Bogota"))
        act = container.manage_activities_uc.create_activity(
            CreateActivityCommand(
                nombre="Taller Disponibilidad",
                fecha_entrega=date(2026, 12, 28),
                tiempo_estimado_min=120,
            )
        )
        assert act.id is not None

        reg = container.execute_assisgo_turn_uc._tool_registry
        base_load = DailyLoadSettingsSnapshot(max_daily_work_hours=4.0)

        # 1. Determinismo: dos calculos consecutivos sin cambios producen la misma huella
        prop_plan = reg.prepare_write_tool(
            "prepare_development_plan",
            {"activity_id": act.id},
            daily_load=base_load,
            timezone_name="America/Bogota",
            reference_now=ref_now,
        )
        fp_same = reg.compute_state_fingerprint(
            "prepare_development_plan",
            prop_plan.validated_params,
            daily_load=base_load,
            timezone_name="America/Bogota",
            anchor_date=date(2026, 12, 24),
        )
        assert fp_same == prop_plan.state_fingerprint

        # 2. Cambiar configuracion de carga diaria -> cambia huella
        fp_load_changed = reg.compute_state_fingerprint(
            "prepare_development_plan",
            prop_plan.validated_params,
            daily_load=DailyLoadSettingsSnapshot(max_daily_work_hours=2.0),
            timezone_name="America/Bogota",
            anchor_date=date(2026, 12, 24),
        )
        assert fp_load_changed != prop_plan.state_fingerprint

        # 3. Preparar simulacion What-If y persistir como pending_confirmation
        prop_sim = reg.prepare_write_tool(
            "prepare_schedule_simulation",
            {
                "scenario_type": "insert_hypothetical_activity",
                "hypothetical_name": "Simulacion X",
                "hypothetical_deadline": "2026-12-28",
                "hypothetical_estimated_min": 90,
            },
            daily_load=base_load,
            timezone_name="America/Bogota",
            reference_now=ref_now,
        )
        with container.create_uow() as uow:
            uid = uow.assisgo_repo.get_default_user_id()
            conv = uow.assisgo_repo.create_conversation(
                Conversacion(id=None, usuario_id=uid, titulo="AntiStaleCal")
            )
            assert conv.id is not None
            op_plan = uow.assisgo_repo.create_operation(
                OperacionAsistente(
                    id=None,
                    conversacion_id=conv.id,
                    mensaje_id=None,
                    tool_name=prop_plan.tool_name,
                    tipo_permiso=AssisGoToolPermission.WRITE,
                    parametros=prop_plan.validated_params,
                    preview=prop_plan.preview,
                    state_fingerprint=prop_plan.state_fingerprint,
                    expires_at=prop_plan.expires_at,
                    estado=AssisGoOperationStatus.PENDING_CONFIRMATION,
                )
            )
            op_sim = uow.assisgo_repo.create_operation(
                OperacionAsistente(
                    id=None,
                    conversacion_id=conv.id,
                    mensaje_id=None,
                    tool_name=prop_sim.tool_name,
                    tipo_permiso=AssisGoToolPermission.WRITE,
                    parametros=prop_sim.validated_params,
                    preview=prop_sim.preview,
                    state_fingerprint=prop_sim.state_fingerprint,
                    expires_at=prop_sim.expires_at,
                    estado=AssisGoOperationStatus.PENDING_CONFIRMATION,
                )
            )
            uow.commit()

        # Insertar evento bloqueante en el calendario entre preview y confirmacion
        container.manage_calendar_events_uc.create_event(
            CreateCalendarEventCommand(
                titulo="Compromiso imprevisto",
                inicio_local=datetime(2026, 12, 25, 9, 0, tzinfo=ZoneInfo("America/Bogota")),
                fin_local=datetime(2026, 12, 25, 12, 0, tzinfo=ZoneInfo("America/Bogota")),
                bloquea_disponibilidad=True,
            )
        )

        # Ambas operaciones deben marcarse EXPIRED_STALE sin mutar
        assert op_plan.id is not None and op_sim.id is not None
        res_plan = container.confirm_assisgo_op_uc.confirm(
            ConfirmAssisGoOperationCommand(
                operation_id=op_plan.id,
                daily_load=base_load,
                reference_now=ref_now + timedelta(minutes=1),
            )
        )
        assert res_plan.executed is False
        assert res_plan.stale_or_expired is True
        assert res_plan.operation.estado == AssisGoOperationStatus.EXPIRED_STALE

        res_sim = container.confirm_assisgo_op_uc.confirm(
            ConfirmAssisGoOperationCommand(
                operation_id=op_sim.id,
                daily_load=base_load,
                reference_now=ref_now + timedelta(minutes=1),
            )
        )
        assert res_sim.executed is False
        assert res_sim.stale_or_expired is True
        assert res_sim.operation.estado == AssisGoOperationStatus.EXPIRED_STALE
    finally:
        container.shutdown()


def test_audit5_history_recovery_above_200_messages_and_100_operations(tmp_path: Path) -> None:
    """Auditoria 5 (#6 y #7): recupera los ultimos N mensajes (>200) y operaciones (>100) en orden ASC."""
    from nexora.domain.entities.assisgo import (
        Conversacion,
        MensajeConversacion,
        OperacionAsistente,
    )
    from nexora.domain.enums.domain_enums import AssisGoMessageRole, AssisGoToolPermission

    container = build_app_container(
        config_dir_override=tmp_path / "cfg",
        data_dir_override=tmp_path / "data",
    )
    try:
        base_dt = datetime(2026, 12, 24, 8, 0, tzinfo=ZoneInfo("UTC"))
        with container.create_uow() as uow:
            uid = uow.assisgo_repo.get_default_user_id()
            conv = uow.assisgo_repo.create_conversation(
                Conversacion(id=None, usuario_id=uid, titulo="Historial Largo")
            )
            assert conv.id is not None
            for i in range(1, 231):
                uow.assisgo_repo.add_message(
                    MensajeConversacion(
                        id=None,
                        conversacion_id=conv.id,
                        rol=AssisGoMessageRole.USER if i % 2 == 1 else AssisGoMessageRole.ASSISTANT,
                        contenido=f"Mensaje #{i}",
                        created_at=base_dt + timedelta(seconds=i),
                    )
                )
            for j in range(1, 131):
                uow.assisgo_repo.create_operation(
                    OperacionAsistente(
                        id=None,
                        conversacion_id=conv.id,
                        mensaje_id=None,
                        tool_name="prepare_create_activity",
                        tipo_permiso=AssisGoToolPermission.WRITE,
                        preview={"title": f"Op #{j}"},
                        state_fingerprint=f"fp_{j:04d}",
                        estado=AssisGoOperationStatus.CONFIRMED
                        if j < 130
                        else AssisGoOperationStatus.PENDING_CONFIRMATION,
                        created_at=base_dt + timedelta(seconds=j),
                    )
                )
            uow.commit()

        with container.create_uow() as uow:
            last_120 = uow.assisgo_repo.list_messages(conv.id, limit=120)
            assert len(last_120) == 120
            assert last_120[0].contenido == "Mensaje #111"
            assert last_120[-1].contenido == "Mensaje #230"

            last_200 = uow.assisgo_repo.list_messages(conv.id, limit=200)
            assert len(last_200) == 200
            assert last_200[0].contenido == "Mensaje #31"
            assert last_200[-1].contenido == "Mensaje #230"

            last_100_ops = uow.assisgo_repo.list_operations(conv.id, limit=100)
            assert len(last_100_ops) == 100
            assert last_100_ops[0].preview["title"] == "Op #31"
            assert last_100_ops[-1].preview["title"] == "Op #130"
            assert last_100_ops[-1].estado == AssisGoOperationStatus.PENDING_CONFIRMATION
    finally:
        container.shutdown()


def test_audit5_eco_json_fallback_does_not_leak_internal_json_to_stream_ui(tmp_path: Path) -> None:
    """Auditoria 5 (#11): el fallback JSON de Eco 0.5B no filtra JSON interno al stream de la UI."""
    container = build_app_container(
        config_dir_override=tmp_path / "cfg",
        data_dir_override=tmp_path / "data",
    )
    try:
        class _ChunkedEcoAI(_ScriptedAssisGoAIService):
            def chat_turn_step(
                self,
                *,
                messages: list[dict[str, Any]],
                tools: list[dict[str, Any]] | None = None,
                max_tokens: int = 900,
                stream: bool = True,
                on_text_chunk: Callable[[str], None] | None = None,
                cancel_check: Callable[[], bool] | None = None,
            ) -> tuple[AIChatCompletionResponse, str, str]:
                self.call_count += 1
                self.received_messages.append([dict(m) for m in messages])
                resp = self._responses.pop(0)
                if resp.content and on_text_chunk is not None:
                    # Simular chunks pequenos de streaming SSE
                    for i in range(0, len(resp.content), 8):
                        if cancel_check is not None and cancel_check():
                            return (
                                AIChatCompletionResponse(
                                    content=resp.content[:i], cancelled=True
                                ),
                                "local_sidecar",
                                "qwen2.5-0.5b-instruct",
                            )
                        on_text_chunk(resp.content[i : i + 8])
                return resp, "local_sidecar", "qwen2.5-0.5b-instruct"

        eco_ai = _ChunkedEcoAI(
            responses=[
                AIChatCompletionResponse(
                    content='{"tool_call": {"name": "get_current_datetime", "arguments": {}}}',
                    tool_calls=(),
                ),
                AIChatCompletionResponse(
                    content="Hoy es jueves 24 de diciembre y no tienes pendientes.",
                    tool_calls=(),
                ),
            ],
            mode=AIMode.LOCAL_SIDECAR,
            eco_local=True,
        )
        uc = ExecuteAssisGoTurnUseCase(
            uow_factory=container.create_uow,
            ai_service=eco_ai,
            context_builder=container.execute_assisgo_turn_uc._context_builder,
            tool_registry=container.execute_assisgo_turn_uc._tool_registry,
            event_bus=container.event_bus,
        )

        ui_stream_chunks: list[str] = []
        res = uc.execute(
            SendAssisGoMessageCommand(
                user_message="¿Qué día es hoy?",
                reference_now=datetime(2026, 12, 24, 10, 0, tzinfo=ZoneInfo("America/Bogota")),
            ),
            on_text_chunk=ui_stream_chunks.append,
        )
        joined_ui = "".join(ui_stream_chunks)
        assert "tool_call" not in joined_ui
        assert "get_current_datetime" not in joined_ui
        assert joined_ui == "Hoy es jueves 24 de diciembre y no tienes pendientes."
        assert res.read_tools_executed == ("get_current_datetime",)
    finally:
        container.shutdown()


# =============================================================================
# PRUEBAS OBLIGATORIAS AUDITORÍA 5 — RONDA 2 (H-01, H-02, H-03, H-04)
# =============================================================================


def _create_pending_op(container: Any, proposal: Any, title: str = "Audit5R2") -> int:
    from nexora.domain.entities.assisgo import Conversacion, OperacionAsistente
    from nexora.domain.enums.domain_enums import AssisGoToolPermission

    with container.create_uow() as uow:
        uid = uow.assisgo_repo.get_default_user_id()
        conv = uow.assisgo_repo.create_conversation(
            Conversacion(id=None, usuario_id=uid, titulo=title)
        )
        assert conv.id is not None
        op = uow.assisgo_repo.create_operation(
            OperacionAsistente(
                id=None,
                conversacion_id=conv.id,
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
    assert op.id is not None
    return op.id


def test_audit5_r2_interrupted_before_mutation_with_unrelated_change_is_never_confirmed(
    tmp_path: Path,
) -> None:
    """Ronda 2 (#1 — H-01 critico): interrupcion antes de mutar + cambio ajeno NO marca confirmed."""
    container = build_app_container(
        config_dir_override=tmp_path / "cfg",
        data_dir_override=tmp_path / "data",
    )
    try:
        ref_now = datetime(2026, 12, 24, 10, 0, tzinfo=ZoneInfo("America/Bogota"))
        proposal = container.execute_assisgo_turn_uc._tool_registry.prepare_write_tool(
            "prepare_create_activity",
            {
                "nombre": "Taller Nunca Creado",
                "fecha_entrega": "2026-12-30",
                "categoria": "taller",
                "prioridad": "alta",
                "tiempo_estimado_min": 90,
            },
            daily_load=DailyLoadSettingsSnapshot(),
            timezone_name="America/Bogota",
            reference_now=ref_now,
        )
        op_id = _create_pending_op(container, proposal, title="H01-Unrelated")

        # Reclamar atomicamente y simular caida ANTES de ejecutar la mutacion
        with container.create_uow() as uow:
            claimed = uow.assisgo_repo.claim_operation_for_execution(
                op_id,
                expected_fingerprint=proposal.state_fingerprint,
                now_utc=ref_now,
            )
            assert claimed is not None
            uow.commit()

        # Mutacion independiente en otra entidad (cambia la huella global de actividades)
        container.manage_activities_uc.create_activity(
            CreateActivityCommand(
                nombre="Otra Actividad Independiente",
                fecha_entrega=date(2026, 12, 28),
                tiempo_estimado_min=60,
            )
        )
        assert (
            container.execute_assisgo_turn_uc._tool_registry.compute_state_fingerprint(
                proposal.tool_name,
                proposal.validated_params,
                daily_load=DailyLoadSettingsSnapshot(),
                timezone_name="America/Bogota",
                anchor_date=date(2026, 12, 24),
            )
            != proposal.state_fingerprint
        )

        # La recuperacion debe verificar la postcondicion especifica y marcar FAILED (jamas CONFIRMED)
        recovered = container.confirm_assisgo_op_uc.recover_interrupted_operations(
            daily_load=DailyLoadSettingsSnapshot(),
            timezone_name="America/Bogota",
            startup=True,
        )
        assert len(recovered) == 1
        assert recovered[0].estado == AssisGoOperationStatus.FAILED
        assert recovered[0].resultado.get("applied") is False
        assert recovered[0].resultado.get("interrupted") is True
        # Nunca debe auto-re-ejecutar la mutacion
        names = [a.nombre for a in container.manage_activities_uc.list_activities()]
        assert names == ["Otra Actividad Independiente"]
    finally:
        container.shutdown()


def test_audit5_r2_executed_operation_recovery_never_duplicates(tmp_path: Path) -> None:
    """Ronda 2 (#2 — H-01): operacion ejecutada + recuperacion posterior nunca duplica la mutacion."""
    from nexora.domain.entities.tasks import MarginPolicyTable

    container = build_app_container(
        config_dir_override=tmp_path / "cfg",
        data_dir_override=tmp_path / "data",
    )
    try:
        ref_now = datetime(2026, 12, 24, 10, 0, tzinfo=ZoneInfo("America/Bogota"))
        reg = container.execute_assisgo_turn_uc._tool_registry
        proposal = reg.prepare_write_tool(
            "prepare_create_activity",
            {
                "nombre": "Proyecto Unico Post-Recuperacion",
                "fecha_entrega": "2026-12-30",
                "categoria": "proyecto",
                "prioridad": "alta",
                "tiempo_estimado_min": 120,
            },
            daily_load=DailyLoadSettingsSnapshot(),
            timezone_name="America/Bogota",
            reference_now=ref_now,
        )
        op_id = _create_pending_op(container, proposal, title="H01-NoDup")

        with container.create_uow() as uow:
            claimed_r2 = uow.assisgo_repo.claim_operation_for_execution(
                op_id,
                expected_fingerprint=proposal.state_fingerprint,
                now_utc=ref_now,
            )
            assert claimed_r2 is not None
            uow.commit()

        # Ejecutar escritura real correlacionada y simular cierre antes de marcar confirmed
        reg.execute_confirmed_write(
            proposal.tool_name,
            proposal.validated_params,
            daily_load=DailyLoadSettingsSnapshot(),
            margin_table=MarginPolicyTable(),
            timezone_name="America/Bogota",
            reference_now=ref_now,
            operation_id=op_id,
            idempotency_key=claimed_r2.idempotency_key,
            pre_state=dict(proposal.preview),
        )
        assert len(container.manage_activities_uc.list_activities()) == 1

        rec1 = container.confirm_assisgo_op_uc.recover_interrupted_operations(
            daily_load=DailyLoadSettingsSnapshot(),
            timezone_name="America/Bogota",
            startup=True,
        )
        assert len(rec1) == 1
        assert rec1[0].estado == AssisGoOperationStatus.CONFIRMED
        assert rec1[0].resultado.get("recovered_after_interruption") is True

        # Segunda recuperacion y reintento de confirmacion: cero duplicados
        rec2 = container.confirm_assisgo_op_uc.recover_interrupted_operations(
            daily_load=DailyLoadSettingsSnapshot(),
            timezone_name="America/Bogota",
            startup=True,
        )
        assert rec2 == []
        replay = container.confirm_assisgo_op_uc.confirm(
            ConfirmAssisGoOperationCommand(operation_id=op_id, reference_now=ref_now)
        )
        assert replay.executed is False
        assert replay.idempotent_replay is True
        assert len(container.manage_activities_uc.list_activities()) == 1
    finally:
        container.shutdown()


def test_audit5_r2_recovery_postconditions_edit_delete_sync_and_planning(tmp_path: Path) -> None:
    """Ronda 2 (#3 — H-01): postcondiciones verificables en edicion, eliminacion, sync, planificacion e incierto."""
    from dataclasses import replace as dc_replace

    from nexora.application.dto.calendar_dto import CreateCalendarEventCommand
    from nexora.domain.entities.sync import SuscripcionCalendario
    from nexora.domain.entities.tasks import MarginPolicyTable
    from nexora.domain.enums.domain_enums import SyncConnectionStatus, SyncProvider

    container = build_app_container(
        config_dir_override=tmp_path / "cfg",
        data_dir_override=tmp_path / "data",
    )
    try:
        ref_now = datetime(2026, 12, 24, 10, 0, tzinfo=ZoneInfo("America/Bogota"))
        reg = container.execute_assisgo_turn_uc._tool_registry
        dl = DailyLoadSettingsSnapshot()

        # Entidades base
        act_edit = container.manage_activities_uc.create_activity(
            CreateActivityCommand(
                nombre="Actividad Base Editar",
                fecha_entrega=date(2026, 12, 29),
                tiempo_estimado_min=60,
            )
        )
        act_plan = container.manage_activities_uc.create_activity(
            CreateActivityCommand(
                nombre="Actividad Base Plan",
                fecha_entrega=date(2026, 12, 29),
                tiempo_estimado_min=120,
            )
        )
        ev_del_not_applied = container.manage_calendar_events_uc.create_event(
            CreateCalendarEventCommand(
                titulo="Evento Conservar",
                inicio_local=datetime(2026, 12, 26, 9, 0, tzinfo=ZoneInfo("America/Bogota")),
                fin_local=datetime(2026, 12, 26, 10, 0, tzinfo=ZoneInfo("America/Bogota")),
            )
        )
        ev_del_applied = container.manage_calendar_events_uc.create_event(
            CreateCalendarEventCommand(
                titulo="Evento Eliminar",
                inicio_local=datetime(2026, 12, 26, 11, 0, tzinfo=ZoneInfo("America/Bogota")),
                fin_local=datetime(2026, 12, 26, 12, 0, tzinfo=ZoneInfo("America/Bogota")),
            )
        )
        assert (
            act_edit.id is not None
            and act_plan.id is not None
            and ev_del_not_applied.id is not None
            and ev_del_applied.id is not None
        )

        # Suscripcion Sync para probar postcondicion de sincronizacion
        with container.create_uow() as uow:
            sub = uow.sync_repo.create_subscription(
                SuscripcionCalendario(
                    id=None,
                    usuario_id=0,
                    proveedor=SyncProvider.ICS_URL,
                    nombre="Calendario Uni",
                    keyring_ref_id="sync_sub_test_r2",
                    url_masked="https://example.org/cal/***",
                    habilitada=True,
                    estado=SyncConnectionStatus.ACTIVA,
                    last_sync_at=datetime(2026, 12, 20, 8, 0, tzinfo=ZoneInfo("UTC")),
                )
            )
            uow.commit()
        assert sub.id is not None

        # --- Caso A: EDIT (no aplicada -> FAILED; luego aplicada -> CONFIRMED) ---
        prop_edit_fail = reg.prepare_write_tool(
            "prepare_edit_activity",
            {"activity_id": act_edit.id, "nombre": "Nombre Nuevo NO Aplicado"},
            daily_load=dl,
            timezone_name="America/Bogota",
            reference_now=ref_now,
        )
        op_edit_fail = _create_pending_op(container, prop_edit_fail, title="EditFail")
        with container.create_uow() as uow:
            assert uow.assisgo_repo.claim_operation_for_execution(
                op_edit_fail, expected_fingerprint=prop_edit_fail.state_fingerprint, now_utc=ref_now
            )
            uow.commit()
        rec = container.confirm_assisgo_op_uc.recover_interrupted_operations(
            timezone_name="America/Bogota", startup=True
        )
        assert rec[0].estado == AssisGoOperationStatus.FAILED
        assert rec[0].resultado.get("applied") is False

        prop_edit_ok = reg.prepare_write_tool(
            "prepare_edit_activity",
            {"activity_id": act_edit.id, "nombre": "Nombre Editado Real"},
            daily_load=dl,
            timezone_name="America/Bogota",
            reference_now=ref_now,
        )
        op_edit_ok = _create_pending_op(container, prop_edit_ok, title="EditOk")
        with container.create_uow() as uow:
            claimed_edit_ok = uow.assisgo_repo.claim_operation_for_execution(
                op_edit_ok, expected_fingerprint=prop_edit_ok.state_fingerprint, now_utc=ref_now
            )
            assert claimed_edit_ok is not None
            uow.commit()
        reg.execute_confirmed_write(
            prop_edit_ok.tool_name,
            prop_edit_ok.validated_params,
            daily_load=dl,
            margin_table=MarginPolicyTable(),
            timezone_name="America/Bogota",
            reference_now=ref_now,
            operation_id=op_edit_ok,
            idempotency_key=claimed_edit_ok.idempotency_key,
            pre_state=dict(prop_edit_ok.preview),
        )
        rec = container.confirm_assisgo_op_uc.recover_interrupted_operations(
            timezone_name="America/Bogota", startup=True
        )
        assert rec[0].estado == AssisGoOperationStatus.CONFIRMED

        # --- Caso B: DELETE (no aplicada -> FAILED; aplicada -> CONFIRMED) ---
        prop_del_fail = reg.prepare_write_tool(
            "prepare_delete_event",
            {"event_id": ev_del_not_applied.id},
            daily_load=dl,
            timezone_name="America/Bogota",
            reference_now=ref_now,
        )
        op_del_fail = _create_pending_op(container, prop_del_fail, title="DelFail")
        with container.create_uow() as uow:
            assert uow.assisgo_repo.claim_operation_for_execution(
                op_del_fail, expected_fingerprint=prop_del_fail.state_fingerprint, now_utc=ref_now
            )
            uow.commit()
        rec = container.confirm_assisgo_op_uc.recover_interrupted_operations(
            timezone_name="America/Bogota", startup=True
        )
        assert rec[0].estado == AssisGoOperationStatus.FAILED
        assert container.manage_calendar_events_uc.get_event(ev_del_not_applied.id) is not None

        prop_del_ok = reg.prepare_write_tool(
            "prepare_delete_event",
            {"event_id": ev_del_applied.id},
            daily_load=dl,
            timezone_name="America/Bogota",
            reference_now=ref_now,
        )
        op_del_ok = _create_pending_op(container, prop_del_ok, title="DelOk")
        with container.create_uow() as uow:
            claimed_del_ok = uow.assisgo_repo.claim_operation_for_execution(
                op_del_ok, expected_fingerprint=prop_del_ok.state_fingerprint, now_utc=ref_now
            )
            assert claimed_del_ok is not None
            uow.commit()
        reg.execute_confirmed_write(
            prop_del_ok.tool_name,
            prop_del_ok.validated_params,
            daily_load=dl,
            margin_table=MarginPolicyTable(),
            timezone_name="America/Bogota",
            reference_now=ref_now,
            operation_id=op_del_ok,
            idempotency_key=claimed_del_ok.idempotency_key,
            pre_state=dict(prop_del_ok.preview),
        )
        rec = container.confirm_assisgo_op_uc.recover_interrupted_operations(
            timezone_name="America/Bogota", startup=True
        )
        assert rec[0].estado == AssisGoOperationStatus.CONFIRMED

        # --- Caso C: SYNC (sin avance de last_sync_at -> FAILED; con last_sync_at >= claimed_at -> CONFIRMED) ---
        prop_sync_fail = reg.prepare_write_tool(
            "prepare_calendar_sync",
            {"subscription_id": sub.id},
            daily_load=dl,
            timezone_name="America/Bogota",
            reference_now=ref_now,
        )
        op_sync_fail = _create_pending_op(container, prop_sync_fail, title="SyncFail")
        with container.create_uow() as uow:
            assert uow.assisgo_repo.claim_operation_for_execution(
                op_sync_fail, expected_fingerprint=prop_sync_fail.state_fingerprint, now_utc=ref_now
            )
            uow.commit()
        rec = container.confirm_assisgo_op_uc.recover_interrupted_operations(
            timezone_name="America/Bogota", startup=True
        )
        assert rec[0].estado == AssisGoOperationStatus.FAILED
        assert rec[0].resultado.get("applied") is False

        prop_sync_ok = reg.prepare_write_tool(
            "prepare_calendar_sync",
            {"subscription_id": sub.id},
            daily_load=dl,
            timezone_name="America/Bogota",
            reference_now=ref_now,
        )
        op_sync_ok = _create_pending_op(container, prop_sync_ok, title="SyncOk")
        from nexora.domain.entities.assisgo import OperacionAsistenteAuditoria
        from nexora.domain.entities.sync import RegistroSincronizacion
        from nexora.domain.enums.domain_enums import SyncRunStatus

        with container.create_uow() as uow:
            claimed_sync_ok = uow.assisgo_repo.claim_operation_for_execution(
                op_sync_ok, expected_fingerprint=prop_sync_ok.state_fingerprint, now_utc=ref_now
            )
            assert claimed_sync_ok is not None
            sub_loaded = uow.sync_repo.get_subscription(sub.id)
            assert sub_loaded is not None
            sync_done_utc = (ref_now + timedelta(seconds=5)).astimezone(ZoneInfo("UTC"))
            uow.sync_repo.update_subscription(
                dc_replace(sub_loaded, last_sync_at=sync_done_utc)
            )
            sync_run = uow.sync_repo.create_sync_run(
                RegistroSincronizacion(
                    id=None,
                    conexion_id=sub.id,
                    tipo_disparo="assisgo",
                    iniciado_at=ref_now.astimezone(ZoneInfo("UTC")),
                    finalizado_at=sync_done_utc,
                    estado=SyncRunStatus.SUCCESS,
                    idempotency_key=claimed_sync_ok.idempotency_key,
                    assisgo_operation_id=op_sync_ok,
                )
            )
            uow.assisgo_repo.record_execution_audit(
                OperacionAsistenteAuditoria(
                    id=None,
                    operacion_id=op_sync_ok,
                    idempotency_key=claimed_sync_ok.idempotency_key,
                    tool_name="prepare_calendar_sync",
                    entidad_tipo="sincronizacion",
                    entidad_id=sync_run.id,
                    pre_state=dict(prop_sync_ok.preview),
                    post_state={"sync_run_ids": [sync_run.id], "subscription_ids": [sub.id]},
                    executed_at=sync_done_utc,
                )
            )
            uow.commit()
        rec = container.confirm_assisgo_op_uc.recover_interrupted_operations(
            timezone_name="America/Bogota", startup=True
        )
        assert rec[0].estado == AssisGoOperationStatus.CONFIRMED

        # --- Caso D: PLANNING (no aplicada -> FAILED; aplicada con nueva version -> CONFIRMED) ---
        prop_plan_fail = reg.prepare_write_tool(
            "prepare_development_plan",
            {"activity_id": act_plan.id},
            daily_load=dl,
            timezone_name="America/Bogota",
            reference_now=ref_now,
        )
        op_plan_fail = _create_pending_op(container, prop_plan_fail, title="PlanFail")
        with container.create_uow() as uow:
            assert uow.assisgo_repo.claim_operation_for_execution(
                op_plan_fail, expected_fingerprint=prop_plan_fail.state_fingerprint, now_utc=ref_now
            )
            uow.commit()
        rec = container.confirm_assisgo_op_uc.recover_interrupted_operations(
            timezone_name="America/Bogota", startup=True
        )
        assert rec[0].estado == AssisGoOperationStatus.FAILED
        assert rec[0].resultado.get("applied") is False

        prop_plan_ok = reg.prepare_write_tool(
            "prepare_development_plan",
            {"activity_id": act_plan.id},
            daily_load=dl,
            timezone_name="America/Bogota",
            reference_now=ref_now,
        )
        op_plan_ok = _create_pending_op(container, prop_plan_ok, title="PlanOk")
        with container.create_uow() as uow:
            claimed_plan_ok = uow.assisgo_repo.claim_operation_for_execution(
                op_plan_ok, expected_fingerprint=prop_plan_ok.state_fingerprint, now_utc=ref_now
            )
            assert claimed_plan_ok is not None
            uow.commit()
        reg.execute_confirmed_write(
            prop_plan_ok.tool_name,
            prop_plan_ok.validated_params,
            daily_load=dl,
            margin_table=MarginPolicyTable(),
            timezone_name="America/Bogota",
            reference_now=ref_now,
            operation_id=op_plan_ok,
            idempotency_key=claimed_plan_ok.idempotency_key,
            pre_state=dict(prop_plan_ok.preview),
        )
        rec = container.confirm_assisgo_op_uc.recover_interrupted_operations(
            timezone_name="America/Bogota", startup=True
        )
        assert rec[0].estado == AssisGoOperationStatus.CONFIRMED

        # --- Caso E: Resultado incierto (sin metadatos previos _audit_*) -> FAILED con uncertain=True ---
        prop_uncertain = reg.prepare_write_tool(
            "prepare_create_activity",
            {"nombre": "Actividad Incierta", "fecha_entrega": "2026-12-30"},
            daily_load=dl,
            timezone_name="America/Bogota",
            reference_now=ref_now,
        )
        prop_uncertain.preview.pop("_audit_pre_activity_ids", None)
        op_uncertain = _create_pending_op(container, prop_uncertain, title="Uncertain")
        with container.create_uow() as uow:
            assert uow.assisgo_repo.claim_operation_for_execution(
                op_uncertain,
                expected_fingerprint=prop_uncertain.state_fingerprint,
                now_utc=ref_now,
            )
            uow.commit()
        rec = container.confirm_assisgo_op_uc.recover_interrupted_operations(
            timezone_name="America/Bogota", startup=True
        )
        assert rec[0].estado == AssisGoOperationStatus.FAILED
        assert rec[0].resultado.get("uncertain") is True
    finally:
        container.shutdown()


def test_audit5_r2_domain_change_between_validation_and_claim_blocks_stale_write(
    tmp_path: Path,
) -> None:
    """Ronda 2 (#4 — H-03): serializacion SQLite WAL cierra TOCTOU frente a mutaciones concurrentes."""
    import threading

    from nexora.application.dto.tasks_dto import UpdateActivityCommand

    container = build_app_container(
        config_dir_override=tmp_path / "cfg",
        data_dir_override=tmp_path / "data",
    )
    try:
        ref_now = datetime(2026, 12, 24, 10, 0, tzinfo=ZoneInfo("America/Bogota"))
        dl = DailyLoadSettingsSnapshot()
        act = container.manage_activities_uc.create_activity(
            CreateActivityCommand(
                nombre="Actividad TOCTOU",
                fecha_entrega=date(2026, 12, 29),
                tiempo_estimado_min=60,
            )
        )
        assert act.id is not None

        reg = container.execute_assisgo_turn_uc._tool_registry
        proposal = reg.prepare_write_tool(
            "prepare_edit_activity",
            {"activity_id": act.id, "nombre": "Editado desde AssisGo"},
            daily_load=dl,
            timezone_name="America/Bogota",
            reference_now=ref_now,
        )
        op_id = _create_pending_op(container, proposal, title="H03-TOCTOU")

        # 1. Prueba directa de serializacion DB-level:
        # Mientras `acquire_operation_write_lock` mantiene el lock WAL en SQLite y calcula la huella,
        # un escritor concurrente de Tasks NO puede colarse antes de que el claim termine.
        lock_acquired = threading.Event()
        writer_started = threading.Event()
        writer_finished = threading.Event()
        timeline: list[str] = []

        orig_compute = reg.compute_state_fingerprint

        def _hooked_compute(*args: Any, **kwargs: Any) -> str:
            timeline.append("confirm_under_wal_lock")
            lock_acquired.set()
            writer_started.wait(timeout=3.0)
            # Dar tiempo real al hilo escritor para demostrar que SQLite lo bloquea hasta el commit
            threading.Event().wait(0.15)
            timeline.append("confirm_finishing_validation")
            return orig_compute(*args, **kwargs)

        def _concurrent_tasks_writer() -> None:
            lock_acquired.wait(timeout=3.0)
            writer_started.set()
            container.manage_activities_uc.update_activity(
                UpdateActivityCommand(
                    activity_id=act.id,
                    nombre="Editado desde Tasks",
                    fecha_entrega=date(2026, 12, 29),
                )
            )
            timeline.append("tasks_writer_committed")
            writer_finished.set()

        reg.compute_state_fingerprint = _hooked_compute  # type: ignore[method-assign]
        t_writer = threading.Thread(target=_concurrent_tasks_writer)
        t_writer.start()
        try:
            # Ejecutar la fase de validacion+claim manualmente con confirm()
            # Como el lock WAL serializa escritores, Tasks NO puede commitear entre validation y claim
            with container.create_uow() as uow:
                op = uow.assisgo_repo.acquire_operation_write_lock(op_id)
                assert op is not None
                fp = reg.compute_state_fingerprint(
                    op.tool_name,
                    op.parametros,
                    daily_load=dl,
                    timezone_name="America/Bogota",
                )
                assert fp == op.state_fingerprint
                claimed = uow.assisgo_repo.claim_operation_for_execution(
                    op_id,
                    expected_fingerprint=fp,
                    now_utc=ref_now,
                )
                assert claimed is not None
                timeline.append("claim_committed")
                # Liberar lock mediante rollback para probar tambien la deteccion de stale justo despues
                uow.rollback()
        finally:
            reg.compute_state_fingerprint = orig_compute  # type: ignore[method-assign]
            t_writer.join(timeout=5.0)

        assert writer_finished.is_set()
        # Demuestra que Tasks estuvo bloqueado a nivel SQLite hasta que finalizo la transaccion de claim
        assert timeline.index("confirm_finishing_validation") < timeline.index("tasks_writer_committed")
        assert timeline.index("claim_committed") < timeline.index("tasks_writer_committed")

        # 2. Ahora que Tasks YA muto el dominio antes del siguiente confirm(), la escritura debe rechazarse
        res_stale = container.confirm_assisgo_op_uc.confirm(
            ConfirmAssisGoOperationCommand(operation_id=op_id, reference_now=ref_now)
        )
        assert res_stale.executed is False
        assert res_stale.stale_or_expired is True
        assert res_stale.operation.estado == AssisGoOperationStatus.EXPIRED_STALE
        # El nombre editado desde Tasks se preserva intacto (no se sobrescribe con datos desactualizados)
        act_after = container.manage_activities_uc.get_activity(act.id)
        assert act_after is not None and act_after.nombre == "Editado desde Tasks"
    finally:
        container.shutdown()


def test_audit5_r2_sql_claim_rejects_expired_ttl_directly(tmp_path: Path) -> None:
    """Ronda 2 (#5 — H-03): expiracion del TTL rechazada directamente dentro del UPDATE SQL."""
    container = build_app_container(
        config_dir_override=tmp_path / "cfg",
        data_dir_override=tmp_path / "data",
    )
    try:
        ref_now = datetime(2026, 12, 24, 10, 0, tzinfo=ZoneInfo("America/Bogota"))
        proposal = container.execute_assisgo_turn_uc._tool_registry.prepare_write_tool(
            "prepare_create_activity",
            {"nombre": "Actividad TTL Expirado", "fecha_entrega": "2026-12-30"},
            daily_load=DailyLoadSettingsSnapshot(),
            timezone_name="America/Bogota",
            reference_now=ref_now,
        )
        op_id = _create_pending_op(container, proposal, title="H03-SQL-TTL")
        expired_now = ref_now + timedelta(minutes=16)

        # Invocar directamente la reclamacion SQL con now_utc > expires_at: SQLite debe rechazarla (0 filas)
        with container.create_uow() as uow:
            claimed = uow.assisgo_repo.claim_operation_for_execution(
                op_id,
                expected_fingerprint=proposal.state_fingerprint,
                now_utc=expired_now,
            )
            assert claimed is None
            unchanged = uow.assisgo_repo.get_operation(op_id)
            assert unchanged is not None
            assert unchanged.estado == AssisGoOperationStatus.PENDING_CONFIRMATION
            uow.rollback()

        # Y via caso de uso confirm(), debe marcarla EXPIRED_STALE sin mutar SQLite
        res = container.confirm_assisgo_op_uc.confirm(
            ConfirmAssisGoOperationCommand(operation_id=op_id, reference_now=expired_now)
        )
        assert res.executed is False
        assert res.stale_or_expired is True
        assert res.operation.estado == AssisGoOperationStatus.EXPIRED_STALE
        assert container.manage_activities_uc.list_activities() == []
    finally:
        container.shutdown()


def test_audit5_r2_idempotency_key_deduplicates_retries_and_duplicate_ops(tmp_path: Path) -> None:
    """Ronda 2 (#6 — H-02): reintentos y operaciones con misma idempotency_key nunca duplican mutaciones."""
    import threading

    container = build_app_container(
        config_dir_override=tmp_path / "cfg",
        data_dir_override=tmp_path / "data",
    )
    try:
        ref_now = datetime(2026, 12, 24, 10, 0, tzinfo=ZoneInfo("America/Bogota"))
        reg = container.execute_assisgo_turn_uc._tool_registry
        dl = DailyLoadSettingsSnapshot()

        prop1 = reg.prepare_write_tool(
            "prepare_create_activity",
            {"nombre": "Actividad Idempotente 1", "fecha_entrega": "2026-12-30"},
            daily_load=dl,
            timezone_name="America/Bogota",
            reference_now=ref_now,
        )
        prop2 = reg.prepare_write_tool(
            "prepare_create_activity",
            {"nombre": "Actividad Idempotente 1", "fecha_entrega": "2026-12-30"},
            daily_load=dl,
            timezone_name="America/Bogota",
            reference_now=ref_now,
        )
        op1_id = _create_pending_op(container, prop1, title="H02-Op1")
        op2_id = _create_pending_op(container, prop2, title="H02-Op2")

        idem_key = "idem-audit5-r2-seq-001"
        r1 = container.confirm_assisgo_op_uc.confirm(
            ConfirmAssisGoOperationCommand(
                operation_id=op1_id,
                reference_now=ref_now,
                idempotency_key=idem_key,
            )
        )
        assert r1.executed is True
        assert r1.idempotent_replay is False
        assert len(container.manage_activities_uc.list_activities()) == 1

        # Reintento sobre la misma operacion con la misma clave -> replay sin ejecutar
        r_retry = container.confirm_assisgo_op_uc.confirm(
            ConfirmAssisGoOperationCommand(
                operation_id=op1_id,
                reference_now=ref_now + timedelta(seconds=5),
                idempotency_key=idem_key,
            )
        )
        assert r_retry.executed is False
        assert r_retry.idempotent_replay is True
        assert len(container.manage_activities_uc.list_activities()) == 1

        # Segunda operacion distinta con la MISMA clave de idempotencia -> deduplicada sin duplicar
        r_dup_op = container.confirm_assisgo_op_uc.confirm(
            ConfirmAssisGoOperationCommand(
                operation_id=op2_id,
                reference_now=ref_now + timedelta(seconds=10),
                idempotency_key=idem_key,
            )
        )
        assert r_dup_op.executed is False
        assert r_dup_op.idempotent_replay is True
        assert r_dup_op.operation.id == op1_id
        assert len(container.manage_activities_uc.list_activities()) == 1

        # Concurrencia real: dos operaciones distintas confirmadas en paralelo con la misma clave
        prop_a = reg.prepare_write_tool(
            "prepare_create_activity",
            {"nombre": "Actividad Paralela Idempotente", "fecha_entrega": "2026-12-30"},
            daily_load=dl,
            timezone_name="America/Bogota",
            reference_now=ref_now,
        )
        prop_b = reg.prepare_write_tool(
            "prepare_create_activity",
            {"nombre": "Actividad Paralela Idempotente", "fecha_entrega": "2026-12-30"},
            daily_load=dl,
            timezone_name="America/Bogota",
            reference_now=ref_now,
        )
        op_a_id = _create_pending_op(container, prop_a, title="H02-ConcA")
        op_b_id = _create_pending_op(container, prop_b, title="H02-ConcB")

        barrier = threading.Barrier(2)
        conc_results: list[Any] = []
        conc_errors: list[Exception] = []

        def _confirm_worker(target_op_id: int) -> None:
            try:
                barrier.wait(timeout=5.0)
                conc_results.append(
                    container.confirm_assisgo_op_uc.confirm(
                        ConfirmAssisGoOperationCommand(
                            operation_id=target_op_id,
                            reference_now=ref_now + timedelta(seconds=20),
                            idempotency_key="idem-audit5-r2-conc-002",
                        )
                    )
                )
            except Exception as exc:
                conc_errors.append(exc)

        ta = threading.Thread(target=_confirm_worker, args=(op_a_id,))
        tb = threading.Thread(target=_confirm_worker, args=(op_b_id,))
        ta.start()
        tb.start()
        ta.join(timeout=10.0)
        tb.join(timeout=10.0)

        assert conc_errors == []
        assert len(conc_results) == 2
        assert sum(1 for r in conc_results if r.executed) == 1
        assert sum(1 for r in conc_results if r.idempotent_replay) == 1
        assert len(container.manage_activities_uc.list_activities()) == 2
    finally:
        container.shutdown()


def test_audit5_r2_eco_introductory_text_with_json_never_leaks_json_to_stream(
    tmp_path: Path,
) -> None:
    """Ronda 2 (#7 — H-04): Eco 0.5B con texto introductorio + JSON interno no filtra JSON al stream."""
    container = build_app_container(
        config_dir_override=tmp_path / "cfg",
        data_dir_override=tmp_path / "data",
    )
    try:
        class _ChunkedEcoIntroAI(_ScriptedAssisGoAIService):
            def chat_turn_step(
                self,
                *,
                messages: list[dict[str, Any]],
                tools: list[dict[str, Any]] | None = None,
                max_tokens: int = 900,
                stream: bool = True,
                on_text_chunk: Callable[[str], None] | None = None,
                cancel_check: Callable[[], bool] | None = None,
            ) -> tuple[AIChatCompletionResponse, str, str]:
                self.call_count += 1
                self.received_messages.append([dict(m) for m in messages])
                resp = self._responses.pop(0)
                if resp.content and on_text_chunk is not None:
                    for i in range(0, len(resp.content), 5):
                        on_text_chunk(resp.content[i : i + 5])
                return resp, "local_sidecar", "qwen2.5-0.5b-instruct"

        # Escenario 1: texto introductorio + JSON directo
        eco_ai_1 = _ChunkedEcoIntroAI(
            responses=[
                AIChatCompletionResponse(
                    content=(
                        "Claro, revisaré la fecha primero.\n"
                        '{"tool_call": {"name": "get_current_datetime", "arguments": {}}}'
                    ),
                    tool_calls=(),
                ),
                AIChatCompletionResponse(
                    content="Hoy es jueves 24 de diciembre de 2026.",
                    tool_calls=(),
                ),
            ],
            mode=AIMode.LOCAL_SIDECAR,
            eco_local=True,
        )
        uc1 = ExecuteAssisGoTurnUseCase(
            uow_factory=container.create_uow,
            ai_service=eco_ai_1,
            context_builder=container.execute_assisgo_turn_uc._context_builder,
            tool_registry=container.execute_assisgo_turn_uc._tool_registry,
            event_bus=container.event_bus,
        )
        chunks_1: list[str] = []
        res1 = uc1.execute(
            SendAssisGoMessageCommand(
                user_message="¿Qué fecha es hoy?",
                reference_now=datetime(2026, 12, 24, 10, 0, tzinfo=ZoneInfo("America/Bogota")),
            ),
            on_text_chunk=chunks_1.append,
        )
        streamed_1 = "".join(chunks_1)
        assert "tool_call" not in streamed_1
        assert "get_current_datetime" not in streamed_1
        assert '{"tool_call"' not in streamed_1
        assert "Hoy es jueves 24 de diciembre de 2026." in streamed_1
        assert res1.read_tools_executed == ("get_current_datetime",)

        # Escenario 2: texto introductorio con llaves previas + bloque Markdown ```json
        eco_ai_2 = _ChunkedEcoIntroAI(
            responses=[
                AIChatCompletionResponse(
                    content=(
                        "Para {esta semana}, consultaré ahora:\n"
                        "```json\n"
                        '{"tool_call": {"name": "get_current_datetime", "arguments": {}}}\n'
                        "```"
                    ),
                    tool_calls=(),
                ),
                AIChatCompletionResponse(
                    content="Listo, hoy es 24 de diciembre.",
                    tool_calls=(),
                ),
            ],
            mode=AIMode.LOCAL_SIDECAR,
            eco_local=True,
        )
        uc2 = ExecuteAssisGoTurnUseCase(
            uow_factory=container.create_uow,
            ai_service=eco_ai_2,
            context_builder=container.execute_assisgo_turn_uc._context_builder,
            tool_registry=container.execute_assisgo_turn_uc._tool_registry,
            event_bus=container.event_bus,
        )
        chunks_2: list[str] = []
        res2 = uc2.execute(
            SendAssisGoMessageCommand(
                user_message="Dime la fecha",
                reference_now=datetime(2026, 12, 24, 10, 0, tzinfo=ZoneInfo("America/Bogota")),
            ),
            on_text_chunk=chunks_2.append,
        )
        streamed_2 = "".join(chunks_2)
        assert "tool_call" not in streamed_2
        assert "get_current_datetime" not in streamed_2
        assert "```json" not in streamed_2
        assert "Listo, hoy es 24 de diciembre." in streamed_2
        assert res2.read_tools_executed == ("get_current_datetime",)
    finally:
        container.shutdown()


def test_audit5_r2_eco_normal_conversational_text_preserved_verbatim(tmp_path: Path) -> None:
    """Ronda 2 (#8 — H-04): texto conversacional normal (con backticks y llaves) se conserva integro."""
    container = build_app_container(
        config_dir_override=tmp_path / "cfg",
        data_dir_override=tmp_path / "data",
    )
    try:
        expected_text = (
            "Puedes organizar tu estudio para `2026-12-24` usando {opción A} o {opción B}.\n"
            "```text\nBloque 1: Repaso (45 min)\nBloque 2: Práctica (45 min)\n```\n"
            "¿Cuál prefieres?"
        )

        class _ChunkedNormalEcoAI(_ScriptedAssisGoAIService):
            def chat_turn_step(
                self,
                *,
                messages: list[dict[str, Any]],
                tools: list[dict[str, Any]] | None = None,
                max_tokens: int = 900,
                stream: bool = True,
                on_text_chunk: Callable[[str], None] | None = None,
                cancel_check: Callable[[], bool] | None = None,
            ) -> tuple[AIChatCompletionResponse, str, str]:
                self.call_count += 1
                self.received_messages.append([dict(m) for m in messages])
                resp = self._responses.pop(0)
                if resp.content and on_text_chunk is not None:
                    for i in range(0, len(resp.content), 6):
                        on_text_chunk(resp.content[i : i + 6])
                return resp, "local_sidecar", "qwen2.5-0.5b-instruct"

        eco_ai = _ChunkedNormalEcoAI(
            responses=[AIChatCompletionResponse(content=expected_text, tool_calls=())],
            mode=AIMode.LOCAL_SIDECAR,
            eco_local=True,
        )
        uc = ExecuteAssisGoTurnUseCase(
            uow_factory=container.create_uow,
            ai_service=eco_ai,
            context_builder=container.execute_assisgo_turn_uc._context_builder,
            tool_registry=container.execute_assisgo_turn_uc._tool_registry,
            event_bus=container.event_bus,
        )
        chunks: list[str] = []
        res = uc.execute(
            SendAssisGoMessageCommand(
                user_message="Dame opciones de estudio",
                reference_now=datetime(2026, 12, 24, 10, 0, tzinfo=ZoneInfo("America/Bogota")),
            ),
            on_text_chunk=chunks.append,
        )
        assert "".join(chunks) == expected_text
        assert res.assistant_message is not None
        assert res.assistant_message.contenido == expected_text
        assert res.read_tools_executed == ()
    finally:
        container.shutdown()


# =============================================================================
# PRUEBAS OBLIGATORIAS AUDITORÍA 5 — RONDA 3 (H-01, H-02, H-03 — 10 requisitos)
# =============================================================================


def _sample_ics_bytes(uid: str = "r3-ext-ev-1", summary: str = "Clase Externa Sync") -> bytes:
    return (
        "BEGIN:VCALENDAR\r\n"
        "VERSION:2.0\r\n"
        "PRODID:-//NEXORA Test//ES\r\n"
        "BEGIN:VEVENT\r\n"
        f"UID:{uid}\r\n"
        "DTSTAMP:20261225T100000Z\r\n"
        "DTSTART:20261227T140000Z\r\n"
        "DTEND:20261227T150000Z\r\n"
        f"SUMMARY:{summary}\r\n"
        "END:VEVENT\r\n"
        "END:VCALENDAR\r\n"
    ).encode()


def test_audit5_r3_external_identical_creation_never_confirms_assisgo_op(tmp_path: Path) -> None:
    """Ronda 3 (#1 — H-01): creacion identica por actor externo NO confirma la operacion de AssisGo."""
    container = build_app_container(
        config_dir_override=tmp_path / "cfg",
        data_dir_override=tmp_path / "data",
    )
    try:
        ref_now = datetime(2026, 12, 25, 10, 0, tzinfo=ZoneInfo("America/Bogota"))
        reg = container.execute_assisgo_turn_uc._tool_registry
        proposal = reg.prepare_write_tool(
            "prepare_create_activity",
            {
                "nombre": "Informe Identico",
                "fecha_entrega": "2026-12-30",
                "categoria": "taller",
                "prioridad": "alta",
                "tiempo_estimado_min": 90,
            },
            daily_load=DailyLoadSettingsSnapshot(),
            timezone_name="America/Bogota",
            reference_now=ref_now,
        )
        op_id = _create_pending_op(container, proposal, title="R3-ExtCreate")
        with container.create_uow() as uow:
            assert uow.assisgo_repo.claim_operation_for_execution(
                op_id, expected_fingerprint=proposal.state_fingerprint, now_utc=ref_now
            )
            uow.commit()

        # Un actor externo (Tasks UI) crea una actividad 100% identica
        from nexora.domain.enums.domain_enums import TaskCategory, TaskPriority

        container.manage_activities_uc.create_activity(
            CreateActivityCommand(
                nombre="Informe Identico",
                fecha_entrega=date(2026, 12, 30),
                categoria=TaskCategory.TALLER,
                prioridad=TaskPriority.HIGH,
                tiempo_estimado_min=90,
            )
        )

        # Recuperacion NO debe marcar CONFIRMED (sin recibo transaccional -> FAILED incierto)
        recovered = container.confirm_assisgo_op_uc.recover_interrupted_operations(
            timezone_name="America/Bogota", startup=True
        )
        assert len(recovered) == 1
        assert recovered[0].estado == AssisGoOperationStatus.FAILED
        assert recovered[0].resultado.get("uncertain") is True
    finally:
        container.shutdown()


def test_audit5_r3_edit_matching_preexisting_state_never_confirms_assisgo_op(
    tmp_path: Path,
) -> None:
    """Ronda 3 (#2 — H-01): edicion cuyo estado final ya coincidia antes NO confirma la operacion."""
    container = build_app_container(
        config_dir_override=tmp_path / "cfg",
        data_dir_override=tmp_path / "data",
    )
    try:
        ref_now = datetime(2026, 12, 25, 10, 0, tzinfo=ZoneInfo("America/Bogota"))
        act = container.manage_activities_uc.create_activity(
            CreateActivityCommand(
                nombre="Nombre Ya Coincidente",
                fecha_entrega=date(2026, 12, 30),
                tiempo_estimado_min=60,
            )
        )
        assert act.id is not None

        reg = container.execute_assisgo_turn_uc._tool_registry
        proposal = reg.prepare_write_tool(
            "prepare_edit_activity",
            {"activity_id": act.id, "nombre": "Nombre Ya Coincidente"},
            daily_load=DailyLoadSettingsSnapshot(),
            timezone_name="America/Bogota",
            reference_now=ref_now,
        )
        op_id = _create_pending_op(container, proposal, title="R3-PreMatchEdit")
        with container.create_uow() as uow:
            assert uow.assisgo_repo.claim_operation_for_execution(
                op_id, expected_fingerprint=proposal.state_fingerprint, now_utc=ref_now
            )
            uow.commit()

        # Interrupcion antes de ejecutar: aunque el nombre ya coincide, NO hay recibo -> FAILED
        recovered = container.confirm_assisgo_op_uc.recover_interrupted_operations(
            timezone_name="America/Bogota", startup=True
        )
        assert len(recovered) == 1
        assert recovered[0].estado == AssisGoOperationStatus.FAILED
        assert recovered[0].resultado.get("uncertain") is True
    finally:
        container.shutdown()


def test_audit5_r3_already_completed_activity_never_satisfies_recovery(tmp_path: Path) -> None:
    """Ronda 3 (#3 — H-01): actividad ya completada antes o externamente NO confirma la recuperacion."""
    from nexora.application.dto.tasks_dto import ChangeActivityStatusCommand
    from nexora.domain.enums.domain_enums import StateChangeOrigin, TaskStatus

    container = build_app_container(
        config_dir_override=tmp_path / "cfg",
        data_dir_override=tmp_path / "data",
    )
    try:
        ref_now = datetime(2026, 12, 25, 10, 0, tzinfo=ZoneInfo("America/Bogota"))
        act_pre = container.manage_activities_uc.create_activity(
            CreateActivityCommand(
                nombre="Ya Finalizada Antes",
                fecha_entrega=date(2026, 12, 30),
                tiempo_estimado_min=60,
            )
        )
        assert act_pre.id is not None
        container.manage_activities_uc.change_status(
            ChangeActivityStatusCommand(
                activity_id=act_pre.id,
                new_status=TaskStatus.COMPLETED,
                confirmed_by_user=True,
                origin=StateChangeOrigin.MANUAL,
            )
        )

        reg = container.execute_assisgo_turn_uc._tool_registry
        # Escenario A: ya estaba COMPLETED al preparar y se interrumpe
        prop_a = reg.prepare_write_tool(
            "prepare_complete_activity",
            {"activity_id": act_pre.id},
            daily_load=DailyLoadSettingsSnapshot(),
            timezone_name="America/Bogota",
            reference_now=ref_now,
        )
        op_a = _create_pending_op(container, prop_a, title="R3-AlreadyDone")
        with container.create_uow() as uow:
            assert uow.assisgo_repo.claim_operation_for_execution(
                op_a, expected_fingerprint=prop_a.state_fingerprint, now_utc=ref_now
            )
            uow.commit()
        rec_a = container.confirm_assisgo_op_uc.recover_interrupted_operations(
            timezone_name="America/Bogota", startup=True
        )
        assert rec_a[0].estado == AssisGoOperationStatus.FAILED
        assert rec_a[0].resultado.get("uncertain") is True

        # Escenario B: estaba PENDING al preparar, pero un actor externo la completo durante la interrupcion
        act_ext = container.manage_activities_uc.create_activity(
            CreateActivityCommand(
                nombre="Completada Por Usuario Manual",
                fecha_entrega=date(2026, 12, 30),
                tiempo_estimado_min=60,
            )
        )
        assert act_ext.id is not None
        prop_b = reg.prepare_write_tool(
            "prepare_complete_activity",
            {"activity_id": act_ext.id},
            daily_load=DailyLoadSettingsSnapshot(),
            timezone_name="America/Bogota",
            reference_now=ref_now,
        )
        op_b = _create_pending_op(container, prop_b, title="R3-ExtComplete")
        with container.create_uow() as uow:
            assert uow.assisgo_repo.claim_operation_for_execution(
                op_b, expected_fingerprint=prop_b.state_fingerprint, now_utc=ref_now
            )
            uow.commit()
        container.manage_activities_uc.change_status(
            ChangeActivityStatusCommand(
                activity_id=act_ext.id,
                new_status=TaskStatus.COMPLETED,
                confirmed_by_user=True,
                origin=StateChangeOrigin.MANUAL,
            )
        )
        rec_b = container.confirm_assisgo_op_uc.recover_interrupted_operations(
            timezone_name="America/Bogota", startup=True
        )
        assert rec_b[0].estado == AssisGoOperationStatus.FAILED
        assert rec_b[0].resultado.get("uncertain") is True
    finally:
        container.shutdown()


def test_audit5_r3_external_event_deletion_never_confirms_assisgo_op(tmp_path: Path) -> None:
    """Ronda 3 (#4 — H-01): evento eliminado externamente NO confirma la eliminacion de AssisGo."""
    from nexora.application.dto.calendar_dto import CreateCalendarEventCommand

    container = build_app_container(
        config_dir_override=tmp_path / "cfg",
        data_dir_override=tmp_path / "data",
    )
    try:
        ref_now = datetime(2026, 12, 25, 10, 0, tzinfo=ZoneInfo("America/Bogota"))
        ev = container.manage_calendar_events_uc.create_event(
            CreateCalendarEventCommand(
                titulo="Evento Borrado Externamente",
                inicio_local=datetime(2026, 12, 27, 9, 0, tzinfo=ZoneInfo("America/Bogota")),
                fin_local=datetime(2026, 12, 27, 10, 0, tzinfo=ZoneInfo("America/Bogota")),
            )
        )
        assert ev.id is not None

        reg = container.execute_assisgo_turn_uc._tool_registry
        proposal = reg.prepare_write_tool(
            "prepare_delete_event",
            {"event_id": ev.id},
            daily_load=DailyLoadSettingsSnapshot(),
            timezone_name="America/Bogota",
            reference_now=ref_now,
        )
        op_id = _create_pending_op(container, proposal, title="R3-ExtDelete")
        with container.create_uow() as uow:
            assert uow.assisgo_repo.claim_operation_for_execution(
                op_id, expected_fingerprint=proposal.state_fingerprint, now_utc=ref_now
            )
            uow.commit()

        # Eliminacion externa desde Calendar UI (sin recibo transaccional de AssisGo)
        assert container.manage_calendar_events_uc.delete_event(ev.id) is True

        recovered = container.confirm_assisgo_op_uc.recover_interrupted_operations(
            timezone_name="America/Bogota", startup=True
        )
        assert len(recovered) == 1
        assert recovered[0].estado == AssisGoOperationStatus.FAILED
        assert recovered[0].resultado.get("uncertain") is True
    finally:
        container.shutdown()


def test_audit5_r3_independent_plan_version_never_confirms_assisgo_op(tmp_path: Path) -> None:
    """Ronda 3 (#5 — H-01): version de plan creada independientemente NO confirma la operacion original."""
    from nexora.application.dto.tasks_dto import GeneratePlanCommand
    from nexora.domain.entities.tasks import MarginPolicyTable

    container = build_app_container(
        config_dir_override=tmp_path / "cfg",
        data_dir_override=tmp_path / "data",
    )
    try:
        ref_now = datetime(2026, 12, 25, 10, 0, tzinfo=ZoneInfo("America/Bogota"))
        dl = DailyLoadSettingsSnapshot()
        act = container.manage_activities_uc.create_activity(
            CreateActivityCommand(
                nombre="Actividad Plan Externo",
                fecha_entrega=date(2026, 12, 30),
                tiempo_estimado_min=120,
            )
        )
        assert act.id is not None

        reg = container.execute_assisgo_turn_uc._tool_registry
        proposal = reg.prepare_write_tool(
            "prepare_development_plan",
            {"activity_id": act.id},
            daily_load=dl,
            timezone_name="America/Bogota",
            reference_now=ref_now,
        )
        op_id = _create_pending_op(container, proposal, title="R3-ExtPlan")
        with container.create_uow() as uow:
            assert uow.assisgo_repo.claim_operation_for_execution(
                op_id, expected_fingerprint=proposal.state_fingerprint, now_utc=ref_now
            )
            uow.commit()

        # Otra accion (Tasks UI) genera independientemente el plan v1
        container.generate_plan_uc.execute(
            GeneratePlanCommand(
                actividad_id=act.id,
                daily_load=dl,
                margin_table=MarginPolicyTable(),
                reference_today=date(2026, 12, 25),
                use_ai=False,
            )
        )

        recovered = container.confirm_assisgo_op_uc.recover_interrupted_operations(
            timezone_name="America/Bogota", startup=True
        )
        assert len(recovered) == 1
        assert recovered[0].estado == AssisGoOperationStatus.FAILED
        assert recovered[0].resultado.get("uncertain") is True
    finally:
        container.shutdown()


def test_audit5_r3_independent_external_sync_never_confirms_assisgo_op(tmp_path: Path) -> None:
    """Ronda 3 (#6 — H-01): sincronizacion externa independiente NO confirma la operacion interrumpida."""
    from nexora.domain.entities.sync import IcsFetchResult, SuscripcionCalendario
    from nexora.domain.enums.domain_enums import SyncConnectionStatus, SyncProvider

    container = build_app_container(
        config_dir_override=tmp_path / "cfg",
        data_dir_override=tmp_path / "data",
    )
    try:
        ref_now = datetime(2026, 12, 25, 10, 0, tzinfo=ZoneInfo("America/Bogota"))
        dl = DailyLoadSettingsSnapshot()
        container.credential_store.set_secret("sync_r3_ext", "https://calendar.example.org/ext.ics")
        with container.create_uow() as uow:
            sub = uow.sync_repo.create_subscription(
                SuscripcionCalendario(
                    id=None,
                    usuario_id=0,
                    proveedor=SyncProvider.ICS_URL,
                    nombre="Cal Externo R3",
                    keyring_ref_id="sync_r3_ext",
                    url_masked="https://calendar.example.org/***",
                    habilitada=True,
                    estado=SyncConnectionStatus.ACTIVA,
                    last_sync_at=datetime(2026, 12, 20, 8, 0, tzinfo=ZoneInfo("UTC")),
                )
            )
            uow.commit()
        assert sub.id is not None

        class _FakeFetcher:
            def fetch_ics_feed(self, url: str, *, etag: str | None = None, last_modified: str | None = None) -> IcsFetchResult:
                return IcsFetchResult(status_code=200, not_modified=False, raw_bytes=_sample_ics_bytes(), etag='"v1"')

        container.sync_ics_subscriptions_uc._fetcher = _FakeFetcher()  # type: ignore[assignment]

        reg = container.execute_assisgo_turn_uc._tool_registry
        proposal = reg.prepare_write_tool(
            "prepare_calendar_sync",
            {"subscription_id": sub.id},
            daily_load=dl,
            timezone_name="America/Bogota",
            reference_now=ref_now,
        )
        op_id = _create_pending_op(container, proposal, title="R3-ExtSync")
        with container.create_uow() as uow:
            assert uow.assisgo_repo.claim_operation_for_execution(
                op_id, expected_fingerprint=proposal.state_fingerprint, now_utc=ref_now
            )
            uow.commit()

        # Una sincronizacion manual externa actualiza last_sync_at y crea un RegistroSincronizacion ajeno
        manual_res = container.sync_ics_subscriptions_uc.sync_subscription(sub.id, trigger="manual")
        assert manual_res.run.estado.value == "success"

        # Recuperacion de la operacion de AssisGo: NO tiene recibo ni corrida vinculada -> FAILED incierto
        recovered = container.confirm_assisgo_op_uc.recover_interrupted_operations(
            timezone_name="America/Bogota", startup=True
        )
        assert len(recovered) == 1
        assert recovered[0].estado == AssisGoOperationStatus.FAILED
        assert recovered[0].resultado.get("uncertain") is True
    finally:
        container.shutdown()


def test_audit5_r3_concurrent_modification_after_claim_and_before_mutation_blocks_stale_write(
    tmp_path: Path,
) -> None:
    """Ronda 3 (#7 — H-03 critico): protege contra cambios concurrentes entre claim y mutacion real.

    Demuestra ambas garantias:
    (A) Herramienta local de BD: el bloqueo SQLite WAL se mantiene activo DESDE el lock hasta el
        commit final de la mutacion (via transaccion compartida), impidiendo que un hilo concurrente
        de Tasks escriba entre el claim y la mutacion real.
    (B) Herramienta de I/O externo (`prepare_calendar_sync`): una modificacion concurrente sobre la
        suscripcion ocurrida DESPUES del claim y ANTES de la mutacion real es detectada por el
        `pre_commit_guard` optimista y rechazada como `EXPIRED_STALE` sin sobrescribir cambios.
    """
    import threading

    from nexora.application.dto.tasks_dto import UpdateActivityCommand
    from nexora.domain.entities.sync import IcsFetchResult, SuscripcionCalendario
    from nexora.domain.enums.domain_enums import SyncConnectionStatus, SyncProvider

    container = build_app_container(
        config_dir_override=tmp_path / "cfg",
        data_dir_override=tmp_path / "data",
    )
    try:
        ref_now = datetime(2026, 12, 25, 10, 0, tzinfo=ZoneInfo("America/Bogota"))
        dl = DailyLoadSettingsSnapshot()
        reg = container.execute_assisgo_turn_uc._tool_registry

        # --- Parte A: Herramienta local (transaccion unica con lock WAL hasta mutacion + commit) ---
        act = container.manage_activities_uc.create_activity(
            CreateActivityCommand(
                nombre="Actividad Atomica R3",
                fecha_entrega=date(2026, 12, 30),
                tiempo_estimado_min=60,
            )
        )
        assert act.id is not None
        prop_edit = reg.prepare_write_tool(
            "prepare_edit_activity",
            {"activity_id": act.id, "nombre": "Nombre Desde AssisGo"},
            daily_load=dl,
            timezone_name="America/Bogota",
            reference_now=ref_now,
        )
        op_edit_id = _create_pending_op(container, prop_edit, title="R3-SingleTxWAL")

        entered_mutation = threading.Event()
        concurrent_started = threading.Event()
        timeline: list[str] = []
        orig_exec = reg.execute_confirmed_write

        def _hooked_exec(*args: Any, **kwargs: Any) -> tuple[str, dict[str, Any]]:
            timeline.append("after_claim_before_mutation")
            entered_mutation.set()
            concurrent_started.wait(timeout=3.0)
            # Pausa real mientras el hilo concurrente intenta escribir en SQLite:
            # gracias a la transaccion compartida con lock WAL, SQLite lo bloquea hasta el commit final.
            threading.Event().wait(0.15)
            out = orig_exec(*args, **kwargs)
            timeline.append("assisgo_mutation_done")
            return out

        def _concurrent_writer() -> None:
            entered_mutation.wait(timeout=3.0)
            concurrent_started.set()
            container.manage_activities_uc.update_activity(
                UpdateActivityCommand(
                    activity_id=act.id,
                    nombre="Cambio Concurrente Posterior",
                    fecha_entrega=date(2026, 12, 30),
                )
            )
            timeline.append("concurrent_writer_committed")

        reg.execute_confirmed_write = _hooked_exec  # type: ignore[method-assign]
        t_writer = threading.Thread(target=_concurrent_writer)
        t_writer.start()
        try:
            res_a = container.confirm_assisgo_op_uc.confirm(
                ConfirmAssisGoOperationCommand(operation_id=op_edit_id, reference_now=ref_now)
            )
        finally:
            reg.execute_confirmed_write = orig_exec  # type: ignore[method-assign]
            t_writer.join(timeout=5.0)

        assert res_a.executed is True
        assert res_a.operation.estado == AssisGoOperationStatus.CONFIRMED
        # El escritor concurrente NO pudo colarse entre claim y mutacion real (serializado por SQLite)
        assert timeline.index("assisgo_mutation_done") < timeline.index("concurrent_writer_committed")
        # El cambio posterior del usuario NO fue sobrescrito por AssisGo (quedo preservado al final)
        act_final = container.manage_activities_uc.get_activity(act.id)
        assert act_final is not None and act_final.nombre == "Cambio Concurrente Posterior"

        # --- Parte B: Herramienta con I/O externo (`prepare_calendar_sync`, guard optimista) ---
        container.credential_store.set_secret("sync_r3_race", "https://calendar.example.org/race.ics")
        with container.create_uow() as uow:
            sub = uow.sync_repo.create_subscription(
                SuscripcionCalendario(
                    id=None,
                    usuario_id=0,
                    proveedor=SyncProvider.ICS_URL,
                    nombre="Cal Original",
                    keyring_ref_id="sync_r3_race",
                    url_masked="https://calendar.example.org/***",
                    habilitada=True,
                    estado=SyncConnectionStatus.ACTIVA,
                )
            )
            uow.commit()
        assert sub.id is not None

        class _RacingFetcher:
            def fetch_ics_feed(self, url: str, *, etag: str | None = None, last_modified: str | None = None) -> IcsFetchResult:
                # Modificacion concurrente ocurrida DESPUES del claim y ANTES de la mutacion real en BD
                with container.create_uow() as uow_race:
                    cur_sub = uow_race.sync_repo.get_subscription(sub.id)
                    assert cur_sub is not None
                    from dataclasses import replace as dc_replace

                    uow_race.sync_repo.update_subscription(
                        dc_replace(cur_sub, nombre="Cal Renombrado Concurrentemente")
                    )
                    uow_race.commit()
                return IcsFetchResult(
                    status_code=200,
                    not_modified=False,
                    raw_bytes=_sample_ics_bytes(uid="stale-should-not-write", summary="Evento Stale"),
                    etag='"v-stale"',
                )

        container.sync_ics_subscriptions_uc._fetcher = _RacingFetcher()  # type: ignore[assignment]
        prop_sync = reg.prepare_write_tool(
            "prepare_calendar_sync",
            {"subscription_id": sub.id},
            daily_load=dl,
            timezone_name="America/Bogota",
            reference_now=ref_now,
        )
        op_sync_id = _create_pending_op(container, prop_sync, title="R3-SyncRace")

        res_b = container.confirm_assisgo_op_uc.confirm(
            ConfirmAssisGoOperationCommand(operation_id=op_sync_id, reference_now=ref_now)
        )
        assert res_b.executed is False
        assert res_b.stale_or_expired is True
        assert res_b.operation.estado == AssisGoOperationStatus.EXPIRED_STALE

        # Ningun evento stale fue escrito y el cambio concurrente en la suscripcion se preservo intacto
        ext_events = [
            e
            for e in container.manage_calendar_events_uc.list_events()
            if e.titulo == "Evento Stale"
        ]
        assert ext_events == []
        with container.create_uow() as uow:
            sub_after = uow.sync_repo.get_subscription(sub.id)
            assert sub_after is not None
            assert sub_after.nombre == "Cal Renombrado Concurrentemente"
            assert sub_after.estado == SyncConnectionStatus.ACTIVA
    finally:
        container.shutdown()


def test_audit5_r3_external_effect_retry_with_same_idempotency_key_never_duplicates_fetch(
    tmp_path: Path,
) -> None:
    """Ronda 3 (#8 — H-02): reintento de operacion con efecto externo nunca duplica la peticion HTTP."""
    from nexora.domain.entities.sync import IcsFetchResult, SuscripcionCalendario
    from nexora.domain.enums.domain_enums import SyncConnectionStatus, SyncProvider

    container = build_app_container(
        config_dir_override=tmp_path / "cfg",
        data_dir_override=tmp_path / "data",
    )
    try:
        ref_now = datetime(2026, 12, 25, 10, 0, tzinfo=ZoneInfo("America/Bogota"))
        dl = DailyLoadSettingsSnapshot()
        container.credential_store.set_secret("sync_r3_idem", "https://calendar.example.org/idem.ics")
        with container.create_uow() as uow:
            sub = uow.sync_repo.create_subscription(
                SuscripcionCalendario(
                    id=None,
                    usuario_id=0,
                    proveedor=SyncProvider.ICS_URL,
                    nombre="Cal Idempotente",
                    keyring_ref_id="sync_r3_idem",
                    url_masked="https://calendar.example.org/***",
                    habilitada=True,
                    estado=SyncConnectionStatus.ACTIVA,
                )
            )
            uow.commit()
        assert sub.id is not None

        fetch_calls = 0

        class _CountingFetcher:
            def fetch_ics_feed(self, url: str, *, etag: str | None = None, last_modified: str | None = None) -> IcsFetchResult:
                nonlocal fetch_calls
                fetch_calls += 1
                return IcsFetchResult(
                    status_code=200,
                    not_modified=False,
                    raw_bytes=_sample_ics_bytes(uid="idem-ev-1", summary="Evento Unico Idem"),
                    etag='"v1"',
                )

        container.sync_ics_subscriptions_uc._fetcher = _CountingFetcher()  # type: ignore[assignment]
        reg = container.execute_assisgo_turn_uc._tool_registry
        prop1 = reg.prepare_write_tool(
            "prepare_calendar_sync",
            {"subscription_id": sub.id},
            daily_load=dl,
            timezone_name="America/Bogota",
            reference_now=ref_now,
        )
        prop2 = reg.prepare_write_tool(
            "prepare_calendar_sync",
            {"subscription_id": sub.id},
            daily_load=dl,
            timezone_name="America/Bogota",
            reference_now=ref_now,
        )
        op1_id = _create_pending_op(container, prop1, title="R3-SyncIdem1")
        op2_id = _create_pending_op(container, prop2, title="R3-SyncIdem2")

        idem_key = "idem-r3-external-sync-001"
        r1 = container.confirm_assisgo_op_uc.confirm(
            ConfirmAssisGoOperationCommand(
                operation_id=op1_id,
                reference_now=ref_now,
                idempotency_key=idem_key,
            )
        )
        assert r1.executed is True
        assert fetch_calls == 1

        # Reintento 1: misma operacion y misma clave
        r2 = container.confirm_assisgo_op_uc.confirm(
            ConfirmAssisGoOperationCommand(
                operation_id=op1_id,
                reference_now=ref_now + timedelta(seconds=5),
                idempotency_key=idem_key,
            )
        )
        assert r2.executed is False
        assert r2.idempotent_replay is True
        assert fetch_calls == 1

        # Reintento 2: segunda operacion distinta con la misma clave
        r3 = container.confirm_assisgo_op_uc.confirm(
            ConfirmAssisGoOperationCommand(
                operation_id=op2_id,
                reference_now=ref_now + timedelta(seconds=10),
                idempotency_key=idem_key,
            )
        )
        assert r3.executed is False
        assert r3.idempotent_replay is True
        assert fetch_calls == 1

        # Reintento 3: invocacion directa al caso de uso Sync en el limite de efecto externo
        direct_replay = container.sync_ics_subscriptions_uc.sync_subscription(
            sub.id,
            trigger="assisgo",
            idempotency_key=idem_key,
            assisgo_operation_id=op1_id,
        )
        assert fetch_calls == 1
        assert direct_replay.run.idempotency_key == idem_key
        with container.create_uow() as uow:
            runs = uow.sync_repo.list_sync_runs(conexion_id=sub.id)
            assert len(runs) == 1
    finally:
        container.shutdown()


def test_audit5_r3_postcondition_verification_across_all_11_write_tools(tmp_path: Path) -> None:
    """Ronda 3 (#9 — H-01): verifica correlacion inequivoca (positivo y negativo) para las 11 herramientas."""
    from nexora.application.dto.calendar_dto import CreateCalendarEventCommand
    from nexora.domain.entities.sync import IcsFetchResult, SuscripcionCalendario
    from nexora.domain.entities.tasks import MarginPolicyTable
    from nexora.domain.enums.domain_enums import SyncConnectionStatus, SyncProvider

    container = build_app_container(
        config_dir_override=tmp_path / "cfg",
        data_dir_override=tmp_path / "data",
    )
    try:
        ref_now = datetime(2026, 12, 25, 10, 0, tzinfo=ZoneInfo("America/Bogota"))
        dl = DailyLoadSettingsSnapshot()
        mt = MarginPolicyTable()
        reg = container.execute_assisgo_turn_uc._tool_registry

        # Sembrar entidades para probar las 11 herramientas de escritura
        act_edit = container.manage_activities_uc.create_activity(
            CreateActivityCommand(nombre="Act Editar 11", fecha_entrega=date(2026, 12, 30), tiempo_estimado_min=60)
        )
        act_complete = container.manage_activities_uc.create_activity(
            CreateActivityCommand(nombre="Act Completar 11", fecha_entrega=date(2026, 12, 30), tiempo_estimado_min=60)
        )
        act_plan = container.manage_activities_uc.create_activity(
            CreateActivityCommand(nombre="Act Plan 11", fecha_entrega=date(2026, 12, 30), tiempo_estimado_min=90)
        )
        ev_edit = container.manage_calendar_events_uc.create_event(
            CreateCalendarEventCommand(
                titulo="Ev Editar 11",
                inicio_local=datetime(2026, 12, 26, 9, 0, tzinfo=ZoneInfo("America/Bogota")),
                fin_local=datetime(2026, 12, 26, 10, 0, tzinfo=ZoneInfo("America/Bogota")),
            )
        )
        ev_del = container.manage_calendar_events_uc.create_event(
            CreateCalendarEventCommand(
                titulo="Ev Borrar 11",
                inicio_local=datetime(2026, 12, 26, 11, 0, tzinfo=ZoneInfo("America/Bogota")),
                fin_local=datetime(2026, 12, 26, 12, 0, tzinfo=ZoneInfo("America/Bogota")),
            )
        )
        ev_resched = container.manage_calendar_events_uc.create_event(
            CreateCalendarEventCommand(
                titulo="Ev Reprog 11",
                inicio_local=datetime(2026, 12, 27, 9, 0, tzinfo=ZoneInfo("America/Bogota")),
                fin_local=datetime(2026, 12, 27, 10, 0, tzinfo=ZoneInfo("America/Bogota")),
            )
        )
        container.credential_store.set_secret("sync_all11", "https://calendar.example.org/all11.ics")
        with container.create_uow() as uow:
            sub = uow.sync_repo.create_subscription(
                SuscripcionCalendario(
                    id=None,
                    usuario_id=0,
                    proveedor=SyncProvider.ICS_URL,
                    nombre="Cal All 11",
                    keyring_ref_id="sync_all11",
                    url_masked="https://calendar.example.org/***",
                    habilitada=True,
                    estado=SyncConnectionStatus.ACTIVA,
                )
            )
            uow.commit()
        assert (
            act_edit.id
            and act_complete.id
            and act_plan.id
            and ev_edit.id
            and ev_del.id
            and ev_resched.id
            and sub.id
        )

        class _OkFetcher:
            def fetch_ics_feed(self, url: str, *, etag: str | None = None, last_modified: str | None = None) -> IcsFetchResult:
                return IcsFetchResult(status_code=200, not_modified=False, raw_bytes=_sample_ics_bytes(uid="all11-ev"), etag='"v11"')

        container.sync_ics_subscriptions_uc._fetcher = _OkFetcher()  # type: ignore[assignment]

        tool_cases: list[tuple[str, dict[str, Any]]] = [
            ("prepare_create_activity", {"nombre": "Creada All11", "fecha_entrega": "2026-12-30"}),
            ("prepare_edit_activity", {"activity_id": act_edit.id, "nombre": "Editada All11"}),
            ("prepare_complete_activity", {"activity_id": act_complete.id, "nota": "Lista"}),
            (
                "prepare_create_reminder_event",
                {"titulo": "Recordatorio All11", "inicio": "2026-12-27 15:00", "fin": "2026-12-27 16:00"},
            ),
            ("prepare_edit_event", {"event_id": ev_edit.id, "titulo": "Ev Editado All11"}),
            ("prepare_delete_event", {"event_id": ev_del.id}),
            ("prepare_development_plan", {"activity_id": act_plan.id}),
            ("prepare_plan_reorganization", {"activity_id": act_plan.id, "motivo": "Reajuste All11"}),
            (
                "prepare_schedule_simulation",
                {
                    "scenario_type": "insert_hypothetical_activity",
                    "hypothetical_name": "Simulada All11",
                    "hypothetical_deadline": "2026-12-30",
                    "hypothetical_estimated_min": 60,
                },
            ),
            ("prepare_calendar_sync", {"subscription_id": sub.id}),
            (
                "prepare_session_reschedule",
                {
                    "event_id": ev_resched.id,
                    "original_date": "2026-12-27",
                    "new_inicio": "2026-12-28 14:00",
                    "new_fin": "2026-12-28 15:00",
                },
            ),
        ]
        assert len(tool_cases) == 11

        verified_tools: set[str] = set()
        for tool_name, raw_args in tool_cases:
            # 1. Negativo: reclamada e interrumpida SIN ejecutar -> FAILED (nunca CONFIRMED)
            prop_neg = reg.prepare_write_tool(
                tool_name, raw_args, daily_load=dl, timezone_name="America/Bogota", reference_now=ref_now
            )
            op_neg_id = _create_pending_op(container, prop_neg, title=f"Neg-{tool_name}")
            with container.create_uow() as uow:
                assert uow.assisgo_repo.claim_operation_for_execution(
                    op_neg_id, expected_fingerprint=prop_neg.state_fingerprint, now_utc=ref_now
                )
                uow.commit()
            rec_neg = container.confirm_assisgo_op_uc.recover_interrupted_operations(
                timezone_name="America/Bogota", startup=True
            )
            assert len(rec_neg) == 1 and rec_neg[0].estado == AssisGoOperationStatus.FAILED, (
                f"{tool_name} negativo debia ser FAILED"
            )

            # 2. Positivo: reclamada + ejecutada con recibo transaccional + interrumpida antes de CONFIRMED
            prop_pos = reg.prepare_write_tool(
                tool_name, raw_args, daily_load=dl, timezone_name="America/Bogota", reference_now=ref_now
            )
            op_pos_id = _create_pending_op(container, prop_pos, title=f"Pos-{tool_name}")
            with container.create_uow() as uow:
                claimed_pos = uow.assisgo_repo.claim_operation_for_execution(
                    op_pos_id, expected_fingerprint=prop_pos.state_fingerprint, now_utc=ref_now
                )
                assert claimed_pos is not None
                uow.commit()
            reg.execute_confirmed_write(
                prop_pos.tool_name,
                prop_pos.validated_params,
                daily_load=dl,
                margin_table=mt,
                timezone_name="America/Bogota",
                reference_now=ref_now,
                operation_id=op_pos_id,
                idempotency_key=claimed_pos.idempotency_key,
                pre_state=dict(prop_pos.preview),
            )
            rec_pos = container.confirm_assisgo_op_uc.recover_interrupted_operations(
                timezone_name="America/Bogota", startup=True
            )
            assert len(rec_pos) == 1 and rec_pos[0].estado == AssisGoOperationStatus.CONFIRMED, (
                f"{tool_name} positivo con recibo debia recuperarse a CONFIRMED: {rec_pos[0].resultado}"
            )
            verified_tools.add(tool_name)

        assert len(verified_tools) == 11
    finally:
        container.shutdown()


# =============================================================================
# PRUEBAS OBLIGATORIAS H-02 AMPLIACIÓN (Ciclo de vida Sync, consultas locales, respuesta ICS)
# =============================================================================


def test_h02_ext_ordinary_assisgo_queries_make_zero_external_http_requests(tmp_path: Path) -> None:
    """H-02 ampliacion (#1): consultas ordinarias de AssisGo sobre eventos sincronizados = 0 HTTP externos."""
    from nexora.domain.entities.sync import IcsFetchResult, SuscripcionCalendario
    from nexora.domain.enums.domain_enums import SyncConnectionStatus, SyncProvider

    container = build_app_container(
        config_dir_override=tmp_path / "cfg",
        data_dir_override=tmp_path / "data",
    )
    try:
        ref_now = datetime(2026, 12, 25, 10, 0, tzinfo=ZoneInfo("America/Bogota"))
        dl = DailyLoadSettingsSnapshot()
        container.credential_store.set_secret("sync_h02_q", "https://calendar.example.org/q.ics")
        with container.create_uow() as uow:
            sub = uow.sync_repo.create_subscription(
                SuscripcionCalendario(
                    id=None,
                    usuario_id=0,
                    proveedor=SyncProvider.ICS_URL,
                    nombre="Cal Local Query",
                    keyring_ref_id="sync_h02_q",
                    url_masked="https://calendar.example.org/***",
                    habilitada=True,
                    estado=SyncConnectionStatus.ACTIVA,
                )
            )
            uow.commit()
        assert sub.id is not None

        http_calls = 0

        class _CountFetcher:
            def fetch_ics_feed(
                self,
                url: str,
                *,
                etag: str | None = None,
                last_modified: str | None = None,
            ) -> IcsFetchResult:
                nonlocal http_calls
                http_calls += 1
                return IcsFetchResult(
                    status_code=200,
                    not_modified=False,
                    raw_bytes=_sample_ics_bytes(uid="h02-local-1", summary="Reunion Sincronizada"),
                    etag='"etag-q1"',
                )

        container.sync_ics_subscriptions_uc._fetcher = _CountFetcher()  # type: ignore[assignment]

        # Sincronizacion explicita inicial: 1 peticion HTTP
        sync_res = container.sync_ics_subscriptions_uc.sync_subscription(sub.id, trigger="manual")
        assert sync_res.run.estado.value == "success"
        assert http_calls == 1

        # Consultas ordinarias de AssisGo (lecturas directas + turno conversacional completo)
        reg = container.execute_assisgo_turn_uc._tool_registry
        events_out = reg.execute_read_tool(
            "search_calendar_events",
            {"start_date": "2026-12-25", "end_date": "2026-12-30"},
            daily_load=dl,
            timezone_name="America/Bogota",
            reference_now=ref_now,
        )
        assert any("Reunion Sincronizada" in str(ev) for ev in events_out.get("eventos", []))

        reg.execute_read_tool(
            "get_free_slots",
            {"start_date": "2026-12-27", "end_date": "2026-12-27"},
            daily_load=dl,
            timezone_name="America/Bogota",
            reference_now=ref_now,
        )
        reg.execute_read_tool(
            "get_daily_load_status",
            {"target_date": "2026-12-27", "days": 2},
            daily_load=dl,
            timezone_name="America/Bogota",
            reference_now=ref_now,
        )
        sync_status = reg.execute_read_tool(
            "get_sync_status",
            {},
            daily_load=dl,
            timezone_name="America/Bogota",
            reference_now=ref_now,
        )
        assert sync_status["total_suscripciones"] == 1

        # Turno conversacional completo de AssisGo leyendo eventos sincronizados
        scripted_ai = _ScriptedAssisGoAIService(
            responses=[
                AIChatCompletionResponse(
                    content="",
                    tool_calls=(
                        AIToolCall(
                            id="tc_1",
                            name="search_calendar_events",
                            arguments_json='{"start_date": "2026-12-25", "end_date": "2026-12-30"}',
                        ),
                    ),
                ),
                AIChatCompletionResponse(
                    content="Tienes 'Reunion Sincronizada' el 27 de diciembre.",
                    tool_calls=(),
                ),
            ]
        )
        turn_uc = ExecuteAssisGoTurnUseCase(
            uow_factory=container.create_uow,
            ai_service=scripted_ai,
            context_builder=container.execute_assisgo_turn_uc._context_builder,
            tool_registry=reg,
            event_bus=container.event_bus,
        )
        turn_res = turn_uc.execute(
            SendAssisGoMessageCommand(
                user_message="¿Qué eventos tengo esta semana?",
                reference_now=ref_now,
            )
        )
        assert turn_res.read_tools_executed == ("search_calendar_events",)
        # CERO peticiones HTTP adicionales durante todas las consultas de AssisGo
        assert http_calls == 1
    finally:
        container.shutdown()


def test_h02_ext_explicit_sync_persists_intent_before_http_and_releases_sqlite_lock(
    tmp_path: Path,
) -> None:
    """H-02 ampliacion (#2 y #4): persiste idempotency_key/RUNNING antes del HTTP sin bloquear SQLite."""
    from nexora.domain.entities.sync import IcsFetchResult, SuscripcionCalendario
    from nexora.domain.enums.domain_enums import SyncConnectionStatus, SyncProvider, SyncRunStatus

    container = build_app_container(
        config_dir_override=tmp_path / "cfg",
        data_dir_override=tmp_path / "data",
    )
    try:
        ref_now = datetime(2026, 12, 25, 10, 0, tzinfo=ZoneInfo("America/Bogota"))
        dl = DailyLoadSettingsSnapshot()
        container.credential_store.set_secret("sync_h02_early", "https://calendar.example.org/early.ics")
        with container.create_uow() as uow:
            sub = uow.sync_repo.create_subscription(
                SuscripcionCalendario(
                    id=None,
                    usuario_id=0,
                    proveedor=SyncProvider.ICS_URL,
                    nombre="Cal Early Persist",
                    keyring_ref_id="sync_h02_early",
                    url_masked="https://calendar.example.org/***",
                    habilitada=True,
                    estado=SyncConnectionStatus.ACTIVA,
                )
            )
            uow.commit()
        assert sub.id is not None

        observed_in_http: dict[str, Any] = {}

        class _InspectingFetcher:
            def fetch_ics_feed(
                self,
                url: str,
                *,
                etag: str | None = None,
                last_modified: str | None = None,
            ) -> IcsFetchResult:
                # Durante la peticion HTTP:
                # 1) La corrida RUNNING con idempotency_key y assisgo_operation_id YA debe estar persistida
                with container.create_uow() as uow_check:
                    run_row = uow_check.sync_repo.get_sync_run_by_idempotency_key("idem-early-001")
                    observed_in_http["run_found"] = run_row is not None
                    if run_row is not None:
                        observed_in_http["estado"] = run_row.estado
                        observed_in_http["conexion_id"] = run_row.conexion_id
                        observed_in_http["assisgo_operation_id"] = run_row.assisgo_operation_id
                        observed_in_http["has_iniciado_at"] = run_row.iniciado_at is not None
                # 2) Ninguna transaccion de escritura SQLite debe estar abierta durante HTTP
                act_during_http = container.manage_activities_uc.create_activity(
                    CreateActivityCommand(
                        nombre="Actividad Creada Durante HTTP",
                        fecha_entrega=date(2026, 12, 30),
                        tiempo_estimado_min=30,
                    )
                )
                observed_in_http["sqlite_writable_during_http"] = act_during_http.id is not None
                return IcsFetchResult(
                    status_code=200,
                    not_modified=False,
                    raw_bytes=_sample_ics_bytes(uid="early-ev-1", summary="Evento Explicito Sync"),
                    etag='"etag-early-1"',
                    last_modified="Fri, 25 Dec 2026 10:00:00 GMT",
                )

        container.sync_ics_subscriptions_uc._fetcher = _InspectingFetcher()  # type: ignore[assignment]
        reg = container.execute_assisgo_turn_uc._tool_registry
        prop = reg.prepare_write_tool(
            "prepare_calendar_sync",
            {"subscription_id": sub.id},
            daily_load=dl,
            timezone_name="America/Bogota",
            reference_now=ref_now,
        )
        op_id = _create_pending_op(container, prop, title="H02-EarlyPersist")
        res = container.confirm_assisgo_op_uc.confirm(
            ConfirmAssisGoOperationCommand(
                operation_id=op_id,
                reference_now=ref_now,
                idempotency_key="idem-early-001",
            )
        )
        assert res.executed is True
        assert observed_in_http["run_found"] is True
        assert observed_in_http["estado"] == SyncRunStatus.RUNNING
        assert observed_in_http["conexion_id"] == sub.id
        assert observed_in_http["assisgo_operation_id"] == op_id
        assert observed_in_http["has_iniciado_at"] is True
        assert observed_in_http["sqlite_writable_during_http"] is True
        assert any(
            e.titulo == "Evento Explicito Sync"
            for e in container.manage_calendar_events_uc.list_events()
        )
    finally:
        container.shutdown()


def test_h02_ext_interruption_after_persisting_ics_response_recovers_without_redownload(
    tmp_path: Path,
) -> None:
    """H-02 ampliacion (#3 y #4): interrupcion tras persistir respuesta ICS recupera con 0 descargas extra."""
    from nexora.domain.entities.sync import IcsFetchResult, SuscripcionCalendario
    from nexora.domain.enums.domain_enums import SyncConnectionStatus, SyncProvider, SyncRunStatus

    container = build_app_container(
        config_dir_override=tmp_path / "cfg",
        data_dir_override=tmp_path / "data",
    )
    try:
        ref_now = datetime(2026, 12, 25, 10, 0, tzinfo=ZoneInfo("America/Bogota"))
        dl = DailyLoadSettingsSnapshot()
        container.credential_store.set_secret("sync_h02_res", "https://calendar.example.org/res.ics")
        container.credential_store.set_secret("sync_h02_res2", "https://calendar.example.org/res2.ics")
        with container.create_uow() as uow:
            sub1 = uow.sync_repo.create_subscription(
                SuscripcionCalendario(
                    id=None,
                    usuario_id=0,
                    proveedor=SyncProvider.ICS_URL,
                    nombre="Cal Recovery Retry",
                    keyring_ref_id="sync_h02_res",
                    url_masked="https://calendar.example.org/***",
                    habilitada=True,
                    estado=SyncConnectionStatus.ACTIVA,
                )
            )
            sub2 = uow.sync_repo.create_subscription(
                SuscripcionCalendario(
                    id=None,
                    usuario_id=0,
                    proveedor=SyncProvider.ICS_URL,
                    nombre="Cal Recovery Boot",
                    keyring_ref_id="sync_h02_res2",
                    url_masked="https://calendar.example.org/***",
                    habilitada=True,
                    estado=SyncConnectionStatus.ACTIVA,
                )
            )
            uow.commit()
        assert sub1.id is not None and sub2.id is not None

        downloads = 0

        class _CountOnceFetcher:
            def fetch_ics_feed(
                self,
                url: str,
                *,
                etag: str | None = None,
                last_modified: str | None = None,
            ) -> IcsFetchResult:
                nonlocal downloads
                downloads += 1
                uid = "persisted-ev-1" if "res.ics" in url else "persisted-ev-2"
                title = "Evento Persistido 1" if "res.ics" in url else "Evento Persistido 2"
                return IcsFetchResult(
                    status_code=200,
                    not_modified=False,
                    raw_bytes=_sample_ics_bytes(uid=uid, summary=title),
                    etag=f'"etag-p-{downloads}"',
                )

        container.sync_ics_subscriptions_uc._fetcher = _CountOnceFetcher()  # type: ignore[assignment]

        # --- Caso A: Caida abrupta tras persistir respuesta ICS -> reintento con misma clave sin 2a descarga ---
        orig_parse = container.sync_ics_subscriptions_uc._parser.parse_ics_bytes_detailed
        crashed_once = False

        class _SimulatedCrash(BaseException):
            pass

        def _crash_first_parse(*args: Any, **kwargs: Any) -> Any:
            nonlocal crashed_once
            if not crashed_once:
                crashed_once = True
                raise _SimulatedCrash("Simulated abrupt crash after ICS response persisted")
            return orig_parse(*args, **kwargs)

        container.sync_ics_subscriptions_uc._parser.parse_ics_bytes_detailed = _crash_first_parse  # type: ignore[method-assign]
        try:
            with pytest.raises(_SimulatedCrash):
                container.sync_ics_subscriptions_uc.sync_subscription(
                    sub1.id,
                    trigger="assisgo",
                    idempotency_key="idem-persisted-retry-1",
                )
        finally:
            container.sync_ics_subscriptions_uc._parser.parse_ics_bytes_detailed = orig_parse  # type: ignore[method-assign]

        assert downloads == 1
        with container.create_uow() as uow:
            interrupted_run = uow.sync_repo.get_sync_run_by_idempotency_key("idem-persisted-retry-1")
            assert interrupted_run is not None
            assert interrupted_run.estado == SyncRunStatus.RUNNING
            assert interrupted_run.has_persisted_response is True
            assert interrupted_run.response_payload_bytes is not None
        assert not any(
            e.titulo == "Evento Persistido 1"
            for e in container.manage_calendar_events_uc.list_events()
        )

        # Reintentar con la MISMA clave: reutiliza respuesta persistida -> 0 descargas adicionales!
        recovered_retry = container.sync_ics_subscriptions_uc.sync_subscription(
            sub1.id,
            trigger="assisgo",
            idempotency_key="idem-persisted-retry-1",
        )
        assert downloads == 1
        assert recovered_retry.run.estado == SyncRunStatus.SUCCESS
        assert recovered_retry.run.creados == 1
        matching_1 = [
            e
            for e in container.manage_calendar_events_uc.list_events()
            if e.titulo == "Evento Persistido 1"
        ]
        assert len(matching_1) == 1

        # Reintento posterior con la misma clave -> no duplica aplicacion ni descarga
        replay_again = container.sync_ics_subscriptions_uc.sync_subscription(
            sub1.id,
            trigger="assisgo",
            idempotency_key="idem-persisted-retry-1",
        )
        assert downloads == 1
        assert replay_again.run.id == recovered_retry.run.id
        assert (
            len(
                [
                    e
                    for e in container.manage_calendar_events_uc.list_events()
                    if e.titulo == "Evento Persistido 1"
                ]
            )
            == 1
        )

        # --- Caso B: Caida abrupta en operacion AssisGo -> recuperacion al arranque sin 2a descarga ---
        reg = container.execute_assisgo_turn_uc._tool_registry
        prop2 = reg.prepare_write_tool(
            "prepare_calendar_sync",
            {"subscription_id": sub2.id},
            daily_load=dl,
            timezone_name="America/Bogota",
            reference_now=ref_now,
        )
        op2_id = _create_pending_op(container, prop2, title="H02-BootRecover")

        crashed_b = False

        def _crash_boot_parse(*args: Any, **kwargs: Any) -> Any:
            nonlocal crashed_b
            if not crashed_b:
                crashed_b = True
                raise _SimulatedCrash("Simulated crash before apply on AssisGo sync")
            return orig_parse(*args, **kwargs)

        container.sync_ics_subscriptions_uc._parser.parse_ics_bytes_detailed = _crash_boot_parse  # type: ignore[method-assign]
        try:
            with pytest.raises(_SimulatedCrash):
                container.confirm_assisgo_op_uc.confirm(
                    ConfirmAssisGoOperationCommand(
                        operation_id=op2_id,
                        reference_now=ref_now,
                        idempotency_key="idem-persisted-boot-2",
                    )
                )
        finally:
            container.sync_ics_subscriptions_uc._parser.parse_ics_bytes_detailed = orig_parse  # type: ignore[method-assign]

        assert downloads == 2
        # Arranque normal: recover_abandoned_runs aplica la respuesta persistida sin 2a descarga
        boot_sync_rec = container.sync_ics_subscriptions_uc.recover_abandoned_runs(startup=True)
        assert downloads == 2
        assert len(boot_sync_rec) == 1
        assert boot_sync_rec[0].estado == SyncRunStatus.SUCCESS
        assert any(
            e.titulo == "Evento Persistido 2"
            for e in container.manage_calendar_events_uc.list_events()
        )
        # Y la recuperacion de AssisGo reconcilia op2 a CONFIRMED gracias al recibo transaccional
        boot_op_rec = container.confirm_assisgo_op_uc.recover_interrupted_operations(startup=True)
        assert len(boot_op_rec) == 1
        assert boot_op_rec[0].estado == AssisGoOperationStatus.CONFIRMED
    finally:
        container.shutdown()


def test_h02_ext_uncertain_interrupted_request_never_falsely_completes_or_auto_retries(
    tmp_path: Path,
) -> None:
    """H-02 ampliacion (#5): interrupcion en estado de red incierto no confirma ni repite HTTP."""
    from nexora.domain.entities.sync import IcsFetchResult, SuscripcionCalendario
    from nexora.domain.enums.domain_enums import SyncConnectionStatus, SyncProvider, SyncRunStatus
    from nexora.domain.exceptions.errors import SyncNetworkUncertainError

    container = build_app_container(
        config_dir_override=tmp_path / "cfg",
        data_dir_override=tmp_path / "data",
    )
    try:
        ref_now = datetime(2026, 12, 25, 10, 0, tzinfo=ZoneInfo("America/Bogota"))
        dl = DailyLoadSettingsSnapshot()
        container.credential_store.set_secret("sync_h02_unc", "https://calendar.example.org/unc.ics")
        with container.create_uow() as uow:
            sub = uow.sync_repo.create_subscription(
                SuscripcionCalendario(
                    id=None,
                    usuario_id=0,
                    proveedor=SyncProvider.ICS_URL,
                    nombre="Cal Uncertain",
                    keyring_ref_id="sync_h02_unc",
                    url_masked="https://calendar.example.org/***",
                    habilitada=True,
                    estado=SyncConnectionStatus.ACTIVA,
                )
            )
            uow.commit()
        assert sub.id is not None

        http_attempts = 0

        class _CrashMidHttp(BaseException):
            pass

        class _CrashingFetcher:
            def fetch_ics_feed(
                self,
                url: str,
                *,
                etag: str | None = None,
                last_modified: str | None = None,
            ) -> IcsFetchResult:
                nonlocal http_attempts
                http_attempts += 1
                raise _CrashMidHttp("Power loss while awaiting HTTP response")

        container.sync_ics_subscriptions_uc._fetcher = _CrashingFetcher()  # type: ignore[assignment]
        reg = container.execute_assisgo_turn_uc._tool_registry
        prop = reg.prepare_write_tool(
            "prepare_calendar_sync",
            {"subscription_id": sub.id},
            daily_load=dl,
            timezone_name="America/Bogota",
            reference_now=ref_now,
        )
        op_id = _create_pending_op(container, prop, title="H02-Uncertain")

        with pytest.raises(_CrashMidHttp):
            container.confirm_assisgo_op_uc.confirm(
                ConfirmAssisGoOperationCommand(
                    operation_id=op_id,
                    reference_now=ref_now,
                    idempotency_key="idem-uncertain-001",
                )
            )
        assert http_attempts == 1

        # Reintentar con la misma clave estando en estado incierto (sin respuesta persistida):
        # debe lanzar SyncNetworkUncertainError SIN repetir la peticion HTTP
        with pytest.raises(SyncNetworkUncertainError):
            container.sync_ics_subscriptions_uc.sync_subscription(
                sub.id,
                trigger="assisgo",
                idempotency_key="idem-uncertain-001",
                assisgo_operation_id=op_id,
            )
        assert http_attempts == 1

        # Recuperacion al reiniciar: marca corrida Sync como FAILED (nunca SUCCESS) y 0 HTTP extra
        rec_runs = container.sync_ics_subscriptions_uc.recover_abandoned_runs(startup=True)
        assert http_attempts == 1
        assert len(rec_runs) == 1
        assert rec_runs[0].estado == SyncRunStatus.FAILED
        assert "incierto" in rec_runs[0].detalle_errores_json.lower()

        # Recuperacion de AssisGo: marca la operacion como FAILED (jamas CONFIRMED)
        rec_ops = container.confirm_assisgo_op_uc.recover_interrupted_operations(startup=True)
        assert len(rec_ops) == 1
        assert rec_ops[0].estado == AssisGoOperationStatus.FAILED
    finally:
        container.shutdown()


def test_h02_ext_reuses_etag_and_last_modified_across_conditional_syncs(tmp_path: Path) -> None:
    """H-02 ampliacion (#6): reutilizacion correcta de ETag y Last-Modified (HTTP 304 Not Modified)."""
    from nexora.domain.entities.sync import IcsFetchResult, SuscripcionCalendario
    from nexora.domain.enums.domain_enums import SyncConnectionStatus, SyncProvider, SyncRunStatus

    container = build_app_container(
        config_dir_override=tmp_path / "cfg",
        data_dir_override=tmp_path / "data",
    )
    try:
        container.credential_store.set_secret("sync_h02_etag", "https://calendar.example.org/etag.ics")
        with container.create_uow() as uow:
            sub = uow.sync_repo.create_subscription(
                SuscripcionCalendario(
                    id=None,
                    usuario_id=0,
                    proveedor=SyncProvider.ICS_URL,
                    nombre="Cal ETag",
                    keyring_ref_id="sync_h02_etag",
                    url_masked="https://calendar.example.org/***",
                    habilitada=True,
                    estado=SyncConnectionStatus.ACTIVA,
                )
            )
            uow.commit()
        assert sub.id is not None

        seen_headers: list[tuple[str | None, str | None]] = []

        class _ConditionalFetcher:
            def fetch_ics_feed(
                self,
                url: str,
                *,
                etag: str | None = None,
                last_modified: str | None = None,
            ) -> IcsFetchResult:
                seen_headers.append((etag, last_modified))
                if etag == '"etag-cond-1"' and last_modified == "Fri, 25 Dec 2026 11:00:00 GMT":
                    return IcsFetchResult(
                        status_code=304,
                        not_modified=True,
                        raw_bytes=b"",
                        etag=etag,
                        last_modified=last_modified,
                    )
                return IcsFetchResult(
                    status_code=200,
                    not_modified=False,
                    raw_bytes=_sample_ics_bytes(uid="etag-ev-1", summary="Evento Con ETag"),
                    etag='"etag-cond-1"',
                    last_modified="Fri, 25 Dec 2026 11:00:00 GMT",
                )

        container.sync_ics_subscriptions_uc._fetcher = _ConditionalFetcher()  # type: ignore[assignment]

        # 1a sincronizacion: 200 OK y guarda ETag + Last-Modified
        r1 = container.sync_ics_subscriptions_uc.sync_subscription(
            sub.id, trigger="manual", idempotency_key="idem-cond-1"
        )
        assert r1.run.estado == SyncRunStatus.SUCCESS
        assert r1.subscription.etag_http == '"etag-cond-1"'
        assert r1.subscription.last_modified_http == "Fri, 25 Dec 2026 11:00:00 GMT"

        # 2a sincronizacion (nueva clave): envia ETag y Last-Modified y recibe 304 Not Modified
        r2 = container.sync_ics_subscriptions_uc.sync_subscription(
            sub.id, trigger="manual", idempotency_key="idem-cond-2"
        )
        assert r2.not_modified is True
        assert r2.run.estado == SyncRunStatus.NOT_MODIFIED
        assert seen_headers == [
            (None, None),
            ('"etag-cond-1"', "Fri, 25 Dec 2026 11:00:00 GMT"),
        ]
        # Eventos existentes se preservan intactos sin duplicados
        evs = [
            e
            for e in container.manage_calendar_events_uc.list_events()
            if e.titulo == "Evento Con ETag"
        ]
        assert len(evs) == 1
    finally:
        container.shutdown()


# =============================================================================
# PRUEBAS OBLIGATORIAS AUDITORÍA 5 — H-03 Y H-04 (Lotes Sync: anti-stale y recibo global)
# =============================================================================


def _seed_three_batch_subs(container: Any, prefix: str) -> tuple[int, int, int]:
    from nexora.domain.entities.sync import SuscripcionCalendario
    from nexora.domain.enums.domain_enums import SyncConnectionStatus, SyncProvider

    ids: list[int] = []
    with container.create_uow() as uow:
        for idx in (1, 2, 3):
            ref = f"sync_{prefix}_{idx}"
            container.credential_store.set_secret(
                ref, f"https://calendar.example.org/{prefix}_{idx}.ics"
            )
            sub = uow.sync_repo.create_subscription(
                SuscripcionCalendario(
                    id=None,
                    usuario_id=0,
                    proveedor=SyncProvider.ICS_URL,
                    nombre=f"Cal {prefix} #{idx}",
                    keyring_ref_id=ref,
                    url_masked=f"https://calendar.example.org/{prefix}_{idx}/***",
                    habilitada=True,
                    estado=SyncConnectionStatus.ACTIVA,
                )
            )
            assert sub.id is not None
            ids.append(sub.id)
        uow.commit()
    return ids[0], ids[1], ids[2]


def test_h03_batch_external_modification_after_sub1_blocks_stale_sub2(tmp_path: Path) -> None:
    """H-03 (#1): lote de 3 suscripciones; cambio externo tras sub1 impide escritura stale en sub2."""
    from dataclasses import replace as dc_replace

    from nexora.domain.entities.sync import IcsFetchResult

    container = build_app_container(
        config_dir_override=tmp_path / "cfg",
        data_dir_override=tmp_path / "data",
    )
    try:
        ref_now = datetime(2026, 12, 25, 10, 0, tzinfo=ZoneInfo("America/Bogota"))
        dl = DailyLoadSettingsSnapshot()
        s1_id, s2_id, s3_id = _seed_three_batch_subs(container, "b1")

        class _RaceAfterSub1Fetcher:
            def fetch_ics_feed(
                self,
                url: str,
                *,
                etag: str | None = None,
                last_modified: str | None = None,
            ) -> IcsFetchResult:
                if "b1_1.ics" in url:
                    return IcsFetchResult(
                        status_code=200,
                        not_modified=False,
                        raw_bytes=_sample_ics_bytes(uid="b1-ev-1", summary="Evento Sub1 Valido"),
                        etag='"e1"',
                    )
                if "b1_2.ics" in url:
                    # Despues de completar sub1 y antes de aplicar sub2, un actor externo modifica sub2
                    with container.create_uow() as uow_ext:
                        cur_s2 = uow_ext.sync_repo.get_subscription(s2_id)
                        assert cur_s2 is not None
                        uow_ext.sync_repo.update_subscription(
                            dc_replace(cur_s2, nombre="Cal b1 #2 Editado Externamente")
                        )
                        uow_ext.commit()
                    return IcsFetchResult(
                        status_code=200,
                        not_modified=False,
                        raw_bytes=_sample_ics_bytes(uid="b1-ev-2", summary="Evento Sub2 Stale"),
                        etag='"e2"',
                    )
                return IcsFetchResult(
                    status_code=200,
                    not_modified=False,
                    raw_bytes=_sample_ics_bytes(uid="b1-ev-3", summary="Evento Sub3"),
                    etag='"e3"',
                )

        container.sync_ics_subscriptions_uc._fetcher = _RaceAfterSub1Fetcher()  # type: ignore[assignment]
        reg = container.execute_assisgo_turn_uc._tool_registry
        prop = reg.prepare_write_tool(
            "prepare_calendar_sync",
            {},
            daily_load=dl,
            timezone_name="America/Bogota",
            reference_now=ref_now,
        )
        op_id = _create_pending_op(container, prop, title="H03-BatchSub2Stale")

        res = container.confirm_assisgo_op_uc.confirm(
            ConfirmAssisGoOperationCommand(
                operation_id=op_id,
                reference_now=ref_now,
                idempotency_key="idem-h03-batch-sub2",
            )
        )
        assert res.executed is False
        assert res.stale_or_expired is True
        assert res.operation.estado == AssisGoOperationStatus.EXPIRED_STALE

        titles = {e.titulo for e in container.manage_calendar_events_uc.list_events()}
        assert "Evento Sub1 Valido" in titles
        assert "Evento Sub2 Stale" not in titles
        assert "Evento Sub3" not in titles

        with container.create_uow() as uow:
            s2_after = uow.sync_repo.get_subscription(s2_id)
            assert s2_after is not None and s2_after.nombre == "Cal b1 #2 Editado Externamente"
            assert uow.assisgo_repo.get_execution_audit(op_id) is None
            assert s3_id > 0
    finally:
        container.shutdown()


def test_h03_batch_external_modification_of_sub3_while_sub2_processes_blocks_stale_sub3(
    tmp_path: Path,
) -> None:
    """H-03 (#2): cambio externo en sub3 mientras se procesa sub2 impide aplicacion stale de sub3."""
    from dataclasses import replace as dc_replace

    from nexora.domain.entities.sync import IcsFetchResult

    container = build_app_container(
        config_dir_override=tmp_path / "cfg",
        data_dir_override=tmp_path / "data",
    )
    try:
        ref_now = datetime(2026, 12, 25, 10, 0, tzinfo=ZoneInfo("America/Bogota"))
        dl = DailyLoadSettingsSnapshot()
        _s1_id, _s2_id, s3_id = _seed_three_batch_subs(container, "b2")

        class _RaceDuringSub2Fetcher:
            def fetch_ics_feed(
                self,
                url: str,
                *,
                etag: str | None = None,
                last_modified: str | None = None,
            ) -> IcsFetchResult:
                if "b2_1.ics" in url:
                    return IcsFetchResult(
                        status_code=200,
                        not_modified=False,
                        raw_bytes=_sample_ics_bytes(uid="b2-ev-1", summary="Evento B2 Sub1"),
                        etag='"e1"',
                    )
                if "b2_2.ics" in url:
                    # Mientras se procesa sub2, un actor externo modifica sub3
                    with container.create_uow() as uow_ext:
                        cur_s3 = uow_ext.sync_repo.get_subscription(s3_id)
                        assert cur_s3 is not None
                        uow_ext.sync_repo.update_subscription(
                            dc_replace(cur_s3, color_hex="#9333EA", nombre="Cal b2 #3 Modificado")
                        )
                        uow_ext.commit()
                    return IcsFetchResult(
                        status_code=200,
                        not_modified=False,
                        raw_bytes=_sample_ics_bytes(uid="b2-ev-2", summary="Evento B2 Sub2"),
                        etag='"e2"',
                    )
                return IcsFetchResult(
                    status_code=200,
                    not_modified=False,
                    raw_bytes=_sample_ics_bytes(uid="b2-ev-3", summary="Evento B2 Sub3 Stale"),
                    etag='"e3"',
                )

        container.sync_ics_subscriptions_uc._fetcher = _RaceDuringSub2Fetcher()  # type: ignore[assignment]
        reg = container.execute_assisgo_turn_uc._tool_registry
        prop = reg.prepare_write_tool(
            "prepare_calendar_sync",
            {},
            daily_load=dl,
            timezone_name="America/Bogota",
            reference_now=ref_now,
        )
        op_id = _create_pending_op(container, prop, title="H03-BatchSub3Stale")

        res = container.confirm_assisgo_op_uc.confirm(
            ConfirmAssisGoOperationCommand(
                operation_id=op_id,
                reference_now=ref_now,
                idempotency_key="idem-h03-batch-sub3",
            )
        )
        assert res.executed is False
        assert res.stale_or_expired is True
        assert res.operation.estado == AssisGoOperationStatus.EXPIRED_STALE

        titles = {e.titulo for e in container.manage_calendar_events_uc.list_events()}
        assert "Evento B2 Sub1" in titles
        assert "Evento B2 Sub2" in titles
        assert "Evento B2 Sub3 Stale" not in titles

        with container.create_uow() as uow:
            s3_after = uow.sync_repo.get_subscription(s3_id)
            assert s3_after is not None and s3_after.nombre == "Cal b2 #3 Modificado"
            assert uow.assisgo_repo.get_execution_audit(op_id) is None
    finally:
        container.shutdown()


def test_h03_batch_legitimate_updates_from_prior_subs_never_invalidate_following_subs(
    tmp_path: Path,
) -> None:
    """H-03 (#3): actualizaciones legitimas de sub1 y sub2 no invalidan sub2 ni sub3."""
    from nexora.application.use_cases.sync.sync_ics_subscriptions import (
        derive_batch_subscription_idempotency_key,
    )
    from nexora.domain.entities.sync import IcsFetchResult

    container = build_app_container(
        config_dir_override=tmp_path / "cfg",
        data_dir_override=tmp_path / "data",
    )
    try:
        ref_now = datetime(2026, 12, 25, 10, 0, tzinfo=ZoneInfo("America/Bogota"))
        dl = DailyLoadSettingsSnapshot()
        s1_id, s2_id, s3_id = _seed_three_batch_subs(container, "b3")

        class _CleanBatchFetcher:
            def fetch_ics_feed(
                self,
                url: str,
                *,
                etag: str | None = None,
                last_modified: str | None = None,
            ) -> IcsFetchResult:
                idx = "1" if "b3_1" in url else ("2" if "b3_2" in url else "3")
                return IcsFetchResult(
                    status_code=200,
                    not_modified=False,
                    raw_bytes=_sample_ics_bytes(uid=f"b3-ev-{idx}", summary=f"Evento Limpio {idx}"),
                    etag=f'"e-clean-{idx}"',
                )

        container.sync_ics_subscriptions_uc._fetcher = _CleanBatchFetcher()  # type: ignore[assignment]
        reg = container.execute_assisgo_turn_uc._tool_registry
        prop = reg.prepare_write_tool(
            "prepare_calendar_sync",
            {},
            daily_load=dl,
            timezone_name="America/Bogota",
            reference_now=ref_now,
        )
        op_id = _create_pending_op(container, prop, title="H03-CleanBatch3")
        batch_key = "idem-h03-clean-batch-3"

        res = container.confirm_assisgo_op_uc.confirm(
            ConfirmAssisGoOperationCommand(
                operation_id=op_id,
                reference_now=ref_now,
                idempotency_key=batch_key,
            )
        )
        assert res.executed is True
        assert res.operation.estado == AssisGoOperationStatus.CONFIRMED

        titles = {e.titulo for e in container.manage_calendar_events_uc.list_events()}
        assert {"Evento Limpio 1", "Evento Limpio 2", "Evento Limpio 3"}.issubset(titles)

        with container.create_uow() as uow:
            audit = uow.assisgo_repo.get_execution_audit(op_id)
            assert audit is not None
            assert audit.idempotency_key == batch_key
            runs = uow.sync_repo.list_sync_runs_by_operation(op_id)
            assert len(runs) == 3
            assert {r.idempotency_key for r in runs} == {
                derive_batch_subscription_idempotency_key(batch_key, sid)
                for sid in (s1_id, s2_id, s3_id)
            }
    finally:
        container.shutdown()


def test_h04_batch_interruption_after_persisted_ics_response_recovers_without_redownload(
    tmp_path: Path,
) -> None:
    """H-04 (#4): interrupcion de lote tras persistir respuesta ICS recupera sin 2a descarga y emite recibo global."""
    from nexora.domain.entities.sync import IcsFetchResult, SuscripcionCalendario
    from nexora.domain.enums.domain_enums import SyncConnectionStatus, SyncProvider, SyncRunStatus

    container = build_app_container(
        config_dir_override=tmp_path / "cfg",
        data_dir_override=tmp_path / "data",
    )
    try:
        ref_now = datetime(2026, 12, 25, 10, 0, tzinfo=ZoneInfo("America/Bogota"))
        dl = DailyLoadSettingsSnapshot()
        with container.create_uow() as uow:
            for i in (1, 2):
                container.credential_store.set_secret(
                    f"sync_h04_one_{i}", f"https://calendar.example.org/h04_one_{i}.ics"
                )
                uow.sync_repo.create_subscription(
                    SuscripcionCalendario(
                        id=None,
                        usuario_id=0,
                        proveedor=SyncProvider.ICS_URL,
                        nombre=f"Cal H04-1 #{i}",
                        keyring_ref_id=f"sync_h04_one_{i}",
                        url_masked=f"https://calendar.example.org/h04_one_{i}/***",
                        habilitada=True,
                        estado=SyncConnectionStatus.ACTIVA,
                    )
                )
            uow.commit()

        downloads = 0

        class _BatchCountFetcher:
            def fetch_ics_feed(
                self,
                url: str,
                *,
                etag: str | None = None,
                last_modified: str | None = None,
            ) -> IcsFetchResult:
                nonlocal downloads
                downloads += 1
                idx = "1" if "one_1" in url else "2"
                return IcsFetchResult(
                    status_code=200,
                    not_modified=False,
                    raw_bytes=_sample_ics_bytes(uid=f"h04-1-ev-{idx}", summary=f"Evento H04-1 #{idx}"),
                    etag=f'"e-h04-{idx}"',
                )

        container.sync_ics_subscriptions_uc._fetcher = _BatchCountFetcher()  # type: ignore[assignment]
        reg = container.execute_assisgo_turn_uc._tool_registry
        prop = reg.prepare_write_tool(
            "prepare_calendar_sync",
            {},
            daily_load=dl,
            timezone_name="America/Bogota",
            reference_now=ref_now,
        )
        op_id = _create_pending_op(container, prop, title="H04-OnePersisted")
        batch_key = "idem-h04-batch-one-persisted"

        orig_parse = container.sync_ics_subscriptions_uc._parser.parse_ics_bytes_detailed
        parse_calls = 0

        class _CrashOnSub2Parse(BaseException):
            pass

        def _crash_second_parse(*args: Any, **kwargs: Any) -> Any:
            nonlocal parse_calls
            parse_calls += 1
            if parse_calls == 2:
                raise _CrashOnSub2Parse("Crash right after sub2 ICS response persisted")
            return orig_parse(*args, **kwargs)

        container.sync_ics_subscriptions_uc._parser.parse_ics_bytes_detailed = _crash_second_parse  # type: ignore[method-assign]
        try:
            with pytest.raises(_CrashOnSub2Parse):
                container.confirm_assisgo_op_uc.confirm(
                    ConfirmAssisGoOperationCommand(
                        operation_id=op_id,
                        reference_now=ref_now,
                        idempotency_key=batch_key,
                    )
                )
        finally:
            container.sync_ics_subscriptions_uc._parser.parse_ics_bytes_detailed = orig_parse  # type: ignore[method-assign]

        assert downloads == 2
        with container.create_uow() as uow:
            assert uow.assisgo_repo.get_execution_audit(op_id) is None

        # Recuperacion al reiniciar: procesa respuesta persistida de sub2 SIN 3a descarga
        rec_runs = container.sync_ics_subscriptions_uc.recover_abandoned_runs(startup=True)
        assert downloads == 2
        assert len(rec_runs) == 1
        assert rec_runs[0].estado == SyncRunStatus.SUCCESS

        # El recibo global del lote tiene la clave ORIGINAL (nunca una clave derivada `:s2`)
        with container.create_uow() as uow:
            audit = uow.assisgo_repo.get_execution_audit(op_id)
            assert audit is not None
            assert audit.idempotency_key == batch_key
            assert audit.post_state.get("batch") is True

        rec_ops = container.confirm_assisgo_op_uc.recover_interrupted_operations(startup=True)
        assert len(rec_ops) == 1
        assert rec_ops[0].estado == AssisGoOperationStatus.CONFIRMED
        titles = {e.titulo for e in container.manage_calendar_events_uc.list_events()}
        assert {"Evento H04-1 #1", "Evento H04-1 #2"}.issubset(titles)
    finally:
        container.shutdown()


def test_h04_batch_recovery_multiple_persisted_ics_responses_produces_single_global_receipt(
    tmp_path: Path,
) -> None:
    """H-04 (#5): recuperacion de lote con varias respuestas ICS persistidas -> 1 recibo global valido."""
    from nexora.application.use_cases.sync.sync_ics_subscriptions import (
        derive_batch_subscription_idempotency_key,
    )
    from nexora.domain.entities.sync import RegistroSincronizacion
    from nexora.domain.enums.domain_enums import SyncRunStatus

    container = build_app_container(
        config_dir_override=tmp_path / "cfg",
        data_dir_override=tmp_path / "data",
    )
    try:
        ref_now = datetime(2026, 12, 25, 10, 0, tzinfo=ZoneInfo("America/Bogota"))
        dl = DailyLoadSettingsSnapshot()
        s1_id, s2_id, s3_id = _seed_three_batch_subs(container, "h04m")

        reg = container.execute_assisgo_turn_uc._tool_registry
        prop = reg.prepare_write_tool(
            "prepare_calendar_sync",
            {},
            daily_load=dl,
            timezone_name="America/Bogota",
            reference_now=ref_now,
        )
        op_id = _create_pending_op(container, prop, title="H04-MultiPersisted")
        batch_key = "idem-h04-multi-persisted"

        # Simular lote reclamado en `executing` con sub1 completada y sub2 + sub3 interrumpidas
        # con sus respuestas ICS ya persistidas en SQLite
        now_utc = ref_now.astimezone(ZoneInfo("UTC"))
        with container.create_uow() as uow:
            claimed = uow.assisgo_repo.claim_operation_for_execution(
                op_id,
                expected_fingerprint=prop.state_fingerprint,
                now_utc=ref_now,
                override_idempotency_key=batch_key,
            )
            assert claimed is not None
            uow.sync_repo.create_sync_run(
                RegistroSincronizacion(
                    id=None,
                    conexion_id=s1_id,
                    tipo_disparo="assisgo",
                    iniciado_at=now_utc,
                    finalizado_at=now_utc,
                    estado=SyncRunStatus.SUCCESS,
                    creados=1,
                    idempotency_key=derive_batch_subscription_idempotency_key(batch_key, s1_id),
                    assisgo_operation_id=op_id,
                )
            )
            for sid, idx in ((s2_id, "2"), (s3_id, "3")):
                uow.sync_repo.create_sync_run(
                    RegistroSincronizacion(
                        id=None,
                        conexion_id=sid,
                        tipo_disparo="assisgo",
                        iniciado_at=now_utc,
                        estado=SyncRunStatus.RUNNING,
                        idempotency_key=derive_batch_subscription_idempotency_key(batch_key, sid),
                        assisgo_operation_id=op_id,
                        response_status_code=200,
                        response_not_modified=False,
                        response_etag=f'"e-m-{idx}"',
                        response_payload_bytes=_sample_ics_bytes(
                            uid=f"h04m-ev-{idx}", summary=f"Evento Multi {idx}"
                        ),
                        response_persisted_at=now_utc,
                    )
                )
            uow.commit()

        # Fetcher que fallaria si se intentara descargar de nuevo
        class _ForbidHttpFetcher:
            def fetch_ics_feed(self, *args: Any, **kwargs: Any) -> Any:
                raise AssertionError("No debe ocurrir ninguna descarga HTTP durante la recuperacion")

        container.sync_ics_subscriptions_uc._fetcher = _ForbidHttpFetcher()  # type: ignore[assignment]

        rec_runs = container.sync_ics_subscriptions_uc.recover_abandoned_runs(startup=True)
        assert len(rec_runs) == 2
        assert all(r.estado == SyncRunStatus.SUCCESS for r in rec_runs)

        with container.create_uow() as uow:
            audit = uow.assisgo_repo.get_execution_audit(op_id)
            assert audit is not None
            assert audit.idempotency_key == batch_key
            assert audit.post_state.get("batch") is True
            assert audit.post_state.get("subscription_ids") == [s1_id, s2_id, s3_id]
            # Ningun recibo individual con clave derivada debe existir
            for sid in (s1_id, s2_id, s3_id):
                derived = derive_batch_subscription_idempotency_key(batch_key, sid)
                assert uow.assisgo_repo.get_execution_audit_by_idempotency_key(derived) is None

        rec_ops = container.confirm_assisgo_op_uc.recover_interrupted_operations(startup=True)
        assert len(rec_ops) == 1
        assert rec_ops[0].estado == AssisGoOperationStatus.CONFIRMED
        titles = {e.titulo for e in container.manage_calendar_events_uc.list_events()}
        assert {"Evento Multi 2", "Evento Multi 3"}.issubset(titles)
    finally:
        container.shutdown()


def test_h04_batch_partial_completion_never_confirms_while_pending_or_uncertain(
    tmp_path: Path,
) -> None:
    """H-04 (#6): recuperacion de lote incompleto o con corrida incierta JAMAS declara CONFIRMED."""
    from nexora.application.use_cases.sync.sync_ics_subscriptions import (
        derive_batch_subscription_idempotency_key,
    )
    from nexora.domain.entities.sync import RegistroSincronizacion
    from nexora.domain.enums.domain_enums import SyncRunStatus

    container = build_app_container(
        config_dir_override=tmp_path / "cfg",
        data_dir_override=tmp_path / "data",
    )
    try:
        ref_now = datetime(2026, 12, 25, 10, 0, tzinfo=ZoneInfo("America/Bogota"))
        now_utc = ref_now.astimezone(ZoneInfo("UTC"))
        dl = DailyLoadSettingsSnapshot()
        s1_id, s2_id, s3_id = _seed_three_batch_subs(container, "h04p")
        reg = container.execute_assisgo_turn_uc._tool_registry

        # --- Subcaso A: sub1 completa, sub2 con respuesta persistida, sub3 NUNCA inicio ---
        prop_a = reg.prepare_write_tool(
            "prepare_calendar_sync", {}, daily_load=dl, timezone_name="America/Bogota", reference_now=ref_now
        )
        op_a = _create_pending_op(container, prop_a, title="H04-PartialMissingSub3")
        key_a = "idem-h04-partial-missing"
        with container.create_uow() as uow:
            assert uow.assisgo_repo.claim_operation_for_execution(
                op_a,
                expected_fingerprint=prop_a.state_fingerprint,
                now_utc=ref_now,
                override_idempotency_key=key_a,
            )
            uow.sync_repo.create_sync_run(
                RegistroSincronizacion(
                    id=None,
                    conexion_id=s1_id,
                    tipo_disparo="assisgo",
                    iniciado_at=now_utc,
                    finalizado_at=now_utc,
                    estado=SyncRunStatus.SUCCESS,
                    idempotency_key=derive_batch_subscription_idempotency_key(key_a, s1_id),
                    assisgo_operation_id=op_a,
                )
            )
            uow.sync_repo.create_sync_run(
                RegistroSincronizacion(
                    id=None,
                    conexion_id=s2_id,
                    tipo_disparo="assisgo",
                    iniciado_at=now_utc,
                    estado=SyncRunStatus.RUNNING,
                    idempotency_key=derive_batch_subscription_idempotency_key(key_a, s2_id),
                    assisgo_operation_id=op_a,
                    response_status_code=200,
                    response_not_modified=False,
                    response_payload_bytes=_sample_ics_bytes(uid="h04p-s2", summary="Ev Partial S2"),
                    response_persisted_at=now_utc,
                )
            )
            uow.commit()

        container.sync_ics_subscriptions_uc.recover_abandoned_runs(startup=True)
        with container.create_uow() as uow:
            assert uow.assisgo_repo.get_execution_audit(op_a) is None
        rec_a = container.confirm_assisgo_op_uc.recover_interrupted_operations(startup=True)
        assert len(rec_a) == 1
        assert rec_a[0].estado == AssisGoOperationStatus.FAILED

        # --- Subcaso B: sub1 y sub2 completas, sub3 en estado de red incierto (sin respuesta ICS) ---
        prop_b = reg.prepare_write_tool(
            "prepare_calendar_sync", {}, daily_load=dl, timezone_name="America/Bogota", reference_now=ref_now
        )
        op_b = _create_pending_op(container, prop_b, title="H04-PartialUncertainSub3")
        key_b = "idem-h04-partial-uncertain"
        with container.create_uow() as uow:
            assert uow.assisgo_repo.claim_operation_for_execution(
                op_b,
                expected_fingerprint=prop_b.state_fingerprint,
                now_utc=ref_now,
                override_idempotency_key=key_b,
            )
            for sid in (s1_id, s2_id):
                uow.sync_repo.create_sync_run(
                    RegistroSincronizacion(
                        id=None,
                        conexion_id=sid,
                        tipo_disparo="assisgo",
                        iniciado_at=now_utc,
                        finalizado_at=now_utc,
                        estado=SyncRunStatus.SUCCESS,
                        idempotency_key=derive_batch_subscription_idempotency_key(key_b, sid),
                        assisgo_operation_id=op_b,
                    )
                )
            uow.sync_repo.create_sync_run(
                RegistroSincronizacion(
                    id=None,
                    conexion_id=s3_id,
                    tipo_disparo="assisgo",
                    iniciado_at=now_utc,
                    estado=SyncRunStatus.RUNNING,
                    idempotency_key=derive_batch_subscription_idempotency_key(key_b, s3_id),
                    assisgo_operation_id=op_b,
                )
            )
            uow.commit()

        rec_sync_b = container.sync_ics_subscriptions_uc.recover_abandoned_runs(startup=True)
        assert len(rec_sync_b) == 1 and rec_sync_b[0].estado == SyncRunStatus.FAILED
        with container.create_uow() as uow:
            assert uow.assisgo_repo.get_execution_audit(op_b) is None
        rec_b = container.confirm_assisgo_op_uc.recover_interrupted_operations(startup=True)
        assert len(rec_b) == 1
        assert rec_b[0].estado == AssisGoOperationStatus.FAILED
    finally:
        container.shutdown()


def test_h04_batch_retry_with_same_key_never_duplicates_events_runs_or_receipts(
    tmp_path: Path,
) -> None:
    """H-04 (#7): reintento del mismo lote tras interrupcion parcial no duplica eventos, corridas ni recibos."""
    from nexora.domain.entities.sync import IcsFetchResult

    container = build_app_container(
        config_dir_override=tmp_path / "cfg",
        data_dir_override=tmp_path / "data",
    )
    try:
        ref_now = datetime(2026, 12, 25, 10, 0, tzinfo=ZoneInfo("America/Bogota"))
        dl = DailyLoadSettingsSnapshot()
        s1_id, s2_id, s3_id = _seed_three_batch_subs(container, "h04r")

        downloads: list[str] = []

        class _TrackingBatchFetcher:
            def fetch_ics_feed(
                self,
                url: str,
                *,
                etag: str | None = None,
                last_modified: str | None = None,
            ) -> IcsFetchResult:
                downloads.append(url)
                idx = "1" if "h04r_1" in url else ("2" if "h04r_2" in url else "3")
                return IcsFetchResult(
                    status_code=200,
                    not_modified=False,
                    raw_bytes=_sample_ics_bytes(uid=f"h04r-ev-{idx}", summary=f"Evento Retry {idx}"),
                    etag=f'"e-r-{idx}"',
                )

        container.sync_ics_subscriptions_uc._fetcher = _TrackingBatchFetcher()  # type: ignore[assignment]
        reg = container.execute_assisgo_turn_uc._tool_registry
        prop = reg.prepare_write_tool(
            "prepare_calendar_sync",
            {},
            daily_load=dl,
            timezone_name="America/Bogota",
            reference_now=ref_now,
        )
        op_id = _create_pending_op(container, prop, title="H04-BatchRetry")
        batch_key = "idem-h04-batch-retry-001"

        # Intento 1: sub1 completa, sub2 persiste respuesta ICS y cae antes de parsear, sub3 no inicia
        orig_parse = container.sync_ics_subscriptions_uc._parser.parse_ics_bytes_detailed
        parse_count = 0

        class _CrashMidBatch(BaseException):
            pass

        def _crash_on_second(*args: Any, **kwargs: Any) -> Any:
            nonlocal parse_count
            parse_count += 1
            if parse_count == 2:
                raise _CrashMidBatch("Crash mid-batch after sub2 response persisted")
            return orig_parse(*args, **kwargs)

        container.sync_ics_subscriptions_uc._parser.parse_ics_bytes_detailed = _crash_on_second  # type: ignore[method-assign]
        try:
            with pytest.raises(_CrashMidBatch):
                container.confirm_assisgo_op_uc.confirm(
                    ConfirmAssisGoOperationCommand(
                        operation_id=op_id,
                        reference_now=ref_now,
                        idempotency_key=batch_key,
                    )
                )
        finally:
            container.sync_ics_subscriptions_uc._parser.parse_ics_bytes_detailed = orig_parse  # type: ignore[method-assign]

        assert len(downloads) == 2  # sub1 y sub2 descargadas una sola vez

        # Reintento 1 del mismo lote: reutiliza sub1 (SUCCESS) y sub2 (respuesta persistida), solo descarga sub3
        retry_res = container.sync_ics_subscriptions_uc.sync_all_active(
            trigger="assisgo",
            idempotency_key=batch_key,
            assisgo_operation_id=op_id,
            pre_state=dict(prop.preview),
            target_subscription_ids=[s1_id, s2_id, s3_id],
        )
        assert len(downloads) == 3  # exactamente 1 descarga total por suscripcion!
        assert retry_res.total_errors == 0
        assert len(retry_res.results) == 3

        # Reintento 2 del mismo lote ya completado: 0 descargas extra, 0 duplicados, 0 conflictos UNIQUE
        replay_res = container.sync_ics_subscriptions_uc.sync_all_active(
            trigger="assisgo",
            idempotency_key=batch_key,
            assisgo_operation_id=op_id,
            pre_state=dict(prop.preview),
            target_subscription_ids=[s1_id, s2_id, s3_id],
        )
        assert len(downloads) == 3
        assert len(replay_res.results) == 3

        # Verificar integridad: 3 corridas, 3 eventos unicos, 1 solo recibo global
        with container.create_uow() as uow:
            runs = uow.sync_repo.list_sync_runs_by_operation(op_id)
            assert len(runs) == 3
            audit = uow.assisgo_repo.get_execution_audit(op_id)
            assert audit is not None
            assert audit.idempotency_key == batch_key

        ev_titles = [
            e.titulo
            for e in container.manage_calendar_events_uc.list_events()
            if e.titulo.startswith("Evento Retry ")
        ]
        assert sorted(ev_titles) == ["Evento Retry 1", "Evento Retry 2", "Evento Retry 3"]
    finally:
        container.shutdown()


# =============================================================================
# PRUEBAS OBLIGATORIAS AUDITORÍA 5 — RONDA 5 (H-03 huella completa + H-04 recibo tras fin de lote)
# =============================================================================


def _seed_external_event_for_sub(
    container: Any,
    sub_id: int,
    uid_suffix: str,
    *,
    titulo: str = "Clase Sync R5",
    descripcion: str = "Descripcion inicial",
    ubicacion: str = "Aula 101",
    todo_el_dia: bool = False,
    bloquea_disponibilidad: bool = True,
    recurrencia_rrule: str | None = None,
    exdates: tuple[date, ...] = (),
    color_hex: str = "#0E7490",
    recurrence_instance_date: date | None = None,
) -> int:
    from nexora.domain.entities.calendar import EventoCalendario
    from nexora.domain.enums.domain_enums import CalendarEventType

    with container.create_uow() as uow:
        uid = uow.calendar_repo.get_default_user_id()
        created = uow.calendar_repo.create_event(
            EventoCalendario(
                id=None,
                usuario_id=uid,
                tipo_evento=CalendarEventType.EXTERNO_SYNC,
                titulo=titulo,
                descripcion=descripcion,
                ubicacion_texto=ubicacion,
                inicio_utc=datetime(2026, 12, 27, 14, 0, tzinfo=ZoneInfo("UTC")),
                fin_utc=datetime(2026, 12, 27, 15, 0, tzinfo=ZoneInfo("UTC")),
                todo_el_dia=todo_el_dia,
                bloquea_disponibilidad=bloquea_disponibilidad,
                recurrencia_rrule=recurrencia_rrule,
                exdates=exdates,
                recurrence_instance_date=recurrence_instance_date,
                external_uid=f"icsurl:{sub_id}:{uid_suffix}",
                color_hex=color_hex,
            )
        )
        uow.commit()
    assert created.id is not None
    return created.id


def test_r5_h03_concurrent_description_change_detected_by_fingerprint_and_blocks_stale_sync(
    tmp_path: Path,
) -> None:
    """Ronda 5 (#1 — H-03): cambio concurrente en `descripcion` de evento altera huella y bloquea sync stale."""
    from sqlalchemy import text as sa_text

    from nexora.application.use_cases.sync.sync_ics_subscriptions import (
        compute_single_subscription_fingerprint,
    )
    from nexora.domain.entities.sync import IcsFetchResult

    container = build_app_container(
        config_dir_override=tmp_path / "cfg",
        data_dir_override=tmp_path / "data",
    )
    try:
        ref_now = datetime(2026, 12, 26, 10, 0, tzinfo=ZoneInfo("America/Bogota"))
        dl = DailyLoadSettingsSnapshot()
        s1_id, s2_id, _s3_id = _seed_three_batch_subs(container, "r5desc")
        ev2_id = _seed_external_event_for_sub(
            container, s2_id, "uid-desc", descripcion="Descripcion original"
        )

        with container.create_uow() as uow:
            fp_before = compute_single_subscription_fingerprint(uow, s2_id)

        class _DescRaceFetcher:
            def fetch_ics_feed(
                self,
                url: str,
                *,
                etag: str | None = None,
                last_modified: str | None = None,
            ) -> IcsFetchResult:
                if "r5desc_2.ics" in url:
                    # Cambio concurrente exclusivamente en `descripcion` del evento externo de sub2
                    with container.create_uow() as uow_mut:
                        uow_mut.session.execute(
                            sa_text(
                                "UPDATE eventos_calendario SET descripcion = :d WHERE id = :eid"
                            ),
                            {"d": "Descripcion cambiada concurrentemente", "eid": ev2_id},
                        )
                        uow_mut.commit()
                return IcsFetchResult(
                    status_code=200,
                    not_modified=False,
                    raw_bytes=_sample_ics_bytes(uid="uid-desc", summary="Clase Sync R5"),
                    etag='"e-desc"',
                )

        container.sync_ics_subscriptions_uc._fetcher = _DescRaceFetcher()  # type: ignore[assignment]
        reg = container.execute_assisgo_turn_uc._tool_registry
        prop = reg.prepare_write_tool(
            "prepare_calendar_sync", {}, daily_load=dl, timezone_name="America/Bogota", reference_now=ref_now
        )
        op_id = _create_pending_op(container, prop, title="R5-DescChange")
        res = container.confirm_assisgo_op_uc.confirm(
            ConfirmAssisGoOperationCommand(
                operation_id=op_id, reference_now=ref_now, idempotency_key="idem-r5-desc-1"
            )
        )
        assert res.executed is False
        assert res.stale_or_expired is True
        assert res.operation.estado == AssisGoOperationStatus.EXPIRED_STALE

        with container.create_uow() as uow:
            fp_after = compute_single_subscription_fingerprint(uow, s2_id)
            assert fp_after != fp_before
            ev_after = uow.calendar_repo.get_event(ev2_id)
            assert ev_after is not None
            assert ev_after.descripcion == "Descripcion cambiada concurrentemente"
            assert s1_id > 0
    finally:
        container.shutdown()


def test_r5_h03_concurrent_location_change_detected_by_fingerprint_and_blocks_stale_sync(
    tmp_path: Path,
) -> None:
    """Ronda 5 (#2 — H-03): cambio concurrente en `ubicacion_texto` altera huella y bloquea sync stale."""
    from sqlalchemy import text as sa_text

    from nexora.application.use_cases.sync.sync_ics_subscriptions import (
        compute_single_subscription_fingerprint,
    )
    from nexora.domain.entities.sync import IcsFetchResult

    container = build_app_container(
        config_dir_override=tmp_path / "cfg",
        data_dir_override=tmp_path / "data",
    )
    try:
        ref_now = datetime(2026, 12, 26, 10, 0, tzinfo=ZoneInfo("America/Bogota"))
        dl = DailyLoadSettingsSnapshot()
        _s1_id, s2_id, _s3_id = _seed_three_batch_subs(container, "r5loc")
        ev2_id = _seed_external_event_for_sub(
            container, s2_id, "uid-loc", ubicacion="Salon A-101"
        )

        with container.create_uow() as uow:
            fp_before = compute_single_subscription_fingerprint(uow, s2_id)

        class _LocRaceFetcher:
            def fetch_ics_feed(
                self,
                url: str,
                *,
                etag: str | None = None,
                last_modified: str | None = None,
            ) -> IcsFetchResult:
                if "r5loc_2.ics" in url:
                    with container.create_uow() as uow_mut:
                        uow_mut.session.execute(
                            sa_text(
                                "UPDATE eventos_calendario SET ubicacion_texto = :u WHERE id = :eid"
                            ),
                            {"u": "Auditorio Principal B-300", "eid": ev2_id},
                        )
                        uow_mut.commit()
                return IcsFetchResult(
                    status_code=200,
                    not_modified=False,
                    raw_bytes=_sample_ics_bytes(uid="uid-loc", summary="Clase Sync R5"),
                    etag='"e-loc"',
                )

        container.sync_ics_subscriptions_uc._fetcher = _LocRaceFetcher()  # type: ignore[assignment]
        reg = container.execute_assisgo_turn_uc._tool_registry
        prop = reg.prepare_write_tool(
            "prepare_calendar_sync", {}, daily_load=dl, timezone_name="America/Bogota", reference_now=ref_now
        )
        op_id = _create_pending_op(container, prop, title="R5-LocChange")
        res = container.confirm_assisgo_op_uc.confirm(
            ConfirmAssisGoOperationCommand(
                operation_id=op_id, reference_now=ref_now, idempotency_key="idem-r5-loc-1"
            )
        )
        assert res.executed is False
        assert res.stale_or_expired is True
        assert res.operation.estado == AssisGoOperationStatus.EXPIRED_STALE

        with container.create_uow() as uow:
            assert compute_single_subscription_fingerprint(uow, s2_id) != fp_before
            ev_after = uow.calendar_repo.get_event(ev2_id)
            assert ev_after is not None and ev_after.ubicacion_texto == "Auditorio Principal B-300"
    finally:
        container.shutdown()


def test_r5_h03_concurrent_rrule_exdates_availability_color_and_keyring_ref_detected(
    tmp_path: Path,
) -> None:
    """Ronda 5 (#3 — H-03): cambios en recurrencia, exdates, disponibilidad, todo_el_dia, color y keyring_ref_id."""
    from sqlalchemy import text as sa_text

    from nexora.application.use_cases.sync.sync_ics_subscriptions import (
        compute_single_subscription_fingerprint,
    )

    container = build_app_container(
        config_dir_override=tmp_path / "cfg",
        data_dir_override=tmp_path / "data",
    )
    try:
        s1_id, s2_id, _s3_id = _seed_three_batch_subs(container, "r5fields")
        ev1_id = _seed_external_event_for_sub(
            container,
            s1_id,
            "uid-fields",
            todo_el_dia=False,
            bloquea_disponibilidad=True,
            recurrencia_rrule="FREQ=WEEKLY;BYDAY=MO",
            exdates=(date(2026, 12, 28),),
            color_hex="#0E7490",
            recurrence_instance_date=None,
        )

        def _fp(sid: int) -> str:
            with container.create_uow() as uow:
                return compute_single_subscription_fingerprint(uow, sid)

        base_s1 = _fp(s1_id)
        base_s2 = _fp(s2_id)
        assert _fp(s1_id) == base_s1  # determinismo

        mutations: list[tuple[str, str, dict[str, Any]]] = [
            (
                "recurrencia_rrule",
                "UPDATE eventos_calendario SET recurrencia_rrule = :v WHERE id = :id",
                {"v": "FREQ=WEEKLY;BYDAY=TU", "id": ev1_id},
            ),
            (
                "exdates",
                "UPDATE eventos_calendario SET exdates_json = :v WHERE id = :id",
                {"v": '["2026-12-28","2027-01-04"]', "id": ev1_id},
            ),
            (
                "bloquea_disponibilidad",
                "UPDATE eventos_calendario SET bloquea_disponibilidad = :v WHERE id = :id",
                {"v": 0, "id": ev1_id},
            ),
            (
                "todo_el_dia",
                "UPDATE eventos_calendario SET todo_el_dia = :v WHERE id = :id",
                {"v": 1, "id": ev1_id},
            ),
            (
                "color_hex",
                "UPDATE eventos_calendario SET color_hex = :v WHERE id = :id",
                {"v": "#DC2626", "id": ev1_id},
            ),
            (
                "recurrence_instance_date",
                "UPDATE eventos_calendario SET recurrence_instance_date = :v WHERE id = :id",
                {"v": "2026-12-29", "id": ev1_id},
            ),
            (
                "keyring_ref_id",
                "UPDATE conexiones_externas SET keyring_ref_id = :v WHERE id = :id",
                {"v": "sync_r5fields_1_rotated", "id": s1_id},
            ),
        ]

        prev_fp = base_s1
        for field_name, sql, params in mutations:
            with container.create_uow() as uow:
                uow.session.execute(sa_text(sql), params)
                uow.commit()
            new_fp = _fp(s1_id)
            assert new_fp != prev_fp, f"La huella debio cambiar al modificar {field_name}"
            # Independencia por suscripcion: s2 no se ve afectada jamas
            assert _fp(s2_id) == base_s2
            prev_fp = new_fp
    finally:
        container.shutdown()


def test_r5_h03_legitimate_sub1_sync_never_invalidates_sub2_sub3_fingerprints(
    tmp_path: Path,
) -> None:
    """Ronda 5 (#4 — H-03): cambios legitimos al sincronizar sub1 no alteran las huellas de sub2 ni sub3."""
    from nexora.application.use_cases.sync.sync_ics_subscriptions import (
        compute_single_subscription_fingerprint,
    )
    from nexora.domain.entities.sync import IcsFetchResult

    container = build_app_container(
        config_dir_override=tmp_path / "cfg",
        data_dir_override=tmp_path / "data",
    )
    try:
        s1_id, s2_id, s3_id = _seed_three_batch_subs(container, "r5indep")
        _seed_external_event_for_sub(container, s2_id, "s2-init", descripcion="Desc S2")
        _seed_external_event_for_sub(container, s3_id, "s3-init", ubicacion="Sala S3")

        with container.create_uow() as uow:
            fp1_before = compute_single_subscription_fingerprint(uow, s1_id)
            fp2_before = compute_single_subscription_fingerprint(uow, s2_id)
            fp3_before = compute_single_subscription_fingerprint(uow, s3_id)

        class _RichSub1Fetcher:
            def fetch_ics_feed(
                self,
                url: str,
                *,
                etag: str | None = None,
                last_modified: str | None = None,
            ) -> IcsFetchResult:
                return IcsFetchResult(
                    status_code=200,
                    not_modified=False,
                    raw_bytes=_sample_ics_bytes(uid="s1-new", summary="Nuevo Evento Sub1"),
                    etag='"etag-s1-new"',
                    last_modified="Sat, 26 Dec 2026 10:00:00 GMT",
                )

        container.sync_ics_subscriptions_uc._fetcher = _RichSub1Fetcher()  # type: ignore[assignment]
        r1 = container.sync_ics_subscriptions_uc.sync_subscription(s1_id, trigger="manual")
        assert r1.run.estado.value == "success"

        with container.create_uow() as uow:
            assert compute_single_subscription_fingerprint(uow, s1_id) != fp1_before
            assert compute_single_subscription_fingerprint(uow, s2_id) == fp2_before
            assert compute_single_subscription_fingerprint(uow, s3_id) == fp3_before
    finally:
        container.shutdown()


def test_r5_h04_all_three_subs_completed_crash_before_global_receipt_recovers_on_boot_to_confirmed(
    tmp_path: Path,
) -> None:
    """Ronda 5 (#5 y #6 — H-04): 3 subs completadas + caida antes del recibo global -> reconstruye al arrancar y confirma."""
    from nexora.application.use_cases.sync.sync_ics_subscriptions import (
        derive_batch_subscription_idempotency_key,
    )
    from nexora.domain.entities.sync import RegistroSincronizacion
    from nexora.domain.enums.domain_enums import SyncRunStatus

    cfg_dir = tmp_path / "cfg"
    data_dir = tmp_path / "data"
    container = build_app_container(
        config_dir_override=cfg_dir,
        data_dir_override=data_dir,
    )
    op_id: int
    batch_key = "idem-r5-all3-done-no-receipt"
    try:
        ref_now = datetime(2026, 12, 26, 10, 0, tzinfo=ZoneInfo("America/Bogota"))
        now_utc = ref_now.astimezone(ZoneInfo("UTC"))
        dl = DailyLoadSettingsSnapshot()
        s1_id, s2_id, s3_id = _seed_three_batch_subs(container, "r5boot")

        reg = container.execute_assisgo_turn_uc._tool_registry
        prop = reg.prepare_write_tool(
            "prepare_calendar_sync",
            {},
            daily_load=dl,
            timezone_name="America/Bogota",
            reference_now=ref_now,
        )
        op_id = _create_pending_op(container, prop, title="R5-CrashBeforeGlobalReceipt")

        # Simular: operacion reclamada (`executing`), las 3 corridas terminaron `SUCCESS`,
        # y la app se interrumpio ANTES de escribir el recibo global en `operaciones_asistente_auditoria`.
        with container.create_uow() as uow:
            claimed = uow.assisgo_repo.claim_operation_for_execution(
                op_id,
                expected_fingerprint=prop.state_fingerprint,
                now_utc=ref_now,
                override_idempotency_key=batch_key,
            )
            assert claimed is not None
            for idx, sid in enumerate((s1_id, s2_id, s3_id), start=1):
                uow.sync_repo.create_sync_run(
                    RegistroSincronizacion(
                        id=None,
                        conexion_id=sid,
                        tipo_disparo="assisgo",
                        iniciado_at=now_utc,
                        finalizado_at=now_utc,
                        estado=SyncRunStatus.SUCCESS,
                        creados=idx,
                        idempotency_key=derive_batch_subscription_idempotency_key(batch_key, sid),
                        assisgo_operation_id=op_id,
                    )
                )
            uow.commit()
            assert uow.assisgo_repo.get_execution_audit(op_id) is None
    finally:
        container.shutdown()

    # Reinicio completo real (bootstrap ejecuta recover_abandoned_runs ANTES de recover_interrupted_operations)
    restarted = build_app_container(
        config_dir_override=cfg_dir,
        data_dir_override=data_dir,
    )
    try:
        with restarted.create_uow() as uow:
            audit = uow.assisgo_repo.get_execution_audit(op_id)
            assert audit is not None
            assert audit.idempotency_key == batch_key
            assert audit.post_state.get("batch") is True
            assert audit.post_state.get("subscription_ids") == [s1_id, s2_id, s3_id]
            assert audit.post_state.get("created") == 6
            # Ningun recibo individual con clave derivada
            for sid in (s1_id, s2_id, s3_id):
                assert (
                    uow.assisgo_repo.get_execution_audit_by_idempotency_key(
                        derive_batch_subscription_idempotency_key(batch_key, sid)
                    )
                    is None
                )
            op_after = uow.assisgo_repo.get_operation(op_id)
            assert op_after is not None
            assert op_after.estado == AssisGoOperationStatus.CONFIRMED
            assert op_after.resultado.get("recovered_after_interruption") is True
    finally:
        restarted.shutdown()


def test_r5_h04_batch_with_failed_or_uncertain_run_never_reconstructs_global_receipt(
    tmp_path: Path,
) -> None:
    """Ronda 5 (#7 — H-04): lote en EXECUTING con una corrida fallida o incierta NO reconstruye recibo global."""
    from nexora.application.use_cases.sync.sync_ics_subscriptions import (
        derive_batch_subscription_idempotency_key,
    )
    from nexora.domain.entities.sync import RegistroSincronizacion
    from nexora.domain.enums.domain_enums import SyncRunStatus

    container = build_app_container(
        config_dir_override=tmp_path / "cfg",
        data_dir_override=tmp_path / "data",
    )
    try:
        ref_now = datetime(2026, 12, 26, 10, 0, tzinfo=ZoneInfo("America/Bogota"))
        now_utc = ref_now.astimezone(ZoneInfo("UTC"))
        dl = DailyLoadSettingsSnapshot()
        s1_id, s2_id, s3_id = _seed_three_batch_subs(container, "r5fail")
        reg = container.execute_assisgo_turn_uc._tool_registry

        prop = reg.prepare_write_tool(
            "prepare_calendar_sync", {}, daily_load=dl, timezone_name="America/Bogota", reference_now=ref_now
        )
        op_id = _create_pending_op(container, prop, title="R5-FailedSubInBatch")
        batch_key = "idem-r5-failed-sub3"

        with container.create_uow() as uow:
            assert uow.assisgo_repo.claim_operation_for_execution(
                op_id,
                expected_fingerprint=prop.state_fingerprint,
                now_utc=ref_now,
                override_idempotency_key=batch_key,
            )
            for sid in (s1_id, s2_id):
                uow.sync_repo.create_sync_run(
                    RegistroSincronizacion(
                        id=None,
                        conexion_id=sid,
                        tipo_disparo="assisgo",
                        iniciado_at=now_utc,
                        finalizado_at=now_utc,
                        estado=SyncRunStatus.SUCCESS,
                        idempotency_key=derive_batch_subscription_idempotency_key(batch_key, sid),
                        assisgo_operation_id=op_id,
                    )
                )
            uow.sync_repo.create_sync_run(
                RegistroSincronizacion(
                    id=None,
                    conexion_id=s3_id,
                    tipo_disparo="assisgo",
                    iniciado_at=now_utc,
                    finalizado_at=now_utc,
                    estado=SyncRunStatus.FAILED,
                    detalle_errores_json='["Timeout remoto"]',
                    idempotency_key=derive_batch_subscription_idempotency_key(batch_key, s3_id),
                    assisgo_operation_id=op_id,
                )
            )
            uow.commit()

        container.sync_ics_subscriptions_uc.recover_abandoned_runs(startup=True)
        with container.create_uow() as uow:
            assert uow.assisgo_repo.get_execution_audit(op_id) is None

        rec_ops = container.confirm_assisgo_op_uc.recover_interrupted_operations(startup=True)
        assert len(rec_ops) == 1
        assert rec_ops[0].estado == AssisGoOperationStatus.FAILED
    finally:
        container.shutdown()


def test_r5_h04_repeated_recovery_calls_are_idempotent_with_zero_duplicate_receipts(
    tmp_path: Path,
) -> None:
    """Ronda 5 (#8 — H-04): repetir la recuperacion varias veces es idempotente y sin recibos duplicados."""
    from sqlalchemy import text as sa_text

    from nexora.application.use_cases.sync.sync_ics_subscriptions import (
        derive_batch_subscription_idempotency_key,
    )
    from nexora.domain.entities.sync import RegistroSincronizacion
    from nexora.domain.enums.domain_enums import SyncRunStatus

    container = build_app_container(
        config_dir_override=tmp_path / "cfg",
        data_dir_override=tmp_path / "data",
    )
    try:
        ref_now = datetime(2026, 12, 26, 10, 0, tzinfo=ZoneInfo("America/Bogota"))
        now_utc = ref_now.astimezone(ZoneInfo("UTC"))
        dl = DailyLoadSettingsSnapshot()
        s1_id, s2_id, s3_id = _seed_three_batch_subs(container, "r5idem")
        reg = container.execute_assisgo_turn_uc._tool_registry

        prop = reg.prepare_write_tool(
            "prepare_calendar_sync", {}, daily_load=dl, timezone_name="America/Bogota", reference_now=ref_now
        )
        op_id = _create_pending_op(container, prop, title="R5-RepeatedRecovery")
        batch_key = "idem-r5-repeated-recovery"

        with container.create_uow() as uow:
            assert uow.assisgo_repo.claim_operation_for_execution(
                op_id,
                expected_fingerprint=prop.state_fingerprint,
                now_utc=ref_now,
                override_idempotency_key=batch_key,
            )
            for sid in (s1_id, s2_id, s3_id):
                uow.sync_repo.create_sync_run(
                    RegistroSincronizacion(
                        id=None,
                        conexion_id=sid,
                        tipo_disparo="assisgo",
                        iniciado_at=now_utc,
                        finalizado_at=now_utc,
                        estado=SyncRunStatus.SUCCESS,
                        idempotency_key=derive_batch_subscription_idempotency_key(batch_key, sid),
                        assisgo_operation_id=op_id,
                    )
                )
            uow.commit()

        # Fetcher prohibido: cero peticiones HTTP durante recuperacion repetida
        class _NoHttpFetcher:
            def fetch_ics_feed(self, *args: Any, **kwargs: Any) -> Any:
                raise AssertionError("No debe ejecutarse HTTP durante recuperacion de recibos")

        container.sync_ics_subscriptions_uc._fetcher = _NoHttpFetcher()  # type: ignore[assignment]

        # Llamar 3 veces consecutivas a recover_abandoned_runs() + finalize directo
        for _ in range(3):
            container.sync_ics_subscriptions_uc.recover_abandoned_runs(startup=True)
            container.sync_ics_subscriptions_uc._try_finalize_batch_audit_receipt(op_id)

        with container.create_uow() as uow:
            count_audits = int(
                uow.session.execute(
                    sa_text(
                        "SELECT COUNT(*) FROM operaciones_asistente_auditoria WHERE operacion_id = :oid"
                    ),
                    {"oid": op_id},
                ).scalar_one()
            )
            assert count_audits == 1
            audit = uow.assisgo_repo.get_execution_audit(op_id)
            assert audit is not None and audit.idempotency_key == batch_key

        rec1 = container.confirm_assisgo_op_uc.recover_interrupted_operations(startup=True)
        assert len(rec1) == 1 and rec1[0].estado == AssisGoOperationStatus.CONFIRMED
        rec2 = container.confirm_assisgo_op_uc.recover_interrupted_operations(startup=True)
        assert rec2 == []
    finally:
        container.shutdown()


# =============================================================================
# PRUEBAS OBLIGATORIAS AUDITORÍA 5 — RONDA 6 (H-04 recuperación de lotes vacíos)
# =============================================================================


def test_r6_h04_empty_batch_interrupted_after_claim_recovers_on_real_boot_to_confirmed(
    tmp_path: Path,
) -> None:
    """Ronda 6 (H-04): lote vacio interrumpido tras claim se reconstruye al reiniciar y termina CONFIRMED."""
    from sqlalchemy import text as sa_text

    cfg_dir = tmp_path / "cfg"
    data_dir = tmp_path / "data"
    container = build_app_container(
        config_dir_override=cfg_dir,
        data_dir_override=data_dir,
    )
    op_id: int
    batch_key = "idem-r6-empty-batch-001"
    try:
        ref_now = datetime(2026, 12, 26, 12, 0, tzinfo=ZoneInfo("America/Bogota"))
        dl = DailyLoadSettingsSnapshot()
        assert container.manage_ics_subscriptions_uc.list_subscriptions() == []

        reg = container.execute_assisgo_turn_uc._tool_registry
        prop = reg.prepare_write_tool(
            "prepare_calendar_sync",
            {},
            daily_load=dl,
            timezone_name="America/Bogota",
            reference_now=ref_now,
        )
        assert prop.preview.get("_audit_target_subscription_ids") == []
        assert prop.preview.get("_audit_is_batch_sync") is True

        op_id = _create_pending_op(container, prop, title="R6-EmptyBatchBoot")

        # Simular interrupcion justo despues de reclamar el lote vacio y ANTES de registrar el recibo global
        with container.create_uow() as uow:
            claimed = uow.assisgo_repo.claim_operation_for_execution(
                op_id,
                expected_fingerprint=prop.state_fingerprint,
                now_utc=ref_now,
                override_idempotency_key=batch_key,
            )
            assert claimed is not None
            uow.commit()
            assert uow.assisgo_repo.get_execution_audit(op_id) is None
    finally:
        container.shutdown()

    # Reinicio real del contenedor: bootstrap ejecuta recover_abandoned_runs ANTES de recover_interrupted_operations
    restarted = build_app_container(
        config_dir_override=cfg_dir,
        data_dir_override=data_dir,
    )
    try:
        with restarted.create_uow() as uow:
            # 1. Recibo global reconstruido con la clave original y sin corridas artificiales
            audit = uow.assisgo_repo.get_execution_audit(op_id)
            assert audit is not None
            assert audit.idempotency_key == batch_key
            assert audit.post_state.get("batch") is True
            assert audit.post_state.get("target_subscription_ids") == []
            assert audit.post_state.get("subscription_ids") == []
            assert audit.post_state.get("sync_run_ids") == []

            # 2. Operacion AssisGo verificada como CONFIRMED
            op_after = uow.assisgo_repo.get_operation(op_id)
            assert op_after is not None
            assert op_after.estado == AssisGoOperationStatus.CONFIRMED
            assert op_after.resultado.get("recovered_after_interruption") is True

            # 3. Cero corridas artificiales ni recibos individuales
            assert uow.sync_repo.list_sync_runs() == []
            assert uow.sync_repo.list_sync_runs_by_operation(op_id) == []
            total_audits = int(
                uow.session.execute(
                    sa_text("SELECT COUNT(*) FROM operaciones_asistente_auditoria")
                ).scalar_one()
            )
            assert total_audits == 1

        # 4. Repetir la recuperacion varias veces conserva un unico recibo sin errores
        for _ in range(3):
            assert restarted.sync_ics_subscriptions_uc.recover_abandoned_runs(startup=True) == []
            restarted.sync_ics_subscriptions_uc._try_finalize_batch_audit_receipt(op_id)
            assert restarted.confirm_assisgo_op_uc.recover_interrupted_operations(startup=True) == []

        with restarted.create_uow() as uow:
            total_audits_after = int(
                uow.session.execute(
                    sa_text("SELECT COUNT(*) FROM operaciones_asistente_auditoria")
                ).scalar_one()
            )
            assert total_audits_after == 1
            assert uow.sync_repo.list_sync_runs() == []
    finally:
        restarted.shutdown()


def test_r6_h04_missing_or_corrupt_batch_metadata_never_reconstructs_empty_receipt(
    tmp_path: Path,
) -> None:
    """Ronda 6 (H-04): metadatos ausentes, corruptos o contradictorios nunca reconstruyen recibo de lote vacio."""
    from nexora.domain.entities.sync import RegistroSincronizacion
    from nexora.domain.enums.domain_enums import SyncRunStatus

    container = build_app_container(
        config_dir_override=tmp_path / "cfg",
        data_dir_override=tmp_path / "data",
    )
    try:
        ref_now = datetime(2026, 12, 26, 12, 0, tzinfo=ZoneInfo("America/Bogota"))
        now_utc = ref_now.astimezone(ZoneInfo("UTC"))
        dl = DailyLoadSettingsSnapshot()
        reg = container.execute_assisgo_turn_uc._tool_registry

        # --- Caso A: Falta `_audit_target_subscription_ids` en preview ---
        prop_missing = reg.prepare_write_tool(
            "prepare_calendar_sync", {}, daily_load=dl, timezone_name="America/Bogota", reference_now=ref_now
        )
        prop_missing.preview.pop("_audit_target_subscription_ids", None)
        op_missing = _create_pending_op(container, prop_missing, title="R6-MissingTargets")
        with container.create_uow() as uow:
            assert uow.assisgo_repo.claim_operation_for_execution(
                op_missing,
                expected_fingerprint=prop_missing.state_fingerprint,
                now_utc=ref_now,
                override_idempotency_key="idem-r6-missing-meta",
            )
            uow.commit()

        # --- Caso B: `_audit_target_subscription_ids` corrupto (no es lista valida) ---
        prop_corrupt = reg.prepare_write_tool(
            "prepare_calendar_sync", {}, daily_load=dl, timezone_name="America/Bogota", reference_now=ref_now
        )
        prop_corrupt.preview["_audit_target_subscription_ids"] = "not-a-list"
        op_corrupt = _create_pending_op(container, prop_corrupt, title="R6-CorruptTargets")
        with container.create_uow() as uow:
            assert uow.assisgo_repo.claim_operation_for_execution(
                op_corrupt,
                expected_fingerprint=prop_corrupt.state_fingerprint,
                now_utc=ref_now,
                override_idempotency_key="idem-r6-corrupt-meta",
            )
            uow.commit()

        # --- Caso C: `_audit_target_subscription_ids == []` pero `_audit_pre_sync_timestamps` no vacio ---
        prop_contradict = reg.prepare_write_tool(
            "prepare_calendar_sync", {}, daily_load=dl, timezone_name="America/Bogota", reference_now=ref_now
        )
        prop_contradict.preview["_audit_target_subscription_ids"] = []
        prop_contradict.preview["_audit_pre_sync_timestamps"] = {"99": None}
        op_contradict = _create_pending_op(container, prop_contradict, title="R6-ContradictMeta")
        with container.create_uow() as uow:
            assert uow.assisgo_repo.claim_operation_for_execution(
                op_contradict,
                expected_fingerprint=prop_contradict.state_fingerprint,
                now_utc=ref_now,
                override_idempotency_key="idem-r6-contradict-meta",
            )
            uow.commit()

        # --- Caso D: `_audit_target_subscription_ids == []` pero existen corridas vinculadas ---
        s1_id, _s2_id, _s3_id = _seed_three_batch_subs(container, "r6d")
        prop_with_run = reg.prepare_write_tool(
            "prepare_calendar_sync", {}, daily_load=dl, timezone_name="America/Bogota", reference_now=ref_now
        )
        prop_with_run.preview["_audit_target_subscription_ids"] = []
        prop_with_run.preview["_audit_pre_sync_timestamps"] = {}
        op_with_run = _create_pending_op(container, prop_with_run, title="R6-EmptyWithRun")
        with container.create_uow() as uow:
            assert uow.assisgo_repo.claim_operation_for_execution(
                op_with_run,
                expected_fingerprint=prop_with_run.state_fingerprint,
                now_utc=ref_now,
                override_idempotency_key="idem-r6-empty-with-run",
            )
            uow.sync_repo.create_sync_run(
                RegistroSincronizacion(
                    id=None,
                    conexion_id=s1_id,
                    tipo_disparo="assisgo",
                    iniciado_at=now_utc,
                    finalizado_at=now_utc,
                    estado=SyncRunStatus.FAILED,
                    assisgo_operation_id=op_with_run,
                )
            )
            uow.commit()

        container.sync_ics_subscriptions_uc.recover_abandoned_runs(startup=True)
        with container.create_uow() as uow:
            for bad_op_id in (op_missing, op_corrupt, op_contradict, op_with_run):
                assert uow.assisgo_repo.get_execution_audit(bad_op_id) is None

        rec_ops = container.confirm_assisgo_op_uc.recover_interrupted_operations(startup=True)
        assert len(rec_ops) == 4
        assert all(op.estado == AssisGoOperationStatus.FAILED for op in rec_ops)
    finally:
        container.shutdown()


