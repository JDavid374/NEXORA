"""Add borradores_generacion_horario table to persist schedule generation results across restarts.

Revision ID: 20261214_0009
Revises: 20261208_0008
Create Date: 2026-12-14 16:40:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20261214_0009"
down_revision: str | Sequence[str] | None = "20261208_0008"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "borradores_generacion_horario",
        sa.Column(
            "periodo_id",
            sa.Integer(),
            sa.ForeignKey("periodos_academicos.id", ondelete="CASCADE"),
            primary_key=True,
            nullable=False,
        ),
        sa.Column("estado_json", sa.Text(), nullable=False, server_default="{}"),
        sa.Column("actualizado_en", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("borradores_generacion_horario")
