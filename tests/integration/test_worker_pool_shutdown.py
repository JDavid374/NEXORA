"""Pruebas de cierre seguro de WorkerPool y AppContainer con trabajadores lentos o bloqueados."""

from __future__ import annotations

import threading
import time
from pathlib import Path
from unittest.mock import patch

import pytest
from sqlalchemy import select

from nexora.bootstrap import build_app_container
from nexora.infrastructure.persistence.database.engine import checkpoint_and_dispose
from nexora.infrastructure.persistence.database.orm_models import UsuarioORM


def test_shutdown_waits_for_slow_worker_within_grace_period_without_losing_db_write(
    qapp: object, tmp_path: Path
) -> None:
    """Un trabajador que tarda mas que timeout inicial pero termina en gracia completa su escritura SQLite."""
    container = build_app_container(
        config_dir_override=tmp_path / "cfg",
        data_dir_override=tmp_path / "data",
    )
    started = threading.Event()
    completed = threading.Event()

    def slow_db_job() -> str:
        started.set()
        time.sleep(0.25)
        with container.create_uow() as uow:
            uow.session.add(UsuarioORM(nombre="Guardado En Gracia", zona_horaria="America/Bogota"))
            uow.commit()
        completed.set()
        return "ok"

    container.worker_pool.submit(slow_db_job)
    assert started.wait(timeout=2.0)

    # timeout inicial corto (80 ms), pero periodo de gracia suficiente (1500 ms)
    clean = container.shutdown(worker_timeout_ms=80, worker_grace_ms=1500)
    assert clean is True
    assert container.shutdown_clean is True
    assert completed.is_set()
    assert container.worker_pool.active_count == 0

    # Llamada repetida a shutdown() debe ser idempotente
    assert container.shutdown(worker_timeout_ms=80, worker_grace_ms=80) is True

    # Verificar que la escritura persistio integra en SQLite tras el cierre
    reopened = build_app_container(
        config_dir_override=tmp_path / "cfg",
        data_dir_override=tmp_path / "data",
    )
    try:
        with reopened.create_uow() as uow:
            names = [u.nombre for u in uow.session.scalars(select(UsuarioORM)).all()]
            assert "Guardado En Gracia" in names
    finally:
        reopened.shutdown()


def test_shutdown_handles_hung_worker_safely_without_disposing_db_underneath(
    qapp: object, tmp_path: Path
) -> None:
    """Si un trabajador excede el timeout total, shutdown no trunca WAL debajo y rechaza nuevas tareas."""
    container = build_app_container(
        config_dir_override=tmp_path / "cfg",
        data_dir_override=tmp_path / "data",
    )
    started = threading.Event()
    release_hung = threading.Event()

    def hung_job() -> None:
        started.set()
        release_hung.wait(timeout=5.0)

    try:
        container.worker_pool.submit(hung_job)
        assert started.wait(timeout=2.0)

        with patch("nexora.bootstrap.checkpoint_and_dispose") as mock_dispose:
            clean = container.shutdown(worker_timeout_ms=60, worker_grace_ms=60)
            assert clean is False
            assert container.shutdown_clean is False
            assert container.worker_pool.is_shutting_down is True
            assert container.worker_pool.cancel_event.is_set() is True
            mock_dispose.assert_not_called()

        # No debe aceptar nuevas tareas una vez iniciado el cierre
        with pytest.raises(RuntimeError):
            container.worker_pool.submit(lambda: None)

        # Idempotencia ante invocaciones repetidas
        assert container.shutdown(worker_timeout_ms=20, worker_grace_ms=20) is False
    finally:
        release_hung.set()
        assert container.worker_pool.wait_for_done(2000) is True
        assert checkpoint_and_dispose(container.engine) is True


def test_checkpoint_and_dispose_returns_true_on_success(tmp_path: Path) -> None:
    """checkpoint_and_dispose() retorna True cuando PRAGMA wal_checkpoint(TRUNCATE) finaliza sin bloqueos."""
    container = build_app_container(
        config_dir_override=tmp_path / "cfg",
        data_dir_override=tmp_path / "data",
    )
    assert checkpoint_and_dispose(container.engine) is True
    # Marcar cierre normal tras liberar
    assert container.shutdown() is True


def test_shutdown_reports_not_clean_and_still_disposes_when_checkpoint_fails(
    qapp: object, tmp_path: Path
) -> None:
    """Si PRAGMA wal_checkpoint falla, dispose() se ejecuta igual y shutdown() retorna False (idempotente)."""
    container = build_app_container(
        config_dir_override=tmp_path / "cfg",
        data_dir_override=tmp_path / "data",
    )
    dispose_called = False
    orig_dispose = container.engine.dispose

    def tracked_dispose() -> None:
        nonlocal dispose_called
        dispose_called = True
        orig_dispose()

    with (
        patch.object(container.engine, "connect", side_effect=RuntimeError("Fallo simulado de WAL")),
        patch.object(container.engine, "dispose", side_effect=tracked_dispose),
    ):
        result = container.shutdown()
        assert result is False
        assert container.shutdown_clean is False
        assert dispose_called is True

    # Idempotencia: segunda invocacion conserva False sin re-ejecutar cierre
    assert container.shutdown() is False


def test_checkpoint_and_dispose_returns_false_and_disposes_when_row_is_none(
    tmp_path: Path,
) -> None:
    """Si PRAGMA wal_checkpoint devuelve None, debe retornar False y aun asi ejecutar engine.dispose()."""
    from unittest.mock import MagicMock

    container = build_app_container(
        config_dir_override=tmp_path / "cfg",
        data_dir_override=tmp_path / "data",
    )
    dispose_called = False
    orig_dispose = container.engine.dispose

    def tracked_dispose() -> None:
        nonlocal dispose_called
        dispose_called = True
        orig_dispose()

    mock_result = MagicMock()
    mock_result.fetchone.return_value = None
    mock_conn = MagicMock()
    mock_conn.execute.return_value = mock_result
    mock_cm = MagicMock()
    mock_cm.__enter__.return_value = mock_conn
    mock_cm.__exit__.return_value = None

    with (
        patch.object(container.engine, "connect", return_value=mock_cm),
        patch.object(container.engine, "dispose", side_effect=tracked_dispose),
    ):
        assert checkpoint_and_dispose(container.engine) is False
        assert dispose_called is True

    container.shutdown()
