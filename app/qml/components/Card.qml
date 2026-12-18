import QtQuick
import "../theme"

// 毛玻璃卡片：默认描边 + hover 提亮 / 微抬升
Rectangle {
    id: root
    property bool hoverable: false
    property bool highlight: false
    property color tint: Theme.surface
    property real tintAlpha: 0.66

    radius: Theme.rLarge
    color: Theme.alpha(tint, tintAlpha)
    border.width: 1
    border.color: highlight ? Theme.alpha(Theme.accent, 0.55)
                            : (hoverable && hh.hovered ? Theme.strokeHi : Theme.stroke)

    HoverHandler { id: hh }

    scale: hoverable && hh.hovered ? 1.008 : 1.0
    Behavior on scale { NumberAnimation { duration: Theme.durNormal; easing.type: Easing.OutCubic } }
    Behavior on border.color { ColorAnimation { duration: Theme.durNormal } }

    // 顶部细微高光
    Rectangle {
        anchors.fill: parent
        anchors.margins: 1
        radius: parent.radius - 1
        gradient: Gradient {
            orientation: Gradient.Vertical
            GradientStop { position: 0.0; color: Qt.rgba(1, 1, 1, 0.045) }
            GradientStop { position: 0.35; color: "transparent" }
        }
    }
}
