"""Verifica fronteras estrictas de Arquitectura Limpia en Domain y Application."""

from __future__ import annotations

import ast
from pathlib import Path

FORBIDDEN_DOMAIN_ROOTS = frozenset({"PySide6", "sqlalchemy", "alembic", "keyring", "reportlab", "highspy"})
FORBIDDEN_APPLICATION_PREFIXES = (
    "nexora.infrastructure",
    "nexora.presentation",
    "PySide6",
    "sqlalchemy",
    "alembic",
    "reportlab",
    "highspy",
)


def _iter_imported_modules(py_file: Path) -> list[str]:
    tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
    mods: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                mods.append(alias.name)
        elif isinstance(node, ast.ImportFrom) and node.module:
            mods.append(node.module)
    return mods


def test_domain_has_zero_framework_or_orm_imports() -> None:
    domain_root = Path(__file__).resolve().parents[2] / "src" / "nexora" / "domain"
    assert domain_root.exists()

    violations: list[str] = []
    for py_file in domain_root.rglob("*.py"):
        for mod in _iter_imported_modules(py_file):
            root = mod.split(".")[0]
            if root in FORBIDDEN_DOMAIN_ROOTS or mod.startswith(
                ("nexora.infrastructure", "nexora.application", "nexora.presentation")
            ):
                violations.append(f"{py_file}: {mod}")

    assert violations == [], f"Imports prohibidos en domain/: {violations}"


def test_application_has_zero_infrastructure_or_presentation_imports() -> None:
    app_root = Path(__file__).resolve().parents[2] / "src" / "nexora" / "application"
    assert app_root.exists()

    violations: list[str] = []
    for py_file in app_root.rglob("*.py"):
        for mod in _iter_imported_modules(py_file):
            if any(mod == p or mod.startswith(f"{p}.") for p in FORBIDDEN_APPLICATION_PREFIXES):
                violations.append(f"{py_file}: {mod}")

    assert violations == [], f"Imports prohibidos en application/: {violations}"


def test_infrastructure_has_zero_presentation_imports() -> None:
    """Garantiza que Infrastructure nunca dependa de Presentation (AUD4-F03)."""
    infra_root = Path(__file__).resolve().parents[2] / "src" / "nexora" / "infrastructure"
    assert infra_root.exists()

    violations: list[str] = []
    for py_file in infra_root.rglob("*.py"):
        for mod in _iter_imported_modules(py_file):
            if mod == "nexora.presentation" or mod.startswith("nexora.presentation."):
                violations.append(f"{py_file}: {mod}")

    assert violations == [], f"Imports prohibidos en infrastructure/: {violations}"
