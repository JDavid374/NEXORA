"""Phase 5 (Intelligence): add recomendaciones and uso_tokens_ia tables.

Revision ID: 20261214_0010
Revises: 20261214_0009
Create Date: 2026-12-14 19:35:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20261214_0010"
down_revision: str | Sequence[str] | None = "20261214_0009"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "recomendaciones",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column(
            "usuario_id",
            sa.Integer(),
            sa.ForeignKey("usuarios.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("clave_dedup", sa.String(length=160), nullable=False),
        sa.Column("categoria", sa.String(length=48), nullable=False),
        sa.Column("prioridad", sa.String(length=16), nullable=False, server_default="media"),
        sa.Column("titulo", sa.String(length=220), nullable=False),
        sa.Column("explicacion", sa.Text(), nullable=False),
        sa.Column("motivo_estructurado_json", sa.Text(), nullable=False, server_default="{}"),
        sa.Column("accion_sugerida", sa.String(length=200), nullable=False, server_default=""),
        sa.Column("accion_tipo", sa.String(length=48), nullable=False, server_default=""),
        sa.Column("accion_payload_json", sa.Text(), nullable=False, server_default="{}"),
        sa.Column("estado", sa.String(length=20), nullable=False, server_default="activa"),
        sa.Column("enriquecida_con_ia", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("creada_en", sa.DateTime(timezone=True), nullable=False),
        sa.Column("actualizada_en", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "estado IN ('activa', 'aplicada', 'descartada', 'expirada')",
            name="ck_recomendaciones_estado",
        ),
        sa.CheckConstraint(
            "prioridad IN ('baja', 'media', 'alta', 'critica')",
            name="ck_recomendaciones_prioridad",
        ),
    )
    op.create_index(
        "ix_recomendaciones_usuario_estado",
        "recomendaciones",
        ["usuario_id", "estado"],
        unique=False,
    )
    op.create_index(
        "ix_recomendaciones_clave_dedup",
        "recomendaciones",
        ["clave_dedup"],
        unique=True,
    )

    op.create_table(
        "uso_tokens_ia",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("anio_mes", sa.String(length=7), nullable=False),
        sa.Column("modo", sa.String(length=24), nullable=False),
        sa.Column("proveedor", sa.String(length=48), nullable=False),
        sa.Column("modelo", sa.String(length=120), nullable=False),
        sa.Column("operacion", sa.String(length=64), nullable=False),
        sa.Column("prompt_tokens", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("completion_tokens", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("total_tokens", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("registrado_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("prompt_tokens >= 0", name="ck_uso_tokens_ia_prompt"),
        sa.CheckConstraint("completion_tokens >= 0", name="ck_uso_tokens_ia_completion"),
        sa.CheckConstraint("total_tokens >= 0", name="ck_uso_tokens_ia_total"),
    )
    op.create_index("ix_uso_tokens_ia_anio_mes", "uso_tokens_ia", ["anio_mes"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_uso_tokens_ia_anio_mes", table_name="uso_tokens_ia")
    op.drop_table("uso_tokens_ia")
    op.drop_index("ix_recomendaciones_clave_dedup", table_name="recomendaciones")
    op.drop_index("ix_recomendaciones_usuario_estado", table_name="recomendaciones")
    op.drop_table("recomendaciones")
