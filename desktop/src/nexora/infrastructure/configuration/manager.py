"""Gestor de ciclo de vida de `nexora_config.json`: carga, migracion, recuperacion y escritura atomica."""

from __future__ import annotations

import json
import logging
import os
import shutil
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from nexora.domain.exceptions.errors import ConfigurationError
from nexora.infrastructure.configuration.schema import CURRENT_SCHEMA_VERSION, NexoraConfig

logger = logging.getLogger(__name__)

MigratorFn = Callable[[dict[str, Any]], dict[str, Any]]
_MIGRATORS: dict[int, MigratorFn] = {}


class ConfigManager:
    """Administra la persistencia segura de preferencias de NEXORA."""

    def __init__(self, config_path: Path) -> None:
        self._config_path = config_path
        self._recovery_warning: str | None = None

    @property
    def config_path(self) -> Path:
        return self._config_path

    @property
    def recovery_warning(self) -> str | None:
        return self._recovery_warning

    def load(self) -> NexoraConfig:
        """Carga, migra y valida `nexora_config.json` recuperando errores automaticamente."""
        self._recovery_warning = None

        if not self._config_path.exists():
            default_cfg = NexoraConfig()
            self.save(default_cfg)
            return default_cfg

        try:
            raw_text = self._config_path.read_text(encoding="utf-8")
            raw_data = json.loads(raw_text)
        except (OSError, json.JSONDecodeError) as exc:
            backup_path = self._backup_corrupt_file("corrupt")
            logger.warning(
                "Configuracion JSON invalida (%s). Respaldada en %s; restaurando defaults.",
                exc,
                backup_path,
            )
            self._recovery_warning = (
                "Se detecto un archivo de configuracion danado. "
                f"Se guardo un respaldo en '{backup_path.name}' y se restauraron los valores por defecto."
            )
            default_cfg = NexoraConfig()
            self.save(default_cfg)
            return default_cfg

        if not isinstance(raw_data, dict):
            backup_path = self._backup_corrupt_file("corrupt")
            self._recovery_warning = (
                "El archivo de configuracion no contiene un objeto JSON valido. "
                f"Respaldo creado en '{backup_path.name}'."
            )
            default_cfg = NexoraConfig()
            self.save(default_cfg)
            return default_cfg

        migrated_data, was_migrated = self._apply_migrations(raw_data)

        try:
            config = NexoraConfig.model_validate(migrated_data)
            if was_migrated:
                self.save(config)
            return config
        except ValidationError as exc:
            logger.warning("Campos invalidos en nexora_config.json: %s", exc)
            backup_path = self._backup_corrupt_file("partial")
            sanitized_cfg = self._recover_partial(migrated_data)
            self.save(sanitized_cfg)
            self._recovery_warning = (
                "Algunos valores de configuracion eran invalidos y fueron restablecidos "
                f"conservando tus demas preferencias (respaldo: '{backup_path.name}')."
            )
            return sanitized_cfg

    def save(self, config: NexoraConfig) -> None:
        """Escritura atomica: tmp -> flush -> fsync -> os.replace."""
        self._config_path.parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(config.model_dump(mode="json"), indent=2, ensure_ascii=False) + "\n"
        tmp_path = self._config_path.with_suffix(self._config_path.suffix + ".tmp")
        try:
            with tmp_path.open("w", encoding="utf-8", newline="\n") as handle:
                handle.write(payload)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(tmp_path, self._config_path)
        except OSError as exc:
            if tmp_path.exists():
                tmp_path.unlink(missing_ok=True)
            raise ConfigurationError(f"No se pudo guardar nexora_config.json: {exc}") from exc

    def reset_to_defaults(self) -> NexoraConfig:
        """Restaura configuracion completa a valores predeterminados respaldando la actual."""
        if self._config_path.exists():
            self._backup_corrupt_file("reset")
        cfg = NexoraConfig()
        self.save(cfg)
        return cfg

    def _apply_migrations(self, data: dict[str, Any]) -> tuple[dict[str, Any], bool]:
        version = data.get("schema_version", 1)
        if not isinstance(version, int) or version < 1:
            return data, False
        if version >= CURRENT_SCHEMA_VERSION:
            return data, False

        backup = self._config_path.with_name(f"nexora_config.v{version}.bak.json")
        shutil.copy2(self._config_path, backup)
        current = dict(data)
        while version < CURRENT_SCHEMA_VERSION:
            migrator = _MIGRATORS.get(version)
            if migrator is None:
                break
            current = migrator(current)
            version += 1
            current["schema_version"] = version
        return current, True

    def _recover_partial(self, raw_data: dict[str, Any]) -> NexoraConfig:
        """Conserva claves validas por seccion y reemplaza solo las corruptas con defaults."""
        defaults = NexoraConfig().model_dump(mode="python")
        merged: dict[str, Any] = {"schema_version": CURRENT_SCHEMA_VERSION}

        for section_name, section_default in defaults.items():
            if section_name == "schema_version":
                continue
            raw_section = raw_data.get(section_name)
            if not isinstance(raw_section, dict) or not isinstance(section_default, dict):
                merged[section_name] = section_default
                continue

            section_model = NexoraConfig.model_fields[section_name].annotation
            try:
                if section_model is not None and hasattr(section_model, "model_validate"):
                    validated = section_model.model_validate(raw_section)
                    merged[section_name] = validated.model_dump(mode="python")
                    continue
            except ValidationError:
                pass

            # Field-by-field recovery within the damaged section
            repaired_section = dict(section_default)
            for field_key, default_val in section_default.items():
                if field_key not in raw_section:
                    continue
                candidate_section = dict(section_default)
                candidate_section[field_key] = raw_section[field_key]
                try:
                    if section_model is not None and hasattr(section_model, "model_validate"):
                        section_model.model_validate(candidate_section)
                        repaired_section[field_key] = raw_section[field_key]
                except ValidationError:
                    repaired_section[field_key] = default_val
            merged[section_name] = repaired_section

        return NexoraConfig.model_validate(merged)

    def _backup_corrupt_file(self, tag: str) -> Path:
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        backup_path = self._config_path.with_name(f"nexora_config.{tag}.{stamp}.bak")
        if self._config_path.exists():
            shutil.copy2(self._config_path, backup_path)
        return backup_path
