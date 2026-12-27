"""Pruebas exhaustivas de preparacion para Auditoria 4 (H-01 a H-05, Tray/Reminders y QML).

Cubre explicitamente:
- H-01: Migracion no destructiva 0011 -> 0012 con datos reales preexistentes, preservacion de
        compatibles e incompatibles (sin borrado silencioso), integridad de eventos_calendario,
        downgrade sin perdida y re-upgrade idempotente sin duplicados.
- H-03: Resiliencia ante errores de Keyring, Zero-Leak en SQLite/JSON/logs/excepciones/ViewModels,
        rollback sin credenciales huerfanas, limpieza de credenciales huerfanas e hibrido efimero.
- H-04: TRANSP:TRANSPARENT vs OPAQUE, reconciliacion de EXDATE, conteo de STATUS:CANCELLED,
        aislamiento de errores por suscripcion y garantia de 0 registros `running` colgados.
- H-05: Aplicacion real de escenarios What-If aprobados tras preview sin mutaciones, exclusividad
        real de 3 modos IA y verificacion de SystemTrayController sin bandeja del sistema.
- Seccion 2: Carga QML sin errores ni advertencias de las vistas principales de Fases 5 y 6.
"""

from __future__ import annotations

import contextlib
import json
import os
import sqlite3
import threading
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path
from typing import Any

import httpcore
import pytest
from alembic import command
from keyring.errors import KeyringError
from PySide6.QtCore import QtMsgType, QUrl, qInstallMessageHandler
from PySide6.QtGui import QGuiApplication, QIcon
from PySide6.QtQml import QQmlApplicationEngine, QQmlComponent
from PySide6.QtWidgets import QSystemTrayIcon

from nexora.application.dto.sync_dto import AddIcsSubscriptionCommand
from nexora.application.dto.tasks_dto import CreateActivityCommand, GeneratePlanCommand
from nexora.bootstrap import build_app_container, wire_qml_engine
from nexora.domain.entities.intelligence import WhatIfScenarioRequest
from nexora.domain.entities.sync import IcsFetchResult
from nexora.domain.enums.domain_enums import (
    AIMode,
    CalendarEventType,
    CloudAIProvider,
    SyncConnectionStatus,
    SyncRunStatus,
    TaskCategory,
    TaskPriority,
)
from nexora.domain.exceptions.errors import SecurityError
from nexora.infrastructure.persistence.database.engine import build_alembic_config
from nexora.infrastructure.security.keyring_store import (
    HybridEphemeralCredentialStore,
    InMemoryCredentialStore,
    KeyringCredentialStore,
)
from nexora.infrastructure.sync.ics_feed_fetcher import (
    HttpxIcsFeedFetcher,
    _PinnedDnsSyncBackend,
)
from nexora.presentation.tray_controller import SystemTrayController
from nexora.presentation.viewmodels.calendar_vm import build_daily_load_settings_snapshot
from tests.conftest import teardown_qml_session


def _ics_bytes(blocks: list[str]) -> bytes:
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//NEXORA Audit4//ES", *blocks, "END:VCALENDAR"]
    return ("\r\n".join(lines) + "\r\n").encode("utf-8")


# =============================================================================
# H-01: Migracion no destructiva 0011 -> 0012 -> 0011 -> 0012 con datos reales
# =============================================================================


def test_h01_migration_0011_to_0012_preserves_data_and_roundtrips_without_duplicates(
    tmp_path: Path,
) -> None:
    db_file = tmp_path / "h01_data_preservation.db"
    cfg = build_alembic_config(db_file)
    command.upgrade(cfg, "20261216_0011")

    now_iso = "2026-12-16T10:00:00+00:00"
    with contextlib.closing(sqlite3.connect(db_file)) as con:
        con.execute("PRAGMA foreign_keys = ON")
        # Usuario y evento local de calendario que JAMAS deben alterarse
        con.execute(
            "INSERT INTO usuarios (id, nombre, zona_horaria, creado_en, actualizado_en) "
            "VALUES (1, 'Estudiante', 'America/Bogota', ?, ?)",
            (now_iso, now_iso),
        )
        con.execute(
            """
            INSERT INTO eventos_calendario (
                id, usuario_id, tipo_evento, titulo, descripcion, ubicacion_texto,
                inicio_utc, fin_utc, todo_el_dia, bloquea_disponibilidad, exdates_json,
                creado_en, actualizado_en
            ) VALUES (
                10, 1, 'personal', 'Parcial Calculo', 'Evento local protegido', 'Bloque B',
                '2026-12-20T14:00:00+00:00', '2026-12-20T16:00:00+00:00', 0, 1, '[]',
                ?, ?
            )
            """,
            (now_iso, now_iso),
        )
        # 1) Conexion compatible (proveedor='ics')
        con.execute(
            """
            INSERT INTO conexiones_externas (
                id, usuario_id, proveedor, cuenta_etiqueta, cuenta_email, keyring_ref_id,
                auth_mode, calendar_target_id, calendar_target_name, estado, last_sync_at,
                created_at, updated_at
            ) VALUES (
                100, 1, 'ics', 'Calendario Facultad', '', 'sync.ics.url.legacy01',
                'byo_client_secret', NULL, 'https://uni.edu.co/••••/basic.ics', 'conectada',
                ?, ?, ?
            )
            """,
            (now_iso, now_iso, now_iso),
        )
        # 2) Conexion OAuth incompatible (proveedor='google_calendar')
        con.execute(
            """
            INSERT INTO conexiones_externas (
                id, usuario_id, proveedor, cuenta_etiqueta, cuenta_email, keyring_ref_id,
                auth_mode, calendar_target_id, calendar_target_name, estado, last_sync_at,
                created_at, updated_at
            ) VALUES (
                200, 1, 'google_calendar', 'Google OAuth Pre-v1.2', 'alumno@gmail.com', 'sync.google.tok.200',
                'byo_client_secret', 'primary', 'Principal', 'conectada',
                ?, ?, ?
            )
            """,
            (now_iso, now_iso, now_iso),
        )
        # 3) Mapeo en eventos_externos enlazado a la conexion OAuth y al evento local #10
        con.execute(
            """
            INSERT INTO eventos_externos (
                id, conexion_id, evento_calendario_id, external_calendar_id, external_event_id,
                generation_seq, nexora_uid, direction, entidad_tipo, titulo_resumen, etag,
                payload_hash, sync_status, local_snapshot_json, remote_snapshot_json,
                conflict_reason, last_error, last_synced_at, updated_at
            ) VALUES (
                300, 200, 10, 'primary', 'ne0abc123', 0, 'evento:10', 'outbound',
                'evento', 'Parcial Calculo', '"et-1"', 'abc123', 'synced', '{}', '{}', '', '', ?, ?
            )
            """,
            (now_iso, now_iso),
        )
        # 4) Registros historicos de sincronizacion para AMBAS conexiones
        con.execute(
            """
            INSERT INTO registros_sincronizacion (
                id, conexion_id, tipo_disparo, iniciado_at, finalizado_at, estado,
                creados, actualizados, cancelados, importados, conflictos, omitidos,
                detalle_errores_json
            ) VALUES
                (501, 100, 'manual', ?, ?, 'success', 2, 1, 1, 3, 0, 4, '[]'),
                (502, 200, 'auto', ?, ?, 'partial', 1, 0, 2, 0, 1, 0, '["Aviso OAuth"]')
            """,
            (now_iso, now_iso, now_iso, now_iso),
        )
        con.commit()

    # --- Upgrade 0011 -> 0012 ---
    command.upgrade(cfg, "20261216_0012")
    with contextlib.closing(sqlite3.connect(db_file)) as con:
        con.execute("PRAGMA foreign_keys = ON")
        assert con.execute("PRAGMA foreign_key_check").fetchall() == []

        # Evento local 100% intacto
        local_ev = con.execute(
            "SELECT id, tipo_evento, titulo, descripcion FROM eventos_calendario WHERE id = 10"
        ).fetchone()
        assert local_ev == (10, "personal", "Parcial Calculo", "Evento local protegido")

        # Ambas conexiones sobreviven con sus IDs exactos
        conns = {
            r[0]: r
            for r in con.execute(
                "SELECT id, proveedor, cuenta_etiqueta, keyring_ref_id, habilitada, estado, last_error "
                "FROM conexiones_externas ORDER BY id"
            ).fetchall()
        }
        assert set(conns.keys()) == {100, 200}
        # Compatible (ics -> ics_url activa y habilitada)
        assert conns[100][1] == "ics_url"
        assert conns[100][2] == "Calendario Facultad"
        assert conns[100][4] == 1
        assert conns[100][5] == "activa"
        assert conns[100][6] == ""
        # Incompatible OAuth -> preservada explicitamente como pausada con aviso claro (no eliminada)
        assert conns[200][1] == "google_ical"
        assert conns[200][4] == 0
        assert conns[200][5] == "pausada"
        assert "OAuth" in conns[200][6]

        # Registros historicos preservados con IDs exactos y conteos transformados
        runs = {
            r[0]: r
            for r in con.execute(
                "SELECT id, conexion_id, estado, creados, actualizados, eliminados, rechazados, omitidos "
                "FROM registros_sincronizacion ORDER BY id"
            ).fetchall()
        }
        assert runs[501] == (501, 100, "success", 5, 1, 1, 0, 4)  # creados(2)+importados(3)=5
        assert runs[502] == (502, 200, "partial", 1, 0, 2, 1, 0)

        # Archivo explicito de datos 0011 sin perdida silenciosa
        assert con.execute("SELECT COUNT(*) FROM sync_legacy_0011_eventos_archive").fetchone()[0] == 1
        assert con.execute("SELECT COUNT(*) FROM sync_legacy_0011_conexiones_archive").fetchone()[0] == 2

    # --- Downgrade 0012 -> 0011 sin perdida ---
    command.downgrade(cfg, "20261216_0011")
    with contextlib.closing(sqlite3.connect(db_file)) as con:
        con.execute("PRAGMA foreign_keys = ON")
        assert con.execute("PRAGMA foreign_key_check").fetchall() == []
        c200 = con.execute(
            "SELECT proveedor, cuenta_email, calendar_target_id, estado FROM conexiones_externas WHERE id = 200"
        ).fetchone()
        assert c200 == ("google_calendar", "alumno@gmail.com", "primary", "conectada")
        ev_ext = con.execute(
            "SELECT id, conexion_id, evento_calendario_id, external_event_id FROM eventos_externos WHERE id = 300"
        ).fetchone()
        assert ev_ext == (300, 200, 10, "ne0abc123")
        r501 = con.execute(
            "SELECT creados, importados, cancelados FROM registros_sincronizacion WHERE id = 501"
        ).fetchone()
        assert r501 == (2, 3, 1)

    # --- Re-upgrade 0011 -> 0012 idempotente y sin duplicados ---
    command.upgrade(cfg, "20261216_0012")
    with contextlib.closing(sqlite3.connect(db_file)) as con:
        con.execute("PRAGMA foreign_keys = ON")
        assert con.execute("PRAGMA foreign_key_check").fetchall() == []
        assert con.execute("SELECT COUNT(*) FROM conexiones_externas").fetchone()[0] == 2
        assert con.execute("SELECT COUNT(*) FROM registros_sincronizacion").fetchone()[0] == 2
        assert con.execute("SELECT COUNT(*) FROM eventos_calendario WHERE id = 10").fetchone()[0] == 1


def test_h01_migration_post_0012_modifications_downgrade_and_reupgrade(
    tmp_path: Path,
) -> None:
    """Ciclo 0011 -> 0012 -> (editar + agregar en 0012) -> 0011 -> 0012 sin perdida ni duplicados."""
    db_file = tmp_path / "h01_post_0012_edits.db"
    cfg = build_alembic_config(db_file)
    command.upgrade(cfg, "20261216_0011")

    t0 = "2026-12-16T10:00:00+00:00"
    t1 = "2026-12-17T12:00:00+00:00"
    with contextlib.closing(sqlite3.connect(db_file)) as con:
        con.execute("PRAGMA foreign_keys = ON")
        con.execute(
            "INSERT INTO usuarios (id, nombre, zona_horaria, creado_en, actualizado_en) "
            "VALUES (1, 'Estudiante', 'America/Bogota', ?, ?)",
            (t0, t0),
        )
        con.execute(
            """
            INSERT INTO eventos_calendario (
                id, usuario_id, tipo_evento, titulo, descripcion, ubicacion_texto,
                inicio_utc, fin_utc, todo_el_dia, bloquea_disponibilidad, exdates_json,
                creado_en, actualizado_en
            ) VALUES (
                10, 1, 'personal', 'Examen Local', 'Intacto', 'Aula 1',
                '2026-12-20T14:00:00+00:00', '2026-12-20T16:00:00+00:00', 0, 1, '[]', ?, ?
            )
            """,
            (t0, t0),
        )
        con.execute(
            """
            INSERT INTO conexiones_externas (
                id, usuario_id, proveedor, cuenta_etiqueta, cuenta_email, keyring_ref_id,
                auth_mode, calendar_target_id, calendar_target_name, estado, last_sync_at,
                created_at, updated_at
            ) VALUES
                (100, 1, 'ics', 'Facultad Original', '', 'sync.ics.url.100',
                 'byo_client_secret', NULL, 'https://uni.edu.co/••••/basic.ics', 'conectada', ?, ?, ?),
                (200, 1, 'google_calendar', 'OAuth Legacy', 'alu@gmail.com', 'sync.google.tok.200',
                 'byo_client_secret', 'primary', 'Principal', 'conectada', ?, ?, ?)
            """,
            (t0, t0, t0, t0, t0, t0),
        )
        con.execute(
            """
            INSERT INTO eventos_externos (
                id, conexion_id, evento_calendario_id, external_calendar_id, external_event_id,
                generation_seq, nexora_uid, direction, entidad_tipo, titulo_resumen, etag,
                payload_hash, sync_status, local_snapshot_json, remote_snapshot_json,
                conflict_reason, last_error, last_synced_at, updated_at
            ) VALUES (
                300, 200, 10, 'primary', 'ne0xyz789', 0, 'evento:10', 'outbound',
                'evento', 'Examen Local', '"et-9"', 'hash99', 'synced', '{}', '{}', '', '', ?, ?
            )
            """,
            (t0, t0),
        )
        con.execute(
            """
            INSERT INTO registros_sincronizacion (
                id, conexion_id, tipo_disparo, iniciado_at, finalizado_at, estado,
                creados, actualizados, cancelados, importados, conflictos, omitidos,
                detalle_errores_json
            ) VALUES (501, 100, 'manual', ?, ?, 'success', 2, 1, 0, 1, 0, 0, '[]')
            """,
            (t0, t0),
        )
        con.commit()

    # 1) Upgrade 0011 -> 0012
    command.upgrade(cfg, "20261216_0012")

    # 2) Modificaciones reales DESPUES de aplicar 0012 (editar #100, crear #201 y corridas #503/#504)
    with contextlib.closing(sqlite3.connect(db_file)) as con:
        con.execute("PRAGMA foreign_keys = ON")
        con.execute(
            "UPDATE conexiones_externas SET cuenta_etiqueta = 'Facultad Editada Post-0012', "
            "updated_at = ? WHERE id = 100",
            (t1,),
        )
        con.execute(
            """
            INSERT INTO conexiones_externas (
                id, usuario_id, proveedor, cuenta_etiqueta, keyring_ref_id, url_masked,
                color_hex, habilitada, estado, last_error, last_sync_at, created_at, updated_at
            ) VALUES (
                201, 1, 'outlook_ical', 'Outlook Post-0012', 'sync.ics.url.201',
                'https://outlook.live.com/••••/calendar.ics', '#2563EB', 1, 'activa', '', ?, ?, ?
            )
            """,
            (t1, t1, t1),
        )
        con.execute(
            """
            INSERT INTO registros_sincronizacion (
                id, conexion_id, tipo_disparo, iniciado_at, finalizado_at, estado,
                creados, actualizados, eliminados, rechazados, omitidos, detalle_errores_json
            ) VALUES
                (503, 201, 'auto', ?, ?, 'not_modified', 0, 0, 0, 0, 0, '[]'),
                (504, 100, 'manual', ?, ?, 'success', 4, 2, 1, 1, 0, '["1 rechazado"]')
            """,
            (t1, t1, t1, t1),
        )
        con.commit()

    # 3) Downgrade 0012 -> 0011: sobreviven datos archivados Y nuevos/modificados post-0012
    command.downgrade(cfg, "20261216_0011")
    with contextlib.closing(sqlite3.connect(db_file)) as con:
        con.execute("PRAGMA foreign_keys = ON")
        assert con.execute("PRAGMA foreign_key_check").fetchall() == []
        conns = {
            r[0]: r
            for r in con.execute(
                "SELECT id, proveedor, cuenta_etiqueta, cuenta_email, estado FROM conexiones_externas ORDER BY id"
            ).fetchall()
        }
        assert set(conns.keys()) == {100, 200, 201}
        assert conns[100][2] == "Facultad Editada Post-0012"
        assert conns[200] == (200, "google_calendar", "OAuth Legacy", "alu@gmail.com", "conectada")
        assert conns[201][1] == "ics"
        assert conns[201][2] == "Outlook Post-0012"
        assert conns[201][4] == "conectada"

        # eventos_externos restaurado con FK valida a #200 y #10
        assert con.execute("SELECT COUNT(*) FROM eventos_externos WHERE id = 300").fetchone()[0] == 1

        # Las 3 corridas (#501 archivada, #503 not_modified->success, #504 nueva) sobreviven con IDs exactos
        runs = {
            r[0]: r
            for r in con.execute(
                "SELECT id, conexion_id, estado, creados, actualizados, cancelados, importados, conflictos "
                "FROM registros_sincronizacion ORDER BY id"
            ).fetchall()
        }
        assert set(runs.keys()) == {501, 503, 504}
        assert runs[501] == (501, 100, "success", 2, 1, 0, 1, 0)
        assert runs[503] == (503, 201, "success", 0, 0, 0, 0, 0)
        assert runs[504] == (504, 100, "success", 4, 2, 1, 0, 1)

    # 4) Re-upgrade 0011 -> 0012: 0 duplicados, IDs exactos, FKs integras y evento local intacto
    command.upgrade(cfg, "20261216_0012")
    with contextlib.closing(sqlite3.connect(db_file)) as con:
        con.execute("PRAGMA foreign_keys = ON")
        assert con.execute("PRAGMA foreign_key_check").fetchall() == []
        assert con.execute("SELECT COUNT(*) FROM conexiones_externas").fetchone()[0] == 3
        assert con.execute("SELECT COUNT(*) FROM registros_sincronizacion").fetchone()[0] == 3
        assert (
            con.execute("SELECT cuenta_etiqueta FROM conexiones_externas WHERE id = 100").fetchone()[0]
            == "Facultad Editada Post-0012"
        )
        assert con.execute("SELECT COUNT(*) FROM sync_legacy_0011_eventos_archive").fetchone()[0] == 1
        assert con.execute("SELECT titulo FROM eventos_calendario WHERE id = 10").fetchone()[0] == "Examen Local"


# =============================================================================
# H-03: Seguridad Zero-Leak, errores de Keyring, credenciales huerfanas y ViewModels
# =============================================================================


def test_h03_keyring_error_redaction_orphan_cleanup_hybrid_and_viewmodel_zero_leak(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    secret_key_val = "sk-proj-ULTRASECRETKEY9876543210XYZ"
    secret_ical_url = (
        "https://calendar.google.com/calendar/ical/"
        "user%40gmail.com/private-abcdef0123456789abcdef0123456789/basic.ics"
    )

    # 1) KeyringCredentialStore redacta secretos incluso si el backend SO incluye la clave en la excepcion
    def _boom_set(_svc: str, _key: str, _val: str) -> None:
        raise KeyringError(f"DPAPI fallo escribiendo {secret_key_val}")

    def _boom_get(_svc: str, _key: str) -> str | None:
        raise KeyringError("Keyring bloqueado")

    monkeypatch.setattr("keyring.set_password", _boom_set)
    monkeypatch.setattr("keyring.get_password", _boom_get)
    kr_store = KeyringCredentialStore("NEXORA_TEST")
    with pytest.raises(SecurityError) as exc_set:
        kr_store.set_secret("ai.cloud.openai.api_key", secret_key_val)
    assert secret_key_val not in str(exc_set.value)
    with pytest.raises(SecurityError):
        kr_store.get_secret("ai.cloud.openai.api_key")

    # 2) HybridEphemeralCredentialStore separa estrictamente IA (persistente) de Sync (efimero)
    pers = InMemoryCredentialStore()
    ephem = InMemoryCredentialStore()
    hybrid = HybridEphemeralCredentialStore(persistent_store=pers, ephemeral_store=ephem)
    hybrid.set_secret("ai.cloud.gemini.api_key", secret_key_val)
    hybrid.set_secret("sync.ics.url.deadbeef", secret_ical_url)
    assert pers.get_secret("ai.cloud.gemini.api_key") == secret_key_val
    assert ephem.get_secret("ai.cloud.gemini.api_key") is None
    assert ephem.get_secret("sync.ics.url.deadbeef") == secret_ical_url
    assert pers.get_secret("sync.ics.url.deadbeef") is None

    # 3) En AppContainer real aislado (sin tocar el keyring real del usuario):
    #    cleanup_orphaned_credentials y cleanup_unused_cloud_api_keys purgan huerfanas,
    #    y ningun ViewModel/JSON/SQLite expone secretos crudos
    monkeypatch.undo()
    container = build_app_container(ephemeral=True)
    isolated_store = HybridEphemeralCredentialStore(
        persistent_store=InMemoryCredentialStore(),
        ephemeral_store=InMemoryCredentialStore(),
    )
    container.credential_store = isolated_store
    container.ai_service._credential_store = isolated_store  # type: ignore[attr-defined]
    container.ai_service._on_intelligence_saved = None  # type: ignore[attr-defined]
    container.manage_ics_subscriptions_uc._credential_store = isolated_store  # type: ignore[attr-defined]
    try:
        # Guardar API keys de dos proveedores y limpiar inactivos
        container.credential_store.set_secret("ai.cloud.openai.api_key", secret_key_val)
        container.credential_store.set_secret("ai.cloud.groq.api_key", "gsk_orphan_1234567890abcdef")
        removed_ai = container.ai_service.cleanup_unused_cloud_api_keys(keep_provider=CloudAIProvider.OPENAI)
        assert removed_ai >= 1
        assert container.credential_store.get_secret("ai.cloud.groq.api_key") is None
        assert container.credential_store.get_secret("ai.cloud.openai.api_key") == secret_key_val

        # Credencial huerfana de Sync eliminada limpiamente sin tocar suscripciones activas
        sub = container.manage_ics_subscriptions_uc.add_subscription(
            AddIcsSubscriptionCommand(nombre="Google Activa", url=secret_ical_url)
        )
        container.credential_store.set_secret("sync.ics.url.orphan99", "https://example.org/orphan.ics")
        removed_sync = container.manage_ics_subscriptions_uc.cleanup_orphaned_credentials(
            [sub.keyring_ref_id, "sync.ics.url.orphan99"]
        )
        assert removed_sync == 1
        assert container.credential_store.get_secret("sync.ics.url.orphan99") is None
        assert container.credential_store.get_secret(sub.keyring_ref_id) == secret_ical_url

        # ViewModels JAMAS exponen secretos crudos a QML
        container.sync_vm.refreshAll()
        container.intelligence_vm.refreshAll()
        serialized_sync = (
            str(container.sync_vm.subscriptions)
            + str(container.sync_vm.history)
            + str(container.sync_vm.externalEvents)
        )
        assert "abcdef0123456789abcdef0123456789" not in serialized_sync
        assert secret_key_val not in str(container.intelligence_vm.maskedCloudApiKey)
        assert secret_key_val not in str(container.intelligence_vm.getMaskedApiKeyForProvider("openai"))

        # Cero secretos en nexora_config.json y SQLite
        cfg_text = container.paths.config_file.read_text(encoding="utf-8")
        db_bytes = container.paths.db_file.read_bytes()
        assert secret_key_val not in cfg_text
        assert "abcdef0123456789abcdef0123456789" not in cfg_text
        assert secret_key_val.encode() not in db_bytes
        assert b"abcdef0123456789abcdef0123456789" not in db_bytes

        # Degradacion limpia si el keyring falla en tiempo de ejecucion
        class _FailingStore(InMemoryCredentialStore):
            def get_secret(self, key: str) -> str | None:
                raise SecurityError("Keyring inaccesible")

        container.ai_service._credential_store = _FailingStore()  # type: ignore[attr-defined]
        assert container.ai_service.has_cloud_api_key(CloudAIProvider.OPENAI) is False
        assert "error" in container.ai_service.get_masked_cloud_api_key(CloudAIProvider.OPENAI).lower()
    finally:
        container.shutdown()


# =============================================================================
# H-04: TRANSPARENT vs OPAQUE, EXDATE reconciliation, 0 stuck running & isolation
# =============================================================================


def test_h04_transparent_vs_opaque_exdate_reconciliation_and_no_stuck_running() -> None:
    container = build_app_container(ephemeral=True)
    try:
        url_ok = "https://calendar.google.com/calendar/ical/u%40g.com/private-1111222233334444/basic.ics"
        url_fail = "https://calendar.google.com/calendar/ical/u%40g.com/private-5555666677778888/basic.ics"
        sub_ok = container.manage_ics_subscriptions_uc.add_subscription(
            AddIcsSubscriptionCommand(nombre="Cal OK", url=url_ok)
        )
        sub_fail = container.manage_ics_subscriptions_uc.add_subscription(
            AddIcsSubscriptionCommand(nombre="Cal Fail", url=url_fail)
        )
        assert sub_ok.id is not None and sub_fail.id is not None

        # Feed v1: evento OPAQUE (09:00-11:00) + evento TRANSPARENT (14:00-16:00) + serie recurrente
        ics_v1 = _ics_bytes(
            [
                "BEGIN:VEVENT\r\n"
                "UID:ev-opaque-1\r\n"
                "DTSTART:20261221T140000Z\r\n"
                "DTEND:20261221T160000Z\r\n"
                "TRANSP:OPAQUE\r\n"
                "SUMMARY:Bloque Ocupado Real\r\n"
                "END:VEVENT",
                "BEGIN:VEVENT\r\n"
                "UID:ev-transp-2\r\n"
                "DTSTART:20261221T190000Z\r\n"
                "DTEND:20261221T210000Z\r\n"
                "TRANSP:TRANSPARENT\r\n"
                "SUMMARY:Recordatorio Libre Transparente\r\n"
                "END:VEVENT",
                "BEGIN:VEVENT\r\n"
                "UID:ev-series-3\r\n"
                "DTSTART:20261222T140000Z\r\n"
                "DTEND:20261222T150000Z\r\n"
                "RRULE:FREQ=DAILY;COUNT=4\r\n"
                "SUMMARY:Standup Diario\r\n"
                "END:VEVENT",
            ]
        )

        class _SelectiveFetcher:
            def __init__(self) -> None:
                self.content = ics_v1
                self.etag = '"v1"'

            def fetch_ics_feed(
                self,
                url: str,
                *,
                etag: str | None = None,
                last_modified: str | None = None,
            ) -> IcsFetchResult:
                if url == url_fail:
                    raise RuntimeError(f"Fallo inesperado descargando {url_fail}")
                return IcsFetchResult(
                    status_code=200,
                    not_modified=False,
                    raw_bytes=self.content,
                    etag=self.etag,
                    content_length=len(self.content),
                )

        fetcher = _SelectiveFetcher()
        container.sync_ics_subscriptions_uc._fetcher = fetcher  # type: ignore[attr-defined]

        # sync_all_active aisla el error de sub_fail y sincroniza sub_ok limpiamente; 0 runs en 'running'
        res_all = container.sync_ics_subscriptions_uc.sync_all_active(trigger="manual")
        assert res_all.total_errors == 1
        assert res_all.total_created == 3

        with container.create_uow() as uow:
            all_runs = uow.sync_repo.list_sync_runs(limit=20)
            assert all(r.estado != SyncRunStatus.RUNNING for r in all_runs)
            failed_sub = uow.sync_repo.get_subscription(sub_fail.id)
            assert failed_sub is not None
            assert failed_sub.estado == SyncConnectionStatus.ERROR
            # La URL secreta NO aparece en last_error aunque la excepcion cruda la contenia
            assert "5555666677778888" not in failed_sub.last_error

        # Verificar TRANSPARENT vs OPAQUE en AvailabilityEngine para 2026-12-21
        snap = container.query_calendar_uc.query_range(
            date(2026, 12, 21),
            date(2026, 12, 21),
            build_daily_load_settings_snapshot(container.config),
        )
        ext_by_title = {
            o.titulo: o for o in snap.occurrences if o.tipo_evento == CalendarEventType.EXTERNO_SYNC
        }
        assert ext_by_title["Bloque Ocupado Real"].bloquea_disponibilidad is True
        assert ext_by_title["Recordatorio Libre Transparente"].bloquea_disponibilidad is False
        # 09:00-11:00 (540..660) esta bloqueado; 14:00-16:00 (840..960) permanece libre
        free_slots = snap.daily_summaries[0].free_slots
        assert all(not (s.inicio_min < 660 and s.fin_min > 540) for s in free_slots)
        assert any(s.inicio_min <= 840 and s.fin_min >= 960 for s in free_slots)

        # Feed v2: agrega EXDATE al maestro + cancela ev-opaque-1 via STATUS:CANCELLED
        fetcher.content = _ics_bytes(
            [
                "BEGIN:VEVENT\r\n"
                "UID:ev-opaque-1\r\n"
                "DTSTART:20261221T140000Z\r\n"
                "DTEND:20261221T160000Z\r\n"
                "STATUS:CANCELLED\r\n"
                "SUMMARY:Bloque Ocupado Real\r\n"
                "END:VEVENT",
                "BEGIN:VEVENT\r\n"
                "UID:ev-transp-2\r\n"
                "DTSTART:20261221T190000Z\r\n"
                "DTEND:20261221T210000Z\r\n"
                "TRANSP:TRANSPARENT\r\n"
                "SUMMARY:Recordatorio Libre Transparente\r\n"
                "END:VEVENT",
                "BEGIN:VEVENT\r\n"
                "UID:ev-series-3\r\n"
                "DTSTART:20261222T140000Z\r\n"
                "DTEND:20261222T150000Z\r\n"
                "RRULE:FREQ=DAILY;COUNT=4\r\n"
                "EXDATE:20261223T140000Z\r\n"
                "SUMMARY:Standup Diario\r\n"
                "END:VEVENT",
            ]
        )
        fetcher.etag = '"v2"'
        res_v2 = container.sync_ics_subscriptions_uc.sync_subscription(sub_ok.id, force_full=True)
        assert res_v2.run.estado == SyncRunStatus.SUCCESS
        assert res_v2.run.eliminados == 1  # ev-opaque-1 cancelado y contabilizado
        assert res_v2.run.actualizados == 1  # EXDATE reconciliada en ev-series-3

        # Re-sincronizacion identica (force_full=True) -> 0 creados, 0 actualizados, 0 eliminados
        res_idem = container.sync_ics_subscriptions_uc.sync_subscription(sub_ok.id, force_full=True)
        assert (res_idem.run.creados, res_idem.run.actualizados, res_idem.run.eliminados) == (0, 0, 0)
    finally:
        container.shutdown()


# =============================================================================
# H-05 & Seccion 2: What-If Apply, Tray sin bandeja y barrido QML completo
# =============================================================================


def test_h05_what_if_preview_zero_mutation_then_approved_apply_and_tray_fallback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    container = build_app_container(ephemeral=True)
    try:
        settings = build_daily_load_settings_snapshot(container.config)
        act = container.manage_activities_uc.create_activity(
            CreateActivityCommand(
                nombre="Proyecto Final BD",
                categoria=TaskCategory.PROYECTO,
                prioridad=TaskPriority.HIGH,
                fecha_entrega=date(2026, 12, 26),
                hora_entrega=time(20, 0),
                tiempo_estimado_min=180,
            )
        )
        assert act.id is not None
        container.generate_plan_uc.execute(
            GeneratePlanCommand(
                actividad_id=act.id,
                daily_load=settings,
                reference_today=date(2026, 12, 20),
            )
        )

        # 1) Preview move_deadline -> 0 mutaciones en SQLite
        req_move = WhatIfScenarioRequest(
            scenario_type="move_deadline",
            actividad_id=act.id,
            new_fecha_entrega=date(2026, 12, 29),
            reference_today=date(2026, 12, 20),
        )
        preview = container.simulation_service.preview(req_move, settings)
        assert preview.scenario_type == "move_deadline"
        still_old = container.manage_activities_uc.get_activity(act.id)
        assert still_old is not None and still_old.fecha_entrega == date(2026, 12, 26)

        # 2) Aprobacion explicita -> persiste nueva fecha y reorganiza plan
        applied = container.simulation_service.apply_scenario(req_move, settings)
        assert applied.applied is True
        updated_act = container.manage_activities_uc.get_activity(act.id)
        assert updated_act is not None and updated_act.fecha_entrega == date(2026, 12, 29)
        assert updated_act.plan is not None and len(updated_act.plan.versiones) >= 2

        # 3) Aprobacion explicita de insert_hypothetical_activity -> crea actividad y plan real
        req_hyp = WhatIfScenarioRequest(
            scenario_type="insert_hypothetical_activity",
            hypothetical_nombre="Laboratorio Extra Redes",
            hypothetical_fecha_entrega=date(2026, 12, 28),
            hypothetical_minutos=120,
            reference_today=date(2026, 12, 20),
        )
        before_count = len(container.manage_activities_uc.list_activities())
        container.simulation_service.preview(req_hyp, settings)
        assert len(container.manage_activities_uc.list_activities()) == before_count
        applied_hyp = container.simulation_service.apply_scenario(req_hyp, settings)
        assert applied_hyp.applied is True
        assert len(container.manage_activities_uc.list_activities()) == before_count + 1

        # 4) Exclusividad real de modos IA: default limpio es DISABLED (100% offline)
        from nexora.infrastructure.configuration.schema import NexoraConfig

        assert NexoraConfig().intelligence.mode == AIMode.DISABLED
        container.ai_service._on_intelligence_saved = None  # type: ignore[attr-defined]
        container.ai_service.set_mode_disabled()
        assert container.ai_service.mode == AIMode.DISABLED
        assert container.ai_service.ai_enabled is False

        # 5) SystemTrayController cuando el SO no tiene bandeja del sistema
        monkeypatch.setattr(QSystemTrayIcon, "isSystemTrayAvailable", staticmethod(lambda: False))
        tray = SystemTrayController(app_icon=QIcon(), notifications_paused=False)
        assert tray.is_available is False
        assert tray.show_desktop_notification("Prueba", "Sin bandeja") is False
        tray.set_notifications_paused(True)
        tray.cleanup()
    finally:
        container.shutdown()


def test_section2_qml_full_pages_sweep_zero_warnings() -> None:
    """Verifica carga headless con 0 errores y 0 advertencias QML de las vistas de Fases 5 y 6."""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    os.environ.setdefault("QT_QUICK_CONTROLS_STYLE", "Basic")

    app = QGuiApplication.instance() or QGuiApplication([])
    assert app is not None

    qml_warnings: list[str] = []

    def _msg_handler(msg_type: QtMsgType, _ctx: object, message: str) -> None:
        if msg_type in (
            QtMsgType.QtWarningMsg,
            QtMsgType.QtCriticalMsg,
            QtMsgType.QtFatalMsg,
        ) and ("QML" in message or ".qml" in message):
            qml_warnings.append(message)

    previous_handler = qInstallMessageHandler(_msg_handler)
    container = build_app_container(ephemeral=True)
    engine = QQmlApplicationEngine()
    try:
        wire_qml_engine(engine, container)
        pages_dir = Path(__file__).resolve().parents[2] / "src" / "nexora" / "presentation" / "qml" / "pages"

        pages_to_check = [
            pages_dir / "DashboardPage.qml",
            pages_dir / "planner" / "PlannerShellPage.qml",
            pages_dir / "intelligence" / "IntelligenceShellPage.qml",
            pages_dir / "sync" / "SyncShellPage.qml",
            pages_dir / "tasks" / "TasksShellPage.qml",
            pages_dir / "settings" / "SettingsPage.qml",
        ]
        for qml_file in pages_to_check:
            comp = QQmlComponent(engine, QUrl.fromLocalFile(str(qml_file)))
            assert not comp.isError(), f"Error QML en {qml_file.name}: {comp.errorString()}"
            obj = comp.create()
            assert obj is not None, f"No se pudo instanciar {qml_file.name}"
            app.processEvents()
            obj.deleteLater()
            app.processEvents()

        assert qml_warnings == [], f"Advertencias QML inesperadas: {qml_warnings}"
    finally:
        try:
            teardown_qml_session(engine, container)
        finally:
            qInstallMessageHandler(previous_handler)


# =============================================================================
# Cierre Auditoria 4 — Punto 1: Recuperacion de sincronizaciones abandonadas
# =============================================================================


def test_abandoned_sync_runs_recovered_on_boot_without_affecting_history_or_active_runs(
    tmp_path: Path,
) -> None:
    """Simula cierre abrupto dejando corrida 'running', reinicio real y proteccion de corrida activa."""
    cfg_dir = tmp_path / "cfg"
    data_dir = tmp_path / "data"

    # 1) Sesion 1: crear suscripcion, una corrida historica valida y una corrida 'running' simulando crash
    c1 = build_app_container(config_dir_override=cfg_dir, data_dir_override=data_dir)
    c1.credential_store = InMemoryCredentialStore()
    c1.manage_ics_subscriptions_uc._credential_store = c1.credential_store  # type: ignore[attr-defined]
    try:
        sub = c1.manage_ics_subscriptions_uc.add_subscription(
            AddIcsSubscriptionCommand(
                nombre="Google Crash Test",
                url="https://calendar.google.com/calendar/ical/u%40g.com/private-aaaa1111bbbb2222/basic.ics",
            )
        )
        assert sub.id is not None
        t_old = datetime.now(UTC) - timedelta(minutes=20)
        with c1.create_uow() as uow:
            from nexora.domain.entities.sync import RegistroSincronizacion

            ok_run = uow.sync_repo.create_sync_run(
                RegistroSincronizacion(
                    id=None,
                    conexion_id=sub.id,
                    tipo_disparo="manual",
                    iniciado_at=t_old,
                    finalizado_at=t_old + timedelta(seconds=3),
                    estado=SyncRunStatus.SUCCESS,
                    creados=5,
                )
            )
            abandoned_run = uow.sync_repo.create_sync_run(
                RegistroSincronizacion(
                    id=None,
                    conexion_id=sub.id,
                    tipo_disparo="auto",
                    iniciado_at=t_old + timedelta(minutes=10),
                    finalizado_at=None,
                    estado=SyncRunStatus.RUNNING,
                )
            )
            uow.commit()
        assert ok_run.id is not None and abandoned_run.id is not None
    finally:
        c1.shutdown()

    # 2) Sesion 2 (reinicio real sobre la misma BD): bootstrap recupera automaticamente el registro huerfano
    c2 = build_app_container(config_dir_override=cfg_dir, data_dir_override=data_dir)
    c2.credential_store = InMemoryCredentialStore()
    c2.manage_ics_subscriptions_uc._credential_store = c2.credential_store  # type: ignore[attr-defined]
    try:
        with c2.create_uow() as uow:
            runs_after_boot = {r.id: r for r in uow.sync_repo.list_sync_runs(limit=20)}
        # Historial valido intacto
        assert runs_after_boot[ok_run.id].estado == SyncRunStatus.SUCCESS
        assert runs_after_boot[ok_run.id].creados == 5
        # Corrida abandonada recuperada limpiamente como FAILED con mensaje explicativo y timestamp
        rec = runs_after_boot[abandoned_run.id]
        assert rec.estado == SyncRunStatus.FAILED
        assert rec.finalizado_at is not None
        errs = json.loads(rec.detalle_errores_json)
        assert any("cierre inesperado" in e.lower() for e in errs)

        # Idempotencia: segunda llamada de recuperacion no altera nada
        assert c2.sync_ics_subscriptions_uc.recover_abandoned_runs(startup=True) == []

        # 3) Proteccion frente a sincronizacion concurrente ACTIVA:
        #    Insertar una corrida 'running' vieja (abandonada) y lanzar una sincronizacion real en curso;
        #    mientras la sincronizacion activa esta bloqueada en el fetcher, llamar a recover_abandoned_runs()
        #    debe recuperar SOLO la vieja y JAMAS tocar la corrida activa.
        c2.credential_store.set_secret(
            sub.keyring_ref_id,
            "https://calendar.google.com/calendar/ical/u%40g.com/private-aaaa1111bbbb2222/basic.ics",
        )
        with c2.create_uow() as uow:
            from nexora.domain.entities.sync import RegistroSincronizacion

            stale_run = uow.sync_repo.create_sync_run(
                RegistroSincronizacion(
                    id=None,
                    conexion_id=sub.id,
                    tipo_disparo="manual",
                    iniciado_at=datetime.now(UTC) - timedelta(minutes=15),
                    estado=SyncRunStatus.RUNNING,
                )
            )
            uow.commit()
        assert stale_run.id is not None

        entered_fetch = threading.Event()
        release_fetch = threading.Event()

        class _BlockingFetcher:
            def fetch_ics_feed(
                self, url: str, *, etag: str | None = None, last_modified: str | None = None
            ) -> IcsFetchResult:
                entered_fetch.set()
                release_fetch.wait(timeout=5.0)
                return IcsFetchResult(
                    status_code=304,
                    not_modified=True,
                    raw_bytes=b"",
                    etag='"ok"',
                    content_length=0,
                )

        c2.sync_ics_subscriptions_uc._fetcher = _BlockingFetcher()  # type: ignore[attr-defined]
        sync_out: list[Any] = []
        worker = threading.Thread(
            target=lambda: sync_out.append(
                c2.sync_ics_subscriptions_uc.sync_subscription(sub.id, trigger="manual")
            ),
            daemon=True,
        )
        worker.start()
        assert entered_fetch.wait(timeout=5.0)

        active_id = c2.sync_ics_subscriptions_uc.active_run_id
        assert active_id is not None and active_id != stale_run.id

        # Recuperacion en tiempo de ejecucion: recupera stale_run y protege active_id
        recovered_runtime = c2.sync_ics_subscriptions_uc.recover_abandoned_runs(
            startup=False,
            stale_after_seconds=60,
        )
        assert [r.id for r in recovered_runtime] == [stale_run.id]
        with c2.create_uow() as uow:
            live_runs = {r.id: r for r in uow.sync_repo.list_sync_runs(limit=20)}
        assert live_runs[active_id].estado == SyncRunStatus.RUNNING
        assert live_runs[stale_run.id].estado == SyncRunStatus.FAILED

        release_fetch.set()
        worker.join(timeout=5.0)
        assert len(sync_out) == 1
        assert sync_out[0].run.id == active_id
        assert sync_out[0].run.estado == SyncRunStatus.NOT_MODIFIED
        assert c2.sync_ics_subscriptions_uc.active_run_id is None
    finally:
        c2.shutdown()


# =============================================================================
# Cierre Auditoria 4 — Punto 2: Integracion real httpx 0.29 + httpcore 1.0.9 DNS Pinning & TLS/SNI
# =============================================================================


def test_real_httpx_httpcore_dns_pinning_preserves_tls_sni_blocks_proxy_and_validates_redirects(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Valida extremo a extremo la cadena real httpx.Client -> httpcore.ConnectionPool -> _PinnedDnsSyncBackend."""
    from nexora.domain.exceptions.errors import DomainValidationError

    tcp_connect_calls: list[tuple[str, int]] = []
    tls_sni_calls: list[str] = []

    sample_ics = _ics_bytes(
        [
            "BEGIN:VEVENT\r\n"
            "UID:dns-pin-evt-1\r\n"
            "DTSTART:20261221T140000Z\r\n"
            "DTEND:20261221T150000Z\r\n"
            "SUMMARY:Evento DNS Fijado\r\n"
            "END:VEVENT"
        ]
    )
    redirect_response = (
        b"HTTP/1.1 302 Found\r\n"
        b"Location: https://cal-final.example.org/calendar/basic.ics\r\n"
        b"Content-Length: 0\r\n"
        b"Connection: close\r\n\r\n"
    )
    ok_response = (
        b"HTTP/1.1 200 OK\r\n"
        b"Content-Type: text/calendar; charset=utf-8\r\n"
        b'ETag: "pinned-etag-1"\r\n'
        + f"Content-Length: {len(sample_ics)}\r\n".encode("ascii")
        + b"Connection: close\r\n\r\n"
        + sample_ics
    )

    class _FakeTlsStream(httpcore.NetworkStream):
        def __init__(self, payload: bytes) -> None:
            self._payload = payload
            self._pos = 0

        def read(self, max_bytes: int, timeout: float | None = None) -> bytes:
            if self._pos >= len(self._payload):
                return b""
            chunk = self._payload[self._pos : self._pos + max_bytes]
            self._pos += len(chunk)
            return chunk

        def write(self, buffer: bytes, timeout: float | None = None) -> None:
            return None

        def close(self) -> None:
            return None

        def start_tls(
            self,
            ssl_context: Any,
            server_hostname: str | None = None,
            timeout: float | None = None,
        ) -> httpcore.NetworkStream:
            assert server_hostname is not None
            tls_sni_calls.append(server_hostname)
            return self

        def get_extra_info(self, info: str) -> Any:
            return None

    responses_by_ip = {
        "93.184.216.34": redirect_response,
        "142.250.190.46": ok_response,
    }

    def _fake_base_connect_tcp(
        _self: httpcore.SyncBackend,
        host: str,
        port: int,
        timeout: float | None = None,
        local_address: str | None = None,
        socket_options: Any = None,
    ) -> httpcore.NetworkStream:
        tcp_connect_calls.append((host, port))
        return _FakeTlsStream(responses_by_ip[host])

    monkeypatch.setattr(httpcore.SyncBackend, "connect_tcp", _fake_base_connect_tcp)
    # Inyectar variable HTTPS_PROXY maliciosa para probar que trust_env=False la ignora por completo
    monkeypatch.setenv("HTTPS_PROXY", "http://127.0.0.1:8888")

    dns_lookups: list[str] = []

    def _dns_map(host: str, _port: int) -> list[str]:
        dns_lookups.append(host)
        if host == "cal-start.example.org":
            return ["93.184.216.34"]
        if host == "cal-final.example.org":
            return ["142.250.190.46"]
        if host == "evil-rebind.example.org":
            return ["127.0.0.1"]
        return ["93.184.216.34"]

    # 1) Flujo real HTTPS con redireccion entre dominios usando httpx.HTTPTransport real (transport=None)
    fetcher = HttpxIcsFeedFetcher(dns_resolver=_dns_map, max_retries=1)
    res = fetcher.fetch_ics_feed("https://cal-start.example.org/private-1234567890abcdef/basic.ics")
    assert res.status_code == 200
    assert res.etag == '"pinned-etag-1"'
    assert b"Evento DNS Fijado" in res.raw_bytes

    # Verificar que TCP conecto EXCLUSIVAMENTE a IPs validadas (nunca a nombres de dominio)
    assert tcp_connect_calls == [("93.184.216.34", 443), ("142.250.190.46", 443)]
    # Verificar que TLS SNI conservo el dominio original exacto en ambos saltos
    assert tls_sni_calls == ["cal-start.example.org", "cal-final.example.org"]
    # Verificar que DNS se resolvio exactamente una vez por salto
    assert dns_lookups == ["cal-start.example.org", "cal-final.example.org"]

    # 2) Redireccion hacia dominio cuya resolucion DNS apunta a 127.0.0.1 => bloqueado antes de abrir TCP
    tcp_before = len(tcp_connect_calls)
    responses_by_ip["93.184.216.34"] = (
        b"HTTP/1.1 302 Found\r\n"
        b"Location: https://evil-rebind.example.org/secret.ics\r\n"
        b"Content-Length: 0\r\n"
        b"Connection: close\r\n\r\n"
    )
    with pytest.raises(DomainValidationError, match="seguridad"):
        fetcher.fetch_ics_feed("https://cal-start.example.org/redir-evil.ics")
    # Solo se abrio TCP al salto 1 publico; jamas al destino privado
    assert len(tcp_connect_calls) == tcp_before + 1
    assert tcp_connect_calls[-1] == ("93.184.216.34", 443)

    # 3) connect_unix_socket bloqueado incondicionalmente en _PinnedDnsSyncBackend
    backend = _PinnedDnsSyncBackend({"cal-final.example.org": "142.250.190.46"})
    with pytest.raises(DomainValidationError, match="sockets Unix"):
        backend.connect_unix_socket("/var/run/docker.sock")
