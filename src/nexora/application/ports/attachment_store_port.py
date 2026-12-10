"""Puerto para gestion local de archivos adjuntos de actividades (copia gestionada o enlace)."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from nexora.domain.enums.domain_enums import AttachmentStorageMode


@dataclass(frozen=True, slots=True)
class StoredAttachmentInfo:
    modo_almacenamiento: AttachmentStorageMode
    ruta_relativa: str
    nombre_original: str
    tamano_bytes: int
    sha256: str


class AttachmentStorePort(Protocol):
    """Almacena, valida, resuelve y elimina adjuntos locales con proteccion contra path traversal."""

    def store_attachment(
        self,
        *,
        actividad_id: int,
        source_path: Path,
        modo: AttachmentStorageMode = AttachmentStorageMode.COPIA_GESTIONADA,
    ) -> StoredAttachmentInfo: ...

    def resolve_attachment_path(
        self,
        *,
        modo: AttachmentStorageMode,
        ruta_relativa: str,
    ) -> Path: ...

    def delete_managed_file(self, *, modo: AttachmentStorageMode, ruta_relativa: str) -> None: ...
