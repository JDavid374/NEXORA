import QtQuick
import QtQuick.Controls
import themes 1.0

ComboBox {
    id: control

    implicitHeight: 34
    font.family: Theme.fontBody
    font.pixelSize: 12
    hoverEnabled: true

    contentItem: Text {
        leftPadding: 10
        rightPadding: control.indicator.width + control.spacing + 6
        text: control.displayText
        font: control.font
        color: control.enabled ? Theme.textPrimary : Theme.textSecondary
        verticalAlignment: Text.AlignVCenter
        elide: Text.ElideRight
    }

    indicator: Text {
        x: control.width - width - 10
        y: (control.availableHeight - height) / 2
        text: "▾"
        font.pixelSize: 12
        color: control.enabled ? Theme.textSecondary : Theme.border
    }

    background: Rectangle {
        radius: Theme.radiusSm
        color: control.hovered ? Theme.surfaceSecondary : Theme.surface
        border.width: control.activeFocus || control.popup.visible ? 1.5 : 1
        border.color: control.activeFocus || control.popup.visible ? Theme.focus : Theme.border

        Behavior on color { ColorAnimation { duration: Motion.hoverTransition } }
        Behavior on border.color { ColorAnimation { duration: Motion.hoverTransition } }
    }

    delegate: ItemDelegate {
        id: itemDel
        required property var modelData
        required property int index
        width: control.width
        height: 32
        highlighted: control.highlightedIndex === index

        contentItem: Text {
            text: control.textRole ? (modelData[control.textRole] !== undefined ? modelData[control.textRole] : modelData) : modelData
            color: itemDel.highlighted ? Theme.primary : Theme.textPrimary
            font.family: Theme.fontBody
            font.pixelSize: 12
            font.weight: itemDel.highlighted ? Font.DemiBold : Font.Normal
            verticalAlignment: Text.AlignVCenter
            elide: Text.ElideRight
        }

        background: Rectangle {
            color: itemDel.highlighted ? Theme.selection : "transparent"
        }
    }

    popup: Popup {
        y: control.height + 2
        width: control.width
        implicitHeight: Math.min(240, contentItem.implicitHeight + 8)
        padding: 4

        contentItem: ListView {
            id: comboList
            clip: true
            implicitHeight: contentHeight
            model: control.popup.visible ? control.delegateModel : null
            currentIndex: control.highlightedIndex
            boundsBehavior: Flickable.StopAtBounds
            ScrollIndicator.vertical: ScrollIndicator {}

            // Mantener precision fina (~1-2 filas por tic) en selectores desplegables de hora/CRUD
            // pese a la mayor sensibilidad global de scroll en paneles grandes.
            WheelHandler {
                acceptedDevices: PointerDevice.Mouse | PointerDevice.TouchPad
                onWheel: function(event) {
                    var delta = event.angleDelta.y
                    if (delta === 0) return
                    var step = (delta / 120.0) * 40
                    var maxY = Math.max(0, comboList.contentHeight - comboList.height)
                    comboList.contentY = Math.max(0, Math.min(maxY, comboList.contentY - step))
                    event.accepted = true
                }
            }
        }

        background: Rectangle {
            radius: Theme.radiusSm
            color: Theme.surfaceElevated
            border.width: 1
            border.color: Theme.border
        }
    }
}
