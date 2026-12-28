import QtQuick
import QtQuick.Controls
import QtQuick.Dialogs
import QtQuick.Layouts
import themes 1.0
import components 1.0

Item {
    id: root

    property int activeTab: appRouter ? appRouter.getSubTab("planner") : 0
    property int builderSubView: appRouter ? appRouter.getSubTab("planner:builder") : 0 // 0 = Catalogo, 1 = Validacion historica, 2 = Generador HiGHS MILP
    function triggerSubViewTutorialIfNeeded() {
        if (!appShell || activeTab !== 0)
            return
        if (builderSubView === 1) {
            appShell.requestTutorialIfNeeded("planner_historical")
        } else if (builderSubView === 2) {
            appShell.requestTutorialIfNeeded("planner_builder")
        }
    }

    onActiveTabChanged: {
        if (appRouter)
            appRouter.setSubTab("planner", activeTab)
        triggerSubViewTutorialIfNeeded()
    }
    onBuilderSubViewChanged: {
        if (appRouter)
            appRouter.setSubTab("planner:builder", builderSubView)
        triggerSubViewTutorialIfNeeded()
    }
    property bool pendingImportIsTarget: true
    property int editingMatchId: -1
    property string editingMatchLabel: ""
    property int pendingDeletePeriodId: -1
    property string pendingDeletePeriodLabel: ""

    readonly property var tabs: ["Creación de horario", "Mi horario", "Calendario"]
    readonly property var categoryOptions: [
        "TODAS", "CAMPUS", "BELLAS_ARTES", "DEPORTIVO", "REGIONAL", "VIRTUAL_REMOTO", "ADMINISTRATIVO"
    ]
    readonly property var confidenceOptions: ["TODAS", "alta", "media", "baja", "conflictiva"]
    readonly property int activeCategoryIndex: Math.max(0, categoryOptions.indexOf(plannerImportVm.categoryFilter))
    readonly property int activeConfidenceIndex: Math.max(0, confidenceOptions.indexOf(plannerImportVm.confidenceFilter))

    Connections {
        target: myScheduleVm
        function onPlanBRequested() {
            root.activeTab = 0
            root.builderSubView = 2
        }
        function onViewInCalendarRequested(horarioId) {
            calendarVm.selectScheduleForPreview(horarioId)
            root.activeTab = 2
        }
    }

    Connections {
        target: tasksVm
        function onJumpToCalendarRequested(_dateIso) {
            root.activeTab = 2
        }
    }

    Connections {
        target: plannerBuilderVm
        function onGoToMyScheduleRequested() {
            root.activeTab = 1
        }
    }

    Connections {
        target: plannerImportVm
        function onSelectedPeriodIdChanged() {
            if (plannerImportVm.selectedPeriodId >= 0) {
                plannerBuilderVm.setActivePeriod(plannerImportVm.selectedPeriodId)
            }
            if (Motion.reduced) {
                periodContentHost.y = 0
                periodContentHost.opacity = 1.0
                return
            }
            periodChangeAnim.restart()
        }
        function onSelectedSubjectCodeChanged() {
            if (Motion.reduced) {
                subjectGroupsList.y = 0
                subjectGroupsList.opacity = 1.0
                return
            }
            subjectGroupsAnim.restart()
        }
    }

    ParallelAnimation {
        id: periodChangeAnim
        NumberAnimation {
            target: periodContentHost
            property: "y"
            from: 18
            to: 0
            duration: Motion.moduleTransition
            easing.type: Easing.OutCubic
        }
        NumberAnimation {
            target: periodContentHost
            property: "opacity"
            from: 0.0
            to: 1.0
            duration: Motion.moduleTransition
            easing.type: Easing.OutCubic
        }
    }

    ParallelAnimation {
        id: subjectGroupsAnim
        NumberAnimation {
            target: subjectGroupsList
            property: "y"
            from: 10
            to: 0
            duration: Motion.cardAppear
            easing.type: Easing.OutCubic
        }
        NumberAnimation {
            target: subjectGroupsList
            property: "opacity"
            from: 0.25
            to: 1.0
            duration: Motion.cardAppear
            easing.type: Easing.OutCubic
        }
    }

    function confidenceTone(level) {
        if (level === "alta") return Theme.success
        if (level === "media") return Theme.info
        if (level === "baja") return Theme.warning
        if (level === "conflictiva") return Theme.error
        return Theme.neutral
    }

    FileDialog {
        id: pdfFileDialog
        title: root.pendingImportIsTarget
               ? "Seleccionar PDF de oferta objetivo (Academusoft)"
               : "Seleccionar PDF de periodo histórico (Academusoft)"
        nameFilters: ["Documentos PDF (*.pdf)"]
        onAccepted: {
            plannerImportVm.importPdf(selectedFile.toString(), root.pendingImportIsTarget)
        }
    }

    NexoraPopup {
        id: deletePeriodDialog
        modal: true
        focus: true
        closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutside
        anchors.centerIn: Overlay.overlay
        width: Math.min(440, root.width - 40)
        padding: 24

        onOpened: deletePeriodConfirmButton.forceActiveFocus()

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
            spacing: 14

            Text {
                Layout.fillWidth: true
                text: "Eliminar importación"
                font.family: Theme.fontDisplay
                font.pixelSize: 17
                font.weight: Font.Bold
                color: Theme.textPrimary
            }

            Text {
                Layout.fillWidth: true
                text: "¿Eliminar \"" + root.pendingDeletePeriodLabel + "\"?"
                font.family: Theme.fontBody
                font.pixelSize: 14
                font.weight: Font.DemiBold
                color: Theme.textPrimary
                wrapMode: Text.WordWrap
            }

            Text {
                Layout.fillWidth: true
                text: "Se eliminarán todos los grupos, sesiones, comparaciones históricas y horarios guardados asociados a este periodo. Esta acción no se puede deshacer."
                font.family: Theme.fontBody
                font.pixelSize: 13
                color: Theme.textSecondary
                wrapMode: Text.WordWrap
            }

            RowLayout {
                Layout.fillWidth: true
                Layout.topMargin: 6
                spacing: 10
                Item { Layout.fillWidth: true }

                NexoraButton {
                    id: deletePeriodCancelButton
                    text: "Cancelar"
                    variant: "secondary"
                    KeyNavigation.tab: deletePeriodConfirmButton
                    KeyNavigation.backtab: deletePeriodConfirmButton
                    onClicked: deletePeriodDialog.close()
                }

                NexoraButton {
                    id: deletePeriodConfirmButton
                    text: "Eliminar importación"
                    variant: "danger"
                    KeyNavigation.tab: deletePeriodCancelButton
                    KeyNavigation.backtab: deletePeriodCancelButton
                    onClicked: {
                        var pid = root.pendingDeletePeriodId
                        deletePeriodDialog.close()
                        if (pid >= 0) {
                            plannerImportVm.deletePeriod(pid)
                        }
                    }
                }
            }
        }
    }

    ColumnLayout {
        anchors.fill: parent
        anchors.margins: Theme.spaceLg
        spacing: Theme.spaceMd

        // Barra de pestanas principales del modulo Planner
        RowLayout {
            objectName: "tutorialPlannerTabs"
            Layout.fillWidth: true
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

            Item { Layout.fillWidth: true }

            NexoraBadge {
                text: "Oferta académica, horarios y calendario"
                tone: Theme.plannerAccent
            }
        }

        NexoraTabContent {
            Layout.fillWidth: true
            Layout.fillHeight: true
            currentIndex: root.activeTab

            Item {
                anchors.fill: parent

                // === TAB 0: Creacion de horario (Fase 1 completa: Importar PDFs, Catalogo e Historico) ===
                ColumnLayout {
                    visible: root.activeTab === 0
                    anchors.fill: parent
                    spacing: Theme.spaceMd

                    // Barra superior de acciones de importacion y periodos cargados
                    NexoraCard {
                        objectName: "tutorialPlannerImportCard"
                        Layout.fillWidth: true
                        title: "Importación Academusoft 4.0 y periodos cargados"
                        subtitle: plannerImportVm.lastSummaryText

                        RowLayout {
                            Layout.fillWidth: true
                            spacing: 10

                            NexoraButton {
                                text: "Importar oferta objetivo (PDF)"
                                variant: "primary"
                                enabled: !plannerImportVm.busy
                                onClicked: {
                                    root.pendingImportIsTarget = true
                                    pdfFileDialog.open()
                                }
                            }

                            NexoraButton {
                                text: "Importar histórico (PDF)"
                                variant: "secondary"
                                enabled: !plannerImportVm.busy
                                onClicked: {
                                    root.pendingImportIsTarget = false
                                    pdfFileDialog.open()
                                }
                            }

                            NexoraButton {
                                text: "Ejecutar comparación histórica"
                                variant: "secondary"
                                enabled: !plannerImportVm.busy && plannerImportVm.selectedPeriodId >= 0
                                onClicked: plannerImportVm.runHistoricalComparison()
                            }

                            Item { Layout.fillWidth: true }

                            NexoraButton {
                                text: "Catálogo (" + plannerImportVm.filteredSubjects.length + ")"
                                variant: root.builderSubView === 0 ? "primary" : "ghost"
                                onClicked: root.builderSubView = 0
                            }

                            NexoraButton {
                                text: plannerImportVm.pendingAmbiguitiesCount > 0
                                      ? "Validación (" + plannerImportVm.totalHistoricalMatchesCount + " · " + plannerImportVm.pendingAmbiguitiesCount + " ambig.)"
                                      : "Validación histórica (" + plannerImportVm.totalHistoricalMatchesCount + ")"
                                variant: root.builderSubView === 1 ? "primary" : "ghost"
                                onClicked: root.builderSubView = 1
                            }

                            NexoraButton {
                                text: "Generar horario"
                                variant: root.builderSubView === 2 ? "primary" : "secondary"
                                onClicked: {
                                    if (plannerImportVm.selectedPeriodId >= 0) {
                                        plannerBuilderVm.setActivePeriod(plannerImportVm.selectedPeriodId)
                                    }
                                    root.builderSubView = 2
                                }
                            }
                        }

                        // Selector de periodos importados (con boton de eliminacion por periodo)
                        Flow {
                            Layout.fillWidth: true
                            spacing: 8
                            visible: plannerImportVm.periods.length > 0

                            Repeater {
                                model: plannerImportVm.periods
                                delegate: Row {
                                    required property var modelData
                                    readonly property bool isSelected: plannerImportVm.selectedPeriodId === modelData.id
                                    readonly property string periodLabel: modelData.codigo
                                        + (modelData.es_objetivo ? " · Objetivo" : " · Histórico")
                                        + " (" + modelData.asignaturas_count + " asig. / " + modelData.grupos_count + " grp.)"
                                    spacing: 4

                                    NexoraButton {
                                        text: parent.periodLabel
                                        variant: parent.isSelected ? "primary" : "secondary"
                                        onClicked: {
                                            plannerImportVm.selectPeriod(modelData.id)
                                            plannerBuilderVm.setActivePeriod(modelData.id)
                                        }
                                    }

                                    NexoraButton {
                                        text: "×"
                                        variant: "ghost"
                                        enabled: !plannerImportVm.busy
                                        ToolTip.visible: hovered
                                        ToolTip.text: "Eliminar importación " + modelData.codigo
                                        onClicked: {
                                            root.pendingDeletePeriodId = modelData.id
                                            root.pendingDeletePeriodLabel = parent.periodLabel
                                            deletePeriodDialog.open()
                                        }
                                    }
                                }
                            }
                        }
                    }

                    // Filtros comunes de busqueda y categoria / confianza (solo Catalogo e Historico)
                    RowLayout {
                        visible: root.builderSubView !== 2
                        Layout.fillWidth: true
                        spacing: 10

                        TextField {
                            id: searchField
                            Layout.preferredWidth: 260
                            placeholderText: root.builderSubView === 0
                                             ? "Buscar código o asignatura (ej. SS463, UPC09)..."
                                             : "Filtrar por asignatura, grupo o docente..."
                            color: Theme.textPrimary
                            placeholderTextColor: Theme.textSecondary
                            font.family: Theme.fontBody
                            font.pixelSize: 13
                            onTextChanged: plannerImportVm.setSearchQuery(text)
                            background: Rectangle {
                                radius: Theme.radiusSm
                                color: Theme.surface
                                border.width: 1
                                border.color: searchField.activeFocus ? Theme.focus : Theme.border
                            }
                        }

                        Flow {
                            visible: root.builderSubView === 0
                            Layout.fillWidth: true
                            spacing: 6

                            Repeater {
                                model: root.categoryOptions
                                delegate: NexoraButton {
                                    required property string modelData
                                    text: modelData
                                    implicitHeight: 30
                                    variant: plannerImportVm.categoryFilter === modelData ? "primary" : "secondary"
                                    onClicked: plannerImportVm.setCategoryFilter(modelData)
                                }
                            }
                        }

                        Flow {
                            visible: root.builderSubView === 1
                            Layout.fillWidth: true
                            spacing: 6

                            Repeater {
                                model: root.confidenceOptions
                                delegate: NexoraButton {
                                    required property string modelData
                                    text: modelData.toUpperCase()
                                    implicitHeight: 30
                                    variant: plannerImportVm.confidenceFilter === modelData ? "primary" : "secondary"
                                    onClicked: plannerImportVm.setConfidenceFilter(modelData)
                                }
                            }
                        }
                    }

                    // Contenedor animado al cambiar de periodo (transicion vertical suave + fade)
                    Item {
                        Layout.fillWidth: true
                        Layout.fillHeight: true
                        clip: true

                        Item {
                            id: periodContentHost
                            width: parent.width
                            height: parent.height
                            y: 0
                            opacity: 1.0

                            // Transicion horizontal direccional entre Catalogo y Validacion historica
                            NexoraTabContent {
                                anchors.fill: parent
                                currentIndex: root.builderSubView

                                Item {
                                    anchors.fill: parent

                                    // --- SUBVISTA 0: Catalogo de asignaturas y grupos (con slide direccional por categoria) ---
                                    NexoraTabContent {
                                        visible: root.builderSubView === 0
                                        anchors.fill: parent
                                        currentIndex: root.activeCategoryIndex

                                        RowLayout {
                                            anchors.fill: parent
                                            spacing: Theme.spaceMd

                                            // Lista de asignaturas
                                            NexoraCard {
                                                objectName: "tutorialPlannerCatalog"
                                                Layout.preferredWidth: 360
                                                Layout.fillHeight: true
                                                title: "Asignaturas del periodo"
                                                subtitle: plannerImportVm.filteredSubjects.length + " encontradas"

                                                ListView {
                                                    Layout.fillWidth: true
                                                    Layout.fillHeight: true
                                                    clip: true
                                                    spacing: 6
                                                    model: plannerImportVm.filteredSubjects

                                                    delegate: Rectangle {
                                                        required property var modelData
                                                        readonly property bool selected: plannerImportVm.selectedSubjectCode === modelData.codigo

                                                        width: ListView.view.width
                                                        height: 60
                                                        radius: Theme.radiusSm
                                                        color: selected ? Theme.selection : Theme.surfaceSecondary
                                                        border.width: selected ? 1.5 : 1
                                                        border.color: selected ? Theme.primary : Theme.border

                                                        ColumnLayout {
                                                            anchors.fill: parent
                                                            anchors.margins: 10
                                                            spacing: 2

                                                            RowLayout {
                                                                Layout.fillWidth: true
                                                                Text {
                                                                    text: modelData.codigo
                                                                    font.family: Theme.fontMono
                                                                    font.pixelSize: 12
                                                                    font.weight: Font.Bold
                                                                    color: Theme.primary
                                                                }
                                                                Text {
                                                                    text: modelData.nombre
                                                                    font.family: Theme.fontBody
                                                                    font.pixelSize: 12
                                                                    font.weight: Font.DemiBold
                                                                    color: Theme.textPrimary
                                                                    elide: Text.ElideRight
                                                                    Layout.fillWidth: true
                                                                }
                                                            }

                                                            Text {
                                                                text: modelData.grupos_count + " grupos · " + modelData.sesiones_count + " sesiones · " + modelData.categorias_text
                                                                font.family: Theme.fontBody
                                                                font.pixelSize: 11
                                                                color: Theme.textSecondary
                                                                elide: Text.ElideRight
                                                                Layout.fillWidth: true
                                                            }
                                                        }

                                                        MouseArea {
                                                            anchors.fill: parent
                                                            cursorShape: Qt.PointingHandCursor
                                                            onClicked: plannerImportVm.selectSubject(modelData.codigo)
                                                        }
                                                    }
                                                }
                                            }

                                            // Detalle de grupos y sesiones de la asignatura seleccionada
                                            NexoraCard {
                                                Layout.fillWidth: true
                                                Layout.fillHeight: true
                                                title: plannerImportVm.selectedSubjectCode.length > 0
                                                       ? "Grupos y sesiones · " + plannerImportVm.selectedSubjectCode
                                                       : "Grupos y sesiones"
                                                subtitle: "Sesiones extraídas por coordenadas 2D con sede, zona y co-docencia"

                                                Item {
                                                    Layout.fillWidth: true
                                                    Layout.fillHeight: true
                                                    clip: true

                                                    ListView {
                                                        id: subjectGroupsList
                                                        width: parent.width
                                                        height: parent.height
                                                        y: 0
                                                        opacity: 1.0
                                                        clip: true
                                                        spacing: 8
                                                        model: plannerImportVm.selectedSubjectGroups

                                                        delegate: Rectangle {
                                                            required property var modelData
                                                            width: ListView.view.width
                                                            implicitHeight: grpCol.implicitHeight + 20
                                                            height: implicitHeight
                                                            radius: Theme.radiusSm
                                                            color: Theme.surfaceSecondary
                                                            border.width: 1
                                                            border.color: Theme.border

                                                            ColumnLayout {
                                                                id: grpCol
                                                                anchors.fill: parent
                                                                anchors.margins: 10
                                                                spacing: 6

                                                                RowLayout {
                                                                    Layout.fillWidth: true
                                                                    spacing: 8

                                                                    Text {
                                                                        text: "Grupo " + modelData.codigo_canonico
                                                                        font.family: Theme.fontMono
                                                                        font.pixelSize: 13
                                                                        font.weight: Font.Bold
                                                                        color: Theme.textPrimary
                                                                    }
                                                                    NexoraBadge {
                                                                        text: modelData.categoria_grupo
                                                                        tone: modelData.categoria_grupo === "ADMINISTRATIVO"
                                                                              ? Theme.error
                                                                              : (modelData.categoria_grupo === "REGIONAL" ? Theme.warning : Theme.plannerAccent)
                                                                    }
                                                                    NexoraBadge {
                                                                        visible: modelData.disciplina_detectada.length > 0
                                                                        text: modelData.disciplina_detectada
                                                                        tone: Theme.success
                                                                    }
                                                                    Item { Layout.fillWidth: true }
                                                                }

                                                                Text {
                                                                    text: modelData.sesiones_resumen
                                                                    font.family: Theme.fontMono
                                                                    font.pixelSize: 11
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

                                    // --- SUBVISTA 1: Panel de revision y validacion historica (con slide direccional por confianza) ---
                                    NexoraCard {
                                        objectName: "tutorialPlannerHistoricalCard"
                                        visible: root.builderSubView === 1
                                        anchors.fill: parent
                                        title: "Validación de inferencias históricas (no confirmadas oficialmente)"
                                        subtitle: "Toda sugerencia muestra su nivel de confianza y periodo origen. Ninguna inferencia sustituye datos oficiales sin validación manual."

                                        // Panel de resolucion de ambiguedades de re-importacion (Etapa 3)
                                        Rectangle {
                                            Layout.fillWidth: true
                                            visible: plannerImportVm.pendingAmbiguitiesCount > 0
                                            implicitHeight: ambigCol.implicitHeight + 20
                                            radius: Theme.radiusSm
                                            color: Theme.surfaceSecondary
                                            border.width: 1
                                            border.color: Theme.warning

                                            ColumnLayout {
                                                id: ambigCol
                                                anchors.fill: parent
                                                anchors.margins: 10
                                                spacing: 8

                                                RowLayout {
                                                    Layout.fillWidth: true
                                                    spacing: 8
                                                    NexoraBadge {
                                                        text: "Reconciliación pendiente (" + plannerImportVm.pendingAmbiguitiesCount + ")"
                                                        tone: Theme.warning
                                                    }
                                                    Text {
                                                        text: "Grupos pausados del generador hasta elegir qué sesiones conservar."
                                                        font.family: Theme.fontBody
                                                        font.pixelSize: 11
                                                        color: Theme.textSecondary
                                                        Layout.fillWidth: true
                                                        elide: Text.ElideRight
                                                    }
                                                }

                                                Repeater {
                                                    model: plannerImportVm.ambiguousReconciliations

                                                    delegate: Rectangle {
                                                        required property var modelData
                                                        Layout.fillWidth: true
                                                        implicitHeight: ambItemCol.implicitHeight + 16
                                                        radius: Theme.radiusSm
                                                        color: Theme.surface
                                                        border.width: 1
                                                        border.color: Theme.border

                                                        ColumnLayout {
                                                            id: ambItemCol
                                                            anchors.fill: parent
                                                            anchors.margins: 8
                                                            spacing: 4

                                                            Text {
                                                                text: modelData.asignatura_codigo + " · " + modelData.codigo_canonico + " (" + modelData.asignatura_nombre + ")"
                                                                font.family: Theme.fontMono
                                                                font.pixelSize: 12
                                                                font.weight: Font.Bold
                                                                color: Theme.textPrimary
                                                                Layout.fillWidth: true
                                                            }
                                                            Text {
                                                                text: "Anterior: " + modelData.previas_resumen
                                                                font.family: Theme.fontBody
                                                                font.pixelSize: 11
                                                                color: Theme.textSecondary
                                                                wrapMode: Text.WordWrap
                                                                Layout.fillWidth: true
                                                            }
                                                            Text {
                                                                text: "Nueva oferta: " + modelData.entrantes_resumen
                                                                font.family: Theme.fontBody
                                                                font.pixelSize: 11
                                                                color: Theme.textPrimary
                                                                wrapMode: Text.WordWrap
                                                                Layout.fillWidth: true
                                                            }
                                                            RowLayout {
                                                                spacing: 6
                                                                NexoraButton {
                                                                    text: "Aceptar nueva oferta"
                                                                    implicitHeight: 28
                                                                    variant: "primary"
                                                                    onClicked: plannerImportVm.resolveAmbiguity(modelData.grupo_id, "adopt_incoming")
                                                                }
                                                                NexoraButton {
                                                                    text: "Conservar anterior"
                                                                    implicitHeight: 28
                                                                    variant: "secondary"
                                                                    onClicked: plannerImportVm.resolveAmbiguity(modelData.grupo_id, "keep_existing")
                                                                }
                                                                NexoraButton {
                                                                    text: "Mantener ambas"
                                                                    implicitHeight: 28
                                                                    variant: "ghost"
                                                                    onClicked: plannerImportVm.resolveAmbiguity(modelData.grupo_id, "keep_both")
                                                                }
                                                            }
                                                        }
                                                    }
                                                }
                                            }
                                        }

                                        NexoraTabContent {
                                            Layout.fillWidth: true
                                            Layout.fillHeight: true
                                            currentIndex: root.activeConfidenceIndex

                                            ListView {
                                                anchors.fill: parent
                                                clip: true
                                                spacing: 8
                                                model: plannerImportVm.filteredHistoricalMatches

                                                delegate: Rectangle {
                                                    required property var modelData
                                                    width: ListView.view.width
                                                    implicitHeight: matchCol.implicitHeight + 22
                                                    height: implicitHeight
                                                    radius: Theme.radiusSm
                                                    color: Theme.surfaceSecondary
                                                    border.width: 1
                                                    border.color: Theme.border

                                                    ColumnLayout {
                                                        id: matchCol
                                                        anchors.fill: parent
                                                        anchors.margins: 11
                                                        spacing: 6

                                                        RowLayout {
                                                            Layout.fillWidth: true
                                                            spacing: 8

                                                            Text {
                                                                text: modelData.asignatura_codigo + " - " + modelData.asignatura_nombre + " · Grupo " + modelData.grupo_objetivo_codigo
                                                                font.family: Theme.fontMono
                                                                font.pixelSize: 13
                                                                font.weight: Font.Bold
                                                                color: Theme.textPrimary
                                                            }
                                                            NexoraBadge {
                                                                text: "Confianza " + modelData.nivel_confianza.toUpperCase() + " (" + modelData.puntaje.toFixed(1) + ")"
                                                                tone: root.confidenceTone(modelData.nivel_confianza)
                                                            }
                                                            NexoraBadge {
                                                                text: modelData.aviso_no_oficial
                                                                tone: Theme.warning
                                                            }
                                                            Item { Layout.fillWidth: true }
                                                            NexoraBadge {
                                                                text: "Estado: " + modelData.estado_validacion
                                                                tone: modelData.estado_validacion === "confirmada"
                                                                      ? Theme.success
                                                                      : (modelData.estado_validacion === "rechazada" ? Theme.error : Theme.neutral)
                                                            }
                                                        }

                                                        Text {
                                                            text: "Docente sugerido: " + modelData.docente_sugerido
                                                                  + "  |  Ubicación sugerida: " + modelData.ubicacion_sugerida
                                                                  + " [" + modelData.zona_sugerida + "]"
                                                                  + (modelData.disciplina_sugerida.length > 0 ? "  |  Disciplina: " + modelData.disciplina_sugerida : "")
                                                            font.family: Theme.fontBody
                                                            font.pixelSize: 12
                                                            color: Theme.textPrimary
                                                            wrapMode: Text.WordWrap
                                                            Layout.fillWidth: true
                                                        }

                                                        RowLayout {
                                                            Layout.fillWidth: true
                                                            spacing: 8

                                                            Text {
                                                                text: modelData.resumen_evidencia
                                                                font.family: Theme.fontBody
                                                                font.pixelSize: 11
                                                                color: Theme.textSecondary
                                                                Layout.fillWidth: true
                                                                elide: Text.ElideRight
                                                            }

                                                            NexoraButton {
                                                                text: "Confirmar"
                                                                implicitHeight: 30
                                                                variant: "primary"
                                                                onClicked: plannerImportVm.validateMatch(modelData.id, "confirmada")
                                                            }

                                                            NexoraButton {
                                                                text: "Cambiar docente"
                                                                implicitHeight: 30
                                                                variant: "secondary"
                                                                onClicked: {
                                                                    root.editingMatchId = modelData.id
                                                                    root.editingMatchLabel = modelData.asignatura_codigo + " - " + modelData.asignatura_nombre + " · Grupo " + modelData.grupo_objetivo_codigo
                                                                    changeTeacherNameField.text = modelData.docente_sugerido !== "Sin docente en histórico" ? modelData.docente_sugerido : ""
                                                                    changeTeacherIdField.text = ""
                                                                    changeTeacherPopup.open()
                                                                }
                                                            }

                                                            NexoraButton {
                                                                text: "Descartar"
                                                                implicitHeight: 30
                                                                variant: "secondary"
                                                                onClicked: plannerImportVm.validateMatch(modelData.id, "rechazada")
                                                            }
                                                        }
                                                    }
                                                }
                                            }
                                        }
                                    }

                                    // --- SUBVISTA 2: Generador optimo de horarios HiGHS MILP y Plan B ---
                                    PlannerScheduleBuilderView {
                                        visible: root.builderSubView === 2
                                        anchors.fill: parent
                                    }
                                }
                            }
                        }
                    }
                }

                // === TAB 1: Mi horario (Fase 2: Semanal / Diaria / Editor manual versionado / PDF) ===
                PlannerMyScheduleView {
                    visible: root.activeTab === 1
                    anchors.fill: parent
                }

                // === TAB 2: Calendario unificado (Fase 3: 100% offline, RRULE, .ics, Disponibilidad) ===
                PlannerCalendarView {
                    visible: root.activeTab === 2
                    anchors.fill: parent
                }
            }
        }
    }

    NexoraPopup {
        id: changeTeacherPopup
        modal: true
        focus: true
        anchors.centerIn: Overlay.overlay
        width: 440
        padding: 18
        closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutside

        background: Rectangle {
            radius: Theme.radiusMd
            color: Theme.surfaceElevated
            border.width: 1
            border.color: Theme.border
        }

        contentItem: ColumnLayout {
            spacing: 12

            Text {
                text: "Cambiar docente sugerido"
                font.family: Theme.fontDisplay
                font.pixelSize: 16
                font.weight: Font.Bold
                color: Theme.textPrimary
            }

            Text {
                text: root.editingMatchLabel + " · Se guardará como validación manual (no oficial)."
                font.family: Theme.fontBody
                font.pixelSize: 12
                color: Theme.textSecondary
                wrapMode: Text.WordWrap
                Layout.fillWidth: true
            }

            TextField {
                id: changeTeacherNameField
                Layout.fillWidth: true
                placeholderText: "Nombre completo del docente *"
                font.family: Theme.fontBody
                font.pixelSize: 12
                color: Theme.textPrimary
                placeholderTextColor: Theme.textSecondary
                background: Rectangle {
                    radius: Theme.radiusSm
                    color: Theme.surfaceSecondary
                    border.width: 1
                    border.color: changeTeacherNameField.activeFocus ? Theme.focus : Theme.border
                }
            }

            TextField {
                id: changeTeacherIdField
                Layout.fillWidth: true
                placeholderText: "Identificación / cédula (opcional)"
                font.family: Theme.fontMono
                font.pixelSize: 12
                color: Theme.textPrimary
                placeholderTextColor: Theme.textSecondary
                background: Rectangle {
                    radius: Theme.radiusSm
                    color: Theme.surfaceSecondary
                    border.width: 1
                    border.color: changeTeacherIdField.activeFocus ? Theme.focus : Theme.border
                }
            }

            RowLayout {
                Layout.fillWidth: true
                spacing: 8
                Item { Layout.fillWidth: true }
                NexoraButton {
                    text: "Cancelar"
                    variant: "secondary"
                    onClicked: changeTeacherPopup.close()
                }
                NexoraButton {
                    text: "Guardar docente"
                    variant: "primary"
                    onClicked: {
                        plannerImportVm.changeMatchTeacher(
                            root.editingMatchId,
                            changeTeacherNameField.text,
                            changeTeacherIdField.text
                        )
                        changeTeacherPopup.close()
                    }
                }
            }
        }
    }
}
