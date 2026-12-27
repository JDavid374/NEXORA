import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import themes 1.0

Rectangle {
    id: sidebar

    property bool collapsed: false
    property string currentModule: "dashboard"
    property string logoUrl: ""
    property string iconUrl: ""

    signal moduleSelected(string moduleId)
    signal toggleCollapseRequested()
    signal exitRequested()

    implicitWidth: collapsed ? 76 : 244
    color: Theme.surface
    border.width: 1
    border.color: Theme.border

    Behavior on implicitWidth {
        NumberAnimation { duration: Motion.sidebarToggle; easing.type: Easing.InOutCubic }
    }
    Behavior on color { ColorAnimation { duration: Motion.themeTransition } }
    Behavior on border.color { ColorAnimation { duration: Motion.themeTransition } }

    readonly property var navItems: [
        { id: "dashboard", label: "Dashboard", shortTag: "DB", accent: Theme.primary },
        { id: "planner", label: "Planner", shortTag: "PL", accent: Theme.plannerAccent },
        { id: "tasks", label: "Tasks", shortTag: "TK", accent: Theme.tasksAccent },
        { id: "sync", label: "Sync", shortTag: "SY", accent: Theme.syncAccent },
        { id: "intelligence", label: "Intelligence", shortTag: "IN", accent: Theme.intelligenceAccent },
        { id: "settings", label: "Configuración", shortTag: "CF", accent: Theme.neutral }
    ]

    ColumnLayout {
        anchors.fill: parent
        anchors.margins: 12
        spacing: 8

        // Cabecera de marca NEXORA
        RowLayout {
            Layout.fillWidth: true
            Layout.preferredHeight: 52
            spacing: 10

            Image {
                visible: !sidebar.collapsed && sidebar.logoUrl.length > 0
                source: sidebar.logoUrl
                fillMode: Image.PreserveAspectFit
                mipmap: true
                smooth: true
                Layout.fillWidth: true
                Layout.preferredHeight: 40
            }

            Image {
                visible: sidebar.collapsed && sidebar.iconUrl.length > 0
                source: sidebar.iconUrl
                fillMode: Image.PreserveAspectFit
                mipmap: true
                smooth: true
                Layout.preferredWidth: 36
                Layout.preferredHeight: 36
                Layout.alignment: Qt.AlignHCenter
            }

            Text {
                visible: (!sidebar.collapsed && sidebar.logoUrl.length === 0) || (sidebar.collapsed && sidebar.iconUrl.length === 0)
                text: sidebar.collapsed ? "NX" : "NEXORA"
                font.family: Theme.fontDisplay
                font.pixelSize: 18
                font.weight: Font.Bold
                color: Theme.primary
                Layout.fillWidth: true
            }
        }

        Rectangle {
            Layout.fillWidth: true
            height: 1
            color: Theme.border
        }

        // Navegacion principal
        ColumnLayout {
            Layout.fillWidth: true
            spacing: 4

            Repeater {
                model: sidebar.navItems
                delegate: Rectangle {
                    required property var modelData
                    readonly property bool active: sidebar.currentModule === modelData.id

                    Layout.fillWidth: true
                    height: 42
                    radius: Theme.radiusSm
                    color: active ? Theme.selection : (itemArea.containsMouse ? Theme.surfaceSecondary : "transparent")

                    Behavior on color { ColorAnimation { duration: Motion.hoverTransition; easing.type: Easing.OutQuad } }

                    // Indicador lateral activo
                    Rectangle {
                        visible: active
                        width: 4
                        height: 22
                        radius: 2
                        anchors.left: parent.left
                        anchors.leftMargin: 3
                        anchors.verticalCenter: parent.verticalCenter
                        color: modelData.accent
                    }

                    RowLayout {
                        anchors.fill: parent
                        anchors.leftMargin: sidebar.collapsed ? 0 : 14
                        anchors.rightMargin: sidebar.collapsed ? 0 : 12
                        spacing: 12

                        Rectangle {
                            width: 28
                            height: 28
                            radius: 7
                            Layout.alignment: sidebar.collapsed ? Qt.AlignHCenter : Qt.AlignVCenter
                            color: active ? modelData.accent : Theme.surfaceSecondary

                            Text {
                                anchors.centerIn: parent
                                text: modelData.shortTag
                                font.family: Theme.fontMono
                                font.pixelSize: 11
                                font.weight: Font.Bold
                                color: active ? "#FFFFFF" : Theme.textSecondary
                            }
                        }

                        Text {
                            visible: !sidebar.collapsed
                            text: modelData.label
                            font.family: Theme.fontBody
                            font.pixelSize: 13
                            font.weight: active ? Font.DemiBold : Font.Normal
                            color: active ? Theme.textPrimary : Theme.textSecondary
                            elide: Text.ElideRight
                            Layout.fillWidth: true
                        }
                    }

                    MouseArea {
                        id: itemArea
                        anchors.fill: parent
                        hoverEnabled: true
                        cursorShape: Qt.PointingHandCursor
                        onClicked: sidebar.moduleSelected(modelData.id)
                    }
                }
            }
        }

        Item { Layout.fillHeight: true }

        Rectangle {
            Layout.fillWidth: true
            height: 1
            color: Theme.border
        }

        // Boton colapsar / expandir barra lateral
        NexoraButton {
            Layout.fillWidth: true
            variant: "ghost"
            text: sidebar.collapsed ? "»" : "«  Contraer menú"
            onClicked: sidebar.toggleCollapseRequested()
        }

        // Boton explicito de salida segura
        NexoraButton {
            Layout.fillWidth: true
            variant: "danger"
            text: sidebar.collapsed ? "✕" : "Salir de NEXORA"
            onClicked: sidebar.exitRequested()
        }
    }
}
