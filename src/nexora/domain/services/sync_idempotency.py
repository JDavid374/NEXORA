"""Servicios puros de validacion, enmascaramiento y claves idempotentes para suscripciones ICS."""

from __future__ import annotations

import hashlib
import ipaddress
from urllib.parse import urlparse, urlunparse

from nexora.domain.enums.domain_enums import SyncProvider
from nexora.domain.exceptions.errors import DomainValidationError

_BLOCKED_HOSTS = frozenset({"localhost", "localhost.localdomain", "0.0.0.0"})


def normalize_ics_subscription_url(raw_url: str) -> str:
    """Valida y normaliza una URL iCalendar (`webcal://` -> `https://`), exigiendo HTTPS seguro."""
    cleaned = raw_url.strip()
    if not cleaned:
        raise DomainValidationError("Debes pegar el enlace iCal (.ics) del calendario.")
    if any(ch.isspace() for ch in cleaned):
        raise DomainValidationError("El enlace iCal no debe contener espacios en blanco.")

    lower = cleaned.lower()
    if lower.startswith("webcal://"):
        cleaned = "https://" + cleaned[len("webcal://") :]
    elif lower.startswith("webcals://"):
        cleaned = "https://" + cleaned[len("webcals://") :]

    parsed = urlparse(cleaned)
    if parsed.scheme != "https":
        raise DomainValidationError(
            "El enlace de suscripción debe usar HTTPS (o webcal://). "
            "Los enlaces locales o HTTP sin cifrar no están permitidos."
        )
    host = (parsed.hostname or "").strip().lower()
    if not host or "." not in host:
        raise DomainValidationError("El enlace iCal no contiene un dominio válido.")
    if host in _BLOCKED_HOSTS:
        raise DomainValidationError("No se permite suscribir direcciones locales o loopback.")
    try:
        ip = ipaddress.ip_address(host)
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved:
            raise DomainValidationError("No se permite suscribir direcciones IP privadas o locales.")
    except ValueError:
        pass  # Es un nombre de dominio normal (esperado)

    return urlunparse(parsed)


def detect_ics_provider_from_url(url: str) -> SyncProvider:
    """Infere el proveedor a partir del dominio del enlace `.ics`."""
    host = (urlparse(url).hostname or "").strip().lower()
    if "google.com" in host or "googleusercontent.com" in host:
        return SyncProvider.GOOGLE_ICAL
    if any(tok in host for tok in ("outlook.", "office365.", "office.com", "live.com", "microsoft.")):
        return SyncProvider.OUTLOOK_ICAL
    if "icloud.com" in host or "apple.com" in host:
        return SyncProvider.APPLE_ICAL
    return SyncProvider.ICS_URL


def mask_ics_url(url: str) -> str:
    """Genera representacion segura sin exponer el token secreto del path ni query string."""
    parsed = urlparse(url.strip())
    host = parsed.netloc or (parsed.hostname or "")
    if not host:
        return "https://••••"
    segments = [seg for seg in parsed.path.split("/") if seg]
    if not segments:
        return f"https://{host}/••••"
    last = segments[-1]
    if last.lower().endswith(".ics") and len(last) <= 28:
        prefix = f"/{segments[0]}/" if len(segments) >= 2 and len(segments[0]) <= 20 else "/"
        return f"https://{host}{prefix}••••/{last}"
    return f"https://{host}/••••.ics"


def build_subscription_uid_prefix(subscription_id: int) -> str:
    return f"icsurl:{int(subscription_id)}:"


def build_subscription_external_uid(subscription_id: int, parsed_external_uid: str) -> str:
    """Compone un `external_uid` determinista y unico por suscripcion (<= 255 chars)."""
    prefix = build_subscription_uid_prefix(subscription_id)
    clean = parsed_external_uid.strip()
    if not clean:
        raise DomainValidationError("El evento ICS carece de identificador para construir external_uid.")
    candidate = f"{prefix}{clean}"
    if len(candidate) <= 255:
        return candidate
    digest = hashlib.sha256(clean.encode("utf-8")).hexdigest()
    return f"{prefix}h:{digest}"
