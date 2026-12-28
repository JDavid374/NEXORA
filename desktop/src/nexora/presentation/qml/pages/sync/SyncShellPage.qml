import QtQuick
import QtQuick.Controls
import QtQuick.Dialogs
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

    readonly property var tabs: ["Conexiones", "Sincronización e ICS", "Eventos Externos", "Historial"]
    property int selectedProviderIndex: 0
    property int selectedExportGuideIndex: 0
    property int pendingDeleteSubId: -1
    property string pendingDeleteSubName: ""

    readonly property var exportGuides: [
        {
            label: "Google Calendar",
            tip: "Consejo: crea un calendario separado llamado «NEXORA» en Google Calendar antes de importar. Así podrás ocultarlo, cambiarle el color o borrarlo en bloque sin mezclar tus eventos personales.",
            steps: [
                "Marca arriba qué bloques quieres llevar (Clases, Sesiones Tasks, Eventos personales o Entregas) y pulsa «Guardar archivo .ics».",
                "Abre Google Calendar en tu navegador (calendar.google.com) e inicia sesión con tu cuenta.",
                "Haz clic en el ícono de engranaje (⚙) arriba a la derecha y entra a «Configuración».",
                "En el menú izquierdo selecciona «Importar y exportar» → «Importar».",
                "Selecciona el archivo .ics que guardaste, elige el calendario destino y pulsa «Importar». En segundos aparecerá también en tu celular con sus alertas."
            ]
        },
        {
            label: "Outlook / Microsoft 365",
            tip: "Consejo: Outlook web sincroniza automáticamente los eventos importados con la app móvil de Outlook y con Windows.",
            steps: [
                "Pulsa «Guardar archivo .ics» arriba y elige una carpeta fácil de ubicar (por ejemplo, Descargas).",
                "Abre Outlook en la web (outlook.live.com o outlook.office.com) y ve a la vista de Calendario.",
                "En el panel izquierdo haz clic en «Agregar calendario» y luego en «Cargar desde archivo».",
                "Haz clic en «Examinar», selecciona el archivo .ics de NEXORA y elige el calendario donde deseas agregarlo.",
                "Pulsa «Importar» para cargar tus clases, sesiones y entregas con sus recordatorios."
            ]
        },
        {
            label: "Apple Calendar (macOS / iCloud)",
            tip: "Consejo: si usas iCloud en tu Mac, al importar en un calendario de iCloud los eventos se sincronizarán automáticamente con tu iPhone y iPad.",
            steps: [
                "Pulsa «Guardar archivo .ics» (o «Abrir en Calendario del sistema» si estás en macOS).",
                "Abre la aplicación Calendario en macOS y ve al menú «Archivo» → «Importar…».",
                "Selecciona el archivo .ics generado por NEXORA y pulsa «Importar».",
                "En la ventana emergente elige el calendario de iCloud donde quieres guardar los bloques (o crea uno nuevo llamado «NEXORA») y confirma."
            ]
        },
        {
            label: "Calendario de Windows",
            tip: "Consejo: es la forma más rápida en PC si ya tienes Outlook o la app de Calendario configurada como predeterminada en Windows.",
            steps: [
                "Marca arriba las categorías que deseas exportar.",
                "Haz clic directamente en el botón «Abrir en Calendario del sistema».",
                "Windows abrirá el archivo .ics en tu aplicación de calendario predeterminada.",
                "Confirma la importación en la ventana de tu app de calendario y selecciona la cuenta destino."
            ]
        }
    ]

    readonly property var providers: [
        {
            id: "google_ical",
            label: "Google Calendar",
            defaultName: "Mi Google Calendar",
            color: "#2563EB",
            portalUrl: "https://calendar.google.com",
            placeholder: "https://calendar.google.com/calendar/ical/.../private-.../basic.ics",
            tip: "Usa siempre la «Dirección secreta en formato iCal» para calendarios privados (no la dirección pública ni la URL de la barra del navegador).",
            steps: [
                "Abre Google Calendar en tu computador (calendar.google.com).",
                "En el panel izquierdo («Mis calendarios»), pasa el cursor sobre el calendario que deseas vincular, haz clic en los tres puntos (⋮) y entra a «Configuración y uso compartido».",
                "Desplázate hacia abajo hasta la sección «Integrar el calendario».",
                "Busca el campo «Dirección secreta en formato iCal» y haz clic en el botón de copiar (termina en basic.ics).",
                "Pega el enlace en el formulario de abajo, ponle un nombre y pulsa «Conectar y sincronizar»."
            ]
        },
        {
            id: "outlook_ical",
            label: "Outlook / Microsoft 365",
            defaultName: "Outlook Calendar",
            color: "#0E7490",
            portalUrl: "https://outlook.live.com/calendar/",
            placeholder: "https://outlook.live.com/owa/calendar/.../calendar.ics",
            tip: "Si solo quieres que NEXORA sepa qué horas tienes ocupadas sin ver títulos detallados, elige «Puede ver cuando estoy ocupado».",
            steps: [
                "Abre Outlook en la web (outlook.live.com o outlook.office.com) y entra a la pestaña de Calendario.",
                "Haz clic en el ícono de engranaje (⚙ Configuración) arriba a la derecha → «Calendario» → «Calendarios compartidos».",
                "En la sección «Publicar un calendario», selecciona el calendario que quieres conectar y elige el permiso «Puede ver todos los detalles».",
                "Pulsa «Publicar» y copia el enlace marcado como «ICS» (termina en .ics).",
                "Pega ese enlace abajo, asigna un nombre y pulsa «Conectar y sincronizar»."
            ]
        },
        {
            id: "apple_ical",
            label: "Apple iCloud",
            defaultName: "Calendario iCloud",
            color: "#7C3AED",
            portalUrl: "https://www.icloud.com/calendar/",
            placeholder: "webcal://p123-caldav.icloud.com/published/2/...",
            tip: "NEXORA convierte automáticamente el prefijo webcal:// a https:// para una descarga segura.",
            steps: [
                "Abre iCloud.com → «Calendario» (o la app Calendario en tu Mac / iPhone).",
                "En la barra lateral izquierda, haz clic en el ícono de compartir (persona) al lado del calendario.",
                "Activa la casilla «Calendario público» para generar el enlace iCal de solo lectura.",
                "Haz clic en «Copiar enlace» y luego en «Aceptar».",
                "Pega el enlace aquí abajo y pulsa «Conectar y sincronizar»."
            ]
        },
        {
            id: "ics_url",
            label: "Otro enlace .ics",
            defaultName: "Calendario externo",
            color: "#0D9488",
            portalUrl: "",
            placeholder: "https://ejemplo.edu.co/calendario/feed.ics",
            tip: "Compatible con Moodle, Canvas, Nextcloud, Proton Calendar, calendarios de festivos o cualquier enlace estándar RFC 5545 (.ics).",
            steps: [
                "Obtén el enlace de suscripción iCalendar (.ics o webcal://) desde tu plataforma académica o proveedor de calendario.",
                "Verifica que sea un enlace HTTPS directo al archivo .ics (sin pantalla de inicio de sesión HTML).",
                "Pégalo en el formulario de abajo, elige un nombre/color y pulsa «Conectar y sincronizar»."
            ]
        }
    ]

    readonly property var colorChoices: ["#2563EB", "#0E7490", "#7C3AED", "#0D9488", "#D97706", "#DC2626"]
    property string selectedColorHex: "#2563EB"

    function statusTone(st) {
        if (st === "activa" || st === "success") return Theme.success
        if (st === "not_modified") return Theme.info
        if (st === "pausada" || st === "partial") return Theme.warning
        if (st === "error" || st === "failed") return Theme.error
        return Theme.neutral
    }

    function runStatusLabel(st) {
        if (st === "success") return "Éxito"
        if (st === "not_modified") return "Sin cambios (304)"
        if (st === "partial") return "Parcial"
        if (st === "failed") return "Error"
        return "En curso"
    }

    FileDialog {
        id: importIcsDialog
        title: "Importar archivo de calendario (.ics)"
        nameFilters: ["Calendario ICS (*.ics)", "Todos los archivos (*)"]
        onAccepted: syncVm.importIcsFile(selectedFile.toString())
    }

    FileDialog {
        id: exportIcsDialog
        title: "Exportar calendario de NEXORA (.ics)"
        fileMode: FileDialog.SaveFile
        defaultSuffix: "ics"
        nameFilters: ["Calendario ICS (*.ics)"]
        onAccepted: syncVm.exportIcsFile(
            selectedFile.toString(),
            expClassesCheck.checked,
            expWorkCheck.checked,
            expPersonalCheck.checked,
            expDeadlinesCheck.checked,
            parseInt(expDaysField.text) || 150
        )
    }

    NexoraPopup {
        id: deleteSubPopup
        anchors.centerIn: Overlay.overlay
        width: Math.min(460, root.width - 40)
        modal: true
        focus: true
        padding: Theme.spaceLg
        closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutside

        background: Rectangle {
            radius: Theme.radiusLg
            color: Theme.surfaceElevated
            border.width: 1
            border.color: Theme.border
        }

        contentItem: ColumnLayout {
            spacing: Theme.spaceMd

            Text {
                text: "Eliminar suscripción"
                font.family: Theme.fontDisplay
                font.pixelSize: 18
                font.weight: Font.Bold
                color: Theme.textPrimary
            }

            Text {
                Layout.fillWidth: true
                text: "Se eliminará «" + root.pendingDeleteSubName + "» y se borrará su enlace secreto del almacén seguro del sistema. Tus clases, tareas y eventos personales nunca se ven afectados."
                font.family: Theme.fontBody
                font.pixelSize: 12
                color: Theme.textSecondary
                wrapMode: Text.WordWrap
            }

            NexoraCheckBox {
                id: delRemoveEventsCheck
                Layout.fillWidth: true
                checked: true
                text: "Quitar también los bloques externos importados desde este calendario"
            }

            RowLayout {
                Layout.fillWidth: true
                spacing: 8
                Item { Layout.fillWidth: true }
                NexoraButton {
                    text: "Cancelar"
                    variant: "secondary"
                    onClicked: deleteSubPopup.close()
                }
                NexoraButton {
                    text: "Eliminar"
                    variant: "danger"
                    onClicked: {
                        var sid = root.pendingDeleteSubId
                        deleteSubPopup.close()
                        syncVm.deleteSubscription(sid, delRemoveEventsCheck.checked)
                    }
                }
            }
        }
    }

    ColumnLayout {
        anchors.fill: parent
        anchors.margins: Theme.spaceLg
        spacing: Theme.spaceMd

        // Barra superior de pestanas + acciones rapidas
        RowLayout {
            objectName: "tutorialSyncTabs"
            Layout.fillWidth: true
            spacing: 8

            Repeater {
                model: root.tabs
                delegate: NexoraButton {
                    required property int index
                    required property string modelData
                    text: index === 2 && syncVm.totalExternalEventsCount > 0
                          ? modelData + " (" + syncVm.totalExternalEventsCount + ")"
                          : modelData
                    variant: root.activeTab === index ? "primary" : "secondary"
                    onClicked: root.activeTab = index
                }
            }

            Item { Layout.fillWidth: true }

            NexoraBadge {
                text: syncVm.dashboardStatusBadge
                tone: syncVm.hasErrorSubscriptions
                      ? Theme.error
                      : (syncVm.hasActiveSubscriptions ? Theme.success : Theme.syncAccent)
            }

            NexoraButton {
                text: "Sincronizar todos"
                variant: "primary"
                enabled: (syncVm.hasActiveSubscriptions || syncVm.hasErrorSubscriptions) && !syncVm.busy
                onClicked: syncVm.syncAllNow()
            }

            NexoraButton {
                text: "Actualizar"
                variant: "ghost"
                onClicked: syncVm.refreshAll()
            }
        }

        NexoraTabContent {
            Layout.fillWidth: true
            Layout.fillHeight: true
            currentIndex: root.activeTab

            // =====================================================================
            // TAB 0: CONEXIONES (Guia paso a paso por proveedor + suscripciones)
            // =====================================================================
            ScrollView {
                anchors.fill: parent
                visible: root.activeTab === 0
                contentWidth: availableWidth
                clip: true

                ColumnLayout {
                    width: parent.width
                    spacing: Theme.spaceMd

                    // Guia paso a paso interactiva + formulario de conexion
                    NexoraCard {
                        objectName: "tutorialSyncConnectCard"
                        Layout.fillWidth: true
                        title: "Conectar un calendario externo por enlace"
                        subtitle: "Sin iniciar sesión ni conceder permisos complejos. Funciona con Google Calendar, Outlook, Apple iCloud y plataformas académicas."

                        // Selector de proveedor
                        Flow {
                            Layout.fillWidth: true
                            spacing: 8
                            Repeater {
                                model: root.providers
                                delegate: NexoraButton {
                                    required property int index
                                    required property var modelData
                                    text: modelData.label
                                    variant: root.selectedProviderIndex === index ? "primary" : "secondary"
                                    onClicked: {
                                        root.selectedProviderIndex = index
                                        root.selectedColorHex = modelData.color
                                    }
                                }
                            }
                        }

                        // Caja visual con paso a paso detallado para el proveedor seleccionado
                        Rectangle {
                            Layout.fillWidth: true
                            implicitHeight: guideCol.implicitHeight + 24
                            radius: Theme.radiusMd
                            color: Theme.surfaceSecondary
                            border.width: 1
                            border.color: Theme.border

                            ColumnLayout {
                                id: guideCol
                                anchors.fill: parent
                                anchors.margins: 12
                                spacing: 8

                                RowLayout {
                                    Layout.fillWidth: true
                                    spacing: 8
                                    NexoraBadge {
                                        text: "Paso a paso"
                                        tone: Theme.syncAccent
                                    }
                                    Text {
                                        Layout.fillWidth: true
                                        text: "Cómo obtener tu enlace en " + root.providers[root.selectedProviderIndex].label
                                        font.family: Theme.fontDisplay
                                        font.pixelSize: 13
                                        font.weight: Font.DemiBold
                                        color: Theme.textPrimary
                                    }
                                    NexoraButton {
                                        visible: Boolean(root.providers[root.selectedProviderIndex].portalUrl && root.providers[root.selectedProviderIndex].portalUrl.length > 0)
                                        text: "Abrir " + root.providers[root.selectedProviderIndex].label + " →"
                                        variant: "secondary"
                                        onClicked: {
                                            var url = root.providers[root.selectedProviderIndex].portalUrl
                                            if (url)
                                                Qt.openUrlExternally(url)
                                        }
                                    }
                                }

                                Repeater {
                                    model: root.providers[root.selectedProviderIndex].steps
                                    delegate: RowLayout {
                                        required property int index
                                        required property string modelData
                                        Layout.fillWidth: true
                                        spacing: 10

                                        Rectangle {
                                            width: 22
                                            height: 22
                                            radius: 11
                                            color: Theme.primary
                                            Layout.alignment: Qt.AlignTop

                                            Text {
                                                anchors.centerIn: parent
                                                text: String(index + 1)
                                                font.family: Theme.fontMono
                                                font.pixelSize: 11
                                                font.weight: Font.Bold
                                                color: Theme.primaryContrast
                                            }
                                        }

                                        Text {
                                            Layout.fillWidth: true
                                            text: modelData
                                            font.family: Theme.fontBody
                                            font.pixelSize: 12
                                            color: Theme.textPrimary
                                            wrapMode: Text.WordWrap
                                        }
                                    }
                                }

                                Rectangle {
                                    Layout.fillWidth: true
                                    implicitHeight: tipTxt.implicitHeight + 12
                                    radius: Theme.radiusSm
                                    color: Qt.rgba(Theme.syncAccent.r, Theme.syncAccent.g, Theme.syncAccent.b, 0.12)
                                    border.width: 1
                                    border.color: Theme.syncAccent

                                    Text {
                                        id: tipTxt
                                        anchors.fill: parent
                                        anchors.margins: 6
                                        text: "Importante: " + root.providers[root.selectedProviderIndex].tip
                                        font.family: Theme.fontBody
                                        font.pixelSize: 11
                                        color: Theme.textPrimary
                                        wrapMode: Text.WordWrap
                                    }
                                }
                            }
                        }

                        // Formulario para pegar el enlace y conectar
                        GridLayout {
                            Layout.fillWidth: true
                            columns: 2
                            columnSpacing: Theme.spaceMd
                            rowSpacing: Theme.spaceSm

                            Text {
                                text: "Nombre del calendario:"
                                font.family: Theme.fontBody
                                font.pixelSize: 12
                                color: Theme.textPrimary
                            }
                            TextField {
                                id: subNameField
                                Layout.fillWidth: true
                                placeholderText: root.providers[root.selectedProviderIndex].defaultName
                                font.family: Theme.fontBody
                                font.pixelSize: 12
                                color: Theme.textPrimary
                                placeholderTextColor: Theme.textSecondary
                                background: Rectangle {
                                    radius: Theme.radiusSm
                                    color: Theme.surfaceSecondary
                                    border.width: 1
                                    border.color: parent.activeFocus ? Theme.focus : Theme.border
                                }
                            }

                            Text {
                                text: "Enlace del calendario:"
                                font.family: Theme.fontBody
                                font.pixelSize: 12
                                color: Theme.textPrimary
                            }
                            TextField {
                                id: subUrlField
                                Layout.fillWidth: true
                                placeholderText: root.providers[root.selectedProviderIndex].placeholder
                                font.family: Theme.fontMono
                                font.pixelSize: 11
                                color: Theme.textPrimary
                                placeholderTextColor: Theme.textSecondary
                                background: Rectangle {
                                    radius: Theme.radiusSm
                                    color: Theme.surfaceSecondary
                                    border.width: 1
                                    border.color: parent.activeFocus ? Theme.focus : Theme.border
                                }
                            }

                            Text {
                                text: "Color identificador:"
                                font.family: Theme.fontBody
                                font.pixelSize: 12
                                color: Theme.textPrimary
                            }
                            RowLayout {
                                spacing: 8
                                Repeater {
                                    model: root.colorChoices
                                    delegate: Rectangle {
                                        required property string modelData
                                        width: 22
                                        height: 22
                                        radius: 11
                                        color: modelData
                                        border.width: root.selectedColorHex === modelData ? 2.5 : 1
                                        border.color: root.selectedColorHex === modelData ? Theme.textPrimary : Theme.border

                                        MouseArea {
                                            anchors.fill: parent
                                            cursorShape: Qt.PointingHandCursor
                                            onClicked: root.selectedColorHex = modelData
                                        }
                                    }
                                }
                                Item { Layout.fillWidth: true }
                            }
                        }

                        RowLayout {
                            Layout.fillWidth: true
                            spacing: 10

                            Text {
                                Layout.fillWidth: true
                                text: "Privacidad protegida: tu enlace privado se guarda cifrado de forma segura en Windows y nunca queda visible en archivos ni registros."
                                font.family: Theme.fontBody
                                font.pixelSize: 11
                                color: Theme.textSecondary
                                wrapMode: Text.WordWrap
                            }

                            NexoraButton {
                                text: "Conectar y sincronizar"
                                variant: "primary"
                                enabled: !syncVm.busy && subUrlField.text.trim().length > 0
                                onClicked: {
                                    var prov = root.providers[root.selectedProviderIndex]
                                    var cleanName = subNameField.text.trim().length > 0 ? subNameField.text.trim() : prov.defaultName
                                    syncVm.addSubscription(cleanName, prov.id, subUrlField.text.trim(), root.selectedColorHex)
                                    subUrlField.text = ""
                                    subNameField.text = ""
                                }
                            }
                        }
                    }

                    // Lista de calendarios suscritos
                    NexoraCard {
                        Layout.fillWidth: true
                        title: "Calendarios suscritos (" + syncVm.subscriptions.length + ")"
                        subtitle: "Los eventos leídos aparecen en Planner → Calendario como solo lectura y bloquean automáticamente tu disponibilidad."

                        Text {
                            visible: syncVm.subscriptions.length === 0
                            Layout.fillWidth: true
                            text: "Todavía no has conectado ningún calendario externo. Sigue el paso a paso de arriba para agregar Google Calendar, Outlook o Apple iCloud."
                            font.family: Theme.fontBody
                            font.pixelSize: 12
                            color: Theme.textSecondary
                            wrapMode: Text.WordWrap
                        }

                        Repeater {
                            model: syncVm.subscriptions
                            delegate: Rectangle {
                                required property var modelData
                                Layout.fillWidth: true
                                implicitHeight: subCardCol.implicitHeight + 18
                                radius: Theme.radiusSm
                                color: Theme.surfaceSecondary
                                border.width: 1
                                border.color: modelData.estado === "error" ? Theme.error : Theme.border

                                ColumnLayout {
                                    id: subCardCol
                                    anchors.fill: parent
                                    anchors.margins: 9
                                    spacing: 6

                                    RowLayout {
                                        Layout.fillWidth: true
                                        spacing: 10

                                        Rectangle {
                                            width: 8
                                            height: 36
                                            radius: 4
                                            color: modelData.color_hex || Theme.syncAccent
                                        }

                                        ColumnLayout {
                                            Layout.fillWidth: true
                                            spacing: 2

                                            RowLayout {
                                                Layout.fillWidth: true
                                                spacing: 8
                                                Text {
                                                    text: modelData.nombre
                                                    font.family: Theme.fontDisplay
                                                    font.pixelSize: 14
                                                    font.weight: Font.DemiBold
                                                    color: Theme.textPrimary
                                                }
                                                NexoraBadge {
                                                    text: modelData.proveedor_label
                                                    tone: Theme.info
                                                }
                                                NexoraBadge {
                                                    text: modelData.estado_label
                                                    tone: root.statusTone(modelData.estado)
                                                }
                                            }

                                            Text {
                                                Layout.fillWidth: true
                                                text: modelData.url_masked + " · " + modelData.events_count + " evento(s) · Última sync: " + modelData.last_sync_label
                                                font.family: Theme.fontMono
                                                font.pixelSize: 11
                                                color: Theme.textSecondary
                                                elide: Text.ElideRight
                                            }
                                        }

                                        NexoraButton {
                                            text: "Sincronizar"
                                            variant: "secondary"
                                            enabled: !syncVm.busy
                                            onClicked: syncVm.syncSubscription(modelData.id)
                                        }

                                        NexoraButton {
                                            text: modelData.habilitada ? "Pausar" : "Activar"
                                            variant: "ghost"
                                            enabled: !syncVm.busy
                                            onClicked: syncVm.toggleSubscriptionEnabled(modelData.id, !modelData.habilitada)
                                        }

                                        NexoraButton {
                                            text: "Eliminar"
                                            variant: "danger"
                                            enabled: !syncVm.busy
                                            onClicked: {
                                                root.pendingDeleteSubId = modelData.id
                                                root.pendingDeleteSubName = modelData.nombre
                                                delRemoveEventsCheck.checked = true
                                                deleteSubPopup.open()
                                            }
                                        }
                                    }

                                    Text {
                                        visible: modelData.last_error && modelData.last_error.length > 0
                                        Layout.fillWidth: true
                                        text: "Error: " + modelData.last_error
                                        font.family: Theme.fontBody
                                        font.pixelSize: 11
                                        color: Theme.error
                                        wrapMode: Text.WordWrap
                                    }
                                }
                            }
                        }
                    }

                    Item { height: 12 }
                }
            }

            // =====================================================================
            // TAB 1: SINCRONIZACION, PREFERENCIAS Y CENTRO ICS
            // =====================================================================
            ScrollView {
                anchors.fill: parent
                visible: root.activeTab === 1
                contentWidth: availableWidth
                clip: true

                ColumnLayout {
                    width: parent.width
                    spacing: Theme.spaceMd

                    // KPIs de estado
                    NexoraCard {
                        Layout.fillWidth: true
                        title: "Resumen de sincronización"
                        subtitle: "Actualización inteligente que solo descarga cambios nuevos para ahorrar datos y tiempo"

                        RowLayout {
                            Layout.fillWidth: true
                            spacing: Theme.spaceSm

                            Repeater {
                                model: [
                                    { label: "Activas", val: syncVm.summary.active_subscriptions || 0, tone: Theme.success },
                                    { label: "Pausadas", val: syncVm.summary.paused_subscriptions || 0, tone: Theme.warning },
                                    { label: "Con error", val: syncVm.summary.error_subscriptions || 0, tone: Theme.error },
                                    { label: "Eventos externos", val: syncVm.summary.total_external_events || 0, tone: Theme.syncAccent }
                                ]
                                delegate: Rectangle {
                                    required property var modelData
                                    Layout.fillWidth: true
                                    height: 68
                                    radius: Theme.radiusSm
                                    color: Theme.surfaceSecondary
                                    border.width: 1
                                    border.color: Theme.border

                                    ColumnLayout {
                                        anchors.centerIn: parent
                                        spacing: 2
                                        Text {
                                            Layout.alignment: Qt.AlignHCenter
                                            text: String(modelData.val)
                                            font.family: Theme.fontDisplay
                                            font.pixelSize: 22
                                            font.weight: Font.Bold
                                            color: modelData.tone
                                        }
                                        Text {
                                            Layout.alignment: Qt.AlignHCenter
                                            text: modelData.label
                                            font.family: Theme.fontBody
                                            font.pixelSize: 11
                                            color: Theme.textSecondary
                                        }
                                    }
                                }
                            }
                        }

                        RowLayout {
                            Layout.fillWidth: true
                            spacing: 10
                            Text {
                                Layout.fillWidth: true
                                text: "Última actualización: " + syncVm.lastSyncLabel
                                font.family: Theme.fontBody
                                font.pixelSize: 12
                                color: Theme.textSecondary
                            }
                            NexoraButton {
                                text: "Sincronizar todos ahora"
                                variant: "primary"
                                enabled: (syncVm.hasActiveSubscriptions || syncVm.hasErrorSubscriptions) && !syncVm.busy
                                onClicked: syncVm.syncAllNow()
                            }
                        }
                    }

                    // Preferencias de actualizacion automatica y recordatorios VALARM
                    NexoraCard {
                        Layout.fillWidth: true
                        title: "Actualización automática y recordatorios"
                        subtitle: "Configura cada cuánto se revisan tus calendarios vinculados y la anticipación de los recordatorios al exportar"

                        GridLayout {
                            Layout.fillWidth: true
                            columns: 2
                            columnSpacing: Theme.spaceMd
                            rowSpacing: Theme.spaceSm

                            NexoraCheckBox {
                                id: prefAutoCheck
                                text: "Sincronizar suscripciones automáticamente"
                                checked: syncVm.autoSyncEnabled
                            }
                            RowLayout {
                                spacing: 8
                                Text {
                                    text: "Cada"
                                    font.family: Theme.fontBody
                                    font.pixelSize: 12
                                    color: Theme.textSecondary
                                }
                                TextField {
                                    id: prefIntervalField
                                    Layout.preferredWidth: 80
                                    enabled: prefAutoCheck.checked
                                    text: String(syncVm.autoSyncIntervalMinutes)
                                    validator: IntValidator { bottom: 5; top: 1440 }
                                    font.family: Theme.fontMono
                                    font.pixelSize: 12
                                    color: Theme.textPrimary
                                    background: Rectangle {
                                        radius: Theme.radiusSm
                                        color: Theme.surfaceSecondary
                                        border.width: 1
                                        border.color: parent.activeFocus ? Theme.focus : Theme.border
                                    }
                                }
                                Text {
                                    text: "minutos (5–1440)"
                                    font.family: Theme.fontBody
                                    font.pixelSize: 12
                                    color: Theme.textSecondary
                                }
                            }

                            Text {
                                text: "Recordatorio predeterminado al exportar calendario (min):"
                                font.family: Theme.fontBody
                                font.pixelSize: 12
                                color: Theme.textPrimary
                            }
                            TextField {
                                id: prefReminderField
                                Layout.preferredWidth: 120
                                text: String(syncVm.defaultReminderMinutes)
                                validator: IntValidator { bottom: 0; top: 1440 }
                                font.family: Theme.fontMono
                                font.pixelSize: 12
                                color: Theme.textPrimary
                                background: Rectangle {
                                    radius: Theme.radiusSm
                                    color: Theme.surfaceSecondary
                                    border.width: 1
                                    border.color: parent.activeFocus ? Theme.focus : Theme.border
                                }
                            }
                        }

                        RowLayout {
                            Layout.fillWidth: true
                            Item { Layout.fillWidth: true }
                            NexoraButton {
                                text: "Guardar preferencias"
                                variant: "primary"
                                onClicked: syncVm.updateSyncPreferences(
                                    prefAutoCheck.checked,
                                    parseInt(prefIntervalField.text) || 30,
                                    prefReminderField.text.trim() === "" ? 5 : parseInt(prefReminderField.text)
                                )
                            }
                        }
                    }

                    // Centro iCalendar (.ics) RFC 5545
                    NexoraCard {
                        Layout.fillWidth: true
                        title: "Llevar tu agenda de NEXORA a tu calendario o celular"
                        subtitle: "Exportación compatible con Google Calendar, Outlook y Apple Calendar, conservando zona horaria, excepciones y recordatorios"

                        Flow {
                            Layout.fillWidth: true
                            spacing: 12
                            NexoraCheckBox { id: expClassesCheck; text: "Clases"; checked: true }
                            NexoraCheckBox { id: expWorkCheck; text: "Sesiones Tasks"; checked: true }
                            NexoraCheckBox { id: expPersonalCheck; text: "Eventos personales"; checked: true }
                            NexoraCheckBox { id: expDeadlinesCheck; text: "Entregas"; checked: true }
                        }

                        RowLayout {
                            Layout.fillWidth: true
                            spacing: 8
                            Text {
                                text: "Horizonte (días):"
                                font.family: Theme.fontBody
                                font.pixelSize: 12
                                color: Theme.textSecondary
                            }
                            TextField {
                                id: expDaysField
                                Layout.preferredWidth: 80
                                text: "150"
                                validator: IntValidator { bottom: 7; top: 365 }
                                font.family: Theme.fontMono
                                font.pixelSize: 12
                                color: Theme.textPrimary
                                background: Rectangle {
                                    radius: Theme.radiusSm
                                    color: Theme.surfaceSecondary
                                    border.width: 1
                                    border.color: parent.activeFocus ? Theme.focus : Theme.border
                                }
                            }
                            Item { Layout.fillWidth: true }

                            NexoraButton {
                                text: "Abrir en Calendario del sistema"
                                variant: "secondary"
                                enabled: !syncVm.busy
                                onClicked: syncVm.openExportedIcsInSystemCalendar(
                                    expClassesCheck.checked,
                                    expWorkCheck.checked,
                                    expPersonalCheck.checked,
                                    expDeadlinesCheck.checked,
                                    parseInt(expDaysField.text) || 150
                                )
                            }

                            NexoraButton {
                                text: "Guardar archivo de calendario"
                                variant: "primary"
                                enabled: !syncVm.busy
                                onClicked: {
                                    exportIcsDialog.currentFile = syncVm.suggestedExportIcsFilename()
                                    exportIcsDialog.open()
                                }
                            }
                        }

                        Rectangle {
                            Layout.fillWidth: true
                            implicitHeight: exportGuideCol.implicitHeight + 20
                            radius: Theme.radiusMd
                            color: Theme.surfaceSecondary
                            border.width: 1
                            border.color: Theme.border

                            ColumnLayout {
                                id: exportGuideCol
                                anchors.fill: parent
                                anchors.margins: 10
                                spacing: 8

                                Text {
                                    text: "¿Cómo llevar tu calendario de NEXORA a tu calendario externo?"
                                    font.family: Theme.fontDisplay
                                    font.pixelSize: 12
                                    font.weight: Font.DemiBold
                                    color: Theme.textPrimary
                                    Layout.fillWidth: true
                                    wrapMode: Text.WordWrap
                                }

                                Text {
                                    text: "Selecciona tu plataforma para ver el paso a paso. Todos tus bloques se exportan con zona horaria y alertas de " + syncVm.defaultReminderMinutes + " min (o la anticipación personalizada de cada actividad)."
                                    font.family: Theme.fontBody
                                    font.pixelSize: 11
                                    color: Theme.textSecondary
                                    Layout.fillWidth: true
                                    wrapMode: Text.WordWrap
                                }

                                Flow {
                                    Layout.fillWidth: true
                                    spacing: 6
                                    Repeater {
                                        model: root.exportGuides
                                        delegate: NexoraButton {
                                            required property int index
                                            required property var modelData
                                            text: modelData.label
                                            variant: root.selectedExportGuideIndex === index ? "primary" : "secondary"
                                            onClicked: root.selectedExportGuideIndex = index
                                        }
                                    }
                                }

                                Repeater {
                                    model: root.exportGuides[root.selectedExportGuideIndex].steps
                                    delegate: RowLayout {
                                        required property int index
                                        required property string modelData
                                        Layout.fillWidth: true
                                        spacing: 8

                                        Rectangle {
                                            width: 22
                                            height: 22
                                            radius: 11
                                            color: Theme.primary
                                            Layout.alignment: Qt.AlignTop

                                            Text {
                                                anchors.centerIn: parent
                                                text: String(index + 1)
                                                font.family: Theme.fontMono
                                                font.pixelSize: 11
                                                font.weight: Font.Bold
                                                color: Theme.primaryContrast
                                            }
                                        }

                                        Text {
                                            text: modelData
                                            font.family: Theme.fontBody
                                            font.pixelSize: 11
                                            color: Theme.textPrimary
                                            Layout.fillWidth: true
                                            wrapMode: Text.WordWrap
                                        }
                                    }
                                }

                                Text {
                                    text: root.exportGuides[root.selectedExportGuideIndex].tip
                                    font.family: Theme.fontBody
                                    font.pixelSize: 11
                                    font.italic: true
                                    color: Theme.textSecondary
                                    Layout.fillWidth: true
                                    wrapMode: Text.WordWrap
                                }
                            }
                        }

                        Rectangle {
                            Layout.fillWidth: true
                            height: 1
                            color: Theme.border
                        }

                        RowLayout {
                            Layout.fillWidth: true
                            spacing: 12
                            NexoraButton {
                                text: "Importar archivo de calendario local (sin conexión)"
                                variant: "secondary"
                                enabled: !syncVm.busy
                                onClicked: importIcsDialog.open()
                            }
                            Text {
                                Layout.fillWidth: true
                                text: "Carga un archivo de calendario guardado en tu equipo sin necesidad de internet (incluye eventos repetitivos y cancelaciones)."
                                font.family: Theme.fontBody
                                font.pixelSize: 12
                                color: Theme.textSecondary
                                wrapMode: Text.WordWrap
                            }
                        }
                    }

                    Item { height: 12 }
                }
            }

            // =====================================================================
            // TAB 2: EVENTOS EXTERNOS LEIDOS (SOLO LECTURA)
            // =====================================================================
            ScrollView {
                anchors.fill: parent
                visible: root.activeTab === 2
                contentWidth: availableWidth
                clip: true

                ColumnLayout {
                    width: parent.width
                    spacing: Theme.spaceMd

                    NexoraCard {
                        Layout.fillWidth: true
                        visible: syncVm.externalEvents.length === 0
                        title: "Sin eventos externos sincronizados"
                        subtitle: "Cuando conectes un calendario externo en la pestaña Conexiones, aquí verás los eventos que ocupan tu disponibilidad."
                    }

                    NexoraCard {
                        Layout.fillWidth: true
                        visible: syncVm.externalEvents.length > 0
                        title: "Eventos externos activos (" + syncVm.externalEvents.length + ")"
                        subtitle: "Eventos de solo lectura integrados automáticamente para respetar tu tiempo ocupado"

                        Repeater {
                            model: syncVm.externalEvents
                            delegate: Rectangle {
                                required property var modelData
                                Layout.fillWidth: true
                                implicitHeight: extRow.implicitHeight + 14
                                radius: Theme.radiusSm
                                color: Theme.surfaceSecondary

                                RowLayout {
                                    id: extRow
                                    anchors.fill: parent
                                    anchors.margins: 7
                                    spacing: 10

                                    Rectangle {
                                        width: 5
                                        height: 26
                                        radius: 3
                                        color: modelData.color_hex || Theme.syncAccent
                                    }

                                    ColumnLayout {
                                        Layout.fillWidth: true
                                        spacing: 1
                                        Text {
                                            text: modelData.titulo
                                            font.family: Theme.fontBody
                                            font.pixelSize: 12
                                            font.weight: Font.DemiBold
                                            color: Theme.textPrimary
                                            elide: Text.ElideRight
                                            Layout.fillWidth: true
                                        }
                                        Text {
                                            text: modelData.cuando + (modelData.ubicacion ? (" · " + modelData.ubicacion) : "")
                                            font.family: Theme.fontMono
                                            font.pixelSize: 11
                                            color: Theme.textSecondary
                                            elide: Text.ElideRight
                                            Layout.fillWidth: true
                                        }
                                    }

                                    NexoraBadge {
                                        text: modelData.fuente
                                        tone: Theme.syncAccent
                                    }

                                    NexoraBadge {
                                        text: modelData.bloquea ? "Bloquea" : "Libre"
                                        tone: modelData.bloquea ? Theme.warning : Theme.neutral
                                    }
                                }
                            }
                        }
                    }

                    Item { height: 12 }
                }
            }

            // =====================================================================
            // TAB 3: HISTORIAL DE EJECUCIONES
            // =====================================================================
            ScrollView {
                anchors.fill: parent
                visible: root.activeTab === 3
                contentWidth: availableWidth
                clip: true

                ColumnLayout {
                    width: parent.width
                    spacing: Theme.spaceMd

                    NexoraCard {
                        Layout.fillWidth: true
                        visible: syncVm.history.length === 0
                        title: "Sin ejecuciones registradas"
                        subtitle: "Cada sincronización manual o automática de tus calendarios suscritos quedará registrada aquí."
                    }

                    Repeater {
                        model: syncVm.history
                        delegate: NexoraCard {
                            required property var modelData
                            Layout.fillWidth: true

                            RowLayout {
                                Layout.fillWidth: true
                                spacing: 10

                                NexoraBadge {
                                    text: root.runStatusLabel(modelData.estado)
                                    tone: root.statusTone(modelData.estado)
                                }

                                Text {
                                    text: modelData.suscripcion_nombre + " · " + modelData.iniciado_label + " (" + (modelData.tipo_disparo === "automatico" ? "Automático" : "Manual") + ")"
                                    font.family: Theme.fontBody
                                    font.pixelSize: 13
                                    font.weight: Font.DemiBold
                                    color: Theme.textPrimary
                                    elide: Text.ElideRight
                                    Layout.fillWidth: true
                                }

                                Text {
                                    text: "+" + modelData.creados
                                          + "  ~" + modelData.actualizados
                                          + "  -" + modelData.eliminados
                                          + "  !" + modelData.rechazados
                                          + "  =" + modelData.omitidos
                                    font.family: Theme.fontMono
                                    font.pixelSize: 12
                                    color: Theme.textSecondary
                                }
                            }

                            Rectangle {
                                Layout.fillWidth: true
                                visible: modelData.error_count > 0
                                implicitHeight: errListCol.implicitHeight + 12
                                radius: Theme.radiusSm
                                color: Qt.rgba(Theme.error.r, Theme.error.g, Theme.error.b, 0.10)
                                border.width: 1
                                border.color: Theme.error

                                ColumnLayout {
                                    id: errListCol
                                    anchors.fill: parent
                                    anchors.margins: 6
                                    spacing: 3
                                    Repeater {
                                        model: modelData.errores
                                        delegate: Text {
                                            required property string modelData
                                            Layout.fillWidth: true
                                            text: "• " + modelData
                                            font.family: Theme.fontBody
                                            font.pixelSize: 11
                                            color: Theme.textPrimary
                                            wrapMode: Text.WordWrap
                                        }
                                    }
                                }
                            }
                        }
                    }

                    Item { height: 12 }
                }
            }
        }
    }
}
