"""Jerarquia de excepciones de dominio e infraestructura abstracta de NEXORA."""

from __future__ import annotations


class NexoraError(Exception):
    """Error base controlado de la aplicacion NEXORA."""

    def __init__(self, message: str, *, code: str = "NEXORA_ERROR") -> None:
        super().__init__(message)
        self.message = message
        self.code = code


class DomainValidationError(NexoraError):
    """Violacion de una regla o invariante de dominio."""

    def __init__(self, message: str, *, code: str = "DOMAIN_VALIDATION") -> None:
        super().__init__(message, code=code)


class StaleOperationError(DomainValidationError):
    """Conflicto optimista de concurrencia: el estado subyacente cambio antes de ejecutar."""

    def __init__(self, message: str, *, code: str = "STALE_OPERATION") -> None:
        super().__init__(message, code=code)


class ConfigurationError(NexoraError):
    """Error al cargar, migrar o persistir la configuracion de usuario."""

    def __init__(self, message: str, *, code: str = "CONFIG_ERROR") -> None:
        super().__init__(message, code=code)


class PersistenceError(NexoraError):
    """Error de base de datos, migraciones o respaldos SQLite."""

    def __init__(self, message: str, *, code: str = "PERSISTENCE_ERROR") -> None:
        super().__init__(message, code=code)


class DatabaseVersionIncompatibleError(PersistenceError):
    """La base de datos tiene una revision Alembic superior o desconocida para este ejecutable."""

    def __init__(
        self,
        message: str,
        *,
        db_revisions: tuple[str, ...] = (),
        supported_head: str = "",
        recorded_app_version: str = "",
        current_app_version: str = "",
    ) -> None:
        super().__init__(message, code="DATABASE_VERSION_INCOMPATIBLE")
        self.db_revisions = db_revisions
        self.supported_head = supported_head
        self.recorded_app_version = recorded_app_version
        self.current_app_version = current_app_version


class SecurityError(NexoraError):
    """Error relacionado con credenciales o almacenamiento seguro."""

    def __init__(self, message: str, *, code: str = "SECURITY_ERROR") -> None:
        super().__init__(message, code=code)


class SyncError(NexoraError):
    """Error controlado del modulo Sync o de comunicacion con Google Calendar."""

    def __init__(
        self,
        message: str,
        *,
        code: str = "SYNC_ERROR",
        status_code: int | None = None,
    ) -> None:
        super().__init__(message, code=code)
        self.status_code = status_code


class SyncAuthRequiredError(SyncError):
    """Token expirado, invalido o revocado (HTTP 401 / invalid_grant)."""

    def __init__(self, message: str, *, status_code: int | None = 401) -> None:
        super().__init__(message, code="SYNC_AUTH_REQUIRED", status_code=status_code)


class SyncConflictError(SyncError):
    """Conflicto remoto de identidad o concurrencia (HTTP 409 / 412)."""

    def __init__(self, message: str, *, status_code: int | None = 409) -> None:
        super().__init__(message, code="SYNC_CONFLICT", status_code=status_code)


class SyncNotFoundError(SyncError):
    """Recurso remoto eliminado o inexistente (HTTP 404 / 410)."""

    def __init__(self, message: str, *, status_code: int | None = 404) -> None:
        super().__init__(message, code="SYNC_NOT_FOUND", status_code=status_code)


class SyncNetworkUncertainError(SyncError):
    """Timeout o fallo de transporte tras emitir peticion (resultado ambiguo)."""

    def __init__(self, message: str) -> None:
        super().__init__(message, code="SYNC_NETWORK_UNCERTAIN", status_code=None)


class SyncRateLimitError(SyncError):
    """Limite de cuota o tasa alcanzado (HTTP 429) tras agotar reintentos."""

    def __init__(self, message: str, *, retry_after_seconds: float | None = None) -> None:
        super().__init__(message, code="SYNC_RATE_LIMIT", status_code=429)
        self.retry_after_seconds = retry_after_seconds
