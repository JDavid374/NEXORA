"""Pruebas de regresion de la micro-ronda de remediacion de Auditoria 4 (AUD4-F01 a F06, R01, R02)."""

from __future__ import annotations

import json
import re
from datetime import UTC, date, datetime, time
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import httpx
import pytest
from sqlalchemy import update

from nexora.application.dto.calendar_dto import CreateCalendarEventCommand
from nexora.application.dto.schedule_dto import SaveAlternativeAsScheduleCommand
from nexora.application.dto.sync_dto import ExportIcsCommand
from nexora.application.dto.tasks_dto import CreateActivityCommand, GeneratePlanCommand
from nexora.bootstrap import build_app_container
from nexora.domain.entities.intelligence import WhatIfScenarioRequest
from nexora.domain.entities.schedule import ScheduleAlternative, ScheduleSolveOutcome
from nexora.domain.enums.domain_enums import (
    AIMode,
    CalendarEventType,
    CloudAIProvider,
    FeasibilityStatus,
    GroupCategory,
    LocalRamProfile,
    ScheduleStatus,
    SolverTerminationStatus,
    TaskCategory,
    TaskPriority,
    WorkSessionStatus,
)
from nexora.domain.exceptions.errors import (
    DomainValidationError,
    NexoraError,
    SecurityError,
)
from nexora.infrastructure.ai.local_sidecar_manager import LOCAL_MODEL_CATALOG
from nexora.infrastructure.ai.openai_compatible_provider import OpenAICompatibleAIProvider
from nexora.infrastructure.configuration.snapshots import build_daily_load_settings_snapshot
from nexora.infrastructure.persistence.database.orm_models import (
    AsignaturaORM,
    GrupoORM,
    PeriodoAcademicoORM,
    RegistroTiempoTrabajoORM,
    SesionClaseORM,
    SesionTrabajoORM,
    UbicacionORM,
)
from nexora.infrastructure.security.keyring_store import InMemoryCredentialStore
from nexora.infrastructure.sync.ics_feed_fetcher import HttpxIcsFeedFetcher

TZ = ZoneInfo("America/Bogota")


def _make_isolated_container(root: Path) -> Any:
    c = build_app_container(
        config_dir_override=root / "cfg",
        data_dir_override=root / "data",
    )
    c.credential_store = InMemoryCredentialStore()
    c.ai_service._credential_store = c.credential_store  # type: ignore[attr-defined]
    c.ai_service._on_intelligence_saved = None  # type: ignore[attr-defined]
    c.manage_ics_subscriptions_uc._credential_store = c.credential_store  # type: ignore[attr-defined]
    return c


# =============================================================================
# AUD4-F01: Consistencia temporal y exclusion de registros fuera de calendario
# =============================================================================


def test_aud4_f01_productivity_analytics_weekly_consistency_and_off_calendar_exclusion(
    tmp_path: Path,
) -> None:
    """horas_estudio_reales debe respetar la semana evaluada y excluir registros fuera de calendario del conteo de sesiones."""
    c = _make_isolated_container(tmp_path / "f01")
    try:
        settings = build_daily_load_settings_snapshot(c.config)

        # 1) Actividad antigua de un mes anterior (2026-11-20) con 120 min registrados
        old_act = c.manage_activities_uc.create_activity(
            CreateActivityCommand(
                nombre="Taller Mes Anterior",
                categoria=TaskCategory.TALLER,
                prioridad=TaskPriority.NORMAL,
                fecha_entrega=date(2026, 11, 20),
                tiempo_estimado_min=120,
            )
        )
        assert old_act.id is not None
        c.manage_activities_uc.log_time(old_act.id, 120)
        # Ubicar su registro auditable exactamente en noviembre (fuera de la semana 21-27 dic)
        with c.create_uow() as uow:
            uow.session.execute(
                update(RegistroTiempoTrabajoORM)
                .where(RegistroTiempoTrabajoORM.actividad_id == old_act.id)
                .values(registrado_at=datetime(2026, 11, 20, 15, 0, tzinfo=UTC))
            )
            uow.commit()

        # 2) Actividad de la semana actual (Lun 2026-12-21 .. Dom 2026-12-27)
        cur_act = c.manage_activities_uc.create_activity(
            CreateActivityCommand(
                nombre="Taller Semana Actual",
                categoria=TaskCategory.TALLER,
                prioridad=TaskPriority.NORMAL,
                fecha_entrega=date(2026, 12, 24),
                tiempo_estimado_min=60,
            )
        )
        assert cur_act.id is not None
        plan_res = c.generate_plan_uc.execute(
            GeneratePlanCommand(
                actividad_id=cur_act.id,
                daily_load=settings,
                reference_today=date(2026, 12, 21),
            )
        )
        assert plan_res.version.jornadas
        first_jornada_id = plan_res.version.jornadas[0].id
        assert first_jornada_id is not None

        # 3) Registrar +30m global (jornada_id=None) el 2026-12-22 y +30m fuera de calendario el 2026-12-23
        c.manage_activities_uc.log_time(cur_act.id, 30)
        c.manage_activities_uc.log_time(cur_act.id, 30, jornada_id=first_jornada_id)

        # Ajustar timestamps a dias dentro de la semana evaluada + insertar sesion legacy fuera de calendario
        with c.create_uow() as uow:
            uow.session.execute(
                update(RegistroTiempoTrabajoORM)
                .where(
                    RegistroTiempoTrabajoORM.actividad_id == cur_act.id,
                    RegistroTiempoTrabajoORM.jornada_id.is_(None),
                )
                .values(registrado_at=datetime(2026, 12, 22, 16, 0, tzinfo=UTC))
            )
            uow.session.execute(
                update(RegistroTiempoTrabajoORM)
                .where(
                    RegistroTiempoTrabajoORM.actividad_id == cur_act.id,
                    RegistroTiempoTrabajoORM.jornada_id == first_jornada_id,
                )
                .values(registrado_at=datetime(2026, 12, 23, 16, 0, tzinfo=UTC))
            )
            # Registro legacy off-calendar (evento_calendario_id=None, estado=COMPLETADA) el 2026-12-24
            uow.session.add(
                SesionTrabajoORM(
                    jornada_id=first_jornada_id,
                    evento_calendario_id=None,
                    inicio_utc=datetime(2026, 12, 24, 15, 0, tzinfo=UTC),
                    fin_utc=datetime(2026, 12, 24, 15, 30, tzinfo=UTC),
                    duracion_min=30,
                    estado=WorkSessionStatus.COMPLETADA.value,
                    tiempo_real_min=30,
                )
            )
            uow.commit()

        analytics = c.productivity_analytics_uc.execute(
            settings,
            reference_date=date(2026, 12, 22),
        )

        # 120m de noviembre NO deben contaminar la semana de diciembre; solo 30+30+30 = 90 min (1.5 h)
        assert analytics.rango_inicio == date(2026, 12, 21)
        assert analytics.rango_fin == date(2026, 12, 27)
        assert analytics.horas_estudio_planificadas == 1.0
        assert analytics.horas_estudio_reales == 1.5
        sum_daily_real = round(sum(d.horas_reales for d in analytics.distribucion_diaria), 2)
        assert analytics.horas_estudio_reales == sum_daily_real

        # Los registros fuera de calendario NO deben inflar sesiones_totales ni sesiones_completadas
        assert analytics.sesiones_totales == 1
        assert analytics.sesiones_completadas == 0
        assert analytics.tasa_cumplimiento_sesiones_pct == 0.0
    finally:
        c.shutdown()


# =============================================================================
# AUD4-F02: Validacion de aplicabilidad y propagacion reference_today en What-If
# =============================================================================


def test_aud4_f02_what_if_apply_guards_past_dates_and_propagates_reference_today(
    tmp_path: Path,
) -> None:
    """Escenarios invalidos (conflicto o fecha pasada) no deben mutar SQLite; los validos propagan reference_today."""
    c = _make_isolated_container(tmp_path / "f02")
    try:
        settings = build_daily_load_settings_snapshot(c.config)
        ref_today = date(2026, 12, 21)

        # 1) Seed de horario con conflicto para swap_group
        with c.create_uow() as uow:
            sess = uow.session
            p = PeriodoAcademicoORM(
                codigo="2026-2", anio=2026, semestre=2, programa="Ingenieria", pensum="2020"
            )
            u1 = UbicacionORM(nombre_original="101", nombre_canonico="101-CAMPUS")
            s1 = AsignaturaORM(codigo="MAT101", nombre="Calculo I")
            s2 = AsignaturaORM(codigo="FIS101", nombre="Fisica I")
            sess.add_all([p, u1, s1, s2])
            sess.flush()
            g1a = GrupoORM(
                periodo_id=p.id,
                asignatura_id=s1.id,
                numero_grupo="G01",
                codigo_canonico="G01-CAMPUS",
                categoria_grupo=GroupCategory.CAMPUS.value,
            )
            g1b = GrupoORM(
                periodo_id=p.id,
                asignatura_id=s1.id,
                numero_grupo="G02",
                codigo_canonico="G02-CAMPUS",
                categoria_grupo=GroupCategory.CAMPUS.value,
            )
            g2a = GrupoORM(
                periodo_id=p.id,
                asignatura_id=s2.id,
                numero_grupo="G01",
                codigo_canonico="G01-CAMPUS",
                categoria_grupo=GroupCategory.CAMPUS.value,
            )
            sess.add_all([g1a, g1b, g2a])
            sess.flush()
            sess.add_all(
                [
                    SesionClaseORM(
                        grupo_id=g1a.id,
                        ubicacion_id=u1.id,
                        dia_semana=1,
                        hora_inicio_min=480,
                        hora_fin_min=600,
                        hora_texto_raw="08:00-10:00",
                        session_fingerprint="fp-g1a",
                    ),
                    SesionClaseORM(
                        grupo_id=g1b.id,
                        ubicacion_id=u1.id,
                        dia_semana=1,
                        hora_inicio_min=600,
                        hora_fin_min=720,
                        hora_texto_raw="10:00-12:00",
                        session_fingerprint="fp-g1b",
                    ),
                    SesionClaseORM(
                        grupo_id=g2a.id,
                        ubicacion_id=u1.id,
                        dia_semana=1,
                        hora_inicio_min=600,
                        hora_fin_min=720,
                        hora_texto_raw="10:00-12:00",
                        session_fingerprint="fp-g2a",
                    ),
                ]
            )
            uow.commit()
            p_id, g1a_id, g1b_id, g2a_id = int(p.id), int(g1a.id), int(g1b.id), int(g2a.id)

        with c.create_uow() as uow:
            init_groups = uow.schedule_repo.load_groups_by_ids([g1a_id, g2a_id])
        saved = c.save_schedule_uc.execute(
            SaveAlternativeAsScheduleCommand(
                periodo_id=p_id,
                nombre="Horario F02",
                tipo_estado=ScheduleStatus.MATRICULADO,
                alternative=ScheduleAlternative(
                    rank=1,
                    grupos=list(init_groups),
                    outcome=ScheduleSolveOutcome(
                        termination_status=SolverTerminationStatus.OPTIMAL,
                        has_incumbent_solution=True,
                        feasibility_status=FeasibilityStatus.FEASIBLE_COMPLETE,
                        is_proven_optimal=True,
                        mip_relative_gap=0.0,
                        solve_time_ms=1.0,
                        ui_status_label="Óptimo",
                        ui_detail_message="OK",
                    ),
                    puntaje_compatibilidad=100.0,
                    resumen_explicable="Inicial",
                ),
            )
        )
        assert saved.horario.id is not None

        req_swap = WhatIfScenarioRequest(
            scenario_type="swap_group",
            horario_id=saved.horario.id,
            old_group_id=g1a_id,
            new_group_id=g1b_id,
            reference_today=ref_today,
        )
        prev_swap = c.simulation_service.preview(req_swap, settings)
        assert prev_swap.puede_aplicarse is False
        assert len(prev_swap.conflictos_nuevos) >= 1
        with pytest.raises(DomainValidationError):
            c.simulation_service.apply_scenario(req_swap, settings)

        # 2) move_deadline con fecha pasada => preview.puede_aplicarse=False y apply_scenario bloqueado sin mutar SQLite
        act = c.manage_activities_uc.create_activity(
            CreateActivityCommand(
                nombre="Taller Deadline F02",
                categoria=TaskCategory.TALLER,
                prioridad=TaskPriority.NORMAL,
                fecha_entrega=date(2026, 12, 26),
                tiempo_estimado_min=90,
            )
        )
        assert act.id is not None
        c.generate_plan_uc.execute(
            GeneratePlanCommand(
                actividad_id=act.id,
                daily_load=settings,
                reference_today=ref_today,
            )
        )

        req_past_move = WhatIfScenarioRequest(
            scenario_type="move_deadline",
            actividad_id=act.id,
            new_fecha_entrega=date(2026, 12, 10),
            reference_today=ref_today,
        )
        prev_past = c.simulation_service.preview(req_past_move, settings)
        assert prev_past.puede_aplicarse is False
        with pytest.raises(NexoraError, match="anterior a la fecha actual"):
            c.simulation_service.apply_scenario(req_past_move, settings)

        reloaded_after_blocked = c.manage_activities_uc.get_activity(act.id)
        assert reloaded_after_blocked is not None
        assert reloaded_after_blocked.fecha_entrega == date(2026, 12, 26)
        assert reloaded_after_blocked.plan is not None
        assert len(reloaded_after_blocked.plan.versiones) == 1

        # 3) insert_hypothetical_activity con fecha pasada => bloqueado sin crear actividad
        before_acts = len(c.manage_activities_uc.list_activities())
        req_past_hyp = WhatIfScenarioRequest(
            scenario_type="insert_hypothetical_activity",
            hypothetical_nombre="Hipotetica Vencida",
            hypothetical_fecha_entrega=date(2026, 12, 15),
            hypothetical_minutos=60,
            reference_today=ref_today,
        )
        prev_hyp_past = c.simulation_service.preview(req_past_hyp, settings)
        assert prev_hyp_past.puede_aplicarse is False
        with pytest.raises(NexoraError, match="anterior a la fecha actual"):
            c.simulation_service.apply_scenario(req_past_hyp, settings)
        assert len(c.manage_activities_uc.list_activities()) == before_acts

        # 4) Escenario valido con reference_today futuro (2027-02-01) propaga reference_today al plan
        future_ref = date(2027, 2, 1)
        req_valid_hyp = WhatIfScenarioRequest(
            scenario_type="insert_hypothetical_activity",
            hypothetical_nombre="Hipotetica Futura",
            hypothetical_fecha_entrega=date(2027, 2, 10),
            hypothetical_minutos=90,
            reference_today=future_ref,
        )
        applied_hyp = c.simulation_service.apply_scenario(req_valid_hyp, settings)
        assert applied_hyp.applied is True and applied_hyp.affected_entity_id is not None
        created_hyp = c.manage_activities_uc.get_activity(applied_hyp.affected_entity_id)
        assert created_hyp is not None and created_hyp.plan is not None
        active_ver = created_hyp.plan.active_version
        assert active_ver is not None
        scheduled_dates = [
            ses.inicio_utc.astimezone(TZ).date()
            for j in active_ver.jornadas
            for ses in j.sesiones
            if not ses.es_registro_fuera_calendario
        ]
        assert scheduled_dates and all(d >= future_ref for d in scheduled_dates)
    finally:
        c.shutdown()


# =============================================================================
# AUD4-F04: Separacion de presupuesto Cloud vs IA Local (telemetria independiente)
# =============================================================================


def test_aud4_f04_ai_budget_separates_local_sidecar_from_cloud_quota(
    tmp_path: Path,
) -> None:
    """Agotar cuota Cloud bloquea Cloud pero NO IA Local; uso Local no descuenta presupuesto Cloud."""
    c = _make_isolated_container(tmp_path / "f04")
    try:
        workload_json = {
            "minutos_estimados": 120,
            "complejidad": "media",
            "jornadas_sugeridas": 2,
            "justificacion": "Dos bloques claros de 60 minutos.",
        }

        def _handler(request: httpx.Request) -> httpx.Response:
            if request.url.path.endswith("/models"):
                return httpx.Response(200, json={"data": [{"id": "gemini-2.5-flash"}]})
            if request.url.path.endswith("/chat/completions"):
                return httpx.Response(
                    200,
                    json={
                        "choices": [{"message": {"content": json.dumps(workload_json)}}],
                        "usage": {
                            "prompt_tokens": 150,
                            "completion_tokens": 250,
                            "total_tokens": 400,
                        },
                    },
                )
            return httpx.Response(404)

        c.ai_service._provider = OpenAICompatibleAIProvider(  # type: ignore[attr-defined]
            transport=httpx.MockTransport(_handler)
        )

        # 1) Configurar sidecar local simulado y ejecutar inferencia local con cuota Cloud en 0
        c.local_sidecar.binary_path().parent.mkdir(parents=True, exist_ok=True)
        c.local_sidecar.binary_path().write_bytes(b"MZ-fake")
        eco_model = c.local_sidecar.model_path(LocalRamProfile.ECO)
        eco_model.parent.mkdir(parents=True, exist_ok=True)
        eco_model.write_bytes(b"GGUF-fake")
        c.local_sidecar.ensure_running = lambda **_kw: (  # type: ignore[method-assign]
            "http://127.0.0.1:18089/v1",
            "qwen2.5-0.5b-instruct",
        )

        c.ai_service.update_governance_settings(monthly_token_limit=1000)
        c.ai_service.configure_local_sidecar(ram_profile=LocalRamProfile.ECO, activate=True)

        local_est_1 = c.ai_service.estimate_workload(
            nombre="Taller Local 1",
            categoria=TaskCategory.TALLER,
            use_ai=True,
        )
        assert local_est_1.origen == "ia"
        # El uso local NO descuenta del presupuesto mensual Cloud
        cloud_snap_after_local = c.ai_service.get_token_usage_snapshot()
        assert cloud_snap_after_local.tokens_usados_mes == 0
        assert cloud_snap_after_local.llamadas_mes == 0
        assert cloud_snap_after_local.limite_alcanzado is False
        # Pero si se registra como telemetria local independiente
        local_tokens, local_calls = c.ai_service.get_local_usage_telemetry()
        assert local_tokens == 400
        assert local_calls == 1

        # 2) Activar Cloud y agotar la cuota mensual Cloud (1200 >= 1000)
        c.ai_service.save_and_test_cloud_connection(
            provider=CloudAIProvider.GEMINI,
            connection_name="Gemini F04",
            api_key_input="AIzaSyF04TestKey12345678901234567",
            activate=True,
        )
        with c.create_uow() as uow:
            uow.intelligence_repo.record_token_usage(
                anio_mes=cloud_snap_after_local.anio_mes,
                modo=AIMode.CLOUD.value,
                proveedor="gemini",
                modelo="gemini-2.5-flash",
                operacion="seed_exhaust",
                prompt_tokens=1200,
                completion_tokens=0,
                total_tokens=1200,
            )
            uow.commit()

        # En modo Cloud, la cuota agotada debe forzar fallback determinista
        cloud_est = c.ai_service.estimate_workload(
            nombre="Taller Cloud Bloqueado",
            categoria=TaskCategory.TALLER,
            use_ai=True,
        )
        assert cloud_est.origen == "determinista"
        assert "limite mensual" in cloud_est.justificacion.lower()

        # 3) Cambiar a IA Local con la cuota Cloud agotada: DEBE funcionar normalmente sin bloquearse
        c.ai_service.configure_local_sidecar(ram_profile=LocalRamProfile.ECO, activate=True)
        local_est_2 = c.ai_service.estimate_workload(
            nombre="Taller Local Con Cloud Agotado",
            categoria=TaskCategory.TALLER,
            use_ai=True,
        )
        assert local_est_2.origen == "ia"
        assert local_est_2.minutos_estimados == 120

        # Presupuesto Cloud intacto en 1200; telemetria local acumula 800 tokens en 2 llamadas
        final_cloud = c.ai_service.get_token_usage_snapshot()
        assert final_cloud.tokens_usados_mes == 1200
        assert final_cloud.llamadas_mes == 1
        assert c.ai_service.get_local_usage_telemetry() == (800, 2)
    finally:
        c.shutdown()


# =============================================================================
# AUD4-F05: Ventana temporal [window_start, window_end] en ExportIcsCalendarUseCase
# =============================================================================


def test_aud4_f05_export_ics_filters_personal_work_and_preserves_intersecting_recurrences(
    tmp_path: Path,
) -> None:
    """ExportIcsCalendarUseCase debe acotar PERSONAL y SESION_TRABAJO a la ventana y preservar series recurrentes activas."""
    c = _make_isolated_container(tmp_path / "f05")
    try:
        # 1) Evento personal antiguo (fuera de ventana)
        c.manage_calendar_events_uc.create_event(
            CreateCalendarEventCommand(
                tipo_evento=CalendarEventType.PERSONAL,
                titulo="Personal Antiguo 2025",
                inicio_local=datetime(2025, 1, 10, 10, 0),
                fin_local=datetime(2025, 1, 10, 11, 0),
            )
        )
        # 2) Evento personal futuro muy lejano (fuera de ventana)
        c.manage_calendar_events_uc.create_event(
            CreateCalendarEventCommand(
                tipo_evento=CalendarEventType.PERSONAL,
                titulo="Personal Futuro 2027",
                inicio_local=datetime(2027, 6, 15, 10, 0),
                fin_local=datetime(2027, 6, 15, 11, 0),
            )
        )
        # 3) Evento personal dentro de ventana [2026-12-13 .. 2027-01-19]
        c.manage_calendar_events_uc.create_event(
            CreateCalendarEventCommand(
                tipo_evento=CalendarEventType.PERSONAL,
                titulo="Personal En Ventana",
                inicio_local=datetime(2026, 12, 22, 10, 0),
                fin_local=datetime(2026, 12, 22, 11, 0),
            )
        )
        # 4) Serie recurrente iniciada antes de la ventana pero que intersecta la ventana
        c.manage_calendar_events_uc.create_event(
            CreateCalendarEventCommand(
                tipo_evento=CalendarEventType.PERSONAL,
                titulo="Serie Semanal Activa",
                inicio_local=datetime(2026, 11, 2, 18, 0),
                fin_local=datetime(2026, 11, 2, 19, 0),
                recurrencia_rrule="FREQ=WEEKLY",
            )
        )
        # 5) Serie recurrente expirada en 2025 (NO intersecta la ventana)
        c.manage_calendar_events_uc.create_event(
            CreateCalendarEventCommand(
                tipo_evento=CalendarEventType.PERSONAL,
                titulo="Serie Expirada 2025",
                inicio_local=datetime(2025, 1, 6, 18, 0),
                fin_local=datetime(2025, 1, 6, 19, 0),
                recurrencia_rrule="FREQ=WEEKLY;COUNT=3",
            )
        )
        # 6) Sesiones de trabajo: una antigua (fuera) y una dentro de la ventana
        c.manage_calendar_events_uc.create_event(
            CreateCalendarEventCommand(
                tipo_evento=CalendarEventType.SESION_TRABAJO,
                titulo="Sesion Antigua 2025",
                inicio_local=datetime(2025, 2, 1, 14, 0),
                fin_local=datetime(2025, 2, 1, 15, 0),
            )
        )
        c.manage_calendar_events_uc.create_event(
            CreateCalendarEventCommand(
                tipo_evento=CalendarEventType.SESION_TRABAJO,
                titulo="Sesion En Ventana",
                inicio_local=datetime(2026, 12, 23, 14, 0),
                fin_local=datetime(2026, 12, 23, 15, 0),
            )
        )

        out_ics = tmp_path / "f05_export.ics"
        res = c.export_ics_uc.execute(
            ExportIcsCommand(
                destination=out_ics,
                lookback_days=7,
                lookahead_days=30,
                reference_now_utc=datetime(2026, 12, 20, 12, 0, tzinfo=UTC),
            )
        )
        content = out_ics.read_text(encoding="utf-8")

        assert "Personal En Ventana" in content
        assert "Serie Semanal Activa" in content
        assert "RRULE:FREQ=WEEKLY" in content
        assert "Sesion En Ventana" in content

        assert "Personal Antiguo 2025" not in content
        assert "Personal Futuro 2027" not in content
        assert "Serie Expirada 2025" not in content
        assert "Sesion Antigua 2025" not in content

        assert res.personal_count == 2
        assert res.work_sessions_count == 1
    finally:
        c.shutdown()


# =============================================================================
# AUD4-F06: Recordatorios que cruzan la medianoche (23:55 -> 00:05)
# =============================================================================


def test_aud4_f06_reminder_scheduler_crosses_midnight_with_dedup_snooze_and_pause(
    tmp_path: Path,
) -> None:
    """LocalReminderScheduler debe detectar eventos y entregas del dia siguiente cuando el horizonte cruza medianoche."""
    c = _make_isolated_container(tmp_path / "f06")
    try:
        c.config.notifications.desktop_reminders_enabled = True
        c.config.notifications.notifications_paused = False
        c.config.notifications.reminder_lead_minutes = 15

        # Evento de calendario a las 00:05 del dia siguiente
        c.manage_calendar_events_uc.create_event(
            CreateCalendarEventCommand(
                tipo_evento=CalendarEventType.PERSONAL,
                titulo="Turno Medianoche",
                inicio_local=datetime(2026, 12, 22, 0, 5),
                fin_local=datetime(2026, 12, 22, 1, 0),
            )
        )
        # Entrega de actividad a las 00:08 del dia siguiente
        c.manage_activities_uc.create_activity(
            CreateActivityCommand(
                nombre="Entrega Medianoche",
                categoria=TaskCategory.TALLER,
                prioridad=TaskPriority.HIGH,
                fecha_entrega=date(2026, 12, 22),
                hora_entrega=time(0, 8),
                tiempo_estimado_min=60,
            )
        )

        sched = c.reminder_scheduler
        sched.reset_notified()

        # 23:40 -> fuera de la ventana de 15 min (faltan 25 y 28 min) => 0 alertas
        too_early = sched.check_and_emit(
            reference_now=datetime(2026, 12, 21, 23, 40, tzinfo=TZ)
        )
        assert too_early == []

        # 23:55 -> dentro de la ventana de 15 min (00:05 y 00:08) => dispara ambas alertas
        ref_2355 = datetime(2026, 12, 21, 23, 55, tzinfo=TZ)
        alerts = sched.check_and_emit(reference_now=ref_2355)
        msgs = " ".join(a.message for a in alerts)
        assert "Turno Medianoche" in msgs
        assert "Entrega Medianoche" in msgs
        assert len(alerts) == 2

        # Deduplicacion inmediata en el mismo instante
        assert sched.check_and_emit(reference_now=ref_2355) == []

        # Snooze de 5 min sobre el evento de medianoche: silencio a 23:58, re-dispara a 00:01
        ev_alert = next(a for a in alerts if "Turno Medianoche" in a.message)
        sched.snooze(ev_alert.reminder_key, minutes=5, reference_now=ref_2355)
        assert sched.check_and_emit(reference_now=datetime(2026, 12, 21, 23, 58, tzinfo=TZ)) == []
        after_snooze = sched.check_and_emit(reference_now=datetime(2026, 12, 22, 0, 1, tzinfo=TZ))
        assert len(after_snooze) == 1
        assert after_snooze[0].reminder_key == ev_alert.reminder_key

        # Pausa global bloquea todo incluso cruzando medianoche
        sched.reset_notified()
        c.config.notifications.notifications_paused = True
        assert sched.check_and_emit(reference_now=ref_2355) == []
    finally:
        c.shutdown()


# =============================================================================
# AUD4-R01 y AUD4-R02: SHA-256 fijado en catalogo GGUF + fail-closed httpcore
# =============================================================================


def test_aud4_r01_and_r02_catalog_sha256_pinned_and_httpcore_fail_closed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Catalogo oficial GGUF fija digests SHA-256 reales y HttpxIcsFeedFetcher falla cerrado sin _network_backend."""
    # AUD4-R01: ambos perfiles tienen SHA-256 hex valido de 64 caracteres
    for prof in (LocalRamProfile.ECO, LocalRamProfile.STANDARD):
        spec = LOCAL_MODEL_CATALOG[prof]
        assert spec.sha256 is not None
        assert re.fullmatch(r"[0-9a-f]{64}", spec.sha256) is not None

    # AUD4-R02: si httpcore cambia su atributo interno _network_backend, fallar cerrado con SecurityError
    class _BrokenTransport:
        def __init__(self) -> None:
            self._pool = object()  # sin _network_backend
            self.closed = False

        def close(self) -> None:
            self.closed = True

    monkeypatch.setattr(httpx, "HTTPTransport", _BrokenTransport)
    fetcher = HttpxIcsFeedFetcher(
        dns_resolver=lambda _h, _p: ["93.184.216.34"],
        max_retries=1,
    )
    with pytest.raises(SecurityError, match="anti-DNS-rebinding"):
        fetcher.fetch_ics_feed("https://cal.example.org/private-1234567890abcdef/basic.ics")
