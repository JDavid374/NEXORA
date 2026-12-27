<p align="center">
  <img src="src/nexora/resources/branding/Logotipo%20NEXORA.png" alt="NEXORA Logo" width="220" />
</p>

<h1 align="center">NEXORA — <em>Everything in sync.</em></h1>

<p align="center">
  <a href="https://github.com/JDavid374/NEXORA"><img src="https://img.shields.io/badge/GitHub-JDavid374%2FNEXORA-181717?style=for-the-badge&logo=github" alt="GitHub Repository" /></a>
  <a href="src/nexora"><img src="https://img.shields.io/badge/Versión-v1.3.2%20(src%2Fnexora)-2563EB?style=for-the-badge&logo=python&logoColor=white" alt="Version v1.3.2" /></a>
  <a href="https://www.python.org/"><img src="https://img.shields.io/badge/Python-3.15.2-3776AB?style=for-the-badge&logo=python&logoColor=white" alt="Python 3.15.2" /></a>
  <a href="https://doc.qt.io/qtforpython-6/"><img src="https://img.shields.io/badge/UI-PySide6%20%2F%20QML%206.12.1-41CD52?style=for-the-badge&logo=qt&logoColor=white" alt="PySide6 6.12.1" /></a>
  <a href="https://www.sqlite.org/"><img src="https://img.shields.io/badge/DB-SQLite%20WAL%20%2B%20SQLAlchemy%202.1-003B57?style=for-the-badge&logo=sqlite&logoColor=white" alt="SQLite WAL" /></a>
  <a href="https://www.microsoft.com/windows"><img src="https://img.shields.io/badge/OS-Windows%2010%2F11%20x64-0078D6?style=for-the-badge&logo=windows&logoColor=white" alt="Platform Windows" /></a>
</p>

<p align="center">
  Aplicación de escritorio <strong>offline-first</strong> orientada a la organización integral del tiempo académico y personal: importación de horarios PDF de Academusoft, generación de horarios sin cruces mediante optimización MILP, calendario con soporte ICS/RRULE, gestión de tareas SIGA con planes por jornadas, analítica de productividad, simulador <em>What-If</em>, suscripciones de calendario HTTPS iCal (<code>.ics</code>) sin OAuth e integración opcional de IA desacoplada (local o en la nube).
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
| **Calendario, Sync y Recurrencias** | `icalendar 7.3.2`, `python-dateutil 4.0.0`, `tzdata 2026.6`, `httpx 0.29.0` (suscripciones HTTPS/`.ics` con `ETag`/`304`, protección anti-SSRF/DNS-rebinding y exportación RFC 5545 con `VTIMEZONE`/`EXDATE`/`VALARM`; **sin OAuth**) |
| **Intelligence, IA Opcional y Seguridad** | `httpx 0.29.0`, `keyring 25.7.0` (Windows Credential Manager / DPAPI para API Keys y URLs secretas iCal), sidecar local opcional `llama.cpp` (`Qwen 2.5 GGUF`) y adaptador OpenAI-compatible (Google Gemini, OpenAI, Groq, OpenRouter, Custom) |
| **Calidad, Tipado y Pruebas** | `pytest 9.2.0`, `pytest-qt 4.5.0`, `pytest-cov 7.1.0`, `respx 0.23.1`, `ruff 0.17.6`, `mypy 2.4.1` |

---

## Arquitectura del proyecto

NEXORA sigue una **arquitectura limpia en 4 capas** dentro de [`src/nexora`](src/nexora):

- `domain/` — Entidades, enumeraciones y reglas puras de negocio (ciclo de vida, expansión RRULE, disponibilidad, motor de recomendaciones de 8 reglas y validación anti-SSRF/idempotencia de Sync).
- `application/` — Casos de uso, DTOs y puertos de entrada/salida (Planner, Calendario, Tasks, Intelligence/What-If y Sync).
- `infrastructure/` — Persistencia SQLite/SQLAlchemy, migraciones Alembic (`0001`–`0016`), importación/exportación ICS RFC 5545, cliente HTTP anti-SSRF para feeds `.ics`, PDF/OCR, respaldos ZIP, `keyring` seguro (Zero-Leak), recordatorios locales offline, sidecar local `llama.cpp` y adaptador HTTP OpenAI-compatible.
- `presentation/` — ViewModels (`PySide6`), vistas `QML`, bandeja del sistema (`SystemTrayController`), temas reactivos y recursos gráficos/tipográficos.

---

## Módulos implementados (v1.3.2 · Fases 0–7)

- **Dashboard:** Resumen real de carga semanal, agenda del día, próximas entregas, actividades por estado, recomendación destacada de Intelligence y estado de suscripciones Sync.
- **Planner & Calendario:** Ingesta de ofertas PDF de Academusoft e importación de horarios PDF, motor de coincidencias históricas, generador óptimo sin cruces (`HiGHS MILP`), editor manual versionado, exportación PDF corporativa y calendario unificado con soporte `.ics` / `RRULE`, excepciones e integración de bloques externos `EXTERNO_SYNC` de solo lectura.
- **Tasks (SIGA):** Actividades con adjuntos gestionados, extracción offline de documentos, planes de desarrollo versionados por etapas/jornadas (con marcado masivo de instrucciones por jornada), reorganización en 12 pasos sin pérdida de progreso ni historial, exportación PDF y soporte opcional de estimación/estructuración asistida por IA (horarios siempre calculados de forma determinista).
- **Intelligence (Fase 5):**
  - **Recomendaciones proactivas (8 reglas deterministas 100% offline)** persistidas en SQLite (`entregas_proximas`, `acumulacion_critica`, `jornadas_atrasadas`, `sobrecarga_diaria`, `bloques_libres`, `sin_plan`, `conflictos_horario`, `reorganizar_plan`).
  - **Analítica real de productividad** (horas de clase, estudio planificado vs. real acotado a la ventana semanal, exclusión de registros fuera de calendario, cumplimiento de sesiones y avance por asignatura).
  - **Simulador *What-If* en memoria** para probar cambios de grupo, nuevas fechas de entrega o actividades hipotéticas con **0 mutaciones en BD** hasta aprobación explícita y validación estricta de aplicabilidad.
  - **IA desacoplada en 3 modos exclusivos** (*Configuración → Inteligencia Artificial*): **Desactivada (100% offline)** por defecto, **IA Local en 1 clic** (`llama-server.exe` + `Qwen 2.5 GGUF` con verificación SHA-256 fijada, auto-apagado por inactividad y consumo separado del presupuesto Cloud; ten en cuenta que por ejecutarse en CPU con modelos compactos 0.5B/1.5B es más limitado en razonamiento y velocidad frente a modelos en la nube) o **IA en la Nube** (Google Gemini, OpenAI, Groq, OpenRouter con verificación 0-token, guía paso a paso con acceso directo, badge de capa gratuita en Gemini/Groq, selector de modelos, System Prompt personalizable, confirmaciones explícitas al borrar modelos/API Keys, presupuesto mensual en `TokenBudgetGuard` y manejo integral de errores HTTP/cuotas).
- **Sync y Segundo Plano (Fase 6 · sin OAuth):**
  - **Suscripciones remotas iCalendar HTTPS (`.ics` / `webcal://`)** compatibles con Google Calendar, Outlook / Microsoft 365, Apple iCloud y calendarios académicos, con guía paso a paso integrada por proveedor.
  - **Seguridad Zero-Leak y anti-SSRF:** las URLs secretas iCal se almacenan exclusivamente en el `keyring` del sistema (nunca en SQLite, JSON ni logs), con bloqueo de HTTP, credenciales incrustadas, IPs privadas/loopback/link-local y fijación DNS *fail-closed* con preservación TLS/SNI en cada salto HTTP.
  - **Sincronización idempotente con `ETag`/`Last-Modified` (`304 Not Modified`):** reconcilia series recurrentes, `RECURRENCE-ID`, `EXDATE`, `STATUS:CANCELLED` y eventos transparentes/opacos como bloques `EXTERNO_SYNC` (solo lectura) que bloquean horas reales en `AvailabilityEngine`, con recuperación automática al arranque de sincronizaciones abandonadas (`running`) y migración `0011 → 0012` no destructiva.
  - **Exportación `.ics` inteligente (`Mi Calendario - NEXORA.ics`):** estándar RFC 5545 con `VTIMEZONE`, `EXDATE`, filtrado estricto por ventana temporal y alertas `VALARM` (5 min por defecto + overrides individuales), apertura directa en el calendario del sistema y guía paso a paso para importar en Google Calendar, Outlook, Apple Calendar y Windows.
  - **Ejecución en segundo plano y recordatorios locales:** `SystemTrayController` + `LocalReminderScheduler` 100% offline con soporte de cruce de medianoche y fin de año sin disparos espurios en segmentos de continuación, deduplicación, `snooze`, pausa, respaldo in-app si no hay bandeja y cierre ordenado.
- **NEXORA AssisGo (Fase 7 · Asistente Conversacional Transversal):**
  - **Acceso transversal:** Drawer lateral derecho (`Tab` / `Ctrl+J` / botón superior) y vista expandida en **Intelligence → AssisGo**, con burbujas responsivas y renderizado nativo **Markdown** (`Text.MarkdownText`), bloqueo guiado si la IA está desactivada y aviso único de consumo (`usage_notice_acknowledged`).
  - **Streaming SSE, Tool Calling y errores:** Ejecución sobre `AIProviderPort` (`--jinja` en sidecar local con optimización de contexto `4096` tokens y OpenAI-compatible en nube), fallback JSON estructurado para el perfil local `Eco (0.5B)` y traducción de errores HTTP/cuotas (`400`–`504`, `Retry-After`, red) a notificaciones flotantes claras.
  - **Aislamiento estricto y confirmación *anti-stale*:** `AssisGoToolRegistry` opera exclusivamente vía casos de uso de `Application` (12 herramientas de lectura libre + 11 de escritura que generan tarjetas **Antes/Después** con reclamación atómica, idempotencia de extremo a extremo, recibos de auditoría transaccionales, `state_fingerprint` SHA-256 y TTL de 15 min antes de mutar datos, además de recuperación segura tras cierres inesperados).
  - **Contexto implícito, adjuntos y ciclo de vida:** Soporte de `context_ref` desde recordatorios locales sin contaminar el historial visible del chat, lectura/condensación local de documentos, imágenes (Tesseract OCR) y transcripciones (`.srt`/`.vtt`), y cierre determinista de ventanas/motor QML y `AppContainer`.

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

Requiere además el binario **Tesseract OCR** con paquete de idioma español (`spa`, con fallback controlado a `eng`) disponible en `PATH` o en las rutas estándar de Windows (autodetectado junto con `TESSDATA_PREFIX`). Si `pytesseract` o `tesseract` no están instalados, la aplicación **no falla**: emite diagnóstico claro (`SCANNED_PDF_NO_OCR` / `INVALID_ACADEMIC_PERIOD`) y evita persistir periodos fantasma o incompletos.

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
| **tzdata** / **python-dateutil** | `2026.6` / `4.0.0` | Apache-2.0 / BSD-3-Clause | Conservar avisos Apache-2.0 y BSD. |
| **Space Grotesk**, **Inter**, **JetBrains Mono** | Static TTF (`resources/fonts/`) | **SIL OFL 1.1** | Conservar archivos `*-OFL.txt` incluidos en el paquete; no vender las fuentes de forma aislada. |
| **SQLite 3** | Integrada en Python | Dominio público | Sin restricciones. |

---

## Documentación del proyecto

- Presentación ejecutiva: [PRESENTACION_NEXORA.md](PRESENTACION_NEXORA.md)
- Plan Maestro de Implementación: [PLAN_IMPLEMENTACION_NEXORA.md](PLAN_IMPLEMENTACION_NEXORA.md)
- Plan de Auditorías: [NEXORA_Plan_de_Auditorias.md](NEXORA_Plan_de_Auditorias.md)
- Registro de Regularización (Fases 1 y 2): [REGISTRO_REGULARIZACION_FASES_1_2.md](REGISTRO_REGULARIZACION_FASES_1_2.md)
- Matriz de licencias de terceros: [docs/THIRD_PARTY_LICENSES.md](docs/THIRD_PARTY_LICENSES.md)
