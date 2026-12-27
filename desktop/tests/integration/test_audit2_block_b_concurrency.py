"""Pruebas de regresion Bloque B (Auditoria 2): HALLAZGO-02, HALLAZGO-06 y HALLAZGO-07."""

from __future__ import annotations

import copy
import threading
from pathlib import Path

from PySide6.QtCore import QThread

from nexora.application.dto.planner_dto import (
    ImportOfferCommand,
    ResolveReconciliationAmbiguityCommand,
    RunHistoricalMatchCommand,
)
from nexora.application.services.event_bus import DomainEvent, EventBus
from nexora.bootstrap import build_app_container
from nexora.domain.entities.academic import compute_session_fingerprint
from nexora.domain.enums.domain_enums import ReconciliationStatus
from nexora.infrastructure.pdf.academusoft_parser import AcademusoftParser
from nexora.infrastructure.persistence.repositories.academic_repo import AcademicRepository
from nexora.infrastructure.persistence.repositories.schedule_repo import ScheduleRepository
from nexora.presentation.qt_event_bridge import QtEventBusBridge

FIXTURES_DIR = Path(__file__).resolve().parents[1] / "fixtures" / "pdfs"


def test_hallazgo_02_qt_event_bridge_dispatches_worker_events_on_gui_thread(qtbot) -> None:  # type: ignore[no-untyped-def]
    """HALLAZGO-02: eventos publicados desde hilos secundarios se ejecutan siempre en el hilo GUI."""
    main_tid = threading.get_ident()
    main_qthread = QThread.currentThread()
    bus = EventBus()
    bridge = QtEventBusBridge(bus)

    received: list[tuple[int, int, bool]] = []

    def _on_event(evt: DomainEvent) -> None:
        received.append(
            (
                int(evt.payload["seq"]),
                threading.get_ident(),
                QThread.currentThread() == main_qthread,
            )
        )

    bridge.subscribe("test.bg_burst", _on_event)

    def _worker() -> None:
        for i in range(10):
            bus.publish(DomainEvent(name="test.bg_burst", payload={"seq": i}))

    t = threading.Thread(target=_worker)
    t.start()
    t.join(timeout=5.0)

    qtbot.waitUntil(lambda: len(received) == 10, timeout=5000)
    assert [r[0] for r in received] == list(range(10))
    assert all(tid == main_tid for _, tid, _ in received)
    assert all(same_qt for _, _, same_qt in received)

    bridge.close()
    # Tras close() no debe despachar nuevos eventos
    bus.publish(DomainEvent(name="test.bg_burst", payload={"seq": 99}))
    qtbot.wait(50)
    assert len(received) == 10


def test_hallazgo_02_worker_pool_import_refreshes_builder_on_gui_thread(
    qtbot, tmp_path: Path  # type: ignore[no-untyped-def]
) -> None:
    """HALLAZGO-02 integracion real: importPdf() en WorkerPool refresca PlannerBuilderViewModel en hilo GUI."""
    main_tid = threading.get_ident()
    container = build_app_container(
        config_dir_override=tmp_path / "cfg",
        data_dir_override=tmp_path / "data",
    )
    try:
        callback_tids: list[int] = []
        orig_handler = container.planner_builder_vm._on_offer_event

        def _spy_handler(evt: DomainEvent) -> None:
            callback_tids.append(threading.get_ident())
            orig_handler(evt)

        container.qt_event_bridge.unsubscribe("planner.offer_imported", orig_handler)
        container.qt_event_bridge.subscribe("planner.offer_imported", _spy_handler)

        container.planner_import_vm.importPdf(
            str(FIXTURES_DIR / "Consultar-Horario_2027-1.pdf"),
            True,
        )
        qtbot.waitUntil(lambda: len(callback_tids) >= 1 and not container.planner_import_vm.busy, timeout=20000)
        assert callback_tids == [main_tid]
        assert container.planner_builder_vm.activePeriodCode == "2027-1"
    finally:
        container.shutdown()


def test_hallazgo_06_ambiguous_reconciliation_excluded_until_resolved_without_duplicates(
    tmp_path: Path,
) -> None:
    """HALLAZGO-06: sesiones pendiente_revision no entran duplicadas a HiGHS y se resuelven limpiamente."""
    container = build_app_container(
        config_dir_override=tmp_path / "cfg",
        data_dir_override=tmp_path / "data",
    )
    try:
        base_doc = AcademusoftParser().extract_academusoft_offer(
            FIXTURES_DIR / "Consultar-Horario_2027-1.pdf"
        )
        with container.create_uow() as uow:
            s1 = AcademicRepository(uow.session).ingest_offer(
                base_doc, es_objetivo=True, es_historico=False
            )
            uow.commit()
            p271 = s1.periodo_id
            groups = AcademicRepository(uow.session).list_period_groups_detailed(p271)
            multi_grp = next(g for g in groups if len(g["sesiones"]) >= 2)
            multi_grp_id = int(multi_grp["id"])
            subj_code = str(multi_grp["asignatura_codigo"])
            canon_code = str(multi_grp["codigo_canonico"])
            original_session_count = len(multi_grp["sesiones"])

        # Mutar simultaneamente horario y aula de todas las sesiones del grupo -> Etapa 3 ambigua
        doc_v2 = copy.deepcopy(base_doc)
        doc_v2.sha256 = "d" * 64
        for subj in doc_v2.subjects:
            if subj.codigo != subj_code:
                continue
            for card in subj.sessions:
                if card.codigo_canonico != canon_code:
                    continue
                card.hora_inicio_min = 1200
                card.hora_fin_min = 1320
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

        with container.create_uow() as uow:
            s2 = AcademicRepository(uow.session).ingest_offer(
                doc_v2, es_objetivo=True, es_historico=False
            )
            uow.commit()
            assert s2.sesiones_ambiguas >= 2

        # 1. Las sesiones entrantes deben estar en staging (activa=False) y el grupo excluido de HiGHS
        with container.create_uow() as uow:
            ac_repo = AcademicRepository(uow.session)
            ambigs = ac_repo.list_ambiguous_reconciliations(p271)
            assert any(a["grupo_id"] == multi_grp_id for a in ambigs)
            entry = next(a for a in ambigs if a["grupo_id"] == multi_grp_id)
            assert len(entry["sesiones_previas"]) == original_session_count
            assert len(entry["sesiones_entrantes"]) == original_session_count
            assert all(s["activa_en_ultima_oferta"] is True for s in entry["sesiones_previas"])
            assert all(s["activa_en_ultima_oferta"] is False for s in entry["sesiones_entrantes"])

            # Politica segura: el generador NO carga el grupo ambiguo hasta su resolucion
            cands = ScheduleRepository(uow.session).load_candidate_groups(p271, [subj_code])
            assert all(g.grupo_id != multi_grp_id for g in cands)

        # 2. PlannerImportViewModel expone la ambiguedad y la resuelve con adopt_incoming
        imp_vm = container.planner_import_vm
        imp_vm.refreshAll()
        assert imp_vm.pendingAmbiguitiesCount >= 1
        imp_vm.resolveAmbiguity(multi_grp_id, "adopt_incoming")
        assert imp_vm.pendingAmbiguitiesCount == 0

        # 3. Verificar trazabilidad (previas archivadas, no borradas) y grupo rehabilitado sin duplicados
        with container.create_uow() as uow:
            ac_repo = AcademicRepository(uow.session)
            assert ac_repo.list_ambiguous_reconciliations(p271) == []
            all_grps = ac_repo.list_period_groups_detailed(p271)
            resolved_g = next(g for g in all_grps if g["id"] == multi_grp_id)
            active_ses = [s for s in resolved_g["sesiones"] if s["activa_en_ultima_oferta"]]
            archived_ses = [
                s
                for s in resolved_g["sesiones"]
                if s["reconciliacion_estado"] == ReconciliationStatus.AUSENTE_EN_ULTIMA_OFERTA.value
            ]
            assert len(active_ses) == original_session_count
            assert all(s["ubicacion_canonica"] == "999-AULA-NUEVA" for s in active_ses)
            assert len(archived_ses) == original_session_count

            # El generador ahora si incluye el grupo resuelto con el numero exacto de sesiones
            cands_after = ScheduleRepository(uow.session).load_candidate_groups(p271, [subj_code])
            rehabilitated = next(g for g in cands_after if g.grupo_id == multi_grp_id)
            assert len(rehabilitated.sesiones) == original_session_count

        # 4. Probar tambien resolucion keep_existing via caso de uso directo
        with container.create_uow() as uow:
            # Re-importar base_doc (vuelve a discrepar -> nueva ambiguedad) y elegir keep_existing
            doc_v3 = copy.deepcopy(base_doc)
            doc_v3.sha256 = "e" * 64
            AcademicRepository(uow.session).ingest_offer(
                doc_v3, es_objetivo=True, es_historico=False
            )
            uow.commit()
        res_keep = container.resolve_ambiguity_uc.execute(
            ResolveReconciliationAmbiguityCommand(
                grupo_id=multi_grp_id,
                resolution="keep_existing",
            )
        )
        assert res_keep["resolution"] == "keep_existing"
        assert res_keep["sesiones_activadas"] == original_session_count
    finally:
        container.shutdown()


def test_hallazgo_07_match_validation_and_teacher_override_propagate_to_builder(
    tmp_path: Path,
) -> None:
    """HALLAZGO-07: validar/rechazar/cambiar docente historico actualiza PlannerBuilderViewModel."""
    container = build_app_container(
        config_dir_override=tmp_path / "cfg",
        data_dir_override=tmp_path / "data",
    )
    try:
        container.import_offer_uc.execute(
            ImportOfferCommand(
                FIXTURES_DIR / "Consultar-Horario_2026-2.pdf",
                es_objetivo=False,
                es_historico=True,
            )
        )
        r271 = container.import_offer_uc.execute(
            ImportOfferCommand(
                FIXTURES_DIR / "Consultar-Horario_2027-1.pdf",
                es_objetivo=True,
                es_historico=False,
            )
        )
        container.historical_match_uc.execute(
            RunHistoricalMatchCommand(target_periodo_id=r271.periodo_id)
        )

        imp_vm = container.planner_import_vm
        b_vm = container.planner_builder_vm
        imp_vm.refreshAll()
        b_vm.setActivePeriod(r271.periodo_id)

        # Seleccionar un match de asignatura academica con docente inferido unico en ese grupo
        with container.create_uow() as uow:
            matches = AcademicRepository(uow.session).list_historical_matches(r271.periodo_id)
        sample = next(
            m
            for m in matches
            if m["asignatura_codigo"] not in {"UPC08", "UPC09"}
            and m["docente_sugerido_nombre"]
        )
        match_id = int(sample["id"])
        subj_code = str(sample["asignatura_codigo"])

        # 1. Cambiar docente desde PlannerImportViewModel -> debe propagarse inmediatamente a PlannerBuilderViewModel
        imp_vm.changeMatchTeacher(match_id, "DOCENTE PERSONALIZADO AUDIT", "99887766")

        b_vm.toggleSubject(subj_code)
        cards = b_vm.selectedSubjectCards
        assert len(cards) == 1
        teacher_names = {t["nombre"] for t in cards[0]["teachers"]}
        assert "DOCENTE PERSONALIZADO AUDIT" in teacher_names

        # Verificar que nunca se marca como oficial confirmada
        with container.create_uow() as uow:
            reloaded = AcademicRepository(uow.session).list_historical_matches(r271.periodo_id)
            m_row = next(m for m in reloaded if m["id"] == match_id)
            assert m_row["estado_validacion"] == "confirmada"
            assert m_row["es_confirmado_oficial"] is False

        # 2. Seleccionar ese docente en el builder y luego rechazar la sugerencia -> debe limpiarse la preferencia obsoleta
        b_vm.setTeacherPreference(subj_code, "99887766", "DOCENTE PERSONALIZADO AUDIT", "preferido")
        assert b_vm.selectedSubjectCards[0]["preferred_level"] == "preferido"

        imp_vm.validateMatch(match_id, "rechazada")
        cards_after = b_vm.selectedSubjectCards
        assert "DOCENTE PERSONALIZADO AUDIT" not in {t["nombre"] for t in cards_after[0]["teachers"]}
        assert cards_after[0]["preferred_level"] == "indiferente"
    finally:
        container.shutdown()
