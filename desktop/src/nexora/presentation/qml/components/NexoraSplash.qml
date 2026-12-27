import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import QtQuick.Window

Window {
    id: splash

    property string statusText: "Iniciando aplicación..."
    property int progressValue: 10
    property string logoUrl: ""

    width: 420
    height: 200
    flags: Qt.SplashScreen | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint
    color: "transparent"
    visible: true

    Component.onCompleted: {
        var availW = Screen.desktopAvailableWidth > 0 ? Screen.desktopAvailableWidth : 1440
        var availH = Screen.desktopAvailableHeight > 0 ? Screen.desktopAvailableHeight : 900
        x = Math.round((availW - width) / 2)
        y = Math.round((availH - height) / 2)
    }

    Rectangle {
        anchors.fill: parent
        radius: 16
        color: "#101A2D"
        border.width: 1
        border.color: "#2A3B53"

        ColumnLayout {
            anchors.fill: parent
            anchors.margins: 28
            spacing: 14

            Image {
                visible: splash.logoUrl.length > 0
                source: splash.logoUrl
                fillMode: Image.PreserveAspectFit
                mipmap: true
                smooth: true
                Layout.alignment: Qt.AlignHCenter
                Layout.preferredWidth: 190
                Layout.preferredHeight: 48
            }

            Text {
                visible: splash.logoUrl.length === 0
                text: "NEXORA"
                font.family: "Space Grotesk"
                font.pixelSize: 24
                font.weight: Font.Bold
                color: "#F3F6FC"
                Layout.alignment: Qt.AlignHCenter
            }

            Text {
                text: splash.statusText
                font.family: "Inter"
                font.pixelSize: 13
                color: "#A7B6CB"
                horizontalAlignment: Text.AlignHCenter
                Layout.fillWidth: true
            }

            ProgressBar {
                id: bar
                Layout.fillWidth: true
                from: 0
                to: 100
                value: splash.progressValue

                Behavior on value {
                    NumberAnimation { duration: 180; easing.type: Easing.OutCubic }
                }

                background: Rectangle {
                    implicitHeight: 8
                    radius: 4
                    color: "#18263B"
                }

                contentItem: Item {
                    implicitHeight: 8
                    Rectangle {
                        width: bar.visualPosition * parent.width
                        height: parent.height
                        radius: 4
                        color: "#2563EB"
                    }
                }
            }
        }
    }
}
