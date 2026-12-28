"""Inspector y limpieza segura de dependencias y datos locales para el desinstalador de NEXORA."""

from __future__ import annotations

import shutil
from dataclasses import dataclass
from pathlib import Path

from nexora.infrastructure.configuration.paths import AppPaths, resolve_app_paths


def _dir_size_and_count(directory: Path) -> tuple[int, int]:
    if not directory.exists() or not directory.is_dir():
        return (0, 0)
    total = 0
    count = 0
    for item in directory.rglob("*"):
        if item.is_file():
            try:
                total += int(item.stat().st_size)
                count += 1
            except OSError:
                continue
    return (total, count)


def format_size_mb(size_bytes: int) -> str:
    if size_bytes <= 0:
        return "0 MB"
    mb = size_bytes / (1024 * 1024)
    if mb < 0.1:
        return f"{max(1, int(size_bytes / 1024))} KB"
    if mb >= 1024:
        return f"{mb / 1024:.2f} GB"
    return f"{mb:.1f} MB"


@dataclass(frozen=True, slots=True)
class UninstallInventory:
    """Resumen de componentes opcionales y datos del usuario detectados antes de desinstalar."""

    ai_models_dir: Path
    ai_models_exists: bool
    ai_models_bytes: int
    ai_models_files: int
    data_dir: Path
    db_file: Path
    db_exists: bool
    db_bytes: int
    attachments_dir: Path
    attachments_bytes: int
    attachments_files: int
    config_file: Path
    config_exists: bool
    logs_dir: Path

    @property
    def total_ai_label(self) -> str:
        return format_size_mb(self.ai_models_bytes)

    @property
    def total_user_data_bytes(self) -> int:
        return self.db_bytes + self.attachments_bytes

    @property
    def total_user_data_label(self) -> str:
        return format_size_mb(self.total_user_data_bytes)


def inspect_uninstall_inventory(paths: AppPaths | None = None) -> UninstallInventory:
    """Inspecciona si existen modelos GGUF/`llama-server.exe`, BD, adjuntos y configuracion."""
    p = paths if paths is not None else resolve_app_paths()
    ai_bytes, ai_files = _dir_size_and_count(p.ai_models_dir)
    att_bytes, att_files = _dir_size_and_count(p.attachments_dir)
    db_bytes = 0
    db_exists = p.db_file.is_file()
    if db_exists:
        try:
            db_bytes = int(p.db_file.stat().st_size)
        except OSError:
            db_bytes = 0

    return UninstallInventory(
        ai_models_dir=p.ai_models_dir,
        ai_models_exists=ai_files > 0 or p.ai_models_dir.is_dir(),
        ai_models_bytes=ai_bytes,
        ai_models_files=ai_files,
        data_dir=p.data_dir,
        db_file=p.db_file,
        db_exists=db_exists,
        db_bytes=db_bytes,
        attachments_dir=p.attachments_dir,
        attachments_bytes=att_bytes,
        attachments_files=att_files,
        config_file=p.config_file,
        config_exists=p.config_file.is_file(),
        logs_dir=p.logs_dir,
    )


def remove_selected_uninstall_items(
    inventory: UninstallInventory,
    *,
    remove_ai_models: bool = True,
    remove_user_data: bool = False,
    remove_config: bool = False,
    remove_logs: bool = True,
) -> list[str]:
    """Elimina unicamente las categorias elegidas por el usuario; nunca toca lo conservado."""
    removed: list[str] = []

    if remove_ai_models and inventory.ai_models_dir.exists():
        shutil.rmtree(inventory.ai_models_dir, ignore_errors=True)
        removed.append("ai_models")

    if remove_user_data:
        if inventory.data_dir.exists():
            shutil.rmtree(inventory.data_dir, ignore_errors=True)
            removed.append("data")
        if inventory.attachments_dir.exists():
            shutil.rmtree(inventory.attachments_dir, ignore_errors=True)
            removed.append("attachments")
        backups_dir = inventory.data_dir.parent / "backups"
        if backups_dir.exists():
            shutil.rmtree(backups_dir, ignore_errors=True)
            removed.append("backups")

    if remove_config and inventory.config_file.exists():
        inventory.config_file.unlink(missing_ok=True)
        removed.append("config")

    if remove_logs and inventory.logs_dir.exists():
        shutil.rmtree(inventory.logs_dir, ignore_errors=True)
        removed.append("logs")

    return removed
