"""Pruebas de regresion especificas para AUD4-NEW-01 (segmentos de continuacion tras medianoche)."""

from __future__ import annotations

from datetime import date, datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from nexora.application.dto.calendar_dto import CreateCalendarEventCommand
from nexora.bootstrap import build_app_container
from nexora.domain.enums.domain_enums import CalendarEventType
from nexora.infrastructure.configuration.snapshots import build_daily_load_settings_snapshot
from nexora.infrastructure.security.keyring_store import InMemoryCredentialStore

TZ_BOGOTA = ZoneInfo("America/Bogota")


def _make_container(root: Path, *, timezone_name: str = "America/Bogota") -> Any:
    c = build_app_container(
        config_dir_override=root / "cfg",
        data_dir_override=root / "data",
    )
    c.credential_store = InMemoryCredentialStore()
    c.ai_service._credential_store = c.credential_store  # type: ignore[attr-defined]
    c.ai_service._on_intelligence_saved = None  # type: ignore[attr-defined]
    c.manage_ics_subscriptions_uc._credential_store = c.credential_store  # type: ignore[attr-defined]
    c.config.locale.timezone = timezone_name
    c.config.notifications.desktop_reminders_enabled = True
    c.config.notifications.notifications_paused = False
    c.config.notifications.reminder_lead_minutes = 15
    return c


def test_aud4_new_01_in_progress_cross_midnight_event_never_triggers_at_0000_while_true_next_day_events_do(
    tmp_path: Path,
) -> None:
    """Reproduce exactamente AUD4-NEW-01: 23:55-00:30 evaluado a las 23:55 no dispara a las 00:00; 00:10 y 00:00 reales si."""
    c = _make_container(tmp_path / "exact_repro")
    try:
        # Evento 1 (caso del defecto): 2026-12-21 23:55 -> 2026-12-22 00:30
        c.manage_calendar_events_uc.create_event(
            CreateCalendarEventCommand(
                tipo_evento=CalendarEventType.PERSONAL,
                titulo="Guardia Nocturna",
                inicio_local=datetime(2026, 12, 21, 23, 55),
                fin_local=datetime(2026, 12, 22, 0, 30),
            )
        )
        # Evento 2 (positivo cruce medianoche): 2026-12-22 00:10 -> 01:00
        c.manage_calendar_events_uc.create_event(
            CreateCalendarEventCommand(
                tipo_evento=CalendarEventType.PERSONAL,
                titulo="Entrega Madrugada 0010",
                inicio_local=datetime(2026, 12, 22, 0, 10),
                fin_local=datetime(2026, 12, 22, 1, 0),
            )
        )
        # Evento 3 (positivo inicio exacto a las 00:00, NO es continuacion): 2026-12-22 00:00 -> 00:45
        c.manage_calendar_events_uc.create_event(
            CreateCalendarEventCommand(
                tipo_evento=CalendarEventType.PERSONAL,
                titulo="Inicio Exacto Medianoche",
                inicio_local=datetime(2026, 12, 22, 0, 0),
                fin_local=datetime(2026, 12, 22, 0, 45),
            )
        )
        # Evento 4 (positivo normal posterior a medianoche): 2026-12-22 00:30 -> 01:30
        c.manage_calendar_events_uc.create_event(
            CreateCalendarEventCommand(
                tipo_evento=CalendarEventType.PERSONAL,
                titulo="Sesion Post Medianoche",
                inicio_local=datetime(2026, 12, 22, 0, 30),
                fin_local=datetime(2026, 12, 22, 1, 30),
            )
        )

        # Verificar metadatos de segmentacion generados por _split_occurrence_by_local_day
        settings = build_daily_load_settings_snapshot(c.config)
        snap = c.query_calendar_uc.query_range(date(2026, 12, 21), date(2026, 12, 22), settings)
        guardia_segs = [o for o in snap.occurrences if o.titulo == "Guardia Nocturna"]
        assert len(guardia_segs) == 2
        assert guardia_segs[0].is_continuation_segment is False
        assert guardia_segs[0].effective_inicio_local == datetime(2026, 12, 21, 23, 55, tzinfo=TZ_BOGOTA)
        assert guardia_segs[0].effective_fin_local == datetime(2026, 12, 22, 0, 30, tzinfo=TZ_BOGOTA)
        assert guardia_segs[1].is_continuation_segment is True
        assert guardia_segs[1].effective_inicio_local == datetime(2026, 12, 21, 23, 55, tzinfo=TZ_BOGOTA)

        sched = c.reminder_scheduler
        sched.reset_notified()

        # A) Evaluacion a las 23:45 (lead=15 -> horizonte 00:00):
        #    Debe disparar Guardia Nocturna (con rango real 23:55-00:30) e Inicio Exacto Medianoche (00:00-00:45).
        at_2345 = sched.check_and_emit(
            reference_now=datetime(2026, 12, 21, 23, 45, tzinfo=TZ_BOGOTA)
        )
        assert len(at_2345) == 2
        guardia_alert = next(a for a in at_2345 if "Guardia Nocturna" in a.message)
        assert "23:55–00:30" in guardia_alert.message
        assert guardia_alert.scheduled_at_iso == datetime(2026, 12, 21, 23, 55, tzinfo=TZ_BOGOTA).isoformat()
        assert any("Inicio Exacto Medianoche" in a.message for a in at_2345)

        # B) Reiniciar deduplicacion y evaluar exactamente a las 23:55 (escenario AUD4-NEW-01):
        #    - Guardia Nocturna (ya iniciada a las 23:55) NO debe disparar por su segmento 00:00-00:30.
        #    - Inicio Exacto Medianoche (00:00) y Entrega Madrugada 0010 (00:10) SI deben disparar.
        sched.reset_notified()
        at_2355 = sched.check_and_emit(
            reference_now=datetime(2026, 12, 21, 23, 55, tzinfo=TZ_BOGOTA)
        )
        msgs_2355 = [a.message for a in at_2355]
        assert not any("Guardia Nocturna" in m for m in msgs_2355)
        assert any("Entrega Madrugada 0010" in m for m in msgs_2355)
        assert any("Inicio Exacto Medianoche" in m for m in msgs_2355)
        assert len(at_2355) == 2

        # C) Evaluar a las 23:59 (4 min despues del inicio de Guardia Nocturna): tampoco dispara Guardia Nocturna
        sched.reset_notified()
        at_2359 = sched.check_and_emit(
            reference_now=datetime(2026, 12, 21, 23, 59, tzinfo=TZ_BOGOTA)
        )
        assert not any("Guardia Nocturna" in a.message for a in at_2359)

        # D) Evaluar a las 00:20 (evento normal que comienza a las 00:30): dispara normalmente
        sched.reset_notified()
        at_0020 = sched.check_and_emit(
            reference_now=datetime(2026, 12, 22, 0, 20, tzinfo=TZ_BOGOTA)
        )
        assert len(at_0020) == 1
        assert "Sesion Post Medianoche" in at_0020[0].message
    finally:
        c.shutdown()


def test_aud4_new_01_recurring_cross_midnight_and_year_end_rollover_with_snooze_dedup_pause(
    tmp_path: Path,
) -> None:
    """Valida series recurrentes que cruzan medianoche, cambio de anio, zona horaria, deduplicacion, snooze y pausa."""
    tz_ny = ZoneInfo("America/New_York")
    c = _make_container(tmp_path / "recurring_nye", timezone_name="America/New_York")
    try:
        # 1) Serie recurrente diaria que cruza medianoche (30 dic, 31 dic y 1 ene: 23:55 -> 00:30)
        c.manage_calendar_events_uc.create_event(
            CreateCalendarEventCommand(
                tipo_evento=CalendarEventType.PERSONAL,
                titulo="Turno Recurrente Nocturno",
                inicio_local=datetime(2026, 12, 30, 23, 55),
                fin_local=datetime(2026, 12, 31, 0, 30),
                recurrencia_rrule="FREQ=DAILY;COUNT=3",
                timezone_name="America/New_York",
            )
        )
        # 2) Evento de anio nuevo que comienza a las 00:10 del 2027-01-01
        c.manage_calendar_events_uc.create_event(
            CreateCalendarEventCommand(
                tipo_evento=CalendarEventType.PERSONAL,
                titulo="Brindis Anio Nuevo",
                inicio_local=datetime(2027, 1, 1, 0, 10),
                fin_local=datetime(2027, 1, 1, 1, 0),
                timezone_name="America/New_York",
            )
        )

        sched = c.reminder_scheduler
        sched.reset_notified()

        # Dia 1 (30 dic 23:45) -> dispara 1 sola alerta para la instancia del 30 dic
        d1_pre = sched.check_and_emit(reference_now=datetime(2026, 12, 30, 23, 45, tzinfo=tz_ny))
        assert len(d1_pre) == 1
        assert "Turno Recurrente Nocturno" in d1_pre[0].message
        assert "23:55–00:30" in d1_pre[0].message

        # Deduplicacion inmediata
        assert sched.check_and_emit(reference_now=datetime(2026, 12, 30, 23, 45, tzinfo=tz_ny)) == []

        # Dia 1 ya iniciado (30 dic 23:55, aun tras reset) -> 0 alertas (no dispara segmento 00:00 del 31 dic)
        sched.reset_notified()
        d1_started = sched.check_and_emit(reference_now=datetime(2026, 12, 30, 23, 55, tzinfo=tz_ny))
        assert d1_started == []

        # Fin de anio (31 dic 23:45) -> dispara 1 sola alerta para la instancia del 31 dic (Brindis 00:10 esta a 25m)
        nye_2345 = sched.check_and_emit(reference_now=datetime(2026, 12, 31, 23, 45, tzinfo=tz_ny))
        assert len(nye_2345) == 1
        assert "Turno Recurrente Nocturno" in nye_2345[0].message

        # Fin de anio (31 dic 23:55) -> instancia 31 dic ya inicio (NO dispara por 00:00 del 1 ene);
        # SOLO dispara Brindis Anio Nuevo (00:10 del 2027-01-01)
        nye_2355 = sched.check_and_emit(reference_now=datetime(2026, 12, 31, 23, 55, tzinfo=tz_ny))
        assert len(nye_2355) == 1
        assert "Brindis Anio Nuevo" in nye_2355[0].message

        # Snooze de 5 min sobre Brindis Anio Nuevo: silencio a 23:58, re-dispara a 00:01 del 2027-01-01
        brindis_key = nye_2355[0].reminder_key
        sched.snooze(brindis_key, minutes=5, reference_now=datetime(2026, 12, 31, 23, 55, tzinfo=tz_ny))
        assert sched.check_and_emit(reference_now=datetime(2026, 12, 31, 23, 58, tzinfo=tz_ny)) == []
        after_snooze = sched.check_and_emit(reference_now=datetime(2027, 1, 1, 0, 1, tzinfo=tz_ny))
        assert len(after_snooze) == 1
        assert after_snooze[0].reminder_key == brindis_key

        # Pausa global suprime todos los recordatorios incluso en cruce de fin de anio
        sched.reset_notified()
        c.config.notifications.notifications_paused = True
        assert sched.check_and_emit(reference_now=datetime(2026, 12, 31, 23, 55, tzinfo=tz_ny)) == []
    finally:
        c.shutdown()
