"""Pruebas de regresion Bloque D (Auditoria 2): HALLAZGO-09, HALLAZGO-11, HALLAZGO-12 y HALLAZGO-14."""

from __future__ import annotations

import shutil
from datetime import date
from pathlib import Path

import pytest
from reportlab.pdfgen import canvas as rl_canvas

from nexora.application.ports.ocr_port import OcrWordBox
from nexora.bootstrap import build_app_container
from nexora.domain.enums.domain_enums import ConfidenceLevel, ExtractionMethod
from nexora.domain.exceptions.errors import DomainValidationError
from nexora.domain.value_objects.confidence import ConfidenceAssessment
from nexora.domain.value_objects.date_validity import DateValidity
from nexora.infrastructure.pdf.academusoft_parser import AcademusoftParser


def _create_blank_scanned_pdf(pdf_path: Path) -> Path:
    """Crea un PDF valido de 1 pagina (842x1190) sin ninguna capa textual (simula escaneo)."""
    c = rl_canvas.Canvas(str(pdf_path), pagesize=(842, 1190))
    c.rect(50, 50, 740, 1080, stroke=1, fill=0)
    c.showPage()
    c.save()
    return pdf_path


class _FakeOcrAdapter:
    """Adaptador OCR simulado con cajas 2D que emulan un reporte Academusoft escaneado."""

    def __init__(self, *, available: bool = True) -> None:
        self._available = available
        self.calls: list[int] = []

    def is_available(self) -> bool:
        return self._available

    def extract_page_words(
        self,
        pdf_path: Path,
        page_index: int,
        *,
        dpi: int = 300,
    ) -> list[OcrWordBox]:
        _ = (pdf_path, dpi)
        self.calls.append(page_index)
        if page_index != 0:
            return []
        return [
            # Encabezado metadatos Academusoft (top 90..172)
            OcrWordBox("Fecha del Reporte: 06/12/2026 14:00", 60, 60, 260, 72, 96.0),
            OcrWordBox("UNIDAD REGIONAL", 80, 95, 220, 105, 95.0),
            OcrWordBox("PENSUM", 550, 95, 640, 105, 95.0),
            OcrWordBox("SEDE VALLEDUPAR", 80, 110, 240, 120, 95.0),
            OcrWordBox("V-0402-IS-D-07", 550, 110, 670, 120, 95.0),
            OcrWordBox("PROGRAMA", 80, 125, 200, 135, 95.0),
            OcrWordBox("PERIODO DEL PROGRAMA", 550, 125, 720, 135, 95.0),
            OcrWordBox("INGENIERIA DE SISTEMAS", 80, 140, 300, 150, 95.0),
            OcrWordBox("1 - 2027", 550, 140, 640, 150, 95.0),
            OcrWordBox("METODOLOGIA", 80, 155, 190, 165, 95.0),
            OcrWordBox("NIVEL", 300, 155, 360, 165, 95.0),
            OcrWordBox("MODALIDAD", 550, 155, 660, 165, 95.0),
            OcrWordBox("PRESENCIAL", 80, 168, 190, 178, 95.0),
            OcrWordBox("PREGRADO", 300, 168, 390, 178, 95.0),
            OcrWordBox("DIURNA", 550, 168, 630, 178, 95.0),
            # Listado de Docentes (antes de la barra de dias)
            OcrWordBox("LISTADO DE DOCENTES", 80, 185, 260, 195, 95.0),
            OcrWordBox("IDENTIFICACION", 80, 200, 180, 210, 95.0),
            OcrWordBox("NOMBRE DEL DOCENTE", 220, 200, 400, 210, 95.0),
            OcrWordBox("12345678", 80, 215, 160, 225, 95.0),
            OcrWordBox("MARIA PEREZ GOMEZ", 220, 215, 420, 225, 95.0),
            # Barra de encabezados de los 7 dias (top ~250)
            OcrWordBox("Lunes", 90, 250, 140, 264, 98.0),
            OcrWordBox("Martes", 190, 250, 240, 264, 98.0),
            OcrWordBox("Miércoles", 295, 250, 355, 264, 98.0),
            OcrWordBox("Jueves", 405, 250, 455, 264, 98.0),
            OcrWordBox("Viernes", 505, 250, 555, 264, 98.0),
            OcrWordBox("Sábado", 605, 250, 655, 264, 98.0),
            OcrWordBox("Domingo", 705, 250, 760, 264, 98.0),
            # Banda centrada de asignatura
            OcrWordBox("SS463 - BASE DE DATOS - Estado : ACTIVO", 260, 280, 580, 294, 97.0),
            # Tarjeta en columna Martes (x0~180..255)
            OcrWordBox("Grupo : 01-CAMPUS", 180, 310, 255, 322, 95.0),
            OcrWordBox("12345678", 180, 326, 240, 338, 95.0),
            OcrWordBox("303-INFORMATICA", 180, 342, 255, 354, 95.0),
            OcrWordBox("10:00 - 11:59", 180, 358, 250, 370, 95.0),
            OcrWordBox("08-02-2027", 180, 374, 245, 386, 95.0),
            OcrWordBox("21-06-2027", 180, 390, 245, 402, 95.0),
        ]


def test_hallazgo_11_ocr_fallback_extracts_metadata_columns_teachers_and_cards(
    tmp_path: Path,
) -> None:
    """HALLAZGO-11: un PDF escaneado (0 chars) usa OCR para metadatos, columnas, docentes y tarjetas."""
    scanned_pdf = _create_blank_scanned_pdf(tmp_path / "scanned_2027_1.pdf")
    fake_ocr = _FakeOcrAdapter(available=True)
    parser = AcademusoftParser(ocr_adapter=fake_ocr)

    doc = parser.extract_academusoft_offer(scanned_pdf)
    assert doc.extraction_method == ExtractionMethod.OCR
    assert doc.periodo_codigo == "2027-1"
    assert doc.programa == "INGENIERIA DE SISTEMAS"
    assert doc.pensum == "V-0402-IS-D-07"
    assert len(doc.teachers) == 1
    assert doc.teachers[0].identificacion == "12345678"
    assert doc.teachers[0].nombre_completo == "MARIA PEREZ GOMEZ"

    # La calibracion debe haber detectado Lunes..Domingo desde OCR (sin fallback por defecto)
    assert not any(w.code == "DEFAULT_COLUMN_CALIBRATION" for w in doc.warnings)
    # Cache de spans: OCR se invoca exactamente 1 vez por pagina
    assert fake_ocr.calls == [0]

    assert len(doc.subjects) == 1
    subj = doc.subjects[0]
    assert subj.codigo == "SS463"
    assert len(subj.sessions) == 1
    ses = subj.sessions[0]
    assert ses.day_of_week == 2  # Martes
    assert ses.hora_inicio_min == 600
    assert ses.hora_fin_min == 720
    assert ses.canonical_location == "303-INFORMATICA"
    assert ses.teacher_identifications == ["12345678"]


def test_hallazgo_11_ocr_unavailable_emits_clear_warning_without_crashing(tmp_path: Path) -> None:
    """HALLAZGO-11: si OCR no esta instalado, emite SCANNED_PDF_NO_OCR limpiamente."""
    scanned_pdf = _create_blank_scanned_pdf(tmp_path / "scanned_no_ocr.pdf")
    parser = AcademusoftParser(ocr_adapter=_FakeOcrAdapter(available=False))

    doc = parser.extract_academusoft_offer(scanned_pdf)
    assert any(w.code == "SCANNED_PDF_NO_OCR" for w in doc.warnings)


def test_hallazgo_14_value_objects_and_clean_shutdown_releases_log_handles(tmp_path: Path) -> None:
    """HALLAZGO-14: DateValidity, ConfidenceAssessment y cierre limpio de nexora.log en Windows."""
    v1 = DateValidity(date(2027, 2, 1), date(2027, 4, 15))
    v2 = DateValidity(date(2027, 4, 16), date(2027, 6, 20))
    v3 = DateValidity(date(2027, 3, 1), date(2027, 5, 1))
    assert v1.overlaps(v2) is False
    assert v1.overlaps(v3) is True
    with pytest.raises(DomainValidationError):
        DateValidity(date(2027, 6, 1), date(2027, 2, 1))

    ca = ConfidenceAssessment(score=88.5, level=ConfidenceLevel.ALTA, evidence={"origen": "2026-2"})
    assert ca.level == ConfidenceLevel.ALTA and ca.score == 88.5

    # Verificar que AppContainer.shutdown() cierra los FileHandlers de nexora.log (sin WinError 32)
    sandbox = tmp_path / "win_cleanup_check"
    container = build_app_container(
        config_dir_override=sandbox / "cfg",
        data_dir_override=sandbox / "data",
    )
    assert container.shutdown() is True
    # Si el handler de nexora.log quedara abierto, rmtree lanzaria PermissionError en Windows
    shutil.rmtree(sandbox)
    assert not sandbox.exists()
