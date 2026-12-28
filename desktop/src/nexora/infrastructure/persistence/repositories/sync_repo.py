"""Repositorio SQLAlchemy para el modulo Sync (Fase 6 — v1.2, suscripciones ICS HTTPS sin OAuth)."""

from __future__ import annotations

import json
from collections.abc import Sequence
from datetime import UTC, datetime

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from nexora.domain.entities.sync import (
    ConfiguracionNotificacion,
    RegistroSincronizacion,
    SuscripcionCalendario,
    SyncOverviewSummary,
)
from nexora.domain.enums.domain_enums import (
    CalendarEventType,
    NotificationChannel,
    SyncConnectionStatus,
    SyncProvider,
    SyncRunStatus,
)
from nexora.domain.exceptions.errors import DomainValidationError, PersistenceError
from nexora.infrastructure.persistence.database.orm_models import (
    ConexionExternaORM,
    ConfiguracionNotificacionORM,
    EventoCalendarioORM,
    RegistroSincronizacionORM,
    UsuarioORM,
)


def _to_utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def _orm_to_subscription(row: ConexionExternaORM) -> SuscripcionCalendario:
    return SuscripcionCalendario(
        id=int(row.id),
        usuario_id=int(row.usuario_id),
        proveedor=SyncProvider(row.proveedor),
        nombre=str(row.cuenta_etiqueta or "Calendario externo"),
        keyring_ref_id=str(row.keyring_ref_id),
        url_masked=str(row.url_masked or ""),
        color_hex=str(row.color_hex or "#0E7490"),
        habilitada=bool(row.habilitada),
        estado=SyncConnectionStatus(row.estado),
        etag_http=row.etag_http,
        last_modified_http=row.last_modified_http,
        last_error=str(row.last_error or ""),
        last_sync_at=_to_utc(row.last_sync_at),
        created_at=_to_utc(row.created_at),
        updated_at=_to_utc(row.updated_at),
    )


def _orm_to_run(row: RegistroSincronizacionORM) -> RegistroSincronizacion:
    started = _to_utc(row.iniciado_at) or datetime.now(UTC)
    return RegistroSincronizacion(
        id=int(row.id),
        conexion_id=int(row.conexion_id),
        tipo_disparo=str(row.tipo_disparo or "manual"),
        iniciado_at=started,
        finalizado_at=_to_utc(row.finalizado_at),
        estado=SyncRunStatus(row.estado),
        creados=int(row.creados),
        actualizados=int(row.actualizados),
        eliminados=int(row.eliminados),
        rechazados=int(row.rechazados),
        omitidos=int(row.omitidos),
        detalle_errores_json=str(row.detalle_errores_json or "[]"),
        idempotency_key=row.idempotency_key,
        assisgo_operation_id=(
            int(row.assisgo_operation_id) if row.assisgo_operation_id is not None else None
        ),
        response_status_code=(
            int(row.response_status_code) if row.response_status_code is not None else None
        ),
        response_not_modified=(
            bool(row.response_not_modified) if row.response_not_modified is not None else None
        ),
        response_etag=row.response_etag,
        response_last_modified=row.response_last_modified,
        response_payload_bytes=bytes(row.response_payload_bytes)
        if row.response_payload_bytes is not None
        else None,
        response_persisted_at=_to_utc(row.response_persisted_at),
    )


def _orm_to_notif(row: ConfiguracionNotificacionORM) -> ConfiguracionNotificacion:
    return ConfiguracionNotificacion(
        id=int(row.id),
        entidad_tipo=str(row.entidad_tipo),
        entidad_id=int(row.entidad_id),
        habilitada=bool(row.habilitada),
        anticipacion_min=int(row.anticipacion_min),
        canal=NotificationChannel(row.canal),
    )


class SyncRepository:
    """Gestiona persistencia transaccional de suscripciones ICS HTTPS, historial y recordatorios."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def get_default_user_id(self) -> int:
        uid = self._session.scalar(select(UsuarioORM.id).order_by(UsuarioORM.id.asc()).limit(1))
        if uid is None:
            user = UsuarioORM(nombre="Estudiante NEXORA", zona_horaria="America/Bogota")
            self._session.add(user)
            self._session.flush()
            return int(user.id)
        return int(uid)

    # --- SuscripcionCalendario (conexiones_externas) ---

    def list_subscriptions(
        self,
        *,
        proveedor: SyncProvider | None = None,
        usuario_id: int | None = None,
    ) -> list[SuscripcionCalendario]:
        uid = usuario_id if usuario_id is not None else self.get_default_user_id()
        stmt = select(ConexionExternaORM).where(ConexionExternaORM.usuario_id == uid)
        if proveedor is not None:
            stmt = stmt.where(ConexionExternaORM.proveedor == proveedor.value)
        rows = self._session.scalars(
            stmt.order_by(ConexionExternaORM.created_at.asc(), ConexionExternaORM.id.asc())
        ).all()
        return [_orm_to_subscription(r) for r in rows]

    def get_subscription(self, subscription_id: int) -> SuscripcionCalendario | None:
        row = self._session.get(ConexionExternaORM, int(subscription_id))
        return _orm_to_subscription(row) if row is not None else None

    def create_subscription(self, sub: SuscripcionCalendario) -> SuscripcionCalendario:
        uid = sub.usuario_id if sub.usuario_id > 0 else self.get_default_user_id()
        now = datetime.now(UTC)
        row = ConexionExternaORM(
            usuario_id=uid,
            proveedor=sub.proveedor.value,
            cuenta_etiqueta=sub.nombre.strip()[:160] or "Calendario externo",
            keyring_ref_id=sub.keyring_ref_id.strip()[:120],
            url_masked=sub.url_masked.strip()[:255],
            color_hex=sub.color_hex.strip()[:16] or "#0E7490",
            habilitada=bool(sub.habilitada),
            estado=sub.estado.value,
            etag_http=sub.etag_http[:255] if sub.etag_http else None,
            last_modified_http=sub.last_modified_http[:128] if sub.last_modified_http else None,
            last_error=sub.last_error or "",
            last_sync_at=_to_utc(sub.last_sync_at),
            created_at=now,
            updated_at=now,
        )
        self._session.add(row)
        self._session.flush()
        return _orm_to_subscription(row)

    def update_subscription(self, sub: SuscripcionCalendario) -> SuscripcionCalendario:
        if sub.id is None:
            raise DomainValidationError("Se requiere el ID de la suscripción para actualizarla.")
        row = self._session.get(ConexionExternaORM, int(sub.id))
        if row is None:
            raise PersistenceError(f"Suscripción #{sub.id} no encontrada.")
        row.proveedor = sub.proveedor.value
        row.cuenta_etiqueta = sub.nombre.strip()[:160] or row.cuenta_etiqueta
        row.url_masked = sub.url_masked.strip()[:255] or row.url_masked
        row.color_hex = sub.color_hex.strip()[:16] or row.color_hex
        row.habilitada = bool(sub.habilitada)
        row.estado = sub.estado.value
        row.etag_http = sub.etag_http[:255] if sub.etag_http else None
        row.last_modified_http = sub.last_modified_http[:128] if sub.last_modified_http else None
        row.last_error = sub.last_error or ""
        row.last_sync_at = _to_utc(sub.last_sync_at)
        row.updated_at = datetime.now(UTC)
        self._session.flush()
        return _orm_to_subscription(row)

    def delete_subscription(self, subscription_id: int) -> bool:
        row = self._session.get(ConexionExternaORM, int(subscription_id))
        if row is None:
            return False
        self._session.delete(row)
        self._session.flush()
        return True

    def set_subscription_status(
        self,
        subscription_id: int,
        estado: SyncConnectionStatus,
        *,
        last_error: str | None = None,
    ) -> SuscripcionCalendario:
        row = self._session.get(ConexionExternaORM, int(subscription_id))
        if row is None:
            raise PersistenceError(f"Suscripción #{subscription_id} no encontrada.")
        row.estado = estado.value
        if last_error is not None:
            row.last_error = last_error
        row.updated_at = datetime.now(UTC)
        self._session.flush()
        return _orm_to_subscription(row)

    def summarize_overview(self, *, usuario_id: int | None = None) -> SyncOverviewSummary:
        uid = usuario_id if usuario_id is not None else self.get_default_user_id()
        subs = self.list_subscriptions(usuario_id=uid)
        active = sum(1 for s in subs if s.habilitada and s.estado == SyncConnectionStatus.ACTIVA)
        paused = sum(1 for s in subs if not s.habilitada or s.estado == SyncConnectionStatus.PAUSADA)
        err = sum(1 for s in subs if s.habilitada and s.estado == SyncConnectionStatus.ERROR)
        ext_count = int(
            self._session.scalar(
                select(func.count(EventoCalendarioORM.id)).where(
                    EventoCalendarioORM.usuario_id == uid,
                    EventoCalendarioORM.tipo_evento == CalendarEventType.EXTERNO_SYNC.value,
                    EventoCalendarioORM.eliminado_localmente.is_(False),
                )
            )
            or 0
        )
        return SyncOverviewSummary(
            total_subscriptions=len(subs),
            active_subscriptions=active,
            paused_subscriptions=paused,
            error_subscriptions=err,
            total_external_events=ext_count,
        )

    # --- RegistroSincronizacion ---

    def create_sync_run(self, run: RegistroSincronizacion) -> RegistroSincronizacion:
        row = RegistroSincronizacionORM(
            conexion_id=int(run.conexion_id),
            tipo_disparo=run.tipo_disparo.strip()[:24] or "manual",
            iniciado_at=_to_utc(run.iniciado_at) or datetime.now(UTC),
            finalizado_at=_to_utc(run.finalizado_at),
            estado=run.estado.value,
            creados=max(0, int(run.creados)),
            actualizados=max(0, int(run.actualizados)),
            eliminados=max(0, int(run.eliminados)),
            rechazados=max(0, int(run.rechazados)),
            omitidos=max(0, int(run.omitidos)),
            detalle_errores_json=run.detalle_errores_json or "[]",
            idempotency_key=(
                run.idempotency_key.strip()[:64] if run.idempotency_key and run.idempotency_key.strip() else None
            ),
            assisgo_operation_id=(
                int(run.assisgo_operation_id) if run.assisgo_operation_id is not None else None
            ),
            response_status_code=run.response_status_code,
            response_not_modified=run.response_not_modified,
            response_etag=run.response_etag[:255] if run.response_etag else None,
            response_last_modified=(
                run.response_last_modified[:128] if run.response_last_modified else None
            ),
            response_payload_bytes=run.response_payload_bytes,
            response_persisted_at=_to_utc(run.response_persisted_at),
        )
        self._session.add(row)
        self._session.flush()
        return _orm_to_run(row)

    def get_sync_run(self, run_id: int) -> RegistroSincronizacion | None:
        row = self._session.get(RegistroSincronizacionORM, int(run_id))
        return _orm_to_run(row) if row is not None else None

    def persist_sync_run_response(
        self,
        run_id: int,
        *,
        status_code: int,
        not_modified: bool,
        etag: str | None,
        last_modified: str | None,
        payload_bytes: bytes | None,
        persisted_at_utc: datetime,
    ) -> RegistroSincronizacion:
        row = self._session.get(RegistroSincronizacionORM, int(run_id))
        if row is None:
            raise PersistenceError(f"RegistroSincronizacion #{run_id} no encontrado.")
        row.response_status_code = int(status_code)
        row.response_not_modified = bool(not_modified)
        row.response_etag = etag[:255] if etag else None
        row.response_last_modified = last_modified[:128] if last_modified else None
        row.response_payload_bytes = payload_bytes
        row.response_persisted_at = _to_utc(persisted_at_utc) or datetime.now(UTC)
        self._session.flush()
        return _orm_to_run(row)

    def clear_sync_run_response_payload(self, run_id: int) -> None:
        row = self._session.get(RegistroSincronizacionORM, int(run_id))
        if row is not None:
            row.response_payload_bytes = None
            self._session.flush()

    def list_abandoned_runs_with_persisted_response(
        self,
        *,
        exclude_run_ids: Sequence[int] = (),
        older_than_utc: datetime | None = None,
    ) -> list[RegistroSincronizacion]:
        stmt = select(RegistroSincronizacionORM).where(
            RegistroSincronizacionORM.estado == SyncRunStatus.RUNNING.value,
            RegistroSincronizacionORM.response_persisted_at.is_not(None),
            RegistroSincronizacionORM.response_status_code.is_not(None),
        )
        excluded = [int(rid) for rid in exclude_run_ids if rid is not None]
        if excluded:
            stmt = stmt.where(RegistroSincronizacionORM.id.not_in(excluded))
        if older_than_utc is not None:
            stmt = stmt.where(RegistroSincronizacionORM.iniciado_at <= _to_utc(older_than_utc))
        rows = self._session.scalars(stmt.order_by(RegistroSincronizacionORM.id.asc())).all()
        return [_orm_to_run(r) for r in rows]

    def update_sync_run(self, run: RegistroSincronizacion) -> RegistroSincronizacion:
        if run.id is None:
            raise DomainValidationError("Se requiere el ID de RegistroSincronizacion para actualizar.")
        row = self._session.get(RegistroSincronizacionORM, int(run.id))
        if row is None:
            raise PersistenceError(f"RegistroSincronizacion #{run.id} no encontrado.")
        row.finalizado_at = _to_utc(run.finalizado_at)
        row.estado = run.estado.value
        row.creados = max(0, int(run.creados))
        row.actualizados = max(0, int(run.actualizados))
        row.eliminados = max(0, int(run.eliminados))
        row.rechazados = max(0, int(run.rechazados))
        row.omitidos = max(0, int(run.omitidos))
        row.detalle_errores_json = run.detalle_errores_json or "[]"
        if run.idempotency_key is not None:
            row.idempotency_key = run.idempotency_key.strip()[:64] or None
        if run.assisgo_operation_id is not None:
            row.assisgo_operation_id = int(run.assisgo_operation_id)
        self._session.flush()
        return _orm_to_run(row)

    def get_sync_run_by_idempotency_key(
        self,
        idempotency_key: str,
    ) -> RegistroSincronizacion | None:
        key = idempotency_key.strip()
        if not key:
            return None
        stmt = (
            select(RegistroSincronizacionORM)
            .where(RegistroSincronizacionORM.idempotency_key == key)
            .limit(1)
        )
        row = self._session.scalar(stmt)
        return _orm_to_run(row) if row is not None else None

    def list_sync_runs_by_operation(
        self,
        operation_id: int,
    ) -> list[RegistroSincronizacion]:
        stmt = (
            select(RegistroSincronizacionORM)
            .where(RegistroSincronizacionORM.assisgo_operation_id == int(operation_id))
            .order_by(RegistroSincronizacionORM.id.asc())
        )
        return [_orm_to_run(r) for r in self._session.scalars(stmt).all()]

    def list_sync_runs(
        self,
        *,
        conexion_id: int | None = None,
        limit: int = 40,
    ) -> list[RegistroSincronizacion]:
        stmt = select(RegistroSincronizacionORM)
        if conexion_id is not None:
            stmt = stmt.where(RegistroSincronizacionORM.conexion_id == int(conexion_id))
        rows = self._session.scalars(
            stmt.order_by(
                RegistroSincronizacionORM.iniciado_at.desc(),
                RegistroSincronizacionORM.id.desc(),
            ).limit(max(1, min(200, int(limit))))
        ).all()
        return [_orm_to_run(r) for r in rows]

    def recover_abandoned_sync_runs(
        self,
        *,
        reason_message: str,
        exclude_run_ids: Sequence[int] = (),
        older_than_utc: datetime | None = None,
        finished_at_utc: datetime | None = None,
    ) -> list[RegistroSincronizacion]:
        """Marca como `failed` corridas huerfanas en `running` SIN respuesta ICS persistida (estado incierto)."""
        stmt = select(RegistroSincronizacionORM).where(
            RegistroSincronizacionORM.estado == SyncRunStatus.RUNNING.value,
            RegistroSincronizacionORM.response_persisted_at.is_(None),
        )
        excluded = [int(rid) for rid in exclude_run_ids if rid is not None]
        if excluded:
            stmt = stmt.where(RegistroSincronizacionORM.id.not_in(excluded))
        if older_than_utc is not None:
            stmt = stmt.where(RegistroSincronizacionORM.iniciado_at <= _to_utc(older_than_utc))

        rows = self._session.scalars(stmt.order_by(RegistroSincronizacionORM.id.asc())).all()
        if not rows:
            return []

        now_utc = _to_utc(finished_at_utc) or datetime.now(UTC)
        clean_msg = reason_message.strip() or (
            "Sincronización interrumpida por cierre inesperado antes de finalizar."
        )
        recovered: list[RegistroSincronizacion] = []
        for row in rows:
            try:
                existing_errors = json.loads(row.detalle_errores_json or "[]")
                if not isinstance(existing_errors, list):
                    existing_errors = []
            except json.JSONDecodeError:
                existing_errors = []
            if clean_msg not in existing_errors:
                existing_errors.append(clean_msg)
            row.estado = SyncRunStatus.FAILED.value
            row.finalizado_at = now_utc
            row.detalle_errores_json = json.dumps(existing_errors, ensure_ascii=False)
            recovered.append(_orm_to_run(row))
        self._session.flush()
        return recovered

    # --- ConfiguracionNotificacion ---

    def list_notification_prefs(self) -> list[ConfiguracionNotificacion]:
        rows = self._session.scalars(
            select(ConfiguracionNotificacionORM).order_by(
                ConfiguracionNotificacionORM.entidad_tipo.asc(),
                ConfiguracionNotificacionORM.entidad_id.asc(),
            )
        ).all()
        return [_orm_to_notif(r) for r in rows]

    def get_notification_pref(
        self,
        entidad_tipo: str,
        entidad_id: int,
    ) -> ConfiguracionNotificacion | None:
        row = self._session.scalar(
            select(ConfiguracionNotificacionORM).where(
                ConfiguracionNotificacionORM.entidad_tipo == entidad_tipo.strip().lower(),
                ConfiguracionNotificacionORM.entidad_id == int(entidad_id),
            )
        )
        return _orm_to_notif(row) if row is not None else None

    def upsert_notification_pref(
        self,
        pref: ConfiguracionNotificacion,
    ) -> ConfiguracionNotificacion:
        et = pref.entidad_tipo.strip().lower()[:32]
        if not et:
            raise DomainValidationError("entidad_tipo es obligatorio.")
        mins = int(pref.anticipacion_min)
        if not (0 <= mins <= 1440):
            raise DomainValidationError("anticipacion_min debe estar entre 0 y 1440 minutos.")
        row = self._session.scalar(
            select(ConfiguracionNotificacionORM).where(
                ConfiguracionNotificacionORM.entidad_tipo == et,
                ConfiguracionNotificacionORM.entidad_id == int(pref.entidad_id),
            )
        )
        if row is None:
            row = ConfiguracionNotificacionORM(
                entidad_tipo=et,
                entidad_id=int(pref.entidad_id),
                habilitada=bool(pref.habilitada),
                anticipacion_min=mins,
                canal=pref.canal.value,
            )
            self._session.add(row)
        else:
            row.habilitada = bool(pref.habilitada)
            row.anticipacion_min = mins
            row.canal = pref.canal.value
        self._session.flush()
        return _orm_to_notif(row)

    def delete_notification_pref(self, pref_id: int) -> bool:
        res = self._session.execute(
            delete(ConfiguracionNotificacionORM).where(
                ConfiguracionNotificacionORM.id == int(pref_id)
            )
        )
        self._session.flush()
        return bool(getattr(res, "rowcount", 0))
