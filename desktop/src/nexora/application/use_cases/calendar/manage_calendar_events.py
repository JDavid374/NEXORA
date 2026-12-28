"""Caso de uso: CRUD de eventos personales, bloqueos y excepciones de recurrencia."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime, time
from zoneinfo import ZoneInfo

from nexora.application.dto.calendar_dto import (
    CancelOccurrenceCommand,
    CreateCalendarEventCommand,
    RescheduleOccurrenceCommand,
    UpdateCalendarEventCommand,
)
from nexora.application.ports.unit_of_work import UnitOfWorkPort
from nexora.application.services.event_bus import DomainEvent, EventBus
from nexora.domain.entities.calendar import EventoCalendario
from nexora.domain.enums.domain_enums import CalendarEventType
from nexora.domain.exceptions.errors import DomainValidationError, PersistenceError

CALENDAR_UPDATED_EVENT = "calendar.updated"


def _local_to_utc(dt: datetime, timezone_name: str) -> datetime:
    tz = ZoneInfo(timezone_name)
    if dt.tzinfo is None:
        return dt.replace(tzinfo=tz).astimezone(UTC)
    return dt.astimezone(UTC)


class ManageCalendarEventsUseCase:
    """Administra eventos personales/bloqueos y excepciones (cancelar / reprogramar instancia)."""

    def __init__(
        self,
        uow_factory: Callable[[], UnitOfWorkPort],
        event_bus: EventBus,
    ) -> None:
        self._uow_factory = uow_factory
        self._event_bus = event_bus

    def get_event(self, event_id: int) -> EventoCalendario | None:
        with self._uow_factory() as uow:
            return uow.calendar_repo.get_event(int(event_id))

    def list_events(self) -> list[EventoCalendario]:
        with self._uow_factory() as uow:
            return uow.calendar_repo.list_events()

    def create_event(self, cmd: CreateCalendarEventCommand) -> EventoCalendario:
        inicio_utc = _local_to_utc(cmd.inicio_local, cmd.timezone_name)
        fin_utc = _local_to_utc(cmd.fin_local, cmd.timezone_name)
        with self._uow_factory() as uow:
            uid = uow.calendar_repo.get_default_user_id()
            created = uow.calendar_repo.create_event(
                EventoCalendario(
                    id=None,
                    usuario_id=uid,
                    tipo_evento=cmd.tipo_evento,
                    titulo=cmd.titulo,
                    descripcion=cmd.descripcion,
                    ubicacion_texto=cmd.ubicacion_texto,
                    inicio_utc=inicio_utc,
                    fin_utc=fin_utc,
                    todo_el_dia=cmd.todo_el_dia,
                    bloquea_disponibilidad=cmd.bloquea_disponibilidad,
                    recurrencia_rrule=cmd.recurrencia_rrule,
                    color_hex=cmd.color_hex,
                )
            )
            uow.commit()
        self._publish("created", created.id)
        return created

    def _guard_task_linked_event(self, uow: UnitOfWorkPort, event_id: int, action: str) -> None:
        if uow.calendar_repo.is_event_linked_to_task_session(int(event_id)):
            raise DomainValidationError(
                f"Operación denegada: no se puede {action} un evento vinculado a una sesión "
                "de Tasks desde el calendario. Usa «Reorganizar plan» en el módulo Tasks."
            )

    def update_event(self, cmd: UpdateCalendarEventCommand) -> EventoCalendario:
        inicio_utc = _local_to_utc(cmd.inicio_local, cmd.timezone_name)
        fin_utc = _local_to_utc(cmd.fin_local, cmd.timezone_name)
        with self._uow_factory() as uow:
            existing = uow.calendar_repo.get_event(cmd.event_id)
            if existing is None:
                raise PersistenceError(f"Evento de calendario #{cmd.event_id} no encontrado.")
            self._guard_task_linked_event(uow, int(cmd.event_id), "editar")
            is_ext_sync = existing.tipo_evento == CalendarEventType.EXTERNO_SYNC
            updated = uow.calendar_repo.update_event(
                EventoCalendario(
                    id=existing.id,
                    usuario_id=existing.usuario_id,
                    tipo_evento=(
                        CalendarEventType.EXTERNO_SYNC if is_ext_sync else cmd.tipo_evento
                    ),
                    titulo=cmd.titulo,
                    descripcion=cmd.descripcion,
                    ubicacion_texto=cmd.ubicacion_texto,
                    inicio_utc=inicio_utc,
                    fin_utc=fin_utc,
                    todo_el_dia=cmd.todo_el_dia,
                    bloquea_disponibilidad=cmd.bloquea_disponibilidad,
                    referencia_entidad_id=existing.referencia_entidad_id,
                    recurrencia_rrule=cmd.recurrencia_rrule,
                    exdates=existing.exdates,
                    recurrencia_padre_id=existing.recurrencia_padre_id,
                    recurrence_instance_date=existing.recurrence_instance_date,
                    external_uid=existing.external_uid,
                    color_hex=cmd.color_hex or existing.color_hex,
                    editado_localmente=True if is_ext_sync else existing.editado_localmente,
                    eliminado_localmente=False,
                )
            )
            uow.commit()
        self._publish("updated", updated.id)
        return updated

    def delete_event(self, event_id: int) -> bool:
        with self._uow_factory() as uow:
            self._guard_task_linked_event(uow, int(event_id), "eliminar")
            deleted = uow.calendar_repo.delete_event(int(event_id))
            uow.commit()
        if deleted:
            self._publish("deleted", int(event_id))
        return deleted

    def cancel_occurrence(self, cmd: CancelOccurrenceCommand) -> EventoCalendario:
        """Cancela una fecha puntual de un evento recurrente (`exdate`) o de una clase activa."""
        tz = ZoneInfo(cmd.timezone_name)
        with self._uow_factory() as uow:
            if cmd.is_virtual_class:
                if cmd.class_session_id is None:
                    raise DomainValidationError("Se requiere class_session_id para cancelar clase.")
                uid = uow.calendar_repo.get_default_user_id()
                start_utc = datetime.combine(cmd.instance_date, time(0, 0), tzinfo=tz).astimezone(UTC)
                end_utc = datetime.combine(cmd.instance_date, time(0, 30), tzinfo=tz).astimezone(UTC)
                marker = uow.calendar_repo.create_event(
                    EventoCalendario(
                        id=None,
                        usuario_id=uid,
                        tipo_evento=CalendarEventType.CLASE,
                        titulo=cmd.class_title or "Clase cancelada",
                        descripcion="__class_cancel__",
                        ubicacion_texto="",
                        inicio_utc=start_utc,
                        fin_utc=end_utc,
                        todo_el_dia=False,
                        bloquea_disponibilidad=False,
                        referencia_entidad_id=int(cmd.class_session_id),
                        exdates=(cmd.instance_date,),
                        recurrence_instance_date=cmd.instance_date,
                    )
                )
                uow.commit()
                self._publish("class_occurrence_cancelled", marker.id)
                return marker

            if cmd.event_id is None:
                raise DomainValidationError("Se requiere event_id para cancelar ocurrencia.")
            self._guard_task_linked_event(uow, int(cmd.event_id), "cancelar ocurrencias de")
            parent = uow.calendar_repo.get_event(int(cmd.event_id))
            if parent is None:
                raise PersistenceError(f"Evento #{cmd.event_id} no encontrado.")
            if parent.recurrencia_rrule:
                updated = uow.calendar_repo.add_exdate(int(cmd.event_id), cmd.instance_date.isoformat())
                uow.commit()
                self._publish("occurrence_cancelled", updated.id)
                return updated
            uow.calendar_repo.delete_event(int(cmd.event_id))
            uow.commit()
            self._publish("deleted", int(cmd.event_id))
            return parent

    def reschedule_occurrence(self, cmd: RescheduleOccurrenceCommand) -> EventoCalendario:
        """Reprograma una instancia puntual conservando la serie original (exdate + hijo)."""
        new_start_utc = _local_to_utc(cmd.new_inicio_local, cmd.timezone_name)
        new_fin_utc = _local_to_utc(cmd.new_fin_local, cmd.timezone_name)
        if new_fin_utc <= new_start_utc:
            raise DomainValidationError("La nueva hora de fin debe ser posterior a la de inicio.")

        with self._uow_factory() as uow:
            uid = uow.calendar_repo.get_default_user_id()
            if cmd.is_virtual_class:
                if cmd.class_session_id is None:
                    raise DomainValidationError("Se requiere class_session_id para reprogramar clase.")
                created = uow.calendar_repo.create_event(
                    EventoCalendario(
                        id=None,
                        usuario_id=uid,
                        tipo_evento=CalendarEventType.CLASE,
                        titulo=cmd.titulo or "Clase reprogramada",
                        descripcion=cmd.descripcion,
                        ubicacion_texto=cmd.ubicacion_texto,
                        inicio_utc=new_start_utc,
                        fin_utc=new_fin_utc,
                        todo_el_dia=False,
                        bloquea_disponibilidad=True,
                        referencia_entidad_id=int(cmd.class_session_id),
                        recurrence_instance_date=cmd.original_date,
                    )
                )
                uow.commit()
                self._publish("class_occurrence_rescheduled", created.id)
                return created

            if cmd.event_id is None:
                raise DomainValidationError("Se requiere event_id para reprogramar ocurrencia.")
            self._guard_task_linked_event(uow, int(cmd.event_id), "reprogramar ocurrencias de")
            parent = uow.calendar_repo.get_event(int(cmd.event_id))
            if parent is None:
                raise PersistenceError(f"Evento #{cmd.event_id} no encontrado.")

            if parent.recurrencia_rrule:
                uow.calendar_repo.add_exdate(int(cmd.event_id), cmd.original_date.isoformat())
                is_ext_sync = parent.tipo_evento == CalendarEventType.EXTERNO_SYNC
                child = uow.calendar_repo.create_event(
                    EventoCalendario(
                        id=None,
                        usuario_id=parent.usuario_id,
                        tipo_evento=parent.tipo_evento,
                        titulo=cmd.titulo or parent.titulo,
                        descripcion=cmd.descripcion or parent.descripcion,
                        ubicacion_texto=cmd.ubicacion_texto or parent.ubicacion_texto,
                        inicio_utc=new_start_utc,
                        fin_utc=new_fin_utc,
                        todo_el_dia=False,
                        bloquea_disponibilidad=parent.bloquea_disponibilidad,
                        referencia_entidad_id=parent.referencia_entidad_id,
                        recurrencia_padre_id=parent.id,
                        recurrence_instance_date=cmd.original_date,
                        color_hex=parent.color_hex,
                        editado_localmente=is_ext_sync,
                    )
                )
                uow.commit()
                self._publish("occurrence_rescheduled", child.id)
                return child

            is_ext_sync = parent.tipo_evento == CalendarEventType.EXTERNO_SYNC
            updated = uow.calendar_repo.update_event(
                EventoCalendario(
                    id=parent.id,
                    usuario_id=parent.usuario_id,
                    tipo_evento=parent.tipo_evento,
                    titulo=cmd.titulo or parent.titulo,
                    descripcion=cmd.descripcion or parent.descripcion,
                    ubicacion_texto=cmd.ubicacion_texto or parent.ubicacion_texto,
                    inicio_utc=new_start_utc,
                    fin_utc=new_fin_utc,
                    todo_el_dia=False,
                    bloquea_disponibilidad=parent.bloquea_disponibilidad,
                    referencia_entidad_id=parent.referencia_entidad_id,
                    recurrencia_rrule=None,
                    exdates=parent.exdates,
                    recurrencia_padre_id=parent.recurrencia_padre_id,
                    recurrence_instance_date=parent.recurrence_instance_date,
                    external_uid=parent.external_uid,
                    color_hex=parent.color_hex,
                    editado_localmente=True if is_ext_sync else parent.editado_localmente,
                )
            )
            uow.commit()
            self._publish("updated", updated.id)
            return updated

    def _publish(self, action: str, event_id: int | None) -> None:
        self._event_bus.publish(
            DomainEvent(
                name=CALENDAR_UPDATED_EVENT,
                payload={"action": action, "event_id": event_id},
            )
        )
