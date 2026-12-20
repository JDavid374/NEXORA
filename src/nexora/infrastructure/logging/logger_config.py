"""Configuracion de logs rotativos con redaccion integral de secretos en mensajes, args y excepciones."""

from __future__ import annotations

import contextlib
import logging
import re
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any

_SECRET_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    # Cabeceras HTTP Authorization (Bearer / Basic / Token)
    (re.compile(r"((?:Bearer|Basic|Token)\s+)[A-Za-z0-9._\-~+/=]+", re.IGNORECASE), r"\1[REDACTED]"),
    # Credenciales embebidas en URLs (https://user:pass@host)
    (re.compile(r"(https?://[^/\s:@]+:)([^/\s@]+)(@)", re.IGNORECASE), r"\1[REDACTED]\3"),
    # Claves OpenAI / OpenRouter / Anthropic / Groq
    (re.compile(r"\b(sk-(?:proj-|or-v1-|ant-)?[A-Za-z0-9_\-]{12,})\b"), "[REDACTED_API_KEY]"),
    (re.compile(r"\b(gsk_[A-Za-z0-9_\-]{12,})\b"), "[REDACTED_API_KEY]"),
    # Claves API de Google, tokens OAuth y enlaces secretos iCal (.ics privados)
    (re.compile(r"\b(AIza[0-9A-Za-z_\-]{20,})\b"), "[REDACTED_GOOGLE_KEY]"),
    (re.compile(r"\b(ya29\.[0-9A-Za-z_\-\.]{16,})\b"), "[REDACTED_OAUTH_TOKEN]"),
    (re.compile(r"\b(1//[0-9A-Za-z_\-]{16,})\b"), "[REDACTED_REFRESH_TOKEN]"),
    (re.compile(r"(private-)[0-9A-Fa-f]{12,}", re.IGNORECASE), r"\1[REDACTED_ICAL]"),
    (re.compile(r"(/owa/calendar/)[^/\s]+(/[^/\s]+)?", re.IGNORECASE), r"\1[REDACTED_ICAL]"),
    (re.compile(r"(/published/\d+/)[^/\s?#]+", re.IGNORECASE), r"\1[REDACTED_ICAL]"),
    # Credenciales incrustadas en URLs (https://usuario:clave@host/...)
    (re.compile(r"(https?://|webcals?://)([^/\s:@]+:[^/\s@]+@)", re.IGNORECASE), r"\1[REDACTED_CREDS]@"),
    # Parametros query string (?key=..., &access_token=...)
    (
        re.compile(
            r"([?&](?:key|api_key|apikey|token|access_token|refresh_token|client_secret)=)([^&\s'\"]+)",
            re.IGNORECASE,
        ),
        r"\1[REDACTED]",
    ),
    # Pares clave/valor en JSON, cabeceras, diccionarios Python o trazas
    (
        re.compile(
            r'(["\']?(?:api[_-]?key|x-api-key|access_token|refresh_token|id_token|'
            r'client_secret|password|passwd|secret|authorization)["\']?\s*[:=]\s*["\']?)'
            r'([^"\'\s,}\)\]]+)',
            re.IGNORECASE,
        ),
        r"\1[REDACTED]",
    ),
)


def redact_secrets(text: str) -> str:
    """Enmascara tokens, claves API y credenciales antes de escribir cualquier traza."""
    sanitized = text
    for pattern, replacement in _SECRET_PATTERNS:
        sanitized = pattern.sub(replacement, sanitized)
    return sanitized


def _redact_value(value: Any) -> Any:
    """Aplica redaccion recursiva sobre cadenas, contenedores y excepciones."""
    if isinstance(value, str):
        return redact_secrets(value)
    if isinstance(value, BaseException):
        return redact_secrets(str(value))
    if isinstance(value, dict):
        return {k: _redact_value(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_redact_value(item) for item in value]
    if isinstance(value, tuple):
        return tuple(_redact_value(item) for item in value)
    return value


class SecretRedactingFilter(logging.Filter):
    """Filtro de logging que sanea mensajes formateados, argumentos y texto de excepciones."""

    def filter(self, record: logging.LogRecord) -> bool:
        if record.args:
            try:
                formatted_msg = record.getMessage()
            except Exception:
                record.msg = _redact_value(record.msg)
                record.args = _redact_value(record.args)
            else:
                record.msg = redact_secrets(formatted_msg)
                record.args = None
        elif isinstance(record.msg, str):
            record.msg = redact_secrets(record.msg)
        elif record.msg is not None:
            record.msg = _redact_value(record.msg)

        if isinstance(record.exc_text, str):
            record.exc_text = redact_secrets(record.exc_text)

        if isinstance(record.stack_info, str):
            record.stack_info = redact_secrets(record.stack_info)

        return True


class RedactingFormatter(logging.Formatter):
    """Formateador que garantiza redaccion tambien sobre tracebacks y excepciones completas."""

    def formatException(self, ei: Any) -> str:
        return redact_secrets(super().formatException(ei))

    def format(self, record: logging.LogRecord) -> str:
        return redact_secrets(super().format(record))


def close_logging_handlers() -> None:
    """Vacia, cierra y remueve los handlers de logging activos de NEXORA."""
    root = logging.getLogger("nexora")
    for handler in list(root.handlers):
        with contextlib.suppress(Exception):
            handler.flush()
        with contextlib.suppress(Exception):
            handler.close()
        root.removeHandler(handler)


def configure_logging(logs_dir: Path, *, level: int = logging.INFO) -> Path:
    """Configura archivo rotativo (5 MB x 5) y consola con redaccion integral de secretos."""
    logs_dir.mkdir(parents=True, exist_ok=True)
    log_file = logs_dir / "nexora.log"

    close_logging_handlers()
    root = logging.getLogger("nexora")
    root.setLevel(level)

    formatter = RedactingFormatter(
        fmt="%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )
    redactor = SecretRedactingFilter()

    file_handler = RotatingFileHandler(
        log_file,
        maxBytes=5 * 1024 * 1024,
        backupCount=5,
        encoding="utf-8",
    )
    file_handler.setFormatter(formatter)
    file_handler.addFilter(redactor)

    console_handler = logging.StreamHandler()
    console_handler.setFormatter(formatter)
    console_handler.addFilter(redactor)

    root.addHandler(file_handler)
    root.addHandler(console_handler)
    return log_file
