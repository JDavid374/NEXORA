"""Orquestador desacoplado de IA (Fase 5): 3 modos exclusivos, aviso unico, presupuesto y fallback."""

from __future__ import annotations

import logging
import re
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Any

from nexora.application.ports.ai_provider_port import (
    DEFAULT_NEXORA_SYSTEM_PROMPT,
    AIChatCompletionResponse,
    AIPlanProposalSchema,
    AIProviderCallConfig,
    AIProviderPort,
    AIRecommendationRewriteBatchSchema,
    AIReplanSuggestionSchema,
    AIWorkloadEstimateSchema,
    resolve_cloud_preset,
)
from nexora.application.ports.credential_store import CredentialStorePort
from nexora.domain.entities.intelligence import (
    AIConnectionTestResult,
    AIJourneyProposal,
    AIPlanProposal,
    AIReplanSuggestion,
    AIStageProposal,
    AITokenUsageSnapshot,
    AIWorkloadEstimate,
    Recomendacion,
)
from nexora.domain.enums.domain_enums import (
    AIMode,
    CloudAIProvider,
    LocalRamProfile,
    TaskCategory,
)
from nexora.domain.exceptions.errors import NexoraError as DomainError
from nexora.domain.exceptions.errors import SecurityError
from nexora.infrastructure.ai.local_sidecar_manager import (
    LocalLlamaSidecarManager,
    LocalSidecarStatus,
)
from nexora.infrastructure.ai.openai_compatible_provider import AIProviderError
from nexora.infrastructure.ai.token_budget_guard import (
    TokenBudgetExceededError,
    TokenBudgetGuard,
)
from nexora.infrastructure.configuration.manager import ConfigManager
from nexora.infrastructure.configuration.schema import IntelligenceConfig, NexoraConfig
from nexora.infrastructure.logging.logger_config import redact_secrets
from nexora.infrastructure.security.keyring_store import mask_secret_preview

logger = logging.getLogger("nexora.application.ai_orchestrator")

_ITEM_COUNT_RE = re.compile(
    r"\b(\d{1,3})\s*(?:ejercicios?|problemas?|puntos?|preguntas?|temas?|paginas?|articulos?|modulos?|casos?)\b",
    re.IGNORECASE,
)


def cloud_api_key_credential_name(provider: CloudAIProvider | str) -> str:
    provider_id = provider.value if isinstance(provider, CloudAIProvider) else str(provider).strip().lower()
    return f"ai.cloud.{provider_id}.api_key"


def deterministic_estimate_workload(
    *,
    nombre: str,
    categoria: TaskCategory,
    descripcion: str = "",
    objetivos: str = "",
    texto_adjunto: str = "",
) -> AIWorkloadEstimate:
    """Estimador heuristico determinista (100% offline) cuando la IA no esta activa o falla."""
    base_by_category: dict[TaskCategory, int] = {
        TaskCategory.CONSULTA: 120,
        TaskCategory.TALLER: 180,
        TaskCategory.INVESTIGACION: 240,
        TaskCategory.ESTUDIO: 180,
        TaskCategory.EXPOSICION: 150,
        TaskCategory.PROYECTO: 360,
        TaskCategory.LECTURA: 90,
        TaskCategory.PERSONALIZADA: 120,
    }
    base_min = base_by_category.get(categoria, 150)
    combined_text = " ".join(part for part in (nombre, descripcion, objetivos, texto_adjunto[:1500]) if part)
    lower = combined_text.lower()

    # Detectar cantidad explicita de ejercicios/problemas/paginas
    counts = [int(m.group(1)) for m in _ITEM_COUNT_RE.finditer(combined_text) if int(m.group(1)) > 0]
    if counts:
        max_items = min(80, max(counts))
        per_item_min = 12 if categoria in {TaskCategory.TALLER, TaskCategory.CONSULTA, TaskCategory.ESTUDIO} else 10
        item_based = max_items * per_item_min
        base_min = max(base_min, item_based)

    # Ajustes por indicadores de complejidad en el enunciado
    complex_markers = (
        "demostracion",
        "investigacion",
        "implementar",
        "arquitectura",
        "ensayo",
        "distribucion",
        "bayes",
        "poisson",
        "algoritmo",
        "base de datos",
        "modelo matematico",
        "informe completo",
        "bibliografia",
        "codigo",
    )
    hits = sum(1 for marker in complex_markers if marker in lower)
    if hits >= 3:
        base_min = int(round(base_min * 1.25))
    elif hits >= 1:
        base_min = int(round(base_min * 1.1))

    # Redondear a bloques limpios de 30 min dentro de [60, 1200]
    minutos = max(60, min(1200, int(round(base_min / 30.0)) * 30))
    if minutos <= 120:
        complejidad = "baja"
    elif minutos <= 300:
        complejidad = "media"
    else:
        complejidad = "alta"
    jornadas = max(1, min(8, (minutos + 89) // 90))
    return AIWorkloadEstimate(
        minutos_estimados=minutos,
        complejidad=complejidad,
        jornadas_sugeridas=jornadas,
        justificacion=(
            f"Estimacion determinista offline segun categoria '{categoria.value}'"
            + (f" y {max(counts)} elementos detectados en el enunciado." if counts else ".")
        ),
        origen="determinista",
        tokens_usados=0,
    )


class IntelligenceAIService:
    """Fachada unica de configuracion, seguridad, presupuesto y llamadas IA con fallback."""

    def __init__(
        self,
        *,
        config_manager: ConfigManager,
        config_getter: Callable[[], NexoraConfig],
        credential_store: CredentialStorePort,
        provider: AIProviderPort,
        local_sidecar: LocalLlamaSidecarManager,
        budget_guard: TokenBudgetGuard,
        on_intelligence_saved: Callable[[IntelligenceConfig], None] | None = None,
    ) -> None:
        self._config_manager = config_manager
        self._config_getter = config_getter
        self._credential_store = credential_store
        self._provider = provider
        self._local_sidecar = local_sidecar
        self._budget_guard = budget_guard
        self._on_intelligence_saved = on_intelligence_saved

    @property
    def intelligence_config(self) -> IntelligenceConfig:
        return self._config_getter().intelligence

    @property
    def mode(self) -> AIMode:
        return self.intelligence_config.mode

    @property
    def ai_enabled(self) -> bool:
        return self.mode != AIMode.DISABLED

    @property
    def is_eco_local_profile(self) -> bool:
        if self.mode != AIMode.LOCAL_SIDECAR:
            return False
        status = self._local_sidecar.get_status(self.intelligence_config.local_ram_profile)
        return status.effective_profile == LocalRamProfile.ECO

    @property
    def active_provider_label(self) -> str:
        cfg = self.intelligence_config
        if cfg.mode == AIMode.DISABLED:
            return "Desactivada"
        if cfg.mode == AIMode.LOCAL_SIDECAR:
            return "IA Local (llama.cpp)"
        preset = resolve_cloud_preset(cfg.cloud_provider)
        return cfg.cloud_connection_name.strip() or preset.label

    @property
    def active_model_name(self) -> str:
        cfg = self.intelligence_config
        if cfg.mode == AIMode.DISABLED:
            return ""
        if cfg.mode == AIMode.LOCAL_SIDECAR:
            status = self._local_sidecar.get_status(cfg.local_ram_profile)
            return status.model_spec.model_id
        preset = resolve_cloud_preset(cfg.cloud_provider)
        return cfg.cloud_model.strip() or preset.default_model

    def _persist_intelligence(self, updated: IntelligenceConfig) -> IntelligenceConfig:
        cfg = self._config_getter()
        cfg.intelligence = updated
        self._config_manager.save(cfg)
        if self._on_intelligence_saved is not None:
            try:
                self._on_intelligence_saved(updated)
            except Exception as exc:
                logger.warning("No se pudo sincronizar config.intelligence real: %s", redact_secrets(str(exc)))
        return updated

    # --- Aviso unico de consumo (`usage_notice_acknowledged`) ---

    def needs_usage_notice(self) -> bool:
        """Indica si debe mostrarse el aviso unico antes de la primera llamada IA con este modo/proveedor."""
        if not self.ai_enabled:
            return False
        return not self.intelligence_config.usage_notice_acknowledged

    def usage_notice_message(self) -> str:
        cfg = self.intelligence_config
        if cfg.mode == AIMode.LOCAL_SIDECAR:
            return (
                "Vas a usar la IA Local de NEXORA (llama.cpp en tu propio equipo). "
                "No consume tokens ni envia datos a Internet, pero utilizara CPU y RAM temporalmente "
                "y se apagara automaticamente tras la inactividad."
            )
        preset = resolve_cloud_preset(cfg.cloud_provider)
        conn_label = cfg.cloud_connection_name.strip() or preset.label
        return (
            f"Vas a enviar el contexto de esta actividad a {preset.label} "
            f"(conexion «{conn_label}», modelo «{cfg.cloud_model or preset.default_model}»). "
            "Esta accion consume tokens de tu cuota personal. Las fechas y horarios siguen siendo "
            "calculados 100% de forma determinista por NEXORA."
        )

    def acknowledge_usage_notice(self) -> IntelligenceConfig:
        current = self.intelligence_config
        if current.usage_notice_acknowledged:
            return current
        updated = current.model_copy(update={"usage_notice_acknowledged": True})
        return self._persist_intelligence(updated)

    # --- Gestion de los 3 modos mutuamente excluyentes ---

    def set_mode_disabled(self) -> IntelligenceConfig:
        """Activa el modo 100% determinista offline y detiene cualquier sidecar local."""
        self._local_sidecar.stop()
        current = self.intelligence_config
        reset_notice = current.mode != AIMode.DISABLED
        updated = current.model_copy(
            update={
                "mode": AIMode.DISABLED,
                "usage_notice_acknowledged": False if reset_notice else current.usage_notice_acknowledged,
            }
        )
        return self._persist_intelligence(updated)

    def configure_local_sidecar(
        self,
        *,
        ram_profile: LocalRamProfile | None = None,
        idle_shutdown_seconds: int | None = None,
        activate: bool = True,
    ) -> IntelligenceConfig:
        """Configura el perfil local y opcionalmente activa el modo local_sidecar."""
        current = self.intelligence_config
        new_profile = ram_profile if ram_profile is not None else current.local_ram_profile
        new_idle = (
            max(30, min(1800, int(idle_shutdown_seconds)))
            if idle_shutdown_seconds is not None
            else current.local_idle_shutdown_seconds
        )
        new_mode = AIMode.LOCAL_SIDECAR if activate else current.mode
        reset_notice = new_mode != current.mode

        if new_mode == AIMode.LOCAL_SIDECAR:
            status = self._local_sidecar.get_status(new_profile)
            if not (status.binary_installed and status.model_installed):
                raise DomainError(
                    "Primero debes descargar el motor y modelo local en 1 clic antes de activar IA Local."
                )

        updated = current.model_copy(
            update={
                "mode": new_mode,
                "local_ram_profile": new_profile,
                "local_idle_shutdown_seconds": new_idle,
                "usage_notice_acknowledged": False if reset_notice else current.usage_notice_acknowledged,
            }
        )
        return self._persist_intelligence(updated)

    def get_local_sidecar_status(self, requested_profile: LocalRamProfile | None = None) -> LocalSidecarStatus:
        profile = requested_profile or self.intelligence_config.local_ram_profile
        return self._local_sidecar.get_status(profile)

    def download_local_sidecar(
        self,
        requested_profile: LocalRamProfile | None = None,
        *,
        progress_callback: Callable[[str, int, int], None] | None = None,
    ) -> LocalSidecarStatus:
        profile = requested_profile or self.intelligence_config.local_ram_profile
        return self._local_sidecar.download_and_install(profile, progress_callback=progress_callback)

    def delete_local_model(self, requested_profile: LocalRamProfile | None = None) -> bool:
        profile = requested_profile or self.intelligence_config.local_ram_profile
        removed = self._local_sidecar.delete_local_model(profile)
        if self.mode == AIMode.LOCAL_SIDECAR:
            self.set_mode_disabled()
        return removed

    def stop_local_sidecar(self) -> bool:
        return self._local_sidecar.stop()

    def get_masked_cloud_api_key(self, provider: CloudAIProvider | None = None) -> str:
        target = provider or self.intelligence_config.cloud_provider
        try:
            secret = self._credential_store.get_secret(cloud_api_key_credential_name(target))
        except SecurityError as exc:
            logger.warning("Error leyendo API Key desde keyring: %s", redact_secrets(str(exc)))
            return "No disponible (error de keyring)"
        return mask_secret_preview(secret)

    def has_cloud_api_key(self, provider: CloudAIProvider | None = None) -> bool:
        target = provider or self.intelligence_config.cloud_provider
        try:
            secret = self._credential_store.get_secret(cloud_api_key_credential_name(target))
        except SecurityError as exc:
            logger.warning("Error verificando API Key en keyring: %s", redact_secrets(str(exc)))
            return False
        return bool(secret and secret.strip())

    def delete_cloud_api_key(self, provider: CloudAIProvider | None = None) -> bool:
        target = provider or self.intelligence_config.cloud_provider
        self._credential_store.delete_secret(cloud_api_key_credential_name(target))
        if self.mode == AIMode.CLOUD and self.intelligence_config.cloud_provider == target:
            self.set_mode_disabled()
        return True

    def cleanup_unused_cloud_api_keys(
        self,
        *,
        keep_provider: CloudAIProvider | None = None,
    ) -> int:
        """Elimina API Keys huerfanas/no utilizadas de proveedores inactivos en keyring."""
        active = keep_provider if keep_provider is not None else (
            self.intelligence_config.cloud_provider if self.mode == AIMode.CLOUD else None
        )
        removed = 0
        for prov in CloudAIProvider:
            if prov == active:
                continue
            key_name = cloud_api_key_credential_name(prov)
            try:
                if self._credential_store.get_secret(key_name):
                    self._credential_store.delete_secret(key_name)
                    removed += 1
            except SecurityError as exc:
                logger.warning("No se pudo limpiar credencial huerfana '%s': %s", key_name, redact_secrets(str(exc)))
        return removed

    def save_and_test_cloud_connection(
        self,
        *,
        provider: CloudAIProvider,
        connection_name: str,
        api_key_input: str = "",
        model_override: str = "",
        custom_base_url: str = "",
        activate: bool = True,
    ) -> AIConnectionTestResult:
        """Valida con 0 tokens (GET /key en OpenRouter, GET /models en el resto) antes de activar Cloud."""
        preset = resolve_cloud_preset(provider)
        key_name = cloud_api_key_credential_name(provider)
        entered_key = api_key_input.strip()
        try:
            stored_key = "" if entered_key else (self._credential_store.get_secret(key_name) or "").strip()
        except SecurityError as exc:
            return AIConnectionTestResult(
                ok=False,
                mode=AIMode.CLOUD,
                provider=provider.value,
                endpoint_checked=preset.base_url,
                status_code=None,
                message=f"No se pudo acceder al almacén seguro de credenciales (Keyring): {redact_secrets(str(exc))}",
            )
        effective_key = entered_key or stored_key

        base_url = custom_base_url.strip() if provider == CloudAIProvider.CUSTOM else preset.base_url
        effective_model = model_override.strip() or preset.default_model
        if provider == CloudAIProvider.CUSTOM and not effective_model:
            return AIConnectionTestResult(
                ok=False,
                mode=AIMode.CLOUD,
                provider=provider.value,
                endpoint_checked=base_url,
                status_code=None,
                message="Debes indicar el nombre del modelo para un proveedor personalizado.",
            )

        call_cfg = AIProviderCallConfig(
            mode=AIMode.CLOUD,
            provider_id=provider.value,
            base_url=base_url,
            model=effective_model,
            api_key=effective_key,
            verify_path=preset.verify_path,
            extra_headers=preset.extra_headers,
            temperature=self.intelligence_config.temperature,
        )
        result = self._provider.test_connection(call_cfg)
        if not result.ok:
            # No activamos ni guardamos una conexion rota.
            return result

        if entered_key:
            try:
                self._credential_store.set_secret(key_name, entered_key)
            except SecurityError as exc:
                return AIConnectionTestResult(
                    ok=False,
                    mode=AIMode.CLOUD,
                    provider=provider.value,
                    endpoint_checked=result.endpoint_checked,
                    status_code=result.status_code,
                    message=(
                        "La conexión fue válida pero falló el guardado seguro en Keyring: "
                        f"{redact_secrets(str(exc))}"
                    ),
                )

        current = self.intelligence_config
        new_mode = AIMode.CLOUD if activate else current.mode
        mode_or_provider_changed = (
            new_mode != current.mode or provider != current.cloud_provider
        )

        if new_mode == AIMode.CLOUD:
            self._local_sidecar.stop()

        updated = current.model_copy(
            update={
                "mode": new_mode,
                "cloud_provider": provider,
                "cloud_connection_name": connection_name.strip() or f"Mi {preset.label}",
                "cloud_model": effective_model,
                "cloud_custom_base_url": base_url if provider == CloudAIProvider.CUSTOM else "",
                "usage_notice_acknowledged": (
                    False if mode_or_provider_changed else current.usage_notice_acknowledged
                ),
            }
        )
        self._persist_intelligence(updated)
        return result

    def update_governance_settings(
        self,
        *,
        monthly_token_limit: int | None = None,
        proactive_recommendations_enabled: bool | None = None,
        temperature: float | None = None,
        custom_system_prompt: str | None = None,
    ) -> IntelligenceConfig:
        current = self.intelligence_config
        updates: dict[str, Any] = {}
        if monthly_token_limit is not None:
            updates["monthly_token_limit"] = max(1000, min(50_000_000, int(monthly_token_limit)))
        if proactive_recommendations_enabled is not None:
            updates["proactive_recommendations_enabled"] = bool(proactive_recommendations_enabled)
        if temperature is not None:
            updates["temperature"] = max(0.0, min(1.0, float(temperature)))
        if custom_system_prompt is not None:
            updates["custom_system_prompt"] = custom_system_prompt.strip()[:4000]
        if not updates:
            return current
        updated = current.model_copy(update=updates)
        return self._persist_intelligence(updated)

    def get_effective_system_prompt(self) -> str:
        """Devuelve el System Prompt configurado por el usuario o la plantilla base NEXORA."""
        custom = (self.intelligence_config.custom_system_prompt or "").strip()
        return custom if custom else DEFAULT_NEXORA_SYSTEM_PROMPT

    def _compose_system_prompt(self, task_instruction: str) -> str:
        base = self.get_effective_system_prompt()
        return f"{base}\n\nInstrucción específica de esta operación:\n{task_instruction.strip()}"

    def get_token_usage_snapshot(self) -> AITokenUsageSnapshot:
        """Retorna el consumo mensual del presupuesto Cloud (separado de IA Local)."""
        return self._budget_guard.get_snapshot(
            monthly_limit=self.intelligence_config.monthly_token_limit
        )

    def get_local_usage_telemetry(self) -> tuple[int, int]:
        """Retorna (tokens, llamadas) del sidecar local este mes como telemetria independiente."""
        return self._budget_guard.get_local_telemetry()

    def _assert_budget_for_active_mode(self) -> None:
        """Aplica el tope mensual exclusivamente a IA Cloud (AUD4-F04); IA Local nunca se bloquea."""
        if self.mode == AIMode.CLOUD:
            self._budget_guard.assert_within_budget(
                monthly_limit=self.intelligence_config.monthly_token_limit
            )

    # --- Construccion interna de llamada activa ---

    def _build_active_call_config(self) -> AIProviderCallConfig:
        cfg = self.intelligence_config
        if cfg.mode == AIMode.DISABLED:
            raise AIProviderError("La IA esta desactivada (modo 100% determinista offline).")

        if cfg.mode == AIMode.LOCAL_SIDECAR:
            base_url, model_id = self._local_sidecar.ensure_running(
                requested_profile=cfg.local_ram_profile,
                idle_shutdown_seconds=cfg.local_idle_shutdown_seconds,
            )
            return AIProviderCallConfig(
                mode=AIMode.LOCAL_SIDECAR,
                provider_id="local_sidecar",
                base_url=base_url,
                model=model_id,
                api_key="",
                verify_path="/models",
                temperature=cfg.temperature,
                timeout_seconds=120.0,
            )

        preset = resolve_cloud_preset(cfg.cloud_provider)
        api_key = (self._credential_store.get_secret(cloud_api_key_credential_name(cfg.cloud_provider)) or "").strip()
        if not api_key:
            raise AIProviderError(
                "No se encontro la API Key en el almacen seguro del sistema. "
                "Vuelve a configurarla en Configuracion > Inteligencia Artificial."
            )
        base_url = (
            (cfg.cloud_custom_base_url or "").strip()
            if cfg.cloud_provider == CloudAIProvider.CUSTOM
            else preset.base_url
        )
        model_name = cfg.cloud_model.strip() or preset.default_model
        return AIProviderCallConfig(
            mode=AIMode.CLOUD,
            provider_id=cfg.cloud_provider.value,
            base_url=base_url,
            model=model_name,
            api_key=api_key,
            verify_path=preset.verify_path,
            extra_headers=preset.extra_headers,
            temperature=cfg.temperature,
            timeout_seconds=30.0,
        )

    @contextmanager
    def _sidecar_request_scope(self, call_cfg: AIProviderCallConfig) -> Iterator[None]:
        if call_cfg.mode == AIMode.LOCAL_SIDECAR:
            with self._local_sidecar.active_request(
                self.intelligence_config.local_idle_shutdown_seconds
            ):
                yield
        else:
            yield

    def _record_usage_and_touch(
        self,
        call_cfg: AIProviderCallConfig,
        operacion: str,
        prompt_tokens: int,
        completion_tokens: int,
        total_tokens: int,
    ) -> None:
        if call_cfg.mode == AIMode.LOCAL_SIDECAR:
            self._local_sidecar.touch_activity(self.intelligence_config.local_idle_shutdown_seconds)
        self._budget_guard.record_usage(
            modo=call_cfg.mode.value,
            proveedor=call_cfg.provider_id,
            modelo=call_cfg.model,
            operacion=operacion,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            total_tokens=total_tokens,
        )

    # --- Operaciones IA desacopladas con fallback determinista ---

    def estimate_workload(
        self,
        *,
        nombre: str,
        categoria: TaskCategory,
        descripcion: str = "",
        objetivos: str = "",
        texto_adjunto: str = "",
        use_ai: bool = True,
    ) -> AIWorkloadEstimate:
        """Estima esfuerzo academico real en minutos. Fallback automatico a heuristica determinista."""
        fallback = deterministic_estimate_workload(
            nombre=nombre,
            categoria=categoria,
            descripcion=descripcion,
            objetivos=objetivos,
            texto_adjunto=texto_adjunto,
        )
        if not use_ai or not self.ai_enabled:
            return fallback

        try:
            self._assert_budget_for_active_mode()
            call_cfg = self._build_active_call_config()
            system_prompt = self._compose_system_prompt(
                "Analiza la carga académica real de una actividad estudiantil y estima cuántos "
                "minutos reales requiere completarla con calidad, su complejidad (baja, media o alta) "
                "y en cuántas jornadas sugeridas conviene dividirla. No inventes fechas ni horas de calendario."
            )
            att_budget = 2200 if call_cfg.mode == AIMode.LOCAL_SIDECAR else 4500
            user_prompt = (
                f"Actividad: {nombre}\n"
                f"Categoria: {categoria.value}\n"
                f"Notas/Descripcion: {descripcion or 'N/A'}\n"
                f"Objetivos: {objetivos or 'N/A'}\n"
                f"Extracto condensado de documento adjunto: {texto_adjunto[:att_budget] or 'N/A'}"
            )
            with self._sidecar_request_scope(call_cfg):
                parsed, usage = self._provider.chat_structured(
                    call_cfg,
                    system_prompt=system_prompt,
                    user_prompt=user_prompt,
                    response_schema=AIWorkloadEstimateSchema,
                    max_tokens=320,
                )
            self._record_usage_and_touch(
                call_cfg,
                "estimate_workload",
                usage.prompt_tokens,
                usage.completion_tokens,
                usage.total_tokens,
            )
            minutos = max(30, min(2400, int(round(parsed.minutos_estimados / 15.0)) * 15))
            return AIWorkloadEstimate(
                minutos_estimados=minutos,
                complejidad=parsed.complejidad,
                jornadas_sugeridas=parsed.jornadas_sugeridas,
                justificacion=parsed.justificacion.strip(),
                origen="ia",
                tokens_usados=usage.total_tokens,
            )
        except (TokenBudgetExceededError, AIProviderError, DomainError) as exc:
            logger.warning("Fallback determinista en estimate_workload: %s", redact_secrets(str(exc)))
            return AIWorkloadEstimate(
                minutos_estimados=fallback.minutos_estimados,
                complejidad=fallback.complejidad,
                jornadas_sugeridas=fallback.jornadas_sugeridas,
                justificacion=f"{fallback.justificacion} (Fallback automatico: {redact_secrets(str(exc))})",
                origen="determinista",
                tokens_usados=0,
            )

    def propose_development_plan(
        self,
        *,
        nombre: str,
        categoria: TaskCategory,
        descripcion: str,
        objetivos: str,
        tiempo_estimado_min: int | None,
        texto_adjunto: str = "",
    ) -> tuple[AIPlanProposal | None, str | None]:
        """Solicita estructura de etapas, jornadas e instrucciones a la IA (sin fechas ni horarios).

        Devuelve (propuesta_o_None, advertencia_o_None). Si falla o excede presupuesto, retorna None
        para que Tasks ejecute su plantilla SIGA determinista sin interrupcion.
        """
        if not self.ai_enabled:
            return None, "IA desactivada; se aplico generacion determinista."

        try:
            self._assert_budget_for_active_mode()
            call_cfg = self._build_active_call_config()
            system_prompt = self._compose_system_prompt(
                "Descompón la actividad universitaria en etapas claras (metodología SIGA), "
                "jornadas de trabajo con duración estimada realista en minutos (entre 30 y 180 min "
                "por jornada) e instrucciones accionables concretas (máximo 4 etapas, 1-2 jornadas "
                "por etapa y 2-4 instrucciones breves por jornada). NO asignes fechas ni horarios "
                "de calendario: el motor determinista de NEXORA distribuirá los bloques horarios."
            )
            est_hint = (
                f"{tiempo_estimado_min} minutos (referencia del estudiante, puedes ajustarlo si el enunciado requiere mas o menos)"
                if tiempo_estimado_min and tiempo_estimado_min > 0
                else "No especificado; calcula la carga academica real en minutos."
            )
            att_budget = 2200 if call_cfg.mode == AIMode.LOCAL_SIDECAR else 4500
            user_prompt = (
                f"Actividad: {nombre}\n"
                f"Categoria: {categoria.value}\n"
                f"Tiempo estimado inicial: {est_hint}\n"
                f"Notas/Descripcion: {descripcion or 'N/A'}\n"
                f"Objetivos: {objetivos or 'N/A'}\n"
                f"Contenido condensado de adjuntos: {texto_adjunto[:att_budget] or 'N/A'}"
            )
            with self._sidecar_request_scope(call_cfg):
                parsed, usage = self._provider.chat_structured(
                    call_cfg,
                    system_prompt=system_prompt,
                    user_prompt=user_prompt,
                    response_schema=AIPlanProposalSchema,
                    max_tokens=1100,
                )
            self._record_usage_and_touch(
                call_cfg,
                "generate_development_plan",
                usage.prompt_tokens,
                usage.completion_tokens,
                usage.total_tokens,
            )
            etapas: list[AIStageProposal] = []
            total_min = 0
            for st in parsed.etapas:
                jornadas = tuple(
                    AIJourneyProposal(
                        titulo=j.titulo.strip(),
                        duracion_estimada_min=max(30, min(360, int(round(j.duracion_estimada_min / 15.0)) * 15)),
                        resultado_esperado=j.resultado_esperado.strip(),
                        instrucciones=tuple(ins.strip() for ins in j.instrucciones if ins.strip()),
                    )
                    for j in st.jornadas
                )
                if not jornadas:
                    continue
                total_min += sum(j.duracion_estimada_min for j in jornadas)
                etapas.append(
                    AIStageProposal(
                        titulo=st.titulo.strip(),
                        descripcion=st.descripcion.strip(),
                        resultado_esperado=st.resultado_esperado.strip(),
                        jornadas=jornadas,
                    )
                )
            if not etapas:
                return None, "La IA no devolvio etapas validas; se uso plantilla determinista."

            return (
                AIPlanProposal(
                    objetivo_general=parsed.objetivo_general.strip(),
                    minutos_estimados=max(30, total_min or parsed.minutos_estimados),
                    complejidad=parsed.complejidad,
                    etapas=tuple(etapas),
                    origen="ia",
                    tokens_usados=usage.total_tokens,
                ),
                None,
            )
        except (TokenBudgetExceededError, AIProviderError, DomainError) as exc:
            msg = redact_secrets(str(exc))
            logger.warning("Fallback determinista en propose_development_plan: %s", msg)
            return None, f"No se pudo generar con IA ({msg}). Se aplico el plan determinista."

    def suggest_replan(
        self,
        *,
        nombre: str,
        motivo: str,
        pendientes_resumen: str,
        minutos_pendientes: int,
    ) -> tuple[AIReplanSuggestion | None, str | None]:
        """Genera un diagnostico y sugerencias de priorizacion al reorganizar un plan con IA."""
        if not self.ai_enabled:
            return None, None
        try:
            self._assert_budget_for_active_mode()
            call_cfg = self._build_active_call_config()
            system_prompt = self._compose_system_prompt(
                "Analiza el estado de una actividad académica que se va a reorganizar y entrega un "
                "diagnóstico conciso y acciones prácticas para priorizar el trabajo pendiente sin "
                "inventar fechas ni horarios."
            )
            user_prompt = (
                f"Actividad: {nombre}\n"
                f"Motivo de reorganizacion: {motivo}\n"
                f"Minutos pendientes estimados: {minutos_pendientes}\n"
                f"Jornadas pendientes:\n{pendientes_resumen[:2000]}"
            )
            with self._sidecar_request_scope(call_cfg):
                parsed, usage = self._provider.chat_structured(
                    call_cfg,
                    system_prompt=system_prompt,
                    user_prompt=user_prompt,
                    response_schema=AIReplanSuggestionSchema,
                    max_tokens=420,
                )
            self._record_usage_and_touch(
                call_cfg,
                "reorganize_development_plan",
                usage.prompt_tokens,
                usage.completion_tokens,
                usage.total_tokens,
            )
            return (
                AIReplanSuggestion(
                    resumen_diagnostico=parsed.resumen_diagnostico.strip(),
                    acciones_sugeridas=tuple(a.strip() for a in parsed.acciones_sugeridas if a.strip()),
                    tokens_usados=usage.total_tokens,
                ),
                None,
            )
        except (TokenBudgetExceededError, AIProviderError, DomainError) as exc:
            msg = redact_secrets(str(exc))
            logger.warning("Fallback determinista en suggest_replan: %s", msg)
            return None, f"Reorganizacion completada de forma determinista (IA omitida: {msg})."

    def enrich_recommendations(
        self,
        recommendations: list[Recomendacion],
    ) -> tuple[list[Recomendacion], str | None]:
        """Opcionalmente mejora redaccion de recomendaciones activas sin alterar hechos ni prioridades."""
        if not self.ai_enabled or not recommendations:
            return recommendations, None
        top_items = recommendations[:5]
        try:
            self._assert_budget_for_active_mode()
            call_cfg = self._build_active_call_config()
            system_prompt = self._compose_system_prompt(
                "Reescribe de forma clara, cercana y accionable estas recomendaciones académicas "
                "detectadas determinísticamente por NEXORA. Conserva exactamente cada clave_dedup y "
                "NO inventes fechas, asignaturas ni cifras que no estén presentes."
            )
            lines = [
                f"- clave_dedup: {r.clave_dedup} | titulo: {r.titulo} | explicacion: {r.explicacion} | accion: {r.accion_sugerida}"
                for r in top_items
            ]
            with self._sidecar_request_scope(call_cfg):
                parsed, usage = self._provider.chat_structured(
                    call_cfg,
                    system_prompt=system_prompt,
                    user_prompt="\n".join(lines),
                    response_schema=AIRecommendationRewriteBatchSchema,
                    max_tokens=650,
                )
            self._record_usage_and_touch(
                call_cfg,
                "enrich_recommendations",
                usage.prompt_tokens,
                usage.completion_tokens,
                usage.total_tokens,
            )
            by_key = {item.clave_dedup: item for item in parsed.recomendaciones}
            for rec in top_items:
                rewritten = by_key.get(rec.clave_dedup)
                if rewritten is not None:
                    rec.explicacion = rewritten.explicacion.strip()
                    rec.accion_sugerida = rewritten.accion_sugerida.strip()
                    rec.enriquecida_con_ia = True
            return recommendations, None
        except (TokenBudgetExceededError, AIProviderError, DomainError) as exc:
            msg = redact_secrets(str(exc))
            logger.warning("Fallback determinista en enrich_recommendations: %s", msg)
            return recommendations, f"Recomendaciones calculadas deterministicamente (IA omitida: {msg})."

    # --- Fase 7: Paso conversacional AssisGo (tool-calling + streaming SSE + budget guard) ---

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
        """Ejecuta un paso conversacional de AssisGo con tool-calling y streaming SSE.

        Respeta:
        - Bloqueo de presupuesto mensual solo para Cloud (AUD4-F04; Local nunca bloqueado por cuota Cloud).
        - Sidecar local llama-server con --jinja y pausa del timer de inactividad durante inferencia.
        - Contabilidad de tokens y redaccion Zero-Leak de errores.
        """
        if not self.ai_enabled:
            raise AIProviderError(
                "AssisGo requiere tener IA activa (IA Local o IA en la Nube). "
                "Actívala desde Configuración → Inteligencia Artificial."
            )

        self._assert_budget_for_active_mode()
        call_cfg = self._build_active_call_config()

        with self._sidecar_request_scope(call_cfg):
            response = self._provider.chat_with_tools(
                call_cfg,
                messages=messages,
                tools=tools,
                tool_choice="auto",
                max_tokens=max_tokens,
                stream=stream,
                on_text_chunk=on_text_chunk,
                cancel_check=cancel_check,
            )

        usage = response.usage
        # Si un proveedor en streaming no envio bloque `usage`, estimamos conservadoramente (>0)
        prompt_t = usage.prompt_tokens
        comp_t = usage.completion_tokens
        total_t = usage.total_tokens
        if total_t == 0 and (response.content or response.tool_calls):
            est_prompt = max(1, sum(len(str(m.get("content") or "")) for m in messages) // 4)
            est_comp = max(
                1,
                (len(response.content) + sum(len(tc.arguments_json) for tc in response.tool_calls))
                // 4,
            )
            prompt_t = est_prompt
            comp_t = est_comp
            total_t = est_prompt + est_comp

        self._record_usage_and_touch(
            call_cfg,
            "assisgo_chat_turn",
            prompt_t,
            comp_t,
            total_t,
        )
        return response, call_cfg.provider_id, call_cfg.model
