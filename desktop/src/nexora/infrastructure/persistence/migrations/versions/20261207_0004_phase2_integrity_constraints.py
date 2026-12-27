"""Phase 2 integrity constraints: CHECKs, partial unique enrolled index, and version_activa FK.

Revision ID: 20261207_0004
Revises: 20261206_0003
Create Date: 2026-12-07 14:45:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20261207_0004"
down_revision: str | Sequence[str] | None = "20261206_0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # 1. Restricciones CHECK en versiones_horario
    with op.batch_alter_table("versiones_horario", recreate="always") as batch_op:
        batch_op.create_check_constraint(
            "ck_versiones_horario_num_pos",
            "numero_version >= 1",
        )
        batch_op.create_check_constraint(
            "ck_versiones_horario_puntaje_rango",
            "puntaje_optimizacion >= 0.0 AND puntaje_optimizacion <= 100.0",
        )
        batch_op.create_check_constraint(
            "ck_versiones_horario_parcial_no_optima",
            "NOT (es_parcial = 1 AND is_proven_optimal = 1)",
        )
        batch_op.create_check_constraint(
            "ck_versiones_horario_feasibility",
            "feasibility_status IN ('FEASIBLE_COMPLETE', 'FEASIBLE_PARTIAL', 'NO_SOLUTION')",
        )
        batch_op.create_check_constraint(
            "ck_versiones_horario_termination",
            "termination_status IN ('OPTIMAL', 'TIME_LIMIT', 'ITERATION_LIMIT', "
            "'MEMORY_LIMIT', 'INTERRUPTED', 'INFEASIBLE', 'UNBOUNDED_OR_INDETERMINATE', "
            "'SOLVER_ERROR')",
        )

    # 2. Restricciones CHECK + FK de version_activa_id + indice unico parcial en horarios
    with op.batch_alter_table("horarios", recreate="always") as batch_op:
        batch_op.create_check_constraint(
            "ck_horarios_tipo_estado",
            "tipo_estado IN ('planificado', 'matriculado', 'archivado')",
        )
        batch_op.create_foreign_key(
            "fk_horarios_version_activa_id_versiones_horario",
            "versiones_horario",
            ["version_activa_id"],
            ["id"],
            ondelete="SET NULL",
        )

    op.create_index(
        "uq_horarios_unico_matriculado_periodo",
        "horarios",
        ["periodo_id"],
        unique=True,
        sqlite_where=sa.text("tipo_estado = 'matriculado'"),
    )


def downgrade() -> None:
    op.drop_index("uq_horarios_unico_matriculado_periodo", table_name="horarios")

    with op.batch_alter_table("horarios", recreate="always") as batch_op:
        batch_op.drop_constraint(
            "fk_horarios_version_activa_id_versiones_horario",
            type_="foreignkey",
        )
        batch_op.drop_constraint("ck_horarios_tipo_estado", type_="check")

    with op.batch_alter_table("versiones_horario", recreate="always") as batch_op:
        batch_op.drop_constraint("ck_versiones_horario_termination", type_="check")
        batch_op.drop_constraint("ck_versiones_horario_feasibility", type_="check")
        batch_op.drop_constraint("ck_versiones_horario_parcial_no_optima", type_="check")
        batch_op.drop_constraint("ck_versiones_horario_puntaje_rango", type_="check")
        batch_op.drop_constraint("ck_versiones_horario_num_pos", type_="check")
