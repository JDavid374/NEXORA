# NEXORA Desktop — Mejoras y Ajustes Posteriores a Fase 8

Este documento registra las mejoras de experiencia de usuario y rendimiento identificadas durante las pruebas reales de empaquetado e instalación de **NEXORA Desktop v1.4.0**, programadas para implementarse en una iteración posterior sin mezclarlas con las correcciones bloqueantes del instalador.

---

## 1. AssisGo — Adjuntos por Drag & Drop y Pegar desde el Portapapeles
- **Situación actual:** Para adjuntar documentos o imágenes en el chat de AssisGo es obligatorio pulsar el botón `+` y elegir el archivo desde el explorador.
- **Mejora propuesta:**
  - Permitir **pegar imágenes directamente con `Ctrl+V`** en el cuadro de texto del chat (tanto en el panel lateral como en la pestaña AssisGo de Intelligence).
  - Permitir **arrastrar y soltar (Drag & Drop)** archivos e imágenes directamente sobre el área del chat con un indicador visual de zona de soltado.

## 2. AssisGo — Indicador de progreso al procesar imágenes (OCR)
- **Situación actual:** Al adjuntar y enviar una imagen que requiere lectura por OCR, la interfaz se siente temporalmente congelada/atascada mientras Tesseract procesa el texto.
- **Mejora propuesta:**
  - Ejecutar el procesamiento OCR de imágenes en un hilo secundario (`WorkerPool`) y mostrar el **modal de carga (`NexoraLoadingModal`)** (igual que al importar PDFs de horarios) con un mensaje claro como *«Leyendo texto de la imagen...»* para mantener la interfaz fluida y dar retroalimentación inmediata.

## 3. Tasks — Optimización de rendimiento al marcar instrucciones en Planes de Desarrollo
- **Situación actual:**
  - Al hacer clic en una instrucción individual de una jornada, hay un retardo perceptible antes de que aparezca marcada.
  - Al pulsar **«Marcar todas como completadas»**, la aplicación se traba momentáneamente porque ejecuta una transacción y una recarga completa de UI (`tasks_changed` + `refresh()`) **por cada instrucción** en bucle.
- **Mejora propuesta:**
  - Implementar un método por lotes (`toggle_all_journey_instructions` en repositorio y caso de uso) que actualice **todas** las instrucciones de la jornada en **una sola transacción SQLite** y emita **un único evento de refresco** al finalizar.
  - Optimizar `toggle_instruction` individual para evitar recargas redundantes del árbol completo de actividades cuando solo cambia un booleano de instrucción.

## 4. Inicio automático con Windows (Configuración + Instalador)
- **Situación actual:** La aplicación no ofrece una opción integrada para arrancar automáticamente al iniciar sesión en Windows.
- **Mejora propuesta:**
  - Agregar en **Configuración** un interruptor *«Iniciar NEXORA automáticamente al encender el equipo»* (gestionando la clave de usuario `HKCU\Software\Microsoft\Windows\CurrentVersion\Run`, sin requerir permisos de administrador) con opción de iniciar minimizado en la bandeja del sistema.
  - Agregar la misma casilla opcional durante el proceso de instalación.
