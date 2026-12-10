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


class ConfigurationError(NexoraError):
    """Error al cargar, migrar o persistir la configuracion de usuario."""

    def __init__(self, message: str, *, code: str = "CONFIG_ERROR") -> None:
        super().__init__(message, code=code)


class PersistenceError(NexoraError):
    """Error de base de datos, migraciones o respaldos SQLite."""

    def __init__(self, message: str, *, code: str = "PERSISTENCE_ERROR") -> None:
        super().__init__(message, code=code)


class SecurityError(NexoraError):
    """Error relacionado con credenciales o almacenamiento seguro."""

    def __init__(self, message: str, *, code: str = "SECURITY_ERROR") -> None:
        super().__init__(message, code=code)
