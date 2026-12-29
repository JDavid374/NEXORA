"""Modelos ORM SQLAlchemy 2.1 (Fases 0, 1 y 2: Nucleo academico, ingesta, historico y horarios)."""

from __future__ import annotations

from datetime import UTC, date, datetime, time

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    String,
    Text,
    Time,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from nexora.infrastructure.persistence.database.base import Base


def _utcnow() -> datetime:
    return datetime.now(UTC)


# --- Fase 0: Nucleo de usuario y metadatos ---


class UsuarioORM(Base):
    """Perfil local principal del usuario de NEXORA."""

    __tablename__ = "usuarios"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    nombre: Mapped[str] = mapped_column(String(120), nullable=False, default="Estudiante NEXORA")
    correo: Mapped[str | None] = mapped_column(String(200), nullable=True)
    zona_horaria: Mapped[str] = mapped_column(
        String(64), nullable=False, default="America/Bogota"
    )
    creado_en: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )
    actualizado_en: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow
    )


class AppMetadataORM(Base):
    """Metadatos internos de instalacion y esquema operativo."""

    __tablename__ = "app_metadata"

    clave: Mapped[str] = mapped_column(String(100), primary_key=True)
    valor: Mapped[str] = mapped_column(Text, nullable=False)
    actualizado_en: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow
    )


# --- Fase 1: Procesamiento academico PDF e historico ---


class PeriodoAcademicoORM(Base):
    __tablename__ = "periodos_academicos"
    __table_args__ = (
        UniqueConstraint("codigo", "programa", "pensum", name="uq_periodo_codigo_prog_pensum"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    codigo: Mapped[str] = mapped_column(String(32), nullable=False)
    anio: Mapped[int] = mapped_column(Integer, nullable=False)
    semestre: Mapped[int] = mapped_column(Integer, nullable=False)
    programa: Mapped[str] = mapped_column(String(160), nullable=False)
    pensum: Mapped[str] = mapped_column(String(80), nullable=False)
    unidad_regional: Mapped[str] = mapped_column(String(160), nullable=False, default="")
    metodologia: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    nivel: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    modalidad: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    es_objetivo: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    es_historico: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    fecha_inicio: Mapped[date | None] = mapped_column(Date, nullable=True)
    fecha_fin: Mapped[date | None] = mapped_column(Date, nullable=True)
    creado_en: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )

    grupos: Mapped[list[GrupoORM]] = relationship(
        back_populates="periodo", cascade="all, delete-orphan"
    )
    importaciones: Mapped[list[RegistroImportacionORM]] = relationship(
        back_populates="periodo", cascade="all, delete-orphan"
    )


class AsignaturaORM(Base):
    __tablename__ = "asignaturas"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    codigo: Mapped[str] = mapped_column(String(24), nullable=False, unique=True)
    nombre: Mapped[str] = mapped_column(String(200), nullable=False)
    estado: Mapped[str] = mapped_column(String(32), nullable=False, default="ACTIVO")
    es_especial_upc: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    grupos: Mapped[list[GrupoORM]] = relationship(back_populates="asignatura")


class DocenteORM(Base):
    __tablename__ = "docentes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    identificacion: Mapped[str] = mapped_column(String(32), nullable=False, unique=True)
    nombre_completo: Mapped[str | None] = mapped_column(String(200), nullable=True)
    origen_registro: Mapped[str] = mapped_column(
        String(64), nullable=False, default="listado_pdf"
    )


class UbicacionORM(Base):
    __tablename__ = "ubicaciones"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    nombre_original: Mapped[str] = mapped_column(String(160), nullable=False)
    nombre_canonico: Mapped[str] = mapped_column(String(160), nullable=False, unique=True)
    zona_sede: Mapped[str] = mapped_column(String(48), nullable=False, default="CAMPUS_PRINCIPAL")
    es_nref: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)


class GrupoORM(Base):
    __tablename__ = "grupos"
    __table_args__ = (
        UniqueConstraint(
            "periodo_id",
            "asignatura_id",
            "codigo_canonico",
            name="uq_grupo_periodo_asig_codigo",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    periodo_id: Mapped[int] = mapped_column(
        ForeignKey("periodos_academicos.id", ondelete="CASCADE"), nullable=False
    )
    asignatura_id: Mapped[int] = mapped_column(
        ForeignKey("asignaturas.id", ondelete="RESTRICT"), nullable=False
    )
    numero_grupo: Mapped[str] = mapped_column(String(16), nullable=False)
    etiqueta_sede: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    codigo_canonico: Mapped[str] = mapped_column(String(140), nullable=False)
    categoria_grupo: Mapped[str] = mapped_column(String(32), nullable=False, default="CAMPUS")
    disciplina_detectada: Mapped[str | None] = mapped_column(String(120), nullable=True)
    activo_en_ultima_oferta: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    es_override_manual: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    periodo: Mapped[PeriodoAcademicoORM] = relationship(back_populates="grupos")
    asignatura: Mapped[AsignaturaORM] = relationship(back_populates="grupos")
    sesiones: Mapped[list[SesionClaseORM]] = relationship(
        back_populates="grupo", cascade="all, delete-orphan"
    )


class SesionClaseORM(Base):
    __tablename__ = "sesiones_clase"
    __table_args__ = (
        CheckConstraint("dia_semana >= 1 AND dia_semana <= 7", name="ck_sesion_dia_valido"),
        CheckConstraint("hora_inicio_min < hora_fin_min", name="ck_sesion_horas_validas"),
        CheckConstraint(
            "fecha_inicio IS NULL OR fecha_fin IS NULL OR fecha_inicio <= fecha_fin",
            name="ck_sesion_fechas_validas",
        ),
        Index("ix_sesiones_grupo_dia_hora", "grupo_id", "dia_semana", "hora_inicio_min"),
        Index("ix_sesiones_grupo_fingerprint", "grupo_id", "session_fingerprint"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    grupo_id: Mapped[int] = mapped_column(
        ForeignKey("grupos.id", ondelete="CASCADE"), nullable=False
    )
    ubicacion_id: Mapped[int] = mapped_column(
        ForeignKey("ubicaciones.id", ondelete="RESTRICT"), nullable=False
    )
    dia_semana: Mapped[int] = mapped_column(Integer, nullable=False)
    hora_inicio_min: Mapped[int] = mapped_column(Integer, nullable=False)
    hora_fin_min: Mapped[int] = mapped_column(Integer, nullable=False)
    hora_texto_raw: Mapped[str] = mapped_column(String(32), nullable=False)
    fecha_inicio: Mapped[date | None] = mapped_column(Date, nullable=True)
    fecha_fin: Mapped[date | None] = mapped_column(Date, nullable=True)
    tiene_ndoc: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    session_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    activa_en_ultima_oferta: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    reconciliacion_estado: Mapped[str] = mapped_column(
        String(32), nullable=False, default="conciliada"
    )
    es_override_manual: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    fuente_pagina_inicio: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    fuente_pagina_fin: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    bbox_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    texto_crudo: Mapped[str] = mapped_column(Text, nullable=False, default="")

    grupo: Mapped[GrupoORM] = relationship(back_populates="sesiones")
    ubicacion: Mapped[UbicacionORM] = relationship()
    docentes_links: Mapped[list[SesionClaseDocenteORM]] = relationship(
        back_populates="sesion", cascade="all, delete-orphan"
    )


class SesionClaseDocenteORM(Base):
    """Tabla puente N:M que soporta 0 (NDOC), 1 o multiples docentes (co-docencia)."""

    __tablename__ = "sesion_clase_docentes"

    sesion_clase_id: Mapped[int] = mapped_column(
        ForeignKey("sesiones_clase.id", ondelete="CASCADE"), primary_key=True
    )
    docente_id: Mapped[int] = mapped_column(
        ForeignKey("docentes.id", ondelete="RESTRICT"), primary_key=True
    )
    es_override_manual: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    sesion: Mapped[SesionClaseORM] = relationship(back_populates="docentes_links")
    docente: Mapped[DocenteORM] = relationship()


class FuenteDocumentoORM(Base):
    __tablename__ = "fuentes_documento"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    nombre_archivo: Mapped[str] = mapped_column(String(260), nullable=False)
    ruta_local: Mapped[str] = mapped_column(Text, nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    tipo_fuente: Mapped[str] = mapped_column(String(48), nullable=False, default="academusoft_pdf")
    fecha_reporte_academusoft: Mapped[str | None] = mapped_column(String(64), nullable=True)
    total_paginas: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    metodo_extraccion: Mapped[str] = mapped_column(String(32), nullable=False, default="vectorial")
    creado_en: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )


class RegistroImportacionORM(Base):
    __tablename__ = "registros_importacion"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    fuente_documento_id: Mapped[int] = mapped_column(
        ForeignKey("fuentes_documento.id", ondelete="RESTRICT"), nullable=False
    )
    periodo_id: Mapped[int] = mapped_column(
        ForeignKey("periodos_academicos.id", ondelete="CASCADE"), nullable=False
    )
    estado: Mapped[str] = mapped_column(String(32), nullable=False, default="completada")
    asignaturas_detectadas: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    grupos_detectados: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    sesiones_detectadas: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    advertencias_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    importado_en: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )

    fuente: Mapped[FuenteDocumentoORM] = relationship()
    periodo: Mapped[PeriodoAcademicoORM] = relationship(back_populates="importaciones")


class CoincidenciaHistoricaORM(Base):
    __tablename__ = "coincidencias_historicas"
    __table_args__ = (
        Index("ix_coincidencias_grupo_puntaje", "grupo_objetivo_id", "puntaje"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    grupo_objetivo_id: Mapped[int] = mapped_column(
        ForeignKey("grupos.id", ondelete="CASCADE"), nullable=False
    )
    grupo_historico_id: Mapped[int] = mapped_column(
        ForeignKey("grupos.id", ondelete="CASCADE"), nullable=False
    )
    docente_sugerido_id: Mapped[int | None] = mapped_column(
        ForeignKey("docentes.id", ondelete="SET NULL"), nullable=True
    )
    ubicacion_sugerida_id: Mapped[int | None] = mapped_column(
        ForeignKey("ubicaciones.id", ondelete="SET NULL"), nullable=True
    )
    disciplina_sugerida: Mapped[str | None] = mapped_column(String(120), nullable=True)
    puntaje: Mapped[float] = mapped_column(Float, nullable=False)
    nivel_confianza: Mapped[str] = mapped_column(String(32), nullable=False)
    evidencia_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    estado_validacion: Mapped[str] = mapped_column(String(32), nullable=False, default="sugerida")
    creado_en: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )

    grupo_objetivo: Mapped[GrupoORM] = relationship(foreign_keys=[grupo_objetivo_id])
    grupo_historico: Mapped[GrupoORM] = relationship(foreign_keys=[grupo_historico_id])
    docente_sugerido: Mapped[DocenteORM | None] = relationship()
    ubicacion_sugerida: Mapped[UbicacionORM | None] = relationship()


# --- Fase 2: Generador de horarios, versionado y Planificado vs. Matriculado ---


class HorarioORM(Base):
    """Entidad raiz de un horario academico versionado por periodo."""

    __tablename__ = "horarios"
    __table_args__ = (
        Index("ix_horarios_periodo_estado", "periodo_id", "tipo_estado"),
        Index(
            "uq_horarios_unico_matriculado_periodo",
            "periodo_id",
            unique=True,
            sqlite_where=text("tipo_estado = 'matriculado'"),
        ),
        CheckConstraint(
            "tipo_estado IN ('planificado', 'matriculado', 'archivado')",
            name="ck_horarios_tipo_estado",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    usuario_id: Mapped[int] = mapped_column(
        ForeignKey("usuarios.id", ondelete="CASCADE"), nullable=False
    )
    periodo_id: Mapped[int] = mapped_column(
        ForeignKey("periodos_academicos.id", ondelete="CASCADE"), nullable=False
    )
    nombre: Mapped[str] = mapped_column(String(160), nullable=False)
    tipo_estado: Mapped[str] = mapped_column(String(32), nullable=False, default="planificado")
    version_activa_id: Mapped[int | None] = mapped_column(
        ForeignKey(
            "versiones_horario.id",
            ondelete="SET NULL",
            use_alter=True,
            name="fk_horarios_version_activa_id_versiones_horario",
        ),
        nullable=True,
        index=True,
    )
    creado_en: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )
    actualizado_en: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow
    )

    usuario: Mapped[UsuarioORM] = relationship()
    periodo: Mapped[PeriodoAcademicoORM] = relationship()
    versiones: Mapped[list[VersionHorarioORM]] = relationship(
        back_populates="horario",
        foreign_keys="[VersionHorarioORM.horario_id]",
        cascade="all, delete-orphan",
        order_by="VersionHorarioORM.numero_version.desc()",
    )


class VersionHorarioORM(Base):
    """Instantanea versionada e inmutable de un horario (generado por HiGHS o editado manualmente)."""

    __tablename__ = "versiones_horario"
    __table_args__ = (
        UniqueConstraint("horario_id", "numero_version", name="uq_version_horario_num"),
        CheckConstraint("numero_version >= 1", name="ck_versiones_horario_num_pos"),
        CheckConstraint(
            "puntaje_optimizacion >= 0.0 AND puntaje_optimizacion <= 100.0",
            name="ck_versiones_horario_puntaje_rango",
        ),
        CheckConstraint(
            "NOT (es_parcial = 1 AND is_proven_optimal = 1)",
            name="ck_versiones_horario_parcial_no_optima",
        ),
        CheckConstraint(
            "feasibility_status IN ('FEASIBLE_COMPLETE', 'FEASIBLE_PARTIAL', 'NO_SOLUTION')",
            name="ck_versiones_horario_feasibility",
        ),
        CheckConstraint(
            "termination_status IN ('OPTIMAL', 'TIME_LIMIT', 'ITERATION_LIMIT', "
            "'MEMORY_LIMIT', 'INTERRUPTED', 'INFEASIBLE', 'UNBOUNDED_OR_INDETERMINATE', "
            "'SOLVER_ERROR')",
            name="ck_versiones_horario_termination",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    horario_id: Mapped[int] = mapped_column(
        ForeignKey("horarios.id", ondelete="CASCADE"), nullable=False
    )
    numero_version: Mapped[int] = mapped_column(Integer, nullable=False)
    termination_status: Mapped[str] = mapped_column(String(40), nullable=False, default="OPTIMAL")
    feasibility_status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="FEASIBLE_COMPLETE"
    )
    is_proven_optimal: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    mip_relative_gap: Mapped[float | None] = mapped_column(Float, nullable=True)
    puntaje_optimizacion: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    explicacion_sacrificios_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    preferencias_usadas_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    es_parcial: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    creado_en: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )

    horario: Mapped[HorarioORM] = relationship(
        back_populates="versiones",
        foreign_keys=[horario_id],
    )
    grupos_links: Mapped[list[VersionHorarioGrupoORM]] = relationship(
        back_populates="version", cascade="all, delete-orphan"
    )


class VersionHorarioGrupoORM(Base):
    """Tabla puente N:M entre VersionHorario y Grupo con soporte de overrides manuales y fijacion."""

    __tablename__ = "version_horario_grupos"

    version_horario_id: Mapped[int] = mapped_column(
        ForeignKey("versiones_horario.id", ondelete="CASCADE"), primary_key=True
    )
    grupo_id: Mapped[int] = mapped_column(
        ForeignKey("grupos.id", ondelete="RESTRICT"), primary_key=True
    )
    override_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")

    version: Mapped[VersionHorarioORM] = relationship(back_populates="grupos_links")
    grupo: Mapped[GrupoORM] = relationship()


class BorradorGeneracionHorarioORM(Base):
    """Persistencia por periodo del estado y resultados de generacion HiGHS entre reinicios."""

    __tablename__ = "borradores_generacion_horario"

    periodo_id: Mapped[int] = mapped_column(
        ForeignKey("periodos_academicos.id", ondelete="CASCADE"), primary_key=True
    )
    estado_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    actualizado_en: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow, nullable=False
    )


# --- Fase 3: Calendario unificado, disponibilidad y capacidad diaria ---


class EventoCalendarioORM(Base):
    """Evento unificado de calendario (personal, clase excepcion, sesion trabajo, .ics, sync)."""

    __tablename__ = "eventos_calendario"
    __table_args__ = (
        CheckConstraint(
            "tipo_evento IN ('clase', 'sesion_trabajo', 'entrega', 'personal', "
            "'ics_importado', 'externo_sync')",
            name="ck_eventos_calendario_tipo",
        ),
        CheckConstraint(
            "(todo_el_dia = 1 AND inicio_utc <= fin_utc) OR (inicio_utc < fin_utc)",
            name="ck_eventos_calendario_rango",
        ),
        Index("ix_eventos_calendario_usuario_rango", "usuario_id", "inicio_utc", "fin_utc"),
        Index("ix_eventos_calendario_recurrencia_padre", "recurrencia_padre_id"),
        Index("ix_eventos_calendario_tipo_ref", "tipo_evento", "referencia_entidad_id"),
        Index(
            "uq_eventos_calendario_usuario_ext_uid",
            "usuario_id",
            "external_uid",
            unique=True,
            sqlite_where=text("external_uid IS NOT NULL"),
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    usuario_id: Mapped[int] = mapped_column(
        ForeignKey("usuarios.id", ondelete="CASCADE"), nullable=False
    )
    tipo_evento: Mapped[str] = mapped_column(String(32), nullable=False, default="personal")
    titulo: Mapped[str] = mapped_column(String(220), nullable=False)
    descripcion: Mapped[str] = mapped_column(Text, nullable=False, default="")
    ubicacion_texto: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    inicio_utc: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    fin_utc: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    todo_el_dia: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    bloquea_disponibilidad: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    referencia_entidad_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    recurrencia_rrule: Mapped[str | None] = mapped_column(String(255), nullable=True)
    exdates_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    recurrencia_padre_id: Mapped[int | None] = mapped_column(
        ForeignKey("eventos_calendario.id", ondelete="CASCADE"), nullable=True
    )
    recurrence_instance_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    external_uid: Mapped[str | None] = mapped_column(String(255), nullable=True)
    color_hex: Mapped[str | None] = mapped_column(String(16), nullable=True)
    editado_localmente: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("0")
    )
    eliminado_localmente: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("0")
    )
    creado_en: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )
    actualizado_en: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow
    )


class CapacidadDiariaORM(Base):
    """Excepciones de carga diaria por dia de semana (1..7) o fecha puntual."""

    __tablename__ = "capacidades_diarias"
    __table_args__ = (
        CheckConstraint(
            "(dia_semana IS NOT NULL AND fecha_especifica IS NULL) "
            "OR (dia_semana IS NULL AND fecha_especifica IS NOT NULL)",
            name="ck_capacidades_diarias_alcance_exclusivo",
        ),
        CheckConstraint(
            "dia_semana IS NULL OR (dia_semana >= 1 AND dia_semana <= 7)",
            name="ck_capacidades_diarias_dia_semana",
        ),
        CheckConstraint("max_horas > 0.0 AND max_horas <= 16.0", name="ck_capacidades_diarias_horas"),
        CheckConstraint(
            "max_sesiones >= 0 AND max_sesiones <= 12",
            name="ck_capacidades_diarias_sesiones",
        ),
        CheckConstraint(
            "duracion_min_min >= 15 AND duracion_max_min >= duracion_min_min",
            name="ck_capacidades_diarias_duracion",
        ),
        CheckConstraint(
            "descanso_min >= 0 AND max_consecutivas >= 1 AND reserva_libre_min >= 0",
            name="ck_capacidades_diarias_limites",
        ),
        Index(
            "uq_capacidades_diarias_usuario_dia",
            "usuario_id",
            "dia_semana",
            unique=True,
            sqlite_where=text("dia_semana IS NOT NULL"),
        ),
        Index(
            "uq_capacidades_diarias_usuario_fecha",
            "usuario_id",
            "fecha_especifica",
            unique=True,
            sqlite_where=text("fecha_especifica IS NOT NULL"),
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    usuario_id: Mapped[int] = mapped_column(
        ForeignKey("usuarios.id", ondelete="CASCADE"), nullable=False
    )
    dia_semana: Mapped[int | None] = mapped_column(Integer, nullable=True)
    fecha_especifica: Mapped[date | None] = mapped_column(Date, nullable=True)
    max_horas: Mapped[float] = mapped_column(Float, nullable=False, default=4.0)
    max_sesiones: Mapped[int] = mapped_column(Integer, nullable=False, default=4)
    duracion_min_min: Mapped[int] = mapped_column(Integer, nullable=False, default=30)
    duracion_max_min: Mapped[int] = mapped_column(Integer, nullable=False, default=120)
    descanso_min: Mapped[int] = mapped_column(Integer, nullable=False, default=15)
    max_consecutivas: Mapped[int] = mapped_column(Integer, nullable=False, default=2)
    es_dia_descanso: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    reserva_libre_min: Mapped[int] = mapped_column(Integer, nullable=False, default=60)
    actualizado_en: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow
    )


# --- Fase 4: Modulo Tasks (SIGA), planes versionados, adjuntos e historial de estados ---


class ActividadORM(Base):
    """Actividad academica o personal independiente de su PlanDesarrollo."""

    __tablename__ = "actividades"
    __table_args__ = (
        CheckConstraint(
            "categoria IN ('consulta', 'taller', 'investigacion', 'estudio', "
            "'exposicion', 'proyecto', 'lectura', 'personalizada')",
            name="ck_actividades_categoria",
        ),
        CheckConstraint(
            "prioridad IN ('baja', 'normal', 'alta', 'critica')",
            name="ck_actividades_prioridad",
        ),
        CheckConstraint(
            "estado IN ('pendiente', 'en_desarrollo', 'finalizado')",
            name="ck_actividades_estado",
        ),
        CheckConstraint("tiempo_estimado_min >= 15", name="ck_actividades_tiempo_estimado"),
        CheckConstraint("tiempo_registrado_min >= 0", name="ck_actividades_tiempo_registrado"),
        Index("ix_actividades_usuario_estado_entrega", "usuario_id", "estado", "fecha_entrega"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    usuario_id: Mapped[int] = mapped_column(
        ForeignKey("usuarios.id", ondelete="CASCADE"), nullable=False
    )
    asignatura_id: Mapped[int | None] = mapped_column(
        ForeignKey("asignaturas.id", ondelete="SET NULL"), nullable=True
    )
    nombre: Mapped[str] = mapped_column(String(240), nullable=False)
    objetivos: Mapped[str] = mapped_column(Text, nullable=False, default="")
    categoria: Mapped[str] = mapped_column(String(32), nullable=False, default="taller")
    prioridad: Mapped[str] = mapped_column(String(16), nullable=False, default="normal")
    estado: Mapped[str] = mapped_column(String(24), nullable=False, default="pendiente")
    fecha_entrega: Mapped[date] = mapped_column(Date, nullable=False)
    hora_entrega: Mapped[time | None] = mapped_column(Time, nullable=True)
    tiempo_estimado_min: Mapped[int] = mapped_column(Integer, nullable=False, default=90)
    tiempo_registrado_min: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    notas: Mapped[str] = mapped_column(Text, nullable=False, default="")
    duracion_sesion_preferida_min: Mapped[int | None] = mapped_column(Integer, nullable=True)
    confirmacion_cierre_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    creado_en: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )
    actualizado_en: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow
    )

    asignatura: Mapped[AsignaturaORM | None] = relationship()
    subtareas: Mapped[list[SubtareaActividadORM]] = relationship(
        back_populates="actividad", cascade="all, delete-orphan"
    )
    adjuntos: Mapped[list[AdjuntoActividadORM]] = relationship(
        back_populates="actividad", cascade="all, delete-orphan"
    )
    plan: Mapped[PlanDesarrolloORM | None] = relationship(
        back_populates="actividad", uselist=False, cascade="all, delete-orphan"
    )


class SubtareaActividadORM(Base):
    __tablename__ = "subtareas_actividad"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    actividad_id: Mapped[int] = mapped_column(
        ForeignKey("actividades.id", ondelete="CASCADE"), nullable=False
    )
    orden: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    titulo: Mapped[str] = mapped_column(String(240), nullable=False)
    completada: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    actividad: Mapped[ActividadORM] = relationship(back_populates="subtareas")


class AdjuntoActividadORM(Base):
    __tablename__ = "adjuntos_actividad"
    __table_args__ = (
        CheckConstraint(
            "modo_almacenamiento IN ('copia_gestionada', 'enlace_externo')",
            name="ck_adjuntos_actividad_modo",
        ),
        CheckConstraint("tamano_bytes >= 0", name="ck_adjuntos_actividad_tamano"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    actividad_id: Mapped[int] = mapped_column(
        ForeignKey("actividades.id", ondelete="CASCADE"), nullable=False
    )
    modo_almacenamiento: Mapped[str] = mapped_column(
        String(32), nullable=False, default="copia_gestionada"
    )
    ruta_relativa: Mapped[str] = mapped_column(Text, nullable=False)
    nombre_original: Mapped[str] = mapped_column(String(255), nullable=False)
    tamano_bytes: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    creado_en: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )

    actividad: Mapped[ActividadORM] = relationship(back_populates="adjuntos")


class PlanDesarrolloORM(Base):
    __tablename__ = "planes_desarrollo"
    __table_args__ = (
        CheckConstraint(
            "origen_generacion IN ('plantilla', 'manual', 'ia')",
            name="ck_planes_desarrollo_origen",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    actividad_id: Mapped[int] = mapped_column(
        ForeignKey("actividades.id", ondelete="CASCADE"), nullable=False, unique=True
    )
    objetivo_general: Mapped[str] = mapped_column(Text, nullable=False, default="")
    version_vigente_id: Mapped[int | None] = mapped_column(
        ForeignKey(
            "versiones_plan.id",
            name="fk_planes_desarrollo_version_vigente",
            ondelete="SET NULL",
            use_alter=True,
        ),
        nullable=True,
    )
    origen_generacion: Mapped[str] = mapped_column(String(24), nullable=False, default="plantilla")
    creado_en: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )

    actividad: Mapped[ActividadORM] = relationship(back_populates="plan")
    versiones: Mapped[list[VersionPlanORM]] = relationship(
        back_populates="plan",
        cascade="all, delete-orphan",
        foreign_keys="VersionPlanORM.plan_id",
    )


class VersionPlanORM(Base):
    __tablename__ = "versiones_plan"
    __table_args__ = (
        UniqueConstraint("plan_id", "numero_version", name="uq_versiones_plan_num"),
        CheckConstraint("numero_version >= 1", name="ck_versiones_plan_num_pos"),
        CheckConstraint("margen_aplicado_dias >= 0", name="ck_versiones_plan_margen_pos"),
        CheckConstraint("tiempo_global_aplicado_min >= 0", name="ck_versiones_plan_global_pos"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    plan_id: Mapped[int] = mapped_column(
        ForeignKey("planes_desarrollo.id", ondelete="CASCADE"), nullable=False
    )
    numero_version: Mapped[int] = mapped_column(Integer, nullable=False)
    version_origen_id: Mapped[int | None] = mapped_column(
        ForeignKey("versiones_plan.id", ondelete="SET NULL"), nullable=True
    )
    motivo_cambio: Mapped[str] = mapped_column(Text, nullable=False, default="Plan inicial")
    margen_aplicado_dias: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    fecha_meta_planificacion: Mapped[date] = mapped_column(Date, nullable=False)
    tiempo_global_aplicado_min: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    creado_en: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )

    plan: Mapped[PlanDesarrolloORM] = relationship(
        back_populates="versiones", foreign_keys=[plan_id]
    )
    etapas: Mapped[list[EtapaPlanORM]] = relationship(
        back_populates="version_plan", cascade="all, delete-orphan"
    )
    jornadas: Mapped[list[JornadaPlanORM]] = relationship(
        back_populates="version_plan", cascade="all, delete-orphan"
    )


class EtapaPlanORM(Base):
    __tablename__ = "etapas_plan"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    version_plan_id: Mapped[int] = mapped_column(
        ForeignKey("versiones_plan.id", ondelete="CASCADE"), nullable=False
    )
    orden: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    titulo: Mapped[str] = mapped_column(String(220), nullable=False)
    descripcion: Mapped[str] = mapped_column(Text, nullable=False, default="")
    resultado_esperado: Mapped[str] = mapped_column(Text, nullable=False, default="")

    version_plan: Mapped[VersionPlanORM] = relationship(back_populates="etapas")


class JornadaPlanORM(Base):
    __tablename__ = "jornadas_plan"
    __table_args__ = (
        CheckConstraint(
            "estado IN ('pendiente', 'en_desarrollo', 'completada', 'reprogramada')",
            name="ck_jornadas_plan_estado",
        ),
        CheckConstraint("duracion_estimada_min >= 15", name="ck_jornadas_plan_duracion"),
        CheckConstraint("tiempo_real_min >= 0", name="ck_jornadas_plan_tiempo_real"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    version_plan_id: Mapped[int] = mapped_column(
        ForeignKey("versiones_plan.id", ondelete="CASCADE"), nullable=False
    )
    etapa_id: Mapped[int | None] = mapped_column(
        ForeignKey("etapas_plan.id", ondelete="SET NULL"), nullable=True
    )
    orden: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    titulo: Mapped[str] = mapped_column(String(240), nullable=False)
    fecha_sugerida: Mapped[date | None] = mapped_column(Date, nullable=True)
    duracion_estimada_min: Mapped[int] = mapped_column(Integer, nullable=False, default=60)
    resultado_esperado: Mapped[str] = mapped_column(Text, nullable=False, default="")
    estado: Mapped[str] = mapped_column(String(24), nullable=False, default="pendiente")
    notas: Mapped[str] = mapped_column(Text, nullable=False, default="")
    completada_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    tiempo_real_min: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    version_plan: Mapped[VersionPlanORM] = relationship(back_populates="jornadas")
    instrucciones: Mapped[list[InstruccionPlanORM]] = relationship(
        back_populates="jornada", cascade="all, delete-orphan"
    )
    sesiones: Mapped[list[SesionTrabajoORM]] = relationship(
        back_populates="jornada", cascade="all, delete-orphan"
    )
    registros_tiempo: Mapped[list[RegistroTiempoTrabajoORM]] = relationship(
        back_populates="jornada",
        foreign_keys="[RegistroTiempoTrabajoORM.jornada_id]",
    )


class InstruccionPlanORM(Base):
    __tablename__ = "instrucciones_plan"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    jornada_id: Mapped[int] = mapped_column(
        ForeignKey("jornadas_plan.id", ondelete="CASCADE"), nullable=False
    )
    orden: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    contenido: Mapped[str] = mapped_column(Text, nullable=False)
    completada: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    jornada: Mapped[JornadaPlanORM] = relationship(back_populates="instrucciones")


class SesionTrabajoORM(Base):
    __tablename__ = "sesiones_trabajo"
    __table_args__ = (
        CheckConstraint(
            "estado IN ('programada', 'en_curso', 'completada', 'reprogramada', 'cancelada')",
            name="ck_sesiones_trabajo_estado",
        ),
        CheckConstraint("inicio_utc < fin_utc", name="ck_sesiones_trabajo_rango"),
        CheckConstraint("duracion_min >= 15", name="ck_sesiones_trabajo_duracion"),
        CheckConstraint("tiempo_real_min >= 0", name="ck_sesiones_trabajo_tiempo_real"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    jornada_id: Mapped[int] = mapped_column(
        ForeignKey("jornadas_plan.id", ondelete="CASCADE"), nullable=False
    )
    evento_calendario_id: Mapped[int | None] = mapped_column(
        ForeignKey(
            "eventos_calendario.id",
            ondelete="RESTRICT",
            name="fk_sesiones_trabajo_evento_calendario",
        ),
        nullable=True,
    )
    inicio_utc: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    fin_utc: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    duracion_min: Mapped[int] = mapped_column(Integer, nullable=False)
    estado: Mapped[str] = mapped_column(String(24), nullable=False, default="programada")
    tiempo_real_min: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    jornada: Mapped[JornadaPlanORM] = relationship(back_populates="sesiones")


class RegistroTiempoTrabajoORM(Base):
    """Registro independiente y auditable de tiempo realmente ejecutado (A5-02 / A5-04)."""

    __tablename__ = "registros_tiempo_trabajo"
    __table_args__ = (
        CheckConstraint("minutos > 0", name="ck_registros_tiempo_minutos_pos"),
        CheckConstraint(
            "origen IN ('sesion_calendario', 'fuera_calendario', 'global_actividad', 'reorganizacion')",
            name="ck_registros_tiempo_origen",
        ),
        Index("ix_registros_tiempo_actividad", "actividad_id"),
        Index("ix_registros_tiempo_jornada", "jornada_id"),
        Index("ix_registros_tiempo_sesion", "sesion_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    actividad_id: Mapped[int] = mapped_column(
        ForeignKey("actividades.id", ondelete="CASCADE"), nullable=False
    )
    version_plan_id: Mapped[int | None] = mapped_column(
        ForeignKey("versiones_plan.id", ondelete="SET NULL"), nullable=True
    )
    jornada_id: Mapped[int | None] = mapped_column(
        ForeignKey("jornadas_plan.id", ondelete="SET NULL"), nullable=True
    )
    sesion_id: Mapped[int | None] = mapped_column(
        ForeignKey("sesiones_trabajo.id", ondelete="SET NULL"), nullable=True
    )
    minutos: Mapped[int] = mapped_column(Integer, nullable=False)
    origen: Mapped[str] = mapped_column(String(32), nullable=False, default="fuera_calendario")
    registrado_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )
    nota: Mapped[str] = mapped_column(Text, nullable=False, default="")

    jornada: Mapped[JornadaPlanORM | None] = relationship(
        back_populates="registros_tiempo",
        foreign_keys=[jornada_id],
    )


class HistorialEstadoORM(Base):
    __tablename__ = "historial_estados"
    __table_args__ = (
        CheckConstraint(
            "origen IN ('manual', 'automatico', 'replanificacion', 'assisgo')",
            name="ck_historial_estados_origen",
        ),
        Index("ix_historial_estados_entidad", "entidad_tipo", "entidad_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    entidad_tipo: Mapped[str] = mapped_column(String(32), nullable=False)
    entidad_id: Mapped[int] = mapped_column(Integer, nullable=False)
    estado_anterior: Mapped[str] = mapped_column(String(32), nullable=False)
    estado_nuevo: Mapped[str] = mapped_column(String(32), nullable=False)
    origen: Mapped[str] = mapped_column(String(24), nullable=False, default="manual")
    nota: Mapped[str] = mapped_column(Text, nullable=False, default="")
    registrado_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )


# --- Fase 5: Intelligence (Recomendaciones proactivas y presupuesto mensual de tokens IA) ---


class RecomendacionORM(Base):
    """Recomendacion proactiva generada por RecommendationEngine (determinista u opcional IA)."""

    __tablename__ = "recomendaciones"
    __table_args__ = (
        CheckConstraint(
            "estado IN ('activa', 'aplicada', 'descartada', 'expirada')",
            name="ck_recomendaciones_estado",
        ),
        CheckConstraint(
            "prioridad IN ('baja', 'media', 'alta', 'critica')",
            name="ck_recomendaciones_prioridad",
        ),
        Index("ix_recomendaciones_usuario_estado", "usuario_id", "estado"),
        Index("ix_recomendaciones_clave_dedup", "clave_dedup", unique=True),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    usuario_id: Mapped[int] = mapped_column(
        ForeignKey("usuarios.id", ondelete="CASCADE"), nullable=False
    )
    clave_dedup: Mapped[str] = mapped_column(String(160), nullable=False)
    categoria: Mapped[str] = mapped_column(String(48), nullable=False)
    prioridad: Mapped[str] = mapped_column(String(16), nullable=False, default="media")
    titulo: Mapped[str] = mapped_column(String(220), nullable=False)
    explicacion: Mapped[str] = mapped_column(Text, nullable=False)
    motivo_estructurado_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    accion_sugerida: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    accion_tipo: Mapped[str] = mapped_column(String(48), nullable=False, default="")
    accion_payload_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    estado: Mapped[str] = mapped_column(String(20), nullable=False, default="activa")
    enriquecida_con_ia: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    creada_en: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )
    actualizada_en: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow
    )


class UsoTokensIAORM(Base):
    """Registro de consumo de tokens IA para control de presupuesto mensual (`TokenBudgetGuard`)."""

    __tablename__ = "uso_tokens_ia"
    __table_args__ = (
        CheckConstraint("prompt_tokens >= 0", name="ck_uso_tokens_ia_prompt"),
        CheckConstraint("completion_tokens >= 0", name="ck_uso_tokens_ia_completion"),
        CheckConstraint("total_tokens >= 0", name="ck_uso_tokens_ia_total"),
        Index("ix_uso_tokens_ia_anio_mes", "anio_mes"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    anio_mes: Mapped[str] = mapped_column(String(7), nullable=False)  # YYYY-MM
    modo: Mapped[str] = mapped_column(String(24), nullable=False)
    proveedor: Mapped[str] = mapped_column(String(48), nullable=False)
    modelo: Mapped[str] = mapped_column(String(120), nullable=False)
    operacion: Mapped[str] = mapped_column(String(64), nullable=False)
    prompt_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    completion_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    total_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    registrado_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )


# --- Fase 6: Modulo Sync (Suscripciones iCalendar HTTPS, auditoria y notificaciones) ---


class ConexionExternaORM(Base):
    """Suscripcion remota a un calendario iCalendar (.ics sobre HTTPS). Sin URL secreta en BD."""

    __tablename__ = "conexiones_externas"
    __table_args__ = (
        CheckConstraint(
            "proveedor IN ('google_ical', 'outlook_ical', 'apple_ical', 'ics_url')",
            name="ck_conexiones_externas_proveedor_v2",
        ),
        CheckConstraint(
            "estado IN ('activa', 'pausada', 'error')",
            name="ck_conexiones_externas_estado_v2",
        ),
        Index("ix_conexiones_externas_usuario_prov", "usuario_id", "proveedor"),
        UniqueConstraint("keyring_ref_id", name="uq_conexiones_externas_keyring_ref"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    usuario_id: Mapped[int] = mapped_column(
        ForeignKey("usuarios.id", ondelete="CASCADE"), nullable=False
    )
    proveedor: Mapped[str] = mapped_column(String(32), nullable=False, default="google_ical")
    cuenta_etiqueta: Mapped[str] = mapped_column(String(160), nullable=False, default="")
    keyring_ref_id: Mapped[str] = mapped_column(String(120), nullable=False)
    url_masked: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    color_hex: Mapped[str] = mapped_column(String(16), nullable=False, default="#0E7490")
    habilitada: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    estado: Mapped[str] = mapped_column(String(24), nullable=False, default="activa")
    etag_http: Mapped[str | None] = mapped_column(String(255), nullable=True)
    last_modified_http: Mapped[str | None] = mapped_column(String(128), nullable=True)
    last_error: Mapped[str] = mapped_column(Text, nullable=False, default="")
    last_sync_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow
    )

    registros: Mapped[list[RegistroSincronizacionORM]] = relationship(
        back_populates="conexion",
        cascade="all, delete-orphan",
    )


class RegistroSincronizacionORM(Base):
    """Auditoria historica de cada sincronizacion de suscripcion `.ics`."""

    __tablename__ = "registros_sincronizacion"
    __table_args__ = (
        CheckConstraint(
            "estado IN ('running', 'success', 'not_modified', 'partial', 'failed')",
            name="ck_registros_sync_estado_v2",
        ),
        CheckConstraint("creados >= 0", name="ck_registros_sync_creados"),
        CheckConstraint("actualizados >= 0", name="ck_registros_sync_actualizados"),
        CheckConstraint("eliminados >= 0", name="ck_registros_sync_eliminados"),
        CheckConstraint("rechazados >= 0", name="ck_registros_sync_rechazados"),
        CheckConstraint("omitidos >= 0", name="ck_registros_sync_omitidos"),
        UniqueConstraint("idempotency_key", name="uq_registros_sync_idempotency_key"),
        Index("ix_registros_sync_conn_inicio", "conexion_id", "iniciado_at"),
        Index("ix_registros_sync_assisgo_op", "assisgo_operation_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    conexion_id: Mapped[int] = mapped_column(
        ForeignKey("conexiones_externas.id", ondelete="CASCADE"), nullable=False
    )
    tipo_disparo: Mapped[str] = mapped_column(String(24), nullable=False, default="manual")
    iniciado_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )
    finalizado_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    estado: Mapped[str] = mapped_column(String(16), nullable=False, default="running")
    creados: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    actualizados: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    eliminados: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    rechazados: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    omitidos: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    detalle_errores_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    idempotency_key: Mapped[str | None] = mapped_column(String(64), nullable=True)
    assisgo_operation_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    response_status_code: Mapped[int | None] = mapped_column(Integer, nullable=True)
    response_not_modified: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    response_etag: Mapped[str | None] = mapped_column(String(255), nullable=True)
    response_last_modified: Mapped[str | None] = mapped_column(String(128), nullable=True)
    response_payload_bytes: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True)
    response_persisted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    conexion: Mapped[ConexionExternaORM] = relationship(back_populates="registros")


class ConfiguracionNotificacionORM(Base):
    """Sobreescritura individual de recordatorios por sesion, actividad, clase o evento."""

    __tablename__ = "configuraciones_notificacion"
    __table_args__ = (
        UniqueConstraint("entidad_tipo", "entidad_id", name="uq_config_notif_entidad"),
        CheckConstraint(
            "canal IN ('google_popup', 'desktop', 'ambos')",
            name="ck_config_notif_canal",
        ),
        CheckConstraint(
            "anticipacion_min >= 0 AND anticipacion_min <= 1440",
            name="ck_config_notif_anticipacion",
        ),
        Index("ix_config_notif_entidad", "entidad_tipo", "entidad_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    entidad_tipo: Mapped[str] = mapped_column(String(32), nullable=False)
    entidad_id: Mapped[int] = mapped_column(Integer, nullable=False)
    habilitada: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    anticipacion_min: Mapped[int] = mapped_column(Integer, nullable=False, default=5)
    canal: Mapped[str] = mapped_column(String(20), nullable=False, default="ambos")


# --- Fase 7: NEXORA AssisGo (Conversaciones, mensajes auditables y operaciones confirmables) ---


class ConversacionORM(Base):
    """Hilo de conversacion persistente de NEXORA AssisGo (entidad 29)."""

    __tablename__ = "conversaciones"
    __table_args__ = (
        CheckConstraint("tokens_acumulados >= 0", name="ck_conversaciones_tokens_pos"),
        Index("ix_conversaciones_usuario_updated", "usuario_id", "updated_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    usuario_id: Mapped[int] = mapped_column(
        ForeignKey("usuarios.id", ondelete="CASCADE"), nullable=False
    )
    titulo: Mapped[str] = mapped_column(String(220), nullable=False, default="Nueva conversación")
    contexto_modulo: Mapped[str] = mapped_column(String(32), nullable=False, default="dashboard")
    resumen_comprimido: Mapped[str] = mapped_column(Text, nullable=False, default="")
    tokens_acumulados: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow
    )

    mensajes: Mapped[list[MensajeConversacionORM]] = relationship(
        back_populates="conversacion",
        cascade="all, delete-orphan",
    )
    operaciones: Mapped[list[OperacionAsistenteORM]] = relationship(
        back_populates="conversacion",
        cascade="all, delete-orphan",
    )


class MensajeConversacionORM(Base):
    """Historial auditable de mensajes y consumo de tokens por turno (entidad 30)."""

    __tablename__ = "mensajes_conversacion"
    __table_args__ = (
        CheckConstraint("rol IN ('user', 'assistant', 'tool')", name="ck_mensajes_conv_rol"),
        CheckConstraint("tokens_in >= 0", name="ck_mensajes_conv_tokens_in"),
        CheckConstraint("tokens_out >= 0", name="ck_mensajes_conv_tokens_out"),
        Index("ix_mensajes_conv_id_created", "conversacion_id", "created_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    conversacion_id: Mapped[int] = mapped_column(
        ForeignKey("conversaciones.id", ondelete="CASCADE"), nullable=False
    )
    rol: Mapped[str] = mapped_column(String(16), nullable=False)
    contenido: Mapped[str] = mapped_column(Text, nullable=False, default="")
    tool_calls_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    adjuntos_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    tokens_in: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    tokens_out: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    proveedor: Mapped[str] = mapped_column(String(48), nullable=False, default="")
    modelo: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )

    conversacion: Mapped[ConversacionORM] = relationship(back_populates="mensajes")


class OperacionAsistenteORM(Base):
    """Operaciones de lectura/escritura de AssisGo con preview, fingerprint anti-stale y TTL (entidad 31)."""

    __tablename__ = "operaciones_asistente"
    __table_args__ = (
        CheckConstraint("tipo_permiso IN ('read', 'write')", name="ck_op_asistente_permiso"),
        CheckConstraint(
            "estado IN ('executed', 'pending_confirmation', 'executing', 'confirmed', 'rejected', 'expired_stale', 'failed')",
            name="ck_op_asistente_estado",
        ),
        UniqueConstraint("idempotency_key", name="uq_op_asistente_idempotency_key"),
        Index("ix_op_asistente_conv_estado", "conversacion_id", "estado"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    conversacion_id: Mapped[int] = mapped_column(
        ForeignKey("conversaciones.id", ondelete="CASCADE"), nullable=False
    )
    mensaje_id: Mapped[int | None] = mapped_column(
        ForeignKey("mensajes_conversacion.id", ondelete="SET NULL"), nullable=True
    )
    tool_name: Mapped[str] = mapped_column(String(64), nullable=False)
    tipo_permiso: Mapped[str] = mapped_column(String(12), nullable=False)
    parametros_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    preview_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    state_fingerprint: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    estado: Mapped[str] = mapped_column(
        String(24), nullable=False, default="pending_confirmation"
    )
    resultado_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    confirmado_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )
    idempotency_key: Mapped[str | None] = mapped_column(String(64), nullable=True)
    claimed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    conversacion: Mapped[ConversacionORM] = relationship(back_populates="operaciones")


class OperacionAsistenteAuditoriaORM(Base):
    """Recibo transaccional inequivoco de ejecucion de mutaciones de AssisGo (entidad 32)."""

    __tablename__ = "operaciones_asistente_auditoria"
    __table_args__ = (
        UniqueConstraint("operacion_id", name="uq_op_audit_operacion_id"),
        UniqueConstraint("idempotency_key", name="uq_op_audit_idempotency_key"),
        Index("ix_op_audit_tool_entidad", "tool_name", "entidad_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    operacion_id: Mapped[int] = mapped_column(
        ForeignKey("operaciones_asistente.id", ondelete="CASCADE"), nullable=False
    )
    idempotency_key: Mapped[str] = mapped_column(String(64), nullable=False)
    tool_name: Mapped[str] = mapped_column(String(64), nullable=False)
    entidad_tipo: Mapped[str] = mapped_column(String(48), nullable=False)
    entidad_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    pre_state_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    post_state_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    executed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )

