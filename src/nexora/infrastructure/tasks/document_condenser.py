"""Condensador determinista de documentos por capas (100% offline, 0 tokens) para contexto IA.

Capa 1 (Limpieza de ruido):
- Elimina encabezados/pies repetidos entre paginas, numeracion 'Page X of Y', campos vacios
  de encabezado ('Estudiante:', 'Codigo / ID:') y recuadros 'Espacio para planteamiento...'.
- Colapsa espacios/saltos redundantes y resume secciones auxiliares (Anexo, Formulario, Bibliografia).

Capa 2 (Extraccion estructural prioritaria):
- Detecta todas las secciones/partes (Parte I, II, III, IV...) y cuenta items/ejercicios numerados.
- Respeta presupuesto estricto de caracteres segun modo IA (2,200 chars Local / 4,500 chars Cloud)
  asegurando representacion proporcional de TODAS las partes sin cortar las ultimas paginas.
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
import zipfile
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from nexora.infrastructure.pdf.ocr_fallback import PyTesseractOcrAdapter

LOCAL_AI_MAX_DOC_CHARS = 2200
CLOUD_AI_MAX_DOC_CHARS = 4500

_PAGE_NUM_RE = re.compile(
    r"^\s*(?:page|p[aá]gina|p[aá]g\.?)\s+\d+(?:\s*(?:of|de|/)\s*\d+)?\s*$",
    re.IGNORECASE,
)
_INLINE_PAGE_FOOTER_RE = re.compile(
    r"\s+(?:page|p[aá]gina)\s+\d+\s+(?:of|de)\s+\d+\s*$",
    re.IGNORECASE,
)
_TEMPLATE_NOISE_RE = re.compile(
    r"^\s*(?:"
    r"estudiante\s*:.*c[oó]digo.*|"
    r"programa\s*/?\s*grupo\s*:.*fecha.*|"
    r"nombre\s*:.*(?:c[oó]digo|grupo|fecha).*|"
    r"espacio\s+para\s+(?:planteamiento|respuestas?|desarrollo|soluci[oó]n).*|"
    r"_{4,}|-{5,}"
    r")\s*$",
    re.IGNORECASE,
)
_SECTION_HEADER_RE = re.compile(
    r"^\s*(?:"
    r"(?:parte|secci[oó]n|bloque|unidad|fase|punto|actividad|problema|ejercicio|cap[ií]tulo|anexo|ap[eé]ndice)\s+"
    r"(?:[IVXLCDM]+|\d+|[A-Z])\b.*|"
    r"(?:anexo|formulario\s+de\s+referencia|bibliograf[ií]a|referencias|r[uú]brica|criterios\s+de\s+evaluaci[oó]n|entregables)\s*:?.*"
    r")$",
    re.IGNORECASE,
)
_AUX_SECTION_RE = re.compile(
    r"^\s*(?:anexo\b|ap[eé]ndice\b|formulario\s+de\s+referencia\b|bibliograf[ií]a\b|referencias\b)",
    re.IGNORECASE,
)
_ITEM_RE = re.compile(r"^\s*(?:\d{1,2}[.)]|[a-zA-Z]\)|[-•])\s+\S+")


@dataclass(slots=True)
class _ParsedSection:
    title: str
    lines: list[str]
    item_count: int = 0
    is_auxiliary: bool = False


def _extract_pages_from_file(path: Path) -> list[str]:
    if not path.exists() or not path.is_file():
        return []
    ext = path.suffix.lower()
    try:
        if ext == ".pdf":
            import pdfplumber

            pages: list[str] = []
            with pdfplumber.open(path) as pdf:
                for page in pdf.pages[:20]:
                    txt = (page.extract_text() or "").strip()
                    if txt:
                        pages.append(txt)
            return pages
        if ext == ".docx":
            with zipfile.ZipFile(path, "r") as zf:
                xml_bytes = zf.read("word/document.xml")
            root = ET.fromstring(xml_bytes)
            paras: list[str] = []
            for p in root.iter():
                if p.tag.endswith("}p"):
                    joined = "".join(
                        el.text for el in p.iter() if el.tag.endswith("}t") and el.text
                    ).strip()
                    if joined:
                        paras.append(joined)
            return ["\n".join(paras)] if paras else []
        if ext in {".txt", ".md", ".csv", ".rst"}:
            txt = path.read_text(encoding="utf-8", errors="replace").strip()
            return [txt] if txt else []
        if ext in {".png", ".jpg", ".jpeg", ".bmp", ".webp", ".tif", ".tiff"}:
            ocr = PyTesseractOcrAdapter()
            if ocr.is_available():
                txt = ocr.extract_image_text(path).strip()
                return [txt] if txt else []
    except Exception:
        return []
    return []


def _clean_layer1(pages: list[str]) -> list[str]:
    """Capa 1: elimina encabezados/pies repetidos entre paginas y ruido de plantilla."""
    if not pages:
        return []

    # Detectar lineas identicas repetidas en >= 2 paginas (tipicos encabezados/pies de PDF)
    repeated_lines: set[str] = set()
    if len(pages) >= 2:
        page_line_sets: list[set[str]] = []
        for pg in pages:
            norm_lines = {
                _INLINE_PAGE_FOOTER_RE.sub("", re.sub(r"\s+", " ", ln).strip()).strip()
                for ln in pg.splitlines()
                if ln.strip()
            }
            page_line_sets.append(norm_lines)
        counts: Counter[str] = Counter()
        for line_set in page_line_sets:
            for ln in line_set:
                if len(ln) >= 12:
                    counts[ln] += 1
        repeated_lines = {ln for ln, c in counts.items() if c >= 2}

    cleaned: list[str] = []
    for pg in pages:
        for raw_ln in pg.splitlines():
            ln = re.sub(r"\s+", " ", raw_ln).strip()
            if not ln:
                continue
            if _PAGE_NUM_RE.match(ln):
                continue
            ln_no_footer = _INLINE_PAGE_FOOTER_RE.sub("", ln).strip()
            if not ln_no_footer or ln_no_footer in repeated_lines:
                continue
            if _TEMPLATE_NOISE_RE.match(ln_no_footer):
                continue
            cleaned.append(ln_no_footer)
    return cleaned


def _split_sections(lines: list[str]) -> tuple[list[str], list[_ParsedSection]]:
    preamble: list[str] = []
    sections: list[_ParsedSection] = []
    current: _ParsedSection | None = None

    for ln in lines:
        if _SECTION_HEADER_RE.match(ln) and len(ln) <= 160:
            current = _ParsedSection(
                title=ln,
                lines=[],
                item_count=0,
                is_auxiliary=bool(_AUX_SECTION_RE.match(ln)),
            )
            sections.append(current)
            continue

        if current is None:
            preamble.append(ln)
        else:
            current.lines.append(ln)
            if not current.is_auxiliary and _ITEM_RE.match(ln):
                current.item_count += 1

    return preamble, sections


def condense_pages_for_ai(
    pages: list[str],
    *,
    max_chars: int = LOCAL_AI_MAX_DOC_CHARS,
    source_name: str = "",
) -> str:
    """Aplica limpieza Capa 1 + extraccion estructural Capa 2 dentro de `max_chars`."""
    budget = max(400, int(max_chars))
    cleaned_lines = _clean_layer1(pages)
    if not cleaned_lines:
        return ""

    preamble, sections = _split_sections(cleaned_lines)
    main_sections = [s for s in sections if not s.is_auxiliary]
    aux_sections = [s for s in sections if s.is_auxiliary]
    total_items = sum(s.item_count for s in main_sections)
    if not main_sections:
        total_items = sum(1 for ln in cleaned_lines if _ITEM_RE.match(ln))

    header_parts: list[str] = []
    if source_name:
        header_parts.append(f"[Documento adjunto: {source_name}]")
    if main_sections or total_items > 0:
        sec_summary = ", ".join(
            f"{s.title[:55]} ({s.item_count} ítems)" if s.item_count else s.title[:55]
            for s in main_sections[:8]
        )
        summary_line = (
            f"[Estructura detectada: {len(main_sections)} sección(es), {total_items} ejercicio(s)/ítem(s)"
            + (f" · {sec_summary}" if sec_summary else "")
            + "]"
        )
        header_parts.append(summary_line)

    aux_note = (
        "[Anexos/referencias omitidos para ahorrar tokens: "
        + ", ".join(s.title[:60] for s in aux_sections[:4])
        + "]"
        if aux_sections
        else ""
    )

    # Construir cuerpo principal sin secciones auxiliares extensas
    body_blocks: list[str] = []
    if preamble:
        body_blocks.append("\n".join(preamble))
    for sec in main_sections:
        sec_txt = sec.title + ("\n" + "\n".join(sec.lines) if sec.lines else "")
        body_blocks.append(sec_txt)

    full_candidate = "\n\n".join(
        part for part in [*header_parts, *body_blocks, aux_note] if part
    ).strip()

    if len(full_candidate) <= budget:
        return full_candidate

    # Capa 2: distribucion proporcional por seccion para no perder nunca las partes finales
    prefix_txt = "\n".join(header_parts)
    suffix_txt = f"\n{aux_note}" if aux_note else ""
    usable = max(250, budget - len(prefix_txt) - len(suffix_txt) - 20)

    out_chunks: list[str] = []
    if prefix_txt:
        out_chunks.append(prefix_txt)

    if main_sections:
        preamble_budget = min(int(usable * 0.22), 450)
        if preamble:
            pre_txt = "\n".join(preamble)
            out_chunks.append(
                pre_txt[:preamble_budget].rstrip()
                + ("..." if len(pre_txt) > preamble_budget else "")
            )
            rem_budget = max(180, usable - len(out_chunks[-1]) - 8)
        else:
            rem_budget = usable

        per_section = max(140, rem_budget // len(main_sections))
        for sec in main_sections:
            # Priorizar titulo + items numerados (ejercicios concretos) + contexto breve
            item_lines = [ln for ln in sec.lines if _ITEM_RE.match(ln)]
            context_lines = [ln for ln in sec.lines if not _ITEM_RE.match(ln)]
            ordered_lines: list[str] = []
            if context_lines:
                ordered_lines.append(context_lines[0])
            ordered_lines.extend(item_lines)
            if not item_lines:
                ordered_lines.extend(context_lines[1:])

            sec_header = f"{sec.title}" + (f" [{sec.item_count} ítems]" if sec.item_count else "")
            sec_body = "\n".join(ordered_lines)
            sec_combined = f"{sec_header}\n{sec_body}".strip() if sec_body else sec_header
            if len(sec_combined) > per_section:
                sec_combined = sec_combined[: per_section - 3].rstrip() + "..."
            out_chunks.append(sec_combined)
    else:
        raw_body = "\n".join(cleaned_lines)
        out_chunks.append(raw_body[: usable - 3].rstrip() + "...")

    if aux_note:
        out_chunks.append(aux_note)

    final_text = "\n\n".join(out_chunks).strip()
    if len(final_text) > budget:
        final_text = final_text[: budget - 3].rstrip() + "..."
    return final_text


class LayeredDocumentCondenser:
    """Implementacion de condensacion offline por capas para adjuntos de Tasks."""

    def condense_document_for_ai(self, path: Path, *, max_chars: int = LOCAL_AI_MAX_DOC_CHARS) -> str:
        pages = _extract_pages_from_file(path)
        if not pages:
            return ""
        return condense_pages_for_ai(pages, max_chars=max_chars, source_name=path.name)

    def condense_raw_text_for_ai(
        self,
        raw_text: str,
        *,
        max_chars: int = LOCAL_AI_MAX_DOC_CHARS,
        source_name: str = "",
    ) -> str:
        if not raw_text.strip():
            return ""
        return condense_pages_for_ai([raw_text], max_chars=max_chars, source_name=source_name)
