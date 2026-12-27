"""Reglas puras de ciclo de vida diario de Planes de Desarrollo y Jornada Activa (SIGA)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from zoneinfo import ZoneInfo

from nexora.domain.entities.tasks import Actividad, JornadaPlan, VersionPlan
from nexora.domain.enums.domain_enums import JourneyStatus, TaskStatus


@dataclass(frozen=True, slots=True)
class PlanLifecycleEvaluation:
    """Resultado determinista de evaluar el estado y la jornada activa de un plan para una fecha."""

    plan_start_date: date | None
    plan_end_date: date | None
    current_journey_id: int | None
    current_journey_orden: int
    total_journeys: int
    current_journey_title: str
    all_journeys_completed: bool
    recommended_activity_status: TaskStatus | None
    recommended_activity_note: str
    journey_to_mark_in_progress_id: int | None
    plan_range_expired: bool = False


def journey_effective_date(jornada: JornadaPlan, timezone_name: str = "America/Bogota") -> date | None:
    """Retorna la fecha real de desarrollo de la jornada (priorizando su sesion agendada)."""
    if jornada.sesiones:
        tz = ZoneInfo(timezone_name)
        return min(s.inicio_utc.astimezone(tz).date() for s in jornada.sesiones)
    return jornada.fecha_sugerida


def _active_plan_version(act: Actividad) -> VersionPlan | None:
    if act.plan is None or not act.plan.versiones:
        return None
    if act.plan.version_vigente_id is not None:
        match = next((v for v in act.plan.versiones if v.id == act.plan.version_vigente_id), None)
        if match is not None:
            return match
    return act.plan.versiones[0]


def evaluate_plan_lifecycle(
    act: Actividad,
    *,
    today: date,
    timezone_name: str = "America/Bogota",
    version: VersionPlan | None = None,
) -> PlanLifecycleEvaluation:
    """Calcula la jornada activa actual y las transiciones automaticas de estado por fecha.

    Reglas (alineadas con RF-14 del Plan Maestro — A3-09):
    1. Si todavia no llega la fecha de inicio del plan (`today < plan_start_date`) y el usuario no
       ha adelantado ninguna jornada, la actividad se mantiene `pendiente`.
    2. Si `plan_start_date <= today <= plan_end_date`, una actividad `pendiente` pasa
       automaticamente a `en_desarrollo` y su jornada activa pasa a `en_desarrollo`.
    3. Si `today > plan_end_date`, la actividad NUNCA pasa automaticamente a `finalizado`
       (RF-14 exige confirmacion explicita del usuario para cerrar una actividad). En su lugar
       se marca `plan_range_expired = True` manteniendo separado el vencimiento (`overdue_status`)
       de la culminacion real del trabajo.
    4. Jornada activa:
       - Si todas las jornadas estan `completada`, permanece en la ultima jornada (100%).
       - Si el usuario adelanto items de una jornada posterior (o la marco en desarrollo), el plan
         se ubica en esa jornada; al dia siguiente, si esa jornada sigue incompleta, permanece en
         ella hasta completarla.
       - Si no hubo adelanto manual, se ubica en la jornada incompleta mas reciente cuya fecha ya
         llego (`fecha <= today`), o en la primera jornada incompleta si aun no inicia el plan.
    """
    ver = version if version is not None else _active_plan_version(act)
    if ver is None or not ver.jornadas:
        return PlanLifecycleEvaluation(
            plan_start_date=None,
            plan_end_date=None,
            current_journey_id=None,
            current_journey_orden=0,
            total_journeys=0,
            current_journey_title="",
            all_journeys_completed=False,
            recommended_activity_status=None,
            recommended_activity_note="",
            journey_to_mark_in_progress_id=None,
            plan_range_expired=False,
        )

    ordered = sorted(ver.jornadas, key=lambda j: j.orden)
    total = len(ordered)
    dated_pairs = [(j, journey_effective_date(j, timezone_name)) for j in ordered]
    non_null_dates = [d for _, d in dated_pairs if d is not None]
    plan_start = min(non_null_dates) if non_null_dates else None
    plan_end = max(non_null_dates) if non_null_dates else ver.fecha_meta_planificacion
    is_expired = plan_end is not None and today > plan_end

    incomplete = [(j, d) for j, d in dated_pairs if j.estado != JourneyStatus.COMPLETADA]
    if not incomplete:
        last_j = ordered[-1]
        return PlanLifecycleEvaluation(
            plan_start_date=plan_start,
            plan_end_date=plan_end,
            current_journey_id=last_j.id,
            current_journey_orden=last_j.orden,
            total_journeys=total,
            current_journey_title=last_j.titulo,
            all_journeys_completed=True,
            recommended_activity_status=None,
            recommended_activity_note="",
            journey_to_mark_in_progress_id=None,
            plan_range_expired=is_expired,
        )

    # Candidato por avance del usuario: jornada incompleta de mayor orden con items completados o EN_DESARROLLO
    user_advanced: JornadaPlan | None = None
    for j, _ in incomplete:
        has_checked_items = any(i.completada for i in j.instrucciones)
        if has_checked_items or j.estado == JourneyStatus.EN_DESARROLLO:
            user_advanced = j

    # Candidato por fecha actual: jornada incompleta mas reciente cuya fecha ya llego (<= today)
    date_based: JornadaPlan | None = None
    for j, d in incomplete:
        if d is not None and d <= today:
            date_based = j

    if user_advanced is not None and date_based is not None:
        current_j = user_advanced if user_advanced.orden >= date_based.orden else date_based
    elif user_advanced is not None:
        current_j = user_advanced
    elif date_based is not None:
        current_j = date_based
    else:
        current_j = incomplete[0][0]

    # Transicion automatica de la actividad: solo PENDIENTE -> EN_DESARROLLO dentro del rango.
    # Nunca se cierra automaticamente a COMPLETED (RF-14 requiere confirmacion del usuario).
    rec_status: TaskStatus | None = None
    rec_note = ""
    if (
        act.estado == TaskStatus.PENDING
        and plan_start is not None
        and today >= plan_start
        and not is_expired
    ):
        rec_status = TaskStatus.IN_PROGRESS
        rec_note = "Inicio automático al entrar en el rango de fechas del plan de desarrollo"

    # Si ya estamos dentro del rango del plan y la jornada activa sigue PENDIENTE, marcarla EN_DESARROLLO
    journey_to_start: int | None = None
    if (
        plan_start is not None
        and today >= plan_start
        and not is_expired
        and current_j.id is not None
        and current_j.estado == JourneyStatus.PENDIENTE
    ):
        journey_to_start = current_j.id

    return PlanLifecycleEvaluation(
        plan_start_date=plan_start,
        plan_end_date=plan_end,
        current_journey_id=current_j.id,
        current_journey_orden=current_j.orden,
        total_journeys=total,
        current_journey_title=current_j.titulo,
        all_journeys_completed=False,
        recommended_activity_status=rec_status,
        recommended_activity_note=rec_note,
        journey_to_mark_in_progress_id=journey_to_start,
        plan_range_expired=is_expired,
    )
