import QtQuick
import QtQuick.Controls
import QtQuick.Dialogs
import QtQuick.Layouts
import themes 1.0
import components 1.0

Item {
    id: calRoot

    property int editingEventId: -1
    property string editingEventType: "personal"
    property var selectedOccurrence: null
    property bool rescheduleExpanded: false
    property int pickerYear: (new Date()).getFullYear()
    property int pickerMonth: (new Date()).getMonth() // 0..11
    property int pickerHour: 14
    property int pickerMinute: 0
    property var activeDateTarget: null
    property var activeTimeTarget: null
    property string activeTimeTitle: "Seleccionar hora"
    readonly property var pickerMonthNames: [
        "Enero", "Febrero", "Marzo", "Abril", "Mayo", "Junio",
        "Julio", "Agosto", "Septiembre", "Octubre", "Noviembre", "Diciembre"
    ]
    readonly property var recurrenceOptions: [
        { label: "Sin repetición", value: "" },
        { label: "Diaria", value: "DAILY" },
        { label: "Semanal", value: "WEEKLY" },
        { label: "Mensual", value: "MONTHLY" }
    ]
    readonly property var weekdayNames: ["Lunes", "Martes", "Miércoles", "Jueves", "Viernes", "Sábado", "Domingo"]

    function pad2(n) {
        return n < 10 ? ("0" + n) : String(n)
    }

    function openCalDatePicker(targetField) {
        calRoot.activeDateTarget = targetField
        var cur = targetField ? targetField.text.trim() : ""
        if (cur.length >= 10) {
            var parts = cur.split("-")
            if (parts.length === 3) {
                var py = parseInt(parts[0])
                var pm = parseInt(parts[1]) - 1
                if (!isNaN(py) && !isNaN(pm) && pm >= 0 && pm <= 11) {
                    calRoot.pickerYear = py
                    calRoot.pickerMonth = pm
                }
            }
        } else {
            var now = new Date()
            calRoot.pickerYear = now.getFullYear()
            calRoot.pickerMonth = now.getMonth()
        }
        calDatePickerPopup.open()
    }

    function openCalTimePicker(targetField, titleText) {
        calRoot.activeTimeTarget = targetField
        calRoot.activeTimeTitle = titleText || "Seleccionar hora"
        var cur = targetField ? targetField.text.trim() : ""
        if (cur.indexOf(":") > 0) {
            var parts = cur.split(":")
            var ph = parseInt(parts[0])
            var pm = parseInt(parts[1])
            if (!isNaN(ph) && ph >= 0 && ph <= 23) calRoot.pickerHour = ph
            if (!isNaN(pm) && pm >= 0 && pm <= 59) calRoot.pickerMinute = pm
        } else {
            var now = new Date()
            calRoot.pickerHour = now.getHours()
            calRoot.pickerMinute = now.getMinutes()
        }
        calHourScrollList.positionViewAtIndex(calRoot.pickerHour, ListView.Center)
        calMinuteScrollList.positionViewAtIndex(calRoot.pickerMinute, ListView.Center)
        calTimePickerPopup.open()
    }

    function buildDatePickerCells(year, month, startsSunday) {
        var first = new Date(year, month, 1)
        var jsDay = first.getDay()
        var offset = startsSunday ? jsDay : ((jsDay + 6) % 7)
        var startDate = new Date(year, month, 1 - offset)
        var today = new Date()
        var todayIso = today.getFullYear() + "-" + pad2(today.getMonth() + 1) + "-" + pad2(today.getDate())
        var cells = []
        for (var i = 0; i < 42; i++) {
            var d = new Date(startDate.getFullYear(), startDate.getMonth(), startDate.getDate() + i)
            var iso = d.getFullYear() + "-" + pad2(d.getMonth() + 1) + "-" + pad2(d.getDate())
            cells.push({
                iso: iso,
                day: d.getDate(),
                inMonth: d.getMonth() === month,
                isToday: iso === todayIso
            })
        }
        return cells
    }

    function openCreateEventPopup() {
        calRoot.editingEventId = -1
        calRoot.editingEventType = "personal"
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
        calRoot.editingEventType = occ.tipo_evento || "personal"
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
        title: "Importar archivo de calendario (.ics)"
        nameFilters: ["Calendarios iCalendar (*.ics)"]
        onAccepted: calendarVm.importIcsFile(selectedFile.toString())
    }

    ColumnLayout {
        anchors.fill: parent
        spacing: Theme.spaceMd

        // Barra superior de navegacion y acciones del Calendario unificado
        NexoraCard {
            Layout.fillWidth: true
            title: "Calendario unificado y disponibilidad"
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
                    text: "Importar calendario"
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
                                        text: "Personal / Externo"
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
        width: Math.min(540, calRoot.width - 32)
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

            ColumnLayout {
                Layout.fillWidth: true
                spacing: 3
                Text {
                    text: "Título del evento *"
                    font.family: Theme.fontBody
                    font.pixelSize: 11
                    font.weight: Font.DemiBold
                    color: Theme.textSecondary
                }
                TextField {
                    id: evTitleField
                    Layout.fillWidth: true
                    placeholderText: "Ej. Cita médica, estudio grupal, reunión..."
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
            }

            RowLayout {
                Layout.fillWidth: true
                spacing: 8

                ColumnLayout {
                    Layout.fillWidth: true
                    spacing: 3
                    Text {
                        text: "Fecha *"
                        font.family: Theme.fontBody
                        font.pixelSize: 11
                        font.weight: Font.DemiBold
                        color: Theme.textSecondary
                    }
                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 4
                        TextField {
                            id: evDateField
                            Layout.fillWidth: true
                            readOnly: true
                            placeholderText: "Seleccionar fecha..."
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
                            MouseArea {
                                anchors.fill: parent
                                cursorShape: Qt.PointingHandCursor
                                onClicked: calRoot.openCalDatePicker(evDateField)
                            }
                        }
                        NexoraButton {
                            text: "📅"
                            variant: "secondary"
                            implicitWidth: 38
                            onClicked: calRoot.openCalDatePicker(evDateField)
                        }
                    }
                }

                ColumnLayout {
                    Layout.preferredWidth: 132
                    spacing: 3
                    Text {
                        text: "Hora de inicio"
                        font.family: Theme.fontBody
                        font.pixelSize: 11
                        font.weight: Font.DemiBold
                        color: Theme.textSecondary
                    }
                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 4
                        TextField {
                            id: evStartField
                            enabled: !evAllDayCheck.checked
                            readOnly: true
                            Layout.fillWidth: true
                            placeholderText: "Inicio"
                            font.family: Theme.fontMono
                            font.pixelSize: 12
                            color: Theme.textPrimary
                            opacity: evAllDayCheck.checked ? 0.5 : 1.0
                            background: Rectangle {
                                radius: Theme.radiusSm
                                color: Theme.surfaceSecondary
                                border.width: 1
                                border.color: evStartField.activeFocus ? Theme.focus : Theme.border
                            }
                            MouseArea {
                                anchors.fill: parent
                                enabled: !evAllDayCheck.checked
                                cursorShape: Qt.PointingHandCursor
                                onClicked: calRoot.openCalTimePicker(evStartField, "Seleccionar hora de inicio")
                            }
                        }
                        NexoraButton {
                            text: "🕒"
                            variant: "secondary"
                            implicitWidth: 38
                            enabled: !evAllDayCheck.checked
                            onClicked: calRoot.openCalTimePicker(evStartField, "Seleccionar hora de inicio")
                        }
                    }
                }

                ColumnLayout {
                    Layout.preferredWidth: 132
                    spacing: 3
                    Text {
                        text: "Hora de fin"
                        font.family: Theme.fontBody
                        font.pixelSize: 11
                        font.weight: Font.DemiBold
                        color: Theme.textSecondary
                    }
                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 4
                        TextField {
                            id: evEndField
                            enabled: !evAllDayCheck.checked
                            readOnly: true
                            Layout.fillWidth: true
                            placeholderText: "Fin"
                            font.family: Theme.fontMono
                            font.pixelSize: 12
                            color: Theme.textPrimary
                            opacity: evAllDayCheck.checked ? 0.5 : 1.0
                            background: Rectangle {
                                radius: Theme.radiusSm
                                color: Theme.surfaceSecondary
                                border.width: 1
                                border.color: evEndField.activeFocus ? Theme.focus : Theme.border
                            }
                            MouseArea {
                                anchors.fill: parent
                                enabled: !evAllDayCheck.checked
                                cursorShape: Qt.PointingHandCursor
                                onClicked: calRoot.openCalTimePicker(evEndField, "Seleccionar hora de fin")
                            }
                        }
                        NexoraButton {
                            text: "🕒"
                            variant: "secondary"
                            implicitWidth: 38
                            enabled: !evAllDayCheck.checked
                            onClicked: calRoot.openCalTimePicker(evEndField, "Seleccionar hora de fin")
                        }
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
                ColumnLayout {
                    Layout.fillWidth: true
                    spacing: 3
                    Text {
                        text: "Repetición"
                        font.family: Theme.fontBody
                        font.pixelSize: 11
                        font.weight: Font.DemiBold
                        color: Theme.textSecondary
                    }
                    NexoraComboBox {
                        id: evRecurrenceCombo
                        Layout.fillWidth: true
                        model: calRoot.recurrenceOptions
                        textRole: "label"
                    }
                }
                ColumnLayout {
                    visible: evRecurrenceCombo.currentIndex > 0
                    Layout.preferredWidth: 185
                    spacing: 3
                    Text {
                        text: "Repetir hasta (opcional)"
                        font.family: Theme.fontBody
                        font.pixelSize: 11
                        font.weight: Font.DemiBold
                        color: Theme.textSecondary
                    }
                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 4
                        TextField {
                            id: evUntilField
                            Layout.fillWidth: true
                            readOnly: true
                            placeholderText: "Sin fecha límite"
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
                            MouseArea {
                                anchors.fill: parent
                                cursorShape: Qt.PointingHandCursor
                                onClicked: calRoot.openCalDatePicker(evUntilField)
                            }
                        }
                        NexoraButton {
                            text: "📅"
                            variant: "secondary"
                            implicitWidth: 36
                            onClicked: calRoot.openCalDatePicker(evUntilField)
                        }
                    }
                }
            }

            ColumnLayout {
                Layout.fillWidth: true
                spacing: 3
                Text {
                    text: "Ubicación (opcional)"
                    font.family: Theme.fontBody
                    font.pixelSize: 11
                    font.weight: Font.DemiBold
                    color: Theme.textSecondary
                }
                TextField {
                    id: evLocationField
                    Layout.fillWidth: true
                    placeholderText: "Ej. Biblioteca, aula 204, enlace de videollamada..."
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
            }

            ColumnLayout {
                Layout.fillWidth: true
                spacing: 3
                Text {
                    text: "Descripción o notas (opcional)"
                    font.family: Theme.fontBody
                    font.pixelSize: 11
                    font.weight: Font.DemiBold
                    color: Theme.textSecondary
                }
                TextField {
                    id: evDescField
                    Layout.fillWidth: true
                    placeholderText: "Detalles adicionales o recordatorios..."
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
                                calRoot.editingEventType || "personal",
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

            // Aviso informativo para eventos externos sincronizados con proteccion local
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
                    text: "Evento de calendario externo. Si lo modificas o eliminas en NEXORA, tus cambios se conservarán automáticamente en futuras sincronizaciones (sin alterar tu calendario original)."
                    font.family: Theme.fontBody
                    font.pixelSize: 11
                    color: Theme.textPrimary
                    wrapMode: Text.WordWrap
                }
            }

            // Reprogramacion puntual inline
            ColumnLayout {
                visible: calRoot.rescheduleExpanded && !(calRoot.selectedOccurrence !== null && Boolean(calRoot.selectedOccurrence.is_task_session))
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
                    ColumnLayout {
                        Layout.fillWidth: true
                        spacing: 2
                        Text {
                            text: "Nueva fecha"
                            font.family: Theme.fontBody
                            font.pixelSize: 10
                            font.weight: Font.DemiBold
                            color: Theme.textSecondary
                        }
                        RowLayout {
                            Layout.fillWidth: true
                            spacing: 4
                            TextField {
                                id: reschedDateField
                                Layout.fillWidth: true
                                readOnly: true
                                font.family: Theme.fontMono
                                font.pixelSize: 12
                                color: Theme.textPrimary
                                background: Rectangle { radius: Theme.radiusSm; color: Theme.surfaceSecondary; border.width: 1; border.color: Theme.border }
                                MouseArea {
                                    anchors.fill: parent
                                    cursorShape: Qt.PointingHandCursor
                                    onClicked: calRoot.openCalDatePicker(reschedDateField)
                                }
                            }
                            NexoraButton {
                                text: "📅"
                                variant: "secondary"
                                implicitWidth: 34
                                onClicked: calRoot.openCalDatePicker(reschedDateField)
                            }
                        }
                    }
                    ColumnLayout {
                        Layout.preferredWidth: 112
                        spacing: 2
                        Text {
                            text: "Inicio"
                            font.family: Theme.fontBody
                            font.pixelSize: 10
                            font.weight: Font.DemiBold
                            color: Theme.textSecondary
                        }
                        RowLayout {
                            Layout.fillWidth: true
                            spacing: 4
                            TextField {
                                id: reschedStartField
                                Layout.fillWidth: true
                                readOnly: true
                                font.family: Theme.fontMono
                                font.pixelSize: 12
                                color: Theme.textPrimary
                                background: Rectangle { radius: Theme.radiusSm; color: Theme.surfaceSecondary; border.width: 1; border.color: Theme.border }
                                MouseArea {
                                    anchors.fill: parent
                                    cursorShape: Qt.PointingHandCursor
                                    onClicked: calRoot.openCalTimePicker(reschedStartField, "Seleccionar hora de inicio")
                                }
                            }
                            NexoraButton {
                                text: "🕒"
                                variant: "secondary"
                                implicitWidth: 34
                                onClicked: calRoot.openCalTimePicker(reschedStartField, "Seleccionar hora de inicio")
                            }
                        }
                    }
                    ColumnLayout {
                        Layout.preferredWidth: 112
                        spacing: 2
                        Text {
                            text: "Fin"
                            font.family: Theme.fontBody
                            font.pixelSize: 10
                            font.weight: Font.DemiBold
                            color: Theme.textSecondary
                        }
                        RowLayout {
                            Layout.fillWidth: true
                            spacing: 4
                            TextField {
                                id: reschedEndField
                                Layout.fillWidth: true
                                readOnly: true
                                font.family: Theme.fontMono
                                font.pixelSize: 12
                                color: Theme.textPrimary
                                background: Rectangle { radius: Theme.radiusSm; color: Theme.surfaceSecondary; border.width: 1; border.color: Theme.border }
                                MouseArea {
                                    anchors.fill: parent
                                    cursorShape: Qt.PointingHandCursor
                                    onClicked: calRoot.openCalTimePicker(reschedEndField, "Seleccionar hora de fin")
                                }
                            }
                            NexoraButton {
                                text: "🕒"
                                variant: "secondary"
                                implicitWidth: 34
                                onClicked: calRoot.openCalTimePicker(reschedEndField, "Seleccionar hora de fin")
                            }
                        }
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
                    visible: calRoot.selectedOccurrence !== null && !Boolean(calRoot.selectedOccurrence.is_task_session)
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
                    visible: calRoot.selectedOccurrence !== null && !Boolean(calRoot.selectedOccurrence.is_task_session)
                    text: calRoot.rescheduleExpanded ? "Ocultar reprogramación" : "Reprogramar fecha"
                    variant: "secondary"
                    onClicked: calRoot.rescheduleExpanded = !calRoot.rescheduleExpanded
                }

                NexoraButton {
                    visible: calRoot.selectedOccurrence !== null && !calRoot.selectedOccurrence.is_virtual_class && !Boolean(calRoot.selectedOccurrence.is_task_session) && calRoot.selectedOccurrence.source_event_id >= 0
                    text: "Editar"
                    variant: "secondary"
                    onClicked: {
                        var occ = calRoot.selectedOccurrence
                        occurrenceDetailPopup.close()
                        calRoot.openEditEventPopup(occ)
                    }
                }

                NexoraButton {
                    visible: calRoot.selectedOccurrence !== null && !calRoot.selectedOccurrence.is_virtual_class && !Boolean(calRoot.selectedOccurrence.is_task_session) && calRoot.selectedOccurrence.source_event_id >= 0
                    text: (calRoot.selectedOccurrence && Boolean(calRoot.selectedOccurrence.is_recurring)) ? "Eliminar serie" : "Eliminar evento"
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

    // === POPUP 4: Selector visual de Fecha (Calendario) ===
    NexoraPopup {
        id: calDatePickerPopup
        modal: true
        focus: true
        closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutside
        anchors.centerIn: Overlay.overlay
        width: 340
        padding: 18

        Overlay.modal: Rectangle { color: Theme.scrim }

        background: Rectangle {
            color: Theme.surfaceElevated
            radius: Theme.radiusLg
            border.width: 1
            border.color: Theme.border
        }

        contentItem: ColumnLayout {
            spacing: 10

            RowLayout {
                Layout.fillWidth: true
                NexoraButton {
                    text: "‹"
                    variant: "secondary"
                    implicitWidth: 34
                    onClicked: {
                        if (calRoot.pickerMonth === 0) {
                            calRoot.pickerMonth = 11
                            calRoot.pickerYear -= 1
                        } else {
                            calRoot.pickerMonth -= 1
                        }
                    }
                }
                Text {
                    Layout.fillWidth: true
                    horizontalAlignment: Text.AlignHCenter
                    text: calRoot.pickerMonthNames[calRoot.pickerMonth] + " " + calRoot.pickerYear
                    font.family: Theme.fontDisplay
                    font.pixelSize: 14
                    font.weight: Font.Bold
                    color: Theme.textPrimary
                }
                NexoraButton {
                    text: "›"
                    variant: "secondary"
                    implicitWidth: 34
                    onClicked: {
                        if (calRoot.pickerMonth === 11) {
                            calRoot.pickerMonth = 0
                            calRoot.pickerYear += 1
                        } else {
                            calRoot.pickerMonth += 1
                        }
                    }
                }
            }

            RowLayout {
                Layout.fillWidth: true
                spacing: 4
                Repeater {
                    model: calendarVm.monthDayHeaders
                    delegate: Text {
                        required property string modelData
                        Layout.fillWidth: true
                        horizontalAlignment: Text.AlignHCenter
                        text: modelData
                        font.family: Theme.fontBody
                        font.pixelSize: 11
                        font.weight: Font.DemiBold
                        color: Theme.textSecondary
                    }
                }
            }

            GridLayout {
                Layout.fillWidth: true
                columns: 7
                rowSpacing: 4
                columnSpacing: 4

                Repeater {
                    model: calRoot.buildDatePickerCells(
                        calRoot.pickerYear,
                        calRoot.pickerMonth,
                        calendarVm.firstDayOfWeek === "sunday"
                    )
                    delegate: Rectangle {
                        required property var modelData
                        readonly property bool isChosen: calRoot.activeDateTarget !== null && calRoot.activeDateTarget.text === modelData.iso
                        Layout.fillWidth: true
                        height: 32
                        radius: Theme.radiusSm
                        color: isChosen
                               ? Theme.primary
                               : (modelData.isToday
                                  ? Qt.rgba(Theme.info.r, Theme.info.g, Theme.info.b, 0.2)
                                  : Theme.surfaceSecondary)
                        opacity: modelData.inMonth ? 1.0 : 0.45

                        Text {
                            anchors.centerIn: parent
                            text: String(modelData.day)
                            font.family: Theme.fontMono
                            font.pixelSize: 12
                            font.weight: isChosen || modelData.isToday ? Font.Bold : Font.Normal
                            color: isChosen ? "#FFFFFF" : Theme.textPrimary
                        }

                        MouseArea {
                            anchors.fill: parent
                            cursorShape: Qt.PointingHandCursor
                            onClicked: {
                                if (calRoot.activeDateTarget) {
                                    calRoot.activeDateTarget.text = modelData.iso
                                }
                                calDatePickerPopup.close()
                            }
                        }
                    }
                }
            }

            RowLayout {
                Layout.fillWidth: true
                NexoraButton {
                    text: "Hoy"
                    variant: "ghost"
                    onClicked: {
                        var now = new Date()
                        if (calRoot.activeDateTarget) {
                            calRoot.activeDateTarget.text = now.getFullYear() + "-" + calRoot.pad2(now.getMonth() + 1) + "-" + calRoot.pad2(now.getDate())
                        }
                        calDatePickerPopup.close()
                    }
                }
                NexoraButton {
                    visible: calRoot.activeDateTarget === evUntilField
                    text: "Sin límite"
                    variant: "ghost"
                    onClicked: {
                        if (calRoot.activeDateTarget) {
                            calRoot.activeDateTarget.text = ""
                        }
                        calDatePickerPopup.close()
                    }
                }
                Item { Layout.fillWidth: true }
                NexoraButton {
                    text: "Cerrar"
                    variant: "secondary"
                    onClicked: calDatePickerPopup.close()
                }
            }
        }
    }

    // === POPUP 5: Selector con scroll de Hora y Minuto ===
    NexoraPopup {
        id: calTimePickerPopup
        modal: true
        focus: true
        closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutside
        anchors.centerIn: Overlay.overlay
        width: 280
        padding: 18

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
                text: calRoot.activeTimeTitle
                font.family: Theme.fontDisplay
                font.pixelSize: 14
                font.weight: Font.Bold
                color: Theme.textPrimary
            }

            RowLayout {
                Layout.fillWidth: true
                spacing: 10

                ColumnLayout {
                    Layout.fillWidth: true
                    spacing: 4
                    Text {
                        text: "Hora"
                        font.family: Theme.fontBody
                        font.pixelSize: 11
                        font.weight: Font.DemiBold
                        color: Theme.textSecondary
                        Layout.alignment: Qt.AlignHCenter
                    }
                    Rectangle {
                        Layout.fillWidth: true
                        height: 170
                        radius: Theme.radiusSm
                        color: Theme.surfaceSecondary
                        border.width: 1
                        border.color: Theme.border
                        clip: true

                        ListView {
                            id: calHourScrollList
                            anchors.fill: parent
                            anchors.margins: 4
                            model: 24
                            spacing: 2
                            boundsBehavior: Flickable.StopAtBounds
                            ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded }

                            WheelHandler {
                                acceptedDevices: PointerDevice.Mouse | PointerDevice.TouchPad
                                onWheel: function(event) {
                                    var delta = event.angleDelta.y
                                    if (delta === 0) return
                                    var step = (delta / 120.0) * 32
                                    var maxY = Math.max(0, calHourScrollList.contentHeight - calHourScrollList.height)
                                    calHourScrollList.contentY = Math.max(0, Math.min(maxY, calHourScrollList.contentY - step))
                                    event.accepted = true
                                }
                            }
                            delegate: Rectangle {
                                required property int index
                                width: calHourScrollList.width
                                height: 30
                                radius: Theme.radiusSm
                                color: calRoot.pickerHour === index ? Theme.primary : "transparent"

                                Text {
                                    anchors.centerIn: parent
                                    text: calRoot.pad2(index) + " h"
                                    font.family: Theme.fontMono
                                    font.pixelSize: 12
                                    font.weight: calRoot.pickerHour === index ? Font.Bold : Font.Normal
                                    color: calRoot.pickerHour === index ? "#FFFFFF" : Theme.textPrimary
                                }
                                MouseArea {
                                    anchors.fill: parent
                                    cursorShape: Qt.PointingHandCursor
                                    onClicked: calRoot.pickerHour = index
                                }
                            }
                        }
                    }
                }

                ColumnLayout {
                    Layout.fillWidth: true
                    spacing: 4
                    Text {
                        text: "Minuto"
                        font.family: Theme.fontBody
                        font.pixelSize: 11
                        font.weight: Font.DemiBold
                        color: Theme.textSecondary
                        Layout.alignment: Qt.AlignHCenter
                    }
                    Rectangle {
                        Layout.fillWidth: true
                        height: 170
                        radius: Theme.radiusSm
                        color: Theme.surfaceSecondary
                        border.width: 1
                        border.color: Theme.border
                        clip: true

                        ListView {
                            id: calMinuteScrollList
                            anchors.fill: parent
                            anchors.margins: 4
                            model: 60
                            spacing: 2
                            boundsBehavior: Flickable.StopAtBounds
                            ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded }

                            WheelHandler {
                                acceptedDevices: PointerDevice.Mouse | PointerDevice.TouchPad
                                onWheel: function(event) {
                                    var delta = event.angleDelta.y
                                    if (delta === 0) return
                                    var step = (delta / 120.0) * 32
                                    var maxY = Math.max(0, calMinuteScrollList.contentHeight - calMinuteScrollList.height)
                                    calMinuteScrollList.contentY = Math.max(0, Math.min(maxY, calMinuteScrollList.contentY - step))
                                    event.accepted = true
                                }
                            }
                            delegate: Rectangle {
                                required property int index
                                width: calMinuteScrollList.width
                                height: 30
                                radius: Theme.radiusSm
                                color: calRoot.pickerMinute === index ? Theme.primary : "transparent"

                                Text {
                                    anchors.centerIn: parent
                                    text: ":" + calRoot.pad2(index)
                                    font.family: Theme.fontMono
                                    font.pixelSize: 12
                                    font.weight: calRoot.pickerMinute === index ? Font.Bold : Font.Normal
                                    color: calRoot.pickerMinute === index ? "#FFFFFF" : Theme.textPrimary
                                }
                                MouseArea {
                                    anchors.fill: parent
                                    cursorShape: Qt.PointingHandCursor
                                    onClicked: calRoot.pickerMinute = index
                                }
                            }
                        }
                    }
                }
            }

            RowLayout {
                Layout.fillWidth: true
                spacing: 8
                Item { Layout.fillWidth: true }
                NexoraButton {
                    text: "Cancelar"
                    variant: "secondary"
                    onClicked: calTimePickerPopup.close()
                }
                NexoraButton {
                    text: "Aplicar"
                    variant: "primary"
                    onClicked: {
                        if (calRoot.activeTimeTarget) {
                            calRoot.activeTimeTarget.text = calRoot.pad2(calRoot.pickerHour) + ":" + calRoot.pad2(calRoot.pickerMinute)
                        }
                        calTimePickerPopup.close()
                    }
                }
            }
        }
    }
}
