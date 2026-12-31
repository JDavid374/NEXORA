"""Puerto de aplicación para inspeccionar y limpiar caché temporal de almacenamiento."""

from __future__ import annotations

from typing import Protocol

from nexora.domain.entities.storage import CacheCleanupResult, StorageSummary


class StorageInspectorPort(Protocol):
    """Contrato de solo lectura para inspección de disco y limpieza explícita de caché."""

    def inspect_storage(self) -> StorageSummary:
        """Calcula el uso real de disco de NEXORA sin modificar archivos ni carpetas."""

    def clear_safe_cache(self) -> CacheCleanupResult:
        """Elimina exclusivamente archivos de caché temporal regenerables tras confirmación."""
