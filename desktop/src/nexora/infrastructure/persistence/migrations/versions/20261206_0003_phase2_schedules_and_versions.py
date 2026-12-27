"""Phase 2 schedule generation, versioning and manual overrides tables.

Revision ID: 20261206_0003
Revises: 20261206_0002
Create Date: 2026-12-06 12:40:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20261206_0003"
down_revision: str | Sequence[str] | None = "20261206_0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "horarios",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("usuario_id", sa.Integer(), nullable=False),
        sa.Column("periodo_id", sa.Integer(), nullable=False),
        sa.Column("nombre", sa.String(length=160), nullable=False),
        sa.Column("tipo_estado", sa.String(length=32), nullable=False),
        sa.Column("version_activa_id", sa.Integer(), nullable=True),
        sa.Column("creado_en", sa.DateTime(timezone=True), nullable=False),
        sa.Column("actualizado_en", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["usuario_id"],
            ["usuarios.id"],
            name=op.f("fk_horarios_usuario_id_usuarios"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["periodo_id"],
            ["periodos_academicos.id"],
            name=op.f("fk_horarios_periodo_id_periodos_academicos"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_horarios")),
    )
    op.create_index("ix_horarios_periodo_estado", "horarios", ["periodo_id", "tipo_estado"])
    op.create_index(op.f("ix_horarios_version_activa_id"), "horarios", ["version_activa_id"])

    op.create_table(
        "versiones_horario",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("horario_id", sa.Integer(), nullable=False),
        sa.Column("numero_version", sa.Integer(), nullable=False),
        sa.Column("termination_status", sa.String(length=40), nullable=False),
        sa.Column("feasibility_status", sa.String(length=32), nullable=False),
        sa.Column("is_proven_optimal", sa.Boolean(), nullable=False),
        sa.Column("mip_relative_gap", sa.Float(), nullable=True),
        sa.Column("puntaje_optimizacion", sa.Float(), nullable=False),
        sa.Column("explicacion_sacrificios_json", sa.Text(), nullable=False),
        sa.Column("preferencias_usadas_json", sa.Text(), nullable=False),
        sa.Column("es_parcial", sa.Boolean(), nullable=False),
        sa.Column("creado_en", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["horario_id"],
            ["horarios.id"],
            name=op.f("fk_versiones_horario_horario_id_horarios"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_versiones_horario")),
        sa.UniqueConstraint("horario_id", "numero_version", name="uq_version_horario_num"),
    )

    op.create_table(
        "version_horario_grupos",
        sa.Column("version_horario_id", sa.Integer(), nullable=False),
        sa.Column("grupo_id", sa.Integer(), nullable=False),
        sa.Column("override_json", sa.Text(), nullable=False),
        sa.ForeignKeyConstraint(
            ["version_horario_id"],
            ["versiones_horario.id"],
            name=op.f("fk_version_horario_grupos_version_horario_id_versiones_horario"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["grupo_id"],
            ["grupos.id"],
            name=op.f("fk_version_horario_grupos_grupo_id_grupos"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint(
            "version_horario_id",
            "grupo_id",
            name=op.f("pk_version_horario_grupos"),
        ),
    )


def downgrade() -> None:
    op.drop_table("version_horario_grupos")
    op.drop_table("versiones_horario")
    op.drop_index(op.f("ix_horarios_version_activa_id"), table_name="horarios")
    op.drop_index("ix_horarios_periodo_estado", table_name="horarios")
    op.drop_table("horarios")
