"""Genera THIRD_PARTY_LICENSES.txt para cumplimiento LGPL-3.0, Apache-2.0, MIT, BSD y OFL-1.1."""

from __future__ import annotations

from pathlib import Path

PACKAGING_DIR = Path(__file__).resolve().parent
REPO_ROOT = PACKAGING_DIR.parents[1]
OUTPUT_FILE = PACKAGING_DIR / "THIRD_PARTY_LICENSES.txt"

ENTRIES: list[tuple[str, str, str]] = [
    (
        "PySide6 (Qt Essentials / Addons / shiboken6)",
        "LGPL-3.0-only",
        "Enlace dinámico de DLLs Qt (modo onedir). El usuario puede reemplazar los binarios Qt conforme a LGPLv3.",
    ),
    ("Tesseract OCR (portable, spa/eng)", "Apache-2.0", "Incluye binario portable tesseract.exe, DLLs necesarias y modelos spa/eng."),
    ("SQLAlchemy / Alembic / Pydantic / platformdirs / keyring / pdfplumber / RapidFuzz / highspy (HiGHS)", "MIT", "Se conservan avisos de copyright MIT."),
    ("pypdfium2 (PDFium)", "Apache-2.0 / BSD-3-Clause", "Se conservan avisos Apache-2.0 y BSD-3-Clause."),
    ("Pillow", "MIT-CMU (HPND)", "Se conserva aviso de licencia Pillow."),
    ("ReportLab / icalendar / httpx / python-dateutil", "BSD-3-Clause / BSD-2-Clause", "Se conservan avisos BSD."),
    ("tzdata", "Apache-2.0", "Se conserva aviso Apache-2.0."),
    ("Fuentes Space Grotesk, Inter y JetBrains Mono", "SIL OFL 1.1", "Se incluyen archivos *-OFL.txt dentro de nexora/resources/fonts/."),
    ("SQLite 3", "Dominio público", "Sin restricciones."),
]


def main() -> None:
    lines = [
        "NEXORA Desktop — Avisos y Licencias de Terceros",
        "=" * 60,
        "",
        "Este paquete cumple las obligaciones de LGPL-3.0-only, Apache-2.0, MIT, BSD y SIL OFL 1.1.",
        "Para el detalle completo de dependencias transitivas consulte docs/THIRD_PARTY_LICENSES.md.",
        "",
    ]
    for name, lic, note in ENTRIES:
        lines.append(f"- {name} [{lic}]")
        lines.append(f"  {note}")
    lines.append("")

    docs_lic = REPO_ROOT / "docs" / "THIRD_PARTY_LICENSES.md"
    if docs_lic.is_file():
        lines.append("-" * 60)
        lines.append("")
        lines.append(docs_lic.read_text(encoding="utf-8"))

    OUTPUT_FILE.write_text("\n".join(lines), encoding="utf-8")
    print(f"Generado: {OUTPUT_FILE}")


if __name__ == "__main__":
    main()
