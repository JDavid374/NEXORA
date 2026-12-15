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
            title: intelligenceVm.aiEnabled ? "Motor IA listo para Fase 7" : "IA desactivada actualmente"
            subtitle: intelligenceVm.aiEnabled
                      ? "Tu motor de IA (" + (intelligenceVm.aiMode === "cloud" ? intelligenceVm.cloudProvider.toUpperCase() : "Local llama.cpp") + ") ya está disponible para Tasks e Intelligence. El chat conversacional completo llegará en Fase 7."
                      : "Para activar generación inteligente en Tasks y preparar AssisGo, elige IA Local (1 clic) o IA en la Nube en Configuración."

            RowLayout {
                Layout.fillWidth: true
                spacing: 8
                NexoraBadge {
                    text: intelligenceVm.aiEnabled ? "Motor IA activo" : "Modo determinista"
                    tone: intelligenceVm.aiEnabled ? Theme.intelligenceAccent : Theme.info
                }
                Item { Layout.fillWidth: true }
            }

            NexoraButton {
                Layout.fillWidth: true
                text: intelligenceVm.aiEnabled ? "Gestionar motor IA en Ajustes" : "Configurar IA en Ajustes →"
                variant: intelligenceVm.aiEnabled ? "secondary" : "primary"
                onClicked: {
                    drawer.closeRequested()
                    intelligenceVm.openAiSettings()
                }
            }
        }

        Item { Layout.fillHeight: true }
    }
}
