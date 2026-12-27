import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import themes 1.0

Item {
    id: exitFlow

    property bool forceClosing: false
    property bool canMinimizeToTray: false
    readonly property bool isOpen: confirmPopup.visible || closingPopup.visible
    signal confirmedShutdown()
    signal minimizeToTrayRequested()

    function requestExit() {
        if (forceClosing || confirmPopup.visible || closingPopup.visible)
            return
        confirmPopup.open()
    }

    function confirmAndQuit() {
        confirmPopup.close()
        exitFlow.forceClosing = true
        closingProgress.value = 0
        closingPopup.open()
        shutdownSequence.start()
    }

    NexoraPopup {
        id: confirmPopup
        modal: true
        focus: true
        closePolicy: Popup.CloseOnEscape
        anchors.centerIn: Overlay.overlay
        width: exitFlow.canMinimizeToTray ? 490 : 400
        padding: 24

        onOpened: exitConfirmButton.forceActiveFocus()

        Overlay.modal: Rectangle { color: Theme.scrim }

        enter: Transition {
            NumberAnimation { property: "opacity"; from: 0.0; to: 1.0; duration: Motion.dialogTransition; easing.type: Easing.OutCubic }
            NumberAnimation { property: "scale"; from: 0.96; to: 1.0; duration: Motion.dialogTransition; easing.type: Easing.OutCubic }
        }

        background: Rectangle {
            radius: Theme.radiusLg
            color: Theme.surfaceElevated
            border.width: 1
            border.color: Theme.border
        }

        contentItem: ColumnLayout {
            spacing: 14

            Text {
                text: "¿Deseas salir de NEXORA?"
                font.family: Theme.fontDisplay
                font.pixelSize: 17
                font.weight: Font.Bold
                color: Theme.textPrimary
                Layout.fillWidth: true
            }

            Text {
                text: "Se guardarán tus preferencias y el estado actual de la ventana antes de cerrar la aplicación."
                font.family: Theme.fontBody
                font.pixelSize: 13
                color: Theme.textSecondary
                wrapMode: Text.WordWrap
                Layout.fillWidth: true
            }

            RowLayout {
                Layout.fillWidth: true
                Layout.topMargin: 6
                spacing: 10

                NexoraButton {
                    visible: exitFlow.canMinimizeToTray
                    text: "Minimizar a bandeja"
                    variant: "secondary"
                    onClicked: {
                        confirmPopup.close()
                        exitFlow.minimizeToTrayRequested()
                    }
                }

                Item { Layout.fillWidth: true }

                NexoraButton {
                    text: "Cancelar"
                    variant: "secondary"
                    onClicked: confirmPopup.close()
                }

                NexoraButton {
                    id: exitConfirmButton
                    text: "Salir"
                    variant: "danger"
                    onClicked: exitFlow.confirmAndQuit()
                }
            }
        }
    }

    NexoraPopup {
        id: closingPopup
        modal: true
        closePolicy: Popup.NoAutoClose
        anchors.centerIn: Overlay.overlay
        width: 380
        padding: 24

        Overlay.modal: Rectangle { color: Theme.scrim }

        background: Rectangle {
            radius: Theme.radiusLg
            color: Theme.surfaceElevated
            border.width: 1
            border.color: Theme.border
        }

        contentItem: ColumnLayout {
            spacing: 14

            Text {
                text: "Saliendo del programa..."
                font.family: Theme.fontDisplay
                font.pixelSize: 16
                font.weight: Font.DemiBold
                color: Theme.textPrimary
                horizontalAlignment: Text.AlignHCenter
                Layout.fillWidth: true
            }

            ProgressBar {
                id: closingProgress
                Layout.fillWidth: true
                from: 0
                to: 100
                value: 0

                background: Rectangle {
                    implicitHeight: 8
                    radius: 4
                    color: Theme.surfaceSecondary
                }

                contentItem: Item {
                    implicitHeight: 8
                    Rectangle {
                        width: closingProgress.visualPosition * parent.width
                        height: parent.height
                        radius: 4
                        color: Theme.primary
                    }
                }
            }
        }
    }

    SequentialAnimation {
        id: shutdownSequence

        NumberAnimation {
            target: closingProgress
            property: "value"
            from: 0
            to: 100
            duration: Motion.shutdownDuration
            easing.type: Easing.InOutCubic
        }

        ScriptAction {
            script: {
                exitFlow.confirmedShutdown()
                Qt.quit()
            }
        }
    }
}
