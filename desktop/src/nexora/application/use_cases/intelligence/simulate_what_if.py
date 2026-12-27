"""Simulador What-If sobre PlanningSnapshot en memoria (cero mutacion en BD hasta aprobar)."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

from nexora.application.dto.calendar_dto import DailyLoadSettingsSnapshot
from nexora.application.dto.intelligence_dto import ApplyWhatIfResult
from nexora.application.dto.schedule_dto import CommitScheduleEditCommand
from nexora.application.dto.tasks_dto import (
    CreateActivityCommand,
    GeneratePlanCommand,
    ReorganizePlanCommand,
    UpdateActivityCommand,
)
from nexora.application.ports.unit_of_work import UnitOfWorkPort
from nexora.application.use_cases.calendar.query_calendar_availability import (
    QueryCalendarAvailabilityUseCase,
    build_availability_engine,
)
from nexora.application.use_cases.planner.edit_schedule import EditScheduleUseCase
from nexora.application.use_cases.tasks.generate_development_plan import (
    GenerateDevelopmentPlanUseCase,
)
from nexora.application.use_cases.tasks.manage_activities import ManageActivitiesUseCase
from nexora.application.use_cases.tasks.reorganize_development_plan import (
    ReorganizeDevelopmentPlanUseCase,
)
from nexora.domain.entities.calendar import (
    CalendarOccurrence,
    DailyAvailabilitySummary,
    SlotProposal,
)
from nexora.domain.entities.intelligence import (
    WhatIfDayDelta,
    WhatIfScenarioRequest,
    WhatIfScenarioResult,
)
from nexora.domain.entities.schedule import CandidateGroup
from nexora.domain.enums.domain_enums import (
    CalendarEventType,
    TaskCategory,
    TaskPriority,
)
from nexora.domain.exceptions.errors import NexoraError as DomainError
from nexora.domain.rules.overlap_rules import validate_schedule_groups
from nexora.domain.services.load_balancer import LoadBalancer
from nexora.domain.services.margin_calculator import MarginCalculator
from nexora.domain.services.rrule_expander import (
    expand_calendar_events,
    project_active_schedule_classes,
)

_DAY_ABBR = ("Lun", "Mar", "Mié", "Jue", "Vie", "Sáb", "Dom")


class SimulationService:
    """Clona el estado vigente en memoria para simular escenarios What-If sin tocar SQLite."""

    def __init__(
        self,
        uow_factory: Callable[[], UnitOfWorkPort],
        query_calendar_uc: QueryCalendarAvailabilityUseCase,
        *,
        edit_schedule_uc: EditScheduleUseCase | None = None,
        manage_activities_uc: ManageActivitiesUseCase | None = None,
        generate_plan_uc: GenerateDevelopmentPlanUseCase | None = None,
        reorganize_plan_uc: ReorganizeDevelopmentPlanUseCase | None = None,
    ) -> None:
        self._uow_factory = uow_factory
        self._query_calendar_uc = query_calendar_uc
        self._edit_schedule_uc = edit_schedule_uc
        self._manage_activities_uc = manage_activities_uc
        self._generate_plan_uc = generate_plan_uc
        self._reorganize_plan_uc = reorganize_plan_uc

    def preview(
        self,
        request: WhatIfScenarioRequest,
        settings: DailyLoadSettingsSnapshot,
        *,
        horario_id_override: int | None = None,
    ) -> WhatIfScenarioResult:
        """Ejecuta la simulacion 100% en memoria (solo lecturas SQLite, cero mutaciones)."""
        tz = ZoneInfo(settings.timezone_name)
        today = request.reference_today or datetime.now(tz).date()

        if request.scenario_type == "swap_group":
            return self._preview_swap_group(request, settings, today)
        if request.scenario_type == "move_deadline":
            return self._preview_move_deadline(request, settings, today, horario_id_override)
        if request.scenario_type == "insert_hypothetical_activity":
            return self._preview_insert_hypothetical(request, settings, today, horario_id_override)
        raise DomainError(f"Tipo de escenario What-If no soportado: {request.scenario_type}")

    def apply_scenario(
        self,
        request: WhatIfScenarioRequest,
        settings: DailyLoadSettingsSnapshot,
        *,
        horario_id_override: int | None = None,
    ) -> ApplyWhatIfResult:
        """Aplica en SQLite el escenario aprobado explicitamente por el usuario."""
        tz = ZoneInfo(settings.timezone_name)
        today = request.reference_today or datetime.now(tz).date()

        if request.scenario_type == "swap_group":
            if self._edit_schedule_uc is None:
                raise DomainError("EditScheduleUseCase no esta disponible para aplicar el cambio de grupo.")
            if request.horario_id is None or request.old_group_id is None or request.new_group_id is None:
                raise DomainError("Faltan horario_id, old_group_id o new_group_id para cambiar grupo.")
            with self._uow_factory() as uow:
                sched = uow.schedule_repo.get_schedule(request.horario_id)
                if sched is None or sched.version_activa_id is None:
                    raise DomainError(f"No existe el horario activo #{request.horario_id}.")
                ver = uow.schedule_repo.get_version_detailed(sched.version_activa_id)
                if ver is None:
                    raise DomainError("No se encontro la version activa del horario.")
                new_group_ids = [
                    g.grupo_id for g in ver.grupos if g.grupo_id != request.old_group_id
                ]
                if request.new_group_id not in new_group_ids:
                    new_group_ids.append(request.new_group_id)
                new_overrides = {
                    gid: ov for gid, ov in ver.overrides.items() if gid != request.old_group_id
                }
            edited = self._edit_schedule_uc.commit_edit(
                CommitScheduleEditCommand(
                    horario_id=request.horario_id,
                    group_ids=new_group_ids,
                    overrides=new_overrides,
                    motivo_nota="Escenario What-If aprobado desde Intelligence",
                )
            )
            return ApplyWhatIfResult(
                applied=True,
                scenario_type=request.scenario_type,
                message=(
                    f"Cambio de grupo aplicado creando la versión v{edited.version.numero_version} del horario."
                ),
                affected_entity_id=request.horario_id,
            )

        if request.scenario_type == "move_deadline":
            if self._manage_activities_uc is None or request.actividad_id is None or request.new_fecha_entrega is None:
                raise DomainError("Faltan datos para aplicar el cambio de fecha de entrega.")
            if request.new_fecha_entrega < today:
                raise DomainError(
                    "No se puede aplicar el escenario What-If: la nueva fecha de entrega "
                    f"({request.new_fecha_entrega.isoformat()}) es anterior a la fecha actual "
                    f"({today.isoformat()})."
                )
            act = self._manage_activities_uc.get_activity(request.actividad_id)
            if act is None:
                raise DomainError(f"No existe la actividad #{request.actividad_id}.")
            self._manage_activities_uc.update_activity(
                UpdateActivityCommand(
                    activity_id=request.actividad_id,
                    nombre=act.nombre,
                    categoria=act.categoria,
                    prioridad=act.prioridad,
                    fecha_entrega=request.new_fecha_entrega,
                    hora_entrega=act.hora_entrega,
                    asignatura_id=act.asignatura_id,
                    notas=act.notas,
                    objetivos=act.objetivos,
                    tiempo_estimado_min=act.tiempo_estimado_min,
                    duracion_sesion_preferida_min=act.duracion_sesion_preferida_min,
                )
            )
            if act.plan is not None and self._reorganize_plan_uc is not None:
                self._reorganize_plan_uc.execute(
                    ReorganizePlanCommand(
                        actividad_id=request.actividad_id,
                        daily_load=settings,
                        motivo_cambio=(
                            f"Escenario What-If aprobado: fecha de entrega movida a "
                            f"{request.new_fecha_entrega.isoformat()}"
                        ),
                        reference_today=today,
                    )
                )
            return ApplyWhatIfResult(
                applied=True,
                scenario_type=request.scenario_type,
                message=(
                    f"Fecha de entrega actualizada a {request.new_fecha_entrega.isoformat()} "
                    "y plan reorganizado."
                ),
                affected_entity_id=request.actividad_id,
            )

        if request.scenario_type == "insert_hypothetical_activity":
            if self._manage_activities_uc is None or request.hypothetical_fecha_entrega is None:
                raise DomainError("Faltan datos para crear la actividad simulada.")
            if request.hypothetical_fecha_entrega < today:
                raise DomainError(
                    "No se puede aplicar el escenario What-If: la fecha de entrega hipotética "
                    f"({request.hypothetical_fecha_entrega.isoformat()}) es anterior a la fecha actual "
                    f"({today.isoformat()})."
                )
            nombre = request.hypothetical_nombre.strip() or "Actividad simulada What-If"
            created = self._manage_activities_uc.create_activity(
                CreateActivityCommand(
                    nombre=nombre,
                    categoria=TaskCategory.TALLER,
                    prioridad=TaskPriority.HIGH,
                    fecha_entrega=request.hypothetical_fecha_entrega,
                    tiempo_estimado_min=max(30, int(request.hypothetical_minutos)),
                    notas="Creada tras aprobar simulación What-If en Intelligence.",
                )
            )
            if self._generate_plan_uc is not None and created.id is not None:
                self._generate_plan_uc.execute(
                    GeneratePlanCommand(
                        actividad_id=created.id,
                        daily_load=settings,
                        reference_today=today,
                    )
                )
            return ApplyWhatIfResult(
                applied=True,
                scenario_type=request.scenario_type,
                message=f"Actividad «{nombre}» creada y planificada desde el escenario What-If.",
                affected_entity_id=created.id,
            )

        raise DomainError(f"Tipo de escenario What-If no soportado: {request.scenario_type}")

    # --- Simulaciones puras en memoria ---

    def _preview_swap_group(
        self,
        request: WhatIfScenarioRequest,
        settings: DailyLoadSettingsSnapshot,
        today: date,
    ) -> WhatIfScenarioResult:
        if request.horario_id is None or request.old_group_id is None or request.new_group_id is None:
            raise DomainError("Selecciona horario, grupo actual y grupo alternativo para simular el cambio.")

        start_day = today
        end_day = today + timedelta(days=6)
        with self._uow_factory() as uow:
            sched = uow.schedule_repo.get_schedule(request.horario_id)
            if sched is None or sched.version_activa_id is None:
                raise DomainError(f"No existe un horario activo #{request.horario_id}.")
            ver = uow.schedule_repo.get_version_detailed(sched.version_activa_id)
            if ver is None:
                raise DomainError("No se encontro la version activa del horario.")
            all_period_groups = uow.schedule_repo.load_candidate_groups(sched.periodo_id)
            persisted_events = uow.calendar_repo.list_events()
            capacities = uow.calendar_repo.list_daily_capacities()

        by_id: dict[int, CandidateGroup] = {g.grupo_id: g for g in all_period_groups}
        new_group = by_id.get(request.new_group_id)
        if new_group is None:
            raise DomainError(f"No se encontro el grupo alternativo #{request.new_group_id} en el periodo.")

        before_groups = list(ver.grupos)
        after_groups = [g for g in before_groups if g.grupo_id != request.old_group_id]
        after_groups.append(new_group)
        after_overrides = {
            gid: ov for gid, ov in ver.overrides.items() if gid != request.old_group_id
        }

        validation_conflicts = validate_schedule_groups(after_groups)
        conflicts = tuple(c.mensaje for c in validation_conflicts)

        event_occs = expand_calendar_events(
            persisted_events, start_day, end_day, timezone_name=settings.timezone_name
        )
        before_classes = project_active_schedule_classes(
            before_groups, ver.overrides, persisted_events, start_day, end_day, timezone_name=settings.timezone_name
        )
        after_classes = project_active_schedule_classes(
            after_groups, after_overrides, persisted_events, start_day, end_day, timezone_name=settings.timezone_name
        )

        engine = build_availability_engine(settings)
        before_summaries = engine.evaluate_range(start_day, end_day, [*before_classes, *event_occs], capacities)
        after_summaries = engine.evaluate_range(start_day, end_day, [*after_classes, *event_occs], capacities)

        deltas, avg_occ_delta, free_delta = _compare_daily_summaries(before_summaries, after_summaries)
        feasible = len(conflicts) == 0
        summary_msg = (
            f"Cambiar a {new_group.asignatura_codigo} ({new_group.codigo_canonico}) no genera cruces; "
            f"cambio neto en tiempo libre útil: {free_delta:+d} min en 7 días."
            if feasible
            else f"El cambio a {new_group.asignatura_codigo} ({new_group.codigo_canonico}) genera {len(conflicts)} cruce(s)."
        )
        return WhatIfScenarioResult(
            scenario_type=request.scenario_type,
            resumen=summary_msg,
            es_factible=feasible,
            puede_aplicarse=feasible,
            conflictos_nuevos=conflicts,
            advertencias=() if feasible else ("No se recomienda aplicar mientras existan cruces horarios.",),
            cambio_ocupacion_promedio_pct=avg_occ_delta,
            cambio_libre_util_total_min=free_delta,
            deltas_diarios=deltas,
        )

    def _preview_move_deadline(
        self,
        request: WhatIfScenarioRequest,
        settings: DailyLoadSettingsSnapshot,
        today: date,
        horario_id_override: int | None,
    ) -> WhatIfScenarioResult:
        if request.actividad_id is None or request.new_fecha_entrega is None:
            raise DomainError("Selecciona una actividad y una nueva fecha de entrega.")
        with self._uow_factory() as uow:
            act = uow.tasks_repo.get_activity(request.actividad_id)
        if act is None:
            raise DomainError(f"No existe la actividad #{request.actividad_id}.")

        remaining_min = max(30, (act.tiempo_estimado_min or 120) - act.tiempo_registrado_min)
        end_day = max(today + timedelta(days=6), request.new_fecha_entrega, act.fecha_entrega)
        cal_snapshot = self._query_calendar_uc.query_range(
            today, end_day, settings, horario_id_override=horario_id_override
        )
        # Quitar ocurrencias actuales de la propia actividad para evaluar la nueva ventana limpia
        existing_event_ids: set[int] = set()
        if act.plan is not None and act.plan.active_version is not None:
            for j in act.plan.active_version.jornadas:
                for s in j.sesiones:
                    if s.evento_calendario_id is not None:
                        existing_event_ids.add(s.evento_calendario_id)
        base_occs = [
            o for o in cal_snapshot.occurrences if o.source_event_id not in existing_event_ids
        ]

        engine = build_availability_engine(settings)
        balancer = LoadBalancer(engine, timezone_name=settings.timezone_name)
        margin = MarginCalculator().calculate(
            fecha_entrega=request.new_fecha_entrega,
            today=today,
        )
        lb = balancer.propose_work_sessions(
            total_minutes_needed=remaining_min,
            start_day=today,
            end_day=max(today, margin.fecha_meta_planificacion),
            existing_occurrences=base_occs,
            capacity_overrides=cal_snapshot.capacity_overrides,
        )

        # Comparar impacto diario en proximos 7 dias (antes vs despues con sesiones propuestas)
        window_end = min(end_day, today + timedelta(days=6))
        simulated_occs = _proposals_to_occurrences(
            lb.proposals, title=f"[Simulación] {act.nombre}"
        )
        before_summaries = engine.evaluate_range(
            today, window_end, cal_snapshot.occurrences, cal_snapshot.capacity_overrides
        )
        after_summaries = engine.evaluate_range(
            today, window_end, [*base_occs, *simulated_occs], cal_snapshot.capacity_overrides
        )
        deltas, avg_occ_delta, free_delta = _compare_daily_summaries(before_summaries, after_summaries)
        feasible = lb.remaining_unscheduled_minutes == 0
        warns = tuple(w.message for w in lb.warnings)
        summary_msg = (
            f"Mover «{act.nombre}» al {request.new_fecha_entrega.isoformat()} permite programar "
            f"{lb.scheduled_minutes} / {remaining_min} min (quedan {lb.remaining_unscheduled_minutes} min sin horario)."
        )
        return WhatIfScenarioResult(
            scenario_type=request.scenario_type,
            resumen=summary_msg,
            es_factible=feasible,
            puede_aplicarse=request.new_fecha_entrega >= today,
            advertencias=warns,
            sesiones_programables_min=lb.scheduled_minutes,
            esfuerzo_sin_horario_min=lb.remaining_unscheduled_minutes,
            cambio_ocupacion_promedio_pct=avg_occ_delta,
            cambio_libre_util_total_min=free_delta,
            deltas_diarios=deltas,
        )

    def _preview_insert_hypothetical(
        self,
        request: WhatIfScenarioRequest,
        settings: DailyLoadSettingsSnapshot,
        today: date,
        horario_id_override: int | None,
    ) -> WhatIfScenarioResult:
        if request.hypothetical_fecha_entrega is None:
            raise DomainError("Indica la fecha de entrega de la actividad hipotetica.")
        needed_min = max(30, int(request.hypothetical_minutos))
        target_end = max(today, request.hypothetical_fecha_entrega)
        window_end = max(today + timedelta(days=6), target_end)

        cal_snapshot = self._query_calendar_uc.query_range(
            today, window_end, settings, horario_id_override=horario_id_override
        )
        engine = build_availability_engine(settings)
        balancer = LoadBalancer(engine, timezone_name=settings.timezone_name)
        margin = MarginCalculator().calculate(
            fecha_entrega=target_end,
            today=today,
        )
        lb = balancer.propose_work_sessions(
            total_minutes_needed=needed_min,
            start_day=today,
            end_day=max(today, margin.fecha_meta_planificacion),
            existing_occurrences=cal_snapshot.occurrences,
            capacity_overrides=cal_snapshot.capacity_overrides,
        )

        compare_end = min(window_end, today + timedelta(days=6))
        simulated_occs = _proposals_to_occurrences(
            lb.proposals,
            title=f"[Hipotética] {request.hypothetical_nombre or 'Nueva actividad'}",
        )
        before_summaries = engine.evaluate_range(
            today, compare_end, cal_snapshot.occurrences, cal_snapshot.capacity_overrides
        )
        after_summaries = engine.evaluate_range(
            today,
            compare_end,
            [*cal_snapshot.occurrences, *simulated_occs],
            cal_snapshot.capacity_overrides,
        )
        deltas, avg_occ_delta, free_delta = _compare_daily_summaries(before_summaries, after_summaries)
        feasible = lb.remaining_unscheduled_minutes == 0
        warns = tuple(w.message for w in lb.warnings)
        label = request.hypothetical_nombre.strip() or "Actividad hipotética"
        summary_msg = (
            f"Insertar «{label}» ({needed_min} min para {target_end.isoformat()}) logra programar "
            f"{lb.scheduled_minutes} min con tus límites actuales "
            f"({lb.remaining_unscheduled_minutes} min sin cupo)."
        )
        return WhatIfScenarioResult(
            scenario_type=request.scenario_type,
            resumen=summary_msg,
            es_factible=feasible,
            puede_aplicarse=request.hypothetical_fecha_entrega >= today,
            advertencias=warns,
            sesiones_programables_min=lb.scheduled_minutes,
            esfuerzo_sin_horario_min=lb.remaining_unscheduled_minutes,
            cambio_ocupacion_promedio_pct=avg_occ_delta,
            cambio_libre_util_total_min=free_delta,
            deltas_diarios=deltas,
        )


def _proposals_to_occurrences(
    proposals: Sequence[SlotProposal],
    *,
    title: str,
) -> list[CalendarOccurrence]:
    occs: list[CalendarOccurrence] = []
    for idx, prop in enumerate(proposals):
        inicio = prop.inicio_local
        fin = prop.fin_local
        occs.append(
            CalendarOccurrence(
                occurrence_key=f"whatif:{idx}:{inicio.isoformat()}",
                source_event_id=None,
                tipo_evento=CalendarEventType.SESION_TRABAJO,
                titulo=title,
                descripcion="Sesión simulada What-If",
                ubicacion_texto="Simulación What-If",
                inicio_local=inicio,
                fin_local=fin,
                inicio_utc=inicio.astimezone(UTC),
                fin_utc=fin.astimezone(UTC),
                instance_date=prop.fecha,
                todo_el_dia=False,
                bloquea_disponibilidad=True,
                color_hex="#8B5CF6",
            )
        )
    return occs


def _compare_daily_summaries(
    before: Sequence[DailyAvailabilitySummary],
    after: Sequence[DailyAvailabilitySummary],
) -> tuple[tuple[WhatIfDayDelta, ...], float, int]:
    deltas: list[WhatIfDayDelta] = []
    occ_diffs: list[float] = []
    free_diff_total = 0
    for b, a in zip(before, after, strict=False):
        fecha = b.fecha
        b_occ = float(b.occupancy_percent)
        a_occ = float(a.occupancy_percent)
        b_free = int(b.usable_free_minutes)
        a_free = int(a.usable_free_minutes)
        b_warn_msgs = {w.message for w in b.warnings}
        new_warns = tuple(w.message for w in a.warnings if w.message not in b_warn_msgs)
        occ_diffs.append(a_occ - b_occ)
        free_diff_total += a_free - b_free
        deltas.append(
            WhatIfDayDelta(
                fecha=fecha,
                dia_label=f"{_DAY_ABBR[fecha.weekday()]} {fecha.strftime('%d/%m')}",
                ocupacion_antes_pct=round(b_occ, 1),
                ocupacion_despues_pct=round(a_occ, 1),
                libre_util_antes_min=b_free,
                libre_util_despues_min=a_free,
                advertencias_nuevas=new_warns,
            )
        )
    avg_occ = round(sum(occ_diffs) / len(occ_diffs), 1) if occ_diffs else 0.0
    return tuple(deltas), avg_occ, free_diff_total
