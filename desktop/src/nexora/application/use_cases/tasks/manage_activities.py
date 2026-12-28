"""Caso de uso: CRUD de actividades SIGA, subtareas, adjuntos, tiempo y maquina de estados."""

from __future__ import annotations

import contextlib
from collections.abc import Callable
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from nexora.application.dto.tasks_dto import (
    AddAttachmentCommand,
    ChangeActivityStatusCommand,
    CreateActivityCommand,
    UpdateActivityCommand,
    UpdateJourneyProgressCommand,
)
from nexora.application.ports.attachment_store_port import AttachmentStorePort
from nexora.application.ports.document_extractor_port import ActivityDocumentExtractorPort
from nexora.application.ports.unit_of_work import UnitOfWorkPort
from nexora.application.services.event_bus import DomainEvent, EventBus
from nexora.application.use_cases.calendar.manage_calendar_events import CALENDAR_UPDATED_EVENT
from nexora.domain.entities.calendar import EventoCalendario
from nexora.domain.entities.tasks import (
    Actividad,
    AdjuntoActividad,
    ExtractedActivityDraft,
    SubtareaActividad,
)
from nexora.domain.enums.domain_enums import (
    CalendarEventType,
    JourneyStatus,
    StateChangeOrigin,
    TaskStatus,
)
from nexora.domain.exceptions.errors import PersistenceError
from nexora.domain.services.plan_lifecycle_rules import evaluate_plan_lifecycle

TASKS_UPDATED_EVENT = "tasks.updated"


def _build_deadline_event(
    *,
    usuario_id: int,
    actividad_id: int,
    nombre: str,
    fecha_entrega: datetime,
    fin_entrega: datetime,
) -> EventoCalendario:
    return EventoCalendario(
        id=None,
        usuario_id=usuario_id,
        tipo_evento=CalendarEventType.ENTREGA,
        titulo=f"Entrega: {nombre.strip()}",
        descripcion="Fecha límite real de actividad (Tasks)",
        ubicacion_texto="",
        inicio_utc=fecha_entrega.astimezone(UTC),
        fin_utc=fin_entrega.astimezone(UTC),
        todo_el_dia=False,
        bloquea_disponibilidad=False,
        referencia_entidad_id=actividad_id,
        color_hex="#DC2626",
    )


class ManageActivitiesUseCase:
    """Gestiona ciclo de vida completo de Actividades SIGA, adjuntos y maquina de estados."""

    def __init__(
        self,
        uow_factory: Callable[[], UnitOfWorkPort],
        event_bus: EventBus,
        attachment_store: AttachmentStorePort,
        doc_extractor: ActivityDocumentExtractorPort,
    ) -> None:
        self._uow_factory = uow_factory
        self._event_bus = event_bus
        self._attachment_store = attachment_store
        self._doc_extractor = doc_extractor

    def extract_from_file(self, file_path: Path) -> ExtractedActivityDraft:
        """Extrae datos sugeridos offline desde PDF/DOCX/TXT/MD sin inventar campos ausentes."""
        return self._doc_extractor.extract_from_file(file_path)

    def list_activities(self) -> list[Actividad]:
        with self._uow_factory() as uow:
            return uow.tasks_repo.list_activities()

    def get_activity(self, activity_id: int) -> Actividad | None:
        with self._uow_factory() as uow:
            return uow.tasks_repo.get_activity(int(activity_id))

    def get_plan_version(self, version_id: int) -> Any:
        with self._uow_factory() as uow:
            return uow.tasks_repo.get_plan_version(int(version_id))

    def list_subjects(self) -> list[dict[str, Any]]:
        with self._uow_factory() as uow:
            return list(uow.tasks_repo.list_subjects_catalog())

    def create_activity(self, cmd: CreateActivityCommand) -> Actividad:
        tz = ZoneInfo(cmd.timezone_name)
        with self._uow_factory() as uow:
            uid = uow.tasks_repo.get_default_user_id()
            created = uow.tasks_repo.create_activity(
                Actividad(
                    id=None,
                    usuario_id=uid,
                    asignatura_id=cmd.asignatura_id,
                    nombre=cmd.nombre,
                    objetivos=cmd.objetivos,
                    categoria=cmd.categoria,
                    prioridad=cmd.prioridad,
                    estado=TaskStatus.PENDING,
                    fecha_entrega=cmd.fecha_entrega,
                    hora_entrega=cmd.hora_entrega,
                    tiempo_estimado_min=cmd.tiempo_estimado_min,
                    notas=cmd.notas,
                    duracion_sesion_preferida_min=cmd.duracion_sesion_preferida_min,
                )
            )
            assert created.id is not None

            for st_title in cmd.subtareas_iniciales:
                if st_title.strip():
                    uow.tasks_repo.add_subtask(created.id, st_title.strip())

            if cmd.adjunto_inicial_path is not None:
                stored = self._attachment_store.store_attachment(
                    actividad_id=created.id,
                    source_path=cmd.adjunto_inicial_path,
                    modo=cmd.adjunto_inicial_modo,
                )
                uow.tasks_repo.add_attachment(
                    AdjuntoActividad(
                        id=None,
                        actividad_id=created.id,
                        modo_almacenamiento=stored.modo_almacenamiento,
                        ruta_relativa=stored.ruta_relativa,
                        nombre_original=stored.nombre_original,
                        tamano_bytes=stored.tamano_bytes,
                        sha256=stored.sha256,
                    )
                )

            # Registrar hito de entrega en Calendario unificado (no bloquea disponibilidad)
            dl_time = cmd.hora_entrega or time(23, 0)
            dl_start = datetime.combine(cmd.fecha_entrega, dl_time, tzinfo=tz)
            dl_end = dl_start + timedelta(minutes=30)
            uow.calendar_repo.create_event(
                _build_deadline_event(
                    usuario_id=uid,
                    actividad_id=created.id,
                    nombre=created.nombre,
                    fecha_entrega=dl_start,
                    fin_entrega=dl_end,
                )
            )
            uow.commit()
            reloaded = uow.tasks_repo.get_activity(created.id)
            assert reloaded is not None

        self._publish("created", reloaded.id, notify_calendar=True)
        return reloaded

    def update_activity(self, cmd: UpdateActivityCommand) -> Actividad:
        tz = ZoneInfo(cmd.timezone_name)
        with self._uow_factory() as uow:
            existing = uow.tasks_repo.get_activity(cmd.activity_id)
            if existing is None:
                raise PersistenceError(f"Actividad #{cmd.activity_id} no encontrada.")
            updated = uow.tasks_repo.update_activity(
                Actividad(
                    id=existing.id,
                    usuario_id=existing.usuario_id,
                    asignatura_id=cmd.asignatura_id,
                    nombre=cmd.nombre,
                    objetivos=cmd.objetivos,
                    categoria=cmd.categoria,
                    prioridad=cmd.prioridad,
                    estado=existing.estado,
                    fecha_entrega=cmd.fecha_entrega,
                    hora_entrega=cmd.hora_entrega,
                    tiempo_estimado_min=cmd.tiempo_estimado_min,
                    tiempo_registrado_min=existing.tiempo_registrado_min,
                    notas=cmd.notas,
                    duracion_sesion_preferida_min=cmd.duracion_sesion_preferida_min,
                )
            )
            # Actualizar evento de entrega si existe
            for ev in uow.calendar_repo.list_events():
                if (
                    ev.tipo_evento == CalendarEventType.ENTREGA
                    and ev.referencia_entidad_id == existing.id
                    and ev.id is not None
                ):
                    dl_time = cmd.hora_entrega or time(23, 0)
                    dl_start = datetime.combine(cmd.fecha_entrega, dl_time, tzinfo=tz)
                    uow.calendar_repo.update_event(
                        EventoCalendario(
                            id=ev.id,
                            usuario_id=ev.usuario_id,
                            tipo_evento=CalendarEventType.ENTREGA,
                            titulo=f"Entrega: {updated.nombre}",
                            descripcion=ev.descripcion,
                            ubicacion_texto="",
                            inicio_utc=dl_start.astimezone(UTC),
                            fin_utc=(dl_start + timedelta(minutes=30)).astimezone(UTC),
                            todo_el_dia=False,
                            bloquea_disponibilidad=False,
                            referencia_entidad_id=existing.id,
                            color_hex="#DC2626",
                        )
                    )
            uow.commit()

        self._publish("updated", updated.id, notify_calendar=True)
        return updated

    def delete_activity(self, activity_id: int) -> bool:
        attachments_to_clean: list[AdjuntoActividad] = []
        with self._uow_factory() as uow:
            existing = uow.tasks_repo.get_activity(int(activity_id))
            if existing is not None:
                attachments_to_clean = list(existing.adjuntos)
            deleted = uow.tasks_repo.delete_activity(int(activity_id))
            uow.commit()

        # Limpiar unicamente copias gestionadas (nunca archivos originales externos)
        # sin impedir la publicacion del evento 'deleted' si Windows tiene el archivo abierto.
        for att in attachments_to_clean:
            # Si una copia duplicada esta bloqueada por un visor externo, no bloqueamos
            # ni desincronizamos la UI tras el commit ya confirmado en SQLite.
            with contextlib.suppress(OSError):
                self._attachment_store.delete_managed_file(
                    modo=att.modo_almacenamiento,
                    ruta_relativa=att.ruta_relativa,
                )

        if deleted:
            self._publish("deleted", int(activity_id), notify_calendar=True)
        return deleted

    def change_status(self, cmd: ChangeActivityStatusCommand) -> Actividad:
        with self._uow_factory() as uow:
            updated = uow.tasks_repo.set_activity_status(
                cmd.activity_id,
                cmd.new_status,
                origin=cmd.origin,
                nota=cmd.nota,
                confirmed_close=cmd.confirmed_by_user,
            )
            uow.commit()
        self._publish("status_changed", updated.id)
        return updated

    def add_subtask(self, actividad_id: int, titulo: str) -> SubtareaActividad:
        with self._uow_factory() as uow:
            st = uow.tasks_repo.add_subtask(actividad_id, titulo)
            uow.commit()
        self._publish("subtask_added", actividad_id)
        return st

    def toggle_subtask(self, subtask_id: int, completada: bool) -> SubtareaActividad:
        with self._uow_factory() as uow:
            st = uow.tasks_repo.toggle_subtask(subtask_id, completada)
            uow.commit()
        self._publish("subtask_toggled", st.actividad_id)
        return st

    def delete_subtask(self, subtask_id: int, actividad_id: int) -> bool:
        with self._uow_factory() as uow:
            ok = uow.tasks_repo.delete_subtask(subtask_id)
            uow.commit()
        if ok:
            self._publish("subtask_deleted", actividad_id)
        return ok

    def add_attachment(self, cmd: AddAttachmentCommand) -> AdjuntoActividad:
        stored = self._attachment_store.store_attachment(
            actividad_id=cmd.actividad_id,
            source_path=cmd.source_path,
            modo=cmd.modo,
        )
        with self._uow_factory() as uow:
            saved = uow.tasks_repo.add_attachment(
                AdjuntoActividad(
                    id=None,
                    actividad_id=cmd.actividad_id,
                    modo_almacenamiento=stored.modo_almacenamiento,
                    ruta_relativa=stored.ruta_relativa,
                    nombre_original=stored.nombre_original,
                    tamano_bytes=stored.tamano_bytes,
                    sha256=stored.sha256,
                )
            )
            uow.commit()
        self._publish("attachment_added", cmd.actividad_id)
        return saved

    def delete_attachment(self, attachment_id: int) -> bool:
        with self._uow_factory() as uow:
            removed = uow.tasks_repo.delete_attachment(attachment_id)
            uow.commit()
        if removed is None:
            return False
        self._attachment_store.delete_managed_file(
            modo=removed.modo_almacenamiento,
            ruta_relativa=removed.ruta_relativa,
        )
        self._publish("attachment_deleted", removed.actividad_id)
        return True

    def resolve_attachment_path(self, attachment: AdjuntoActividad) -> Path:
        return self._attachment_store.resolve_attachment_path(
            modo=attachment.modo_almacenamiento,
            ruta_relativa=attachment.ruta_relativa,
        )

    def log_time(
        self,
        activity_id: int,
        minutes_delta: int,
        *,
        jornada_id: int | None = None,
        auto_start_activity: bool = True,
        reference_now_utc: datetime | None = None,
        nota: str = "",
    ) -> Actividad:
        with self._uow_factory() as uow:
            act = uow.tasks_repo.add_logged_time(
                activity_id,
                minutes_delta,
                jornada_id=jornada_id,
                reference_now_utc=reference_now_utc,
                nota=nota,
            )
            if auto_start_activity and act.estado == TaskStatus.PENDING:
                act = uow.tasks_repo.set_activity_status(
                    activity_id,
                    TaskStatus.IN_PROGRESS,
                    origin=StateChangeOrigin.AUTOMATICO,
                    nota="Inicio automático al registrar tiempo de trabajo",
                )
            uow.commit()
        self._publish("time_logged", activity_id)
        return act

    def _sync_journey_and_activity_after_instruction_change(
        self,
        uow: UnitOfWorkPort,
        *,
        jornada_id: int,
        total_ins: int,
        done_ins: int,
        journey_estado_str: str,
        actividad_id: int,
        activity_estado_str: str,
        completada: bool,
        auto_start_activity: bool,
    ) -> None:
        if completada:
            if total_ins > 0 and done_ins == total_ins:
                if journey_estado_str != JourneyStatus.COMPLETADA.value:
                    uow.tasks_repo.update_journey_state(
                        jornada_id,
                        JourneyStatus.COMPLETADA,
                        origin=StateChangeOrigin.AUTOMATICO,
                    )
            elif journey_estado_str == JourneyStatus.PENDIENTE.value:
                uow.tasks_repo.update_journey_state(
                    jornada_id,
                    JourneyStatus.EN_DESARROLLO,
                    origin=StateChangeOrigin.AUTOMATICO,
                )
        else:
            if journey_estado_str == JourneyStatus.COMPLETADA.value:
                new_j_state = (
                    JourneyStatus.EN_DESARROLLO if done_ins > 0 else JourneyStatus.PENDIENTE
                )
                uow.tasks_repo.update_journey_state(
                    jornada_id,
                    new_j_state,
                    origin=StateChangeOrigin.AUTOMATICO,
                )

        if (
            completada
            and auto_start_activity
            and activity_estado_str == TaskStatus.PENDING.value
        ):
            uow.tasks_repo.set_activity_status(
                actividad_id,
                TaskStatus.IN_PROGRESS,
                origin=StateChangeOrigin.AUTOMATICO,
                nota="Inicio automático al avanzar en una jornada del plan",
            )

    def toggle_instruction(
        self,
        instruction_id: int,
        completada: bool,
        *,
        auto_start_activity: bool = True,
    ) -> int:
        with self._uow_factory() as uow:
            _ins, jornada_id, actividad_id = uow.tasks_repo.toggle_instruction(
                instruction_id, completada
            )
            total_ins, done_ins, j_estado, act_id, act_estado = (
                uow.tasks_repo.get_journey_instruction_summary(jornada_id)
            )
            self._sync_journey_and_activity_after_instruction_change(
                uow,
                jornada_id=jornada_id,
                total_ins=total_ins,
                done_ins=done_ins,
                journey_estado_str=j_estado,
                actividad_id=act_id,
                activity_estado_str=act_estado,
                completada=bool(completada),
                auto_start_activity=auto_start_activity,
            )
            uow.commit()
        self._publish("instruction_toggled", actividad_id)
        return actividad_id

    def toggle_all_journey_instructions(
        self,
        jornada_id: int,
        completada: bool,
        *,
        auto_start_activity: bool = True,
    ) -> int:
        """Marca o desmarca todas las instrucciones de una jornada en 1 sola transaccion SQLite."""
        with self._uow_factory() as uow:
            total_ins, done_ins, j_estado, actividad_id, act_estado = (
                uow.tasks_repo.toggle_all_journey_instructions(int(jornada_id), bool(completada))
            )
            self._sync_journey_and_activity_after_instruction_change(
                uow,
                jornada_id=int(jornada_id),
                total_ins=total_ins,
                done_ins=done_ins,
                journey_estado_str=j_estado,
                actividad_id=actividad_id,
                activity_estado_str=act_estado,
                completada=bool(completada),
                auto_start_activity=auto_start_activity,
            )
            uow.commit()
        self._publish("journey_instructions_toggled", actividad_id)
        return actividad_id

    def set_active_journey(
        self,
        activity_id: int,
        jornada_id: int,
        *,
        auto_start_activity: bool = True,
    ) -> int:
        """Permite al usuario ubicarse manualmente en una jornada especifica del plan vigente."""
        with self._uow_factory() as uow:
            act = uow.tasks_repo.get_activity(int(activity_id))
            if act is None or act.plan is None or act.plan.version_vigente_id is None:
                raise PersistenceError("La actividad no tiene un plan vigente.")
            cur_ver = next(
                (v for v in act.plan.versiones if v.id == act.plan.version_vigente_id),
                None,
            )
            if cur_ver is None:
                raise PersistenceError("Versión vigente del plan no encontrada.")
            target = next((j for j in cur_ver.jornadas if j.id == int(jornada_id)), None)
            if target is None:
                raise PersistenceError(f"Jornada #{jornada_id} no pertenece al plan vigente.")

            for j in cur_ver.jornadas:
                if (
                    j.id is not None
                    and j.orden > target.orden
                    and j.estado == JourneyStatus.EN_DESARROLLO
                    and not any(i.completada for i in j.instrucciones)
                ):
                    uow.tasks_repo.update_journey_state(
                        j.id,
                        JourneyStatus.PENDIENTE,
                        origin=StateChangeOrigin.MANUAL,
                    )

            if target.estado != JourneyStatus.EN_DESARROLLO:
                uow.tasks_repo.update_journey_state(
                    int(jornada_id),
                    JourneyStatus.EN_DESARROLLO,
                    origin=StateChangeOrigin.MANUAL,
                )

            if auto_start_activity and act.estado == TaskStatus.PENDING:
                uow.tasks_repo.set_activity_status(
                    int(activity_id),
                    TaskStatus.IN_PROGRESS,
                    origin=StateChangeOrigin.AUTOMATICO,
                    nota=f"Inicio automático al ubicarse en la Jornada {target.orden}",
                )
            uow.commit()
        self._publish("active_journey_changed", int(activity_id))
        return int(activity_id)

    def sync_plan_lifecycles(
        self,
        *,
        timezone_name: str = "America/Bogota",
        reference_today: date | None = None,
    ) -> int:
        """Actualiza automaticamente el estado de actividades y jornadas segun la fecha actual."""
        tz = ZoneInfo(timezone_name)
        today = reference_today or datetime.now(tz).date()
        changes = 0
        with self._uow_factory() as uow:
            activities = uow.tasks_repo.list_activities()
            for act in activities:
                if act.id is None or act.plan is None:
                    continue
                ev = evaluate_plan_lifecycle(act, today=today, timezone_name=timezone_name)
                if (
                    ev.recommended_activity_status is not None
                    and ev.recommended_activity_status != TaskStatus.COMPLETED
                    and ev.recommended_activity_status != act.estado
                ):
                    uow.tasks_repo.set_activity_status(
                        act.id,
                        ev.recommended_activity_status,
                        origin=StateChangeOrigin.AUTOMATICO,
                        nota=ev.recommended_activity_note,
                        confirmed_close=False,
                    )
                    changes += 1
                if ev.journey_to_mark_in_progress_id is not None:
                    uow.tasks_repo.update_journey_state(
                        ev.journey_to_mark_in_progress_id,
                        JourneyStatus.EN_DESARROLLO,
                        origin=StateChangeOrigin.AUTOMATICO,
                    )
                    changes += 1
            if changes > 0:
                uow.commit()
        return changes

    def update_journey_progress(self, cmd: UpdateJourneyProgressCommand) -> int:
        with self._uow_factory() as uow:
            _j, actividad_id = uow.tasks_repo.update_journey_state(
                cmd.jornada_id,
                cmd.estado,
                notas=cmd.notas,
                tiempo_real_delta_min=cmd.tiempo_real_delta_min,
            )
            if (
                cmd.auto_start_activity
                and cmd.estado in (JourneyStatus.EN_DESARROLLO, JourneyStatus.COMPLETADA)
            ):
                act = uow.tasks_repo.get_activity(actividad_id)
                if act is not None and act.estado == TaskStatus.PENDING:
                    uow.tasks_repo.set_activity_status(
                        actividad_id,
                        TaskStatus.IN_PROGRESS,
                        origin=StateChangeOrigin.AUTOMATICO,
                        nota="Inicio automático al iniciar o completar una jornada",
                    )
            uow.commit()
        self._publish("journey_updated", actividad_id)
        return actividad_id

    # --- Edicion estructural de etapas e instrucciones (solo version vigente — A3-10 / A3-02) ---

    def add_plan_stage(
        self,
        actividad_id: int,
        titulo: str,
        *,
        descripcion: str = "",
        resultado_esperado: str = "",
    ) -> int:
        with self._uow_factory() as uow:
            st = uow.tasks_repo.add_stage(
                int(actividad_id),
                titulo,
                descripcion=descripcion,
                resultado_esperado=resultado_esperado,
            )
            uow.commit()
        self._publish("stage_added", int(actividad_id))
        return int(st.id or -1)

    def update_plan_stage(
        self,
        stage_id: int,
        titulo: str,
        *,
        descripcion: str | None = None,
        resultado_esperado: str | None = None,
    ) -> int:
        with self._uow_factory() as uow:
            _st, actividad_id = uow.tasks_repo.update_stage(
                int(stage_id),
                titulo,
                descripcion=descripcion,
                resultado_esperado=resultado_esperado,
            )
            uow.commit()
        self._publish("stage_updated", actividad_id)
        return actividad_id

    def delete_plan_stage(
        self,
        stage_id: int,
        *,
        reassign_to_stage_id: int | None = None,
    ) -> int:
        with self._uow_factory() as uow:
            _ok, actividad_id = uow.tasks_repo.delete_stage(
                int(stage_id),
                reassign_to_stage_id=reassign_to_stage_id,
            )
            uow.commit()
        self._publish("stage_deleted", actividad_id)
        return actividad_id

    def add_plan_instruction(self, jornada_id: int, contenido: str) -> int:
        with self._uow_factory() as uow:
            ins, actividad_id = uow.tasks_repo.add_instruction(int(jornada_id), contenido)
            uow.commit()
        self._publish("instruction_added", actividad_id)
        return int(ins.id or -1)

    def update_plan_instruction(self, instruction_id: int, contenido: str) -> int:
        with self._uow_factory() as uow:
            _ins, actividad_id = uow.tasks_repo.update_instruction(int(instruction_id), contenido)
            uow.commit()
        self._publish("instruction_updated", actividad_id)
        return actividad_id

    def delete_plan_instruction(self, instruction_id: int) -> int:
        with self._uow_factory() as uow:
            _ok, actividad_id = uow.tasks_repo.delete_instruction(int(instruction_id))
            uow.commit()
        self._publish("instruction_deleted", actividad_id)
        return actividad_id

    def _publish(
        self, action: str, activity_id: int | None, *, notify_calendar: bool = False
    ) -> None:
        self._event_bus.publish(
            DomainEvent(
                name=TASKS_UPDATED_EVENT,
                payload={"action": action, "activity_id": activity_id},
            )
        )
        if notify_calendar:
            self._event_bus.publish(
                DomainEvent(
                    name=CALENDAR_UPDATED_EVENT,
                    payload={"action": f"task_{action}", "activity_id": activity_id},
                )
            )
