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
                Layout.fillWidth: true
                title: "Apariencia y animaciones"
                subtitle: "Los cambios se aplican al instante sin reiniciar y se persisten en nexora_config.json"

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
                Layout.fillWidth: true
                title: "Control de carga diaria y Planner"
                subtitle: "Límites base utilizados por el motor de disponibilidad y Tasks"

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

            // Datos locales y respaldo SQLite WAL
            NexoraCard {
                Layout.fillWidth: true
                title: "Almacenamiento local y respaldos"
                subtitle: "Rutas administradas por platformdirs y respaldo consistente SQLite WAL"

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
                        text: "Restablecer valores por defecto"
                        variant: "secondary"
                        enabled: !settingsVm.busy
                        onClicked: settingsVm.resetToDefaults()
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
}
