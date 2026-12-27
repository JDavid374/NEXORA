"""Pruebas unitarias de Fase 2: reglas de cruces, vigencias, UPC08+UPC09, ScheduleSolveOutcome y ejes PDF."""

from __future__ import annotations

from datetime import date

import highspy

from nexora.domain.entities.schedule import (
    CandidateGroup,
    CandidateSession,
    ForbiddenTimeWindow,
)
from nexora.domain.enums.domain_enums import (
    FeasibilityStatus,
    GroupCategory,
    LocationZone,
    SolverTerminationStatus,
)
from nexora.domain.rules.overlap_rules import (
    dates_overlap,
    groups_conflict,
    session_hard_time_violations,
    sessions_conflict,
    validate_schedule_groups,
)
from nexora.domain.rules.upc_grouping_rules import evaluate_upc08_upc09_pair
from nexora.infrastructure.optimization.highs_schedule_solver import translate_highs_status
from nexora.infrastructure.pdf.reportlab_exporter import compute_dynamic_schedule_axes


def _make_session(
    *,
    sid: int = 1,
    gid: int = 10,
    subj: str = "SS407",
    grupo: str = "01-CAMPUS",
    dia: int = 1,
    ini: int = 480,
    fin: int = 600,
    zona: LocationZone = LocationZone.CAMPUS_PRINCIPAL,
    f_ini: date | None = date(2027, 2, 1),
    f_fin: date | None = date(2027, 6, 1),
) -> CandidateSession:
    return CandidateSession(
        sesion_id=sid,
        grupo_id=gid,
        asignatura_codigo=subj,
        asignatura_nombre=f"Materia {subj}",
        codigo_canonico=grupo,
        categoria_grupo=GroupCategory.CAMPUS,
        disciplina_detectada=None,
        dia_semana=dia,
        hora_inicio_min=ini,
        hora_fin_min=fin,
        hora_texto_raw=f"{ini // 60:02d}:{ini % 60:02d}-{fin // 60:02d}:{fin % 60:02d}",
        fecha_inicio=f_ini,
        fecha_fin=f_fin,
        ubicacion_canonica="AULA-101",
        zona_sede=zona,
        es_nref=(zona == LocationZone.SIN_RECURSO),
    )


def _make_group(
    gid: int,
    subj: str,
    sessions: list[CandidateSession],
    *,
    inferred_zone: LocationZone | None = None,
) -> CandidateGroup:
    return CandidateGroup(
        grupo_id=gid,
        periodo_id=1,
        asignatura_id=gid,
        asignatura_codigo=subj,
        asignatura_nombre=f"Materia {subj}",
        codigo_canonico=f"{gid:02d}-CAMPUS",
        categoria_grupo=GroupCategory.CAMPUS,
        disciplina_detectada=None,
        activo_en_ultima_oferta=True,
        sesiones=tuple(sessions),
        ubicacion_inferida_zona=inferred_zone,
    )


def test_overlap_rules_date_validity_and_zone_transition_buffer() -> None:
    # 1. Vigencias disjuntas en el mismo dia/hora NO chocan
    assert dates_overlap(date(2027, 2, 1), date(2027, 3, 15), date(2027, 3, 16), date(2027, 6, 1)) is False
    s_early = _make_session(sid=1, gid=1, subj="A1", dia=1, ini=480, fin=600, f_ini=date(2027, 2, 1), f_fin=date(2027, 3, 15))
    s_late = _make_session(sid=2, gid=2, subj="A2", dia=1, ini=480, fin=600, f_ini=date(2027, 3, 16), f_fin=date(2027, 6, 1))
    assert sessions_conflict(s_early, s_late, campus_buffer_min=30) is None

    # 2. Misma zona contigua (08:00-10:00 y 10:00-12:00) con min_gap=0 -> valido
    s1 = _make_session(sid=3, gid=3, subj="A1", dia=2, ini=480, fin=600, zona=LocationZone.CAMPUS_PRINCIPAL)
    s2 = _make_session(sid=4, gid=4, subj="A2", dia=2, ini=600, fin=720, zona=LocationZone.CAMPUS_PRINCIPAL)
    assert sessions_conflict(s1, s2, min_gap_min=0, campus_buffer_min=30) is None

    # 3. Distintas zonas fisicas contiguas (CAMPUS vs BELLAS_ARTES) con buffer=30 -> BUFFER_ZONA
    s_ba = _make_session(sid=5, gid=5, subj="UPC09", dia=2, ini=600, fin=720, zona=LocationZone.BELLAS_ARTES)
    c_buf = sessions_conflict(s1, s_ba, min_gap_min=0, campus_buffer_min=30)
    assert c_buf is not None
    assert c_buf.tipo == "BUFFER_ZONA"

    # 4. Con 30 min exactos de separacion entre sedes -> valido
    s_ba_ok = _make_session(sid=6, gid=6, subj="UPC09", dia=2, ini=630, fin=750, zona=LocationZone.BELLAS_ARTES)
    assert sessions_conflict(s1, s_ba_ok, min_gap_min=0, campus_buffer_min=30) is None

    # 5. Virtual contiguo a Campus NO requiere buffer fisico
    s_virt = _make_session(sid=7, gid=7, subj="VIRT", dia=2, ini=600, fin=720, zona=LocationZone.VIRTUAL)
    assert sessions_conflict(s1, s_virt, min_gap_min=0, campus_buffer_min=30) is None

    # 6. Cruce directo -> SOLAPAMIENTO_HORARIO
    s_ov = _make_session(sid=8, gid=8, subj="A3", dia=2, ini=540, fin=660, zona=LocationZone.CAMPUS_PRINCIPAL)
    c_ov = sessions_conflict(s1, s_ov)
    assert c_ov is not None and c_ov.tipo == "SOLAPAMIENTO_HORARIO"


def test_hard_forbidden_windows_never_allow_6am_while_allowing_8am() -> None:
    no_6am = ForbiddenTimeWindow(hora_inicio_min=360, hora_fin_min=480, dia_semana=None, etiqueta="Sin 6am")
    s_6am = _make_session(sid=1, gid=1, subj="SS1", dia=1, ini=360, fin=480)
    s_8am = _make_session(sid=2, gid=2, subj="SS1", dia=1, ini=480, fin=600)

    v_6 = session_hard_time_violations(s_6am, forbidden_windows=[no_6am])
    v_8 = session_hard_time_violations(s_8am, forbidden_windows=[no_6am])
    assert len(v_6) == 1 and v_6[0].tipo == "FRANJA_PROHIBIDA"
    assert v_8 == []


def test_upc08_upc09_same_day_rule_respects_configured_buffer_without_inventing_travel() -> None:
    g8 = _make_group(
        80,
        "UPC08",
        [_make_session(sid=80, gid=80, subj="UPC08", dia=4, ini=480, fin=600, zona=LocationZone.PARQUE_LA_VALLENATA)],
    )
    g9_ok = _make_group(
        90,
        "UPC09",
        [_make_session(sid=90, gid=90, subj="UPC09", dia=4, ini=660, fin=780, zona=LocationZone.SIN_RECURSO)],
        inferred_zone=LocationZone.BELLAS_ARTES,
    )
    g9_tight = _make_group(
        91,
        "UPC09",
        [_make_session(sid=91, gid=91, subj="UPC09", dia=4, ini=600, fin=720, zona=LocationZone.SIN_RECURSO)],
        inferred_zone=LocationZone.BELLAS_ARTES,
    )

    ev_ok = evaluate_upc08_upc09_pair(g8, g9_ok, campus_buffer_min=30)
    assert ev_ok.compatible_same_day is True
    assert ev_ok.shared_day == 4
    assert ev_ok.free_minutes_between == 60

    ev_tight = evaluate_upc08_upc09_pair(g8, g9_tight, campus_buffer_min=30)
    assert ev_tight.compatible_same_day is False
    assert groups_conflict(g8, g9_tight, campus_buffer_min=30) is not None
    assert validate_schedule_groups([g8, g9_ok], campus_buffer_min=30) == []


def test_translate_highs_status_separates_all_five_orthogonal_dimensions() -> None:
    ms = highspy.HighsModelStatus

    # 1. Optimo probado completo
    o_opt = translate_highs_status(ms.kOptimal, True, 0.0, 12.5)
    assert o_opt.termination_status == SolverTerminationStatus.OPTIMAL
    assert o_opt.has_incumbent_solution is True
    assert o_opt.feasibility_status == FeasibilityStatus.FEASIBLE_COMPLETE
    assert o_opt.is_proven_optimal is True
    assert o_opt.mip_relative_gap == 0.0
    assert "Óptimo probado" in o_opt.ui_status_label

    # 2. TIME_LIMIT + incumbente factible -> VALIDA, NUNCA etiquetada como optima
    o_tl_ok = translate_highs_status(ms.kTimeLimit, True, 0.035, 5000.0)
    assert o_tl_ok.termination_status == SolverTerminationStatus.TIME_LIMIT
    assert o_tl_ok.has_incumbent_solution is True
    assert o_tl_ok.feasibility_status == FeasibilityStatus.FEASIBLE_COMPLETE
    assert o_tl_ok.is_proven_optimal is False
    assert o_tl_ok.mip_relative_gap == 0.035
    assert "optimalidad no demostrada" in o_tl_ok.ui_status_label.lower()

    # 3. TIME_LIMIT sin incumbente -> NO_SOLUTION
    o_tl_none = translate_highs_status(ms.kTimeLimit, False, float("inf"), 5000.0)
    assert o_tl_none.termination_status == SolverTerminationStatus.TIME_LIMIT
    assert o_tl_none.has_incumbent_solution is False
    assert o_tl_none.feasibility_status == FeasibilityStatus.NO_SOLUTION
    assert o_tl_none.is_proven_optimal is False
    assert o_tl_none.mip_relative_gap is None

    # 4. INFEASIBLE
    o_inf = translate_highs_status(ms.kInfeasible, False, None, 15.0)
    assert o_inf.termination_status == SolverTerminationStatus.INFEASIBLE
    assert o_inf.has_incumbent_solution is False
    assert o_inf.feasibility_status == FeasibilityStatus.NO_SOLUTION
    assert o_inf.is_proven_optimal is False

    # 5. Pase parcial optimo -> FEASIBLE_PARTIAL y is_proven_optimal=False (regla estricta)
    o_part = translate_highs_status(ms.kOptimal, True, 0.0, 20.0, is_partial_pass=True)
    assert o_part.feasibility_status == FeasibilityStatus.FEASIBLE_PARTIAL
    assert o_part.is_proven_optimal is False

    # 6. Error tecnico / indeterminado
    o_ind = translate_highs_status(ms.kUnboundedOrInfeasible, False, None, 5.0)
    assert o_ind.termination_status == SolverTerminationStatus.UNBOUNDED_OR_INDETERMINATE
    assert o_ind.feasibility_status == FeasibilityStatus.NO_SOLUTION


def test_dynamic_pdf_schedule_axes_omits_empty_days_and_clips_two_hour_rows() -> None:
    sessions = [
        _make_session(sid=1, gid=1, dia=1, ini=540, fin=660),  # Lun 09:00-11:00 (intermedia)
        _make_session(sid=2, gid=2, dia=3, ini=900, fin=1020),  # Mie 15:00-17:00
        _make_session(sid=3, gid=3, dia=5, ini=1080, fin=1179),  # Vie 18:00-19:39
    ]
    days, slots = compute_dynamic_schedule_axes(sessions)
    assert days == [1, 3, 5]  # Martes, Jueves y Sabado omitidos automaticamente
    assert slots[0] == (480, 600)  # Recortado desde 08:00 (cubre 09:00)
    assert slots[-1] == (1080, 1200)  # Recortado hasta 20:00 (cubre 19:39)
    assert all((b - a) == 120 for a, b in slots)
