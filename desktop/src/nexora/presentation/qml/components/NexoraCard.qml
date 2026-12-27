import QtQuick
import QtQuick.Layouts
import themes 1.0

Rectangle {
    id: card

    property string title: ""
    property string subtitle: ""
    property int padding: Theme.spaceMd
    default property alias contentData: bodyContainer.data

    radius: Theme.radiusMd
    color: Theme.surface
    border.width: 1
    border.color: Theme.border
    implicitHeight: mainColumn.implicitHeight + padding * 2

    Behavior on color { ColorAnimation { duration: Motion.themeTransition } }
    Behavior on border.color { ColorAnimation { duration: Motion.themeTransition } }

    ColumnLayout {
        id: mainColumn
        anchors.fill: parent
        anchors.margins: card.padding
        spacing: Theme.spaceSm

        ColumnLayout {
            visible: card.title.length > 0 || card.subtitle.length > 0
            Layout.fillWidth: true
            spacing: 2

            Text {
                visible: card.title.length > 0
                text: card.title
                font.family: Theme.fontDisplay
                font.pixelSize: 15
                font.weight: Font.DemiBold
                color: Theme.textPrimary
                elide: Text.ElideRight
                Layout.fillWidth: true
            }

            Text {
                visible: card.subtitle.length > 0
                text: card.subtitle
                font.family: Theme.fontBody
                font.pixelSize: 12
                color: Theme.textSecondary
                wrapMode: Text.WordWrap
                Layout.fillWidth: true
            }
        }

        ColumnLayout {
            id: bodyContainer
            Layout.fillWidth: true
            Layout.fillHeight: true
            spacing: Theme.spaceSm
        }
    }
}
