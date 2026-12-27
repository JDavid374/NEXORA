"""Caso de uso: confirmacion atomica, transaccional e idempotente (Auditoria 5 Ronda 3)."""

from __future__ import annotations

import logging
import secrets
import threading
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta

from nexora.application.dto.assisgo_dto import (
    ConfirmAssisGoOperationCommand,
    ConfirmAssisGoOperationResult,
)
from nexora.application.dto.calendar_dto import DailyLoadSettingsSnapshot
from nexora.application.ports.unit_of_work import UnitOfWorkPort
from nexora.application.services.assisgo_tool_registry import AssisGoToolRegistry
from nexora.application.services.event_bus import DomainEvent, EventBus
from nexora.domain.entities.assisgo import OperacionAsistente
from nexora.domain.enums.domain_enums import (
    AssisGoOperationStatus,
    AssisGoToolPermission,
)
from nexora.domain.exceptions.errors import (
    DomainValidationError,
    NexoraError,
    PersistenceError,
    StaleOperationError,
)

logger = logging.getLogger("nexora.assisgo.confirm")

ASSISGO_OPERATION_CONFIRMED_EVENT = "assisgo.operation_confirmed"
ASSISGO_OPERATION_REJECTED_EVENT = "assisgo.operation_rejected"

# Herramientas con efecto externo de red que no pueden retener el lock SQLite durante I/O HTTPS:
# usan 2 fases + verificacion optimista `pre_commit_guard` + idempotencia en Sync + recibo transaccional.
_EXTERNAL_IO_WRITE_TOOLS: frozenset[str] = frozenset({"prepare_calendar_sync"})


def _extract_anchor_date(op: OperacionAsistente) -> date | None:
    raw = op.preview.get("fingerprint_anchor_date")
    if isinstance(raw, str) and len(raw) >= 10:
        try:
            return date.fromisoformat(raw[:10])
        except ValueError:
            return None
    return None


class ConfirmAssistantOpUseCase:
    """Ejecuta mutaciones de AssisGo con atomicidad transaccional, idempotencia de extremo a extremo y auditoria inequivoca.

    Garantias (Auditoria 5 — Ronda 3):
    - H-01: Toda mutacion confirmada escribe un recibo transaccional en `operaciones_asistente_auditoria`
      vinculado a `(operacion_id, idempotency_key)` dentro de la misma transaccion que la mutacion.
      `recover_interrupted_operations()` exige dicho recibo inequivoco + postcondicion de la entidad;
      cambios externos equivalentes jamas confirman una operacion interrumpida.
    - H-02: `idempotency_key` se verifica en `operaciones_asistente`, `operaciones_asistente_auditoria`
      y se propaga hasta el limite de efecto real (incluyendo `SyncIcsSubscriptionsUseCase` y
      `registros_sincronizacion.idempotency_key` para evitar duplicar peticiones HTTPS externas).
    - H-03: Para las 10 herramientas locales de BD, la validacion anti-stale, el claim condicional SQL
      con TTL, la mutacion real del dominio (via `uow.shared_scope()`), el recibo transaccional y el
      estado `confirmed` se ejecutan en UNA SOLA transaccion SQLite con bloqueo WAL de escritura
      (cero ventana entre claim y mutacion). Para `prepare_calendar_sync` (I/O HTTPS externo), un
      `pre_commit_guard` optimista revalida la huella bajo bloqueo SQLite antes de aplicar cambios.
    """

    def __init__(
        self,
        *,
        uow_factory: Callable[[], UnitOfWorkPort],
        tool_registry: AssisGoToolRegistry,
        event_bus: EventBus,
    ) -> None:
        self._uow_factory = uow_factory
        self._tool_registry = tool_registry
        self._event_bus = event_bus
        self._in_flight_lock = threading.Lock()
        self._in_flight_op_ids: set[int] = set()

    def confirm(self, cmd: ConfirmAssisGoOperationCommand) -> ConfirmAssisGoOperationResult:
        now_utc = (
            cmd.reference_now.astimezone(UTC)
            if cmd.reference_now is not None
            else datetime.now(UTC)
        )
        explicit_idem_key = (cmd.idempotency_key or "").strip() or None

        # Fase 1: Abrir transaccion con bloqueo de escritura SQLite WAL
        with self._uow_factory() as uow:
            op = uow.assisgo_repo.acquire_operation_write_lock(cmd.operation_id)
            if op is None:
                raise PersistenceError(f"Operación #{cmd.operation_id} no encontrada.")
            if op.tipo_permiso != AssisGoToolPermission.WRITE:
                raise DomainValidationError(
                    "Solo las operaciones de escritura requieren confirmación."
                )

            # 1.a Deduplicacion real de extremo a extremo por idempotency_key (H-02)
            effective_idem_key = explicit_idem_key or (op.idempotency_key or "").strip()
            if effective_idem_key:
                existing_audit = uow.assisgo_repo.get_execution_audit_by_idempotency_key(
                    effective_idem_key
                )
                if existing_audit is not None:
                    audited_op = (
                        uow.assisgo_repo.get_operation(existing_audit.operacion_id) or op
                    )
                    uow.rollback()
                    return ConfirmAssisGoOperationResult(
                        operation=audited_op,
                        executed=False,
                        stale_or_expired=False,
                        summary_message=(
                            "Solicitud deduplicada por recibo de idempotencia: "
                            f"la mutación de la operación #{audited_op.id} ya fue aplicada."
                        ),
                        result_payload=dict(audited_op.resultado or existing_audit.post_state),
                        idempotent_replay=True,
                    )

                existing_by_key = uow.assisgo_repo.get_operation_by_idempotency_key(
                    effective_idem_key
                )
                if existing_by_key is not None and existing_by_key.estado in (
                    AssisGoOperationStatus.CONFIRMED,
                    AssisGoOperationStatus.EXECUTING,
                ):
                    uow.rollback()
                    return ConfirmAssisGoOperationResult(
                        operation=existing_by_key,
                        executed=False,
                        stale_or_expired=False,
                        summary_message=(
                            "Solicitud deduplicada por clave de idempotencia: "
                            f"la operación #{existing_by_key.id} ya se encuentra en estado "
                            f"'{existing_by_key.estado.value}'."
                        ),
                        result_payload=dict(existing_by_key.resultado),
                        idempotent_replay=True,
                    )
                if existing_by_key is not None and existing_by_key.id != op.id:
                    uow.rollback()
                    raise DomainValidationError(
                        f"La clave de idempotencia '{effective_idem_key}' ya pertenece "
                        f"a la operación #{existing_by_key.id} ({existing_by_key.estado.value})."
                    )

            if op.estado != AssisGoOperationStatus.PENDING_CONFIRMATION:
                uow.rollback()
                return ConfirmAssisGoOperationResult(
                    operation=op,
                    executed=False,
                    stale_or_expired=(op.estado == AssisGoOperationStatus.EXPIRED_STALE),
                    summary_message=(
                        "La operación ya está en ejecución."
                        if op.estado == AssisGoOperationStatus.EXECUTING
                        else f"La operación ya fue procesada (estado actual: {op.estado.value})."
                    ),
                    result_payload=dict(op.resultado),
                    idempotent_replay=(op.estado == AssisGoOperationStatus.CONFIRMED),
                )

            # 1.b Rechazo seguro de fingerprint vacio
            if not op.state_fingerprint or not op.state_fingerprint.strip():
                saved_stale = self._mark_stale_in_uow(
                    uow,
                    op,
                    "La propuesta carece de huella de verificación anti-stale (fingerprint vacío). "
                    "Por seguridad fue rechazada; regenera el preview.",
                )
                return ConfirmAssisGoOperationResult(
                    operation=saved_stale,
                    executed=False,
                    stale_or_expired=True,
                    summary_message=str(saved_stale.resultado.get("stale_reason") or ""),
                    result_payload=saved_stale.resultado,
                )

            # 1.c Validacion de TTL (complementada por predicado SQL `expires_at >= :now_utc`)
            if op.is_expired(now_utc):
                saved_exp = self._mark_stale_in_uow(
                    uow,
                    op,
                    "La propuesta expiró por tiempo de espera (TTL). Regenera el preview antes de confirmar.",
                )
                return ConfirmAssisGoOperationResult(
                    operation=saved_exp,
                    executed=False,
                    stale_or_expired=True,
                    summary_message=str(saved_exp.resultado.get("stale_reason") or ""),
                    result_payload=saved_exp.resultado,
                )

            # 1.d Recalcular huella anti-stale DENTRO de la transaccion con bloqueo WAL (H-03)
            anchor_date = _extract_anchor_date(op)
            with uow.shared_scope():
                current_fp = self._tool_registry.compute_state_fingerprint(
                    op.tool_name,
                    op.parametros,
                    daily_load=cmd.daily_load,
                    timezone_name=cmd.timezone_name,
                    anchor_date=anchor_date,
                )
            if not current_fp or current_fp != op.state_fingerprint:
                saved_changed = self._mark_stale_in_uow(
                    uow,
                    op,
                    "Los datos subyacentes cambiaron desde que se generó esta propuesta. "
                    "Por seguridad no se aplicó ningún cambio; regenera el preview para continuar.",
                )
                return ConfirmAssisGoOperationResult(
                    operation=saved_changed,
                    executed=False,
                    stale_or_expired=True,
                    summary_message=str(saved_changed.resultado.get("stale_reason") or ""),
                    result_payload=saved_changed.resultado,
                )

            # 1.e Validacion de simulaciones no aplicables antes de reclamar
            if (
                op.tool_name == "prepare_schedule_simulation"
                and op.preview.get("applicable") is False
            ):
                op.estado = AssisGoOperationStatus.FAILED
                op.resultado = {
                    "ok": False,
                    "error": "El escenario simulado no es aplicable (conflictos o fecha inválida).",
                }
                saved_na = uow.assisgo_repo.update_operation(op)
                uow.commit()
                return ConfirmAssisGoOperationResult(
                    operation=saved_na,
                    executed=False,
                    stale_or_expired=False,
                    summary_message="El escenario simulado no es aplicable y no modificó datos.",
                    result_payload=saved_na.resultado,
                )

            # 1.f Transicion condicional SQLite con fingerprint + TTL SQL + idempotency_key
            claimed = uow.assisgo_repo.claim_operation_for_execution(
                cmd.operation_id,
                expected_fingerprint=current_fp,
                now_utc=now_utc,
                override_idempotency_key=explicit_idem_key,
            )
            if claimed is None:
                latest = uow.assisgo_repo.get_operation(cmd.operation_id) or op
                if (
                    latest.estado == AssisGoOperationStatus.PENDING_CONFIRMATION
                    and latest.is_expired(now_utc)
                ):
                    saved_sql_exp = self._mark_stale_in_uow(
                        uow,
                        latest,
                        "La propuesta expiró antes de la reclamación SQL (TTL). Regenera el preview.",
                    )
                    return ConfirmAssisGoOperationResult(
                        operation=saved_sql_exp,
                        executed=False,
                        stale_or_expired=True,
                        summary_message=str(saved_sql_exp.resultado.get("stale_reason") or ""),
                        result_payload=saved_sql_exp.resultado,
                    )
                uow.rollback()
                return ConfirmAssisGoOperationResult(
                    operation=latest,
                    executed=False,
                    stale_or_expired=(latest.estado == AssisGoOperationStatus.EXPIRED_STALE),
                    summary_message=(
                        "La operación no pudo reclamarse (ya procesada, expirada o modificada; "
                        f"estado actual: {latest.estado.value})."
                    ),
                    result_payload=dict(latest.resultado),
                )

            assert claimed.id is not None
            is_external_io = claimed.tool_name in _EXTERNAL_IO_WRITE_TOOLS

            if not is_external_io:
                # H-03 (Herramientas locales de BD):
                # NO liberamos el lock WAL! Ejecutamos la mutacion real del dominio y el recibo
                # transaccional DENTRO DE ESTA MISMA TRANSACCION SQLite via `uow.shared_scope()`.
                with self._in_flight_lock:
                    self._in_flight_op_ids.add(claimed.id)
                try:
                    with uow.shared_scope():
                        summary, payload = self._tool_registry.execute_confirmed_write(
                            claimed.tool_name,
                            claimed.parametros,
                            daily_load=cmd.daily_load,
                            margin_table=cmd.margin_table,
                            timezone_name=cmd.timezone_name,
                            reference_now=cmd.reference_now,
                            operation_id=claimed.id,
                            idempotency_key=claimed.idempotency_key or effective_idem_key,
                            pre_state=dict(claimed.preview),
                        )
                    claimed.estado = AssisGoOperationStatus.CONFIRMED
                    claimed.resultado = {"ok": True, "summary": summary, **payload}
                    claimed.confirmado_at = now_utc
                    saved_ok = uow.assisgo_repo.update_operation(claimed)
                    uow.commit()
                except StaleOperationError as stale_exc:
                    saved_stale_err = self._mark_stale_in_uow(uow, claimed, str(stale_exc))
                    return ConfirmAssisGoOperationResult(
                        operation=saved_stale_err,
                        executed=False,
                        stale_or_expired=True,
                        summary_message=str(stale_exc),
                        result_payload=saved_stale_err.resultado,
                    )
                except NexoraError as exc:
                    claimed.estado = AssisGoOperationStatus.FAILED
                    claimed.resultado = {"ok": False, "error": str(exc)}
                    saved_err = uow.assisgo_repo.update_operation(claimed)
                    uow.commit()
                    return ConfirmAssisGoOperationResult(
                        operation=saved_err,
                        executed=False,
                        stale_or_expired=False,
                        summary_message=f"No se pudo completar la acción: {exc}",
                        result_payload=saved_err.resultado,
                    )
                finally:
                    with self._in_flight_lock:
                        self._in_flight_op_ids.discard(int(claimed.id))

                self._event_bus.publish(
                    DomainEvent(
                        name=ASSISGO_OPERATION_CONFIRMED_EVENT,
                        payload={
                            "operation_id": saved_ok.id,
                            "conversation_id": saved_ok.conversacion_id,
                            "tool_name": saved_ok.tool_name,
                        },
                    )
                )
                return ConfirmAssisGoOperationResult(
                    operation=saved_ok,
                    executed=not bool(payload.get("idempotent_replay", False)),
                    stale_or_expired=False,
                    summary_message=summary,
                    result_payload=saved_ok.resultado,
                    idempotent_replay=bool(payload.get("idempotent_replay", False)),
                )

            # Herramienta con efecto externo HTTPS (`prepare_calendar_sync`):
            # Confirmar el claim `executing` antes del I/O de red; el control optimista
            # `pre_commit_guard` revalida bajo lock SQLite antes de aplicar mutaciones en Sync.
            uow.commit()

        # Fase 2 (solo herramientas de I/O externo HTTPS)
        assert claimed.id is not None
        with self._in_flight_lock:
            self._in_flight_op_ids.add(claimed.id)

        def _optimistic_pre_commit_guard(_guard_uow: UnitOfWorkPort) -> None:
            fresh_fp = self._tool_registry.compute_state_fingerprint(
                claimed.tool_name,
                claimed.parametros,
                daily_load=cmd.daily_load,
                timezone_name=cmd.timezone_name,
                anchor_date=anchor_date,
            )
            if not fresh_fp or fresh_fp != current_fp:
                raise StaleOperationError(
                    "El estado de las suscripciones o eventos externos cambió después del reclamo "
                    "y antes de aplicar la sincronización. Operación rechazada sin sobrescribir cambios."
                )

        try:
            summary, payload = self._tool_registry.execute_confirmed_write(
                claimed.tool_name,
                claimed.parametros,
                daily_load=cmd.daily_load,
                margin_table=cmd.margin_table,
                timezone_name=cmd.timezone_name,
                reference_now=cmd.reference_now,
                operation_id=claimed.id,
                idempotency_key=claimed.idempotency_key or effective_idem_key,
                pre_state=dict(claimed.preview),
                pre_commit_guard=_optimistic_pre_commit_guard,
            )
        except StaleOperationError as stale_exc:
            try:
                with self._uow_factory() as uow:
                    saved_stale_ext = self._mark_stale_in_uow(uow, claimed, str(stale_exc))
                return ConfirmAssisGoOperationResult(
                    operation=saved_stale_ext,
                    executed=False,
                    stale_or_expired=True,
                    summary_message=str(stale_exc),
                    result_payload=saved_stale_ext.resultado,
                )
            finally:
                with self._in_flight_lock:
                    self._in_flight_op_ids.discard(int(claimed.id))
        except NexoraError as exc:
            try:
                with self._uow_factory() as uow:
                    claimed.estado = AssisGoOperationStatus.FAILED
                    claimed.resultado = {"ok": False, "error": str(exc)}
                    saved_err = uow.assisgo_repo.update_operation(claimed)
                    uow.commit()
                return ConfirmAssisGoOperationResult(
                    operation=saved_err,
                    executed=False,
                    stale_or_expired=False,
                    summary_message=f"No se pudo completar la acción: {exc}",
                    result_payload=saved_err.resultado,
                )
            finally:
                with self._in_flight_lock:
                    self._in_flight_op_ids.discard(int(claimed.id))
        except BaseException:
            with self._in_flight_lock:
                self._in_flight_op_ids.discard(int(claimed.id))
            raise

        # Fase 3 (I/O externo): registrar estado definitivo CONFIRMED
        try:
            with self._uow_factory() as uow:
                claimed.estado = AssisGoOperationStatus.CONFIRMED
                claimed.resultado = {"ok": True, "summary": summary, **payload}
                claimed.confirmado_at = now_utc
                saved_ok = uow.assisgo_repo.update_operation(claimed)
                uow.commit()
        finally:
            with self._in_flight_lock:
                self._in_flight_op_ids.discard(int(claimed.id))

        self._event_bus.publish(
            DomainEvent(
                name=ASSISGO_OPERATION_CONFIRMED_EVENT,
                payload={
                    "operation_id": saved_ok.id,
                    "conversation_id": saved_ok.conversacion_id,
                    "tool_name": saved_ok.tool_name,
                },
            )
        )
        return ConfirmAssisGoOperationResult(
            operation=saved_ok,
            executed=not bool(payload.get("idempotent_replay", False)),
            stale_or_expired=False,
            summary_message=summary,
            result_payload=saved_ok.resultado,
            idempotent_replay=bool(payload.get("idempotent_replay", False)),
        )

    def recover_interrupted_operations(
        self,
        *,
        daily_load: DailyLoadSettingsSnapshot | None = None,
        timezone_name: str = "America/Bogota",
        startup: bool = False,
        stale_after_seconds: int = 120,
        reference_now_utc: datetime | None = None,
    ) -> list[OperacionAsistente]:
        """Recupera operaciones en `executing` exigiendo correlacion transaccional inequivoca (H-01).

        - Solo marca `confirmed` cuando `verify_write_postcondition()` verifica un recibo
          transaccional en `operaciones_asistente_auditoria` vinculado a `op.id` y su
          postcondicion especifica en el dominio.
        - Si no existe evidencia inequivoca (o un actor externo produjo un estado equivalente),
          marca `failed` (con `applied=False` o `uncertain=True`) y jamas re-ejecuta automaticamente.
        """
        _ = daily_load
        now_utc = reference_now_utc or datetime.now(UTC)
        with self._in_flight_lock:
            active_ids = tuple(self._in_flight_op_ids)
        cutoff = (
            None
            if startup
            else now_utc - timedelta(seconds=max(1, int(stale_after_seconds)))
        )

        with self._uow_factory() as uow:
            orphans = uow.assisgo_repo.list_executing_operations(
                exclude_operation_ids=active_ids,
                older_than_utc=cutoff,
            )

        if not orphans:
            return []

        recovered: list[OperacionAsistente] = []
        for op in orphans:
            verified: bool | None = None
            reason = "No se pudo verificar el resultado de la operación interrumpida."
            try:
                verified, reason = self._tool_registry.verify_write_postcondition(
                    op.tool_name,
                    op.parametros,
                    operation_id=op.id,
                    idempotency_key=op.idempotency_key,
                    preview=op.preview,
                    claimed_at_utc=op.claimed_at,
                    timezone_name=timezone_name,
                )
            except Exception as exc:
                logger.warning("Error verificando postcondición al recuperar op #%s: %s", op.id, exc)
                verified = None
                reason = f"Error durante verificación de postcondición: {exc}"

            with self._uow_factory() as uow:
                fresh = uow.assisgo_repo.acquire_operation_write_lock(int(op.id or -1))
                if fresh is None or fresh.estado != AssisGoOperationStatus.EXECUTING:
                    uow.rollback()
                    continue
                if verified is True:
                    fresh.estado = AssisGoOperationStatus.CONFIRMED
                    fresh.confirmado_at = now_utc
                    fresh.resultado = {
                        "ok": True,
                        "recovered_after_interruption": True,
                        "verification_detail": reason,
                        "summary": (
                            "Operación verificada inequívocamente como aplicada antes de la interrupción "
                            f"({reason})."
                        ),
                    }
                elif verified is False:
                    fresh.estado = AssisGoOperationStatus.FAILED
                    fresh.resultado = {
                        "ok": False,
                        "interrupted": True,
                        "applied": False,
                        "verification_detail": reason,
                        "error": (
                            f"Ejecución interrumpida sin aplicar el cambio ({reason}). "
                            "No se re-ejecutará automáticamente por seguridad."
                        ),
                    }
                else:
                    fresh.estado = AssisGoOperationStatus.FAILED
                    fresh.resultado = {
                        "ok": False,
                        "interrupted": True,
                        "uncertain": True,
                        "verification_detail": reason,
                        "error": (
                            f"Estado incierto tras interrupción ({reason}). No se marca como "
                            "confirmada ni se re-ejecutará automáticamente; verifica manualmente."
                        ),
                    }
                saved = uow.assisgo_repo.update_operation(fresh)
                uow.commit()
                recovered.append(saved)

        return recovered

    def reject(self, operation_id: int) -> OperacionAsistente:
        """Rechaza una propuesta pendiente bajo bloqueo SQLite sin aplicar mutaciones al dominio."""
        with self._uow_factory() as uow:
            op = uow.assisgo_repo.acquire_operation_write_lock(operation_id)
            if op is None:
                raise PersistenceError(f"Operación #{operation_id} no encontrada.")
            if op.estado == AssisGoOperationStatus.PENDING_CONFIRMATION:
                op.estado = AssisGoOperationStatus.REJECTED
                op.resultado = {"ok": False, "rejected_by_user": True}
                op = uow.assisgo_repo.update_operation(op)
                uow.commit()
            else:
                uow.rollback()
        self._event_bus.publish(
            DomainEvent(
                name=ASSISGO_OPERATION_REJECTED_EVENT,
                payload={"operation_id": op.id, "conversation_id": op.conversacion_id},
            )
        )
        return op

    def regenerate_preview(
        self,
        operation_id: int,
        *,
        daily_load: DailyLoadSettingsSnapshot,
        timezone_name: str,
        reference_now: datetime | None = None,
    ) -> OperacionAsistente:
        """Regenera una tarjeta fresca EXCLUSIVAMENTE para operaciones de escritura `expired_stale`."""
        with self._uow_factory() as uow:
            old_op = uow.assisgo_repo.get_operation(operation_id)
            if old_op is None:
                raise PersistenceError(f"Operación #{operation_id} no encontrada.")

        if old_op.tipo_permiso != AssisGoToolPermission.WRITE:
            raise DomainValidationError(
                "Solo las operaciones de escritura pueden regenerar una tarjeta de confirmación."
            )
        if old_op.estado != AssisGoOperationStatus.EXPIRED_STALE:
            raise DomainValidationError(
                f"No se puede regenerar la operación #{old_op.id} porque su estado es "
                f"'{old_op.estado.value}' (solo se permite regenerar operaciones 'expired_stale')."
            )

        self._tool_registry.validate_arguments(old_op.tool_name, old_op.parametros)

        proposal = self._tool_registry.prepare_write_tool(
            old_op.tool_name,
            old_op.parametros,
            daily_load=daily_load,
            timezone_name=timezone_name,
            reference_now=reference_now,
        )
        if not proposal.state_fingerprint.strip():
            raise DomainValidationError("No se pudo generar una huella anti-stale válida.")

        with self._uow_factory() as uow:
            new_op = uow.assisgo_repo.create_operation(
                OperacionAsistente(
                    id=None,
                    conversacion_id=old_op.conversacion_id,
                    mensaje_id=old_op.mensaje_id,
                    tool_name=proposal.tool_name,
                    tipo_permiso=AssisGoToolPermission.WRITE,
                    parametros=proposal.validated_params,
                    preview=proposal.preview,
                    state_fingerprint=proposal.state_fingerprint,
                    expires_at=proposal.expires_at,
                    estado=AssisGoOperationStatus.PENDING_CONFIRMATION,
                    idempotency_key=f"op_{secrets.token_hex(12)}",
                )
            )
            uow.commit()
        return new_op

    @staticmethod
    def _mark_stale_in_uow(
        uow: UnitOfWorkPort,
        op: OperacionAsistente,
        reason: str,
    ) -> OperacionAsistente:
        op.estado = AssisGoOperationStatus.EXPIRED_STALE
        op.resultado = {"ok": False, "stale_reason": reason}
        saved = uow.assisgo_repo.update_operation(op)
        uow.commit()
        return saved
