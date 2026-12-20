# NEXORA v1.2.1 — Registro de Regularización Técnica (Fases 1 y 2)

> **Estado:** Regularización completada · **O-01, O-02 y O-03 CERRADAS Y VERIFICADAS** · Suite completa: `202 passed` (`0 failed`, `0 skipped`, `0 warnings`).

---

## Resumen de Observaciones Resueltas

| ID | Observación | Estado | Evidencia principal |
|---|---|---|---|
| **O-01** | Migraciones y persistencia | **CERRADA (APROBADA)** | `test_database_migrations.py` (6/6) · cadena `0001`–`0012` paso a paso |
| **O-02** | Validación de OCR real | **CERRADA (APROBADA)** | `test_phase1_real_ocr_integration.py` (7/7) · Tesseract `v5.4.0.20240606` (`spa`/`eng`) |
| **O-03** | Interfaz de escritorio | **CERRADA (APROBADA)** | `tests/ui/` (17/17) + validación manual Windows (33/33) + `O03-H07` (4/4) |

---

## Detalle por Observación

### O-01 — Migraciones y Persistencia
- **Alcance:** Verificación integral de la cadena Alembic (`20261206_0001` → `20261216_0012`) sin modificar migraciones históricas ni código de producción.
- **Mejoras aplicadas en `tests/integration/test_database_migrations.py`:**
  - Validación individual de cada una de las 12 revisiones (`0001` a `0012`) comprobando `alembic_version`, `PRAGMA integrity_check`, `PRAGMA foreign_key_check` y preservación del 100 % de columnas y filas en las 15 tablas de Fases 0–2 (más `borradores_generacion_horario` desde `0009`).
  - Paridad exacta entre SQLite y `Base.metadata`, validando que las únicas tablas adicionales sean las 3 tablas de archivo `sync_legacy_0011_*_archive`.
  - Pruebas de rollback/restauración automática ante migraciones fallidas y claves foráneas huérfanas.

### O-02 — Validación del OCR Real
- **Entorno verificado:** Tesseract OCR `v5.4.0.20240606` (idiomas `spa`, `eng`, `osd`) + `pytesseract==0.3.13` como dependencia **opcional** (los PDFs digitales nativos continúan 100 % vectoriales con `0` llamadas OCR).
- **Correcciones implementadas:**
  - `ocr_fallback.py`: autodetección de `tesseract.exe` en Windows, inyección segura por hilo de `TESSDATA_PREFIX`, fallback controlado `spa → eng`, preprocesamiento por luminancia (`gray > 155`) y manejo limpio de errores (`CORRUPT_PDF`, `UNREADABLE_IMAGE`, `OCR_LANGUAGE_MISSING`, `OCR_EXECUTION_ERROR`).
  - `academusoft_parser.py`: agrupación `_group_ocr_words_to_spans` por centro vertical y proximidad horizontal filtrando bordes de tabla (`|`, `—`).
  - `import_academic_offer.py` (**O02-H01**): validación estricta de periodo académico (`YYYY-1` / `YYYY-2`) antes de abrir transacción SQLite, rechazando periodos `DESCONOCIDO` o vacíos con `INVALID_ACADEMIC_PERIOD` sin persistir registros fantasma.
  - `planner_import_vm.py`, `activity_document_extractor.py` y `schedule_pdf_importer.py`: prevención de falsos éxitos (`WARNING` en lugar de `SUCCESS`), OCR opcional para PDFs escaneados en Tasks y diagnóstico diferenciado para PDFs escaneados/corruptos.

### O-03 — Interfaz de Escritorio (QML y Windows Real)
- **Correcciones y cobertura automatizada:**
  - **O03-H01 (`NexoraLoadingModal.qml`):** asociado explícitamente a `Overlay.overlay` con `focus: true`, bloqueando `Escape`, `Tab` y atajos durante cargas modales.
  - **O03-H02 (`PlannerMyScheduleView.qml`):** botón de confirmación irreversible *"Eliminar"* en `deleteSchedulePopup` actualizado a `variant: "danger"`.
  - **O03-H03 (`test_audit4_pre_verification.py` + `test_phase1_phase2_desktop_interactions.py`):** incorporación de `PlannerShellPage.qml` al barrido global `qInstallMessageHandler` (6 módulos, pestañas, subvistas, 25 `NexoraPopup` con `0` warnings QML/Qt).
  - **O03-H04 (`PlannerShellPage.qml`):** etiqueta `"Fases 1–3 · Ingesta, HiGHS y Calendario"` documentada como fiel al alcance estructural del módulo.
  - **O03-H06 (`TasksShellPage.qml`):** `WheelHandler` dedicado en `hourScrollList` y `minuteScrollList` de `timePickerPopup` (`32 px` = 1 fila exacta por tic de rueda).
  - **O03-H07 (`main.py` + `test_window_geometry_restoration.py`):** corrección de `apply_saved_window_geometry()` exigiendo coherencia `AND` entre `isVisible()`, `visibility() == Maximized` y `windowState() & WindowMaximized`, evitando encoger ventanas ya maximizadas al arrancar y preservando la restauración desde bandeja.
- **Validación gráfica real en Windows:**
  - **O03-H05:** `33/33` comprobaciones satisfactorias (renderizado, DPI, temas, tipografías, animaciones, `reducedMotion`, scroll, diálogos nativos, exportaciones, bandeja y cierre).
  - **O03-H07:** `4/4` escenarios gráficos reales aprobados (arranque maximizado + 1 clic restaurar, bandeja maximizada, arranque restaurado y alternancia continua).

---

## Validación Final Integral

- **Snapshot validado:** `NEXORA_Snapshot_Completo_Regularizacion_Fases1_2_Final.zip` (`289` archivos · SHA-256: `0fb97ee404f518eef448008f2df2481ce6c98b91c1a51a954c229d3ad4f5e929`)
- **`pytest -q`:** `202 passed` (`0 failed`, `0 skipped`, `0 warnings`)
- **`ruff check src tests`:** `All checks passed!`
- **`mypy src/nexora`:** `Success: no issues found in 177 source files`
- **`pip check`:** `No broken requirements found.`
