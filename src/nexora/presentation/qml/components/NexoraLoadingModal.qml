import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import themes 1.0

NexoraPopup {
    id: modal

    property string message: "Procesando..."
    property int progress: -1 // -1 indeterminado, 0..100 determinado

    parent: Overlay.overlay
    modal: true
    focus: true
    closePolicy: Popup.NoAutoClose
    anchors.centerIn: parent
    width: 380
    padding: 24

    Overlay.modal: Rectangle {
        color: Theme.scrim
    }

    enter: Transition {
        NumberAnimation { property: "opacity"; from: 0.0; to: 1.0; duration: Motion.dialogTransition; easing.type: Easing.OutCubic }
        NumberAnimation { property: "scale"; from: 0.96; to: 1.0; duration: Motion.dialogTransition; easing.type: Easing.OutCubic }
    }

    exit: Transition {
        NumberAnimation { property: "opacity"; from: 1.0; to: 0.0; duration: Motion.dialogTransition; easing.type: Easing.OutCubic }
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
            text: modal.message
            font.family: Theme.fontDisplay
            font.pixelSize: 15
            font.weight: Font.DemiBold
            color: Theme.textPrimary
            wrapMode: Text.WordWrap
            horizontalAlignment: Text.AlignHCenter
            Layout.fillWidth: true
        }

        ProgressBar {
            id: bar
            Layout.fillWidth: true
            indeterminate: modal.progress < 0
            from: 0
            to: 100
            value: modal.progress >= 0 ? modal.progress : 0

            background: Rectangle {
                implicitHeight: 8
                radius: 4
                color: Theme.surfaceSecondary
            }

            contentItem: Item {
                implicitHeight: 8
                Rectangle {
                    width: bar.indeterminate ? parent.width * 0.35 : bar.visualPosition * parent.width
                    height: parent.height
                    radius: 4
                    color: Theme.primary
                    x: bar.indeterminate ? indeterminateOffset : 0

                    property real indeterminateOffset: 0

                    SequentialAnimation on indeterminateOffset {
                        running: modal.visible && bar.indeterminate && !Motion.reduced
                        loops: Animation.Infinite
                        NumberAnimation {
                            from: 0
                            to: bar.width * 0.65
                            duration: 700
                            easing.type: Easing.InOutSine
                        }
                        NumberAnimation {
                            from: bar.width * 0.65
                            to: 0
                            duration: 700
                            easing.type: Easing.InOutSine
                        }
                    }
                }
            }
        }
    }
}
