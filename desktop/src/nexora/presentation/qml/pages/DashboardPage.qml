import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import themes 1.0
import components 1.0

ScrollView {
    id: page
    contentWidth: availableWidth
    clip: true

    ColumnLayout {
        width: page.availableWidth
        spacing: Theme.spaceMd

        Item { height: 4 }

        // Cabecera contextual conectada con Planner y Calendario (Fases 1-3)
        RowLayout {
            objectName: "tutorialDashHeader"
            Layout.fillWidth: true
            Layout.leftMargin: Theme.spaceLg
            Layout.rightMargin: Theme.spaceLg
            spacing: Theme.spaceMd

            ColumnLayout {
                Layout.fillWidth: true
                spacing: 2

                Text {
                    text: dashboardVm.greetingTitle
                    font.family: Theme.fontDisplay
                    font.pixelSize: 24
                    font.weight: Font.Bold
                    color: Theme.textPrimary
                }
                Text {
                    text: "Periodo: " + dashboardVm.activePeriodLabel + " · " + dashboardVm.activeScheduleLabel + " · " + ((typeof syncVm !== "undefined" && syncVm && syncVm.hasActiveSubscriptions) ? ("Calendarios vinculados (" + syncVm.activeSubscriptionCount + ")") : "Solo en este equipo")
                    font.family: Theme.fontBody
                    font.pixelSize: 13
                    color: Theme.textSecondary
                    elide: Text.ElideRight
                    Layout.fillWidth: true
                }
            }

            NexoraBadge {
                text: "v" + appShell.appVersion
                tone: Theme.syncAccent
            }

            NexoraButton {
                text: "Ir a Planner"
                variant: "secondary"
                onClicked: appRouter.navigate("planner")
            }
        }

        // Recomendación proactiva destacada (Fase 5 — Intelligence determinista)
        NexoraCard {
            visible: Boolean(intelligenceVm.featuredRecommendation.has_item)
            Layout.fillWidth: true
            Layout.leftMargin: Theme.spaceLg
            Layout.rightMargin: Theme.spaceLg
            title: "Recomendación destacada · " + (intelligenceVm.featuredRecommendation.categoria_label || "Intelligence")
            subtitle: intelligenceVm.featuredRecommendation.titulo || ""

            RowLayout {
                Layout.fillWidth: true
                spacing: 10

                NexoraBadge {
                    text: (intelligenceVm.featuredRecommendation.prioridad || "media").toUpperCase()
                    tone: intelligenceVm.featuredRecommendation.prioridad === "critica"
                          ? Theme.error
                          : (intelligenceVm.featuredRecommendation.prioridad === "alta" ? Theme.warning : Theme.info)
                }

                Text {
                    Layout.fillWidth: true
                    text: intelligenceVm.featuredRecommendation.explicacion || ""
                    font.family: Theme.fontBody
                    font.pixelSize: 12
                    color: Theme.textSecondary
                    wrapMode: Text.WordWrap
                }

                NexoraButton {
                    text: "Ver todas (" + intelligenceVm.activeRecommendationCount + ")"
                    variant: "ghost"
                    onClicked: appRouter.navigate("intelligence")
                }
                NexoraButton {
                    text: "Aplicar"
                    variant: "primary"
                    onClicked: intelligenceVm.applyRecommendation(intelligenceVm.featuredRecommendation.id)
                }
            }
        }

        // Estado compacto de Sync (Fase 6 — v1.2)
        Rectangle {
            visible: typeof syncVm !== "undefined" && syncVm !== null
            Layout.fillWidth: true
            Layout.leftMargin: Theme.spaceLg
            Layout.rightMargin: Theme.spaceLg
            implicitHeight: dashSyncRow.implicitHeight + 16
            radius: Theme.radiusMd
            color: Theme.surface
            border.width: 1
            border.color: (typeof syncVm !== "undefined" && syncVm && syncVm.hasErrorSubscriptions)
                          ? Theme.error
                          : Theme.border

            RowLayout {
                id: dashSyncRow
                anchors.fill: parent
                anchors.margins: 8
                anchors.leftMargin: 14
                anchors.rightMargin: 12
                spacing: 10

                NexoraBadge {
                    text: (typeof syncVm !== "undefined" && syncVm && syncVm.dashboardStatusBadge) ? syncVm.dashboardStatusBadge : "Sync"
                    tone: (typeof syncVm !== "undefined" && syncVm && syncVm.hasErrorSubscriptions)
                          ? Theme.error
                          : ((typeof syncVm !== "undefined" && syncVm && syncVm.hasActiveSubscriptions) ? Theme.success : Theme.syncAccent)
                }

                Text {
                    Layout.fillWidth: true
                    text: (typeof syncVm !== "undefined" && syncVm && syncVm.dashboardStatusSummary) ? syncVm.dashboardStatusSummary : ""
                    font.family: Theme.fontBody
                    font.pixelSize: 12
                    color: Theme.textSecondary
                    elide: Text.ElideRight
                }

                NexoraButton {
                    visible: typeof syncVm !== "undefined" && syncVm !== null && Boolean(syncVm.hasActiveSubscriptions || syncVm.hasErrorSubscriptions)
                    text: "Sincronizar"
                    variant: "secondary"
                    enabled: typeof syncVm !== "undefined" && syncVm !== null && !Boolean(syncVm.busy)
                    onClicked: syncVm.syncAllNow()
                }

                NexoraButton {
                    text: "Abrir Sync"
                    variant: "ghost"
                    onClicked: appRouter.navigate("sync")
                }
            }
        }

        // Grilla principal respirable en 2 filas alineadas: 65% izquierda / 35% derecha
        ColumnLayout {
            Layout.fillWidth: true
            Layout.leftMargin: Theme.spaceLg
            Layout.rightMargin: Theme.spaceLg
            Layout.bottomMargin: Theme.spaceLg
            spacing: Theme.spaceMd

            // Fila 1: Carga horaria semanal <-> Distribución semanal de tiempo
            RowLayout {
                objectName: "tutorialDashWeeklyLoad"
                Layout.fillWidth: true
                spacing: Theme.spaceMd

                NexoraCard {
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    Layout.preferredWidth: 65
                    title: "Carga horaria semanal"
                    subtitle: "Horas ocupadas (clases, eventos personales y calendarios vinculados) frente a tu límite diario"

                    NexoraBarChart {
                        Layout.fillWidth: true
                        Layout.fillHeight: true
                        bars: dashboardVm.weeklyLoadBars
                        limitHours: dashboardVm.dailyWorkLimitHours
                    }
                }

                NexoraCard {
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    Layout.preferredWidth: 35
                    title: "Distribución semanal"
                    subtitle: "Clases, sesiones, eventos locales y tiempo libre"

                    NexoraProgressRing {
                        Layout.fillWidth: true
                        slices: dashboardVm.timeDistributionSlices
                        centerValue: dashboardVm.occupancyPercentLabel
                        centerLabel: "Ocupado"
                        donut: true
                    }
                }
            }

            // Fila 2: Agenda de hoy y próximas clases <-> Anillo de disponibilidad de hoy
            RowLayout {
                objectName: "tutorialDashAgenda"
                Layout.fillWidth: true
                spacing: Theme.spaceMd

                NexoraCard {
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    Layout.preferredWidth: 65
                    title: "Agenda de hoy y próximas clases"
                    subtitle: dashboardVm.todayFreeCapacityLabel

                    // Agenda de hoy
                    Text {
                        text: "Hoy (" + dashboardVm.todayAgenda.length + " compromiso(s))"
                        font.family: Theme.fontDisplay
                        font.pixelSize: 13
                        font.weight: Font.DemiBold
                        color: Theme.textPrimary
                    }

                    Text {
                        visible: dashboardVm.todayAgenda.length === 0
                        text: "No tienes compromisos programados para hoy. Puedes crear eventos o importar un calendario en Planner → Calendario."
                        font.family: Theme.fontBody
                        font.pixelSize: 12
                        color: Theme.textSecondary
                        wrapMode: Text.WordWrap
                        Layout.fillWidth: true
                    }

                    Repeater {
                        model: dashboardVm.todayAgenda
                        delegate: Rectangle {
                            required property var modelData
                            Layout.fillWidth: true
                            height: 36
                            radius: Theme.radiusSm
                            color: Theme.surfaceSecondary

                            RowLayout {
                                anchors.fill: parent
                                anchors.leftMargin: 10
                                anchors.rightMargin: 10
                                spacing: 8

                                Rectangle {
                                    width: 4
                                    height: 20
                                    radius: 2
                                    color: modelData.color_hex
                                }
                                Text {
                                    text: modelData.time_label
                                    font.family: Theme.fontMono
                                    font.pixelSize: 11
                                    font.weight: Font.DemiBold
                                    color: Theme.textPrimary
                                    Layout.preferredWidth: 96
                                }
                                Text {
                                    text: modelData.titulo
                                    font.family: Theme.fontBody
                                    font.pixelSize: 12
                                    color: Theme.textPrimary
                                    elide: Text.ElideRight
                                    Layout.fillWidth: true
                                }
                                Text {
                                    text: modelData.ubicacion
                                    font.family: Theme.fontBody
                                    font.pixelSize: 11
                                    color: Theme.textSecondary
                                    elide: Text.ElideRight
                                    Layout.preferredWidth: 120
                                    horizontalAlignment: Text.AlignRight
                                }
                            }
                        }
                    }

                    // Próximas clases de los próximos 7 días
                    Text {
                        Layout.topMargin: 8
                        text: "Próximas clases (" + dashboardVm.upcomingClasses.length + ")"
                        font.family: Theme.fontDisplay
                        font.pixelSize: 13
                        font.weight: Font.DemiBold
                        color: Theme.textPrimary
                    }

                    Text {
                        visible: dashboardVm.upcomingClasses.length === 0
                        text: "Guarda o activa un horario en Planner → Mi horario para ver aquí tus próximas clases."
                        font.family: Theme.fontBody
                        font.pixelSize: 12
                        color: Theme.textSecondary
                        wrapMode: Text.WordWrap
                        Layout.fillWidth: true
                    }

                    Repeater {
                        model: dashboardVm.upcomingClasses
                        delegate: Rectangle {
                            required property var modelData
                            Layout.fillWidth: true
                            height: 34
                            radius: Theme.radiusSm
                            color: Theme.surfaceSecondary

                            RowLayout {
                                anchors.fill: parent
                                anchors.leftMargin: 10
                                anchors.rightMargin: 10
                                spacing: 8

                                Text {
                                    text: modelData.day_label
                                    font.family: Theme.fontMono
                                    font.pixelSize: 11
                                    font.weight: Font.DemiBold
                                    color: Theme.primary
                                    Layout.preferredWidth: 68
                                }
                                Text {
                                    text: modelData.time_label
                                    font.family: Theme.fontMono
                                    font.pixelSize: 11
                                    color: Theme.textSecondary
                                    Layout.preferredWidth: 94
                                }
                                Text {
                                    text: modelData.titulo
                                    font.family: Theme.fontBody
                                    font.pixelSize: 12
                                    color: Theme.textPrimary
                                    elide: Text.ElideRight
                                    Layout.fillWidth: true
                                }
                                Text {
                                    text: modelData.ubicacion
                                    font.family: Theme.fontBody
                                    font.pixelSize: 11
                                    color: Theme.textSecondary
                                    elide: Text.ElideRight
                                    Layout.preferredWidth: 110
                                    horizontalAlignment: Text.AlignRight
                                }
                            }
                        }
                    }

                    Item { Layout.fillHeight: true }
                }

                NexoraCard {
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    Layout.preferredWidth: 35
                    title: "Disponibilidad de hoy"
                    subtitle: "Ocupado, reserva libre protegida y capacidad útil"

                    NexoraProgressRing {
                        Layout.fillWidth: true
                        slices: dashboardVm.todayAvailabilitySlices
                        centerValue: dashboardVm.todayAvailabilityLabel
                        centerLabel: "Cap. útil"
                        donut: true
                    }
                }
            }

            // Fila 3: Entregas próximas y actividades críticas (Tasks) <-> Actividades por estado
            RowLayout {
                Layout.fillWidth: true
                spacing: Theme.spaceMd

                NexoraCard {
                    objectName: "tutorialDashDeliveries"
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    Layout.preferredWidth: 65
                    title: "Entregas próximas y actividades críticas"
                    subtitle: "Seguimiento en vivo de tus tareas y entregas"

                    Rectangle {
                        Layout.fillWidth: true
                        height: 30
                        radius: Theme.radiusSm
                        color: Theme.surfaceSecondary

                        RowLayout {
                            anchors.fill: parent
                            anchors.leftMargin: 10
                            anchors.rightMargin: 10
                            spacing: 8
                            Text { text: "Actividad"; font.family: Theme.fontBody; font.pixelSize: 11; font.weight: Font.DemiBold; color: Theme.textSecondary; Layout.fillWidth: true }
                            Text { text: "Asignatura"; font.family: Theme.fontBody; font.pixelSize: 11; font.weight: Font.DemiBold; color: Theme.textSecondary; Layout.preferredWidth: 90 }
                            Text { text: "Entrega real"; font.family: Theme.fontBody; font.pixelSize: 11; font.weight: Font.DemiBold; color: Theme.textSecondary; Layout.preferredWidth: 88 }
                            Text { text: "Vencimiento"; font.family: Theme.fontBody; font.pixelSize: 11; font.weight: Font.DemiBold; color: Theme.textSecondary; Layout.preferredWidth: 86 }
                        }
                    }

                    Text {
                        visible: dashboardVm.upcomingDeliveries.length === 0
                        text: "No hay entregas pendientes registradas. Crea tus actividades en Tasks para verlas aquí."
                        font.family: Theme.fontBody
                        font.pixelSize: 12
                        color: Theme.textSecondary
                        wrapMode: Text.WordWrap
                        Layout.fillWidth: true
                    }

                    Repeater {
                        model: dashboardVm.upcomingDeliveries
                        delegate: Rectangle {
                            required property var modelData
                            Layout.fillWidth: true
                            height: 34
                            radius: Theme.radiusSm
                            color: Theme.surfaceSecondary

                            RowLayout {
                                anchors.fill: parent
                                anchors.leftMargin: 10
                                anchors.rightMargin: 10
                                spacing: 8
                                Text { text: modelData.nombre; font.family: Theme.fontBody; font.pixelSize: 12; color: Theme.textPrimary; elide: Text.ElideRight; Layout.fillWidth: true }
                                Text { text: modelData.asignatura; font.family: Theme.fontMono; font.pixelSize: 11; color: Theme.textSecondary; Layout.preferredWidth: 90 }
                                Text { text: modelData.fecha_entrega; font.family: Theme.fontMono; font.pixelSize: 11; color: Theme.textPrimary; Layout.preferredWidth: 88 }
                                Text {
                                    text: modelData.overdue_label
                                    font.family: Theme.fontBody
                                    font.pixelSize: 11
                                    font.weight: Font.DemiBold
                                    color: modelData.overdue_status === "vencida" ? Theme.error : (modelData.overdue_status === "por_vencer" ? Theme.warning : Theme.success)
                                    Layout.preferredWidth: 86
                                }
                            }
                        }
                    }

                    Item { Layout.fillHeight: true }
                }

                NexoraCard {
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    Layout.preferredWidth: 35
                    title: "Actividades por estado"
                    subtitle: "Pendiente, En desarrollo y Finalizado"

                    NexoraProgressRing {
                        Layout.fillWidth: true
                        slices: dashboardVm.activityStatusSlices
                        centerValue: dashboardVm.activeActivitiesCountLabel
                        centerLabel: "Activas"
                        donut: true
                    }
                }
            }
        }
    }
}
