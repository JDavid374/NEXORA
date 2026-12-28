"""Repositorio SQLAlchemy para el modulo Tasks (SIGA), planes versionados e historial."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, date, datetime
from typing import Any

from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session, selectinload

from nexora.domain.entities.tasks import (
    Actividad,
    AdjuntoActividad,
    EtapaPlan,
    HistorialEstado,
    InstruccionPlan,
    JornadaPlan,
    PlanDesarrollo,
    RegistroTiempoTrabajo,
    SesionTrabajo,
    SubtareaActividad,
    VersionPlan,
)
from nexora.domain.enums.domain_enums import (
    AttachmentStorageMode,
    JourneyStatus,
    PlanGenerationOrigin,
    StateChangeOrigin,
    TaskCategory,
    TaskPriority,
    TaskStatus,
    WorkSessionStatus,
)
from nexora.domain.exceptions.errors import DomainValidationError, PersistenceError
from nexora.infrastructure.persistence.database.orm_models import (
    ActividadORM,
    AdjuntoActividadORM,
    AsignaturaORM,
    EtapaPlanORM,
    EventoCalendarioORM,
    GrupoORM,
    HistorialEstadoORM,
    HorarioORM,
    InstruccionPlanORM,
    JornadaPlanORM,
    PlanDesarrolloORM,
    RegistroTiempoTrabajoORM,
    SesionTrabajoORM,
    SubtareaActividadORM,
    UsuarioORM,
    VersionHorarioGrupoORM,
    VersionPlanORM,
)


def _to_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def _orm_to_version(row: VersionPlanORM) -> VersionPlan:
    etapas = tuple(
        EtapaPlan(
            id=int(e.id),
            version_plan_id=int(e.version_plan_id),
            orden=int(e.orden),
            titulo=str(e.titulo),
            descripcion=str(e.descripcion or ""),
            resultado_esperado=str(e.resultado_esperado or ""),
        )
        for e in sorted(row.etapas, key=lambda x: (x.orden, x.id))
    )
    jornadas: list[JornadaPlan] = []
    for j in sorted(row.jornadas, key=lambda x: (x.orden, x.id)):
        instrs = tuple(
            InstruccionPlan(
                id=int(i.id),
                jornada_id=int(i.jornada_id),
                orden=int(i.orden),
                contenido=str(i.contenido),
                completada=bool(i.completada),
            )
            for i in sorted(j.instrucciones, key=lambda x: (x.orden, x.id))
        )
        sess = tuple(
            SesionTrabajo(
                id=int(s.id),
                jornada_id=int(s.jornada_id),
                evento_calendario_id=(
                    int(s.evento_calendario_id) if s.evento_calendario_id is not None else None
                ),
                inicio_utc=_to_utc(s.inicio_utc),
                fin_utc=_to_utc(s.fin_utc),
                duracion_min=int(s.duracion_min),
                estado=WorkSessionStatus(s.estado),
                tiempo_real_min=int(s.tiempo_real_min),
            )
            for s in sorted(j.sesiones, key=lambda x: (x.inicio_utc, x.id))
        )
        reg_logs = tuple(
            RegistroTiempoTrabajo(
                id=int(r.id),
                actividad_id=int(r.actividad_id),
                minutos=int(r.minutos),
                origen=str(r.origen),
                version_plan_id=(
                    int(r.version_plan_id) if r.version_plan_id is not None else None
                ),
                jornada_id=int(r.jornada_id) if r.jornada_id is not None else None,
                sesion_id=int(r.sesion_id) if r.sesion_id is not None else None,
                registrado_at=_to_utc(r.registrado_at) if r.registrado_at is not None else None,
                nota=str(r.nota or ""),
            )
            for r in sorted(j.registros_tiempo, key=lambda x: (_to_utc(x.registrado_at), x.id))
        )
        jornadas.append(
            JornadaPlan(
                id=int(j.id),
                version_plan_id=int(j.version_plan_id),
                etapa_id=int(j.etapa_id) if j.etapa_id is not None else None,
                orden=int(j.orden),
                titulo=str(j.titulo),
                fecha_sugerida=j.fecha_sugerida,
                duracion_estimada_min=int(j.duracion_estimada_min),
                resultado_esperado=str(j.resultado_esperado or ""),
                estado=JourneyStatus(j.estado),
                notas=str(j.notas or ""),
                completada_at=_to_utc(j.completada_at) if j.completada_at is not None else None,
                tiempo_real_min=int(j.tiempo_real_min),
                instrucciones=instrs,
                sesiones=sess,
                registros_tiempo=reg_logs,
            )
        )
    return VersionPlan(
        id=int(row.id),
        plan_id=int(row.plan_id),
        numero_version=int(row.numero_version),
        version_origen_id=(
            int(row.version_origen_id) if row.version_origen_id is not None else None
        ),
        motivo_cambio=str(row.motivo_cambio or ""),
        margen_aplicado_dias=int(row.margen_aplicado_dias),
        fecha_meta_planificacion=row.fecha_meta_planificacion,
        creado_en=_to_utc(row.creado_en) if row.creado_en is not None else None,
        tiempo_global_aplicado_min=int(row.tiempo_global_aplicado_min or 0),
        etapas=etapas,
        jornadas=tuple(jornadas),
    )


def _orm_to_plan(row: PlanDesarrolloORM) -> PlanDesarrollo:
    versions = tuple(
        _orm_to_version(v)
        for v in sorted(row.versiones, key=lambda x: x.numero_version, reverse=True)
    )
    return PlanDesarrollo(
        id=int(row.id),
        actividad_id=int(row.actividad_id),
        objetivo_general=str(row.objetivo_general or ""),
        version_vigente_id=(
            int(row.version_vigente_id) if row.version_vigente_id is not None else None
        ),
        origen_generacion=PlanGenerationOrigin(row.origen_generacion),
        versiones=versions,
    )


class TasksRepository:
    """Persistencia completa de Actividades, Subtareas, Adjuntos, Planes Versionados e Historial."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def get_default_user_id(self) -> int:
        uid = self._session.scalar(select(UsuarioORM.id).order_by(UsuarioORM.id.asc()).limit(1))
        if uid is None:
            user = UsuarioORM(nombre="Estudiante NEXORA", zona_horaria="America/Bogota")
            self._session.add(user)
            self._session.flush()
            return int(user.id)
        return int(uid)

    def list_subjects_catalog(self) -> list[dict[str, Any]]:
        """Retorna unicamente las asignaturas pertenecientes al horario MATRICULADO vigente."""
        enrolled = self._session.scalar(
            select(HorarioORM)
            .where(
                HorarioORM.tipo_estado == "matriculado",
                HorarioORM.version_activa_id.is_not(None),
            )
            .order_by(HorarioORM.actualizado_en.desc(), HorarioORM.id.desc())
            .limit(1)
        )
        if enrolled is None or enrolled.version_activa_id is None:
            return []

        rows = self._session.scalars(
            select(AsignaturaORM)
            .join(GrupoORM, GrupoORM.asignatura_id == AsignaturaORM.id)
            .join(VersionHorarioGrupoORM, VersionHorarioGrupoORM.grupo_id == GrupoORM.id)
            .where(VersionHorarioGrupoORM.version_horario_id == int(enrolled.version_activa_id))
            .distinct()
            .order_by(AsignaturaORM.codigo.asc())
        ).all()
        return [
            {"id": int(r.id), "codigo": str(r.codigo), "nombre": str(r.nombre)} for r in rows
        ]

    def _activity_query(self) -> Any:
        return select(ActividadORM).options(
            selectinload(ActividadORM.asignatura),
            selectinload(ActividadORM.subtareas),
            selectinload(ActividadORM.adjuntos),
            selectinload(ActividadORM.plan)
            .selectinload(PlanDesarrolloORM.versiones)
            .selectinload(VersionPlanORM.etapas),
            selectinload(ActividadORM.plan)
            .selectinload(PlanDesarrolloORM.versiones)
            .selectinload(VersionPlanORM.jornadas)
            .selectinload(JornadaPlanORM.instrucciones),
            selectinload(ActividadORM.plan)
            .selectinload(PlanDesarrolloORM.versiones)
            .selectinload(VersionPlanORM.jornadas)
            .selectinload(JornadaPlanORM.sesiones),
            selectinload(ActividadORM.plan)
            .selectinload(PlanDesarrolloORM.versiones)
            .selectinload(VersionPlanORM.jornadas)
            .selectinload(JornadaPlanORM.registros_tiempo),
        )

    def _hydrate_activity(self, row: ActividadORM) -> Actividad:
        hist_rows = self._session.scalars(
            select(HistorialEstadoORM)
            .where(
                HistorialEstadoORM.entidad_tipo == "actividad",
                HistorialEstadoORM.entidad_id == row.id,
            )
            .order_by(HistorialEstadoORM.registrado_at.desc(), HistorialEstadoORM.id.desc())
        ).all()
        historial = tuple(
            HistorialEstado(
                id=int(h.id),
                entidad_tipo=str(h.entidad_tipo),
                entidad_id=int(h.entidad_id),
                estado_anterior=str(h.estado_anterior),
                estado_nuevo=str(h.estado_nuevo),
                origen=StateChangeOrigin(h.origen),
                nota=str(h.nota or ""),
                registrado_at=_to_utc(h.registrado_at) if h.registrado_at else None,
            )
            for h in hist_rows
        )
        subtareas = tuple(
            SubtareaActividad(
                id=int(s.id),
                actividad_id=int(s.actividad_id),
                orden=int(s.orden),
                titulo=str(s.titulo),
                completada=bool(s.completada),
            )
            for s in sorted(row.subtareas, key=lambda x: (x.orden, x.id))
        )
        adjuntos = tuple(
            AdjuntoActividad(
                id=int(a.id),
                actividad_id=int(a.actividad_id),
                modo_almacenamiento=AttachmentStorageMode(a.modo_almacenamiento),
                ruta_relativa=str(a.ruta_relativa),
                nombre_original=str(a.nombre_original),
                tamano_bytes=int(a.tamano_bytes),
                sha256=str(a.sha256),
                creado_en=_to_utc(a.creado_en) if a.creado_en else None,
            )
            for a in sorted(row.adjuntos, key=lambda x: x.id)
        )
        time_log_rows = self._session.scalars(
            select(RegistroTiempoTrabajoORM)
            .where(RegistroTiempoTrabajoORM.actividad_id == row.id)
            .order_by(
                RegistroTiempoTrabajoORM.registrado_at.asc(),
                RegistroTiempoTrabajoORM.id.asc(),
            )
        ).all()
        registros_tiempo = tuple(
            RegistroTiempoTrabajo(
                id=int(r.id),
                actividad_id=int(r.actividad_id),
                minutos=int(r.minutos),
                origen=str(r.origen),
                version_plan_id=(
                    int(r.version_plan_id) if r.version_plan_id is not None else None
                ),
                jornada_id=int(r.jornada_id) if r.jornada_id is not None else None,
                sesion_id=int(r.sesion_id) if r.sesion_id is not None else None,
                registrado_at=_to_utc(r.registrado_at) if r.registrado_at else None,
                nota=str(r.nota or ""),
            )
            for r in time_log_rows
        )
        return Actividad(
            id=int(row.id),
            usuario_id=int(row.usuario_id),
            asignatura_id=int(row.asignatura_id) if row.asignatura_id is not None else None,
            asignatura_codigo=row.asignatura.codigo if row.asignatura is not None else None,
            asignatura_nombre=row.asignatura.nombre if row.asignatura is not None else None,
            nombre=str(row.nombre),
            objetivos=str(row.objetivos or ""),
            categoria=TaskCategory(row.categoria),
            prioridad=TaskPriority(row.prioridad),
            estado=TaskStatus(row.estado),
            fecha_entrega=row.fecha_entrega,
            hora_entrega=row.hora_entrega,
            tiempo_estimado_min=int(row.tiempo_estimado_min),
            tiempo_registrado_min=int(row.tiempo_registrado_min),
            notas=str(row.notas or ""),
            duracion_sesion_preferida_min=(
                int(row.duracion_sesion_preferida_min)
                if row.duracion_sesion_preferida_min is not None
                else None
            ),
            confirmacion_cierre_at=(
                _to_utc(row.confirmacion_cierre_at) if row.confirmacion_cierre_at else None
            ),
            creado_en=_to_utc(row.creado_en) if row.creado_en else None,
            actualizado_en=_to_utc(row.actualizado_en) if row.actualizado_en else None,
            subtareas=subtareas,
            adjuntos=adjuntos,
            plan=_orm_to_plan(row.plan) if row.plan is not None else None,
            historial=historial,
            registros_tiempo=registros_tiempo,
        )

    def create_activity(self, activity: Actividad) -> Actividad:
        if not activity.nombre.strip():
            raise DomainValidationError("El nombre de la actividad es obligatorio.")
        if activity.tiempo_estimado_min < 15:
            raise DomainValidationError("El tiempo estimado debe ser de al menos 15 minutos.")
        uid = activity.usuario_id if activity.usuario_id > 0 else self.get_default_user_id()
        row = ActividadORM(
            usuario_id=uid,
            asignatura_id=activity.asignatura_id,
            nombre=activity.nombre.strip(),
            objetivos=activity.objetivos.strip(),
            categoria=activity.categoria.value,
            prioridad=activity.prioridad.value,
            estado=TaskStatus.PENDING.value,
            fecha_entrega=activity.fecha_entrega,
            hora_entrega=activity.hora_entrega,
            tiempo_estimado_min=int(activity.tiempo_estimado_min),
            tiempo_registrado_min=max(0, int(activity.tiempo_registrado_min)),
            notas=activity.notas.strip(),
            duracion_sesion_preferida_min=activity.duracion_sesion_preferida_min,
        )
        self._session.add(row)
        self._session.flush()
        self.add_state_history(
            entidad_tipo="actividad",
            entidad_id=int(row.id),
            estado_anterior="creada",
            estado_nuevo=TaskStatus.PENDING.value,
            origen=StateChangeOrigin.MANUAL,
            nota="Actividad registrada",
        )
        created = self.get_activity(int(row.id))
        assert created is not None
        return created

    def update_activity(self, activity: Actividad) -> Actividad:
        if activity.id is None:
            raise DomainValidationError("Se requiere el ID de la actividad para actualizarla.")
        if not activity.nombre.strip():
            raise DomainValidationError("El nombre de la actividad es obligatorio.")
        row = self._session.get(ActividadORM, int(activity.id))
        if row is None:
            raise PersistenceError(f"Actividad #{activity.id} no encontrada.")
        row.asignatura_id = activity.asignatura_id
        row.nombre = activity.nombre.strip()
        row.objetivos = activity.objetivos.strip()
        row.categoria = activity.categoria.value
        row.prioridad = activity.prioridad.value
        row.fecha_entrega = activity.fecha_entrega
        row.hora_entrega = activity.hora_entrega
        row.tiempo_estimado_min = max(15, int(activity.tiempo_estimado_min))
        row.notas = activity.notas.strip()
        row.duracion_sesion_preferida_min = activity.duracion_sesion_preferida_min
        self._session.flush()
        updated = self.get_activity(int(row.id))
        assert updated is not None
        return updated

    def get_activity(self, activity_id: int) -> Actividad | None:
        row = self._session.scalar(
            self._activity_query().where(ActividadORM.id == int(activity_id))
        )
        return self._hydrate_activity(row) if row is not None else None

    def list_activities(self, *, usuario_id: int | None = None) -> list[Actividad]:
        uid = usuario_id if usuario_id is not None else self.get_default_user_id()
        rows = self._session.scalars(
            self._activity_query()
            .where(ActividadORM.usuario_id == uid)
            .order_by(ActividadORM.fecha_entrega.asc(), ActividadORM.id.desc())
        ).all()
        return [self._hydrate_activity(r) for r in rows]

    def delete_activity(self, activity_id: int) -> bool:
        row = self._session.scalar(
            self._activity_query().where(ActividadORM.id == int(activity_id))
        )
        if row is None:
            return False

        # Limpiar eventos de calendario asociados a sesiones de trabajo y entrega de esta actividad
        cal_ids: set[int] = set()
        if row.plan is not None:
            self._session.execute(
                update(PlanDesarrolloORM)
                .where(PlanDesarrolloORM.id == row.plan.id)
                .values(version_vigente_id=None)
            )
            for ver in row.plan.versiones:
                for j in ver.jornadas:
                    for s in j.sesiones:
                        if s.evento_calendario_id is not None:
                            cal_ids.add(int(s.evento_calendario_id))
        self._session.execute(
            delete(EventoCalendarioORM).where(
                EventoCalendarioORM.tipo_evento == "entrega",
                EventoCalendarioORM.referencia_entidad_id == int(activity_id),
            )
        )
        self._session.execute(
            delete(HistorialEstadoORM).where(
                HistorialEstadoORM.entidad_tipo == "actividad",
                HistorialEstadoORM.entidad_id == int(activity_id),
            )
        )
        # Eliminar primero la actividad (cascada sobre plan/versiones/jornadas/sesiones)
        # para respetar ON DELETE RESTRICT en sesiones_trabajo.evento_calendario_id (A5-01)
        self._session.delete(row)
        self._session.flush()
        if cal_ids:
            self._session.execute(
                delete(EventoCalendarioORM).where(EventoCalendarioORM.id.in_(cal_ids))
            )
            self._session.flush()
        return True

    def set_activity_status(
        self,
        activity_id: int,
        new_status: TaskStatus,
        *,
        origin: StateChangeOrigin = StateChangeOrigin.MANUAL,
        nota: str = "",
        confirmed_close: bool = False,
    ) -> Actividad:
        row = self._session.get(ActividadORM, int(activity_id))
        if row is None:
            raise PersistenceError(f"Actividad #{activity_id} no encontrada.")
        prev_status = str(row.estado)
        if new_status == TaskStatus.COMPLETED and not confirmed_close:
            raise DomainValidationError(
                "Marcar una actividad como Finalizado requiere confirmación explícita del usuario."
            )
        if prev_status == new_status.value:
            loaded = self.get_activity(int(row.id))
            assert loaded is not None
            return loaded

        row.estado = new_status.value
        if new_status == TaskStatus.COMPLETED:
            row.confirmacion_cierre_at = datetime.now(UTC)
        elif prev_status == TaskStatus.COMPLETED.value:
            row.confirmacion_cierre_at = None
        self._session.flush()

        self.add_state_history(
            entidad_tipo="actividad",
            entidad_id=int(row.id),
            estado_anterior=prev_status,
            estado_nuevo=new_status.value,
            origen=origin,
            nota=nota,
        )
        loaded = self.get_activity(int(row.id))
        assert loaded is not None
        return loaded

    def _assert_version_is_current(
        self,
        version_row: VersionPlanORM,
        action_label: str,
    ) -> None:
        plan_row = version_row.plan
        if plan_row is None:
            plan_row = self._session.get(PlanDesarrolloORM, int(version_row.plan_id))
        if plan_row is None or int(plan_row.version_vigente_id or -1) != int(version_row.id):
            raise DomainValidationError(
                f"Operación denegada: no se puede {action_label} sobre la versión histórica "
                f"v{int(version_row.numero_version)}. Solo la versión vigente del plan es editable."
            )

    def _credit_session_real_time(
        self,
        jrow: JornadaPlanORM,
        delta: int,
        *,
        reference_now_utc: datetime | None = None,
        nota: str = "",
    ) -> None:
        """Distribuye tiempo real SOLO en sesiones ya iniciadas/pasadas y registra excedentes sin intervalos sinteticos (A5-04).

        - Nunca asigna tiempo ejecutado a sesiones futuras (`inicio_utc > now_utc`).
        - Nunca inventa intervalos `inicio_utc..fin_utc` ni fusiona registros independientes.
        - Conserva cada bloque de trabajo en `RegistroTiempoTrabajoORM` con timestamp real.
        """
        remaining = int(delta)
        if remaining <= 0:
            return

        now_utc = _to_utc(reference_now_utc) if reference_now_utc is not None else datetime.now(UTC)
        actividad_id = int(jrow.version_plan.plan.actividad_id)

        # 1. Solo sesiones programadas en calendario que ya iniciaron (`inicio_utc <= now_utc`)
        eligible_sessions = sorted(
            [
                s
                for s in jrow.sesiones
                if s.evento_calendario_id is not None
                and s.estado
                in (
                    WorkSessionStatus.PROGRAMADA.value,
                    WorkSessionStatus.EN_CURSO.value,
                    WorkSessionStatus.COMPLETADA.value,
                )
                and _to_utc(s.inicio_utc) <= now_utc
            ],
            key=lambda s: (_to_utc(s.inicio_utc), int(s.id or 0)),
        )
        for s in eligible_sessions:
            if remaining <= 0:
                break
            capacity = max(0, int(s.duracion_min) - int(s.tiempo_real_min))
            if capacity <= 0:
                continue
            alloc = min(remaining, capacity)
            s.tiempo_real_min = int(s.tiempo_real_min) + alloc
            self._session.add(
                RegistroTiempoTrabajoORM(
                    actividad_id=actividad_id,
                    version_plan_id=int(jrow.version_plan_id),
                    jornada_id=int(jrow.id),
                    sesion_id=int(s.id),
                    minutos=alloc,
                    origen="sesion_calendario",
                    registrado_at=now_utc,
                    nota=nota.strip(),
                )
            )
            remaining -= alloc

        # 2. Cualquier tiempo que no corresponda a sesiones pasadas/en curso se guarda como
        # registro independiente de trabajo fuera de calendario (sin crear SesionTrabajo sintetica)
        if remaining > 0:
            self._session.add(
                RegistroTiempoTrabajoORM(
                    actividad_id=actividad_id,
                    version_plan_id=int(jrow.version_plan_id),
                    jornada_id=int(jrow.id),
                    sesion_id=None,
                    minutos=remaining,
                    origen="fuera_calendario",
                    registrado_at=now_utc,
                    nota=nota.strip() or "Trabajo fuera de sesiones programadas",
                )
            )

    def add_logged_time(
        self,
        activity_id: int,
        minutes_delta: int,
        *,
        jornada_id: int | None = None,
        reference_now_utc: datetime | None = None,
        nota: str = "",
        record_global_log: bool = True,
    ) -> Actividad:
        delta = int(minutes_delta)
        if delta <= 0:
            raise DomainValidationError("El tiempo a registrar debe ser mayor a 0 minutos.")
        row = self._session.get(ActividadORM, int(activity_id))
        if row is None:
            raise PersistenceError(f"Actividad #{activity_id} no encontrada.")
        now_utc = _to_utc(reference_now_utc) if reference_now_utc is not None else datetime.now(UTC)
        if jornada_id is not None:
            jrow = self._session.scalar(
                select(JornadaPlanORM)
                .where(JornadaPlanORM.id == int(jornada_id))
                .options(
                    selectinload(JornadaPlanORM.sesiones),
                    selectinload(JornadaPlanORM.version_plan).selectinload(VersionPlanORM.plan),
                )
            )
            if jrow is None:
                raise PersistenceError(f"Jornada #{jornada_id} no encontrada.")
            if int(jrow.version_plan.plan.actividad_id) != int(activity_id):
                raise DomainValidationError(
                    f"La jornada #{jornada_id} no pertenece a la actividad #{activity_id}."
                )
            self._assert_version_is_current(jrow.version_plan, "registrar tiempo")
            jrow.tiempo_real_min = int(jrow.tiempo_real_min) + delta
            self._credit_session_real_time(
                jrow,
                delta,
                reference_now_utc=now_utc,
                nota=nota,
            )
        elif record_global_log:
            # A5-02: Registro global sin asignar arbitrariamente a ninguna jornada
            self._session.add(
                RegistroTiempoTrabajoORM(
                    actividad_id=int(activity_id),
                    version_plan_id=None,
                    jornada_id=None,
                    sesion_id=None,
                    minutos=delta,
                    origen="global_actividad",
                    registrado_at=now_utc,
                    nota=nota.strip() or "Registro global en actividad",
                )
            )
        row.tiempo_registrado_min = int(row.tiempo_registrado_min) + delta
        self._session.flush()
        loaded = self.get_activity(int(row.id))
        assert loaded is not None
        return loaded

    def add_subtask(self, actividad_id: int, titulo: str) -> SubtareaActividad:
        clean = titulo.strip()
        if not clean:
            raise DomainValidationError("El título de la subtarea no puede estar vacío.")
        existing_count = len(
            self._session.scalars(
                select(SubtareaActividadORM.id).where(
                    SubtareaActividadORM.actividad_id == int(actividad_id)
                )
            ).all()
        )
        row = SubtareaActividadORM(
            actividad_id=int(actividad_id),
            orden=existing_count + 1,
            titulo=clean,
            completada=False,
        )
        self._session.add(row)
        self._session.flush()
        return SubtareaActividad(
            id=int(row.id),
            actividad_id=int(row.actividad_id),
            orden=int(row.orden),
            titulo=str(row.titulo),
            completada=bool(row.completada),
        )

    def toggle_subtask(self, subtask_id: int, completada: bool) -> SubtareaActividad:
        row = self._session.get(SubtareaActividadORM, int(subtask_id))
        if row is None:
            raise PersistenceError(f"Subtarea #{subtask_id} no encontrada.")
        row.completada = bool(completada)
        self._session.flush()
        return SubtareaActividad(
            id=int(row.id),
            actividad_id=int(row.actividad_id),
            orden=int(row.orden),
            titulo=str(row.titulo),
            completada=bool(row.completada),
        )

    def delete_subtask(self, subtask_id: int) -> bool:
        res = self._session.execute(
            delete(SubtareaActividadORM).where(SubtareaActividadORM.id == int(subtask_id))
        )
        self._session.flush()
        return bool(getattr(res, "rowcount", 0))

    def add_attachment(self, attachment: AdjuntoActividad) -> AdjuntoActividad:
        row = AdjuntoActividadORM(
            actividad_id=int(attachment.actividad_id),
            modo_almacenamiento=attachment.modo_almacenamiento.value,
            ruta_relativa=attachment.ruta_relativa,
            nombre_original=attachment.nombre_original,
            tamano_bytes=int(attachment.tamano_bytes),
            sha256=attachment.sha256,
        )
        self._session.add(row)
        self._session.flush()
        return AdjuntoActividad(
            id=int(row.id),
            actividad_id=int(row.actividad_id),
            modo_almacenamiento=AttachmentStorageMode(row.modo_almacenamiento),
            ruta_relativa=str(row.ruta_relativa),
            nombre_original=str(row.nombre_original),
            tamano_bytes=int(row.tamano_bytes),
            sha256=str(row.sha256),
            creado_en=_to_utc(row.creado_en) if row.creado_en else None,
        )

    def delete_attachment(self, attachment_id: int) -> AdjuntoActividad | None:
        row = self._session.get(AdjuntoActividadORM, int(attachment_id))
        if row is None:
            return None
        dto = AdjuntoActividad(
            id=int(row.id),
            actividad_id=int(row.actividad_id),
            modo_almacenamiento=AttachmentStorageMode(row.modo_almacenamiento),
            ruta_relativa=str(row.ruta_relativa),
            nombre_original=str(row.nombre_original),
            tamano_bytes=int(row.tamano_bytes),
            sha256=str(row.sha256),
            creado_en=_to_utc(row.creado_en) if row.creado_en else None,
        )
        self._session.delete(row)
        self._session.flush()
        return dto

    def create_or_add_plan_version(
        self,
        *,
        actividad_id: int,
        objetivo_general: str,
        origen_generacion: PlanGenerationOrigin,
        motivo_cambio: str,
        margen_aplicado_dias: int,
        fecha_meta_planificacion: date,
        version_origen_id: int | None,
        stages_payload: Sequence[dict[str, Any]],
        journeys_payload: Sequence[dict[str, Any]],
        tiempo_global_aplicado_min: int = 0,
    ) -> tuple[PlanDesarrollo, VersionPlan]:
        plan_row = self._session.scalar(
            select(PlanDesarrolloORM)
            .where(PlanDesarrolloORM.actividad_id == int(actividad_id))
            .options(selectinload(PlanDesarrolloORM.versiones))
        )
        if plan_row is None:
            plan_row = PlanDesarrolloORM(
                actividad_id=int(actividad_id),
                objetivo_general=objetivo_general.strip(),
                origen_generacion=origen_generacion.value,
            )
            self._session.add(plan_row)
            self._session.flush()
            next_num = 1
        else:
            if objetivo_general.strip():
                plan_row.objetivo_general = objetivo_general.strip()
            existing_nums = [int(v.numero_version) for v in plan_row.versiones]
            next_num = (max(existing_nums) + 1) if existing_nums else 1

        ver_row = VersionPlanORM(
            plan_id=int(plan_row.id),
            numero_version=next_num,
            version_origen_id=version_origen_id,
            motivo_cambio=motivo_cambio.strip() or f"Versión v{next_num}",
            margen_aplicado_dias=max(0, int(margen_aplicado_dias)),
            fecha_meta_planificacion=fecha_meta_planificacion,
            tiempo_global_aplicado_min=max(0, int(tiempo_global_aplicado_min)),
        )
        self._session.add(ver_row)
        self._session.flush()

        stage_id_by_order: dict[int, int] = {}
        for st in stages_payload:
            s_row = EtapaPlanORM(
                version_plan_id=int(ver_row.id),
                orden=int(st["orden"]),
                titulo=str(st["titulo"]),
                descripcion=str(st.get("descripcion", "")),
                resultado_esperado=str(st.get("resultado_esperado", "")),
            )
            self._session.add(s_row)
            self._session.flush()
            stage_id_by_order[int(st["orden"])] = int(s_row.id)

        for j in journeys_payload:
            etapa_ord = j.get("etapa_orden")
            etapa_id = stage_id_by_order.get(int(etapa_ord)) if etapa_ord is not None else None
            j_row = JornadaPlanORM(
                version_plan_id=int(ver_row.id),
                etapa_id=etapa_id,
                orden=int(j["orden"]),
                titulo=str(j["titulo"]),
                fecha_sugerida=j.get("fecha_sugerida"),
                duracion_estimada_min=max(15, int(j["duracion_estimada_min"])),
                resultado_esperado=str(j.get("resultado_esperado", "")),
                estado=str(j.get("estado", JourneyStatus.PENDIENTE.value)),
                notas=str(j.get("notas", "")),
                completada_at=j.get("completada_at"),
                tiempo_real_min=max(0, int(j.get("tiempo_real_min", 0))),
            )
            self._session.add(j_row)
            self._session.flush()

            for idx_i, ins in enumerate(j.get("instrucciones", ()), start=1):
                if isinstance(ins, dict):
                    contenido = str(ins["contenido"])
                    completada = bool(ins.get("completada", False))
                else:
                    contenido = str(ins)
                    completada = False
                self._session.add(
                    InstruccionPlanORM(
                        jornada_id=int(j_row.id),
                        orden=idx_i,
                        contenido=contenido,
                        completada=completada,
                    )
                )

            for ses in j.get("sesiones", ()):
                self._session.add(
                    SesionTrabajoORM(
                        jornada_id=int(j_row.id),
                        evento_calendario_id=ses.get("evento_calendario_id"),
                        inicio_utc=_to_utc(ses["inicio_utc"]),
                        fin_utc=_to_utc(ses["fin_utc"]),
                        duracion_min=max(15, int(ses["duracion_min"])),
                        estado=str(ses.get("estado", WorkSessionStatus.PROGRAMADA.value)),
                        tiempo_real_min=max(0, int(ses.get("tiempo_real_min", 0))),
                    )
                )

            for rlog in j.get("registros_tiempo", ()):
                mins = int(rlog.get("minutos", 0))
                if mins <= 0:
                    continue
                self._session.add(
                    RegistroTiempoTrabajoORM(
                        actividad_id=int(actividad_id),
                        version_plan_id=int(ver_row.id),
                        jornada_id=int(j_row.id),
                        sesion_id=None,
                        minutos=mins,
                        origen=str(rlog.get("origen", "fuera_calendario")),
                        registrado_at=(
                            _to_utc(rlog["registrado_at"])
                            if rlog.get("registrado_at") is not None
                            else datetime.now(UTC)
                        ),
                        nota=str(rlog.get("nota", "")),
                    )
                )

        plan_row.version_vigente_id = int(ver_row.id)
        self._session.flush()

        # Recargar hidratado (populate_existing=True refresca la coleccion versiones en el identity map)
        reloaded_plan = self._session.scalar(
            select(PlanDesarrolloORM)
            .where(PlanDesarrolloORM.id == plan_row.id)
            .options(
                selectinload(PlanDesarrolloORM.versiones).selectinload(VersionPlanORM.etapas),
                selectinload(PlanDesarrolloORM.versiones)
                .selectinload(VersionPlanORM.jornadas)
                .selectinload(JornadaPlanORM.instrucciones),
                selectinload(PlanDesarrolloORM.versiones)
                .selectinload(VersionPlanORM.jornadas)
                .selectinload(JornadaPlanORM.sesiones),
                selectinload(PlanDesarrolloORM.versiones)
                .selectinload(VersionPlanORM.jornadas)
                .selectinload(JornadaPlanORM.registros_tiempo),
            )
            .execution_options(populate_existing=True)
        )
        assert reloaded_plan is not None
        plan_dto = _orm_to_plan(reloaded_plan)
        ver_dto = next(v for v in plan_dto.versiones if v.id == int(ver_row.id))
        return plan_dto, ver_dto

    def get_plan_version(self, version_id: int) -> VersionPlan | None:
        row = self._session.scalar(
            select(VersionPlanORM)
            .where(VersionPlanORM.id == int(version_id))
            .options(
                selectinload(VersionPlanORM.etapas),
                selectinload(VersionPlanORM.jornadas).selectinload(JornadaPlanORM.instrucciones),
                selectinload(VersionPlanORM.jornadas).selectinload(JornadaPlanORM.sesiones),
                selectinload(VersionPlanORM.jornadas).selectinload(JornadaPlanORM.registros_tiempo),
            )
        )
        return _orm_to_version(row) if row is not None else None

    def toggle_instruction(
        self,
        instruction_id: int,
        completada: bool,
    ) -> tuple[InstruccionPlan, int, int]:
        row = self._session.scalar(
            select(InstruccionPlanORM)
            .where(InstruccionPlanORM.id == int(instruction_id))
            .options(
                selectinload(InstruccionPlanORM.jornada)
                .selectinload(JornadaPlanORM.version_plan)
                .selectinload(VersionPlanORM.plan)
            )
        )
        if row is None:
            raise PersistenceError(f"Instrucción #{instruction_id} no encontrada.")
        self._assert_version_is_current(row.jornada.version_plan, "modificar instrucciones")
        row.completada = bool(completada)
        jornada_id = int(row.jornada_id)
        actividad_id = int(row.jornada.version_plan.plan.actividad_id)
        self._session.flush()
        return (
            InstruccionPlan(
                id=int(row.id),
                jornada_id=jornada_id,
                orden=int(row.orden),
                contenido=str(row.contenido),
                completada=bool(row.completada),
            ),
            jornada_id,
            actividad_id,
        )

    def get_journey_instruction_summary(
        self,
        jornada_id: int,
    ) -> tuple[int, int, str, int, str]:
        """Consulta ligera de conteo de instrucciones y estados de jornada/actividad sin hidratar todo el plan."""
        jrow = self._session.scalar(
            select(JornadaPlanORM)
            .where(JornadaPlanORM.id == int(jornada_id))
            .options(
                selectinload(JornadaPlanORM.instrucciones),
                selectinload(JornadaPlanORM.version_plan)
                .selectinload(VersionPlanORM.plan)
                .selectinload(PlanDesarrolloORM.actividad),
            )
        )
        if jrow is None:
            raise PersistenceError(f"Jornada #{jornada_id} no encontrada.")
        total_ins = len(jrow.instrucciones)
        done_ins = sum(1 for i in jrow.instrucciones if i.completada)
        act_row = jrow.version_plan.plan.actividad
        return (
            total_ins,
            done_ins,
            str(jrow.estado),
            int(act_row.id),
            str(act_row.estado),
        )

    def toggle_all_journey_instructions(
        self,
        jornada_id: int,
        completada: bool,
    ) -> tuple[int, int, str, int, str]:
        """Marca o desmarca en lote todas las instrucciones de una jornada en una sola operacion."""
        jrow = self._session.scalar(
            select(JornadaPlanORM)
            .where(JornadaPlanORM.id == int(jornada_id))
            .options(
                selectinload(JornadaPlanORM.instrucciones),
                selectinload(JornadaPlanORM.version_plan)
                .selectinload(VersionPlanORM.plan)
                .selectinload(PlanDesarrolloORM.actividad),
            )
        )
        if jrow is None:
            raise PersistenceError(f"Jornada #{jornada_id} no encontrada.")
        self._assert_version_is_current(jrow.version_plan, "modificar instrucciones")
        target = bool(completada)
        for ins in jrow.instrucciones:
            ins.completada = target
        self._session.flush()
        total_ins = len(jrow.instrucciones)
        done_ins = total_ins if target else 0
        act_row = jrow.version_plan.plan.actividad
        return (
            total_ins,
            done_ins,
            str(jrow.estado),
            int(act_row.id),
            str(act_row.estado),
        )

    def add_stage(
        self,
        actividad_id: int,
        titulo: str,
        *,
        descripcion: str = "",
        resultado_esperado: str = "",
    ) -> EtapaPlan:
        clean_title = titulo.strip()
        if not clean_title:
            raise DomainValidationError("El título de la etapa no puede estar vacío.")
        plan_row = self._session.scalar(
            select(PlanDesarrolloORM)
            .where(PlanDesarrolloORM.actividad_id == int(actividad_id))
            .options(selectinload(PlanDesarrolloORM.versiones).selectinload(VersionPlanORM.etapas))
        )
        if plan_row is None or plan_row.version_vigente_id is None:
            raise PersistenceError("La actividad no tiene un plan de desarrollo vigente.")
        cur_ver = next(
            (v for v in plan_row.versiones if int(v.id) == int(plan_row.version_vigente_id)),
            None,
        )
        if cur_ver is None:
            raise PersistenceError("Versión vigente del plan no encontrada.")
        self._assert_version_is_current(cur_ver, "añadir etapas")
        next_ord = max((int(e.orden) for e in cur_ver.etapas), default=0) + 1
        s_row = EtapaPlanORM(
            version_plan_id=int(cur_ver.id),
            orden=next_ord,
            titulo=clean_title[:200],
            descripcion=descripcion.strip(),
            resultado_esperado=resultado_esperado.strip(),
        )
        self._session.add(s_row)
        self._session.flush()
        return EtapaPlan(
            id=int(s_row.id),
            version_plan_id=int(s_row.version_plan_id),
            orden=int(s_row.orden),
            titulo=str(s_row.titulo),
            descripcion=str(s_row.descripcion),
            resultado_esperado=str(s_row.resultado_esperado),
        )

    def update_stage(
        self,
        stage_id: int,
        titulo: str,
        *,
        descripcion: str | None = None,
        resultado_esperado: str | None = None,
    ) -> tuple[EtapaPlan, int]:
        clean_title = titulo.strip()
        if not clean_title:
            raise DomainValidationError("El título de la etapa no puede estar vacío.")
        row = self._session.scalar(
            select(EtapaPlanORM)
            .where(EtapaPlanORM.id == int(stage_id))
            .options(selectinload(EtapaPlanORM.version_plan).selectinload(VersionPlanORM.plan))
        )
        if row is None:
            raise PersistenceError(f"Etapa #{stage_id} no encontrada.")
        self._assert_version_is_current(row.version_plan, "editar etapas")
        row.titulo = clean_title[:200]
        if descripcion is not None:
            row.descripcion = descripcion.strip()
        if resultado_esperado is not None:
            row.resultado_esperado = resultado_esperado.strip()
        actividad_id = int(row.version_plan.plan.actividad_id)
        self._session.flush()
        return (
            EtapaPlan(
                id=int(row.id),
                version_plan_id=int(row.version_plan_id),
                orden=int(row.orden),
                titulo=str(row.titulo),
                descripcion=str(row.descripcion),
                resultado_esperado=str(row.resultado_esperado),
            ),
            actividad_id,
        )

    def delete_stage(
        self,
        stage_id: int,
        *,
        reassign_to_stage_id: int | None = None,
    ) -> tuple[bool, int]:
        row = self._session.scalar(
            select(EtapaPlanORM)
            .where(EtapaPlanORM.id == int(stage_id))
            .options(selectinload(EtapaPlanORM.version_plan).selectinload(VersionPlanORM.plan))
        )
        if row is None:
            raise PersistenceError(f"Etapa #{stage_id} no encontrada.")
        self._assert_version_is_current(row.version_plan, "eliminar etapas")
        actividad_id = int(row.version_plan.plan.actividad_id)

        linked_journeys = self._session.scalars(
            select(JornadaPlanORM).where(JornadaPlanORM.etapa_id == int(stage_id))
        ).all()
        if linked_journeys:
            if reassign_to_stage_id is None:
                raise DomainValidationError(
                    f"No se puede eliminar la etapa '{row.titulo}' porque tiene "
                    f"{len(linked_journeys)} jornada(s) asociada(s). Reasígnalas primero a otra etapa."
                )
            if int(reassign_to_stage_id) == int(stage_id):
                raise DomainValidationError(
                    "La etapa de destino para reasignar jornadas debe ser distinta a la etapa a eliminar."
                )
            target_stage = self._session.get(EtapaPlanORM, int(reassign_to_stage_id))
            if target_stage is None or int(target_stage.version_plan_id) != int(row.version_plan_id):
                raise DomainValidationError(
                    "La etapa de destino para reasignar jornadas no pertenece a la versión vigente."
                )
            self._session.execute(
                update(JornadaPlanORM)
                .where(JornadaPlanORM.etapa_id == int(stage_id))
                .values(etapa_id=int(reassign_to_stage_id))
            )

        self._session.delete(row)
        self._session.flush()
        return True, actividad_id

    def add_instruction(
        self,
        jornada_id: int,
        contenido: str,
    ) -> tuple[InstruccionPlan, int]:
        clean = contenido.strip()
        if not clean:
            raise DomainValidationError("El contenido de la instrucción no puede estar vacío.")
        jrow = self._session.scalar(
            select(JornadaPlanORM)
            .where(JornadaPlanORM.id == int(jornada_id))
            .options(
                selectinload(JornadaPlanORM.instrucciones),
                selectinload(JornadaPlanORM.version_plan).selectinload(VersionPlanORM.plan),
            )
        )
        if jrow is None:
            raise PersistenceError(f"Jornada #{jornada_id} no encontrada.")
        self._assert_version_is_current(jrow.version_plan, "añadir instrucciones")
        next_ord = max((int(i.orden) for i in jrow.instrucciones), default=0) + 1
        i_row = InstruccionPlanORM(
            jornada_id=int(jrow.id),
            orden=next_ord,
            contenido=clean,
            completada=False,
        )
        self._session.add(i_row)
        self._session.flush()
        actividad_id = int(jrow.version_plan.plan.actividad_id)
        return (
            InstruccionPlan(
                id=int(i_row.id),
                jornada_id=int(jrow.id),
                orden=int(i_row.orden),
                contenido=str(i_row.contenido),
                completada=False,
            ),
            actividad_id,
        )

    def update_instruction(
        self,
        instruction_id: int,
        contenido: str,
    ) -> tuple[InstruccionPlan, int]:
        clean = contenido.strip()
        if not clean:
            raise DomainValidationError("El contenido de la instrucción no puede estar vacío.")
        row = self._session.scalar(
            select(InstruccionPlanORM)
            .where(InstruccionPlanORM.id == int(instruction_id))
            .options(
                selectinload(InstruccionPlanORM.jornada)
                .selectinload(JornadaPlanORM.version_plan)
                .selectinload(VersionPlanORM.plan)
            )
        )
        if row is None:
            raise PersistenceError(f"Instrucción #{instruction_id} no encontrada.")
        self._assert_version_is_current(row.jornada.version_plan, "editar instrucciones")
        row.contenido = clean
        actividad_id = int(row.jornada.version_plan.plan.actividad_id)
        self._session.flush()
        return (
            InstruccionPlan(
                id=int(row.id),
                jornada_id=int(row.jornada_id),
                orden=int(row.orden),
                contenido=str(row.contenido),
                completada=bool(row.completada),
            ),
            actividad_id,
        )

    def delete_instruction(self, instruction_id: int) -> tuple[bool, int]:
        row = self._session.scalar(
            select(InstruccionPlanORM)
            .where(InstruccionPlanORM.id == int(instruction_id))
            .options(
                selectinload(InstruccionPlanORM.jornada)
                .selectinload(JornadaPlanORM.version_plan)
                .selectinload(VersionPlanORM.plan)
            )
        )
        if row is None:
            raise PersistenceError(f"Instrucción #{instruction_id} no encontrada.")
        self._assert_version_is_current(row.jornada.version_plan, "eliminar instrucciones")
        actividad_id = int(row.jornada.version_plan.plan.actividad_id)
        self._session.delete(row)
        self._session.flush()
        return True, actividad_id

    def update_journey_state(
        self,
        jornada_id: int,
        estado: JourneyStatus,
        *,
        notas: str | None = None,
        tiempo_real_delta_min: int = 0,
        origin: StateChangeOrigin = StateChangeOrigin.MANUAL,
    ) -> tuple[JornadaPlan, int]:
        row = self._session.scalar(
            select(JornadaPlanORM)
            .where(JornadaPlanORM.id == int(jornada_id))
            .options(
                selectinload(JornadaPlanORM.instrucciones),
                selectinload(JornadaPlanORM.sesiones),
                selectinload(JornadaPlanORM.version_plan).selectinload(VersionPlanORM.plan),
            )
        )
        if row is None:
            raise PersistenceError(f"Jornada #{jornada_id} no encontrada.")
        self._assert_version_is_current(row.version_plan, "actualizar jornadas")
        prev_state = str(row.estado)
        row.estado = estado.value
        if notas is not None:
            row.notas = notas.strip()
        if tiempo_real_delta_min > 0:
            row.tiempo_real_min = int(row.tiempo_real_min) + int(tiempo_real_delta_min)
            self._credit_session_real_time(row, int(tiempo_real_delta_min))
        if estado == JourneyStatus.COMPLETADA and row.completada_at is None:
            row.completada_at = datetime.now(UTC)
            # Solo actualizar estado de sesiones programadas sin inventar tiempo real desde el estimado
            for s in row.sesiones:
                if s.estado in (WorkSessionStatus.PROGRAMADA.value, WorkSessionStatus.EN_CURSO.value):
                    s.estado = WorkSessionStatus.COMPLETADA.value
        elif estado != JourneyStatus.COMPLETADA:
            row.completada_at = None

        actividad_id = int(row.version_plan.plan.actividad_id)
        if tiempo_real_delta_min > 0:
            act_row = self._session.get(ActividadORM, actividad_id)
            if act_row is not None:
                act_row.tiempo_registrado_min = int(act_row.tiempo_registrado_min) + int(
                    tiempo_real_delta_min
                )

        self._session.flush()
        if prev_state != estado.value:
            self.add_state_history(
                entidad_tipo="jornada",
                entidad_id=int(row.id),
                estado_anterior=prev_state,
                estado_nuevo=estado.value,
                origen=origin,
                nota=f"Jornada '{row.titulo}'",
            )
        ver = self.get_plan_version(int(row.version_plan_id))
        assert ver is not None
        j_dto = next(j for j in ver.jornadas if j.id == int(row.id))
        return j_dto, actividad_id

    def mark_session_status(
        self,
        session_id: int,
        estado: WorkSessionStatus,
        *,
        unlink_calendar_event: bool = False,
    ) -> int | None:
        row = self._session.scalar(
            select(SesionTrabajoORM)
            .where(SesionTrabajoORM.id == int(session_id))
            .options(
                selectinload(SesionTrabajoORM.jornada)
                .selectinload(JornadaPlanORM.version_plan)
                .selectinload(VersionPlanORM.plan)
            )
        )
        if row is None:
            return None
        self._assert_version_is_current(row.jornada.version_plan, "modificar sesiones")
        cal_id = int(row.evento_calendario_id) if row.evento_calendario_id is not None else None
        row.estado = estado.value
        if unlink_calendar_event:
            row.evento_calendario_id = None
        self._session.flush()
        return cal_id

    def add_state_history(
        self,
        *,
        entidad_tipo: str,
        entidad_id: int,
        estado_anterior: str,
        estado_nuevo: str,
        origen: StateChangeOrigin = StateChangeOrigin.MANUAL,
        nota: str = "",
    ) -> HistorialEstado:
        row = HistorialEstadoORM(
            entidad_tipo=entidad_tipo,
            entidad_id=int(entidad_id),
            estado_anterior=estado_anterior,
            estado_nuevo=estado_nuevo,
            origen=origen.value,
            nota=nota.strip(),
        )
        self._session.add(row)
        self._session.flush()
        return HistorialEstado(
            id=int(row.id),
            entidad_tipo=str(row.entidad_tipo),
            entidad_id=int(row.entidad_id),
            estado_anterior=str(row.estado_anterior),
            estado_nuevo=str(row.estado_nuevo),
            origen=StateChangeOrigin(row.origen),
            nota=str(row.nota or ""),
            registrado_at=_to_utc(row.registrado_at) if row.registrado_at else None,
        )
