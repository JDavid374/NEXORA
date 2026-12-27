"""Almacenamiento seguro de credenciales mediante keyring del sistema operativo."""

from __future__ import annotations

import keyring
from keyring.errors import KeyringError, PasswordDeleteError

from nexora.domain.exceptions.errors import SecurityError
from nexora.infrastructure.logging.logger_config import redact_secrets

SERVICE_NAME = "NEXORA"


class KeyringCredentialStore:
    """Adaptador de `CredentialStorePort` sobre Windows Credential Manager / Keyring."""

    def __init__(self, service_name: str = SERVICE_NAME) -> None:
        self._service_name = service_name

    def set_secret(self, key: str, value: str) -> None:
        try:
            keyring.set_password(self._service_name, key, value)
        except KeyringError as exc:
            safe_msg = redact_secrets(str(exc)).replace(value, "[REDACTED]") if value else redact_secrets(str(exc))
            raise SecurityError(
                f"No se pudo guardar credencial '{key}' en keyring: {safe_msg}"
            ) from exc

    def get_secret(self, key: str) -> str | None:
        try:
            return keyring.get_password(self._service_name, key)
        except KeyringError as exc:
            raise SecurityError(
                f"No se pudo leer credencial '{key}' desde keyring: {redact_secrets(str(exc))}"
            ) from exc

    def delete_secret(self, key: str) -> None:
        try:
            keyring.delete_password(self._service_name, key)
        except PasswordDeleteError:
            return
        except KeyringError as exc:
            raise SecurityError(
                f"No se pudo eliminar credencial '{key}' desde keyring: {redact_secrets(str(exc))}"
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


class HybridEphemeralCredentialStore(InMemoryCredentialStore):
    """Almacen segmentado para `--dev-ephemeral` (Seccion 4.12.4):

    - Las API Keys de IA (`ai.cloud.*`) se leen y escriben en el `keyring` real del SO (DPAPI)
      para conservar la IA configurada sin filtrar secretos en archivos temporales.
    - Las demas credenciales (p. ej. Sync de prueba) permanecen 100% en memoria efimera.
    """

    def __init__(
        self,
        persistent_store: KeyringCredentialStore | InMemoryCredentialStore | None = None,
        ephemeral_store: InMemoryCredentialStore | None = None,
        *,
        persistent_prefixes: tuple[str, ...] = ("ai.cloud.",),
    ) -> None:
        super().__init__()
        self._persistent = persistent_store or KeyringCredentialStore()
        self._ephemeral = ephemeral_store or InMemoryCredentialStore()
        self._persistent_prefixes = persistent_prefixes

    def _is_persistent_key(self, key: str) -> bool:
        return any(key.startswith(prefix) for prefix in self._persistent_prefixes)

    def set_secret(self, key: str, value: str) -> None:
        if self._is_persistent_key(key):
            self._persistent.set_secret(key, value)
        else:
            self._ephemeral.set_secret(key, value)

    def get_secret(self, key: str) -> str | None:
        if self._is_persistent_key(key):
            return self._persistent.get_secret(key)
        return self._ephemeral.get_secret(key)

    def delete_secret(self, key: str) -> None:
        if self._is_persistent_key(key):
            self._persistent.delete_secret(key)
        else:
            self._ephemeral.delete_secret(key)


def mask_secret_preview(secret: str | None) -> str:
    """Genera mascara write-only segura ('Configurada (••••1234)') sin exponer la clave real."""
    if not secret or not secret.strip():
        return "Sin configurar"
    clean = secret.strip()
    suffix = clean[-4:] if len(clean) >= 8 else "••••"
    return f"Configurada (••••{suffix})"
