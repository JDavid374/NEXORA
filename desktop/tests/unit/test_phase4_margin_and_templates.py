"""Pruebas unitarias Fase 4: MarginCalculator, plantillas SIGA, vencimiento y extractor offline."""

from __future__ import annotations

import zipfile
from datetime import date, datetime, time
from pathlib import Path
from zoneinfo import ZoneInfo

from nexora.domain.entities.tasks import compute_overdue_status
from nexora.domain.enums.domain_enums import OverdueStatus, TaskCategory
from nexora.domain.services.margin_calculator import MarginCalculator
from nexora.domain.services.siga_templates import DeterministicPlanTemplateService
from nexora.infrastructure.tasks.activity_document_extractor import (
    OfflineActivityDocumentExtractor,
)

BOGOTA = ZoneInfo("America/Bogota")


def test_margin_calculator_separates_three_dates_across_all_five_bands() -> None:
    """Separa fecha_entrega, margen_seguridad_dias y fecha_meta_planificacion sin alterar entrega."""
    calc = MarginCalculator()
    today = date(2026, 12, 8)

    # > 21 dias -> 7..14 dias antes
    r_long = calc.calculate(fecha_entrega=date(2027, 1, 15), today=today)
    assert r_long.banda_aplicada == "over_21_days"
    assert 7 <= r_long.margen_seguridad_dias <= 14
    assert r_long.fecha_entrega == date(2027, 1, 15)
    assert r_long.fecha_meta_planificacion < r_long.fecha_entrega

    # 8..21 dias -> 3..7 dias antes
    r_mid = calc.calculate(fecha_entrega=date(2026, 12, 22), today=today)
    assert r_mid.banda_aplicada == "days_8_to_21"
    assert 3 <= r_mid.margen_seguridad_dias <= 7

    # 3..7 dias -> 1..2 dias antes
    r_short = calc.calculate(fecha_entrega=date(2026, 12, 13), today=today)
    assert r_short.banda_aplicada == "days_3_to_7"
    assert 1 <= r_short.margen_seguridad_dias <= 2

    # 1..2 dias -> urgente
    r_urg = calc.calculate(fecha_entrega=date(2026, 12, 9), today=today)
    assert r_urg.banda_aplicada == "days_1_to_2"
    assert r_urg.es_urgente is True

    # Mismo dia -> margen 0
    r_same = calc.calculate(fecha_entrega=today, today=today)
    assert r_same.banda_aplicada == "same_day"
    assert r_same.margen_seguridad_dias == 0

    # Relajar margen NUNCA modifica fecha_entrega real
    relaxed = calc.relax_margin_toward_deadline(r_long, today=today)
    assert relaxed is not None
    assert relaxed.fecha_entrega == r_long.fecha_entrega
    assert relaxed.margen_seguridad_dias < r_long.margen_seguridad_dias
    assert relaxed.fecha_meta_planificacion > r_long.fecha_meta_planificacion


def test_deterministic_siga_templates_anti_fragmentation_and_all_8_categories() -> None:
    """Actividad de 60-90 min se programa en 1 sola jornada; >max_session se divide sin exceder tope."""
    svc = DeterministicPlanTemplateService()

    # Criterio de aceptacion Fase 4: actividad de 60-90 min -> exactamente 1 jornada
    for mins in (60, 90, 120):
        draft = svc.build_draft(
            nombre_actividad="Taller SQL",
            objetivos="Resolver consultas JOIN y subconsultas",
            categoria=TaskCategory.TALLER,
            tiempo_estimado_min=mins,
            max_session_minutes=120,
        )
        assert len(draft.jornadas) == 1
        assert draft.jornadas[0].duracion_estimada_min == mins
        assert len(draft.jornadas[0].instrucciones) >= 3

    # Actividad larga (270 min) con tope 120 min -> multiples jornadas coherentes <= 120 min
    long_draft = svc.build_draft(
        nombre_actividad="Proyecto Final",
        objetivos="Disenar e implementar sistema distribuido",
        categoria=TaskCategory.PROYECTO,
        tiempo_estimado_min=270,
        max_session_minutes=120,
    )
    assert len(long_draft.jornadas) >= 3
    assert all(j.duracion_estimada_min <= 120 for j in long_draft.jornadas)
    assert sum(j.duracion_estimada_min for j in long_draft.jornadas) == 270

    # Todas las 8 categorias SIGA producen plantillas validas offline
    for cat in TaskCategory:
        d = svc.build_draft(
            nombre_actividad=f"Actividad {cat.value}",
            objetivos="",
            categoria=cat,
            tiempo_estimado_min=180,
            max_session_minutes=90,
        )
        assert len(d.etapas) >= 2
        assert len(d.jornadas) >= 2


def test_independent_overdue_status_calculation() -> None:
    """overdue_status se calcula solo por reloj local (America/Bogota), independiente del estado."""
    now = datetime(2026, 12, 8, 12, 0, tzinfo=BOGOTA)
    assert compute_overdue_status(date(2026, 12, 15), now_local=now) == OverdueStatus.A_TIEMPO
    assert compute_overdue_status(date(2026, 12, 9), time(18, 0), now_local=now) == OverdueStatus.POR_VENCER
    assert compute_overdue_status(date(2026, 12, 8), time(10, 0), now_local=now) == OverdueStatus.VENCIDA


def test_offline_document_extractor_never_fabricates_missing_fields(tmp_path: Path) -> None:
    """Extractor offline lee TXT/DOCX y deja vacios (None) los campos no presentes en el archivo."""
    extractor = OfflineActivityDocumentExtractor()

    # 1. TXT sin fecha de entrega -> fecha_entrega debe quedar None (nunca inventada)
    txt_no_date = tmp_path / "guia_sin_fecha.txt"
    txt_no_date.write_text(
        "Taller de Estructuras de Datos\nImplementar arboles AVL y recorridos en Python.\n",
        encoding="utf-8",
    )
    d1 = extractor.extract_from_file(txt_no_date)
    assert d1.nombre == "Taller de Estructuras de Datos"
    assert d1.categoria == TaskCategory.TALLER
    assert d1.fecha_entrega is None
    assert d1.hora_entrega is None

    # 2. DOCX con fecha explicita y hora
    docx_path = tmp_path / "enunciado.docx"
    xml_doc = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        "<w:body>"
        "<w:p><w:r><w:t>Investigacion sobre Redes Neuronales</w:t></w:r></w:p>"
        "<w:p><w:r><w:t>Fecha de entrega: 18/12/2026 hora 23:59</w:t></w:r></w:p>"
        "<w:p><w:r><w:t>Tiempo estimado: 3 horas</w:t></w:r></w:p>"
        "</w:body></w:document>"
    )
    with zipfile.ZipFile(docx_path, "w") as zf:
        zf.writestr("word/document.xml", xml_doc)

    d2 = extractor.extract_from_file(docx_path)
    assert d2.nombre == "Investigacion sobre Redes Neuronales"
    assert d2.categoria == TaskCategory.INVESTIGACION
    assert d2.fecha_entrega == date(2026, 12, 18)
    assert d2.hora_entrega == time(23, 59)
    assert d2.tiempo_estimado_min == 180
