import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import QtQuick.Window
import themes 1.0

// Cuadro independiente "Saliendo del programa..." usado al salir desde la bandeja del sistema
// sin necesidad de volver a abrir la ventana completa de NEXORA.
Window {
    id: trayExitWin
    width: 380
    height: 112
    visible: true
    color: "transparent"
    flags: Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool

    signal shutdownReady()

    Component.onCompleted: {
        var availW = Screen.desktopAvailableWidth > 0 ? Screen.desktopAvailableWidth : 1440
        var availH = Screen.desktopAvailableHeight > 0 ? Screen.desktopAvailableHeight : 900
        x = Math.round((availW - width) / 2)
        y = Math.round((availH - height) / 2)
        trayShutdownSeq.restart()
    }

    Rectangle {
        anchors.fill: parent
        radius: Theme.radiusLg
        color: Theme.surfaceElevated
        border.width: 1
        border.color: Theme.border

        ColumnLayout {
            anchors.fill: parent
            anchors.margins: 24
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
                id: trayClosingProgress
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
                        width: trayClosingProgress.visualPosition * parent.width
                        height: parent.height
                        radius: 4
                        color: Theme.primary
                    }
                }
            }
        }
    }

    SequentialAnimation {
        id: trayShutdownSeq

        NumberAnimation {
            target: trayClosingProgress
            property: "value"
            from: 0
            to: 100
            duration: Motion.reduced ? 120 : Motion.shutdownDuration
            easing.type: Easing.InOutCubic
        }

        ScriptAction {
            script: trayExitWin.shutdownReady()
        }
    }
}
