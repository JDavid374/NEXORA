"""Motor SQLite en modo WAL, respaldo consistente via Connection.backup() y migraciones seguras."""

from __future__ import annotations

import logging
import os
import shutil
import sqlite3
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any

from alembic import command
from alembic.config import Config as AlembicConfig
from sqlalchemy import Engine, create_engine, event, text
from sqlalchemy.orm import Session, sessionmaker

from nexora.domain.exceptions.errors import PersistenceError

logger = logging.getLogger(__name__)


def _apply_sqlite_pragmas(dbapi_connection: Any, _connection_record: Any) -> None:
    cursor = dbapi_connection.cursor()
    try:
        cursor.execute("PRAGMA journal_mode=WAL;")
        cursor.execute("PRAGMA foreign_keys=ON;")
        cursor.execute("PRAGMA synchronous=NORMAL;")
        cursor.execute("PRAGMA busy_timeout=5000;")
    finally:
        cursor.close()


def create_sqlite_engine(db_path: Path, *, echo: bool = False) -> Engine:
    """Crea un motor SQLAlchemy sobre SQLite aplicando WAL y claves foraneas en cada conexion."""
    db_path.parent.mkdir(parents=True, exist_ok=True)
    engine = create_engine(
        f"sqlite:///{db_path.as_posix()}",
        echo=echo,
        future=True,
    )
    event.listen(engine, "connect", _apply_sqlite_pragmas)
    return engine


def create_session_factory(engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def _remove_sqlite_files(base_db_path: Path) -> None:
    """Elimina un archivo SQLite temporal y sus sidecars -wal/-shm sin fallar si no existen."""
    for target in (
        base_db_path,
        Path(f"{base_db_path}-wal"),
        Path(f"{base_db_path}-shm"),
    ):
        if target.exists():
            target.unlink(missing_ok=True)


def _checkpoint_sqlite_file(db_path: Path) -> None:
    """Consolida el WAL en el archivo principal antes de promover una BD temporal."""
    conn: sqlite3.Connection | None = None
    try:
        conn = sqlite3.connect(str(db_path))
        conn.execute("PRAGMA wal_checkpoint(TRUNCATE);")
    finally:
        if conn is not None:
            conn.close()


def backup_sqlite_database(db_path: Path, backup_path: Path) -> Path:
    """Genera un respaldo transaccionalmente consistente de SQLite en modo WAL."""
    if not db_path.exists():
        raise PersistenceError(f"No existe base de datos para respaldar: {db_path}")

    backup_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_backup = backup_path.with_suffix(backup_path.suffix + ".tmp")

    src_conn: sqlite3.Connection | None = None
    dst_conn: sqlite3.Connection | None = None
    try:
        src_conn = sqlite3.connect(str(db_path))
        dst_conn = sqlite3.connect(str(tmp_backup))
        src_conn.backup(dst_conn, pages=0)
    except sqlite3.Error as exc:
        _remove_sqlite_files(tmp_backup)
        raise PersistenceError(f"Error al crear respaldo WAL consistente: {exc}") from exc
    finally:
        if dst_conn is not None:
            dst_conn.close()
        if src_conn is not None:
            src_conn.close()

    verify_sqlite_integrity(tmp_backup)
    os.replace(tmp_backup, backup_path)
    return backup_path


def verify_sqlite_integrity(db_path: Path) -> None:
    """Verifica `PRAGMA integrity_check` y `PRAGMA foreign_key_check` en modo solo lectura."""
    conn: sqlite3.Connection | None = None
    try:
        conn = sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro", uri=True)
        integrity = conn.execute("PRAGMA integrity_check;").fetchall()
        if integrity != [("ok",)]:
            raise PersistenceError(f"Integridad SQLite comprometida: {integrity}")
        fk_errors = conn.execute("PRAGMA foreign_key_check;").fetchall()
        if fk_errors:
            raise PersistenceError(f"Errores de claves foraneas detectados: {fk_errors}")
    except sqlite3.Error as exc:
        raise PersistenceError(f"No se pudo verificar integridad SQLite: {exc}") from exc
    finally:
        if conn is not None:
            conn.close()


def restore_sqlite_backup(backup_path: Path, target_db_path: Path) -> None:
    """Restaura un respaldo SQLite mediante staging verificado y reemplazo atomico `os.replace` (A5-07).

    Nunca sobrescribe directamente la base de datos activa durante la copia. Si falla cualquier
    paso previo al reemplazo atomico, limpia solo el archivo temporal y deja intacto el destino.
    """
    verify_sqlite_integrity(backup_path)
    target_db_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_target = target_db_path.with_name(
        f".{target_db_path.name}.restore_{os.getpid()}_{uuid.uuid4().hex[:8]}.tmp"
    )
    try:
        shutil.copy2(backup_path, tmp_target)
        # Forzar escritura a disco del archivo staging antes de promoverlo
        with tmp_target.open("rb+") as fh:
            fh.flush()
            os.fsync(fh.fileno())
        verify_sqlite_integrity(tmp_target)
        for suffix in ("-wal", "-shm"):
            sidecar = Path(f"{target_db_path}{suffix}")
            if sidecar.exists():
                sidecar.unlink(missing_ok=True)
        os.replace(tmp_target, target_db_path)
        verify_sqlite_integrity(target_db_path)
    except Exception:
        _remove_sqlite_files(tmp_target)
        raise


def checkpoint_and_dispose(engine: Engine) -> bool:
    """Ejecuta checkpoint WAL ordenado, libera el motor siempre y retorna si el checkpoint tuvo exito."""
    checkpoint_ok = False
    try:
        with engine.connect() as conn:
            row = conn.execute(text("PRAGMA wal_checkpoint(TRUNCATE);")).fetchone()
            # SQLite retorna (busy, log, checkpointed); solo fila valida con busy == 0 confirma exito
            if row is None:
                checkpoint_ok = False
                logger.error("PRAGMA wal_checkpoint(TRUNCATE) no devolvio fila de resultado.")
            elif int(row[0]) != 0:
                checkpoint_ok = False
                logger.error(
                    "PRAGMA wal_checkpoint(TRUNCATE) incompleto (busy=%s, log=%s, checkpointed=%s).",
                    row[0],
                    row[1],
                    row[2],
                )
            else:
                checkpoint_ok = True
    except Exception:
        logger.error("Error al ejecutar wal_checkpoint(TRUNCATE) durante el cierre.", exc_info=True)
        checkpoint_ok = False
    finally:
        engine.dispose()
    return checkpoint_ok


def build_alembic_config(db_path: Path, migrations_dir: Path | None = None) -> AlembicConfig:
    """Construye configuracion programatica de Alembic apuntando a la BD activa."""
    mig_dir = (
        migrations_dir
        if migrations_dir is not None
        else Path(__file__).resolve().parents[1] / "migrations"
    )
    cfg = AlembicConfig()
    cfg.set_main_option("script_location", str(mig_dir))
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db_path.as_posix()}")
    return cfg


def _run_fresh_install_migration(
    db_path: Path,
    *,
    target_revision: str,
    migrations_dir: Path | None,
) -> None:
    """Inicializa una BD nueva en un archivo temporal y la promueve solo si queda integra.

    Si la migracion inicial falla, se elimina unicamente el archivo temporal de staging
    y sus sidecars -wal/-shm, evitando dejar un `nexora.db` inconsistente y sin tocar
    nunca bases de datos existentes con informacion valida.
    """
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    staging_db = db_path.with_name(f"{db_path.name}.init_{stamp}.tmp")
    cfg = build_alembic_config(staging_db, migrations_dir=migrations_dir)

    try:
        command.upgrade(cfg, target_revision)
        verify_sqlite_integrity(staging_db)
        _checkpoint_sqlite_file(staging_db)
        # Eliminar sidecars WAL vacios tras TRUNCATE y promover atomica y limpiamente
        for suffix in ("-wal", "-shm"):
            sidecar = Path(f"{staging_db}{suffix}")
            if sidecar.exists():
                sidecar.unlink(missing_ok=True)
        os.replace(staging_db, db_path)
        verify_sqlite_integrity(db_path)
    except Exception as exc:
        logger.exception(
            "Fallo durante la migracion inicial en staging (%s); limpiando archivos temporales.",
            staging_db,
        )
        _remove_sqlite_files(staging_db)
        # Si existia un archivo de 0 bytes vacio sin datos, tampoco dejarlo inconsistente
        if db_path.exists() and db_path.stat().st_size == 0:
            _remove_sqlite_files(db_path)
        raise PersistenceError(
            f"Error en inicializacion de base de datos (sin archivos inconsistentes): {exc}"
        ) from exc


def run_safe_migrations(
    db_path: Path,
    backups_dir: Path,
    *,
    target_revision: str = "head",
    migrations_dir: Path | None = None,
) -> Path | None:
    """Ejecuta migraciones Alembic de forma segura en instalaciones nuevas y existentes.

    - Instalacion nueva (archivo inexistente o 0 bytes): migra en archivo staging temporal,
      verifica integridad y promueve atomicamente; ante fallo limpia solo el staging.
    - Instalacion existente (archivo con datos): toma respaldo consistente WAL via
      `sqlite3.Connection.backup()`, aplica migracion y restaura automaticamente ante fallo.
    """
    db_path.parent.mkdir(parents=True, exist_ok=True)
    backups_dir.mkdir(parents=True, exist_ok=True)

    is_fresh_install = not db_path.exists() or db_path.stat().st_size == 0
    if is_fresh_install:
        _run_fresh_install_migration(
            db_path,
            target_revision=target_revision,
            migrations_dir=migrations_dir,
        )
        return None

    stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    pre_backup = backup_sqlite_database(
        db_path,
        backups_dir / f"nexora_pre_migration_{stamp}.db",
    )
    logger.info("Respaldo consistente previo a migracion creado en %s", pre_backup)

    cfg = build_alembic_config(db_path, migrations_dir=migrations_dir)
    try:
        command.upgrade(cfg, target_revision)
        verify_sqlite_integrity(db_path)
        return pre_backup
    except Exception as exc:
        logger.exception("Fallo en migracion Alembic; iniciando restauracion automatica.")
        restore_sqlite_backup(pre_backup, db_path)
        logger.warning("Base de datos restaurada al respaldo previo: %s", pre_backup)
        raise PersistenceError(f"Error al aplicar migraciones de base de datos: {exc}") from exc
