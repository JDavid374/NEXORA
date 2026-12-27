"""Resolucion multiplataforma de rutas de datos, configuracion y recursos."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from platformdirs import user_config_dir, user_data_dir

APP_NAME = "NEXORA"


@dataclass(frozen=True, slots=True)
class AppPaths:
    """Rutas canonicas de almacenamiento y recursos de NEXORA."""

    config_dir: Path
    config_file: Path
    data_dir: Path
    db_file: Path
    backups_dir: Path
    attachments_dir: Path
    logs_dir: Path
    ai_models_dir: Path
    resources_dir: Path
    branding_dir: Path
    fonts_dir: Path
    qml_dir: Path

    @property
    def exports_dir(self) -> Path:
        """Directorio de exportaciones rapidas (p. ej. calendario .ics para abrir en el sistema)."""
        return self.data_dir / "exports"

    def ensure_runtime_dirs(self) -> None:
        """Crea directorios de ejecucion si no existen."""
        for directory in (
            self.config_dir,
            self.data_dir,
            self.backups_dir,
            self.attachments_dir,
            self.logs_dir,
        ):
            directory.mkdir(parents=True, exist_ok=True)


def resolve_package_root() -> Path:
    """Devuelve la ruta raiz del paquete `nexora`."""
    return Path(__file__).resolve().parents[2]


def resolve_shared_ai_models_dir() -> Path:
    """Ruta compartida `%LOCALAPPDATA%\\NEXORA\\ai_models` preservada entre sesiones y modo efimero."""
    return Path(user_data_dir(appname=APP_NAME, appauthor=False)) / "ai_models"


def resolve_app_paths(
    *,
    config_dir_override: Path | None = None,
    data_dir_override: Path | None = None,
    ai_models_dir_override: Path | None = None,
) -> AppPaths:
    """Resuelve rutas segun SO (platformdirs) o overrides controlados en pruebas."""
    cfg_dir = (
        config_dir_override
        if config_dir_override is not None
        else Path(user_config_dir(appname=APP_NAME, appauthor=False, roaming=True))
    )
    base_data_dir = (
        data_dir_override
        if data_dir_override is not None
        else Path(user_data_dir(appname=APP_NAME, appauthor=False))
    )
    ai_dir = (
        ai_models_dir_override
        if ai_models_dir_override is not None
        else (
            base_data_dir / "ai_models"
            if data_dir_override is not None
            else resolve_shared_ai_models_dir()
        )
    )
    pkg_root = resolve_package_root()
    resources_dir = pkg_root / "resources"
    return AppPaths(
        config_dir=cfg_dir,
        config_file=cfg_dir / "nexora_config.json",
        data_dir=base_data_dir / "data",
        db_file=base_data_dir / "data" / "nexora.db",
        backups_dir=base_data_dir / "backups",
        attachments_dir=base_data_dir / "attachments",
        logs_dir=base_data_dir / "logs",
        ai_models_dir=ai_dir,
        resources_dir=resources_dir,
        branding_dir=resources_dir / "branding",
        fonts_dir=resources_dir / "fonts",
        qml_dir=pkg_root / "presentation" / "qml",
    )
