import QtQuick
import "../theme"

// 分段选择：选中块用 OutBack 滑动 + 文字颜色渐变
Rectangle {
    id: root
    property var options: []          // [{value, label}]
    property string current: ""
    signal changed(string value)

    implicitHeight: 46
    radius: Theme.rMed
    color: Theme.alpha(Theme.surface, 0.75)
    border.width: 1
    border.color: Theme.stroke

    function indexOfValue(v) {
        for (var i = 0; i < options.length; i++) if (options[i].value === v) return i
        return 0
    }

    property int curIndex: indexOfValue(current)

    Rectangle {
        id: thumb
        y: 4
        height: parent.height - 8
        width: (parent.width - 8 - (root.options.length - 1) * 4) / Math.max(1, root.options.length)
        x: 4 + root.curIndex * (width + 4)
        radius: Theme.rSmall
        gradient: Gradient {
            orientation: Gradient.Horizontal
            GradientStop { position: 0; color: Theme.alpha(Theme.accent, 0.28) }
            GradientStop { position: 1; color: Theme.alpha(Theme.accent2, 0.28) }
        }
        border.width: 1
        border.color: Theme.alpha(Theme.accent, 0.5)

        Behavior on x { NumberAnimation { duration: 300; easing.type: Easing.OutBack; easing.overshoot: 1.4 } }
    }

    Row {
        anchors.fill: parent
        anchors.margins: 4
        spacing: 4
        Repeater {
            model: root.options
            Item {
                width: (root.width - 8 - (root.options.length - 1) * 4) / Math.max(1, root.options.length)
                height: parent.height
                Text {
                    anchors.centerIn: parent
                    text: modelData.label
                    color: modelData.value === root.current ? Theme.text : Theme.textDim
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fsBody
                    font.weight: modelData.value === root.current ? Font.DemiBold : Font.Normal
                    Behavior on color { ColorAnimation { duration: Theme.durNormal } }
                }
                MouseArea {
                    anchors.fill: parent
                    cursorShape: Qt.PointingHandCursor
                    onClicked: root.changed(modelData.value)
                }
            }
        }
    }
}
