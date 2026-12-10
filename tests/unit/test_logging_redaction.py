"""Pruebas exhaustivas de redaccion de secretos en logs, argumentos y excepciones (solo datos ficticios)."""

from __future__ import annotations

import logging
from pathlib import Path

from nexora.infrastructure.logging.logger_config import configure_logging, redact_secrets

# Valores exclusivamente sinteticos/ficticios para pruebas
DUMMY_BEARER = "eyJzdWIiOiJ0ZXN0In0.DUMMY_JWT_PAYLOAD_1234567890"
DUMMY_OPENAI = "sk-proj-DUMMYKEY000000000000000000"
DUMMY_OPENROUTER = "sk-or-v1-DUMMYKEY000000000000000000"
DUMMY_GROQ = "gsk_DUMMYGROQKEY0000000000000000"
DUMMY_GOOGLE_KEY = "AIzaSyDUMMYGOOGLEAPIKEY00000000000"
DUMMY_GOOGLE_OAUTH = "ya29.a0DUMMYOAUTHACCESSTOKEN00000000"
DUMMY_REFRESH = "1//0gDUMMYREFRESHTOKEN000000000000"
DUMMY_BASIC = "dXNlcjpkdW1teXBhc3M="
DUMMY_PASS = "DummySuperSecret99"


def test_redact_secrets_covers_multiple_credential_formats() -> None:
    samples = [
        f"Authorization: Bearer {DUMMY_BEARER}",
        f"Authorization: Basic {DUMMY_BASIC}",
        f"openai={DUMMY_OPENAI}",
        f"openrouter={DUMMY_OPENROUTER}",
        f"groq={DUMMY_GROQ}",
        f"google={DUMMY_GOOGLE_KEY}",
        f"oauth={DUMMY_GOOGLE_OAUTH}",
        f"refresh={DUMMY_REFRESH}",
        f"https://student:{DUMMY_PASS}@proxy.example.local:8080/api",
        f"https://api.example.local/v1/events?key={DUMMY_GOOGLE_KEY}&access_token={DUMMY_GOOGLE_OAUTH}",
        f'{{"client_secret": "{DUMMY_PASS}", "x-api-key": "{DUMMY_OPENAI}"}}',
    ]
    for sample in samples:
        out = redact_secrets(sample)
        for secret in (
            DUMMY_BEARER,
            DUMMY_OPENAI,
            DUMMY_OPENROUTER,
            DUMMY_GROQ,
            DUMMY_GOOGLE_KEY,
            DUMMY_GOOGLE_OAUTH,
            DUMMY_REFRESH,
            DUMMY_BASIC,
            DUMMY_PASS,
        ):
            assert secret not in out, f"Secreto no redactado en salida: {out}"


def test_logging_redacts_exception_messages_tracebacks_and_nested_args(tmp_path: Path) -> None:
    log_file = configure_logging(tmp_path / "logs")
    logger = logging.getLogger("nexora.test.redaction")

    # 1. Argumentos anidados (dict/tuple) con credenciales ficticias
    logger.warning(
        "Solicitud fallida con payload=%s y cabecera=%s",
        {"refresh_token": DUMMY_REFRESH, "url": f"https://u:{DUMMY_PASS}@example.test"},
        f"Bearer {DUMMY_BEARER}",
    )

    # 2. Excepcion y traceback conteniendo credenciales ficticias
    try:
        raise RuntimeError(
            f"HTTP 401 para key={DUMMY_OPENAI} y token={DUMMY_GOOGLE_OAUTH}"
        )
    except RuntimeError:
        logger.exception("Fallo al invocar proveedor con client_secret=%s", DUMMY_PASS)

    for handler in logging.getLogger("nexora").handlers:
        handler.flush()

    content = log_file.read_text(encoding="utf-8")
    assert "Solicitud fallida" in content
    assert "RuntimeError:" in content
    for secret in (DUMMY_REFRESH, DUMMY_PASS, DUMMY_BEARER, DUMMY_OPENAI, DUMMY_GOOGLE_OAUTH):
        assert secret not in content, f"Fuga de secreto ficticio en nexora.log: {secret}"
    assert "[REDACTED" in content
