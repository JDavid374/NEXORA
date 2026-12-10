"""Pruebas de integracion obligatorias para verificacion final de Auditoria 3 (A5-01 y A5-06)."""

from __future__ import annotations

import os
import sqlite3
from datetime import UTC, date, datetime
from pathlib import Path

os.environ.setdefault("QT_QUICK_CONTROLS_STYLE", "Basic")

import pytest

from nexora.application.dto.calendar_dto import CreateCalendarEventCommand, ImportIcsCommand
from nexora.application.dto.tasks_dto import (
    CreateActivityCommand,
    GeneratePlanCommand,
    ReorganizePlanCommand,
)
from nexora.bootstrap import build_app_container
from nexora.domain.enums.domain_enums import CalendarEventType, TaskCategory, TaskPriority
from nexora.domain.services.rrule_expander import expand_calendar_events
from nexora.infrastructure.persistence.database.engine import (
    run_safe_migrations,
    verify_sqlite_integrity,
)
from nexora.infrastructure.persistence.database.orm_models import EventoCalendarioORM
from nexora.presentation.viewmodels.calendar_vm import build_daily_load_settings_snapshot
from nexora.presentation.viewmodels.tasks_vm import build_margin_policy_table

# =============================================================================
# A5-01 — Integridad referencial estructural (ON DELETE RESTRICT en SQLite)
# =============================================================================


def test_a5_01_sqlite_on_delete_restrict_protects_current_and_historical_sessions(
    tmp_path: Path,
) -> None:
    """Verifica que SQLite (con foreign_keys=ON) rechaza DELETE directo sobre eventos de Tasks."""
    container = build_app_container(
        config_dir_override=tmp_path / "cfg",
        data_dir_override=tmp_path / "data",
    )
    try:
        dl = build_daily_load_settings_snapshot(container.config)
        margins = build_margin_policy_table(container.config)

        act = container.manage_activities_uc.create_activity(
            CreateActivityCommand(
                nombre="Taller FK Restrict A5-01",
                objetivos="Comprobar ON DELETE RESTRICT directo en SQLite",
                categoria=TaskCategory.TALLER,
                prioridad=TaskPriority.HIGH,
                fecha_entrega=date(2026, 12, 20),
                tiempo_estimado_min=180,
            )
        )
        assert act.id is not None

        # Generar v1 y reorganizar a v2 para tener sesiones historicas (v1) y vigentes (v2)
        g1 = container.generate_plan_uc.execute(
            GeneratePlanCommand(
                actividad_id=act.id,
                daily_load=dl,
                margin_table=margins,
                reference_today=date(2026, 12, 8),
            )
        )
        g2 = container.reorganize_plan_uc.execute(
            ReorganizePlanCommand(
                actividad_id=act.id,
                motivo_cambio="Crear v2 manteniendo v1 historica",
                daily_load=dl,
                margin_table=margins,
                reference_today=date(2026, 12, 8),
            )
        )
        v1_ses = next(s for j in g1.version.jornadas for s in j.sesiones if s.evento_calendario_id)
        v2_ses = next(s for j in g2.version.jornadas for s in j.sesiones if s.evento_calendario_id)
        v1_ev_id = int(v1_ses.evento_calendario_id or -1)
        v2_ev_id = int(v2_ses.evento_calendario_id or -1)
        assert v1_ev_id > 0 and v2_ev_id > 0 and v1_ev_id != v2_ev_id

        # Crear tambien un evento independiente no vinculado a Tasks
        indep = container.manage_calendar_events_uc.create_event(
            CreateCalendarEventCommand(
                titulo="Reunion personal independiente",
                inicio_local=datetime(2026, 12, 15, 18, 0),
                fin_local=datetime(2026, 12, 15, 19, 0),
                tipo_evento=CalendarEventType.PERSONAL,
            )
        )
        assert indep.id is not None
        indep_id = int(indep.id)

        db_file = container.paths.db_file
        # Probar DELETE directo en SQLite saltandose la aplicacion y el repositorio
        conn = sqlite3.connect(str(db_file))
        try:
            conn.execute("PRAGMA foreign_keys=ON;")
            # 1. Evento vinculado a sesion vigente (v2) -> DEBE fallar con IntegrityError
            with pytest.raises(sqlite3.IntegrityError):
                conn.execute("DELETE FROM eventos_calendario WHERE id = ?", (v2_ev_id,))
            # 2. Evento vinculado a sesion historica (v1) -> DEBE fallar con IntegrityError
            with pytest.raises(sqlite3.IntegrityError):
                conn.execute("DELETE FROM eventos_calendario WHERE id = ?", (v1_ev_id,))

            # Comprobar que ambas referencias permanecen intactas y no-nulas
            v1_ref = conn.execute(
                "SELECT evento_calendario_id FROM sesiones_trabajo WHERE id = ?",
                (v1_ses.id,),
            ).fetchone()
            v2_ref = conn.execute(
                "SELECT evento_calendario_id FROM sesiones_trabajo WHERE id = ?",
                (v2_ses.id,),
            ).fetchone()
            assert v1_ref == (v1_ev_id,)
            assert v2_ref == (v2_ev_id,)

            # 3. Evento independiente NO vinculado a Tasks -> DEBE poder eliminarse normalmente
            conn.execute("DELETE FROM eventos_calendario WHERE id = ?", (indep_id,))
            conn.commit()
            assert (
                conn.execute(
                    "SELECT id FROM eventos_calendario WHERE id = ?", (indep_id,)
                ).fetchone()
                is None
            )
        finally:
            conn.close()

        # 4. Flujo legitimo de eliminacion completa de actividad sigue funcionando con ON DELETE RESTRICT
        assert container.manage_activities_uc.delete_activity(act.id) is True
        verify_sqlite_integrity(db_file)
    finally:
        container.shutdown()


def test_a5_01_migration_from_0007_to_0008_preserves_existing_data_and_enforces_restrict(
    tmp_path: Path,
) -> None:
    """Migra una BD real desde revision 20261208_0007 a head (20261208_0008) sin perder referencias."""
    db_path = tmp_path / "data" / "nexora.db"
    backups_dir = tmp_path / "backups"

    # 1. Inicializar BD en revision anterior (20261208_0007, con ON DELETE SET NULL)
    run_safe_migrations(db_path, backups_dir, target_revision="20261208_0007")

    # Sembrar datos reales (usuario, actividad, plan v1 historica + v2 vigente, sesiones y registro tiempo)
    conn = sqlite3.connect(str(db_path))
    try:
        conn.execute("PRAGMA foreign_keys=ON;")
        fks_before = conn.execute("PRAGMA foreign_key_list('sesiones_trabajo');").fetchall()
        ev_fk_before = [fk for fk in fks_before if fk[2] == "eventos_calendario"]
        assert ev_fk_before and ev_fk_before[0][6] == "SET NULL"

        now_iso = datetime(2026, 12, 8, 12, 0, tzinfo=UTC).isoformat()
        conn.execute(
            "INSERT INTO usuarios (id, nombre, zona_horaria, creado_en, actualizado_en) "
            "VALUES (1, 'Test', 'America/Bogota', ?, ?)",
            (now_iso, now_iso),
        )
        conn.execute(
            "INSERT INTO eventos_calendario (id, usuario_id, tipo_evento, titulo, descripcion, ubicacion_texto, "
            "inicio_utc, fin_utc, todo_el_dia, bloquea_disponibilidad, exdates_json, creado_en, actualizado_en) "
            "VALUES (10, 1, 'sesion_trabajo', 'Ses Hist v1', '', '', '2026-12-09T14:00:00+00:00', "
            "'2026-12-09T15:00:00+00:00', 0, 1, '[]', ?, ?)",
            (now_iso, now_iso),
        )
        conn.execute(
            "INSERT INTO eventos_calendario (id, usuario_id, tipo_evento, titulo, descripcion, ubicacion_texto, "
            "inicio_utc, fin_utc, todo_el_dia, bloquea_disponibilidad, exdates_json, creado_en, actualizado_en) "
            "VALUES (20, 1, 'sesion_trabajo', 'Ses Vig v2', '', '', '2026-12-10T14:00:00+00:00', "
            "'2026-12-10T15:00:00+00:00', 0, 1, '[]', ?, ?)",
            (now_iso, now_iso),
        )
        conn.execute(
            "INSERT INTO actividades (id, usuario_id, nombre, objetivos, categoria, prioridad, estado, "
            "fecha_entrega, tiempo_estimado_min, tiempo_registrado_min, notas, creado_en, actualizado_en) "
            "VALUES (1, 1, 'Act Migracion', 'Obj', 'taller', 'normal', 'en_desarrollo', '2026-12-20', 120, 30, '', ?, ?)",
            (now_iso, now_iso),
        )
        conn.execute(
            "INSERT INTO planes_desarrollo (id, actividad_id, objetivo_general, origen_generacion, creado_en) "
            "VALUES (1, 1, 'Obj plan', 'plantilla', ?)",
            (now_iso,),
        )
        conn.execute(
            "INSERT INTO versiones_plan (id, plan_id, numero_version, motivo_cambio, margen_aplicado_dias, "
            "fecha_meta_planificacion, tiempo_global_aplicado_min, creado_en) "
            "VALUES (1, 1, 1, 'v1', 2, '2026-12-18', 0, ?)",
            (now_iso,),
        )
        conn.execute(
            "INSERT INTO versiones_plan (id, plan_id, numero_version, version_origen_id, motivo_cambio, margen_aplicado_dias, "
            "fecha_meta_planificacion, tiempo_global_aplicado_min, creado_en) "
            "VALUES (2, 1, 2, 1, 'v2', 2, '2026-12-18', 0, ?)",
            (now_iso,),
        )
        conn.execute("UPDATE planes_desarrollo SET version_vigente_id = 2 WHERE id = 1")
        conn.execute(
            "INSERT INTO jornadas_plan (id, version_plan_id, orden, titulo, duracion_estimada_min, estado, tiempo_real_min, resultado_esperado, notas) "
            "VALUES (1, 1, 1, 'J1 v1', 60, 'pendiente', 30, '', '')"
        )
        conn.execute(
            "INSERT INTO jornadas_plan (id, version_plan_id, orden, titulo, duracion_estimada_min, estado, tiempo_real_min, resultado_esperado, notas) "
            "VALUES (2, 2, 1, 'J1 v2', 60, 'pendiente', 0, '', '')"
        )
        conn.execute(
            "INSERT INTO sesiones_trabajo (id, jornada_id, evento_calendario_id, inicio_utc, fin_utc, duracion_min, estado, tiempo_real_min) "
            "VALUES (100, 1, 10, '2026-12-09T14:00:00+00:00', '2026-12-09T15:00:00+00:00', 60, 'programada', 30)"
        )
        conn.execute(
            "INSERT INTO sesiones_trabajo (id, jornada_id, evento_calendario_id, inicio_utc, fin_utc, duracion_min, estado, tiempo_real_min) "
            "VALUES (200, 2, 20, '2026-12-10T14:00:00+00:00', '2026-12-10T15:00:00+00:00', 60, 'programada', 0)"
        )
        conn.execute(
            "INSERT INTO registros_tiempo_trabajo (id, actividad_id, version_plan_id, jornada_id, sesion_id, minutos, origen, registrado_at, nota) "
            "VALUES (1, 1, 1, 1, 100, 30, 'sesion_calendario', ?, 'Log previo a migracion')",
            (now_iso,),
        )
        conn.commit()
    finally:
        conn.close()

    # 2. Aplicar migracion a head (20261208_0008)
    run_safe_migrations(db_path, backups_dir, target_revision="head")
    verify_sqlite_integrity(db_path)

    # 3. Verificar que el esquema tiene RESTRICT y 100% de filas/referencias sobreviven intactas
    conn2 = sqlite3.connect(str(db_path))
    try:
        conn2.execute("PRAGMA foreign_keys=ON;")
        fks_after = conn2.execute("PRAGMA foreign_key_list('sesiones_trabajo');").fetchall()
        ev_fk_after = [fk for fk in fks_after if fk[2] == "eventos_calendario"]
        assert ev_fk_after and ev_fk_after[0][6] == "RESTRICT"

        rows = conn2.execute(
            "SELECT id, jornada_id, evento_calendario_id, tiempo_real_min FROM sesiones_trabajo ORDER BY id"
        ).fetchall()
        assert rows == [(100, 1, 10, 30), (200, 2, 20, 0)]

        # Tambien la referencia desde registros_tiempo_trabajo.sesion_id se preservo intacta!
        log_row = conn2.execute(
            "SELECT sesion_id, minutos FROM registros_tiempo_trabajo WHERE id = 1"
        ).fetchone()
        assert log_row == (100, 30)

        # Confirmar proteccion real ON DELETE RESTRICT tras migrar
        with pytest.raises(sqlite3.IntegrityError):
            conn2.execute("DELETE FROM eventos_calendario WHERE id = 10")
        with pytest.raises(sqlite3.IntegrityError):
            conn2.execute("DELETE FROM eventos_calendario WHERE id = 20")
    finally:
        conn2.close()


# =============================================================================
# A5-06 — Compatibilidad de UID ICS legacy ('ics:{raw_uid}') sin duplicados
# =============================================================================


def test_a5_06_legacy_ics_uids_migrate_without_duplicates_and_remain_idempotent(
    tmp_path: Path,
) -> None:
    """Inserta eventos reales con formato antiguo `ics:{raw_uid}` y reimporta el .ics original."""
    container = build_app_container(
        config_dir_override=tmp_path / "cfg",
        data_dir_override=tmp_path / "data",
    )
    try:
        # 1. Insertar eventos preexistentes en SQLite con formato antiguo `ics:{raw_uid}`
        with container.create_uow() as uow:
            uid = uow.calendar_repo.get_default_user_id()
            legacy_single = EventoCalendarioORM(
                usuario_id=uid,
                tipo_evento=CalendarEventType.ICS_IMPORTADO.value,
                titulo="Charla Legacy (titulo antiguo)",
                descripcion="",
                ubicacion_texto="",
                inicio_utc=datetime(2026, 12, 10, 14, 0, tzinfo=UTC),
                fin_utc=datetime(2026, 12, 10, 15, 0, tzinfo=UTC),
                todo_el_dia=False,
                bloquea_disponibilidad=True,
                external_uid="ics:legacy-single@nexora.local",
                exdates_json="[]",
            )
            legacy_master = EventoCalendarioORM(
                usuario_id=uid,
                tipo_evento=CalendarEventType.ICS_IMPORTADO.value,
                titulo="Seminario Legacy",
                descripcion="",
                ubicacion_texto="",
                inicio_utc=datetime(2026, 12, 7, 14, 0, tzinfo=UTC),
                fin_utc=datetime(2026, 12, 7, 15, 0, tzinfo=UTC),
                todo_el_dia=False,
                bloquea_disponibilidad=True,
                recurrencia_rrule="FREQ=WEEKLY;COUNT=3",
                external_uid="ics:legacy-series@nexora.local",
                exdates_json='["2026-12-14"]',
            )
            # Evento normal cuyo UID literal contiene `#2026-12-21` (prueba anti-colision legacy)
            legacy_colliding_normal = EventoCalendarioORM(
                usuario_id=uid,
                tipo_evento=CalendarEventType.ICS_IMPORTADO.value,
                titulo="Evento Normal Con Sufijo Fecha",
                descripcion="",
                ubicacion_texto="",
                inicio_utc=datetime(2026, 12, 21, 16, 0, tzinfo=UTC),
                fin_utc=datetime(2026, 12, 21, 17, 0, tzinfo=UTC),
                todo_el_dia=False,
                bloquea_disponibilidad=True,
                external_uid="ics:legacy-series@nexora.local#2026-12-21",
                exdates_json="[]",
            )
            uow.session.add_all([legacy_single, legacy_master, legacy_colliding_normal])
            uow.session.flush()

            legacy_exc = EventoCalendarioORM(
                usuario_id=uid,
                tipo_evento=CalendarEventType.ICS_IMPORTADO.value,
                titulo="Seminario Legacy (Movido)",
                descripcion="",
                ubicacion_texto="",
                inicio_utc=datetime(2026, 12, 15, 19, 0, tzinfo=UTC),
                fin_utc=datetime(2026, 12, 15, 20, 0, tzinfo=UTC),
                todo_el_dia=False,
                bloquea_disponibilidad=True,
                recurrencia_padre_id=int(legacy_master.id),
                recurrence_instance_date=date(2026, 12, 14),
                external_uid="ics:legacy-series@nexora.local#2026-12-14",
                exdates_json="[]",
            )
            uow.session.add(legacy_exc)
            uow.session.flush()

            orig_single_id = int(legacy_single.id)
            orig_master_id = int(legacy_master.id)
            orig_exc_id = int(legacy_exc.id)
            orig_colliding_id = int(legacy_colliding_normal.id)
            uow.commit()

        # 2. Reimportar el archivo ICS original correspondiente a esos 4 eventos
        ics_file = tmp_path / "legacy_reimport.ics"
        ics_file.write_text(
            "\r\n".join(
                [
                    "BEGIN:VCALENDAR",
                    "VERSION:2.0",
                    "PRODID:-//NEXORA A5-06 Legacy//ES",
                    "BEGIN:VEVENT",
                    "UID:legacy-single@nexora.local",
                    "SUMMARY:Charla Legacy Actualizada",
                    "DTSTART;TZID=America/Bogota:20261210T090000",
                    "DTEND;TZID=America/Bogota:20261210T100000",
                    "END:VEVENT",
                    "BEGIN:VEVENT",
                    "UID:legacy-series@nexora.local",
                    "SUMMARY:Seminario Legacy Actualizado",
                    "DTSTART;TZID=America/Bogota:20261207T090000",
                    "DTEND;TZID=America/Bogota:20261207T100000",
                    "RRULE:FREQ=WEEKLY;COUNT=3",
                    "END:VEVENT",
                    "BEGIN:VEVENT",
                    "UID:legacy-series@nexora.local",
                    "RECURRENCE-ID;TZID=America/Bogota:20261214T090000",
                    "SUMMARY:Seminario Legacy (Movido al Martes)",
                    "DTSTART;TZID=America/Bogota:20261215T140000",
                    "DTEND;TZID=America/Bogota:20261215T150000",
                    "END:VEVENT",
                    "BEGIN:VEVENT",
                    "UID:legacy-series@nexora.local#2026-12-21",
                    "SUMMARY:Evento Normal Con Sufijo Fecha Actualizado",
                    "DTSTART;TZID=America/Bogota:20261221T110000",
                    "DTEND;TZID=America/Bogota:20261221T120000",
                    "END:VEVENT",
                    "END:VCALENDAR",
                    "",
                ]
            ),
            encoding="utf-8",
            newline="",
        )

        # Primera reimportacion: debe reconocer los 4 eventos legacy y migrarlos sin duplicar!
        r1 = container.import_ics_uc.execute(ImportIcsCommand(ics_path=ics_file))
        assert r1.created_count == 0
        assert r1.updated_count == 4
        assert r1.rejected_count == 0

        with container.create_uow() as uow:
            evs_r1 = uow.calendar_repo.list_events()
        assert len(evs_r1) == 4
        by_id_r1 = {int(e.id or -1): e for e in evs_r1}
        assert set(by_id_r1.keys()) == {
            orig_single_id,
            orig_master_id,
            orig_exc_id,
            orig_colliding_id,
        }
        # Verificar migracion in-place a formato canonico y preservacion de relaciones padre-hijo
        assert by_id_r1[orig_single_id].titulo == "Charla Legacy Actualizada"
        assert (by_id_r1[orig_single_id].external_uid or "").startswith("ics:m:")
        assert (by_id_r1[orig_master_id].external_uid or "").startswith("ics:m:")
        assert (by_id_r1[orig_exc_id].external_uid or "").startswith("ics:e:")
        assert by_id_r1[orig_exc_id].recurrencia_padre_id == orig_master_id
        assert date(2026, 12, 14) in by_id_r1[orig_master_id].exdates
        assert by_id_r1[orig_colliding_id].recurrencia_padre_id is None
        assert (by_id_r1[orig_colliding_id].external_uid or "").startswith("ics:m:")

        # Segunda reimportacion consecutiva: 100% idempotente (0 creados, mismos 4 IDs)
        r2 = container.import_ics_uc.execute(ImportIcsCommand(ics_path=ics_file))
        assert r2.created_count == 0
        assert r2.updated_count == 4

        with container.create_uow() as uow:
            evs_r2 = uow.calendar_repo.list_events()
        assert len(evs_r2) == 4
        assert {int(e.id or -1) for e in evs_r2} == set(by_id_r1.keys())

        # Expansion de calendario coherente: 7 dic, 15 dic (excepcion), 21 dic (serie) + 10 dic + 21 dic (normal)
        occs = expand_calendar_events(evs_r2, date(2026, 12, 1), date(2026, 12, 31))
        sem_dates = sorted(
            o.inicio_local.date() for o in occs if "Seminario Legacy" in o.titulo
        )
        assert sem_dates == [date(2026, 12, 7), date(2026, 12, 15), date(2026, 12, 21)]
    finally:
        container.shutdown()


def test_a5_06_exact_same_date_collision_legacy_normal_uid_vs_recurrence_exception(
    tmp_path: Path,
) -> None:
    """Caso limite exacto: evento normal legacy `ics:foo#2026-12-21` vs excepcion RECURRENCE-ID 2026-12-21 de `UID:foo`."""
    container = build_app_container(
        config_dir_override=tmp_path / "cfg",
        data_dir_override=tmp_path / "data",
    )
    try:
        # 1. Sembrar en SQLite real el evento normal legacy `ics:foo#2026-12-21`
        #    y la serie recurrente legacy `ics:foo` (SIN procesar el evento normal en el ICS posterior).
        with container.create_uow() as uow:
            uid = uow.calendar_repo.get_default_user_id()
            legacy_normal = EventoCalendarioORM(
                usuario_id=uid,
                tipo_evento=CalendarEventType.ICS_IMPORTADO.value,
                titulo="Evento Normal Legacy foo#2026-12-21",
                descripcion="Contenido original independiente",
                ubicacion_texto="Sala A",
                inicio_utc=datetime(2026, 12, 21, 16, 0, tzinfo=UTC),
                fin_utc=datetime(2026, 12, 21, 17, 0, tzinfo=UTC),
                todo_el_dia=False,
                bloquea_disponibilidad=True,
                recurrencia_padre_id=None,
                recurrence_instance_date=None,
                external_uid="ics:foo#2026-12-21",
                exdates_json="[]",
            )
            legacy_master = EventoCalendarioORM(
                usuario_id=uid,
                tipo_evento=CalendarEventType.ICS_IMPORTADO.value,
                titulo="Serie Legacy foo",
                descripcion="Serie semanal original",
                ubicacion_texto="Aula 101",
                inicio_utc=datetime(2026, 12, 7, 14, 0, tzinfo=UTC),
                fin_utc=datetime(2026, 12, 7, 15, 0, tzinfo=UTC),
                todo_el_dia=False,
                bloquea_disponibilidad=True,
                recurrencia_rrule="FREQ=WEEKLY;COUNT=4",
                recurrencia_padre_id=None,
                recurrence_instance_date=None,
                external_uid="ics:foo",
                exdates_json="[]",
            )
            uow.session.add_all([legacy_normal, legacy_master])
            uow.session.flush()
            orig_normal_id = int(legacy_normal.id)
            orig_master_id = int(legacy_master.id)
            uow.commit()

        # 2. Importar ICS que contiene la serie `UID:foo` y su excepcion RECURRENCE-ID para 2026-12-21
        #    (el evento normal `foo#2026-12-21` NO viene en este ICS).
        ics_exception_file = tmp_path / "foo_series_with_2026_12_21_exception.ics"
        ics_exception_file.write_text(
            "\r\n".join(
                [
                    "BEGIN:VCALENDAR",
                    "VERSION:2.0",
                    "PRODID:-//NEXORA A5-06 Collision//ES",
                    "BEGIN:VEVENT",
                    "UID:foo",
                    "SUMMARY:Serie Legacy foo",
                    "DESCRIPTION:Serie semanal original",
                    "DTSTART;TZID=America/Bogota:20261207T090000",
                    "DTEND;TZID=America/Bogota:20261207T100000",
                    "RRULE:FREQ=WEEKLY;COUNT=4",
                    "END:VEVENT",
                    "BEGIN:VEVENT",
                    "UID:foo",
                    "RECURRENCE-ID;TZID=America/Bogota:20261221T090000",
                    "SUMMARY:Serie Legacy foo (Excepcion 21 Dic -> 22 Dic)",
                    "DESCRIPTION:Instancia reprogramada de la serie foo",
                    "DTSTART;TZID=America/Bogota:20261222T110000",
                    "DTEND;TZID=America/Bogota:20261222T120000",
                    "END:VEVENT",
                    "END:VCALENDAR",
                    "",
                ]
            ),
            encoding="utf-8",
            newline="",
        )

        r1 = container.import_ics_uc.execute(ImportIcsCommand(ics_path=ics_exception_file))
        # El master legacy `ics:foo` se actualiza in-place (1 updated) y la excepcion se crea aparte (1 created)
        assert r1.created_count == 1
        assert r1.updated_count == 1
        assert r1.rejected_count == 0

        with container.create_uow() as uow:
            evs_r1 = uow.calendar_repo.list_events()
        assert len(evs_r1) == 3
        by_id_r1 = {int(e.id or -1): e for e in evs_r1}

        # 3. Verificar que el evento normal preexistente NO fue confundido, sobrescrito ni convertido en excepcion
        normal_ev = by_id_r1[orig_normal_id]
        assert normal_ev.titulo == "Evento Normal Legacy foo#2026-12-21"
        assert normal_ev.descripcion == "Contenido original independiente"
        assert normal_ev.recurrencia_padre_id is None
        assert normal_ev.recurrence_instance_date is None
        assert normal_ev.external_uid == "ics:foo#2026-12-21"

        # 4. Verificar que el master legacy conservo su ID, migro a `ics:m:...` y registro EXDATE 2026-12-21
        master_ev = by_id_r1[orig_master_id]
        assert (master_ev.external_uid or "").startswith("ics:m:")
        assert date(2026, 12, 21) in master_ev.exdates

        # 5. Verificar que la excepcion se creo como registro separado, vinculada al master `foo`
        exc_ids = [eid for eid in by_id_r1 if eid not in {orig_normal_id, orig_master_id}]
        assert len(exc_ids) == 1
        exc_id = exc_ids[0]
        exc_ev = by_id_r1[exc_id]
        assert exc_ev.id != orig_normal_id
        assert exc_ev.titulo == "Serie Legacy foo (Excepcion 21 Dic -> 22 Dic)"
        assert exc_ev.recurrencia_padre_id == orig_master_id
        assert exc_ev.recurrence_instance_date == date(2026, 12, 21)
        assert (exc_ev.external_uid or "").startswith("ics:e:")
        assert (exc_ev.external_uid or "").endswith("#2026-12-21")

        # 6. Segunda importacion consecutiva del mismo ICS: 100% idempotente (sin duplicados)
        r2 = container.import_ics_uc.execute(ImportIcsCommand(ics_path=ics_exception_file))
        assert r2.created_count == 0
        assert r2.updated_count == 2
        assert r2.rejected_count == 0

        with container.create_uow() as uow:
            evs_r2 = uow.calendar_repo.list_events()
        assert len(evs_r2) == 3
        assert {int(e.id or -1) for e in evs_r2} == {orig_normal_id, orig_master_id, exc_id}

        # 7. Si posteriormente se reimporta el evento normal `UID:foo#2026-12-21`, migra a `ics:m:...`
        #    conservando su ID original y sin tocar la excepcion `ics:e:...#2026-12-21`.
        ics_normal_file = tmp_path / "foo_normal_reimport.ics"
        ics_normal_file.write_text(
            "\r\n".join(
                [
                    "BEGIN:VCALENDAR",
                    "VERSION:2.0",
                    "PRODID:-//NEXORA A5-06 Collision Normal//ES",
                    "BEGIN:VEVENT",
                    "UID:foo#2026-12-21",
                    "SUMMARY:Evento Normal Legacy foo#2026-12-21 (Actualizado)",
                    "DTSTART;TZID=America/Bogota:20261221T110000",
                    "DTEND;TZID=America/Bogota:20261221T120000",
                    "END:VEVENT",
                    "END:VCALENDAR",
                    "",
                ]
            ),
            encoding="utf-8",
            newline="",
        )
        r3 = container.import_ics_uc.execute(ImportIcsCommand(ics_path=ics_normal_file))
        assert r3.created_count == 0
        assert r3.updated_count == 1
        assert r3.rejected_count == 0

        with container.create_uow() as uow:
            evs_r3 = uow.calendar_repo.list_events()
        assert len(evs_r3) == 3
        by_id_r3 = {int(e.id or -1): e for e in evs_r3}
        assert (by_id_r3[orig_normal_id].external_uid or "").startswith("ics:m:")
        assert by_id_r3[orig_normal_id].recurrencia_padre_id is None
        assert by_id_r3[orig_normal_id].recurrence_instance_date is None
        assert (by_id_r3[exc_id].external_uid or "").startswith("ics:e:")
        assert by_id_r3[exc_id].recurrencia_padre_id == orig_master_id
    finally:
        container.shutdown()
