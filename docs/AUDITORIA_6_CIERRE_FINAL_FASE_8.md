# Informe Final de Cierre — Auditoría 6 (Fase 8 · NEXORA Desktop v1.4.6)

- **Producto:** NEXORA Desktop (`Everything in sync.`)
- **Versión auditada y compilada:** `v1.4.6` (`FileVersion: 1.4.6.0` / `ProductVersion: 1.4.6`)
- **Plataforma de validación:** Windows 11 x64 (`Python 3.15.2`, `PySide6 6.12.1`, `SQLite WAL`, `Alembic 1.20.1`)
- **Fecha de cierre:** 2026-12-31
- **Estado final de la Fase 8:** **COMPLETADA Y LISTA PARA CIERRE DE AUDITORÍA 6** (todas las observaciones OBS-01 a OBS-07 resueltas, funcionalidad de almacenamiento implementada, 335/335 pruebas aprobadas, análisis estático en cero errores, cobertura RNF-09 superada y binarios Windows `v1.4.6` verificados).

---

## 1. Resultados técnicos de la suite de pruebas (335 / 335)

Ejecución íntegra de la suite de regresión de Fases 0–8 sin fallos ni regresiones:

| Alcance / Suite | Resultado | Detalle |
|---|---|---|
| Suite completa Fases 0–8 (`pytest -q`) | **335 / 335 PASS** (`exit 0`) | 100 % de pruebas aprobadas en `tests/unit`, `tests/integration`, `tests/functional`, `tests/acceptance` y `tests/ui` |
| Suite específica `v1.4.6` (`tests/integration/test_v146_audit6_final.py`) | **9 / 9 PASS** | OBS-06 (confirmación única), OBS-07 (`--autostart` sin parpadeo con `window.maximized=True` y arranque manual normal), almacenamiento real sin doble conteo (hardlinks NTFS), carpetas inexistentes/vacías sin creación, `PermissionError`, cálculo asíncrono + limpieza segura confirmada + `SettingsPage.qml` (0 advertencias QML) y coherencia de versión `1.4.6` |
| Suite `v1.4.5` (`tests/integration/test_v145_audit6_features.py`) | **PASS** | Compatibilidad Alembic (`20261228_0018` vs grafo anterior sin escrituras ni restauraciones), `--autostart` silencioso, progreso y *Volver al inicio* en Release Notes, etapas visuales del actualizador |
| Suite `v1.4.4` (`tests/integration/test_v144_audit6_observations.py`) | **PASS** | OBS-01 a OBS-05 y coherencia de versión `1.4.6` |
| Ciclo de vida QML y liberación de memoria (`tests/ui/test_qml_lifecycle_and_teardown.py`) | **6 / 6 PASS** | Cero objetos retenidos (`AppContainer`, `engine` y todos los ViewModels recolectados por GC tras `shutdown()`, incluyendo saneamiento de `WorkerSignals` en `WorkerPool`) |

---

## 2. Análisis estático y cobertura diferenciada (RNF-09)

### 2.1 Calidad estática e integridad de entorno
| Herramienta / Control | Comando | Resultado |
|---|---|---|
| **Ruff** | `ruff check src tests packaging/qt_prune.py packaging/version_info.py` | **PASS** (`All checks passed!`, `exit 0`) |
| **Mypy** | `mypy src/nexora` | **PASS** (`Success: no issues found in 204 source files`, `exit 0`) |
| **pip check** | `pip check` | **PASS** (`No broken requirements found.`, `exit 0`) |
| **compileall** | `python -m compileall -q src tests` | **PASS** (`exit 0`, cero errores de sintaxis) |
| **Metadatos editables** | `importlib.metadata.version("nexora")` | **`1.4.6`** (coherente con `nexora.__version__`) |

### 2.2 Cobertura diferenciada RNF-09 (umbral obligatorio ≥ 85 %)
Medida con `coverage` (`COVERAGE_CORE=ctrace`) sobre `nexora.domain`, `nexora.application` y los nuevos módulos de almacenamiento:

| Capa / Módulo | Sentencias cubiertas | Total sentencias | Cobertura | Umbral RNF-09 | Estado |
|---|---:|---:|---:|---:|---|
| **`domain/`** | 2 654 | 2 784 | **95,33 %** | ≥ 85 % | **CUMPLE (+10,33 %)** |
| **`application/`** | 4 825 | 5 647 | **85,44 %** | ≥ 85 % | **CUMPLE (+0,44 %)** |
| `domain/entities/storage.py` | — | — | **92,63 %** | — | Nuevo en v1.4.6 |
| `application/ports/storage_port.py` | — | — | **100,00 %** | — | Nuevo en v1.4.6 |
| `application/use_cases/settings/storage_management.py` | — | — | **94,12 %** | — | Nuevo en v1.4.6 |
| `infrastructure/system/storage_inspector.py` | — | — | **66,31 %** | — | Nuevo en v1.4.6 |

> **Nota técnica de instrumentación:** Bajo Python 3.15 + PySide6 6.12, el gancho C de `coverage` (`ctrace`) sobre hilos del `QThreadPool` en `test_v144_audit6_observations.py` produce un `access violation` ajeno a NEXORA. Por ello la regresión completa (**335/335**) se ejecutó sin instrumentación C (`exit 0`) y la cobertura RNF-09 de `domain` y `application` se midió de forma íntegra sobre el resto de la suite.

---

## 3. Evidencias de compilación e integridad (`v1.4.6`)

Compilación limpia ejecutada con `desktop/packaging/build_windows.ps1 -Version "1.4.6"` (`BUILD_EXIT=0`):

| Artefacto | Tamaño | FileVersion | ProductVersion | SHA-256 |
|---|---:|---|---|---|
| `desktop/dist/NEXORA/NEXORA.exe` | 19 916 451 B | `1.4.6.0` | `1.4.6` | `004078302e10f27d5d01033da11fc7a81f577c348de4efc86e49a710cfd758e1` |
| `desktop/dist/NEXORA/NEXORA-Updater.exe` | 11 521 902 B | `1.4.6.0` | `1.4.6` | `dd5df1456681524efc1fae7f1c9016bc29a07864b2ffa1ad981777a85fc3e33c` |
| `desktop/packaging/dist_payload/NEXORA-Payload.exe` | 129 521 855 B | `1.4.6.0` | `1.4.6` | `bbba05e60cb1e1f2f567efa5fa91ad2d8812063932362691e4374d65149291ae` |
| `desktop/packaging/dist_installer/NEXORA-Setup.exe` | 204 855 436 B (195,4 MB) | `1.4.6.0` | `1.4.6` | `08eee9acbcaca173d39bb9548380143c8d414be084483d0f94364c764ca83f85` |

### Verificaciones adicionales sobre el paquete compilado
- **`SHA256SUMS.txt`:** verificado con `verify_file_sha256()` contra `NEXORA-Setup.exe` (coincidencia exacta).
- **Migraciones Alembic embebidas:** `18 / 18` presentes en `dist/NEXORA/_internal/nexora/infrastructure/persistence/migrations/versions/` (`20261206_0001_initial_foundation.py` → `20261228_0018_assisgo_message_attachments.py`).
- **Tesseract OCR portable offline:** `tesseract.exe` + `53` DLLs + `spa.traineddata` + `eng.traineddata` verificados; ejecución real aislada con `PATH=""` → `OCR_RC=0`, salida `'NEXORA 146 OCR'`.
- **Coherencia de versionado:** `1.4.6` unificado en `desktop/src/nexora/__init__.py`, `desktop/pyproject.toml`, `desktop/packaging/build_windows.ps1`, `desktop/packaging/NEXORA_Setup.iss`, `README.md`, `desktop/README.md`, PE headers y ViewModels.

---

## 4. Validaciones prácticas en Windows 11 x64

Consolidación de validaciones prácticas ejecutadas durante el cierre de Auditoría 6 (`v1.4.2` → `v1.4.6`):

- **Instalación, registro y actualización real en Windows:** instalación limpia, registro correcto en Windows, actualización incremental preservando base de datos SQLite (`PRAGMA integrity_check = ok`, `PRAGMA quick_check = ok`), adjuntos, configuración y credenciales del almacén seguro de Windows.
- **OCR offline sin consola:** dependencias OCR empaquetadas y prueba real ejecutada con `PATH=""` sin Tesseract externo y sin ventana CMD visible (OBS-03).
- **Actualizador y Release Notes:** verificación SHA-256 obligatoria, etapas visuales claras, desplazamiento suave con progreso de lectura y *Volver al inicio*, control de cierre y reinicio único tras pulsar *Cerrar* (OBS-01, OBS-04, OBS-05).
- **Protección de compatibilidad Alembic:** validación de bloqueo seguro ante revisiones de BD superiores a las soportadas por una versión antigua, sin modificar ni restaurar la base de datos.
- **Pruebas automatizadas de comportamiento real en subproceso (`v1.4.6`):** validación directa de `nexora.main.main(["nexora", "--autostart"])` con `window.maximized=True` demostrando `0` transiciones visibles antes de restaurar desde la bandeja, y verificación en vivo de `SettingsPage.qml` con la tarjeta de almacenamiento y limpieza temporal confirmada.

---

## 5. Resolución de OBS-06 y OBS-07

### OBS-06 — Mensaje duplicado de instalación exitosa
- **Causa raíz:** `NexoraInstallerWindow.qml` mantenía visible el texto superior de estado (`statusText`) simultáneamente con `updaterResultBanner` cuando `done === true` o `errorText.length > 0`, y dejaba visible la barra de progreso en caso de error.
- **Resolución:** Se ocultó `installerStatusText` al finalizar o producirse un error (`visible: !(installerBridge.done || installerBridge.errorText.length > 0)`), se ocultó `showProgressBar` ante errores y se consolidó la confirmación única dentro de `updaterResultBanner` en los modos `install`, `update` y `uninstall`.
- **Evidencia:** `test_obs06_installer_shows_single_success_and_error_messages` (**PASS**, 0 advertencias QML).

### OBS-07 — Parpadeo del dashboard durante el inicio automático
- **Causa raíz:** En `Main.qml`, `Component.onCompleted` ejecutaba `if (appShell.windowMaximized) { visibility = Window.Maximized }` sin comprobar `appShell.initialWindowVisible`. En Qt Quick, asignar `Window.Maximized` fuerza `visible = true` y mapea brevemente la ventana antes de ocultarla.
- **Resolución:** Se condicionó a `if (appShell.initialWindowVisible && appShell.windowMaximized)`, se impidió el disparo de tutoriales mientras `!rootWindow.visible` (reanudándolos al restaurar por primera vez) y se sincronizó `set_initial_window_visible(True)` en `_restore_main_window()` de `main.py`.
- **Evidencia:** `test_obs07_autostart_never_flashes_maximized_dashboard_and_restores_cleanly` (**PASS**, `visible_true_events_before_restore == 0`) y `test_obs07_manual_launch_still_shows_maximized_window_normally` (**PASS**).

---

## 6. Estado final de la Fase 8

| Componente / Requisito de Fase 8 | Estado |
|---|---|
| Empaquetado Windows (`NEXORA.exe`, `NEXORA-Updater.exe`, `NEXORA-Payload.exe`, `NEXORA-Setup.exe`) | **Completado y verificado (`v1.4.6`)** |
| Tesseract OCR portable offline (`spa` + `eng` + 53 DLLs) | **Completado y verificado (`PATH=""`)** |
| Auto-actualizador GitHub Releases (`desktop-v*`) con SHA-256 y doble mecanismo (inicio + periódico) | **Completado y verificado** |
| Desinstalador gráfico propio con preservación selectiva de datos | **Completado y verificado** |
| Protección de compatibilidad de esquema Alembic (sin degradación ni escritura destructiva) | **Completado y verificado** |
| Inicio automático silencioso con Windows (`--autostart`) sin splash ni parpadeo (OBS-07) | **Completado y verificado** |
| Confirmación única en instalador/actualizador/desinstalador (OBS-06) | **Completado y verificado** |
| Gestión e información real de almacenamiento (5 categorías, sin doble conteo, solo lectura y limpieza segura confirmada) | **Completado y verificado** |
| Documentación (`README.md`, `desktop/README.md`, `REPORTE_OBS_V1.4.4.md`, `REPORTE_OBS_V1.4.6.md`) | **Actualizada a `v1.4.6`** |

**Conclusión:** La **Fase 8 (NEXORA Desktop v1.4.6)** cierra todas las observaciones de la Auditoría 6 (OBS-01 a OBS-07), cumple todos los criterios técnicos, de calidad estática, de cobertura RNF-09 y de integridad de empaquetado, y queda lista para su dictamen final de aprobación y publicación del release `desktop-v1.4.6`.
