# NEXORA Mobile — Plan de Auditorías de Implementación

**Documento de referencia:** puntos de control, agrupación de fases y reglas de auditoría para NEXORA Mobile.  
**Plataforma:** Flutter / Dart — Android como plataforma inicial, con base arquitectónica preparada para iOS.  
**Plan Maestro de referencia:** `PLAN_IMPLEMENTACION_NEXORA_MOBILE.md`.

**Propósito:** reducir las interrupciones durante la implementación de NEXORA Mobile mediante la agrupación de fases consecutivas y estrechamente relacionadas, sin perder control técnico, funcional ni de calidad.

---

## 1. Organización general de las auditorías

El desarrollo de NEXORA Mobile se organizará en **cinco auditorías estratégicas**. Entre puntos de control, Antigravity podrá implementar las fases consecutivas incluidas en cada bloque, siempre que mantenga las pruebas y verificaciones continuas y no existan problemas bloqueantes.

| Punto de control | Fases incluidas | Alcance de la auditoría | Resultado esperado |
|---|---|---|---|
| **Auditoría 1** | **M0 + M1** | Fundamentos Flutter/Dart, arquitectura en cuatro capas, diseño visual, SQLite, configuración, contrato `.zip`, ingesta PDF, OCR ML Kit, parser Academusoft y matching histórico. | Base móvil estable y capacidad funcional de importar, procesar y persistir información académica. |
| **Auditoría 2** | **M2 + M3** | Generador de horarios, solver determinista, editor táctil, versionado, Mi Horario, calendario unificado, disponibilidad, carga diaria, recurrencias e ICS offline. | Núcleo académico y temporal integrado, con generación y gestión de horarios, eventos y disponibilidad. |
| **Auditoría 3** | **M4 + M5** | Tasks, subtareas, adjuntos, planes de desarrollo, replanificación, exportación PDF, Intelligence determinista, analítica, What-If e IA Cloud BYOK. | Ecosistema de productividad e inteligencia funcional e integrado con los datos reales de la aplicación. |
| **Auditoría 4** | **M6** | Sync iCalendar HTTPS, seguridad anti-SSRF/DNS, caché e idempotencia, WorkManager, AlarmManager, notificaciones y widgets Android. | Sincronización segura y servicios nativos de segundo plano verificados en Android. |
| **Auditoría 5** | **M7** | AssisGo Mobile, 23 herramientas, streaming, voz, cámara, confirmaciones anti-stale, auto-updater APK, QA integral, seguridad y release. | Producto consolidado, validado y preparado para distribución mediante `mobile-v1.0.0`. |

### Secuencia general

1. Fases **M0 y M1** → **Auditoría 1**.
2. Fases **M2 y M3** → **Auditoría 2**.
3. Fases **M4 y M5** → **Auditoría 3**.
4. Fase **M6** → **Auditoría 4**.
5. Fase **M7** → **Auditoría 5 — Cierre y release `mobile-v1.0.0`**.

**Importante:** agrupar fases para su implementación y auditoría no elimina las pruebas ni los controles individuales de cada fase. Cada fase debe mantener sus propias pruebas, verificaciones técnicas y criterios de aceptación. No se debe avanzar sobre una fase con errores bloqueantes que comprometan la siguiente.

---

## 2. Justificación de la agrupación

### Auditoría 1 — M0 + M1: fundamentos e ingesta académica

M0 establece la arquitectura, la persistencia y el contrato de intercambio de datos con Desktop. M1 utiliza esa base para incorporar la ingesta académica desde PDF y OCR.

La auditoría debe comprobar que la estructura técnica no se limite a existir, sino que permita importar, procesar, reconciliar y persistir información real. También debe verificar la compatibilidad bidireccional del respaldo `.zip` con NEXORA Desktop.

M2 queda fuera de este bloque porque el generador de horarios constituye un componente matemático y funcional suficientemente complejo para validarse dentro del siguiente bloque.

### Auditoría 2 — M2 + M3: Planner y calendario

El generador de horarios y el calendario comparten reglas y datos temporales. Su revisión conjunta permite comprobar la integración entre horarios, eventos, disponibilidad y carga diaria.

La auditoría debe verificar, entre otros aspectos, que la generación y edición de horarios respeten las reglas deterministas; que el calendario integre correctamente clases, eventos y bloqueos; y que las recurrencias, zonas horarias e intercambio ICS se comporten conforme a sus criterios de aceptación.

### Auditoría 3 — M4 + M5: Tasks e Intelligence

Intelligence utiliza información de actividades, planes y jornadas para producir analítica y recomendaciones. Por ello, resulta conveniente auditar ambos módulos en conjunto.

La auditoría debe comprobar el flujo completo de gestión y seguimiento de actividades, la preservación del progreso durante la replanificación, la exportación PDF y el funcionamiento de las ocho reglas deterministas, What-If e IA Cloud BYOK.

La IA no debe sustituir ni interferir con las validaciones deterministas de negocio.

### Auditoría 4 — M6: Sync y servicios nativos Android

M6 tendrá un punto de control independiente debido a su dependencia de capacidades específicas del sistema operativo y a sus requisitos de seguridad y ejecución en segundo plano.

La validación debe incluir pruebas reales en dispositivo o emulador Android, especialmente para Doze Mode, permisos, alarmas, notificaciones, widgets y recuperación de sincronizaciones. No basta con comprobar que las clases o integraciones nativas existan.

### Auditoría 5 — M7: AssisGo y lanzamiento

M7 integra transversalmente los módulos de la aplicación y completa la distribución mediante APK. Por ser el cierre del producto, requiere una auditoría integral.

Debe verificarse el funcionamiento de las 23 herramientas de AssisGo, las confirmaciones y protecciones anti-stale, la recuperación segura ante cierres inesperados, el auto-updater, la integridad SHA-256 y la actualización real de una versión instalada a otra sin pérdida de datos.

---

## 3. Las cinco reglas obligatorias

Estas reglas se aplican durante todas las fases y son obligatorias para Antigravity.

### Regla 1 — Pruebas continuas

Antigravity debe ejecutar las pruebas unitarias, de integración y widget tests, además de los analizadores y formateadores correspondientes, mientras implementa cada fase. No debe aplazar todas las verificaciones hasta el punto de auditoría.

Como controles generales del Plan Maestro, deben mantenerse:

- Cobertura unitaria **≥ 85 %** en `lib/domain/` y `lib/application/`.
- `flutter analyze` con **0 warnings/errors**.
- `dart format --output=none --set-exit-if-changed .` sin cambios pendientes.
- Verificación de fronteras arquitectónicas: `domain/` no debe depender de Flutter ni de SQLite.

Los controles específicos y criterios de aceptación de cada fase prevalecen y también deben cumplirse.

### Regla 2 — No avanzar ante errores bloqueantes

Si una fase presenta fallos que comprometen la siguiente, Antigravity debe corregirlos antes de continuar. No se debe construir sobre componentes inestables ni sobre errores conocidos que afecten la arquitectura, los datos, la seguridad o los flujos principales.

### Regla 3 — Auditoría basada en evidencias

En cada punto de control debe entregar evidencias verificables, como:

- Archivos creados y modificados.
- Resultados de las pruebas ejecutadas.
- Cobertura obtenida y áreas no cubiertas.
- Resultados de `flutter analyze` y `dart format`.
- Verificaciones de arquitectura y dependencias.
- Pruebas de integración y flujos end-to-end.
- Validaciones realizadas en dispositivo o emulador Android cuando correspondan.
- Errores encontrados y su resolución.
- Criterios de aceptación cumplidos y pendientes.
- Limitaciones conocidas y decisiones técnicas relevantes.

No basta con afirmar que una fase está terminada: debe demostrarlo.

### Regla 4 — No completar artificialmente

Una fase no se considera terminada solo porque existan sus archivos, clases, interfaces, servicios, integraciones o pantallas. Sus funcionalidades deben estar implementadas, conectadas y cumplir los criterios de aceptación definidos en el Plan Maestro.

Las pantallas deben estar conectadas con los casos de uso y la persistencia correspondiente. Las integraciones nativas deben probarse en el entorno que corresponda. Los resultados simulados no sustituyen las pruebas reales exigidas por los criterios de aceptación.

### Regla 5 — No acumular deuda técnica

Los problemas detectados durante una auditoría deben corregirse antes de autorizar el siguiente bloque de implementación. Toda desviación aceptada debe quedar documentada, justificada y acompañada de un plan de resolución cuando corresponda.

---

## 4. Criterios de atención especial por auditoría

Además de los criterios detallados en el Plan Maestro, cada auditoría debe prestar especial atención a los siguientes puntos.

### Auditoría 1 — M0 + M1

- Paridad exacta del esquema SQLite de 38 tablas y compatibilidad de configuración con Desktop.
- Importación y exportación real del respaldo `.zip` en ambas direcciones, con verificación SHA-256 y sin pérdida ni corrupción de datos.
- Extracción de texto PDF y OCR on-device con documentos e imágenes reales.
- Paridad del parser de Academusoft y de la reconciliación histórica con los casos de referencia.
- Preservación de ediciones manuales y rechazo de periodos fantasma o datos parciales no válidos.

### Auditoría 2 — M2 + M3

- Validez matemática determinista del generador y detección de conflictos.
- Ejecución del solver fuera del hilo de interfaz y respuesta de la UI.
- Preservación del versionado Planificado vs. Matriculado.
- Integración entre horarios, eventos, disponibilidad y motor de carga de seis niveles.
- Cobertura unitaria ≥ 85 % en disponibilidad y recurrencias, además de los controles generales.
- Conformidad de importación/exportación ICS con RFC 5545 y manejo de recurrencias, excepciones y zonas horarias.

### Auditoría 3 — M4 + M5

- Preservación de jornadas completadas, tiempo invertido y versiones previas durante la reorganización de planes.
- Confirmación explícita obligatoria para finalizar actividades.
- Flujo real de adjuntos, cámara/OCR y exportación PDF.
- Funcionamiento de las ocho reglas deterministas offline.
- Garantía de cero mutaciones SQLite durante `What-If preview()`.
- Funcionamiento completo con IA desactivada.
- Protección de API Keys en Android Keystore, respeto de `TokenBudgetGuard` y manejo de errores y cuotas de la IA Cloud.

### Auditoría 4 — M6

- Protección anti-SSRF y DNS rebinding en cada salto HTTP.
- Almacenamiento exclusivo de URLs secretas en Android Keystore.
- Caché ETag/Last-Modified, respuestas 304 e idempotencia de reconciliación.
- Recuperación segura de corridas de sincronización abandonadas.
- Verificación en dispositivo/emulador de WorkManager, AlarmManager y recordatorios con pantalla apagada.
- Ausencia de disparos espurios en eventos que cruzan medianoche.
- Actualización de widgets al modificar los datos.

### Auditoría 5 — M7

- Verificación de las 23 herramientas: 12 de lectura local sin peticiones HTTP externas ocultas y 11 de escritura con confirmación.
- Confirmaciones Antes/Después, reclamación atómica, `idempotency_key`, `state_fingerprint`, TTL, recibos de auditoría y recuperación tras cierre abrupto.
- Streaming SSE, dictado por voz, adjuntos y contexto desde notificaciones.
- Filtrado correcto de releases `mobile-v*`, timeout de consulta y funcionamiento offline.
- Verificación SHA-256 del APK y lanzamiento del instalador nativo.
- Prueba real de actualización `mobile-v1.0.0` → `mobile-v1.0.1` sin perder base de datos, adjuntos ni claves.
- Intercambio `.zip` bidireccional final con NEXORA Desktop v1.4.x.
- QA integral en dispositivo Android físico y generación del APK firmado de producción.

---

## 5. Condición para aprobar cada auditoría

Al terminar cada auditoría se emitirá uno de estos resultados:

- **APROBADA:** se cumplen los criterios de aceptación y existen evidencias suficientes. Se autoriza continuar con el siguiente bloque.
- **APROBADA CON OBSERVACIONES:** existen asuntos menores documentados que no comprometen la siguiente fase. Se autoriza continuar con seguimiento explícito.
- **NO APROBADA:** existen errores bloqueantes, criterios incumplidos o falta de evidencias. Antigravity debe corregir y volver a presentar el bloque antes de continuar.

La decisión de avanzar debe basarse en el estado real del software y no solamente en el porcentaje de tareas completadas.

---

## 6. Condiciones de cierre del proyecto

La Auditoría 5 es el punto de cierre de la implementación inicial de NEXORA Mobile. Para aprobarla deben existir evidencias de que:

1. Los módulos y flujos funcionales definidos en M0–M7 están implementados e integrados.
2. Se cumplen los controles generales de calidad, análisis estático y arquitectura.
3. Se han ejecutado las pruebas unitarias, de integración y widget tests correspondientes.
4. Se han realizado las validaciones reales en Android exigidas por el Plan Maestro.
5. El intercambio de datos `.zip` con NEXORA Desktop funciona bidireccionalmente.
6. El auto-updater verifica la integridad del APK y permite actualizar sin pérdida de datos.
7. Se ha generado el APK firmado `NEXORA-Android.apk` y su `SHA256SUMS.txt`, listos para publicarse bajo el tag `mobile-v1.0.0`.

La aprobación de esta auditoría autoriza considerar cerrada la implementación inicial y preparada la distribución de NEXORA Mobile, de acuerdo con el alcance del Plan Maestro.

---

## 7. Referencia al Plan Maestro

Este documento complementa el **Plan Maestro de Implementación Técnica, Funcional, Arquitectónica y Visual de NEXORA Mobile**. No sustituye sus especificaciones, dependencias, criterios de aceptación, requisitos funcionales ni no funcionales.

Si existe alguna diferencia, prevalecen el Plan Maestro y sus criterios técnicos aprobados. Este documento establece únicamente **cuándo agrupar la revisión, qué aspectos reforzar en cada punto de control y qué reglas deben respetarse durante la implementación**.

La agrupación de fases no modifica su alcance, sus entregables ni sus criterios de aceptación originales.
