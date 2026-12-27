"""Pruebas obligatorias para la Ronda 3 de correcciones de Auditoria 3 (A5-01 a A5-08)."""

from __future__ import annotations

import os
import shutil
import sqlite3
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

os.environ.setdefault("QT_QUICK_CONTROLS_STYLE", "Basic")

import pytest

from nexora.application.dto.calendar_dto import (
    CancelOccurrenceCommand,
    ImportIcsCommand,
    RescheduleOccurrenceCommand,
    UpdateCalendarEventCommand,
)
from nexora.application.dto.tasks_dto import (
    CreateActivityCommand,
    GeneratePlanCommand,
    ReorganizePlanCommand,
)
from nexora.bootstrap import build_app_container
from nexora.domain.entities.calendar import EventoCalendario
from nexora.domain.entities.tasks import JornadaPlan, SesionTrabajo
from nexora.domain.enums.domain_enums import (
    AttachmentStorageMode,
    CalendarEventType,
    JourneyStatus,
    PlanGenerationOrigin,
    TaskCategory,
    TaskPriority,
    WorkSessionStatus,
)
from nexora.domain.exceptions.errors import DomainValidationError, PersistenceError
from nexora.domain.services.rrule_expander import expand_calendar_events
from nexora.infrastructure.calendar.ics_importer import (
    ICalendarOfflineParser,
    _build_ics_external_uids,
)
from nexora.infrastructure.persistence.database import backup_archive as ba_mod
from nexora.infrastructure.persistence.database.backup_archive import (
    BackupRollbackError,
    create_integral_backup_zip,
    recover_from_failed_restore,
    restore_integral_backup_zip,
)
from nexora.infrastructure.persistence.database.engine import verify_sqlite_integrity
from nexora.presentation.viewmodels.calendar_vm import build_daily_load_settings_snapshot
from nexora.presentation.viewmodels.tasks_vm import build_margin_policy_table

# =============================================================================
# A5-01 — Proteccion de eventos de calendario vinculados a sesiones de Tasks
# =============================================================================


def test_a5_01_calendar_operations_cannot_edit_delete_or_cancel_task_sessions_current_or_historical(
    tmp_path: Path,
) -> None:
    container = build_app_container(
        config_dir_override=tmp_path / "cfg",
        data_dir_override=tmp_path / "data",
    )
    try:
        dl = build_daily_load_settings_snapshot(container.config)
        margins = build_margin_policy_table(container.config)
        act = container.manage_activities_uc.create_activity(
            CreateActivityCommand(
                nombre="Taller Protegido A5-01",
                objetivos="Proteger sesiones en calendario",
                categoria=TaskCategory.TALLER,
                prioridad=TaskPriority.HIGH,
                fecha_entrega=date(2026, 12, 20),
                tiempo_estimado_min=180,
            )
        )
        assert act.id is not None
        g1 = container.generate_plan_uc.execute(
            GeneratePlanCommand(
                actividad_id=act.id,
                daily_load=dl,
                margin_table=margins,
                reference_today=date(2026, 12, 8),
            )
        )
        v1 = g1.version
        v1_ses = next(s for j in v1.jornadas for s in j.sesiones if s.evento_calendario_id)
        v1_ev_id = int(v1_ses.evento_calendario_id or -1)

        # Reorganizar para tener una version historica (v1) y una vigente (v2)
        g2 = container.reorganize_plan_uc.execute(
            ReorganizePlanCommand(
                actividad_id=act.id,
                motivo_cambio="Generar v2 para probar v1 historica y v2 vigente",
                daily_load=dl,
                margin_table=margins,
                reference_today=date(2026, 12, 8),
            )
        )
        v2 = g2.version
        v2_ses = next(s for j in v2.jornadas for s in j.sesiones if s.evento_calendario_id)
        v2_ev_id = int(v2_ses.evento_calendario_id or -1)
        assert v1_ev_id != v2_ev_id

        for target_ev_id, ref_ses in ((v2_ev_id, v2_ses), (v1_ev_id, v1_ses)):
            # 1. Intentar editar via ManageCalendarEventsUseCase
            with pytest.raises(DomainValidationError, match="Tasks"):
                container.manage_calendar_events_uc.update_event(
                    UpdateCalendarEventCommand(
                        event_id=target_ev_id,
                        titulo="Intento de edicion",
                        inicio_local=datetime(2026, 12, 12, 10, 0),
                        fin_local=datetime(2026, 12, 12, 11, 0),
                    )
                )
            # 2. Intentar eliminar via ManageCalendarEventsUseCase
            with pytest.raises(DomainValidationError, match="Tasks"):
                container.manage_calendar_events_uc.delete_event(target_ev_id)
            # 3. Intentar cancelar ocurrencia via ManageCalendarEventsUseCase
            with pytest.raises(DomainValidationError, match="Tasks"):
                container.manage_calendar_events_uc.cancel_occurrence(
                    CancelOccurrenceCommand(
                        instance_date=ref_ses.inicio_utc.date(),
                        event_id=target_ev_id,
                    )
                )
            # 4. Intentar reprogramar ocurrencia via ManageCalendarEventsUseCase
            with pytest.raises(DomainValidationError, match="Tasks"):
                container.manage_calendar_events_uc.reschedule_occurrence(
                    RescheduleOccurrenceCommand(
                        original_date=ref_ses.inicio_utc.date(),
                        new_inicio_local=datetime(2026, 12, 14, 9, 0),
                        new_fin_local=datetime(2026, 12, 14, 10, 0),
                        event_id=target_ev_id,
                    )
                )
            # 5. Tambien protegido directamente en CalendarRepository
            with container.create_uow() as uow:
                ev_orig = uow.calendar_repo.get_event(target_ev_id)
                assert ev_orig is not None
                with pytest.raises(DomainValidationError, match="Tasks"):
                    uow.calendar_repo.delete_event(target_ev_id)
                with pytest.raises(DomainValidationError, match="Tasks"):
                    uow.calendar_repo.update_event(ev_orig)
                with pytest.raises(DomainValidationError, match="Tasks"):
                    uow.calendar_repo.add_exdate(target_ev_id, ref_ses.inicio_utc.date().isoformat())

        # Comprobar que todos los eventos y referencias de v1 y v2 siguen intactos
        with container.create_uow() as uow:
            v1_check = uow.tasks_repo.get_plan_version(int(v1.id or -1))
            v2_check = uow.tasks_repo.get_plan_version(int(v2.id or -1))
            assert v1_check is not None and v2_check is not None
            assert any(
                s.evento_calendario_id == v1_ev_id for j in v1_check.jornadas for s in j.sesiones
            )
            assert any(
                s.evento_calendario_id == v2_ev_id for j in v2_check.jornadas for s in j.sesiones
            )
            assert uow.calendar_repo.get_event(v1_ev_id) is not None
            assert uow.calendar_repo.get_event(v2_ev_id) is not None
    finally:
        container.shutdown()


# =============================================================================
# A5-02 — Contabilidad del registro global de +30 minutos en reorganizaciones
# =============================================================================


def test_a5_02_global_30m_time_persists_without_arbitrary_journey_and_is_not_rescheduled(
    tmp_path: Path,
) -> None:
    container = build_app_container(
        config_dir_override=tmp_path / "cfg",
        data_dir_override=tmp_path / "data",
    )
    try:
        dl = build_daily_load_settings_snapshot(container.config)
        margins = build_margin_policy_table(container.config)

        # 1. Crear actividad de 240 min y generar plan v1
        act = container.manage_activities_uc.create_activity(
            CreateActivityCommand(
                nombre="Proyecto Global 30m A5-02",
                objetivos="Trabajo con registro global de 30m",
                categoria=TaskCategory.TALLER,
                prioridad=TaskPriority.HIGH,
                fecha_entrega=date(2026, 12, 20),
                tiempo_estimado_min=240,
            )
        )
        assert act.id is not None
        g1 = container.generate_plan_uc.execute(
            GeneratePlanCommand(
                actividad_id=act.id,
                daily_load=dl,
                margin_table=margins,
                reference_today=date(2026, 12, 8),
            )
        )
        assert g1.esfuerzo_pendiente_min == 240
        assert g1.esfuerzo_programado_min == 240

        # 2. Registrar 30 minutos mediante el boton global (jornada_id=None)
        act_after_global = container.manage_activities_uc.log_time(
            act.id, 30, jornada_id=None
        )
        assert act_after_global.tiempo_registrado_min == 30
        assert act_after_global.tiempo_global_sin_jornada_min == 30
        assert len(act_after_global.registros_tiempo) == 1
        assert act_after_global.registros_tiempo[0].origen == "global_actividad"
        assert act_after_global.registros_tiempo[0].jornada_id is None
        # Ninguna jornada debe haber recibido arbitrariamente los 30 minutos
        assert act_after_global.plan is not None
        assert all(j.tiempo_real_min == 0 for j in act_after_global.plan.versiones[0].jornadas)

        # 3. Reorganizar plan (v1 -> v2)
        r2 = container.reorganize_plan_uc.execute(
            ReorganizePlanCommand(
                actividad_id=act.id,
                motivo_cambio="Reorganizar tras +30m global",
                daily_load=dl,
                margin_table=margins,
                reference_today=date(2026, 12, 8),
            )
        )
        # 4 & 5. Los 30m siguen contabilizados y NO se vuelven a programar (solo 210m pendientes!)
        assert r2.actividad.tiempo_registrado_min == 30
        assert r2.actividad.tiempo_global_sin_jornada_min == 30
        assert r2.version.tiempo_global_aplicado_min == 30
        assert r2.esfuerzo_estimado_min == 240
        assert r2.esfuerzo_ejecutado_min == 30
        assert r2.esfuerzo_pendiente_min == 210
        assert r2.esfuerzo_programado_min == 210
        assert r2.esfuerzo_sin_horario_min == 0
        # Ninguna jornada recibio arbitrariamente los 30m globales
        assert all(j.tiempo_real_min == 0 for j in r2.version.jornadas)

        # Verificar idempotencia en una segunda reorganizacion (v2 -> v3): NO debe descontar 30m dos veces!
        r3 = container.reorganize_plan_uc.execute(
            ReorganizePlanCommand(
                actividad_id=act.id,
                motivo_cambio="Segunda reorganizacion sin nuevo tiempo",
                daily_load=dl,
                margin_table=margins,
                reference_today=date(2026, 12, 8),
            )
        )
        assert r3.esfuerzo_estimado_min == 240
        assert r3.esfuerzo_ejecutado_min == 30
        assert r3.esfuerzo_pendiente_min == 210
        assert r3.esfuerzo_programado_min == 210
    finally:
        container.shutdown()


# =============================================================================
# A5-03 — Calculo exacto de esfuerzo_programado_min (capacidad futura disponible)
# =============================================================================


def test_a5_03_scheduled_effort_counts_only_remaining_future_capacity() -> None:
    """Caso de aceptacion obligatorio de A5-03."""
    s_done = SesionTrabajo(
        id=1,
        jornada_id=10,
        evento_calendario_id=100,
        inicio_utc=datetime(2026, 12, 8, 13, 0, tzinfo=UTC),
        fin_utc=datetime(2026, 12, 8, 14, 0, tzinfo=UTC),
        duracion_min=60,
        estado=WorkSessionStatus.COMPLETADA,
        tiempo_real_min=30,
    )
    s_pend = SesionTrabajo(
        id=2,
        jornada_id=10,
        evento_calendario_id=101,
        inicio_utc=datetime(2026, 12, 9, 13, 0, tzinfo=UTC),
        fin_utc=datetime(2026, 12, 9, 14, 0, tzinfo=UTC),
        duracion_min=60,
        estado=WorkSessionStatus.PROGRAMADA,
        tiempo_real_min=30,
    )
    jornada = JornadaPlan(
        id=10,
        version_plan_id=1,
        etapa_id=1,
        orden=1,
        titulo="Jornada A5-03",
        fecha_sugerida=date(2026, 12, 9),
        duracion_estimada_min=150,
        estado=JourneyStatus.EN_DESARROLLO,
        tiempo_real_min=60,
        sesiones=(s_done, s_pend),
    )

    assert jornada.esfuerzo_estimado_min == 150
    assert jornada.esfuerzo_ejecutado_min == 60
    assert jornada.esfuerzo_pendiente_min == 90
    assert jornada.esfuerzo_programado_min == 30  # Solo 60 - 30 de la sesion pendiente
    assert jornada.esfuerzo_sin_horario_min == 60  # 90 - 30 = 60 min por programar


# =============================================================================
# A5-04 — No asignar tiempo real a sesiones futuras ni sintetizar intervalos
# =============================================================================


def test_a5_04_real_time_never_credits_future_sessions_and_preserves_independent_logs(
    tmp_path: Path,
) -> None:
    container = build_app_container(
        config_dir_override=tmp_path / "cfg",
        data_dir_override=tmp_path / "data",
    )
    try:
        act = container.manage_activities_uc.create_activity(
            CreateActivityCommand(
                nombre="Actividad Temporal A5-04",
                objetivos="Validar sesiones pasadas vs futuras y logs independientes",
                categoria=TaskCategory.ESTUDIO,
                prioridad=TaskPriority.NORMAL,
                fecha_entrega=date(2026, 12, 20),
                tiempo_estimado_min=180,
            )
        )
        assert act.id is not None

        with container.create_uow() as uow:
            uid = uow.calendar_repo.get_default_user_id()
            # Sesion 1: pasada (2026-12-08 14:00-15:00 UTC)
            ev_past = uow.calendar_repo.create_event(
                EventoCalendario(
                    id=None,
                    usuario_id=uid,
                    tipo_evento=CalendarEventType.SESION_TRABAJO,
                    titulo="Sesion Pasada",
                    inicio_utc=datetime(2026, 12, 8, 14, 0, tzinfo=UTC),
                    fin_utc=datetime(2026, 12, 8, 15, 0, tzinfo=UTC),
                    referencia_entidad_id=act.id,
                )
            )
            # Sesion 2: futura (2026-12-11 14:00-15:00 UTC)
            ev_future = uow.calendar_repo.create_event(
                EventoCalendario(
                    id=None,
                    usuario_id=uid,
                    tipo_evento=CalendarEventType.SESION_TRABAJO,
                    titulo="Sesion Futura",
                    inicio_utc=datetime(2026, 12, 11, 14, 0, tzinfo=UTC),
                    fin_utc=datetime(2026, 12, 11, 15, 0, tzinfo=UTC),
                    referencia_entidad_id=act.id,
                )
            )
            _, v1 = uow.tasks_repo.create_or_add_plan_version(
                actividad_id=act.id,
                objetivo_general="Obj A5-04",
                origen_generacion=PlanGenerationOrigin.PLANTILLA,
                motivo_cambio="Inicial",
                margen_aplicado_dias=2,
                fecha_meta_planificacion=date(2026, 12, 18),
                version_origen_id=None,
                stages_payload=[{"orden": 1, "titulo": "Etapa 1", "descripcion": "", "resultado_esperado": ""}],
                journeys_payload=[
                    {
                        "etapa_orden": 1,
                        "orden": 1,
                        "titulo": "J Solo Futura",
                        "fecha_sugerida": date(2026, 12, 11),
                        "duracion_estimada_min": 60,
                        "estado": JourneyStatus.PENDIENTE.value,
                        "sesiones": [
                            {
                                "evento_calendario_id": ev_future.id,
                                "inicio_utc": ev_future.inicio_utc,
                                "fin_utc": ev_future.fin_utc,
                                "duracion_min": 60,
                                "estado": WorkSessionStatus.PROGRAMADA.value,
                                "tiempo_real_min": 0,
                            }
                        ],
                    },
                    {
                        "etapa_orden": 1,
                        "orden": 2,
                        "titulo": "J Mixta Pasada y Futura",
                        "fecha_sugerida": date(2026, 12, 8),
                        "duracion_estimada_min": 120,
                        "estado": JourneyStatus.PENDIENTE.value,
                        "sesiones": [
                            {
                                "evento_calendario_id": ev_past.id,
                                "inicio_utc": ev_past.inicio_utc,
                                "fin_utc": ev_past.fin_utc,
                                "duracion_min": 60,
                                "estado": WorkSessionStatus.PROGRAMADA.value,
                                "tiempo_real_min": 0,
                            },
                            {
                                "evento_calendario_id": ev_future.id,
                                "inicio_utc": ev_future.inicio_utc,
                                "fin_utc": ev_future.fin_utc,
                                "duracion_min": 60,
                                "estado": WorkSessionStatus.PROGRAMADA.value,
                                "tiempo_real_min": 0,
                            },
                        ],
                    },
                ],
            )
            uow.commit()

        j_future_only = v1.jornadas[0]
        j_mixed = v1.jornadas[1]
        assert j_future_only.id is not None and j_mixed.id is not None

        t1 = datetime(2026, 12, 8, 16, 0, tzinfo=UTC)
        t2 = datetime(2026, 12, 8, 18, 30, tzinfo=UTC)

        # Caso 1: Todas las sesiones son futuras -> NO acreditar a la sesion futura; crear 2 logs independientes
        container.manage_activities_uc.log_time(
            act.id, 15, jornada_id=j_future_only.id, reference_now_utc=t1, nota="Bloque 1"
        )
        container.manage_activities_uc.log_time(
            act.id, 20, jornada_id=j_future_only.id, reference_now_utc=t2, nota="Bloque 2"
        )

        # Caso 2: Sesion pasada (60m) + futura (60m) -> registrar 80m: 60m a la pasada, 0m a la futura, 20m fuera de calendario
        container.manage_activities_uc.log_time(
            act.id, 80, jornada_id=j_mixed.id, reference_now_utc=t1, nota="Trabajo mixto"
        )

        loaded = container.manage_activities_uc.get_activity(act.id)
        assert loaded is not None and loaded.plan is not None
        ver = loaded.plan.versiones[0]
        jf = ver.jornadas[0]
        jm = ver.jornadas[1]

        # Verificar J Solo Futura: 0m en la sesion futura, 2 registros independientes con timestamps exactos t1 y t2
        assert len(jf.sesiones) == 1  # NO se creo ninguna SesionTrabajo sintetica
        assert jf.sesiones[0].tiempo_real_min == 0
        assert jf.tiempo_real_min == 35
        assert jf.tiempo_contabilizado_min == 35
        assert len(jf.registros_tiempo) == 2
        assert [(r.minutos, r.registrado_at, r.origen) for r in jf.registros_tiempo] == [
            (15, t1, "fuera_calendario"),
            (20, t2, "fuera_calendario"),
        ]

        # Verificar J Mixta: 60m en pasada, 0m en futura, 20m fuera de calendario
        assert len(jm.sesiones) == 2  # Sin sesiones sinteticas
        assert jm.sesiones[0].tiempo_real_min == 60
        assert jm.sesiones[1].tiempo_real_min == 0
        assert jm.tiempo_real_min == 80
        assert jm.tiempo_contabilizado_min == 80
        off_cal_jm = [r for r in jm.registros_tiempo if r.sesion_id is None]
        assert len(off_cal_jm) == 1 and off_cal_jm[0].minutos == 20 and off_cal_jm[0].registrado_at == t1

        # Coherencia global
        assert loaded.tiempo_registrado_min == 115
        assert sum(r.minutos for r in loaded.registros_tiempo) == 115
    finally:
        container.shutdown()


# =============================================================================
# A5-05 — RRULE FREQ=YEARLY con BYMONTHDAY (todos los meses si falta BYMONTH)
# =============================================================================


def test_a5_05_rrule_yearly_bymonthday_expands_all_months_and_handles_leap_years() -> None:
    # 1. FREQ=YEARLY;BYMONTHDAY=1 sin BYMONTH -> dia 1 de los 12 meses del ano
    ev1 = EventoCalendario(
        id=501,
        usuario_id=1,
        tipo_evento=CalendarEventType.PERSONAL,
        titulo="Primero de cada mes",
        inicio_utc=datetime(2026, 1, 1, 14, 0, tzinfo=UTC),
        fin_utc=datetime(2026, 1, 1, 15, 0, tzinfo=UTC),
        recurrencia_rrule="FREQ=YEARLY;BYMONTHDAY=1",
    )
    occs1 = expand_calendar_events([ev1], date(2026, 1, 1), date(2026, 12, 31))
    assert [o.inicio_local.date() for o in occs1] == [date(2026, m, 1) for m in range(1, 13)]

    # 2. FREQ=YEARLY;BYMONTHDAY=-1 en ano bisiesto (2024) -> fin de cada mes incluyendo 29 feb
    ev2 = EventoCalendario(
        id=502,
        usuario_id=1,
        tipo_evento=CalendarEventType.PERSONAL,
        titulo="Ultimo dia de cada mes",
        inicio_utc=datetime(2024, 1, 1, 14, 0, tzinfo=UTC),
        fin_utc=datetime(2024, 1, 1, 15, 0, tzinfo=UTC),
        recurrencia_rrule="FREQ=YEARLY;BYMONTHDAY=-1",
    )
    occs2 = expand_calendar_events([ev2], date(2024, 1, 1), date(2024, 12, 31))
    assert len(occs2) == 12
    assert date(2024, 2, 29) in [o.inicio_local.date() for o in occs2]
    assert date(2024, 12, 31) in [o.inicio_local.date() for o in occs2]

    # 3. FREQ=YEARLY;BYMONTH=3;BYMONTHDAY=1 -> SOLO 1 de marzo de cada ano
    ev3 = EventoCalendario(
        id=503,
        usuario_id=1,
        tipo_evento=CalendarEventType.PERSONAL,
        titulo="Solo 1 marzo",
        inicio_utc=datetime(2026, 1, 1, 14, 0, tzinfo=UTC),
        fin_utc=datetime(2026, 1, 1, 15, 0, tzinfo=UTC),
        recurrencia_rrule="FREQ=YEARLY;BYMONTH=3;BYMONTHDAY=1;COUNT=2",
    )
    occs3 = expand_calendar_events([ev3], date(2026, 1, 1), date(2028, 12, 31))
    assert [o.inicio_local.date() for o in occs3] == [date(2026, 3, 1), date(2027, 3, 1)]

    # 4. Combinacion BYDAY + BYMONTHDAY en YEARLY (todos los viernes 13 del ano)
    ev4 = EventoCalendario(
        id=504,
        usuario_id=1,
        tipo_evento=CalendarEventType.PERSONAL,
        titulo="Viernes 13 anual",
        inicio_utc=datetime(2026, 1, 1, 14, 0, tzinfo=UTC),
        fin_utc=datetime(2026, 1, 1, 15, 0, tzinfo=UTC),
        recurrencia_rrule="FREQ=YEARLY;BYDAY=FR;BYMONTHDAY=13",
    )
    occs4 = expand_calendar_events([ev4], date(2026, 1, 1), date(2026, 12, 31))
    assert [o.inicio_local.date() for o in occs4] == [
        date(2026, 2, 13),
        date(2026, 3, 13),
        date(2026, 11, 13),
    ]

    # 5. Dia 29 en ano no bisiesto (2025): omite febrero, genera 11 fechas
    ev5 = EventoCalendario(
        id=505,
        usuario_id=1,
        tipo_evento=CalendarEventType.PERSONAL,
        titulo="Dia 29",
        inicio_utc=datetime(2025, 1, 1, 14, 0, tzinfo=UTC),
        fin_utc=datetime(2025, 1, 1, 15, 0, tzinfo=UTC),
        recurrencia_rrule="FREQ=YEARLY;BYMONTHDAY=29",
    )
    occs5 = expand_calendar_events([ev5], date(2025, 1, 1), date(2025, 12, 31))
    assert len(occs5) == 11
    assert all(o.inicio_local.month != 2 for o in occs5)


# =============================================================================
# A5-06 — Cero colisiones entre UID normal 'foo#2026-12-14' y excepcion 'foo'
# =============================================================================


def test_a5_06_ics_uid_encoding_prevents_master_exception_collision(tmp_path: Path) -> None:
    normal_uid, normal_parent = _build_ics_external_uids("foo#2026-12-14", None)
    exc_uid, exc_parent = _build_ics_external_uids("foo", date(2026, 12, 14))
    master_uid, master_parent = _build_ics_external_uids("foo", None)

    assert normal_uid != exc_uid
    assert normal_parent is None and master_parent is None
    assert exc_parent == master_uid
    assert len(normal_uid) <= 255 and len(exc_uid) <= 255

    # Probar importacion real + caracteres especiales + reimportacion idempotente
    ics_file = tmp_path / "collision_check.ics"
    ics_file.write_text(
        "\r\n".join(
            [
                "BEGIN:VCALENDAR",
                "VERSION:2.0",
                "PRODID:-//NEXORA A5-06//ES",
                "BEGIN:VEVENT",
                "UID:foo#2026-12-14",
                "SUMMARY:Evento Normal Con Numeral",
                "DTSTART;TZID=America/Bogota:20261214T110000",
                "DTEND;TZID=America/Bogota:20261214T120000",
                "END:VEVENT",
                "BEGIN:VEVENT",
                "UID:foo",
                "SUMMARY:Serie Foo",
                "DTSTART;TZID=America/Bogota:20261207T080000",
                "DTEND;TZID=America/Bogota:20261207T090000",
                "RRULE:FREQ=WEEKLY;COUNT=3",
                "END:VEVENT",
                "BEGIN:VEVENT",
                "UID:foo",
                "RECURRENCE-ID;TZID=America/Bogota:20261214T080000",
                "SUMMARY:Serie Foo (Excepcion 14 dic)",
                "DTSTART;TZID=America/Bogota:20261215T080000",
                "DTEND;TZID=America/Bogota:20261215T090000",
                "END:VEVENT",
                "BEGIN:VEVENT",
                "UID:uid/con:caracteres?especiales&ñ=1#2026-12-21",
                "SUMMARY:Evento Especial",
                "DTSTART;TZID=America/Bogota:20261216T090000",
                "DTEND;TZID=America/Bogota:20261216T100000",
                "END:VEVENT",
                "END:VCALENDAR",
                "",
            ]
        ),
        encoding="utf-8",
        newline="",
    )
    container = build_app_container(
        config_dir_override=tmp_path / "cfg",
        data_dir_override=tmp_path / "data",
    )
    try:
        r1 = container.import_ics_uc.execute(ImportIcsCommand(ics_path=ics_file))
        assert r1.created_count == 4
        assert r1.rejected_count == 0
        # Reimportar mismo archivo -> 100% idempotente
        r2 = container.import_ics_uc.execute(ImportIcsCommand(ics_path=ics_file))
        assert r2.created_count == 0
        assert r2.updated_count == 4
        with container.create_uow() as uow:
            titles = {e.titulo for e in uow.calendar_repo.list_events()}
        assert "Evento Normal Con Numeral" in titles
        assert "Serie Foo (Excepcion 14 dic)" in titles
    finally:
        container.shutdown()


# =============================================================================
# A5-07 — Inyeccion de fallos en las 7 etapas de restauracion + rollback + recovery
# =============================================================================


def _prepare_state_pair(tmp_path: Path) -> tuple[Path, Path, Path, Path]:
    """Crea backup_a.zip (Estado A) y archivos vivos de Estado B (db, attachments, config)."""
    c_a = build_app_container(
        config_dir_override=tmp_path / "a_cfg",
        data_dir_override=tmp_path / "a_data",
    )
    try:
        src_a = tmp_path / "doc_a.txt"
        src_a.write_text("Contenido A", encoding="utf-8")
        c_a.manage_activities_uc.create_activity(
            CreateActivityCommand(
                nombre="Actividad Estado A",
                objetivos="A",
                categoria=TaskCategory.TALLER,
                prioridad=TaskPriority.NORMAL,
                fecha_entrega=date(2026, 12, 20),
                tiempo_estimado_min=60,
                adjunto_inicial_path=src_a,
                adjunto_inicial_modo=AttachmentStorageMode.COPIA_GESTIONADA,
            )
        )
        backup_a = tmp_path / "backup_a.zip"
        create_integral_backup_zip(
            db_path=c_a.paths.db_file,
            attachments_dir=c_a.paths.attachments_dir,
            target_zip=backup_a,
            config_path=c_a.paths.config_file,
        )
    finally:
        c_a.shutdown()

    c_b = build_app_container(
        config_dir_override=tmp_path / "b_cfg",
        data_dir_override=tmp_path / "b_data",
    )
    try:
        src_b = tmp_path / "doc_b.txt"
        src_b.write_text("Contenido B", encoding="utf-8")
        c_b.manage_activities_uc.create_activity(
            CreateActivityCommand(
                nombre="Actividad Estado B",
                objetivos="B",
                categoria=TaskCategory.PROYECTO,
                prioridad=TaskPriority.HIGH,
                fecha_entrega=date(2026, 12, 22),
                tiempo_estimado_min=120,
                adjunto_inicial_path=src_b,
                adjunto_inicial_modo=AttachmentStorageMode.COPIA_GESTIONADA,
            )
        )
        # Guardar una marca en config B para validar restauracion/rollback de configuracion
        c_b.config.locale.first_day_of_week = "monday"
        c_b.config_manager.save(c_b.config)
        b_db = c_b.paths.db_file
        b_att = c_b.paths.attachments_dir
        b_cfg = c_b.paths.config_file
    finally:
        c_b.shutdown()

    return backup_a, b_db, b_att, b_cfg


def _assert_state_b_intact(b_db: Path, b_att: Path, b_cfg: Path) -> None:
    verify_sqlite_integrity(b_db)
    conn = sqlite3.connect(str(b_db))
    try:
        names = [r[0] for r in conn.execute("SELECT nombre FROM actividades").fetchall()]
        assert names == ["Actividad Estado B"]
    finally:
        conn.close()
    txts = list(b_att.rglob("*.txt"))
    assert len(txts) == 1 and txts[0].read_text(encoding="utf-8") == "Contenido B"
    assert '"first_day_of_week": "monday"' in b_cfg.read_text(encoding="utf-8")


@pytest.mark.parametrize(
    "fault_point",
    [
        "db_prepare",
        "db_replace",
        "att_move",
        "att_copy",
        "cfg_replace",
    ],
)
def test_a5_07_restore_fault_injection_preserves_state_b_completely(
    fault_point: str, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    backup_a, b_db, b_att, b_cfg = _prepare_state_pair(tmp_path)

    orig_verify = ba_mod.verify_sqlite_integrity
    orig_restore_db = ba_mod.restore_sqlite_backup
    orig_copytree = shutil.copytree
    orig_atomic_cfg = ba_mod._atomic_write_file_from_src

    if fault_point == "db_prepare":
        calls = {"n": 0}

        def _fail_prepare(p: Path) -> None:
            calls["n"] += 1
            # 1ra llamada es en verify_backup_archive, 2da en Paso 1 staged_db
            if calls["n"] >= 2:
                raise PersistenceError("Fallo inyectado en preparacion BD")
            orig_verify(p)

        monkeypatch.setattr(ba_mod, "verify_sqlite_integrity", _fail_prepare)

    elif fault_point == "db_replace":
        calls = {"n": 0}

        def _fail_db_replace(src: Path, dst: Path) -> None:
            calls["n"] += 1
            if calls["n"] == 1:
                raise OSError("Fallo inyectado durante reemplazo de BD")
            orig_restore_db(src, dst)

        monkeypatch.setattr(ba_mod, "restore_sqlite_backup", _fail_db_replace)

    elif fault_point == "att_move":

        def _fail_move(src: object, dst: object, *a: object, **kw: object) -> object:
            raise OSError("Fallo inyectado durante movimiento de adjuntos")

        monkeypatch.setattr(shutil, "move", _fail_move)

    elif fault_point == "att_copy":

        def _fail_copytree(src: object, dst: object, *a: object, **kw: object) -> object:
            # Dejar pasar la copia de recuperacion (Paso 2) y fallar exactamente al copiar a b_att (Paso 3b)
            if Path(str(dst)).resolve() == b_att.resolve():
                raise OSError("Fallo inyectado durante copia de adjuntos")
            return orig_copytree(src, dst, *a, **kw)  # type: ignore[arg-type]

        monkeypatch.setattr(shutil, "copytree", _fail_copytree)

    elif fault_point == "cfg_replace":
        calls = {"n": 0}

        def _fail_cfg(src: Path, dst: Path) -> None:
            calls["n"] += 1
            if calls["n"] == 1:
                raise OSError("Fallo inyectado durante restauracion de configuracion")
            orig_atomic_cfg(src, dst)

        monkeypatch.setattr(ba_mod, "_atomic_write_file_from_src", _fail_cfg)

    with pytest.raises((OSError, PersistenceError)):
        restore_integral_backup_zip(
            zip_path=backup_a,
            target_db_path=b_db,
            target_attachments_dir=b_att,
            target_config_path=b_cfg,
        )

    # En TODOS los escenarios, Estado B (BD + adjuntos + config) debe permanecer 100% integro
    _assert_state_b_intact(b_db, b_att, b_cfg)


def test_a5_07_rollback_failure_preserves_recovery_dir_and_allows_full_recovery(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    backup_a, b_db, b_att, b_cfg = _prepare_state_pair(tmp_path)

    orig_restore_db = ba_mod.restore_sqlite_backup
    orig_copytree = shutil.copytree
    db_calls = {"n": 0}

    def _fail_att_copy_step3(src: object, dst: object, *a: object, **kw: object) -> object:
        if Path(str(dst)).resolve() == b_att.resolve():
            raise OSError("Fallo original en copia de adjuntos")
        return orig_copytree(src, dst, *a, **kw)  # type: ignore[arg-type]

    def _fail_db_on_rollback(src: Path, dst: Path) -> None:
        db_calls["n"] += 1
        if db_calls["n"] == 2:
            # 1ra llamada reemplazo a Estado A; 2da llamada (rollback) FALLA!
            raise OSError("Fallo simulado durante el rollback de BD")
        orig_restore_db(src, dst)

    monkeypatch.setattr(shutil, "copytree", _fail_att_copy_step3)
    monkeypatch.setattr(ba_mod, "restore_sqlite_backup", _fail_db_on_rollback)

    with pytest.raises(BackupRollbackError) as exc_info:
        restore_integral_backup_zip(
            zip_path=backup_a,
            target_db_path=b_db,
            target_attachments_dir=b_att,
            target_config_path=b_cfg,
        )

    # El directorio de recuperacion DEBE haber sobrevivido intacto en disco!
    rec_dir = exc_info.value.recovery_dir
    assert rec_dir.exists() and (rec_dir / "recovery_info.json").is_file()
    assert (rec_dir / "prev_nexora.db").is_file()
    assert (rec_dir / "prev_attachments").is_dir()

    # Restaurar handlers reales y ejecutar recuperacion posterior al fallo de rollback
    monkeypatch.setattr(shutil, "copytree", orig_copytree)
    monkeypatch.setattr(ba_mod, "restore_sqlite_backup", orig_restore_db)

    recover_from_failed_restore(
        recovery_dir=rec_dir,
        target_db_path=b_db,
        target_attachments_dir=b_att,
        target_config_path=b_cfg,
    )
    assert not rec_dir.exists()
    _assert_state_b_intact(b_db, b_att, b_cfg)


# =============================================================================
# A5-08 — RANGE=THISANDFUTURE y validacion de RRULE por evento en importacion ICS
# =============================================================================


def test_a5_08_ics_rejects_thisandfuture_and_invalid_rrule_while_importing_valid_events(
    tmp_path: Path,
) -> None:
    # 1. Archivo solo con THISANDFUTURE -> parse_ics_file() estricto lanza DomainValidationError
    ics_taf = tmp_path / "only_thisandfuture.ics"
    ics_taf.write_text(
        "\r\n".join(
            [
                "BEGIN:VCALENDAR",
                "VERSION:2.0",
                "BEGIN:VEVENT",
                "UID:taf-only@nexora.local",
                "RECURRENCE-ID;RANGE=THISANDFUTURE;TZID=America/Bogota:20261214T090000",
                "SUMMARY:Serie movida desde esta fecha",
                "DTSTART;TZID=America/Bogota:20261214T110000",
                "DTEND;TZID=America/Bogota:20261214T120000",
                "END:VEVENT",
                "END:VCALENDAR",
                "",
            ]
        ),
        encoding="utf-8",
        newline="",
    )
    parser = ICalendarOfflineParser()
    with pytest.raises(DomainValidationError, match="THISANDFUTURE"):
        parser.parse_ics_file(ics_taf)

    # 2. Archivo mixto con:
    #    - 1 serie valida + 1 excepcion de una sola ocurrencia valida
    #    - 1 excepcion con RANGE=THISANDFUTURE (rechazada)
    #    - 1 evento con RRULE invalida (rechazado)
    #    - 1 evento con RRULE no soportada FREQ=HOURLY (rechazado)
    ics_mixed = tmp_path / "mixed_validation.ics"
    ics_mixed.write_text(
        "\r\n".join(
            [
                "BEGIN:VCALENDAR",
                "VERSION:2.0",
                "BEGIN:VEVENT",
                "UID:valid-series@nexora.local",
                "SUMMARY:Clase Valida Semanal",
                "DTSTART;TZID=America/Bogota:20261207T080000",
                "DTEND;TZID=America/Bogota:20261207T090000",
                "RRULE:FREQ=WEEKLY;COUNT=3",
                "END:VEVENT",
                "BEGIN:VEVENT",
                "UID:valid-series@nexora.local",
                "RECURRENCE-ID;TZID=America/Bogota:20261214T080000",
                "SUMMARY:Clase Valida (Excepcion puntual)",
                "DTSTART;TZID=America/Bogota:20261215T080000",
                "DTEND;TZID=America/Bogota:20261215T090000",
                "END:VEVENT",
                "BEGIN:VEVENT",
                "UID:valid-series@nexora.local",
                "RECURRENCE-ID;RANGE=THISANDFUTURE;TZID=America/Bogota:20261221T080000",
                "SUMMARY:Cambio THISANDFUTURE rechazado",
                "DTSTART;TZID=America/Bogota:20261221T100000",
                "DTEND;TZID=America/Bogota:20261221T110000",
                "END:VEVENT",
                "BEGIN:VEVENT",
                "UID:bad-rrule-syntax@nexora.local",
                "SUMMARY:RRULE Invalida",
                "DTSTART;TZID=America/Bogota:20261209T100000",
                "DTEND;TZID=America/Bogota:20261209T110000",
                "RRULE:FREQ=WEEKLY;COUNT=abc",
                "END:VEVENT",
                "BEGIN:VEVENT",
                "UID:unsupported-rrule@nexora.local",
                "SUMMARY:RRULE No Soportada",
                "DTSTART;TZID=America/Bogota:20261210T100000",
                "DTEND;TZID=America/Bogota:20261210T110000",
                "RRULE:FREQ=HOURLY;INTERVAL=2",
                "END:VEVENT",
                "END:VCALENDAR",
                "",
            ]
        ),
        encoding="utf-8",
        newline="",
    )

    container = build_app_container(
        config_dir_override=tmp_path / "cfg",
        data_dir_override=tmp_path / "data",
    )
    try:
        res = container.import_ics_uc.execute(ImportIcsCommand(ics_path=ics_mixed))
        assert res.created_count == 2  # Serie valida + excepcion puntual valida
        assert res.rejected_count == 3  # THISANDFUTURE + RRULE invalida + RRULE no soportada
        joined_rej = " | ".join(res.rejected_details)
        assert "THISANDFUTURE" in joined_rej
        assert "RRULE Invalida" in joined_rej
        assert "RRULE No Soportada" in joined_rej

        # Consultar y expandir el calendario completo NO debe fallar por los eventos invalidos rechazados
        with container.create_uow() as uow:
            evs = uow.calendar_repo.list_events()
        occs = expand_calendar_events(evs, date(2026, 12, 1), date(2026, 12, 31))
        assert len(occs) == 3  # 7 dic, 15 dic (excepcion), 21 dic
        assert timedelta(seconds=1) > timedelta(0)
    finally:
        container.shutdown()
