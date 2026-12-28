"""v1.4.0: soporte de edicion y eliminacion local protegida para eventos externos sincronizados.

Revision ID: 20261227_0017
Revises: 20261225_0016
Create Date: 2026-12-27 14:30:00

Cambios no destructivos:
- Agrega `editado_localmente` (BOOLEAN NOT NULL DEFAULT 0) y `eliminado_localmente`
  (BOOLEAN NOT NULL DEFAULT 0) en `eventos_calendario`.
- Permite editar o eliminar eventos de calendarios externos en NEXORA conservando sus
  cambios locales frente a futuras sincronizaciones (sin re-crear eventos eliminados
  localmente ni sobrescribir eventos editados localmente).
- Preserva 100% de las filas existentes tanto en `upgrade()` como en `downgrade()`.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20261227_0017"
down_revision: str | Sequence[str] | None = "20261225_0016"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "eventos_calendario",
        sa.Column(
            "editado_localmente",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("0"),
        ),
    )
    op.add_column(
        "eventos_calendario",
        sa.Column(
            "eliminado_localmente",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("0"),
        ),
    )


def downgrade() -> None:
    op.create_table(
        "eventos_calendario_v16_down",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column(
            "usuario_id",
            sa.Integer(),
            sa.ForeignKey("usuarios.id", ondelete="CASCADE"),
            nullable=False,
        ),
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
        sa.Column(
            "recurrencia_padre_id",
            sa.Integer(),
            sa.ForeignKey("eventos_calendario.id", ondelete="CASCADE"),
            nullable=True,
        ),
        sa.Column("recurrence_instance_date", sa.Date(), nullable=True),
        sa.Column("external_uid", sa.String(length=255), nullable=True),
        sa.Column("color_hex", sa.String(length=16), nullable=True),
        sa.Column("creado_en", sa.DateTime(timezone=True), nullable=False),
        sa.Column("actualizado_en", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "tipo_evento IN ('clase', 'sesion_trabajo', 'entrega', 'personal', "
            "'ics_importado', 'externo_sync')",
            name="ck_eventos_calendario_tipo",
        ),
        sa.CheckConstraint(
            "(todo_el_dia = 1 AND inicio_utc <= fin_utc) OR (inicio_utc < fin_utc)",
            name="ck_eventos_calendario_rango",
        ),
    )

    op.execute(
        sa.text(
            """
            INSERT INTO eventos_calendario_v16_down (
                id, usuario_id, tipo_evento, titulo, descripcion, ubicacion_texto,
                inicio_utc, fin_utc, todo_el_dia, bloquea_disponibilidad,
                referencia_entidad_id, recurrencia_rrule, exdates_json,
                recurrencia_padre_id, recurrence_instance_date, external_uid,
                color_hex, creado_en, actualizado_en
            )
            SELECT
                id, usuario_id, tipo_evento, titulo, descripcion, ubicacion_texto,
                inicio_utc, fin_utc, todo_el_dia, bloquea_disponibilidad,
                referencia_entidad_id, recurrencia_rrule, exdates_json,
                recurrencia_padre_id, recurrence_instance_date, external_uid,
                color_hex, creado_en, actualizado_en
            FROM eventos_calendario
            """
        )
    )

    op.drop_index("uq_eventos_calendario_usuario_ext_uid", table_name="eventos_calendario")
    op.drop_index("ix_eventos_calendario_tipo_ref", table_name="eventos_calendario")
    op.drop_index("ix_eventos_calendario_recurrencia_padre", table_name="eventos_calendario")
    op.drop_index("ix_eventos_calendario_usuario_rango", table_name="eventos_calendario")
    op.drop_table("eventos_calendario")
    op.rename_table("eventos_calendario_v16_down", "eventos_calendario")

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
