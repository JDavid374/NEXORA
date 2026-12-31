"""Inspector real de almacenamiento local de NEXORA (sin doble conteo y solo lectura)."""

from __future__ import annotations

import os
import shutil
from datetime import UTC, datetime
from pathlib import Path

from nexora.domain.entities.storage import (
    CacheCleanupResult,
    StorageCategoryUsage,
    StorageSummary,
)
from nexora.infrastructure.configuration.paths import AppPaths

_MAX_WARNINGS = 20

FileIdentity = tuple[int, int] | str


def _file_identity(path_str: str, stat_result: os.stat_result) -> FileIdentity:
    """Identidad única de archivo para evitar doble conteo ante rutas solapadas o enlaces duros."""
    st = stat_result
    if not st.st_ino:
        # En Windows, DirEntry.stat() usa WIN32_FIND_DATA (st_ino == 0); os.lstat() obtiene el inodo NTFS real.
        try:
            st = os.lstat(path_str)
        except OSError:
            return os.path.normcase(os.path.abspath(path_str))
    if st.st_ino:
        return (int(st.st_dev), int(st.st_ino))
    return os.path.normcase(os.path.abspath(path_str))


class LocalStorageInspector:
    """Calcula consumo real de almacenamiento sobre `AppPaths` sin modificar archivos."""

    def __init__(self, paths: AppPaths) -> None:
        self._paths = paths

    def _safe_cache_dirs(self) -> tuple[Path, ...]:
        """Carpetas de caché estrictamente regenerables que pueden limpiarse bajo confirmación."""
        return (
            self._paths.data_dir / "updates",
            self._paths.exports_dir,
            self._paths.data_dir.parent / "cache",
        )

    def _resolve_disk_anchor(self) -> Path | None:
        """Encuentra el directorio existente más cercano para consultar el volumen real en disco."""
        candidates = (
            self._paths.data_dir,
            self._paths.data_dir.parent,
            self._paths.config_dir,
            self._paths.ai_models_dir,
        )
        for candidate in candidates:
            cur = candidate
            while True:
                try:
                    if cur.exists():
                        return cur
                except OSError:
                    break
                if cur.parent == cur:
                    break
                cur = cur.parent
        return None

    def _scan_roots(
        self,
        roots: tuple[Path, ...],
        seen_files: set[FileIdentity],
        warnings: list[str],
    ) -> tuple[int, int, int, bool]:
        """Escanea raíces de forma iterativa sin seguir enlaces simbólicos ni crear carpetas.

        Devuelve `(total_bytes, file_count, inaccessible_count, any_exists)`.
        """
        total_bytes = 0
        file_count = 0
        inaccessible = 0
        any_exists = False
        visited_dirs: set[str] = set()

        for root in roots:
            try:
                exists = root.exists()
            except OSError as exc:
                inaccessible += 1
                if len(warnings) < _MAX_WARNINGS:
                    warnings.append(f"No se pudo acceder a {root}: {exc}")
                continue

            if not exists:
                continue

            any_exists = True
            try:
                if root.is_symlink():
                    continue
                if root.is_file():
                    st = root.stat(follow_symlinks=False)
                    ident = _file_identity(str(root), st)
                    if ident not in seen_files:
                        seen_files.add(ident)
                        total_bytes += max(0, int(st.st_size))
                        file_count += 1
                    continue
            except OSError as exc:
                inaccessible += 1
                if len(warnings) < _MAX_WARNINGS:
                    warnings.append(f"No se pudo leer {root}: {exc}")
                continue

            stack: list[Path] = [root]
            while stack:
                current_dir = stack.pop()
                norm_dir = os.path.normcase(os.path.abspath(str(current_dir)))
                if norm_dir in visited_dirs:
                    continue
                visited_dirs.add(norm_dir)

                try:
                    with os.scandir(current_dir) as it:
                        for entry in it:
                            try:
                                if entry.is_symlink():
                                    continue
                                if entry.is_dir(follow_symlinks=False):
                                    stack.append(Path(entry.path))
                                elif entry.is_file(follow_symlinks=False):
                                    st = entry.stat(follow_symlinks=False)
                                    ident = _file_identity(entry.path, st)
                                    if ident not in seen_files:
                                        seen_files.add(ident)
                                        total_bytes += max(0, int(st.st_size))
                                        file_count += 1
                            except OSError as exc:
                                inaccessible += 1
                                if len(warnings) < _MAX_WARNINGS:
                                    warnings.append(f"Elemento inaccesible ({entry.path}): {exc}")
                except OSError as exc:
                    inaccessible += 1
                    if len(warnings) < _MAX_WARNINGS:
                        warnings.append(f"Carpeta inaccesible ({current_dir}): {exc}")

        return (total_bytes, file_count, inaccessible, any_exists)

    def inspect_storage(self) -> StorageSummary:
        """Inspecciona el almacenamiento real de NEXORA sin doble conteo ni modificaciones."""
        seen_files: set[FileIdentity] = set()
        warnings: list[str] = []

        # 1. Modelos de IA local
        ai_roots = (self._paths.ai_models_dir,)
        ai_bytes, ai_files, ai_inacc, ai_exists = self._scan_roots(ai_roots, seen_files, warnings)
        cat_ai = StorageCategoryUsage(
            key="ai_models",
            label="Modelos de IA",
            description="Modelos locales descargados y motor local de inteligencia artificial",
            size_bytes=ai_bytes,
            file_count=ai_files,
            inaccessible_count=ai_inacc,
            exists=ai_exists,
            paths=(str(self._paths.ai_models_dir),),
            cleanable=False,
        )

        # 2. Adjuntos (AssisGo y archivos adjuntos gestionados por NEXORA)
        att_roots = (self._paths.attachments_dir,)
        att_bytes, att_files, att_inacc, att_exists = self._scan_roots(
            att_roots, seen_files, warnings
        )
        cat_att = StorageCategoryUsage(
            key="attachments",
            label="Adjuntos",
            description="Archivos adjuntos utilizados en AssisGo y actividades",
            size_bytes=att_bytes,
            file_count=att_files,
            inaccessible_count=att_inacc,
            exists=att_exists,
            paths=(str(self._paths.attachments_dir),),
            cleanable=False,
        )

        # 3. Copias de seguridad
        bkp_roots = (self._paths.backups_dir,)
        bkp_bytes, bkp_files, bkp_inacc, bkp_exists = self._scan_roots(
            bkp_roots, seen_files, warnings
        )
        cat_bkp = StorageCategoryUsage(
            key="backups",
            label="Copias de seguridad",
            description="Respaldos integrales ZIP y copias automáticas de seguridad",
            size_bytes=bkp_bytes,
            file_count=bkp_files,
            inaccessible_count=bkp_inacc,
            exists=bkp_exists,
            paths=(str(self._paths.backups_dir),),
            cleanable=False,
        )

        # 4. Caché (separando subdirectorios limpiables de logs activos, sin doble conteo)
        cleanable_roots = self._safe_cache_dirs()
        clean_bytes, clean_files, clean_inacc, clean_exists = self._scan_roots(
            cleanable_roots, seen_files, warnings
        )
        logs_roots = (self._paths.logs_dir,)
        logs_bytes, logs_files, logs_inacc, logs_exists = self._scan_roots(
            logs_roots, seen_files, warnings
        )
        cache_paths = tuple(str(p) for p in (*cleanable_roots, self._paths.logs_dir))
        cat_cache = StorageCategoryUsage(
            key="cache",
            label="Caché",
            description="Descargas temporales de actualización, exportaciones rápidas y registros",
            size_bytes=clean_bytes + logs_bytes,
            file_count=clean_files + logs_files,
            inaccessible_count=clean_inacc + logs_inacc,
            exists=clean_exists or logs_exists,
            paths=cache_paths,
            cleanable=clean_bytes > 0,
        )

        # 5. Datos principales de la aplicación (base de datos SQLite y configuración)
        #    Como `seen_files` ya contiene actualizaciones/exportaciones/adjuntos/respaldos/modelos,
        #    escanear `data_dir` y `config_dir` nunca duplica ningún archivo.
        core_roots = (self._paths.data_dir, self._paths.config_dir)
        core_bytes, core_files, core_inacc, core_exists = self._scan_roots(
            core_roots, seen_files, warnings
        )
        cat_core = StorageCategoryUsage(
            key="core_data",
            label="Base de datos y configuración",
            description="Base de datos local de horarios, tareas y preferencias de NEXORA",
            size_bytes=core_bytes,
            file_count=core_files,
            inaccessible_count=core_inacc,
            exists=core_exists,
            paths=(str(self._paths.data_dir), str(self._paths.config_dir)),
            cleanable=False,
        )

        categories = (cat_ai, cat_att, cat_bkp, cat_cache, cat_core)
        total_bytes = sum(c.size_bytes for c in categories)
        total_files = sum(c.file_count for c in categories)
        total_inaccessible = sum(c.inaccessible_count for c in categories)

        disk_total = 0
        disk_free = 0
        anchor = self._resolve_disk_anchor()
        disk_path = str(anchor) if anchor is not None else str(self._paths.data_dir)
        if anchor is not None:
            try:
                usage = shutil.disk_usage(anchor)
                disk_total = max(0, int(usage.total))
                disk_free = max(0, int(usage.free))
            except OSError as exc:
                if len(warnings) < _MAX_WARNINGS:
                    warnings.append(f"No se pudo consultar el espacio disponible en disco: {exc}")

        return StorageSummary(
            categories=categories,
            total_nexora_bytes=total_bytes,
            total_file_count=total_files,
            disk_total_bytes=disk_total,
            disk_available_bytes=disk_free,
            disk_path=disk_path,
            inaccessible_entries=total_inaccessible,
            warnings=tuple(warnings),
            cleanable_cache_bytes=clean_bytes,
            cleanable_cache_files=clean_files,
            measured_at_utc=datetime.now(UTC),
        )

    def clear_safe_cache(self) -> CacheCleanupResult:
        """Elimina únicamente archivos temporales regenerables (updates, exports y cache).

        Nunca elimina base de datos, configuración, adjuntos, modelos de IA, respaldos ni claves.
        """
        removed_files = 0
        freed_bytes = 0
        failed_entries = 0
        warnings: list[str] = []

        protected_resolved = {
            os.path.normcase(os.path.abspath(str(p)))
            for p in (
                self._paths.db_file,
                self._paths.config_file,
                self._paths.ai_models_dir,
                self._paths.attachments_dir,
                self._paths.backups_dir,
                self._paths.logs_dir,
            )
        }

        for cache_dir in self._safe_cache_dirs():
            try:
                if not cache_dir.exists() or cache_dir.is_symlink() or not cache_dir.is_dir():
                    continue
            except OSError as exc:
                failed_entries += 1
                if len(warnings) < _MAX_WARNINGS:
                    warnings.append(f"No se pudo inspeccionar {cache_dir}: {exc}")
                continue

            # Recorrer en post-orden (archivos y subcarpetas primero) sin eliminar la raíz protegida
            entries_to_clean: list[Path] = []
            try:
                for root_str, dirnames, filenames in os.walk(cache_dir, topdown=False):
                    root_p = Path(root_str)
                    for fname in filenames:
                        entries_to_clean.append(root_p / fname)
                    for dname in dirnames:
                        entries_to_clean.append(root_p / dname)
            except OSError as exc:
                failed_entries += 1
                if len(warnings) < _MAX_WARNINGS:
                    warnings.append(f"Error recorriendo caché {cache_dir}: {exc}")
                continue

            for target in entries_to_clean:
                norm_target = os.path.normcase(os.path.abspath(str(target)))
                if norm_target in protected_resolved:
                    continue
                try:
                    if target.is_symlink():
                        continue
                    if target.is_file():
                        size = max(0, int(target.stat(follow_symlinks=False).st_size))
                        target.unlink()
                        removed_files += 1
                        freed_bytes += size
                    elif target.is_dir():
                        # Solo eliminar subcarpetas si quedaron vacías
                        target.rmdir()
                except OSError as exc:
                    failed_entries += 1
                    if len(warnings) < _MAX_WARNINGS:
                        warnings.append(f"No se pudo limpiar {target.name}: {exc}")

        return CacheCleanupResult(
            removed_files=removed_files,
            freed_bytes=freed_bytes,
            failed_entries=failed_entries,
            warnings=tuple(warnings),
        )
