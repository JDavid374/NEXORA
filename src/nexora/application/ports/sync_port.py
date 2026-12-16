"""Puerto de descarga segura de feeds iCalendar (.ics sobre HTTPS) para Sync (Fase 6)."""

from __future__ import annotations

from typing import Protocol

from nexora.domain.entities.sync import IcsFetchResult


class IcsFeedFetcherPort(Protocol):
    """Contrato para descargar calendarios `.ics` remotos con HTTPS estricto y cache condicional."""

    def fetch_ics_feed(
        self,
        url: str,
        *,
        etag: str | None = None,
        last_modified: str | None = None,
    ) -> IcsFetchResult: ...
