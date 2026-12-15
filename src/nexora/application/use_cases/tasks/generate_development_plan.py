"""Caso de uso: generacion determinista de Plan de Desarrollo y distribucion en Calendario."""

from __future__ import annotations

import re
from collections.abc import Callable
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from nexora.application.dto.tasks_dto import GeneratePlanCommand, PlanOperationResult
from nexora.application.ports.ai_provider_port import AIServicePort, DocumentCondenserPort
from nexora.application.ports.unit_of_work import UnitOfWorkPort
from nexora.application.services.event_bus import DomainEvent, EventBus
from nexora.application.use_cases.calendar.manage_calendar_events import CALENDAR_UPDATED_EVENT
from nexora.application.use_cases.calendar.query_calendar_availability import (
    build_availability_engine,
)
from nexora.application.use_cases.tasks.manage_activities import TASKS_UPDATED_EVENT
from nexora.domain.entities.calendar import DailyLoadWarning, EventoCalendario, SlotProposal
from nexora.domain.entities.schedule import CandidateGroup, GroupOverride
from nexora.domain.entities.tasks import (
    AdjuntoActividad,
    PlanDraft,
    PlanDraftJourney,
    PlanDraftStage,
)
from nexora.domain.enums.domain_enums import (
    AIMode,
    CalendarEventType,
    JourneyStatus,
    PlanGenerationOrigin,
    ScheduleStatus,
    StateChangeOrigin,
    TaskStatus,
    WorkSessionStatus,
)
from nexora.domain.exceptions.errors import PersistenceError
from nexora.domain.services.load_balancer import LoadBalancer
from nexora.domain.services.margin_calculator import MarginCalculator
from nexora.domain.services.plan_lifecycle_rules import evaluate_plan_lifecycle
from nexora.domain.services.rrule_expander import (
    expand_calendar_events,
    project_active_schedule_classes,
)
from nexora.domain.services.siga_templates import DeterministicPlanTemplateService

PLAN_SESSIONS_CREATED_EVENT = "tasks.plan_sessions_created"

_JOURNEY_PREFIX_RE = re.compile(r"^Jornada\s+\d+\s*[·\-:]\s*", re.IGNORECASE)


def _strip_journey_prefix(title: str) -> str:
    cleaned = _JOURNEY_PREFIX_RE.sub("", title.strip()).strip()
    return cleaned or title.strip()


def _partition_indices(total_items: int, buckets: int) -> list[tuple[int, int]]:
    """Divide `total_items` en `buckets` rangos contiguos equilibrados."""
    if buckets <= 0 or total_items <= 0:
        return []
    b = min(total_items, buckets)
    base, extra = divmod(total_items, b)
    ranges: list[tuple[int, int]] = []
    start = 0
    for i in range(b):
        size = base + (1 if i < extra else 0)
        ranges.append((start, start + size))
        start += size
    return ranges


def _compact_stages_and_journeys(
    stages: list[dict[str, Any]],
    journeys: list[dict[str, Any]],
    target_count: int,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Compacta jornadas preservando la asociacion explicita con etapas (A3-05).

    - Si `target_count >= len(journeys)`: conserva etapas y jornadas intactas.
    - Si `target_count >= numero de etapas distintas con jornadas`: compacta SOLO dentro
      de cada etapa, sin mezclar jamas jornadas de etapas diferentes.
    - Si `target_count < numero de etapas distintas con jornadas`: consolida explicitamente
      tanto las etapas agrupadas como sus jornadas en etapas combinadas trazables, evitando
      etapas huerfanas o perdidas de relacion.
    """
    if not journeys:
        return list(stages), []

    t_count = max(1, int(target_count))
    stage_by_ord: dict[int, dict[str, Any]] = {int(s["orden"]): dict(s) for s in stages}

    def _merge_journey_chunk(
        chunk: list[dict[str, Any]], new_ord: int, new_stage_ord: int | None
    ) -> dict[str, Any]:
        clean_titles = [_strip_journey_prefix(str(j["titulo"])) for j in chunk]
        merged_title = " + ".join(dict.fromkeys(t for t in clean_titles if t))
        merged_ins: list[Any] = []
        for j in chunk:
            merged_ins.extend(j.get("instrucciones", ()))
        merged_res = " ".join(
            dict.fromkeys(
                str(j.get("resultado_esperado", "")).strip()
                for j in chunk
                if str(j.get("resultado_esperado", "")).strip()
            )
        )
        merged_notes = "\n".join(
            dict.fromkeys(
                str(j.get("notas", "")).strip()
                for j in chunk
                if str(j.get("notas", "")).strip()
            )
        )
        merged_logs: list[Any] = []
        for j in chunk:
            merged_logs.extend(j.get("registros_tiempo", ()))
        return {
            "etapa_orden": new_stage_ord,
            "orden": new_ord,
            "titulo": merged_title or f"Desarrollo {new_ord}",
            "duracion_estimada_min": sum(int(j["duracion_estimada_min"]) for j in chunk),
            "tiempo_real_min": sum(int(j.get("tiempo_real_min", 0)) for j in chunk),
            "resultado_esperado": merged_res,
            "notas": merged_notes,
            "instrucciones": merged_ins,
            "registros_tiempo": merged_logs,
        }

    if len(journeys) <= t_count:
        out_j = []
        for idx, j in enumerate(journeys, start=1):
            copied = dict(j)
            copied["orden"] = idx
            copied["titulo"] = _strip_journey_prefix(str(j["titulo"]))
            out_j.append(copied)
        return list(stages), out_j

    # Agrupar jornadas contiguas por su etapa original
    stage_groups: list[tuple[int | None, list[dict[str, Any]]]] = []
    for j in journeys:
        st_ord = j.get("etapa_orden")
        if stage_groups and stage_groups[-1][0] == st_ord:
            stage_groups[-1][1].append(j)
        else:
            stage_groups.append((st_ord, [j]))

    if t_count >= len(stage_groups):
        # Hay al menos 1 cupo por cada etapa: compactar SOLO dentro de la misma etapa
        quotas = [1 for _ in stage_groups]
        remaining_slots = t_count - len(stage_groups)
        while remaining_slots > 0:
            # Dar cupo extra al grupo con mayor relacion jornadas/cupo que aun pueda dividirse
            best_i = -1
            best_ratio = 0.0
            for i, (_, grp) in enumerate(stage_groups):
                if quotas[i] < len(grp):
                    ratio = len(grp) / quotas[i]
                    if ratio > best_ratio:
                        best_ratio = ratio
                        best_i = i
            if best_i < 0:
                break
            quotas[best_i] += 1
            remaining_slots -= 1

        out_journeys: list[dict[str, Any]] = []
        j_ord = 1
        for (st_ord, grp), q in zip(stage_groups, quotas, strict=True):
            for r_start, r_end in _partition_indices(len(grp), q):
                out_journeys.append(_merge_journey_chunk(grp[r_start:r_end], j_ord, st_ord))
                j_ord += 1
        return list(stages), out_journeys

    # t_count < len(stage_groups): consolidar explicitamente etapas + jornadas juntas
    bucket_ranges = _partition_indices(len(stage_groups), t_count)
    new_stages: list[dict[str, Any]] = []
    new_journeys: list[dict[str, Any]] = []
    for new_ord, (b_start, b_end) in enumerate(bucket_ranges, start=1):
        sub_groups = stage_groups[b_start:b_end]
        flat_j = [j for _, grp in sub_groups for j in grp]
        st_ords = [st_o for st_o, _ in sub_groups if st_o is not None]
        st_objs = [stage_by_ord[o] for o in st_ords if o in stage_by_ord]
        if st_objs:
            st_title = " + ".join(dict.fromkeys(str(s["titulo"]).strip() for s in st_objs if s.get("titulo")))
            st_desc = " ".join(
                dict.fromkeys(str(s.get("descripcion", "")).strip() for s in st_objs if str(s.get("descripcion", "")).strip())
            )
            st_res = " ".join(
                dict.fromkeys(
                    str(s.get("resultado_esperado", "")).strip()
                    for s in st_objs
                    if str(s.get("resultado_esperado", "")).strip()
                )
            )
            new_stages.append(
                {
                    "orden": new_ord,
                    "titulo": st_title or f"Etapa consolidada {new_ord}",
                    "descripcion": st_desc,
                    "resultado_esperado": st_res,
                    "source_stage_orders": list(dict.fromkeys(int(o) for o in st_ords)),
                }
            )
            new_stage_ord: int | None = new_ord
        else:
            new_stage_ord = None
        new_journeys.append(_merge_journey_chunk(flat_j, new_ord, new_stage_ord))

    return new_stages, new_journeys


class GenerateDevelopmentPlanUseCase:
    """Genera un PlanDesarrollo SIGA (determinista u opt-in IA) y agenda sus SesionTrabajo."""

    def __init__(
        self,
        uow_factory: Callable[[], UnitOfWorkPort],
        event_bus: EventBus,
        *,
        ai_service: AIServicePort | None = None,
        document_condenser: DocumentCondenserPort | None = None,
        attachment_resolver: Callable[[AdjuntoActividad], Path | None] | None = None,
    ) -> None:
        self._uow_factory = uow_factory
        self._event_bus = event_bus
        self._templates = DeterministicPlanTemplateService()
        self._ai_service = ai_service
        self._document_condenser = document_condenser
        self._attachment_resolver = attachment_resolver

    def _build_condensed_attachments_context(
        self,
        attachments: tuple[AdjuntoActividad, ...],
        *,
        override_text: str,
        max_chars: int,
    ) -> str:
        if override_text.strip():
            return override_text.strip()[:max_chars]
        if not attachments or self._document_condenser is None or self._attachment_resolver is None:
            return ""
        chunks: list[str] = []
        usable_atts = attachments[:2]
        per_att_budget = max(500, max_chars // max(1, len(usable_atts)))
        for att in usable_atts:
            resolved = self._attachment_resolver(att)
            if resolved is None or not resolved.exists():
                continue
            condensed = self._document_condenser.condense_document_for_ai(
                resolved,
                max_chars=per_att_budget,
            )
            if condensed:
                chunks.append(condensed)
        return "\n\n".join(chunks)[:max_chars]

    def execute(self, cmd: GeneratePlanCommand) -> PlanOperationResult:
        tz = ZoneInfo(cmd.daily_load.timezone_name)
        now_local = datetime.now(tz)
        today = cmd.reference_today or now_local.date()
        min_start_dt: datetime | None = now_local if cmd.reference_today is None else None

        # Si el usuario marco opt-in IA, consultamos IA ANTES de abrir la transaccion de escritura SQLite
        ai_draft: PlanDraft | None = None
        ai_used = False
        ai_notes = ""
        if cmd.use_ai and self._ai_service is not None:
            with self._uow_factory() as read_uow:
                act_preview = read_uow.tasks_repo.get_activity(cmd.actividad_id)
                if act_preview is None:
                    raise PersistenceError(f"Actividad #{cmd.actividad_id} no encontrada.")
            global_preview = int(act_preview.tiempo_global_sin_jornada_min)
            target_preview = max(15, int(act_preview.tiempo_estimado_min) - global_preview)
            doc_budget = 2200 if self._ai_service.mode == AIMode.LOCAL_SIDECAR else 4500
            condensed_doc = self._build_condensed_attachments_context(
                act_preview.adjuntos,
                override_text=cmd.attachment_context_text,
                max_chars=doc_budget,
            )
            proposal, ai_warn = self._ai_service.propose_development_plan(
                nombre=act_preview.nombre,
                categoria=act_preview.categoria,
                descripcion=act_preview.notas,
                objetivos=act_preview.objetivos,
                tiempo_estimado_min=target_preview,
                texto_adjunto=condensed_doc,
            )
            if proposal is not None:
                st_list: list[PlanDraftStage] = []
                j_list: list[PlanDraftJourney] = []
                j_ord = 1
                for st_ord, st in enumerate(proposal.etapas, start=1):
                    st_list.append(
                        PlanDraftStage(
                            orden=st_ord,
                            titulo=st.titulo,
                            descripcion=st.descripcion,
                            resultado_esperado=st.resultado_esperado,
                        )
                    )
                    for j_prop in st.jornadas:
                        j_list.append(
                            PlanDraftJourney(
                                etapa_orden=st_ord,
                                orden=j_ord,
                                titulo=j_prop.titulo,
                                duracion_estimada_min=max(30, int(j_prop.duracion_estimada_min)),
                                resultado_esperado=j_prop.resultado_esperado,
                                instrucciones=j_prop.instrucciones or ("Completar jornada planificada.",),
                            )
                        )
                        j_ord += 1
                if st_list and j_list:
                    ai_draft = PlanDraft(
                        objetivo_general=proposal.objetivo_general,
                        etapas=tuple(st_list),
                        jornadas=tuple(j_list),
                        origen=PlanGenerationOrigin.IA,
                    )
                    ai_used = True
                    ai_notes = (
                        f"Plan estructurado con IA ({proposal.complejidad}, "
                        f"{proposal.minutos_estimados} min, {proposal.tokens_usados} tokens). "
                        "Horarios asignados deterministicamente por LoadBalancer."
                    )
            elif ai_warn:
                ai_notes = ai_warn

        with self._uow_factory() as uow:
            act = uow.tasks_repo.get_activity(cmd.actividad_id)
            if act is None:
                raise PersistenceError(f"Actividad #{cmd.actividad_id} no encontrada.")

            margin_calc = MarginCalculator(cmd.margin_table)
            margin_res = margin_calc.calculate(
                fecha_entrega=act.fecha_entrega,
                today=today,
                override_margin_days=cmd.override_margin_days,
            )

            global_executed_min = int(act.tiempo_global_sin_jornada_min)
            effective_target_min = max(15, int(act.tiempo_estimado_min) - global_executed_min)
            if ai_draft is not None:
                draft = ai_draft
            else:
                draft = self._templates.build_draft(
                    nombre_actividad=act.nombre,
                    objetivos=act.objetivos,
                    categoria=act.categoria,
                    tiempo_estimado_min=effective_target_min,
                    max_session_minutes=cmd.daily_load.max_session_minutes,
                    preferred_session_minutes=act.duracion_sesion_preferida_min,
                )

            # Cargar horario activo + eventos + capacidades para consultar AvailabilityEngine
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

            persisted_events = uow.calendar_repo.list_events()
            capacities = uow.calendar_repo.list_daily_capacities()
            uid = uow.calendar_repo.get_default_user_id()

            total_needed = sum(j.duracion_estimada_min for j in draft.jornadas)
            avail_engine = build_availability_engine(cmd.daily_load)
            balancer = LoadBalancer(avail_engine, timezone_name=cmd.daily_load.timezone_name)

            # Intentar ubicar dentro de [today .. fecha_meta_planificacion];
            # si no alcanza, relajar progresivamente SOLO margen_seguridad_dias (nunca fecha_entrega).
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
                pref_chunk = (
                    draft.jornadas[0].duracion_estimada_min if len(draft.jornadas) == 1 else None
                )
                max_end_dt = (
                    datetime.combine(act.fecha_entrega, act.hora_entrega, tzinfo=tz)
                    if act.hora_entrega is not None
                    else None
                )
                bal = balancer.propose_work_sessions(
                    total_minutes_needed=total_needed,
                    start_day=today,
                    end_day=horizon_end,
                    existing_occurrences=[*class_occs, *ev_occs],
                    capacity_overrides=capacities,
                    preferred_session_minutes=pref_chunk,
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
            proposals: list[SlotProposal] = list(best_balance.proposals)

            # Construir payload de etapas y jornadas creando EventoCalendario por cada sesion
            stages_payload = [
                {
                    "orden": st.orden,
                    "titulo": st.titulo,
                    "descripcion": st.descripcion,
                    "resultado_esperado": st.resultado_esperado,
                }
                for st in draft.etapas
            ]

            # Compactar etapas y jornadas al numero real de sesiones agendables (A3-05)
            # preservando 100% del esfuerzo total solicitado incluyendo lo no programado (A3-01)
            raw_journeys = [
                {
                    "etapa_orden": j.etapa_orden,
                    "orden": j.orden,
                    "titulo": j.titulo,
                    "duracion_estimada_min": int(j.duracion_estimada_min),
                    "tiempo_real_min": 0,
                    "resultado_esperado": j.resultado_esperado,
                    "notas": "",
                    "instrucciones": list(j.instrucciones),
                }
                for j in draft.jornadas
            ]
            target_count = len(proposals) if proposals else 1
            stages_payload, effective_journeys = _compact_stages_and_journeys(
                stages_payload,
                raw_journeys,
                target_count,
            )

            scheduled_total = sum(p.duracion_min for p in proposals)
            unscheduled_total = max(0, total_needed - scheduled_total)

            journeys_payload: list[dict[str, Any]] = []
            sessions_created = 0
            for idx, j_item in enumerate(effective_journeys):
                assigned_sessions: list[dict[str, Any]] = []
                suggested_date: date | None = None
                est_dur = int(j_item["duracion_estimada_min"])
                notes_txt = str(j_item.get("notas", "")).strip()

                is_last = idx == len(effective_journeys) - 1
                if is_last:
                    matched_props = proposals[idx:] if idx < len(proposals) else []
                else:
                    matched_props = [proposals[idx]] if idx < len(proposals) else []

                if matched_props:
                    suggested_date = matched_props[0].fecha
                    programmed_here = sum(p.duracion_min for p in matched_props)
                    est_dur = programmed_here
                    if is_last and unscheduled_total > 0:
                        est_dur += unscheduled_total
                        extra_note = (
                            f"Esfuerzo pendiente sin horario asignado: {unscheduled_total} min "
                            "(disponibilidad insuficiente; usa «Reorganizar plan» para programarlo)."
                        )
                        notes_txt = f"{notes_txt}\n{extra_note}".strip() if notes_txt else extra_note
                    for prop in matched_props:
                        cal_ev = uow.calendar_repo.create_event(
                            EventoCalendario(
                                id=None,
                                usuario_id=uid,
                                tipo_evento=CalendarEventType.SESION_TRABAJO,
                                titulo=f"{act.nombre} · {j_item['titulo']}",
                                descripcion=str(j_item["resultado_esperado"]),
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
                elif unscheduled_total > 0:
                    est_dur = total_needed
                    extra_note = (
                        f"Sin disponibilidad en calendario: {unscheduled_total} min pendientes de horario."
                    )
                    notes_txt = f"{notes_txt}\n{extra_note}".strip() if notes_txt else extra_note

                journeys_payload.append(
                    {
                        "etapa_orden": j_item["etapa_orden"],
                        "orden": int(j_item["orden"]),
                        "titulo": str(j_item["titulo"]),
                        "fecha_sugerida": suggested_date,
                        "duracion_estimada_min": max(15, est_dur),
                        "resultado_esperado": str(j_item["resultado_esperado"]),
                        "estado": JourneyStatus.PENDIENTE.value,
                        "notas": notes_txt,
                        "tiempo_real_min": 0,
                        "instrucciones": list(j_item["instrucciones"]),
                        "sesiones": assigned_sessions,
                    }
                )

            effective_motivo = (
                "Plan inicial estructurado con IA (horarios deterministas)"
                if ai_used and cmd.motivo_cambio == "Plan inicial determinista (SIGA)"
                else cmd.motivo_cambio
            )
            plan, version = uow.tasks_repo.create_or_add_plan_version(
                actividad_id=act.id or cmd.actividad_id,
                objetivo_general=draft.objetivo_general,
                origen_generacion=draft.origen,
                motivo_cambio=effective_motivo,
                margen_aplicado_dias=margin_res.margen_seguridad_dias,
                fecha_meta_planificacion=margin_res.fecha_meta_planificacion,
                version_origen_id=(act.plan.version_vigente_id if act.plan else None),
                stages_payload=stages_payload,
                journeys_payload=journeys_payload,
                tiempo_global_aplicado_min=global_executed_min,
            )
            # Sincronizar estado inicial de la actividad y jornada activa segun rango de fechas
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
                version = next(
                    (v for v in plan.versiones if v.id == plan.version_vigente_id),
                    version,
                )

        warnings: tuple[DailyLoadWarning, ...] = best_balance.warnings
        self._event_bus.publish(
            DomainEvent(
                name=PLAN_SESSIONS_CREATED_EVENT,
                payload={
                    "actividad_id": reloaded_act.id,
                    "plan_id": plan.id,
                    "version_id": version.id,
                    "numero_version": version.numero_version,
                    "sessions_created": sessions_created,
                },
            )
        )
        self._event_bus.publish(
            DomainEvent(
                name=TASKS_UPDATED_EVENT,
                payload={"action": "plan_generated", "activity_id": reloaded_act.id},
            )
        )
        self._event_bus.publish(
            DomainEvent(
                name=CALENDAR_UPDATED_EVENT,
                payload={"action": "plan_sessions_created", "activity_id": reloaded_act.id},
            )
        )

        return PlanOperationResult(
            actividad=reloaded_act,
            plan=plan,
            version=version,
            margin_info=margin_res,
            sessions_created=sessions_created,
            warnings=warnings,
            margin_was_relaxed=margin_was_relaxed,
            esfuerzo_estimado_min=version.esfuerzo_estimado_min,
            esfuerzo_programado_min=version.esfuerzo_programado_min,
            esfuerzo_ejecutado_min=version.esfuerzo_ejecutado_min,
            esfuerzo_pendiente_min=version.esfuerzo_pendiente_min,
            esfuerzo_sin_horario_min=version.esfuerzo_sin_horario_min,
            ai_used=ai_used,
            ai_notes=ai_notes,
        )
