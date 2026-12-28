import QtQuick
import QtQuick.Layouts
import themes 1.0

// Ventanita flotante lateral para presentar a AssisGo la primera vez que se abre,
// sin oscurecer la pantalla ni bloquear el resto de la interfaz.
Rectangle {
    id: introCard
    objectName: "nexoraAssisGoIntroCard"
    z: 880
    visible: active
    opacity: active ? 1.0 : 0.0
    focus: false

    property bool active: false
    property bool drawerOpen: false

    signal acknowledged()

    width: 340
    implicitHeight: introCol.implicitHeight + 32
    height: implicitHeight
    radius: Theme.radiusLg
    color: Theme.surfaceElevated
    border.width: 1.5
    border.color: Theme.primary

    // Ubicada a un lado sin tapar la zona principal del chat:
    // si el panel lateral derecho esta abierto, flota a su izquierda;
    // si se abrio desde Intelligence -> AssisGo, flota en la esquina inferior derecha.
    x: {
        if (!parent) return 24
        if (drawerOpen) {
            return Math.max(20, parent.width - 390 - width - 20)
        }
        return Math.max(20, parent.width - width - 24)
    }
    y: {
        if (!parent) return 80
        if (drawerOpen) {
            return Math.max(76, Math.min(parent.height - height - 24, 96))
        }
        return Math.max(76, parent.height - height - 92)
    }

    Behavior on opacity {
        enabled: !Motion.reduced
        NumberAnimation { duration: 160; easing.type: Easing.OutCubic }
    }

    ColumnLayout {
        id: introCol
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.top: parent.top
        anchors.margins: 16
        spacing: 10

        RowLayout {
            Layout.fillWidth: true
            spacing: 8

            NexoraBadge {
                text: "Guía rápida · AssisGo"
                tone: Theme.primary
            }

            Item { Layout.fillWidth: true }
        }

        Text {
            Layout.fillWidth: true
            text: "Conoce a tu asistente NEXORA AssisGo"
            font.family: Theme.fontDisplay
            font.pixelSize: 15
            font.weight: Font.Bold
            color: Theme.textPrimary
            wrapMode: Text.Wrap
        }

        Text {
            Layout.fillWidth: true
            text: "AssisGo es tu asistente personal integrado en toda la aplicación. Puedes preguntarle qué clases, tareas o entregas tienes hoy y esta semana, buscar huecos libres en tu agenda o adjuntar documentos e imágenes para ayudarte a analizarlos."
            font.family: Theme.fontBody
            font.pixelSize: 12
            color: Theme.textSecondary
            wrapMode: Text.Wrap
            lineHeight: 1.35
        }

        Text {
            Layout.fillWidth: true
            text: "También puede crear actividades, generar o reorganizar planes de estudio, agendar eventos y sincronizar calendarios: siempre te mostrará una vista previa antes de modificar nada, para que tú decidas si confirmar o rechazar."
            font.family: Theme.fontBody
            font.pixelSize: 12
            color: Theme.textSecondary
            wrapMode: Text.Wrap
            lineHeight: 1.35
        }

        Text {
            Layout.fillWidth: true
            text: "Tip: haz clic derecho en cualquier mensaje para copiarlo, editarlo o reenviarlo, y usa «Compartir» arriba si deseas exportar la conversación."
            font.family: Theme.fontBody
            font.pixelSize: 11
            font.italic: true
            color: Theme.textSecondary
            wrapMode: Text.Wrap
        }

        RowLayout {
            Layout.fillWidth: true
            Layout.topMargin: 4
            Item { Layout.fillWidth: true }

            NexoraButton {
                objectName: "assisGoIntroAckButton"
                text: "Entendido"
                variant: "primary"
                onClicked: {
                    introCard.active = false
                    introCard.acknowledged()
                }
            }
        }
    }
}
