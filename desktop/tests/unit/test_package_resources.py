"""Pruebas de recursos embebidos (fuentes TTF, licencias OFL, QML, PNG) y configuracion del paquete."""

from __future__ import annotations

import shutil
import tomllib
from pathlib import Path

import pytest

from nexora.bootstrap import REQUIRED_FONT_FAMILIES, load_embedded_fonts
from nexora.domain.exceptions.errors import ConfigurationError
from nexora.infrastructure.configuration.paths import resolve_app_paths


def test_required_font_files_and_licenses_exist_in_resources() -> None:
    paths = resolve_app_paths()
    fonts_dir = paths.fonts_dir
    assert fonts_dir.exists()

    ttf_names = {p.name for p in fonts_dir.glob("*.ttf")}
    expected_ttfs = {
        "SpaceGrotesk-Regular.ttf",
        "SpaceGrotesk-Medium.ttf",
        "SpaceGrotesk-SemiBold.ttf",
        "SpaceGrotesk-Bold.ttf",
        "Inter-Regular.ttf",
        "Inter-Medium.ttf",
        "Inter-SemiBold.ttf",
        "Inter-Bold.ttf",
        "JetBrainsMono-Regular.ttf",
        "JetBrainsMono-Medium.ttf",
        "JetBrainsMono-Bold.ttf",
    }
    missing_ttfs = expected_ttfs - ttf_names
    assert missing_ttfs == set(), f"Faltan archivos TTF obligatorios: {missing_ttfs}"

    ofl_names = {p.name for p in fonts_dir.glob("*-OFL.txt")}
    assert {"SpaceGrotesk-OFL.txt", "Inter-OFL.txt", "JetBrainsMono-OFL.txt"} <= ofl_names


def test_load_embedded_fonts_detects_missing_families(qapp: object, tmp_path: Path) -> None:
    empty_dir = tmp_path / "empty_fonts"
    empty_dir.mkdir()
    with pytest.raises(ConfigurationError) as exc_info:
        load_embedded_fonts(empty_dir, strict=True)
    assert exc_info.value.code == "MISSING_FONTS"

    # Copiar solo 2 de las 3 familias y verificar que detecta la familia faltante
    partial_dir = tmp_path / "partial_fonts"
    partial_dir.mkdir()
    src_fonts = resolve_app_paths().fonts_dir
    for ttf in src_fonts.glob("Inter-*.ttf"):
        shutil.copy2(ttf, partial_dir / ttf.name)
    for ttf in src_fonts.glob("SpaceGrotesk-*.ttf"):
        shutil.copy2(ttf, partial_dir / ttf.name)

    with pytest.raises(ConfigurationError) as exc_info2:
        load_embedded_fonts(partial_dir, strict=True)
    assert "JetBrains Mono" in str(exc_info2.value)


def test_pyproject_package_data_covers_all_qml_branding_fonts_and_migrations() -> None:
    repo_root = Path(__file__).resolve().parents[2]
    pyproject = tomllib.loads((repo_root / "pyproject.toml").read_text(encoding="utf-8"))
    patterns = pyproject["tool"]["setuptools"]["package-data"]["nexora"]

    pkg_root = repo_root / "src" / "nexora"
    matched: set[Path] = set()
    for pat in patterns:
        matched.update(p.resolve() for p in pkg_root.glob(pat) if p.is_file())

    required_files = [
        *pkg_root.glob("presentation/qml/**/*.qml"),
        *pkg_root.glob("presentation/qml/**/qmldir"),
        *pkg_root.glob("resources/branding/*.png"),
        *pkg_root.glob("resources/fonts/*.ttf"),
        *pkg_root.glob("resources/fonts/*-OFL.txt"),
        *pkg_root.glob("infrastructure/persistence/migrations/*.mako"),
        *pkg_root.glob("infrastructure/persistence/migrations/*.py"),
        *pkg_root.glob("infrastructure/persistence/migrations/versions/*.py"),
    ]
    assert len(required_files) > 0
    missing = [str(f.relative_to(pkg_root)) for f in required_files if f.resolve() not in matched]
    assert missing == [], f"Archivos de recursos no cubiertos por package-data: {missing}"


def test_required_font_families_constant_matches_plan() -> None:
    assert set(REQUIRED_FONT_FAMILIES) == {"Space Grotesk", "Inter", "JetBrains Mono"}
