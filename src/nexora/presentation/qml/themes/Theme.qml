pragma Singleton
import QtQuick

QtObject {
    id: theme

    readonly property bool dark: typeof themeController !== "undefined" && themeController !== null
                                 ? themeController.isDark
                                 : false
    readonly property bool compact: typeof themeController !== "undefined" && themeController !== null
                                    ? themeController.uiDensity === "compact"
                                    : false

    // Identidad de marca permanente
    readonly property color midnightNavy: "#101A2D"
    readonly property color electricBlue: "#2563EB"
    readonly property color cyberBlue: "#60A5FA"
    readonly property color digitalCyan: "#22D3EE"
    readonly property color digitalViolet: "#8B5CF6"
    readonly property color cloudWhite: "#F3F6FC"

    // Tokens semanticos reactivos (Claro / Oscuro)
    readonly property color background: dark ? "#0B1220" : "#F5F8FD"
    readonly property color surface: dark ? "#111C2E" : "#FFFFFF"
    readonly property color surfaceSecondary: dark ? "#18263B" : "#EDF2F8"
    readonly property color surfaceElevated: dark ? "#1D2D46" : "#FFFFFF"
    readonly property color textPrimary: dark ? "#F2F6FC" : "#152238"
    readonly property color textSecondary: dark ? "#A7B6CB" : "#65758B"
    readonly property color border: dark ? "#2A3B53" : "#DCE5F0"
    readonly property color primary: dark ? "#78A9FF" : "#2563EB"
    readonly property color primaryHover: dark ? "#9ABEFF" : "#1D4ED8"
    readonly property color primaryContrast: dark ? "#0B1220" : "#FFFFFF"
    readonly property color selection: dark ? "#19345B" : "#E8F0FF"
    readonly property color focus: dark ? "#78A9FF" : "#2563EB"

    // Acentos por modulo
    readonly property color plannerAccent: dark ? "#78A9FF" : "#2563EB"
    readonly property color tasksAccent: dark ? "#B69BFF" : "#7C3AED"
    readonly property color syncAccent: dark ? "#67E8F9" : "#0E7490"
    readonly property color intelligenceAccent: dark ? "#A5B4FC" : "#4F46E5"
    readonly property color assisgoAccent: dark ? "#5EEAD4" : "#0D9488"

    // Estados semanticos
    readonly property color success: dark ? "#4ADE80" : "#15803D"
    readonly property color warning: dark ? "#FBBF24" : "#B45309"
    readonly property color error: dark ? "#F87171" : "#DC2626"
    readonly property color info: dark ? "#78A9FF" : "#2563EB"
    readonly property color neutral: dark ? "#94A3B8" : "#64748B"
    readonly property color scrim: dark ? "#AA050A14" : "#66101A2D"

    // Tipografia
    readonly property string fontDisplay: "Space Grotesk"
    readonly property string fontBody: "Inter"
    readonly property string fontMono: "JetBrains Mono"

    // Espaciados y radios segun densidad
    readonly property int radiusSm: 8
    readonly property int radiusMd: 12
    readonly property int radiusLg: 16
    readonly property int spaceSm: compact ? 8 : 10
    readonly property int spaceMd: compact ? 12 : 16
    readonly property int spaceLg: compact ? 18 : 24
}
