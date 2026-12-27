"""Phase 7 (Auditoria 5 H-02 ampliacion): persistencia de respuesta ICS en registros_sincronizacion.

Revision ID: 20261225_0016
Revises: 20261225_0015
Create Date: 2026-12-25 13:05:00

Cambios no destructivos:
- Agrega columnas anulables en `registros_sincronizacion` para persistir la respuesta ICS
  descargada antes de parsearla/aplicarla (`response_status_code`, `response_not_modified`,
  `response_etag`, `response_last_modified`, `response_payload_bytes`, `response_persisted_at`).
- Permite recuperar corridas interrumpidas sin volver a descargar el feed externo.
- Preserva 100% de las filas existentes tanto en `upgrade()` como en `downgrade()`.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20261225_0016"
down_revision: str | Sequence[str] | None = "20261225_0015"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "registros_sincronizacion",
        sa.Column("response_status_code", sa.Integer(), nullable=True),
    )
    op.add_column(
        "registros_sincronizacion",
        sa.Column("response_not_modified", sa.Boolean(), nullable=True),
    )
    op.add_column(
        "registros_sincronizacion",
        sa.Column("response_etag", sa.String(length=255), nullable=True),
    )
    op.add_column(
        "registros_sincronizacion",
        sa.Column("response_last_modified", sa.String(length=128), nullable=True),
    )
    op.add_column(
        "registros_sincronizacion",
        sa.Column("response_payload_bytes", sa.LargeBinary(), nullable=True),
    )
    op.add_column(
        "registros_sincronizacion",
        sa.Column("response_persisted_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.create_table(
        "registros_sincronizacion_v3_down",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column(
            "conexion_id",
            sa.Integer(),
            sa.ForeignKey("conexiones_externas.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("tipo_disparo", sa.String(length=24), nullable=False, server_default="manual"),
        sa.Column("iniciado_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finalizado_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("estado", sa.String(length=16), nullable=False, server_default="running"),
        sa.Column("creados", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("actualizados", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("eliminados", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("rechazados", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("omitidos", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("detalle_errores_json", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("idempotency_key", sa.String(length=64), nullable=True),
        sa.Column("assisgo_operation_id", sa.Integer(), nullable=True),
        sa.CheckConstraint(
            "estado IN ('running', 'success', 'not_modified', 'partial', 'failed')",
            name="ck_registros_sync_estado_v2",
        ),
        sa.CheckConstraint("creados >= 0", name="ck_registros_sync_creados"),
        sa.CheckConstraint("actualizados >= 0", name="ck_registros_sync_actualizados"),
        sa.CheckConstraint("eliminados >= 0", name="ck_registros_sync_eliminados"),
        sa.CheckConstraint("rechazados >= 0", name="ck_registros_sync_rechazados"),
        sa.CheckConstraint("omitidos >= 0", name="ck_registros_sync_omitidos"),
        sa.UniqueConstraint("idempotency_key", name="uq_registros_sync_idempotency_key"),
    )

    op.execute(
        sa.text(
            """
            INSERT INTO registros_sincronizacion_v3_down (
                id, conexion_id, tipo_disparo, iniciado_at, finalizado_at,
                estado, creados, actualizados, eliminados, rechazados, omitidos,
                detalle_errores_json, idempotency_key, assisgo_operation_id
            )
            SELECT
                id, conexion_id, tipo_disparo, iniciado_at, finalizado_at,
                estado, creados, actualizados, eliminados, rechazados, omitidos,
                detalle_errores_json, idempotency_key, assisgo_operation_id
            FROM registros_sincronizacion
            """
        )
    )

    op.drop_index("ix_registros_sync_assisgo_op", table_name="registros_sincronizacion")
    op.drop_index("ix_registros_sync_conn_inicio", table_name="registros_sincronizacion")
    op.drop_table("registros_sincronizacion")
    op.rename_table("registros_sincronizacion_v3_down", "registros_sincronizacion")
    op.create_index(
        "ix_registros_sync_conn_inicio",
        "registros_sincronizacion",
        ["conexion_id", "iniciado_at"],
        unique=False,
    )
    op.create_index(
        "ix_registros_sync_assisgo_op",
        "registros_sincronizacion",
        ["assisgo_operation_id"],
        unique=False,
    )
