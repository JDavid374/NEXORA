"""Pruebas unitarias e integracion dedicadas a los hallazgos A4-01..A4-09 de Auditoria 3 Ronda 2."""

from __future__ import annotations

import os
import shutil
import sqlite3
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

os.environ.setdefault("QT_QUICK_CONTROLS_STYLE", "Basic")

import pytest

from nexora.application.dto.calendar_dto import ImportIcsCommand
from nexora.application.dto.tasks_dto import (
    CreateActivityCommand,
    GeneratePlanCommand,
    ReorganizePlanCommand,
)
from nexora.bootstrap import build_app_container
from nexora.domain.entities.calendar import CapacidadDiaria, EventoCalendario
from nexora.domain.enums.domain_enums import (
    AttachmentStorageMode,
    CalendarEventType,
    JourneyStatus,
    TaskCategory,
    TaskPriority,
    WorkSessionStatus,
)
from nexora.domain.exceptions.errors import DomainValidationError, PersistenceError
from nexora.domain.services.rrule_expander import expand_calendar_events, validate_rrule
from nexora.infrastructure.calendar.ics_importer import ICalendarOfflineParser
from nexora.infrastructure.persistence.database.backup_archive import (
    create_integral_backup_zip,
    restore_integral_backup_zip,
)
from nexora.presentation.viewmodels.calendar_vm import build_daily_load_settings_snapshot
from nexora.presentation.viewmodels.tasks_vm import build_margin_policy_table

# --- A4-01: Integridad historica sin ON DELETE SET NULL + guardias en sesiones y VM ---


def test_a4_01_reorganize_preserves_historical_calendar_refs_and_blocks_historical_mutations(
    qapp: object, tmp_path: Path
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
                nombre="Proyecto Historico A4-01",
                objetivos="Validar referencias historicas intactas",
                categoria=TaskCategory.PROYECTO,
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
        v1 = g1.version
        v1_session_snapshots = [
            (s.id, s.evento_calendario_id, s.estado, s.tiempo_real_min)
            for j in v1.jornadas
            for s in j.sesiones
        ]
        assert v1_session_snapshots
        assert all(ev_id is not None for _, ev_id, _, _ in v1_session_snapshots)

        # Reorganizar a v2
        g2 = container.reorganize_plan_uc.execute(
            ReorganizePlanCommand(
                actividad_id=act.id,
                motivo_cambio="Replan A4-01",
                daily_load=dl,
                margin_table=margins,
                reference_today=date(2026, 12, 8),
            )
        )
        v2 = g2.version
        assert v2.numero_version == 2

        # 1. Las sesiones de v1 deben mantener exactamente sus evento_calendario_id y estado
        with container.create_uow() as uow:
            v1_after = uow.tasks_repo.get_plan_version(int(v1.id or -1))
            assert v1_after is not None
            after_snapshots = [
                (s.id, s.evento_calendario_id, s.estado, s.tiempo_real_min)
                for j in v1_after.jornadas
                for s in j.sesiones
            ]
            assert after_snapshots == v1_session_snapshots

            # Los EventoCalendario de v1 siguen existiendo en BD (sin ON DELETE SET NULL)
            old_cal_ids = {int(ev_id) for _, ev_id, _, _ in v1_session_snapshots if ev_id is not None}
            for cid in old_cal_ids:
                assert uow.calendar_repo.get_event(cid) is not None

            # Pero CalendarRepository.list_events() excluye los reemplazados liberando disponibilidad
            live_ids = {ev.id for ev in uow.calendar_repo.list_events()}
            assert old_cal_ids.isdisjoint(live_ids)

            # 2. mark_session_status() bloquea modificaciones sobre sesiones historicas
            first_v1_ses_id = int(v1_session_snapshots[0][0] or -1)
            with pytest.raises(DomainValidationError, match="histórica"):
                uow.tasks_repo.mark_session_status(first_v1_ses_id, WorkSessionStatus.CANCELADA)

        # 3. TasksViewModel bloquea logTime y reorganizePlanDetailed en contexto historico
        container.tasks_vm.refresh()
        container.tasks_vm.selectActivity(act.id)
        container.tasks_vm.selectPlanVersion(int(v1.id or -1))
        before_time = container.manage_activities_uc.get_activity(act.id)
        assert before_time is not None
        container.tasks_vm.logTime(act.id, 30, -1)
        container.tasks_vm.reorganizePlanDetailed(act.id, "Intento ilegal", 15, -1, "", [], [])
        after_blocked = container.manage_activities_uc.get_activity(act.id)
        assert after_blocked is not None
        assert after_blocked.tiempo_registrado_min == before_time.tiempo_registrado_min
        assert after_blocked.plan is not None and len(after_blocked.plan.versiones) == 2
    finally:
        container.shutdown()


# --- A4-02: Coherencia de tiempo en jornada con >= 2 sesiones y tiempo adicional en reorganizacion ---


def test_a4_02_multi_session_distribution_and_off_calendar_reorganization_time(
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
                nombre="Taller Multi-Sesion A4-02",
                objetivos="Jornada con dos sesiones de 60 min",
                categoria=TaskCategory.TALLER,
                prioridad=TaskPriority.NORMAL,
                fecha_entrega=date(2026, 12, 20),
                tiempo_estimado_min=180,
            )
        )
        assert act.id is not None

        # Crear plan v1 donde J1 tiene EXACTO 2 sesiones programadas de 60 min cada una (120m total)
        with container.create_uow() as uow:
            uid = uow.calendar_repo.get_default_user_id()
            ev1 = uow.calendar_repo.create_event(
                EventoCalendario(
                    id=None,
                    usuario_id=uid,
                    tipo_evento=CalendarEventType.SESION_TRABAJO,
                    titulo="S1",
                    inicio_utc=datetime(2026, 12, 10, 14, 0, tzinfo=UTC),
                    fin_utc=datetime(2026, 12, 10, 15, 0, tzinfo=UTC),
                    referencia_entidad_id=act.id,
                )
            )
            ev2 = uow.calendar_repo.create_event(
                EventoCalendario(
                    id=None,
                    usuario_id=uid,
                    tipo_evento=CalendarEventType.SESION_TRABAJO,
                    titulo="S2",
                    inicio_utc=datetime(2026, 12, 10, 16, 0, tzinfo=UTC),
                    fin_utc=datetime(2026, 12, 10, 17, 0, tzinfo=UTC),
                    referencia_entidad_id=act.id,
                )
            )
            ev3 = uow.calendar_repo.create_event(
                EventoCalendario(
                    id=None,
                    usuario_id=uid,
                    tipo_evento=CalendarEventType.SESION_TRABAJO,
                    titulo="S3",
                    inicio_utc=datetime(2026, 12, 11, 14, 0, tzinfo=UTC),
                    fin_utc=datetime(2026, 12, 11, 15, 0, tzinfo=UTC),
                    referencia_entidad_id=act.id,
                )
            )
            _, v1 = uow.tasks_repo.create_or_add_plan_version(
                actividad_id=act.id,
                objetivo_general="Objetivo A4-02",
                origen_generacion=container.manage_activities_uc.get_activity(act.id).plan.origen_generacion
                if container.manage_activities_uc.get_activity(act.id).plan  # type: ignore[union-attr]
                else __import__("nexora.domain.enums.domain_enums", fromlist=["PlanGenerationOrigin"]).PlanGenerationOrigin.PLANTILLA,
                motivo_cambio="Inicial",
                margen_aplicado_dias=2,
                fecha_meta_planificacion=date(2026, 12, 18),
                version_origen_id=None,
                stages_payload=[{"orden": 1, "titulo": "Etapa 1", "descripcion": "", "resultado_esperado": ""}],
                journeys_payload=[
                    {
                        "etapa_orden": 1,
                        "orden": 1,
                        "titulo": "Jornada Doble",
                        "fecha_sugerida": date(2026, 12, 10),
                        "duracion_estimada_min": 120,
                        "estado": JourneyStatus.PENDIENTE.value,
                        "instrucciones": [{"contenido": "Paso 1", "completada": False}],
                        "sesiones": [
                            {
                                "evento_calendario_id": ev1.id,
                                "inicio_utc": ev1.inicio_utc,
                                "fin_utc": ev1.fin_utc,
                                "duracion_min": 60,
                                "estado": WorkSessionStatus.PROGRAMADA.value,
                                "tiempo_real_min": 0,
                            },
                            {
                                "evento_calendario_id": ev2.id,
                                "inicio_utc": ev2.inicio_utc,
                                "fin_utc": ev2.fin_utc,
                                "duracion_min": 60,
                                "estado": WorkSessionStatus.PROGRAMADA.value,
                                "tiempo_real_min": 0,
                            },
                        ],
                    },
                    {
                        "etapa_orden": 1,
                        "orden": 2,
                        "titulo": "Jornada Cierre",
                        "fecha_sugerida": date(2026, 12, 11),
                        "duracion_estimada_min": 60,
                        "estado": JourneyStatus.PENDIENTE.value,
                        "instrucciones": [{"contenido": "Paso 2", "completada": False}],
                        "sesiones": [
                            {
                                "evento_calendario_id": ev3.id,
                                "inicio_utc": ev3.inicio_utc,
                                "fin_utc": ev3.fin_utc,
                                "duracion_min": 60,
                                "estado": WorkSessionStatus.PROGRAMADA.value,
                                "tiempo_real_min": 0,
                            }
                        ],
                    },
                ],
            )
            uow.commit()

        j1_id = int(v1.jornadas[0].id or -1)
        j2_id = int(v1.jornadas[1].id or -1)

        # Registrar 90 min en J1 DESPUES de que ocurrieron ambas sesiones (2026-12-10 18:00 UTC — A5-04):
        # debe repartirse 60 + 30 entre las dos sesiones pasadas, sin inflar S1 a 90!
        container.manage_activities_uc.log_time(
            act.id,
            90,
            jornada_id=j1_id,
            reference_now_utc=datetime(2026, 12, 10, 18, 0, tzinfo=UTC),
        )
        act_mid = container.manage_activities_uc.get_activity(act.id)
        assert act_mid is not None and act_mid.plan is not None
        v1_mid = act_mid.plan.versiones[0]
        j1_mid = v1_mid.jornadas[0]
        assert j1_mid.tiempo_real_min == 90
        assert [s.tiempo_real_min for s in j1_mid.sesiones] == [60, 30]
        assert all(s.tiempo_real_min <= s.duracion_min for s in j1_mid.sesiones)

        # Reorganizar con 25 min adicionales sobre J1 -> total 115 min en J1 (90 previos + 25 extra)
        reorg = container.reorganize_plan_uc.execute(
            ReorganizePlanCommand(
                actividad_id=act.id,
                motivo_cambio="Tiempo adicional fuera de calendario",
                daily_load=dl,
                margin_table=margins,
                extra_logged_minutes=25,
                extra_logged_jornada_id=j1_id,
                reference_today=date(2026, 12, 8),
            )
        )
        v2 = reorg.version
        assert reorg.actividad.tiempo_registrado_min == 115
        assert sum(j.tiempo_real_min for j in v2.jornadas) == 115
        for j in v2.jornadas:
            assert j.tiempo_contabilizado_min == j.tiempo_real_min
        # Verificar existencia de registros independientes no sinteticos en v2 (A5-04)
        v2_time_logs = [r for j in v2.jornadas for r in j.registros_tiempo]
        assert v2_time_logs
        assert sum(r.minutos for r in v2_time_logs) == 115
        assert all(not s.es_registro_fuera_calendario for j in v2.jornadas for s in j.sesiones)

        # Verificar que v1 historica conserva intactas sus 2 sesiones [60, 30]
        with container.create_uow() as uow:
            v1_frozen = uow.tasks_repo.get_plan_version(int(v1.id or -1))
            assert v1_frozen is not None
            assert [s.tiempo_real_min for s in v1_frozen.jornadas[0].sesiones] == [60, 30]
            assert j2_id > 0
    finally:
        container.shutdown()


# --- A4-04: Remapeo exacto de etapas durante reorganizacion (5 escenarios exigidos) ---


def _seed_plan_with_stages(
    container: object,
    *,
    name: str,
    due_date: date,
    stages_spec: list[tuple[int, str]],
    journeys_spec: list[tuple[int, str, JourneyStatus, int]],
) -> int:
    from nexora.domain.enums.domain_enums import PlanGenerationOrigin

    act = container.manage_activities_uc.create_activity(  # type: ignore[attr-defined]
        CreateActivityCommand(
            nombre=name,
            objetivos="Prueba A4-04",
            categoria=TaskCategory.PROYECTO,
            prioridad=TaskPriority.HIGH,
            fecha_entrega=due_date,
            tiempo_estimado_min=sum(d for _, _, _, d in journeys_spec),
        )
    )
    assert act.id is not None
    with container.create_uow() as uow:  # type: ignore[attr-defined]
        uow.tasks_repo.create_or_add_plan_version(
            actividad_id=act.id,
            objetivo_general="Objetivo etapas",
            origen_generacion=PlanGenerationOrigin.PLANTILLA,
            motivo_cambio="Seed",
            margen_aplicado_dias=1,
            fecha_meta_planificacion=due_date,
            version_origen_id=None,
            stages_payload=[
                {"orden": o, "titulo": t, "descripcion": "", "resultado_esperado": ""}
                for o, t in stages_spec
            ],
            journeys_payload=[
                {
                    "etapa_orden": st_o,
                    "orden": idx,
                    "titulo": title,
                    "fecha_sugerida": due_date,
                    "duracion_estimada_min": dur,
                    "estado": status.value,
                    "tiempo_real_min": dur if status == JourneyStatus.COMPLETADA else 0,
                    "instrucciones": [
                        {
                            "contenido": f"Ins {idx}",
                            "completada": status == JourneyStatus.COMPLETADA,
                        }
                    ],
                    "sesiones": [],
                }
                for idx, (st_o, title, status, dur) in enumerate(journeys_spec, start=1)
            ],
        )
        uow.commit()
    return int(act.id)


def test_a4_04_stage_remapping_across_all_five_reorganization_scenarios(tmp_path: Path) -> None:
    container = build_app_container(
        config_dir_override=tmp_path / "cfg",
        data_dir_override=tmp_path / "data",
    )
    try:
        dl = build_daily_load_settings_snapshot(container.config)
        margins = build_margin_policy_table(container.config)

        # Escenario 1: Una etapa con jornadas completadas y pendientes
        act1 = _seed_plan_with_stages(
            container,
            name="A4-04 Esc1",
            due_date=date(2026, 12, 18),
            stages_spec=[(1, "Etapa Unica")],
            journeys_spec=[
                (1, "J1 Done", JourneyStatus.COMPLETADA, 60),
                (1, "J2 Pend", JourneyStatus.PENDIENTE, 60),
            ],
        )
        r1 = container.reorganize_plan_uc.execute(
            ReorganizePlanCommand(
                actividad_id=act1,
                motivo_cambio="Esc1",
                daily_load=dl,
                margin_table=margins,
                reference_today=date(2026, 12, 8),
            )
        )
        assert len(r1.version.etapas) == 1
        assert all(j.etapa_id == r1.version.etapas[0].id for j in r1.version.jornadas)

        # Escenario 2: Tres etapas (E1 completada, E2 y E3 pendientes) con disponibilidad suficiente (>=2)
        act2 = _seed_plan_with_stages(
            container,
            name="A4-04 Esc2",
            due_date=date(2026, 12, 18),
            stages_spec=[(1, "Etapa 1"), (2, "Etapa 2"), (3, "Etapa 3")],
            journeys_spec=[
                (1, "J1 Done", JourneyStatus.COMPLETADA, 60),
                (2, "J2 Pend", JourneyStatus.PENDIENTE, 120),
                (3, "J3 Pend", JourneyStatus.PENDIENTE, 120),
            ],
        )
        r2 = container.reorganize_plan_uc.execute(
            ReorganizePlanCommand(
                actividad_id=act2,
                motivo_cambio="Esc2",
                daily_load=dl,
                margin_table=margins,
                reference_today=date(2026, 12, 8),
            )
        )
        stage_map2 = {e.id: e.titulo for e in r2.version.etapas}
        assert len(r2.version.etapas) == 3
        done_j2 = [j for j in r2.version.jornadas if j.estado == JourneyStatus.COMPLETADA]
        pend_j2 = [j for j in r2.version.jornadas if j.estado != JourneyStatus.COMPLETADA]
        assert stage_map2[done_j2[0].etapa_id] == "Etapa 1"
        assert all(stage_map2[j.etapa_id] != "Etapa 1" for j in pend_j2)

        # Escenario 3: Tres etapas con disponibilidad limitada a 1 sola jornada (1 sesion de 60m)
        with container.create_uow() as uow:
            uow.calendar_repo.upsert_daily_capacity(
                CapacidadDiaria(
                    id=None,
                    usuario_id=1,
                    fecha_especifica=date(2026, 12, 16),
                    max_horas=1.0,
                    max_sesiones=1,
                    duracion_min_min=30,
                    duracion_max_min=60,
                    descanso_min=15,
                    max_consecutivas=1,
                    es_dia_descanso=False,
                    reserva_libre_min=60,
                )
            )
            uow.commit()

        act3 = _seed_plan_with_stages(
            container,
            name="A4-04 Esc3",
            due_date=date(2026, 12, 16),
            stages_spec=[(1, "Etapa 1"), (2, "Etapa 2"), (3, "Etapa 3")],
            journeys_spec=[
                (1, "J1 Done", JourneyStatus.COMPLETADA, 60),
                (2, "J2 Pend", JourneyStatus.PENDIENTE, 90),
                (3, "J3 Pend", JourneyStatus.PENDIENTE, 90),
            ],
        )
        r3 = container.reorganize_plan_uc.execute(
            ReorganizePlanCommand(
                actividad_id=act3,
                motivo_cambio="Esc3 - 1 bloque",
                daily_load=dl,
                margin_table=margins,
                reference_today=date(2026, 12, 16),
            )
        )
        stage_map3 = {e.id: e.titulo for e in r3.version.etapas}
        done_j3 = [j for j in r3.version.jornadas if j.estado == JourneyStatus.COMPLETADA]
        pend_j3 = [j for j in r3.version.jornadas if j.estado != JourneyStatus.COMPLETADA]
        assert len(r3.version.etapas) == 2
        assert stage_map3[done_j3[0].etapa_id] == "Etapa 1"
        assert len(pend_j3) == 1
        assert pend_j3[0].etapa_id != done_j3[0].etapa_id
        assert "Etapa 2" in stage_map3[pend_j3[0].etapa_id] and "Etapa 3" in stage_map3[pend_j3[0].etapa_id]
        # Tambien conserva el esfuerzo no programado (180m pend -> 60m prog + 120m sin horario)
        assert r3.esfuerzo_pendiente_min == 180
        assert r3.esfuerzo_programado_min == 60
        assert r3.esfuerzo_sin_horario_min == 120

        # Escenario 4: Ausencia total de disponibilidad (domingo dia de descanso)
        act4 = _seed_plan_with_stages(
            container,
            name="A4-04 Esc4",
            due_date=date(2026, 12, 13),  # Domingo = descanso
            stages_spec=[(1, "Etapa 1"), (2, "Etapa 2"), (3, "Etapa 3")],
            journeys_spec=[
                (1, "J1 Done", JourneyStatus.COMPLETADA, 60),
                (2, "J2 Pend", JourneyStatus.PENDIENTE, 60),
                (3, "J3 Pend", JourneyStatus.PENDIENTE, 60),
            ],
        )
        r4 = container.reorganize_plan_uc.execute(
            ReorganizePlanCommand(
                actividad_id=act4,
                motivo_cambio="Esc4 - sin disponibilidad",
                daily_load=dl,
                margin_table=margins,
                reference_today=date(2026, 12, 13),
            )
        )
        stage_map4 = {e.id: e.titulo for e in r4.version.etapas}
        done_j4 = [j for j in r4.version.jornadas if j.estado == JourneyStatus.COMPLETADA]
        pend_j4 = [j for j in r4.version.jornadas if j.estado != JourneyStatus.COMPLETADA]
        assert len(r4.version.etapas) == 2
        assert stage_map4[done_j4[0].etapa_id] == "Etapa 1"
        assert pend_j4[0].etapa_id != done_j4[0].etapa_id
        assert r4.esfuerzo_sin_horario_min == 120

        # Escenario 5: Etapa 1 compartida (J1 completada + J2 pendiente) + Etapa 2 (J3 pendiente) con 1 bloque
        with container.create_uow() as uow:
            uow.calendar_repo.upsert_daily_capacity(
                CapacidadDiaria(
                    id=None,
                    usuario_id=1,
                    fecha_especifica=date(2026, 12, 17),
                    max_horas=1.0,
                    max_sesiones=1,
                    duracion_min_min=30,
                    duracion_max_min=60,
                    descanso_min=15,
                    max_consecutivas=1,
                    es_dia_descanso=False,
                    reserva_libre_min=60,
                )
            )
            uow.commit()
        act5 = _seed_plan_with_stages(
            container,
            name="A4-04 Esc5",
            due_date=date(2026, 12, 17),
            stages_spec=[(1, "Etapa Mixta"), (2, "Etapa Final")],
            journeys_spec=[
                (1, "J1 Done", JourneyStatus.COMPLETADA, 60),
                (1, "J2 Pend", JourneyStatus.PENDIENTE, 60),
                (2, "J3 Pend", JourneyStatus.PENDIENTE, 60),
            ],
        )
        r5 = container.reorganize_plan_uc.execute(
            ReorganizePlanCommand(
                actividad_id=act5,
                motivo_cambio="Esc5 - etapa mixta compactada",
                daily_load=dl,
                margin_table=margins,
                reference_today=date(2026, 12, 17),
            )
        )
        stage_map5 = {e.id: e.titulo for e in r5.version.etapas}
        done_j5 = [j for j in r5.version.jornadas if j.estado == JourneyStatus.COMPLETADA]
        pend_j5 = [j for j in r5.version.jornadas if j.estado != JourneyStatus.COMPLETADA]
        assert len(r5.version.etapas) == 2
        assert stage_map5[done_j5[0].etapa_id] == "Etapa Mixta"
        assert pend_j5[0].etapa_id != done_j5[0].etapa_id
        assert "Etapa Mixta" in stage_map5[pend_j5[0].etapa_id]
        assert "Etapa Final" in stage_map5[pend_j5[0].etapa_id]
    finally:
        container.shutdown()


# --- A4-05: Edicion de etapas/instrucciones y bloqueo de eliminacion sin reasignacion ---


def test_a4_05_stage_deletion_requires_reassignment_and_allows_full_editing(tmp_path: Path) -> None:
    container = build_app_container(
        config_dir_override=tmp_path / "cfg",
        data_dir_override=tmp_path / "data",
    )
    try:
        dl = build_daily_load_settings_snapshot(container.config)
        margins = build_margin_policy_table(container.config)
        act = container.manage_activities_uc.create_activity(
            CreateActivityCommand(
                nombre="Actividad CRUD A4-05",
                objetivos="Editar y reasignar etapas",
                categoria=TaskCategory.TALLER,
                prioridad=TaskPriority.NORMAL,
                fecha_entrega=date(2026, 12, 20),
                tiempo_estimado_min=180,
            )
        )
        assert act.id is not None
        gen = container.generate_plan_uc.execute(
            GeneratePlanCommand(
                actividad_id=act.id,
                daily_load=dl,
                margin_table=margins,
                reference_today=date(2026, 12, 8),
            )
        )
        st1 = gen.version.etapas[0]
        st2 = gen.version.etapas[1]
        assert st1.id is not None and st2.id is not None

        # Editar titulo, descripcion y resultado esperado de la etapa
        container.manage_activities_uc.update_plan_stage(
            st1.id,
            "Etapa 1 Editada",
            descripcion="Nueva descripcion",
            resultado_esperado="Entregable verificado",
        )
        # Intentar eliminar st1 con jornadas asociadas SIN reasignar debe fallar
        with pytest.raises(DomainValidationError, match="Reasígnalas"):
            container.manage_activities_uc.delete_plan_stage(st1.id)

        # Eliminar st1 reasignando sus jornadas a st2 debe funcionar sin dejar huerfanas
        container.manage_activities_uc.delete_plan_stage(st1.id, reassign_to_stage_id=st2.id)
        refreshed = container.manage_activities_uc.get_activity(act.id)
        assert refreshed is not None and refreshed.plan is not None
        cur_v = refreshed.plan.versiones[0]
        assert all(e.id != st1.id for e in cur_v.etapas)
        assert all(j.etapa_id is not None for j in cur_v.jornadas)
    finally:
        container.shutdown()


# --- A4-06: RRULE YEARLY, interseccion BYDAY+BYMONTHDAY y UNTIL con hora ---


def test_a4_06_rrule_yearly_full_year_and_bymonth() -> None:
    # 1. FREQ=YEARLY;BYDAY=-1FR -> ultimo viernes del ano (2026-12-25 y 2027-12-31), NO del mes de inicio!
    ev_last_fri = EventoCalendario(
        id=101,
        usuario_id=1,
        tipo_evento=CalendarEventType.PERSONAL,
        titulo="Cierre anual",
        inicio_utc=datetime(2026, 1, 1, 14, 0, tzinfo=UTC),
        fin_utc=datetime(2026, 1, 1, 15, 0, tzinfo=UTC),
        recurrencia_rrule="FREQ=YEARLY;BYDAY=-1FR;COUNT=2",
    )
    occs = expand_calendar_events([ev_last_fri], date(2026, 1, 1), date(2028, 12, 31))
    assert [o.inicio_local.date() for o in occs] == [date(2026, 12, 25), date(2027, 12, 31)]

    # 2. FREQ=YEARLY;BYMONTH=3,9;BYDAY=2MO -> 2do lunes de marzo y septiembre
    ev_sem = EventoCalendario(
        id=102,
        usuario_id=1,
        tipo_evento=CalendarEventType.PERSONAL,
        titulo="Comite semestral",
        inicio_utc=datetime(2026, 1, 1, 14, 0, tzinfo=UTC),
        fin_utc=datetime(2026, 1, 1, 15, 0, tzinfo=UTC),
        recurrencia_rrule="FREQ=YEARLY;BYMONTH=3,9;BYDAY=2MO;COUNT=2",
    )
    occs_sem = expand_calendar_events([ev_sem], date(2026, 1, 1), date(2026, 12, 31))
    assert [o.inicio_local.date() for o in occs_sem] == [date(2026, 3, 9), date(2026, 9, 14)]


def test_a4_06_rrule_byday_and_bymonthday_intersection() -> None:
    # Viernes 13 durante 2026 (interseccion estricta BYDAY=FR + BYMONTHDAY=13)
    ev = EventoCalendario(
        id=103,
        usuario_id=1,
        tipo_evento=CalendarEventType.PERSONAL,
        titulo="Viernes 13",
        inicio_utc=datetime(2026, 1, 1, 15, 0, tzinfo=UTC),
        fin_utc=datetime(2026, 1, 1, 16, 0, tzinfo=UTC),
        recurrencia_rrule="FREQ=MONTHLY;BYDAY=FR;BYMONTHDAY=13",
    )
    occs = expand_calendar_events([ev], date(2026, 1, 1), date(2026, 12, 31))
    assert [o.inicio_local.date() for o in occs] == [
        date(2026, 2, 13),
        date(2026, 3, 13),
        date(2026, 11, 13),
    ]

    # FREQ=WEEKLY;BYMONTHDAY=15 debe rechazarse expresamente (RFC 5545)
    with pytest.raises(DomainValidationError, match="WEEKLY"):
        validate_rrule("FREQ=WEEKLY;BYMONTHDAY=15")


def test_a4_06_rrule_until_preserves_time_component() -> None:
    # Evento diario a las 10:00 America/Bogota (= 15:00Z)
    # Con UNTIL=20261210T140000Z (09:00 Bogota), la instancia del 10 dic (10:00) DEBE excluirse
    ev_excl = EventoCalendario(
        id=104,
        usuario_id=1,
        tipo_evento=CalendarEventType.PERSONAL,
        titulo="Daily 10am",
        inicio_utc=datetime(2026, 12, 8, 15, 0, tzinfo=UTC),
        fin_utc=datetime(2026, 12, 8, 16, 0, tzinfo=UTC),
        recurrencia_rrule="FREQ=DAILY;UNTIL=20261210T140000Z",
    )
    occs_excl = expand_calendar_events([ev_excl], date(2026, 12, 1), date(2026, 12, 20))
    assert [o.inicio_local.date() for o in occs_excl] == [date(2026, 12, 8), date(2026, 12, 9)]

    # Con UNTIL=20261210T150000Z (10:00 Bogota exacto), la instancia del 10 dic SI se incluye
    ev_incl = EventoCalendario(
        id=105,
        usuario_id=1,
        tipo_evento=CalendarEventType.PERSONAL,
        titulo="Daily 10am exact",
        inicio_utc=datetime(2026, 12, 8, 15, 0, tzinfo=UTC),
        fin_utc=datetime(2026, 12, 8, 16, 0, tzinfo=UTC),
        recurrencia_rrule="FREQ=DAILY;UNTIL=20261210T150000Z",
    )
    occs_incl = expand_calendar_events([ev_incl], date(2026, 12, 1), date(2026, 12, 20))
    assert [o.inicio_local.date() for o in occs_incl] == [
        date(2026, 12, 8),
        date(2026, 12, 9),
        date(2026, 12, 10),
    ]


# --- A4-07: Identificadores ICS extensos (>255 chars) sin colisiones ---


def test_a4_07_long_ics_uids_never_collide_across_series_or_recurrence_exceptions(
    tmp_path: Path,
) -> None:
    shared_prefix = "x" * 260
    uid_a = f"{shared_prefix}-series-A@calendar.example.edu"
    uid_b = f"{shared_prefix}-series-B@calendar.example.edu"

    ics_file = tmp_path / "long_uids.ics"
    ics_file.write_text(
        "\r\n".join(
            [
                "BEGIN:VCALENDAR",
                "VERSION:2.0",
                "PRODID:-//NEXORA A4-07//ES",
                "BEGIN:VEVENT",
                f"UID:{uid_a}",
                "SUMMARY:Serie Larga A",
                "DTSTART;TZID=America/Bogota:20261207T080000",
                "DTEND;TZID=America/Bogota:20261207T090000",
                "RRULE:FREQ=WEEKLY;COUNT=3",
                "END:VEVENT",
                "BEGIN:VEVENT",
                f"UID:{uid_a}",
                "RECURRENCE-ID;TZID=America/Bogota:20261214T080000",
                "SUMMARY:Serie Larga A (Exc 1)",
                "DTSTART;TZID=America/Bogota:20261215T080000",
                "DTEND;TZID=America/Bogota:20261215T090000",
                "END:VEVENT",
                "BEGIN:VEVENT",
                f"UID:{uid_a}",
                "RECURRENCE-ID;TZID=America/Bogota:20261221T080000",
                "SUMMARY:Serie Larga A (Exc 2)",
                "DTSTART;TZID=America/Bogota:20261222T080000",
                "DTEND;TZID=America/Bogota:20261222T090000",
                "END:VEVENT",
                "BEGIN:VEVENT",
                f"UID:{uid_b}",
                "SUMMARY:Serie Larga B",
                "DTSTART;TZID=America/Bogota:20261207T100000",
                "DTEND;TZID=America/Bogota:20261207T110000",
                "END:VEVENT",
                "END:VCALENDAR",
                "",
            ]
        ),
        encoding="utf-8",
        newline="",
    )

    parser = ICalendarOfflineParser()
    events = parser.parse_ics_file(ics_file)
    assert len(events) == 4
    ext_uids = [e.external_uid for e in events]
    assert all(u is not None and len(u) <= 255 for u in ext_uids)
    assert len(set(ext_uids)) == 4  # 0 colisiones

    master_a = next(e for e in events if e.titulo == "Serie Larga A")
    excs_a = [e for e in events if e.titulo.startswith("Serie Larga A (Exc")]
    assert len(excs_a) == 2
    assert all(e.parent_external_uid == master_a.external_uid for e in excs_a)
    assert excs_a[0].external_uid != excs_a[1].external_uid
    assert excs_a[0].external_uid is not None and excs_a[0].external_uid.endswith("#2026-12-14")
    assert excs_a[1].external_uid is not None and excs_a[1].external_uid.endswith("#2026-12-21")

    # Importar en SQLite y re-importar sin colisiones ni errores de UNIQUE constraint
    container = build_app_container(
        config_dir_override=tmp_path / "cfg",
        data_dir_override=tmp_path / "data",
    )
    try:
        r1 = container.import_ics_uc.execute(ImportIcsCommand(ics_path=ics_file))
        assert r1.created_count == 4
        r2 = container.import_ics_uc.execute(ImportIcsCommand(ics_path=ics_file))
        assert r2.created_count == 0
        assert r2.updated_count == 4
    finally:
        container.shutdown()


# --- A4-08 y A4-09: Verificacion SHA-256 adjuntos vs SQLite + Rollback total coordinado ---


def test_a4_08_backup_rejects_corrupted_managed_attachment_without_mutating_sqlite(
    tmp_path: Path,
) -> None:
    container = build_app_container(
        config_dir_override=tmp_path / "cfg",
        data_dir_override=tmp_path / "data",
    )
    try:
        src = tmp_path / "enunciado_original.txt"
        src.write_text("Contenido original integro.", encoding="utf-8")
        act = container.manage_activities_uc.create_activity(
            CreateActivityCommand(
                nombre="Actividad Hash Check A4-08",
                objetivos="Verificar hash contra SQLite",
                categoria=TaskCategory.TALLER,
                prioridad=TaskPriority.HIGH,
                fecha_entrega=date(2026, 12, 20),
                tiempo_estimado_min=60,
                adjunto_inicial_path=src,
                adjunto_inicial_modo=AttachmentStorageMode.COPIA_GESTIONADA,
            )
        )
        assert act.adjuntos
        att = act.adjuntos[0]
        original_db_sha = att.sha256
        physical_file = container.manage_activities_uc.resolve_attachment_path(att)

        # Alterar el archivo fisico en disco sin tocar SQLite
        physical_file.write_text("Contenido CORROMPIDO en disco!", encoding="utf-8")

        target_zip = container.paths.backups_dir / "should_fail.zip"
        with pytest.raises(PersistenceError, match="enunciado_original.txt"):
            create_integral_backup_zip(
                db_path=container.paths.db_file,
                attachments_dir=container.paths.attachments_dir,
                target_zip=target_zip,
                config_path=container.paths.config_file,
            )
        assert not target_zip.exists()

        # Confirmar que el hash en SQLite NO fue alterado para hacer pasar la verificacion
        conn = sqlite3.connect(str(container.paths.db_file))
        try:
            row = conn.execute(
                "SELECT sha256 FROM adjuntos_actividad WHERE id = ?",
                (att.id,),
            ).fetchone()
            assert row is not None and str(row[0]) == original_db_sha
        finally:
            conn.close()
    finally:
        container.shutdown()


def test_a4_09_restore_rolls_back_db_attachments_and_config_on_failure(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # 1. Crear respaldo valido del estado A
    c_a = build_app_container(
        config_dir_override=tmp_path / "a_cfg",
        data_dir_override=tmp_path / "a_data",
    )
    try:
        src_a = tmp_path / "doc_a.txt"
        src_a.write_text("Archivo estado A", encoding="utf-8")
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

    # 2. Crear estado B actual distinto
    c_b = build_app_container(
        config_dir_override=tmp_path / "b_cfg",
        data_dir_override=tmp_path / "b_data",
    )
    try:
        src_b = tmp_path / "doc_b.txt"
        src_b.write_text("Archivo estado B", encoding="utf-8")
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
        b_db = c_b.paths.db_file
        b_att = c_b.paths.attachments_dir
        b_cfg = c_b.paths.config_file
    finally:
        c_b.shutdown()

    # 3. Simular fallo justo al copiar los adjuntos (despues de reemplazar la BD)
    def _boom_copytree(src: object, dst: object, *args: object, **kwargs: object) -> None:
        raise OSError("Fallo simulado de E/S durante copia de adjuntos")

    monkeypatch.setattr(shutil, "copytree", _boom_copytree)
    with pytest.raises(OSError, match="Fallo simulado"):
        restore_integral_backup_zip(
            zip_path=backup_a,
            target_db_path=b_db,
            target_attachments_dir=b_att,
            target_config_path=b_cfg,
        )

    # 4. Verificar rollback TOTAL: tanto la BD como los adjuntos deben seguir siendo Estado B!
    conn = sqlite3.connect(str(b_db))
    try:
        names = [r[0] for r in conn.execute("SELECT nombre FROM actividades").fetchall()]
        assert names == ["Actividad Estado B"]
    finally:
        conn.close()
    att_files = list(b_att.rglob("*.txt"))
    assert len(att_files) == 1
    assert att_files[0].read_text(encoding="utf-8") == "Archivo estado B"


def test_a4_09_settings_vm_restores_backup_zip_end_to_end(
    qapp: object, tmp_path: Path
) -> None:
    container = build_app_container(
        config_dir_override=tmp_path / "cfg",
        data_dir_override=tmp_path / "data",
    )
    try:
        src = tmp_path / "nota_respaldo.txt"
        src.write_text("Texto respaldado v1", encoding="utf-8")
        container.manage_activities_uc.create_activity(
            CreateActivityCommand(
                nombre="Actividad Pre-Respaldo",
                objetivos="Obj",
                categoria=TaskCategory.TALLER,
                prioridad=TaskPriority.NORMAL,
                fecha_entrega=date(2026, 12, 20),
                tiempo_estimado_min=60,
                adjunto_inicial_path=src,
                adjunto_inicial_modo=AttachmentStorageMode.COPIA_GESTIONADA,
            )
        )
        zip_path = container.paths.backups_dir / "manual_ui_restore.zip"
        create_integral_backup_zip(
            db_path=container.paths.db_file,
            attachments_dir=container.paths.attachments_dir,
            target_zip=zip_path,
            config_path=container.paths.config_file,
        )

        # Modificar el estado vivo (agregar una segunda actividad)
        container.manage_activities_uc.create_activity(
            CreateActivityCommand(
                nombre="Actividad Temporal Que Desaparecera",
                objetivos="Temp",
                categoria=TaskCategory.CONSULTA,
                prioridad=TaskPriority.LOW,
                fecha_entrega=date(2026, 12, 25),
                tiempo_estimado_min=30,
            )
        )
        assert len(container.manage_activities_uc.list_activities()) == 2

        # Restaurar desde el slot visual de SettingsViewModel
        container.settings_vm.restoreBackupFromZip(zip_path.as_uri())

        restored_acts = container.manage_activities_uc.list_activities()
        assert [a.nombre for a in restored_acts] == ["Actividad Pre-Respaldo"]
        assert timedelta(seconds=1) > timedelta(0)
    finally:
        container.shutdown()
