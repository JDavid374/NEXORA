"""Phase 3 tables: eventos_calendario and capacidades_diarias with full integrity constraints.

Revision ID: 20261208_0005
Revises: 20261207_0004
Create Date: 2026-12-08 12:00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20261208_0005"
down_revision: str | Sequence[str] | None = "20261207_0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "eventos_calendario",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("usuario_id", sa.Integer(), nullable=False),
        sa.Column("tipo_evento", sa.String(length=32), nullable=False, server_default="personal"),
        sa.Column("titulo", sa.String(length=220), nullable=False),
        sa.Column("descripcion", sa.Text(), nullable=False, server_default=""),
        sa.Column("ubicacion_texto", sa.String(length=200), nullable=False, server_default=""),
        sa.Column("inicio_utc", sa.DateTime(timezone=True), nullable=False),
        sa.Column("fin_utc", sa.DateTime(timezone=True), nullable=False),
        sa.Column("todo_el_dia", sa.Boolean(), nullable=False, server_default=sa.text("0")),
        sa.Column(
            "bloquea_disponibilidad",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("1"),
        ),
        sa.Column("referencia_entidad_id", sa.Integer(), nullable=True),
        sa.Column("recurrencia_rrule", sa.String(length=255), nullable=True),
        sa.Column("exdates_json", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("recurrencia_padre_id", sa.Integer(), nullable=True),
        sa.Column("recurrence_instance_date", sa.Date(), nullable=True),
        sa.Column("external_uid", sa.String(length=255), nullable=True),
        sa.Column("color_hex", sa.String(length=16), nullable=True),
        sa.Column("creado_en", sa.DateTime(timezone=True), nullable=False),
        sa.Column("actualizado_en", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["usuario_id"], ["usuarios.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["recurrencia_padre_id"],
            ["eventos_calendario.id"],
            ondelete="CASCADE",
        ),
        sa.CheckConstraint(
            "tipo_evento IN ('clase', 'sesion_trabajo', 'entrega', 'personal', "
            "'ics_importado', 'externo_sync')",
            name="ck_eventos_calendario_tipo",
        ),
        sa.CheckConstraint(
            "(todo_el_dia = 1 AND inicio_utc <= fin_utc) OR (inicio_utc < fin_utc)",
            name="ck_eventos_calendario_rango",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_eventos_calendario_usuario_rango",
        "eventos_calendario",
        ["usuario_id", "inicio_utc", "fin_utc"],
        unique=False,
    )
    op.create_index(
        "ix_eventos_calendario_recurrencia_padre",
        "eventos_calendario",
        ["recurrencia_padre_id"],
        unique=False,
    )
    op.create_index(
        "ix_eventos_calendario_tipo_ref",
        "eventos_calendario",
        ["tipo_evento", "referencia_entidad_id"],
        unique=False,
    )
    op.create_index(
        "uq_eventos_calendario_usuario_ext_uid",
        "eventos_calendario",
        ["usuario_id", "external_uid"],
        unique=True,
        sqlite_where=sa.text("external_uid IS NOT NULL"),
    )

    op.create_table(
        "capacidades_diarias",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("usuario_id", sa.Integer(), nullable=False),
        sa.Column("dia_semana", sa.Integer(), nullable=True),
        sa.Column("fecha_especifica", sa.Date(), nullable=True),
        sa.Column("max_horas", sa.Float(), nullable=False, server_default=sa.text("4.0")),
        sa.Column("max_sesiones", sa.Integer(), nullable=False, server_default=sa.text("4")),
        sa.Column("duracion_min_min", sa.Integer(), nullable=False, server_default=sa.text("30")),
        sa.Column("duracion_max_min", sa.Integer(), nullable=False, server_default=sa.text("120")),
        sa.Column("descanso_min", sa.Integer(), nullable=False, server_default=sa.text("15")),
        sa.Column("max_consecutivas", sa.Integer(), nullable=False, server_default=sa.text("2")),
        sa.Column("es_dia_descanso", sa.Boolean(), nullable=False, server_default=sa.text("0")),
        sa.Column("reserva_libre_min", sa.Integer(), nullable=False, server_default=sa.text("60")),
        sa.Column("actualizado_en", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["usuario_id"], ["usuarios.id"], ondelete="CASCADE"),
        sa.CheckConstraint(
            "(dia_semana IS NOT NULL AND fecha_especifica IS NULL) "
            "OR (dia_semana IS NULL AND fecha_especifica IS NOT NULL)",
            name="ck_capacidades_diarias_alcance_exclusivo",
        ),
        sa.CheckConstraint(
            "dia_semana IS NULL OR (dia_semana >= 1 AND dia_semana <= 7)",
            name="ck_capacidades_diarias_dia_semana",
        ),
        sa.CheckConstraint(
            "max_horas > 0.0 AND max_horas <= 16.0",
            name="ck_capacidades_diarias_horas",
        ),
        sa.CheckConstraint(
            "max_sesiones >= 0 AND max_sesiones <= 12",
            name="ck_capacidades_diarias_sesiones",
        ),
        sa.CheckConstraint(
            "duracion_min_min >= 15 AND duracion_max_min >= duracion_min_min",
            name="ck_capacidades_diarias_duracion",
        ),
        sa.CheckConstraint(
            "descanso_min >= 0 AND max_consecutivas >= 1 AND reserva_libre_min >= 0",
            name="ck_capacidades_diarias_limites",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "uq_capacidades_diarias_usuario_dia",
        "capacidades_diarias",
        ["usuario_id", "dia_semana"],
        unique=True,
        sqlite_where=sa.text("dia_semana IS NOT NULL"),
    )
    op.create_index(
        "uq_capacidades_diarias_usuario_fecha",
        "capacidades_diarias",
        ["usuario_id", "fecha_especifica"],
        unique=True,
        sqlite_where=sa.text("fecha_especifica IS NOT NULL"),
    )


def downgrade() -> None:
    op.drop_index("uq_capacidades_diarias_usuario_fecha", table_name="capacidades_diarias")
    op.drop_index("uq_capacidades_diarias_usuario_dia", table_name="capacidades_diarias")
    op.drop_table("capacidades_diarias")

    op.drop_index("uq_eventos_calendario_usuario_ext_uid", table_name="eventos_calendario")
    op.drop_index("ix_eventos_calendario_tipo_ref", table_name="eventos_calendario")
    op.drop_index("ix_eventos_calendario_recurrencia_padre", table_name="eventos_calendario")
    op.drop_index("ix_eventos_calendario_usuario_rango", table_name="eventos_calendario")
    op.drop_table("eventos_calendario")
