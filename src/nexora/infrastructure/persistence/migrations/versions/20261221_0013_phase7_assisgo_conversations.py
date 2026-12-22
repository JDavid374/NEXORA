"""Phase 7 (NEXORA AssisGo): tablas de conversaciones, mensajes y operaciones confirmables.

Revision ID: 20261221_0013
Revises: 20261216_0012
Create Date: 2026-12-21 19:00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20261221_0013"
down_revision: str | Sequence[str] | None = "20261216_0012"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "conversaciones",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column(
            "usuario_id",
            sa.Integer(),
            sa.ForeignKey("usuarios.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "titulo",
            sa.String(length=220),
            nullable=False,
            server_default="Nueva conversación",
        ),
        sa.Column(
            "contexto_modulo",
            sa.String(length=32),
            nullable=False,
            server_default="dashboard",
        ),
        sa.Column("resumen_comprimido", sa.Text(), nullable=False, server_default=""),
        sa.Column("tokens_acumulados", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("tokens_acumulados >= 0", name="ck_conversaciones_tokens_pos"),
    )
    op.create_index(
        "ix_conversaciones_usuario_updated",
        "conversaciones",
        ["usuario_id", "updated_at"],
        unique=False,
    )

    op.create_table(
        "mensajes_conversacion",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column(
            "conversacion_id",
            sa.Integer(),
            sa.ForeignKey("conversaciones.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("rol", sa.String(length=16), nullable=False),
        sa.Column("contenido", sa.Text(), nullable=False, server_default=""),
        sa.Column("tool_calls_json", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("tokens_in", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("tokens_out", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("proveedor", sa.String(length=48), nullable=False, server_default=""),
        sa.Column("modelo", sa.String(length=120), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("rol IN ('user', 'assistant', 'tool')", name="ck_mensajes_conv_rol"),
        sa.CheckConstraint("tokens_in >= 0", name="ck_mensajes_conv_tokens_in"),
        sa.CheckConstraint("tokens_out >= 0", name="ck_mensajes_conv_tokens_out"),
    )
    op.create_index(
        "ix_mensajes_conv_id_created",
        "mensajes_conversacion",
        ["conversacion_id", "created_at"],
        unique=False,
    )

    op.create_table(
        "operaciones_asistente",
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
    op.create_index(
        "ix_op_asistente_conv_estado",
        "operaciones_asistente",
        ["conversacion_id", "estado"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_op_asistente_conv_estado", table_name="operaciones_asistente")
    op.drop_table("operaciones_asistente")

    op.drop_index("ix_mensajes_conv_id_created", table_name="mensajes_conversacion")
    op.drop_table("mensajes_conversacion")

    op.drop_index("ix_conversaciones_usuario_updated", table_name="conversaciones")
    op.drop_table("conversaciones")
