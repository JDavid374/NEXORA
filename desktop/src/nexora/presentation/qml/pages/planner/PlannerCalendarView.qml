import QtQuick
import QtQuick.Controls
import QtQuick.Dialogs
import QtQuick.Layouts
import themes 1.0
import components 1.0

Item {
    id: calRoot

    property int editingEventId: -1
    property var selectedOccurrence: null
    property bool rescheduleExpanded: false
    readonly property var recurrenceOptions: [
        { label: "Sin recurrencia", value: "" },
        { label: "Diaria", value: "DAILY" },
        { label: "Semanal", value: "WEEKLY" },
        { label: "Mensual", value: "MONTHLY" }
    ]
    readonly property var weekdayNames: ["Lunes", "Martes", "Miércoles", "Jueves", "Viernes", "Sábado", "Domingo"]

    function openCreateEventPopup() {
        calRoot.editingEventId = -1
        evTitleField.text = ""
        evDateField.text = calendarVm.selectedDateIso
        evStartField.text = "14:00"
        evEndField.text = "15:30"
        evLocationField.text = ""
        evDescField.text = ""
        evAllDayCheck.checked = false
        evBlocksCheck.checked = true
        evRecurrenceCombo.currentIndex = 0
        evUntilField.text = ""
        eventEditorPopup.open()
    }

    function openEditEventPopup(occ) {
        calRoot.editingEventId = occ.source_event_id
        evTitleField.text = occ.titulo || ""
        evDateField.text = occ.date_iso || calendarVm.selectedDateIso
        evStartField.text = occ.todo_el_dia ? "08:00" : (occ.start_hhmm || "08:00")
        evEndField.text = occ.todo_el_dia ? "09:00" : (occ.end_hhmm || "09:00")
        evLocationField.text = occ.ubicacion || ""
        evDescField.text = occ.descripcion || ""
        evAllDayCheck.checked = Boolean(occ.todo_el_dia)
        evBlocksCheck.checked = Boolean(occ.bloquea_disponibilidad)
        evRecurrenceCombo.currentIndex = 0
        evUntilField.text = ""
        eventEditorPopup.open()
    }

    FileDialog {
        id: icsFileDialog
        title: "Importar calendario externo offline (.ics)"
        nameFilters: ["Calendarios iCalendar (*.ics)"]
        onAccepted: calendarVm.importIcsFile(selectedFile.toString())
    }

    ColumnLayout {
        anchors.fill: parent
        spacing: Theme.spaceMd

        // Barra superior de navegacion y acciones del Calendario unificado
        NexoraCard {
            Layout.fillWidth: true
            title: "Calendario unificado y motor de disponibilidad (100% offline)"
            subtitle: calendarVm.activeScheduleBanner

            RowLayout {
                Layout.fillWidth: true
                spacing: 8
                visible: calendarVm.availableSchedules.length > 1

                Text {
                    text: "Horario mostrado:"
                    font.family: Theme.fontBody
                    font.pixelSize: 12
                    font.weight: Font.DemiBold
                    color: Theme.textSecondary
                }

                NexoraComboBox {
                    Layout.preferredWidth: 360
                    model: calendarVm.availableSchedules
                    textRole: "label"
                    currentIndex: calendarVm.selectedPreviewScheduleIndex
                    onActivated: function(idx) {
                        if (idx >= 0 && idx < calendarVm.availableSchedules.length) {
                            calendarVm.selectScheduleForPreview(calendarVm.availableSchedules[idx].id)
                        }
                    }
                }

                Item { Layout.fillWidth: true }
            }

            RowLayout {
                Layout.fillWidth: true
                spacing: 8

                NexoraButton {
                    text: "Hoy"
                    variant: "secondary"
                    onClicked: calendarVm.goToday()
                }
                NexoraButton {
                    text: "‹"
                    variant: "secondary"
                    implicitWidth: 36
                    onClicked: calendarVm.goPrevious()
                }
                NexoraButton {
                    text: "›"
                    variant: "secondary"
                    implicitWidth: 36
                    onClicked: calendarVm.goNext()
                }

                Text {
                    text: calendarVm.rangeTitle
                    font.family: Theme.fontDisplay
                    font.pixelSize: 15
                    font.weight: Font.Bold
                    color: Theme.textPrimary
                    Layout.leftMargin: 6
                }

                Item { Layout.fillWidth: true }

                NexoraButton {
                    text: "Día"
                    variant: calendarVm.viewMode === "day" ? "primary" : "ghost"
                    onClicked: calendarVm.setViewMode("day")
                }
                NexoraButton {
                    text: "Semana"
                    variant: calendarVm.viewMode === "week" ? "primary" : "ghost"
                    onClicked: calendarVm.setViewMode("week")
                }
                NexoraButton {
                    text: "Mes"
                    variant: calendarVm.viewMode === "month" ? "primary" : "ghost"
                    onClicked: calendarVm.setViewMode("month")
                }

                Rectangle {
                    width: 1
                    height: 22
                    color: Theme.border
                }

                NexoraButton {
                    text: "+ Nuevo evento"
                    variant: "primary"
                    onClicked: calRoot.openCreateEventPopup()
                }
                NexoraButton {
                    text: "Importar .ics"
                    variant: "secondary"
                    enabled: !calendarVm.busy
                    onClicked: icsFileDialog.open()
                }
                NexoraButton {
                    text: "Carga diaria (" + calendarVm.capacityOverrides.length + ")"
                    variant: "secondary"
                    onClicked: {
                        capDateField.text = calendarVm.selectedDateIso
                        capacityOverridePopup.open()
                    }
                }
            }
        }

        // Cuerpo principal: Grilla unificada (70%) + Panel lateral de Disponibilidad (30%)
        RowLayout {
            Layout.fillWidth: true
            Layout.fillHeight: true
            spacing: Theme.spaceMd

            NexoraCard {
                Layout.fillWidth: true
                Layout.fillHeight: true
                Layout.minimumWidth: 480

                NexoraCalendarGrid {
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    viewMode: calendarVm.viewMode
                    weekDays: calendarVm.weekDays
                    monthCells: calendarVm.monthCells
                    monthDayHeaders: calendarVm.monthDayHeaders
                    dayOccurrences: calendarVm.selectedDayOccurrences
                    selectedDateIso: calendarVm.selectedDateIso
                    onDaySelected: function(dateIso) {
                        calendarVm.selectDate(dateIso)
                    }
                    onDayActivated: function(dateIso) {
                        calendarVm.selectDate(dateIso)
                        calendarVm.setViewMode("day")
                    }
                    onOccurrenceClicked: function(occ) {
                        calRoot.selectedOccurrence = occ
                        calRoot.rescheduleExpanded = false
                        reschedDateField.text = occ.date_iso || calendarVm.selectedDateIso
                        reschedStartField.text = occ.todo_el_dia ? "10:00" : (occ.start_hhmm || "10:00")
                        reschedEndField.text = occ.todo_el_dia ? "11:00" : (occ.end_hhmm || "11:00")
                        occurrenceDetailPopup.open()
                    }
                }
            }

            // Panel derecho: Disponibilidad, huecos utiles y advertencias de carga del dia seleccionado
            NexoraCard {
                Layout.fillWidth: false
                Layout.fillHeight: true
                Layout.preferredWidth: 290
                Layout.minimumWidth: 260
                Layout.maximumWidth: 320
                title: "Disponibilidad · " + (calendarVm.selectedDaySummary.date_label || "")
                subtitle: calendarVm.selectedDaySummary.is_rest_day
                          ? "Día de descanso (sin carga laboral automática)"
                          : ("Ocupación " + (calendarVm.selectedDaySummary.occupancy_percent || 0) + "% · Reserva libre " + (calendarVm.selectedDaySummary.reserved_free_minutes || 0) + " min")

                ScrollView {
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    contentWidth: availableWidth
                    clip: true

                    ColumnLayout {
                        width: parent.width
                        spacing: 10

                        // Metricas compactas del dia
                        GridLayout {
                            Layout.fillWidth: true
                            columns: 2
                            rowSpacing: 6
                            columnSpacing: 6

                            Rectangle {
                                Layout.fillWidth: true
                                height: 52
                                radius: Theme.radiusSm
                                color: Theme.surfaceSecondary
                                Column {
                                    anchors.centerIn: parent
                                    Text {
                                        anchors.horizontalCenter: parent.horizontalCenter
                                        text: ((calendarVm.selectedDaySummary.class_minutes || 0) / 60.0).toFixed(1) + " h"
                                        font.family: Theme.fontMono
                                        font.pixelSize: 15
                                        font.weight: Font.Bold
                                        color: Theme.primary
                                    }
                                    Text {
                                        anchors.horizontalCenter: parent.horizontalCenter
                                        text: "Clases"
                                        font.family: Theme.fontBody
                                        font.pixelSize: 11
                                        color: Theme.textSecondary
                                    }
                                }
                            }

                            Rectangle {
                                Layout.fillWidth: true
                                height: 52
                                radius: Theme.radiusSm
                                color: Theme.surfaceSecondary
                                Column {
                                    anchors.centerIn: parent
                                    Text {
                                        anchors.horizontalCenter: parent.horizontalCenter
                                        text: (((calendarVm.selectedDaySummary.personal_minutes || 0) + (calendarVm.selectedDaySummary.ics_minutes || 0)) / 60.0).toFixed(1) + " h"
                                        font.family: Theme.fontMono
                                        font.pixelSize: 15
                                        font.weight: Font.Bold
                                        color: Theme.info
                                    }
                                    Text {
                                        anchors.horizontalCenter: parent.horizontalCenter
                                        text: "Personal / .ics"
                                        font.family: Theme.fontBody
                                        font.pixelSize: 11
                                        color: Theme.textSecondary
                                    }
                                }
                            }

                            Rectangle {
                                Layout.fillWidth: true
                                height: 52
                                radius: Theme.radiusSm
                                color: Theme.surfaceSecondary
                                Column {
                                    anchors.centerIn: parent
                                    Text {
                                        anchors.horizontalCenter: parent.horizontalCenter
                                        text: ((calendarVm.selectedDaySummary.remaining_work_minutes || 0) / 60.0).toFixed(1) + " h"
                                        font.family: Theme.fontMono
                                        font.pixelSize: 15
                                        font.weight: Font.Bold
                                        color: Theme.success
                                    }
                                    Text {
                                        anchors.horizontalCenter: parent.horizontalCenter
                                        text: "Capacidad útil"
                                        font.family: Theme.fontBody
                                        font.pixelSize: 11
                                        color: Theme.textSecondary
                                    }
                                }
                            }

                            Rectangle {
                                Layout.fillWidth: true
                                height: 52
                                radius: Theme.radiusSm
                                color: Theme.surfaceSecondary
                                Column {
                                    anchors.centerIn: parent
                                    Text {
                                        anchors.horizontalCenter: parent.horizontalCenter
                                        text: (calendarVm.selectedDaySummary.remaining_sessions || 0) + "/" + (calendarVm.selectedDaySummary.max_daily_sessions || 4)
                                        font.family: Theme.fontMono
                                        font.pixelSize: 15
                                        font.weight: Font.Bold
                                        color: Theme.textPrimary
                                    }
                                    Text {
                                        anchors.horizontalCenter: parent.horizontalCenter
                                        text: "Sesiones disp."
                                        font.family: Theme.fontBody
                                        font.pixelSize: 11
                                        color: Theme.textSecondary
                                    }
                                }
                            }
                        }

                        // Advertencias estructuradas de carga (DailyLoadWarning)
                        Repeater {
                            model: calendarVm.selectedDayWarnings
                            delegate: Rectangle {
                                required property var modelData
                                Layout.fillWidth: true
                                implicitHeight: warnCol.implicitHeight + 16
                                radius: Theme.radiusSm
                                color: Qt.rgba(Theme.warning.r, Theme.warning.g, Theme.warning.b, 0.14)
                                border.width: 1
                                border.color: Theme.warning

                                ColumnLayout {
                                    id: warnCol
                                    anchors.fill: parent
                                    anchors.margins: 8
                                    spacing: 4

                                    Text {
                                        Layout.fillWidth: true
                                        text: modelData.message
                                        font.family: Theme.fontBody
                                        font.pixelSize: 11
                                        font.weight: Font.DemiBold
                                        color: Theme.textPrimary
                                        wrapMode: Text.WordWrap
                                    }

                                    Repeater {
                                        model: modelData.alternatives
                                        delegate: Text {
                                            required property string modelData
                                            Layout.fillWidth: true
                                            text: "• " + modelData
                                            font.family: Theme.fontBody
                                            font.pixelSize: 10
                                            color: Theme.textSecondary
                                            wrapMode: Text.WordWrap
                                        }
                                    }
                                }
                            }
                        }

                        // Huecos libres detectados por AvailabilityEngine
                        Text {
                            text: "Huecos libres (" + calendarVm.selectedDayFreeSlots.length + ")"
                            font.family: Theme.fontDisplay
                            font.pixelSize: 13
                            font.weight: Font.DemiBold
                            color: Theme.textPrimary
                        }

                        Text {
                            visible: calendarVm.selectedDayFreeSlots.length === 0
                            text: "Sin huecos libres en el rango 06:00–22:00."
                            font.family: Theme.fontBody
                            font.pixelSize: 11
                            color: Theme.textSecondary
                        }

                        Repeater {
                            model: calendarVm.selectedDayFreeSlots
                            delegate: Rectangle {
                                required property var modelData
                                Layout.fillWidth: true
                                height: 34
                                radius: Theme.radiusSm
                                color: Theme.surfaceSecondary
                                border.width: 1
                                border.color: modelData.in_preferred_window ? Theme.success : Theme.border

                                RowLayout {
                                    anchors.fill: parent
                                    anchors.leftMargin: 10
                                    anchors.rightMargin: 10
                                    spacing: 6

                                    Text {
                                        text: modelData.time_label
                                        font.family: Theme.fontMono
                                        font.pixelSize: 11
                                        font.weight: Font.DemiBold
                                        color: Theme.textPrimary
                                    }
                                    Item { Layout.fillWidth: true }
                                    Text {
                                        text: modelData.duracion_min + " min" + (modelData.in_preferred_window ? " · Pref." : "")
                                        font.family: Theme.fontBody
                                        font.pixelSize: 10
                                        color: modelData.in_preferred_window ? Theme.success : Theme.textSecondary
                                    }
                                }
                            }
                        }
                    }
                }
            }
        }
    }

    // === POPUP 1: Crear / Editar evento personal o bloqueo local ===
    NexoraPopup {
        id: eventEditorPopup
        modal: true
        focus: true
        closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutside
        anchors.centerIn: Overlay.overlay
        width: Math.min(480, calRoot.width - 32)
        padding: 22

        Overlay.modal: Rectangle { color: Theme.scrim }

        enter: Transition {
            NumberAnimation { property: "opacity"; from: 0.0; to: 1.0; duration: Motion.dialogTransition; easing.type: Easing.OutCubic }
            NumberAnimation { property: "scale"; from: 0.96; to: 1.0; duration: Motion.dialogTransition; easing.type: Easing.OutCubic }
        }

        background: Rectangle {
            color: Theme.surfaceElevated
            radius: Theme.radiusLg
            border.width: 1
            border.color: Theme.border
        }

        contentItem: ColumnLayout {
            spacing: 10

            Text {
                text: calRoot.editingEventId >= 0 ? "Editar evento" : "Nuevo evento o bloqueo local"
                font.family: Theme.fontDisplay
                font.pixelSize: 16
                font.weight: Font.Bold
                color: Theme.textPrimary
            }

            TextField {
                id: evTitleField
                Layout.fillWidth: true
                placeholderText: "Título del evento *"
                font.family: Theme.fontBody
                font.pixelSize: 12
                color: Theme.textPrimary
                placeholderTextColor: Theme.textSecondary
                background: Rectangle {
                    radius: Theme.radiusSm
                    color: Theme.surfaceSecondary
                    border.width: 1
                    border.color: evTitleField.activeFocus ? Theme.focus : Theme.border
                }
            }

            RowLayout {
                Layout.fillWidth: true
                spacing: 8

                TextField {
                    id: evDateField
                    Layout.fillWidth: true
                    placeholderText: "Fecha (YYYY-MM-DD)"
                    font.family: Theme.fontMono
                    font.pixelSize: 12
                    color: Theme.textPrimary
                    placeholderTextColor: Theme.textSecondary
                    background: Rectangle {
                        radius: Theme.radiusSm
                        color: Theme.surfaceSecondary
                        border.width: 1
                        border.color: evDateField.activeFocus ? Theme.focus : Theme.border
                    }
                }
                TextField {
                    id: evStartField
                    enabled: !evAllDayCheck.checked
                    Layout.preferredWidth: 86
                    placeholderText: "Inicio"
                    font.family: Theme.fontMono
                    font.pixelSize: 12
                    color: Theme.textPrimary
                    background: Rectangle {
                        radius: Theme.radiusSm
                        color: Theme.surfaceSecondary
                        border.width: 1
                        border.color: evStartField.activeFocus ? Theme.focus : Theme.border
                    }
                }
                TextField {
                    id: evEndField
                    enabled: !evAllDayCheck.checked
                    Layout.preferredWidth: 86
                    placeholderText: "Fin"
                    font.family: Theme.fontMono
                    font.pixelSize: 12
                    color: Theme.textPrimary
                    background: Rectangle {
                        radius: Theme.radiusSm
                        color: Theme.surfaceSecondary
                        border.width: 1
                        border.color: evEndField.activeFocus ? Theme.focus : Theme.border
                    }
                }
            }

            RowLayout {
                Layout.fillWidth: true
                spacing: 12
                NexoraCheckBox {
                    id: evAllDayCheck
                    text: "Todo el día"
                }
                NexoraCheckBox {
                    id: evBlocksCheck
                    text: "Bloquea disponibilidad"
                    checked: true
                }
            }

            RowLayout {
                Layout.fillWidth: true
                spacing: 8
                NexoraComboBox {
                    id: evRecurrenceCombo
                    Layout.fillWidth: true
                    model: calRoot.recurrenceOptions
                    textRole: "label"
                }
                TextField {
                    id: evUntilField
                    visible: evRecurrenceCombo.currentIndex > 0
                    Layout.preferredWidth: 150
                    placeholderText: "Hasta YYYY-MM-DD"
                    font.family: Theme.fontMono
                    font.pixelSize: 11
                    color: Theme.textPrimary
                    placeholderTextColor: Theme.textSecondary
                    background: Rectangle {
                        radius: Theme.radiusSm
                        color: Theme.surfaceSecondary
                        border.width: 1
                        border.color: evUntilField.activeFocus ? Theme.focus : Theme.border
                    }
                }
            }

            TextField {
                id: evLocationField
                Layout.fillWidth: true
                placeholderText: "Ubicación (opcional)"
                font.family: Theme.fontBody
                font.pixelSize: 12
                color: Theme.textPrimary
                placeholderTextColor: Theme.textSecondary
                background: Rectangle {
                    radius: Theme.radiusSm
                    color: Theme.surfaceSecondary
                    border.width: 1
                    border.color: evLocationField.activeFocus ? Theme.focus : Theme.border
                }
            }

            TextField {
                id: evDescField
                Layout.fillWidth: true
                placeholderText: "Descripción o notas (opcional)"
                font.family: Theme.fontBody
                font.pixelSize: 12
                color: Theme.textPrimary
                placeholderTextColor: Theme.textSecondary
                background: Rectangle {
                    radius: Theme.radiusSm
                    color: Theme.surfaceSecondary
                    border.width: 1
                    border.color: evDescField.activeFocus ? Theme.focus : Theme.border
                }
            }

            RowLayout {
                Layout.fillWidth: true
                Layout.topMargin: 6
                spacing: 8
                Item { Layout.fillWidth: true }

                NexoraButton {
                    text: "Cancelar"
                    variant: "secondary"
                    onClicked: eventEditorPopup.close()
                }
                NexoraButton {
                    text: calRoot.editingEventId >= 0 ? "Guardar cambios" : "Crear evento"
                    variant: "primary"
                    onClicked: {
                        var recKind = calRoot.recurrenceOptions[evRecurrenceCombo.currentIndex].value
                        if (calRoot.editingEventId >= 0) {
                            calendarVm.updateEvent(
                                calRoot.editingEventId,
                                evTitleField.text,
                                evDateField.text,
                                evStartField.text,
                                evEndField.text,
                                "personal",
                                evDescField.text,
                                evLocationField.text,
                                evAllDayCheck.checked,
                                evBlocksCheck.checked,
                                recKind,
                                evUntilField.text
                            )
                        } else {
                            calendarVm.createEvent(
                                evTitleField.text,
                                evDateField.text,
                                evStartField.text,
                                evEndField.text,
                                "personal",
                                evDescField.text,
                                evLocationField.text,
                                evAllDayCheck.checked,
                                evBlocksCheck.checked,
                                recKind,
                                evUntilField.text
                            )
                        }
                        eventEditorPopup.close()
                    }
                }
            }
        }
    }

    // === POPUP 2: Detalle de ocurrencia + excepciones (cancelar / reprogramar fecha puntual) ===
    NexoraPopup {
        id: occurrenceDetailPopup
        modal: true
        focus: true
        closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutside
        anchors.centerIn: Overlay.overlay
        width: Math.min(460, calRoot.width - 32)
        padding: 22

        Overlay.modal: Rectangle { color: Theme.scrim }

        background: Rectangle {
            color: Theme.surfaceElevated
            radius: Theme.radiusLg
            border.width: 1
            border.color: Theme.border
        }

        contentItem: ColumnLayout {
            spacing: 10

            Text {
                Layout.fillWidth: true
                text: calRoot.selectedOccurrence ? calRoot.selectedOccurrence.titulo : ""
                font.family: Theme.fontDisplay
                font.pixelSize: 16
                font.weight: Font.Bold
                color: Theme.textPrimary
                wrapMode: Text.WordWrap
            }

            Text {
                Layout.fillWidth: true
                text: calRoot.selectedOccurrence
                      ? (calRoot.selectedOccurrence.tipo_label + " · " + calRoot.selectedOccurrence.date_iso + " · " + calRoot.selectedOccurrence.time_label)
                      : ""
                font.family: Theme.fontMono
                font.pixelSize: 11
                color: Theme.textSecondary
            }

            Text {
                Layout.fillWidth: true
                visible: calRoot.selectedOccurrence !== null && (calRoot.selectedOccurrence.ubicacion || "").length > 0
                text: "Ubicación: " + (calRoot.selectedOccurrence ? calRoot.selectedOccurrence.ubicacion : "")
                font.family: Theme.fontBody
                font.pixelSize: 12
                color: Theme.textSecondary
                wrapMode: Text.WordWrap
            }

            Text {
                Layout.fillWidth: true
                visible: calRoot.selectedOccurrence !== null && (calRoot.selectedOccurrence.descripcion || "").length > 0
                text: calRoot.selectedOccurrence ? calRoot.selectedOccurrence.descripcion : ""
                font.family: Theme.fontBody
                font.pixelSize: 12
                color: Theme.textSecondary
                wrapMode: Text.WordWrap
            }

            // Aviso explicito para sesiones gestionadas por Tasks (A5-01)
            Rectangle {
                Layout.fillWidth: true
                visible: calRoot.selectedOccurrence !== null && Boolean(calRoot.selectedOccurrence.is_task_session)
                implicitHeight: taskSesWarnTxt.implicitHeight + 12
                radius: Theme.radiusSm
                color: Qt.rgba(Theme.info.r, Theme.info.g, Theme.info.b, 0.14)
                border.width: 1
                border.color: Theme.info

                Text {
                    id: taskSesWarnTxt
                    anchors.fill: parent
                    anchors.margins: 6
                    text: "Sesión gestionada por Tasks (plan de desarrollo). Para moverla, reprogramarla o ajustarla sin romper versiones históricas, usa «Reorganizar plan» en el módulo Tasks."
                    font.family: Theme.fontBody
                    font.pixelSize: 11
                    color: Theme.textPrimary
                    wrapMode: Text.WordWrap
                }
            }

            // Aviso explicito para eventos externos sincronizados por enlace iCal (.ics, solo lectura)
            Rectangle {
                Layout.fillWidth: true
                visible: calRoot.selectedOccurrence !== null && Boolean(calRoot.selectedOccurrence.is_external_sync)
                implicitHeight: extSyncWarnTxt.implicitHeight + 12
                radius: Theme.radiusSm
                color: Qt.rgba(Theme.syncAccent.r, Theme.syncAccent.g, Theme.syncAccent.b, 0.14)
                border.width: 1
                border.color: Theme.syncAccent

                Text {
                    id: extSyncWarnTxt
                    anchors.fill: parent
                    anchors.margins: 6
                    text: "Evento externo sincronizado por enlace iCal (.ics · solo lectura). Bloquea tu disponibilidad automáticamente; para modificarlo, edítalo en tu calendario externo y sincroniza."
                    font.family: Theme.fontBody
                    font.pixelSize: 11
                    color: Theme.textPrimary
                    wrapMode: Text.WordWrap
                }
            }

            // Reprogramacion puntual inline
            ColumnLayout {
                visible: calRoot.rescheduleExpanded && !(calRoot.selectedOccurrence !== null && (Boolean(calRoot.selectedOccurrence.is_task_session) || Boolean(calRoot.selectedOccurrence.is_external_sync)))
                Layout.fillWidth: true
                spacing: 6

                Text {
                    text: "Reprogramar solo esta fecha:"
                    font.family: Theme.fontBody
                    font.pixelSize: 12
                    font.weight: Font.DemiBold
                    color: Theme.textPrimary
                }

                RowLayout {
                    Layout.fillWidth: true
                    spacing: 6
                    TextField {
                        id: reschedDateField
                        Layout.fillWidth: true
                        font.family: Theme.fontMono
                        font.pixelSize: 12
                        color: Theme.textPrimary
                        background: Rectangle { radius: Theme.radiusSm; color: Theme.surfaceSecondary; border.width: 1; border.color: Theme.border }
                    }
                    TextField {
                        id: reschedStartField
                        Layout.preferredWidth: 80
                        font.family: Theme.fontMono
                        font.pixelSize: 12
                        color: Theme.textPrimary
                        background: Rectangle { radius: Theme.radiusSm; color: Theme.surfaceSecondary; border.width: 1; border.color: Theme.border }
                    }
                    TextField {
                        id: reschedEndField
                        Layout.preferredWidth: 80
                        font.family: Theme.fontMono
                        font.pixelSize: 12
                        color: Theme.textPrimary
                        background: Rectangle { radius: Theme.radiusSm; color: Theme.surfaceSecondary; border.width: 1; border.color: Theme.border }
                    }
                }

                NexoraButton {
                    text: "Confirmar reprogramación"
                    variant: "primary"
                    onClicked: {
                        if (!calRoot.selectedOccurrence) return
                        calendarVm.rescheduleOccurrence(
                            calRoot.selectedOccurrence.source_event_id,
                            calRoot.selectedOccurrence.instance_date,
                            reschedDateField.text,
                            reschedStartField.text,
                            reschedEndField.text,
                            calRoot.selectedOccurrence.is_virtual_class,
                            calRoot.selectedOccurrence.referencia_entidad_id,
                            calRoot.selectedOccurrence.titulo,
                            calRoot.selectedOccurrence.descripcion,
                            calRoot.selectedOccurrence.ubicacion
                        )
                        occurrenceDetailPopup.close()
                    }
                }
            }

            Flow {
                Layout.fillWidth: true
                Layout.topMargin: 4
                spacing: 8

                NexoraButton {
                    visible: calRoot.selectedOccurrence !== null && !Boolean(calRoot.selectedOccurrence.is_task_session) && !Boolean(calRoot.selectedOccurrence.is_external_sync)
                    text: "Cancelar solo esta fecha"
                    variant: "secondary"
                    onClicked: {
                        if (!calRoot.selectedOccurrence) return
                        calendarVm.cancelOccurrence(
                            calRoot.selectedOccurrence.source_event_id,
                            calRoot.selectedOccurrence.instance_date,
                            calRoot.selectedOccurrence.is_virtual_class,
                            calRoot.selectedOccurrence.referencia_entidad_id,
                            calRoot.selectedOccurrence.titulo
                        )
                        occurrenceDetailPopup.close()
                    }
                }

                NexoraButton {
                    visible: calRoot.selectedOccurrence !== null && !Boolean(calRoot.selectedOccurrence.is_task_session) && !Boolean(calRoot.selectedOccurrence.is_external_sync)
                    text: calRoot.rescheduleExpanded ? "Ocultar reprogramación" : "Reprogramar fecha"
                    variant: "secondary"
                    onClicked: calRoot.rescheduleExpanded = !calRoot.rescheduleExpanded
                }

                NexoraButton {
                    visible: calRoot.selectedOccurrence !== null && !calRoot.selectedOccurrence.is_virtual_class && !Boolean(calRoot.selectedOccurrence.is_task_session) && !Boolean(calRoot.selectedOccurrence.is_external_sync) && calRoot.selectedOccurrence.source_event_id >= 0
                    text: "Editar"
                    variant: "secondary"
                    onClicked: {
                        var occ = calRoot.selectedOccurrence
                        occurrenceDetailPopup.close()
                        calRoot.openEditEventPopup(occ)
                    }
                }

                NexoraButton {
                    visible: calRoot.selectedOccurrence !== null && !calRoot.selectedOccurrence.is_virtual_class && !Boolean(calRoot.selectedOccurrence.is_task_session) && !Boolean(calRoot.selectedOccurrence.is_external_sync) && calRoot.selectedOccurrence.source_event_id >= 0
                    text: "Eliminar serie"
                    variant: "danger"
                    onClicked: {
                        var eid = calRoot.selectedOccurrence.source_event_id
                        occurrenceDetailPopup.close()
                        calendarVm.deleteEvent(eid)
                    }
                }

                NexoraButton {
                    text: "Cerrar"
                    variant: "ghost"
                    onClicked: occurrenceDetailPopup.close()
                }
            }
        }
    }

    // === POPUP 3: Excepciones de CapacidadDiaria ===
    NexoraPopup {
        id: capacityOverridePopup
        modal: true
        focus: true
        closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutside
        anchors.centerIn: Overlay.overlay
        width: Math.min(500, calRoot.width - 32)
        padding: 22

        Overlay.modal: Rectangle { color: Theme.scrim }

        background: Rectangle {
            color: Theme.surfaceElevated
            radius: Theme.radiusLg
            border.width: 1
            border.color: Theme.border
        }

        contentItem: ColumnLayout {
            spacing: 10

            Text {
                text: "Excepciones de capacidad diaria"
                font.family: Theme.fontDisplay
                font.pixelSize: 16
                font.weight: Font.Bold
                color: Theme.textPrimary
            }

            RowLayout {
                Layout.fillWidth: true
                spacing: 8
                NexoraComboBox {
                    id: capScopeCombo
                    Layout.preferredWidth: 160
                    model: ["Fecha puntual", "Día de semana"]
                }
                TextField {
                    id: capDateField
                    visible: capScopeCombo.currentIndex === 0
                    Layout.fillWidth: true
                    placeholderText: "YYYY-MM-DD"
                    font.family: Theme.fontMono
                    font.pixelSize: 12
                    color: Theme.textPrimary
                    background: Rectangle { radius: Theme.radiusSm; color: Theme.surfaceSecondary; border.width: 1; border.color: Theme.border }
                }
                NexoraComboBox {
                    id: capWeekdayCombo
                    visible: capScopeCombo.currentIndex === 1
                    Layout.fillWidth: true
                    model: calRoot.weekdayNames
                }
            }

            RowLayout {
                Layout.fillWidth: true
                spacing: 8
                Text { text: "Máx h:"; font.family: Theme.fontBody; font.pixelSize: 12; color: Theme.textSecondary }
                TextField {
                    id: capMaxHoursField
                    text: "4.0"
                    Layout.preferredWidth: 56
                    font.family: Theme.fontMono
                    font.pixelSize: 12
                    color: Theme.textPrimary
                    background: Rectangle { radius: Theme.radiusSm; color: Theme.surfaceSecondary; border.width: 1; border.color: Theme.border }
                }
                Text { text: "Sesiones:"; font.family: Theme.fontBody; font.pixelSize: 12; color: Theme.textSecondary }
                TextField {
                    id: capMaxSessionsField
                    text: "4"
                    Layout.preferredWidth: 48
                    font.family: Theme.fontMono
                    font.pixelSize: 12
                    color: Theme.textPrimary
                    background: Rectangle { radius: Theme.radiusSm; color: Theme.surfaceSecondary; border.width: 1; border.color: Theme.border }
                }
                Text { text: "Reserva(m):"; font.family: Theme.fontBody; font.pixelSize: 12; color: Theme.textSecondary }
                TextField {
                    id: capReserveField
                    text: "60"
                    Layout.preferredWidth: 52
                    font.family: Theme.fontMono
                    font.pixelSize: 12
                    color: Theme.textPrimary
                    background: Rectangle { radius: Theme.radiusSm; color: Theme.surfaceSecondary; border.width: 1; border.color: Theme.border }
                }
            }

            RowLayout {
                Layout.fillWidth: true
                spacing: 10
                NexoraCheckBox {
                    id: capRestDayCheck
                    text: "Marcar como día de descanso"
                }
                Item { Layout.fillWidth: true }
                NexoraButton {
                    text: "Guardar regla"
                    variant: "primary"
                    onClicked: {
                        calendarVm.saveCapacityOverride(
                            capScopeCombo.currentIndex === 0 ? "date" : "weekday",
                            capWeekdayCombo.currentIndex + 1,
                            capDateField.text,
                            parseFloat(capMaxHoursField.text) || 4.0,
                            parseInt(capMaxSessionsField.text) || 4,
                            15,
                            parseInt(capReserveField.text) || 60,
                            capRestDayCheck.checked
                        )
                    }
                }
            }

            Repeater {
                model: calendarVm.capacityOverrides
                delegate: Rectangle {
                    required property var modelData
                    Layout.fillWidth: true
                    height: 36
                    radius: Theme.radiusSm
                    color: Theme.surfaceSecondary
                    RowLayout {
                        anchors.fill: parent
                        anchors.leftMargin: 10
                        anchors.rightMargin: 8
                        Text {
                            text: modelData.scope_label + " · " + (modelData.es_dia_descanso ? "Descanso" : (modelData.max_horas.toFixed(1) + "h / " + modelData.max_sesiones + " ses."))
                            font.family: Theme.fontBody
                            font.pixelSize: 11
                            color: Theme.textPrimary
                            Layout.fillWidth: true
                        }
                        NexoraButton {
                            text: "×"
                            variant: "ghost"
                            onClicked: calendarVm.deleteCapacityOverride(modelData.id)
                        }
                    }
                }
            }

            RowLayout {
                Layout.fillWidth: true
                Item { Layout.fillWidth: true }
                NexoraButton {
                    text: "Cerrar"
                    variant: "secondary"
                    onClicked: capacityOverridePopup.close()
                }
            }
        }
    }
}
