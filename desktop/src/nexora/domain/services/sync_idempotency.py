"""Servicios puros de validacion anti-SSRF, enmascaramiento seguro y claves idempotentes para Sync ICS."""

from __future__ import annotations

import hashlib
import ipaddress
import re
from urllib.parse import urlparse, urlunparse

from nexora.domain.enums.domain_enums import SyncProvider
from nexora.domain.exceptions.errors import DomainValidationError

_BLOCKED_HOSTS = frozenset(
    {
        "localhost",
        "localhost.localdomain",
        "0.0.0.0",
        "metadata.google.internal",
        "metadata.goog",
        "metadata",
        "instance-data",
        "169.254.169.254",
    }
)

_BLOCKED_SUFFIXES = (
    ".localhost",
    ".local",
    ".internal",
    ".localdomain",
    ".home.arpa",
    ".lan",
    ".corp",
    ".intranet",
)

_NON_PUBLIC_EXTRA_NETWORKS = (
    ipaddress.ip_network("100.64.0.0/10"),  # CGNAT (RFC 6598)
    ipaddress.ip_network("198.18.0.0/15"),  # Benchmarking (RFC 2544)
    ipaddress.ip_network("192.0.0.0/24"),  # IETF Protocol Assignments
    ipaddress.ip_network("192.0.2.0/24"),  # TEST-NET-1
    ipaddress.ip_network("198.51.100.0/24"),  # TEST-NET-2
    ipaddress.ip_network("203.0.113.0/24"),  # TEST-NET-3
    ipaddress.ip_network("240.0.0.0/4"),  # Reserved
)

_SAFE_GENERIC_ICS_FILENAMES = frozenset({"basic.ics", "calendar.ics", "public.ics", "feed.ics"})

# Detecta representaciones numericas/octales/hexadecimales ambiguas de IPs (p. ej. 2130706433, 0x7f000001, 0177.0.0.1)
_NUMERIC_OR_HEX_HOST_RE = re.compile(r"^(?:0x[0-9a-f]+|\d+)$", re.IGNORECASE)
_OCTAL_OR_HEX_DOTTED_RE = re.compile(
    r"^(?:(?:0x[0-9a-f]+|0[0-7]+|\d+)\.){1,3}(?:0x[0-9a-f]+|0[0-7]+|\d+)$",
    re.IGNORECASE,
)


def validate_public_ip(ip_str: str) -> ipaddress.IPv4Address | ipaddress.IPv6Address:
    """Valida que una direccion IP literal o resuelta por DNS sea estrictamente publica y global."""
    cleaned = ip_str.strip().strip("[]")
    if "%" in cleaned:
        # Rechazar zone IDs IPv6 link-local (p. ej. fe80::1%eth0)
        raise DomainValidationError("No se permiten direcciones IPv6 con identificador de zona local.")
    try:
        ip = ipaddress.ip_address(cleaned)
    except ValueError as exc:
        raise DomainValidationError("Dirección IP inválida detectada en la suscripción.") from exc

    # Desempaquetar IPv6 mapeada a IPv4 (p. ej. ::ffff:127.0.0.1 o ::ffff:169.254.169.254)
    effective: ipaddress.IPv4Address | ipaddress.IPv6Address = ip
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        effective = ip.ipv4_mapped

    if (
        effective.is_private
        or effective.is_loopback
        or effective.is_link_local
        or effective.is_reserved
        or effective.is_multicast
        or effective.is_unspecified
        or not effective.is_global
    ):
        raise DomainValidationError(
            "Acceso bloqueado por seguridad: el destino apunta a una dirección IP privada, "
            "loopback, link-local o reservada."
        )

    if isinstance(effective, ipaddress.IPv4Address):
        for net in _NON_PUBLIC_EXTRA_NETWORKS:
            if effective in net:
                raise DomainValidationError(
                    "Acceso bloqueado por seguridad: el destino apunta a una red no pública o reservada."
                )

    return effective


def normalize_ics_subscription_url(raw_url: str) -> str:
    """Valida y normaliza una URL iCalendar (`webcal://` -> `https://`), aplicando reglas anti-SSRF."""
    cleaned = raw_url.strip()
    if not cleaned:
        raise DomainValidationError("Debes pegar el enlace iCal (.ics) del calendario.")
    if any(ch.isspace() or ord(ch) < 32 for ch in cleaned):
        raise DomainValidationError(
            "El enlace iCal no debe contener espacios en blanco ni caracteres de control."
        )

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

    # H-02: rechazar credenciales incrustadas (https://usuario:clave@host/...)
    if parsed.username is not None or parsed.password is not None or "@" in (parsed.netloc or ""):
        raise DomainValidationError(
            "Por seguridad, el enlace iCal no puede contener credenciales incrustadas (usuario:contraseña@)."
        )

    try:
        port = parsed.port
    except ValueError as exc:
        raise DomainValidationError("El enlace iCal contiene un puerto inválido.") from exc
    if port is not None and not (1 <= port <= 65535):
        raise DomainValidationError("El puerto del enlace iCal está fuera de rango.")

    host = (parsed.hostname or "").strip().lower().rstrip(".")
    if not host:
        raise DomainValidationError("El enlace iCal no contiene un dominio válido.")

    if host in _BLOCKED_HOSTS or any(host.endswith(sfx) for sfx in _BLOCKED_SUFFIXES):
        raise DomainValidationError(
            "No se permite suscribir direcciones locales, loopback o servicios internos."
        )

    # Validar si el host es una IP literal (IPv4 o IPv6)
    is_literal_ip = False
    try:
        ipaddress.ip_address(host)
        is_literal_ip = True
    except ValueError:
        is_literal_ip = False

    if is_literal_ip:
        validate_public_ip(host)
    else:
        # Bloquear hosts puramente numericos/hex/octales que burlan parsers (2130706433, 0x7f000001, 0177.0.0.1)
        if _NUMERIC_OR_HEX_HOST_RE.match(host) or _OCTAL_OR_HEX_DOTTED_RE.match(host):
            raise DomainValidationError(
                "Acceso bloqueado por seguridad: representación numérica u octal de IP no permitida."
            )
        if "." not in host:
            raise DomainValidationError("El enlace iCal no contiene un dominio público válido.")

    # Eliminar fragmento (#...) sin alterar path ni query
    sanitized = parsed._replace(fragment="")
    return urlunparse(sanitized)


def detect_ics_provider_from_url(url: str) -> SyncProvider:
    """Infiere el proveedor a partir del dominio del enlace `.ics`."""
    host = (urlparse(url).hostname or "").strip().lower().rstrip(".")
    if host == "google.com" or host.endswith(".google.com") or host.endswith(".googleusercontent.com"):
        return SyncProvider.GOOGLE_ICAL
    if any(
        host == d or host.endswith(f".{d}")
        for d in ("outlook.com", "outlook.live.com", "outlook.office.com", "outlook.office365.com", "office365.com", "office.com", "live.com", "microsoft.com")
    ):
        return SyncProvider.OUTLOOK_ICAL
    if host == "icloud.com" or host.endswith(".icloud.com") or host.endswith(".apple.com"):
        return SyncProvider.APPLE_ICAL
    return SyncProvider.ICS_URL


def mask_ics_url(url: str) -> str:
    """Genera representacion segura sin exponer jamas credenciales, tokens del path ni query string."""
    cleaned = url.strip()
    if cleaned.lower().startswith("webcal://"):
        cleaned = "https://" + cleaned[len("webcal://") :]
    elif cleaned.lower().startswith("webcals://"):
        cleaned = "https://" + cleaned[len("webcals://") :]

    parsed = urlparse(cleaned)
    hostname = (parsed.hostname or "").strip().lower()
    if not hostname:
        return "https://••••"

    try:
        port = parsed.port
    except ValueError:
        port = None

    host_display = f"[{hostname}]" if ":" in hostname else hostname
    if port is not None and port != 443:
        host_display = f"{host_display}:{port}"

    segments = [seg for seg in parsed.path.split("/") if seg]
    if not segments:
        return f"https://{host_display}/••••"
    last = segments[-1]
    if last.lower() in _SAFE_GENERIC_ICS_FILENAMES:
        return f"https://{host_display}/••••/{last}"
    return f"https://{host_display}/••••.ics"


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
