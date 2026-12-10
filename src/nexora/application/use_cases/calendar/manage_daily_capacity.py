"""Caso de uso: gestionar excepciones de CapacidadDiaria por dia de semana o fecha puntual."""

from __future__ import annotations

from collections.abc import Callable

from nexora.application.dto.calendar_dto import UpsertDailyCapacityCommand
from nexora.application.ports.unit_of_work import UnitOfWorkPort
from nexora.application.services.event_bus import DomainEvent, EventBus
from nexora.application.use_cases.calendar.manage_calendar_events import CALENDAR_UPDATED_EVENT
from nexora.domain.entities.calendar import CapacidadDiaria


class ManageDailyCapacityUseCase:
    """Administra reglas de excepcion de carga diaria (CapacidadDiaria)."""

    def __init__(
        self,
        uow_factory: Callable[[], UnitOfWorkPort],
        event_bus: EventBus,
    ) -> None:
        self._uow_factory = uow_factory
        self._event_bus = event_bus

    def list_capacities(self) -> list[CapacidadDiaria]:
        with self._uow_factory() as uow:
            return uow.calendar_repo.list_daily_capacities()

    def upsert_capacity(self, cmd: UpsertDailyCapacityCommand) -> CapacidadDiaria:
        with self._uow_factory() as uow:
            uid = uow.calendar_repo.get_default_user_id()
            saved = uow.calendar_repo.upsert_daily_capacity(
                CapacidadDiaria(
                    id=None,
                    usuario_id=uid,
                    dia_semana=cmd.dia_semana,
                    fecha_especifica=cmd.fecha_especifica,
                    max_horas=cmd.max_horas,
                    max_sesiones=cmd.max_sesiones,
                    duracion_min_min=cmd.duracion_min_min,
                    duracion_max_min=cmd.duracion_max_min,
                    descanso_min=cmd.descanso_min,
                    max_consecutivas=cmd.max_consecutivas,
                    es_dia_descanso=cmd.es_dia_descanso,
                    reserva_libre_min=cmd.reserva_libre_min,
                )
            )
            uow.commit()
        self._event_bus.publish(
            DomainEvent(
                name=CALENDAR_UPDATED_EVENT,
                payload={"action": "capacity_upserted", "capacity_id": saved.id},
            )
        )
        return saved

    def delete_capacity(self, capacity_id: int) -> bool:
        with self._uow_factory() as uow:
            deleted = uow.calendar_repo.delete_daily_capacity(int(capacity_id))
            uow.commit()
        if deleted:
            self._event_bus.publish(
                DomainEvent(
                    name=CALENDAR_UPDATED_EVENT,
                    payload={"action": "capacity_deleted", "capacity_id": int(capacity_id)},
                )
            )
        return deleted
