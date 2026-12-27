"""Pruebas unitarias de normalizadores de horas, fechas, ubicaciones y grupos Academusoft."""

from __future__ import annotations

from datetime import date

from nexora.domain.enums.domain_enums import GroupCategory, LocationZone
from nexora.infrastructure.pdf.normalizers import (
    classify_group,
    normalize_location,
    normalize_teacher_name,
    parse_academusoft_date,
    parse_period_code,
    parse_time_range,
)


def test_parse_time_range_normalizes_59_and_flags_atypical_end() -> None:
    t1 = parse_time_range("16:00 - 17:59")
    assert t1 is not None
    assert (t1.start_min, t1.end_min, t1.duration_minutes) == (960, 1080, 120)
    assert t1.is_atypical_end is False

    # Formato sin espacio antes del guion (sabados)
    t2 = parse_time_range("08:00- 09:59")
    assert t2 is not None
    assert (t2.start_min, t2.end_min) == (480, 600)

    # Franja atipica UPC23 G07 (2026-2): 18:00 - 19:39 se conserva al minuto exacto con alerta
    t3 = parse_time_range("18:00 - 19:39")
    assert t3 is not None
    assert (t3.start_min, t3.end_min) == (1080, 1179)
    assert t3.is_atypical_end is True


def test_parse_dates_periods_and_teacher_names() -> None:
    assert parse_academusoft_date("08-02-2027") == date(2027, 2, 8)
    assert parse_academusoft_date("31-02-2027") is None
    assert parse_period_code("1 - 2027") == ("2027-1", 2027, 1)
    assert parse_period_code("2 - 2026") == ("2026-2", 2026, 2)
    assert normalize_teacher_name("  JOSE  GREGORIO .  ") == "JOSE GREGORIO"


def test_normalize_location_aliases_and_zones() -> None:
    canon, zone, is_nref = normalize_location("NREF")
    assert (canon, zone, is_nref) == ("NREF", LocationZone.SIN_RECURSO, True)

    c1, z1, _ = normalize_location("P. LA VALLENATA")
    assert c1 == "PARQUE LA VALLENATA" and z1 == LocationZone.PARQUE_LA_VALLENATA

    c2, z2, _ = normalize_location("402H-CAMPUS")
    assert c2 == "402-BLQ-H-CAMPUS" and z2 == LocationZone.CAMPUS_PRINCIPAL

    c3, z3, _ = normalize_location("202-BLOQ I-INFORMATI")
    assert c3 == "202-BLQ-I-INFORMATICA" and z3 == LocationZone.CAMPUS_PRINCIPAL

    c4, z4, _ = normalize_location("15-LAB. DE DIBUJO")
    assert z4 == LocationZone.BELLAS_ARTES

    c5, z5, _ = normalize_location("01-AULA-VIRTUALTECA")
    assert z5 == LocationZone.VIRTUAL


def test_classify_group_separators_sedes_admin_and_upc_disciplines() -> None:
    g1 = classify_group("Grupo : 02- CAMPUS")
    g2 = classify_group("Grupo : 02 - CAMPUS")
    assert g1.codigo_canonico == g2.codigo_canonico == "02-CAMPUS"
    assert g1.categoria == GroupCategory.CAMPUS

    g_reg = classify_group("Grupo : 9-VIRTUAL PLATO")
    assert g_reg.numero_grupo == "09"
    assert g_reg.categoria == GroupCategory.REGIONAL

    g_adm = classify_group("Grupo : 09-CAMBIARSE")
    assert g_adm.categoria == GroupCategory.ADMINISTRATIVO

    g_sport = classify_group(
        "Grupo : 18-VOLEIBOL COLISEO UPC",
        subject_code="UPC08",
        location_zone=LocationZone.DEPORTIVO_INTERNO,
    )
    assert g_sport.categoria == GroupCategory.DEPORTIVO
    assert g_sport.disciplina_detectada is not None
    assert "VOLEIBOL" in g_sport.disciplina_detectada

    g_art = classify_group(
        "Grupo : 03-DIBUJO",
        subject_code="UPC09",
        location_zone=LocationZone.BELLAS_ARTES,
        location_canonical="11-BELLAS ARTES",
    )
    assert g_art.categoria == GroupCategory.BELLAS_ARTES
    assert g_art.disciplina_detectada == "DIBUJO"
