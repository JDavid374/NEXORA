import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import themes 1.0

Rectangle {
    id: topbar

    property string moduleTitle: "Dashboard"
    property string dateText: ""
    property string themeMode: "system"
    property bool canGoBack: false
    property string backLabel: "← Volver"
    property bool showHomeButton: false

    signal backRequested()
    signal homeRequested()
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

        NexoraButton {
            visible: topbar.canGoBack
            variant: "secondary"
            text: topbar.backLabel.length > 0 ? topbar.backLabel : "← Volver"
            onClicked: topbar.backRequested()
        }

        NexoraButton {
            id: homeBtn
            visible: topbar.showHomeButton
            variant: "secondary"
            text: ""
            implicitWidth: 40
            ToolTip.visible: hovered
            ToolTip.text: "Ir al Dashboard"
            onClicked: topbar.homeRequested()

            Canvas {
                id: homeIconCanvas
                anchors.centerIn: parent
                width: 16
                height: 16
                property color iconColor: Theme.textPrimary
                onIconColorChanged: requestPaint()
                onPaint: {
                    var ctx = getContext("2d")
                    ctx.clearRect(0, 0, width, height)
                    ctx.fillStyle = iconColor
                    ctx.beginPath()
                    // Silueta de casa con techo, aleros, cuerpo y puerta arqueada
                    ctx.moveTo(8, 1.5)
                    ctx.lineTo(15, 7.6)
                    ctx.lineTo(12.8, 7.6)
                    ctx.lineTo(12.8, 14.5)
                    ctx.lineTo(9.8, 14.5)
                    ctx.lineTo(9.8, 10.6)
                    ctx.arc(8, 10.6, 1.8, 0, Math.PI, true)
                    ctx.lineTo(6.2, 14.5)
                    ctx.lineTo(3.2, 14.5)
                    ctx.lineTo(3.2, 7.6)
                    ctx.lineTo(1, 7.6)
                    ctx.closePath()
                    ctx.fill()
                }
            }
        }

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
