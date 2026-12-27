"""Caso de uso: analitica real de productividad calculada 100% desde SQLite (offline)."""

from __future__ import annotations

from collections.abc import Callable
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from nexora.application.dto.calendar_dto import DailyLoadSettingsSnapshot
from nexora.application.ports.unit_of_work import UnitOfWorkPort
from nexora.application.use_cases.calendar.query_calendar_availability import (
    QueryCalendarAvailabilityUseCase,
)
from nexora.domain.entities.intelligence import (
    DailyProductivityPoint,
    ProductivityAnalytics,
    SubjectProductivityPoint,
)
from nexora.domain.enums.domain_enums import OverdueStatus, TaskStatus, WorkSessionStatus

_DAY_ABBR = ("Lun", "Mar", "Mié", "Jue", "Vie", "Sáb", "Dom")


class ComputeProductivityAnalyticsUseCase:
    """Calcula metricas semanales y globales de productividad sin datos sinteticos."""

    def __init__(
        self,
        uow_factory: Callable[[], UnitOfWorkPort],
        query_calendar_uc: QueryCalendarAvailabilityUseCase,
    ) -> None:
        self._uow_factory = uow_factory
        self._query_calendar_uc = query_calendar_uc

    def execute(
        self,
        settings: DailyLoadSettingsSnapshot,
        *,
        reference_date: date | None = None,
        days: int = 7,
        horario_id_override: int | None = None,
    ) -> ProductivityAnalytics:
        tz = ZoneInfo(settings.timezone_name)
        today = reference_date or datetime.now(tz).date()
        # Ventana semanal iniciando en lunes de la semana de reference_date
        week_start = today - timedelta(days=today.weekday())
        week_end = week_start + timedelta(days=max(1, days) - 1)

        cal_snapshot = self._query_calendar_uc.query_range(
            week_start,
            week_end,
            settings,
            horario_id_override=horario_id_override,
        )

        with self._uow_factory() as uow:
            activities = uow.tasks_repo.list_activities()

        # Recopilar sesiones reales y planificadas en el rango desde versiones vigentes (AUD4-F01)
        real_minutes_by_day: dict[date, int] = {}
        planned_minutes_by_day: dict[date, int] = {}
        sesiones_totales = 0
        sesiones_completadas = 0
        total_planned_min = 0

        for act in activities:
            active_ver = act.plan.active_version if act.plan is not None else None
            if active_ver is not None:
                for jornada in active_ver.jornadas:
                    for ses in jornada.sesiones:
                        if ses.estado == WorkSessionStatus.REPROGRAMADA:
                            continue
                        ses_day = ses.inicio_utc.astimezone(tz).date()
                        if ses.es_registro_fuera_calendario:
                            # Excluir registros fuera de calendario de sesiones planificadas/completadas,
                            # pero contabilizar sus minutos reales si pertenecen a la semana evaluada.
                            if week_start <= ses_day <= week_end:
                                real_minutes_by_day[ses_day] = (
                                    real_minutes_by_day.get(ses_day, 0)
                                    + max(0, ses.tiempo_real_min)
                                )
                            continue

                        sesiones_totales += 1
                        if ses.estado == WorkSessionStatus.COMPLETADA:
                            sesiones_completadas += 1
                        if week_start <= ses_day <= week_end:
                            planned_minutes_by_day[ses_day] = (
                                planned_minutes_by_day.get(ses_day, 0) + max(0, ses.duracion_min)
                            )
                            real_minutes_by_day[ses_day] = (
                                real_minutes_by_day.get(ses_day, 0) + max(0, ses.tiempo_real_min)
                            )
                            total_planned_min += max(0, ses.duracion_min)

                    # Registros auditables fuera de calendario asociados a la jornada (sin sesion_id)
                    for rlog in jornada.registros_tiempo:
                        if rlog.sesion_id is not None or rlog.registrado_at is None:
                            continue
                        r_day = rlog.registrado_at.astimezone(tz).date()
                        if week_start <= r_day <= week_end:
                            real_minutes_by_day[r_day] = (
                                real_minutes_by_day.get(r_day, 0) + max(0, rlog.minutos)
                            )

            # Registros globales en la actividad (jornada_id=None, p. ej. boton +30m) dentro de la semana
            for rlog in act.registros_tiempo:
                if rlog.jornada_id is not None or rlog.sesion_id is not None:
                    continue
                if rlog.registrado_at is None:
                    continue
                r_day = rlog.registrado_at.astimezone(tz).date()
                if week_start <= r_day <= week_end:
                    real_minutes_by_day[r_day] = (
                        real_minutes_by_day.get(r_day, 0) + max(0, rlog.minutos)
                    )

        total_real_min = sum(real_minutes_by_day.values())

        class_minutes_week = sum(s.class_minutes for s in cal_snapshot.daily_summaries)
        daily_points: list[DailyProductivityPoint] = []
        for summary in cal_snapshot.daily_summaries:
            d = summary.fecha
            planned_m = max(summary.work_session_minutes, planned_minutes_by_day.get(d, 0))
            real_m = real_minutes_by_day.get(d, 0)
            events_m = summary.personal_blocking_minutes + summary.ics_blocking_minutes
            daily_points.append(
                DailyProductivityPoint(
                    fecha=d,
                    dia_label=f"{_DAY_ABBR[d.weekday()]} {d.strftime('%d/%m')}",
                    horas_clase=round(summary.class_minutes / 60.0, 2),
                    horas_planificadas=round(planned_m / 60.0, 2),
                    horas_reales=round(real_m / 60.0, 2),
                    horas_eventos=round(events_m / 60.0, 2),
                    ocupacion_pct=round(summary.occupancy_percent, 1),
                )
            )

        # Conteo de actividades por estado
        pendientes = sum(1 for a in activities if a.estado == TaskStatus.PENDING)
        en_desarrollo = sum(1 for a in activities if a.estado == TaskStatus.IN_PROGRESS)
        ref_dt = datetime(today.year, today.month, today.day, 12, 0, tzinfo=tz)
        vencidas = sum(
            1
            for a in activities
            if a.estado != TaskStatus.COMPLETED
            and a.overdue_status(now_local=ref_dt, timezone_name=settings.timezone_name)
            == OverdueStatus.VENCIDA
        )
        completadas = sum(1 for a in activities if a.estado == TaskStatus.COMPLETED)

        # Distribucion por asignatura
        subject_buckets: dict[str, dict[str, int]] = {}
        for act in activities:
            label = (
                f"{act.asignatura_codigo} · {act.asignatura_nombre}".strip(" ·")
                if act.asignatura_codigo or act.asignatura_nombre
                else "Sin asignatura"
            )
            bucket = subject_buckets.setdefault(
                label,
                {"total": 0, "done": 0, "est": 0, "real": 0},
            )
            bucket["total"] += 1
            if act.estado == TaskStatus.COMPLETED:
                bucket["done"] += 1
            bucket["est"] += max(0, act.tiempo_estimado_min or 0)
            bucket["real"] += max(0, act.tiempo_registrado_min)

        subject_points = tuple(
            SubjectProductivityPoint(
                asignatura_label=label,
                actividades_total=vals["total"],
                actividades_completadas=vals["done"],
                minutos_estimados=vals["est"],
                minutos_registrados=vals["real"],
                progreso_pct=round(
                    (vals["done"] / vals["total"]) * 100.0 if vals["total"] > 0 else 0.0,
                    1,
                ),
            )
            for label, vals in sorted(
                subject_buckets.items(),
                key=lambda kv: (-kv[1]["est"], kv[0]),
            )
        )

        compliance_pct = (
            round((sesiones_completadas / sesiones_totales) * 100.0, 1)
            if sesiones_totales > 0
            else 0.0
        )
        # Si hay sesiones en semana, usar suma semanal; si no, estimar desde actividades activas
        week_study_planned_hours = round(
            (total_planned_min if total_planned_min > 0 else sum(s.work_session_minutes for s in cal_snapshot.daily_summaries))
            / 60.0,
            2,
        )
        week_study_real_hours = round(total_real_min / 60.0, 2)

        return ProductivityAnalytics(
            rango_inicio=week_start,
            rango_fin=week_end,
            horas_clase_semana=round(class_minutes_week / 60.0, 2),
            horas_estudio_planificadas=week_study_planned_hours,
            horas_estudio_reales=week_study_real_hours,
            sesiones_totales=sesiones_totales,
            sesiones_completadas=sesiones_completadas,
            tasa_cumplimiento_sesiones_pct=compliance_pct,
            actividades_pendientes=pendientes,
            actividades_en_desarrollo=en_desarrollo,
            actividades_vencidas=vencidas,
            actividades_completadas=completadas,
            distribucion_diaria=tuple(daily_points),
            distribucion_asignaturas=subject_points,
        )
