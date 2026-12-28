<p align="center">
  <img src="../shared/branding/Logotipo%20NEXORA.png" alt="NEXORA Logo" width="220" />
</p>

<h1 align="center">NEXORA Mobile — <em>Everything in sync.</em></h1>

<p align="center">
  <a href="https://github.com/JDavid374/NEXORA"><img src="https://img.shields.io/badge/GitHub-JDavid374%2FNEXORA-181717?style=for-the-badge&logo=github" alt="GitHub Repository" /></a>
  <a href="../PLAN_IMPLEMENTACION_NEXORA_MOBILE.md"><img src="https://img.shields.io/badge/Estado-Planificado%20(Fases%20M0%E2%80%93M7)-2563EB?style=for-the-badge" alt="Estado Planificado" /></a>
  <a href="https://flutter.dev/"><img src="https://img.shields.io/badge/UI-Flutter%20%2F%20Dart%203.x-02569B?style=for-the-badge&logo=flutter&logoColor=white" alt="Flutter Dart" /></a>
  <a href="https://www.sqlite.org/"><img src="https://img.shields.io/badge/DB-SQLite%20WAL%20(38%20tablas)-003B57?style=for-the-badge&logo=sqlite&logoColor=white" alt="SQLite WAL" /></a>
  <a href="https://www.android.com/"><img src="https://img.shields.io/badge/OS-Android%20(APK)%20%C2%B7%20Futuro%20iOS-3DDC84?style=for-the-badge&logo=android&logoColor=white" alt="Android y futuro iOS" /></a>
</p>

<p align="center">
  Port móvil <strong>offline-first</strong> de NEXORA en Flutter/Dart. Carpeta base preparada en el monorepo; la implementación de las <strong>Fases M0 a M7</strong> iniciará al concluir la <strong>Fase 8 de NEXORA Desktop</strong>.
</p>

---

## Decisiones consolidadas

- **Stack:** **Flutter (Dart)** con arquitectura limpia en 4 capas espejo de `desktop/`, orientada inicialmente a **Android** y preparada para compilación futura en **iOS**.
- **IA:** Dos modos exclusivos (**Desactivada 100 % offline** e **IA en la Nube BYOK** con Gemini/Groq gratuitos destacados, OpenAI, OpenRouter, Custom). **Sin IA local (`llama.cpp`)** en móvil.
- **OCR y captura:** **Google ML Kit Text Recognition** (*on-device*, offline) + captura directa desde cámara.
- **Segundo plano:** `WorkManager` (sync `.ics`), `AlarmManager` (recordatorios exactos), notificaciones accionables y Widgets de pantalla de inicio.
- **Intercambio de datos con Desktop:** Respaldos **`.zip` offline-first** compatibles bidireccionalmente (mismo esquema SQLite de 38 tablas, sin almacenamiento en la nube).
- **Distribución y actualizaciones (sin Play Store):** APK firmado publicado en GitHub Releases bajo tags **`mobile-vX.Y.Z`** con verificación automática al abrir la app, validación `SHA-256` e invocación del instalador nativo de Android.

---

## Modo de uso (previsto para Fases M0–M7)

1. **Instalación y actualizaciones:** instala el APK firmado desde GitHub Releases (`mobile-vX.Y.Z`). Al abrir la app se comprobarán automáticamente nuevas versiones verificadas por `SHA-256` para invocar el instalador nativo de Android.
2. **Operación offline e IA opcional:** funciona 100 % sin conexión para horarios, tareas, calendario y lectura OCR con **Google ML Kit**. Si deseas usar **AssisGo**, activa **IA en la Nube (BYOK)** en Ajustes con tu proveedor preferido (Gemini, Groq, OpenAI, OpenRouter o Custom).
3. **Intercambio con Desktop (`.zip`):** en **Ajustes → Respaldo**, importa un archivo `.zip` exportado desde **NEXORA Desktop** para llevar tu horario, tareas y calendario en el bolsillo, o expórtalo de vuelta al PC sin usar almacenamiento en la nube.

---

## Documentación de referencia

- Plan Maestro de Implementación Mobile (Fases M0–M7): [../PLAN_IMPLEMENTACION_NEXORA_MOBILE.md](../PLAN_IMPLEMENTACION_NEXORA_MOBILE.md)
- Contrato de esquema SQLite y respaldo `.zip` Desktop ↔ Mobile: [../shared/contracts/BACKUP_AND_SCHEMA_CONTRACT.md](../shared/contracts/BACKUP_AND_SCHEMA_CONTRACT.md)
