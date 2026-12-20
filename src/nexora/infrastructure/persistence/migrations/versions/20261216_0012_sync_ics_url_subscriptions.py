"""Phase 6 (Sync v2 — sin OAuth): migracion no destructiva de conexiones_externas y registros_sincronizacion.

Revision ID: 20261216_0012
Revises: 20261216_0011
Create Date: 2026-12-16 13:40:00

Garantias de integridad (H-01):
- Preserva 100% de registros compatibles de `conexiones_externas` (`proveedor='ics'` -> `'ics_url'`).
- Gestiona explicitamente registros OAuth incompatibles (`proveedor='google_calendar'`): los conserva
  pausados (`habilitada=0`, `estado='pausada'`) con aviso explicito de migracion y archiva sus
  metadatos OAuth originales en `sync_legacy_0011_conexiones_archive` para evitar perdidas silenciosas.
- Archiva `eventos_externos` en `sync_legacy_0011_eventos_archive` sin tocar jamas `eventos_calendario`.
- Preserva todo el historial de `registros_sincronizacion` y sus FKs (`conexion_id`) con sus IDs exactos.
- `downgrade()` reconstruye el esquema 0011 preservando datos vigentes y restaurando metadatos archivados
  sin perdida silenciosa y permitiendo re-upgrade idempotente sin duplicados.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20261216_0012"
down_revision: str | Sequence[str] | None = "20261216_0011"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_OAUTH_MIGRATION_NOTICE = (
    "Conexión OAuth heredada de revisión 0011 (incompatible con v1.2.1 sin OAuth). "
    "Pega tu enlace iCal (.ics) en Sync para reactivarla."
)


def upgrade() -> None:
    # 1. Tablas de archivo explicito para datos incompatibles de 0011 (trazabilidad + downgrade sin perdida)
    op.create_table(
        "sync_legacy_0011_conexiones_archive",
        sa.Column("conexion_id", sa.Integer(), primary_key=True),
        sa.Column("proveedor_original", sa.String(length=32), nullable=False),
        sa.Column("cuenta_email", sa.String(length=200), nullable=False, server_default=""),
        sa.Column("auth_mode", sa.String(length=32), nullable=False, server_default="byo_client_secret"),
        sa.Column("calendar_target_id", sa.String(length=255), nullable=True),
        sa.Column("calendar_target_name", sa.String(length=200), nullable=False, server_default=""),
        sa.Column("estado_original", sa.String(length=24), nullable=False),
    )

    op.create_table(
        "sync_legacy_0011_eventos_archive",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("conexion_id", sa.Integer(), nullable=False),
        sa.Column("evento_calendario_id", sa.Integer(), nullable=True),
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
    )

    op.create_table(
        "sync_legacy_0011_registros_archive",
        sa.Column("registro_id", sa.Integer(), primary_key=True),
        sa.Column("creados_original", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("importados_original", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("cancelados_original", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("conflictos_original", sa.Integer(), nullable=False, server_default="0"),
    )

    # 2. Respaldar metadatos originales de 0011 antes de transformar esquema
    op.execute(
        sa.text(
            """
            INSERT INTO sync_legacy_0011_conexiones_archive (
                conexion_id, proveedor_original, cuenta_email, auth_mode,
                calendar_target_id, calendar_target_name, estado_original
            )
            SELECT
                id, proveedor, cuenta_email, auth_mode,
                calendar_target_id, calendar_target_name, estado
            FROM conexiones_externas
            """
        )
    )
    op.execute(
        sa.text(
            """
            INSERT INTO sync_legacy_0011_eventos_archive (
                id, conexion_id, evento_calendario_id, external_calendar_id,
                external_event_id, generation_seq, nexora_uid, direction,
                entidad_tipo, titulo_resumen, etag, payload_hash, sync_status,
                local_snapshot_json, remote_snapshot_json, conflict_reason,
                last_error, last_synced_at, updated_at
            )
            SELECT
                id, conexion_id, evento_calendario_id, external_calendar_id,
                external_event_id, generation_seq, nexora_uid, direction,
                entidad_tipo, titulo_resumen, etag, payload_hash, sync_status,
                local_snapshot_json, remote_snapshot_json, conflict_reason,
                last_error, last_synced_at, updated_at
            FROM eventos_externos
            """
        )
    )
    op.execute(
        sa.text(
            """
            INSERT INTO sync_legacy_0011_registros_archive (
                registro_id, creados_original, importados_original,
                cancelados_original, conflictos_original
            )
            SELECT id, creados, importados, cancelados, conflictos
            FROM registros_sincronizacion
            """
        )
    )

    # 3. Staging temporal de registros_sincronizacion (sin FKs para permitir swap seguro con foreign_keys=ON)
    op.create_table(
        "_tmp_registros_sync_0012",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("conexion_id", sa.Integer(), nullable=False),
        sa.Column("tipo_disparo", sa.String(length=24), nullable=False),
        sa.Column("iniciado_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finalizado_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("estado", sa.String(length=16), nullable=False),
        sa.Column("creados", sa.Integer(), nullable=False),
        sa.Column("actualizados", sa.Integer(), nullable=False),
        sa.Column("eliminados", sa.Integer(), nullable=False),
        sa.Column("rechazados", sa.Integer(), nullable=False),
        sa.Column("omitidos", sa.Integer(), nullable=False),
        sa.Column("detalle_errores_json", sa.Text(), nullable=False),
    )
    op.execute(
        sa.text(
            """
            INSERT INTO _tmp_registros_sync_0012 (
                id, conexion_id, tipo_disparo, iniciado_at, finalizado_at,
                estado, creados, actualizados, eliminados, rechazados,
                omitidos, detalle_errores_json
            )
            SELECT
                id,
                conexion_id,
                tipo_disparo,
                iniciado_at,
                finalizado_at,
                CASE
                    WHEN estado IN ('running', 'success', 'not_modified', 'partial', 'failed')
                        THEN estado
                    ELSE 'failed'
                END,
                MAX(0, creados + importados),
                MAX(0, actualizados),
                MAX(0, cancelados),
                MAX(0, conflictos),
                MAX(0, omitidos),
                detalle_errores_json
            FROM registros_sincronizacion
            """
        )
    )

    # 4. Construir conexiones_externas_v2 preservando IDs, compatibles (ics->ics_url) e incompatibles (pausadas)
    op.create_table(
        "conexiones_externas_v2",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column(
            "usuario_id",
            sa.Integer(),
            sa.ForeignKey("usuarios.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("proveedor", sa.String(length=32), nullable=False, server_default="google_ical"),
        sa.Column("cuenta_etiqueta", sa.String(length=160), nullable=False, server_default=""),
        sa.Column("keyring_ref_id", sa.String(length=120), nullable=False),
        sa.Column("url_masked", sa.String(length=255), nullable=False, server_default=""),
        sa.Column("color_hex", sa.String(length=16), nullable=False, server_default="#0E7490"),
        sa.Column("habilitada", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("estado", sa.String(length=24), nullable=False, server_default="activa"),
        sa.Column("etag_http", sa.String(length=255), nullable=True),
        sa.Column("last_modified_http", sa.String(length=128), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=False, server_default=""),
        sa.Column("last_sync_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "proveedor IN ('google_ical', 'outlook_ical', 'apple_ical', 'ics_url')",
            name="ck_conexiones_externas_proveedor_v2",
        ),
        sa.CheckConstraint(
            "estado IN ('activa', 'pausada', 'error')",
            name="ck_conexiones_externas_estado_v2",
        ),
        sa.UniqueConstraint("keyring_ref_id", name="uq_conexiones_externas_keyring_ref"),
    )

    op.execute(
        sa.text(
            """
            INSERT INTO conexiones_externas_v2 (
                id, usuario_id, proveedor, cuenta_etiqueta, keyring_ref_id,
                url_masked, color_hex, habilitada, estado, etag_http,
                last_modified_http, last_error, last_sync_at, created_at, updated_at
            )
            SELECT
                id,
                usuario_id,
                CASE
                    WHEN proveedor = 'ics' THEN 'ics_url'
                    ELSE 'google_ical'
                END,
                CASE
                    WHEN TRIM(cuenta_etiqueta) <> '' THEN cuenta_etiqueta
                    WHEN TRIM(cuenta_email) <> '' THEN cuenta_email
                    ELSE 'Calendario migrado'
                END,
                keyring_ref_id,
                CASE
                    WHEN proveedor = 'ics' THEN
                        CASE
                            WHEN calendar_target_name IS NOT NULL AND TRIM(calendar_target_name) <> ''
                                THEN SUBSTR(calendar_target_name, 1, 255)
                            ELSE 'https://••••.ics'
                        END
                    ELSE '[Migrada desde OAuth — requiere enlace iCal]'
                END,
                '#0E7490',
                CASE
                    WHEN proveedor = 'ics' AND estado <> 'desconectada' THEN 1
                    ELSE 0
                END,
                CASE
                    WHEN proveedor = 'ics' AND estado = 'conectada' THEN 'activa'
                    WHEN proveedor = 'ics' AND estado = 'reauth_required' THEN 'error'
                    ELSE 'pausada'
                END,
                NULL,
                NULL,
                CASE
                    WHEN proveedor = 'ics' THEN ''
                    ELSE :oauth_notice
                END,
                last_sync_at,
                created_at,
                updated_at
            FROM conexiones_externas
            """
        ).bindparams(oauth_notice=_OAUTH_MIGRATION_NOTICE)
    )

    # 5. Retirar tablas 0011 en orden seguro (hijas primero; eventos_calendario jamas se modifica)
    op.drop_index("ix_eventos_externos_ev_cal", table_name="eventos_externos")
    op.drop_index("ix_eventos_externos_conn_status", table_name="eventos_externos")
    op.drop_index("ix_eventos_externos_conn_uid", table_name="eventos_externos")
    op.drop_table("eventos_externos")

    op.drop_index("ix_registros_sync_conn_inicio", table_name="registros_sincronizacion")
    op.drop_table("registros_sincronizacion")

    op.drop_index("ix_conexiones_externas_usuario_prov", table_name="conexiones_externas")
    op.drop_table("conexiones_externas")

    # 6. Promover conexiones_externas_v2 -> conexiones_externas y reconstruir registros_sincronizacion
    op.rename_table("conexiones_externas_v2", "conexiones_externas")
    op.create_index(
        "ix_conexiones_externas_usuario_prov",
        "conexiones_externas",
        ["usuario_id", "proveedor"],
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
        sa.Column("eliminados", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("rechazados", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("omitidos", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("detalle_errores_json", sa.Text(), nullable=False, server_default="[]"),
        sa.CheckConstraint(
            "estado IN ('running', 'success', 'not_modified', 'partial', 'failed')",
            name="ck_registros_sync_estado_v2",
        ),
        sa.CheckConstraint("creados >= 0", name="ck_registros_sync_creados"),
        sa.CheckConstraint("actualizados >= 0", name="ck_registros_sync_actualizados"),
        sa.CheckConstraint("eliminados >= 0", name="ck_registros_sync_eliminados"),
        sa.CheckConstraint("rechazados >= 0", name="ck_registros_sync_rechazados"),
        sa.CheckConstraint("omitidos >= 0", name="ck_registros_sync_omitidos"),
    )
    op.execute(
        sa.text(
            """
            INSERT INTO registros_sincronizacion (
                id, conexion_id, tipo_disparo, iniciado_at, finalizado_at,
                estado, creados, actualizados, eliminados, rechazados,
                omitidos, detalle_errores_json
            )
            SELECT
                id, conexion_id, tipo_disparo, iniciado_at, finalizado_at,
                estado, creados, actualizados, eliminados, rechazados,
                omitidos, detalle_errores_json
            FROM _tmp_registros_sync_0012
            """
        )
    )
    op.drop_table("_tmp_registros_sync_0012")
    op.create_index(
        "ix_registros_sync_conn_inicio",
        "registros_sincronizacion",
        ["conexion_id", "iniciado_at"],
        unique=False,
    )


def downgrade() -> None:
    # 1. Staging de datos actuales v2 antes de reconstruir tablas 0011
    op.create_table(
        "_tmp_registros_sync_0011_down",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("conexion_id", sa.Integer(), nullable=False),
        sa.Column("tipo_disparo", sa.String(length=24), nullable=False),
        sa.Column("iniciado_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finalizado_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("estado", sa.String(length=16), nullable=False),
        sa.Column("creados", sa.Integer(), nullable=False),
        sa.Column("actualizados", sa.Integer(), nullable=False),
        sa.Column("cancelados", sa.Integer(), nullable=False),
        sa.Column("importados", sa.Integer(), nullable=False),
        sa.Column("conflictos", sa.Integer(), nullable=False),
        sa.Column("omitidos", sa.Integer(), nullable=False),
        sa.Column("detalle_errores_json", sa.Text(), nullable=False),
    )
    op.execute(
        sa.text(
            """
            INSERT INTO _tmp_registros_sync_0011_down (
                id, conexion_id, tipo_disparo, iniciado_at, finalizado_at,
                estado, creados, actualizados, cancelados, importados,
                conflictos, omitidos, detalle_errores_json
            )
            SELECT
                r.id,
                r.conexion_id,
                r.tipo_disparo,
                r.iniciado_at,
                r.finalizado_at,
                CASE
                    WHEN r.estado = 'not_modified' THEN 'success'
                    WHEN r.estado IN ('running', 'success', 'partial', 'failed') THEN r.estado
                    ELSE 'failed'
                END,
                COALESCE(a.creados_original, r.creados),
                r.actualizados,
                COALESCE(a.cancelados_original, r.eliminados),
                COALESCE(a.importados_original, 0),
                COALESCE(a.conflictos_original, r.rechazados),
                r.omitidos,
                r.detalle_errores_json
            FROM registros_sincronizacion r
            LEFT JOIN sync_legacy_0011_registros_archive a ON a.registro_id = r.id
            """
        )
    )

    op.create_table(
        "conexiones_externas_v1",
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
    op.execute(
        sa.text(
            """
            INSERT INTO conexiones_externas_v1 (
                id, usuario_id, proveedor, cuenta_etiqueta, cuenta_email,
                keyring_ref_id, auth_mode, calendar_target_id, calendar_target_name,
                estado, last_sync_at, created_at, updated_at
            )
            SELECT
                c.id,
                c.usuario_id,
                COALESCE(
                    a.proveedor_original,
                    CASE WHEN c.proveedor = 'google_ical' THEN 'google_calendar' ELSE 'ics' END
                ),
                c.cuenta_etiqueta,
                COALESCE(a.cuenta_email, ''),
                c.keyring_ref_id,
                COALESCE(a.auth_mode, 'byo_client_secret'),
                a.calendar_target_id,
                COALESCE(a.calendar_target_name, SUBSTR(c.url_masked, 1, 200)),
                COALESCE(
                    a.estado_original,
                    CASE
                        WHEN c.estado = 'activa' THEN 'conectada'
                        WHEN c.estado = 'error' THEN 'reauth_required'
                        ELSE 'desconectada'
                    END
                ),
                c.last_sync_at,
                c.created_at,
                c.updated_at
            FROM conexiones_externas c
            LEFT JOIN sync_legacy_0011_conexiones_archive a ON a.conexion_id = c.id
            """
        )
    )

    # 2. Reemplazar tablas v2 por tablas 0011 preservando todos los registros
    op.drop_index("ix_registros_sync_conn_inicio", table_name="registros_sincronizacion")
    op.drop_table("registros_sincronizacion")
    op.drop_index("ix_conexiones_externas_usuario_prov", table_name="conexiones_externas")
    op.drop_table("conexiones_externas")

    op.rename_table("conexiones_externas_v1", "conexiones_externas")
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
    op.execute(
        sa.text(
            """
            INSERT INTO eventos_externos (
                id, conexion_id, evento_calendario_id, external_calendar_id,
                external_event_id, generation_seq, nexora_uid, direction,
                entidad_tipo, titulo_resumen, etag, payload_hash, sync_status,
                local_snapshot_json, remote_snapshot_json, conflict_reason,
                last_error, last_synced_at, updated_at
            )
            SELECT
                e.id,
                e.conexion_id,
                CASE
                    WHEN e.evento_calendario_id IS NOT NULL
                         AND EXISTS (SELECT 1 FROM eventos_calendario ec WHERE ec.id = e.evento_calendario_id)
                        THEN e.evento_calendario_id
                    ELSE NULL
                END,
                e.external_calendar_id,
                e.external_event_id,
                e.generation_seq,
                e.nexora_uid,
                e.direction,
                e.entidad_tipo,
                e.titulo_resumen,
                e.etag,
                e.payload_hash,
                e.sync_status,
                e.local_snapshot_json,
                e.remote_snapshot_json,
                e.conflict_reason,
                e.last_error,
                e.last_synced_at,
                e.updated_at
            FROM sync_legacy_0011_eventos_archive e
            WHERE EXISTS (SELECT 1 FROM conexiones_externas c WHERE c.id = e.conexion_id)
            """
        )
    )
    op.create_index("ix_eventos_externos_conn_uid", "eventos_externos", ["conexion_id", "nexora_uid"])
    op.create_index("ix_eventos_externos_conn_status", "eventos_externos", ["conexion_id", "sync_status"])
    op.create_index("ix_eventos_externos_ev_cal", "eventos_externos", ["evento_calendario_id"])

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
    op.execute(
        sa.text(
            """
            INSERT INTO registros_sincronizacion (
                id, conexion_id, tipo_disparo, iniciado_at, finalizado_at,
                estado, creados, actualizados, cancelados, importados,
                conflictos, omitidos, detalle_errores_json
            )
            SELECT
                id, conexion_id, tipo_disparo, iniciado_at, finalizado_at,
                estado, creados, actualizados, cancelados, importados,
                conflictos, omitidos, detalle_errores_json
            FROM _tmp_registros_sync_0011_down
            """
        )
    )
    op.drop_table("_tmp_registros_sync_0011_down")
    op.create_index(
        "ix_registros_sync_conn_inicio",
        "registros_sincronizacion",
        ["conexion_id", "iniciado_at"],
    )

    # 3. Limpiar tablas de archivo 0011 para permitir re-upgrade limpio e idempotente
    op.drop_table("sync_legacy_0011_registros_archive")
    op.drop_table("sync_legacy_0011_eventos_archive")
    op.drop_table("sync_legacy_0011_conexiones_archive")
