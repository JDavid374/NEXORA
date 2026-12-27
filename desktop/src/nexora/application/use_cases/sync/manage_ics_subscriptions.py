"""Caso de uso: gestion segura de suscripciones iCalendar HTTPS y recordatorios (sin OAuth)."""

from __future__ import annotations

import contextlib
import secrets
from collections.abc import Callable, Sequence

from nexora.application.dto.sync_dto import (
    AddIcsSubscriptionCommand,
    DeleteIcsSubscriptionCommand,
    DeleteIcsSubscriptionResult,
    UpdateIcsSubscriptionCommand,
    UpsertNotificationPrefCommand,
)
from nexora.application.ports.credential_store import CredentialStorePort
from nexora.application.ports.unit_of_work import UnitOfWorkPort
from nexora.application.services.event_bus import DomainEvent, EventBus
from nexora.application.use_cases.calendar.manage_calendar_events import CALENDAR_UPDATED_EVENT
from nexora.domain.entities.sync import (
    ConfiguracionNotificacion,
    SuscripcionCalendario,
)
from nexora.domain.enums.domain_enums import (
    NotificationChannel,
    SyncConnectionStatus,
)
from nexora.domain.exceptions.errors import DomainValidationError, PersistenceError, SecurityError
from nexora.domain.services.sync_idempotency import (
    build_subscription_uid_prefix,
    detect_ics_provider_from_url,
    mask_ics_url,
    normalize_ics_subscription_url,
)

SYNC_CONNECTION_UPDATED_EVENT = "sync.connection_updated"
SYNC_COMPLETED_EVENT = "sync.completed"


class ManageIcsSubscriptionsUseCase:
    """Administra suscripciones remotas `.ics` (URL secreta solo en keyring) y recordatorios."""

    def __init__(
        self,
        *,
        uow_factory: Callable[[], UnitOfWorkPort],
        credential_store: CredentialStorePort,
        event_bus: EventBus,
    ) -> None:
        self._uow_factory = uow_factory
        self._credential_store = credential_store
        self._event_bus = event_bus

    def load_subscription_url(self, sub: SuscripcionCalendario) -> str | None:
        raw = self._credential_store.get_secret(sub.keyring_ref_id)
        return raw.strip() if raw and raw.strip() else None

    def cleanup_orphaned_credentials(self, candidate_keyring_refs: Sequence[str]) -> int:
        """Elimina del Keyring referencias `sync.ics.url.*` que ya no pertenecen a ninguna suscripcion."""
        with self._uow_factory() as uow:
            active_refs = {s.keyring_ref_id for s in uow.sync_repo.list_subscriptions()}
        removed = 0
        for ref in candidate_keyring_refs:
            clean = ref.strip()
            if not clean or clean in active_refs:
                continue
            with contextlib.suppress(SecurityError):
                self._credential_store.delete_secret(clean)
                removed += 1
        return removed

    def add_subscription(self, cmd: AddIcsSubscriptionCommand) -> SuscripcionCalendario:
        normalized_url = normalize_ics_subscription_url(cmd.url)
        provider = cmd.proveedor or detect_ics_provider_from_url(normalized_url)
        masked = mask_ics_url(normalized_url)
        label = cmd.nombre.strip() or self._default_label_for_provider(provider.value)
        color = cmd.color_hex.strip() or "#0E7490"
        keyring_ref = f"sync.ics.url.{secrets.token_hex(8)}"

        # Guardar URL secreta exclusivamente en keyring (Zero-Leak)
        self._credential_store.set_secret(keyring_ref, normalized_url)

        try:
            with self._uow_factory() as uow:
                uid = uow.sync_repo.get_default_user_id()
                created = uow.sync_repo.create_subscription(
                    SuscripcionCalendario(
                        id=None,
                        usuario_id=uid,
                        proveedor=provider,
                        nombre=label,
                        keyring_ref_id=keyring_ref,
                        url_masked=masked,
                        color_hex=color,
                        habilitada=True,
                        estado=SyncConnectionStatus.ACTIVA,
                    )
                )
                uow.commit()
        except Exception:
            with contextlib.suppress(SecurityError):
                self._credential_store.delete_secret(keyring_ref)
            raise

        self._event_bus.publish(
            DomainEvent(
                name=SYNC_CONNECTION_UPDATED_EVENT,
                payload={"action": "added", "subscription_id": created.id},
            )
        )
        return created

    def update_subscription(self, cmd: UpdateIcsSubscriptionCommand) -> SuscripcionCalendario:
        with self._uow_factory() as uow:
            existing = uow.sync_repo.get_subscription(int(cmd.subscription_id))
            if existing is None or existing.id is None:
                raise PersistenceError(f"Suscripción #{cmd.subscription_id} no encontrada.")

            new_masked = existing.url_masked
            new_provider = existing.proveedor
            reset_cache = False
            if cmd.new_url is not None and cmd.new_url.strip():
                normalized = normalize_ics_subscription_url(cmd.new_url)
                self._credential_store.set_secret(existing.keyring_ref_id, normalized)
                new_masked = mask_ics_url(normalized)
                new_provider = detect_ics_provider_from_url(normalized)
                reset_cache = True

            enabled = existing.habilitada if cmd.habilitada is None else bool(cmd.habilitada)
            if not enabled:
                new_status = SyncConnectionStatus.PAUSADA
            elif existing.estado == SyncConnectionStatus.PAUSADA or reset_cache:
                new_status = SyncConnectionStatus.ACTIVA
            else:
                new_status = existing.estado

            updated = uow.sync_repo.update_subscription(
                SuscripcionCalendario(
                    id=existing.id,
                    usuario_id=existing.usuario_id,
                    proveedor=new_provider,
                    nombre=(
                        cmd.nombre.strip()
                        if cmd.nombre is not None and cmd.nombre.strip()
                        else existing.nombre
                    ),
                    keyring_ref_id=existing.keyring_ref_id,
                    url_masked=new_masked,
                    color_hex=(
                        cmd.color_hex.strip()
                        if cmd.color_hex is not None and cmd.color_hex.strip()
                        else existing.color_hex
                    ),
                    habilitada=enabled,
                    estado=new_status,
                    etag_http=None if reset_cache else existing.etag_http,
                    last_modified_http=None if reset_cache else existing.last_modified_http,
                    last_error="" if reset_cache else existing.last_error,
                    last_sync_at=existing.last_sync_at,
                )
            )
            uow.commit()

        self._event_bus.publish(
            DomainEvent(
                name=SYNC_CONNECTION_UPDATED_EVENT,
                payload={"action": "updated", "subscription_id": updated.id},
            )
        )
        return updated

    def delete_subscription(
        self,
        cmd: DeleteIcsSubscriptionCommand,
    ) -> DeleteIcsSubscriptionResult:
        with self._uow_factory() as uow:
            existing = uow.sync_repo.get_subscription(int(cmd.subscription_id))
            if existing is None or existing.id is None:
                return DeleteIcsSubscriptionResult(
                    subscription_id=int(cmd.subscription_id),
                    deleted=False,
                    removed_local_events=0,
                )
            removed = 0
            if cmd.remove_local_events:
                removed = uow.calendar_repo.delete_external_sync_events_by_prefix(
                    build_subscription_uid_prefix(existing.id)
                )
            deleted = uow.sync_repo.delete_subscription(existing.id)
            uow.commit()

        # Eliminar siempre la URL secreta del almacen seguro sin romper el borrado ya confirmado
        with contextlib.suppress(SecurityError):
            self._credential_store.delete_secret(existing.keyring_ref_id)

        self._event_bus.publish(
            DomainEvent(
                name=SYNC_CONNECTION_UPDATED_EVENT,
                payload={"action": "deleted", "subscription_id": int(cmd.subscription_id)},
            )
        )
        if removed > 0:
            self._event_bus.publish(
                DomainEvent(
                    name=CALENDAR_UPDATED_EVENT,
                    payload={"action": "sync_inbound_cleared", "removed": removed},
                )
            )
        return DeleteIcsSubscriptionResult(
            subscription_id=int(cmd.subscription_id),
            deleted=deleted,
            removed_local_events=removed,
        )

    def list_subscriptions(self) -> list[SuscripcionCalendario]:
        with self._uow_factory() as uow:
            return uow.sync_repo.list_subscriptions()

    def get_subscription(self, subscription_id: int) -> SuscripcionCalendario | None:
        with self._uow_factory() as uow:
            return uow.sync_repo.get_subscription(int(subscription_id))

    # --- Preferencias individuales de recordatorio (`ConfiguracionNotificacion`) ---

    def list_notification_prefs(self) -> list[ConfiguracionNotificacion]:
        with self._uow_factory() as uow:
            return uow.sync_repo.list_notification_prefs()

    def upsert_notification_pref(
        self,
        cmd: UpsertNotificationPrefCommand,
    ) -> ConfiguracionNotificacion:
        if not cmd.entidad_tipo.strip():
            raise DomainValidationError("entidad_tipo es obligatorio.")
        with self._uow_factory() as uow:
            saved = uow.sync_repo.upsert_notification_pref(
                ConfiguracionNotificacion(
                    id=None,
                    entidad_tipo=cmd.entidad_tipo,
                    entidad_id=int(cmd.entidad_id),
                    habilitada=bool(cmd.habilitada),
                    anticipacion_min=int(cmd.anticipacion_min),
                    canal=cmd.canal,
                )
            )
            uow.commit()
        return saved

    def delete_notification_pref(self, pref_id: int) -> bool:
        with self._uow_factory() as uow:
            deleted = uow.sync_repo.delete_notification_pref(int(pref_id))
            uow.commit()
        return deleted

    @staticmethod
    def _default_label_for_provider(provider_val: str) -> str:
        labels = {
            "google_ical": "Google Calendar",
            "outlook_ical": "Outlook Calendar",
            "apple_ical": "Apple iCloud",
            "ics_url": "Calendario iCal (.ics)",
        }
        return labels.get(provider_val, "Calendario externo")


def resolve_reminder_minutes(
    prefs_map: dict[tuple[str, int], ConfiguracionNotificacion],
    *,
    entidad_tipo: str,
    entidad_id: int,
    default_minutes: int = 5,
) -> int | None:
    """Resuelve minutos de recordatorio VALARM (default 5 min)."""
    pref = prefs_map.get((entidad_tipo.strip().lower(), int(entidad_id)))
    if pref is not None:
        if not pref.habilitada or pref.canal == NotificationChannel.DESKTOP:
            return None
        return max(0, int(pref.anticipacion_min))
    if default_minutes < 0:
        return None
    return int(default_minutes)
