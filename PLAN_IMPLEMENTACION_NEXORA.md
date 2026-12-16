# NEXORA — Plan Maestro de Implementación Técnica, Funcional, Arquitectónica y Visual

> **Producto:** NEXORA — *Everything in sync.* (*A smarter way to organize your time.*)  
> **Naturaleza del entregable:** Guía maestra de ingeniería y planificación integral (sin código de implementación en esta etapa).  
> **Pila base acordada:** Python 3.15 · PySide6 6.12.1 + Qt Quick/QML · SQLite + SQLAlchemy 2.1 + Alembic · pdfplumber + pypdfium2 · HiGHS MILP (`highspy`) · ReportLab · OpenAI-compatible & Google Gemini (opcional) · Google Calendar API v3 (OAuth 2.0 PKCE).

> [!IMPORTANT]
> **Alineación confirmada previa a este plan:** Todas las ramas críticas del árbol de diseño (versión de Python objetivo, motor de optimización, postura de licenciamiento, corte del MVP v1.0, motor de generación PDF, proveedores de IA, tratamiento de sedes regionales/re-importaciones en Academusoft, flujo OAuth 2.0 de Google Calendar y política de confirmación en AssisGo) fueron validadas explícitamente antes de consolidar esta especificación.

---

## 4.1. Resumen ejecutivo

**NEXORA** es una aplicación de escritorio multiplataforma (con enfoque inicial en Windows) desarrollada en **Python** con interfaz moderna y animada en **PySide6 6.12.1 + Qt Quick/QML**, orientada a la organización integral del tiempo académico y personal de estudiantes universitarios.

En lugar de operar como utilidades aisladas, NEXORA se concibe como una **plataforma unificada bajo arquitectura de monolito modular por capas** (`Presentation`, `Application`, `Domain`, `Infrastructure`), respaldada por un núcleo compartido de datos y servicios de aplicación que interconecta cuatro módulos funcionales y un asistente conversacional transversal:

1. **Planner:** Importación estructural de ofertas académicas PDF generadas por **Academusoft 4.0**, inferencia histórica multifactorial de docentes y atributos faltantes (como deportes de `UPC08` y aulas/disciplinas en Bellas Artes de `UPC09`), generación óptima de horarios mediante programación lineal entera mixta por restricciones (**HiGHS MILP / `highspy`**), edición versionada, vista semanal/diaria y calendario unificado con control de disponibilidad.
2. **Tasks:** Gestión de actividades académicas y personales inspirada en la metodología funcional de **SIGA**, con planes de desarrollo versionados por etapas, jornadas e instrucciones específicas, márgenes de seguridad configurables, replanificación determinista preservando avances completados y exportación corporativa a PDF (**ReportLab**).
3. **Sync:** Coordinación interna por eventos de dominio e integración prioritaria con **Google Calendar** mediante OAuth 2.0 Desktop (PKCE + loopback local), prevención estricta de duplicados por identificadores externos persistentes, recordatorios configurables (5 min por defecto), manejo explícito de conflictos y soporte complementario de archivos ICS.
4. **Intelligence:** Centro de análisis de productividad, recomendaciones proactivas, simulador de escenarios (*what-if*) sin mutar el estado vivo y asistencia inteligente desacoplada por proveedor (**OpenAI-compatible** —incluyendo modelos locales gratuitos vía Ollama/LM Studio— y **Google Gemini**), con **separación rigurosa entre lógica determinista e IA** y operación completa en modo offline sin IA.
5. **NEXORA AssisGo (asistente transversal):** Interfaz conversacional integrada principalmente con Intelligence y conectada al resto de módulos mediante herramientas tipadas sobre los casos de uso de la capa `Application`. Las lecturas son inmediatas y **toda operación de escritura exige confirmación explícita del usuario** en tarjeta interactiva antes/después.

### Decisiones arquitectónicas estratégicas consolidadas

| Eje de decisión | Resolución adoptada | Justificación técnica clave |
|---|---|---|
| **Python y Optimizador** | **Python 3.15.2 estándar** (última versión de mantenimiento estable de la rama 3.15, 64-bit con GIL habilitado, *no* `3.15t`) + **HiGHS MILP** (`highspy==1.16.1`, MIT) | Validado mediante tres comprobaciones separadas `pip install --dry-run --ignore-installed --only-binary=:all:` con código de salida `0` sobre CPython 3.15 estándar Windows x64 (`requirements.txt`: 71 paquetes, `requirements-dev.txt`: 100 paquetes, `requirements-ocr.txt`: 3 paquetes; 0 wheels `cp315t`, 0 `sdist`). **HiGHS** provee optimización MILP con separación explícita de estado de terminación, factibilidad, solución candidata, garantía de optimalidad y brecha (*gap*). |
| **Licenciamiento y distribución** | Uso personal/académico cerrado inicial, manteniendo **higiene legal LGPLv3 / MIT / BSD / Apache-2.0** | Evita dependencias AGPL (como `PyMuPDF`) y conserva enlace dinámico con PySide6, permitiendo futura distribución pública o comercial sin reescrituras legales. |
| **Corte de MVP (v1.0)** | **MVP v1.0 = Fases 0 a 4** (núcleo local 100% determinista) | Entrega Planner completo, Calendario/Carga y Tasks + PDF corporativo sin depender de APIs externas. Intelligence (v1.1), Sync (v1.2), AssisGo (v1.3) y Consolidación/Instalador final (v1.4) evolucionan de forma incremental. |
| **Generación PDF (Tasks)** | **ReportLab Platypus** (`reportlab==5.1.3`, BSD) | Cero dependencias nativas GTK/Cairo en Windows, control milimétrico de encabezados, pies, paginación y fuentes corporativas embebidas. |
| **Proveedores y Arquitectura de IA** | `AIProviderPort` unificado OpenAI-compatible con **3 modos mutuamente excluyentes**: (1) Determinista offline, (2) **Sidecar Local 1-Clic** (`llama-server.exe` + Qwen 2.5 GGUF en `127.0.0.1` con perfiles de RAM `auto`/`eco`/`standard` y auto-apagado), (3) **Nube estilo Make.com** (Google Gemini `/v1beta/openai`, OpenAI, Groq, OpenRouter y Personalizado) | Cero fricción técnica para usuarios no expertos, consumo acotado (< 1.35 GB pico y 0 MB en reposo en local), compatibilidad 100% con Python 3.15.2 Windows x64, verificación de credenciales con 0 tokens y cero filtración de API Keys (`keyring` DPAPI). |
| **Grupos especiales y re-importación (Planner)** | Persistir todos los grupos con clasificación de sede/tipo; excluir Regionales/Administrativos por defecto en el solver; re-importación incremental | Basado en la auditoría de los 4 PDF reales de la UPC: preserva correcciones manuales cuando se re-importe la versión definitiva de `2027-1`. |
| **Autenticación Google Calendar** | **OAuth 2.0 Desktop PKCE + loopback `127.0.0.1`** (cliente público; configuración cliente en `client_secret.json` o Client ID distribuible futuro; tokens exclusivamente en `keyring`) | Desbloquea uso personal/académico inmediato sin bloqueo por verificación pública de Google, centrando la seguridad en PKCE, `state`, scopes mínimos y protección de tokens en `keyring`. |
| **Seguridad operativa AssisGo** | Lecturas inmediatas + **confirmación explícita en tarjeta preview** para toda escritura | Impide mutaciones accidentales en horarios, planes o Google Calendar y garantiza paso obligatorio por servicios de aplicación. |

---

## 4.2. Análisis de requisitos

### 4.2.1. Requisitos funcionales (RF) y alcance MVP vs. Post-MVP

| ID | Módulo / Área | Descripción del requisito funcional | Prioridad | Alcance |
|---|---|---|---|---|
| **RF-01** | Core / UI | Navegación persistente entre Dashboard, Planner, Tasks, Sync, Intelligence y Configuración con barra lateral colapsable y animaciones fluidas en QML. | Crítica | **MVP v1.0** |
| **RF-02** | Core / Config | Cargar y persistir preferencias en `nexora_config.json` (temas Sistema/Claro/Oscuro, ventana, idioma, reglas de Planner, Tasks, carga diaria, notificaciones, Sync e IA) antes de mostrar la interfaz. | Crítica | **MVP v1.0** |
| **RF-03** | Core / UI | Cambio de tema en caliente (Sistema reactivo al SO, Claro, Oscuro) y opción de reducir/desactivar animaciones sin reiniciar. | Alta | **MVP v1.0** |
| **RF-04** | Planner | Importar PDFs multipágina de Academusoft (periodo objetivo e históricos) extrayendo metadatos, docentes, asignaturas, grupos, sesiones, ubicaciones, horas y fechas por coordenadas 2D, conservando trazabilidad de página y posición. | Crítica | **MVP v1.0** |
| **RF-05** | Planner | Clasificar grupos por sede/modalidad (Campus, Bellas Artes, Deportivo, Regional, Virtual/Remoto, Administrativo) y soportar re-importación incremental con reconciliación multi-etapa y huellas de sesión preservando ediciones manuales y alertando coincidencias ambiguas. | Alta | **MVP v1.0** |
| **RF-06** | Planner | Comparar oferta objetivo contra periodos históricos con puntuación multifactorial, niveles de confianza (Alta/Media/Baja/Conflictiva/Sin coincidencia), enriquecimiento de docentes/disciplinas/aulas faltantes y validación manual. | Crítica | **MVP v1.0** |
| **RF-07** | Planner | Configurar catálogo de asignaturas objetivo, preferencias de docentes (preferido/alternativo/indiferente) y preferencias horarias (duras vs. blandas), incluyendo agrupación preferente de `UPC08` y `UPC09` en el mismo día. | Crítica | **MVP v1.0** |
| **RF-08** | Planner | Generar alternativas válidas de horario con HiGHS MILP (`highspy`) reportando separadamente estado de terminación, factibilidad, existencia de solución candidata, garantía de optimalidad y *gap* cuando aplique; explicar sacrificios y presentar soluciones parciales claramente diferenciadas cuando sea infactible. | Crítica | **MVP v1.0** |
| **RF-09** | Planner | Editar horarios manualmente (grupos, docentes, sesiones, ubicaciones), detectar conflictos en vivo, guardar versiones y distinguir estado **Planificado** vs. **Matriculado**. | Crítica | **MVP v1.0** |
| **RF-10** | Planner / Core | Mostrar vistas de **Mi horario** (semanal/diaria/detallada) y **Calendario unificado** (diaria/semanal/mensual) integrando clases, eventos personales, bloqueos locales, sesiones de trabajo, entregas y —opcionalmente de forma offline— compromisos importados manualmente desde archivos `.ics`. | Crítica | **MVP v1.0** |
| **RF-11** | Transversal | Motor de **Control de Carga Diaria** y disponibilidad jerárquica en 6 niveles (límites de horas, sesiones, duración min/max, descansos, sesiones consecutivas, tiempo reservado) operando 100% offline sobre datos locales en el MVP y admitiendo eventos externos sincronizados al incorporar Sync en Fase 6. | Crítica | **MVP v1.0** |
| **RF-12** | Tasks | Registrar actividades con todos sus metadatos, categorías SIGA, subtareas, notas, archivos de referencia locales gestionados/validados y registro opcional de tiempo. | Crítica | **MVP v1.0** |
| **RF-13** | Tasks | Crear y versionar planes de desarrollo (objetivo, etapas, jornadas, instrucciones específicas, duraciones, resultados esperados, sesiones reales), diferenciando explícitamente fecha límite real, margen de seguridad y fecha meta interna, sin fragmentación innecesaria. | Crítica | **MVP v1.0** |
| **RF-14** | Tasks | Administrar estados de actividad (Pendiente, En desarrollo con inicio automático opcional, Finalizado con confirmación obligatoria) y estados por jornada, con indicador independiente de vencimiento y vistas Lista + Kanban. | Crítica | **MVP v1.0** |
| **RF-15** | Tasks | Ejecutar **Reorganizar plan de desarrollo** en modo determinista (y asistido por IA en v1.1), conservando jornadas completadas, registros de tiempo y versiones previas, actualizando sesiones en Planner y emitiendo eventos internos opcionales para futuras integraciones. | Crítica | **MVP v1.0** |
| **RF-16** | Tasks | Exportar cualquier versión de un plan de desarrollo como documento PDF corporativo NEXORA (logotipo, jerarquía visual, jornadas, versión, fecha, paginación y tablas opcionales). | Crítica | **MVP v1.0** |
| **RF-17** | Dashboard | Pantalla inicial limpia con agenda de hoy, próximas clases, sesiones de trabajo, actividades pendientes/entregas, resumen semanal, disponibilidad y progreso; tarjetas de estado de Sync, recomendación IA y acceso a AssisGo activables progresivamente a partir de sus fases correspondientes. | Alta | **MVP v1.0** (cards Sync/IA progresivas) |
| **RF-18** | Intelligence | Analizar actividades y generar propuestas de etapas, instrucciones, complejidad y jornadas vía IA desacoplada o plantillas deterministas; asignar horarios siempre mediante el motor determinista. | Alta | **Post-MVP v1.1** |
| **RF-19** | Intelligence | Generar recomendaciones proactivas (entregas próximas, sobrecarga, huecos útiles, actividades sin plan, conflictos, jornadas atrasadas) y analítica de productividad. | Alta | **Post-MVP v1.1** |
| **RF-20** | Intelligence | Simulador de escenarios (*what-if*) para probar cambios de grupos, fechas o sesiones en un entorno aislado antes de aprobar y aplicar. | Media | **Post-MVP v1.1** |
| **RF-21** | Sync | Conectar Google Calendar vía OAuth 2.0 PKCE (cliente público), sincronizar unidireccionalmente eventos administrados por NEXORA con estrategia idempotente (`event.id` determinista + `(conexion_id, external_calendar_id, external_event_id)` + `extendedProperties`), consultar calendarios externos para disponibilidad/conflictos y gestionar recordatorios (5 min default). | Alta | **Post-MVP v1.2** |
| **RF-22** | Sync | Administrar secciones de Conexiones, Sincronización, Resolución de Conflictos e Historial, y centralizar la exportación/importación avanzada de archivos `.ics`. | Media | **Post-MVP v1.2** |
| **RF-23** | AssisGo | Panel/drawer conversacional transversal capaz de consultar módulos, preparar planes/reorganizaciones y ejecutar mutaciones únicamente tras confirmación explícita del usuario en tarjeta de previsualización protegida contra cambios concurrentes (*anti-stale*). | Alta | **Post-MVP v1.3** |
| **RF-24** | Sync (Evolución) | Sincronización bidireccional completa con Google Calendar y soporte para proveedores adicionales (Outlook/CalDAV). | Baja | **Evolución v2.0** |

### 4.2.2. Requisitos no funcionales (RNF)

| Categoría | Código | Especificación medible |
|---|---|---|
| **Rendimiento UI** | RNF-01 | Arranque en frío hasta pantalla inicial renderizada < 2.5 s; animaciones a 60 FPS sin bloqueo del hilo GUI (`QThreadPool` obligatorio para parseo PDF, HiGHS, ReportLab, red e IA). |
| **Rendimiento cómputo** | RNF-02 | Objetivos verificables por benchmark en hardware de escritorio típico: parseo completo de PDF de 20 páginas ≤ 3 s; resolución HiGHS MILP sobre escenarios representativos (4–10 asignaturas) con límite de tiempo configurable (5 s por defecto) y cancelación cooperativa. |
| **Persistencia e integridad** | RNF-03 | SQLite en modo WAL con `PRAGMA foreign_keys = ON`, transacciones ACID, respaldos consistentes mediante `sqlite3.Connection.backup()` verificados con `PRAGMA integrity_check` antes de migraciones, y escrituras atómicas en `nexora_config.json`. |
| **Seguridad y privacidad** | RNF-04 | Cero secretos en texto plano en JSON, SQLite o logs; tokens OAuth y API keys exclusivamente en `keyring` del SO; saneamiento de datos antes de llamadas a APIs externas de IA. |
| **Funcionamiento local** | RNF-05 | El 100% de las funciones del MVP (Fases 0–4) y el análisis determinista de Intelligence deben operar sin conexión a Internet. |
| **Resiliencia** | RNF-06 | Recuperación automática de `nexora_config.json` corrupto (backup `.bak` + defaults); reintentos con backoff exponencial en llamadas de red; mensajes de error comprensibles para el usuario y trazabilidad estructurada en logs rotativos. |
| **Usabilidad y accesibilidad** | RNF-07 | Contraste mínimo WCAG 2.1 AA (4.5:1 texto normal, 3:1 componentes) en Claro y Oscuro; navegación básica por teclado y atajos; soporte de modo `reduced_motion`; responsive desde `1280×720` hasta `3840×2160` con escalado HiDPI. |
| **Localización** | RNF-08 | Español (`es-CO`) inicial, formato `DD/MM/YYYY`, reloj 24h, zona horaria inicial `America/Bogota` configurable usando base IANA (`zoneinfo` + `tzdata`). |
| **Mantenibilidad** | RNF-09 | Tipado estático verificado (`mypy`), formateo/linting (`ruff`), cobertura unitaria ≥ 85% en `domain` y `application`, desacoplamiento total entre `domain` y `PySide6`. |

### 4.2.3. Reglas de negocio críticas

1. **Separación de inferencia histórica:** Los docentes, deportes o ubicaciones inferidos de periodos históricos **nunca** se muestran como asignaciones oficiales confirmadas del periodo objetivo; siempre exhiben etiqueta de nivel de confianza, origen del periodo histórico y estado de validación.
2. **Validez matemática determinista:** La IA **jamás** valida cruces horarios, vigencias de fechas, límites de carga diaria ni resuelve el problema combinatorio de grupos; esas garantías pertenecen exclusivamente a `Domain` + `HiGHS` + `AvailabilityEngine`.
3. **Preservación de progreso y tiempo invertido:** Ni una replanificación de Tasks, ni un cambio en el calendario, ni una re-importación de PDF pueden borrar jornadas completadas, registros de tiempo invertido ni el historial de versiones previas.
4. **Confirmación de cierre:** Una actividad puede pasar automáticamente de `Pendiente` a `En desarrollo` al iniciar su primera jornada, pero pasar a `Finalizado` **requiere siempre confirmación explícita del usuario**.
5. **No saturación automática:** El planificador de sesiones nunca ocupará el 100% de los espacios libres; debe respetar descansos mínimos, topes diarios y reserva de margen personal.
6. **No invención de desplazamientos:** Para la preferencia fuerte de agrupar `UPC08` y `UPC09` (y traslados entre Campus, Bellas Artes y Parque La Vallenata), el motor utiliza únicamente márgenes de transición configurados explícitamente por el usuario; nunca inventa tiempos de desplazamiento.
7. **Sin acceso directo a BD ni mutaciones obsoletas desde AssisGo:** Toda acción del asistente pasa por casos de uso de `Application`, validaciones de dominio y confirmación explícita en operaciones de escritura, verificando antes de ejecutar que el estado subyacente no haya cambiado desde la generación de la previsualización.
8. **Idempotencia reforzada de Sync:** Las operaciones repetidas o reintentadas de sincronización deben mitigar activamente la creación de duplicados en Google Calendar mediante `event.id` determinista compatible con la API, identidad local `(conexion_id, external_calendar_id, external_event_id)`, `extendedProperties.private.nexora_uid`, `etag` y reconciliación explícita ante conflictos HTTP `409` o respuestas de red ambiguas.

### 4.2.4. Restricciones, dependencias, supuestos y aspectos pendientes

- **Restricciones:** Aplicación de escritorio en Python; interfaz obligatoria en `PySide6==6.12.1 + Qt Quick/QML`; `nexora_config.json` y `requirements.txt` obligatorios; monolito modular (sin microservicios); no programar en esta etapa.
- **Dependencias externas:** **Python 3.15.2** (versión de mantenimiento estable vigente de CPython 3.15 estándar 64-bit con GIL habilitado; actualizar desde `3.15.0` antes de iniciar Fase 0); fuentes open-source TTF de Space Grotesk, Inter y JetBrains Mono (licencia OFL-1.1); recursos de marca ya ubicados en la raíz del proyecto (`nexora.png` y `Logotipo NEXORA.png`, pendientes de mover a `src/nexora/resources/branding/` al iniciar Fase 0); proyecto de Google Cloud Console del usuario para obtener la configuración pública del cliente OAuth (`client_secret.json`) en Fase 6; cuenta/API key del proveedor de IA o instancia local Ollama en Fase 5/7.
- **Supuestos:** Instalación orientada inicialmente a un perfil local de estudiante por sesión de usuario del SO (con soporte ilimitado de periodos académicos); las ofertas PDF provienen primordialmente de Academusoft 4.0 de la UPC (aunque el parser se diseña extensible vía adaptadores).
- **Aspectos pendientes / diferidos:** Evaluar en Fase 0 si se conserva el logo en PNG de alta resolución (`nexora.png` / `Logotipo NEXORA.png`) con `mipmap: true` o si conviene vectorizarlo a SVG para escalado infinito; el **modo en segundo plano (bandeja del sistema / notificaciones nativas propias)** queda explícitamente **diferido a una etapa futura** tras validar el rendimiento real de la aplicación en ejecución; definición de un eventual Client ID OAuth verificado por Google solo si NEXORA pasa a distribución pública.

---

## 4.3. Evaluación tecnológica

### 4.3.1. Comparación documentada de bibliotecas gráficas para Python

La decisión arquitectónica de **PySide6 + Qt Quick/QML** se ratifica tras contrastar las diez alternativas relevantes del ecosistema Python:

| Alternativa | Compatibilidad Python 3.15 | Gráficos y personalización | Animaciones nativas | Experiencia de escritorio | Complejidad y mantenimiento | Distribución Windows | Licencia | Veredicto para NEXORA |
|---|---|---|---|---|---|---|---|---|
| **PySide6 + Qt Quick/QML** | Excelente (`6.12.1`, abi3) | Sobresaliente (Scene Graph GPU, tokens, shaders) | Nativas declarativas (`Behavior`, `Transition`, `States`, easing) | Nativa profesional, HiDPI, tema SO reactivo | Media (curva QML/MVVM compensada por limpieza) | Madura (`PyInstaller` / `pyside6-deploy`) | LGPLv3 / Comercial | **SELECCIONADA (Óptima)** |
| **PySide6 + Qt Widgets** | Excelente | Media-Alta (QSS limitado para microinteracciones) | Básicas/verbosas (`QPropertyAnimation` imperativa) | Nativa clásica | Media-Baja | Madura | LGPLv3 / Comercial | Descartada como UI principal (rigidez estética/animación) |
| **PyQt6** | Buena | Igual a PySide6 | Igual a PySide6 | Igual a PySide6 | Media | Madura | **GPLv3** / Comercial | Descartada: GPLv3 obliga a liberar código si se distribuye sin licencia comercial |
| **Tkinter** | Integrada | Muy limitada (aspecto legado) | Nulas | Básica | Baja | Trivial | PSF | Descartada: incompatible con identidad moderna/animada |
| **CustomTkinter** | Buena | Media (componentes fijos, sin Scene Graph) | Muy limitadas (manuales, alto CPU) | Aceptable en apps simples | Baja | Sencilla | MIT | Descartada: pobre en calendarios densos, animaciones y escalado |
| **Flet** | Buena (sobre Flutter) | Alta | Buenas (Flutter) | Aceptable (puente cliente-servidor/gRPC) | Media (dependencia del runtime Flutter y estado acoplado) | Pesada / menos control nativo OS | Apache-2.0 | Descartada: arquitectura menos adecuada para MVVM Python directo y desktop pesado offline |
| **Kivy** | Moderada | Personalizable (OpenGL) | Buenas | **Pobre en escritorio** (orientada a táctil/móvil) | Alta (estilizado manual de todo) | Compleja | MIT | Descartada: ergonomía de escritorio deficiente |
| **wxPython** | Moderada (retrasos en wheels nuevos) | Baja personalización (controles nativos rígidos) | Muy limitadas | Nativa tradicional | Media | Moderada | wxWindows | Descartada: no permite sistema de diseño futurista/animado consistente |
| **Toga (BeeWare)** | Buena | Muy básica | Mínimas | Nativa básica (widgets limitados) | Media | En evolución | BSD-3 | Descartada: carece de controles complejos (calendarios, Kanban, animaciones) |
| **Dear PyGui** | Limitada en versiones recientes | Orientada a herramientas técnicas/CAD (ImGui) | Limitadas (modo inmediato) | Atípica para productividad/lectura | Media | Moderada | MIT | Descartada: mala tipografía/accesibilidad y estética no apta para productividad académica |

**Conclusión:** **PySide6 6.12.1 + Qt Quick/QML** es la única combinación que equilibra aceleración por hardware (Qt Scene Graph), sistema declarativo de estados y animaciones fluidas, interoperabilidad de primera clase con Python mediante señales/slots/modelos observables, soporte real de detección de tema del sistema operativo (`QStyleHints.colorScheme()`) y compatibilidad legal bajo **LGPLv3 con enlace dinámico**.

### 4.3.2. Matriz de tecnologías seleccionadas y análisis de licencias

| Componente | Tecnología elegida | Versión exacta | Alternativas descartadas y motivo | Licencia e implicaciones |
|---|---|---|---|---|
| **Lenguaje** | **Python** | **3.15.2 estándar** (64-bit con GIL, última versión de mantenimiento de 3.15) | Se estandariza en CPython 3.15 estándar (no `3.15t` free-threaded), adoptando `3.15.2` por sus correcciones de seguridad y mantenimiento (incluidos parches en `ssl` que protegen `pip`). Todas las dependencias resuelven con *wheels* binarios estándar verificados en Windows x64. | PSF-2.0 (totalmente permisiva). |
| **Interfaz gráfica** | **PySide6** (Qt Quick/QML) | `6.12.1` | Ver tabla 4.3.1. Se puede optimizar el empaquetado usando `PySide6-Essentials` + addons necesarios excluyendo WebEngine (~180 MB menos). | **LGPL-3.0-only** (o GPL/Comercial). Para distribución cerrada futura exige: enlace dinámico de DLLs Qt, avisos LGPL, textos de licencia y permitir reemplazo de binarios Qt. |
| **Base de datos** | **SQLite 3** (embebida en Python) | Integrada (WAL) | PostgreSQL/MySQL requieren servidor externo y rompen experiencia local plug-and-play. | Dominio público. |
| **ORM y Migraciones** | **SQLAlchemy + Alembic** | `2.1.10` / `1.20.1` | Peewee/SQLModel ofrecen menor madurez en migraciones complejas y relaciones ricas de 30+ entidades. | MIT (permisiva). |
| **Validación y Config** | **Pydantic v2 + platformdirs** | `2.14.4` / `4.14.9` | Validación manual con `json` es propensa a errores silenciosos de tipos y migración de esquema. | MIT (permisiva). |
| **Extracción PDF** | **pdfplumber + pypdfium2 + Pillow** | `0.11.11` / `5.15.2` / `13.0.0` | **PyMuPDF (`2.2`) descartado por licencia AGPL-3.0** incompatible con posible cierre/comercialización futura. `pdfplumber` (MIT) sobre `pdfminer.six` (MIT) entrega coordenadas exactas (`x0, top, x1, bottom`), líneas y rectángulos; `pypdfium2` (Apache-2.0/BSD) renderiza páginas para depuración/OCR. | MIT + Apache-2.0 / BSD-3-Clause (100% permisiva). |
| **OCR de respaldo (opcional)** | **pytesseract** (extra opcional `[ocr]` + binario Tesseract) | `0.3.13` | `onnxruntime==1.32.0` (requerido por `rapidocr`) aún no publica wheel `cp315` para Windows; `pytesseract==0.3.13` es `py3-none-any`, 100% compatible con Python 3.15 y trabaja directamente sobre imágenes renderizadas con `pypdfium2` + `Pillow`. Se mantiene opcional porque los PDF de Academusoft son 100% digitales. | Apache-2.0. |
| **Matching difuso** | **RapidFuzz** | `3.14.7` | `thefuzz`/`fuzzywuzzy` son GPL-2.0 y mucho más lentos. `RapidFuzz` es C++/MIT con wheel `cp315`. | MIT. |
| **Optimización horarios** | **HiGHS MILP (`highspy`)** | `1.16.1` | `ortools==9.15.6755` no publica wheel `cp315` para Python 3.15. **HiGHS** (`highspy==1.16.1`, MIT, wheel estándar `cp315-cp315-win_amd64`) es un solver MILP open-source de referencia que modela restricciones duras, objetivos ponderados, co-ocurrencia `UPC08+UPC09`, cortes *no-good* Top-K y máxima satisfacción parcial separando estado de terminación, factibilidad, incumbente, optimalidad y *gap*, con tiempos medidos por benchmarks representativos. | MIT (permisiva). |
| **Generación PDF (Tasks)** | **ReportLab** | `5.1.3` | `WeasyPrint` requiere DLLs GTK/Pango/Cairo en Windows; `QTextDocument` limita el control tipográfico y de tablas multipágina. | BSD (permisiva). |
| **Google Calendar y ICS** | **google-api-python-client + google-auth-oauthlib + icalendar** | `2.203.0` / `1.5.0` / `7.3.2` | Clientes REST manuales duplican lógica de descubrimiento, paginación y refresco OAuth2. | Apache-2.0 / BSD-2-Clause. |
| **Inteligencia Artificial** | **openai + google-genai + httpx** | `3.65.0` / `3.7.0` / `0.29.0` | `openai` sirve simultáneamente como cliente OpenAI-compatible para OpenAI, OpenRouter, Groq y **Ollama/LM Studio local**; `google-genai` ofrece soporte nativo oficial de Gemini (function calling y salidas estructuradas). | Apache-2.0 / BSD-3-Clause. |
| **Credenciales seguras** | **keyring** | `25.7.0` | Cifrado manual con clave fija en disco es inseguro. `keyring` delega en Windows Credential Locker, macOS Keychain y Linux SecretService. | MIT. |
| **Zona horaria y fechas** | **zoneinfo (stdlib) + tzdata** | stdlib / `2026.6` | En Windows Python requiere `tzdata` para resolver `America/Bogota` y cambios DST externos. | PSF / Apache-2.0. |
| **Empaquetado Windows** | **PyInstaller (onedir) + Inno Setup** (evaluando `pyside6-deploy`) | `6.22.3` | PyInstaller con `onedir` mantiene las DLLs de Qt enlazadas dinámicamente (cumplimiento limpio de LGPLv3) y evita la licencia AGPL-3.0 de `Nuitka==4.4.1` para escenarios propietarios futuros. | PyInstaller GPLv2 con excepción de bootloader (permite apps cerradas). |

---

## 4.4. Arquitectura de software

NEXORA adopta una arquitectura de **monolito modular por capas con principios de Arquitectura Limpia**, **POO disciplinada**, **MVVM** en presentación, **Repository + Unit of Work** en persistencia e **Inyección de Dependencias explícita** en el arranque (`bootstrap.py`).

### 4.4.1. Regla de dependencia entre capas

```mermaid
flowchart TD
    subgraph P["Capa Presentation (PySide6 + Qt Quick/QML)"]
        V["Views (.qml) + Themes + Animations"]
        VM["ViewModels (Python QObject / QAbstractListModel)"]
        NAV["NavigationRouter + DialogService"]
        V <-->|"Bindings, Signals, Slots"| VM
        V <--> NAV
    end

    subgraph A["Capa Application (Casos de Uso y Coordinación)"]
        UC["Use Cases (Planner, Tasks, Sync, Intelligence, AssisGo)"]
        APP_SVC["Application Services + EventBus Interno"]
        DTO["DTOs / Commands / Queries (Pydantic / Dataclasses)"]
        PORTS["Ports / Interfaces (Protocols)"]
        UC --> APP_SVC
        UC --> DTO
        UC --> PORTS
    end

    subgraph D["Capa Domain (Núcleo Puro Python — Cero dependencias de PySide6/SQL)"]
        ENT["Entities (Horario, Actividad, Plan, Jornada, Sesion...)"]
        VO["Value Objects (TimeRange, DateValidity, ConfidenceScore...)"]
        RULES["Domain Rules & Services (AvailabilityEngine, LoadLimiter, StateMachine)"]
        EXC["Domain Exceptions + Enums"]
        ENT --> VO
        RULES --> ENT
    end

    subgraph I["Capa Infrastructure (Adaptadores Técnicos)"]
        DB["Persistence (SQLite + SQLAlchemy + Repositories + Alembic)"]
        CFG["Configuration (nexora_config.json + Keyring)"]
        PDF["PDF Engine (pdfplumber + ReportLab + pytesseract opt.)"]
        OPT["Optimizer Adapter (HiGHS MILP / highspy)"]
        EXT["Integrations (Google Calendar API + ICS)"]
        AI["AI Adapters (OpenAI-Compatible + Google Gemini)"]
        LOG["Logging + Notifications"]
    end

    VM --> UC
    UC --> D
    I -.->|"Implementa Ports"| PORTS
    I --> D
```

### 4.4.2. Responsabilidades de cada capa y POO

- **Domain (`domain/`):** Python puro (sin `PySide6`, sin `SQLAlchemy`, sin `httpx`). Modela entidades ricas con invariantes protegidos (por ejemplo, una `Actividad` no puede finalizarse sin bandera de confirmación explícita; un `TimeRange` valida `inicio < fin`; el `AvailabilityEngine` calcula huecos disponibles respetando la jerarquía de 6 niveles). Evita clases anémicas y también "clases Dios" separando reglas transversales en `domain/services/`.
- **Application (`application/`):** Orquesta casos de uso atómicos (`ImportSchedulePdfUseCase`, `GenerateSchedulesUseCase`, `CreateDevelopmentPlanUseCase`, `ReorganizePlanUseCase`, `SyncGoogleCalendarUseCase`, `ExecuteAssisGoTurnUseCase`). Define contratos abstractos (`typing.Protocol`) en `application/ports/` para repositorios, optimizador, PDF, IA, calendario externo, credenciales y reloj del sistema. Incluye un **EventBus síncrono/asíncrono in-process** para desacoplar notificaciones entre módulos (p. ej., `PlanReorganizedEvent` dispara la actualización de sesiones en Planner y encola sincronización en Sync sin acoplar Tasks con Google Calendar).
- **Presentation (`presentation/`):** Implementa **MVVM estricto**:
  - **View (QML):** Árbol declarativo de páginas, componentes reutilizables, tokens de tema, animaciones y estados visuales. **Prohibido colocar lógica de negocio o cálculos de fechas/horarios en JavaScript dentro de QML.**
  - **ViewModel (Python):** Clases heredadas de `QObject` (y modelos de lista `QAbstractListModel` para catálogos grandes, horarios y mensajes de chat) registradas con `@QmlElement` / propiedades de contexto o singletons QML vía `qmlRegisterSingletonInstance`. Exponen `@Property(..., notify=...)`, `@Slot(...)` y `Signal(...)`.
- **Infrastructure (`infrastructure/`):** Implementa los puertos de `application/ports/`: repositorios SQLAlchemy + patrón **Unit of Work** (`SqlAlchemyUnitOfWork`) para transacciones atómicas, gestor de `nexora_config.json`, extractor `pdfplumber`, generador `ReportLab`, solver `HiGHS` (`highspy`), adaptadores `OpenAI`/`Gemini`, cliente Google Calendar, `keyring` y `logging`.

### 4.4.3. Patrón MVVM y puente Python ↔ QML + Concurrencia sin bloqueos

```mermaid
sequenceDiagram
    participant QML as View (QML)
    participant VM as ViewModel (Python QObject)
    participant POOL as WorkerPool (QThreadPool)
    participant UC as Application UseCase
    participant INFRA as Infrastructure (DB / HiGHS / API)

    QML->>VM: Slot generateSchedules(prefsDto)
    VM->>VM: busy = true, errorMessage = ""
    VM-->>QML: busyChanged() (muestra estado de carga animado)
    VM->>POOL: submit(WorkerRunnable(UC.execute, command))
    POOL->>UC: execute(command) [Hilo secundario]
    UC->>INFRA: Repo.load() + HiGHSSolver.solve()
    INFRA-->>UC: Result / DomainException
    UC-->>POOL: ResultDTO
    POOL-->>VM: Signal finished(ResultDTO) [Entrega segura al hilo GUI]
    VM->>VM: Actualiza QAbstractListModel + busy = false
    VM-->>QML: modelReset() + busyChanged()
    QML->>QML: Transición animada de tarjetas de horarios
```

**Reglas de concurrencia:**
1. Ninguna operación de I/O de disco pesado (PDF), cómputo combinatorio (HiGHS), generación ReportLab o red (Google Calendar / IA) corre en el hilo principal de Qt.
2. Las sesiones SQLAlchemy **nunca se comparten entre hilos**: cada ejecución de caso de uso en un `QRunnable` crea y cierra su propia `UnitOfWork` (sesión SQLAlchemy corta sobre SQLite WAL).
3. Para clientes de IA o red con streaming (AssisGo), un puente controlado (`AsyncWorker` con bucle `asyncio` dedicado en un `QThread` o `httpx` síncrono/streaming en `QRunnable`) emite chunks parciales mediante `Signal(str)` hacia `AssisGoViewModel` para respuesta fluida sin congelar la UI.

### 4.4.4. Inyección de dependencias y manejo de errores

- **Composition Root (`bootstrap.py`):** Un contenedor explícito y liviano (`AppContainer` sin "magia" oculta ni reflexión frágil) instancia en orden determinista:
  1. `ConfigManager` -> carga y valida `nexora_config.json` **antes** de instanciar `QQmlApplicationEngine`.
  2. `LoggingSetup` -> inicializa logs rotativos locales.
  3. `DatabaseEngine` + respaldo consistente previo mediante `sqlite3.Connection.backup()` (verificado con `PRAGMA integrity_check`) y ejecución controlada de migraciones Alembic con rollback y restauración automática ante fallo.
  4. `KeyringCredentialStore` + adaptadores técnicos (`PdfExtractor`, `HiGHSScheduleSolver`, `ReportLabExporter`, `GoogleCalendarAdapter`, `AIProviderFactory`, `InAppNotificationAdapter`).
  5. `EventBus` + `UseCases` con sus puertos inyectados.
  6. `ThemeManager`, `NavigationRouter` y `ViewModels` registrados en el motor QML.
- **Estrategia de errores por capas:**
  - `DomainError` (subclases: `ScheduleConflictError`, `InvalidStateTransitionError`, `DailyLoadExceededError`, `InfeasibleScheduleError`) -> errores de negocio esperados, traducidos a mensajes claros y accionables en la UI (banners/toasts/diálogos).
  - `InfrastructureError` (`PdfParseError`, `OAuthRevokedError`, `AIQuotaExceededError`, `NetworkUnavailableError`, `ConfigCorruptedError`) -> capturados en `Application`, registrados con contexto técnico en log y expuestos mediante un `Result` tipado o códigos de error comprensibles con botón de reintento o modo degradado.
  - Excepciones no controladas -> capturadas por un hook global (`sys.excepthook` + `threading.excepthook`) que escribe un reporte de diagnóstico seguro (sin secretos) y muestra un diálogo de recuperación sin pérdida silenciosa.

---

## 4.5. Estructura física del proyecto

La estructura física respeta estrictamente las cuatro capas, separa preferencias de base de datos, aísla los cuatro módulos funcionales sin duplicar el núcleo compartido y contempla las carpetas obligatorias:

```text
NEXORA/
│
├── src/
│   └── nexora/
│       ├── __init__.py
│       ├── main.py                              # Punto de entrada: QGuiApplication, fuentes, arranque
│       ├── bootstrap.py                         # Composition Root (DI), secuencia de inicio y cierre limpio
│       │
│       ├── presentation/
│       │   ├── qml/
│       │   │   ├── Main.qml                     # Ventana raíz, shell principal, drawer AssisGo y overlay de toasts
│       │   │   ├── themes/
│       │   │   │   ├── qmldir
│       │   │   │   ├── Theme.qml                # Singleton reactivo: tokens Claro/Oscuro/Sistema, tipografía y duraciones
│       │   │   │   └── Motion.qml               # Curvas easing, constantes de animación y soporte reducedMotion
│       │   │   ├── components/                  # Design System reutilizable
│       │   │   │   ├── NexoraButton.qml
│       │   │   │   ├── NexoraCard.qml
│       │   │   │   ├── NexoraInput.qml
│       │   │   │   ├── NexoraBadge.qml
│       │   │   │   ├── NexoraTable.qml
│       │   │   │   ├── NexoraSidebar.qml
│       │   │   │   ├── NexoraTopBar.qml
│       │   │   │   ├── NexoraCalendarGrid.qml
│       │   │   │   ├── NexoraKanbanColumn.qml
│       │   │   │   ├── NexoraToastHost.qml
│       │   │   │   ├── NexoraProgressRing.qml
│       │   │   │   └── AssisGoMessageBubble.qml
│       │   │   ├── dialogs/
│       │   │   │   ├── PdfImportWizardDialog.qml
│       │   │   │   ├── ScheduleConflictDialog.qml
│       │   │   │   ├── ActivityFormDialog.qml
│       │   │   │   ├── ReorganizePlanDialog.qml
│       │   │   │   ├── AssisGoConfirmActionDialog.qml
│       │   │   │   └── SyncConflictDialog.qml
│       │   │   └── pages/
│       │   │       ├── DashboardPage.qml
│       │   │       ├── planner/
│       │   │       │   ├── PlannerShellPage.qml
│       │   │       │   ├── ScheduleBuilderView.qml
│       │   │       │   ├── MyScheduleView.qml
│       │   │       │   └── UnifiedCalendarView.qml
│       │   │       ├── tasks/
│       │   │       │   ├── TasksShellPage.qml
│       │   │       │   ├── TaskListView.qml
│       │   │       │   ├── TaskKanbanView.qml
│       │   │       │   └── DevelopmentPlanDetailView.qml
│       │   │       ├── sync/
│       │   │       │   └── SyncShellPage.qml
│       │   │       ├── intelligence/
│       │   │       │   └── IntelligenceShellPage.qml
│       │   │       ├── assisgo/
│       │   │       │   └── AssisGoDrawer.qml
│       │   │       └── settings/
│       │   │           └── SettingsPage.qml
│       │   │
│       │   ├── viewmodels/
│       │   │   ├── base_viewmodel.py            # Base QObject, estados busy/error, helpers de WorkerPool
│       │   │   ├── app_shell_vm.py              # Ventana, sidebar, tema, notificaciones globales
│       │   │   ├── dashboard_vm.py
│       │   │   ├── planner_import_vm.py
│       │   │   ├── planner_builder_vm.py
│       │   │   ├── planner_calendar_vm.py
│       │   │   ├── tasks_vm.py
│       │   │   ├── plan_detail_vm.py
│       │   │   ├── sync_vm.py
│       │   │   ├── intelligence_vm.py
│       │   │   ├── assisgo_vm.py
│       │   │   └── settings_vm.py
│       │   ├── models/                          # QAbstractListModel / QAbstractTableModel para listas grandes
│       │   │   ├── subject_catalog_model.py
│       │   │   ├── schedule_slot_model.py
│       │   │   ├── task_list_model.py
│       │   │   └── chat_message_model.py
│       │   ├── navigation/
│       │   │   └── router.py                    # Enrutador tipado, historial de vistas y deeplinks entre módulos
│       │   └── theme_controller.py              # Puente QStyleHints.colorSchemeChanged <-> Theme.qml <-> Config
│       │
│       ├── application/
│       │   ├── dto/                             # Comandos, consultas y DTOs de salida por módulo
│       │   │   ├── planner_dto.py
│       │   │   ├── tasks_dto.py
│       │   │   ├── sync_dto.py
│       │   │   ├── intelligence_dto.py
│       │   │   └── assisgo_dto.py
│       │   ├── ports/                           # Interfaces (Protocol) hacia infraestructura
│       │   │   ├── unit_of_work.py
│       │   │   ├── repositories.py
│       │   │   ├── config_store.py
│       │   │   ├── credential_store.py
│       │   │   ├── pdf_extractor_port.py
│       │   │   ├── ocr_port.py
│       │   │   ├── schedule_solver_port.py
│       │   │   ├── pdf_exporter_port.py
│       │   │   ├── calendar_sync_port.py
│       │   │   ├── ai_provider_port.py
│       │   │   └── notification_port.py
│       │   ├── services/
│       │   │   ├── event_bus.py                 # Eventos internos de dominio entre módulos
│       │   │   ├── historical_matcher_service.py
│       │   │   ├── availability_coordinator.py
│       │   │   ├── deterministic_planner_service.py
│       │   │   ├── recommendation_engine.py
│       │   │   ├── simulation_service.py
│       │   │   └── assisgo_tool_registry.py
│       │   └── use_cases/
│       │       ├── planner/
│       │       ├── tasks/
│       │       ├── sync/
│       │       ├── intelligence/
│       │       ├── assisgo/
│       │       └── settings/
│       │
│       ├── domain/
│       │   ├── entities/
│       │   │   ├── user.py
│       │   │   ├── academic.py                  # Periodo, Asignatura, Docente, Grupo, SesionClase, Ubicacion
│       │   │   ├── ingestion.py                 # FuenteDocumento, RegistroImportacion, CoincidenciaHistorica
│       │   │   ├── schedule.py                  # Horario, VersionHorario, EventoCalendario
│       │   │   ├── tasks.py                     # Actividad, PlanDesarrollo, VersionPlan, Etapa, Jornada, Instruccion, SesionTrabajo
│       │   │   ├── capacity.py                  # CapacidadDiaria, ConfiguracionNotificacion
│       │   │   ├── sync.py                      # ConexionExterna, EventoExterno, RegistroSincronizacion
│       │   │   └── intelligence.py              # Recomendacion, HistorialEstado, Conversacion, Mensaje, OperacionAsistente
│       │   ├── value_objects/
│       │   │   ├── time_range.py
│       │   │   ├── date_validity.py
│       │   │   ├── confidence.py
│       │   │   ├── group_classification.py
│       │   │   └── safety_margin.py
│       │   ├── enums/
│       │   │   └── domain_enums.py
│       │   ├── rules/
│       │   │   ├── overlap_rules.py
│       │   │   ├── upc_grouping_rules.py        # Reglas específicas UPC08 / UPC09 y cambios de sede
│       │   │   ├── task_state_rules.py
│       │   │   └── daily_load_rules.py
│       │   ├── services/
│       │   │   ├── availability_engine.py
│       │   │   ├── margin_calculator.py
│       │   │   └── load_balancer.py
│       │   └── exceptions/
│       │       └── errors.py
│       │
│       ├── infrastructure/
│       │   ├── persistence/
│       │   │   ├── database/
│       │   │   │   ├── engine.py                # SQLite WAL, PRAGMAs, SessionFactory
│       │   │   │   ├── base.py                  # DeclarativeBase SQLAlchemy 2.1
│       │   │   │   └── orm_models.py            # Mapeo relacional de todas las entidades
│       │   │   ├── repositories/
│       │   │   │   ├── uow.py                   # SqlAlchemyUnitOfWork
│       │   │   │   ├── academic_repo.py
│       │   │   │   ├── schedule_repo.py
│       │   │   │   ├── tasks_repo.py
│       │   │   │   ├── sync_repo.py
│       │   │   │   └── intelligence_repo.py
│       │   │   └── migrations/                  # Alembic (env.py, script.py.mako, versions/)
│       │   ├── configuration/
│       │   │   ├── schema.py                    # Modelos Pydantic v2 de nexora_config.json
│       │   │   ├── manager.py                   # Carga, migración, backup y escritura atómica
│       │   │   └── paths.py                     # Resolución multiplataforma con platformdirs
│       │   ├── security/
│       │   │   └── keyring_store.py             # Almacenamiento seguro de API keys y tokens OAuth
│       │   ├── pdf/
│       │   │   ├── academusoft_parser.py        # Extractor 2D por coordenadas (pdfplumber)
│       │   │   ├── column_calibrator.py         # Calibración de 7 columnas y stitching cross-page
│       │   │   ├── normalizers.py               # Normalización de aulas, sedes, docentes, horas :59
│       │   │   ├── ocr_fallback.py              # Adaptador opcional pypdfium2 + pytesseract
│       │   │   └── reportlab_exporter.py        # Generador corporativo de PDFs de planes NEXORA
│       │   ├── optimization/
│       │   │   └── highs_schedule_solver.py     # Implementación HiGHS MILP (highspy)
│       │   ├── integrations/
│       │   │   ├── google_calendar/
│       │   │   │   ├── oauth_flow.py            # OAuth 2.0 PKCE + loopback 127.0.0.1
│       │   │   │   └── client.py                # Google Calendar API v3 + retry/backoff
│       │   │   └── ics/
│       │   │       └── ics_adapter.py           # Importación/exportación .ics (icalendar)
│       │   ├── ai/
│       │   │   ├── provider_factory.py
│       │   │   ├── openai_compatible_adapter.py # OpenAI, OpenRouter, Groq, Ollama/LM Studio
│       │   │   ├── gemini_adapter.py            # Google GenAI SDK nativo
│       │   │   ├── prompt_templates.py
│       │   │   └── token_budget_guard.py        # Control de costos, caché y límites de uso
│       │   ├── notifications/
│       │   │   └── in_app_notifier.py           # Notificaciones en app (system tray/segundo plano diferido a futuro)
│       │   └── logging/
│       │       └── logger_config.py             # Logs rotativos con filtro de redacción de secretos
│       │
│       └── resources/
│           ├── icons/                           # Iconografía vectorial SVG minimalista (Lucide/custom)
│           ├── images/
│           ├── fonts/                           # SpaceGrotesk, Inter, JetBrainsMono (.ttf)
│           └── branding/                        # Recibirá nexora.png y Logotipo NEXORA.png al iniciar Fase 0 (+ versión SVG opcional)
│
├── tests/
│   ├── fixtures/
│   │   └── pdfs/                                # Copias de referencia o golden JSONs de los 4 PDF reales
│   ├── unit/                                    # Domain rules, normalizers, matcher, config, margins
│   ├── integration/                             # SQLite repos, Alembic, pdfplumber, HiGHS, ReportLab
│   ├── functional/                              # Casos de uso end-to-end y Sync/AI mockeados
│   ├── ui/                                      # pytest-qt: ViewModels, cambio de tema, QML smoke
│   └── acceptance/                              # Escenarios completos de aceptación por fase
│
├── docs/                                        # Arquitectura, guía de usuario, matriz de licencias
├── packaging/                                   # Spec de PyInstaller, script Inno Setup, manifiesto LGPL
├── requirements.txt                             # Dependencias runtime con versiones exactas (==)
├── requirements-dev.txt                         # Dependencias exclusivas de desarrollo y QA
├── requirements-ocr.txt                         # Extra opcional de OCR de respaldo (pytesseract)
├── pyproject.toml                               # Metadatos del paquete, ruff, mypy, pytest
├── alembic.ini                                  # Configuración de migraciones
├── README.md                                    # Preparación de entorno, instalación y arquitectura
└── .gitignore
```

| Carpeta raíz / clave | Responsabilidad principal |
|---|---|
| `src/nexora/presentation/` | Capa visual QML, sistema de diseño, animaciones, `ViewModels`, modelos observables y enrutamiento. |
| `src/nexora/application/` | Casos de uso, DTOs, servicios coordinadores, bus interno de eventos y puertos (interfaces). |
| `src/nexora/domain/` | Reglas de negocio puras, entidades, objetos de valor, motor de disponibilidad y excepciones. |
| `src/nexora/infrastructure/persistence/` | Base de datos SQLite, modelos ORM SQLAlchemy, repositorios concretos, Unit of Work y migraciones Alembic. |
| `src/nexora/infrastructure/configuration/` | Esquema, validación, migración, respaldo y escritura atómica de `nexora_config.json` vía `platformdirs`. |
| `src/nexora/infrastructure/pdf/` | Extracción 2D Academusoft (`pdfplumber`), OCR opcional (`pypdfium2` + `pytesseract`) y exportación corporativa (`ReportLab`). |
| `src/nexora/infrastructure/optimization/` | Motor de optimización lineal entera mixta `HiGHS` (`highspy`). |
| `src/nexora/infrastructure/integrations/` y `ai/` | Clientes externos desacoplados (Google Calendar, ICS, OpenAI-compatible, Google Gemini) y control de costos. |
| `tests/` | Suite estratificada (unitarias, integración, funcionales, UI y aceptación) con casos *golden* de los 4 PDF reales. |

---

## 4.6. Gestión de dependencias y entorno

### 4.6.1. Versión de Python y verificación empírica de compatibilidad y wheels

> [!NOTE]
> **Entorno oficial — CPython 3.15.2 estándar (64-bit, GIL habilitado):** A fecha de cierre de este plan, **`Python 3.15.2`** (publicado el 25-10-2026) es la versión de mantenimiento estable vigente de la rama 3.15 (incorpora parches de seguridad en `ssl` y `tarfile`). Se utiliza exclusivamente la **variante estándar con GIL habilitado** (*no* `3.15t` / *free-threaded*), debido a que `PySide6` y varias extensiones nativas requieren CPython estándar.

- **Versión de Python recomendada:** **`Python 3.15.2`** (o parche de mantenimiento posterior `>=3.15.2,<3.16`, CPython estándar 64-bit Windows).
- **Versión base de PySide6:** `PySide6==6.12.1` (`requires_python: >=3.10,<3.16`, wheel `pyside6-6.12.1-cp310-abi3-win_amd64.whl`).
- **Resultados de verificación separada en seco (`--dry-run --ignore-installed --only-binary=:all:`):** Ejecutada sobre CPython 3.15 estándar Windows x64 (`gil_enabled: True`), con **código de salida `0` en los tres conjuntos**, **0 wheels `cp315t`** y **0 compilaciones desde fuente (`sdist`)**:
  1. `requirements.txt` (22 directas): **71 paquetes resueltos** (directos + transitivos), código de salida `0`.
  2. `requirements-dev.txt` (32 directas, incluye runtime): **100 paquetes resueltos**, código de salida `0`.
  3. `requirements-ocr.txt` (1 directa opcional: `pytesseract==0.3.13`): **3 paquetes resueltos**, código de salida `0`.

**Clasificación verificada de *wheels* realmente publicados en PyPI para Windows x64 (CPython 3.15 estándar):**

| Categoría de distribución publicada | Paquetes directos y/o transitivos verificados | Archivo / etiqueta publicada en PyPI | Notas técnicas |
|---|---|---|---|
| **Wheels específicos `cp315-cp315-win_amd64`** | `Pillow==13.0.0`, `rapidfuzz==3.14.7`, `highspy==1.16.1` | `*-cp315-cp315-win_amd64.whl` | Extensiones nativas C/C++ compiladas para CPython 3.15 estándar (también publican `cp315t`, pero `pip` selecciona `cp315` con GIL). |
| **Distribución dual (`cp315` + respaldo `py3-none-any`)** | `SQLAlchemy==2.1.10`, `mypy==2.4.1` (y transitivo `coverage==7.18.0`) | `sqlalchemy-2.1.10-cp315-cp315-win_amd64.whl` **y** `sqlalchemy-2.1.10-py3-none-any.whl` (análogo para `mypy` y `coverage`) | Publican wheel universal `py3-none-any` **y** wheel compilado Cython `cp315-cp315-win_amd64`; `pip` en Windows x64 elige el acelerado `cp315` si está disponible. SQLite síncrono usa `sqlite3` stdlib (no requiere `greenlet`). |
| **Wheels `abi3` (ABI estable)** | **Directo:** `PySide6==6.12.1`. **Transitivos:** `PySide6_Essentials==6.12.1`, `PySide6_Addons==6.12.1`, `PySide6_Pdf==6.12.1.140`, `PySide6_WebEngine==6.12.1.140`, `shiboken6==6.12.1`, `protobuf==7.36.2` (+ `py3-none-any`), `cryptography==51.0.1`, `ast_serialize==0.13.1` | `*-cp310-abi3-win_amd64.whl` y `*-cp315-abi3.abi3t-win_amd64.whl` (`cryptography`, `ast_serialize`) | Compatibles con CPython 3.15 estándar mediante ABI estable de CPython. |
| **Wheels específicos de plataforma (sin ABI CPython)** | `pypdfium2==5.15.2`, `ruff==0.17.6`, `pyinstaller==6.22.3` | `*-py3-none-win_amd64.whl` | Empaquetan binarios/DLLs nativos independientes de la ABI interna de CPython (PDFium, binario Rust de Ruff, bootloaders PyInstaller). |
| **Wheels universales (`py3-none-any` / `py2.py3-none-any`)** | `alembic==1.20.1`, `pydantic==2.14.4`, `platformdirs==4.14.9`, `keyring==25.7.0`, `tzdata==2026.6`, `pdfplumber==0.11.11`, `reportlab==5.1.3`, `google-api-python-client==2.203.0`, `google-auth==2.63.3`, `google-auth-oauthlib==1.5.0`, `google-auth-httplib2==0.4.4`, `icalendar==7.3.2`, `python-dateutil==4.0.0`, `openai==3.65.0`, `google-genai==3.7.0`, `httpx==0.29.0`, `pytesseract==0.3.13`, `pytest==9.2.0`, `pytest-qt==4.5.0`, `pytest-cov==7.1.0`, `pytest-asyncio==1.5.0`, `respx==0.23.1`, `freezegun==1.5.5`, `pip-tools==7.7.0` | `*-py3-none-any.whl` (`tzdata` y `respx`: `py2.py3-none-any.whl`) | Código Python puro (algunos dependen de extensiones nativas transitivas listadas en la fila siguiente). |
| **Dependencias nativas transitivas (`cp315-cp315-win_amd64`)** | `pydantic_core==2.50.5` (`pydantic`), `numpy==2.5.5` (`highspy`), `cffi==2.1.1` (`cryptography`), `charset-normalizer==3.5.3` (`reportlab`/`requests`), `jiter==0.19.0` (`openai`), `websockets==17.4` (`google-genai`), `MarkupSafe==3.0.4` (`Mako`/`alembic`), `librt==0.17.0` (`mypy`) | `*-cp315-cp315-win_amd64.whl` | Todas verificadas con wheel estándar `cp315` en Windows x64 durante los *dry-runs*. |

- **Nota de compatibilidad de APIs HTTP (`httpx` vs `httpx2` vs `httplib2`):** `openai==3.65.0` y `google-genai==3.7.0` dependen internamente de `httpx2==2.18.0` (`httpcore2==2.18.0`), mientras `google-api-python-client==2.203.0` usa `httplib2` y `httpx==0.29.0` + `respx==0.23.1` usan `httpcore==1.0.9`. Conviven sin conflicto de paquetes; en pruebas, `respx` mockea `httpx==0.29.0`, mientras que los adaptadores de IA (`openai`/`google-genai`) y Google Calendar se prueban mediante dobles de los puertos (`AIProviderPort`, `CalendarSyncPort`) o mocks de transporte (`httpx2.MockTransport` / `unittest.mock`).

### 4.6.2. Propuesta exacta de `requirements.txt` (dependencias runtime)

Todas las dependencias directas están verificadas en PyPI con versiones exactas (`==`), *wheels* compatibles con Python 3.15 en Windows y licencias permisivas (salvo `PySide6` bajo LGPLv3 enlazado dinámicamente):

```text
# ==============================================================================
# NEXORA - Dependencias de Ejecución (Python 3.15.x, 64-bit)
# Instalación: pip install -r requirements.txt
# ==============================================================================

# --- Interfaz Gráfica (Qt Quick / QML) ---
PySide6==6.12.1

# --- Persistencia y Migraciones ---
SQLAlchemy==2.1.10
alembic==1.20.1

# --- Configuración, Validación, Rutas y Seguridad ---
pydantic==2.14.4
platformdirs==4.14.9
keyring==25.7.0
tzdata==2026.6

# --- Procesamiento PDF (Planner) y Matching Histórico ---
pdfplumber==0.11.11
pypdfium2==5.15.2
Pillow==13.0.0
rapidfuzz==3.14.7

# --- Motor de Optimización por Restricciones MILP (Planner) ---
highspy==1.16.1

# --- Exportación Corporativa de PDF (Tasks) ---
reportlab==5.1.3

# --- Sincronización Google Calendar e ICS (Sync) ---
google-api-python-client==2.203.0
google-auth==2.63.3
google-auth-oauthlib==1.5.0
google-auth-httplib2==0.4.4
icalendar==7.3.2
python-dateutil==4.0.0

# --- Inteligencia Artificial Desacoplada y HTTP (Intelligence / AssisGo) ---
openai==3.65.0
google-genai==3.7.0
httpx==0.29.0
```

> [!TIP]
> **Dependencia opcional de OCR de respaldo (`requirements-ocr.txt`):** Dado que los reportes de Academusoft son PDF vectoriales nativos, el OCR no se fuerza en la instalación base. Si el usuario importa un PDF escaneado como imagen en Python 3.15, se habilita mediante el adaptador opcional `requirements-ocr.txt` (junto al binario Tesseract OCR del SO):
> ```text
> pytesseract==0.3.13
> ```

### 4.6.3. Propuesta exacta de `requirements-dev.txt` (desarrollo, pruebas y empaquetado)

```text
# ==============================================================================
# NEXORA - Dependencias de Desarrollo, Pruebas y Empaquetado
# Instalación: pip install -r requirements.txt -r requirements-dev.txt
# ==============================================================================
-r requirements.txt

# --- Pruebas Automatizadas ---
pytest==9.2.0
pytest-qt==4.5.0
pytest-cov==7.1.0
pytest-asyncio==1.5.0
respx==0.23.1
freezegun==1.5.5

# --- Calidad de Código y Tipado Estático ---
ruff==0.17.6
mypy==2.4.1

# --- Reproducibilidad y Empaquetado ---
pip-tools==7.7.0
pyinstaller==6.22.3
```

### 4.6.4. Procedimiento de instalación, validación funcional en entorno limpio (Gate 0.1) y reproducibilidad

1. **Verificación de CPython 3.15.2 estándar (Windows x64):** Confirmar la versión de mantenimiento `3.15.2` (o superior `3.15.x`) y verificar que NO es la variante *free-threaded* (`gil_enabled: True`):
   ```powershell
   python --version
   python -c "import sys; assert sys.version_info >= (3, 15, 2) and getattr(sys, '_is_gil_enabled', lambda: True)(), 'Se requiere CPython 3.15.2+ estándar'"
   ```
2. **Creación del entorno virtual limpio:**
   ```powershell
   python -m venv .venv
   .\.venv\Scripts\Activate.ps1
   python -m pip install --upgrade pip
   ```
3. **Instalación estándar obligatoria (solo binarios precompilados):**
   ```powershell
   pip install --only-binary=:all: -r requirements.txt
   ```
   Para desarrollo y pruebas:
   ```powershell
   pip install --only-binary=:all: -r requirements-dev.txt
   ```
4. **Protocolo obligatorio Gate 0.1 (comprobación real en entorno limpio antes de codificar módulos):** Cada paso debe finalizar con **código de salida `0`**:
   - **Coherencia del grafo de paquetes:** Ejecutar `pip check` (debe devolver `No broken requirements found.`).
   - **Importaciones de dependencias principales:** Importar en tiempo de ejecución `PySide6.QtCore`, `PySide6.QtGui`, `PySide6.QtQml`, `PySide6.QtQuick`, `sqlalchemy`, `alembic`, `pydantic`, `pdfplumber`, `pypdfium2`, `PIL`, `highspy`, `reportlab`, `rapidfuzz`, `keyring`, `platformdirs`, `icalendar`, `openai`, `google.genai`, `googleapiclient.discovery`, `httpx`.
   - **Prueba mínima de Qt Quick/QML:** Instanciar `QGuiApplication` + `QQmlApplicationEngine`, cargar un QML mínimo (`QtQuick.Window` / `QtQuick.Controls`) y confirmar `len(engine.rootObjects()) > 0` con cero warnings/errores de plugins Qt.
   - **Prueba mínima de HiGHS (`highspy`):** Instanciar `highspy.Highs()`, formular y resolver un mini-problema MILP de 2 variables binarias con restricción de exclusión mutua, verificando estado `kOptimal` y solución esperada (valida la extensión nativa `cp315`).
   - **Prueba mínima de `pdfplumber`:** Abrir un PDF real (p. ej. `Consultar-Horario_2027-1.pdf` o PDF de prueba generado) y verificar lectura de páginas y extracción de palabras con bounding boxes `(x0, top, x1, bottom)`.
   - **Prueba mínima de `pypdfium2`:** Cargar el mismo PDF de prueba con `pypdfium2.PdfDocument`, consultar número de páginas y renderizar la página 1 en memoria (valida la carga real de la DLL nativa PDFium).
   - **Prueba mínima de SQLite + SQLAlchemy + Alembic:** Abrir una BD temporal SQLite en modo WAL con `PRAGMA foreign_keys = ON`, ejecutar una tabla/migración mínima con Alembic, realizar un respaldo con `sqlite3.Connection.backup()` y validar `PRAGMA integrity_check == "ok"`.
5. **Bloqueo de dependencias transitivas (reproducibilidad total):** Usar `pip-tools` (`pip-compile --generate-hashes requirements.txt -o requirements.lock`) para congelar todo el árbol transitivo en CI y en builds de distribución, manteniendo `requirements.txt` limpio y legible como archivo de entrada oficial.
6. **Política de actualización:** Revisión controlada por fase; nunca actualizar versiones mayores sin ejecutar el protocolo Gate 0.1 completo y la suite de regresión (*golden tests* de los 4 PDF, benchmarks HiGHS y humo visual `pytest-qt`).
7. **Documentación obligatoria:** En Fase 0 se crearán `requirements.txt`, `requirements-dev.txt`, `requirements-ocr.txt`, `pyproject.toml`, `.gitignore` y `README.md` (con sección de instalación paso a paso y tabla de licencias de terceros).

---

## 4.7. Diseño de interfaz e identidad visual

### 4.7.1. Arquitectura visual y navegación

NEXORA adopta una interfaz **tecnológica, moderna, futurista y minimalista** con un *layout* de escritorio limpio de tres regiones principales más un panel conversacional deslizable para **AssisGo**:

```mermaid
flowchart LR
    subgraph SHELL["Ventana Principal NEXORA (min 1280x720, default 1440x900)"]
        direction LR
        SB["Barra Lateral Colapsable - 240px / 72px: Logo, 5 vistas, Config y Estado Sync"]
        subgraph MAIN["Área Principal"]
            direction TB
            TB["Barra Superior Contextual (56px): Breadcrumb, Periodo, Búsqueda, Tema y AssisGo"]
            CONTENT["StackView de Página Activa: Dashboard, Planner, Tasks, Sync, Intelligence, Configuración"]
        end
        AG["Drawer Deslizable NEXORA AssisGo (380px derecha, colapsable)"]
    end
    SB --- MAIN
    MAIN --- AG
```

- **Dashboard (pantalla inicial):** Diseño en grilla respirable (máximo 2–3 columnas adaptables) sin saturación visual:
  - Cabecera: saludo contextual, fecha formateada (`DD/MM/YYYY`), periodo activo y píldora de estado de Sync.
  - Columna principal (65%): **Agenda de hoy** (línea de tiempo combinando próximas clases y sesiones de trabajo), **Entregas próximas y actividades pendientes** con indicador de vencimiento independiente y progreso.
  - Columna lateral (35%): **Resumen de disponibilidad y carga diaria** (anillo de progreso con límite configurado), **Resumen semanal**, **Recomendación destacada** (con CTA directo) y **Acceso rápido a AssisGo**.
- **Diseño por módulo:**
  - **Planner:** Pestañas internas animadas (*Creación de horario*, *Mi horario*, *Calendario*). *Creación de horario* usa un flujo guiado en 4 pasos (1. Importar y auditar PDFs -> 2. Catálogo y validación histórica -> 3. Preferencias, docentes y `UPC08/UPC09` -> 4. Alternativas generadas, comparador y editor).
  - **Tasks:** Pestañas/modos (*Lista*, *Kanban*, *Plan de desarrollo*). El detalle del plan presenta cabecera con versión actual, selector de historial de versiones, barra de progreso por jornadas, tarjetas expandibles de instrucciones y botones destacados de **Reorganizar plan** y **Exportar PDF**.
  - **Sync:** Pestañas (*Conexiones*, *Sincronización*, *Conflictos*, *Historial*) con estado de cuenta Google Calendar, selector de calendarios y resolución visual lado a lado de conflictos.
  - **Intelligence:** Pestañas (*Recomendaciones*, *Productividad*, *Simulador What-If*, *Asistente IA*) con tarjetas explicativas ("Por qué te sugerimos esto") y métricas claras.
  - **AssisGo:** Drawer lateral derecho persistente (y vista ampliable desde Intelligence) con burbujas limpias, chips de consultas rápidas, badges de herramientas ejecutadas y **tarjetas interactivas de confirmación** (preview antes/después con botones *Confirmar* / *Cancelar*) para toda escritura.

### 4.7.2. Sistema de color, temas y tipografía

**Identidad de marca permanente:**

| Nombre | HEX | Uso en interfaz |
|---|---|---|
| Midnight Navy | `#101A2D` | Fondo de marca, encabezados PDF y superficies oscuras profundas |
| Electric Blue | `#2563EB` | Acento primario, CTA principales, enlaces activos |
| Cyber Blue | `#60A5FA` | Destellos, indicadores activos, líneas de progreso |
| Digital Cyan | `#22D3EE` | Conexión, indicadores en vivo de Sync |
| Digital Violet | `#8B5CF6` | Acento tecnológico, badges de IA/Intelligence |
| Cloud White | `#F3F6FC` | Contrastes claros y superficies limpias |

**Tokens semánticos por tema (singleton `Theme.qml`):**

| Token | Tema Claro | Tema Oscuro |
|---|---|---|
| `background` | `#F5F8FD` | `#0B1220` |
| `surface` | `#FFFFFF` | `#111C2E` |
| `surfaceSecondary` | `#EDF2F8` | `#18263B` |
| `surfaceElevated` | `#FFFFFF` | `#1D2D46` |
| `textPrimary` | `#152238` | `#F2F6FC` |
| `textSecondary` | `#65758B` | `#A7B6CB` |
| `border` | `#DCE5F0` | `#2A3B53` |
| `primary` | `#2563EB` | `#78A9FF` |
| `primaryHover` | `#1D4ED8` | `#9ABEFF` |
| `primaryContrast` | `#FFFFFF` | `#0B1220` |
| `selection` | `#E8F0FF` | `#19345B` |
| `focus` | `#2563EB` | `#78A9FF` |

**Acentos por módulo y estados semánticos:**

| Entidad / Estado | Claro | Oscuro |
|---|---|---|
| **Planner** | `#2563EB` | `#78A9FF` |
| **Tasks** | `#7C3AED` | `#B69BFF` |
| **Sync** | `#0E7490` | `#67E8F9` |
| **Intelligence** | `#4F46E5` | `#A5B4FC` |
| **AssisGo** | `#0D9488` | `#5EEAD4` |
| **Éxito** | `#15803D` | `#4ADE80` |
| **Advertencia** | `#B45309` | `#FBBF24` |
| **Error** | `#DC2626` | `#F87171` |
| **Información** | `#2563EB` | `#78A9FF` |
| **Neutral** | `#64748B` | `#94A3B8` |

**Implementación del Modo Sistema en Qt 6.12 (cambio en caliente sin reinicio):**
- `ThemeController` (Python `QObject`) lee `appearance.theme` (`"system"` por defecto, `"light"`, `"dark"`) desde `nexora_config.json` **antes** de cargar `Main.qml`.
- En modo `"system"`, consulta `QGuiApplication.styleHints().colorScheme()` (`Qt.ColorScheme.Dark` / `Qt.ColorScheme.Light`) y conecta la señal `QStyleHints.colorSchemeChanged` para alternar automáticamente los tokens de `Theme.qml` en tiempo real cuando Windows/macOS/Linux cambia de tema, sin reiniciar la app.
- Cuando el usuario cambia manualmente entre *Sistema*, *Claro* y *Oscuro* desde Configuración o la barra superior, `ThemeController` emite `effectiveThemeChanged`, los colores transicionan suavemente (`ColorAnimation` de 150 ms) y se persiste inmediatamente el cambio en `nexora_config.json`.

**Tipografía embebida (`QFontDatabase.addApplicationFont` en `main.py`):**
- **Space Grotesk** (SemiBold/Bold): logotipo NEXORA, títulos de módulo y encabezados de página.
- **Inter** (Regular/Medium/SemiBold): cuerpo de texto, formularios, menús, tarjetas y listas.
- **JetBrains Mono** (Regular/Medium): franjas horarias (`08:00 - 09:59`), códigos de asignatura (`SS463`), códigos de aulas (`303-INFORMATICA`), IDs de docentes y versiones (`v2`).

### 4.7.3. Estándar de animaciones y transiciones en Qt Quick/QML

Todas las animaciones se centralizan en `Motion.qml` respetando la bandera `reducedMotion` (cuando está activa, todas las duraciones se reducen a `0 ms` o `1 ms` instantáneo):

| Elemento visual | Duración objetivo | Mecanismo Qt Quick/QML | Curva de aceleración |
|---|---|---|---|
| Cambio de módulo / panel | `180 ms` (150–220) | `StackView` (`replaceEnter` / `replaceExit` con `Opacity` + `Y: 8→0`) | `Easing.OutCubic` |
| Cambio de pestaña | `150 ms` (120–180) | `Behavior on x` en indicador activo + crossfade de contenido | `Easing.OutCubic` |
| Apertura/cierre barra lateral | `220 ms` (180–250) | `State` (`expanded`/`collapsed`) + `Transition` sobre `implicitWidth` | `Easing.InOutCubic` |
| Drawer de AssisGo | `220 ms` (180–250) | `Transition` sobre `x` / `implicitWidth` + opacidad suave | `Easing.OutCubic` |
| Aparición de tarjetas | `180 ms` (150–220) | `NumberAnimation` de `opacity` y ligera elevación en `Component.onCompleted` (sin escalonamiento excesivo en listas grandes) | `Easing.OutQuad` |
| Apertura/cierre de diálogos | `190 ms` (160–220) | `Popup.enter` / `Popup.exit` (`scale 0.96→1.0` + `opacity 0→1` + scrim) | `Easing.OutCubic` |
| Hover de botones y controles | `120 ms` (100–150) | `Behavior on color` y `Behavior on border.color` | `Easing.OutQuad` |
| Cambios de estado / progreso | `160 ms` (120–200) | `Behavior on value` en barras/anillos y `ColorAnimation` en badges | `Easing.OutCubic` |

**Guardrails de rendimiento y UX:** Nunca animar celdas individuales dentro de grillas grandes de calendario o tablas de >50 filas; nunca bloquear la entrada del mouse/teclado durante una transición; desactivar bucles infinitos salvo indicadores activos de carga real (`busy === true`).

### 4.7.4. Accesibilidad y adaptación a resoluciones

- **Resoluciones soportadas:** Mínimo funcional `1280×720`, diseño base `1440×900`, escalado nativo HiDPI (`125%`, `150%`, `200%`) hasta `3840×2160` usando unidades lógicas `dp` y `Layouts` (`RowLayout`, `ColumnLayout`, `GridLayout`) en lugar de coordenadas fijas.
- **Comportamiento adaptativo:** Por debajo de `1360 px` de ancho, la barra lateral colapsa automáticamente al modo compacto (`72 px`) y el drawer de AssisGo pasa a modo *overlay* en vez de comprimir el contenido.
- **Accesibilidad:** Anillos de foco visibles (`Theme.focus`), orden de tabulación consistente, propiedades `Accessible.role` y `Accessible.name` en componentes base, contrastes verificados WCAG AA y atajos de teclado (`Ctrl+1..4` módulos, `Ctrl+K` búsqueda rápida, `Ctrl+J` abrir/cerrar AssisGo, `Ctrl+,` configuración).

---

## 4.8. Persistencia de configuración (`nexora_config.json`)

### 4.8.1. Ubicación multiplataforma y separación de responsabilidades

`nexora_config.json` **nunca** se almacena dentro del directorio de instalación ni depende del directorio de trabajo actual (`cwd`). Se resuelve mediante `platformdirs.user_config_dir(appname="NEXORA", appauthor=False, roaming=True)`:

| Sistema operativo | Ruta de `nexora_config.json` (preferencias) | Ruta de `nexora.db` y logs (datos operativos) |
|---|---|---|
| **Windows (inicial)** | `%APPDATA%\NEXORA\nexora_config.json` | `%LOCALAPPDATA%\NEXORA\data\nexora.db` y `logs\` |
| **Linux** | `~/.config/NEXORA/nexora_config.json` | `~/.local/share/NEXORA/data/nexora.db` |
| **macOS** | `~/Library/Application Support/NEXORA/nexora_config.json` | `~/Library/Application Support/NEXORA/data/nexora.db` |

**Frontera estricta de almacenamiento (3 almacenes independientes):**
1. **`nexora_config.json` (Preferencias de usuario y UI):** Tema (`system`/`light`/`dark`), estado de ventana/sidebar, idioma/zona horaria, preferencias de Planner, Tasks, carga diaria, notificaciones, flags no sensibles de Sync e IA.
2. **Base de datos SQLite (`nexora.db`) (Datos operativos y transaccionales):** Periodos, asignaturas, docentes, grupos, sesiones, coincidencias históricas, horarios y sus versiones, actividades, planes, etapas, jornadas, instrucciones, eventos, historial de estados, recomendaciones, logs de sincronización, conversaciones y operaciones de AssisGo.
3. **Almacén seguro del SO (`keyring`) (Secretos y credenciales):** Claves API de OpenAI/Gemini/OpenRouter, tokens OAuth2 (`access_token`, `refresh_token`) de Google Calendar y cualquier credencial sensible. **Prohibido guardar secretos en `nexora_config.json`.**

### 4.8.2. Ciclo de vida: creación, carga, validación, migraciones y recuperación

1. **Pre-arranque (antes de montar la UI QML):** `ConfigManager.load()` localiza `nexora_config.json`.
   - **Si no existe:** crea los directorios padre, instancia `NexoraConfig()` con valores predeterminados y ejecuta escritura atómica.
   - **Si existe:** lee UTF-8, parsea JSON y evalúa `schema_version`.
2. **Migraciones de esquema (`schema_version`):** Si `schema_version < CURRENT_SCHEMA_VERSION`, aplica migradores secuenciales (`v1 -> v2 -> ...`) respaldando previamente `nexora_config.v{N}.bak.json`.
3. **Validación estricta con Pydantic v2:** Verifica tipos, rangos horarios (`05:00`–`23:00`), enumeraciones (`"system" | "light" | "dark"`), límites positivos de carga diaria y zona horaria válida IANA.
4. **Recuperación ante archivo corrupto o campos inválidos:**
   - Si el JSON es sintácticamente inválido: renombra el archivo roto a `nexora_config.corrupt.<timestamp>.bak`, genera uno nuevo con valores por defecto y registra una advertencia visible en la UI.
   - Si solo algunas claves son inválidas o desconocidas: conserva todas las claves válidas, sustituye únicamente las corruptas por su valor por defecto, preserva respaldo `.bak` y guarda la versión saneada.
5. **Escritura atómica y guardado seguro:**
   - Cada cambio en Configuración (especialmente el **cambio de tema Sistema/Claro/Oscuro**) dispara un guardado inmediato (o *debounced* de 300 ms para sliders/redimensionado de ventana) y un flush final en `aboutToQuit`.
   - El algoritmo de guardado escribe primero a `nexora_config.json.tmp`, invoca `file.flush()` + `os.fsync(fd)` y reemplaza atómicamente mediante `os.replace(tmp, target)`, evitando corrupción por cierres abruptos o cortes de energía.

### 4.8.3. Estructura definitiva propuesta de `nexora_config.json`

```json
{
  "schema_version": 1,
  "appearance": {
    "theme": "system",
    "reduced_motion": false,
    "ui_density": "comfortable",
    "accent_override": null
  },
  "window": {
    "width": 1440,
    "height": 900,
    "x": null,
    "y": null,
    "maximized": false,
    "sidebar_collapsed": false,
    "assisgo_drawer_open": false,
    "last_module": "dashboard"
  },
  "locale": {
    "language": "es-CO",
    "date_format": "DD/MM/YYYY",
    "time_format": "24h",
    "first_day_of_week": "monday",
    "timezone": "America/Bogota"
  },
  "planner": {
    "preferred_start": "06:00",
    "preferred_end": "20:00",
    "allowed_days": ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday"],
    "allow_saturdays": true,
    "avoid_saturdays_weight": 60,
    "rest_days": ["sunday"],
    "min_gap_between_classes_minutes": 0,
    "campus_transition_buffer_minutes": 30,
    "prefer_compact_schedule": true,
    "preferred_attendance_days": 5,
    "group_upc08_upc09_same_day": true,
    "exclude_regional_groups_by_default": true,
    "exclude_admin_groups_by_default": true,
    "default_campus_zone": "CAMPUS"
  },
  "daily_load": {
    "max_daily_work_hours": 4.0,
    "max_daily_sessions": 4,
    "min_session_minutes": 30,
    "max_session_minutes": 120,
    "break_between_sessions_minutes": 15,
    "max_consecutive_sessions": 2,
    "reserved_free_buffer_minutes": 60,
    "preferred_study_windows": [
      { "start": "08:00", "end": "12:00" },
      { "start": "14:00", "end": "18:00" }
    ]
  },
  "tasks": {
    "default_priority": "normal",
    "default_category": "taller",
    "default_session_duration_minutes": 90,
    "auto_start_on_first_session": true,
    "default_view": "list",
    "safety_margins_days": {
      "over_21_days": { "min": 7, "max": 14 },
      "days_8_to_21": { "min": 3, "max": 7 },
      "days_3_to_7": { "min": 1, "max": 2 },
      "days_1_to_2": { "min": 0, "max": 1 },
      "same_day": { "min": 0, "max": 0 }
    },
    "pdf_export_default_dir": null
  },
  "notifications": {
    "enabled": true,
    "default_reminder_minutes": 5,
    "session_reminders_enabled": true,
    "deadline_reminders_enabled": true,
    "deadline_advance_hours": 24,
    "desktop_sound_enabled": true
  },
  "sync": {
    "google_calendar_enabled": false,
    "auth_mode": "byo_client_secret",
    "selected_target_calendar_id": null,
    "read_external_calendar_ids": [],
    "sync_classes": true,
    "sync_work_sessions": true,
    "sync_deadlines": true,
    "auto_sync_interval_minutes": 30,
    "conflict_policy": "ask_user"
  },
  "intelligence": {
    "mode": "disabled",
    "usage_notice_acknowledged": false,
    "local_ram_profile": "auto",
    "local_idle_shutdown_seconds": 180,
    "cloud_provider": "gemini",
    "cloud_connection_name": "",
    "cloud_model": "gemini-2.5-flash",
    "cloud_custom_base_url": null,
    "temperature": 0.3,
    "monthly_token_limit": 500000,
    "proactive_recommendations_enabled": true,
    "assisgo_require_write_confirmation": true
  }
}
```

### 4.8.4. Verificación explícita de persistencia de temas

Al iniciar NEXORA (`bootstrap.py`), se garantiza el orden `ConfigManager.load() -> ThemeController.apply(config.appearance.theme) -> QQmlApplicationEngine.load("Main.qml")`. Esto elimina cualquier parpadeo (*flash*) de tema claro al arrancar en modo oscuro y asegura que las tres opciones (**Sistema**, **Claro** y **Oscuro**) se conserven exactamente iguales tras cerrar y reabrir la aplicación.

---

## 4.9. Plan de implementación de Planner

El módulo **Planner** constituye el corazón académico de NEXORA. Su diseño está basado en la **auditoría exhaustiva página por página de los cuatro PDF reales de Academusoft 4.0** adjuntos (`60 páginas` en total).

### 4.9.1. Auditoría empírica de los cuatro PDF reales de Academusoft 4.0

| Documento real | Período | Páginas | Listado de docentes | Vigencias detectadas | Observaciones estructurales clave |
|---|---|---:|---|---|---|
| `Consultar-Horario_2025-2.pdf` | `2 - 2025` | 15 | Pág. 1–2 (~134 docentes) | `11-08-2025` a `12-12-2025` | Oferta completa (~38+ asignaturas). Incluye grupos administrativos (`CAMBIAR DE GRUPO` en `FS329`), sedes (`SEDE EL COPEY`), deportes explícitos en `UPC08` y aulas `BELLAS ARTES` en `UPC09`. |
| `Consultar-Horario_2026-1.pdf` | `1 - 2026` | 18 | Pág. 1–2 (~143 docentes) | **Heterogéneas:** `23-02-2026..26-06-2026` y `16-02-2026..30-06-2026` | Múltiples grupos con números repetidos por sede (`11-BANCO` vs `11-PLATO` en `MT104`; `05-CAMPUS` vs `05-PLATO` en `SS105`); colisión horizontal en `ING302` pág. 6; `09-CAMBIARSE` en `FC407`. |
| `Consultar-Horario_2026-2.pdf` | `2 - 2026` | 20 | Pág. 1–2 (~152 docentes) | `03-08-2026` a `15-12-2026` | **Co-docencia (2 IDs en un bloque)** en `SS105 G02` (pág. 11: `12722868` y `77095451`) y `SS303 G04` (pág. 12: `49608569` y `77196259`). Franja atípica `18:00 - 19:39` en `UPC23 G07` (pág. 19). Referencia más reciente para inferir `UPC08` y `UPC09`. |
| `Consultar-Horario_2027-1.pdf` | `1 - 2027` | 7 | `No se encontraron registros.` | `08-02-2027` a `21-06-2027` | **Oferta preliminar objetivo:** 29 asignaturas, 100% de grupos en `NDOC`. `UPC08` pierde el nombre del deporte (`31-CAMPUS`, `22-CAMPUS`, etc.) y `UPC09` tiene 100% `NDOC` + `NREF` perdiendo las aulas de Bellas Artes. |

### 4.9.2. Casos borde reales detectados que determinan el diseño del procesador PDF

El análisis de los 4 PDF demostró por qué **un lector secuencial de texto falla catastróficamente**:

1. **Cortes de tarjetas a través de saltos de página (*cross-page splits*):** Ocurren sistemáticamente en todos los documentos (p. ej., `2027-1` pág. 1→2 en `MT301B`, pág. 2→3 en `SS301`, pág. 3→4 en `SS407`, pág. 6→7 en `UPC01` donde incluso se parte el nombre `Grupo : 33 - PRIMER` / `SEMESTRE`; `2025-2` pág. 2→3 donde solo caen las fechas de `FC407`; `2026-1` pág. 9→10 donde las 6 columnas de `MT403` se parten justo tras la línea `Grupo :`).
2. **Encabezado de días no repetido:** La barra amarilla `Lunes | Martes | Miércoles | Jueves | Viernes | Sábado | Domingo` aparece **una sola vez** (pág. 1 en `2027-1`, pág. 2 en históricos) y no se repite en las páginas siguientes. Además, los anchos de columna son desiguales (la columna `Miércoles` es más ancha que `Lunes`/`Martes`, haciendo que `202-BLOQ I-INFORMATI` quepa en 1 línea en Miércoles y salte a 2 líneas en Lunes).
3. **Docentes en grilla ausentes del `Listado de Docentes`:** En `2025-2`, asignaturas de servicio (`HM201`, `SS407`, `UPC01`) referencian cédulas como `49742040`, `91290987`, `12646751`, `49606471` que **no están** en el encabezado `Listado de Docentes` de ese mismo PDF, aunque varios sí aparecen con nombre completo en `2026-1` y `2026-2`.
4. **Co-docencia (múltiples IDs por sesión):** Un mismo bloque de clase puede listar 2 o más cédulas numéricas consecutivas antes del aula (`SS105 G02` y `SS303 G04` en `2026-2`).
5. **Colisión horizontal de texto entre columnas adyacentes:** Aulas largas (`01-AULA-VIRTUALTECA` en `UPC01`) o etiquetas largas (`06-ING.AGROINDUSTRIAL` junto a `07-ING.AGROINDUSTRIAL` en `2026-1` pág. 6) invaden visualmente el borde de la columna vecina.
6. **Múltiples sesiones del mismo grupo en el mismo día:** P. ej. `FC407 G06` Martes (`2025-2` pág. 2: `10:00-11:59` en `403-BLQ-H` y `12:00-12:59` en `201-BLQ-H`), `SS407 G20` Viernes (`2026-1`), `ING302 G07/G08` Sábado (`2025-2`).
7. **Números de grupo repetidos con distinta sede en la misma asignatura:** P. ej. `MT104` (`2026-1` pág. 7) tiene simultáneamente `11- BANCO ING SISTEMAS` y `11- PLATO ING SISTEMAS`, así como `01-ING.AMBIENTAL` y `01-COPEY`. Por tanto, la identidad del grupo exige `(numero_normalizado, etiqueta_normalizada)`.
8. **Variaciones tipográficas y artefactos:** Pie de página `PÃ¡g.` (mojibake UTF-8) sin número; horarios sin espacio antes del guion en Sábado (`08:00- 09:59`); horas finales `:59` que representan bloques exactos hasta `:00` siguiente; separadores inconsistentes (`02-CAMPUS`, `02- CAMPUS`, `02 - CAMPUS`, `15 CAMPUS`, `9-VIRTUAL PLATO`); alias de aulas (`P. LA VALLENATA` = `PARQUE LA VALLENATA`, `402H-CAMPUS` = `402-BLQ-H-CAMPUS`, `202-BLOQ I-INFORMATI` = `202-BLQ I-INFORMATI`).
9. **Pérdida de metadatos semánticos en `2027-1` para `UPC08` y `UPC09`:** En `2027-1`, los 9 grupos de `UPC09` salen con `NREF` y sin nombre cultural, pero todos coinciden en `(número, día, franja)` con `2026-2`, revelando sus disciplinas reales y su sede en **Bellas Artes**. Análogamente, `UPC08` pierde el nombre del deporte (`RUGBY`, `VOLEIBOL`, `FUTBOL`, `BALONCESTO`) recuperable por comparación histórica.

### 4.9.3. Pipeline de extracción PDF por coordenadas 2D y OCR de respaldo

1. **Pre-verificación de capa textual:** Abre el PDF con `pdfplumber` (`pdfplumber==0.11.11`). Verifica densidad de caracteres por página.
   - Si ≥ 95% de páginas contienen texto vectorial (caso real de Academusoft), ejecuta el extractor vectorial directo.
   - Si detecta páginas escaneadas sin texto (imagen), invoca `OcrFallbackAdapter` (renderizado a 300 DPI con `pypdfium2` + extracción de palabras con cajas `(x0, y0, x1, y1)` mediante `pytesseract` + Tesseract OCR si el extra `[ocr]` está instalado; de lo contrario, notifica claramente cómo activar OCR de respaldo).
2. **Extracción de metadatos y `Listado de Docentes`:** Detecta encabezados por coordenadas y franjas amarillas/grises (`Unidad Regional`, `Pensum`, `Programa`, `Período del Programa`, `Metodología`, `Nivel`, `Modalidad`). Itera filas de `Listado de Docentes` hasta detectar la leyenda `NREF :::` o la barra `Lunes..Domingo`. Normaliza nombres (elimina puntos sueltos y espacios dobles).
3. **Calibración dinámica de columnas (`ColumnCalibrator`):** Localiza las palabras `Lunes`, `Martes`, `Miércoles`, `Jueves`, `Viernes`, `Sábado`, `Domingo` y los rectángulos de fondo de la barra de encabezado. Construye 7 intervalos horizontales `[col_left[d], col_right[d]]` persistentes para todo el documento.
4. **Segmentación vertical por bandas de asignatura:** Identifica franjas grises horizontales que abarcan el ancho de la tabla cuyo texto cumple el patrón `^[A-Z0-9]{4,8}\s*-\s*.+-\s*Estado\s*:\s*[A-Z]+$` (ej. `SS463 - BASE DE DATOS - Estado : ACTIVO`). Cada banda cierra cualquier tarjeta abierta en las 7 columnas y establece `active_subject`.
5. **Asignación de líneas a columnas con protección anti-colisión:** Descarta texto fuera del marco azul (`PÃ¡g.`, `Fecha del Reporte`, `Academusoft`). Agrupa caracteres/palabras por línea vertical (`top` con tolerancia ±2 pt) y las asigna a su columna usando intersección de cajas (y corte en frontera `col_right[d]` cuando un texto largo como `01-AULA-VIRTUALTECA` invade la columna vecina).
6. **Máquina de estados por columna con costura *cross-page*:**
   - Mantiene `column_buffer[0..6]` entre páginas mientras no aparezca una nueva banda de asignatura.
   - Dentro de cada columna, segmenta bloques por cada inicio `Grupo\s*:` y clasifica sus líneas en:
     - `header_grupo`: 1 a 3 líneas hasta encontrar el primer marcador de docente (`NDOC` o cadena numérica de 6–11 dígitos).
     - `docentes[]`: 0 (si `NDOC`), 1 o N identificaciones numéricas consecutivas (soporta co-docencia).
     - `ubicacion`: 1 a 2 líneas (`NREF` o nombre de aula/escenario) antes de la línea de horario.
     - `horario`: patrón `^(\d{2}:\d{2})\s*-\s*(\d{2}:\d{2})$` (tolera `08:00- 09:59`).
     - `fechas`: dos líneas `DD-MM-YYYY` (`fecha_inicio`, `fecha_fin`).
   - Cada sesión guarda **procedencia exacta** (`documento_id`, `pagina_inicio`, `pagina_fin`, `columna_dia`, `bbox_json`, `texto_crudo`) y dispara alertas de auditoría ante anomalías (fechas faltantes, horas atípicas como `19:39`, docente no listado).
7. **Normalización y clasificación semántica:**
   - **Horas:** `16:00 - 17:59` se conserva como texto original y se normaliza matemáticamente a intervalo semiabierto `[960, 1080)` minutos (`16:00` a `18:00`, tratando `:59` como cierre exacto de bloque +1 min, excepto minutos no terminados en `9` como `19:39` que se respetan al minuto exacto y emiten advertencia informativa).
   - **Aulas y Zonas/Sedes:** Tabla de normalización canónica clasifica ubicaciones en zonas: `CAMPUS_PRINCIPAL` (`BLQ A/B/C/E/H`, `INFORMATICA`, `SALA INTERNET`, `LAB TECH`, `BIBLI`, `403-F`), `BELLAS_ARTES` (`BELLAS ARTES`, `LAB. DE DIBUJO/TEATRO/DANZA/CERAMICA`), `DEPORTIVO_INTERNO` (`CANCHA FUTBOL`, `MICROFUTBOL`, `BALONCESTO`, `PISCINAS`), `PARQUE_LA_VALLENATA` (`P. LA VALLENATA`, `PARQUE LA VALLENATA`, `CANCHA MICRO-VALLENA`), `VIRTUAL` (`VIRTUALTECA`, `VIDEOCONFERENCI`), `SIN_RECURSO` (`NREF`).
   - **Clasificación de grupos (`GroupCategory`):** `CAMPUS`, `BELLAS_ARTES`, `DEPORTIVO`, `REGIONAL` (`PLATO`, `BANCO`, `COPEY`, `MAGDALENA`), `VIRTUAL_REMOTO` (`VIRTUAL`, `REMOTO`), `ADMINISTRATIVO` (`CAMBIAR DE GRUPO`, `CAMBIARSE`).
8. **Re-importación incremental con reconciliación multi-etapa del mismo periodo:** Al importar una nueva versión de `Consultar-Horario_2027-1.pdf` (cuando la universidad publique docentes, ajuste aulas/vigencias o agregue asignaturas faltantes), el sistema **no depende de una única clave rígida** sino que aplica una reconciliación en 4 etapas por cada grupo identificado por `(periodo_id, asignatura_codigo_canonico, codigo_grupo_canonico)`:
   - **Huella de contenido de sesión (`session_fingerprint`):** Hash determinista sobre `(dia_semana, hora_inicio_min, hora_fin_min, ubicacion_canonica, fecha_inicio, fecha_fin)` más índice ordinal cuando un grupo tiene sesiones duplicadas en la misma franja.
   - **Etapa 1 — Coincidencia exacta (1:1):** Empareja sesiones con `session_fingerprint` idéntico; actualiza únicamente `NDOC → docente real` y trazabilidad de origen (`fuente_pagina`, `bbox_json`) sin tocar datos manuales.
   - **Etapa 2 — Coincidencia estructural fuerte (1:1 unívoca):** Para las sesiones no emparejadas del mismo grupo, busca coincidencias unívocas por: (a) mismo `(dia_semana, hora_inicio_min, hora_fin_min)` cuando solo cambió `ubicacion` (`NREF → aula` o cambio de salón) o `vigencia`, o (b) mismo `(dia_semana, ubicacion_canonica)` con ajuste de franja horaria. Actualiza *in-place* preservando `sesion_clase.id`, registra el diff en `RegistroImportacion.advertencias_json` y **respeta intactos los campos con `es_override_manual = True`**.
   - **Etapa 3 — Detección de coincidencias ambiguas:** Si dentro de un grupo con múltiples sesiones (p. ej. `FC407 G06` Martes con dos bloques) existen candidatos empatados o cambios simultáneos de día, horario y ubicación, **no realiza fusión silenciosa**: marca los registros en `reconciliacion_estado = pendiente_revision` y presenta un panel de validación al usuario.
   - **Etapa 4 — Altas y bajas seguras:** Sesiones nuevas sin contraparte se insertan como nuevas; sesiones previas ausentes en la nueva oferta se marcan `activa_en_ultima_oferta = False` (**nunca se borran físicamente** si están referenciadas por una `VersionHorario` guardada), notificando claramente si algún horario planificado o matriculado quedó afectado.

### 4.9.4. Motor de comparación histórica multifactorial

Para inferir docentes (y atributos perdidos como el deporte en `UPC08` o el aula de Bellas Artes en `UPC09`) en ofertas preliminares con `NDOC`/`NREF`:

1. **Enriquecimiento previo del directorio de docentes:** Cruza todos los periodos históricos cargados para completar nombres de cédulas que faltaban en el encabezado de un periodo pero sí existían en otro.
2. **Puntuación multifactorial ponderada (0–100 puntos) entre un grupo objetivo $g_T$ y un candidato histórico $g_H$ de la misma asignatura (`codigo` exacto o similitud `RapidFuzz` ≥ 90%):**
   - **Coincidencia de patrón semanal de días y franjas horarias (peso 40%):** Índice de Jaccard sobre tuplas `(dia_semana, hora_inicio, duracion_min)` de todas las sesiones del grupo.
   - **Coincidencia de número y etiqueta de grupo normalizados (peso 25%):** Coincidencia exacta de número (`01..67`) y afinidad de etiqueta/sede (`CAMPUS`, `PRIMER SEMESTRE`, etc.).
   - **Coincidencia de aula / ubicación canónica (peso 20%):** Exacta (100%), mismo bloque/laboratorio (70%), misma zona (40%), neutra si uno es `NREF` (redistribuye peso hacia horario+grupo).
   - **Consistencia multi-periodo y recencia (peso 15%):** Ponderación temporal (`2026-2`: `1.00`, `2026-1`: `0.75`, `2025-2`: `0.50`) + bono si el mismo docente repitió ese patrón en ≥ 2 periodos consecutivos.
3. **Clasificación obligatoria en 5 niveles de confianza:**
   - **Alta (≥ 80 pts y sin conflicto):** Un único docente dominante con coincidencia fuerte de horario + grupo (+ aula si existe) en el periodo más reciente o en ≥ 2 históricos.
   - **Media (60–79 pts):** Coincidencia sólida de grupo + horario parcial o rotación leve de aula/día.
   - **Baja (40–59 pts):** Similitud parcial (ej. solo número de grupo o solo una sesión coincidente).
   - **Conflictiva:** Dos o más docentes distintos alcanzan puntaje alto/similar en el mismo patrón entre los históricos recientes (p. ej. rotación de docente entre `2026-1` y `2026-2` en `FS202` o `SS463`). Se muestran todos los candidatos con sus periodos de origen.
   - **Sin coincidencia (< 40 pts o asignatura nueva):** Sin inferencia aplicable.
4. **Regla estricta de transparencia:** Toda sugerencia muestra el chip de confianza, el periodo/grupo de evidencia (ej. *"Sugerido por 2026-2 · Grupo 18-VOLEIBOL · Confianza Alta"*) y botones de **Confirmar manualmente** / **Cambiar docente** / **Descartar**. Nunca se etiqueta como docente oficial confirmado del periodo objetivo.

### 4.9.5. Modelo matemático del generador de horarios (HiGHS MILP / `highspy`)

El motor `HiGHSScheduleSolver` (`highspy==1.16.1`, MIT) formula el problema como un **Modelo de Programación Lineal Entera Mixta (MILP)** exacto sobre las asignaturas seleccionadas por el estudiante y sus grupos elegibles del periodo objetivo:

- **Variables de decisión:**
  - $x_{a,g} \in \{0, 1\}$: vale `1` si se selecciona el grupo $g$ para la asignatura $a$.
  - $d_k \in \{0, 1\}$: vale `1` si el estudiante asiste a clase el día $k \in \{\text{Lun}..\text{Dom}\}$ (enlazado linealmente mediante $x_{a,g} \le d_k$ para cada grupo con sesión el día $k$).
  - $s_k^{\min}, s_k^{\max} \in \mathbb{R}_{\ge 0}$ y $\text{gap}_k \in \mathbb{R}_{\ge 0}$: inicio más temprano, fin más tardío y minutos de huecos muertos en el día $k$ (modelados con linealización *Big-M* acotada a 1440 minutos).
  - $z_{\text{upc}} \in \{0, 1\}$: vale `1` si `UPC08` y `UPC09` (cuando ambas son seleccionadas) caen en el **mismo día** sin conflictos y respetando el margen de transición configurado (linealizado con variables de par $y_{g_8, g_9} \le x_{\text{UPC08}, g_8}$, $y_{g_8, g_9} \le x_{\text{UPC09}, g_9}$, $\sum y_{g_8, g_9} = z_{\text{upc}}$ para pares del mismo día compatibles).

- **Restricciones duras (obligatorias — 100% garantizadas):**
  1. **Selección única por asignatura:** $\sum_{g \in G_a} x_{a,g} = 1$ para toda asignatura obligatoria seleccionada $a \in A$.
  2. **Solo grupos elegibles del periodo objetivo:** Se excluyen grupos inactivos y, por defecto, grupos clasificados como `REGIONAL` o `ADMINISTRATIVO` (salvo que el usuario habilite explícitamente ese filtro).
  3. **No superposición de sesiones (respetando vigencia de fechas y margen mínimo):** Para cualquier par de sesiones $(s_1, s_2)$ de distintos grupos $(a_1,g_1)$ y $(a_2,g_2)$ en el mismo día cuyas vigencias $[f_{\text{ini}}, f_{\text{fin}}]$ se solapen y cuyos intervalos horarios cumplan $\text{ini}_1 < \text{fin}_2 + m$ y $\text{ini}_2 < \text{fin}_1 + m$ (donde $m$ es `min_gap_between_classes_minutes`, o `campus_transition_buffer_minutes` si pertenecen a zonas distintas como `CAMPUS_PRINCIPAL` vs `BELLAS_ARTES` vs `PARQUE_LA_VALLENATA`), se impone $x_{a_1,g_1} + x_{a_2,g_2} \le 1$.
  4. **Días excluidos / descansos obligatorios y bloqueos personales:** Ningún grupo con sesión en un día prohibido o superpuesto con un bloqueo fijo personal puede seleccionarse ($x_{a,g} = 0$).
  5. **Rango horario duro (si el usuario lo marca como obligatorio):** Grupos con sesiones fuera de `[hora_min_dura, hora_max_dura]` se fijan en `0`.

- **Función objetivo multi-criterio (preferencias blandas ponderadas, normalizadas 0–100):**
  - $+W_{\text{doc\_pref}}$ si el docente (confirmado o validado/sugerido con confianza aceptada por el usuario) coincide con el **docente preferido**; $+W_{\text{doc\_alt}}$ si coincide con el **alternativo**.
  - $+W_{\text{upc08\_09}} \cdot z_{\text{upc}}$ (**preferencia fuerte configurable**): recompensa significativamente ubicar `UPC08` y `UPC09` en el mismo día, verificando ausencia de cruces y margen de transición configurado por el usuario entre sus ubicaciones (p. ej. `PARQUE_LA_VALLENATA` ↔ `BELLAS_ARTES`), **sin inventar tiempos de desplazamiento** y permitiendo soluciones válidas en días distintos si no es viable el mismo día.
  - $-W_{\text{sabado}} \cdot d_{\text{sab}}$ si el usuario prefiere evitar sábados.
  - $-W_{\text{franja}}$ por minutos fuera del rango horario preferido blando.
  - $-W_{\text{huecos}} \cdot \sum_k \text{gap}_k$ para minimizar tiempos muertos entre clases.
  - $-W_{\text{dias}} \cdot \sum_k d_k$ o penalización por desviarse de `preferred_attendance_days`.
  - $-W_{\text{traslados}}$ por cambios de zona geográfica en un mismo día (p. ej. Campus ↔ Bellas Artes ↔ Parque La Vallenata).
  - $-W_{\text{desbalance}}$ por sobrecarga de horas académicas concentradas en un solo día.

- **Modelo estructurado de resultado del solver (`ScheduleSolveOutcome`) y traducción a UI:**
  - El tiempo de ejecución se valida mediante **benchmarks sobre escenarios representativos** (4–6 asignaturas típicas, 8–10 asignaturas con alta densidad de grupos como `UPC01`/`SS407` y casos con `UPC08+UPC09`), bajo un `time_limit` configurable (por defecto `5.0 s`), sin prometer una cota universal fija.
  - En lugar de colapsar el resultado en un único enum ambiguo (donde `TIME_LIMIT` pudiera confundirse con ausencia de solución), `HiGHSScheduleSolver` retorna un objeto `ScheduleSolveOutcome` que **separa cinco dimensiones ortogonales**:
    1. **`termination_status` (estado de terminación del solver):** `OPTIMAL`, `TIME_LIMIT`, `ITERATION_LIMIT`, `MEMORY_LIMIT`, `INTERRUPTED` (cancelación cooperativa del usuario), `INFEASIBLE`, `UNBOUNDED_OR_INDETERMINATE`, `SOLVER_ERROR`.
    2. **`has_incumbent_solution` (`bool`):** indica si HiGHS dispone de al menos una solución primal candidata válida al detenerse.
    3. **`feasibility_status`:** `FEASIBLE_COMPLETE` (satisface 100% de las restricciones duras), `FEASIBLE_PARTIAL` (generada únicamente en el pase de recuperación tras infactibilidad) o `NO_SOLUTION`.
    4. **`is_proven_optimal` (`bool`):** solo es `True` cuando `termination_status == OPTIMAL` y `feasibility_status == FEASIBLE_COMPLETE`.
    5. **`mip_relative_gap` (`float | None`):** brecha relativa de optimalidad reportada por HiGHS cuando existe incumbente y cota dual (p. ej. `0.035` = 3.5%).

  **Tabla de traducción entre estados internos de HiGHS y presentación en NEXORA:**

  | Combinación interna HiGHS (`HighsModelStatus` + solución primal) | Representación en `ScheduleSolveOutcome` | Estado de presentación en UI de NEXORA |
  |---|---|---|
  | `kOptimal` + solución primal factible | `termination=OPTIMAL`, `has_incumbent=True`, `feasibility=FEASIBLE_COMPLETE`, `is_proven_optimal=True`, `gap=0.0` | **Óptimo probado** (alternativa completa seleccionable). |
  | `kTimeLimit` / `kIterationLimit` / `kInterrupt` + **incumbente factible disponible** | `termination=TIME_LIMIT` (o límite respectivo), `has_incumbent=True`, `feasibility=FEASIBLE_COMPLETE`, `is_proven_optimal=False`, `gap=valor` | **Válida (optimalidad no demostrada)** — muestra claramente el motivo de parada y el *gap* cuando esté disponible; seleccionable como horario válido, **nunca** etiquetada como óptima. |
  | `kTimeLimit` / `kIterationLimit` / `kMemoryLimit` / `kInterrupt` **sin incumbente** | `termination=...`, `has_incumbent=False`, `feasibility=NO_SOLUTION`, `is_proven_optimal=False` | **Sin solución en el límite actual** — ofrece ampliar `time_limit`, reducir asignaturas o relajar restricciones. |
  | `kInfeasible` | `termination=INFEASIBLE`, `has_incumbent=False`, `feasibility=NO_SOLUTION` → dispara pase parcial (`feasibility=FEASIBLE_PARTIAL`) | **Sin solución completa (conflictos detectados)** — muestra explicación de restricciones conflictivas y alternativas parciales separadas visualmente. |
  | `kUnbounded` / `kUnboundedOrInfeasible` / `kModelError` / `kSolveError` / `kUnknown` | `termination=UNBOUNDED_OR_INDETERMINATE` o `SOLVER_ERROR`, `has_incumbent=False`, `feasibility=NO_SOLUTION` | **Error técnico del optimizador** — registra diagnóstico en logs y muestra mensaje accionable sin cerrar la app. |

- **Generación de Top-K alternativas, resultados parciales y explicación de conflictos:**
  - Ejecuta cortes *no-good* (`sum(selected_vars) <= |A| - 1`) en iteraciones sucesivas de HiGHS para obtener hasta **5–10 alternativas diversas** ordenadas por puntaje de compatibilidad (`0–100%`), mostrando junto a cada una su etiqueta derivada de `ScheduleSolveOutcome` (p. ej. *Óptimo probado* vs. *Válida — límite de tiempo, gap 2.4%*) y un **resumen explicable de sacrificios** (*"Cumple 4/5 docentes preferidos; agrupa UPC08 y UPC09 el jueves con 60 min libres entre ambas; 1 hora de hueco el martes; sin sábados"*).
  - **Tratamiento ante `INFEASIBLE`:** Ejecuta un segundo pase MILP de **Máxima Satisfacción de Subconjunto** (relajando $\sum_{g \in G_a} x_{a,g} \le 1$ y maximizando asignaturas cubiertas) combinado con un analizador de restricciones conflictivas (detección de asignaturas sin grupos tras filtros duros, pares mutuamente excluyentes y relajación selectiva de días excluidos/franja dura) para explicar las causas probables (*"MT303B solo tiene oferta el sábado y marcaste sábado como día excluido"* o *"SS604 y SS802 se cruzan en todos los grupos elegibles"*).
  - **Regla estricta sobre soluciones parciales:** Toda alternativa parcial se marca con `es_parcial = True`, `feasibility_status = FEASIBLE_PARTIAL`, `is_proven_optimal = False`, lista explícitamente las asignaturas no ubicadas, se separa visualmente de las soluciones completas y **nunca** puede presentarse como solución óptima ni completa.

### 4.9.6. Edición manual, Mi Horario, Calendario y Disponibilidad

- **Edición manual versionada:** Permite cambiar grupo de una asignatura, sobreescribir docente/aula manualmente, añadir o quitar asignaturas y ajustar sesiones con validación de conflictos en tiempo real. Cada guardado relevante crea una `VersionHorario` y permite marcar explícitamente una versión como **Planificado** o **Matriculado** (única activa por periodo).
- **Mi horario:** Vistas semanal (grilla por bloques con color por asignatura y badges de zona/docente), diaria y lista detallada con vigencias y advertencias.
- **Calendario unificado y recurrencia con excepciones:** Vistas diaria, semanal y mensual integrando en el **MVP v1.0 (100% offline)** clases del horario activo, eventos personales, bloqueos locales, sesiones de trabajo de Tasks, fechas límite de entrega y —opcionalmente— compromisos externos importados manualmente desde archivos `.ics`. Soporta reglas de recurrencia (`RRULE`) con **excepciones por fecha cancelada** (`exdates`, p. ej. festivos en Colombia sin clase) e **instancias reprogramadas puntualmente** (`recurrencia_padre_id` + fecha original sustituida). En **Fase 6 (Sync)** se incorporan adicionalmente los eventos leídos desde Google Calendar sin modificar la lógica central del `AvailabilityEngine`.

---

## 4.10. Plan de implementación de Tasks

El módulo **Tasks** implementa la metodología funcional inspirada en **SIGA**, separando estrictamente la **Actividad**, su **Plan de Desarrollo versionado**, sus **Etapas/Jornadas/Instrucciones** y las **Sesiones de Trabajo** agendadas en el calendario.

### 4.10.1. Registro, categorías y ciclo de vida

- **Campos de registro:** Nombre, objetivos detallados, asignatura vinculada (opcional para tareas personales), fecha de entrega, hora de entrega opcional, prioridad (`baja`, `normal`, `alta`, `critica`), categoría (`consulta`, `taller`, `investigacion`, `estudio`, `exposicion`, `proyecto`, `lectura`, `personalizada`), archivos de referencia, tiempo estimado opcional (minutos), notas, subtareas y preferencias de planificación (p. ej. duración de sesión preferida o preferencia de horario).
- **Estrategia de archivos adjuntos locales (`AdjuntoActividad`):** Por defecto, los archivos adjuntos se copian al almacén local gestionado `%LOCALAPPDATA%\NEXORA\attachments\<actividad_id>\` (modo `copia_gestionada`) para evitar enlaces rotos si el usuario mueve o renombra el archivo original; opcionalmente puede elegirse modo `enlace_externo` (guardando ruta absoluta con verificación de existencia al abrir). Se valida tamaño máximo configurable (p. ej. 25 MB/archivo), se sanitiza el nombre contra *path traversal*, se guarda `sha256` y `tamano_bytes`, y el directorio `attachments/` se incluye en el respaldo local `.zip` de *Configuración → Datos*.
- **Máquina de estados de `Actividad`:**
  - `pendiente` → `en_desarrollo`: automática cuando inicia o se marca progreso en la primera jornada (configurable vía `tasks.auto_start_on_first_session`), o manual en cualquier momento.
  - `en_desarrollo` / `pendiente` → `finalizado`: **siempre requiere confirmación explícita del usuario** (incluso si todas las jornadas figuran completadas), registrando timestamp de cierre en `HistorialEstado`.
  - Transiciones manuales inversas (reabrir) permitidas con registro en `HistorialEstado`.
  - **Indicador independiente de vencimiento (`overdue_status`):** Calculado dinámicamente (`a_tiempo`, `por_vencer`, `vencida`) según reloj local (`America/Bogota`), independiente del estado (`pendiente`/`en_desarrollo`).
- **Estados por `JornadaPlan`:** `pendiente`, `en_desarrollo`, `completada`, `reprogramada`.

### 4.10.2. Planes de desarrollo, márgenes y plantillas deterministas (modo sin IA)

- **Jerarquía del plan:** `Actividad (1)` → `PlanDesarrollo (1)` → `VersionPlan (1..N)` → `EtapaPlan (1..N)` → `JornadaPlan (1..N)` → `InstruccionPlan (1..N)` y `SesionTrabajo (1..N)` (enlazada al calendario de Planner).
- **Regla anti-fragmentación:** Si el esfuerzo estimado cabe dentro de una sola sesión válida (≤ `daily_load.max_session_minutes` o en una única jornada viable), se programa en **1 solo día**; nunca se crean jornadas artificiales.
- **Separación estricta de las tres fechas y márgenes (`MarginCalculator`):** El dominio nunca confunde estas tres variables independientes:
  1. **`fecha_entrega` (+ `hora_entrega` opcional):** Fecha límite real fijada por el docente o el estudiante. El planificador **nunca la modifica**; sirve de base exclusiva para el indicador independiente de vencimiento (`overdue_status`).
  2. **`margen_seguridad_dias`:** Colchón configurable antes de la entrega según la tabla de `nexora_config.json`.
  3. **`fecha_meta_planificacion` (`fecha_entrega - margen_seguridad_dias`):** Fecha límite interna objetivo para completar la última jornada del plan. Si no hay disponibilidad suficiente antes de `fecha_meta_planificacion`, el sistema advierte y propone acercar *solo* la fecha meta interna hacia `fecha_entrega` (manteniendo intacta la fecha límite real).

| Tiempo restante hasta entrega | Margen objetivo antes de la entrega | Comportamiento si es inviable |
|---|---|---|
| Más de 21 días | 7–14 días antes | Advierte y reduce progresivamente hacia 3–7 días |
| 8–21 días | 3–7 días antes | Advierte y acerca progresivamente |
| 3–7 días | 1–2 días antes | Prioriza huecos tempranos |
| 1–2 días | Lo antes posible | Alerta de urgencia y propone redistribución |
| Mismo día | Desarrollo inmediato y viable | Calcula solo el trabajo viable y advierte sobrecarga |

- **Plantillas deterministas por categoría (funcionamiento 100% offline sin IA):** Cada categoría SIGA incluye una plantilla base parametrizable (p. ej., *Taller*: 1. Comprensión y lectura de enunciado → 2. Resolución por bloques → 3. Verificación y formato de entrega; *Investigación*: 1. Delimitación y fuentes → 2. Síntesis y borrador → 3. Redacción final y citación; *Exposición*: 1. Guion y estructura → 2. Diseño visual → 3. Ensayo). El usuario puede editar instrucciones, añadir/eliminar etapas o activar IA en v1.1 para personalizarlas según los objetivos reales de la actividad.

### 4.10.3. Acción «Reorganizar plan de desarrollo» (12 pasos deterministas)

La replanificación ordinaria opera **100% sin IA** (y opcionalmente enriquece el análisis con IA en v1.1), siguiendo estrictamente esta secuencia atómica:

1. Recupera la `VersionPlan` vigente de la actividad.
2. Identifica jornadas en estado `completada` (inmutables: nunca se borran ni se reprograman) y preserva todos los **registros de tiempo invertido** (`tiempo_real_min` y `tiempo_registrado_min`, incluidos avances parciales en jornadas `en_desarrollo`).
3. Identifica trabajo pendiente (jornadas `pendiente`/`en_desarrollo` y esfuerzo remanente descontando el avance real).
4. Recupera las instrucciones originales y notas acumuladas.
5. Consulta avances parciales y tiempo ya registrado.
6. Presenta al usuario el diálogo de actualización rápida de progreso (porcentaje/instrucciones ya hechas).
7. Consulta el `AvailabilityEngine` de Planner considerando clases, eventos locales, límites diarios y sesiones ya confirmadas (más eventos de Google Calendar si Sync está activo a partir de Fase 6).
8. Evalúa `fecha_entrega` real, `margen_seguridad_dias` y recalcula `fecha_meta_planificacion`.
9. Redistribuye deterministamente únicamente el trabajo pendiente en nuevas jornadas/sesiones viables (marcando las sesiones antiguas no completadas como `reprogramada` sin borrar su registro de tiempo si tuvieron avance).
10. Crea una nueva `VersionPlan (vN+1)` vinculada a la versión anterior (`version_origen_id`) preservando intactas todas las versiones previas y su historial.
11. Actualiza las `SesionTrabajo` y `EventoCalendario` en Planner dentro de la misma `UnitOfWork`.
12. Publica `PlanReorganizedEvent` en el `EventBus` interno (en el MVP v1.0 sin consumidor externo obligatorio; a partir de Fase 6, Sync escucha este evento para actualizar/cancelar los eventos correspondientes en Google Calendar).

### 4.10.4. Vistas y utilidades integradas

- **Vistas Lista y Kanban** (columnas `Pendiente`, `En desarrollo`, `Finalizado` con filtros por asignatura, prioridad, categoría, vencimiento y búsqueda instantánea).
- **Subtareas, notas enriquecidas, archivos adjuntos locales, cronómetro/registro opcional de tiempo invertido, historial auditable de cambios de estado y enlace directo** para saltar a las sesiones agendadas en Planner.
- **Exportación a PDF corporativo:** Botón disponible en cualquier versión del plan (actual o histórica), delegado al sistema descrito en la sección 4.16.

---

## 4.11. Plan de implementación de Sync

El módulo **Sync** coordina primero la coherencia interna entre módulos y luego la sincronización externa con **Google Calendar** (prioridad 1) y archivos **ICS**.

### 4.11.1. Sincronización interna

Mediante el `EventBus` de `Application`, las mutaciones relevantes emiten eventos tipados (`ScheduleActivatedEvent`, `PlanSessionsCreatedEvent`, `PlanReorganizedEvent`, `WorkSessionMovedEvent`, `ActivityCompletedEvent`):
- Mantiene sincronizadas las `SesionTrabajo` de Tasks con `EventoCalendario` en Planner.
- Marca los `EventoExterno` afectados como `pending_push` (creación, actualización o cancelación) para el ciclo de sincronización con Google Calendar, preservando trazabilidad incluso cuando el usuario trabaja sin conexión (*offline-first queue*).

### 4.11.2. Integración con Google Calendar (OAuth 2.0 cliente público PKCE + idempotencia reforzada)

- **Flujo de autenticación seguro (`oauth_flow.py` — cliente público RFC 8252):**
  - Implementa **OAuth 2.0 Desktop con PKCE (`S256`)**, parámetro `state` anti-CSRF y servidor loopback efímero en `http://127.0.0.1:<puerto_aleatorio>` abriendo el navegador del sistema.
  - **Naturaleza de cliente público:** De acuerdo con RFC 8252 y la documentación de Google para aplicaciones nativas/de escritorio, **una aplicación de escritorio no puede mantener confidencial un `client_secret`**. Por tanto, `client_secret.json` se trata explícitamente como **configuración pública del cliente OAuth** (almacenada en la carpeta de configuración local del usuario), y la seguridad real descansa en **PKCE, validación estricta de `state`, scopes mínimos, almacenamiento exclusivo de `access_token`/`refresh_token` en `keyring` del SO y revocación explícita al desconectar**.
  - **Doble modo de configuración del cliente OAuth:**
    1. *Modo Personal/Desarrollo (inmediato):* el usuario importa su archivo `client_secret.json` descargado desde su propio proyecto de Google Cloud Console como configuración pública del cliente; los tokens obtenidos tras autorizar se guardan exclusivamente en `keyring`.
    2. *Modo Distribuido (futuro):* preparado para usar la configuración pública del Desktop Client ID de NEXORA tras verificación de Google.
  - **Scope mínimo necesario:** `https://www.googleapis.com/auth/calendar` (o combinación `calendar.events` + `calendar.calendarlist.readonly` si se usa un calendario dedicado «NEXORA» creado por la app).
  - **Desconexión limpia:** Revoca el token en el endpoint de revocación de Google, elimina los tokens de `keyring` y ofrece conservar o eliminar los eventos gestionados por NEXORA.
- **Estrategia de sincronización progresiva:**
  - **Fase 6 (v1.2):** **Sincronización unidireccional de escritura** (NEXORA → Google Calendar) para clases, sesiones de trabajo y entregas administradas por NEXORA (preferiblemente en un calendario secundario dedicado «NEXORA» o el calendario elegido por el usuario) **+ lectura de calendarios externos** (Google Calendar → NEXORA como bloques ocupados de solo lectura para alimentar el `AvailabilityEngine` y detectar cruces).
  - **Evolución v2.0:** Sincronización bidireccional completa usando `syncToken` incremental de Google Calendar API v3.
- **Idempotencia reforzada y mitigación de duplicados (multi-calendario + `event.id` determinista):**
  - **Identidad local inequívoca:** Cada registro en `EventoExterno` impone unicidad compuesta por **`(conexion_id, external_calendar_id, external_event_id)`** (permitiendo administrar múltiples calendarios en una misma cuenta sin colisiones), junto a `nexora_uid` (`<entidad_tipo>:<entidad_id>`), `etag`, `payload_hash` y `sync_status`.
  - **Generación determinista de `event.id` (RFC 2938 `base32hex`):** Al crear un evento nuevo administrado por NEXORA, se genera un identificador determinista que cumple las reglas oficiales de Google Calendar API (solo minúsculas `a-v` y dígitos `0-9`, longitud 5–1024 caracteres, sin guiones):
    - `deterministic_id = "ne0" + sha256(f"{conexion_id}:{external_calendar_id}:{nexora_uid}").hexdigest()[:32]` (35 caracteres estrictamente en `[a-v0-9]`, pues `'n'`, `'e'`, `'0'` y hex `[0-9a-f]` pertenecen íntegramente a `[a-v0-9]`, garantizando unicidad por calendario y colisión criptográficamente despreciable).
  - **Protocolo de creación idempotente y recuperación ante red ambigua:**
    1. Antes de enviar la petición HTTP, se persiste localmente `EventoExterno(external_event_id=deterministic_id, sync_status="in_flight_create")` en SQLite.
    2. Se invoca `events.insert` enviando `id = deterministic_id` y `extendedProperties.private = {"nexora_uid": nexora_uid, "nexora_managed": "true"}`.
    3. **Si la red falla o expira el timeout tras el envío (resultado ambiguo):** se marca `sync_status = "uncertain_network"` y se registra el incidente en `RegistroSincronizacion` (sin asumir que el evento no se creó).
    4. **Reconciliación en el siguiente intento o ante HTTP `409 Conflict` (`duplicate`):** NEXORA ejecuta `events.get(calendarId=external_calendar_id, eventId=deterministic_id)`:
       - Si el evento existe activo (`status != "cancelled"`): recupera su `etag`, evita crear un duplicado y solo envía `events.patch` si `payload_hash` difiere del contenido remoto.
       - Si el evento remoto existe en estado `cancelled` (Google Calendar reserva IDs eliminados): verifica por `privateExtendedProperty=nexora_uid=...` dentro de `external_calendar_id`; si confirma borrado remoto, marca conflicto `deleted_remotely` o —tras aprobación de recreación— genera un nuevo sufijo determinista incremental (`generation_seq`) registrado localmente.
    5. En actualizaciones ordinarias, `payload_hash` omite escrituras sin cambios y `etag` detecta modificaciones externas concurrentes antes de sobrescribir.
  - Esta estrategia de defensa en profundidad (`event.id` determinista + `extendedProperties.private.nexora_uid` + `etag` + `payload_hash` + registro de operaciones ambiguas) minimiza el riesgo de duplicados ante reintentos y caídas de red, manteniendo manejo explícito cuando la API externa se comporte de manera imprevista.
- **Notificaciones y recordatorios:**
  - Anticipación predeterminada: **5 minutos** (`reminders.overrides = [{"method": "popup", "minutes": 5}]` en Google Calendar), permitiendo notificaciones inmediatas en el teléfono móvil del estudiante vía la app de Google Calendar.
  - Configurables de forma global (`nexora_config.json`) e individual por sesión/entrega (`ConfiguracionNotificacion`), complementadas por avisos de escritorio cuando NEXORA está abierta.

#### Registro oficial verificado de endpoints de Sync (Fase 6 — sin IA)

| Servicio | Operación | Método y Endpoint Oficial | Autenticación / Notas Técnicas |
|---|---|---|---|
| **Google OAuth 2.0 (RFC 8252)** | Autorización PKCE en navegador | `GET https://accounts.google.com/o/oauth2/v2/auth` | Parámetros `code_challenge`, `code_challenge_method=S256`, `state`, `redirect_uri=http://127.0.0.1:<puerto>`, `access_type=offline`, `prompt=consent`. |
| **Google OAuth 2.0** | Intercambio y refresco de tokens | `POST https://oauth2.googleapis.com/token` | Envía `code_verifier` (PKCE); tokens guardados exclusivamente en `keyring` DPAPI. |
| **Google OAuth 2.0** | Revocación al desconectar | `POST https://oauth2.googleapis.com/revoke` | `Content-Type: application/x-www-form-urlencoded`, cuerpo `token=<access_or_refresh_token>`. |
| **Google Calendar API v3** | Listar calendarios del usuario | `GET https://www.googleapis.com/calendar/v3/users/me/calendarList` | `Authorization: Bearer <ACCESS_TOKEN>`. Soporta `pageToken`, `maxResults`. |
| **Google Calendar API v3** | Crear calendario secundario «NEXORA» | `POST https://www.googleapis.com/calendar/v3/calendars` | Cuerpo JSON `{summary, description, timeZone}`. |
| **Google Calendar API v3** | Leer / sincronizar eventos | `GET https://www.googleapis.com/calendar/v3/calendars/{calendarId}/events` | Soporta `timeMin`/`timeMax`, `privateExtendedProperty=nexora_uid=...` y `syncToken` incremental (manejo de `410 Gone` con resincronización completa). |
| **Google Calendar API v3** | Reconciliar evento puntual (`409`/timeout) | `GET https://www.googleapis.com/calendar/v3/calendars/{calendarId}/events/{eventId}` | Recupera `etag` y `status` para evitar duplicados ante red ambigua. |
| **Google Calendar API v3** | Crear evento idempotente | `POST https://www.googleapis.com/calendar/v3/calendars/{calendarId}/events` | Envía `id` determinista `base32hex`, `extendedProperties.private` y `reminders.overrides` (5 min). |
| **Google Calendar API v3** | Actualizar evento parcial | `PATCH https://www.googleapis.com/calendar/v3/calendars/{calendarId}/events/{eventId}` | Semántica `PATCH` (no sobrescribe campos ajenos) + verificación de `etag`. |
| **Google Calendar API v3** | Eliminar evento | `DELETE https://www.googleapis.com/calendar/v3/calendars/{calendarId}/events/{eventId}` | Limpieza al borrar/reorganizar sesiones administradas por NEXORA. |

### 4.11.3. Manejo de conflictos, errores, reintentos y soporte ICS

| Escenario de conflicto / fallo | Detección | Estrategia de resolución |
|---|---|---|
| **Evento modificado externamente** | `etag` remoto difiere del último `etag` guardado | Se registra en la pestaña **Conflictos** mostrando diff local vs. remoto; política configurable (`ask_user` por defecto, `nexora_wins`, `keep_external_snapshot`). |
| **Evento eliminado externamente** | API devuelve `404` / `410` o `status="cancelled"` | Marca conflicto `deleted_remotely` con opciones: *Recrear en Google* (incrementando `generation_seq`) o *Desvincular de Sync* (nunca borra la sesión local sin permiso). |
| **Conflicto de creación / HTTP `409` o respuesta ambigua de red** | `HTTP 409 duplicate` en `events.insert` o `sync_status = uncertain_network` tras timeout | Consulta `events.get(calendarId, deterministic_id)` (y respaldo por `privateExtendedProperty=nexora_uid`) para recuperar el evento ya creado en Google, reconciliar `etag`/`payload_hash` y evitar duplicados. |
| **Fallo de red / timeout / HTTP 429–5xx** | Excepción HTTP/socket | Reintentos automáticos con *exponential backoff* + *jitter* (hasta 3 intentos); registra resultado ambiguo si ocurrió durante creación y conserva cola `pending_push`/`uncertain_network` sin perder cambios. |
| **Token expirado / revocado (`401`/`invalid_grant`)** | Error OAuth | Intenta refresh silencioso; si falla, cambia estado de conexión a `reauth_required`, pausa sincronización y muestra banner de reconexión en 1 clic. |
| **Actualización parcial de lote** | Registro por ítem en `RegistroSincronizacion` | Cada evento confirma su estado independientemente para reanudar solo los pendientes en el siguiente ciclo. |

- **Secciones UI del módulo:** *Conexiones*, *Sincronización* (manual + automática configurable), *Conflictos* e *Historial*.
- **Soporte ICS (`icalendar==7.3.2`):** La exportación/importación manual de archivos `.ics` estándar RFC 5545 (con `VTIMEZONE` / `America/Bogota`, excepciones `EXDATE` y `VALARM` de 5 min) se implementa como capacidad local offline reutilizable (disponible desde Fase 3 para cargar compromisos externos manuales sin conexión y ampliada/centralizada en Sync en Fase 6).

---

## 4.12. Plan de implementación de Intelligence y Control de Carga Diaria

### 4.12.1. Separación arquitectónica: Determinista vs. Inteligencia Artificial

| Responsabilidad | Motor Determinista (100% offline, siempre activo) | Motor IA opcional (`AIProviderPort`: OpenAI-compatible / Gemini) |
|---|---|---|
| Disponibilidad y cruces horarios | `AvailabilityEngine` + `OverlapRules` | **Nunca** (prohibido) |
| Optimización de horarios universitarios | `HiGHSScheduleSolver` (`highspy` MILP) | **Nunca** (solo puede explicar resultados ya calculados) |
| Fechas, márgenes y control de carga diaria | `MarginCalculator` + `LoadBalancer` | **Nunca** (prohibido) |
| Descomposición de actividades, carga académica e instrucciones | Plantillas estructuradas SIGA por categoría + compactación automática al número real de bloques agendados | **Sí (opcional / opt-in):** analiza el peso académico real de los objetivos (cantidad de ejercicios, temas, entregables) para **estimar la duración realista en minutos**, estimar complejidad y redactar etapas, instrucciones concretas y resultados esperados en JSON estructurado (validado con Pydantic) |
| Distribución de jornadas en el calendario | `DeterministicPlannerService` sobre huecos reales | **Nunca** asigna horas reales directamente; solo sugiere orden/duración que valida el motor determinista |
| Replanificación | Reorganización completa de fechas/jornadas sin IA | **Sí (opcional):** analiza bloqueos reportados y sugiere dividir o reformular pasos pendientes |
| Recomendaciones y explicaciones | 8 reglas heurísticas deterministas sobre BD | **Sí (opcional):** redacta explicaciones más claras y priorización contextual |

### 4.12.2. Control transversal de Carga Diaria y Jerarquía de Disponibilidad

Implementado en `domain/services/availability_engine.py` y `load_balancer.py` (usado por Planner, Tasks, Intelligence y AssisGo):

1. **Jerarquía estricta de disponibilidad (6 niveles de prioridad descendente):**
   - **Nivel 1:** Clases del horario activo y compromisos académicos fijos.
   - **Nivel 2:** Eventos personales y bloqueos locales marcados como *no disponibles* (incluyendo compromisos importados manualmente por `.ics` en el MVP, y añadiendo eventos leídos de Google Calendar marcados como *ocupado* únicamente cuando Sync esté habilitado a partir de Fase 6).
   - **Nivel 3:** Descansos obligatorios (`break_between_sessions_minutes`), días de descanso (`rest_days`), reserva mínima de tiempo libre (`reserved_free_buffer_minutes`) y límites de carga diaria (`max_daily_work_hours`, `max_daily_sessions`, `max_consecutive_sessions`, `min_session_minutes`, `max_session_minutes`).
   - **Nivel 4:** Sesiones de trabajo ya confirmadas de otras actividades.
   - **Nivel 5:** Nuevas sesiones propuestas por planificación o replanificación.
   - **Nivel 6:** Espacios libres restantes (nunca se consumen al 100%).
2. **Comportamiento ante falta de disponibilidad:** Emite un `DailyLoadWarning` estructurado explicando qué límite se alcanzó y propone alternativas explícitas al usuario: (a) extender fecha objetivo reduciendo el margen de seguridad, (b) habilitar temporalmente un día de descanso o ventana fuera de horario preferido, (c) dividir la jornada o aumentar puntualmente el tope diario para un día específico.

### 4.12.3. Recomendaciones proactivas, Productividad y Simulador *What-If*

- **Motor de recomendaciones (`RecommendationEngine`):** Evalúa periódicamente (al abrir la app y tras eventos de dominio) 8 detectores deterministas: (1) entregas próximas sin progreso, (2) acumulación crítica en 48–72 h, (3) jornadas atrasadas sin completar, (4) sobrecarga diaria detectada, (5) bloques libres de alta calidad aprovechables, (6) actividades registradas sin plan de desarrollo, (7) conflictos horarios o de Sync, (8) necesidad de reorganizar plan. Cada `Recomendacion` persiste título, explicación, motivo estructurado, acción ejecutable sugerida, prioridad, fecha y estado (`activa`, `aplicada`, `descartada`, `expirada`).
- **Analítica de productividad:** Calcula desde SQLite horas de clase, horas de estudio/trabajo planificadas vs. reales, tasa de cumplimiento de sesiones, actividades pendientes/vencidas/completadas y distribución por día y por asignatura (visualizadas con gráficos limpios en Qt Quick sin sobrecarga).
- **Simulador de escenarios (*What-If*):** Clona en memoria un `PlanningSnapshot` del horario y sesiones actuales; permite probar cambios de grupo, mover entregas o insertar actividades hipotéticas mostrando el impacto exacto en huecos, carga diaria y conflictos. **Cero mutación en la base de datos** hasta que el usuario pulse *Aprobar y aplicar escenario* (generando nuevas versiones trazables).

### 4.12.4. Arquitectura Consolidada de IA (3 Modos Mutuamente Excluyentes), Registro de Endpoints y Seguridad en Modos Efímeros

Para eliminar la barrera técnica de configuración y controlar estrictamente el consumo de RAM y tokens, la capa de IA de NEXORA (compartida entre **Fase 5 — Intelligence/Tasks** y **Fase 7 — AssisGo**) se rige por las siguientes reglas verificadas:

#### 1. Selector único mutuamente excluyente (`intelligence.mode`)
En **Configuración → Inteligencia Artificial**, el usuario elige **una sola opción activa a la vez**:
1. **`disabled` — Desactivada (Modo Determinista Offline, predeterminado):** 0 MB adicionales en disco, 0 MB RAM extra, 0 red. Plantillas SIGA y extractor offline de documentos.
2. **`local_sidecar` — IA Integrada Local 1-Clic (Sidecar `llama-server.exe`):**
   - Binario oficial precompilado [`ggml-org/llama.cpp`](https://github.com/ggml-org/llama.cpp/releases) para Windows CPU x64 (`llama-<build>-bin-win-cpu-x64.zip` → `llama-server.exe`, ~25 MB, licencia **MIT**), totalmente independiente de Python 3.15.2.
   - Ejecutado como subproceso aislado en `http://127.0.0.1:<puerto_efímero>` con `--ctx-size 2048 --mmap --jinja --threads <max(2, cpu//2)>`.
   - **Auto-apagado por inactividad:** cierra el proceso tras `local_idle_shutdown_seconds` (180 s por defecto) y siempre al cambiar de modo o cerrar NEXORA, devolviendo **100 % de la RAM a Windows (0 MB en reposo)**.
   - **Perfil de RAM seleccionable (`local_ram_profile`):**
     - `auto` *(Recomendado por NEXORA)*: detecta RAM física del equipo vía `GlobalMemoryStatusEx` (`< 8 GB` → **Eco**, `>= 8 GB` → **Estándar**).
     - `eco`: `Qwen/Qwen2.5-0.5B-Instruct-GGUF` (`qwen2.5-0.5b-instruct-q4_k_m.gguf`, Apache-2.0, ~420 MB disco, **~0.55–0.70 GB RAM pico**).
     - `standard`: `Qwen/Qwen2.5-1.5B-Instruct-GGUF` (`qwen2.5-1.5b-instruct-q4_k_m.gguf`, Apache-2.0, ~990 MB disco, **~1.15–1.35 GB RAM pico**).
   - Descarga resumible en 1 clic con barra de progreso, validación **SHA-256** y botón para eliminar el modelo local.
3. **`cloud` — IA en la Nube (UX breve estilo Make.com):**
   - Pide únicamente: **Proveedor** (preset desplegable), **Nombre de conexión** (etiqueta libre del usuario), **API Key** (campo enmascarado `Password`) y botón **Guardar y probar conexión**.
   - Al guardar/probar, ejecuta primero una verificación **`GET` de solo lectura (0 tokens consumidos)**; si responde `401`/`403`, impide activar la conexión rota.
   - Al cambiar entre `local_sidecar` y `cloud`, el sidecar local se detiene inmediatamente.

#### 2. Registro oficial verificado de endpoints y servicios de IA por proveedor (Fases 5 y 7)

Todos los proveedores (incluyendo el sidecar local y Google Gemini) operan sobre un **único adaptador HTTP (`OpenAICompatibleAIProvider` sobre `httpx`)** sin claves en URLs (`?key=` prohibido):

| Proveedor / Motor | Fase(s) | Base URL Oficial | Header de Autenticación | Verificación sin tokens (Make.com pattern) | Endpoint de Inferencia y Capacidades Verificadas | Modelo Preset |
|---|---|---|---|---|---|---|
| **Sidecar Local (`llama-server.exe`)** | F5, F7 | `http://127.0.0.1:<puerto>/v1` | Ninguno (solo loopback local) | `GET http://127.0.0.1:<puerto>/health` | `POST /chat/completions` · JSON (`response_format`), SSE `stream: true`, Tool Calling OpenAI-compatible (requiere flag **`--jinja`**). | `Qwen2.5-0.5B` (Eco) / `Qwen2.5-1.5B` (Estándar) |
| **Google Gemini (AI Studio)** | F5, F7 | `https://generativelanguage.googleapis.com/v1beta/openai` | `Authorization: Bearer <API_KEY>` | `GET /models` *(con Bearer; jamás `?key=` en URL)* | `POST /chat/completions` · JSON estructurado, SSE `stream: true`, `tools` / `tool_choice: "auto"` (capa oficial OpenAI-compatible). | `gemini-2.5-flash` |
| **OpenAI** | F5, F7 | `https://api.openai.com/v1` | `Authorization: Bearer <API_KEY>` | `GET /models` | `POST /chat/completions` · `json_schema` (`strict: true`), SSE `stream: true`, `tools` / `tool_calls`. | `gpt-4o-mini` |
| **Groq** | F5, F7 | `https://api.groq.com/openai/v1` | `Authorization: Bearer <API_KEY>` | `GET /models` | `POST /chat/completions` · `json_schema` / `json_object`, SSE `stream: true`, `tools` / `tool_calls`. | `llama-3.3-70b-versatile` |
| **OpenRouter** | F5, F7 | `https://openrouter.ai/api/v1` | `Authorization: Bearer <API_KEY>` + `X-OpenRouter-Title: NEXORA` | **`GET /key`** *(crítico: `/models` es público y no valida la clave; `/key` valida clave y cuota/saldo)* | `POST /chat/completions` · `json_schema` / `json_object`, SSE `stream: true`, `tools` / `tool_calls`. | `openai/gpt-4o-mini` |
| **Personalizado (OpenAI-compatible)** | F5, F7 | URL del usuario (`https://` obligatorio remoto; `http://` solo `127.0.0.1`/`localhost`) | `Authorization: Bearer <API_KEY>` | `GET /models` | `POST /chat/completions` · JSON estructurado, streaming y `tools` según servidor destino. | Definido por el usuario |

#### 3. Opt-in en Tasks, Obligatoriedad en AssisGo y Aviso de Consumo Único
- **Tasks (Importar / Registrar / Reorganizar):** cuando la IA está activa (`local_sidecar` o `cloud`), el usuario decide mediante una casilla explícita (**"Procesar / generar plan con IA"**) —y un botón opcional **"Estimar duración con IA"** junto al campo de minutos— si desea que la IA analice la **carga académica real** de los objetivos (ej. cantidad de ejercicios, complejidad temática y entregables) para sugerir el esfuerzo estimado en minutos y redactar etapas/ítems personalizados, o quedarse en el modo determinista sin consumir recursos/tokens. En ambos modos, la distribución final compacta las jornadas al número real de bloques agendables para evitar jornadas sin horario asignado.
- **NEXORA AssisGo:** requiere **obligatoriamente** tener IA activa (`local_sidecar` o `cloud`). Si `mode == "disabled"`, muestra estado informativo con botón directo a *Configuración → Inteligencia Artificial*.
- **Aviso previo de aparición única (`usage_notice_acknowledged`):** antes de ejecutar la primera operación con IA (Tasks o AssisGo), si `intelligence.usage_notice_acknowledged == false`, se muestra un diálogo claro:
  - En `local_sidecar`: advierte sobre el consumo temporal de RAM/CPU del equipo (liberado automáticamente tras inactividad).
  - En `cloud`: advierte sobre el consumo de saldo/cuota/tokens en la plataforma externa configurada.
  - Al aceptar, se persiste `usage_notice_acknowledged = true` en `nexora_config.json`. **Al cambiar `mode` (Local ↔ Nube) o `cloud_provider`, se restablece automáticamente a `false`** (y también permite reiniciarlo manualmente en `nexora_config.json` para pruebas).

#### 4. Compatibilidad con Modos Efímeros (`--dev-ephemeral`) y Seguridad Zero-Leak de API Keys
- **Caché de modelos compartida:** `%LOCALAPPDATA%\NEXORA\ai_models\` vive fuera del sandbox temporal, evitando re-descargar `llama-server.exe` o modelos `.gguf` al probar en modo efímero.
- **Herencia y sincronización selectiva de `intelligence`:** al iniciar `--dev-ephemeral`, `bootstrap.py` hereda el bloque `intelligence` del `nexora_config.json` real (si existe) para arrancar con la IA actualmente configurada; cualquier cambio en el bloque `intelligence` durante el modo efímero (incluyendo alternar Local ↔ Nube) se sincroniza solo en ese bloque, manteniendo 100 % efímeros la BD SQLite, horarios y tareas.
- **Credenciales segmentadas (`HybridEphemeralCredentialStore`) y Zero-Leak:**
  - Las API Keys (`ai.cloud.<provider>.api_key`) se almacenan exclusivamente en **Windows Credential Manager (`keyring` DPAPI)** tanto en modo normal como en modo efímero (mientras credenciales de prueba de Sync siguen en memoria efímera).
  - La API Key **nunca** se escribe en `nexora_config.json`, SQLite, archivos temporales ni URLs; la UI QML es estrictamente **write-only** (solo muestra estado `"Configurada (••••1234)"`); y `redact_secrets()` en `logger_config.py` redacta explícitamente `sk-`, `sk-proj-`, `sk-or-v1-`, `gsk_`, `AIza` y `Bearer ...` en todos los logs y errores HTTP.

#### 5. Mapa Maestro de Uso de IA y Servicios Externos en Fases Pendientes (Fases 5 a 8)

| Fase | Módulo | ¿Usa IA? | Servicio / Proveedor Externo |
|---|---|---|---|
| **Fase 5 (v1.1)** | Intelligence + Mejora opt-in en Tasks | **Sí (opcional / opt-in en Tasks)** | Sidecar `llama-server.exe` (`127.0.0.1`) o Nube OpenAI-compatible (Gemini, OpenAI, Groq, OpenRouter, Personalizado) + descarga oficial GitHub Releases (`llama.cpp`) / Hugging Face (`Qwen2.5 GGUF`). |
| **Fase 6 (v1.2)** | Sync (Google Calendar + ICS) | **No** | Google OAuth 2.0 Desktop PKCE (`accounts.google.com`, `oauth2.googleapis.com`) + Google Calendar API v3 (`www.googleapis.com/calendar/v3`). |
| **Fase 7 (v1.3)** | NEXORA AssisGo | **Sí (obligatoria)** | Reutiliza el mismo `AIProviderPort` activo de Fase 5 (`POST /chat/completions` con `tools`/`tool_choice: "auto"` + `stream: true`; `--jinja` en sidecar local + respaldo JSON-estructurado para perfil Eco 0.5B). |
| **Fase 8 (v1.4)** | Consolidación, QA e Instalador | **No** | Cero endpoints en runtime. Instalador `PyInstaller onedir` + `Inno Setup` no embebe GGUF y preserva `%LOCALAPPDATA%\NEXORA\ai_models\`, `nexora_config.json`, `nexora.db` y `keyring` en actualizaciones. |

---

## 4.13. Plan de implementación de NEXORA AssisGo

**NEXORA AssisGo** es el asistente conversacional **transversal** integrado principalmente con **Intelligence** (accesible desde cualquier pantalla mediante el drawer deslizable derecho y desde una vista completa dentro de Intelligence). **No es un quinto módulo independiente.**

### 4.13.1. Arquitectura conversacional y registro de herramientas

```mermaid
flowchart LR
    UI["AssisGoDrawer.qml"] <--> VM["AssisGoViewModel"]
    VM --> UC["ExecuteAssisGoTurnUseCase"]
    UC --> CTX["ContextBuilder: Perfil, Resumen Acotado e Historial Reciente"]
    UC --> GUARD["TokenBudgetGuard: Límite mensual, caché y saneamiento PII"]
    UC --> AI["AIProviderPort: Sidecar Local (--jinja) o Nube OpenAI-Compatible"]
    AI -->|"Tool Calls JSON"| REG["AssisGoToolRegistry"]
    REG -->|"Lectura libre"| READ["Query UseCases: Horarios, Tareas, Huecos, Sync"]
    REG -->|"Escritura / Mutación"| PEND["OperacionAsistente: estado PENDING_CONFIRMATION"]
    PEND -->|"Tarjeta Preview Antes/Después"| UI
    UI -->|"Usuario pulsa Confirmar"| EXEC["ConfirmAssistantOpUseCase"]
    EXEC --> WRITE["Command UseCases: Tasks, Planner, Sync"]
```

### 4.13.2. Catálogo de herramientas, permisos, comportamiento y control de costos

| Categoría | Herramientas registradas (`AssisGoToolRegistry`) | Permiso / Confirmación | Caso de uso subyacente |
|---|---|---|---|
| **Lectura (inmediata)** | `get_current_datetime` *(obligatoria antes de resolver fechas relativas)*, `search_calendar_events` *(consolida eventos con el mismo título usando rango inicio–fin)*, `list_activities`, `get_activity_details`, `get_development_plan`, `get_pending_activities`, `get_upcoming_deadlines`, `get_schedule_summary`, `get_free_slots`, `get_daily_load_status`, `get_sync_status`, `explain_recommendation` | **Ejecución libre inmediata** (solo lectura; cero mutaciones; nunca asume campos vacíos como datos confirmados) | Queries de `Planner`, `Tasks`, `Sync`, `Intelligence` y reloj local IANA |
| **Escritura / Mutación (confirmada)** | `prepare_create_activity` *(registrar nueva actividad)*, `prepare_edit_activity` *(previa búsqueda exacta de la actividad)*, `prepare_complete_activity` *(finalizar actividad respetando cierre confirmado RF-14)*, `prepare_create_reminder_event`, `prepare_edit_event` *(confirmando fechas no modificadas)*, `prepare_delete_event`, `prepare_development_plan`, `prepare_plan_reorganization`, `prepare_schedule_simulation`, `prepare_calendar_sync`, `prepare_session_reschedule` | **Confirmación explícita obligatoria en tarjeta interactiva con protección *anti-stale*** (guarda `state_fingerprint` de los datos usados al generar el preview + `expires_at`; si los datos cambian antes de confirmar o vence el TTL, se rechaza y solicita regenerar preview) | Commands de `Tasks`, `Planner`, `Calendar`, `Sync` |

- **Reglas operativas y de comportamiento conversacional (inspiradas en SIGA y adaptadas a NEXORA):**
  - **System Prompt personalizable (límite 4,000 caracteres):** Hereda automáticamente `intelligence.custom_system_prompt` (enviado en `messages[0]` con `role: "system"`). Si el usuario lo deja vacío, aplica `DEFAULT_NEXORA_SYSTEM_PROMPT` (tono amable, cercano, breve y natural; sin tecnicismos innecesarios; cierre directo al concluir la acción sin preguntas de relleno; prohibición estricta de inventar datos o asumir valores en campos vacíos).
  - **Resolución temporal determinista:** Antes de responder consultas o crear/editar eventos o actividades con fechas relativas (*«el jueves»*, *«la otra semana»*), AssisGo invoca obligatoriamente `get_current_datetime` y normaliza los formatos internamente (`YYYY-MM-DD HH:mm` para calendario/recordatorios y `YYYY-MM-DD` / `DD/MM/YYYY` validado para actividades) antes de invocar cualquier herramienta.
  - **Contexto implícito desde notificaciones y recordatorios (`context_ref`):** En lugar de inyectar mensajes artificiales en el historial visible del chat, cuando el usuario responde o abre AssisGo desde un recordatorio/notificación (de clase, sesión de trabajo o entrega), la UI muestra únicamente el mensaje limpio del usuario mientras pasa internamente un objeto `context_ref` (`entidad_tipo`, `entidad_id`, `titulo`, `horario/entrega`) a `ContextBuilder`, que inyecta los datos reales de esa entidad en el contexto del turno para que AssisGo responda con precisión sin que el usuario tenga que repetir de qué actividad habla.
  - **Ejecución en segundo plano y recordatorios locales (base compartida desde v1.1 / Fase 5):** NEXORA soporta minimización a la bandeja del sistema (`QSystemTrayIcon` con menú Abrir / Pausar notificaciones / Salir) y un motor ligero `LocalReminderScheduler` (100% offline) que monitorea clases, sesiones de trabajo y entregas próximas según la anticipación configurada, exponiendo el gancho `context_ref` para consultas rápidas a AssisGo en Fase 7.
  - **Acceso rápido transversal:** El panel deslizable derecho de AssisGo se abre y cierra en cualquier módulo mediante el atajo `Tab` (cuando el foco no esté editando texto) o `Ctrl+J`.
  - **Interpretación de adjuntos multimedia:** Cuando el usuario adjunte documentos, imágenes (OCR/extracción) o transcripciones de audio, AssisGo responde incorporando esa información de forma natural; la interpretación de video queda explícitamente fuera del alcance de v1.3.
- **Regla de aislamiento:** AssisGo **nunca** recibe una conexión SQL ni acceso directo a repositorios; exclusivamente invoca casos de uso validados de `Application`.
- **Gestión de contexto y control de costos (`TokenBudgetGuard`):**
  - Nunca envía la base de datos entera al LLM: inyecta solo un resumen compacto (fecha/hora local, periodo activo, preferencias de carga, conteos) y deja que el modelo invoque las herramientas de lectura puntuales que necesite.
  - Ventana deslizante de conversación (últimos $N$ turnos + resumen comprimido de turnos antiguos) persistida en `Conversacion` y `MensajeConversacion`.
  - Contabilidad de tokens de entrada/salida y costo estimado por proveedor, alerta al alcanzar el 80% de `intelligence.monthly_token_limit` y bloqueo suave al 100% (siempre manteniendo las consultas deterministas locales).
  - **Requisito obligatorio de IA y degradación guiada:** AssisGo requiere tener activa una opción de IA (`intelligence.mode` en `local_sidecar` o `cloud`). Si `mode == "disabled"`, muestra un estado guiado claro explicando que AssisGo necesita IA para operar y ofrece un botón directo a *Configuración → Inteligencia Artificial* (sin intentar llamadas ni fallar).
  - **Soporte verificado de Tool Calling y Streaming:** Invoca `POST /chat/completions` con `tools`, `tool_choice: "auto"` y `stream: true` (SSE en hilo secundario), soportado nativamente en Gemini `/v1beta/openai`, OpenAI, Groq, OpenRouter y en el sidecar local `llama-server.exe` gracias a la bandera **`--jinja`**. Para el perfil local `Eco (0.5B)`, si una respuesta no emite `tool_calls` nativos válidos, aplica un modo guiado JSON-estructurado validado con Pydantic antes de despachar `AssisGoToolRegistry`.
  - **Aviso de consumo único:** Antes de ejecutar el primer turno conversacional, valida `intelligence.usage_notice_acknowledged` y solicita aceptación única del aviso correspondiente (consumo local RAM/CPU vs. saldo en la nube).

---

## 4.14. Modelo de datos

NEXORA utiliza **SQLite 3** en modo **WAL (`journal_mode=WAL`)** con `PRAGMA foreign_keys = ON`, `PRAGMA synchronous = NORMAL` y acceso encapsulado mediante **SQLAlchemy 2.1.10** + migraciones **Alembic 1.20.1** bajo el patrón **Repository + Unit of Work**.

### 4.14.1. Principios de modelado

1. **Separación estricta de conceptos clave:** `Actividad` ≠ `PlanDesarrollo` ≠ `VersionPlan` ≠ `EtapaPlan` ≠ `JornadaPlan` ≠ `SesionTrabajo` ≠ `EventoCalendario` ≠ `EventoExterno`. Modificar una fecha en el calendario actualiza `SesionTrabajo`/`EventoCalendario` sin destruir la `Actividad` ni las jornadas completadas.
2. **Inmutabilidad histórica y versionado:** Tanto `Horario` (`VersionHorario`) como `PlanDesarrollo` (`VersionPlan`) conservan versiones históricas enlazadas; `HistorialEstado` audita cada transición.
3. **Ajustes derivados de los PDF reales de Academusoft:**
   - Se incorpora la tabla puente **`SesionClaseDocente`** (N:M) porque `2026-2` demostró que una sesión puede tener 0 (`NDOC`), 1 o múltiples docentes (`SS105 G02`, `SS303 G04`).
   - `Grupo` incluye clave natural compuesta `(periodo_id, asignatura_id, codigo_grupo_canonico)` para distinguir `11-BANCO ING SISTEMAS` de `11-PLATO ING SISTEMAS`, más columna `categoria_grupo` (`CAMPUS`, `REGIONAL`, `ADMINISTRATIVO`, etc.) y `origen_vigencia`.
   - `CoincidenciaHistorica` permite inferir no solo docente, sino también **disciplina/etiqueta** (`UPC08`) y **ubicación/zona** (`UPC09` Bellas Artes) con trazabilidad exacta al periodo fuente.

### 4.14.2. Catálogo estructurado de entidades (31 obligatorias + tablas puente/soporte)

| # | Entidad | PK / Claves Únicas | Atributos principales | Relaciones y restricciones críticas |
|---|---|---|---|---|
| 1 | `Usuario` | `id (UUID)` | `nombre`, `correo`, `universidad`, `programa`, `pensum`, `created_at` | `1:1` ConfiguracionUsuario; `1:N` PeriodoAcademico, Horario, Actividad, Conversacion. |
| 2 | `ConfiguracionUsuario` | `id`, `usuario_id (UQ)` | `periodo_activo_id`, `horario_activo_id`, `perfil_json_meta`, `updated_at` | Enlace relacional con preferencias operativas activas (las preferencias UI/app viven en `nexora_config.json`). |
| 3 | `PeriodoAcademico` | `id`, UQ `(codigo, programa, pensum)` | `codigo` (`1-2027`), `anio`, `semestre`, `programa`, `pensum`, `es_objetivo`, `es_historico`, `fecha_inicio`, `fecha_fin` | `1:N` Grupo, Horario, RegistroImportacion. |
| 4 | `Asignatura` | `id`, UQ `(codigo)` | `codigo` (`SS463`, `UPC08`), `nombre`, `estado`, `es_especial_upc` | `1:N` Grupo, Actividad. |
| 5 | `Docente` | `id`, UQ `(identificacion)` | `identificacion` (cédula), `nombre_completo` (nullable si faltó en listado), `origen_registro` | `N:M` con `SesionClase` vía `SesionClaseDocente`. |
| 6 | `Ubicacion` | `id`, UQ `(nombre_canonico)` | `nombre_original`, `nombre_canonico`, `zona_sede` (`CAMPUS_PRINCIPAL`, `BELLAS_ARTES`, `PARQUE_LA_VALLENATA`, `DEPORTIVO_INTERNO`, `VIRTUAL`, `SIN_RECURSO`), `es_nref` | `1:N` SesionClase. |
| 7 | `Grupo` | `id`, UQ `(periodo_id, asignatura_id, codigo_canonico)` | `numero_grupo`, `etiqueta_sede`, `codigo_canonico`, `categoria_grupo`, `disciplina_detectada`, `activo_en_ultima_oferta` | `N:1` PeriodoAcademico, Asignatura; `1:N` SesionClase, CoincidenciaHistorica. |
| 8 | `SesionClase` | `id` | `grupo_id`, `ubicacion_id`, `dia_semana (1..7)`, `hora_inicio_min`, `hora_fin_min`, `hora_texto_raw`, `fecha_inicio`, `fecha_fin`, `tiene_ndoc`, `session_fingerprint`, `activa_en_ultima_oferta`, `reconciliacion_estado`, `es_override_manual`, `fuente_pagina`, `bbox_json` | `CHECK (hora_inicio_min < hora_fin_min)`, `CHECK (fecha_inicio <= fecha_fin)`. Tabla puente **`SesionClaseDocente`** (`sesion_clase_id`, `docente_id`, `es_override_manual`). |
| 9 | `FuenteDocumento` | `id`, UQ `(sha256)` | `nombre_archivo`, `ruta_local`, `sha256`, `tipo_fuente`, `fecha_reporte_academusoft`, `total_paginas`, `metodo_extraccion` (`vectorial`/`ocr`) | `1:N` RegistroImportacion. |
| 10 | `RegistroImportacion` | `id` | `fuente_documento_id`, `periodo_id`, `estado`, `asignaturas_detectadas`, `grupos_detectados`, `sesiones_detectadas`, `advertencias_json`, `importado_at` | Trazabilidad completa y soporte de re-importación incremental. |
| 11 | `CoincidenciaHistorica` | `id` | `grupo_objetivo_id`, `grupo_historico_id`, `docente_sugerido_id`, `ubicacion_sugerida_id`, `disciplina_sugerida`, `puntaje (0..100)`, `nivel_confianza`, `evidencia_json`, `estado_validacion` (`sugerida`, `confirmada`, `rechazada`) | Nunca sobreescribe `es_confirmado_oficial`. |
| 12 | `Horario` | `id` | `usuario_id`, `periodo_id`, `nombre`, `tipo_estado` (`planificado`, `matriculado`, `archivado`), `version_activa_id` | `1:N` VersionHorario. |
| 13 | `VersionHorario` | `id`, UQ `(horario_id, numero_version)` | `horario_id`, `numero_version`, `termination_status`, `feasibility_status`, `is_proven_optimal`, `mip_relative_gap`, `puntaje_optimizacion`, `explicacion_sacrificios_json`, `preferencias_usadas_json`, `es_parcial`, `created_at` | `N:M` con `Grupo` vía **`VersionHorarioGrupo`** (`version_horario_id`, `grupo_id`, `override_json`). |
| 14 | `Actividad` | `id` | `usuario_id`, `asignatura_id (nullable)`, `nombre`, `objetivos`, `categoria`, `prioridad`, `estado` (`pendiente`, `en_desarrollo`, `finalizado`), `fecha_entrega`, `hora_entrega`, `tiempo_estimado_min`, `tiempo_registrado_min`, `confirmacion_cierre_at` | `1:1` PlanDesarrollo; `1:N` SubtareaActividad, AdjuntoActividad, HistorialEstado. |
| 15 | `PlanDesarrollo` | `id`, UQ `(actividad_id)` | `actividad_id`, `objetivo_general`, `version_vigente_id`, `origen_generacion` (`plantilla`, `manual`, `ia`) | `1:N` VersionPlan. |
| 16 | `VersionPlan` | `id`, UQ `(plan_id, numero_version)` | `plan_id`, `numero_version`, `version_origen_id`, `motivo_cambio`, `margen_aplicado_dias`, `fecha_meta_planificacion`, `created_at` | `1:N` EtapaPlan, JornadaPlan. Separa explícitamente `fecha_meta_planificacion` de `Actividad.fecha_entrega`. |
| 17 | `EtapaPlan` | `id` | `version_plan_id`, `orden`, `titulo`, `descripcion`, `resultado_esperado` | `1:N` JornadaPlan. |
| 18 | `JornadaPlan` | `id` | `version_plan_id`, `etapa_id`, `orden`, `titulo`, `fecha_sugerida`, `duracion_estimada_min`, `resultado_esperado`, `estado` (`pendiente`, `en_desarrollo`, `completada`, `reprogramada`), `notas`, `completada_at` | `1:N` InstruccionPlan, SesionTrabajo. |
| 19 | `InstruccionPlan` | `id` | `jornada_id`, `orden`, `contenido`, `completada` | Instrucciones accionables granulares por jornada. |
| 20 | `SesionTrabajo` | `id` | `jornada_id`, `evento_calendario_id`, `inicio_utc`, `fin_utc`, `duracion_min`, `estado` (`programada`, `en_curso`, `completada`, `reprogramada`, `cancelada`), `tiempo_real_min` | Vincula cada bloque ejecutable de Tasks con el calendario. |
| 21 | `EventoCalendario` | `id` | `usuario_id`, `tipo_evento` (`clase`, `sesion_trabajo`, `entrega`, `personal`, `ics_importado`, `externo_sync`), `titulo`, `descripcion`, `ubicacion_texto`, `inicio_utc`, `fin_utc`, `todo_el_dia`, `bloquea_disponibilidad`, `referencia_entidad_id`, `recurrencia_rrule`, `exdates_json`, `recurrencia_padre_id (nullable)`, `recurrence_instance_date (nullable)` | Base unificada de calendario y disponibilidad con soporte de excepciones de recurrencia (fechas canceladas e instancias reprogramadas). En MVP opera sin `externo_sync`. |
| 22 | `CapacidadDiaria` | `id` | `usuario_id`, `dia_semana (nullable)`, `fecha_especifica (nullable)`, `max_horas`, `max_sesiones`, `duracion_min_min`, `duracion_max_min`, `descanso_min`, `max_consecutivas`, `es_dia_descanso`, `reserva_libre_min` | Permite excepciones por día de semana o fecha puntual sobre los valores globales de `nexora_config.json`. |
| 23 | `ConexionExterna` | `id` | `usuario_id`, `proveedor` (`google_calendar`, `ics`), `cuenta_etiqueta`, `auth_mode`, `calendar_target_id`, `estado` (`conectada`, `reauth_required`, `desconectada`), `last_sync_at` | **Sin tokens aquí** (solo `keyring_ref_id`). |
| 24 | `EventoExterno` | `id`, UQ `(conexion_id, external_calendar_id, external_event_id)` | `conexion_id`, `evento_calendario_id`, `external_calendar_id`, `external_event_id` (determinista base32hex), `generation_seq`, `nexora_uid`, `etag`, `payload_hash`, `sync_status` (`synced`, `pending_push`, `in_flight_create`, `uncertain_network`, `conflict`, `deleted_remotely`), `last_synced_at` | Identidad inequívoca multi-calendario + `event.id` determinista para recuperación ante timeouts/HTTP 409 y mitigación de duplicados. |
| 25 | `RegistroSincronizacion` | `id` | `conexion_id`, `iniciado_at`, `finalizado_at`, `estado`, `creados`, `actualizados`, `cancelados`, `conflictos`, `detalle_errores_json` | Auditoría de ejecuciones de Sync. |
| 26 | `ConfiguracionNotificacion` | `id` | `entidad_tipo`, `entidad_id`, `habilitada`, `anticipacion_min` (default `5`), `canal` (`google_popup`, `desktop`, `ambos`) | Sobreescribe recordatorios individuales por sesión/entrega. |
| 27 | `Recomendacion` | `id` | `usuario_id`, `tipo`, `titulo`, `explicacion`, `motivo_json`, `accion_sugerida_json`, `prioridad`, `estado`, `creada_at`, `expira_at` | Persiste recomendaciones deterministas e híbridas de Intelligence. |
| 28 | `HistorialEstado` | `id` | `entidad_tipo`, `entidad_id`, `estado_anterior`, `estado_nuevo`, `origen` (`manual`, `automatico`, `replanificacion`, `assisgo`), `nota`, `registrado_at` | Trazabilidad inmutable de cambios de estado. |
| 29 | `Conversacion` | `id` | `usuario_id`, `titulo`, `contexto_modulo`, `resumen_comprimido`, `tokens_acumulados`, `created_at`, `updated_at` | Hilos de conversación de AssisGo. |
| 30 | `MensajeConversacion` | `id` | `conversacion_id`, `rol` (`user`, `assistant`, `tool`), `contenido`, `tool_calls_json`, `tokens_in`, `tokens_out`, `proveedor`, `modelo`, `created_at` | Historial auditable + métricas de consumo de tokens. |
| 31 | `OperacionAsistente` | `id` | `conversacion_id`, `mensaje_id`, `tool_name`, `tipo_permiso` (`read`, `write`), `parametros_json`, `preview_json`, `state_fingerprint`, `expires_at`, `estado` (`executed`, `pending_confirmation`, `confirmed`, `rejected`, `expired_stale`, `failed`), `resultado_json`, `confirmado_at` | Garantiza trazabilidad, confirmación explícita y bloqueo automático si los datos del preview cambiaron antes de confirmar. |
| + | `SubtareaActividad` / `AdjuntoActividad` / `SesionClaseDocente` / `VersionHorarioGrupo` | PK compuesta o UUID | Soporte normalizado: `AdjuntoActividad` (`actividad_id`, `modo_almacenamiento`, `ruta_relativa`, `nombre_original`, `tamano_bytes`, `sha256`), subtareas, co-docencia real de Academusoft y composición de versiones de horario. | Integridad referencial `ON DELETE CASCADE` donde corresponde y `RESTRICT` en históricos. |

### 4.14.3. Diagrama Entidad-Relación (Mermaid)

```mermaid
erDiagram
    USUARIO ||--|| CONFIGURACION_USUARIO : tiene
    USUARIO ||--o{ PERIODO_ACADEMICO : gestiona
    USUARIO ||--o{ HORARIO : crea
    USUARIO ||--o{ ACTIVIDAD : registra
    USUARIO ||--o{ EVENTO_CALENDARIO : posee
    USUARIO ||--o{ CAPACIDAD_DIARIA : configura
    USUARIO ||--o{ CONEXION_EXTERNA : vincula
    USUARIO ||--o{ RECOMENDACION : recibe
    USUARIO ||--o{ CONVERSACION : inicia

    FUENTE_DOCUMENTO ||--o{ REGISTRO_IMPORTACION : produce
    PERIODO_ACADEMICO ||--o{ REGISTRO_IMPORTACION : alimenta
    PERIODO_ACADEMICO ||--o{ GRUPO : oferta
    ASIGNATURA ||--o{ GRUPO : contiene
    GRUPO ||--o{ SESION_CLASE : programa
    UBICACION ||--o{ SESION_CLASE : aloja
    SESION_CLASE ||--o{ SESION_CLASE_DOCENTE : asigna
    DOCENTE ||--o{ SESION_CLASE_DOCENTE : imparte
    GRUPO ||--o{ COINCIDENCIA_HISTORICA : infiere_desde

    PERIODO_ACADEMICO ||--o{ HORARIO : enmarca
    HORARIO ||--o{ VERSION_HORARIO : versiona
    VERSION_HORARIO ||--o{ VERSION_HORARIO_GRUPO : selecciona
    GRUPO ||--o{ VERSION_HORARIO_GRUPO : integra

    ASIGNATURA ||--o{ ACTIVIDAD : agrupa
    ACTIVIDAD ||--o| PLAN_DESARROLLO : define
    PLAN_DESARROLLO ||--o{ VERSION_PLAN : versiona
    VERSION_PLAN ||--o{ ETAPA_PLAN : estructura
    VERSION_PLAN ||--o{ JORNADA_PLAN : divide
    ETAPA_PLAN ||--o{ JORNADA_PLAN : contiene
    JORNADA_PLAN ||--o{ INSTRUCCION_PLAN : detalla
    JORNADA_PLAN ||--o{ SESION_TRABAJO : agenda
    EVENTO_CALENDARIO ||--o| SESION_TRABAJO : materializa

    CONEXION_EXTERNA ||--o{ EVENTO_EXTERNO : mapea
    EVENTO_CALENDARIO ||--o{ EVENTO_EXTERNO : sincroniza
    CONEXION_EXTERNA ||--o{ REGISTRO_SINCRONIZACION : audita
    EVENTO_CALENDARIO ||--o| CONFIGURACION_NOTIFICACION : recuerda

    CONVERSACION ||--o{ MENSAJE_CONVERSACION : contiene
    CONVERSACION ||--o{ OPERACION_ASISTENTE : registra
    MENSAJE_CONVERSACION ||--o{ OPERACION_ASISTENTE : dispara
```

### 4.14.4. Estrategia de persistencia, índices, respaldo WAL consistente y migraciones

- **Índices críticos:** Índices compuestos en `SesionClase(grupo_id, dia_semana, hora_inicio_min)`, `SesionClase(grupo_id, session_fingerprint)`, `EventoCalendario(usuario_id, inicio_utc, fin_utc)`, `EventoCalendario(recurrencia_padre_id)`, `EventoExterno(conexion_id, external_calendar_id, external_event_id)` (único), `EventoExterno(conexion_id, external_calendar_id, nexora_uid)`, `Actividad(usuario_id, estado, fecha_entrega)`, `CoincidenciaHistorica(grupo_objetivo_id, puntaje DESC)`.
- **Respaldo consistente de SQLite en modo WAL (`sqlite3.Connection.backup()`):**
  - En modo WAL, una copia simple de archivos (`shutil.copy2("nexora.db", ...)`) puede capturar un estado inconsistente si hay transacciones pendientes en `-wal`/`-shm` o conexiones abiertas. Por ello, todo respaldo (previo a migraciones y respaldo manual en *Configuración → Datos*) utiliza obligatoriamente la **API nativa `src_conn.backup(dst_conn, pages=0)`** de `sqlite3` en Python, que produce una instantánea transaccionalmente consistente independientemente de los archivos `-wal`/`-shm`.
  - **Verificación obligatoria del respaldo:** Antes de iniciar cualquier migración, se abre el archivo de respaldo `backups/nexora_pre_<rev>_<timestamp>.db` en modo solo lectura y se ejecutan `PRAGMA integrity_check;` (debe devolver `"ok"`) y `PRAGMA foreign_key_check;` (0 filas). Si la verificación falla, **se aborta la migración** y no se toca la base de datos activa.
- **Migraciones Alembic con recuperación automática ante fallo:**
  - Al iniciar NEXORA, `bootstrap.py` compara `alembic_version` contra `head`. Si hay migraciones pendientes: (1) genera y verifica el respaldo vía `Connection.backup()`, (2) ejecuta `alembic upgrade head` con `transaction_per_migration = True` y `render_as_batch = True` (necesario en SQLite para `ALTER TABLE` seguro).
  - **Protocolo ante fallo de migración:** Si alguna migración lanza excepción: (a) se hace rollback de la transacción, (b) se cierran el `Engine` y todas las conexiones abiertas a `nexora.db`, (c) se restaura la base de datos desde el respaldo verificado (usando `Connection.backup()` inverso sobre la BD limpia tras descartar `-wal`/`-shm` huérfanos), (d) se valida `PRAGMA integrity_check` sobre la BD restaurada, y (e) se registra el error técnico en logs mostrando un diálogo claro de recuperación segura. La aplicación nunca continúa con un esquema parcialmente migrado.

---

## 4.15. Flujos de funcionamiento

A continuación se documentan los **13 flujos operativos obligatorios** de NEXORA mediante diagramas Mermaid.

### 1. Importación PDF (Academusoft)

```mermaid
flowchart TD
    A["Usuario selecciona PDF(s) y marca Objetivo o Histórico"] --> B["Calcular SHA-256 y verificar duplicado en FuenteDocumento"]
    B --> C{"¿Tiene capa de texto vectorial?"}
    C -->|"Sí (Academusoft nativo)"| D["pdfplumber: extraer metadatos y Listado de Docentes"]
    C -->|"No (escaneado)"| E["pypdfium2 + pytesseract opcional: palabras y bboxes"]
    D --> F["ColumnCalibrator: detectar intervalos X de Lunes..Domingo"]
    E --> F
    F --> G["Recorrer páginas: detectar bandas Asignatura y asignar spans por X"]
    G --> H["StateMachine por columna con costura cross-page y co-docencia"]
    H --> I["Normalizar horas :59, aulas/zonas y clasificar grupo (Campus/Regional/Admin)"]
    I --> J{"¿Periodo ya existe en BD?"}
    J -->|"No"| K["Persistir periodo, grupos, sesiones y trazabilidad (pagina + bbox)"]
    J -->|"Sí (Re-importación)"| L["Reconciliación 4 etapas (Grupo + session_fingerprint + estructural + ambigüedades)"]
    K --> M["Registrar RegistroImportacion y mostrar resumen con advertencias"]
    L --> M
```

### 2. Comparación histórica

```mermaid
flowchart TD
    A["Oferta objetivo con NDOC / NREF o atributos faltantes (UPC08/UPC09)"] --> B["Cargar periodos históricos seleccionados (2026-2, 2026-1, 2025-2)"]
    B --> C["Enriquecer catálogo de Docentes cruzando cédulas entre históricos"]
    C --> D["Por cada grupo objetivo: buscar candidatos por código o similitud de asignatura"]
    D --> E["Calcular score multifactorial: Horario 40% + Grupo 25% + Aula 20% + Recencia 15%"]
    E --> F{"¿Evaluación de conflictos entre docentes?"}
    F -->|"2+ docentes con score alto similar"| G["Clasificar: Coincidencia Conflictiva (mostrar todos los candidatos)"]
    F -->|"1 candidato dominante >= 80"| H["Clasificar: Confianza Alta"]
    F -->|"Score 60..79"| I["Clasificar: Confianza Media"]
    F -->|"Score 40..59"| J["Clasificar: Confianza Baja"]
    F -->|"Score < 40"| K["Clasificar: Sin Coincidencia"]
    G --> L["Persistir CoincidenciaHistorica con evidencia y mostrar badge no confirmado"]
    H --> L
    I --> L
    J --> L
    K --> L
    L --> M["Usuario revisa: Confirmar manualmente / Cambiar / Descartar"]
```

### 3. Generación de horarios (HiGHS MILP)

```mermaid
flowchart TD
    A["Usuario selecciona asignaturas, docentes deseados y preferencias"] --> B["Filtrar grupos elegibles (excluir Regionales y Admin por defecto)"]
    B --> C["Construir modelo MILP HiGHS: variables x(a,g), d(k), gap(k), z(upc08_09)"]
    C --> D["Agregar restricciones duras: no cruces, vigencias, días excluidos, buffer de zona"]
    D --> E["Agregar función objetivo: docentes, UPC08+UPC09 mismo día, huecos, sábados, días"]
    E --> F["Resolver en hilo secundario (QThreadPool) con Top-K cortes no-good"]
    F --> G{"¿ScheduleSolveOutcome (terminación + incumbente)?"}
    G -->|"OPTIMAL + incumbente"| H["Rankear Top-K alternativas marcadas Óptimo probado con explicación de sacrificios"]
    G -->|"TIME_LIMIT / ITER_LIMIT / INTERRUPT + incumbente factible"| H2["Presentar alternativas válidas marcadas Optimalidad no demostrada + mip_relative_gap"]
    G -->|"INFEASIBLE"| I["Ejecutar Máxima Satisfacción Parcial MILP + análisis de restricciones conflictivas"]
    G -->|"Sin incumbente (TIME_LIMIT / MEMORY / ERROR / INDETERMINATE)"| T["Informar motivo de terminación y ofrecer ampliar límite, relajar filtros o revisar log"]
    I --> J["Presentar alternativas parciales marcadas es_parcial=True (nunca como óptimas)"]
    H --> K["Usuario compara alternativas y guarda VersionHorario (Planificado)"]
    H2 --> K
    J --> K
```

### 4. Edición de horario

```mermaid
sequenceDiagram
    participant U as Usuario (QML)
    participant VM as PlannerBuilderVM
    participant UC as EditScheduleUseCase
    participant R as OverlapRules (Domain)
    participant DB as SQLite (UoW)
    participant EB as EventBus

    U->>VM: Cambiar grupo, docente, aula o añadir/quitar asignatura
    VM->>UC: previewEdit(horarioId, cambioDTO)
    UC->>R: validarCrucesYVigencias(sesiones)
    alt Existe conflicto horario
        R-->>UC: ConflictDetail(asignaturaA, asignaturaB, dia, franja)
        UC-->>VM: PreviewConConflicto
        VM-->>U: Mostrar alerta visual roja y sugerir grupos alternativos
    else Sin conflictos
        R-->>UC: ValidOK
        U->>VM: Guardar cambios (o marcar como Matriculado)
        VM->>UC: commitEdit(horarioId, cambioDTO, nuevoTipoEstado)
        UC->>DB: Crear nueva VersionHorario (vN+1) preservando vN
        UC->>DB: Actualizar EventoCalendario tipo clase si está activo
        UC->>EB: Publicar ScheduleUpdatedEvent (notifica Tasks y Sync)
        UC-->>VM: VersionHorarioGuardada
    end
```

### 5. Registro de actividad (Tasks)

```mermaid
flowchart LR
    A["Usuario abre ActivityFormDialog"] --> B["Ingresa nombre, objetivos, asignatura, categoría SIGA, entrega, prioridad y adjuntos"]
    B --> C["TasksVM valida campos y ejecuta CreateActivityUseCase"]
    C --> D["Domain crea Actividad en estado Pendiente y calcula overdue_status"]
    D --> E["Persistir Actividad + Subtareas + Adjuntos + HistorialEstado en SQLite"]
    E --> F{"¿Usuario desea generar plan de desarrollo ahora?"}
    F -->|"Sí"| G["Redirigir a flujo de Generación de Plan"]
    F -->|"No"| H["Mostrar en Lista/Kanban y emitir recomendación futura 'Actividad sin plan'"]
```

### 6. Generación de plan de desarrollo

```mermaid
flowchart TD
    A["Seleccionar Actividad y modo (Determinista/Plantilla o Asistido por IA)"] --> B{"¿IA activada y elegida?"}
    B -->|"Sí (v1.1+)"| C["AIProviderPort analiza objetivos y retorna JSON estructurado (etapas, instrucciones, duraciones)"]
    C --> D["Validar esquema JSON con Pydantic y verificar TokenBudgetGuard"]
    B -->|"No (Modo offline / MVP)"| E["Cargar plantilla determinista SIGA por categoría y esfuerzo estimado"]
    D --> F["MarginCalculator calcula fecha meta según tabla de márgenes"]
    E --> F
    F --> G{"¿Cabe en una sola sesión válida?"}
    G -->|"Sí"| H["Crear plan compacto de 1 jornada (sin fragmentación innecesaria)"]
    G -->|"No"| I["Agrupar instrucciones en jornadas coherentes <= max_session_minutes"]
    H --> J["Mostrar borrador editable al usuario y pasar a Distribución de Jornadas"]
    I --> J
```

### 7. Distribución de jornadas y control de carga diaria

```mermaid
flowchart TD
    A["Jornadas propuestas + fecha_meta_planificacion + Prioridad"] --> B["AvailabilityEngine consulta jerarquía 6 niveles en rango [Hoy..fecha_meta]"]
    B --> C["Descontar: 1.Clases (con excepciones), 2.Eventos locales/ICS (+ Google en Fase 6), 3.Descansos/Topes/Reserva, 4.Sesiones confirmadas"]
    C --> D["Obtener huecos válidos ordenados por ventanas preferidas"]
    D --> E{"¿Alcanzan los huecos sin violar límites diarios ni saturar tiempo libre?"}
    E -->|"Sí"| F["Asignar SesionTrabajo por jornada y previsualizar en calendario"]
    E -->|"No"| G["Emitir DailyLoadWarning con causa exacta y alternativas (sin alterar fecha_entrega real)"]
    G --> H["Usuario ajusta fecha_meta_planificacion, divide jornada o autoriza excepción puntual"]
    H --> B
    F --> I["Usuario aprueba: persistir VersionPlan v1 + SesionTrabajo + EventoCalendario"]
    I --> J["Publicar PlanSessionsCreatedEvent en EventBus interno (Sync escucha desde Fase 6)"]
```

### 8. Cambio manual de estado (Tasks)

```mermaid
flowchart TD
    A["Usuario solicita cambiar estado de Actividad o Jornada"] --> B{"¿Entidad?"}
    B -->|"Jornada"| C["Validar transición (Pendiente / En desarrollo / Completada / Reprogramada)"]
    C --> D{"¿Primera jornada iniciada y auto_start activo?"}
    D -->|"Sí"| E["Transicionar Actividad Pendiente -> En desarrollo automáticamente"]
    D -->|"No"| F["Mantener estado actual de Actividad"]
    B -->|"Actividad"| G{"¿Destino es Finalizado?"}
    G -->|"Sí"| H["Mostrar diálogo de confirmación explícita obligatoria"]
    H -->|"Confirmado"| I["Registrar confirmacion_cierre_at y marcar Finalizado"]
    H -->|"Cancelado"| J["Abortar transición sin cambios"]
    G -->|"No (Pendiente o En desarrollo)"| K["Aplicar cambio manual"]
    E --> L["Registrar HistorialEstado y recalcular progreso e indicador independiente de vencimiento"]
    F --> L
    I --> L
    K --> L
```

### 9. Replanificación («Reorganizar plan de desarrollo»)

```mermaid
flowchart TD
    A["Usuario activa Reorganizar plan de desarrollo"] --> B["Recuperar VersionPlan vigente, jornadas e instrucciones"]
    B --> C["Separar jornadas COMPLETADAS (inmutables) y preservar registros de tiempo invertido"]
    C --> D["Mostrar asistente de actualización rápida de progreso real"]
    D --> E["Recalcular esfuerzo remanente y revisar fecha_entrega real, margen y fecha_meta_planificacion"]
    E --> F["AvailabilityEngine busca nuevos huecos respetando carga diaria"]
    F --> G{"¿Opcional: sugerencia IA para reformular pasos bloqueados?"}
    G -->|"No (determinista)"| H["Redistribuir jornadas pendientes deterministamente"]
    G -->|"Sí (v1.1+)"| I["IA propone división/ajuste de pasos pendientes y motor determinista asigna horarios"]
    H --> J["Mostrar comparativa Version vN vs propuesta vN+1"]
    I --> J
    J --> K["Usuario aprueba: crear VersionPlan vN+1 manteniendo historial y versiones previas"]
    K --> L["Marcar sesiones viejas no completadas como reprogramadas (sin borrar tiempo registrado) y crear nuevas"]
    L --> M["Publicar PlanReorganizedEvent en EventBus interno (Sync actualiza Google desde Fase 6)"]
```

### 10. Exportación a PDF (ReportLab)

```mermaid
sequenceDiagram
    participant U as Usuario (QML)
    participant VM as PlanDetailVM
    participant POOL as WorkerPool
    participant UC as ExportPlanPdfUseCase
    participant DB as SQLite
    participant RL as ReportLabExporter

    U->>VM: Pulsar Exportar PDF (versionId, rutaDestino, incluirTablas)
    VM->>POOL: Ejecutar en hilo secundario
    POOL->>UC: execute(versionId, rutaDestino)
    UC->>DB: Cargar Actividad, Asignatura, Plan, VersionPlan (actual o histórica), Etapas, Jornadas, Instrucciones y Sesiones
    UC->>RL: render(PlanPdfDTO, rutaDestino)
    RL->>RL: Cargar fuentes Space Grotesk / Inter / JetBrains Mono y logo NEXORA
    RL->>RL: Maquetar Platypus (portadilla, ficha técnica, badge versión, bloques por jornada, tablas opcionales, numeración X de Y)
    RL-->>UC: Archivo PDF generado y verificado (>0 bytes)
    UC-->>VM: ExportSuccess(rutaDestino)
    VM-->>U: Toast con botón Abrir PDF y Abrir carpeta
```

### 11. Sincronización con Google Calendar (Sync)

```mermaid
sequenceDiagram
    participant TRIG as Disparo (Manual / Timer / EventBus)
    participant UC as SyncGoogleCalendarUseCase
    participant KR as KeyringStore
    participant DB as SQLite
    participant GC as Google Calendar API v3

    TRIG->>UC: sync(conexionId)
    UC->>KR: Obtener access_token / refresh_token
    alt Token expirado
        UC->>GC: Refrescar token OAuth2
        alt Refresh revocado
            UC->>DB: Marcar ConexionExterna = reauth_required
            UC-->>TRIG: Emitir alerta de reconexión
        end
    end
    UC->>DB: Leer cola EventoExterno (pending_push / uncertain_network) y calendario destino
    loop Por cada evento pendiente (creación / actualización / cancelación)
        alt Creación nueva o recuperación tras uncertain_network
            UC->>DB: Persistir external_event_id determinista base32hex y sync_status=in_flight_create
            UC->>GC: events.insert(id=deterministic_id, extendedProperties.nexora_uid, reminders=5m)
            alt Timeout o error de red ambiguo
                UC->>DB: Marcar sync_status=uncertain_network y auditar en RegistroSincronizacion
            else HTTP 409 Conflict (ya existe)
                UC->>GC: events.get(calendarId, deterministic_id) para recuperar y reconciliar etag/payload
                UC->>DB: Actualizar EventoExterno=synced (o conflict si cancelled remotamente)
            else 200 OK
                UC->>DB: Actualizar EventoExterno=synced + etag + payload_hash
            end
        else Actualización o cancelación existente
            UC->>GC: Verificar etag dentro de external_calendar_id y saltar si payload_hash no cambió
            alt Cambio externo incompatible (etag difiere) o borrado remoto
                UC->>DB: Marcar EventoExterno=conflict y crear detalle diff
            else Compatible
                UC->>GC: events.patch / events.delete con reminders (default 5 min)
                GC-->>UC: nuevo etag
                UC->>DB: Actualizar EventoExterno=synced + payload_hash
            end
        end
    end
    UC->>GC: Leer eventos de calendarios externos seleccionados (solo lectura)
    UC->>DB: Actualizar EventoCalendario(tipo=externo_sync) y RegistroSincronizacion
```

### 12. Uso de NEXORA AssisGo (lectura libre + confirmación de escritura)

```mermaid
sequenceDiagram
    participant U as Usuario (AssisGoDrawer)
    participant VM as AssisGoVM
    participant UC as ExecuteAssisGoTurnUseCase
    participant AI as AIProviderPort
    participant REG as ToolRegistry
    participant APP as Application UseCases
    participant DB as SQLite

    U->>VM: Envía mensaje (ej. Organiza mis tareas sin superar límite diario)
    VM->>UC: handleMessage(convId, texto)
    UC->>DB: Guardar MensajeConversacion(user) y cargar contexto acotado
    UC->>AI: Chat completion + esquemas de herramientas
    AI-->>UC: tool_call get_pending_activities + get_free_slots (Lectura)
    UC->>REG: invokeReadTools()
    REG->>APP: Ejecutar queries de Tasks y Planner
    APP-->>UC: Resultados reales deterministas
    UC->>AI: Devolver resultados de lectura
    AI-->>UC: tool_call prepare_development_plan (Escritura) + explicación
    UC->>REG: prepareWriteOperation() [sin mutar BD]
    UC->>DB: Guardar OperacionAsistente(PENDING_CONFIRMATION, preview_json, state_fingerprint, expires_at)
    UC-->>VM: Mensaje asistente + Tarjeta interactiva Preview Antes/Después
    U->>VM: Usuario pulsa Confirmar (o Cancelar)
    alt Usuario confirma
        VM->>APP: ConfirmAssistantOpUseCase -> recalcula state_fingerprint y verifica TTL
        alt Datos vigentes y TTL válido
            APP->>DB: Commit transaccional + OperacionAsistente = CONFIRMED
            VM-->>U: Confirmación de éxito y actualización en vivo de módulos
        else Datos modificados o TTL vencido
            APP->>DB: OperacionAsistente = EXPIRED_STALE (cero cambios en datos)
            VM-->>U: Aviso de datos actualizados y botón para regenerar preview
        end
    else Usuario cancela
        VM->>DB: OperacionAsistente = REJECTED (cero cambios en datos)
    end
```

### 13. Carga y guardado de configuración (`nexora_config.json`)

```mermaid
flowchart TD
    A["Inicio de NEXORA (main.py -> bootstrap.py)"] --> B["Resolver ruta con platformdirs (%APPDATA%/NEXORA/nexora_config.json)"]
    B --> C{"¿Existe el archivo?"}
    C -->|"No"| D["Crear defaults (theme=system) y guardar atómicamente"]
    C -->|"Sí"| E["Leer JSON UTF-8"]
    E --> F{"¿JSON válido?"}
    F -->|"No"| G["Respaldar como .corrupt.bak, regenerar defaults y emitir aviso"]
    F -->|"Sí"| H{"¿schema_version < actual?"}
    H -->|"Sí"| I["Respaldar .vN.bak y ejecutar migradores secuenciales"]
    H -->|"No"| J["Validar con Pydantic v2"]
    I --> J
    J --> K{"¿Campos inválidos?"}
    K -->|"Sí"| L["Conservar campos válidos, defaults solo en corruptos y respaldar"]
    K -->|"No"| M["Configuración lista en memoria"]
    D --> M
    G --> M
    L --> M
    M --> N["Aplicar ThemeController (Sistema/Claro/Oscuro) y geometría ANTES de cargar Main.qml"]
    N --> O["En ejecución: cambio de usuario -> validar -> debounce/inmediato -> write .tmp -> fsync -> os.replace"]
```

---

## 4.16. Diseño del sistema de exportación PDF

El motor de exportación documental se implementa en `infrastructure/pdf/reportlab_exporter.py` sobre **`ReportLab==5.1.3` (Platypus)**, garantizando documentos corporativos limpios, ligeros, sin dependencias nativas de sistema operativo en Windows y visualmente coherentes con la identidad **NEXORA**.

### 4.16.1. Especificación de diseño editorial y maquetación

| Aspecto editorial | Especificación técnica en ReportLab Platypus |
|---|---|
| **Formato y márgenes** | Página **Carta (Letter)** por defecto (configurable a A4 en ajustes); márgenes: superior `24 mm`, inferior `22 mm`, izquierdo `20 mm`, derecho `20 mm`. |
| **Tipografía embebida** | Registro de fuentes TTF vía `pdfmetrics.registerFont` + `registerFontFamily`: **Space Grotesk** (títulos/encabezados), **Inter** (párrafos, instrucciones, notas), **JetBrains Mono** (horarios, fechas, códigos de asignatura, identificadores de versión). |
| **Paleta corporativa PDF** | Fondo de papel blanco limpio (`#FFFFFF`) para legibilidad en pantalla e impresión; banda superior y acentos en **Midnight Navy** (`#101A2D`) y **Electric Blue** (`#2563EB`); bloques de metadatos sobre **Cloud White** (`#F3F6FC`) con borde `#DCE5F0`; acento de versión/estado con estados semánticos (`#15803D`, `#B45309`, `#DC2626`). |
| **Encabezado recurrente (`onPage`)** | Logotipo de **NEXORA** (`Logotipo NEXORA.png` / `nexora.png` desde `resources/branding/`, o versión SVG vectorizada opcional) a la izquierda + eslogan *Everything in sync.* sutil; a la derecha, nombre abreviado de la actividad y etiqueta de versión (`v2 · Plan vigente` o `v1 · Versión histórica`). |
| **Pie de página y numeración** | Línea divisoria `#DCE5F0`; izquierda: `Generado con NEXORA · DD/MM/YYYY HH:MM (America/Bogota)`; derecha: numeración real **`Página X de Y`** implementada mediante subclase `NumberedCanvas` de ReportLab (dos pasadas en memoria). |
| **Distinción de versiones** | La versión actual muestra píldora azul/verde (`VERSIÓN VIGENTE · vN`). Cualquier versión anterior exportada incluye obligatoriamente banda de advertencia ámbar (`VERSIÓN HISTÓRICA · vK — Reemplazada por vN`), fecha de creación original, motivo de reorganización y marca de agua diagonal muy sutil (`HISTÓRICO`) configurable. |
| **Bloque de ficha técnica** | Resumen estructurado superior con: Nombre de la actividad, Asignatura (código y nombre), Categoría SIGA, Prioridad, Fecha y hora de entrega, Estado actual, Tiempo estimado total, Objetivo general y Margen aplicado. |
| **Separación por jornadas** | Cada `JornadaPlan` se renderiza como una sección autocontenida con cabecera numerada (`Jornada 1 · Fecha · Horario · Duración · Estado`), lista ordenada/checklist de instrucciones específicas, resultado esperado y caja de observaciones. Se envuelve con `KeepTogether` para bloques compactos y `CondPageBreak` para evitar títulos huérfanos al pie de página. |
| **Tablas opcionales** | ReportLab `Table` + `TableStyle` (con `repeatRows=1` para encabezados repetidos al saltar de página) utilizada **solo donde aporte claridad estructural**: (a) tabla resumen del cronograma de jornadas (Jornada / Fecha / Horario / Duración / Estado), (b) tabla de historial de cambios entre versiones si el usuario solicita incluir trazabilidad. El detalle de instrucciones se presenta en flujo tipográfico limpio y legible, no forzado dentro de celdas estrechas. |
| **Nombre sugerido de archivo** | `NEXORA_Plan_<CodigoAsignatura>_<SlugActividad>_v<N>_<YYYYMMDD>.pdf` sanitizado contra caracteres inválidos de Windows. |

---

## 4.17. Roadmap detallado

El desarrollo se organiza en **9 fases secuenciales (Fase 0 a Fase 8)** siguiendo estrictamente las dependencias técnicas reales (sin inventar fechas calendario).

- **Corte MVP (v1.0): Fases 0 a 4** — Plataforma de escritorio 100% local y determinista (arquitectura, temas, `nexora_config.json`, SQLite, Planner completo con PDF/histórico/HiGHS MILP/calendario/carga diaria y Tasks completo con replanificación y PDF corporativo).
- **Evolución Post-MVP (v1.1 a v1.4): Fases 5 a 8** — Intelligence con IA opcional y simulación (v1.1), Sync Google Calendar + ICS (v1.2), NEXORA AssisGo (v1.3) y Consolidación integral + empaquetado instalable (v1.4).

### Fase 0 — Fundamentos, arquitectura, diseño, configuración y dependencias *(MVP v1.0)*
- **Objetivo:** Establecer la base técnica, legal, visual y operativa sobre la que crecerán todos los módulos.
- **Alcance:** Entorno Python 3.15 + `requirements.txt`/`requirements-dev.txt`/`pyproject.toml`; árbol de carpetas completo; traslado de `nexora.png` y `Logotipo NEXORA.png` desde la raíz hacia `src/nexora/resources/branding/` (evaluando opcionalmente vectorizar a SVG); `ConfigManager` para `nexora_config.json`; `ThemeController` (Sistema/Claro/Oscuro reactivo); fuentes embebidas; shell QML con barra lateral colapsable, topbar, animaciones (`Motion.qml` + `reducedMotion`) y librería base de componentes; base SQLite WAL + SQLAlchemy + Alembic inicial; `WorkerPool` y `EventBus`; pantalla de Configuración general y esqueleto de Dashboard.
- **Tareas clave:** Configurar `.venv` en Python 3.15; fijar dependencias y verificar `pip install -r requirements.txt`; organizar los recursos gráficos existentes (`nexora.png` y `Logotipo NEXORA.png`) en `resources/branding/`; implementar `nexora_config.json` con Pydantic y escritura atómica; registrar fuentes y tokens de color; crear `Main.qml` y componentes base; crear primera migración Alembic; implementar `AppContainer` en `bootstrap.py`; configurar `pytest`, `pytest-qt`, `ruff`, `mypy`.
- **Dependencias:** Ninguna (fase raíz).
- **Orden:** 1.º (bloqueante para todo el resto).
- **Entregables:** Aplicación ejecutable con navegación animada entre vistas placeholder, cambio de tema Sistema/Claro/Oscuro persistente en `nexora_config.json`, BD SQLite migrada y pipeline de tests/linters pasando.
- **Criterios de aceptación:** Gate 0.1 completo superado con código de salida `0` en entorno virtual limpio de **CPython 3.15.2 estándar** (`pip install --only-binary=:all:`, `pip check` limpio, importaciones principales, carga QML mínima sin warnings, resolución de mini-problema en `highspy`, lectura de PDF con `pdfplumber`, carga/render básico con `pypdfium2` y verificación de SQLite WAL + `Connection.backup()` + SQLAlchemy + Alembic); los 3 temas cambian en caliente sin reinicio y sobreviven al reinicio; corrupción simulada de `nexora_config.json` se respalda y recupera automáticamente; rollback de migración fallida verificado; `domain/` tiene cero imports de `PySide6` o `SQLAlchemy`.
- **Riesgos:** Carga incorrecta de `qmldir`/rutas en Windows o diferencias de empaquetado de recursos PNG/SVG en QML.
- **Complejidad:** Media.

### Fase 1 — Procesamiento académico PDF y comparación histórica *(MVP v1.0)*
- **Objetivo:** Construir el extractor 2D de Academusoft y el motor de comparación histórica validados contra los cuatro PDF reales.
- **Alcance:** `AcademusoftParser` + `ColumnCalibrator` + state machine *cross-page* + soporte de co-docencia; normalizadores de horas `:59`, aulas/zonas y clasificación de grupos (`CAMPUS`, `BELLAS_ARTES`, `DEPORTIVO`, `REGIONAL`, `VIRTUAL_REMOTO`, `ADMINISTRATIVO`); OCR de respaldo opcional; **re-importación incremental con reconciliación multi-etapa** (identidad de grupo + `session_fingerprint` + emparejamiento estructural + detección de ambigüedades); `HistoricalMatcherService` multifactorial (5 niveles de confianza + enriquecimiento de docentes faltantes + recuperación de deportes `UPC08` y aulas `BELLAS ARTES` de `UPC09`); vistas QML de importación, catálogo y validación manual.
- **Tareas clave:** Implementar extracción 2D por coordenadas con `pdfplumber`; construir pruebas *golden* con `2025-2`, `2026-1`, `2026-2` y `2027-1`; implementar enriquecimiento cruzado de docentes y algoritmo de scoring histórico; construir UI del asistente de importación y catálogo de asignaturas con badges de confianza no confirmada.
- **Dependencias:** Fase 0.
- **Orden:** 2.º.
- **Entregables:** Procesador PDF auditado sobre las 60 páginas reales, catálogo interactivo de asignaturas/grupos y panel de revisión/validación histórica.
- **Criterios de aceptación:** 100% de las asignaturas (29 en `2027-1`), grupos, sesiones divididas entre páginas y casos de co-docencia (`SS105 G02`, `SS303 G04` en `2026-2`) se extraen sin pérdida; los 9 grupos `UPC09` de `2027-1` muestran inferencia con origen `2026-2` y zona `BELLAS_ARTES`; ninguna inferencia se etiqueta como oficial confirmada; re-importar `2027-1` reconcilia cambios de aula/docente/vigencia sin duplicar sesiones, marca coincidencias ambiguas para revisión y preserva ediciones manuales y versiones guardadas.
- **Riesgos:** Variaciones inesperadas en futuros reportes de Academusoft; colisiones de texto entre columnas adyacentes.
- **Complejidad:** Alta.

### Fase 2 — Generador óptimo de horarios y edición versionada *(MVP v1.0)*
- **Objetivo:** Permitir generar, comparar, explicar, editar y versionar horarios universitarios matemáticamente válidos.
- **Alcance:** Adaptador `HiGHSScheduleSolver` sobre `highspy` (MILP); restricciones duras (no cruces, vigencias, días excluidos, exclusión por defecto de regionales/administrativos, buffer configurable entre zonas); función objetivo multi-criterio incluyendo preferencia fuerte de agrupación `UPC08` + `UPC09` el mismo día sin inventar traslados; generación Top-K con explicación de sacrificios; diagnóstico de infactibilidad y opciones parciales; editor manual con detección de conflictos en vivo; versionado `VersionHorario` y distinción Planificado vs. Matriculado; vista **Mi horario** (semanal/diaria/detallada).
- **Tareas clave:** Formular y probar modelo MILP en HiGHS; implementar cortes *no-good* Top-K y diagnóstico de conflictos; diseñar UI de preferencias de docentes/horarios, comparador de alternativas y editor interactivo; persistir versiones.
- **Dependencias:** Fase 1.
- **Orden:** 3.º.
- **Entregables:** Generador de horarios funcional en hilo secundario, comparador visual, editor manual y vista Mi horario.
- **Criterios de aceptación:** Cero superposiciones en todas las soluciones generadas; cada resultado expone `ScheduleSolveOutcome` separando terminación, factibilidad, incumbente, `is_proven_optimal` y `mip_relative_gap` (incluyendo soporte verificado para `TIME_LIMIT + solución factible + optimalidad no demostrada` sin etiquetarla como óptima); al seleccionar `UPC08` + `UPC09` juntas en `2027-1`, prioriza combinaciones viables el mismo día respetando buffer configurado; ante `INFEASIBLE`, explica restricciones conflictivas y presenta alternativas parciales claramente marcadas `es_parcial=True` (nunca como óptimas); benchmarks sobre escenarios representativos (4–10 asignaturas) ejecutados y documentados sin congelar la UI.
- **Riesgos:** Calibración de pesos de preferencias blandas y constantes *Big-M*; explosión combinatoria si se seleccionan demasiadas materias con 20+ grupos (mitigado con `time_limit` y pre-poda de grupos inválidos).
- **Complejidad:** Alta.

### Fase 3 — Calendario unificado, disponibilidad y control de carga diaria *(MVP v1.0 — 100% offline)*
- **Objetivo:** Consolidar el calendario compartido (con recurrencias y excepciones) y el motor transversal de disponibilidad y límites diarios operando completamente sin conexión.
- **Alcance:** Vista de **Calendario unificado** (diaria/semanal/mensual) con clases del horario activo, eventos personales, bloqueos locales y —opcionalmente de forma offline— importación manual de archivos `.ics` para compromisos externos; soporte de excepciones de recurrencia (`exdates_json` e instancias reprogramadas); entidades `EventoCalendario` y `CapacidadDiaria`; `AvailabilityEngine` (jerarquía de 6 niveles sobre fuentes locales, sin dependencia de Google Calendar ni red) y `LoadBalancer`; configuración de carga diaria y ventanas preferidas; integración real en Dashboard (agenda de hoy, próximas clases y anillo de disponibilidad).
- **Tareas clave:** Implementar `AvailabilityEngine` con expansión de `RRULE` + excepciones y zona horaria `America/Bogota`; añadir importador manual `.ics` offline (`icalendar`); construir componente `NexoraCalendarGrid.qml`; CRUD de eventos personales; conectar widgets reales al Dashboard.
- **Dependencias:** Fase 2 (cero dependencia de Fase 6 / Sync).
- **Orden:** 4.º.
- **Entregables:** Calendario unificado 100% offline con soporte de excepciones de recurrencia e `.ics` manual, motor de disponibilidad probado unitariamente y Dashboard operativo con datos reales de Planner.
- **Criterios de aceptación:** Funciona integralmente sin conexión ni servicios de Sync; clases activas (respetando días cancelados/festivos), eventos personales, bloqueos locales e `.ics` importados bloquean correctamente la disponibilidad; el motor nunca llena el 100% de huecos libres y respeta tope de horas, sesiones consecutivas y descansos; navegación fluida entre vistas diaria/semanal/mensual sin lag.
- **Riesgos:** Complejidad visual y de rendimiento en grillas mensuales/semanales en QML; errores de borde con zona horaria/medianoche.
- **Complejidad:** Media-Alta.

### Fase 4 — Módulo Tasks (SIGA), replanificación determinista y exportación PDF *(Cierre MVP v1.0)*
- **Objetivo:** Completar la gestión de actividades, planes de desarrollo versionados, replanificación preservando avances y exportación corporativa PDF.
- **Alcance:** Registro completo de actividades (8 categorías SIGA, subtareas, notas, adjuntos, registro de tiempo); vistas Lista y Kanban; plantillas deterministas offline; `MarginCalculator` (tabla configurable de márgenes); generación determinista de planes y distribución automática en Planner respetando carga diaria y evitando jornadas innecesarias; máquina de estados (inicio automático opcional, confirmación obligatoria para Finalizado, indicador independiente de vencimiento); flujo de 12 pasos de **Reorganizar plan de desarrollo**; `ReportLabExporter` con identidad NEXORA y distinción de versiones; integración en Dashboard.
- **Tareas clave:** Implementar modelos/casos de uso de Tasks y replanificación; diseñar vistas Lista/Kanban/Detalle de Plan; construir motor ReportLab con fuentes embebidas y `NumberedCanvas`; enlazar sesiones de Tasks con Planner vía `EventBus`; realizar smoke build de validación del **MVP v1.0**.
- **Dependencias:** Fase 3.
- **Orden:** 5.º (**hito de entrega MVP v1.0**).
- **Entregables:** **NEXORA v1.0 MVP completo y funcional offline**, con generación de PDFs corporativos de planes verificados visualmente.
- **Criterios de aceptación:** Funciona 100% offline sin depender de Sync ni IA; una actividad de 60–90 min se programa en 1 sola jornada; `fecha_entrega` real, `margen_seguridad_dias` y `fecha_meta_planificacion` se gestionan sin confundirse; los adjuntos se validan, copian al almacén gestionado (o enlazan con verificación) y se respaldan; reorganizar un plan nunca pierde jornadas `completada`, registros de tiempo invertido ni versiones previas, generando `vN+1`; marcar `Finalizado` exige diálogo de confirmación; el PDF exportado muestra logo, tipografía NEXORA, jornadas claras, versión vigente vs. histórica y `Página X de Y`.
- **Riesgos:** Complejidad de sincronizar cambios manuales de sesiones en Calendario con `JornadaPlan`; saltos de página deficientes en ReportLab con instrucciones muy extensas.
- **Complejidad:** Alta.

### Fase 5 — Módulo Intelligence e integración IA desacoplada *(Post-MVP v1.1)*
- **Objetivo:** Incorporar análisis de productividad, recomendaciones proactivas, simulación *what-if* y asistencia IA opcional bajo arquitectura de 3 modos mutuamente excluyentes (Determinista / Sidecar Local 1-Clic / Nube estilo Make.com).
- **Alcance:** `AIProviderPort` + adaptador unificado `OpenAICompatibleAIProvider` (`httpx` cubriendo Google Gemini `/v1beta/openai`, OpenAI, Groq, OpenRouter con validación `GET /key` y Personalizado) + `LocalLlamaSidecarManager` (`llama-server.exe` oficial MIT con `--ctx-size 2048 --mmap --jinja`, perfiles de RAM `auto`/`eco`/`standard` sobre Qwen 2.5 0.5B/1.5B GGUF, descarga resumible SHA-256 y auto-apagado tras 180 s) + `TokenBudgetGuard` + `HybridEphemeralCredentialStore` (compatibilidad segura con `--dev-ephemeral` y Zero-Leak en `keyring` DPAPI); aviso de consumo de aparición única reiniciable (`usage_notice_acknowledged`); casilla opt-in de IA en Tasks (análisis de carga académica real / estimación inteligente de duración desde objetivos, importación semántica desde archivo, generación de ítems personalizados y reorganización) preservando asignación horaria determinista y compactación sin jornadas huérfanas; 8 reglas de `RecommendationEngine`; analítica de productividad; `SimulationService` (*What-If* aislado); vista Intelligence y card de recomendación destacada en Dashboard.
- **Tareas clave:** Implementar adaptador HTTP unificado con verificación 0-tokens estilo Make.com y salidas JSON validadas por Pydantic; implementar gestor de sidecar `llama-server.exe` con detección de RAM y auto-apagado; habilitar modo efímero sincronizado solo en el bloque `intelligence` + redacción reforzada de secretos; construir motor de recomendaciones deterministas y simulador aislado; diseñar UI de métricas, recomendaciones, configuración mutuamente excluyente de IA, aviso único y casillas opt-in en Tasks.
- **Dependencias:** Fase 4.
- **Orden:** 6.º.
- **Entregables:** Módulo Intelligence operativo en los 3 modos (100% determinista sin IA, IA Local 1-Clic con 0 MB en reposo e IA en la Nube estilo Make.com).
- **Criterios de aceptación:** Con `mode = "disabled"`, recomendaciones, métricas y simulación funcionan al 100%; solo puede estar activa 1 opción de IA a la vez (al pasar de Local a Nube se apaga el sidecar); la prueba de conexión en nube valida sin gastar tokens (`GET /models` o `GET /key` en OpenRouter); el aviso de consumo aparece una sola vez, se guarda en `nexora_config.json` y se restablece a `false` al cambiar de modo/proveedor; Tasks solo usa IA si el usuario activa la casilla opt-in; la IA nunca produce horarios con cruces; API keys solo existen en `keyring` (cero filtraciones en config/logs/URLs) y `--dev-ephemeral` conserva la IA activa sin persistir BD; el presupuesto mensual de tokens detiene llamadas al alcanzar límite.
- **Riesgos:** Respuestas JSON malformadas de modelos pequeños locales (mitigado con validación Pydantic + `response_format` + fallback determinista automático); fallos de descarga o memoria en sidecar (mitigado con descarga resumible SHA-256, perfil Eco 0.5B y aislamiento en subproceso).
- **Complejidad:** Media-Alta.

### Fase 6 — Módulo Sync (Google Calendar, notificaciones e ICS) *(Post-MVP v1.2)*
- **Objetivo:** Sincronizar la planificación de NEXORA con Google Calendar sin duplicados, habilitar recordatorios móviles (5 min) y soportar archivos `.ics`.
- **Alcance:** Flujo OAuth 2.0 Desktop PKCE + loopback (`client_secret.json` propio + modo distribuible futuro) con tokens en `keyring`; cliente Google Calendar API v3 con `extendedProperties` y `etag`; sincronización unidireccional de eventos propios + lectura de calendarios externos para disponibilidad; cola offline `pending_push` y reintentos con backoff; gestión de recordatorios (5 min default); interfaz de Conexiones, Sincronización, Conflictos e Historial; adaptador `.ics` (`icalendar`).
- **Tareas clave:** Implementar OAuth PKCE y gestión segura de tokens; implementar motor de sincronización idempotente y detector de conflictos; integrar eventos externos al `AvailabilityEngine`; crear adaptador ICS y vistas del módulo Sync.
- **Dependencias:** Fase 3 y Fase 4 (puede ejecutarse en paralelo parcial con Fase 5, pero se recomienda inmediatamente después para consolidar eventos).
- **Orden:** 7.º.
- **Entregables:** Integración Google Calendar robusta sin duplicados, resolución visual de conflictos y exportación/importación `.ics`.
- **Criterios de aceptación:** Re-ejecutar sincronización o reintentar tras timeout simulado en creación no genera duplicados (validando `event.id` determinista base32hex + recuperación ante HTTP `409` + estado `uncertain_network` + unicidad `(conexion_id, external_calendar_id, external_event_id)` con múltiples calendarios); los eventos externos leídos de Google Calendar se integran limpiamente en `AvailabilityEngine`; reorganizar un plan en Tasks actualiza/cancela exactamente los eventos impactados; eventos creados muestran recordatorio de 5 min; desconectar cuenta revoca tokens y limpia `keyring`; cortes de red mantienen cola pendiente sin perder datos.
- **Riesgos:** Expiración de tokens en modo Testing de Google Cloud (7 días si el usuario no publica su app personal en modo producción privada — documentado en guía); límites de cuota API.
- **Complejidad:** Alta.

### Fase 7 — NEXORA AssisGo (asistente conversacional transversal) *(Post-MVP v1.3)*
- **Objetivo:** Integrar el asistente conversacional conectado a todos los módulos respetando arquitectura por capas, obligatoriedad de IA activa, System Prompt personalizable y confirmación explícita de escrituras.
- **Alcance:** `AssisGoDrawer.qml` transversal (accesible vía `Tab` / `Ctrl+J`) + vista expandida en Intelligence; bloqueo guiado cuando `intelligence.mode == "disabled"` con acceso directo a Configuración IA; validación del aviso de consumo único (`usage_notice_acknowledged`) antes del primer turno; herencia del `custom_system_prompt` configurado en Fase 5 (con plantilla estilo SIGA adaptada a NEXORA) y recepción de **contexto implícito `context_ref`** desde notificaciones/recordatorios de escritorio (el usuario solo ve su mensaje mientras `ContextBuilder` inyecta los datos reales de la actividad/sesión notificada); `AssisGoToolRegistry` completo con herramientas de lectura libre (`get_current_datetime`, búsqueda consolidada de eventos, listado/detalle de actividades, planes de desarrollo, horarios, huecos libres y Sync) y herramientas de escritura con tarjeta preview antes/después (registrar/editar/finalizar actividades, crear/editar/eliminar recordatorios/eventos, generar/reorganizar planes y simular escenarios); `ContextBuilder` acotado y resumen de historial; persistencia de `Conversacion`, `MensajeConversacion` y `OperacionAsistente`; streaming SSE en hilo secundario y tool-calling OpenAI-compatible (`--jinja` en sidecar local + fallback JSON-estructurado para perfil Eco 0.5B).
- **Tareas clave:** Definir esquemas de herramientas tipadas (incluyendo validación estricta de fechas y búsqueda previa antes de editar actividades); implementar flujo de preparación y confirmación atómica (`ConfirmAssistantOpUseCase`); conectar el cuadro de respuesta/consulta rápida de las notificaciones locales con `context_ref`; diseñar burbujas conversacionales y tarjetas de confirmación interactivas en QML; soportar contexto de adjuntos/imágenes/transcripciones (declarando video fuera de alcance); probar los flujos conversacionales de consulta, registro/edición/cierre de actividades y recordatorios.
- **Dependencias:** Fases 4, 5 y 6 (para consultar y operar sobre los cuatro módulos).
- **Orden:** 8.º.
- **Entregables:** AssisGo funcional con historial persistente, control de costos, soporte de CRUD guiado de actividades/eventos, respuesta contextual desde recordatorios y auditoría completa de operaciones.
- **Criterios de aceptación:** Las consultas de pendientes, horarios, detalles y planes de desarrollo responden con datos reales actuales de BD (invocando `get_current_datetime` ante fechas relativas y sin inventar datos vacíos); al consultar desde una notificación/recordatorio, el historial visible solo muestra el mensaje del usuario pero AssisGo responde contextualizado sobre la entidad correspondiente vía `context_ref`; ninguna herramienta accede directo a SQLite; toda mutación (registrar/editar/finalizar actividad, crear/editar/eliminar recordatorio, reorganizar plan) muestra tarjeta preview con `state_fingerprint` y TTL, no altera datos si se pulsa Cancelar y **bloquea la ejecución (`EXPIRED_STALE`)** si los datos subyacentes cambiaron antes de confirmar.
- **Riesgos:** Alucinación de parámetros en tool-calling (mitigado con validación estricta Pydantic en cada herramienta y tarjeta de confirmación obligatoria); consumo excesivo de contexto.
- **Complejidad:** Media-Alta.

### Fase 8 — Consolidación, QA integral, seguridad y distribución instalable *(Post-MVP v1.4)*
- **Objetivo:** Asegurar calidad de producción, rendimiento, endurecimiento de seguridad, sistema de auto-actualización desde GitHub Releases y distribución instalable en Windows con experiencia visual propia de NEXORA (con guía reproducible para macOS/Linux).
- **Alcance:**
  - Pruebas integrales de aceptación, rendimiento, estrés y recuperación ante fallos; auditoría de seguridad y privacidad; empaquetado con PyInstaller (`onedir`) excluyendo `PySide6_WebEngine` + instalador Windows Inno Setup (ejecutable en modo silencioso `/VERYSILENT` detrás de la UI propia de NEXORA); paquete de cumplimiento LGPLv3 y licencias de terceros; documentación final de usuario y mantenimiento.
  - **Auto-actualización desde GitHub Releases (`GET https://api.github.com/repos/JDavid374/NEXORA/releases/latest`):**
    - Comparación de versión instalada (`nexora.__version__`) contra `tag_name` del último Release público, descargando `NEXORA-Setup.exe` y verificando su integridad `SHA-256` contra `SHA256SUMS.txt`.
    - En `nexora_config.json`, sección `updates`: únicamente `auto_check_enabled: true` (switch visible en *Configuración*), mientras que `check_interval_days: 7`, `last_check_utc` y `skipped_version` son **campos internos no editables desde la UI**.
    - Comprobación en el arranque (durante el Splash, con timeout corto de 2.5–3 s para no bloquear nunca el inicio offline), revisión periódica cada **7 días** y botón manual **"Buscar actualizaciones"** en *Configuración*. Si existe nueva versión en el arranque, se pausa la carga de la ventana principal y se ofrece actualizar antes de iniciar la app.
  - **UI propia compartida para Instalador y Updater (`NEXORA-Updater.exe` / wrapper de instalación):**
    - Diseño moderno dividido en dos paneles con **separador diagonal** (de abajo hacia arriba): logotipo e identidad de NEXORA a la izquierda, **carrusel en bucle de capturas de la app** con frases descriptivas por módulo (Horario, Calendario, Tasks, Intelligence) a la derecha, y **barra de progreso** en la franja inferior.
    - Lectura automática del tema configurado (o del tema del sistema Windows `AppsUseLightTheme` en la primera instalación) antes de cargar la ventana, cargando colores e imágenes desde carpetas separadas (`light/` y `dark/`).
    - Cierre limpio de `NEXORA.exe` antes de aplicar el parche silencioso y relanzamiento automático al finalizar, conservando 100% intactos `nexora_config.json`, `nexora.db` y credenciales de `keyring`.
- **Tareas clave:** Ejecutar perfilado de arranque y memoria; crear `NEXORA.spec`, script Inno Setup y la UI compartida Instalador/Updater; implementar servicio de verificación y descarga `SHA-256` desde GitHub Releases; probar instalación limpia y actualización v1.4→v1.4.1 en máquina Windows limpia; completar checklist Definition of Done.
- **Dependencias:** Fases 0 a 7.
- **Orden:** 9.º (cierre de release).
- **Entregables:** Instalador Windows (`NEXORA-Setup.exe`) + `NEXORA-Updater.exe` con UI carrusel claro/oscuro, `SHA256SUMS.txt`, reporte de pruebas y cobertura, manifiesto de licencias y documentación operativa.
- **Criterios de aceptación:** Instalación y ejecución exitosas en Windows sin Python preinstalado; detección de nueva versión contra GitHub Releases con verificación `SHA-256`; actualización conservando 100% de `nexora_config.json`, `nexora.db` y credenciales de `keyring`; arranque < 2.5 s (sin bloqueo offline); cero fallos críticos/altos abiertos.
- **Riesgos:** Plugins faltantes de Qt Quick/QML o fuentes omitidas en el bundle; falsos positivos de antivirus Windows Defender en ejecutables sin firma digital comercial (mitigado documentando proceso y build reproducible).
- **Complejidad:** Media.

---

## 4.18. Estrategia de pruebas

Se adopta una pirámide de pruebas automatizadas sobre **`pytest==9.2.0`**, **`pytest-qt==4.5.0`**, **`pytest-cov==7.1.0`**, **`respx==0.23.1`** y **`freezegun==1.5.5`**:

| Nivel de prueba | Ubicación | Foco y verificaciones obligatorias | Meta de cobertura / criterio |
|---|---|---|---|
| **1. Unitarias** | `tests/unit/` | Reglas de `Domain` (`TimeRange`, `OverlapRules`, `AvailabilityEngine`, `MarginCalculator`, `LoadBalancer`, máquina de estados Tasks, reglas `UPC08/UPC09`), normalizadores de aulas/docentes, scoring de `HistoricalMatcherService`, validación/migración/recuperación de `nexora_config.json`. | **≥ 85%** en `domain/` y `application/`; ejecución < 10 s. |
| **2. Integración y *Golden Master* PDF** | `tests/integration/` | **Suite obligatoria sobre los 4 PDF reales** (`2025-2`, `2026-1`, `2026-2`, `2027-1`): valida conteo exacto de asignaturas (29 en `2027-1`), costura *cross-page* (`MT301B`, `SS301`, `SS407`, `UPC01`, `MT403`, `FC407`), co-docencia (`SS105 G02`, `SS303 G04`), grupos duplicados por sede (`11-BANCO`/`11-PLATO`), inferencia histórica de `UPC08` y `UPC09`. Además: repositorios SQLite WAL, migraciones Alembic up/down, HiGHS MILP sobre oferta `2027-1` y generación PDF ReportLab verificando texto extraíble y páginas > 0. | 100% de los 4 PDF parseados sin errores fatales; 0 regresiones en snapshots *golden*. |
| **3. Funcionales (End-to-End de casos de uso)** | `tests/functional/` | Flujos completos: importar 4 PDF -> re-importar con reconciliación multi-etapa -> comparar histórico -> generar horario con `UPC08+UPC09` (incluyendo casos `OPTIMAL`, `TIME_LIMIT + incumbente factible` con *gap*, e `INFEASIBLE` parcial) -> editar y guardar versión -> importar `.ics` offline y probar excepciones de recurrencia -> crear actividad con adjuntos -> generar plan -> registrar tiempo y completar Jornada 1 -> reorganizar plan (verificar preservación de Jornada 1, tiempo y versiones) -> exportar PDF; flujos Sync con puertos/transporte mockeados (`unittest.mock` / `respx` para `httpx`: `event.id` determinista base32hex, recuperación ante timeout/`uncertain_network` y HTTP `409`, multi-calendario, conflictos `etag`, backoff 429/500, refresh 401); flujos AssisGo con `AIProviderPort` mockeado (lectura libre + bloqueo de escritura hasta confirmación + rechazo `EXPIRED_STALE` cuando cambian los datos). | Todos los 13 flujos de la sección 4.15 cubiertos. |
| **4. UI y Visuales (`pytest-qt`)** | `tests/ui/` | Carga sin errores QML de `Main.qml` y todas las páginas; prueba automatizada de cambio en caliente **Sistema → Claro → Oscuro → Sistema** y verificación de persistencia en `nexora_config.json` al reinstanciar `AppContainer`; verificación de `reduced_motion = true` (duraciones = 0 ms); bindings de ViewModels y modelos `QAbstractListModel`. Inspección visual manual guiada en `1280×720`, `1440×900` y HiDPI `150%`. | 0 warnings/errors críticos en consola QML; persistencia de tema verificada. |
| **5. Aceptación** | `tests/acceptance/` | Escenarios de usuario real por cada hito (MVP v1.0, v1.1, v1.2, v1.3, v1.4) validando criterios de aceptación de la sección 4.17. | 100% de criterios de fase cumplidos antes de pasar a la siguiente. |
| **6. Rendimiento (Benchmarks)** | `tests/integration/perf/` | Benchmarks automatizados sobre escenarios representativos: parseo de 20 páginas (`2026-2`, meta ≤ 3 s); suite de benchmarks HiGHS MILP (4–6 materias, 8–10 materias densas con `UPC01`/`SS407`, escenario `UPC08+UPC09`, registrando latencias, `termination_status`, `has_incumbent_solution` y `mip_relative_gap` bajo `time_limit=5 s`); consulta de disponibilidad de 30 días con recurrencias y excepciones (< 100 ms); renderizado ReportLab de plan de 10 jornadas (< 1 s). | Umbrales RNF-01 y RNF-02 verificados empíricamente. |
| **7. Recuperación ante fallos** | `tests/integration/recovery/` | `nexora_config.json` truncado/corrupto; corte simulado durante guardado atómico; respaldo SQLite WAL con conexiones abiertas vía `Connection.backup()` + `PRAGMA integrity_check`; migración Alembic deliberadamente fallida verificando rollback y restauración automática intacta; caída de red en Sync e IA; cuota agotada de tokens; operación AssisGo con estado obsoleto (`EXPIRED_STALE`). | Cero pérdida de datos del usuario; recuperación limpia garantizada. |

---

## 4.19. Seguridad y privacidad

| Superficie de riesgo | Controles obligatorios en NEXORA |
|---|---|
| **Secretos, tokens OAuth y claves API** | Almacenamiento **exclusivo** en **`keyring`** del SO (Windows Credential Manager / macOS Keychain / Linux SecretService). Nunca escritos en `nexora_config.json`, SQLite, variables de entorno exportadas ni logs. |
| **Privacidad frente a APIs de IA** | Envío mínimo de datos (*data minimization*): jamás se suben PDFs completos de horarios ni cédulas de docentes a APIs externas de IA; solo se envía el contexto estrictamente necesario (título/objetivos de tarea o resumen horario anonimizado). El usuario puede operar 100% offline o con Ollama local sin que ningún dato salga de su equipo. |
| **Protección de archivos locales, PDFs y adjuntos** | Validación de tamaño máximo y magic bytes (`%PDF-`) antes de procesar PDFs; copia gestionada de adjuntos de Tasks en `%LOCALAPPDATA%\NEXORA\attachments\<actividad_id>\` con hash `sha256`, verificación de tamaño/extensión, sanitización de nombres contra *path traversal* (`..`, caracteres reservados Windows) e inclusión en el respaldo local `.zip`. |
| **Google Calendar (OAuth 2.0 — cliente público)** | Clasificación explícita como **cliente público de escritorio** (RFC 8252): `client_secret.json` se trata como configuración pública del cliente OAuth (no como secreto confidencial). La seguridad real se garantiza mediante **PKCE obligatorio (`S256`)**, validación estricta de `state` anti-CSRF en loopback `127.0.0.1`, scopes mínimos, almacenamiento exclusivo de `access_token` y `refresh_token` en **`keyring`** del SO y revocación explícita al desconectar. |
| **Seguridad de AssisGo** | Principio de menor privilegio: el LLM no ejecuta SQL ni código arbitrario; solo invoca funciones pre-registradas en `AssisGoToolRegistry` con validación Pydantic de parámetros. Toda mutación requiere confirmación explícita del usuario en tarjeta UI. Protección básica contra *prompt injection* delimitando datos externos (como nombres de eventos de calendarios externos o texto de PDFs) como datos no confiables dentro del prompt. |
| **Logs y diagnósticos** | Filtro obligatorio de redacción (`SecretRedactingFilter`) en `logger_config.py` que enmascara patrones tipo `Bearer ...`, `sk-...`, `AIza...`, `access_token`, `refresh_token` y valores de credenciales/configuración OAuth antes de escribir en archivos rotativos locales. |
| **Control de datos del usuario** | En *Configuración → Datos*: visualización de rutas reales de configuración, BD y adjuntos; respaldo consistente vía `sqlite3.Connection.backup()` empaquetado junto a `attachments/` y `nexora_config.json` en `.zip` (sin secretos); borrado selectivo de documentos/historial y restablecimiento controlado con doble confirmación. |

---

## 4.20. Distribución y empaquetado

### 4.20.1. Evaluación de herramientas de despliegue para PySide6 + Qt Quick/QML

| Herramienta | Compatibilidad PySide6 6.12 + QML | Cumplimiento LGPLv3 (PySide6) | Licenciamiento de la herramienta | Veredicto |
|---|---|---|---|---|
| **PyInstaller (`6.22.3`) en modo `onedir` + Inno Setup** | Muy madura; excelente control mediante archivo `.spec` de archivos `.qml`, `qmldir`, fuentes, SVGs/PNGs, migraciones Alembic y binarios de `highspy`/`pypdfium2`. | **Óptimo:** mantiene las DLLs de Qt (`Qt6Core.dll`, `Qt6Quick.dll`, etc.) dinámicamente enlazadas y reemplazables en carpeta. | GPLv2 con **excepción de bootloader** (permite distribuir aplicaciones cerradas). | **RECOMENDADA (Windows v1.x)** |
| **`pyside6-deploy` (herramienta oficial Qt, basada en Nuitka)** | Integración oficial con proyectos Qt/QML y despliegue automatizado. | Válido si se compila en modo standalone con DLLs Qt dinámicas (no enlace estático). | Atención: `Nuitka==4.4.1` figura bajo licencia **AGPL-3.0** en PyPI (y compilación C++ añade tiempos largos de build y dependencia MSVC/MinGW); requiere revisión legal adicional si se comercializa código cerrado con plugins propietarios. | Alternativa secundaria a evaluar en Fase 8 |
| **cx_Freeze (`8.7.4`)** | Soportada (`py:<3.16`), aunque requiere más configuración manual para plugins QML y `highspy` que PyInstaller. | Bueno (enlace dinámico). | PSF-2.0. | Alternativa de respaldo |

### 4.20.2. Estrategia Windows (plataforma inicial) y preservación de datos en actualizaciones

1. **Empaquetado `onedir` (no `onefile`):** El modo `onedir` elimina el retardo de descompresión en `%TEMP%` (mejora arranque en frío ~1.5–2 s), reduce falsos positivos de antivirus y garantiza cumplimiento natural de **LGPLv3**.
2. **Optimización de tamaño del bundle:** Excluir explícitamente del `.spec` de PyInstaller los módulos no usados de Qt —especialmente **`PySide6.QtWebEngineCore` / `QtWebEngineWidgets` / `QtWebEngineQuick` (~180 MB)**, `Qt3D`, `QtMultimedia` si no se usa y `QtDesigner`— manteniendo solo `QtCore`, `QtGui`, `QtQml`, `QtQuick`, `QtQuickControls2`, `QtQuickLayouts`, `QtSvg`, `QtNetwork` y plugins de plataforma (`qwindows.dll`, estilos, formatos de imagen SVG/PNG).
3. **Recursos incluidos obligatoriamente en el bundle:** Carpeta completa `presentation/qml/` (incluyendo todos los `qmldir`), `resources/fonts/` (`.ttf`), `resources/icons/` (`.svg`), `resources/branding/` (`nexora.png`, `Logotipo NEXORA.png` y SVG opcional), carpeta `infrastructure/persistence/migrations/` + `alembic.ini`, datos de `tzdata` y binarios nativos de `highspy` y `pypdfium2`, además de `THIRD_PARTY_LICENSES.txt` y copia de **LGPL-3.0**.
4. **Instalador Windows (`Inno Setup`):**
   - Instala binarios por usuario en `%LOCALAPPDATA%\Programs\NEXORA\` (sin requerir privilegios de administrador) o global en `Program Files\NEXORA\`.
   - **Garantía de preservación en actualizaciones:** Dado que `nexora_config.json` reside en `%APPDATA%\NEXORA\` y `nexora.db` en `%LOCALAPPDATA%\NEXORA\data\`, el instalador **nunca toca ni sobrescribe** esos directorios durante una actualización. Al desinstalar, ofrece una casilla desmarcada por defecto (*"Conservar mis configuraciones y datos académicos"*).
5. **Viabilidad multiplataforma posterior (macOS y Linux):**
   - **macOS:** Build nativo en macOS (Apple Silicon / Intel) con PyInstaller `.app` + empaquetado `.dmg` (notarización Apple si hay distribución pública); rutas automáticas vía `platformdirs` en `~/Library/Application Support/NEXORA/`.
   - **Linux:** Empaquetado en **AppImage** o **Flatpak** (con portal de keyring/SecretService); rutas automáticas en `~/.config/NEXORA/` y `~/.local/share/NEXORA/`.

---

## 4.21. Registro de riesgos y decisiones pendientes

### 4.21.1. Matriz de riesgos técnicos y de proyecto

| Riesgo | Impacto | Probabilidad | Consecuencia | Prevención | Alternativa / Plan B |
|---|---|---|---|---|---|
| **R1. Incompatibilidad puntual de futuras dependencias con Python 3.15** | Medio | Media | Algún paquete de terceros nuevo o transitorio podría retrasar su wheel `cp315`. | Todas las librerías actuales de `requirements.txt` ya fueron verificadas con wheels nativos `cp315` / `abi3` / `py3`; congelar versiones con `pip-tools` (`requirements.lock`) y validar en `.venv` limpio antes de agregar paquetes nuevos. | Mantener arquitectura por puertos (`ScheduleSolverPort`, `OcrPort`) que permite cambiar de adaptador (ej. `pulp`/`z3-solver` o bajar a 3.14) sin tocar el dominio. |
| **R2. Cambios futuros en plantilla PDF de Academusoft** | Alto | Media | Pérdida parcial de sesiones o mala asignación de días al importar nuevos periodos. | Calibración dinámica por coordenadas (sin píxeles fijos), auditoría visual de cobertura y suite *golden* con los 4 PDF reales. | Editor manual de corrección post-importación + adaptador versionado por plantilla PDF. |
| **R3. Docentes históricos rotan entre semestres** | Medio | Alta | El usuario podría confiar erróneamente en una sugerencia y matricular un profesor distinto. | Jamás mostrar inferencias como confirmadas; etiqueta explícita de confianza + periodo de origen + estado `Conflictiva` cuando haya rotación; re-importación incremental apenas publiquen docentes reales. | Permitir actualización rápida en lote de docentes cuando se re-importe el PDF final de 2027-1. |
| **R4. Bloqueo del hilo UI en QML durante PDF / HiGHS / red** | Alto | Media | Interfaz congelada, animaciones cortadas y mala percepción de calidad. | Prohibición estricta de I/O pesado en hilo GUI; `QThreadPool` obligatorio en `BaseViewModel` y cancelación cooperativa. | Limitar tiempo del solver (`time_limit=5.0`) y paginar vistas densas con `ListView` virtualizado. |
| **R5. Duplicación o pérdida de eventos en Google Calendar** | Alto | Media | Calendario del usuario contaminado o pérdida de recordatorios de clases/entregas ante timeouts o reintentos. | Idempotencia reforzada con `event.id` determinista base32hex + `EventoExterno(conexion_id, external_calendar_id, external_event_id)` + recuperación ante HTTP `409`/`uncertain_network` + `extendedProperties.private.nexora_uid` + `etag` + calendario dedicado «NEXORA» recomendado. | Botón de «Reconciliar/Limpiar eventos gestionados por NEXORA» + exportación `.ics` offline de respaldo. |
| **R6. Falsos positivos de antivirus o peso excesivo del paquete Windows** | Medio | Media-Alta | Desconfianza al instalar o instalador > 350 MB. | Modo `onedir`, exclusión de `PySide6_WebEngine`, pruebas en VM Windows limpia y documentación clara de hashes SHA-256. | Evaluar firma de código digital si el proyecto avanza a distribución pública. |
| **R7. Alucinaciones o costos inesperados en IA / AssisGo** | Medio | Media | Planes incoherentes o facturas indeseadas de API. | Separación total IA vs. determinista, validación Pydantic, `TokenBudgetGuard` con tope mensual, confirmación obligatoria en escrituras y soporte de Ollama local gratuito. | Desactivar IA y operar 100% con plantillas SIGA y motor determinista. |
| **R8. Incumplimiento involuntario de LGPLv3 en distribución futura** | Alto | Baja (con prevención) | Bloqueo legal si se decide publicar/comercializar NEXORA en el futuro. | Enlace dinámico de DLLs Qt (`onedir`), descartar `PyMuPDF` (AGPL) y `Nuitka` (AGPL) para builds cerrados, incluir `THIRD_PARTY_LICENSES.txt` + LGPL-3.0. | Mantener licencias de cada nueva librería auditadas antes de añadirla a `requirements.txt`. |

### 4.21.2. Separación explícita: Hechos verificados, Supuestos y Decisiones pendientes

- **Hechos verificados empíricamente:**
  - El repositorio `d:\Proyectos\NEXORA` contiene únicamente las dos imágenes de marca (`nexora.png` y `Logotipo NEXORA.png`) y la copia del plan, sin código generado; la máquina local dispone actualmente de `Python 3.15.0` (CPython estándar 64-bit, `gil_enabled: True`), y **`Python 3.15.2`** (publicado el 25-10-2026) está disponible en `python.org` como versión de mantenimiento estable recomendada para el entorno definitivo.
  - Mediante tres ejecuciones separadas con **código de salida `0`** de `pip install --dry-run --ignore-installed --only-binary=:all: --disable-pip-version-check` sobre CPython 3.15 estándar Windows x64 (`gil_enabled: True`), resolvieron sin conflictos: `requirements.txt` (71 paquetes), `requirements-dev.txt` (100 paquetes) y `requirements-ocr.txt` (3 paquetes), con **0 wheels `cp315t`** y **0 compilaciones desde `sdist`**, verificando además los nombres exactos de wheels publicados en PyPI (incluidas distribuciones duales como `SQLAlchemy==2.1.10` y `mypy==2.4.1`, wheels `abi3` como `PySide6==6.12.1` y `cryptography==51.0.1`, y wheels de plataforma `py3-none-win_amd64` como `pypdfium2==5.15.2`, `ruff==0.17.6` y `pyinstaller==6.22.3`).
  - Los 4 PDF reales de Academusoft (`2025-2`, `2026-1`, `2026-2`, `2027-1`) presentan cortes de tarjetas entre páginas, encabezados de día no repetidos, co-docencia en `2026-2`, docentes ausentes en el listado superior, números de grupo duplicados por sede, vigencias heterogéneas en `2026-1` y pérdida de etiquetas de deporte/Bellas Artes en `UPC08`/`UPC09` de `2027-1`.
- **Aspectos aún no verificados empíricamente (se validan obligatoriamente en Gate 0.1 y fases respectivas):**
  - Instalación real en un `.venv` limpio sobre **`Python 3.15.2`** estándar (64-bit, GIL habilitado) y ejecución completa de **Gate 0.1** (`pip check`, importaciones reales, carga mínima de `QGuiApplication`/`QQmlApplicationEngine`, mini-problema MILP en `highspy`, lectura de PDF con `pdfplumber`, carga/renderizado con `pypdfium2`, y verificación de SQLite WAL + `Connection.backup()` + SQLAlchemy + Alembic).
  - Benchmarks reales de latencia y comportamiento de `ScheduleSolveOutcome` en HiGHS MILP sobre el modelo completo con la oferta `2027-1` y escenarios de 10 asignaturas (se medirán en Fase 2).
  - Flujo OAuth 2.0 cliente público real contra Google Calendar API (incluyendo prueba real de `event.id` determinista base32hex y manejo de HTTP `409`) y pruebas en vivo contra proveedores de IA (se ejecutarán en Fases 5 y 6).
- **Supuestos documentados:**
  - Un único perfil local de estudiante por usuario del sistema operativo (con múltiples periodos académicos en la misma base de datos).
  - Uso inicial personal/académico cerrado con higiene legal preparada para eventual distribución futura.
  - Las notificaciones en teléfono móvil dependen inicialmente de Google Calendar y sus recordatorios (5 min por defecto); la ejecución en segundo plano / *system tray* con notificaciones nativas propias de la app queda diferida a una etapa futura tras evaluar el rendimiento en ejecución.
- **Decisiones pendientes / diferidas (no bloquean el inicio de Fase 0):**
  1. **Formato final del logotipo (`PNG` vs `SVG`):** Al iniciar Fase 0 se moverán `nexora.png` y `Logotipo NEXORA.png` a `src/nexora/resources/branding/` (pueden usarse directamente en QML con `mipmap: true` + `smooth: true` y en ReportLab; vectorizar a SVG es opcional y recomendable solo si se nota pixelación en pantallas 4K).
  2. **Notificaciones nativas propias en segundo plano (*system tray*):** Evaluar su incorporación en una evolución futura (post-v1.4) una vez comprobado el consumo de RAM/CPU de la app en ejecución.
  3. **Verificación OAuth pública de Google y firma digital de instalador:** Solo aplicarán si en el futuro se decide distribuir NEXORA públicamente fuera del uso personal/académico.

---

## 4.22. Criterios de finalización (Definition of Done)

NEXORA se considerará terminado en sus hitos respectivos cuando cumpla verificablemente todas las condiciones siguientes:

### Hito A — Finalización de MVP v1.0 (Fases 0 a 4)
- [ ] **Entorno y dependencias:** Gate 0.1 completo superado con código `0` en `.venv` limpio sobre **`Python 3.15.2` estándar** (64-bit, GIL): instalación binaria, `pip check`, importaciones principales, carga QML mínima, prueba real de `highspy`, lectura con `pdfplumber`, carga básica con `pypdfium2` y verificación de SQLite/SQLAlchemy/Alembic; todas las dependencias directas fijadas con `==` incluyendo `PySide6==6.12.1` y `highspy==1.16.1`.
- [ ] **Arquitectura y limpieza:** Capas `presentation`, `application`, `domain` e `infrastructure` respetadas; `domain` sin dependencias de `PySide6` ni SQL; respaldo SQLite WAL consistente vía `Connection.backup()` + `PRAGMA integrity_check` + rollback de migraciones; `ruff` y `mypy` sin errores.
- [ ] **Configuración y temas:** `nexora_config.json` en ruta `platformdirs`, escritura atómica, recuperación ante corrupción y persistencia verificada de los modos **Sistema**, **Claro** y **Oscuro** entre reinicios sin parpadeo inicial.
- [ ] **Interfaz y animaciones:** Navegación completa en Qt Quick/QML con identidad NEXORA (colores, tipografías Space Grotesk/Inter/JetBrains Mono), animaciones suaves conformes al estándar y soporte de `reduced_motion`.
- [ ] **Planner y los 4 PDF reales (100% offline en MVP):** Los 4 PDF (`2025-2`, `2026-1`, `2026-2`, `2027-1`) importan al 100% con trazabilidad y reconciliación multi-etapa ante re-importaciones; comparación histórica multifactorial (incluyendo `UPC08`/`UPC09`); generación HiGHS MILP sin cruces reportando `ScheduleSolveOutcome` completo (nunca presentando parciales ni resultados `TIME_LIMIT` sin prueba como óptimos), agrupación preferente `UPC08+UPC09`, edición versionada y calendario unificado con excepciones de recurrencia, `.ics` manual opcional y control de carga diaria sin dependencias de red.
- [ ] **Tasks y exportación PDF:** Registro SIGA con adjuntos locales gestionados y validados, separación estricta de `fecha_entrega` / `margen_seguridad_dias` / `fecha_meta_planificacion`, planes versionados, vistas Lista/Kanban, confirmación obligatoria al finalizar, replanificación determinista preservando jornadas completadas, registros de tiempo y versiones previas, y PDF exportado profesionalmente con ReportLab distinguiendo versiones.
- [ ] **Calidad MVP:** Suite de pruebas unitarias, *golden* PDF, integración y `pytest-qt` en verde con cobertura ≥ 85% en `domain/` y `application/`.

### Hito B — Finalización del Producto Integral (Fases 5 a 8)
- [ ] **Intelligence:** Recomendaciones deterministas, productividad, simulador *what-if* aislado y arquitectura IA de 3 modos mutuamente excluyentes (Determinista, Sidecar Local 1-Clic con perfiles de RAM `auto`/`eco`/`standard` y auto-apagado, y Nube estilo Make.com con verificación 0-tokens), opt-in en Tasks, aviso de consumo reiniciable y compatibilidad segura con `--dev-ephemeral`.
- [ ] **Sync:** OAuth 2.0 PKCE cliente público operativo con tokens exclusivamente en `keyring`, sincronización Google Calendar con idempotencia reforzada (`event.id` determinista base32hex + `(conexion_id, external_calendar_id, external_event_id)` + recuperación ante HTTP `409`/`uncertain_network`), recordatorios de 5 min por defecto, integración de eventos externos en disponibilidad, gestión de conflictos, reintentos y soporte `.ics`.
- [ ] **AssisGo:** Asistente transversal operativo en drawer y en Intelligence (con estado guiado si la IA está desactivada), tool-calling (`--jinja` en local / OpenAI-compatible en nube) y streaming SSE, lecturas inmediatas, confirmación explícita en tarjeta preview con protección *anti-stale* (`state_fingerprint` + TTL) para toda escritura y 100% de acciones canalizadas vía casos de uso de `Application`.
- [ ] **Seguridad y distribución:** Cero secretos en texto plano (Zero-Leak en config, logs y URLs); instalador Windows `onedir` + Inno Setup probado en equipo limpio (sin embeber modelos GGUF), con actualización verificada sin sobrescribir `nexora_config.json`, `nexora.db` ni `%LOCALAPPDATA%\NEXORA\ai_models\` y manifiesto LGPLv3 incluido.

---

## 4.23. Recomendación final

Para ejecutar el desarrollo de **NEXORA** con control técnico, cero improvisación y entregas tempranas de alto valor, la hoja de ruta definitiva recomendada es:

1. **Arquitectura definitiva:** Monolito modular de escritorio en 4 capas (`Presentation`, `Application`, `Domain`, `Infrastructure`), POO estricta, **MVVM** en Python/QML, **Repository + Unit of Work** sobre SQLite WAL, **EventBus** interno e inyección de dependencias explícita en `bootstrap.py`.
2. **Pila tecnológica definitiva:** **`Python 3.15.2` estándar (64-bit, GIL habilitado)** · **`PySide6==6.12.1` + Qt Quick/QML** · **SQLite WAL (`Connection.backup()`) + SQLAlchemy 2.1.10 + Alembic 1.20.1** · **Pydantic 2.14.4 + platformdirs 4.14.9 + keyring 25.7.0** · **pdfplumber 0.11.11 + pypdfium2 5.15.2 + RapidFuzz 3.14.7 (+ pytesseract 0.3.13 opcional)** · **HiGHS MILP (`highspy==1.16.1`, MIT)** · **ReportLab 5.1.3** · **google-api-python-client 2.203.0 + icalendar 7.3.2** · **openai 3.65.0 + google-genai 3.7.0** · **PyInstaller 6.22.3 (`onedir`) + Inno Setup**.
3. **Estructura física y configuración:** Separación estricta entre código fuente (`src/nexora/`), pruebas estratificadas (`tests/`), preferencias de usuario (`%APPDATA%\NEXORA\nexora_config.json`), datos transaccionales y adjuntos (`%LOCALAPPDATA%\NEXORA\data\nexora.db` y `attachments\`) y secretos (`keyring` del SO).
4. **Orden de desarrollo y corte MVP:**
   - **Primero (MVP v1.0 — Fases 0 a 4, 100% offline):** Fundamentos/Gate 0.1/UI/Temas/Config/WAL Backup → Procesador 2D de los 4 PDF reales + Reconciliación multi-etapa + Comparación Histórica → Generador HiGHS MILP (`ScheduleSolveOutcome` desacoplado) + Editor → Calendario con excepciones + `.ics` manual + Carga Diaria → Tasks SIGA + Adjuntos + Replanificación preservando tiempo y progreso + Exportación PDF.
   - **Segundo (Post-MVP — Fases 5 a 8):** Intelligence + IA desacoplada (v1.1) → Sync Google Calendar cliente público PKCE + `event.id` determinista (v1.2) → NEXORA AssisGo con confirmación *anti-stale* (v1.3) → Consolidación QA, seguridad e instalador Windows (v1.4).
5. **Evolución futura (v2.0+):** Notificaciones nativas propias con ejecución en segundo plano / *system tray* (una vez validado el rendimiento real), sincronización bidireccional completa con `syncToken` en Google Calendar, soporte para Outlook/CalDAV, adaptadores para otros sistemas académicos además de Academusoft, paquetes nativos para macOS y Linux, y eventual publicación con firma digital y Client ID OAuth verificado.
6. **Primer paso accionable al aprobar este plan:** Actualizar el intérprete local a **`Python 3.15.2` estándar (64-bit, GIL habilitado)**, crear `.venv` y ejecutar el **Gate 0.1 completo** (`pip install --only-binary=:all:`, `pip check`, importaciones, QML mínimo, `highspy`, `pdfplumber`, `pypdfium2` y SQLite/SQLAlchemy/Alembic), mover `nexora.png` y `Logotipo NEXORA.png` a `src/nexora/resources/branding/` e iniciar la **Fase 0**.
