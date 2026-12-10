"""Entidades puras del dominio academico (sin dependencias de PySide6 ni SQLAlchemy)."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from datetime import date

from nexora.domain.enums.domain_enums import (
    GroupCategory,
    LocationZone,
    ReconciliationStatus,
)


def compute_session_fingerprint(
    *,
    dia_semana: int,
    hora_inicio_min: int,
    hora_fin_min: int,
    ubicacion_canonica: str,
    fecha_inicio: date | None,
    fecha_fin: date | None,
    ordinal: int = 0,
) -> str:
    """Huella determinista de contenido de una sesion de clase para reconciliacion multi-etapa."""
    fi = fecha_inicio.isoformat() if fecha_inicio is not None else "NONE"
    ff = fecha_fin.isoformat() if fecha_fin is not None else "NONE"
    raw = (
        f"{dia_semana}|{hora_inicio_min}|{hora_fin_min}|"
        f"{ubicacion_canonica.strip().upper()}|{fi}|{ff}|{ordinal}"
    )
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:32]


@dataclass(slots=True)
class PeriodoAcademico:
    codigo: str
    anio: int
    semestre: int
    programa: str
    pensum: str
    es_objetivo: bool = False
    es_historico: bool = False
    fecha_inicio: date | None = None
    fecha_fin: date | None = None
    id: int | None = None


@dataclass(slots=True)
class Asignatura:
    codigo: str
    nombre: str
    estado: str = "ACTIVO"
    es_especial_upc: bool = False
    id: int | None = None


@dataclass(slots=True)
class Docente:
    identificacion: str
    nombre_completo: str | None = None
    origen_registro: str = "listado_pdf"
    id: int | None = None


@dataclass(slots=True)
class Ubicacion:
    nombre_original: str
    nombre_canonico: str
    zona_sede: LocationZone = LocationZone.CAMPUS_PRINCIPAL
    es_nref: bool = False
    id: int | None = None


@dataclass(slots=True)
class SesionClase:
    dia_semana: int
    hora_inicio_min: int
    hora_fin_min: int
    hora_texto_raw: str
    fecha_inicio: date | None
    fecha_fin: date | None
    ubicacion_canonica: str
    ubicacion_original: str
    zona_sede: LocationZone
    es_nref: bool
    docente_ids: list[str] = field(default_factory=list)
    tiene_ndoc: bool = False
    session_fingerprint: str = ""
    activa_en_ultima_oferta: bool = True
    reconciliacion_estado: ReconciliationStatus = ReconciliationStatus.CONCILIADA
    es_override_manual: bool = False
    fuente_pagina_inicio: int = 1
    fuente_pagina_fin: int = 1
    bbox_json: str = "{}"
    texto_crudo: str = ""
    id: int | None = None
    grupo_id: int | None = None
    ubicacion_id: int | None = None


@dataclass(slots=True)
class Grupo:
    asignatura_codigo: str
    asignatura_nombre: str
    numero_grupo: str
    etiqueta_sede: str
    codigo_canonico: str
    categoria_grupo: GroupCategory
    disciplina_detectada: str | None = None
    activo_en_ultima_oferta: bool = True
    sesiones: list[SesionClase] = field(default_factory=list)
    id: int | None = None
    periodo_id: int | None = None
    asignatura_id: int | None = None
