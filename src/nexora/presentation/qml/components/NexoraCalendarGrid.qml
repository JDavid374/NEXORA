import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import themes 1.0

Item {
    id: gridRoot

    property string viewMode: "week" // "day" | "week" | "month"
    property var weekDays: []
    property var monthCells: []
    property var dayOccurrences: []
    property string selectedDateIso: ""
    property int startHour: 6
    property int endHour: 22
    property real hourHeight: 54
    readonly property real topPad: 10

    signal daySelected(string dateIso)
    signal dayActivated(string dateIso)
    signal occurrenceClicked(var occurrence)

    readonly property int totalHours: Math.max(1, endHour - startHour)
    property var monthDayHeaders: ["Dom", "Lun", "Mar", "Mié", "Jue", "Vie", "Sáb"]

    property int currentMinutes: 0
    property string todayIso: ""
    readonly property bool isViewingToday: selectedDateIso === todayIso
    readonly property bool nowInVisibleRange: currentMinutes >= startHour * 60 && currentMinutes <= endHour * 60
    readonly property string currentTimeLabel: {
        var h = Math.floor(currentMinutes / 60)
        var m = currentMinutes % 60
        return (h < 10 ? "0" : "") + h + ":" + (m < 10 ? "0" : "") + m
    }

    function refreshNowClock() {
        var now = new Date()
        var y = now.getFullYear()
        var mo = now.getMonth() + 1
        var d = now.getDate()
        todayIso = y + "-" + (mo < 10 ? "0" : "") + mo + "-" + (d < 10 ? "0" : "") + d
        currentMinutes = now.getHours() * 60 + now.getMinutes()
    }

    Component.onCompleted: refreshNowClock()

    Timer {
        interval: 1000
        running: gridRoot.visible
        repeat: true
        triggeredOnStart: true
        onTriggered: gridRoot.refreshNowClock()
    }

    function yForMinutes(mins) {
        var clamped = Math.max(startHour * 60, Math.min(endHour * 60, mins))
        return topPad + ((clamped - startHour * 60) / 60.0) * hourHeight
    }

    function hForMinutes(startMin, endMin) {
        var s = Math.max(startHour * 60, Math.min(endHour * 60, startMin))
        var e = Math.max(s + 20, Math.min(endHour * 60, endMin))
        return Math.max(24, ((e - s) / 60.0) * hourHeight - 2)
    }

    // === VISTA SEMANAL (7 columnas x 06:00–22:00) ===
    ColumnLayout {
        visible: gridRoot.viewMode === "week"
        anchors.fill: parent
        spacing: 6

        // Cabecera de los 7 dias
        RowLayout {
            Layout.fillWidth: true
            spacing: 4

            Item { Layout.preferredWidth: 50 }

            Repeater {
                model: gridRoot.weekDays
                delegate: Rectangle {
                    required property var modelData
                    Layout.fillWidth: true
                    height: 54
                    radius: Theme.radiusSm
                    color: modelData.is_selected
                           ? Qt.rgba(Theme.primary.r, Theme.primary.g, Theme.primary.b, 0.14)
                           : (modelData.is_rest_day ? Theme.surfaceSecondary : Theme.surface)
                    border.width: modelData.is_today || modelData.is_selected ? 1.5 : 1
                    border.color: modelData.is_selected
                                  ? Theme.primary
                                  : (modelData.is_today ? Theme.info : Theme.border)

                    ColumnLayout {
                        anchors.fill: parent
                        anchors.margins: 5
                        spacing: 2

                        RowLayout {
                            Layout.fillWidth: true
                            Text {
                                text: modelData.day_short + " " + modelData.day_num
                                font.family: Theme.fontDisplay
                                font.pixelSize: 12
                                font.weight: modelData.is_today || modelData.is_selected ? Font.Bold : Font.DemiBold
                                color: modelData.is_today ? Theme.primary : Theme.textPrimary
                            }
                            Item { Layout.fillWidth: true }
                            Text {
                                visible: modelData.is_rest_day
                                text: "Desc."
                                font.family: Theme.fontBody
                                font.pixelSize: 9
                                color: Theme.warning
                            }
                        }

                        // Mini barra de ocupacion diaria
                        Rectangle {
                            Layout.fillWidth: true
                            height: 4
                            radius: 2
                            color: Theme.border
                            Rectangle {
                                width: Math.min(parent.width, parent.width * (Math.min(100, modelData.occupancy_percent) / 100.0))
                                height: parent.height
                                radius: 2
                                color: modelData.occupancy_percent > 75 ? Theme.warning : Theme.primary
                            }
                        }
                    }

                    MouseArea {
                        anchors.fill: parent
                        cursorShape: Qt.PointingHandCursor
                        onClicked: gridRoot.daySelected(modelData.date_iso)
                        onDoubleClicked: gridRoot.dayActivated(modelData.date_iso)
                    }
                }
            }
        }

        // Grilla horaria desplazable
        Flickable {
            Layout.fillWidth: true
            Layout.fillHeight: true
            contentWidth: width
            contentHeight: gridRoot.topPad + gridRoot.totalHours * gridRoot.hourHeight + 16
            clip: true
            boundsBehavior: Flickable.StopAtBounds
            ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded }

            Item {
                width: parent.width
                height: gridRoot.topPad + gridRoot.totalHours * gridRoot.hourHeight + 16

                // Lineas horizontales de hora
                Repeater {
                    model: gridRoot.totalHours + 1
                    delegate: Item {
                        required property int index
                        y: gridRoot.topPad + index * gridRoot.hourHeight
                        width: parent.width
                        height: 1

                        Text {
                            x: 0
                            y: -7
                            width: 46
                            horizontalAlignment: Text.AlignRight
                            text: (gridRoot.startHour + index < 10 ? "0" : "") + (gridRoot.startHour + index) + ":00"
                            font.family: Theme.fontMono
                            font.pixelSize: 10
                            color: Theme.textSecondary
                        }

                        Rectangle {
                            x: 52
                            width: parent.width - 52
                            height: 1
                            color: Theme.border
                            opacity: 0.55
                        }
                    }
                }

                // 7 columnas con sus eventos posicionados
                RowLayout {
                    x: 52
                    width: parent.width - 52
                    height: gridRoot.topPad + gridRoot.totalHours * gridRoot.hourHeight
                    spacing: 4

                    Repeater {
                        model: gridRoot.weekDays
                        delegate: Item {
                            required property var modelData
                            Layout.fillWidth: true
                            Layout.fillHeight: true

                            Rectangle {
                                anchors.fill: parent
                                color: modelData.is_rest_day
                                       ? Qt.rgba(Theme.warning.r, Theme.warning.g, Theme.warning.b, 0.04)
                                       : "transparent"
                                border.width: modelData.is_selected ? 1 : 0
                                border.color: Qt.rgba(Theme.primary.r, Theme.primary.g, Theme.primary.b, 0.35)
                            }

                            Repeater {
                                model: modelData.occurrences
                                delegate: Rectangle {
                                    required property var modelData
                                    readonly property int colCount: Math.max(1, modelData.col_count || 1)
                                    readonly property int colIndex: Math.max(0, modelData.col_index || 0)
                                    readonly property real colWidth: (parent.width - 4) / colCount
                                    x: modelData.todo_el_dia ? 2 : (2 + colIndex * colWidth)
                                    width: modelData.todo_el_dia ? (parent.width - 4) : Math.max(24, colWidth - (colCount > 1 ? 2 : 0))
                                    y: modelData.todo_el_dia ? 2 : gridRoot.yForMinutes(modelData.start_min)
                                    height: modelData.todo_el_dia ? 24 : gridRoot.hForMinutes(modelData.start_min, modelData.end_min)
                                    radius: Theme.radiusSm
                                    color: Qt.rgba(
                                        Qt.color(modelData.color_hex).r,
                                        Qt.color(modelData.color_hex).g,
                                        Qt.color(modelData.color_hex).b,
                                        0.18
                                    )
                                    border.width: 1
                                    border.color: modelData.color_hex
                                    clip: true

                                    Column {
                                        anchors.fill: parent
                                        anchors.leftMargin: 6
                                        anchors.rightMargin: 6
                                        anchors.topMargin: 4
                                        spacing: 1

                                        Text {
                                            width: parent.width
                                            text: modelData.titulo
                                            font.family: Theme.fontBody
                                            font.pixelSize: 10
                                            font.weight: Font.DemiBold
                                            color: Theme.textPrimary
                                            elide: Text.ElideRight
                                        }

                                        Text {
                                            visible: parent.height >= 34
                                            width: parent.width
                                            text: modelData.time_label
                                            font.family: Theme.fontMono
                                            font.pixelSize: 9
                                            color: Theme.textSecondary
                                            elide: Text.ElideRight
                                        }

                                        Text {
                                            visible: parent.height >= 50 && modelData.ubicacion.length > 0
                                            width: parent.width
                                            text: modelData.ubicacion
                                            font.family: Theme.fontBody
                                            font.pixelSize: 9
                                            color: Theme.textSecondary
                                            elide: Text.ElideRight
                                        }
                                    }

                                    MouseArea {
                                        anchors.fill: parent
                                        cursorShape: Qt.PointingHandCursor
                                        onClicked: gridRoot.occurrenceClicked(modelData)
                                    }
                                }
                            }
                        }
                    }
                }
            }
        }
    }

    // === VISTA DIARIA (columna ampliada 06:00–22:00) ===
    Flickable {
        visible: gridRoot.viewMode === "day"
        anchors.fill: parent
        contentWidth: width
        contentHeight: gridRoot.topPad + gridRoot.totalHours * 64 + 20
        clip: true
        boundsBehavior: Flickable.StopAtBounds
        ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded }

        Item {
            width: parent.width
            height: gridRoot.topPad + gridRoot.totalHours * 64 + 20

            Repeater {
                model: gridRoot.totalHours + 1
                delegate: Item {
                    required property int index
                    y: gridRoot.topPad + index * 64
                    width: parent.width
                    height: 1

                    Text {
                        x: 0
                        y: -7
                        width: 52
                        horizontalAlignment: Text.AlignRight
                        text: (gridRoot.startHour + index < 10 ? "0" : "") + (gridRoot.startHour + index) + ":00"
                        font.family: Theme.fontMono
                        font.pixelSize: 11
                        color: Theme.textSecondary
                    }

                    Rectangle {
                        x: 60
                        width: parent.width - 60
                        height: 1
                        color: Theme.border
                        opacity: 0.6
                    }
                }
            }

            Repeater {
                model: gridRoot.dayOccurrences
                delegate: Rectangle {
                    required property var modelData
                    readonly property int colCount: Math.max(1, modelData.col_count || 1)
                    readonly property int colIndex: Math.max(0, modelData.col_index || 0)
                    readonly property real colWidth: (parent.width - 72) / colCount
                    x: modelData.todo_el_dia ? 64 : (64 + colIndex * colWidth)
                    width: modelData.todo_el_dia ? (parent.width - 72) : Math.max(48, colWidth - (colCount > 1 ? 4 : 0))
                    y: modelData.todo_el_dia
                       ? gridRoot.topPad + 4
                       : gridRoot.topPad + ((Math.max(gridRoot.startHour * 60, Math.min(gridRoot.endHour * 60, modelData.start_min)) - gridRoot.startHour * 60) / 60.0) * 64
                    height: modelData.todo_el_dia
                            ? 32
                            : Math.max(36, ((Math.min(gridRoot.endHour * 60, modelData.end_min) - Math.max(gridRoot.startHour * 60, modelData.start_min)) / 60.0) * 64 - 4)
                    radius: Theme.radiusMd
                    color: Qt.rgba(
                        Qt.color(modelData.color_hex).r,
                        Qt.color(modelData.color_hex).g,
                        Qt.color(modelData.color_hex).b,
                        0.16
                    )
                    border.width: 1
                    border.color: modelData.color_hex
                    clip: true

                    RowLayout {
                        anchors.fill: parent
                        anchors.leftMargin: 10
                        anchors.rightMargin: 10
                        anchors.topMargin: 6
                        anchors.bottomMargin: 6
                        spacing: 10

                        ColumnLayout {
                            Layout.fillWidth: true
                            spacing: 2
                            Text {
                                text: modelData.titulo
                                font.family: Theme.fontDisplay
                                font.pixelSize: 13
                                font.weight: Font.DemiBold
                                color: Theme.textPrimary
                                elide: Text.ElideRight
                                Layout.fillWidth: true
                            }
                            Text {
                                text: modelData.time_label + (modelData.ubicacion.length > 0 ? " · " + modelData.ubicacion : "")
                                font.family: Theme.fontBody
                                font.pixelSize: 11
                                color: Theme.textSecondary
                                elide: Text.ElideRight
                                Layout.fillWidth: true
                            }
                        }

                        Text {
                            text: modelData.tipo_label + (modelData.is_rescheduled ? " · Reprog." : "")
                            font.family: Theme.fontMono
                            font.pixelSize: 10
                            color: modelData.color_hex
                        }
                    }

                    MouseArea {
                        anchors.fill: parent
                        cursorShape: Qt.PointingHandCursor
                        onClicked: gridRoot.occurrenceClicked(modelData)
                    }
                }
            }

            // Linea indicadora de la hora actual (solo cuando se visualiza hoy)
            Item {
                visible: gridRoot.isViewingToday && gridRoot.nowInVisibleRange
                z: 50
                x: 0
                y: gridRoot.topPad + ((gridRoot.currentMinutes - gridRoot.startHour * 60) / 60.0) * 64
                width: parent.width
                height: 1

                Rectangle {
                    x: 2
                    y: -9
                    width: 50
                    height: 18
                    radius: 9
                    color: Theme.error

                    Text {
                        anchors.centerIn: parent
                        text: gridRoot.currentTimeLabel
                        font.family: Theme.fontMono
                        font.pixelSize: 10
                        font.weight: Font.Bold
                        color: Theme.dark ? "#0B1220" : "#FFFFFF"
                    }
                }

                Rectangle {
                    x: 56
                    y: -4
                    width: 8
                    height: 8
                    radius: 4
                    color: Theme.error
                }

                Rectangle {
                    x: 60
                    y: -1
                    width: parent.width - 60
                    height: 2
                    color: Theme.error
                }
            }
        }
    }

    // === VISTA MENSUAL (6 filas x 7 columnas) ===
    ColumnLayout {
        visible: gridRoot.viewMode === "month"
        anchors.fill: parent
        spacing: 6

        RowLayout {
            Layout.fillWidth: true
            spacing: 4
            Repeater {
                model: gridRoot.monthDayHeaders
                delegate: Text {
                    required property string modelData
                    Layout.fillWidth: true
                    horizontalAlignment: Text.AlignHCenter
                    text: modelData
                    font.family: Theme.fontDisplay
                    font.pixelSize: 12
                    font.weight: Font.DemiBold
                    color: Theme.textSecondary
                }
            }
        }

        GridLayout {
            Layout.fillWidth: true
            Layout.fillHeight: true
            columns: 7
            rowSpacing: 4
            columnSpacing: 4

            Repeater {
                model: gridRoot.monthCells
                delegate: Rectangle {
                    required property var modelData
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    Layout.minimumHeight: 68
                    radius: Theme.radiusSm
                    color: modelData.is_selected
                           ? Qt.rgba(Theme.primary.r, Theme.primary.g, Theme.primary.b, 0.14)
                           : (modelData.in_month ? Theme.surface : Theme.surfaceSecondary)
                    opacity: modelData.in_month ? 1.0 : 0.55
                    border.width: modelData.is_selected || modelData.is_today ? 1.5 : 1
                    border.color: modelData.is_selected
                                  ? Theme.primary
                                  : (modelData.is_today ? Theme.info : Theme.border)

                    ColumnLayout {
                        anchors.fill: parent
                        anchors.margins: 5
                        spacing: 2

                        RowLayout {
                            Layout.fillWidth: true
                            Text {
                                text: String(modelData.day_num)
                                font.family: Theme.fontDisplay
                                font.pixelSize: 12
                                font.weight: modelData.is_today || modelData.is_selected ? Font.Bold : Font.DemiBold
                                color: modelData.is_today ? Theme.primary : Theme.textPrimary
                            }
                            Item { Layout.fillWidth: true }
                            Text {
                                visible: modelData.is_rest_day
                                text: "Desc."
                                font.family: Theme.fontBody
                                font.pixelSize: 9
                                color: Theme.warning
                            }
                        }

                        Repeater {
                            model: modelData.preview_events
                            delegate: Rectangle {
                                required property var modelData
                                Layout.fillWidth: true
                                height: 15
                                radius: 3
                                color: Qt.rgba(
                                    Qt.color(modelData.color_hex).r,
                                    Qt.color(modelData.color_hex).g,
                                    Qt.color(modelData.color_hex).b,
                                    0.18
                                )
                                Text {
                                    anchors.fill: parent
                                    anchors.leftMargin: 4
                                    anchors.rightMargin: 3
                                    verticalAlignment: Text.AlignVCenter
                                    text: modelData.start_hhmm + " " + modelData.titulo
                                    font.family: Theme.fontBody
                                    font.pixelSize: 9
                                    color: Theme.textPrimary
                                    elide: Text.ElideRight
                                }
                            }
                        }

                        Text {
                            visible: modelData.extra_count > 0
                            text: "+" + modelData.extra_count + " más"
                            font.family: Theme.fontMono
                            font.pixelSize: 9
                            color: Theme.textSecondary
                        }

                        Item { Layout.fillHeight: true }

                        Rectangle {
                            Layout.fillWidth: true
                            height: 3
                            radius: 1.5
                            color: Theme.border
                            Rectangle {
                                width: Math.min(parent.width, parent.width * (Math.min(100, modelData.occupancy_percent) / 100.0))
                                height: parent.height
                                radius: 1.5
                                color: modelData.occupancy_percent > 75 ? Theme.warning : Theme.primary
                            }
                        }
                    }

                    MouseArea {
                        anchors.fill: parent
                        cursorShape: Qt.PointingHandCursor
                        onClicked: gridRoot.daySelected(modelData.date_iso)
                        onDoubleClicked: gridRoot.dayActivated(modelData.date_iso)
                    }
                }
            }
        }
    }
}
