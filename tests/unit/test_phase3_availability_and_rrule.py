"""Pruebas unitarias de Fase 3: RRULE + excepciones, AvailabilityEngine (6 niveles) y LoadBalancer."""

from __future__ import annotations

from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo

from nexora.domain.entities.calendar import (
    CapacidadDiaria,
    EventoCalendario,
    StudyTimeWindow,
)
from nexora.domain.entities.schedule import CandidateGroup, CandidateSession
from nexora.domain.enums.domain_enums import (
    CalendarEventType,
    DailyLoadWarningCode,
    GroupCategory,
    LocationZone,
)
from nexora.domain.services.availability_engine import AvailabilityEngine
from nexora.domain.services.load_balancer import LoadBalancer
from nexora.domain.services.rrule_expander import (
    expand_calendar_events,
    project_active_schedule_classes,
)

BOGOTA = ZoneInfo("America/Bogota")


def _utc(y: int, m: int, d: int, hh: int, mm: int) -> datetime:
    return datetime(y, m, d, hh, mm, tzinfo=BOGOTA).astimezone(UTC)


def test_rrule_expansion_with_exdates_and_rescheduled_exception_in_bogota() -> None:
    """Expande RRULE semanal, omite exdate (festivo) y sustituye fecha reprogramada sin duplicar."""
    parent = EventoCalendario(
        id=1,
        usuario_id=1,
        tipo_evento=CalendarEventType.PERSONAL,
        titulo="Semillero IA",
        inicio_utc=_utc(2026, 12, 7, 14, 0),  # Lunes 7 dic
        fin_utc=_utc(2026, 12, 7, 16, 0),
        recurrencia_rrule="FREQ=WEEKLY;BYDAY=MO,WE;COUNT=6",
        exdates=(date(2026, 12, 9),),  # Miercoles 9 cancelado
    )
    # Lunes 14 reprogramado al martes 15 de 16:00 a 18:00
    rescheduled_child = EventoCalendario(
        id=2,
        usuario_id=1,
        tipo_evento=CalendarEventType.PERSONAL,
        titulo="Semillero IA (reprogramado)",
        inicio_utc=_utc(2026, 12, 15, 16, 0),
        fin_utc=_utc(2026, 12, 15, 18, 0),
        recurrencia_padre_id=1,
        recurrence_instance_date=date(2026, 12, 14),
    )

    occs = expand_calendar_events(
        [parent, rescheduled_child],
        date(2026, 12, 7),
        date(2026, 12, 23),
        timezone_name="America/Bogota",
    )
    dates_found = [o.inicio_local.date() for o in occs]
    # Serie original: 7(L), 9(X-exdate), 14(L-sustituido), 16(X), 21(L), 23(X) + hijo el 15(M)
    assert date(2026, 12, 7) in dates_found
    assert date(2026, 12, 9) not in dates_found
    assert date(2026, 12, 14) not in dates_found
    assert date(2026, 12, 15) in dates_found
    assert date(2026, 12, 16) in dates_found
    assert date(2026, 12, 21) in dates_found
    assert date(2026, 12, 23) in dates_found
    child_occ = next(o for o in occs if o.inicio_local.date() == date(2026, 12, 15))
    assert child_occ.is_rescheduled_exception is True
    assert child_occ.inicio_local.hour == 16


def test_midnight_crossing_event_splits_cleanly_into_two_local_days() -> None:
    """Un evento que cruza medianoche en America/Bogota se recorta exactamente por dia local."""
    ev = EventoCalendario(
        id=10,
        usuario_id=1,
        tipo_evento=CalendarEventType.PERSONAL,
        titulo="Hackathon nocturno",
        inicio_utc=_utc(2026, 12, 10, 22, 0),
        fin_utc=_utc(2026, 12, 11, 2, 0),
    )
    occs = expand_calendar_events([ev], date(2026, 12, 10), date(2026, 12, 11))
    assert len(occs) == 2
    assert occs[0].inicio_local.date() == date(2026, 12, 10)
    assert occs[0].inicio_local.hour == 22
    assert occs[1].inicio_local.date() == date(2026, 12, 11)
    assert occs[1].inicio_local.hour == 0
    assert occs[1].fin_local.hour == 2


def test_class_projection_respects_validity_range_and_holiday_cancellation() -> None:
    """Clases activas respetan [fecha_inicio, fecha_fin] y liberan disponibilidad en dias cancelados."""
    ses = CandidateSession(
        sesion_id=77,
        grupo_id=10,
        asignatura_codigo="SS463",
        asignatura_nombre="BASE DE DATOS",
        codigo_canonico="01-CAMPUS",
        categoria_grupo=GroupCategory.CAMPUS,
        disciplina_detectada=None,
        dia_semana=1,  # Lunes
        hora_inicio_min=480,  # 08:00
        hora_fin_min=600,  # 10:00
        hora_texto_raw="08:00 - 09:59",
        fecha_inicio=date(2026, 12, 1),
        fecha_fin=date(2026, 12, 20),
        ubicacion_canonica="303-INFORMATICA",
        zona_sede=LocationZone.CAMPUS_PRINCIPAL,
        es_nref=False,
    )
    grp = CandidateGroup(
        grupo_id=10,
        periodo_id=1,
        asignatura_id=1,
        asignatura_codigo="SS463",
        asignatura_nombre="BASE DE DATOS",
        codigo_canonico="01-CAMPUS",
        categoria_grupo=GroupCategory.CAMPUS,
        disciplina_detectada=None,
        activo_en_ultima_oferta=True,
        sesiones=(ses,),
    )
    holiday_cancel = EventoCalendario(
        id=99,
        usuario_id=1,
        tipo_evento=CalendarEventType.CLASE,
        titulo="Clase cancelada",
        descripcion="__class_cancel__",
        inicio_utc=_utc(2026, 12, 14, 0, 0),
        fin_utc=_utc(2026, 12, 14, 0, 30),
        bloquea_disponibilidad=False,
        referencia_entidad_id=77,
        exdates=(date(2026, 12, 14),),
        recurrence_instance_date=date(2026, 12, 14),
    )

    projected = project_active_schedule_classes(
        [grp],
        {},
        [holiday_cancel],
        date(2026, 12, 1),
        date(2026, 12, 31),
    )
    # Lunes de diciembre dentro de [1..20]: 7 y 14 (pero 14 cancelado); 21 y 28 fuera de vigencia
    assert [o.instance_date for o in projected] == [date(2026, 12, 7)]


def test_availability_engine_six_levels_and_never_fills_100_percent_free_buffer() -> None:
    """Verifica jerarquia de 6 niveles, reserva libre protegida, dias de descanso y precedencia."""
    engine = AvailabilityEngine(
        max_daily_work_hours=4.0,
        max_daily_sessions=4,
        min_session_minutes=30,
        max_session_minutes=120,
        break_between_sessions_minutes=15,
        max_consecutive_sessions=2,
        reserved_free_buffer_minutes=60,
        rest_days=("sunday",),
        preferred_study_windows=(StudyTimeWindow(480, 720), StudyTimeWindow(840, 1080)),
        day_start_min=360,  # 06:00
        day_end_min=1320,  # 22:00 (16h = 960 min)
    )

    day = date(2026, 12, 8)  # Martes
    events = [
        # Nivel 1: Clase 08:00-10:00 (120 min)
        EventoCalendario(
            id=1,
            usuario_id=1,
            tipo_evento=CalendarEventType.CLASE,
            titulo="Calculo",
            inicio_utc=_utc(2026, 12, 8, 8, 0),
            fin_utc=_utc(2026, 12, 8, 10, 0),
        ),
        # Nivel 2: Evento personal bloqueante 10:00-12:00 (120 min)
        EventoCalendario(
            id=2,
            usuario_id=1,
            tipo_evento=CalendarEventType.PERSONAL,
            titulo="Cita medica",
            inicio_utc=_utc(2026, 12, 8, 10, 0),
            fin_utc=_utc(2026, 12, 8, 12, 0),
            bloquea_disponibilidad=True,
        ),
        # Nivel 2: Evento .ics offline bloqueante 14:00-16:00 (120 min)
        EventoCalendario(
            id=3,
            usuario_id=1,
            tipo_evento=CalendarEventType.ICS_IMPORTADO,
            titulo="Reunion externa",
            inicio_utc=_utc(2026, 12, 8, 14, 0),
            fin_utc=_utc(2026, 12, 8, 16, 0),
            bloquea_disponibilidad=True,
        ),
        # Evento no bloqueante (NO debe reducir disponibilidad)
        EventoCalendario(
            id=4,
            usuario_id=1,
            tipo_evento=CalendarEventType.PERSONAL,
            titulo="Recordatorio informativo",
            inicio_utc=_utc(2026, 12, 8, 16, 0),
            fin_utc=_utc(2026, 12, 8, 18, 0),
            bloquea_disponibilidad=False,
        ),
        # Nivel 4: Sesion de trabajo ya confirmada 16:00-17:00 (60 min)
        EventoCalendario(
            id=5,
            usuario_id=1,
            tipo_evento=CalendarEventType.SESION_TRABAJO,
            titulo="Taller BD",
            inicio_utc=_utc(2026, 12, 8, 16, 0),
            fin_utc=_utc(2026, 12, 8, 17, 0),
        ),
        # Evento EXTERNO_SYNC debe ignorarse en modo MVP offline
        EventoCalendario(
            id=6,
            usuario_id=1,
            tipo_evento=CalendarEventType.EXTERNO_SYNC,
            titulo="Sync futuro",
            inicio_utc=_utc(2026, 12, 8, 18, 0),
            fin_utc=_utc(2026, 12, 8, 20, 0),
        ),
    ]
    occs = expand_calendar_events(events, day, day)
    summary = engine.evaluate_day(day, occs)

    assert summary.class_minutes == 120
    assert summary.personal_blocking_minutes == 120
    assert summary.ics_blocking_minutes == 120
    assert summary.work_session_minutes == 60
    assert summary.work_session_count == 1
    # 960 - (120+120+120+60) = 540 min libres brutos; reserva 60 min -> 480 utiles
    assert summary.raw_free_minutes == 540
    assert summary.usable_free_minutes == 480
    # Tope diario 4h (240 min) ya superado por 420 min comprometidos (7.0 h) -> 0 min restantes
    assert summary.remaining_work_capacity_minutes == 0
    assert any(w.code == DailyLoadWarningCode.MAX_DAILY_HOURS_EXCEEDED for w in summary.warnings)
    assert summary.remaining_session_slots == 3

    # Si el usuario sube el tope diario a 8.0 h (480 min) para ese dia -> 480 - 420 = 60 min restantes
    high_cap_ov = CapacidadDiaria(id=99, usuario_id=1, fecha_especifica=day, max_horas=8.0)
    summary_high_cap = engine.evaluate_day(day, occs, [high_cap_ov])
    assert summary_high_cap.remaining_work_capacity_minutes == 60

    # Domingo (dia de descanso por defecto) -> 0 capacidad y DailyLoadWarning REST_DAY
    sunday_summary = engine.evaluate_day(date(2026, 12, 13), [])
    assert sunday_summary.policy.es_dia_descanso is True
    assert sunday_summary.remaining_work_capacity_minutes == 0
    assert any(w.code == DailyLoadWarningCode.REST_DAY for w in sunday_summary.warnings)
    assert len(sunday_summary.warnings[0].alternatives) == 3

    # Override por fecha especifica gana sobre dia de semana y sobre global
    weekday_ov = CapacidadDiaria(id=1, usuario_id=1, dia_semana=2, max_horas=2.0, reserva_libre_min=90)
    date_ov = CapacidadDiaria(
        id=2, usuario_id=1, fecha_especifica=day, max_horas=5.0, reserva_libre_min=120
    )
    resolved = engine.resolve_policy(day, [weekday_ov, date_ov])
    assert resolved.override_source == "date"
    assert resolved.max_daily_work_hours == 5.0
    assert resolved.reserved_free_buffer_minutes == 120


def test_load_balancer_enforces_caps_breaks_consecutive_limit_and_free_buffer() -> None:
    """LoadBalancer respeta tope diario, descansos, sesiones consecutivas, reserva libre y emite warnings."""
    engine = AvailabilityEngine(
        max_daily_work_hours=3.0,  # 180 min max por dia
        max_daily_sessions=3,
        min_session_minutes=30,
        max_session_minutes=60,
        break_between_sessions_minutes=15,
        max_consecutive_sessions=2,
        reserved_free_buffer_minutes=60,
        rest_days=("sunday",),
        preferred_study_windows=(StudyTimeWindow(480, 720), StudyTimeWindow(840, 1080)),
    )
    balancer = LoadBalancer(engine)

    # Pedimos 240 min en 1 solo dia con tope de 180 min -> programa max 180 min en 3 sesiones y avisa 60 faltantes
    target_day = date(2026, 12, 9)  # Miercoles libre
    res = balancer.propose_work_sessions(
        total_minutes_needed=240,
        start_day=target_day,
        end_day=target_day,
        existing_occurrences=[],
        preferred_session_minutes=60,
    )

    assert res.scheduled_minutes == 180
    assert res.remaining_unscheduled_minutes == 60
    assert len(res.proposals) == 3
    # Verificar descansos: entre sesion 1 y 2 >= 15 min; tras 2 consecutivas, entre 2 y 3 >= 30 min
    p0, p1, p2 = res.proposals
    assert (p1.inicio_min - p0.fin_min) >= 15
    assert (p2.inicio_min - p1.fin_min) >= 30
    assert any(w.code == DailyLoadWarningCode.NO_AVAILABLE_SLOT for w in res.warnings)
    warn = next(w for w in res.warnings if w.code == DailyLoadWarningCode.NO_AVAILABLE_SLOT)
    assert len(warn.alternatives) == 3

    # Nunca llena el 100% de un dia casi ocupado cuando queda solo la reserva libre
    tight_day = date(2026, 12, 10)
    # Ocupamos 06:00–21:00 (15 h = 900 min), quedando solo 60 min == reserved_free_buffer_minutes
    busy_ev = EventoCalendario(
        id=20,
        usuario_id=1,
        tipo_evento=CalendarEventType.PERSONAL,
        titulo="Jornada completa",
        inicio_utc=_utc(2026, 12, 10, 6, 0),
        fin_utc=_utc(2026, 12, 10, 21, 0),
    )
    tight_occs = expand_calendar_events([busy_ev], tight_day, tight_day)
    res_tight = balancer.propose_work_sessions(
        total_minutes_needed=60,
        start_day=tight_day,
        end_day=tight_day,
        existing_occurrences=tight_occs,
    )
    assert res_tight.scheduled_minutes == 0
    assert res_tight.proposals == ()
