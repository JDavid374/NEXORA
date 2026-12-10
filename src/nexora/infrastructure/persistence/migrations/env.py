"""Entorno Alembic de NEXORA con soporte SQLite batch mode y PRAGMAs WAL."""

from __future__ import annotations

from logging.config import fileConfig

from alembic import context
from sqlalchemy import engine_from_config, event, pool

from nexora.infrastructure.persistence.database import orm_models as _orm_models  # noqa: F401
from nexora.infrastructure.persistence.database.base import Base

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata


def _set_sqlite_pragmas(dbapi_connection, _connection_record) -> None:  # type: ignore[no-untyped-def]
    """Configura PRAGMAs en conexion DBAPI antes de iniciar transacciones Alembic.

    En SQLite, `PRAGMA foreign_keys = OFF` solo surte efecto fuera de una transaccion activa
    y es requisito oficial del procedimiento de reconstruccion de tablas (`batch_alter_table`
    con `recreate="always"`) para evitar que `DROP TABLE` dispare `ON DELETE CASCADE` sobre
    registros hijos existentes. Tras confirmar la migracion, `run_migrations_online()` reactiva
    `PRAGMA foreign_keys = ON` y valida `PRAGMA foreign_key_check` estrictamente.
    """
    cursor = dbapi_connection.cursor()
    try:
        cursor.execute("PRAGMA journal_mode=WAL;")
        cursor.execute("PRAGMA foreign_keys=OFF;")
        cursor.execute("PRAGMA busy_timeout=5000;")
    finally:
        cursor.close()


def _verify_sqlite_foreign_keys_post_migration(connectable) -> None:  # type: ignore[no-untyped-def]
    """Reactiva PRAGMA foreign_keys=ON fuera de transaccion y exige 0 errores en foreign_key_check."""
    with connectable.connect().execution_options(isolation_level="AUTOCOMMIT") as check_conn:
        check_conn.exec_driver_sql("PRAGMA foreign_keys=ON;")
        fk_state = check_conn.exec_driver_sql("PRAGMA foreign_keys;").scalar()
        if fk_state != 1:
            raise RuntimeError(
                f"No se pudo reactivar PRAGMA foreign_keys=ON tras la migracion (valor={fk_state})."
            )
        fk_errors = check_conn.exec_driver_sql("PRAGMA foreign_key_check;").fetchall()
        if fk_errors:
            raise RuntimeError(
                f"PRAGMA foreign_key_check detecto violaciones tras la migracion: {fk_errors}"
            )


def run_migrations_offline() -> None:
    url = config.get_main_option("sqlalchemy.url")
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        render_as_batch=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    is_sqlite = connectable.dialect.name == "sqlite"
    if is_sqlite:
        event.listen(connectable, "connect", _set_sqlite_pragmas)

    try:
        with connectable.connect() as connection:
            context.configure(
                connection=connection,
                target_metadata=target_metadata,
                render_as_batch=True,
                compare_type=True,
            )
            with context.begin_transaction():
                context.run_migrations()
        if is_sqlite:
            _verify_sqlite_foreign_keys_post_migration(connectable)
    finally:
        connectable.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
