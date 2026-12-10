# NEXORA — *Everything in sync.*

Aplicación de escritorio en Python (`PySide6 6.12.1` + `Qt Quick/QML`) orientada a la organización integral del tiempo académico y personal bajo arquitectura limpia en 4 capas (`Presentation`, `Application`, `Domain`, `Infrastructure`).

## Requisitos previos

- **Python 3.15.2** (CPython estándar de 64 bits con GIL habilitado; **no** la variante free-threaded `3.15t`).
- Windows 10/11 x64.

## Preparación del entorno

### Instalación estándar (desarrollo)

```powershell
py -3.15 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install --only-binary=:all: -r requirements-dev.txt
.\.venv\Scripts\python.exe -m pip install --no-deps --no-build-isolation -e .
```

### Instalación reproducible bloqueada con hashes (CI / distribución)

```powershell
.\.venv\Scripts\python.exe -m pip install --only-binary=:all: --require-hashes -r requirements.lock
```

Para regenerar `requirements.lock` tras una actualización controlada de `requirements.txt`:

```powershell
.\.venv\Scripts\pip-compile.exe --generate-hashes requirements.txt -o requirements.lock
```

### OCR de respaldo opcional (PDFs escaneados)

Los reportes oficiales de Academusoft 4.0 contienen capa vectorial nativa y se procesan directamente con `pdfplumber` sin dependencias adicionales. Para PDFs escaneados sin capa de texto, NEXORA ofrece respaldo opcional vía `PyTesseractOcrAdapter`:

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-ocr.txt
```

Requiere además el binario **Tesseract OCR** con paquete de idioma español (`spa`) disponible en el `PATH` del sistema. Si `pytesseract` o `tesseract` no están instalados, la aplicación **no falla**: emite la advertencia `SCANNED_PDF_NO_OCR` informando cómo habilitar el respaldo OCR.

## Ejecución

```powershell
.\.venv\Scripts\python.exe -m nexora.main
```

## Pruebas, cobertura y calidad

```powershell
.\.venv\Scripts\python.exe -m pytest --cov=nexora --cov-report=term-missing
.\.venv\Scripts\python.exe -m ruff check src tests
.\.venv\Scripts\python.exe -m mypy src/nexora
.\.venv\Scripts\python.exe -m pip check
```

## Licencias de terceros y cumplimiento legal

NEXORA evita dependencias copyleft fuertes/AGPL (como `PyQt6` o `PyMuPDF`). El detalle completo de obligaciones y dependencias transitivas se mantiene en [docs/THIRD_PARTY_LICENSES.md](docs/THIRD_PARTY_LICENSES.md).

| Componente / Paquete | Versión | Licencia | Obligaciones clave |
|---|---|---|---|
| **PySide6** (`Essentials`, `Addons`, `shiboken6`) | `6.12.1` | **LGPL-3.0-only** | Mantener **enlace dinámico** de DLLs Qt (modo `onedir`), incluir aviso y texto LGPLv3 y permitir reemplazo de binarios Qt por el usuario. |
| **SQLAlchemy** / **Alembic** | `2.1.10` / `1.20.1` | MIT | Conservar avisos de copyright MIT. |
| **Pydantic** / **platformdirs** / **keyring** | `2.14.4` / `4.14.9` / `25.7.0` | MIT | Conservar avisos de copyright MIT. |
| **pdfplumber** / **RapidFuzz** / **highspy (HiGHS)** | `0.11.11` / `3.14.7` / `1.16.1` | MIT | Conservar avisos de copyright MIT. |
| **pypdfium2** (incl. PDFium) | `5.15.2` | Apache-2.0 / BSD-3-Clause | Incluir avisos Apache-2.0 / BSD-3-Clause. |
| **Pillow** | `13.0.0` | MIT-CMU (HPND) | Conservar aviso de licencia Pillow. |
| **ReportLab** / **icalendar** / **httpx** | `5.1.3` / `7.3.2` / `0.29.0` | BSD-3-Clause / BSD-2-Clause | Conservar avisos de copyright BSD. |
| **Google API / Auth / GenAI** / **openai** / **tzdata** | Varias (ver `requirements.txt`) | Apache-2.0 | Incluir texto Apache-2.0 y avisos `NOTICE`. |
| **Space Grotesk**, **Inter**, **JetBrains Mono** | Static TTF (`resources/fonts/`) | **SIL OFL 1.1** | Conservar archivos `*-OFL.txt` incluidos en el paquete; no vender las fuentes de forma aislada. |
| **SQLite 3** | Integrada en Python | Dominio público | Sin restricciones. |

## Documentación del proyecto

- Presentación ejecutiva: [PRESENTACION_NEXORA.md](PRESENTACION_NEXORA.md)
- Plan Maestro de Implementación: [PLAN_IMPLEMENTACION_NEXORA.md](PLAN_IMPLEMENTACION_NEXORA.md)
- Plan de Auditorías: [NEXORA_Plan_de_Auditorias.md](NEXORA_Plan_de_Auditorias.md)
- Matriz de licencias de terceros: [docs/THIRD_PARTY_LICENSES.md](docs/THIRD_PARTY_LICENSES.md)
