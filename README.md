<p align="center">
  <img src="shared/branding/Logotipo%20NEXORA.png" alt="NEXORA Logo" width="220" />
</p>

<h1 align="center">NEXORA — <em>Everything in sync.</em></h1>

<p align="center">
  <a href="https://github.com/JDavid374/NEXORA"><img src="https://img.shields.io/badge/GitHub-JDavid374%2FNEXORA-181717?style=for-the-badge&logo=github" alt="GitHub Repository" /></a>
  <a href="desktop/"><img src="https://img.shields.io/badge/Desktop-v1.4.6%20(Windows%20%C2%B7%20PySide6)-2563EB?style=for-the-badge&logo=windows&logoColor=white" alt="Desktop v1.4.6" /></a>
  <a href="mobile/"><img src="https://img.shields.io/badge/Mobile-Planificado%20(Flutter%20%C2%B7%20Android)-02569B?style=for-the-badge&logo=flutter&logoColor=white" alt="Mobile Flutter" /></a>
  <a href="https://www.sqlite.org/"><img src="https://img.shields.io/badge/DB-SQLite%20WAL%20(Migraci%C3%B3n%200018)-003B57?style=for-the-badge&logo=sqlite&logoColor=white" alt="SQLite WAL" /></a>
</p>

<p align="center">
  Plataforma <strong>offline-first</strong> para la organización integral del tiempo académico y personal: importación de horarios PDF de Academusoft, generación de horarios sin cruces, calendario con soporte ICS/RRULE y edición/borrado local protegido frente a sincronizaciones, gestión de tareas SIGA con planes por jornadas, analítica de productividad, simulador <em>What-If</em>, suscripciones de calendario HTTPS iCal (<code>.ics</code>) sin OAuth, asistente conversacional <strong>NEXORA AssisGo</strong>, tutoriales interactivos, instalador/desinstalador propio de Windows con auto-actualización verificada e intercambio portable por respaldo <code>.zip</code> entre escritorio y móvil.
</p>

---

## Vista previa (NEXORA Desktop v1.4.6)

| Modo oscuro | Modo claro |
|---|---|
| ![Dashboard Modo Oscuro](docs/nexora-desktop-dashboard-dark.png) | ![Dashboard Modo Claro](docs/nexora-desktop-dashboard-light.png) |

---

## Estructura del Monorepo

| Carpeta | Plataforma / Propósito | Estado actual | Tags de Release |
|---|---|---|---|
| [`desktop/`](desktop/) | **NEXORA Desktop** — Windows 10/11 x64 (`Python 3.15.2` + `PySide6 / QML` + `HiGHS MILP`) | **v1.4.6** (Fases 0–8 completadas + gestión de almacenamiento) | `desktop-vX.Y.Z` |
| [`mobile/`](mobile/) | **NEXORA Mobile** — Android / futuro iOS (`Flutter / Dart`, IA Cloud BYOK + Offline, ML Kit OCR, APK directo) | Planificado (inicia tras v1.4.6 de Desktop) | `mobile-vX.Y.Z` |
| [`shared/`](shared/) | Activos maestros de marca (`branding/`) y contrato de interoperabilidad SQLite + `.zip` (`contracts/`) | Activo | Compartido |
| [`docs/`](docs/) | Capturas, auditorías, presentación ejecutiva, registros de regularización y licencias de terceros | Activo | — |

---

## Módulos de NEXORA Desktop (`v1.4.6` · Fases 0–8)

- **Dashboard:** Resumen real de carga semanal, agenda del día, próximas entregas, actividades por estado, recomendación destacada de Intelligence y estado de suscripciones Sync.
- **Planner & Calendario:** Ingesta de ofertas PDF de Academusoft e importación de horarios PDF, motor de coincidencias históricas, generador óptimo sin cruces (`HiGHS MILP`), editor manual versionado, exportación PDF corporativa y calendario unificado con soporte `.ics` / `RRULE`, selectores visuales de fecha y hora, excepciones y **edición/eliminación local de eventos propios y externos** (con protección automática para que futuras sincronizaciones no sobrescriban tus cambios).
- **Tasks (SIGA):** Actividades editables (con fecha/hora sincronizada al calendario) y adjuntos gestionados, extracción offline de documentos, planes de desarrollo versionados por etapas/jornadas (con **marcado individual y masivo instantáneo** en el sitio), reorganización en 12 pasos sin pérdida de progreso ni historial y exportación PDF.
- **Intelligence (Fase 5):** 8 reglas de recomendaciones proactivas 100 % offline, analítica semanal de productividad, simulador *What-If* en memoria (0 mutaciones hasta aprobación) e IA desacoplada en 3 modos exclusivos en Desktop (**Desactivada**, **IA Local `llama.cpp` + `Qwen 2.5 GGUF`** —más limitada en razonamiento y velocidad al ejecutarse en CPU— o **IA en la Nube BYOK** con Gemini/Groq gratuitos destacados, OpenAI, OpenRouter y Custom).
- **Sync y Segundo Plano (Fase 6 · sin OAuth):** Suscripciones remotas `.ics`/`webcal://` HTTPS con privacidad Zero-Leak en `keyring`, protección anti-SSRF/DNS pinning, caché `ETag`/`304`, exportación RFC 5545 (`Mi Calendario - NEXORA.ics`), bandeja del sistema con cierre limpio, notificaciones nativas identificadas como **NEXORA** e **inicio automático opcional con Windows**.
- **NEXORA AssisGo (Fase 7):** Asistente conversacional transversal (drawer `Tab`/`Ctrl+J` y vista completa) con streaming SSE, Markdown nativo, **adjuntos por Drag & Drop, pegar con `Ctrl+V` (imágenes y archivos del Explorador)** y procesamiento OCR en segundo plano con modal de carga, menú contextual con clic derecho (*Copiar*, *Editar y reenviar*, *Reenviar*), títulos generados automáticamente, exportación/importación (`.html` y `.nexora-chat`), timestamps locales, 12 herramientas de lectura local y 11 de escritura con tarjetas **Antes/Después**, reclamación atómica, idempotencia de extremo a extremo, protección *anti-stale* y recibos de auditoría.
- **Distribución, OCR portable, Almacenamiento y Tutoriales (Fase 8):** Instalador, actualizador y desinstalador gráficos propios (`NEXORA-Setup.exe` / `NEXORA-Updater.exe`) con diseño diagonal, confirmación única sin duplicados, inicio automático silencioso con Windows sin parpadeo del dashboard, preservación selectiva de datos al desinstalar, auto-actualización verificada por **SHA-256** filtrando tags `desktop-v*`, **Tesseract OCR portable** incluido de fábrica, **gestión e información real de almacenamiento** en Configuración (modelos de IA, adjuntos, copias de seguridad, caché, base de datos, espacio libre y limpieza explícita segura de caché temporal) y sistema de **tutoriales interactivos** por módulo con lenguaje 100 % natural.

---

## Modo de uso

### NEXORA Desktop (Windows 10/11)
1. **Primera apertura y tutoriales:** Instala NEXORA con `NEXORA-Setup.exe` (o ejecútala desde código fuente). Al entrar por primera vez a cada módulo verás una guía visual interactiva con lenguaje natural que puedes seguir, omitir o repetir.
2. **Planner (Horarios y Calendario):**
   - Ve a **Planner → Creación de horario** para importar la oferta académica en PDF, elegir tus asignaturas y generar combinaciones óptimas sin cruces.
   - Guarda tu horario como *Planificado* o *Matriculado* y revísalo en **Mi horario** o en **Calendario**.
   - En **Calendario**, pulsa **«+ Nuevo evento»** (con selectores visuales de fecha y hora) o haz clic en cualquier evento propio o externo para editarlo, reprogramarlo o eliminarlo.
3. **Tasks (Actividades y Planes de Desarrollo):**
   - Registra actividades manualmente o desde un archivo guía (PDF, DOCX, imagen o texto).
   - Genera un **Plan de desarrollo** por etapas y jornadas; marca el progreso individual o con **«Marcar todas como completadas»** y usa **«Reorganizar plan»** si cambia tu disponibilidad o la fecha de entrega.
4. **Sync (Calendarios externos y segundo plano):**
   - En **Sync**, pega el enlace privado `.ics` de Google Calendar o Outlook para mantener tu disponibilidad actualizada automáticamente sin iniciar sesión con OAuth.
   - Activa los recordatorios locales y, si lo deseas, **«Iniciar automáticamente con Windows»** en **Configuración**.
5. **Intelligence y AssisGo:**
   - Revisa tus recomendaciones offline, analítica semanal y el simulador *What-If* en **Intelligence**.
   - Abre **AssisGo** desde el botón superior derecho o con `Tab` / `Ctrl+J`. Puedes adjuntar documentos o imágenes con el botón **`+`**, **arrastrándolos sobre el chat** o **pegándolos con `Ctrl+V`** (tanto capturas de pantalla como archivos copiados del Explorador).

### NEXORA Mobile (Android — Planificado)
Cuando se publique la primera versión de `NEXORA Mobile` (`mobile-vX.Y.Z`):
1. Instala el APK descargado desde GitHub Releases. Al abrir la app se comprobarán actualizaciones automáticamente mediante verificación `SHA-256`.
2. Configura opcionalmente **IA en la Nube (BYOK)** en Ajustes o usa la app **100 % offline** (incluyendo lectura OCR en el dispositivo con Google ML Kit).
3. Para sincronizar tus datos entre PC y móvil sin usar la nube, exporta un respaldo `.zip` desde **Configuración** en Desktop e impórtalo en **NEXORA Mobile** (y viceversa).

---

## Inicio rápido (Desktop)

Las instrucciones completas de entorno, pruebas, OCR opcional y ejecución se encuentran en [`desktop/README.md`](desktop/README.md):

```powershell
cd desktop
py -3.15 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --only-binary=:all: -r requirements-dev.txt
.\.venv\Scripts\python.exe -m pip install --no-deps --no-build-isolation -e .
.\.venv\Scripts\python.exe -m nexora.main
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

- Plan Maestro de Implementación — **NEXORA Desktop**: [PLAN_IMPLEMENTACION_NEXORA.md](PLAN_IMPLEMENTACION_NEXORA.md)
- Plan Maestro de Implementación — **NEXORA Mobile (Flutter)**: [PLAN_IMPLEMENTACION_NEXORA_MOBILE.md](PLAN_IMPLEMENTACION_NEXORA_MOBILE.md)
- Contrato compartido SQLite y Respaldo `.zip` (Desktop ↔ Mobile): [shared/contracts/BACKUP_AND_SCHEMA_CONTRACT.md](shared/contracts/BACKUP_AND_SCHEMA_CONTRACT.md)
- Guía técnica Desktop: [desktop/README.md](desktop/README.md) · Guía técnica Mobile: [mobile/README.md](mobile/README.md)
- Presentación ejecutiva: [docs/PRESENTACION_NEXORA.md](docs/PRESENTACION_NEXORA.md)
- Plan de Auditorías: [docs/NEXORA_Plan_de_Auditorias.md](docs/NEXORA_Plan_de_Auditorias.md)
- Registro de Regularización (Fases 1 y 2): [docs/REGISTRO_REGULARIZACION_FASES_1_2.md](docs/REGISTRO_REGULARIZACION_FASES_1_2.md)
- Matriz de licencias de terceros: [docs/THIRD_PARTY_LICENSES.md](docs/THIRD_PARTY_LICENSES.md)
