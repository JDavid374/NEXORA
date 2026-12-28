"""Pruebas de integracion y E2E de Fase 6 (v1.2.1 sin OAuth): suscripciones HTTPS .ics, disponibilidad, ICS y QML."""

from __future__ import annotations

import contextlib
import os
import sqlite3
from datetime import UTC, date, datetime, time
from pathlib import Path

from alembic import command
from PySide6.QtCore import QtMsgType, QUrl, qInstallMessageHandler
from PySide6.QtQml import QQmlApplicationEngine, QQmlComponent

from nexora.application.dto.calendar_dto import UpdateCalendarEventCommand
from nexora.application.dto.sync_dto import (
    AddIcsSubscriptionCommand,
    DeleteIcsSubscriptionCommand,
    ExportIcsCommand,
    UpdateIcsSubscriptionCommand,
    UpsertNotificationPrefCommand,
)
from nexora.application.dto.tasks_dto import (
    CreateActivityCommand,
    GeneratePlanCommand,
)
from nexora.bootstrap import build_app_container, wire_qml_engine
from nexora.domain.entities.sync import IcsFetchResult
from nexora.domain.enums.domain_enums import (
    CalendarEventType,
    NotificationChannel,
    SyncConnectionStatus,
    SyncProvider,
    SyncRunStatus,
    TaskCategory,
    TaskPriority,
)
from nexora.domain.exceptions.errors import SyncNetworkUncertainError
from nexora.infrastructure.persistence.database.engine import build_alembic_config
from nexora.presentation.viewmodels.calendar_vm import build_daily_load_settings_snapshot
from tests.conftest import teardown_qml_session


class _FakeIcsFeedFetcher:
    """Simulador determinista de feeds iCalendar HTTPS con soporte ETag / 304 / fallos."""

    def __init__(self) -> None:
        self.feeds: dict[str, tuple[bytes, str]] = {}
        self.fail_urls: set[str] = set()
        self.calls: list[tuple[str, str | None]] = []

    def set_feed(self, url: str, content: bytes, etag: str) -> None:
        self.feeds[url] = (content, etag)

    def fetch_ics_feed(
        self,
        url: str,
        *,
        etag: str | None = None,
        last_modified: str | None = None,
    ) -> IcsFetchResult:
        self.calls.append((url, etag))
        if url in self.fail_urls:
            raise SyncNetworkUncertainError("Timeout simulado descargando feed remoto.")
        if url not in self.feeds:
            raise SyncNetworkUncertainError("Feed no configurado en prueba.")
        raw, current_etag = self.feeds[url]
        if etag and etag == current_etag:
            return IcsFetchResult(
                status_code=304,
                not_modified=True,
                raw_bytes=b"",
                etag=current_etag,
                last_modified=last_modified,
                content_length=0,
            )
        return IcsFetchResult(
            status_code=200,
            not_modified=False,
            raw_bytes=raw,
            etag=current_etag,
            last_modified="Wed, 16 Dec 2026 12:00:00 GMT",
            content_length=len(raw),
        )


def _ics_bytes(events_blocks: list[str]) -> bytes:
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//NEXORA E2E//ES",
        *events_blocks,
        "END:VCALENDAR",
    ]
    return ("\r\n".join(lines) + "\r\n").encode("utf-8")


def test_alembic_migration_0011_to_0012_and_downgrade(tmp_path: Path) -> None:
    """Verifica transicion segura 20261214_0010 -> 0011 -> 0012 -> 0011 -> head."""
    db_file = tmp_path / "phase6_mig.db"
    cfg = build_alembic_config(db_file)
    command.upgrade(cfg, "20261214_0010")
    command.upgrade(cfg, "20261216_0011")

    with contextlib.closing(sqlite3.connect(db_file)) as con:
        tables_0011 = {
            r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }
        assert {"conexiones_externas", "eventos_externos", "registros_sincronizacion"}.issubset(
            tables_0011
        )

    command.upgrade(cfg, "head")
    with contextlib.closing(sqlite3.connect(db_file)) as con:
        tables_head = {
            r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }
        assert "conexiones_externas" in tables_head
        assert "registros_sincronizacion" in tables_head
        assert "configuraciones_notificacion" in tables_head
        assert "eventos_externos" not in tables_head
        cols = {
            r[1] for r in con.execute("PRAGMA table_info(conexiones_externas)")
        }
        assert {"keyring_ref_id", "url_masked", "etag_http", "last_modified_http", "habilitada"}.issubset(
            cols
        )

    # Downgrade a 0011 y re-upgrade a head sin perdida
    command.downgrade(cfg, "20261216_0011")
    with contextlib.closing(sqlite3.connect(db_file)) as con:
        tables_back = {
            r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }
        assert "eventos_externos" in tables_back
    command.upgrade(cfg, "head")


def test_phase6_zero_oauth_e2e_subscriptions_availability_readonly_and_export(
    tmp_path: Path,
) -> None:
    """Flujo E2E completo de suscripciones HTTPS .ics, Zero-Leak, disponibilidad, 304 y export ICS."""
    container = build_app_container(ephemeral=True)
    try:
        fake_fetcher = _FakeIcsFeedFetcher()
        container.sync_ics_subscriptions_uc._fetcher = fake_fetcher  # type: ignore[attr-defined]

        # 1) Dos suscripciones (Google + Outlook) con el MISMO raw UID para probar aislamiento
        google_secret_url = (
            "webcal://calendar.google.com/calendar/ical/"
            "student%40gmail.com/private-supersecretgoogle000111222/basic.ics"
        )
        outlook_secret_url = (
            "https://outlook.live.com/owa/calendar/"
            "11111111-2222-3333-4444-555555555555/supersecretoutlook999888/calendar.ics"
        )

        sub_google = container.manage_ics_subscriptions_uc.add_subscription(
            AddIcsSubscriptionCommand(
                nombre="Google Personal",
                url=google_secret_url,
                color_hex="#0E7490",
            )
        )
        sub_outlook = container.manage_ics_subscriptions_uc.add_subscription(
            AddIcsSubscriptionCommand(
                nombre="Outlook Trabajo",
                url=outlook_secret_url,
                color_hex="#2563EB",
            )
        )
        assert sub_google.id is not None and sub_outlook.id is not None
        assert sub_google.proveedor == SyncProvider.GOOGLE_ICAL
        assert sub_outlook.proveedor == SyncProvider.OUTLOOK_ICAL
        assert "supersecretgoogle000111222" not in sub_google.url_masked
        assert "supersecretoutlook999888" not in sub_outlook.url_masked

        # Zero-Leak: las URLs secretas existen en credential_store y JAMAS en SQLite
        normalized_g = google_secret_url.replace("webcal://", "https://", 1)
        assert container.credential_store.get_secret(sub_google.keyring_ref_id) == normalized_g
        assert container.credential_store.get_secret(sub_outlook.keyring_ref_id) == outlook_secret_url

        db_bytes = container.paths.db_file.read_bytes()
        assert b"supersecretgoogle000111222" not in db_bytes
        assert b"supersecretoutlook999888" not in db_bytes

        # 2) Preparar feeds con serie recurrente + excepcion + cancelacion + evento normal
        # Fecha base: lunes 2026-12-21 (hora Bogota UTC-5 -> 09:00-11:00 local = 14:00-16:00 UTC)
        google_ics_v1 = _ics_bytes(
            [
                "BEGIN:VEVENT\r\n"
                "UID:shared-uid-001\r\n"
                "DTSTART:20261221T140000Z\r\n"
                "DTEND:20261221T160000Z\r\n"
                "RRULE:FREQ=WEEKLY;COUNT=3\r\n"
                "SUMMARY:Cita medica recurrente\r\n"
                "END:VEVENT",
                "BEGIN:VEVENT\r\n"
                "UID:shared-uid-001\r\n"
                "RECURRENCE-ID:20261228T140000Z\r\n"
                "DTSTART:20261228T160000Z\r\n"
                "DTEND:20261228T173000Z\r\n"
                "SUMMARY:Cita medica reprogramada\r\n"
                "END:VEVENT",
                "BEGIN:VEVENT\r\n"
                "UID:google-cancel-002\r\n"
                "DTSTART:20261222T140000Z\r\n"
                "DTEND:20261222T150000Z\r\n"
                "STATUS:CANCELLED\r\n"
                "SUMMARY:Cancelado remoto\r\n"
                "END:VEVENT",
                "BEGIN:VEVENT\r\n"
                "UID:google-extra-003\r\n"
                "DTSTART:20261223T190000Z\r\n"
                "DTEND:20261223T200000Z\r\n"
                "SUMMARY:Turno temporal\r\n"
                "END:VEVENT",
            ]
        )
        outlook_ics_v1 = _ics_bytes(
            [
                "BEGIN:VEVENT\r\n"
                "UID:shared-uid-001\r\n"
                "DTSTART:20261221T190000Z\r\n"
                "DTEND:20261221T210000Z\r\n"
                "SUMMARY:Reunion laboral Outlook\r\n"
                "END:VEVENT",
            ]
        )
        fake_fetcher.set_feed(normalized_g, google_ics_v1, etag='"g-etag-1"')
        fake_fetcher.set_feed(outlook_secret_url, outlook_ics_v1, etag='"o-etag-1"')

        # 3) Sincronizar todas las suscripciones activas
        sync_res1 = container.sync_ics_subscriptions_uc.sync_all_active(trigger="manual")
        assert sync_res1.total_errors == 0
        assert sync_res1.total_created >= 4  # master + excepcion + extra + outlook

        with container.create_uow() as uow:
            ext_events = uow.calendar_repo.list_external_sync_events()
            ext_titles = {ev.titulo for ev in ext_events}
            assert "Cita medica recurrente" in ext_titles
            assert "Cita medica reprogramada" in ext_titles
            assert "Turno temporal" in ext_titles
            assert "Reunion laboral Outlook" in ext_titles
            assert "Cancelado remoto" not in ext_titles

        # 4) Edicion y eliminacion local protegida sobre eventos EXTERNO_SYNC
        google_event_id = next(
            ev.id for ev in ext_events if ev.titulo == "Cita medica recurrente" and ev.id is not None
        )
        edited_ext = container.manage_calendar_events_uc.update_event(
            UpdateCalendarEventCommand(
                event_id=google_event_id,
                tipo_evento=CalendarEventType.EXTERNO_SYNC,
                titulo="Cita medica (editada en NEXORA)",
                inicio_local=datetime(2026, 12, 21, 9, 0),
                fin_local=datetime(2026, 12, 21, 11, 0),
                recurrencia_rrule="FREQ=WEEKLY;COUNT=3",
            )
        )
        assert edited_ext.tipo_evento == CalendarEventType.EXTERNO_SYNC
        assert edited_ext.editado_localmente is True
        assert edited_ext.titulo == "Cita medica (editada en NEXORA)"

        extra_event_id = next(
            ev.id for ev in ext_events if ev.titulo == "Turno temporal" and ev.id is not None
        )
        assert container.manage_calendar_events_uc.delete_event(extra_event_id) is True
        with container.create_uow() as uow:
            visible_titles = {ev.titulo for ev in uow.calendar_repo.list_external_sync_events()}
            assert "Turno temporal" not in visible_titles
            assert "Cita medica (editada en NEXORA)" in visible_titles

        # 5) AvailabilityEngine integra EXTERNO_SYNC y bloquea 09:00-11:00 y 14:00-16:00 del 2026-12-21
        avail = container.query_calendar_uc.query_range(
            date(2026, 12, 21),
            date(2026, 12, 21),
            build_daily_load_settings_snapshot(container.config),
        )
        ext_occs = [
            o for o in avail.occurrences if o.tipo_evento == CalendarEventType.EXTERNO_SYNC
        ]
        assert len(ext_occs) == 2
        assert any(
            o.inicio_local.time() == time(9, 0) and o.fin_local.time() == time(11, 0)
            for o in ext_occs
        )
        assert any(
            o.inicio_local.time() == time(14, 0) and o.fin_local.time() == time(16, 0)
            for o in ext_occs
        )
        # Ningun hueco libre debe solapar 09:00-11:00 (540..660 min) ni 14:00-16:00 (840..960 min)
        assert len(avail.daily_summaries) == 1
        for slot in avail.daily_summaries[0].free_slots:
            assert not (slot.inicio_min < 660 and slot.fin_min > 540)
            assert not (slot.inicio_min < 960 and slot.fin_min > 840)

        # 6) Re-sincronizacion con mismo ETag => 304 Not Modified y 0 duplicados
        sync_res2 = container.sync_ics_subscriptions_uc.sync_all_active(trigger="auto")
        assert sync_res2.total_not_modified == 2
        assert sync_res2.total_created == 0
        assert all(r.run.estado == SyncRunStatus.NOT_MODIFIED for r in sync_res2.results)

        # 7) Evento eliminado en feed remoto => se elimina localmente sin tocar actividades de Tasks
        created_act = container.manage_activities_uc.create_activity(
            CreateActivityCommand(
                nombre="Taller de Integracion Sync",
                categoria=TaskCategory.TALLER,
                prioridad=TaskPriority.NORMAL,
                fecha_entrega=date(2026, 12, 24),
                hora_entrega=time(18, 0),
                tiempo_estimado_min=90,
                objetivos="Validar que las actividades locales no se tocan con Sync",
            )
        )
        assert created_act.id is not None
        container.generate_plan_uc.execute(
            GeneratePlanCommand(
                actividad_id=created_act.id,
                daily_load=build_daily_load_settings_snapshot(container.config),
                reference_today=date(2026, 12, 21),
            )
        )

        # Quitamos google-extra-003 del feed remoto con nuevo ETag
        google_ics_v2 = _ics_bytes(
            [
                "BEGIN:VEVENT\r\n"
                "UID:shared-uid-001\r\n"
                "DTSTART:20261221T140000Z\r\n"
                "DTEND:20261221T160000Z\r\n"
                "RRULE:FREQ=WEEKLY;COUNT=3\r\n"
                "SUMMARY:Cita medica actualizada\r\n"
                "END:VEVENT",
            ]
        )
        fake_fetcher.set_feed(normalized_g, google_ics_v2, etag='"g-etag-2"')
        sync_g3 = container.sync_ics_subscriptions_uc.sync_subscription(sub_google.id, trigger="manual")
        assert sync_g3.run.estado == SyncRunStatus.SUCCESS
        assert sync_g3.run.eliminados >= 1

        with container.create_uow() as uow:
            titles_after = {ev.titulo for ev in uow.calendar_repo.list_external_sync_events()}
            # La edicion local se conserva frente a la re-sincronizacion remota
            assert "Cita medica (editada en NEXORA)" in titles_after
            assert "Cita medica actualizada" not in titles_after
            assert "Turno temporal" not in titles_after
            assert "Reunion laboral Outlook" in titles_after
            assert uow.tasks_repo.get_activity(created_act.id) is not None

        # 8) Fallo de red marca suscripcion en ERROR sin filtrar secreto
        fake_fetcher.fail_urls.add(outlook_secret_url)
        fail_res = container.sync_ics_subscriptions_uc.sync_subscription(sub_outlook.id, trigger="manual")
        assert fail_res.run.estado == SyncRunStatus.FAILED
        assert fail_res.subscription.estado == SyncConnectionStatus.ERROR
        assert "supersecretoutlook999888" not in fail_res.subscription.last_error
        fake_fetcher.fail_urls.clear()

        # 9) Exportacion .ics con preferencia individual de 15 min y default 5 min
        container.manage_ics_subscriptions_uc.upsert_notification_pref(
            UpsertNotificationPrefCommand(
                entidad_tipo="actividad",
                entidad_id=created_act.id,
                habilitada=True,
                anticipacion_min=15,
                canal=NotificationChannel.AMBOS,
            )
        )
        export_path = tmp_path / "export_e2e.ics"
        exp = container.export_ics_uc.execute(
            ExportIcsCommand(
                destination=export_path,
                timezone_name="America/Bogota",
                default_reminder_minutes=5,
                reference_now_utc=datetime(2026, 12, 20, 12, 0, tzinfo=UTC),
            )
        )
        assert exp.exported_count >= 2
        assert exp.deadlines_count >= 1
        assert exp.work_sessions_count >= 1
        exported_text = export_path.read_text(encoding="utf-8")
        assert "TRIGGER:-PT15M" in exported_text
        assert "TRIGGER:-PT5M" in exported_text

        # 10) Pausar y eliminar suscripcion Google borra secreto en keyring y solo sus eventos
        paused = container.manage_ics_subscriptions_uc.update_subscription(
            UpdateIcsSubscriptionCommand(subscription_id=sub_google.id, habilitada=False)
        )
        assert paused.estado == SyncConnectionStatus.PAUSADA

        del_res = container.manage_ics_subscriptions_uc.delete_subscription(
            DeleteIcsSubscriptionCommand(subscription_id=sub_google.id, remove_local_events=True)
        )
        assert del_res.deleted is True
        assert del_res.removed_local_events >= 1
        assert container.credential_store.get_secret(sub_google.keyring_ref_id) is None

        with container.create_uow() as uow:
            remaining_ext = uow.calendar_repo.list_external_sync_events()
            assert all(ev.titulo == "Reunion laboral Outlook" for ev in remaining_ext)
            assert uow.tasks_repo.get_activity(created_act.id) is not None
    finally:
        container.shutdown()


def test_phase6_qml_sync_and_dashboard_zero_warnings() -> None:
    """Verifica carga headless sin errores ni advertencias de SyncShellPage (4 tabs + 4 guias) y Dashboard."""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    os.environ.setdefault("QT_QUICK_CONTROLS_STYLE", "Basic")

    from PySide6.QtGui import QGuiApplication

    app = QGuiApplication.instance() or QGuiApplication([])
    assert app is not None

    qml_warnings: list[str] = []

    def _msg_handler(msg_type: QtMsgType, _ctx: object, message: str) -> None:
        if msg_type in (
            QtMsgType.QtWarningMsg,
            QtMsgType.QtCriticalMsg,
            QtMsgType.QtFatalMsg,
        ) and ("QML" in message or ".qml" in message or "SyncShellPage" in message):
            qml_warnings.append(message)

    previous_handler = qInstallMessageHandler(_msg_handler)
    container = build_app_container(ephemeral=True)
    engine = QQmlApplicationEngine()
    try:
        wire_qml_engine(engine, container)

        qml_root = (
            Path(__file__).resolve().parents[2]
            / "src"
            / "nexora"
            / "presentation"
            / "qml"
            / "pages"
        )

        # 1) SyncShellPage.qml — recorrer sus 4 pestañas, 4 proveedores y 4 guías de exportación (AUD4-O01)
        sync_comp = QQmlComponent(engine, QUrl.fromLocalFile(str(qml_root / "sync" / "SyncShellPage.qml")))
        assert not sync_comp.isError(), f"Errores QML SyncShellPage: {sync_comp.errorString()}"
        sync_obj = sync_comp.create()
        assert sync_obj is not None
        for guide_idx in (0, 1, 2, 3):
            assert sync_obj.setProperty("selectedProviderIndex", guide_idx) is True
            assert sync_obj.property("selectedProviderIndex") == guide_idx
            assert sync_obj.setProperty("selectedExportGuideIndex", guide_idx) is True
            assert sync_obj.property("selectedExportGuideIndex") == guide_idx
            app.processEvents()
        for tab_idx in (0, 1, 2, 3):
            assert sync_obj.setProperty("activeTab", tab_idx) is True
            assert sync_obj.property("activeTab") == tab_idx
            app.processEvents()
        sync_obj.deleteLater()
        app.processEvents()

        # 2) DashboardPage.qml
        dash_comp = QQmlComponent(engine, QUrl.fromLocalFile(str(qml_root / "DashboardPage.qml")))
        assert not dash_comp.isError(), f"Errores QML DashboardPage: {dash_comp.errorString()}"
        dash_obj = dash_comp.create()
        assert dash_obj is not None
        app.processEvents()
        dash_obj.deleteLater()
        app.processEvents()

        assert qml_warnings == [], f"Advertencias QML inesperadas: {qml_warnings}"
    finally:
        try:
            teardown_qml_session(engine, container)
        finally:
            qInstallMessageHandler(previous_handler)
