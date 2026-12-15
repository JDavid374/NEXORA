"""Repositorio SQLAlchemy de horarios versionados, grupos candidatos y overrides manuales."""

from __future__ import annotations

import json
import re
from collections.abc import Sequence
from typing import Any

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session, selectinload

from nexora.domain.entities.academic import compute_session_fingerprint
from nexora.domain.entities.schedule import (
    CandidateGroup,
    CandidateSession,
    GroupOverride,
    Horario,
    VersionHorario,
)
from nexora.domain.enums.domain_enums import (
    FeasibilityStatus,
    GroupCategory,
    LocationZone,
    ReconciliationStatus,
    ScheduleStatus,
    SolverTerminationStatus,
)
from nexora.domain.exceptions.errors import DomainValidationError, PersistenceError
from nexora.domain.rules.overlap_rules import validate_schedule_groups
from nexora.infrastructure.persistence.database.orm_models import (
    AsignaturaORM,
    BorradorGeneracionHorarioORM,
    CoincidenciaHistoricaORM,
    DocenteORM,
    GrupoORM,
    HorarioORM,
    PeriodoAcademicoORM,
    SesionClaseDocenteORM,
    SesionClaseORM,
    UbicacionORM,
    UsuarioORM,
    VersionHorarioGrupoORM,
    VersionHorarioORM,
)


def _safe_group_category(value: str) -> GroupCategory:
    try:
        return GroupCategory(value)
    except ValueError:
        return GroupCategory.CAMPUS


def _safe_location_zone(value: str | None) -> LocationZone:
    if not value:
        return LocationZone.SIN_RECURSO
    try:
        return LocationZone(value)
    except ValueError:
        return LocationZone.CAMPUS_PRINCIPAL


def _serialize_override(override: GroupOverride | None) -> str:
    if override is None:
        return "{}"
    payload = {
        "docente_override": override.docente_override,
        "ubicacion_override": override.ubicacion_override,
        "notas": override.notas,
        "es_fijado_matriculado": bool(override.es_fijado_matriculado),
    }
    return json.dumps(payload, ensure_ascii=False)


def _deserialize_override(grupo_id: int, raw: str) -> GroupOverride:
    try:
        data = json.loads(raw or "{}")
    except json.JSONDecodeError:
        data = {}
    return GroupOverride(
        grupo_id=grupo_id,
        docente_override=data.get("docente_override") or None,
        ubicacion_override=data.get("ubicacion_override") or None,
        notas=data.get("notas") or None,
        es_fijado_matriculado=bool(data.get("es_fijado_matriculado", False)),
    )


class ScheduleRepository:
    """Gestiona carga de grupos candidatos y persistencia versionada de horarios."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def _get_default_user_id(self) -> int:
        user_id = self._session.scalar(select(UsuarioORM.id).order_by(UsuarioORM.id).limit(1))
        if user_id is None:
            user = UsuarioORM(nombre="Estudiante NEXORA", zona_horaria="America/Bogota")
            self._session.add(user)
            self._session.flush()
            return int(user.id)
        return int(user_id)

    def _best_matches_by_group(
        self, group_ids: Sequence[int]
    ) -> dict[int, CoincidenciaHistoricaORM]:
        """Obtiene la mejor coincidencia historica no rechazada por grupo (prioriza confirmada)."""
        if not group_ids:
            return {}
        stmt = (
            select(CoincidenciaHistoricaORM)
            .where(
                CoincidenciaHistoricaORM.grupo_objetivo_id.in_(group_ids),
                CoincidenciaHistoricaORM.estado_validacion != "rechazada",
            )
            .options(
                selectinload(CoincidenciaHistoricaORM.docente_sugerido),
                selectinload(CoincidenciaHistoricaORM.ubicacion_sugerida),
            )
        )
        rows = self._session.scalars(stmt).all()
        best: dict[int, CoincidenciaHistoricaORM] = {}
        for row in rows:
            current = best.get(row.grupo_objetivo_id)
            if current is None:
                best[row.grupo_objetivo_id] = row
                continue
            cur_rank = (1 if current.estado_validacion == "confirmada" else 0, float(current.puntaje))
            new_rank = (1 if row.estado_validacion == "confirmada" else 0, float(row.puntaje))
            if new_rank > cur_rank:
                best[row.grupo_objetivo_id] = row
        return best

    def _build_candidate_group(
        self,
        g: GrupoORM,
        match: CoincidenciaHistoricaORM | None,
    ) -> CandidateGroup:
        inf_doc_name = (
            (match.docente_sugerido.nombre_completo or match.docente_sugerido.identificacion)
            if (match is not None and match.docente_sugerido is not None)
            else None
        )
        inf_doc_id = (
            match.docente_sugerido.identificacion
            if (match is not None and match.docente_sugerido is not None)
            else None
        )
        inf_ubi_name = (
            match.ubicacion_sugerida.nombre_canonico
            if (match is not None and match.ubicacion_sugerida is not None)
            else None
        )
        inf_ubi_zone = (
            _safe_location_zone(match.ubicacion_sugerida.zona_sede)
            if (match is not None and match.ubicacion_sugerida is not None)
            else None
        )
        inf_conf = match.nivel_confianza if match is not None else None
        inf_state = match.estado_validacion if match is not None else None
        inf_disc = match.disciplina_sugerida if match is not None else None

        active_sessions = [s for s in g.sesiones if s.activa_en_ultima_oferta]
        ses_list: list[CandidateSession] = []
        for s in sorted(active_sessions, key=lambda x: (x.dia_semana, x.hora_inicio_min, x.id)):
            doc_names = tuple(
                (lk.docente.nombre_completo or lk.docente.identificacion)
                for lk in s.docentes_links
            )
            doc_ids = tuple(lk.docente.identificacion for lk in s.docentes_links)
            ses_list.append(
                CandidateSession(
                    sesion_id=int(s.id),
                    grupo_id=int(g.id),
                    asignatura_codigo=g.asignatura.codigo,
                    asignatura_nombre=g.asignatura.nombre,
                    codigo_canonico=g.codigo_canonico,
                    categoria_grupo=_safe_group_category(g.categoria_grupo),
                    disciplina_detectada=g.disciplina_detectada,
                    dia_semana=int(s.dia_semana),
                    hora_inicio_min=int(s.hora_inicio_min),
                    hora_fin_min=int(s.hora_fin_min),
                    hora_texto_raw=s.hora_texto_raw,
                    fecha_inicio=s.fecha_inicio,
                    fecha_fin=s.fecha_fin,
                    ubicacion_canonica=s.ubicacion.nombre_canonico,
                    zona_sede=_safe_location_zone(s.ubicacion.zona_sede),
                    es_nref=bool(s.ubicacion.es_nref),
                    docentes_oficiales=doc_names,
                    docente_ids_oficiales=doc_ids,
                    docente_inferido_nombre=inf_doc_name if not doc_names else None,
                    docente_inferido_id=inf_doc_id if not doc_ids else None,
                    inferencia_confianza=inf_conf if not doc_names else None,
                    inferencia_validada=(inf_state == "confirmada") if not doc_names else False,
                )
            )

        return CandidateGroup(
            grupo_id=int(g.id),
            periodo_id=int(g.periodo_id),
            asignatura_id=int(g.asignatura_id),
            asignatura_codigo=g.asignatura.codigo,
            asignatura_nombre=g.asignatura.nombre,
            codigo_canonico=g.codigo_canonico,
            categoria_grupo=_safe_group_category(g.categoria_grupo),
            disciplina_detectada=g.disciplina_detectada,
            activo_en_ultima_oferta=bool(g.activo_en_ultima_oferta),
            sesiones=tuple(ses_list),
            docente_inferido_nombre=inf_doc_name,
            docente_inferido_id=inf_doc_id,
            inferencia_confianza=inf_conf,
            inferencia_estado=inf_state,
            ubicacion_inferida_nombre=inf_ubi_name,
            ubicacion_inferida_zona=inf_ubi_zone,
            disciplina_inferida=inf_disc,
            es_override_manual=bool(g.es_override_manual),
        )

    def load_candidate_groups(
        self,
        periodo_id: int,
        subject_codes: Sequence[str] | None = None,
        *,
        include_inactive: bool = False,
    ) -> list[CandidateGroup]:
        stmt = (
            select(GrupoORM)
            .where(GrupoORM.periodo_id == periodo_id)
            .options(
                selectinload(GrupoORM.asignatura),
                selectinload(GrupoORM.sesiones).selectinload(SesionClaseORM.ubicacion),
                selectinload(GrupoORM.sesiones)
                .selectinload(SesionClaseORM.docentes_links)
                .selectinload(SesionClaseDocenteORM.docente),
            )
            .order_by(GrupoORM.id)
        )
        if not include_inactive:
            stmt = stmt.where(GrupoORM.activo_en_ultima_oferta.is_(True))

        groups_orm = list(self._session.scalars(stmt).all())
        if not include_inactive:
            # Politica segura (HALLAZGO-06): excluir del generador grupos con ambiguedades
            # pendientes de revision para no programar sesiones duplicadas ni incompletas.
            groups_orm = [
                g
                for g in groups_orm
                if not any(
                    s.reconciliacion_estado == ReconciliationStatus.PENDIENTE_REVISION.value
                    for s in g.sesiones
                )
            ]
        if subject_codes is not None:
            wanted = {c.strip().upper() for c in subject_codes}
            groups_orm = [g for g in groups_orm if g.asignatura.codigo.upper() in wanted]

        matches = self._best_matches_by_group([int(g.id) for g in groups_orm])
        result = [self._build_candidate_group(g, matches.get(int(g.id))) for g in groups_orm]
        result.sort(key=lambda x: (x.asignatura_codigo, x.codigo_canonico))
        return result

    def load_groups_by_ids(self, group_ids: Sequence[int]) -> list[CandidateGroup]:
        if not group_ids:
            return []
        stmt = (
            select(GrupoORM)
            .where(GrupoORM.id.in_(group_ids))
            .options(
                selectinload(GrupoORM.asignatura),
                selectinload(GrupoORM.sesiones).selectinload(SesionClaseORM.ubicacion),
                selectinload(GrupoORM.sesiones)
                .selectinload(SesionClaseORM.docentes_links)
                .selectinload(SesionClaseDocenteORM.docente),
            )
        )
        groups_orm = list(self._session.scalars(stmt).all())
        matches = self._best_matches_by_group([int(g.id) for g in groups_orm])
        by_id = {int(g.id): self._build_candidate_group(g, matches.get(int(g.id))) for g in groups_orm}
        return [by_id[gid] for gid in group_ids if gid in by_id]

    def list_subject_teachers(
        self,
        periodo_id: int,
        subject_code: str,
    ) -> list[dict[str, Any]]:
        """Lista docentes oficiales e inferidos disponibles para una asignatura en un periodo."""
        groups = self.load_candidate_groups(periodo_id, [subject_code])
        teachers: dict[str, dict[str, Any]] = {}
        for g in groups:
            for s in g.sesiones:
                for doc_id, doc_name in zip(
                    s.docente_ids_oficiales, s.docentes_oficiales, strict=False
                ):
                    entry = teachers.get(doc_id)
                    if entry is None:
                        teachers[doc_id] = {
                            "identificacion": doc_id,
                            "nombre": doc_name,
                            "es_oficial": True,
                            "confianza": "oficial",
                            "grupos": [g.codigo_canonico],
                        }
                    elif g.codigo_canonico not in entry["grupos"]:
                        entry["grupos"].append(g.codigo_canonico)
            if g.docente_inferido_id and g.docente_inferido_id not in teachers:
                teachers[g.docente_inferido_id] = {
                    "identificacion": g.docente_inferido_id,
                    "nombre": g.docente_inferido_nombre or g.docente_inferido_id,
                    "es_oficial": False,
                    "confianza": g.inferencia_confianza or "media",
                    "grupos": [g.codigo_canonico],
                }
            elif g.docente_inferido_id and g.docente_inferido_id in teachers:
                entry = teachers[g.docente_inferido_id]
                if g.codigo_canonico not in entry["grupos"]:
                    entry["grupos"].append(g.codigo_canonico)

        out = list(teachers.values())
        out.sort(key=lambda t: (0 if t["es_oficial"] else 1, str(t["nombre"])))
        return out

    def _demote_other_enrolled_schedules(
        self, periodo_id: int, keep_horario_id: int | None = None
    ) -> None:
        """Garantiza regla de negocio: maximo 1 horario en estado Matriculado por periodo."""
        stmt = select(HorarioORM).where(
            HorarioORM.periodo_id == periodo_id,
            HorarioORM.tipo_estado == ScheduleStatus.MATRICULADO.value,
        )
        if keep_horario_id is not None:
            stmt = stmt.where(HorarioORM.id != keep_horario_id)
        others = self._session.scalars(stmt).all()
        for other in others:
            other.tipo_estado = ScheduleStatus.PLANIFICADO.value
        if others:
            self._session.flush()

    def _validate_version_groups(
        self,
        *,
        periodo_id: int,
        group_ids: Sequence[int],
        es_parcial: bool,
        is_proven_optimal: bool,
        allow_conflicts: bool = False,
        min_gap_min: int = 0,
        campus_buffer_min: int = 0,
    ) -> list[int]:
        """Protege invariantes de integridad en la capa de persistencia independientemente del caller."""
        if es_parcial and is_proven_optimal:
            raise DomainValidationError(
                "Una versión parcial no puede guardarse con optimalidad demostrada.",
                code="INVALID_OPTIMAL_PARTIAL_STATE",
            )

        unique_ids = list(dict.fromkeys(int(gid) for gid in group_ids))
        if not unique_ids:
            return []

        loaded = self.load_groups_by_ids(unique_ids)
        if len(loaded) != len(unique_ids):
            found_ids = {g.grupo_id for g in loaded}
            missing = [gid for gid in unique_ids if gid not in found_ids]
            raise PersistenceError(f"Grupos inexistentes en la base de datos: {missing}")

        seen_subjects: dict[int, CandidateGroup] = {}
        for grp in loaded:
            if grp.periodo_id != int(periodo_id):
                raise DomainValidationError(
                    f"El grupo {grp.asignatura_codigo} ({grp.codigo_canonico}) pertenece al "
                    f"periodo id={grp.periodo_id} y no al periodo id={periodo_id}.",
                    code="CROSS_PERIOD_GROUP",
                )
            prev = seen_subjects.get(grp.asignatura_id)
            if prev is not None:
                raise DomainValidationError(
                    f"La asignatura {grp.asignatura_codigo} aparece duplicada en la misma versión "
                    f"({prev.codigo_canonico} y {grp.codigo_canonico}).",
                    code="DUPLICATE_SUBJECT_IN_VERSION",
                )
            seen_subjects[grp.asignatura_id] = grp

        if not allow_conflicts:
            conflicts = validate_schedule_groups(
                loaded,
                min_gap_min=min_gap_min,
                campus_buffer_min=campus_buffer_min,
            )
            if conflicts:
                raise DomainValidationError(
                    f"No se puede persistir la versión de horario: {conflicts[0].mensaje}",
                    code="SCHEDULE_CONFLICT",
                )

        return unique_ids

    def _to_horario_entity(self, h: HorarioORM) -> Horario:
        periodo_codigo = h.periodo.codigo if h.periodo is not None else ""
        version_count = int(
            self._session.scalar(
                select(func.count(VersionHorarioORM.id)).where(
                    VersionHorarioORM.horario_id == h.id
                )
            )
            or 0
        )
        return Horario(
            id=int(h.id),
            usuario_id=int(h.usuario_id),
            periodo_id=int(h.periodo_id),
            periodo_codigo=periodo_codigo,
            nombre=h.nombre,
            tipo_estado=ScheduleStatus(h.tipo_estado),
            version_activa_id=int(h.version_activa_id) if h.version_activa_id is not None else None,
            versiones_count=version_count,
            creado_en=h.creado_en,
            actualizado_en=h.actualizado_en,
        )

    def _to_version_entity(
        self,
        v: VersionHorarioORM,
        *,
        include_groups: bool = True,
    ) -> VersionHorario:
        try:
            sacrificios = list(json.loads(v.explicacion_sacrificios_json or "[]"))
        except json.JSONDecodeError:
            sacrificios = []
        try:
            prefs = dict(json.loads(v.preferencias_usadas_json or "{}"))
        except json.JSONDecodeError:
            prefs = {}

        grupos: list[CandidateGroup] = []
        overrides: dict[int, GroupOverride] = {}
        if include_groups:
            g_ids = [int(lk.grupo_id) for lk in v.grupos_links]
            grupos = self.load_groups_by_ids(g_ids)
            for lk in v.grupos_links:
                overrides[int(lk.grupo_id)] = _deserialize_override(
                    int(lk.grupo_id), lk.override_json
                )

        return VersionHorario(
            id=int(v.id),
            horario_id=int(v.horario_id),
            numero_version=int(v.numero_version),
            termination_status=SolverTerminationStatus(v.termination_status),
            feasibility_status=FeasibilityStatus(v.feasibility_status),
            is_proven_optimal=bool(v.is_proven_optimal),
            mip_relative_gap=v.mip_relative_gap,
            puntaje_optimizacion=float(v.puntaje_optimizacion),
            es_parcial=bool(v.es_parcial),
            sacrificios=sacrificios,
            preferencias_usadas=prefs,
            grupos=grupos,
            overrides=overrides,
            creado_en=v.creado_en,
        )

    def create_schedule_with_version(
        self,
        *,
        periodo_id: int,
        nombre: str,
        tipo_estado: ScheduleStatus,
        group_ids: Sequence[int],
        overrides: dict[int, GroupOverride] | None,
        termination_status: SolverTerminationStatus,
        feasibility_status: FeasibilityStatus,
        is_proven_optimal: bool,
        mip_relative_gap: float | None,
        puntaje_optimizacion: float,
        sacrificios: Sequence[str],
        preferencias_usadas: dict[str, Any],
        es_parcial: bool,
        allow_conflicts: bool = False,
        min_gap_min: int = 0,
        campus_buffer_min: int = 0,
    ) -> tuple[Horario, VersionHorario]:
        periodo = self._session.get(PeriodoAcademicoORM, periodo_id)
        if periodo is None:
            raise PersistenceError(f"Periodo academico no encontrado: id={periodo_id}")

        validated_ids = self._validate_version_groups(
            periodo_id=periodo_id,
            group_ids=group_ids,
            es_parcial=es_parcial,
            is_proven_optimal=is_proven_optimal,
            allow_conflicts=allow_conflicts,
            min_gap_min=min_gap_min,
            campus_buffer_min=campus_buffer_min,
        )

        # Degradar cualquier MATRICULADO previo ANTES de insertar el nuevo (cumple indice unico parcial)
        if tipo_estado == ScheduleStatus.MATRICULADO:
            self._demote_other_enrolled_schedules(periodo_id)

        usuario_id = self._get_default_user_id()
        horario_orm = HorarioORM(
            usuario_id=usuario_id,
            periodo_id=periodo_id,
            nombre=nombre.strip() or f"Horario {periodo.codigo}",
            tipo_estado=tipo_estado.value,
        )
        self._session.add(horario_orm)
        self._session.flush()

        version_orm = VersionHorarioORM(
            horario_id=int(horario_orm.id),
            numero_version=1,
            termination_status=termination_status.value,
            feasibility_status=feasibility_status.value,
            is_proven_optimal=bool(is_proven_optimal),
            mip_relative_gap=mip_relative_gap,
            puntaje_optimizacion=max(0.0, min(100.0, float(puntaje_optimizacion))),
            explicacion_sacrificios_json=json.dumps(list(sacrificios), ensure_ascii=False),
            preferencias_usadas_json=json.dumps(preferencias_usadas, ensure_ascii=False),
            es_parcial=bool(es_parcial),
        )
        self._session.add(version_orm)
        self._session.flush()

        ov_map = overrides or {}
        for gid_int in validated_ids:
            self._session.add(
                VersionHorarioGrupoORM(
                    version_horario_id=int(version_orm.id),
                    grupo_id=gid_int,
                    override_json=_serialize_override(ov_map.get(gid_int)),
                )
            )
        horario_orm.version_activa_id = int(version_orm.id)
        self._session.flush()

        # Recargar relaciones completas para retornar entidades limpias
        version_loaded = self._session.scalar(
            select(VersionHorarioORM)
            .where(VersionHorarioORM.id == version_orm.id)
            .options(selectinload(VersionHorarioORM.grupos_links))
        )
        assert version_loaded is not None
        return self._to_horario_entity(horario_orm), self._to_version_entity(version_loaded)

    def add_schedule_version(
        self,
        *,
        horario_id: int,
        group_ids: Sequence[int],
        overrides: dict[int, GroupOverride] | None,
        termination_status: SolverTerminationStatus,
        feasibility_status: FeasibilityStatus,
        is_proven_optimal: bool,
        mip_relative_gap: float | None,
        puntaje_optimizacion: float,
        sacrificios: Sequence[str],
        preferencias_usadas: dict[str, Any],
        es_parcial: bool,
        nuevo_estado: ScheduleStatus | None = None,
        allow_conflicts: bool = False,
        min_gap_min: int = 0,
        campus_buffer_min: int = 0,
    ) -> tuple[Horario, VersionHorario]:
        horario_orm = self._session.scalar(
            select(HorarioORM)
            .where(HorarioORM.id == horario_id)
            .options(selectinload(HorarioORM.periodo))
        )
        if horario_orm is None:
            raise PersistenceError(f"Horario no encontrado: id={horario_id}")

        validated_ids = self._validate_version_groups(
            periodo_id=int(horario_orm.periodo_id),
            group_ids=group_ids,
            es_parcial=es_parcial,
            is_proven_optimal=is_proven_optimal,
            allow_conflicts=allow_conflicts,
            min_gap_min=min_gap_min,
            campus_buffer_min=campus_buffer_min,
        )

        max_ver = int(
            self._session.scalar(
                select(func.max(VersionHorarioORM.numero_version)).where(
                    VersionHorarioORM.horario_id == horario_id
                )
            )
            or 0
        )
        version_orm = VersionHorarioORM(
            horario_id=horario_id,
            numero_version=max_ver + 1,
            termination_status=termination_status.value,
            feasibility_status=feasibility_status.value,
            is_proven_optimal=bool(is_proven_optimal),
            mip_relative_gap=mip_relative_gap,
            puntaje_optimizacion=max(0.0, min(100.0, float(puntaje_optimizacion))),
            explicacion_sacrificios_json=json.dumps(list(sacrificios), ensure_ascii=False),
            preferencias_usadas_json=json.dumps(preferencias_usadas, ensure_ascii=False),
            es_parcial=bool(es_parcial),
        )
        self._session.add(version_orm)
        self._session.flush()

        ov_map = overrides or {}
        for gid_int in validated_ids:
            self._session.add(
                VersionHorarioGrupoORM(
                    version_horario_id=int(version_orm.id),
                    grupo_id=gid_int,
                    override_json=_serialize_override(ov_map.get(gid_int)),
                )
            )

        horario_orm.version_activa_id = int(version_orm.id)
        if nuevo_estado is not None:
            if nuevo_estado == ScheduleStatus.MATRICULADO:
                self._demote_other_enrolled_schedules(int(horario_orm.periodo_id), horario_id)
            horario_orm.tipo_estado = nuevo_estado.value
        self._session.flush()

        version_loaded = self._session.scalar(
            select(VersionHorarioORM)
            .where(VersionHorarioORM.id == version_orm.id)
            .options(selectinload(VersionHorarioORM.grupos_links))
        )
        assert version_loaded is not None
        return self._to_horario_entity(horario_orm), self._to_version_entity(version_loaded)

    def set_schedule_status(self, horario_id: int, status: ScheduleStatus) -> Horario:
        horario_orm = self._session.scalar(
            select(HorarioORM)
            .where(HorarioORM.id == horario_id)
            .options(selectinload(HorarioORM.periodo))
        )
        if horario_orm is None:
            raise PersistenceError(f"Horario no encontrado: id={horario_id}")
        if status == ScheduleStatus.MATRICULADO:
            self._demote_other_enrolled_schedules(int(horario_orm.periodo_id), horario_id)
        horario_orm.tipo_estado = status.value
        self._session.flush()
        return self._to_horario_entity(horario_orm)

    def activate_version(self, horario_id: int, version_id: int) -> Horario:
        horario_orm = self._session.scalar(
            select(HorarioORM)
            .where(HorarioORM.id == horario_id)
            .options(selectinload(HorarioORM.periodo))
        )
        if horario_orm is None:
            raise PersistenceError(f"Horario no encontrado: id={horario_id}")
        ver = self._session.get(VersionHorarioORM, version_id)
        if ver is None or int(ver.horario_id) != horario_id:
            raise PersistenceError(
                f"La version id={version_id} no pertenece al horario id={horario_id}"
            )
        horario_orm.version_activa_id = int(ver.id)
        self._session.flush()
        return self._to_horario_entity(horario_orm)

    def list_schedules(self, periodo_id: int | None = None) -> list[Horario]:
        stmt = (
            select(HorarioORM)
            .options(selectinload(HorarioORM.periodo))
            .order_by(HorarioORM.actualizado_en.desc(), HorarioORM.id.desc())
        )
        if periodo_id is not None:
            stmt = stmt.where(HorarioORM.periodo_id == periodo_id)
        rows = self._session.scalars(stmt).all()
        return [self._to_horario_entity(h) for h in rows]

    def get_schedule(self, horario_id: int) -> Horario | None:
        h = self._session.scalar(
            select(HorarioORM)
            .where(HorarioORM.id == horario_id)
            .options(selectinload(HorarioORM.periodo))
        )
        return self._to_horario_entity(h) if h is not None else None

    def list_versions(self, horario_id: int) -> list[VersionHorario]:
        stmt = (
            select(VersionHorarioORM)
            .where(VersionHorarioORM.horario_id == horario_id)
            .options(selectinload(VersionHorarioORM.grupos_links))
            .order_by(VersionHorarioORM.numero_version.desc())
        )
        rows = self._session.scalars(stmt).all()
        return [self._to_version_entity(v, include_groups=True) for v in rows]

    def get_version_detailed(self, version_id: int) -> VersionHorario | None:
        v = self._session.scalar(
            select(VersionHorarioORM)
            .where(VersionHorarioORM.id == version_id)
            .options(selectinload(VersionHorarioORM.grupos_links))
        )
        return self._to_version_entity(v, include_groups=True) if v is not None else None

    def delete_schedule(self, horario_id: int) -> None:
        h = self._session.get(HorarioORM, horario_id)
        if h is not None:
            h.version_activa_id = None
            self._session.flush()
            self._session.delete(h)
            self._session.flush()

    def create_manual_group(
        self,
        *,
        periodo_id: int,
        codigo: str,
        nombre: str,
        grupo_codigo: str = "",
        sessions_spec: Sequence[tuple[int, int, int]] = (),
        docente_nombre: str = "",
        ubicacion_nombre: str = "",
        session_details: Sequence[tuple[int, int, int, str, str, str]] | None = None,
    ) -> CandidateGroup:
        """Crea una asignatura/grupo manual (ej. electiva o proyecto de grado) dentro del periodo."""
        clean_code = codigo.strip().upper()
        clean_name = nombre.strip()
        clean_grp = grupo_codigo.strip().upper()
        if not clean_code or not clean_name or not clean_grp:
            raise PersistenceError(
                "El código, el nombre y el grupo de la asignatura son obligatorios."
            )

        asig = self._session.scalar(
            select(AsignaturaORM).where(AsignaturaORM.codigo == clean_code)
        )
        if asig is None:
            asig = AsignaturaORM(
                codigo=clean_code,
                nombre=clean_name,
                estado="ACTIVO",
                es_especial_upc=clean_code in {"UPC08", "UPC09"},
            )
            self._session.add(asig)
            self._session.flush()

        base_grp = (grupo_codigo.strip().upper() or "01-MANUAL")
        canon_code = base_grp
        suffix = 1
        while (
            self._session.scalar(
                select(GrupoORM.id).where(
                    GrupoORM.periodo_id == periodo_id,
                    GrupoORM.asignatura_id == asig.id,
                    GrupoORM.codigo_canonico == canon_code,
                )
            )
            is not None
        ):
            suffix += 1
            canon_code = f"{base_grp}-{suffix}"

        num_match = re.match(r"^(\d+)", canon_code)
        num_grp = num_match.group(1) if num_match else "01"

        grp = GrupoORM(
            periodo_id=periodo_id,
            asignatura_id=int(asig.id),
            numero_grupo=num_grp,
            etiqueta_sede="MANUAL",
            codigo_canonico=canon_code,
            categoria_grupo=GroupCategory.CAMPUS.value,
            disciplina_detectada=None,
            activo_en_ultima_oferta=True,
            es_override_manual=True,
        )
        self._session.add(grp)
        self._session.flush()

        def _get_or_create_location(raw_name: str) -> tuple[UbicacionORM, str]:
            clean_u = raw_name.strip().upper() or "NREF"
            is_nr = clean_u == "NREF"
            found = self._session.scalar(
                select(UbicacionORM).where(UbicacionORM.nombre_canonico == clean_u)
            )
            if found is None:
                found = UbicacionORM(
                    nombre_original=clean_u,
                    nombre_canonico=clean_u,
                    zona_sede=(
                        LocationZone.SIN_RECURSO.value
                        if is_nr
                        else LocationZone.CAMPUS_PRINCIPAL.value
                    ),
                    es_nref=is_nr,
                )
                self._session.add(found)
                self._session.flush()
            return found, clean_u

        def _get_or_create_teacher(raw_id: str, raw_name: str) -> DocenteORM | None:
            clean_id = raw_id.strip()
            clean_n = raw_name.strip()
            if not clean_id and not clean_n:
                return None
            doc_ident = clean_id or (
                f"MAN-{re.sub(r'[^A-Z0-9]+', '_', clean_n.upper()).strip('_')[:24] or 'MANUAL'}"
            )
            found = self._session.scalar(
                select(DocenteORM).where(DocenteORM.identificacion == doc_ident)
            )
            if found is None:
                found = DocenteORM(
                    identificacion=doc_ident,
                    nombre_completo=clean_n or doc_ident,
                    origen_registro="oficial" if clean_id else "manual",
                )
                self._session.add(found)
                self._session.flush()
            return found

        if session_details is not None:
            resolved_sessions = list(session_details)
        else:
            resolved_sessions = [
                (dia, ini_min, fin_min, ubicacion_nombre, "", docente_nombre)
                for (dia, ini_min, fin_min) in sessions_spec
            ]

        for ordinal, (dia, ini_min, fin_min, s_room, s_doc_id, s_doc_name) in enumerate(
            resolved_sessions
        ):
            if not (1 <= dia <= 7 and 0 <= ini_min < fin_min <= 1440):
                continue
            ubi, clean_ubi = _get_or_create_location(s_room or ubicacion_nombre)
            docente_orm = _get_or_create_teacher(s_doc_id, s_doc_name or docente_nombre)
            raw_txt = f"{ini_min // 60:02d}:{ini_min % 60:02d} - {fin_min // 60:02d}:{fin_min % 60:02d}"
            fp = compute_session_fingerprint(
                dia_semana=dia,
                hora_inicio_min=ini_min,
                hora_fin_min=fin_min,
                ubicacion_canonica=clean_ubi,
                fecha_inicio=None,
                fecha_fin=None,
                ordinal=ordinal,
            )
            ses = SesionClaseORM(
                grupo_id=int(grp.id),
                ubicacion_id=int(ubi.id),
                dia_semana=dia,
                hora_inicio_min=ini_min,
                hora_fin_min=fin_min,
                hora_texto_raw=raw_txt,
                fecha_inicio=None,
                fecha_fin=None,
                tiene_ndoc=docente_orm is None,
                session_fingerprint=fp,
                activa_en_ultima_oferta=True,
                reconciliacion_estado="nueva",
                es_override_manual=True,
                fuente_pagina_inicio=0,
                fuente_pagina_fin=0,
                bbox_json="{}",
                texto_crudo=f"MANUAL {clean_code} {canon_code}",
            )
            self._session.add(ses)
            self._session.flush()
            if docente_orm is not None:
                self._session.add(
                    SesionClaseDocenteORM(
                        sesion_clase_id=int(ses.id),
                        docente_id=int(docente_orm.id),
                        es_override_manual=True,
                    )
                )

        self._session.flush()
        loaded = self.load_groups_by_ids([int(grp.id)])
        return loaded[0]

    def ensure_period_for_schedule_import(
        self,
        *,
        periodo_codigo: str,
        programa: str = "",
    ) -> int:
        clean_code = periodo_codigo.strip() or "2026-2"
        existing = self._session.scalar(
            select(PeriodoAcademicoORM).where(PeriodoAcademicoORM.codigo == clean_code)
        )
        if existing is not None:
            return int(existing.id)
        m_code = re.match(r"^(\d{4})-([12])$", clean_code)
        anio = int(m_code.group(1)) if m_code else 2026
        sem = int(m_code.group(2)) if m_code else 2
        has_target = (
            self._session.scalar(
                select(PeriodoAcademicoORM.id).where(PeriodoAcademicoORM.es_objetivo.is_(True))
            )
            is not None
        )
        period = PeriodoAcademicoORM(
            codigo=clean_code,
            anio=anio,
            semestre=sem,
            programa=programa.strip() or "IMPORTADO DESDE PDF",
            pensum="PDF-IMPORT",
            unidad_regional="VALLEDUPAR",
            es_objetivo=not has_target,
            es_historico=False,
        )
        self._session.add(period)
        self._session.flush()
        return int(period.id)

    def delete_manual_group(self, grupo_id: int) -> dict[str, Any]:
        """Elimina permanentemente un grupo/asignatura creado a mano (es_override_manual=True)."""
        grp = self._session.scalar(
            select(GrupoORM)
            .where(GrupoORM.id == grupo_id)
            .options(selectinload(GrupoORM.asignatura))
        )
        if grp is None:
            raise PersistenceError(f"Grupo no encontrado: id={grupo_id}")
        if not grp.es_override_manual:
            raise DomainValidationError(
                "Solo se pueden eliminar permanentemente asignaturas/grupos creados manualmente.",
                code="MANUAL_GROUP_DELETE_FORBIDDEN",
            )

        periodo_id = int(grp.periodo_id)
        asig_id = int(grp.asignatura_id)
        code = grp.asignatura.codigo if grp.asignatura is not None else ""
        name = grp.asignatura.nombre if grp.asignatura is not None else code
        canon = grp.codigo_canonico

        # Desvincular de cualquier VersionHorarioGrupo que lo referencie (solo para grupos manuales)
        self._session.execute(
            delete(VersionHorarioGrupoORM).where(VersionHorarioGrupoORM.grupo_id == grupo_id)
        )
        self._session.delete(grp)
        self._session.flush()

        # Si la asignatura manual quedo sin grupos en ningun periodo, eliminarla tambien
        remaining_groups = self._session.scalar(
            select(func.count(GrupoORM.id)).where(GrupoORM.asignatura_id == asig_id)
        )
        if int(remaining_groups or 0) == 0:
            asig = self._session.get(AsignaturaORM, asig_id)
            if asig is not None:
                self._session.delete(asig)
                self._session.flush()

        return {
            "grupo_id": grupo_id,
            "periodo_id": periodo_id,
            "asignatura_codigo": code,
            "asignatura_nombre": name,
            "codigo_canonico": canon,
        }

    def save_generation_draft(self, periodo_id: int, state: dict[str, Any]) -> None:
        if periodo_id <= 0:
            return
        if self._session.get(PeriodoAcademicoORM, periodo_id) is None:
            return
        serialized = json.dumps(state, ensure_ascii=False)
        existing = self._session.get(BorradorGeneracionHorarioORM, periodo_id)
        if existing is None:
            self._session.add(
                BorradorGeneracionHorarioORM(
                    periodo_id=periodo_id,
                    estado_json=serialized,
                )
            )
        else:
            existing.estado_json = serialized
        self._session.flush()

    def load_generation_draft(self, periodo_id: int) -> dict[str, Any] | None:
        if periodo_id <= 0:
            return None
        row = self._session.get(BorradorGeneracionHorarioORM, periodo_id)
        if row is None:
            return None
        try:
            data = json.loads(row.estado_json or "{}")
            return data if isinstance(data, dict) else None
        except Exception:
            return None

    def delete_generation_draft(self, periodo_id: int) -> None:
        if periodo_id <= 0:
            return
        row = self._session.get(BorradorGeneracionHorarioORM, periodo_id)
        if row is not None:
            self._session.delete(row)
            self._session.flush()
