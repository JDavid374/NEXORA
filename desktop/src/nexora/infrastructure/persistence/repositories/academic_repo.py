"""Repositorio academico SQLAlchemy con reconciliacion incremental multi-etapa (4 etapas)."""

from __future__ import annotations

import json
import logging
import re
from collections import defaultdict
from typing import Any

from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.orm import Session, selectinload

from nexora.domain.entities.ingestion import (
    CoincidenciaHistorica,
    ImportWarning,
    ParsedOfferDocument,
    ParsedSessionCard,
    ReconciliationSummary,
)
from nexora.domain.enums.domain_enums import ReconciliationStatus, ValidationStatus
from nexora.infrastructure.pdf.normalizers import normalize_location
from nexora.infrastructure.persistence.database.orm_models import (
    AsignaturaORM,
    CoincidenciaHistoricaORM,
    DocenteORM,
    FuenteDocumentoORM,
    GrupoORM,
    HorarioORM,
    PeriodoAcademicoORM,
    RegistroImportacionORM,
    SesionClaseDocenteORM,
    SesionClaseORM,
    UbicacionORM,
    VersionHorarioGrupoORM,
    VersionHorarioORM,
)

logger = logging.getLogger(__name__)


class AcademicRepository:
    """Gestiona persistencia, re-importacion incremental e inferencias historicas en SQLite."""

    def __init__(self, session: Session) -> None:
        self._session = session

    # --- Helpers de catalogo ---

    def _get_or_create_source_doc(self, doc: ParsedOfferDocument) -> FuenteDocumentoORM:
        existing = self._session.scalar(
            select(FuenteDocumentoORM).where(FuenteDocumentoORM.sha256 == doc.sha256)
        )
        if existing is not None:
            existing.ruta_local = doc.file_path
            existing.nombre_archivo = doc.file_name
            return existing
        created = FuenteDocumentoORM(
            nombre_archivo=doc.file_name,
            ruta_local=doc.file_path,
            sha256=doc.sha256,
            tipo_fuente="academusoft_pdf",
            fecha_reporte_academusoft=doc.report_timestamp_raw,
            total_paginas=doc.total_pages,
            metodo_extraccion=doc.extraction_method.value,
        )
        self._session.add(created)
        self._session.flush()
        return created

    def _get_or_create_period(
        self,
        doc: ParsedOfferDocument,
        *,
        es_objetivo: bool,
        es_historico: bool,
    ) -> tuple[PeriodoAcademicoORM, bool]:
        existing = self._session.scalar(
            select(PeriodoAcademicoORM).where(
                PeriodoAcademicoORM.codigo == doc.periodo_codigo,
                PeriodoAcademicoORM.programa == doc.programa,
                PeriodoAcademicoORM.pensum == doc.pensum,
            )
        )
        all_dates_start = [
            c.fecha_inicio for s in doc.subjects for c in s.sessions if c.fecha_inicio is not None
        ]
        all_dates_end = [
            c.fecha_fin for s in doc.subjects for c in s.sessions if c.fecha_fin is not None
        ]
        min_start = min(all_dates_start) if all_dates_start else None
        max_end = max(all_dates_end) if all_dates_end else None

        if existing is not None:
            if es_objetivo:
                existing.es_objetivo = True
            if es_historico:
                existing.es_historico = True
            if min_start is not None:
                existing.fecha_inicio = min_start
            if max_end is not None:
                existing.fecha_fin = max_end
            return existing, True

        created = PeriodoAcademicoORM(
            codigo=doc.periodo_codigo,
            anio=doc.anio,
            semestre=doc.semestre,
            programa=doc.programa,
            pensum=doc.pensum,
            unidad_regional=doc.unidad_regional,
            metodologia=doc.metodologia,
            nivel=doc.nivel,
            modalidad=doc.modalidad,
            es_objetivo=es_objetivo,
            es_historico=es_historico,
            fecha_inicio=min_start,
            fecha_fin=max_end,
        )
        self._session.add(created)
        self._session.flush()
        return created, False

    def _get_or_create_teacher(
        self,
        identificacion: str,
        nombre_completo: str | None,
        *,
        origen: str,
        counters: dict[str, int],
    ) -> DocenteORM:
        existing = self._session.scalar(
            select(DocenteORM).where(DocenteORM.identificacion == identificacion)
        )
        if existing is not None:
            if not existing.nombre_completo and nombre_completo:
                existing.nombre_completo = nombre_completo
                existing.origen_registro = f"{existing.origen_registro}+enriquecido"
                counters["docentes_enriquecidos"] += 1
            return existing

        created = DocenteORM(
            identificacion=identificacion,
            nombre_completo=nombre_completo,
            origen_registro=origen,
        )
        self._session.add(created)
        self._session.flush()
        counters["docentes_nuevos"] += 1
        return created

    def _get_or_create_subject(
        self, codigo: str, nombre: str, estado: str, es_especial_upc: bool
    ) -> AsignaturaORM:
        existing = self._session.scalar(
            select(AsignaturaORM).where(AsignaturaORM.codigo == codigo)
        )
        if existing is not None:
            existing.estado = estado
            if nombre and len(nombre) >= len(existing.nombre):
                existing.nombre = nombre
            return existing
        created = AsignaturaORM(
            codigo=codigo,
            nombre=nombre,
            estado=estado,
            es_especial_upc=es_especial_upc,
        )
        self._session.add(created)
        self._session.flush()
        return created

    def _get_or_create_location(
        self,
        nombre_original: str,
        nombre_canonico: str,
        zona_sede: str,
        es_nref: bool,
    ) -> UbicacionORM:
        existing = self._session.scalar(
            select(UbicacionORM).where(UbicacionORM.nombre_canonico == nombre_canonico)
        )
        if existing is not None:
            return existing
        created = UbicacionORM(
            nombre_original=nombre_original,
            nombre_canonico=nombre_canonico,
            zona_sede=zona_sede,
            es_nref=es_nref,
        )
        self._session.add(created)
        self._session.flush()
        return created

    def _sync_session_teachers(
        self,
        sesion: SesionClaseORM,
        teacher_ids: list[str],
        teachers_cache: dict[str, DocenteORM],
        counters: dict[str, int],
    ) -> None:
        """Actualiza vinculos N:M de docentes preservando cualquier override manual."""
        if sesion.es_override_manual or any(
            link.es_override_manual for link in sesion.docentes_links
        ):
            return

        desired_ids: set[int] = set()
        for tid in teacher_ids:
            docente = teachers_cache.get(tid)
            if docente is None:
                docente = self._get_or_create_teacher(
                    tid, None, origen="grilla_sin_listado", counters=counters
                )
                teachers_cache[tid] = docente
            desired_ids.add(docente.id)

        current_by_doc_id = {link.docente_id: link for link in sesion.docentes_links}
        for doc_id, link in list(current_by_doc_id.items()):
            if doc_id not in desired_ids:
                sesion.docentes_links.remove(link)
        for doc_id in desired_ids:
            if doc_id not in current_by_doc_id:
                sesion.docentes_links.append(
                    SesionClaseDocenteORM(docente_id=doc_id, es_override_manual=False)
                )
        sesion.tiene_ndoc = len(desired_ids) == 0

    def _create_session_orm(
        self,
        grupo: GrupoORM,
        card: ParsedSessionCard,
        ubicacion: UbicacionORM,
        teachers_cache: dict[str, DocenteORM],
        counters: dict[str, int],
        *,
        status: ReconciliationStatus,
        active: bool = True,
    ) -> SesionClaseORM:
        sesion = SesionClaseORM(
            grupo_id=grupo.id,
            ubicacion_id=ubicacion.id,
            dia_semana=card.day_of_week,
            hora_inicio_min=card.hora_inicio_min,
            hora_fin_min=card.hora_fin_min,
            hora_texto_raw=card.hora_texto_raw,
            fecha_inicio=card.fecha_inicio,
            fecha_fin=card.fecha_fin,
            tiene_ndoc=card.tiene_ndoc,
            session_fingerprint=card.session_fingerprint,
            activa_en_ultima_oferta=active,
            reconciliacion_estado=status.value,
            es_override_manual=False,
            fuente_pagina_inicio=card.page_start,
            fuente_pagina_fin=card.page_end,
            bbox_json=json.dumps(card.bbox, ensure_ascii=False),
            texto_crudo=card.raw_text,
        )
        self._session.add(sesion)
        self._session.flush()
        self._sync_session_teachers(sesion, card.teacher_identifications, teachers_cache, counters)
        return sesion

    # --- Ingesta y reconciliacion multi-etapa (4 etapas) ---

    def ingest_offer(
        self,
        doc: ParsedOfferDocument,
        *,
        es_objetivo: bool = False,
        es_historico: bool = False,
    ) -> ReconciliationSummary:
        """Persiste una oferta Academusoft o ejecuta reconciliacion en 4 etapas si ya existe el periodo."""
        counters: dict[str, int] = defaultdict(int)
        warnings: list[ImportWarning] = list(doc.warnings)

        source_doc = self._get_or_create_source_doc(doc)
        periodo, es_reimportacion = self._get_or_create_period(
            doc, es_objetivo=es_objetivo, es_historico=es_historico
        )

        # 1. Registrar/enriquecer directorio de docentes del encabezado del PDF
        teachers_cache: dict[str, DocenteORM] = {}
        for t_entry in doc.teachers:
            t_orm = self._get_or_create_teacher(
                t_entry.identificacion,
                t_entry.nombre_completo,
                origen="listado_pdf",
                counters=counters,
            )
            teachers_cache[t_entry.identificacion] = t_orm

        # Cargar grupos existentes del periodo para reconciliacion
        existing_groups_list = list(
            self._session.scalars(
                select(GrupoORM)
                .where(GrupoORM.periodo_id == periodo.id)
                .options(
                    selectinload(GrupoORM.asignatura),
                    selectinload(GrupoORM.sesiones).selectinload(SesionClaseORM.ubicacion),
                    selectinload(GrupoORM.sesiones).selectinload(SesionClaseORM.docentes_links),
                )
            ).all()
        )
        existing_groups_map: dict[tuple[str, str], GrupoORM] = {
            (g.asignatura.codigo, g.codigo_canonico): g for g in existing_groups_list
        }
        seen_group_keys: set[tuple[str, str]] = set()

        total_groups = 0
        total_sessions = 0

        for subj in doc.subjects:
            subj_orm = self._get_or_create_subject(
                subj.codigo, subj.nombre, subj.estado, subj.es_especial_upc
            )
            cards_by_group: dict[str, list[ParsedSessionCard]] = defaultdict(list)
            for card in subj.sessions:
                cards_by_group[card.codigo_canonico].append(card)

            for group_code, group_cards in cards_by_group.items():
                total_groups += 1
                total_sessions += len(group_cards)
                g_key = (subj.codigo, group_code)
                seen_group_keys.add(g_key)

                rep = group_cards[0]
                grupo = existing_groups_map.get(g_key)
                if grupo is None:
                    grupo = GrupoORM(
                        periodo_id=periodo.id,
                        asignatura_id=subj_orm.id,
                        numero_grupo=rep.numero_grupo,
                        etiqueta_sede=rep.etiqueta_sede,
                        codigo_canonico=rep.codigo_canonico,
                        categoria_grupo=rep.categoria_grupo.value,
                        disciplina_detectada=rep.disciplina_detectada,
                        activo_en_ultima_oferta=True,
                        es_override_manual=False,
                    )
                    self._session.add(grupo)
                    self._session.flush()
                    for card in group_cards:
                        ubic = self._get_or_create_location(
                            card.raw_location,
                            card.canonical_location,
                            card.zona_sede.value,
                            card.es_nref,
                        )
                        self._create_session_orm(
                            grupo,
                            card,
                            ubic,
                            teachers_cache,
                            counters,
                            status=ReconciliationStatus.NUEVA
                            if es_reimportacion
                            else ReconciliationStatus.CONCILIADA,
                        )
                        counters["sesiones_nuevas"] += 1
                else:
                    # Re-importacion sobre grupo existente: preservar overrides manuales
                    grupo.activo_en_ultima_oferta = True
                    if not grupo.es_override_manual:
                        grupo.categoria_grupo = rep.categoria_grupo.value
                        if rep.disciplina_detectada and not grupo.disciplina_detectada:
                            grupo.disciplina_detectada = rep.disciplina_detectada

                    self._reconcile_group_sessions(
                        grupo=grupo,
                        incoming_cards=group_cards,
                        teachers_cache=teachers_cache,
                        counters=counters,
                        warnings=warnings,
                    )

        # Etapa 4 (grupos ausentes en la nueva oferta): baja logica segura (nunca borrado fisico)
        # Los grupos creados o marcados manualmente (es_override_manual=True) se preservan intactos.
        if es_reimportacion:
            for g_key, existing_g in existing_groups_map.items():
                if (
                    g_key not in seen_group_keys
                    and existing_g.activo_en_ultima_oferta
                    and not existing_g.es_override_manual
                ):
                    existing_g.activo_en_ultima_oferta = False
                    for ses in existing_g.sesiones:
                        if ses.activa_en_ultima_oferta and not ses.es_override_manual:
                            ses.activa_en_ultima_oferta = False
                            ses.reconciliacion_estado = (
                                ReconciliationStatus.AUSENTE_EN_ULTIMA_OFERTA.value
                            )
                            counters["sesiones_ausentes"] += 1
                    warnings.append(
                        ImportWarning(
                            code="GROUP_ABSENT_IN_NEW_OFFER",
                            message=(
                                f"Grupo {g_key[0]} {g_key[1]} no aparece en la nueva oferta; "
                                "marcado inactivo sin borrado fisico."
                            ),
                            subject_code=g_key[0],
                            group_code=g_key[1],
                        )
                    )

        registro = RegistroImportacionORM(
            fuente_documento_id=source_doc.id,
            periodo_id=periodo.id,
            estado="completada_con_advertencias" if warnings else "completada",
            asignaturas_detectadas=len(doc.subjects),
            grupos_detectados=total_groups,
            sesiones_detectadas=total_sessions,
            advertencias_json=json.dumps(
                [
                    {
                        "code": w.code,
                        "message": w.message,
                        "page": w.page,
                        "subject_code": w.subject_code,
                        "group_code": w.group_code,
                    }
                    for w in warnings
                ],
                ensure_ascii=False,
            ),
        )
        self._session.add(registro)
        self._session.flush()

        return ReconciliationSummary(
            periodo_id=periodo.id,
            registro_importacion_id=registro.id,
            es_reimportacion=es_reimportacion,
            asignaturas_procesadas=len(doc.subjects),
            grupos_procesados=total_groups,
            sesiones_totales=total_sessions,
            sesiones_exactas=counters["sesiones_exactas"],
            sesiones_estructurales=counters["sesiones_estructurales"],
            sesiones_ambiguas=counters["sesiones_ambiguas"],
            sesiones_nuevas=counters["sesiones_nuevas"],
            sesiones_ausentes=counters["sesiones_ausentes"],
            docentes_nuevos=counters["docentes_nuevos"],
            docentes_enriquecidos=counters["docentes_enriquecidos"],
            advertencias=warnings,
        )

    def _reconcile_group_sessions(
        self,
        *,
        grupo: GrupoORM,
        incoming_cards: list[ParsedSessionCard],
        teachers_cache: dict[str, DocenteORM],
        counters: dict[str, int],
        warnings: list[ImportWarning],
    ) -> None:
        """Reconciliacion multi-etapa (4 etapas) preservando IDs y overrides manuales."""
        active_existing = [s for s in grupo.sesiones if s.activa_en_ultima_oferta]
        unmatched_existing: list[SesionClaseORM] = list(active_existing)
        unmatched_incoming: list[ParsedSessionCard] = list(incoming_cards)

        # --- Etapa 1: Coincidencia exacta 1:1 por session_fingerprint ---
        existing_by_fp: dict[str, list[SesionClaseORM]] = defaultdict(list)
        for ses in unmatched_existing:
            existing_by_fp[ses.session_fingerprint].append(ses)

        still_incoming: list[ParsedSessionCard] = []
        matched_existing_ids: set[int] = set()
        for card in unmatched_incoming:
            candidates = existing_by_fp.get(card.session_fingerprint)
            if candidates:
                ses = candidates.pop(0)
                matched_existing_ids.add(ses.id)
                self._update_session_traceability_and_teachers(
                    ses, card, teachers_cache, counters
                )
                ses.reconciliacion_estado = ReconciliationStatus.CONCILIADA.value
                ses.activa_en_ultima_oferta = True
                counters["sesiones_exactas"] += 1
            else:
                still_incoming.append(card)

        unmatched_existing = [s for s in unmatched_existing if s.id not in matched_existing_ids]
        unmatched_incoming = still_incoming

        # --- Etapa 2: Coincidencia estructural fuerte (1:1 univoca) ---
        # 2a) Mismo (dia_semana, hora_inicio_min, hora_fin_min) -> cambio de aula/vigencia/docente
        unmatched_existing, unmatched_incoming = self._match_structural_unique(
            unmatched_existing,
            unmatched_incoming,
            key_existing=lambda s: (s.dia_semana, s.hora_inicio_min, s.hora_fin_min),
            key_incoming=lambda c: (c.day_of_week, c.hora_inicio_min, c.hora_fin_min),
            reason="cambio de ubicacion/vigencia en misma franja horaria",
            grupo=grupo,
            teachers_cache=teachers_cache,
            counters=counters,
            warnings=warnings,
        )

        # 2b) Mismo (dia_semana, ubicacion_canonica) (excluyendo NREF) -> ajuste de franja
        unmatched_existing, unmatched_incoming = self._match_structural_unique(
            unmatched_existing,
            unmatched_incoming,
            key_existing=lambda s: (
                (s.dia_semana, s.ubicacion.nombre_canonico) if not s.ubicacion.es_nref else None
            ),
            key_incoming=lambda c: (
                (c.day_of_week, c.canonical_location) if not c.es_nref else None
            ),
            reason="ajuste de franja horaria en misma ubicacion y dia",
            grupo=grupo,
            teachers_cache=teachers_cache,
            counters=counters,
            warnings=warnings,
        )

        # --- Etapa 3: Deteccion de coincidencias ambiguas (mismo dia o multiples cambios simultaneos) ---
        existing_by_day: dict[int, list[SesionClaseORM]] = defaultdict(list)
        incoming_by_day: dict[int, list[ParsedSessionCard]] = defaultdict(list)
        for s in unmatched_existing:
            existing_by_day[s.dia_semana].append(s)
        for c in unmatched_incoming:
            incoming_by_day[c.day_of_week].append(c)

        ambiguous_days = {
            day
            for day in set(existing_by_day) & set(incoming_by_day)
            if len(existing_by_day[day]) > 0 and len(incoming_by_day[day]) > 0
        }
        # Tambien es ambiguo si quedan simultaneamente existentes y entrantes en distintos dias sin 1:1
        cross_day_ambiguous = (
            not ambiguous_days and len(unmatched_existing) > 0 and len(unmatched_incoming) > 0
        )

        ambiguous_existing_ids: set[int] = set()
        ambiguous_incoming_idx: set[int] = set()

        if ambiguous_days or cross_day_ambiguous:
            for ses in unmatched_existing:
                if cross_day_ambiguous or ses.dia_semana in ambiguous_days:
                    ses.reconciliacion_estado = ReconciliationStatus.PENDIENTE_REVISION.value
                    ambiguous_existing_ids.add(ses.id)
                    counters["sesiones_ambiguas"] += 1
            for idx, card in enumerate(unmatched_incoming):
                if cross_day_ambiguous or card.day_of_week in ambiguous_days:
                    ubic = self._get_or_create_location(
                        card.raw_location,
                        card.canonical_location,
                        card.zona_sede.value,
                        card.es_nref,
                    )
                    self._create_session_orm(
                        grupo,
                        card,
                        ubic,
                        teachers_cache,
                        counters,
                        status=ReconciliationStatus.PENDIENTE_REVISION,
                        active=False,
                    )
                    ambiguous_incoming_idx.add(idx)
                    counters["sesiones_ambiguas"] += 1
            warnings.append(
                ImportWarning(
                    code="AMBIGUOUS_RECONCILIATION",
                    message=(
                        f"Coincidencia ambigua en {grupo.asignatura.codigo} {grupo.codigo_canonico}: "
                        "se marcaron las sesiones como pendientes de revision sin fusion silenciosa."
                    ),
                    subject_code=grupo.asignatura.codigo,
                    group_code=grupo.codigo_canonico,
                )
            )

        # --- Etapa 4: Altas nuevas y bajas logicas seguras ---
        for idx, card in enumerate(unmatched_incoming):
            if idx in ambiguous_incoming_idx:
                continue
            ubic = self._get_or_create_location(
                card.raw_location,
                card.canonical_location,
                card.zona_sede.value,
                card.es_nref,
            )
            self._create_session_orm(
                grupo,
                card,
                ubic,
                teachers_cache,
                counters,
                status=ReconciliationStatus.NUEVA,
            )
            counters["sesiones_nuevas"] += 1

        for ses in unmatched_existing:
            if ses.id in ambiguous_existing_ids:
                continue
            if ses.es_override_manual and ses.fuente_pagina_inicio == 0:
                continue
            ses.activa_en_ultima_oferta = False
            ses.reconciliacion_estado = ReconciliationStatus.AUSENTE_EN_ULTIMA_OFERTA.value
            counters["sesiones_ausentes"] += 1

    def _match_structural_unique(
        self,
        unmatched_existing: list[SesionClaseORM],
        unmatched_incoming: list[ParsedSessionCard],
        *,
        key_existing: Any,
        key_incoming: Any,
        reason: str,
        grupo: GrupoORM,
        teachers_cache: dict[str, DocenteORM],
        counters: dict[str, int],
        warnings: list[ImportWarning],
    ) -> tuple[list[SesionClaseORM], list[ParsedSessionCard]]:
        ex_groups: dict[Any, list[SesionClaseORM]] = defaultdict(list)
        in_groups: dict[Any, list[ParsedSessionCard]] = defaultdict(list)

        for s in unmatched_existing:
            k = key_existing(s)
            if k is not None:
                ex_groups[k].append(s)
        for c in unmatched_incoming:
            k = key_incoming(c)
            if k is not None:
                in_groups[k].append(c)

        matched_ex_ids: set[int] = set()
        matched_in_objs: set[int] = set()

        for key, ex_list in ex_groups.items():
            in_list = in_groups.get(key)
            if in_list is not None and len(ex_list) == 1 and len(in_list) == 1:
                ses = ex_list[0]
                card = in_list[0]
                matched_ex_ids.add(ses.id)
                matched_in_objs.add(id(card))

                if not ses.es_override_manual:
                    ubic = self._get_or_create_location(
                        card.raw_location,
                        card.canonical_location,
                        card.zona_sede.value,
                        card.es_nref,
                    )
                    ses.ubicacion_id = ubic.id
                    ses.hora_inicio_min = card.hora_inicio_min
                    ses.hora_fin_min = card.hora_fin_min
                    ses.hora_texto_raw = card.hora_texto_raw
                    ses.fecha_inicio = card.fecha_inicio
                    ses.fecha_fin = card.fecha_fin
                    ses.session_fingerprint = card.session_fingerprint

                self._update_session_traceability_and_teachers(
                    ses, card, teachers_cache, counters
                )
                ses.reconciliacion_estado = ReconciliationStatus.CONCILIADA.value
                ses.activa_en_ultima_oferta = True
                counters["sesiones_estructurales"] += 1
                warnings.append(
                    ImportWarning(
                        code="STRUCTURAL_RECONCILIATION_APPLIED",
                        message=(
                            f"Reconciliacion estructural ({reason}) en "
                            f"{grupo.asignatura.codigo} {grupo.codigo_canonico} (sesion #{ses.id})."
                        ),
                        subject_code=grupo.asignatura.codigo,
                        group_code=grupo.codigo_canonico,
                    )
                )

        rem_ex = [s for s in unmatched_existing if s.id not in matched_ex_ids]
        rem_in = [c for c in unmatched_incoming if id(c) not in matched_in_objs]
        return rem_ex, rem_in

    def _update_session_traceability_and_teachers(
        self,
        ses: SesionClaseORM,
        card: ParsedSessionCard,
        teachers_cache: dict[str, DocenteORM],
        counters: dict[str, int],
    ) -> None:
        ses.fuente_pagina_inicio = card.page_start
        ses.fuente_pagina_fin = card.page_end
        ses.bbox_json = json.dumps(card.bbox, ensure_ascii=False)
        ses.texto_crudo = card.raw_text
        self._sync_session_teachers(ses, card.teacher_identifications, teachers_cache, counters)

    # --- Overrides manuales (preservados en futuras re-importaciones) ---

    def apply_manual_session_override(
        self,
        session_id: int,
        *,
        location_name: str | None = None,
        teacher_identifications: list[str] | None = None,
    ) -> None:
        ses = self._session.scalar(
            select(SesionClaseORM)
            .where(SesionClaseORM.id == session_id)
            .options(selectinload(SesionClaseORM.docentes_links))
        )
        if ses is None:
            raise ValueError(f"Sesion #{session_id} no encontrada.")

        ses.es_override_manual = True
        if location_name is not None:
            canonical, zone, is_nref = normalize_location(location_name)
            ubic = self._get_or_create_location(location_name, canonical, zone.value, is_nref)
            ses.ubicacion_id = ubic.id

        if teacher_identifications is not None:
            ses.docentes_links.clear()
            self._session.flush()
            counters: dict[str, int] = defaultdict(int)
            for tid in teacher_identifications:
                doc = self._get_or_create_teacher(tid, None, origen="manual", counters=counters)
                ses.docentes_links.append(
                    SesionClaseDocenteORM(docente_id=doc.id, es_override_manual=True)
                )
            ses.tiene_ndoc = len(teacher_identifications) == 0
        self._session.flush()

    # --- Consultas para Historico y UI ---

    def list_periods(self) -> list[dict[str, Any]]:
        """Lista periodos con conteos agregados en una sola consulta SQL (sin N+1 lazy)."""
        rows = self._session.execute(
            select(
                PeriodoAcademicoORM,
                func.count(GrupoORM.id).label("grupos_count"),
                func.count(func.distinct(GrupoORM.asignatura_id)).label("asignaturas_count"),
            )
            .outerjoin(GrupoORM, GrupoORM.periodo_id == PeriodoAcademicoORM.id)
            .group_by(PeriodoAcademicoORM.id)
            .order_by(
                PeriodoAcademicoORM.anio.desc(),
                PeriodoAcademicoORM.semestre.desc(),
            )
        ).all()
        return [
            {
                "id": p.id,
                "codigo": p.codigo,
                "anio": p.anio,
                "semestre": p.semestre,
                "programa": p.programa,
                "pensum": p.pensum,
                "es_objetivo": p.es_objetivo,
                "es_historico": p.es_historico,
                "asignaturas_count": int(subjects_count or 0),
                "grupos_count": int(groups_count or 0),
            }
            for p, groups_count, subjects_count in rows
        ]

    def list_period_groups_detailed(self, periodo_id: int) -> list[dict[str, Any]]:
        groups = self._session.scalars(
            select(GrupoORM)
            .where(GrupoORM.periodo_id == periodo_id)
            .options(
                selectinload(GrupoORM.periodo),
                selectinload(GrupoORM.asignatura),
                selectinload(GrupoORM.sesiones).selectinload(SesionClaseORM.ubicacion),
                selectinload(GrupoORM.sesiones)
                .selectinload(SesionClaseORM.docentes_links)
                .selectinload(SesionClaseDocenteORM.docente),
            )
        ).all()

        result: list[dict[str, Any]] = []
        for g in groups:
            sessions_data = []
            for s in g.sesiones:
                teachers = [
                    {
                        "id": lnk.docente.id,
                        "identificacion": lnk.docente.identificacion,
                        "nombre_completo": lnk.docente.nombre_completo,
                    }
                    for lnk in s.docentes_links
                ]
                sessions_data.append(
                    {
                        "id": s.id,
                        "dia_semana": s.dia_semana,
                        "hora_inicio_min": s.hora_inicio_min,
                        "hora_fin_min": s.hora_fin_min,
                        "hora_texto_raw": s.hora_texto_raw,
                        "fecha_inicio": s.fecha_inicio.isoformat() if s.fecha_inicio else None,
                        "fecha_fin": s.fecha_fin.isoformat() if s.fecha_fin else None,
                        "ubicacion_id": s.ubicacion.id,
                        "ubicacion_canonica": s.ubicacion.nombre_canonico,
                        "ubicacion_original": s.ubicacion.nombre_original,
                        "zona_sede": s.ubicacion.zona_sede,
                        "es_nref": s.ubicacion.es_nref,
                        "tiene_ndoc": s.tiene_ndoc,
                        "activa_en_ultima_oferta": s.activa_en_ultima_oferta,
                        "reconciliacion_estado": s.reconciliacion_estado,
                        "es_override_manual": s.es_override_manual,
                        "docentes": teachers,
                    }
                )
            result.append(
                {
                    "id": g.id,
                    "periodo_id": g.periodo_id,
                    "periodo_codigo": g.periodo.codigo,
                    "periodo_anio": g.periodo.anio,
                    "periodo_semestre": g.periodo.semestre,
                    "asignatura_id": g.asignatura.id,
                    "asignatura_codigo": g.asignatura.codigo,
                    "asignatura_nombre": g.asignatura.nombre,
                    "es_especial_upc": g.asignatura.es_especial_upc,
                    "numero_grupo": g.numero_grupo,
                    "etiqueta_sede": g.etiqueta_sede,
                    "codigo_canonico": g.codigo_canonico,
                    "categoria_grupo": g.categoria_grupo,
                    "disciplina_detectada": g.disciplina_detectada,
                    "activo_en_ultima_oferta": g.activo_en_ultima_oferta,
                    "sesiones": sessions_data,
                }
            )
        return result

    def list_all_teachers(self) -> list[dict[str, Any]]:
        rows = self._session.scalars(select(DocenteORM).order_by(DocenteORM.identificacion)).all()
        return [
            {
                "id": d.id,
                "identificacion": d.identificacion,
                "nombre_completo": d.nombre_completo,
                "origen_registro": d.origen_registro,
            }
            for d in rows
        ]

    def save_historical_matches(
        self,
        target_periodo_id: int,
        matches: list[CoincidenciaHistorica],
    ) -> int:
        """Persiste inferencias historicas preservando las ya validadas manualmente."""
        target_group_ids = list(
            self._session.scalars(
                select(GrupoORM.id).where(GrupoORM.periodo_id == target_periodo_id)
            ).all()
        )
        if not target_group_ids:
            return 0

        existing = self._session.scalars(
            select(CoincidenciaHistoricaORM).where(
                CoincidenciaHistoricaORM.grupo_objetivo_id.in_(target_group_ids)
            )
        ).all()
        validated_pairs: set[tuple[int, int]] = set()
        for row in existing:
            if row.estado_validacion == ValidationStatus.SUGERIDA.value:
                self._session.delete(row)
            else:
                validated_pairs.add((row.grupo_objetivo_id, row.grupo_historico_id))
        self._session.flush()

        inserted = 0
        for m in matches:
            if (m.grupo_objetivo_id, m.grupo_historico_id) in validated_pairs:
                continue
            self._session.add(
                CoincidenciaHistoricaORM(
                    grupo_objetivo_id=m.grupo_objetivo_id,
                    grupo_historico_id=m.grupo_historico_id,
                    docente_sugerido_id=m.docente_sugerido_id,
                    ubicacion_sugerida_id=m.ubicacion_sugerida_id,
                    disciplina_sugerida=m.disciplina_sugerida,
                    puntaje=round(m.puntaje, 2),
                    nivel_confianza=m.nivel_confianza.value,
                    evidencia_json=json.dumps(m.evidencia, ensure_ascii=False),
                    estado_validacion=ValidationStatus.SUGERIDA.value,
                )
            )
            inserted += 1
        self._session.flush()
        return inserted

    def list_historical_matches(self, target_periodo_id: int) -> list[dict[str, Any]]:
        target_group_ids = list(
            self._session.scalars(
                select(GrupoORM.id).where(GrupoORM.periodo_id == target_periodo_id)
            ).all()
        )
        if not target_group_ids:
            return []

        rows = self._session.scalars(
            select(CoincidenciaHistoricaORM)
            .where(CoincidenciaHistoricaORM.grupo_objetivo_id.in_(target_group_ids))
            .options(
                selectinload(CoincidenciaHistoricaORM.grupo_objetivo).selectinload(
                    GrupoORM.asignatura
                ),
                selectinload(CoincidenciaHistoricaORM.grupo_historico).selectinload(
                    GrupoORM.periodo
                ),
                selectinload(CoincidenciaHistoricaORM.docente_sugerido),
                selectinload(CoincidenciaHistoricaORM.ubicacion_sugerida),
            )
            .order_by(CoincidenciaHistoricaORM.puntaje.desc())
        ).all()

        out: list[dict[str, Any]] = []
        for r in rows:
            ev = json.loads(r.evidencia_json) if r.evidencia_json else {}
            out.append(
                {
                    "id": r.id,
                    "grupo_objetivo_id": r.grupo_objetivo_id,
                    "asignatura_codigo": r.grupo_objetivo.asignatura.codigo,
                    "asignatura_nombre": r.grupo_objetivo.asignatura.nombre,
                    "grupo_objetivo_codigo": r.grupo_objetivo.codigo_canonico,
                    "grupo_historico_id": r.grupo_historico_id,
                    "periodo_origen": r.grupo_historico.periodo.codigo,
                    "grupo_origen_codigo": r.grupo_historico.codigo_canonico,
                    "docente_sugerido_id": r.docente_sugerido_id,
                    "docente_sugerido_identificacion": (
                        r.docente_sugerido.identificacion if r.docente_sugerido else None
                    ),
                    "docente_sugerido_nombre": (
                        r.docente_sugerido.nombre_completo if r.docente_sugerido else None
                    ),
                    "ubicacion_sugerida_id": r.ubicacion_sugerida_id,
                    "ubicacion_sugerida_nombre": (
                        r.ubicacion_sugerida.nombre_canonico if r.ubicacion_sugerida else None
                    ),
                    "zona_sugerida": (
                        r.ubicacion_sugerida.zona_sede if r.ubicacion_sugerida else None
                    ),
                    "disciplina_sugerida": r.disciplina_sugerida,
                    "puntaje": r.puntaje,
                    "nivel_confianza": r.nivel_confianza,
                    "estado_validacion": r.estado_validacion,
                    "es_confirmado_oficial": False,  # Regla estricta: inferencia nunca es oficial
                    "evidencia": ev,
                }
            )
        return out

    def list_ambiguous_reconciliations(self, periodo_id: int) -> list[dict[str, Any]]:
        """Lista grupos del periodo que presentan sesiones pendientes de revision (Etapa 3)."""
        groups = self._session.scalars(
            select(GrupoORM)
            .where(GrupoORM.periodo_id == periodo_id)
            .options(
                selectinload(GrupoORM.asignatura),
                selectinload(GrupoORM.sesiones).selectinload(SesionClaseORM.ubicacion),
                selectinload(GrupoORM.sesiones)
                .selectinload(SesionClaseORM.docentes_links)
                .selectinload(SesionClaseDocenteORM.docente),
            )
            .order_by(GrupoORM.id)
        ).all()

        out: list[dict[str, Any]] = []
        for g in groups:
            pending = [
                s
                for s in g.sesiones
                if s.reconciliacion_estado == ReconciliationStatus.PENDIENTE_REVISION.value
            ]
            if not pending:
                continue

            def _fmt(s: SesionClaseORM) -> dict[str, Any]:
                return {
                    "id": s.id,
                    "dia_semana": s.dia_semana,
                    "hora_inicio_min": s.hora_inicio_min,
                    "hora_fin_min": s.hora_fin_min,
                    "hora_texto_raw": s.hora_texto_raw,
                    "ubicacion_canonica": s.ubicacion.nombre_canonico,
                    "zona_sede": s.ubicacion.zona_sede,
                    "activa_en_ultima_oferta": bool(s.activa_en_ultima_oferta),
                    "docentes": [
                        (lk.docente.nombre_completo or lk.docente.identificacion)
                        for lk in s.docentes_links
                    ],
                }

            previas = [_fmt(s) for s in pending if s.activa_en_ultima_oferta]
            entrantes = [_fmt(s) for s in pending if not s.activa_en_ultima_oferta]
            out.append(
                {
                    "grupo_id": g.id,
                    "periodo_id": g.periodo_id,
                    "asignatura_codigo": g.asignatura.codigo,
                    "asignatura_nombre": g.asignatura.nombre,
                    "codigo_canonico": g.codigo_canonico,
                    "sesiones_previas": previas,
                    "sesiones_entrantes": entrantes,
                }
            )
        return out

    def resolve_ambiguous_group(self, grupo_id: int, resolution: str) -> dict[str, Any]:
        """Resuelve sesiones en estado pendiente_revision preservando trazabilidad sin duplicar."""
        res_clean = resolution.strip().lower()
        if res_clean not in {"adopt_incoming", "keep_existing", "keep_both"}:
            raise ValueError(
                f"Resolucion de ambiguedad invalida: {resolution!r}. "
                "Valores permitidos: adopt_incoming, keep_existing, keep_both."
            )

        grupo = self._session.scalar(
            select(GrupoORM)
            .where(GrupoORM.id == grupo_id)
            .options(
                selectinload(GrupoORM.asignatura),
                selectinload(GrupoORM.sesiones),
            )
        )
        if grupo is None:
            raise ValueError(f"Grupo #{grupo_id} no encontrado.")

        pending = [
            s
            for s in grupo.sesiones
            if s.reconciliacion_estado == ReconciliationStatus.PENDIENTE_REVISION.value
        ]
        previas = [s for s in pending if s.activa_en_ultima_oferta]
        entrantes = [s for s in pending if not s.activa_en_ultima_oferta]

        activated = 0
        archived = 0
        if res_clean == "adopt_incoming":
            for s in previas:
                s.activa_en_ultima_oferta = False
                s.reconciliacion_estado = ReconciliationStatus.AUSENTE_EN_ULTIMA_OFERTA.value
                archived += 1
            for s in entrantes:
                s.activa_en_ultima_oferta = True
                s.reconciliacion_estado = ReconciliationStatus.CONCILIADA.value
                activated += 1
        elif res_clean == "keep_existing":
            for s in previas:
                s.activa_en_ultima_oferta = True
                s.reconciliacion_estado = ReconciliationStatus.CONCILIADA.value
                activated += 1
            for s in entrantes:
                s.activa_en_ultima_oferta = False
                s.reconciliacion_estado = ReconciliationStatus.AUSENTE_EN_ULTIMA_OFERTA.value
                archived += 1
        else:  # keep_both sin duplicar huellas identicas
            seen_fps: set[str] = {
                s.session_fingerprint
                for s in grupo.sesiones
                if s.activa_en_ultima_oferta
                and s.reconciliacion_estado != ReconciliationStatus.PENDIENTE_REVISION.value
            }
            for s in (*previas, *entrantes):
                if s.session_fingerprint in seen_fps:
                    s.activa_en_ultima_oferta = False
                    s.reconciliacion_estado = ReconciliationStatus.AUSENTE_EN_ULTIMA_OFERTA.value
                    archived += 1
                else:
                    seen_fps.add(s.session_fingerprint)
                    s.activa_en_ultima_oferta = True
                    s.reconciliacion_estado = ReconciliationStatus.CONCILIADA.value
                    activated += 1

        self._session.flush()
        return {
            "grupo_id": grupo.id,
            "periodo_id": grupo.periodo_id,
            "asignatura_codigo": grupo.asignatura.codigo,
            "codigo_canonico": grupo.codigo_canonico,
            "resolution": res_clean,
            "sesiones_activadas": activated,
            "sesiones_archivadas": archived,
        }

    def update_match_validation(
        self,
        match_id: int,
        status: ValidationStatus,
        *,
        override_teacher_name: str | None = None,
        override_teacher_id: str | None = None,
    ) -> dict[str, Any]:
        row = self._session.scalar(
            select(CoincidenciaHistoricaORM)
            .where(CoincidenciaHistoricaORM.id == match_id)
            .options(
                selectinload(CoincidenciaHistoricaORM.grupo_objetivo).selectinload(
                    GrupoORM.asignatura
                )
            )
        )
        if row is None:
            raise ValueError(f"Coincidencia historica #{match_id} no encontrada.")

        clean_name = (override_teacher_name or "").strip()
        clean_id = (override_teacher_id or "").strip()
        if clean_name or clean_id:
            if not clean_id:
                slug = re.sub(r"[^A-Z0-9]+", "_", clean_name.upper()).strip("_")[:24] or "MANUAL"
                clean_id = f"MAN-{slug}"
            counters: dict[str, int] = defaultdict(int)
            doc = self._get_or_create_teacher(
                clean_id,
                clean_name or None,
                origen="validacion_manual",
                counters=counters,
            )
            row.docente_sugerido_id = doc.id
            try:
                ev = json.loads(row.evidencia_json) if row.evidencia_json else {}
            except json.JSONDecodeError:
                ev = {}
            ev["docente_editado_manualmente"] = True
            ev["docente_manual_nombre"] = doc.nombre_completo or doc.identificacion
            ev["docente_manual_id"] = doc.identificacion
            row.evidencia_json = json.dumps(ev, ensure_ascii=False)

        row.estado_validacion = status.value
        self._session.flush()
        return {
            "match_id": row.id,
            "periodo_id": int(row.grupo_objetivo.periodo_id),
            "asignatura_codigo": row.grupo_objetivo.asignatura.codigo,
            "status": status.value,
        }

    def delete_period(self, periodo_id: int) -> dict[str, Any]:
        """Elimina un periodo academico y sus registros dependientes respetando todas las FK."""
        periodo = self._session.get(PeriodoAcademicoORM, int(periodo_id))
        if periodo is None:
            raise ValueError(f"Periodo academico #{periodo_id} no encontrado.")

        codigo = str(periodo.codigo)
        es_objetivo = bool(periodo.es_objetivo)

        group_ids = list(
            self._session.scalars(
                select(GrupoORM.id).where(GrupoORM.periodo_id == periodo.id)
            ).all()
        )
        schedule_ids = list(
            self._session.scalars(
                select(HorarioORM.id).where(HorarioORM.periodo_id == periodo.id)
            ).all()
        )

        # 1. Eliminar horarios, versiones y vinculos version_horario_grupos (FK RESTRICT a grupos)
        if schedule_ids:
            version_ids = list(
                self._session.scalars(
                    select(VersionHorarioORM.id).where(
                        VersionHorarioORM.horario_id.in_(schedule_ids)
                    )
                ).all()
            )
            self._session.execute(
                update(HorarioORM)
                .where(HorarioORM.id.in_(schedule_ids))
                .values(version_activa_id=None)
            )
            if version_ids:
                self._session.execute(
                    delete(VersionHorarioGrupoORM).where(
                        VersionHorarioGrupoORM.version_horario_id.in_(version_ids)
                    )
                )
                self._session.execute(
                    delete(VersionHorarioORM).where(VersionHorarioORM.id.in_(version_ids))
                )
            self._session.execute(delete(HorarioORM).where(HorarioORM.id.in_(schedule_ids)))

        if group_ids:
            # Limpiar cualquier referencia residual a grupos del periodo antes de borrar grupos
            self._session.execute(
                delete(VersionHorarioGrupoORM).where(
                    VersionHorarioGrupoORM.grupo_id.in_(group_ids)
                )
            )
            # 2. Eliminar coincidencias historicas donde participen grupos del periodo
            self._session.execute(
                delete(CoincidenciaHistoricaORM).where(
                    or_(
                        CoincidenciaHistoricaORM.grupo_objetivo_id.in_(group_ids),
                        CoincidenciaHistoricaORM.grupo_historico_id.in_(group_ids),
                    )
                )
            )
            # 3. Eliminar sesiones y enlaces docente-sesion de los grupos del periodo
            session_ids = list(
                self._session.scalars(
                    select(SesionClaseORM.id).where(SesionClaseORM.grupo_id.in_(group_ids))
                ).all()
            )
            if session_ids:
                self._session.execute(
                    delete(SesionClaseDocenteORM).where(
                        SesionClaseDocenteORM.sesion_clase_id.in_(session_ids)
                    )
                )
                self._session.execute(
                    delete(SesionClaseORM).where(SesionClaseORM.id.in_(session_ids))
                )
            self._session.execute(delete(GrupoORM).where(GrupoORM.id.in_(group_ids)))

        # 4. Eliminar registros de importacion y finalmente el periodo academico
        self._session.execute(
            delete(RegistroImportacionORM).where(RegistroImportacionORM.periodo_id == periodo.id)
        )
        self._session.execute(
            delete(PeriodoAcademicoORM).where(PeriodoAcademicoORM.id == periodo.id)
        )
        self._session.flush()

        return {
            "periodo_id": int(periodo_id),
            "codigo": codigo,
            "es_objetivo": es_objetivo,
            "grupos_eliminados": len(group_ids),
            "horarios_eliminados": len(schedule_ids),
        }
