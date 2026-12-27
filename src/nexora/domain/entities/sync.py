"""Entidades y objetos de valor puros del dominio para Sync (Fase 6 — v1.2, sin OAuth)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from nexora.domain.enums.domain_enums import (
    NotificationChannel,
    SyncConnectionStatus,
    SyncProvider,
    SyncRunStatus,
)


@dataclass(frozen=True, slots=True)
class SuscripcionCalendario:
    """Suscripcion remota a un calendario iCalendar (.ics sobre HTTPS).

    Zero-Leak: la URL secreta completa se guarda exclusivamente en `keyring` bajo `keyring_ref_id`.
    """

    id: int | None
    usuario_id: int
    proveedor: SyncProvider
    nombre: str
    keyring_ref_id: str
    url_masked: str
    color_hex: str = "#0E7490"
    habilitada: bool = True
    estado: SyncConnectionStatus = SyncConnectionStatus.ACTIVA
    etag_http: str | None = None
    last_modified_http: str | None = None
    last_error: str = ""
    last_sync_at: datetime | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None


@dataclass(frozen=True, slots=True)
class IcsFetchResult:
    """Resultado normalizado de descargar un feed iCalendar HTTPS."""

    status_code: int
    not_modified: bool = False
    raw_bytes: bytes = b""
    etag: str | None = None
    last_modified: str | None = None
    content_length: int = 0


@dataclass(frozen=True, slots=True)
class RegistroSincronizacion:
    """Auditoria de una ejecucion de sincronizacion de suscripcion `.ics`."""

    id: int | None
    conexion_id: int
    iniciado_at: datetime
    tipo_disparo: str = "manual"
    finalizado_at: datetime | None = None
    estado: SyncRunStatus = SyncRunStatus.RUNNING
    creados: int = 0
    actualizados: int = 0
    eliminados: int = 0
    rechazados: int = 0
    omitidos: int = 0
    detalle_errores_json: str = "[]"
    idempotency_key: str | None = None
    assisgo_operation_id: int | None = None
    response_status_code: int | None = None
    response_not_modified: bool | None = None
    response_etag: str | None = None
    response_last_modified: str | None = None
    response_payload_bytes: bytes | None = None
    response_persisted_at: datetime | None = None

    @property
    def has_persisted_response(self) -> bool:
        return self.response_status_code is not None and self.response_persisted_at is not None


@dataclass(frozen=True, slots=True)
class ConfiguracionNotificacion:
    """Override individual de recordatorio para una sesion, actividad, clase o evento."""

    id: int | None
    entidad_tipo: str  # "sesion_trabajo" | "actividad" | "clase" | "evento"
    entidad_id: int
    habilitada: bool = True
    anticipacion_min: int = 5
    canal: NotificationChannel = NotificationChannel.AMBOS


@dataclass(frozen=True, slots=True)
class SyncOverviewSummary:
    """Conteo consolidado del estado del modulo Sync."""

    total_subscriptions: int = 0
    active_subscriptions: int = 0
    paused_subscriptions: int = 0
    error_subscriptions: int = 0
    total_external_events: int = 0
