"""Almacen local gestionado de adjuntos (copia gestionada o enlace externo con SHA-256)."""

from __future__ import annotations

import hashlib
import re
import shutil
from pathlib import Path

from nexora.application.ports.attachment_store_port import StoredAttachmentInfo
from nexora.domain.enums.domain_enums import AttachmentStorageMode
from nexora.domain.exceptions.errors import DomainValidationError, PersistenceError

DEFAULT_MAX_ATTACHMENT_BYTES = 25 * 1024 * 1024  # 25 MB
_SAFE_FILENAME_RE = re.compile(r"[^A-Za-z0-9._ -]+")


def _sanitize_filename(name: str) -> str:
    # Bloquear path traversal y caracteres ilegales de Windows
    base = Path(name).name.replace("..", "_")
    cleaned = _SAFE_FILENAME_RE.sub("_", base).strip(" ._")
    if not cleaned:
        cleaned = "adjunto"
    return cleaned[:160]


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


class LocalAttachmentStore:
    """Implementa `AttachmentStorePort` sobre `AppPaths.attachments_dir`."""

    def __init__(
        self,
        attachments_root: Path,
        *,
        max_bytes: int = DEFAULT_MAX_ATTACHMENT_BYTES,
    ) -> None:
        self._root = attachments_root.resolve()
        self._max_bytes = int(max_bytes)

    def store_attachment(
        self,
        *,
        actividad_id: int,
        source_path: Path,
        modo: AttachmentStorageMode = AttachmentStorageMode.COPIA_GESTIONADA,
    ) -> StoredAttachmentInfo:
        resolved_src = source_path.expanduser().resolve()
        if not resolved_src.exists() or not resolved_src.is_file():
            raise PersistenceError(f"Archivo adjunto no encontrado: {source_path}")

        size_bytes = int(resolved_src.stat().st_size)
        if size_bytes > self._max_bytes:
            limit_mb = self._max_bytes / (1024 * 1024)
            raise DomainValidationError(
                f"El archivo '{resolved_src.name}' excede el límite máximo de {limit_mb:.0f} MB."
            )

        digest = _sha256_file(resolved_src)
        orig_name = resolved_src.name[:255]

        if modo == AttachmentStorageMode.ENLACE_EXTERNO:
            return StoredAttachmentInfo(
                modo_almacenamiento=AttachmentStorageMode.ENLACE_EXTERNO,
                ruta_relativa=str(resolved_src),
                nombre_original=orig_name,
                tamano_bytes=size_bytes,
                sha256=digest,
            )

        safe_name = _sanitize_filename(orig_name)
        act_dir = (self._root / str(int(actividad_id))).resolve()
        # Verificar contencion estricta dentro de attachments_root
        if not act_dir.is_relative_to(self._root):
            raise DomainValidationError("Ruta de adjunto inválida (fuera del almacén gestionado).")
        act_dir.mkdir(parents=True, exist_ok=True)

        dest = act_dir / safe_name
        stem = dest.stem
        suffix = dest.suffix
        counter = 1
        while dest.exists():
            dest = act_dir / f"{stem}_{counter}{suffix}"
            counter += 1

        shutil.copy2(resolved_src, dest)
        rel_path = dest.relative_to(self._root).as_posix()
        return StoredAttachmentInfo(
            modo_almacenamiento=AttachmentStorageMode.COPIA_GESTIONADA,
            ruta_relativa=rel_path,
            nombre_original=orig_name,
            tamano_bytes=size_bytes,
            sha256=digest,
        )

    def resolve_attachment_path(
        self,
        *,
        modo: AttachmentStorageMode,
        ruta_relativa: str,
    ) -> Path:
        if modo == AttachmentStorageMode.ENLACE_EXTERNO:
            target = Path(ruta_relativa).expanduser().resolve()
            if not target.exists():
                raise PersistenceError(
                    f"El archivo enlazado ya no existe en su ubicación original: {target}"
                )
            return target

        candidate = (self._root / ruta_relativa).resolve()
        if not candidate.is_relative_to(self._root):
            raise DomainValidationError("Acceso denegado: ruta de adjunto fuera del almacén.")
        if not candidate.exists():
            raise PersistenceError(f"Archivo gestionado no encontrado: {candidate}")
        return candidate

    def delete_managed_file(self, *, modo: AttachmentStorageMode, ruta_relativa: str) -> None:
        if modo != AttachmentStorageMode.COPIA_GESTIONADA:
            return
        candidate = (self._root / ruta_relativa).resolve()
        if candidate.is_relative_to(self._root) and candidate.exists() and candidate.is_file():
            candidate.unlink(missing_ok=True)
