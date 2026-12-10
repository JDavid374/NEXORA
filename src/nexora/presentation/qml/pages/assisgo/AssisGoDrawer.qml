import QtQuick
import QtQuick.Layouts
import themes 1.0
import components 1.0

Rectangle {
    id: drawer

    property bool expanded: false
    signal closeRequested()

    implicitWidth: expanded ? 340 : 0
    visible: implicitWidth > 0
    clip: true
    color: Theme.surface
    border.width: expanded ? 1 : 0
    border.color: Theme.border

    Behavior on implicitWidth {
        NumberAnimation { duration: Motion.drawerToggle; easing.type: Easing.OutCubic }
    }

    ColumnLayout {
        anchors.fill: parent
        anchors.margins: 16
        spacing: 12

        RowLayout {
            Layout.fillWidth: true
            ColumnLayout {
                Layout.fillWidth: true
                spacing: 2
                Text {
                    text: "NEXORA AssisGo"
                    font.family: Theme.fontDisplay
                    font.pixelSize: 16
                    font.weight: Font.Bold
                    color: Theme.textPrimary
                }
                Text {
                    text: "Asistente conversacional transversal"
                    font.family: Theme.fontBody
                    font.pixelSize: 11
                    color: Theme.textSecondary
                }
            }

            NexoraButton {
                text: "✕"
                implicitWidth: 34
                variant: "ghost"
                onClicked: drawer.closeRequested()
            }
        }

        Rectangle {
            Layout.fillWidth: true
            height: 1
            color: Theme.border
        }

        NexoraCard {
            Layout.fillWidth: true
            title: "Preparado para Fase 7"
            subtitle: "Incluirá indicador animado de «Pensando…», respuesta progresiva en tiempo real y tarjetas de confirmación explícita antes de cada cambio."

            NexoraBadge {
                text: "Post-MVP v1.3 · Fase 7"
                tone: Theme.assisgoAccent
            }
        }

        Item { Layout.fillHeight: true }
    }
}
