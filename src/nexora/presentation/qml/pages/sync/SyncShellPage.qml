import QtQuick
import QtQuick.Layouts
import themes 1.0
import components 1.0

Item {
    id: root
    property int activeTab: appRouter ? appRouter.getSubTab("sync") : 0
    onActiveTabChanged: {
        if (appRouter)
            appRouter.setSubTab("sync", activeTab)
    }
    readonly property var tabs: ["Conexiones", "Sincronización", "Conflictos", "Historial"]

    ColumnLayout {
        anchors.fill: parent
        anchors.margins: Theme.spaceLg
        spacing: Theme.spaceMd

        RowLayout {
            spacing: 8
            Repeater {
                model: root.tabs
                delegate: NexoraButton {
                    required property int index
                    required property string modelData
                    text: modelData
                    variant: root.activeTab === index ? "primary" : "secondary"
                    onClicked: root.activeTab = index
                }
            }
        }

        NexoraTabContent {
            Layout.fillWidth: true
            Layout.fillHeight: true
            currentIndex: root.activeTab

            NexoraCard {
                anchors.fill: parent
                title: "Sync — " + root.tabs[root.activeTab]
                subtitle: "Módulo preparado para Fase 6 (Google Calendar OAuth 2.0 PKCE, sincronización idempotente, recordatorios y soporte ICS)."

                NexoraBadge {
                    text: "Post-MVP v1.2: Fase 6"
                    tone: Theme.syncAccent
                }

                Item { Layout.fillHeight: true }
            }
        }
    }
}
