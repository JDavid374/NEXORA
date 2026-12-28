import QtQuick
import QtQuick.Layouts
import themes 1.0

// Guia interactiva paso a paso con foco iluminado (spotlight), auto-scroll suave
// sobre contenedores desplazables y transicion sin rebote inicial.
Item {
    id: overlay
    objectName: "nexoraTutorialOverlay"
    anchors.fill: parent
    z: 900
    visible: active
    opacity: active ? 1.0 : 0.0
    focus: false

    Behavior on opacity {
        enabled: !Motion.reduced
        NumberAnimation { duration: 150; easing.type: Easing.OutCubic }
    }

    property bool active: false
    property string activeModule: ""
    property int currentStepIndex: 0
    property var steps: []
    property Item searchRoot: null

    // Solo anima desplazamientos del foco/tarjeta al pasar de un paso a otro (evita rebote al abrir)
    property bool _allowStepAnim: false

    signal tutorialFinished(string moduleKey)
    signal tutorialSkipped(string moduleKey)

    // Geometria calculada del area resaltada
    property bool hasSpotlight: false
    property real spotX: 0
    property real spotY: 0
    property real spotW: 0
    property real spotH: 0

    readonly property var currentStep: (steps && currentStepIndex >= 0 && currentStepIndex < steps.length)
                                       ? steps[currentStepIndex]
                                       : null
    readonly property bool isLastStep: steps.length > 0 && currentStepIndex >= steps.length - 1
    readonly property color dimColor: Theme.dark ? "#BE050914" : "#A60B1220"

    readonly property var moduleLabels: ({
        "dashboard": "Inicio",
        "planner": "Planner",
        "planner_historical": "Validación histórica",
        "planner_builder": "Generar horario",
        "planner_results": "Opciones de horario",
        "tasks": "Tareas",
        "tasks_plan": "Plan de desarrollo",
        "sync": "Calendarios",
        "intelligence": "Intelligence",
        "settings": "Configuración"
    })

    // Definicion de pasos por modulo y sub-tutorial en lenguaje 100% natural
    function stepsForModule(moduleKey) {
        if (moduleKey === "dashboard") {
            return [
                {
                    target: "tutorialDashHeader",
                    title: "¡Bienvenido a NEXORA!",
                    body: "Este es tu panel de inicio. Aquí ves de un vistazo tu periodo actual, tu horario activo y el resumen general de tu organización."
                },
                {
                    target: "tutorialDashWeeklyLoad",
                    title: "Tu carga y distribución semanal",
                    body: "Estas tarjetas muestran cuántas horas ocupadas tienes cada día frente a tu límite diario, y cómo se reparte tu semana entre clases, estudio, eventos y tiempo libre."
                },
                {
                    target: "tutorialDashAgenda",
                    title: "Tu agenda de hoy y tiempo disponible",
                    body: "Aquí verás tus clases, sesiones de estudio y compromisos del día, junto con el espacio libre que todavía tienes disponible."
                },
                {
                    target: "tutorialDashDeliveries",
                    title: "Próximas entregas y seguimiento",
                    body: "En esta zona aparecen tus actividades más cercanas y el avance general de tus tareas para que ninguna entrega te tome por sorpresa."
                },
                {
                    target: "tutorialTopBar",
                    title: "Barra superior y asistente AssisGo",
                    body: "Desde esta barra puedes volver atrás, cambiar entre tema Claro, Oscuro o Sistema, y abrir a AssisGo para hacer preguntas rápidas sobre tu semana o pedir ayuda."
                },
                {
                    target: "tutorialSidebar",
                    title: "Menú principal de secciones",
                    body: "Desde este menú lateral puedes navegar por toda la aplicación: Planner para tus horarios y calendario, Tasks para tus tareas, Sync para vincular calendarios externos, Intelligence para recomendaciones y Configuración. Cada sección te mostrará su propia guía la primera vez que entres."
                }
            ]
        }
        if (moduleKey === "planner") {
            return [
                {
                    target: "tutorialPlannerTabs",
                    title: "Todo sobre tus horarios en un lugar",
                    body: "Usa estas pestañas para importar la oferta de materias, generar horarios sin cruces, editar tu horario actual o consultar tu calendario completo."
                },
                {
                    target: "tutorialPlannerImportCard",
                    title: "Carga tus horarios en PDF",
                    body: "Aquí puedes cargar el PDF de horarios del periodo actual y también periodos anteriores para ayudarte a completar docentes o salones que falten."
                },
                {
                    target: "tutorialPlannerCatalog",
                    title: "Explora materias, grupos y salones",
                    body: "Una vez cargado un periodo, aquí podrás buscar cualquier materia, revisar sus horarios, docentes y sedes, y filtrar fácilmente lo que necesites."
                }
            ]
        }
        if (moduleKey === "planner_historical") {
            return [
                {
                    target: "tutorialPlannerHistoricalCard",
                    title: "¿Para qué sirve la validación histórica?",
                    body: "Cuando el horario nuevo viene sin nombre de docente o disciplina en algún grupo, NEXORA compara con periodos anteriores que hayas cargado y te sugiere coincidencias."
                },
                {
                    target: "tutorialPlannerHistoricalCard",
                    title: "Tú decides qué aceptar",
                    body: "Cada sugerencia muestra su nivel de confianza (Alta, Media o Baja) y de qué periodo salió. Puedes confirmar o rechazar cada una; ninguna cambia los datos oficiales sin tu visto bueno."
                }
            ]
        }
        if (moduleKey === "planner_builder") {
            return [
                {
                    target: "tutorialBuilderSubjects",
                    title: "1. Elige las materias que vas a cursar",
                    body: "Busca y marca en esta lista las asignaturas de tu próximo semestre. Al marcarlas, abajo podrás elegir docentes, disciplinas o grupos específicos si lo deseas."
                },
                {
                    target: "tutorialBuilderRules",
                    title: "2. Ajusta tus preferencias de horario",
                    body: "Aquí puedes indicar tu franja horaria favorita, bloquear clases a las 6:00 a.m. o al mediodía, evitar sábados y agregar horas en las que nunca puedes ver clase."
                },
                {
                    target: "tutorialBuilderGenerateBar",
                    title: "3. Genera tus opciones de horario",
                    body: "Cuando termines de elegir tus materias y reglas a la izquierda, pulsa «Generar horarios óptimos» para buscar combinaciones completamente libres de cruces."
                },
                {
                    target: "tutorialBuilderRightPanel",
                    title: "4. Aquí verás tus opciones generadas",
                    body: "En este panel grande de la derecha aparecerán todas las alternativas de horario creadas, ordenadas de mejor a menor afinidad con tus gustos, junto con su vista semanal y botones para guardar tu favorito."
                }
            ]
        }
        if (moduleKey === "planner_results") {
            return [
                {
                    target: "tutorialBuilderAltSelector",
                    title: "Explora y compara tus opciones",
                    body: "¡Ya tienes tus horarios listos! Usa estos botones para cambiar entre las distintas alternativas generadas y ver cuál se adapta mejor a tu semana."
                },
                {
                    target: "tutorialBuilderSaveBar",
                    title: "Guarda tu horario favorito",
                    body: "Puedes ponerle un nombre y guardarlo como «Planificado» (mientras decides o pruebas opciones) o como «Matriculado» cuando ya sea tu horario definitivo del semestre."
                },
                {
                    target: "tutorialBuilderAltGroups",
                    title: "Ajusta grupos o revisa la vista semanal",
                    body: "Más abajo verás cada grupo elegido y la grilla semanal completa. Si un grupo se queda sin cupo o ya lo matriculaste, puedes marcarlo como «Fijado» o «Sin cupo» para recalcular un Plan B al instante."
                }
            ]
        }
        if (moduleKey === "tasks") {
            return [
                {
                    target: "tutorialTasksHeader",
                    title: "Organiza tus tareas y entregas",
                    body: "Desde aquí puedes crear una nueva actividad, registrarla directamente a partir de una guía o taller en documento, buscar tareas y cambiar entre vista de Lista o Tablero."
                },
                {
                    target: "tutorialTasksList",
                    title: "Listado de actividades",
                    body: "Selecciona cualquier tarea para ver sus detalles, archivos de apoyo y progreso. Cuando quieras marcar una tarea como finalizada, siempre te pediremos confirmación."
                },
                {
                    target: "tutorialTasksDetail",
                    title: "Detalle y plan de desarrollo",
                    body: "Al abrir una tarea, en este panel podrás generar un plan dividido en jornadas de estudio, registrar tu avance, reorganizarlo si surge un imprevisto o guardarlo en PDF."
                }
            ]
        }
        if (moduleKey === "tasks_plan") {
            return [
                {
                    target: "tutorialTasksPlanVersions",
                    title: "¡Tu plan de desarrollo está listo!",
                    body: "Un plan de desarrollo divide tu tarea en etapas y jornadas con fechas reales en tu calendario para que avances poco a poco sin trasnochar antes de la entrega. Aquí verás la versión activa y el historial de versiones."
                },
                {
                    target: "tutorialTasksPlanButtons",
                    title: "Reorganiza o exporta cuando lo necesites",
                    body: "Si te atrasas o cambia tu horario, usa «Reorganizar plan» para reacomodar las sesiones pendientes sin perder lo que ya completaste. También puedes descargar tu plan en PDF desde «Exportar PDF»."
                },
                {
                    target: "tutorialTasksPlanCurrentJourney",
                    title: "Marca tu avance por jornada",
                    body: "Aquí verás tu jornada actual y todas las sesiones programadas. Puedes marcar cada instrucción una por una o usar «Marcar todas como completadas» cuando termines la jornada."
                }
            ]
        }
        if (moduleKey === "sync") {
            return [
                {
                    target: "tutorialSyncTabs",
                    title: "Conecta y lleva tu agenda contigo",
                    body: "Aquí tienes cuatro pestañas: Conexiones para vincular calendarios externos, Sincronización para actualizar o exportar tu agenda, Eventos externos e Historial."
                },
                {
                    target: "tutorialSyncConnectCard",
                    title: "Vincula Google, Outlook o Apple Calendar",
                    body: "Elige tu plataforma, sigue los pasos guiados y pega el enlace de tu calendario. Tus eventos se integrarán automáticamente para evitar cruces con tus clases y estudio."
                }
            ]
        }
        if (moduleKey === "intelligence") {
            return [
                {
                    target: "tutorialIntelTabs",
                    title: "Análisis inteligente de tu tiempo",
                    body: "Explora tus recomendaciones, revisa tus horas de estudio en Productividad, prueba cambios sin riesgo en el Simulador, consulta el estado de la IA o abre el chat completo de AssisGo."
                },
                {
                    target: "tutorialIntelRecs",
                    title: "Recomendaciones proactivas",
                    body: "NEXORA revisa automáticamente tus entregas próximas, jornadas atrasadas, sobrecarga diaria y espacios libres para sugerirte ajustes útiles incluso sin internet."
                }
            ]
        }
        if (moduleKey === "settings") {
            return [
                {
                    target: "tutorialSettingsAppearance",
                    title: "1. Apariencia y animaciones",
                    body: "Aquí cambias entre tema Claro, Oscuro o Sistema, ajustas el tamaño visual y puedes reducir las animaciones. Todos los cambios se aplican y guardan al instante."
                },
                {
                    target: "tutorialSettingsDailyLoad",
                    title: "2. Control de carga diaria y horarios",
                    body: "Define el primer día de tu semana, cuántas horas máximas quieres estudiar al día, descansos entre sesiones y tu tiempo libre protegido."
                },
                {
                    target: "tutorialSettingsAI",
                    title: "3. Inteligencia Artificial opcional",
                    body: "Elige si prefieres usar NEXORA completamente sin conexión, activar una IA instalada en tu propio equipo o conectar un proveedor en la nube con tu clave personal."
                },
                {
                    target: "tutorialSettingsNotifications",
                    title: "4. Notificaciones y segundo plano",
                    body: "Activa los recordatorios en Windows para tus clases y entregas, ajusta con cuántos minutos de anticipación te avisamos y decide si al cerrar la ventana la app queda en la bandeja."
                },
                {
                    target: "tutorialSettingsBackup",
                    title: "5. Respaldos y guías interactivas",
                    body: "Desde aquí puedes crear o restaurar copias de seguridad de toda tu información en un archivo comprimido, o pulsar «Volver a ver tutoriales» para repetir estas guías cuando quieras."
                }
            ]
        }
        return []
    }

    function startForModule(moduleKey) {
        var list = stepsForModule(moduleKey)
        if (!list || list.length === 0) {
            return false
        }
        _allowStepAnim = false
        activeModule = moduleKey
        steps = list
        currentStepIndex = 0
        // Calcular posicion del paso 0 ANTES de mostrar para eliminar cualquier rebote inicial
        refreshSpotlight(true)
        active = true
        return true
    }

    function nextStep() {
        if (!active) return
        if (currentStepIndex < steps.length - 1) {
            _allowStepAnim = true
            currentStepIndex += 1
            refreshSpotlight(true)
        } else {
            finish()
        }
    }

    function prevStep() {
        if (!active || currentStepIndex <= 0) return
        _allowStepAnim = true
        currentStepIndex -= 1
        refreshSpotlight(true)
    }

    function finish() {
        if (!active) return
        var mod = activeModule
        _allowStepAnim = false
        active = false
        hasSpotlight = false
        steps = []
        activeModule = ""
        currentStepIndex = 0
        tutorialFinished(mod)
    }

    function skip() {
        if (!active) return
        var mod = activeModule
        _allowStepAnim = false
        active = false
        hasSpotlight = false
        steps = []
        activeModule = ""
        currentStepIndex = 0
        tutorialSkipped(mod)
    }

    function dismissWithoutSaving() {
        _allowStepAnim = false
        active = false
        hasSpotlight = false
        steps = []
        activeModule = ""
        currentStepIndex = 0
    }

    function findByObjectName(rootItem, targetName) {
        if (!rootItem || !targetName) return null
        if (rootItem.objectName === targetName && rootItem.visible) {
            return rootItem
        }
        var kids = rootItem.children
        if (!kids) return null
        for (var i = 0; i < kids.length; ++i) {
            var child = kids[i]
            if (!child || !child.visible) continue
            var found = findByObjectName(child, targetName)
            if (found) return found
        }
        return null
    }

    // Desplaza automaticamente cualquier Flickable / ScrollView ancestro para mostrar el objetivo
    function scrollTargetIntoView(targetItem) {
        if (!targetItem) return
        var cur = targetItem.parent
        while (cur && cur !== overlay) {
            if (cur.contentY !== undefined
                && cur.contentHeight !== undefined
                && cur.contentItem !== undefined
                && cur.height > 0
                && cur.contentHeight > cur.height + 4) {
                var relPos = targetItem.mapToItem(cur.contentItem, 0, 0)
                var topY = relPos.y
                var bottomY = topY + targetItem.height
                var viewTop = cur.contentY
                var viewBottom = viewTop + cur.height
                var maxScroll = Math.max(0, cur.contentHeight - cur.height)

                if (topY < viewTop + 16 || bottomY > viewBottom - 16 || targetItem.height > cur.height) {
                    var desired = Math.max(0, Math.min(maxScroll, topY - 12))
                    cur.contentY = desired
                }
            }
            cur = cur.parent
        }
    }

    function refreshSpotlight(allowScroll) {
        if (!currentStep || !searchRoot) {
            hasSpotlight = false
            return
        }
        var targetItem = findByObjectName(searchRoot, currentStep.target)
        if (!targetItem || targetItem.width <= 4 || targetItem.height <= 4) {
            hasSpotlight = false
            return
        }
        if (allowScroll) {
            scrollTargetIntoView(targetItem)
        }
        var pt = targetItem.mapToItem(overlay, 0, 0)
        var pad = 6
        var rx = Math.max(0, pt.x - pad)
        var ry = Math.max(0, pt.y - pad)
        var right = Math.min(overlay.width, pt.x + targetItem.width + pad)
        var bottom = Math.min(overlay.height, pt.y + targetItem.height + pad)
        var rw = Math.max(0, right - rx)
        var rh = Math.max(0, bottom - ry)

        if (rw < 12 || rh < 12) {
            hasSpotlight = false
            return
        }
        spotX = rx
        spotY = ry
        spotW = rw
        spotH = rh
        hasSpotlight = true
    }

    onWidthChanged: if (active) refreshSpotlight(false)
    onHeightChanged: if (active) refreshSpotlight(false)

    // Animaciones suaves SOLO al cambiar entre pasos (nunca al abrir el paso 0)
    Behavior on spotX { enabled: !Motion.reduced && overlay._allowStepAnim && overlay.hasSpotlight; NumberAnimation { duration: 180; easing.type: Easing.OutCubic } }
    Behavior on spotY { enabled: !Motion.reduced && overlay._allowStepAnim && overlay.hasSpotlight; NumberAnimation { duration: 180; easing.type: Easing.OutCubic } }
    Behavior on spotW { enabled: !Motion.reduced && overlay._allowStepAnim && overlay.hasSpotlight; NumberAnimation { duration: 180; easing.type: Easing.OutCubic } }
    Behavior on spotH { enabled: !Motion.reduced && overlay._allowStepAnim && overlay.hasSpotlight; NumberAnimation { duration: 180; easing.type: Easing.OutCubic } }

    // Capa de oscurecimiento completo cuando no hay foco especifico
    Rectangle {
        anchors.fill: parent
        visible: !overlay.hasSpotlight
        color: overlay.dimColor
        MouseArea { anchors.fill: parent; hoverEnabled: true }
    }

    // 4 paneles de oscurecimiento alrededor del area resaltada
    Rectangle {
        visible: overlay.hasSpotlight
        x: 0; y: 0
        width: overlay.width
        height: Math.max(0, overlay.spotY)
        color: overlay.dimColor
        MouseArea { anchors.fill: parent; hoverEnabled: true }
    }
    Rectangle {
        visible: overlay.hasSpotlight
        x: 0
        y: overlay.spotY + overlay.spotH
        width: overlay.width
        height: Math.max(0, overlay.height - (overlay.spotY + overlay.spotH))
        color: overlay.dimColor
        MouseArea { anchors.fill: parent; hoverEnabled: true }
    }
    Rectangle {
        visible: overlay.hasSpotlight
        x: 0
        y: overlay.spotY
        width: Math.max(0, overlay.spotX)
        height: overlay.spotH
        color: overlay.dimColor
        MouseArea { anchors.fill: parent; hoverEnabled: true }
    }
    Rectangle {
        visible: overlay.hasSpotlight
        x: overlay.spotX + overlay.spotW
        y: overlay.spotY
        width: Math.max(0, overlay.width - (overlay.spotX + overlay.spotW))
        height: overlay.spotH
        color: overlay.dimColor
        MouseArea { anchors.fill: parent; hoverEnabled: true }
    }

    // Borde luminoso alrededor de la zona explicada
    Rectangle {
        id: spotlightFrame
        visible: overlay.hasSpotlight
        x: overlay.spotX
        y: overlay.spotY
        width: overlay.spotW
        height: overlay.spotH
        radius: Theme.radiusMd
        color: "transparent"
        border.width: 2
        border.color: Theme.primary
    }

    // Tarjeta flotante de explicacion con posicionamiento inteligente
    Rectangle {
        id: tutorialCard
        objectName: "nexoraTutorialCard"
        width: Math.min(390, Math.max(280, overlay.width - 32))
        implicitHeight: cardCol.implicitHeight + 36
        height: implicitHeight
        radius: Theme.radiusLg
        color: Theme.surfaceElevated
        border.width: 1
        border.color: Theme.primary

        property real desiredX: {
            var margin = 16
            var gap = 14
            if (!overlay.hasSpotlight) {
                return Math.round((overlay.width - width) / 2)
            }
            // Si el elemento esta pegado a la izquierda y es alto (ej. barra lateral o columna izquierda)
            if (overlay.spotX < 100 && overlay.spotH > overlay.height * 0.55) {
                return Math.min(overlay.width - width - margin, overlay.spotX + overlay.spotW + gap)
            }
            // Si el elemento ocupa gran parte de la derecha (ej. panel derecho de resultados)
            if (overlay.spotX > overlay.width * 0.35 && overlay.spotH > overlay.height * 0.6) {
                var leftRoom = overlay.spotX - gap - margin
                if (leftRoom >= width) {
                    return overlay.spotX - width - gap
                }
            }
            var centered = overlay.spotX + (overlay.spotW - width) / 2
            var spaceBelow = overlay.height - (overlay.spotY + overlay.spotH)
            var spaceAbove = overlay.spotY
            if (spaceBelow >= height + gap + margin || spaceAbove >= height + gap + margin) {
                return Math.max(margin, Math.min(overlay.width - width - margin, centered))
            }
            var spaceRight = overlay.width - (overlay.spotX + overlay.spotW)
            if (spaceRight >= width + gap + margin) {
                return overlay.spotX + overlay.spotW + gap
            }
            return Math.max(margin, overlay.spotX - width - gap)
        }

        property real desiredY: {
            var margin = 16
            var gap = 14
            if (!overlay.hasSpotlight) {
                return Math.round((overlay.height - height) / 2)
            }
            if ((overlay.spotX < 100 || overlay.spotX > overlay.width * 0.35) && overlay.spotH > overlay.height * 0.55) {
                return Math.max(margin, Math.min(overlay.height - height - margin, Math.round((overlay.height - height) / 2)))
            }
            var spaceBelow = overlay.height - (overlay.spotY + overlay.spotH)
            if (spaceBelow >= height + gap + margin) {
                return overlay.spotY + overlay.spotH + gap
            }
            var spaceAbove = overlay.spotY
            if (spaceAbove >= height + gap + margin) {
                return overlay.spotY - height - gap
            }
            return Math.max(margin, Math.min(overlay.height - height - margin, overlay.spotY + (overlay.spotH - height) / 2))
        }

        x: desiredX
        y: desiredY

        Behavior on x { enabled: !Motion.reduced && overlay._allowStepAnim; NumberAnimation { duration: 180; easing.type: Easing.OutCubic } }
        Behavior on y { enabled: !Motion.reduced && overlay._allowStepAnim; NumberAnimation { duration: 180; easing.type: Easing.OutCubic } }

        ColumnLayout {
            id: cardCol
            anchors.left: parent.left
            anchors.right: parent.right
            anchors.top: parent.top
            anchors.margins: 18
            spacing: 12

            RowLayout {
                Layout.fillWidth: true
                spacing: 8

                NexoraBadge {
                    text: "Guía · " + (overlay.moduleLabels[overlay.activeModule] || "NEXORA")
                    tone: Theme.primary
                }

                Item { Layout.fillWidth: true }

                Text {
                    text: "Paso " + (overlay.currentStepIndex + 1) + " de " + Math.max(1, overlay.steps.length)
                    font.family: Theme.fontMono
                    font.pixelSize: 11
                    color: Theme.textSecondary
                }
            }

            Text {
                Layout.fillWidth: true
                text: overlay.currentStep ? overlay.currentStep.title : ""
                font.family: Theme.fontDisplay
                font.pixelSize: 16
                font.weight: Font.Bold
                color: Theme.textPrimary
                wrapMode: Text.Wrap
            }

            Text {
                Layout.fillWidth: true
                text: overlay.currentStep ? overlay.currentStep.body : ""
                font.family: Theme.fontBody
                font.pixelSize: 13
                color: Theme.textSecondary
                wrapMode: Text.Wrap
                lineHeight: 1.35
            }

            // Indicador visual de pasos
            Row {
                spacing: 6
                Repeater {
                    model: overlay.steps.length
                    delegate: Rectangle {
                        required property int index
                        width: index === overlay.currentStepIndex ? 20 : 7
                        height: 7
                        radius: 4
                        color: index === overlay.currentStepIndex
                               ? Theme.primary
                               : (index < overlay.currentStepIndex ? Theme.success : Theme.border)
                        Behavior on width { enabled: !Motion.reduced && overlay._allowStepAnim; NumberAnimation { duration: 160 } }
                    }
                }
            }

            RowLayout {
                Layout.fillWidth: true
                spacing: 8

                NexoraButton {
                    objectName: "tutorialSkipButton"
                    text: "Omitir"
                    variant: "ghost"
                    onClicked: overlay.skip()
                }

                Item { Layout.fillWidth: true }

                NexoraButton {
                    objectName: "tutorialPrevButton"
                    visible: overlay.currentStepIndex > 0
                    text: "Atrás"
                    variant: "secondary"
                    onClicked: overlay.prevStep()
                }

                NexoraButton {
                    objectName: "tutorialNextButton"
                    text: overlay.isLastStep ? "Finalizar" : "Continuar"
                    variant: "primary"
                    onClicked: overlay.nextStep()
                }
            }
        }
    }
}
