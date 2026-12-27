# NEXORA Mobile — Android / iOS (Flutter & Dart)

> **Estado:** Carpeta base preparada en el monorepo. La implementación de las **Fases M0 a M7** iniciará al concluir la **Fase 8 de NEXORA Desktop**.

---

## Decisiones consolidadas

- **Stack:** **Flutter (Dart)** con arquitectura limpia en 4 capas espejo de `desktop/`, orientada inicialmente a **Android** y preparada para compilación futura en **iOS**.
- **IA:** Dos modos exclusivos (**Desactivada 100 % offline** e **IA en la Nube BYOK** con Gemini/Groq gratuitos destacados, OpenAI, OpenRouter, Custom). **Sin IA local (`llama.cpp`)** en móvil.
- **OCR y captura:** **Google ML Kit Text Recognition** (*on-device*, offline) + captura directa desde cámara.
- **Segundo plano:** `WorkManager` (sync `.ics`), `AlarmManager` (recordatorios exactos), notificaciones accionables y Widgets de pantalla de inicio.
- **Intercambio de datos con Desktop:** Respaldos **`.zip` offline-first** compatibles bidireccionalmente (mismo esquema SQLite de 38 tablas, sin almacenamiento en la nube).
- **Distribución y actualizaciones (sin Play Store):** APK firmado publicado en GitHub Releases bajo tags **`mobile-vX.Y.Z`** con verificación automática al abrir la app, validación `SHA-256` e invocación del instalador nativo de Android.

---

## Documentación de referencia

- Plan Maestro de Implementación Mobile (Fases M0–M7): [../PLAN_IMPLEMENTACION_NEXORA_MOBILE.md](../PLAN_IMPLEMENTACION_NEXORA_MOBILE.md)
- Contrato de esquema SQLite y respaldo `.zip` Desktop ↔ Mobile: [../shared/contracts/BACKUP_AND_SCHEMA_CONTRACT.md](../shared/contracts/BACKUP_AND_SCHEMA_CONTRACT.md)
