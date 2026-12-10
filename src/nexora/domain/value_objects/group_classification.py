"""Objetos de valor para identidad y clasificacion semantica de grupos academicos."""

from __future__ import annotations

from dataclasses import dataclass

from nexora.domain.enums.domain_enums import GroupCategory


@dataclass(frozen=True, slots=True)
class GroupClassification:
    """Identidad normalizada y categoria operativa de un grupo de Academusoft."""

    raw_label: str
    numero_grupo: str
    etiqueta_sede: str
    codigo_canonico: str
    categoria: GroupCategory
    disciplina_detectada: str | None = None
