import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import QtQuick.Window
import themes 1.0
import components 1.0
import "pages"
import "pages/planner"
import "pages/tasks"
import "pages/sync"
import "pages/intelligence"
import "pages/assisgo"
import "pages/settings"

Window {
    id: rootWindow

    title: appShell.windowTitle
    minimumWidth: 1024
    minimumHeight: 640
    width: appShell.windowWidth
    height: appShell.windowHeight
    color: Theme.background
    visible: appShell.initialWindowVisible

    property bool _geometryReady: false
    property bool _centeredOnce: false

    function playRestoreAnimation() {
        if (themeController && themeController.reducedMotion) {
            rootWindow.opacity = 1.0
            mainShellRow.y = 0
            return
        }
        restoreRevealAnim.restart()
    }

    ParallelAnimation {
        id: restoreRevealAnim
        NumberAnimation {
            target: rootWindow
            property: "opacity"
            from: 0.0
            to: 1.0
            duration: 300
            easing.type: Easing.OutCubic
        }
        NumberAnimation {
            target: mainShellRow
            property: "y"
            from: 18
            to: 0
            duration: 300
            easing.type: Easing.OutCubic
        }
    }

    function centerOnMonitor() {
        var availW = Screen.desktopAvailableWidth > 0 ? Screen.desktopAvailableWidth : 1440
        var availH = Screen.desktopAvailableHeight > 0 ? Screen.desktopAvailableHeight : 900
        var targetW = Math.min(width, availW - 40)
        var targetH = Math.min(height, availH - 40)
        width = targetW
        height = targetH
        x = Math.round((availW - targetW) / 2)
        y = Math.round((availH - targetH) / 2)
        _centeredOnce = true
    }

    Timer {
        id: geometryPersistTimer
        interval: 150
        repeat: false
        onTriggered: rootWindow._commitGeometry()
    }

    function _commitGeometry() {
        if (!_geometryReady)
            return
        // Nunca sobrescribir el estado maximizado ni la geometria normal cuando esta oculta o minimizada
        if (rootWindow.visibility === Window.Hidden || rootWindow.visibility === Window.Minimized)
            return
        var isMax = rootWindow.visibility === Window.Maximized || rootWindow.visibility === Window.FullScreen
        appShell.updateWindowGeometry(rootWindow.x, rootWindow.y, rootWindow.width, rootWindow.height, isMax)
    }

    function persistCurrentGeometry() {
        if (!_geometryReady)
            return
        if (rootWindow.visibility === Window.Hidden || rootWindow.visibility === Window.Minimized)
            return
        geometryPersistTimer.restart()
    }

    Component.onCompleted: {
        if (appShell.hasCustomPosition) {
            x = appShell.windowX
            y = appShell.windowY
            _centeredOnce = true
        } else if (!appShell.windowMaximized) {
            centerOnMonitor()
        }
        if (appShell.initialWindowVisible && appShell.windowMaximized) {
            visibility = Window.Maximized
        }
        _geometryReady = true
        loadModule(appRouter.currentModule)
    }

    onVisibleChanged: {
        if (rootWindow.visible && rootWindow._pendingTutorialModule.length > 0 && !tutorialOverlay.active) {
            tutorialTriggerTimer.restart()
        }
    }

    onVisibilityChanged: function(vis) {
        if (!_geometryReady)
            return
        if (vis === Window.Hidden || vis === Window.Minimized)
            return
        // Al restaurar desde maximizado por primera vez sin posicion guardada, centrar en el monitor
        if (vis === Window.Windowed && !appShell.hasCustomPosition && !_centeredOnce) {
            centerOnMonitor()
        }
        persistCurrentGeometry()
    }

    onXChanged: persistCurrentGeometry()
    onYChanged: persistCurrentGeometry()
    onWidthChanged: persistCurrentGeometry()
    onHeightChanged: persistCurrentGeometry()

    // Window listener: al pulsar X minimiza a bandeja si esta habilitado, o muestra el dialogo de salida
    onClosing: function(close) {
        if (appShell.consumeExternalShutdownRequest()) {
            close.accepted = false
            exitDialog.forceClosing = true
            appShell.prepareShutdown()
            Qt.quit()
            return
        }
        if (!exitDialog.forceClosing) {
            close.accepted = false
            if (appShell.trayAvailable && appShell.minimizeToTrayOnClose) {
                appShell.requestMinimizeToTray()
            } else {
                exitDialog.requestExit()
            }
        }
    }

    readonly property bool _tabBlockedByControl: {
        var focused = rootWindow.activeFocusItem
        if (!focused)
            return false
        // Nunca interferir con campos de texto editables ni combos/selectores (C++ Q_PROPERTY seguros)
        if (focused.cursorPosition !== undefined && !focused.readOnly)
            return true
        if (focused.popup !== undefined || focused.stepSize !== undefined)
            return true
        // Si el foco esta dentro de un Popup modal abierto (formularios CRUD, dialogos), respetar navegacion Tab
        var cur = focused
        while (cur) {
            if (cur === Overlay.overlay)
                return true
            cur = cur.parent
        }
        return false
    }

    // Atajos de teclado globales
    Shortcut { sequence: "Ctrl+1"; onActivated: appRouter.navigate("dashboard") }
    Shortcut { sequence: "Ctrl+2"; onActivated: appRouter.navigate("planner") }
    Shortcut { sequence: "Ctrl+3"; onActivated: appRouter.navigate("tasks") }
    Shortcut { sequence: "Ctrl+4"; onActivated: appRouter.navigate("sync") }
    Shortcut { sequence: "Ctrl+5"; onActivated: appRouter.navigate("intelligence") }
    Shortcut { sequence: "Ctrl+,"; onActivated: appRouter.navigate("settings") }
    Shortcut { sequence: "Alt+Left"; enabled: appRouter.canGoBack && !exitDialog.isOpen; onActivated: appRouter.goBack() }
    Shortcut { sequence: "Ctrl+J"; onActivated: appShell.toggleAssisGoDrawer() }
    Shortcut {
        sequence: "Tab"
        context: Qt.WindowShortcut
        enabled: !exitDialog.isOpen && !rootWindow._tabBlockedByControl
        onActivated: appShell.toggleAssisGoDrawer()
    }
    Shortcut {
        sequence: "Escape"
        enabled: !exitDialog.isOpen
        onActivated: {
            if (appShell.assisgoDrawerOpen) {
                appShell.toggleAssisGoDrawer()
            } else if (tutorialOverlay.active) {
                tutorialOverlay.skip()
            } else {
                exitDialog.requestExit()
            }
        }
    }

    property string _pendingTutorialModule: ""

    function isTutorialValidForCurrentModule(key) {
        var cur = appRouter.currentModule
        return key === cur || key.indexOf(cur + "_") === 0
    }

    Timer {
        id: tutorialTriggerTimer
        interval: 320
        repeat: false
        onTriggered: {
            var pending = rootWindow._pendingTutorialModule
            if (pending.length === 0)
                return
            if (!rootWindow.visible || appShell.loadingVisible || exitDialog.isOpen)
                return
            if (!rootWindow.isTutorialValidForCurrentModule(pending))
                return
            if (appShell.shouldShowTutorial(pending)) {
                tutorialOverlay.startForModule(pending)
            }
            rootWindow._pendingTutorialModule = ""
        }
    }

    function scheduleModuleTutorial(tutorialKey) {
        tutorialTriggerTimer.stop()
        if (tutorialOverlay.active && tutorialOverlay.activeModule !== tutorialKey) {
            tutorialOverlay.dismissWithoutSaving()
        }
        if (appShell.shouldShowTutorial(tutorialKey)) {
            _pendingTutorialModule = tutorialKey
            tutorialTriggerTimer.restart()
        } else {
            _pendingTutorialModule = ""
        }
    }

    function moduleComponentFor(moduleId) {
        if (moduleId === "planner") return plannerComp
        if (moduleId === "tasks") return tasksComp
        if (moduleId === "sync") return syncComp
        if (moduleId === "intelligence") return intelligenceComp
        if (moduleId === "settings") return settingsComp
        return dashboardComp
    }

    function loadModule(moduleId) {
        var comp = moduleComponentFor(moduleId)
        if (contentStack.depth === 0) {
            contentStack.push(comp)
        } else {
            contentStack.replace(comp)
        }
        scheduleModuleTutorial(moduleId)
    }

    Connections {
        target: appRouter
        function onCurrentModuleChanged() {
            rootWindow.loadModule(appRouter.currentModule)
        }
    }

    Connections {
        target: appShell
        function onToastRequested(title, message, level) {
            toastHost.enqueue(title, message, level)
        }
        function onTutorialRequested(tutorialKey) {
            if (tutorialKey === "assisgo") {
                if (appShell.shouldShowTutorial("assisgo")) {
                    assisgoIntroCard.active = true
                }
                return
            }
            if (rootWindow.isTutorialValidForCurrentModule(tutorialKey)) {
                rootWindow.scheduleModuleTutorial(tutorialKey)
            }
        }
        function onAssisgoDrawerOpenChanged() {
            if (appShell.assisgoDrawerOpen && appShell.shouldShowTutorial("assisgo")) {
                assisgoIntroCard.active = true
            }
        }
    }

    Component { id: dashboardComp; DashboardPage {} }
    Component { id: plannerComp; PlannerShellPage {} }
    Component { id: tasksComp; TasksShellPage {} }
    Component { id: syncComp; SyncShellPage {} }
    Component { id: intelligenceComp; IntelligenceShellPage {} }
    Component { id: settingsComp; SettingsPage {} }

    RowLayout {
        id: mainShellRow
        anchors.fill: parent
        spacing: 0

        NexoraSidebar {
            objectName: "tutorialSidebar"
            Layout.fillHeight: true
            collapsed: appShell.sidebarCollapsed
            currentModule: appRouter.currentModule
            logoUrl: appShell.brandingLogoUrl
            iconUrl: appShell.brandingIconUrl
            onModuleSelected: function(moduleId) { appRouter.navigate(moduleId) }
            onToggleCollapseRequested: appShell.toggleSidebar()
            onExitRequested: exitDialog.requestExit()
        }

        ColumnLayout {
            Layout.fillWidth: true
            Layout.fillHeight: true
            spacing: 0

            NexoraTopBar {
                objectName: "tutorialTopBar"
                Layout.fillWidth: true
                moduleTitle: appRouter.currentTitle
                dateText: appShell.todayFormatted
                themeMode: themeController.themeMode
                canGoBack: appRouter.canGoBack
                backLabel: appRouter.backLabel
                showHomeButton: appRouter.currentModule !== "dashboard"
                onBackRequested: appRouter.goBack()
                onHomeRequested: appRouter.navigate("dashboard")
                onThemeModeCycleRequested: {
                    if (themeController.themeMode === "system") themeController.setThemeMode("light")
                    else if (themeController.themeMode === "light") themeController.setThemeMode("dark")
                    else themeController.setThemeMode("system")
                }
                onAssisgoToggleRequested: appShell.toggleAssisGoDrawer()
            }

            RowLayout {
                Layout.fillWidth: true
                Layout.fillHeight: true
                spacing: 0

                StackView {
                    id: contentStack
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    clip: true

                    replaceExit: Transition {
                        ParallelAnimation {
                            NumberAnimation { property: "opacity"; from: 1.0; to: 0.0; duration: Math.round(Motion.moduleTransition * 0.45); easing.type: Easing.InCubic }
                            NumberAnimation { property: "y"; from: 0; to: -10; duration: Math.round(Motion.moduleTransition * 0.45); easing.type: Easing.InCubic }
                        }
                    }
                    replaceEnter: Transition {
                        SequentialAnimation {
                            PropertyAction { property: "opacity"; value: 0.0 }
                            PauseAnimation { duration: Math.round(Motion.moduleTransition * 0.45) }
                            ParallelAnimation {
                                NumberAnimation { property: "opacity"; from: 0.0; to: 1.0; duration: Motion.moduleTransition; easing.type: Easing.OutCubic }
                                NumberAnimation { property: "y"; from: 18; to: 0; duration: Motion.moduleTransition; easing.type: Easing.OutCubic }
                            }
                        }
                    }
                }

                AssisGoDrawer {
                    Layout.fillHeight: true
                    expanded: appShell.assisgoDrawerOpen
                    onCloseRequested: appShell.toggleAssisGoDrawer()
                }
            }
        }
    }

    // Ventanita flotante sin oscurecer pantalla al abrir AssisGo por primera vez
    NexoraAssisGoIntroCard {
        id: assisgoIntroCard
        drawerOpen: appShell.assisgoDrawerOpen
        onAcknowledged: appShell.markTutorialCompleted("assisgo")
    }

    // Guia interactiva paso a paso por modulo (se muestra solo la primera vez que se entra)
    NexoraTutorialOverlay {
        id: tutorialOverlay
        searchRoot: mainShellRow
        onTutorialFinished: function(moduleKey) {
            appShell.markTutorialCompleted(moduleKey)
        }
        onTutorialSkipped: function(moduleKey) {
            appShell.markTutorialCompleted(moduleKey)
        }
    }

    // Tarjeta rectangular flotante arriba a la derecha (0.5s EaseIn ↓ + 2.0s + 0.5s EaseOut ↑)
    NexoraToastHost {
        id: toastHost
    }

    // Cuadro modal global de carga animada
    NexoraLoadingModal {
        id: loadingModal
        visible: appShell.loadingVisible
        message: appShell.loadingMessage
        progress: appShell.loadingProgress
    }

    Connections {
        target: settingsVm
        function onUpdateDialogRequested() {
            updateAvailablePopup.open()
        }
    }

    // Dialogo de nueva version disponible (GitHub Releases desktop-v*)
    NexoraPopup {
        id: updateAvailablePopup
        objectName: "updateAvailablePopup"
        parent: Overlay.overlay
        modal: true
        focus: true
        anchors.centerIn: Overlay.overlay
        width: 460
        padding: 22
        closePolicy: settingsVm.updateBusy
                     ? Popup.NoAutoClose
                     : (Popup.CloseOnEscape | Popup.CloseOnPressOutside)

        Overlay.modal: Rectangle { color: Theme.scrim }

        background: Rectangle {
            color: Theme.surfaceElevated
            radius: Theme.radiusLg
            border.width: 1
            border.color: Theme.primary
        }

        contentItem: ColumnLayout {
            spacing: 12

            RowLayout {
                Layout.fillWidth: true
                NexoraBadge {
                    text: "Nueva versión disponible"
                    tone: Theme.primary
                }
                Item { Layout.fillWidth: true }
                Text {
                    text: "v" + settingsVm.latestVersionLabel
                    font.family: Theme.fontMono
                    font.pixelSize: 12
                    font.weight: Font.Bold
                    color: Theme.textPrimary
                }
            }

            Text {
                Layout.fillWidth: true
                text: "Hay una nueva versión de NEXORA lista para descargar e instalar. Tus horarios, tareas, preferencias y claves guardadas se conservarán intactos."
                font.family: Theme.fontBody
                font.pixelSize: 12
                color: Theme.textSecondary
                wrapMode: Text.Wrap
            }

            Rectangle {
                visible: settingsVm.latestReleaseNotes.length > 0
                Layout.fillWidth: true
                implicitHeight: Math.min(230, notesTxt.implicitHeight + 52)
                radius: Theme.radiusSm
                color: Theme.surfaceSecondary
                border.width: 1
                border.color: Theme.border
                clip: true

                ColumnLayout {
                    anchors.fill: parent
                    spacing: 0

                    // Indicador superior de progreso de lectura (v1.4.5)
                    Rectangle {
                        objectName: "releaseNotesProgressTrack"
                        Layout.fillWidth: true
                        height: 3
                        color: Theme.border

                        Rectangle {
                            objectName: "releaseNotesProgressBar"
                            height: parent.height
                            width: parent.width * (notesFlickable.readingProgressPercent / 100.0)
                            color: Theme.primary

                            Behavior on width {
                                NumberAnimation { duration: 120; easing.type: Easing.OutCubic }
                            }
                        }
                    }

                    Item {
                        Layout.fillWidth: true
                        Layout.fillHeight: true

                        Flickable {
                            id: notesFlickable
                            objectName: "releaseNotesFlickable"
                            anchors.fill: parent
                            anchors.margins: 10
                            clip: true
                            contentWidth: width
                            contentHeight: notesTxt.implicitHeight
                            boundsBehavior: Flickable.StopAtBounds
                            flickableDirection: Flickable.VerticalFlick
                            ScrollBar.vertical: ScrollBar {
                                id: notesVBar
                                policy: ScrollBar.AsNeeded
                                interactive: true
                            }

                            readonly property real wheelStepPx: 36
                            readonly property real maxContentY: Math.max(0, contentHeight - height)
                            readonly property int readingProgressPercent: maxContentY <= 0
                                                                          ? 100
                                                                          : Math.max(0, Math.min(100, Math.round((contentY / maxContentY) * 100)))
                            readonly property bool canScrollBackToTop: contentY > 24

                            NumberAnimation {
                                id: notesBackToTopAnim
                                target: notesFlickable
                                property: "contentY"
                                to: 0
                                duration: 220
                                easing.type: Easing.OutCubic
                            }

                            function scrollToTop(immediate) {
                                if (immediate === true || (themeController && themeController.reducedMotion)) {
                                    notesBackToTopAnim.stop()
                                    contentY = 0
                                    return
                                }
                                notesBackToTopAnim.restart()
                            }

                            function scrollByWheelDelta(angleDeltaY, pixelDeltaY) {
                                if (notesBackToTopAnim.running)
                                    notesBackToTopAnim.stop()
                                var maxY = maxContentY
                                if (maxY <= 0) return
                                var deltaPx = 0
                                if (pixelDeltaY !== undefined && pixelDeltaY !== 0) {
                                    deltaPx = -pixelDeltaY * 0.5
                                } else if (angleDeltaY !== 0) {
                                    deltaPx = -(angleDeltaY / 120.0) * wheelStepPx
                                }
                                if (deltaPx === 0) return
                                contentY = Math.max(0, Math.min(maxY, contentY + deltaPx))
                            }

                            WheelHandler {
                                id: notesWheelHandler
                                objectName: "releaseNotesWheelHandler"
                                acceptedDevices: PointerDevice.Mouse | PointerDevice.TouchPad
                                onWheel: function(event) {
                                    notesFlickable.scrollByWheelDelta(event.angleDelta.y, event.pixelDelta.y)
                                    event.accepted = true
                                }
                            }

                            Text {
                                id: notesTxt
                                objectName: "releaseNotesText"
                                width: Math.max(0, notesFlickable.width - (notesVBar.visible ? notesVBar.width + 4 : 0))
                                text: settingsVm.latestReleaseNotes
                                textFormat: Text.MarkdownText
                                font.family: Theme.fontBody
                                font.pixelSize: 12
                                color: Theme.textPrimary
                                wrapMode: Text.Wrap
                            }
                        }
                    }

                    // Pie con progreso porcentual de lectura y boton para regresar al inicio
                    Rectangle {
                        Layout.fillWidth: true
                        height: 28
                        color: Theme.surfaceElevated

                        Rectangle {
                            anchors.top: parent.top
                            anchors.left: parent.left
                            anchors.right: parent.right
                            height: 1
                            color: Theme.border
                        }

                        RowLayout {
                            anchors.fill: parent
                            anchors.leftMargin: 10
                            anchors.rightMargin: 10
                            spacing: 8

                            Text {
                                objectName: "releaseNotesProgressText"
                                text: notesFlickable.maxContentY > 0
                                      ? ("Lectura: " + notesFlickable.readingProgressPercent + "%")
                                      : "Lectura completa (100%)"
                                font.family: Theme.fontBody
                                font.pixelSize: 11
                                color: Theme.textSecondary
                            }

                            Item { Layout.fillWidth: true }

                            NexoraButton {
                                objectName: "releaseNotesBackToTopButton"
                                visible: notesFlickable.canScrollBackToTop
                                text: "↑ Volver al inicio"
                                variant: "ghost"
                                implicitHeight: 22
                                onClicked: notesFlickable.scrollToTop(false)
                            }
                        }
                    }
                }
            }

            // Panel visual de etapas del actualizador (descarga -> SHA-256 -> instalador / error)
            Rectangle {
                objectName: "updateStagePanel"
                visible: settingsVm.updateStage !== "idle"
                Layout.fillWidth: true
                implicitHeight: stageCol.implicitHeight + 18
                radius: Theme.radiusSm
                color: settingsVm.updateStage === "error"
                       ? Qt.rgba(0.86, 0.15, 0.15, 0.10)
                       : Theme.surfaceSecondary
                border.width: 1
                border.color: settingsVm.updateStage === "error" ? Theme.error : Theme.border

                ColumnLayout {
                    id: stageCol
                    anchors.fill: parent
                    anchors.margins: 9
                    spacing: 8

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 6

                        Repeater {
                            model: [
                                { key: "downloading", label: "1. Descarga", order: 0 },
                                { key: "verifying", label: "2. Integridad SHA-256", order: 1 },
                                { key: "preparing", label: "3. Instalador", order: 2 }
                            ]
                            delegate: RowLayout {
                                required property var modelData
                                readonly property int curOrder: settingsVm.updateStage === "downloading" ? 0
                                                                : (settingsVm.updateStage === "verifying" ? 1
                                                                   : (settingsVm.updateStage === "preparing" ? 2 : -1))
                                readonly property bool isDone: curOrder > modelData.order
                                readonly property bool isActive: curOrder === modelData.order
                                readonly property bool isErr: settingsVm.updateStage === "error"
                                spacing: 4

                                Rectangle {
                                    width: 14
                                    height: 14
                                    radius: 7
                                    color: isErr ? Theme.error
                                           : (isDone ? "#16A34A" : (isActive ? Theme.primary : Theme.border))
                                    Behavior on color { ColorAnimation { duration: 180 } }

                                    Text {
                                        anchors.centerIn: parent
                                        text: isDone ? "✓" : (modelData.order + 1)
                                        font.pixelSize: 9
                                        font.weight: Font.Bold
                                        color: "#FFFFFF"
                                    }
                                }
                                Text {
                                    text: modelData.label
                                    font.family: Theme.fontBody
                                    font.pixelSize: 10
                                    font.weight: isActive ? Font.DemiBold : Font.Normal
                                    color: isErr ? Theme.error
                                           : (isActive || isDone ? Theme.textPrimary : Theme.textSecondary)
                                }
                            }
                        }
                        Item { Layout.fillWidth: true }
                    }

                    Text {
                        objectName: "updateStageStatusText"
                        Layout.fillWidth: true
                        text: settingsVm.updateStageLabel
                        font.family: Theme.fontBody
                        font.pixelSize: 11
                        color: settingsVm.updateStage === "error" ? Theme.error : Theme.textSecondary
                        wrapMode: Text.Wrap
                    }
                }
            }

            ProgressBar {
                objectName: "updateProgressBar"
                visible: settingsVm.updateBusy
                indeterminate: settingsVm.preparingInstaller || settingsVm.updateStage === "verifying"
                Layout.fillWidth: true
                from: 0
                to: 100
                value: settingsVm.updateDownloadProgress
            }

            RowLayout {
                Layout.fillWidth: true
                spacing: 8

                NexoraButton {
                    objectName: "updateSkipButton"
                    text: "Omitir esta versión"
                    variant: "ghost"
                    enabled: !settingsVm.updateBusy
                    onClicked: {
                        settingsVm.skipUpdateVersion()
                        updateAvailablePopup.close()
                    }
                }

                Item { Layout.fillWidth: true }

                NexoraButton {
                    objectName: "updateLaterButton"
                    text: "Más tarde"
                    variant: "secondary"
                    enabled: !settingsVm.updateBusy
                    onClicked: updateAvailablePopup.close()
                }

                NexoraButton {
                    objectName: "updateActionButton"
                    text: settingsVm.updateActionLabel
                    variant: "primary"
                    enabled: !settingsVm.updateBusy
                    onClicked: settingsVm.downloadAndLaunchUpdater()
                }
            }
        }
    }

    // Dialogo de confirmacion de salida + cierre controlado de 1 segundo
    NexoraExitDialog {
        id: exitDialog
        canMinimizeToTray: appShell.trayAvailable
        onMinimizeToTrayRequested: appShell.requestMinimizeToTray()
        onConfirmedShutdown: appShell.prepareShutdown()
    }
}
