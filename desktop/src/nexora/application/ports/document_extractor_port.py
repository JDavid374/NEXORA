"""Puerto de extraccion offline de datos de actividad desde archivo (PDF/DOCX/TXT/MD)."""

from __future__ import annotations

from pathlib import Path
from typing import Protocol

from nexora.domain.entities.tasks import ExtractedActivityDraft


class ActivityDocumentExtractorPort(Protocol):
    """Extrae texto y campos sugeridos de enunciados/guias sin inventar datos ausentes."""

    def extract_from_file(self, file_path: Path) -> ExtractedActivityDraft: ...
