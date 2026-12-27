"""Extractor 2D por coordenadas para reportes PDF de Academusoft 4.0 (UPC).

Caracteristicas clave basadas en auditoria empirica de los 4 PDF reales (60 paginas):
- Agrupacion de spans en orden nativo del stream PDF (resuelve colisiones horizontales como ING302).
- Calibracion dinamica de 7 columnas semanales persistentes entre paginas.
- Maquina de estados por columna con costura cross-page (preserva tarjetas partidas entre paginas).
- Soporte de co-docencia (0 = NDOC, 1 o N cedulas consecutivas por bloque).
- Normalizacion de horas (:59 -> :00, preservando :39 con alerta), aulas/sedes y grupos.
"""

from __future__ import annotations

import hashlib
import logging
import re
from collections import Counter
from pathlib import Path
from typing import Any

from nexora.application.ports.ocr_port import OcrPort, OcrWordBox
from nexora.domain.entities.academic import compute_session_fingerprint
from nexora.domain.entities.ingestion import (
    ImportWarning,
    ParsedOfferDocument,
    ParsedSessionCard,
    ParsedSubjectOffer,
    ParsedTeacherEntry,
)
from nexora.domain.enums.domain_enums import ExtractionMethod
from nexora.domain.exceptions.errors import DomainValidationError
from nexora.infrastructure.pdf.column_calibrator import (
    DAY_NAMES,
    DEFAULT_COLUMN_BOUNDS,
    ColumnCalibration,
    TextSpan,
    calibrate_columns_from_page,
    calibrate_columns_from_spans,
    extract_stream_spans,
)
from nexora.infrastructure.pdf.normalizers import (
    DATE_DMY_RE,
    TIME_RANGE_RE,
    classify_group,
    normalize_location,
    normalize_teacher_name,
    normalize_whitespace,
    parse_academusoft_date,
    parse_period_code,
    parse_time_range,
    strip_accents,
)

logger = logging.getLogger(__name__)

SUBJECT_BAND_RE = re.compile(
    r"^([A-Z0-9]{3,10})\s*-\s*(.+?)\s*-\s*Estado\s*:\s*([A-ZÁÉÍÓÚÑ]+)$",
    re.IGNORECASE,
)
GROUP_START_RE = re.compile(r"^Grupo\s*:", re.IGNORECASE)
TEACHER_ID_RE = re.compile(r"^\d{6,11}$")
TEACHER_ROW_RE = re.compile(r"^(\d{6,11})\s+(.+)$")
REPORT_TS_RE = re.compile(r"Fecha del Reporte\s+(\d{2}-\d{2}-\d{4}\s+\d{2}:\d{2}:\d{2})")
CHROME_IGNORE_PREFIXES = (
    "FECHA DEL REPORTE",
    "ACADEMICO - ACADEMUSOFT",
    "CONSULTAR HORARIO POR PROGRAMA",
    "NREF :::",
    "PAG.",
    "PÃ¡G.",
    "PA¡G.",
)


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _is_chrome_text(text: str) -> bool:
    norm = strip_accents(text).upper().strip()
    if not norm:
        return True
    if "PÃ" in text or norm.startswith("PAG") or norm == "PÁG.":
        return True
    if any(norm.startswith(prefix) for prefix in CHROME_IGNORE_PREFIXES):
        return True
    return norm in DAY_NAMES


_OCR_BORDER_NOISE = frozenset({"|", "¦", "—", "–", "_", "||", "]", "["})


def _group_ocr_words_to_spans(
    ocr_words: list[OcrWordBox],
    page_number: int,
    *,
    y_center_tol: float = 3.5,
    max_word_gap: float = 6.5,
) -> list[TextSpan]:
    """Agrupa palabras individuales de Tesseract en spans de frase por linea visual y proximidad X.

    Resuelve dos diferencias reales entre OCR (cajas por palabra) y PDF vectorial (cajas por frase):
    1. Caracteres centrados ('-', ':') tienen `top` desplazado ~4 pt respecto a mayusculas, pero
       comparten centro vertical (`y_center`) con la misma linea.
    2. Palabras adyacentes dentro de una misma frase/celda tienen separacion horizontal <= 6.5 pt,
       mientras que columnas distintas de Academusoft se separan > 11 pt; se filtran artefactos
       de bordes de tabla ('|', '—') que podrian puentear columnas vecinas.
    """
    filtered_words = [
        w for w in ocr_words if w.text.strip() and w.text.strip() not in _OCR_BORDER_NOISE
    ]
    if not filtered_words:
        return []

    ordered = sorted(filtered_words, key=lambda w: ((w.top + w.bottom) / 2.0, w.x0))
    visual_rows: list[list[OcrWordBox]] = []
    row_centers: list[float] = []
    for word in ordered:
        wc = (word.top + word.bottom) / 2.0
        if visual_rows and abs(wc - row_centers[-1]) <= y_center_tol:
            visual_rows[-1].append(word)
            # Promedio incremental del centro vertical de la linea visual
            n = len(visual_rows[-1])
            row_centers[-1] = ((row_centers[-1] * (n - 1)) + wc) / n
        else:
            visual_rows.append([word])
            row_centers.append(wc)

    spans: list[TextSpan] = []
    for row in visual_rows:
        row.sort(key=lambda w: w.x0)
        cur_words: list[OcrWordBox] = [row[0]]
        for w in row[1:]:
            prev = cur_words[-1]
            gap = w.x0 - prev.x1
            starts_new_group = (
                w.text.strip().lower().startswith("grupo")
                and any(item.text.strip().lower().startswith("grupo") for item in cur_words)
            )
            if gap <= max_word_gap and not starts_new_group:
                cur_words.append(w)
            else:
                spans.append(
                    TextSpan(
                        text=normalize_whitespace(" ".join(item.text for item in cur_words)),
                        x0=min(item.x0 for item in cur_words),
                        x1=max(item.x1 for item in cur_words),
                        top=min(item.top for item in cur_words),
                        bottom=max(item.bottom for item in cur_words),
                        page_number=page_number,
                    )
                )
                cur_words = [w]
        spans.append(
            TextSpan(
                text=normalize_whitespace(" ".join(item.text for item in cur_words)),
                x0=min(item.x0 for item in cur_words),
                x1=max(item.x1 for item in cur_words),
                top=min(item.top for item in cur_words),
                bottom=max(item.bottom for item in cur_words),
                page_number=page_number,
            )
        )
    return spans


def _merge_line_spans_horizontal(spans: list[TextSpan], y_tol: float = 2.8) -> list[list[TextSpan]]:
    """Agrupa spans en filas horizontales (por coordenada top) ordenadas de arriba hacia abajo."""
    if not spans:
        return []
    ordered = sorted(spans, key=lambda s: (round(s.top, 1), s.x0))
    rows: list[list[TextSpan]] = []
    for sp in ordered:
        if rows and abs(sp.top - rows[-1][0].top) <= y_tol:
            rows[-1].append(sp)
        else:
            rows.append([sp])
    for row in rows:
        row.sort(key=lambda s: s.x0)
    return rows


class AcademusoftParser:
    """Implementacion de `PdfExtractorPort` sobre `pdfplumber` + calibracion 2D."""

    def __init__(self, ocr_adapter: OcrPort | None = None) -> None:
        self._ocr = ocr_adapter

    def extract_academusoft_offer(self, pdf_path: Path) -> ParsedOfferDocument:
        if not pdf_path.exists():
            raise FileNotFoundError(f"No se encontro el archivo PDF: {pdf_path}")

        sha256 = _sha256_file(pdf_path)
        warnings: list[ImportWarning] = []

        import pdfplumber

        try:
            pdf_ctx = pdfplumber.open(pdf_path)
        except Exception as exc:
            raise DomainValidationError(
                f"El archivo PDF '{pdf_path.name}' está corrupto o no se puede leer: {exc}",
                code="CORRUPT_PDF",
            ) from exc

        with pdf_ctx as pdf:
            total_pages = len(pdf.pages)
            if total_pages == 0:
                raise DomainValidationError(
                    f"El PDF '{pdf_path.name}' está vacío y no contiene páginas.",
                    code="PDF_EMPTY",
                )

            # 1. Pre-verificacion de densidad textual por pagina
            text_pages = sum(1 for pg in pdf.pages if len(pg.chars) >= 20)
            ratio = text_pages / total_pages
            extraction_method = ExtractionMethod.VECTORIAL
            if ratio < 0.95:
                if self._ocr is not None and self._ocr.is_available():
                    extraction_method = (
                        ExtractionMethod.HIBRIDO if text_pages > 0 else ExtractionMethod.OCR
                    )
                    warnings.append(
                        ImportWarning(
                            code="OCR_FALLBACK_USED",
                            message=(
                                f"Se detectaron paginas sin capa textual ({text_pages}/{total_pages}); "
                                "se habilito OCR de respaldo."
                            ),
                        )
                    )
                else:
                    warnings.append(
                        ImportWarning(
                            code="SCANNED_PDF_NO_OCR",
                            message=(
                                "El PDF contiene paginas escaneadas sin texto y el extra opcional "
                                "OCR (`requirements-ocr.txt` + Tesseract) no esta instalado."
                            ),
                        )
                    )

            page_spans_cache: dict[int, list[TextSpan]] = {}

            def _get_page_spans(p_idx_inner: int, pg: Any) -> list[TextSpan]:
                cached = page_spans_cache.get(p_idx_inner)
                if cached is None:
                    cached = self._extract_page_spans_with_ocr_if_needed(
                        pdf_path, pg, p_idx_inner, p_idx_inner + 1, warnings
                    )
                    page_spans_cache[p_idx_inner] = cached
                return cached

            # 2. Metadatos de cabecera en pagina 1 (vectorial o OCR de respaldo - HALLAZGO-11)
            p1_spans = _get_page_spans(0, pdf.pages[0]) if len(pdf.pages[0].chars) < 20 else None
            meta = self._extract_metadata(pdf.pages[0], ocr_spans=p1_spans)

            # 3. Calibracion de columnas y extraccion de Listado de Docentes (paginas iniciales)
            calibration: ColumnCalibration | None = None
            teachers_map: dict[str, str] = {}
            in_teacher_section = False

            for p_idx, page in enumerate(pdf.pages):
                page_no = p_idx + 1
                is_scanned_page = len(page.chars) < 20
                ocr_page_spans = _get_page_spans(p_idx, page) if is_scanned_page else None
                cal = (
                    calibrate_columns_from_spans(
                        ocr_page_spans or [],
                        page_no,
                        float(page.width),
                        card_rects=getattr(page, "rects", ()),
                    )
                    if is_scanned_page
                    else calibrate_columns_from_page(page, page_no)
                )
                if cal is not None:
                    # Extraer ultimas filas de docentes antes de la barra de dias en esta pagina
                    self._collect_teachers_from_page(
                        page,
                        teachers_map,
                        max_top=cal.header_bottom - 18.0,
                        already_in_section=in_teacher_section,
                        ocr_spans=ocr_page_spans,
                    )
                    calibration = cal
                    break
                in_teacher_section = self._collect_teachers_from_page(
                    page,
                    teachers_map,
                    max_top=float(page.height) - 45.0,
                    already_in_section=in_teacher_section,
                    ocr_spans=ocr_page_spans,
                )

            if calibration is None:
                warnings.append(
                    ImportWarning(
                        code="DEFAULT_COLUMN_CALIBRATION",
                        message=(
                            "No se detecto la barra de encabezados Lunes..Domingo; "
                            "se aplico calibracion por defecto Academusoft."
                        ),
                    )
                )
                calibration = ColumnCalibration(
                    bounds=DEFAULT_COLUMN_BOUNDS,
                    table_left=64.0,
                    table_right=778.0,
                    header_page=1,
                    header_bottom=237.0,
                )

            # 4. Maquina de estados por columna con costura cross-page
            subjects_by_code: dict[str, ParsedSubjectOffer] = {}
            subjects_order: list[str] = []
            active_subject: ParsedSubjectOffer | None = None
            column_buffers: list[list[TextSpan]] = [[] for _ in range(7)]

            def _flush_all_columns() -> None:
                if active_subject is None:
                    for buf in column_buffers:
                        buf.clear()
                    return
                for col_idx in range(7):
                    if column_buffers[col_idx]:
                        cards = self._parse_column_cards(
                            active_subject=active_subject,
                            day_of_week=col_idx + 1,
                            spans=column_buffers[col_idx],
                            teachers_map=teachers_map,
                            warnings=warnings,
                        )
                        active_subject.sessions.extend(cards)
                        column_buffers[col_idx].clear()

            for p_idx in range(calibration.header_page - 1, total_pages):
                page = pdf.pages[p_idx]
                page_no = p_idx + 1
                min_top = calibration.header_bottom if page_no == calibration.header_page else 32.0
                max_top = float(page.height) - 42.0

                page_spans = _get_page_spans(p_idx, page)
                body_spans = [
                    sp
                    for sp in page_spans
                    if min_top <= sp.top <= max_top and not _is_chrome_text(sp.text)
                ]

                # Detectar bandas de asignatura ordenadas verticalmente
                subject_bands = self._detect_subject_bands(body_spans, calibration)
                band_span_ids = {id(sp) for _, spans_in_band in subject_bands for sp in spans_in_band}

                # Procesar la pagina por segmentos verticales delimitados por cada banda de asignatura
                non_band_spans = [sp for sp in body_spans if id(sp) not in band_span_ids]

                cursor_y = min_top - 1.0
                for band_match, band_spans in subject_bands:
                    band_top = min(sp.top for sp in band_spans)
                    # 4a. Asignar spans anteriores a esta banda al sujeto activo previo
                    segment_spans = [
                        sp for sp in non_band_spans if cursor_y <= sp.top < band_top - 1.5
                    ]
                    self._append_spans_to_columns(segment_spans, calibration, column_buffers)

                    # 4b. Cerrar el sujeto anterior y activar el nuevo
                    _flush_all_columns()
                    code = band_match[0].strip().upper()
                    name = normalize_whitespace(band_match[1]).upper()
                    state = band_match[2].strip().upper()
                    if code not in subjects_by_code:
                        subj = ParsedSubjectOffer(
                            codigo=code,
                            nombre=name,
                            estado=state,
                            es_especial_upc=code in {"UPC08", "UPC09"},
                        )
                        subjects_by_code[code] = subj
                        subjects_order.append(code)
                    active_subject = subjects_by_code[code]
                    cursor_y = max(sp.bottom for sp in band_spans)

                # 4c. Spans restantes debajo de la ultima banda de la pagina (permanecen en buffer cross-page)
                tail_spans = [sp for sp in non_band_spans if sp.top >= cursor_y - 1.0]
                self._append_spans_to_columns(tail_spans, calibration, column_buffers)

            _flush_all_columns()

        # 5. Calcular session_fingerprint determinista (con ordinal si hay duplicados en mismo grupo)
        subjects = [subjects_by_code[code] for code in subjects_order]
        for subj in subjects:
            slot_counter: Counter[tuple[Any, ...]] = Counter()
            for card in subj.sessions:
                key = (
                    card.codigo_canonico,
                    card.day_of_week,
                    card.hora_inicio_min,
                    card.hora_fin_min,
                    card.canonical_location,
                    card.fecha_inicio,
                    card.fecha_fin,
                )
                ordinal = slot_counter[key]
                slot_counter[key] += 1
                card.session_fingerprint = compute_session_fingerprint(
                    dia_semana=card.day_of_week,
                    hora_inicio_min=card.hora_inicio_min,
                    hora_fin_min=card.hora_fin_min,
                    ubicacion_canonica=card.canonical_location,
                    fecha_inicio=card.fecha_inicio,
                    fecha_fin=card.fecha_fin,
                    ordinal=ordinal,
                )

        teachers = [
            ParsedTeacherEntry(identificacion=tid, nombre_completo=name)
            for tid, name in sorted(teachers_map.items())
        ]

        periodo_codigo, anio, semestre = parse_period_code(meta.get("periodo_raw", ""))
        return ParsedOfferDocument(
            file_name=pdf_path.name,
            file_path=str(pdf_path),
            sha256=sha256,
            total_pages=total_pages,
            extraction_method=extraction_method,
            report_timestamp_raw=meta.get("report_timestamp"),
            unidad_regional=meta.get("unidad_regional", ""),
            pensum=meta.get("pensum", ""),
            programa=meta.get("programa", ""),
            periodo_codigo=periodo_codigo,
            anio=anio,
            semestre=semestre,
            metodologia=meta.get("metodologia", ""),
            nivel=meta.get("nivel", ""),
            modalidad=meta.get("modalidad", ""),
            teachers=teachers,
            subjects=subjects,
            warnings=warnings,
        )

    def _extract_page_spans_with_ocr_if_needed(
        self,
        pdf_path: Path,
        page: Any,
        page_index: int,
        page_number: int,
        warnings: list[ImportWarning],
    ) -> list[TextSpan]:
        if len(page.chars) >= 20:
            return extract_stream_spans(page, page_number)
        if self._ocr is None or not self._ocr.is_available():
            return extract_stream_spans(page, page_number)
        try:
            ocr_words = self._ocr.extract_page_words(pdf_path, page_index)
        except Exception as exc:
            logger.warning(
                "Error ejecutando OCR en '%s' (pagina %d): %s",
                pdf_path.name,
                page_number,
                exc,
            )
            warnings.append(
                ImportWarning(
                    code="OCR_EXECUTION_ERROR",
                    message=(
                        f"El motor OCR falló al procesar la página {page_number}: {exc}"
                    ),
                    page=page_number,
                )
            )
            return []
        return _group_ocr_words_to_spans(ocr_words, page_number)

    def _extract_metadata(
        self,
        page1: Any,
        *,
        ocr_spans: list[TextSpan] | None = None,
    ) -> dict[str, str]:
        meta: dict[str, str] = {}
        if ocr_spans is not None:
            top_rows = _merge_line_spans_horizontal(
                [sp for sp in ocr_spans if sp.top < 175.0], y_tol=4.0
            )
            for row in top_rows:
                txt = normalize_whitespace(" ".join(s.text for s in row))
                m_ts = REPORT_TS_RE.search(txt)
                if m_ts:
                    meta["report_timestamp"] = m_ts.group(1)
            spans = [sp for sp in ocr_spans if 90.0 <= sp.top <= 172.0]
        else:
            full_top_lines = [
                ln for ln in page1.extract_text_lines() if float(ln["top"]) < 175.0
            ]
            for ln in full_top_lines:
                txt = normalize_whitespace(ln["text"])
                m_ts = REPORT_TS_RE.search(txt)
                if m_ts:
                    meta["report_timestamp"] = m_ts.group(1)
            spans = [sp for sp in extract_stream_spans(page1, 1) if 90.0 <= sp.top <= 172.0]

        # Extraer celdas por zonas horizontales conocidas del encabezado Academusoft
        rows = _merge_line_spans_horizontal(spans, y_tol=3.0)

        for idx, row in enumerate(rows):
            joined = " ".join(s.text for s in row)
            upper = strip_accents(joined).upper()
            if "UNIDAD REGIONAL" in upper and idx + 1 < len(rows):
                val_row = rows[idx + 1]
                left_vals = [s.text for s in val_row if s.x_center < 520.0]
                right_vals = [s.text for s in val_row if s.x_center >= 520.0]
                meta["unidad_regional"] = normalize_whitespace(" ".join(left_vals))
                meta["pensum"] = normalize_whitespace(" ".join(right_vals))
            elif "PROGRAMA" in upper and "PERIODO" in upper and idx + 1 < len(rows):
                val_row = rows[idx + 1]
                left_vals = [s.text for s in val_row if s.x_center < 520.0]
                right_vals = [s.text for s in val_row if s.x_center >= 520.0]
                prog = normalize_whitespace(" ".join(left_vals)).strip("- ")
                meta["programa"] = prog
                meta["periodo_raw"] = normalize_whitespace(" ".join(right_vals))
            elif "METODOLOGIA" in upper and "MODALIDAD" in upper and idx + 1 < len(rows):
                val_row = rows[idx + 1]
                if len(val_row) >= 3:
                    meta["metodologia"] = val_row[0].text
                    meta["nivel"] = val_row[1].text
                    meta["modalidad"] = " ".join(s.text for s in val_row[2:])
                elif len(val_row) == 1:
                    parts = val_row[0].text.split()
                    if len(parts) >= 3:
                        meta["metodologia"] = parts[0]
                        meta["nivel"] = parts[1]
                        meta["modalidad"] = " ".join(parts[2:])
        return meta

    def _collect_teachers_from_page(
        self,
        page: Any,
        teachers_map: dict[str, str],
        *,
        max_top: float,
        already_in_section: bool,
        ocr_spans: list[TextSpan] | None = None,
    ) -> bool:
        in_section = already_in_section
        lines: list[dict[str, Any]]
        if ocr_spans is not None:
            merged_rows = _merge_line_spans_horizontal(
                [sp for sp in ocr_spans if sp.top <= max_top], y_tol=4.0
            )
            lines = [
                {
                    "top": min(s.top for s in row),
                    "text": normalize_whitespace(" ".join(s.text for s in row)),
                }
                for row in merged_rows
            ]
        else:
            lines = page.extract_text_lines()
        for ln in lines:
            top = float(ln["top"])
            if top > max_top:
                break
            text = normalize_whitespace(ln["text"])
            norm = strip_accents(text).upper()
            if "LISTADO DE DOCENTES" in norm:
                in_section = True
                continue
            if not in_section:
                continue
            if "NREF :::" in norm or "NO SE ENCONTRARON REGISTROS" in norm:
                return False
            if "IDENTIFICACION" in norm and "NOMBRE DEL DOCENTE" in norm:
                continue
            if _is_chrome_text(text):
                continue
            m = TEACHER_ROW_RE.match(text)
            if m:
                tid = m.group(1).strip()
                tname = normalize_teacher_name(m.group(2))
                if tname:
                    teachers_map[tid] = tname
        return in_section

    def _detect_subject_bands(
        self,
        body_spans: list[TextSpan],
        calibration: ColumnCalibration,
    ) -> list[tuple[tuple[str, str, str], list[TextSpan]]]:
        """Detecta encabezados de asignatura centrados que cumplen `COD - NOMBRE - Estado : ACTIVO`."""
        rows = _merge_line_spans_horizontal(body_spans, y_tol=2.5)
        bands: list[tuple[tuple[str, str, str], list[TextSpan]]] = []
        for row in rows:
            joined = normalize_whitespace(" ".join(sp.text for sp in row))
            m = SUBJECT_BAND_RE.match(joined)
            if m:
                # Confirmar que esta centrado sobre la tabla (evita falsos positivos dentro de tarjetas)
                row_center = (row[0].x0 + row[-1].x1) / 2.0
                table_center = (calibration.table_left + calibration.table_right) / 2.0
                if abs(row_center - table_center) <= 120.0:
                    bands.append(((m.group(1), m.group(2), m.group(3)), row))
        bands.sort(key=lambda b: min(sp.top for sp in b[1]))
        return bands

    def _append_spans_to_columns(
        self,
        spans: list[TextSpan],
        calibration: ColumnCalibration,
        column_buffers: list[list[TextSpan]],
    ) -> None:
        # Ordenar por pagina y coordenada Y (y preservar orden horizontal interno)
        ordered = sorted(spans, key=lambda s: (s.page_number, round(s.top, 1), s.x0))
        for sp in ordered:
            col = calibration.column_for_span(sp)
            if col is not None:
                column_buffers[col].append(sp)

    def _parse_column_cards(
        self,
        *,
        active_subject: ParsedSubjectOffer,
        day_of_week: int,
        spans: list[TextSpan],
        teachers_map: dict[str, str],
        warnings: list[ImportWarning],
    ) -> list[ParsedSessionCard]:
        """Segmenta una columna acumulada (posiblemente multipagina) en tarjetas `Grupo : ...`."""
        # Consolidar spans que compartan la misma pagina y misma linea vertical dentro de la columna
        lines: list[TextSpan] = []
        for sp in spans:
            if (
                lines
                and lines[-1].page_number == sp.page_number
                and abs(lines[-1].top - sp.top) <= 2.8
            ):
                prev = lines[-1]
                # Respetar orden izquierda->derecha en la misma linea de la misma columna
                if sp.x0 >= prev.x0:
                    merged_text = normalize_whitespace(f"{prev.text} {sp.text}")
                else:
                    merged_text = normalize_whitespace(f"{sp.text} {prev.text}")
                lines[-1] = TextSpan(
                    text=merged_text,
                    x0=min(prev.x0, sp.x0),
                    x1=max(prev.x1, sp.x1),
                    top=min(prev.top, sp.top),
                    bottom=max(prev.bottom, sp.bottom),
                    page_number=prev.page_number,
                )
            else:
                lines.append(sp)

        # Dividir en bloques cada vez que aparece `Grupo :`
        blocks: list[list[TextSpan]] = []
        for ln in lines:
            if GROUP_START_RE.match(ln.text):
                blocks.append([ln])
            elif blocks:
                blocks[-1].append(ln)
            else:
                warnings.append(
                    ImportWarning(
                        code="ORPHAN_LINE_BEFORE_GROUP",
                        message=f"Linea huerfana ignorada antes de 'Grupo :': {ln.text!r}",
                        page=ln.page_number,
                        subject_code=active_subject.codigo,
                    )
                )

        cards: list[ParsedSessionCard] = []
        for blk in blocks:
            card = self._parse_single_card(
                active_subject=active_subject,
                day_of_week=day_of_week,
                block_lines=blk,
                teachers_map=teachers_map,
                warnings=warnings,
            )
            if card is not None:
                cards.append(card)
        return cards

    def _parse_single_card(
        self,
        *,
        active_subject: ParsedSubjectOffer,
        day_of_week: int,
        block_lines: list[TextSpan],
        teachers_map: dict[str, str],
        warnings: list[ImportWarning],
    ) -> ParsedSessionCard | None:
        raw_texts = [ln.text for ln in block_lines]
        page_start = min(ln.page_number for ln in block_lines)
        page_end = max(ln.page_number for ln in block_lines)
        bbox = {
            "x0": round(min(ln.x0 for ln in block_lines), 1),
            "top": round(block_lines[0].top, 1),
            "x1": round(max(ln.x1 for ln in block_lines), 1),
            "bottom": round(block_lines[-1].bottom, 1),
        }

        # 1. Localizar linea de horario (ancla estructural confiable)
        time_idx: int | None = None
        time_obj = None
        for idx, txt in enumerate(raw_texts):
            if TIME_RANGE_RE.match(normalize_whitespace(txt)):
                parsed_t = parse_time_range(txt)
                if parsed_t is not None:
                    time_idx = idx
                    time_obj = parsed_t
                    break

        if time_idx is None or time_obj is None:
            warnings.append(
                ImportWarning(
                    code="CARD_MISSING_TIME",
                    message=f"Tarjeta sin franja horaria valida: {' | '.join(raw_texts)}",
                    page=page_start,
                    subject_code=active_subject.codigo,
                )
            )
            return None

        # 2. Extraer fechas posteriores al horario
        dates_found = []
        for txt in raw_texts[time_idx + 1 :]:
            if DATE_DMY_RE.match(txt.strip()):
                dt = parse_academusoft_date(txt)
                if dt is not None:
                    dates_found.append(dt)
        fecha_inicio = dates_found[0] if len(dates_found) >= 1 else None
        fecha_fin = dates_found[1] if len(dates_found) >= 2 else fecha_inicio
        if len(dates_found) < 2:
            warnings.append(
                ImportWarning(
                    code="CARD_INCOMPLETE_DATES",
                    message=f"Fechas incompletas en tarjeta ({len(dates_found)} encontradas): {' | '.join(raw_texts)}",
                    page=page_start,
                    subject_code=active_subject.codigo,
                )
            )

        # 3. Analizar lineas anteriores al horario: [header_grupo..., docentes/NDOC..., ubicacion...]
        pre_lines = raw_texts[:time_idx]
        first_teacher_idx: int | None = None
        last_teacher_idx: int | None = None
        teacher_ids: list[str] = []
        tiene_ndoc = False

        for idx, txt in enumerate(pre_lines):
            if idx == 0:
                continue  # linea 0 siempre es `Grupo : ...`
            token = txt.strip().upper()
            if token == "NDOC":
                tiene_ndoc = True
                if first_teacher_idx is None:
                    first_teacher_idx = idx
                last_teacher_idx = idx
            elif TEACHER_ID_RE.match(token):
                teacher_ids.append(token)
                if first_teacher_idx is None:
                    first_teacher_idx = idx
                last_teacher_idx = idx
            elif first_teacher_idx is not None:
                # Una vez terminan las lineas consecutivas de docentes/NDOC, el resto es ubicacion
                break

        if first_teacher_idx is not None and last_teacher_idx is not None:
            group_header_lines = pre_lines[:first_teacher_idx]
            location_lines = pre_lines[last_teacher_idx + 1 :]
        else:
            # Fallback si no aparecio marcador de docente
            group_header_lines = pre_lines[:1]
            location_lines = pre_lines[1:]
            tiene_ndoc = True

        raw_group_header = normalize_whitespace(" ".join(group_header_lines))
        raw_location = normalize_whitespace(" ".join(location_lines)) or "NREF"
        canonical_location, zona_sede, es_nref = normalize_location(raw_location)

        group_cls = classify_group(
            raw_group_header,
            subject_code=active_subject.codigo,
            location_zone=zona_sede,
            location_canonical=canonical_location,
        )

        # Alertas de auditoria relevantes
        if time_obj.is_atypical_end:
            warnings.append(
                ImportWarning(
                    code="ATYPICAL_END_TIME",
                    message=f"Franja horaria atipica detectada: {time_obj.raw_text}",
                    page=page_start,
                    subject_code=active_subject.codigo,
                    group_code=group_cls.codigo_canonico,
                )
            )
        if teachers_map:
            for tid in teacher_ids:
                if tid not in teachers_map:
                    warnings.append(
                        ImportWarning(
                            code="TEACHER_NOT_IN_LISTING",
                            message=(
                                f"Docente {tid} aparece en la grilla pero no en el "
                                "'Listado de Docentes' de este PDF."
                            ),
                            page=page_start,
                            subject_code=active_subject.codigo,
                            group_code=group_cls.codigo_canonico,
                        )
                    )

        return ParsedSessionCard(
            subject_code=active_subject.codigo,
            subject_name=active_subject.nombre,
            subject_state=active_subject.estado,
            day_of_week=day_of_week,
            raw_group_header=raw_group_header,
            numero_grupo=group_cls.numero_grupo,
            etiqueta_sede=group_cls.etiqueta_sede,
            codigo_canonico=group_cls.codigo_canonico,
            categoria_grupo=group_cls.categoria,
            disciplina_detectada=group_cls.disciplina_detectada,
            teacher_identifications=teacher_ids,
            tiene_ndoc=tiene_ndoc or len(teacher_ids) == 0,
            raw_location=raw_location,
            canonical_location=canonical_location,
            zona_sede=zona_sede,
            es_nref=es_nref,
            hora_texto_raw=time_obj.raw_text,
            hora_inicio_min=time_obj.start_min,
            hora_fin_min=time_obj.end_min,
            fecha_inicio=fecha_inicio,
            fecha_fin=fecha_fin,
            page_start=page_start,
            page_end=page_end,
            bbox=bbox,
            raw_text="\n".join(raw_texts),
        )
