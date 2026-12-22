"""Repositorio SQLAlchemy para NEXORA AssisGo (conversaciones, mensajes y operaciones)."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from nexora.domain.entities.assisgo import (
    Conversacion,
    MensajeConversacion,
    OperacionAsistente,
)
from nexora.domain.enums.domain_enums import (
    AssisGoMessageRole,
    AssisGoOperationStatus,
    AssisGoToolPermission,
)
from nexora.domain.exceptions.errors import PersistenceError
from nexora.infrastructure.persistence.database.orm_models import (
    ConversacionORM,
    MensajeConversacionORM,
    OperacionAsistenteORM,
    UsuarioORM,
)


def _as_utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def _loads_dict(raw: str) -> dict[str, Any]:
    try:
        parsed = json.loads(raw or "{}")
        return parsed if isinstance(parsed, dict) else {}
    except Exception:
        return {}


class AssisGoRepository:
    """Persiste conversaciones, historial auditable y operaciones confirmables en SQLite."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def get_default_user_id(self) -> int:
        user = self._session.scalar(select(UsuarioORM).order_by(UsuarioORM.id.asc()).limit(1))
        if user is None:
            user = UsuarioORM(nombre="Estudiante NEXORA", zona_horaria="America/Bogota")
            self._session.add(user)
            self._session.flush()
        return int(user.id)

    @staticmethod
    def _to_conv(row: ConversacionORM) -> Conversacion:
        return Conversacion(
            id=int(row.id),
            usuario_id=int(row.usuario_id),
            titulo=row.titulo,
            contexto_modulo=row.contexto_modulo,
            resumen_comprimido=row.resumen_comprimido or "",
            tokens_acumulados=int(row.tokens_acumulados or 0),
            created_at=_as_utc(row.created_at) or datetime.now(UTC),
            updated_at=_as_utc(row.updated_at) or datetime.now(UTC),
        )

    @staticmethod
    def _to_msg(row: MensajeConversacionORM) -> MensajeConversacion:
        return MensajeConversacion(
            id=int(row.id),
            conversacion_id=int(row.conversacion_id),
            rol=AssisGoMessageRole(row.rol),
            contenido=row.contenido or "",
            tool_calls_json=row.tool_calls_json or "[]",
            tokens_in=int(row.tokens_in or 0),
            tokens_out=int(row.tokens_out or 0),
            proveedor=row.proveedor or "",
            modelo=row.modelo or "",
            created_at=_as_utc(row.created_at) or datetime.now(UTC),
        )

    @staticmethod
    def _to_op(row: OperacionAsistenteORM) -> OperacionAsistente:
        return OperacionAsistente(
            id=int(row.id),
            conversacion_id=int(row.conversacion_id),
            mensaje_id=int(row.mensaje_id) if row.mensaje_id is not None else None,
            tool_name=row.tool_name,
            tipo_permiso=AssisGoToolPermission(row.tipo_permiso),
            parametros=_loads_dict(row.parametros_json),
            preview=_loads_dict(row.preview_json),
            state_fingerprint=row.state_fingerprint or "",
            expires_at=_as_utc(row.expires_at),
            estado=AssisGoOperationStatus(row.estado),
            resultado=_loads_dict(row.resultado_json),
            confirmado_at=_as_utc(row.confirmado_at),
            created_at=_as_utc(row.created_at) or datetime.now(UTC),
        )

    def list_conversations(
        self,
        *,
        usuario_id: int | None = None,
        limit: int = 30,
    ) -> list[Conversacion]:
        uid = usuario_id if usuario_id is not None else self.get_default_user_id()
        stmt = (
            select(ConversacionORM)
            .where(ConversacionORM.usuario_id == uid)
            .order_by(ConversacionORM.updated_at.desc(), ConversacionORM.id.desc())
            .limit(max(1, int(limit)))
        )
        return [self._to_conv(r) for r in self._session.scalars(stmt).all()]

    def get_conversation(self, conversation_id: int) -> Conversacion | None:
        row = self._session.get(ConversacionORM, int(conversation_id))
        return self._to_conv(row) if row is not None else None

    def create_conversation(self, conversation: Conversacion) -> Conversacion:
        uid = conversation.usuario_id or self.get_default_user_id()
        now = datetime.now(UTC)
        row = ConversacionORM(
            usuario_id=uid,
            titulo=conversation.titulo[:220],
            contexto_modulo=conversation.contexto_modulo[:32] or "dashboard",
            resumen_comprimido=conversation.resumen_comprimido,
            tokens_acumulados=max(0, int(conversation.tokens_acumulados)),
            created_at=conversation.created_at or now,
            updated_at=conversation.updated_at or now,
        )
        self._session.add(row)
        self._session.flush()
        return self._to_conv(row)

    def update_conversation(self, conversation: Conversacion) -> Conversacion:
        if conversation.id is None:
            raise PersistenceError("No se puede actualizar una conversacion sin ID.")
        row = self._session.get(ConversacionORM, int(conversation.id))
        if row is None:
            raise PersistenceError(f"Conversacion #{conversation.id} no encontrada.")
        row.titulo = conversation.titulo[:220]
        row.contexto_modulo = conversation.contexto_modulo[:32] or "dashboard"
        row.resumen_comprimido = conversation.resumen_comprimido
        row.tokens_acumulados = max(0, int(conversation.tokens_acumulados))
        row.updated_at = datetime.now(UTC)
        self._session.flush()
        return self._to_conv(row)

    def delete_conversation(self, conversation_id: int) -> bool:
        row = self._session.get(ConversacionORM, int(conversation_id))
        if row is None:
            return False
        self._session.delete(row)
        self._session.flush()
        return True

    def add_message(self, message: MensajeConversacion) -> MensajeConversacion:
        conv = self._session.get(ConversacionORM, int(message.conversacion_id))
        if conv is None:
            raise PersistenceError(f"Conversacion #{message.conversacion_id} no encontrada.")
        now = datetime.now(UTC)
        row = MensajeConversacionORM(
            conversacion_id=int(message.conversacion_id),
            rol=message.rol.value,
            contenido=message.contenido,
            tool_calls_json=message.tool_calls_json or "[]",
            tokens_in=max(0, int(message.tokens_in)),
            tokens_out=max(0, int(message.tokens_out)),
            proveedor=message.proveedor[:48],
            modelo=message.modelo[:120],
            created_at=message.created_at or now,
        )
        self._session.add(row)
        conv.updated_at = now
        self._session.flush()
        return self._to_msg(row)

    def list_messages(
        self,
        conversation_id: int,
        *,
        include_tool_messages: bool = False,
        limit: int = 200,
    ) -> list[MensajeConversacion]:
        stmt = select(MensajeConversacionORM).where(
            MensajeConversacionORM.conversacion_id == int(conversation_id)
        )
        if not include_tool_messages:
            stmt = stmt.where(MensajeConversacionORM.rol != AssisGoMessageRole.TOOL.value)
        stmt = stmt.order_by(
            MensajeConversacionORM.created_at.asc(),
            MensajeConversacionORM.id.asc(),
        ).limit(max(1, int(limit)))
        return [self._to_msg(r) for r in self._session.scalars(stmt).all()]

    def create_operation(self, operation: OperacionAsistente) -> OperacionAsistente:
        row = OperacionAsistenteORM(
            conversacion_id=int(operation.conversacion_id),
            mensaje_id=int(operation.mensaje_id) if operation.mensaje_id is not None else None,
            tool_name=operation.tool_name[:64],
            tipo_permiso=operation.tipo_permiso.value,
            parametros_json=json.dumps(operation.parametros, ensure_ascii=False, default=str),
            preview_json=json.dumps(operation.preview, ensure_ascii=False, default=str),
            state_fingerprint=operation.state_fingerprint[:128],
            expires_at=operation.expires_at,
            estado=operation.estado.value,
            resultado_json=json.dumps(operation.resultado, ensure_ascii=False, default=str),
            confirmado_at=operation.confirmado_at,
            created_at=operation.created_at or datetime.now(UTC),
        )
        self._session.add(row)
        self._session.flush()
        return self._to_op(row)

    def get_operation(self, operation_id: int) -> OperacionAsistente | None:
        row = self._session.get(OperacionAsistenteORM, int(operation_id))
        return self._to_op(row) if row is not None else None

    def update_operation(self, operation: OperacionAsistente) -> OperacionAsistente:
        if operation.id is None:
            raise PersistenceError("No se puede actualizar una operacion sin ID.")
        row = self._session.get(OperacionAsistenteORM, int(operation.id))
        if row is None:
            raise PersistenceError(f"Operacion asistente #{operation.id} no encontrada.")
        row.mensaje_id = int(operation.mensaje_id) if operation.mensaje_id is not None else None
        row.preview_json = json.dumps(operation.preview, ensure_ascii=False, default=str)
        row.state_fingerprint = operation.state_fingerprint[:128]
        row.expires_at = operation.expires_at
        row.estado = operation.estado.value
        row.resultado_json = json.dumps(operation.resultado, ensure_ascii=False, default=str)
        row.confirmado_at = operation.confirmado_at
        self._session.flush()
        return self._to_op(row)

    def list_operations(
        self,
        conversation_id: int,
        *,
        only_pending: bool = False,
        limit: int = 100,
    ) -> list[OperacionAsistente]:
        stmt = select(OperacionAsistenteORM).where(
            OperacionAsistenteORM.conversacion_id == int(conversation_id)
        )
        if only_pending:
            stmt = stmt.where(
                OperacionAsistenteORM.estado == AssisGoOperationStatus.PENDING_CONFIRMATION.value
            )
        stmt = stmt.order_by(
            OperacionAsistenteORM.created_at.asc(),
            OperacionAsistenteORM.id.asc(),
        ).limit(max(1, int(limit)))
        return [self._to_op(r) for r in self._session.scalars(stmt).all()]
