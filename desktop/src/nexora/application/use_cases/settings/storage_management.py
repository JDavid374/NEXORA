"""Casos de uso de consulta de almacenamiento y limpieza segura de caché temporal."""

from __future__ import annotations

from nexora.application.ports.storage_port import StorageInspectorPort
from nexora.domain.entities.storage import CacheCleanupResult, StorageSummary


class GetStorageSummaryUseCase:
    """Consulta el consumo real de almacenamiento de NEXORA sin efectos secundarios."""

    def __init__(self, inspector: StorageInspectorPort) -> None:
        self._inspector = inspector

    def execute(self) -> StorageSummary:
        summary = self._inspector.inspect_storage()
        computed_total = sum(cat.size_bytes for cat in summary.categories)
        if computed_total != summary.total_nexora_bytes:
            return StorageSummary(
                categories=summary.categories,
                total_nexora_bytes=computed_total,
                total_file_count=sum(cat.file_count for cat in summary.categories),
                disk_total_bytes=summary.disk_total_bytes,
                disk_available_bytes=summary.disk_available_bytes,
                disk_path=summary.disk_path,
                inaccessible_entries=summary.inaccessible_entries,
                warnings=summary.warnings,
                cleanable_cache_bytes=summary.cleanable_cache_bytes,
                cleanable_cache_files=summary.cleanable_cache_files,
                measured_at_utc=summary.measured_at_utc,
            )
        return summary


class ClearSafeCacheUseCase:
    """Ejecuta la limpieza explícita de caché temporal (solo archivos regenerables)."""

    def __init__(self, inspector: StorageInspectorPort) -> None:
        self._inspector = inspector

    def execute(self) -> CacheCleanupResult:
        return self._inspector.clear_safe_cache()
