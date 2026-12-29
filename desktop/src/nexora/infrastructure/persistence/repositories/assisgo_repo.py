"""Repositorio SQLAlchemy para NEXORA AssisGo (conversaciones, mensajes y operaciones)."""

from __future__ import annotations

import json
import secrets
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import or_, select, update
from sqlalchemy.orm import Session

from nexora.domain.entities.assisgo import (
    AssisGoMessageAttachmentRef,
    Conversacion,
    MensajeConversacion,
    OperacionAsistente,
    OperacionAsistenteAuditoria,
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
    OperacionAsistenteAuditoriaORM,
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


def _loads_attachments(raw: str) -> tuple[AssisGoMessageAttachmentRef, ...]:
    try:
        parsed = json.loads(raw or "[]")
    except Exception:
        return ()
    if not isinstance(parsed, list):
        return ()
    refs: list[AssisGoMessageAttachmentRef] = []
    for item in parsed:
        if not isinstance(item, dict):
            continue
        filename = str(item.get("filename") or "").strip()
        kind = str(item.get("kind") or "").strip()
        source_path = str(item.get("source_path") or "").strip()
        if not filename or kind not in {"document", "image_ocr", "audio_transcript"}:
            continue
        try:
            refs.append(
                AssisGoMessageAttachmentRef(
                    filename=filename,
                    kind=kind,
                    source_path=source_path,
                    mime_type=str(item.get("mime_type") or "").strip(),
                    sha256=str(item.get("sha256") or "").strip(),
                    size_bytes=max(0, int(item.get("size_bytes") or 0)),
                )
            )
        except Exception:
            continue
    return tuple(refs)


def _dumps_attachments(items: Sequence[AssisGoMessageAttachmentRef]) -> str:
    payload = [
        {
            "filename": a.filename,
            "kind": a.kind,
            "source_path": a.source_path,
            "mime_type": a.mime_type,
            "sha256": a.sha256,
            "size_bytes": max(0, int(a.size_bytes)),
        }
        for a in items
    ]
    return json.dumps(payload, ensure_ascii=False)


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
            adjuntos=_loads_attachments(getattr(row, "adjuntos_json", "[]") or "[]"),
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
            idempotency_key=row.idempotency_key or "",
            claimed_at=_as_utc(row.claimed_at),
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

    def get_message(
        self,
        conversation_id: int,
        message_id: int,
    ) -> MensajeConversacion | None:
        """Recupera un mensaje especifico verificando que pertenezca a la conversacion."""
        row = self._session.get(MensajeConversacionORM, int(message_id))
        if row is None or int(row.conversacion_id) != int(conversation_id):
            return None
        return self._to_msg(row)

    def delete_messages_from(
        self,
        conversation_id: int,
        from_message_id: int,
    ) -> int:
        """Elimina el mensaje indicado y todos los posteriores de la conversacion."""
        cid = int(conversation_id)
        mid = int(from_message_id)
        stmt = (
            select(MensajeConversacionORM)
            .where(
                MensajeConversacionORM.conversacion_id == cid,
                MensajeConversacionORM.id >= mid,
            )
            .order_by(MensajeConversacionORM.id.desc())
        )
        rows = list(self._session.scalars(stmt).all())
        if not rows:
            return 0
        deleted_ids = {int(r.id) for r in rows}
        op_stmt = select(OperacionAsistenteORM).where(
            OperacionAsistenteORM.conversacion_id == cid,
            OperacionAsistenteORM.mensaje_id.in_(deleted_ids),
        )
        for op_row in self._session.scalars(op_stmt).all():
            op_row.mensaje_id = None
        for msg_row in rows:
            self._session.delete(msg_row)
        self._session.flush()
        return len(rows)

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
            adjuntos_json=_dumps_attachments(message.adjuntos),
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
        """Recupera los ultimos `limit` mensajes en orden cronologico ascendente (Auditoría 5 H-04)."""
        stmt = select(MensajeConversacionORM).where(
            MensajeConversacionORM.conversacion_id == int(conversation_id)
        )
        if not include_tool_messages:
            stmt = stmt.where(MensajeConversacionORM.rol != AssisGoMessageRole.TOOL.value)
        stmt = stmt.order_by(
            MensajeConversacionORM.created_at.desc(),
            MensajeConversacionORM.id.desc(),
        ).limit(max(1, int(limit)))
        rows = list(self._session.scalars(stmt).all())
        rows.reverse()
        return [self._to_msg(r) for r in rows]

    def create_operation(self, operation: OperacionAsistente) -> OperacionAsistente:
        idem_key: str | None = operation.idempotency_key.strip() or None
        if idem_key is None and operation.tipo_permiso == AssisGoToolPermission.WRITE:
            idem_key = f"op_{secrets.token_hex(12)}"
        row = OperacionAsistenteORM(
            conversacion_id=int(operation.conversacion_id),
            mensaje_id=int(operation.mensaje_id) if operation.mensaje_id is not None else None,
            tool_name=operation.tool_name[:64],
            tipo_permiso=operation.tipo_permiso.value,
            parametros_json=json.dumps(operation.parametros, ensure_ascii=False, default=str),
            preview_json=json.dumps(operation.preview, ensure_ascii=False, default=str),
            state_fingerprint=operation.state_fingerprint[:128],
            expires_at=_as_utc(operation.expires_at),
            estado=operation.estado.value,
            resultado_json=json.dumps(operation.resultado, ensure_ascii=False, default=str),
            confirmado_at=_as_utc(operation.confirmado_at),
            created_at=_as_utc(operation.created_at) or datetime.now(UTC),
            idempotency_key=idem_key[:64] if idem_key else None,
            claimed_at=_as_utc(operation.claimed_at),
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
        row.expires_at = _as_utc(operation.expires_at)
        row.estado = operation.estado.value
        row.resultado_json = json.dumps(operation.resultado, ensure_ascii=False, default=str)
        row.confirmado_at = _as_utc(operation.confirmado_at)
        row.claimed_at = _as_utc(operation.claimed_at)
        self._session.flush()
        return self._to_op(row)

    def list_operations(
        self,
        conversation_id: int,
        *,
        only_pending: bool = False,
        limit: int = 100,
    ) -> list[OperacionAsistente]:
        """Recupera las ultimas `limit` operaciones en orden cronologico ascendente (Auditoría 5 H-04)."""
        stmt = select(OperacionAsistenteORM).where(
            OperacionAsistenteORM.conversacion_id == int(conversation_id)
        )
        if only_pending:
            stmt = stmt.where(
                OperacionAsistenteORM.estado == AssisGoOperationStatus.PENDING_CONFIRMATION.value
            )
        stmt = stmt.order_by(
            OperacionAsistenteORM.created_at.desc(),
            OperacionAsistenteORM.id.desc(),
        ).limit(max(1, int(limit)))
        rows = list(self._session.scalars(stmt).all())
        rows.reverse()
        return [self._to_op(r) for r in rows]

    def acquire_operation_write_lock(self, operation_id: int) -> OperacionAsistente | None:
        """Adquiere el bloqueo de escritura SQLite WAL sobre la BD antes de validar y reclamar (H-03).

        Al ejecutarse como primera sentencia del UoW, SQLite adquiere el lock RESERVED/IMMEDIATE
        a nivel de base de datos, impidiendo que Planner, Tasks, Calendar u otro proceso comitan
        cambios entre el calculo de la huella anti-stale y el UPDATE condicional de reclamacion.
        """
        stmt = (
            update(OperacionAsistenteORM)
            .where(OperacionAsistenteORM.id == int(operation_id))
            .values(claimed_at=OperacionAsistenteORM.claimed_at)
        )
        res = self._session.execute(stmt)
        if int(getattr(res, "rowcount", 0) or 0) != 1:
            return None
        self._session.expire_all()
        row = self._session.get(OperacionAsistenteORM, int(operation_id))
        return self._to_op(row) if row is not None else None

    def get_operation_by_idempotency_key(
        self,
        idempotency_key: str,
    ) -> OperacionAsistente | None:
        key = idempotency_key.strip()
        if not key:
            return None
        stmt = (
            select(OperacionAsistenteORM)
            .where(OperacionAsistenteORM.idempotency_key == key)
            .limit(1)
        )
        row = self._session.scalar(stmt)
        return self._to_op(row) if row is not None else None

    def claim_operation_for_execution(
        self,
        operation_id: int,
        *,
        expected_fingerprint: str,
        now_utc: datetime,
        override_idempotency_key: str | None = None,
    ) -> OperacionAsistente | None:
        """Reclama atomicamente una operacion `pending_confirmation` -> `executing` (H-01/H-02/H-03).

        Exige directamente en el WHERE SQL:
        - `tipo_permiso = 'write'` y `estado = 'pending_confirmation'`.
        - `state_fingerprint` no vacio y coincidente con la huella vigente recalculada bajo lock.
        - `expires_at IS NULL OR expires_at >= :now_utc` (verificacion TTL directa en SQL).
        """
        fp = expected_fingerprint.strip()
        if not fp:
            return None
        now_norm = _as_utc(now_utc) or datetime.now(UTC)
        values: dict[str, Any] = {
            "estado": AssisGoOperationStatus.EXECUTING.value,
            "claimed_at": now_norm,
        }
        if override_idempotency_key is not None and override_idempotency_key.strip():
            values["idempotency_key"] = override_idempotency_key.strip()[:64]

        stmt = (
            update(OperacionAsistenteORM)
            .where(
                OperacionAsistenteORM.id == int(operation_id),
                OperacionAsistenteORM.tipo_permiso == AssisGoToolPermission.WRITE.value,
                OperacionAsistenteORM.estado == AssisGoOperationStatus.PENDING_CONFIRMATION.value,
                OperacionAsistenteORM.state_fingerprint != "",
                OperacionAsistenteORM.state_fingerprint == fp,
                or_(
                    OperacionAsistenteORM.expires_at.is_(None),
                    OperacionAsistenteORM.expires_at >= now_norm,
                ),
            )
            .values(**values)
        )
        result = self._session.execute(stmt)
        if int(getattr(result, "rowcount", 0) or 0) != 1:
            return None
        self._session.flush()
        self._session.expire_all()
        row = self._session.get(OperacionAsistenteORM, int(operation_id))
        return self._to_op(row) if row is not None else None

    def list_executing_operations(
        self,
        *,
        exclude_operation_ids: Sequence[int] = (),
        older_than_utc: datetime | None = None,
    ) -> list[OperacionAsistente]:
        """Lista operaciones en estado `executing` para recuperacion segura tras interrupcion."""
        stmt = select(OperacionAsistenteORM).where(
            OperacionAsistenteORM.estado == AssisGoOperationStatus.EXECUTING.value
        )
        excluded = [int(i) for i in exclude_operation_ids]
        if excluded:
            stmt = stmt.where(OperacionAsistenteORM.id.notin_(excluded))
        if older_than_utc is not None:
            cutoff = _as_utc(older_than_utc) or datetime.now(UTC)
            stmt = stmt.where(
                OperacionAsistenteORM.claimed_at.is_not(None),
                OperacionAsistenteORM.claimed_at <= cutoff,
            )
        stmt = stmt.order_by(OperacionAsistenteORM.id.asc())
        return [self._to_op(r) for r in self._session.scalars(stmt).all()]

    @staticmethod
    def _to_audit(row: OperacionAsistenteAuditoriaORM) -> OperacionAsistenteAuditoria:
        return OperacionAsistenteAuditoria(
            id=int(row.id),
            operacion_id=int(row.operacion_id),
            idempotency_key=str(row.idempotency_key),
            tool_name=str(row.tool_name),
            entidad_tipo=str(row.entidad_tipo),
            entidad_id=int(row.entidad_id) if row.entidad_id is not None else None,
            pre_state=_loads_dict(row.pre_state_json),
            post_state=_loads_dict(row.post_state_json),
            executed_at=_as_utc(row.executed_at) or datetime.now(UTC),
        )

    def record_execution_audit(
        self,
        audit: OperacionAsistenteAuditoria,
    ) -> OperacionAsistenteAuditoria:
        row = OperacionAsistenteAuditoriaORM(
            operacion_id=int(audit.operacion_id),
            idempotency_key=audit.idempotency_key.strip()[:64],
            tool_name=audit.tool_name.strip()[:64],
            entidad_tipo=audit.entidad_tipo.strip()[:48],
            entidad_id=int(audit.entidad_id) if audit.entidad_id is not None else None,
            pre_state_json=json.dumps(audit.pre_state, ensure_ascii=False, default=str),
            post_state_json=json.dumps(audit.post_state, ensure_ascii=False, default=str),
            executed_at=_as_utc(audit.executed_at) or datetime.now(UTC),
        )
        self._session.add(row)
        self._session.flush()
        return self._to_audit(row)

    def get_execution_audit(
        self,
        operation_id: int,
    ) -> OperacionAsistenteAuditoria | None:
        stmt = (
            select(OperacionAsistenteAuditoriaORM)
            .where(OperacionAsistenteAuditoriaORM.operacion_id == int(operation_id))
            .limit(1)
        )
        row = self._session.scalar(stmt)
        return self._to_audit(row) if row is not None else None

    def get_execution_audit_by_idempotency_key(
        self,
        idempotency_key: str,
    ) -> OperacionAsistenteAuditoria | None:
        key = idempotency_key.strip()
        if not key:
            return None
        stmt = (
            select(OperacionAsistenteAuditoriaORM)
            .where(OperacionAsistenteAuditoriaORM.idempotency_key == key)
            .limit(1)
        )
        row = self._session.scalar(stmt)
        return self._to_audit(row) if row is not None else None
