"""Calibrador dinamico de las 7 columnas semanales y extractor de spans en orden de stream PDF."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from nexora.infrastructure.pdf.normalizers import normalize_whitespace, strip_accents

DAY_NAMES: tuple[str, ...] = (
    "LUNES",
    "MARTES",
    "MIERCOLES",
    "JUEVES",
    "VIERNES",
    "SABADO",
    "DOMINGO",
)

# Limites calibrados por defecto para paginas Academusoft 842x1190 si faltara el encabezado
DEFAULT_COLUMN_BOUNDS: tuple[tuple[float, float], ...] = (
    (64.0, 164.7),
    (164.7, 264.9),
    (264.9, 378.3),
    (378.3, 478.4),
    (478.4, 578.2),
    (578.2, 678.0),
    (678.0, 778.0),
)


@dataclass(frozen=True, slots=True)
class TextSpan:
    """Fragmento de texto atomico extraido en orden nativo del stream PDF (inmune a colisiones)."""

    text: str
    x0: float
    x1: float
    top: float
    bottom: float
    page_number: int

    @property
    def x_center(self) -> float:
        return (self.x0 + self.x1) / 2.0


@dataclass(frozen=True, slots=True)
class ColumnCalibration:
    """7 intervalos horizontales [left, right] para Lunes..Domingo + marco vertical de tabla."""

    bounds: tuple[tuple[float, float], ...]
    table_left: float
    table_right: float
    header_page: int
    header_bottom: float

    def column_for_span(self, span: TextSpan) -> int | None:
        """Asigna un span a su dia (0=Lunes .. 6=Domingo) usando su centro horizontal."""
        cx = span.x_center
        for idx, (left, right) in enumerate(self.bounds):
            if left <= cx <= right:
                return idx
        # Fallback por cercania si un texto largo sobresale levemente por los bordes externos
        if cx < self.bounds[0][0] and cx >= self.table_left - 25.0:
            return 0
        if cx > self.bounds[-1][1] and cx <= self.table_right + 25.0:
            return 6
        return None


def extract_stream_spans(page: Any, page_number: int) -> list[TextSpan]:
    """Agrupa `page.chars` en orden nativo del stream PDF evitando intercalado en colisiones.

    En Academusoft (p. ej. ING302 2026-1 pag. 6), cuando una cadena larga de una columna
    desborda visualmente sobre la columna vecina, el stream PDF emite primero todos los
    caracteres de la cadena izquierda y luego salta hacia atras en X para emitir la cadena
    derecha. Agrupar respetando el orden del stream y cortando ante `dx < -1.0` o `dx > 6.5`
    conserva ambas cadenas 100% intactas.
    """
    chars = page.chars
    if not chars:
        return []

    spans: list[TextSpan] = []
    cur_chars: list[dict[str, Any]] = []

    def _flush() -> None:
        if not cur_chars:
            return
        raw_text = "".join(c["text"] for c in cur_chars)
        text = normalize_whitespace(raw_text)
        if text:
            x0 = min(float(c["x0"]) for c in cur_chars)
            x1 = max(float(c["x1"]) for c in cur_chars)
            top = min(float(c["top"]) for c in cur_chars)
            bottom = max(float(c["bottom"]) for c in cur_chars)
            spans.append(
                TextSpan(
                    text=text,
                    x0=x0,
                    x1=x1,
                    top=top,
                    bottom=bottom,
                    page_number=page_number,
                )
            )
        cur_chars.clear()

    for ch in chars:
        txt = ch.get("text", "")
        if txt in ("\n", "\r"):
            _flush()
            continue
        if not cur_chars:
            if txt.strip():
                cur_chars.append(ch)
            continue

        prev = cur_chars[-1]
        dy = abs(float(ch["top"]) - float(prev["top"]))
        dx = float(ch["x0"]) - float(prev["x1"])

        # Misma linea visual y avance horizontal continuo (permite espacio entre palabras <= 7 pt)
        if dy <= 2.8 and -1.0 <= dx <= 7.0:
            cur_chars.append(ch)
        else:
            _flush()
            if txt.strip():
                cur_chars.append(ch)

    _flush()
    return spans


def calibrate_columns_from_spans(
    spans: Sequence[TextSpan],
    page_number: int,
    page_width: float,
    *,
    card_rects: Sequence[dict[str, Any]] = (),
) -> ColumnCalibration | None:
    """Detecta la fila `Lunes..Domingo` a partir de spans 2D (vectoriales o provenientes de OCR)."""
    day_hits: dict[int, list[dict[str, float]]] = {}
    for sp in spans:
        # Un span OCR o vectorial puede contener una o mas palabras
        tokens = sp.text.split()
        if len(tokens) == 1:
            norm = strip_accents(tokens[0]).upper()
            if norm in DAY_NAMES:
                idx = DAY_NAMES.index(norm)
                day_hits.setdefault(idx, []).append(
                    {"x0": sp.x0, "x1": sp.x1, "top": sp.top, "bottom": sp.bottom}
                )
        else:
            span_w = max(1.0, sp.x1 - sp.x0)
            total_chars = max(1, sum(len(t) for t in tokens) + len(tokens) - 1)
            cursor = 0
            for tok in tokens:
                norm = strip_accents(tok).upper()
                if norm in DAY_NAMES:
                    idx = DAY_NAMES.index(norm)
                    fx0 = sp.x0 + span_w * (cursor / total_chars)
                    fx1 = sp.x0 + span_w * ((cursor + len(tok)) / total_chars)
                    day_hits.setdefault(idx, []).append(
                        {"x0": fx0, "x1": fx1, "top": sp.top, "bottom": sp.bottom}
                    )
                cursor += len(tok) + 1

    if len(day_hits) < 6:
        return None

    lunes_candidates = day_hits.get(0, [])
    best_row: dict[int, dict[str, float]] | None = None
    for lun in lunes_candidates:
        row: dict[int, dict[str, float]] = {0: lun}
        for d_idx in range(1, 7):
            for cand in day_hits.get(d_idx, []):
                if abs(float(cand["top"]) - float(lun["top"])) <= 6.0:
                    row[d_idx] = cand
                    break
        if len(row) == 7:
            best_row = row
            break

    if best_row is None:
        return None

    header_bottom = max(float(w["bottom"]) for w in best_row.values())
    centers = [(float(best_row[i]["x0"]) + float(best_row[i]["x1"])) / 2.0 for i in range(7)]

    valid_rects = [
        r
        for r in card_rects
        if float(r["top"]) >= header_bottom - 2.0
        and 75.0 <= float(r["width"]) <= 120.0
        and isinstance(r.get("non_stroking_color"), (list, tuple))
        and tuple(round(float(c), 2) for c in r["non_stroking_color"]) == (1.0, 1.0, 1.0)
    ]

    col_spans: list[tuple[float, float]] = []
    if valid_rects:
        grouped_x: dict[int, list[tuple[float, float]]] = {i: [] for i in range(7)}
        for r in valid_rects:
            rc = (float(r["x0"]) + float(r["x1"])) / 2.0
            nearest = min(range(7), key=lambda i: abs(centers[i] - rc))
            if abs(centers[nearest] - rc) <= 25.0:
                grouped_x[nearest].append((float(r["x0"]), float(r["x1"])))

        raw_edges: list[tuple[float, float]] = []
        for i in range(7):
            if grouped_x[i]:
                x0 = min(p[0] for p in grouped_x[i])
                x1 = max(p[1] for p in grouped_x[i])
                raw_edges.append((x0, x1))
            else:
                half_w = 45.0
                raw_edges.append((centers[i] - half_w, centers[i] + half_w))

        table_left = raw_edges[0][0] - 6.0
        table_right = raw_edges[-1][1] + 6.0
        for i in range(7):
            left = table_left if i == 0 else (raw_edges[i - 1][1] + raw_edges[i][0]) / 2.0
            right = table_right if i == 6 else (raw_edges[i][1] + raw_edges[i + 1][0]) / 2.0
            col_spans.append((left, right))
    else:
        table_left = max(0.0, centers[0] - 50.0)
        table_right = min(float(page_width), centers[-1] + 50.0)
        for i in range(7):
            left = table_left if i == 0 else (centers[i - 1] + centers[i]) / 2.0
            right = table_right if i == 6 else (centers[i] + centers[i + 1]) / 2.0
            col_spans.append((left, right))

    return ColumnCalibration(
        bounds=tuple(col_spans),
        table_left=table_left,
        table_right=table_right,
        header_page=page_number,
        header_bottom=header_bottom,
    )


def calibrate_columns_from_page(page: Any, page_number: int) -> ColumnCalibration | None:
    """Detecta la fila `Lunes..Domingo` y calibra los 7 intervalos de columna con precision."""
    words = page.extract_words(keep_blank_chars=False, use_text_flow=False)
    word_spans = [
        TextSpan(
            text=str(w["text"]),
            x0=float(w["x0"]),
            x1=float(w["x1"]),
            top=float(w["top"]),
            bottom=float(w["bottom"]),
            page_number=page_number,
        )
        for w in words
    ]
    return calibrate_columns_from_spans(
        word_spans,
        page_number,
        float(page.width),
        card_rects=getattr(page, "rects", ()),
    )
