"""Cliente HTTP endurecido sobre `httpx` para descargar suscripciones iCalendar (.ics) HTTPS.

Garantias de seguridad y resiliencia (H-02):
- Exige HTTPS (normaliza `webcal://` -> `https://`), rechaza credenciales incrustadas y hosts locales/privados.
- Resuelve DNS en cada salto (URL inicial y cada redireccion) y valida que TODAS las IPs resueltas
  sean estrictamente publicas y globales (bloquea loopback, privadas, link-local, CGNAT y reservadas).
- Protege contra DNS rebinding fijando la conexion TCP directamente a la IP publica validada
  mediante `_PinnedDnsSyncBackend` sobre `httpcore.SyncBackend`, conservando SNI/TLS del dominio original.
- Sigue hasta 3 redirecciones validando esquema, credenciales y DNS en cada salto.
- Soporta cache condicional (`If-None-Match` / `If-Modified-Since` -> `304 Not Modified`).
- Aplica limite de tamano (15 MB), timeout (20 s) y backoff exponencial con jitter en 429/5xx.
- Detecta paginas HTML de inicio de sesion y nunca expone URLs secretas en logs ni excepciones.
"""

from __future__ import annotations

import logging
import random
import socket
import time
from collections.abc import Callable
from typing import Any
from urllib.parse import urljoin, urlparse

import httpcore
import httpx

from nexora.domain.entities.sync import IcsFetchResult
from nexora.domain.exceptions.errors import (
    DomainValidationError,
    SecurityError,
    SyncError,
    SyncNetworkUncertainError,
    SyncNotFoundError,
    SyncRateLimitError,
)
from nexora.domain.services.sync_idempotency import (
    mask_ics_url,
    normalize_ics_subscription_url,
    validate_public_ip,
)
from nexora.infrastructure.logging.logger_config import redact_secrets

logger = logging.getLogger("nexora.sync.ics_fetcher")

DEFAULT_MAX_ICS_BYTES = 15 * 1024 * 1024  # 15 MB

DnsResolverFn = Callable[[str, int], list[str]]


def _default_dns_resolver(host: str, port: int) -> list[str]:
    """Resuelve registros A/AAAA del host usando el resolver del sistema operativo."""
    infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    ips: list[str] = []
    seen: set[str] = set()
    for _family, _socktype, _proto, _canonname, sockaddr in infos:
        ip_raw = str(sockaddr[0])
        if ip_raw not in seen:
            seen.add(ip_raw)
            ips.append(ip_raw)
    return ips


class _PinnedDnsSyncBackend(httpcore.SyncBackend):
    """Backend TCP anti-DNS-rebinding: conecta exclusivamente a la IP publica previamente validada."""

    def __init__(self, pinned_ips_by_host: dict[str, str]) -> None:
        super().__init__()
        self._pinned_ips = pinned_ips_by_host

    def connect_tcp(
        self,
        host: str,
        port: int,
        timeout: float | None = None,
        local_address: str | None = None,
        socket_options: Any = None,
    ) -> httpcore.NetworkStream:
        key = host.strip().lower().rstrip(".")
        pinned_ip = self._pinned_ips.get(key)
        if not pinned_ip:
            raise DomainValidationError(
                "Conexión bloqueada por seguridad: host sin validación DNS anti-SSRF previa."
            )
        # Defensa en profundidad: re-validar la IP antes de abrir el socket TCP
        validate_public_ip(pinned_ip)
        return super().connect_tcp(
            pinned_ip,
            port,
            timeout=timeout,
            local_address=local_address,
            socket_options=socket_options,
        )

    def connect_unix_socket(
        self,
        path: str,
        timeout: float | None = None,
        socket_options: Any = None,
    ) -> httpcore.NetworkStream:
        raise DomainValidationError(
            "Conexión bloqueada por seguridad: los sockets Unix locales no están permitidos en Sync."
        )


class HttpxIcsFeedFetcher:
    """Implementa `IcsFeedFetcherPort` descargando feeds `.ics` con proteccion anti-SSRF y DNS rebinding."""

    def __init__(
        self,
        *,
        transport: httpx.BaseTransport | None = None,
        dns_resolver: DnsResolverFn | None = None,
        timeout_seconds: float = 20.0,
        max_bytes: int = DEFAULT_MAX_ICS_BYTES,
        max_retries: int = 3,
        max_redirects: int = 3,
        sleep_fn: Callable[[float], None] = time.sleep,
    ) -> None:
        self._transport = transport
        self._dns_resolver: DnsResolverFn = dns_resolver or _default_dns_resolver
        self._timeout = float(timeout_seconds)
        self._max_bytes = max(1024, int(max_bytes))
        self._max_retries = max(1, int(max_retries))
        self._max_redirects = max(0, int(max_redirects))
        self._sleep = sleep_fn

    def _create_client(self, pinned_ips: dict[str, str]) -> httpx.Client:
        kwargs: dict[str, Any] = {
            "timeout": httpx.Timeout(self._timeout, connect=min(10.0, self._timeout)),
            "follow_redirects": False,
            # Impedir que variables de entorno (HTTPS_PROXY / ALL_PROXY / .netrc) eludan el backend fijado
            "trust_env": False,
        }
        if self._transport is not None:
            kwargs["transport"] = self._transport
        else:
            transport = httpx.HTTPTransport()
            # Fijar backend anti-DNS-rebinding en el pool subyacente de httpcore (fail-closed — AUD4-R02)
            pool = getattr(transport, "_pool", None)
            if pool is None or not hasattr(pool, "_network_backend"):
                transport.close()
                raise SecurityError(
                    "No se pudo activar la protección anti-DNS-rebinding sobre el transporte HTTP "
                    "(atributo interno de httpcore no disponible en esta versión)."
                )
            pool._network_backend = _PinnedDnsSyncBackend(pinned_ips)
            kwargs["transport"] = transport
        return httpx.Client(**kwargs)

    def _resolve_and_pin_host(
        self,
        url: str,
        masked_url: str,
        pinned_ips: dict[str, str],
    ) -> str:
        """Resuelve DNS del destino, valida todas las IPs como publicas y fija la IP elegida."""
        parsed = urlparse(url)
        host = (parsed.hostname or "").strip().lower().rstrip(".")
        port = parsed.port or 443

        try:
            resolved_ips = self._dns_resolver(host, port)
        except OSError as exc:
            logger.warning("Error resolviendo DNS para %s: %s", masked_url, redact_secrets(str(exc)))
            raise SyncNetworkUncertainError(
                f"No se pudo resolver el dominio de {masked_url} (error de DNS o sin conexión)."
            ) from exc

        if not resolved_ips:
            raise SyncNetworkUncertainError(
                f"El dominio de {masked_url} no devolvió direcciones IP válidas."
            )

        validated: list[str] = []
        for raw_ip in resolved_ips:
            valid_ip = validate_public_ip(raw_ip)
            validated.append(str(valid_ip))

        chosen = validated[0]
        pinned_ips[host] = chosen
        return chosen

    def _compute_backoff(self, attempt: int, retry_after: str | None) -> float:
        if retry_after:
            try:
                val = float(retry_after.strip())
                if val > 0:
                    return min(10.0, val)
            except ValueError:
                pass
        return min(8.0, 0.45 * (2**attempt) + random.uniform(0.0, 0.25))

    def fetch_ics_feed(
        self,
        url: str,
        *,
        etag: str | None = None,
        last_modified: str | None = None,
    ) -> IcsFetchResult:
        current_url = normalize_ics_subscription_url(url)
        masked = mask_ics_url(current_url)

        headers: dict[str, str] = {
            "Accept": "text/calendar, text/plain;q=0.8, */*;q=0.5",
            "User-Agent": "NEXORA/1.2 (iCalendar Subscription Client)",
        }
        if etag and etag.strip():
            headers["If-None-Match"] = etag.strip()
        if last_modified and last_modified.strip():
            headers["If-Modified-Since"] = last_modified.strip()

        # Cada salto (URL inicial y cada redireccion) usa su propio cliente y mapa de IP fijada,
        # impidiendo reutilizar conexiones previas o entradas DNS obsoletas entre redirecciones.
        for _redirect_step in range(self._max_redirects + 1):
            hop_masked = mask_ics_url(current_url)
            hop_pinned_ips: dict[str, str] = {}
            self._resolve_and_pin_host(current_url, hop_masked, hop_pinned_ips)
            with self._create_client(hop_pinned_ips) as client:
                response_data = self._fetch_single_with_retries(
                    client, current_url, hop_masked, headers
                )
            if isinstance(response_data, str):
                # Redireccion: validar esquema HTTPS, sin credenciales y DNS publico en el nuevo salto
                next_url = urljoin(current_url, response_data)
                current_url = normalize_ics_subscription_url(next_url)
                continue
            return response_data

        raise SyncError(
            f"El servidor de calendario ({masked}) realizó demasiadas redirecciones.",
            code="SYNC_TOO_MANY_REDIRECTS",
        )

    def _fetch_single_with_retries(
        self,
        client: httpx.Client,
        url: str,
        masked_url: str,
        headers: dict[str, str],
    ) -> IcsFetchResult | str:
        last_status: int | None = None
        for attempt in range(self._max_retries):
            try:
                with client.stream("GET", url, headers=headers) as resp:
                    status = resp.status_code
                    last_status = status

                    if status in (301, 302, 303, 307, 308):
                        loc = (resp.headers.get("Location") or "").strip()
                        if not loc:
                            raise SyncError(
                                f"Redirección incompleta (HTTP {status}) desde {masked_url}.",
                                status_code=status,
                            )
                        return loc

                    if status == 304:
                        return IcsFetchResult(
                            status_code=304,
                            not_modified=True,
                            raw_bytes=b"",
                            etag=resp.headers.get("ETag") or headers.get("If-None-Match"),
                            last_modified=resp.headers.get("Last-Modified")
                            or headers.get("If-Modified-Since"),
                            content_length=0,
                        )

                    if status in (429, 500, 502, 503, 504):
                        retry_after = resp.headers.get("Retry-After")
                        if attempt + 1 < self._max_retries:
                            self._sleep(self._compute_backoff(attempt, retry_after))
                            continue
                        if status == 429:
                            raise SyncRateLimitError(
                                f"Límite temporal de peticiones alcanzado en {masked_url} (HTTP 429)."
                            )
                        raise SyncError(
                            f"El servidor de calendario no está disponible temporalmente (HTTP {status}).",
                            status_code=status,
                        )

                    if status in (401, 403):
                        raise SyncError(
                            f"Acceso denegado (HTTP {status}) en {masked_url}. "
                            "Verifica que copiaste la «Dirección secreta en formato iCal» o que el calendario es accesible.",
                            code="SYNC_ACCESS_DENIED",
                            status_code=status,
                        )
                    if status in (404, 410):
                        raise SyncNotFoundError(
                            f"El enlace iCal ya no existe o fue restablecido (HTTP {status}). "
                            "Vuelve a copiar el enlace desde tu proveedor de calendario.",
                            status_code=status,
                        )
                    if status >= 400:
                        raise SyncError(
                            f"El proveedor de calendario devolvió HTTP {status} para {masked_url}.",
                            status_code=status,
                        )

                    chunks: list[bytes] = []
                    total = 0
                    for chunk in resp.iter_bytes(chunk_size=65536):
                        if not chunk:
                            continue
                        total += len(chunk)
                        if total > self._max_bytes:
                            raise DomainValidationError(
                                "El archivo .ics remoto excede el límite seguro permitido (15 MB)."
                            )
                        chunks.append(chunk)

                    raw_bytes = b"".join(chunks)
                    if b"BEGIN:VCALENDAR" not in raw_bytes[:4096].upper():
                        raise DomainValidationError(
                            "El enlace no devolvió un calendario iCalendar (.ics) válido "
                            "(posiblemente apunta a una página HTML o requiere iniciar sesión). "
                            "Asegúrate de usar la «Dirección secreta en formato iCal»."
                        )

                    return IcsFetchResult(
                        status_code=status,
                        not_modified=False,
                        raw_bytes=raw_bytes,
                        etag=(resp.headers.get("ETag") or "").strip() or None,
                        last_modified=(resp.headers.get("Last-Modified") or "").strip() or None,
                        content_length=len(raw_bytes),
                    )
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                if attempt + 1 < self._max_retries:
                    self._sleep(self._compute_backoff(attempt, None))
                    continue
                safe = redact_secrets(str(exc)).replace(url, masked_url)
                logger.warning("Error de red descargando %s: %s", masked_url, safe)
                raise SyncNetworkUncertainError(
                    f"No se pudo conectar con {masked_url} (error de red o timeout)."
                ) from exc

        raise SyncError(
            f"No se pudo descargar {masked_url} tras reintentos (HTTP {last_status}).",
            status_code=last_status,
        )
