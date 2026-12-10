"""Respaldo integral ZIP (SQLite WAL consistente + adjuntos gestionados + manifiesto SHA-256) y restauracion segura (A3-08)."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import sqlite3
import tempfile
import uuid
import zipfile
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from nexora.domain.exceptions.errors import PersistenceError
from nexora.infrastructure.persistence.database.engine import (
    backup_sqlite_database,
    restore_sqlite_backup,
    verify_sqlite_integrity,
)

BACKUP_MANIFEST_SCHEMA_VERSION = 1


class BackupRollbackError(PersistenceError):
    """Error lanzado cuando falla la restauracion y tambien el rollback; conserva recovery_dir (A5-07)."""

    def __init__(self, message: str, *, recovery_dir: Path) -> None:
        super().__init__(message)
        self.recovery_dir = recovery_dir


@dataclass(frozen=True, slots=True)
class BackupArchiveResult:
    """Resumen verificable de un respaldo integral ZIP creado por NEXORA."""

    archive_path: Path
    db_sha256: str
    managed_attachments_count: int
    external_links_not_copied_count: int
    manifest: dict[str, Any]


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _is_safe_arcname(arcname: str) -> bool:
    if not arcname or arcname.startswith(("/", "\\")) or ":" in arcname:
        return False
    parts = Path(arcname).parts
    return ".." not in parts


def _read_attachment_inventory_from_db(db_path: Path) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Lee adjuntos registrados en la BD (gestionados vs enlaces externos) en modo solo lectura."""
    managed_rows: list[dict[str, Any]] = []
    external_rows: list[dict[str, Any]] = []
    conn: sqlite3.Connection | None = None
    try:
        conn = sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro", uri=True)
        has_table = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='adjuntos_actividad';"
        ).fetchone()
        if has_table is None:
            return managed_rows, external_rows
        rows = conn.execute(
            "SELECT id, actividad_id, modo_almacenamiento, ruta_relativa, nombre_original, sha256 "
            "FROM adjuntos_actividad ORDER BY id ASC;"
        ).fetchall()
        for row_id, act_id, modo, rel, orig, sha in rows:
            item = {
                "id": int(row_id),
                "actividad_id": int(act_id),
                "ruta_relativa": str(rel),
                "nombre_original": str(orig),
                "sha256": str(sha),
            }
            if str(modo) == "copia_gestionada":
                managed_rows.append(item)
            else:
                external_rows.append(item)
    finally:
        if conn is not None:
            conn.close()
    return managed_rows, external_rows


def create_integral_backup_zip(
    *,
    db_path: Path,
    attachments_dir: Path,
    target_zip: Path,
    config_path: Path | None = None,
) -> BackupArchiveResult:
    """Crea un archivo ZIP integral verificado con BD SQLite WAL, adjuntos gestionados y manifiesto SHA-256."""
    if not db_path.exists():
        raise PersistenceError(f"No existe base de datos para respaldar: {db_path}")

    target_zip.parent.mkdir(parents=True, exist_ok=True)
    tmp_zip = target_zip.with_suffix(target_zip.suffix + ".tmp")

    with tempfile.TemporaryDirectory(prefix="nexora_backup_stage_") as stage_str:
        stage_dir = Path(stage_str)
        staged_db = stage_dir / "nexora.db"
        backup_sqlite_database(db_path, staged_db)
        db_sha = _sha256_file(staged_db)
        db_size = int(staged_db.stat().st_size)

        managed_db_rows, external_db_rows = _read_attachment_inventory_from_db(staged_db)

        # Recopilar todos los archivos fisicos en attachments_dir (copias gestionadas)
        managed_files_manifest: list[dict[str, Any]] = []
        att_root = attachments_dir.resolve()
        staged_managed_paths: list[tuple[Path, str]] = []
        if att_root.exists() and att_root.is_dir():
            for p in sorted(att_root.rglob("*")):
                if not p.is_file():
                    continue
                rel = p.relative_to(att_root).as_posix()
                arcname = f"attachments/{rel}"
                if not _is_safe_arcname(arcname):
                    raise PersistenceError(f"Ruta de adjunto insegura detectada: {rel!r}")
                managed_files_manifest.append(
                    {
                        "arcname": arcname,
                        "relative_path": rel,
                        "size_bytes": int(p.stat().st_size),
                        "sha256": _sha256_file(p),
                    }
                )
                staged_managed_paths.append((p, arcname))

        # Verificar que todos los adjuntos gestionados registrados en BD existan en disco
        # y que su SHA-256 fisico coincida exactamente con SQLite (A4-08)
        backed_by_rel = {m["relative_path"]: m for m in managed_files_manifest}
        missing_managed = [
            f"#{r['id']} '{r['nombre_original']}' ({r['ruta_relativa']})"
            for r in managed_db_rows
            if r["ruta_relativa"] not in backed_by_rel
        ]
        if missing_managed:
            raise PersistenceError(
                f"Adjunto(s) gestionado(s) ausentes en disco al crear respaldo: {', '.join(missing_managed)}"
            )
        for r in managed_db_rows:
            expected_sha = str(r.get("sha256", "")).strip().lower()
            actual_sha = str(backed_by_rel[r["ruta_relativa"]]["sha256"]).strip().lower()
            if expected_sha and actual_sha != expected_sha:
                raise PersistenceError(
                    f"Integridad comprometida en adjunto gestionado #{r['id']} "
                    f"('{r['nombre_original']}', ruta '{r['ruta_relativa']}'): "
                    f"el SHA-256 físico ({actual_sha[:12]}...) no coincide con el registrado en SQLite "
                    f"({expected_sha[:12]}...). Respaldo rechazado sin modificar la base de datos."
                )

        config_manifest: dict[str, Any] | None = None
        if config_path is not None and config_path.exists() and config_path.is_file():
            config_manifest = {
                "arcname": "config/nexora_config.json",
                "size_bytes": int(config_path.stat().st_size),
                "sha256": _sha256_file(config_path),
            }

        manifest: dict[str, Any] = {
            "schema_version": BACKUP_MANIFEST_SCHEMA_VERSION,
            "app": "NEXORA",
            "created_at_utc": datetime.now(UTC).isoformat(),
            "database": {
                "arcname": "database/nexora.db",
                "size_bytes": db_size,
                "sha256": db_sha,
            },
            "managed_attachments": managed_files_manifest,
            "external_links_not_copied": [
                {
                    "actividad_id": r["actividad_id"],
                    "nombre_original": r["nombre_original"],
                    "ruta_original": r["ruta_relativa"],
                    "respaldado": False,
                }
                for r in external_db_rows
            ],
            "config": config_manifest,
        }

        try:
            with zipfile.ZipFile(tmp_zip, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
                zf.write(staged_db, arcname="database/nexora.db")
                for src_path, arcname in staged_managed_paths:
                    zf.write(src_path, arcname=arcname)
                if config_manifest is not None and config_path is not None:
                    zf.write(config_path, arcname="config/nexora_config.json")
                zf.writestr(
                    "manifest.json",
                    json.dumps(manifest, indent=2, ensure_ascii=False).encode("utf-8"),
                )

            # Verificar integridad completa del ZIP antes de promoverlo atomicamente
            verify_backup_archive(tmp_zip)
            os.replace(tmp_zip, target_zip)
        except Exception:
            if tmp_zip.exists():
                tmp_zip.unlink(missing_ok=True)
            raise

    return BackupArchiveResult(
        archive_path=target_zip,
        db_sha256=db_sha,
        managed_attachments_count=len(managed_files_manifest),
        external_links_not_copied_count=len(external_db_rows),
        manifest=manifest,
    )


def verify_backup_archive(zip_path: Path) -> dict[str, Any]:
    """Valida integridad ZIP, manifiesto, hashes SHA-256 y consistencia SQLite del respaldo."""
    if not zip_path.exists() or not zip_path.is_file():
        raise PersistenceError(f"Archivo de respaldo no encontrado: {zip_path}")

    try:
        with zipfile.ZipFile(zip_path, "r") as zf:
            corrupt_entry = zf.testzip()
            if corrupt_entry is not None:
                raise PersistenceError(f"Archivo ZIP corrupto en entrada: {corrupt_entry}")

            names = set(zf.namelist())
            for name in names:
                if not _is_safe_arcname(name):
                    raise PersistenceError(f"Entrada insegura en respaldo ZIP: {name!r}")
            if "manifest.json" not in names:
                raise PersistenceError("El respaldo ZIP no contiene 'manifest.json'.")

            manifest = json.loads(zf.read("manifest.json").decode("utf-8"))
            if not isinstance(manifest, dict) or "database" not in manifest:
                raise PersistenceError("Manifiesto de respaldo inválido o incompleto.")

            db_meta = manifest["database"]
            db_arc = str(db_meta["arcname"])
            if db_arc not in names:
                raise PersistenceError(f"Falta la base de datos '{db_arc}' dentro del respaldo.")
            db_bytes = zf.read(db_arc)
            actual_db_sha = _sha256_bytes(db_bytes)
            if actual_db_sha != str(db_meta["sha256"]):
                raise PersistenceError(
                    "Hash SHA-256 inválido en la base de datos del respaldo."
                )

            with tempfile.TemporaryDirectory(prefix="nexora_backup_verify_") as v_str:
                v_db = Path(v_str) / "verify.db"
                v_db.write_bytes(db_bytes)
                verify_sqlite_integrity(v_db)
                managed_in_db, _ = _read_attachment_inventory_from_db(v_db)

            verified_att_sha_by_rel: dict[str, str] = {}
            for att in manifest.get("managed_attachments", []):
                arc = str(att["arcname"])
                if arc not in names:
                    raise PersistenceError(f"Falta el adjunto gestionado '{arc}' en el respaldo.")
                att_sha = _sha256_bytes(zf.read(arc))
                if att_sha != str(att["sha256"]):
                    raise PersistenceError(
                        f"Hash SHA-256 inválido en el adjunto gestionado '{arc}'."
                    )
                verified_att_sha_by_rel[str(att["relative_path"])] = att_sha.lower()

            # Contrastar tambien cada adjunto gestionado registrado en la BD del ZIP contra su SHA-256
            for db_att in managed_in_db:
                rel = str(db_att["ruta_relativa"])
                exp_sha = str(db_att.get("sha256", "")).strip().lower()
                if rel not in verified_att_sha_by_rel:
                    raise PersistenceError(
                        f"El respaldo no incluye el adjunto gestionado #{db_att['id']} "
                        f"('{db_att['nombre_original']}', ruta '{rel}') registrado en SQLite."
                    )
                if exp_sha and verified_att_sha_by_rel[rel] != exp_sha:
                    raise PersistenceError(
                        f"El SHA-256 del adjunto #{db_att['id']} ('{db_att['nombre_original']}') "
                        f"en el respaldo no coincide con el hash registrado en SQLite."
                    )

            cfg_meta = manifest.get("config")
            if isinstance(cfg_meta, dict):
                cfg_arc = str(cfg_meta["arcname"])
                if cfg_arc not in names:
                    raise PersistenceError(f"Falta configuración '{cfg_arc}' en el respaldo.")
                if _sha256_bytes(zf.read(cfg_arc)) != str(cfg_meta["sha256"]):
                    raise PersistenceError("Hash SHA-256 inválido en la configuración del respaldo.")

            return manifest
    except PersistenceError:
        raise
    except Exception as exc:
        raise PersistenceError(f"Error al verificar respaldo ZIP '{zip_path.name}': {exc}") from exc


def _atomic_write_file_from_src(src_path: Path, dst_path: Path) -> None:
    """Copia un archivo a un temporal hermano, hace fsync y promueve con `os.replace`."""
    dst_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_dst = dst_path.with_name(
        f".{dst_path.name}.swap_{os.getpid()}_{uuid.uuid4().hex[:8]}.tmp"
    )
    try:
        shutil.copy2(src_path, tmp_dst)
        with tmp_dst.open("rb+") as fh:
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_dst, dst_path)
    except Exception:
        tmp_dst.unlink(missing_ok=True)
        raise


def recover_from_failed_restore(
    *,
    recovery_dir: Path,
    target_db_path: Path,
    target_attachments_dir: Path,
    target_config_path: Path | None = None,
) -> None:
    """Recupera el estado original completo desde un directorio de recuperacion preservado (A5-07)."""
    info_file = recovery_dir / "recovery_info.json"
    if not recovery_dir.exists() or not info_file.is_file():
        raise PersistenceError(
            f"Directorio de recuperación inválido o inexistente: {recovery_dir}"
        )
    info = json.loads(info_file.read_text(encoding="utf-8"))
    had_prev_db = bool(info.get("had_prev_db", False))
    had_prev_att = bool(info.get("had_prev_att", False))
    had_prev_cfg = bool(info.get("had_prev_cfg", False))

    recovery_db = recovery_dir / "prev_nexora.db"
    recovery_att = recovery_dir / "prev_attachments"
    recovery_cfg = recovery_dir / "prev_nexora_config.json"

    if had_prev_db:
        if not recovery_db.is_file():
            raise PersistenceError(f"Falta copia de recuperación de BD en '{recovery_db}'.")
        restore_sqlite_backup(recovery_db, target_db_path)
        verify_sqlite_integrity(target_db_path)
    elif target_db_path.exists():
        target_db_path.unlink(missing_ok=True)
        for suffix in ("-wal", "-shm"):
            Path(f"{target_db_path}{suffix}").unlink(missing_ok=True)

    att_root = target_attachments_dir.resolve()
    if att_root.exists():
        shutil.rmtree(att_root)
    if had_prev_att:
        if not recovery_att.is_dir():
            raise PersistenceError(f"Falta copia de recuperación de adjuntos en '{recovery_att}'.")
        shutil.copytree(recovery_att, att_root)

    if target_config_path is not None:
        if had_prev_cfg:
            if not recovery_cfg.is_file():
                raise PersistenceError(
                    f"Falta copia de recuperación de configuración en '{recovery_cfg}'."
                )
            _atomic_write_file_from_src(recovery_cfg, target_config_path)
        elif target_config_path.exists():
            target_config_path.unlink(missing_ok=True)

    shutil.rmtree(recovery_dir, ignore_errors=True)


def restore_integral_backup_zip(
    *,
    zip_path: Path,
    target_db_path: Path,
    target_attachments_dir: Path,
    target_config_path: Path | None = None,
) -> dict[str, Any]:
    """Restaura transaccionalmente BD SQLite + adjuntos + config sin ventanas de perdida de datos (A5-07).

    Garantias transaccionales:
    1. Preparacion y verificacion integral en directorio temporal (hashes + SQLite integrity_check)
       antes de tocar ningun archivo activo.
    2. Copia persistente de recuperacion del estado original completo (BD WAL + copia integra de
       adjuntos + configuracion) fuera del TemporaryDirectory.
    3. Flags de intento activadas ANTES de iniciar cada operacion de reemplazo (atomicas via os.replace).
    4. Verificacion final completa (SQLite integrity_check + SHA-256 BD/adjuntos/config).
    5. Rollback coordinado ante cualquier fallo; si el propio rollback falla, se CONSERVA INTACTO
       el directorio de recuperacion en disco y se lanza `BackupRollbackError` con su ruta exacta.
    """
    manifest = verify_backup_archive(zip_path)
    token = f"{os.getpid()}_{uuid.uuid4().hex[:8]}"

    att_root = target_attachments_dir.resolve()
    target_db_path.parent.mkdir(parents=True, exist_ok=True)
    att_root.parent.mkdir(parents=True, exist_ok=True)

    recovery_root = target_db_path.parent / f".nexora_restore_recovery_{token}"
    att_old_slot = att_root.parent / f".{att_root.name}_old_{token}"
    restore_succeeded = False
    rollback_succeeded = False
    recovery_created = False

    with tempfile.TemporaryDirectory(prefix="nexora_backup_restore_") as r_str:
        stage_dir = Path(r_str)
        staged_db = stage_dir / "nexora.db"
        staged_att_dir = stage_dir / "attachments"
        staged_att_dir.mkdir(parents=True, exist_ok=True)

        # Paso 1: Extraer y verificar TODO en ubicacion temporal antes de tocar datos activos
        with zipfile.ZipFile(zip_path, "r") as zf:
            staged_db.write_bytes(zf.read(str(manifest["database"]["arcname"])))
            if _sha256_file(staged_db) != str(manifest["database"]["sha256"]):
                raise PersistenceError(
                    "Hash SHA-256 inconsistente al preparar la base de datos temporal."
                )
            verify_sqlite_integrity(staged_db)

            for att in manifest.get("managed_attachments", []):
                rel = str(att["relative_path"])
                dest = (staged_att_dir / rel).resolve()
                if not dest.is_relative_to(staged_att_dir.resolve()):
                    raise PersistenceError(f"Ruta de adjunto inválida al restaurar: {rel!r}")
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(zf.read(str(att["arcname"])))
                if _sha256_file(dest) != str(att["sha256"]):
                    raise PersistenceError(
                        f"Hash SHA-256 inconsistente al preparar el adjunto temporal '{rel}'."
                    )

            staged_cfg: Path | None = None
            cfg_meta = manifest.get("config")
            if target_config_path is not None and isinstance(cfg_meta, dict):
                staged_cfg = stage_dir / "nexora_config.json"
                staged_cfg.write_bytes(zf.read(str(cfg_meta["arcname"])))
                if _sha256_file(staged_cfg) != str(cfg_meta["sha256"]):
                    raise PersistenceError(
                        "Hash SHA-256 inconsistente al preparar configuración temporal."
                    )

        # Paso 2: Crear copia persistente de recuperacion del estado actual ANTES de mutar nada
        had_prev_db = target_db_path.exists()
        had_prev_att = att_root.exists()
        had_prev_cfg = bool(target_config_path is not None and target_config_path.exists())

        recovery_root.mkdir(parents=True, exist_ok=True)
        recovery_created = True
        recovery_db = recovery_root / "prev_nexora.db"
        recovery_att_copy = recovery_root / "prev_attachments"
        recovery_cfg = recovery_root / "prev_nexora_config.json"

        try:
            if had_prev_db:
                backup_sqlite_database(target_db_path, recovery_db)
            if had_prev_att:
                shutil.copytree(att_root, recovery_att_copy)
            if had_prev_cfg and target_config_path is not None:
                shutil.copy2(target_config_path, recovery_cfg)
            (recovery_root / "recovery_info.json").write_text(
                json.dumps(
                    {
                        "created_at_utc": datetime.now(UTC).isoformat(),
                        "had_prev_db": had_prev_db,
                        "had_prev_att": had_prev_att,
                        "had_prev_cfg": had_prev_cfg,
                        "target_db": str(target_db_path),
                        "target_attachments": str(att_root),
                        "target_config": str(target_config_path) if target_config_path else None,
                    },
                    indent=2,
                ),
                encoding="utf-8",
            )
        except Exception:
            shutil.rmtree(recovery_root, ignore_errors=True)
            raise

        # Paso 3 y 4: Reemplazos atomicos/coordinados + verificacion final + rollback seguro
        db_swap_started = False
        att_swap_started = False
        cfg_swap_started = False
        try:
            # 3a. Reemplazar BD SQLite (flag ANTES de ejecutar; reemplazo atomico interno)
            db_swap_started = True
            restore_sqlite_backup(staged_db, target_db_path)

            # 3b. Reemplazar adjuntos gestionados (flag ANTES de mover/copiar)
            att_swap_started = True
            if had_prev_att and att_root.exists():
                shutil.move(str(att_root), str(att_old_slot))
            shutil.copytree(staged_att_dir, att_root)

            # 3c. Reemplazar configuracion de forma atomica (flag ANTES de reemplazar)
            if staged_cfg is not None and target_config_path is not None:
                cfg_swap_started = True
                _atomic_write_file_from_src(staged_cfg, target_config_path)

            # 4. Comprobar integridad final antes de confirmar exito
            verify_sqlite_integrity(target_db_path)
            if _sha256_file(target_db_path) != str(manifest["database"]["sha256"]):
                raise PersistenceError(
                    "Verificación post-restauración fallida: el SHA-256 de la BD restaurada no coincide."
                )
            for att in manifest.get("managed_attachments", []):
                restored_file = (att_root / str(att["relative_path"])).resolve()
                if not restored_file.exists() or _sha256_file(restored_file) != str(att["sha256"]):
                    raise PersistenceError(
                        f"Verificación post-restauración fallida en adjunto '{att['relative_path']}'."
                    )
            if (
                staged_cfg is not None
                and target_config_path is not None
                and isinstance(cfg_meta, dict)
                and (
                    not target_config_path.exists()
                    or _sha256_file(target_config_path) != str(cfg_meta["sha256"])
                )
            ):
                raise PersistenceError(
                    "Verificación post-restauración fallida en 'nexora_config.json'."
                )
            restore_succeeded = True
        except Exception as orig_exc:
            # Paso 5: Rollback coordinado; si falla el rollback, NO borrar recovery_root
            try:
                if db_swap_started:
                    if had_prev_db and recovery_db.exists():
                        restore_sqlite_backup(recovery_db, target_db_path)
                        verify_sqlite_integrity(target_db_path)
                    elif target_db_path.exists():
                        target_db_path.unlink(missing_ok=True)
                        for suffix in ("-wal", "-shm"):
                            Path(f"{target_db_path}{suffix}").unlink(missing_ok=True)

                if att_swap_started:
                    if att_root.exists():
                        shutil.rmtree(att_root)
                    if had_prev_att:
                        if att_old_slot.exists():
                            shutil.move(str(att_old_slot), str(att_root))
                        elif recovery_att_copy.exists():
                            shutil.copytree(recovery_att_copy, att_root)
                        else:
                            raise PersistenceError(
                                "No se encontró ninguna copia de recuperación para los adjuntos originales."
                            )

                if cfg_swap_started and target_config_path is not None:
                    if had_prev_cfg and recovery_cfg.exists():
                        _atomic_write_file_from_src(recovery_cfg, target_config_path)
                    elif target_config_path.exists():
                        target_config_path.unlink(missing_ok=True)

                rollback_succeeded = True
            except Exception as rb_exc:
                raise BackupRollbackError(
                    f"La restauración falló ({orig_exc}) y el rollback automático tampoco pudo "
                    f"completarse ({rb_exc}). Se preservó la copia completa de recuperación en: "
                    f"{recovery_root}",
                    recovery_dir=recovery_root,
                ) from orig_exc
            raise
        finally:
            if restore_succeeded or rollback_succeeded:
                if att_old_slot.exists():
                    shutil.rmtree(att_old_slot, ignore_errors=True)
                if recovery_created and recovery_root.exists():
                    shutil.rmtree(recovery_root, ignore_errors=True)

    return manifest
