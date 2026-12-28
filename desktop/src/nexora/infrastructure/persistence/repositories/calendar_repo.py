"""Repositorio SQLAlchemy para EventoCalendario y CapacidadDiaria (Fase 3)."""

from __future__ import annotations

import json
from collections.abc import Sequence
from datetime import UTC, date, datetime

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from nexora.domain.entities.calendar import CapacidadDiaria, EventoCalendario
from nexora.domain.enums.domain_enums import CalendarEventType
from nexora.domain.exceptions.errors import DomainValidationError, PersistenceError
from nexora.domain.services.rrule_expander import validate_rrule
from nexora.domain.services.sync_idempotency import (
    build_subscription_external_uid,
    build_subscription_uid_prefix,
)
from nexora.infrastructure.persistence.database.orm_models import (
    CapacidadDiariaORM,
    EventoCalendarioORM,
    JornadaPlanORM,
    PlanDesarrolloORM,
    SesionTrabajoORM,
    UsuarioORM,
    VersionPlanORM,
)


def _to_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def _parse_exdates(raw_json: str) -> tuple[date, ...]:
    try:
        items = json.loads(raw_json) if raw_json else []
    except json.JSONDecodeError:
        return ()
    out: list[date] = []
    for item in items:
        if isinstance(item, str):
            try:
                out.append(date.fromisoformat(item[:10]))
            except ValueError:
                continue
    return tuple(sorted(set(out)))


def _serialize_exdates(exdates: Sequence[date]) -> str:
    return json.dumps(sorted({d.isoformat() for d in exdates}))


def _orm_to_event(row: EventoCalendarioORM) -> EventoCalendario:
    return EventoCalendario(
        id=int(row.id),
        usuario_id=int(row.usuario_id),
        tipo_evento=CalendarEventType(row.tipo_evento),
        titulo=str(row.titulo),
        descripcion=str(row.descripcion or ""),
        ubicacion_texto=str(row.ubicacion_texto or ""),
        inicio_utc=_to_utc(row.inicio_utc),
        fin_utc=_to_utc(row.fin_utc),
        todo_el_dia=bool(row.todo_el_dia),
        bloquea_disponibilidad=bool(row.bloquea_disponibilidad),
        referencia_entidad_id=int(row.referencia_entidad_id)
        if row.referencia_entidad_id is not None
        else None,
        recurrencia_rrule=row.recurrencia_rrule,
        exdates=_parse_exdates(row.exdates_json),
        recurrencia_padre_id=int(row.recurrencia_padre_id)
        if row.recurrencia_padre_id is not None
        else None,
        recurrence_instance_date=row.recurrence_instance_date,
        external_uid=row.external_uid,
        color_hex=row.color_hex,
        editado_localmente=bool(getattr(row, "editado_localmente", False)),
        eliminado_localmente=bool(getattr(row, "eliminado_localmente", False)),
    )


def _orm_to_capacity(row: CapacidadDiariaORM) -> CapacidadDiaria:
    return CapacidadDiaria(
        id=int(row.id),
        usuario_id=int(row.usuario_id),
        dia_semana=int(row.dia_semana) if row.dia_semana is not None else None,
        fecha_especifica=row.fecha_especifica,
        max_horas=float(row.max_horas),
        max_sesiones=int(row.max_sesiones),
        duracion_min_min=int(row.duracion_min_min),
        duracion_max_min=int(row.duracion_max_min),
        descanso_min=int(row.descanso_min),
        max_consecutivas=int(row.max_consecutivas),
        es_dia_descanso=bool(row.es_dia_descanso),
        reserva_libre_min=int(row.reserva_libre_min),
    )


class CalendarRepository:
    """Gestiona persistencia transaccional de eventos del calendario y capacidades diarias."""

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

    def _validate_event(self, event: EventoCalendario) -> None:
        if not event.titulo.strip():
            raise DomainValidationError("El título del evento es obligatorio.")
        start_u = _to_utc(event.inicio_utc)
        end_u = _to_utc(event.fin_utc)
        if event.todo_el_dia:
            if end_u < start_u:
                raise DomainValidationError("La fecha de fin no puede ser anterior al inicio.")
        elif end_u <= start_u:
            raise DomainValidationError("La hora de fin debe ser posterior a la hora de inicio.")
        if event.recurrencia_rrule:
            validate_rrule(event.recurrencia_rrule)

    def create_event(self, event: EventoCalendario) -> EventoCalendario:
        self._validate_event(event)
        uid = event.usuario_id if event.usuario_id > 0 else self.get_default_user_id()
        row = EventoCalendarioORM(
            usuario_id=uid,
            tipo_evento=event.tipo_evento.value,
            titulo=event.titulo.strip(),
            descripcion=event.descripcion.strip(),
            ubicacion_texto=event.ubicacion_texto.strip(),
            inicio_utc=_to_utc(event.inicio_utc),
            fin_utc=_to_utc(event.fin_utc),
            todo_el_dia=bool(event.todo_el_dia),
            bloquea_disponibilidad=bool(event.bloquea_disponibilidad),
            referencia_entidad_id=event.referencia_entidad_id,
            recurrencia_rrule=(event.recurrencia_rrule.strip() if event.recurrencia_rrule else None),
            exdates_json=_serialize_exdates(event.exdates),
            recurrencia_padre_id=event.recurrencia_padre_id,
            recurrence_instance_date=event.recurrence_instance_date,
            external_uid=event.external_uid,
            color_hex=event.color_hex,
            editado_localmente=bool(event.editado_localmente),
            eliminado_localmente=bool(event.eliminado_localmente),
        )
        self._session.add(row)
        self._session.flush()
        return _orm_to_event(row)

    def is_event_linked_to_task_session(self, event_id: int) -> bool:
        """Indica si el evento pertenece a una sesion de Tasks (vigente o historica — A5-01)."""
        linked_ses = self._session.scalar(
            select(SesionTrabajoORM.id)
            .where(SesionTrabajoORM.evento_calendario_id == int(event_id))
            .limit(1)
        )
        if linked_ses is not None:
            return True
        ev_row = self._session.get(EventoCalendarioORM, int(event_id))
        return bool(
            ev_row is not None
            and ev_row.tipo_evento == CalendarEventType.SESION_TRABAJO.value
            and ev_row.referencia_entidad_id is not None
        )

    def is_external_sync_event(self, event_id: int) -> bool:
        """Indica si el evento proviene de lectura externa Sync (solo lectura en v1.2)."""
        ev_row = self._session.get(EventoCalendarioORM, int(event_id))
        return bool(
            ev_row is not None and ev_row.tipo_evento == CalendarEventType.EXTERNO_SYNC.value
        )

    def _assert_not_task_managed_event(self, event_id: int, action_label: str) -> None:
        if self.is_event_linked_to_task_session(int(event_id)):
            raise DomainValidationError(
                f"Operación denegada: no se puede {action_label} un evento vinculado a una "
                "sesión de trabajo de Tasks (versión vigente o histórica) desde el calendario. "
                "Gestiona los cambios mediante «Reorganizar plan» en el módulo Tasks."
            )

    def update_event(self, event: EventoCalendario) -> EventoCalendario:
        if event.id is None:
            raise DomainValidationError("Se requiere el ID del evento para actualizarlo.")
        self._assert_not_task_managed_event(int(event.id), "editar")
        self._validate_event(event)
        row = self._session.get(EventoCalendarioORM, int(event.id))
        if row is None:
            raise PersistenceError(f"Evento de calendario #{event.id} no encontrado.")
        is_ext_sync = row.tipo_evento == CalendarEventType.EXTERNO_SYNC.value
        row.tipo_evento = (
            CalendarEventType.EXTERNO_SYNC.value if is_ext_sync else event.tipo_evento.value
        )
        row.titulo = event.titulo.strip()
        row.descripcion = event.descripcion.strip()
        row.ubicacion_texto = event.ubicacion_texto.strip()
        row.inicio_utc = _to_utc(event.inicio_utc)
        row.fin_utc = _to_utc(event.fin_utc)
        row.todo_el_dia = bool(event.todo_el_dia)
        row.bloquea_disponibilidad = bool(event.bloquea_disponibilidad)
        row.referencia_entidad_id = (
            row.referencia_entidad_id if is_ext_sync else event.referencia_entidad_id
        )
        row.recurrencia_rrule = (
            event.recurrencia_rrule.strip() if event.recurrencia_rrule else None
        )
        row.exdates_json = _serialize_exdates(event.exdates)
        row.recurrencia_padre_id = event.recurrencia_padre_id
        row.recurrence_instance_date = event.recurrence_instance_date
        row.color_hex = event.color_hex
        if is_ext_sync:
            row.editado_localmente = True
            row.eliminado_localmente = False
        else:
            row.editado_localmente = bool(event.editado_localmente)
            row.eliminado_localmente = bool(event.eliminado_localmente)
        self._session.flush()
        return _orm_to_event(row)

    def get_event(self, event_id: int) -> EventoCalendario | None:
        row = self._session.get(EventoCalendarioORM, int(event_id))
        return _orm_to_event(row) if row is not None else None

    def delete_event(self, event_id: int) -> bool:
        row = self._session.get(EventoCalendarioORM, int(event_id))
        if row is None:
            return False
        self._assert_not_task_managed_event(int(event_id), "eliminar")
        if row.tipo_evento == CalendarEventType.EXTERNO_SYNC.value:
            if row.eliminado_localmente:
                return False
            row.eliminado_localmente = True
            self._session.flush()
            return True
        self._session.delete(row)
        self._session.flush()
        return True

    def upsert_external_sync_event(self, event: EventoCalendario) -> tuple[EventoCalendario, bool]:
        """Inserta o actualiza un evento `externo_sync` de solo lectura (uso exclusivo del motor Sync)."""
        if event.tipo_evento != CalendarEventType.EXTERNO_SYNC:
            raise DomainValidationError("upsert_external_sync_event solo admite tipo EXTERNO_SYNC.")
        if not event.external_uid or not event.external_uid.strip():
            raise DomainValidationError("external_uid es obligatorio para eventos externos Sync.")
        self._validate_event(event)
        uid = event.usuario_id if event.usuario_id > 0 else self.get_default_user_id()
        ext_uid = event.external_uid.strip()[:255]
        row = self._session.scalar(
            select(EventoCalendarioORM).where(
                EventoCalendarioORM.usuario_id == uid,
                EventoCalendarioORM.external_uid == ext_uid,
                EventoCalendarioORM.tipo_evento == CalendarEventType.EXTERNO_SYNC.value,
            )
        )
        created = row is None
        if row is None:
            row = EventoCalendarioORM(
                usuario_id=uid,
                tipo_evento=CalendarEventType.EXTERNO_SYNC.value,
                external_uid=ext_uid,
                titulo=event.titulo.strip()[:220] or "Evento externo",
                descripcion=event.descripcion.strip(),
                ubicacion_texto=event.ubicacion_texto.strip()[:200],
                inicio_utc=_to_utc(event.inicio_utc),
                fin_utc=_to_utc(event.fin_utc),
                todo_el_dia=bool(event.todo_el_dia),
                bloquea_disponibilidad=bool(event.bloquea_disponibilidad),
                color_hex=event.color_hex or "#475569",
                exdates_json="[]",
            )
            self._session.add(row)
        else:
            if not (row.eliminado_localmente or row.editado_localmente):
                row.titulo = event.titulo.strip()[:220] or "Evento externo"
                row.descripcion = event.descripcion.strip()
                row.ubicacion_texto = event.ubicacion_texto.strip()[:200]
                row.inicio_utc = _to_utc(event.inicio_utc)
                row.fin_utc = _to_utc(event.fin_utc)
                row.todo_el_dia = bool(event.todo_el_dia)
                row.bloquea_disponibilidad = bool(event.bloquea_disponibilidad)
                row.color_hex = event.color_hex or row.color_hex or "#475569"
        self._session.flush()
        return _orm_to_event(row), created

    def delete_external_sync_events_by_prefix(
        self,
        uid_prefix: str,
        *,
        keep_external_uids: Sequence[str] | None = None,
        usuario_id: int | None = None,
    ) -> int:
        """Elimina exclusivamente eventos `externo_sync` cuyo external_uid inicia con `uid_prefix`."""
        clean_prefix = uid_prefix.strip()
        if not clean_prefix:
            return 0
        uid = usuario_id if usuario_id is not None else self.get_default_user_id()
        stmt = delete(EventoCalendarioORM).where(
            EventoCalendarioORM.usuario_id == uid,
            EventoCalendarioORM.tipo_evento == CalendarEventType.EXTERNO_SYNC.value,
            EventoCalendarioORM.external_uid.like(f"{clean_prefix}%"),
        )
        if keep_external_uids:
            stmt = stmt.where(EventoCalendarioORM.external_uid.not_in(list(keep_external_uids)))
        res = self._session.execute(stmt)
        self._session.flush()
        return int(getattr(res, "rowcount", 0) or 0)

    def list_external_sync_events(
        self,
        *,
        subscription_id: int | None = None,
        usuario_id: int | None = None,
        include_locally_deleted: bool = False,
    ) -> list[EventoCalendario]:
        uid = usuario_id if usuario_id is not None else self.get_default_user_id()
        stmt = select(EventoCalendarioORM).where(
            EventoCalendarioORM.usuario_id == uid,
            EventoCalendarioORM.tipo_evento == CalendarEventType.EXTERNO_SYNC.value,
        )
        if not include_locally_deleted:
            stmt = stmt.where(EventoCalendarioORM.eliminado_localmente.is_(False))
        if subscription_id is not None:
            stmt = stmt.where(EventoCalendarioORM.referencia_entidad_id == int(subscription_id))
        rows = self._session.scalars(
            stmt.order_by(EventoCalendarioORM.inicio_utc.asc(), EventoCalendarioORM.id.asc())
        ).all()
        return [_orm_to_event(r) for r in rows]

    def upsert_subscription_events(
        self,
        subscription_id: int,
        events: Sequence[EventoCalendario],
        *,
        color_hex: str = "#0E7490",
        usuario_id: int | None = None,
    ) -> tuple[int, int, int]:
        """Sincroniza de forma idempotente eventos parseados de una suscripcion ICS HTTPS.

        Soporta maestros, excepciones `RECURRENCE-ID`, `EXDATE`, `STATUS:CANCELLED` y limpieza
        de eventos que desaparecieron del feed remoto, sin tocar jamas eventos locales.
        """
        uid = usuario_id if usuario_id is not None else self.get_default_user_id()
        sub_id = int(subscription_id)
        prefix = build_subscription_uid_prefix(sub_id)
        created = 0
        updated = 0
        cancelled_deleted = 0
        keep_uids: list[str] = []

        ordered = sorted(events, key=lambda e: (e.parent_external_uid is not None,))
        master_id_by_uid: dict[str, int] = {}

        # Precalcular EXDATEs efectivas por serie (EXDATE explicitas + fechas de overrides/cancelaciones)
        # para garantizar idempotencia real y reconciliacion cuando se anaden o quitan excepciones.
        effective_exdates_by_master: dict[str, set[date]] = {}
        for ev in ordered:
            raw_ext = (ev.external_uid or "").strip()
            if not raw_ext:
                continue
            scoped_uid = build_subscription_external_uid(sub_id, raw_ext)
            if ev.parent_external_uid is None and not ev.is_cancelled:
                effective_exdates_by_master.setdefault(scoped_uid, set()).update(ev.exdates)
            elif ev.parent_external_uid is not None and ev.recurrence_instance_date is not None:
                sp = build_subscription_external_uid(sub_id, ev.parent_external_uid)
                effective_exdates_by_master.setdefault(sp, set()).add(ev.recurrence_instance_date)

        for ev in ordered:
            raw_ext = (ev.external_uid or "").strip()
            if not raw_ext:
                continue
            scoped_uid = build_subscription_external_uid(sub_id, raw_ext)
            scoped_parent_uid = (
                build_subscription_external_uid(sub_id, ev.parent_external_uid)
                if ev.parent_external_uid
                else None
            )

            existing = self._session.scalar(
                select(EventoCalendarioORM).where(
                    EventoCalendarioORM.usuario_id == uid,
                    EventoCalendarioORM.external_uid == scoped_uid,
                    EventoCalendarioORM.tipo_evento == CalendarEventType.EXTERNO_SYNC.value,
                )
            )

            if ev.is_cancelled:
                if scoped_parent_uid is not None and ev.recurrence_instance_date is not None:
                    parent_id = master_id_by_uid.get(scoped_parent_uid)
                    parent_row = (
                        self._session.get(EventoCalendarioORM, parent_id)
                        if parent_id is not None
                        else self._session.scalar(
                            select(EventoCalendarioORM).where(
                                EventoCalendarioORM.usuario_id == uid,
                                EventoCalendarioORM.external_uid == scoped_parent_uid,
                            )
                        )
                    )
                    if parent_row is not None:
                        cur_ex = set(_parse_exdates(parent_row.exdates_json))
                        if ev.recurrence_instance_date not in cur_ex:
                            cur_ex.add(ev.recurrence_instance_date)
                            parent_row.exdates_json = _serialize_exdates(sorted(cur_ex))
                            updated += 1
                if existing is not None:
                    self._session.delete(existing)
                    self._session.flush()
                    cancelled_deleted += 1
                continue

            self._validate_event(ev)
            parent_row_id: int | None = None
            if scoped_parent_uid is not None:
                parent_row_id = master_id_by_uid.get(scoped_parent_uid)
                if parent_row_id is None:
                    p_row = self._session.scalar(
                        select(EventoCalendarioORM).where(
                            EventoCalendarioORM.usuario_id == uid,
                            EventoCalendarioORM.external_uid == scoped_parent_uid,
                        )
                    )
                    if p_row is not None:
                        parent_row_id = int(p_row.id)
                if parent_row_id is not None and ev.recurrence_instance_date is not None:
                    p_obj = self._session.get(EventoCalendarioORM, parent_row_id)
                    if p_obj is not None:
                        cur_ex = set(_parse_exdates(p_obj.exdates_json))
                        if ev.recurrence_instance_date not in cur_ex:
                            cur_ex.add(ev.recurrence_instance_date)
                            p_obj.exdates_json = _serialize_exdates(sorted(cur_ex))

            keep_uids.append(scoped_uid)
            new_title = ev.titulo.strip()[:220] or "Evento externo"
            new_desc = ev.descripcion.strip()
            new_loc = ev.ubicacion_texto.strip()[:200]
            new_s = _to_utc(ev.inicio_utc)
            new_e = _to_utc(ev.fin_utc)
            new_rrule = ev.recurrencia_rrule.strip() if ev.recurrencia_rrule else None
            if scoped_parent_uid is None:
                eff_ex = sorted(effective_exdates_by_master.get(scoped_uid, set(ev.exdates)))
                new_ex_json = _serialize_exdates(eff_ex)
            else:
                new_ex_json = _serialize_exdates(ev.exdates)
            eff_color = color_hex.strip() or "#0E7490"

            if existing is None:
                row = EventoCalendarioORM(
                    usuario_id=uid,
                    tipo_evento=CalendarEventType.EXTERNO_SYNC.value,
                    external_uid=scoped_uid,
                    titulo=new_title,
                    descripcion=new_desc,
                    ubicacion_texto=new_loc,
                    inicio_utc=new_s,
                    fin_utc=new_e,
                    todo_el_dia=bool(ev.todo_el_dia),
                    bloquea_disponibilidad=bool(ev.bloquea_disponibilidad),
                    referencia_entidad_id=sub_id,
                    recurrencia_rrule=new_rrule,
                    exdates_json=new_ex_json,
                    recurrencia_padre_id=parent_row_id,
                    recurrence_instance_date=ev.recurrence_instance_date,
                    color_hex=eff_color,
                )
                self._session.add(row)
                self._session.flush()
                created += 1
                if scoped_parent_uid is None:
                    master_id_by_uid[scoped_uid] = int(row.id)
            else:
                if bool(existing.eliminado_localmente) or bool(existing.editado_localmente):
                    # Proteger modificaciones o eliminaciones hechas localmente en NEXORA
                    if scoped_parent_uid is None:
                        master_id_by_uid[scoped_uid] = int(existing.id)
                    continue
                changed = (
                    existing.titulo != new_title
                    or existing.descripcion != new_desc
                    or existing.ubicacion_texto != new_loc
                    or _to_utc(existing.inicio_utc) != new_s
                    or _to_utc(existing.fin_utc) != new_e
                    or bool(existing.todo_el_dia) != bool(ev.todo_el_dia)
                    or bool(existing.bloquea_disponibilidad) != bool(ev.bloquea_disponibilidad)
                    or existing.recurrencia_rrule != new_rrule
                    or existing.exdates_json != new_ex_json
                    or existing.color_hex != eff_color
                    or existing.recurrencia_padre_id != parent_row_id
                )
                if changed:
                    existing.titulo = new_title
                    existing.descripcion = new_desc
                    existing.ubicacion_texto = new_loc
                    existing.inicio_utc = new_s
                    existing.fin_utc = new_e
                    existing.todo_el_dia = bool(ev.todo_el_dia)
                    existing.bloquea_disponibilidad = bool(ev.bloquea_disponibilidad)
                    existing.referencia_entidad_id = sub_id
                    existing.recurrencia_rrule = new_rrule
                    existing.exdates_json = new_ex_json
                    existing.recurrencia_padre_id = parent_row_id
                    existing.recurrence_instance_date = ev.recurrence_instance_date
                    existing.color_hex = eff_color
                    updated += 1
                if scoped_parent_uid is None:
                    master_id_by_uid[scoped_uid] = int(existing.id)

        stale_deleted = self.delete_external_sync_events_by_prefix(
            prefix,
            keep_external_uids=keep_uids or None,
            usuario_id=uid,
        )
        self._session.flush()
        return created, updated, stale_deleted + cancelled_deleted

    def list_events(
        self,
        *,
        usuario_id: int | None = None,
        include_superseded_plan_events: bool = False,
        include_locally_deleted: bool = False,
    ) -> list[EventoCalendario]:
        uid = usuario_id if usuario_id is not None else self.get_default_user_id()
        stmt = select(EventoCalendarioORM).where(EventoCalendarioORM.usuario_id == uid)
        if not include_locally_deleted:
            stmt = stmt.where(EventoCalendarioORM.eliminado_localmente.is_(False))
        if not include_superseded_plan_events:
            # A4-01: excluir eventos de sesiones que solo pertenecen a versiones historicas
            # reemplazadas sin borrar los registros ORM ni alterar las referencias historicas.
            historical_ev_ids = (
                select(SesionTrabajoORM.evento_calendario_id)
                .join(JornadaPlanORM, SesionTrabajoORM.jornada_id == JornadaPlanORM.id)
                .join(VersionPlanORM, JornadaPlanORM.version_plan_id == VersionPlanORM.id)
                .join(PlanDesarrolloORM, VersionPlanORM.plan_id == PlanDesarrolloORM.id)
                .where(
                    SesionTrabajoORM.evento_calendario_id.is_not(None),
                    PlanDesarrolloORM.version_vigente_id.is_not(None),
                    VersionPlanORM.id != PlanDesarrolloORM.version_vigente_id,
                )
            )
            current_ev_ids = (
                select(SesionTrabajoORM.evento_calendario_id)
                .join(JornadaPlanORM, SesionTrabajoORM.jornada_id == JornadaPlanORM.id)
                .join(VersionPlanORM, JornadaPlanORM.version_plan_id == VersionPlanORM.id)
                .join(PlanDesarrolloORM, VersionPlanORM.plan_id == PlanDesarrolloORM.id)
                .where(
                    SesionTrabajoORM.evento_calendario_id.is_not(None),
                    VersionPlanORM.id == PlanDesarrolloORM.version_vigente_id,
                )
            )
            stmt = stmt.where(
                EventoCalendarioORM.id.not_in(historical_ev_ids)
                | EventoCalendarioORM.id.in_(current_ev_ids)
            )
        rows = self._session.scalars(
            stmt.order_by(EventoCalendarioORM.inicio_utc.asc(), EventoCalendarioORM.id.asc())
        ).all()
        return [_orm_to_event(r) for r in rows]

    def add_exdate(self, event_id: int, exdate_iso: str) -> EventoCalendario:
        row = self._session.get(EventoCalendarioORM, int(event_id))
        if row is None:
            raise PersistenceError(f"Evento de calendario #{event_id} no encontrado.")
        self._assert_not_task_managed_event(int(event_id), "cancelar una ocurrencia de")
        target_d = date.fromisoformat(exdate_iso[:10])
        existing = set(_parse_exdates(row.exdates_json))
        existing.add(target_d)
        row.exdates_json = _serialize_exdates(sorted(existing))
        if row.tipo_evento == CalendarEventType.EXTERNO_SYNC.value:
            row.editado_localmente = True
        self._session.flush()
        return _orm_to_event(row)

    def _find_ics_master_row(
        self,
        uid: int,
        canonical_uid: str | None,
        legacy_uids: Sequence[str],
    ) -> EventoCalendarioORM | None:
        """Busca un evento maestro/normal ICS por UID canonico o por UID legacy sin colisionar (A5-06)."""
        if canonical_uid:
            row = self._session.scalar(
                select(EventoCalendarioORM).where(
                    EventoCalendarioORM.usuario_id == uid,
                    EventoCalendarioORM.external_uid == canonical_uid,
                )
            )
            if row is not None:
                return row
        if legacy_uids:
            # Solo coincidir con maestros/normales (nunca con una excepcion RECURRENCE-ID legacy)
            return self._session.scalar(
                select(EventoCalendarioORM).where(
                    EventoCalendarioORM.usuario_id == uid,
                    EventoCalendarioORM.external_uid.in_(list(legacy_uids)),
                    EventoCalendarioORM.recurrencia_padre_id.is_(None),
                    EventoCalendarioORM.recurrence_instance_date.is_(None),
                )
            )
        return None

    def _find_ics_exception_row(
        self,
        uid: int,
        canonical_uid: str | None,
        legacy_uids: Sequence[str],
        instance_date: date | None,
    ) -> EventoCalendarioORM | None:
        """Busca una excepcion RECURRENCE-ID por UID canonico o legacy sin colisionar con eventos normales (A5-06)."""
        if canonical_uid:
            row = self._session.scalar(
                select(EventoCalendarioORM).where(
                    EventoCalendarioORM.usuario_id == uid,
                    EventoCalendarioORM.external_uid == canonical_uid,
                )
            )
            if row is not None:
                return row
        if legacy_uids:
            # Solo coincidir con filas que realmente eran excepciones de recurrencia
            base_stmt = select(EventoCalendarioORM).where(
                EventoCalendarioORM.usuario_id == uid,
                EventoCalendarioORM.external_uid.in_(list(legacy_uids)),
            )
            if instance_date is not None:
                return self._session.scalar(
                    base_stmt.where(
                        EventoCalendarioORM.recurrencia_padre_id.is_not(None)
                        | (EventoCalendarioORM.recurrence_instance_date == instance_date)
                    )
                )
            return self._session.scalar(
                base_stmt.where(EventoCalendarioORM.recurrencia_padre_id.is_not(None))
            )
        return None

    def upsert_ics_events(
        self,
        events: Sequence[EventoCalendario],
        *,
        usuario_id: int | None = None,
    ) -> tuple[int, int]:
        """Inserta, actualiza o cancela eventos `.ics` soportando RECURRENCE-ID, CANCELLED y transicion legacy (A3-06/A5-06)."""
        uid = usuario_id if usuario_id is not None else self.get_default_user_id()
        created = 0
        updated = 0

        # Procesar siempre maestros antes que excepciones RECURRENCE-ID
        ordered = sorted(events, key=lambda e: (e.parent_external_uid is not None,))

        for ev in ordered:
            # 1. Cancelacion de evento maestro completo
            if ev.is_cancelled and ev.parent_external_uid is None:
                existing_master = self._find_ics_master_row(
                    uid, ev.external_uid, ev.legacy_external_uids
                )
                if existing_master is not None:
                    children = self._session.scalars(
                        select(EventoCalendarioORM).where(
                            EventoCalendarioORM.usuario_id == uid,
                            EventoCalendarioORM.recurrencia_padre_id == existing_master.id,
                        )
                    ).all()
                    for child in children:
                        self._session.delete(child)
                    self._session.delete(existing_master)
                    self._session.flush()
                    updated += 1
                continue

            # 2. Instancia cancelada de una serie recurrente (RECURRENCE-ID + STATUS:CANCELLED)
            if ev.is_cancelled and ev.parent_external_uid is not None:
                parent_row = self._find_ics_master_row(
                    uid, ev.parent_external_uid, ev.legacy_parent_external_uids
                )
                changed = False
                if parent_row is not None and ev.recurrence_instance_date is not None:
                    ex_set = set(_parse_exdates(parent_row.exdates_json))
                    if ev.recurrence_instance_date not in ex_set:
                        ex_set.add(ev.recurrence_instance_date)
                        parent_row.exdates_json = _serialize_exdates(sorted(ex_set))
                        changed = True
                existing_exc = self._find_ics_exception_row(
                    uid,
                    ev.external_uid,
                    ev.legacy_external_uids,
                    ev.recurrence_instance_date,
                )
                if existing_exc is not None:
                    self._session.delete(existing_exc)
                    changed = True
                if changed:
                    self._session.flush()
                    updated += 1
                continue

            # 3. Evento normal o instancia modificada (RECURRENCE-ID)
            self._validate_event(ev)

            parent_id: int | None = None
            if ev.parent_external_uid is not None:
                parent_row = self._find_ics_master_row(
                    uid, ev.parent_external_uid, ev.legacy_parent_external_uids
                )
                if parent_row is not None:
                    parent_id = int(parent_row.id)
                    if ev.recurrence_instance_date is not None:
                        ex_set = set(_parse_exdates(parent_row.exdates_json))
                        ex_set.add(ev.recurrence_instance_date)
                        parent_row.exdates_json = _serialize_exdates(sorted(ex_set))

            if ev.parent_external_uid is not None:
                existing = self._find_ics_exception_row(
                    uid,
                    ev.external_uid,
                    ev.legacy_external_uids,
                    ev.recurrence_instance_date,
                )
            else:
                existing = self._find_ics_master_row(
                    uid, ev.external_uid, ev.legacy_external_uids
                )
            if existing is not None:
                # Migrar external_uid legacy al nuevo formato canonico sin duplicar ni romper FKs (A5-06)
                if ev.external_uid and existing.external_uid != ev.external_uid:
                    existing.external_uid = ev.external_uid
                existing.titulo = ev.titulo.strip()
                existing.descripcion = ev.descripcion.strip()
                existing.ubicacion_texto = ev.ubicacion_texto.strip()
                existing.inicio_utc = _to_utc(ev.inicio_utc)
                existing.fin_utc = _to_utc(ev.fin_utc)
                existing.todo_el_dia = bool(ev.todo_el_dia)
                existing.bloquea_disponibilidad = bool(ev.bloquea_disponibilidad)
                existing.recurrencia_rrule = ev.recurrencia_rrule
                if parent_id is None:
                    child_dates = {
                        d
                        for d in self._session.scalars(
                            select(EventoCalendarioORM.recurrence_instance_date).where(
                                EventoCalendarioORM.usuario_id == uid,
                                EventoCalendarioORM.recurrencia_padre_id == existing.id,
                            )
                        ).all()
                        if d is not None
                    }
                    merged_ex = sorted(set(ev.exdates) | child_dates)
                    existing.exdates_json = _serialize_exdates(merged_ex)
                else:
                    existing.exdates_json = _serialize_exdates(ev.exdates)
                    existing.recurrencia_padre_id = parent_id
                    existing.recurrence_instance_date = ev.recurrence_instance_date
                updated += 1
            else:
                self.create_event(
                    EventoCalendario(
                        id=None,
                        usuario_id=uid,
                        tipo_evento=CalendarEventType.ICS_IMPORTADO,
                        titulo=ev.titulo,
                        descripcion=ev.descripcion,
                        ubicacion_texto=ev.ubicacion_texto,
                        inicio_utc=ev.inicio_utc,
                        fin_utc=ev.fin_utc,
                        todo_el_dia=ev.todo_el_dia,
                        bloquea_disponibilidad=ev.bloquea_disponibilidad,
                        recurrencia_rrule=ev.recurrencia_rrule,
                        exdates=ev.exdates,
                        recurrencia_padre_id=parent_id,
                        recurrence_instance_date=ev.recurrence_instance_date,
                        external_uid=ev.external_uid,
                        color_hex=ev.color_hex,
                    )
                )
                created += 1
        self._session.flush()
        return created, updated

    # --- CapacidadDiaria ---

    def _validate_capacity(self, cap: CapacidadDiaria) -> None:
        has_wd = cap.dia_semana is not None
        has_dt = cap.fecha_especifica is not None
        if has_wd == has_dt:
            raise DomainValidationError(
                "CapacidadDiaria debe definir exclusivamente `dia_semana` o `fecha_especifica`."
            )
        if cap.dia_semana is not None and not (1 <= cap.dia_semana <= 7):
            raise DomainValidationError(f"dia_semana invalido (1..7): {cap.dia_semana}")
        if not (0.5 <= cap.max_horas <= 16.0):
            raise DomainValidationError(f"max_horas fuera de rango (0.5..16): {cap.max_horas}")
        if not (0 <= cap.max_sesiones <= 12):
            raise DomainValidationError(f"max_sesiones fuera de rango (0..12): {cap.max_sesiones}")
        if cap.duracion_min_min < 15 or cap.duracion_max_min < cap.duracion_min_min:
            raise DomainValidationError("Rango de duracion de sesion invalido.")
        if cap.descanso_min < 0 or cap.max_consecutivas < 1 or cap.reserva_libre_min < 0:
            raise DomainValidationError("Parametros de descanso o reserva libre invalidos.")

    def list_daily_capacities(self, *, usuario_id: int | None = None) -> list[CapacidadDiaria]:
        uid = usuario_id if usuario_id is not None else self.get_default_user_id()
        rows = self._session.scalars(
            select(CapacidadDiariaORM)
            .where(CapacidadDiariaORM.usuario_id == uid)
            .order_by(
                CapacidadDiariaORM.fecha_especifica.asc().nullslast(),
                CapacidadDiariaORM.dia_semana.asc().nullslast(),
            )
        ).all()
        return [_orm_to_capacity(r) for r in rows]

    def upsert_daily_capacity(self, capacity: CapacidadDiaria) -> CapacidadDiaria:
        self._validate_capacity(capacity)
        uid = capacity.usuario_id if capacity.usuario_id > 0 else self.get_default_user_id()
        existing: CapacidadDiariaORM | None = None
        if capacity.fecha_especifica is not None:
            existing = self._session.scalar(
                select(CapacidadDiariaORM).where(
                    CapacidadDiariaORM.usuario_id == uid,
                    CapacidadDiariaORM.fecha_especifica == capacity.fecha_especifica,
                )
            )
        elif capacity.dia_semana is not None:
            existing = self._session.scalar(
                select(CapacidadDiariaORM).where(
                    CapacidadDiariaORM.usuario_id == uid,
                    CapacidadDiariaORM.dia_semana == capacity.dia_semana,
                )
            )

        if existing is None:
            existing = CapacidadDiariaORM(
                usuario_id=uid,
                dia_semana=capacity.dia_semana,
                fecha_especifica=capacity.fecha_especifica,
            )
            self._session.add(existing)

        existing.max_horas = float(capacity.max_horas)
        existing.max_sesiones = int(capacity.max_sesiones)
        existing.duracion_min_min = int(capacity.duracion_min_min)
        existing.duracion_max_min = int(capacity.duracion_max_min)
        existing.descanso_min = int(capacity.descanso_min)
        existing.max_consecutivas = int(capacity.max_consecutivas)
        existing.es_dia_descanso = bool(capacity.es_dia_descanso)
        existing.reserva_libre_min = int(capacity.reserva_libre_min)
        self._session.flush()
        return _orm_to_capacity(existing)

    def delete_daily_capacity(self, capacity_id: int) -> bool:
        res = self._session.execute(
            delete(CapacidadDiariaORM).where(CapacidadDiariaORM.id == int(capacity_id))
        )
        self._session.flush()
        return bool(getattr(res, "rowcount", 0))
