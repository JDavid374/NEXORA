import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import themes 1.0
import components 1.0

Rectangle {
    id: drawer

    property bool expanded: false
    signal closeRequested()

    Layout.preferredWidth: expanded ? 410 : 0
    Layout.minimumWidth: Layout.preferredWidth
    Layout.maximumWidth: Layout.preferredWidth
    clip: true
    color: Theme.surface
    border.width: expanded ? 1 : 0
    border.color: Theme.border

    Behavior on Layout.preferredWidth {
        NumberAnimation {
            duration: Motion.drawerToggle
            easing.type: Easing.OutCubic
        }
    }

    ColumnLayout {
        anchors.fill: parent
        spacing: 0
        opacity: drawer.expanded ? 1.0 : 0.0
        visible: drawer.width > 40

        Behavior on opacity {
            NumberAnimation { duration: Motion.stateTransition }
        }

        // Cabecera del drawer
        Rectangle {
            Layout.fillWidth: true
            height: 58
            color: Theme.surfaceElevated

            RowLayout {
                anchors.fill: parent
                anchors.leftMargin: Theme.spaceMd
                anchors.rightMargin: Theme.spaceMd
                spacing: 8

                ColumnLayout {
                    Layout.fillWidth: true
                    spacing: 2
                    Text {
                        text: "NEXORA AssisGo"
                        font.family: Theme.fontDisplay
                        font.pixelSize: 15
                        font.weight: Font.Bold
                        color: Theme.textPrimary
                    }
                    Text {
                        text: "Asistente transversal · Tab / Ctrl+J"
                        font.family: Theme.fontBody
                        font.pixelSize: 11
                        color: Theme.textSecondary
                    }
                }

                NexoraBadge {
                    visible: assisgoVm.pendingConfirmationCount > 0
                    text: assisgoVm.pendingConfirmationCount + " por confirmar"
                    tone: Theme.warning
                }

                NexoraButton {
                    text: "×"
                    variant: "ghost"
                    onClicked: drawer.closeRequested()
                }
            }
        }

        Rectangle {
            Layout.fillWidth: true
            height: 1
            color: Theme.border
        }

        AssisGoChatPanel {
            objectName: "assisgoDrawerPanel"
            Layout.fillWidth: true
            Layout.fillHeight: true
            compactMode: true
        }
    }
}
