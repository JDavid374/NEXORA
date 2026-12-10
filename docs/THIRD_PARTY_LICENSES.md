# NEXORA — Matriz de Licencias de Terceros y Cumplimiento Legal

> **Documento vivo para auditorías y futura distribución.**  
> **Última actualización:** 2026-12-06 (Auditoría 1 — Fase 0)  
> **Entorno objetivo:** CPython 3.15.2 estándar (Windows x64, GIL habilitado)

---

## 1. Política de licenciamiento de NEXORA

NEXORA mantiene **higiene legal compatible con uso personal, académico y eventual distribución cerrada o comercial**:

- Se **prohíben** dependencias copyleft fuertes o de red (**GPLv3**, **AGPL-3.0**, como `PyQt6` o `PyMuPDF`).
- Todas las bibliotecas de ejecución son permisivas (**MIT**, **BSD**, **Apache-2.0**, **PSF-2.0**, dominio público) o **LGPL-3.0-only** con enlace dinámico (**PySide6 / Qt 6**).
- Todas las fuentes embebidas se distribuyen bajo **SIL Open Font License 1.1 (OFL-1.1)**.

---

## 2. Obligaciones específicas de PySide6 / Qt 6 (LGPL-3.0-only)

`PySide6==6.12.1` (`PySide6_Essentials`, `PySide6_Addons`, `shiboken6`, `PySide6_Pdf`, `PySide6_WebEngine`) se distribuye bajo **LGPL-3.0-only** (alternativamente GPLv3 o licencia comercial Qt). Para cualquier distribución binaria futura sin licencia comercial Qt, deben cumplirse obligatoriamente las siguientes condiciones:

1. **Enlace dinámico estricto:** Las bibliotecas compartidas de Qt (`Qt6*.dll`, `shiboken6`, módulos `PySide6`) deben permanecer enlazadas dinámicamente (p. ej. empaquetado PyInstaller en modo `onedir`), **nunca** enlazadas estáticamente dentro de un binario monolítico cerrado.
2. **Posibilidad de reemplazo por el usuario:** El usuario final debe poder sustituir las bibliotecas dinámicas de Qt/PySide6 por una versión compatible modificada o recompilada por él mismo.
3. **Atribución y texto legal completo:** Incluir en la distribución el aviso de uso de Qt/PySide6 bajo LGPLv3, el texto completo de la licencia `LGPL-3.0` y `GPL-3.0` (referenciada por LGPLv3), y el enlace al código fuente correspondiente de Qt/PySide6 (`https://code.qt.io/`).
4. **Exclusión de módulos GPL-only:** No incorporar módulos exclusivos de Qt licenciados únicamente bajo GPLv3 (p. ej. módulos comerciales/GPL como `QtCharts` GPL-only si no aplican bajo LGPL). Los gráficos del Dashboard de NEXORA se implementan sobre `QtQuick` (`Canvas` / `QtQuick.Shapes`), cubiertos por LGPLv3.
5. **Empaquetado optimizado (Fase 8):** Excluir `PySide6_WebEngine` del paquete final si no se usa, reduciendo tamaño y superficie de cumplimiento Chromium/LGPL.

---

## 3. Matriz de dependencias de ejecución (`requirements.txt`)

| Paquete | Versión exacta | Licencia | Uso en NEXORA | Obligaciones relevantes en distribución |
|---|---|---|---|---|
| **Python (CPython)** | `3.15.2` | PSF-2.0 | Intérprete base | Conservar aviso de copyright y licencia PSF. |
| **SQLite 3** | Integrada | Dominio público | Base de datos local (WAL) | Ninguna obligación legal. |
| **PySide6** (+ `Essentials`, `Addons`, `shiboken6`) | `6.12.1` | **LGPL-3.0-only** | Interfaz gráfica Qt Quick/QML | Enlace dinámico, aviso LGPLv3, texto de licencia y reemplazabilidad de DLLs Qt (ver §2). |
| **SQLAlchemy** | `2.1.10` | MIT | ORM y capa de persistencia | Incluir aviso de copyright y texto MIT. |
| **Alembic** | `1.20.1` | MIT | Migraciones de esquema SQLite | Incluir aviso de copyright y texto MIT. |
| **Pydantic** (+ `pydantic-core`) | `2.14.4` | MIT | Validación de `nexora_config.json` y DTOs | Incluir aviso de copyright y texto MIT. |
| **platformdirs** | `4.14.9` | MIT | Rutas multiplataforma de config/datos | Incluir aviso de copyright y texto MIT. |
| **keyring** | `25.7.0` | MIT | Almacén seguro de credenciales en el SO | Incluir aviso de copyright y texto MIT. |
| **tzdata** | `2026.6` | Apache-2.0 | Base de zonas horarias IANA (`America/Bogota`) | Incluir texto Apache-2.0 y archivo `NOTICE` si aplica. |
| **pdfplumber** (+ `pdfminer.six`) | `0.11.11` | MIT | Extracción 2D de PDFs Academusoft y guías | Incluir aviso de copyright y texto MIT. |
| **pypdfium2** (incl. DLL PDFium) | `5.15.2` | Apache-2.0 / BSD-3-Clause | Carga y renderizado de páginas PDF | Incluir avisos Apache-2.0 / BSD-3-Clause (incluye aviso PDFium). |
| **Pillow** | `13.0.0` | MIT-CMU (HPND) | Procesamiento de imágenes renderizadas | Incluir aviso de licencia Pillow/HPND. |
| **RapidFuzz** | `3.14.7` | MIT | Comparación difusa histórica | Incluir aviso de copyright y texto MIT. |
| **highspy (HiGHS)** | `1.16.1` | MIT | Solver MILP para generación óptima de horarios | Incluir aviso de copyright y texto MIT. |
| **ReportLab** | `5.1.3` | BSD-3-Clause | Exportación PDF corporativa (Tasks y Planner) | Incluir aviso de copyright y texto BSD-3-Clause. |
| **google-api-python-client** | `2.203.0` | Apache-2.0 | Cliente Google Calendar API v3 | Incluir texto Apache-2.0 y avisos. |
| **google-auth** | `2.63.3` | Apache-2.0 | Autenticación OAuth 2.0 | Incluir texto Apache-2.0. |
| **google-auth-oauthlib** | `1.5.0` | Apache-2.0 | Flujo OAuth 2.0 PKCE Desktop | Incluir texto Apache-2.0. |
| **google-auth-httplib2** | `0.4.4` | Apache-2.0 | Transporte HTTP para Google Auth | Incluir texto Apache-2.0. |
| **icalendar** | `7.3.2` | BSD-2-Clause | Importación/exportación `.ics` | Incluir aviso de copyright y texto BSD-2-Clause. |
| **python-dateutil** | `4.0.0` | Apache-2.0 / BSD-3-Clause | Recurrencias `RRULE` y manejo de fechas | Incluir aviso de licencia correspondiente. |
| **openai** | `3.65.0` | Apache-2.0 | Cliente OpenAI-compatible (nube y Ollama local) | Incluir texto Apache-2.0. |
| **google-genai** | `3.7.0` | Apache-2.0 | Cliente oficial Google Gemini | Incluir texto Apache-2.0. |
| **httpx** | `0.29.0` | BSD-3-Clause | Cliente HTTP asíncrono/síncrono | Incluir aviso de copyright y texto BSD-3-Clause. |

---

## 4. Dependencias opcionales y de desarrollo

| Paquete | Versión exacta | Categoría | Licencia | Notas |
|---|---|---|---|---|
| **pytesseract** | `0.3.13` | Opcional (`requirements-ocr.txt`) | Apache-2.0 | Invoca el binario externo Tesseract OCR (Apache-2.0), no embebido por defecto. |
| **pytest** / `pytest-qt` / `pytest-cov` / `pytest-asyncio` | `9.2.0` / `4.5.0` / `7.1.0` / `1.5.0` | Desarrollo | MIT / Apache-2.0 | Solo entorno de desarrollo y CI (no redistribuidas). |
| **respx** / **freezegun** | `0.23.1` / `1.5.5` | Desarrollo | BSD-3-Clause / Apache-2.0 | Solo pruebas automatizadas. |
| **ruff** / **mypy** | `0.17.6` / `2.4.1` | Desarrollo | MIT | Linting y tipado estático (no redistribuidos). |
| **pip-tools** | `7.7.0` | Desarrollo | BSD-3-Clause | Generación de `requirements.lock` con hashes. |
| **PyInstaller** | `6.22.3` | Empaquetado | GPL-2.0 con excepción de bootloader | La excepción explícita permite distribuir aplicaciones propietarias/cerradas manteniendo DLLs externas en `onedir`. |

---

## 5. Recursos tipográficos embebidos (`src/nexora/resources/fonts/`)

| Familia tipográfica | Variantes incluidas (TTF estáticos) | Licencia | Procedencia verificada | Obligación OFL-1.1 |
|---|---|---|---|---|
| **Space Grotesk** | Regular, Medium, SemiBold, Bold | **SIL OFL 1.1** | Florian Karsten / Google Fonts (`fonts.gstatic.com`, repo `google/fonts/ofl/spacegrotesk`, v22) | Conservar archivo `SpaceGrotesk-OFL.txt` junto al paquete; no vender las fuentes por separado. |
| **Inter** | Regular, Medium, SemiBold, Bold | **SIL OFL 1.1** | Rasmus Andersson / Google Fonts (`fonts.gstatic.com`, repo `google/fonts/ofl/inter`, v20) | Conservar archivo `Inter-OFL.txt` junto al paquete; no vender las fuentes por separado. |
| **JetBrains Mono** | Regular, Medium, Bold | **SIL OFL 1.1** | JetBrains s.r.o. / Google Fonts (`fonts.gstatic.com`, repo `google/fonts/ofl/jetbrainsmono`, v24) | Conservar archivo `JetBrainsMono-OFL.txt` junto al paquete; no vender las fuentes por separado. |

---

## 6. Dependencias transitivas notables

Las dependencias transitivas congeladas con hash criptográfico en `requirements.lock` (como `cryptography` Apache-2.0/BSD, `cffi` MIT, `numpy` BSD-3-Clause, `protobuf` BSD-3-Clause, `Mako` MIT, `MarkupSafe` BSD-3-Clause, `urllib3` MIT, `requests` Apache-2.0, `anyio` MIT, `certifi` MPL-2.0) son compatibles con distribución de escritorio. En la Fase 8 (Empaquetado) se consolidará automáticamente el manifiesto final de licencias completo en `packaging/`.
