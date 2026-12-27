"""Pruebas de integracion para la modalidad desarrollador efimera (--dev-ephemeral)."""

from __future__ import annotations

from pathlib import Path

import pytest
from sqlalchemy import select

from nexora.bootstrap import build_app_container
from nexora.domain.enums.domain_enums import ThemeMode
from nexora.infrastructure.persistence.database.orm_models import PeriodoAcademicoORM
from nexora.infrastructure.security.keyring_store import InMemoryCredentialStore
from nexora.main import parse_cli_args


def test_parse_cli_args_dev_flags_and_qt_passthrough() -> None:
    args, qt_argv = parse_cli_args(["nexora", "-platform", "offscreen"])
    assert args.dev_ephemeral is False
    assert args.dev_copy_data is False
    assert qt_argv == ["nexora", "-platform", "offscreen"]

    args_eph, qt_argv_eph = parse_cli_args(
        ["nexora", "--dev-ephemeral", "-platform", "offscreen"]
    )
    assert args_eph.dev_ephemeral is True
    assert args_eph.dev_copy_data is False
    assert qt_argv_eph == ["nexora", "-platform", "offscreen"]

    args_alias, _ = parse_cli_args(["nexora", "--dev-sandbox", "--dev-copy-data"])
    assert args_alias.dev_ephemeral is True
    assert args_alias.dev_copy_data is True

    with pytest.raises(SystemExit) as exc_info:
        parse_cli_args(["nexora", "--dev-copy-data"])
    assert exc_info.value.code == 2


def test_ephemeral_container_isolates_persistence_and_cleans_up_on_shutdown(
    tmp_path: Path,
) -> None:
    real_cfg = tmp_path / "real_config"
    real_data = tmp_path / "real_data"

    container = build_app_container(
        config_dir_override=real_cfg,
        data_dir_override=real_data,
        ephemeral=True,
    )
    ephemeral_root = container.ephemeral_root
    assert ephemeral_root is not None
    assert ephemeral_root.exists()
    assert container.is_ephemeral is True
    assert isinstance(container.credential_store, InMemoryCredentialStore)
    assert container.shell_vm.devEphemeral is True
    assert "[DEV · SIN PERSISTENCIA]" in container.shell_vm.windowTitle

    # No se debe crear nada en los directorios reales
    assert not real_cfg.exists()
    assert not real_data.exists()

    # Operaciones de escritura funcionan normalmente en memoria/sandbox durante la sesion
    with container.create_uow() as uow:
        uow.session.add(
            PeriodoAcademicoORM(
                codigo="2099-1",
                anio=2099,
                semestre=1,
                programa="INGENIERIA DE SISTEMAS",
                pensum="2020",
            )
        )
        uow.commit()

    container.credential_store.set_secret("test_key", "super_secret")
    assert container.credential_store.get_secret("test_key") == "super_secret"

    container.config.appearance.theme = ThemeMode.DARK
    container.config_manager.save(container.config)

    # Al cerrar, se hace checkpoint/dispose, se cierran logs y se borra el sandbox
    assert container.shutdown() is True
    assert not ephemeral_root.exists()
    assert not real_cfg.exists()
    assert not real_data.exists()


def test_ephemeral_copy_existing_clones_readonly_without_mutating_real_db(
    tmp_path: Path,
) -> None:
    real_cfg = tmp_path / "real_config"
    real_data = tmp_path / "real_data"

    # 1. Crear estado "real" persistido
    real_container = build_app_container(
        config_dir_override=real_cfg,
        data_dir_override=real_data,
        ephemeral=False,
    )
    real_container.config.appearance.theme = ThemeMode.LIGHT
    real_container.config_manager.save(real_container.config)
    with real_container.create_uow() as uow:
        uow.session.add(
            PeriodoAcademicoORM(
                codigo="2026-2",
                anio=2026,
                semestre=2,
                programa="INGENIERIA DE SISTEMAS",
                pensum="2020",
            )
        )
        uow.commit()
    assert real_container.shutdown() is True

    # 2. Abrir en modo desarrollador efimero clonando datos reales
    dev_container = build_app_container(
        config_dir_override=real_cfg,
        data_dir_override=real_data,
        ephemeral=True,
        ephemeral_copy_existing=True,
    )
    ephemeral_root = dev_container.ephemeral_root
    assert ephemeral_root is not None

    # Debe ver la configuracion y BD reales clonadas
    assert dev_container.config.appearance.theme == ThemeMode.LIGHT
    with dev_container.create_uow() as uow:
        codigos = list(uow.session.scalars(select(PeriodoAcademicoORM.codigo)).all())
        assert codigos == ["2026-2"]
        # Mutar libremente en la sesion efimera
        uow.session.add(
            PeriodoAcademicoORM(
                codigo="2099-9",
                anio=2099,
                semestre=2,
                programa="INGENIERIA DE SISTEMAS",
                pensum="2020",
            )
        )
        uow.commit()

    dev_container.config.appearance.theme = ThemeMode.DARK
    dev_container.config_manager.save(dev_container.config)

    assert dev_container.shutdown() is True
    assert not ephemeral_root.exists()

    # 3. Verificar que la persistencia real quedo intacta
    verify_container = build_app_container(
        config_dir_override=real_cfg,
        data_dir_override=real_data,
        ephemeral=False,
    )
    try:
        assert verify_container.config.appearance.theme == ThemeMode.LIGHT
        with verify_container.create_uow() as uow:
            codigos_reales = list(uow.session.scalars(select(PeriodoAcademicoORM.codigo)).all())
            assert codigos_reales == ["2026-2"]
    finally:
        assert verify_container.shutdown() is True
