"""Balanceador determinista de carga diaria sobre huecos de AvailabilityEngine (Fase 3)."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from nexora.domain.entities.calendar import (
    CalendarOccurrence,
    CapacidadDiaria,
    DailyLoadWarning,
    LoadBalanceResult,
    SlotProposal,
)
from nexora.domain.enums.domain_enums import DailyLoadWarningCode
from nexora.domain.services.availability_engine import (
    DEFAULT_STANDARD_ALTERNATIVES,
    AvailabilityEngine,
)


class LoadBalancer:
    """Asigna bloques de estudio/trabajo respetando los 6 niveles de disponibilidad sin saturar.

    Garantias deterministas:
    - Nunca programa en dias de descanso (`es_dia_descanso=True`), salvo override explicito.
    - Nunca excede `max_daily_work_hours`, `max_daily_sessions` ni `max_consecutive_sessions`.
    - Nunca consume el 100% de los huecos libres: protege siempre `reserved_free_buffer_minutes`.
    - Inserta `break_between_sessions_minutes` entre sesiones y descanso reforzado tras alcanzar
      `max_consecutive_sessions`.
    - Prioriza `preferred_study_windows` antes de recurrir a franjas fuera de ventana preferida.
    """

    def __init__(
        self,
        availability_engine: AvailabilityEngine,
        *,
        timezone_name: str = "America/Bogota",
    ) -> None:
        self._engine = availability_engine
        self._tz = ZoneInfo(timezone_name)

    def propose_work_sessions(
        self,
        *,
        total_minutes_needed: int,
        start_day: date,
        end_day: date,
        existing_occurrences: Sequence[CalendarOccurrence],
        capacity_overrides: Sequence[CapacidadDiaria] = (),
        allow_outside_preferred_windows: bool = True,
        preferred_session_minutes: int | None = None,
        min_start_datetime_local: datetime | None = None,
        max_end_datetime_local: datetime | None = None,
    ) -> LoadBalanceResult:
        """Distribuye `total_minutes_needed` en sesiones validas dentro de [start_day, end_day]."""
        needed = max(0, int(total_minutes_needed))
        if needed == 0 or end_day < start_day:
            return LoadBalanceResult(
                requested_minutes=needed,
                scheduled_minutes=0,
                remaining_unscheduled_minutes=needed,
                proposals=(),
                warnings=(),
            )

        summaries = self._engine.evaluate_range(
            start_day,
            end_day,
            existing_occurrences,
            capacity_overrides,
        )

        proposals: list[SlotProposal] = []
        warnings: list[DailyLoadWarning] = []
        remaining = needed

        min_start_local = (
            min_start_datetime_local.astimezone(self._tz)
            if min_start_datetime_local is not None
            else None
        )
        max_end_local = (
            max_end_datetime_local.astimezone(self._tz)
            if max_end_datetime_local is not None
            else None
        )

        for summary in summaries:
            if remaining <= 0:
                break
            if min_start_local is not None and summary.fecha < min_start_local.date():
                continue
            if max_end_local is not None and summary.fecha > max_end_local.date():
                continue

            min_day_start_min = 0
            if min_start_local is not None and summary.fecha == min_start_local.date():
                raw_min = min_start_local.hour * 60 + min_start_local.minute
                if min_start_local.second > 0 or min_start_local.microsecond > 0:
                    raw_min += 1
                # Redondear hacia arriba al proximo multiplo de 5 min (p. ej. 14:12 -> 14:15)
                min_day_start_min = min(1440, ((raw_min + 4) // 5) * 5)

            max_day_end_min = 1440
            if max_end_local is not None and summary.fecha == max_end_local.date():
                max_day_end_min = max(0, min(1440, max_end_local.hour * 60 + max_end_local.minute))

            policy = summary.policy
            if policy.es_dia_descanso:
                continue
            if summary.remaining_session_slots <= 0:
                continue
            if summary.remaining_work_capacity_minutes < policy.min_session_minutes:
                continue

            day_remaining_min = summary.remaining_work_capacity_minutes
            day_remaining_sessions = summary.remaining_session_slots
            consecutive_streak = 0
            last_end_min: int | None = None

            # Ordenar huecos: primero los de ventana preferida, luego cronologicamente
            candidate_slots = sorted(
                summary.free_slots,
                key=lambda s: (not s.in_preferred_window, s.inicio_min),
            )

            for slot in candidate_slots:
                if remaining <= 0 or day_remaining_sessions <= 0:
                    break
                if not slot.in_preferred_window and not allow_outside_preferred_windows:
                    continue
                if day_remaining_min < policy.min_session_minutes:
                    break

                cursor_min = max(slot.inicio_min, min_day_start_min)
                slot_end = min(slot.fin_min, max_day_end_min)
                if cursor_min >= slot_end:
                    continue

                while remaining > 0 and day_remaining_sessions > 0:
                    if last_end_min is not None and cursor_min < last_end_min + policy.break_between_sessions_minutes:
                        cursor_min = last_end_min + policy.break_between_sessions_minutes

                    # Si alcanzamos max_consecutive_sessions, exigir descanso extendido (2x break o min 30 min)
                    if consecutive_streak >= policy.max_consecutive_sessions and last_end_min is not None:
                        extended_break = max(30, policy.break_between_sessions_minutes * 2)
                        min_next = last_end_min + extended_break
                        if cursor_min < min_next:
                            cursor_min = min_next
                        consecutive_streak = 0

                    avail_in_slot = slot_end - cursor_min
                    if avail_in_slot < policy.min_session_minutes:
                        break
                    if day_remaining_min < policy.min_session_minutes:
                        break

                    target_chunk = (
                        min(policy.max_session_minutes, max(policy.min_session_minutes, preferred_session_minutes))
                        if preferred_session_minutes is not None
                        else policy.max_session_minutes
                    )
                    # Evitar dividir innecesariamente si todo cabe en 1 sesion dentro de max_session_minutes
                    if remaining <= policy.max_session_minutes:
                        target_chunk = max(policy.min_session_minutes, remaining)

                    chunk = min(remaining, target_chunk, avail_in_slot, day_remaining_min)
                    if chunk < policy.min_session_minutes:
                        # Si lo que queda por programar es menor a min_session_minutes pero cabe en min_session_minutes
                        if remaining < policy.min_session_minutes and min(avail_in_slot, day_remaining_min) >= remaining:
                            chunk = remaining
                        else:
                            break

                    seg_end = cursor_min + chunk
                    s_dt = datetime.combine(
                        summary.fecha,
                        time(cursor_min // 60, cursor_min % 60),
                        tzinfo=self._tz,
                    )
                    e_dt = (
                        datetime.combine(summary.fecha + timedelta(days=1), time(0, 0), tzinfo=self._tz)
                        if seg_end == 1440
                        else datetime.combine(
                            summary.fecha,
                            time(seg_end // 60, seg_end % 60),
                            tzinfo=self._tz,
                        )
                    )
                    proposals.append(
                        SlotProposal(
                            fecha=summary.fecha,
                            inicio_min=cursor_min,
                            fin_min=seg_end,
                            inicio_local=s_dt,
                            fin_local=e_dt,
                            duracion_min=chunk,
                            in_preferred_window=slot.in_preferred_window,
                        )
                    )
                    if not slot.in_preferred_window:
                        warnings.append(
                            DailyLoadWarning(
                                code=DailyLoadWarningCode.OUTSIDE_PREFERRED_WINDOW,
                                fecha=summary.fecha,
                                message=(
                                    f"Sesión propuesta el {summary.fecha.isoformat()} fuera de las "
                                    f"ventanas de estudio preferidas."
                                ),
                                alternatives=DEFAULT_STANDARD_ALTERNATIVES,
                            )
                        )

                    remaining -= chunk
                    day_remaining_min -= chunk
                    day_remaining_sessions -= 1
                    consecutive_streak += 1
                    last_end_min = seg_end
                    cursor_min = seg_end + policy.break_between_sessions_minutes

        if remaining > 0:
            warnings.append(
                DailyLoadWarning(
                    code=DailyLoadWarningCode.NO_AVAILABLE_SLOT,
                    fecha=end_day,
                    message=(
                        f"Faltan {remaining} min por ubicar entre {start_day.isoformat()} y "
                        f"{end_day.isoformat()} respetando topes diarios, descansos y reserva libre."
                    ),
                    alternatives=DEFAULT_STANDARD_ALTERNATIVES,
                )
            )

        # Deduplicar advertencias repetidas por (code, fecha)
        seen_warn: set[tuple[DailyLoadWarningCode, date]] = set()
        unique_warnings: list[DailyLoadWarning] = []
        for w in warnings:
            key = (w.code, w.fecha)
            if key not in seen_warn:
                seen_warn.add(key)
                unique_warnings.append(w)

        return LoadBalanceResult(
            requested_minutes=needed,
            scheduled_minutes=needed - remaining,
            remaining_unscheduled_minutes=remaining,
            proposals=tuple(proposals),
            warnings=tuple(unique_warnings),
        )
