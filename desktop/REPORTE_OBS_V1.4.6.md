# Reporte de Observaciones Corregidas — NEXORA Desktop v1.4.6

> **Estado:** Implementado y validado técnicamente. **Candidato a auditoría independiente y validación práctica en Windows.**

Este documento registra las observaciones corregidas en **NEXORA Desktop v1.4.6** (complementando el registro histórico de [REPORTE_OBS_V1.4.4.md](REPORTE_OBS_V1.4.4.md)) y la incorporación de la sección de **gestión e información de almacenamiento**.

---

## OBS-06 — Mensaje duplicado de instalación exitosa

- **Síntoma detectado (v1.4.5):** Al finalizar la instalación de NEXORA, el mensaje *«¡NEXORA se ha instalado correctamente!»* aparecía duplicado en la ventana del instalador.
- **Causa raíz:** En `src/nexora/presentation/qml/components/NexoraInstallerWindow.qml`, al pasar a `done === true` o `errorText.length > 0`, el texto superior de estado (`statusText`) continuaba visible simultáneamente junto con `updaterResultBanner` (que también mostraba `statusText` / `errorText`), y la franja inferior de progreso no se ocultaba ante error.
- **Corrección aplicada:**
  - Se asignó `objectName: "installerStatusText"` al texto superior y se condicionó su visibilidad a `!(installerBridge.done || installerBridge.errorText.length > 0)`.
  - `showProgressBar` ahora se oculta automáticamente cuando `installerBridge.done` o `installerBridge.errorText.length > 0`.
  - La confirmación final (y cualquier mensaje de error) se muestra **una sola vez** dentro de `updaterResultBanner` en los modos `install`, `update` y `uninstall`.
- **Verificación:** `test_obs06_installer_shows_single_success_and_error_messages` en `tests/integration/test_v146_audit6_final.py` (**PASS**).

---

## OBS-07 — Parpadeo del dashboard durante el inicio automático con Windows

- **Síntoma detectado (v1.4.5):** Al arrancar con `--autostart`, el splash se omitía y NEXORA quedaba en la bandeja del sistema, pero el dashboard aparecía brevemente durante unos milisegundos antes de ocultarse.
- **Causa raíz:** En `src/nexora/presentation/qml/Main.qml`, aunque `visible` estaba vinculado a `appShell.initialWindowVisible` (`false` en `--autostart`), `Component.onCompleted` ejecutaba incondicionalmente:
  ```qml
  if (appShell.windowMaximized) {
      visibility = Window.Maximized
  }
  ```
  En Qt Quick (`QQuickWindow`), asignar `Window.Maximized` fuerza `visible = true` y mapea la ventana en Windows antes de que `main.py` ejecute `hide()`.
- **Corrección aplicada:**
  - En `Main.qml`, `visibility = Window.Maximized` solo se aplica cuando `appShell.initialWindowVisible && appShell.windowMaximized`.
  - En `Main.qml`, `tutorialTriggerTimer` no abre tutoriales mientras `!rootWindow.visible`, y `onVisibleChanged` reanuda el tutorial pendiente únicamente cuando el usuario abre o restaura la ventana.
  - En `src/nexora/main.py`, durante `--autostart` con bandeja disponible, la ventana permanece oculta durante todo el arranque; al restaurar desde la bandeja (`_restore_main_window`), se establece `shell_vm.set_initial_window_visible(True)` antes de restaurar la geometría y el estado maximizado.
  - El arranque manual conserva sin cambios el splash y la apertura normal.
- **Verificación:** `test_obs07_autostart_never_flashes_maximized_dashboard_and_restores_cleanly` (0 transiciones visibles con `window.maximized=True`) y `test_obs07_manual_launch_still_shows_maximized_window_normally` en `tests/integration/test_v146_audit6_final.py` (**PASS**).

---

## Saneamiento adicional — Liberación de `WorkerSignals` (regresión QML-02)

- **Hallazgo:** Al incorporar el cálculo asíncrono de almacenamiento al cargar `SettingsPage.qml`, una señal pendiente en `WorkerPool` retenía referencias a `shell_vm` y `settings_vm` tras `shutdown()` en `test_qml02_callbacks_and_signal_wiring_work_before_shutdown_and_collect_after`.
- **Corrección aplicada:** En `src/nexora/presentation/viewmodels/base_viewmodel.py` se desconectan y liberan (`disconnect()` + `deleteLater()`) las señales `WorkerSignals` al finalizar cada tarea, y en `src/nexora/bootstrap.py` se drenan los eventos pendientes tras `worker_pool.shutdown()`.
- **Verificación:** `tests/ui/test_qml_lifecycle_and_teardown.py` (**6/6 PASS**).

---

## Funcionalidad incorporada en v1.4.6 — Gestión e información de almacenamiento

- **Arquitectura:** `domain/entities/storage.py` → `application/ports/storage_port.py` → `application/use_cases/settings/storage_management.py` → `infrastructure/system/storage_inspector.py` → `presentation/viewmodels/settings_vm.py` → `presentation/qml/pages/settings/SettingsPage.qml`.
- **Categorías reales (sin doble conteo por inodo NTFS):** Modelos de IA, Adjuntos, Copias de seguridad, Caché, Base de datos y configuración, más total usado por NEXORA y espacio disponible en disco (`shutil.disk_usage()`).
- **Seguridad:** solo lectura al consultar (no crea, mueve ni elimina archivos), tolerancia a `PermissionError`/`OSError`, cálculo asíncrono en `WorkerPool` y limpieza temporal opcional (`updates`, `exports`, `cache`) protegida con confirmación explícita (`confirmClearCachePopup`).

---

## Resumen de validación técnica

| Control | Resultado |
|---|---|
| `pytest -q` (suite completa Fases 0–8) | **335 / 335 PASS** (`exit 0`) |
| `tests/integration/test_v146_audit6_final.py` | **9 / 9 PASS** |
| Cobertura RNF-09 — `domain` | **95,33 %** (umbral ≥ 85 %) |
| Cobertura RNF-09 — `application` | **85,44 %** (umbral ≥ 85 %) |
| `ruff` / `mypy` (204 archivos) / `pip check` / `compileall` | **0 errores** |
| `NEXORA-Setup.exe` (`1.4.6.0`) | SHA-256 `08eee9acbcaca173d39bb9548380143c8d414be084483d0f94364c764ca83f85` |
