"""Pruebas de integracion Fase 1: reconciliacion multi-etapa (4 etapas) y motor historico real."""

from __future__ import annotations

import copy
from pathlib import Path

from nexora.application.dto.planner_dto import (
    ImportOfferCommand,
    RunHistoricalMatchCommand,
    ValidateHistoricalMatchCommand,
)
from nexora.application.services.event_bus import EventBus
from nexora.application.services.historical_matcher_service import HistoricalMatcherService
from nexora.application.use_cases.planner.import_academic_offer import ImportAcademicOfferUseCase
from nexora.application.use_cases.planner.run_historical_matching import (
    RunHistoricalMatchingUseCase,
)
from nexora.application.use_cases.planner.validate_historical_match import (
    ValidateHistoricalMatchUseCase,
)
from nexora.domain.entities.academic import compute_session_fingerprint
from nexora.domain.enums.domain_enums import (
    ConfidenceLevel,
    LocationZone,
    ReconciliationStatus,
    ValidationStatus,
)
from nexora.infrastructure.pdf.academusoft_parser import AcademusoftParser
from nexora.infrastructure.persistence.database.engine import (
    checkpoint_and_dispose,
    create_session_factory,
    create_sqlite_engine,
    run_safe_migrations,
)
from nexora.infrastructure.persistence.repositories.academic_repo import AcademicRepository
from nexora.infrastructure.persistence.repositories.uow import SqlAlchemyUnitOfWork

FIXTURES_DIR = Path(__file__).resolve().parents[1] / "fixtures" / "pdfs"


def _make_uow_factory(tmp_path: Path):  # type: ignore[no-untyped-def]
    db_path = tmp_path / "data" / "nexora.db"
    backups_dir = tmp_path / "backups"
    run_safe_migrations(db_path, backups_dir)
    engine = create_sqlite_engine(db_path)
    factory = create_session_factory(engine)
    return engine, lambda: SqlAlchemyUnitOfWork(factory)


def test_historical_matching_end_to_end_on_four_real_pdfs(tmp_path: Path) -> None:
    """Valida enriquecimiento de docentes, 9 grupos UPC09 (2026-2 / BELLAS_ARTES), deportes UPC08 y no-oficialidad."""
    engine, uow_factory = _make_uow_factory(tmp_path)
    parser = AcademusoftParser()
    bus = EventBus()
    import_uc = ImportAcademicOfferUseCase(parser, uow_factory, bus)
    match_uc = RunHistoricalMatchingUseCase(HistoricalMatcherService(), uow_factory, bus)
    validate_uc = ValidateHistoricalMatchUseCase(uow_factory, bus)

    try:
        # 1. Importar 2025-2 primero (contiene cedulas sin nombre en su listado) y luego 2026-1 y 2026-2
        import_uc.execute(
            ImportOfferCommand(
                FIXTURES_DIR / "Consultar-Horario_2025-2.pdf",
                es_objetivo=False,
                es_historico=True,
            )
        )
        import_uc.execute(
            ImportOfferCommand(
                FIXTURES_DIR / "Consultar-Horario_2026-1.pdf",
                es_objetivo=False,
                es_historico=True,
            )
        )
        res_262 = import_uc.execute(
            ImportOfferCommand(
                FIXTURES_DIR / "Consultar-Horario_2026-2.pdf",
                es_objetivo=False,
                es_historico=True,
            )
        )
        # Enriquecimiento cruzado de docentes faltantes del listado de 2025-2
        assert res_262.docentes_enriquecidos >= 0

        res_271 = import_uc.execute(
            ImportOfferCommand(
                FIXTURES_DIR / "Consultar-Horario_2027-1.pdf",
                es_objetivo=True,
                es_historico=False,
            )
        )
        assert res_271.asignaturas_procesadas == 29

        # Verificar enriquecimiento cruzado de cedulas conocidas (ej. 91290987, 12646751)
        with uow_factory() as uow:
            teachers = {t["identificacion"]: t for t in AcademicRepository(uow.session).list_all_teachers()}
            assert teachers["91290987"]["nombre_completo"] is not None
            assert teachers["12646751"]["nombre_completo"] is not None

        # 2. Ejecutar comparacion historica multifactorial sobre 2027-1
        match_res = match_uc.execute(RunHistoricalMatchCommand(target_periodo_id=res_271.periodo_id))
        assert match_res.historical_periods_used == 3
        assert match_res.total_matches > 100
        assert match_res.alta_count > 0

        with uow_factory() as uow:
            repo = AcademicRepository(uow.session)
            matches = repo.list_historical_matches(res_271.periodo_id)

        # Regla estricta: ninguna inferencia se etiqueta como oficial confirmada
        assert all(m["es_confirmado_oficial"] is False for m in matches)

        # Criterio de aceptacion Fase 1: los 9 grupos de UPC09 de 2027-1 muestran inferencia
        # con origen 2026-2 y zona BELLAS_ARTES
        upc09_matches = [m for m in matches if m["asignatura_codigo"] == "UPC09"]
        upc09_groups_matched = {m["grupo_objetivo_codigo"] for m in upc09_matches}
        assert len(upc09_groups_matched) == 9
        for grp_code in upc09_groups_matched:
            grp_ms = [m for m in upc09_matches if m["grupo_objetivo_codigo"] == grp_code]
            assert any(
                m["periodo_origen"] == "2026-2"
                and m["zona_sugerida"] == LocationZone.BELLAS_ARTES.value
                for m in grp_ms
            ), f"UPC09 {grp_code} no infirio 2026-2 / BELLAS_ARTES: {grp_ms}"

        # UPC08 recupera disciplinas deportivas desde historicos
        upc08_matches = [m for m in matches if m["asignatura_codigo"] == "UPC08"]
        upc08_disciplines = {
            m["disciplina_sugerida"] for m in upc08_matches if m["disciplina_sugerida"]
        }
        assert len(upc08_disciplines) >= 3

        # 3. Validar manualmente una inferencia y confirmar que sobrevive a una re-ejecucion
        sample_match = upc09_matches[0]
        validate_uc.execute(
            ValidateHistoricalMatchCommand(
                match_id=int(sample_match["id"]),
                status=ValidationStatus.CONFIRMADA,
            )
        )
        match_uc.execute(RunHistoricalMatchCommand(target_periodo_id=res_271.periodo_id))
        with uow_factory() as uow:
            reloaded = AcademicRepository(uow.session).list_historical_matches(res_271.periodo_id)
            confirmed = [
                m
                for m in reloaded
                if m["grupo_objetivo_id"] == sample_match["grupo_objetivo_id"]
                and m["estado_validacion"] == ValidationStatus.CONFIRMADA.value
            ]
            assert len(confirmed) == 1
            assert confirmed[0]["es_confirmado_oficial"] is False
    finally:
        checkpoint_and_dispose(engine)


def test_reimport_reconciliation_four_stages_preserves_manual_overrides_and_flags_ambiguity(
    tmp_path: Path,
) -> None:
    """Comprueba las 4 etapas de re-importacion sobre 2027-1 sin duplicar ni borrar datos validos."""
    engine, uow_factory = _make_uow_factory(tmp_path)
    parser = AcademusoftParser()
    base_doc = parser.extract_academusoft_offer(FIXTURES_DIR / "Consultar-Horario_2027-1.pdf")

    try:
        # 1. Importacion inicial de 2027-1
        with uow_factory() as uow:
            repo = AcademicRepository(uow.session)
            s1 = repo.ingest_offer(base_doc, es_objetivo=True, es_historico=False)
            uow.commit()
            assert s1.es_reimportacion is False
            periodo_id = s1.periodo_id

        # 2. Re-importacion identica -> 100% Etapa 1 exactas, 0 duplicados
        with uow_factory() as uow:
            repo = AcademicRepository(uow.session)
            s_idemp = repo.ingest_offer(base_doc, es_objetivo=True, es_historico=False)
            uow.commit()
            assert s_idemp.es_reimportacion is True
            assert s_idemp.sesiones_exactas == s1.sesiones_totales
            assert s_idemp.sesiones_nuevas == 0
            assert s_idemp.sesiones_ausentes == 0

        # 3. Aplicar override manual en la primera sesion del primer grupo y localizar casos de prueba
        with uow_factory() as uow:
            repo = AcademicRepository(uow.session)
            groups = repo.list_period_groups_detailed(periodo_id)
            override_grp = groups[0]
            override_ses_id = int(override_grp["sesiones"][0]["id"])
            repo.apply_manual_session_override(
                override_ses_id,
                location_name="305-CUSTOM-MANUAL",
                teacher_identifications=["88888888"],
            )
            # Buscar un grupo con 1 sesion para cambio estructural (Etapa 2)
            struct_grp = next(
                g for g in groups[1:] if len(g["sesiones"]) == 1 and g["asignatura_codigo"] == "UPC09"
            )
            struct_ses_id = int(struct_grp["sesiones"][0]["id"])
            # Buscar un grupo con >=2 sesiones en distintos dias para simular cambio ambiguo en un mismo dia
            multi_grp = next(g for g in groups[1:] if len(g["sesiones"]) >= 2 and g["id"] != struct_grp["id"])
            uow.commit()

        # 4. Construir documento v2 mutado simulando publicacion definitiva de 2027-1
        doc_v2 = copy.deepcopy(base_doc)
        doc_v2.sha256 = "b" * 64

        for subj in doc_v2.subjects:
            for card in subj.sessions:
                # 4a. En el grupo con override manual: la oferta trae un docente nuevo -> debe respetarse override
                if (
                    subj.codigo == override_grp["asignatura_codigo"]
                    and card.codigo_canonico == override_grp["codigo_canonico"]
                ):
                    card.teacher_identifications = ["12345678"]
                    card.tiene_ndoc = False

                # 4b. En el grupo estructural (UPC09): NREF -> 11-BELLAS ARTES + docente real (Etapa 2)
                if (
                    subj.codigo == struct_grp["asignatura_codigo"]
                    and card.codigo_canonico == struct_grp["codigo_canonico"]
                ):
                    card.raw_location = "11-BELLAS ARTES"
                    card.canonical_location = "11-BELLAS ARTES"
                    card.zona_sede = LocationZone.BELLAS_ARTES
                    card.es_nref = False
                    card.teacher_identifications = ["77010873"]
                    card.tiene_ndoc = False
                    card.session_fingerprint = compute_session_fingerprint(
                        dia_semana=card.day_of_week,
                        hora_inicio_min=card.hora_inicio_min,
                        hora_fin_min=card.hora_fin_min,
                        ubicacion_canonica=card.canonical_location,
                        fecha_inicio=card.fecha_inicio,
                        fecha_fin=card.fecha_fin,
                    )

                # 4c. En multi_grp: cambiar simultaneamente horario Y aula de todas sus sesiones -> Etapa 3 ambigua
                if (
                    subj.codigo == multi_grp["asignatura_codigo"]
                    and card.codigo_canonico == multi_grp["codigo_canonico"]
                ):
                    card.hora_inicio_min = 1200  # 20:00
                    card.hora_fin_min = 1320  # 22:00
                    card.hora_texto_raw = "20:00 - 21:59"
                    card.raw_location = "999-AULA-NUEVA"
                    card.canonical_location = "999-AULA-NUEVA"
                    card.es_nref = False
                    card.session_fingerprint = compute_session_fingerprint(
                        dia_semana=card.day_of_week,
                        hora_inicio_min=card.hora_inicio_min,
                        hora_fin_min=card.hora_fin_min,
                        ubicacion_canonica=card.canonical_location,
                        fecha_inicio=card.fecha_inicio,
                        fecha_fin=card.fecha_fin,
                    )

        # 4d. Eliminar la ultima asignatura del documento v2 -> Etapa 4 baja logica (sin borrado fisico)
        removed_subj_code = doc_v2.subjects[-1].codigo
        doc_v2.subjects = doc_v2.subjects[:-1]

        with uow_factory() as uow:
            repo = AcademicRepository(uow.session)
            s2 = repo.ingest_offer(doc_v2, es_objetivo=True, es_historico=False)
            uow.commit()

        assert s2.es_reimportacion is True
        assert s2.sesiones_estructurales >= 1
        assert s2.sesiones_ambiguas >= 2
        assert s2.sesiones_ausentes >= 1
        assert any(w.code == "AMBIGUOUS_RECONCILIATION" for w in s2.advertencias)

        with uow_factory() as uow:
            groups_after = AcademicRepository(uow.session).list_period_groups_detailed(periodo_id)
            by_key = {(g["asignatura_codigo"], g["codigo_canonico"]): g for g in groups_after}

            # Verificar preservacion de override manual
            ov_ses = next(
                s
                for s in by_key[(override_grp["asignatura_codigo"], override_grp["codigo_canonico"])]["sesiones"]
                if s["id"] == override_ses_id
            )
            assert ov_ses["es_override_manual"] is True
            assert ov_ses["ubicacion_canonica"] == "305-CUSTOM-MANUAL"
            assert [d["identificacion"] for d in ov_ses["docentes"]] == ["88888888"]

            # Verificar actualizacion in-place preservando ID de sesion (Etapa 2)
            st_ses = next(
                s
                for s in by_key[(struct_grp["asignatura_codigo"], struct_grp["codigo_canonico"])]["sesiones"]
                if s["id"] == struct_ses_id
            )
            assert st_ses["ubicacion_canonica"] == "11-BELLAS ARTES"
            assert [d["identificacion"] for d in st_ses["docentes"]] == ["77010873"]

            # Verificar marcado de ambiguedad (Etapa 3)
            mg_sessions = by_key[(multi_grp["asignatura_codigo"], multi_grp["codigo_canonico"])]["sesiones"]
            assert any(
                s["reconciliacion_estado"] == ReconciliationStatus.PENDIENTE_REVISION.value
                for s in mg_sessions
            )

            # Verificar baja logica segura sin borrado fisico (Etapa 4)
            removed_groups = [g for g in groups_after if g["asignatura_codigo"] == removed_subj_code]
            assert len(removed_groups) > 0
            assert all(g["activo_en_ultima_oferta"] is False for g in removed_groups)
    finally:
        checkpoint_and_dispose(engine)


def test_historical_matcher_detects_conflictiva_level_on_teacher_rotation() -> None:
    """Verifica explicitamente que dos docentes distintos con puntajes altos producen nivel CONFLICTIVA."""
    matcher = HistoricalMatcherService()
    target = [
        {
            "id": 100,
            "asignatura_codigo": "SS463",
            "asignatura_nombre": "BASE DE DATOS",
            "es_especial_upc": False,
            "numero_grupo": "01",
            "etiqueta_sede": "CAMPUS",
            "codigo_canonico": "01-CAMPUS",
            "sesiones": [
                {
                    "dia_semana": 1,
                    "hora_inicio_min": 480,
                    "hora_fin_min": 600,
                    "ubicacion_id": 1,
                    "ubicacion_canonica": "302-INFORMATICA",
                    "zona_sede": "CAMPUS_PRINCIPAL",
                    "es_nref": False,
                    "activa_en_ultima_oferta": True,
                    "docentes": [],
                }
            ],
        }
    ]
    historical = [
        {
            "id": 201,
            "periodo_codigo": "2026-2",
            "periodo_anio": 2026,
            "periodo_semestre": 2,
            "asignatura_codigo": "SS463",
            "asignatura_nombre": "BASE DE DATOS",
            "numero_grupo": "01",
            "etiqueta_sede": "CAMPUS",
            "codigo_canonico": "01-CAMPUS",
            "disciplina_detectada": None,
            "sesiones": [
                {
                    "dia_semana": 1,
                    "hora_inicio_min": 480,
                    "hora_fin_min": 600,
                    "ubicacion_id": 1,
                    "ubicacion_canonica": "302-INFORMATICA",
                    "zona_sede": "CAMPUS_PRINCIPAL",
                    "es_nref": False,
                    "activa_en_ultima_oferta": True,
                    "docentes": [{"id": 10, "identificacion": "11111111", "nombre_completo": "DOCENTE A"}],
                }
            ],
        },
        {
            "id": 202,
            "periodo_codigo": "2026-1",
            "periodo_anio": 2026,
            "periodo_semestre": 1,
            "asignatura_codigo": "SS463",
            "asignatura_nombre": "BASE DE DATOS",
            "numero_grupo": "01",
            "etiqueta_sede": "CAMPUS",
            "codigo_canonico": "01-CAMPUS",
            "disciplina_detectada": None,
            "sesiones": [
                {
                    "dia_semana": 1,
                    "hora_inicio_min": 480,
                    "hora_fin_min": 600,
                    "ubicacion_id": 1,
                    "ubicacion_canonica": "302-INFORMATICA",
                    "zona_sede": "CAMPUS_PRINCIPAL",
                    "es_nref": False,
                    "activa_en_ultima_oferta": True,
                    "docentes": [{"id": 20, "identificacion": "22222222", "nombre_completo": "DOCENTE B"}],
                }
            ],
        },
    ]
    matches = matcher.compute_matches(target_groups=target, historical_groups=historical)
    assert len(matches) == 2
    assert all(m.nivel_confianza == ConfidenceLevel.CONFLICTIVA for m in matches)
    assert {m.docente_sugerido_nombre for m in matches} == {"DOCENTE A", "DOCENTE B"}


def test_delete_imported_period_cascades_cleanly_including_saved_schedules(
    tmp_path: Path,
) -> None:
    """Eliminar una importacion (historica u objetivo con horarios) limpia todas las dependencias sin romper FKs."""
    from sqlalchemy import text

    from nexora.application.dto.planner_dto import DeleteAcademicPeriodCommand
    from nexora.application.services.event_bus import EventBus
    from nexora.application.use_cases.planner.delete_academic_period import (
        PERIOD_DELETED_EVENT,
        SCHEDULE_UPDATED_EVENT,
        DeleteAcademicPeriodUseCase,
    )
    from nexora.domain.enums.domain_enums import (
        FeasibilityStatus,
        ScheduleStatus,
        SolverTerminationStatus,
    )
    from nexora.infrastructure.persistence.database.engine import verify_sqlite_integrity
    from nexora.infrastructure.persistence.database.orm_models import (
        AsignaturaORM,
        GrupoORM,
        PeriodoAcademicoORM,
        UsuarioORM,
    )
    from nexora.infrastructure.persistence.repositories.schedule_repo import ScheduleRepository

    db_path = tmp_path / "data" / "nexora.db"
    engine, uow_factory = _make_uow_factory(tmp_path)
    events: list[str] = []
    bus = EventBus()
    bus.subscribe(PERIOD_DELETED_EVENT, lambda e: events.append(e.name))
    bus.subscribe(SCHEDULE_UPDATED_EVENT, lambda e: events.append(e.name))
    uc = DeleteAcademicPeriodUseCase(uow_factory=uow_factory, event_bus=bus)

    try:
        with uow_factory() as uow:
            u = UsuarioORM(nombre="Estudiante", zona_horaria="America/Bogota")
            p_obj = PeriodoAcademicoORM(
                codigo="2027-1",
                anio=2027,
                semestre=1,
                programa="IS",
                pensum="P1",
                unidad_regional="VALLEDUPAR",
                es_objetivo=True,
                es_historico=False,
            )
            p_hist = PeriodoAcademicoORM(
                codigo="2026-2",
                anio=2026,
                semestre=2,
                programa="IS",
                pensum="P1",
                unidad_regional="VALLEDUPAR",
                es_objetivo=False,
                es_historico=True,
            )
            asig = AsignaturaORM(codigo="SS463", nombre="BASE DE DATOS", estado="ACTIVO")
            uow.session.add_all([u, p_obj, p_hist, asig])
            uow.session.flush()

            g_obj = GrupoORM(
                periodo_id=p_obj.id,
                asignatura_id=asig.id,
                numero_grupo="01",
                etiqueta_sede="CAMPUS",
                codigo_canonico="01-CAMPUS",
                categoria_grupo="CAMPUS",
                activo_en_ultima_oferta=True,
            )
            g_hist = GrupoORM(
                periodo_id=p_hist.id,
                asignatura_id=asig.id,
                numero_grupo="01",
                etiqueta_sede="CAMPUS",
                codigo_canonico="01-CAMPUS",
                categoria_grupo="CAMPUS",
                activo_en_ultima_oferta=True,
            )
            uow.session.add_all([g_obj, g_hist])
            uow.session.flush()

            sched_repo = ScheduleRepository(uow.session)
            sched_repo.create_schedule_with_version(
                periodo_id=p_obj.id,
                nombre="Horario 2027-1",
                tipo_estado=ScheduleStatus.PLANIFICADO,
                group_ids=[g_obj.id],
                overrides=None,
                termination_status=SolverTerminationStatus.OPTIMAL,
                feasibility_status=FeasibilityStatus.FEASIBLE_COMPLETE,
                is_proven_optimal=True,
                mip_relative_gap=0.0,
                puntaje_optimizacion=95.0,
                sacrificios=[],
                preferencias_usadas={},
                es_parcial=False,
            )
            uow.commit()
            obj_id = int(p_obj.id)
            hist_id = int(p_hist.id)

        # 1. Eliminar periodo historico sin afectar objetivo
        res_hist = uc.execute(DeleteAcademicPeriodCommand(periodo_id=hist_id))
        assert res_hist["codigo"] == "2026-2"
        assert res_hist["grupos_eliminados"] == 1
        assert res_hist["horarios_eliminados"] == 0
        assert events == [PERIOD_DELETED_EVENT]

        with uow_factory() as uow:
            remaining = AcademicRepository(uow.session).list_periods()
            assert [p["id"] for p in remaining] == [obj_id]

        # 2. Eliminar periodo objetivo con horario + version + version_horario_grupos (FK RESTRICT)
        events.clear()
        res_obj = uc.execute(DeleteAcademicPeriodCommand(periodo_id=obj_id))
        assert res_obj["codigo"] == "2027-1"
        assert res_obj["grupos_eliminados"] == 1
        assert res_obj["horarios_eliminados"] == 1
        assert events == [PERIOD_DELETED_EVENT, SCHEDULE_UPDATED_EVENT]

        with uow_factory() as uow:
            assert AcademicRepository(uow.session).list_periods() == []
            assert uow.session.execute(text("PRAGMA foreign_key_check;")).fetchall() == []
    finally:
        checkpoint_and_dispose(engine)

    verify_sqlite_integrity(db_path)
