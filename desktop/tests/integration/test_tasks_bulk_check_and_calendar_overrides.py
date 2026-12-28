"""Pruebas de regresion: checklist masivo de jornadas, edicion de actividades y edicion/borrado protegido de eventos externos."""

from __future__ import annotations

import os
from datetime import date, datetime, time

import pytest

from nexora.application.dto.calendar_dto import (
    CreateCalendarEventCommand,
    UpdateCalendarEventCommand,
)
from nexora.application.dto.sync_dto import AddIcsSubscriptionCommand
from nexora.application.dto.tasks_dto import (
    CreateActivityCommand,
    GeneratePlanCommand,
    UpdateActivityCommand,
)
from nexora.bootstrap import build_app_container
from nexora.domain.entities.sync import IcsFetchResult
from nexora.domain.enums.domain_enums import (
    CalendarEventType,
    TaskCategory,
    TaskPriority,
)
from nexora.domain.exceptions.errors import DomainValidationError
from nexora.presentation.viewmodels.calendar_vm import build_daily_load_settings_snapshot


class _MemoryFeedFetcher:
    def __init__(self) -> None:
        self.feeds: dict[str, tuple[bytes, str]] = {}

    def set_feed(self, url: str, content: bytes, etag: str) -> None:
        self.feeds[url] = (content, etag)

    def fetch_ics_feed(
        self,
        url: str,
        *,
        etag: str | None = None,
        last_modified: str | None = None,
        timeout_seconds: float = 15.0,
        max_bytes: int = 5 * 1024 * 1024,
    ) -> IcsFetchResult:
        raw, cur_etag = self.feeds[url]
        if etag and etag == cur_etag:
            return IcsFetchResult(
                status_code=304,
                not_modified=True,
                raw_bytes=b"",
                etag=cur_etag,
                last_modified=last_modified,
                content_length=0,
            )
        return IcsFetchResult(
            status_code=200,
            not_modified=False,
            raw_bytes=raw,
            etag=cur_etag,
            last_modified=None,
            content_length=len(raw),
        )


def _ics(events: list[str]) -> bytes:
    body = "\r\n".join(events)
    return (
        "BEGIN:VCALENDAR\r\n"
        "VERSION:2.0\r\n"
        "PRODID:-//NEXORA Test//ES\r\n"
        f"{body}\r\n"
        "END:VCALENDAR\r\n"
    ).encode()


def test_toggle_all_journey_instructions_marks_and_unmarks_all() -> None:
    """Marcar todas como completadas marca todas las instrucciones y al desmarcarlas las desmarca todas."""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtGui import QGuiApplication

    app = QGuiApplication.instance() or QGuiApplication([])
    assert app is not None

    container = build_app_container(ephemeral=True)
    try:
        act = container.manage_activities_uc.create_activity(
            CreateActivityCommand(
                nombre="Taller de Estadística",
                categoria=TaskCategory.TALLER,
                prioridad=TaskPriority.NORMAL,
                fecha_entrega=date(2026, 12, 30),
                hora_entrega=time(18, 0),
                tiempo_estimado_min=120,
                objetivos="Resolver ejercicios de probabilidad",
            )
        )
        assert act.id is not None
        container.generate_plan_uc.execute(
            GeneratePlanCommand(
                actividad_id=act.id,
                daily_load=build_daily_load_settings_snapshot(container.config),
                reference_today=date(2026, 12, 27),
            )
        )

        tasks_vm = container.tasks_vm
        tasks_vm.refresh()
        tasks_vm.selectActivity(act.id)
        sel = tasks_vm.selectedActivity
        jornadas = sel["selected_plan_version"]["jornadas"]
        assert len(jornadas) >= 1
        j0 = jornadas[0]
        j0_id = int(j0["id"])
        assert len(j0["instrucciones"]) >= 2
        assert all(not ins["completada"] for ins in j0["instrucciones"])

        # Marcar todas como completadas
        tasks_vm.toggleAllJourneyInstructions(j0_id, True)
        j0_after_mark = next(
            j
            for j in tasks_vm.selectedActivity["selected_plan_version"]["jornadas"]
            if int(j["id"]) == j0_id
        )
        assert all(ins["completada"] for ins in j0_after_mark["instrucciones"])

        # Desmarcar todas cuando ya estaban todas marcadas
        tasks_vm.toggleAllJourneyInstructions(j0_id, False)
        j0_after_unmark = next(
            j
            for j in tasks_vm.selectedActivity["selected_plan_version"]["jornadas"]
            if int(j["id"]) == j0_id
        )
        assert all(not ins["completada"] for ins in j0_after_unmark["instrucciones"])
    finally:
        container.shutdown()


def test_update_activity_persists_new_due_date_and_updates_calendar_deadline() -> None:
    """Editar una actividad registrada actualiza su fecha/hora de entrega y el evento en Calendario."""
    container = build_app_container(ephemeral=True)
    try:
        act = container.manage_activities_uc.create_activity(
            CreateActivityCommand(
                nombre="Proyecto Final",
                categoria=TaskCategory.PROYECTO,
                prioridad=TaskPriority.HIGH,
                fecha_entrega=date(2026, 12, 29),
                hora_entrega=time(17, 0),
                tiempo_estimado_min=180,
                objetivos="Entrega inicial",
            )
        )
        assert act.id is not None

        updated = container.manage_activities_uc.update_activity(
            UpdateActivityCommand(
                activity_id=act.id,
                nombre="Proyecto Final (Ajustado)",
                objetivos="Entrega reprogramada por docente",
                asignatura_id=None,
                categoria=TaskCategory.PROYECTO,
                prioridad=TaskPriority.CRITICAL,
                fecha_entrega=date(2027, 1, 5),
                hora_entrega=time(20, 30),
                tiempo_estimado_min=240,
                notas="Nueva fecha confirmada",
            )
        )
        assert updated.nombre == "Proyecto Final (Ajustado)"
        assert updated.fecha_entrega == date(2027, 1, 5)
        assert updated.hora_entrega == time(20, 30)
        assert updated.tiempo_estimado_min == 240

        with container.create_uow() as uow:
            deadlines = [
                ev
                for ev in uow.calendar_repo.list_events()
                if ev.tipo_evento == CalendarEventType.ENTREGA
                and ev.referencia_entidad_id == act.id
            ]
            assert len(deadlines) == 1
            assert deadlines[0].titulo == "Entrega: Proyecto Final (Ajustado)"
    finally:
        container.shutdown()


def test_external_sync_event_local_edit_and_delete_survive_resync() -> None:
    """Editar o eliminar eventos externos en NEXORA se conserva tras futuras sincronizaciones."""
    fetcher = _MemoryFeedFetcher()
    container = build_app_container(ephemeral=True)
    try:
        container.sync_ics_subscriptions_uc._fetcher = fetcher  # type: ignore[attr-defined]
        url = "https://calendar.google.com/calendar/ical/test%40example.com/private-abc123/basic.ics"
        sub = container.manage_ics_subscriptions_uc.add_subscription(
            AddIcsSubscriptionCommand(
                nombre="Google Personal",
                url=url,
                color_hex="#0E7490",
            )
        )
        assert sub.id is not None

        feed_v1 = _ics(
            [
                "BEGIN:VEVENT\r\n"
                "UID:ext-keep-edit-1\r\n"
                "DTSTART:20261228T140000Z\r\n"
                "DTEND:20261228T150000Z\r\n"
                "SUMMARY:Reunión original\r\n"
                "END:VEVENT",
                "BEGIN:VEVENT\r\n"
                "UID:ext-local-del-2\r\n"
                "DTSTART:20261228T170000Z\r\n"
                "DTEND:20261228T180000Z\r\n"
                "SUMMARY:Evento no deseado\r\n"
                "END:VEVENT",
            ]
        )
        fetcher.set_feed(url, feed_v1, etag='"v1"')
        res1 = container.sync_ics_subscriptions_uc.sync_subscription(sub.id, trigger="manual")
        assert res1.run.creados == 2

        with container.create_uow() as uow:
            evs = {ev.titulo: ev for ev in uow.calendar_repo.list_external_sync_events()}
        ev_edit_id = evs["Reunión original"].id
        ev_del_id = evs["Evento no deseado"].id
        assert ev_edit_id is not None and ev_del_id is not None

        # 1) Editar evento externo localmente
        edited = container.manage_calendar_events_uc.update_event(
            UpdateCalendarEventCommand(
                event_id=ev_edit_id,
                tipo_evento=CalendarEventType.EXTERNO_SYNC,
                titulo="Reunión ajustada en NEXORA",
                inicio_local=datetime(2026, 12, 28, 10, 0),
                fin_local=datetime(2026, 12, 28, 11, 30),
                descripcion="Nota local",
            )
        )
        assert edited.editado_localmente is True
        assert edited.titulo == "Reunión ajustada en NEXORA"

        # 2) Eliminar evento externo localmente (soft-delete protegido)
        assert container.manage_calendar_events_uc.delete_event(ev_del_id) is True

        # 3) Re-sincronizar con feed remoto actualizado (nuevo ETag y cambios remotos)
        feed_v2 = _ics(
            [
                "BEGIN:VEVENT\r\n"
                "UID:ext-keep-edit-1\r\n"
                "DTSTART:20261228T140000Z\r\n"
                "DTEND:20261228T150000Z\r\n"
                "SUMMARY:Reunión modificada remotamente\r\n"
                "END:VEVENT",
                "BEGIN:VEVENT\r\n"
                "UID:ext-local-del-2\r\n"
                "DTSTART:20261228T170000Z\r\n"
                "DTEND:20261228T180000Z\r\n"
                "SUMMARY:Evento no deseado\r\n"
                "END:VEVENT",
                "BEGIN:VEVENT\r\n"
                "UID:ext-brand-new-3\r\n"
                "DTSTART:20261229T140000Z\r\n"
                "DTEND:20261229T150000Z\r\n"
                "SUMMARY:Evento nuevo remoto\r\n"
                "END:VEVENT",
            ]
        )
        fetcher.set_feed(url, feed_v2, etag='"v2"')
        res2 = container.sync_ics_subscriptions_uc.sync_subscription(sub.id, trigger="manual")
        assert res2.run.creados == 1  # Solo el nuevo evento remoto

        with container.create_uow() as uow:
            visible = {ev.titulo for ev in uow.calendar_repo.list_external_sync_events()}
            assert "Reunión ajustada en NEXORA" in visible
            assert "Reunión modificada remotamente" not in visible
            assert "Evento no deseado" not in visible
            assert "Evento nuevo remoto" in visible

        # 4) Eventos propios (PERSONAL) se editan y eliminan normalmente
        own = container.manage_calendar_events_uc.create_event(
            CreateCalendarEventCommand(
                titulo="Cita personal",
                inicio_local=datetime(2026, 12, 28, 15, 0),
                fin_local=datetime(2026, 12, 28, 16, 0),
                tipo_evento=CalendarEventType.PERSONAL,
            )
        )
        assert own.id is not None
        own_edited = container.manage_calendar_events_uc.update_event(
            UpdateCalendarEventCommand(
                event_id=own.id,
                tipo_evento=CalendarEventType.PERSONAL,
                titulo="Cita personal editada",
                inicio_local=datetime(2026, 12, 28, 15, 30),
                fin_local=datetime(2026, 12, 28, 16, 30),
            )
        )
        assert own_edited.titulo == "Cita personal editada"
        assert container.manage_calendar_events_uc.delete_event(own.id) is True

        # 5) Sesiones de Tasks (SESION_TRABAJO) siguen protegidas
        act = container.manage_activities_uc.create_activity(
            CreateActivityCommand(
                nombre="Actividad protegida",
                categoria=TaskCategory.TALLER,
                prioridad=TaskPriority.NORMAL,
                fecha_entrega=date(2027, 1, 3),
                tiempo_estimado_min=60,
            )
        )
        assert act.id is not None
        container.generate_plan_uc.execute(
            GeneratePlanCommand(
                actividad_id=act.id,
                daily_load=build_daily_load_settings_snapshot(container.config),
                reference_today=date(2026, 12, 28),
            )
        )
        with container.create_uow() as uow:
            task_ev = next(
                (
                    ev
                    for ev in uow.calendar_repo.list_events()
                    if ev.tipo_evento == CalendarEventType.SESION_TRABAJO
                ),
                None,
            )
        assert task_ev is not None and task_ev.id is not None
        with pytest.raises(DomainValidationError, match="Tasks"):
            container.manage_calendar_events_uc.delete_event(task_ev.id)
    finally:
        container.shutdown()
