"""Phase 7 (Auditoria 5 Ronda 3): auditoria transaccional de ejecucion e idempotencia Sync.

Revision ID: 20261225_0015
Revises: 20261224_0014
Create Date: 2026-12-25 12:15:00

Cambios no destructivos:
- Crea `operaciones_asistente_auditoria` con UNIQUE(operacion_id) y UNIQUE(idempotency_key) para
  correlacion transaccional inequivoca entre cada operacion de AssisGo y su mutacion real (H-01/H-02).
- Agrega `idempotency_key` (UNIQUE nullable) y `assisgo_operation_id` a `registros_sincronizacion`
  preservando 100% de las corridas historicas existentes (H-01/H-02 en Sync).
- `downgrade()` revierte limpiamente preservando 100% de `registros_sincronizacion`.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20261225_0015"
down_revision: str | Sequence[str] | None = "20261224_0014"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "operaciones_asistente_auditoria",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column(
            "operacion_id",
            sa.Integer(),
            sa.ForeignKey("operaciones_asistente.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("idempotency_key", sa.String(length=64), nullable=False),
        sa.Column("tool_name", sa.String(length=64), nullable=False),
        sa.Column("entidad_tipo", sa.String(length=48), nullable=False),
        sa.Column("entidad_id", sa.Integer(), nullable=True),
        sa.Column("pre_state_json", sa.Text(), nullable=False, server_default="{}"),
        sa.Column("post_state_json", sa.Text(), nullable=False, server_default="{}"),
        sa.Column("executed_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("operacion_id", name="uq_op_audit_operacion_id"),
        sa.UniqueConstraint("idempotency_key", name="uq_op_audit_idempotency_key"),
    )
    op.create_index(
        "ix_op_audit_tool_entidad",
        "operaciones_asistente_auditoria",
        ["tool_name", "entidad_id"],
        unique=False,
    )

    op.create_table(
        "registros_sincronizacion_v3",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column(
            "conexion_id",
            sa.Integer(),
            sa.ForeignKey("conexiones_externas.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("tipo_disparo", sa.String(length=24), nullable=False, server_default="manual"),
        sa.Column("iniciado_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finalizado_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("estado", sa.String(length=16), nullable=False, server_default="running"),
        sa.Column("creados", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("actualizados", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("eliminados", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("rechazados", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("omitidos", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("detalle_errores_json", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("idempotency_key", sa.String(length=64), nullable=True),
        sa.Column("assisgo_operation_id", sa.Integer(), nullable=True),
        sa.CheckConstraint(
            "estado IN ('running', 'success', 'not_modified', 'partial', 'failed')",
            name="ck_registros_sync_estado_v2",
        ),
        sa.CheckConstraint("creados >= 0", name="ck_registros_sync_creados"),
        sa.CheckConstraint("actualizados >= 0", name="ck_registros_sync_actualizados"),
        sa.CheckConstraint("eliminados >= 0", name="ck_registros_sync_eliminados"),
        sa.CheckConstraint("rechazados >= 0", name="ck_registros_sync_rechazados"),
        sa.CheckConstraint("omitidos >= 0", name="ck_registros_sync_omitidos"),
        sa.UniqueConstraint("idempotency_key", name="uq_registros_sync_idempotency_key"),
    )

    op.execute(
        sa.text(
            """
            INSERT INTO registros_sincronizacion_v3 (
                id, conexion_id, tipo_disparo, iniciado_at, finalizado_at,
                estado, creados, actualizados, eliminados, rechazados, omitidos,
                detalle_errores_json, idempotency_key, assisgo_operation_id
            )
            SELECT
                id, conexion_id, tipo_disparo, iniciado_at, finalizado_at,
                estado, creados, actualizados, eliminados, rechazados, omitidos,
                detalle_errores_json, NULL, NULL
            FROM registros_sincronizacion
            """
        )
    )

    op.drop_index("ix_registros_sync_conn_inicio", table_name="registros_sincronizacion")
    op.drop_table("registros_sincronizacion")
    op.rename_table("registros_sincronizacion_v3", "registros_sincronizacion")
    op.create_index(
        "ix_registros_sync_conn_inicio",
        "registros_sincronizacion",
        ["conexion_id", "iniciado_at"],
        unique=False,
    )
    op.create_index(
        "ix_registros_sync_assisgo_op",
        "registros_sincronizacion",
        ["assisgo_operation_id"],
        unique=False,
    )


def downgrade() -> None:
    op.create_table(
        "registros_sincronizacion_v2",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column(
            "conexion_id",
            sa.Integer(),
            sa.ForeignKey("conexiones_externas.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("tipo_disparo", sa.String(length=24), nullable=False, server_default="manual"),
        sa.Column("iniciado_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finalizado_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("estado", sa.String(length=16), nullable=False, server_default="running"),
        sa.Column("creados", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("actualizados", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("eliminados", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("rechazados", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("omitidos", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("detalle_errores_json", sa.Text(), nullable=False, server_default="[]"),
        sa.CheckConstraint(
            "estado IN ('running', 'success', 'not_modified', 'partial', 'failed')",
            name="ck_registros_sync_estado_v2",
        ),
        sa.CheckConstraint("creados >= 0", name="ck_registros_sync_creados"),
        sa.CheckConstraint("actualizados >= 0", name="ck_registros_sync_actualizados"),
        sa.CheckConstraint("eliminados >= 0", name="ck_registros_sync_eliminados"),
        sa.CheckConstraint("rechazados >= 0", name="ck_registros_sync_rechazados"),
        sa.CheckConstraint("omitidos >= 0", name="ck_registros_sync_omitidos"),
    )

    op.execute(
        sa.text(
            """
            INSERT INTO registros_sincronizacion_v2 (
                id, conexion_id, tipo_disparo, iniciado_at, finalizado_at,
                estado, creados, actualizados, eliminados, rechazados, omitidos,
                detalle_errores_json
            )
            SELECT
                id, conexion_id, tipo_disparo, iniciado_at, finalizado_at,
                estado, creados, actualizados, eliminados, rechazados, omitidos,
                detalle_errores_json
            FROM registros_sincronizacion
            """
        )
    )

    op.drop_index("ix_registros_sync_assisgo_op", table_name="registros_sincronizacion")
    op.drop_index("ix_registros_sync_conn_inicio", table_name="registros_sincronizacion")
    op.drop_table("registros_sincronizacion")
    op.rename_table("registros_sincronizacion_v2", "registros_sincronizacion")
    op.create_index(
        "ix_registros_sync_conn_inicio",
        "registros_sincronizacion",
        ["conexion_id", "iniciado_at"],
        unique=False,
    )

    op.drop_index("ix_op_audit_tool_entidad", table_name="operaciones_asistente_auditoria")
    op.drop_table("operaciones_asistente_auditoria")
