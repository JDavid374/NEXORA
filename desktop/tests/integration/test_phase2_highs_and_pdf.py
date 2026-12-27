"""Pruebas de integracion y benchmarks Fase 2 sobre PDFs reales (2026-2 y 2027-1), HiGHS MILP y ReportLab."""

from __future__ import annotations

from pathlib import Path

import pdfplumber
import pypdfium2
import pytest

from nexora.application.dto.planner_dto import ImportOfferCommand, RunHistoricalMatchCommand
from nexora.application.dto.schedule_dto import (
    CommitScheduleEditCommand,
    ExportSchedulePdfCommand,
    GenerateSchedulesCommand,
    PreviewScheduleEditCommand,
    SaveAlternativeAsScheduleCommand,
)
from nexora.bootstrap import build_app_container
from nexora.domain.entities.schedule import (
    ForbiddenTimeWindow,
    GroupOverride,
    SchedulePreferences,
)
from nexora.domain.enums.domain_enums import (
    FeasibilityStatus,
    GroupCategory,
    ScheduleStatus,
    SolverTerminationStatus,
)
from nexora.domain.exceptions.errors import DomainValidationError
from nexora.domain.rules.overlap_rules import validate_schedule_groups
from nexora.infrastructure.persistence.repositories.schedule_repo import ScheduleRepository

FIXTURES_DIR = Path(__file__).resolve().parents[1] / "fixtures" / "pdfs"


def _seed_2026_2_and_2027_1(tmp_path: Path):
    """Carga los PDFs reales 2026-2 (historico) y 2027-1 (objetivo) + comparacion historica."""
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
    res_271 = container.import_offer_uc.execute(
        ImportOfferCommand(
            FIXTURES_DIR / "Consultar-Horario_2027-1.pdf",
            es_objetivo=True,
            es_historico=False,
        )
    )
    container.historical_match_uc.execute(
        RunHistoricalMatchCommand(target_periodo_id=res_271.periodo_id)
    )
    return container, res_271.periodo_id


def test_highs_top_k_real_2027_1_with_upc08_upc09_and_hard_no_6am(tmp_path: Path) -> None:
    """Valida generacion Top-K en 2027-1: 0 cruces, sin 6am duro, sin regionales/admin y UPC08+UPC09."""
    container, periodo_271_id = _seed_2026_2_and_2027_1(tmp_path)
    try:
        with container.create_uow() as uow:
            repo = ScheduleRepository(uow.session)
            all_groups = repo.load_candidate_groups(periodo_271_id)
            avail_codes = sorted({g.asignatura_codigo for g in all_groups})

        # Seleccionar UPC08 + UPC09 + 3 asignaturas adicionales con multiples grupos en 2027-1
        assert "UPC08" in avail_codes and "UPC09" in avail_codes
        others = [c for c in avail_codes if c not in {"UPC08", "UPC09"}][:3]
        selected_subjects = ["UPC08", "UPC09", *others]

        prefs = SchedulePreferences(
            periodo_id=periodo_271_id,
            asignaturas_codigos=selected_subjects,
            exclude_regional=True,
            exclude_admin=True,
            excluded_days=[7],
            forbidden_windows=[
                ForbiddenTimeWindow(hora_inicio_min=360, hora_fin_min=480, etiqueta="Nunca 6am")
            ],
            soft_start_min=600,  # Prefiere desde 10:00 (08:00 permitido con penalizacion, 06:00 prohibido!)
            soft_end_min=1200,
            campus_transition_buffer_minutes=30,
            max_alternatives=5,
            time_limit_seconds=5.0,
        )

        result = container.generate_schedules_uc.execute(
            GenerateSchedulesCommand(preferences=prefs)
        )
        assert result.outcome.termination_status == SolverTerminationStatus.OPTIMAL
        assert result.outcome.is_proven_optimal is True
        assert result.outcome.feasibility_status == FeasibilityStatus.FEASIBLE_COMPLETE
        assert len(result.alternativas) >= 2

        seen_signatures: set[tuple[int, ...]] = set()
        for alt in result.alternativas:
            assert alt.es_parcial is False
            assert len(alt.grupos) == len(selected_subjects)
            sig = tuple(sorted(g.grupo_id for g in alt.grupos))
            assert sig not in seen_signatures, "Los cortes no-good deben generar combinaciones distintas"
            seen_signatures.add(sig)

            # Verificar 0 superposiciones, 0 grupos regionales/admin y 0 sesiones a las 6am
            assert validate_schedule_groups(alt.grupos, campus_buffer_min=30) == []
            for g in alt.grupos:
                assert g.categoria_grupo not in (GroupCategory.REGIONAL, GroupCategory.ADMINISTRATIVO)
                for s in g.sesiones:
                    assert not (s.hora_inicio_min < 480 and s.hora_fin_min > 360)
    finally:
        container.shutdown()


def test_highs_infeasible_diagnostics_and_partial_solution_never_marked_optimal(
    tmp_path: Path,
) -> None:
    """Ante INFEASIBLE, explica restricciones conflictivas y marca soluciones parciales es_parcial=True."""
    container, periodo_271_id = _seed_2026_2_and_2027_1(tmp_path)
    try:
        with container.create_uow() as uow:
            repo = ScheduleRepository(uow.session)
            all_groups = repo.load_candidate_groups(periodo_271_id)

        # Encontrar una asignatura cuyos grupos existan y forzar infactibilidad excluyendo sus dias
        # mientras otra asignatura si tiene oferta en los dias restantes
        by_subj: dict[str, list] = {}
        for g in all_groups:
            if g.categoria_grupo not in (GroupCategory.REGIONAL, GroupCategory.ADMINISTRATIVO):
                by_subj.setdefault(g.asignatura_codigo, []).append(g)

        # Elegir una asignatura de 1 solo grupo o pocos dias y prohibir su horario exacto
        target_subjs = sorted(by_subj.keys())[:3]
        blocked_subj = target_subjs[0]
        blocked_windows: list[ForbiddenTimeWindow] = []
        for g in by_subj[blocked_subj]:
            if g.sesiones:
                s0 = g.sesiones[0]
                blocked_windows.append(
                    ForbiddenTimeWindow(
                        hora_inicio_min=s0.hora_inicio_min,
                        hora_fin_min=s0.hora_fin_min,
                        dia_semana=s0.dia_semana,
                        etiqueta=f"Bloqueo {blocked_subj}",
                    )
                )

        prefs = SchedulePreferences(
            periodo_id=periodo_271_id,
            asignaturas_codigos=target_subjs,
            forbidden_windows=blocked_windows,
            max_alternatives=3,
            time_limit_seconds=3.0,
        )
        result = container.generate_schedules_uc.execute(
            GenerateSchedulesCommand(preferences=prefs)
        )

        assert result.outcome.termination_status == SolverTerminationStatus.INFEASIBLE
        assert result.outcome.is_proven_optimal is False
        assert len(result.diagnostico_conflictos) >= 1
        assert any(blocked_subj in d for d in result.diagnostico_conflictos)

        assert result.alternativas, "Debe producir al menos una alternativa parcial"
        for alt in result.alternativas:
            assert alt.es_parcial is True
            assert alt.outcome.feasibility_status == FeasibilityStatus.FEASIBLE_PARTIAL
            assert alt.outcome.is_proven_optimal is False
            assert blocked_subj in alt.asignaturas_no_ubicadas
            assert validate_schedule_groups(alt.grupos) == []
    finally:
        container.shutdown()


def test_plan_b_adaptativo_preserves_locked_groups_and_excludes_full_group(
    tmp_path: Path,
) -> None:
    """Al fijar grupos ya matriculados y excluir uno sin cupo, recalcula Plan B compatible sin cruces."""
    container, periodo_271_id = _seed_2026_2_and_2027_1(tmp_path)
    try:
        with container.create_uow() as uow:
            repo = ScheduleRepository(uow.session)
            all_groups = repo.load_candidate_groups(periodo_271_id)

        # Buscar 4 asignaturas con >= 3 grupos elegibles cada una para garantizar Plan B real
        eligible_counts: dict[str, int] = {}
        for g in all_groups:
            if g.categoria_grupo not in (GroupCategory.REGIONAL, GroupCategory.ADMINISTRATIVO):
                eligible_counts[g.asignatura_codigo] = eligible_counts.get(g.asignatura_codigo, 0) + 1
        multi_subjs = [c for c, cnt in sorted(eligible_counts.items()) if cnt >= 3][:4]
        assert len(multi_subjs) == 4

        plan_a = container.generate_schedules_uc.execute(
            GenerateSchedulesCommand(
                preferences=SchedulePreferences(
                    periodo_id=periodo_271_id,
                    asignaturas_codigos=multi_subjs,
                    max_alternatives=3,
                )
            )
        )
        assert plan_a.alternativas and not plan_a.alternativas[0].es_parcial
        base_groups = plan_a.alternativas[0].grupos

        locked_ids = [g.grupo_id for g in base_groups[:3]]
        full_group_id = base_groups[3].grupo_id

        plan_b = container.generate_schedules_uc.execute(
            GenerateSchedulesCommand(
                preferences=SchedulePreferences(
                    periodo_id=periodo_271_id,
                    asignaturas_codigos=multi_subjs,
                    locked_group_ids=locked_ids,
                    excluded_group_ids=[full_group_id],
                    max_alternatives=3,
                )
            )
        )
        assert plan_b.alternativas and not plan_b.alternativas[0].es_parcial
        for alt in plan_b.alternativas:
            chosen_ids = {g.grupo_id for g in alt.grupos}
            assert set(locked_ids).issubset(chosen_ids), "Los grupos ya matriculados deben permanecer fijados"
            assert full_group_id not in chosen_ids, "El grupo sin cupo no puede reaparecer"
            assert validate_schedule_groups(alt.grupos) == []
    finally:
        container.shutdown()


def test_versioned_manual_editing_live_conflicts_status_and_reportlab_pdf(
    tmp_path: Path,
) -> None:
    """Valida guardado v1, conflictos en vivo, v2 inmutable, Planificado vs Matriculado y PDF Matriz."""
    container, periodo_271_id = _seed_2026_2_and_2027_1(tmp_path)
    try:
        with container.create_uow() as uow:
            repo = ScheduleRepository(uow.session)
            all_groups = repo.load_candidate_groups(periodo_271_id)

        eligible_by_subj: dict[str, list] = {}
        for g in all_groups:
            if g.categoria_grupo not in (GroupCategory.REGIONAL, GroupCategory.ADMINISTRATIVO):
                eligible_by_subj.setdefault(g.asignatura_codigo, []).append(g)

        subjs = [c for c, gl in sorted(eligible_by_subj.items()) if len(gl) >= 3][:4]
        gen = container.generate_schedules_uc.execute(
            GenerateSchedulesCommand(
                preferences=SchedulePreferences(
                    periodo_id=periodo_271_id,
                    asignaturas_codigos=subjs,
                    excluded_days=[6, 7],  # Sin sabados para probar omision de columna SABADO en PDF
                    max_alternatives=2,
                )
            )
        )
        assert gen.alternativas and not gen.alternativas[0].es_parcial
        alt0 = gen.alternativas[0]

        # 1. Guardar Horario A (v1, Planificado) y Horario B (v1, Matriculado)
        saved_a = container.save_schedule_uc.execute(
            SaveAlternativeAsScheduleCommand(
                periodo_id=periodo_271_id,
                nombre="Plan A 2027-1",
                alternative=alt0,
                tipo_estado=ScheduleStatus.MATRICULADO,
            )
        )
        assert saved_a.horario.id is not None
        assert saved_a.version.numero_version == 1
        assert saved_a.horario.tipo_estado == ScheduleStatus.MATRICULADO

        saved_b = container.save_schedule_uc.execute(
            SaveAlternativeAsScheduleCommand(
                periodo_id=periodo_271_id,
                nombre="Plan B 2027-1",
                alternative=gen.alternativas[-1],
                tipo_estado=ScheduleStatus.MATRICULADO,
            )
        )
        assert saved_b.horario.id is not None

        # Verificar unicidad de Matriculado por periodo: Horario A pasa automaticamente a PLANIFICADO
        with container.create_uow() as uow:
            repo = ScheduleRepository(uow.session)
            reloaded_a = repo.get_schedule(saved_a.horario.id)
            reloaded_b = repo.get_schedule(saved_b.horario.id)
            assert reloaded_a is not None and reloaded_a.tipo_estado == ScheduleStatus.PLANIFICADO
            assert reloaded_b is not None and reloaded_b.tipo_estado == ScheduleStatus.MATRICULADO

        # 2. Probar deteccion de conflictos en vivo en editor manual
        # Buscar un grupo que choque con el primer grupo de alt0
        g0 = alt0.grupos[0]
        clashing_group = None
        for g in all_groups:
            if g.asignatura_codigo != g0.asignatura_codigo and validate_schedule_groups([g0, g]):
                clashing_group = g
                break
        if clashing_group is not None:
            preview = container.edit_schedule_uc.preview_edit(
                PreviewScheduleEditCommand(
                    periodo_id=periodo_271_id,
                    group_ids=[g0.grupo_id, clashing_group.grupo_id],
                )
            )
            assert preview.is_valid is False
            assert len(preview.conflicts) >= 1
            with pytest.raises(DomainValidationError):
                container.edit_schedule_uc.commit_edit(
                    CommitScheduleEditCommand(
                        horario_id=saved_a.horario.id,
                        group_ids=[g0.grupo_id, clashing_group.grupo_id],
                        allow_conflicts=False,
                    )
                )

        # 3. Guardar edicion manual valida con override de docente/aula -> crea v2 preservando v1
        edited = container.edit_schedule_uc.commit_edit(
            CommitScheduleEditCommand(
                horario_id=saved_a.horario.id,
                group_ids=[g.grupo_id for g in alt0.grupos],
                overrides={
                    g0.grupo_id: GroupOverride(
                        grupo_id=g0.grupo_id,
                        docente_override="DOCENTE MANUAL PRUEBA",
                        ubicacion_override="LAB-301",
                        es_fijado_matriculado=True,
                    )
                },
                motivo_nota="Ajuste manual de aula y docente",
            )
        )
        assert edited.version.numero_version == 2
        with container.create_uow() as uow:
            versions = ScheduleRepository(uow.session).list_versions(saved_a.horario.id)
            assert [v.numero_version for v in versions] == [2, 1]

        # 4. Exportar v2 a PDF Matriz Horas x Dias y verificar con pdfplumber + pypdfium2
        pdf_out = tmp_path / "exports" / "horario_2027_1_v2.pdf"
        exported = container.export_schedule_pdf_uc.execute(
            ExportSchedulePdfCommand(
                horario_id=saved_a.horario.id,
                version_id=edited.version.id,
                output_path=pdf_out,
                page_format="LETTER",
            )
        )
        assert exported.exists() and exported.stat().st_size > 2000

        with pdfplumber.open(exported) as pdf:
            assert len(pdf.pages) >= 1
            p0 = pdf.pages[0]
            assert p0.width > p0.height, "El PDF de horario debe ser horizontal (Landscape)"
            full_text = "\n".join((p.extract_text() or "") for p in pdf.pages)
            assert "Plan A 2027-1" in full_text
            assert "DOCENTE MANUAL PRUEBA" in full_text
            assert "Página 1 de" in full_text
            # Sin sabados en el horario -> columna SABADO omitida automaticamente
            assert "SÁBADO" not in full_text
            for g in alt0.grupos:
                assert g.asignatura_codigo in full_text

        # Renderizado visual con pypdfium2 para garantizar integridad tipografica y vectorial
        pdf_doc = pypdfium2.PdfDocument(str(exported))
        try:
            bmp = pdf_doc[0].render(scale=1.5)
            img = bmp.to_pil()
            assert img.width > img.height and img.width > 500
        finally:
            pdf_doc.close()
    finally:
        container.shutdown()


def test_highs_benchmarks_representative_scenarios_4_to_10_subjects(tmp_path: Path) -> None:
    """Ejecuta benchmarks reales de HiGHS MILP sobre 4, 6, 8 y 10 asignaturas de 2027-1."""
    container, periodo_271_id = _seed_2026_2_and_2027_1(tmp_path)
    try:
        with container.create_uow() as uow:
            all_groups = ScheduleRepository(uow.session).load_candidate_groups(periodo_271_id)

        eligible_by_subj: dict[str, int] = {}
        for g in all_groups:
            if g.categoria_grupo not in (GroupCategory.REGIONAL, GroupCategory.ADMINISTRATIVO):
                eligible_by_subj[g.asignatura_codigo] = eligible_by_subj.get(g.asignatura_codigo, 0) + 1

        # Ordenar por densidad de grupos descendente para estresar el solver realisticamente
        dense_subjects = [
            c for c, _ in sorted(eligible_by_subj.items(), key=lambda kv: (-kv[1], kv[0]))
        ]

        benchmark_results: list[tuple[int, str, float, int]] = []
        for n_subjs in (4, 6, 8, 10):
            chosen = dense_subjects[:n_subjs]
            res = container.generate_schedules_uc.execute(
                GenerateSchedulesCommand(
                    preferences=SchedulePreferences(
                        periodo_id=periodo_271_id,
                        asignaturas_codigos=chosen,
                        max_alternatives=3,
                        time_limit_seconds=5.0,
                    )
                )
            )
            benchmark_results.append(
                (n_subjs, res.outcome.termination_status.value, res.total_solve_time_ms, len(res.alternativas))
            )
            assert res.total_solve_time_ms < 12000.0
            for alt in res.alternativas:
                assert validate_schedule_groups(alt.grupos) == []

        # Verificar que escenarios representativos de 4 y 6 materias encuentran solucion completa rapida
        assert benchmark_results[0][3] >= 1
        assert benchmark_results[1][3] >= 1
    finally:
        container.shutdown()


def test_upc08_upc09_exclusive_day_and_explicit_discipline_selection(tmp_path: Path) -> None:
    """Valida dia exclusivo SOLO para Actividad Cultural (UPC09) y filtrado estricto por disciplina."""
    from nexora.domain.rules.upc_grouping_rules import (
        UPC_DISCIPLINE_CODES,
        group_matches_selected_disciplines,
    )

    container, periodo_271_id = _seed_2026_2_and_2027_1(tmp_path)
    try:
        with container.create_uow() as uow:
            all_groups = ScheduleRepository(uow.session).load_candidate_groups(periodo_271_id)

        other_subjs = sorted(
            {
                g.asignatura_codigo
                for g in all_groups
                if g.asignatura_codigo not in UPC_DISCIPLINE_CODES
                and g.categoria_grupo not in (GroupCategory.REGIONAL, GroupCategory.ADMINISTRATIVO)
            }
        )[:2]

        # 1. Dia exclusivo aplica SOLO a UPC09 (Cultural - Bellas Artes); UPC08 (Deportiva) y academicas quedan fuera del dia de UPC09
        prefs = SchedulePreferences(
            periodo_id=periodo_271_id,
            asignaturas_codigos=["UPC08", "UPC09", *other_subjs],
            upc09_exclusive_day=True,
            selected_disciplines={
                "UPC08": ["MICROFUTBOL"],
                "UPC09": ["DIBUJO"],
            },
            max_alternatives=3,
            time_limit_seconds=5.0,
        )
        res = container.generate_schedules_uc.execute(GenerateSchedulesCommand(preferences=prefs))
        assert res.alternativas and not res.alternativas[0].es_parcial

        for alt in res.alternativas:
            cultural_days: set[int] = set()
            other_days: set[int] = set()
            for g in alt.grupos:
                if g.asignatura_codigo == "UPC08":
                    assert group_matches_selected_disciplines(g, ["MICROFUTBOL"])
                    other_days.update(g.days)
                elif g.asignatura_codigo == "UPC09":
                    assert group_matches_selected_disciplines(g, ["DIBUJO"])
                    cultural_days.update(g.days)
                else:
                    other_days.update(g.days)
            assert cultural_days, "UPC09 debe tener sesiones"
            assert cultural_days.isdisjoint(other_days), (
                f"Dia exclusivo de Cultural violado: UPC09={cultural_days} se mezclo con otras={other_days}"
            )
            assert alt.metricas.get("upc_dia_exclusivo") is True

        # 2. En PlannerBuilderViewModel, seleccionar UPC08 sin disciplina NO debe escoger una por el usuario
        #    ni mostrar docentes de otras disciplinas; al elegir disciplina, solo muestra sus docentes
        vm = container.planner_builder_vm
        vm.setActivePeriod(periodo_271_id)
        vm.toggleNoLunch()
        assert vm.noLunchActive is True
        vm.toggleNoLunch()
        assert vm.noLunchActive is False

        vm.toggleSubject("UPC09")
        cards = vm.selectedSubjectCards
        assert len(cards) == 1
        assert cards[0]["has_disciplines"] is True
        assert cards[0]["needs_discipline_selection"] is True
        assert cards[0]["teachers"] == []
        vm.generateSchedules()
        assert vm.hasResult is False  # Bloqueado hasta que el usuario elija su disciplina

        # Al elegir DIBUJO en UPC09, aparecen solo los docentes de DIBUJO
        vm.toggleDiscipline("UPC09", "DIBUJO")
        cards_after = vm.selectedSubjectCards
        assert cards_after[0]["needs_discipline_selection"] is False
        dibujo_teachers = cards_after[0]["teachers"]
        assert len(dibujo_teachers) >= 1
        vm.setTeacherPreference(
            "UPC09",
            dibujo_teachers[0]["identificacion"],
            dibujo_teachers[0]["nombre"],
            "preferido",
        )
        assert vm.selectedSubjectCards[0]["preferred_level"] == "preferido"

        # Al desmarcar DIBUJO, la preferencia de docente se limpia automaticamente
        vm.toggleDiscipline("UPC09", "DIBUJO")
        assert vm.selectedSubjectCards[0]["preferred_level"] == "indiferente"
        assert vm.selectedSubjectCards[0]["teachers"] == []
    finally:
        container.shutdown()
