import QtQuick
import QtQuick.Controls
import QtQuick.Dialogs
import QtQuick.Layouts
import themes 1.0
import components 1.0

Item {
    id: root

    property int detailTab: appRouter ? appRouter.getSubTab("tasks:detail") : 0 // 0=Plan, 1=Subtareas/Notas, 2=Adjuntos, 3=Historial
    onDetailTabChanged: {
        if (appRouter)
            appRouter.setSubTab("tasks:detail", detailTab)
    }
    property int editingActivityId: -1
    property string formAttachmentPath: ""
    property string pendingAttachMode: "copia_gestionada"
    property int pendingCloseActivityId: -1
    property string pendingCloseActivityName: ""
    property int pendingExportVersionId: -1
    property int editingStageId: -1
    property int editingInstructionId: -1
    property int deletingStageId: -1
    property string deletingStageTitle: ""
    property int deletingStageJourneysCount: 0
    property var pendingAiCallback: null

    function runWithAiNotice(callbackFn) {
        if (intelligenceVm && intelligenceVm.aiEnabled && intelligenceVm.needsUsageNotice) {
            root.pendingAiCallback = callbackFn
            tasksAiNoticePopup.open()
        } else {
            callbackFn()
        }
    }

    Connections {
        target: tasksVm
        function onAiEstimateReady(minutos, comp, justif) {
            actEstMinField.text = String(minutos)
        }
    }
    readonly property bool viewingHistoricalPlanVersion: Boolean(
        tasksVm.selectedActivity.has_plan
        && tasksVm.selectedActivity.selected_plan_version
        && !tasksVm.selectedActivity.selected_plan_version.is_current
    )
    readonly property bool isCurrentPlanVersion: Boolean(
        tasksVm.selectedActivity.selected_plan_version
        && tasksVm.selectedActivity.selected_plan_version.is_current
    )
    property int pickerYear: (new Date()).getFullYear()
    property int pickerMonth: (new Date()).getMonth() // 0..11
    property int pickerHour: 23
    property int pickerMinute: 59
    readonly property var pickerMonthNames: [
        "Enero", "Febrero", "Marzo", "Abril", "Mayo", "Junio",
        "Julio", "Agosto", "Septiembre", "Octubre", "Noviembre", "Diciembre"
    ]
    readonly property var pickerMinuteChoices: [0, 5, 10, 15, 20, 25, 30, 35, 40, 45, 50, 55, 59]

    function pad2(n) {
        return n < 10 ? ("0" + n) : String(n)
    }

    function openDatePicker() {
        var cur = actDueDateField.text.trim()
        if (cur.length >= 10) {
            var parts = cur.split("-")
            if (parts.length === 3) {
                var py = parseInt(parts[0])
                var pm = parseInt(parts[1]) - 1
                if (!isNaN(py) && !isNaN(pm) && pm >= 0 && pm <= 11) {
                    root.pickerYear = py
                    root.pickerMonth = pm
                }
            }
        } else {
            var now = new Date()
            root.pickerYear = now.getFullYear()
            root.pickerMonth = now.getMonth()
        }
        datePickerPopup.open()
    }

    function openTimePicker() {
        var cur = actDueTimeField.text.trim()
        if (cur.indexOf(":") > 0) {
            var parts = cur.split(":")
            var ph = parseInt(parts[0])
            var pm = parseInt(parts[1])
            if (!isNaN(ph) && ph >= 0 && ph <= 23) root.pickerHour = ph
            if (!isNaN(pm) && pm >= 0 && pm <= 59) root.pickerMinute = pm
        } else {
            var now = new Date()
            root.pickerHour = now.getHours()
            root.pickerMinute = now.getMinutes()
        }
        hourScrollList.positionViewAtIndex(root.pickerHour, ListView.Center)
        minuteScrollList.positionViewAtIndex(root.pickerMinute, ListView.Center)
        timePickerPopup.open()
    }

    function buildDatePickerCells(year, month, startsSunday) {
        var first = new Date(year, month, 1)
        var jsDay = first.getDay() // 0=Dom..6=Sab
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

    readonly property var categoryOptions: [
        "TODAS", "taller", "consulta", "investigacion", "estudio",
        "exposicion", "proyecto", "lectura", "personalizada"
    ]
    readonly property var formCategories: [
        "taller", "consulta", "investigacion", "estudio",
        "exposicion", "proyecto", "lectura", "personalizada"
    ]
    readonly property var priorityOptions: ["TODAS", "baja", "normal", "alta", "critica"]
    readonly property var formPriorities: ["baja", "normal", "alta", "critica"]
    readonly property var overdueOptions: ["TODAS", "a_tiempo", "por_vencer", "vencida"]

    function overdueTone(status) {
        if (status === "vencida") return Theme.error
        if (status === "por_vencer") return Theme.warning
        return Theme.success
    }

    function priorityTone(pri) {
        if (pri === "critica") return Theme.error
        if (pri === "alta") return Theme.warning
        if (pri === "normal") return Theme.info
        return Theme.neutral
    }

    function openEmptyActivityForm() {
        root.editingActivityId = -1
        root.formAttachmentPath = ""
        actNameField.text = ""
        actObjField.text = ""
        actDueDateField.text = ""
        actDueTimeField.text = ""
        actEstMinField.text = "90"
        actNotesField.text = ""
        actSubjectCombo.currentIndex = 0
        actCatCombo.currentIndex = 0
        actPriCombo.currentIndex = 1
        actKeepAttachCheck.checked = false
        actPlanModeCombo.currentIndex = 0
        activityFormPopup.open()
    }

    function openEditActivityForm(act) {
        root.editingActivityId = act.id
        root.formAttachmentPath = ""
        actNameField.text = act.nombre || ""
        actObjField.text = act.objetivos || ""
        actDueDateField.text = act.fecha_entrega || ""
        actDueTimeField.text = act.hora_entrega || ""
        actEstMinField.text = String(act.tiempo_estimado_min || 90)
        actNotesField.text = act.notas || ""
        var catIdx = root.formCategories.indexOf(act.categoria || "taller")
        actCatCombo.currentIndex = catIdx >= 0 ? catIdx : 0
        var priIdx = root.formPriorities.indexOf(act.prioridad || "normal")
        actPriCombo.currentIndex = priIdx >= 0 ? priIdx : 1
        var sIdx = 0
        for (var i = 0; i < tasksVm.subjectsCatalog.length; i++) {
            if (tasksVm.subjectsCatalog[i].id === act.asignatura_id) {
                sIdx = i
                break
            }
        }
        actSubjectCombo.currentIndex = sIdx
        actKeepAttachCheck.checked = false
        actPlanModeCombo.currentIndex = Math.max(0, actPlanModeCombo.planModeOptions.length - 1)
        activityFormPopup.open()
    }

    Connections {
        target: tasksVm
        function onDraftExtracted() {
            var d = tasksVm.extractedDraft
            root.editingActivityId = -1
            root.formAttachmentPath = d.source_path || ""
            actNameField.text = d.nombre || ""
            actObjField.text = d.objetivos || ""
            actDueDateField.text = d.fecha_entrega || ""
            actDueTimeField.text = d.hora_entrega || ""
            actEstMinField.text = d.tiempo_estimado_min || "90"
            actNotesField.text = d.notas_extraccion || ""
            var cIdx = root.formCategories.indexOf(d.categoria || "")
            actCatCombo.currentIndex = cIdx >= 0 ? cIdx : 0
            actPriCombo.currentIndex = 1
            actSubjectCombo.currentIndex = 0
            actKeepAttachCheck.checked = (root.formAttachmentPath.length > 0)
            actPlanModeCombo.currentIndex = 0
            activityFormPopup.open()
        }
    }

    FileDialog {
        id: extractFileDialog
        title: "Seleccionar guía, taller o enunciado (PDF, DOCX, TXT, MD)"
        nameFilters: ["Documentos e imágenes (*.pdf *.docx *.txt *.md *.png *.jpg *.jpeg *.webp *.bmp *.tiff)"]
        onAccepted: tasksVm.extractActivityFromFile(selectedFile.toString())
    }

    FileDialog {
        id: addAttachFileDialog
        title: "Seleccionar archivo adjunto"
        onAccepted: {
            if (tasksVm.selectedActivityId >= 0) {
                tasksVm.addAttachment(
                    tasksVm.selectedActivityId,
                    selectedFile.toString(),
                    root.pendingAttachMode
                )
            }
        }
    }

    FileDialog {
        id: exportPlanPdfDialog
        title: "Exportar Plan de Desarrollo a PDF"
        fileMode: FileDialog.SaveFile
        nameFilters: ["Documento PDF (*.pdf)"]
        onAccepted: {
            if (tasksVm.selectedActivityId >= 0) {
                tasksVm.exportPlanPdf(
                    tasksVm.selectedActivityId,
                    root.pendingExportVersionId,
                    selectedFile.toString(),
                    true,
                    true
                )
            }
        }
    }

    ColumnLayout {
        anchors.fill: parent
        anchors.margins: Theme.spaceLg
        spacing: Theme.spaceMd

        // Barra superior: acciones, vista Lista/Kanban y filtros
        NexoraCard {
            objectName: "tutorialTasksHeader"
            Layout.fillWidth: true
            title: "Tasks · Gestión de actividades y planes de desarrollo"
            subtitle: "Funciona sin conexión · Registro asistido desde archivo, planes por jornadas, reorganización inteligente y exportación PDF"

            RowLayout {
                Layout.fillWidth: true
                spacing: 8

                NexoraButton {
                    Layout.alignment: Qt.AlignBottom
                    text: "+ Nueva actividad"
                    variant: "primary"
                    onClicked: newActivityChoicePopup.open()
                }

                NexoraButton {
                    Layout.alignment: Qt.AlignBottom
                    text: "Lista"
                    variant: tasksVm.viewMode === "list" ? "primary" : "secondary"
                    onClicked: tasksVm.setViewMode("list")
                }

                NexoraButton {
                    Layout.alignment: Qt.AlignBottom
                    text: "Tablero"
                    variant: tasksVm.viewMode === "kanban" ? "primary" : "secondary"
                    onClicked: tasksVm.setViewMode("kanban")
                }

                TextField {
                    Layout.fillWidth: true
                    Layout.alignment: Qt.AlignBottom
                    placeholderText: "Buscar actividad, asignatura u objetivos..."
                    text: tasksVm.searchQuery
                    onTextChanged: tasksVm.setSearchQuery(text)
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

                ColumnLayout {
                    spacing: 2
                    Layout.alignment: Qt.AlignBottom
                    Text {
                        text: "Categoría"
                        font.family: Theme.fontBody
                        font.pixelSize: 10
                        font.weight: Font.Medium
                        color: Theme.textSecondary
                    }
                    NexoraComboBox {
                        Layout.preferredWidth: 130
                        model: root.categoryOptions
                        onActivated: tasksVm.setCategoryFilter(currentText)
                    }
                }

                ColumnLayout {
                    spacing: 2
                    Layout.alignment: Qt.AlignBottom
                    Text {
                        text: "Prioridad"
                        font.family: Theme.fontBody
                        font.pixelSize: 10
                        font.weight: Font.Medium
                        color: Theme.textSecondary
                    }
                    NexoraComboBox {
                        Layout.preferredWidth: 112
                        model: root.priorityOptions
                        onActivated: tasksVm.setPriorityFilter(currentText)
                    }
                }

                ColumnLayout {
                    spacing: 2
                    Layout.alignment: Qt.AlignBottom
                    Text {
                        text: "Vencimiento"
                        font.family: Theme.fontBody
                        font.pixelSize: 10
                        font.weight: Font.Medium
                        color: Theme.textSecondary
                    }
                    NexoraComboBox {
                        Layout.preferredWidth: 120
                        model: root.overdueOptions
                        onActivated: tasksVm.setOverdueFilter(currentText)
                    }
                }

                NexoraBadge {
                    Layout.alignment: Qt.AlignBottom
                    text: "v" + appShell.appVersion
                    tone: Theme.tasksAccent
                }
            }
        }

        // Cuerpo principal: Lista/Kanban (izquierda) + Panel de Detalle y Plan (derecha)
        RowLayout {
            Layout.fillWidth: true
            Layout.fillHeight: true
            spacing: Theme.spaceMd

            // === IZQUIERDA: Vista Lista o Kanban ===
            NexoraCard {
                objectName: "tutorialTasksList"
                Layout.fillWidth: true
                Layout.fillHeight: true
                Layout.minimumWidth: 380

                // Vista LISTA
                ScrollView {
                    visible: tasksVm.viewMode === "list"
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    contentWidth: availableWidth
                    clip: true

                    ColumnLayout {
                        width: parent.width
                        spacing: 8

                        Text {
                            visible: tasksVm.filteredActivities.length === 0
                            text: "No hay actividades registradas que coincidan con los filtros. Pulsa '+ Nueva actividad' para comenzar."
                            font.family: Theme.fontBody
                            font.pixelSize: 12
                            color: Theme.textSecondary
                            wrapMode: Text.WordWrap
                            Layout.fillWidth: true
                            Layout.topMargin: 12
                        }

                        Repeater {
                            model: tasksVm.filteredActivities
                            delegate: Rectangle {
                                required property var modelData
                                readonly property bool isSel: tasksVm.selectedActivityId === modelData.id
                                Layout.fillWidth: true
                                implicitHeight: rowCol.implicitHeight + 18
                                radius: Theme.radiusMd
                                color: isSel
                                       ? Qt.rgba(Theme.primary.r, Theme.primary.g, Theme.primary.b, 0.12)
                                       : Theme.surfaceSecondary
                                border.width: isSel ? 1.5 : 1
                                border.color: isSel ? Theme.primary : Theme.border

                                ColumnLayout {
                                    id: rowCol
                                    anchors.fill: parent
                                    anchors.margins: 10
                                    spacing: 5

                                    RowLayout {
                                        Layout.fillWidth: true
                                        spacing: 8

                                        Text {
                                            text: modelData.nombre
                                            font.family: Theme.fontDisplay
                                            font.pixelSize: 13
                                            font.weight: Font.DemiBold
                                            color: Theme.textPrimary
                                            elide: Text.ElideRight
                                            Layout.fillWidth: true
                                        }

                                        NexoraBadge {
                                            text: modelData.overdue_label
                                            tone: root.overdueTone(modelData.overdue_status)
                                        }

                                        NexoraBadge {
                                            text: modelData.prioridad
                                            tone: root.priorityTone(modelData.prioridad)
                                        }
                                    }

                                    RowLayout {
                                        Layout.fillWidth: true
                                        spacing: 10

                                        Text {
                                            text: modelData.asignatura_label + " · " + modelData.categoria + " · Entrega: " + modelData.fecha_entrega
                                            font.family: Theme.fontBody
                                            font.pixelSize: 11
                                            color: Theme.textSecondary
                                            elide: Text.ElideRight
                                            Layout.fillWidth: true
                                        }

                                        Text {
                                            text: modelData.estado_label + " · " + modelData.plan_version_label + " · " + modelData.progress_percent + "%"
                                            font.family: Theme.fontMono
                                            font.pixelSize: 10
                                            color: Theme.primary
                                        }
                                    }
                                }

                                MouseArea {
                                    anchors.fill: parent
                                    cursorShape: Qt.PointingHandCursor
                                    onClicked: tasksVm.selectActivity(modelData.id)
                                }
                            }
                        }
                    }
                }

                // Vista KANBAN (3 columnas: Pendiente | En desarrollo | Finalizado)
                RowLayout {
                    visible: tasksVm.viewMode === "kanban"
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    spacing: 10

                    Repeater {
                        model: [
                            { title: "Pendiente", items: tasksVm.kanbanPending, tone: Theme.neutral },
                            { title: "En desarrollo", items: tasksVm.kanbanInProgress, tone: Theme.primary },
                            { title: "Finalizado", items: tasksVm.kanbanCompleted, tone: Theme.success }
                        ]
                        delegate: Rectangle {
                            required property var modelData
                            Layout.fillWidth: true
                            Layout.fillHeight: true
                            radius: Theme.radiusMd
                            color: Theme.surfaceSecondary
                            border.width: 1
                            border.color: Theme.border

                            ColumnLayout {
                                anchors.fill: parent
                                anchors.margins: 8
                                spacing: 8

                                RowLayout {
                                    Layout.fillWidth: true
                                    Text {
                                        text: modelData.title + " (" + modelData.items.length + ")"
                                        font.family: Theme.fontDisplay
                                        font.pixelSize: 13
                                        font.weight: Font.Bold
                                        color: Theme.textPrimary
                                        Layout.fillWidth: true
                                    }
                                }

                                ScrollView {
                                    Layout.fillWidth: true
                                    Layout.fillHeight: true
                                    contentWidth: availableWidth
                                    clip: true

                                    ColumnLayout {
                                        width: parent.width
                                        spacing: 6

                                        Repeater {
                                            model: modelData.items
                                            delegate: Rectangle {
                                                required property var modelData
                                                readonly property bool isSel: tasksVm.selectedActivityId === modelData.id
                                                Layout.fillWidth: true
                                                implicitHeight: kCol.implicitHeight + 14
                                                radius: Theme.radiusSm
                                                color: Theme.surface
                                                border.width: isSel ? 1.5 : 1
                                                border.color: isSel ? Theme.primary : Theme.border

                                                ColumnLayout {
                                                    id: kCol
                                                    anchors.fill: parent
                                                    anchors.margins: 8
                                                    spacing: 4

                                                    Text {
                                                        text: modelData.nombre
                                                        font.family: Theme.fontBody
                                                        font.pixelSize: 12
                                                        font.weight: Font.DemiBold
                                                        color: Theme.textPrimary
                                                        wrapMode: Text.WordWrap
                                                        Layout.fillWidth: true
                                                    }
                                                    Text {
                                                        text: modelData.fecha_entrega + " · " + modelData.overdue_label + " · " + modelData.progress_percent + "%"
                                                        font.family: Theme.fontMono
                                                        font.pixelSize: 10
                                                        color: root.overdueTone(modelData.overdue_status)
                                                    }
                                                }

                                                MouseArea {
                                                    anchors.fill: parent
                                                    cursorShape: Qt.PointingHandCursor
                                                    onClicked: tasksVm.selectActivity(modelData.id)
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

            // === DERECHA: Detalle de Actividad, Plan de Desarrollo, Adjuntos e Historial ===
            NexoraCard {
                objectName: "tutorialTasksDetail"
                Layout.fillWidth: false
                Layout.fillHeight: true
                Layout.preferredWidth: 480
                Layout.minimumWidth: 420
                Layout.maximumWidth: 540
                title: tasksVm.selectedActivityId >= 0 ? (tasksVm.selectedActivity.nombre || "Actividad") : "Detalle de actividad"
                subtitle: tasksVm.selectedActivityId >= 0
                          ? ((tasksVm.selectedActivity.asignatura_label || "") + " · Entrega real: " + (tasksVm.selectedActivity.fecha_entrega || ""))
                          : "Selecciona una actividad para ver su plan, subtareas y adjuntos"

                ColumnLayout {
                    visible: tasksVm.selectedActivityId >= 0
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    spacing: 8

                    // Estados y acciones rapidas de actividad
                    Flow {
                        Layout.fillWidth: true
                        spacing: 6

                        NexoraButton {
                            text: "Pendiente"
                            variant: tasksVm.selectedActivity.estado === "pendiente" ? "primary" : "secondary"
                            onClicked: tasksVm.changeActivityStatus(tasksVm.selectedActivityId, "pendiente", false, "Cambio manual")
                        }
                        NexoraButton {
                            text: "En desarrollo"
                            variant: tasksVm.selectedActivity.estado === "en_desarrollo" ? "primary" : "secondary"
                            onClicked: tasksVm.changeActivityStatus(tasksVm.selectedActivityId, "en_desarrollo", false, "Inicio manual")
                        }
                        NexoraButton {
                            text: "Finalizado"
                            variant: tasksVm.selectedActivity.estado === "finalizado" ? "primary" : "secondary"
                            onClicked: {
                                if (tasksVm.selectedActivity.estado === "finalizado") return
                                root.pendingCloseActivityId = tasksVm.selectedActivityId
                                root.pendingCloseActivityName = tasksVm.selectedActivity.nombre || ""
                                confirmClosePopup.open()
                            }
                        }
                        NexoraButton {
                            text: "+30m"
                            variant: "ghost"
                            enabled: !root.viewingHistoricalPlanVersion
                            onClicked: tasksVm.logTime(tasksVm.selectedActivityId, 30, -1)
                        }
                        NexoraButton {
                            text: "Editar actividad"
                            variant: "secondary"
                            onClicked: root.openEditActivityForm(tasksVm.selectedActivity)
                        }
                        NexoraButton {
                            text: "Eliminar"
                            variant: "danger"
                            onClicked: tasksVm.deleteActivity(tasksVm.selectedActivityId)
                        }
                    }

                    // Sub-pestanas del panel de detalle
                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 6

                        NexoraButton {
                            text: "Plan"
                            variant: root.detailTab === 0 ? "primary" : "ghost"
                            onClicked: root.detailTab = 0
                        }
                        NexoraButton {
                            text: "Subtareas (" + (tasksVm.selectedActivity.subtasks_total || 0) + ")"
                            variant: root.detailTab === 1 ? "primary" : "ghost"
                            onClicked: root.detailTab = 1
                        }
                        NexoraButton {
                            text: "Adjuntos (" + (tasksVm.selectedActivity.attachments_count || 0) + ")"
                            variant: root.detailTab === 2 ? "primary" : "ghost"
                            onClicked: root.detailTab = 2
                        }
                        NexoraButton {
                            text: "Historial"
                            variant: root.detailTab === 3 ? "primary" : "ghost"
                            onClicked: root.detailTab = 3
                        }
                    }

                    // TAB 0: Plan de Desarrollo versionado
                    ScrollView {
                        visible: root.detailTab === 0
                        Layout.fillWidth: true
                        Layout.fillHeight: true
                        contentWidth: availableWidth
                        clip: true

                        ColumnLayout {
                            width: parent.width
                            spacing: 8

                            // Si aun no tiene plan
                            ColumnLayout {
                                visible: !tasksVm.selectedActivity.has_plan
                                Layout.fillWidth: true
                                spacing: 8
                                Text {
                                    Layout.fillWidth: true
                                    text: "Esta actividad aún no tiene un plan de desarrollo. Puedes generarlo automáticamente sin conexión o apoyarte en la IA si la tienes activada; tus horarios siempre se organizan de forma segura."
                                    font.family: Theme.fontBody
                                    font.pixelSize: 12
                                    color: Theme.textSecondary
                                    wrapMode: Text.WordWrap
                                }
                                NexoraCheckBox {
                                    id: genPlanUseAiCheck
                                    visible: intelligenceVm.aiEnabled
                                    text: "Procesar / generar estructura del plan con IA"
                                    checked: false
                                }
                                NexoraButton {
                                    text: (intelligenceVm.aiEnabled && genPlanUseAiCheck.checked)
                                          ? "Generar plan con IA"
                                          : "Generar plan de desarrollo"
                                    variant: "primary"
                                    enabled: !tasksVm.busy
                                    onClicked: {
                                        var aid = tasksVm.selectedActivityId
                                        var useAi = Boolean(intelligenceVm.aiEnabled && genPlanUseAiCheck.checked)
                                        if (useAi) {
                                            root.runWithAiNotice(function() {
                                                tasksVm.generatePlanWithAi(aid, true)
                                            })
                                        } else {
                                            tasksVm.generatePlan(aid)
                                        }
                                    }
                                }
                            }

                            // Si ya tiene plan: selector de versiones, reorganizar y exportar PDF
                            ColumnLayout {
                                visible: Boolean(tasksVm.selectedActivity.has_plan)
                                Layout.fillWidth: true
                                spacing: 8
                                onVisibleChanged: {
                                    if (visible && appShell) {
                                        appShell.requestTutorialIfNeeded("tasks_plan")
                                    }
                                }

                                Flow {
                                    objectName: "tutorialTasksPlanVersions"
                                    Layout.fillWidth: true
                                    spacing: 6
                                    Repeater {
                                        model: tasksVm.selectedActivity.plan_versions || []
                                        delegate: NexoraButton {
                                            required property var modelData
                                            text: modelData.label
                                            variant: (tasksVm.selectedActivity.selected_plan_version && tasksVm.selectedActivity.selected_plan_version.id === modelData.id) ? "primary" : "secondary"
                                            onClicked: tasksVm.selectPlanVersion(modelData.id)
                                        }
                                    }
                                }

                                RowLayout {
                                    objectName: "tutorialTasksPlanButtons"
                                    Layout.fillWidth: true
                                    spacing: 6

                                    NexoraButton {
                                        text: "Reorganizar plan"
                                        variant: "secondary"
                                        enabled: !tasksVm.busy && !root.viewingHistoricalPlanVersion
                                        onClicked: {
                                            reorgReasonField.text = "Ajuste de disponibilidad y avances"
                                            reorgMinutesField.text = "0"
                                            reorgNotesField.text = ""
                                            reorgQuickProgressBox.checkedJourneyIds = []
                                            reorgQuickProgressBox.checkedInstructionIds = []
                                            reorganizePlanPopup.open()
                                        }
                                    }

                                    NexoraButton {
                                        text: "Exportar PDF"
                                        variant: "primary"
                                        enabled: !tasksVm.busy
                                        onClicked: {
                                            var sv = tasksVm.selectedActivity.selected_plan_version
                                            root.pendingExportVersionId = sv ? sv.id : -1
                                            exportPlanPdfDialog.currentFile = tasksVm.suggestedPlanPdfFilename(
                                                tasksVm.selectedActivityId,
                                                root.pendingExportVersionId
                                            )
                                            exportPlanPdfDialog.open()
                                        }
                                    }
                                }

                                Text {
                                    Layout.fillWidth: true
                                    visible: Boolean(tasksVm.selectedActivity.selected_plan_version)
                                    text: tasksVm.selectedActivity.selected_plan_version
                                          ? ("Meta interna: " + tasksVm.selectedActivity.selected_plan_version.fecha_meta
                                             + " (margen " + tasksVm.selectedActivity.selected_plan_version.margen_dias + "d) · "
                                             + "Est.: " + (tasksVm.selectedActivity.selected_plan_version.esfuerzo_estimado_min || 0) + "m · "
                                             + "Prog.: " + (tasksVm.selectedActivity.selected_plan_version.esfuerzo_programado_min || 0) + "m · "
                                             + "Ejec.: " + (tasksVm.selectedActivity.selected_plan_version.esfuerzo_ejecutado_min || 0) + "m · "
                                             + "Pend.: " + (tasksVm.selectedActivity.selected_plan_version.esfuerzo_pendiente_min || 0) + "m")
                                          : ""
                                    font.family: Theme.fontMono
                                    font.pixelSize: 11
                                    color: Theme.textSecondary
                                    wrapMode: Text.WordWrap
                                }

                                // Banner de solo lectura cuando se consulta una version historica (A3-02)
                                Rectangle {
                                    Layout.fillWidth: true
                                    visible: Boolean(
                                        tasksVm.selectedActivity.selected_plan_version
                                        && !tasksVm.selectedActivity.selected_plan_version.is_current
                                    )
                                    implicitHeight: histWarnTxt.implicitHeight + 12
                                    radius: Theme.radiusSm
                                    color: Qt.rgba(Theme.warning.r, Theme.warning.g, Theme.warning.b, 0.14)
                                    border.width: 1
                                    border.color: Theme.warning

                                    Text {
                                        id: histWarnTxt
                                        anchors.fill: parent
                                        anchors.margins: 6
                                        text: "Versión histórica (solo consulta y exportación PDF). Cambia a la versión vigente para registrar avances o editar el plan."
                                        font.family: Theme.fontBody
                                        font.pixelSize: 11
                                        font.weight: Font.DemiBold
                                        color: Theme.textPrimary
                                        wrapMode: Text.WordWrap
                                    }
                                }

                                // Aviso explicito de esfuerzo pendiente sin horario asignado (A3-01)
                                Rectangle {
                                    Layout.fillWidth: true
                                    visible: Boolean(
                                        tasksVm.selectedActivity.selected_plan_version
                                        && (tasksVm.selectedActivity.selected_plan_version.esfuerzo_sin_horario_min || 0) > 0
                                    )
                                    implicitHeight: unschedWarnTxt.implicitHeight + 12
                                    radius: Theme.radiusSm
                                    color: Qt.rgba(Theme.warning.r, Theme.warning.g, Theme.warning.b, 0.12)
                                    border.width: 1
                                    border.color: Theme.warning

                                    Text {
                                        id: unschedWarnTxt
                                        anchors.fill: parent
                                        anchors.margins: 6
                                        text: "Esfuerzo pendiente sin bloque horario: "
                                              + ((tasksVm.selectedActivity.selected_plan_version && tasksVm.selectedActivity.selected_plan_version.esfuerzo_sin_horario_min) || 0)
                                              + " min conservados en el plan. Ajusta tu disponibilidad o usa «Reorganizar plan» para programarlos."
                                        font.family: Theme.fontBody
                                        font.pixelSize: 11
                                        color: Theme.textPrimary
                                        wrapMode: Text.WordWrap
                                    }
                                }

                                // Etapas del plan con edicion controlada en version vigente (A3-10)
                                ColumnLayout {
                                    Layout.fillWidth: true
                                    spacing: 4
                                    visible: Boolean(tasksVm.selectedActivity.selected_plan_version)

                                    RowLayout {
                                        Layout.fillWidth: true
                                        spacing: 6
                                        Text {
                                            text: "Etapas del plan"
                                            font.family: Theme.fontBody
                                            font.pixelSize: 11
                                            font.weight: Font.DemiBold
                                            color: Theme.textSecondary
                                            Layout.fillWidth: true
                                        }
                                        TextField {
                                            id: newStageField
                                            visible: Boolean(tasksVm.selectedActivity.selected_plan_version && tasksVm.selectedActivity.selected_plan_version.is_current)
                                            Layout.preferredWidth: 160
                                            placeholderText: "Nueva etapa..."
                                            font.family: Theme.fontBody
                                            font.pixelSize: 11
                                            color: Theme.textPrimary
                                            placeholderTextColor: Theme.textSecondary
                                            background: Rectangle { radius: Theme.radiusSm; color: Theme.surfaceSecondary; border.width: 1; border.color: Theme.border }
                                        }
                                        NexoraButton {
                                            visible: Boolean(tasksVm.selectedActivity.selected_plan_version && tasksVm.selectedActivity.selected_plan_version.is_current)
                                            text: "+ Etapa"
                                            variant: "ghost"
                                            onClicked: {
                                                if (newStageField.text.trim().length > 0) {
                                                    tasksVm.addPlanStage(tasksVm.selectedActivityId, newStageField.text.trim(), "", "")
                                                    newStageField.text = ""
                                                }
                                            }
                                        }
                                    }

                                    Repeater {
                                        model: (tasksVm.selectedActivity.selected_plan_version && tasksVm.selectedActivity.selected_plan_version.etapas) || []
                                        delegate: Rectangle {
                                            required property var modelData
                                            Layout.fillWidth: true
                                            implicitHeight: stRow.implicitHeight + 8
                                            radius: Theme.radiusSm
                                            color: Theme.surfaceSecondary
                                            border.width: 1
                                            border.color: Theme.border

                                            RowLayout {
                                                id: stRow
                                                anchors.fill: parent
                                                anchors.margins: 4
                                                spacing: 6
                                                ColumnLayout {
                                                    Layout.fillWidth: true
                                                    spacing: 1
                                                    Text {
                                                        text: "E" + modelData.orden + " · " + modelData.titulo
                                                              + (modelData.journeys_count > 0 ? (" (" + modelData.journeys_count + " j.)") : "")
                                                        font.family: Theme.fontBody
                                                        font.pixelSize: 11
                                                        font.weight: Font.DemiBold
                                                        color: Theme.textPrimary
                                                        elide: Text.ElideRight
                                                        Layout.fillWidth: true
                                                    }
                                                    Text {
                                                        visible: (modelData.descripcion || "").length > 0 || (modelData.resultado_esperado || "").length > 0
                                                        text: ((modelData.descripcion || "").length > 0 ? modelData.descripcion : "")
                                                              + ((modelData.descripcion || "").length > 0 && (modelData.resultado_esperado || "").length > 0 ? " · " : "")
                                                              + ((modelData.resultado_esperado || "").length > 0 ? ("Resultado: " + modelData.resultado_esperado) : "")
                                                        font.family: Theme.fontBody
                                                        font.pixelSize: 10
                                                        color: Theme.textSecondary
                                                        elide: Text.ElideRight
                                                        Layout.fillWidth: true
                                                    }
                                                }
                                                NexoraButton {
                                                    visible: Boolean(tasksVm.selectedActivity.selected_plan_version && tasksVm.selectedActivity.selected_plan_version.is_current)
                                                    text: "Editar"
                                                    variant: "ghost"
                                                    onClicked: {
                                                        root.editingStageId = modelData.id
                                                        editStageTitleField.text = modelData.titulo || ""
                                                        editStageDescField.text = modelData.descripcion || ""
                                                        editStageResultField.text = modelData.resultado_esperado || ""
                                                        editStagePopup.open()
                                                    }
                                                }
                                                NexoraButton {
                                                    visible: Boolean(tasksVm.selectedActivity.selected_plan_version && tasksVm.selectedActivity.selected_plan_version.is_current)
                                                    text: "×"
                                                    variant: "ghost"
                                                    onClicked: {
                                                        if ((modelData.journeys_count || 0) > 0) {
                                                            root.deletingStageId = modelData.id
                                                            root.deletingStageTitle = modelData.titulo || ""
                                                            root.deletingStageJourneysCount = modelData.journeys_count || 0
                                                            deleteStageReassignPopup.open()
                                                        } else {
                                                            tasksVm.deletePlanStage(modelData.id)
                                                        }
                                                    }
                                                }
                                            }
                                        }
                                    }
                                }

                                // Bloque desde Jornada actual + listado de jornadas (objetivo de auto-scroll del tutorial)
                                ColumnLayout {
                                    objectName: "tutorialTasksPlanCurrentJourney"
                                    Layout.fillWidth: true
                                    spacing: 8

                                // Indicador de jornada actual del plan
                                Rectangle {
                                    Layout.fillWidth: true
                                    visible: Boolean(
                                        tasksVm.selectedActivity.selected_plan_version
                                        && (tasksVm.selectedActivity.selected_plan_version.current_journey_banner || "").length > 0
                                    )
                                    implicitHeight: curJBannerText.implicitHeight + 12
                                    radius: Theme.radiusSm
                                    color: tasksVm.selectedActivity.selected_plan_version && tasksVm.selectedActivity.selected_plan_version.all_journeys_completed
                                           ? Qt.rgba(Theme.success.r, Theme.success.g, Theme.success.b, 0.14)
                                           : Qt.rgba(Theme.primary.r, Theme.primary.g, Theme.primary.b, 0.12)
                                    border.width: 1
                                    border.color: tasksVm.selectedActivity.selected_plan_version && tasksVm.selectedActivity.selected_plan_version.all_journeys_completed
                                                  ? Theme.success
                                                  : Theme.primary

                                    Text {
                                        id: curJBannerText
                                        anchors.fill: parent
                                        anchors.margins: 6
                                        text: (tasksVm.selectedActivity.selected_plan_version && tasksVm.selectedActivity.selected_plan_version.current_journey_banner) || ""
                                        font.family: Theme.fontBody
                                        font.pixelSize: 11
                                        font.weight: Font.DemiBold
                                        color: Theme.textPrimary
                                        wrapMode: Text.WordWrap
                                    }
                                }

                                Repeater {
                                    model: (tasksVm.selectedActivity.selected_plan_version && tasksVm.selectedActivity.selected_plan_version.jornadas) || []
                                    delegate: Rectangle {
                                        required property var modelData
                                        readonly property string liveJourneyEstado: (tasksVm.journeyStateMap && tasksVm.journeyStateMap[String(modelData.id)])
                                                                                    ? tasksVm.journeyStateMap[String(modelData.id)]
                                                                                    : modelData.estado
                                        Layout.fillWidth: true
                                        implicitHeight: jCol.implicitHeight + 16
                                        radius: Theme.radiusSm
                                        color: modelData.is_current
                                               ? Qt.rgba(Theme.primary.r, Theme.primary.g, Theme.primary.b, 0.08)
                                               : Theme.surfaceSecondary
                                        border.width: modelData.is_current ? 2 : 1
                                        border.color: liveJourneyEstado === "completada"
                                                      ? Theme.success
                                                      : (modelData.is_current ? Theme.primary : Theme.border)

                                        ColumnLayout {
                                            id: jCol
                                            anchors.fill: parent
                                            anchors.margins: 8
                                            spacing: 5

                                            RowLayout {
                                                Layout.fillWidth: true
                                                spacing: 6
                                                Text {
                                                    text: "J" + modelData.orden + " · " + modelData.titulo
                                                    font.family: Theme.fontBody
                                                    font.pixelSize: 12
                                                    font.weight: Font.DemiBold
                                                    color: Theme.textPrimary
                                                    elide: Text.ElideRight
                                                    Layout.fillWidth: true
                                                }
                                                NexoraBadge {
                                                    visible: Boolean(modelData.is_current)
                                                    text: "Jornada actual"
                                                    tone: Theme.primary
                                                }
                                                NexoraBadge {
                                                    text: liveJourneyEstado
                                                    tone: liveJourneyEstado === "completada"
                                                          ? Theme.success
                                                          : (liveJourneyEstado === "en_desarrollo" ? Theme.primary : Theme.info)
                                                }
                                            }

                                            RowLayout {
                                                Layout.fillWidth: true
                                                spacing: 6
                                                Text {
                                                    text: modelData.horario_label + " · Est. " + modelData.duracion_estimada_min + "m"
                                                          + (modelData.esfuerzo_sin_horario_min > 0 ? (" (sin horario: " + modelData.esfuerzo_sin_horario_min + "m)") : "")
                                                          + (modelData.tiempo_real_min > 0 ? (" · Real: " + modelData.tiempo_real_min + "m") : "")
                                                    font.family: Theme.fontMono
                                                    font.pixelSize: 10
                                                    color: Theme.textSecondary
                                                    Layout.fillWidth: true
                                                }
                                                NexoraButton {
                                                    visible: (modelData.fecha_sugerida || "").length > 0
                                                    text: "Ver en Calendario"
                                                    variant: "ghost"
                                                    onClicked: tasksVm.jumpToCalendarDate(modelData.fecha_sugerida)
                                                }
                                            }

                                            NexoraCheckBox {
                                                visible: (modelData.instrucciones || []).length > 0
                                                text: "Marcar todas como completadas"
                                                enabled: root.isCurrentPlanVersion
                                                onToggled: tasksVm.toggleAllJourneyInstructions(modelData.id, checked)
                                                Binding on checked {
                                                    value: (modelData.instrucciones || []).length > 0 && (modelData.instrucciones || []).every(function(ins) {
                                                        var m = tasksVm.instructionCompletionMap
                                                        var k = String(ins.id)
                                                        return m && (k in m) ? Boolean(m[k]) : Boolean(ins.completada)
                                                    })
                                                    restoreMode: Binding.RestoreNone
                                                }
                                            }

                                            Repeater {
                                                model: modelData.instrucciones || []
                                                delegate: RowLayout {
                                                    required property var modelData
                                                    Layout.fillWidth: true
                                                    spacing: 4
                                                    NexoraCheckBox {
                                                        Layout.fillWidth: true
                                                        text: modelData.contenido
                                                        enabled: root.isCurrentPlanVersion
                                                        onToggled: tasksVm.toggleInstruction(modelData.id, checked)
                                                        Binding on checked {
                                                            value: {
                                                                var m = tasksVm.instructionCompletionMap
                                                                var k = String(modelData.id)
                                                                return m && (k in m) ? Boolean(m[k]) : Boolean(modelData.completada)
                                                            }
                                                            restoreMode: Binding.RestoreNone
                                                        }
                                                    }
                                                    NexoraButton {
                                                        visible: root.isCurrentPlanVersion
                                                        text: "Editar"
                                                        variant: "ghost"
                                                        onClicked: {
                                                            root.editingInstructionId = modelData.id
                                                            editInstructionField.text = modelData.contenido || ""
                                                            editInstructionPopup.open()
                                                        }
                                                    }
                                                    NexoraButton {
                                                        visible: root.isCurrentPlanVersion
                                                        text: "×"
                                                        variant: "ghost"
                                                        onClicked: tasksVm.deletePlanInstruction(modelData.id)
                                                    }
                                                }
                                            }

                                            RowLayout {
                                                Layout.fillWidth: true
                                                spacing: 6
                                                visible: Boolean(tasksVm.selectedActivity.selected_plan_version && tasksVm.selectedActivity.selected_plan_version.is_current)
                                                TextField {
                                                    id: newInsField
                                                    Layout.fillWidth: true
                                                    placeholderText: "Añadir instrucción a esta jornada..."
                                                    font.family: Theme.fontBody
                                                    font.pixelSize: 11
                                                    color: Theme.textPrimary
                                                    placeholderTextColor: Theme.textSecondary
                                                    background: Rectangle { radius: Theme.radiusSm; color: Theme.surface; border.width: 1; border.color: Theme.border }
                                                }
                                                NexoraButton {
                                                    text: "+ Ítem"
                                                    variant: "ghost"
                                                    onClicked: {
                                                        if (newInsField.text.trim().length > 0) {
                                                            tasksVm.addPlanInstruction(modelData.id, newInsField.text.trim())
                                                            newInsField.text = ""
                                                        }
                                                    }
                                                }
                                            }

                                            RowLayout {
                                                Layout.fillWidth: true
                                                spacing: 6
                                                visible: Boolean(tasksVm.selectedActivity.selected_plan_version && tasksVm.selectedActivity.selected_plan_version.is_current)
                                                NexoraButton {
                                                    visible: modelData.estado !== "completada" && !modelData.is_current
                                                    text: "Ubicarse aquí"
                                                    variant: "ghost"
                                                    onClicked: tasksVm.setActiveJourney(tasksVm.selectedActivityId, modelData.id)
                                                }
                                                NexoraButton {
                                                    visible: modelData.estado !== "completada"
                                                    text: "Completar jornada"
                                                    variant: "secondary"
                                                    onClicked: tasksVm.setJourneyStatus(modelData.id, "completada", 0)
                                                }
                                                NexoraButton {
                                                    text: "+15m"
                                                    variant: "ghost"
                                                    onClicked: tasksVm.logTime(tasksVm.selectedActivityId, 15, modelData.id)
                                                }
                                            }
                                        }
                                    }
                                }
                                }
                            }
                        }
                    }

                    // TAB 1: Subtareas y Notas
                    ScrollView {
                        visible: root.detailTab === 1
                        Layout.fillWidth: true
                        Layout.fillHeight: true
                        contentWidth: availableWidth
                        clip: true

                        ColumnLayout {
                            width: parent.width
                            spacing: 8

                            RowLayout {
                                Layout.fillWidth: true
                                spacing: 6
                                TextField {
                                    id: newSubtaskField
                                    Layout.fillWidth: true
                                    placeholderText: "Nueva subtarea..."
                                    font.family: Theme.fontBody
                                    font.pixelSize: 12
                                    color: Theme.textPrimary
                                    placeholderTextColor: Theme.textSecondary
                                    background: Rectangle { radius: Theme.radiusSm; color: Theme.surfaceSecondary; border.width: 1; border.color: Theme.border }
                                }
                                NexoraButton {
                                    text: "Añadir"
                                    variant: "primary"
                                    onClicked: {
                                        if (newSubtaskField.text.trim().length > 0) {
                                            tasksVm.addSubtask(tasksVm.selectedActivityId, newSubtaskField.text)
                                            newSubtaskField.text = ""
                                        }
                                    }
                                }
                            }

                            Repeater {
                                model: tasksVm.selectedActivity.subtareas || []
                                delegate: RowLayout {
                                    required property var modelData
                                    Layout.fillWidth: true
                                    NexoraCheckBox {
                                        Layout.fillWidth: true
                                        text: modelData.titulo
                                        checked: Boolean(modelData.completada)
                                        onToggled: tasksVm.toggleSubtask(modelData.id, checked)
                                    }
                                    NexoraButton {
                                        text: "×"
                                        variant: "ghost"
                                        onClicked: tasksVm.deleteSubtask(modelData.id, tasksVm.selectedActivityId)
                                    }
                                }
                            }

                            Text {
                                Layout.topMargin: 8
                                text: "Objetivos y notas"
                                font.family: Theme.fontDisplay
                                font.pixelSize: 13
                                font.weight: Font.DemiBold
                                color: Theme.textPrimary
                            }
                            Text {
                                Layout.fillWidth: true
                                text: (tasksVm.selectedActivity.objetivos || "Sin objetivos detallados.") + ((tasksVm.selectedActivity.notas || "").length > 0 ? ("\n\nNotas: " + tasksVm.selectedActivity.notas) : "")
                                font.family: Theme.fontBody
                                font.pixelSize: 12
                                color: Theme.textSecondary
                                wrapMode: Text.WordWrap
                            }
                        }
                    }

                    // TAB 2: Adjuntos locales
                    ScrollView {
                        visible: root.detailTab === 2
                        Layout.fillWidth: true
                        Layout.fillHeight: true
                        contentWidth: availableWidth
                        clip: true

                        ColumnLayout {
                            width: parent.width
                            spacing: 8

                            RowLayout {
                                Layout.fillWidth: true
                                spacing: 6
                                NexoraButton {
                                    text: "+ Copia gestionada"
                                    variant: "primary"
                                    onClicked: {
                                        root.pendingAttachMode = "copia_gestionada"
                                        addAttachFileDialog.open()
                                    }
                                }
                                NexoraButton {
                                    text: "+ Enlace externo"
                                    variant: "secondary"
                                    onClicked: {
                                        root.pendingAttachMode = "enlace_externo"
                                        addAttachFileDialog.open()
                                    }
                                }
                            }

                            Repeater {
                                model: tasksVm.selectedActivity.adjuntos || []
                                delegate: Rectangle {
                                    required property var modelData
                                    Layout.fillWidth: true
                                    height: 40
                                    radius: Theme.radiusSm
                                    color: Theme.surfaceSecondary
                                    RowLayout {
                                        anchors.fill: parent
                                        anchors.leftMargin: 10
                                        anchors.rightMargin: 6
                                        spacing: 6
                                        Text {
                                            text: modelData.nombre_original + " (" + modelData.tamano_kb + " KB · " + modelData.modo + ")"
                                            font.family: Theme.fontBody
                                            font.pixelSize: 11
                                            color: Theme.textPrimary
                                            elide: Text.ElideRight
                                            Layout.fillWidth: true
                                        }
                                        NexoraButton {
                                            text: "Abrir"
                                            variant: "ghost"
                                            onClicked: tasksVm.openAttachment(modelData.id)
                                        }
                                        NexoraButton {
                                            text: "×"
                                            variant: "ghost"
                                            onClicked: tasksVm.deleteAttachment(modelData.id)
                                        }
                                    }
                                }
                            }
                        }
                    }

                    // TAB 3: Historial auditable de estados
                    ScrollView {
                        visible: root.detailTab === 3
                        Layout.fillWidth: true
                        Layout.fillHeight: true
                        contentWidth: availableWidth
                        clip: true

                        ColumnLayout {
                            width: parent.width
                            spacing: 6

                            Repeater {
                                model: tasksVm.selectedActivity.historial || []
                                delegate: Rectangle {
                                    required property var modelData
                                    Layout.fillWidth: true
                                    implicitHeight: hCol.implicitHeight + 12
                                    radius: Theme.radiusSm
                                    color: Theme.surfaceSecondary
                                    ColumnLayout {
                                        id: hCol
                                        anchors.fill: parent
                                        anchors.margins: 6
                                        spacing: 2
                                        Text {
                                            text: modelData.estado_anterior + " → " + modelData.estado_nuevo + " (" + modelData.origen + ")"
                                            font.family: Theme.fontMono
                                            font.pixelSize: 11
                                            font.weight: Font.DemiBold
                                            color: Theme.textPrimary
                                        }
                                        Text {
                                            text: modelData.fecha + (modelData.nota.length > 0 ? (" · " + modelData.nota) : "")
                                            font.family: Theme.fontBody
                                            font.pixelSize: 10
                                            color: Theme.textSecondary
                                            wrapMode: Text.WordWrap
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

    // === POPUP 1: Eleccion "Desde archivo" vs "Ingreso manual" (Seccion 4.10.1) ===
    NexoraPopup {
        id: newActivityChoicePopup
        modal: true
        focus: true
        closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutside
        anchors.centerIn: Overlay.overlay
        width: 420
        padding: 24

        Overlay.modal: Rectangle { color: Theme.scrim }

        background: Rectangle {
            color: Theme.surfaceElevated
            radius: Theme.radiusLg
            border.width: 1
            border.color: Theme.border
        }

        contentItem: ColumnLayout {
            spacing: 14

            Text {
                text: "Registrar nueva actividad"
                font.family: Theme.fontDisplay
                font.pixelSize: 17
                font.weight: Font.Bold
                color: Theme.textPrimary
            }
            Text {
                Layout.fillWidth: true
                text: "¿Cómo deseas registrar la actividad? Desde archivo extrae los datos disponibles localmente (PDF, DOCX, TXT o MD) sin inventar campos ausentes."
                font.family: Theme.fontBody
                font.pixelSize: 12
                color: Theme.textSecondary
                wrapMode: Text.WordWrap
            }

            RowLayout {
                Layout.fillWidth: true
                spacing: 10
                NexoraButton {
                    Layout.fillWidth: true
                    text: "Desde archivo"
                    variant: "primary"
                    onClicked: {
                        newActivityChoicePopup.close()
                        extractFileDialog.open()
                    }
                }
                NexoraButton {
                    Layout.fillWidth: true
                    text: "Ingreso manual"
                    variant: "secondary"
                    onClicked: {
                        newActivityChoicePopup.close()
                        root.openEmptyActivityForm()
                    }
                }
            }
        }
    }

    // === POPUP 2: Formulario unificado de actividad (manual o prellenado desde archivo) ===
    NexoraPopup {
        id: activityFormPopup
        modal: true
        focus: true
        closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutside
        anchors.centerIn: Overlay.overlay
        width: Math.min(540, root.width - 32)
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
                text: root.editingActivityId >= 0 ? "Editar actividad" : "Datos de la actividad"
                font.family: Theme.fontDisplay
                font.pixelSize: 16
                font.weight: Font.Bold
                color: Theme.textPrimary
            }

            ColumnLayout {
                Layout.fillWidth: true
                spacing: 3
                Text {
                    text: "Nombre de la actividad *"
                    font.family: Theme.fontBody
                    font.pixelSize: 11
                    font.weight: Font.DemiBold
                    color: Theme.textSecondary
                }
                TextField {
                    id: actNameField
                    Layout.fillWidth: true
                    placeholderText: "Ej. Taller 3 de Base de Datos"
                    font.family: Theme.fontBody
                    font.pixelSize: 12
                    color: Theme.textPrimary
                    placeholderTextColor: Theme.textSecondary
                    background: Rectangle { radius: Theme.radiusSm; color: Theme.surfaceSecondary; border.width: 1; border.color: parent.activeFocus ? Theme.focus : Theme.border }
                }
            }

            RowLayout {
                Layout.fillWidth: true
                spacing: 8

                ColumnLayout {
                    Layout.fillWidth: true
                    spacing: 3
                    Text {
                        text: "Asignatura (horario matriculado)"
                        font.family: Theme.fontBody
                        font.pixelSize: 11
                        font.weight: Font.DemiBold
                        color: Theme.textSecondary
                    }
                    NexoraComboBox {
                        id: actSubjectCombo
                        Layout.fillWidth: true
                        model: tasksVm.subjectsCatalog
                        textRole: "label"
                    }
                }

                ColumnLayout {
                    Layout.preferredWidth: 136
                    spacing: 3
                    Text {
                        text: "Categoría"
                        font.family: Theme.fontBody
                        font.pixelSize: 11
                        font.weight: Font.DemiBold
                        color: Theme.textSecondary
                    }
                    NexoraComboBox {
                        id: actCatCombo
                        Layout.fillWidth: true
                        model: root.formCategories
                    }
                }

                ColumnLayout {
                    Layout.preferredWidth: 104
                    spacing: 3
                    Text {
                        text: "Prioridad"
                        font.family: Theme.fontBody
                        font.pixelSize: 11
                        font.weight: Font.DemiBold
                        color: Theme.textSecondary
                    }
                    NexoraComboBox {
                        id: actPriCombo
                        Layout.fillWidth: true
                        model: root.formPriorities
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
                        text: "Fecha de entrega *"
                        font.family: Theme.fontBody
                        font.pixelSize: 11
                        font.weight: Font.DemiBold
                        color: Theme.textSecondary
                    }
                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 4
                        TextField {
                            id: actDueDateField
                            Layout.fillWidth: true
                            readOnly: true
                            placeholderText: "Seleccionar fecha..."
                            font.family: Theme.fontMono
                            font.pixelSize: 12
                            color: Theme.textPrimary
                            placeholderTextColor: Theme.textSecondary
                            background: Rectangle { radius: Theme.radiusSm; color: Theme.surfaceSecondary; border.width: 1; border.color: parent.activeFocus ? Theme.focus : Theme.border }
                            MouseArea {
                                anchors.fill: parent
                                cursorShape: Qt.PointingHandCursor
                                onClicked: root.openDatePicker()
                            }
                        }
                        NexoraButton {
                            text: "📅"
                            variant: "secondary"
                            implicitWidth: 38
                            onClicked: root.openDatePicker()
                        }
                    }
                }

                ColumnLayout {
                    Layout.preferredWidth: 138
                    spacing: 3
                    Text {
                        text: "Hora (opcional)"
                        font.family: Theme.fontBody
                        font.pixelSize: 11
                        font.weight: Font.DemiBold
                        color: Theme.textSecondary
                    }
                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 4
                        TextField {
                            id: actDueTimeField
                            Layout.fillWidth: true
                            readOnly: true
                            placeholderText: "Sin hora"
                            font.family: Theme.fontMono
                            font.pixelSize: 12
                            color: Theme.textPrimary
                            placeholderTextColor: Theme.textSecondary
                            background: Rectangle { radius: Theme.radiusSm; color: Theme.surfaceSecondary; border.width: 1; border.color: parent.activeFocus ? Theme.focus : Theme.border }
                            MouseArea {
                                anchors.fill: parent
                                cursorShape: Qt.PointingHandCursor
                                onClicked: root.openTimePicker()
                            }
                        }
                        NexoraButton {
                            text: "🕒"
                            variant: "secondary"
                            implicitWidth: 38
                            onClicked: root.openTimePicker()
                        }
                    }
                }

                ColumnLayout {
                    Layout.preferredWidth: 165
                    spacing: 3
                    Text {
                        text: "Duración est. (min)"
                        font.family: Theme.fontBody
                        font.pixelSize: 11
                        font.weight: Font.DemiBold
                        color: Theme.textSecondary
                    }
                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 4
                        TextField {
                            id: actEstMinField
                            Layout.fillWidth: true
                            placeholderText: "Ej. 90"
                            font.family: Theme.fontMono
                            font.pixelSize: 12
                            color: Theme.textPrimary
                            placeholderTextColor: Theme.textSecondary
                            background: Rectangle { radius: Theme.radiusSm; color: Theme.surfaceSecondary; border.width: 1; border.color: parent.activeFocus ? Theme.focus : Theme.border }
                        }
                        NexoraButton {
                            text: intelligenceVm.aiEnabled ? "IA" : "Est."
                            variant: "secondary"
                            implicitWidth: 46
                            enabled: !tasksVm.busy && actNameField.text.trim().length > 0
                            onClicked: {
                                var useAi = Boolean(intelligenceVm.aiEnabled)
                                var cat = root.formCategories[actCatCombo.currentIndex] || "taller"
                                var runEst = function() {
                                    tasksVm.estimateWorkloadWithFile(
                                        actNameField.text,
                                        cat,
                                        actObjField.text,
                                        actNotesField.text,
                                        root.formAttachmentPath,
                                        useAi
                                    )
                                }
                                if (useAi) {
                                    root.runWithAiNotice(runEst)
                                } else {
                                    runEst()
                                }
                            }
                        }
                    }
                }
            }

            ColumnLayout {
                Layout.fillWidth: true
                spacing: 3
                Text {
                    text: "Objetivos y entregables"
                    font.family: Theme.fontBody
                    font.pixelSize: 11
                    font.weight: Font.DemiBold
                    color: Theme.textSecondary
                }
                Rectangle {
                    Layout.fillWidth: true
                    Layout.preferredHeight: 88
                    radius: Theme.radiusSm
                    color: Theme.surfaceSecondary
                    border.width: 1
                    border.color: actObjField.activeFocus ? Theme.focus : Theme.border
                    clip: true

                    Flickable {
                        id: actObjFlick
                        anchors.fill: parent
                        anchors.margins: 2
                        contentWidth: width
                        contentHeight: Math.max(height, actObjField.implicitHeight)
                        boundsBehavior: Flickable.StopAtBounds
                        flickableDirection: Flickable.VerticalFlick
                        clip: true

                        ScrollBar.vertical: ScrollBar {
                            policy: actObjFlick.contentHeight > actObjFlick.height
                                    ? ScrollBar.AsNeeded
                                    : ScrollBar.AlwaysOff
                        }

                        WheelHandler {
                            acceptedDevices: PointerDevice.Mouse | PointerDevice.TouchPad
                            onWheel: function(event) {
                                var maxY = Math.max(0, actObjFlick.contentHeight - actObjFlick.height)
                                if (maxY <= 0) {
                                    event.accepted = false
                                    return
                                }
                                var step = (event.angleDelta.y / 120.0) * 24.0
                                actObjFlick.contentY = Math.max(0, Math.min(maxY, actObjFlick.contentY - step))
                                event.accepted = true
                            }
                        }

                        TextArea {
                            id: actObjField
                            width: actObjFlick.width - 10
                            height: Math.max(actObjFlick.height, implicitHeight)
                            placeholderText: "Describe los objetivos o criterios de evaluación..."
                            font.family: Theme.fontBody
                            font.pixelSize: 12
                            color: Theme.textPrimary
                            placeholderTextColor: Theme.textSecondary
                            wrapMode: TextArea.Wrap
                            background: null
                            onCursorRectangleChanged: {
                                if (cursorRectangle.y < actObjFlick.contentY) {
                                    actObjFlick.contentY = cursorRectangle.y
                                } else if (cursorRectangle.y + cursorRectangle.height > actObjFlick.contentY + actObjFlick.height) {
                                    actObjFlick.contentY = Math.min(
                                        Math.max(0, actObjFlick.contentHeight - actObjFlick.height),
                                        cursorRectangle.y + cursorRectangle.height - actObjFlick.height
                                    )
                                }
                            }
                        }
                    }
                }
            }

            ColumnLayout {
                Layout.fillWidth: true
                spacing: 3
                Text {
                    text: "Notas adicionales (opcional)"
                    font.family: Theme.fontBody
                    font.pixelSize: 11
                    font.weight: Font.DemiBold
                    color: Theme.textSecondary
                }
                TextField {
                    id: actNotesField
                    Layout.fillWidth: true
                    placeholderText: "Observaciones, enlace a rúbrica o comentarios..."
                    font.family: Theme.fontBody
                    font.pixelSize: 12
                    color: Theme.textPrimary
                    placeholderTextColor: Theme.textSecondary
                    background: Rectangle { radius: Theme.radiusSm; color: Theme.surfaceSecondary; border.width: 1; border.color: parent.activeFocus ? Theme.focus : Theme.border }
                }
            }

            NexoraCheckBox {
                id: actKeepAttachCheck
                visible: root.editingActivityId < 0 && root.formAttachmentPath.length > 0
                text: "Conservar archivo analizado como adjunto gestionado"
            }

            ColumnLayout {
                visible: root.editingActivityId < 0
                Layout.fillWidth: true
                spacing: 6

                Text {
                    text: "Plan de desarrollo al guardar"
                    font.family: Theme.fontBody
                    font.pixelSize: 11
                    font.weight: Font.DemiBold
                    color: Theme.textSecondary
                }

                NexoraComboBox {
                    id: actPlanModeCombo
                    Layout.fillWidth: true
                    readonly property var planModeOptions: intelligenceVm.aiEnabled
                        ? [
                            { mode: "ai", label: "Generar plan de desarrollo con IA (horarios deterministas)" },
                            { mode: "deterministic", label: "Generar plan determinista (offline, sin IA)" },
                            { mode: "none", label: "No generar plan ahora (solo registrar actividad)" }
                          ]
                        : [
                            { mode: "deterministic", label: "Generar plan determinista y agendar sesiones (offline)" },
                            { mode: "none", label: "No generar plan ahora (solo registrar actividad)" }
                          ]
                    readonly property string selectedPlanMode: {
                        var item = planModeOptions[currentIndex]
                        return item ? item.mode : "deterministic"
                    }
                    model: planModeOptions
                    textRole: "label"
                }

                // Mini aviso resaltado SIEMPRE visible en este pop-up cuando se selecciona generacion con IA
                Rectangle {
                    visible: intelligenceVm.aiEnabled && actPlanModeCombo.selectedPlanMode === "ai"
                    Layout.fillWidth: true
                    implicitHeight: aiPlanWarnRow.implicitHeight + 14
                    radius: Theme.radiusSm
                    color: Qt.rgba(Theme.warning.r, Theme.warning.g, Theme.warning.b, 0.12)
                    border.width: 1
                    border.color: Theme.warning

                    RowLayout {
                        id: aiPlanWarnRow
                        anchors.fill: parent
                        anchors.margins: 8
                        spacing: 8

                        Text {
                            text: "⚠"
                            font.pixelSize: 14
                            color: Theme.warning
                            Layout.alignment: Qt.AlignTop
                        }
                        Text {
                            Layout.fillWidth: true
                            text: intelligenceVm.usageNoticeMessage
                            font.family: Theme.fontBody
                            font.pixelSize: 11
                            color: Theme.textPrimary
                            wrapMode: Text.WordWrap
                        }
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
                    onClicked: activityFormPopup.close()
                }
                NexoraButton {
                    text: root.editingActivityId >= 0 ? "Guardar cambios" : "Registrar actividad"
                    variant: "primary"
                    onClicked: {
                        var subjObj = tasksVm.subjectsCatalog[actSubjectCombo.currentIndex]
                        var subjId = subjObj ? subjObj.id : -1
                        var estMin = parseInt(actEstMinField.text) || 90
                        if (root.editingActivityId >= 0) {
                            tasksVm.updateActivity(
                                root.editingActivityId,
                                actNameField.text,
                                actObjField.text,
                                subjId,
                                root.formCategories[actCatCombo.currentIndex],
                                root.formPriorities[actPriCombo.currentIndex],
                                actDueDateField.text,
                                actDueTimeField.text,
                                estMin,
                                actNotesField.text
                            )
                        } else {
                            tasksVm.createActivityWithPlanMode(
                                actNameField.text,
                                actObjField.text,
                                subjId,
                                root.formCategories[actCatCombo.currentIndex],
                                root.formPriorities[actPriCombo.currentIndex],
                                actDueDateField.text,
                                actDueTimeField.text,
                                estMin,
                                actNotesField.text,
                                actKeepAttachCheck.checked ? root.formAttachmentPath : "",
                                "copia_gestionada",
                                actPlanModeCombo.selectedPlanMode,
                                root.formAttachmentPath
                            )
                        }
                        activityFormPopup.close()
                    }
                }
            }
        }
    }

    // === POPUP 2A: Selector visual de Fecha (Calendario respetando Primer Dia de la Semana) ===
    NexoraPopup {
        id: datePickerPopup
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
                        if (root.pickerMonth === 0) {
                            root.pickerMonth = 11
                            root.pickerYear -= 1
                        } else {
                            root.pickerMonth -= 1
                        }
                    }
                }
                Text {
                    Layout.fillWidth: true
                    horizontalAlignment: Text.AlignHCenter
                    text: root.pickerMonthNames[root.pickerMonth] + " " + root.pickerYear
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
                        if (root.pickerMonth === 11) {
                            root.pickerMonth = 0
                            root.pickerYear += 1
                        } else {
                            root.pickerMonth += 1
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
                    model: root.buildDatePickerCells(
                        root.pickerYear,
                        root.pickerMonth,
                        calendarVm.firstDayOfWeek === "sunday"
                    )
                    delegate: Rectangle {
                        required property var modelData
                        readonly property bool isChosen: actDueDateField.text === modelData.iso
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
                                actDueDateField.text = modelData.iso
                                datePickerPopup.close()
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
                        actDueDateField.text = now.getFullYear() + "-" + root.pad2(now.getMonth() + 1) + "-" + root.pad2(now.getDate())
                        datePickerPopup.close()
                    }
                }
                Item { Layout.fillWidth: true }
                NexoraButton {
                    text: "Cerrar"
                    variant: "secondary"
                    onClicked: datePickerPopup.close()
                }
            }
        }
    }

    // === POPUP 2B: Selector con scroll de Hora y Minuto ===
    NexoraPopup {
        id: timePickerPopup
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
                text: "Seleccionar hora de entrega"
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
                            id: hourScrollList
                            anchors.fill: parent
                            anchors.margins: 4
                            model: 24
                            spacing: 2
                            boundsBehavior: Flickable.StopAtBounds
                            ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded }

                            // Precision de 1 fila (32 px) por tic de rueda (O03-H06)
                            WheelHandler {
                                acceptedDevices: PointerDevice.Mouse | PointerDevice.TouchPad
                                onWheel: function(event) {
                                    var delta = event.angleDelta.y
                                    if (delta === 0) return
                                    var step = (delta / 120.0) * 32
                                    var maxY = Math.max(0, hourScrollList.contentHeight - hourScrollList.height)
                                    hourScrollList.contentY = Math.max(0, Math.min(maxY, hourScrollList.contentY - step))
                                    event.accepted = true
                                }
                            }
                            delegate: Rectangle {
                                required property int index
                                width: hourScrollList.width
                                height: 30
                                radius: Theme.radiusSm
                                color: root.pickerHour === index ? Theme.primary : "transparent"

                                Text {
                                    anchors.centerIn: parent
                                    text: root.pad2(index) + " h"
                                    font.family: Theme.fontMono
                                    font.pixelSize: 12
                                    font.weight: root.pickerHour === index ? Font.Bold : Font.Normal
                                    color: root.pickerHour === index ? "#FFFFFF" : Theme.textPrimary
                                }
                                MouseArea {
                                    anchors.fill: parent
                                    cursorShape: Qt.PointingHandCursor
                                    onClicked: root.pickerHour = index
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
                            id: minuteScrollList
                            anchors.fill: parent
                            anchors.margins: 4
                            model: 60
                            spacing: 2
                            boundsBehavior: Flickable.StopAtBounds
                            ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded }

                            // Precision de 1 fila (32 px) por tic de rueda (O03-H06)
                            WheelHandler {
                                acceptedDevices: PointerDevice.Mouse | PointerDevice.TouchPad
                                onWheel: function(event) {
                                    var delta = event.angleDelta.y
                                    if (delta === 0) return
                                    var step = (delta / 120.0) * 32
                                    var maxY = Math.max(0, minuteScrollList.contentHeight - minuteScrollList.height)
                                    minuteScrollList.contentY = Math.max(0, Math.min(maxY, minuteScrollList.contentY - step))
                                    event.accepted = true
                                }
                            }
                            delegate: Rectangle {
                                required property int index
                                width: minuteScrollList.width
                                height: 30
                                radius: Theme.radiusSm
                                color: root.pickerMinute === index ? Theme.primary : "transparent"

                                Text {
                                    anchors.centerIn: parent
                                    text: ":" + root.pad2(index)
                                    font.family: Theme.fontMono
                                    font.pixelSize: 12
                                    font.weight: root.pickerMinute === index ? Font.Bold : Font.Normal
                                    color: root.pickerMinute === index ? "#FFFFFF" : Theme.textPrimary
                                }
                                MouseArea {
                                    anchors.fill: parent
                                    cursorShape: Qt.PointingHandCursor
                                    onClicked: root.pickerMinute = index
                                }
                            }
                        }
                    }
                }
            }

            RowLayout {
                Layout.fillWidth: true
                spacing: 6
                NexoraButton {
                    text: "Sin hora"
                    variant: "ghost"
                    onClicked: {
                        actDueTimeField.text = ""
                        timePickerPopup.close()
                    }
                }
                Item { Layout.fillWidth: true }
                NexoraButton {
                    text: "Aplicar"
                    variant: "primary"
                    onClicked: {
                        actDueTimeField.text = root.pad2(root.pickerHour) + ":" + root.pad2(root.pickerMinute)
                        timePickerPopup.close()
                    }
                }
            }
        }
    }

    // === POPUP 3: Confirmacion obligatoria para marcar Finalizado (Seccion 4.10.1) ===
    NexoraPopup {
        id: confirmClosePopup
        modal: true
        focus: true
        closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutside
        anchors.centerIn: Overlay.overlay
        width: 430
        padding: 24
        onOpened: closeConfirmBtn.forceActiveFocus()

        Overlay.modal: Rectangle { color: Theme.scrim }

        background: Rectangle {
            color: Theme.surfaceElevated
            radius: Theme.radiusLg
            border.width: 1
            border.color: Theme.border
        }

        contentItem: ColumnLayout {
            spacing: 14

            Text {
                text: "Confirmar cierre de actividad"
                font.family: Theme.fontDisplay
                font.pixelSize: 17
                font.weight: Font.Bold
                color: Theme.textPrimary
            }
            Text {
                Layout.fillWidth: true
                text: "¿Confirmas que deseas marcar \"" + root.pendingCloseActivityName + "\" como Finalizado? Se registrará la fecha de cierre en el historial."
                font.family: Theme.fontBody
                font.pixelSize: 13
                color: Theme.textSecondary
                wrapMode: Text.WordWrap
            }

            RowLayout {
                Layout.fillWidth: true
                spacing: 10
                Item { Layout.fillWidth: true }
                NexoraButton {
                    id: closeCancelBtn
                    text: "Cancelar"
                    variant: "secondary"
                    KeyNavigation.tab: closeConfirmBtn
                    KeyNavigation.backtab: closeConfirmBtn
                    onClicked: confirmClosePopup.close()
                }
                NexoraButton {
                    id: closeConfirmBtn
                    text: "Confirmar finalizado"
                    variant: "primary"
                    KeyNavigation.tab: closeCancelBtn
                    KeyNavigation.backtab: closeCancelBtn
                    onClicked: {
                        var aid = root.pendingCloseActivityId
                        confirmClosePopup.close()
                        if (aid >= 0) {
                            tasksVm.changeActivityStatus(aid, "finalizado", true, "Cierre confirmado por el usuario")
                        }
                    }
                }
            }
        }
    }

    // === POPUP 4: Asistente rapido de Reorganizar plan de desarrollo (12 pasos) ===
    NexoraPopup {
        id: reorganizePlanPopup
        modal: true
        focus: true
        closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutside
        anchors.centerIn: Overlay.overlay
        width: 460
        padding: 24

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
                text: "Reorganizar plan de desarrollo"
                font.family: Theme.fontDisplay
                font.pixelSize: 16
                font.weight: Font.Bold
                color: Theme.textPrimary
            }
            Text {
                Layout.fillWidth: true
                text: "Se conservarán intactas las jornadas completadas, el tiempo ya registrado y las versiones anteriores, creando una nueva versión vN+1 sobre huecos reales."
                font.family: Theme.fontBody
                font.pixelSize: 12
                color: Theme.textSecondary
                wrapMode: Text.WordWrap
            }

            TextField {
                id: reorgReasonField
                Layout.fillWidth: true
                placeholderText: "Motivo de la reorganización"
                font.family: Theme.fontBody
                font.pixelSize: 12
                color: Theme.textPrimary
                background: Rectangle { radius: Theme.radiusSm; color: Theme.surfaceSecondary; border.width: 1; border.color: Theme.border }
            }

            RowLayout {
                Layout.fillWidth: true
                spacing: 8
                Text {
                    text: "Tiempo adicional (min):"
                    font.family: Theme.fontBody
                    font.pixelSize: 12
                    color: Theme.textPrimary
                }
                TextField {
                    id: reorgMinutesField
                    text: "0"
                    Layout.preferredWidth: 74
                    font.family: Theme.fontMono
                    font.pixelSize: 12
                    color: Theme.textPrimary
                    background: Rectangle { radius: Theme.radiusSm; color: Theme.surfaceSecondary; border.width: 1; border.color: Theme.border }
                }
                NexoraComboBox {
                    id: reorgJourneyCombo
                    Layout.fillWidth: true
                    property var journeyItems: {
                        var out = [{ id: -1, label: "Distribuir en jornadas pendientes" }]
                        var sv = tasksVm.selectedActivity.selected_plan_version
                        if (sv && sv.jornadas) {
                            for (var i = 0; i < sv.jornadas.length; i++) {
                                var j = sv.jornadas[i]
                                if (j.estado !== "completada") {
                                    out.push({ id: j.id, label: "J" + j.orden + " · " + j.titulo })
                                }
                            }
                        }
                        return out
                    }
                    model: journeyItems.map(function(x) { return x.label })
                }
            }

            ColumnLayout {
                Layout.fillWidth: true
                spacing: 4
                property var checkedJourneyIds: []
                property var checkedInstructionIds: []
                id: reorgQuickProgressBox

                Text {
                    text: "Avances rápidos antes de reprogramar (jornadas e instrucciones pendientes):"
                    font.family: Theme.fontBody
                    font.pixelSize: 11
                    font.weight: Font.DemiBold
                    color: Theme.textSecondary
                }

                ScrollView {
                    Layout.fillWidth: true
                    Layout.maximumHeight: 190
                    Layout.preferredHeight: Math.min(190, reorgChecklistCol.implicitHeight + 8)
                    contentWidth: availableWidth
                    clip: true

                    ColumnLayout {
                        id: reorgChecklistCol
                        width: parent.width
                        spacing: 4

                        Repeater {
                            model: (tasksVm.selectedActivity.selected_plan_version && tasksVm.selectedActivity.selected_plan_version.jornadas) || []
                            delegate: ColumnLayout {
                                required property var modelData
                                visible: modelData.estado !== "completada"
                                Layout.fillWidth: true
                                spacing: 2

                                NexoraCheckBox {
                                    text: "Marcar completa J" + modelData.orden + " · " + modelData.titulo
                                    checked: reorgQuickProgressBox.checkedJourneyIds.indexOf(modelData.id) >= 0
                                    onToggled: {
                                        var arr = reorgQuickProgressBox.checkedJourneyIds.slice()
                                        var idx = arr.indexOf(modelData.id)
                                        if (checked && idx < 0) arr.push(modelData.id)
                                        else if (!checked && idx >= 0) arr.splice(idx, 1)
                                        reorgQuickProgressBox.checkedJourneyIds = arr
                                    }
                                }

                                Repeater {
                                    model: modelData.instrucciones || []
                                    delegate: NexoraCheckBox {
                                        required property var modelData
                                        visible: !Boolean(modelData.completada)
                                        Layout.leftMargin: 22
                                        Layout.fillWidth: true
                                        text: modelData.contenido
                                        checked: reorgQuickProgressBox.checkedInstructionIds.indexOf(modelData.id) >= 0
                                        onToggled: {
                                            var arr = reorgQuickProgressBox.checkedInstructionIds.slice()
                                            var idx = arr.indexOf(modelData.id)
                                            if (checked && idx < 0) arr.push(modelData.id)
                                            else if (!checked && idx >= 0) arr.splice(idx, 1)
                                            reorgQuickProgressBox.checkedInstructionIds = arr
                                        }
                                    }
                                }
                            }
                        }
                    }
                }
            }

            TextField {
                id: reorgNotesField
                Layout.fillWidth: true
                placeholderText: "Notas sobre avances o bloqueos (opcional)"
                font.family: Theme.fontBody
                font.pixelSize: 12
                color: Theme.textPrimary
                background: Rectangle { radius: Theme.radiusSm; color: Theme.surfaceSecondary; border.width: 1; border.color: Theme.border }
            }

            NexoraCheckBox {
                id: reorgUseAiCheck
                visible: intelligenceVm.aiEnabled
                text: "Incluir diagnóstico y prioridades sugeridas por IA"
                checked: false
            }

            RowLayout {
                Layout.fillWidth: true
                spacing: 8
                Item { Layout.fillWidth: true }
                NexoraButton {
                    text: "Cancelar"
                    variant: "secondary"
                    onClicked: reorganizePlanPopup.close()
                }
                NexoraButton {
                    text: "Reorganizar ahora"
                    variant: "primary"
                    onClicked: {
                        var jItem = reorgJourneyCombo.journeyItems[reorgJourneyCombo.currentIndex] || { id: -1 }
                        var jIds = reorgQuickProgressBox.checkedJourneyIds.slice()
                        var iIds = reorgQuickProgressBox.checkedInstructionIds.slice()
                        var aid = tasksVm.selectedActivityId
                        var reasonTxt = reorgReasonField.text
                        var extraMin = parseInt(reorgMinutesField.text) || 0
                        var notesTxt = reorgNotesField.text
                        var useAi = Boolean(intelligenceVm.aiEnabled && reorgUseAiCheck.checked)
                        reorgQuickProgressBox.checkedJourneyIds = []
                        reorgQuickProgressBox.checkedInstructionIds = []
                        reorganizePlanPopup.close()
                        var runReorg = function() {
                            tasksVm.reorganizePlanDetailedWithAi(
                                aid,
                                reasonTxt,
                                extraMin,
                                jItem.id,
                                notesTxt,
                                jIds,
                                iIds,
                                useAi
                            )
                        }
                        if (useAi) {
                            root.runWithAiNotice(runReorg)
                        } else {
                            runReorg()
                        }
                    }
                }
            }
        }
    }

    // === POPUP 5: Editar etapa del plan (solo version vigente — A4-05) ===
    NexoraPopup {
        id: editStagePopup
        modal: true
        focus: true
        closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutside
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
            spacing: 10

            Text {
                text: "Editar etapa del plan"
                font.family: Theme.fontDisplay
                font.pixelSize: 16
                font.weight: Font.Bold
                color: Theme.textPrimary
            }

            TextField {
                id: editStageTitleField
                Layout.fillWidth: true
                placeholderText: "Título de la etapa *"
                font.family: Theme.fontBody
                font.pixelSize: 12
                color: Theme.textPrimary
                placeholderTextColor: Theme.textSecondary
                background: Rectangle { radius: Theme.radiusSm; color: Theme.surfaceSecondary; border.width: 1; border.color: Theme.border }
            }

            TextArea {
                id: editStageDescField
                Layout.fillWidth: true
                Layout.preferredHeight: 60
                placeholderText: "Descripción de la etapa (opcional)"
                font.family: Theme.fontBody
                font.pixelSize: 12
                color: Theme.textPrimary
                placeholderTextColor: Theme.textSecondary
                wrapMode: TextArea.Wrap
                background: Rectangle { radius: Theme.radiusSm; color: Theme.surfaceSecondary; border.width: 1; border.color: Theme.border }
            }

            TextField {
                id: editStageResultField
                Layout.fillWidth: true
                placeholderText: "Resultado esperado (opcional)"
                font.family: Theme.fontBody
                font.pixelSize: 12
                color: Theme.textPrimary
                placeholderTextColor: Theme.textSecondary
                background: Rectangle { radius: Theme.radiusSm; color: Theme.surfaceSecondary; border.width: 1; border.color: Theme.border }
            }

            RowLayout {
                Layout.fillWidth: true
                spacing: 8
                Item { Layout.fillWidth: true }
                NexoraButton {
                    text: "Cancelar"
                    variant: "secondary"
                    onClicked: editStagePopup.close()
                }
                NexoraButton {
                    text: "Guardar etapa"
                    variant: "primary"
                    enabled: editStageTitleField.text.trim().length > 0 && !root.viewingHistoricalPlanVersion
                    onClicked: {
                        tasksVm.updatePlanStage(
                            root.editingStageId,
                            editStageTitleField.text.trim(),
                            editStageDescField.text.trim(),
                            editStageResultField.text.trim()
                        )
                        editStagePopup.close()
                    }
                }
            }
        }
    }

    // === POPUP 6: Editar contenido de instruccion (solo version vigente — A4-05) ===
    NexoraPopup {
        id: editInstructionPopup
        modal: true
        focus: true
        closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutside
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
            spacing: 10

            Text {
                text: "Editar instrucción"
                font.family: Theme.fontDisplay
                font.pixelSize: 16
                font.weight: Font.Bold
                color: Theme.textPrimary
            }

            TextArea {
                id: editInstructionField
                Layout.fillWidth: true
                Layout.preferredHeight: 72
                placeholderText: "Contenido de la instrucción *"
                font.family: Theme.fontBody
                font.pixelSize: 12
                color: Theme.textPrimary
                placeholderTextColor: Theme.textSecondary
                wrapMode: TextArea.Wrap
                background: Rectangle { radius: Theme.radiusSm; color: Theme.surfaceSecondary; border.width: 1; border.color: Theme.border }
            }

            RowLayout {
                Layout.fillWidth: true
                spacing: 8
                Item { Layout.fillWidth: true }
                NexoraButton {
                    text: "Cancelar"
                    variant: "secondary"
                    onClicked: editInstructionPopup.close()
                }
                NexoraButton {
                    text: "Guardar instrucción"
                    variant: "primary"
                    enabled: editInstructionField.text.trim().length > 0 && !root.viewingHistoricalPlanVersion
                    onClicked: {
                        tasksVm.updatePlanInstruction(
                            root.editingInstructionId,
                            editInstructionField.text.trim()
                        )
                        editInstructionPopup.close()
                    }
                }
            }
        }
    }

    // === POPUP 7: Reasignar jornadas antes de eliminar etapa (A4-05) ===
    NexoraPopup {
        id: deleteStageReassignPopup
        modal: true
        focus: true
        closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutside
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
            id: deleteStageReassignCol
            spacing: 10

            property var otherStages: {
                var out = []
                var sv = tasksVm.selectedActivity.selected_plan_version
                if (sv && sv.etapas) {
                    for (var i = 0; i < sv.etapas.length; i++) {
                        if (sv.etapas[i].id !== root.deletingStageId) {
                            out.push({ id: sv.etapas[i].id, label: "E" + sv.etapas[i].orden + " · " + sv.etapas[i].titulo })
                        }
                    }
                }
                return out
            }

            Text {
                text: "Reasignar jornadas antes de eliminar etapa"
                font.family: Theme.fontDisplay
                font.pixelSize: 15
                font.weight: Font.Bold
                color: Theme.textPrimary
            }

            Text {
                Layout.fillWidth: true
                text: deleteStageReassignCol.otherStages.length > 0
                      ? ("La etapa \"" + root.deletingStageTitle + "\" tiene " + root.deletingStageJourneysCount + " jornada(s) asociada(s). Selecciona la etapa de destino para reasignarlas antes de eliminarla:")
                      : ("No es posible eliminar \"" + root.deletingStageTitle + "\" porque es la única etapa y tiene " + root.deletingStageJourneysCount + " jornada(s) asociada(s). Crea otra etapa primero para reasignarlas.")
                font.family: Theme.fontBody
                font.pixelSize: 12
                color: Theme.textSecondary
                wrapMode: Text.WordWrap
            }

            NexoraComboBox {
                id: reassignTargetStageCombo
                visible: deleteStageReassignCol.otherStages.length > 0
                Layout.fillWidth: true
                model: deleteStageReassignCol.otherStages.map(function(x) { return x.label })
            }

            RowLayout {
                Layout.fillWidth: true
                spacing: 8
                Item { Layout.fillWidth: true }
                NexoraButton {
                    text: "Cancelar"
                    variant: "secondary"
                    onClicked: deleteStageReassignPopup.close()
                }
                NexoraButton {
                    text: "Reasignar y eliminar"
                    variant: "danger"
                    visible: deleteStageReassignCol.otherStages.length > 0
                    enabled: !root.viewingHistoricalPlanVersion
                    onClicked: {
                        var target = deleteStageReassignCol.otherStages[reassignTargetStageCombo.currentIndex]
                        deleteStageReassignPopup.close()
                        if (target) {
                            tasksVm.deletePlanStageReassign(root.deletingStageId, target.id)
                        }
                    }
                }
            }
        }
    }

    // === POPUP 8: Aviso unico de consumo/ejecucion IA (`usage_notice_acknowledged`) ===
    NexoraPopup {
        id: tasksAiNoticePopup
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
                text: "Aviso único de uso de IA"
                font.family: Theme.fontDisplay
                font.pixelSize: 16
                font.weight: Font.Bold
                color: Theme.textPrimary
            }

            Text {
                Layout.fillWidth: true
                text: intelligenceVm.usageNoticeMessage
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
                    onClicked: {
                        root.pendingAiCallback = null
                        tasksAiNoticePopup.close()
                    }
                }
                NexoraButton {
                    text: "Entendido, continuar"
                    variant: "primary"
                    onClicked: {
                        var cb = root.pendingAiCallback
                        root.pendingAiCallback = null
                        intelligenceVm.acknowledgeUsageNotice()
                        tasksAiNoticePopup.close()
                        if (cb) cb()
                    }
                }
            }
        }
    }
}
