"""Motor determinista puro de recomendaciones proactivas (8 reglas de Seccion 4.12.1)."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from nexora.domain.entities.calendar import CalendarOccurrence, DailyAvailabilitySummary
from nexora.domain.entities.intelligence import Recomendacion
from nexora.domain.entities.tasks import Actividad
from nexora.domain.enums.domain_enums import (
    JourneyStatus,
    RecommendationCategory,
    RecommendationPriority,
    RecommendationStatus,
    TaskStatus,
    WorkSessionStatus,
)

_PRIORITY_RANK: dict[RecommendationPriority, int] = {
    RecommendationPriority.CRITICA: 0,
    RecommendationPriority.ALTA: 1,
    RecommendationPriority.MEDIA: 2,
    RecommendationPriority.BAJA: 3,
}


class RecommendationEngine:
    """Evalua 8 reglas deterministicas sobre actividades, calendario y carga diaria (100% offline).

    Reglas implementadas:
    1. entregas_proximas: Actividades con fecha de entrega cercana (<= 72h) sin completar.
    2. acumulacion_critica: Dos o mas entregas no completadas concentradas en una ventana de 48-72h.
    3. jornadas_atrasadas: Jornadas con sesiones pasadas sin completar o actividad vencida.
    4. sobrecarga_diaria: Dias proximos saturados (>= 80% ocupacion o tope diario alcanzado).
    5. bloques_libres: Franjas libres amplias (>= 90 min) desaprovechadas cuando existe carga pendiente.
    6. sin_plan: Actividades pendientes sin plan de desarrollo generado.
    7. conflictos_horario: Cruces reales entre eventos/clases bloqueantes en los proximos 7 dias.
    8. reorganizar_plan: Planes con esfuerzo sin horario o desfasados que requieren reorganizacion.
    """

    def evaluate(
        self,
        *,
        activities: Sequence[Actividad],
        daily_summaries: Sequence[DailyAvailabilitySummary],
        occurrences: Sequence[CalendarOccurrence],
        reference_now: datetime | None = None,
        timezone_name: str = "America/Bogota",
    ) -> list[Recomendacion]:
        tz = ZoneInfo(timezone_name)
        now_local = reference_now.astimezone(tz) if reference_now is not None else datetime.now(tz)
        today = now_local.date()

        active_activities = [
            act for act in activities if act.estado != TaskStatus.COMPLETED
        ]
        results: list[Recomendacion] = []

        # --- Regla 1: Entregas proximas (<= 3 dias / 72h) ---
        upcoming_72h: list[tuple[Actividad, int]] = []
        for act in active_activities:
            days_left = (act.fecha_entrega - today).days
            if 0 <= days_left <= 3:
                upcoming_72h.append((act, days_left))
                prio = (
                    RecommendationPriority.CRITICA
                    if days_left <= 1
                    else RecommendationPriority.ALTA
                )
                plazo_txt = (
                    "hoy"
                    if days_left == 0
                    else ("mañana" if days_left == 1 else f"en {days_left} días")
                )
                results.append(
                    Recomendacion(
                        id=None,
                        clave_dedup=f"entregas_proximas:act:{act.id}:{act.fecha_entrega.isoformat()}",
                        categoria=RecommendationCategory.ENTREGAS_PROXIMAS,
                        prioridad=prio,
                        titulo=f"Entrega próxima: {act.nombre}",
                        explicacion=(
                            f"La actividad «{act.nombre}» vence {plazo_txt} ({act.fecha_entrega.isoformat()}) "
                            f"y tiene {act.progreso_porcentaje:.0f}% de avance."
                        ),
                        motivo_estructurado={
                            "actividad_id": act.id,
                            "fecha_entrega": act.fecha_entrega.isoformat(),
                            "dias_restantes": days_left,
                            "progreso_pct": act.progreso_porcentaje,
                        },
                        accion_sugerida=(
                            "Abrir actividad y priorizar sus jornadas pendientes"
                            if act.plan is not None
                            else "Generar plan de desarrollo inmediato"
                        ),
                        accion_tipo="open_activity" if act.plan is not None else "generate_plan",
                        accion_payload={"actividad_id": act.id},
                        estado=RecommendationStatus.ACTIVA,
                    )
                )

        # --- Regla 2: Acumulacion critica en 48-72h ---
        if len(upcoming_72h) >= 2:
            ordered_up = sorted(upcoming_72h, key=lambda pair: (pair[1], pair[0].nombre))
            window_end = ordered_up[-1][0].fecha_entrega
            names = ", ".join(act.nombre for act, _ in ordered_up[:4])
            total_pending_min = sum(
                max(0, (act.tiempo_estimado_min or 120) - act.tiempo_registrado_min)
                for act, _ in ordered_up
            )
            results.append(
                Recomendacion(
                    id=None,
                    clave_dedup=f"acumulacion_critica:{today.isoformat()}:{window_end.isoformat()}",
                    categoria=RecommendationCategory.ACUMULACION_CRITICA,
                    prioridad=RecommendationPriority.CRITICA,
                    titulo=f"Acumulación crítica: {len(ordered_up)} entregas en 72 horas",
                    explicacion=(
                        f"Tienes {len(ordered_up)} actividades activas que vencen entre hoy y el "
                        f"{window_end.isoformat()} ({names}), sumando ~{total_pending_min} min pendientes."
                    ),
                    motivo_estructurado={
                        "cantidad_entregas": len(ordered_up),
                        "actividades_ids": [act.id for act, _ in ordered_up],
                        "minutos_pendientes_estimados": total_pending_min,
                    },
                    accion_sugerida="Reorganizar planes o simular ajuste de plazos en What-If",
                    accion_tipo="reorganize_plan",
                    accion_payload={"actividad_id": ordered_up[0][0].id},
                    estado=RecommendationStatus.ACTIVA,
                )
            )

        # --- Regla 3: Jornadas atrasadas ---
        for act in active_activities:
            active_ver = act.plan.active_version if act.plan is not None else None
            overdue_journeys = 0
            if active_ver is not None:
                for jornada in active_ver.jornadas:
                    if jornada.estado == JourneyStatus.COMPLETADA:
                        continue
                    has_past_pending_session = any(
                        s.estado == WorkSessionStatus.PROGRAMADA
                        and s.fin_utc.astimezone(tz) < now_local
                        for s in jornada.sesiones
                    )
                    if has_past_pending_session:
                        overdue_journeys += 1
            if overdue_journeys > 0 or act.fecha_entrega < today:
                prio = (
                    RecommendationPriority.CRITICA
                    if act.fecha_entrega < today
                    else RecommendationPriority.ALTA
                )
                detail = (
                    f"La actividad «{act.nombre}» superó su fecha de entrega ({act.fecha_entrega.isoformat()})."
                    if act.fecha_entrega < today
                    else f"«{act.nombre}» tiene {overdue_journeys} jornada(s) con sesiones pasadas sin completar."
                )
                results.append(
                    Recomendacion(
                        id=None,
                        clave_dedup=f"jornadas_atrasadas:act:{act.id}:{today.isoformat()}",
                        categoria=RecommendationCategory.JORNADAS_ATRASADAS,
                        prioridad=prio,
                        titulo=f"Jornadas atrasadas en {act.nombre}",
                        explicacion=detail,
                        motivo_estructurado={
                            "actividad_id": act.id,
                            "jornadas_atrasadas": overdue_journeys,
                            "fecha_entrega": act.fecha_entrega.isoformat(),
                        },
                        accion_sugerida="Reorganizar el plan para reprogramar sesiones pendientes",
                        accion_tipo="reorganize_plan",
                        accion_payload={"actividad_id": act.id},
                        estado=RecommendationStatus.ACTIVA,
                    )
                )

        # --- Regla 4: Sobrecarga diaria ---
        for summary in daily_summaries:
            if summary.fecha < today or summary.fecha > today + timedelta(days=7):
                continue
            if summary.policy.es_dia_descanso:
                continue
            max_work_min = int(round(summary.policy.max_daily_work_hours * 60))
            over_work = summary.work_session_minutes >= max_work_min and max_work_min > 0
            high_occ = summary.occupancy_percent >= 80.0
            if over_work or high_occ:
                prio = (
                    RecommendationPriority.ALTA
                    if summary.occupancy_percent >= 90.0 or summary.work_session_minutes > max_work_min
                    else RecommendationPriority.MEDIA
                )
                results.append(
                    Recomendacion(
                        id=None,
                        clave_dedup=f"sobrecarga_diaria:{summary.fecha.isoformat()}",
                        categoria=RecommendationCategory.SOBRECARGA_DIARIA,
                        prioridad=prio,
                        titulo=f"Sobrecarga diaria detectada ({summary.fecha.isoformat()})",
                        explicacion=(
                            f"El día {summary.fecha.isoformat()} registra {summary.occupancy_percent:.0f}% de ocupación "
                            f"({summary.class_minutes} min de clases y {summary.work_session_minutes} min de estudio; "
                            f"tope diario {max_work_min} min)."
                        ),
                        motivo_estructurado={
                            "fecha": summary.fecha.isoformat(),
                            "ocupacion_pct": summary.occupancy_percent,
                            "work_minutes": summary.work_session_minutes,
                            "max_work_minutes": max_work_min,
                        },
                        accion_sugerida="Revisar capacidad diaria o mover sesiones a días más ligeros",
                        accion_tipo="open_calendar",
                        accion_payload={"fecha": summary.fecha.isoformat()},
                        estado=RecommendationStatus.ACTIVA,
                    )
                )

        # --- Regla 5: Bloques libres bien ubicados ---
        has_pending_work = any(
            act.plan is None
            or (
                act.plan.active_version is not None
                and (
                    act.plan.active_version.esfuerzo_sin_horario_min > 0
                    or act.progreso_porcentaje < 100.0
                )
            )
            for act in active_activities
        )
        if has_pending_work:
            best_slot_day: date | None = None
            best_slot_minutes = 0
            best_slot_range = ""
            for summary in daily_summaries:
                if summary.fecha < today or summary.fecha > today + timedelta(days=3):
                    continue
                if summary.policy.es_dia_descanso or summary.remaining_work_capacity_minutes < 60:
                    continue
                for slot in summary.free_slots:
                    if not slot.usable_for_work or slot.duracion_min < 90:
                        continue
                    if slot.duracion_min > best_slot_minutes:
                        best_slot_minutes = slot.duracion_min
                        best_slot_day = summary.fecha
                        best_slot_range = (
                            f"{slot.inicio_local.strftime('%H:%M')}–{slot.fin_local.strftime('%H:%M')}"
                        )
            if best_slot_day is not None:
                results.append(
                    Recomendacion(
                        id=None,
                        clave_dedup=f"bloques_libres:{best_slot_day.isoformat()}:{best_slot_range}",
                        categoria=RecommendationCategory.BLOQUES_LIBRES,
                        prioridad=RecommendationPriority.BAJA,
                        titulo=f"Bloque libre aprovechable el {best_slot_day.isoformat()}",
                        explicacion=(
                            f"Tienes un bloque libre de {best_slot_minutes} min ({best_slot_range}) el "
                            f"{best_slot_day.isoformat()} mientras existen actividades pendientes por avanzar."
                        ),
                        motivo_estructurado={
                            "fecha": best_slot_day.isoformat(),
                            "franja": best_slot_range,
                            "duracion_min": best_slot_minutes,
                        },
                        accion_sugerida="Aprovechar franja en Calendario o reorganizar tus jornadas",
                        accion_tipo="open_calendar",
                        accion_payload={"fecha": best_slot_day.isoformat()},
                        estado=RecommendationStatus.ACTIVA,
                    )
                )

        # --- Regla 6: Actividades sin plan ---
        for act in active_activities:
            if act.plan is None:
                days_left = (act.fecha_entrega - today).days
                prio = (
                    RecommendationPriority.ALTA
                    if days_left <= 5
                    else RecommendationPriority.MEDIA
                )
                results.append(
                    Recomendacion(
                        id=None,
                        clave_dedup=f"sin_plan:act:{act.id}",
                        categoria=RecommendationCategory.SIN_PLAN,
                        prioridad=prio,
                        titulo=f"Actividad sin plan de desarrollo: {act.nombre}",
                        explicacion=(
                            f"«{act.nombre}» aún no tiene un plan de desarrollo dividido en jornadas "
                            f"(entrega: {act.fecha_entrega.isoformat()})."
                        ),
                        motivo_estructurado={
                            "actividad_id": act.id,
                            "fecha_entrega": act.fecha_entrega.isoformat(),
                        },
                        accion_sugerida="Generar plan de desarrollo SIGA para esta actividad",
                        accion_tipo="generate_plan",
                        accion_payload={"actividad_id": act.id},
                        estado=RecommendationStatus.ACTIVA,
                    )
                )

        # --- Regla 7: Conflictos de horario / eventos superpuestos ---
        blocking_occs = [
            occ
            for occ in occurrences
            if occ.bloquea_disponibilidad
            and not occ.todo_el_dia
            and today <= occ.inicio_local.date() <= today + timedelta(days=7)
        ]
        by_day: dict[date, list[CalendarOccurrence]] = {}
        for occ in blocking_occs:
            by_day.setdefault(occ.inicio_local.date(), []).append(occ)
        for day_key, day_occs in sorted(by_day.items()):
            ordered = sorted(day_occs, key=lambda o: (o.inicio_local, o.fin_local))
            overlaps: list[tuple[CalendarOccurrence, CalendarOccurrence]] = []
            for idx in range(len(ordered)):
                a = ordered[idx]
                for b in ordered[idx + 1 :]:
                    if b.inicio_local >= a.fin_local:
                        break
                    overlaps.append((a, b))
            if overlaps:
                first_a, first_b = overlaps[0]
                results.append(
                    Recomendacion(
                        id=None,
                        clave_dedup=f"conflictos_horario:{day_key.isoformat()}:{first_a.titulo[:30]}:{first_b.titulo[:30]}",
                        categoria=RecommendationCategory.CONFLICTOS_HORARIO,
                        prioridad=RecommendationPriority.ALTA,
                        titulo=f"Conflicto de horario detectado el {day_key.isoformat()}",
                        explicacion=(
                            f"Se superponen «{first_a.titulo}» ({first_a.inicio_local.strftime('%H:%M')}–"
                            f"{first_a.fin_local.strftime('%H:%M')}) y «{first_b.titulo}» "
                            f"({first_b.inicio_local.strftime('%H:%M')}–{first_b.fin_local.strftime('%H:%M')})."
                        ),
                        motivo_estructurado={
                            "fecha": day_key.isoformat(),
                            "cantidad_cruces": len(overlaps),
                            "evento_a": first_a.titulo,
                            "evento_b": first_b.titulo,
                        },
                        accion_sugerida="Revisar y resolver el cruce en el Calendario o Mi horario",
                        accion_tipo="open_calendar",
                        accion_payload={"fecha": day_key.isoformat()},
                        estado=RecommendationStatus.ACTIVA,
                    )
                )

        # --- Regla 8: Planes que requieren reorganizacion ---
        for act in active_activities:
            active_ver = act.plan.active_version if act.plan is not None else None
            if active_ver is None:
                continue
            unscheduled = active_ver.esfuerzo_sin_horario_min
            if unscheduled > 0:
                prio = (
                    RecommendationPriority.ALTA
                    if (act.fecha_entrega - today).days <= 4
                    else RecommendationPriority.MEDIA
                )
                results.append(
                    Recomendacion(
                        id=None,
                        clave_dedup=f"reorganizar_plan:act:{act.id}:v{active_ver.numero_version}",
                        categoria=RecommendationCategory.REORGANIZAR_PLAN,
                        prioridad=prio,
                        titulo=f"Reorganizar plan: {act.nombre} ({unscheduled} min sin horario)",
                        explicacion=(
                            f"La versión v{active_ver.numero_version} de «{act.nombre}» conserva "
                            f"{unscheduled} minutos pendientes sin bloque horario asignado."
                        ),
                        motivo_estructurado={
                            "actividad_id": act.id,
                            "version": active_ver.numero_version,
                            "esfuerzo_sin_horario_min": unscheduled,
                        },
                        accion_sugerida="Ejecutar reorganización del plan al liberar espacio o ajustar margen",
                        accion_tipo="reorganize_plan",
                        accion_payload={"actividad_id": act.id},
                        estado=RecommendationStatus.ACTIVA,
                    )
                )

        results.sort(key=lambda r: (_PRIORITY_RANK.get(r.prioridad, 99), r.clave_dedup))
        return results
