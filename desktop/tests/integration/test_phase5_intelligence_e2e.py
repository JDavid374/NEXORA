"""Pruebas de integracion y E2E de Fase 5: Intelligence, What-If, Tasks opt-in IA y --dev-ephemeral."""

from __future__ import annotations

import json
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx
import respx

from nexora.application.dto.calendar_dto import DailyLoadSettingsSnapshot
from nexora.application.dto.tasks_dto import (
    CreateActivityCommand,
    GeneratePlanCommand,
)
from nexora.application.services.event_bus import EventBus
from nexora.application.use_cases.calendar.query_calendar_availability import (
    QueryCalendarAvailabilityUseCase,
)
from nexora.application.use_cases.intelligence.compute_productivity_analytics import (
    ComputeProductivityAnalyticsUseCase,
)
from nexora.application.use_cases.intelligence.evaluate_recommendations import (
    EvaluateRecommendationsUseCase,
)
from nexora.application.use_cases.intelligence.simulate_what_if import SimulationService
from nexora.application.use_cases.tasks.generate_development_plan import (
    GenerateDevelopmentPlanUseCase,
)
from nexora.application.use_cases.tasks.manage_activities import ManageActivitiesUseCase
from nexora.bootstrap import build_app_container
from nexora.domain.entities.intelligence import WhatIfScenarioRequest
from nexora.domain.enums.domain_enums import (
    AIMode,
    CloudAIProvider,
    PlanGenerationOrigin,
    RecommendationCategory,
    RecommendationStatus,
    TaskCategory,
    TaskPriority,
)
from nexora.infrastructure.ai.ai_orchestrator import IntelligenceAIService
from nexora.infrastructure.ai.local_sidecar_manager import LocalLlamaSidecarManager
from nexora.infrastructure.ai.openai_compatible_provider import OpenAICompatibleAIProvider
from nexora.infrastructure.ai.token_budget_guard import TokenBudgetGuard
from nexora.infrastructure.configuration.manager import ConfigManager
from nexora.infrastructure.configuration.schema import IntelligenceConfig, NexoraConfig
from nexora.infrastructure.persistence.database.engine import (
    checkpoint_and_dispose,
    create_session_factory,
    create_sqlite_engine,
    run_safe_migrations,
)
from nexora.infrastructure.persistence.repositories.uow import SqlAlchemyUnitOfWork
from nexora.infrastructure.security.keyring_store import InMemoryCredentialStore
from nexora.infrastructure.tasks.activity_document_extractor import (
    OfflineActivityDocumentExtractor,
)
from nexora.infrastructure.tasks.attachment_store import LocalAttachmentStore


def _setup_env(tmp_path: Path):
    db_file = tmp_path / "nexora.db"
    backups_dir = tmp_path / "backups"
    backups_dir.mkdir(parents=True, exist_ok=True)
    run_safe_migrations(db_file, backups_dir)
    engine = create_sqlite_engine(db_file)
    sf = create_session_factory(engine)

    def uow_factory() -> SqlAlchemyUnitOfWork:
        return SqlAlchemyUnitOfWork(sf)

    cfg_mgr = ConfigManager(tmp_path / "nexora_config.json")
    cfg = cfg_mgr.load()
    event_bus = EventBus()
    cred_store = InMemoryCredentialStore()
    sidecar = LocalLlamaSidecarManager(tmp_path / "ai_models", ram_detector=lambda: 16.0)
    provider = OpenAICompatibleAIProvider()
    budget = TokenBudgetGuard(uow_factory)
    ai_service = IntelligenceAIService(
        config_manager=cfg_mgr,
        config_getter=lambda: cfg,
        credential_store=cred_store,
        provider=provider,
        local_sidecar=sidecar,
        budget_guard=budget,
    )
    query_cal_uc = QueryCalendarAvailabilityUseCase(uow_factory)
    manage_act_uc = ManageActivitiesUseCase(
        uow_factory=uow_factory,
        event_bus=event_bus,
        attachment_store=LocalAttachmentStore(tmp_path / "attachments"),
        doc_extractor=OfflineActivityDocumentExtractor(),
    )
    gen_plan_uc = GenerateDevelopmentPlanUseCase(
        uow_factory=uow_factory,
        event_bus=event_bus,
        ai_service=ai_service,
    )
    eval_rec_uc = EvaluateRecommendationsUseCase(
        uow_factory=uow_factory,
        query_calendar_uc=query_cal_uc,
        ai_service=ai_service,
    )
    analytics_uc = ComputeProductivityAnalyticsUseCase(
        uow_factory=uow_factory,
        query_calendar_uc=query_cal_uc,
    )
    sim_service = SimulationService(
        uow_factory=uow_factory,
        query_calendar_uc=query_cal_uc,
        manage_activities_uc=manage_act_uc,
        generate_plan_uc=gen_plan_uc,
    )
    return {
        "engine": engine,
        "uow_factory": uow_factory,
        "cfg_mgr": cfg_mgr,
        "cfg": cfg,
        "ai_service": ai_service,
        "sidecar": sidecar,
        "manage_act_uc": manage_act_uc,
        "gen_plan_uc": gen_plan_uc,
        "eval_rec_uc": eval_rec_uc,
        "analytics_uc": analytics_uc,
        "sim_service": sim_service,
    }


def test_recommendations_lifecycle_analytics_and_what_if_zero_mutation(tmp_path: Path) -> None:
    env = _setup_env(tmp_path)
    try:
        tz = ZoneInfo("America/Bogota")
        ref_now = datetime(2026, 12, 14, 9, 0, tzinfo=tz)
        today = ref_now.date()
        settings = DailyLoadSettingsSnapshot()

        # Crear actividad sin plan que vence en 2 dias
        act = env["manage_act_uc"].create_activity(
            CreateActivityCommand(
                nombre="Taller Probabilidad",
                fecha_entrega=today + timedelta(days=2),
                objetivos="Resolver 20 ejercicios de probabilidad y Bayes",
                categoria=TaskCategory.TALLER,
                prioridad=TaskPriority.HIGH,
                tiempo_estimado_min=180,
            )
        )
        assert act.id is not None

        # 1. Evaluar recomendaciones offline -> detecta entregas_proximas y sin_plan
        eval_res = env["eval_rec_uc"].evaluate_and_sync(settings, reference_now=ref_now)
        cats = {r.categoria for r in eval_res.recommendations}
        assert RecommendationCategory.ENTREGAS_PROXIMAS in cats
        assert RecommendationCategory.SIN_PLAN in cats

        # Descartar una recomendacion y verificar que re-evaluar respeta el estado 'descartada'
        sin_plan_rec = next(r for r in eval_res.recommendations if r.categoria == RecommendationCategory.SIN_PLAN)
        assert sin_plan_rec.id is not None
        env["eval_rec_uc"].mark_status(sin_plan_rec.id, RecommendationStatus.DESCARTADA)
        eval_res_2 = env["eval_rec_uc"].evaluate_and_sync(settings, reference_now=ref_now)
        assert all(r.clave_dedup != sin_plan_rec.clave_dedup for r in eval_res_2.recommendations)

        # 2. What-If preview NO debe mutar absolutamente nada en SQLite
        acts_before = env["manage_act_uc"].list_activities()
        with env["uow_factory"]() as uow:
            events_before = uow.calendar_repo.list_events()

        what_if_req = WhatIfScenarioRequest(
            scenario_type="insert_hypothetical_activity",
            hypothetical_nombre="Ensayo Ética Profesional",
            hypothetical_fecha_entrega=today + timedelta(days=5),
            hypothetical_minutos=150,
            reference_today=today,
        )
        preview = env["sim_service"].preview(what_if_req, settings)
        assert preview.sesiones_programables_min > 0
        assert len(preview.deltas_diarios) >= 1

        acts_after_preview = env["manage_act_uc"].list_activities()
        with env["uow_factory"]() as uow:
            events_after_preview = uow.calendar_repo.list_events()
        assert len(acts_after_preview) == len(acts_before)
        assert len(events_after_preview) == len(events_before)

        # 3. Al aprobar explicitamente el escenario What-If, ahora si persiste actividad + plan
        applied = env["sim_service"].apply_scenario(what_if_req, settings)
        assert applied.applied is True
        assert applied.affected_entity_id is not None
        acts_after_apply = env["manage_act_uc"].list_activities()
        assert len(acts_after_apply) == len(acts_before) + 1

        # 4. Analitica real de productividad desde SQLite
        analytics = env["analytics_uc"].execute(settings, reference_date=today)
        assert analytics.actividades_pendientes + analytics.actividades_en_desarrollo >= 2
        assert len(analytics.distribucion_diaria) == 7
        assert len(analytics.distribucion_asignaturas) >= 1
    finally:
        checkpoint_and_dispose(env["engine"])


@respx.mock
def test_tasks_opt_in_ai_usage_notice_budget_guard_and_fallback(tmp_path: Path) -> None:
    env = _setup_env(tmp_path)
    try:
        ai_service: IntelligenceAIService = env["ai_service"]
        today = date(2026, 12, 14)
        settings = DailyLoadSettingsSnapshot()

        # Verificar conexion Cloud con 0 tokens (OpenRouter GET /key)
        respx.get("https://openrouter.ai/api/v1/key").mock(
            return_value=httpx.Response(200, json={"data": {"label": "ok"}})
        )
        test_res = ai_service.save_and_test_cloud_connection(
            provider=CloudAIProvider.OPENROUTER,
            connection_name="Mi OpenRouter",
            api_key_input="sk-or-v1-integration-secret-9999",
            activate=True,
        )
        assert test_res.ok is True
        assert ai_service.mode == AIMode.CLOUD
        # Aviso unico debe estar pendiente tras activar Cloud
        assert ai_service.needs_usage_notice() is True
        ai_service.acknowledge_usage_notice()
        assert ai_service.needs_usage_notice() is False

        # Cambiar de proveedor Cloud DEBE reiniciar usage_notice_acknowledged a False
        respx.get("https://api.groq.com/openai/v1/models").mock(
            return_value=httpx.Response(200, json={"data": [{"id": "llama-3.3-70b-versatile"}]})
        )
        groq_res = ai_service.save_and_test_cloud_connection(
            provider=CloudAIProvider.GROQ,
            connection_name="Mi Groq",
            api_key_input="gsk_integration_secret_1234",
            activate=True,
        )
        assert groq_res.ok is True
        assert ai_service.needs_usage_notice() is True
        ai_service.acknowledge_usage_notice()
        assert ai_service.needs_usage_notice() is False

        # Crear actividad y generar plan con use_ai=True
        act = env["manage_act_uc"].create_activity(
            CreateActivityCommand(
                nombre="Taller Probabilidad IA",
                fecha_entrega=today + timedelta(days=5),
                objetivos="20 ejercicios de probabilidad simple, compuesta, normal, Poisson y Bayes",
                categoria=TaskCategory.TALLER,
                prioridad=TaskPriority.HIGH,
                tiempo_estimado_min=180,
            )
        )
        assert act.id is not None

        ai_plan_json = {
            "objetivo_general": "Dominar y resolver los 20 ejercicios de probabilidad aplicada.",
            "minutos_estimados": 180,
            "complejidad": "alta",
            "etapas": [
                {
                    "titulo": "Probabilidad básica y condicional",
                    "descripcion": "Fundamentos y ejercicios 1-10",
                    "resultado_esperado": "Primer bloque resuelto y verificado",
                    "jornadas": [
                        {
                            "titulo": "Ejercicios 1-10: Simple y Compuesta",
                            "duracion_estimada_min": 90,
                            "resultado_esperado": "10 ejercicios con procedimiento",
                            "instrucciones": [
                                "Resolver ejercicios 1-5 de probabilidad simple.",
                                "Resolver ejercicios 6-10 de probabilidad compuesta.",
                            ],
                        }
                    ],
                },
                {
                    "titulo": "Distribuciones y Teorema de Bayes",
                    "descripcion": "Normal, Poisson y Bayes (11-20)",
                    "resultado_esperado": "Taller completo listo para entregar",
                    "jornadas": [
                        {
                            "titulo": "Ejercicios 11-20: Normal, Poisson y Bayes",
                            "duracion_estimada_min": 90,
                            "resultado_esperado": "10 ejercicios avanzados verificados",
                            "instrucciones": [
                                "Aplicar distribución normal y de Poisson en ejercicios 11-16.",
                                "Resolver problemas 17-20 con Teorema de Bayes.",
                            ],
                        }
                    ],
                },
            ],
        }
        # Configurar System Prompt personalizado y comprobar que se inyecta en role="system"
        ai_service.update_governance_settings(
            custom_system_prompt="Actúa como amigo cercano de David, breve y sin inventar datos."
        )
        chat_route = respx.post("https://api.groq.com/openai/v1/chat/completions").mock(
            return_value=httpx.Response(
                200,
                json={
                    "choices": [{"message": {"content": json.dumps(ai_plan_json)}}],
                    "usage": {"prompt_tokens": 300, "completion_tokens": 250, "total_tokens": 550},
                },
            )
        )

        res_ai = env["gen_plan_uc"].execute(
            GeneratePlanCommand(
                actividad_id=act.id,
                daily_load=settings,
                reference_today=today,
                use_ai=True,
            )
        )
        assert res_ai.ai_used is True
        assert chat_route.called
        sent_body = json.loads(chat_route.calls[0].request.content.decode("utf-8"))
        assert sent_body["messages"][0]["role"] == "system"
        assert "amigo cercano de David" in sent_body["messages"][0]["content"]
        assert res_ai.plan.origen_generacion == PlanGenerationOrigin.IA
        assert res_ai.sessions_created >= 1
        assert len(res_ai.version.etapas) == 2

        # Verificar que el consumo se registro en SQLite uso_tokens_ia
        snap = ai_service.get_token_usage_snapshot()
        assert snap.tokens_usados_mes == 550
        assert snap.llamadas_mes == 1

        # Reducir limite mensual por debajo del uso actual -> TokenBudgetGuard bloquea y activa fallback determinista
        ai_service.update_governance_settings(monthly_token_limit=500)
        # Nota: minimo es 1000 en update_governance_settings; grabamos consumo extra para superar 1000
        with env["uow_factory"]() as uow:
            uow.intelligence_repo.record_token_usage(
                anio_mes=snap.anio_mes,
                modo="cloud",
                proveedor="groq",
                modelo="llama-3.3-70b-versatile",
                operacion="test_fill",
                prompt_tokens=600,
                completion_tokens=0,
                total_tokens=600,
            )
            uow.commit()

        act2 = env["manage_act_uc"].create_activity(
            CreateActivityCommand(
                nombre="Consulta Física",
                fecha_entrega=today + timedelta(days=4),
                categoria=TaskCategory.CONSULTA,
                tiempo_estimado_min=90,
            )
        )
        assert act2.id is not None
        res_fallback = env["gen_plan_uc"].execute(
            GeneratePlanCommand(
                actividad_id=act2.id,
                daily_load=settings,
                reference_today=today,
                use_ai=True,
            )
        )
        assert res_fallback.ai_used is False
        assert res_fallback.plan.origen_generacion == PlanGenerationOrigin.PLANTILLA
        assert "limite mensual de tokens" in res_fallback.ai_notes.lower()
    finally:
        checkpoint_and_dispose(env["engine"])


def test_dev_ephemeral_inherits_and_syncs_only_intelligence_config(tmp_path: Path) -> None:
    real_cfg_dir = tmp_path / "real_config"
    real_data_dir = tmp_path / "real_data"
    real_cfg_dir.mkdir(parents=True, exist_ok=True)
    real_data_dir.mkdir(parents=True, exist_ok=True)

    # Preparar configuracion real con preferencias de IA y un tema distinto
    real_mgr = ConfigManager(real_cfg_dir / "nexora_config.json")
    initial_real = NexoraConfig(
        intelligence=IntelligenceConfig(
            mode=AIMode.DISABLED,
            monthly_token_limit=250_000,
            proactive_recommendations_enabled=False,
        )
    )
    real_mgr.save(initial_real)

    container = build_app_container(
        config_dir_override=real_cfg_dir,
        data_dir_override=real_data_dir,
        ephemeral=True,
    )
    try:
        # Heredo el bloque intelligence real
        assert container.config.intelligence.monthly_token_limit == 250_000
        assert container.config.intelligence.proactive_recommendations_enabled is False
        # ai_models_dir apunta al directorio compartido real, fuera del sandbox efimero
        assert container.paths.ai_models_dir == real_data_dir / "ai_models"
        assert container.ephemeral_root is not None
        assert container.ephemeral_root not in container.paths.ai_models_dir.parents

        # Cambiar un parametro de intelligence en modo efimero -> sincroniza SOLO intelligence al real
        container.ai_service.update_governance_settings(
            monthly_token_limit=500_000,
            proactive_recommendations_enabled=True,
        )
        # Crear una actividad en el sandbox efimero -> NO debe aparecer en real_data_dir
        container.manage_activities_uc.create_activity(
            CreateActivityCommand(
                nombre="Actividad solo efimera",
                fecha_entrega=date(2026, 12, 20),
            )
        )
    finally:
        ephemeral_dir = container.ephemeral_root
        container.shutdown()

    assert ephemeral_dir is not None and not ephemeral_dir.exists()
    reloaded_real = real_mgr.load()
    assert reloaded_real.intelligence.monthly_token_limit == 500_000
    assert reloaded_real.intelligence.proactive_recommendations_enabled is True
    # La base de datos real nunca fue creada/tocada
    assert not (real_data_dir / "nexora.db").exists()


def test_local_reminder_scheduler_triggers_deduplicates_snoozes_and_pauses(tmp_path: Path) -> None:
    from datetime import time as dt_time

    from nexora.infrastructure.notifications.reminder_scheduler import LocalReminderScheduler

    env = _setup_env(tmp_path)
    try:
        tz = ZoneInfo("America/Bogota")
        today = date(2026, 12, 14)
        env["manage_act_uc"].create_activity(
            CreateActivityCommand(
                nombre="Entrega Parcial Redes",
                fecha_entrega=today,
                hora_entrega=dt_time(14, 10),
                categoria=TaskCategory.TALLER,
                prioridad=TaskPriority.HIGH,
                tiempo_estimado_min=120,
            )
        )
        cfg = env["cfg"]
        cfg.notifications.desktop_reminders_enabled = True
        cfg.notifications.notifications_paused = False
        cfg.notifications.reminder_lead_minutes = 15

        scheduler = LocalReminderScheduler(
            config_getter=lambda: cfg,
            query_calendar_uc=QueryCalendarAvailabilityUseCase(env["uow_factory"]),
            manage_activities_uc=env["manage_act_uc"],
        )
        ref_now = datetime(2026, 12, 14, 14, 0, tzinfo=tz)

        # Primera evaluacion dispara recordatorio (faltan 10 min <= 15 min)
        first = scheduler.check_and_emit(reference_now=ref_now)
        assert any("Entrega Parcial Redes" in a.message for a in first)
        act_alert = next(a for a in first if a.entity_type == "actividad")

        # Segunda evaluacion en el mismo instante NO duplica
        second = scheduler.check_and_emit(reference_now=ref_now)
        assert all(a.reminder_key != act_alert.reminder_key for a in second)

        # Snooze de 5 min: suprime durante 4 min y vuelve a disparar a los 6 min
        scheduler.snooze(act_alert.reminder_key, minutes=5, reference_now=ref_now)
        during_snooze = scheduler.check_and_emit(reference_now=ref_now + timedelta(minutes=3))
        assert all(a.reminder_key != act_alert.reminder_key for a in during_snooze)
        after_snooze = scheduler.check_and_emit(reference_now=ref_now + timedelta(minutes=6))
        assert any(a.reminder_key == act_alert.reminder_key for a in after_snooze)

        # Pausar notificaciones bloquea cualquier recordatorio
        scheduler.reset_notified()
        cfg.notifications.notifications_paused = True
        paused_res = scheduler.check_and_emit(reference_now=ref_now)
        assert paused_res == []
    finally:
        checkpoint_and_dispose(env["engine"])


def test_delete_activity_with_locked_managed_copy_still_publishes_and_keeps_original(
    tmp_path: Path,
) -> None:
    from nexora.application.services.event_bus import DomainEvent
    from nexora.application.use_cases.tasks.manage_activities import TASKS_UPDATED_EVENT
    from nexora.domain.enums.domain_enums import AttachmentStorageMode

    env = _setup_env(tmp_path)
    try:
        original_file = tmp_path / "taller_original_usuario.txt"
        original_file.write_text("Contenido original del usuario", encoding="utf-8")

        events_seen: list[DomainEvent] = []
        env["manage_act_uc"]._event_bus.subscribe(TASKS_UPDATED_EVENT, events_seen.append)

        act = env["manage_act_uc"].create_activity(
            CreateActivityCommand(
                nombre="Actividad con copia bloqueada",
                fecha_entrega=date(2026, 12, 20),
                adjunto_inicial_path=original_file,
                adjunto_inicial_modo=AttachmentStorageMode.COPIA_GESTIONADA,
            )
        )
        assert act.id is not None

        # Simular archivo duplicado abierto/bloqueado por Windows (PermissionError al borrar)
        def _raise_locked(*_args: object, **_kwargs: object) -> None:
            raise PermissionError("WinError 32: archivo en uso por otro proceso")

        env["manage_act_uc"]._attachment_store.delete_managed_file = _raise_locked  # type: ignore[method-assign]

        deleted = env["manage_act_uc"].delete_activity(act.id)
        assert deleted is True
        # La actividad se elimino en SQLite, se publico el evento 'deleted' y el original sigue intacto
        assert env["manage_act_uc"].list_activities() == []
        assert any(e.payload.get("action") == "deleted" for e in events_seen)
        assert original_file.exists()
        assert original_file.read_text(encoding="utf-8") == "Contenido original del usuario"
    finally:
        checkpoint_and_dispose(env["engine"])
