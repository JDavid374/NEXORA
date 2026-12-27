"""Caso de uso: Accion 'Reorganizar plan de desarrollo' en 12 pasos deterministas (Seccion 4.10.3)."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any
from zoneinfo import ZoneInfo

from nexora.application.dto.tasks_dto import PlanOperationResult, ReorganizePlanCommand
from nexora.application.ports.ai_provider_port import AIServicePort
from nexora.application.ports.unit_of_work import UnitOfWorkPort
from nexora.application.services.event_bus import DomainEvent, EventBus
from nexora.application.use_cases.calendar.manage_calendar_events import CALENDAR_UPDATED_EVENT
from nexora.application.use_cases.calendar.query_calendar_availability import (
    build_availability_engine,
)
from nexora.application.use_cases.tasks.generate_development_plan import (
    _compact_stages_and_journeys,
    _strip_journey_prefix,
)
from nexora.application.use_cases.tasks.manage_activities import TASKS_UPDATED_EVENT
from nexora.domain.entities.calendar import EventoCalendario
from nexora.domain.entities.schedule import CandidateGroup, GroupOverride
from nexora.domain.enums.domain_enums import (
    CalendarEventType,
    JourneyStatus,
    ScheduleStatus,
    StateChangeOrigin,
    TaskStatus,
    WorkSessionStatus,
)
from nexora.domain.exceptions.errors import DomainValidationError, PersistenceError
from nexora.domain.services.load_balancer import LoadBalancer
from nexora.domain.services.margin_calculator import MarginCalculator
from nexora.domain.services.plan_lifecycle_rules import evaluate_plan_lifecycle
from nexora.domain.services.rrule_expander import (
    expand_calendar_events,
    project_active_schedule_classes,
)

PLAN_REORGANIZED_EVENT = "tasks.plan_reorganized"


class ReorganizeDevelopmentPlanUseCase:
    """Replanificacion determinista en 12 pasos preservando avances, tiempo y versiones previas.

    Invariantes estrictas:
    - Las jornadas `completada` son inmutables (nunca se borran ni reprograman).
    - Todos los registros de tiempo invertido (`tiempo_real_min`, `tiempo_registrado_min`) se preservan.
    - Las versiones anteriores (`v1..vN`) permanecen intactas; siempre genera `vN+1` enlazada
      a `version_origen_id`.
    - `fecha_entrega` real nunca se altera.
    """

    def __init__(
        self,
        uow_factory: Callable[[], UnitOfWorkPort],
        event_bus: EventBus,
        *,
        ai_service: AIServicePort | None = None,
    ) -> None:
        self._uow_factory = uow_factory
        self._event_bus = event_bus
        self._ai_service = ai_service

    def execute(self, cmd: ReorganizePlanCommand) -> PlanOperationResult:
        tz = ZoneInfo(cmd.daily_load.timezone_name)
        now_local = datetime.now(tz)
        today = cmd.reference_today or now_local.date()
        min_start_dt: datetime | None = now_local if cmd.reference_today is None else None

        # Diagnostico IA opcional ANTES de abrir la transaccion de escritura SQLite
        ai_used = False
        ai_notes = ""
        if cmd.use_ai and self._ai_service is not None:
            with self._uow_factory() as read_uow:
                preview_act = read_uow.tasks_repo.get_activity(cmd.actividad_id)
                preview_ver = (
                    read_uow.tasks_repo.get_plan_version(preview_act.plan.version_vigente_id)
                    if preview_act is not None
                    and preview_act.plan is not None
                    and preview_act.plan.version_vigente_id is not None
                    else None
                )
            if preview_act is not None and preview_ver is not None:
                pend_lines = [
                    f"- {j.titulo} ({j.esfuerzo_pendiente_min} min pendientes)"
                    for j in preview_ver.jornadas
                    if j.estado != JourneyStatus.COMPLETADA
                ]
                sugg, warn = self._ai_service.suggest_replan(
                    nombre=preview_act.nombre,
                    motivo=cmd.motivo_cambio,
                    pendientes_resumen="\n".join(pend_lines) or "Sin jornadas pendientes.",
                    minutos_pendientes=max(0, preview_ver.esfuerzo_pendiente_min),
                )
                if sugg is not None:
                    ai_used = True
                    actions_txt = "; ".join(sugg.acciones_sugeridas)
                    ai_notes = (
                        f"Diagnóstico IA: {sugg.resumen_diagnostico}"
                        + (f" | Prioridades: {actions_txt}" if actions_txt else "")
                    )
                elif warn:
                    ai_notes = warn

        with self._uow_factory() as uow:
            # Paso 1: Recuperar actividad y VersionPlan vigente (sin mutar la version historica!)
            act = uow.tasks_repo.get_activity(cmd.actividad_id)
            if act is None:
                raise PersistenceError(f"Actividad #{cmd.actividad_id} no encontrada.")
            if act.plan is None or act.plan.version_vigente_id is None:
                raise DomainValidationError(
                    "La actividad aún no tiene un plan de desarrollo vigente para reorganizar."
                )
            current_ver = uow.tasks_repo.get_plan_version(act.plan.version_vigente_id)
            if current_ver is None:
                raise PersistenceError("Versión vigente del plan no encontrada.")

            # Validar ids de actualizaciones rapidas contra la version vigente (A3-02, A3-03)
            valid_j_ids = {int(j.id) for j in current_ver.jornadas if j.id is not None}
            valid_ins_ids = {
                int(i.id) for j in current_ver.jornadas for i in j.instrucciones if i.id is not None
            }
            completed_ins_set = {int(i) for i in cmd.completed_instruction_ids}
            completed_j_set = {int(j) for j in cmd.completed_journey_ids}
            if not completed_j_set.issubset(valid_j_ids):
                raise DomainValidationError(
                    "Alguna jornada marcada como completada no pertenece a la versión vigente del plan."
                )
            if not completed_ins_set.issubset(valid_ins_ids):
                raise DomainValidationError(
                    "Alguna instrucción marcada como completada no pertenece a la versión vigente del plan."
                )
            if (
                cmd.extra_logged_jornada_id is not None
                and int(cmd.extra_logged_jornada_id) not in valid_j_ids
            ):
                raise DomainValidationError(
                    f"La jornada #{cmd.extra_logged_jornada_id} no pertenece a la versión vigente del plan."
                )

            # Calcular distribucion explicita de `extra_logged_minutes` sobre jornadas (A3-03)
            # sin alterar la version historica `current_ver` (A3-02)
            extra_by_journey_id: dict[int, int] = {}
            extra_total = max(0, int(cmd.extra_logged_minutes))
            if extra_total > 0:
                if cmd.extra_logged_jornada_id is not None:
                    extra_by_journey_id[int(cmd.extra_logged_jornada_id)] = extra_total
                else:
                    pend_for_extra = [
                        j
                        for j in current_ver.jornadas
                        if j.estado != JourneyStatus.COMPLETADA
                        and int(j.id or -1) not in completed_j_set
                    ]
                    if pend_for_extra:
                        rem_to_alloc = extra_total
                        for idx_e, pj in enumerate(pend_for_extra):
                            if rem_to_alloc <= 0 or pj.id is None:
                                break
                            gap = max(0, int(pj.duracion_estimada_min) - int(pj.tiempo_real_min))
                            alloc = (
                                rem_to_alloc
                                if idx_e == len(pend_for_extra) - 1
                                else min(rem_to_alloc, gap)
                            )
                            if alloc > 0:
                                extra_by_journey_id[int(pj.id)] = alloc
                                rem_to_alloc -= alloc
                    elif current_ver.jornadas:
                        # Si todas las jornadas quedaron completadas, atribuir a la ultima jornada
                        # para que los minutos adicionales nunca desaparezcan de la contabilidad (A4-02)
                        last_j = current_ver.jornadas[-1]
                        if last_j.id is not None:
                            extra_by_journey_id[int(last_j.id)] = extra_total
                uow.tasks_repo.add_logged_time(
                    cmd.actividad_id,
                    extra_total,
                    jornada_id=None,
                    record_global_log=False,
                )

            # Pasos 2, 3 y 4: Separar jornadas completadas (incluyendo las marcadas en este flujo) vs pendientes
            completed_journeys = []
            pending_journeys = []
            for j in current_ver.jornadas:
                j_id = int(j.id or -1)
                j_ins_all_done = bool(j.instrucciones) and all(
                    i.completada or (int(i.id or -1) in completed_ins_set)
                    for i in j.instrucciones
                )
                is_done = (
                    j.estado == JourneyStatus.COMPLETADA
                    or j_id in completed_j_set
                    or j_ins_all_done
                )
                if is_done:
                    completed_journeys.append(j)
                else:
                    pending_journeys.append(j)

            # A4-01: Liberar disponibilidad de las sesiones NO completadas sin eliminar los eventos ORM
            # de la version historica (evita ON DELETE SET NULL sobre SesionTrabajoORM de v1..vN).
            # CalendarRepository.list_events() excluira automaticamente estos eventos una vez que vN+1
            # pase a ser version_vigente_id.
            superseded_cal_ids: set[int] = set()
            for pj in pending_journeys:
                for s in pj.sesiones:
                    if (
                        s.evento_calendario_id is not None
                        and s.estado != WorkSessionStatus.COMPLETADA
                    ):
                        superseded_cal_ids.add(int(s.evento_calendario_id))

            # Calcular esfuerzo remanente por cada jornada pendiente descontando tiempo previo + adicional (A3-03)
            # y descontando de forma idempotente cualquier tiempo global (+30m) aun no aplicado (A5-02)
            pending_remaining_durs: list[int] = []
            for pj in pending_journeys:
                j_id = int(pj.id or -1)
                j_real_total = int(pj.tiempo_real_min) + extra_by_journey_id.get(j_id, 0)
                rem = max(0, int(pj.duracion_estimada_min) - j_real_total)
                pending_remaining_durs.append(rem)

            total_global_min = int(act.tiempo_global_sin_jornada_min)
            unapplied_global = max(0, total_global_min - int(current_ver.tiempo_global_aplicado_min))
            if unapplied_global > 0 and pending_remaining_durs:
                rem_global = unapplied_global
                for idx_g in range(len(pending_remaining_durs)):
                    if rem_global <= 0:
                        break
                    deduct = min(pending_remaining_durs[idx_g], rem_global)
                    pending_remaining_durs[idx_g] -= deduct
                    rem_global -= deduct
            total_pending_min = sum(pending_remaining_durs)

            # Paso 7-8: Evaluar fecha_entrega real (intacta), margen y disponibilidad via AvailabilityEngine
            margin_calc = MarginCalculator(cmd.margin_table)
            margin_res = margin_calc.calculate(
                fecha_entrega=act.fecha_entrega,
                today=today,
                override_margin_days=cmd.override_margin_days,
            )

            schedules = uow.schedule_repo.list_schedules()
            active_sched = next(
                (s for s in schedules if s.tipo_estado == ScheduleStatus.MATRICULADO),
                next((s for s in schedules if s.tipo_estado == ScheduleStatus.PLANIFICADO), None),
            )
            active_groups: list[CandidateGroup] = []
            active_overrides: dict[int, GroupOverride] = {}
            if active_sched is not None and active_sched.version_activa_id is not None:
                ver_h = uow.schedule_repo.get_version_detailed(active_sched.version_activa_id)
                if ver_h is not None:
                    active_groups = list(ver_h.grupos)
                    active_overrides = dict(ver_h.overrides)

            persisted_events = [
                ev
                for ev in uow.calendar_repo.list_events()
                if ev.id not in superseded_cal_ids
            ]
            capacities = uow.calendar_repo.list_daily_capacities()
            uid = uow.calendar_repo.get_default_user_id()

            avail_engine = build_availability_engine(cmd.daily_load)
            balancer = LoadBalancer(avail_engine, timezone_name=cmd.daily_load.timezone_name)

            margin_was_relaxed = False
            best_balance = None
            while True:
                horizon_end = max(today, margin_res.fecha_meta_planificacion)
                class_occs = project_active_schedule_classes(
                    active_groups,
                    active_overrides,
                    persisted_events,
                    today,
                    horizon_end,
                    timezone_name=cmd.daily_load.timezone_name,
                )
                ev_occs = expand_calendar_events(
                    persisted_events,
                    today,
                    horizon_end,
                    timezone_name=cmd.daily_load.timezone_name,
                )
                max_end_dt = (
                    datetime.combine(act.fecha_entrega, act.hora_entrega, tzinfo=tz)
                    if act.hora_entrega is not None
                    else None
                )
                bal = balancer.propose_work_sessions(
                    total_minutes_needed=total_pending_min,
                    start_day=today,
                    end_day=horizon_end,
                    existing_occurrences=[*class_occs, *ev_occs],
                    capacity_overrides=capacities,
                    preferred_session_minutes=(
                        pending_remaining_durs[0] if len(pending_remaining_durs) == 1 else None
                    ),
                    min_start_datetime_local=min_start_dt,
                    max_end_datetime_local=max_end_dt,
                )
                best_balance = bal
                if bal.is_complete:
                    break
                relaxed = margin_calc.relax_margin_toward_deadline(margin_res, today=today)
                if relaxed is None:
                    break
                margin_res = relaxed
                margin_was_relaxed = True

            assert best_balance is not None

            # Paso 9-11: Crear VersionPlan vN+1 conservando intactas jornadas completadas y v1..vN
            stage_order_by_id = {st.id: st.orden for st in current_ver.etapas if st.id is not None}
            stages_payload: list[dict[str, Any]] = [
                {
                    "orden": st.orden,
                    "titulo": st.titulo,
                    "descripcion": st.descripcion,
                    "resultado_esperado": st.resultado_esperado,
                }
                for st in current_ver.etapas
            ]

            new_journeys_payload: list[dict[str, Any]] = []
            order_counter = 1

            # 1) Copiar jornadas completadas (inmutables) con sus sesiones reales y registros independientes (A5-04)
            now_utc = datetime.now(UTC)
            for cj in completed_journeys:
                cj_id = int(cj.id or -1)
                cj_extra = extra_by_journey_id.get(cj_id, 0)
                cj_total_real = int(cj.tiempo_real_min) + cj_extra
                cj_sessions: list[dict[str, Any]] = [
                    {
                        "evento_calendario_id": s.evento_calendario_id,
                        "inicio_utc": s.inicio_utc,
                        "fin_utc": s.fin_utc,
                        "duracion_min": s.duracion_min,
                        "estado": s.estado.value,
                        "tiempo_real_min": s.tiempo_real_min,
                    }
                    for s in cj.sesiones
                    if not s.es_registro_fuera_calendario
                ]
                cj_logs: list[dict[str, Any]] = [
                    {
                        "minutos": int(r.minutos),
                        "origen": r.origen,
                        "registrado_at": r.registrado_at or now_utc,
                        "nota": r.nota,
                    }
                    for r in cj.registros_tiempo
                    if r.sesion_id is None
                ]
                if cj_extra > 0:
                    cj_logs.append(
                        {
                            "minutos": cj_extra,
                            "origen": "reorganizacion",
                            "registrado_at": now_utc,
                            "nota": cmd.motivo_cambio.strip() or "Tiempo adicional en reorganización",
                        }
                    )
                existing_acc = sum(int(s["tiempo_real_min"]) for s in cj_sessions) + sum(
                    int(lg["minutos"]) for lg in cj_logs
                )
                unrep = max(0, cj_total_real - existing_acc)
                if unrep > 0:
                    cj_logs.append(
                        {
                            "minutos": unrep,
                            "origen": "fuera_calendario",
                            "registrado_at": cj.completada_at or now_utc,
                            "nota": "Tiempo previo preservado",
                        }
                    )
                new_journeys_payload.append(
                    {
                        "etapa_orden": (
                            stage_order_by_id.get(cj.etapa_id)
                            if cj.etapa_id is not None
                            else None
                        ),
                        "orden": order_counter,
                        "titulo": _strip_journey_prefix(cj.titulo),
                        "fecha_sugerida": cj.fecha_sugerida,
                        "duracion_estimada_min": cj.duracion_estimada_min,
                        "resultado_esperado": cj.resultado_esperado,
                        "estado": JourneyStatus.COMPLETADA.value,
                        "notas": cj.notas,
                        "completada_at": cj.completada_at or now_utc,
                        "tiempo_real_min": cj_total_real,
                        "instrucciones": [
                            {
                                "contenido": i.contenido,
                                "completada": bool(
                                    i.completada or (int(i.id or -1) in completed_ins_set)
                                ),
                            }
                            for i in cj.instrucciones
                        ],
                        "sesiones": cj_sessions,
                        "registros_tiempo": cj_logs,
                    }
                )
                order_counter += 1

            # 2) Redistribuir jornadas pendientes preservando etapas (A3-05/A4-04) y registros independientes (A5-04)
            proposals = list(best_balance.proposals)
            sessions_created = 0
            raw_pending_items: list[dict[str, Any]] = []
            for idx_p, pj in enumerate(pending_journeys):
                pj_id = int(pj.id or -1)
                pj_extra = extra_by_journey_id.get(pj_id, 0)
                pj_real = int(pj.tiempo_real_min) + pj_extra
                pj_rem = pending_remaining_durs[idx_p]

                # Preservar registros independientes reales sin inventar sesiones sinteticas (A5-04)
                pj_logs: list[dict[str, Any]] = [
                    {
                        "minutos": int(r.minutos),
                        "origen": r.origen,
                        "registrado_at": r.registrado_at or now_utc,
                        "nota": r.nota,
                    }
                    for r in pj.registros_tiempo
                ]
                prev_logged_sum = sum(int(lg["minutos"]) for lg in pj_logs)
                prev_missing = max(0, int(pj.tiempo_real_min) - prev_logged_sum)
                if prev_missing > 0:
                    pj_logs.append(
                        {
                            "minutos": prev_missing,
                            "origen": "fuera_calendario",
                            "registrado_at": now_utc,
                            "nota": "Avance previo preservado",
                        }
                    )
                if pj_extra > 0:
                    pj_logs.append(
                        {
                            "minutos": pj_extra,
                            "origen": "reorganizacion",
                            "registrado_at": now_utc,
                            "nota": cmd.motivo_cambio.strip() or "Tiempo adicional en reorganización",
                        }
                    )

                raw_pending_items.append(
                    {
                        "etapa_orden": (
                            stage_order_by_id.get(pj.etapa_id) if pj.etapa_id is not None else None
                        ),
                        "orden": idx_p + 1,
                        "titulo": pj.titulo,
                        "fecha_sugerida": pj.fecha_sugerida,
                        "duracion_estimada_min": pj_rem + pj_real,
                        "remanente_min": pj_rem,
                        "tiempo_real_min": pj_real,
                        "resultado_esperado": pj.resultado_esperado,
                        "notas": pj.notas,
                        "registros_tiempo": pj_logs,
                        "instrucciones": [
                            {
                                "contenido": i.contenido,
                                "completada": bool(
                                    i.completada or (int(i.id or -1) in completed_ins_set)
                                ),
                            }
                            for i in pj.instrucciones
                        ],
                    }
                )

            # A4-04: Reconstruccion y remapeo exacto de etapas para jornadas completadas y pendientes
            completed_stage_ords = {
                int(j["etapa_orden"])
                for j in new_journeys_payload
                if j.get("etapa_orden") is not None
            }
            target_pending_count = len(proposals) if proposals else (1 if raw_pending_items else 0)
            if raw_pending_items:
                # Etapas usadas exclusivamente o parcialmente por jornadas pendientes
                comp_stages, compacted_pending = _compact_stages_and_journeys(
                    stages_payload,
                    raw_pending_items,
                    target_pending_count,
                )
                pending_used_comp_ords = {
                    int(cp["etapa_orden"])
                    for cp in compacted_pending
                    if cp.get("etapa_orden") is not None
                }

                rebuilt_stages: list[dict[str, Any]] = []
                completed_old_to_new: dict[int, int] = {}
                next_st_ord = 1

                # 1) Conservar siempre todas las etapas que contienen jornadas completadas
                for st in sorted(stages_payload, key=lambda x: int(x["orden"])):
                    orig_ord = int(st["orden"])
                    if orig_ord in completed_stage_ords:
                        completed_old_to_new[orig_ord] = next_st_ord
                        rebuilt_stages.append(
                            {
                                "orden": next_st_ord,
                                "titulo": st["titulo"],
                                "descripcion": st.get("descripcion", ""),
                                "resultado_esperado": st.get("resultado_esperado", ""),
                            }
                        )
                        next_st_ord += 1

                # Remapear jornadas completadas a sus ordenes de etapa definitivos
                for cj_p in new_journeys_payload:
                    if cj_p.get("etapa_orden") is not None:
                        cj_p["etapa_orden"] = completed_old_to_new[int(cj_p["etapa_orden"])]

                # 2) Incorporar etapas de jornadas pendientes sin colisiones de orden ni duplicaciones
                comp_ord_to_new: dict[int, int] = {}
                for cs in sorted(comp_stages, key=lambda x: int(x["orden"])):
                    c_ord = int(cs["orden"])
                    if c_ord not in pending_used_comp_ords:
                        continue
                    raw_srcs = cs.get("source_stage_orders")
                    src_ords = (
                        [int(o) for o in raw_srcs]
                        if isinstance(raw_srcs, list) and raw_srcs
                        else [c_ord]
                    )
                    # Si representa exactamente 1 etapa ya conservada para completadas, reutilizarla
                    if len(src_ords) == 1 and src_ords[0] in completed_old_to_new:
                        comp_ord_to_new[c_ord] = completed_old_to_new[src_ords[0]]
                    else:
                        comp_ord_to_new[c_ord] = next_st_ord
                        rebuilt_stages.append(
                            {
                                "orden": next_st_ord,
                                "titulo": cs["titulo"],
                                "descripcion": cs.get("descripcion", ""),
                                "resultado_esperado": cs.get("resultado_esperado", ""),
                            }
                        )
                        next_st_ord += 1

                for cp in compacted_pending:
                    if cp.get("etapa_orden") is not None:
                        cp["etapa_orden"] = comp_ord_to_new[int(cp["etapa_orden"])]

                stages_payload = rebuilt_stages
            else:
                compacted_pending = []
                # Conservar solo etapas asociadas a jornadas completadas (ordenadas 1..K)
                rebuilt_only_done: list[dict[str, Any]] = []
                done_map: dict[int, int] = {}
                nxt = 1
                for st in sorted(stages_payload, key=lambda x: int(x["orden"])):
                    orig_ord = int(st["orden"])
                    if orig_ord in completed_stage_ords:
                        done_map[orig_ord] = nxt
                        rebuilt_only_done.append(
                            {
                                "orden": nxt,
                                "titulo": st["titulo"],
                                "descripcion": st.get("descripcion", ""),
                                "resultado_esperado": st.get("resultado_esperado", ""),
                            }
                        )
                        nxt += 1
                for cj_p in new_journeys_payload:
                    if cj_p.get("etapa_orden") is not None:
                        cj_p["etapa_orden"] = done_map[int(cj_p["etapa_orden"])]
                stages_payload = rebuilt_only_done

            scheduled_pending_total = sum(p.duracion_min for p in proposals)
            unscheduled_pending_total = max(0, total_pending_min - scheduled_pending_total)

            for g_idx, p_item in enumerate(compacted_pending):
                assigned_sessions: list[dict[str, Any]] = []
                suggested_date = p_item.get("fecha_sugerida")
                total_real_min = int(p_item.get("tiempo_real_min", 0))
                is_last = g_idx == len(compacted_pending) - 1

                if is_last:
                    matched_props = proposals[g_idx:] if g_idx < len(proposals) else []
                else:
                    matched_props = [proposals[g_idx]] if g_idx < len(proposals) else []

                merged_title = str(p_item["titulo"])
                merged_res = str(p_item.get("resultado_esperado", ""))
                merged_notes_parts = (
                    [str(p_item.get("notas", "")).strip()]
                    if str(p_item.get("notas", "")).strip()
                    else []
                )
                if cmd.extra_notes.strip():
                    merged_notes_parts.append(cmd.extra_notes.strip())

                if matched_props:
                    suggested_date = matched_props[0].fecha
                    programmed_here = sum(p.duracion_min for p in matched_props)
                    rem_est = programmed_here + (unscheduled_pending_total if is_last else 0)
                    total_est_for_journey = total_real_min + rem_est
                    if is_last and unscheduled_pending_total > 0:
                        merged_notes_parts.append(
                            f"Esfuerzo pendiente sin horario asignado: {unscheduled_pending_total} min."
                        )
                    for prop in matched_props:
                        cal_ev = uow.calendar_repo.create_event(
                            EventoCalendario(
                                id=None,
                                usuario_id=uid,
                                tipo_evento=CalendarEventType.SESION_TRABAJO,
                                titulo=f"{act.nombre} · {merged_title}",
                                descripcion=merged_res,
                                ubicacion_texto=act.asignatura_codigo or "Estudio autónomo",
                                inicio_utc=prop.inicio_local.astimezone(UTC),
                                fin_utc=prop.fin_local.astimezone(UTC),
                                todo_el_dia=False,
                                bloquea_disponibilidad=True,
                                referencia_entidad_id=act.id,
                                color_hex="#7C3AED",
                            )
                        )
                        assigned_sessions.append(
                            {
                                "evento_calendario_id": cal_ev.id,
                                "inicio_utc": prop.inicio_local.astimezone(UTC),
                                "fin_utc": prop.fin_local.astimezone(UTC),
                                "duracion_min": prop.duracion_min,
                                "estado": WorkSessionStatus.PROGRAMADA.value,
                                "tiempo_real_min": 0,
                            }
                        )
                        sessions_created += 1
                else:
                    total_est_for_journey = max(15, int(p_item["duracion_estimada_min"]))
                    if unscheduled_pending_total > 0:
                        merged_notes_parts.append(
                            f"Sin disponibilidad en calendario: {unscheduled_pending_total} min pendientes."
                        )

                merged_notes = "\n".join(dict.fromkeys(merged_notes_parts))
                merged_ins = list(p_item.get("instrucciones", ()))
                merged_logs = list(p_item.get("registros_tiempo", ()))
                has_progress = total_real_min > 0 or any(bool(i["completada"]) for i in merged_ins)
                rem_after = max(0, total_est_for_journey - total_real_min)
                j_state = (
                    JourneyStatus.COMPLETADA.value
                    if rem_after == 0 and total_real_min > 0
                    else (
                        JourneyStatus.EN_DESARROLLO.value
                        if has_progress
                        else JourneyStatus.PENDIENTE.value
                    )
                )

                new_journeys_payload.append(
                    {
                        "etapa_orden": p_item.get("etapa_orden"),
                        "orden": order_counter,
                        "titulo": merged_title,
                        "fecha_sugerida": suggested_date,
                        "duracion_estimada_min": max(15, total_est_for_journey),
                        "resultado_esperado": merged_res,
                        "estado": j_state,
                        "notas": merged_notes,
                        "completada_at": (
                            datetime.now(UTC) if j_state == JourneyStatus.COMPLETADA.value else None
                        ),
                        "tiempo_real_min": total_real_min,
                        "instrucciones": merged_ins,
                        "sesiones": assigned_sessions,
                        "registros_tiempo": merged_logs,
                    }
                )
                order_counter += 1

            effective_motivo = cmd.motivo_cambio
            if ai_used and ai_notes:
                effective_motivo = f"{cmd.motivo_cambio} · {ai_notes}"[:400]

            plan, new_ver = uow.tasks_repo.create_or_add_plan_version(
                actividad_id=act.id or cmd.actividad_id,
                objetivo_general=act.plan.objetivo_general,
                origen_generacion=act.plan.origen_generacion,
                motivo_cambio=effective_motivo,
                margen_aplicado_dias=margin_res.margen_seguridad_dias,
                fecha_meta_planificacion=margin_res.fecha_meta_planificacion,
                version_origen_id=current_ver.id,
                stages_payload=stages_payload,
                journeys_payload=new_journeys_payload,
                tiempo_global_aplicado_min=total_global_min,
            )
            uow.tasks_repo.add_state_history(
                entidad_tipo="actividad",
                entidad_id=int(act.id or cmd.actividad_id),
                estado_anterior=act.estado.value,
                estado_nuevo=act.estado.value,
                origen=StateChangeOrigin.REPLANIFICACION,
                nota=(
                    f"Plan reorganizado a v{new_ver.numero_version} "
                    f"({len(completed_journeys)} completada(s) preservada(s), "
                    f"{sessions_created} sesión(es) reprogramada(s))."
                ),
            )
            reloaded_act = uow.tasks_repo.get_activity(cmd.actividad_id)
            assert reloaded_act is not None
            ev_life = evaluate_plan_lifecycle(
                reloaded_act,
                today=today,
                timezone_name=cmd.daily_load.timezone_name,
            )
            if (
                ev_life.recommended_activity_status is not None
                and ev_life.recommended_activity_status != TaskStatus.COMPLETED
            ):
                uow.tasks_repo.set_activity_status(
                    cmd.actividad_id,
                    ev_life.recommended_activity_status,
                    origin=StateChangeOrigin.AUTOMATICO,
                    nota=ev_life.recommended_activity_note,
                    confirmed_close=False,
                )
            if ev_life.journey_to_mark_in_progress_id is not None:
                uow.tasks_repo.update_journey_state(
                    ev_life.journey_to_mark_in_progress_id,
                    JourneyStatus.EN_DESARROLLO,
                    origin=StateChangeOrigin.AUTOMATICO,
                )
            uow.commit()
            reloaded_act = uow.tasks_repo.get_activity(cmd.actividad_id)
            assert reloaded_act is not None
            if reloaded_act.plan is not None:
                plan = reloaded_act.plan
                new_ver = next(
                    (v for v in plan.versiones if v.id == plan.version_vigente_id),
                    new_ver,
                )

        # Paso 12: Publicar PlanReorganizedEvent en EventBus interno
        self._event_bus.publish(
            DomainEvent(
                name=PLAN_REORGANIZED_EVENT,
                payload={
                    "actividad_id": reloaded_act.id,
                    "plan_id": plan.id,
                    "previous_version_id": current_ver.id,
                    "new_version_id": new_ver.id,
                    "numero_version": new_ver.numero_version,
                    "sessions_created": sessions_created,
                },
            )
        )
        self._event_bus.publish(
            DomainEvent(
                name=TASKS_UPDATED_EVENT,
                payload={"action": "plan_reorganized", "activity_id": reloaded_act.id},
            )
        )
        self._event_bus.publish(
            DomainEvent(
                name=CALENDAR_UPDATED_EVENT,
                payload={"action": "plan_reorganized", "activity_id": reloaded_act.id},
            )
        )

        return PlanOperationResult(
            actividad=reloaded_act,
            plan=plan,
            version=new_ver,
            margin_info=margin_res,
            sessions_created=sessions_created,
            warnings=best_balance.warnings,
            margin_was_relaxed=margin_was_relaxed,
            esfuerzo_estimado_min=new_ver.esfuerzo_estimado_min,
            esfuerzo_programado_min=new_ver.esfuerzo_programado_min,
            esfuerzo_ejecutado_min=new_ver.esfuerzo_ejecutado_min,
            esfuerzo_pendiente_min=new_ver.esfuerzo_pendiente_min,
            esfuerzo_sin_horario_min=new_ver.esfuerzo_sin_horario_min,
            ai_used=ai_used,
            ai_notes=ai_notes,
        )
