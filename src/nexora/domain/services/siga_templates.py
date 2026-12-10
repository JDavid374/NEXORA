"""Plantillas deterministas SIGA por categoria y regla anti-fragmentacion (100% offline)."""

from __future__ import annotations

import math

from nexora.domain.entities.tasks import PlanDraft, PlanDraftJourney, PlanDraftStage
from nexora.domain.enums.domain_enums import PlanGenerationOrigin, TaskCategory

# Plantillas parametrizables por las 8 categorias SIGA:
# (titulo_etapa, descripcion_etapa, resultado_esperado, instrucciones_base)
_CATEGORY_TEMPLATES: dict[TaskCategory, tuple[tuple[str, str, str, tuple[str, ...]], ...]] = {
    TaskCategory.TALLER: (
        (
            "Comprensión y análisis del enunciado",
            "Lectura detallada del taller, identificación de requisitos y ejercicios clave.",
            "Lista clara de puntos a resolver y fórmulas/conceptos necesarios.",
            (
                "Leer el enunciado completo y resaltar restricciones y criterios de evaluación.",
                "Identificar conceptos teóricos, fórmulas y recursos requeridos por punto.",
            ),
        ),
        (
            "Resolución por bloques",
            "Desarrollo sistemático de cada ejercicio o bloque del taller.",
            "Borrador completo con procedimientos verificables.",
            (
                "Resolver los ejercicios principales documentando paso a paso el procedimiento.",
                "Validar resultados intermedios y comprobar casos borde o unidades.",
            ),
        ),
        (
            "Verificación y formato de entrega",
            "Revisión final de calidad, presentación y exportación.",
            "Documento final listo para entrega.",
            (
                "Revisar ortografía, claridad de pasos y cumplimiento de todos los ítems.",
                "Exportar en el formato exigido y verificar que el archivo abra correctamente.",
            ),
        ),
    ),
    TaskCategory.CONSULTA: (
        (
            "Búsqueda de fuentes confiables",
            "Recopilación de conceptos y referencias académicas clave.",
            "Fuentes seleccionadas y apuntes base.",
            (
                "Definir preguntas clave de la consulta y buscar fuentes académicas confiables.",
                "Extraer definiciones, ejemplos y citas bibliográficas verificadas.",
            ),
        ),
        (
            "Síntesis y redacción clara",
            "Consolidación ordenada de respuestas y presentación final.",
            "Documento de consulta redactado y citado.",
            (
                "Redactar las respuestas con tus propias palabras y ejemplos concretos.",
                "Incluir referencias y revisar presentación final antes de entregar.",
            ),
        ),
    ),
    TaskCategory.INVESTIGACION: (
        (
            "Delimitación y fuentes",
            "Definición del alcance, pregunta de investigación y bibliografía.",
            "Esquema temático y matriz de fuentes.",
            (
                "Delimitar objetivos específicos, alcance y estructura del documento.",
                "Recopilar artículos, libros o normativa académica relevante.",
            ),
        ),
        (
            "Síntesis y borrador técnico",
            "Desarrollo de marco teórico, análisis y hallazgos.",
            "Borrador estructurado completo.",
            (
                "Redactar cada sección integrando citas y análisis crítico.",
                "Incorporar tablas, diagramas o evidencias que respalden los argumentos.",
            ),
        ),
        (
            "Redacción final y citación",
            "Pulido de estilo, normas de citación y conclusiones.",
            "Trabajo de investigación listo para entrega.",
            (
                "Revisar coherencia entre objetivos, desarrollo y conclusiones.",
                "Verificar citas, bibliografía (APA/IEEE) y formato final.",
            ),
        ),
    ),
    TaskCategory.ESTUDIO: (
        (
            "Mapa de temas y repaso teórico",
            "Organización del temario y comprensión de conceptos fundamentales.",
            "Resumen o ficha de conceptos clave.",
            (
                "Listar todos los temas a evaluar y priorizar los de mayor dificultad.",
                "Elaborar resumen activo o mapa conceptual de definiciones y fórmulas.",
            ),
        ),
        (
            "Práctica activa y autoevaluación",
            "Resolución de ejercicios tipo parcial y corrección de errores.",
            "Dominio verificado mediante práctica cronometrada.",
            (
                "Resolver ejercicios prácticos sin mirar la solución.",
                "Repasar errores detectados y consolidar puntos débiles.",
            ),
        ),
    ),
    TaskCategory.EXPOSICION: (
        (
            "Guion y estructura narrativa",
            "Definición de mensajes clave, tiempos e hilo conductor.",
            "Guion estructurado con tiempos por sección.",
            (
                "Definir introducción, ideas centrales, ejemplos y cierre de la exposición.",
                "Distribuir el contenido dentro del tiempo límite asignado.",
            ),
        ),
        (
            "Diseño visual de apoyo",
            "Creación de diapositivas limpias y legibles.",
            "Presentación visual terminada.",
            (
                "Diseñar diapositivas visuales con poco texto y gráficos claros.",
                "Verificar legibilidad, fuentes y compatibilidad del archivo.",
            ),
        ),
        (
            "Ensayo cronometrado",
            "Práctica en voz alta y preparación de preguntas.",
            "Exposición dominada dentro del tiempo.",
            (
                "Ensayar la exposición completa midiendo tiempos reales.",
                "Preparar respuestas breves a posibles preguntas del docente o público.",
            ),
        ),
    ),
    TaskCategory.PROYECTO: (
        (
            "Diseño y arquitectura",
            "Definición de alcance, entregables, arquitectura y división de tareas.",
            "Especificación técnica y plan de trabajo claro.",
            (
                "Definir requisitos clave, alcance y criterios de aceptación del proyecto.",
                "Diseñar la arquitectura/estructura y preparar el entorno base.",
            ),
        ),
        (
            "Implementación incremental",
            "Construcción por módulos verificables del entregable principal.",
            "Funcionalidad principal integrada y operativa.",
            (
                "Desarrollar los componentes núcleo verificando cada avance.",
                "Integrar módulos y documentar decisiones o configuraciones clave.",
            ),
        ),
        (
            "Pruebas, documentación y cierre",
            "Validación integral, corrección de fallos y empaquetado final.",
            "Proyecto verificado y listo para sustentar/entregar.",
            (
                "Ejecutar pruebas funcionales y corregir errores detectados.",
                "Completar documentación, evidencias y paquete final de entrega.",
            ),
        ),
    ),
    TaskCategory.LECTURA: (
        (
            "Lectura activa y subrayado",
            "Lectura comprensiva identificando tesis e ideas principales.",
            "Texto anotado con conceptos clave.",
            (
                "Realizar lectura guiada destacando ideas centrales, términos y dudas.",
                "Anotar conexiones con los temas vistos en clase.",
            ),
        ),
        (
            "Síntesis y reflexión",
            "Elaboración de resumen, control de lectura o preguntas críticas.",
            "Síntesis lista para clase o entrega.",
            (
                "Redactar resumen estructurado con conclusiones propias.",
                "Revisar preguntas guía o criterios del control de lectura.",
            ),
        ),
    ),
    TaskCategory.PERSONALIZADA: (
        (
            "Preparación y objetivos",
            "Clarificación de insumos, alcance y resultado esperado.",
            "Insumos reunidos y pasos claros.",
            (
                "Revisar objetivos, materiales necesarios y criterio de finalización.",
            ),
        ),
        (
            "Ejecución principal",
            "Desarrollo enfocado de la actividad.",
            "Entregable o avance principal completado.",
            (
                "Ejecutar los pasos definidos manteniendo foco en el resultado esperado.",
                "Registrar avances, notas y puntos pendientes.",
            ),
        ),
        (
            "Revisión y cierre",
            "Verificación final de calidad antes de dar por terminada la actividad.",
            "Actividad verificada y lista para cierre.",
            (
                "Comprobar cumplimiento completo de objetivos y preparar entrega final.",
            ),
        ),
    ),
}


class DeterministicPlanTemplateService:
    """Genera borradores de PlanDesarrollo 100% offline respetando la regla anti-fragmentacion."""

    def build_draft(
        self,
        *,
        nombre_actividad: str,
        objetivos: str,
        categoria: TaskCategory,
        tiempo_estimado_min: int,
        max_session_minutes: int = 120,
        preferred_session_minutes: int | None = None,
    ) -> PlanDraft:
        total_min = max(15, int(tiempo_estimado_min))
        max_sess = max(30, int(max_session_minutes))
        target_sess = (
            max(30, min(max_sess, int(preferred_session_minutes)))
            if preferred_session_minutes is not None
            else min(max_sess, 90)
        )

        raw_stages = _CATEGORY_TEMPLATES.get(categoria, _CATEGORY_TEMPLATES[TaskCategory.PERSONALIZADA])
        objetivo_general = (
            objetivos.strip()
            if objetivos.strip()
            else f"Completar satisfactoriamente '{nombre_actividad.strip()}' ({categoria.value})."
        )

        stages = tuple(
            PlanDraftStage(
                orden=idx + 1,
                titulo=st[0],
                descripcion=st[1],
                resultado_esperado=st[2],
            )
            for idx, st in enumerate(raw_stages)
        )

        # Regla anti-fragmentacion (Seccion 4.10.2 / Criterio de aceptacion Fase 4):
        # Si el esfuerzo cabe en 1 sola sesion valida (<= max_session_minutes), se programa en 1 sola jornada.
        if total_min <= max_sess:
            all_instructions: list[str] = []
            for st in raw_stages:
                all_instructions.extend(st[3])
            journey = PlanDraftJourney(
                etapa_orden=1,
                orden=1,
                titulo=f"Jornada integral · {nombre_actividad.strip()}",
                duracion_estimada_min=total_min,
                resultado_esperado=raw_stages[-1][2],
                instrucciones=tuple(all_instructions),
            )
            return PlanDraft(
                objetivo_general=objetivo_general,
                etapas=stages,
                jornadas=(journey,),
                origen=PlanGenerationOrigin.PLANTILLA,
            )

        # Esfuerzo multi-jornada: dividir coherentemente en sesiones <= max_session_minutes
        num_journeys = max(2, math.ceil(total_min / target_sess))
        # Asegurar que ninguna jornada supere max_session_minutes
        while math.ceil(total_min / num_journeys) > max_sess:
            num_journeys += 1

        base_dur = total_min // num_journeys
        remainder = total_min - (base_dur * num_journeys)

        journeys: list[PlanDraftJourney] = []
        stage_count = len(raw_stages)
        for j_idx in range(num_journeys):
            dur = base_dur + (1 if j_idx < remainder else 0)
            dur = max(15, min(max_sess, dur))
            stage_idx = min(stage_count - 1, (j_idx * stage_count) // num_journeys)
            st_title, _st_desc, st_outcome, st_instrs = raw_stages[stage_idx]
            journeys.append(
                PlanDraftJourney(
                    etapa_orden=stage_idx + 1,
                    orden=j_idx + 1,
                    titulo=f"Jornada {j_idx + 1} · {st_title}",
                    duracion_estimada_min=dur,
                    resultado_esperado=st_outcome,
                    instrucciones=st_instrs,
                )
            )

        return PlanDraft(
            objetivo_general=objetivo_general,
            etapas=stages,
            jornadas=tuple(journeys),
            origen=PlanGenerationOrigin.PLANTILLA,
        )
