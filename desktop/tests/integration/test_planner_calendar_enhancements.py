"""Pruebas integrales para los 6 casos de mejora de Planner y Calendario."""

from __future__ import annotations

import os
from datetime import date
from pathlib import Path

os.environ.setdefault("QT_QUICK_CONTROLS_STYLE", "Basic")

from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from nexora.application.dto.schedule_dto import (
    ExportSchedulePdfCommand,
    GenerateSchedulesCommand,
    ImportScheduleFromPdfCommand,
    SaveAlternativeAsScheduleCommand,
)
from nexora.bootstrap import build_app_container
from nexora.domain.entities.schedule import (
    ForbiddenTimeWindow,
    SchedulePreferences,
)
from nexora.domain.enums.domain_enums import ScheduleStatus
from nexora.presentation.viewmodels.calendar_vm import build_daily_load_settings_snapshot


def _seed_mini_period(container: object) -> tuple[int, dict[str, list[int]]]:
    """Siembra un periodo con 3 asignaturas y grupos controlados para pruebas deterministas."""
    from nexora.bootstrap import AppContainer

    assert isinstance(container, AppContainer)
    with container.create_uow() as uow:
        pid = uow.schedule_repo.ensure_period_for_schedule_import(
            periodo_codigo="2027-1",
            programa="INGENIERIA DE SISTEMAS",
        )
        # CALCULO (MT331): Prof. Ana tiene G01 (Lun 08-10) y G02 (Mar 10-12); Prof. Luis tiene G03 (Mie 14-16)
        g_mt1 = uow.schedule_repo.create_manual_group(
            periodo_id=pid,
            codigo="MT331",
            nombre="CALCULO MULTIVARIABLE",
            grupo_codigo="01-CAMPUS",
            session_details=[(1, 480, 600, "301-BLQ-A-CAMPUS", "1001001", "ANA PEREZ")],
        )
        g_mt2 = uow.schedule_repo.create_manual_group(
            periodo_id=pid,
            codigo="MT331",
            nombre="CALCULO MULTIVARIABLE",
            grupo_codigo="02-CAMPUS",
            session_details=[(2, 600, 720, "302-BLQ-A-CAMPUS", "1001001", "ANA PEREZ")],
        )
        g_mt3 = uow.schedule_repo.create_manual_group(
            periodo_id=pid,
            codigo="MT331",
            nombre="CALCULO MULTIVARIABLE",
            grupo_codigo="03-CAMPUS",
            session_details=[(3, 840, 960, "303-BLQ-A-CAMPUS", "2002002", "LUIS GOMEZ")],
        )
        # FISICA (FS400): G01 (Lun 08-10, choca con MT331 G01!) y G02 (Jue 08-10)
        g_fs1 = uow.schedule_repo.create_manual_group(
            periodo_id=pid,
            codigo="FS400",
            nombre="ELECTROMAGNETISMO",
            grupo_codigo="01-CAMPUS",
            session_details=[(1, 480, 600, "104-BLQ-C-CAMPUS", "3003003", "CARLOS RUIZ")],
        )
        g_fs2 = uow.schedule_repo.create_manual_group(
            periodo_id=pid,
            codigo="FS400",
            nombre="ELECTROMAGNETISMO",
            grupo_codigo="02-CAMPUS",
            session_details=[(4, 480, 600, "104-BLQ-C-CAMPUS", "4004004", "MARIA DIAZ")],
        )
        # ESTRUCTURA DE DATOS (SS301): solo 06:00-08:00 (para probar bloqueo 06:00-08:00)
        g_ss1 = uow.schedule_repo.create_manual_group(
            periodo_id=pid,
            codigo="SS301",
            nombre="ESTRUCTURA DE DATOS",
            grupo_codigo="08-CAMPUS",
            session_details=[(2, 360, 480, "402-SALA INTERNET", "5005005", "ADITH PEREZ")],
        )
        uow.commit()
    return pid, {
        "MT331": [g_mt1.grupo_id, g_mt2.grupo_id, g_mt3.grupo_id],
        "FS400": [g_fs1.grupo_id, g_fs2.grupo_id],
        "SS301": [g_ss1.grupo_id],
    }


def _build_synthetic_academusoft_student_pdf(out_path: Path) -> Path:
    """Construye un PDF de 2 paginas con estructura fiel a 'Horario Estudiante' de Academusoft 4.0."""
    doc = SimpleDocTemplate(str(out_path), pagesize=letter)
    styles = getSampleStyleSheet()
    story: list[object] = []

    story.append(Paragraph("Fecha del Reporte 10-12-2026 09:21:37   Académico - Academusoft 4.0", styles["Normal"]))
    story.append(Paragraph("Horario Estudiante", styles["Heading2"]))
    story.append(Paragraph("Programa Nombre del Estudiante Número de Documento", styles["Normal"]))
    story.append(Paragraph("INGENIERIA DE SISTEMAS ESTUDIANTE PRUEBA 1065605154", styles["Normal"]))
    story.append(Spacer(1, 6))
    story.append(Paragraph("Listado de Docentes", styles["Heading3"]))
    story.append(Paragraph("1065810371 DANIELA TELLEZ DIAZ", styles["Normal"]))
    story.append(Paragraph("49608569 HEIDYS MARIA STUMMO NAVARRO", styles["Normal"]))
    story.append(Spacer(1, 6))
    story.append(Paragraph("Horario - Materia", styles["Heading3"]))

    t1 = Table(
        [
            ["Materia", "Lunes", "Martes", "Miércoles", "Jueves", "Viernes", "Sábado", "Domingo"],
            [
                "FS400\nELECTROMAGNETISMO\nGrupo : 01-CAMPUS",
                "08:00-09:59\n304-BLQ B-CAMPUS\n1065810371",
                "08:00-09:59\nP1-02-CAMPUS LAB FIS\n1065810371",
                "",
                "08:00-09:59\n203-BLQ-H-CAMPUS\n1065810371",
                "",
                "",
                "",
            ],
        ],
        colWidths=[110, 62, 62, 55, 62, 62, 42, 42],
    )
    t1.setStyle(TableStyle([("FONTSIZE", (0, 0), (-1, -1), 7), ("VALIGN", (0, 0), (-1, -1), "TOP")]))
    story.append(t1)
    story.append(PageBreak())

    # Pagina 2: continuacion de la matriz sin encabezado repetido + tabla de materias sin matricular (debe ignorarse)
    t2 = Table(
        [
            [
                "SS303\nSEMILLERO DE INVESTIGACION\nGrupo : 06-CAMPUS",
                "",
                "",
                "",
                "",
                "16:00-17:59\n402-BLQ C-CAMPUS\n49608569",
                "",
                "",
            ],
        ],
        colWidths=[110, 62, 62, 55, 62, 62, 42, 42],
    )
    t2.setStyle(TableStyle([("FONTSIZE", (0, 0), (-1, -1), 7), ("VALIGN", (0, 0), (-1, -1), "TOP")]))
    story.append(t2)
    story.append(Spacer(1, 14))
    story.append(
        Paragraph("Listado de materias sin matricular, que presentan cruces para el estudiante.", styles["Heading3"])
    )
    t_un = Table(
        [
            ["Código", "Materia", "Grupo", "Día", "Hora", "Fecha de Inicio", "Fecha Fin"],
            ["UPC23", "CATEDRA DE LA PAZ", "09-VIRTUAL", "Jueves", "08:00-09:59", "03-08-2026", "15-12-2026"],
        ]
    )
    t_un.setStyle(TableStyle([("FONTSIZE", (0, 0), (-1, -1), 7), ("GRID", (0, 0), (-1, -1), 0.3, colors.grey)]))
    story.append(t_un)

    doc.build(story)  # type: ignore[arg-type]
    return out_path


def test_case1_dismiss_forbidden_window_warning_and_commit_in_my_schedule(tmp_path: Path) -> None:
    """Caso 1: permitir omitir conscientemente un aviso de bloqueo horario y guardar la nueva version."""
    container = build_app_container(
        config_dir_override=tmp_path / "cfg",
        data_dir_override=tmp_path / "data",
    )
    try:
        pid, groups = _seed_mini_period(container)
        # Generar horario inicial con bloqueo 06:00-08:00 (solo MT331) y guardarlo
        gen = container.generate_schedules_uc.execute(
            GenerateSchedulesCommand(
                preferences=SchedulePreferences(
                    periodo_id=pid,
                    asignaturas_codigos=["MT331"],
                    forbidden_windows=[ForbiddenTimeWindow(360, 480, None, "Sin 6-8am")],
                )
            )
        )
        assert gen.alternativas
        saved = container.save_schedule_uc.execute(
            SaveAlternativeAsScheduleCommand(
                periodo_id=pid,
                nombre="Plan Con Bloqueo 6-8",
                alternative=gen.alternativas[0],
                preferences_snapshot={
                    "forbidden_windows": [
                        {
                            "hora_inicio_min": 360,
                            "hora_fin_min": 480,
                            "dia_semana": None,
                            "etiqueta": "Sin 6-8am",
                        }
                    ]
                },
                tipo_estado=ScheduleStatus.PLANIFICADO,
            )
        )
        vm = container.my_schedule_vm
        vm.refreshAll()
        assert vm.selectedScheduleId == saved.horario.id

        # Agregar manualmente una asignatura a las 07:00-08:00 (toca bloqueo 06:00-08:00)
        vm.addManualSubjectToDraft(
            "EL901",
            "ELECTIVA TEMPRANA",
            "01",
            True,
            1,
            7,
            8,
            False,
            3,
            14,
            16,
            "PROF MANUAL",
            "AULA 101",
        )
        assert vm.hasDraftChanges is True
        assert len(vm.liveConflicts) == 1
        assert vm.liveConflicts[0]["tipo"] == "FRANJA_PROHIBIDA"
        assert "ELECTIVA TEMPRANA" in vm.liveConflicts[0]["mensaje"]
        assert vm.hasBlockingConflicts is True
        assert vm.canCommitDraft is False

        # Omitir el aviso conscientemente -> se habilita el guardado y se crea v2
        vm.dismissConflict(vm.liveConflicts[0]["key"])
        assert vm.hasBlockingConflicts is False
        assert vm.hasDismissedConflicts is True
        assert vm.canCommitDraft is True

        vm.commitDraftEdit("Acepto clase a las 7am")
        assert vm.hasDraftChanges is False
        assert vm.selectedVersionNumber == 2
        assert len(vm.detailedGroups) == 2
    finally:
        container.shutdown()


def test_case2_calendar_allows_previewing_any_saved_planned_schedule(tmp_path: Path) -> None:
    """Caso 2: Calendario permite proyectar cualquier horario PLANIFICADO sin alterar el Dashboard oficial."""
    container = build_app_container(
        config_dir_override=tmp_path / "cfg",
        data_dir_override=tmp_path / "data",
    )
    try:
        pid, _groups = _seed_mini_period(container)
        g1 = container.generate_schedules_uc.execute(
            GenerateSchedulesCommand(
                preferences=SchedulePreferences(periodo_id=pid, asignaturas_codigos=["MT331"])
            )
        )
        g2 = container.generate_schedules_uc.execute(
            GenerateSchedulesCommand(
                preferences=SchedulePreferences(periodo_id=pid, asignaturas_codigos=["SS301"])
            )
        )
        s1 = container.save_schedule_uc.execute(
            SaveAlternativeAsScheduleCommand(
                periodo_id=pid,
                nombre="Plan A Calculo",
                alternative=g1.alternativas[0],
                tipo_estado=ScheduleStatus.PLANIFICADO,
            )
        )
        s2 = container.save_schedule_uc.execute(
            SaveAlternativeAsScheduleCommand(
                periodo_id=pid,
                nombre="Plan B Estructura",
                alternative=g2.alternativas[0],
                tipo_estado=ScheduleStatus.PLANIFICADO,
            )
        )
        assert s1.horario.id is not None and s2.horario.id is not None

        cal_vm = container.calendar_vm
        cal_vm.refresh()
        # Por defecto muestra el ultimo guardado (Plan B Estructura)
        assert "Plan B Estructura" in cal_vm.activeScheduleBanner
        assert len(cal_vm.availableSchedules) == 3  # Auto + Plan B + Plan A

        # Cambiar a vista previa del Plan A Calculo desde Calendario
        cal_vm.selectScheduleForPreview(int(s1.horario.id))
        assert cal_vm.selectedPreviewScheduleId == int(s1.horario.id)
        assert "Vista previa: Plan A Calculo" in cal_vm.activeScheduleBanner

        # Verificar que query_range con override proyecta clases de MT331 (Plan A) y no SS301 (Plan B)
        settings = build_daily_load_settings_snapshot(container.config)
        snap_a = container.query_calendar_uc.query_range(
            date(2026, 12, 7),
            date(2026, 12, 13),
            settings,
            horario_id_override=int(s1.horario.id),
        )
        titles_a = {o.titulo for o in snap_a.occurrences}
        assert any("MT331" in t for t in titles_a)
        assert not any("SS301" in t for t in titles_a)
    finally:
        container.shutdown()


def test_case3_and_case4_group_teacher_sync_cascading_priority_and_actionable_alerts(
    tmp_path: Path,
) -> None:
    """Casos 3 y 4: sincronizacion Docente<->Grupo, prioridad en cascada (+300/+120) y sugerencias en 1 clic con nombres."""
    container = build_app_container(
        config_dir_override=tmp_path / "cfg",
        data_dir_override=tmp_path / "data",
    )
    try:
        pid, groups = _seed_mini_period(container)
        g_mt1, g_mt2, _g_mt3 = groups["MT331"]
        g_fs1, g_fs2 = groups["FS400"]

        b_vm = container.planner_builder_vm
        b_vm.setActivePeriod(pid)
        b_vm.toggleSubject("MT331")
        b_vm.toggleSubject("FS400")

        # 1. Caso 4: Al seleccionar grupo MT331 G01 -> auto-selecciona a ANA PEREZ como preferido
        b_vm.selectSubjectGroup("MT331", g_mt1, "preferido")
        mt_card = next(c for c in b_vm.selectedSubjectCards if c["codigo"] == "MT331")
        assert mt_card["selected_group_id"] == g_mt1
        assert mt_card["preferred_teacher_id"] == "1001001"

        # Agregar a LUIS GOMEZ como alternativo manteniendo el grupo y a ANA PEREZ
        b_vm.setTeacherPreference("MT331", "2002002", "LUIS GOMEZ", "alternativo")
        mt_card = next(c for c in b_vm.selectedSubjectCards if c["codigo"] == "MT331")
        assert mt_card["selected_group_id"] == g_mt1
        assert mt_card["preferred_teacher_id"] == "1001001"
        assert "2002002" in mt_card["alternative_teacher_ids"]

        # 2. Prioridad en cascada A: MT331 G01 preferido vs FS400 sin docente preferido -> mueve FS400 a G02 y conserva MT331 G01!
        res_keep = container.generate_schedules_uc.execute(
            GenerateSchedulesCommand(preferences=b_vm.build_preferences())
        )
        assert res_keep.alternativas
        chosen_keep = {g.asignatura_codigo: g.grupo_id for g in res_keep.alternativas[0].grupos}
        assert chosen_keep["MT331"] == g_mt1
        assert chosen_keep["FS400"] == g_fs2

        # 3. Prioridad en cascada B: Si FS400 exige a CARLOS RUIZ (solo tiene G01 que choca con MT331 G01),
        #    MT331 NO falla: cae automaticamente a MT331 G02 (MISMO DOCENTE ANA PEREZ!) e informa con nombre completo + sugerencia!
        b_vm.setTeacherPreference("FS400", "3003003", "CARLOS RUIZ", "preferido")
        res_fallback = container.generate_schedules_uc.execute(
            GenerateSchedulesCommand(preferences=b_vm.build_preferences())
        )
        assert res_fallback.alternativas
        alt_fb = res_fallback.alternativas[0]
        chosen_fb = {g.asignatura_codigo: g.grupo_id for g in alt_fb.grupos}
        assert chosen_fb["FS400"] == g_fs1
        assert chosen_fb["MT331"] == g_mt2  # Mismo docente (ANA PEREZ), otro grupo!
        assert any(
            "CALCULO MULTIVARIABLE" in s and "ELECTROMAGNETISMO" in s and "mismo docente" in s
            for s in alt_fb.sacrificios
        )
        assert any(s.codigo_accion == "RELAX_TEACHER_FILTER" for s in alt_fb.sugerencias_accion)

        # 4. Deseleccionar grupo -> quita a ANA PEREZ y asciende a LUIS GOMEZ (alternativo) a preferido!
        b_vm.selectSubjectGroup("MT331", g_mt1, "ninguno")
        mt_card = next(c for c in b_vm.selectedSubjectCards if c["codigo"] == "MT331")
        assert mt_card["selected_group_id"] == -1
        assert mt_card["preferred_teacher_id"] == "2002002"
        assert mt_card["preferred_level"] == "preferido"

        # 5. Deseleccionar docente -> deselecciona grupo vinculado
        b_vm.selectSubjectGroup("MT331", g_mt1, "preferido")
        b_vm.setTeacherPreference("MT331", "1001001", "", "indiferente")
        mt_card = next(c for c in b_vm.selectedSubjectCards if c["codigo"] == "MT331")
        assert mt_card["selected_group_id"] == -1

        # 6. Caso 3: Infactibilidad por bloqueo 06:00-08:00 en SS301 -> diagnostico con nombre completo + accion REMOVE_FORBIDDEN_WINDOW
        res_inf = container.generate_schedules_uc.execute(
            GenerateSchedulesCommand(
                preferences=SchedulePreferences(
                    periodo_id=pid,
                    asignaturas_codigos=["SS301"],
                    forbidden_windows=[ForbiddenTimeWindow(360, 480, None, "Sin 6-8am")],
                )
            )
        )
        assert not res_inf.alternativas
        assert any("ESTRUCTURA DE DATOS" in d for d in res_inf.diagnostico_conflictos)
        assert any(
            s.codigo_accion == "REMOVE_FORBIDDEN_WINDOW" for s in res_inf.sugerencias_correccion
        )
    finally:
        container.shutdown()


def test_case5_persist_generation_results_across_app_restart(tmp_path: Path) -> None:
    """Caso 5: la generacion de horarios y preferencias sobreviven al cierre y reinicio de la app."""
    cfg_dir = tmp_path / "cfg"
    data_dir = tmp_path / "data"

    # Sesion 1: sembrar periodo, generar alternativas y persistir estado
    c1 = build_app_container(config_dir_override=cfg_dir, data_dir_override=data_dir)
    try:
        pid, groups = _seed_mini_period(c1)
        b1 = c1.planner_builder_vm
        b1.setActivePeriod(pid)
        b1.toggleSubject("MT331")
        b1.toggleSubject("FS400")
        b1.selectSubjectGroup("MT331", groups["MT331"][0], "preferido")

        res = c1.generate_schedules_uc.execute(
            GenerateSchedulesCommand(preferences=b1.build_preferences())
        )
        assert len(res.alternativas) >= 1
        b1._last_result = res
        b1._selected_alt_index = 0
        b1._persist_generation_draft()
    finally:
        c1.shutdown()

    # Sesion 2 (reinicio completo de NEXORA): debe restaurar asignaturas, grupo preferido y alternativas!
    c2 = build_app_container(config_dir_override=cfg_dir, data_dir_override=data_dir)
    try:
        b2 = c2.planner_builder_vm
        assert b2.hasResult is True
        assert len(b2.alternatives) >= 1
        assert b2.selectedSubjectsCount == 2
        mt_card = next(c for c in b2.selectedSubjectCards if c["codigo"] == "MT331")
        assert mt_card["selected_group_id"] == groups["MT331"][0]
    finally:
        c2.shutdown()


def test_case6_import_schedule_from_academusoft_student_pdf_and_nexora_pdf(tmp_path: Path) -> None:
    """Caso 6: importar horario desde PDF 'Horario Estudiante' (2 paginas) y round-trip PDF NEXORA."""
    container = build_app_container(
        config_dir_override=tmp_path / "cfg",
        data_dir_override=tmp_path / "data",
    )
    try:
        # 1. Importar PDF de Academusoft Horario Estudiante (por filas de asignatura -> matriz por horas)
        acad_pdf = _build_synthetic_academusoft_student_pdf(tmp_path / "horario_estudiante.pdf")
        imp1 = container.import_schedule_pdf_uc.execute(
            ImportScheduleFromPdfCommand(
                pdf_path=acad_pdf,
                nombre_horario="Horario Academusoft Importado",
                tipo_estado=ScheduleStatus.PLANIFICADO,
            )
        )
        assert imp1.source_format == "academusoft_student_schedule"
        assert imp1.imported_subjects_count == 2  # FS400 (pag 1) + SS303 (pag 2); UPC23 ignorada!
        assert imp1.imported_sessions_count == 4  # 3 de FS400 + 1 de SS303
        codes = {g.asignatura_codigo for g in imp1.version.grupos}
        assert codes == {"FS400", "SS303"}
        assert "UPC23" not in codes

        # Verificar que FS400 conservo sus 3 aulas distintas y docente resuelto desde Listado de Docentes
        fs_grp = next(g for g in imp1.version.grupos if g.asignatura_codigo == "FS400")
        rooms = {s.ubicacion_canonica for s in fs_grp.sesiones}
        assert len(rooms) == 3
        assert any("DANIELA TELLEZ DIAZ" in d for s in fs_grp.sesiones for d in s.docentes_oficiales)

        # Verificar que en Mi horario se renderiza inmediatamente en filas de horas x dias
        vm = container.my_schedule_vm
        vm.refreshAll()
        grid = vm.weeklyGrid
        assert len(grid["days"]) >= 4
        assert len(grid["rows"]) >= 2

        # 2. Round-trip: exportar ese mismo horario a PDF NEXORA y volverlo a importar!
        assert imp1.horario.id is not None and imp1.version.id is not None
        exported_pdf = container.export_schedule_pdf_uc.execute(
            ExportSchedulePdfCommand(
                horario_id=imp1.horario.id,
                version_id=imp1.version.id,
                output_path=tmp_path / "exportado_nexora.pdf",
            )
        )
        assert exported_pdf.exists()

        imp2 = container.import_schedule_pdf_uc.execute(
            ImportScheduleFromPdfCommand(
                pdf_path=exported_pdf,
                nombre_horario="Reimportado desde NEXORA",
                tipo_estado=ScheduleStatus.PLANIFICADO,
            )
        )
        assert imp2.source_format == "nexora_schedule_matrix"
        assert {g.asignatura_codigo for g in imp2.version.grupos} == {"FS400", "SS303"}
        assert imp2.imported_sessions_count == 4
    finally:
        container.shutdown()


def test_straddling_half_slot_class_renders_once_in_grid_and_pdf(tmp_path: Path) -> None:
    """Una clase 07:00-09:00 se posiciona UNA sola vez a mitad de 06:00-08:00 y 08:00-10:00 (UI y PDF)."""
    import pdfplumber

    container = build_app_container(
        config_dir_override=tmp_path / "cfg",
        data_dir_override=tmp_path / "data",
    )
    try:
        with container.create_uow() as uow:
            pid = uow.schedule_repo.ensure_period_for_schedule_import(
                periodo_codigo="2026-2",
                programa="INGENIERIA DE SISTEMAS",
            )
            g_straddle = uow.schedule_repo.create_manual_group(
                periodo_id=pid,
                codigo="AE115",
                nombre="GERENCIA",
                grupo_codigo="01-CAMPUS",
                session_details=[(3, 420, 540, "304-BLQ-A-CAMPUS", "", "")],  # Mie 07:00-09:00
            )
            g_normal = uow.schedule_repo.create_manual_group(
                periodo_id=pid,
                codigo="FS329",
                nombre="FISICA",
                grupo_codigo="01-CAMPUS",
                session_details=[(1, 480, 600, "201-BLQ-H-CAMPUS", "", "PROF TEST")],  # Lun 08:00-10:00
            )
            uow.commit()

        gen = container.generate_schedules_uc.execute(
            GenerateSchedulesCommand(
                preferences=SchedulePreferences(
                    periodo_id=pid,
                    asignaturas_codigos=["AE115", "FS329"],
                )
            )
        )
        assert gen.alternativas
        saved = container.save_schedule_uc.execute(
            SaveAlternativeAsScheduleCommand(
                periodo_id=pid,
                nombre="Horario Con Clase 07-09",
                alternative=gen.alternativas[0],
                tipo_estado=ScheduleStatus.PLANIFICADO,
            )
        )

        # 1. En Mi horario (weeklyGrid.day_columns), AE115 aparece UNA sola vez con top_ratio=0.5 y span_ratio=1.0
        vm = container.my_schedule_vm
        vm.refreshAll()
        grid = vm.weeklyGrid
        wed_col = next(c for c in grid["day_columns"] if c["day"] == 3)
        assert len(wed_col["blocks"]) == 1
        blk = wed_col["blocks"][0]
        assert blk["asignatura_codigo"] == "AE115"
        assert blk["top_ratio"] == 0.5
        assert blk["span_ratio"] == 1.0
        assert g_straddle.grupo_id > 0 and g_normal.grupo_id > 0

        # 2. En PDF exportado, AE115 aparece UNA sola vez en la matriz de pagina 1 (sin duplicar en 06-08 y 08-10)
        assert saved.horario.id is not None and saved.version.id is not None
        pdf_path = container.export_schedule_pdf_uc.execute(
            ExportSchedulePdfCommand(
                horario_id=saved.horario.id,
                version_id=saved.version.id,
                output_path=tmp_path / "straddle.pdf",
            )
        )
        with pdfplumber.open(str(pdf_path)) as pdf:
            page1_txt = pdf.pages[0].extract_text() or ""
        assert page1_txt.count("AE115") == 1
    finally:
        container.shutdown()


def test_delete_manual_subject_permanently_and_protect_official_groups(tmp_path: Path) -> None:
    """Permite eliminar permanentemente asignaturas creadas a mano y protege grupos oficiales."""
    import pytest
    from sqlalchemy import update

    from nexora.domain.exceptions.errors import DomainValidationError
    from nexora.infrastructure.persistence.database.orm_models import GrupoORM

    container = build_app_container(
        config_dir_override=tmp_path / "cfg",
        data_dir_override=tmp_path / "data",
    )
    try:
        pid, groups = _seed_mini_period(container)
        official_gid = groups["MT331"][0]
        # Marcar MT331 G01 como grupo oficial (no manual) para verificar que NO se puede borrar
        with container.create_uow() as uow:
            uow.session.execute(
                update(GrupoORM)
                .where(GrupoORM.id == official_gid)
                .values(es_override_manual=False)
            )
            uow.commit()

        with pytest.raises(DomainValidationError):
            container.edit_schedule_uc.delete_manual_group(official_gid)

        # Crear horario con MT331 y agregar asignatura manual de 1 hora (13:00-14:00)
        gen = container.generate_schedules_uc.execute(
            GenerateSchedulesCommand(
                preferences=SchedulePreferences(periodo_id=pid, asignaturas_codigos=["MT331"])
            )
        )
        container.save_schedule_uc.execute(
            SaveAlternativeAsScheduleCommand(
                periodo_id=pid,
                nombre="Horario Con Manual",
                alternative=gen.alternativas[0],
                tipo_estado=ScheduleStatus.PLANIFICADO,
            )
        )
        vm = container.my_schedule_vm
        vm.refreshAll()
        vm.addManualSubjectToDraft(
            "MAN111",
            "TALLER MANUAL 1H",
            "01",
            True,
            3,
            13,
            14,
            False,
            3,
            14,
            15,
            "DOC MANUAL",
            "AULA 1",
        )
        vm.commitDraftEdit("Guardar asignatura manual 1h")

        # Verificar que aparece en weeklyGrid con detalle completo y en manualGroups
        grid = vm.weeklyGrid
        wed = next(c for c in grid["day_columns"] if c["day"] == 3)
        man_blk = next(b for b in wed["blocks"] if b["asignatura_codigo"] == "MAN111")
        assert man_blk["asignatura_nombre"] == "TALLER MANUAL 1H"
        assert man_blk["dia_label"] == "Miércoles"
        assert man_blk["span_ratio"] == 0.5
        assert man_blk["es_override_manual"] is True

        man_gid = int(man_blk["grupo_id"])
        assert any(m["grupo_id"] == man_gid for m in vm.manualGroups)

        # Eliminar permanentemente la asignatura manual -> desaparece del horario y del catalogo
        vm.deleteManualGroupPermanently(man_gid)
        assert not any(m["grupo_id"] == man_gid for m in vm.manualGroups)
        assert not any(g["grupo_id"] == man_gid for g in vm.detailedGroups)
    finally:
        container.shutdown()
