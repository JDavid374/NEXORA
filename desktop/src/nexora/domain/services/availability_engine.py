"""Motor determinista transversal de disponibilidad (Jerarquia estricta de 6 niveles)."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from nexora.domain.entities.calendar import (
    CalendarOccurrence,
    CapacidadDiaria,
    DailyAvailabilitySummary,
    DailyLoadWarning,
    EffectiveDailyPolicy,
    FreeSlot,
    StudyTimeWindow,
)
from nexora.domain.enums.domain_enums import CalendarEventType, DailyLoadWarningCode

_DAY_NAME_TO_ISO = {
    "monday": 1,
    "tuesday": 2,
    "wednesday": 3,
    "thursday": 4,
    "friday": 5,
    "saturday": 6,
    "sunday": 7,
}

DEFAULT_STANDARD_ALTERNATIVES: tuple[str, ...] = (
    "Extender la fecha meta reduciendo el margen de seguridad.",
    "Habilitar temporalmente un día de descanso o una franja fuera del horario preferido.",
    "Dividir la jornada o aumentar puntualmente el tope diario para ese día.",
)


def hhmm_to_minutes(hhmm: str) -> int:
    parts = hhmm.strip().split(":")
    return int(parts[0]) * 60 + int(parts[1])


def _merge_intervals(intervals: Sequence[tuple[int, int]]) -> list[tuple[int, int]]:
    if not intervals:
        return []
    ordered = sorted((a, b) for a, b in intervals if b > a)
    if not ordered:
        return []
    merged: list[tuple[int, int]] = [ordered[0]]
    for start, end in ordered[1:]:
        prev_s, prev_e = merged[-1]
        if start <= prev_e:
            merged[-1] = (prev_s, max(prev_e, end))
        else:
            merged.append((start, end))
    return merged


def _subtract_intervals(
    base: tuple[int, int],
    blocked: Sequence[tuple[int, int]],
) -> list[tuple[int, int]]:
    b_start, b_end = base
    if b_end <= b_start:
        return []
    merged_block = _merge_intervals(
        [(max(b_start, s), min(b_end, e)) for s, e in blocked if e > b_start and s < b_end]
    )
    free: list[tuple[int, int]] = []
    cursor = b_start
    for s, e in merged_block:
        if s > cursor:
            free.append((cursor, s))
        cursor = max(cursor, e)
    if cursor < b_end:
        free.append((cursor, b_end))
    return free


def _intervals_total_minutes(intervals: Sequence[tuple[int, int]]) -> int:
    return sum(max(0, e - s) for s, e in _merge_intervals(intervals))


def _clip_occ_to_day_minutes(occ: CalendarOccurrence, target_day: date, day_start: int, day_end: int) -> tuple[int, int] | None:
    if occ.todo_el_dia:
        return (day_start, day_end) if occ.bloquea_disponibilidad else None
    s_day = occ.inicio_local.date()
    e_day = occ.fin_local.date()
    if e_day < target_day or s_day > target_day:
        return None
    s_min = 0 if s_day < target_day else occ.inicio_local.hour * 60 + occ.inicio_local.minute
    e_min = 1440 if e_day > target_day else occ.fin_local.hour * 60 + occ.fin_local.minute
    clipped_s = max(day_start, s_min)
    clipped_e = min(day_end, e_min)
    if clipped_e <= clipped_s:
        return None
    return (clipped_s, clipped_e)


class AvailabilityEngine:
    """Calcula disponibilidad real aplicando la jerarquia estricta de 6 niveles (Seccion 4.12.2).

    Nivel 1: Clases del horario activo y compromisos academicos fijos.
    Nivel 2: Eventos personales y bloqueos locales (incluidos .ics importados offline).
    Nivel 3: Descansos obligatorios, dias de descanso, reserva libre minima y topes de carga diaria.
    Nivel 4: Sesiones de trabajo ya confirmadas.
    Nivel 5: Nuevas sesiones propuestas (evaluadas por LoadBalancer).
    Nivel 6: Espacios libres restantes (nunca se consumen al 100%).
    """

    def __init__(
        self,
        *,
        max_daily_work_hours: float = 4.0,
        max_daily_sessions: int = 4,
        min_session_minutes: int = 30,
        max_session_minutes: int = 120,
        break_between_sessions_minutes: int = 15,
        max_consecutive_sessions: int = 2,
        reserved_free_buffer_minutes: int = 60,
        rest_days: Sequence[str] = ("sunday",),
        preferred_study_windows: Sequence[StudyTimeWindow] = (
            StudyTimeWindow(480, 720),
            StudyTimeWindow(840, 1080),
        ),
        day_start_min: int = 360,
        day_end_min: int = 1320,
        timezone_name: str = "America/Bogota",
        include_external_sync: bool = False,
    ) -> None:
        self._max_daily_work_hours = float(max_daily_work_hours)
        self._max_daily_sessions = int(max_daily_sessions)
        self._min_session_minutes = int(min_session_minutes)
        self._max_session_minutes = int(max_session_minutes)
        self._break_between_sessions_minutes = int(break_between_sessions_minutes)
        self._max_consecutive_sessions = int(max_consecutive_sessions)
        self._reserved_free_buffer_minutes = int(reserved_free_buffer_minutes)
        self._rest_iso_weekdays = {
            _DAY_NAME_TO_ISO[d.strip().lower()]
            for d in rest_days
            if d.strip().lower() in _DAY_NAME_TO_ISO
        }
        self._preferred_windows = tuple(preferred_study_windows)
        self._day_start_min = int(day_start_min)
        self._day_end_min = int(day_end_min)
        self._timezone_name = timezone_name
        self._tz = ZoneInfo(timezone_name)
        self._include_external_sync = bool(include_external_sync)

    def resolve_policy(
        self,
        target_day: date,
        capacity_overrides: Sequence[CapacidadDiaria] = (),
    ) -> EffectiveDailyPolicy:
        """Resuelve la politica efectiva: fecha especifica > dia de semana > configuracion global."""
        date_ov: CapacidadDiaria | None = None
        weekday_ov: CapacidadDiaria | None = None
        iso_wd = target_day.isoweekday()

        for ov in capacity_overrides:
            if ov.fecha_especifica is not None and ov.fecha_especifica == target_day:
                date_ov = ov
                break
            if ov.fecha_especifica is None and ov.dia_semana == iso_wd:
                weekday_ov = ov

        chosen = date_ov or weekday_ov
        if chosen is not None:
            return EffectiveDailyPolicy(
                fecha=target_day,
                max_daily_work_hours=float(chosen.max_horas),
                max_daily_sessions=int(chosen.max_sesiones),
                min_session_minutes=int(chosen.duracion_min_min),
                max_session_minutes=int(chosen.duracion_max_min),
                break_between_sessions_minutes=int(chosen.descanso_min),
                max_consecutive_sessions=int(chosen.max_consecutivas),
                reserved_free_buffer_minutes=int(chosen.reserva_libre_min),
                es_dia_descanso=bool(chosen.es_dia_descanso),
                day_start_min=self._day_start_min,
                day_end_min=self._day_end_min,
                preferred_study_windows=self._preferred_windows,
                override_source="date" if date_ov is not None else "weekday",
            )

        return EffectiveDailyPolicy(
            fecha=target_day,
            max_daily_work_hours=self._max_daily_work_hours,
            max_daily_sessions=self._max_daily_sessions,
            min_session_minutes=self._min_session_minutes,
            max_session_minutes=self._max_session_minutes,
            break_between_sessions_minutes=self._break_between_sessions_minutes,
            max_consecutive_sessions=self._max_consecutive_sessions,
            reserved_free_buffer_minutes=self._reserved_free_buffer_minutes,
            es_dia_descanso=iso_wd in self._rest_iso_weekdays,
            day_start_min=self._day_start_min,
            day_end_min=self._day_end_min,
            preferred_study_windows=self._preferred_windows,
            override_source="global",
        )

    def evaluate_day(
        self,
        target_day: date,
        occurrences: Sequence[CalendarOccurrence],
        capacity_overrides: Sequence[CapacidadDiaria] = (),
        *,
        include_external_sync: bool | None = None,
    ) -> DailyAvailabilitySummary:
        """Evalua disponibilidad, ocupacion, huecos libres y advertencias para una fecha."""
        effective_include_ext = (
            self._include_external_sync
            if include_external_sync is None
            else bool(include_external_sync)
        )
        policy = self.resolve_policy(target_day, capacity_overrides)
        day_span = max(60, policy.day_end_min - policy.day_start_min)

        day_occs: list[CalendarOccurrence] = []
        class_intervals: list[tuple[int, int]] = []
        personal_intervals: list[tuple[int, int]] = []
        ics_intervals: list[tuple[int, int]] = []
        work_intervals: list[tuple[int, int]] = []
        all_blocking_intervals: list[tuple[int, int]] = []

        for occ in occurrences:
            if occ.tipo_evento == CalendarEventType.EXTERNO_SYNC and not effective_include_ext:
                continue
            occ_on_day = (
                occ.inicio_local.date() <= target_day <= occ.fin_local.date()
                and not (
                    occ.fin_local.date() == target_day
                    and occ.inicio_local.date() < target_day
                    and occ.fin_local.hour == 0
                    and occ.fin_local.minute == 0
                )
            )
            if not occ_on_day:
                continue
            day_occs.append(occ)
            if not occ.bloquea_disponibilidad:
                continue

            clipped = _clip_occ_to_day_minutes(occ, target_day, policy.day_start_min, policy.day_end_min)
            if clipped is None:
                continue

            # Nivel 1: Clases del horario activo
            if occ.tipo_evento == CalendarEventType.CLASE:
                class_intervals.append(clipped)
                all_blocking_intervals.append(clipped)
            # Nivel 2: Eventos personales y bloqueos locales (incluyendo .ics importados)
            elif occ.tipo_evento == CalendarEventType.PERSONAL:
                personal_intervals.append(clipped)
                all_blocking_intervals.append(clipped)
            elif occ.tipo_evento in (CalendarEventType.ICS_IMPORTADO, CalendarEventType.EXTERNO_SYNC):
                ics_intervals.append(clipped)
                all_blocking_intervals.append(clipped)
            # Nivel 4: Sesiones de trabajo ya confirmadas (mas descanso obligatorio alrededor)
            elif occ.tipo_evento == CalendarEventType.SESION_TRABAJO:
                work_intervals.append(clipped)
                pad = policy.break_between_sessions_minutes
                padded = (
                    max(policy.day_start_min, clipped[0] - pad),
                    min(policy.day_end_min, clipped[1] + pad),
                )
                all_blocking_intervals.append(padded)

        class_minutes = _intervals_total_minutes(class_intervals)
        personal_minutes = _intervals_total_minutes(personal_intervals)
        ics_minutes = _intervals_total_minutes(ics_intervals)
        work_minutes = _intervals_total_minutes(work_intervals)
        work_count = len(work_intervals)

        # Espacios libres brutos (Nivel 6 base) tras descontar Niveles 1, 2 y 4 (+ descansos)
        occupied_without_padding = _merge_intervals(
            [*class_intervals, *personal_intervals, *ics_intervals, *work_intervals]
        )
        total_occupied_minutes = _intervals_total_minutes(occupied_without_padding)
        raw_free_minutes = max(0, day_span - total_occupied_minutes)

        # Nivel 3: Reserva minima de tiempo libre (nunca llenar el 100% de huecos libres)
        # y tope de horas diarias totales comprometidas (clases + personales/.ics + sesiones)
        buffer_protected_free = max(0, raw_free_minutes - policy.reserved_free_buffer_minutes)
        max_daily_min_cap = int(round(policy.max_daily_work_hours * 60.0))
        remaining_by_hours = max(0, max_daily_min_cap - total_occupied_minutes)
        remaining_session_slots = max(0, policy.max_daily_sessions - work_count)

        if policy.es_dia_descanso:
            usable_free_minutes = 0
            remaining_work_capacity = 0
            remaining_session_slots = 0
        else:
            usable_free_minutes = buffer_protected_free
            remaining_work_capacity = min(usable_free_minutes, remaining_by_hours)
            if remaining_session_slots == 0:
                remaining_work_capacity = 0

        raw_slot_intervals = _subtract_intervals(
            (policy.day_start_min, policy.day_end_min),
            all_blocking_intervals,
        )

        # Particionar huecos en segmentos alineados con ventanas preferidas vs fuera de ventana
        free_slots: list[FreeSlot] = []
        for s_min, e_min in raw_slot_intervals:
            for seg_s, seg_e, in_pref in self._split_by_preferred_windows(
                s_min, e_min, policy.preferred_study_windows
            ):
                dur = seg_e - seg_s
                if dur < 15:
                    continue
                s_dt = datetime.combine(target_day, time(seg_s // 60, seg_s % 60), tzinfo=self._tz)
                e_dt = (
                    datetime.combine(target_day + timedelta(days=1), time(0, 0), tzinfo=self._tz)
                    if seg_e == 1440
                    else datetime.combine(target_day, time(seg_e // 60, seg_e % 60), tzinfo=self._tz)
                )
                usable = (
                    not policy.es_dia_descanso
                    and dur >= policy.min_session_minutes
                    and remaining_work_capacity >= policy.min_session_minutes
                    and remaining_session_slots > 0
                )
                free_slots.append(
                    FreeSlot(
                        fecha=target_day,
                        inicio_min=seg_s,
                        fin_min=seg_e,
                        inicio_local=s_dt,
                        fin_local=e_dt,
                        duracion_min=dur,
                        in_preferred_window=in_pref,
                        usable_for_work=usable,
                    )
                )

        warnings: list[DailyLoadWarning] = []
        if policy.es_dia_descanso:
            warnings.append(
                DailyLoadWarning(
                    code=DailyLoadWarningCode.REST_DAY,
                    fecha=target_day,
                    message=f"{target_day.isoformat()} está configurado como día de descanso.",
                    alternatives=DEFAULT_STANDARD_ALTERNATIVES,
                )
            )
        else:
            if total_occupied_minutes >= max_daily_min_cap and max_daily_min_cap > 0:
                warnings.append(
                    DailyLoadWarning(
                        code=DailyLoadWarningCode.MAX_DAILY_HOURS_EXCEEDED,
                        fecha=target_day,
                        message=(
                            f"Se alcanzó o superó el tope diario configurado ({policy.max_daily_work_hours:.1f} h) "
                            f"el {target_day.isoformat()} ({total_occupied_minutes / 60.0:.1f} h comprometidas)."
                        ),
                        alternatives=DEFAULT_STANDARD_ALTERNATIVES,
                    )
                )
            if work_count >= policy.max_daily_sessions:
                warnings.append(
                    DailyLoadWarning(
                        code=DailyLoadWarningCode.MAX_DAILY_SESSIONS_EXCEEDED,
                        fecha=target_day,
                        message=(
                            f"Se alcanzó el máximo de {policy.max_daily_sessions} sesiones diarias "
                            f"el {target_day.isoformat()}."
                        ),
                        alternatives=DEFAULT_STANDARD_ALTERNATIVES,
                    )
                )
            if raw_free_minutes > 0 and buffer_protected_free < policy.min_session_minutes:
                warnings.append(
                    DailyLoadWarning(
                        code=DailyLoadWarningCode.INSUFFICIENT_FREE_BUFFER,
                        fecha=target_day,
                        message=(
                            f"El tiempo libre restante ({raw_free_minutes} min) queda protegido por la "
                            f"reserva libre mínima ({policy.reserved_free_buffer_minutes} min)."
                        ),
                        alternatives=DEFAULT_STANDARD_ALTERNATIVES,
                    )
                )

        occupancy_pct = round(min(100.0, (total_occupied_minutes / day_span) * 100.0), 1)
        day_occs.sort(key=lambda o: (o.todo_el_dia is False, o.inicio_local, o.fin_local, o.titulo))

        return DailyAvailabilitySummary(
            fecha=target_day,
            policy=policy,
            class_minutes=class_minutes,
            personal_blocking_minutes=personal_minutes,
            ics_blocking_minutes=ics_minutes,
            work_session_minutes=work_minutes,
            work_session_count=work_count,
            raw_free_minutes=raw_free_minutes,
            usable_free_minutes=usable_free_minutes,
            remaining_work_capacity_minutes=remaining_work_capacity,
            remaining_session_slots=remaining_session_slots,
            occupancy_percent=occupancy_pct,
            occurrences=tuple(day_occs),
            free_slots=tuple(free_slots),
            warnings=tuple(warnings),
        )

    def evaluate_range(
        self,
        start_day: date,
        end_day: date,
        occurrences: Sequence[CalendarOccurrence],
        capacity_overrides: Sequence[CapacidadDiaria] = (),
        *,
        include_external_sync: bool | None = None,
    ) -> list[DailyAvailabilitySummary]:
        summaries: list[DailyAvailabilitySummary] = []
        cursor = start_day
        while cursor <= end_day:
            summaries.append(
                self.evaluate_day(
                    cursor,
                    occurrences,
                    capacity_overrides,
                    include_external_sync=include_external_sync,
                )
            )
            cursor += timedelta(days=1)
        return summaries

    @staticmethod
    def _split_by_preferred_windows(
        start_min: int,
        end_min: int,
        windows: Sequence[StudyTimeWindow],
    ) -> list[tuple[int, int, bool]]:
        if not windows:
            return [(start_min, end_min, True)]

        pref_intervals = _merge_intervals(
            [
                (max(start_min, w.start_min), min(end_min, w.end_min))
                for w in windows
                if w.end_min > start_min and w.start_min < end_min
            ]
        )
        if not pref_intervals:
            return [(start_min, end_min, False)]

        segments: list[tuple[int, int, bool]] = []
        cursor = start_min
        for ps, pe in pref_intervals:
            if ps > cursor:
                segments.append((cursor, ps, False))
            segments.append((ps, pe, True))
            cursor = pe
        if cursor < end_min:
            segments.append((cursor, end_min, False))
        return segments
