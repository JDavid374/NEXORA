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

