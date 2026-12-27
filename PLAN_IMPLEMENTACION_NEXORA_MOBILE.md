# NEXORA Mobile — Plan Maestro de Implementación Técnica, Funcional, Arquitectónica y Visual (Flutter / Dart)

> **Estado:** Planificado (a iniciar tras completar la **Fase 8 de NEXORA Desktop**).
> **Plataforma inicial:** Android (APK directo vía GitHub Releases, sin Play Store), con base arquitectónica lista para compilación futura en **iOS** mediante **Flutter (Dart)**.
> **Intercambio de datos con Desktop:** Respaldo integral **`.zip` offline-first** compatible bidireccionalmente (sin almacenamiento en la nube ni servidor obligatorio).

---

## 1. Resumen ejecutivo y decisiones estratégicas consolidadas

**NEXORA Mobile** porta el ecosistema académico y personal de NEXORA Desktop (`desktop/`) a dispositivos móviles preservando el **100 % de las reglas críticas de negocio**, el **esquema relacional SQLite (38 tablas)** y la identidad visual de la marca, mientras adapta de forma nativa el cómputo, la IA, el segundo plano y la experiencia táctil:

1. **Stack móvil elegido — Flutter (Dart 3.x):** Una sola base de código para Android (objetivo principal) con compatibilidad estructural para iOS a futuro, renderizado fluido a 60–120 FPS y fidelidad exacta al sistema de diseño de NEXORA.
2. **IA desacoplada sin servidor local (`llama.cpp` retirado en móvil):** En dispositivos móviles no se ejecuta inferencia GGUF local (por límites de RAM, temperatura, batería y tamaño). NEXORA Mobile ofrece **dos modos exclusivos**:
   - **Desactivada (100 % offline):** modo predeterminado; todas las funciones deterministas de Planner, Calendario, Tasks, Intelligence y What-If operan sin conexión.
   - **IA en la Nube (BYOK):** mismo adaptador HTTP/SSE OpenAI-compatible de Desktop (**Google Gemini** y **Groq** con capa gratuita destacada, OpenAI, OpenRouter, Custom), `TokenBudgetGuard`, verificación 0-token y manejo integral de errores HTTP/cuotas (`400`–`504`, `Retry-After`).
3. **Intercambio de datos Desktop ↔ Mobile mediante `.zip` offline:** Reutilización exacta del contrato [`shared/contracts/BACKUP_AND_SCHEMA_CONTRACT.md`](shared/contracts/BACKUP_AND_SCHEMA_CONTRACT.md) (`schema_version: 1`, `database/nexora.db`, `attachments/`, `config/nexora_config.json`, verificación `SHA-256` y garantía Zero-Leak). No se incorpora sincronización en la nube.
4. **OCR *on-device* y cámara nativa:** Sustitución de `Tesseract OCR` por **Google ML Kit Text Recognition** (100 % offline, ligero ~5 MB, mucho más rápido y preciso en móvil) + captura directa desde la cámara para talleres, guías o PDFs escaneados.
5. **Segundo plano nativo de Android:** Reemplazo de `SystemTrayController` / `LocalReminderScheduler` por **`WorkManager`** (sync periódica `.ics`), **`AlarmManager` / `ExactAlarm`** (recordatorios puntuales), **notificaciones con acciones directas** (*Posponer*, *Completar*, *Preguntar a AssisGo*) y **Widgets en pantalla de inicio**.
6. **Distribución y Auto-Updater directo vía GitHub Releases (sin Play Store):**
   - Releases independientes con prefijo de tag **`mobile-vX.Y.Z`** (ej. `mobile-v1.0.0`, adjuntando `NEXORA-Android.apk` y `SHA256SUMS.txt`), completamente desacoplados de los releases de Desktop (`desktop-vX.Y.Z`).
   - Al abrir la aplicación, se consulta en segundo plano `GET https://api.github.com/repos/JDavid374/NEXORA/releases` filtrando el último release `mobile-v*` (con timeout corto para nunca bloquear el arranque offline). Si existe una versión superior, se muestra un cuadro de diálogo de aviso; al aceptar, se descarga el nuevo `.apk`, se verifica su integridad `SHA-256` contra `SHA256SUMS.txt` y se invoca el **instalador nativo de paquetes de Android** (`FileProvider` + `Intent.ACTION_VIEW` + permiso `REQUEST_INSTALL_PACKAGES`).

---

## 2. Arquitectura en 4 capas (`mobile/lib/`)

NEXORA Mobile espeja la regla estricta de dependencias de NEXORA Desktop:

```mermaid
flowchart LR
    P["presentation/\nPantallas táctiles, BottomNav,\nBottomSheets, Widgets, Riverpod"] --> A["application/\nCasos de uso, DTOs, Puertos,\nAssisGoToolRegistry (23 tools), EventBus"]
    A --> D["domain/\nEntidades puras Dart, Reglas de negocio,\nAvailabilityEngine, Carga 6 niveles,\n8 reglas Intelligence, RRULE, Anti-SSRF"]
    I["infrastructure/\nSQLite WAL (38 tablas), ML Kit OCR,\nPDFBox-Android, Dio+DNS, Keystore,\nWorkManager, AlarmManager, APK Updater"] --> A
    I --> D
```

### Estructura objetivo de `mobile/`

```text
mobile/
├── README.md
├── pubspec.yaml
├── analysis_options.yaml
├── assets/
│   ├── branding/               # Logotipo NEXORA y símbolo
│   └── fonts/                  # Space Grotesk, Inter, JetBrains Mono + licencias OFL
├── android/                    # AndroidManifest, FileProvider, MethodChannel PDFBox, Widgets
├── ios/                        # Base estándar Flutter lista para compilación iOS futura
├── lib/
│   ├── main.dart
│   ├── bootstrap.dart          # Composition Root (DI) y migraciones SQLite
│   ├── domain/
│   │   ├── entities/
│   │   ├── enums/
│   │   ├── exceptions/
│   │   └── services/           # AvailabilityEngine, LoadBalancer, MarginCalculator, RRULE, 8 reglas, Anti-SSRF
│   ├── application/
│   │   ├── dto/
│   │   ├── ports/
│   │   ├── services/           # EventBus, HistoricalMatcher, AssisGoContextBuilder, AssisGoToolRegistry
│   │   └── use_cases/          # planner/, calendar/, tasks/, intelligence/, sync/, assisgo/, updates/
│   ├── infrastructure/
│   │   ├── configuration/      # nexora_config.json (compatible con Desktop)
│   │   ├── persistence/        # SQLite WAL, migraciones, repositorios, backup_archive (.zip)
│   │   ├── pdf/                # Puente PDFBox-Android 2D, ML Kit OCR, generador PDF corporativo
│   │   ├── solver/             # Solver de horarios en Isolate (puerto intercambiable con FFI HiGHS)
│   │   ├── sync/               # Cliente HTTPS anti-SSRF/DNS pinning, parser/exportador RFC 5545
│   │   ├── ai/                 # Adaptador OpenAI-compatible SSE/streaming + TokenBudgetGuard
│   │   ├── security/           # Android Keystore (flutter_secure_storage) + SecretRedactingLogger
│   │   ├── background/         # WorkManager, AlarmManager, LocalNotifications, HomeWidget
│   │   └── updates/            # GitHubReleasesApkUpdater (mobile-v* + SHA-256 + FileProvider)
│   └── presentation/
│       ├── theme/              # Tokens Claro/Oscuro/Sistema + reduced_motion
│       ├── router/             # go_router + Bottom Navigation Shell
│       ├── providers/          # Riverpod Notifiers (equivalente a ViewModels)
│       ├── widgets/            # Componentes reutilizables, tarjetas anti-stale, pickers nativos
│       └── pages/              # dashboard/, planner/, tasks/, sync/, intelligence/, assisgo/, settings/
└── test/                       # unit/, integration/, widget/
```

---

## 3. Reglas críticas de negocio preservadas (paridad 100 % con Desktop)

1. **Separación de inferencia histórica:** docentes, disciplinas y aulas inferidos de periodos históricos siempre muestran confianza, origen y validación manual.
2. **Validez matemática 100 % determinista:** la IA jamás valida cruces horarios, vigencias ni carga diaria.
3. **Preservación de progreso y tiempo invertido:** ninguna reorganización ni re-importación borra jornadas completadas, registros de tiempo ni versiones previas.
4. **Confirmación obligatoria de cierre:** marcar una actividad como `Finalizada` siempre requiere confirmación explícita.
5. **No saturación automática:** respeto estricto del motor de carga diaria en 6 niveles (límites, descansos, consecutivas y margen libre reservado).
6. **No invención de desplazamientos:** agrupación preferente `UPC08`/`UPC09` y traslados usando únicamente márgenes configurados por el usuario.
7. **Aislamiento y atomicidad de AssisGo:** 12 herramientas de lectura local (cero peticiones HTTP ocultas a calendarios) + 11 de escritura con Bottom Sheet **Antes/Después**, reclamación atómica, `idempotency_key`, huella `state_fingerprint` (SHA-256), TTL de 15 min, recibos en `operaciones_asistente_auditoria` y recuperación segura tras cierre inesperado.
8. **Idempotencia y privacidad Zero-Leak de Sync:** URLs secretas `.ics` y API Keys exclusivamente en **Android Keystore**; sincronización `ETag`/`304`, protección anti-SSRF/DNS rebinding y bloques `EXTERNO_SYNC` de solo lectura.

---

## 4. Adaptaciones de UX/UI para móvil

| Patrón en Desktop | Adaptación táctil en NEXORA Mobile |
|---|---|
| Barra lateral izquierda colapsable | **Bottom Navigation Bar** (`Inicio`, `Horario`, `Tareas`, `Intelligence`) + acceso a `Sync` y `Configuración` en cabecera/menú. |
| `AssisGoDrawer` lateral + `Tab`/`Ctrl+J` | **Botón flotante (FAB)** / acceso rápido en cabecera que despliega un **Bottom Sheet** conversacional con **dictado por voz** y **cámara**. |
| Horario semanal de 6–7 columnas | **Vista diaria con gesto *swipe*** entre días por defecto + vista semanal compacta con zoom/horizontal. |
| Kanban de 3 columnas paralelas | **Pestañas deslizables** (`Pendiente` \| `En desarrollo` \| `Finalizado`) + vista lista con acciones *swipe*. |
| Selectores horarios de rueda (`WheelHandler`) | **`TimePicker` y `DatePicker` nativos** Material 3. |
| Tarjetas *anti-stale* en línea | **Bottom Sheet de confirmación** con resumen Antes/Después y botones táctiles claros. |
| Notificación flotante superior derecha | **SnackBar / Banner superior** no intrusivo para errores de API, cuotas y confirmaciones. |

---

## 5. Hoja de ruta detallada por fases (M0 a M7)

### Fase M0 — Fundamentos, Arquitectura, Base de Datos y Contrato `.zip` *(v0.1)*
- **Objetivo:** Levantar la base Flutter/Dart en `mobile/` con paridad de esquema SQLite y portabilidad bidireccional `.zip` verificada frente a NEXORA Desktop.
- **Alcance:**
  - Inicialización de proyecto Flutter (`mobile/`), configuración de `analysis_options.yaml` estricto y estructura en 4 capas.
  - Sistema de diseño NEXORA: temas Claro/Oscuro/Sistema en caliente, tipografías embebidas (`Space Grotesk`, `Inter`, `JetBrains Mono`), `reduced_motion` y navegación con *Bottom Navigation Bar*.
  - Carga/persistencia atómica de `nexora_config.json` preservando campos exclusivos de Desktop intactos para re-exportación.
  - Base de datos SQLite en modo WAL (`PRAGMA foreign_keys = ON`) con las **38 tablas** exactas del contrato (`alembic_version = 20261225_0016`).
  - Importación y exportación de respaldos **`.zip`** (`schema_version: 1`) vía Storage Access Framework (SAF) con validación `SHA-256` y manejo Zero-Leak.
- **Criterios de aceptación:** Exportar un `.zip` real desde NEXORA Desktop → importarlo en Android → verificar lectura íntegra de periodos, horarios, tareas y eventos → re-exportar `.zip` desde Android → abrirlo en Desktop sin pérdida de datos ni corrupción.

### Fase M1 — Ingesta PDF Academusoft, OCR ML Kit y Matching Histórico *(v0.2)*
- **Objetivo:** Permitir importar ofertas PDF de Academusoft directamente desde el teléfono (descargas o menú *"Compartir con NEXORA"*), con OCR *on-device* para documentos escaneados.
- **Alcance:**
  - Puente nativo Android (`MethodChannel` + **PDFBox-Android**) para extracción de texto con coordenadas 2D `(x, y)` ejecutado fuera del hilo UI.
  - Port del parser de Academusoft (costura *cross-page*, co-docencia, clasificación por sede, normalizadores de docentes/aulas).
  - Reconciliación incremental multi-etapa (preservando ediciones manuales) y motor de coincidencias históricas con niveles de confianza y validación táctil.
  - Integración de **Google ML Kit Text Recognition** (100 % offline) para PDFs escaneados e imágenes desde galería/cámara, rechazando periodos fantasma (`DESCONOCIDO` / vacío) sin persistir datos parciales.
- **Criterios de aceptación:** Suite *Golden Master* sobre los 4 PDF reales de Academusoft (`2025-2`, `2026-1`, `2026-2`, `2027-1`) con paridad exacta de asignaturas y sesiones; pruebas OCR real con imágenes/escaneos.

### Fase M2 — Generador de Horarios, Editor Táctil y Mi Horario *(v0.3)*
- **Objetivo:** Generar, comparar y editar horarios universitarios desde móvil con la misma validez matemática determinista que Desktop.
- **Alcance:**
  - Pantalla de configuración de asignaturas, preferencias de docentes y reglas duras/blandas (incluyendo `UPC08`/`UPC09`, no 6am, no almuerzo y franjas prohibidas).
  - Motor de generación determinista ejecutado en `Isolate` (sin bloquear UI) con puerto `ScheduleSolverPort` desacoplado (implementación inicial *Branch-and-Bound / CSP* optimizada para móvil, con opción de enchufar `libhighs.so` vía `dart:ffi` si se requiere paridad MILP en escenarios masivos).
  - Diagnóstico de infactibilidad, soluciones parciales diferenciadas, editor manual táctil versionado (*Planificado* vs. *Matriculado*) y detección de conflictos en vivo.
  - Vistas de **Mi Horario**: vista diaria con *swipe*, vista semanal compacta y vista detallada.
- **Criterios de aceptación:** Generación válida sobre oferta real `2027-1` en < 1 s sin bloqueos de UI, versionado intacto y detección en vivo de cruces.

### Fase M3 — Calendario Unificado, Disponibilidad, Carga Diaria e ICS Offline *(v0.4)*
- **Objetivo:** Unificar clases, eventos personales, bloqueos, sesiones de trabajo y entregas bajo el motor determinista de disponibilidad y carga diaria.
- **Alcance:**
  - Port de `AvailabilityEngine`, `LoadBalancer` (6 niveles jerárquicos) y expansor `RRULE` / `EXDATE` / cruce de medianoche / zona horaria IANA.
  - Calendario táctil (día, semana y mes compacto con agenda inferior) + CRUD de eventos con `DatePicker` y `TimePicker` nativos.
  - Importación offline de `.ics` y exportación RFC 5545 (`Mi Calendario - NEXORA.ics`) con `VTIMEZONE`, filtrado por ventana temporal, `VALARM` y opción de compartir/abrir en la app de calendario del teléfono.
- **Criterios de aceptación:** Cobertura unitaria ≥ 85 % en disponibilidad y recurrencias; exportación `.ics` validada contra RFC 5545.

### Fase M4 — Módulo Tasks (SIGA), Replanificación y Exportación PDF *(v0.5)*
- **Objetivo:** Gestión completa de actividades académicas, planes de desarrollo por jornadas y exportación PDF desde móvil.
- **Alcance:**
  - CRUD de actividades SIGA, subtareas, notas, registro de tiempo y adjuntos gestionados (desde SAF o **foto directa con cámara** + extracción/OCR ML Kit).
  - Vistas **Lista** y **Kanban por pestañas deslizables** (`Pendiente` | `En desarrollo` | `Finalizado`), con confirmación obligatoria de cierre.
  - Planes de desarrollo versionados por etapas/jornadas, marcado masivo de instrucciones por jornada y diferenciación de fecha límite real vs. meta interna.
  - **Reorganizar plan de desarrollo** en 12 pasos deterministas preservando jornadas completadas, tiempo invertido y versiones previas.
  - Exportación PDF corporativa de planes y horarios usando el paquete `pdf` (Dart) con fuentes y branding NEXORA, compartible vía hoja nativa de Android.
- **Criterios de aceptación:** Flujo E2E completo (actividad → adjunto cámara/PDF → plan → completar jornada → reorganizar → exportar PDF) con 0 pérdida de progreso.

### Fase M5 — Intelligence Determinista, What-If e IA Cloud BYOK *(v0.6)*
- **Objetivo:** Proveer analítica, recomendaciones proactivas offline, simulador *What-If* e integración opcional de IA en la nube (sin IA local).
- **Alcance:**
  - Motor de **8 reglas deterministas 100 % offline** persistidas en SQLite (`entregas_proximas`, `acumulacion_critica`, `jornadas_atrasadas`, `sobrecarga_diaria`, `bloques_libres`, `sin_plan`, `conflictos_horario`, `reorganizar_plan`).
  - Analítica de productividad semanal coherente con la ventana temporal y exclusión de registros fuera de calendario.
  - Simulador *What-If* en memoria (garantía estricta de **0 mutaciones en SQLite** durante `preview()` y validación de aplicabilidad antes de aplicar).
  - Capa de **IA Cloud BYOK** (Google Gemini y Groq gratuitos con guía paso a paso y enlace directo, OpenAI, OpenRouter, Custom), API Keys en **Android Keystore**, `TokenBudgetGuard`, System Prompt editable, aviso único de consumo y manejo integral de errores HTTP/cuotas (`400`–`504`, `Retry-After`) mostrados en banners claros.
- **Criterios de aceptación:** Operación 100 % funcional con IA desactivada; 0 mutaciones en `preview()`; presupuesto Cloud respetado y errores HTTP traducidos limpiamente.

### Fase M6 — Sync iCalendar HTTPS, Segundo Plano Android y Widgets *(v0.7)*
- **Objetivo:** Suscripciones remotas `.ics` seguras, sincronización periódica y recordatorios confiables en Android bajo Doze Mode.
- **Alcance:**
  - Suscripciones `.ics` / `webcal://` sobre HTTPS con almacenamiento exclusivo en **Android Keystore** (Zero-Leak), validación anti-SSRF/DNS pinning en cada salto HTTP, caché `ETag`/`Last-Modified` (`304 Not Modified`), reconciliación idempotente de recurrencias/cancelaciones y bloques `EXTERNO_SYNC` de solo lectura.
  - Persistencia anticipada de corridas de sincronización y recuperación segura de corridas abandonadas.
  - **Segundo plano nativo:**
    - `WorkManager` para sincronización periódica de feeds `.ics` con restricción de red.
    - `AlarmManager` (`ExactAlarm`) para recordatorios locales puntuales sin disparos espurios en eventos que cruzan medianoche.
    - Canales de notificación nativos con acciones (*Posponer 10 min*, *Abrir en AssisGo*).
  - **Widgets de pantalla de inicio (`home_widget`):** *Agenda de hoy* y *Próximas entregas*.
- **Criterios de aceptación:** Pruebas anti-SSRF/idempotencia en verde; recordatorios verificados en dispositivo/emulador Android con pantalla apagada; Widgets actualizándose al modificar datos.

### Fase M7 — NEXORA AssisGo Mobile, Auto-Updater APK y Release `mobile-v1.0.0` *(v1.0)*
- **Objetivo:** Integrar el asistente conversacional transversal y cerrar la distribución directa por APK con auto-actualización segura desde GitHub Releases.
- **Alcance:**
  - **NEXORA AssisGo Mobile:**
    - Acceso transversal desde FAB / cabecera en **Bottom Sheet** + vista completa en *Intelligence → AssisGo*, renderizado Markdown nativo, streaming SSE, **dictado por voz** y adjuntos (PDF/imagen/cámara).
    - Mismas **23 herramientas** (12 lectura local con **0 peticiones HTTP externas** + 11 escritura con **Bottom Sheet de confirmación *anti-stale***, reclamación atómica en SQLite, `idempotency_key` de extremo a extremo, recibos transaccionales en `operaciones_asistente_auditoria` y recuperación segura tras cierre abrupto).
    - Contexto implícito `context_ref` al abrir desde una notificación de recordatorio.
  - **Auto-Updater APK (GitHub Releases, sin Play Store):**
    - Verificación al iniciar la app contra `GET https://api.github.com/repos/JDavid374/NEXORA/releases` filtrando el último release no-borrador/no-prerelease cuyo `tag_name` comience con **`mobile-v`** (timeout corto de 3 s para no bloquear arranque offline; botón manual en *Configuración*).
    - Si la versión remota es superior a la instalada, aparece un **cuadro de aviso** con las notas de versión y botón **"Descargar e instalar"**.
    - Descarga del `.apk` con progreso, verificación obligatoria de **`SHA-256`** contra `SHA256SUMS.txt` del release y lanzamiento del **instalador nativo de aplicaciones de Android** vía `FileProvider` + permiso `REQUEST_INSTALL_PACKAGES` (guiando al usuario si aún no concedió permiso de *"Instalar aplicaciones desconocidas"*).
  - **QA integral, seguridad y release:**
    - Pruebas unitarias, integración, widget tests y validación en dispositivo Android físico.
    - Generación de APK firmado de producción (`NEXORA-Android.apk`) + `SHA256SUMS.txt` listo para publicar bajo tag `mobile-v1.0.0`.
- **Criterios de aceptación:** Prueba real de actualización `mobile-v1.0.0` → `mobile-v1.0.1` en Android instalando sobre la versión anterior sin perder `nexora.db`, adjuntos ni claves en Keystore; prueba final de intercambio `.zip` bidireccional con NEXORA Desktop `v1.4.x`.

---

## 6. Criterios de calidad y auditoría de NEXORA Mobile

Cada fase (`M0`–`M7`) seguirá el mismo rigor técnico que NEXORA Desktop:
- Cobertura unitaria **≥ 85 %** en `lib/domain/` y `lib/application/`.
- `flutter analyze` con **0 warnings/errors** y `dart format --output=none --set-exit-if-changed .`.
- Verificación obligatoria de fronteras arquitectónicas (`domain/` sin dependencias de Flutter ni SQLite).
- Pruebas reales de regresión en dispositivo/emulador Android antes de cerrar las fases críticas (`M0`, `M1`, `M6`, `M7`).
