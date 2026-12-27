"""Entidades puras de ingesta documental Academusoft y comparacion historica."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any

from nexora.domain.enums.domain_enums import (
    ConfidenceLevel,
    ExtractionMethod,
    GroupCategory,
    LocationZone,
    ValidationStatus,
)


@dataclass(frozen=True, slots=True)
class ImportWarning:
    code: str
    message: str
    page: int | None = None
    subject_code: str | None = None
    group_code: str | None = None


@dataclass(slots=True)
class ParsedTeacherEntry:
    identificacion: str
    nombre_completo: str


@dataclass(slots=True)
class ParsedSessionCard:
    subject_code: str
    subject_name: str
    subject_state: str
    day_of_week: int  # 1=Lunes .. 7=Domingo
    raw_group_header: str
    numero_grupo: str
    etiqueta_sede: str
    codigo_canonico: str
    categoria_grupo: GroupCategory
    disciplina_detectada: str | None
    teacher_identifications: list[str]
    tiene_ndoc: bool
    raw_location: str
    canonical_location: str
    zona_sede: LocationZone
    es_nref: bool
    hora_texto_raw: str
    hora_inicio_min: int
    hora_fin_min: int
    fecha_inicio: date | None
    fecha_fin: date | None
    page_start: int
    page_end: int
    bbox: dict[str, float]
    raw_text: str
    session_fingerprint: str = ""


@dataclass(slots=True)
class ParsedSubjectOffer:
    codigo: str
    nombre: str
    estado: str
    es_especial_upc: bool
    sessions: list[ParsedSessionCard] = field(default_factory=list)


@dataclass(slots=True)
class ParsedOfferDocument:
    file_name: str
    file_path: str
    sha256: str
    total_pages: int
    extraction_method: ExtractionMethod
    report_timestamp_raw: str | None
    unidad_regional: str
    pensum: str
    programa: str
    periodo_codigo: str
    anio: int
    semestre: int
    metodologia: str
    nivel: str
    modalidad: str
    teachers: list[ParsedTeacherEntry] = field(default_factory=list)
    subjects: list[ParsedSubjectOffer] = field(default_factory=list)
    warnings: list[ImportWarning] = field(default_factory=list)


@dataclass(slots=True)
class ReconciliationSummary:
    periodo_id: int
    registro_importacion_id: int
    es_reimportacion: bool
    asignaturas_procesadas: int
    grupos_procesados: int
    sesiones_totales: int
    sesiones_exactas: int = 0
    sesiones_estructurales: int = 0
    sesiones_ambiguas: int = 0
    sesiones_nuevas: int = 0
    sesiones_ausentes: int = 0
    docentes_nuevos: int = 0
    docentes_enriquecidos: int = 0
    advertencias: list[ImportWarning] = field(default_factory=list)


@dataclass(slots=True)
class CoincidenciaHistorica:
    grupo_objetivo_id: int
    grupo_historico_id: int
    puntaje: float
    nivel_confianza: ConfidenceLevel
    evidencia: dict[str, Any]
    docente_sugerido_id: int | None = None
    docente_sugerido_identificacion: str | None = None
    docente_sugerido_nombre: str | None = None
    ubicacion_sugerida_id: int | None = None
    ubicacion_sugerida_nombre: str | None = None
    zona_sugerida: LocationZone | None = None
    disciplina_sugerida: str | None = None
    periodo_origen_codigo: str = ""
    grupo_origen_codigo: str = ""
    estado_validacion: ValidationStatus = ValidationStatus.SUGERIDA
    id: int | None = None


@dataclass(slots=True)
class FuenteDocumento:
    nombre_archivo: str
    ruta_local: str
    sha256: str
    tipo_fuente: str
    fecha_reporte_academusoft: str | None
    total_paginas: int
    metodo_extraccion: ExtractionMethod
    id: int | None = None
    creado_en: datetime | None = None
