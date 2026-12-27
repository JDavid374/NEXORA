"""Phase 1 academic ingestion, co-teaching and historical matching tables.

Revision ID: 20261206_0002
Revises: 20261206_0001
Create Date: 2026-12-06 11:20:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20261206_0002"
down_revision: str | Sequence[str] | None = "20261206_0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "periodos_academicos",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("codigo", sa.String(length=32), nullable=False),
        sa.Column("anio", sa.Integer(), nullable=False),
        sa.Column("semestre", sa.Integer(), nullable=False),
        sa.Column("programa", sa.String(length=160), nullable=False),
        sa.Column("pensum", sa.String(length=80), nullable=False),
        sa.Column("unidad_regional", sa.String(length=160), nullable=False),
        sa.Column("metodologia", sa.String(length=64), nullable=False),
        sa.Column("nivel", sa.String(length=64), nullable=False),
        sa.Column("modalidad", sa.String(length=64), nullable=False),
        sa.Column("es_objetivo", sa.Boolean(), nullable=False),
        sa.Column("es_historico", sa.Boolean(), nullable=False),
        sa.Column("fecha_inicio", sa.Date(), nullable=True),
        sa.Column("fecha_fin", sa.Date(), nullable=True),
        sa.Column("creado_en", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_periodos_academicos")),
        sa.UniqueConstraint(
            "codigo", "programa", "pensum", name="uq_periodo_codigo_prog_pensum"
        ),
    )

    op.create_table(
        "asignaturas",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("codigo", sa.String(length=24), nullable=False),
        sa.Column("nombre", sa.String(length=200), nullable=False),
        sa.Column("estado", sa.String(length=32), nullable=False),
        sa.Column("es_especial_upc", sa.Boolean(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_asignaturas")),
        sa.UniqueConstraint("codigo", name=op.f("uq_asignaturas_codigo")),
    )

    op.create_table(
        "docentes",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("identificacion", sa.String(length=32), nullable=False),
        sa.Column("nombre_completo", sa.String(length=200), nullable=True),
        sa.Column("origen_registro", sa.String(length=64), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_docentes")),
        sa.UniqueConstraint("identificacion", name=op.f("uq_docentes_identificacion")),
    )

    op.create_table(
        "ubicaciones",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("nombre_original", sa.String(length=160), nullable=False),
        sa.Column("nombre_canonico", sa.String(length=160), nullable=False),
        sa.Column("zona_sede", sa.String(length=48), nullable=False),
        sa.Column("es_nref", sa.Boolean(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_ubicaciones")),
        sa.UniqueConstraint("nombre_canonico", name=op.f("uq_ubicaciones_nombre_canonico")),
    )

    op.create_table(
        "grupos",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("periodo_id", sa.Integer(), nullable=False),
        sa.Column("asignatura_id", sa.Integer(), nullable=False),
        sa.Column("numero_grupo", sa.String(length=16), nullable=False),
        sa.Column("etiqueta_sede", sa.String(length=120), nullable=False),
        sa.Column("codigo_canonico", sa.String(length=140), nullable=False),
        sa.Column("categoria_grupo", sa.String(length=32), nullable=False),
        sa.Column("disciplina_detectada", sa.String(length=120), nullable=True),
        sa.Column("activo_en_ultima_oferta", sa.Boolean(), nullable=False),
        sa.Column("es_override_manual", sa.Boolean(), nullable=False),
        sa.ForeignKeyConstraint(
            ["asignatura_id"],
            ["asignaturas.id"],
            name=op.f("fk_grupos_asignatura_id_asignaturas"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["periodo_id"],
            ["periodos_academicos.id"],
            name=op.f("fk_grupos_periodo_id_periodos_academicos"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_grupos")),
        sa.UniqueConstraint(
            "periodo_id",
            "asignatura_id",
            "codigo_canonico",
            name="uq_grupo_periodo_asig_codigo",
        ),
    )

    op.create_table(
        "sesiones_clase",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("grupo_id", sa.Integer(), nullable=False),
        sa.Column("ubicacion_id", sa.Integer(), nullable=False),
        sa.Column("dia_semana", sa.Integer(), nullable=False),
        sa.Column("hora_inicio_min", sa.Integer(), nullable=False),
        sa.Column("hora_fin_min", sa.Integer(), nullable=False),
        sa.Column("hora_texto_raw", sa.String(length=32), nullable=False),
        sa.Column("fecha_inicio", sa.Date(), nullable=True),
        sa.Column("fecha_fin", sa.Date(), nullable=True),
        sa.Column("tiene_ndoc", sa.Boolean(), nullable=False),
        sa.Column("session_fingerprint", sa.String(length=64), nullable=False),
        sa.Column("activa_en_ultima_oferta", sa.Boolean(), nullable=False),
        sa.Column("reconciliacion_estado", sa.String(length=32), nullable=False),
        sa.Column("es_override_manual", sa.Boolean(), nullable=False),
        sa.Column("fuente_pagina_inicio", sa.Integer(), nullable=False),
        sa.Column("fuente_pagina_fin", sa.Integer(), nullable=False),
        sa.Column("bbox_json", sa.Text(), nullable=False),
        sa.Column("texto_crudo", sa.Text(), nullable=False),
        sa.CheckConstraint(
            "dia_semana >= 1 AND dia_semana <= 7", name=op.f("ck_sesiones_clase_ck_sesion_dia_valido")
        ),
        sa.CheckConstraint(
            "hora_inicio_min < hora_fin_min",
            name=op.f("ck_sesiones_clase_ck_sesion_horas_validas"),
        ),
        sa.CheckConstraint(
            "fecha_inicio IS NULL OR fecha_fin IS NULL OR fecha_inicio <= fecha_fin",
            name=op.f("ck_sesiones_clase_ck_sesion_fechas_validas"),
        ),
        sa.ForeignKeyConstraint(
            ["grupo_id"],
            ["grupos.id"],
            name=op.f("fk_sesiones_clase_grupo_id_grupos"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["ubicacion_id"],
            ["ubicaciones.id"],
            name=op.f("fk_sesiones_clase_ubicacion_id_ubicaciones"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_sesiones_clase")),
    )
    op.create_index(
        "ix_sesiones_grupo_dia_hora",
        "sesiones_clase",
        ["grupo_id", "dia_semana", "hora_inicio_min"],
    )
    op.create_index(
        "ix_sesiones_grupo_fingerprint",
        "sesiones_clase",
        ["grupo_id", "session_fingerprint"],
    )

    op.create_table(
        "sesion_clase_docentes",
        sa.Column("sesion_clase_id", sa.Integer(), nullable=False),
        sa.Column("docente_id", sa.Integer(), nullable=False),
        sa.Column("es_override_manual", sa.Boolean(), nullable=False),
        sa.ForeignKeyConstraint(
            ["docente_id"],
            ["docentes.id"],
            name=op.f("fk_sesion_clase_docentes_docente_id_docentes"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["sesion_clase_id"],
            ["sesiones_clase.id"],
            name=op.f("fk_sesion_clase_docentes_sesion_clase_id_sesiones_clase"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint(
            "sesion_clase_id", "docente_id", name=op.f("pk_sesion_clase_docentes")
        ),
    )

    op.create_table(
        "fuentes_documento",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("nombre_archivo", sa.String(length=260), nullable=False),
        sa.Column("ruta_local", sa.Text(), nullable=False),
        sa.Column("sha256", sa.String(length=64), nullable=False),
        sa.Column("tipo_fuente", sa.String(length=48), nullable=False),
        sa.Column("fecha_reporte_academusoft", sa.String(length=64), nullable=True),
        sa.Column("total_paginas", sa.Integer(), nullable=False),
        sa.Column("metodo_extraccion", sa.String(length=32), nullable=False),
        sa.Column("creado_en", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_fuentes_documento")),
        sa.UniqueConstraint("sha256", name=op.f("uq_fuentes_documento_sha256")),
    )

    op.create_table(
        "registros_importacion",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("fuente_documento_id", sa.Integer(), nullable=False),
        sa.Column("periodo_id", sa.Integer(), nullable=False),
        sa.Column("estado", sa.String(length=32), nullable=False),
        sa.Column("asignaturas_detectadas", sa.Integer(), nullable=False),
        sa.Column("grupos_detectados", sa.Integer(), nullable=False),
        sa.Column("sesiones_detectadas", sa.Integer(), nullable=False),
        sa.Column("advertencias_json", sa.Text(), nullable=False),
        sa.Column("importado_en", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["fuente_documento_id"],
            ["fuentes_documento.id"],
            name=op.f("fk_registros_importacion_fuente_documento_id_fuentes_documento"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["periodo_id"],
            ["periodos_academicos.id"],
            name=op.f("fk_registros_importacion_periodo_id_periodos_academicos"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_registros_importacion")),
    )

    op.create_table(
        "coincidencias_historicas",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("grupo_objetivo_id", sa.Integer(), nullable=False),
        sa.Column("grupo_historico_id", sa.Integer(), nullable=False),
        sa.Column("docente_sugerido_id", sa.Integer(), nullable=True),
        sa.Column("ubicacion_sugerida_id", sa.Integer(), nullable=True),
        sa.Column("disciplina_sugerida", sa.String(length=120), nullable=True),
        sa.Column("puntaje", sa.Float(), nullable=False),
        sa.Column("nivel_confianza", sa.String(length=32), nullable=False),
        sa.Column("evidencia_json", sa.Text(), nullable=False),
        sa.Column("estado_validacion", sa.String(length=32), nullable=False),
        sa.Column("creado_en", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["docente_sugerido_id"],
            ["docentes.id"],
            name=op.f("fk_coincidencias_historicas_docente_sugerido_id_docentes"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["grupo_historico_id"],
            ["grupos.id"],
            name=op.f("fk_coincidencias_historicas_grupo_historico_id_grupos"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["grupo_objetivo_id"],
            ["grupos.id"],
            name=op.f("fk_coincidencias_historicas_grupo_objetivo_id_grupos"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["ubicacion_sugerida_id"],
            ["ubicaciones.id"],
            name=op.f("fk_coincidencias_historicas_ubicacion_sugerida_id_ubicaciones"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_coincidencias_historicas")),
    )
    op.create_index(
        "ix_coincidencias_grupo_puntaje",
        "coincidencias_historicas",
        ["grupo_objetivo_id", "puntaje"],
    )


def downgrade() -> None:
    op.drop_index("ix_coincidencias_grupo_puntaje", table_name="coincidencias_historicas")
    op.drop_table("coincidencias_historicas")
    op.drop_table("registros_importacion")
    op.drop_table("fuentes_documento")
    op.drop_table("sesion_clase_docentes")
    op.drop_index("ix_sesiones_grupo_fingerprint", table_name="sesiones_clase")
    op.drop_index("ix_sesiones_grupo_dia_hora", table_name="sesiones_clase")
    op.drop_table("sesiones_clase")
    op.drop_table("grupos")
    op.drop_table("ubicaciones")
    op.drop_table("docentes")
    op.drop_table("asignaturas")
    op.drop_table("periodos_academicos")
