<p align="center">
  <img src="src/nexora/resources/branding/Logotipo%20NEXORA.png" alt="NEXORA Logo" width="220" />
</p>

<h1 align="center">NEXORA — <em>Everything in sync.</em></h1>

<p align="center">
  <a href="https://github.com/JDavid374/NEXORA"><img src="https://img.shields.io/badge/GitHub-JDavid374%2FNEXORA-181717?style=for-the-badge&logo=github" alt="GitHub Repository" /></a>
  <a href="src/nexora"><img src="https://img.shields.io/badge/Versión-v1.1%20(src%2Fnexora)-2563EB?style=for-the-badge&logo=python&logoColor=white" alt="Version v1.1" /></a>
  <a href="https://www.python.org/"><img src="https://img.shields.io/badge/Python-3.15.2-3776AB?style=for-the-badge&logo=python&logoColor=white" alt="Python 3.15.2" /></a>
  <a href="https://doc.qt.io/qtforpython-6/"><img src="https://img.shields.io/badge/UI-PySide6%20%2F%20QML%206.12.1-41CD52?style=for-the-badge&logo=qt&logoColor=white" alt="PySide6 6.12.1" /></a>
  <a href="https://www.sqlite.org/"><img src="https://img.shields.io/badge/DB-SQLite%20WAL%20%2B%20SQLAlchemy%202.1-003B57?style=for-the-badge&logo=sqlite&logoColor=white" alt="SQLite WAL" /></a>
  <a href="https://www.microsoft.com/windows"><img src="https://img.shields.io/badge/OS-Windows%2010%2F11%20x64-0078D6?style=for-the-badge&logo=windows&logoColor=white" alt="Platform Windows" /></a>
</p>

<p align="center">
  Aplicación de escritorio <strong>offline-first</strong> orientada a la organización integral del tiempo académico y personal: importación de horarios PDF de Academusoft, generación de horarios sin cruces mediante optimización MILP, calendario con soporte ICS/RRULE, gestión de tareas SIGA con planes por jornadas, analítica de productividad, simulador <em>What-If</em> e integración opcional de IA desacoplada (local o en la nube).
</p>

---

## Stack tecnológico

| Categoría | Tecnologías y librerías |
|---|---|
| **Lenguaje y Runtime** | Python `3.15.2` (CPython 64-bit, GIL habilitado) |
| **Interfaz Gráfica** | `PySide6 6.12.1` (`Qt Quick` / `QML`) |
| **Persistencia y Migraciones** | `SQLite 3` (modo WAL + `foreign_keys=ON`), `SQLAlchemy 2.1.10`, `Alembic 1.20.1`, `Pydantic 2.14.4` |
| **Optimización (Horarios)** | `highspy 1.16.1` (solver MILP HiGHS) |
| **PDF, OCR y Exportación** | `pdfplumber 0.11.11`, `pypdfium2 5.15.2`, `Pillow 13.0.0`, `ReportLab 5.1.3`, `RapidFuzz 3.14.7` |
| **Calendario y Recurrencias** | `icalendar 7.3.2`, `python-dateutil 4.0.0`, `tzdata 2026.6` |
| **Intelligence, IA Opcional y Seguridad** | `httpx 0.29.0`, `keyring 25.7.0` (Windows Credential Manager / DPAPI), sidecar local opcional `llama.cpp` (`Qwen 2.5 GGUF`) y adaptador OpenAI-compatible (Google Gemini, OpenAI, Groq, OpenRouter, Custom) |
| **Calidad, Tipado y Pruebas** | `pytest 9.2.0`, `pytest-qt 4.5.0`, `pytest-cov 7.1.0`, `respx 0.23.1`, `ruff 0.17.6`, `mypy 2.4.1` |

---

## Arquitectura del proyecto

NEXORA sigue una **arquitectura limpia en 4 capas** dentro de [`src/nexora`](src/nexora):

- `domain/` — Entidades, enumeraciones y reglas puras de negocio (ciclo de vida, expansión RRULE, motor de recomendaciones de 8 reglas).
- `application/` — Casos de uso, DTOs y puertos de entrada/salida (Planner, Calendario, Tasks, Intelligence y What-If).
- `infrastructure/` — Persistencia SQLite/SQLAlchemy, migraciones Alembic, importación ICS, PDF/OCR, respaldos ZIP, `keyring` seguro, sidecar local `llama.cpp` y adaptador HTTP OpenAI-compatible.
- `presentation/` — ViewModels (`PySide6`), vistas `QML`, temas reactivos y recursos gráficos/tipográficos.

---

## Módulos implementados (v1.1 · Fases 0–5)

- **Dashboard:** Resumen real de carga semanal, agenda del día, próximas entregas, actividades por estado y recomendación destacada de Intelligence.
- **Planner & Calendario:** Ingesta de ofertas PDF de Academusoft e importación de horarios PDF, motor de coincidencias históricas, generador óptimo sin cruces (`HiGHS MILP`), editor manual versionado, exportación PDF corporativa y calendario unificado con soporte `.ics` / `RRULE` y excepciones.
- **Tasks (SIGA):** Actividades con adjuntos gestionados, extracción offline de documentos, planes de desarrollo versionados por etapas/jornadas, reorganización en 12 pasos sin pérdida de progreso ni historial, exportación PDF y soporte opcional de estimación/estructuración asistida por IA (horarios siempre calculados de forma determinista).
- **Intelligence (Fase 5):**
  - **Recomendaciones proactivas (8 reglas deterministas 100% offline)** persistidas en SQLite (`entregas_proximas`, `acumulacion_critica`, `jornadas_atrasadas`, `sobrecarga_diaria`, `bloques_libres`, `sin_plan`, `conflictos_horario`, `reorganizar_plan`).
  - **Analítica real de productividad** (horas de clase, estudio planificado vs. real, cumplimiento de sesiones y avance por asignatura).
  - **Simulador *What-If* en memoria** para probar cambios de grupo, nuevas fechas de entrega o actividades hipotéticas con **0 mutaciones en BD** hasta aprobación explícita.
  - **IA desacoplada en 3 modos exclusivos** (*Configuración → Inteligencia Artificial*): **Desactivada (100% offline)** por defecto, **IA Local en 1 clic** (`llama-server.exe` + `Qwen 2.5 GGUF` con auto-apagado por inactividad) o **IA en la Nube** (Google Gemini, OpenAI, Groq, OpenRouter con verificación 0-token, selector de modelos, System Prompt personalizable y presupuesto mensual en `TokenBudgetGuard`).

---

## Requisitos previos

- **Python 3.15.2** (CPython estándar de 64 bits con GIL habilitado; **no** la variante free-threaded `3.15t`).
- **Windows 10/11 x64**.

---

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

---

## Ejecución

```powershell
.\.venv\Scripts\python.exe -m nexora.main
```

---

## Pruebas, cobertura y calidad

```powershell
.\.venv\Scripts\python.exe -m pytest --cov=nexora --cov-report=term-missing
.\.venv\Scripts\python.exe -m ruff check src tests
.\.venv\Scripts\python.exe -m mypy src/nexora
.\.venv\Scripts\python.exe -m pip check
```

---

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

---

## Documentación del proyecto

- Presentación ejecutiva: [PRESENTACION_NEXORA.md](PRESENTACION_NEXORA.md)
- Plan Maestro de Implementación: [PLAN_IMPLEMENTACION_NEXORA.md](PLAN_IMPLEMENTACION_NEXORA.md)
- Plan de Auditorías: [NEXORA_Plan_de_Auditorias.md](NEXORA_Plan_de_Auditorias.md)
- Matriz de licencias de terceros: [docs/THIRD_PARTY_LICENSES.md](docs/THIRD_PARTY_LICENSES.md)
