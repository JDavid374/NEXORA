"""Caso de uso: confirmacion atomica con verificacion anti-stale y rechazo de operaciones AssisGo."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime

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
from nexora.domain.exceptions.errors import DomainValidationError, NexoraError, PersistenceError

ASSISGO_OPERATION_CONFIRMED_EVENT = "assisgo.operation_confirmed"
ASSISGO_OPERATION_REJECTED_EVENT = "assisgo.operation_rejected"


class ConfirmAssistantOpUseCase:
    """Ejecuta mutaciones de AssisGo solo tras confirmacion explicita y validacion anti-stale."""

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

    def confirm(self, cmd: ConfirmAssisGoOperationCommand) -> ConfirmAssisGoOperationResult:
        now_utc = (
            cmd.reference_now.astimezone(UTC)
            if cmd.reference_now is not None
            else datetime.now(UTC)
        )

        with self._uow_factory() as uow:
            op = uow.assisgo_repo.get_operation(cmd.operation_id)
            if op is None:
                raise PersistenceError(f"Operación #{cmd.operation_id} no encontrada.")
            if op.tipo_permiso != AssisGoToolPermission.WRITE:
                raise DomainValidationError("Solo las operaciones de escritura requieren confirmación.")
            if op.estado != AssisGoOperationStatus.PENDING_CONFIRMATION:
                return ConfirmAssisGoOperationResult(
                    operation=op,
                    executed=False,
                    stale_or_expired=(op.estado == AssisGoOperationStatus.EXPIRED_STALE),
                    summary_message=f"La operación ya fue procesada (estado actual: {op.estado.value}).",
                    result_payload=dict(op.resultado),
                )

        # 1. Validacion de TTL (expiracion temporal)
        if op.is_expired(now_utc):
            return self._mark_stale(
                op,
                "La propuesta expiró por tiempo de espera (TTL). Regenera el preview antes de confirmar.",
            )

        # 2. Validacion anti-stale: recalcular state_fingerprint y comparar contra el del preview
        current_fp = self._tool_registry.compute_state_fingerprint(
            op.tool_name,
            op.parametros,
            daily_load=cmd.daily_load,
            timezone_name=cmd.timezone_name,
        )
        if op.state_fingerprint and current_fp != op.state_fingerprint:
            return self._mark_stale(
                op,
                "Los datos subyacentes cambiaron desde que se generó esta propuesta. "
                "Por seguridad no se aplicó ningún cambio; regenera el preview para continuar.",
            )

        # 3. Validacion especifica de simulaciones no aplicables
        if op.tool_name == "prepare_schedule_simulation" and op.preview.get("applicable") is False:
            with self._uow_factory() as uow:
                op.estado = AssisGoOperationStatus.FAILED
                op.resultado = {
                    "ok": False,
                    "error": "El escenario simulado no es aplicable (conflictos o fecha inválida).",
                }
                saved = uow.assisgo_repo.update_operation(op)
                uow.commit()
            return ConfirmAssisGoOperationResult(
                operation=saved,
                executed=False,
                stale_or_expired=False,
                summary_message="El escenario simulado no es aplicable y no modificó datos.",
                result_payload=saved.resultado,
            )

        # 4. Ejecutar el caso de uso de escritura real en Application
        try:
            summary, payload = self._tool_registry.execute_confirmed_write(
                op.tool_name,
                op.parametros,
                daily_load=cmd.daily_load,
                margin_table=cmd.margin_table,
                timezone_name=cmd.timezone_name,
                reference_now=cmd.reference_now,
            )
        except NexoraError as exc:
            with self._uow_factory() as uow:
                op.estado = AssisGoOperationStatus.FAILED
                op.resultado = {"ok": False, "error": str(exc)}
                saved = uow.assisgo_repo.update_operation(op)
                uow.commit()
            return ConfirmAssisGoOperationResult(
                operation=saved,
                executed=False,
                stale_or_expired=False,
                summary_message=f"No se pudo completar la acción: {exc}",
                result_payload=saved.resultado,
            )

        with self._uow_factory() as uow:
            op.estado = AssisGoOperationStatus.CONFIRMED
            op.resultado = {"ok": True, "summary": summary, **payload}
            op.confirmado_at = now_utc
            saved = uow.assisgo_repo.update_operation(op)
            uow.commit()

        self._event_bus.publish(
            DomainEvent(
                name=ASSISGO_OPERATION_CONFIRMED_EVENT,
                payload={
                    "operation_id": saved.id,
                    "conversation_id": saved.conversacion_id,
                    "tool_name": saved.tool_name,
                },
            )
        )
        return ConfirmAssisGoOperationResult(
            operation=saved,
            executed=True,
            stale_or_expired=False,
            summary_message=summary,
            result_payload=saved.resultado,
        )

    def reject(self, operation_id: int) -> OperacionAsistente:
        """Rechaza una propuesta pendiente sin aplicar ninguna mutacion al dominio."""
        with self._uow_factory() as uow:
            op = uow.assisgo_repo.get_operation(operation_id)
            if op is None:
                raise PersistenceError(f"Operación #{operation_id} no encontrada.")
            if op.estado == AssisGoOperationStatus.PENDING_CONFIRMATION:
                op.estado = AssisGoOperationStatus.REJECTED
                op.resultado = {"ok": False, "rejected_by_user": True}
                op = uow.assisgo_repo.update_operation(op)
                uow.commit()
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
        """Regenera una tarjeta fresca (nuevo preview + fingerprint + TTL) tras EXPIRED_STALE."""
        with self._uow_factory() as uow:
            old_op = uow.assisgo_repo.get_operation(operation_id)
            if old_op is None:
                raise PersistenceError(f"Operación #{operation_id} no encontrada.")
        proposal = self._tool_registry.prepare_write_tool(
            old_op.tool_name,
            old_op.parametros,
            daily_load=daily_load,
            timezone_name=timezone_name,
            reference_now=reference_now,
        )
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
                )
            )
            uow.commit()
        return new_op

    def _mark_stale(
        self,
        op: OperacionAsistente,
        reason: str,
    ) -> ConfirmAssisGoOperationResult:
        with self._uow_factory() as uow:
            op.estado = AssisGoOperationStatus.EXPIRED_STALE
            op.resultado = {"ok": False, "stale_reason": reason}
            saved = uow.assisgo_repo.update_operation(op)
            uow.commit()
        return ConfirmAssisGoOperationResult(
            operation=saved,
            executed=False,
            stale_or_expired=True,
            summary_message=reason,
            result_payload=saved.resultado,
        )
