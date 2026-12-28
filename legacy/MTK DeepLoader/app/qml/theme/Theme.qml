pragma Singleton
import QtQuick 2.15

QtObject {
    // ---- palette: Aurora (dark) ----
    readonly property color bg0: "#060A13"
    readonly property color bg1: "#0B1322"
    readonly property color surface: "#111A2C"
    readonly property color surfaceHi: "#17233A"
    readonly property color stroke: "#22314C"
    readonly property color strokeHi: "#33507A"
    readonly property color text: "#EAF1FB"
    readonly property color textDim: "#93A4BE"
    readonly property color textFaint: "#5F7190"
    readonly property color accent: "#38BDF8"
    readonly property color accent2: "#8B5CF6"
    readonly property color accent3: "#22D3EE"
    readonly property color good: "#34D399"
    readonly property color warn: "#FBBF24"
    readonly property color bad: "#F87171"
    readonly property color gold: "#FCD34D"

    // ---- geometry ----
    readonly property int rSmall: 8
    readonly property int rMed: 12
    readonly property int rLarge: 18
    readonly property int rXLarge: 24

    // ---- motion ----
    readonly property int durFast: 110
    readonly property int durNormal: 200
    readonly property int durSlow: 320

    // ---- type ----
    readonly property string fontFamily: "Microsoft YaHei UI"
    readonly property string monoFamily: "Cascadia Mono"
    readonly property int fsDisplay: 30
    readonly property int fsTitle: 22
    readonly property int fsHead: 16
    readonly property int fsBody: 13
    readonly property int fsSmall: 12
    readonly property int fsTiny: 11

    function alpha(c, a) {
        return Qt.rgba(c.r, c.g, c.b, a)
    }
}
