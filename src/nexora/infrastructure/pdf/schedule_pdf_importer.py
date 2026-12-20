"""Parser offline de horarios desde PDF (Academusoft 'Horario Estudiante' y matriz PDF de NEXORA)."""

from __future__ import annotations

import re
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any

import pdfplumber

from nexora.application.dto.schedule_dto import (
    ParsedImportedSession,
    ParsedImportedSubjectGroup,
    ParsedSchedulePdfDocument,
)
from nexora.domain.exceptions.errors import DomainValidationError
from nexora.infrastructure.pdf.normalizers import (
    normalize_location,
    normalize_teacher_name,
    normalize_whitespace,
    parse_time_range,
    strip_accents,
)

_DAY_HEADER_MAP: dict[str, int] = {
    "LUNES": 1,
    "MARTES": 2,
    "MIERCOLES": 3,
    "JUEVES": 4,
    "VIERNES": 5,
    "SABADO": 6,
    "DOMINGO": 7,
}

_TIME_RANGE_LINE_RE = re.compile(r"(\d{1,2}:\d{2})\s*[-–]\s*(\d{1,2}:\d{2})")
_SUBJECT_CODE_RE = re.compile(r"^[A-Z]{2,5}\d{2,4}[A-Z0-9]?$")
_GROUP_LINE_RE = re.compile(r"Grupo\s*:\s*([A-Za-z0-9\-_ÁÉÍÓÚÑáéíóúñ]+)", re.IGNORECASE)
_TEACHER_ID_ONLY_RE = re.compile(r"^\d{6,11}$")
_TEACHER_LIST_ROW_RE = re.compile(r"^(\d{6,11})\s+(.+)$")
_NEXORA_PERIOD_RE = re.compile(r"Periodo\s+(\d{4}-[12])", re.IGNORECASE)
_NEXORA_TITLE_RE = re.compile(r"Horario\s+Acad[eé]mico\s*[·\-]\s*(.+)$", re.IGNORECASE)
_REPORT_DATE_RE = re.compile(r"Fecha\s+del\s+Reporte\s+(\d{2})-(\d{2})-(\d{4})", re.IGNORECASE)


def _norm_upper(text: str) -> str:
    return strip_accents(normalize_whitespace(text)).upper()


def _words_to_lines(words: list[dict[str, Any]], y_tol: float = 3.2) -> list[tuple[float, float, str]]:
    """Agrupa palabras pdfplumber en lineas ordenadas (top, x0, texto)."""
    if not words:
        return []
    ordered = sorted(words, key=lambda w: (round(float(w["top"]) / y_tol), float(w["x0"])))
    buckets: list[list[dict[str, Any]]] = []
    for w in ordered:
        w_top = float(w["top"])
        if not buckets or abs(w_top - float(buckets[-1][0]["top"])) > y_tol:
            buckets.append([w])
        else:
            buckets[-1].append(w)
    lines: list[tuple[float, float, str]] = []
    for b in buckets:
        b.sort(key=lambda item: float(item["x0"]))
        txt = normalize_whitespace(" ".join(str(item["text"]) for item in b))
        if txt:
            lines.append((float(b[0]["top"]), float(b[0]["x0"]), txt))
    return lines


def _infer_period_from_date(day_str: str, month_str: str, year_str: str) -> str:
    try:
        month = int(month_str)
        year = int(year_str)
        sem = 1 if month <= 6 else 2
        return f"{year}-{sem}"
    except ValueError:
        return ""


class SchedulePdfImporter:
    """Extractor offline para PDFs de 'Horario Estudiante' (Academusoft 4.0) y matrices PDF de NEXORA."""

    def parse_schedule_pdf(self, pdf_path: Path) -> ParsedSchedulePdfDocument:
        if not pdf_path.exists() or not pdf_path.is_file():
            raise DomainValidationError(
                f"El archivo PDF no existe: {pdf_path}",
                code="PDF_NOT_FOUND",
            )

        try:
            pdf_ctx = pdfplumber.open(str(pdf_path))
        except Exception as exc:
            raise DomainValidationError(
                f"El archivo PDF '{pdf_path.name}' está corrupto o no se puede leer: {exc}",
                code="CORRUPT_PDF",
            ) from exc

        with pdf_ctx as pdf:
            if not pdf.pages:
                raise DomainValidationError(
                    "El archivo PDF está vacío y no contiene páginas.",
                    code="PDF_EMPTY",
                )
            pages_text = [p.extract_text() or "" for p in pdf.pages]
            joined_norm = _norm_upper("\n".join(pages_text))

            if len(joined_norm.strip()) < 20:
                raise DomainValidationError(
                    "El archivo PDF es un documento escaneado o sin capa de texto seleccionable. "
                    "Para importar horarios de estudiante utiliza el PDF digital exportado "
                    "directamente desde Academusoft o NEXORA.",
                    code="SCANNED_SCHEDULE_PDF",
                )

            if "HORARIO ESTUDIANTE" in joined_norm or "HORARIO - MATERIA" in joined_norm:
                return self._parse_academusoft_student_schedule(pdf, pages_text, pdf_path)

            if "NEXORA" in joined_norm and (
                "HORARIO ACADEMICO" in joined_norm
                or "RESUMEN DE ASIGNATURAS" in joined_norm
                or ("HORA" in joined_norm and "LUNES" in joined_norm)
            ):
                return self._parse_nexora_matrix_schedule(pdf, pages_text, pdf_path)

        raise DomainValidationError(
            "Formato de PDF no reconocido. Selecciona un PDF de 'Horario Estudiante' "
            "de Academusoft o un horario exportado desde NEXORA.",
            code="UNSUPPORTED_SCHEDULE_PDF",
        )

    # ------------------------------------------------------------------
    # Formato A: Academusoft 4.0 — Horario Estudiante (filas = materias)
    # ------------------------------------------------------------------

    def _parse_academusoft_student_schedule(
        self,
        pdf: Any,
        pages_text: list[str],
        pdf_path: Path,
    ) -> ParsedSchedulePdfDocument:
        full_text = "\n".join(pages_text)
        teachers_by_id: dict[str, str] = {}
        programa = ""
        estudiante_nombre = ""
        periodo_codigo = ""
        warnings: list[str] = []

        # 1. Metadatos de cabecera y Listado de Docentes
        m_date = _REPORT_DATE_RE.search(full_text)
        if m_date:
            periodo_codigo = _infer_period_from_date(
                m_date.group(1), m_date.group(2), m_date.group(3)
            )
        if not periodo_codigo:
            now = datetime.now()
            periodo_codigo = f"{now.year}-{1 if now.month <= 6 else 2}"

        in_teachers_section = False
        raw_lines = [normalize_whitespace(ln) for ln in full_text.splitlines() if ln.strip()]
        for idx, ln in enumerate(raw_lines):
            up = _norm_upper(ln)
            if up.startswith("PROGRAMA") and "NOMBRE DEL ESTUDIANTE" in up and idx + 1 < len(raw_lines):
                # Ejemplo: INGENIERIA DE SISTEMAS JOSÉ DAVID LIMA ACUÑA 1065605154
                next_ln = raw_lines[idx + 1]
                m_meta = re.match(r"^(.+?)\s+(\d{6,12})$", next_ln)
                if m_meta:
                    programa = m_meta.group(1).strip()
            if "LISTADO DE DOCENTES" in up:
                in_teachers_section = True
                continue
            if "LISTADO DE RECURSOS FISICOS" in up or "HORARIO - MATERIA" in up:
                in_teachers_section = False
                continue
            if in_teachers_section:
                m_doc = _TEACHER_LIST_ROW_RE.match(ln)
                if m_doc:
                    teachers_by_id[m_doc.group(1).strip()] = normalize_teacher_name(m_doc.group(2))

        # 2. Localizar columnas (Materia | Lunes..Domingo) en la pagina donde aparece 'Horario - Materia'
        col_bounds: list[tuple[str, float, float]] = []
        matrix_started = False
        stop_parsing = False
        parsed_groups: list[ParsedImportedSubjectGroup] = []

        for page in pdf.pages:
            if stop_parsing:
                break
            words = page.extract_words(keep_blank_chars=False, use_text_flow=False) or []
            if not words:
                continue
            page_w = float(page.width)

            # Detectar si en esta pagina aparece el corte 'Listado de materias sin matricular'
            stop_y: float | None = None
            page_lines = _words_to_lines(words)
            for top_y, _x0, txt in page_lines:
                up = _norm_upper(txt)
                if "LISTADO DE MATERIAS SIN MATRICULAR" in up:
                    stop_y = top_y - 4.0
                    stop_parsing = True
                    break

            start_y = 0.0
            if not matrix_started:
                # Buscar fila de encabezados: Materia | Lunes | Martes | ... | Domingo
                header_words: dict[str, tuple[float, float, float]] = {}
                for w in words:
                    wt = _norm_upper(str(w["text"]))
                    if wt == "MATERIA" or wt in _DAY_HEADER_MAP:
                        w_top = float(w["top"])
                        # Preferir la aparicion despues de 'HORARIO - MATERIA'
                        if wt == "MATERIA":
                            header_words["MATERIA"] = (w_top, float(w["x0"]), float(w["x1"]))
                        elif "MATERIA" in header_words and abs(w_top - header_words["MATERIA"][0]) <= 12.0:
                            header_words[wt] = (w_top, float(w["x0"]), float(w["x1"]))

                if "MATERIA" in header_words and len(header_words) >= 6:
                    matrix_started = True
                    header_y = header_words["MATERIA"][0]
                    start_y = header_y + 10.0
                    ordered_hdrs = sorted(
                        header_words.items(),
                        key=lambda kv: (kv[1][1] + kv[1][2]) / 2.0,
                    )
                    centers = [(k, (v[1] + v[2]) / 2.0, v[1], v[2]) for k, v in ordered_hdrs]
                    col_bounds = []
                    for i, (k, cx, x0, _x1) in enumerate(centers):
                        left = 0.0 if i == 0 else (centers[i - 1][1] + cx) / 2.0
                        # Ajustar el borde entre MATERIA y LUNES para dar espacio al nombre largo de asignatura
                        if i == 1 and centers[0][0] == "MATERIA":
                            left = min(left, x0 - 16.0)
                        right = page_w if i == len(centers) - 1 else (cx + centers[i + 1][1]) / 2.0
                        if i == 0 and len(centers) > 1:
                            right = min(right, centers[1][2] - 16.0)
                        col_bounds.append((k, left, right))
                else:
                    continue

            if not matrix_started or not col_bounds:
                continue

            # Filtrar palabras dentro de la region de la matriz de esta pagina
            mat_words: list[dict[str, Any]] = []
            for w in words:
                w_top = float(w["top"])
                if w_top < start_y:
                    continue
                if stop_y is not None and w_top >= stop_y:
                    continue
                wt_norm = _norm_upper(str(w["text"]))
                if wt_norm in {"PAG.", "PAG"} or wt_norm.startswith("PAG."):
                    continue
                mat_words.append(w)

            if not mat_words:
                continue

            materia_right = col_bounds[0][2]
            materia_words = [
                w for w in mat_words if (float(w["x0"]) + float(w["x1"])) / 2.0 < materia_right
            ]
            day_words = [
                w for w in mat_words if (float(w["x0"]) + float(w["x1"])) / 2.0 >= materia_right
            ]

            # Segmentar filas de asignaturas a partir de la columna 'Materia'
            materia_lines = _words_to_lines(materia_words, y_tol=3.0)
            row_anchors: list[tuple[float, float, str, str, str]] = []
            cur_code = ""
            cur_top = 0.0
            cur_bottom = 0.0
            cur_name_parts: list[str] = []
            cur_group = ""

            def _flush_subject_row(
                anchors: list[tuple[float, float, str, str, str]],
            ) -> None:
                nonlocal cur_code, cur_top, cur_bottom, cur_name_parts, cur_group
                if cur_code:
                    grp_code = cur_group or "01-CAMPUS"
                    name_clean = normalize_whitespace(" ".join(cur_name_parts)) or cur_code
                    anchors.append((cur_top, cur_bottom, cur_code, name_clean, grp_code))
                cur_code = ""
                cur_top = 0.0
                cur_bottom = 0.0
                cur_name_parts = []
                cur_group = ""

            for top_y, _x0, txt in materia_lines:
                tokens = txt.split()
                first_tok = tokens[0].upper() if tokens else ""
                m_grp = _GROUP_LINE_RE.search(txt)
                if _SUBJECT_CODE_RE.match(first_tok) and not cur_code:
                    cur_code = first_tok
                    cur_top = top_y
                    cur_bottom = top_y
                    rest = normalize_whitespace(txt[len(first_tok) :])
                    if rest:
                        cur_name_parts.append(rest)
                elif _SUBJECT_CODE_RE.match(first_tok) and cur_code:
                    _flush_subject_row(row_anchors)
                    cur_code = first_tok
                    cur_top = top_y
                    cur_bottom = top_y
                    rest = normalize_whitespace(txt[len(first_tok) :])
                    if rest:
                        cur_name_parts.append(rest)
                elif cur_code:
                    cur_bottom = max(cur_bottom, top_y)
                    if m_grp:
                        before_grp = normalize_whitespace(txt[: m_grp.start()])
                        if before_grp:
                            cur_name_parts.append(before_grp)
                        cur_group = m_grp.group(1).strip().upper()
                        _flush_subject_row(row_anchors)
                    else:
                        cur_name_parts.append(txt)

            _flush_subject_row(row_anchors)

            # Calcular bandas verticales [band_top, band_bottom) para cada fila de asignatura
            for idx, (r_top, r_bot, subj_code, subj_name, grp_code) in enumerate(row_anchors):
                band_top = (
                    max(start_y, r_top - 10.0)
                    if idx == 0
                    else (row_anchors[idx - 1][1] + r_top) / 2.0
                )
                band_bot = (
                    (stop_y if stop_y is not None else float(page.height))
                    if idx == len(row_anchors) - 1
                    else (r_bot + row_anchors[idx + 1][0]) / 2.0
                )

                sessions_for_row: list[ParsedImportedSession] = []
                for col_name, c_left, c_right in col_bounds[1:]:
                    day_num = _DAY_HEADER_MAP.get(col_name)
                    if day_num is None:
                        continue
                    cell_words = [
                        w
                        for w in day_words
                        if band_top <= float(w["top"]) < band_bot
                        and c_left <= (float(w["x0"]) + float(w["x1"])) / 2.0 < c_right
                    ]
                    if not cell_words:
                        continue
                    cell_lines = [txt for _ty, _x0, txt in _words_to_lines(cell_words, y_tol=3.0)]
                    sessions_for_row.extend(
                        self._parse_academusoft_cell_sessions(
                            day_num, cell_lines, teachers_by_id
                        )
                    )

                if sessions_for_row:
                    parsed_groups.append(
                        ParsedImportedSubjectGroup(
                            asignatura_codigo=subj_code,
                            asignatura_nombre=subj_name,
                            codigo_canonico=grp_code,
                            sesiones=tuple(sessions_for_row),
                        )
                    )
                else:
                    warnings.append(
                        f"{subj_name} ({subj_code}) G{grp_code}: sin sesiones detectadas."
                    )

        if not parsed_groups:
            raise DomainValidationError(
                "No se detectaron asignaturas con sesiones horarias en el PDF de Academusoft.",
                code="PDF_NO_SESSIONS",
            )

        titulo = f"Horario {periodo_codigo} (Importado Academusoft)"
        return ParsedSchedulePdfDocument(
            source_format="academusoft_student_schedule",
            titulo_sugerido=titulo,
            programa=programa,
            periodo_codigo=periodo_codigo,
            estudiante_nombre=estudiante_nombre,
            grupos=tuple(parsed_groups),
            warnings=tuple(warnings),
        )

    @staticmethod
    def _parse_academusoft_cell_sessions(
        day_num: int,
        cell_lines: list[str],
        teachers_by_id: dict[str, str],
    ) -> list[ParsedImportedSession]:
        """Parsea 1..N bloques (HH:MM-HH:MM + aula + cedula docente) dentro de una celda de dia."""
        blocks: list[list[str]] = []
        for ln in cell_lines:
            if _TIME_RANGE_LINE_RE.search(ln):
                blocks.append([ln])
            elif blocks:
                blocks[-1].append(ln)

        out: list[ParsedImportedSession] = []
        for blk in blocks:
            m_time = _TIME_RANGE_LINE_RE.search(blk[0])
            if not m_time:
                continue
            parsed_tr = parse_time_range(f"{m_time.group(1)}-{m_time.group(2)}")
            if parsed_tr is None:
                continue
            ini_min, fin_min = parsed_tr.start_min, parsed_tr.end_min

            doc_id = ""
            doc_name = ""
            room_parts: list[str] = []
            for extra in blk[1:]:
                clean = normalize_whitespace(extra)
                up = _norm_upper(clean)
                if not clean:
                    continue
                if _TEACHER_ID_ONLY_RE.match(clean):
                    doc_id = clean
                    doc_name = teachers_by_id.get(doc_id, "")
                elif up in {"DO", "NDOC"}:
                    doc_id = ""
                    doc_name = ""
                elif up in {"RE", "NREF"}:
                    room_parts = ["NREF"]
                else:
                    room_parts.append(clean)

            raw_room = normalize_whitespace(" ".join(room_parts)) or "NREF"
            room_canon, _zone, _is_nref = normalize_location(raw_room)
            out.append(
                ParsedImportedSession(
                    dia_semana=day_num,
                    hora_inicio_min=ini_min,
                    hora_fin_min=fin_min,
                    ubicacion_nombre=room_canon,
                    docente_identificacion=doc_id,
                    docente_nombre=doc_name,
                )
            )
        return out

    # ------------------------------------------------------------------
    # Formato B: PDF Matriz Semanal exportado por NEXORA (ReportLab)
    # ------------------------------------------------------------------

    def _parse_nexora_matrix_schedule(
        self,
        pdf: Any,
        pages_text: list[str],
        pdf_path: Path,
    ) -> ParsedSchedulePdfDocument:
        full_text = "\n".join(pages_text)
        m_period = _NEXORA_PERIOD_RE.search(full_text)
        periodo_codigo = m_period.group(1) if m_period else ""
        if not periodo_codigo:
            now = datetime.now()
            periodo_codigo = f"{now.year}-{1 if now.month <= 6 else 2}"

        titulo = f"Horario {periodo_codigo} (Importado PDF NEXORA)"
        for ln in full_text.splitlines():
            m_title = _NEXORA_TITLE_RE.search(ln.strip())
            if m_title:
                titulo = normalize_whitespace(m_title.group(1))
                break

        # 1. Leer tabla de resumen (pagina 2+) para nombres completos y docentes completos
        summary_meta: dict[str, tuple[str, str, str]] = {}  # code -> (nombre, grupo, docente)
        for page in pdf.pages:
            tables = page.extract_tables() or []
            for tbl in tables:
                if not tbl or not tbl[0]:
                    continue
                hdrs = [_norm_upper(str(c or "")) for c in tbl[0]]
                if "CODIGO" in hdrs and "ASIGNATURA" in hdrs and "GRUPO" in hdrs:
                    idx_code = hdrs.index("CODIGO")
                    idx_name = hdrs.index("ASIGNATURA")
                    idx_grp = hdrs.index("GRUPO")
                    idx_doc = hdrs.index("DOCENTE") if "DOCENTE" in hdrs else -1
                    for row in tbl[1:]:
                        if not row or len(row) <= max(idx_code, idx_name, idx_grp):
                            continue
                        c = normalize_whitespace(str(row[idx_code] or "")).upper()
                        n = normalize_whitespace(str(row[idx_name] or ""))
                        g = normalize_whitespace(str(row[idx_grp] or "")).upper()
                        d = (
                            normalize_whitespace(str(row[idx_doc] or ""))
                            if idx_doc >= 0 and idx_doc < len(row)
                            else ""
                        )
                        if c and g:
                            summary_meta[c] = (n or c, g, d)

        # 2. Leer sesiones desde la matriz semanal (pagina 1)
        sessions_by_key: dict[tuple[str, str], list[ParsedImportedSession]] = defaultdict(list)
        names_by_code: dict[str, str] = {c: meta[0] for c, meta in summary_meta.items()}
        seen_session_dedup: set[tuple[str, str, int, int, int]] = set()

        for page in pdf.pages:
            words = page.extract_words(keep_blank_chars=False, use_text_flow=False) or []
            header_cols: dict[str, tuple[float, float, float]] = {}
            for w in words:
                wt = _norm_upper(str(w["text"]))
                if wt == "HORA" or wt in _DAY_HEADER_MAP:
                    w_top = float(w["top"])
                    if wt == "HORA":
                        header_cols["HORA"] = (w_top, float(w["x0"]), float(w["x1"]))
                    elif "HORA" in header_cols and abs(w_top - header_cols["HORA"][0]) <= 12.0:
                        header_cols[wt] = (w_top, float(w["x0"]), float(w["x1"]))

            if "HORA" not in header_cols or len(header_cols) < 2:
                continue

            header_y = header_cols["HORA"][0]
            ordered = sorted(header_cols.items(), key=lambda kv: (kv[1][1] + kv[1][2]) / 2.0)
            centers = [(k, (v[1] + v[2]) / 2.0) for k, v in ordered]
            col_ranges: list[tuple[str, float, float]] = []
            for i, (k, cx) in enumerate(centers):
                left = 0.0 if i == 0 else (centers[i - 1][1] + cx) / 2.0
                right = float(page.width) if i == len(centers) - 1 else (cx + centers[i + 1][1]) / 2.0
                col_ranges.append((k, left, right))

            body_words = [
                w
                for w in words
                if float(w["top"]) > header_y + 10.0 and float(w["top"]) < float(page.height) - 42.0
            ]

            for col_name, c_left, c_right in col_ranges[1:]:
                day_num = _DAY_HEADER_MAP.get(col_name)
                if day_num is None:
                    continue
                c_words = [
                    w
                    for w in body_words
                    if c_left <= (float(w["x0"]) + float(w["x1"])) / 2.0 < c_right
                ]
                c_lines = [txt for _ty, _x0, txt in _words_to_lines(c_words, y_tol=3.0)]
                # Cada tarjeta NEXORA tiene:
                #   "CODE · Nombre..."
                #   "HH:MM - HH:MM | G01-CAMPUS"
                #   "Ubicacion"
                #   "Docente"
                for i, ln in enumerate(c_lines):
                    m_time_grp = re.search(
                        r"(\d{2}:\d{2})\s*[-–]\s*(\d{2}:\d{2})\s*\|\s*G([A-Za-z0-9\-_]+)",
                        ln,
                    )
                    if not m_time_grp:
                        continue
                    tr = parse_time_range(f"{m_time_grp.group(1)}-{m_time_grp.group(2)}")
                    if tr is None:
                        continue
                    ini_min, fin_min = tr.start_min, tr.end_min
                    grp_code = m_time_grp.group(3).strip().upper()

                    # Buscar codigo y nombre en las 1-2 lineas anteriores
                    subj_code = ""
                    subj_name = ""
                    for back in range(1, min(4, i + 1)):
                        prev_ln = c_lines[i - back]
                        m_subj = re.match(r"^([A-Z0-9]{3,10})\s*[·\-]\s*(.+)$", prev_ln)
                        if m_subj:
                            subj_code = m_subj.group(1).strip().upper()
                            subj_name = m_subj.group(2).strip().rstrip("…")
                            break
                    if not subj_code:
                        continue

                    if subj_code in summary_meta:
                        full_name, sum_grp, sum_doc = summary_meta[subj_code]
                        names_by_code[subj_code] = full_name
                        grp_code = sum_grp or grp_code
                    else:
                        names_by_code.setdefault(subj_code, subj_name or subj_code)
                        sum_doc = ""

                    room_raw = "NREF"
                    doc_name = sum_doc
                    if i + 1 < len(c_lines) and not _TIME_RANGE_LINE_RE.search(c_lines[i + 1]):
                        cand_room = c_lines[i + 1]
                        if not re.match(r"^[A-Z0-9]{3,10}\s*·", cand_room):
                            room_raw = cand_room.split("·")[0].replace("(Manual)", "").replace("(Inf.)", "").strip()
                    if not doc_name and i + 2 < len(c_lines) and not _TIME_RANGE_LINE_RE.search(c_lines[i + 2]):
                        cand_doc = c_lines[i + 2]
                        if not re.match(r"^[A-Z0-9]{3,10}\s*·", cand_doc):
                            doc_name = cand_doc.replace("(Manual)", "").replace("(Inf.)", "").strip()
                            if _norm_upper(doc_name) == "NDOC":
                                doc_name = ""

                    dedup_key = (subj_code, grp_code, day_num, ini_min, fin_min)
                    if dedup_key in seen_session_dedup:
                        continue
                    seen_session_dedup.add(dedup_key)

                    room_canon, _z, _is_nref = normalize_location(room_raw)
                    sessions_by_key[(subj_code, grp_code)].append(
                        ParsedImportedSession(
                            dia_semana=day_num,
                            hora_inicio_min=ini_min,
                            hora_fin_min=fin_min,
                            ubicacion_nombre=room_canon,
                            docente_identificacion="",
                            docente_nombre=doc_name if _norm_upper(doc_name) != "NDOC" else "",
                        )
                    )

        parsed_groups = [
            ParsedImportedSubjectGroup(
                asignatura_codigo=code,
                asignatura_nombre=names_by_code.get(code, code),
                codigo_canonico=grp_code,
                sesiones=tuple(
                    sorted(ses_list, key=lambda s: (s.dia_semana, s.hora_inicio_min, s.hora_fin_min))
                ),
            )
            for (code, grp_code), ses_list in sorted(sessions_by_key.items())
        ]

        if not parsed_groups:
            raise DomainValidationError(
                "No se pudieron extraer sesiones de clase desde el PDF de NEXORA.",
                code="PDF_NO_SESSIONS",
            )

        return ParsedSchedulePdfDocument(
            source_format="nexora_schedule_matrix",
            titulo_sugerido=titulo,
            programa="",
            periodo_codigo=periodo_codigo,
            grupos=tuple(parsed_groups),
            warnings=(),
        )
