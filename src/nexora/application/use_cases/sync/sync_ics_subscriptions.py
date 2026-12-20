"""Caso de uso: sincronizacion idempotente de suscripciones iCalendar (.ics) sobre HTTPS."""

from __future__ import annotations

import json
import logging
import threading
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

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
from nexora.domain.entities.sync import (
    RegistroSincronizacion,
    SuscripcionCalendario,
)
from nexora.domain.enums.domain_enums import SyncConnectionStatus, SyncRunStatus
from nexora.domain.exceptions.errors import (
    DomainValidationError,
    PersistenceError,
    SecurityError,
)

logger = logging.getLogger("nexora.sync.subscriptions")

_ABANDONED_BOOT_MESSAGE = (
    "Sincronización interrumpida por cierre inesperado o pérdida de conexión antes de finalizar "
    "(recuperada automáticamente al reiniciar NEXORA)."
)
_ABANDONED_STALE_MESSAGE = (
    "Sincronización marcada como fallida tras quedar abandonada en estado 'running' "
    "superando el tiempo máximo esperado."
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
    ) -> list[RegistroSincronizacion]:
        """Recupera ejecuciones huerfanas en estado `running` sin afectar corridas activas ni historial.

        - Con `startup=True` (al iniciar la app, antes de activar timers/workers): recupera todas las
          corridas `running` heredadas de un cierre abrupto previo (excluyendo cualquier run activo
          si por alguna razon ya existiera en este proceso).
        - Con `startup=False` (en ejecucion): excluye siempre `self._active_run_id` y solo recupera
          corridas anteriores a `reference_now_utc - stale_after_seconds`.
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

        with self._uow_factory() as uow:
            recovered = uow.sync_repo.recover_abandoned_sync_runs(
                reason_message=reason,
                exclude_run_ids=exclude_ids,
                older_than_utc=older_than,
                finished_at_utc=now_utc,
            )
            if recovered:
                uow.commit()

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

    def sync_subscription(
        self,
        subscription_id: int,
        *,
        trigger: str = "manual",
        timezone_name: str = "America/Bogota",
        force_full: bool = False,
    ) -> SyncSubscriptionResult:
        if not self._run_lock.acquire(blocking=False):
            raise DomainValidationError("Ya hay una sincronización en curso. Espera un momento.")
        try:
            return self._sync_single_locked(
                int(subscription_id),
                trigger=trigger,
                timezone_name=timezone_name,
                force_full=force_full,
            )
        finally:
            self._run_lock.release()

    def sync_all_active(
        self,
        *,
        trigger: str = "manual",
        timezone_name: str = "America/Bogota",
        force_full: bool = False,
    ) -> SyncAllSubscriptionsResult:
        if not self._run_lock.acquire(blocking=False):
            raise DomainValidationError("Ya hay una sincronización en curso. Espera un momento.")
        try:
            with self._uow_factory() as uow:
                active_subs = [s for s in uow.sync_repo.list_subscriptions() if s.habilitada and s.id]

            results: list[SyncSubscriptionResult] = []
            tot_c = tot_u = tot_d = tot_nm = tot_err = 0
            for sub in active_subs:
                assert sub.id is not None
                res = self._sync_single_locked(
                    sub.id,
                    trigger=trigger,
                    timezone_name=timezone_name,
                    force_full=force_full,
                )
                results.append(res)
                tot_c += res.run.creados
                tot_u += res.run.actualizados
                tot_d += res.run.eliminados
                if res.not_modified:
                    tot_nm += 1
                if res.run.estado == SyncRunStatus.FAILED:
                    tot_err += 1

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
    ) -> SyncSubscriptionResult:
        started_utc = datetime.now(UTC)
        with self._uow_factory() as uow:
            sub = uow.sync_repo.get_subscription(subscription_id)
            if sub is None or sub.id is None:
                raise PersistenceError(f"Suscripción #{subscription_id} no encontrada.")
            run = uow.sync_repo.create_sync_run(
                RegistroSincronizacion(
                    id=None,
                    conexion_id=sub.id,
                    tipo_disparo=trigger,
                    iniciado_at=started_utc,
                    estado=SyncRunStatus.RUNNING,
                )
            )
            uow.commit()

        assert sub.id is not None and run.id is not None
        with self._active_run_lock:
            self._active_run_id = run.id
        secret_url: str | None = None
        try:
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

            now_utc = datetime.now(UTC)
            if fetched.not_modified:
                with self._uow_factory() as uow:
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
                            iniciado_at=started_utc,
                            finalizado_at=now_utc,
                            estado=SyncRunStatus.NOT_MODIFIED,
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
                        iniciado_at=started_utc,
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
                    )
                )
                uow.commit()
        except Exception as exc:
            safe_msg = str(exc)
            if secret_url:
                safe_msg = safe_msg.replace(secret_url, sub.url_masked or "https://••••.ics")
            return self._record_failure(sub, run, safe_msg)
        finally:
            with self._active_run_lock:
                if self._active_run_id == run.id:
                    self._active_run_id = None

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
