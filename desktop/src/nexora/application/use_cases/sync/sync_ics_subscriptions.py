"""Caso de uso: sincronizacion idempotente de suscripciones iCalendar (.ics) sobre HTTPS.

Garantias de ciclo de vida, anti-stale e idempotencia (Fase 6 + Auditoria 5 H-02/H-03/H-04):
- Persistencia anticipada: `idempotency_key`, `assisgo_operation_id`, `conexion_id`,
  `estado='running'` e `iniciado_at` se persisten en SQLite ANTES de iniciar la peticion HTTP.
- Ninguna transaccion SQLite permanece abierta durante `fetch_ics_feed()`.
- Persistencia de respuesta ICS: al recibir la respuesta externa, se persisten codigo HTTP,
  ETag, Last-Modified y bytes del feed antes de parsear/aplicar eventos, permitiendo recuperar
  corridas interrumpidas sin volver a descargar el calendario externo.
- Proteccion anti-stale individual por suscripcion en lotes (H-03): cada suscripcion captura
  y revalida su propia huella independiente justo antes de aplicar sus eventos y actualizar su estado.
- Diferenciacion explicita individual vs lote (H-04): la recuperacion individual de una corrida
  de lote nunca escribe recibos globales incompatibles; el recibo global solo se emite cuando
  todas las suscripciones objetivo del lote alcanzan un estado terminal exitoso verificable.
- Incertidumbre de red explicita: si una corrida fue interrumpida antes de persistir respuesta,
  se marca como `failed` (resultado incierto) sin afirmar exito ni repetir automaticamente el HTTP.
"""

from __future__ import annotations

import hashlib
import json
import logging
import threading
from collections.abc import Callable, Sequence
from datetime import UTC, datetime, timedelta
from typing import Any

from nexora.application.dto.sync_dto import (
    SyncAllSubscriptionsResult,
    SyncSubscriptionResult,
)
from nexora.application.ports.ics_port import IcsParserPort
from nexora.application.ports.sync_port import IcsFeedFetcherPort
from nexora.application.ports.unit_of_work import UnitOfWorkPort
from nexora.application.services.event_bus import DomainEvent, EventBus
from nexora.application.use_cases.calendar.manage_calendar_events import CALENDAR_UPDATED_EVENT
from nexora.application.use_cases.sync.manage_ics_subscriptions import (
    SYNC_COMPLETED_EVENT,
    ManageIcsSubscriptionsUseCase,
)
from nexora.domain.entities.assisgo import OperacionAsistente, OperacionAsistenteAuditoria
from nexora.domain.entities.calendar import EventoCalendario
from nexora.domain.entities.sync import (
    IcsFetchResult,
    RegistroSincronizacion,
    SuscripcionCalendario,
)
from nexora.domain.enums.domain_enums import (
    AssisGoOperationStatus,
    CalendarEventType,
    SyncConnectionStatus,
    SyncRunStatus,
)
from nexora.domain.exceptions.errors import (
    DomainValidationError,
    PersistenceError,
    SecurityError,
    StaleOperationError,
    SyncNetworkUncertainError,
)

logger = logging.getLogger("nexora.sync.subscriptions")

_ABANDONED_BOOT_MESSAGE = (
    "Sincronización interrumpida en estado de red incierto (sin respuesta ICS recibida) "
    "por cierre inesperado o pérdida de conexión antes de finalizar "
    "(recuperada como fallida al reiniciar NEXORA sin repetir automáticamente la petición HTTP)."
)
_ABANDONED_STALE_MESSAGE = (
    "Sincronización marcada como fallida tras quedar abandonada en estado 'running' "
    "sin respuesta ICS persistida, superando el tiempo máximo esperado."
)

_TERMINAL_SUCCESS_STATUSES: frozenset[SyncRunStatus] = frozenset(
    {SyncRunStatus.SUCCESS, SyncRunStatus.NOT_MODIFIED, SyncRunStatus.PARTIAL}
)


def derive_batch_subscription_idempotency_key(batch_key: str, subscription_id: int) -> str:
    """Deriva de forma determinista la clave de idempotencia individual para una suscripcion de un lote."""
    clean = batch_key.strip()
    return f"{clean[:46]}:s{int(subscription_id)}"[:64]


def serialize_external_event_for_fingerprint(ev: EventoCalendario) -> dict[str, Any]:
    """Serializacion determinista y completa de un evento externo para huella anti-stale (H-03)."""
    start_iso = (
        ev.inicio_utc.astimezone(UTC).isoformat()
        if ev.inicio_utc.tzinfo is not None
        else ev.inicio_utc.replace(tzinfo=UTC).isoformat()
    )
    end_iso = (
        ev.fin_utc.astimezone(UTC).isoformat()
        if ev.fin_utc.tzinfo is not None
        else ev.fin_utc.replace(tzinfo=UTC).isoformat()
    )
    return {
        "external_uid": ev.external_uid or "",
        "titulo": ev.titulo,
        "inicio_utc": start_iso,
        "fin_utc": end_iso,
        "descripcion": ev.descripcion,
        "ubicacion_texto": ev.ubicacion_texto,
        "todo_el_dia": bool(ev.todo_el_dia),
        "bloquea_disponibilidad": bool(ev.bloquea_disponibilidad),
        "recurrencia_rrule": ev.recurrencia_rrule,
        "exdates": sorted(d.isoformat() for d in ev.exdates),
        "color_hex": ev.color_hex,
        "recurrencia_padre_id": ev.recurrencia_padre_id,
        "recurrence_instance_date": (
            ev.recurrence_instance_date.isoformat() if ev.recurrence_instance_date else None
        ),
        "referencia_entidad_id": ev.referencia_entidad_id,
        "editado_localmente": bool(ev.editado_localmente),
        "eliminado_localmente": bool(ev.eliminado_localmente),
    }


def serialize_subscription_for_fingerprint(sub: SuscripcionCalendario) -> dict[str, Any]:
    """Serializacion determinista y completa de los atributos relevantes de una suscripcion (H-03)."""
    last_sync_iso: str | None = None
    if sub.last_sync_at is not None:
        last_sync_iso = (
            sub.last_sync_at.astimezone(UTC).isoformat()
            if sub.last_sync_at.tzinfo is not None
            else sub.last_sync_at.replace(tzinfo=UTC).isoformat()
        )
    return {
        "exists": True,
        "id": sub.id,
        "usuario_id": sub.usuario_id,
        "nombre": sub.nombre,
        "proveedor": sub.proveedor.value,
        "keyring_ref_id": sub.keyring_ref_id,
        "url_masked": sub.url_masked,
        "color_hex": sub.color_hex,
        "habilitada": bool(sub.habilitada),
        "estado": sub.estado.value,
        "etag_http": sub.etag_http,
        "last_modified_http": sub.last_modified_http,
        "last_error": sub.last_error,
        "last_sync_at": last_sync_iso,
    }


def compute_single_subscription_fingerprint(uow: UnitOfWorkPort, subscription_id: int) -> str:
    """Calcula la huella SHA-256 determinista e independiente de UNA suscripcion y sus eventos externos (H-03).

    Incluye todos los campos de `EventoCalendario` modificables por `upsert_subscription_events()`
    y todos los atributos relevantes de `SuscripcionCalendario` (incluido `keyring_ref_id`),
    aislando por completo cada suscripcion para que las actualizaciones legitimas de una
    suscripcion anterior del lote nunca invaliden las siguientes.
    """
    sub = uow.sync_repo.get_subscription(int(subscription_id))
    if sub is None:
        raw = json.dumps(
            {"subscription_id": int(subscription_id), "exists": False},
            sort_keys=True,
            separators=(",", ":"),
        )
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()

    prefix = f"icsurl:{sub.id}:"
    ext_events = [
        serialize_external_event_for_fingerprint(ev)
        for ev in uow.calendar_repo.list_events()
        if ev.tipo_evento == CalendarEventType.EXTERNO_SYNC
        and (ev.external_uid or "").startswith(prefix)
    ]
    ext_events.sort(
        key=lambda item: (
            str(item["external_uid"]),
            str(item["inicio_utc"]),
            str(item["fin_utc"]),
            str(item["recurrence_instance_date"] or ""),
            str(item["titulo"]),
        )
    )
    payload: dict[str, Any] = {
        "subscription": serialize_subscription_for_fingerprint(sub),
        "external_sync_events": ext_events,
    }
    raw = json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _is_batch_sync_operation(
    op: OperacionAsistente | None,
    run: RegistroSincronizacion,
) -> bool:
    """Diferencia explicitamente si una corrida pertenece a una sincronizacion por lote o individual (H-04)."""
    if op is not None:
        if op.tool_name == "prepare_calendar_sync":
            return op.parametros.get("subscription_id") is None
        return False
    return bool(run.idempotency_key and ":s" in run.idempotency_key)


def _extract_batch_target_sub_ids(op: OperacionAsistente) -> list[int] | None:
    """Extrae las suscripciones objetivo del lote distinguiendo lote vacio valido (`[]`) de metadatos ausentes/corruptos (`None`)."""
    if "_audit_target_subscription_ids" in op.preview:
        raw_targets = op.preview["_audit_target_subscription_ids"]
        if not isinstance(raw_targets, list):
            return None
        parsed_ids: list[int] = []
        for item in raw_targets:
            if isinstance(item, bool) or not isinstance(item, int) or item < 1:
                return None
            parsed_ids.append(item)
        if not parsed_ids:
            # Verificar coherencia de metadatos para confirmar que el lote era realmente vacio
            if op.preview.get("_audit_is_batch_sync") is False:
                return None
            pre_ts = op.preview.get("_audit_pre_sync_timestamps")
            if pre_ts is not None and (not isinstance(pre_ts, dict) or len(pre_ts) > 0):
                return None
            return []
        return parsed_ids

    # Compatibilidad con lotes no vacios heredados que solo tengan `_audit_pre_sync_timestamps`
    pre_ts = op.preview.get("_audit_pre_sync_timestamps")
    if isinstance(pre_ts, dict) and len(pre_ts) > 0:
        ids: list[int] = []
        for k in pre_ts:
            try:
                val = int(k)
            except (TypeError, ValueError):
                return None
            if val < 1:
                return None
            ids.append(val)
        return ids
    return None


def _fetch_result_from_persisted_run(run: RegistroSincronizacion) -> IcsFetchResult:
    assert run.response_status_code is not None
    raw = run.response_payload_bytes or b""
    return IcsFetchResult(
        status_code=run.response_status_code,
        not_modified=bool(run.response_not_modified),
        raw_bytes=raw,
        etag=run.response_etag,
        last_modified=run.response_last_modified,
        content_length=len(raw),
    )


class SyncIcsSubscriptionsUseCase:
    """Descarga, parsea y persiste idempotentemente eventos externos de suscripciones `.ics`."""

    def __init__(
        self,
        *,
        uow_factory: Callable[[], UnitOfWorkPort],
        subscription_uc: ManageIcsSubscriptionsUseCase,
        feed_fetcher: IcsFeedFetcherPort,
        ics_parser: IcsParserPort,
        event_bus: EventBus,
    ) -> None:
        self._uow_factory = uow_factory
        self._sub_uc = subscription_uc
        self._fetcher = feed_fetcher
        self._parser = ics_parser
        self._event_bus = event_bus
        self._run_lock = threading.Lock()
        self._active_run_lock = threading.Lock()
        self._active_run_id: int | None = None

    @property
    def active_run_id(self) -> int | None:
        with self._active_run_lock:
            return self._active_run_id

    def recover_abandoned_runs(
        self,
        *,
        startup: bool = False,
        stale_after_seconds: int = 300,
        reference_now_utc: datetime | None = None,
        timezone_name: str = "America/Bogota",
    ) -> list[RegistroSincronizacion]:
        """Recupera de forma segura corridas huerfanas en estado `running` sin peticiones HTTP.

        - Corridas SIN respuesta ICS persistida (estado de red incierto): se marcan como `failed`
          con mensaje explicito; jamas se declaran completadas ni se repite la peticion HTTP.
        - Corridas CON respuesta ICS ya persistida antes de la interrupcion: se procesan
          localmente desde los bytes persistidos sin realizar una segunda descarga HTTP.
        - Diferenciacion individual vs lote (H-04):
          * Una corrida individual emite su recibo `OperacionAsistenteAuditoria` con la clave original.
          * Una corrida perteneciente a un lote NUNCA emite un recibo global individual con clave
            derivada; al concluir el ciclo de recuperacion se intenta reconstruir el recibo global
            del lote UNICAMENTE si TODAS las suscripciones objetivo del lote alcanzaron un estado
            terminal exitoso verificable.
        - Excluye siempre `self._active_run_id` para no interferir con corridas activas.
        """
        now_utc = reference_now_utc or datetime.now(UTC)
        with self._active_run_lock:
            current_active = self._active_run_id
        exclude_ids = (current_active,) if current_active is not None else ()
        older_than = (
            None
            if startup
            else now_utc - timedelta(seconds=max(1, int(stale_after_seconds)))
        )
        reason = _ABANDONED_BOOT_MESSAGE if startup else _ABANDONED_STALE_MESSAGE

        recovered: list[RegistroSincronizacion] = []
        with self._uow_factory() as uow:
            failed_uncertain = uow.sync_repo.recover_abandoned_sync_runs(
                reason_message=reason,
                exclude_run_ids=exclude_ids,
                older_than_utc=older_than,
                finished_at_utc=now_utc,
            )
            if failed_uncertain:
                uow.commit()
            recovered.extend(failed_uncertain)

            pending_with_payload = uow.sync_repo.list_abandoned_runs_with_persisted_response(
                exclude_run_ids=exclude_ids,
                older_than_utc=older_than,
            )

        touched_batch_op_ids: set[int] = set()
        for pending_run in pending_with_payload:
            if pending_run.id is None:
                continue
            with self._uow_factory() as uow:
                sub = uow.sync_repo.get_subscription(pending_run.conexion_id)
                linked_op = (
                    uow.assisgo_repo.get_operation(pending_run.assisgo_operation_id)
                    if pending_run.assisgo_operation_id is not None
                    else None
                )
            if sub is None or sub.id is None:
                continue

            is_batch = _is_batch_sync_operation(linked_op, pending_run)
            if is_batch and pending_run.assisgo_operation_id is not None:
                touched_batch_op_ids.add(pending_run.assisgo_operation_id)

            try:
                resumed = self._apply_fetched_response(
                    sub=sub,
                    run=pending_run,
                    fetched=_fetch_result_from_persisted_run(pending_run),
                    trigger=pending_run.tipo_disparo,
                    timezone_name=timezone_name,
                    clean_idem=pending_run.idempotency_key,
                    assisgo_operation_id=pending_run.assisgo_operation_id,
                    pre_commit_guard=None,
                    record_audit_in_tx=(
                        not is_batch
                        and pending_run.assisgo_operation_id is not None
                        and bool(pending_run.idempotency_key)
                    ),
                    pre_state=None,
                )
                recovered.append(resumed.run)
            except Exception as exc:
                logger.warning(
                    "Fallo al reanudar respuesta ICS persistida de corrida #%s: %s",
                    pending_run.id,
                    exc,
                )
                fail_res = self._record_failure(sub, pending_run, str(exc))
                recovered.append(fail_res.run)

        # H-04: Tambien detectar operaciones de sincronizacion por lotes que continuan en
        # `EXECUTING` sin recibo global aunque todas sus suscripciones ya hayan finalizado
        # (ventana de interrupcion entre la ultima suscripcion y el registro del recibo global).
        with self._uow_factory() as uow:
            active_op_id: int | None = None
            if current_active is not None:
                active_run = uow.sync_repo.get_sync_run(current_active)
                if active_run is not None:
                    active_op_id = active_run.assisgo_operation_id

            executing_ops = uow.assisgo_repo.list_executing_operations(
                exclude_operation_ids=(active_op_id,) if active_op_id is not None else (),
                older_than_utc=older_than,
            )
            for exec_op in executing_ops:
                if (
                    exec_op.id is not None
                    and exec_op.tool_name == "prepare_calendar_sync"
                    and exec_op.parametros.get("subscription_id") is None
                    and uow.assisgo_repo.get_execution_audit(exec_op.id) is None
                ):
                    touched_batch_op_ids.add(exec_op.id)

        # H-04: Reconstruir el recibo global del lote SOLO si todas las suscripciones objetivo
        # alcanzaron un estado terminal exitoso verificable (sin corridas pendientes/fallidas).
        for batch_op_id in sorted(touched_batch_op_ids):
            self._try_finalize_batch_audit_receipt(batch_op_id)

        if recovered:
            self._event_bus.publish(
                DomainEvent(
                    name=SYNC_COMPLETED_EVENT,
                    payload={
                        "action": "recovered_abandoned",
                        "recovered_count": len(recovered),
                        "recovered_run_ids": [r.id for r in recovered if r.id is not None],
                    },
                )
            )
        return recovered

    def _try_finalize_batch_audit_receipt(
        self,
        batch_op_id: int,
        *,
        pre_state_override: dict[str, Any] | None = None,
    ) -> OperacionAsistenteAuditoria | None:
        """Emite el recibo global del lote UNICAMENTE cuando todas sus suscripciones objetivo son exitosas."""
        with self._uow_factory() as uow:
            op = uow.assisgo_repo.acquire_operation_write_lock(batch_op_id)
            if op is None or op.id is None:
                uow.rollback()
                return None

            existing = uow.assisgo_repo.get_execution_audit(op.id)
            if existing is not None:
                uow.rollback()
                return existing

            if op.estado != AssisGoOperationStatus.EXECUTING:
                uow.rollback()
                return None

            if op.tool_name != "prepare_calendar_sync" or op.parametros.get("subscription_id") is not None:
                uow.rollback()
                return None

            orig_key = (op.idempotency_key or "").strip()[:64]
            if not orig_key:
                uow.rollback()
                return None

            target_sub_ids = _extract_batch_target_sub_ids(op)
            if target_sub_ids is None:
                uow.rollback()
                return None

            op_runs = uow.sync_repo.list_sync_runs_by_operation(op.id)

            # Lote explicitamente vacio (`_audit_target_subscription_ids == []`) sin corridas asociadas
            if len(target_sub_ids) == 0:
                if op_runs:
                    uow.rollback()
                    return None
                audit_empty = uow.assisgo_repo.record_execution_audit(
                    OperacionAsistenteAuditoria(
                        id=None,
                        operacion_id=op.id,
                        idempotency_key=orig_key,
                        tool_name="prepare_calendar_sync",
                        entidad_tipo="sincronizacion",
                        entidad_id=None,
                        pre_state=dict(
                            pre_state_override if pre_state_override is not None else op.preview
                        ),
                        post_state={
                            "batch": True,
                            "target_subscription_ids": [],
                            "subscription_ids": [],
                            "sync_run_ids": [],
                            "created": 0,
                            "updated": 0,
                            "deleted": 0,
                            "errors": 0,
                        },
                        executed_at=datetime.now(UTC),
                    )
                )
                uow.commit()
                return audit_empty

            if not op_runs:
                uow.rollback()
                return None

            # Si alguna corrida del lote sigue RUNNING o FAILED, el lote esta incompleto o incierto
            if any(r.estado not in _TERMINAL_SUCCESS_STATUSES for r in op_runs):
                uow.rollback()
                return None

            # Verificar cobertura completa de TODAS las suscripciones objetivo con su clave derivada
            by_sub: dict[int, RegistroSincronizacion] = {}
            for r in op_runs:
                expected_derived = derive_batch_subscription_idempotency_key(orig_key, r.conexion_id)
                if r.idempotency_key == expected_derived:
                    by_sub[r.conexion_id] = r

            if not all(sid in by_sub for sid in target_sub_ids):
                uow.rollback()
                return None

            ordered_runs = [by_sub[sid] for sid in target_sub_ids]
            audit = uow.assisgo_repo.record_execution_audit(
                OperacionAsistenteAuditoria(
                    id=None,
                    operacion_id=op.id,
                    idempotency_key=orig_key,
                    tool_name="prepare_calendar_sync",
                    entidad_tipo="sincronizacion",
                    entidad_id=None,
                    pre_state=dict(pre_state_override if pre_state_override is not None else op.preview),
                    post_state={
                        "batch": True,
                        "target_subscription_ids": list(target_sub_ids),
                        "subscription_ids": list(target_sub_ids),
                        "sync_run_ids": [r.id for r in ordered_runs if r.id is not None],
                        "created": sum(r.creados for r in ordered_runs),
                        "updated": sum(r.actualizados for r in ordered_runs),
                        "deleted": sum(r.eliminados for r in ordered_runs),
                        "errors": 0,
                    },
                    executed_at=datetime.now(UTC),
                )
            )
            uow.commit()
            return audit

    def sync_subscription(
        self,
        subscription_id: int,
        *,
        trigger: str = "manual",
        timezone_name: str = "America/Bogota",
        force_full: bool = False,
        idempotency_key: str | None = None,
        assisgo_operation_id: int | None = None,
        pre_commit_guard: Callable[[UnitOfWorkPort], None] | None = None,
        pre_state: dict[str, object] | None = None,
    ) -> SyncSubscriptionResult:
        if not self._run_lock.acquire(blocking=False):
            raise DomainValidationError("Ya hay una sincronización en curso. Espera un momento.")
        try:
            return self._sync_single_locked(
                int(subscription_id),
                trigger=trigger,
                timezone_name=timezone_name,
                force_full=force_full,
                idempotency_key=idempotency_key,
                assisgo_operation_id=assisgo_operation_id,
                pre_commit_guard=pre_commit_guard,
                record_audit_in_tx=(assisgo_operation_id is not None),
                pre_state=pre_state,
            )
        finally:
            self._run_lock.release()

    def sync_all_active(
        self,
        *,
        trigger: str = "manual",
        timezone_name: str = "America/Bogota",
        force_full: bool = False,
        idempotency_key: str | None = None,
        assisgo_operation_id: int | None = None,
        pre_commit_guard: Callable[[UnitOfWorkPort], None] | None = None,
        pre_state: dict[str, object] | None = None,
        expected_sub_fingerprints: dict[int, str] | None = None,
        target_subscription_ids: Sequence[int] | None = None,
    ) -> SyncAllSubscriptionsResult:
        if not self._run_lock.acquire(blocking=False):
            raise DomainValidationError("Ya hay una sincronización en curso. Espera un momento.")
        try:
            clean_batch_idem = (idempotency_key or "").strip()[:64] or None
            if clean_batch_idem:
                with self._uow_factory() as uow:
                    existing_audit = uow.assisgo_repo.get_execution_audit_by_idempotency_key(
                        clean_batch_idem
                    )
                    if existing_audit is not None:
                        prev_runs = (
                            uow.sync_repo.list_sync_runs_by_operation(existing_audit.operacion_id)
                            if existing_audit.operacion_id
                            else []
                        )
                        subs_by_id = {
                            s.id: s for s in uow.sync_repo.list_subscriptions() if s.id is not None
                        }
                        replayed: list[SyncSubscriptionResult] = []
                        tot_c = tot_u = tot_d = tot_nm = tot_err = 0
                        for pr in prev_runs:
                            sub_obj = subs_by_id.get(pr.conexion_id)
                            if sub_obj is None:
                                continue
                            replayed.append(
                                SyncSubscriptionResult(
                                    subscription=sub_obj,
                                    run=pr,
                                    not_modified=(pr.estado == SyncRunStatus.NOT_MODIFIED),
                                    events_changed=(pr.creados + pr.actualizados + pr.eliminados) > 0,
                                )
                            )
                            tot_c += pr.creados
                            tot_u += pr.actualizados
                            tot_d += pr.eliminados
                            if pr.estado == SyncRunStatus.NOT_MODIFIED:
                                tot_nm += 1
                            if pr.estado == SyncRunStatus.FAILED:
                                tot_err += 1
                        return SyncAllSubscriptionsResult(
                            results=tuple(replayed),
                            summary=uow.sync_repo.summarize_overview(),
                            total_created=tot_c,
                            total_updated=tot_u,
                            total_deleted=tot_d,
                            total_not_modified=tot_nm,
                            total_errors=tot_err,
                        )

            # Paso 1 (Tx corta — cerrada ANTES de cualquier HTTP):
            # Determinar suscripciones objetivo y capturar precondiciones independientes por suscripcion (H-03).
            per_sub_expected_fp: dict[int, str] = {}
            with self._uow_factory() as uow:
                all_active = [s for s in uow.sync_repo.list_subscriptions() if s.habilitada and s.id]
                if target_subscription_ids is not None:
                    active_by_id = {int(s.id): s for s in all_active if s.id is not None}
                    active_subs: list[SuscripcionCalendario] = []
                    for tid in target_subscription_ids:
                        sub_target = active_by_id.get(int(tid))
                        if sub_target is None:
                            raise StaleOperationError(
                                f"La suscripción objetivo #{tid} del lote fue eliminada o "
                                "deshabilitada antes de iniciar la sincronización."
                            )
                        active_subs.append(sub_target)
                else:
                    active_subs = all_active

                # Solo invocar pre_commit_guard global si ninguna corrida del lote se ha completado ya
                prior_completed_ids: set[int] = set()
                if clean_batch_idem:
                    for sub in active_subs:
                        assert sub.id is not None
                        per_sub_k = derive_batch_subscription_idempotency_key(clean_batch_idem, sub.id)
                        prev_sub_run = uow.sync_repo.get_sync_run_by_idempotency_key(per_sub_k)
                        if (
                            prev_sub_run is not None
                            and prev_sub_run.estado in _TERMINAL_SUCCESS_STATUSES
                        ):
                            prior_completed_ids.add(sub.id)

                if pre_commit_guard is not None and not prior_completed_ids:
                    with uow.shared_scope():
                        pre_commit_guard(uow)

                for sub in active_subs:
                    assert sub.id is not None
                    if expected_sub_fingerprints and sub.id in expected_sub_fingerprints:
                        per_sub_expected_fp[sub.id] = expected_sub_fingerprints[sub.id]
                    else:
                        per_sub_expected_fp[sub.id] = compute_single_subscription_fingerprint(
                            uow, sub.id
                        )

            def _make_sub_guard(
                target_sub_id: int,
                expected_fp: str,
            ) -> Callable[[UnitOfWorkPort], None]:
                def _guard(guard_uow: UnitOfWorkPort) -> None:
                    fresh_fp = compute_single_subscription_fingerprint(guard_uow, target_sub_id)
                    if fresh_fp != expected_fp:
                        raise StaleOperationError(
                            f"La suscripción #{target_sub_id} o sus eventos externos cambiaron "
                            "externamente antes de aplicar su sincronización dentro del lote. "
                            "Se aborta la escritura desactualizada sin sobrescribir cambios concurrentes."
                        )

                return _guard

            results: list[SyncSubscriptionResult] = []
            tot_c = tot_u = tot_d = tot_nm = tot_err = 0
            for sub in active_subs:
                assert sub.id is not None
                per_sub_idem = (
                    derive_batch_subscription_idempotency_key(clean_batch_idem, sub.id)
                    if clean_batch_idem
                    else None
                )
                sub_guard = _make_sub_guard(sub.id, per_sub_expected_fp[sub.id])
                res = self._sync_single_locked(
                    sub.id,
                    trigger=trigger,
                    timezone_name=timezone_name,
                    force_full=force_full,
                    idempotency_key=per_sub_idem,
                    assisgo_operation_id=assisgo_operation_id,
                    pre_commit_guard=sub_guard,
                    record_audit_in_tx=False,
                    pre_state=None,
                )
                results.append(res)
                tot_c += res.run.creados
                tot_u += res.run.actualizados
                tot_d += res.run.eliminados
                if res.not_modified:
                    tot_nm += 1
                if res.run.estado == SyncRunStatus.FAILED:
                    tot_err += 1

            # H-04: Emitir recibo global SOLO si TODAS las suscripciones del lote finalizaron sin error
            if (
                assisgo_operation_id is not None
                and clean_batch_idem
                and tot_err == 0
                and len(results) == len(active_subs)
            ):
                if active_subs:
                    self._try_finalize_batch_audit_receipt(
                        assisgo_operation_id,
                        pre_state_override=dict(pre_state or {}) if pre_state is not None else None,
                    )
                else:
                    # Lote vacio (0 suscripciones habilitadas)
                    with self._uow_factory() as uow:
                        if uow.assisgo_repo.get_execution_audit(assisgo_operation_id) is None:
                            uow.assisgo_repo.record_execution_audit(
                                OperacionAsistenteAuditoria(
                                    id=None,
                                    operacion_id=assisgo_operation_id,
                                    idempotency_key=clean_batch_idem,
                                    tool_name="prepare_calendar_sync",
                                    entidad_tipo="sincronizacion",
                                    entidad_id=None,
                                    pre_state=dict(pre_state or {}),
                                    post_state={
                                        "batch": True,
                                        "target_subscription_ids": [],
                                        "subscription_ids": [],
                                        "sync_run_ids": [],
                                        "created": 0,
                                        "updated": 0,
                                        "deleted": 0,
                                        "errors": 0,
                                    },
                                    executed_at=datetime.now(UTC),
                                )
                            )
                            uow.commit()

            with self._uow_factory() as uow:
                summary = uow.sync_repo.summarize_overview()

            return SyncAllSubscriptionsResult(
                results=tuple(results),
                summary=summary,
                total_created=tot_c,
                total_updated=tot_u,
                total_deleted=tot_d,
                total_not_modified=tot_nm,
                total_errors=tot_err,
            )
        finally:
            self._run_lock.release()

    def _sync_single_locked(
        self,
        subscription_id: int,
        *,
        trigger: str,
        timezone_name: str,
        force_full: bool,
        idempotency_key: str | None = None,
        assisgo_operation_id: int | None = None,
        pre_commit_guard: Callable[[UnitOfWorkPort], None] | None = None,
        record_audit_in_tx: bool = False,
        pre_state: dict[str, object] | None = None,
    ) -> SyncSubscriptionResult:
        clean_idem = (idempotency_key or "").strip()[:64] or None
        started_utc = datetime.now(UTC)
        persisted_fetch: IcsFetchResult | None = None

        # Paso 1 (Tx corta — cerrada ANTES de cualquier peticion HTTP):
        # Reconocer corridas previas por `idempotency_key` o persistir la intencion anticipadamente.
        with self._uow_factory() as uow:
            sub = uow.sync_repo.get_subscription(subscription_id)
            if sub is None or sub.id is None:
                raise PersistenceError(f"Suscripción #{subscription_id} no encontrada.")

            existing_run = (
                uow.sync_repo.get_sync_run_by_idempotency_key(clean_idem)
                if clean_idem
                else None
            )
            if existing_run is not None:
                if existing_run.estado in _TERMINAL_SUCCESS_STATUSES:
                    prev_sub = uow.sync_repo.get_subscription(existing_run.conexion_id) or sub
                    return SyncSubscriptionResult(
                        subscription=prev_sub,
                        run=existing_run,
                        not_modified=(existing_run.estado == SyncRunStatus.NOT_MODIFIED),
                        events_changed=(
                            existing_run.creados
                            + existing_run.actualizados
                            + existing_run.eliminados
                        )
                        > 0,
                    )
                if existing_run.has_persisted_response:
                    # Reutilizar la respuesta ICS ya persistida sin realizar una segunda descarga HTTP
                    run = existing_run
                    persisted_fetch = _fetch_result_from_persisted_run(existing_run)
                else:
                    # Peticion ya iniciada/interrumpida sin respuesta recibida: resultado incierto.
                    # No afirmar exito ni reenviar automaticamente la peticion HTTP con la misma clave.
                    raise SyncNetworkUncertainError(
                        f"La sincronización con clave de idempotencia '{clean_idem}' "
                        f"(corrida #{existing_run.id}, estado '{existing_run.estado.value}') "
                        "quedó en estado de red incierto sin respuesta ICS persistida. "
                        "No se repetirá automáticamente la petición externa; inicia una nueva "
                        "sincronización explícita si deseas reintentar."
                    )
            else:
                run = uow.sync_repo.create_sync_run(
                    RegistroSincronizacion(
                        id=None,
                        conexion_id=sub.id,
                        tipo_disparo=trigger,
                        iniciado_at=started_utc,
                        estado=SyncRunStatus.RUNNING,
                        idempotency_key=clean_idem,
                        assisgo_operation_id=assisgo_operation_id,
                    )
                )
                uow.commit()

        assert sub.id is not None and run.id is not None
        with self._active_run_lock:
            self._active_run_id = run.id
        secret_url: str | None = None
        try:
            if persisted_fetch is not None:
                fetched = persisted_fetch
            else:
                # Paso 2 (SIN transaccion SQLite abierta durante HTTP):
                try:
                    secret_url = self._sub_uc.load_subscription_url(sub)
                except SecurityError as exc:
                    return self._record_failure(
                        sub,
                        run,
                        f"Error accediendo al almacén seguro (Keyring): {exc}",
                    )
                if not secret_url:
                    err_msg = (
                        "No se encontró el enlace secreto de esta suscripción en el almacén seguro. "
                        "Edítala o vuelve a agregarla."
                    )
                    return self._record_failure(sub, run, err_msg)

                fetched = self._fetcher.fetch_ics_feed(
                    secret_url,
                    etag=None if force_full else sub.etag_http,
                    last_modified=None if force_full else sub.last_modified_http,
                )

                # Persistir inmediatamente la respuesta ICS recibida antes de parsear/aplicar
                # para permitir recuperacion segura sin una segunda descarga si ocurre una interrupcion.
                with self._uow_factory() as uow:
                    run = uow.sync_repo.persist_sync_run_response(
                        run.id,
                        status_code=fetched.status_code,
                        not_modified=fetched.not_modified,
                        etag=fetched.etag,
                        last_modified=fetched.last_modified,
                        payload_bytes=(None if fetched.not_modified else fetched.raw_bytes),
                        persisted_at_utc=datetime.now(UTC),
                    )
                    uow.commit()

            # Paso 3: Parsear (si aplica) y aplicar cambios locales idempotentemente
            return self._apply_fetched_response(
                sub=sub,
                run=run,
                fetched=fetched,
                trigger=trigger,
                timezone_name=timezone_name,
                clean_idem=clean_idem,
                assisgo_operation_id=assisgo_operation_id,
                pre_commit_guard=pre_commit_guard,
                record_audit_in_tx=record_audit_in_tx,
                pre_state=pre_state,
            )
        except StaleOperationError as stale_exc:
            # No sobrescribir la suscripcion modificada concurrentemente; solo cerrar la corrida como failed
            try:
                with self._uow_factory() as uow:
                    uow.sync_repo.update_sync_run(
                        RegistroSincronizacion(
                            id=run.id,
                            conexion_id=sub.id,
                            tipo_disparo=run.tipo_disparo,
                            iniciado_at=run.iniciado_at,
                            finalizado_at=datetime.now(UTC),
                            estado=SyncRunStatus.FAILED,
                            detalle_errores_json=json.dumps([str(stale_exc)], ensure_ascii=False),
                            assisgo_operation_id=assisgo_operation_id,
                        )
                    )
                    if run.id is not None:
                        uow.sync_repo.clear_sync_run_response_payload(run.id)
                    uow.commit()
            except Exception as db_exc:
                logger.warning(
                    "No se pudo cerrar corrida Sync #%s tras conflicto stale: %s", run.id, db_exc
                )
            raise
        except Exception as exc:
            safe_msg = str(exc)
            if secret_url:
                safe_msg = safe_msg.replace(secret_url, sub.url_masked or "https://••••.ics")
            return self._record_failure(sub, run, safe_msg)
        finally:
            with self._active_run_lock:
                if self._active_run_id == run.id:
                    self._active_run_id = None

    def _apply_fetched_response(
        self,
        *,
        sub: SuscripcionCalendario,
        run: RegistroSincronizacion,
        fetched: IcsFetchResult,
        trigger: str,
        timezone_name: str,
        clean_idem: str | None,
        assisgo_operation_id: int | None,
        pre_commit_guard: Callable[[UnitOfWorkPort], None] | None,
        record_audit_in_tx: bool,
        pre_state: dict[str, object] | None,
    ) -> SyncSubscriptionResult:
        assert sub.id is not None and run.id is not None
        now_utc = datetime.now(UTC)

        if fetched.not_modified:
            with self._uow_factory() as uow:
                if assisgo_operation_id is not None:
                    uow.assisgo_repo.acquire_operation_write_lock(assisgo_operation_id)
                if pre_commit_guard is not None:
                    with uow.shared_scope():
                        pre_commit_guard(uow)
                updated_sub = uow.sync_repo.update_subscription(
                    SuscripcionCalendario(
                        id=sub.id,
                        usuario_id=sub.usuario_id,
                        proveedor=sub.proveedor,
                        nombre=sub.nombre,
                        keyring_ref_id=sub.keyring_ref_id,
                        url_masked=sub.url_masked,
                        color_hex=sub.color_hex,
                        habilitada=sub.habilitada,
                        estado=(
                            SyncConnectionStatus.ACTIVA
                            if sub.habilitada
                            else SyncConnectionStatus.PAUSADA
                        ),
                        etag_http=fetched.etag or sub.etag_http,
                        last_modified_http=fetched.last_modified or sub.last_modified_http,
                        last_error="",
                        last_sync_at=now_utc,
                    )
                )
                finished_run = uow.sync_repo.update_sync_run(
                    RegistroSincronizacion(
                        id=run.id,
                        conexion_id=sub.id,
                        tipo_disparo=trigger,
                        iniciado_at=run.iniciado_at,
                        finalizado_at=now_utc,
                        estado=SyncRunStatus.NOT_MODIFIED,
                        idempotency_key=clean_idem,
                        assisgo_operation_id=assisgo_operation_id,
                    )
                )
                uow.sync_repo.clear_sync_run_response_payload(run.id)
                if (
                    record_audit_in_tx
                    and assisgo_operation_id is not None
                    and clean_idem
                    and uow.assisgo_repo.get_execution_audit(assisgo_operation_id) is None
                ):
                    uow.assisgo_repo.record_execution_audit(
                        OperacionAsistenteAuditoria(
                            id=None,
                            operacion_id=assisgo_operation_id,
                            idempotency_key=clean_idem,
                            tool_name="prepare_calendar_sync",
                            entidad_tipo="sincronizacion",
                            entidad_id=finished_run.id,
                            pre_state=dict(pre_state or {}),
                            post_state={
                                "sync_run_ids": [finished_run.id] if finished_run.id else [],
                                "subscription_ids": [sub.id],
                                "status": SyncRunStatus.NOT_MODIFIED.value,
                                "not_modified": True,
                            },
                            executed_at=now_utc,
                        )
                    )
                uow.commit()
            self._event_bus.publish(
                DomainEvent(
                    name=SYNC_COMPLETED_EVENT,
                    payload={
                        "subscription_id": sub.id,
                        "estado": SyncRunStatus.NOT_MODIFIED.value,
                    },
                )
            )
            return SyncSubscriptionResult(
                subscription=updated_sub,
                run=finished_run,
                not_modified=True,
                events_changed=False,
            )

        outcome = self._parser.parse_ics_bytes_detailed(
            fetched.raw_bytes,
            source_name=f"{sub.nombre}.ics",
            timezone_name=timezone_name,
        )

        with self._uow_factory() as uow:
            if assisgo_operation_id is not None:
                uow.assisgo_repo.acquire_operation_write_lock(assisgo_operation_id)
            if pre_commit_guard is not None:
                with uow.shared_scope():
                    pre_commit_guard(uow)
            created, updated, deleted = uow.calendar_repo.upsert_subscription_events(
                sub.id,
                outcome.events,
                color_hex=sub.color_hex,
                usuario_id=sub.usuario_id,
            )
            rejected_cnt = len(outcome.rejected_details)
            skipped = max(
                0, len([e for e in outcome.events if not e.is_cancelled]) - created - updated
            )
            run_status = SyncRunStatus.PARTIAL if rejected_cnt > 0 else SyncRunStatus.SUCCESS
            updated_sub = uow.sync_repo.update_subscription(
                SuscripcionCalendario(
                    id=sub.id,
                    usuario_id=sub.usuario_id,
                    proveedor=sub.proveedor,
                    nombre=sub.nombre,
                    keyring_ref_id=sub.keyring_ref_id,
                    url_masked=sub.url_masked,
                    color_hex=sub.color_hex,
                    habilitada=sub.habilitada,
                    estado=(
                        SyncConnectionStatus.ACTIVA
                        if sub.habilitada
                        else SyncConnectionStatus.PAUSADA
                    ),
                    etag_http=fetched.etag,
                    last_modified_http=fetched.last_modified,
                    last_error="",
                    last_sync_at=now_utc,
                )
            )
            finished_run = uow.sync_repo.update_sync_run(
                RegistroSincronizacion(
                    id=run.id,
                    conexion_id=sub.id,
                    tipo_disparo=trigger,
                    iniciado_at=run.iniciado_at,
                    finalizado_at=now_utc,
                    estado=run_status,
                    creados=created,
                    actualizados=updated,
                    eliminados=deleted,
                    rechazados=rejected_cnt,
                    omitidos=skipped,
                    detalle_errores_json=json.dumps(
                        outcome.rejected_details[:30], ensure_ascii=False
                    ),
                    idempotency_key=clean_idem,
                    assisgo_operation_id=assisgo_operation_id,
                )
            )
            uow.sync_repo.clear_sync_run_response_payload(run.id)
            if (
                record_audit_in_tx
                and assisgo_operation_id is not None
                and clean_idem
                and uow.assisgo_repo.get_execution_audit(assisgo_operation_id) is None
            ):
                uow.assisgo_repo.record_execution_audit(
                    OperacionAsistenteAuditoria(
                        id=None,
                        operacion_id=assisgo_operation_id,
                        idempotency_key=clean_idem,
                        tool_name="prepare_calendar_sync",
                        entidad_tipo="sincronizacion",
                        entidad_id=finished_run.id,
                        pre_state=dict(pre_state or {}),
                        post_state={
                            "sync_run_ids": [finished_run.id] if finished_run.id else [],
                            "subscription_ids": [sub.id],
                            "status": run_status.value,
                            "created": created,
                            "updated": updated,
                            "deleted": deleted,
                        },
                        executed_at=now_utc,
                    )
                )
            uow.commit()

        changed = (created + updated + deleted) > 0
        self._event_bus.publish(
            DomainEvent(
                name=SYNC_COMPLETED_EVENT,
                payload={
                    "subscription_id": sub.id,
                    "estado": run_status.value,
                    "creados": created,
                    "actualizados": updated,
                    "eliminados": deleted,
                },
            )
        )
        if changed:
            self._event_bus.publish(
                DomainEvent(
                    name=CALENDAR_UPDATED_EVENT,
                    payload={"action": "sync_inbound", "subscription_id": sub.id},
                )
            )

        return SyncSubscriptionResult(
            subscription=updated_sub,
            run=finished_run,
            not_modified=False,
            events_changed=changed,
            errors=tuple(outcome.rejected_details),
        )

    def _record_failure(
        self,
        sub: SuscripcionCalendario,
        run: RegistroSincronizacion,
        error_message: str,
    ) -> SyncSubscriptionResult:
        now_utc = datetime.now(UTC)
        assert sub.id is not None and run.id is not None
        try:
            with self._uow_factory() as uow:
                updated_sub = uow.sync_repo.set_subscription_status(
                    sub.id,
                    SyncConnectionStatus.ERROR,
                    last_error=error_message,
                )
                finished_run = uow.sync_repo.update_sync_run(
                    RegistroSincronizacion(
                        id=run.id,
                        conexion_id=sub.id,
                        tipo_disparo=run.tipo_disparo,
                        iniciado_at=run.iniciado_at,
                        finalizado_at=now_utc,
                        estado=SyncRunStatus.FAILED,
                        detalle_errores_json=json.dumps([error_message], ensure_ascii=False),
                        idempotency_key=run.idempotency_key,
                        assisgo_operation_id=run.assisgo_operation_id,
                    )
                )
                uow.commit()
        except Exception as db_exc:
            logger.error(
                "No se pudo persistir el fallo de la corrida Sync #%s (se recuperará al reiniciar): %s",
                run.id,
                db_exc,
            )
            updated_sub = sub
            finished_run = RegistroSincronizacion(
                id=run.id,
                conexion_id=sub.id,
                tipo_disparo=run.tipo_disparo,
                iniciado_at=run.iniciado_at,
                finalizado_at=now_utc,
                estado=SyncRunStatus.FAILED,
                detalle_errores_json=json.dumps([error_message], ensure_ascii=False),
                idempotency_key=run.idempotency_key,
                assisgo_operation_id=run.assisgo_operation_id,
            )
        self._event_bus.publish(
            DomainEvent(
                name=SYNC_COMPLETED_EVENT,
                payload={"subscription_id": sub.id, "estado": SyncRunStatus.FAILED.value},
            )
        )
        return SyncSubscriptionResult(
            subscription=updated_sub,
            run=finished_run,
            not_modified=False,
            events_changed=False,
            errors=(error_message,),
        )
