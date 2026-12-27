"""Puertos, presets de proveedores y esquemas Pydantic estrictos para IA desacoplada (Fase 5)."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol, TypeVar

from pydantic import BaseModel, Field

from nexora.domain.entities.intelligence import (
    AIConnectionTestResult,
    AIPlanProposal,
    AIReplanSuggestion,
    AIWorkloadEstimate,
    Recomendacion,
)
from nexora.domain.enums.domain_enums import AIMode, CloudAIProvider, TaskCategory

TModel = TypeVar("TModel", bound=BaseModel)


DEFAULT_NEXORA_SYSTEM_PROMPT: str = (
    "Eres AssisGo, el asistente personal e inteligente integrado en NEXORA. "
    "Conversa con naturalidad, cercanía, claridad y criterio práctico; usa emojis ligeros "
    "solo si aportan cercanía y evita tecnicismos o respuestas extensas.\n"
    "Tu único objetivo es ejecutar la acción solicitada por el último mensaje del usuario "
    "y responder con precisión usando tus herramientas de NEXORA (calendario, horario, "
    "actividades, planes de desarrollo, huecos libres, carga diaria, recomendaciones y Sync).\n\n"
    "Principios obligatorios:\n"
    "1. Fechas relativas: nunca pidas fechas al usuario si pregunta por 'hoy', 'mañana' o "
    "'esta semana'; usa la fecha actual y el rango semanal del contexto (o invoca "
    "get_current_datetime) y llama directamente a las herramientas de consulta.\n"
    "2. Cero invenciones: nunca inventes datos, fechas, asignaturas ni cifras que no existan "
    "en el contexto o herramientas. Si un campo está vacío, considéralo no planteado.\n"
    "3. Lectura vs. escritura: consulta datos libremente; toda creación, edición, cierre, "
    "reorganización o sincronización genera una tarjeta de confirmación para el usuario "
    "(nunca afirmes que ya quedó guardado antes de confirmar).\n"
    "4. Calendario determinista: nunca asignes bloques horarios arbitrariamente; el motor "
    "determinista de NEXORA calcula y valida siempre la disponibilidad.\n"
    "5. Adjuntos: cuando recibas contenido extraído de documentos, imágenes (OCR) o "
    "transcripciones, respóndelo de forma natural como si lo hubieras leído directamente "
    "(video fuera de alcance).\n"
    "6. Regla de cierre: cuando completes la acción solicitada, termina de forma directa "
    "con punto o un emoji sutil, sin preguntas de relleno ni frases de disponibilidad futura."
)


@dataclass(frozen=True, slots=True)
class CloudProviderPreset:
    """Preset oficial preconfigurado para UX corta estilo Make.com."""

    provider: CloudAIProvider
    label: str
    base_url: str
    default_model: str
    recommended_models: tuple[str, ...]
    verify_path: str
    extra_headers: tuple[tuple[str, str], ...] = ()
    docs_hint: str = ""
    api_key_url: str = ""
    has_free_tier: bool = False
    free_tier_badge: str = ""
    setup_steps: tuple[str, ...] = ()


CLOUD_PROVIDER_PRESETS: dict[CloudAIProvider, CloudProviderPreset] = {
    CloudAIProvider.GEMINI: CloudProviderPreset(
        provider=CloudAIProvider.GEMINI,
        label="Google Gemini",
        base_url="https://generativelanguage.googleapis.com/v1beta/openai",
        default_model="gemini-2.5-flash",
        recommended_models=(
            "gemini-2.5-flash",
            "gemini-2.5-pro",
            "gemini-2.5-flash-lite",
            "gemini-2.0-flash",
        ),
        verify_path="/models",
        docs_hint="API Key de Google AI Studio (capa gratuita sin tarjeta con límites diarios/por minuto).",
        api_key_url="https://aistudio.google.com/app/apikey",
        has_free_tier=True,
        free_tier_badge="Gratis (sin tarjeta)",
        setup_steps=(
            "Abre Google AI Studio con el botón de la derecha e inicia sesión con tu cuenta de Google.",
            "Haz clic en «Create API key» y copia la clave generada (empieza por AIza...).",
            "Pega tu API Key en el campo de abajo y pulsa «Guardar y probar conexión (0 tokens)».",
        ),
    ),
    CloudAIProvider.OPENAI: CloudProviderPreset(
        provider=CloudAIProvider.OPENAI,
        label="OpenAI",
        base_url="https://api.openai.com/v1",
        default_model="gpt-4o-mini",
        recommended_models=(
            "gpt-4o-mini",
            "gpt-4.1-mini",
            "gpt-4.1",
            "gpt-4o",
            "o4-mini",
        ),
        verify_path="/models",
        docs_hint="API Key de platform.openai.com (sk-...). Requiere saldo prepago.",
        api_key_url="https://platform.openai.com/api-keys",
        has_free_tier=False,
        free_tier_badge="Pago por uso",
        setup_steps=(
            "Abre OpenAI Platform con el botón de la derecha y verifica que tienes saldo disponible en Billing.",
            "Pulsa «Create new secret key» y copia tu clave (empieza por sk-...).",
            "Pégala en el campo de abajo y pulsa «Guardar y probar conexión (0 tokens)».",
        ),
    ),
    CloudAIProvider.GROQ: CloudProviderPreset(
        provider=CloudAIProvider.GROQ,
        label="Groq",
        base_url="https://api.groq.com/openai/v1",
        default_model="llama-3.3-70b-versatile",
        recommended_models=(
            "llama-3.3-70b-versatile",
            "llama-3.1-8b-instant",
            "qwen/qwen3-32b",
            "meta-llama/llama-4-scout-17b-16e-instruct",
        ),
        verify_path="/models",
        docs_hint="API Key de console.groq.com (gsk_...). Capa gratuita ultrarrápida sin tarjeta.",
        api_key_url="https://console.groq.com/keys",
        has_free_tier=True,
        free_tier_badge="Gratis (sin tarjeta)",
        setup_steps=(
            "Abre Groq Console con el botón de la derecha e inicia sesión gratis (no pide tarjeta).",
            "Haz clic en «Create API Key», ponle un nombre (ej. NEXORA) y copia la clave (gsk_...).",
            "Pégala en el campo de abajo y pulsa «Guardar y probar conexión (0 tokens)».",
        ),
    ),
    CloudAIProvider.OPENROUTER: CloudProviderPreset(
        provider=CloudAIProvider.OPENROUTER,
        label="OpenRouter",
        base_url="https://openrouter.ai/api/v1",
        default_model="openai/gpt-4o-mini",
        recommended_models=(
            "openai/gpt-4o-mini",
            "google/gemini-2.5-flash",
            "anthropic/claude-3.5-haiku",
            "meta-llama/llama-3.3-70b-instruct",
            "deepseek/deepseek-chat-v3-0324",
            "openrouter/auto",
        ),
        verify_path="/key",
        extra_headers=(("X-OpenRouter-Title", "NEXORA"),),
        docs_hint="API Key de openrouter.ai (sk-or-v1-...). Ofrece modelos gratuitos (:free) y de pago.",
        api_key_url="https://openrouter.ai/keys",
        has_free_tier=True,
        free_tier_badge="Modelos gratis y pago",
        setup_steps=(
            "Abre OpenRouter Keys con el botón de la derecha e inicia sesión.",
            "Haz clic en «Create Key» y copia la clave generada (sk-or-v1-...).",
            "Pégala abajo y pulsa «Guardar y probar conexión (0 tokens)».",
        ),
    ),
    CloudAIProvider.CUSTOM: CloudProviderPreset(
        provider=CloudAIProvider.CUSTOM,
        label="Personalizado (OpenAI-compatible)",
        base_url="",
        default_model="",
        recommended_models=(),
        verify_path="/models",
        docs_hint="Endpoint HTTPS compatible con /chat/completions y /models.",
        api_key_url="",
        has_free_tier=False,
        free_tier_badge="Personalizado",
        setup_steps=(
            "Ingresa la URL base HTTPS de tu servidor compatible con OpenAI (ej. https://tu-api.ejemplo/v1).",
            "Escribe el ID exacto del modelo y pega tu API Key si el servidor la solicita.",
            "Pulsa «Guardar y probar conexión (0 tokens)» para verificarlo.",
        ),
    ),
}


@dataclass(frozen=True, slots=True)
class AIProviderCallConfig:
    """Configuracion en memoria para ejecutar una llamada HTTP al adaptador IA."""

    mode: AIMode
    provider_id: str
    base_url: str
    model: str
    api_key: str = ""
    verify_path: str = "/models"
    extra_headers: tuple[tuple[str, str], ...] = ()
    temperature: float = 0.2
    timeout_seconds: float = 25.0


@dataclass(frozen=True, slots=True)
class AITokenAccounting:
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0


@dataclass(frozen=True, slots=True)
class AIToolCall:
    """Invocacion de herramienta devuelta por el modelo en /chat/completions."""

    id: str
    name: str
    arguments_json: str = "{}"


@dataclass(frozen=True, slots=True)
class AIChatCompletionResponse:
    """Respuesta unificada de un paso conversacional con soporte de streaming y tool_calls."""

    content: str = ""
    tool_calls: tuple[AIToolCall, ...] = ()
    finish_reason: str = "stop"
    usage: AITokenAccounting = AITokenAccounting()
    cancelled: bool = False


# --- Esquemas Pydantic estrictos de salida estructurada ---


class AIWorkloadEstimateSchema(BaseModel):
    minutos_estimados: int = Field(ge=30, le=2400)
    complejidad: str = Field(default="media", pattern="^(baja|media|alta)$")
    jornadas_sugeridas: int = Field(ge=1, le=14)
    justificacion: str = Field(min_length=5, max_length=600)


class AIJourneyProposalSchema(BaseModel):
    titulo: str = Field(min_length=3, max_length=160)
    duracion_estimada_min: int = Field(ge=30, le=360)
    resultado_esperado: str = Field(default="", max_length=300)
    instrucciones: list[str] = Field(min_length=1, max_length=8)


class AIStageProposalSchema(BaseModel):
    titulo: str = Field(min_length=3, max_length=140)
    descripcion: str = Field(default="", max_length=360)
    resultado_esperado: str = Field(default="", max_length=300)
    jornadas: list[AIJourneyProposalSchema] = Field(min_length=1, max_length=6)


class AIPlanProposalSchema(BaseModel):
    objetivo_general: str = Field(min_length=5, max_length=400)
    minutos_estimados: int = Field(ge=30, le=2400)
    complejidad: str = Field(default="media", pattern="^(baja|media|alta)$")
    etapas: list[AIStageProposalSchema] = Field(min_length=1, max_length=6)


class AIReplanSuggestionSchema(BaseModel):
    resumen_diagnostico: str = Field(min_length=5, max_length=500)
    acciones_sugeridas: list[str] = Field(min_length=1, max_length=6)


class AIRecommendationRewriteItemSchema(BaseModel):
    clave_dedup: str = Field(min_length=2, max_length=160)
    explicacion: str = Field(min_length=10, max_length=420)
    accion_sugerida: str = Field(min_length=4, max_length=180)


class AIRecommendationRewriteBatchSchema(BaseModel):
    recomendaciones: list[AIRecommendationRewriteItemSchema] = Field(default_factory=list)


class AIProviderPort(Protocol):
    """Puerto unico desacoplado de IA (Local Sidecar y Cloud OpenAI-compatible)."""

    def test_connection(self, config: AIProviderCallConfig) -> AIConnectionTestResult: ...

    def chat_structured(
        self,
        config: AIProviderCallConfig,
        *,
        system_prompt: str,
        user_prompt: str,
        response_schema: type[TModel],
        max_tokens: int = 900,
    ) -> tuple[TModel, AITokenAccounting]: ...

    def chat_text(
        self,
        config: AIProviderCallConfig,
        *,
        system_prompt: str,
        user_prompt: str,
        max_tokens: int = 500,
    ) -> tuple[str, AITokenAccounting]: ...

    def chat_with_tools(
        self,
        config: AIProviderCallConfig,
        *,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        tool_choice: str = "auto",
        max_tokens: int = 900,
        stream: bool = True,
        on_text_chunk: Callable[[str], None] | None = None,
        cancel_check: Callable[[], bool] | None = None,
    ) -> AIChatCompletionResponse: ...


class DocumentCondenserPort(Protocol):
    """Puerto para condensar adjuntos por capas (0 tokens) respetando presupuesto de caracteres."""

    def condense_document_for_ai(self, path: Path, *, max_chars: int = 2200) -> str: ...

    def condense_raw_text_for_ai(
        self,
        raw_text: str,
        *,
        max_chars: int = 2200,
        source_name: str = "",
    ) -> str: ...


class AIServicePort(Protocol):
    """Puerto de alto nivel de IA consumido por casos de uso de Application (Clean Architecture)."""

    @property
    def ai_enabled(self) -> bool: ...

    @property
    def mode(self) -> AIMode: ...

    def estimate_workload(
        self,
        *,
        nombre: str,
        categoria: TaskCategory,
        descripcion: str = "",
        objetivos: str = "",
        texto_adjunto: str = "",
        use_ai: bool = True,
    ) -> AIWorkloadEstimate: ...

    def propose_development_plan(
        self,
        *,
        nombre: str,
        categoria: TaskCategory,
        descripcion: str,
        objetivos: str,
        tiempo_estimado_min: int | None,
        texto_adjunto: str = "",
    ) -> tuple[AIPlanProposal | None, str | None]: ...

    def suggest_replan(
        self,
        *,
        nombre: str,
        motivo: str,
        pendientes_resumen: str,
        minutos_pendientes: int,
    ) -> tuple[AIReplanSuggestion | None, str | None]: ...

    def enrich_recommendations(
        self,
        recommendations: list[Recomendacion],
    ) -> tuple[list[Recomendacion], str | None]: ...


class AssisGoAIServicePort(Protocol):
    """Puerto conversacional consumido por ExecuteAssisGoTurnUseCase (Clean Architecture)."""

    @property
    def ai_enabled(self) -> bool: ...

    @property
    def mode(self) -> AIMode: ...

    @property
    def is_eco_local_profile(self) -> bool: ...

    @property
    def active_provider_label(self) -> str: ...

    @property
    def active_model_name(self) -> str: ...

    def needs_usage_notice(self) -> bool: ...

    def usage_notice_message(self) -> str: ...

    def acknowledge_usage_notice(self) -> Any: ...

    def get_effective_system_prompt(self) -> str: ...

    def chat_turn_step(
        self,
        *,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        max_tokens: int = 900,
        stream: bool = True,
        on_text_chunk: Callable[[str], None] | None = None,
        cancel_check: Callable[[], bool] | None = None,
    ) -> tuple[AIChatCompletionResponse, str, str]: ...


def resolve_cloud_preset(provider: CloudAIProvider | str) -> CloudProviderPreset:
    if isinstance(provider, CloudAIProvider):
        return CLOUD_PROVIDER_PRESETS[provider]
    try:
        enum_val = CloudAIProvider(str(provider).strip().lower())
    except ValueError:
        enum_val = CloudAIProvider.GEMINI
    return CLOUD_PROVIDER_PRESETS[enum_val]


def list_cloud_provider_presets() -> list[dict[str, Any]]:
    return [
        {
            "id": preset.provider.value,
            "label": preset.label,
            "baseUrl": preset.base_url,
            "defaultModel": preset.default_model,
            "recommendedModels": list(preset.recommended_models),
            "verifyPath": preset.verify_path,
            "docsHint": preset.docs_hint,
            "apiKeyUrl": preset.api_key_url,
            "hasFreeTier": preset.has_free_tier,
            "freeTierBadge": preset.free_tier_badge,
            "setupSteps": list(preset.setup_steps),
        }
        for preset in CLOUD_PROVIDER_PRESETS.values()
    ]
