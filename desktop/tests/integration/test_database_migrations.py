"""Pruebas de integracion: SQLite WAL, Connection.backup(), Alembic y rollback ante fallo (O-01)."""

from __future__ import annotations

import contextlib
import shutil
import sqlite3
from collections.abc import Sequence
from datetime import UTC, date, datetime
from pathlib import Path

import pytest
from alembic import command
from sqlalchemy import inspect as sa_inspect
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
    AppMetadataORM,
    AsignaturaORM,
    Base,
    CoincidenciaHistoricaORM,
    DocenteORM,
    FuenteDocumentoORM,
    GrupoORM,
    PeriodoAcademicoORM,
    RegistroImportacionORM,
    SesionClaseDocenteORM,
    SesionClaseORM,
    UbicacionORM,
    UsuarioORM,
)
from nexora.infrastructure.persistence.repositories.uow import SqlAlchemyUnitOfWork

HEAD_REVISION = "20261228_0018"
EXPECTED_NON_ORM_ARCHIVE_TABLES: frozenset[str] = frozenset(
    {
        "sync_legacy_0011_conexiones_archive",
        "sync_legacy_0011_eventos_archive",
        "sync_legacy_0011_registros_archive",
    }
)

PHASE0_TABLES: tuple[str, ...] = (
    "usuarios",
    "app_metadata",
)
PHASE1_TABLES: tuple[str, ...] = (
    "periodos_academicos",
    "asignaturas",
    "docentes",
    "ubicaciones",
    "grupos",
    "sesiones_clase",
    "sesion_clase_docentes",
    "fuentes_documento",
    "registros_importacion",
    "coincidencias_historicas",
)
PHASE2_TABLES: tuple[str, ...] = (
    "horarios",
    "versiones_horario",
    "version_horario_grupos",
)
ALL_PHASE0_TO_2_TABLES: tuple[str, ...] = PHASE0_TABLES + PHASE1_TABLES + PHASE2_TABLES

TableSnapshot = dict[str, tuple[tuple[str, ...], list[tuple[object, ...]]]]


def _get_alembic_version(db_path: Path) -> str:
    """Consulta directamente `alembic_version` en modo solo lectura y exige una sola revision."""
    with contextlib.closing(
        sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro", uri=True)
    ) as conn:
        rows = conn.execute("SELECT version_num FROM alembic_version").fetchall()
    assert len(rows) == 1, f"Se esperaba exactamente 1 fila en alembic_version, obtenido: {rows}"
    return str(rows[0][0])


def _stable_row_sort_key(row: tuple[object, ...]) -> tuple[tuple[int, str, str], ...]:
    return tuple((1 if val is None else 0, type(val).__name__, repr(val)) for val in row)


def _snapshot_tables(
    db_path: Path,
    tables: Sequence[str],
    *,
    check_fk: bool = True,
) -> TableSnapshot:
    """Captura 100% de nombres de columnas y valores de todas las filas de las tablas dadas."""
    eng = create_sqlite_engine(db_path)
    try:
        snapshot: TableSnapshot = {}
        with eng.connect() as conn:
            if check_fk:
                fk_errors = list(conn.execute(text("PRAGMA foreign_key_check;")).fetchall())
                assert fk_errors == [], f"Errores de clave foranea detectados: {fk_errors}"
            for tbl in tables:
                col_rows = conn.execute(text(f'PRAGMA table_info("{tbl}");')).fetchall()
                cols = tuple(str(r[1]) for r in col_rows)
                assert cols, f"La tabla '{tbl}' no existe o no tiene columnas."
                col_sql = ", ".join(f'"{c}"' for c in cols)
                raw_rows = [
                    tuple(r)
                    for r in conn.execute(text(f'SELECT {col_sql} FROM "{tbl}"')).fetchall()
                ]
                raw_rows.sort(key=_stable_row_sort_key)
                snapshot[tbl] = (cols, raw_rows)
        return snapshot
    finally:
        checkpoint_and_dispose(eng)


def _seed_phase0(db_path: Path) -> dict[str, int]:
    """Inserta datos completos en tablas de Fase 0 (usuarios y app_metadata)."""
    eng = create_sqlite_engine(db_path)
    try:
        sf = create_session_factory(eng)
        with SqlAlchemyUnitOfWork(sf) as uow:
            u = UsuarioORM(
                nombre="Estudiante Migracion",
                correo="estudiante@nexora.test",
                zona_horaria="America/Bogota",
            )
            meta = AppMetadataORM(clave="seed_origin", valor="phase0_o01")
            uow.session.add_all([u, meta])
            uow.commit()
            return {"usuario_id": int(u.id)}
    finally:
        checkpoint_and_dispose(eng)


def _seed_phase1(db_path: Path) -> dict[str, int]:
    """Inserta datos completos en las 10 tablas de Fase 1 (ingesta, co-docencia e historico)."""
    eng = create_sqlite_engine(db_path)
    try:
        sf = create_session_factory(eng)
        with SqlAlchemyUnitOfWork(sf) as uow:
            p_hist = PeriodoAcademicoORM(
                codigo="2026-2",
                anio=2026,
                semestre=2,
                programa="INGENIERIA DE SISTEMAS",
                pensum="V-0402-IS-D-07",
                unidad_regional="VALLEDUPAR",
                metodologia="PRESENCIAL",
                nivel="PREGRADO",
                modalidad="DIURNA",
                es_objetivo=False,
                es_historico=True,
                fecha_inicio=date(2026, 8, 3),
                fecha_fin=date(2026, 11, 28),
            )
            p_obj = PeriodoAcademicoORM(
                codigo="2027-1",
                anio=2027,
                semestre=1,
                programa="INGENIERIA DE SISTEMAS",
                pensum="V-0402-IS-D-07",
                unidad_regional="VALLEDUPAR",
                metodologia="PRESENCIAL",
                nivel="PREGRADO",
                modalidad="DIURNA",
                es_objetivo=True,
                es_historico=False,
                fecha_inicio=date(2027, 2, 1),
                fecha_fin=date(2027, 6, 15),
            )
            a1 = AsignaturaORM(
                codigo="SS463",
                nombre="BASE DE DATOS",
                estado="ACTIVO",
                es_especial_upc=False,
            )
            a2 = AsignaturaORM(
                codigo="UPC08",
                nombre="ACTIVIDAD DEPORTIVA",
                estado="ACTIVO",
                es_especial_upc=True,
            )
            d1 = DocenteORM(
                identificacion="1065001122",
                nombre_completo="AMILKAR SIERRA ROMANO",
                origen_registro="listado_pdf",
            )
            d2 = DocenteORM(
                identificacion="1065003344",
                nombre_completo="LAURA GOMEZ DIAZ",
                origen_registro="manual_override",
            )
            u1 = UbicacionORM(
                nombre_original="303-INFORMATICA",
                nombre_canonico="303-INFORMATICA",
                zona_sede="CAMPUS",
                es_nref=False,
            )
            u2 = UbicacionORM(
                nombre_original="NREF",
                nombre_canonico="NREF",
                zona_sede="SIN_RECURSO",
                es_nref=True,
            )
            uow.session.add_all([p_hist, p_obj, a1, a2, d1, d2, u1, u2])
            uow.session.flush()

            g_hist = GrupoORM(
                periodo_id=p_hist.id,
                asignatura_id=a1.id,
                numero_grupo="01",
                etiqueta_sede="CAMPUS",
                codigo_canonico="01-CAMPUS",
                categoria_grupo="CAMPUS",
                disciplina_detectada=None,
                activo_en_ultima_oferta=True,
                es_override_manual=False,
            )
            g1 = GrupoORM(
                periodo_id=p_obj.id,
                asignatura_id=a1.id,
                numero_grupo="01",
                etiqueta_sede="CAMPUS",
                codigo_canonico="01-CAMPUS",
                categoria_grupo="CAMPUS",
                disciplina_detectada=None,
                activo_en_ultima_oferta=True,
                es_override_manual=False,
            )
            g2 = GrupoORM(
                periodo_id=p_obj.id,
                asignatura_id=a2.id,
                numero_grupo="02",
                etiqueta_sede="DEPORTES",
                codigo_canonico="02-DEPORTES",
                categoria_grupo="DEPORTIVO",
                disciplina_detectada="VOLEIBOL",
                activo_en_ultima_oferta=True,
                es_override_manual=True,
            )
            uow.session.add_all([g_hist, g1, g2])
            uow.session.flush()

            s_hist = SesionClaseORM(
                grupo_id=g_hist.id,
                ubicacion_id=u1.id,
                dia_semana=2,
                hora_inicio_min=480,
                hora_fin_min=600,
                hora_texto_raw="08:00 - 09:59",
                fecha_inicio=date(2026, 8, 4),
                fecha_fin=date(2026, 11, 24),
                tiene_ndoc=False,
                session_fingerprint="fp-hist-ss463-01",
                activa_en_ultima_oferta=True,
                reconciliacion_estado="exacta",
                es_override_manual=False,
                fuente_pagina_inicio=2,
                fuente_pagina_fin=2,
                bbox_json='{"x0": 180.5, "top": 310.0, "x1": 255.0, "bottom": 402.0}',
                texto_crudo="Grupo : 01-CAMPUS\n1065001122\n303-INFORMATICA\n08:00 - 09:59",
            )
            s1 = SesionClaseORM(
                grupo_id=g1.id,
                ubicacion_id=u1.id,
                dia_semana=2,
                hora_inicio_min=480,
                hora_fin_min=600,
                hora_texto_raw="08:00 - 09:59",
                fecha_inicio=date(2027, 2, 2),
                fecha_fin=date(2027, 6, 8),
                tiene_ndoc=False,
                session_fingerprint="fp-obj-ss463-01",
                activa_en_ultima_oferta=True,
                reconciliacion_estado="exacta",
                es_override_manual=False,
                fuente_pagina_inicio=3,
                fuente_pagina_fin=4,
                bbox_json='{"x0": 180.0, "top": 320.0, "x1": 255.0, "bottom": 410.0}',
                texto_crudo="Grupo : 01-CAMPUS\n1065001122\n303-INFORMATICA\n08:00 - 09:59",
            )
            s2 = SesionClaseORM(
                grupo_id=g2.id,
                ubicacion_id=u2.id,
                dia_semana=4,
                hora_inicio_min=840,
                hora_fin_min=960,
                hora_texto_raw="14:00 - 15:59",
                fecha_inicio=date(2027, 2, 4),
                fecha_fin=date(2027, 6, 10),
                tiene_ndoc=True,
                session_fingerprint="fp-obj-upc08-02",
                activa_en_ultima_oferta=True,
                reconciliacion_estado="nueva",
                es_override_manual=True,
                fuente_pagina_inicio=5,
                fuente_pagina_fin=5,
                bbox_json='{"x0": 400.0, "top": 350.0, "x1": 480.0, "bottom": 420.0}',
                texto_crudo="Grupo : 02-DEPORTES\nNDOC\nNREF\n14:00 - 15:59",
            )
            uow.session.add_all([s_hist, s1, s2])
            uow.session.flush()

            uow.session.add_all(
                [
                    SesionClaseDocenteORM(
                        sesion_clase_id=s_hist.id,
                        docente_id=d1.id,
                        es_override_manual=False,
                    ),
                    SesionClaseDocenteORM(
                        sesion_clase_id=s1.id,
                        docente_id=d1.id,
                        es_override_manual=False,
                    ),
                    SesionClaseDocenteORM(
                        sesion_clase_id=s1.id,
                        docente_id=d2.id,
                        es_override_manual=True,
                    ),
                ]
            )

            fuente = FuenteDocumentoORM(
                nombre_archivo="Consultar-Horario_2027-1.pdf",
                ruta_local="fixtures/pdfs/Consultar-Horario_2027-1.pdf",
                sha256="a" * 64,
                tipo_fuente="academusoft_pdf",
                fecha_reporte_academusoft="06-12-2026 14:00:00",
                total_paginas=14,
                metodo_extraccion="vectorial",
            )
            uow.session.add(fuente)
            uow.session.flush()

            reg = RegistroImportacionORM(
                fuente_documento_id=fuente.id,
                periodo_id=p_obj.id,
                estado="completada",
                asignaturas_detectadas=2,
                grupos_detectados=2,
                sesiones_detectadas=2,
                advertencias_json='[{"code": "INFO_TEST", "message": "Importacion de prueba"}]',
            )
            coinc = CoincidenciaHistoricaORM(
                grupo_objetivo_id=g1.id,
                grupo_historico_id=g_hist.id,
                docente_sugerido_id=d1.id,
                ubicacion_sugerida_id=u1.id,
                disciplina_sugerida=None,
                puntaje=92.75,
                nivel_confianza="alta",
                evidencia_json='{"resumen": "Mismo dia, franja y aula", "score_horario": 45.0}',
                estado_validacion="confirmada",
            )
            uow.session.add_all([reg, coinc])
            uow.commit()
            return {
                "periodo_hist_id": int(p_hist.id),
                "periodo_obj_id": int(p_obj.id),
                "g1_id": int(g1.id),
                "g2_id": int(g2.id),
            }
    finally:
        checkpoint_and_dispose(eng)


def _seed_phase2(db_path: Path, *, usuario_id: int, periodo_id: int, g1_id: int, g2_id: int) -> None:
    """Inserta datos completos en las 3 tablas de Fase 2 (horarios, versiones y grupos)."""
    eng = create_sqlite_engine(db_path)
    try:
        sf = create_session_factory(eng)
        with SqlAlchemyUnitOfWork(sf) as uow:
            uow.session.execute(
                text(
                    "INSERT INTO horarios (id, usuario_id, periodo_id, nombre, tipo_estado, "
                    "version_activa_id, creado_en, actualizado_en) "
                    "VALUES (10, :uid, :pid, 'Horario Real 0003', 'matriculado', NULL, "
                    "'2026-12-06 15:00:00', '2026-12-06 15:30:00')"
                ),
                {"uid": usuario_id, "pid": periodo_id},
            )
            uow.session.execute(
                text(
                    "INSERT INTO versiones_horario (id, horario_id, numero_version, "
                    "termination_status, feasibility_status, is_proven_optimal, mip_relative_gap, "
                    "puntaje_optimizacion, explicacion_sacrificios_json, "
                    "preferencias_usadas_json, es_parcial, creado_en) "
                    "VALUES (100, 10, 1, 'OPTIMAL', 'FEASIBLE_COMPLETE', 1, 0.0025, 96.5, "
                    "'[{\"tipo\": \"ninguno\", \"detalle\": \"Sin sacrificios\"}]', "
                    "'{\"allow_saturdays\": false, \"excluded_days\": [6, 7], \"max_alternatives\": 5}', "
                    "0, '2026-12-06 15:05:00')"
                )
            )
            uow.session.execute(
                text(
                    "INSERT INTO version_horario_grupos (version_horario_id, grupo_id, override_json) "
                    "VALUES (100, :g1, '{\"es_fijado_matriculado\": true, \"nota\": \"Grupo titular\"}'), "
                    "(100, :g2, '{\"es_fijado_matriculado\": false, \"disciplina\": \"VOLEIBOL\"}')"
                ),
                {"g1": g1_id, "g2": g2_id},
            )
            uow.session.execute(text("UPDATE horarios SET version_activa_id = 100 WHERE id = 10"))
            uow.commit()
    finally:
        checkpoint_and_dispose(eng)


def test_sqlite_wal_migrations_and_online_backup(tmp_path: Path) -> None:
    db_path = tmp_path / "data" / "nexora.db"
    backups_dir = tmp_path / "backups"

    run_safe_migrations(db_path, backups_dir)
    assert _get_alembic_version(db_path) == HEAD_REVISION

    engine = create_sqlite_engine(db_path)
    try:
        with engine.connect() as conn:
            jm = conn.execute(text("PRAGMA journal_mode;")).scalar()
            fk = conn.execute(text("PRAGMA foreign_keys;")).scalar()
            assert str(jm).lower() == "wal"
            assert fk == 1

        # Verificar paridad exacta de tablas y columnas entre Alembic head y SQLAlchemy ORM
        insp = sa_inspect(engine)
        db_tables = set(insp.get_table_names()) - {"alembic_version"}
        orm_tables = set(Base.metadata.tables.keys())
        assert orm_tables.issubset(db_tables), f"Tablas faltantes en BD: {orm_tables - db_tables}"
        extra_tables = db_tables - orm_tables
        assert extra_tables == set(EXPECTED_NON_ORM_ARCHIVE_TABLES), (
            f"Tablas adicionales inesperadas en SQLite (fuera del ORM): "
            f"obtenido={sorted(extra_tables)}, esperado={sorted(EXPECTED_NON_ORM_ARCHIVE_TABLES)}"
        )
        for tbl in sorted(orm_tables):
            db_cols = {c["name"] for c in insp.get_columns(tbl)}
            orm_cols = {c.name for c in Base.metadata.tables[tbl].columns}
            assert db_cols == orm_cols, f"Deriva de columnas en '{tbl}': db={db_cols} orm={orm_cols}"

        factory = create_session_factory(engine)
        with SqlAlchemyUnitOfWork(factory) as uow:
            uow.session.add(
                UsuarioORM(
                    nombre="Carlos Test",
                    correo="carlos@nexora.test",
                    zona_horaria="America/Bogota",
                )
            )
            uow.commit()

        # Backup en linea mientras el motor WAL esta abierto
        bak_path = backup_sqlite_database(db_path, backups_dir / "manual.db")
        verify_sqlite_integrity(bak_path)
        assert _get_alembic_version(bak_path) == HEAD_REVISION

        with contextlib.closing(
            sqlite3.connect(f"file:{bak_path.as_posix()}?mode=ro", uri=True)
        ) as conn:
            rows = conn.execute("SELECT nombre, correo, zona_horaria FROM usuarios").fetchall()
            assert rows == [("Carlos Test", "carlos@nexora.test", "America/Bogota")]
    finally:
        checkpoint_and_dispose(engine)


def test_failed_migration_automatically_restores_pre_migration_backup(tmp_path: Path) -> None:
    db_path = tmp_path / "data" / "nexora.db"
    backups_dir = tmp_path / "backups"

    # 1. Aplicar migraciones completas hasta head y poblar datos reales de Fases 0, 1 y 2
    run_safe_migrations(db_path, backups_dir)
    assert _get_alembic_version(db_path) == HEAD_REVISION

    ids0 = _seed_phase0(db_path)
    ids1 = _seed_phase1(db_path)
    _seed_phase2(
        db_path,
        usuario_id=ids0["usuario_id"],
        periodo_id=ids1["periodo_obj_id"],
        g1_id=ids1["g1_id"],
        g2_id=ids1["g2_id"],
    )
    snapshot_before = _snapshot_tables(db_path, ALL_PHASE0_TO_2_TABLES)

    # 2. Clonar directorio de migraciones y anadir una migracion defectuosa con DDL + DML parcial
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
    op.execute("UPDATE usuarios SET nombre = 'DATO_CORROMPIDO'")
    op.execute("UPDATE horarios SET nombre = 'HORARIO_CORROMPIDO'")
    raise RuntimeError("Fallo simulado a mitad de migracion")

def downgrade() -> None:
    pass
''',
        encoding="utf-8",
    )

    # 3. Ejecutar migracion fallida y comprobar restauracion automatica integra (revision + 100% columnas)
    with pytest.raises(PersistenceError):
        run_safe_migrations(db_path, backups_dir, migrations_dir=bad_mig)

    verify_sqlite_integrity(db_path)
    assert _get_alembic_version(db_path) == HEAD_REVISION
    assert _snapshot_tables(db_path, ALL_PHASE0_TO_2_TABLES) == snapshot_before

    engine2 = create_sqlite_engine(db_path)
    try:
        factory2 = create_session_factory(engine2)
        with SqlAlchemyUnitOfWork(factory2) as uow:
            users = uow.session.scalars(select(UsuarioORM)).all()
            assert [u.nombre for u in users] == ["Estudiante Migracion"]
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
    """Regresion H-03 + O-01: 0003 -> 0004 -> 0003 -> 0004 -> head conserva 100% de columnas y revisiones."""
    db_path = tmp_path / "data" / "nexora_upgrade_preserve.db"
    backups_dir = tmp_path / "backups"
    cfg = build_alembic_config(db_path)

    # 1. Inicializar exactamente en revision 20261206_0003 y poblar TODAS las tablas de Fases 0, 1 y 2
    db_path.parent.mkdir(parents=True, exist_ok=True)
    command.upgrade(cfg, "20261206_0003")
    assert _get_alembic_version(db_path) == "20261206_0003"

    ids0 = _seed_phase0(db_path)
    ids1 = _seed_phase1(db_path)
    _seed_phase2(
        db_path,
        usuario_id=ids0["usuario_id"],
        periodo_id=ids1["periodo_obj_id"],
        g1_id=ids1["g1_id"],
        g2_id=ids1["g2_id"],
    )

    initial_snapshot = _snapshot_tables(db_path, ALL_PHASE0_TO_2_TABLES)
    # Confirmar presencia explicita de todas las columnas criticas de horarios, versiones y grupos
    assert set(initial_snapshot["horarios"][0]) == {
        "id",
        "usuario_id",
        "periodo_id",
        "nombre",
        "tipo_estado",
        "version_activa_id",
        "creado_en",
        "actualizado_en",
    }
    assert set(initial_snapshot["versiones_horario"][0]) == {
        "id",
        "horario_id",
        "numero_version",
        "termination_status",
        "feasibility_status",
        "is_proven_optimal",
        "mip_relative_gap",
        "puntaje_optimizacion",
        "explicacion_sacrificios_json",
        "preferencias_usadas_json",
        "es_parcial",
        "creado_en",
    }
    assert set(initial_snapshot["version_horario_grupos"][0]) == {
        "version_horario_id",
        "grupo_id",
        "override_json",
    }

    # 2. Upgrade acotado 20261206_0003 -> 20261207_0004 (100% de columnas y valores preservados)
    backup_0004 = run_safe_migrations(db_path, backups_dir, target_revision="20261207_0004")
    assert backup_0004 is not None and backup_0004.exists()
    verify_sqlite_integrity(db_path)
    assert _get_alembic_version(db_path) == "20261207_0004"
    assert _snapshot_tables(db_path, ALL_PHASE0_TO_2_TABLES) == initial_snapshot

    # 3. Downgrade 20261207_0004 -> 20261206_0003 (cero perdida de columnas ni registros)
    command.downgrade(cfg, "20261206_0003")
    verify_sqlite_integrity(db_path)
    assert _get_alembic_version(db_path) == "20261206_0003"
    assert _snapshot_tables(db_path, ALL_PHASE0_TO_2_TABLES) == initial_snapshot

    # 4. Re-upgrade 20261206_0003 -> 20261207_0004 (cero perdida y restricciones activas)
    command.upgrade(cfg, "20261207_0004")
    verify_sqlite_integrity(db_path)
    assert _get_alembic_version(db_path) == "20261207_0004"
    assert _snapshot_tables(db_path, ALL_PHASE0_TO_2_TABLES) == initial_snapshot

    # 5. Confirmar restricciones DDL de 0004 (FK version_activa_id + CHECK + unico matriculado)
    eng_04 = create_sqlite_engine(db_path)
    try:
        with eng_04.begin() as conn:
            assert conn.execute(text("PRAGMA foreign_keys;")).scalar() == 1
            assert conn.execute(text("PRAGMA foreign_key_check;")).fetchall() == []
            with pytest.raises(IntegrityError), conn.begin_nested():
                conn.execute(text("UPDATE horarios SET version_activa_id = 999999 WHERE id = 10"))
            with pytest.raises(IntegrityError), conn.begin_nested():
                conn.execute(
                    text(
                        "INSERT INTO horarios (usuario_id, periodo_id, nombre, tipo_estado, "
                        "creado_en, actualizado_en) "
                        "VALUES (:uid, :pid, 'Segundo Matriculado', 'matriculado', "
                        "CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
                    ),
                    {"uid": ids0["usuario_id"], "pid": ids1["periodo_obj_id"]},
                )
    finally:
        checkpoint_and_dispose(eng_04)

    # 6. Continuar upgrade 20261207_0004 -> head (20261216_0012): datos Fases 0-2 100% intactos
    backup_head = run_safe_migrations(db_path, backups_dir, target_revision="head")
    assert backup_head is not None and backup_head.exists()
    verify_sqlite_integrity(db_path)
    assert _get_alembic_version(db_path) == HEAD_REVISION
    assert _snapshot_tables(db_path, ALL_PHASE0_TO_2_TABLES) == initial_snapshot


def test_migration_0004_rejects_orphaned_version_activa_fk_and_restores_backup(
    tmp_path: Path,
) -> None:
    """Si una BD 0003 trae version_activa_id huerfano, falla 0004 y restaura revision y 100% de datos."""
    db_path = tmp_path / "data" / "nexora_orphan_fk.db"
    backups_dir = tmp_path / "backups"
    cfg = build_alembic_config(db_path)

    db_path.parent.mkdir(parents=True, exist_ok=True)
    command.upgrade(cfg, "20261206_0003")
    assert _get_alembic_version(db_path) == "20261206_0003"

    ids0 = _seed_phase0(db_path)
    ids1 = _seed_phase1(db_path)

    eng = create_sqlite_engine(db_path)
    try:
        sf = create_session_factory(eng)
        with SqlAlchemyUnitOfWork(sf) as uow:
            uow.session.execute(
                text(
                    "INSERT INTO horarios (id, usuario_id, periodo_id, nombre, tipo_estado, "
                    "version_activa_id, creado_en, actualizado_en) "
                    "VALUES (10, :uid, :pid, 'Huerfano', 'planificado', 999999, "
                    "'2026-12-06 16:00:00', '2026-12-06 16:00:00')"
                ),
                {"uid": ids0["usuario_id"], "pid": ids1["periodo_obj_id"]},
            )
            uow.commit()
    finally:
        checkpoint_and_dispose(eng)

    # En 0003 version_activa_id aun no tiene FK, por lo que el snapshot previo es valido en 0003
    snapshot_0003 = _snapshot_tables(db_path, ALL_PHASE0_TO_2_TABLES, check_fk=True)

    with pytest.raises(PersistenceError):
        run_safe_migrations(db_path, backups_dir, target_revision="20261207_0004")

    # Restauracion obligatoria: integridad, revision exacta 20261206_0003 y 100% de filas/columnas
    verify_sqlite_integrity(db_path)
    assert _get_alembic_version(db_path) == "20261206_0003"
    restored_snapshot = _snapshot_tables(db_path, ALL_PHASE0_TO_2_TABLES, check_fk=True)
    assert restored_snapshot == snapshot_0003

    # Comprobar explicitamente que la fila original 'Huerfano' con version_activa_id=999999 sobrevivio intacta
    horarios_cols, horarios_rows = restored_snapshot["horarios"]
    idx_nombre = horarios_cols.index("nombre")
    idx_ver = horarios_cols.index("version_activa_id")
    assert len(horarios_rows) == 1
    assert horarios_rows[0][idx_nombre] == "Huerfano"
    assert horarios_rows[0][idx_ver] == 999999


def test_full_chain_0001_to_head_preserves_all_phase_columns_and_0009_drafts(
    tmp_path: Path,
) -> None:
    """O-01: cadena progresiva 0001 -> 0002 -> 0003 -> 0004 -> 0009 -> 0012 -> 0009 -> 0012 sin perdida."""
    db_path = tmp_path / "data" / "nexora_full_chain.db"
    backups_dir = tmp_path / "backups"
    cfg = build_alembic_config(db_path)

    # 1. Fase 0 (20261206_0001)
    run_safe_migrations(db_path, backups_dir, target_revision="20261206_0001")
    assert _get_alembic_version(db_path) == "20261206_0001"
    ids0 = _seed_phase0(db_path)
    snap_p0 = _snapshot_tables(db_path, PHASE0_TABLES)

    # 2. Fase 1 (20261206_0002)
    run_safe_migrations(db_path, backups_dir, target_revision="20261206_0002")
    assert _get_alembic_version(db_path) == "20261206_0002"
    assert _snapshot_tables(db_path, PHASE0_TABLES) == snap_p0
    ids1 = _seed_phase1(db_path)
    snap_p01 = _snapshot_tables(db_path, PHASE0_TABLES + PHASE1_TABLES)

    # 3. Fase 2 inicial (20261206_0003)
    run_safe_migrations(db_path, backups_dir, target_revision="20261206_0003")
    assert _get_alembic_version(db_path) == "20261206_0003"
    assert _snapshot_tables(db_path, PHASE0_TABLES + PHASE1_TABLES) == snap_p01
    _seed_phase2(
        db_path,
        usuario_id=ids0["usuario_id"],
        periodo_id=ids1["periodo_obj_id"],
        g1_id=ids1["g1_id"],
        g2_id=ids1["g2_id"],
    )
    snap_p012 = _snapshot_tables(db_path, ALL_PHASE0_TO_2_TABLES)

    # 4. Verificar individualmente cada revision intermedia de 0004 a 0009 (Fases 2, 3 y 4)
    for rev in (
        "20261207_0004",
        "20261208_0005",
        "20261208_0006",
        "20261208_0007",
        "20261208_0008",
        "20261214_0009",
    ):
        run_safe_migrations(db_path, backups_dir, target_revision=rev)
        verify_sqlite_integrity(db_path)
        assert _get_alembic_version(db_path) == rev
        assert _snapshot_tables(db_path, ALL_PHASE0_TO_2_TABLES) == snap_p012

    # Poblar borrador de generacion de horario en 0009 ligado al periodo de Fase 1
    eng_09 = create_sqlite_engine(db_path)
    try:
        with eng_09.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO borradores_generacion_horario (periodo_id, estado_json, actualizado_en) "
                    "VALUES (:pid, :estado, :ts)"
                ),
                {
                    "pid": ids1["periodo_obj_id"],
                    "estado": '{"selected_subjects": ["SS463", "UPC08"], "alternatives": [1, 2]}',
                    "ts": datetime(2026, 12, 14, 18, 0, 0, tzinfo=UTC).isoformat(),
                },
            )
    finally:
        checkpoint_and_dispose(eng_09)

    tables_with_drafts = ALL_PHASE0_TO_2_TABLES + ("borradores_generacion_horario",)
    snap_with_drafts = _snapshot_tables(db_path, tables_with_drafts)

    # 5. Verificar individualmente cada revision posterior a 0009 (0010..0016/head)
    for rev in (
        "20261214_0010",
        "20261216_0011",
        "20261216_0012",
        "20261221_0013",
        "20261224_0014",
        "20261225_0015",
        "20261227_0017",
        HEAD_REVISION,
    ):
        run_safe_migrations(db_path, backups_dir, target_revision=rev)
        verify_sqlite_integrity(db_path)
        assert _get_alembic_version(db_path) == rev
        assert _snapshot_tables(db_path, tables_with_drafts) == snap_with_drafts

    # 6. Ciclo downgrade 0012 -> 0009 y re-upgrade 0009 -> 0012 sin perdida ni duplicados
    command.downgrade(cfg, "20261214_0009")
    verify_sqlite_integrity(db_path)
    assert _get_alembic_version(db_path) == "20261214_0009"
    assert _snapshot_tables(db_path, tables_with_drafts) == snap_with_drafts

    command.upgrade(cfg, HEAD_REVISION)
    verify_sqlite_integrity(db_path)
    assert _get_alembic_version(db_path) == HEAD_REVISION
    assert _snapshot_tables(db_path, tables_with_drafts) == snap_with_drafts

    # 7. Verificar compatibilidad relacional de Fases 1-2 con 0009 en head (CASCADE al borrar periodo)
    eng_head = create_sqlite_engine(db_path)
    try:
        with eng_head.begin() as conn:
            conn.execute(
                text("DELETE FROM periodos_academicos WHERE id = :pid"),
                {"pid": ids1["periodo_obj_id"]},
            )
            rem_drafts = conn.execute(
                text("SELECT COUNT(*) FROM borradores_generacion_horario WHERE periodo_id = :pid"),
                {"pid": ids1["periodo_obj_id"]},
            ).scalar()
            rem_horarios = conn.execute(
                text("SELECT COUNT(*) FROM horarios WHERE periodo_id = :pid"),
                {"pid": ids1["periodo_obj_id"]},
            ).scalar()
            assert rem_drafts == 0
            assert rem_horarios == 0
            assert conn.execute(text("PRAGMA foreign_key_check;")).fetchall() == []
    finally:
        checkpoint_and_dispose(eng_head)


def test_migration_0013_to_0014_preserves_assisgo_operations_and_roundtrips(
    tmp_path: Path,
) -> None:
    """Auditoria 5: verifica 0013 -> 0014 -> 0013 -> 0014 preservando operaciones y nuevas columnas."""
    db_path = tmp_path / "data" / "nexora_0014_assisgo.db"
    backups_dir = tmp_path / "backups"
    cfg = build_alembic_config(db_path)

    run_safe_migrations(db_path, backups_dir, target_revision="20261221_0013")
    assert _get_alembic_version(db_path) == "20261221_0013"
    ids0 = _seed_phase0(db_path)

    eng = create_sqlite_engine(db_path)
    try:
        with eng.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO conversaciones (id, usuario_id, titulo, contexto_modulo, "
                    "resumen_comprimido, tokens_acumulados, created_at, updated_at) "
                    "VALUES (1, :uid, 'Hilo 0013', 'tasks', '', 50, '2026-12-21 10:00:00', '2026-12-21 10:00:00')"
                ),
                {"uid": ids0["usuario_id"]},
            )
            conn.execute(
                text(
                    "INSERT INTO operaciones_asistente (id, conversacion_id, mensaje_id, tool_name, "
                    "tipo_permiso, parametros_json, preview_json, state_fingerprint, expires_at, "
                    "estado, resultado_json, confirmado_at, created_at) "
                    "VALUES (10, 1, NULL, 'prepare_create_activity', 'write', '{\"nombre\":\"T1\"}', "
                    "'{\"title\":\"T1\"}', 'abc123fp', NULL, 'pending_confirmation', '{}', NULL, "
                    "'2026-12-21 10:01:00')"
                )
            )
    finally:
        checkpoint_and_dispose(eng)

    # Upgrade 0013 -> 0014
    run_safe_migrations(db_path, backups_dir, target_revision="20261224_0014")
    verify_sqlite_integrity(db_path)
    assert _get_alembic_version(db_path) == "20261224_0014"

    eng14 = create_sqlite_engine(db_path)
    try:
        with eng14.begin() as conn:
            row = conn.execute(
                text(
                    "SELECT id, tool_name, estado, state_fingerprint, idempotency_key "
                    "FROM operaciones_asistente WHERE id = 10"
                )
            ).fetchone()
            assert row is not None
            assert row[0] == 10
            assert row[1] == "prepare_create_activity"
            assert row[2] == "pending_confirmation"
            assert row[3] == "abc123fp"
            assert row[4] == "legacy_op_10"
            # Confirmar que el nuevo estado 'executing' es aceptado por el CHECK
            conn.execute(
                text("UPDATE operaciones_asistente SET estado = 'executing' WHERE id = 10")
            )
    finally:
        checkpoint_and_dispose(eng14)

    # Downgrade 0014 -> 0013 convierte 'executing' a 'failed' sin perdida de fila
    command.downgrade(cfg, "20261221_0013")
    verify_sqlite_integrity(db_path)
    assert _get_alembic_version(db_path) == "20261221_0013"

    eng13 = create_sqlite_engine(db_path)
    try:
        with eng13.begin() as conn:
            row_down = conn.execute(
                text("SELECT id, estado FROM operaciones_asistente WHERE id = 10")
            ).fetchone()
            assert row_down == (10, "failed")
    finally:
        checkpoint_and_dispose(eng13)

    # Re-upgrade 0013 -> 0014 sin duplicados
    command.upgrade(cfg, "20261224_0014")
    verify_sqlite_integrity(db_path)
    assert _get_alembic_version(db_path) == "20261224_0014"


def test_migration_0014_to_0015_preserves_sync_runs_and_creates_audit_table(
    tmp_path: Path,
) -> None:
    """Auditoria 5 R3: verifica 0014 -> 0015 -> 0014 -> 0015 preservando registros_sincronizacion."""
    db_path = tmp_path / "data" / "nexora_0015_audit.db"
    backups_dir = tmp_path / "backups"
    cfg = build_alembic_config(db_path)

    run_safe_migrations(db_path, backups_dir, target_revision="20261224_0014")
    assert _get_alembic_version(db_path) == "20261224_0014"
    ids0 = _seed_phase0(db_path)

    eng = create_sqlite_engine(db_path)
    try:
        with eng.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO conexiones_externas (id, usuario_id, proveedor, cuenta_etiqueta, "
                    "keyring_ref_id, url_masked, color_hex, habilitada, estado, last_error, "
                    "created_at, updated_at) "
                    "VALUES (5, :uid, 'ics_url', 'Cal 0014', 'ref_5', 'https://ex.org/***', "
                    "'#0E7490', 1, 'activa', '', '2026-12-24 10:00:00', '2026-12-24 10:00:00')"
                ),
                {"uid": ids0["usuario_id"]},
            )
            conn.execute(
                text(
                    "INSERT INTO registros_sincronizacion (id, conexion_id, tipo_disparo, "
                    "iniciado_at, finalizado_at, estado, creados, actualizados, eliminados, "
                    "rechazados, omitidos, detalle_errores_json) "
                    "VALUES (50, 5, 'manual', '2026-12-24 10:01:00', '2026-12-24 10:01:05', "
                    "'success', 3, 1, 0, 0, 0, '[]')"
                )
            )
    finally:
        checkpoint_and_dispose(eng)

    # Upgrade 0014 -> 0015
    run_safe_migrations(db_path, backups_dir, target_revision="20261225_0015")
    verify_sqlite_integrity(db_path)
    assert _get_alembic_version(db_path) == "20261225_0015"

    eng15 = create_sqlite_engine(db_path)
    try:
        insp = sa_inspect(eng15)
        assert "operaciones_asistente_auditoria" in insp.get_table_names()
        sync_cols = {c["name"] for c in insp.get_columns("registros_sincronizacion")}
        assert {"idempotency_key", "assisgo_operation_id"}.issubset(sync_cols)
        with eng15.connect() as conn:
            row = conn.execute(
                text(
                    "SELECT id, conexion_id, estado, creados, idempotency_key, assisgo_operation_id "
                    "FROM registros_sincronizacion WHERE id = 50"
                )
            ).fetchone()
            assert row == (50, 5, "success", 3, None, None)
    finally:
        checkpoint_and_dispose(eng15)

    # Downgrade 0015 -> 0014 preserva registros_sincronizacion
    command.downgrade(cfg, "20261224_0014")
    verify_sqlite_integrity(db_path)
    assert _get_alembic_version(db_path) == "20261224_0014"

    eng14 = create_sqlite_engine(db_path)
    try:
        with eng14.connect() as conn:
            row_down = conn.execute(
                text("SELECT id, estado, creados FROM registros_sincronizacion WHERE id = 50")
            ).fetchone()
            assert row_down == (50, "success", 3)
    finally:
        checkpoint_and_dispose(eng14)

    # Re-upgrade 0014 -> 0015 sin duplicados
    command.upgrade(cfg, "20261225_0015")
    verify_sqlite_integrity(db_path)
    assert _get_alembic_version(db_path) == "20261225_0015"


def test_migration_0015_to_0016_preserves_sync_runs_and_response_columns(
    tmp_path: Path,
) -> None:
    """Auditoria 5 H-02 ampliacion: 0015 -> 0016 -> 0015 -> 0016 preservando registros_sincronizacion."""
    db_path = tmp_path / "data" / "nexora_0016_sync_resp.db"
    backups_dir = tmp_path / "backups"
    cfg = build_alembic_config(db_path)

    run_safe_migrations(db_path, backups_dir, target_revision="20261225_0015")
    assert _get_alembic_version(db_path) == "20261225_0015"
    ids0 = _seed_phase0(db_path)

    eng = create_sqlite_engine(db_path)
    try:
        with eng.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO conexiones_externas (id, usuario_id, proveedor, cuenta_etiqueta, "
                    "keyring_ref_id, url_masked, color_hex, habilitada, estado, last_error, "
                    "created_at, updated_at) "
                    "VALUES (9, :uid, 'ics_url', 'Cal 0015', 'ref_9', 'https://ex.org/***', "
                    "'#0E7490', 1, 'activa', '', '2026-12-25 10:00:00', '2026-12-25 10:00:00')"
                ),
                {"uid": ids0["usuario_id"]},
            )
            conn.execute(
                text(
                    "INSERT INTO registros_sincronizacion (id, conexion_id, tipo_disparo, "
                    "iniciado_at, finalizado_at, estado, creados, actualizados, eliminados, "
                    "rechazados, omitidos, detalle_errores_json, idempotency_key, assisgo_operation_id) "
                    "VALUES (90, 9, 'assisgo', '2026-12-25 10:01:00', '2026-12-25 10:01:05', "
                    "'success', 2, 0, 0, 0, 0, '[]', 'idem-0015-90', 77)"
                )
            )
    finally:
        checkpoint_and_dispose(eng)

    # Upgrade 0015 -> 0016
    run_safe_migrations(db_path, backups_dir, target_revision="20261225_0016")
    verify_sqlite_integrity(db_path)
    assert _get_alembic_version(db_path) == "20261225_0016"

    eng16 = create_sqlite_engine(db_path)
    try:
        insp = sa_inspect(eng16)
        cols = {c["name"] for c in insp.get_columns("registros_sincronizacion")}
        assert {
            "response_status_code",
            "response_not_modified",
            "response_etag",
            "response_last_modified",
            "response_payload_bytes",
            "response_persisted_at",
        }.issubset(cols)
        with eng16.connect() as conn:
            row = conn.execute(
                text(
                    "SELECT id, idempotency_key, assisgo_operation_id, response_status_code "
                    "FROM registros_sincronizacion WHERE id = 90"
                )
            ).fetchone()
            assert row == (90, "idem-0015-90", 77, None)
    finally:
        checkpoint_and_dispose(eng16)

    # Downgrade 0016 -> 0015 preserva la fila integra
    command.downgrade(cfg, "20261225_0015")
    verify_sqlite_integrity(db_path)
    assert _get_alembic_version(db_path) == "20261225_0015"

    eng15 = create_sqlite_engine(db_path)
    try:
        with eng15.connect() as conn:
            row_down = conn.execute(
                text(
                    "SELECT id, idempotency_key, assisgo_operation_id "
                    "FROM registros_sincronizacion WHERE id = 90"
                )
            ).fetchone()
            assert row_down == (90, "idem-0015-90", 77)
    finally:
        checkpoint_and_dispose(eng15)

    # Re-upgrade 0015 -> 0016
    command.upgrade(cfg, "20261225_0016")
    verify_sqlite_integrity(db_path)
    assert _get_alembic_version(db_path) == "20261225_0016"

