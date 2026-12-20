"""Caso de uso: exportacion centralizada de eventos de NEXORA a archivo `.ics` RFC 5545."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime, time, timedelta
from zoneinfo import ZoneInfo

from nexora.application.dto.sync_dto import ExportIcsCommand, ExportIcsResult
from nexora.application.ports.ics_port import IcsExporterPort, IcsExportItem
from nexora.application.ports.unit_of_work import UnitOfWorkPort
from nexora.application.use_cases.sync.manage_ics_subscriptions import (
    resolve_reminder_minutes,
)
from nexora.domain.enums.domain_enums import CalendarEventType, ScheduleStatus, TaskStatus
from nexora.domain.services.rrule_expander import (
    expand_calendar_events,
    project_active_schedule_classes,
)


class ExportIcsCalendarUseCase:
    """Exporta clases, sesiones de trabajo, eventos personales y entregas a `.ics` (100% offline)."""

    def __init__(
        self,
        *,
        uow_factory: Callable[[], UnitOfWorkPort],
        ics_exporter: IcsExporterPort,
    ) -> None:
        self._uow_factory = uow_factory
        self._exporter = ics_exporter

    def execute(self, cmd: ExportIcsCommand) -> ExportIcsResult:
        tz = ZoneInfo(cmd.timezone_name)
        now_utc = cmd.reference_now_utc or datetime.now(UTC)
        today = now_utc.astimezone(tz).date()
        window_start = today - timedelta(days=max(0, int(cmd.lookback_days)))
        window_end = today + timedelta(days=max(1, int(cmd.lookahead_days)))

        items: list[IcsExportItem] = []
        classes_count = 0
        work_count = 0
        personal_count = 0
        deadlines_count = 0

        with self._uow_factory() as uow:
            prefs = uow.sync_repo.list_notification_prefs()
            prefs_map = {(p.entidad_tipo.lower(), int(p.entidad_id)): p for p in prefs}
            persisted = uow.calendar_repo.list_events(include_superseded_plan_events=False)
            in_window_event_ids = {
                int(occ.source_event_id)
                for occ in expand_calendar_events(
                    persisted,
                    window_start,
                    window_end,
                    timezone_name=cmd.timezone_name,
                )
                if occ.source_event_id is not None
            }

            if cmd.include_classes:
                schedules = uow.schedule_repo.list_schedules()
                active = next(
                    (s for s in schedules if s.tipo_estado == ScheduleStatus.MATRICULADO),
                    next(
                        (s for s in schedules if s.tipo_estado == ScheduleStatus.PLANIFICADO),
                        schedules[0] if schedules else None,
                    ),
                )
                if active is not None and active.version_activa_id is not None:
                    ver = uow.schedule_repo.get_version_detailed(active.version_activa_id)
                    if ver is not None:
                        occs = project_active_schedule_classes(
                            list(ver.grupos),
                            dict(ver.overrides),
                            persisted,
                            window_start,
                            window_end,
                            timezone_name=cmd.timezone_name,
                        )
                        for occ in occs:
                            ses_id = int(occ.referencia_entidad_id or 0)
                            rem = resolve_reminder_minutes(
                                prefs_map,
                                entidad_tipo="clase",
                                entidad_id=ses_id,
                                default_minutes=cmd.default_reminder_minutes,
                            )
                            items.append(
                                IcsExportItem(
                                    uid=f"nexora-clase-{ses_id}-{occ.instance_date.isoformat()}@nexora.local",
                                    summary=occ.titulo,
                                    start_utc=occ.inicio_utc,
                                    end_utc=occ.fin_utc,
                                    all_day=False,
                                    description=occ.descripcion,
                                    location=occ.ubicacion_texto,
                                    blocks_availability=True,
                                    reminder_minutes=rem,
                                )
                            )
                            classes_count += 1

            for ev in persisted:
                if ev.id is None or int(ev.id) not in in_window_event_ids:
                    continue
                if ev.tipo_evento == CalendarEventType.SESION_TRABAJO and cmd.include_work_sessions:
                    rem = resolve_reminder_minutes(
                        prefs_map,
                        entidad_tipo="sesion_trabajo",
                        entidad_id=int(ev.id),
                        default_minutes=cmd.default_reminder_minutes,
                    )
                    items.append(
                        IcsExportItem(
                            uid=f"nexora-sesion-{ev.id}@nexora.local",
                            summary=ev.titulo,
                            start_utc=ev.inicio_utc,
                            end_utc=ev.fin_utc,
                            all_day=ev.todo_el_dia,
                            description=ev.descripcion,
                            location=ev.ubicacion_texto,
                            rrule=ev.recurrencia_rrule,
                            exdates=ev.exdates,
                            blocks_availability=ev.bloquea_disponibilidad,
                            reminder_minutes=rem,
                        )
                    )
                    work_count += 1
                elif ev.tipo_evento == CalendarEventType.PERSONAL and cmd.include_personal:
                    rem = resolve_reminder_minutes(
                        prefs_map,
                        entidad_tipo="evento",
                        entidad_id=int(ev.id),
                        default_minutes=cmd.default_reminder_minutes,
                    )
                    items.append(
                        IcsExportItem(
                            uid=f"nexora-personal-{ev.id}@nexora.local",
                            summary=ev.titulo,
                            start_utc=ev.inicio_utc,
                            end_utc=ev.fin_utc,
                            all_day=ev.todo_el_dia,
                            description=ev.descripcion,
                            location=ev.ubicacion_texto,
                            rrule=ev.recurrencia_rrule,
                            exdates=ev.exdates,
                            blocks_availability=ev.bloquea_disponibilidad,
                            reminder_minutes=rem,
                        )
                    )
                    personal_count += 1
                elif (
                    ev.tipo_evento == CalendarEventType.CLASE
                    and cmd.include_classes
                    and ev.descripcion.strip() != "__class_cancel__"
                    and ev.bloquea_disponibilidad
                ):
                    rem = resolve_reminder_minutes(
                        prefs_map,
                        entidad_tipo="clase",
                        entidad_id=int(ev.referencia_entidad_id or ev.id),
                        default_minutes=cmd.default_reminder_minutes,
                    )
                    items.append(
                        IcsExportItem(
                            uid=f"nexora-clase-ex-{ev.id}@nexora.local",
                            summary=ev.titulo,
                            start_utc=ev.inicio_utc,
                            end_utc=ev.fin_utc,
                            all_day=ev.todo_el_dia,
                            description=ev.descripcion,
                            location=ev.ubicacion_texto,
                            blocks_availability=True,
                            reminder_minutes=rem,
                        )
                    )
                    classes_count += 1

            if cmd.include_deadlines:
                for act in uow.tasks_repo.list_activities():
                    if act.id is None or act.estado == TaskStatus.COMPLETED:
                        continue
                    if not (window_start <= act.fecha_entrega <= window_end):
                        continue
                    rem = resolve_reminder_minutes(
                        prefs_map,
                        entidad_tipo="actividad",
                        entidad_id=int(act.id),
                        default_minutes=cmd.default_reminder_minutes,
                    )
                    if act.hora_entrega is not None:
                        s_loc = datetime.combine(act.fecha_entrega, act.hora_entrega, tzinfo=tz)
                        e_loc = s_loc + timedelta(minutes=30)
                        s_utc, e_utc, all_day = s_loc.astimezone(UTC), e_loc.astimezone(UTC), False
                    else:
                        s_loc = datetime.combine(act.fecha_entrega, time(0, 0), tzinfo=tz)
                        e_loc = datetime.combine(
                            act.fecha_entrega + timedelta(days=1), time(0, 0), tzinfo=tz
                        )
                        s_utc, e_utc, all_day = s_loc.astimezone(UTC), e_loc.astimezone(UTC), True
                    items.append(
                        IcsExportItem(
                            uid=f"nexora-entrega-{act.id}@nexora.local",
                            summary=f"Entrega: {act.nombre}",
                            start_utc=s_utc,
                            end_utc=e_utc,
                            all_day=all_day,
                            description=f"Categoría: {act.categoria.value}\n{act.objetivos}".strip(),
                            blocks_availability=False,
                            reminder_minutes=rem,
                        )
                    )
                    deadlines_count += 1

        out_path = self._exporter.export_events_to_ics(
            items,
            cmd.destination,
            timezone_name=cmd.timezone_name,
            calendar_name=cmd.calendar_name,
        )
        return ExportIcsResult(
            file_path=out_path,
            exported_count=len(items),
            classes_count=classes_count,
            work_sessions_count=work_count,
            personal_count=personal_count,
            deadlines_count=deadlines_count,
        )
