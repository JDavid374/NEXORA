<p align="center">
  <img src="../shared/branding/Logotipo%20NEXORA.png" alt="NEXORA Logo" width="220" />
</p>

<h1 align="center">NEXORA Desktop — <em>Everything in sync.</em></h1>

<p align="center">
  <a href="https://github.com/JDavid374/NEXORA"><img src="https://img.shields.io/badge/GitHub-JDavid374%2FNEXORA-181717?style=for-the-badge&logo=github" alt="GitHub Repository" /></a>
  <a href="src/nexora"><img src="https://img.shields.io/badge/Versión-v1.4.6%20(src%2Fnexora)-2563EB?style=for-the-badge&logo=python&logoColor=white" alt="Version v1.4.6" /></a>
  <a href="https://www.python.org/"><img src="https://img.shields.io/badge/Python-3.15.2-3776AB?style=for-the-badge&logo=python&logoColor=white" alt="Python 3.15.2" /></a>
  <a href="https://doc.qt.io/qtforpython-6/"><img src="https://img.shields.io/badge/UI-PySide6%20%2F%20QML%206.12.1-41CD52?style=for-the-badge&logo=qt&logoColor=white" alt="PySide6 6.12.1" /></a>
  <a href="https://www.sqlite.org/"><img src="https://img.shields.io/badge/DB-SQLite%20WAL%20%2B%20SQLAlchemy%202.1-003B57?style=for-the-badge&logo=sqlite&logoColor=white" alt="SQLite WAL" /></a>
  <a href="https://www.microsoft.com/windows"><img src="https://img.shields.io/badge/OS-Windows%2010%2F11%20x64-0078D6?style=for-the-badge&logo=windows&logoColor=white" alt="Platform Windows" /></a>
</p>

<p align="center">
  Aplicación de escritorio <strong>offline-first</strong> de NEXORA (<code>v1.4.6</code> · Fases 0–8 completadas + gestión e información real de almacenamiento, inicio automático silencioso sin parpadeo, Drag & Drop / <code>Ctrl+V</code> en AssisGo, OCR en segundo plano y marcado instantáneo en Tasks). Para la visión general del monorepo y el plan del port móvil, consulta el <a href="../README.md">README raíz</a>, <a href="../PLAN_IMPLEMENTACION_NEXORA.md">PLAN_IMPLEMENTACION_NEXORA.md</a> y <a href="../shared/contracts/BACKUP_AND_SCHEMA_CONTRACT.md">BACKUP_AND_SCHEMA_CONTRACT.md</a>.
</p>

---

## Vista previa

| Modo oscuro | Modo claro |
|---|---|
| ![Dashboard Modo Oscuro](../docs/nexora-desktop-dashboard-dark.png) | ![Dashboard Modo Claro](../docs/nexora-desktop-dashboard-light.png) |

---

## Stack tecnológico

| Categoría | Tecnologías y librerías |
|---|---|
| **Lenguaje y Runtime** | Python `3.15.2` (CPython 64-bit, GIL habilitado) |
| **Interfaz Gráfica** | `PySide6 6.12.1` (`Qt Quick` / `QML`) |
| **Persistencia y Migraciones** | `SQLite 3` (modo WAL + `foreign_keys=ON`), `SQLAlchemy 2.1.10`, `Alembic 1.20.1` (`0001`–`0018`), `Pydantic 2.14.4` |
| **Optimización (Horarios)** | `highspy 1.16.1` (solver MILP HiGHS) |
| **PDF, OCR y Exportación** | `pdfplumber 0.11.11`, `pypdfium2 5.15.2`, `Pillow 13.0.0`, `ReportLab 5.1.3`, `RapidFuzz 3.14.7`, Tesseract OCR portable (Apache 2.0) |
| **Calendario, Sync y Recurrencias** | `icalendar 7.3.2`, `python-dateutil 4.0.0`, `tzdata 2026.6`, `httpx 0.29.0` (suscripciones HTTPS/`.ics` con `ETag`/`304`, protección anti-SSRF/DNS-rebinding, edición/borrado local protegido frente a sync y exportación RFC 5545; **sin OAuth**) |
| **Intelligence, IA Opcional y Seguridad** | `httpx 0.29.0`, `keyring 25.7.0` (Windows Credential Manager / DPAPI), sidecar local opcional `llama.cpp` (`Qwen 2.5 GGUF`) y adaptador OpenAI-compatible (Google Gemini, OpenAI, Groq, OpenRouter, Custom) |
| **Empaquetado y Auto-actualización** | `PyInstaller` (bundle unificado con poda Qt6 + `NEXORA-Setup.exe`), `Inno Setup 6` (payload silencioso), verificador `SHA-256` sobre GitHub Releases (`desktop-v*`) |
| **Calidad, Tipado y Pruebas** | `pytest 9.2.0`, `pytest-qt 4.5.0`, `pytest-cov 7.1.0`, `respx 0.23.1`, `ruff 0.17.6`, `mypy 2.4.1` |

---

## Arquitectura en 4 capas (`desktop/src/nexora/`)

- `domain/` — Entidades, enumeraciones y reglas puras de negocio (ciclo de vida, expansión RRULE, disponibilidad, carga diaria en 6 niveles, motor de recomendaciones de 8 reglas y validación anti-SSRF/idempotencia de Sync).
- `application/` — Casos de uso, DTOs, puertos y registro aislado de herramientas de AssisGo (`AssisGoToolRegistry`).
- `infrastructure/` — Persistencia SQLite/SQLAlchemy, migraciones Alembic (`0001`–`0018`), respaldo integral `.zip` verificable, inspector real de almacenamiento local sin doble conteo, importación/exportación ICS RFC 5545, cliente HTTP anti-SSRF, PDF/OCR portable, `keyring` Zero-Leak, auto-actualizador GitHub Releases (`desktop-v*`), recordatorios locales offline, sidecar local `llama.cpp` y adaptador HTTP OpenAI-compatible.
- `presentation/` y `updater/` — ViewModels (`PySide6`), vistas `QML`, sistema de tutoriales interactivos, bandeja del sistema (`SystemTrayController`), temas reactivos y lanzador gráfico compartido de instalación/actualización/desinstalación (`NexoraInstallerWindow.qml`).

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

## Modo de uso

1. **Instalación o arranque:**
   - **Usuario final:** ejecuta `NEXORA-Setup.exe`, elige si deseas accesos directos en **Escritorio** y **Menú Inicio** (y opcionalmente iniciar NEXORA automáticamente con Windows) y pulsa **Instalar**.
   - **Desarrollo:** ejecuta `.\.venv\Scripts\python.exe -m nexora.main` desde `desktop/`.
2. **Primer recorrido (Tutoriales):** cada módulo muestra la primera vez una guía paso a paso destacando las zonas clave de la pantalla. Puedes omitirla en cualquier momento y el progreso se guarda en `nexora_config.json`.
3. **Flujo diario recomendado:**
   - **Dashboard:** consulta tu ocupación semanal, clases del día, próximas entregas y avisos de sincronización.
   - **Planner & Calendario:** importa tu oferta académica en PDF, genera horarios sin cruces y gestiona eventos locales o externos (con protección automática para que una sincronización no sobrescriba tus ediciones o borrados locales).
   - **Tasks:** crea actividades (manualmente o desde archivo), genera un **Plan de desarrollo** por jornadas y marca tu avance al instante (individualmente o con *«Marcar todas como completadas»*).
   - **Sync:** vincula enlaces `.ics` privados de Google/Outlook para sincronización automática sin OAuth y recibe recordatorios locales desde la bandeja del sistema.
   - **Intelligence & AssisGo:** usa el panel lateral de **AssisGo** (`Tab` / `Ctrl+J`) para consultar tu agenda o preparar cambios con confirmación visual. Puedes adjuntar archivos con **`+`**, **arrastrándolos al chat** o **pegándolos con `Ctrl+V`** (imágenes o archivos copiados desde el Explorador de Windows).
4. **Actualización y desinstalación:**
   - Desde **Configuración → Actualizaciones** puedes comprobar nuevas versiones (`desktop-v*`) verificadas con `SHA-256`.
   - Para desinstalar, usa **Configuración → Desinstalar NEXORA**, *Configuración de Windows → Aplicaciones instaladas*, *Panel de Control* o el acceso *Desinstalar NEXORA* en el Menú Inicio, eligiendo qué datos conservar.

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

> **Releases independientes:** a partir de Fase 8, las versiones distribuibles de escritorio se publicarán bajo tags **`desktop-vX.Y.Z`** (ej. `desktop-v1.4.6`), de forma independiente a los releases móviles (`mobile-vX.Y.Z`).
