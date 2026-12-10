"""Puerto de almacenamiento seguro de credenciales (API keys y tokens OAuth)."""

from __future__ import annotations

from typing import Protocol


class CredentialStorePort(Protocol):
    """Contrato para almacenamiento cifrado en el llavero del sistema operativo."""

    def set_secret(self, key: str, value: str) -> None: ...

    def get_secret(self, key: str) -> str | None: ...

    def delete_secret(self, key: str) -> None: ...
