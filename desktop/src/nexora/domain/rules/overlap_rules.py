"""Reglas puras de dominio para validacion determinista de cruces, vigencias y restricciones duras."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date

from nexora.domain.entities.schedule import (
    CandidateGroup,
    CandidateSession,
    ConflictDetail,
    ForbiddenTimeWindow,
    format_minutes_hhmm,
)
from nexora.domain.enums.domain_enums import LocationZone
from nexora.domain.value_objects.date_validity import DateValidity

DAY_NAMES_ES: dict[int, str] = {
    1: "Lunes",
    2: "Martes",
    3: "Miércoles",
    4: "Jueves",
    5: "Viernes",
    6: "Sábado",
    7: "Domingo",
}

_NON_PHYSICAL_ZONES = frozenset({LocationZone.VIRTUAL, LocationZone.SIN_RECURSO})


def dates_overlap(
    start_a: date | None,
    end_a: date | None,
    start_b: date | None,
    end_b: date | None,
) -> bool:
    """Indica si dos rangos de vigencia de fechas se solapan.

    Si alguna sesion no declara fechas de vigencia explicitas, se asume de forma
    conservadora que cubre todo el semestre y por tanto puede coincidir.
    """
    if start_a is None or end_a is None or start_b is None or end_b is None:
        return True
    if start_a <= end_a and start_b <= end_b:
        return DateValidity(start_a, end_a).overlaps(DateValidity(start_b, end_b))
    return start_a <= end_b and start_b <= end_a


def zones_require_transition(zone_a: LocationZone, zone_b: LocationZone) -> bool:
    """Determina si dos zonas fisicas distintas requieren margen de transicion entre sedes."""
    if zone_a == zone_b:
        return False
    return zone_a not in _NON_PHYSICAL_ZONES and zone_b not in _NON_PHYSICAL_ZONES


def required_transition_buffer(
    zone_a: LocationZone,
    zone_b: LocationZone,
    *,
    min_gap_min: int = 0,
    campus_buffer_min: int = 30,
) -> int:
    """Devuelve el margen minimo en minutos entre dos sesiones consecutivas."""
    if zones_require_transition(zone_a, zone_b):
        return max(min_gap_min, campus_buffer_min)
    return max(0, min_gap_min)


def effective_zone_for_session(
    session: CandidateSession,
    group: CandidateGroup | None = None,
    *,
    use_inferred_zone: bool = True,
) -> LocationZone:
    """Retorna la zona efectiva de una sesion, usando zona inferida solo si esta en NREF."""
    if session.zona_sede != LocationZone.SIN_RECURSO:
        return session.zona_sede
    if use_inferred_zone and group is not None and group.ubicacion_inferida_zona is not None:
        return group.ubicacion_inferida_zona
    return session.zona_sede


def sessions_conflict(
    s1: CandidateSession,
    s2: CandidateSession,
    *,
    min_gap_min: int = 0,
    campus_buffer_min: int = 30,
    zone_a_override: LocationZone | None = None,
    zone_b_override: LocationZone | None = None,
) -> ConflictDetail | None:
    """Verifica si dos sesiones chocan por traslape horario o falta de margen entre sedes."""
    if s1.dia_semana != s2.dia_semana:
        return None
    if not dates_overlap(s1.fecha_inicio, s1.fecha_fin, s2.fecha_inicio, s2.fecha_fin):
        return None

    za = zone_a_override if zone_a_override is not None else s1.zona_sede
    zb = zone_b_override if zone_b_override is not None else s2.zona_sede
    margin = required_transition_buffer(
        za, zb, min_gap_min=min_gap_min, campus_buffer_min=campus_buffer_min
    )

    direct_overlap = s1.hora_inicio_min < s2.hora_fin_min and s2.hora_inicio_min < s1.hora_fin_min
    buffered_overlap = (
        s1.hora_inicio_min < (s2.hora_fin_min + margin)
        and s2.hora_inicio_min < (s1.hora_fin_min + margin)
    )
    if not buffered_overlap:
        return None

    day_name = DAY_NAMES_ES.get(s1.dia_semana, f"Día {s1.dia_semana}")
    range_a = f"{format_minutes_hhmm(s1.hora_inicio_min)}-{format_minutes_hhmm(s1.hora_fin_min)}"
    range_b = f"{format_minutes_hhmm(s2.hora_inicio_min)}-{format_minutes_hhmm(s2.hora_fin_min)}"

    if direct_overlap:
        return ConflictDetail(
            tipo="SOLAPAMIENTO_HORARIO",
            asignatura_a=s1.asignatura_codigo,
            grupo_a=s1.codigo_canonico,
            asignatura_b=s2.asignatura_codigo,
            grupo_b=s2.codigo_canonico,
            dia_semana=s1.dia_semana,
            franja_texto=f"{day_name} {range_a} vs {range_b}",
            mensaje=(
                f"Cruce directo el {day_name}: {s1.asignatura_codigo} ({s1.codigo_canonico}, "
                f"{range_a}) se superpone con {s2.asignatura_codigo} ({s2.codigo_canonico}, "
                f"{range_b})."
            ),
        )

    return ConflictDetail(
        tipo="BUFFER_ZONA",
        asignatura_a=s1.asignatura_codigo,
        grupo_a=s1.codigo_canonico,
        asignatura_b=s2.asignatura_codigo,
        grupo_b=s2.codigo_canonico,
        dia_semana=s1.dia_semana,
        franja_texto=f"{day_name} {range_a} / {range_b}",
        mensaje=(
            f"Margen insuficiente el {day_name} ({margin} min requeridos entre {za.value} y "
            f"{zb.value}): {s1.asignatura_codigo} ({range_a}) y {s2.asignatura_codigo} ({range_b})."
        ),
    )


def groups_conflict(
    g1: CandidateGroup,
    g2: CandidateGroup,
    *,
    min_gap_min: int = 0,
    campus_buffer_min: int = 30,
    use_inferred_zones: bool = True,
) -> ConflictDetail | None:
    """Verifica si cualquier par de sesiones entre dos grupos genera conflicto."""
    for s1 in g1.sesiones:
        z1 = effective_zone_for_session(s1, g1, use_inferred_zone=use_inferred_zones)
        for s2 in g2.sesiones:
            z2 = effective_zone_for_session(s2, g2, use_inferred_zone=use_inferred_zones)
            conflict = sessions_conflict(
                s1,
                s2,
                min_gap_min=min_gap_min,
                campus_buffer_min=campus_buffer_min,
                zone_a_override=z1,
                zone_b_override=z2,
            )
            if conflict is not None:
                return conflict
    return None


def session_hard_time_violations(
    session: CandidateSession,
    *,
    excluded_days: Sequence[int] = (),
    hard_start_min: int | None = None,
    hard_end_min: int | None = None,
    forbidden_windows: Sequence[ForbiddenTimeWindow] = (),
) -> list[ConflictDetail]:
    """Comprueba si una sesion viola dias excluidos, rango duro o franjas prohibidas."""
    violations: list[ConflictDetail] = []
    day_name = DAY_NAMES_ES.get(session.dia_semana, f"Día {session.dia_semana}")
    range_txt = (
        f"{format_minutes_hhmm(session.hora_inicio_min)}-"
        f"{format_minutes_hhmm(session.hora_fin_min)}"
    )

    if session.dia_semana in excluded_days:
        violations.append(
            ConflictDetail(
                tipo="DIA_EXCLUIDO",
                asignatura_a=session.asignatura_codigo,
                grupo_a=session.codigo_canonico,
                asignatura_b=None,
                grupo_b=None,
                dia_semana=session.dia_semana,
                franja_texto=f"{day_name} {range_txt}",
                mensaje=(
                    f"{session.asignatura_codigo} ({session.codigo_canonico}) tiene clase el "
                    f"{day_name}, marcado como día excluido."
                ),
            )
        )

    if hard_start_min is not None and session.hora_inicio_min < hard_start_min:
        violations.append(
            ConflictDetail(
                tipo="RANGO_DURO",
                asignatura_a=session.asignatura_codigo,
                grupo_a=session.codigo_canonico,
                asignatura_b=None,
                grupo_b=None,
                dia_semana=session.dia_semana,
                franja_texto=f"{day_name} {range_txt}",
                mensaje=(
                    f"{session.asignatura_codigo} ({session.codigo_canonico}) inicia a las "
                    f"{format_minutes_hhmm(session.hora_inicio_min)}, antes del límite mínimo "
                    f"obligatorio ({format_minutes_hhmm(hard_start_min)})."
                ),
            )
        )

    if hard_end_min is not None and session.hora_fin_min > hard_end_min:
        violations.append(
            ConflictDetail(
                tipo="RANGO_DURO",
                asignatura_a=session.asignatura_codigo,
                grupo_a=session.codigo_canonico,
                asignatura_b=None,
                grupo_b=None,
                dia_semana=session.dia_semana,
                franja_texto=f"{day_name} {range_txt}",
                mensaje=(
                    f"{session.asignatura_codigo} ({session.codigo_canonico}) termina a las "
                    f"{format_minutes_hhmm(session.hora_fin_min)}, después del límite máximo "
                    f"obligatorio ({format_minutes_hhmm(hard_end_min)})."
                ),
            )
        )

    for win in forbidden_windows:
        if win.dia_semana is not None and win.dia_semana != session.dia_semana:
            continue
        if session.hora_inicio_min < win.hora_fin_min and win.hora_inicio_min < session.hora_fin_min:
            win_txt = (
                f"{format_minutes_hhmm(win.hora_inicio_min)}-"
                f"{format_minutes_hhmm(win.hora_fin_min)}"
            )
            lbl = f" ({win.etiqueta})" if win.etiqueta else ""
            violations.append(
                ConflictDetail(
                    tipo="FRANJA_PROHIBIDA",
                    asignatura_a=session.asignatura_codigo,
                    grupo_a=session.codigo_canonico,
                    asignatura_b=None,
                    grupo_b=None,
                    dia_semana=session.dia_semana,
                    franja_texto=f"{day_name} {range_txt}",
                    mensaje=(
                        f"{session.asignatura_codigo} ({session.codigo_canonico}, {day_name} "
                        f"{range_txt}) toca la franja prohibida {win_txt}{lbl}."
                    ),
                )
            )

    return violations


def validate_schedule_groups(
    groups: Sequence[CandidateGroup],
    *,
    min_gap_min: int = 0,
    campus_buffer_min: int = 30,
    excluded_days: Sequence[int] = (),
    hard_start_min: int | None = None,
    hard_end_min: int | None = None,
    forbidden_windows: Sequence[ForbiddenTimeWindow] = (),
    use_inferred_zones: bool = True,
) -> list[ConflictDetail]:
    """Valida integralmente un conjunto de grupos seleccionados (editor manual y post-check)."""
    conflicts: list[ConflictDetail] = []
    # 1. Restricciones individuales por sesion
    for g in groups:
        for s in g.sesiones:
            conflicts.extend(
                session_hard_time_violations(
                    s,
                    excluded_days=excluded_days,
                    hard_start_min=hard_start_min,
                    hard_end_min=hard_end_min,
                    forbidden_windows=forbidden_windows,
                )
            )
    # 2. Cruces y buffer de zona entre pares de grupos
    group_list = list(groups)
    for i in range(len(group_list)):
        for j in range(i + 1, len(group_list)):
            c = groups_conflict(
                group_list[i],
                group_list[j],
                min_gap_min=min_gap_min,
                campus_buffer_min=campus_buffer_min,
                use_inferred_zones=use_inferred_zones,
            )
            if c is not None:
                conflicts.append(c)
    return conflicts
