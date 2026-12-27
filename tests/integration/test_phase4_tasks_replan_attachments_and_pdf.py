"""Pruebas de integracion Fase 4: Tasks SIGA, adjuntos, replanificacion 12 pasos, PDF y Dashboard."""

from __future__ import annotations

import os
from datetime import date
from pathlib import Path

os.environ.setdefault("QT_QUICK_CONTROLS_STYLE", "Basic")

import pdfplumber
import pytest
from PySide6.QtQml import QQmlApplicationEngine

from nexora.application.dto.tasks_dto import (
    AddAttachmentCommand,
    ChangeActivityStatusCommand,
    CreateActivityCommand,
    ExportPlanPdfCommand,
    GeneratePlanCommand,
    ReorganizePlanCommand,
    UpdateJourneyProgressCommand,
)
from nexora.bootstrap import build_app_container, wire_qml_engine
from nexora.domain.enums.domain_enums import (
    AttachmentStorageMode,
    JourneyStatus,
    TaskCategory,
    TaskPriority,
    TaskStatus,
)
from nexora.domain.exceptions.errors import DomainValidationError
from nexora.infrastructure.persistence.database.engine import verify_sqlite_integrity
from nexora.presentation.viewmodels.calendar_vm import build_daily_load_settings_snapshot
from nexora.presentation.viewmodels.tasks_vm import build_margin_policy_table
from tests.conftest import teardown_qml_session


def test_phase4_full_offline_lifecycle_attachments_replan_12_steps_and_plan_pdfs(
    tmp_path: Path,
) -> None:
    """Valida ciclo completo MVP v1.0 offline: actividad, adjuntos, estados, plan v1->v2 y PDFs."""
    container = build_app_container(
        config_dir_override=tmp_path / "cfg",
        data_dir_override=tmp_path / "data",
    )
    try:
        dl = build_daily_load_settings_snapshot(container.config)
        margins = build_margin_policy_table(container.config)
        ref_today = date(2026, 12, 8)

        # 1. Crear actividad corta (90 min) -> anti-fragmentacion: exactamente 1 jornada
        short_act = container.manage_activities_uc.create_activity(
            CreateActivityCommand(
                nombre="Taller Consultas SQL",
                objetivos="Resolver 5 consultas relacionales",
                categoria=TaskCategory.TALLER,
                prioridad=TaskPriority.NORMAL,
                fecha_entrega=date(2026, 12, 18),
                tiempo_estimado_min=90,
            )
        )
        assert short_act.id is not None
        short_plan_res = container.generate_plan_uc.execute(
            GeneratePlanCommand(
                actividad_id=short_act.id,
                daily_load=dl,
                margin_table=margins,
                reference_today=ref_today,
            )
        )
        assert len(short_plan_res.version.jornadas) == 1
        assert short_plan_res.sessions_created == 1
        assert short_plan_res.margin_info.fecha_entrega == date(2026, 12, 18)
        assert short_plan_res.version.fecha_meta_planificacion < date(2026, 12, 18)

        # 2. Crear actividad larga (240 min) con adjuntos gestionado y enlace externo
        sample_file = tmp_path / "enunciado_proyecto.txt"
        sample_file.write_text("Especificacion oficial del proyecto final.", encoding="utf-8")

        act = container.manage_activities_uc.create_activity(
            CreateActivityCommand(
                nombre="Proyecto Arquitectura Limpia",
                objetivos="Implementar modulos y pruebas de integracion",
                categoria=TaskCategory.PROYECTO,
                prioridad=TaskPriority.HIGH,
                fecha_entrega=date(2026, 12, 22),
                tiempo_estimado_min=240,
                subtareas_iniciales=("Definir modelos", "Escribir pruebas"),
                adjunto_inicial_path=sample_file,
                adjunto_inicial_modo=AttachmentStorageMode.COPIA_GESTIONADA,
            )
        )
        assert act.id is not None
        assert len(act.subtareas) == 2
        assert len(act.adjuntos) == 1
        managed_path = container.manage_activities_uc.resolve_attachment_path(act.adjuntos[0])
        assert managed_path.exists()
        assert managed_path.is_relative_to(container.paths.attachments_dir)

        # Anadir segundo adjunto como enlace externo
        ext_file = tmp_path / "referencia_externa.md"
        ext_file.write_text("# Guia externa", encoding="utf-8")
        ext_att = container.manage_activities_uc.add_attachment(
            AddAttachmentCommand(
                actividad_id=act.id,
                source_path=ext_file,
                modo=AttachmentStorageMode.ENLACE_EXTERNO,
            )
        )
        assert ext_att.modo_almacenamiento == AttachmentStorageMode.ENLACE_EXTERNO
        assert container.manage_activities_uc.resolve_attachment_path(ext_att) == ext_file.resolve()

        # 3. Generar Plan v1 determinista (multi-jornada) y comprobar sesiones en calendario
        gen_v1 = container.generate_plan_uc.execute(
            GeneratePlanCommand(
                actividad_id=act.id,
                daily_load=dl,
                margin_table=margins,
                reference_today=ref_today,
            )
        )
        v1 = gen_v1.version
        assert v1.numero_version == 1
        assert len(v1.jornadas) >= 2
        assert gen_v1.sessions_created >= 2

        # 4. Completar Jornada 1 (+60 min) y avanzar parcial en Jornada 2 (+20 min)
        #    Debe disparar inicio automatico (PENDIENTE -> EN_DESARROLLO)
        j1 = v1.jornadas[0]
        j2 = v1.jornadas[1]
        assert j1.id is not None and j2.id is not None

        container.manage_activities_uc.update_journey_progress(
            UpdateJourneyProgressCommand(
                jornada_id=j1.id,
                estado=JourneyStatus.COMPLETADA,
                tiempo_real_delta_min=60,
                auto_start_activity=True,
            )
        )
        container.manage_activities_uc.log_time(
            act.id, 20, jornada_id=j2.id, auto_start_activity=True
        )
        act_in_prog = container.manage_activities_uc.get_activity(act.id)
        assert act_in_prog is not None
        assert act_in_prog.estado == TaskStatus.IN_PROGRESS
        assert act_in_prog.tiempo_registrado_min == 80

        # 5. Reorganizar plan de desarrollo (12 pasos):
        #    - Genera v2 vinculada a v1
        #    - Nunca pierde jornadas COMPLETADA ni tiempo invertido ni version v1
        reorg_v2 = container.reorganize_plan_uc.execute(
            ReorganizePlanCommand(
                actividad_id=act.id,
                motivo_cambio="Cambio de disponibilidad por parciales",
                daily_load=dl,
                margin_table=margins,
                extra_logged_minutes=10,
                reference_today=ref_today,
            )
        )
        v2 = reorg_v2.version
        assert v2.numero_version == 2
        assert v2.version_origen_id == v1.id
        assert len(reorg_v2.plan.versiones) == 2
        assert reorg_v2.actividad.tiempo_registrado_min == 90
        completed_in_v2 = [j for j in v2.jornadas if j.estado == JourneyStatus.COMPLETADA]
        assert len(completed_in_v2) == 1
        assert completed_in_v2[0].tiempo_real_min == 60
        pending_in_v2 = [j for j in v2.jornadas if j.estado != JourneyStatus.COMPLETADA]
        # A3-03: los 10 min adicionales se atribuyen deterministicamente a la jornada pendiente (20 + 10 = 30)
        assert any(j.tiempo_real_min == 30 for j in pending_in_v2)
        assert sum(j.tiempo_real_min for j in v2.jornadas) == 90

        # 6. Confirmacion obligatoria para marcar Finalizado
        with pytest.raises(DomainValidationError):
            container.manage_activities_uc.change_status(
                ChangeActivityStatusCommand(
                    activity_id=act.id,
                    new_status=TaskStatus.COMPLETED,
                    confirmed_by_user=False,
                )
            )
        closed_act = container.manage_activities_uc.change_status(
            ChangeActivityStatusCommand(
                activity_id=act.id,
                new_status=TaskStatus.COMPLETED,
                confirmed_by_user=True,
                nota="Entregado a tiempo",
            )
        )
        assert closed_act.estado == TaskStatus.COMPLETED
        assert closed_act.confirmacion_cierre_at is not None

        # 7. Exportar PDF de v2 (VIGENTE) y de v1 (HISTORICA) y verificar texto real con pdfplumber
        pdf_v2 = container.export_plan_pdf_uc.execute(
            ExportPlanPdfCommand(
                actividad_id=act.id,
                version_id=v2.id,
                output_dir=tmp_path / "exports",
            )
        )
        pdf_v1 = container.export_plan_pdf_uc.execute(
            ExportPlanPdfCommand(
                actividad_id=act.id,
                version_id=v1.id,
                output_dir=tmp_path / "exports",
            )
        )
        assert pdf_v2.exists() and pdf_v2.stat().st_size > 1000
        assert pdf_v1.exists() and pdf_v1.stat().st_size > 1000
        assert pdf_v2.name.startswith("Plan de desarrollo - ") and "(v2).pdf" in pdf_v2.name
        assert pdf_v1.name.startswith("Plan de desarrollo - ") and "(v1).pdf" in pdf_v1.name
        assert "_" not in pdf_v2.name and "_" not in pdf_v1.name

        with pdfplumber.open(pdf_v2) as p2:
            txt_v2 = "\n".join(page.extract_text() or "" for page in p2.pages)
        assert "VERSIÓN VIGENTE · v2" in txt_v2
        assert "Página 1 de" in txt_v2
        assert "NEXORA" in txt_v2

        with pdfplumber.open(pdf_v1) as p1:
            txt_v1 = "\n".join(page.extract_text() or "" for page in p1.pages)
        assert "VERSIÓN HISTÓRICA · v1" in txt_v1
        assert "Reemplazada por v2" in txt_v1
        assert "Página 1 de" in txt_v1
    finally:
        db_file = container.paths.db_file
        container.shutdown()

    verify_sqlite_integrity(db_file)


def test_phase4_tasks_vm_dashboard_integration_and_qml_zero_warnings(
    qapp: object, tmp_path: Path
) -> None:
    """Valida TasksViewModel (Lista/Kanban), Dashboard con entregas reales y QML sin warnings."""
    container = build_app_container(
        config_dir_override=tmp_path / "cfg",
        data_dir_override=tmp_path / "data",
    )
    engine = QQmlApplicationEngine()
    warnings: list[str] = []
    engine.warnings.connect(lambda ws: warnings.extend([w.toString() for w in ws]))

    try:
        tvm = container.tasks_vm
        dvm = container.dashboard_vm

        tvm.createActivity(
            "Exposición Sistemas Operativos",
            "Preparar diapositivas y ensayo",
            -1,
            "exposicion",
            "alta",
            "2026-12-20",
            "14:00",
            90,
            "Ensayar 2 veces",
            "",
            "copia_gestionada",
            False,
        )
        assert len(tvm.filteredActivities) == 1
        assert len(tvm.kanbanPending) == 1
        assert len(dvm.upcomingDeliveries) == 1
        assert dvm.activeActivitiesCountLabel == "1"

        tvm.setViewMode("kanban")
        assert tvm.viewMode == "kanban"
        tvm.setViewMode("list")
        assert tvm.viewMode == "list"

        wire_qml_engine(engine, container)
        assert len(engine.rootObjects()) == 1
        container.router.navigate("tasks")
        container.router.navigate("dashboard")
        container.router.navigate("planner")
        assert warnings == [], f"Warnings QML inesperados en Fase 4: {warnings}"
    finally:
        teardown_qml_session(engine, container)


def test_ux_first_day_enrolled_subjects_and_generation_lock(
    qapp: object, tmp_path: Path
) -> None:
    """Valida primer día de la semana, materias filtradas al horario matriculado y bloqueo de generación."""
    from datetime import date, timedelta

    from sqlalchemy import select

    from nexora.infrastructure.configuration.manager import ConfigManager
    from nexora.infrastructure.persistence.database.orm_models import (
        AsignaturaORM,
        GrupoORM,
        HorarioORM,
        PeriodoAcademicoORM,
        SesionClaseORM,
        UbicacionORM,
        UsuarioORM,
        VersionHorarioGrupoORM,
        VersionHorarioORM,
    )

    container = build_app_container(
        config_dir_override=tmp_path / "cfg",
        data_dir_override=tmp_path / "data",
    )
    try:
        # 1. Primer día de la semana (Domingo por defecto, persistencia en nexora_config.json)
        assert container.settings_vm.firstDayOfWeek == "sunday"
        assert container.calendar_vm.firstDayOfWeek == "sunday"
        assert container.calendar_vm.monthDayHeaders[0] == "Dom"
        assert container.dashboard_vm.weeklyLoadBars[0]["day"] == "Dom"

        container.settings_vm.setFirstDayOfWeek("monday")
        assert container.settings_vm.firstDayOfWeek == "monday"
        assert container.calendar_vm.monthDayHeaders[0] == "Lun"
        assert container.dashboard_vm.weeklyLoadBars[0]["day"] == "Lun"
        reloaded = ConfigManager(container.paths.config_file).load()
        assert reloaded.locale.first_day_of_week == "monday"

        # 2. Sembrar 2 asignaturas en catálogo pero matricular solo 1 con semestre vigente
        today = date.today()
        with container.session_factory() as session:
            usuario = session.scalars(select(UsuarioORM)).first()
            assert usuario is not None

            periodo = PeriodoAcademicoORM(
                codigo="2026-UX",
                anio=today.year,
                semestre=2,
                programa="Ingeniería de Sistemas",
                pensum="2020",
                es_objetivo=True,
            )
            session.add(periodo)
            session.flush()

            a_mat = AsignaturaORM(codigo="IS101", nombre="Ingeniería de Software")
            a_other = AsignaturaORM(codigo="EL999", nombre="Electiva No Matriculada")
            session.add_all([a_mat, a_other])
            session.flush()

            g_mat = GrupoORM(
                periodo_id=periodo.id,
                asignatura_id=a_mat.id,
                numero_grupo="01",
                codigo_canonico="IS101-01",
            )
            g_other = GrupoORM(
                periodo_id=periodo.id,
                asignatura_id=a_other.id,
                numero_grupo="01",
                codigo_canonico="EL999-01",
            )
            session.add_all([g_mat, g_other])
            session.flush()

            ubi = UbicacionORM(nombre_original="A-101", nombre_canonico="A-101")
            session.add(ubi)
            session.flush()

            ses_mat = SesionClaseORM(
                grupo_id=g_mat.id,
                ubicacion_id=ubi.id,
                dia_semana=1,
                hora_inicio_min=8 * 60,
                hora_fin_min=10 * 60,
                hora_texto_raw="08:00-10:00",
                session_fingerprint="ux-test-ses-1",
                fecha_inicio=today - timedelta(days=10),
                fecha_fin=today + timedelta(days=30),
            )
            session.add(ses_mat)
            session.flush()

            # Sin horario matriculado: solo opción "Sin asignatura (personal)"
            session.commit()
            container.tasks_vm.refresh()
            assert [s["id"] for s in container.tasks_vm.subjectsCatalog] == [-1]

            horario = HorarioORM(
                usuario_id=usuario.id,
                periodo_id=periodo.id,
                nombre="Horario Matriculado UX",
                tipo_estado="matriculado",
            )
            session.add(horario)
            session.flush()
            ver = VersionHorarioORM(horario_id=horario.id, numero_version=1)
            session.add(ver)
            session.flush()
            session.add(VersionHorarioGrupoORM(version_horario_id=ver.id, grupo_id=g_mat.id))
            horario.version_activa_id = ver.id
            ses_id = ses_mat.id
            session.commit()

        # 3. Tasks solo muestra asignaturas del horario MATRICULADO
        container.tasks_vm.refresh()
        enrolled_subjects = [s for s in container.tasks_vm.subjectsCatalog if s["id"] != -1]
        assert len(enrolled_subjects) == 1
        assert "IS101" in str(enrolled_subjects[0]["label"])

        # 4. Generación de horario bloqueada mientras semestre siga vigente
        container.planner_builder_vm.refreshCatalog()
        assert container.planner_builder_vm.isGenerationLocked is True
        assert "Mi horario" in container.planner_builder_vm.generationLockMessage

        # 5. Al vencer fecha_fin del semestre, la generación se desbloquea automáticamente
        with container.session_factory() as session:
            ses_row = session.get(SesionClaseORM, ses_id)
            assert ses_row is not None
            ses_row.fecha_fin = today - timedelta(days=1)
            session.commit()

        container.planner_builder_vm.refreshCatalog()
        assert container.planner_builder_vm.isGenerationLocked is False
        assert container.planner_builder_vm.generationLockMessage == ""

        # 6. AppRouter recuerda la sub-pestana activa al cambiar de modulo
        assert container.router.getSubTab("planner") == 0
        container.router.setSubTab("planner", 2)
        container.router.navigate("tasks")
        container.router.navigate("planner")
        assert container.router.getSubTab("planner") == 2

        # 7. LoadBalancer nunca programa sesiones antes de la hora actual del dia de hoy
        from datetime import datetime
        from zoneinfo import ZoneInfo

        from nexora.application.use_cases.calendar.query_calendar_availability import (
            build_availability_engine,
        )
        from nexora.domain.services.load_balancer import LoadBalancer

        tz = ZoneInfo("America/Bogota")
        # Simulamos que hoy es lunes 2026-12-07 a las 14:12
        ref_now = datetime(2026, 12, 7, 14, 12, tzinfo=tz)
        avail = build_availability_engine(build_daily_load_settings_snapshot(container.config))
        bal = LoadBalancer(avail, timezone_name="America/Bogota").propose_work_sessions(
            total_minutes_needed=90,
            start_day=ref_now.date(),
            end_day=ref_now.date() + timedelta(days=2),
            existing_occurrences=(),
            min_start_datetime_local=ref_now,
        )
        assert bal.proposals
        for prop in bal.proposals:
            assert prop.inicio_local >= ref_now, (
                f"Sesion agendada en el pasado: {prop.inicio_local} < {ref_now}"
            )

        # 8. Compactacion automatica: actividad de 240 min (3 jornadas plantilla) con solo 2 bloques disponibles
        #    no deja ninguna jornada sin horario y preserva todas las instrucciones
        act_240 = container.manage_activities_uc.create_activity(
            CreateActivityCommand(
                nombre="Taller de Estadística",
                objetivos="Desarrollar 20 ejercicios de probabilidad, normal, Poisson y Bayes",
                categoria=TaskCategory.TALLER,
                prioridad=TaskPriority.NORMAL,
                fecha_entrega=date(2026, 12, 9),
                tiempo_estimado_min=240,
            )
        )
        assert act_240.id is not None
        gen_compact = container.generate_plan_uc.execute(
            GeneratePlanCommand(
                actividad_id=act_240.id,
                daily_load=build_daily_load_settings_snapshot(container.config),
                margin_table=build_margin_policy_table(container.config),
                reference_today=date(2026, 12, 9),
            )
        )
        assert len(gen_compact.version.jornadas) >= 1
        assert all(len(j.sesiones) >= 1 for j in gen_compact.version.jornadas)
        assert all(j.fecha_sugerida is not None for j in gen_compact.version.jornadas)
        # A3-01: la compactacion conserva el 100% del esfuerzo estimado (240 min) sin perder minutos no programados
        assert gen_compact.esfuerzo_estimado_min == 240
        assert gen_compact.esfuerzo_programado_min + gen_compact.esfuerzo_sin_horario_min == 240
        assert sum(j.duracion_estimada_min for j in gen_compact.version.jornadas) == 240
        for j in gen_compact.version.jornadas:
            assert j.duracion_estimada_min >= sum(s.duracion_min for s in j.sesiones)
        total_ins_preserved = sum(len(j.instrucciones) for j in gen_compact.version.jornadas)
        assert total_ins_preserved >= 6
    finally:
        container.shutdown()
