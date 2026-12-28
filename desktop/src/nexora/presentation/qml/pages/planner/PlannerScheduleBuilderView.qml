import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import themes 1.0
import components 1.0

RowLayout {
    id: builderRoot

    spacing: Theme.spaceMd

    property int newBlockDay: 0
    property int newBlockStart: 6
    property int newBlockEnd: 8
    property string highlightedSubjectCode: ""

    function focusSubjectInSelectedGroups(subjectCode) {
        highlightedSubjectCode = subjectCode
        highlightTimer.restart()
        altDetailFlickable.contentY = Math.max(0, selectedGroupsCard.y - 12)
    }

    function focusSubjectInPreviewGrid(subjectCode) {
        highlightedSubjectCode = subjectCode
        highlightTimer.restart()
        altDetailFlickable.contentY = Math.max(0, previewGridCard.y - 12)
    }

    Timer {
        id: highlightTimer
        interval: 1800
        repeat: false
        onTriggered: builderRoot.highlightedSubjectCode = ""
    }

    readonly property var dayBlockChoices: [
        { day: 0, label: "Todos los días" },
        { day: 1, label: "Lunes" },
        { day: 2, label: "Martes" },
        { day: 3, label: "Miércoles" },
        { day: 4, label: "Jueves" },
        { day: 5, label: "Viernes" },
        { day: 6, label: "Sábado" }
    ]
    readonly property var hourChoices: [6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20, 21, 22]
    readonly property var bufferChoices: [0, 15, 30, 45, 60, 90]
    readonly property var topKChoices: [1, 3, 5, 8, 10]

    function formatHourLabel(h) {
        return (h < 10 ? "0" : "") + h + ":00"
    }

    // === COLUMNA IZQUIERDA: Seleccion de asignaturas, disciplinas, docentes y reglas ===
    Flickable {
        id: leftConfigFlickable
        Layout.preferredWidth: 465
        Layout.fillHeight: true
        clip: true
        contentWidth: width
        contentHeight: leftConfigCol.implicitHeight + 12
        boundsBehavior: Flickable.StopAtBounds

        // Evita el salto drastico hacia arriba cuando un Repeater reconstruye tarjetas de docentes/grupos
        property real _lockedScrollY: -1
        property bool _preservingScroll: false

        function lockScrollPosition() {
            _lockedScrollY = contentY
            _preservingScroll = true
            scrollRestoreTimer.restart()
        }

        function _applyLockedScroll() {
            if (!_preservingScroll || _lockedScrollY < 0)
                return
            var maxY = Math.max(0, contentHeight - height)
            var targetY = Math.max(0, Math.min(maxY, _lockedScrollY))
            if (Math.abs(contentY - targetY) > 0.5) {
                contentY = targetY
            }
        }

        onContentHeightChanged: {
            if (_preservingScroll) {
                _applyLockedScroll()
            }
        }

        Timer {
            id: scrollRestoreTimer
            interval: 60
            repeat: false
            onTriggered: {
                leftConfigFlickable._applyLockedScroll()
                leftConfigFlickable._preservingScroll = false
                leftConfigFlickable._lockedScrollY = -1
            }
        }

        ColumnLayout {
            id: leftConfigCol
            width: parent.width
            spacing: Theme.spaceMd

            // 1. Seleccion de asignaturas objetivo
            NexoraCard {
                objectName: "tutorialBuilderSubjects"
                Layout.fillWidth: true
                title: "1. Asignaturas objetivo (" + plannerBuilderVm.selectedSubjectsCount + " seleccionadas)"
                subtitle: plannerBuilderVm.activePeriodCode.length > 0
                          ? "Periodo activo: " + plannerBuilderVm.activePeriodCode
                          : "Importa primero un PDF de oferta académica"

                RowLayout {
                    Layout.fillWidth: true
                    spacing: 8

                    TextField {
                        id: subjSearchInput
                        Layout.fillWidth: true
                        placeholderText: "Buscar código o materia (ej. UPC08, UPC09, SS463)..."
                        color: Theme.textPrimary
                        placeholderTextColor: Theme.textSecondary
                        font.family: Theme.fontBody
                        font.pixelSize: 12
                        onTextChanged: plannerBuilderVm.setSubjectSearch(text)
                        background: Rectangle {
                            radius: Theme.radiusSm
                            color: Theme.surface
                            border.width: 1
                            border.color: subjSearchInput.activeFocus ? Theme.focus : Theme.border
                        }
                    }

                    NexoraButton {
                        text: "Limpiar"
                        variant: "ghost"
                        implicitHeight: 30
                        enabled: plannerBuilderVm.selectedSubjectsCount > 0
                        onClicked: plannerBuilderVm.clearSelectedSubjects()
                    }
                }

                ListView {
                    Layout.fillWidth: true
                    Layout.preferredHeight: 190
                    clip: true
                    spacing: 4
                    model: plannerBuilderVm.availableSubjects

                    delegate: Rectangle {
                        required property var modelData
                        width: ListView.view.width
                        height: 40
                        radius: Theme.radiusSm
                        color: modelData.selected ? Theme.selection : Theme.surfaceSecondary
                        border.width: modelData.selected ? 1.5 : 1
                        border.color: modelData.selected ? Theme.primary : Theme.border

                        RowLayout {
                            anchors.fill: parent
                            anchors.leftMargin: 10
                            anchors.rightMargin: 10
                            spacing: 8

                            Rectangle {
                                width: 16
                                height: 16
                                radius: 4
                                color: modelData.selected ? Theme.primary : "transparent"
                                border.width: 1.5
                                border.color: modelData.selected ? Theme.primary : Theme.textSecondary

                                Text {
                                    anchors.centerIn: parent
                                    visible: modelData.selected
                                    text: "✓"
                                    font.pixelSize: 11
                                    font.weight: Font.Bold
                                    color: Theme.primaryContrast
                                }
                            }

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
                                font.pixelSize: 11
                                color: Theme.textPrimary
                                elide: Text.ElideRight
                                Layout.fillWidth: true
                            }

                            Text {
                                text: modelData.grupos_count + " grp"
                                font.family: Theme.fontMono
                                font.pixelSize: 10
                                color: Theme.textSecondary
                            }
                        }

                        MouseArea {
                            anchors.fill: parent
                            cursorShape: Qt.PointingHandCursor
                            onClicked: plannerBuilderVm.toggleSubject(modelData.codigo)
                        }
                    }
                }
            }

            // 2. Disciplinas (UPC08/UPC09) y docentes preferidos
            NexoraCard {
                Layout.fillWidth: true
                visible: plannerBuilderVm.selectedSubjectsCount > 0
                title: "2. Disciplinas (UPC08/UPC09) y docentes"
                subtitle: "Elige tu disciplina deportiva/cultural (obligatorio si aplica) y docente preferido opcional."

                Repeater {
                    model: plannerBuilderVm.selectedSubjectCards
                    delegate: Rectangle {
                        id: subjPrefRow
                        required property var modelData
                        Layout.fillWidth: true
                        implicitHeight: prefRowCol.implicitHeight + 14
                        height: implicitHeight
                        radius: Theme.radiusSm
                        color: Theme.surfaceSecondary
                        border.width: 1
                        border.color: subjPrefRow.modelData.needs_discipline_selection ? Theme.warning : Theme.border

                        ColumnLayout {
                            id: prefRowCol
                            anchors.fill: parent
                            anchors.margins: 8
                            spacing: 6

                            RowLayout {
                                Layout.fillWidth: true
                                spacing: 6
                                Text {
                                    text: subjPrefRow.modelData.codigo
                                    font.family: Theme.fontMono
                                    font.pixelSize: 12
                                    font.weight: Font.Bold
                                    color: Theme.primary
                                }
                                Text {
                                    text: subjPrefRow.modelData.nombre
                                    font.family: Theme.fontBody
                                    font.pixelSize: 11
                                    color: Theme.textPrimary
                                    elide: Text.ElideRight
                                    Layout.fillWidth: true
                                }
                                NexoraBadge {
                                    visible: subjPrefRow.modelData.needs_discipline_selection
                                    text: "Elige disciplina"
                                    tone: Theme.warning
                                }
                                NexoraBadge {
                                    visible: subjPrefRow.modelData.preferred_level !== "indiferente"
                                    text: subjPrefRow.modelData.preferred_level.toUpperCase()
                                    tone: subjPrefRow.modelData.preferred_level === "preferido" ? Theme.success : Theme.info
                                }
                            }

                            // Selector obligatorio de tipo de clase / disciplina (UPC08 Deporte / UPC09 Cultura)
                            ColumnLayout {
                                Layout.fillWidth: true
                                visible: subjPrefRow.modelData.has_disciplines
                                spacing: 4

                                Text {
                                    text: "Tipo de clase / Disciplina (selecciona una o más):"
                                    font.family: Theme.fontBody
                                    font.pixelSize: 11
                                    font.weight: Font.DemiBold
                                    color: subjPrefRow.modelData.needs_discipline_selection ? Theme.warning : Theme.textSecondary
                                }

                                Flow {
                                    Layout.fillWidth: true
                                    spacing: 4

                                    Repeater {
                                        model: subjPrefRow.modelData.disciplines
                                        delegate: NexoraButton {
                                            required property var modelData
                                            text: modelData.name + (modelData.is_official ? "" : " (Inf.)")
                                            implicitHeight: 26
                                            variant: modelData.selected ? "primary" : "secondary"
                                            onClicked: {
                                                leftConfigFlickable.lockScrollPosition()
                                                plannerBuilderVm.toggleDiscipline(
                                                    subjPrefRow.modelData.codigo,
                                                    modelData.name
                                                )
                                            }
                                        }
                                    }
                                }
                            }

                            Text {
                                visible: subjPrefRow.modelData.needs_discipline_selection
                                text: "Elige una o más disciplinas arriba para ver únicamente sus docentes."
                                font.family: Theme.fontBody
                                font.pixelSize: 10
                                font.italic: true
                                color: Theme.textSecondary
                                wrapMode: Text.WordWrap
                                Layout.fillWidth: true
                            }

                            Text {
                                visible: subjPrefRow.modelData.teachers.length === 0 && !subjPrefRow.modelData.needs_discipline_selection
                                text: "Sin docentes oficiales ni inferidos aún. Importa un PDF histórico y pulsa 'Ejecutar comparación histórica'."
                                font.family: Theme.fontBody
                                font.pixelSize: 10
                                font.italic: true
                                color: Theme.textSecondary
                                wrapMode: Text.WordWrap
                                Layout.fillWidth: true
                            }

                            // Docentes agrupados por disciplina cuando la asignatura tiene disciplinas
                            ColumnLayout {
                                Layout.fillWidth: true
                                spacing: 6
                                visible: subjPrefRow.modelData.has_disciplines
                                         && !subjPrefRow.modelData.needs_discipline_selection
                                         && subjPrefRow.modelData.teachers_by_discipline.length > 0

                                NexoraButton {
                                    text: "Docente: Indiferente"
                                    implicitHeight: 24
                                    variant: subjPrefRow.modelData.preferred_level === "indiferente" ? "primary" : "ghost"
                                    onClicked: {
                                        leftConfigFlickable.lockScrollPosition()
                                        plannerBuilderVm.setTeacherPreference(subjPrefRow.modelData.codigo, "", "", "indiferente")
                                    }
                                }

                                Repeater {
                                    model: subjPrefRow.modelData.teachers_by_discipline
                                    delegate: ColumnLayout {
                                        id: discGroupCol
                                        required property var modelData
                                        Layout.fillWidth: true
                                        spacing: 4

                                        Text {
                                            text: "Docentes · " + discGroupCol.modelData.discipline + ":"
                                            font.family: Theme.fontBody
                                            font.pixelSize: 11
                                            font.weight: Font.DemiBold
                                            color: Theme.textSecondary
                                        }

                                        Flow {
                                            Layout.fillWidth: true
                                            spacing: 4

                                            Repeater {
                                                model: discGroupCol.modelData.teachers
                                                delegate: NexoraButton {
                                                    required property var modelData
                                                    readonly property string teacherLevel: (subjPrefRow.modelData.selected_teacher_levels && subjPrefRow.modelData.selected_teacher_levels[modelData.identificacion])
                                                                                           ? subjPrefRow.modelData.selected_teacher_levels[modelData.identificacion]
                                                                                           : ""
                                                    readonly property bool isChosen: teacherLevel.length > 0
                                                    text: modelData.nombre
                                                          + (modelData.es_oficial ? "" : " (Inf.)")
                                                          + (teacherLevel === "preferido" ? " ★" : (teacherLevel === "alternativo" ? " (Alt.)" : ""))
                                                    implicitHeight: 24
                                                    variant: teacherLevel === "preferido" ? "primary" : (teacherLevel === "alternativo" ? "primary" : "secondary")
                                                    onClicked: {
                                                        leftConfigFlickable.lockScrollPosition()
                                                        if (!isChosen) {
                                                            var nextLevel = subjPrefRow.modelData.preferred_level === "preferido" ? "alternativo" : "preferido"
                                                            plannerBuilderVm.setTeacherPreference(
                                                                subjPrefRow.modelData.codigo,
                                                                modelData.identificacion,
                                                                modelData.nombre,
                                                                nextLevel
                                                            )
                                                        } else if (teacherLevel === "preferido") {
                                                            plannerBuilderVm.setTeacherPreference(
                                                                subjPrefRow.modelData.codigo,
                                                                modelData.identificacion,
                                                                modelData.nombre,
                                                                "alternativo"
                                                            )
                                                        } else {
                                                            plannerBuilderVm.setTeacherPreference(
                                                                subjPrefRow.modelData.codigo,
                                                                modelData.identificacion,
                                                                "",
                                                                "indiferente"
                                                            )
                                                        }
                                                    }
                                                }
                                            }
                                        }
                                    }
                                }
                            }

                            // Docentes planos para asignaturas regulares sin disciplinas
                            Flow {
                                Layout.fillWidth: true
                                spacing: 4
                                visible: !subjPrefRow.modelData.has_disciplines
                                         && subjPrefRow.modelData.teachers.length > 0

                                NexoraButton {
                                    text: "Docente: Indiferente"
                                    implicitHeight: 24
                                    variant: subjPrefRow.modelData.preferred_level === "indiferente" ? "primary" : "ghost"
                                    onClicked: {
                                        leftConfigFlickable.lockScrollPosition()
                                        plannerBuilderVm.setTeacherPreference(subjPrefRow.modelData.codigo, "", "", "indiferente")
                                    }
                                }

                                Repeater {
                                    model: subjPrefRow.modelData.teachers
                                    delegate: NexoraButton {
                                        required property var modelData
                                        readonly property string teacherLevel: (subjPrefRow.modelData.selected_teacher_levels && subjPrefRow.modelData.selected_teacher_levels[modelData.identificacion])
                                                                               ? subjPrefRow.modelData.selected_teacher_levels[modelData.identificacion]
                                                                               : ""
                                        readonly property bool isChosen: teacherLevel.length > 0
                                        text: modelData.nombre
                                              + (modelData.es_oficial ? "" : " (Inf.)")
                                              + (teacherLevel === "preferido" ? " ★" : (teacherLevel === "alternativo" ? " (Alt.)" : ""))
                                        implicitHeight: 24
                                        variant: isChosen ? "primary" : "secondary"
                                        onClicked: {
                                            leftConfigFlickable.lockScrollPosition()
                                            if (!isChosen) {
                                                var nextLevel = subjPrefRow.modelData.preferred_level === "preferido" ? "alternativo" : "preferido"
                                                plannerBuilderVm.setTeacherPreference(
                                                    subjPrefRow.modelData.codigo,
                                                    modelData.identificacion,
                                                    modelData.nombre,
                                                    nextLevel
                                                )
                                            } else if (teacherLevel === "preferido") {
                                                plannerBuilderVm.setTeacherPreference(
                                                    subjPrefRow.modelData.codigo,
                                                    modelData.identificacion,
                                                    modelData.nombre,
                                                    "alternativo"
                                                )
                                            } else {
                                                plannerBuilderVm.setTeacherPreference(
                                                    subjPrefRow.modelData.codigo,
                                                    modelData.identificacion,
                                                    "",
                                                    "indiferente"
                                                )
                                            }
                                        }
                                    }
                                }
                            }

                            // Selector opcional de grupo especifico con sincronizacion Docente <-> Grupo (Caso 4)
                            ColumnLayout {
                                Layout.fillWidth: true
                                spacing: 4
                                visible: !subjPrefRow.modelData.needs_discipline_selection
                                         && subjPrefRow.modelData.groups
                                         && subjPrefRow.modelData.groups.length > 0

                                Text {
                                    text: "Grupo específico (opcional · clic: ★ Priorizar → 🔒 Fijar → Quitar):"
                                    font.family: Theme.fontBody
                                    font.pixelSize: 10
                                    font.weight: Font.DemiBold
                                    color: Theme.textSecondary
                                    wrapMode: Text.WordWrap
                                    Layout.fillWidth: true
                                }

                                Flow {
                                    Layout.fillWidth: true
                                    spacing: 4

                                    NexoraButton {
                                        text: "Grupo: Automático"
                                        implicitHeight: 24
                                        variant: subjPrefRow.modelData.selected_group_mode === "ninguno" ? "primary" : "ghost"
                                        onClicked: {
                                            leftConfigFlickable.lockScrollPosition()
                                            plannerBuilderVm.selectSubjectGroup(
                                                subjPrefRow.modelData.codigo, -1, "ninguno"
                                            )
                                        }
                                    }

                                    Repeater {
                                        model: subjPrefRow.modelData.groups
                                        delegate: NexoraButton {
                                            required property var modelData
                                            text: "G" + modelData.codigo_canonico
                                                  + (modelData.mode === "preferido" ? " ★" : (modelData.mode === "fijado" ? " 🔒" : ""))
                                                  + " · " + modelData.sesiones_corto
                                            implicitHeight: 24
                                            variant: modelData.mode === "fijado"
                                                     ? "danger"
                                                     : (modelData.mode === "preferido" ? "primary" : "secondary")
                                            onClicked: {
                                                leftConfigFlickable.lockScrollPosition()
                                                if (modelData.mode === "ninguno") {
                                                    plannerBuilderVm.selectSubjectGroup(
                                                        subjPrefRow.modelData.codigo,
                                                        modelData.grupo_id,
                                                        "preferido"
                                                    )
                                                } else if (modelData.mode === "preferido") {
                                                    plannerBuilderVm.selectSubjectGroup(
                                                        subjPrefRow.modelData.codigo,
                                                        modelData.grupo_id,
                                                        "fijado"
                                                    )
                                                } else {
                                                    plannerBuilderVm.selectSubjectGroup(
                                                        subjPrefRow.modelData.codigo,
                                                        modelData.grupo_id,
                                                        "ninguno"
                                                    )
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

            // 3. Restricciones duras vs. Preferencias blandas (layout responsivo sin recortes)
            NexoraCard {
                objectName: "tutorialBuilderRules"
                Layout.fillWidth: true
                clip: true
                title: "3. Reglas duras vs. blandas"
                subtitle: "Las franjas prohibidas nunca se violan; el rango preferido admite flexibilidad si hace falta."

                // Rango preferido blando (ComboBox limpios y compactos)
                Text {
                    text: "Franja preferida (blanda): "
                          + builderRoot.formatHourLabel(plannerBuilderVm.softStartHour) + " – "
                          + builderRoot.formatHourLabel(plannerBuilderVm.softEndHour)
                    font.family: Theme.fontBody
                    font.pixelSize: 12
                    font.weight: Font.DemiBold
                    color: Theme.textPrimary
                    wrapMode: Text.WordWrap
                    Layout.fillWidth: true
                }

                RowLayout {
                    Layout.fillWidth: true
                    spacing: 8

                    Text { text: "Desde:"; font.family: Theme.fontBody; font.pixelSize: 11; color: Theme.textSecondary }
                    NexoraComboBox {
                        Layout.fillWidth: true
                        model: builderRoot.hourChoices.slice(0, 16)
                        displayText: builderRoot.formatHourLabel(plannerBuilderVm.softStartHour)
                        currentIndex: Math.max(0, builderRoot.hourChoices.indexOf(plannerBuilderVm.softStartHour))
                        onActivated: function(idx) {
                            plannerBuilderVm.setSoftStartHour(builderRoot.hourChoices[idx])
                        }
                        delegate: ItemDelegate {
                            required property var modelData
                            required property int index
                            width: parent ? parent.width : 100
                            contentItem: Text {
                                text: builderRoot.formatHourLabel(parent.modelData)
                                color: Theme.textPrimary
                                font.family: Theme.fontBody
                                font.pixelSize: 12
                                verticalAlignment: Text.AlignVCenter
                            }
                            background: Rectangle { color: parent.highlighted ? Theme.selection : "transparent" }
                        }
                    }

                    Text { text: "Hasta:"; font.family: Theme.fontBody; font.pixelSize: 11; color: Theme.textSecondary }
                    NexoraComboBox {
                        Layout.fillWidth: true
                        model: builderRoot.hourChoices.slice(1)
                        displayText: builderRoot.formatHourLabel(plannerBuilderVm.softEndHour)
                        currentIndex: Math.max(0, builderRoot.hourChoices.slice(1).indexOf(plannerBuilderVm.softEndHour))
                        onActivated: function(idx) {
                            plannerBuilderVm.setSoftEndHour(builderRoot.hourChoices.slice(1)[idx])
                        }
                        delegate: ItemDelegate {
                            required property var modelData
                            required property int index
                            width: parent ? parent.width : 100
                            contentItem: Text {
                                text: builderRoot.formatHourLabel(parent.modelData)
                                color: Theme.textPrimary
                                font.family: Theme.fontBody
                                font.pixelSize: 12
                                verticalAlignment: Text.AlignVCenter
                            }
                            background: Rectangle { color: parent.highlighted ? Theme.selection : "transparent" }
                        }
                    }
                }

                // Franjas estrictamente prohibidas (duras) en 2 filas limpias
                Text {
                    text: "Franjas estrictamente prohibidas (nunca programar):"
                    font.family: Theme.fontBody
                    font.pixelSize: 12
                    font.weight: Font.DemiBold
                    color: Theme.textPrimary
                    wrapMode: Text.WordWrap
                    Layout.fillWidth: true
                    Layout.topMargin: 4
                }

                // Accesos rapidos predefinidos: 06:00-08:00 y 12:00-14:00 (almuerzo)
                RowLayout {
                    Layout.fillWidth: true
                    spacing: 6

                    NexoraButton {
                        text: plannerBuilderVm.noSixAmActive ? "✓ Nunca 06:00–08:00" : "+ Prohibir 06:00–08:00"
                        implicitHeight: 30
                        Layout.fillWidth: true
                        variant: plannerBuilderVm.noSixAmActive ? "danger" : "secondary"
                        onClicked: plannerBuilderVm.toggleNoSixAm()
                    }

                    NexoraButton {
                        text: plannerBuilderVm.noLunchActive ? "✓ Nunca 12:00–14:00" : "+ Prohibir 12:00–14:00"
                        implicitHeight: 30
                        Layout.fillWidth: true
                        variant: plannerBuilderVm.noLunchActive ? "danger" : "secondary"
                        onClicked: plannerBuilderVm.toggleNoLunch()
                    }
                }

                // Bloqueo personalizado en 2 filas amplias sin solapamientos
                NexoraComboBox {
                    Layout.fillWidth: true
                    model: builderRoot.dayBlockChoices
                    textRole: "label"
                    onCurrentIndexChanged: {
                        if (currentIndex >= 0) builderRoot.newBlockDay = builderRoot.dayBlockChoices[currentIndex].day
                    }
                }

                RowLayout {
                    Layout.fillWidth: true
                    spacing: 8

                    Text { text: "Desde:"; font.family: Theme.fontBody; font.pixelSize: 11; color: Theme.textSecondary }
                    NexoraComboBox {
                        Layout.fillWidth: true
                        model: builderRoot.hourChoices.slice(0, 16)
                        displayText: builderRoot.formatHourLabel(builderRoot.newBlockStart)
                        currentIndex: Math.max(0, builderRoot.hourChoices.indexOf(builderRoot.newBlockStart))
                        onActivated: function(idx) {
                            builderRoot.newBlockStart = builderRoot.hourChoices[idx]
                            if (builderRoot.newBlockEnd <= builderRoot.newBlockStart) {
                                builderRoot.newBlockEnd = Math.min(22, builderRoot.newBlockStart + 1)
                            }
                        }
                        delegate: ItemDelegate {
                            required property var modelData
                            required property int index
                            width: parent ? parent.width : 110
                            contentItem: Text {
                                text: builderRoot.formatHourLabel(parent.modelData)
                                color: Theme.textPrimary
                                font.family: Theme.fontBody
                                font.pixelSize: 12
                                verticalAlignment: Text.AlignVCenter
                            }
                            background: Rectangle { color: parent.highlighted ? Theme.selection : "transparent" }
                        }
                    }

                    Text { text: "Hasta:"; font.family: Theme.fontBody; font.pixelSize: 11; color: Theme.textSecondary }
                    NexoraComboBox {
                        Layout.fillWidth: true
                        model: builderRoot.hourChoices.slice(1)
                        displayText: builderRoot.formatHourLabel(builderRoot.newBlockEnd)
                        currentIndex: Math.max(0, builderRoot.hourChoices.slice(1).indexOf(builderRoot.newBlockEnd))
                        onActivated: function(idx) {
                            builderRoot.newBlockEnd = builderRoot.hourChoices.slice(1)[idx]
                        }
                        delegate: ItemDelegate {
                            required property var modelData
                            required property int index
                            width: parent ? parent.width : 110
                            contentItem: Text {
                                text: builderRoot.formatHourLabel(parent.modelData)
                                color: Theme.textPrimary
                                font.family: Theme.fontBody
                                font.pixelSize: 12
                                verticalAlignment: Text.AlignVCenter
                            }
                            background: Rectangle { color: parent.highlighted ? Theme.selection : "transparent" }
                        }
                    }
                }

                NexoraButton {
                    text: "+ Añadir bloqueo horario"
                    implicitHeight: 30
                    Layout.fillWidth: true
                    variant: "secondary"
                    onClicked: plannerBuilderVm.addForbiddenWindow(
                        builderRoot.newBlockDay,
                        builderRoot.newBlockStart,
                        builderRoot.newBlockEnd,
                        ""
                    )
                }

                Flow {
                    Layout.fillWidth: true
                    spacing: 6
                    visible: plannerBuilderVm.forbiddenWindows.length > 0

                    Repeater {
                        model: plannerBuilderVm.forbiddenWindows
                        delegate: NexoraButton {
                            required property var modelData
                            text: "✕ " + modelData.dia_label + " " + modelData.rango_texto
                            implicitHeight: 26
                            variant: "danger"
                            onClicked: plannerBuilderVm.removeForbiddenWindow(modelData.index)
                        }
                    }
                }

                // Toggles organizados sin recortes de texto y adaptados a Claro/Oscuro
                GridLayout {
                    Layout.fillWidth: true
                    columns: 2
                    rowSpacing: 4
                    columnSpacing: 8

                    NexoraCheckBox {
                        Layout.fillWidth: true
                        text: "Permitir sábados"
                        checked: plannerBuilderVm.allowSaturdays
                        onToggled: plannerBuilderVm.setAllowSaturdays(checked)
                    }
                    NexoraCheckBox {
                        Layout.fillWidth: true
                        text: "Evitar sábados"
                        enabled: plannerBuilderVm.allowSaturdays
                        checked: plannerBuilderVm.avoidSaturdaysSoft
                        onToggled: plannerBuilderVm.setAvoidSaturdaysSoft(checked)
                    }
                    NexoraCheckBox {
                        Layout.fillWidth: true
                        text: "Excluir regionales"
                        checked: plannerBuilderVm.excludeRegional
                        onToggled: plannerBuilderVm.setExcludeRegional(checked)
                    }
                    NexoraCheckBox {
                        Layout.fillWidth: true
                        text: "Excluir admin."
                        checked: plannerBuilderVm.excludeAdmin
                        onToggled: plannerBuilderVm.setExcludeAdmin(checked)
                    }
                    NexoraCheckBox {
                        Layout.fillWidth: true
                        Layout.columnSpan: 2
                        text: "Día exclusivo para Actividad Cultural (UPC09 — Bellas Artes)"
                        checked: plannerBuilderVm.upcExclusiveDay
                        onToggled: plannerBuilderVm.setUpcExclusiveDay(checked)
                    }
                    NexoraCheckBox {
                        Layout.fillWidth: true
                        Layout.columnSpan: 2
                        text: "Minimizar huecos muertos entre clases"
                        checked: plannerBuilderVm.preferCompact
                        onToggled: plannerBuilderVm.setPreferCompact(checked)
                    }
                }

                // Buffer entre sedes y Top-K con ancho holgado
                RowLayout {
                    Layout.fillWidth: true
                    spacing: 8

                    Text { text: "Buffer sede:"; font.family: Theme.fontBody; font.pixelSize: 11; color: Theme.textSecondary }
                    NexoraComboBox {
                        Layout.fillWidth: true
                        model: builderRoot.bufferChoices
                        displayText: plannerBuilderVm.campusBufferMinutes + " min"
                        currentIndex: Math.max(0, builderRoot.bufferChoices.indexOf(plannerBuilderVm.campusBufferMinutes))
                        onActivated: function(idx) {
                            plannerBuilderVm.setCampusBufferMinutes(builderRoot.bufferChoices[idx])
                        }
                        delegate: ItemDelegate {
                            required property var modelData
                            required property int index
                            width: parent ? parent.width : 110
                            contentItem: Text {
                                text: parent.modelData + " min"
                                color: Theme.textPrimary
                                font.family: Theme.fontBody
                                font.pixelSize: 12
                                verticalAlignment: Text.AlignVCenter
                            }
                            background: Rectangle { color: parent.highlighted ? Theme.selection : "transparent" }
                        }
                    }

                    Text { text: "Opciones:"; font.family: Theme.fontBody; font.pixelSize: 11; color: Theme.textSecondary }
                    NexoraComboBox {
                        Layout.fillWidth: true
                        Layout.minimumWidth: 115
                        model: builderRoot.topKChoices
                        displayText: "Top " + plannerBuilderVm.maxAlternatives
                        currentIndex: Math.max(0, builderRoot.topKChoices.indexOf(plannerBuilderVm.maxAlternatives))
                        onActivated: function(idx) {
                            plannerBuilderVm.setMaxAlternatives(builderRoot.topKChoices[idx])
                        }
                        delegate: ItemDelegate {
                            required property var modelData
                            required property int index
                            width: parent ? parent.width : 115
                            contentItem: Text {
                                text: "Top " + parent.modelData
                                color: Theme.textPrimary
                                font.family: Theme.fontBody
                                font.pixelSize: 12
                                verticalAlignment: Text.AlignVCenter
                            }
                            background: Rectangle { color: parent.highlighted ? Theme.selection : "transparent" }
                        }
                    }
                }
            }
        }
    }

    // === COLUMNA DERECHA: Ejecucion, Plan B, Comparador de opciones y Previsualizacion ===
    ColumnLayout {
        objectName: "tutorialBuilderRightPanel"
        Layout.fillWidth: true
        Layout.fillHeight: true
        spacing: Theme.spaceMd

        Connections {
            target: plannerBuilderVm
            function onResultsChanged() {
                if (plannerBuilderVm.alternatives.length > 0 && appShell) {
                    appShell.requestTutorialIfNeeded("planner_results")
                }
            }
        }

        // Barra de ejecucion y estado de ScheduleSolveOutcome
        NexoraCard {
            objectName: "tutorialBuilderGenerateBar"
            Layout.fillWidth: true
            title: "Generador inteligente de horarios y alternativas"
            subtitle: plannerBuilderVm.hasResult
                      ? plannerBuilderVm.outcomeDetail + " (" + plannerBuilderVm.solveTimeText + ")"
                      : "Configura tus materias y preferencias a la izquierda y genera alternativas matemáticamente libres de cruces."

            RowLayout {
                Layout.fillWidth: true
                spacing: 8

                NexoraButton {
                    text: plannerBuilderVm.hasPlanBConstraints
                          ? "Recalcular Plan B"
                          : "Generar horarios óptimos"
                    variant: "primary"
                    enabled: !plannerBuilderVm.busy && plannerBuilderVm.activePeriodId >= 0 && !plannerBuilderVm.isGenerationLocked
                    onClicked: plannerBuilderVm.generateSchedules()
                }

                NexoraButton {
                    visible: plannerBuilderVm.busy
                    text: "Cancelar"
                    variant: "danger"
                    onClicked: plannerBuilderVm.cancelGeneration()
                }

                NexoraButton {
                    visible: plannerBuilderVm.hasResult && !plannerBuilderVm.busy
                    text: "Reiniciar"
                    variant: "ghost"
                    onClicked: plannerBuilderVm.clearResults()
                }

                NexoraButton {
                    visible: plannerBuilderVm.hasPlanBConstraints
                    text: "Limpiar Plan B (" + plannerBuilderVm.lockedCount + " fij. / " + plannerBuilderVm.excludedCount + " excl.)"
                    variant: "secondary"
                    onClicked: plannerBuilderVm.clearPlanBConstraints()
                }

                Item { Layout.fillWidth: true }

                NexoraBadge {
                    visible: plannerBuilderVm.hasResult
                    text: plannerBuilderVm.outcomeLabel
                    tone: plannerBuilderVm.outcomeIsOptimal
                          ? Theme.success
                          : (plannerBuilderVm.outcomeFeasibility === "FEASIBLE_COMPLETE"
                             ? Theme.info
                             : (plannerBuilderVm.outcomeFeasibility === "FEASIBLE_PARTIAL" ? Theme.warning : Theme.error))
                }
            }

            // Aviso de bloqueo por horario matriculado vigente
            Rectangle {
                visible: plannerBuilderVm.isGenerationLocked
                Layout.fillWidth: true
                implicitHeight: lockRow.implicitHeight + 18
                height: implicitHeight
                radius: Theme.radiusSm
                color: Qt.rgba(Theme.info.r, Theme.info.g, Theme.info.b, 0.14)
                border.width: 1
                border.color: Theme.info

                RowLayout {
                    id: lockRow
                    anchors.fill: parent
                    anchors.margins: 10
                    spacing: 10

                    Text {
                        Layout.fillWidth: true
                        text: plannerBuilderVm.generationLockMessage
                        font.family: Theme.fontBody
                        font.pixelSize: 12
                        color: Theme.textPrimary
                        wrapMode: Text.WordWrap
                    }

                    NexoraButton {
                        text: "Ir a Mi horario"
                        variant: "primary"
                        onClicked: plannerBuilderVm.openMyScheduleTab()
                    }
                }
            }

            // Diagnostico de infactibilidad cuando aplica
            Rectangle {
                visible: plannerBuilderVm.diagnostics.length > 0
                Layout.fillWidth: true
                implicitHeight: diagCol.implicitHeight + 16
                height: implicitHeight
                radius: Theme.radiusSm
                color: Qt.rgba(Theme.error.r, Theme.error.g, Theme.error.b, 0.12)
                border.width: 1
                border.color: Theme.error

                ColumnLayout {
                    id: diagCol
                    anchors.fill: parent
                    anchors.margins: 8
                    spacing: 4

                    Text {
                        text: "Diagnóstico de conflictos detectados:"
                        font.family: Theme.fontDisplay
                        font.pixelSize: 12
                        font.weight: Font.Bold
                        color: Theme.error
                    }

                    Repeater {
                        model: plannerBuilderVm.diagnostics
                        delegate: Text {
                            required property string modelData
                            text: "• " + modelData
                            font.family: Theme.fontBody
                            font.pixelSize: 11
                            color: Theme.textPrimary
                            wrapMode: Text.WordWrap
                            Layout.fillWidth: true
                        }
                    }

                    // Soluciones sugeridas en 1 clic (Caso 3)
                    ColumnLayout {
                        Layout.fillWidth: true
                        Layout.topMargin: 4
                        spacing: 4
                        visible: plannerBuilderVm.diagnosticActions.length > 0

                        Text {
                            text: "Soluciones sugeridas (1 clic para ajustar y reintentar):"
                            font.family: Theme.fontBody
                            font.pixelSize: 11
                            font.weight: Font.DemiBold
                            color: Theme.textPrimary
                        }

                        Flow {
                            Layout.fillWidth: true
                            spacing: 6

                            Repeater {
                                model: plannerBuilderVm.diagnosticActions
                                delegate: NexoraButton {
                                    required property var modelData
                                    text: "⚡ " + modelData.sugerencia_texto
                                    implicitHeight: 28
                                    variant: "secondary"
                                    enabled: !plannerBuilderVm.busy
                                    onClicked: plannerBuilderVm.applyDiagnosticSuggestion(modelData.index)
                                }
                            }
                        }
                    }
                }
            }
        }

        // Selector de alternativas Top-K
        Flow {
            objectName: "tutorialBuilderAltSelector"
            Layout.fillWidth: true
            spacing: 8
            visible: plannerBuilderVm.alternatives.length > 0

            Repeater {
                model: plannerBuilderVm.alternatives
                delegate: NexoraButton {
                    required property int index
                    required property var modelData
                    text: (modelData.es_parcial ? "⚠ Parcial #" : "Opción #") + modelData.rank
                          + " · " + modelData.puntaje.toFixed(0) + "%"
                    implicitHeight: 34
                    variant: plannerBuilderVm.selectedAlternativeIndex === index
                             ? (modelData.es_parcial ? "danger" : "primary")
                             : "secondary"
                    onClicked: plannerBuilderVm.selectAlternative(index)
                }
            }
        }

        // Detalle y previsualizacion de la alternativa seleccionada
        Flickable {
            id: altDetailFlickable
            Layout.fillWidth: true
            Layout.fillHeight: true
            clip: true
            visible: plannerBuilderVm.alternatives.length > 0
            contentWidth: width
            contentHeight: altDetailCol.implicitHeight + 12
            boundsBehavior: Flickable.StopAtBounds

            ColumnLayout {
                id: altDetailCol
                width: parent.width
                spacing: Theme.spaceMd

                // Resumen, sacrificios y guardado
                NexoraCard {
                    Layout.fillWidth: true
                    readonly property var curAlt: plannerBuilderVm.alternatives.length > 0
                                                  ? plannerBuilderVm.alternatives[Math.min(plannerBuilderVm.selectedAlternativeIndex, plannerBuilderVm.alternatives.length - 1)]
                                                  : null
                    title: curAlt
                           ? ((curAlt.es_parcial ? "⚠ Alternativa PARCIAL #" : "Alternativa #") + curAlt.rank
                              + " · Compatibilidad " + curAlt.puntaje.toFixed(1) + "% · " + curAlt.status_label)
                           : "Alternativa"
                    subtitle: curAlt ? curAlt.resumen : ""

                    Repeater {
                        model: parent.curAlt ? parent.curAlt.sacrificios : []
                        delegate: Text {
                            required property string modelData
                            text: "• " + modelData
                            font.family: Theme.fontBody
                            font.pixelSize: 11
                            color: Theme.textSecondary
                            wrapMode: Text.WordWrap
                            Layout.fillWidth: true
                        }
                    }

                    Flow {
                        Layout.fillWidth: true
                        Layout.topMargin: 4
                        spacing: 6
                        visible: plannerBuilderVm.selectedAlternativeActions.length > 0

                        Repeater {
                            model: plannerBuilderVm.selectedAlternativeActions
                            delegate: NexoraButton {
                                required property var modelData
                                text: "⚡ " + modelData.sugerencia_texto
                                implicitHeight: 26
                                variant: "secondary"
                                enabled: !plannerBuilderVm.busy
                                onClicked: plannerBuilderVm.applyAlternativeSuggestion(modelData.index)
                            }
                        }
                    }

                    RowLayout {
                        objectName: "tutorialBuilderSaveBar"
                        Layout.fillWidth: true
                        spacing: 8
                        Layout.topMargin: 4

                        TextField {
                            id: saveNameInput
                            Layout.fillWidth: true
                            placeholderText: "Nombre opcional del horario (ej. Plan A - Sin sábados)..."
                            color: Theme.textPrimary
                            placeholderTextColor: Theme.textSecondary
                            font.family: Theme.fontBody
                            font.pixelSize: 12
                            background: Rectangle {
                                radius: Theme.radiusSm
                                color: Theme.surface
                                border.width: 1
                                border.color: saveNameInput.activeFocus ? Theme.focus : Theme.border
                            }
                        }

                        NexoraButton {
                            text: "Guardar (Planificado)"
                            variant: "primary"
                            implicitHeight: 34
                            onClicked: plannerBuilderVm.saveSelectedAlternative(saveNameInput.text, false)
                        }

                        NexoraButton {
                            text: "Guardar como Matriculado"
                            variant: "secondary"
                            implicitHeight: 34
                            onClicked: plannerBuilderVm.saveSelectedAlternative(saveNameInput.text, true)
                        }
                    }
                }

                // Grupos de la alternativa con acciones Plan B adaptativo (Fijar / Sin cupo)
                NexoraCard {
                    id: selectedGroupsCard
                    objectName: "tutorialBuilderAltGroups"
                    Layout.fillWidth: true
                    title: "Grupos seleccionados · Acciones Plan B adaptativo"
                    subtitle: "Marca como 'Fijado' lo que ya matriculaste y 'Sin cupo' el grupo cerrado; luego pulsa 'Recalcular Plan B'."

                    Repeater {
                        model: plannerBuilderVm.selectedAlternativeGroups
                        delegate: Rectangle {
                            required property var modelData
                            readonly property bool isHighlighted: builderRoot.highlightedSubjectCode === modelData.asignatura_codigo
                            Layout.fillWidth: true
                            Layout.fillHeight: false
                            Layout.preferredHeight: grpRowCol.implicitHeight + 16
                            radius: Theme.radiusSm
                            color: isHighlighted
                                   ? Qt.rgba(Theme.primary.r, Theme.primary.g, Theme.primary.b, 0.22)
                                   : (modelData.is_locked
                                      ? Qt.rgba(Theme.success.r, Theme.success.g, Theme.success.b, 0.12)
                                      : (modelData.is_excluded
                                         ? Qt.rgba(Theme.error.r, Theme.error.g, Theme.error.b, 0.12)
                                         : Theme.surfaceSecondary))
                            border.width: isHighlighted ? 2 : 1
                            border.color: isHighlighted
                                          ? Theme.primary
                                          : (modelData.is_locked
                                             ? Theme.success
                                             : (modelData.is_excluded ? Theme.error : Theme.border))

                            Behavior on color { ColorAnimation { duration: Motion.stateTransition } }
                            Behavior on border.color { ColorAnimation { duration: Motion.stateTransition } }

                            MouseArea {
                                anchors.fill: parent
                                cursorShape: Qt.PointingHandCursor
                                onClicked: builderRoot.focusSubjectInPreviewGrid(modelData.asignatura_codigo)
                            }

                            ColumnLayout {
                                id: grpRowCol
                                anchors.left: parent.left
                                anchors.right: parent.right
                                anchors.top: parent.top
                                anchors.margins: 8
                                spacing: 4

                                RowLayout {
                                    Layout.fillWidth: true
                                    spacing: 8

                                    Text {
                                        text: modelData.asignatura_codigo + " · G" + modelData.codigo_canonico
                                        font.family: Theme.fontMono
                                        font.pixelSize: 12
                                        font.weight: Font.Bold
                                        color: Theme.primary
                                    }
                                    Text {
                                        text: modelData.asignatura_nombre
                                        font.family: Theme.fontBody
                                        font.pixelSize: 12
                                        font.weight: Font.DemiBold
                                        color: Theme.textPrimary
                                        elide: Text.ElideRight
                                        Layout.fillWidth: true
                                    }
                                    NexoraButton {
                                        text: modelData.is_locked ? "✓ Fijado" : "Fijar"
                                        implicitHeight: 26
                                        variant: modelData.is_locked ? "primary" : "secondary"
                                        onClicked: plannerBuilderVm.toggleLockGroup(modelData.grupo_id)
                                    }
                                    NexoraButton {
                                        text: modelData.is_excluded ? "✕ Sin cupo" : "Sin cupo"
                                        implicitHeight: 26
                                        variant: modelData.is_excluded ? "danger" : "ghost"
                                        onClicked: plannerBuilderVm.toggleExcludeGroup(modelData.grupo_id)
                                    }
                                }

                                Text {
                                    text: modelData.sesiones_resumen + "  |  " + modelData.docente_display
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

                // Previsualizacion compacta en grilla semanal
                NexoraCard {
                    id: previewGridCard
                    Layout.fillWidth: true
                    title: "Vista previa semanal"
                    subtitle: "Columnas dinámicas (omite días vacíos) y bloques de 2 horas"

                    ColumnLayout {
                        id: previewGridCol
                        Layout.fillWidth: true
                        spacing: 4
                        readonly property var grid: plannerBuilderVm.selectedAlternativePreviewGrid
                        readonly property real slotHeight: 60
                        readonly property real slotSpacing: 4
                        readonly property real slotPitch: slotHeight + slotSpacing
                        readonly property real totalGridHeight: grid.rows.length > 0
                                                                ? grid.rows.length * slotHeight + (grid.rows.length - 1) * slotSpacing
                                                                : 0

                        // Cabecera de dias
                        RowLayout {
                            Layout.fillWidth: true
                            spacing: 4
                            Text {
                                text: "HORA"
                                Layout.preferredWidth: 88
                                font.family: Theme.fontMono
                                font.pixelSize: 11
                                font.weight: Font.Bold
                                color: Theme.textSecondary
                                horizontalAlignment: Text.AlignHCenter
                            }
                            Repeater {
                                model: previewGridCol.grid.days
                                delegate: Text {
                                    required property var modelData
                                    Layout.fillWidth: true
                                    text: modelData.label
                                    font.family: Theme.fontDisplay
                                    font.pixelSize: 11
                                    font.weight: Font.Bold
                                    color: Theme.textPrimary
                                    horizontalAlignment: Text.AlignHCenter
                                }
                            }
                        }

                        // Grilla proporcional continua por columnas de dia
                        RowLayout {
                            Layout.fillWidth: true
                            Layout.preferredHeight: previewGridCol.totalGridHeight
                            spacing: 4

                            Column {
                                Layout.preferredWidth: 88
                                Layout.preferredHeight: previewGridCol.totalGridHeight
                                spacing: previewGridCol.slotSpacing

                                Repeater {
                                    model: previewGridCol.grid.rows
                                    delegate: Rectangle {
                                        required property var modelData
                                        width: 88
                                        height: previewGridCol.slotHeight
                                        radius: 4
                                        color: Theme.surfaceSecondary
                                        Text {
                                            anchors.centerIn: parent
                                            text: modelData.slot_label
                                            font.family: Theme.fontMono
                                            font.pixelSize: 10
                                            color: Theme.textSecondary
                                        }
                                    }
                                }
                            }

                            Repeater {
                                model: previewGridCol.grid.day_columns
                                delegate: Item {
                                    id: prevDayCol
                                    required property var modelData
                                    Layout.fillWidth: true
                                    Layout.preferredHeight: previewGridCol.totalGridHeight

                                    Column {
                                        anchors.fill: parent
                                        spacing: previewGridCol.slotSpacing

                                        Repeater {
                                            model: previewGridCol.grid.rows.length
                                            delegate: Rectangle {
                                                width: prevDayCol.width
                                                height: previewGridCol.slotHeight
                                                radius: 4
                                                color: Theme.surface
                                                border.width: 1
                                                border.color: Theme.border
                                            }
                                        }
                                    }

                                    Repeater {
                                        model: prevDayCol.modelData.blocks
                                        delegate: Rectangle {
                                            required property var modelData
                                            readonly property bool isCellHighlighted: builderRoot.highlightedSubjectCode === modelData.asignatura_codigo
                                            x: 3
                                            width: Math.max(20, prevDayCol.width - 6)
                                            y: Number(modelData.top_ratio) * previewGridCol.slotPitch + 2
                                            height: Math.max(36, Number(modelData.span_ratio) * previewGridCol.slotPitch - previewGridCol.slotSpacing - 4)
                                            z: 2
                                            radius: 4
                                            color: isCellHighlighted
                                                   ? Qt.rgba(Theme.primary.r, Theme.primary.g, Theme.primary.b, 0.32)
                                                   : Theme.surfaceElevated
                                            border.width: isCellHighlighted ? 2 : 1.5
                                            border.color: isCellHighlighted ? Theme.primary : modelData.color
                                            clip: true

                                            Behavior on color { ColorAnimation { duration: Motion.stateTransition } }
                                            Behavior on border.color { ColorAnimation { duration: Motion.stateTransition } }

                                            ColumnLayout {
                                                anchors.fill: parent
                                                anchors.margins: 4
                                                spacing: 1
                                                Text {
                                                    text: modelData.asignatura_codigo + " · " + modelData.grupo
                                                    font.family: Theme.fontMono
                                                    font.pixelSize: 10
                                                    font.weight: Font.Bold
                                                    color: Theme.textPrimary
                                                    elide: Text.ElideRight
                                                    Layout.fillWidth: true
                                                }
                                                Text {
                                                    text: modelData.hora_exacta
                                                    font.family: Theme.fontMono
                                                    font.pixelSize: 9
                                                    color: Theme.textSecondary
                                                }
                                                Item { Layout.fillHeight: true }
                                            }

                                            MouseArea {
                                                anchors.fill: parent
                                                cursorShape: Qt.PointingHandCursor
                                                onClicked: builderRoot.focusSubjectInSelectedGroups(modelData.asignatura_codigo)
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

        // Espaciador que mantiene el panel derecho expandido de arriba a abajo antes de generar opciones
        Item {
            Layout.fillWidth: true
            Layout.fillHeight: true
            visible: plannerBuilderVm.alternatives.length === 0
        }
    }
}
