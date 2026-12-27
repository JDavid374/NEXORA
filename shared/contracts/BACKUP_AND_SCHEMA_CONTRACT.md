# Contrato Compartido — Esquema SQLite y Respaldo Integral `.zip` (Desktop ↔ Mobile)

Este documento define el **contrato técnico obligatorio** que garantiza la interoperabilidad **100 % offline** entre **NEXORA Desktop (`desktop/`)** y **NEXORA Mobile (`mobile/`)** mediante archivos de respaldo `.zip`, sin servidores intermedios ni almacenamiento en la nube.

---

## 1. Estructura oficial del archivo `.zip` (`schema_version: 1`)

Implementación de referencia: [`desktop/src/nexora/infrastructure/persistence/database/backup_archive.py`](../../desktop/src/nexora/infrastructure/persistence/database/backup_archive.py).

Todo respaldo exportado por Desktop o Mobile debe contener exactamente esta estructura interna (siempre con separador POSIX `/`, prohibiendo rutas absolutas, `..` o `:`):

```text
NEXORA_Backup_YYYYMMDD_HHMMSS.zip
├── manifest.json                 # Metadatos e inventario SHA-256 verificable
├── database/
│   └── nexora.db                 # Snapshot consistente de SQLite WAL (PRAGMA integrity_check = ok)
├── config/
│   └── nexora_config.json        # Configuración portable (CERO secretos)
└── attachments/
    └── <actividad_id>/<archivo>  # Adjuntos con modo_almacenamiento = 'copia_gestionada'
```

### Esquema de `manifest.json`

```json
{
  "schema_version": 1,
  "app": "NEXORA",
  "created_at_utc": "2026-12-26T20:00:00+00:00",
  "database": {
    "arcname": "database/nexora.db",
    "size_bytes": 123456,
    "sha256": "<64-hex>"
  },
  "managed_attachments": [
    {
      "arcname": "attachments/12/guia_taller.pdf",
      "relative_path": "12/guia_taller.pdf",
      "size_bytes": 45678,
      "sha256": "<64-hex>"
    }
  ],
  "external_links_not_copied": [
    {
      "actividad_id": 12,
      "nombre_original": "archivo_externo.pdf",
      "ruta_original": "C:/Users/.../archivo_externo.pdf",
      "respaldado": false
    }
  ],
  "config": {
    "arcname": "config/nexora_config.json",
    "size_bytes": 2345,
    "sha256": "<64-hex>"
  }
}
```

### Reglas obligatorias de verificación al importar
1. Validar que `manifest.json` existe, `schema_version == 1` y `app == "NEXORA"`.
2. Rechazar cualquier entrada del ZIP con *path traversal* (`..`, `/` inicial, `\` o `:`).
3. Verificar `SHA-256` exacto de `database/nexora.db`, de `config/nexora_config.json` (si está presente) y de cada archivo listado en `managed_attachments`.
4. Verificar `PRAGMA integrity_check` y `PRAGMA foreign_key_check` sobre `database/nexora.db` antes de reemplazar la base local.
5. Ejecutar la restauración de forma transaccional con respaldo previo de rollback: si cualquier paso falla, restaurar el estado local original intacto.

---

## 2. Paridad del esquema SQLite (38 tablas ORM · Revisión `20261225_0016`)

Ambas aplicaciones comparten exactamente las mismas **38 tablas** (`PRAGMA journal_mode = WAL`, `PRAGMA foreign_keys = ON`) más `alembic_version`:

- **Core y metadatos (2):** `usuarios`, `app_metadata`
- **Planner e ingesta PDF (10):** `periodos_academicos`, `asignaturas`, `docentes`, `ubicaciones`, `grupos`, `sesiones_clase`, `sesion_clase_docentes`, `fuentes_documento`, `registros_importacion`, `coincidencias_historicas`
- **Horarios versionados (4):** `horarios`, `versiones_horario`, `version_horario_grupos`, `borradores_generacion_horario`
- **Calendario y disponibilidad (2):** `eventos_calendario`, `capacidades_diarias`
- **Tasks SIGA y planes (11):** `actividades`, `subtareas_actividad`, `adjuntos_actividad`, `planes_desarrollo`, `versiones_plan`, `etapas_plan`, `jornadas_plan`, `instrucciones_plan`, `sesiones_trabajo`, `registros_tiempo_trabajo`, `historial_estados`
- **Intelligence e IA (2):** `recomendaciones`, `uso_tokens_ia`
- **Sync y notificaciones (3):** `conexiones_externas`, `registros_sincronizacion`, `configuraciones_notificacion`
- **AssisGo (4):** `conversaciones`, `mensajes_conversacion`, `operaciones_asistente`, `operaciones_asistente_auditoria`

> **Regla de evolución:** Cualquier cambio de esquema futuro debe incrementar la revisión de esquema de forma coordinada en ambos proyectos (`desktop/` y `mobile/`) y nunca destruir tablas o columnas del otro cliente.

---

## 3. Compatibilidad de `nexora_config.json` entre Desktop y Mobile

| Sección / Campo | Portable (Desktop ↔ Mobile) | Comportamiento en Mobile |
|---|---|---|
| `appearance` (`theme`, `reduced_motion`, `ui_density`) | **Sí** | Aplicado directamente. |
| `locale` (`language`, `timezone`, `first_day_of_week`) | **Sí** | Aplicado directamente. |
| `daily_load` (6 niveles de carga diaria y franjas) | **Sí** | Aplicado directamente. |
| `planner` / `tasks` (reglas académicas y márgenes) | **Sí** | Aplicado directamente. |
| `notifications` (`desktop_reminders_enabled`, `notifications_paused`, `reminder_lead_minutes`) | **Parcial** | Mobile aplica recordatorios, pausa y anticipación; **preserva sin borrar** `minimize_to_tray_on_close` para re-exportar a Desktop. |
| `intelligence` (modo Cloud, proveedor, modelo, `monthly_token_limit`, `custom_system_prompt`, `usage_notice_acknowledged`, `proactive_recommendations_enabled`) | **Parcial** | Si el respaldo viene de Desktop con `mode = "local_sidecar"`, Mobile degrada de forma segura en tiempo de ejecución a `disabled` (mostrando aviso) y **preserva** los campos de configuración local si luego se re-exporta a Desktop. |
| `window` (geometría, posición, maximizado, sidebar) | **Solo Desktop** | Ignorado en UI móvil, pero **preservado intacto** en el JSON para no perder la geometría al re-importar en Windows. |
| `updates` (`auto_check_enabled`) | **Sí** | Cada plataforma mantiene su propio historial interno (`last_check_utc`, `skipped_version`) contra su prefijo de tag (`desktop-v*` vs. `mobile-v*`). |

---

## 4. Garantía Zero-Leak en intercambio `.zip`

- **Nunca** se incluyen en el `.zip`:
  - API Keys de proveedores Cloud (Gemini, OpenAI, Groq, OpenRouter, Custom).
  - URLs secretas iCalendar `.ics` / `webcal://` (SQLite solo guarda `keyring_ref_id` y `url_enmascarada`).
- **Comportamiento esperado al importar un `.zip` en otro dispositivo:**
  - Todas las suscripciones externas y sus eventos ya sincronizados (`EXTERNO_SYNC`) se importan intactos y visibles en el calendario.
  - Si el usuario desea volver a sincronizar esas suscripciones o usar IA Cloud en el nuevo dispositivo, la app detecta que falta el secreto en el almacén nativo (`keyring` en Windows / Android Keystore en móvil) y muestra un aviso guiado para reingresar únicamente la URL secreta o la API Key.
