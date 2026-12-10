"""Adaptador opcional de OCR de respaldo (pypdfium2 a 300 DPI + pytesseract si esta instalado)."""

from __future__ import annotations

import logging
import shutil
from pathlib import Path

from nexora.application.ports.ocr_port import OcrWordBox

logger = logging.getLogger(__name__)


class PyTesseractOcrAdapter:
    """Implementa `OcrPort` con carga perezosa para no exigir Tesseract en PDFs digitales."""

    def is_available(self) -> bool:
        try:
            import pytesseract  # noqa: F401
        except ImportError:
            return False
        return shutil.which("tesseract") is not None

    def extract_page_words(
        self,
        pdf_path: Path,
        page_index: int,
        *,
        dpi: int = 300,
    ) -> list[OcrWordBox]:
        if not self.is_available():
            logger.warning(
                "OCR de respaldo no disponible: instale `requirements-ocr.txt` y el binario Tesseract."
            )
            return []

        import pypdfium2 as pdfium
        import pytesseract

        scale = dpi / 72.0
        doc = pdfium.PdfDocument(str(pdf_path))
        try:
            page = doc[page_index]
            try:
                image = page.render(scale=scale).to_pil()
            finally:
                page.close()
        finally:
            doc.close()

        data = pytesseract.image_to_data(
            image,
            lang="spa",
            output_type=pytesseract.Output.DICT,
        )
        words: list[OcrWordBox] = []
        total = len(data.get("text", []))
        for idx in range(total):
            text = str(data["text"][idx]).strip()
            if not text:
                continue
            left = float(data["left"][idx]) / scale
            top = float(data["top"][idx]) / scale
            width = float(data["width"][idx]) / scale
            height = float(data["height"][idx]) / scale
            try:
                conf = float(data["conf"][idx])
            except (ValueError, TypeError):
                conf = 0.0
            words.append(
                OcrWordBox(
                    text=text,
                    x0=left,
                    top=top,
                    x1=left + width,
                    bottom=top + height,
                    confidence=conf,
                )
            )
        return words

    def extract_image_text(self, image_path: Path) -> str:
        """Extrae texto plano desde una imagen local usando Tesseract OCR offline (A3-11)."""
        if not self.is_available():
            logger.warning(
                "OCR no disponible para imagen '%s': instale `requirements-ocr.txt` y Tesseract.",
                image_path.name,
            )
            return ""

        import pytesseract
        from PIL import Image

        with Image.open(image_path) as img:
            return str(pytesseract.image_to_string(img, lang="spa")).strip()
