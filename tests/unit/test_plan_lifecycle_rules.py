"""Pruebas unitarias de ciclo de vida diario de planes de desarrollo y jornada activa."""

from __future__ import annotations

from datetime import date

from nexora.domain.entities.tasks import (
    Actividad,
    InstruccionPlan,
    JornadaPlan,
    PlanDesarrollo,
    VersionPlan,
)
from nexora.domain.enums.domain_enums import (
    JourneyStatus,
    TaskCategory,
    TaskPriority,
    TaskStatus,
)
from nexora.domain.services.plan_lifecycle_rules import evaluate_plan_lifecycle


def _make_activity_with_plan(
    *,
    estado: TaskStatus,
    jornadas: tuple[JornadaPlan, ...],
) -> Actividad:
    ver = VersionPlan(
        id=10,
        plan_id=1,
        numero_version=1,
        version_origen_id=None,
        motivo_cambio="Inicial",
        margen_aplicado_dias=2,
        fecha_meta_planificacion=date(2026, 12, 14),
        jornadas=jornadas,
    )
    plan = PlanDesarrollo(
        id=1,
        actividad_id=100,
        objetivo_general="Completar taller",
        version_vigente_id=10,
        versiones=(ver,),
    )
    return Actividad(
        id=100,
        usuario_id=1,
        asignatura_id=None,
        nombre="Taller SIGA",
        objetivos="Ejercicios",
        categoria=TaskCategory.TALLER,
        prioridad=TaskPriority.NORMAL,
        estado=estado,
        fecha_entrega=date(2026, 12, 16),
        plan=plan,
    )


def _sample_journeys(
    *,
    j1_state: JourneyStatus = JourneyStatus.PENDIENTE,
    j2_state: JourneyStatus = JourneyStatus.PENDIENTE,
    j3_state: JourneyStatus = JourneyStatus.PENDIENTE,
    j2_ins1_done: bool = False,
    j2_ins2_done: bool = False,
) -> tuple[JornadaPlan, ...]:
    return (
        JornadaPlan(
            id=1,
            version_plan_id=10,
            etapa_id=None,
            orden=1,
            titulo="Análisis",
            fecha_sugerida=date(2026, 12, 10),
            duracion_estimada_min=60,
            estado=j1_state,
            instrucciones=(
                InstruccionPlan(id=11, jornada_id=1, orden=1, contenido="Leer enunciado"),
            ),
        ),
        JornadaPlan(
            id=2,
            version_plan_id=10,
            etapa_id=None,
            orden=2,
            titulo="Desarrollo",
            fecha_sugerida=date(2026, 12, 11),
            duracion_estimada_min=90,
            estado=j2_state,
            instrucciones=(
                InstruccionPlan(
                    id=21, jornada_id=2, orden=1, contenido="Parte A", completada=j2_ins1_done
                ),
                InstruccionPlan(
                    id=22, jornada_id=2, orden=2, contenido="Parte B", completada=j2_ins2_done
                ),
            ),
        ),
        JornadaPlan(
            id=3,
            version_plan_id=10,
            etapa_id=None,
            orden=3,
            titulo="Revisión final",
            fecha_sugerida=date(2026, 12, 12),
            duracion_estimada_min=45,
            estado=j3_state,
            instrucciones=(
                InstruccionPlan(id=31, jornada_id=3, orden=1, contenido="Verificar entrega"),
            ),
        ),
    )


def test_before_start_date_stays_pending_on_journey_1() -> None:
    act = _make_activity_with_plan(estado=TaskStatus.PENDING, jornadas=_sample_journeys())
    ev = evaluate_plan_lifecycle(act, today=date(2026, 12, 9))
    assert ev.recommended_activity_status is None
    assert ev.journey_to_mark_in_progress_id is None
    assert ev.current_journey_orden == 1


def test_inside_date_range_auto_starts_activity_and_active_journey() -> None:
    act = _make_activity_with_plan(estado=TaskStatus.PENDING, jornadas=_sample_journeys())
    ev = evaluate_plan_lifecycle(act, today=date(2026, 12, 10))
    assert ev.recommended_activity_status == TaskStatus.IN_PROGRESS
    assert ev.journey_to_mark_in_progress_id == 1
    assert ev.current_journey_orden == 1


def test_advancing_partial_item_in_next_journey_moves_and_stays_there_next_day() -> None:
    # Dia 1 (10 dic): usuario adelanto 1 de 2 items de Jornada 2 (parcial)
    act = _make_activity_with_plan(
        estado=TaskStatus.IN_PROGRESS,
        jornadas=_sample_journeys(
            j1_state=JourneyStatus.COMPLETADA,
            j2_state=JourneyStatus.EN_DESARROLLO,
            j2_ins1_done=True,
            j2_ins2_done=False,
        ),
    )
    ev_day1 = evaluate_plan_lifecycle(act, today=date(2026, 12, 10))
    assert ev_day1.current_journey_orden == 2

    # Dia 2 (11 dic): como Jornada 2 sigue incompleta, permanece en Jornada 2
    ev_day2 = evaluate_plan_lifecycle(act, today=date(2026, 12, 11))
    assert ev_day2.current_journey_orden == 2

    # Al completar Jornada 2, pasa automaticamente a Jornada 3
    act_j2_done = _make_activity_with_plan(
        estado=TaskStatus.IN_PROGRESS,
        jornadas=_sample_journeys(
            j1_state=JourneyStatus.COMPLETADA,
            j2_state=JourneyStatus.COMPLETADA,
            j2_ins1_done=True,
            j2_ins2_done=True,
        ),
    )
    ev_after = evaluate_plan_lifecycle(act_j2_done, today=date(2026, 12, 11))
    assert ev_after.current_journey_orden == 3


def test_past_plan_end_date_marks_expired_without_auto_closing_incomplete_or_complete() -> None:
    # A3-09: Al superar fecha final del plan, NUNCA cierra automaticamente a COMPLETED (RF-14 exige confirmacion)
    act_incomplete = _make_activity_with_plan(
        estado=TaskStatus.IN_PROGRESS,
        jornadas=_sample_journeys(j1_state=JourneyStatus.EN_DESARROLLO),
    )
    ev_inc = evaluate_plan_lifecycle(act_incomplete, today=date(2026, 12, 13))
    assert ev_inc.plan_range_expired is True
    assert ev_inc.recommended_activity_status is None
    assert ev_inc.all_journeys_completed is False

    # Incluso con todas las jornadas completadas y rango vencido, el cierre a FINALIZADO sigue requiriendo confirmacion
    act_all_done = _make_activity_with_plan(
        estado=TaskStatus.IN_PROGRESS,
        jornadas=_sample_journeys(
            j1_state=JourneyStatus.COMPLETADA,
            j2_state=JourneyStatus.COMPLETADA,
            j3_state=JourneyStatus.COMPLETADA,
            j2_ins1_done=True,
            j2_ins2_done=True,
        ),
    )
    ev_done = evaluate_plan_lifecycle(act_all_done, today=date(2026, 12, 13))
    assert ev_done.plan_range_expired is True
    assert ev_done.all_journeys_completed is True
    assert ev_done.recommended_activity_status is None
