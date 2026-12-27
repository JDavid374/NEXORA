# NEXORA Desktop — Windows (Python 3.15 + PySide6 / QML)

Aplicación de escritorio **offline-first** de NEXORA (`v1.3.2` · Fases 0–7 completadas y auditadas, lista para Fase 8 de empaquetado e instalador).

Para la visión general del monorepo y el plan del port móvil, consulta el [README raíz](../README.md), [PLAN_IMPLEMENTACION_NEXORA.md](../PLAN_IMPLEMENTACION_NEXORA.md) y [BACKUP_AND_SCHEMA_CONTRACT.md](../shared/contracts/BACKUP_AND_SCHEMA_CONTRACT.md).

---

## Stack tecnológico

| Categoría | Tecnologías y librerías |
|---|---|
| **Lenguaje y Runtime** | Python `3.15.2` (CPython 64-bit, GIL habilitado) |
| **Interfaz Gráfica** | `PySide6 6.12.1` (`Qt Quick` / `QML`) |
| **Persistencia y Migraciones** | `SQLite 3` (modo WAL + `foreign_keys=ON`), `SQLAlchemy 2.1.10`, `Alembic 1.20.1` (`0001`–`0016`), `Pydantic 2.14.4` |
| **Optimización (Horarios)** | `highspy 1.16.1` (solver MILP HiGHS) |
| **PDF, OCR y Exportación** | `pdfplumber 0.11.11`, `pypdfium2 5.15.2`, `Pillow 13.0.0`, `ReportLab 5.1.3`, `RapidFuzz 3.14.7` |
| **Calendario, Sync y Recurrencias** | `icalendar 7.3.2`, `python-dateutil 4.0.0`, `tzdata 2026.6`, `httpx 0.29.0` (suscripciones HTTPS/`.ics` con `ETag`/`304`, protección anti-SSRF/DNS-rebinding y exportación RFC 5545; **sin OAuth**) |
| **Intelligence, IA Opcional y Seguridad** | `httpx 0.29.0`, `keyring 25.7.0` (Windows Credential Manager / DPAPI), sidecar local opcional `llama.cpp` (`Qwen 2.5 GGUF`) y adaptador OpenAI-compatible (Google Gemini, OpenAI, Groq, OpenRouter, Custom) |
| **Calidad, Tipado y Pruebas** | `pytest 9.2.0`, `pytest-qt 4.5.0`, `pytest-cov 7.1.0`, `respx 0.23.1`, `ruff 0.17.6`, `mypy 2.4.1` |

---

## Arquitectura en 4 capas (`desktop/src/nexora/`)

- `domain/` — Entidades, enumeraciones y reglas puras de negocio (ciclo de vida, expansión RRULE, disponibilidad, carga diaria en 6 niveles, motor de recomendaciones de 8 reglas y validación anti-SSRF/idempotencia de Sync).
- `application/` — Casos de uso, DTOs, puertos y registro aislado de herramientas de AssisGo (`AssisGoToolRegistry`).
- `infrastructure/` — Persistencia SQLite/SQLAlchemy, migraciones Alembic (`0001`–`0016`), respaldo integral `.zip` verificable, importación/exportación ICS RFC 5545, cliente HTTP anti-SSRF, PDF/OCR, `keyring` Zero-Leak, recordatorios locales offline, sidecar local `llama.cpp` y adaptador HTTP OpenAI-compatible.
- `presentation/` — ViewModels (`PySide6`), vistas `QML`, bandeja del sistema (`SystemTrayController`), temas reactivos y recursos gráficos/tipográficos.

---

## Requisitos previos e instalación

- **Python 3.15.2** (CPython estándar de 64 bits con GIL habilitado; **no** la variante `3.15t`).
- **Windows 10/11 x64**.

### Instalación estándar (desde `desktop/`)

```powershell
cd desktop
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

Los reportes oficiales de Academusoft 4.0 contienen capa vectorial nativa y se procesan directamente con `pdfplumber`. Para PDFs escaneados o imágenes sin capa de texto:

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-ocr.txt
```

Requiere **Tesseract OCR** (`spa`/`eng`, autodetectado en `PATH` o rutas estándar de Windows; en Fase 8 se empaquetará de forma portable dentro del instalador).

---

## Ejecución y pruebas

```powershell
# Ejecutar aplicación (desde desktop/)
.\.venv\Scripts\python.exe -m nexora.main

# Suite completa, cobertura y calidad estática
.\.venv\Scripts\python.exe -m pytest --cov=nexora --cov-report=term-missing
.\.venv\Scripts\ruff.exe check src tests
.\.venv\Scripts\mypy.exe src/nexora
.\.venv\Scripts\python.exe -m compileall -q src tests
.\.venv\Scripts\pip.exe check
```

> **Releases independientes:** a partir de Fase 8, las versiones distribuibles de escritorio se publicarán bajo tags **`desktop-vX.Y.Z`** (ej. `desktop-v1.4.0`), de forma independiente a los releases móviles (`mobile-vX.Y.Z`).
