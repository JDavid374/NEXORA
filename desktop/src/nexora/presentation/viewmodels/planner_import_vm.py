"""ViewModel de Fase 1 (Planner): importacion PDF Academusoft, catalogo e inferencia historica."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable
from pathlib import Path
from typing import Any

from PySide6.QtCore import Property, QObject, QUrl, Signal, Slot

from nexora.application.dto.planner_dto import (
    DeleteAcademicPeriodCommand,
    ImportOfferCommand,
    ResolveReconciliationAmbiguityCommand,
    RunHistoricalMatchCommand,
    ValidateHistoricalMatchCommand,
)
from nexora.application.ports.unit_of_work import UnitOfWorkPort
from nexora.application.use_cases.planner.delete_academic_period import (
    DeleteAcademicPeriodUseCase,
)
from nexora.application.use_cases.planner.import_academic_offer import ImportAcademicOfferUseCase
from nexora.application.use_cases.planner.resolve_reconciliation_ambiguity import (
    ResolveReconciliationAmbiguityUseCase,
)
from nexora.application.use_cases.planner.run_historical_matching import (
    HistoricalMatchRunResult,
    RunHistoricalMatchingUseCase,
)
from nexora.application.use_cases.planner.validate_historical_match import (
    ValidateHistoricalMatchUseCase,
)
from nexora.domain.entities.ingestion import ReconciliationSummary
from nexora.domain.enums.domain_enums import NotificationLevel, ValidationStatus
from nexora.infrastructure.notifications.in_app_notifier import InAppNotifier
from nexora.presentation.viewmodels.app_shell_vm import AppShellViewModel
from nexora.presentation.viewmodels.base_viewmodel import BaseViewModel, WorkerPool

_DAY_SHORT = {1: "Lun", 2: "Mar", 3: "Mié", 4: "Jue", 5: "Vie", 6: "Sáb", 7: "Dom"}


class PlannerImportViewModel(BaseViewModel):
    """Conecta los casos de uso de ingesta Academusoft e historico con la UI QML de Planner."""

    dataChanged = Signal()
    selectionChanged = Signal()
    summaryChanged = Signal()

    def __init__(
        self,
        import_uc: ImportAcademicOfferUseCase,
        match_uc: RunHistoricalMatchingUseCase,
        validate_uc: ValidateHistoricalMatchUseCase,
        uow_factory: Callable[[], UnitOfWorkPort],
        shell_vm: AppShellViewModel,
        notifier: InAppNotifier,
        worker_pool: WorkerPool,
        resolve_ambiguity_uc: ResolveReconciliationAmbiguityUseCase | None = None,
        delete_period_uc: DeleteAcademicPeriodUseCase | None = None,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(worker_pool=worker_pool, parent=parent)
        self._import_uc = import_uc
        self._match_uc = match_uc
        self._validate_uc = validate_uc
        self._resolve_ambiguity_uc = resolve_ambiguity_uc
        self._delete_period_uc = delete_period_uc
        self._uow_factory = uow_factory
        self._shell_vm = shell_vm
        self._notifier = notifier

        self._periods: list[dict[str, Any]] = []
        self._selected_period_id: int = -1
        self._all_groups_for_period: list[dict[str, Any]] = []
        self._all_matches_for_period: list[dict[str, Any]] = []
        self._ambiguous_reconciliations: list[dict[str, Any]] = []

        self._search_query: str = ""
        self._category_filter: str = "TODAS"
        self._confidence_filter: str = "TODAS"
        self._selected_subject_code: str = ""
        self._last_summary_text: str = (
            "Importa un PDF preliminar objetivo (p. ej. 2027-1) y uno o más periodos históricos "
            "(2026-2, 2026-1, 2025-2) para explorar el catálogo y validar inferencias."
        )

        self.refreshAll()

    # --- Propiedades observables ---

    @Property(list, notify=dataChanged)
    def periods(self) -> list[dict[str, Any]]:
        return self._periods

    @Property(int, notify=selectionChanged)
    def selectedPeriodId(self) -> int:
        return self._selected_period_id

    @Property(str, notify=selectionChanged)
    def searchQuery(self) -> str:
        return self._search_query

    @Property(str, notify=selectionChanged)
    def categoryFilter(self) -> str:
        return self._category_filter

    @Property(str, notify=selectionChanged)
    def confidenceFilter(self) -> str:
        return self._confidence_filter

    @Property(str, notify=selectionChanged)
    def selectedSubjectCode(self) -> str:
        return self._selected_subject_code

    @Property(str, notify=summaryChanged)
    def lastSummaryText(self) -> str:
        return self._last_summary_text

    def _compute_filtered_subjects(self) -> list[dict[str, Any]]:
        """Resumen agrupado por asignatura aplicando busqueda y filtro de categoria."""
        q = self._search_query.strip().lower()
        cat = self._category_filter.upper()

        by_subject: dict[str, dict[str, Any]] = {}
        for g in self._all_groups_for_period:
            if cat != "TODAS" and str(g["categoria_grupo"]).upper() != cat:
                continue
            code = str(g["asignatura_codigo"])
            name = str(g["asignatura_nombre"])
            if q and q not in code.lower() and q not in name.lower():
                continue
            entry = by_subject.get(code)
            if entry is None:
                entry = {
                    "codigo": code,
                    "nombre": name,
                    "es_especial_upc": bool(g["es_especial_upc"]),
                    "grupos_count": 0,
                    "sesiones_count": 0,
                    "categorias": set(),
                }
                by_subject[code] = entry
            entry["grupos_count"] += 1
            entry["sesiones_count"] += len(g["sesiones"])
            entry["categorias"].add(str(g["categoria_grupo"]))

        out = []
        for code in sorted(by_subject):
            item = dict(by_subject[code])
            item["categorias_text"] = ", ".join(sorted(item["categorias"]))
            del item["categorias"]
            out.append(item)
        return out

    @Property(list, notify=dataChanged)
    def filteredSubjects(self) -> list[dict[str, Any]]:
        return self._compute_filtered_subjects()

    @Property(list, notify=selectionChanged)
    def selectedSubjectGroups(self) -> list[dict[str, Any]]:
        """Grupos y sesiones formateadas de la asignatura seleccionada en el catalogo."""
        if not self._selected_subject_code:
            return []
        cat = self._category_filter.upper()
        out: list[dict[str, Any]] = []
        for g in self._all_groups_for_period:
            if g["asignatura_codigo"] != self._selected_subject_code:
                continue
            if cat != "TODAS" and str(g["categoria_grupo"]).upper() != cat:
                continue
            ses_lines = []
            for s in g["sesiones"]:
                day_lbl = _DAY_SHORT.get(int(s["dia_semana"]), str(s["dia_semana"]))
                teachers = s.get("docentes", [])
                if teachers:
                    doc_txt = " / ".join(
                        (t["nombre_completo"] or t["identificacion"]) for t in teachers
                    )
                else:
                    doc_txt = "NDOC (sin docente oficial)"
                ses_lines.append(
                    f"{day_lbl} {s['hora_texto_raw']} · {s['ubicacion_canonica']} "
                    f"[{s['zona_sede']}] · {doc_txt}"
                )
            out.append(
                {
                    "id": g["id"],
                    "codigo_canonico": g["codigo_canonico"],
                    "categoria_grupo": g["categoria_grupo"],
                    "disciplina_detectada": g["disciplina_detectada"] or "",
                    "activo": bool(g["activo_en_ultima_oferta"]),
                    "sesiones_resumen": "\n".join(ses_lines),
                }
            )
        out.sort(key=lambda x: str(x["codigo_canonico"]))
        return out

    @Property(list, notify=dataChanged)
    def filteredHistoricalMatches(self) -> list[dict[str, Any]]:
        """Coincidencias historicas con filtro de nivel de confianza y etiqueta no oficial."""
        flt = self._confidence_filter.lower()
        q = self._search_query.strip().lower()
        out: list[dict[str, Any]] = []
        for m in self._all_matches_for_period:
            if flt != "todas" and str(m["nivel_confianza"]).lower() != flt:
                continue
            if q and (
                q not in str(m["asignatura_codigo"]).lower()
                and q not in str(m["asignatura_nombre"]).lower()
                and q not in str(m["grupo_objetivo_codigo"]).lower()
                and q not in str(m.get("docente_sugerido_nombre") or "").lower()
            ):
                continue
            ev = m.get("evidencia", {})
            out.append(
                {
                    "id": m["id"],
                    "asignatura_codigo": m["asignatura_codigo"],
                    "asignatura_nombre": m["asignatura_nombre"],
                    "grupo_objetivo_codigo": m["grupo_objetivo_codigo"],
                    "periodo_origen": m["periodo_origen"],
                    "grupo_origen_codigo": m["grupo_origen_codigo"],
                    "docente_sugerido": (
                        m["docente_sugerido_nombre"]
                        or m["docente_sugerido_identificacion"]
                        or "Sin docente en histórico"
                    ),
                    "ubicacion_sugerida": m["ubicacion_sugerida_nombre"] or "NREF",
                    "zona_sugerida": m["zona_sugerida"] or "SIN_RECURSO",
                    "disciplina_sugerida": m["disciplina_sugerida"] or "",
                    "puntaje": float(m["puntaje"]),
                    "nivel_confianza": m["nivel_confianza"],
                    "estado_validacion": m["estado_validacion"],
                    "resumen_evidencia": str(ev.get("resumen", "")),
                    "aviso_no_oficial": "Inferencia histórica · No confirmada oficialmente",
                }
            )
        return out

    @Property(int, notify=dataChanged)
    def totalHistoricalMatchesCount(self) -> int:
        return len(self._all_matches_for_period)

    @Property(list, notify=dataChanged)
    def ambiguousReconciliations(self) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for item in self._ambiguous_reconciliations:
            prev_txt = "  |  ".join(
                f"{_DAY_SHORT.get(int(s['dia_semana']), str(s['dia_semana']))} "
                f"{s['hora_texto_raw']} · {s['ubicacion_canonica']}"
                for s in item["sesiones_previas"]
            )
            inc_txt = "  |  ".join(
                f"{_DAY_SHORT.get(int(s['dia_semana']), str(s['dia_semana']))} "
                f"{s['hora_texto_raw']} · {s['ubicacion_canonica']}"
                for s in item["sesiones_entrantes"]
            )
            out.append(
                {
                    "grupo_id": item["grupo_id"],
                    "asignatura_codigo": item["asignatura_codigo"],
                    "asignatura_nombre": item["asignatura_nombre"],
                    "codigo_canonico": item["codigo_canonico"],
                    "previas_resumen": prev_txt or "Sin sesiones previas",
                    "entrantes_resumen": inc_txt or "Sin sesiones entrantes",
                }
            )
        return out

    @Property(int, notify=dataChanged)
    def pendingAmbiguitiesCount(self) -> int:
        return len(self._ambiguous_reconciliations)

    # --- Acciones / Slots ---

    @Slot()
    def refreshAll(self) -> None:
        with self._uow_factory() as uow:
            repo = uow.academic_repo
            self._periods = repo.list_periods()
            if self._periods:
                valid_ids = {int(p["id"]) for p in self._periods}
                if self._selected_period_id not in valid_ids:
                    # Preferir periodo objetivo si existe
                    obj = next((p for p in self._periods if p["es_objetivo"]), self._periods[0])
                    self._selected_period_id = int(obj["id"])
                self._all_groups_for_period = repo.list_period_groups_detailed(
                    self._selected_period_id
                )
                self._all_matches_for_period = repo.list_historical_matches(
                    self._selected_period_id
                )
                self._ambiguous_reconciliations = repo.list_ambiguous_reconciliations(
                    self._selected_period_id
                )
            else:
                self._selected_period_id = -1
                self._all_groups_for_period = []
                self._all_matches_for_period = []
                self._ambiguous_reconciliations = []

        # Asegurar seleccion de primera asignatura si hay datos
        subjects = self._compute_filtered_subjects()
        if subjects and not any(s["codigo"] == self._selected_subject_code for s in subjects):
            self._selected_subject_code = str(subjects[0]["codigo"])
        elif not subjects:
            self._selected_subject_code = ""

        self.dataChanged.emit()
        self.selectionChanged.emit()

    @Slot(int)
    def selectPeriod(self, periodo_id: int) -> None:
        if periodo_id == self._selected_period_id:
            return
        self._selected_period_id = periodo_id
        self.refreshAll()

    @Slot(str)
    def setSearchQuery(self, query: str) -> None:
        if self._search_query == query:
            return
        self._search_query = query
        self.dataChanged.emit()
        self.selectionChanged.emit()

    @Slot(str)
    def setCategoryFilter(self, category: str) -> None:
        if self._category_filter == category:
            return
        self._category_filter = category
        self.dataChanged.emit()
        self.selectionChanged.emit()

    @Slot(str)
    def setConfidenceFilter(self, confidence: str) -> None:
        if self._confidence_filter == confidence:
            return
        self._confidence_filter = confidence
        self.dataChanged.emit()
        self.selectionChanged.emit()

    @Slot(str)
    def selectSubject(self, subject_code: str) -> None:
        if self._selected_subject_code == subject_code:
            return
        self._selected_subject_code = subject_code
        self.selectionChanged.emit()

    @Slot(str, bool)
    def importPdf(self, file_url_or_path: str, is_target: bool) -> None:
        """Importa un PDF de Academusoft en hilo secundario mostrando barra de carga animada."""
        if self.busy or not file_url_or_path.strip():
            return

        url = QUrl(file_url_or_path)
        local_path = Path(url.toLocalFile()) if url.isLocalFile() else Path(file_url_or_path)
        if not local_path.exists():
            self._notifier.notify(
                "Archivo no encontrado",
                f"No se pudo acceder a '{local_path}'.",
                NotificationLevel.ERROR,
            )
            return

        self._set_busy(True)
        role_label = "oferta objetivo" if is_target else "periodo histórico"
        self._shell_vm.showLoading(f"Analizando PDF Academusoft ({role_label})...", -1)

        cmd = ImportOfferCommand(
            pdf_path=local_path,
            es_objetivo=is_target,
            es_historico=not is_target,
        )

        def _work() -> tuple[ReconciliationSummary, HistoricalMatchRunResult | None]:
            summary = self._import_uc.execute(cmd)
            auto_match: HistoricalMatchRunResult | None = None
            with self._uow_factory() as uow:
                all_periods = uow.academic_repo.list_periods()
            target_ids = [int(p["id"]) for p in all_periods if bool(p["es_objetivo"])]
            hist_ids = [int(p["id"]) for p in all_periods if bool(p["es_historico"])]
            if target_ids and hist_ids:
                if is_target:
                    auto_match = self._match_uc.execute(
                        RunHistoricalMatchCommand(target_periodo_id=summary.periodo_id)
                    )
                else:
                    for t_id in target_ids:
                        auto_match = self._match_uc.execute(
                            RunHistoricalMatchCommand(target_periodo_id=t_id)
                        )
            return summary, auto_match

        def _on_ok(result: tuple[ReconciliationSummary, HistoricalMatchRunResult | None]) -> None:
            summary, auto_match = result
            self._set_busy(False)
            self._shell_vm.hideLoading()
            if summary.asignaturas_procesadas == 0 or summary.sesiones_totales == 0:
                warn_detail = (
                    summary.advertencias[0].message
                    if summary.advertencias
                    else "No se detectaron asignaturas ni sesiones válidas en el PDF."
                )
                self._last_summary_text = f"Importación incompleta ({local_path.name}): {warn_detail}"
                self.summaryChanged.emit()
                self.refreshAll()
                self._notifier.notify(
                    "Importación sin asignaturas",
                    self._last_summary_text,
                    NotificationLevel.WARNING,
                )
                return

            self._selected_period_id = summary.periodo_id
            action = "Re-importación reconciliada" if summary.es_reimportacion else "Importación completada"
            ocr_suffix = (
                " · Extracción asistida por OCR."
                if any(w.code == "OCR_FALLBACK_USED" for w in summary.advertencias)
                else ""
            )
            auto_suffix = ""
            if auto_match is not None:
                auto_suffix = (
                    f" · Comparación histórica automática: {auto_match.total_matches} sugerencias "
                    f"(Alta={auto_match.alta_count}, Media={auto_match.media_count}, "
                    f"Baja={auto_match.baja_count}, Conflictiva={auto_match.conflictiva_count})."
                )
            self._last_summary_text = (
                f"{action} ({local_path.name}): {summary.asignaturas_procesadas} asignaturas, "
                f"{summary.grupos_procesados} grupos, {summary.sesiones_totales} sesiones "
                f"(exactas={summary.sesiones_exactas}, estructurales={summary.sesiones_estructurales}, "
                f"ambiguas={summary.sesiones_ambiguas}, nuevas={summary.sesiones_nuevas}, "
                f"ausentes={summary.sesiones_ausentes}, advertencias={len(summary.advertencias)})."
                f"{ocr_suffix}{auto_suffix}"
            )
            self.summaryChanged.emit()
            self.refreshAll()
            self._notifier.notify(action, self._last_summary_text, NotificationLevel.SUCCESS)

        def _on_err(err: str) -> None:
            self._set_busy(False)
            self._shell_vm.hideLoading()
            self._set_error(err)
            self._notifier.notify("Error al importar PDF", err, NotificationLevel.ERROR)

        self._worker_pool.submit(_work, on_success=_on_ok, on_error=_on_err)

    @Slot()
    def runHistoricalComparison(self) -> None:
        """Ejecuta el motor multifactorial historico en segundo plano sobre el periodo activo."""
        if self.busy or self._selected_period_id < 0:
            return
        self._set_busy(True)
        self._shell_vm.showLoading("Ejecutando comparación histórica multifactorial...", -1)

        cmd = RunHistoricalMatchCommand(target_periodo_id=self._selected_period_id)

        def _work() -> HistoricalMatchRunResult:
            return self._match_uc.execute(cmd)

        def _on_ok(res: HistoricalMatchRunResult) -> None:
            self._set_busy(False)
            self._shell_vm.hideLoading()
            self._last_summary_text = (
                f"Comparación histórica completada ({res.historical_periods_used} periodo(s) base): "
                f"{res.total_matches} sugerencias (Alta={res.alta_count}, Media={res.media_count}, "
                f"Baja={res.baja_count}, Conflictiva={res.conflictiva_count}, "
                f"Sin coincidencia={res.sin_coincidencia_count})."
            )
            self.summaryChanged.emit()
            self.refreshAll()
            self._notifier.notify(
                "Comparación histórica lista",
                self._last_summary_text,
                NotificationLevel.SUCCESS,
            )

        def _on_err(err: str) -> None:
            self._set_busy(False)
            self._shell_vm.hideLoading()
            self._set_error(err)
            self._notifier.notify("Error en comparación histórica", err, NotificationLevel.ERROR)

        self._worker_pool.submit(_work, on_success=_on_ok, on_error=_on_err)

    @Slot(int, str)
    def validateMatch(self, match_id: int, status_str: str) -> None:
        try:
            status = ValidationStatus(status_str)
        except ValueError:
            return
        self._validate_uc.execute(ValidateHistoricalMatchCommand(match_id=match_id, status=status))
        self.refreshAll()
        label = "confirmada manualmente" if status == ValidationStatus.CONFIRMADA else "rechazada"
        self._notifier.notify(
            "Validación guardada",
            f"Sugerencia #{match_id} marcada como {label} (conserva marca no oficial).",
            NotificationLevel.INFO,
        )

    @Slot(int, str, str)
    def changeMatchTeacher(
        self, match_id: int, teacher_name: str, teacher_id: str = ""
    ) -> None:
        clean_name = teacher_name.strip()
        clean_id = teacher_id.strip()
        if not clean_name and not clean_id:
            self._notifier.notify(
                "Docente requerido",
                "Ingresa el nombre o la identificación del docente para actualizar la sugerencia.",
                NotificationLevel.WARNING,
            )
            return
        self._validate_uc.execute(
            ValidateHistoricalMatchCommand(
                match_id=match_id,
                status=ValidationStatus.CONFIRMADA,
                override_teacher_name=clean_name or None,
                override_teacher_id=clean_id or None,
            )
        )
        self.refreshAll()
        self._notifier.notify(
            "Docente actualizado",
            f"Sugerencia #{match_id} actualizada manualmente a '{clean_name or clean_id}' (no oficial).",
            NotificationLevel.SUCCESS,
        )

    @Slot(int, str)
    def resolveAmbiguity(self, grupo_id: int, resolution: str) -> None:
        if self._resolve_ambiguity_uc is None:
            return
        try:
            res = self._resolve_ambiguity_uc.execute(
                ResolveReconciliationAmbiguityCommand(
                    grupo_id=int(grupo_id),
                    resolution=resolution,
                )
            )
        except Exception as exc:
            self._notifier.notify(
                "Error al resolver ambigüedad",
                str(exc),
                NotificationLevel.ERROR,
            )
            return
        self.refreshAll()
        self._notifier.notify(
            "Ambigüedad resuelta",
            f"{res['asignatura_codigo']} ({res['codigo_canonico']}): "
            f"{res['sesiones_activadas']} sesión(es) activa(s), {res['sesiones_archivadas']} archivada(s).",
            NotificationLevel.SUCCESS,
        )

    @Slot(int)
    def deletePeriod(self, periodo_id: int) -> None:
        """Elimina un periodo academico importado (objetivo o historico) y sus dependencias."""
        if self.busy or self._delete_period_uc is None or int(periodo_id) < 0:
            return
        try:
            res = self._delete_period_uc.execute(
                DeleteAcademicPeriodCommand(periodo_id=int(periodo_id))
            )
        except Exception as exc:
            self._set_error(str(exc))
            self._notifier.notify(
                "Error al eliminar importación",
                str(exc),
                NotificationLevel.ERROR,
            )
            return

        if self._selected_period_id == int(periodo_id):
            self._selected_period_id = -1
            self._selected_subject_code = ""

        role_lbl = "objetivo" if res["es_objetivo"] else "histórico"
        extra_horarios = (
            f" y {res['horarios_eliminados']} horario(s) guardado(s)"
            if int(res["horarios_eliminados"]) > 0
            else ""
        )
        self._last_summary_text = (
            f"Importación eliminada: {res['codigo']} ({role_lbl}, "
            f"{res['grupos_eliminados']} grupo(s){extra_horarios})."
        )
        self.summaryChanged.emit()
        self.refreshAll()
        self._notifier.notify(
            "Importación eliminada",
            self._last_summary_text,
            NotificationLevel.INFO,
        )

    def count_by_confidence(self) -> dict[str, int]:
        counts: dict[str, int] = defaultdict(int)
        for m in self._all_matches_for_period:
            counts[str(m["nivel_confianza"])] += 1
        return dict(counts)
