"""Phase 4 tables: Tasks (SIGA) activities, subtasks, attachments, versioned plans & history.

Revision ID: 20261208_0006
Revises: 20261208_0005
Create Date: 2026-12-08 13:10:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20261208_0006"
down_revision: str | Sequence[str] | None = "20261208_0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "actividades",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("usuario_id", sa.Integer(), nullable=False),
        sa.Column("asignatura_id", sa.Integer(), nullable=True),
        sa.Column("nombre", sa.String(length=240), nullable=False),
        sa.Column("objetivos", sa.Text(), nullable=False, server_default=""),
        sa.Column("categoria", sa.String(length=32), nullable=False, server_default="taller"),
        sa.Column("prioridad", sa.String(length=16), nullable=False, server_default="normal"),
        sa.Column("estado", sa.String(length=24), nullable=False, server_default="pendiente"),
        sa.Column("fecha_entrega", sa.Date(), nullable=False),
        sa.Column("hora_entrega", sa.Time(), nullable=True),
        sa.Column("tiempo_estimado_min", sa.Integer(), nullable=False, server_default=sa.text("90")),
        sa.Column(
            "tiempo_registrado_min", sa.Integer(), nullable=False, server_default=sa.text("0")
        ),
        sa.Column("notas", sa.Text(), nullable=False, server_default=""),
        sa.Column("duracion_sesion_preferida_min", sa.Integer(), nullable=True),
        sa.Column("confirmacion_cierre_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("creado_en", sa.DateTime(timezone=True), nullable=False),
        sa.Column("actualizado_en", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["usuario_id"], ["usuarios.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["asignatura_id"], ["asignaturas.id"], ondelete="SET NULL"),
        sa.CheckConstraint(
            "categoria IN ('consulta', 'taller', 'investigacion', 'estudio', "
            "'exposicion', 'proyecto', 'lectura', 'personalizada')",
            name="ck_actividades_categoria",
        ),
        sa.CheckConstraint(
            "prioridad IN ('baja', 'normal', 'alta', 'critica')",
            name="ck_actividades_prioridad",
        ),
        sa.CheckConstraint(
            "estado IN ('pendiente', 'en_desarrollo', 'finalizado')",
            name="ck_actividades_estado",
        ),
        sa.CheckConstraint("tiempo_estimado_min >= 15", name="ck_actividades_tiempo_estimado"),
        sa.CheckConstraint("tiempo_registrado_min >= 0", name="ck_actividades_tiempo_registrado"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_actividades_usuario_estado_entrega",
        "actividades",
        ["usuario_id", "estado", "fecha_entrega"],
        unique=False,
    )

    op.create_table(
        "subtareas_actividad",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("actividad_id", sa.Integer(), nullable=False),
        sa.Column("orden", sa.Integer(), nullable=False, server_default=sa.text("1")),
        sa.Column("titulo", sa.String(length=240), nullable=False),
        sa.Column("completada", sa.Boolean(), nullable=False, server_default=sa.text("0")),
        sa.ForeignKeyConstraint(["actividad_id"], ["actividades.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )

    op.create_table(
        "adjuntos_actividad",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("actividad_id", sa.Integer(), nullable=False),
        sa.Column(
            "modo_almacenamiento",
            sa.String(length=32),
            nullable=False,
            server_default="copia_gestionada",
        ),
        sa.Column("ruta_relativa", sa.Text(), nullable=False),
        sa.Column("nombre_original", sa.String(length=255), nullable=False),
        sa.Column("tamano_bytes", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("sha256", sa.String(length=64), nullable=False),
        sa.Column("creado_en", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["actividad_id"], ["actividades.id"], ondelete="CASCADE"),
        sa.CheckConstraint(
            "modo_almacenamiento IN ('copia_gestionada', 'enlace_externo')",
            name="ck_adjuntos_actividad_modo",
        ),
        sa.CheckConstraint("tamano_bytes >= 0", name="ck_adjuntos_actividad_tamano"),
        sa.PrimaryKeyConstraint("id"),
    )

    op.create_table(
        "planes_desarrollo",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("actividad_id", sa.Integer(), nullable=False),
        sa.Column("objetivo_general", sa.Text(), nullable=False, server_default=""),
        sa.Column("version_vigente_id", sa.Integer(), nullable=True),
        sa.Column(
            "origen_generacion", sa.String(length=24), nullable=False, server_default="plantilla"
        ),
        sa.Column("creado_en", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["actividad_id"], ["actividades.id"], ondelete="CASCADE"),
        sa.CheckConstraint(
            "origen_generacion IN ('plantilla', 'manual', 'ia')",
            name="ck_planes_desarrollo_origen",
        ),
        sa.UniqueConstraint("actividad_id"),
        sa.PrimaryKeyConstraint("id"),
    )

    op.create_table(
        "versiones_plan",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("plan_id", sa.Integer(), nullable=False),
        sa.Column("numero_version", sa.Integer(), nullable=False),
        sa.Column("version_origen_id", sa.Integer(), nullable=True),
        sa.Column("motivo_cambio", sa.Text(), nullable=False, server_default="Plan inicial"),
        sa.Column(
            "margen_aplicado_dias", sa.Integer(), nullable=False, server_default=sa.text("0")
        ),
        sa.Column("fecha_meta_planificacion", sa.Date(), nullable=False),
        sa.Column("creado_en", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["plan_id"], ["planes_desarrollo.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["version_origen_id"], ["versiones_plan.id"], ondelete="SET NULL"),
        sa.UniqueConstraint("plan_id", "numero_version", name="uq_versiones_plan_num"),
        sa.CheckConstraint("numero_version >= 1", name="ck_versiones_plan_num_pos"),
        sa.CheckConstraint("margen_aplicado_dias >= 0", name="ck_versiones_plan_margen_pos"),
        sa.PrimaryKeyConstraint("id"),
    )

    with op.batch_alter_table("planes_desarrollo", recreate="always") as batch_op:
        batch_op.create_foreign_key(
            "fk_planes_desarrollo_version_vigente",
            "versiones_plan",
            ["version_vigente_id"],
            ["id"],
            ondelete="SET NULL",
        )

    op.create_table(
        "etapas_plan",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("version_plan_id", sa.Integer(), nullable=False),
        sa.Column("orden", sa.Integer(), nullable=False, server_default=sa.text("1")),
        sa.Column("titulo", sa.String(length=220), nullable=False),
        sa.Column("descripcion", sa.Text(), nullable=False, server_default=""),
        sa.Column("resultado_esperado", sa.Text(), nullable=False, server_default=""),
        sa.ForeignKeyConstraint(["version_plan_id"], ["versiones_plan.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )

    op.create_table(
        "jornadas_plan",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("version_plan_id", sa.Integer(), nullable=False),
        sa.Column("etapa_id", sa.Integer(), nullable=True),
        sa.Column("orden", sa.Integer(), nullable=False, server_default=sa.text("1")),
        sa.Column("titulo", sa.String(length=240), nullable=False),
        sa.Column("fecha_sugerida", sa.Date(), nullable=True),
        sa.Column(
            "duracion_estimada_min", sa.Integer(), nullable=False, server_default=sa.text("60")
        ),
        sa.Column("resultado_esperado", sa.Text(), nullable=False, server_default=""),
        sa.Column("estado", sa.String(length=24), nullable=False, server_default="pendiente"),
        sa.Column("notas", sa.Text(), nullable=False, server_default=""),
        sa.Column("completada_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("tiempo_real_min", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.ForeignKeyConstraint(["version_plan_id"], ["versiones_plan.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["etapa_id"], ["etapas_plan.id"], ondelete="SET NULL"),
        sa.CheckConstraint(
            "estado IN ('pendiente', 'en_desarrollo', 'completada', 'reprogramada')",
            name="ck_jornadas_plan_estado",
        ),
        sa.CheckConstraint("duracion_estimada_min >= 15", name="ck_jornadas_plan_duracion"),
        sa.CheckConstraint("tiempo_real_min >= 0", name="ck_jornadas_plan_tiempo_real"),
        sa.PrimaryKeyConstraint("id"),
    )

    op.create_table(
        "instrucciones_plan",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("jornada_id", sa.Integer(), nullable=False),
        sa.Column("orden", sa.Integer(), nullable=False, server_default=sa.text("1")),
        sa.Column("contenido", sa.Text(), nullable=False),
        sa.Column("completada", sa.Boolean(), nullable=False, server_default=sa.text("0")),
        sa.ForeignKeyConstraint(["jornada_id"], ["jornadas_plan.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )

    op.create_table(
        "sesiones_trabajo",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("jornada_id", sa.Integer(), nullable=False),
        sa.Column("evento_calendario_id", sa.Integer(), nullable=True),
        sa.Column("inicio_utc", sa.DateTime(timezone=True), nullable=False),
        sa.Column("fin_utc", sa.DateTime(timezone=True), nullable=False),
        sa.Column("duracion_min", sa.Integer(), nullable=False),
        sa.Column("estado", sa.String(length=24), nullable=False, server_default="programada"),
        sa.Column("tiempo_real_min", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.ForeignKeyConstraint(["jornada_id"], ["jornadas_plan.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["evento_calendario_id"], ["eventos_calendario.id"], ondelete="SET NULL"
        ),
        sa.CheckConstraint(
            "estado IN ('programada', 'en_curso', 'completada', 'reprogramada', 'cancelada')",
            name="ck_sesiones_trabajo_estado",
        ),
        sa.CheckConstraint("inicio_utc < fin_utc", name="ck_sesiones_trabajo_rango"),
        sa.CheckConstraint("duracion_min >= 15", name="ck_sesiones_trabajo_duracion"),
        sa.CheckConstraint("tiempo_real_min >= 0", name="ck_sesiones_trabajo_tiempo_real"),
        sa.PrimaryKeyConstraint("id"),
    )

    op.create_table(
        "historial_estados",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("entidad_tipo", sa.String(length=32), nullable=False),
        sa.Column("entidad_id", sa.Integer(), nullable=False),
        sa.Column("estado_anterior", sa.String(length=32), nullable=False),
        sa.Column("estado_nuevo", sa.String(length=32), nullable=False),
        sa.Column("origen", sa.String(length=24), nullable=False, server_default="manual"),
        sa.Column("nota", sa.Text(), nullable=False, server_default=""),
        sa.Column("registrado_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "origen IN ('manual', 'automatico', 'replanificacion', 'assisgo')",
            name="ck_historial_estados_origen",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_historial_estados_entidad",
        "historial_estados",
        ["entidad_tipo", "entidad_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_historial_estados_entidad", table_name="historial_estados")
    op.drop_table("historial_estados")
    op.drop_table("sesiones_trabajo")
    op.drop_table("instrucciones_plan")
    op.drop_table("jornadas_plan")
    op.drop_table("etapas_plan")
    with op.batch_alter_table("planes_desarrollo", recreate="always") as batch_op:
        batch_op.drop_constraint("fk_planes_desarrollo_version_vigente", type_="foreignkey")
    op.drop_table("versiones_plan")
    op.drop_table("planes_desarrollo")
    op.drop_table("adjuntos_actividad")
    op.drop_table("subtareas_actividad")
    op.drop_index("ix_actividades_usuario_estado_entrega", table_name="actividades")
    op.drop_table("actividades")
