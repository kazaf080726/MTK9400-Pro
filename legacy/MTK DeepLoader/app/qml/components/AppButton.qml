import QtQuick
import "../theme"

// 通用按钮：hover 提亮/放大、press 缩小 + 水波纹、松开 OutBack 回弹
Rectangle {
    id: root
    property string text: ""
    property string icon: ""
    property string variant: "primary"   // primary | soft | ghost | danger | good
    property bool busy: false
    property bool compact: false
    property bool selected: false
    signal clicked()

    implicitWidth: contentRow.implicitWidth + (compact ? 26 : 44)
    implicitHeight: compact ? 32 : 42
    radius: Theme.rMed
    clip: true
    border.width: 1

    property bool hovered: mouse.containsMouse
    property bool pressed: mouse.pressed
    property color baseColor: {
        if (variant === "primary") return "transparent"
        if (variant === "danger") return hovered ? "#3A1D24" : "#2A151B"
        if (variant === "good") return hovered ? "#123629" : "#0F2A21"
        if (variant === "ghost") return hovered ? Qt.rgba(1, 1, 1, 0.07) : "transparent"
        return hovered ? Theme.surfaceHi : Theme.surface
    }
    property color borderColor: {
        if (variant === "primary") return hovered ? "#7DD3FC" : Theme.alpha(Theme.accent, 0.55)
        if (variant === "danger") return hovered ? Theme.bad : Theme.alpha(Theme.bad, 0.45)
        if (variant === "good") return hovered ? Theme.good : Theme.alpha(Theme.good, 0.45)
        if (variant === "ghost") return hovered ? Theme.strokeHi : Theme.alpha(Theme.stroke, 0.7)
        return hovered ? Theme.strokeHi : Theme.stroke
    }
    color: baseColor
    border.color: borderColor

    // primary 渐变底
    Rectangle {
        anchors.fill: parent
        radius: parent.radius
        visible: root.variant === "primary"
        gradient: Gradient {
            orientation: Gradient.Horizontal
            GradientStop { position: 0.0; color: root.hovered ? "#37C7F2" : "#2BB4E8" }
            GradientStop { position: 1.0; color: root.hovered ? "#9B7BFF" : "#7E62F0" }
        }
    }
    // hover 提亮罩
    Rectangle {
        anchors.fill: parent
        radius: parent.radius
        color: "#FFFFFF"
        opacity: root.variant === "primary" ? (root.hovered ? 0.10 : 0.0) : (root.hovered ? 0.04 : 0.0)
        Behavior on opacity { NumberAnimation { duration: Theme.durFast } }
    }

    scale: root.pressed ? 0.965 : (root.hovered ? 1.035 : 1.0)
    Behavior on scale {
        NumberAnimation {
            duration: root.pressed ? 90 : 280
            easing.type: root.pressed ? Easing.OutCubic : Easing.OutBack
            easing.overshoot: 1.9
        }
    }

    Row {
        id: contentRow
        anchors.centerIn: parent
        spacing: 8
        Text {
            visible: root.icon.length > 0
            text: root.icon
            color: root.variant === "primary" ? "#08121F" : Theme.text
            font.family: Theme.fontFamily
            font.pixelSize: root.compact ? 13 : 15
            anchors.verticalCenter: parent.verticalCenter
        }
        Text {
            text: root.text
            color: root.variant === "primary" ? "#07111D" : (root.variant === "danger" ? "#FCA5A5" : (root.variant === "good" ? "#6EE7B7" : Theme.text))
            font.family: Theme.fontFamily
            font.pixelSize: root.compact ? Theme.fsSmall : Theme.fsBody
            font.weight: Font.DemiBold
            anchors.verticalCenter: parent.verticalCenter
        }
    }

    // 水波纹
    property real rippleX: width / 2
    property real rippleY: height / 2
    property real rippleSize: 0
    property real rippleOpacity: 0
    Rectangle {
        x: root.rippleX - root.rippleSize / 2
        y: root.rippleY - root.rippleSize / 2
        width: root.rippleSize
        height: width
        radius: width / 2
        color: root.variant === "primary" ? "#FFFFFF" : Theme.accent
        opacity: root.rippleOpacity
        visible: root.rippleOpacity > 0.001
    }
    ParallelAnimation {
        id: rippleAnim
        NumberAnimation { target: root; property: "rippleSize"; from: 0; to: Math.max(root.width, root.height) * 2.4; duration: 460; easing.type: Easing.OutCubic }
        NumberAnimation { target: root; property: "rippleOpacity"; from: root.variant === "primary" ? 0.45 : 0.22; to: 0; duration: 460; easing.type: Easing.OutCubic }
    }

    MouseArea {
        id: mouse
        anchors.fill: parent
        hoverEnabled: true
        cursorShape: Qt.PointingHandCursor
        onClicked: function (mouse) {
            root.rippleX = mouse.x
            root.rippleY = mouse.y
            root.rippleSize = 0
            rippleAnim.restart()
            root.clicked()
        }
    }

    // 键盘可达性
    activeFocusOnTab: true
    Keys.onPressed: function (e) {
        if (e.key === Qt.Key_Space || e.key === Qt.Key_Return) {
            root.clicked()
            e.accepted = true
        }
    }
}
