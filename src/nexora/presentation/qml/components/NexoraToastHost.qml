import QtQuick
import QtQuick.Layouts
import themes 1.0

Item {
    id: host

    anchors.fill: parent
    z: 999
    clip: true

    property var queue: []
    property bool showing: false
    property string currentTitle: ""
    property string currentMessage: ""
    property string currentLevel: "info"

    readonly property color accentColor: {
        if (currentLevel === "success") return Theme.success
        if (currentLevel === "warning") return Theme.warning
        if (currentLevel === "error") return Theme.error
        return Theme.info
    }

    function enqueue(title, message, level) {
        queue = []
        toastAnim.stop()
        currentTitle = title || ""
        currentMessage = message || ""
        currentLevel = level || "info"
        showing = true
        toastAnim.restart()
    }

    function _showNext() {
        if (queue.length === 0) {
            showing = false
            return
        }
        var nextItem = queue.shift()
        currentTitle = nextItem.title
        currentMessage = nextItem.message
        currentLevel = nextItem.level
        showing = true
        toastAnim.restart()
    }

    Rectangle {
        id: toastCard
        width: 340
        implicitHeight: Math.max(66, contentRow.implicitHeight + 24)
        height: implicitHeight
        anchors.right: parent.right
        anchors.rightMargin: 20
        y: -(height + 24)
        visible: host.showing
        radius: Theme.radiusMd
        color: Theme.surfaceElevated
        border.width: 1
        border.color: Theme.border

        // Barra lateral de acento semantico
        Rectangle {
            width: 5
            anchors.left: parent.left
            anchors.top: parent.top
            anchors.bottom: parent.bottom
            radius: Theme.radiusMd
            color: host.accentColor
        }

        RowLayout {
            id: contentRow
            anchors.fill: parent
            anchors.leftMargin: 16
            anchors.rightMargin: 14
            anchors.topMargin: 12
            anchors.bottomMargin: 12
            spacing: 10

            ColumnLayout {
                Layout.fillWidth: true
                spacing: 3

                Text {
                    text: host.currentTitle
                    font.family: Theme.fontDisplay
                    font.pixelSize: 13
                    font.weight: Font.DemiBold
                    color: Theme.textPrimary
                    elide: Text.ElideRight
                    Layout.fillWidth: true
                }

                Text {
                    visible: host.currentMessage.length > 0
                    text: host.currentMessage
                    font.family: Theme.fontBody
                    font.pixelSize: 12
                    color: Theme.textSecondary
                    wrapMode: Text.WordWrap
                    Layout.fillWidth: true
                }
            }
        }
    }

    SequentialAnimation {
        id: toastAnim
        onFinished: host._showNext()

        // Entrada: baja con Ease In marcado en 0.8 s (800 ms)
        NumberAnimation {
            target: toastCard
            property: "y"
            from: -(toastCard.height + 24)
            to: 18
            duration: Motion.toastEnter
            easing.type: Easing.InCubic
        }

        // Permanencia visible: 3.0 s (3000 ms) independientes de entrada y salida
        PauseAnimation {
            duration: Motion.toastHold
        }

        // Salida: sube con Ease Out marcado en 0.8 s (800 ms)
        NumberAnimation {
            target: toastCard
            property: "y"
            from: 18
            to: -(toastCard.height + 24)
            duration: Motion.toastExit
            easing.type: Easing.OutCubic
        }
    }
}
