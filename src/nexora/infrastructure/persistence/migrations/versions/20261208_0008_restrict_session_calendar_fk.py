"""Audit 3 Final Verification (A5-01): enforce ON DELETE RESTRICT on sesiones_trabajo.evento_calendario_id.

Revision ID: 20261208_0008
Revises: 20261208_0007
Create Date: 2026-12-08 19:25:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20261208_0008"
down_revision: str | Sequence[str] | None = "20261208_0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _rebuild_sesiones_trabajo(*, ondelete_action: str) -> None:
    """Reconstruye `sesiones_trabajo` preservando 100% de filas y referencias en tablas hijas."""
    conn = op.get_bind()
    conn.execute(sa.text("PRAGMA foreign_keys=OFF;"))
    try:
        conn.execute(
            sa.text(
                f"""
                CREATE TABLE sesiones_trabajo__new (
                    id INTEGER NOT NULL PRIMARY KEY AUTOINCREMENT,
                    jornada_id INTEGER NOT NULL,
                    evento_calendario_id INTEGER,
                    inicio_utc DATETIME NOT NULL,
                    fin_utc DATETIME NOT NULL,
                    duracion_min INTEGER NOT NULL,
                    estado VARCHAR(24) DEFAULT 'programada' NOT NULL,
                    tiempo_real_min INTEGER DEFAULT 0 NOT NULL,
                    CONSTRAINT ck_sesiones_trabajo_estado CHECK (
                        estado IN ('programada', 'en_curso', 'completada', 'reprogramada', 'cancelada')
                    ),
                    CONSTRAINT ck_sesiones_trabajo_rango CHECK (inicio_utc < fin_utc),
                    CONSTRAINT ck_sesiones_trabajo_duracion CHECK (duracion_min >= 15),
                    CONSTRAINT ck_sesiones_trabajo_tiempo_real CHECK (tiempo_real_min >= 0),
                    CONSTRAINT fk_sesiones_trabajo_jornada
                        FOREIGN KEY(jornada_id) REFERENCES jornadas_plan (id) ON DELETE CASCADE,
                    CONSTRAINT fk_sesiones_trabajo_evento_calendario
                        FOREIGN KEY(evento_calendario_id) REFERENCES eventos_calendario (id)
                        ON DELETE {ondelete_action}
                );
                """
            )
        )
        conn.execute(
            sa.text(
                """
                INSERT INTO sesiones_trabajo__new (
                    id, jornada_id, evento_calendario_id,
                    inicio_utc, fin_utc, duracion_min, estado, tiempo_real_min
                )
                SELECT
                    id, jornada_id, evento_calendario_id,
                    inicio_utc, fin_utc, duracion_min, estado, tiempo_real_min
                FROM sesiones_trabajo;
                """
            )
        )
        conn.execute(sa.text("DROP TABLE sesiones_trabajo;"))
        conn.execute(sa.text("ALTER TABLE sesiones_trabajo__new RENAME TO sesiones_trabajo;"))
    finally:
        conn.execute(sa.text("PRAGMA foreign_keys=ON;"))

    fk_errors = conn.execute(sa.text("PRAGMA foreign_key_check;")).fetchall()
    if fk_errors:
        raise RuntimeError(f"Errores de integridad referencial tras migrar sesiones_trabajo: {fk_errors}")


def upgrade() -> None:
    _rebuild_sesiones_trabajo(ondelete_action="RESTRICT")


def downgrade() -> None:
    _rebuild_sesiones_trabajo(ondelete_action="SET NULL")
