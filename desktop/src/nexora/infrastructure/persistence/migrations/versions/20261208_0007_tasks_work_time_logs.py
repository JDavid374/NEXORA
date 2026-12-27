"""Audit 3 Round 3: registros_tiempo_trabajo and versiones_plan.tiempo_global_aplicado_min.

Revision ID: 20261208_0007
Revises: 20261208_0006
Create Date: 2026-12-08 19:00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20261208_0007"
down_revision: str | Sequence[str] | None = "20261208_0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("versiones_plan") as batch_op:
        batch_op.add_column(
            sa.Column(
                "tiempo_global_aplicado_min",
                sa.Integer(),
                nullable=False,
                server_default=sa.text("0"),
            )
        )
        batch_op.create_check_constraint(
            "ck_versiones_plan_global_pos",
            "tiempo_global_aplicado_min >= 0",
        )

    op.create_table(
        "registros_tiempo_trabajo",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("actividad_id", sa.Integer(), nullable=False),
        sa.Column("version_plan_id", sa.Integer(), nullable=True),
        sa.Column("jornada_id", sa.Integer(), nullable=True),
        sa.Column("sesion_id", sa.Integer(), nullable=True),
        sa.Column("minutos", sa.Integer(), nullable=False),
        sa.Column("origen", sa.String(length=32), nullable=False, server_default="fuera_calendario"),
        sa.Column("registrado_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("nota", sa.Text(), nullable=False, server_default=""),
        sa.ForeignKeyConstraint(["actividad_id"], ["actividades.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["version_plan_id"], ["versiones_plan.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["jornada_id"], ["jornadas_plan.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["sesion_id"], ["sesiones_trabajo.id"], ondelete="SET NULL"),
        sa.CheckConstraint("minutos > 0", name="ck_registros_tiempo_minutos_pos"),
        sa.CheckConstraint(
            "origen IN ('sesion_calendario', 'fuera_calendario', 'global_actividad', 'reorganizacion')",
            name="ck_registros_tiempo_origen",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_registros_tiempo_actividad",
        "registros_tiempo_trabajo",
        ["actividad_id"],
        unique=False,
    )
    op.create_index(
        "ix_registros_tiempo_jornada",
        "registros_tiempo_trabajo",
        ["jornada_id"],
        unique=False,
    )
    op.create_index(
        "ix_registros_tiempo_sesion",
        "registros_tiempo_trabajo",
        ["sesion_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_registros_tiempo_sesion", table_name="registros_tiempo_trabajo")
    op.drop_index("ix_registros_tiempo_jornada", table_name="registros_tiempo_trabajo")
    op.drop_index("ix_registros_tiempo_actividad", table_name="registros_tiempo_trabajo")
    op.drop_table("registros_tiempo_trabajo")
    with op.batch_alter_table("versiones_plan") as batch_op:
        batch_op.drop_constraint("ck_versiones_plan_global_pos", type_="check")
        batch_op.drop_column("tiempo_global_aplicado_min")
