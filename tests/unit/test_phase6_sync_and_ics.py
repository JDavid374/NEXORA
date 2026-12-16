"""Pruebas unitarias de Fase 6 (v1.2 sin OAuth): suscripciones HTTPS .ics, fetcher, Zero-Leak y export ICS."""

from __future__ import annotations

from datetime import UTC, date, datetime
from pathlib import Path

import httpx
import pytest
import respx

from nexora.application.ports.ics_port import IcsExportItem
from nexora.domain.enums.domain_enums import SyncProvider
from nexora.domain.exceptions.errors import (
    DomainValidationError,
    SyncNetworkUncertainError,
    SyncNotFoundError,
    SyncRateLimitError,
)
from nexora.domain.services.sync_idempotency import (
    build_subscription_external_uid,
    build_subscription_uid_prefix,
    detect_ics_provider_from_url,
    mask_ics_url,
    normalize_ics_subscription_url,
)
from nexora.infrastructure.calendar.ics_exporter import ICalendarOfflineExporter
from nexora.infrastructure.calendar.ics_importer import ICalendarOfflineParser
from nexora.infrastructure.configuration.schema import NexoraConfig
from nexora.infrastructure.logging.logger_config import redact_secrets
from nexora.infrastructure.sync.ics_feed_fetcher import HttpxIcsFeedFetcher

_SAMPLE_ICS = (
    b"BEGIN:VCALENDAR\r\n"
    b"VERSION:2.0\r\n"
    b"PRODID:-//NEXORA Test//ES\r\n"
    b"BEGIN:VEVENT\r\n"
    b"UID:evt-unit-001\r\n"
    b"DTSTART:20261216T140000Z\r\n"
    b"DTEND:20261216T153000Z\r\n"
    b"SUMMARY:Reunion de laboratorio\r\n"
    b"END:VEVENT\r\n"
    b"END:VCALENDAR\r\n"
)


def test_normalize_detect_mask_and_uid_scoping() -> None:
    # webcal:// se normaliza a https://
    google_secret = (
        "webcal://calendar.google.com/calendar/ical/"
        "student%40gmail.com/private-deadbeef1234567890abcdef/basic.ics"
    )
    normalized = normalize_ics_subscription_url(google_secret)
    assert normalized.startswith("https://calendar.google.com/")
    assert detect_ics_provider_from_url(normalized) == SyncProvider.GOOGLE_ICAL

    masked = mask_ics_url(normalized)
    assert "calendar.google.com" in masked
    assert "private-deadbeef1234567890abcdef" not in masked
    assert "deadbeef" not in masked

    # Outlook & Apple iCloud & generico
    outlook_url = (
        "https://outlook.live.com/owa/calendar/"
        "00000000-0000-0000-0000-000000000001/abcdef1234567890/cid-12345/calendar.ics"
    )
    assert detect_ics_provider_from_url(outlook_url) == SyncProvider.OUTLOOK_ICAL
    assert "abcdef1234567890" not in mask_ics_url(outlook_url)

    apple_url = "webcal://p123-caldav.icloud.com/published/2/SecretTokenXYZ12345"
    assert detect_ics_provider_from_url(normalize_ics_subscription_url(apple_url)) == (
        SyncProvider.APPLE_ICAL
    )
    assert "SecretTokenXYZ12345" not in mask_ics_url(normalize_ics_subscription_url(apple_url))

    generic_url = "https://universidad.edu.co/calendario/academico-2026.ics?token=secret999"
    assert detect_ics_provider_from_url(generic_url) == SyncProvider.ICS_URL
    assert "secret999" not in mask_ics_url(generic_url)

    # Validaciones de seguridad (HTTP, esquemas invalidos, localhost e IPs privadas)
    for invalid in (
        "",
        "http://calendar.google.com/basic.ics",
        "file:///C:/Windows/win.ini",
        "https://localhost/feed.ics",
        "https://127.0.0.1/feed.ics",
        "https://192.168.1.50/feed.ics",
        "https://10.0.0.5/feed.ics",
        "https://example.com/con espacio.ics",
    ):
        with pytest.raises(DomainValidationError):
            normalize_ics_subscription_url(invalid)

    # Scoping de UID por suscripcion y hash seguro para UIDs largos (>255)
    assert build_subscription_uid_prefix(7) == "icsurl:7:"
    uid_sub1 = build_subscription_external_uid(1, "ics:m:abc:evt1")
    uid_sub2 = build_subscription_external_uid(2, "ics:m:abc:evt1")
    assert uid_sub1 != uid_sub2
    assert uid_sub1.startswith("icsurl:1:")

    very_long = "ics:e:" + ("x" * 300) + "#2026-12-20"
    scoped_long = build_subscription_external_uid(9, very_long)
    assert scoped_long.startswith("icsurl:9:")
    assert len(scoped_long) <= 255
    assert scoped_long == build_subscription_external_uid(9, very_long)


def test_logger_redacts_secret_ical_urls() -> None:
    google_msg = (
        "Error sincronizando https://calendar.google.com/calendar/ical/"
        "juan%40gmail.com/private-a1b2c3d4e5f60718293a4b5c6d7e8f90/basic.ics"
    )
    redacted_g = redact_secrets(google_msg)
    assert "a1b2c3d4e5f60718293a4b5c6d7e8f90" not in redacted_g
    assert "[REDACTED_ICAL]" in redacted_g

    outlook_msg = (
        "GET https://outlook.office365.com/owa/calendar/"
        "12345678-1234-1234-1234-1234567890ab/99887766554433221100/calendar.ics"
    )
    redacted_o = redact_secrets(outlook_msg)
    assert "99887766554433221100" not in redacted_o
    assert "[REDACTED_ICAL]" in redacted_o


def test_sync_config_strips_deprecated_oauth_fields() -> None:
    legacy_payload = {
        "sync": {
            "google_calendar_enabled": True,
            "auth_mode": "oauth_pkce",
            "conflict_policy": "ask_user",
            "google_calendar_id": "primary",
            "auto_sync_enabled": False,
            "auto_sync_interval_minutes": 45,
            "sync_classes": True,
            "sync_work_sessions": False,
            "sync_deadlines": True,
        }
    }
    cfg = NexoraConfig.model_validate(legacy_payload)
    assert cfg.sync.auto_sync_enabled is False
    assert cfg.sync.auto_sync_interval_minutes == 45
    assert cfg.sync.sync_work_sessions is False
    assert not hasattr(cfg.sync, "google_calendar_enabled")
    assert not hasattr(cfg.sync, "auth_mode")


@respx.mock
def test_ics_feed_fetcher_200_304_redirect_retry_and_security() -> None:
    url = (
        "https://calendar.google.com/calendar/ical/"
        "user%40gmail.com/private-9876543210abcdef9876543210abcdef/basic.ics"
    )
    sleeps: list[float] = []
    fetcher = HttpxIcsFeedFetcher(
        max_retries=3,
        max_bytes=2048,
        sleep_fn=sleeps.append,
    )

    # 1) 200 OK con ETag y Last-Modified
    route_ok = respx.get(url).mock(
        return_value=httpx.Response(
            200,
            content=_SAMPLE_ICS,
            headers={
                "Content-Type": "text/calendar; charset=utf-8",
                "ETag": '"v1-etag"',
                "Last-Modified": "Wed, 16 Dec 2026 12:00:00 GMT",
            },
        )
    )
    res1 = fetcher.fetch_ics_feed(url)
    assert route_ok.called
    assert res1.status_code == 200
    assert not res1.not_modified
    assert b"BEGIN:VCALENDAR" in res1.raw_bytes
    assert res1.etag == '"v1-etag"'
    assert res1.last_modified == "Wed, 16 Dec 2026 12:00:00 GMT"

    # 2) 304 Not Modified enviando If-None-Match y If-Modified-Since
    def _handle_304(request: httpx.Request) -> httpx.Response:
        assert request.headers.get("If-None-Match") == '"v1-etag"'
        assert request.headers.get("If-Modified-Since") == "Wed, 16 Dec 2026 12:00:00 GMT"
        return httpx.Response(304, headers={"ETag": '"v1-etag"'})

    respx.get(url).mock(side_effect=_handle_304)
    res2 = fetcher.fetch_ics_feed(
        url, etag='"v1-etag"', last_modified="Wed, 16 Dec 2026 12:00:00 GMT"
    )
    assert res2.status_code == 304
    assert res2.not_modified is True
    assert res2.raw_bytes == b""

    # 3) Redireccion HTTPS valida seguida correctamente
    target_url = "https://cdn.example.org/calendars/final.ics"
    respx.get("https://short.example.org/cal.ics").mock(
        return_value=httpx.Response(302, headers={"Location": target_url})
    )
    respx.get(target_url).mock(return_value=httpx.Response(200, content=_SAMPLE_ICS))
    res3 = fetcher.fetch_ics_feed("https://short.example.org/cal.ics")
    assert res3.status_code == 200

    # 4) Redireccion downgrade a HTTP rechazada
    respx.get("https://bad-redir.example.org/cal.ics").mock(
        return_value=httpx.Response(302, headers={"Location": "http://insecure.example.org/cal.ics"})
    )
    with pytest.raises(DomainValidationError, match="HTTPS"):
        fetcher.fetch_ics_feed("https://bad-redir.example.org/cal.ics")

    # 5) Backoff en 503 y 429 hasta exito
    attempts = {"n": 0}

    def _flaky(_request: httpx.Request) -> httpx.Response:
        attempts["n"] += 1
        if attempts["n"] == 1:
            return httpx.Response(503)
        if attempts["n"] == 2:
            return httpx.Response(429, headers={"Retry-After": "0.1"})
        return httpx.Response(200, content=_SAMPLE_ICS)

    respx.get(url).mock(side_effect=_flaky)
    res4 = fetcher.fetch_ics_feed(url)
    assert res4.status_code == 200
    assert attempts["n"] == 3
    assert len(sleeps) == 2

    # 6) 429 persistente -> SyncRateLimitError sin filtrar secreto
    respx.get(url).mock(return_value=httpx.Response(429))
    with pytest.raises(SyncRateLimitError) as exc_rl:
        fetcher.fetch_ics_feed(url)
    assert "9876543210abcdef" not in str(exc_rl.value)

    # 7) 404 -> SyncNotFoundError sin filtrar secreto
    respx.get(url).mock(return_value=httpx.Response(404))
    with pytest.raises(SyncNotFoundError) as exc_404:
        fetcher.fetch_ics_feed(url)
    assert "9876543210abcdef" not in str(exc_404.value)

    # 8) Pagina HTML de login rechazada con mensaje claro
    respx.get(url).mock(
        return_value=httpx.Response(
            200,
            content=b"<!DOCTYPE html><html><body>Sign in to Google</body></html>",
            headers={"Content-Type": "text/html; charset=utf-8"},
        )
    )
    with pytest.raises(DomainValidationError, match="HTML") as exc_html:
        fetcher.fetch_ics_feed(url)
    assert "9876543210abcdef" not in str(exc_html.value)

    # 9) Limite de tamano excedido
    respx.get(url).mock(return_value=httpx.Response(200, content=b"A" * 5000))
    with pytest.raises(DomainValidationError, match="límite"):
        fetcher.fetch_ics_feed(url)

    # 10) Error de red -> SyncNetworkUncertainError sin filtrar la URL secreta
    respx.get(url).mock(side_effect=httpx.ConnectTimeout("timeout"))
    with pytest.raises(SyncNetworkUncertainError) as exc_net:
        fetcher.fetch_ics_feed(url)
    assert "9876543210abcdef" not in str(exc_net.value)


def test_ics_exporter_vtimezone_exdate_valarm_and_roundtrip_parser(tmp_path: Path) -> None:
    exporter = ICalendarOfflineExporter()
    parser = ICalendarOfflineParser()
    dest = tmp_path / "nexora_export.ics"

    items = [
        IcsExportItem(
            uid="clase-101@nexora.local",
            summary="Física II — G01",
            start_utc=datetime(2026, 12, 14, 13, 0, tzinfo=UTC),
            end_utc=datetime(2026, 12, 14, 15, 0, tzinfo=UTC),
            description="Bloque A-204",
            location="204-BLQ-A",
            rrule="FREQ=WEEKLY;BYDAY=MO,WE;UNTIL=20270430T235959Z",
            exdates=(date(2026, 12, 23),),
            reminder_minutes=5,
        ),
        IcsExportItem(
            uid="entrega-202@nexora.local",
            summary="[Entrega] Taller de Estadística",
            start_utc=datetime(2026, 12, 18, 5, 0, tzinfo=UTC),
            end_utc=datetime(2026, 12, 19, 5, 0, tzinfo=UTC),
            all_day=True,
            reminder_minutes=15,
        ),
    ]

    out_path = exporter.export_events_to_ics(
        items,
        dest,
        timezone_name="America/Bogota",
        calendar_name="NEXORA Test",
    )
    assert out_path == dest
    raw = dest.read_bytes()
    text = raw.decode("utf-8")
    assert "BEGIN:VTIMEZONE" in text
    assert "TZID:America/Bogota" in text
    assert "EXDATE;TZID=America/Bogota:20261223T080000" in text
    assert "BEGIN:VALARM" in text
    assert "TRIGGER:-PT5M" in text
    assert "TRIGGER:-PT15M" in text

    parsed = parser.parse_ics_bytes_detailed(raw, source_name="nexora_export.ics")
    assert len(parsed.events) == 2
    by_title = {ev.titulo: ev for ev in parsed.events}
    assert "Física II — G01" in by_title
    assert date(2026, 12, 23) in by_title["Física II — G01"].exdates
    assert by_title["[Entrega] Taller de Estadística"].todo_el_dia is True
