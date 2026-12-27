"""Pruebas de regresion Bloque A (Auditoria 2): HALLAZGO-01, HALLAZGO-03 y HALLAZGO-04."""

from __future__ import annotations

import copy
from pathlib import Path

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from nexora.application.dto.planner_dto import ImportOfferCommand
from nexora.application.dto.schedule_dto import (
    CommitScheduleEditCommand,
    GenerateSchedulesCommand,
    PreviewScheduleEditCommand,
    SaveAlternativeAsScheduleCommand,
)
from nexora.bootstrap import build_app_container
from nexora.domain.entities.schedule import (
    ForbiddenTimeWindow,
    ScheduleAlternative,
    SchedulePreferences,
    ScheduleSolveOutcome,
)
from nexora.domain.enums.domain_enums import (
    FeasibilityStatus,
    GroupCategory,
    ScheduleStatus,
    SolverTerminationStatus,
)
from nexora.domain.exceptions.errors import DomainValidationError, PersistenceError
from nexora.domain.rules.overlap_rules import validate_schedule_groups
from nexora.infrastructure.pdf.academusoft_parser import AcademusoftParser
from nexora.infrastructure.persistence.repositories.academic_repo import AcademicRepository
from nexora.infrastructure.persistence.repositories.schedule_repo import ScheduleRepository

FIXTURES_DIR = Path(__file__).resolve().parents[1] / "fixtures" / "pdfs"


def _seed_two_periods(tmp_path: Path):
    container = build_app_container(
        config_dir_override=tmp_path / "cfg",
        data_dir_override=tmp_path / "data",
    )
    r262 = container.import_offer_uc.execute(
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
    return container, r262.periodo_id, r271.periodo_id


def test_hallazgo_01_preview_commit_and_suggestions_enforce_hard_constraints(
    tmp_path: Path,
) -> None:
    """HALLAZGO-01: preview_edit, commit_edit, sugerencias y MyScheduleViewModel validan igual."""
    container, _p262, p271 = _seed_two_periods(tmp_path)
    try:
        with container.create_uow() as uow:
            cands = ScheduleRepository(uow.session).load_candidate_groups(p271)

        sat_group = next(
            g
            for g in cands
            if 6 in g.days
            and g.categoria_grupo not in (GroupCategory.REGIONAL, GroupCategory.ADMINISTRATIVO)
        )
        weekday_group = next(
            g
            for g in cands
            if g.asignatura_codigo != sat_group.asignatura_codigo
            and 6 not in g.days
            and g.sesiones
            and g.categoria_grupo not in (GroupCategory.REGIONAL, GroupCategory.ADMINISTRATIVO)
        )

        # Guardar v1 valida solo con weekday_group y snapshot allow_saturdays=False
        base_alt = ScheduleAlternative(
            rank=1,
            grupos=[weekday_group],
            outcome=ScheduleSolveOutcome(
                termination_status=SolverTerminationStatus.OPTIMAL,
                has_incumbent_solution=True,
                feasibility_status=FeasibilityStatus.FEASIBLE_COMPLETE,
                is_proven_optimal=True,
                mip_relative_gap=0.0,
                solve_time_ms=1.0,
                ui_status_label="Óptimo probado",
                ui_detail_message="OK",
            ),
            puntaje_compatibilidad=100.0,
            es_parcial=False,
        )
        saved = container.save_schedule_uc.execute(
            SaveAlternativeAsScheduleCommand(
                periodo_id=p271,
                nombre="Sin Sabados",
                alternative=base_alt,
                preferences_snapshot={
                    "allow_saturdays": False,
                    "excluded_days": [6, 7],
                },
                tipo_estado=ScheduleStatus.PLANIFICADO,
            )
        )
        assert saved.horario.id is not None

        # 1. preview_edit con excluded_days=[6] rechaza sat_group y sus sugerencias NO incluyen sabados
        preview = container.edit_schedule_uc.preview_edit(
            PreviewScheduleEditCommand(
                periodo_id=p271,
                group_ids=[weekday_group.grupo_id, sat_group.grupo_id],
                excluded_days=[6, 7],
            )
        )
        assert preview.is_valid is False
        assert any(c.tipo == "DIA_EXCLUIDO" for c in preview.conflicts)
        for suggs in preview.suggested_replacements.values():
            for cand in suggs:
                assert 6 not in cand.days, "Las sugerencias no pueden proponer grupos en dias excluidos"

        # 2. commit_edit con excluded_days=[6, 7] debe rechazar la persistencia
        with pytest.raises(DomainValidationError) as exc_info:
            container.edit_schedule_uc.commit_edit(
                CommitScheduleEditCommand(
                    horario_id=saved.horario.id,
                    group_ids=[weekday_group.grupo_id, sat_group.grupo_id],
                    excluded_days=[6, 7],
                    allow_conflicts=False,
                )
            )
        assert exc_info.value.code == "SCHEDULE_CONFLICT"

        # 3. forbidden_windows y hard_start_min tambien se validan en commit_edit
        s0 = sat_group.sesiones[0]
        win = ForbiddenTimeWindow(
            hora_inicio_min=s0.hora_inicio_min,
            hora_fin_min=s0.hora_fin_min,
            dia_semana=s0.dia_semana,
            etiqueta="Bloqueo de prueba",
        )
        with pytest.raises(DomainValidationError):
            container.edit_schedule_uc.commit_edit(
                CommitScheduleEditCommand(
                    horario_id=saved.horario.id,
                    group_ids=[weekday_group.grupo_id, sat_group.grupo_id],
                    forbidden_windows=[win],
                    allow_conflicts=False,
                )
            )

        # 4. MyScheduleViewModel hereda excluded_days=[6, 7] tanto en live preview como en commit
        vm = container.my_schedule_vm
        vm.refreshAll()
        vm.selectSchedule(saved.horario.id)
        vm._draft_group_ids.append(sat_group.grupo_id)
        vm._run_live_preview()
        assert len(vm.liveConflicts) >= 1
        assert any(c["tipo"] == "DIA_EXCLUIDO" for c in vm.liveConflicts)

        vm.commitDraftEdit("Intento invalido con sabado")
        with container.create_uow() as uow:
            versions = ScheduleRepository(uow.session).list_versions(saved.horario.id)
            assert [v.numero_version for v in versions] == [1]
    finally:
        container.shutdown()


def test_hallazgo_03_persistence_layer_and_sqlite_ddl_enforce_integrity(tmp_path: Path) -> None:
    """HALLAZGO-03: aplicacion, repositorio y SQLite DDL impiden datos corruptos."""
    container, p262, p271 = _seed_two_periods(tmp_path)
    try:
        with container.create_uow() as uow:
            srepo = ScheduleRepository(uow.session)
            cands_271 = srepo.load_candidate_groups(p271)
            cands_262 = srepo.load_candidate_groups(p262)

        # Localizar par solapado, par misma asignatura y grupo de otro periodo
        ov_pair = next(
            (g1, g2)
            for i, g1 in enumerate(cands_271)
            for g2 in cands_271[i + 1 :]
            if g1.asignatura_codigo != g2.asignatura_codigo
            and validate_schedule_groups([g1, g2], campus_buffer_min=0)
        )
        same_subj = [g for g in cands_271 if g.asignatura_codigo == "FS202"][:2]
        assert len(same_subj) == 2
        other_period_grp = cands_262[0]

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

        # 1. SaveScheduleVersionUseCase rechaza solapamientos, asignatura duplicada, cruce de periodo y parcial+optima
        with pytest.raises(DomainValidationError) as e_ov:
            container.save_schedule_uc.execute(
                SaveAlternativeAsScheduleCommand(
                    periodo_id=p271,
                    nombre="Solapado",
                    alternative=ScheduleAlternative(
                        rank=1,
                        grupos=[ov_pair[0], ov_pair[1]],
                        outcome=ok_outcome,
                        puntaje_compatibilidad=50.0,
                        es_parcial=False,
                    ),
                )
            )
        assert e_ov.value.code == "SCHEDULE_CONFLICT"

        with pytest.raises(DomainValidationError) as e_dup:
            container.save_schedule_uc.execute(
                SaveAlternativeAsScheduleCommand(
                    periodo_id=p271,
                    nombre="Duplicada",
                    alternative=ScheduleAlternative(
                        rank=1,
                        grupos=same_subj,
                        outcome=ok_outcome,
                        puntaje_compatibilidad=50.0,
                        es_parcial=False,
                    ),
                )
            )
        assert e_dup.value.code == "DUPLICATE_SUBJECT_IN_VERSION"

        with pytest.raises(DomainValidationError) as e_cross:
            container.save_schedule_uc.execute(
                SaveAlternativeAsScheduleCommand(
                    periodo_id=p271,
                    nombre="Otro periodo",
                    alternative=ScheduleAlternative(
                        rank=1,
                        grupos=[same_subj[0], other_period_grp],
                        outcome=ok_outcome,
                        puntaje_compatibilidad=50.0,
                        es_parcial=False,
                    ),
                )
            )
        assert e_cross.value.code == "CROSS_PERIOD_GROUP"

        with pytest.raises(DomainValidationError) as e_par_opt:
            container.save_schedule_uc.execute(
                SaveAlternativeAsScheduleCommand(
                    periodo_id=p271,
                    nombre="Parcial Optima Ilegal",
                    alternative=ScheduleAlternative(
                        rank=1,
                        grupos=[same_subj[0]],
                        outcome=ok_outcome,
                        puntaje_compatibilidad=50.0,
                        es_parcial=True,
                    ),
                )
            )
        assert e_par_opt.value.code == "INVALID_OPTIMAL_PARTIAL_STATE"

        # 2. Guardar horario valido MATRICULADO y permitir parcial valido (is_proven_optimal=False) + allow_conflicts=True
        saved = container.save_schedule_uc.execute(
            SaveAlternativeAsScheduleCommand(
                periodo_id=p271,
                nombre="Horario Valido",
                alternative=ScheduleAlternative(
                    rank=1,
                    grupos=[same_subj[0]],
                    outcome=ok_outcome,
                    puntaje_compatibilidad=95.0,
                    es_parcial=False,
                ),
                tipo_estado=ScheduleStatus.MATRICULADO,
            )
        )
        assert saved.horario.id is not None

        # commit_edit con allow_conflicts=True sigue permitido explicitamente (marca es_parcial=True)
        explicit_conflict = container.edit_schedule_uc.commit_edit(
            CommitScheduleEditCommand(
                horario_id=saved.horario.id,
                group_ids=[ov_pair[0].grupo_id, ov_pair[1].grupo_id],
                allow_conflicts=True,
            )
        )
        assert explicit_conflict.version.numero_version == 2
        assert explicit_conflict.version.es_parcial is True
        assert explicit_conflict.version.is_proven_optimal is False

        # Pero asignatura duplicada y otro periodo siguen bloqueados incluso con allow_conflicts=True
        with pytest.raises(DomainValidationError):
            container.edit_schedule_uc.commit_edit(
                CommitScheduleEditCommand(
                    horario_id=saved.horario.id,
                    group_ids=[same_subj[0].grupo_id, same_subj[1].grupo_id],
                    allow_conflicts=True,
                )
            )
        with pytest.raises(DomainValidationError):
            container.edit_schedule_uc.commit_edit(
                CommitScheduleEditCommand(
                    horario_id=saved.horario.id,
                    group_ids=[other_period_grp.grupo_id],
                    allow_conflicts=True,
                )
            )
        with pytest.raises(PersistenceError):
            container.edit_schedule_uc.commit_edit(
                CommitScheduleEditCommand(
                    horario_id=saved.horario.id,
                    group_ids=[9999999],
                )
            )

        # 3. Restricciones a nivel SQLite DDL (CHECK, indice unico parcial MATRICULADO, FK version_activa_id)
        with container.engine.begin() as conn:
            # 3a. CHECK tipo_estado invalido
            with pytest.raises(IntegrityError), conn.begin_nested():
                conn.execute(
                    text(
                        "INSERT INTO horarios (usuario_id, periodo_id, nombre, tipo_estado, creado_en, actualizado_en) "
                        "VALUES (1, :pid, 'Bad', 'invalido', CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
                    ),
                    {"pid": p271},
                )
            # 3b. Indice unico parcial: prohibe segundo MATRICULADO simultaneo en el mismo periodo
            with pytest.raises(IntegrityError), conn.begin_nested():
                conn.execute(
                    text(
                        "INSERT INTO horarios (usuario_id, periodo_id, nombre, tipo_estado, creado_en, actualizado_en) "
                        "VALUES (1, :pid, 'DupMat', 'matriculado', CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
                    ),
                    {"pid": p271},
                )
            # 3c. FK version_activa_id -> impide apuntar a version inexistente
            with pytest.raises(IntegrityError), conn.begin_nested():
                conn.execute(
                    text("UPDATE horarios SET version_activa_id = 999999 WHERE id = :hid"),
                    {"hid": saved.horario.id},
                )
            # 3d. CHECK parcial + optima prohibido en versiones_horario
            with pytest.raises(IntegrityError), conn.begin_nested():
                conn.execute(
                    text(
                        "INSERT INTO versiones_horario "
                        "(horario_id, numero_version, termination_status, feasibility_status, "
                        "is_proven_optimal, puntaje_optimizacion, explicacion_sacrificios_json, "
                        "preferencias_usadas_json, es_parcial, creado_en) "
                        "VALUES (:hid, 99, 'OPTIMAL', 'FEASIBLE_PARTIAL', 1, 50.0, '[]', '{}', 1, CURRENT_TIMESTAMP)"
                    ),
                    {"hid": saved.horario.id},
                )

        # 4. Promover un segundo horario a MATRICULADO via repositorio funciona degradando el anterior
        saved_2 = container.save_schedule_uc.execute(
            SaveAlternativeAsScheduleCommand(
                periodo_id=p271,
                nombre="Nuevo Matriculado",
                alternative=ScheduleAlternative(
                    rank=1,
                    grupos=[same_subj[0]],
                    outcome=ok_outcome,
                    puntaje_compatibilidad=90.0,
                    es_parcial=False,
                ),
                tipo_estado=ScheduleStatus.MATRICULADO,
            )
        )
        assert saved_2.horario.id is not None
        with container.create_uow() as uow:
            repo = ScheduleRepository(uow.session)
            h1 = repo.get_schedule(saved.horario.id)
            h2 = repo.get_schedule(saved_2.horario.id)
            assert h1 is not None and h1.tipo_estado == ScheduleStatus.PLANIFICADO
            assert h2 is not None and h2.tipo_estado == ScheduleStatus.MATRICULADO

        # 5. Eliminacion de horario con FK version_activa_id funciona limpiamente
        container.edit_schedule_uc.delete_schedule(saved_2.horario.id)
        with container.create_uow() as uow:
            assert ScheduleRepository(uow.session).get_schedule(saved_2.horario.id) is None
    finally:
        container.shutdown()


def test_hallazgo_04_reimport_preserves_manual_groups_while_deactivating_absent_pdf_groups(
    tmp_path: Path,
) -> None:
    """HALLAZGO-04: reimportar periodo preserva grupos manuales (es_override_manual=True) y sus sesiones."""
    container, _p262, p271 = _seed_two_periods(tmp_path)
    try:
        # 1. Crear grupo manual (ej. electiva especial) en 2027-1
        manual_grp = container.edit_schedule_uc.create_manual_subject_group(
            periodo_id=p271,
            codigo="EL901",
            nombre="ELECTIVA IA AVANZADA",
            grupo_codigo="01-MANUAL",
            sessions_spec=[(3, 840, 960)],  # Miercoles 14:00-16:00
            docente_nombre="DOCENTE INVITADO",
            ubicacion_nombre="LAB-IA",
        )
        assert manual_grp.activo_en_ultima_oferta is True
        assert len(manual_grp.sesiones) == 1

        # 2. Reimportar el PDF oficial 2027-1 (sin la asignatura manual)
        reimport_res = container.import_offer_uc.execute(
            ImportOfferCommand(
                FIXTURES_DIR / "Consultar-Horario_2027-1.pdf",
                es_objetivo=True,
                es_historico=False,
            )
        )
        assert reimport_res.es_reimportacion is True

        # Verificar que el grupo manual y su sesion siguen activos y disponibles en el generador
        with container.create_uow() as uow:
            cands = ScheduleRepository(uow.session).load_candidate_groups(p271, ["EL901"])
            assert len(cands) == 1
            assert cands[0].grupo_id == manual_grp.grupo_id
            assert cands[0].activo_en_ultima_oferta is True
            assert len(cands[0].sesiones) == 1

        # 3. Verificar que los grupos oficiales del PDF ausentes en una nueva version SI se marcan inactivos
        doc_v2 = copy.deepcopy(
            AcademusoftParser().extract_academusoft_offer(FIXTURES_DIR / "Consultar-Horario_2027-1.pdf")
        )
        doc_v2.sha256 = "c" * 64
        removed_code = doc_v2.subjects[-1].codigo
        doc_v2.subjects = doc_v2.subjects[:-1]

        with container.create_uow() as uow:
            s2 = AcademicRepository(uow.session).ingest_offer(
                doc_v2, es_objetivo=True, es_historico=False
            )
            uow.commit()
            assert s2.sesiones_ausentes >= 1

        with container.create_uow() as uow:
            repo = ScheduleRepository(uow.session)
            # Oficial removido -> inactivo
            assert repo.load_candidate_groups(p271, [removed_code]) == []
            # Manual -> intacto y activo
            manual_after = repo.load_candidate_groups(p271, ["EL901"])
            assert len(manual_after) == 1 and len(manual_after[0].sesiones) == 1

        # Verificar que el generador sigue aceptando el grupo manual sin errores
        gen = container.generate_schedules_uc.execute(
            GenerateSchedulesCommand(
                preferences=SchedulePreferences(
                    periodo_id=p271,
                    asignaturas_codigos=["EL901"],
                    max_alternatives=1,
                )
            )
        )
        assert gen.alternativas and gen.alternativas[0].grupos[0].grupo_id == manual_grp.grupo_id
    finally:
        container.shutdown()
