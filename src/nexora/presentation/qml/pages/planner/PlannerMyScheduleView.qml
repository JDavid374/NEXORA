import QtQuick
import QtQuick.Controls
import QtQuick.Dialogs
import QtQuick.Layouts
import themes 1.0
import components 1.0

ColumnLayout {
    id: mySchedRoot

    spacing: Theme.spaceMd

    property int viewMode: 0 // 0 = Semanal, 1 = Diaria, 2 = Detalle y Editor manual
    property string pdfPageFormat: "LETTER"

    readonly property var viewTabs: ["Semanal", "Diaria", "Detalle y Editor manual"]
    readonly property var dayButtons: [
        { day: 1, label: "Lunes" },
        { day: 2, label: "Martes" },
        { day: 3, label: "Miércoles" },
        { day: 4, label: "Jueves" },
        { day: 5, label: "Viernes" },
        { day: 6, label: "Sábado" }
    ]
    readonly property var hourChoices: [6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20, 21, 22]

    function formatHourLabel(h) {
        return (h < 10 ? "0" : "") + h + ":00"
    }

    // Pop-up para crear una asignatura manual / especial (electivas, proyecto de grado, etc.)
    NexoraPopup {
        id: manualSubjectPopup
        parent: Overlay.overlay
        anchors.centerIn: parent
        width: 500
        modal: true
        focus: true
        closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutside
        padding: 20

        property bool hasFixedSchedule: true
        property int day1: 1
        property int startHour1: 14
        property int endHour1: 16
        property bool hasSecondSession: false
        property int day2: 3
        property int startHour2: 14
        property int endHour2: 16

        background: Rectangle {
            radius: Theme.radiusMd
            color: Theme.surfaceElevated
            border.width: 1
            border.color: Theme.border
        }

        ColumnLayout {
            width: parent.width
            spacing: 10

            Text {
                text: "Agregar asignatura manual / especial"
                font.family: Theme.fontDisplay
                font.pixelSize: 16
                font.weight: Font.Bold
                color: Theme.textPrimary
            }

            Text {
                text: "Ideal para electivas o proyecto de grado que no aparecen en el PDF de Academusoft. El código, el nombre y el grupo son obligatorios; el resto puedes completarlo después."
                font.family: Theme.fontBody
                font.pixelSize: 11
                color: Theme.textSecondary
                wrapMode: Text.WordWrap
                Layout.fillWidth: true
            }

            // Obligatorios: Codigo + Nombre
            RowLayout {
                Layout.fillWidth: true
                spacing: 8

                TextField {
                    id: manualCodeInput
                    Layout.preferredWidth: 130
                    placeholderText: "Código * (ej. EL101)"
                    color: Theme.textPrimary
                    placeholderTextColor: Theme.textSecondary
                    font.family: Theme.fontMono
                    font.pixelSize: 12
                    background: Rectangle {
                        radius: Theme.radiusSm; color: Theme.surface
                        border.width: 1; border.color: manualCodeInput.activeFocus ? Theme.focus : Theme.border
                    }
                }

                TextField {
                    id: manualNameInput
                    Layout.fillWidth: true
                    placeholderText: "Nombre de la asignatura *"
                    color: Theme.textPrimary
                    placeholderTextColor: Theme.textSecondary
                    font.family: Theme.fontBody
                    font.pixelSize: 12
                    background: Rectangle {
                        radius: Theme.radiusSm; color: Theme.surface
                        border.width: 1; border.color: manualNameInput.activeFocus ? Theme.focus : Theme.border
                    }
                }
            }

            // Opcionales: Grupo, Docente y Aula
            RowLayout {
                Layout.fillWidth: true
                spacing: 8

                TextField {
                    id: manualGroupInput
                    Layout.preferredWidth: 130
                    placeholderText: "Grupo * (ej. 01)"
                    color: Theme.textPrimary
                    placeholderTextColor: Theme.textSecondary
                    font.family: Theme.fontMono
                    font.pixelSize: 12
                    background: Rectangle {
                        radius: Theme.radiusSm; color: Theme.surface
                        border.width: 1; border.color: manualGroupInput.activeFocus ? Theme.focus : Theme.border
                    }
                }

                TextField {
                    id: manualTeacherInput
                    Layout.fillWidth: true
                    placeholderText: "Docente (opcional)"
                    color: Theme.textPrimary
                    placeholderTextColor: Theme.textSecondary
                    font.family: Theme.fontBody
                    font.pixelSize: 12
                    background: Rectangle {
                        radius: Theme.radiusSm; color: Theme.surface
                        border.width: 1; border.color: manualTeacherInput.activeFocus ? Theme.focus : Theme.border
                    }
                }

                TextField {
                    id: manualRoomInput
                    Layout.preferredWidth: 125
                    placeholderText: "Aula (opcional)"
                    color: Theme.textPrimary
                    placeholderTextColor: Theme.textSecondary
                    font.family: Theme.fontBody
                    font.pixelSize: 12
                    background: Rectangle {
                        radius: Theme.radiusSm; color: Theme.surface
                        border.width: 1; border.color: manualRoomInput.activeFocus ? Theme.focus : Theme.border
                    }
                }
            }

            // Horario fijo opcional
            NexoraCheckBox {
                Layout.fillWidth: true
                text: "Tiene horario semanal definido (desmarca si aún no tiene hora fija)"
                checked: manualSubjectPopup.hasFixedSchedule
                onToggled: manualSubjectPopup.hasFixedSchedule = checked
            }

            RowLayout {
                Layout.fillWidth: true
                spacing: 8
                visible: manualSubjectPopup.hasFixedSchedule

                NexoraComboBox {
                    Layout.fillWidth: true
                    model: mySchedRoot.dayButtons
                    textRole: "label"
                    currentIndex: Math.max(0, manualSubjectPopup.day1 - 1)
                    onActivated: function(idx) { manualSubjectPopup.day1 = mySchedRoot.dayButtons[idx].day }
                }

                NexoraComboBox {
                    Layout.preferredWidth: 105
                    model: mySchedRoot.hourChoices.slice(0, 16)
                    displayText: mySchedRoot.formatHourLabel(manualSubjectPopup.startHour1)
                    currentIndex: Math.max(0, mySchedRoot.hourChoices.indexOf(manualSubjectPopup.startHour1))
                    onActivated: function(idx) {
                        manualSubjectPopup.startHour1 = mySchedRoot.hourChoices[idx]
                        if (manualSubjectPopup.endHour1 <= manualSubjectPopup.startHour1) {
                            manualSubjectPopup.endHour1 = Math.min(22, manualSubjectPopup.startHour1 + 2)
                        }
                    }
                    delegate: ItemDelegate {
                        required property var modelData
                        required property int index
                        width: parent ? parent.width : 105
                        contentItem: Text { text: mySchedRoot.formatHourLabel(parent.modelData); color: Theme.textPrimary; font.family: Theme.fontBody; font.pixelSize: 12; verticalAlignment: Text.AlignVCenter }
                        background: Rectangle { color: parent.highlighted ? Theme.selection : "transparent" }
                    }
                }

                NexoraComboBox {
                    Layout.preferredWidth: 105
                    model: mySchedRoot.hourChoices.slice(1)
                    displayText: mySchedRoot.formatHourLabel(manualSubjectPopup.endHour1)
                    currentIndex: Math.max(0, mySchedRoot.hourChoices.slice(1).indexOf(manualSubjectPopup.endHour1))
                    onActivated: function(idx) { manualSubjectPopup.endHour1 = mySchedRoot.hourChoices.slice(1)[idx] }
                    delegate: ItemDelegate {
                        required property var modelData
                        required property int index
                        width: parent ? parent.width : 105
                        contentItem: Text { text: mySchedRoot.formatHourLabel(parent.modelData); color: Theme.textPrimary; font.family: Theme.fontBody; font.pixelSize: 12; verticalAlignment: Text.AlignVCenter }
                        background: Rectangle { color: parent.highlighted ? Theme.selection : "transparent" }
                    }
                }
            }

            NexoraCheckBox {
                Layout.fillWidth: true
                visible: manualSubjectPopup.hasFixedSchedule
                text: "+ Añadir segunda sesión semanal (opcional)"
                checked: manualSubjectPopup.hasSecondSession
                onToggled: manualSubjectPopup.hasSecondSession = checked
            }

            RowLayout {
                Layout.fillWidth: true
                spacing: 8
                visible: manualSubjectPopup.hasFixedSchedule && manualSubjectPopup.hasSecondSession

                NexoraComboBox {
                    Layout.fillWidth: true
                    model: mySchedRoot.dayButtons
                    textRole: "label"
                    currentIndex: Math.max(0, manualSubjectPopup.day2 - 1)
                    onActivated: function(idx) { manualSubjectPopup.day2 = mySchedRoot.dayButtons[idx].day }
                }

                NexoraComboBox {
                    Layout.preferredWidth: 105
                    model: mySchedRoot.hourChoices.slice(0, 16)
                    displayText: mySchedRoot.formatHourLabel(manualSubjectPopup.startHour2)
                    currentIndex: Math.max(0, mySchedRoot.hourChoices.indexOf(manualSubjectPopup.startHour2))
                    onActivated: function(idx) {
                        manualSubjectPopup.startHour2 = mySchedRoot.hourChoices[idx]
                        if (manualSubjectPopup.endHour2 <= manualSubjectPopup.startHour2) {
                            manualSubjectPopup.endHour2 = Math.min(22, manualSubjectPopup.startHour2 + 2)
                        }
                    }
                    delegate: ItemDelegate {
                        required property var modelData
                        required property int index
                        width: parent ? parent.width : 105
                        contentItem: Text { text: mySchedRoot.formatHourLabel(parent.modelData); color: Theme.textPrimary; font.family: Theme.fontBody; font.pixelSize: 12; verticalAlignment: Text.AlignVCenter }
                        background: Rectangle { color: parent.highlighted ? Theme.selection : "transparent" }
                    }
                }

                NexoraComboBox {
                    Layout.preferredWidth: 105
                    model: mySchedRoot.hourChoices.slice(1)
                    displayText: mySchedRoot.formatHourLabel(manualSubjectPopup.endHour2)
                    currentIndex: Math.max(0, mySchedRoot.hourChoices.slice(1).indexOf(manualSubjectPopup.endHour2))
                    onActivated: function(idx) { manualSubjectPopup.endHour2 = mySchedRoot.hourChoices.slice(1)[idx] }
                    delegate: ItemDelegate {
                        required property var modelData
                        required property int index
                        width: parent ? parent.width : 105
                        contentItem: Text { text: mySchedRoot.formatHourLabel(parent.modelData); color: Theme.textPrimary; font.family: Theme.fontBody; font.pixelSize: 12; verticalAlignment: Text.AlignVCenter }
                        background: Rectangle { color: parent.highlighted ? Theme.selection : "transparent" }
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
                    variant: "ghost"
                    implicitHeight: 34
                    onClicked: manualSubjectPopup.close()
                }

                NexoraButton {
                    text: "Agregar al borrador"
                    variant: "primary"
                    implicitHeight: 34
                    enabled: manualCodeInput.text.trim().length > 0
                             && manualNameInput.text.trim().length > 0
                             && manualGroupInput.text.trim().length > 0
                    onClicked: {
                        myScheduleVm.addManualSubjectToDraft(
                            manualCodeInput.text,
                            manualNameInput.text,
                            manualGroupInput.text,
                            manualSubjectPopup.hasFixedSchedule,
                            manualSubjectPopup.day1,
                            manualSubjectPopup.startHour1,
                            manualSubjectPopup.endHour1,
                            manualSubjectPopup.hasSecondSession,
                            manualSubjectPopup.day2,
                            manualSubjectPopup.startHour2,
                            manualSubjectPopup.endHour2,
                            manualTeacherInput.text,
                            manualRoomInput.text
                        )
                        manualCodeInput.text = ""
                        manualNameInput.text = ""
                        manualGroupInput.text = ""
                        manualTeacherInput.text = ""
                        manualRoomInput.text = ""
                        manualSubjectPopup.close()
                    }
                }
            }
        }
    }

    FileDialog {
        id: exportPdfDialog
        title: "Exportar horario a PDF (Matriz Horas × Días)"
        fileMode: FileDialog.SaveFile
        defaultSuffix: "pdf"
        nameFilters: ["Documento PDF (*.pdf)"]
        onAccepted: {
            myScheduleVm.exportCurrentSchedulePdf(selectedFile.toString(), mySchedRoot.pdfPageFormat)
        }
    }

    // Pop-up de confirmacion antes de eliminar un horario guardado (HALLAZGO-12)
    NexoraPopup {
        id: deleteSchedulePopup
        parent: Overlay.overlay
        anchors.centerIn: parent
        width: 420
        modal: true
        focus: true
        closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutside
        padding: 20

        background: Rectangle {
            radius: Theme.radiusMd
            color: Theme.surfaceElevated
            border.width: 1
            border.color: Theme.border
        }

        ColumnLayout {
            width: parent.width
            spacing: 12

            Text {
                text: "Eliminar horario guardado"
                font.family: Theme.fontDisplay
                font.pixelSize: 16
                font.weight: Font.Bold
                color: Theme.textPrimary
            }

            Text {
                text: "¿Deseas eliminar '" + myScheduleVm.currentScheduleName + "' y todas sus versiones guardadas? Esta acción no se puede deshacer."
                font.family: Theme.fontBody
                font.pixelSize: 12
                color: Theme.textSecondary
                wrapMode: Text.WordWrap
                Layout.fillWidth: true
            }

            RowLayout {
                Layout.fillWidth: true
                spacing: 8
                Item { Layout.fillWidth: true }
                NexoraButton {
                    text: "Cancelar"
                    variant: "secondary"
                    implicitHeight: 34
                    onClicked: deleteSchedulePopup.close()
                }
                NexoraButton {
                    text: "Eliminar"
                    variant: "primary"
                    implicitHeight: 34
                    onClicked: {
                        myScheduleVm.deleteCurrentSchedule()
                        deleteSchedulePopup.close()
                    }
                }
            }
        }
    }

    // Barra superior de horarios guardados, versiones, estado y exportacion PDF
    NexoraCard {
        Layout.fillWidth: true
        title: myScheduleVm.schedules.length > 0
               ? "Mi horario · " + myScheduleVm.currentScheduleName
                 + " (" + myScheduleVm.currentPeriodCode + " · v" + myScheduleVm.selectedVersionNumber + ")"
               : "Mi horario"
        subtitle: myScheduleVm.schedules.length > 0
                  ? "Historial versionado inmutable, editor manual con validación en vivo y exportación corporativa PDF."
                  : "Aún no tienes horarios guardados. Usa 'Creación de horario → Generar horario (HiGHS)' para guardar tu primera opción."

        // Selector de horarios guardados
        Flow {
            Layout.fillWidth: true
            spacing: 6
            visible: myScheduleVm.schedules.length > 0

            Repeater {
                model: myScheduleVm.schedules
                delegate: NexoraButton {
                    required property var modelData
                    readonly property bool isCurrent: myScheduleVm.selectedScheduleId === modelData.id
                    text: modelData.nombre
                          + " [" + modelData.tipo_estado.toUpperCase() + "] · "
                          + modelData.versiones_count + " ver."
                    implicitHeight: 32
                    variant: isCurrent ? "primary" : "secondary"
                    onClicked: myScheduleVm.selectSchedule(modelData.id)
                }
            }
        }

        // Controles de estado, versiones y PDF
        RowLayout {
            Layout.fillWidth: true
            spacing: 8
            visible: myScheduleVm.schedules.length > 0

            Repeater {
                model: mySchedRoot.viewTabs
                delegate: NexoraButton {
                    required property int index
                    required property string modelData
                    text: modelData
                    implicitHeight: 32
                    variant: mySchedRoot.viewMode === index ? "primary" : "ghost"
                    onClicked: mySchedRoot.viewMode = index
                }
            }

            Item { Layout.fillWidth: true }

            NexoraButton {
                text: myScheduleVm.currentScheduleStatus === "matriculado" ? "✓ Matriculado" : "Marcar Matriculado"
                implicitHeight: 32
                variant: myScheduleVm.currentScheduleStatus === "matriculado" ? "primary" : "secondary"
                onClicked: myScheduleVm.setScheduleStatus(
                    myScheduleVm.currentScheduleStatus === "matriculado" ? "planificado" : "matriculado"
                )
            }

            NexoraButton {
                text: "Formato: " + (mySchedRoot.pdfPageFormat === "LETTER" ? "Carta" : "A4")
                implicitHeight: 32
                variant: "ghost"
                onClicked: mySchedRoot.pdfPageFormat = mySchedRoot.pdfPageFormat === "LETTER" ? "A4" : "LETTER"
            }

            NexoraButton {
                text: "Exportar PDF (Matriz)"
                implicitHeight: 32
                variant: "primary"
                enabled: !myScheduleVm.busy
                onClicked: {
                    exportPdfDialog.selectedFile = myScheduleVm.suggestedPdfFileUrl
                    exportPdfDialog.open()
                }
            }

            NexoraButton {
                text: "Eliminar"
                implicitHeight: 32
                variant: "ghost"
                enabled: !myScheduleVm.busy && myScheduleVm.selectedScheduleId > 0
                onClicked: deleteSchedulePopup.open()
            }
        }

        // Selector de versiones del horario actual
        Flow {
            Layout.fillWidth: true
            spacing: 6
            visible: myScheduleVm.versions.length > 0

            Text {
                text: "Versiones:"
                height: 28
                verticalAlignment: Text.AlignVCenter
                font.family: Theme.fontBody
                font.pixelSize: 12
                color: Theme.textSecondary
            }

            Repeater {
                model: myScheduleVm.versions
                delegate: NexoraButton {
                    required property var modelData
                    readonly property bool isSel: myScheduleVm.selectedVersionId === modelData.id
                    text: "v" + modelData.numero_version
                          + (modelData.is_active ? " · Vigente" : "")
                          + (modelData.es_parcial ? " (Parcial)" : "")
                          + " · " + modelData.puntaje.toFixed(0) + "%"
                    implicitHeight: 28
                    variant: isSel ? "primary" : "secondary"
                    onClicked: myScheduleVm.selectVersion(modelData.id)
                }
            }

            NexoraButton {
                text: "Establecer como vigente"
                implicitHeight: 28
                variant: "ghost"
                visible: {
                    for (var i = 0; i < myScheduleVm.versions.length; i++) {
                        if (myScheduleVm.versions[i].id === myScheduleVm.selectedVersionId) {
                            return !myScheduleVm.versions[i].is_active
                        }
                    }
                    return false
                }
                onClicked: myScheduleVm.activateSelectedVersion()
            }
        }
    }

    // Contenido principal con transicion horizontal direccional
    NexoraTabContent {
        Layout.fillWidth: true
        Layout.fillHeight: true
        currentIndex: mySchedRoot.viewMode
        visible: myScheduleVm.schedules.length > 0

        Item {
            anchors.fill: parent

            // === SUBVISTA 0: Vista Semanal (Matriz Horas x Dias) ===
            NexoraCard {
                visible: mySchedRoot.viewMode === 0
                anchors.fill: parent
                title: "Grilla semanal de clases"
                subtitle: "Columnas dinámicas (omite días sin clases), bloques de 2 horas y colores diferenciados por asignatura."

                Flickable {
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    clip: true
                    contentWidth: width
                    contentHeight: weekGridCol.implicitHeight + 12
                    boundsBehavior: Flickable.StopAtBounds

                    ColumnLayout {
                        id: weekGridCol
                        width: parent.width
                        spacing: 5
                        readonly property var grid: myScheduleVm.weeklyGrid

                        RowLayout {
                            Layout.fillWidth: true
                            spacing: 6
                            Text {
                                text: "HORA"
                                Layout.preferredWidth: 96
                                font.family: Theme.fontMono
                                font.pixelSize: 11
                                font.weight: Font.Bold
                                color: Theme.textSecondary
                                horizontalAlignment: Text.AlignHCenter
                            }
                            Repeater {
                                model: weekGridCol.grid.days
                                delegate: Text {
                                    required property var modelData
                                    Layout.fillWidth: true
                                    text: modelData.label.toUpperCase()
                                    font.family: Theme.fontDisplay
                                    font.pixelSize: 12
                                    font.weight: Font.Bold
                                    color: Theme.textPrimary
                                    horizontalAlignment: Text.AlignHCenter
                                }
                            }
                        }

                        Repeater {
                            model: weekGridCol.grid.rows
                            delegate: RowLayout {
                                required property var modelData
                                Layout.fillWidth: true
                                spacing: 6

                                Rectangle {
                                    Layout.preferredWidth: 96
                                    Layout.fillHeight: true
                                    implicitHeight: 74
                                    radius: Theme.radiusSm
                                    color: Theme.surfaceSecondary
                                    Text {
                                        anchors.centerIn: parent
                                        text: modelData.slot_label
                                        font.family: Theme.fontMono
                                        font.pixelSize: 11
                                        font.weight: Font.Bold
                                        color: Theme.textSecondary
                                    }
                                }

                                Repeater {
                                    model: modelData.cells
                                    delegate: Rectangle {
                                        required property var modelData
                                        Layout.fillWidth: true
                                        Layout.fillHeight: true
                                        implicitHeight: Math.max(74, wkCellCol.implicitHeight + 10)
                                        radius: Theme.radiusSm
                                        color: Theme.surface
                                        border.width: 1
                                        border.color: Theme.border

                                        ColumnLayout {
                                            id: wkCellCol
                                            anchors.fill: parent
                                            anchors.margins: 5
                                            spacing: 4

                                            Repeater {
                                                model: modelData
                                                delegate: Rectangle {
                                                    required property var modelData
                                                    Layout.fillWidth: true
                                                    implicitHeight: blkCol.implicitHeight + 10
                                                    radius: 5
                                                    color: Theme.surfaceSecondary
                                                    border.width: 1.5
                                                    border.color: modelData.color

                                                    Rectangle {
                                                        width: 4
                                                        anchors.left: parent.left
                                                        anchors.top: parent.top
                                                        anchors.bottom: parent.bottom
                                                        radius: 4
                                                        color: modelData.color
                                                    }

                                                    ColumnLayout {
                                                        id: blkCol
                                                        anchors.fill: parent
                                                        anchors.leftMargin: 10
                                                        anchors.rightMargin: 6
                                                        anchors.topMargin: 5
                                                        anchors.bottomMargin: 5
                                                        spacing: 2

                                                        Text {
                                                            text: modelData.asignatura_codigo + " · G" + modelData.grupo
                                                            font.family: Theme.fontDisplay
                                                            font.pixelSize: 11
                                                            font.weight: Font.Bold
                                                            color: Theme.textPrimary
                                                            elide: Text.ElideRight
                                                            Layout.fillWidth: true
                                                        }
                                                        Text {
                                                            text: modelData.hora_exacta
                                                            font.family: Theme.fontMono
                                                            font.pixelSize: 10
                                                            font.weight: Font.Bold
                                                            color: Theme.primary
                                                        }
                                                        Text {
                                                            text: modelData.ubicacion + " · " + modelData.docente
                                                            font.family: Theme.fontBody
                                                            font.pixelSize: 10
                                                            color: Theme.textSecondary
                                                            elide: Text.ElideRight
                                                            Layout.fillWidth: true
                                                        }
                                                    }
                                                }
                                            }
                                        }
                                    }
                                }
                            }
                        }
                    }
                }
            }

            // === SUBVISTA 1: Vista Diaria ===
            NexoraCard {
                visible: mySchedRoot.viewMode === 1
                anchors.fill: parent
                title: "Agenda diaria de clases"
                subtitle: "Consulta cronológica con aula, zona geográfica, docente y vigencia de fechas."

                Flow {
                    Layout.fillWidth: true
                    spacing: 6
                    Repeater {
                        model: mySchedRoot.dayButtons
                        delegate: NexoraButton {
                            required property var modelData
                            text: modelData.label
                            implicitHeight: 30
                            variant: myScheduleVm.selectedDay === modelData.day ? "primary" : "secondary"
                            onClicked: myScheduleVm.selectDay(modelData.day)
                        }
                    }
                }

                ListView {
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    clip: true
                    spacing: 8
                    model: myScheduleVm.dailySessions

                    delegate: Rectangle {
                        required property var modelData
                        width: ListView.view.width
                        implicitHeight: dayItemCol.implicitHeight + 18
                        height: implicitHeight
                        radius: Theme.radiusSm
                        color: Theme.surfaceSecondary
                        border.width: 1
                        border.color: Theme.border

                        ColumnLayout {
                            id: dayItemCol
                            anchors.fill: parent
                            anchors.margins: 10
                            spacing: 4

                            RowLayout {
                                Layout.fillWidth: true
                                spacing: 8
                                Text {
                                    text: modelData.hora_exacta
                                    font.family: Theme.fontMono
                                    font.pixelSize: 13
                                    font.weight: Font.Bold
                                    color: Theme.primary
                                }
                                Text {
                                    text: modelData.asignatura_codigo + " · " + modelData.asignatura_nombre
                                    font.family: Theme.fontDisplay
                                    font.pixelSize: 13
                                    font.weight: Font.Bold
                                    color: Theme.textPrimary
                                    Layout.fillWidth: true
                                    elide: Text.ElideRight
                                }
                                NexoraBadge {
                                    text: "G" + modelData.grupo
                                    tone: Theme.plannerAccent
                                }
                                NexoraBadge {
                                    visible: modelData.fijado
                                    text: "FIJADO"
                                    tone: Theme.success
                                }
                            }

                            Text {
                                text: "Docente: " + modelData.docente
                                      + "  |  Ubicación: " + modelData.ubicacion + " [" + modelData.zona + "]"
                                      + "  |  Vigencia: " + modelData.vigencia
                                font.family: Theme.fontBody
                                font.pixelSize: 11
                                color: Theme.textSecondary
                                wrapMode: Text.WordWrap
                                Layout.fillWidth: true
                            }
                        }
                    }
                }
            }

            // === SUBVISTA 2: Detalle y Editor manual versionado con conflictos en vivo ===
            NexoraCard {
                visible: mySchedRoot.viewMode === 2
                anchors.fill: parent
                title: "Editor manual versionado (detección de conflictos en vivo)"
                subtitle: "Cambia grupos, sobrescribe docente o aula, fija materias matriculadas y guarda una nueva versión vN+1 preservando las anteriores."

                // Barra de acciones de borrador
                RowLayout {
                    Layout.fillWidth: true
                    spacing: 8

                    NexoraComboBox {
                        id: addSubjCombo
                        Layout.preferredWidth: 320
                        model: myScheduleVm.addableSubjects
                        textRole: "label"
                        visible: myScheduleVm.addableSubjects.length > 0
                    }

                    NexoraButton {
                        text: "+ Añadir asignatura"
                        implicitHeight: 32
                        variant: "secondary"
                        visible: myScheduleVm.addableSubjects.length > 0
                        onClicked: {
                            if (addSubjCombo.currentIndex >= 0) {
                                myScheduleVm.addSubjectToDraft(myScheduleVm.addableSubjects[addSubjCombo.currentIndex].codigo)
                            }
                        }
                    }

                    NexoraButton {
                        text: "+ Asignatura manual"
                        implicitHeight: 32
                        variant: "secondary"
                        onClicked: manualSubjectPopup.open()
                    }

                    Item { Layout.fillWidth: true }

                    NexoraButton {
                        visible: myScheduleVm.hasDraftChanges
                        text: "Descartar cambios"
                        implicitHeight: 32
                        variant: "ghost"
                        onClicked: myScheduleVm.discardDraftEdit()
                    }

                    NexoraButton {
                        visible: myScheduleVm.hasDraftChanges
                        text: "Guardar nueva versión (v" + (myScheduleVm.selectedVersionNumber + 1) + ")"
                        implicitHeight: 32
                        variant: "primary"
                        enabled: myScheduleVm.liveConflicts.length === 0
                        onClicked: myScheduleVm.commitDraftEdit("Edición manual desde Mi horario")
                    }
                }

                // Alerta roja en vivo ante conflictos + sugerencias de reemplazo en 1 clic
                Rectangle {
                    visible: myScheduleVm.liveConflicts.length > 0
                    Layout.fillWidth: true
                    implicitHeight: confCol.implicitHeight + 16
                    height: implicitHeight
                    radius: Theme.radiusSm
                    color: Qt.rgba(Theme.error.r, Theme.error.g, Theme.error.b, 0.14)
                    border.width: 1.5
                    border.color: Theme.error

                    ColumnLayout {
                        id: confCol
                        anchors.fill: parent
                        anchors.margins: 8
                        spacing: 4

                        Text {
                            text: "⚠ Conflicto horario detectado en vivo (resuelve antes de guardar):"
                            font.family: Theme.fontDisplay
                            font.pixelSize: 12
                            font.weight: Font.Bold
                            color: Theme.error
                        }

                        Repeater {
                            model: myScheduleVm.liveConflicts
                            delegate: Text {
                                required property var modelData
                                text: "• " + modelData.mensaje
                                font.family: Theme.fontBody
                                font.pixelSize: 11
                                color: Theme.textPrimary
                                wrapMode: Text.WordWrap
                                Layout.fillWidth: true
                            }
                        }

                        Flow {
                            Layout.fillWidth: true
                            spacing: 6
                            visible: myScheduleVm.liveSuggestions.length > 0

                            Repeater {
                                model: myScheduleVm.liveSuggestions
                                delegate: NexoraButton {
                                    required property var modelData
                                    text: "Cambiar " + modelData.asignatura_codigo + " → G" + modelData.codigo_canonico
                                    implicitHeight: 26
                                    variant: "secondary"
                                    onClicked: myScheduleVm.swapGroupInDraft(modelData.old_grupo_id, modelData.new_grupo_id)
                                }
                            }
                        }
                    }
                }

                // Lista editable de asignaturas/grupos de la version
                ListView {
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    clip: true
                    spacing: 8
                    model: myScheduleVm.detailedGroups

                    delegate: Rectangle {
                        id: editCard
                        required property var modelData
                        width: ListView.view.width
                        implicitHeight: edCol.implicitHeight + 20
                        height: implicitHeight
                        radius: Theme.radiusSm
                        color: Theme.surfaceSecondary
                        border.width: 1
                        border.color: modelData.es_fijado_matriculado ? Theme.success : Theme.border

                        ColumnLayout {
                            id: edCol
                            anchors.fill: parent
                            anchors.margins: 10
                            spacing: 6

                            RowLayout {
                                Layout.fillWidth: true
                                spacing: 8

                                Text {
                                    text: editCard.modelData.asignatura_codigo + " · " + editCard.modelData.asignatura_nombre
                                    font.family: Theme.fontDisplay
                                    font.pixelSize: 13
                                    font.weight: Font.Bold
                                    color: Theme.textPrimary
                                    Layout.fillWidth: true
                                    elide: Text.ElideRight
                                }
                                NexoraBadge {
                                    text: "G" + editCard.modelData.codigo_canonico + " · " + editCard.modelData.horas_semanales + " h/sem"
                                    tone: Theme.plannerAccent
                                }
                                NexoraButton {
                                    text: editCard.modelData.es_fijado_matriculado ? "✓ Matriculado / Fijado" : "Fijar matriculado"
                                    implicitHeight: 26
                                    variant: editCard.modelData.es_fijado_matriculado ? "primary" : "secondary"
                                    onClicked: myScheduleVm.updateDraftOverride(
                                        editCard.modelData.grupo_id,
                                        docOverrideInput.text,
                                        ubiOverrideInput.text,
                                        editCard.modelData.notas,
                                        !editCard.modelData.es_fijado_matriculado
                                    )
                                }
                                NexoraButton {
                                    text: "Sin cupo → Plan B"
                                    implicitHeight: 26
                                    variant: "secondary"
                                    onClicked: myScheduleVm.triggerPlanBForUnavailableGroup(editCard.modelData.grupo_id)
                                }
                                NexoraButton {
                                    text: "Quitar"
                                    implicitHeight: 26
                                    variant: "danger"
                                    onClicked: myScheduleVm.removeGroupFromDraft(editCard.modelData.grupo_id)
                                }
                            }

                            Text {
                                text: editCard.modelData.sesiones_resumen + "\nDocente base: " + editCard.modelData.docente_base
                                font.family: Theme.fontMono
                                font.pixelSize: 11
                                color: Theme.textSecondary
                                wrapMode: Text.WordWrap
                                Layout.fillWidth: true
                            }

                            // Cambio rapido de grupo entre la oferta del periodo
                            Flow {
                                Layout.fillWidth: true
                                spacing: 4
                                visible: editCard.modelData.alternative_groups.length > 1

                                Text {
                                    text: "Cambiar grupo:"
                                    font.family: Theme.fontBody
                                    font.pixelSize: 11
                                    color: Theme.textSecondary
                                }

                                Repeater {
                                    model: editCard.modelData.alternative_groups
                                    delegate: NexoraButton {
                                        required property var modelData
                                        text: "G" + modelData.codigo_canonico
                                        implicitHeight: 24
                                        variant: modelData.grupo_id === editCard.modelData.grupo_id ? "primary" : "ghost"
                                        onClicked: myScheduleVm.swapGroupInDraft(editCard.modelData.grupo_id, modelData.grupo_id)
                                    }
                                }
                            }

                            // Sobrescritura manual opcional de docente y aula
                            RowLayout {
                                Layout.fillWidth: true
                                spacing: 8

                                TextField {
                                    id: docOverrideInput
                                    Layout.fillWidth: true
                                    text: editCard.modelData.docente_override
                                    placeholderText: "Sobrescribir docente manualmente (opcional)..."
                                    color: Theme.textPrimary
                                    placeholderTextColor: Theme.textSecondary
                                    font.family: Theme.fontBody
                                    font.pixelSize: 11
                                    onEditingFinished: myScheduleVm.updateDraftOverride(
                                        editCard.modelData.grupo_id,
                                        text,
                                        ubiOverrideInput.text,
                                        editCard.modelData.notas,
                                        editCard.modelData.es_fijado_matriculado
                                    )
                                    background: Rectangle {
                                        radius: 4; color: Theme.surface; border.width: 1; border.color: Theme.border
                                    }
                                }

                                TextField {
                                    id: ubiOverrideInput
                                    Layout.fillWidth: true
                                    text: editCard.modelData.ubicacion_override
                                    placeholderText: "Sobrescribir aula / sede manualmente (opcional)..."
                                    color: Theme.textPrimary
                                    placeholderTextColor: Theme.textSecondary
                                    font.family: Theme.fontBody
                                    font.pixelSize: 11
                                    onEditingFinished: myScheduleVm.updateDraftOverride(
                                        editCard.modelData.grupo_id,
                                        docOverrideInput.text,
                                        text,
                                        editCard.modelData.notas,
                                        editCard.modelData.es_fijado_matriculado
                                    )
                                    background: Rectangle {
                                        radius: 4; color: Theme.surface; border.width: 1; border.color: Theme.border
                                    }
                                }
                            }
                        }
                    }
                }
            }
        }
    }
}
