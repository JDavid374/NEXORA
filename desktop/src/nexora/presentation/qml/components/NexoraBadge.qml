import QtQuick
import themes 1.0

Rectangle {
    id: badge

    property string text: ""
    property color tone: Theme.info

    implicitHeight: 24
    implicitWidth: badgeText.implicitWidth + 18
    radius: 12
    color: Qt.rgba(tone.r, tone.g, tone.b, Theme.dark ? 0.22 : 0.12)
    border.width: 1
    border.color: Qt.rgba(tone.r, tone.g, tone.b, 0.45)

    Text {
        id: badgeText
        anchors.centerIn: parent
        text: badge.text
        font.family: Theme.fontBody
        font.pixelSize: 11
        font.weight: Font.DemiBold
        color: badge.tone
    }
}
