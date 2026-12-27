"""Motor de comparacion historica multifactorial (4 factores ponderados, 5 niveles de confianza).

Inferencia transparente de docentes, disciplinas deportivas (UPC08) y aulas/disciplinas
de Bellas Artes (UPC09) a partir de periodos historicos previos.
Regla estricta: ninguna coincidencia historica se etiqueta como asignacion oficial confirmada.
"""

from __future__ import annotations

import re
from collections import defaultdict
from typing import Any

from rapidfuzz import fuzz

from nexora.domain.entities.ingestion import CoincidenciaHistorica
from nexora.domain.enums.domain_enums import ConfidenceLevel, LocationZone, ValidationStatus

_BLOCK_PREFIX_RE = re.compile(r"(BLQ-[A-Z]|BELLAS ARTES|SALA INTERNET|INFORMATICA|LAB|VALLENATA)")


def _period_sort_key(group: dict[str, Any]) -> tuple[int, int]:
    return (int(group.get("periodo_anio", 0)), int(group.get("periodo_semestre", 0)))


def _active_sessions(group: dict[str, Any]) -> list[dict[str, Any]]:
    return [s for s in group.get("sesiones", []) if s.get("activa_en_ultima_oferta", True)]


def _schedule_signature(group: dict[str, Any]) -> set[tuple[int, int, int]]:
    return {
        (
            int(s["dia_semana"]),
            int(s["hora_inicio_min"]),
            int(s["hora_fin_min"]) - int(s["hora_inicio_min"]),
        )
        for s in _active_sessions(group)
    }


def _primary_teacher(group: dict[str, Any]) -> dict[str, Any] | None:
    counts: dict[int, tuple[int, dict[str, Any]]] = {}
    for s in _active_sessions(group):
        for t in s.get("docentes", []):
            tid = int(t["id"])
            prev_n = counts[tid][0] if tid in counts else 0
            counts[tid] = (prev_n + 1, t)
    if not counts:
        return None
    best = max(counts.values(), key=lambda pair: pair[0])
    return best[1]


def _primary_location(group: dict[str, Any]) -> dict[str, Any] | None:
    """Devuelve la ubicacion no-NREF mas representativa del grupo historico."""
    non_nref = [s for s in _active_sessions(group) if not s.get("es_nref", False)]
    if not non_nref:
        return None
    # Preferir ubicaciones con zona especifica (BELLAS_ARTES / DEPORTIVO / PARQUE) si existen
    for s in non_nref:
        if s.get("zona_sede") in {
            LocationZone.BELLAS_ARTES.value,
            LocationZone.PARQUE_LA_VALLENATA.value,
            LocationZone.DEPORTIVO_INTERNO.value,
        }:
            return s
    return non_nref[0]


def _location_similarity(target_sessions: list[dict[str, Any]], hist_sessions: list[dict[str, Any]]) -> float | None:
    """Retorna similitud de ubicacion en [0.0, 1.0], o None si alguno es 100% NREF (peso redistribuible)."""
    t_locs = [s for s in target_sessions if not s.get("es_nref", False)]
    h_locs = [s for s in hist_sessions if not s.get("es_nref", False)]
    if not t_locs or not h_locs:
        return None

    t_names = {str(s["ubicacion_canonica"]) for s in t_locs}
    h_names = {str(s["ubicacion_canonica"]) for s in h_locs}
    if t_names & h_names:
        return 1.0

    t_blocks = {
        m.group(1) for name in t_names if (m := _BLOCK_PREFIX_RE.search(name)) is not None
    }
    h_blocks = {
        m.group(1) for name in h_names if (m := _BLOCK_PREFIX_RE.search(name)) is not None
    }
    if t_blocks & h_blocks:
        return 0.7

    t_zones = {str(s["zona_sede"]) for s in t_locs}
    h_zones = {str(s["zona_sede"]) for s in h_locs}
    if t_zones & h_zones:
        return 0.4

    return 0.0


def _group_identity_similarity(
    target: dict[str, Any],
    hist: dict[str, Any],
) -> float:
    """Similitud [0.0, 1.0] de numero y etiqueta de grupo normalizados."""
    same_num = str(target.get("numero_grupo", "")) == str(hist.get("numero_grupo", ""))
    num_score = 1.0 if same_num else 0.0

    t_label = str(target.get("etiqueta_sede", "")).strip().upper()
    h_label = str(hist.get("etiqueta_sede", "")).strip().upper()

    # En ofertas preliminares (ej. 2027-1 UPC08/UPC09), la etiqueta generica CAMPUS reemplaza
    # el deporte o disciplina cultural; no penalizar el numero exacto cuando eso ocurre.
    if target.get("es_especial_upc") and t_label in {"", "CAMPUS"} and same_num:
        label_score = 0.85
    elif t_label == h_label:
        label_score = 1.0
    elif t_label and h_label:
        label_score = float(fuzz.token_sort_ratio(t_label, h_label)) / 100.0
    else:
        label_score = 0.5

    return 0.70 * num_score + 0.30 * label_score


class HistoricalMatcherService:
    """Calcula coincidencias historicas multifactoriales para grupos de un periodo objetivo."""

    def compute_matches(
        self,
        *,
        target_groups: list[dict[str, Any]],
        historical_groups: list[dict[str, Any]],
    ) -> list[CoincidenciaHistorica]:
        """Genera lista de `CoincidenciaHistorica` evaluando todos los periodos historicos cargados."""
        if not target_groups or not historical_groups:
            return []

        # Ordenar periodos historicos del mas reciente al mas antiguo para ponderacion de recencia
        hist_period_keys = sorted(
            {_period_sort_key(g) for g in historical_groups},
            reverse=True,
        )
        recency_weights_table = (1.00, 0.75, 0.50)
        recency_by_period: dict[tuple[int, int], float] = {
            pkey: (
                recency_weights_table[idx]
                if idx < len(recency_weights_table)
                else 0.35
            )
            for idx, pkey in enumerate(hist_period_keys)
        }

        # Indexar grupos historicos por codigo de asignatura
        hist_by_code: dict[str, list[dict[str, Any]]] = defaultdict(list)
        hist_by_name: list[tuple[str, dict[str, Any]]] = []
        for hg in historical_groups:
            hist_by_code[str(hg["asignatura_codigo"]).upper()].append(hg)
            hist_by_name.append((str(hg["asignatura_nombre"]).upper(), hg))

        all_matches: list[CoincidenciaHistorica] = []

        for tg in target_groups:
            t_code = str(tg["asignatura_codigo"]).upper()
            t_name = str(tg["asignatura_nombre"]).upper()
            candidates = list(hist_by_code.get(t_code, []))

            # Fallback por similitud de nombre RapidFuzz >= 90% si el codigo cambio entre pensums
            if not candidates:
                for h_name, hg in hist_by_name:
                    if fuzz.ratio(t_name, h_name) >= 90.0:
                        candidates.append(hg)

            if not candidates:
                continue

            t_sig = _schedule_signature(tg)
            t_sessions = _active_sessions(tg)

            # Pre-contar consistencia multi-periodo de cada docente para el mismo numero/horario
            teacher_periods_by_num: dict[tuple[str, int], set[tuple[int, int]]] = defaultdict(set)
            for hg in candidates:
                pt = _primary_teacher(hg)
                if pt is not None:
                    teacher_periods_by_num[(str(hg["numero_grupo"]), int(pt["id"]))].add(
                        _period_sort_key(hg)
                    )

            scored_candidates: list[dict[str, Any]] = []
            for hg in candidates:
                h_sig = _schedule_signature(hg)
                h_sessions = _active_sessions(hg)

                # 1. Similitud de patron semanal (Jaccard)
                union = t_sig | h_sig
                sched_sim = (len(t_sig & h_sig) / len(union)) if union else 0.0

                # 2. Similitud de numero y etiqueta de grupo
                grp_sim = _group_identity_similarity(tg, hg)

                # 3. Similitud de ubicacion (neutra si alguno es NREF -> redistribuye peso)
                loc_sim = _location_similarity(t_sessions, h_sessions)

                # 4. Recencia + bono de consistencia multi-periodo
                pkey = _period_sort_key(hg)
                recency = recency_by_period.get(pkey, 0.35)
                pt = _primary_teacher(hg)
                multi_period_hits = (
                    len(teacher_periods_by_num[(str(hg["numero_grupo"]), int(pt["id"]))])
                    if pt is not None
                    else 0
                )
                consistency_bonus = 0.25 if multi_period_hits >= 2 else 0.0
                recency_factor = min(1.0, recency + consistency_bonus)

                if loc_sim is None:
                    # Redistribucion proporcional de 20% hacia horario (40->52%) y grupo (25->33%)
                    score = (
                        52.0 * sched_sim
                        + 33.0 * grp_sim
                        + 15.0 * recency_factor
                    )
                else:
                    score = (
                        40.0 * sched_sim
                        + 25.0 * grp_sim
                        + 20.0 * loc_sim
                        + 15.0 * recency_factor
                    )

                loc_info = _primary_location(hg)
                disciplina = hg.get("disciplina_detectada")
                if not disciplina and tg.get("es_especial_upc"):
                    h_lbl = str(hg.get("etiqueta_sede", "")).strip()
                    if h_lbl and h_lbl.upper() not in {"CAMPUS", "PRIMER SEMESTRE"}:
                        disciplina = h_lbl

                scored_candidates.append(
                    {
                        "hg": hg,
                        "score": round(score, 2),
                        "sched_sim": round(sched_sim, 3),
                        "grp_sim": round(grp_sim, 3),
                        "loc_sim": round(loc_sim, 3) if loc_sim is not None else None,
                        "recency": round(recency_factor, 3),
                        "multi_period_hits": multi_period_hits,
                        "teacher": pt,
                        "location": loc_info,
                        "disciplina": disciplina,
                    }
                )

            scored_candidates.sort(
                key=lambda item: (item["score"], _period_sort_key(item["hg"])),
                reverse=True,
            )

            # Seleccionar mejor candidato por cada docente distinto (o mejor sin docente)
            best_per_teacher: dict[int | None, dict[str, Any]] = {}
            for item in scored_candidates:
                tid = int(item["teacher"]["id"]) if item["teacher"] is not None else None
                if tid not in best_per_teacher:
                    best_per_teacher[tid] = item

            distinct_candidates = sorted(
                best_per_teacher.values(),
                key=lambda item: (item["score"], _period_sort_key(item["hg"])),
                reverse=True,
            )
            if not distinct_candidates:
                continue

            top = distinct_candidates[0]
            top_score = float(top["score"])

            # Deteccion de conflicto: >= 2 docentes distintos con puntaje alto y cercano
            teacher_candidates = [c for c in distinct_candidates if c["teacher"] is not None]
            is_conflict = (
                len(teacher_candidates) >= 2
                and float(teacher_candidates[0]["score"]) >= 60.0
                and float(teacher_candidates[1]["score"]) >= 55.0
                and (
                    float(teacher_candidates[0]["score"]) - float(teacher_candidates[1]["score"])
                    <= 12.0
                )
            )

            if is_conflict:
                # Emitir los candidatos en conflicto (top 2-3) con nivel CONFLICTIVA
                for cand in teacher_candidates[:3]:
                    if float(cand["score"]) < 55.0:
                        break
                    all_matches.append(
                        self._build_match_entity(
                            target_group=tg,
                            cand=cand,
                            level=ConfidenceLevel.CONFLICTIVA,
                            is_conflict=True,
                        )
                    )
            else:
                level = self._classify_score(top_score)
                all_matches.append(
                    self._build_match_entity(
                        target_group=tg,
                        cand=top,
                        level=level,
                        is_conflict=False,
                    )
                )

        return all_matches

    @staticmethod
    def _classify_score(score: float) -> ConfidenceLevel:
        if score >= 80.0:
            return ConfidenceLevel.ALTA
        if score >= 60.0:
            return ConfidenceLevel.MEDIA
        if score >= 40.0:
            return ConfidenceLevel.BAJA
        return ConfidenceLevel.SIN_COINCIDENCIA

    @staticmethod
    def _build_match_entity(
        *,
        target_group: dict[str, Any],
        cand: dict[str, Any],
        level: ConfidenceLevel,
        is_conflict: bool,
    ) -> CoincidenciaHistorica:
        hg = cand["hg"]
        teacher = cand["teacher"]
        loc_info = cand["location"]
        zona_enum: LocationZone | None = None
        if loc_info is not None and loc_info.get("zona_sede"):
            try:
                zona_enum = LocationZone(str(loc_info["zona_sede"]))
            except ValueError:
                zona_enum = None

        evidence = {
            "periodo_origen": hg["periodo_codigo"],
            "grupo_origen": hg["codigo_canonico"],
            "schedule_jaccard": cand["sched_sim"],
            "group_similarity": cand["grp_sim"],
            "location_similarity": cand["loc_sim"],
            "recency_factor": cand["recency"],
            "multi_period_hits": cand["multi_period_hits"],
            "es_conflicto_docente": is_conflict,
            "es_confirmado_oficial": False,
            "resumen": (
                f"Sugerido por {hg['periodo_codigo']} · Grupo {hg['codigo_canonico']} · "
                f"Confianza {level.value.capitalize()} ({cand['score']:.1f} pts)"
            ),
        }

        return CoincidenciaHistorica(
            grupo_objetivo_id=int(target_group["id"]),
            grupo_historico_id=int(hg["id"]),
            puntaje=float(cand["score"]),
            nivel_confianza=level,
            evidencia=evidence,
            docente_sugerido_id=int(teacher["id"]) if teacher is not None else None,
            docente_sugerido_identificacion=(
                str(teacher["identificacion"]) if teacher is not None else None
            ),
            docente_sugerido_nombre=(
                teacher.get("nombre_completo") if teacher is not None else None
            ),
            ubicacion_sugerida_id=(
                int(loc_info["ubicacion_id"]) if loc_info is not None else None
            ),
            ubicacion_sugerida_nombre=(
                str(loc_info["ubicacion_canonica"]) if loc_info is not None else None
            ),
            zona_sugerida=zona_enum,
            disciplina_sugerida=cand["disciplina"],
            periodo_origen_codigo=str(hg["periodo_codigo"]),
            grupo_origen_codigo=str(hg["codigo_canonico"]),
            estado_validacion=ValidationStatus.SUGERIDA,
        )
