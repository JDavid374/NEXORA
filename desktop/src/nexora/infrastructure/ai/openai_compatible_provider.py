"""Adaptador unico HTTP OpenAI-compatible sobre httpx para Local Sidecar y Cloud IA.

Cumple estricto principio Zero-Leak:
- Nunca inserta API keys en query params (?key=).
- Exige HTTPS para cualquier URL remota (solo permite HTTP en loopback local 127.0.0.1/localhost).
- Redacta secretos en cualquier mensaje de error antes de propagarlo.
- Verificacion 0-token: GET /key en OpenRouter (con X-OpenRouter-Title: NEXORA) y GET /models en
  Gemini (/v1beta/openai), OpenAI, Groq, Custom y Local Sidecar.
"""

from __future__ import annotations

import json
import logging
import re
from collections.abc import Callable
from typing import Any, TypeVar
from urllib.parse import urlparse

import httpx
from pydantic import BaseModel, ValidationError

from nexora.application.ports.ai_provider_port import (
    AIChatCompletionResponse,
    AIProviderCallConfig,
    AITokenAccounting,
    AIToolCall,
)
from nexora.domain.entities.intelligence import AIConnectionTestResult
from nexora.domain.enums.domain_enums import AIMode
from nexora.domain.exceptions.errors import NexoraError as DomainError
from nexora.infrastructure.logging.logger_config import redact_secrets

logger = logging.getLogger("nexora.ai.provider")

TModel = TypeVar("TModel", bound=BaseModel)

_JSON_BLOCK_RE = re.compile(r"```(?:json)?\s*(\{.*?\})\s*```", re.DOTALL | re.IGNORECASE)


class AIProviderError(DomainError):
    """Error controlado del proveedor de IA con redaccion segura de secretos y metadatos HTTP."""

    def __init__(
        self,
        message: str,
        *,
        code: str = "AI_PROVIDER_ERROR",
        status_code: int | None = None,
        error_kind: str = "error",
        retry_after_seconds: int | None = None,
    ) -> None:
        super().__init__(message, code=code)
        self.status_code = status_code
        self.error_kind = error_kind
        self.retry_after_seconds = retry_after_seconds


def _extract_error_fields(body_text: str) -> tuple[str, str, str]:
    """Extrae (message, code, err_type) redactados desde el cuerpo JSON de error del proveedor."""
    raw = (body_text or "").strip()
    if not raw:
        return "", "", ""
    try:
        parsed = json.loads(raw)
    except Exception:
        return redact_secrets(raw[:200]), "", ""
    if not isinstance(parsed, dict):
        return "", "", ""
    err_obj = parsed.get("error")
    if isinstance(err_obj, dict):
        msg = str(err_obj.get("message") or "").strip()
        err_code = str(err_obj.get("code") or err_obj.get("status") or "").strip()
        err_type = str(err_obj.get("type") or "").strip()
        return redact_secrets(msg[:240]), err_code.lower(), err_type.lower()
    if isinstance(err_obj, str):
        return redact_secrets(err_obj.strip()[:240]), "", ""
    return "", "", ""


def _parse_retry_after_seconds(
    headers: httpx.Headers | dict[str, str] | None,
    body_text: str = "",
) -> int | None:
    if headers is not None:
        raw_ra = headers.get("retry-after") or headers.get("Retry-After")
        if raw_ra:
            try:
                val = int(float(str(raw_ra).strip()))
                if val > 0:
                    return val
            except ValueError:
                pass
    m = re.search(r'"retryDelay"\s*:\s*"(\d+(?:\.\d+)?)s"', body_text or "")
    if m:
        try:
            return max(1, int(float(m.group(1))))
        except ValueError:
            pass
    return None


def _build_provider_http_error(
    status_code: int,
    body_text: str = "",
    headers: httpx.Headers | dict[str, str] | None = None,
) -> AIProviderError:
    """Traduce todos los codigos HTTP documentados por OpenAI/Gemini/Groq/OpenRouter/llama-server."""
    detail, err_code, err_type = _extract_error_fields(body_text)
    low = f"{detail} {err_code} {err_type}".lower()
    suffix = f" ({detail})" if detail else ""

    if status_code == 400:
        if any(
            tok in low
            for tok in (
                "context_length_exceeded",
                "exceeds the available context size",
                "maximum context length",
                "too many tokens",
                "max_tokens_exceeded",
                "string_too_long",
            )
        ):
            return AIProviderError(
                "La conversación o adjunto superó el límite de contexto del modelo. "
                "Inicia un nuevo chat o acorta el mensaje.",
                code="AI_CONTEXT_EXCEEDED",
                status_code=400,
                error_kind="warning",
            )
        return AIProviderError(
            f"La solicitud fue rechazada por el proveedor de IA (HTTP 400){suffix}.",
            code="AI_BAD_REQUEST",
            status_code=400,
            error_kind="error",
        )

    if status_code == 401:
        return AIProviderError(
            "API Key inválida, revocada o vencida (HTTP 401). "
            "Revísala en Configuración → Inteligencia Artificial.",
            code="AI_UNAUTHORIZED",
            status_code=401,
            error_kind="error",
        )

    if status_code == 402:
        return AIProviderError(
            "Saldo agotado o límite de gasto alcanzado en tu cuenta del proveedor (HTTP 402). "
            "Recarga saldo o cambia a un modelo gratuito.",
            code="AI_PAYMENT_REQUIRED",
            status_code=402,
            error_kind="warning",
        )

    if status_code == 403:
        return AIProviderError(
            f"Acceso bloqueado por permisos, región o filtro de seguridad del proveedor (HTTP 403){suffix}.",
            code="AI_FORBIDDEN",
            status_code=403,
            error_kind="error",
        )

    if status_code == 404:
        return AIProviderError(
            "El modelo o endpoint seleccionado no existe o ya no está disponible (HTTP 404). "
            "Elige otro modelo en Configuración → Inteligencia Artificial.",
            code="AI_MODEL_NOT_FOUND",
            status_code=404,
            error_kind="error",
        )

    if status_code in (408, 504):
        return AIProviderError(
            f"El proveedor de IA tardó demasiado en responder (HTTP {status_code}). "
            "Intenta nuevamente o acorta la consulta.",
            code="AI_TIMEOUT",
            status_code=status_code,
            error_kind="warning",
        )

    if status_code == 413:
        return AIProviderError(
            "El mensaje o archivo adjunto supera el tamaño máximo permitido por el proveedor (HTTP 413). "
            "Inicia un nuevo chat o reduce el adjunto.",
            code="AI_PAYLOAD_TOO_LARGE",
            status_code=413,
            error_kind="warning",
        )

    if status_code == 422:
        return AIProviderError(
            f"El modelo seleccionado no soporta alguno de los parámetros enviados (HTTP 422){suffix}.",
            code="AI_UNPROCESSABLE_ENTITY",
            status_code=422,
            error_kind="error",
        )

    if status_code == 429:
        retry_after = _parse_retry_after_seconds(headers, body_text)
        if any(
            tok in low
            for tok in (
                "credit_balance_exhausted",
                "insufficient_quota",
                "billing",
                "daily",
                "per day",
                "rpd",
                "tpd",
            )
        ):
            return AIProviderError(
                "Cuota diaria o saldo del proveedor agotado (HTTP 429). "
                "Espera al reinicio de cuota, cambia de modelo o revisa tu cuenta.",
                code="AI_QUOTA_EXHAUSTED",
                status_code=429,
                error_kind="warning",
                retry_after_seconds=retry_after,
            )
        wait_hint = f" Intenta de nuevo en ~{retry_after} s." if retry_after else " Intenta de nuevo en unos momentos."
        return AIProviderError(
            f"Límite temporal de solicitudes/tokens alcanzado en el proveedor (HTTP 429).{wait_hint}",
            code="AI_RATE_LIMITED",
            status_code=429,
            error_kind="warning",
            retry_after_seconds=retry_after,
        )

    if status_code in (500, 502, 503):
        return AIProviderError(
            f"El servicio del proveedor de IA está saturado o con fallos temporales (HTTP {status_code}). "
            "Intenta nuevamente en unos segundos.",
            code="AI_SERVER_UNAVAILABLE",
            status_code=status_code,
            error_kind="error",
        )

    return AIProviderError(
        f"El proveedor de IA respondió con error HTTP {status_code}{suffix}.",
        code="AI_HTTP_ERROR",
        status_code=status_code,
        error_kind="error",
    )


def _validate_endpoint_url(base_url: str, mode: AIMode) -> str:
    cleaned = base_url.strip().rstrip("/")
    if not cleaned:
        raise AIProviderError("La URL base del proveedor de IA esta vacia.")
    if "?" in cleaned:
        raise AIProviderError(
            "La URL base no puede incluir parametros de consulta (?key=). "
            "Las credenciales se envian exclusivamente en cabecera Authorization."
        )
    parsed = urlparse(cleaned)
    if parsed.username is not None or parsed.password is not None or "@" in (parsed.netloc or ""):
        raise AIProviderError(
            "La URL base del proveedor de IA no puede contener credenciales incrustadas."
        )
    host = (parsed.hostname or "").lower()
    is_loopback = host in {"127.0.0.1", "localhost", "::1"}
    if mode == AIMode.LOCAL_SIDECAR:
        if parsed.scheme not in {"http", "https"} or not is_loopback:
            raise AIProviderError(
                "El sidecar local solo puede conectarse a 127.0.0.1 o localhost."
            )
    else:
        if parsed.scheme != "https":
            raise AIProviderError(
                "Los proveedores de IA en la nube requieren una URL segura con HTTPS."
            )
    return cleaned


def _build_headers(config: AIProviderCallConfig) -> dict[str, str]:
    headers: dict[str, str] = {
        "Accept": "application/json",
        "Content-Type": "application/json",
    }
    if config.api_key.strip():
        headers["Authorization"] = f"Bearer {config.api_key.strip()}"
    for key, value in config.extra_headers:
        headers[key] = value
    return headers


def _extract_json_object(raw_content: str) -> dict[str, Any]:
    text = raw_content.strip()
    if not text:
        raise ValueError("Respuesta vacia del modelo.")
    try:
        parsed = json.loads(text)
        if isinstance(parsed, dict):
            return parsed
    except json.JSONDecodeError:
        pass

    match = _JSON_BLOCK_RE.search(text)
    if match:
        parsed = json.loads(match.group(1))
        if isinstance(parsed, dict):
            return parsed

    start = text.find("{")
    end = text.rfind("}")
    if start != -1 and end > start:
        parsed = json.loads(text[start : end + 1])
        if isinstance(parsed, dict):
            return parsed

    raise ValueError("No se encontro un objeto JSON valido en la respuesta del modelo.")


def _extract_usage(payload: dict[str, Any]) -> AITokenAccounting:
    usage = payload.get("usage")
    if not isinstance(usage, dict):
        return AITokenAccounting()
    prompt_tokens = int(usage.get("prompt_tokens") or 0)
    completion_tokens = int(usage.get("completion_tokens") or 0)
    total_tokens = int(usage.get("total_tokens") or (prompt_tokens + completion_tokens))
    return AITokenAccounting(
        prompt_tokens=max(0, prompt_tokens),
        completion_tokens=max(0, completion_tokens),
        total_tokens=max(0, total_tokens),
    )


class OpenAICompatibleAIProvider:
    """Adaptador HTTP unico compatible con OpenAI Chat Completions y verificacion 0-token."""

    def __init__(self, transport: httpx.BaseTransport | None = None) -> None:
        self._transport = transport

    def _create_client(self, timeout_seconds: float) -> httpx.Client:
        kwargs: dict[str, Any] = {
            "timeout": httpx.Timeout(timeout_seconds, connect=min(10.0, timeout_seconds)),
            "follow_redirects": False,
        }
        if self._transport is not None:
            kwargs["transport"] = self._transport
        return httpx.Client(**kwargs)

    def test_connection(self, config: AIProviderCallConfig) -> AIConnectionTestResult:
        """Verifica la conexion y credenciales con consumo 0 tokens (GET /key o GET /models)."""
        try:
            base_url = _validate_endpoint_url(config.base_url, config.mode)
        except AIProviderError as exc:
            return AIConnectionTestResult(
                ok=False,
                mode=config.mode,
                provider=config.provider_id,
                endpoint_checked=redact_secrets(config.base_url),
                status_code=None,
                message=redact_secrets(str(exc)),
            )

        if config.mode == AIMode.CLOUD and not config.api_key.strip():
            return AIConnectionTestResult(
                ok=False,
                mode=config.mode,
                provider=config.provider_id,
                endpoint_checked=base_url,
                status_code=None,
                message="Debes ingresar una API Key valida antes de probar la conexion.",
            )

        verify_path = config.verify_path if config.verify_path.startswith("/") else f"/{config.verify_path}"
        url = f"{base_url}{verify_path}"
        headers = _build_headers(config)

        try:
            with self._create_client(min(15.0, config.timeout_seconds)) as client:
                response = client.get(url, headers=headers)
        except httpx.TimeoutException:
            return AIConnectionTestResult(
                ok=False,
                mode=config.mode,
                provider=config.provider_id,
                endpoint_checked=url,
                status_code=None,
                message="Tiempo de espera agotado al conectar con el proveedor de IA.",
            )
        except httpx.ConnectError:
            return AIConnectionTestResult(
                ok=False,
                mode=config.mode,
                provider=config.provider_id,
                endpoint_checked=url,
                status_code=None,
                message="No hay conexión con el proveedor de IA. Verifica tu internet o la URL configurada.",
            )
        except httpx.HTTPError as exc:
            safe_err = redact_secrets(str(exc))
            return AIConnectionTestResult(
                ok=False,
                mode=config.mode,
                provider=config.provider_id,
                endpoint_checked=url,
                status_code=None,
                message=f"No se pudo conectar con el proveedor de IA: {safe_err}",
            )

        status_code = response.status_code
        if status_code >= 400:
            err = _build_provider_http_error(status_code, response.text, response.headers)
            return AIConnectionTestResult(
                ok=False,
                mode=config.mode,
                provider=config.provider_id,
                endpoint_checked=url,
                status_code=status_code,
                message=str(err),
            )

        models_detected: list[str] = []
        try:
            body = response.json()
            if isinstance(body, dict):
                data = body.get("data")
                if isinstance(data, list):
                    for item in data[:25]:
                        if isinstance(item, dict) and isinstance(item.get("id"), str):
                            models_detected.append(item["id"])
        except Exception:
            pass

        label_suffix = (
            f" ({len(models_detected)} modelos visibles)" if models_detected else " (credencial verificada)"
        )
        return AIConnectionTestResult(
            ok=True,
            mode=config.mode,
            provider=config.provider_id,
            endpoint_checked=url,
            status_code=status_code,
            message=f"Conexion verificada correctamente con 0 tokens consumidos{label_suffix}.",
            models_detected=tuple(models_detected),
            tokens_consumed=0,
        )

    def chat_structured(
        self,
        config: AIProviderCallConfig,
        *,
        system_prompt: str,
        user_prompt: str,
        response_schema: type[TModel],
        max_tokens: int = 900,
    ) -> tuple[TModel, AITokenAccounting]:
        """Ejecuta /chat/completions y valida estrictamente la respuesta JSON contra Pydantic."""
        base_url = _validate_endpoint_url(config.base_url, config.mode)
        if config.mode == AIMode.CLOUD and not config.api_key.strip():
            raise AIProviderError("No hay API Key configurada para el proveedor Cloud.")

        url = f"{base_url}/chat/completions"
        headers = _build_headers(config)
        schema_dict = response_schema.model_json_schema()
        schema_json = json.dumps(schema_dict, ensure_ascii=False)
        enriched_system = (
            f"{system_prompt.strip()}\n\n"
            "Responde EXCLUSIVAMENTE con un objeto JSON valido sin texto adicional ni markdown, "
            f"cumpliendo exactamente este esquema JSON:\n{schema_json}"
        )
        # En llama-server local, json_schema activa la gramatica GBNF nativa para garantizar
        # JSON estructuralmente valido incluso en modelos cuantizados pequenos (0.5B/1.5B).
        initial_response_format: dict[str, Any] = (
            {
                "type": "json_schema",
                "json_schema": {
                    "name": response_schema.__name__,
                    "strict": True,
                    "schema": schema_dict,
                },
            }
            if config.mode == AIMode.LOCAL_SIDECAR
            else {"type": "json_object"}
        )
        body: dict[str, Any] = {
            "model": config.model,
            "temperature": float(config.temperature),
            "max_tokens": int(max_tokens),
            "messages": [
                {"role": "system", "content": enriched_system},
                {"role": "user", "content": user_prompt},
            ],
            "response_format": initial_response_format,
        }

        try:
            with self._create_client(config.timeout_seconds) as client:
                response = client.post(url, headers=headers, json=body)
                if response.status_code == 400 and initial_response_format.get("type") == "json_schema":
                    body["response_format"] = {"type": "json_object"}
                    response = client.post(url, headers=headers, json=body)
                # Algunos endpoints compatibles no aceptan response_format; reintentamos sin el campo.
                if response.status_code == 400 and "response_format" in response.text.lower():
                    body.pop("response_format", None)
                    response = client.post(url, headers=headers, json=body)
        except httpx.TimeoutException as exc:
            raise AIProviderError(
                "Tiempo de espera agotado al consultar el motor de IA.",
                code="AI_TIMEOUT",
                error_kind="warning",
            ) from exc
        except httpx.ConnectError as exc:
            raise AIProviderError(
                "Sin conexión a internet o no se pudo contactar al proveedor de IA. "
                "Las funciones deterministas y la IA Local siguen disponibles.",
                code="AI_NO_NETWORK",
                error_kind="warning",
            ) from exc
        except httpx.HTTPError as exc:
            raise AIProviderError(
                f"Error de red al consultar IA: {redact_secrets(str(exc))}",
                code="AI_NETWORK_ERROR",
                error_kind="warning",
            ) from exc

        if response.status_code >= 400:
            raise _build_provider_http_error(
                response.status_code, response.text, response.headers
            )

        try:
            payload = response.json()
            if isinstance(payload, dict) and payload.get("error"):
                self._raise_embedded_error(payload)
            choices = payload.get("choices") or []
            if not choices:
                raise AIProviderError("El proveedor de IA devolvio una respuesta sin opciones.")
            content = str(choices[0].get("message", {}).get("content", ""))
            usage = _extract_usage(payload)
            raw_obj = _extract_json_object(content)
            validated = response_schema.model_validate(raw_obj)
            return validated, usage
        except (ValueError, ValidationError, KeyError, TypeError) as exc:
            logger.warning("Salida IA invalida para %s: %s", response_schema.__name__, redact_secrets(str(exc)))
            raise AIProviderError(
                "La respuesta del modelo IA no cumplio el formato estructurado esperado."
            ) from exc

    def chat_text(
        self,
        config: AIProviderCallConfig,
        *,
        system_prompt: str,
        user_prompt: str,
        max_tokens: int = 500,
    ) -> tuple[str, AITokenAccounting]:
        """Ejecuta /chat/completions devolviendo texto conciso validado."""
        base_url = _validate_endpoint_url(config.base_url, config.mode)
        if config.mode == AIMode.CLOUD and not config.api_key.strip():
            raise AIProviderError("No hay API Key configurada para el proveedor Cloud.")

        url = f"{base_url}/chat/completions"
        headers = _build_headers(config)
        body: dict[str, Any] = {
            "model": config.model,
            "temperature": float(config.temperature),
            "max_tokens": int(max_tokens),
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        }
        try:
            with self._create_client(config.timeout_seconds) as client:
                response = client.post(url, headers=headers, json=body)
        except httpx.TimeoutException as exc:
            raise AIProviderError(
                "Tiempo de espera agotado al consultar el motor de IA.",
                code="AI_TIMEOUT",
                error_kind="warning",
            ) from exc
        except httpx.ConnectError as exc:
            raise AIProviderError(
                "Sin conexión a internet o no se pudo contactar al proveedor de IA.",
                code="AI_NO_NETWORK",
                error_kind="warning",
            ) from exc
        except httpx.HTTPError as exc:
            raise AIProviderError(
                f"Error de red al consultar IA: {redact_secrets(str(exc))}",
                code="AI_NETWORK_ERROR",
                error_kind="warning",
            ) from exc

        if response.status_code >= 400:
            raise _build_provider_http_error(
                response.status_code, response.text, response.headers
            )
        payload = response.json()
        if isinstance(payload, dict) and payload.get("error"):
            self._raise_embedded_error(payload)
        choices = payload.get("choices") or []
        if not choices:
            raise AIProviderError("El proveedor de IA devolvio una respuesta vacia.")
        content = str(choices[0].get("message", {}).get("content", "")).strip()
        return content, _extract_usage(payload)

    @staticmethod
    def _raise_embedded_error(payload: dict[str, Any]) -> None:
        """Detecta errores embebidos en HTTP 200 OK (ej. fallos upstream de OpenRouter)."""
        err = payload.get("error")
        if not err:
            return
        code_num = 502
        if isinstance(err, dict):
            raw_code = err.get("code")
            if isinstance(raw_code, int) and raw_code >= 400:
                code_num = raw_code
        raise _build_provider_http_error(
            code_num,
            json.dumps({"error": err}, ensure_ascii=False),
        )

    @classmethod
    def _parse_non_stream_tool_response(cls, payload: dict[str, Any]) -> AIChatCompletionResponse:
        if isinstance(payload, dict) and payload.get("error"):
            cls._raise_embedded_error(payload)
        choices = payload.get("choices") or []
        if not choices:
            raise AIProviderError("El proveedor de IA devolvio una respuesta vacia.")
        first: dict[str, Any] = choices[0] if isinstance(choices[0], dict) else {}
        raw_msg = first.get("message")
        message: dict[str, Any] = raw_msg if isinstance(raw_msg, dict) else {}
        content = str(message.get("content") or "")
        finish_reason = str(first.get("finish_reason") or "stop")
        raw_tcs = message.get("tool_calls") or []
        parsed_tcs: list[AIToolCall] = []
        if isinstance(raw_tcs, list):
            for idx, item in enumerate(raw_tcs):
                if not isinstance(item, dict):
                    continue
                raw_fn = item.get("function")
                fn: dict[str, Any] = raw_fn if isinstance(raw_fn, dict) else {}
                name = str(fn.get("name") or "").strip()
                if not name:
                    continue
                raw_args = fn.get("arguments", "{}")
                args_str = (
                    raw_args
                    if isinstance(raw_args, str)
                    else json.dumps(raw_args, ensure_ascii=False)
                )
                tc_id = str(item.get("id") or f"call_{idx + 1}")
                parsed_tcs.append(AIToolCall(id=tc_id, name=name, arguments_json=args_str))
        return AIChatCompletionResponse(
            content=content,
            tool_calls=tuple(parsed_tcs),
            finish_reason=finish_reason,
            usage=_extract_usage(payload),
        )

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
    ) -> AIChatCompletionResponse:
        """Ejecuta /chat/completions con tool-calling y streaming SSE (Local --jinja o Cloud)."""
        base_url = _validate_endpoint_url(config.base_url, config.mode)
        if config.mode == AIMode.CLOUD and not config.api_key.strip():
            raise AIProviderError("No hay API Key configurada para el proveedor Cloud.")

        url = f"{base_url}/chat/completions"
        headers = _build_headers(config)
        body: dict[str, Any] = {
            "model": config.model,
            "temperature": float(config.temperature),
            "max_tokens": int(max_tokens),
            "messages": messages,
            "stream": bool(stream),
        }
        if tools:
            body["tools"] = tools
            body["tool_choice"] = tool_choice
        if stream:
            body["stream_options"] = {"include_usage": True}

        if not stream:
            return self._post_chat_with_tools_sync(url, headers, body, config.timeout_seconds)

        # Streaming SSE con degradacion automatica si el servidor rechaza stream_options o responde JSON directo
        try:
            with self._create_client(config.timeout_seconds) as client:
                with client.stream("POST", url, headers=headers, json=body) as response:
                    if response.status_code == 400 and "stream_options" in body:
                        body.pop("stream_options", None)
                    else:
                        return self._consume_stream_or_json(
                            response,
                            on_text_chunk=on_text_chunk,
                            cancel_check=cancel_check,
                        )
                with client.stream("POST", url, headers=headers, json=body) as retry_resp:
                    return self._consume_stream_or_json(
                        retry_resp,
                        on_text_chunk=on_text_chunk,
                        cancel_check=cancel_check,
                    )
        except AIProviderError:
            raise
        except httpx.TimeoutException as exc:
            raise AIProviderError(
                "Tiempo de espera agotado durante la respuesta de AssisGo.",
                code="AI_TIMEOUT",
                error_kind="warning",
            ) from exc
        except httpx.ConnectError as exc:
            raise AIProviderError(
                "Sin conexión a internet o no se pudo contactar al proveedor de IA. "
                "Las funciones deterministas y la IA Local siguen disponibles.",
                code="AI_NO_NETWORK",
                error_kind="warning",
            ) from exc
        except httpx.HTTPError as exc:
            raise AIProviderError(
                f"Error de red al consultar IA: {redact_secrets(str(exc))}",
                code="AI_NETWORK_ERROR",
                error_kind="warning",
            ) from exc

    def _post_chat_with_tools_sync(
        self,
        url: str,
        headers: dict[str, str],
        body: dict[str, Any],
        timeout_seconds: float,
    ) -> AIChatCompletionResponse:
        try:
            with self._create_client(timeout_seconds) as client:
                response = client.post(url, headers=headers, json=body)
        except httpx.TimeoutException as exc:
            raise AIProviderError(
                "Tiempo de espera agotado al consultar el motor de IA.",
                code="AI_TIMEOUT",
                error_kind="warning",
            ) from exc
        except httpx.ConnectError as exc:
            raise AIProviderError(
                "Sin conexión a internet o no se pudo contactar al proveedor de IA.",
                code="AI_NO_NETWORK",
                error_kind="warning",
            ) from exc
        except httpx.HTTPError as exc:
            raise AIProviderError(
                f"Error de red al consultar IA: {redact_secrets(str(exc))}",
                code="AI_NETWORK_ERROR",
                error_kind="warning",
            ) from exc

        self._raise_for_http_error(response.status_code, response.text, response.headers)
        try:
            payload = response.json()
        except Exception as exc:
            raise AIProviderError("Respuesta JSON invalida del proveedor de IA.") from exc
        return self._parse_non_stream_tool_response(payload)

    @staticmethod
    def _raise_for_http_error(
        status_code: int,
        body_text: str = "",
        headers: httpx.Headers | dict[str, str] | None = None,
    ) -> None:
        if status_code >= 400:
            raise _build_provider_http_error(status_code, body_text, headers)

    def _consume_stream_or_json(
        self,
        response: httpx.Response,
        *,
        on_text_chunk: Callable[[str], None] | None,
        cancel_check: Callable[[], bool] | None,
    ) -> AIChatCompletionResponse:
        if response.status_code >= 400:
            err_body = response.read().decode("utf-8", errors="replace")
            self._raise_for_http_error(response.status_code, err_body, response.headers)
        ctype = (response.headers.get("content-type") or "").lower()
        if "application/json" in ctype and "event-stream" not in ctype:
            raw = response.read()
            payload = json.loads(raw.decode("utf-8", errors="replace"))
            parsed = self._parse_non_stream_tool_response(payload)
            if parsed.content and on_text_chunk is not None:
                on_text_chunk(parsed.content)
            return parsed

        content_parts: list[str] = []
        tc_acc: dict[int, dict[str, str]] = {}
        finish_reason = "stop"
        usage = AITokenAccounting()
        cancelled = False

        for raw_line in response.iter_lines():
            if cancel_check is not None and cancel_check():
                cancelled = True
                break
            line = raw_line.strip()
            if not line or line.startswith(":"):
                continue
            if not line.startswith("data:"):
                continue
            data_str = line[5:].strip()
            if data_str == "[DONE]":
                break
            try:
                chunk = json.loads(data_str)
            except json.JSONDecodeError:
                continue
            if not isinstance(chunk, dict):
                continue

            if chunk.get("error"):
                self._raise_embedded_error(chunk)

            if isinstance(chunk.get("usage"), dict):
                usage = _extract_usage(chunk)

            choices = chunk.get("choices") or []
            if not choices or not isinstance(choices[0], dict):
                continue
            choice0 = choices[0]
            if choice0.get("finish_reason"):
                finish_reason = str(choice0["finish_reason"])
            delta = choice0.get("delta")
            if not isinstance(delta, dict):
                continue

            delta_content = delta.get("content")
            if isinstance(delta_content, str) and delta_content:
                content_parts.append(delta_content)
                if on_text_chunk is not None:
                    on_text_chunk(delta_content)

            delta_tcs = delta.get("tool_calls")
            if isinstance(delta_tcs, list):
                for item in delta_tcs:
                    if not isinstance(item, dict):
                        continue
                    idx = int(item.get("index", len(tc_acc)))
                    entry = tc_acc.setdefault(
                        idx,
                        {"id": f"call_{idx + 1}", "name": "", "arguments": ""},
                    )
                    if item.get("id"):
                        entry["id"] = str(item["id"])
                    fn = item.get("function")
                    if isinstance(fn, dict):
                        if fn.get("name"):
                            entry["name"] += str(fn["name"])
                        if fn.get("arguments"):
                            entry["arguments"] += str(fn["arguments"])

        tool_calls = tuple(
            AIToolCall(
                id=entry["id"],
                name=entry["name"].strip(),
                arguments_json=entry["arguments"] or "{}",
            )
            for _, entry in sorted(tc_acc.items())
            if entry["name"].strip()
        )
        return AIChatCompletionResponse(
            content="".join(content_parts),
            tool_calls=tool_calls,
            finish_reason="cancelled" if cancelled else finish_reason,
            usage=usage,
            cancelled=cancelled,
        )
