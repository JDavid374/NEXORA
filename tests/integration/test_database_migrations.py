"""Pruebas de integracion: SQLite WAL, Connection.backup(), Alembic y rollback ante fallo."""

from __future__ import annotations

import contextlib
import shutil
import sqlite3
from pathlib import Path

import pytest
from alembic import command
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError

from nexora.domain.exceptions.errors import PersistenceError
from nexora.infrastructure.persistence.database.engine import (
    backup_sqlite_database,
    build_alembic_config,
    checkpoint_and_dispose,
    create_session_factory,
    create_sqlite_engine,
    run_safe_migrations,
    verify_sqlite_integrity,
)
from nexora.infrastructure.persistence.database.orm_models import (
    AsignaturaORM,
    GrupoORM,
    PeriodoAcademicoORM,
    UsuarioORM,
)
from nexora.infrastructure.persistence.repositories.uow import SqlAlchemyUnitOfWork


def test_sqlite_wal_migrations_and_online_backup(tmp_path: Path) -> None:
    db_path = tmp_path / "data" / "nexora.db"
    backups_dir = tmp_path / "backups"

    run_safe_migrations(db_path, backups_dir)
    engine = create_sqlite_engine(db_path)

    try:
        with engine.connect() as conn:
            jm = conn.execute(text("PRAGMA journal_mode;")).scalar()
            fk = conn.execute(text("PRAGMA foreign_keys;")).scalar()
            assert str(jm).lower() == "wal"
            assert fk == 1

        factory = create_session_factory(engine)
        with SqlAlchemyUnitOfWork(factory) as uow:
            uow.session.add(UsuarioORM(nombre="Carlos Test", zona_horaria="America/Bogota"))
            uow.commit()

        # Backup en linea mientras el motor WAL esta abierto
        bak_path = backup_sqlite_database(db_path, backups_dir / "manual.db")
        verify_sqlite_integrity(bak_path)

        with contextlib.closing(
            sqlite3.connect(f"file:{bak_path.as_posix()}?mode=ro", uri=True)
        ) as conn:
            names = [row[0] for row in conn.execute("SELECT nombre FROM usuarios").fetchall()]
            assert names == ["Carlos Test"]
    finally:
        checkpoint_and_dispose(engine)


def test_failed_migration_automatically_restores_pre_migration_backup(tmp_path: Path) -> None:
    db_path = tmp_path / "data" / "nexora.db"
    backups_dir = tmp_path / "backups"

    # 1. Aplicar migracion inicial valida y persistir datos reales
    run_safe_migrations(db_path, backups_dir)
    engine = create_sqlite_engine(db_path)
    factory = create_session_factory(engine)
    with SqlAlchemyUnitOfWork(factory) as uow:
        uow.session.add(UsuarioORM(nombre="Dato Critico", zona_horaria="America/Bogota"))
        uow.commit()
    checkpoint_and_dispose(engine)

    # 2. Clonar directorio de migraciones y anadir una migracion defectuosa
    src_mig = (
        Path(__file__).resolve().parents[2]
        / "src"
        / "nexora"
        / "infrastructure"
        / "persistence"
        / "migrations"
    )
    bad_mig = tmp_path / "bad_migrations"
    shutil.copytree(src_mig, bad_mig)
    (bad_mig / "versions" / "20261206_9999_broken.py").write_text(
        '''"""Broken migration for rollback verification."""
from alembic import op
import sqlalchemy as sa

revision = "20261206_9999"
down_revision = "20261216_0012"
branch_labels = None
depends_on = None

def upgrade() -> None:
    op.create_table("temp_broken", sa.Column("id", sa.Integer(), primary_key=True))
    raise RuntimeError("Fallo simulado a mitad de migracion")

def downgrade() -> None:
    pass
''',
        encoding="utf-8",
    )

    # 3. Ejecutar migracion fallida y comprobar restauracion automatica integra
    with pytest.raises(PersistenceError):
        run_safe_migrations(db_path, backups_dir, migrations_dir=bad_mig)

    verify_sqlite_integrity(db_path)

    engine2 = create_sqlite_engine(db_path)
    try:
        factory2 = create_session_factory(engine2)
        with SqlAlchemyUnitOfWork(factory2) as uow:
            users = uow.session.scalars(select(UsuarioORM)).all()
            assert [u.nombre for u in users] == ["Dato Critico"]
        with engine2.connect() as conn:
            tables = {
                row[0]
                for row in conn.execute(
                    text("SELECT name FROM sqlite_master WHERE type='table'")
                ).fetchall()
            }
            assert "temp_broken" not in tables
    finally:
        checkpoint_and_dispose(engine2)


def test_failed_initial_migration_leaves_no_inconsistent_database(tmp_path: Path) -> None:
    """Si la primera migracion falla en instalacion nueva, no debe quedar un .db inconsistente."""
    db_path = tmp_path / "data" / "nexora.db"
    backups_dir = tmp_path / "backups"

    src_mig = (
        Path(__file__).resolve().parents[2]
        / "src"
        / "nexora"
        / "infrastructure"
        / "persistence"
        / "migrations"
    )
    bad_mig = tmp_path / "bad_initial_migrations"
    shutil.copytree(src_mig, bad_mig)
    (bad_mig / "versions" / "20261206_9998_fail_on_init.py").write_text(
        '''"""Broken step during fresh install."""
from alembic import op
import sqlalchemy as sa

revision = "20261206_9998"
down_revision = "20261216_0012"
branch_labels = None
depends_on = None

def upgrade() -> None:
    op.create_table("partial_init", sa.Column("id", sa.Integer(), primary_key=True))
    raise RuntimeError("Fallo simulado en primera inicializacion")

def downgrade() -> None:
    pass
''',
        encoding="utf-8",
    )

    assert not db_path.exists()
    with pytest.raises(PersistenceError):
        run_safe_migrations(db_path, backups_dir, migrations_dir=bad_mig)

    # No debe quedar db_path ni residuos .tmp / -wal / -shm
    assert not db_path.exists()
    leftovers = list((tmp_path / "data").glob("*"))
    assert leftovers == [], f"Quedaron archivos inconsistentes tras fallo inicial: {leftovers}"


def test_migration_0003_to_0004_preserves_schedules_versions_groups_and_fk_integrity(
    tmp_path: Path,
) -> None:
    """Regresion H-03: 0003 -> 0004 -> 0003 -> 0004 conserva 100% de horarios, versiones, grupos y FK."""
    db_path = tmp_path / "data" / "nexora_upgrade_preserve.db"
    backups_dir = tmp_path / "backups"
    cfg = build_alembic_config(db_path)

    # 1. Inicializar en revision 20261206_0003 y poblar datos reales de horario/version/grupos
    db_path.parent.mkdir(parents=True, exist_ok=True)
    command.upgrade(cfg, "20261206_0003")

    eng_03 = create_sqlite_engine(db_path)
    try:
        sf = create_session_factory(eng_03)
        with SqlAlchemyUnitOfWork(sf) as uow:
            u = UsuarioORM(nombre="Estudiante Migracion", zona_horaria="America/Bogota")
            p = PeriodoAcademicoORM(
                codigo="2027-1",
                anio=2027,
                semestre=1,
                programa="INGENIERIA DE SISTEMAS",
                pensum="V-0402-IS-D-07",
                unidad_regional="VALLEDUPAR",
                es_objetivo=True,
                es_historico=False,
            )
            a1 = AsignaturaORM(codigo="SS463", nombre="BASE DE DATOS", estado="ACTIVO", es_especial_upc=False)
            a2 = AsignaturaORM(codigo="MT402", nombre="ECUACIONES DIFERENCIALES", estado="ACTIVO", es_especial_upc=False)
            uow.session.add_all([u, p, a1, a2])
            uow.session.flush()

            g1 = GrupoORM(
                periodo_id=p.id,
                asignatura_id=a1.id,
                numero_grupo="01",
                etiqueta_sede="CAMPUS",
                codigo_canonico="01-CAMPUS",
                categoria_grupo="CAMPUS",
                activo_en_ultima_oferta=True,
                es_override_manual=False,
            )
            g2 = GrupoORM(
                periodo_id=p.id,
                asignatura_id=a2.id,
                numero_grupo="02",
                etiqueta_sede="CAMPUS",
                codigo_canonico="02-CAMPUS",
                categoria_grupo="CAMPUS",
                activo_en_ultima_oferta=True,
                es_override_manual=False,
            )
            uow.session.add_all([g1, g2])
            uow.session.flush()

            uow.session.execute(
                text(
                    "INSERT INTO horarios (id, usuario_id, periodo_id, nombre, tipo_estado, "
                    "version_activa_id, creado_en, actualizado_en) "
                    "VALUES (10, :uid, :pid, 'Horario Real 0003', 'matriculado', NULL, "
                    "CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
                ),
                {"uid": u.id, "pid": p.id},
            )
            uow.session.execute(
                text(
                    "INSERT INTO versiones_horario (id, horario_id, numero_version, "
                    "termination_status, feasibility_status, is_proven_optimal, "
                    "puntaje_optimizacion, explicacion_sacrificios_json, "
                    "preferencias_usadas_json, es_parcial, creado_en) "
                    "VALUES (100, 10, 1, 'OPTIMAL', 'FEASIBLE_COMPLETE', 1, 96.5, "
                    "'[]', '{}', 0, CURRENT_TIMESTAMP)"
                )
            )
            uow.session.execute(
                text(
                    "INSERT INTO version_horario_grupos (version_horario_id, grupo_id, override_json) "
                    "VALUES (100, :g1, '{\"es_fijado_matriculado\": true}'), (100, :g2, '{}')"
                ),
                {"g1": g1.id, "g2": g2.id},
            )
            uow.session.execute(text("UPDATE horarios SET version_activa_id = 100 WHERE id = 10"))
            uow.commit()
            expected_group_ids = sorted([int(g1.id), int(g2.id)])
    finally:
        checkpoint_and_dispose(eng_03)

    def _snapshot_state() -> tuple[tuple[object, ...], tuple[object, ...], list[int], list[object]]:
        eng_chk = create_sqlite_engine(db_path)
        try:
            with eng_chk.connect() as conn:
                h_row = conn.execute(
                    text("SELECT id, nombre, tipo_estado, version_activa_id FROM horarios WHERE id = 10")
                ).fetchone()
                v_row = conn.execute(
                    text(
                        "SELECT id, horario_id, numero_version, puntaje_optimizacion, is_proven_optimal "
                        "FROM versiones_horario WHERE id = 100"
                    )
                ).fetchone()
                vg_ids = sorted(
                    int(r[0])
                    for r in conn.execute(
                        text("SELECT grupo_id FROM version_horario_grupos WHERE version_horario_id = 100")
                    ).fetchall()
                )
                fk_errors = list(conn.execute(text("PRAGMA foreign_key_check;")).fetchall())
                assert h_row is not None and v_row is not None
                return tuple(h_row), tuple(v_row), vg_ids, fk_errors
        finally:
            checkpoint_and_dispose(eng_chk)

    initial_h, initial_v, initial_vg, initial_fk = _snapshot_state()
    assert initial_h == (10, "Horario Real 0003", "matriculado", 100)
    assert initial_v == (100, 10, 1, 96.5, 1)
    assert initial_vg == expected_group_ids
    assert initial_fk == []

    # 2. Upgrade 20261206_0003 -> 20261207_0004 (debe conservar 100% de registros y relaciones)
    run_safe_migrations(db_path, backups_dir)
    verify_sqlite_integrity(db_path)
    up1_h, up1_v, up1_vg, up1_fk = _snapshot_state()
    assert up1_h == initial_h
    assert up1_v == initial_v
    assert up1_vg == initial_vg
    assert up1_fk == []

    # 3. Downgrade 20261207_0004 -> 20261206_0003 (cero perdida de registros)
    command.downgrade(cfg, "20261206_0003")
    verify_sqlite_integrity(db_path)
    dn_h, dn_v, dn_vg, dn_fk = _snapshot_state()
    assert dn_h == initial_h
    assert dn_v == initial_v
    assert dn_vg == initial_vg
    assert dn_fk == []

    # 4. Re-upgrade 20261206_0003 -> 20261207_0004 (cero perdida y restricciones activas)
    command.upgrade(cfg, "20261207_0004")
    verify_sqlite_integrity(db_path)
    up2_h, up2_v, up2_vg, up2_fk = _snapshot_state()
    assert up2_h == initial_h
    assert up2_v == initial_v
    assert up2_vg == initial_vg
    assert up2_fk == []

    # 5. Confirmar que las restricciones de 0004 (FK version_activa_id + CHECK) estan activas
    eng_final = create_sqlite_engine(db_path)
    try:
        with eng_final.begin() as conn:
            assert conn.execute(text("PRAGMA foreign_keys;")).scalar() == 1
            assert conn.execute(text("PRAGMA foreign_key_check;")).fetchall() == []
            with pytest.raises(IntegrityError), conn.begin_nested():
                conn.execute(text("UPDATE horarios SET version_activa_id = 999999 WHERE id = 10"))
    finally:
        checkpoint_and_dispose(eng_final)


def test_migration_0004_rejects_orphaned_version_activa_fk_and_restores_backup(
    tmp_path: Path,
) -> None:
    """Si una BD 0003 trae version_activa_id huerfano, foreign_key_check falla y restaura respaldo."""
    db_path = tmp_path / "data" / "nexora_orphan_fk.db"
    backups_dir = tmp_path / "backups"
    cfg = build_alembic_config(db_path)

    db_path.parent.mkdir(parents=True, exist_ok=True)
    command.upgrade(cfg, "20261206_0003")

    eng = create_sqlite_engine(db_path)
    try:
        sf = create_session_factory(eng)
        with SqlAlchemyUnitOfWork(sf) as uow:
            u = UsuarioORM(nombre="U", zona_horaria="America/Bogota")
            p = PeriodoAcademicoORM(
                codigo="2027-1",
                anio=2027,
                semestre=1,
                programa="IS",
                pensum="P1",
                unidad_regional="V",
                es_objetivo=True,
                es_historico=False,
            )
            uow.session.add_all([u, p])
            uow.session.flush()
            uow.session.execute(
                text(
                    "INSERT INTO horarios (id, usuario_id, periodo_id, nombre, tipo_estado, "
                    "version_activa_id, creado_en, actualizado_en) "
                    "VALUES (10, :uid, :pid, 'Huerfano', 'planificado', 999999, "
                    "CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
                ),
                {"uid": u.id, "pid": p.id},
            )
            uow.commit()
    finally:
        checkpoint_and_dispose(eng)

    with pytest.raises(PersistenceError):
        run_safe_migrations(db_path, backups_dir)

    verify_sqlite_integrity(db_path)


