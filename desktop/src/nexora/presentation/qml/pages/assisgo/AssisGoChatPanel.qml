import QtQuick
import QtQuick.Controls
import QtQuick.Dialogs
import QtQuick.Layouts
import themes 1.0
import components 1.0

Item {
    id: panel

    property bool compactMode: true

    onVisibleChanged: {
        if (visible && !compactMode && typeof appShell !== "undefined" && appShell) {
            appShell.requestTutorialIfNeeded("assisgo")
        }
    }
    Component.onCompleted: {
        if (visible && !compactMode && typeof appShell !== "undefined" && appShell) {
            appShell.requestTutorialIfNeeded("assisgo")
        }
    }

    function sendCurrentPrompt() {
        var txt = promptInput.text.trim()
        if (!txt || assisgoVm.isStreaming)
            return
        promptInput.text = ""
        assisgoVm.sendMessage(txt)
    }

    function statusBadgeText(estado) {
        if (estado === "pending_confirmation") return "Pendiente de confirmación"
        if (estado === "executing") return "Aplicando..."
        if (estado === "confirmed") return "Confirmada y aplicada"
        if (estado === "rejected") return "Cancelada"
        if (estado === "expired_stale") return "Desactualizada · Regenerar"
        if (estado === "failed") return "Error al aplicar"
        return estado
    }

    function statusBadgeTone(estado) {
        if (estado === "confirmed") return Theme.success
        if (estado === "executing") return Theme.info
        if (estado === "rejected") return Theme.textSecondary
        if (estado === "expired_stale") return Theme.warning
        if (estado === "failed") return Theme.error
        return Theme.intelligenceAccent
    }

    Connections {
        target: assisgoVm
        function onUsageNoticeRequired(msg) {
            usageNoticeText.text = msg
            assisgoUsageNoticePopup.open()
        }
        function onMessagesChanged() {
            scrollToBottomTimer.restart()
        }
        function onStreamingChanged() {
            scrollToBottomTimer.restart()
        }
        function onOperationsChanged() {
            scrollToBottomTimer.restart()
        }
    }

    Timer {
        id: scrollToBottomTimer
        interval: 40
        repeat: false
        onTriggered: {
            if (chatScrollView.ScrollBar.vertical) {
                chatScrollView.ScrollBar.vertical.position = Math.max(
                    0.0,
                    1.0 - chatScrollView.ScrollBar.vertical.size
                )
            }
        }
    }

    FileDialog {
        id: attachFileDialog
        title: "Adjuntar documento, imagen o transcripción"
        nameFilters: [
            "Archivos compatibles (*.pdf *.docx *.txt *.md *.csv *.json *.png *.jpg *.jpeg *.webp *.srt *.vtt)",
            "Todos los archivos (*)"
        ]
        onAccepted: assisgoVm.attachFile(selectedFile)
    }

    FileDialog {
        id: exportHtmlDialog
        title: "Exportar conversación para lectura (HTML)"
        fileMode: FileDialog.SaveFile
        defaultSuffix: "html"
        selectedFile: assisgoVm.defaultShareBaseName + ".html"
        nameFilters: ["Página web HTML (*.html)"]
        onAccepted: assisgoVm.exportActiveConversationHtml(selectedFile.toString())
    }

    FileDialog {
        id: exportChatFileDialog
        title: "Exportar chat portable para NEXORA (.nexora-chat)"
        fileMode: FileDialog.SaveFile
        defaultSuffix: "nexora-chat"
        selectedFile: assisgoVm.defaultShareBaseName + ".nexora-chat"
        nameFilters: ["Chat de NEXORA (*.nexora-chat)"]
        onAccepted: assisgoVm.exportActiveConversationChatFile(selectedFile.toString())
    }

    FileDialog {
        id: importChatFileDialog
        title: "Importar conversación de NEXORA (.nexora-chat)"
        fileMode: FileDialog.OpenFile
        nameFilters: ["Chat de NEXORA (*.nexora-chat)", "Todos los archivos (*)"]
        onAccepted: assisgoVm.importConversationChatFile(selectedFile.toString())
    }

    // =========================================================================
    // ESTADO BLOQUEADO GUIADO: IA DESACTIVADA
    // =========================================================================
    ColumnLayout {
        anchors.fill: parent
        anchors.margins: panel.compactMode ? Theme.spaceMd : Theme.spaceLg
        spacing: Theme.spaceMd
        visible: !assisgoVm.aiEnabled

        NexoraCard {
            Layout.fillWidth: true
            title: "NEXORA AssisGo requiere IA activa"
            subtitle: "El asistente conversacional opera con IA Local (100% privada) o IA en la Nube."

            ColumnLayout {
                Layout.fillWidth: true
                spacing: 10

                Text {
                    text: "La Inteligencia Artificial está desactivada en este momento. Para conversar con AssisGo, consultar tu semana o confirmar acciones sobre tus horarios, tareas y calendarios, activa una opción de IA en Configuración."
                    font.family: Theme.fontBody
                    font.pixelSize: 12
                    color: Theme.textSecondary
                    wrapMode: Text.WordWrap
                    Layout.fillWidth: true
                }

                RowLayout {
                    Layout.fillWidth: true
                    spacing: 8

                    NexoraButton {
                        text: "Configurar IA →"
                        variant: "primary"
                        onClicked: assisgoVm.openAiSettings()
                    }
                    Item { Layout.fillWidth: true }
                }
            }
        }

        Item { Layout.fillHeight: true }
    }

    // =========================================================================
    // INTERFAZ CONVERSACIONAL ACTIVA
    // =========================================================================
    ColumnLayout {
        anchors.fill: parent
        anchors.margins: panel.compactMode ? Theme.spaceMd : Theme.spaceLg
        spacing: 10
        visible: assisgoVm.aiEnabled

        // Barra de hilos + proveedor activo
        RowLayout {
            Layout.fillWidth: true
            spacing: 6

            NexoraBadge {
                text: assisgoVm.aiMode === "local_sidecar" ? "IA Local" : "IA Nube"
                tone: Theme.intelligenceAccent
            }

            Text {
                text: assisgoVm.activeModelName
                font.family: Theme.fontMono
                font.pixelSize: 11
                color: Theme.textSecondary
                elide: Text.ElideRight
                Layout.fillWidth: true
            }

            NexoraButton {
                id: shareChatBtn
                text: "Compartir"
                variant: "ghost"
                enabled: !assisgoVm.isStreaming
                onClicked: shareChatMenu.popup(0, shareChatBtn.height)

                Menu {
                    id: shareChatMenu
                    width: 280

                    MenuItem {
                        text: "Exportar para lectura (HTML)"
                        enabled: assisgoVm.activeConversationId > 0 && assisgoVm.messages.length > 0
                        onTriggered: exportHtmlDialog.open()
                    }

                    MenuItem {
                        text: "Exportar chat para NEXORA (.nexora-chat)"
                        enabled: assisgoVm.activeConversationId > 0 && assisgoVm.messages.length > 0
                        onTriggered: exportChatFileDialog.open()
                    }

                    MenuSeparator {}

                    MenuItem {
                        text: "Importar chat (.nexora-chat)"
                        enabled: !assisgoVm.isStreaming
                        onTriggered: importChatFileDialog.open()
                    }
                }
            }

            NexoraButton {
                text: "+ Nuevo"
                variant: "secondary"
                enabled: !assisgoVm.isStreaming
                onClicked: assisgoVm.newConversation()
            }

            NexoraButton {
                visible: assisgoVm.activeConversationId > 0
                text: "Borrar"
                variant: "ghost"
                enabled: !assisgoVm.isStreaming
                onClicked: assisgoVm.deleteConversation(assisgoVm.activeConversationId)
            }
        }

        // Selector compacto de conversaciones recientes
        RowLayout {
            Layout.fillWidth: true
            visible: assisgoVm.conversations.length > 0
            spacing: 6

            Flickable {
                Layout.fillWidth: true
                height: 30
                contentWidth: convRow.implicitWidth
                clip: true

                Row {
                    id: convRow
                    spacing: 6

                    Repeater {
                        model: assisgoVm.conversations
                        delegate: Rectangle {
                            required property var modelData
                            property bool isCurrent: modelData.id === assisgoVm.activeConversationId
                            height: 28
                            width: Math.min(180, convLabel.implicitWidth + 20)
                            radius: Theme.radiusSm
                            color: isCurrent ? Theme.primary : Theme.surfaceSecondary
                            border.width: 1
                            border.color: isCurrent ? Theme.primary : Theme.border

                            Text {
                                id: convLabel
                                anchors.centerIn: parent
                                width: parent.width - 14
                                text: modelData.titulo
                                font.family: Theme.fontBody
                                font.pixelSize: 11
                                font.weight: isCurrent ? Font.DemiBold : Font.Normal
                                color: isCurrent ? Theme.primaryContrast : Theme.textPrimary
                                elide: Text.ElideRight
                                horizontalAlignment: Text.AlignHCenter
                            }

                            MouseArea {
                                anchors.fill: parent
                                cursorShape: Qt.PointingHandCursor
                                onClicked: assisgoVm.selectConversation(modelData.id)
                            }
                        }
                    }
                }
            }
        }

        // Banner de ultimo recordatorio disparado (gancho context_ref en 1 clic)
        Rectangle {
            Layout.fillWidth: true
            visible: assisgoVm.hasLatestReminder && !assisgoVm.hasContextRef
            implicitHeight: remBannerRow.implicitHeight + 14
            radius: Theme.radiusMd
            color: Theme.surfaceElevated
            border.width: 1
            border.color: Theme.intelligenceAccent

            RowLayout {
                id: remBannerRow
                anchors.fill: parent
                anchors.margins: 7
                spacing: 6

                Text {
                    Layout.fillWidth: true
                    text: "Recordatorio reciente: " + assisgoVm.latestReminderTitle
                    font.family: Theme.fontBody
                    font.pixelSize: 11
                    color: Theme.textPrimary
                    elide: Text.ElideRight
                }
                NexoraButton {
                    text: "Consultar"
                    variant: "primary"
                    onClicked: assisgoVm.useLatestReminderAsContext()
                }
                NexoraButton {
                    text: "×"
                    variant: "ghost"
                    onClicked: assisgoVm.dismissLatestReminder()
                }
            }
        }

        // Area principal de mensajes + tarjetas de confirmacion
        ScrollView {
            id: chatScrollView
            Layout.fillWidth: true
            Layout.fillHeight: true
            contentWidth: availableWidth
            clip: true

            ColumnLayout {
                id: chatContentCol
                width: Math.max(0, chatScrollView.availableWidth - 10)
                spacing: 10

                // Estado vacio con sugerencias rapidas por modulo
                ColumnLayout {
                    Layout.fillWidth: true
                    visible: assisgoVm.messages.length === 0 && !assisgoVm.isStreaming
                    spacing: 8

                    Text {
                        text: "¿En qué te ayudo hoy?"
                        font.family: Theme.fontDisplay
                        font.pixelSize: 15
                        font.weight: Font.Bold
                        color: Theme.textPrimary
                        Layout.fillWidth: true
                    }
                    Text {
                        text: "Consulto tu horario, tareas, huecos libres y Sync al instante. Toda acción que modifique datos te pedirá confirmación explícita antes de aplicarse."
                        font.family: Theme.fontBody
                        font.pixelSize: 12
                        color: Theme.textSecondary
                        wrapMode: Text.WordWrap
                        Layout.fillWidth: true
                    }

                    Repeater {
                        model: assisgoVm.quickSuggestions
                        delegate: Rectangle {
                            required property string modelData
                            Layout.fillWidth: true
                            implicitHeight: suggTxt.implicitHeight + 16
                            radius: Theme.radiusMd
                            color: suggArea.containsMouse ? Theme.surfaceElevated : Theme.surfaceSecondary
                            border.width: 1
                            border.color: Theme.border

                            Text {
                                id: suggTxt
                                anchors.fill: parent
                                anchors.margins: 8
                                text: modelData
                                font.family: Theme.fontBody
                                font.pixelSize: 12
                                color: Theme.textPrimary
                                wrapMode: Text.WordWrap
                            }

                            MouseArea {
                                id: suggArea
                                anchors.fill: parent
                                hoverEnabled: true
                                cursorShape: Qt.PointingHandCursor
                                onClicked: assisgoVm.sendMessage(modelData)
                            }
                        }
                    }
                }

                // Burbujas conversacionales responsivas al ancho del panel activo
                Repeater {
                    model: assisgoVm.messages
                    delegate: Item {
                        id: msgRow
                        required property var modelData
                        readonly property bool isUser: modelData.rol === "user"
                        readonly property real maxBubbleW: Math.max(
                            160,
                            Math.floor(chatContentCol.width * (panel.compactMode ? 0.88 : 0.74))
                        )
                        Layout.fillWidth: true
                        implicitHeight: bubbleRect.implicitHeight

                        Text {
                            id: msgTextMetrics
                            visible: false
                            text: modelData.contenido
                            textFormat: msgRow.isUser ? Text.PlainText : Text.MarkdownText
                            font.family: Theme.fontBody
                            font.pixelSize: 13
                        }

                        Rectangle {
                            id: bubbleRect
                            anchors.right: msgRow.isUser ? msgRow.right : undefined
                            anchors.left: msgRow.isUser ? undefined : msgRow.left
                            width: Math.min(
                                msgRow.maxBubbleW,
                                Math.max(
                                    msgRow.isUser ? 64 : 132,
                                    Math.ceil(msgTextMetrics.implicitWidth) + 24
                                )
                            )
                            implicitHeight: bubbleCol.implicitHeight + 18
                            height: implicitHeight
                            radius: Theme.radiusMd
                            color: msgRow.isUser ? Theme.primary : Theme.surfaceElevated
                            border.width: msgRow.isUser ? 0 : 1
                            border.color: Theme.border
                            clip: true

                            ColumnLayout {
                                id: bubbleCol
                                anchors.left: parent.left
                                anchors.right: parent.right
                                anchors.top: parent.top
                                anchors.margins: 9
                                spacing: 4

                                Text {
                                    Layout.fillWidth: true
                                    text: msgRow.modelData.contenido
                                    textFormat: msgRow.isUser ? Text.PlainText : Text.MarkdownText
                                    font.family: Theme.fontBody
                                    font.pixelSize: 13
                                    color: msgRow.isUser ? Theme.primaryContrast : Theme.textPrimary
                                    linkColor: msgRow.isUser ? Theme.primaryContrast : Theme.primary
                                    wrapMode: Text.Wrap
                                }

                                Text {
                                    Layout.fillWidth: true
                                    visible: msgRow.modelData.hora.length > 0
                                             || (!msgRow.isUser && msgRow.modelData.tokens_total > 0)
                                    text: (msgRow.modelData.hora ? msgRow.modelData.hora : "")
                                          + (!msgRow.isUser && msgRow.modelData.tokens_total > 0
                                             ? (" · " + msgRow.modelData.tokens_total + " tok")
                                             : "")
                                    font.family: Theme.fontMono
                                    font.pixelSize: 10
                                    horizontalAlignment: msgRow.isUser ? Text.AlignRight : Text.AlignLeft
                                    color: msgRow.isUser ? Theme.primaryContrast : Theme.textSecondary
                                    opacity: msgRow.isUser ? 0.78 : 1.0
                                }
                            }

                            MouseArea {
                                anchors.fill: parent
                                acceptedButtons: Qt.RightButton
                                onClicked: function(mouse) {
                                    msgContextMenu.popup(mouse.x, mouse.y)
                                }
                            }

                            Menu {
                                id: msgContextMenu

                                MenuItem {
                                    text: "Copiar mensaje"
                                    onTriggered: assisgoVm.copyMessageText(msgRow.modelData.contenido)
                                }

                                MenuItem {
                                    text: "Editar y reenviar"
                                    visible: msgRow.isUser && msgRow.modelData.id > 0
                                    height: visible ? implicitHeight : 0
                                    enabled: !assisgoVm.isStreaming
                                    onTriggered: {
                                        editMessagePopup.targetMessageId = msgRow.modelData.id
                                        editMessageInput.text = msgRow.modelData.texto_usuario
                                                                ? msgRow.modelData.texto_usuario
                                                                : msgRow.modelData.contenido
                                        editMessagePopup.open()
                                        editMessageInput.forceActiveFocus()
                                    }
                                }

                                MenuItem {
                                    text: "Reenviar"
                                    visible: msgRow.isUser && msgRow.modelData.id > 0
                                    height: visible ? implicitHeight : 0
                                    enabled: !assisgoVm.isStreaming
                                    onTriggered: assisgoVm.resendMessage(
                                        msgRow.modelData.id,
                                        msgRow.modelData.texto_usuario
                                        ? msgRow.modelData.texto_usuario
                                        : msgRow.modelData.contenido
                                    )
                                }
                            }
                        }
                    }
                }

                // Burbuja de streaming SSE en tiempo real
                Rectangle {
                    Layout.fillWidth: true
                    visible: assisgoVm.isStreaming
                    implicitHeight: streamCol.implicitHeight + 18
                    radius: Theme.radiusMd
                    color: Theme.surfaceElevated
                    border.width: 1
                    border.color: Theme.intelligenceAccent
                    clip: true

                    ColumnLayout {
                        id: streamCol
                        anchors.left: parent.left
                        anchors.right: parent.right
                        anchors.top: parent.top
                        anchors.margins: 9
                        spacing: 6

                        RowLayout {
                            Layout.fillWidth: true
                            spacing: 6
                            NexoraBadge {
                                text: "AssisGo pensando..."
                                tone: Theme.intelligenceAccent
                            }
                            Item { Layout.fillWidth: true }
                            NexoraButton {
                                text: "Detener"
                                variant: "ghost"
                                onClicked: assisgoVm.cancelStreaming()
                            }
                        }

                        Text {
                            Layout.fillWidth: true
                            visible: assisgoVm.streamingText.length > 0
                            text: assisgoVm.streamingText
                            textFormat: Text.MarkdownText
                            font.family: Theme.fontBody
                            font.pixelSize: 13
                            color: Theme.textPrimary
                            linkColor: Theme.primary
                            wrapMode: Text.Wrap
                        }
                    }
                }

                // Tarjetas interactivas de confirmacion de escritura (Preview Antes/Despues + Anti-Stale)
                Repeater {
                    model: assisgoVm.writeOperations
                    delegate: Rectangle {
                        id: opCard
                        required property var modelData
                        objectName: "assisgoOpCard_" + modelData.id
                        Layout.fillWidth: true
                        implicitHeight: opCol.implicitHeight + 22
                        radius: Theme.radiusMd
                        color: Theme.surfaceElevated
                        border.width: modelData.estado === "pending_confirmation" ? 2 : 1
                        border.color: panel.statusBadgeTone(modelData.estado)

                        ColumnLayout {
                            id: opCol
                            anchors.fill: parent
                            anchors.margins: 11
                            spacing: 7

                            RowLayout {
                                Layout.fillWidth: true
                                spacing: 6
                                Text {
                                    Layout.fillWidth: true
                                    text: modelData.title
                                    font.family: Theme.fontDisplay
                                    font.pixelSize: 13
                                    font.weight: Font.Bold
                                    color: Theme.textPrimary
                                    wrapMode: Text.WordWrap
                                }
                                NexoraBadge {
                                    text: panel.statusBadgeText(modelData.estado)
                                    tone: panel.statusBadgeTone(modelData.estado)
                                }
                            }

                            Text {
                                Layout.fillWidth: true
                                text: modelData.summary
                                font.family: Theme.fontBody
                                font.pixelSize: 12
                                color: Theme.textSecondary
                                wrapMode: Text.WordWrap
                            }

                            // Bloque Antes (cuando existe)
                            ColumnLayout {
                                Layout.fillWidth: true
                                visible: (modelData.before_items || []).length > 0
                                spacing: 2

                                Text {
                                    text: "Antes:"
                                    font.family: Theme.fontBody
                                    font.pixelSize: 11
                                    font.weight: Font.DemiBold
                                    color: Theme.textSecondary
                                }
                                Repeater {
                                    model: modelData.before_items || []
                                    delegate: Text {
                                        required property var modelData
                                        Layout.fillWidth: true
                                        text: "• " + modelData.key + ": " + modelData.value
                                        font.family: Theme.fontBody
                                        font.pixelSize: 11
                                        color: Theme.textSecondary
                                        wrapMode: Text.WordWrap
                                    }
                                }
                            }

                            // Bloque Despues / Propuesta
                            ColumnLayout {
                                Layout.fillWidth: true
                                visible: (modelData.after_items || []).length > 0
                                spacing: 2

                                Text {
                                    text: (modelData.before_items || []).length > 0 ? "Después:" : "Detalle:"
                                    font.family: Theme.fontBody
                                    font.pixelSize: 11
                                    font.weight: Font.DemiBold
                                    color: Theme.textPrimary
                                }
                                Repeater {
                                    model: modelData.after_items || []
                                    delegate: Text {
                                        required property var modelData
                                        Layout.fillWidth: true
                                        text: "• " + modelData.key + ": " + modelData.value
                                        font.family: Theme.fontBody
                                        font.pixelSize: 11
                                        color: Theme.textPrimary
                                        wrapMode: Text.WordWrap
                                    }
                                }
                            }

                            Text {
                                visible: (modelData.result_summary || "").length > 0
                                Layout.fillWidth: true
                                text: modelData.result_summary
                                font.family: Theme.fontBody
                                font.pixelSize: 11
                                font.italic: true
                                color: panel.statusBadgeTone(modelData.estado)
                                wrapMode: Text.WordWrap
                            }

                            RowLayout {
                                Layout.fillWidth: true
                                visible: modelData.estado === "pending_confirmation"
                                spacing: 8

                                Item { Layout.fillWidth: true }
                                NexoraButton {
                                    text: "Cancelar"
                                    variant: "secondary"
                                    enabled: !assisgoVm.busy
                                    onClicked: assisgoVm.rejectOperation(modelData.id)
                                }
                                NexoraButton {
                                    text: "Confirmar"
                                    variant: modelData.danger ? "danger" : "primary"
                                    enabled: !assisgoVm.busy
                                    onClicked: assisgoVm.confirmOperation(modelData.id)
                                }
                            }

                            RowLayout {
                                Layout.fillWidth: true
                                visible: modelData.estado === "expired_stale"
                                spacing: 8
                                Item { Layout.fillWidth: true }
                                NexoraButton {
                                    text: "Regenerar preview"
                                    variant: "primary"
                                    enabled: !assisgoVm.busy
                                    onClicked: assisgoVm.regenerateOperation(modelData.id)
                                }
                            }
                        }
                    }
                }

                Item { height: 6 }
            }
        }

        // Chip de contexto implicito activo (recordatorio/notificacion)
        Rectangle {
            Layout.fillWidth: true
            visible: assisgoVm.hasContextRef
            implicitHeight: ctxRow.implicitHeight + 10
            radius: Theme.radiusSm
            color: Theme.surfaceSecondary
            border.width: 1
            border.color: Theme.intelligenceAccent

            RowLayout {
                id: ctxRow
                anchors.fill: parent
                anchors.margins: 5
                spacing: 6

                Text {
                    Layout.fillWidth: true
                    text: "Contexto activo: " + assisgoVm.contextRefLabel
                    font.family: Theme.fontBody
                    font.pixelSize: 11
                    color: Theme.textPrimary
                    elide: Text.ElideRight
                }
                NexoraButton {
                    text: "×"
                    variant: "ghost"
                    onClicked: assisgoVm.clearContextRef()
                }
            }
        }

        // Chips de adjuntos listos para el turno
        RowLayout {
            Layout.fillWidth: true
            visible: assisgoVm.attachedFiles.length > 0
            spacing: 6

            Repeater {
                model: assisgoVm.attachedFiles
                delegate: Rectangle {
                    required property int index
                    required property var modelData
                    height: 24
                    width: Math.min(180, attLbl.implicitWidth + 30)
                    radius: Theme.radiusSm
                    color: Theme.surfaceSecondary
                    border.width: 1
                    border.color: Theme.border

                    RowLayout {
                        anchors.fill: parent
                        anchors.leftMargin: 6
                        anchors.rightMargin: 4
                        spacing: 4
                        Text {
                            id: attLbl
                            Layout.fillWidth: true
                            text: modelData.filename
                            font.family: Theme.fontBody
                            font.pixelSize: 11
                            color: Theme.textPrimary
                            elide: Text.ElideRight
                        }
                        Text {
                            text: "×"
                            font.pixelSize: 12
                            color: Theme.textSecondary
                            MouseArea {
                                anchors.fill: parent
                                cursorShape: Qt.PointingHandCursor
                                onClicked: assisgoVm.removeAttachment(index)
                            }
                        }
                    }
                }
            }
            Item { Layout.fillWidth: true }
        }

        // Caja de entrada de mensajes
        Rectangle {
            Layout.fillWidth: true
            implicitHeight: Math.min(130, Math.max(52, inputScroll.implicitHeight + 12))
            radius: Theme.radiusMd
            color: Theme.surfaceSecondary
            border.width: 1
            border.color: promptInput.activeFocus ? Theme.primary : Theme.border

            RowLayout {
                anchors.fill: parent
                anchors.margins: 6
                spacing: 6

                NexoraButton {
                    Layout.alignment: Qt.AlignVCenter
                    text: "+"
                    variant: "ghost"
                    enabled: !assisgoVm.isStreaming
                    onClicked: attachFileDialog.open()
                }

                ScrollView {
                    id: inputScroll
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    contentWidth: availableWidth
                    ScrollBar.horizontal.policy: ScrollBar.AlwaysOff
                    clip: true

                    TextArea {
                        id: promptInput
                        objectName: "assisgoPromptInput"
                        placeholderText: panel.compactMode
                                         ? "Pregúntale a AssisGo…"
                                         : "Pregúntale a AssisGo… (Enter envía · Ctrl+V pega · Arrastra archivos)"
                        placeholderTextColor: Theme.textSecondary
                        color: Theme.textPrimary
                        font.family: Theme.fontBody
                        font.pixelSize: 13
                        verticalAlignment: TextEdit.AlignVCenter
                        topPadding: 8
                        bottomPadding: 8
                        leftPadding: 4
                        rightPadding: 4
                        wrapMode: TextArea.Wrap
                        background: Item {}
                        Keys.priority: Keys.BeforeItem
                        Keys.onPressed: function(event) {
                            var isPaste = event.matches(StandardKey.Paste)
                                          || ((event.modifiers & Qt.ControlModifier) && event.key === Qt.Key_V)
                            if (isPaste) {
                                if (assisgoVm.pasteFromClipboard()) {
                                    event.accepted = true
                                }
                            }
                        }
                        Keys.onReturnPressed: function(event) {
                            if (event.modifiers & Qt.ShiftModifier) {
                                event.accepted = false
                            } else {
                                event.accepted = true
                                panel.sendCurrentPrompt()
                            }
                        }
                    }
                }

                NexoraButton {
                    Layout.alignment: Qt.AlignVCenter
                    text: assisgoVm.isStreaming ? "Detener" : "Enviar"
                    variant: assisgoVm.isStreaming ? "secondary" : "primary"
                    enabled: assisgoVm.isStreaming || promptInput.text.trim().length > 0
                    onClicked: {
                        if (assisgoVm.isStreaming) {
                            assisgoVm.cancelStreaming()
                        } else {
                            panel.sendCurrentPrompt()
                        }
                    }
                }
            }
        }
    }

    // Zona de arrastrar y soltar archivos o imagenes directamente sobre el chat
    DropArea {
        id: chatDropArea
        anchors.fill: parent
        enabled: assisgoVm.aiEnabled && !assisgoVm.isStreaming && !assisgoVm.busy
        onEntered: function(drag) {
            if (drag.hasUrls) {
                drag.accept(Qt.CopyAction)
            } else {
                drag.accepted = false
            }
        }
        onDropped: function(drop) {
            if (drop.hasUrls) {
                var urls = []
                for (var i = 0; i < drop.urls.length; i++) {
                    urls.push(drop.urls[i].toString())
                }
                if (urls.length > 0) {
                    assisgoVm.attachFiles(urls)
                }
                drop.acceptProposedAction()
            }
        }

        Rectangle {
            anchors.fill: parent
            anchors.margins: 8
            visible: chatDropArea.containsDrag
            radius: Theme.radiusLg
            color: Qt.rgba(Theme.surfaceElevated.r, Theme.surfaceElevated.g, Theme.surfaceElevated.b, 0.94)
            border.width: 2
            border.color: Theme.primary
            z: 50

            Rectangle {
                anchors.centerIn: parent
                width: Math.min(parent.width - 32, 320)
                height: dropLabelCol.implicitHeight + 28
                radius: Theme.radiusMd
                color: Theme.surface
                border.width: 1
                border.color: Theme.primary

                ColumnLayout {
                    id: dropLabelCol
                    anchors.centerIn: parent
                    width: parent.width - 24
                    spacing: 6
                    Text {
                        Layout.alignment: Qt.AlignHCenter
                        text: "📎"
                        font.pixelSize: 30
                    }
                    Text {
                        Layout.fillWidth: true
                        horizontalAlignment: Text.AlignHCenter
                        text: "Suelta aquí tu imagen o documento"
                        font.family: Theme.fontDisplay
                        font.pixelSize: 15
                        font.weight: Font.Bold
                        color: Theme.textPrimary
                        wrapMode: Text.WordWrap
                    }
                    Text {
                        Layout.fillWidth: true
                        horizontalAlignment: Text.AlignHCenter
                        text: "Se adjuntará automáticamente a tu próximo mensaje"
                        font.family: Theme.fontBody
                        font.pixelSize: 12
                        color: Theme.textSecondary
                        wrapMode: Text.WordWrap
                    }
                }
            }
        }
    }

    // Popup para editar y reenviar un mensaje del usuario preservando el contexto previo
    NexoraPopup {
        id: editMessagePopup
        property int targetMessageId: -1
        parent: Overlay.overlay
        modal: true
        focus: true
        anchors.centerIn: Overlay.overlay
        width: Math.min(480, panel.width > 0 ? panel.width - 24 : 460)
        padding: 18

        Overlay.modal: Rectangle { color: Theme.scrim }

        background: Rectangle {
            color: Theme.surfaceElevated
            radius: Theme.radiusLg
            border.width: 1
            border.color: Theme.border
        }

        contentItem: ColumnLayout {
            spacing: 12

            Text {
                text: "Editar y reenviar mensaje"
                font.family: Theme.fontDisplay
                font.pixelSize: 15
                font.weight: Font.Bold
                color: Theme.textPrimary
            }

            Text {
                Layout.fillWidth: true
                text: "Se conservará el contexto anterior de la conversación y se regenerará la respuesta a partir de este mensaje."
                font.family: Theme.fontBody
                font.pixelSize: 12
                color: Theme.textSecondary
                wrapMode: Text.Wrap
            }

            Rectangle {
                Layout.fillWidth: true
                implicitHeight: 110
                radius: Theme.radiusSm
                color: Theme.surfaceSecondary
                border.width: 1
                border.color: editMessageInput.activeFocus ? Theme.primary : Theme.border

                ScrollView {
                    anchors.fill: parent
                    anchors.margins: 6
                    clip: true

                    TextArea {
                        id: editMessageInput
                        color: Theme.textPrimary
                        font.family: Theme.fontBody
                        font.pixelSize: 13
                        wrapMode: TextArea.Wrap
                        background: Item {}
                    }
                }
            }

            RowLayout {
                Layout.fillWidth: true
                Item { Layout.fillWidth: true }
                NexoraButton {
                    text: "Cancelar"
                    variant: "ghost"
                    onClicked: editMessagePopup.close()
                }
                NexoraButton {
                    text: "Guardar y reenviar"
                    variant: "primary"
                    enabled: editMessageInput.text.trim().length > 0 && !assisgoVm.isStreaming
                    onClicked: {
                        var mid = editMessagePopup.targetMessageId
                        var txt = editMessageInput.text.trim()
                        editMessagePopup.close()
                        if (mid > 0 && txt.length > 0) {
                            assisgoVm.resendMessage(mid, txt)
                        }
                    }
                }
            }
        }
    }

    // Aviso de consumo unico antes del primer turno conversacional
    NexoraPopup {
        id: assisgoUsageNoticePopup
        objectName: "assisgoUsageNoticePopup"
        parent: Overlay.overlay
        modal: true
        focus: true
        anchors.centerIn: Overlay.overlay
        width: 440
        padding: 22

        Overlay.modal: Rectangle { color: Theme.scrim }

        background: Rectangle {
            color: Theme.surfaceElevated
            radius: Theme.radiusLg
            border.width: 1
            border.color: Theme.border
        }

        contentItem: ColumnLayout {
            spacing: 12

            Text {
                text: "Aviso de uso de NEXORA AssisGo"
                font.family: Theme.fontDisplay
                font.pixelSize: 16
                font.weight: Font.Bold
                color: Theme.textPrimary
            }
            Text {
                id: usageNoticeText
                Layout.fillWidth: true
                text: assisgoVm.usageNoticeMessage
                font.family: Theme.fontBody
                font.pixelSize: 12
                color: Theme.textSecondary
                wrapMode: Text.WordWrap
            }

            RowLayout {
                Layout.fillWidth: true
                spacing: 8
                Item { Layout.fillWidth: true }
                NexoraButton {
                    text: "Cancelar"
                    variant: "secondary"
                    onClicked: assisgoUsageNoticePopup.close()
                }
                NexoraButton {
                    text: "Entendido, continuar"
                    variant: "primary"
                    onClicked: {
                        assisgoUsageNoticePopup.close()
                        assisgoVm.acknowledgeUsageNoticeAndSendPending()
                    }
                }
            }
        }
    }
}
