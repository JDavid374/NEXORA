"""Almacenamiento seguro de credenciales mediante keyring del sistema operativo."""

from __future__ import annotations

import keyring
from keyring.errors import KeyringError, PasswordDeleteError

from nexora.domain.exceptions.errors import SecurityError

SERVICE_NAME = "NEXORA"


class KeyringCredentialStore:
    """Adaptador de `CredentialStorePort` sobre Windows Credential Manager / Keyring."""

    def __init__(self, service_name: str = SERVICE_NAME) -> None:
        self._service_name = service_name

    def set_secret(self, key: str, value: str) -> None:
        try:
            keyring.set_password(self._service_name, key, value)
        except KeyringError as exc:
            raise SecurityError(f"No se pudo guardar credencial '{key}' en keyring: {exc}") from exc

    def get_secret(self, key: str) -> str | None:
        try:
            return keyring.get_password(self._service_name, key)
        except KeyringError as exc:
            raise SecurityError(f"No se pudo leer credencial '{key}' desde keyring: {exc}") from exc

    def delete_secret(self, key: str) -> None:
        try:
            keyring.delete_password(self._service_name, key)
        except PasswordDeleteError:
            return
        except KeyringError as exc:
            raise SecurityError(
                f"No se pudo eliminar credencial '{key}' desde keyring: {exc}"
            ) from exc


class InMemoryCredentialStore:
    """Almacen de credenciales efimero en memoria para ejecuciones de desarrollo aisladas."""

    def __init__(self) -> None:
        self._secrets: dict[str, str] = {}

    def set_secret(self, key: str, value: str) -> None:
        self._secrets[key] = value

    def get_secret(self, key: str) -> str | None:
        return self._secrets.get(key)

    def delete_secret(self, key: str) -> None:
        self._secrets.pop(key, None)
