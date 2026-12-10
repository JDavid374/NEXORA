"""Puerto para extractores de ofertas academicas en PDF (Academusoft y extensibles)."""

from __future__ import annotations

from pathlib import Path
from typing import Protocol

from nexora.domain.entities.ingestion import ParsedOfferDocument


class PdfExtractorPort(Protocol):
    """Contrato desacoplado para extraccion estructural 2D de ofertas academicas."""

    def extract_academusoft_offer(self, pdf_path: Path) -> ParsedOfferDocument: ...
