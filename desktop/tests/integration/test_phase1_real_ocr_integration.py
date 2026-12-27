"""Pruebas de integracion con OCR real (Tesseract) para regularizacion O-02 (Fases 1, 2 y 4)."""

from __future__ import annotations

import copy
import io
import shutil
from datetime import date
from pathlib import Path
from typing import Any

import pdfplumber
import pypdfium2 as pdfium
import pytest
from PIL import Image, ImageDraw
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas as rl_canvas
from sqlalchemy import text

from nexora.application.dto.planner_dto import ImportOfferCommand
from nexora.application.dto.schedule_dto import GenerateSchedulesCommand
from nexora.application.ports.ocr_port import OcrExecutionError, OcrWordBox
from nexora.application.services.event_bus import DomainEvent
from nexora.application.use_cases.planner.import_academic_offer import ImportAcademicOfferUseCase
from nexora.bootstrap import build_app_container
from nexora.domain.entities.ingestion import ImportWarning, ParsedOfferDocument
from nexora.domain.entities.schedule import SchedulePreferences
from nexora.domain.enums.domain_enums import (
    ExtractionMethod,
    NotificationLevel,
    TaskCategory,
)
from nexora.domain.exceptions.errors import DomainValidationError
from nexora.infrastructure.pdf.academusoft_parser import AcademusoftParser
from nexora.infrastructure.pdf.ocr_fallback import PyTesseractOcrAdapter
from nexora.infrastructure.pdf.schedule_pdf_importer import SchedulePdfImporter
from nexora.infrastructure.tasks.activity_document_extractor import OfflineActivityDocumentExtractor

FIXTURES_PDF_DIR = Path(__file__).resolve().parents[1] / "fixtures" / "pdfs"


def _rasterize_pdf_to_scanned_pdf(src_pdf: Path, dst_pdf: Path, *, page_indices: tuple[int, ...]) -> Path:
    """Convierte paginas reales de un PDF en un PDF escaneado puro (solo imagen 300 DPI, 0 chars)."""
    pdf_in = pdfium.PdfDocument(str(src_pdf))
    c: rl_canvas.Canvas | None = None
    try:
        for idx in page_indices:
            pg = pdf_in[idx]
            w_pt, h_pt = pg.get_size()
            img = pg.render(scale=300.0 / 72.0).to_pil()
            pg.close()
            if c is None:
                c = rl_canvas.Canvas(str(dst_pdf), pagesize=(w_pt, h_pt))
            else:
                c.setPageSize((w_pt, h_pt))
            buf = io.BytesIO()
            img.save(buf, format="PNG")
            buf.seek(0)
            c.drawImage(ImageReader(buf), 0, 0, width=w_pt, height=h_pt)
            c.showPage()
    finally:
        pdf_in.close()
    assert c is not None
    c.save()

    # Confirmar empiricamente que el PDF resultante tiene 0 caracteres vectoriales
    with pdfplumber.open(dst_pdf) as check_pdf:
        assert all(len(p.chars) == 0 for p in check_pdf.pages)
    return dst_pdf


def _create_vector_activity_pdf(dst_pdf: Path) -> Path:
    c = rl_canvas.Canvas(str(dst_pdf), pagesize=(612, 792))
    c.setFont("Helvetica-Bold", 14)
    c.drawString(60, 720, "Taller de Estructuras de Datos Avanzadas")
    c.setFont("Helvetica", 12)
    c.drawString(60, 690, "Implementar arbol AVL y resolver 8 ejercicios propuestos.")
    c.drawString(60, 665, "Fecha de entrega: 2026-12-22 Hora: 18:30")
    c.drawString(60, 640, "Duracion estimada: 2 horas")
    c.showPage()
    c.save()
    return dst_pdf


def _create_unreadable_noise_pdf(dst_pdf: Path) -> Path:
    """Crea un PDF escaneado de 1 pagina con solo un rectangulo vacio / ruido grafico sin texto."""
    img = Image.new("RGB", (1200, 1600), color=(248, 248, 248))
    draw = ImageDraw.Draw(img)
    draw.rectangle((100, 100, 1100, 1500), outline=(180, 180, 180), width=4)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    buf.seek(0)
    c = rl_canvas.Canvas(str(dst_pdf), pagesize=(612, 792))
    c.drawImage(ImageReader(buf), 0, 0, width=612, height=792)
    c.showPage()
    c.save()
    return dst_pdf


class _SpyOcrAdapter:
    """Adaptador espia para probar que los PDFs digitales nativos NUNCA invocan OCR."""

    def __init__(self) -> None:
        self.calls: int = 0

    def is_available(self) -> bool:
        return True

    def extract_page_words(
        self, pdf_path: Path, page_index: int, *, dpi: int = 300
    ) -> list[OcrWordBox]:
        _ = (pdf_path, page_index, dpi)
        self.calls += 1
        return []

    def extract_pdf_page_text(self, pdf_path: Path, page_index: int, *, dpi: int = 300) -> str:
        _ = (pdf_path, page_index, dpi)
        self.calls += 1
        return ""

    def extract_image_text(self, image_path: Path) -> str:
        _ = image_path
        self.calls += 1
        return ""


def test_o02_tesseract_detection_languages_and_controlled_fallback(tmp_path: Path) -> None:
    """Verifica autodeteccion real de Tesseract en Windows, idiomas spa/eng y fallbacks controlados."""
    adapter = PyTesseractOcrAdapter()
    assert adapter.is_available() is True
    exe = adapter.resolve_tesseract_executable()
    assert exe is not None and exe.is_file()

    langs = adapter.get_available_languages()
    assert "spa" in langs, f"Se requiere idioma 'spa' instalado; encontrados: {langs}"
    assert "eng" in langs, f"Se requiere idioma 'eng' instalado; encontrados: {langs}"
    assert adapter.select_language() == "spa"
    assert adapter.last_selected_language == "spa"

    # 1. Fallback controlado spa -> eng cuando falta spa.traineddata
    tessdata_src = adapter.resolve_tessdata_dir(exe)
    assert tessdata_src is not None
    eng_only_dir = tmp_path / "tessdata_eng_only"
    eng_only_dir.mkdir()
    shutil.copy2(tessdata_src / "eng.traineddata", eng_only_dir / "eng.traineddata")

    eng_adapter = PyTesseractOcrAdapter(
        tesseract_cmd=exe,
        tessdata_dir=eng_only_dir,
        preferred_languages=("spa", "eng"),
    )
    assert eng_adapter.get_available_languages() == ["eng"]
    assert eng_adapter.select_language() == "eng"
    assert eng_adapter.last_selected_language == "eng"

    # Validar extraccion real de texto usando el fallback 'eng'
    vec_pdf = _create_vector_activity_pdf(tmp_path / "activity_vec.pdf")
    scanned_pdf = _rasterize_pdf_to_scanned_pdf(vec_pdf, tmp_path / "activity_scan.pdf", page_indices=(0,))
    extracted_eng = eng_adapter.extract_pdf_page_text(scanned_pdf, 0)
    assert "Taller" in extracted_eng or "Estructuras" in extracted_eng

    # 2. Directorio tessdata vacio -> error controlado OCR_LANGUAGE_MISSING
    empty_tessdata = tmp_path / "tessdata_empty"
    empty_tessdata.mkdir()
    no_lang_adapter = PyTesseractOcrAdapter(tesseract_cmd=exe, tessdata_dir=empty_tessdata)
    with pytest.raises(OcrExecutionError) as exc_lang:
        no_lang_adapter.select_language()
    assert exc_lang.value.code == "OCR_LANGUAGE_MISSING"

    # 3. Binario ausente -> is_available() == False y degradacion limpia
    missing_adapter = PyTesseractOcrAdapter(tesseract_cmd=tmp_path / "nonexistent_tesseract.exe")
    assert missing_adapter.is_available() is False
    assert missing_adapter.extract_page_words(scanned_pdf, 0) == []
    assert missing_adapter.extract_pdf_page_text(scanned_pdf, 0) == ""


def test_o02_digital_native_pdfs_never_invoke_ocr(tmp_path: Path) -> None:
    """PDFs digitales nativos (Academusoft y Tasks) usan extraccion vectorial con 0 llamadas OCR."""
    spy = _SpyOcrAdapter()

    # 1. Oferta Academusoft digital nativa
    parser = AcademusoftParser(ocr_adapter=spy)
    doc = parser.extract_academusoft_offer(FIXTURES_PDF_DIR / "Consultar-Horario_2027-1.pdf")
    assert doc.extraction_method == ExtractionMethod.VECTORIAL
    assert doc.periodo_codigo == "2027-1"
    assert len(doc.subjects) == 29
    assert spy.calls == 0

    # 2. Enunciado PDF digital nativo en Tasks (Fase 4)
    vec_act_pdf = _create_vector_activity_pdf(tmp_path / "taller_digital.pdf")
    extractor = OfflineActivityDocumentExtractor(ocr_adapter=spy)
    draft = extractor.extract_from_file(vec_act_pdf)
    assert "Taller de Estructuras de Datos Avanzadas" in draft.nombre
    assert draft.categoria == TaskCategory.TALLER
    assert draft.fecha_entrega == date(2026, 12, 22)
    assert draft.tiempo_estimado_min == 120
    assert spy.calls == 0


def test_o02_real_tesseract_scanned_academusoft_pdf_end_to_end_import_and_highs(
    tmp_path: Path,
) -> None:
    """Flujo real completo: PDF Academusoft escaneado (0 chars) -> Tesseract -> SQLite -> HiGHS."""
    scanned_offer = _rasterize_pdf_to_scanned_pdf(
        FIXTURES_PDF_DIR / "Consultar-Horario_2027-1.pdf",
        tmp_path / "Consultar-Horario_2027-1_ESCANEADO.pdf",
        page_indices=(0, 1),
    )

    container = build_app_container(
        config_dir_override=tmp_path / "cfg",
        data_dir_override=tmp_path / "data",
    )
    try:
        # El contenedor de produccion ya inyecta AcademusoftParser(ocr_adapter=PyTesseractOcrAdapter())
        summary = container.import_offer_uc.execute(
            ImportOfferCommand(
                pdf_path=scanned_offer,
                es_objetivo=True,
                es_historico=False,
            )
        )
        assert summary.asignaturas_procesadas >= 5
        assert summary.grupos_procesados >= 10
        assert summary.sesiones_totales >= 25
        assert any(w.code == "OCR_FALLBACK_USED" for w in summary.advertencias)
        assert not any(w.code == "DEFAULT_COLUMN_CALIBRATION" for w in summary.advertencias)

        with container.create_uow() as uow:
            periods = uow.academic_repo.list_periods()
            assert len(periods) == 1
            assert periods[0]["codigo"] == "2027-1"
            assert periods[0]["programa"] == "INGENIERIA DE SISTEMAS"

        # Verificar integracion real con Fase 2 (solver HiGHS MILP sobre los grupos extraidos por OCR)
        gen = container.generate_schedules_uc.execute(
            GenerateSchedulesCommand(
                preferences=SchedulePreferences(
                    periodo_id=summary.periodo_id,
                    asignaturas_codigos=["FS202", "HM201", "MT104"],
                    max_alternatives=2,
                )
            )
        )
        assert gen.alternativas, "HiGHS debe generar horario valido a partir de la oferta OCR"
        assert len(gen.alternativas[0].grupos) == 3
        assert {g.asignatura_codigo for g in gen.alternativas[0].grupos} == {
            "FS202",
            "HM201",
            "MT104",
        }
    finally:
        container.shutdown()


def test_o02_scanned_without_ocr_unreadable_corrupt_and_engine_error_never_pollute_db(
    qtbot: Any,
    tmp_path: Path,
) -> None:
    """Sin OCR, ilegible, corrupto o error de motor OCR nunca persisten periodos fantasma en SQLite."""
    scanned_real = _rasterize_pdf_to_scanned_pdf(
        FIXTURES_PDF_DIR / "Consultar-Horario_2027-1.pdf",
        tmp_path / "scanned_real.pdf",
        page_indices=(0,),
    )
    unreadable_pdf = _create_unreadable_noise_pdf(tmp_path / "unreadable_blank.pdf")
    corrupt_pdf = tmp_path / "corrupt.pdf"
    corrupt_pdf.write_bytes(b"%PDF-1.7\nCORRUPT_GARBAGE_BYTES_000000")

    container = build_app_container(
        config_dir_override=tmp_path / "cfg",
        data_dir_override=tmp_path / "data",
    )
    try:
        # 1. PDF escaneado sin Tesseract disponible -> DomainValidationError(SCANNED_PDF_NO_OCR)
        no_ocr_adapter = PyTesseractOcrAdapter(tesseract_cmd=tmp_path / "no_tesseract.exe")
        uc_no_ocr = ImportAcademicOfferUseCase(
            pdf_extractor=AcademusoftParser(ocr_adapter=no_ocr_adapter),
            uow_factory=container.create_uow,
            event_bus=container.event_bus,
        )
        with pytest.raises(DomainValidationError) as exc_no_ocr:
            uc_no_ocr.execute(ImportOfferCommand(pdf_path=scanned_real, es_objetivo=True))
        assert exc_no_ocr.value.code == "SCANNED_PDF_NO_OCR"

        # 2. PDF escaneado ilegible (sin texto reconocible) con Tesseract real -> UNREADABLE_SCANNED_PDF
        with pytest.raises(DomainValidationError) as exc_unread:
            container.import_offer_uc.execute(
                ImportOfferCommand(pdf_path=unreadable_pdf, es_objetivo=True)
            )
        assert exc_unread.value.code == "UNREADABLE_SCANNED_PDF"

        # 3. PDF corrupto -> CORRUPT_PDF controlado (sin excepcion cruda de pdfminer)
        with pytest.raises(DomainValidationError) as exc_corrupt:
            container.import_offer_uc.execute(
                ImportOfferCommand(pdf_path=corrupt_pdf, es_objetivo=True)
            )
        assert exc_corrupt.value.code == "CORRUPT_PDF"

        # 4. Error interno del motor OCR (tessdata vacio) -> OCR_EXECUTION_ERROR
        empty_td = tmp_path / "empty_td"
        empty_td.mkdir()
        broken_ocr = PyTesseractOcrAdapter(tessdata_dir=empty_td)
        uc_broken_ocr = ImportAcademicOfferUseCase(
            pdf_extractor=AcademusoftParser(ocr_adapter=broken_ocr),
            uow_factory=container.create_uow,
            event_bus=container.event_bus,
        )
        with pytest.raises(DomainValidationError) as exc_engine:
            uc_broken_ocr.execute(ImportOfferCommand(pdf_path=scanned_real, es_objetivo=True))
        assert exc_engine.value.code == "OCR_EXECUTION_ERROR"

        # 5. Confirmar CERO periodos fantasma ('DESCONOCIDO') ni registros vacios en SQLite
        with container.create_uow() as uow:
            assert uow.academic_repo.list_periods() == []

        # 6. Verificar que PlannerImportViewModel reporta ERROR (nunca SUCCESS) ante fallo de importacion
        notices: list[tuple[str, str, NotificationLevel]] = []
        container.notifier.register_listener(
            lambda title, message, level: notices.append((title, message, level))
        )
        container.planner_import_vm.importPdf(str(unreadable_pdf), True)
        qtbot.waitUntil(
            lambda: len(notices) >= 1 and not container.planner_import_vm.busy,
            timeout=15000,
        )
        assert notices[-1][2] == NotificationLevel.ERROR
        assert all(lvl != NotificationLevel.SUCCESS for _, _, lvl in notices)
        with container.create_uow() as uow:
            assert uow.academic_repo.list_periods() == []
    finally:
        container.shutdown()


def test_o02_activity_extractor_real_ocr_scanned_pdf_and_unreadable_image(tmp_path: Path) -> None:
    """Fase 4: extraccion OCR real en PDF escaneado de actividad, sin OCR, imagen corrupta y PDF corrupto."""
    vec_act_pdf = _create_vector_activity_pdf(tmp_path / "enunciado_vec.pdf")
    scanned_act_pdf = _rasterize_pdf_to_scanned_pdf(
        vec_act_pdf, tmp_path / "enunciado_escaneado.pdf", page_indices=(0,)
    )
    unreadable_pdf = _create_unreadable_noise_pdf(tmp_path / "enunciado_ilegible.pdf")
    corrupt_pdf = tmp_path / "enunciado_corrupto.pdf"
    corrupt_pdf.write_bytes(b"NOT_A_VALID_PDF")
    corrupt_img = tmp_path / "imagen_corrupta.png"
    corrupt_img.write_bytes(b"NOT_A_VALID_PNG_IMAGE")

    # 1. PDF escaneado real con Tesseract real -> extrae titulo, categoria, fecha, hora y duracion
    real_ext = OfflineActivityDocumentExtractor(ocr_adapter=PyTesseractOcrAdapter())
    draft_ok = real_ext.extract_from_file(scanned_act_pdf)
    assert "Taller" in draft_ok.nombre
    assert draft_ok.categoria == TaskCategory.TALLER
    assert draft_ok.fecha_entrega == date(2026, 12, 22)
    assert draft_ok.hora_entrega is not None and draft_ok.hora_entrega.strftime("%H:%M") == "18:30"
    assert draft_ok.tiempo_estimado_min == 120
    assert "OCR offline completada" in draft_ok.notas_extraccion

    # 2. PDF escaneado sin OCR disponible -> degradacion controlada sin inventar campos
    no_ocr_ext = OfflineActivityDocumentExtractor(
        ocr_adapter=PyTesseractOcrAdapter(tesseract_cmd=tmp_path / "missing_tesseract.exe")
    )
    draft_no_ocr = no_ocr_ext.extract_from_file(scanned_act_pdf)
    assert draft_no_ocr.nombre == ""
    assert draft_no_ocr.fecha_entrega is None
    assert "PDF escaneado" in draft_no_ocr.notas_extraccion
    assert "OCR no disponible" in draft_no_ocr.notas_extraccion

    # 3. PDF escaneado ilegible con Tesseract real -> borrador vacio controlado
    draft_unread = real_ext.extract_from_file(unreadable_pdf)
    assert draft_unread.nombre == ""
    assert "ilegible" in draft_unread.notas_extraccion.lower()

    # 4. Imagen no reconocible/corrupta -> error OCR capturado y borrador vacio controlado
    with pytest.raises(OcrExecutionError) as exc_img:
        PyTesseractOcrAdapter().extract_image_text(corrupt_img)
    assert exc_img.value.code == "UNREADABLE_IMAGE"
    draft_bad_img = real_ext.extract_from_file(corrupt_img)
    assert draft_bad_img.nombre == ""
    assert "No se pudo reconocer la imagen" in draft_bad_img.notas_extraccion

    # 5. PDF corrupto -> DomainValidationError(CORRUPT_PDF)
    with pytest.raises(DomainValidationError) as exc_pdf:
        real_ext.extract_from_file(corrupt_pdf)
    assert exc_pdf.value.code == "CORRUPT_PDF"


def test_o02_schedule_pdf_importer_differentiates_corrupt_scanned_and_unsupported(
    tmp_path: Path,
) -> None:
    """SchedulePdfImporter diferencia claramente PDF corrupto, escaneado y formato no compatible."""
    importer = SchedulePdfImporter()

    corrupt_pdf = tmp_path / "corrupt_sched.pdf"
    corrupt_pdf.write_bytes(b"CORRUPT_DATA")
    with pytest.raises(DomainValidationError) as exc_c:
        importer.parse_schedule_pdf(corrupt_pdf)
    assert exc_c.value.code == "CORRUPT_PDF"

    scanned_pdf = _create_unreadable_noise_pdf(tmp_path / "scanned_sched.pdf")
    with pytest.raises(DomainValidationError) as exc_s:
        importer.parse_schedule_pdf(scanned_pdf)
    assert exc_s.value.code == "SCANNED_SCHEDULE_PDF"

    other_digital = _create_vector_activity_pdf(tmp_path / "other_digital.pdf")
    with pytest.raises(DomainValidationError) as exc_u:
        importer.parse_schedule_pdf(other_digital)
    assert exc_u.value.code == "UNSUPPORTED_SCHEDULE_PDF"


def _rasterize_academusoft_with_masked_period_header(src_pdf: Path, dst_pdf: Path) -> Path:
    """Rasteriza pag. 1 de Academusoft a 300 DPI enmascarando el recuadro de periodo (OCR parcial)."""
    pdf_in = pdfium.PdfDocument(str(src_pdf))
    try:
        pg = pdf_in[0]
        w_pt, h_pt = pg.get_size()
        scale = 300.0 / 72.0
        img = pg.render(scale=scale).to_pil().convert("RGB")
        pg.close()
    finally:
        pdf_in.close()

    # Cubrir exclusivamente la zona del encabezado 'Periodo del Programa' y su valor ('1 - 2027')
    draw = ImageDraw.Draw(img)
    draw.rectangle(
        (int(580 * scale), int(118 * scale), int(730 * scale), int(147 * scale)),
        fill=(255, 255, 255),
    )

    buf = io.BytesIO()
    img.save(buf, format="PNG")
    buf.seek(0)
    c = rl_canvas.Canvas(str(dst_pdf), pagesize=(w_pt, h_pt))
    c.drawImage(ImageReader(buf), 0, 0, width=w_pt, height=h_pt)
    c.showPage()
    c.save()

    with pdfplumber.open(dst_pdf) as check_pdf:
        assert all(len(p.chars) == 0 for p in check_pdf.pages)
    return dst_pdf


def _db_academic_row_counts(container: Any) -> dict[str, int]:
    tables = (
        "periodos_academicos",
        "asignaturas",
        "grupos",
        "sesiones_clase",
        "fuentes_documento",
        "registros_importacion",
    )
    with container.engine.connect() as conn:
        return {
            tbl: int(conn.execute(text(f'SELECT COUNT(*) FROM "{tbl}"')).scalar() or 0)
            for tbl in tables
        }


def test_o02_h01_rejects_invalid_or_unknown_academic_period_before_persisting(
    tmp_path: Path,
) -> None:
    """O02-H01: documento con asignaturas/sesiones pero periodo DESCONOCIDO/vacio/invalido se rechaza sin mutar SQLite."""
    base_doc = AcademusoftParser().extract_academusoft_offer(
        FIXTURES_PDF_DIR / "Consultar-Horario_2027-1.pdf"
    )
    assert base_doc.subjects and any(s.sessions for s in base_doc.subjects)
    assert base_doc.periodo_codigo == "2027-1"

    container = build_app_container(
        config_dir_override=tmp_path / "cfg",
        data_dir_override=tmp_path / "data",
    )
    imported_events: list[DomainEvent] = []
    container.event_bus.subscribe("planner.offer_imported", imported_events.append)

    try:
        # 1. Pre-poblar un periodo valido existente en SQLite para verificar que nunca se altera
        seed_summary = container.import_offer_uc.execute(
            ImportOfferCommand(
                pdf_path=FIXTURES_PDF_DIR / "Consultar-Horario_2027-1.pdf",
                es_objetivo=True,
                es_historico=False,
            )
        )
        assert seed_summary.asignaturas_procesadas == 29
        assert len(imported_events) == 1
        imported_events.clear()

        counts_before = _db_academic_row_counts(container)
        with container.create_uow() as uow:
            periods_before = uow.academic_repo.list_periods()

        class _StaticDocExtractor:
            def __init__(self, doc: ParsedOfferDocument) -> None:
                self._doc = doc

            def extract_academusoft_offer(self, pdf_path: Path) -> ParsedOfferDocument:
                _ = pdf_path
                return self._doc

        # 2. Casos invalidos con asignaturas y sesiones presentes: DESCONOCIDO, vacio, formato invalido y anio/semestre incoherente
        invalid_cases: list[tuple[str, int, int, str, list[ImportWarning]]] = [
            ("DESCONOCIDO", 0, 0, "a" * 64, []),
            ("", 0, 0, "b" * 64, []),
            ("   ", 0, 0, "c" * 64, []),
            ("2027-3", 2027, 3, "d" * 64, []),
            ("PRIMER-SEMESTRE", 0, 0, "e" * 64, []),
            ("2027-1", 0, 0, "f" * 64, []),
            (
                "DESCONOCIDO",
                0,
                0,
                "1" * 64,
                [ImportWarning(code="OCR_FALLBACK_USED", message="OCR parcial")],
            ),
        ]
        dummy_pdf = tmp_path / "dummy.pdf"
        dummy_pdf.write_bytes(b"%PDF-1.4")

        for p_code, anio, sem, sha, extra_warnings in invalid_cases:
            bad_doc = copy.deepcopy(base_doc)
            bad_doc.periodo_codigo = p_code
            bad_doc.anio = anio
            bad_doc.semestre = sem
            bad_doc.sha256 = sha
            bad_doc.extraction_method = (
                ExtractionMethod.OCR if extra_warnings else ExtractionMethod.VECTORIAL
            )
            bad_doc.warnings = list(extra_warnings)

            uc = ImportAcademicOfferUseCase(
                pdf_extractor=_StaticDocExtractor(bad_doc),
                uow_factory=container.create_uow,
                event_bus=container.event_bus,
            )
            with pytest.raises(DomainValidationError) as exc_info:
                uc.execute(ImportOfferCommand(pdf_path=dummy_pdf, es_objetivo=True))
            assert exc_info.value.code == "INVALID_ACADEMIC_PERIOD"
            assert _db_academic_row_counts(container) == counts_before
            assert imported_events == []

        # 3. Escenario REAL con Tesseract: PDF escaneado con asignaturas/sesiones reconocidas pero periodo ilegible
        partial_ocr_pdf = _rasterize_academusoft_with_masked_period_header(
            FIXTURES_PDF_DIR / "Consultar-Horario_2027-1.pdf",
            tmp_path / "scanned_partial_no_period.pdf",
        )
        # Confirmar primero que Tesseract real SI extrae asignaturas/sesiones pero periodo DESCONOCIDO
        real_partial_doc = AcademusoftParser(ocr_adapter=PyTesseractOcrAdapter()).extract_academusoft_offer(
            partial_ocr_pdf
        )
        assert real_partial_doc.extraction_method == ExtractionMethod.OCR
        assert len(real_partial_doc.subjects) >= 4
        assert any(bool(s.sessions) for s in real_partial_doc.subjects)
        assert real_partial_doc.periodo_codigo == "DESCONOCIDO"

        # Al pasar por el caso de uso real debe rechazarse antes de abrir SQLite y sin eventos
        with pytest.raises(DomainValidationError) as exc_real_partial:
            container.import_offer_uc.execute(
                ImportOfferCommand(pdf_path=partial_ocr_pdf, es_objetivo=True)
            )
        assert exc_real_partial.value.code == "INVALID_ACADEMIC_PERIOD"
        assert _db_academic_row_counts(container) == counts_before
        with container.create_uow() as uow:
            assert uow.academic_repo.list_periods() == periods_before
        assert imported_events == []

        # 4. Documento con periodo valido y datos academicos validos sigue siendo aceptado
        valid_summary = container.import_offer_uc.execute(
            ImportOfferCommand(
                pdf_path=FIXTURES_PDF_DIR / "Consultar-Horario_2026-2.pdf",
                es_objetivo=False,
                es_historico=True,
            )
        )
        assert valid_summary.asignaturas_procesadas > 0
        assert valid_summary.sesiones_totales > 0
        assert len(imported_events) == 1
        assert imported_events[0].payload["periodo_codigo"] == "2026-2"
        with container.create_uow() as uow:
            codes = sorted(str(p["codigo"]) for p in uow.academic_repo.list_periods())
            assert codes == ["2026-2", "2027-1"]
    finally:
        container.shutdown()
