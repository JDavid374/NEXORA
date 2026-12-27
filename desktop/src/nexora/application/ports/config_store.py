"""Puerto de almacenamiento de configuracion de usuario."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Protocol


class ConfigStorePort(Protocol):
    """Contrato para cargar, validar y guardar preferencias de NEXORA."""

    @property
    def config_path(self) -> Path: ...

    @property
    def recovery_warning(self) -> str | None: ...

    def load(self) -> Any: ...

    def save(self, config: Any) -> None: ...

    def reset_to_defaults(self) -> Any: ...
