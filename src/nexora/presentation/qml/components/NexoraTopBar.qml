import QtQuick
import QtQuick.Layouts
import themes 1.0

Rectangle {
    id: topbar

    property string moduleTitle: "Dashboard"
    property string dateText: ""
    property string themeMode: "system"

    signal themeModeCycleRequested()
    signal assisgoToggleRequested()

    implicitHeight: 58
    color: Theme.surface
    border.width: 1
    border.color: Theme.border

    Behavior on color { ColorAnimation { duration: Motion.themeTransition } }
    Behavior on border.color { ColorAnimation { duration: Motion.themeTransition } }

    readonly property string themeLabel: {
        if (themeMode === "dark") return "Tema: Oscuro"
        if (themeMode === "light") return "Tema: Claro"
        return "Tema: Sistema"
    }

    RowLayout {
        anchors.fill: parent
        anchors.leftMargin: 20
        anchors.rightMargin: 20
        spacing: 12

        ColumnLayout {
            spacing: 1
            Text {
                text: topbar.moduleTitle
                font.family: Theme.fontDisplay
                font.pixelSize: 18
                font.weight: Font.Bold
                color: Theme.textPrimary
            }
            Text {
                text: "NEXORA · Everything in sync."
                font.family: Theme.fontBody
                font.pixelSize: 11
                color: Theme.textSecondary
            }
        }

        Item { Layout.fillWidth: true }

        NexoraBadge {
            visible: topbar.dateText.length > 0
            text: topbar.dateText
            tone: Theme.info
        }

        NexoraButton {
            variant: "secondary"
            text: topbar.themeLabel
            onClicked: topbar.themeModeCycleRequested()
        }

        NexoraButton {
            variant: "primary"
            text: "AssisGo"
            onClicked: topbar.assisgoToggleRequested()
        }
    }
}
