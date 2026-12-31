import QtQuick
import QtQuick.Controls
import QtQuick.Dialogs
import QtQuick.Layouts
import themes 1.0
import components 1.0

ScrollView {
    id: page
    contentWidth: availableWidth
    clip: true
    property string pendingRestoreZipPath: ""
    property string pendingDeleteModelProfile: ""
    property string pendingDeleteApiKeyProviderId: ""
    property string pendingDeleteApiKeyProviderLabel: ""

    Component.onCompleted: settingsVm.refreshStorageUsage()

    function storageCategoryColor(key) {
        if (key === "ai_models") return Theme.primary
        if (key === "attachments") return Theme.info
        if (key === "backups") return Theme.success
        if (key === "cache") return Theme.warning
        return Theme.textSecondary
    }

    ColumnLayout {
        width: page.availableWidth
        spacing: Theme.spaceMd

        Item { height: 4 }

        ColumnLayout {
            Layout.fillWidth: true
            Layout.leftMargin: Theme.spaceLg
            Layout.rightMargin: Theme.spaceLg
            Layout.bottomMargin: Theme.spaceLg
            spacing: Theme.spaceMd

            // Apariencia y tema reactivo en caliente
            NexoraCard {
                objectName: "tutorialSettingsAppearance"
                Layout.fillWidth: true
                title: "Apariencia y animaciones"
                subtitle: "Los cambios se aplican al instante sin reiniciar y se guardan automáticamente"

                RowLayout {
                    Layout.fillWidth: true
                    spacing: 10

                    Text {
                        text: "Modo de tema:"
                        font.family: Theme.fontBody
                        font.pixelSize: 13
                        color: Theme.textPrimary
                        Layout.preferredWidth: 160
                    }

                    NexoraButton {
                        text: "Sistema"
                        variant: themeController.themeMode === "system" ? "primary" : "secondary"
                        onClicked: themeController.setThemeMode("system")
                    }
                    NexoraButton {
                        text: "Claro"
                        variant: themeController.themeMode === "light" ? "primary" : "secondary"
                        onClicked: themeController.setThemeMode("light")
                    }
                    NexoraButton {
                        text: "Oscuro"
                        variant: themeController.themeMode === "dark" ? "primary" : "secondary"
                        onClicked: themeController.setThemeMode("dark")
                    }
                    Item { Layout.fillWidth: true }
                    NexoraBadge {
                        text: "Efectivo: " + (themeController.isDark ? "Oscuro" : "Claro")
                        tone: Theme.info
                    }
                }

                RowLayout {
                    Layout.fillWidth: true
                    spacing: 10

                    Text {
                        text: "Densidad visual:"
                        font.family: Theme.fontBody
                        font.pixelSize: 13
                        color: Theme.textPrimary
                        Layout.preferredWidth: 160
                    }

                    NexoraButton {
                        text: "Cómoda"
                        variant: themeController.uiDensity === "comfortable" ? "primary" : "secondary"
                        onClicked: themeController.setUiDensity("comfortable")
                    }
                    NexoraButton {
                        text: "Compacta"
                        variant: themeController.uiDensity === "compact" ? "primary" : "secondary"
                        onClicked: themeController.setUiDensity("compact")
                    }
                }

                RowLayout {
                    Layout.fillWidth: true
                    spacing: 10

                    Text {
                        text: "Reducir animaciones:"
                        font.family: Theme.fontBody
                        font.pixelSize: 13
                        color: Theme.textPrimary
                        Layout.preferredWidth: 160
                    }

                    Switch {
                        checked: themeController.reducedMotion
                        onToggled: themeController.setReducedMotion(checked)
                    }

                    Text {
                        text: themeController.reducedMotion ? "Activado (transiciones instantáneas)" : "Desactivado (animaciones fluidas)"
                        font.family: Theme.fontBody
                        font.pixelSize: 12
                        color: Theme.textSecondary
                    }
                }
            }

            // Carga diaria y preferencias base
            NexoraCard {
                objectName: "tutorialSettingsDailyLoad"
                Layout.fillWidth: true
                title: "Control de carga diaria y horarios"
                subtitle: "Define cuánto tiempo diario quieres dedicar a estudiar y tus preferencias de horario"

                RowLayout {
                    Layout.fillWidth: true
                    spacing: 10

                    Text {
                        text: "Primer día de la semana:"
                        font.family: Theme.fontBody
                        font.pixelSize: 13
                        color: Theme.textPrimary
                        Layout.preferredWidth: 200
                    }

                    NexoraButton {
                        text: "Domingo"
                        variant: settingsVm.firstDayOfWeek === "sunday" ? "primary" : "secondary"
                        onClicked: settingsVm.setFirstDayOfWeek("sunday")
                    }
                    NexoraButton {
                        text: "Lunes"
                        variant: settingsVm.firstDayOfWeek === "monday" ? "primary" : "secondary"
                        onClicked: settingsVm.setFirstDayOfWeek("monday")
                    }
                }

                RowLayout {
                    Layout.fillWidth: true
                    spacing: 12

                    Text {
                        text: "Tope diario de trabajo (h):"
                        font.family: Theme.fontBody
                        font.pixelSize: 13
                        color: Theme.textPrimary
                        Layout.preferredWidth: 200
                    }

                    NexoraButton {
                        text: "−"
                        implicitWidth: 40
                        variant: "secondary"
                        onClicked: settingsVm.setMaxDailyWorkHours(settingsVm.maxDailyWorkHours - 0.5)
                    }
                    Text {
                        text: settingsVm.maxDailyWorkHours.toFixed(1) + " h"
                        font.family: Theme.fontMono
                        font.pixelSize: 14
                        font.weight: Font.Bold
                        color: Theme.textPrimary
                        horizontalAlignment: Text.AlignHCenter
                        Layout.preferredWidth: 64
                    }
                    NexoraButton {
                        text: "+"
                        implicitWidth: 40
                        variant: "secondary"
                        onClicked: settingsVm.setMaxDailyWorkHours(settingsVm.maxDailyWorkHours + 0.5)
                    }
                }

                RowLayout {
                    Layout.fillWidth: true
                    spacing: 12

                    Text {
                        text: "Sesiones diarias máximas:"
                        font.family: Theme.fontBody
                        font.pixelSize: 13
                        color: Theme.textPrimary
                        Layout.preferredWidth: 200
                    }

                    NexoraButton {
                        text: "−"
                        implicitWidth: 40
                        variant: "secondary"
                        onClicked: settingsVm.setMaxDailySessions(settingsVm.maxDailySessions - 1)
                    }
                    Text {
                        text: String(settingsVm.maxDailySessions)
                        font.family: Theme.fontMono
                        font.pixelSize: 14
                        font.weight: Font.Bold
                        color: Theme.textPrimary
                        horizontalAlignment: Text.AlignHCenter
                        Layout.preferredWidth: 64
                    }
                    NexoraButton {
                        text: "+"
                        implicitWidth: 40
                        variant: "secondary"
                        onClicked: settingsVm.setMaxDailySessions(settingsVm.maxDailySessions + 1)
                    }
                }

                RowLayout {
                    Layout.fillWidth: true
                    spacing: 12

                    Text {
                        text: "Descanso entre sesiones (min):"
                        font.family: Theme.fontBody
                        font.pixelSize: 13
                        color: Theme.textPrimary
                        Layout.preferredWidth: 200
                    }

                    NexoraButton {
                        text: "−"
                        implicitWidth: 40
                        variant: "secondary"
                        onClicked: settingsVm.setBreakMinutes(settingsVm.breakMinutes - 5)
                    }
                    Text {
                        text: settingsVm.breakMinutes + " m"
                        font.family: Theme.fontMono
                        font.pixelSize: 14
                        font.weight: Font.Bold
                        color: Theme.textPrimary
                        horizontalAlignment: Text.AlignHCenter
                        Layout.preferredWidth: 64
                    }
                    NexoraButton {
                        text: "+"
                        implicitWidth: 40
                        variant: "secondary"
                        onClicked: settingsVm.setBreakMinutes(settingsVm.breakMinutes + 5)
                    }
                }

                RowLayout {
                    Layout.fillWidth: true
                    spacing: 12

                    Text {
                        text: "Sesiones consecutivas máx.:"
                        font.family: Theme.fontBody
                        font.pixelSize: 13
                        color: Theme.textPrimary
                        Layout.preferredWidth: 200
                    }

                    NexoraButton {
                        text: "−"
                        implicitWidth: 40
                        variant: "secondary"
                        onClicked: settingsVm.setMaxConsecutiveSessions(settingsVm.maxConsecutiveSessions - 1)
                    }
                    Text {
                        text: String(settingsVm.maxConsecutiveSessions)
                        font.family: Theme.fontMono
                        font.pixelSize: 14
                        font.weight: Font.Bold
                        color: Theme.textPrimary
                        horizontalAlignment: Text.AlignHCenter
                        Layout.preferredWidth: 64
                    }
                    NexoraButton {
                        text: "+"
                        implicitWidth: 40
                        variant: "secondary"
                        onClicked: settingsVm.setMaxConsecutiveSessions(settingsVm.maxConsecutiveSessions + 1)
                    }
                }

                RowLayout {
                    Layout.fillWidth: true
                    spacing: 12

                    Text {
                        text: "Reserva mínima libre (min):"
                        font.family: Theme.fontBody
                        font.pixelSize: 13
                        color: Theme.textPrimary
                        Layout.preferredWidth: 200
                    }

                    NexoraButton {
                        text: "−"
                        implicitWidth: 40
                        variant: "secondary"
                        onClicked: settingsVm.setReservedFreeMinutes(settingsVm.reservedFreeMinutes - 15)
                    }
                    Text {
                        text: settingsVm.reservedFreeMinutes + " m"
                        font.family: Theme.fontMono
                        font.pixelSize: 14
                        font.weight: Font.Bold
                        color: Theme.textPrimary
                        horizontalAlignment: Text.AlignHCenter
                        Layout.preferredWidth: 64
                    }
                    NexoraButton {
                        text: "+"
                        implicitWidth: 40
                        variant: "secondary"
                        onClicked: settingsVm.setReservedFreeMinutes(settingsVm.reservedFreeMinutes + 15)
                    }
                }

                RowLayout {
                    Layout.fillWidth: true
                    spacing: 8

                    Text {
                        text: "Días de descanso:"
                        font.family: Theme.fontBody
                        font.pixelSize: 13
                        color: Theme.textPrimary
                        Layout.preferredWidth: 200
                    }

                    Flow {
                        Layout.fillWidth: true
                        spacing: 6
                        Repeater {
                            model: [
                                { key: "monday", label: "Lun" },
                                { key: "tuesday", label: "Mar" },
                                { key: "wednesday", label: "Mié" },
                                { key: "thursday", label: "Jue" },
                                { key: "friday", label: "Vie" },
                                { key: "saturday", label: "Sáb" },
                                { key: "sunday", label: "Dom" }
                            ]
                            delegate: NexoraButton {
                                required property var modelData
                                readonly property bool isRest: settingsVm.restDays.indexOf(modelData.key) >= 0
                                text: modelData.label
                                variant: isRest ? "primary" : "secondary"
                                onClicked: settingsVm.toggleRestDay(modelData.key)
                            }
                        }
                    }
                }

                ColumnLayout {
                    Layout.fillWidth: true
                    spacing: 6

                    Text {
                        text: "Ventanas de estudio preferidas:"
                        font.family: Theme.fontBody
                        font.pixelSize: 13
                        color: Theme.textPrimary
                    }

                    Flow {
                        Layout.fillWidth: true
                        spacing: 6
                        Repeater {
                            model: settingsVm.preferredStudyWindows
                            delegate: NexoraButton {
                                required property int index
                                required property var modelData
                                text: modelData.start + " – " + modelData.end + "  ×"
                                variant: "secondary"
                                onClicked: settingsVm.removePreferredStudyWindow(index)
                            }
                        }
                    }

                    RowLayout {
                        spacing: 8
                        TextField {
                            id: prefWinStart
                            text: "18:30"
                            Layout.preferredWidth: 74
                            font.family: Theme.fontMono
                            font.pixelSize: 12
                            color: Theme.textPrimary
                            background: Rectangle { radius: Theme.radiusSm; color: Theme.surfaceSecondary; border.width: 1; border.color: Theme.border }
                        }
                        Text { text: "a"; font.family: Theme.fontBody; font.pixelSize: 12; color: Theme.textSecondary }
                        TextField {
                            id: prefWinEnd
                            text: "20:30"
                            Layout.preferredWidth: 74
                            font.family: Theme.fontMono
                            font.pixelSize: 12
                            color: Theme.textPrimary
                            background: Rectangle { radius: Theme.radiusSm; color: Theme.surfaceSecondary; border.width: 1; border.color: Theme.border }
                        }
                        NexoraButton {
                            text: "+ Añadir ventana"
                            variant: "secondary"
                            onClicked: settingsVm.addPreferredStudyWindow(prefWinStart.text, prefWinEnd.text)
                        }
                    }
                }
            }

            // Inteligencia Artificial (Fase 5 — 3 modos mutuamente excluyentes)
            NexoraCard {
                id: aiSettingsCard
                objectName: "tutorialSettingsAI"
                Layout.fillWidth: true
                title: "Inteligencia Artificial (opcional y desacoplada)"
                subtitle: "Elige un modo de IA: Desactivada (sin conexión), IA en tu equipo en 1 clic o IA en la Nube con tu clave personal guardada de forma segura."

                property string selectedPanelMode: intelligenceVm.aiMode
                property string selectedLocalProfile: intelligenceVm.localRamProfile
                property int selectedCloudIndex: {
                    var presets = intelligenceVm.cloudPresets || []
                    for (var i = 0; i < presets.length; i++) {
                        if (presets[i].id === intelligenceVm.cloudProvider) return i
                    }
                    return 0
                }
                property bool showCloudAdvanced: false
                property bool showSystemPromptEditor: false
                property var cloudModelsList: []
                property bool cloudUsingManualModel: false

                function refreshCloudModelsForIndex(idx) {
                    var presets = intelligenceVm.cloudPresets || []
                    var p = (idx >= 0 && idx < presets.length) ? presets[idx] : null
                    if (!p) {
                        cloudModelsList = []
                        cloudUsingManualModel = true
                        return
                    }
                    if (p.id === "custom") {
                        cloudModelsList = []
                        cloudUsingManualModel = true
                        cloudModelField.text = intelligenceVm.cloudProvider === "custom" ? intelligenceVm.cloudModel : ""
                        return
                    }
                    var list = intelligenceVm.getModelsForProvider(p.id)
                    cloudModelsList = list
                    var desired = (p.id === intelligenceVm.cloudProvider && intelligenceVm.cloudModel.length > 0)
                                  ? intelligenceVm.cloudModel
                                  : p.defaultModel
                    var foundIdx = list.indexOf(desired)
                    if (foundIdx >= 0) {
                        cloudModelCombo.currentIndex = foundIdx
                        cloudUsingManualModel = false
                        cloudModelField.text = desired
                    } else {
                        cloudModelCombo.currentIndex = Math.max(0, list.length - 1)
                        cloudUsingManualModel = true
                        cloudModelField.text = desired
                    }
                }

                Component.onCompleted: refreshCloudModelsForIndex(selectedCloudIndex)

                Connections {
                    target: intelligenceVm
                    function onAiConfigChanged() {
                        aiSettingsCard.selectedPanelMode = intelligenceVm.aiMode
                        aiSettingsCard.selectedLocalProfile = intelligenceVm.localRamProfile
                        aiSettingsCard.refreshCloudModelsForIndex(cloudProviderCombo.currentIndex)
                    }
                }

                // Selector de los 3 modos mutuamente excluyentes
                RowLayout {
                    Layout.fillWidth: true
                    spacing: 8

                    NexoraButton {
                        text: "Desactivada (Sin conexión)"
                        variant: aiSettingsCard.selectedPanelMode === "disabled" ? "primary" : "secondary"
                        onClicked: {
                            aiSettingsCard.selectedPanelMode = "disabled"
                            intelligenceVm.setModeDisabled()
                        }
                    }
                    NexoraButton {
                        text: "IA Local (1-Clic)"
                        variant: aiSettingsCard.selectedPanelMode === "local_sidecar" ? "primary" : "secondary"
                        onClicked: aiSettingsCard.selectedPanelMode = "local_sidecar"
                    }
                    NexoraButton {
                        text: "IA en la Nube"
                        variant: aiSettingsCard.selectedPanelMode === "cloud" ? "primary" : "secondary"
                        onClicked: aiSettingsCard.selectedPanelMode = "cloud"
                    }

                    Item { Layout.fillWidth: true }

                    NexoraBadge {
                        text: intelligenceVm.aiMode === "cloud"
                              ? ("Activo: Cloud (" + intelligenceVm.cloudProvider.toUpperCase() + ")")
                              : (intelligenceVm.aiMode === "local_sidecar"
                                 ? "Activo: IA Local"
                                 : "Activo: Determinista")
                        tone: intelligenceVm.aiEnabled ? Theme.intelligenceAccent : Theme.info
                    }
                }

                // Panel Modo 0: Desactivada
                Rectangle {
                    visible: aiSettingsCard.selectedPanelMode === "disabled"
                    Layout.fillWidth: true
                    implicitHeight: disabledInfoCol.implicitHeight + 20
                    radius: Theme.radiusSm
                    color: Theme.surfaceSecondary

                    ColumnLayout {
                        id: disabledInfoCol
                        anchors.fill: parent
                        anchors.margins: 10
                        spacing: 4
                        Text {
                            text: "Modo sin conexión activo (sin IA)"
                            font.family: Theme.fontDisplay
                            font.pixelSize: 13
                            font.weight: Font.DemiBold
                            color: Theme.textPrimary
                        }
                        Text {
                            Layout.fillWidth: true
                            text: "No ocupa espacio ni memoria adicional y no usa internet. Todas las funciones de horarios, calendario, tareas, recomendaciones, productividad y simulador funcionan al 100% sin IA."
                            font.family: Theme.fontBody
                            font.pixelSize: 12
                            color: Theme.textSecondary
                            wrapMode: Text.WordWrap
                        }
                    }
                }

                // Panel Modo 1: IA Local (llama-server.exe + Qwen 2.5 GGUF)
                Rectangle {
                    visible: aiSettingsCard.selectedPanelMode === "local_sidecar"
                    Layout.fillWidth: true
                    implicitHeight: localAiCol.implicitHeight + 24
                    radius: Theme.radiusSm
                    color: Theme.surfaceSecondary

                    ColumnLayout {
                        id: localAiCol
                        anchors.fill: parent
                        anchors.margins: 12
                        spacing: 10

                        RowLayout {
                            Layout.fillWidth: true
                            spacing: 8
                            Text {
                                text: "Memoria del equipo: " + Number(intelligenceVm.localRamGb).toFixed(1) + " GB · Modelo recomendado: " + intelligenceVm.localModelLabel
                                font.family: Theme.fontBody
                                font.pixelSize: 12
                                font.weight: Font.DemiBold
                                color: Theme.textPrimary
                                wrapMode: Text.WordWrap
                                Layout.fillWidth: true
                            }
                            NexoraBadge {
                                text: intelligenceVm.localBinaryInstalled && intelligenceVm.localModelInstalled
                                      ? (intelligenceVm.localIsRunning ? "Ejecutando" : "Instalado (0 MB idle)")
                                      : "No instalado"
                                tone: intelligenceVm.localBinaryInstalled && intelligenceVm.localModelInstalled ? Theme.success : Theme.warning
                            }
                        }

                        RowLayout {
                            Layout.fillWidth: true
                            spacing: 8
                            Text {
                                text: "Perfil de modelo:"
                                font.family: Theme.fontBody
                                font.pixelSize: 12
                                color: Theme.textSecondary
                                Layout.preferredWidth: 140
                            }
                            NexoraButton {
                                text: "Automático"
                                variant: aiSettingsCard.selectedLocalProfile === "auto" ? "primary" : "secondary"
                                onClicked: aiSettingsCard.selectedLocalProfile = "auto"
                            }
                            NexoraButton {
                                text: "Eco (0.5B · ~397 MB)"
                                variant: aiSettingsCard.selectedLocalProfile === "eco" ? "primary" : "secondary"
                                onClicked: aiSettingsCard.selectedLocalProfile = "eco"
                            }
                            NexoraButton {
                                text: "Estándar (1.5B · ~1.1 GB)"
                                variant: aiSettingsCard.selectedLocalProfile === "standard" ? "primary" : "secondary"
                                onClicked: aiSettingsCard.selectedLocalProfile = "standard"
                            }
                        }

                        // Progreso de descarga resumible
                        ColumnLayout {
                            visible: intelligenceVm.localDownloading
                            Layout.fillWidth: true
                            spacing: 4
                            Text {
                                text: intelligenceVm.localDownloadStage + " (" + intelligenceVm.localDownloadProgress + "%)"
                                font.family: Theme.fontMono
                                font.pixelSize: 11
                                color: Theme.primary
                            }
                            Rectangle {
                                Layout.fillWidth: true
                                height: 8
                                radius: 4
                                color: Theme.border
                                Rectangle {
                                    width: parent.width * (intelligenceVm.localDownloadProgress / 100.0)
                                    height: parent.height
                                    radius: 4
                                    color: Theme.primary
                                }
                            }
                        }

                        RowLayout {
                            Layout.fillWidth: true
                            spacing: 8

                            NexoraButton {
                                text: "Descargar e instalar (1 clic)"
                                variant: "primary"
                                enabled: !intelligenceVm.localDownloading && !intelligenceVm.busy
                                onClicked: intelligenceVm.downloadLocalSidecar(aiSettingsCard.selectedLocalProfile)
                            }
                            NexoraButton {
                                text: "Activar IA Local"
                                variant: "secondary"
                                enabled: intelligenceVm.localBinaryInstalled && intelligenceVm.localModelInstalled && !intelligenceVm.localDownloading
                                onClicked: intelligenceVm.activateLocalSidecar(aiSettingsCard.selectedLocalProfile, intelligenceVm.localIdleShutdownSeconds)
                            }
                            NexoraButton {
                                visible: intelligenceVm.localIsRunning
                                text: "Detener motor"
                                variant: "ghost"
                                onClicked: intelligenceVm.stopLocalSidecar()
                            }
                            NexoraButton {
                                visible: intelligenceVm.localModelInstalled
                                text: "Eliminar modelo"
                                variant: "danger"
                                onClicked: {
                                    page.pendingDeleteModelProfile = aiSettingsCard.selectedLocalProfile
                                    confirmDeleteLocalModelPopup.open()
                                }
                            }
                        }
                    }
                }

                // Panel Modo 2: IA en la Nube (UX corta estilo Make.com + verificacion 0-token)
                Rectangle {
                    visible: aiSettingsCard.selectedPanelMode === "cloud"
                    Layout.fillWidth: true
                    implicitHeight: cloudAiCol.implicitHeight + 24
                    radius: Theme.radiusSm
                    color: Theme.surfaceSecondary

                    ColumnLayout {
                        id: cloudAiCol
                        anchors.fill: parent
                        anchors.margins: 12
                        spacing: 10

                        RowLayout {
                            Layout.fillWidth: true
                            spacing: 8
                            Text {
                                text: "Proveedor:"
                                font.family: Theme.fontBody
                                font.pixelSize: 12
                                color: Theme.textPrimary
                                Layout.preferredWidth: 140
                            }
                            NexoraComboBox {
                                id: cloudProviderCombo
                                Layout.fillWidth: true
                                model: intelligenceVm.cloudPresets
                                textRole: "label"
                                currentIndex: aiSettingsCard.selectedCloudIndex
                                onCurrentIndexChanged: {
                                    aiSettingsCard.selectedCloudIndex = currentIndex
                                    aiSettingsCard.refreshCloudModelsForIndex(currentIndex)
                                    cloudApiKeyField.text = ""
                                }
                            }
                        }

                        RowLayout {
                            visible: !(intelligenceVm.cloudPresets[cloudProviderCombo.currentIndex] && intelligenceVm.cloudPresets[cloudProviderCombo.currentIndex].id === "custom")
                            Layout.fillWidth: true
                            spacing: 8
                            Text {
                                text: "Modelo:"
                                font.family: Theme.fontBody
                                font.pixelSize: 12
                                color: Theme.textPrimary
                                Layout.preferredWidth: 140
                            }
                            NexoraComboBox {
                                id: cloudModelCombo
                                Layout.fillWidth: true
                                model: aiSettingsCard.cloudModelsList
                                onCurrentIndexChanged: {
                                    if (currentIndex < 0 || currentIndex >= aiSettingsCard.cloudModelsList.length) return
                                    var picked = aiSettingsCard.cloudModelsList[currentIndex]
                                    if (picked === "Otro modelo (escribir manualmente)...") {
                                        aiSettingsCard.cloudUsingManualModel = true
                                    } else {
                                        aiSettingsCard.cloudUsingManualModel = false
                                        cloudModelField.text = picked
                                    }
                                }
                            }
                        }

                        RowLayout {
                            visible: aiSettingsCard.cloudUsingManualModel || (intelligenceVm.cloudPresets[cloudProviderCombo.currentIndex] && intelligenceVm.cloudPresets[cloudProviderCombo.currentIndex].id === "custom")
                            Layout.fillWidth: true
                            spacing: 8
                            Text {
                                text: "Modelo manual:"
                                font.family: Theme.fontBody
                                font.pixelSize: 12
                                color: Theme.textSecondary
                                Layout.preferredWidth: 140
                            }
                            TextField {
                                id: cloudModelField
                                Layout.fillWidth: true
                                text: intelligenceVm.cloudModel
                                placeholderText: "Escribe el ID exacto del modelo (ej. gemini-2.5-flash)"
                                font.family: Theme.fontMono
                                font.pixelSize: 12
                                color: Theme.textPrimary
                                background: Rectangle { radius: Theme.radiusSm; color: Theme.surface; border.width: 1; border.color: Theme.border }
                            }
                        }

                        // Guia visual paso a paso + enlace directo oficial (consistente con Sync)
                        Rectangle {
                            id: aiGuideBox
                            Layout.fillWidth: true
                            readonly property var activePreset: intelligenceVm.cloudPresets[cloudProviderCombo.currentIndex]
                            visible: Boolean(activePreset && activePreset.setupSteps && activePreset.setupSteps.length > 0)
                            implicitHeight: aiGuideCol.implicitHeight + 20
                            radius: Theme.radiusMd
                            color: Theme.surface
                            border.width: 1
                            border.color: Theme.border

                            ColumnLayout {
                                id: aiGuideCol
                                anchors.left: parent.left
                                anchors.right: parent.right
                                anchors.top: parent.top
                                anchors.margins: 10
                                spacing: 7

                                RowLayout {
                                    Layout.fillWidth: true
                                    spacing: 8
                                    NexoraBadge {
                                        text: "Paso a paso"
                                        tone: Theme.intelligenceAccent
                                    }
                                    Text {
                                        Layout.fillWidth: true
                                        text: "Cómo obtener tu clave de acceso en " + (aiGuideBox.activePreset ? aiGuideBox.activePreset.label : "")
                                        font.family: Theme.fontDisplay
                                        font.pixelSize: 12
                                        font.weight: Font.DemiBold
                                        color: Theme.textPrimary
                                        elide: Text.ElideRight
                                    }
                                    NexoraBadge {
                                        visible: Boolean(aiGuideBox.activePreset && aiGuideBox.activePreset.freeTierBadge)
                                        text: aiGuideBox.activePreset ? aiGuideBox.activePreset.freeTierBadge : ""
                                        tone: (aiGuideBox.activePreset && aiGuideBox.activePreset.hasFreeTier) ? Theme.success : Theme.info
                                    }
                                    NexoraButton {
                                        visible: Boolean(aiGuideBox.activePreset && aiGuideBox.activePreset.apiKeyUrl && aiGuideBox.activePreset.apiKeyUrl.length > 0)
                                        text: "Abrir sitio oficial →"
                                        variant: "secondary"
                                        onClicked: {
                                            if (aiGuideBox.activePreset && aiGuideBox.activePreset.apiKeyUrl)
                                                Qt.openUrlExternally(aiGuideBox.activePreset.apiKeyUrl)
                                        }
                                    }
                                }

                                Repeater {
                                    model: (aiGuideBox.activePreset && aiGuideBox.activePreset.setupSteps) ? aiGuideBox.activePreset.setupSteps : []
                                    delegate: RowLayout {
                                        required property int index
                                        required property string modelData
                                        Layout.fillWidth: true
                                        spacing: 8

                                        Rectangle {
                                            width: 20
                                            height: 20
                                            radius: 10
                                            color: Theme.primary
                                            Layout.alignment: Qt.AlignTop
                                            Text {
                                                anchors.centerIn: parent
                                                text: String(index + 1)
                                                font.family: Theme.fontMono
                                                font.pixelSize: 10
                                                font.weight: Font.Bold
                                                color: Theme.primaryContrast
                                            }
                                        }

                                        Text {
                                            Layout.fillWidth: true
                                            text: modelData
                                            font.family: Theme.fontBody
                                            font.pixelSize: 12
                                            color: Theme.textPrimary
                                            wrapMode: Text.WordWrap
                                        }
                                    }
                                }
                            }
                        }

                        RowLayout {
                            Layout.fillWidth: true
                            spacing: 8
                            Text {
                                text: "Nombre conexión:"
                                font.family: Theme.fontBody
                                font.pixelSize: 12
                                color: Theme.textPrimary
                                Layout.preferredWidth: 140
                            }
                            TextField {
                                id: cloudConnNameField
                                Layout.fillWidth: true
                                text: intelligenceVm.cloudConnectionName || "Mi conexión IA"
                                placeholderText: "Ej. Mi Google Gemini"
                                font.family: Theme.fontBody
                                font.pixelSize: 12
                                color: Theme.textPrimary
                                background: Rectangle { radius: Theme.radiusSm; color: Theme.surface; border.width: 1; border.color: Theme.border }
                            }
                        }

                        RowLayout {
                            Layout.fillWidth: true
                            spacing: 8
                            Text {
                                text: "Clave de acceso (segura):"
                                font.family: Theme.fontBody
                                font.pixelSize: 12
                                color: Theme.textPrimary
                                Layout.preferredWidth: 140
                            }
                            TextField {
                                id: cloudApiKeyField
                                Layout.fillWidth: true
                                echoMode: TextInput.Password
                                placeholderText: {
                                    var p = intelligenceVm.cloudPresets[cloudProviderCombo.currentIndex]
                                    var masked = p ? intelligenceVm.getMaskedApiKeyForProvider(p.id) : ""
                                    return masked.length > 0 ? (masked + " (deja vacío para conservar)") : "Pega tu API Key aquí (solo escritura)"
                                }
                                font.family: Theme.fontMono
                                font.pixelSize: 12
                                color: Theme.textPrimary
                                placeholderTextColor: Theme.textSecondary
                                background: Rectangle { radius: Theme.radiusSm; color: Theme.surface; border.width: 1; border.color: Theme.border }
                            }
                        }

                        RowLayout {
                            Layout.fillWidth: true
                            spacing: 8
                            NexoraButton {
                                visible: Boolean(intelligenceVm.cloudPresets[cloudProviderCombo.currentIndex] && intelligenceVm.cloudPresets[cloudProviderCombo.currentIndex].id === "custom")
                                text: aiSettingsCard.showCloudAdvanced ? "▾ Ocultar URL avanzada" : "▸ Configurar Base URL (HTTPS)"
                                variant: "ghost"
                                onClicked: aiSettingsCard.showCloudAdvanced = !aiSettingsCard.showCloudAdvanced
                            }
                            Text {
                                Layout.fillWidth: true
                                text: {
                                    var p = intelligenceVm.cloudPresets[cloudProviderCombo.currentIndex]
                                    return p ? p.docsHint : ""
                                }
                                font.family: Theme.fontBody
                                font.pixelSize: 11
                                color: Theme.textSecondary
                                wrapMode: Text.WordWrap
                            }
                        }

                        ColumnLayout {
                            visible: Boolean(intelligenceVm.cloudPresets[cloudProviderCombo.currentIndex] && intelligenceVm.cloudPresets[cloudProviderCombo.currentIndex].id === "custom")
                            Layout.fillWidth: true
                            spacing: 6

                            RowLayout {
                                Layout.fillWidth: true
                                spacing: 8
                                Text { text: "Dirección del servidor (HTTPS):"; font.family: Theme.fontBody; font.pixelSize: 12; color: Theme.textSecondary; Layout.preferredWidth: 140 }
                                TextField {
                                    id: cloudBaseUrlField
                                    Layout.fillWidth: true
                                    text: intelligenceVm.cloudCustomBaseUrl
                                    placeholderText: "https://tu-servidor.ejemplo/v1"
                                    font.family: Theme.fontMono
                                    font.pixelSize: 12
                                    color: Theme.textPrimary
                                    background: Rectangle { radius: Theme.radiusSm; color: Theme.surface; border.width: 1; border.color: Theme.border }
                                }
                            }
                        }

                        RowLayout {
                            Layout.fillWidth: true
                            spacing: 8

                            NexoraButton {
                                text: "Guardar y probar conexión (0 tokens)"
                                variant: "primary"
                                enabled: !intelligenceVm.busy
                                onClicked: {
                                    var p = intelligenceVm.cloudPresets[cloudProviderCombo.currentIndex]
                                    if (!p) return
                                    intelligenceVm.saveAndTestCloudConnection(
                                        p.id,
                                        cloudConnNameField.text,
                                        cloudApiKeyField.text,
                                        cloudModelField.text,
                                        cloudBaseUrlField.text
                                    )
                                    cloudApiKeyField.text = ""
                                }
                            }

                            NexoraButton {
                                text: "Borrar clave"
                                variant: "danger"
                                onClicked: {
                                    var p = intelligenceVm.cloudPresets[cloudProviderCombo.currentIndex]
                                    if (p) {
                                        page.pendingDeleteApiKeyProviderId = p.id
                                        page.pendingDeleteApiKeyProviderLabel = p.label
                                        confirmDeleteApiKeyPopup.open()
                                    }
                                }
                            }

                            Item { Layout.fillWidth: true }

                            NexoraBadge {
                                visible: Boolean(intelligenceVm.lastConnectionTest.tested)
                                text: intelligenceVm.lastConnectionTest.ok ? "Verificada (0 tokens)" : "Error de conexión"
                                tone: intelligenceVm.lastConnectionTest.ok ? Theme.success : Theme.error
                            }
                        }
                    }
                }

                // Gobernanza y presupuesto mensual de tokens
                RowLayout {
                    Layout.fillWidth: true
                    spacing: 10

                    Text {
                        text: "Tope mensual de tokens:"
                        font.family: Theme.fontBody
                        font.pixelSize: 12
                        color: Theme.textPrimary
                        Layout.preferredWidth: 160
                    }

                    Repeater {
                        model: [50000, 200000, 500000, 1000000]
                        delegate: NexoraButton {
                            required property int modelData
                            text: (modelData / 1000) + "k"
                            variant: intelligenceVm.monthlyTokenLimit === modelData ? "primary" : "secondary"
                            onClicked: intelligenceVm.updateGovernance(modelData, intelligenceVm.proactiveRecommendationsEnabled)
                        }
                    }

                    Item { Layout.fillWidth: true }

                    Switch {
                        checked: intelligenceVm.proactiveRecommendationsEnabled
                        onToggled: intelligenceVm.updateGovernance(intelligenceVm.monthlyTokenLimit, checked)
                    }
                    Text {
                        text: "Recomendaciones proactivas"
                        font.family: Theme.fontBody
                        font.pixelSize: 12
                        color: Theme.textSecondary
                    }
                }

                // System Prompt opcional personalizable (enviado en messages[0] role="system")
                ColumnLayout {
                    Layout.fillWidth: true
                    spacing: 8

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 8
                        NexoraButton {
                            text: aiSettingsCard.showSystemPromptEditor
                                  ? "▾ Ocultar System Prompt personalizado"
                                  : "▸ Personalidad y System Prompt (opcional)"
                            variant: "ghost"
                            onClicked: aiSettingsCard.showSystemPromptEditor = !aiSettingsCard.showSystemPromptEditor
                        }
                        NexoraBadge {
                            text: intelligenceVm.customSystemPrompt.length > 0 ? "Personalizado" : "Plantilla NEXORA"
                            tone: intelligenceVm.customSystemPrompt.length > 0 ? Theme.intelligenceAccent : Theme.info
                        }
                        Item { Layout.fillWidth: true }
                    }

                    Rectangle {
                        visible: aiSettingsCard.showSystemPromptEditor
                        Layout.fillWidth: true
                        implicitHeight: sysPromptCol.implicitHeight + 20
                        radius: Theme.radiusSm
                        color: Theme.surfaceSecondary

                        ColumnLayout {
                            id: sysPromptCol
                            anchors.fill: parent
                            anchors.margins: 10
                            spacing: 8

                            Text {
                                Layout.fillWidth: true
                                text: "Define el estilo y comportamiento del asistente. Si lo dejas vacío, NEXORA usará su configuración predeterminada (tono cercano, claro y sin inventar datos ni horarios)."
                                font.family: Theme.fontBody
                                font.pixelSize: 11
                                color: Theme.textSecondary
                                wrapMode: Text.WordWrap
                            }

                            ScrollView {
                                Layout.fillWidth: true
                                Layout.preferredHeight: 115
                                clip: true

                                TextArea {
                                    id: customSystemPromptArea
                                    readonly property int maxChars: 4000
                                    text: intelligenceVm.customSystemPrompt
                                    placeholderText: "Opcional: escribe aquí instrucciones de tono o estilo para la IA (vacío = plantilla NEXORA predeterminada)..."
                                    font.family: Theme.fontBody
                                    font.pixelSize: 12
                                    color: Theme.textPrimary
                                    placeholderTextColor: Theme.textSecondary
                                    wrapMode: TextArea.Wrap
                                    onTextChanged: {
                                        if (text.length > maxChars) {
                                            var prevPos = cursorPosition
                                            text = text.substring(0, maxChars)
                                            cursorPosition = Math.min(prevPos, maxChars)
                                        }
                                    }
                                    background: Rectangle {
                                        radius: Theme.radiusSm
                                        color: Theme.surface
                                        border.width: 1
                                        border.color: customSystemPromptArea.text.length >= customSystemPromptArea.maxChars
                                                      ? Theme.error
                                                      : (parent.activeFocus ? Theme.focus : Theme.border)
                                    }
                                }
                            }

                            RowLayout {
                                Layout.fillWidth: true
                                spacing: 8
                                Text {
                                    text: customSystemPromptArea.text.length + " / " + customSystemPromptArea.maxChars + " caracteres"
                                          + (customSystemPromptArea.text.length >= customSystemPromptArea.maxChars ? " · Límite alcanzado" : "")
                                    font.family: Theme.fontMono
                                    font.pixelSize: 11
                                    font.weight: customSystemPromptArea.text.length >= 3600 ? Font.DemiBold : Font.Normal
                                    color: customSystemPromptArea.text.length >= customSystemPromptArea.maxChars
                                           ? Theme.error
                                           : (customSystemPromptArea.text.length >= 3600 ? Theme.warning : Theme.textSecondary)
                                }
                                Item { Layout.fillWidth: true }
                            }

                            RowLayout {
                                Layout.fillWidth: true
                                spacing: 8

                                NexoraButton {
                                    text: "Cargar estilo recomendado de NEXORA"
                                    variant: "secondary"
                                    onClicked: customSystemPromptArea.text = intelligenceVm.defaultSystemPrompt
                                }
                                NexoraButton {
                                    text: "Restaurar por defecto"
                                    variant: "ghost"
                                    onClicked: {
                                        customSystemPromptArea.text = ""
                                        intelligenceVm.saveCustomSystemPrompt("")
                                    }
                                }
                                Item { Layout.fillWidth: true }
                                NexoraButton {
                                    text: "Guardar instrucciones"
                                    variant: "primary"
                                    onClicked: intelligenceVm.saveCustomSystemPrompt(customSystemPromptArea.text)
                                }
                            }
                        }
                    }
                }
            }

            // Ejecución en segundo plano (Bandeja del sistema) y recordatorios locales
            NexoraCard {
                objectName: "tutorialSettingsNotifications"
                Layout.fillWidth: true
                title: "Segundo plano y recordatorios locales"
                subtitle: "Mantén NEXORA activa en la bandeja de Windows y recibe recordatorios sin conexión de tus clases, sesiones y entregas"

                RowLayout {
                    Layout.fillWidth: true
                    spacing: 10
                    Text {
                        text: "Iniciar automáticamente con Windows:"
                        font.family: Theme.fontBody
                        font.pixelSize: 13
                        color: Theme.textPrimary
                        Layout.preferredWidth: 240
                    }
                    Switch {
                        checked: settingsVm.startWithWindows
                        onToggled: settingsVm.setStartWithWindows(checked)
                    }
                    Text {
                        text: settingsVm.startWithWindows
                              ? "NEXORA se abrirá automáticamente al encender el equipo"
                              : "Desactivado (solo se abre manualmente)"
                        font.family: Theme.fontBody
                        font.pixelSize: 12
                        color: Theme.textSecondary
                        Layout.fillWidth: true
                        wrapMode: Text.WordWrap
                    }
                }

                RowLayout {
                    Layout.fillWidth: true
                    spacing: 10
                    Text {
                        text: "Minimizar a la bandeja al cerrar (X):"
                        font.family: Theme.fontBody
                        font.pixelSize: 13
                        color: Theme.textPrimary
                        Layout.preferredWidth: 240
                    }
                    Switch {
                        checked: settingsVm.minimizeToTrayOnClose
                        onToggled: settingsVm.setMinimizeToTrayOnClose(checked)
                    }
                    Text {
                        text: settingsVm.minimizeToTrayOnClose
                              ? "Al cerrar con X seguirá activa junto al reloj de Windows"
                              : "Al cerrar con X pedirá confirmación para salir"
                        font.family: Theme.fontBody
                        font.pixelSize: 12
                        color: Theme.textSecondary
                        Layout.fillWidth: true
                        wrapMode: Text.WordWrap
                    }
                }

                RowLayout {
                    Layout.fillWidth: true
                    spacing: 10
                    Text {
                        text: "Recordatorios locales automáticos:"
                        font.family: Theme.fontBody
                        font.pixelSize: 13
                        color: Theme.textPrimary
                        Layout.preferredWidth: 240
                    }
                    Switch {
                        checked: settingsVm.desktopRemindersEnabled
                        onToggled: settingsVm.setDesktopRemindersEnabled(checked)
                    }
                    Text {
                        text: settingsVm.desktopRemindersEnabled
                              ? "Activos para clases, sesiones de estudio y entregas"
                              : "Desactivados"
                        font.family: Theme.fontBody
                        font.pixelSize: 12
                        color: Theme.textSecondary
                    }
                }

                RowLayout {
                    Layout.fillWidth: true
                    spacing: 10
                    Text {
                        text: "Pausar notificaciones:"
                        font.family: Theme.fontBody
                        font.pixelSize: 13
                        color: Theme.textPrimary
                        Layout.preferredWidth: 240
                    }
                    Switch {
                        checked: settingsVm.notificationsPaused
                        onToggled: settingsVm.setNotificationsPaused(checked)
                    }
                    NexoraBadge {
                        text: settingsVm.notificationsPaused ? "Pausadas" : "Activas"
                        tone: settingsVm.notificationsPaused ? Theme.warning : Theme.success
                    }
                }

                RowLayout {
                    Layout.fillWidth: true
                    spacing: 8
                    Text {
                        text: "Anticipación del recordatorio:"
                        font.family: Theme.fontBody
                        font.pixelSize: 13
                        color: Theme.textPrimary
                        Layout.preferredWidth: 240
                    }
                    Repeater {
                        model: [5, 10, 15, 30, 60]
                        delegate: NexoraButton {
                            required property int modelData
                            text: modelData + " min"
                            variant: settingsVm.reminderLeadMinutes === modelData ? "primary" : "secondary"
                            onClicked: settingsVm.setReminderLeadMinutes(modelData)
                        }
                    }
                }
            }

            // Gestión e información de almacenamiento real (v1.4.6)
            NexoraCard {
                objectName: "settingsStorageCard"
                Layout.fillWidth: true
                title: "Gestión e información de almacenamiento"
                subtitle: "Consulta el espacio real ocupado por NEXORA por categoría y el espacio disponible en disco"

                RowLayout {
                    Layout.fillWidth: true
                    spacing: 12

                    Rectangle {
                        Layout.fillWidth: true
                        implicitHeight: 74
                        radius: Theme.radiusMd
                        color: Theme.surface
                        border.width: 1
                        border.color: Theme.border

                        ColumnLayout {
                            anchors.fill: parent
                            anchors.margins: 12
                            spacing: 2

                            Text {
                                text: "Espacio usado por NEXORA"
                                font.family: Theme.fontBody
                                font.pixelSize: 11
                                color: Theme.textSecondary
                            }
                            Text {
                                objectName: "storageTotalLabelText"
                                text: settingsVm.storageLoading && !settingsVm.storageLoaded
                                      ? "Calculando..."
                                      : settingsVm.storageTotalLabel
                                font.family: Theme.fontDisplay
                                font.pixelSize: 18
                                font.weight: Font.Bold
                                color: Theme.textPrimary
                            }
                            Text {
                                text: settingsVm.storageLoaded
                                      ? (settingsVm.storageTotalFiles + " archivo(s) contabilizados sin duplicados")
                                      : "Analizando almacenamiento local en segundo plano..."
                                font.family: Theme.fontBody
                                font.pixelSize: 10
                                color: Theme.textSecondary
                                elide: Text.ElideRight
                                Layout.fillWidth: true
                            }
                        }
                    }

                    Rectangle {
                        Layout.fillWidth: true
                        implicitHeight: 74
                        radius: Theme.radiusMd
                        color: Theme.surface
                        border.width: 1
                        border.color: Theme.border

                        ColumnLayout {
                            anchors.fill: parent
                            anchors.margins: 12
                            spacing: 2

                            Text {
                                text: "Espacio disponible en disco"
                                font.family: Theme.fontBody
                                font.pixelSize: 11
                                color: Theme.textSecondary
                            }
                            Text {
                                objectName: "storageAvailableLabelText"
                                text: settingsVm.storageLoading && !settingsVm.storageLoaded
                                      ? "Calculando..."
                                      : settingsVm.storageAvailableLabel
                                font.family: Theme.fontDisplay
                                font.pixelSize: 18
                                font.weight: Font.Bold
                                color: Theme.success
                            }
                            Text {
                                text: settingsVm.storageLoaded
                                      ? ("Capacidad total del volumen: " + settingsVm.storageDiskTotalLabel)
                                      : "Consultando disponibilidad del volumen..."
                                font.family: Theme.fontBody
                                font.pixelSize: 10
                                color: Theme.textSecondary
                                elide: Text.ElideRight
                                Layout.fillWidth: true
                            }
                        }
                    }
                }

                // Barra visual proporcional de distribución por categoría
                Rectangle {
                    objectName: "storageDistributionBar"
                    Layout.fillWidth: true
                    Layout.topMargin: 4
                    implicitHeight: 10
                    radius: 5
                    color: Theme.surface
                    border.width: 1
                    border.color: Theme.border
                    clip: true

                    Row {
                        anchors.fill: parent
                        anchors.margins: 1
                        spacing: 1

                        Repeater {
                            model: settingsVm.storageCategories
                            delegate: Rectangle {
                                required property var modelData
                                height: parent.height
                                width: {
                                    if (settingsVm.storageTotalBytes <= 0 || modelData.sizeBytes <= 0)
                                        return 0
                                    var pct = modelData.sizeBytes / settingsVm.storageTotalBytes
                                    return Math.max(3, Math.floor((parent.width - 6) * pct))
                                }
                                radius: 3
                                color: page.storageCategoryColor(modelData.key)
                            }
                        }
                    }
                }

                // Desglose detallado por categoría
                ColumnLayout {
                    objectName: "storageCategoriesList"
                    Layout.fillWidth: true
                    Layout.topMargin: 4
                    spacing: 8

                    Repeater {
                        model: settingsVm.storageCategories
                        delegate: Rectangle {
                            required property var modelData
                            objectName: "storageCategoryRow_" + modelData.key
                            Layout.fillWidth: true
                            implicitHeight: catRowCol.implicitHeight + 16
                            radius: Theme.radiusMd
                            color: Theme.surface
                            border.width: 1
                            border.color: Theme.border

                            ColumnLayout {
                                id: catRowCol
                                anchors.fill: parent
                                anchors.margins: 8
                                spacing: 4

                                RowLayout {
                                    Layout.fillWidth: true
                                    spacing: 8

                                    Rectangle {
                                        width: 10
                                        height: 10
                                        radius: 5
                                        color: page.storageCategoryColor(modelData.key)
                                    }

                                    Text {
                                        text: modelData.label
                                        font.family: Theme.fontBody
                                        font.pixelSize: 13
                                        font.weight: Font.DemiBold
                                        color: Theme.textPrimary
                                    }

                                    NexoraBadge {
                                        visible: modelData.inaccessibleCount > 0
                                        text: modelData.inaccessibleCount + " inaccesible(s)"
                                        tone: Theme.warning
                                    }

                                    Item { Layout.fillWidth: true }

                                    Text {
                                        text: modelData.sizeLabel
                                        font.family: Theme.fontMono
                                        font.pixelSize: 12
                                        font.weight: Font.DemiBold
                                        color: Theme.textPrimary
                                    }

                                    Text {
                                        text: "(" + Number(modelData.sharePercent).toFixed(1) + "%)"
                                        font.family: Theme.fontMono
                                        font.pixelSize: 11
                                        color: Theme.textSecondary
                                    }
                                }

                                RowLayout {
                                    Layout.fillWidth: true
                                    spacing: 8

                                    Text {
                                        text: modelData.description
                                        font.family: Theme.fontBody
                                        font.pixelSize: 11
                                        color: Theme.textSecondary
                                        wrapMode: Text.WordWrap
                                        Layout.fillWidth: true
                                    }

                                    Text {
                                        text: !modelData.exists
                                              ? "Sin archivos todavía"
                                              : (modelData.fileCount + " archivo(s)")
                                        font.family: Theme.fontMono
                                        font.pixelSize: 10
                                        color: Theme.textSecondary
                                    }
                                }

                                Rectangle {
                                    Layout.fillWidth: true
                                    implicitHeight: 5
                                    radius: 3
                                    color: Theme.background
                                    clip: true

                                    Rectangle {
                                        height: parent.height
                                        width: parent.width * Math.min(1.0, Math.max(0.0, Number(modelData.sharePercent) / 100.0))
                                        radius: 3
                                        color: page.storageCategoryColor(modelData.key)
                                    }
                                }
                            }
                        }
                    }
                }

                // Aviso de elementos inaccesibles o advertencias de lectura
                Rectangle {
                    objectName: "storageWarningsBanner"
                    visible: settingsVm.storageInaccessibleEntries > 0 || settingsVm.storageWarnings.length > 0
                    Layout.fillWidth: true
                    implicitHeight: warnCol.implicitHeight + 16
                    radius: Theme.radiusMd
                    color: Theme.surface
                    border.width: 1
                    border.color: Theme.warning

                    ColumnLayout {
                        id: warnCol
                        anchors.fill: parent
                        anchors.margins: 8
                        spacing: 4

                        Text {
                            text: "Algunos elementos no pudieron leerse durante el análisis (" + settingsVm.storageInaccessibleEntries + ")"
                            font.family: Theme.fontBody
                            font.pixelSize: 12
                            font.weight: Font.DemiBold
                            color: Theme.warning
                            wrapMode: Text.WordWrap
                            Layout.fillWidth: true
                        }
                        Text {
                            text: settingsVm.storageWarnings.length > 0 ? settingsVm.storageWarnings[0] : ""
                            visible: text.length > 0
                            font.family: Theme.fontMono
                            font.pixelSize: 10
                            color: Theme.textSecondary
                            wrapMode: Text.WrapAnywhere
                            Layout.fillWidth: true
                        }
                    }
                }

                Flow {
                    Layout.fillWidth: true
                    Layout.topMargin: 4
                    spacing: 10

                    NexoraButton {
                        objectName: "storageRefreshButton"
                        text: settingsVm.storageLoading ? "Actualizando..." : "Actualizar cálculo"
                        variant: "secondary"
                        enabled: !settingsVm.storageLoading && !settingsVm.storageCleaning
                        onClicked: settingsVm.refreshStorageUsage()
                    }

                    NexoraButton {
                        objectName: "storageClearCacheButton"
                        text: settingsVm.storageCleaning
                              ? "Limpiando caché..."
                              : (settingsVm.storageCleanableCacheBytes > 0
                                 ? "Limpiar caché temporal (" + settingsVm.storageCleanableCacheLabel + ")"
                                 : "Caché temporal vacía")
                        variant: "secondary"
                        enabled: !settingsVm.storageLoading
                                 && !settingsVm.storageCleaning
                                 && settingsVm.storageCleanableCacheBytes > 0
                        onClicked: confirmClearCachePopup.open()
                    }
                }
            }

            // Datos locales y respaldo SQLite WAL
            NexoraCard {
                objectName: "tutorialSettingsBackup"
                Layout.fillWidth: true
                title: "Almacenamiento local y respaldos"
                subtitle: "Ubicación de tus datos locales y respaldos seguros de tu información"

                Text {
                    text: "Configuración: " + settingsVm.configFilePath
                    font.family: Theme.fontMono
                    font.pixelSize: 11
                    color: Theme.textSecondary
                    wrapMode: Text.WrapAnywhere
                    Layout.fillWidth: true
                }
                Text {
                    text: "Base de datos: " + settingsVm.databaseFilePath
                    font.family: Theme.fontMono
                    font.pixelSize: 11
                    color: Theme.textSecondary
                    wrapMode: Text.WrapAnywhere
                    Layout.fillWidth: true
                }
                Text {
                    text: "Zona horaria activa: " + settingsVm.timezoneName
                    font.family: Theme.fontMono
                    font.pixelSize: 11
                    color: Theme.textSecondary
                }

                Flow {
                    Layout.fillWidth: true
                    Layout.topMargin: 6
                    spacing: 10

                    NexoraButton {
                        text: settingsVm.busy ? "Procesando..." : "Crear respaldo integral ZIP"
                        enabled: !settingsVm.busy
                        onClicked: settingsVm.createManualBackup()
                    }

                    NexoraButton {
                        text: "Restaurar respaldo ZIP..."
                        variant: "secondary"
                        enabled: !settingsVm.busy
                        onClicked: restoreBackupFileDialog.open()
                    }

                    NexoraButton {
                        text: "Volver a ver tutoriales"
                        variant: "secondary"
                        enabled: !settingsVm.busy
                        onClicked: appShell.resetAllTutorials()
                    }

                    NexoraButton {
                        text: "Restablecer valores por defecto"
                        variant: "secondary"
                        enabled: !settingsVm.busy
                        onClicked: settingsVm.resetToDefaults()
                    }
                }
            }

            // Actualizaciones y desinstalacion (Fase 8)
            NexoraCard {
                objectName: "tutorialSettingsUpdates"
                Layout.fillWidth: true
                title: "Actualizaciones y desinstalación"
                subtitle: "Comprueba si hay versiones nuevas de NEXORA o desinstala la aplicación conservando tus datos si lo prefieres"

                RowLayout {
                    Layout.fillWidth: true
                    spacing: 12

                    NexoraBadge {
                        text: "Versión actual: v" + settingsVm.appVersion
                        tone: Theme.primary
                    }

                    NexoraCheckBox {
                        text: "Buscar actualizaciones automáticamente al iniciar"
                        checked: settingsVm.autoUpdateCheckEnabled
                        onToggled: settingsVm.setAutoUpdateCheckEnabled(checked)
                    }

                    Item { Layout.fillWidth: true }
                }

                Flow {
                    Layout.fillWidth: true
                    Layout.topMargin: 6
                    spacing: 10

                    NexoraButton {
                        text: settingsVm.checkingUpdates ? "Buscando..." : "Buscar actualizaciones"
                        variant: "primary"
                        enabled: !settingsVm.checkingUpdates && !settingsVm.downloadingUpdate
                        onClicked: settingsVm.checkForUpdatesNow()
                    }

                    NexoraButton {
                        text: "Desinstalar NEXORA"
                        variant: "danger"
                        enabled: !settingsVm.busy
                        onClicked: settingsVm.launchUninstaller()
                    }
                }
            }
        }
    }

    FileDialog {
        id: restoreBackupFileDialog
        title: "Seleccionar archivo de respaldo integral (.zip)"
        nameFilters: ["Respaldos NEXORA (*.zip)"]
        onAccepted: {
            page.pendingRestoreZipPath = selectedFile.toString()
            confirmRestoreBackupPopup.open()
        }
    }

    NexoraPopup {
        id: confirmRestoreBackupPopup
        modal: true
        focus: true
        closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutside
        anchors.centerIn: Overlay.overlay
        width: 460
        padding: 24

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
                text: "Confirmar restauración integral"
                font.family: Theme.fontDisplay
                font.pixelSize: 16
                font.weight: Font.Bold
                color: Theme.textPrimary
            }

            Text {
                Layout.fillWidth: true
                text: "Se reemplazará la base de datos local, los adjuntos gestionados y la configuración con el contenido verificado del respaldo seleccionado. Si falla cualquier verificación, se restaurará automáticamente el estado actual."
                font.family: Theme.fontBody
                font.pixelSize: 12
                color: Theme.textSecondary
                wrapMode: Text.WordWrap
            }

            Text {
                Layout.fillWidth: true
                text: page.pendingRestoreZipPath
                font.family: Theme.fontMono
                font.pixelSize: 10
                color: Theme.textSecondary
                elide: Text.ElideMiddle
            }

            RowLayout {
                Layout.fillWidth: true
                spacing: 8
                Item { Layout.fillWidth: true }
                NexoraButton {
                    text: "Cancelar"
                    variant: "secondary"
                    onClicked: confirmRestoreBackupPopup.close()
                }
                NexoraButton {
                    text: "Restaurar ahora"
                    variant: "danger"
                    enabled: !settingsVm.busy
                    onClicked: {
                        var targetZip = page.pendingRestoreZipPath
                        confirmRestoreBackupPopup.close()
                        settingsVm.restoreBackupFromZip(targetZip)
                    }
                }
            }
        }
    }

    NexoraPopup {
        id: confirmDeleteLocalModelPopup
        modal: true
        focus: true
        closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutside
        anchors.centerIn: Overlay.overlay
        width: 440
        padding: 24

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
                text: "Confirmar eliminación de modelo local"
                font.family: Theme.fontDisplay
                font.pixelSize: 16
                font.weight: Font.Bold
                color: Theme.textPrimary
            }

            Text {
                Layout.fillWidth: true
                text: "Se eliminará de tu equipo el archivo del modelo de IA local seleccionado (" + intelligenceVm.localModelLabel + "). Si la IA local estaba activa, NEXORA volverá al modo sin conexión."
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
                    onClicked: confirmDeleteLocalModelPopup.close()
                }
                NexoraButton {
                    text: "Eliminar modelo"
                    variant: "danger"
                    onClicked: {
                        var prof = page.pendingDeleteModelProfile
                        confirmDeleteLocalModelPopup.close()
                        intelligenceVm.deleteLocalModel(prof)
                    }
                }
            }
        }
    }

    NexoraPopup {
        id: confirmDeleteApiKeyPopup
        modal: true
        focus: true
        closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutside
        anchors.centerIn: Overlay.overlay
        width: 440
        padding: 24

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
                text: "Confirmar borrado de clave de acceso"
                font.family: Theme.fontDisplay
                font.pixelSize: 16
                font.weight: Font.Bold
                color: Theme.textPrimary
            }

            Text {
                Layout.fillWidth: true
                text: "Se eliminará permanentemente la clave de acceso de «" + page.pendingDeleteApiKeyProviderLabel + "» del almacén seguro de Windows. Si era el proveedor activo, NEXORA volverá al modo sin conexión."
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
                    onClicked: confirmDeleteApiKeyPopup.close()
                }
                NexoraButton {
                    text: "Borrar clave"
                    variant: "danger"
                    onClicked: {
                        var pid = page.pendingDeleteApiKeyProviderId
                        confirmDeleteApiKeyPopup.close()
                        intelligenceVm.deleteCloudApiKey(pid)
                    }
                }
            }
        }
    }

    NexoraPopup {
        id: confirmClearCachePopup
        objectName: "confirmClearCachePopup"
        modal: true
        focus: true
        closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutside
        anchors.centerIn: Overlay.overlay
        width: 450
        padding: 24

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
                text: "Confirmar limpieza de caché temporal"
                font.family: Theme.fontDisplay
                font.pixelSize: 16
                font.weight: Font.Bold
                color: Theme.textPrimary
            }

            Text {
                Layout.fillWidth: true
                text: "Se eliminarán únicamente archivos temporales regenerables (instaladores descargados y exportaciones temporales: "
                      + settingsVm.storageCleanableCacheLabel + ", "
                      + settingsVm.storageCleanableCacheFiles + " archivo(s)).\n\n"
                      + "Tu base de datos, horarios, tareas, adjuntos, modelos de IA, respaldos y credenciales no serán modificados."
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
                    onClicked: confirmClearCachePopup.close()
                }
                NexoraButton {
                    text: "Limpiar caché"
                    variant: "danger"
                    enabled: !settingsVm.storageCleaning
                    onClicked: {
                        confirmClearCachePopup.close()
                        settingsVm.clearSafeCache()
                    }
                }
            }
        }
    }
}
