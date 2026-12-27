"""Extractor offline de enunciados y guias academicas (PDF, DOCX, TXT, MD e imagenes) sin IA."""

from __future__ import annotations

import logging
import re
import xml.etree.ElementTree as ET
import zipfile
from datetime import date, time
from pathlib import Path
from typing import Protocol

from nexora.domain.entities.tasks import ExtractedActivityDraft
from nexora.domain.enums.domain_enums import TaskCategory
from nexora.domain.exceptions.errors import DomainValidationError, PersistenceError
from nexora.infrastructure.pdf.ocr_fallback import PyTesseractOcrAdapter

logger = logging.getLogger(__name__)


class _ImageOcrPort(Protocol):
    def is_available(self) -> bool: ...
    def extract_image_text(self, image_path: Path) -> str: ...


_DATE_ISO_RE = re.compile(r"\b(20\d{2})[-/](0?[1-9]|1[0-2])[-/](0?[1-9]|[12]\d|3[01])\b")
_DATE_DMY_RE = re.compile(r"\b(0?[1-9]|[12]\d|3[01])[-/](0?[1-9]|1[0-2])[-/](20\d{2})\b")
_TIME_RE = re.compile(r"\b([01]?\d|2[0-3]):([0-5]\d)\b")
_HOURS_RE = re.compile(r"\b(\d+(?:[.,]\d+)?)\s*(?:horas?|hrs?|h)\b", re.IGNORECASE)
_MINS_RE = re.compile(r"\b(\d{2,3})\s*(?:minutos?|mins?)\b", re.IGNORECASE)

_CATEGORY_KEYWORDS: tuple[tuple[TaskCategory, tuple[str, ...]], ...] = (
    (TaskCategory.TALLER, ("taller", "ejercicios", "problemas propuestos", "guia practica")),
    (TaskCategory.INVESTIGACION, ("investigacion", "investigación", "marco teorico", "articulo", "monografia")),
    (TaskCategory.EXPOSICION, ("exposicion", "exposición", "sustentacion", "sustentación", "diapositivas")),
    (TaskCategory.PROYECTO, ("proyecto", "arquitectura", "prototipo", "implementacion", "implementación")),
    (TaskCategory.ESTUDIO, ("parcial", "examen", "quiz", "evaluacion", "evaluación", "repaso")),
    (TaskCategory.LECTURA, ("lectura", "control de lectura", "resena", "reseña", "capitulo", "capítulo")),
    (TaskCategory.CONSULTA, ("consulta", "glosario", "cuestionario")),
)


def _read_docx_text(path: Path) -> str:
    try:
        with zipfile.ZipFile(path, "r") as zf:
            xml_bytes = zf.read("word/document.xml")
    except Exception as exc:
        raise DomainValidationError(f"No se pudo leer el archivo DOCX '{path.name}': {exc}") from exc

    root = ET.fromstring(xml_bytes)
    paragraphs: list[str] = []
    for p in root.iter():
        if p.tag.endswith("}p"):
            texts = [el.text for el in p.iter() if el.tag.endswith("}t") and el.text]
            joined = "".join(texts).strip()
            if joined:
                paragraphs.append(joined)
    return "\n".join(paragraphs)


def _read_pdf_text_and_page_count(path: Path) -> tuple[str, int]:
    """Lee texto vectorial de un PDF (sin invocar OCR) y retorna `(texto, num_paginas)`."""
    import pdfplumber

    chunks: list[str] = []
    try:
        with pdfplumber.open(path) as pdf:
            total_pages = len(pdf.pages)
            if total_pages == 0:
                raise DomainValidationError(
                    f"El archivo PDF '{path.name}' está vacío y no contiene páginas.",
                    code="PDF_EMPTY",
                )
            for page in pdf.pages[:15]:
                txt = (page.extract_text() or "").strip()
                if txt:
                    chunks.append(txt)
    except DomainValidationError:
        raise
    except Exception as exc:
        raise DomainValidationError(
            f"El archivo PDF '{path.name}' está corrupto o no se puede leer: {exc}",
            code="CORRUPT_PDF",
        ) from exc
    return "\n".join(chunks), total_pages


def _detect_due_date(text: str) -> date | None:
    priority_lines = [
        ln
        for ln in text.splitlines()
        if any(k in ln.lower() for k in ("entrega", "fecha", "limite", "límite", "plazo", "vence"))
    ]
    for scope in ("\n".join(priority_lines), text):
        if not scope.strip():
            continue
        m_iso = _DATE_ISO_RE.search(scope)
        if m_iso:
            try:
                return date(int(m_iso.group(1)), int(m_iso.group(2)), int(m_iso.group(3)))
            except ValueError:
                pass
        m_dmy = _DATE_DMY_RE.search(scope)
        if m_dmy:
            try:
                return date(int(m_dmy.group(3)), int(m_dmy.group(2)), int(m_dmy.group(1)))
            except ValueError:
                pass
    return None


def _detect_due_time(text: str) -> time | None:
    for ln in text.splitlines():
        if any(k in ln.lower() for k in ("hora", "entrega", "limite", "límite", "plazo")):
            m = _TIME_RE.search(ln)
            if m:
                return time(int(m.group(1)), int(m.group(2)))
    return None


def _detect_category(text: str) -> TaskCategory | None:
    low = text.lower()
    for cat, kws in _CATEGORY_KEYWORDS:
        if any(kw in low for kw in kws):
            return cat
    return None


def _detect_estimated_minutes(text: str) -> int | None:
    for ln in text.splitlines():
        if any(k in ln.lower() for k in ("duracion", "duración", "tiempo", "estimado", "esfuerzo")):
            m_h = _HOURS_RE.search(ln)
            if m_h:
                val = float(m_h.group(1).replace(",", "."))
                mins = int(round(val * 60))
                if 15 <= mins <= 2400:
                    return mins
            m_m = _MINS_RE.search(ln)
            if m_m:
                mins = int(m_m.group(1))
                if 15 <= mins <= 2400:
                    return mins
    return None


def _empty_draft(file_path: Path, notes: str) -> ExtractedActivityDraft:
    return ExtractedActivityDraft(
        source_path=str(file_path),
        source_name=file_path.name,
        nombre="",
        objetivos="",
        categoria=None,
        fecha_entrega=None,
        hora_entrega=None,
        tiempo_estimado_min=None,
        notas_extraccion=notes,
    )


class OfflineActivityDocumentExtractor:
    """Extrae texto local (PDF vectorial + OCR opcional en PDFs escaneados/imagenes, DOCX, TXT, MD)."""

    TEXT_SUFFIXES = frozenset({".pdf", ".docx", ".txt", ".md"})
    IMAGE_SUFFIXES = frozenset({".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tiff"})
    SUPPORTED_SUFFIXES = TEXT_SUFFIXES | IMAGE_SUFFIXES
    MAX_OCR_PDF_PAGES = 10

    def __init__(self, ocr_adapter: _ImageOcrPort | None = None) -> None:
        self._ocr: _ImageOcrPort = ocr_adapter or PyTesseractOcrAdapter()

    def _extract_scanned_pdf_via_ocr(self, file_path: Path, page_count: int) -> str:
        """Aplica OCR opcional pagina por pagina cuando un PDF no contiene capa textual."""
        chunks: list[str] = []
        pages_to_scan = min(page_count, self.MAX_OCR_PDF_PAGES)
        extract_pdf_text = getattr(self._ocr, "extract_pdf_page_text", None)
        extract_page_words = getattr(self._ocr, "extract_page_words", None)

        for idx in range(pages_to_scan):
            if callable(extract_pdf_text):
                txt = str(extract_pdf_text(file_path, idx)).strip()
            elif callable(extract_page_words):
                words = extract_page_words(file_path, idx)
                txt = " ".join(str(w.text).strip() for w in words if str(w.text).strip()).strip()
            else:
                txt = ""
            if txt:
                chunks.append(txt)
        return "\n".join(chunks)

    def extract_from_file(self, file_path: Path) -> ExtractedActivityDraft:
        if not file_path.exists() or not file_path.is_file():
            raise PersistenceError(f"Archivo no encontrado: {file_path}")

        suffix = file_path.suffix.lower()
        if suffix not in self.SUPPORTED_SUFFIXES:
            raise DomainValidationError(
                f"Formato '{suffix}' no soportado para extracción offline "
                "(use PDF, DOCX, TXT, MD o imagen PNG/JPG/WEBP).",
                code="UNSUPPORTED_FORMAT",
            )

        used_ocr = False
        if suffix in self.IMAGE_SUFFIXES:
            if not self._ocr.is_available():
                return _empty_draft(
                    file_path,
                    (
                        "OCR no disponible en este equipo (instale `requirements-ocr.txt` y el "
                        "binario Tesseract para extraer texto de imágenes offline). "
                        "No se inventaron campos; complételos manualmente."
                    ),
                )
            try:
                raw_text = self._ocr.extract_image_text(file_path)
            except Exception as exc:
                logger.warning("Error OCR al procesar imagen '%s': %s", file_path.name, exc)
                return _empty_draft(
                    file_path,
                    (
                        f"No se pudo reconocer la imagen mediante OCR ({exc}). "
                        "No se inventaron campos; complételos manualmente."
                    ),
                )
            used_ocr = True
            if not raw_text.strip():
                return _empty_draft(
                    file_path,
                    (
                        "OCR ejecutado offline pero no se detectó texto legible en la imagen. "
                        "No se inventaron campos; complételos manualmente."
                    ),
                )
        elif suffix in {".txt", ".md"}:
            raw_text = file_path.read_text(encoding="utf-8", errors="replace")
        elif suffix == ".docx":
            raw_text = _read_docx_text(file_path)
        else:
            raw_text, total_pages = _read_pdf_text_and_page_count(file_path)
            # Solo activar OCR opcional si el PDF carece de capa textual (PDF escaneado)
            if len(raw_text.strip()) < 15:
                if not self._ocr.is_available():
                    return _empty_draft(
                        file_path,
                        (
                            "PDF escaneado sin capa textual y OCR no disponible en este equipo "
                            "(instale `requirements-ocr.txt` y el binario Tesseract). "
                            "No se inventaron campos; complételos manualmente."
                        ),
                    )
                try:
                    raw_text = self._extract_scanned_pdf_via_ocr(file_path, total_pages)
                except Exception as exc:
                    logger.warning("Error OCR en PDF escaneado '%s': %s", file_path.name, exc)
                    return _empty_draft(
                        file_path,
                        (
                            f"El motor OCR encontró un error al leer el PDF escaneado ({exc}). "
                            "No se inventaron campos; complételos manualmente."
                        ),
                    )
                used_ocr = True
                if not raw_text.strip():
                    return _empty_draft(
                        file_path,
                        (
                            "OCR ejecutado sobre el PDF escaneado pero el documento resultó "
                            "ilegible o sin texto reconocible. "
                            "No se inventaron campos; complételos manualmente."
                        ),
                    )

        lines = [ln.strip().lstrip("#").strip() for ln in raw_text.splitlines() if ln.strip()]
        nombre = lines[0][:180] if lines else ""
        objetivos = "\n".join(lines[1:8])[:1200] if len(lines) > 1 else ""
        categoria = _detect_category(raw_text)
        fecha_entrega = _detect_due_date(raw_text)
        hora_entrega = _detect_due_time(raw_text)
        tiempo_min = _detect_estimated_minutes(raw_text)

        missing: list[str] = []
        if fecha_entrega is None:
            missing.append("fecha de entrega")
        if categoria is None:
            missing.append("categoría")
        origin_lbl = (
            "Extracción OCR offline completada."
            if used_ocr
            else "Extracción offline completada."
        )
        notes = origin_lbl + (
            f" Campos no detectados (completar manualmente): {', '.join(missing)}."
            if missing
            else ""
        )

        return ExtractedActivityDraft(
            source_path=str(file_path),
            source_name=file_path.name,
            nombre=nombre,
            objetivos=objetivos,
            categoria=categoria,
            fecha_entrega=fecha_entrega,
            hora_entrega=hora_entrega,
            tiempo_estimado_min=tiempo_min,
            notas_extraccion=notes,
        )
