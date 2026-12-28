import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import themes 1.0
import components 1.0
import "../assisgo"

Item {
    id: root
    property int activeTab: appRouter ? appRouter.getSubTab("intelligence") : 0
    onActiveTabChanged: {
        if (appRouter)
            appRouter.setSubTab("intelligence", activeTab)
    }
    readonly property var tabs: ["Recomendaciones", "Productividad", "Simulador What-If", "Estado IA", "AssisGo"]

    // Estado del Simulador What-If (Tab 2)
    property int whatIfMode: 0  // 0: swap_group | 1: move_deadline | 2: insert_hypothetical
    property var swapGroupsData: ({ current: [], alternatives: [] })

    function priorityTone(prio) {
        if (prio === "critica") return Theme.error
        if (prio === "alta") return Theme.warning
        if (prio === "media") return Theme.info
        return Theme.success
    }

    function priorityLabel(prio) {
        if (prio === "critica") return "Crítica"
        if (prio === "alta") return "Alta"
        if (prio === "media") return "Media"
        return "Baja"
    }

    function modeLabel(mode) {
        if (mode === "local_sidecar") return "IA en tu equipo"
        if (mode === "cloud") return "IA en la Nube"
        return "Desactivada (100% Determinista)"
    }

    function reloadSwapGroups() {
        var scheds = intelligenceVm.whatIfSchedulesCatalog || []
        if (scheds.length === 0 || whatIfSchedCombo.currentIndex < 0 || whatIfSchedCombo.currentIndex >= scheds.length) {
            root.swapGroupsData = { current: [], alternatives: [] }
            return
        }
        var sid = scheds[whatIfSchedCombo.currentIndex].id
        root.swapGroupsData = intelligenceVm.getSwapGroupsForSchedule(sid)
    }

    function requestAiEnrichRecommendations() {
        if (intelligenceVm.needsUsageNotice) {
            intelUsageNoticePopup.open()
        } else {
            intelligenceVm.evaluateRecommendations(true)
        }
    }

    ColumnLayout {
        anchors.fill: parent
        anchors.margins: Theme.spaceLg
        spacing: Theme.spaceMd

        // Barra superior de pestanas + estado IA
        RowLayout {
            objectName: "tutorialIntelTabs"
            Layout.fillWidth: true
            spacing: 8

            Repeater {
                model: root.tabs
                delegate: NexoraButton {
                    required property int index
                    required property string modelData
                    text: modelData
                    variant: root.activeTab === index ? "primary" : "secondary"
                    onClicked: root.activeTab = index
                }
            }

            Item { Layout.fillWidth: true }

            NexoraBadge {
                text: root.modeLabel(intelligenceVm.aiMode)
                tone: intelligenceVm.aiEnabled ? Theme.intelligenceAccent : Theme.info
            }

            NexoraButton {
                text: "Actualizar"
                variant: "ghost"
                onClicked: intelligenceVm.refreshAll()
            }
        }

        NexoraTabContent {
            Layout.fillWidth: true
            Layout.fillHeight: true
            currentIndex: root.activeTab

            // =====================================================================
            // TAB 0: RECOMENDACIONES PROACTIVAS (8 REGLAS DETERMINISTAS + IA OPT-IN)
            // =====================================================================
            ScrollView {
                anchors.fill: parent
                visible: root.activeTab === 0
                contentWidth: availableWidth
                clip: true

                ColumnLayout {
                    width: parent.width
                    spacing: Theme.spaceMd

                    NexoraCard {
                        objectName: "tutorialIntelRecs"
                        Layout.fillWidth: true
                        title: "Motor de recomendaciones proactivas"
                        subtitle: "Análisis automático sin conexión sobre entregas, jornadas atrasadas, sobrecarga, huecos libres y cruces de horario"

                        RowLayout {
                            Layout.fillWidth: true
                            spacing: 10

                            NexoraBadge {
                                text: intelligenceVm.activeRecommendationCount + " activa(s)"
                                tone: Theme.info
                            }
                            NexoraBadge {
                                text: intelligenceVm.criticalRecommendationCount + " alta/crítica"
                                tone: intelligenceVm.criticalRecommendationCount > 0 ? Theme.warning : Theme.success
                            }

                            Item { Layout.fillWidth: true }

                            NexoraButton {
                                text: "Actualizar análisis"
                                variant: "secondary"
                                enabled: !intelligenceVm.busy
                                onClicked: intelligenceVm.evaluateRecommendations(false)
                            }
                            NexoraButton {
                                visible: intelligenceVm.aiEnabled
                                text: "Enriquecer texto con IA"
                                variant: "primary"
                                enabled: !intelligenceVm.busy && intelligenceVm.activeRecommendationCount > 0
                                onClicked: root.requestAiEnrichRecommendations()
                            }
                        }
                    }

                    NexoraCard {
                        Layout.fillWidth: true
                        visible: intelligenceVm.recommendations.length === 0
                        title: "Sin alertas activas"
                        subtitle: "Tu planificación actual no presenta entregas críticas acumuladas, cruces horarios ni jornadas atrasadas."

                        Text {
                            text: "Puedes crear actividades en Tasks, importar horarios en Planner o probar cambios en el simulador de escenarios."
                            font.family: Theme.fontBody
                            font.pixelSize: 12
                            color: Theme.textSecondary
                            wrapMode: Text.WordWrap
                            Layout.fillWidth: true
                        }
                    }

                    Repeater {
                        model: intelligenceVm.recommendations
                        delegate: Rectangle {
                            required property var modelData
                            Layout.fillWidth: true
                            implicitHeight: recCol.implicitHeight + 24
                            radius: Theme.radiusMd
                            color: Theme.surface
                            border.width: 1
                            border.color: modelData.prioridad === "critica" ? Theme.error : Theme.border

                            ColumnLayout {
                                id: recCol
                                anchors.fill: parent
                                anchors.margins: 12
                                spacing: 8

                                RowLayout {
                                    Layout.fillWidth: true
                                    spacing: 8

                                    NexoraBadge {
                                        text: root.priorityLabel(modelData.prioridad)
                                        tone: root.priorityTone(modelData.prioridad)
                                    }
                                    NexoraBadge {
                                        text: modelData.categoria_label
                                        tone: Theme.intelligenceAccent
                                    }
                                    NexoraBadge {
                                        visible: Boolean(modelData.enriquecida_con_ia)
                                        text: "IA"
                                        tone: Theme.primary
                                    }
                                    Item { Layout.fillWidth: true }
                                    NexoraButton {
                                        text: "Aplicar"
                                        variant: "primary"
                                        onClicked: intelligenceVm.applyRecommendation(modelData.id)
                                    }
                                    NexoraButton {
                                        text: "Descartar"
                                        variant: "ghost"
                                        onClicked: intelligenceVm.dismissRecommendation(modelData.id)
                                    }
                                }

                                Text {
                                    Layout.fillWidth: true
                                    text: modelData.titulo
                                    font.family: Theme.fontDisplay
                                    font.pixelSize: 15
                                    font.weight: Font.Bold
                                    color: Theme.textPrimary
                                    wrapMode: Text.WordWrap
                                }

                                Text {
                                    Layout.fillWidth: true
                                    text: modelData.explicacion
                                    font.family: Theme.fontBody
                                    font.pixelSize: 13
                                    color: Theme.textSecondary
                                    wrapMode: Text.WordWrap
                                }

                                Text {
                                    visible: (modelData.accion_sugerida || "").length > 0
                                    Layout.fillWidth: true
                                    text: "Acción sugerida: " + modelData.accion_sugerida
                                    font.family: Theme.fontBody
                                    font.pixelSize: 12
                                    font.weight: Font.DemiBold
                                    color: Theme.primary
                                    wrapMode: Text.WordWrap
                                }
                            }
                        }
                    }

                    Item { height: 12 }
                }
            }

            // =====================================================================
            // TAB 1: ANALÍTICA REAL DE PRODUCTIVIDAD (100% SQLITE OFFLINE)
            // =====================================================================
            ScrollView {
                anchors.fill: parent
                visible: root.activeTab === 1
                contentWidth: availableWidth
                clip: true

                ColumnLayout {
                    width: parent.width
                    spacing: Theme.spaceMd

                    // KPIs principales
                    RowLayout {
                        Layout.fillWidth: true
                        spacing: Theme.spaceMd

                        NexoraCard {
                            Layout.fillWidth: true
                            title: "Horas de clase"
                            subtitle: intelligenceVm.analytics.rango_label || "Semana actual"
                            Text {
                                text: Number(intelligenceVm.analytics.horas_clase_semana || 0).toFixed(1) + " h"
                                font.family: Theme.fontMono
                                font.pixelSize: 24
                                font.weight: Font.Bold
                                color: Theme.primary
                            }
                        }

                        NexoraCard {
                            Layout.fillWidth: true
                            title: "Estudio planificado vs. real"
                            subtitle: "Sesiones agendadas frente a tiempo invertido"
                            Text {
                                text: Number(intelligenceVm.analytics.horas_estudio_planificadas || 0).toFixed(1) + " h / "
                                      + Number(intelligenceVm.analytics.horas_estudio_reales || 0).toFixed(1) + " h"
                                font.family: Theme.fontMono
                                font.pixelSize: 22
                                font.weight: Font.Bold
                                color: Theme.intelligenceAccent
                            }
                        }

                        NexoraCard {
                            Layout.fillWidth: true
                            title: "Cumplimiento de sesiones"
                            subtitle: (intelligenceVm.analytics.sesiones_completadas || 0) + " de " + (intelligenceVm.analytics.sesiones_totales || 0) + " sesiones"
                            Text {
                                text: Number(intelligenceVm.analytics.tasa_cumplimiento_sesiones_pct || 0).toFixed(1) + "%"
                                font.family: Theme.fontMono
                                font.pixelSize: 24
                                font.weight: Font.Bold
                                color: Theme.success
                            }
                        }

                        NexoraCard {
                            Layout.fillWidth: true
                            title: "Actividades"
                            subtitle: "Estado global registrado"
                            Text {
                                text: (intelligenceVm.analytics.actividades_completadas || 0) + " fin · "
                                      + (intelligenceVm.analytics.actividades_en_desarrollo || 0) + " des · "
                                      + (intelligenceVm.analytics.actividades_pendientes || 0) + " pend"
                                font.family: Theme.fontMono
                                font.pixelSize: 14
                                font.weight: Font.Bold
                                color: Theme.textPrimary
                            }
                        }
                    }

                    // Distribución diaria semanal
                    NexoraCard {
                        Layout.fillWidth: true
                        title: "Distribución diaria de carga y estudio"
                        subtitle: "Horas de clase, estudio planificado, estudio real y ocupación diaria"

                        Repeater {
                            model: intelligenceVm.analytics.distribucion_diaria || []
                            delegate: Rectangle {
                                required property var modelData
                                Layout.fillWidth: true
                                height: 42
                                radius: Theme.radiusSm
                                color: Theme.surfaceSecondary

                                RowLayout {
                                    anchors.fill: parent
                                    anchors.leftMargin: 12
                                    anchors.rightMargin: 12
                                    spacing: 12

                                    Text {
                                        text: modelData.dia_label
                                        font.family: Theme.fontMono
                                        font.pixelSize: 12
                                        font.weight: Font.DemiBold
                                        color: Theme.textPrimary
                                        Layout.preferredWidth: 84
                                    }

                                    Text {
                                        text: "Clases: " + Number(modelData.horas_clase).toFixed(1) + "h"
                                        font.family: Theme.fontBody
                                        font.pixelSize: 12
                                        color: Theme.textSecondary
                                        Layout.preferredWidth: 105
                                    }

                                    Text {
                                        text: "Plan: " + Number(modelData.horas_planificadas).toFixed(1) + "h · Real: " + Number(modelData.horas_reales).toFixed(1) + "h"
                                        font.family: Theme.fontBody
                                        font.pixelSize: 12
                                        color: Theme.textPrimary
                                        Layout.fillWidth: true
                                    }

                                    // Barra simple de ocupacion
                                    Rectangle {
                                        Layout.preferredWidth: 120
                                        height: 8
                                        radius: 4
                                        color: Theme.border
                                        Rectangle {
                                            width: Math.max(0, Math.min(parent.width, parent.width * (modelData.ocupacion_pct / 100.0)))
                                            height: parent.height
                                            radius: 4
                                            color: modelData.ocupacion_pct >= 85 ? Theme.error : (modelData.ocupacion_pct >= 65 ? Theme.warning : Theme.primary)
                                        }
                                    }

                                    Text {
                                        text: Number(modelData.ocupacion_pct).toFixed(0) + "%"
                                        font.family: Theme.fontMono
                                        font.pixelSize: 12
                                        font.weight: Font.Bold
                                        color: Theme.textPrimary
                                        Layout.preferredWidth: 44
                                        horizontalAlignment: Text.AlignRight
                                    }
                                }
                            }
                        }
                    }

                    // Distribución por asignatura
                    NexoraCard {
                        Layout.fillWidth: true
                        title: "Avance por asignatura"
                        subtitle: "Actividades completadas y tiempo estimado vs. tiempo real registrado"

                        Text {
                            visible: (intelligenceVm.analytics.distribucion_asignaturas || []).length === 0
                            text: "Registra actividades en Tasks para visualizar métricas por asignatura."
                            font.family: Theme.fontBody
                            font.pixelSize: 12
                            color: Theme.textSecondary
                        }

                        Repeater {
                            model: intelligenceVm.analytics.distribucion_asignaturas || []
                            delegate: Rectangle {
                                required property var modelData
                                Layout.fillWidth: true
                                height: 42
                                radius: Theme.radiusSm
                                color: Theme.surfaceSecondary

                                RowLayout {
                                    anchors.fill: parent
                                    anchors.leftMargin: 12
                                    anchors.rightMargin: 12
                                    spacing: 10

                                    Text {
                                        text: modelData.asignatura_label
                                        font.family: Theme.fontBody
                                        font.pixelSize: 12
                                        font.weight: Font.DemiBold
                                        color: Theme.textPrimary
                                        elide: Text.ElideRight
                                        Layout.fillWidth: true
                                    }
                                    Text {
                                        text: modelData.actividades_completadas + "/" + modelData.actividades_total + " act."
                                        font.family: Theme.fontMono
                                        font.pixelSize: 11
                                        color: Theme.textSecondary
                                        Layout.preferredWidth: 74
                                    }
                                    Text {
                                        text: modelData.minutos_registrados + " / " + modelData.minutos_estimados + " min"
                                        font.family: Theme.fontMono
                                        font.pixelSize: 11
                                        color: Theme.textPrimary
                                        Layout.preferredWidth: 112
                                    }
                                    NexoraBadge {
                                        text: Number(modelData.progreso_pct).toFixed(0) + "%"
                                        tone: modelData.progreso_pct >= 100 ? Theme.success : Theme.info
                                    }
                                }
                            }
                        }
                    }

                    Item { height: 12 }
                }
            }

            // =====================================================================
            // TAB 2: SIMULADOR WHAT-IF EN MEMORIA (0 MUTACIONES HASTA APROBAR)
            // =====================================================================
            ScrollView {
                anchors.fill: parent
                visible: root.activeTab === 2
                contentWidth: availableWidth
                clip: true

                ColumnLayout {
                    width: parent.width
                    spacing: Theme.spaceMd

                    NexoraCard {
                        Layout.fillWidth: true
                        title: "Simulador de escenarios (prueba segura)"
                        subtitle: "Prueba cambios de horario o fechas de entrega sin modificar tus datos reales hasta que decidas aplicarlos."

                        RowLayout {
                            Layout.fillWidth: true
                            spacing: 8

                            NexoraButton {
                                text: "1. Cambiar grupo"
                                variant: root.whatIfMode === 0 ? "primary" : "secondary"
                                onClicked: {
                                    root.whatIfMode = 0
                                    root.reloadSwapGroups()
                                }
                            }
                            NexoraButton {
                                text: "2. Mover entrega"
                                variant: root.whatIfMode === 1 ? "primary" : "secondary"
                                onClicked: root.whatIfMode = 1
                            }
                            NexoraButton {
                                text: "3. Actividad hipotética"
                                variant: root.whatIfMode === 2 ? "primary" : "secondary"
                                onClicked: root.whatIfMode = 2
                            }
                        }

                        // Modo 0: Swap de grupo
                        ColumnLayout {
                            visible: root.whatIfMode === 0
                            Layout.fillWidth: true
                            spacing: 8

                            RowLayout {
                                Layout.fillWidth: true
                                spacing: 8
                                Text { text: "Horario:"; font.family: Theme.fontBody; font.pixelSize: 12; color: Theme.textSecondary; Layout.preferredWidth: 120 }
                                NexoraComboBox {
                                    id: whatIfSchedCombo
                                    Layout.fillWidth: true
                                    model: intelligenceVm.whatIfSchedulesCatalog
                                    textRole: "label"
                                    onCurrentIndexChanged: root.reloadSwapGroups()
                                    Component.onCompleted: root.reloadSwapGroups()
                                }
                            }

                            RowLayout {
                                Layout.fillWidth: true
                                spacing: 8
                                Text { text: "Grupo actual:"; font.family: Theme.fontBody; font.pixelSize: 12; color: Theme.textSecondary; Layout.preferredWidth: 120 }
                                NexoraComboBox {
                                    id: whatIfOldGroupCombo
                                    Layout.fillWidth: true
                                    model: root.swapGroupsData.current || []
                                    textRole: "label"
                                }
                            }

                            RowLayout {
                                Layout.fillWidth: true
                                spacing: 8
                                Text { text: "Grupo alternativo:"; font.family: Theme.fontBody; font.pixelSize: 12; color: Theme.textSecondary; Layout.preferredWidth: 120 }
                                NexoraComboBox {
                                    id: whatIfNewGroupCombo
                                    Layout.fillWidth: true
                                    model: root.swapGroupsData.alternatives || []
                                    textRole: "label"
                                }
                            }

                            NexoraButton {
                                text: "Simular cambio de grupo (sin guardar)"
                                variant: "primary"
                                enabled: (intelligenceVm.whatIfSchedulesCatalog || []).length > 0
                                         && (root.swapGroupsData.current || []).length > 0
                                         && (root.swapGroupsData.alternatives || []).length > 0
                                onClicked: {
                                    var sid = intelligenceVm.whatIfSchedulesCatalog[whatIfSchedCombo.currentIndex].id
                                    var oldId = root.swapGroupsData.current[whatIfOldGroupCombo.currentIndex].id
                                    var newId = root.swapGroupsData.alternatives[whatIfNewGroupCombo.currentIndex].id
                                    intelligenceVm.previewSwapGroup(sid, oldId, newId)
                                }
                            }
                        }

                        // Modo 1: Mover entrega
                        ColumnLayout {
                            visible: root.whatIfMode === 1
                            Layout.fillWidth: true
                            spacing: 8

                            RowLayout {
                                Layout.fillWidth: true
                                spacing: 8
                                Text { text: "Actividad:"; font.family: Theme.fontBody; font.pixelSize: 12; color: Theme.textSecondary; Layout.preferredWidth: 120 }
                                NexoraComboBox {
                                    id: whatIfActCombo
                                    Layout.fillWidth: true
                                    model: intelligenceVm.whatIfActivitiesCatalog
                                    textRole: "label"
                                    onCurrentIndexChanged: {
                                        var list = intelligenceVm.whatIfActivitiesCatalog || []
                                        if (currentIndex >= 0 && currentIndex < list.length) {
                                            whatIfNewDateField.text = list[currentIndex].fecha_entrega
                                        }
                                    }
                                }
                            }

                            RowLayout {
                                Layout.fillWidth: true
                                spacing: 8
                                Text { text: "Nueva fecha:"; font.family: Theme.fontBody; font.pixelSize: 12; color: Theme.textSecondary; Layout.preferredWidth: 120 }
                                TextField {
                                    id: whatIfNewDateField
                                    Layout.preferredWidth: 160
                                    placeholderText: "YYYY-MM-DD"
                                    font.family: Theme.fontMono
                                    font.pixelSize: 12
                                    color: Theme.textPrimary
                                    background: Rectangle { radius: Theme.radiusSm; color: Theme.surfaceSecondary; border.width: 1; border.color: Theme.border }
                                }
                                NexoraButton {
                                    text: "Simular nueva entrega"
                                    variant: "primary"
                                    enabled: (intelligenceVm.whatIfActivitiesCatalog || []).length > 0 && whatIfNewDateField.text.length >= 10
                                    onClicked: {
                                        var aid = intelligenceVm.whatIfActivitiesCatalog[whatIfActCombo.currentIndex].id
                                        intelligenceVm.previewMoveDeadline(aid, whatIfNewDateField.text)
                                    }
                                }
                            }
                        }

                        // Modo 2: Insertar actividad hipotética
                        ColumnLayout {
                            visible: root.whatIfMode === 2
                            Layout.fillWidth: true
                            spacing: 8

                            RowLayout {
                                Layout.fillWidth: true
                                spacing: 8
                                TextField {
                                    id: hypoNameField
                                    Layout.fillWidth: true
                                    placeholderText: "Nombre de la actividad hipotética (ej. Taller de Estadística)"
                                    font.family: Theme.fontBody
                                    font.pixelSize: 12
                                    color: Theme.textPrimary
                                    background: Rectangle { radius: Theme.radiusSm; color: Theme.surfaceSecondary; border.width: 1; border.color: Theme.border }
                                }
                                TextField {
                                    id: hypoDateField
                                    Layout.preferredWidth: 130
                                    text: Qt.formatDate(new Date(Date.now() + 5 * 86400000), "yyyy-MM-dd")
                                    placeholderText: "YYYY-MM-DD"
                                    font.family: Theme.fontMono
                                    font.pixelSize: 12
                                    color: Theme.textPrimary
                                    background: Rectangle { radius: Theme.radiusSm; color: Theme.surfaceSecondary; border.width: 1; border.color: Theme.border }
                                }
                                TextField {
                                    id: hypoMinField
                                    Layout.preferredWidth: 90
                                    text: "180"
                                    placeholderText: "Minutos"
                                    font.family: Theme.fontMono
                                    font.pixelSize: 12
                                    color: Theme.textPrimary
                                    background: Rectangle { radius: Theme.radiusSm; color: Theme.surfaceSecondary; border.width: 1; border.color: Theme.border }
                                }
                            }

                            NexoraButton {
                                text: "Simular inserción en calendario (sin guardar)"
                                variant: "primary"
                                onClicked: intelligenceVm.previewHypotheticalActivity(
                                    hypoNameField.text,
                                    hypoDateField.text,
                                    parseInt(hypoMinField.text) || 120
                                )
                            }
                        }
                    }

                    // Resultado de simulacion What-If
                    NexoraCard {
                        Layout.fillWidth: true
                        visible: Boolean(intelligenceVm.whatIfResult.has_result)
                        title: "Impacto simulado (antes vs. después)"
                        subtitle: intelligenceVm.whatIfResult.resumen || ""

                        RowLayout {
                            Layout.fillWidth: true
                            spacing: 10

                            NexoraBadge {
                                text: intelligenceVm.whatIfResult.es_factible ? "Escenario factible" : "Con restricciones / cruces"
                                tone: intelligenceVm.whatIfResult.es_factible ? Theme.success : Theme.warning
                            }
                            NexoraBadge {
                                text: "Δ Ocupación prom.: " + Number(intelligenceVm.whatIfResult.cambio_ocupacion_promedio_pct || 0).toFixed(1) + "%"
                                tone: Theme.info
                            }
                            NexoraBadge {
                                text: "Δ Libre útil: " + (intelligenceVm.whatIfResult.cambio_libre_util_total_min || 0) + " min"
                                tone: Theme.intelligenceAccent
                            }

                            Item { Layout.fillWidth: true }

                            NexoraButton {
                                text: "Descartar"
                                variant: "ghost"
                                onClicked: intelligenceVm.clearWhatIf()
                            }
                            NexoraButton {
                                text: "Aprobar y aplicar escenario"
                                variant: "primary"
                                enabled: Boolean(intelligenceVm.whatIfResult.puede_aplicarse) && !intelligenceVm.busy
                                onClicked: intelligenceVm.applyLastWhatIf()
                            }
                        }

                        // Conflictos o advertencias
                        Repeater {
                            model: intelligenceVm.whatIfResult.conflictos_nuevos || []
                            delegate: Text {
                                required property string modelData
                                Layout.fillWidth: true
                                text: "⚠ Conflicto: " + modelData
                                font.family: Theme.fontBody
                                font.pixelSize: 12
                                color: Theme.error
                                wrapMode: Text.WordWrap
                            }
                        }

                        Repeater {
                            model: intelligenceVm.whatIfResult.advertencias || []
                            delegate: Text {
                                required property string modelData
                                Layout.fillWidth: true
                                text: "• " + modelData
                                font.family: Theme.fontBody
                                font.pixelSize: 12
                                color: Theme.warning
                                wrapMode: Text.WordWrap
                            }
                        }

                        // Deltas diarios
                        Repeater {
                            model: intelligenceVm.whatIfResult.deltas_diarios || []
                            delegate: Rectangle {
                                required property var modelData
                                Layout.fillWidth: true
                                height: 34
                                radius: Theme.radiusSm
                                color: Theme.surfaceSecondary

                                RowLayout {
                                    anchors.fill: parent
                                    anchors.leftMargin: 10
                                    anchors.rightMargin: 10
                                    spacing: 10

                                    Text {
                                        text: modelData.dia_label
                                        font.family: Theme.fontMono
                                        font.pixelSize: 11
                                        font.weight: Font.DemiBold
                                        color: Theme.textPrimary
                                        Layout.preferredWidth: 80
                                    }
                                    Text {
                                        text: "Ocupación: " + Number(modelData.ocupacion_antes_pct).toFixed(0) + "% → " + Number(modelData.ocupacion_despues_pct).toFixed(0) + "%"
                                        font.family: Theme.fontMono
                                        font.pixelSize: 11
                                        color: Theme.textPrimary
                                        Layout.fillWidth: true
                                    }
                                    Text {
                                        text: "Libre útil: " + modelData.libre_util_antes_min + "m → " + modelData.libre_util_despues_min + "m"
                                        font.family: Theme.fontMono
                                        font.pixelSize: 11
                                        color: Theme.textSecondary
                                    }
                                }
                            }
                        }
                    }

                    Item { height: 12 }
                }
            }

            // =====================================================================
            // TAB 3: ESTADO DEL MOTOR IA Y PRESUPUESTO DE TOKENS
            // =====================================================================
            ScrollView {
                anchors.fill: parent
                visible: root.activeTab === 3
                contentWidth: availableWidth
                clip: true

                ColumnLayout {
                    width: parent.width
                    spacing: Theme.spaceMd

                    NexoraCard {
                        Layout.fillWidth: true
                        title: "Estado de Inteligencia Artificial desacoplada"
                        subtitle: "NEXORA funciona sin conexión por defecto. La IA es opcional y nunca cambia tus fechas ni horarios sin tu permiso."

                        RowLayout {
                            Layout.fillWidth: true
                            spacing: 12

                            ColumnLayout {
                                Layout.fillWidth: true
                                spacing: 4
                                Text {
                                    text: "Modo activo: " + root.modeLabel(intelligenceVm.aiMode)
                                    font.family: Theme.fontDisplay
                                    font.pixelSize: 15
                                    font.weight: Font.Bold
                                    color: Theme.textPrimary
                                }
                                Text {
                                    text: intelligenceVm.aiMode === "cloud"
                                          ? ("Proveedor: " + intelligenceVm.cloudProvider.toUpperCase() + " · Modelo: " + intelligenceVm.cloudModel + " · API Key: " + (intelligenceVm.maskedCloudApiKey || "No configurada"))
                                          : (intelligenceVm.aiMode === "local_sidecar"
                                             ? ("Modelo local: " + intelligenceVm.localModelLabel + " · Estado: " + (intelligenceVm.localIsRunning ? "En ejecución" : "En reposo (0 MB RAM)"))
                                             : "Modo sin conexión: no consume memoria adicional ni usa internet.")
                                    font.family: Theme.fontBody
                                    font.pixelSize: 12
                                    color: Theme.textSecondary
                                    wrapMode: Text.WordWrap
                                    Layout.fillWidth: true
                                }
                            }

                            NexoraButton {
                                text: "Configurar IA en Ajustes →"
                                variant: "primary"
                                onClicked: intelligenceVm.openAiSettings()
                            }
                        }
                    }

                    NexoraCard {
                        Layout.fillWidth: true
                        title: "Límite mensual de uso de IA"
                        subtitle: "Controla cuánto puedes usar la IA cada mes. Al llegar al límite, el consumo se detiene automáticamente y la app sigue funcionando con normalidad."

                        RowLayout {
                            Layout.fillWidth: true
                            spacing: 12
                            Text {
                                text: intelligenceVm.tokensUsedMonth.toLocaleString() + " / " + intelligenceVm.monthlyTokenLimit.toLocaleString() + " tokens (" + Number(intelligenceVm.tokensPctUsed).toFixed(1) + "%)"
                                font.family: Theme.fontMono
                                font.pixelSize: 13
                                font.weight: Font.Bold
                                color: intelligenceVm.tokenLimitReached ? Theme.error : Theme.textPrimary
                                Layout.fillWidth: true
                            }
                            NexoraBadge {
                                text: intelligenceVm.tokenCallsMonth + " llamadas este mes"
                                tone: intelligenceVm.tokenLimitReached ? Theme.error : Theme.info
                            }
                        }

                        Rectangle {
                            Layout.fillWidth: true
                            height: 10
                            radius: 5
                            color: Theme.surfaceSecondary
                            Rectangle {
                                width: Math.max(0, Math.min(parent.width, parent.width * (intelligenceVm.tokensPctUsed / 100.0)))
                                height: parent.height
                                radius: 5
                                color: intelligenceVm.tokenLimitReached ? Theme.error : Theme.intelligenceAccent
                            }
                        }
                    }

                    Item { height: 12 }
                }
            }

            // =====================================================================
            // TAB 4: NEXORA ASSISGO (VISTA EXPANDIDA DENTRO DE INTELLIGENCE)
            // =====================================================================
            AssisGoChatPanel {
                anchors.fill: parent
                visible: root.activeTab === 4
                compactMode: false
            }
        }
    }

    // Aviso unico antes de primera invocacion IA en Intelligence
    NexoraPopup {
        id: intelUsageNoticePopup
        modal: true
        focus: true
        anchors.centerIn: Overlay.overlay
        width: 440
        padding: 22

        Overlay.modal: Rectangle { color: Theme.scrim }

        background: Rectangle {
            color: Theme.surfaceElevated
            radius: Theme.radiusLg
            border.width: 1
            border.color: Theme.border
        }

        contentItem: ColumnLayout {
            spacing: 12

            Text {
                text: "Aviso de uso de Inteligencia Artificial"
                font.family: Theme.fontDisplay
                font.pixelSize: 16
                font.weight: Font.Bold
                color: Theme.textPrimary
            }
            Text {
                Layout.fillWidth: true
                text: intelligenceVm.usageNoticeMessage
                font.family: Theme.fontBody
                font.pixelSize: 12
                color: Theme.textSecondary
                wrapMode: Text.WordWrap
            }

            RowLayout {
                Layout.fillWidth: true
                spacing: 8
                Item { Layout.fillWidth: true }
                NexoraButton {
                    text: "Cancelar"
                    variant: "secondary"
                    onClicked: intelUsageNoticePopup.close()
                }
                NexoraButton {
                    text: "Entendido, continuar"
                    variant: "primary"
                    onClicked: {
                        intelligenceVm.acknowledgeUsageNotice()
                        intelUsageNoticePopup.close()
                        intelligenceVm.evaluateRecommendations(true)
                    }
                }
            }
        }
    }
}
