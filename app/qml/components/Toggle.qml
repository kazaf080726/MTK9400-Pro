import QtQuick
import "../theme"

// 动画开关：滑块 OutBack 移动、轨道颜色渐变
Rectangle {
    id: root
    property bool checked: false
    signal toggled(bool on)

    width: 48
    height: 28
    radius: 14
    color: checked ? Theme.alpha(Theme.accent, 0.55) : Theme.surfaceHi
    border.width: 1
    border.color: checked ? Theme.alpha(Theme.accent, 0.8) : Theme.stroke
    Behavior on color { ColorAnimation { duration: Theme.durNormal } }
    Behavior on border.color { ColorAnimation { duration: Theme.durNormal } }

    Rectangle {
        id: knob
        width: 22; height: 22
        radius: 11
        y: 2
        x: root.checked ? root.width - 24 : 2
        color: root.checked ? "#FFFFFF" : "#C3CFE0"
        Behavior on x { NumberAnimation { duration: 280; easing.type: Easing.OutBack; easing.overshoot: 1.6 } }
        Behavior on color { ColorAnimation { duration: Theme.durNormal } }
    }

    MouseArea {
        anchors.fill: parent
        cursorShape: Qt.PointingHandCursor
        onClicked: {
            root.checked = !root.checked
            root.toggled(root.checked)
        }
    }
}
