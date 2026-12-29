# Reporte de Correcciones — NEXORA Desktop v1.4.4 (OBS-01 a OBS-05)

Consolidado de las 5 observaciones detectadas durante las validaciones prácticas de `v1.4.2` y `v1.4.3`, corregidas y verificadas en **NEXORA Desktop v1.4.4** (Auditoría 6 — Fase 8).

---

## Resumen

| ID | Área | Descripción | Estado |
|---|---|---|---|
| **OBS-01** | Actualizador (UI) | Velocidad excesiva del scroll en Release Notes | Corregida y verificada |
| **OBS-02** | AssisGo | Pérdida de archivos adjuntos al reenviar mensajes | Corregida y verificada |
| **OBS-03** | OCR offline | Aparición fugaz de una ventana CMD durante el procesamiento OCR | Corregida y verificada |
| **OBS-04** | Actualizador (UI) | Estado incorrecto del botón durante la transición al instalador | Corregida y verificada |
| **OBS-05** | Actualizador | Cierre automático prematuro y reinicio sin esperar al botón «Cerrar» | Corregida y verificada |

---

## Detalle de cada observación

### OBS-01 — Velocidad excesiva del scroll en Release Notes
- **Causa raíz:** La aplicación configura globalmente `setWheelScrollLines(8)` y el panel de Release Notes en `Main.qml` usaba un `ScrollView` de `200 px` sin control propio de rueda, desplazando casi toda la altura visible por cada movimiento.
- **Solución:** Se reemplazó el `ScrollView` por un `Flickable` (`releaseNotesFlickable`) con `ScrollBar.vertical` interactivo y un `WheelHandler` dedicado (`wheelStepPx = 36 px` por muesca estándar de `120` y escalado suave `0.5` para touchpad), manteniendo el recorrido vertical completo y el formato Markdown.
- **Archivos:** `src/nexora/presentation/qml/Main.qml`.
- **Prueba:** `test_obs01_release_notes_scroll_is_progressive_and_covers_full_content`.

### OBS-02 — Pérdida de archivos adjuntos al reenviar mensajes en AssisGo
- **Causa raíz:** `AssisGoViewModel.sendMessage()` descartaba la lista de adjuntos tras el turno y solo se guardaba el texto visual `📎 nombre` en `MensajeConversacion.contenido`, sin persistir referencias ni copias gestionadas. Al reenviar, se enviaba únicamente el texto.
- **Solución:**
  - Se añadieron `AssisGoMessageAttachmentRef`, los metadatos opcionales en `AssisGoAttachmentContext` (`source_path`, `mime_type`, `sha256`, `size_bytes`) y `adjuntos` en `MensajeConversacion`.
  - Se agregó la migración Alembic no destructiva `20261228_0018_assisgo_message_attachments.py` (`adjuntos_json TEXT NOT NULL DEFAULT '[]'` en `mensajes_conversacion`).
  - Se persisten copias gestionadas deduplicadas por SHA-256 en `attachments/assisgo/` (incluidas en los respaldos ZIP).
  - `prepare_resend_message()` recupera el mensaje original **antes** de truncar, verifica existencia y accesibilidad real de lectura (`open("rb")`), re-procesa uno o múltiples adjuntos sin duplicaciones ni mezcla con el compositor, y si alguno falta o no es accesible informa el error conservando el mensaje original intacto.
- **Archivos:**
  - `src/nexora/domain/entities/assisgo.py`
  - `src/nexora/application/ports/repositories.py`
  - `src/nexora/application/use_cases/assisgo/execute_assisgo_turn.py`
  - `src/nexora/application/use_cases/assisgo/manage_conversations.py`
  - `src/nexora/infrastructure/persistence/database/orm_models.py`
  - `src/nexora/infrastructure/persistence/migrations/versions/20261228_0018_assisgo_message_attachments.py`
  - `src/nexora/infrastructure/persistence/repositories/assisgo_repo.py`
  - `src/nexora/bootstrap.py`
  - `src/nexora/presentation/viewmodels/assisgo_vm.py`
  - `src/nexora/presentation/qml/pages/assisgo/AssisGoChatPanel.qml`
- **Pruebas:**
  - `test_obs02_resend_without_and_with_single_attachment_preserves_content_and_metadata`
  - `test_obs02_resend_multiple_attachments_deduplication_and_composer_isolation`
  - `test_obs02_resend_missing_and_inaccessible_attachments_handled_safely`

### OBS-03 — Aparición fugaz de una ventana CMD durante el procesamiento OCR
- **Causa raíz:** `pytesseract.get_languages()` ejecuta `subprocess.run([tesseract_cmd, "--list-langs"], ...)` sin `CREATE_NO_WINDOW` ni `STARTUPINFO(SW_HIDE)`, y `pytesseract.subprocess_args()` tampoco aplicaba `CREATE_NO_WINDOW` en Windows.
- **Solución:** Se implementaron `_windows_no_window_subprocess_kwargs()` y `_silent_pytesseract_subprocess()` para ejecutar `--list-langs`, `image_to_string` e `image_to_data` con `CREATE_NO_WINDOW` + `STARTF_USESHOWWINDOW` / `SW_HIDE`, preservando el Tesseract portable offline.
- **Archivos:** `src/nexora/infrastructure/pdf/ocr_fallback.py`.
- **Prueba:** `test_obs03_ocr_subprocesses_hide_console_and_preserve_portable_offline_ocr`.

### OBS-04 — Estado incorrecto del botón durante la transición al instalador
- **Causa raíz:** Al finalizar la descarga, `_on_ok` desactivaba `downloadingUpdate` antes de que `NEXORA-Setup.exe` abriera su ventana, haciendo que el botón volviera a mostrar «Actualizar ahora» habilitado durante varios segundos.
- **Solución:** Se añadió el estado `preparingInstaller` (`updateBusy = downloadingUpdate || preparingInstaller` y `updateActionLabel`: `"Descargando..."` → `"Iniciando instalador..."` → `"Actualizar ahora"`), bloqueando los botones del diálogo y las ejecuciones duplicadas. Si falla el lanzamiento (`OSError`) o el proceso hijo termina con error, se restaura el botón y se informa el error claramente.
- **Archivos:** `src/nexora/presentation/viewmodels/settings_vm.py`, `src/nexora/presentation/qml/Main.qml`.
- **Prueba:** `test_obs04_update_button_transitions_to_preparing_installer_blocks_duplicates_and_handles_errors`.

### OBS-05 — Control del cierre del Updater y reinicio único de NEXORA
- **Causa raíz:** El worker ejecutaba `self._launch_nexora_exe()` automáticamente antes de finalizar y `_apply_worker_state()` programaba `QTimer.singleShot(1600, self.closeApp)`. Además, el cierre con la **X** de Windows no compartía la lógica con el botón «Cerrar».
- **Solución:** Se eliminaron el relanzamiento prematuro y el cierre automático por temporizador. Tras completarse la actualización, el actualizador permanece abierto mostrando **«Cerrar»**. Tanto «Cerrar» (`closeApp()`) como la **X** de Windows (`onWindowClosing()`) comparten la ruta idempotente `finalize_close_and_relaunch()` + `launch_nexora_once()` (protegida con `threading.Lock`), reiniciando `NEXORA.exe` una sola vez tras cerrar la ventana y nunca ante un fallo de instalación.
- **Archivos:** `src/nexora/updater/app.py`, `src/nexora/presentation/qml/components/NexoraInstallerWindow.qml`.
- **Prueba:** `test_obs05_updater_stays_open_and_relaunches_once_on_close_or_x_never_on_error`.

---

## Validación y artefactos v1.4.4

- **Suite de pruebas:** `318 / 318` aprobadas (incluye `tests/integration/test_v144_audit6_observations.py` con 8/8 aprobadas).
- **Cobertura RNF-09:** `domain` **95.60%**, `application` **86.11%** (combinado **89.18%**).
- **Calidad estática:** `ruff` (0 errores), `mypy` (0 errores en 200 archivos), `pip check` (0 conflictos).
- **Metadatos Win32 PE:** `NEXORA.exe`, `NEXORA-Updater.exe`, `NEXORA-Payload.exe` y `NEXORA-Setup.exe` reportan `FileVersion: 1.4.4.0` y `ProductVersion: 1.4.4`.
- **Artefactos finales:**
  - `NEXORA-Setup.exe` (`204,830,101 bytes`) — SHA-256: `ffa1d1295c3eb104ddcfdda8a7c85a7fa655afeb10b44448e133dc2439c2a4f0`
  - `SHA256SUMS.txt` (`84 bytes`) — SHA-256: `29ecb307f75e19ae8227bec62250459abcd7fd02abcb7793a51dde59f2165785`
