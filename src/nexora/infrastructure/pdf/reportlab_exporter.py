"""Motor corporativo de exportacion PDF de NEXORA sobre ReportLab Platypus (Fase 2: Matriz Horaria)."""

from __future__ import annotations

import html
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape, letter
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.pdfmetrics import registerFontFamily
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas
from reportlab.platypus import (
    CondPageBreak,
    KeepTogether,
    PageBreak,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

from nexora.application.ports.pdf_exporter_port import (
    PlanPdfExportRequest,
    SchedulePdfExportRequest,
)
from nexora.domain.entities.schedule import (
    CandidateGroup,
    CandidateSession,
    GroupOverride,
    format_minutes_hhmm,
)
from nexora.domain.enums.domain_enums import ScheduleStatus
from nexora.domain.rules.overlap_rules import DAY_NAMES_ES

# Paleta corporativa NEXORA PDF (fondo blanco limpio + acentos institucionales)
_NAVY = colors.HexColor("#101A2D")
_ELECTRIC_BLUE = colors.HexColor("#2563EB")
_CLOUD_WHITE = colors.HexColor("#F3F6FC")
_BORDER = colors.HexColor("#DCE5F0")
_TEXT_PRIMARY = colors.HexColor("#0F172A")
_TEXT_SECONDARY = colors.HexColor("#475569")
_SUCCESS = colors.HexColor("#15803D")
_WARNING = colors.HexColor("#B45309")
_NEUTRAL = colors.HexColor("#475569")

# Paleta diferenciada por asignatura: (fondo tintado suave, barra lateral viva, texto acento)
_SUBJECT_PALETTE: tuple[tuple[str, str, str], ...] = (
    ("#EFF6FF", "#2563EB", "#1D4ED8"),  # Azul electrico
    ("#ECFDF5", "#059669", "#047857"),  # Esmeralda
    ("#F5F3FF", "#7C3AED", "#6D28D9"),  # Violeta
    ("#FFFBEB", "#D97706", "#B45309"),  # Ambar
    ("#FFF1F2", "#E11D48", "#BE123C"),  # Rosa coral
    ("#ECFEFF", "#0891B2", "#0E7490"),  # Cian
    ("#F0FDF4", "#16A34A", "#15803D"),  # Verde hoja
    ("#EEF2FF", "#4F46E5", "#4338CA"),  # Indigo
    ("#FFF7ED", "#EA580C", "#C2410C"),  # Naranja
    ("#F8FAFC", "#475569", "#334155"),  # Pizarra
)


def compute_dynamic_schedule_axes(
    sessions: list[CandidateSession],
) -> tuple[list[int], list[tuple[int, int]]]:
    """Calcula columnas dinamicas (Lun-Sab sin dias vacios) y bloques de 2h recortados (06:00-22:00)."""
    if not sessions:
        return [1, 2, 3, 4, 5], [(480, 600), (600, 720), (720, 840), (840, 960)]

    active_days = sorted({s.dia_semana for s in sessions if 1 <= s.dia_semana <= 7})
    if not active_days:
        active_days = [1, 2, 3, 4, 5]

    earliest = min(s.hora_inicio_min for s in sessions)
    latest = max(s.hora_fin_min for s in sessions)

    # Anclar bloques de 2 en 2 horas dentro del rango base universitario 06:00 (360) - 22:00 (1320)
    start_block = (earliest // 120) * 120
    if start_block < 360 and earliest >= 360:
        start_block = 360
    start_block = max(0, min(start_block, 1200))

    end_block = ((latest + 119) // 120) * 120
    if end_block <= start_block:
        end_block = start_block + 120
    end_block = min(1440, max(end_block, start_block + 120))

    # Recorte estricto al rango universitario 06:00-22:00 cuando todas las clases caen dentro
    if earliest >= 360 and latest <= 1320:
        start_block = max(360, start_block)
        end_block = min(1320, end_block)

    slots: list[tuple[int, int]] = []
    cur = start_block
    while cur < end_block:
        slots.append((cur, min(cur + 120, end_block)))
        cur += 120
    return active_days, slots


class NumberedCanvas(canvas.Canvas):
    """Subclase ReportLab de dos pasadas en memoria para numeracion real 'Pagina X de Y'."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        self._footer_left: str = str(kwargs.pop("footer_left", "Generado con NEXORA"))
        self._footer_font: str = str(kwargs.pop("footer_font", "Helvetica"))
        self._watermark_text: str = str(kwargs.pop("watermark_text", ""))
        super().__init__(*args, **kwargs)
        self._saved_page_states: list[dict[str, Any]] = []

    def showPage(self) -> None:
        self._saved_page_states.append(dict(self.__dict__))
        self._startPage()

    def save(self) -> None:
        total_pages = len(self._saved_page_states)
        for state in self._saved_page_states:
            self.__dict__.update(state)
            if self._watermark_text:
                self._draw_watermark()
            self._draw_footer(total_pages)
            super().showPage()
        super().save()

    def _draw_watermark(self) -> None:
        page_w, page_h = self._pagesize
        self.saveState()
        self.translate(page_w / 2.0, page_h / 2.0)
        self.rotate(38)
        self.setFont(self._footer_font, 54)
        self.setFillColor(colors.Color(0.71, 0.33, 0.04, alpha=0.07))
        self.drawCentredString(0, 0, self._watermark_text)
        self.restoreState()

    def _draw_footer(self, total_pages: int) -> None:
        page_w, _ = self._pagesize
        margin_x = 16 * mm
        y_line = 13 * mm
        self.saveState()
        self.setStrokeColor(_BORDER)
        self.setLineWidth(0.7)
        self.line(margin_x, y_line, page_w - margin_x, y_line)

        self.setFont(self._footer_font, 8)
        self.setFillColor(_TEXT_SECONDARY)
        self.drawString(margin_x, 8.5 * mm, self._footer_left)
        self.drawRightString(
            page_w - margin_x,
            8.5 * mm,
            f"Página {self._pageNumber} de {total_pages}",
        )
        self.restoreState()


class ReportLabExporter:
    """Generador corporativo de documentos PDF de NEXORA con fuentes embebidas."""

    def __init__(self, fonts_dir: Path, branding_dir: Path) -> None:
        self._fonts_dir = fonts_dir
        self._branding_dir = branding_dir
        self._fonts_ready = False
        self._font_display = "Helvetica-Bold"
        self._font_display_reg = "Helvetica"
        self._font_body = "Helvetica"
        self._font_body_bold = "Helvetica-Bold"
        self._font_mono = "Courier"
        self._font_mono_bold = "Courier-Bold"

    def _ensure_fonts_registered(self) -> None:
        if self._fonts_ready:
            return
        font_map = {
            "SpaceGrotesk-Regular": "SpaceGrotesk-Regular.ttf",
            "SpaceGrotesk-SemiBold": "SpaceGrotesk-SemiBold.ttf",
            "SpaceGrotesk-Bold": "SpaceGrotesk-Bold.ttf",
            "Inter-Regular": "Inter-Regular.ttf",
            "Inter-Medium": "Inter-Medium.ttf",
            "Inter-SemiBold": "Inter-SemiBold.ttf",
            "Inter-Bold": "Inter-Bold.ttf",
            "JetBrainsMono-Regular": "JetBrainsMono-Regular.ttf",
            "JetBrainsMono-Bold": "JetBrainsMono-Bold.ttf",
        }
        registered = set(pdfmetrics.getRegisteredFontNames())
        loaded: set[str] = set()
        for font_name, filename in font_map.items():
            path = self._fonts_dir / filename
            if not path.exists():
                continue
            if font_name not in registered:
                pdfmetrics.registerFont(TTFont(font_name, str(path)))
            loaded.add(font_name)

        if {"SpaceGrotesk-Regular", "SpaceGrotesk-Bold"} <= loaded:
            registerFontFamily(
                "SpaceGrotesk",
                normal="SpaceGrotesk-Regular",
                bold="SpaceGrotesk-Bold",
                italic="SpaceGrotesk-Regular",
                boldItalic="SpaceGrotesk-Bold",
            )
            self._font_display = "SpaceGrotesk-Bold"
            self._font_display_reg = "SpaceGrotesk-Regular"

        if {"Inter-Regular", "Inter-Bold"} <= loaded:
            registerFontFamily(
                "Inter",
                normal="Inter-Regular",
                bold="Inter-Bold",
                italic="Inter-Regular",
                boldItalic="Inter-Bold",
            )
            self._font_body = "Inter-Regular"
            self._font_body_bold = "Inter-Bold"

        if {"JetBrainsMono-Regular", "JetBrainsMono-Bold"} <= loaded:
            registerFontFamily(
                "JetBrainsMono",
                normal="JetBrainsMono-Regular",
                bold="JetBrainsMono-Bold",
                italic="JetBrainsMono-Regular",
                boldItalic="JetBrainsMono-Bold",
            )
            self._font_mono = "JetBrainsMono-Regular"
            self._font_mono_bold = "JetBrainsMono-Bold"

        self._fonts_ready = True

    def _subject_colors(self, subject_codes: list[str]) -> dict[str, tuple[str, str, str]]:
        ordered = sorted({c.upper() for c in subject_codes})
        return {
            code: _SUBJECT_PALETTE[idx % len(_SUBJECT_PALETTE)]
            for idx, code in enumerate(ordered)
        }

    def _format_teacher_line(
        self,
        session: CandidateSession,
        group: CandidateGroup,
        override: GroupOverride | None,
    ) -> str:
        if override is not None and override.docente_override:
            return f"{override.docente_override} (Manual)"
        if session.docentes_oficiales:
            return " / ".join(session.docentes_oficiales)
        if group.docente_inferido_nombre:
            tag = "Validado" if group.inferencia_estado == "confirmada" else "Inf. histórica"
            return f"{group.docente_inferido_nombre} ({tag})"
        return "NDOC (sin docente)"

    def _format_location_line(
        self,
        session: CandidateSession,
        group: CandidateGroup,
        override: GroupOverride | None,
    ) -> str:
        if override is not None and override.ubicacion_override:
            return f"{override.ubicacion_override} (Manual)"
        if not session.es_nref:
            return session.ubicacion_canonica
        if group.ubicacion_inferida_nombre:
            return f"{group.ubicacion_inferida_nombre} (Inf.)"
        return "NREF"

    def _build_session_cell_card(
        self,
        session: CandidateSession,
        group: CandidateGroup,
        override: GroupOverride | None,
        palette: tuple[str, str, str],
        cell_width: float,
    ) -> Table:
        bg_hex, accent_hex, title_hex = palette
        time_exact = (
            f"{format_minutes_hhmm(session.hora_inicio_min)} - "
            f"{format_minutes_hhmm(session.hora_fin_min)}"
        )
        teacher = self._format_teacher_line(session, group, override)
        location = self._format_location_line(session, group, override)
        disc_suffix = f" · {group.disciplina_detectada}" if group.disciplina_detectada else ""

        subj_name_short = (
            group.asignatura_nombre[:34] + "…"
            if len(group.asignatura_nombre) > 35
            else group.asignatura_nombre
        )

        st_title = ParagraphStyle(
            "NexoraCellTitle",
            fontName=self._font_display,
            fontSize=7.7,
            leading=9.1,
            textColor=colors.HexColor(title_hex),
        )
        st_time = ParagraphStyle(
            "NexoraCellTime",
            fontName=self._font_mono_bold,
            fontSize=7.1,
            leading=8.5,
            textColor=_TEXT_PRIMARY,
        )
        st_meta = ParagraphStyle(
            "NexoraCellMeta",
            fontName=self._font_body,
            fontSize=6.6,
            leading=7.9,
            textColor=_TEXT_SECONDARY,
        )

        body_html = (
            f"<b>{html.escape(group.asignatura_codigo)}</b> · "
            f"{html.escape(subj_name_short)}"
        )
        time_html = f"{html.escape(time_exact)}  |  G{html.escape(group.codigo_canonico)}"
        meta_html = (
            f"{html.escape(location)}{html.escape(disc_suffix)}<br/>"
            f"{html.escape(teacher)}"
        )

        inner = Table(
            [
                [
                    "",
                    [
                        Paragraph(body_html, st_title),
                        Paragraph(time_html, st_time),
                        Paragraph(meta_html, st_meta),
                    ],
                ]
            ],
            colWidths=[3.5, max(50.0, cell_width - 9.5)],
        )
        inner.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (0, 0), colors.HexColor(accent_hex)),
                    ("BACKGROUND", (1, 0), (1, 0), colors.HexColor(bg_hex)),
                    ("BOX", (0, 0), (-1, -1), 0.5, colors.HexColor(accent_hex)),
                    ("TOPPADDING", (0, 0), (-1, -1), 2.5),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 2.5),
                    ("LEFTPADDING", (0, 0), (0, 0), 0),
                    ("RIGHTPADDING", (0, 0), (0, 0), 0),
                    ("LEFTPADDING", (1, 0), (1, 0), 5),
                    ("RIGHTPADDING", (1, 0), (1, 0), 4),
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ]
            )
        )
        return inner

    def export_schedule_matrix_pdf(self, request: SchedulePdfExportRequest) -> Path:
        """Renderiza PDF corporativo horizontal (Matriz Horas x Dias) de la version seleccionada."""
        self._ensure_fonts_registered()

        out_path = request.output_path
        out_path.parent.mkdir(parents=True, exist_ok=True)

        pagesize = landscape(A4 if request.page_format.upper() == "A4" else letter)
        page_w, page_h = pagesize
        margin_x = 16 * mm
        margin_top = 27 * mm
        margin_bottom = 18 * mm

        horario = request.horario
        version = request.version
        now_str = datetime.now(ZoneInfo(request.timezone_name)).strftime("%d/%m/%Y %H:%M")
        footer_left = f"Generado con NEXORA · {now_str} ({request.timezone_name})"

        logo_candidates = [
            self._branding_dir / "Logotipo NEXORA.png",
            self._branding_dir / "nexora.png",
        ]
        logo_path = next((p for p in logo_candidates if p.exists()), None)

        status_label = horario.tipo_estado.value.upper()
        if version.es_parcial:
            status_label += " · PARCIAL"
        status_color = (
            _SUCCESS
            if horario.tipo_estado == ScheduleStatus.MATRICULADO
            else (_WARNING if version.es_parcial else _ELECTRIC_BLUE)
        )
        if horario.tipo_estado == ScheduleStatus.ARCHIVADO:
            status_color = _NEUTRAL

        def _draw_header(c: canvas.Canvas, _doc: Any) -> None:
            c.saveState()
            band_h = 19 * mm
            c.setFillColor(_NAVY)
            c.rect(0, page_h - band_h, page_w, band_h, stroke=0, fill=1)

            x_text = margin_x
            if logo_path is not None:
                try:
                    img_reader = ImageReader(str(logo_path))
                    img_w, img_h = img_reader.getSize()
                    logo_h = 12 * mm
                    logo_w = logo_h * (float(img_w) / float(img_h)) if img_h else 12 * mm
                    logo_w = min(logo_w, 34 * mm)
                    c.drawImage(
                        img_reader,
                        margin_x,
                        page_h - band_h + (band_h - logo_h) / 2.0,
                        width=logo_w,
                        height=logo_h,
                        preserveAspectRatio=True,
                        anchor="w",
                        mask="auto",
                    )
                    x_text = margin_x + logo_w + 5 * mm
                except Exception:
                    x_text = margin_x

            c.setFillColor(colors.white)
            c.setFont(self._font_display, 13)
            c.drawString(
                x_text,
                page_h - 8.5 * mm,
                f"Horario Académico · {horario.nombre}",
            )
            c.setFont(self._font_body, 8.5)
            c.setFillColor(colors.HexColor("#CBD5E1"))
            c.drawString(
                x_text,
                page_h - 14.2 * mm,
                f"NEXORA — Everything in sync.  |  Periodo {horario.periodo_codigo}  |  Versión v{version.numero_version}",
            )

            # Pildora de estado a la derecha
            pill_txt = f"v{version.numero_version} · {status_label}"
            c.setFont(self._font_mono_bold, 8.2)
            tw = c.stringWidth(pill_txt, self._font_mono_bold, 8.2)
            pill_w = tw + 14
            pill_h = 16
            px = page_w - margin_x - pill_w
            py = page_h - band_h + (band_h - pill_h) / 2.0
            c.setFillColor(status_color)
            c.roundRect(px, py, pill_w, pill_h, 4, stroke=0, fill=1)
            c.setFillColor(colors.white)
            c.drawCentredString(px + pill_w / 2.0, py + 4.8, pill_txt)
            c.restoreState()

        doc = SimpleDocTemplate(
            str(out_path),
            pagesize=pagesize,
            leftMargin=margin_x,
            rightMargin=margin_x,
            topMargin=margin_top,
            bottomMargin=margin_bottom,
            title=f"NEXORA - {horario.nombre} ({horario.periodo_codigo} v{version.numero_version})",
            author="NEXORA",
        )

        # Recopilar todas las sesiones activas de los grupos de la version
        all_sessions: list[tuple[CandidateSession, CandidateGroup]] = []
        group_by_id = {g.grupo_id: g for g in version.grupos}
        for g in version.grupos:
            for s in g.sesiones:
                all_sessions.append((s, g))

        active_days, time_slots = compute_dynamic_schedule_axes([s for s, _ in all_sessions])
        subject_palette = self._subject_colors([g.asignatura_codigo for g in version.grupos])

        # Estilos de encabezado de tabla
        st_th = ParagraphStyle(
            "NexoraTh",
            fontName=self._font_display,
            fontSize=9.0,
            leading=11.0,
            alignment=1,
            textColor=colors.white,
        )
        st_hour = ParagraphStyle(
            "NexoraHour",
            fontName=self._font_mono_bold,
            fontSize=8.0,
            leading=10.5,
            alignment=1,
            textColor=_NAVY,
        )

        usable_w = page_w - 2 * margin_x
        time_col_w = 27 * mm
        day_col_w = (usable_w - time_col_w) / max(1, len(active_days))
        col_widths = [time_col_w] + [day_col_w] * len(active_days)

        # Construir sub-filas de 1 hora para soportar clases desfasadas (ej. 07:00-09:00)
        # cruzando limpiamente la mitad de dos bloques de 2 horas sin duplicar tarjetas.
        grid_start_min = time_slots[0][0]
        grid_end_min = time_slots[-1][1]
        sub_slots: list[tuple[int, int]] = []
        cur_m = grid_start_min
        while cur_m < grid_end_min:
            sub_slots.append((cur_m, min(cur_m + 60, grid_end_min)))
            cur_m += 60
        num_sub = len(sub_slots)

        header_row: list[Any] = [Paragraph("HORA", st_th)] + [
            Paragraph(DAY_NAMES_ES.get(d, f"Día {d}").upper(), st_th) for d in active_days
        ]
        matrix_rows: list[list[Any]] = [header_row]
        for _ in range(num_sub):
            matrix_rows.append([""] * (1 + len(active_days)))

        table_style_cmds: list[Any] = [
            ("BACKGROUND", (0, 0), (-1, 0), _NAVY),
            ("BACKGROUND", (0, 1), (0, -1), _CLOUD_WHITE),
            ("LINEBEFORE", (0, 0), (-1, -1), 0.6, _BORDER),
            ("LINEAFTER", (0, 0), (-1, -1), 0.6, _BORDER),
            ("BOX", (0, 0), (-1, -1), 1.0, _NAVY),
            ("VALIGN", (0, 0), (-1, 0), "MIDDLE"),
            ("VALIGN", (0, 1), (0, -1), "MIDDLE"),
            ("VALIGN", (1, 1), (-1, -1), "MIDDLE"),
            ("TOPPADDING", (0, 0), (-1, 0), 6),
            ("BOTTOMPADDING", (0, 0), (-1, 0), 6),
            ("TOPPADDING", (0, 1), (-1, -1), 2.5),
            ("BOTTOMPADDING", (0, 1), (-1, -1), 2.5),
            ("LEFTPADDING", (1, 1), (-1, -1), 3),
            ("RIGHTPADDING", (1, 1), (-1, -1), 3),
        ]

        # Columna HORA: agrupar cada par de sub-filas (2h) con SPAN y linea divisoria de bloque
        for slot_start, slot_end in time_slots:
            r0 = max(0, (slot_start - grid_start_min) // 60)
            r1 = min(num_sub - 1, max(r0, ((slot_end - grid_start_min + 59) // 60) - 1))
            slot_label = f"{format_minutes_hhmm(slot_start)}<br/>{format_minutes_hhmm(slot_end)}"
            matrix_rows[1 + r0][0] = Paragraph(slot_label, st_hour)
            if r1 > r0:
                table_style_cmds.append(("SPAN", (0, 1 + r0), (0, 1 + r1)))
            table_style_cmds.append(("LINEBELOW", (0, 1 + r1), (-1, 1 + r1), 0.6, _BORDER))

        # Ubicar cada sesion UNA sola vez abarcando exactamente sus sub-filas de 1h
        sessions_by_day: dict[int, list[tuple[CandidateSession, CandidateGroup]]] = defaultdict(list)
        for s, g in all_sessions:
            sessions_by_day[s.dia_semana].append((s, g))

        for day_idx, day in enumerate(active_days):
            col_i = 1 + day_idx
            day_entries = sorted(
                sessions_by_day.get(day, []),
                key=lambda item: (item[0].hora_inicio_min, item[0].hora_fin_min, item[1].asignatura_codigo),
            )
            # Agrupar en clusters conectados solo si dos sesiones comparten alguna sub-fila (conflicto manual)
            clusters: list[tuple[int, int, list[tuple[CandidateSession, CandidateGroup]]]] = []
            for ses, grp in day_entries:
                r0 = max(0, (ses.hora_inicio_min - grid_start_min) // 60)
                r1 = min(
                    num_sub - 1,
                    max(r0, ((ses.hora_fin_min - grid_start_min + 59) // 60) - 1),
                )
                if clusters and r0 <= clusters[-1][1]:
                    prev_r0, prev_r1, prev_list = clusters[-1]
                    prev_list.append((ses, grp))
                    clusters[-1] = (prev_r0, max(prev_r1, r1), prev_list)
                else:
                    clusters.append((r0, r1, [(ses, grp)]))

            for r0, r1, entries in clusters:
                flowables: list[Any] = []
                for idx_e, (ses, grp) in enumerate(entries):
                    ov = version.overrides.get(grp.grupo_id)
                    pal = subject_palette[grp.asignatura_codigo.upper()]
                    flowables.append(
                        self._build_session_cell_card(ses, grp, ov, pal, day_col_w)
                    )
                    if idx_e < len(entries) - 1:
                        flowables.append(Spacer(1, 3))
                matrix_rows[1 + r0][col_i] = flowables
                if r1 > r0:
                    table_style_cmds.append(("SPAN", (col_i, 1 + r0), (col_i, 1 + r1)))

        # Medir altura real de cada tarjeta/cluster para que NUNCA se superpongan ni desborden,
        # manteniendo alturas uniformes por sub-fila de 1h cuando quepan comodamente en la pagina.
        cell_inner_w = max(40.0, day_col_w - 6.0)
        cell_v_pad = 6.0  # TOPPADDING (2.5) + BOTTOMPADDING (2.5) + margen de seguridad (1.0)
        per_sub_min: list[float] = [0.0] * num_sub
        occupied_sub: list[bool] = [False] * num_sub
        max_uniform_sub = 24.0

        for day_idx, day in enumerate(active_days):
            col_i = 1 + day_idx
            day_entries = sorted(
                sessions_by_day.get(day, []),
                key=lambda item: (item[0].hora_inicio_min, item[0].hora_fin_min, item[1].asignatura_codigo),
            )
            clusters_m: list[tuple[int, int]] = []
            for ses, _grp in day_entries:
                r0 = max(0, (ses.hora_inicio_min - grid_start_min) // 60)
                r1 = min(
                    num_sub - 1,
                    max(r0, ((ses.hora_fin_min - grid_start_min + 59) // 60) - 1),
                )
                if clusters_m and r0 <= clusters_m[-1][1]:
                    clusters_m[-1] = (clusters_m[-1][0], max(clusters_m[-1][1], r1))
                else:
                    clusters_m.append((r0, r1))

            for r0, r1 in clusters_m:
                cell_val = matrix_rows[1 + r0][col_i]
                if not isinstance(cell_val, list):
                    continue
                total_h = 0.0
                for fl in cell_val:
                    _fw, fh = fl.wrap(cell_inner_w, 1000.0)
                    total_h += float(fh)
                req_total = total_h + cell_v_pad
                span_rows = max(1, (r1 - r0) + 1)
                per_row_need = req_total / float(span_rows)
                if per_row_need > max_uniform_sub:
                    max_uniform_sub = per_row_need
                for r in range(r0, r1 + 1):
                    occupied_sub[r] = True
                    if per_row_need > per_sub_min[r]:
                        per_sub_min[r] = per_row_need

        usable_h = page_h - margin_top - margin_bottom - 26.0
        if num_sub * max_uniform_sub <= usable_h:
            row_heights: list[float | None] = [None] + [round(max_uniform_sub, 2)] * num_sub
        else:
            # Dar a las filas ocupadas su altura exacta medida y compactar suavemente las filas vacias
            # para que toda la matriz quepa en una sola pagina horizontal siempre que sea posible.
            empty_count = sum(1 for occ in occupied_sub if not occ)
            occ_sum = sum(h for h, occ in zip(per_sub_min, occupied_sub, strict=True) if occ)
            if empty_count > 0:
                empty_h = max(15.0, min(26.0, (usable_h - occ_sum) / float(empty_count)))
            else:
                empty_h = 22.0
            row_heights = [None] + [
                round(h if occ else empty_h, 2)
                for h, occ in zip(per_sub_min, occupied_sub, strict=True)
            ]

        matrix_table = Table(matrix_rows, colWidths=col_widths, rowHeights=row_heights, repeatRows=1)
        matrix_table.setStyle(TableStyle(table_style_cmds))

        story: list[Any] = [matrix_table, PageBreak()]

        # Tabla compacta de resumen de asignaturas y notas de version
        st_sec = ParagraphStyle(
            "NexoraSection",
            fontName=self._font_display,
            fontSize=9.5,
            leading=12,
            textColor=_NAVY,
        )
        st_cell = ParagraphStyle(
            "NexoraSumCell",
            fontName=self._font_body,
            fontSize=7.6,
            leading=9.6,
            textColor=_TEXT_PRIMARY,
        )
        st_mono_cell = ParagraphStyle(
            "NexoraSumMono",
            fontName=self._font_mono_bold,
            fontSize=7.6,
            leading=9.6,
            textColor=_NAVY,
        )

        story.append(Paragraph("Resumen de asignaturas inscritas en esta versión", st_sec))
        story.append(Spacer(1, 2.5 * mm))

        sum_rows: list[list[Any]] = [
            [
                Paragraph("CÓDIGO", st_th),
                Paragraph("ASIGNATURA", st_th),
                Paragraph("GRUPO", st_th),
                Paragraph("HORAS/SEM", st_th),
                Paragraph("DOCENTE", st_th),
                Paragraph("ESTADO / NOTAS", st_th),
            ]
        ]
        for g in sorted(version.grupos, key=lambda x: x.asignatura_codigo):
            ov = version.overrides.get(g.grupo_id)
            ref_ses = g.sesiones[0] if g.sesiones else None
            doc_txt = (
                self._format_teacher_line(ref_ses, g, ov)
                if ref_ses is not None
                else (g.docente_inferido_nombre or "NDOC")
            )
            notes_parts: list[str] = []
            if ov is not None and ov.es_fijado_matriculado:
                notes_parts.append("Fijado / Matriculado")
            if g.disciplina_detectada:
                notes_parts.append(g.disciplina_detectada)
            if ov is not None and ov.notas:
                notes_parts.append(ov.notas)
            notes_txt = " · ".join(notes_parts) if notes_parts else g.categoria_grupo.value

            sum_rows.append(
                [
                    Paragraph(html.escape(g.asignatura_codigo), st_mono_cell),
                    Paragraph(html.escape(g.asignatura_nombre), st_cell),
                    Paragraph(html.escape(g.codigo_canonico), st_mono_cell),
                    Paragraph(f"{g.total_weekly_minutes / 60:.1f} h", st_mono_cell),
                    Paragraph(html.escape(doc_txt), st_cell),
                    Paragraph(html.escape(notes_txt), st_cell),
                ]
            )

        sum_widths = [
            usable_w * 0.10,
            usable_w * 0.28,
            usable_w * 0.14,
            usable_w * 0.09,
            usable_w * 0.23,
            usable_w * 0.16,
        ]
        sum_table = Table(sum_rows, colWidths=sum_widths, repeatRows=1)
        sum_table.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), _NAVY),
                    ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, _CLOUD_WHITE]),
                    ("GRID", (0, 0), (-1, -1), 0.5, _BORDER),
                    ("BOX", (0, 0), (-1, -1), 0.8, _NAVY),
                    ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                    ("TOPPADDING", (0, 0), (-1, -1), 4),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
                    ("LEFTPADDING", (0, 0), (-1, -1), 5),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 5),
                ]
            )
        )
        story.append(sum_table)

        if version.sacrificios:
            story.append(Spacer(1, 4 * mm))
            notes_line = " · ".join(html.escape(s) for s in version.sacrificios[:5])
            story.append(
                Paragraph(
                    f"<b>Notas de optimización ({version.termination_status.value}, "
                    f"compatibilidad {version.puntaje_optimizacion:.1f}%):</b> {notes_line}",
                    st_cell,
                )
            )

        # Verificar que group_by_id fue usado o evitar warning ruff F841
        _ = len(group_by_id)

        def _canvas_factory(*c_args: Any, **c_kwargs: Any) -> NumberedCanvas:
            return NumberedCanvas(
                *c_args,
                footer_left=footer_left,
                footer_font=self._font_body,
                **c_kwargs,
            )

        doc.build(
            story,
            onFirstPage=_draw_header,
            onLaterPages=_draw_header,
            canvasmaker=_canvas_factory,
        )
        return out_path

    def export_plan_pdf(self, request: PlanPdfExportRequest) -> Path:
        """Exporta un Plan de Desarrollo SIGA (vigente o historico) en formato editorial NEXORA."""
        self._ensure_fonts_registered()

        out_path = request.output_path
        out_path.parent.mkdir(parents=True, exist_ok=True)

        tz = ZoneInfo(request.timezone_name)
        now_local = datetime.now(tz)
        footer_left = (
            f"Generado con NEXORA · {now_local.strftime('%d/%m/%Y %H:%M')} "
            f"({request.timezone_name})"
        )

        page_size = A4 if request.page_format.upper() == "A4" else letter
        page_w, page_h = page_size
        margin_lr = 20 * mm
        margin_top = 24 * mm
        margin_bottom = 22 * mm
        usable_w = page_w - 2 * margin_lr

        act = request.actividad
        plan = request.plan
        ver = request.version
        is_current = plan.version_vigente_id == ver.id
        latest_num = max((v.numero_version for v in plan.versiones), default=ver.numero_version)
        version_short_tag = (
            f"v{ver.numero_version} · Plan vigente"
            if is_current
            else f"v{ver.numero_version} · Versión histórica"
        )
        short_act_title = act.nombre[:48] + ("…" if len(act.nombre) > 48 else "")

        logo_path = self._branding_dir / "Logotipo NEXORA.png"
        if not logo_path.exists():
            logo_path = self._branding_dir / "nexora.png"
        logo_reader: ImageReader | None = None
        if logo_path.exists():
            try:
                logo_reader = ImageReader(str(logo_path))
            except Exception:
                logo_reader = None

        def _draw_plan_header(c: canvas.Canvas, _doc: Any) -> None:
            c.saveState()
            band_h = 15 * mm
            y_band = page_h - band_h
            c.setFillColor(_NAVY)
            c.rect(0, y_band, page_w, band_h, fill=1, stroke=0)
            c.setFillColor(_ELECTRIC_BLUE)
            c.rect(0, y_band - 0.8 * mm, page_w, 0.8 * mm, fill=1, stroke=0)

            x_text = margin_lr
            if logo_reader is not None:
                c.drawImage(
                    logo_reader,
                    margin_lr,
                    y_band + 2.5 * mm,
                    width=10 * mm,
                    height=10 * mm,
                    preserveAspectRatio=True,
                    mask="auto",
                )
                x_text = margin_lr + 12.5 * mm

            c.setFillColor(colors.white)
            c.setFont(self._font_display, 11.5)
            c.drawString(x_text, y_band + 8.3 * mm, "NEXORA")
            c.setFont(self._font_body, 7.5)
            c.setFillColor(colors.HexColor("#CBD5E1"))
            c.drawString(x_text, y_band + 3.8 * mm, "Everything in sync.")

            c.setFillColor(colors.white)
            c.setFont(self._font_body_bold, 8.5)
            c.drawRightString(page_w - margin_lr, y_band + 8.3 * mm, short_act_title)
            c.setFont(self._font_mono, 7.5)
            c.setFillColor(
                colors.HexColor("#86EFAC") if is_current else colors.HexColor("#FCD34D")
            )
            c.drawRightString(page_w - margin_lr, y_band + 3.8 * mm, version_short_tag)
            c.restoreState()

        doc = SimpleDocTemplate(
            str(out_path),
            pagesize=page_size,
            leftMargin=margin_lr,
            rightMargin=margin_lr,
            topMargin=margin_top,
            bottomMargin=margin_bottom,
            title=f"NEXORA Plan v{ver.numero_version} - {act.nombre}",
            author="NEXORA",
        )

        st_title = ParagraphStyle(
            "PlanTitle",
            fontName=self._font_display,
            fontSize=16,
            leading=20,
            textColor=_NAVY,
        )
        st_h2 = ParagraphStyle(
            "PlanH2",
            fontName=self._font_display,
            fontSize=11.5,
            leading=15,
            textColor=_NAVY,
            spaceBefore=6,
            spaceAfter=4,
        )
        st_body = ParagraphStyle(
            "PlanBody",
            fontName=self._font_body,
            fontSize=9.2,
            leading=13,
            textColor=_TEXT_PRIMARY,
        )
        st_meta_lbl = ParagraphStyle(
            "PlanMetaLbl",
            fontName=self._font_body_bold,
            fontSize=8,
            leading=10.5,
            textColor=_TEXT_SECONDARY,
        )
        st_meta_val = ParagraphStyle(
            "PlanMetaVal",
            fontName=self._font_mono,
            fontSize=8.5,
            leading=11,
            textColor=_TEXT_PRIMARY,
        )
        st_tbl_hdr = ParagraphStyle(
            "PlanTblHdr",
            fontName=self._font_body_bold,
            fontSize=8.2,
            leading=10.5,
            textColor=colors.white,
        )
        st_tbl_cell = ParagraphStyle(
            "PlanTblCell",
            fontName=self._font_body,
            fontSize=8.2,
            leading=10.5,
            textColor=_TEXT_PRIMARY,
        )

        story: list[Any] = []

        # Banda distintiva de version (vigente vs historica)
        if is_current:
            badge_bg = colors.HexColor("#ECFDF5")
            badge_border = _SUCCESS
            badge_txt = (
                f"<b><font color='#15803D'>VERSIÓN VIGENTE · v{ver.numero_version}</font></b>"
                f"  |  Motivo: {html.escape(ver.motivo_cambio)}"
            )
        else:
            badge_bg = colors.HexColor("#FFFBEB")
            badge_border = _WARNING
            created_str = (
                ver.creado_en.astimezone(tz).strftime("%d/%m/%Y %H:%M")
                if ver.creado_en is not None
                else "N/D"
            )
            badge_txt = (
                f"<b><font color='#B45309'>VERSIÓN HISTÓRICA · v{ver.numero_version} "
                f"— Reemplazada por v{latest_num}</font></b><br/>"
                f"Creada: {created_str} · Motivo: {html.escape(ver.motivo_cambio)}"
            )

        badge_tbl = Table([[Paragraph(badge_txt, st_body)]], colWidths=[usable_w])
        badge_tbl.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, -1), badge_bg),
                    ("BOX", (0, 0), (-1, -1), 0.9, badge_border),
                    ("LEFTPADDING", (0, 0), (-1, -1), 8),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 8),
                    ("TOPPADDING", (0, 0), (-1, -1), 6),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
                ]
            )
        )
        story.append(badge_tbl)
        story.append(Spacer(1, 4 * mm))

        story.append(Paragraph(html.escape(act.nombre), st_title))
        story.append(Spacer(1, 2.5 * mm))

        # Ficha tecnica estructurada
        subj_label = (
            f"{act.asignatura_codigo} · {act.asignatura_nombre}"
            if act.asignatura_codigo
            else "Actividad personal / general"
        )
        entrega_str = act.fecha_entrega.strftime("%d/%m/%Y") + (
            f" {act.hora_entrega.strftime('%H:%M')}" if act.hora_entrega else ""
        )
        meta_rows = [
            [
                Paragraph("Asignatura", st_meta_lbl),
                Paragraph(html.escape(subj_label), st_meta_val),
                Paragraph("Categoría / Prioridad", st_meta_lbl),
                Paragraph(
                    f"{act.categoria.value.upper()} · {act.prioridad.value.upper()}",
                    st_meta_val,
                ),
            ],
            [
                Paragraph("Fecha límite real", st_meta_lbl),
                Paragraph(entrega_str, st_meta_val),
                Paragraph("Fecha meta / Margen", st_meta_lbl),
                Paragraph(
                    f"{ver.fecha_meta_planificacion.strftime('%d/%m/%Y')} "
                    f"({ver.margen_aplicado_dias} día(s))",
                    st_meta_val,
                ),
            ],
            [
                Paragraph("Estado actual", st_meta_lbl),
                Paragraph(act.estado.value.upper(), st_meta_val),
                Paragraph("Esfuerzo / Registrado", st_meta_lbl),
                Paragraph(
                    f"{act.tiempo_estimado_min} min est. / {act.tiempo_registrado_min} min reg.",
                    st_meta_val,
                ),
            ],
        ]
        meta_tbl = Table(
            meta_rows,
            colWidths=[usable_w * 0.19, usable_w * 0.31, usable_w * 0.21, usable_w * 0.29],
        )
        meta_tbl.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, -1), _CLOUD_WHITE),
                    ("GRID", (0, 0), (-1, -1), 0.5, _BORDER),
                    ("BOX", (0, 0), (-1, -1), 0.8, _NAVY),
                    ("TOPPADDING", (0, 0), (-1, -1), 5),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
                    ("LEFTPADDING", (0, 0), (-1, -1), 6),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 6),
                    ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ]
            )
        )
        story.append(meta_tbl)
        story.append(Spacer(1, 3 * mm))

        obj_text = plan.objetivo_general or act.objetivos or "Sin objetivo general detallado."
        story.append(
            Paragraph(f"<b>Objetivo general:</b> {html.escape(obj_text)}", st_body)
        )
        story.append(Spacer(1, 4 * mm))

        # Tabla resumen opcional del cronograma de jornadas (repeatRows=1)
        if request.include_schedule_table and ver.jornadas:
            story.append(Paragraph("Resumen del cronograma de jornadas", st_h2))
            sched_rows: list[list[Any]] = [
                [
                    Paragraph("Jornada", st_tbl_hdr),
                    Paragraph("Fecha", st_tbl_hdr),
                    Paragraph("Horario", st_tbl_hdr),
                    Paragraph("Duración", st_tbl_hdr),
                    Paragraph("Estado", st_tbl_hdr),
                ]
            ]
            for j in ver.jornadas:
                fecha_txt = j.fecha_sugerida.strftime("%d/%m/%Y") if j.fecha_sugerida else "Por definir"
                if j.sesiones:
                    hora_txt = ", ".join(
                        f"{s.inicio_utc.astimezone(tz).strftime('%H:%M')}–{s.fin_utc.astimezone(tz).strftime('%H:%M')}"
                        for s in j.sesiones
                    )
                else:
                    hora_txt = "Pendiente"
                clean_j_title = j.titulo
                if clean_j_title.lower().startswith(f"jornada {j.orden}"):
                    clean_j_title = clean_j_title.split("·", 1)[-1].strip()
                sched_rows.append(
                    [
                        Paragraph(f"#{j.orden} · {html.escape(clean_j_title)}", st_tbl_cell),
                        Paragraph(fecha_txt, st_meta_val),
                        Paragraph(hora_txt, st_meta_val),
                        Paragraph(f"{j.duracion_estimada_min} min", st_meta_val),
                        Paragraph(j.estado.value.upper(), st_tbl_cell),
                    ]
                )
            sched_tbl = Table(
                sched_rows,
                colWidths=[
                    usable_w * 0.40,
                    usable_w * 0.15,
                    usable_w * 0.17,
                    usable_w * 0.13,
                    usable_w * 0.15,
                ],
                repeatRows=1,
            )
            sched_tbl.setStyle(
                TableStyle(
                    [
                        ("BACKGROUND", (0, 0), (-1, 0), _NAVY),
                        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, _CLOUD_WHITE]),
                        ("GRID", (0, 0), (-1, -1), 0.5, _BORDER),
                        ("BOX", (0, 0), (-1, -1), 0.8, _NAVY),
                        ("TOPPADDING", (0, 0), (-1, -1), 4),
                        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
                        ("LEFTPADDING", (0, 0), (-1, -1), 5),
                        ("RIGHTPADDING", (0, 0), (-1, -1), 5),
                        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                    ]
                )
            )
            story.append(sched_tbl)
            story.append(Spacer(1, 5 * mm))

        # Secciones detalladas por jornada (KeepTogether + CondPageBreak)
        story.append(Paragraph("Desarrollo detallado por jornadas", st_h2))
        for j in ver.jornadas:
            fecha_txt = j.fecha_sugerida.strftime("%d/%m/%Y") if j.fecha_sugerida else "Sin fecha"
            if j.sesiones:
                hora_txt = ", ".join(
                    f"{s.inicio_utc.astimezone(tz).strftime('%H:%M')}–{s.fin_utc.astimezone(tz).strftime('%H:%M')}"
                    for s in j.sesiones
                )
            else:
                hora_txt = "Sin bloque asignado"

            clean_j_title = j.titulo
            if clean_j_title.lower().startswith(f"jornada {j.orden}"):
                clean_j_title = clean_j_title.split("·", 1)[-1].strip()
            hdr_line = (
                f"<b>Jornada {j.orden} · {html.escape(clean_j_title)}</b>  "
                f"<font color='#475569'>[{fecha_txt} · {hora_txt} · "
                f"{j.duracion_estimada_min} min · {j.estado.value.upper()}]</font>"
            )
            j_block: list[Any] = [
                CondPageBreak(34 * mm),
                Table(
                    [[Paragraph(hdr_line, st_body)]],
                    colWidths=[usable_w],
                    style=TableStyle(
                        [
                            ("BACKGROUND", (0, 0), (-1, -1), _CLOUD_WHITE),
                            ("LINEBEFORE", (0, 0), (0, -1), 3, _ELECTRIC_BLUE),
                            ("BOX", (0, 0), (-1, -1), 0.5, _BORDER),
                            ("LEFTPADDING", (0, 0), (-1, -1), 8),
                            ("RIGHTPADDING", (0, 0), (-1, -1), 8),
                            ("TOPPADDING", (0, 0), (-1, -1), 5),
                            ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
                        ]
                    ),
                ),
                Spacer(1, 1.8 * mm),
            ]
            for ins in j.instrucciones:
                mark = "[x]" if ins.completada else "[ ]"
                j_block.append(
                    Paragraph(
                        f"&nbsp;&nbsp;<b>{mark}</b> {ins.orden}. {html.escape(ins.contenido)}",
                        st_body,
                    )
                )
            if j.resultado_esperado:
                j_block.append(
                    Paragraph(
                        f"<i>Resultado esperado:</i> {html.escape(j.resultado_esperado)}",
                        st_tbl_cell,
                    )
                )
            if j.notas:
                j_block.append(
                    Paragraph(f"<i>Observaciones:</i> {html.escape(j.notas)}", st_tbl_cell)
                )
            j_block.append(Spacer(1, 3.5 * mm))
            story.append(KeepTogether(j_block))

        # Tabla opcional de trazabilidad entre versiones
        if request.include_version_history and len(plan.versiones) > 1:
            story.append(CondPageBreak(35 * mm))
            story.append(Paragraph("Historial de versiones del plan", st_h2))
            v_rows: list[list[Any]] = [
                [
                    Paragraph("Versión", st_tbl_hdr),
                    Paragraph("Fecha creación", st_tbl_hdr),
                    Paragraph("Meta / Margen", st_tbl_hdr),
                    Paragraph("Motivo de cambio", st_tbl_hdr),
                ]
            ]
            for v_item in plan.versiones:
                v_tag = f"v{v_item.numero_version}" + (
                    " (Vigente)" if v_item.id == plan.version_vigente_id else ""
                )
                v_dt = (
                    v_item.creado_en.astimezone(tz).strftime("%d/%m/%Y %H:%M")
                    if v_item.creado_en
                    else "N/D"
                )
                v_rows.append(
                    [
                        Paragraph(v_tag, st_meta_val),
                        Paragraph(v_dt, st_meta_val),
                        Paragraph(
                            f"{v_item.fecha_meta_planificacion.strftime('%d/%m/%Y')} "
                            f"({v_item.margen_aplicado_dias}d)",
                            st_meta_val,
                        ),
                        Paragraph(html.escape(v_item.motivo_cambio), st_tbl_cell),
                    ]
                )
            v_tbl = Table(
                v_rows,
                colWidths=[usable_w * 0.18, usable_w * 0.22, usable_w * 0.20, usable_w * 0.40],
                repeatRows=1,
            )
            v_tbl.setStyle(
                TableStyle(
                    [
                        ("BACKGROUND", (0, 0), (-1, 0), _NAVY),
                        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, _CLOUD_WHITE]),
                        ("GRID", (0, 0), (-1, -1), 0.5, _BORDER),
                        ("BOX", (0, 0), (-1, -1), 0.8, _NAVY),
                        ("TOPPADDING", (0, 0), (-1, -1), 4),
                        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
                        ("LEFTPADDING", (0, 0), (-1, -1), 5),
                        ("RIGHTPADDING", (0, 0), (-1, -1), 5),
                    ]
                )
            )
            story.append(v_tbl)

        watermark = (
            "HISTÓRICO"
            if (not is_current and request.include_historical_watermark)
            else ""
        )

        def _plan_canvas_factory(*c_args: Any, **c_kwargs: Any) -> NumberedCanvas:
            return NumberedCanvas(
                *c_args,
                footer_left=footer_left,
                footer_font=self._font_body,
                watermark_text=watermark,
                **c_kwargs,
            )

        doc.build(
            story,
            onFirstPage=_draw_plan_header,
            onLaterPages=_draw_plan_header,
            canvasmaker=_plan_canvas_factory,
        )
        return out_path
