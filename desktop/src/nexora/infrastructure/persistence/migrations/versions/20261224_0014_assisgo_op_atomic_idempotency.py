"""Phase 7 (Auditoría 5): atomicidad e idempotencia en operaciones_asistente.

Revision ID: 20261224_0014
Revises: 20261221_0013
Create Date: 2026-12-24 12:00:00

Cambios no destructivos:
- Amplia el CHECK de `operaciones_asistente.estado` para incluir `'executing'`.
- Incorpora `idempotency_key` (String(64), UNIQUE nullable) y `claimed_at` (DateTime).
- Preserva 100% de los registros existentes y relaciones FK con `conversaciones` y `mensajes_conversacion`.
- `downgrade()` convierte cualquier fila en `'executing'` a `'failed'` y reconstruye el esquema 0013 sin perdida.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20261224_0014"
down_revision: str | Sequence[str] | None = "20261221_0013"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "operaciones_asistente_v2",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column(
            "conversacion_id",
            sa.Integer(),
            sa.ForeignKey("conversaciones.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "mensaje_id",
            sa.Integer(),
            sa.ForeignKey("mensajes_conversacion.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("tool_name", sa.String(length=64), nullable=False),
        sa.Column("tipo_permiso", sa.String(length=12), nullable=False),
        sa.Column("parametros_json", sa.Text(), nullable=False, server_default="{}"),
        sa.Column("preview_json", sa.Text(), nullable=False, server_default="{}"),
        sa.Column("state_fingerprint", sa.String(length=128), nullable=False, server_default=""),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "estado",
            sa.String(length=24),
            nullable=False,
            server_default="pending_confirmation",
        ),
        sa.Column("resultado_json", sa.Text(), nullable=False, server_default="{}"),
        sa.Column("confirmado_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("idempotency_key", sa.String(length=64), nullable=True),
        sa.Column("claimed_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("tipo_permiso IN ('read', 'write')", name="ck_op_asistente_permiso"),
        sa.CheckConstraint(
            "estado IN ('executed', 'pending_confirmation', 'executing', 'confirmed', 'rejected', 'expired_stale', 'failed')",
            name="ck_op_asistente_estado",
        ),
        sa.UniqueConstraint("idempotency_key", name="uq_op_asistente_idempotency_key"),
    )

    op.execute(
        sa.text(
            """
            INSERT INTO operaciones_asistente_v2 (
                id, conversacion_id, mensaje_id, tool_name, tipo_permiso,
                parametros_json, preview_json, state_fingerprint, expires_at,
                estado, resultado_json, confirmado_at, created_at,
                idempotency_key, claimed_at
            )
            SELECT
                id, conversacion_id, mensaje_id, tool_name, tipo_permiso,
                parametros_json, preview_json, state_fingerprint, expires_at,
                estado, resultado_json, confirmado_at, created_at,
                CASE WHEN tipo_permiso = 'write' THEN 'legacy_op_' || id ELSE NULL END,
                NULL
            FROM operaciones_asistente
            """
        )
    )

    op.drop_index("ix_op_asistente_conv_estado", table_name="operaciones_asistente")
    op.drop_table("operaciones_asistente")
    op.rename_table("operaciones_asistente_v2", "operaciones_asistente")
    op.create_index(
        "ix_op_asistente_conv_estado",
        "operaciones_asistente",
        ["conversacion_id", "estado"],
        unique=False,
    )


def downgrade() -> None:
    op.create_table(
        "operaciones_asistente_v1",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column(
            "conversacion_id",
            sa.Integer(),
            sa.ForeignKey("conversaciones.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "mensaje_id",
            sa.Integer(),
            sa.ForeignKey("mensajes_conversacion.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("tool_name", sa.String(length=64), nullable=False),
        sa.Column("tipo_permiso", sa.String(length=12), nullable=False),
        sa.Column("parametros_json", sa.Text(), nullable=False, server_default="{}"),
        sa.Column("preview_json", sa.Text(), nullable=False, server_default="{}"),
        sa.Column("state_fingerprint", sa.String(length=128), nullable=False, server_default=""),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "estado",
            sa.String(length=24),
            nullable=False,
            server_default="pending_confirmation",
        ),
        sa.Column("resultado_json", sa.Text(), nullable=False, server_default="{}"),
        sa.Column("confirmado_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("tipo_permiso IN ('read', 'write')", name="ck_op_asistente_permiso"),
        sa.CheckConstraint(
            "estado IN ('executed', 'pending_confirmation', 'confirmed', 'rejected', 'expired_stale', 'failed')",
            name="ck_op_asistente_estado",
        ),
    )

    op.execute(
        sa.text(
            """
            INSERT INTO operaciones_asistente_v1 (
                id, conversacion_id, mensaje_id, tool_name, tipo_permiso,
                parametros_json, preview_json, state_fingerprint, expires_at,
                estado, resultado_json, confirmado_at, created_at
            )
            SELECT
                id, conversacion_id, mensaje_id, tool_name, tipo_permiso,
                parametros_json, preview_json, state_fingerprint, expires_at,
                CASE WHEN estado = 'executing' THEN 'failed' ELSE estado END,
                resultado_json, confirmado_at, created_at
            FROM operaciones_asistente
            """
        )
    )

    op.drop_index("ix_op_asistente_conv_estado", table_name="operaciones_asistente")
    op.drop_table("operaciones_asistente")
    op.rename_table("operaciones_asistente_v1", "operaciones_asistente")
    op.create_index(
        "ix_op_asistente_conv_estado",
        "operaciones_asistente",
        ["conversacion_id", "estado"],
        unique=False,
    )
