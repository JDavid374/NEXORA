"""Adaptador HiGHS MILP (highspy) para generacion optima de horarios Top-K, Plan B y diagnostico."""

from __future__ import annotations

import logging
import math
import threading
import time
from collections import defaultdict
from collections.abc import Sequence
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    import highspy

from nexora.domain.entities.schedule import (
    CandidateGroup,
    ForbiddenTimeWindow,
    InfeasibilitySuggestion,
    ScheduleAlternative,
    ScheduleGenerationResult,
    SchedulePreferences,
    ScheduleSolveOutcome,
    TeacherPreference,
    format_minutes_hhmm,
)
from nexora.domain.enums.domain_enums import (
    FeasibilityStatus,
    GroupCategory,
    LocationZone,
    SolverTerminationStatus,
    TeacherPreferenceLevel,
)
from nexora.domain.rules.overlap_rules import (
    DAY_NAMES_ES,
    effective_zone_for_session,
    groups_conflict,
    session_hard_time_violations,
    validate_schedule_groups,
    zones_require_transition,
)
from nexora.domain.rules.upc_grouping_rules import (
    UPC_EXCLUSIVE_CODES,
    group_matches_selected_disciplines,
)

logger = logging.getLogger(__name__)

_BIG_M_MINUTES = 1440.0
_CONFIDENCE_RANK = {"alta": 3, "media": 2, "baja": 1, "conflictiva": 0, "sin_coincidencia": 0}


def _highspy() -> Any:
    import highspy

    return highspy


def translate_highs_status(
    model_status: highspy.HighsModelStatus,
    has_feasible_primal: bool,
    raw_mip_gap: float | None,
    solve_time_ms: float,
    *,
    is_partial_pass: bool = False,
) -> ScheduleSolveOutcome:
    """Traduce estado interno de HiGHS a las 5 dimensiones ortogonales de ScheduleSolveOutcome."""
    gap: float | None = None
    if raw_mip_gap is not None and math.isfinite(raw_mip_gap) and raw_mip_gap >= 0.0:
        gap = round(float(raw_mip_gap), 6)

    ms = _highspy().HighsModelStatus

    if model_status == ms.kOptimal and has_feasible_primal:
        if is_partial_pass:
            return ScheduleSolveOutcome(
                termination_status=SolverTerminationStatus.OPTIMAL,
                has_incumbent_solution=True,
                feasibility_status=FeasibilityStatus.FEASIBLE_PARTIAL,
                is_proven_optimal=False,  # Regla estricta: parcial NUNCA es optimo completo
                mip_relative_gap=gap if gap is not None else 0.0,
                solve_time_ms=solve_time_ms,
                ui_status_label="Parcial (conflictos detectados)",
                ui_detail_message=(
                    "No existe una combinación que ubique el 100% de las asignaturas; "
                    "se presenta la mejor cobertura parcial libre de cruces."
                ),
            )
        return ScheduleSolveOutcome(
            termination_status=SolverTerminationStatus.OPTIMAL,
            has_incumbent_solution=True,
            feasibility_status=FeasibilityStatus.FEASIBLE_COMPLETE,
            is_proven_optimal=True,
            mip_relative_gap=0.0 if gap is None else gap,
            solve_time_ms=solve_time_ms,
            ui_status_label="Óptimo probado",
            ui_detail_message="Solución completa con optimalidad matemática demostrada por HiGHS.",
        )

    interrupt_statuses = {ms.kInterrupt}
    highs_int = getattr(ms, "kHighsInterrupt", None)
    if highs_int is not None:
        interrupt_statuses.add(highs_int)

    if model_status in ({ms.kTimeLimit, ms.kIterationLimit} | interrupt_statuses):
        if model_status == ms.kTimeLimit:
            term = SolverTerminationStatus.TIME_LIMIT
            reason = "límite de tiempo"
        elif model_status == ms.kIterationLimit:
            term = SolverTerminationStatus.ITERATION_LIMIT
            reason = "límite de iteraciones"
        else:
            term = SolverTerminationStatus.INTERRUPTED
            reason = "cancelación del usuario"

        if has_feasible_primal:
            gap_txt = f", gap {gap * 100:.1f}%" if gap is not None else ""
            if is_partial_pass:
                return ScheduleSolveOutcome(
                    termination_status=term,
                    has_incumbent_solution=True,
                    feasibility_status=FeasibilityStatus.FEASIBLE_PARTIAL,
                    is_proven_optimal=False,
                    mip_relative_gap=gap,
                    solve_time_ms=solve_time_ms,
                    ui_status_label=f"Parcial ({reason}{gap_txt})",
                    ui_detail_message=(
                        f"Solución parcial factible encontrada antes de alcanzar {reason}{gap_txt}."
                    ),
                )
            return ScheduleSolveOutcome(
                termination_status=term,
                has_incumbent_solution=True,
                feasibility_status=FeasibilityStatus.FEASIBLE_COMPLETE,
                is_proven_optimal=False,
                mip_relative_gap=gap,
                solve_time_ms=solve_time_ms,
                ui_status_label=f"Válida (optimalidad no demostrada · {reason}{gap_txt})",
                ui_detail_message=(
                    f"Horario 100% válido y sin cruces obtenido antes de {reason}{gap_txt}. "
                    "Optimalidad global no demostrada."
                ),
            )

        return ScheduleSolveOutcome(
            termination_status=term,
            has_incumbent_solution=False,
            feasibility_status=FeasibilityStatus.NO_SOLUTION,
            is_proven_optimal=False,
            mip_relative_gap=None,
            solve_time_ms=solve_time_ms,
            ui_status_label="Sin solución en el límite actual",
            ui_detail_message=(
                f"El optimizador se detuvo por {reason} sin encontrar incumbente factible. "
                "Amplía el límite de tiempo o relaja alguna restricción."
            ),
        )

    if model_status == ms.kMemoryLimit:
        return ScheduleSolveOutcome(
            termination_status=SolverTerminationStatus.MEMORY_LIMIT,
            has_incumbent_solution=False,
            feasibility_status=FeasibilityStatus.NO_SOLUTION,
            is_proven_optimal=False,
            mip_relative_gap=None,
            solve_time_ms=solve_time_ms,
            ui_status_label="Sin solución (límite de memoria)",
            ui_detail_message="El optimizador alcanzó el límite de memoria; reduce asignaturas o grupos.",
        )

    if model_status == ms.kInfeasible:
        return ScheduleSolveOutcome(
            termination_status=SolverTerminationStatus.INFEASIBLE,
            has_incumbent_solution=False,
            feasibility_status=FeasibilityStatus.NO_SOLUTION,
            is_proven_optimal=False,
            mip_relative_gap=None,
            solve_time_ms=solve_time_ms,
            ui_status_label="Sin solución completa (conflictos detectados)",
            ui_detail_message="No existe combinación sin cruces que satisfaga todas las restricciones duras.",
        )

    if model_status in (ms.kUnbounded, ms.kUnboundedOrInfeasible):
        return ScheduleSolveOutcome(
            termination_status=SolverTerminationStatus.UNBOUNDED_OR_INDETERMINATE,
            has_incumbent_solution=False,
            feasibility_status=FeasibilityStatus.NO_SOLUTION,
            is_proven_optimal=False,
            mip_relative_gap=None,
            solve_time_ms=solve_time_ms,
            ui_status_label="Error técnico del optimizador",
            ui_detail_message=f"Estado indeterminado reportado por HiGHS ({model_status}).",
        )

    return ScheduleSolveOutcome(
        termination_status=SolverTerminationStatus.SOLVER_ERROR,
        has_incumbent_solution=False,
        feasibility_status=FeasibilityStatus.NO_SOLUTION,
        is_proven_optimal=False,
        mip_relative_gap=None,
        solve_time_ms=solve_time_ms,
        ui_status_label="Error técnico del optimizador",
        ui_detail_message=f"Fallo técnico reportado por HiGHS ({model_status}).",
    )


def _group_matches_teacher_pref(
    group: CandidateGroup,
    pref: TeacherPreference,
    *,
    accept_inferred: bool,
    min_inferred_confidence: str,
) -> bool:
    """Evalua si un grupo coincide con una preferencia de docente (oficial o inferida permitida)."""
    target_id = pref.docente_identificacion.strip().upper()
    target_name = pref.docente_nombre.strip().upper()

    # 1. Docentes oficiales del periodo
    for s in group.sesiones:
        for doc_id in s.docente_ids_oficiales:
            if target_id and doc_id.strip().upper() == target_id:
                return True
        for doc_name in s.docentes_oficiales:
            if target_name and doc_name.strip().upper() == target_name:
                return True

    # 2. Docente inferido historicamente (si el usuario habilita inferencias y cumple umbral)
    if not accept_inferred or not group.docente_inferido_id:
        return False
    if min_inferred_confidence == "confirmada_solo":
        if group.inferencia_estado != "confirmada":
            return False
    elif min_inferred_confidence != "cualquiera":
        min_rank = _CONFIDENCE_RANK.get(min_inferred_confidence.lower(), 3)
        cur_rank = _CONFIDENCE_RANK.get((group.inferencia_confianza or "").lower(), 0)
        if group.inferencia_estado != "confirmada" and cur_rank < min_rank:
            return False

    if target_id and group.docente_inferido_id.strip().upper() == target_id:
        return True
    return bool(
        target_name
        and group.docente_inferido_nombre
        and group.docente_inferido_nombre.strip().upper() == target_name
    )


def _soft_time_out_of_range_minutes(
    group: CandidateGroup,
    soft_start_min: int | None,
    soft_end_min: int | None,
) -> int:
    """Minutos semanales que un grupo cae fuera de la franja horaria blanda preferida."""
    penalty_min = 0
    for s in group.sesiones:
        if soft_start_min is not None and s.hora_inicio_min < soft_start_min:
            penalty_min += soft_start_min - s.hora_inicio_min
        if soft_end_min is not None and s.hora_fin_min > soft_end_min:
            penalty_min += s.hora_fin_min - soft_end_min
    return penalty_min


def _subject_label(code: str, name_by_code: dict[str, str]) -> str:
    """Devuelve 'Nombre (CODIGO)' cuando se conoce el nombre de la asignatura."""
    clean = code.strip().upper()
    name = name_by_code.get(clean, "").strip()
    if name:
        return f"{name} ({clean})"
    return clean


def _group_teacher_ids(group: CandidateGroup) -> set[str]:
    ids = {
        did.strip().upper()
        for s in group.sesiones
        for did in s.docente_ids_oficiales
        if did.strip()
    }
    if not ids and group.docente_inferido_id:
        ids.add(group.docente_inferido_id.strip().upper())
    return ids


def _evaluate_alternative_metrics_and_sacrifices(
    selected_groups: Sequence[CandidateGroup],
    prefs: SchedulePreferences,
    *,
    requested_subjects: Sequence[str],
    es_parcial: bool,
    all_groups_by_id: dict[int, CandidateGroup] | None = None,
    subject_names: dict[str, str] | None = None,
) -> tuple[float, list[str], str, dict[str, float | int | bool], list[InfeasibilitySuggestion]]:
    """Calcula puntaje normalizado 0-100, metricas reales, sacrificios y acciones sugeridas."""
    selected_by_subj = {g.asignatura_codigo.upper(): g for g in selected_groups}
    name_map: dict[str, str] = dict(subject_names or {})
    for g in selected_groups:
        name_map.setdefault(g.asignatura_codigo.upper(), g.asignatura_nombre)
    if all_groups_by_id:
        for g in all_groups_by_id.values():
            name_map.setdefault(g.asignatura_codigo.upper(), g.asignatura_nombre)

    sacrificios: list[str] = []
    highlights: list[str] = []
    action_suggestions: list[InfeasibilitySuggestion] = []

    # 1. Cobertura de asignaturas
    missing = [s for s in requested_subjects if s not in selected_by_subj]
    if missing:
        missing_labels = [_subject_label(s, name_map) for s in missing]
        sacrificios.append(
            f"Asignaturas sin ubicar (solución parcial): {', '.join(missing_labels)}."
        )

    # 2. Preferencias de docentes
    prefs_by_subj: dict[str, list[TeacherPreference]] = defaultdict(list)
    for tp in prefs.docentes_preferidos:
        if tp.nivel != TeacherPreferenceLevel.INDIFERENTE:
            prefs_by_subj[tp.asignatura_codigo.strip().upper()].append(tp)

    doc_pref_total = 0
    doc_pref_met = 0
    doc_alt_met = 0
    for subj, pref_list in prefs_by_subj.items():
        if subj not in selected_by_subj:
            continue
        preferred_only = [p for p in pref_list if p.nivel == TeacherPreferenceLevel.PREFERIDO]
        alternatives_only = [p for p in pref_list if p.nivel == TeacherPreferenceLevel.ALTERNATIVO]
        if not preferred_only and not alternatives_only:
            continue
        doc_pref_total += 1
        grp = selected_by_subj[subj]
        s_lbl = _subject_label(subj, name_map)
        # El filtro duro acepta docentes elegidos explicitamente sin importar la confianza de la inferencia,
        # por lo que la evaluacion debe usar exactamente el mismo criterio (HALLAZGO-05).
        if any(
            _group_matches_teacher_pref(
                grp,
                p,
                accept_inferred=True,
                min_inferred_confidence="cualquiera",
            )
            for p in preferred_only
        ):
            doc_pref_met += 1
        elif any(
            _group_matches_teacher_pref(
                grp,
                p,
                accept_inferred=True,
                min_inferred_confidence="cualquiera",
            )
            for p in alternatives_only
        ):
            if preferred_only:
                doc_alt_met += 1
                sacrificios.append(
                    f"{s_lbl}: asignado docente alternativo (no el preferido principal)."
                )
            else:
                doc_pref_met += 1
        else:
            sacrificios.append(f"{s_lbl}: no fue posible asignar el docente preferido.")

    if doc_pref_total > 0:
        highlights.append(f"Cumple {doc_pref_met}/{doc_pref_total} docentes preferidos")

    # 2b. Preferencias de grupo especifico (Caso 4: jerarquia en cascada + explicacion)
    pref_group_total = 0
    pref_group_met = 0
    groups_lookup = all_groups_by_id or {}
    for pref_gid in prefs.preferred_group_ids:
        pref_g = groups_lookup.get(int(pref_gid))
        if pref_g is None:
            continue
        subj = pref_g.asignatura_codigo.upper()
        if subj not in selected_by_subj:
            continue
        pref_group_total += 1
        chosen_g = selected_by_subj[subj]
        if chosen_g.grupo_id == pref_g.grupo_id:
            pref_group_met += 1
            continue

        s_lbl = _subject_label(subj, name_map)
        same_teacher = bool(_group_teacher_ids(pref_g) & _group_teacher_ids(chosen_g))
        clashing_others = [
            other
            for other in selected_groups
            if other.asignatura_codigo.upper() != subj
            and groups_conflict(
                pref_g,
                other,
                min_gap_min=prefs.min_gap_between_classes_minutes,
                campus_buffer_min=prefs.campus_transition_buffer_minutes,
                use_inferred_zones=True,
            )
            is not None
        ]
        if clashing_others:
            other_txt = ", ".join(
                f"{_subject_label(o.asignatura_codigo, name_map)} (G{o.codigo_canonico})"
                for o in clashing_others[:2]
            )
            reason_suffix = f" por cruce con {other_txt}"
        else:
            reason_suffix = " por restricciones o disponibilidad global"

        same_doc_txt = " (mismo docente)" if same_teacher else ""
        sacr_msg = (
            f"{s_lbl}: se usó G{chosen_g.codigo_canonico}{same_doc_txt} en lugar del grupo "
            f"preferido G{pref_g.codigo_canonico}{reason_suffix}."
        )
        sacrificios.append(sacr_msg)

        for other in clashing_others[:1]:
            other_code = other.asignatura_codigo.upper()
            other_lbl = _subject_label(other_code, name_map)
            if prefs_by_subj.get(other_code):
                action_suggestions.append(
                    InfeasibilitySuggestion(
                        codigo_accion="RELAX_TEACHER_FILTER",
                        mensaje_problema=sacr_msg,
                        sugerencia_texto=(
                            f"Liberar docente de {other_lbl} para intentar mantener "
                            f"{s_lbl} G{pref_g.codigo_canonico}"
                        ),
                        parametros={"asignatura_codigo": other_code},
                    )
                )
        action_suggestions.append(
            InfeasibilitySuggestion(
                codigo_accion="LOCK_PREFERRED_GROUP",
                mensaje_problema=sacr_msg,
                sugerencia_texto=f"Fijar {s_lbl} G{pref_g.codigo_canonico} (obligatorio) y recalcular",
                parametros={
                    "grupo_id": pref_g.grupo_id,
                    "asignatura_codigo": subj,
                },
            )
        )

    if pref_group_total > 0:
        highlights.append(f"Cumple {pref_group_met}/{pref_group_total} grupos preferidos")

    # 3. Dias de asistencia, sabado, huecos muertos y cambios de zona
    sessions_by_day: dict[int, list[tuple[int, int, LocationZone]]] = defaultdict(list)
    soft_out_min = 0
    for g in selected_groups:
        soft_out_min += _soft_time_out_of_range_minutes(g, prefs.soft_start_min, prefs.soft_end_min)
        for s in g.sesiones:
            z = effective_zone_for_session(s, g, use_inferred_zone=True)
            sessions_by_day[s.dia_semana].append((s.hora_inicio_min, s.hora_fin_min, z))

    attendance_days = len(sessions_by_day)
    has_saturday = 6 in sessions_by_day
    total_gap_minutes = 0
    zone_changes = 0
    overload_days: list[str] = []

    for day, slots in sorted(sessions_by_day.items()):
        slots_sorted = sorted(slots, key=lambda x: x[0])
        earliest = slots_sorted[0][0]
        latest = max(x[1] for x in slots_sorted)
        class_minutes = sum(max(0, x[1] - x[0]) for x in slots_sorted)
        gap_day = max(0, (latest - earliest) - class_minutes)
        total_gap_minutes += gap_day
        if class_minutes > int(prefs.max_daily_academic_hours * 60):
            overload_days.append(DAY_NAMES_ES.get(day, f"Día {day}"))

        phys_zones = [x[2] for x in slots_sorted if x[2] not in (LocationZone.VIRTUAL, LocationZone.SIN_RECURSO)]
        for i in range(len(phys_zones) - 1):
            if zones_require_transition(phys_zones[i], phys_zones[i + 1]):
                zone_changes += 1

    if has_saturday and prefs.avoid_saturdays:
        sacrificios.append("Incluye clases en sábado pese a la preferencia de evitarlo.")
        highlights.append("con sábado")
    elif not has_saturday:
        highlights.append("sin sábados")

    if soft_out_min > 0:
        lo = format_minutes_hhmm(prefs.soft_start_min) if prefs.soft_start_min is not None else "--"
        hi = format_minutes_hhmm(prefs.soft_end_min) if prefs.soft_end_min is not None else "--"
        sacrificios.append(
            f"{soft_out_min / 60:.1f} h semanales fuera de tu franja preferida ({lo}–{hi})."
        )

    gap_hours = round(total_gap_minutes / 60.0, 2)
    if total_gap_minutes > 0:
        highlights.append(f"{gap_hours:.1f} h de huecos")
        if total_gap_minutes >= 120:
            sacrificios.append(f"Acumula {gap_hours:.1f} h de huecos muertos en la semana.")
    else:
        highlights.append("sin huecos muertos")

    if zone_changes > 0:
        sacrificios.append(f"Requiere {zone_changes} cambio(s) de sede/zona el mismo día.")

    if attendance_days > prefs.preferred_attendance_days:
        sacrificios.append(
            f"Asistencia en {attendance_days} días (preferido: {prefs.preferred_attendance_days})."
        )

    if overload_days:
        sacrificios.append(
            f"Supera {prefs.max_daily_academic_hours:.1f} h de clase en: {', '.join(overload_days)}."
        )

    # 4. Dia exclusivo para Actividad Cultural (UPC09 - Bellas Artes)
    upc_days: set[int] = set()
    other_days: set[int] = set()
    for g in selected_groups:
        if g.asignatura_codigo.upper() in UPC_EXCLUSIVE_CODES:
            upc_days.update(g.days)
        else:
            other_days.update(g.days)
    upc_exclusive_day_met = bool(upc_days) and (not (upc_days & other_days))
    if upc_exclusive_day_met and other_days:
        highlights.append("Actividad Cultural (UPC09) en día exclusivo")

    # 5. Puntaje normalizado 0..100
    score = 100.0
    if es_parcial and requested_subjects:
        coverage_ratio = len(selected_groups) / len(requested_subjects)
        score *= coverage_ratio * 0.75
    if doc_pref_total > 0:
        unmet = doc_pref_total - doc_pref_met - 0.5 * doc_alt_met
        score -= (unmet / doc_pref_total) * 24.0
    if pref_group_total > 0:
        unmet_grp = pref_group_total - pref_group_met
        score -= (unmet_grp / pref_group_total) * 16.0
    if has_saturday and prefs.avoid_saturdays:
        score -= (prefs.avoid_saturdays_weight / 100.0) * 14.0
    score -= min(18.0, (soft_out_min / 60.0) * 4.0)
    if prefs.prefer_compact_schedule:
        score -= min(18.0, gap_hours * 3.0)
    score -= min(10.0, zone_changes * 4.0)
    if attendance_days > prefs.preferred_attendance_days:
        score -= (attendance_days - prefs.preferred_attendance_days) * 4.0

    score = round(max(0.0, min(100.0, score)), 1)
    if not sacrificios:
        sacrificios.append("Sin sacrificios: cumple todas tus preferencias configuradas.")
    summary_text = "; ".join(highlights) + "." if highlights else f"Compatibilidad {score:.1f}%."

    metrics: dict[str, float | int | bool] = {
        "dias_asistencia": attendance_days,
        "horas_hueco": gap_hours,
        "tiene_sabado": has_saturday,
        "cambios_zona": zone_changes,
        "docentes_preferidos_cumplidos": doc_pref_met,
        "docentes_preferidos_totales": doc_pref_total,
        "grupos_preferidos_cumplidos": pref_group_met,
        "grupos_preferidos_totales": pref_group_total,
        "upc_dia_exclusivo": upc_exclusive_day_met,
        "minutos_fuera_franja_blanda": soft_out_min,
    }
    return score, sacrificios, summary_text, metrics, action_suggestions


class HiGHSScheduleSolver:
    """Motor determinista de generacion optima de horarios sobre HiGHS MILP (`highspy`)."""

    def solve(
        self,
        candidate_groups: Sequence[CandidateGroup],
        preferences: SchedulePreferences,
        *,
        cancel_event: threading.Event | None = None,
    ) -> ScheduleGenerationResult:
        t0 = time.perf_counter()

        # Normalizar asignaturas solicitadas (incluyendo automaticamente las de grupos fijados)
        requested_order: list[str] = []
        seen_subj: set[str] = set()
        for raw_code in preferences.asignaturas_codigos:
            code = raw_code.strip().upper()
            if code and code not in seen_subj:
                requested_order.append(code)
                seen_subj.add(code)

        by_id_all = {g.grupo_id: g for g in candidate_groups}
        subject_names = {
            g.asignatura_codigo.upper(): g.asignatura_nombre
            for g in candidate_groups
            if g.asignatura_nombre
        }
        locked_set = {int(gid) for gid in preferences.locked_group_ids}
        excluded_set = {int(gid) for gid in preferences.excluded_group_ids}

        for locked_gid in locked_set:
            grp = by_id_all.get(locked_gid)
            if grp is not None:
                code = grp.asignatura_codigo.upper()
                if code not in seen_subj:
                    requested_order.append(code)
                    seen_subj.add(code)

        if not requested_order:
            elapsed = (time.perf_counter() - t0) * 1000.0
            outcome = ScheduleSolveOutcome(
                termination_status=SolverTerminationStatus.INFEASIBLE,
                has_incumbent_solution=False,
                feasibility_status=FeasibilityStatus.NO_SOLUTION,
                is_proven_optimal=False,
                mip_relative_gap=None,
                solve_time_ms=elapsed,
                ui_status_label="Sin asignaturas seleccionadas",
                ui_detail_message="Selecciona al menos una asignatura del periodo para generar horarios.",
            )
            return ScheduleGenerationResult(
                outcome=outcome,
                alternativas=[],
                diagnostico_conflictos=["No se seleccionaron asignaturas objetivo."],
                total_solve_time_ms=elapsed,
            )

        # 1. Filtrado de grupos elegibles + trazabilidad de exclusiones para diagnostico
        eligible_by_subj, filter_reasons = self._filter_eligible_groups(
            candidate_groups=candidate_groups,
            requested_subjects=requested_order,
            prefs=preferences,
            locked_set=locked_set,
            excluded_set=excluded_set,
        )

        # Comprobar rapidamente si alguna asignatura quedo sin grupos elegibles
        empty_subjects = [s for s in requested_order if not eligible_by_subj.get(s)]

        # Comprobar conflictos entre grupos fijados por el usuario (Plan B)
        locked_groups_obj = [by_id_all[gid] for gid in locked_set if gid in by_id_all]
        locked_conflicts = validate_schedule_groups(
            locked_groups_obj,
            min_gap_min=preferences.min_gap_between_classes_minutes,
            campus_buffer_min=preferences.campus_transition_buffer_minutes,
        )

        # 2. Intentar generacion Top-K de soluciones completas (si todas las asignaturas tienen candidatos)
        max_k = max(1, min(10, int(preferences.max_alternatives)))
        alternatives: list[ScheduleAlternative] = []
        primary_outcome: ScheduleSolveOutcome | None = None
        deadline = t0 + max(0.05, float(preferences.time_limit_seconds))

        if not empty_subjects and not locked_conflicts:
            no_good_sets: list[list[int]] = []

            for rank_idx in range(1, max_k + 1):
                if cancel_event is not None and cancel_event.is_set():
                    if primary_outcome is None:
                        primary_outcome = translate_highs_status(
                            _highspy().HighsModelStatus.kInterrupt,
                            False,
                            None,
                            (time.perf_counter() - t0) * 1000.0,
                        )
                    break

                remaining_s = deadline - time.perf_counter()
                if remaining_s <= 0.02 and alternatives:
                    break
                iter_limit = max(0.02, remaining_s)

                outcome, chosen = self._solve_milp_once(
                    eligible_by_subj=eligible_by_subj,
                    requested_subjects=requested_order,
                    prefs=preferences,
                    locked_set=locked_set,
                    no_good_sets=no_good_sets,
                    time_limit_s=iter_limit,
                    partial_mode=False,
                    cancel_event=cancel_event,
                )

                if rank_idx == 1:
                    primary_outcome = outcome

                if outcome.has_incumbent_solution and chosen:
                    # Doble verificacion determinista de dominio (0 cruces garantizado)
                    post_conflicts = validate_schedule_groups(
                        chosen,
                        min_gap_min=preferences.min_gap_between_classes_minutes,
                        campus_buffer_min=preferences.campus_transition_buffer_minutes,
                    )
                    if post_conflicts:
                        logger.error(
                            "Invariante violada: solucion HiGHS con conflictos post-check: %s",
                            post_conflicts,
                        )
                        # Siempre registrar corte no-good para no repetir la combinacion rechazada
                        no_good_sets.append([g.grupo_id for g in chosen])
                        continue

                    eval_res = _evaluate_alternative_metrics_and_sacrifices(
                        chosen,
                        preferences,
                        requested_subjects=requested_order,
                        es_parcial=False,
                        all_groups_by_id=by_id_all,
                        subject_names=subject_names,
                    )
                    score, sacrificios, resumen, metricas = (
                        eval_res[0],
                        eval_res[1],
                        eval_res[2],
                        eval_res[3],
                    )
                    action_suggestions = eval_res[4] if len(eval_res) >= 5 else []
                    alternatives.append(
                        ScheduleAlternative(
                            rank=len(alternatives) + 1,
                            grupos=chosen,
                            outcome=outcome,
                            puntaje_compatibilidad=score,
                            es_parcial=False,
                            asignaturas_no_ubicadas=[],
                            sacrificios=sacrificios,
                            resumen_explicable=resumen,
                            metricas=metricas,
                            sugerencias_accion=action_suggestions,
                        )
                    )
                    no_good_sets.append([g.grupo_id for g in chosen])
                else:
                    # Sin mas alternativas factibles
                    break

            if alternatives:
                alternatives.sort(key=lambda a: (-a.puntaje_compatibilidad, a.rank))
                for idx, alt in enumerate(alternatives, start=1):
                    alt.rank = idx
                total_ms = (time.perf_counter() - t0) * 1000.0
                # Garantizar coherencia estricta: el outcome principal refleja exactamente la alternativa #1
                lead_outcome = alternatives[0].outcome
                return ScheduleGenerationResult(
                    outcome=lead_outcome,
                    alternativas=alternatives,
                    diagnostico_conflictos=[],
                    total_solve_time_ms=total_ms,
                )

        # 3. Manejo de infactibilidad (o parada sin incumbente): diagnostico + sugerencias + pase parcial
        diagnostics, suggestions = self._diagnose_infeasibility(
            candidate_groups=candidate_groups,
            eligible_by_subj=eligible_by_subj,
            filter_reasons=filter_reasons,
            requested_subjects=requested_order,
            prefs=preferences,
            locked_set=locked_set,
            locked_conflicts=locked_conflicts,
            subject_names=subject_names,
        )

        # Solo disparar recuperacion parcial si es infactible (no ante error tecnico/tiempo sin incumbente)
        is_infeasible = (
            bool(empty_subjects)
            or bool(locked_conflicts)
            or (
                primary_outcome is not None
                and primary_outcome.termination_status == SolverTerminationStatus.INFEASIBLE
            )
        )

        if is_infeasible:
            partial_alts: list[ScheduleAlternative] = []
            non_empty_subjects = [s for s in requested_order if eligible_by_subj.get(s)]
            was_cancelled = cancel_event is not None and cancel_event.is_set()
            if non_empty_subjects and not locked_conflicts and not was_cancelled:
                partial_no_goods: list[list[int]] = []
                # Respetar el presupuesto de tiempo configurado (sin exceder time_limit_seconds)
                partial_deadline = deadline
                for _ in range(min(3, max_k)):
                    if cancel_event is not None and cancel_event.is_set():
                        was_cancelled = True
                        break
                    rem_partial = partial_deadline - time.perf_counter()
                    if rem_partial <= 0.02:
                        break
                    p_outcome, p_chosen = self._solve_milp_once(
                        eligible_by_subj=eligible_by_subj,
                        requested_subjects=non_empty_subjects,
                        prefs=preferences,
                        locked_set=locked_set,
                        no_good_sets=partial_no_goods,
                        time_limit_s=max(0.02, rem_partial),
                        partial_mode=True,
                        cancel_event=cancel_event,
                    )
                    if p_outcome.termination_status == SolverTerminationStatus.INTERRUPTED:
                        was_cancelled = True
                        break
                    if not p_outcome.has_incumbent_solution or not p_chosen:
                        break

                    # Validar siempre soluciones parciales antes de entregarlas (0 cruces garantizado)
                    p_conflicts = validate_schedule_groups(
                        p_chosen,
                        min_gap_min=preferences.min_gap_between_classes_minutes,
                        campus_buffer_min=preferences.campus_transition_buffer_minutes,
                    )
                    if p_conflicts:
                        logger.error(
                            "Solucion parcial HiGHS descartada por conflicto post-check: %s",
                            p_conflicts,
                        )
                        partial_no_goods.append([g.grupo_id for g in p_chosen])
                        continue

                    placed_codes = {g.asignatura_codigo.upper() for g in p_chosen}
                    missing = [s for s in requested_order if s not in placed_codes]
                    eval_p_res = _evaluate_alternative_metrics_and_sacrifices(
                        p_chosen,
                        preferences,
                        requested_subjects=requested_order,
                        es_parcial=True,
                        all_groups_by_id=by_id_all,
                        subject_names=subject_names,
                    )
                    score, sacrificios, resumen, metricas = (
                        eval_p_res[0],
                        eval_p_res[1],
                        eval_p_res[2],
                        eval_p_res[3],
                    )
                    action_suggestions = eval_p_res[4] if len(eval_p_res) >= 5 else []
                    partial_alts.append(
                        ScheduleAlternative(
                            rank=len(partial_alts) + 1,
                            grupos=p_chosen,
                            outcome=p_outcome,
                            puntaje_compatibilidad=score,
                            es_parcial=True,
                            asignaturas_no_ubicadas=missing,
                            sacrificios=sacrificios,
                            resumen_explicable=f"[PARCIAL {len(p_chosen)}/{len(requested_order)}] {resumen}",
                            metricas=metricas,
                            sugerencias_accion=action_suggestions,
                        )
                    )
                    partial_no_goods.append([g.grupo_id for g in p_chosen])

            total_ms = (time.perf_counter() - t0) * 1000.0
            if was_cancelled and not partial_alts:
                cancel_outcome = translate_highs_status(
                    _highspy().HighsModelStatus.kInterrupt,
                    False,
                    None,
                    total_ms,
                )
                return ScheduleGenerationResult(
                    outcome=cancel_outcome,
                    alternativas=[],
                    diagnostico_conflictos=diagnostics,
                    sugerencias_correccion=suggestions,
                    total_solve_time_ms=total_ms,
                )

            final_outcome = ScheduleSolveOutcome(
                termination_status=SolverTerminationStatus.INFEASIBLE,
                has_incumbent_solution=bool(partial_alts),
                feasibility_status=(
                    FeasibilityStatus.FEASIBLE_PARTIAL
                    if partial_alts
                    else FeasibilityStatus.NO_SOLUTION
                ),
                is_proven_optimal=False,
                mip_relative_gap=None,
                solve_time_ms=total_ms,
                ui_status_label="Sin solución completa (conflictos detectados)",
                ui_detail_message=(
                    f"No se pudo ubicar el 100% de las asignaturas. Se generaron {len(partial_alts)} "
                    "opción(es) parcial(es) claramente marcadas."
                    if partial_alts
                    else "No existe combinación factible con las restricciones duras actuales."
                ),
            )
            return ScheduleGenerationResult(
                outcome=final_outcome,
                alternativas=partial_alts,
                diagnostico_conflictos=diagnostics,
                sugerencias_correccion=suggestions,
                total_solve_time_ms=total_ms,
            )

        total_ms = (time.perf_counter() - t0) * 1000.0
        fallback_outcome = primary_outcome or ScheduleSolveOutcome(
            termination_status=SolverTerminationStatus.SOLVER_ERROR,
            has_incumbent_solution=False,
            feasibility_status=FeasibilityStatus.NO_SOLUTION,
            is_proven_optimal=False,
            mip_relative_gap=None,
            solve_time_ms=total_ms,
            ui_status_label="Error técnico del optimizador",
            ui_detail_message="El solver finalizó sin solución disponible.",
        )
        return ScheduleGenerationResult(
            outcome=fallback_outcome,
            alternativas=[],
            diagnostico_conflictos=diagnostics,
            sugerencias_correccion=suggestions,
            total_solve_time_ms=total_ms,
        )

    def _filter_eligible_groups(
        self,
        *,
        candidate_groups: Sequence[CandidateGroup],
        requested_subjects: Sequence[str],
        prefs: SchedulePreferences,
        locked_set: set[int],
        excluded_set: set[int],
    ) -> tuple[dict[str, list[CandidateGroup]], dict[str, list[str]]]:
        wanted = set(requested_subjects)
        eligible: dict[str, list[CandidateGroup]] = {s: [] for s in requested_subjects}
        reasons: dict[str, list[str]] = defaultdict(list)

        teacher_prefs_by_subj: dict[str, list[TeacherPreference]] = defaultdict(list)
        for tp in prefs.docentes_preferidos:
            if tp.nivel != TeacherPreferenceLevel.INDIFERENTE:
                teacher_prefs_by_subj[tp.asignatura_codigo.strip().upper()].append(tp)

        for g in candidate_groups:
            code = g.asignatura_codigo.upper()
            if code not in wanted:
                continue

            is_locked = g.grupo_id in locked_set
            if is_locked:
                if g.sesiones or g.es_override_manual:
                    eligible[code].append(g)
                else:
                    reasons[code].append(f"Grupo fijado {g.codigo_canonico} no tiene sesiones activas.")
                continue

            if not g.activo_en_ultima_oferta:
                reasons[code].append("grupo inactivo en última oferta")
                continue
            if g.grupo_id in excluded_set:
                reasons[code].append("marcado sin cupo / descartado")
                continue
            if prefs.exclude_regional and g.categoria_grupo == GroupCategory.REGIONAL:
                reasons[code].append("sede REGIONAL excluida por defecto")
                continue
            if prefs.exclude_admin and g.categoria_grupo == GroupCategory.ADMINISTRATIVO:
                reasons[code].append("grupo ADMINISTRATIVO excluido por defecto")
                continue
            wanted_discs = prefs.selected_disciplines.get(code) or prefs.selected_disciplines.get(
                g.asignatura_codigo
            )
            if wanted_discs and not group_matches_selected_disciplines(g, wanted_discs):
                reasons[code].append("DISCIPLINA_NO_SELECCIONADA")
                continue

            subj_tprefs = teacher_prefs_by_subj.get(code, [])
            if subj_tprefs and not any(
                _group_matches_teacher_pref(
                    g,
                    tp,
                    accept_inferred=True,
                    min_inferred_confidence="cualquiera",
                )
                for tp in subj_tprefs
            ):
                reasons[code].append("DOCENTE_NO_SELECCIONADO")
                continue

            if not g.sesiones and not g.es_override_manual:
                reasons[code].append("sin sesiones horarias")
                continue

            violated = False
            for s in g.sesiones:
                viols = session_hard_time_violations(
                    s,
                    excluded_days=prefs.excluded_days,
                    hard_start_min=prefs.hard_start_min,
                    hard_end_min=prefs.hard_end_min,
                    forbidden_windows=prefs.forbidden_windows,
                )
                if viols:
                    violated = True
                    reasons[code].append(viols[0].tipo)
                    break
            if not violated:
                eligible[code].append(g)

        return eligible, reasons

    def _solve_milp_once(
        self,
        *,
        eligible_by_subj: dict[str, list[CandidateGroup]],
        requested_subjects: Sequence[str],
        prefs: SchedulePreferences,
        locked_set: set[int],
        no_good_sets: Sequence[Sequence[int]],
        time_limit_s: float,
        partial_mode: bool,
        cancel_event: threading.Event | None,
    ) -> tuple[ScheduleSolveOutcome, list[CandidateGroup]]:
        t0 = time.perf_counter()
        hs = _highspy()
        h = hs.Highs()
        h.silent()
        h.setOptionValue("time_limit", max(0.01, float(time_limit_s)))
        h.setOptionValue("threads", 1)

        if cancel_event is not None:
            def _on_mip_interrupt(evt: Any) -> None:
                if cancel_event.is_set():
                    evt.interrupt()

            h.cbMipInterrupt.subscribe(_on_mip_interrupt)

        # 1. Variables x[grupo_id]
        x_vars: dict[int, Any] = {}
        group_by_id: dict[int, CandidateGroup] = {}
        subj_groups: dict[str, list[CandidateGroup]] = {}

        for subj in requested_subjects:
            glist = eligible_by_subj.get(subj, [])
            if not glist:
                continue
            subj_groups[subj] = glist
            for g in glist:
                group_by_id[g.grupo_id] = g
                x_vars[g.grupo_id] = h.addBinary(name=f"x_{g.grupo_id}")

        # 2. Restriccion de seleccion por asignatura (+ fijacion de grupos matriculados)
        u_vars: dict[str, Any] = {}
        for subj, glist in subj_groups.items():
            expr = sum(x_vars[g.grupo_id] for g in glist)
            if partial_mode:
                u_a = h.addBinary(name=f"u_{subj}")
                u_vars[subj] = u_a
                h.addConstr(expr == u_a)
            else:
                h.addConstr(expr == 1)

        for gid in locked_set:
            if gid in x_vars:
                h.addConstr(x_vars[gid] == 1)

        # 3. Restricciones duras de no superposicion + buffer entre sedes
        subj_list = list(subj_groups.keys())
        for i in range(len(subj_list)):
            glist_a = subj_groups[subj_list[i]]
            for j in range(i + 1, len(subj_list)):
                glist_b = subj_groups[subj_list[j]]
                for ga in glist_a:
                    for gb in glist_b:
                        if (
                            groups_conflict(
                                ga,
                                gb,
                                min_gap_min=prefs.min_gap_between_classes_minutes,
                                campus_buffer_min=prefs.campus_transition_buffer_minutes,
                                use_inferred_zones=True,
                            )
                            is not None
                        ):
                            h.addConstr(x_vars[ga.grupo_id] + x_vars[gb.grupo_id] <= 1)

        # 4. Cortes no-good para Top-K alternativas diversas
        for prev_set in no_good_sets:
            present = [gid for gid in prev_set if gid in x_vars]
            if present:
                h.addConstr(sum(x_vars[gid] for gid in present) <= len(present) - 1)

        # 5. Variables diarias d[k], huecos muertos gap[k], sobrecarga y cambios de sede
        groups_on_day: dict[int, list[tuple[CandidateGroup, int, int, int]]] = defaultdict(list)
        zones_on_day: dict[tuple[int, LocationZone], list[int]] = defaultdict(list)

        for g in group_by_id.values():
            by_day: dict[int, list[tuple[int, int, LocationZone]]] = defaultdict(list)
            for s in g.sesiones:
                z = effective_zone_for_session(s, g, use_inferred_zone=True)
                by_day[s.dia_semana].append((s.hora_inicio_min, s.hora_fin_min, z))
            for day, slots in by_day.items():
                earliest = min(x[0] for x in slots)
                latest = max(x[1] for x in slots)
                dur = sum(max(0, x[1] - x[0]) for x in slots)
                groups_on_day[day].append((g, earliest, latest, dur))
                for z in {x[2] for x in slots}:
                    if z not in (LocationZone.VIRTUAL, LocationZone.SIN_RECURSO):
                        zones_on_day[(day, z)].append(g.grupo_id)

        d_vars: dict[int, Any] = {}
        gap_vars: dict[int, Any] = {}
        overload_vars: dict[int, Any] = {}
        zone_switch_vars: list[Any] = []
        max_daily_min = float(prefs.max_daily_academic_hours * 60.0)

        for day, entries in sorted(groups_on_day.items()):
            dk = h.addBinary(name=f"d_{day}")
            d_vars[day] = dk
            for g, _, _, _ in entries:
                h.addConstr(x_vars[g.grupo_id] <= dk)
            h.addConstr(dk <= sum(x_vars[g.grupo_id] for g, _, _, _ in entries))

            # Huecos muertos exactos via linealizacion Big-M acotada a 1440 min
            s_min = h.addVariable(lb=0.0, ub=_BIG_M_MINUTES, name=f"smin_{day}")
            s_max = h.addVariable(lb=0.0, ub=_BIG_M_MINUTES, name=f"smax_{day}")
            gap_k = h.addVariable(lb=0.0, ub=_BIG_M_MINUTES, name=f"gap_{day}")
            gap_vars[day] = gap_k

            for g, earliest, latest, _ in entries:
                h.addConstr(s_min <= float(earliest) + _BIG_M_MINUTES * (1 - x_vars[g.grupo_id]))
                h.addConstr(s_max >= float(latest) - _BIG_M_MINUTES * (1 - x_vars[g.grupo_id]))

            dur_expr = sum(float(dur) * x_vars[g.grupo_id] for g, _, _, dur in entries)
            h.addConstr(gap_k >= (s_max - s_min) - dur_expr - _BIG_M_MINUTES * (1 - dk))

            ov_k = h.addVariable(lb=0.0, ub=_BIG_M_MINUTES, name=f"ov_{day}")
            overload_vars[day] = ov_k
            h.addConstr(ov_k >= dur_expr - max_daily_min)

            # Cambios de zona fisica el mismo dia
            day_phys_zones = sorted(
                [z for (d_key, z) in zones_on_day if d_key == day],
                key=lambda z: z.value,
            )
            if len(day_phys_zones) >= 2:
                hz_vars: dict[LocationZone, Any] = {}
                for z in day_phys_zones:
                    hz = h.addBinary(name=f"hz_{day}_{z.value}")
                    hz_vars[z] = hz
                    for gid in zones_on_day[(day, z)]:
                        h.addConstr(x_vars[gid] <= hz)
                for idx_a in range(len(day_phys_zones)):
                    for idx_b in range(idx_a + 1, len(day_phys_zones)):
                        za, zb = day_phys_zones[idx_a], day_phys_zones[idx_b]
                        if zones_require_transition(za, zb):
                            zc = h.addVariable(lb=0.0, ub=1.0, name=f"zc_{day}_{idx_a}_{idx_b}")
                            h.addConstr(zc >= hz_vars[za] + hz_vars[zb] - 1)
                            zone_switch_vars.append(zc)

        # Dias de asistencia por encima de preferred_attendance_days
        extra_days = h.addVariable(lb=0.0, ub=7.0, name="extra_days")
        if d_vars:
            h.addConstr(
                extra_days >= sum(d_vars.values()) - float(prefs.preferred_attendance_days)
            )

        # 6. Regla especifica de Actividad Cultural (UPC09 - Bellas Artes):
        # Dia exclusivo: ningun dia con UPC09 puede mezclarse con otras asignaturas (incluida UPC08)
        if prefs.upc09_exclusive_day:
            has_upc_subj = any(s in UPC_EXCLUSIVE_CODES for s in subj_groups)
            has_other_subj = any(s not in UPC_EXCLUSIVE_CODES for s in subj_groups)
            if has_upc_subj and has_other_subj:
                for day, entries in sorted(groups_on_day.items()):
                    upc_gids = [
                        g.grupo_id
                        for g, _, _, _ in entries
                        if g.asignatura_codigo.upper() in UPC_EXCLUSIVE_CODES
                    ]
                    other_gids = [
                        g.grupo_id
                        for g, _, _, _ in entries
                        if g.asignatura_codigo.upper() not in UPC_EXCLUSIVE_CODES
                    ]
                    if upc_gids and other_gids:
                        d_upc_k = h.addBinary(name=f"dupc_{day}")
                        d_other_k = h.addBinary(name=f"dother_{day}")
                        for gid in upc_gids:
                            h.addConstr(x_vars[gid] <= d_upc_k)
                        for gid in other_gids:
                            h.addConstr(x_vars[gid] <= d_other_k)
                        h.addConstr(d_upc_k + d_other_k <= 1)

        # 7. Funcion objetivo multi-criterio
        obj_terms: list[Any] = []

        if partial_mode and u_vars:
            obj_terms.append(10000.0 * sum(u_vars.values()))

        # Preferencias de grupo especifico (Nivel 1: +300), docente (Nivel 2: +120/+50) y rango horario blando
        preferred_group_set = {int(gid) for gid in prefs.preferred_group_ids}
        prefs_by_subj: dict[str, list[TeacherPreference]] = defaultdict(list)
        for tp in prefs.docentes_preferidos:
            if tp.nivel != TeacherPreferenceLevel.INDIFERENTE:
                prefs_by_subj[tp.asignatura_codigo.strip().upper()].append(tp)

        for gid, g in group_by_id.items():
            coeff = 0.0
            if gid in preferred_group_set:
                coeff += 300.0
            subj_tp = prefs_by_subj.get(g.asignatura_codigo.upper(), [])
            if subj_tp:
                if any(
                    tp.nivel == TeacherPreferenceLevel.PREFERIDO
                    and _group_matches_teacher_pref(
                        g,
                        tp,
                        accept_inferred=True,
                        min_inferred_confidence="cualquiera",
                    )
                    for tp in subj_tp
                ):
                    coeff += 120.0
                elif any(
                    tp.nivel == TeacherPreferenceLevel.ALTERNATIVO
                    and _group_matches_teacher_pref(
                        g,
                        tp,
                        accept_inferred=True,
                        min_inferred_confidence="cualquiera",
                    )
                    for tp in subj_tp
                ):
                    coeff += 50.0

            soft_out = _soft_time_out_of_range_minutes(g, prefs.soft_start_min, prefs.soft_end_min)
            if soft_out > 0:
                coeff -= 0.6 * float(soft_out)

            if coeff != 0.0:
                obj_terms.append(coeff * x_vars[gid])

        # Evitar sabados
        if prefs.avoid_saturdays and 6 in d_vars:
            obj_terms.append(-(float(prefs.avoid_saturdays_weight) * 2.5) * d_vars[6])

        # Minimizar huecos muertos
        if prefs.prefer_compact_schedule and gap_vars:
            obj_terms.append(-0.25 * sum(gap_vars.values()))

        # Minimizar dias de asistencia y exceso sobre preferred_attendance_days
        if d_vars:
            obj_terms.append(-18.0 * sum(d_vars.values()))
        obj_terms.append(-35.0 * extra_days)

        # Minimizar cambios de zona y sobrecarga diaria
        if zone_switch_vars:
            obj_terms.append(-40.0 * sum(zone_switch_vars))
        if overload_vars:
            obj_terms.append(-0.5 * sum(overload_vars.values()))

        # Ejecutar optimizacion HiGHS
        try:
            if obj_terms:
                h.maximize(sum(obj_terms))
            else:
                h.run()
        except Exception:
            logger.exception("Excepcion al ejecutar HiGHS MILP.")
            elapsed_ms = (time.perf_counter() - t0) * 1000.0
            return (
                translate_highs_status(
                    hs.HighsModelStatus.kSolveError,
                    False,
                    None,
                    elapsed_ms,
                    is_partial_pass=partial_mode,
                ),
                [],
            )

        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        model_status = h.getModelStatus()
        info = h.getInfo()
        has_feasible_primal = (
            int(info.primal_solution_status)
            == int(hs.SolutionStatus.kSolutionStatusFeasible)
        )
        raw_gap = float(info.mip_gap) if hasattr(info, "mip_gap") else None

        outcome = translate_highs_status(
            model_status,
            has_feasible_primal,
            raw_gap,
            elapsed_ms,
            is_partial_pass=partial_mode,
        )

        chosen: list[CandidateGroup] = []
        if outcome.has_incumbent_solution:
            for gid, var in x_vars.items():
                if float(h.val(var)) > 0.5:
                    chosen.append(group_by_id[gid])
            chosen.sort(key=lambda g: (g.asignatura_codigo, g.codigo_canonico))

        return outcome, chosen

    def _diagnose_infeasibility(
        self,
        *,
        candidate_groups: Sequence[CandidateGroup],
        eligible_by_subj: dict[str, list[CandidateGroup]],
        filter_reasons: dict[str, list[str]],
        requested_subjects: Sequence[str],
        prefs: SchedulePreferences,
        locked_set: set[int],
        locked_conflicts: Sequence[Any],
        subject_names: dict[str, str] | None = None,
    ) -> tuple[list[str], list[InfeasibilitySuggestion]]:
        diagnostics: list[str] = []
        suggestions: list[InfeasibilitySuggestion] = []
        seen_action_keys: set[tuple[str, str]] = set()
        name_map: dict[str, str] = dict(subject_names or {})
        for g in candidate_groups:
            if g.asignatura_nombre:
                name_map.setdefault(g.asignatura_codigo.upper(), g.asignatura_nombre)

        by_subj_active: dict[str, list[CandidateGroup]] = defaultdict(list)
        for g in candidate_groups:
            if g.activo_en_ultima_oferta and (g.sesiones or g.es_override_manual):
                by_subj_active[g.asignatura_codigo.upper()].append(g)

        teacher_pref_subjects = {
            tp.asignatura_codigo.strip().upper()
            for tp in prefs.docentes_preferidos
            if tp.nivel != TeacherPreferenceLevel.INDIFERENTE
        }

        def _add_suggestion(sugg: InfeasibilitySuggestion) -> None:
            key = (sugg.codigo_accion, str(sorted(sugg.parametros.items())))
            if key not in seen_action_keys:
                seen_action_keys.add(key)
                suggestions.append(sugg)

        def _blocking_windows_for_subject(subj_code: str) -> list[ForbiddenTimeWindow]:
            hits: list[ForbiddenTimeWindow] = []
            for win in prefs.forbidden_windows:
                for g in by_subj_active.get(subj_code, []):
                    if any(
                        session_hard_time_violations(s, forbidden_windows=[win])
                        for s in g.sesiones
                    ):
                        if win not in hits:
                            hits.append(win)
                        break
            return hits

        def _window_label(win: ForbiddenTimeWindow) -> str:
            day_lbl = (
                "Todos los días"
                if win.dia_semana is None
                else DAY_NAMES_ES.get(win.dia_semana, f"Día {win.dia_semana}")
            )
            return (
                f"{day_lbl} {format_minutes_hhmm(win.hora_inicio_min)}–"
                f"{format_minutes_hhmm(win.hora_fin_min)}"
            )

        # 1. Conflictos directos entre grupos ya fijados (Plan B)
        by_id = {g.grupo_id: g for g in candidate_groups}
        for lc in locked_conflicts:
            msg = f"Conflicto entre grupos fijados: {lc.mensaje}"
            name_a = name_map.get(lc.asignatura_a.upper(), "")
            if name_a and name_a not in msg:
                msg = msg.replace(lc.asignatura_a, f"{name_a} ({lc.asignatura_a})", 1)
            if lc.asignatura_b:
                name_b = name_map.get(lc.asignatura_b.upper(), "")
                if name_b and name_b not in msg:
                    msg = msg.replace(lc.asignatura_b, f"{name_b} ({lc.asignatura_b})", 1)
            diagnostics.append(msg)
            for gid in sorted(locked_set):
                lg = by_id.get(gid)
                if lg is not None and lg.asignatura_codigo.upper() in {
                    lc.asignatura_a.upper(),
                    (lc.asignatura_b or "").upper(),
                }:
                    lg_lbl = _subject_label(lg.asignatura_codigo, name_map)
                    _add_suggestion(
                        InfeasibilitySuggestion(
                            codigo_accion="DOWNGRADE_LOCKED_TO_PREFERRED",
                            mensaje_problema=msg,
                            sugerencia_texto=(
                                f"Cambiar {lg_lbl} G{lg.codigo_canonico} de Fijado a Priorizado"
                            ),
                            parametros={
                                "grupo_id": lg.grupo_id,
                                "asignatura_codigo": lg.asignatura_codigo.upper(),
                            },
                        )
                    )

        # 2. Asignaturas que quedaron sin ningun grupo elegible tras filtros duros
        for subj in requested_subjects:
            if not eligible_by_subj.get(subj):
                s_lbl = _subject_label(subj, name_map)
                rs = filter_reasons.get(subj, [])
                if not rs:
                    diagnostics.append(f"{s_lbl} no tiene grupos activos ofertados en este periodo.")
                elif all(r == "DIA_EXCLUIDO" for r in rs):
                    excl_names = ", ".join(DAY_NAMES_ES.get(d, str(d)) for d in prefs.excluded_days)
                    msg = f"{s_lbl} solo tiene oferta en días que marcaste como excluidos ({excl_names})."
                    diagnostics.append(msg)
                    if 6 in prefs.excluded_days:
                        _add_suggestion(
                            InfeasibilitySuggestion(
                                codigo_accion="ALLOW_SATURDAYS",
                                mensaje_problema=msg,
                                sugerencia_texto="Permitir sábados y reintentar",
                                parametros={},
                            )
                        )
                elif "FRANJA_PROHIBIDA" in rs:
                    msg = f"Todos los grupos elegibles de {s_lbl} tocan una franja horaria prohibida."
                    diagnostics.append(msg)
                    for win in _blocking_windows_for_subject(subj):
                        _add_suggestion(
                            InfeasibilitySuggestion(
                                codigo_accion="REMOVE_FORBIDDEN_WINDOW",
                                mensaje_problema=msg,
                                sugerencia_texto=f"Quitar bloqueo {_window_label(win)} y reintentar",
                                parametros={
                                    "dia_semana": 0 if win.dia_semana is None else win.dia_semana,
                                    "hora_inicio_min": win.hora_inicio_min,
                                    "hora_fin_min": win.hora_fin_min,
                                },
                            )
                        )
                elif "RANGO_DURO" in rs:
                    msg = f"Todos los grupos elegibles de {s_lbl} quedan fuera de tu rango horario obligatorio."
                    diagnostics.append(msg)
                    _add_suggestion(
                        InfeasibilitySuggestion(
                            codigo_accion="RELAX_HARD_RANGE",
                            mensaje_problema=msg,
                            sugerencia_texto="Desactivar límites horarios obligatorios y reintentar",
                            parametros={},
                        )
                    )
                elif all("sin cupo" in r for r in rs):
                    msg = f"Todos los grupos de {s_lbl} fueron marcados sin cupo / descartados."
                    diagnostics.append(msg)
                    _add_suggestion(
                        InfeasibilitySuggestion(
                            codigo_accion="CLEAR_EXCLUDED_GROUPS",
                            mensaje_problema=msg,
                            sugerencia_texto=f"Restaurar grupos descartados de {s_lbl} y reintentar",
                            parametros={"asignatura_codigo": subj},
                        )
                    )
                elif all(r == "DISCIPLINA_NO_SELECCIONADA" for r in rs):
                    chosen_d = prefs.selected_disciplines.get(subj, [])
                    msg = (
                        f"Ningún grupo elegible de {s_lbl} corresponde a la(s) disciplina(s) "
                        f"elegida(s): {', '.join(chosen_d)}."
                    )
                    diagnostics.append(msg)
                    _add_suggestion(
                        InfeasibilitySuggestion(
                            codigo_accion="RELAX_DISCIPLINE_FILTER",
                            mensaje_problema=msg,
                            sugerencia_texto=f"Ampliar disciplinas de {s_lbl} y reintentar",
                            parametros={"asignatura_codigo": subj},
                        )
                    )
                elif all(r == "DOCENTE_NO_SELECCIONADO" for r in rs):
                    msg = f"Ningún grupo elegible de {s_lbl} corresponde al docente seleccionado."
                    diagnostics.append(msg)
                    _add_suggestion(
                        InfeasibilitySuggestion(
                            codigo_accion="RELAX_TEACHER_FILTER",
                            mensaje_problema=msg,
                            sugerencia_texto=f"Pasar docente de {s_lbl} a Indiferente y reintentar",
                            parametros={"asignatura_codigo": subj},
                        )
                    )
                elif all("REGIONAL" in r or "ADMINISTRATIVO" in r for r in rs):
                    msg = f"{s_lbl} solo tiene grupos REGIONAL/ADMINISTRATIVO (excluidos por defecto)."
                    diagnostics.append(msg)
                    if any("REGIONAL" in r for r in rs) and prefs.exclude_regional:
                        _add_suggestion(
                            InfeasibilitySuggestion(
                                codigo_accion="INCLUDE_REGIONAL",
                                mensaje_problema=msg,
                                sugerencia_texto="Incluir grupos de sede regional y reintentar",
                                parametros={},
                            )
                        )
                    if any("ADMINISTRATIVO" in r for r in rs) and prefs.exclude_admin:
                        _add_suggestion(
                            InfeasibilitySuggestion(
                                codigo_accion="INCLUDE_ADMIN",
                                mensaje_problema=msg,
                                sugerencia_texto="Incluir grupos administrativos y reintentar",
                                parametros={},
                            )
                        )
                else:
                    top_reasons = sorted(set(rs))[:3]
                    msg = f"{s_lbl} quedó sin grupos elegibles tras filtros duros ({', '.join(top_reasons)})."
                    diagnostics.append(msg)
                    if subj in teacher_pref_subjects:
                        _add_suggestion(
                            InfeasibilitySuggestion(
                                codigo_accion="RELAX_TEACHER_FILTER",
                                mensaje_problema=msg,
                                sugerencia_texto=f"Pasar docente de {s_lbl} a Indiferente y reintentar",
                                parametros={"asignatura_codigo": subj},
                            )
                        )
                    for win in _blocking_windows_for_subject(subj):
                        _add_suggestion(
                            InfeasibilitySuggestion(
                                codigo_accion="REMOVE_FORBIDDEN_WINDOW",
                                mensaje_problema=msg,
                                sugerencia_texto=f"Quitar bloqueo {_window_label(win)} y reintentar",
                                parametros={
                                    "dia_semana": 0 if win.dia_semana is None else win.dia_semana,
                                    "hora_inicio_min": win.hora_inicio_min,
                                    "hora_fin_min": win.hora_fin_min,
                                },
                            )
                        )

        # 3. Pares de asignaturas mutuamente excluyentes (todos sus grupos se cruzan entre si)
        non_empty = [s for s in requested_subjects if eligible_by_subj.get(s)]
        for i in range(len(non_empty)):
            sa = non_empty[i]
            ga_list = eligible_by_subj[sa]
            for j in range(i + 1, len(non_empty)):
                sb = non_empty[j]
                gb_list = eligible_by_subj[sb]
                all_clash = True
                for ga in ga_list:
                    for gb in gb_list:
                        if (
                            groups_conflict(
                                ga,
                                gb,
                                min_gap_min=prefs.min_gap_between_classes_minutes,
                                campus_buffer_min=prefs.campus_transition_buffer_minutes,
                            )
                            is None
                        ):
                            all_clash = False
                            break
                    if not all_clash:
                        break
                if all_clash:
                    sa_lbl = _subject_label(sa, name_map)
                    sb_lbl = _subject_label(sb, name_map)
                    msg = (
                        f"{sa_lbl} y {sb_lbl} se cruzan (o incumplen el margen entre sedes) "
                        f"en todos sus grupos elegibles."
                    )
                    diagnostics.append(msg)
                    # Analisis "what-if" ligero para sugerir el filtro exacto que desbloquea el cruce
                    raw_a = by_subj_active.get(sa, [])
                    raw_b = by_subj_active.get(sb, [])
                    if sa in teacher_pref_subjects and any(
                        groups_conflict(
                            ga,
                            gb,
                            min_gap_min=prefs.min_gap_between_classes_minutes,
                            campus_buffer_min=prefs.campus_transition_buffer_minutes,
                        )
                        is None
                        for ga in raw_a
                        for gb in gb_list
                    ):
                        _add_suggestion(
                            InfeasibilitySuggestion(
                                codigo_accion="RELAX_TEACHER_FILTER",
                                mensaje_problema=msg,
                                sugerencia_texto=f"Liberar docente de {sa_lbl} y reintentar",
                                parametros={"asignatura_codigo": sa},
                            )
                        )
                    if sb in teacher_pref_subjects and any(
                        groups_conflict(
                            ga,
                            gb,
                            min_gap_min=prefs.min_gap_between_classes_minutes,
                            campus_buffer_min=prefs.campus_transition_buffer_minutes,
                        )
                        is None
                        for ga in ga_list
                        for gb in raw_b
                    ):
                        _add_suggestion(
                            InfeasibilitySuggestion(
                                codigo_accion="RELAX_TEACHER_FILTER",
                                mensaje_problema=msg,
                                sugerencia_texto=f"Liberar docente de {sb_lbl} y reintentar",
                                parametros={"asignatura_codigo": sb},
                            )
                        )
                    if prefs.campus_transition_buffer_minutes > 0 and any(
                        groups_conflict(
                            ga,
                            gb,
                            min_gap_min=prefs.min_gap_between_classes_minutes,
                            campus_buffer_min=0,
                        )
                        is None
                        for ga in ga_list
                        for gb in gb_list
                    ):
                        _add_suggestion(
                            InfeasibilitySuggestion(
                                codigo_accion="REDUCE_CAMPUS_BUFFER",
                                mensaje_problema=msg,
                                sugerencia_texto="Reducir margen entre sedes a 0 min y reintentar",
                                parametros={"minutes": 0},
                            )
                        )
                    for target_s in (sa, sb):
                        for win in _blocking_windows_for_subject(target_s):
                            _add_suggestion(
                                InfeasibilitySuggestion(
                                    codigo_accion="REMOVE_FORBIDDEN_WINDOW",
                                    mensaje_problema=msg,
                                    sugerencia_texto=(
                                        f"Quitar bloqueo {_window_label(win)} para liberar grupos "
                                        f"de {_subject_label(target_s, name_map)}"
                                    ),
                                    parametros={
                                        "dia_semana": 0 if win.dia_semana is None else win.dia_semana,
                                        "hora_inicio_min": win.hora_inicio_min,
                                        "hora_fin_min": win.hora_fin_min,
                                    },
                                )
                            )
                    if 6 in prefs.excluded_days and any(
                        any(s.dia_semana == 6 for s in g.sesiones) for g in [*raw_a, *raw_b]
                    ):
                        _add_suggestion(
                            InfeasibilitySuggestion(
                                codigo_accion="ALLOW_SATURDAYS",
                                mensaje_problema=msg,
                                sugerencia_texto="Permitir sábados para abrir más grupos y reintentar",
                                parametros={},
                            )
                        )

        # 4. Bloqueo causado por un grupo fijado (Plan B adaptativo o fijado en paso 2)
        for locked_gid in locked_set:
            lg = by_id.get(locked_gid)
            if lg is None:
                continue
            lg_lbl = _subject_label(lg.asignatura_codigo, name_map)
            for subj in non_empty:
                if subj == lg.asignatura_codigo.upper():
                    continue
                glist = eligible_by_subj[subj]
                if glist and all(
                    groups_conflict(
                        lg,
                        g,
                        min_gap_min=prefs.min_gap_between_classes_minutes,
                        campus_buffer_min=prefs.campus_transition_buffer_minutes,
                    )
                    is not None
                    for g in glist
                ):
                    s_lbl = _subject_label(subj, name_map)
                    msg = (
                        f"El grupo fijado {lg_lbl} (G{lg.codigo_canonico}) se cruza "
                        f"con todos los grupos disponibles de {s_lbl}."
                    )
                    diagnostics.append(msg)
                    _add_suggestion(
                        InfeasibilitySuggestion(
                            codigo_accion="DOWNGRADE_LOCKED_TO_PREFERRED",
                            mensaje_problema=msg,
                            sugerencia_texto=(
                                f"Cambiar {lg_lbl} G{lg.codigo_canonico} de Fijado a Priorizado"
                            ),
                            parametros={
                                "grupo_id": lg.grupo_id,
                                "asignatura_codigo": lg.asignatura_codigo.upper(),
                            },
                        )
                    )
                    _add_suggestion(
                        InfeasibilitySuggestion(
                            codigo_accion="UNLOCK_GROUP",
                            mensaje_problema=msg,
                            sugerencia_texto=f"Liberar grupo fijado {lg_lbl} G{lg.codigo_canonico}",
                            parametros={"grupo_id": lg.grupo_id},
                        )
                    )

        if not diagnostics:
            if prefs.upc09_exclusive_day and any(
                s in UPC_EXCLUSIVE_CODES for s in requested_subjects
            ):
                msg = (
                    "No fue posible reservar un día exclusivo para Actividad Cultural (UPC09) "
                    "completamente separado del resto de asignaturas bajo las restricciones actuales."
                )
                diagnostics.append(msg)
                _add_suggestion(
                    InfeasibilitySuggestion(
                        codigo_accion="DISABLE_UPC09_EXCLUSIVE_DAY",
                        mensaje_problema=msg,
                        sugerencia_texto="Desactivar día exclusivo para Actividad Cultural (UPC09) y reintentar",
                        parametros={},
                    )
                )
            else:
                msg = (
                    "Combinación global infactible: existen ciclos de cruces entre 3 o más asignaturas "
                    "bajo las restricciones actuales."
                )
                diagnostics.append(msg)
                if 6 in prefs.excluded_days:
                    _add_suggestion(
                        InfeasibilitySuggestion(
                            codigo_accion="ALLOW_SATURDAYS",
                            mensaje_problema=msg,
                            sugerencia_texto="Permitir sábados y reintentar",
                            parametros={},
                        )
                    )
                for win in prefs.forbidden_windows[:2]:
                    _add_suggestion(
                        InfeasibilitySuggestion(
                            codigo_accion="REMOVE_FORBIDDEN_WINDOW",
                            mensaje_problema=msg,
                            sugerencia_texto=f"Quitar bloqueo {_window_label(win)} y reintentar",
                            parametros={
                                "dia_semana": 0 if win.dia_semana is None else win.dia_semana,
                                "hora_inicio_min": win.hora_inicio_min,
                                "hora_fin_min": win.hora_fin_min,
                            },
                        )
                    )
                for subj in sorted(teacher_pref_subjects)[:2]:
                    s_lbl = _subject_label(subj, name_map)
                    _add_suggestion(
                        InfeasibilitySuggestion(
                            codigo_accion="RELAX_TEACHER_FILTER",
                            mensaje_problema=msg,
                            sugerencia_texto=f"Liberar docente de {s_lbl} y reintentar",
                            parametros={"asignatura_codigo": subj},
                        )
                    )
        return diagnostics, suggestions
