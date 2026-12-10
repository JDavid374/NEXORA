pragma Singleton
import QtQuick

QtObject {
    id: motion

    readonly property bool reduced: typeof themeController !== "undefined" && themeController !== null
                                    ? themeController.reducedMotion
                                    : false

    readonly property int moduleTransition: reduced ? 0 : 240
    readonly property int tabTransition: reduced ? 0 : 240
    readonly property int sidebarToggle: reduced ? 0 : 220
    readonly property int drawerToggle: reduced ? 0 : 220
    readonly property int dialogTransition: reduced ? 0 : 190
    readonly property int cardAppear: reduced ? 0 : 180
    readonly property int hoverTransition: reduced ? 0 : 120
    readonly property int stateTransition: reduced ? 0 : 160
    readonly property int themeTransition: reduced ? 0 : 150

    // Toast esquina superior derecha: 0.8s bajada EaseIn + 3.0s visible + 0.8s subida EaseOut
    readonly property int toastEnter: reduced ? 0 : 800
    readonly property int toastHold: 3000
    readonly property int toastExit: reduced ? 0 : 800

    // Cierre controlado de la aplicacion: 1.0s exacto con barra de carga animada
    readonly property int shutdownDuration: 1000
}
