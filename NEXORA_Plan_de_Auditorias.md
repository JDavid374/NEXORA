# NEXORA --- Plan de auditorías de implementación

**Documento de referencia:** puntos de control y reglas de auditoría
para el desarrollo de NEXORA.\
**Propósito:** reducir las interrupciones durante la implementación sin
perder control técnico ni acumular errores entre fases.

------------------------------------------------------------------------

## 1. Cuadro de auditorías

El desarrollo se organizará en **seis auditorías estratégicas**. Entre
auditorías, Antigravity podrá implementar las fases consecutivas
indicadas, siempre que las pruebas continuas no revelen problemas
bloqueantes.

  ------------------------------------------------------------------------
  Punto de control  Fases incluidas   Alcance de la      Resultado
                                      auditoría          esperado
  ----------------- ----------------- ------------------ -----------------
  **Auditoría 1**   **Fase 0**        Fundamentos,       Base técnica
                                      arquitectura,      estable y
                                      estructura del     preparada para
                                      proyecto,          construir los
                                      configuración,     módulos.
                                      temas, SQLite,     
                                      Alembic, QML y     
                                      herramientas de    
                                      desarrollo.        

  **Auditoría 2**   **Fases 1 y 2**   Procesamiento de   Planner capaz de
                                      los PDF de         recorrer el flujo
                                      Academusoft,       desde la
                                      comparación        importación
                                      histórica,         académica hasta
                                      optimización MILP, la generación y
                                      generación de      edición de
                                      horarios, edición  horarios.
                                      y versionado.      

  **Auditoría 3**   **Fases 3 y 4**   Calendario         MVP v1.0
                                      unificado,         integrado y
                                      disponibilidad,    funcional
                                      control de carga,  completamente
                                      Tasks, planes de   offline.
                                      desarrollo,        
                                      replanificación y  
                                      exportación PDF.   

  **Auditoría 4**   **Fases 5 y 6**   Intelligence,      Módulos
                                      recomendaciones,   Intelligence y
                                      simulaciones,      Sync integrados
                                      integración IA,    con el núcleo
                                      Sync, Google       existente.
                                      Calendar, OAuth,   
                                      sincronización e   
                                      ICS.               

  **Auditoría 5**   **Fase 7**        NEXORA AssisGo,    Asistente
                                      herramientas       transversal
                                      tipadas,           seguro y
                                      historial,         conectado con los
                                      streaming,         módulos de
                                      confirmaciones y   NEXORA.
                                      protección contra  
                                      operaciones        
                                      obsoletas.         

  **Auditoría 6**   **Fase 8**        QA integral,       Producto
                                      rendimiento,       consolidado y
                                      seguridad,         preparado para su
                                      recuperación ante  distribución.
                                      fallos,            
                                      empaquetado,       
                                      instalador y       
                                      actualización.     
  ------------------------------------------------------------------------

### Secuencia general

1.  Fase 0 → **Auditoría 1**
2.  Fases 1 y 2 → **Auditoría 2**
3.  Fases 3 y 4 → **Auditoría 3 --- Hito MVP v1.0**
4.  Fases 5 y 6 → **Auditoría 4**
5.  Fase 7 → **Auditoría 5**
6.  Fase 8 → **Auditoría 6 --- Cierre v1.4**

**Importante:** agrupar fases para la auditoría no elimina las pruebas
durante la implementación. Cada fase debe mantener sus propias pruebas y
verificaciones técnicas.

------------------------------------------------------------------------

## 2. Las cinco reglas obligatorias

Estas reglas se aplican durante todas las fases y son obligatorias para
Antigravity.

### Regla 1 --- Pruebas continuas

Antigravity debe ejecutar las pruebas unitarias, de integración y los
linters correspondientes mientras implementa cada fase. No debe aplazar
todas las verificaciones hasta el punto de auditoría.

### Regla 2 --- No avanzar ante errores bloqueantes

Si una fase presenta fallos que comprometen la siguiente, debe
corregirlos antes de continuar. No se debe construir sobre componentes
inestables ni sobre errores conocidos que afecten la arquitectura, los
datos o los flujos principales.

### Regla 3 --- Auditoría basada en evidencias

En cada punto de control debe entregar evidencias verificables, como:

-   Archivos creados y modificados.
-   Resultados de las pruebas ejecutadas.
-   Cobertura obtenida y áreas no cubiertas.
-   Errores encontrados y su resolución.
-   Criterios de aceptación cumplidos y pendientes.
-   Limitaciones conocidas y decisiones técnicas relevantes.

No basta con afirmar que una fase está terminada: debe demostrarlo.

### Regla 4 --- No completar artificialmente

Una fase no se considera terminada solo porque existan sus archivos,
clases, interfaces o pantallas. Sus funcionalidades deben estar
implementadas, conectadas y cumplir los criterios de aceptación
definidos en el Plan Maestro.

### Regla 5 --- No acumular deuda técnica

Los problemas detectados durante una auditoría deben corregirse antes de
autorizar el siguiente bloque de implementación. Toda desviación
aceptada debe quedar documentada, justificada y acompañada de un plan de
resolución cuando corresponda.

------------------------------------------------------------------------

## 3. Criterio especial para aprobar el MVP v1.0

La **Auditoría 3**, al finalizar las Fases 3 y 4, es el primer gran hito
funcional de NEXORA.

Antes de aprobarla, se debe comprobar un flujo integral y real:

1.  Importar los PDF académicos de Academusoft.
2.  Procesar y comparar la información histórica.
3.  Generar un horario y comprobar que no tenga cruces.
4.  Crear una actividad en Tasks.
5.  Distribuir sus jornadas respetando el calendario y la
    disponibilidad.
6.  Registrar avances y reorganizar el plan sin perder jornadas
    completadas, tiempo invertido ni versiones anteriores.
7.  Exportar el plan a PDF.
8.  Verificar que el flujo completo funcione sin conexión a Internet ni
    dependencia de los módulos futuros de IA o Sync.

La aprobación del MVP requiere evidencias de funcionamiento, no
únicamente pruebas aisladas de cada componente.

------------------------------------------------------------------------

## 4. Condición para autorizar el siguiente bloque

Al terminar cada auditoría se emitirá uno de estos resultados:

-   **APROBADA:** se cumplen los criterios de aceptación y existen
    evidencias suficientes. Se autoriza continuar.
-   **APROBADA CON OBSERVACIONES:** existen asuntos menores documentados
    que no comprometen la siguiente fase. Se autoriza continuar con
    seguimiento explícito.
-   **NO APROBADA:** existen errores bloqueantes, criterios incumplidos
    o falta de evidencias. Antigravity debe corregir y volver a
    presentar el bloque antes de continuar.

La decisión de avanzar debe basarse en el estado real del software y no
solamente en el porcentaje de tareas completadas.

------------------------------------------------------------------------

## 5. Referencia al Plan Maestro

Este documento complementa el roadmap y la estrategia de pruebas del
**Plan de Implementación de NEXORA**. No sustituye sus especificaciones,
dependencias, criterios de aceptación, requisitos funcionales ni no
funcionales.

Si existe alguna diferencia, prevalecen el Plan Maestro y sus criterios
técnicos aprobados. Este documento establece únicamente **cuándo agrupar
la revisión y qué reglas deben respetarse durante la implementación**.
