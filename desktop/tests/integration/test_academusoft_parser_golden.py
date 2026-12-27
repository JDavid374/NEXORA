"""Pruebas Golden sobre los 4 PDF reales de Academusoft 4.0 (60 paginas verificadas)."""

from __future__ import annotations

from pathlib import Path

import pytest

from nexora.domain.enums.domain_enums import ExtractionMethod, GroupCategory, LocationZone
from nexora.infrastructure.pdf.academusoft_parser import AcademusoftParser

FIXTURES_DIR = Path(__file__).resolve().parents[1] / "fixtures" / "pdfs"
FATAL_WARN_CODES = frozenset(
    {"CARD_MISSING_TIME", "CARD_INCOMPLETE_DATES", "ORPHAN_LINE_BEFORE_GROUP"}
)


@pytest.fixture(scope="module")
def parser() -> AcademusoftParser:
    return AcademusoftParser()


def test_golden_2027_1_preliminary_offer(parser: AcademusoftParser) -> None:
    doc = parser.extract_academusoft_offer(FIXTURES_DIR / "Consultar-Horario_2027-1.pdf")

    assert doc.extraction_method == ExtractionMethod.VECTORIAL
    assert doc.total_pages == 7
    assert doc.periodo_codigo == "2027-1"
    assert doc.programa == "INGENIERIA DE SISTEMAS"
    assert doc.pensum == "V-0402-IS-D-07"
    assert len(doc.teachers) == 0  # "No se encontraron registros."
    assert len(doc.subjects) == 29

    fatal = [w for w in doc.warnings if w.code in FATAL_WARN_CODES]
    assert fatal == [], f"Advertencias fatales en 2027-1: {fatal}"

    by_code = {s.codigo: s for s in doc.subjects}
    # 9 grupos de UPC09 presentes y con NREF/NDOC en oferta preliminar
    upc09_groups = sorted({c.codigo_canonico for c in by_code["UPC09"].sessions})
    assert len(upc09_groups) == 9
    assert all(c.es_nref and c.tiene_ndoc for c in by_code["UPC09"].sessions)

    # Costura cross-page verificada (p. ej. UPC01 pag 6->7 Grupo 33-PRIMER SEMESTRE)
    upc01_cross = {c.codigo_canonico for c in by_code["UPC01"].sessions if c.page_end > c.page_start}
    assert "33-PRIMER SEMESTRE" in upc01_cross


def test_golden_2026_2_coteaching_atypical_time_and_upc_metadata(parser: AcademusoftParser) -> None:
    doc = parser.extract_academusoft_offer(FIXTURES_DIR / "Consultar-Horario_2026-2.pdf")

    assert doc.total_pages == 20
    assert doc.periodo_codigo == "2026-2"
    assert len(doc.teachers) == 152
    fatal = [w for w in doc.warnings if w.code in FATAL_WARN_CODES]
    assert fatal == []

    # Verificar los 2 casos reales de co-docencia (SS105 G02 y SS303 G04)
    co_teaching = {
        (s.codigo, c.numero_grupo): set(c.teacher_identifications)
        for s in doc.subjects
        for c in s.sessions
        if len(c.teacher_identifications) >= 2
    }
    assert co_teaching.get(("SS105", "02")) == {"12722868", "77095451"}
    assert co_teaching.get(("SS303", "04")) == {"49608569", "77196259"}

    # Verificar alerta de franja atipica 18:00 - 19:39 en UPC23 G07
    atypical = [w for w in doc.warnings if w.code == "ATYPICAL_END_TIME"]
    assert len(atypical) == 1
    assert atypical[0].subject_code == "UPC23"

    # Verificar aulas de Bellas Artes en UPC09 y deportes en UPC08
    by_code = {s.codigo: s for s in doc.subjects}
    assert any(c.zona_sede == LocationZone.BELLAS_ARTES for c in by_code["UPC09"].sessions)
    assert any(c.disciplina_detectada is not None for c in by_code["UPC08"].sessions)


def test_golden_2026_1_collision_repeated_groups_and_admin_category(
    parser: AcademusoftParser,
) -> None:
    doc = parser.extract_academusoft_offer(FIXTURES_DIR / "Consultar-Horario_2026-1.pdf")

    assert doc.total_pages == 18
    assert doc.periodo_codigo == "2026-1"
    assert len(doc.teachers) == 143
    fatal = [w for w in doc.warnings if w.code in FATAL_WARN_CODES]
    assert fatal == []

    by_code = {s.codigo: s for s in doc.subjects}

    # Colision horizontal en ING302 pag 6 resuelta sin corrupcion de texto
    ing302_groups = {c.codigo_canonico for c in by_code["ING302"].sessions}
    assert "06-ING.AGROINDUSTRIAL" in ing302_groups
    assert "07-ING.AGROINDUSTRIAL" in ing302_groups

    # Numeros repetidos con distinta sede en MT104 preservados como grupos distintos
    mt104_g11 = {c.codigo_canonico for c in by_code["MT104"].sessions if c.numero_grupo == "11"}
    assert "11-BANCO ING SISTEMAS" in mt104_g11
    assert "11-PLATO ING SISTEMAS" in mt104_g11

    # Grupo administrativo 09-CAMBIARSE clasificado correctamente
    fc407_admin = [
        c for c in by_code["FC407"].sessions if c.categoria_grupo == GroupCategory.ADMINISTRATIVO
    ]
    assert any(c.codigo_canonico == "09-CAMBIARSE" for c in fc407_admin)


def test_golden_2025_2_teachers_and_cross_page_integrity(parser: AcademusoftParser) -> None:
    doc = parser.extract_academusoft_offer(FIXTURES_DIR / "Consultar-Horario_2025-2.pdf")

    assert doc.total_pages == 15
    assert doc.periodo_codigo == "2025-2"
    assert len(doc.teachers) == 134
    fatal = [w for w in doc.warnings if w.code in FATAL_WARN_CODES]
    assert fatal == []

    # Deben detectarse docentes en grilla ausentes del Listado de Docentes del propio PDF
    missing_listing = [w for w in doc.warnings if w.code == "TEACHER_NOT_IN_LISTING"]
    assert len(missing_listing) > 0
