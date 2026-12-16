"""Phase 6 (Sync): add conexiones_externas, eventos_externos, registros_sincronizacion, configuraciones_notificacion.

Revision ID: 20261216_0011
Revises: 20261214_0010
Create Date: 2026-12-16 12:30:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20261216_0011"
down_revision: str | Sequence[str] | None = "20261214_0010"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "conexiones_externas",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column(
            "usuario_id",
            sa.Integer(),
            sa.ForeignKey("usuarios.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("proveedor", sa.String(length=32), nullable=False, server_default="google_calendar"),
        sa.Column("cuenta_etiqueta", sa.String(length=160), nullable=False, server_default=""),
        sa.Column("cuenta_email", sa.String(length=200), nullable=False, server_default=""),
        sa.Column("keyring_ref_id", sa.String(length=120), nullable=False),
        sa.Column("auth_mode", sa.String(length=32), nullable=False, server_default="byo_client_secret"),
        sa.Column("calendar_target_id", sa.String(length=255), nullable=True),
        sa.Column("calendar_target_name", sa.String(length=200), nullable=False, server_default=""),
        sa.Column("estado", sa.String(length=24), nullable=False, server_default="conectada"),
        sa.Column("last_sync_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "proveedor IN ('google_calendar', 'ics')",
            name="ck_conexiones_externas_proveedor",
        ),
        sa.CheckConstraint(
            "auth_mode IN ('byo_client_secret', 'distributed')",
            name="ck_conexiones_externas_auth_mode",
        ),
        sa.CheckConstraint(
            "estado IN ('conectada', 'reauth_required', 'desconectada')",
            name="ck_conexiones_externas_estado",
        ),
        sa.UniqueConstraint("keyring_ref_id", name="uq_conexiones_externas_keyring_ref"),
    )
    op.create_index(
        "ix_conexiones_externas_usuario_prov",
        "conexiones_externas",
        ["usuario_id", "proveedor"],
        unique=False,
    )

    op.create_table(
        "eventos_externos",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column(
            "conexion_id",
            sa.Integer(),
            sa.ForeignKey("conexiones_externas.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "evento_calendario_id",
            sa.Integer(),
            sa.ForeignKey("eventos_calendario.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("external_calendar_id", sa.String(length=255), nullable=False),
        sa.Column("external_event_id", sa.String(length=255), nullable=False),
        sa.Column("generation_seq", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("nexora_uid", sa.String(length=255), nullable=False),
        sa.Column("direction", sa.String(length=16), nullable=False, server_default="outbound"),
        sa.Column("entidad_tipo", sa.String(length=32), nullable=False, server_default="sesion_trabajo"),
        sa.Column("titulo_resumen", sa.String(length=240), nullable=False, server_default=""),
        sa.Column("etag", sa.String(length=255), nullable=True),
        sa.Column("payload_hash", sa.String(length=64), nullable=False, server_default=""),
        sa.Column("sync_status", sa.String(length=24), nullable=False, server_default="pending_push"),
        sa.Column("local_snapshot_json", sa.Text(), nullable=False, server_default="{}"),
        sa.Column("remote_snapshot_json", sa.Text(), nullable=False, server_default="{}"),
        sa.Column("conflict_reason", sa.Text(), nullable=False, server_default=""),
        sa.Column("last_error", sa.Text(), nullable=False, server_default=""),
        sa.Column("last_synced_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint(
            "conexion_id",
            "external_calendar_id",
            "external_event_id",
            name="uq_eventos_externos_conn_cal_evt",
        ),
        sa.CheckConstraint(
            "direction IN ('outbound', 'inbound')",
            name="ck_eventos_externos_direction",
        ),
        sa.CheckConstraint(
            "sync_status IN ('synced', 'pending_push', 'in_flight_create', "
            "'uncertain_network', 'conflict', 'deleted_remotely')",
            name="ck_eventos_externos_status",
        ),
        sa.CheckConstraint("generation_seq >= 0", name="ck_eventos_externos_gen_seq"),
    )
    op.create_index(
        "ix_eventos_externos_conn_uid",
        "eventos_externos",
        ["conexion_id", "nexora_uid"],
        unique=False,
    )
    op.create_index(
        "ix_eventos_externos_conn_status",
        "eventos_externos",
        ["conexion_id", "sync_status"],
        unique=False,
    )
    op.create_index(
        "ix_eventos_externos_ev_cal",
        "eventos_externos",
        ["evento_calendario_id"],
        unique=False,
    )

    op.create_table(
        "registros_sincronizacion",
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
        sa.Column("cancelados", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("importados", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("conflictos", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("omitidos", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("detalle_errores_json", sa.Text(), nullable=False, server_default="[]"),
        sa.CheckConstraint(
            "estado IN ('running', 'success', 'partial', 'failed')",
            name="ck_registros_sync_estado",
        ),
        sa.CheckConstraint("creados >= 0", name="ck_registros_sync_creados"),
        sa.CheckConstraint("actualizados >= 0", name="ck_registros_sync_actualizados"),
        sa.CheckConstraint("cancelados >= 0", name="ck_registros_sync_cancelados"),
        sa.CheckConstraint("importados >= 0", name="ck_registros_sync_importados"),
        sa.CheckConstraint("conflictos >= 0", name="ck_registros_sync_conflictos"),
        sa.CheckConstraint("omitidos >= 0", name="ck_registros_sync_omitidos"),
    )
    op.create_index(
        "ix_registros_sync_conn_inicio",
        "registros_sincronizacion",
        ["conexion_id", "iniciado_at"],
        unique=False,
    )

    op.create_table(
        "configuraciones_notificacion",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("entidad_tipo", sa.String(length=32), nullable=False),
        sa.Column("entidad_id", sa.Integer(), nullable=False),
        sa.Column("habilitada", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("anticipacion_min", sa.Integer(), nullable=False, server_default="5"),
        sa.Column("canal", sa.String(length=20), nullable=False, server_default="ambos"),
        sa.UniqueConstraint("entidad_tipo", "entidad_id", name="uq_config_notif_entidad"),
        sa.CheckConstraint(
            "canal IN ('google_popup', 'desktop', 'ambos')",
            name="ck_config_notif_canal",
        ),
        sa.CheckConstraint(
            "anticipacion_min >= 0 AND anticipacion_min <= 1440",
            name="ck_config_notif_anticipacion",
        ),
    )
    op.create_index(
        "ix_config_notif_entidad",
        "configuraciones_notificacion",
        ["entidad_tipo", "entidad_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_config_notif_entidad", table_name="configuraciones_notificacion")
    op.drop_table("configuraciones_notificacion")
    op.drop_index("ix_registros_sync_conn_inicio", table_name="registros_sincronizacion")
    op.drop_table("registros_sincronizacion")
    op.drop_index("ix_eventos_externos_ev_cal", table_name="eventos_externos")
    op.drop_index("ix_eventos_externos_conn_status", table_name="eventos_externos")
    op.drop_index("ix_eventos_externos_conn_uid", table_name="eventos_externos")
    op.drop_table("eventos_externos")
    op.drop_index("ix_conexiones_externas_usuario_prov", table_name="conexiones_externas")
    op.drop_table("conexiones_externas")
