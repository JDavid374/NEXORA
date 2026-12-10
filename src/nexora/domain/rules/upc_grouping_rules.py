"""Reglas puras especificas de la UPC: co-ocurrencia UPC08 (Deporte) + UPC09 (Arte/Bellas Artes)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from nexora.domain.entities.schedule import CandidateGroup
from nexora.domain.rules.overlap_rules import DAY_NAMES_ES, groups_conflict

UPC08_CODE = "UPC08"
UPC09_CODE = "UPC09"
UPC_DISCIPLINE_CODES = frozenset({UPC08_CODE, UPC09_CODE})
UPC_EXCLUSIVE_CODES = frozenset({UPC09_CODE})


def group_effective_discipline(group: CandidateGroup) -> tuple[str | None, bool]:
    """Devuelve (disciplina_efectiva, es_oficial) priorizando dato oficial sobre inferencia historica."""
    if group.disciplina_detectada and group.disciplina_detectada.strip():
        return group.disciplina_detectada.strip(), True
    if group.disciplina_inferida and group.disciplina_inferida.strip():
        return group.disciplina_inferida.strip(), False
    return None, False


def group_matches_selected_disciplines(
    group: CandidateGroup,
    selected_disciplines: Sequence[str],
) -> bool:
    """Indica si el grupo pertenece a alguna de las disciplinas elegidas por el usuario."""
    wanted = {d.strip().upper() for d in selected_disciplines if d.strip()}
    if not wanted:
        return True
    candidates: set[str] = set()
    if group.disciplina_detectada and group.disciplina_detectada.strip():
        candidates.add(group.disciplina_detectada.strip().upper())
    if group.disciplina_inferida and group.disciplina_inferida.strip():
        candidates.add(group.disciplina_inferida.strip().upper())
    return bool(candidates & wanted)


@dataclass(frozen=True, slots=True)
class UpcPairCompatibility:
    """Evaluacion de compatibilidad en el mismo dia entre un grupo de UPC08 y uno de UPC09."""

    compatible_same_day: bool
    shared_day: int | None
    free_minutes_between: int | None
    summary: str


def is_upc_special_pair(subject_codes: Sequence[str]) -> bool:
    """Indica si el estudiante selecciono conjuntamente UPC08 y UPC09."""
    normalized = {c.strip().upper() for c in subject_codes}
    return UPC08_CODE in normalized and UPC09_CODE in normalized


def evaluate_upc08_upc09_pair(
    g_upc08: CandidateGroup,
    g_upc09: CandidateGroup,
    *,
    min_gap_min: int = 0,
    campus_buffer_min: int = 30,
    use_inferred_zones: bool = True,
) -> UpcPairCompatibility:
    """Evalua si un par de grupos (UPC08, UPC09) cae en el mismo dia respetando el buffer configurado.

    No inventa tiempos de desplazamiento geografico: usa estrictamente el margen de
    transicion entre zonas configurado por el usuario (`campus_buffer_min`).
    """
    shared_days = sorted(g_upc08.days & g_upc09.days)
    if not shared_days:
        return UpcPairCompatibility(
            compatible_same_day=False,
            shared_day=None,
            free_minutes_between=None,
            summary="UPC08 y UPC09 en días distintos.",
        )

    conflict = groups_conflict(
        g_upc08,
        g_upc09,
        min_gap_min=min_gap_min,
        campus_buffer_min=campus_buffer_min,
        use_inferred_zones=use_inferred_zones,
    )
    if conflict is not None:
        return UpcPairCompatibility(
            compatible_same_day=False,
            shared_day=shared_days[0],
            free_minutes_between=None,
            summary=conflict.mensaje,
        )

    # Calcular tiempo libre real entre las sesiones del dia compartido
    best_day = shared_days[0]
    min_free: int | None = None
    for day in shared_days:
        s8_list = [s for s in g_upc08.sesiones if s.dia_semana == day]
        s9_list = [s for s in g_upc09.sesiones if s.dia_semana == day]
        for s8 in s8_list:
            for s9 in s9_list:
                gap = (
                    s9.hora_inicio_min - s8.hora_fin_min
                    if s8.hora_fin_min <= s9.hora_inicio_min
                    else s8.hora_inicio_min - s9.hora_fin_min
                )
                if gap >= 0 and (min_free is None or gap < min_free):
                    min_free = gap
                    best_day = day

    day_label = DAY_NAMES_ES.get(best_day, f"Día {best_day}")
    free_txt = f"{min_free} min libres entre ambas" if min_free is not None else "sin cruces"
    return UpcPairCompatibility(
        compatible_same_day=True,
        shared_day=best_day,
        free_minutes_between=min_free,
        summary=f"Agrupa UPC08 y UPC09 el {day_label.lower()} ({free_txt}).",
    )
