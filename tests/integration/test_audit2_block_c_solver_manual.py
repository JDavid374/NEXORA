"""Pruebas de regresion Bloque C (Auditoria 2): HALLAZGO-05, HALLAZGO-08 y HALLAZGO-10."""

from __future__ import annotations

import threading
from pathlib import Path
from unittest.mock import patch

from nexora.application.dto.planner_dto import ImportOfferCommand, RunHistoricalMatchCommand
from nexora.application.dto.schedule_dto import (
    GenerateSchedulesCommand,
    SaveAlternativeAsScheduleCommand,
)
from nexora.bootstrap import build_app_container
from nexora.domain.entities.schedule import (
    ForbiddenTimeWindow,
    ScheduleAlternative,
    SchedulePreferences,
    ScheduleSolveOutcome,
    TeacherPreference,
)
from nexora.domain.enums.domain_enums import (
    FeasibilityStatus,
    GroupCategory,
    ScheduleStatus,
    SolverTerminationStatus,
    TeacherPreferenceLevel,
)
from nexora.domain.rules.overlap_rules import validate_schedule_groups
from nexora.infrastructure.optimization.highs_schedule_solver import HiGHSScheduleSolver
from nexora.infrastructure.persistence.repositories.schedule_repo import ScheduleRepository

FIXTURES_DIR = Path(__file__).resolve().parents[1] / "fixtures" / "pdfs"


def _seed_262_and_271(tmp_path: Path):
    container = build_app_container(
        config_dir_override=tmp_path / "cfg",
        data_dir_override=tmp_path / "data",
    )
    container.import_offer_uc.execute(
        ImportOfferCommand(
            FIXTURES_DIR / "Consultar-Horario_2026-2.pdf",
            es_objetivo=False,
            es_historico=True,
        )
    )
    r271 = container.import_offer_uc.execute(
        ImportOfferCommand(
            FIXTURES_DIR / "Consultar-Horario_2027-1.pdf",
            es_objetivo=True,
            es_historico=False,
        )
    )
    container.historical_match_uc.execute(
        RunHistoricalMatchCommand(target_periodo_id=r271.periodo_id)
    )
    return container, r271.periodo_id


def test_hallazgo_05_inferred_media_teacher_no_false_sacrifice_and_multi_teacher_prefs(
    tmp_path: Path,
) -> None:
    """HALLAZGO-05: docente inferido media/baja sin sacrificio falso + soporte preferido y alternativo."""
    container, p271 = _seed_262_and_271(tmp_path)
    try:
        with container.create_uow() as uow:
            cands = ScheduleRepository(uow.session).load_candidate_groups(p271)

        alta_by_subj: dict[str, set[str]] = {}
        for g in cands:
            if g.inferencia_confianza == "alta" and g.docente_inferido_id:
                alta_by_subj.setdefault(g.asignatura_codigo, set()).add(g.docente_inferido_id)

        pure_media = next(
            g
            for g in cands
            if g.docente_inferido_id
            and g.inferencia_confianza in ("media", "baja")
            and g.docente_inferido_id not in alta_by_subj.get(g.asignatura_codigo, set())
            and g.categoria_grupo not in (GroupCategory.REGIONAL, GroupCategory.ADMINISTRATIVO)
        )

        # 1. Elegir docente inferido de confianza media/baja con min_inferred_confidence='alta' por defecto
        res = container.generate_schedules_uc.execute(
            GenerateSchedulesCommand(
                preferences=SchedulePreferences(
                    periodo_id=p271,
                    asignaturas_codigos=[pure_media.asignatura_codigo],
                    docentes_preferidos=[
                        TeacherPreference(
                            asignatura_codigo=pure_media.asignatura_codigo,
                            docente_identificacion=pure_media.docente_inferido_id or "",
                            docente_nombre=pure_media.docente_inferido_nombre or "",
                            nivel=TeacherPreferenceLevel.PREFERIDO,
                        )
                    ],
                    min_inferred_confidence="alta",
                    max_alternatives=1,
                )
            )
        )
        assert res.alternativas
        alt0 = res.alternativas[0]
        assert alt0.grupos[0].docente_inferido_id == pure_media.docente_inferido_id
        assert alt0.metricas["docentes_preferidos_cumplidos"] == 1
        assert alt0.metricas["docentes_preferidos_totales"] == 1
        assert not any("no fue posible asignar" in s for s in alt0.sacrificios)

        # 2. Elegir unicamente un docente en nivel ALTERNATIVO (sin preferido principal) -> sin sacrificio falso
        res_alt_only = container.generate_schedules_uc.execute(
            GenerateSchedulesCommand(
                preferences=SchedulePreferences(
                    periodo_id=p271,
                    asignaturas_codigos=[pure_media.asignatura_codigo],
                    docentes_preferidos=[
                        TeacherPreference(
                            asignatura_codigo=pure_media.asignatura_codigo,
                            docente_identificacion=pure_media.docente_inferido_id or "",
                            docente_nombre=pure_media.docente_inferido_nombre or "",
                            nivel=TeacherPreferenceLevel.ALTERNATIVO,
                        )
                    ],
                    max_alternatives=1,
                )
            )
        )
        alt_only = res_alt_only.alternativas[0]
        assert alt_only.metricas["docentes_preferidos_cumplidos"] == 1
        assert not any("no el preferido principal" in s for s in alt_only.sacrificios)

        # 3. PlannerBuilderViewModel soporta simultaneamente 1 preferido + 1 alternativo
        b_vm = container.planner_builder_vm
        b_vm.setActivePeriod(p271)
        b_vm.toggleSubject("HM201")
        teachers = b_vm.selectedSubjectCards[0]["teachers"]
        assert len(teachers) >= 2
        b_vm.setTeacherPreference("HM201", teachers[0]["identificacion"], teachers[0]["nombre"], "preferido")
        b_vm.setTeacherPreference("HM201", teachers[1]["identificacion"], teachers[1]["nombre"], "alternativo")
        card = b_vm.selectedSubjectCards[0]
        assert card["preferred_teacher_id"] == teachers[0]["identificacion"]
        assert teachers[1]["identificacion"] in card["alternative_teacher_ids"]
        built = b_vm.build_preferences()
        assert len(built.docentes_preferidos) == 2
        assert {tp.nivel for tp in built.docentes_preferidos} == {
            TeacherPreferenceLevel.PREFERIDO,
            TeacherPreferenceLevel.ALTERNATIVO,
        }
    finally:
        container.shutdown()


def test_hallazgo_08_manual_subject_no_orphans_on_discard_and_zero_session_plan_b(
    tmp_path: Path,
) -> None:
    """HALLAZGO-08: asignaturas manuales no dejan huerfanos al descartar y 0 sesiones funcionan en Plan B."""
    container, p271 = _seed_262_and_271(tmp_path)
    try:
        with container.create_uow() as uow:
            cands = ScheduleRepository(uow.session).load_candidate_groups(p271)

        base_grp = next(
            g
            for g in cands
            if g.sesiones
            and g.categoria_grupo not in (GroupCategory.REGIONAL, GroupCategory.ADMINISTRATIVO)
        )
        base_ses = base_grp.sesiones[0]
        ok_outcome = ScheduleSolveOutcome(
            termination_status=SolverTerminationStatus.OPTIMAL,
            has_incumbent_solution=True,
            feasibility_status=FeasibilityStatus.FEASIBLE_COMPLETE,
            is_proven_optimal=True,
            mip_relative_gap=0.0,
            solve_time_ms=1.0,
            ui_status_label="Óptimo probado",
            ui_detail_message="OK",
        )
        saved = container.save_schedule_uc.execute(
            SaveAlternativeAsScheduleCommand(
                periodo_id=p271,
                nombre="Horario Manual Test",
                alternative=ScheduleAlternative(
                    rank=1,
                    grupos=[base_grp],
                    outcome=ok_outcome,
                    puntaje_compatibilidad=100.0,
                    es_parcial=False,
                ),
                tipo_estado=ScheduleStatus.PLANIFICADO,
            )
        )
        assert saved.horario.id is not None

        vm = container.my_schedule_vm
        vm.refreshAll()
        vm.selectSchedule(saved.horario.id)

        # 1. Agregar asignatura manual al borrador y descartar -> 0 filas en SQLite
        vm.addManualSubjectToDraft(
            "TMP999",
            "ELECTIVA DESCARTADA",
            "01-TMP",
            True,
            1,
            14,
            16,
            False,
            3,
            14,
            16,
            "DOCENTE TMP",
            "AULA-1",
        )
        assert vm.hasDraftChanges is True
        assert any(g["asignatura_codigo"] == "TMP999" for g in vm.detailedGroups)
        with container.create_uow() as uow:
            assert ScheduleRepository(uow.session).load_candidate_groups(p271, ["TMP999"]) == []

        vm.discardDraftEdit()
        assert vm.hasDraftChanges is False
        with container.create_uow() as uow:
            assert ScheduleRepository(uow.session).load_candidate_groups(p271, ["TMP999"]) == []

        # 2. Agregar asignatura manual que choca con base_grp -> commit falla y revierte sin dejar huerfanos
        clash_start_h = max(6, min(21, base_ses.hora_inicio_min // 60))
        clash_end_h = max(clash_start_h + 1, min(22, (base_ses.hora_fin_min + 59) // 60))
        vm.addManualSubjectToDraft(
            "CLASH99",
            "MATERIA CON CRUCE",
            "01-CLASH",
            True,
            base_ses.dia_semana,
            clash_start_h,
            clash_end_h,
            False,
            3,
            14,
            16,
            "",
            "",
        )
        assert len(vm.liveConflicts) >= 1
        vm.commitDraftEdit("Debe fallar por cruce")
        with container.create_uow() as uow:
            assert ScheduleRepository(uow.session).load_candidate_groups(p271, ["CLASH99"]) == []
        vm.discardDraftEdit()

        # 3. Agregar asignatura manual SIN horario fijo (0 sesiones, ej. Proyecto de Grado) y guardar v2
        vm.addManualSubjectToDraft(
            "PG900",
            "PROYECTO DE GRADO",
            "01-PG",
            False,  # sin sesiones fijas
            1,
            14,
            16,
            False,
            3,
            14,
            16,
            "DIRECTOR PG",
            "",
        )
        assert vm.liveConflicts == []
        vm.commitDraftEdit("Agregar proyecto de grado flexible")
        with container.create_uow() as uow:
            pg_groups = ScheduleRepository(uow.session).load_candidate_groups(p271, ["PG900"])
            assert len(pg_groups) == 1
            pg_grp = pg_groups[0]
            assert pg_grp.es_override_manual is True
            assert len(pg_grp.sesiones) == 0

        # 4. Compatible con el solver y Plan B adaptativo (fijado junto a otra asignatura)
        gen = container.generate_schedules_uc.execute(
            GenerateSchedulesCommand(
                preferences=SchedulePreferences(
                    periodo_id=p271,
                    asignaturas_codigos=["PG900", base_grp.asignatura_codigo],
                    locked_group_ids=[pg_grp.grupo_id],
                    max_alternatives=2,
                )
            )
        )
        assert gen.outcome.termination_status == SolverTerminationStatus.OPTIMAL
        assert gen.alternativas and not gen.alternativas[0].es_parcial
        assert any(g.grupo_id == pg_grp.grupo_id for g in gen.alternativas[0].grupos)
        assert validate_schedule_groups(gen.alternativas[0].grupos) == []
    finally:
        container.shutdown()


def test_hallazgo_10_topk_outcome_consistency_cancellation_and_partial_validation(
    tmp_path: Path,
) -> None:
    """HALLAZGO-10: coherencia outcome #1, cancelacion cooperativa y validacion en pase parcial."""
    container, p271 = _seed_262_and_271(tmp_path)
    try:
        with container.create_uow() as uow:
            cands = ScheduleRepository(uow.session).load_candidate_groups(p271)

        by_subj: dict[str, list] = {}
        for g in cands:
            if g.categoria_grupo not in (GroupCategory.REGIONAL, GroupCategory.ADMINISTRATIVO):
                by_subj.setdefault(g.asignatura_codigo, []).append(g)

        subjs = [c for c, gl in sorted(by_subj.items()) if len(gl) >= 3][:3]

        # 1. Cancelacion cooperativa pre-activada en pase infactible -> INTERRUPTED inmediato sin pase parcial
        blocked = subjs[0]
        wins = [
            ForbiddenTimeWindow(
                hora_inicio_min=g.sesiones[0].hora_inicio_min,
                hora_fin_min=g.sesiones[0].hora_fin_min,
                dia_semana=g.sesiones[0].dia_semana,
            )
            for g in by_subj[blocked]
            if g.sesiones
        ]
        cancel_ev = threading.Event()
        cancel_ev.set()
        res_cancel = container.generate_schedules_uc.execute(
            GenerateSchedulesCommand(
                preferences=SchedulePreferences(
                    periodo_id=p271,
                    asignaturas_codigos=subjs,
                    forbidden_windows=wins,
                    max_alternatives=3,
                    time_limit_seconds=3.0,
                ),
                cancel_event=cancel_ev,
            )
        )
        assert res_cancel.outcome.termination_status == SolverTerminationStatus.INTERRUPTED
        assert res_cancel.alternativas == []

        # 2. Si el re-ordenamiento Top-K promueve al puesto #1 una alternativa con TIME_LIMIT
        #    (is_proven_optimal=False), result.outcome DEBE coincidir con alternatives[0].outcome
        solver = HiGHSScheduleSolver()
        g_list = by_subj[subjs[0]][:2]
        opt_out = ScheduleSolveOutcome(
            termination_status=SolverTerminationStatus.OPTIMAL,
            has_incumbent_solution=True,
            feasibility_status=FeasibilityStatus.FEASIBLE_COMPLETE,
            is_proven_optimal=True,
            mip_relative_gap=0.0,
            solve_time_ms=10.0,
            ui_status_label="Óptimo probado",
            ui_detail_message="OK",
        )
        tl_out = ScheduleSolveOutcome(
            termination_status=SolverTerminationStatus.TIME_LIMIT,
            has_incumbent_solution=True,
            feasibility_status=FeasibilityStatus.FEASIBLE_COMPLETE,
            is_proven_optimal=False,
            mip_relative_gap=0.04,
            solve_time_ms=50.0,
            ui_status_label="Válida (optimalidad no demostrada)",
            ui_detail_message="Límite de tiempo",
        )
        calls = [(opt_out, [g_list[0]]), (tl_out, [g_list[1]])]
        scores = [
            (70.0, ["Baja"], "Alt A", {"dias_asistencia": 2}),
            (98.0, ["Alta"], "Alt B", {"dias_asistencia": 1}),
        ]

        with (
            patch.object(solver, "_solve_milp_once", side_effect=calls),
            patch(
                "nexora.infrastructure.optimization.highs_schedule_solver._evaluate_alternative_metrics_and_sacrifices",
                side_effect=scores,
            ),
        ):
            res_sorted = solver.solve(
                g_list,
                SchedulePreferences(
                    periodo_id=p271,
                    asignaturas_codigos=[subjs[0]],
                    max_alternatives=2,
                    time_limit_seconds=2.0,
                ),
            )
        assert len(res_sorted.alternativas) == 2
        assert res_sorted.alternativas[0].puntaje_compatibilidad == 98.0
        assert res_sorted.outcome == res_sorted.alternativas[0].outcome
        assert res_sorted.outcome.termination_status == SolverTerminationStatus.TIME_LIMIT
        assert res_sorted.outcome.is_proven_optimal is False

        # 3. Cancelacion cooperativa real en vuelo (cbMipInterrupt) con temporizador sobre 10 materias densas
        dense = [c for c, _ in sorted(by_subj.items(), key=lambda kv: (-len(kv[1]), kv[0]))][:10]
        live_cancel = threading.Event()
        timer = threading.Timer(0.02, live_cancel.set)
        timer.start()
        try:
            res_live = container.generate_schedules_uc.execute(
                GenerateSchedulesCommand(
                    preferences=SchedulePreferences(
                        periodo_id=p271,
                        asignaturas_codigos=dense,
                        max_alternatives=5,
                        time_limit_seconds=5.0,
                    ),
                    cancel_event=live_cancel,
                )
            )
        finally:
            timer.cancel()
        assert res_live.outcome.termination_status in {
            SolverTerminationStatus.INTERRUPTED,
            SolverTerminationStatus.OPTIMAL,
            SolverTerminationStatus.TIME_LIMIT,
        }
        for alt in res_live.alternativas:
            assert validate_schedule_groups(alt.grupos) == []
    finally:
        container.shutdown()
