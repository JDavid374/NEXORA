import QtQuick
import QtQuick.Controls
import themes 1.0

CheckBox {
    id: control

    font.family: Theme.fontBody
    font.pixelSize: 12
    spacing: 8
    padding: 3
    hoverEnabled: true

    indicator: Rectangle {
        implicitWidth: 18
        implicitHeight: 18
        x: control.leftPadding
        y: parent.height / 2 - height / 2
        radius: 4
        color: control.checked ? Theme.primary : (control.hovered ? Theme.surfaceSecondary : Theme.surface)
        border.width: 1.5
        border.color: control.checked ? Theme.primary : (control.activeFocus ? Theme.focus : Theme.border)
        opacity: control.enabled ? 1.0 : 0.45

        Behavior on color { ColorAnimation { duration: Motion.hoverTransition } }
        Behavior on border.color { ColorAnimation { duration: Motion.hoverTransition } }

        Text {
            anchors.centerIn: parent
            visible: control.checked
            text: "✓"
            font.pixelSize: 12
            font.weight: Font.Bold
            color: Theme.primaryContrast
        }
    }

    contentItem: Text {
        text: control.text
        font: control.font
        color: control.enabled ? Theme.textPrimary : Theme.textSecondary
        opacity: control.enabled ? 1.0 : 0.6
        verticalAlignment: Text.AlignVCenter
        leftPadding: control.indicator.width + control.spacing
        wrapMode: Text.WordWrap
    }
}
