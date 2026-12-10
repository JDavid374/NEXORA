import QtQuick
import QtQuick.Layouts
import themes 1.0

Item {
    id: chart

    property var bars: []
    property real limitHours: 4.0

    implicitHeight: 168
    implicitWidth: 360

    readonly property real maxAxis: Math.max(limitHours * 1.4, 6.0)

    ColumnLayout {
        anchors.fill: parent
        spacing: 8

        Item {
            Layout.fillWidth: true
            Layout.fillHeight: true

            // Linea de tope diario configurado
            Rectangle {
                id: limitLine
                anchors.left: parent.left
                anchors.right: parent.right
                height: 1.5
                y: parent.height - (chart.limitHours / chart.maxAxis) * parent.height
                color: Theme.warning
                opacity: 0.75
                z: 2

                Text {
                    anchors.right: parent.right
                    anchors.bottom: parent.top
                    anchors.bottomMargin: 2
                    text: "Tope diario: " + chart.limitHours.toFixed(1) + " h"
                    font.family: Theme.fontMono
                    font.pixelSize: 10
                    color: Theme.warning
                }
            }

            RowLayout {
                anchors.fill: parent
                spacing: 10

                Repeater {
                    model: chart.bars
                    delegate: ColumnLayout {
                        required property var modelData
                        Layout.fillWidth: true
                        Layout.fillHeight: true
                        spacing: 4

                        Item {
                            Layout.fillWidth: true
                            Layout.fillHeight: true

                            Rectangle {
                                anchors.bottom: parent.bottom
                                anchors.horizontalCenter: parent.horizontalCenter
                                width: Math.min(parent.width * 0.65, 34)
                                height: Math.max(6, Math.min(parent.height, (Number(modelData.hours || 0) / chart.maxAxis) * parent.height))
                                radius: 6
                                color: Number(modelData.hours || 0) > chart.limitHours
                                       ? Theme.error
                                       : (Number(modelData.hours || 0) > 0 ? Theme.primary : Theme.surfaceSecondary)

                                Behavior on height {
                                    NumberAnimation { duration: Motion.stateTransition; easing.type: Easing.OutCubic }
                                }
                            }
                        }

                        Text {
                            Layout.alignment: Qt.AlignHCenter
                            text: modelData.day || ""
                            font.family: Theme.fontBody
                            font.pixelSize: 11
                            color: Theme.textSecondary
                        }
                    }
                }
            }
        }
    }
}
