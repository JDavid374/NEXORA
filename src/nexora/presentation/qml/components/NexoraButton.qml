import QtQuick
import QtQuick.Controls
import themes 1.0

Button {
    id: control

    property string variant: "primary" // primary | secondary | ghost | danger

    implicitHeight: Theme.compact ? 34 : 38
    implicitWidth: Math.max(96, labelText.implicitWidth + 32)
    hoverEnabled: true
    focusPolicy: Qt.StrongFocus

    Keys.onReturnPressed: control.clicked()
    Keys.onEnterPressed: control.clicked()

    readonly property color bgColor: {
        if (!control.enabled) return Theme.surfaceSecondary
        if (variant === "primary") return control.hovered ? Theme.primaryHover : Theme.primary
        if (variant === "danger") return control.hovered ? Qt.darker(Theme.error, 1.12) : Theme.error
        if (variant === "ghost") return control.hovered ? Theme.surfaceSecondary : "transparent"
        return control.hovered ? Theme.selection : Theme.surfaceSecondary
    }

    readonly property color fgColor: {
        if (!control.enabled) return Theme.textSecondary
        if (variant === "primary") return Theme.primaryContrast
        if (variant === "danger") return "#FFFFFF"
        return Theme.textPrimary
    }

    background: Rectangle {
        radius: Theme.radiusSm
        color: control.bgColor
        border.width: variant === "secondary" || control.activeFocus ? 1.5 : 0
        border.color: control.activeFocus ? Theme.focus : Theme.border

        Behavior on color { ColorAnimation { duration: Motion.hoverTransition; easing.type: Easing.OutQuad } }
        Behavior on border.color { ColorAnimation { duration: Motion.hoverTransition; easing.type: Easing.OutQuad } }
    }

    contentItem: Text {
        id: labelText
        text: control.text
        font.family: Theme.fontBody
        font.pixelSize: 13
        font.weight: Font.Medium
        color: control.fgColor
        horizontalAlignment: Text.AlignHCenter
        verticalAlignment: Text.AlignVCenter
        elide: Text.ElideRight
    }
}
