import QtQuick
import QtQuick.Layouts
import themes 1.0
import components 1.0

Item {
    id: root
    property int activeTab: appRouter ? appRouter.getSubTab("intelligence") : 0
    onActiveTabChanged: {
        if (appRouter)
            appRouter.setSubTab("intelligence", activeTab)
    }
    readonly property var tabs: ["Recomendaciones", "Productividad", "Simulador What-If", "Asistente IA"]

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
                title: "Intelligence — " + root.tabs[root.activeTab]
                subtitle: "Módulo preparado para Fase 5 (recomendaciones deterministas, métricas de productividad, simulador What-If e IA opcional desacoplada)."

                NexoraBadge {
                    text: "Post-MVP v1.1: Fase 5"
                    tone: Theme.intelligenceAccent
                }

                Item { Layout.fillHeight: true }
            }
        }
    }
}
