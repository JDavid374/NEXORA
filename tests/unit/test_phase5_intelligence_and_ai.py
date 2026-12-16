"""Pruebas unitarias de Fase 5: 8 reglas RecommendationEngine, Config, Credenciales, Sidecar y Provider HTTP."""

from __future__ import annotations

import hashlib
import time
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import httpx
import pytest
import respx
from pydantic import ValidationError

from nexora.application.ports.ai_provider_port import (
    DEFAULT_NEXORA_SYSTEM_PROMPT,
    AIProviderCallConfig,
    AIWorkloadEstimateSchema,
    list_cloud_provider_presets,
    resolve_cloud_preset,
)
from nexora.domain.entities.calendar import (
    CalendarOccurrence,
    DailyAvailabilitySummary,
    EffectiveDailyPolicy,
    FreeSlot,
)
from nexora.domain.entities.tasks import (
    Actividad,
    JornadaPlan,
    PlanDesarrollo,
    SesionTrabajo,
    VersionPlan,
)
from nexora.domain.enums.domain_enums import (
    AIMode,
    CalendarEventType,
    CloudAIProvider,
    JourneyStatus,
    LocalRamProfile,
    PlanGenerationOrigin,
    RecommendationCategory,
    TaskCategory,
    TaskPriority,
    TaskStatus,
    WorkSessionStatus,
)
from nexora.domain.exceptions.errors import NexoraError as DomainError
from nexora.domain.services.recommendation_engine import RecommendationEngine
from nexora.infrastructure.ai.local_sidecar_manager import (
    LOCAL_MODEL_CATALOG,
    LocalLlamaSidecarManager,
    resolve_effective_ram_profile,
)
from nexora.infrastructure.ai.openai_compatible_provider import (
    AIProviderError,
    OpenAICompatibleAIProvider,
)
from nexora.infrastructure.configuration.schema import IntelligenceConfig
from nexora.infrastructure.security.keyring_store import (
    HybridEphemeralCredentialStore,
    InMemoryCredentialStore,
    mask_secret_preview,
)

TZ = ZoneInfo("America/Bogota")


def _make_summary(
    day: date,
    *,
    occupancy_pct: float = 30.0,
    work_min: int = 0,
    max_work_hours: float = 4.0,
    free_slot_min: int = 120,
) -> DailyAvailabilitySummary:
    policy = EffectiveDailyPolicy(
        fecha=day,
        max_daily_work_hours=max_work_hours,
        max_daily_sessions=4,
        min_session_minutes=30,
        max_session_minutes=120,
        break_between_sessions_minutes=15,
        max_consecutive_sessions=2,
        reserved_free_buffer_minutes=60,
        es_dia_descanso=False,
    )
    slots: tuple[FreeSlot, ...] = ()
    if free_slot_min > 0:
        s_dt = datetime(day.year, day.month, day.day, 14, 0, tzinfo=TZ)
        e_dt = s_dt + timedelta(minutes=free_slot_min)
        slots = (
            FreeSlot(
                fecha=day,
                inicio_min=840,
                fin_min=840 + free_slot_min,
                inicio_local=s_dt,
                fin_local=e_dt,
                duracion_min=free_slot_min,
                in_preferred_window=True,
                usable_for_work=True,
            ),
        )
    return DailyAvailabilitySummary(
        fecha=day,
        policy=policy,
        class_minutes=120,
        personal_blocking_minutes=0,
        ics_blocking_minutes=0,
        work_session_minutes=work_min,
        work_session_count=1 if work_min else 0,
        raw_free_minutes=free_slot_min + 60,
        usable_free_minutes=free_slot_min,
        remaining_work_capacity_minutes=max(0, int(max_work_hours * 60) - work_min),
        remaining_session_slots=3,
        occupancy_percent=occupancy_pct,
        occurrences=(),
        free_slots=slots,
        warnings=(),
    )


def test_recommendation_engine_detects_all_8_rules() -> None:
    now = datetime(2026, 12, 14, 10, 0, tzinfo=TZ)
    today = now.date()

    # Actividad 1: entrega en 1 dia + sin plan (dispara entregas_proximas + sin_plan)
    act_no_plan = Actividad(
        id=1,
        usuario_id=1,
        nombre="Taller Estadística",
        fecha_entrega=today + timedelta(days=1),
        categoria=TaskCategory.TALLER,
        prioridad=TaskPriority.HIGH,
        estado=TaskStatus.PENDING,
        tiempo_estimado_min=180,
    )

    # Actividad 2: entrega en 2 dias + jornada atrasada + esfuerzo sin horario
    # (dispara entregas_proximas + acumulacion_critica + jornadas_atrasadas + reorganizar_plan)
    past_start = datetime(2026, 12, 13, 15, 0, tzinfo=TZ).astimezone(UTC)
    past_end = datetime(2026, 12, 13, 16, 0, tzinfo=TZ).astimezone(UTC)
    ses_past = SesionTrabajo(
        id=10,
        jornada_id=100,
        evento_calendario_id=501,
        inicio_utc=past_start,
        fin_utc=past_end,
        duracion_min=60,
        estado=WorkSessionStatus.PROGRAMADA,
        tiempo_real_min=0,
    )
    jornada_overdue = JornadaPlan(
        id=100,
        version_plan_id=20,
        etapa_id=None,
        orden=1,
        titulo="Resolución parcial",
        fecha_sugerida=today - timedelta(days=1),
        duracion_estimada_min=180,
        resultado_esperado="Ejercicios resueltos",
        estado=JourneyStatus.PENDIENTE,
        sesiones=(ses_past,),
    )
    ver = VersionPlan(
        id=20,
        plan_id=10,
        numero_version=1,
        version_origen_id=None,
        motivo_cambio="Inicial",
        margen_aplicado_dias=1,
        fecha_meta_planificacion=today + timedelta(days=1),
        jornadas=(jornada_overdue,),
    )
    plan = PlanDesarrollo(
        id=10,
        actividad_id=2,
        objetivo_general="Completar proyecto",
        version_vigente_id=20,
        origen_generacion=PlanGenerationOrigin.PLANTILLA,
        versiones=(ver,),
    )
    act_with_plan = Actividad(
        id=2,
        usuario_id=1,
        nombre="Proyecto Redes",
        fecha_entrega=today + timedelta(days=2),
        categoria=TaskCategory.PROYECTO,
        prioridad=TaskPriority.CRITICAL,
        estado=TaskStatus.IN_PROGRESS,
        tiempo_estimado_min=180,
        plan=plan,
    )

    # Dia sobrecargado (sobrecarga_diaria) y dia con bloque libre >= 90 min (bloques_libres)
    summaries = [
        _make_summary(today, occupancy_pct=92.0, work_min=240, max_work_hours=4.0, free_slot_min=30),
        _make_summary(today + timedelta(days=1), occupancy_pct=35.0, work_min=0, free_slot_min=150),
    ]

    # Conflicto horario real entre dos ocurrencias bloqueantes (conflictos_horario)
    occ_a_start = datetime(2026, 12, 15, 8, 0, tzinfo=TZ)
    occ_a_end = datetime(2026, 12, 15, 10, 0, tzinfo=TZ)
    occ_a = CalendarOccurrence(
        occurrence_key="ev:1",
        source_event_id=1,
        tipo_evento=CalendarEventType.CLASE,
        titulo="Clase Física",
        descripcion="",
        ubicacion_texto="301",
        inicio_local=occ_a_start,
        fin_local=occ_a_end,
        inicio_utc=occ_a_start.astimezone(UTC),
        fin_utc=occ_a_end.astimezone(UTC),
        instance_date=date(2026, 12, 15),
        todo_el_dia=False,
        bloquea_disponibilidad=True,
    )
    occ_b_start = datetime(2026, 12, 15, 9, 0, tzinfo=TZ)
    occ_b_end = datetime(2026, 12, 15, 10, 30, tzinfo=TZ)
    occ_b = CalendarOccurrence(
        occurrence_key="ev:2",
        source_event_id=2,
        tipo_evento=CalendarEventType.PERSONAL,
        titulo="Cita médica",
        descripcion="",
        ubicacion_texto="",
        inicio_local=occ_b_start,
        fin_local=occ_b_end,
        inicio_utc=occ_b_start.astimezone(UTC),
        fin_utc=occ_b_end.astimezone(UTC),
        instance_date=date(2026, 12, 15),
        todo_el_dia=False,
        bloquea_disponibilidad=True,
    )

    recs = RecommendationEngine().evaluate(
        activities=[act_no_plan, act_with_plan],
        daily_summaries=summaries,
        occurrences=[occ_a, occ_b],
        reference_now=now,
        timezone_name="America/Bogota",
    )
    detected_categories = {r.categoria for r in recs}

    assert detected_categories == {
        RecommendationCategory.ENTREGAS_PROXIMAS,
        RecommendationCategory.ACUMULACION_CRITICA,
        RecommendationCategory.JORNADAS_ATRASADAS,
        RecommendationCategory.SOBRECARGA_DIARIA,
        RecommendationCategory.BLOQUES_LIBRES,
        RecommendationCategory.SIN_PLAN,
        RecommendationCategory.CONFLICTOS_HORARIO,
        RecommendationCategory.REORGANIZAR_PLAN,
    }


def test_intelligence_config_defaults_migration_and_url_security() -> None:
    cfg = IntelligenceConfig()
    assert cfg.mode == AIMode.DISABLED
    assert cfg.ai_enabled is False
    assert cfg.usage_notice_acknowledged is False

    # Migracion retrocompatible desde formato anterior (ai_enabled=True, provider="groq")
    migrated = IntelligenceConfig.model_validate(
        {"ai_enabled": True, "provider": "groq", "model": "llama-3.3-70b-versatile"}
    )
    assert migrated.mode == AIMode.CLOUD
    assert migrated.cloud_provider == CloudAIProvider.GROQ
    assert migrated.cloud_model == "llama-3.3-70b-versatile"

    # URL custom no-HTTPS o con ?key= debe rechazarse
    with pytest.raises(ValidationError):
        IntelligenceConfig(cloud_custom_base_url="http://api.inseguro.com/v1")
    with pytest.raises(ValidationError):
        IntelligenceConfig(cloud_custom_base_url="https://api.ejemplo.com/v1?key=secret")


def test_hybrid_ephemeral_credential_store_and_mask_preview() -> None:
    persistent_mock = InMemoryCredentialStore()
    hybrid = HybridEphemeralCredentialStore(persistent_store=persistent_mock)

    # Credencial AI Cloud va al almacen persistente real
    hybrid.set_secret("ai.cloud.gemini.api_key", "AIzaSyExampleKey987654321")
    assert persistent_mock.get_secret("ai.cloud.gemini.api_key") == "AIzaSyExampleKey987654321"
    assert hybrid.get_secret("ai.cloud.gemini.api_key") == "AIzaSyExampleKey987654321"

    # Otros secretos (ej. OAuth Sync) quedan aislados en memoria efimera
    hybrid.set_secret("sync.google.access_token", "ya29.ephemeral_only")
    assert persistent_mock.get_secret("sync.google.access_token") is None
    assert hybrid.get_secret("sync.google.access_token") == "ya29.ephemeral_only"

    # Enmascaramiento nunca expone el secreto completo
    masked = mask_secret_preview("AIzaSyExampleKey987654321")
    assert masked == "Configurada (••••4321)"
    assert "AIzaSyExampleKey" not in masked
    assert mask_secret_preview("") == "Sin configurar"


def test_local_sidecar_ram_profile_download_sha256_and_idle_shutdown(tmp_path: Path) -> None:
    assert resolve_effective_ram_profile(LocalRamProfile.AUTO, ram_gb=8.0) == LocalRamProfile.ECO
    assert resolve_effective_ram_profile(LocalRamProfile.AUTO, ram_gb=16.0) == LocalRamProfile.STANDARD
    assert resolve_effective_ram_profile(LocalRamProfile.ECO, ram_gb=32.0) == LocalRamProfile.ECO

    launched_cmds: list[list[str]] = []

    class _FakeProc:
        def __init__(self) -> None:
            self.terminated = False

        def poll(self) -> int | None:
            return 0 if self.terminated else None

        def terminate(self) -> None:
            self.terminated = True

        def wait(self, timeout: float | None = None) -> int:
            self.terminated = True
            return 0

        def kill(self) -> None:
            self.terminated = True

    fake_proc = _FakeProc()

    def _fake_launcher(cmd: list[str], **_kwargs: Any) -> Any:
        launched_cmds.append(cmd)
        return fake_proc

    mgr = LocalLlamaSidecarManager(
        tmp_path / "ai_models",
        ram_detector=lambda: 8.0,
        process_launcher=_fake_launcher,
        health_checker=lambda _url: True,
    )

    # Verificacion SHA-256 + cabecera GGUF en descarga resumible
    payload = b"GGUF" + b"model-weights-data" * 50
    expected_sha = hashlib.sha256(payload).hexdigest()

    def _handler(request: httpx.Request) -> httpx.Response:
        rng = request.headers.get("Range")
        if rng and rng.startswith("bytes="):
            start = int(rng.split("=")[1].split("-")[0])
            return httpx.Response(206, content=payload[start:], headers={"Content-Length": str(len(payload) - start)})
        return httpx.Response(200, content=payload, headers={"Content-Length": str(len(payload))})

    transport = httpx.MockTransport(_handler)
    dest = tmp_path / "ai_models" / "models" / LOCAL_MODEL_CATALOG[LocalRamProfile.ECO].filename

    # Simular archivo parcial previo para probar reanudacion HTTP 206
    part = dest.with_suffix(dest.suffix + ".part")
    part.parent.mkdir(parents=True, exist_ok=True)
    part.write_bytes(payload[:20])

    # Primero probar fallo SHA-256: debe rechazar y borrar corrupto
    with pytest.raises(DomainError, match="SHA-256"):
        mgr.download_resumable_file(
            "https://example.local/model.gguf",
            dest,
            expected_sha256="0" * 64,
            verify_gguf_magic=True,
            transport=transport,
        )
    assert not dest.exists()
    assert not part.exists()

    # Descarga valida con SHA-256 correcto
    mgr.download_resumable_file(
        "https://example.local/model.gguf",
        dest,
        expected_sha256=expected_sha,
        verify_gguf_magic=True,
        transport=transport,
    )
    assert dest.exists() and dest.read_bytes() == payload

    # Crear binario simulado y arrancar on-demand
    mgr.binary_path().parent.mkdir(parents=True, exist_ok=True)
    mgr.binary_path().write_bytes(b"MZ-fake")

    base_url, model_id = mgr.ensure_running(
        requested_profile=LocalRamProfile.AUTO,
        idle_shutdown_seconds=30,
    )
    assert base_url.startswith("http://127.0.0.1:")
    assert model_id == LOCAL_MODEL_CATALOG[LocalRamProfile.ECO].model_id
    assert "--ctx-size" in launched_cmds[0]
    assert "4096" in launched_cmds[0]
    assert "--parallel" in launched_cmds[0]
    assert "--mmap" not in launched_cmds[0]
    assert "--jinja" in launched_cmds[0]
    assert mgr.get_status().is_running is True

    # Mientras hay una inferencia activa (active_request), el auto-apagado NO debe matar el proceso
    with mgr.active_request(30):
        mgr._on_idle_timeout()
        assert fake_proc.terminated is False
        assert mgr.get_status().is_running is True

    # Al salir de active_request, el auto-apagado por inactividad si detiene el proceso
    mgr._on_idle_timeout()
    assert fake_proc.terminated is True
    assert mgr.get_status().is_running is False

    # Borrar modelo local libera disco
    assert mgr.delete_local_model(LocalRamProfile.AUTO) is True
    assert not dest.exists()


def test_local_sidecar_startup_crash_surfaces_stderr_detail(tmp_path: Path) -> None:
    """Si llama-server termina al iniciar, el error debe exponer la ultima linea de stderr."""

    class _CrashingProc:
        def poll(self) -> int:
            return 1

        def terminate(self) -> None:
            pass

        def wait(self, timeout: float | None = None) -> int:
            return 1

        def kill(self) -> None:
            pass

    def _crash_launcher(_cmd: list[str], **kwargs: Any) -> Any:
        stderr_handle = kwargs.get("stderr")
        if stderr_handle is not None and hasattr(stderr_handle, "write"):
            stderr_handle.write(b"error: invalid argument: --bad-flag\n")
            stderr_handle.flush()
        return _CrashingProc()

    mgr = LocalLlamaSidecarManager(
        tmp_path / "ai_models",
        ram_detector=lambda: 8.0,
        process_launcher=_crash_launcher,
        health_checker=lambda _url: False,
    )
    mgr.binary_path().parent.mkdir(parents=True, exist_ok=True)
    mgr.binary_path().write_bytes(b"MZ-fake")
    model_p = mgr.model_path(LocalRamProfile.ECO)
    model_p.parent.mkdir(parents=True, exist_ok=True)
    model_p.write_bytes(b"GGUF-fake")

    with pytest.raises(DomainError, match="error: invalid argument: --bad-flag"):
        mgr.ensure_running(requested_profile=LocalRamProfile.ECO, startup_timeout_seconds=2.0)


@respx.mock
def test_local_sidecar_chat_structured_uses_json_schema_with_fallback() -> None:
    """En modo LOCAL_SIDECAR usa response_format=json_schema y cae a json_object ante HTTP 400."""
    provider = OpenAICompatibleAIProvider()
    route = respx.post("http://127.0.0.1:18080/v1/chat/completions").mock(
        side_effect=[
            httpx.Response(400, text='{"error":"json_schema unsupported"}'),
            httpx.Response(
                200,
                json={
                    "choices": [
                        {
                            "message": {
                                "content": (
                                    '{"minutos_estimados": 120, "complejidad": "media", '
                                    '"jornadas_sugeridas": 2, "justificacion": "Dos bloques claros."}'
                                )
                            }
                        }
                    ],
                    "usage": {"prompt_tokens": 90, "completion_tokens": 30, "total_tokens": 120},
                },
            ),
        ]
    )
    local_cfg = AIProviderCallConfig(
        mode=AIMode.LOCAL_SIDECAR,
        provider_id="local_sidecar",
        base_url="http://127.0.0.1:18080/v1",
        model="qwen2.5-1.5b-instruct",
        timeout_seconds=30.0,
    )
    parsed, usage = provider.chat_structured(
        local_cfg,
        system_prompt="Estima carga",
        user_prompt="Taller corto",
        response_schema=AIWorkloadEstimateSchema,
    )
    assert parsed.minutos_estimados == 120
    assert usage.total_tokens == 120
    assert len(route.calls) == 2
    first_body = route.calls[0].request.content.decode("utf-8")
    second_body = route.calls[1].request.content.decode("utf-8")
    assert '"type":"json_schema"' in first_body or '"type": "json_schema"' in first_body
    assert '"type":"json_object"' in second_body or '"type": "json_object"' in second_body


@respx.mock
def test_openai_compatible_provider_verify_zero_token_and_openrouter_key() -> None:
    provider = OpenAICompatibleAIProvider()

    # 1. OpenRouter DEBE llamar GET /key con cabecera X-OpenRouter-Title: NEXORA
    or_preset = resolve_cloud_preset(CloudAIProvider.OPENROUTER)
    or_route = respx.get("https://openrouter.ai/api/v1/key").mock(
        return_value=httpx.Response(200, json={"data": {"label": "nexora-key", "limit": None}})
    )
    or_cfg = AIProviderCallConfig(
        mode=AIMode.CLOUD,
        provider_id=or_preset.provider.value,
        base_url=or_preset.base_url,
        model=or_preset.default_model,
        api_key="sk-or-v1-testsecret123456",
        verify_path=or_preset.verify_path,
        extra_headers=or_preset.extra_headers,
    )
    res_or = provider.test_connection(or_cfg)
    assert res_or.ok is True
    assert res_or.tokens_consumed == 0
    assert or_route.called
    sent_headers = or_route.calls[0].request.headers
    assert sent_headers["authorization"] == "Bearer sk-or-v1-testsecret123456"
    assert sent_headers["x-openrouter-title"] == "NEXORA"
    assert "?key=" not in str(or_route.calls[0].request.url)

    # 2. Gemini /v1beta/openai/models -> 401 debe rechazar claramente
    gem_preset = resolve_cloud_preset(CloudAIProvider.GEMINI)
    respx.get("https://generativelanguage.googleapis.com/v1beta/openai/models").mock(
        return_value=httpx.Response(401, json={"error": {"message": "Invalid API key"}})
    )
    gem_cfg = AIProviderCallConfig(
        mode=AIMode.CLOUD,
        provider_id=gem_preset.provider.value,
        base_url=gem_preset.base_url,
        model=gem_preset.default_model,
        api_key="AIzaBadKey1234567890",
        verify_path=gem_preset.verify_path,
    )
    res_gem = provider.test_connection(gem_cfg)
    assert res_gem.ok is False
    assert res_gem.status_code == 401
    assert "AIzaBadKey" not in res_gem.message

    # 3. Chat estructurado Pydantic valido + manejo de JSON invalido
    respx.post("https://api.openai.com/v1/chat/completions").mock(
        side_effect=[
            httpx.Response(
                200,
                json={
                    "choices": [
                        {
                            "message": {
                                "content": (
                                    "```json\n"
                                    '{"minutos_estimados": 210, "complejidad": "alta", '
                                    '"jornadas_sugeridas": 3, "justificacion": "20 ejercicios de probabilidad."}\n'
                                    "```"
                                )
                            }
                        }
                    ],
                    "usage": {"prompt_tokens": 110, "completion_tokens": 45, "total_tokens": 155},
                },
            ),
            httpx.Response(
                200,
                json={
                    "choices": [{"message": {"content": "Texto libre sin JSON valido"}}],
                    "usage": {"prompt_tokens": 50, "completion_tokens": 10, "total_tokens": 60},
                },
            ),
        ]
    )
    oa_cfg = AIProviderCallConfig(
        mode=AIMode.CLOUD,
        provider_id="openai",
        base_url="https://api.openai.com/v1",
        model="gpt-4o-mini",
        api_key="sk-proj-validkey00001111",
    )
    parsed, usage = provider.chat_structured(
        oa_cfg,
        system_prompt="Estima carga",
        user_prompt="Taller de 20 ejercicios",
        response_schema=AIWorkloadEstimateSchema,
    )
    assert parsed.minutos_estimados == 210
    assert parsed.complejidad == "alta"
    assert usage.total_tokens == 155

    with pytest.raises(AIProviderError):
        provider.chat_structured(
            oa_cfg,
            system_prompt="Estima carga",
            user_prompt="Taller",
            response_schema=AIWorkloadEstimateSchema,
        )
    # Silenciar posible import unused de time si no se usa
    assert time.monotonic() >= 0


def test_llama_cpp_release_resolver_skips_non_binary_latest_and_picks_cpu_x64(tmp_path: Path) -> None:
    """Verifica que ignora tags auxiliares (como v1.1.1 sin zips Windows) y elige llama-*-win-cpu-x64.zip."""
    releases_payload = [
        {
            "tag_name": "v1.1.1",
            "draft": False,
            "assets": [],
        },
        {
            "tag_name": "b13304",
            "draft": False,
            "assets": [
                {
                    "name": "cudart-llama-bin-win-cuda-12.4-x64.zip",
                    "browser_download_url": "https://example.local/cudart.zip",
                },
                {
                    "name": "llama-b13304-bin-win-cpu-arm64.zip",
                    "browser_download_url": "https://example.local/arm64.zip",
                },
                {
                    "name": "llama-b13304-bin-win-cpu-x64.zip",
                    "browser_download_url": "https://example.local/llama-b13304-bin-win-cpu-x64.zip",
                },
            ],
        },
    ]

    def _gh_handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=releases_payload)

    mgr = LocalLlamaSidecarManager(tmp_path / "ai_models")
    url = mgr._resolve_official_windows_llama_zip_url(transport=httpx.MockTransport(_gh_handler))
    assert url == "https://example.local/llama-b13304-bin-win-cpu-x64.zip"


def test_cloud_presets_have_recommended_models_and_default_system_prompt() -> None:
    presets = {p["id"]: p for p in list_cloud_provider_presets()}
    for provider_id in ("gemini", "openai", "groq", "openrouter"):
        models = presets[provider_id]["recommendedModels"]
        assert isinstance(models, list) and len(models) >= 3
        assert presets[provider_id]["defaultModel"] in models
    assert "NEXORA" in DEFAULT_NEXORA_SYSTEM_PROMPT
    assert "motor determinista" in DEFAULT_NEXORA_SYSTEM_PROMPT.lower()


def test_layered_document_condenser_cleans_noise_and_preserves_all_parts() -> None:
    from nexora.infrastructure.tasks.document_condenser import (
        LOCAL_AI_MAX_DOC_CHARS,
        condense_pages_for_ai,
    )

    page1 = "\n".join(
        [
            "ESTADÍSTICA DESCRIPTIVA E INFERENCIAL · TALLER EVALUATIVO",
            "Fundamentos de Probabilidad y Distribuciones",
            "Estudiante: Código / ID:",
            "Programa / Grupo: Fecha de entrega:",
            "Instrucciones de desarrollo: Resuelva cada ejercicio con procedimiento.",
            "Parte I. Probabilidad Simple y Compuesta",
            "1. Probabilidad simple: Calcule P(B).",
            "2. Probabilidad conjunta: Calcule P(A y R).",
            "3. Regla de la adición: Calcule P(C o D).",
            "Espacio para planteamiento resumido y respuestas de la Parte I:",
            "Estadística Descriptiva e Inferencial — Taller de Probabilidad Page 1 of 3",
        ]
    )
    page2 = "\n".join(
        [
            "Parte II. Probabilidad Total y Teorema de Bayes",
            "1. Construya un diagrama de árbol.",
            "2. Calcule probabilidad total de pieza defectuosa.",
            "3. Aplique Teorema de Bayes para proveedor Beta.",
            "Parte III. Distribución de Probabilidad de Poisson",
            "1. Probabilidad de exactamente 4 llamadas.",
            "2. Probabilidad de a lo sumo 2 llamadas.",
            "Espacio para planteamiento resumido y respuestas de la Parte III:",
            "Estadística Descriptiva e Inferencial — Taller de Probabilidad Page 2 of 3",
        ]
    )
    page3 = "\n".join(
        [
            "Parte IV. Distribución de Probabilidad Normal",
            "1. Duración menor a 430 minutos.",
            "2. Duración entre 450 y 530 minutos.",
            "Anexo: Formulario de Referencia",
            "Formula 1: P(A U B) = P(A) + P(B) - P(A n B) " + ("x" * 600),
            "Estadística Descriptiva e Inferencial — Taller de Probabilidad Page 3 of 3",
        ]
    )

    condensed = condense_pages_for_ai(
        [page1, page2, page3],
        max_chars=LOCAL_AI_MAX_DOC_CHARS,
        source_name="taller_estadistica.pdf",
    )
    assert len(condensed) <= LOCAL_AI_MAX_DOC_CHARS
    # Capa 1: ruido eliminado y anexo omitido
    assert "Estudiante: Código / ID:" not in condensed
    assert "Espacio para planteamiento" not in condensed
    assert "Page 1 of 3" not in condensed
    assert "Anexos/referencias omitidos" in condensed
    assert "x" * 100 not in condensed
    # Capa 2: todas las 4 partes y ejercicios presentes
    assert "Parte I" in condensed
    assert "Parte II" in condensed
    assert "Parte III" in condensed
    assert "Parte IV" in condensed
    assert "10 ejercicio(s)/ítem(s)" in condensed


def test_app_router_always_starts_at_dashboard_on_cold_boot_and_remembers_subtabs(tmp_path: Path) -> None:
    from nexora.domain.enums.domain_enums import ModuleId
    from nexora.infrastructure.configuration.manager import ConfigManager
    from nexora.infrastructure.configuration.schema import NexoraConfig
    from nexora.presentation.navigation.router import AppRouter

    cfg_mgr = ConfigManager(tmp_path / "nexora_config.json")
    cfg = NexoraConfig()
    cfg.window.last_module = ModuleId.PLANNER
    cfg_mgr.save(cfg)

    # Arranque en frio siempre abre en Dashboard sin historial previo
    router = AppRouter(config=cfg_mgr.load(), config_manager=cfg_mgr)
    assert router.currentModule == "dashboard"
    assert router.canGoBack is False

    # Durante la sesion (incluido segundo plano / bandeja) recuerda modulo, pestana y sub-pestana
    router.navigate("planner")
    router.setSubTab("planner", 0)
    router.setSubTab("planner:builder", 2)
    router.setSubTab("planner:my_schedule", 1)
    assert router.currentModule == "planner"
    assert router.canGoBack is True
    assert router.backLabel == "← Dashboard"
    assert router.getSubTab("planner:builder") == 2
    assert router.getSubTab("planner:my_schedule") == 1

    # Retroceso entre modulos preserva historial y regresa al Dashboard
    router.navigate("intelligence")
    assert router.backLabel == "← Planner"
    router.goBack()
    assert router.currentModule == "planner"
    assert router.getSubTab("planner:builder") == 2
    router.goBack()
    assert router.currentModule == "dashboard"
    assert router.canGoBack is False
