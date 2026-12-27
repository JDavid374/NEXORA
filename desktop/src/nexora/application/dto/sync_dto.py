"""Comandos y DTOs de la capa Application para Sync (Fase 6 — v1.2, sin OAuth)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from nexora.domain.entities.sync import (
    RegistroSincronizacion,
    SuscripcionCalendario,
    SyncOverviewSummary,
)
from nexora.domain.enums.domain_enums import NotificationChannel, SyncProvider


@dataclass(frozen=True, slots=True)
class AddIcsSubscriptionCommand:
    nombre: str
    url: str
    proveedor: SyncProvider | None = None
    color_hex: str = "#0E7490"


@dataclass(frozen=True, slots=True)
class UpdateIcsSubscriptionCommand:
    subscription_id: int
    nombre: str | None = None
    color_hex: str | None = None
    habilitada: bool | None = None
    new_url: str | None = None


@dataclass(frozen=True, slots=True)
class DeleteIcsSubscriptionCommand:
    subscription_id: int
    remove_local_events: bool = True


@dataclass(frozen=True, slots=True)
class DeleteIcsSubscriptionResult:
    subscription_id: int
    deleted: bool
    removed_local_events: int = 0


@dataclass(frozen=True, slots=True)
class SyncSubscriptionResult:
    subscription: SuscripcionCalendario
    run: RegistroSincronizacion
    not_modified: bool = False
    events_changed: bool = False
    errors: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class SyncAllSubscriptionsResult:
    results: tuple[SyncSubscriptionResult, ...]
    summary: SyncOverviewSummary
    total_created: int = 0
    total_updated: int = 0
    total_deleted: int = 0
    total_not_modified: int = 0
    total_errors: int = 0


@dataclass(frozen=True, slots=True)
class UpsertNotificationPrefCommand:
    entidad_tipo: str
    entidad_id: int
    habilitada: bool = True
    anticipacion_min: int = 5
    canal: NotificationChannel = NotificationChannel.AMBOS


@dataclass(frozen=True, slots=True)
class ExportIcsCommand:
    destination: Path
    timezone_name: str = "America/Bogota"
    include_classes: bool = True
    include_work_sessions: bool = True
    include_personal: bool = True
    include_deadlines: bool = True
    default_reminder_minutes: int = 5
    lookback_days: int = 7
    lookahead_days: int = 150
    calendar_name: str = "Mi Calendario - NEXORA"
    reference_now_utc: datetime | None = None


@dataclass(frozen=True, slots=True)
class ExportIcsResult:
    file_path: Path
    exported_count: int
    classes_count: int = 0
    work_sessions_count: int = 0
    personal_count: int = 0
    deadlines_count: int = 0
