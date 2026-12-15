"""Caso de uso: edicion manual versionada de horarios con deteccion de conflictos en vivo."""

from __future__ import annotations

from collections.abc import Callable

from nexora.application.dto.schedule_dto import (
    CommitScheduleEditCommand,
    EditPreviewResult,
    PendingManualGroupSpec,
    PreviewScheduleEditCommand,
    SavedScheduleResult,
)
from nexora.application.ports.unit_of_work import UnitOfWorkPort
from nexora.application.services.event_bus import DomainEvent, EventBus
from nexora.application.use_cases.planner.save_schedule_version import make_schedule_updated_event
from nexora.domain.entities.schedule import (
    CandidateGroup,
    CandidateSession,
    ConflictDetail,
    ForbiddenTimeWindow,
    GroupOverride,
    Horario,
)
from nexora.domain.enums.domain_enums import (
    FeasibilityStatus,
    GroupCategory,
    LocationZone,
    ScheduleStatus,
    SolverTerminationStatus,
)
from nexora.domain.exceptions.errors import DomainValidationError, PersistenceError
from nexora.domain.rules.overlap_rules import (
    groups_conflict,
    session_hard_time_violations,
    validate_schedule_groups,
)


class EditScheduleUseCase:
    """Valida ediciones manuales en vivo, sugiere reemplazos sin cruce y crea versiones vN+1."""

    def __init__(
        self,
        uow_factory: Callable[[], UnitOfWorkPort],
        event_bus: EventBus,
    ) -> None:
        self._uow_factory = uow_factory
        self._event_bus = event_bus

    @staticmethod
    def build_transient_manual_group(
        periodo_id: int, spec: PendingManualGroupSpec
    ) -> CandidateGroup:
        """Construye un CandidateGroup en memoria sin escribir aun en SQLite (HALLAZGO-08)."""
        clean_code = spec.codigo.strip().upper()
        clean_name = spec.nombre.strip()
        clean_grp = spec.grupo_codigo.strip().upper() or "01-MANUAL"
        clean_ubi = spec.ubicacion_nombre.strip().upper() or "NREF"
        is_nref = clean_ubi == "NREF"
        zona = LocationZone.SIN_RECURSO if is_nref else LocationZone.CAMPUS_PRINCIPAL
        clean_doc = spec.docente_nombre.strip()
        doc_names = (clean_doc,) if clean_doc else ()
        doc_ids = (f"MAN-{abs(spec.temp_group_id)}",) if clean_doc else ()

        ses_list: list[CandidateSession] = []
        for idx, (dia, ini_min, fin_min) in enumerate(spec.sessions_spec):
            if not (1 <= dia <= 7 and 0 <= ini_min < fin_min <= 1440):
                continue
            raw_txt = f"{ini_min // 60:02d}:{ini_min % 60:02d} - {fin_min // 60:02d}:{fin_min % 60:02d}"
            ses_list.append(
                CandidateSession(
                    sesion_id=(spec.temp_group_id * 100) - (idx + 1),
                    grupo_id=spec.temp_group_id,
                    asignatura_codigo=clean_code,
                    asignatura_nombre=clean_name,
                    codigo_canonico=clean_grp,
                    categoria_grupo=GroupCategory.CAMPUS,
                    disciplina_detectada=None,
                    dia_semana=dia,
                    hora_inicio_min=ini_min,
                    hora_fin_min=fin_min,
                    hora_texto_raw=raw_txt,
                    fecha_inicio=None,
                    fecha_fin=None,
                    ubicacion_canonica=clean_ubi,
                    zona_sede=zona,
                    es_nref=is_nref,
                    docentes_oficiales=doc_names,
                    docente_ids_oficiales=doc_ids,
                )
            )
        return CandidateGroup(
            grupo_id=spec.temp_group_id,
            periodo_id=periodo_id,
            asignatura_id=spec.temp_group_id,
            asignatura_codigo=clean_code,
            asignatura_nombre=clean_name,
            codigo_canonico=clean_grp,
            categoria_grupo=GroupCategory.CAMPUS,
            disciplina_detectada=None,
            activo_en_ultima_oferta=True,
            sesiones=tuple(ses_list),
            es_override_manual=True,
        )

    @staticmethod
    def _structural_conflicts(
        selected: list[CandidateGroup],
        *,
        expected_periodo_id: int,
    ) -> list[ConflictDetail]:
        """Detecta violaciones estructurales: grupos de otro periodo o asignatura duplicada."""
        structural: list[ConflictDetail] = []
        seen_subjects: dict[str, CandidateGroup] = {}
        for grp in selected:
            if grp.periodo_id != expected_periodo_id:
                structural.append(
                    ConflictDetail(
                        tipo="PERIODO_INCOMPATIBLE",
                        asignatura_a=grp.asignatura_codigo,
                        grupo_a=grp.codigo_canonico,
                        asignatura_b=None,
                        grupo_b=None,
                        dia_semana=0,
                        franja_texto="Periodo distinto",
                        mensaje=(
                            f"El grupo {grp.asignatura_codigo} ({grp.codigo_canonico}) pertenece "
                            f"al periodo id={grp.periodo_id} y no al periodo id={expected_periodo_id}."
                        ),
                    )
                )
            subj_key = grp.asignatura_codigo.strip().upper()
            prev = seen_subjects.get(subj_key)
            if prev is not None and prev.grupo_id != grp.grupo_id:
                structural.append(
                    ConflictDetail(
                        tipo="ASIGNATURA_DUPLICADA",
                        asignatura_a=prev.asignatura_codigo,
                        grupo_a=prev.codigo_canonico,
                        asignatura_b=grp.asignatura_codigo,
                        grupo_b=grp.codigo_canonico,
                        dia_semana=0,
                        franja_texto="Asignatura repetida",
                        mensaje=(
                            f"La asignatura {grp.asignatura_codigo} aparece duplicada en la "
                            f"misma versión ({prev.codigo_canonico} y {grp.codigo_canonico})."
                        ),
                    )
                )
            else:
                seen_subjects[subj_key] = grp
        return structural

    @staticmethod
    def _validate_edit_groups(
        selected: list[CandidateGroup],
        *,
        expected_periodo_id: int,
        min_gap_min: int,
        campus_buffer_min: int,
        excluded_days: list[int],
        hard_start_min: int | None,
        hard_end_min: int | None,
        forbidden_windows: list[ForbiddenTimeWindow],
    ) -> list[ConflictDetail]:
        structural = EditScheduleUseCase._structural_conflicts(
            selected, expected_periodo_id=expected_periodo_id
        )
        time_conflicts = validate_schedule_groups(
            selected,
            min_gap_min=min_gap_min,
            campus_buffer_min=campus_buffer_min,
            excluded_days=excluded_days,
            hard_start_min=hard_start_min,
            hard_end_min=hard_end_min,
            forbidden_windows=forbidden_windows,
        )
        return [*structural, *time_conflicts]

    def preview_edit(self, cmd: PreviewScheduleEditCommand) -> EditPreviewResult:
        pending_by_id = {
            spec.temp_group_id: self.build_transient_manual_group(cmd.periodo_id, spec)
            for spec in cmd.pending_manual_groups
        }
        persisted_ids = [gid for gid in cmd.group_ids if gid not in pending_by_id]
        with self._uow_factory() as uow:
            repo = uow.schedule_repo
            db_loaded = {g.grupo_id: g for g in repo.load_groups_by_ids(persisted_ids)}
            selected: list[CandidateGroup] = []
            for gid in cmd.group_ids:
                if gid in pending_by_id:
                    selected.append(pending_by_id[gid])
                elif gid in db_loaded:
                    selected.append(db_loaded[gid])
            conflicts = self._validate_edit_groups(
                selected,
                expected_periodo_id=cmd.periodo_id,
                min_gap_min=cmd.min_gap_between_classes_minutes,
                campus_buffer_min=cmd.campus_transition_buffer_minutes,
                excluded_days=cmd.excluded_days,
                hard_start_min=cmd.hard_start_min,
                hard_end_min=cmd.hard_end_min,
                forbidden_windows=cmd.forbidden_windows,
            )

            suggestions: dict[str, list[CandidateGroup]] = {}
            if conflicts:
                conflicting_subjects = {c.asignatura_a for c in conflicts} | {
                    c.asignatura_b for c in conflicts if c.asignatura_b
                }
                all_period_groups = repo.load_candidate_groups(
                    cmd.periodo_id,
                    subject_codes=sorted(conflicting_subjects),
                )
                for subj in sorted(conflicting_subjects):
                    others = [g for g in selected if g.asignatura_codigo != subj]
                    viable: list[CandidateGroup] = []
                    for cand in all_period_groups:
                        if cand.asignatura_codigo != subj:
                            continue
                        if cand.grupo_id in cmd.group_ids:
                            continue
                        if any(
                            session_hard_time_violations(
                                s,
                                excluded_days=cmd.excluded_days,
                                hard_start_min=cmd.hard_start_min,
                                hard_end_min=cmd.hard_end_min,
                                forbidden_windows=cmd.forbidden_windows,
                            )
                            for s in cand.sesiones
                        ):
                            continue
                        if all(
                            groups_conflict(
                                cand,
                                o,
                                min_gap_min=cmd.min_gap_between_classes_minutes,
                                campus_buffer_min=cmd.campus_transition_buffer_minutes,
                            )
                            is None
                            for o in others
                        ):
                            viable.append(cand)
                    if viable:
                        suggestions[subj] = viable[:5]

        return EditPreviewResult(
            is_valid=not conflicts,
            grupos=selected,
            conflicts=conflicts,
            suggested_replacements=suggestions,
        )

    def commit_edit(self, cmd: CommitScheduleEditCommand) -> SavedScheduleResult:
        with self._uow_factory() as uow:
            repo = uow.schedule_repo
            target_horario = repo.get_schedule(cmd.horario_id)
            if target_horario is None:
                raise PersistenceError(f"Horario no encontrado: id={cmd.horario_id}")

            # Materializar asignaturas manuales pendientes dentro de la misma transaccion atomica:
            # si falla cualquier validacion posterior, el UoW revierte y no quedan huerfanos (HALLAZGO-08).
            pending_specs_by_temp = {s.temp_group_id: s for s in cmd.pending_manual_groups}
            resolved_group_ids: list[int] = []
            resolved_overrides: dict[int, GroupOverride] = {}
            temp_to_real: dict[int, int] = {}

            for raw_gid in cmd.group_ids:
                gid_int = int(raw_gid)
                if gid_int in pending_specs_by_temp:
                    if gid_int not in temp_to_real:
                        spec = pending_specs_by_temp[gid_int]
                        created = repo.create_manual_group(
                            periodo_id=target_horario.periodo_id,
                            codigo=spec.codigo,
                            nombre=spec.nombre,
                            grupo_codigo=spec.grupo_codigo,
                            sessions_spec=list(spec.sessions_spec),
                            docente_nombre=spec.docente_nombre,
                            ubicacion_nombre=spec.ubicacion_nombre,
                        )
                        temp_to_real[gid_int] = created.grupo_id
                    real_id = temp_to_real[gid_int]
                    resolved_group_ids.append(real_id)
                    if gid_int in cmd.overrides:
                        ov = cmd.overrides[gid_int]
                        resolved_overrides[real_id] = GroupOverride(
                            grupo_id=real_id,
                            docente_override=ov.docente_override,
                            ubicacion_override=ov.ubicacion_override,
                            notas=ov.notas,
                            es_fijado_matriculado=ov.es_fijado_matriculado,
                        )
                else:
                    resolved_group_ids.append(gid_int)
                    if gid_int in cmd.overrides:
                        resolved_overrides[gid_int] = cmd.overrides[gid_int]

            selected = repo.load_groups_by_ids(resolved_group_ids)
            if len(selected) != len(dict.fromkeys(resolved_group_ids)):
                raise PersistenceError(
                    "Uno o más grupos seleccionados no existen en la base de datos."
                )

            structural = self._structural_conflicts(
                selected, expected_periodo_id=target_horario.periodo_id
            )
            if structural:
                raise DomainValidationError(
                    f"No se puede guardar la edición: {structural[0].mensaje}",
                    code=structural[0].tipo,
                )

            conflicts = validate_schedule_groups(
                selected,
                min_gap_min=cmd.min_gap_between_classes_minutes,
                campus_buffer_min=cmd.campus_transition_buffer_minutes,
                excluded_days=cmd.excluded_days,
                hard_start_min=cmd.hard_start_min,
                hard_end_min=cmd.hard_end_min,
                forbidden_windows=cmd.forbidden_windows,
            )
            if conflicts and not cmd.allow_conflicts:
                raise DomainValidationError(
                    f"No se puede guardar la edición: {conflicts[0].mensaje}",
                    code="SCHEDULE_CONFLICT",
                )

            sacrificios = [cmd.motivo_nota] if cmd.motivo_nota else ["Edición manual guardada."]
            if conflicts:
                sacrificios.extend(c.mensaje for c in conflicts)

            prefs_snapshot: dict[str, object] = {
                "origen": "edicion_manual",
                "excluded_days": list(cmd.excluded_days),
                "hard_start_min": cmd.hard_start_min,
                "hard_end_min": cmd.hard_end_min,
                "min_gap_between_classes_minutes": cmd.min_gap_between_classes_minutes,
                "campus_transition_buffer_minutes": cmd.campus_transition_buffer_minutes,
                "forbidden_windows": [
                    {
                        "hora_inicio_min": w.hora_inicio_min,
                        "hora_fin_min": w.hora_fin_min,
                        "dia_semana": w.dia_semana,
                        "etiqueta": w.etiqueta,
                    }
                    for w in cmd.forbidden_windows
                ],
            }

            horario, version = repo.add_schedule_version(
                horario_id=cmd.horario_id,
                group_ids=resolved_group_ids,
                overrides=resolved_overrides,
                termination_status=SolverTerminationStatus.OPTIMAL,
                feasibility_status=(
                    FeasibilityStatus.FEASIBLE_COMPLETE
                    if not conflicts
                    else FeasibilityStatus.FEASIBLE_PARTIAL
                ),
                is_proven_optimal=False,
                mip_relative_gap=None,
                puntaje_optimizacion=100.0 if not conflicts else 50.0,
                sacrificios=sacrificios,
                preferencias_usadas=prefs_snapshot,
                es_parcial=bool(conflicts),
                nuevo_estado=cmd.nuevo_estado,
                allow_conflicts=cmd.allow_conflicts,
                min_gap_min=cmd.min_gap_between_classes_minutes,
                campus_buffer_min=cmd.campus_transition_buffer_minutes,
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
        return SavedScheduleResult(horario=horario, version=version)

    def change_status(self, horario_id: int, status: ScheduleStatus) -> Horario:
        with self._uow_factory() as uow:
            repo = uow.schedule_repo
            updated = repo.set_schedule_status(horario_id, status)
            uow.commit()
        if updated.id is not None and updated.version_activa_id is not None:
            self._event_bus.publish(
                make_schedule_updated_event(
                    horario_id=updated.id,
                    version_id=updated.version_activa_id,
                    periodo_id=updated.periodo_id,
                    tipo_estado=updated.tipo_estado.value,
                )
            )
        return updated

    def activate_version(self, horario_id: int, version_id: int) -> Horario:
        with self._uow_factory() as uow:
            repo = uow.schedule_repo
            updated = repo.activate_version(horario_id, version_id)
            uow.commit()
        if updated.id is not None and updated.version_activa_id is not None:
            self._event_bus.publish(
                make_schedule_updated_event(
                    horario_id=updated.id,
                    version_id=updated.version_activa_id,
                    periodo_id=updated.periodo_id,
                    tipo_estado=updated.tipo_estado.value,
                )
            )
        return updated

    def delete_schedule(self, horario_id: int) -> None:
        with self._uow_factory() as uow:
            repo = uow.schedule_repo
            repo.delete_schedule(horario_id)
            uow.commit()

    def create_manual_subject_group(
        self,
        *,
        periodo_id: int,
        codigo: str,
        nombre: str,
        grupo_codigo: str = "",
        sessions_spec: list[tuple[int, int, int]] | None = None,
        docente_nombre: str = "",
        ubicacion_nombre: str = "",
    ) -> CandidateGroup:
        with self._uow_factory() as uow:
            repo = uow.schedule_repo
            grp = repo.create_manual_group(
                periodo_id=periodo_id,
                codigo=codigo,
                nombre=nombre,
                grupo_codigo=grupo_codigo,
                sessions_spec=sessions_spec or [],
                docente_nombre=docente_nombre,
                ubicacion_nombre=ubicacion_nombre,
            )
            uow.commit()
        return grp

    def delete_manual_group(self, grupo_id: int) -> dict[str, object]:
        """Elimina permanentemente un grupo/asignatura manual y notifica a todos los modulos."""
        with self._uow_factory() as uow:
            info = uow.schedule_repo.delete_manual_group(int(grupo_id))
            uow.commit()
        self._event_bus.publish(
            DomainEvent(
                name="planner.offer_imported",
                payload={"periodo_id": info["periodo_id"], "deleted_manual_group_id": grupo_id},
            )
        )
        self._event_bus.publish(
            DomainEvent(
                name="planner.schedule_updated",
                payload={"periodo_id": info["periodo_id"], "deleted_manual_group_id": grupo_id},
            )
        )
        return dict(info)
