"""Entidades de dominio para la inspección y gestión de almacenamiento de NEXORA."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any


def format_storage_bytes(num_bytes: int) -> str:
    """Formatea un tamaño en bytes a una representación legible en español."""
    safe = max(0, int(num_bytes))
    if safe < 1024:
        return f"{safe} B"
    units = ("KB", "MB", "GB", "TB")
    value = float(safe)
    for unit in units:
        value /= 1024.0
        if value < 1024.0 or unit == "TB":
            if value >= 100.0:
                return f"{value:.0f} {unit}"
            if value >= 10.0:
                return f"{value:.1f} {unit}"
            return f"{value:.2f} {unit}"
    return f"{safe} B"


@dataclass(frozen=True, slots=True)
class StorageCategoryUsage:
    """Consumo real de almacenamiento de una categoría de NEXORA."""

    key: str
    label: str
    description: str
    size_bytes: int
    file_count: int
    inaccessible_count: int = 0
    exists: bool = True
    paths: tuple[str, ...] = ()
    cleanable: bool = False

    def __post_init__(self) -> None:
        if self.size_bytes < 0:
            raise ValueError("size_bytes no puede ser negativo")
        if self.file_count < 0:
            raise ValueError("file_count no puede ser negativo")
        if self.inaccessible_count < 0:
            raise ValueError("inaccessible_count no puede ser negativo")

    @property
    def size_label(self) -> str:
        return format_storage_bytes(self.size_bytes)


@dataclass(frozen=True, slots=True)
class StorageSummary:
    """Resumen consolidado y sin doble conteo del almacenamiento real de NEXORA."""

    categories: tuple[StorageCategoryUsage, ...]
    total_nexora_bytes: int
    total_file_count: int
    disk_total_bytes: int
    disk_available_bytes: int
    disk_path: str
    inaccessible_entries: int
    warnings: tuple[str, ...]
    cleanable_cache_bytes: int
    cleanable_cache_files: int
    measured_at_utc: datetime

    def __post_init__(self) -> None:
        if self.total_nexora_bytes < 0:
            raise ValueError("total_nexora_bytes no puede ser negativo")
        if self.disk_total_bytes < 0 or self.disk_available_bytes < 0:
            raise ValueError("Los valores de espacio en disco no pueden ser negativos")

    @property
    def total_nexora_label(self) -> str:
        return format_storage_bytes(self.total_nexora_bytes)

    @property
    def disk_available_label(self) -> str:
        return format_storage_bytes(self.disk_available_bytes)

    @property
    def disk_total_label(self) -> str:
        return format_storage_bytes(self.disk_total_bytes)

    @property
    def cleanable_cache_label(self) -> str:
        return format_storage_bytes(self.cleanable_cache_bytes)

    def category_share_percent(self, category: StorageCategoryUsage) -> float:
        """Porcentaje que representa una categoría dentro del espacio total de NEXORA."""
        if self.total_nexora_bytes <= 0 or category.size_bytes <= 0:
            return 0.0
        return round((category.size_bytes / self.total_nexora_bytes) * 100.0, 1)

    def nexora_disk_share_percent(self) -> float:
        """Porcentaje del volumen de disco que ocupa NEXORA actualmente."""
        if self.disk_total_bytes <= 0 or self.total_nexora_bytes <= 0:
            return 0.0
        return round(min(100.0, (self.total_nexora_bytes / self.disk_total_bytes) * 100.0), 2)

    def get_category(self, key: str) -> StorageCategoryUsage | None:
        for cat in self.categories:
            if cat.key == key:
                return cat
        return None

    def to_view_dict(self) -> dict[str, Any]:
        """Serializa el resumen a una estructura lista para ViewModel y QML."""
        category_rows = [
            {
                "key": cat.key,
                "label": cat.label,
                "description": cat.description,
                "sizeBytes": int(cat.size_bytes),
                "sizeLabel": cat.size_label,
                "fileCount": int(cat.file_count),
                "inaccessibleCount": int(cat.inaccessible_count),
                "exists": bool(cat.exists),
                "sharePercent": self.category_share_percent(cat),
                "cleanable": bool(cat.cleanable),
                "paths": list(cat.paths),
            }
            for cat in self.categories
        ]
        return {
            "categories": category_rows,
            "totalBytes": int(self.total_nexora_bytes),
            "totalLabel": self.total_nexora_label,
            "totalFiles": int(self.total_file_count),
            "diskTotalBytes": int(self.disk_total_bytes),
            "diskTotalLabel": self.disk_total_label,
            "diskAvailableBytes": int(self.disk_available_bytes),
            "diskAvailableLabel": self.disk_available_label,
            "diskPath": self.disk_path,
            "nexoraDiskSharePercent": self.nexora_disk_share_percent(),
            "inaccessibleEntries": int(self.inaccessible_entries),
            "warnings": list(self.warnings),
            "cleanableCacheBytes": int(self.cleanable_cache_bytes),
            "cleanableCacheFiles": int(self.cleanable_cache_files),
            "cleanableCacheLabel": self.cleanable_cache_label,
        }


@dataclass(frozen=True, slots=True)
class CacheCleanupResult:
    """Resultado de una limpieza explícita de caché temporal confirmada por el usuario."""

    removed_files: int
    freed_bytes: int
    failed_entries: int = 0
    warnings: tuple[str, ...] = ()

    @property
    def freed_label(self) -> str:
        return format_storage_bytes(self.freed_bytes)
