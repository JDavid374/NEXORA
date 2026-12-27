"""Pruebas de integracion Fase 3: BD, .ics offline, excepciones, CalendarVM, Dashboard y QML."""

from __future__ import annotations

import os
from datetime import date, datetime
from pathlib import Path

os.environ.setdefault("QT_QUICK_CONTROLS_STYLE", "Basic")

import pytest
from PySide6.QtQml import QQmlApplicationEngine
from sqlalchemy.exc import IntegrityError

from nexora.application.dto.calendar_dto import (
    CancelOccurrenceCommand,
    CreateCalendarEventCommand,
    ImportIcsCommand,
    RescheduleOccurrenceCommand,
    UpsertDailyCapacityCommand,
)
from nexora.bootstrap import build_app_container, wire_qml_engine
from nexora.domain.enums.domain_enums import CalendarEventType
from nexora.infrastructure.persistence.database.engine import verify_sqlite_integrity
from nexora.infrastructure.persistence.database.orm_models import CapacidadDiariaORM
from nexora.presentation.viewmodels.calendar_vm import build_daily_load_settings_snapshot
from tests.conftest import teardown_qml_session

_SAMPLE_ICS = """BEGIN:VCALENDAR
VERSION:2.0
PRODID:-//NEXORA Test//Offline ICS//ES
BEGIN:VEVENT
UID:ics-evt-001@nexora.local
DTSTART:20261209T150000Z
DTEND:20261209T170000Z
SUMMARY:Congreso de Ingenieria
LOCATION:Auditorio Central
DESCRIPTION:Compromiso externo bloqueante
TRANSP:OPAQUE
END:VEVENT
BEGIN:VEVENT
UID:ics-evt-002@nexora.local
DTSTART;VALUE=DATE:20261210
DTEND;VALUE=DATE:20261211
SUMMARY:Feria Universitaria (Libre)
TRANSP:TRANSPARENT
END:VEVENT
BEGIN:VEVENT
UID:ics-evt-003@nexora.local
DTSTART:20261207T190000Z
DTEND:20261207T200000Z
SUMMARY:Club de Algoritmos
RRULE:FREQ=WEEKLY;COUNT=3
EXDATE:20261214T190000Z
TRANSP:OPAQUE
END:VEVENT
END:VCALENDAR
"""


def test_phase3_calendar_crud_exceptions_ics_offline_and_capacity_constraints(
    tmp_path: Path,
) -> None:
    """Valida flujo offline completo: eventos, excepciones, .ics idempotente y CapacidadDiaria DDL."""
    container = build_app_container(
        config_dir_override=tmp_path / "cfg",
        data_dir_override=tmp_path / "data",
    )
    try:
        settings = build_daily_load_settings_snapshot(container.config)

        # 1. Crear evento recurrente semanal y cancelar 1 fecha + reprogramar otra
        created = container.manage_calendar_events_uc.create_event(
            CreateCalendarEventCommand(
                titulo="Entrenamiento natación",
                inicio_local=datetime(2026, 12, 8, 7, 0),
                fin_local=datetime(2026, 12, 8, 8, 30),
                tipo_evento=CalendarEventType.PERSONAL,
                ubicacion_texto="Complejo Acuático",
                recurrencia_rrule="FREQ=WEEKLY;COUNT=3",
            )
        )
        assert created.id is not None

        # Cancelar martes 15 dic
        container.manage_calendar_events_uc.cancel_occurrence(
            CancelOccurrenceCommand(
                instance_date=date(2026, 12, 15),
                event_id=created.id,
            )
        )
        # Reprogramar martes 22 dic -> miercoles 23 dic 16:00-17:30
        container.manage_calendar_events_uc.reschedule_occurrence(
            RescheduleOccurrenceCommand(
                original_date=date(2026, 12, 22),
                new_inicio_local=datetime(2026, 12, 23, 16, 0),
                new_fin_local=datetime(2026, 12, 23, 17, 30),
                event_id=created.id,
            )
        )

        snap = container.query_calendar_uc.query_range(
            date(2026, 12, 7), date(2026, 12, 25), settings
        )
        swim_dates = [o.inicio_local.date() for o in snap.occurrences if "natación" in o.titulo]
        assert swim_dates == [date(2026, 12, 8), date(2026, 12, 23)]

        # 2. Importar archivo .ics offline y verificar deduplicacion idempotente al re-importar
        ics_file = tmp_path / "externos.ics"
        ics_file.write_text(_SAMPLE_ICS, encoding="utf-8")

        res1 = container.import_ics_uc.execute(ImportIcsCommand(ics_path=ics_file))
        assert res1.total_parsed == 3
        assert res1.created_count == 3
        assert res1.updated_count == 0

        res2 = container.import_ics_uc.execute(ImportIcsCommand(ics_path=ics_file))
        assert res2.created_count == 0
        assert res2.updated_count == 3

        snap_ics = container.query_calendar_uc.query_range(
            date(2026, 12, 7), date(2026, 12, 23), settings
        )
        by_day = {s.fecha: s for s in snap_ics.daily_summaries}
        # 9 dic: Congreso 10:00-12:00 COT (15:00-17:00 UTC) bloquea 120 min
        assert by_day[date(2026, 12, 9)].ics_blocking_minutes == 120
        # 10 dic: Feria TRANSPARENT NO bloquea disponibilidad
        assert by_day[date(2026, 12, 10)].ics_blocking_minutes == 0
        # Club de Algoritmos: 7 dic y 21 dic (14 dic excluido por EXDATE)
        club_dates = [
            o.inicio_local.date() for o in snap_ics.occurrences if o.titulo == "Club de Algoritmos"
        ]
        assert club_dates == [date(2026, 12, 7), date(2026, 12, 21)]

        # 3. CapacidadDiaria: guardar excepcion puntual de dia de descanso y verificar CHECK DDL
        cap = container.manage_daily_capacity_uc.upsert_capacity(
            UpsertDailyCapacityCommand(
                fecha_especifica=date(2026, 12, 11),
                max_horas=2.0,
                max_sesiones=2,
                es_dia_descanso=True,
                reserva_libre_min=90,
            )
        )
        assert cap.id is not None

        snap_cap = container.query_calendar_uc.query_range(
            date(2026, 12, 11), date(2026, 12, 11), settings
        )
        assert snap_cap.daily_summaries[0].policy.es_dia_descanso is True
        assert snap_cap.daily_summaries[0].remaining_work_capacity_minutes == 0

        # Verificar restriccion CHECK en SQLite: no permite dia_semana y fecha_especifica simultaneos
        with container.create_uow() as uow:
            uid = uow.calendar_repo.get_default_user_id()
            uow.session.add(
                CapacidadDiariaORM(
                    usuario_id=uid,
                    dia_semana=1,
                    fecha_especifica=date(2026, 12, 12),
                )
            )
            with pytest.raises(IntegrityError):
                uow.session.flush()
            uow.rollback()
    finally:
        db_file = container.paths.db_file
        container.shutdown()

    verify_sqlite_integrity(db_file)


def test_phase3_calendar_vm_dashboard_settings_and_qml_zero_warnings(
    qapp: object, tmp_path: Path
) -> None:
    """Valida CalendarViewModel (dia/semana/mes), Dashboard real, Settings y QML sin warnings."""
    container = build_app_container(
        config_dir_override=tmp_path / "cfg",
        data_dir_override=tmp_path / "data",
    )
    engine = QQmlApplicationEngine()
    warnings: list[str] = []
    engine.warnings.connect(lambda ws: warnings.extend([w.toString() for w in ws]))

    try:
        cal_vm = container.calendar_vm
        dash_vm = container.dashboard_vm
        set_vm = container.settings_vm

        cal_vm.selectDate("2026-12-08")
        cal_vm.createEvent(
            "Estudio Parcial",
            "2026-12-08",
            "10:00",
            "12:00",
            "personal",
            "Repaso capitulo 3",
            "Biblioteca",
            False,
            True,
            "",
            "",
        )
        assert any(o["titulo"] == "Estudio Parcial" for o in cal_vm.selectedDayOccurrences)
        assert len(cal_vm.weekDays) == 7
        assert len(cal_vm.monthCells) == 42

        # Cambiar modos de vista sin errores
        for mode in ("day", "week", "month"):
            cal_vm.setViewMode(mode)
            assert cal_vm.viewMode == mode

        # Cambiar carga diaria en Settings y confirmar propagacion a Dashboard
        set_vm.setMaxDailyWorkHours(5.5)
        set_vm.setReservedFreeMinutes(90)
        assert dash_vm.dailyWorkLimitHours == 5.5
        assert len(dash_vm.weeklyLoadBars) == 7
        assert len(dash_vm.todayAvailabilitySlices) == 3

        # Cargar Main.qml, navegar a Dashboard, Planner (incluye PlannerCalendarView) y Settings
        wire_qml_engine(engine, container)
        assert len(engine.rootObjects()) == 1
        container.router.navigate("dashboard")
        container.router.navigate("planner")
        container.router.navigate("settings")
        assert warnings == [], f"Warnings QML inesperados en Fase 3: {warnings}"
    finally:
        teardown_qml_session(engine, container)
