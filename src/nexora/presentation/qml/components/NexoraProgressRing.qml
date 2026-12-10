import QtQuick
import QtQuick.Layouts
import themes 1.0

Item {
    id: root

    property var slices: []
    property string centerValue: "0%"
    property string centerLabel: "Ocupación"
    property bool donut: true
    property real strokeRatio: 0.24

    implicitWidth: 220
    implicitHeight: 210

    onSlicesChanged: canvas.requestPaint()

    Connections {
        target: Theme
        function onDarkChanged() { canvas.requestPaint() }
    }

    ColumnLayout {
        anchors.fill: parent
        spacing: 10

        Item {
            Layout.alignment: Qt.AlignHCenter
            width: 148
            height: 148

            Canvas {
                id: canvas
                anchors.fill: parent
                antialiasing: true
                onPaint: {
                    var ctx = getContext("2d")
                    ctx.reset()
                    var cx = width / 2
                    var cy = height / 2
                    var radius = Math.min(cx, cy) - 8
                    var lineW = root.donut ? radius * root.strokeRatio : radius

                    var total = 0
                    for (var i = 0; i < root.slices.length; i++) {
                        total += Number(root.slices[i].value || 0)
                    }

                    if (total <= 0) {
                        ctx.beginPath()
                        ctx.arc(cx, cy, root.donut ? radius - lineW / 2 : radius, 0, Math.PI * 2)
                        if (root.donut) {
                            ctx.strokeStyle = Theme.surfaceSecondary.toString()
                            ctx.lineWidth = lineW
                            ctx.stroke()
                        } else {
                            ctx.fillStyle = Theme.surfaceSecondary.toString()
                            ctx.fill()
                        }
                        return
                    }

                    var startAngle = -Math.PI / 2
                    for (var j = 0; j < root.slices.length; j++) {
                        var val = Number(root.slices[j].value || 0)
                        if (val <= 0) continue
                        var sweep = (val / total) * Math.PI * 2
                        var col = root.slices[j].color || Theme.primary.toString()

                        ctx.beginPath()
                        if (root.donut) {
                            ctx.arc(cx, cy, radius - lineW / 2, startAngle, startAngle + sweep)
                            ctx.strokeStyle = col
                            ctx.lineWidth = lineW
                            ctx.lineCap = "butt"
                            ctx.stroke()
                        } else {
                            ctx.moveTo(cx, cy)
                            ctx.arc(cx, cy, radius, startAngle, startAngle + sweep)
                            ctx.closePath()
                            ctx.fillStyle = col
                            ctx.fill()
                        }
                        startAngle += sweep
                    }
                }
            }

            Column {
                visible: root.donut
                anchors.centerIn: parent
                spacing: 2

                Text {
                    anchors.horizontalCenter: parent.horizontalCenter
                    text: root.centerValue
                    font.family: Theme.fontDisplay
                    font.pixelSize: 20
                    font.weight: Font.Bold
                    color: Theme.textPrimary
                }
                Text {
                    anchors.horizontalCenter: parent.horizontalCenter
                    text: root.centerLabel
                    font.family: Theme.fontBody
                    font.pixelSize: 11
                    color: Theme.textSecondary
                }
            }
        }

        Flow {
            Layout.fillWidth: true
            spacing: 10

            Repeater {
                model: root.slices
                delegate: Row {
                    required property var modelData
                    spacing: 5
                    Rectangle {
                        width: 9
                        height: 9
                        radius: 4.5
                        anchors.verticalCenter: parent.verticalCenter
                        color: modelData.color || Theme.primary
                    }
                    Text {
                        text: modelData.label + " (" + modelData.value + ")"
                        font.family: Theme.fontBody
                        font.pixelSize: 11
                        color: Theme.textSecondary
                    }
                }
            }
        }
    }
}
