"""Prueba de aceptacion E2E integral del MVP v1.0 (A3-12) + verificacion de hallazgos A3-01..A3-13."""

from __future__ import annotations

import os
import shutil
import socket
import sqlite3
from datetime import UTC, date, datetime
from pathlib import Path

os.environ.setdefault("QT_QUICK_CONTROLS_STYLE", "Basic")

import pdfplumber
import pytest

from nexora.application.dto.calendar_dto import ImportIcsCommand
from nexora.application.dto.planner_dto import ImportOfferCommand, RunHistoricalMatchCommand
from nexora.application.dto.schedule_dto import (
    GenerateSchedulesCommand,
    SaveAlternativeAsScheduleCommand,
)
from nexora.application.dto.tasks_dto import (
    AddAttachmentCommand,
    CreateActivityCommand,
    ExportPlanPdfCommand,
    GeneratePlanCommand,
    ReorganizePlanCommand,
    UpdateJourneyProgressCommand,
)
from nexora.bootstrap import build_app_container
from nexora.domain.entities.calendar import CapacidadDiaria, EventoCalendario
from nexora.domain.entities.schedule import SchedulePreferences
from nexora.domain.enums.domain_enums import (
    AttachmentStorageMode,
    CalendarEventType,
    GroupCategory,
    JourneyStatus,
    ScheduleStatus,
    TaskCategory,
    TaskPriority,
    TaskStatus,
    WorkSessionStatus,
)
from nexora.domain.exceptions.errors import DomainValidationError, PersistenceError
from nexora.domain.rules.overlap_rules import validate_schedule_groups
from nexora.domain.services.rrule_expander import expand_calendar_events
from nexora.infrastructure.persistence.database.backup_archive import (
    create_integral_backup_zip,
    restore_integral_backup_zip,
)
from nexora.infrastructure.persistence.repositories.schedule_repo import ScheduleRepository
from nexora.presentation.viewmodels.calendar_vm import build_daily_load_settings_snapshot
from nexora.presentation.viewmodels.tasks_vm import build_margin_policy_table

FIXTURES_DIR = Path(__file__).resolve().parents[1] / "fixtures" / "pdfs"


def test_mvp_v1_end_to_end_offline_acceptance_audit3(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Recorre los 12 pasos completos del MVP v1.0 con red bloqueada y valida A3-01..A4-10."""
    # A4-10 (7): Bloquear explicitamente cualquier conexion de red externa durante todo el recorrido
    network_attempts: list[object] = []

    def _deny_network(*args: object, **kwargs: object) -> None:
        network_attempts.append((args, kwargs))
        raise RuntimeError("Conexión externa prohibida durante ejecución offline del MVP v1.0")

    monkeypatch.setattr(socket.socket, "connect", _deny_network)
    monkeypatch.setattr(socket.socket, "connect_ex", _deny_network)
    monkeypatch.setattr(socket, "create_connection", _deny_network)

    pdf_hist = FIXTURES_DIR / "Consultar-Horario_2026-2.pdf"
    pdf_target = FIXTURES_DIR / "Consultar-Horario_2027-1.pdf"
    assert pdf_hist.exists() and pdf_target.exists()

    container = build_app_container(
        config_dir_override=tmp_path / "cfg",
        data_dir_override=tmp_path / "data",
    )
    try:
        # 1. Importar PDF academicos reales de Academusoft (historico + objetivo)
        imp_hist = container.import_offer_uc.execute(
            ImportOfferCommand(pdf_path=pdf_hist, es_objetivo=False, es_historico=True)
        )
        imp_target = container.import_offer_uc.execute(
            ImportOfferCommand(pdf_path=pdf_target, es_objetivo=True, es_historico=False)
        )
        assert imp_hist.asignaturas_procesadas > 0
        assert imp_target.asignaturas_procesadas > 0

        # 2. Comparar oferta objetivo contra historial
        match_res = container.historical_match_uc.execute(
            RunHistoricalMatchCommand(target_periodo_id=imp_target.periodo_id)
        )
        assert match_res.total_matches > 0

        # 3. Generar horario optimo sin cruces (HiGHS MILP) y guardarlo como MATRICULADO
        with container.create_uow() as uow:
            groups = ScheduleRepository(uow.session).load_candidate_groups(imp_target.periodo_id)
        acad_codes = sorted(
            {
                g.asignatura_codigo
                for g in groups
                if g.categoria_grupo not in (GroupCategory.REGIONAL, GroupCategory.ADMINISTRATIVO)
                and g.asignatura_codigo not in {"UPC08", "UPC09"}
            }
        )[:3]
        gen_sched = container.generate_schedules_uc.execute(
            GenerateSchedulesCommand(
                preferences=SchedulePreferences(
                    periodo_id=imp_target.periodo_id,
                    asignaturas_codigos=acad_codes,
                    max_alternatives=3,
                    time_limit_seconds=5.0,
                )
            )
        )
        assert gen_sched.alternativas and not gen_sched.alternativas[0].es_parcial
        best_alt = gen_sched.alternativas[0]
        assert validate_schedule_groups(best_alt.grupos) == []

        saved_sched = container.save_schedule_uc.execute(
            SaveAlternativeAsScheduleCommand(
                periodo_id=imp_target.periodo_id,
                nombre="Horario E2E Matriculado",
                alternative=best_alt,
                preferences_snapshot={"e2e": True},
                tipo_estado=ScheduleStatus.MATRICULADO,
            )
        )
        assert saved_sched.horario.tipo_estado == ScheduleStatus.MATRICULADO

        # 4. Crear actividad en Tasks vinculada a asignatura matriculada + adjunto gestionado + enlace externo
        enrolled_subjects = container.manage_activities_uc.list_subjects()
        assert len(enrolled_subjects) == len(acad_codes)
        subject_id = int(enrolled_subjects[0]["id"])

        managed_file = tmp_path / "enunciado_e2e.txt"
        managed_file.write_text("Enunciado oficial del proyecto E2E.", encoding="utf-8")
        external_file = tmp_path / "guia_externa_e2e.md"
        external_file.write_text("# Referencia externa", encoding="utf-8")

        act = container.manage_activities_uc.create_activity(
            CreateActivityCommand(
                nombre="Taller Integral MVP",
                objetivos="Desarrollar 20 ejercicios de probabilidad, normal, Poisson y Bayes",
                asignatura_id=subject_id,
                categoria=TaskCategory.TALLER,
                prioridad=TaskPriority.HIGH,
                fecha_entrega=date(2026, 12, 18),
                tiempo_estimado_min=240,
                adjunto_inicial_path=managed_file,
                adjunto_inicial_modo=AttachmentStorageMode.COPIA_GESTIONADA,
            )
        )
        assert act.id is not None
        container.manage_activities_uc.add_attachment(
            AddAttachmentCommand(
                actividad_id=act.id,
                source_path=external_file,
                modo=AttachmentStorageMode.ENLACE_EXTERNO,
            )
        )

        dl = build_daily_load_settings_snapshot(container.config)
        margins = build_margin_policy_table(container.config)

        # --- CASO ESPECIFICO A: Esfuerzo completamente programado + asociacion de etapas (A3-05) ---
        gen_v1 = container.generate_plan_uc.execute(
            GeneratePlanCommand(
                actividad_id=act.id,
                daily_load=dl,
                margin_table=margins,
                reference_today=date(2026, 12, 8),
            )
        )
        v1 = gen_v1.version
        assert v1.numero_version == 1
        assert gen_v1.esfuerzo_estimado_min == 240
        assert gen_v1.esfuerzo_programado_min == 240
        assert gen_v1.esfuerzo_sin_horario_min == 0
        # Todas las etapas deben tener al menos 1 jornada asociada (0 etapas huerfanas — A3-05)
        used_stage_ids = {j.etapa_id for j in v1.jornadas if j.etapa_id is not None}
        assert {e.id for e in v1.etapas}.issubset(used_stage_ids)

        # --- A3-10: Edicion estructural de etapas e instrucciones sobre version vigente ---
        new_st_id = container.manage_activities_uc.add_plan_stage(
            act.id, "Etapa de Validación Extra", descripcion="Pruebas finales"
        )
        container.manage_activities_uc.update_plan_stage(new_st_id, "Etapa de Validación Refinada")
        first_j_id = int(v1.jornadas[0].id or -1)
        new_ins_id = container.manage_activities_uc.add_plan_instruction(
            first_j_id, "Verificar unidades de probabilidad"
        )
        container.manage_activities_uc.update_plan_instruction(
            new_ins_id, "Verificar unidades y casos límite"
        )
        container.manage_activities_uc.delete_plan_instruction(new_ins_id)
        container.manage_activities_uc.delete_plan_stage(new_st_id)

        # --- A3-04: Contabilidad unificada del tiempo real (completar jornada NO inventa tiempo) ---
        v1_fresh = container.manage_activities_uc.get_activity(act.id)
        assert v1_fresh is not None and v1_fresh.plan is not None
        cur_v1 = next(v for v in v1_fresh.plan.versiones if v.id == v1_fresh.plan.version_vigente_id)
        j1 = cur_v1.jornadas[0]
        j2 = cur_v1.jornadas[1]
        assert j1.id is not None and j2.id is not None

        # Registrar 45 min reales en J1 y luego completarla manualmente sin delta adicional
        container.manage_activities_uc.log_time(act.id, 45, jornada_id=j1.id)
        container.manage_activities_uc.update_journey_progress(
            UpdateJourneyProgressCommand(
                jornada_id=j1.id,
                estado=JourneyStatus.COMPLETADA,
                tiempo_real_delta_min=0,
            )
        )
        after_j1 = container.manage_activities_uc.get_activity(act.id)
        assert after_j1 is not None and after_j1.plan is not None
        v1_after_j1 = next(v for v in after_j1.plan.versiones if v.id == v1.id)
        j1_after = next(j for j in v1_after_j1.jornadas if j.id == j1.id)
        # El tiempo real en actividad, jornada y registros debe ser exactamente 45 (sin inventar tiempo ni mutar sesiones futuras — A3-04/A5-04)
        assert after_j1.tiempo_registrado_min == 45
        assert j1_after.tiempo_real_min == 45
        assert j1_after.tiempo_contabilizado_min == 45

        # Snapshot completo de v1 antes de reorganizar (incluyendo sesiones y evento_calendario_id — A4-01)
        v1_snapshot_j2_real = next(j for j in v1_after_j1.jornadas if j.id == j2.id).tiempo_real_min
        v1_snapshot_j2_ins = [
            i.completada for i in next(j for j in v1_after_j1.jornadas if j.id == j2.id).instrucciones
        ]
        v1_snapshot_sessions = [
            (s.id, s.evento_calendario_id, s.estado, s.tiempo_real_min)
            for j in v1_after_j1.jornadas
            for s in j.sesiones
        ]
        v1_pending_cal_ids = {
            int(s.evento_calendario_id)
            for j in v1_after_j1.jornadas
            if j.estado != JourneyStatus.COMPLETADA
            for s in j.sesiones
            if s.evento_calendario_id is not None
        }
        assert v1_pending_cal_ids

        # --- 8 y 9. Reorganizar plan con tiempo adicional asociado a J2 + instruccion completada (A3-03) ---
        j2_first_ins_id = int(j2.instrucciones[0].id or -1)
        reorg_v2 = container.reorganize_plan_uc.execute(
            ReorganizePlanCommand(
                actividad_id=act.id,
                motivo_cambio="Avance adelantado en J2",
                daily_load=dl,
                margin_table=margins,
                completed_instruction_ids=(j2_first_ins_id,),
                extra_logged_minutes=30,
                extra_logged_jornada_id=j2.id,
                reference_today=date(2026, 12, 8),
            )
        )
        v2 = reorg_v2.version
        assert v2.numero_version == 2
        assert reorg_v2.actividad.tiempo_registrado_min == 75  # 45 + 30
        # Verificar que J1 completada se preservo intacta y los 30 min se acreditaron y descontaron de J2
        j1_v2 = v2.jornadas[0]
        j2_v2 = v2.jornadas[1]
        assert j1_v2.estado == JourneyStatus.COMPLETADA
        assert j1_v2.tiempo_real_min == 45
        assert j2_v2.tiempo_real_min == 30
        assert j2_v2.instrucciones[0].completada is True
        # El esfuerzo programado pendiente NO debe incluir los 30 min ya invertidos en J2
        original_pending_total = sum(j.duracion_estimada_min for j in cur_v1.jornadas[1:])
        expected_remaining_pending = original_pending_total - 30
        v2_pending_scheduled = sum(
            j.esfuerzo_programado_min
            for j in v2.jornadas
            if j.estado != JourneyStatus.COMPLETADA
        )
        assert v2_pending_scheduled == expected_remaining_pending
        assert reorg_v2.esfuerzo_estimado_min == 240
        assert reorg_v2.esfuerzo_ejecutado_min == 75
        assert reorg_v2.esfuerzo_pendiente_min == expected_remaining_pending
        assert reorg_v2.esfuerzo_sin_horario_min == 0

        # A4-02 / A5-04 / A4-10 (2): Coherencia total de tiempo entre actividad, jornadas y registros independientes en v2
        assert sum(j.tiempo_real_min for j in v2.jornadas) == reorg_v2.actividad.tiempo_registrado_min
        for j_check in v2.jornadas:
            assert j_check.tiempo_contabilizado_min == j_check.tiempo_real_min
        assert any(r.origen == "reorganizacion" and r.minutos == 30 for r in j2_v2.registros_tiempo)
        assert all(not s.es_registro_fuera_calendario for j in v2.jornadas for s in j.sesiones)

        # --- A3-02 / A4-01 / A4-10 (1): Inmutabilidad completa de v1 (incluyendo sesiones y eventos) ---
        act_post_v2 = container.manage_activities_uc.get_activity(act.id)
        assert act_post_v2 is not None and act_post_v2.plan is not None
        v1_hist = next(v for v in act_post_v2.plan.versiones if v.id == v1.id)
        j2_hist = next(j for j in v1_hist.jornadas if j.id == j2.id)
        assert j2_hist.tiempo_real_min == v1_snapshot_j2_real
        assert [i.completada for i in j2_hist.instrucciones] == v1_snapshot_j2_ins
        assert [
            (s.id, s.evento_calendario_id, s.estado, s.tiempo_real_min)
            for j in v1_hist.jornadas
            for s in j.sesiones
        ] == v1_snapshot_sessions
        with container.create_uow() as uow:
            # Las referencias evento_calendario_id de v1 siguen existiendo en BD (sin ON DELETE SET NULL)
            for old_cid in v1_pending_cal_ids:
                assert uow.calendar_repo.get_event(old_cid) is not None
            # Pero los eventos reemplazados de v1 NO ocupan el calendario vivo ni la disponibilidad
            live_cal_ids = {ev.id for ev in uow.calendar_repo.list_events()}
            assert v1_pending_cal_ids.isdisjoint(live_cal_ids)
            # mark_session_status sobre sesion historica debe rechazarse
            hist_ses_id = int(v1_snapshot_sessions[0][0] or -1)
            with pytest.raises(DomainValidationError, match="histórica"):
                uow.tasks_repo.mark_session_status(hist_ses_id, WorkSessionStatus.CANCELADA)

        # A4-04 / A4-10 (3): Verificar etapas validas tras compactacion de v1->v2 con completada + pendientes
        v2_stage_ids = {e.id for e in v2.etapas}
        assert len(v2_stage_ids) == 2  # E1 (completada) + E2+E3 (compactada)
        assert j1_v2.etapa_id != j2_v2.etapa_id
        assert all(j.etapa_id in v2_stage_ids for j in v2.jornadas)

        with pytest.raises(DomainValidationError, match="histórica"):
            container.manage_activities_uc.toggle_instruction(j2_first_ins_id, False)
        with pytest.raises(DomainValidationError, match="histórica"):
            container.manage_activities_uc.update_journey_progress(
                UpdateJourneyProgressCommand(jornada_id=j2.id, estado=JourneyStatus.COMPLETADA)
            )
        with pytest.raises(DomainValidationError, match="histórica"):
            container.manage_activities_uc.log_time(act.id, 15, jornada_id=j2.id)
        with pytest.raises(DomainValidationError, match="histórica"):
            container.manage_activities_uc.add_plan_instruction(j2.id, "Intento ilegal en v1")

        # --- 10. Exportar PDFs (v2 vigente y v1 historica) sin duplicar "Jornada N · Jornada N" ---
        pdf_v2 = container.export_plan_pdf_uc.execute(
            ExportPlanPdfCommand(actividad_id=act.id, version_id=v2.id, output_dir=tmp_path)
        )
        pdf_v1 = container.export_plan_pdf_uc.execute(
            ExportPlanPdfCommand(actividad_id=act.id, version_id=v1.id, output_dir=tmp_path)
        )
        with pdfplumber.open(pdf_v2) as p2:
            txt_v2 = "\n".join(pg.extract_text() or "" for pg in p2.pages)
        with pdfplumber.open(pdf_v1) as p1:
            txt_v1 = "\n".join(pg.extract_text() or "" for pg in p1.pages)
        assert "VERSIÓN VIGENTE · v2" in txt_v2
        assert "VERSIÓN HISTÓRICA · v1" in txt_v1
        assert "Jornada 1 · Jornada 1" not in txt_v2

        # --- CASO ESPECIFICO B (A3-01): Esfuerzo parcialmente programado preservado y reprogramable ---
        # Configuramos miercoles 2026-12-09 con tope estricto de 2.0 h (120 min) y entrega ese mismo dia
        with container.create_uow() as uow:
            uow.calendar_repo.upsert_daily_capacity(
                CapacidadDiaria(
                    id=None,
                    usuario_id=1,
                    fecha_especifica=date(2026, 12, 9),
                    max_horas=2.0,
                    max_sesiones=2,
                    duracion_min_min=30,
                    duracion_max_min=120,
                    descanso_min=15,
                    max_consecutivas=2,
                    es_dia_descanso=False,
                    reserva_libre_min=60,
                )
            )
            uow.commit()

        act_partial = container.manage_activities_uc.create_activity(
            CreateActivityCommand(
                nombre="Proyecto Parcial 240m",
                objetivos="240 min en día con solo 120 min disponibles",
                categoria=TaskCategory.TALLER,
                prioridad=TaskPriority.HIGH,
                fecha_entrega=date(2026, 12, 9),
                tiempo_estimado_min=240,
            )
        )
        assert act_partial.id is not None
        res_partial = container.generate_plan_uc.execute(
            GeneratePlanCommand(
                actividad_id=act_partial.id,
                daily_load=dl,
                margin_table=margins,
                reference_today=date(2026, 12, 9),
            )
        )
        # Debio programar 120 min y CONSERVAR los 120 min restantes en el plan (total = 240, sin perdida!)
        assert res_partial.esfuerzo_estimado_min == 240
        assert res_partial.esfuerzo_programado_min == 120
        assert res_partial.esfuerzo_sin_horario_min == 120
        assert res_partial.warnings  # Mantiene advertencias del LoadBalancer

        # Al ampliar disponibilidad (ej. 5.0 h), reorganizar programa el esfuerzo antes pendiente
        with container.create_uow() as uow:
            uow.calendar_repo.upsert_daily_capacity(
                CapacidadDiaria(
                    id=None,
                    usuario_id=1,
                    fecha_especifica=date(2026, 12, 9),
                    max_horas=5.0,
                    max_sesiones=4,
                    duracion_min_min=30,
                    duracion_max_min=120,
                    descanso_min=15,
                    max_consecutivas=2,
                    es_dia_descanso=False,
                    reserva_libre_min=60,
                )
            )
            uow.commit()
        res_reorg_partial = container.reorganize_plan_uc.execute(
            ReorganizePlanCommand(
                actividad_id=act_partial.id,
                motivo_cambio="Ampliación de tope diario",
                daily_load=dl,
                margin_table=margins,
                reference_today=date(2026, 12, 9),
            )
        )
        assert res_reorg_partial.esfuerzo_estimado_min == 240
        assert res_reorg_partial.esfuerzo_programado_min == 240
        assert res_reorg_partial.esfuerzo_sin_horario_min == 0

        # --- CASO ESPECIFICO C: Ausencia total de disponibilidad (dia de descanso) ---
        act_nodisp = container.manage_activities_uc.create_activity(
            CreateActivityCommand(
                nombre="Actividad Domingo Descanso",
                objetivos="Sin huecos disponibles en domingo",
                categoria=TaskCategory.CONSULTA,
                prioridad=TaskPriority.NORMAL,
                fecha_entrega=date(2026, 12, 13),  # Domingo = dia de descanso
                tiempo_estimado_min=90,
            )
        )
        assert act_nodisp.id is not None
        res_nodisp = container.generate_plan_uc.execute(
            GeneratePlanCommand(
                actividad_id=act_nodisp.id,
                daily_load=dl,
                margin_table=margins,
                reference_today=date(2026, 12, 13),
            )
        )
        assert res_nodisp.esfuerzo_estimado_min == 90
        assert res_nodisp.esfuerzo_programado_min == 0
        assert res_nodisp.esfuerzo_sin_horario_min == 90

        # --- A3-09: Actividad vencida NO cierra automaticamente a FINALIZADO ---
        container.manage_activities_uc.sync_plan_lifecycles(reference_today=date(2026, 12, 30))
        expired_act = container.manage_activities_uc.get_activity(act_partial.id)
        assert expired_act is not None
        assert expired_act.estado != TaskStatus.COMPLETED

        # --- ICS en flujo E2E ---
        ics_path = tmp_path / "e2e_commit.ics"
        ics_path.write_text(
            "\r\n".join(
                [
                    "BEGIN:VCALENDAR",
                    "VERSION:2.0",
                    "BEGIN:VEVENT",
                    "UID:e2e-monthly@nexora.local",
                    "SUMMARY:Control Mensual",
                    "DTSTART;TZID=America/Bogota:20260131T080000",
                    "DTEND;TZID=America/Bogota:20260131T090000",
                    "RRULE:FREQ=MONTHLY;COUNT=2",
                    "END:VEVENT",
                    "END:VCALENDAR",
                    "",
                ]
            ),
            encoding="utf-8",
            newline="",
        )
        ics_res = container.import_ics_uc.execute(ImportIcsCommand(ics_path=ics_path))
        assert ics_res.created_count == 1

        # --- A4-06 / A4-10 (4): Recurrencias YEARLY, BYDAY+BYMONTHDAY y UNTIL con hora ---
        ev_yearly = EventoCalendario(
            id=901,
            usuario_id=1,
            tipo_evento=CalendarEventType.PERSONAL,
            titulo="Anual BYMONTH+BYDAY",
            inicio_utc=datetime(2026, 1, 1, 15, 0, tzinfo=UTC),
            fin_utc=datetime(2026, 1, 1, 16, 0, tzinfo=UTC),
            recurrencia_rrule="FREQ=YEARLY;BYMONTH=3,9;BYDAY=2MO;COUNT=2",
        )
        ev_fri13 = EventoCalendario(
            id=902,
            usuario_id=1,
            tipo_evento=CalendarEventType.PERSONAL,
            titulo="Interseccion Viernes 13",
            inicio_utc=datetime(2026, 1, 1, 15, 0, tzinfo=UTC),
            fin_utc=datetime(2026, 1, 1, 16, 0, tzinfo=UTC),
            recurrencia_rrule="FREQ=MONTHLY;BYDAY=FR;BYMONTHDAY=13",
        )
        ev_until_time = EventoCalendario(
            id=903,
            usuario_id=1,
            tipo_evento=CalendarEventType.PERSONAL,
            titulo="UNTIL con hora",
            inicio_utc=datetime(2026, 12, 8, 15, 0, tzinfo=UTC),  # 10:00 Bogota
            fin_utc=datetime(2026, 12, 8, 16, 0, tzinfo=UTC),
            recurrencia_rrule="FREQ=DAILY;UNTIL=20261210T140000Z",  # 09:00 Bogota -> excluye dic 10
        )
        assert [o.inicio_local.date() for o in expand_calendar_events([ev_yearly], date(2026, 1, 1), date(2026, 12, 31))] == [
            date(2026, 3, 9),
            date(2026, 9, 14),
        ]
        assert [o.inicio_local.date() for o in expand_calendar_events([ev_fri13], date(2026, 1, 1), date(2026, 12, 31))] == [
            date(2026, 2, 13),
            date(2026, 3, 13),
            date(2026, 11, 13),
        ]
        assert [o.inicio_local.date() for o in expand_calendar_events([ev_until_time], date(2026, 12, 1), date(2026, 12, 20))] == [
            date(2026, 12, 8),
            date(2026, 12, 9),
        ]

        # --- 11. Respaldo integral ZIP, deteccion de corrupcion (A4-08) y rollback completo (A4-09) ---
        backup_zip = container.paths.backups_dir / "e2e_integral_backup.zip"
        b_res = create_integral_backup_zip(
            db_path=container.paths.db_file,
            attachments_dir=container.paths.attachments_dir,
            target_zip=backup_zip,
            config_path=container.paths.config_file,
        )
        assert b_res.managed_attachments_count == 1
        assert b_res.external_links_not_copied_count == 1

        restored_dir = tmp_path / "e2e_restored"
        restore_integral_backup_zip(
            zip_path=backup_zip,
            target_db_path=restored_dir / "nexora.db",
            target_attachments_dir=restored_dir / "attachments",
            target_config_path=restored_dir / "nexora_config.json",
        )
        restored_att_files = list((restored_dir / "attachments").rglob("*.txt"))
        assert len(restored_att_files) == 1
        assert restored_att_files[0].read_text(encoding="utf-8") == "Enunciado oficial del proyecto E2E."

        # A4-10 (5): Detectar corrupcion fisica de adjunto cuyo hash no coincide con SQLite
        tampered_att = restored_att_files[0]
        tampered_att.write_text("CORRUPTO!", encoding="utf-8")
        with pytest.raises(PersistenceError, match="enunciado_e2e.txt"):
            create_integral_backup_zip(
                db_path=restored_dir / "nexora.db",
                attachments_dir=restored_dir / "attachments",
                target_zip=tmp_path / "corrupt_should_fail.zip",
            )
        # Restaurar contenido valido en `restored_dir` y simular fallo durante restauracion sobre estado distinto
        tampered_att.write_text("Estado previo restaurado", encoding="utf-8")
        conn_prev = sqlite3.connect(str(restored_dir / "nexora.db"))
        try:
            conn_prev.execute("UPDATE actividades SET nombre = 'MARCADOR_ROLLBACK_E2E' WHERE id = ?", (act.id,))
            conn_prev.commit()
        finally:
            conn_prev.close()

        # A4-10 (6) / A5-07: Rollback completo (BD + adjuntos + config) cuando falla copia de adjuntos en Paso 3b (tras reemplazar BD)
        orig_copytree = shutil.copytree
        target_att_resolved = (restored_dir / "attachments").resolve()

        def _fail_copytree(src: object, dst: object, *args: object, **kwargs: object) -> object:
            if Path(str(dst)).resolve() == target_att_resolved:
                raise OSError("Fallo inyectado en restauracion E2E")
            return orig_copytree(src, dst, *args, **kwargs)  # type: ignore[arg-type]

        monkeypatch.setattr(shutil, "copytree", _fail_copytree)
        try:
            with pytest.raises(OSError, match="Fallo inyectado"):
                restore_integral_backup_zip(
                    zip_path=backup_zip,
                    target_db_path=restored_dir / "nexora.db",
                    target_attachments_dir=restored_dir / "attachments",
                    target_config_path=restored_dir / "nexora_config.json",
                )
        finally:
            monkeypatch.setattr(shutil, "copytree", orig_copytree)

        # Confirmar que la BD volvio a tener MARCADOR_ROLLBACK_E2E y el adjunto su texto previo
        conn_check = sqlite3.connect(str(restored_dir / "nexora.db"))
        try:
            row_rb = conn_check.execute("SELECT nombre FROM actividades WHERE id = ?", (act.id,)).fetchone()
            assert row_rb is not None and row_rb[0] == "MARCADOR_ROLLBACK_E2E"
        finally:
            conn_check.close()
        assert tampered_att.read_text(encoding="utf-8") == "Estado previo restaurado"

        # --- Verificar etiqueta vigente en Dashboard (Fase 6 Sync activa) ---
        dash_qml = (
            Path(__file__).resolve().parents[2]
            / "src"
            / "nexora"
            / "presentation"
            / "qml"
            / "pages"
            / "DashboardPage.qml"
        ).read_text(encoding="utf-8")
        assert (
            ("appShell.appVersion" in dash_qml)
            or ("v1.4." in dash_qml)
            or ("MVP en validación" in dash_qml)
            or ("Fase 5 Intelligence" in dash_qml)
            or ("Fase 6 Sync" in dash_qml)
        )
        assert "MVP v1.0 · Fases 0–4 Completas" not in dash_qml

        # A4-10 (7): Cero intentos de conexion de red externa durante todo el flujo MVP
        assert network_attempts == []
    finally:
        container.shutdown()
