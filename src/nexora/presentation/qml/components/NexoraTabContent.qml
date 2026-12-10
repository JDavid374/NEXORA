import QtQuick
import themes 1.0

Item {
    id: container

    property int currentIndex: 0
    property int _prevIndex: 0
    default property alias contentData: contentWrapper.data

    clip: true

    onCurrentIndexChanged: {
        if (currentIndex === _prevIndex)
            return
        var forward = currentIndex > _prevIndex
        _prevIndex = currentIndex

        if (Motion.reduced) {
            contentWrapper.x = 0
            contentWrapper.opacity = 1.0
            return
        }

        slideAnim.stop()
        // Si vamos a una pestana a la derecha (forward), entra desde la derecha (+36 -> 0).
        // Si vamos a una pestana a la izquierda (!forward), entra desde la izquierda (-36 -> 0).
        slideAnim.fromX = forward ? 36 : -36
        slideAnim.restart()
    }

    Item {
        id: contentWrapper
        width: parent.width
        height: parent.height
        x: 0
        opacity: 1.0
    }

    ParallelAnimation {
        id: slideAnim
        property real fromX: 36

        NumberAnimation {
            target: contentWrapper
            property: "x"
            from: slideAnim.fromX
            to: 0
            duration: Motion.tabTransition
            easing.type: Easing.OutCubic
        }
        NumberAnimation {
            target: contentWrapper
            property: "opacity"
            from: 0.0
            to: 1.0
            duration: Motion.tabTransition
            easing.type: Easing.OutCubic
        }
    }
}
