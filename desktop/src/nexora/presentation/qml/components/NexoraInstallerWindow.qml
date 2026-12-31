import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import QtQuick.Window

// UI compartida para Instalador, Updater y Desinstalador de NEXORA (Fase 8).
// - Panel izquierdo: identidad NEXORA, estado y opciones (con borde derecho diagonal).
// - Zona superior derecha: capturas a sangre completa delimitadas por la linea diagonal
//   y una linea horizontal, con transicion suave deslizando hacia la derecha.
// - Zona inferior derecha: frases descriptivas e indicadores del carrusel.
// - Franja inferior de progreso: visible solo cuando el proceso esta en curso o finalizado.
Window {
    id: win
    width: 860
    height: 500
    minimumWidth: 780
    minimumHeight: 460
    visible: true
    title: installerBridge.mode === "uninstall"
           ? "Desinstalar NEXORA"
           : (installerBridge.mode === "update" ? "Actualizar NEXORA" : "Instalar NEXORA")

    onClosing: function(close) {
        installerBridge.onWindowClosing()
    }

    readonly property bool isDark: installerBridge.isDark
    readonly property color bgMain: isDark ? "#0B1220" : "#F5F8FD"
    readonly property color panelLeft: isDark ? "#111C2E" : "#FFFFFF"
    readonly property color panelRight: isDark ? "#15233A" : "#EAF1FF"
    readonly property color textPrimary: isDark ? "#F2F6FC" : "#152238"
    readonly property color textSecondary: isDark ? "#A7B6CB" : "#56677F"
    readonly property color accent: isDark ? "#78A9FF" : "#2563EB"
    readonly property color borderCol: isDark ? "#2A3B53" : "#D3DFEE"
    readonly property color dangerCol: isDark ? "#F87171" : "#DC2626"
    readonly property color btnSecondaryBg: isDark ? "#1E2D45" : "#E8EEF8"
    readonly property color btnSecondaryHover: isDark ? "#283B59" : "#D9E4F5"

    readonly property bool showProgressBar: !installerBridge.done
                                            && installerBridge.errorText.length === 0
                                            && (installerBridge.mode === "update" || installerBridge.busy)

    property int slideIndex: 0
    property int prevSlideIndex: -1
    property bool createDesktopIcon: true
    property bool createStartMenuIcon: true
    property bool enableAutostart: false
    property bool removeAiModels: false
    property bool removeUserData: false
    property bool removeConfig: false

    color: bgMain

    readonly property var slidesList: installerBridge.slides
    readonly property var currentSlide: slidesList && slidesList.length > 0
                                        ? slidesList[slideIndex % slidesList.length]
                                        : null
    readonly property var previousSlide: (prevSlideIndex >= 0 && slidesList && slidesList.length > 0)
                                         ? slidesList[prevSlideIndex % slidesList.length]
                                         : null

    function advanceSlide(nextIdx) {
        if (!win.slidesList || win.slidesList.length <= 1) return
        var target = ((nextIdx % win.slidesList.length) + win.slidesList.length) % win.slidesList.length
        if (target === win.slideIndex) return
        win.prevSlideIndex = win.slideIndex
        win.slideIndex = target
        slideTransitionAnim.restart()
    }

    Timer {
        interval: 4200
        running: win.slidesList && win.slidesList.length > 1
        repeat: true
        onTriggered: win.advanceSlide(win.slideIndex + 1)
    }

    // === CONTENIDO PRINCIPAL ===
    Item {
        id: mainArea
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.top: parent.top
        anchors.bottom: parent.bottom
        anchors.bottomMargin: win.showProgressBar ? 64 : 0

        // Geometria de las dos diagonales paralelas + linea horizontal conectandolas
        // - Diagonal izquierda: de (diagTopX, 0) hasta (diagBotX, height) [hasta abajo del todo]
        // - Diagonal derecha paralela: desde esquina superior derecha (width, 0) hasta (rightBreakX, splitY)
        // - Linea horizontal: de (leftBreakX, splitY) hasta (rightBreakX, splitY) formando el paralelogramo
        readonly property real diagTopX: Math.round(width * 0.50)
        readonly property real diagBotX: Math.round(width * 0.40)
        readonly property real diagDx: diagTopX - diagBotX
        readonly property real splitY: Math.round(height * 0.72)
        readonly property real splitRatio: height > 0 ? (splitY / height) : 0.72
        readonly property real leftBreakX: diagTopX - (diagDx * splitRatio)
        readonly property real rightBreakX: width - (diagDx * splitRatio)
        readonly property real captionMidRatio: (splitRatio + 1.0) * 0.5
        readonly property real captionLeftX: diagTopX - (diagDx * captionMidRatio)
        readonly property real captionRightX: width - (diagDx * captionMidRatio)

        // Fondo base derecho (cubre la zona de frases y el triangulo exterior derecho)
        Rectangle {
            anchors.fill: parent
            color: win.panelRight
            z: 0
        }

        // Capa 1: Zona superior del paralelogramo a sangre completa con transicion deslizante hacia la izquierda
        Item {
            id: slideStage
            x: mainArea.leftBreakX
            y: 0
            width: Math.max(1, mainArea.width - mainArea.leftBreakX)
            height: Math.max(1, mainArea.splitY)
            clip: true
            z: 1

            Rectangle {
                anchors.fill: parent
                color: win.isDark ? "#0D1626" : "#DCE7FA"
            }

            // Imagen saliente (desliza de 0 -> -width hacia la izquierda)
            Image {
                id: prevSlideImg
                y: 0
                width: slideStage.width
                height: slideStage.height
                x: -slideStage.width
                visible: win.previousSlide !== null && win.previousSlide.imageUrl.length > 0 && slideTransitionAnim.running
                source: win.previousSlide ? win.previousSlide.imageUrl : ""
                fillMode: Image.PreserveAspectCrop
                smooth: true
                mipmap: true
            }

            // Imagen entrante (desliza de +width -> 0 hacia la izquierda)
            Image {
                id: currSlideImg
                y: 0
                width: slideStage.width
                height: slideStage.height
                x: 0
                visible: win.currentSlide !== null && win.currentSlide.imageUrl.length > 0
                source: win.currentSlide ? win.currentSlide.imageUrl : ""
                fillMode: Image.PreserveAspectCrop
                smooth: true
                mipmap: true
            }

            // Respaldo visual equilibrado con el logotipo de NEXORA cuando no hay capturas disponibles
            ColumnLayout {
                objectName: "installerLogoFallback"
                anchors.centerIn: parent
                width: Math.min(parent.width - 64, 280)
                visible: !win.currentSlide || win.currentSlide.imageUrl.length === 0
                spacing: 10

                Image {
                    objectName: "installerFallbackLogoImage"
                    visible: installerBridge.logoUrl.length > 0
                    source: installerBridge.logoUrl
                    Layout.alignment: Qt.AlignHCenter
                    Layout.preferredWidth: 168
                    Layout.preferredHeight: 68
                    fillMode: Image.PreserveAspectFit
                    smooth: true
                    mipmap: true
                }
                Text {
                    visible: installerBridge.logoUrl.length === 0
                    text: "NEXORA"
                    font.family: "Space Grotesk"
                    font.pixelSize: 26
                    font.weight: Font.Bold
                    color: win.accent
                    Layout.alignment: Qt.AlignHCenter
                }
                Text {
                    text: "Everything in sync."
                    font.family: "Inter"
                    font.pixelSize: 13
                    color: win.textSecondary
                    Layout.alignment: Qt.AlignHCenter
                }
            }

            ParallelAnimation {
                id: slideTransitionAnim
                NumberAnimation {
                    target: prevSlideImg
                    property: "x"
                    from: 0
                    to: -slideStage.width
                    duration: 520
                    easing.type: Easing.OutCubic
                }
                NumberAnimation {
                    target: currSlideImg
                    property: "x"
                    from: slideStage.width
                    to: 0
                    duration: 520
                    easing.type: Easing.OutCubic
                }
            }
        }

        // Capa 2: Mascaras diagonales (izquierda + derecha paralela) y lineas delimitadoras del paralelogramo
        Canvas {
            id: dividerCanvas
            anchors.fill: parent
            z: 2
            onPaint: {
                var ctx = getContext("2d")
                ctx.reset()
                var topX = mainArea.diagTopX
                var botX = mainArea.diagBotX
                var sY = mainArea.splitY
                var lBrkX = mainArea.leftBreakX
                var rBrkX = mainArea.rightBreakX

                // 1) Poligono solido del panel izquierdo (recorta el borde diagonal izquierdo hasta abajo)
                ctx.beginPath()
                ctx.moveTo(0, 0)
                ctx.lineTo(topX, 0)
                ctx.lineTo(botX, height)
                ctx.lineTo(0, height)
                ctx.closePath()
                ctx.fillStyle = win.panelLeft.toString()
                ctx.fill()

                // 2) Triangulo exterior derecho (de arriba hasta abajo del todo, mismo color que panel izquierdo)
                ctx.beginPath()
                ctx.moveTo(width, 0)
                ctx.lineTo(width, height)
                ctx.lineTo(width - mainArea.diagDx, height)
                ctx.closePath()
                ctx.fillStyle = win.panelLeft.toString()
                ctx.fill()

                // 3) Linea diagonal izquierda (de arriba hasta abajo del todo)
                ctx.beginPath()
                ctx.moveTo(topX, 0)
                ctx.lineTo(botX, height)
                ctx.lineWidth = 2
                ctx.strokeStyle = win.accent.toString()
                ctx.stroke()

                // 4) Linea diagonal derecha paralela (de esquina superior derecha hasta abajo del todo)
                ctx.beginPath()
                ctx.moveTo(width, 0)
                ctx.lineTo(width - mainArea.diagDx, height)
                ctx.lineWidth = 2
                ctx.strokeStyle = win.accent.toString()
                ctx.stroke()

                // 5) Linea horizontal conectando ambas diagonales
                ctx.beginPath()
                ctx.moveTo(lBrkX, sY)
                ctx.lineTo(rBrkX, sY)
                ctx.lineWidth = 2
                ctx.strokeStyle = win.accent.toString()
                ctx.stroke()
            }
            onWidthChanged: requestPaint()
            onHeightChanged: requestPaint()
        }

        // Capa 3a: Espacio inferior centrado entre ambas diagonales para las frases e indicadores
        Item {
            id: captionBand
            x: mainArea.captionLeftX
            y: mainArea.splitY
            width: Math.max(1, mainArea.captionRightX - mainArea.captionLeftX)
            height: Math.max(1, mainArea.height - mainArea.splitY)
            z: 3

            ColumnLayout {
                anchors.fill: parent
                anchors.leftMargin: 18
                anchors.rightMargin: 22
                anchors.topMargin: 10
                anchors.bottomMargin: 10
                spacing: 5

                Item { Layout.fillHeight: true }

                Text {
                    Layout.fillWidth: true
                    text: win.currentSlide ? win.currentSlide.title : ""
                    font.family: "Space Grotesk"
                    font.pixelSize: 16
                    font.weight: Font.Bold
                    color: win.textPrimary
                    horizontalAlignment: Text.AlignHCenter
                    wrapMode: Text.Wrap
                }

                Text {
                    Layout.fillWidth: true
                    text: win.currentSlide ? win.currentSlide.description : ""
                    font.family: "Inter"
                    font.pixelSize: 12
                    color: win.textSecondary
                    horizontalAlignment: Text.AlignHCenter
                    wrapMode: Text.Wrap
                }

                Row {
                    Layout.alignment: Qt.AlignHCenter
                    Layout.topMargin: 4
                    spacing: 6
                    Repeater {
                        model: win.slidesList ? win.slidesList.length : 0
                        delegate: Rectangle {
                            required property int index
                            width: index === win.slideIndex ? 22 : 7
                            height: 7
                            radius: 4
                            color: index === win.slideIndex ? win.accent : win.borderCol

                            Behavior on width { NumberAnimation { duration: 220; easing.type: Easing.OutCubic } }

                            MouseArea {
                                anchors.fill: parent
                                anchors.margins: -4
                                cursorShape: Qt.PointingHandCursor
                                onClicked: win.advanceSlide(index)
                            }
                        }
                    }
                }

                Item { Layout.fillHeight: true }
            }
        }

        // Capa 3b: Columna izquierda (identidad NEXORA + estado / opciones de desinstalacion)
        ColumnLayout {
            x: 30
            y: 28
            width: Math.max(220, mainArea.diagBotX - 42)
            height: Math.max(100, mainArea.height - 56)
            spacing: 14
            z: 3

            Image {
                visible: installerBridge.logoUrl.length > 0
                source: installerBridge.logoUrl
                Layout.preferredWidth: 160
                Layout.preferredHeight: 50
                fillMode: Image.PreserveAspectFit
            }

            Text {
                text: installerBridge.mode === "uninstall"
                      ? "Desinstalar NEXORA"
                      : (installerBridge.mode === "update" ? "Actualizando NEXORA" : "Instalar NEXORA")
                font.family: "Space Grotesk"
                font.pixelSize: 22
                font.weight: Font.Bold
                color: win.textPrimary
                Layout.fillWidth: true
                wrapMode: Text.Wrap
            }

            Text {
                objectName: "installerStatusText"
                visible: !(installerBridge.done || installerBridge.errorText.length > 0)
                text: installerBridge.statusText
                font.family: "Inter"
                font.pixelSize: 13
                color: installerBridge.errorText.length > 0 ? win.dangerCol : win.textSecondary
                Layout.fillWidth: true
                wrapMode: Text.Wrap
            }

            // Indicador visual de etapas del proceso de actualizacion (v1.4.5)
            ColumnLayout {
                objectName: "updaterStagesStepper"
                visible: installerBridge.mode === "update"
                Layout.fillWidth: true
                spacing: 8

                readonly property int activeStepIndex: {
                    var k = installerBridge.stageKey
                    if (k === "done") return 3
                    if (k === "installing" || k === "finalizing") return 1
                    if (k === "verifying" || k === "closing" || k === "preparing") return 0
                    return -1
                }

                Repeater {
                    model: [
                        { idx: 0, title: "Verificación y preparación", subtitle: "Integridad SHA-256 y cierre seguro" },
                        { idx: 1, title: "Instalación de actualización", subtitle: "Actualizando binarios y preservando tus datos" },
                        { idx: 2, title: "Finalización", subtitle: "Listo para reiniciar NEXORA al pulsar Cerrar" }
                    ]
                    delegate: RowLayout {
                        required property var modelData
                        readonly property bool isErr: installerBridge.errorText.length > 0
                        readonly property bool isCompleted: !isErr && (
                            installerBridge.done
                            || parent.activeStepIndex > modelData.idx
                        )
                        readonly property bool isCurrent: !isErr && !installerBridge.done && (
                            parent.activeStepIndex === modelData.idx
                        )
                        Layout.fillWidth: true
                        spacing: 10

                        Rectangle {
                            width: 22
                            height: 22
                            radius: 11
                            color: isErr ? win.dangerCol
                                   : (isCompleted ? "#16A34A" : (isCurrent ? win.accent : "transparent"))
                            border.width: (isCompleted || isCurrent || isErr) ? 0 : 1.5
                            border.color: win.borderCol
                            Behavior on color { ColorAnimation { duration: 200 } }

                            Text {
                                anchors.centerIn: parent
                                text: isCompleted ? "✓" : (isErr ? "!" : (modelData.idx + 1))
                                font.family: "Inter"
                                font.pixelSize: 11
                                font.weight: Font.Bold
                                color: (isCompleted || isCurrent || isErr) ? "#FFFFFF" : win.textSecondary
                            }
                        }

                        ColumnLayout {
                            Layout.fillWidth: true
                            spacing: 1
                            Text {
                                text: modelData.title
                                font.family: "Inter"
                                font.pixelSize: 12
                                font.weight: (isCurrent || isCompleted) ? Font.DemiBold : Font.Normal
                                color: isErr ? win.dangerCol : win.textPrimary
                                Layout.fillWidth: true
                                wrapMode: Text.Wrap
                            }
                            Text {
                                text: modelData.subtitle
                                font.family: "Inter"
                                font.pixelSize: 10
                                color: win.textSecondary
                                Layout.fillWidth: true
                                wrapMode: Text.Wrap
                            }
                        }
                    }
                }
            }

            // Banner visual claro de resultado final o error (v1.4.5)
            Rectangle {
                objectName: "updaterResultBanner"
                visible: installerBridge.done || installerBridge.errorText.length > 0
                Layout.fillWidth: true
                implicitHeight: resultBannerTxt.implicitHeight + 16
                radius: 8
                color: installerBridge.errorText.length > 0
                       ? (win.isDark ? "#33161B" : "#FEE2E2")
                       : (win.isDark ? "#112D21" : "#DCFCE7")
                border.width: 1
                border.color: installerBridge.errorText.length > 0 ? win.dangerCol : "#16A34A"

                Text {
                    id: resultBannerTxt
                    objectName: "updaterResultBannerText"
                    anchors.fill: parent
                    anchors.margins: 8
                    text: installerBridge.errorText.length > 0
                          ? installerBridge.errorText
                          : (installerBridge.mode === "update"
                             ? "Actualización lista. Tus datos y credenciales se conservaron intactos. Pulsa «Cerrar» para abrir NEXORA."
                             : installerBridge.statusText)
                    font.family: "Inter"
                    font.pixelSize: 11
                    color: installerBridge.errorText.length > 0
                           ? (win.isDark ? "#FCA5A5" : "#991B1B")
                           : (win.isDark ? "#86EFAC" : "#166534")
                    wrapMode: Text.Wrap
                }
            }

            // Opciones de instalacion (accesos directos en Escritorio y Menu Inicio)
            ColumnLayout {
                visible: installerBridge.mode === "install" && !installerBridge.done
                Layout.fillWidth: true
                spacing: 10

                CheckBox {
                    id: chkDesktopIcon
                    Layout.fillWidth: true
                    checked: win.createDesktopIcon
                    enabled: !installerBridge.busy
                    onToggled: win.createDesktopIcon = checked
                    text: "Crear acceso directo en el escritorio"
                    indicator: Rectangle {
                        implicitWidth: 18
                        implicitHeight: 18
                        x: chkDesktopIcon.leftPadding
                        y: parent.height / 2 - height / 2
                        radius: 4
                        color: chkDesktopIcon.checked ? win.accent : "transparent"
                        border.width: 1.5
                        border.color: chkDesktopIcon.checked ? win.accent : win.borderCol
                        Text {
                            anchors.centerIn: parent
                            visible: chkDesktopIcon.checked
                            text: "✓"
                            font.pixelSize: 12
                            font.weight: Font.Bold
                            color: "#FFFFFF"
                        }
                    }
                    contentItem: Text {
                        text: chkDesktopIcon.text
                        font.family: "Inter"
                        font.pixelSize: 12
                        color: win.textPrimary
                        leftPadding: chkDesktopIcon.indicator.width + 8
                        verticalAlignment: Text.AlignVCenter
                        wrapMode: Text.Wrap
                    }
                }

                CheckBox {
                    id: chkStartMenuIcon
                    Layout.fillWidth: true
                    checked: win.createStartMenuIcon
                    enabled: !installerBridge.busy
                    onToggled: win.createStartMenuIcon = checked
                    text: "Crear accesos directos en el menú Inicio"
                    indicator: Rectangle {
                        implicitWidth: 18
                        implicitHeight: 18
                        x: chkStartMenuIcon.leftPadding
                        y: parent.height / 2 - height / 2
                        radius: 4
                        color: chkStartMenuIcon.checked ? win.accent : "transparent"
                        border.width: 1.5
                        border.color: chkStartMenuIcon.checked ? win.accent : win.borderCol
                        Text {
                            anchors.centerIn: parent
                            visible: chkStartMenuIcon.checked
                            text: "✓"
                            font.pixelSize: 12
                            font.weight: Font.Bold
                            color: "#FFFFFF"
                        }
                    }
                    contentItem: Text {
                        text: chkStartMenuIcon.text
                        font.family: "Inter"
                        font.pixelSize: 12
                        color: win.textPrimary
                        leftPadding: chkStartMenuIcon.indicator.width + 8
                        verticalAlignment: Text.AlignVCenter
                        wrapMode: Text.Wrap
                    }
                }

                CheckBox {
                    id: chkAutostart
                    Layout.fillWidth: true
                    checked: win.enableAutostart
                    enabled: !installerBridge.busy
                    onToggled: win.enableAutostart = checked
                    text: "Iniciar NEXORA automáticamente al encender el equipo"
                    indicator: Rectangle {
                        implicitWidth: 18
                        implicitHeight: 18
                        x: chkAutostart.leftPadding
                        y: parent.height / 2 - height / 2
                        radius: 4
                        color: chkAutostart.checked ? win.accent : "transparent"
                        border.width: 1.5
                        border.color: chkAutostart.checked ? win.accent : win.borderCol
                        Text {
                            anchors.centerIn: parent
                            visible: chkAutostart.checked
                            text: "✓"
                            font.pixelSize: 12
                            font.weight: Font.Bold
                            color: "#FFFFFF"
                        }
                    }
                    contentItem: Text {
                        text: chkAutostart.text
                        font.family: "Inter"
                        font.pixelSize: 12
                        color: win.textPrimary
                        leftPadding: chkAutostart.indicator.width + 8
                        verticalAlignment: Text.AlignVCenter
                        wrapMode: Text.Wrap
                    }
                }

                RowLayout {
                    Layout.topMargin: 10
                    spacing: 10

                    Button {
                        id: btnCancelInstall
                        text: "Cancelar"
                        enabled: !installerBridge.busy
                        hoverEnabled: true
                        onClicked: installerBridge.closeApp()
                        background: Rectangle {
                            implicitHeight: 36
                            radius: 8
                            color: btnCancelInstall.hovered ? win.btnSecondaryHover : win.btnSecondaryBg
                            border.width: 1
                            border.color: win.borderCol
                        }
                        contentItem: Text {
                            text: btnCancelInstall.text
                            color: win.textPrimary
                            font.family: "Inter"
                            font.pixelSize: 13
                            font.weight: Font.Medium
                            horizontalAlignment: Text.AlignHCenter
                            verticalAlignment: Text.AlignVCenter
                            leftPadding: 16
                            rightPadding: 16
                        }
                    }

                    Button {
                        id: btnInstall
                        text: installerBridge.busy ? "Instalando..." : "Instalar"
                        enabled: !installerBridge.busy
                        hoverEnabled: true
                        onClicked: installerBridge.runInstall(
                            win.createDesktopIcon,
                            win.createStartMenuIcon,
                            win.enableAutostart
                        )
                        background: Rectangle {
                            implicitHeight: 36
                            radius: 8
                            color: win.accent
                            opacity: btnInstall.enabled ? (btnInstall.hovered ? 0.9 : 1.0) : 0.55
                        }
                        contentItem: Text {
                            text: btnInstall.text
                            color: "#FFFFFF"
                            font.family: "Inter"
                            font.pixelSize: 13
                            font.weight: Font.DemiBold
                            horizontalAlignment: Text.AlignHCenter
                            verticalAlignment: Text.AlignVCenter
                            leftPadding: 20
                            rightPadding: 20
                        }
                    }
                }
            }

            // Opciones especificas de desinstalacion (modelos IA y datos academicos)
            ColumnLayout {
                visible: installerBridge.mode === "uninstall" && !installerBridge.done
                Layout.fillWidth: true
                spacing: 10

                CheckBox {
                    id: chkAiModels
                    Layout.fillWidth: true
                    visible: installerBridge.hasAiModels
                    checked: win.removeAiModels
                    enabled: !installerBridge.busy
                    onToggled: win.removeAiModels = checked
                    text: "Eliminar modelos de IA local (" + installerBridge.aiModelsSizeLabel + ")"
                    indicator: Rectangle {
                        implicitWidth: 18
                        implicitHeight: 18
                        x: chkAiModels.leftPadding
                        y: parent.height / 2 - height / 2
                        radius: 4
                        color: chkAiModels.checked ? win.accent : "transparent"
                        border.width: 1.5
                        border.color: chkAiModels.checked ? win.accent : win.borderCol
                        Text {
                            anchors.centerIn: parent
                            visible: chkAiModels.checked
                            text: "✓"
                            font.pixelSize: 12
                            font.weight: Font.Bold
                            color: "#FFFFFF"
                        }
                    }
                    contentItem: Text {
                        text: chkAiModels.text
                        font.family: "Inter"
                        font.pixelSize: 12
                        color: win.textPrimary
                        leftPadding: chkAiModels.indicator.width + 8
                        verticalAlignment: Text.AlignVCenter
                        wrapMode: Text.Wrap
                    }
                }

                CheckBox {
                    id: chkUserData
                    Layout.fillWidth: true
                    visible: installerBridge.hasUserData
                    checked: win.removeUserData
                    enabled: !installerBridge.busy
                    onToggled: win.removeUserData = checked
                    text: "Eliminar base de datos y adjuntos (" + installerBridge.userDataSizeLabel + ")"
                    indicator: Rectangle {
                        implicitWidth: 18
                        implicitHeight: 18
                        x: chkUserData.leftPadding
                        y: parent.height / 2 - height / 2
                        radius: 4
                        color: chkUserData.checked ? win.accent : "transparent"
                        border.width: 1.5
                        border.color: chkUserData.checked ? win.accent : win.borderCol
                        Text {
                            anchors.centerIn: parent
                            visible: chkUserData.checked
                            text: "✓"
                            font.pixelSize: 12
                            font.weight: Font.Bold
                            color: "#FFFFFF"
                        }
                    }
                    contentItem: Text {
                        text: chkUserData.text
                        font.family: "Inter"
                        font.pixelSize: 12
                        color: win.textPrimary
                        leftPadding: chkUserData.indicator.width + 8
                        verticalAlignment: Text.AlignVCenter
                        wrapMode: Text.Wrap
                    }
                }

                CheckBox {
                    id: chkConfig
                    Layout.fillWidth: true
                    visible: installerBridge.hasConfig
                    checked: win.removeConfig
                    enabled: !installerBridge.busy
                    onToggled: win.removeConfig = checked
                    text: "Eliminar preferencias guardadas"
                    indicator: Rectangle {
                        implicitWidth: 18
                        implicitHeight: 18
                        x: chkConfig.leftPadding
                        y: parent.height / 2 - height / 2
                        radius: 4
                        color: chkConfig.checked ? win.accent : "transparent"
                        border.width: 1.5
                        border.color: chkConfig.checked ? win.accent : win.borderCol
                        Text {
                            anchors.centerIn: parent
                            visible: chkConfig.checked
                            text: "✓"
                            font.pixelSize: 12
                            font.weight: Font.Bold
                            color: "#FFFFFF"
                        }
                    }
                    contentItem: Text {
                        text: chkConfig.text
                        font.family: "Inter"
                        font.pixelSize: 12
                        color: win.textPrimary
                        leftPadding: chkConfig.indicator.width + 8
                        verticalAlignment: Text.AlignVCenter
                        wrapMode: Text.Wrap
                    }
                }

                RowLayout {
                    Layout.topMargin: 10
                    spacing: 10

                    Button {
                        id: btnCancel
                        text: "Cancelar"
                        enabled: !installerBridge.busy
                        hoverEnabled: true
                        onClicked: installerBridge.closeApp()
                        background: Rectangle {
                            implicitHeight: 36
                            radius: 8
                            color: btnCancel.hovered ? win.btnSecondaryHover : win.btnSecondaryBg
                            border.width: 1
                            border.color: win.borderCol
                        }
                        contentItem: Text {
                            text: btnCancel.text
                            color: win.textPrimary
                            font.family: "Inter"
                            font.pixelSize: 13
                            font.weight: Font.Medium
                            horizontalAlignment: Text.AlignHCenter
                            verticalAlignment: Text.AlignVCenter
                            leftPadding: 16
                            rightPadding: 16
                        }
                    }

                    Button {
                        id: btnUninstall
                        text: "Desinstalar"
                        enabled: !installerBridge.busy
                        hoverEnabled: true
                        onClicked: installerBridge.runUninstall(
                            win.removeAiModels,
                            win.removeUserData,
                            win.removeConfig
                        )
                        background: Rectangle {
                            implicitHeight: 36
                            radius: 8
                            color: win.dangerCol
                            opacity: btnUninstall.enabled ? (btnUninstall.hovered ? 0.9 : 1.0) : 0.5
                        }
                        contentItem: Text {
                            text: btnUninstall.text
                            color: "#FFFFFF"
                            font.family: "Inter"
                            font.pixelSize: 13
                            font.weight: Font.DemiBold
                            horizontalAlignment: Text.AlignHCenter
                            verticalAlignment: Text.AlignVCenter
                            leftPadding: 18
                            rightPadding: 18
                        }
                    }
                }
            }

            RowLayout {
                visible: installerBridge.done || installerBridge.errorText.length > 0
                Layout.topMargin: 8
                spacing: 10

                Button {
                    id: btnOpenNexora
                    visible: installerBridge.done && installerBridge.mode === "install"
                    text: "Abrir NEXORA"
                    hoverEnabled: true
                    onClicked: installerBridge.launchInstalledApp()
                    background: Rectangle {
                        implicitHeight: 36
                        radius: 8
                        color: win.accent
                        opacity: btnOpenNexora.hovered ? 0.9 : 1.0
                    }
                    contentItem: Text {
                        text: btnOpenNexora.text
                        color: "#FFFFFF"
                        font.family: "Inter"
                        font.pixelSize: 13
                        font.weight: Font.DemiBold
                        horizontalAlignment: Text.AlignHCenter
                        verticalAlignment: Text.AlignVCenter
                        leftPadding: 18
                        rightPadding: 18
                    }
                }

                Button {
                    id: btnClose
                    objectName: "installerCloseButton"
                    text: "Cerrar"
                    hoverEnabled: true
                    onClicked: installerBridge.closeApp()
                    background: Rectangle {
                        implicitHeight: 36
                        radius: 8
                        color: btnClose.hovered ? win.btnSecondaryHover : win.btnSecondaryBg
                        border.width: 1
                        border.color: win.borderCol
                    }
                    contentItem: Text {
                        text: btnClose.text
                        color: win.textPrimary
                        font.family: "Inter"
                        font.pixelSize: 13
                        font.weight: Font.Medium
                        horizontalAlignment: Text.AlignHCenter
                        verticalAlignment: Text.AlignVCenter
                        leftPadding: 18
                        rightPadding: 18
                    }
                }
            }

            Item { Layout.fillHeight: true }
        }
    }

    // Franja inferior de progreso (oculta en desinstalacion hasta que el usuario inicie el proceso)
    Rectangle {
        visible: win.showProgressBar
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.bottom: parent.bottom
        height: 64
        color: win.isDark ? "#0D1526" : "#FFFFFF"

        Rectangle {
            anchors.top: parent.top
            anchors.left: parent.left
            anchors.right: parent.right
            height: 1
            color: win.borderCol
        }

        ColumnLayout {
            anchors.fill: parent
            anchors.leftMargin: 30
            anchors.rightMargin: 30
            spacing: 6

            RowLayout {
                Layout.fillWidth: true
                Text {
                    text: installerBridge.errorText.length > 0
                          ? installerBridge.errorText
                          : installerBridge.statusText
                    font.family: "Inter"
                    font.pixelSize: 11
                    color: installerBridge.errorText.length > 0 ? win.dangerCol : win.textSecondary
                    elide: Text.ElideRight
                    Layout.fillWidth: true
                }
                Text {
                    text: installerBridge.progress + "%"
                    font.family: "JetBrains Mono"
                    font.pixelSize: 11
                    color: win.textPrimary
                }
            }

            ProgressBar {
                Layout.fillWidth: true
                from: 0
                to: 100
                value: installerBridge.progress
                background: Rectangle {
                    implicitHeight: 7
                    radius: 4
                    color: win.isDark ? "#1E293B" : "#E2E8F0"
                }
                contentItem: Item {
                    implicitHeight: 7
                    Rectangle {
                        width: parent.width * (installerBridge.progress / 100.0)
                        height: parent.height
                        radius: 4
                        color: installerBridge.errorText.length > 0 ? win.dangerCol : win.accent
                    }
                }
            }
        }
    }
}
