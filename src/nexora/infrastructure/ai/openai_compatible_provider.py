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
    """Error controlado del proveedor de IA con redaccion segura de secretos."""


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
        if status_code in (401, 403):
            return AIConnectionTestResult(
                ok=False,
                mode=config.mode,
                provider=config.provider_id,
                endpoint_checked=url,
                status_code=status_code,
                message=(
                    f"Credenciales rechazadas por el proveedor (HTTP {status_code}). "
                    "Verifica tu API Key e intentalo de nuevo."
                ),
            )
        if status_code >= 400:
            return AIConnectionTestResult(
                ok=False,
                mode=config.mode,
                provider=config.provider_id,
                endpoint_checked=url,
                status_code=status_code,
                message=f"El proveedor respondio con error HTTP {status_code} al verificar la conexion.",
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
            raise AIProviderError("Tiempo de espera agotado al consultar el motor de IA.") from exc
        except httpx.HTTPError as exc:
            raise AIProviderError(
                f"Error de red al consultar IA: {redact_secrets(str(exc))}"
            ) from exc

        if response.status_code in (401, 403):
            raise AIProviderError(
                f"Autorizacion rechazada por el proveedor de IA (HTTP {response.status_code})."
            )
        if response.status_code == 429:
            raise AIProviderError(
                "El proveedor de IA indico limite de tasa (HTTP 429). Intenta de nuevo en unos momentos."
            )
        if response.status_code >= 400:
            raise AIProviderError(
                f"El proveedor de IA respondio con error HTTP {response.status_code}."
            )

        try:
            payload = response.json()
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
            raise AIProviderError("Tiempo de espera agotado al consultar el motor de IA.") from exc
        except httpx.HTTPError as exc:
            raise AIProviderError(
                f"Error de red al consultar IA: {redact_secrets(str(exc))}"
            ) from exc

        if response.status_code >= 400:
            raise AIProviderError(
                f"El proveedor de IA respondio con error HTTP {response.status_code}."
            )
        payload = response.json()
        choices = payload.get("choices") or []
        if not choices:
            raise AIProviderError("El proveedor de IA devolvio una respuesta vacia.")
        content = str(choices[0].get("message", {}).get("content", "")).strip()
        return content, _extract_usage(payload)

    @staticmethod
    def _parse_non_stream_tool_response(payload: dict[str, Any]) -> AIChatCompletionResponse:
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
            raise AIProviderError("Tiempo de espera agotado durante la respuesta de AssisGo.") from exc
        except httpx.HTTPError as exc:
            raise AIProviderError(
                f"Error de red al consultar IA: {redact_secrets(str(exc))}"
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
            raise AIProviderError("Tiempo de espera agotado al consultar el motor de IA.") from exc
        except httpx.HTTPError as exc:
            raise AIProviderError(
                f"Error de red al consultar IA: {redact_secrets(str(exc))}"
            ) from exc

        self._raise_for_http_error(response.status_code)
        try:
            payload = response.json()
        except Exception as exc:
            raise AIProviderError("Respuesta JSON invalida del proveedor de IA.") from exc
        return self._parse_non_stream_tool_response(payload)

    @staticmethod
    def _raise_for_http_error(status_code: int) -> None:
        if status_code in (401, 403):
            raise AIProviderError(
                f"Autorizacion rechazada por el proveedor de IA (HTTP {status_code})."
            )
        if status_code == 429:
            raise AIProviderError(
                "El proveedor de IA indico limite de tasa (HTTP 429). Intenta de nuevo en unos momentos."
            )
        if status_code >= 400:
            raise AIProviderError(
                f"El proveedor de IA respondio con error HTTP {status_code}."
            )

    def _consume_stream_or_json(
        self,
        response: httpx.Response,
        *,
        on_text_chunk: Callable[[str], None] | None,
        cancel_check: Callable[[], bool] | None,
    ) -> AIChatCompletionResponse:
        self._raise_for_http_error(response.status_code)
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
