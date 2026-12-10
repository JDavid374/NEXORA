"""Puerto opcional de OCR de respaldo para paginas escaneadas sin capa de texto."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Protocol


@dataclass(frozen=True, slots=True)
class OcrWordBox:
    text: str
    x0: float
    top: float
    x1: float
    bottom: float
    confidence: float = 0.0


class OcrPort(Protocol):
    """Extrae palabras con cajas 2D desde una pagina PDF rasterizada."""

    def is_available(self) -> bool: ...

    def extract_page_words(
        self,
        pdf_path: Path,
        page_index: int,
        *,
        dpi: int = 300,
    ) -> list[OcrWordBox]: ...
