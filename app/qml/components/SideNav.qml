import QtQuick
import "../theme"

// 侧栏导航：选中块用 OutBack 滑动，条目 hover 有背景与位移
Item {
    id: root
    property var items: []            // [{icon, label, badge?}]
    property int current: 0
    signal activated(int index)

    property int itemH: 46
    property int gap: 6
    implicitHeight: items.length * (itemH + gap) - gap

    // 滑动选中块
    Rectangle {
        id: indicator
        x: 0
        width: root.width
        height: root.itemH
        y: root.current * (root.itemH + root.gap)
        radius: Theme.rMed
        gradient: Gradient {
            orientation: Gradient.Horizontal
            GradientStop { position: 0; color: Theme.alpha(Theme.accent, 0.26) }
            GradientStop { position: 1; color: Theme.alpha(Theme.accent2, 0.22) }
        }
        border.width: 1
        border.color: Theme.alpha(Theme.accent, 0.5)

        Behavior on y { NumberAnimation { duration: 340; easing.type: Easing.OutBack; easing.overshoot: 1.35 } }
        Behavior on height { NumberAnimation { duration: 180 } }

        // 左侧发光条
        Rectangle {
            x: 0
            y: 10
            width: 3
            height: parent.height - 20
            radius: 1.5
            color: Theme.accent
            opacity: 0.9
        }
    }

    Column {
        spacing: root.gap

        Repeater {
            model: root.items
            Item {
                id: entry
                width: root.width
                height: root.itemH
                property bool active: index === root.current
                property bool hovered: ma.containsMouse

                Rectangle {
                    anchors.fill: parent
                    radius: Theme.rMed
                    color: Qt.rgba(1, 1, 1, entry.hovered && !entry.active ? 0.05 : 0)
                    Behavior on color { ColorAnimation { duration: Theme.durFast } }
                }

                Row {
                    x: 14
                    anchors.verticalCenter: parent.verticalCenter
                    spacing: 12
                    Text {
                        text: modelData.icon || ""
                        font.family: Theme.fontFamily
                        font.pixelSize: 15
                        color: entry.active ? Theme.accent : (entry.hovered ? Theme.text : Theme.textDim)
                        anchors.verticalCenter: parent.verticalCenter
                        x: entry.hovered ? 3 : 0
                        Behavior on x { NumberAnimation { duration: Theme.durNormal; easing.type: Easing.OutCubic } }
                        Behavior on color { ColorAnimation { duration: Theme.durNormal } }
                    }
                    Text {
                        text: modelData.label
                        color: entry.active ? Theme.text : (entry.hovered ? Theme.text : Theme.textDim)
                        font.family: Theme.fontFamily
                        font.pixelSize: Theme.fsBody
                        font.weight: entry.active ? Font.DemiBold : Font.Normal
                        anchors.verticalCenter: parent.verticalCenter
                        Behavior on color { ColorAnimation { duration: Theme.durNormal } }
                    }
                }

                MouseArea {
                    id: ma
                    anchors.fill: parent
                    hoverEnabled: true
                    cursorShape: Qt.PointingHandCursor
                    onClicked: root.activated(index)
                }
            }
        }
    }
}
