"""v1.4.4: persistencia de referencias reales de adjuntos en mensajes de AssisGo (OBS-02).

Revision ID: 20261228_0018
Revises: 20261227_0017
Create Date: 2026-12-28 16:45:00

Cambios no destructivos:
- Agrega `adjuntos_json` (TEXT NOT NULL DEFAULT '[]') en `mensajes_conversacion`.
- Permite recuperar, validar y reenviar mensajes de AssisGo preservando integramente
  uno o multiples archivos adjuntos, sus nombres, tipos y referencias gestionadas.
- Preserva 100% de las filas existentes tanto en `upgrade()` como en `downgrade()`.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20261228_0018"
down_revision: str | Sequence[str] | None = "20261227_0017"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "mensajes_conversacion",
        sa.Column(
            "adjuntos_json",
            sa.Text(),
            nullable=False,
            server_default="[]",
        ),
    )


def downgrade() -> None:
    op.create_table(
        "mensajes_conversacion_v17_down",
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
    op.execute(
        """
        INSERT INTO mensajes_conversacion_v17_down (
            id, conversacion_id, rol, contenido, tool_calls_json,
            tokens_in, tokens_out, proveedor, modelo, created_at
        )
        SELECT
            id, conversacion_id, rol, contenido, tool_calls_json,
            tokens_in, tokens_out, proveedor, modelo, created_at
        FROM mensajes_conversacion
        """
    )
    op.drop_table("mensajes_conversacion")
    op.rename_table("mensajes_conversacion_v17_down", "mensajes_conversacion")
    op.create_index(
        "ix_mensajes_conv_id_created",
        "mensajes_conversacion",
        ["conversacion_id", "created_at"],
    )
