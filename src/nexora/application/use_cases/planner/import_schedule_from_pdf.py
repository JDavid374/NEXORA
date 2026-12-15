"""Caso de uso: importar un horario completo desde PDF (Academusoft Horario Estudiante o PDF NEXORA)."""

from __future__ import annotations

from collections.abc import Callable

from nexora.application.dto.schedule_dto import (
    ImportScheduleFromPdfCommand,
    ImportScheduleFromPdfResult,
    ParsedImportedSubjectGroup,
)
from nexora.application.ports.repositories import ScheduleRepositoryPort
from nexora.application.ports.schedule_pdf_importer_port import SchedulePdfImporterPort
from nexora.application.ports.unit_of_work import UnitOfWorkPort
from nexora.application.services.event_bus import EventBus
from nexora.application.use_cases.planner.save_schedule_version import make_schedule_updated_event
from nexora.domain.entities.schedule import CandidateGroup, GroupOverride
from nexora.domain.enums.domain_enums import (
    FeasibilityStatus,
    ScheduleStatus,
    SolverTerminationStatus,
)
from nexora.domain.exceptions.errors import DomainValidationError


def _sessions_signature(
    sessions: list[tuple[int, int, int]],
) -> set[tuple[int, int, int]]:
    return {(int(d), int(i), int(f)) for d, i, f in sessions}


class ImportScheduleFromPdfUseCase:
    """Importa un PDF de horario, resuelve o crea grupos/sesiones y guarda un Horario versionado."""

    def __init__(
        self,
        pdf_importer: SchedulePdfImporterPort,
        uow_factory: Callable[[], UnitOfWorkPort],
        event_bus: EventBus,
    ) -> None:
        self._pdf_importer = pdf_importer
        self._uow_factory = uow_factory
        self._event_bus = event_bus

    def execute(self, cmd: ImportScheduleFromPdfCommand) -> ImportScheduleFromPdfResult:
        parsed = self._pdf_importer.parse_schedule_pdf(cmd.pdf_path)
        if not parsed.grupos:
            raise DomainValidationError(
                "El PDF no contiene asignaturas con horarios válidos para importar.",
                code="PDF_NO_GROUPS",
            )

        matched_existing = 0
        created_new = 0
        total_sessions = sum(len(g.sesiones) for g in parsed.grupos)

        with self._uow_factory() as uow:
            repo = uow.schedule_repo
            ac_repo = uow.academic_repo

            periodo_id = cmd.periodo_id
            if periodo_id is None or periodo_id <= 0:
                periods = ac_repo.list_periods()
                # Preferir un periodo existente que coincida con el codigo del PDF
                match_p = next(
                    (
                        int(p["id"])
                        for p in periods
                        if parsed.periodo_codigo and str(p["codigo"]) == parsed.periodo_codigo
                    ),
                    None,
                )
                if match_p is not None:
                    periodo_id = match_p
                else:
                    periodo_id = repo.ensure_period_for_schedule_import(
                        periodo_codigo=parsed.periodo_codigo or "2026-2",
                        programa=parsed.programa,
                    )

            existing_candidates = repo.load_candidate_groups(
                periodo_id,
                subject_codes=None,
                include_inactive=True,
            )
            by_subj_and_code: dict[tuple[str, str], CandidateGroup] = {
                (g.asignatura_codigo.upper(), g.codigo_canonico.upper()): g
                for g in existing_candidates
            }

            group_ids: list[int] = []
            overrides: dict[int, GroupOverride] = {}
            is_enrolled = cmd.tipo_estado == ScheduleStatus.MATRICULADO

            for item in parsed.grupos:
                gid = self._resolve_or_create_group(
                    repo=repo,
                    periodo_id=periodo_id,
                    item=item,
                    by_subj_and_code=by_subj_and_code,
                )
                if gid[1]:
                    matched_existing += 1
                else:
                    created_new += 1
                group_ids.append(gid[0])
                if is_enrolled:
                    overrides[gid[0]] = GroupOverride(
                        grupo_id=gid[0],
                        es_fijado_matriculado=True,
                    )

            schedule_name = cmd.nombre_horario.strip() or parsed.titulo_sugerido
            origin_note = (
                f"Importado desde PDF ({parsed.source_format}): {cmd.pdf_path.name} "
                f"({len(parsed.grupos)} asignaturas, {total_sessions} sesiones)."
            )
            horario, version = repo.create_schedule_with_version(
                periodo_id=periodo_id,
                nombre=schedule_name,
                tipo_estado=cmd.tipo_estado,
                group_ids=group_ids,
                overrides=overrides,
                termination_status=SolverTerminationStatus.OPTIMAL,
                feasibility_status=FeasibilityStatus.FEASIBLE_COMPLETE,
                is_proven_optimal=False,
                mip_relative_gap=None,
                puntaje_optimizacion=100.0,
                sacrificios=[origin_note, *parsed.warnings],
                preferencias_usadas={
                    "origen": f"importacion_pdf:{parsed.source_format}",
                    "archivo": cmd.pdf_path.name,
                },
                es_parcial=False,
                allow_conflicts=True,
            )
            uow.commit()

        assert horario.id is not None and version.id is not None
        self._event_bus.publish(
            make_schedule_updated_event(
                horario_id=horario.id,
                version_id=version.id,
                periodo_id=horario.periodo_id,
                tipo_estado=horario.tipo_estado.value,
            )
        )
        return ImportScheduleFromPdfResult(
            horario=horario,
            version=version,
            source_format=parsed.source_format,
            imported_subjects_count=len(parsed.grupos),
            imported_sessions_count=total_sessions,
            matched_existing_groups_count=matched_existing,
            created_groups_count=created_new,
            warnings=parsed.warnings,
        )

    @staticmethod
    def _resolve_or_create_group(
        *,
        repo: ScheduleRepositoryPort,
        periodo_id: int,
        item: ParsedImportedSubjectGroup,
        by_subj_and_code: dict[tuple[str, str], CandidateGroup],
    ) -> tuple[int, bool]:
        key = (item.asignatura_codigo.upper(), item.codigo_canonico.upper())
        existing = by_subj_and_code.get(key)
        imported_sig = _sessions_signature(
            [(s.dia_semana, s.hora_inicio_min, s.hora_fin_min) for s in item.sesiones]
        )
        if existing is not None:
            existing_sig = _sessions_signature(
                [(s.dia_semana, s.hora_inicio_min, s.hora_fin_min) for s in existing.sesiones]
            )
            if existing_sig == imported_sig:
                return existing.grupo_id, True

        session_details = [
            (
                s.dia_semana,
                s.hora_inicio_min,
                s.hora_fin_min,
                s.ubicacion_nombre,
                s.docente_identificacion,
                s.docente_nombre,
            )
            for s in item.sesiones
        ]
        created = repo.create_manual_group(
            periodo_id=periodo_id,
            codigo=item.asignatura_codigo,
            nombre=item.asignatura_nombre,
            grupo_codigo=item.codigo_canonico,
            session_details=session_details,
        )
        by_subj_and_code[(created.asignatura_codigo.upper(), created.codigo_canonico.upper())] = created
        return created.grupo_id, False
