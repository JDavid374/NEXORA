import QtQuick
import QtQuick.Controls
import themes 1.0

Popup {
    id: root

    enter: Transition {
        ParallelAnimation {
            NumberAnimation {
                property: "opacity"
                from: 0.0
                to: 1.0
                duration: Motion.reduced ? 0 : 280
                easing.type: Easing.OutCubic
            }
            NumberAnimation {
                property: "scale"
                from: 0.90
                to: 1.0
                duration: Motion.reduced ? 0 : 280
                easing.type: Easing.OutCubic
            }
        }
    }

    exit: Transition {
        ParallelAnimation {
            NumberAnimation {
                property: "opacity"
                from: 1.0
                to: 0.0
                duration: Motion.reduced ? 0 : 220
                easing.type: Easing.InCubic
            }
            NumberAnimation {
                property: "scale"
                from: 1.0
                to: 0.92
                duration: Motion.reduced ? 0 : 220
                easing.type: Easing.InCubic
            }
        }
    }
}
