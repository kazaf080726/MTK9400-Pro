import QtQuick
import QtQuick.Controls
import "../theme"

// 自绘下拉：展开时 Arrow 旋转、列表淡入 + 选中行高亮
Item {
    id: root
    property var options: []       // [{label, value?}]
    property int currentIndex: 0
    signal activated(int index)

    implicitHeight: 40
    implicitWidth: 260

    Rectangle {
        id: box
        anchors.fill: parent
        radius: Theme.rSmall
        color: Theme.alpha(Theme.surfaceHi, 0.8)
        border.width: 1
        border.color: ma.containsMouse || pop.visible ? Theme.strokeHi : Theme.stroke
        Behavior on border.color { ColorAnimation { duration: Theme.durFast } }
    }

    Text {
        anchors.left: parent.left
        anchors.leftMargin: 12
        anchors.right: arrow.left
        anchors.rightMargin: 8
        anchors.verticalCenter: parent.verticalCenter
        text: root.options.length ? (root.options[Math.min(root.currentIndex, root.options.length - 1)].label || "") : "（无）"
        color: Theme.text
        font.family: Theme.fontFamily
        font.pixelSize: Theme.fsSmall
        elide: Text.ElideRight
    }

    Text {
        id: arrow
        anchors.right: parent.right
        anchors.rightMargin: 12
        anchors.verticalCenter: parent.verticalCenter
        text: "▾"
        color: Theme.textDim
        font.pixelSize: 12
        rotation: pop.visible ? 180 : 0
        Behavior on rotation { NumberAnimation { duration: Theme.durNormal; easing.type: Easing.OutCubic } }
    }

    MouseArea {
        id: ma
        anchors.fill: parent
        hoverEnabled: true
        cursorShape: Qt.PointingHandCursor
        onClicked: pop.visible ? pop.close() : pop.open()
    }

    Popup {
        id: pop
        y: box.height + 6
        width: root.width
        padding: 6
        closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutside
        background: Rectangle {
            radius: Theme.rMed
            color: "#0E1829"
            border.width: 1
            border.color: Theme.strokeHi
        }
        contentItem: ListView {
            implicitHeight: Math.min(280, root.options.length * 34 + 8)
            clip: true
            model: root.options
            delegate: Rectangle {
                width: ListView.view.width
                height: 32
                radius: 8
                color: index === root.currentIndex ? Theme.alpha(Theme.accent, 0.18)
                     : (itemMa.containsMouse ? Qt.rgba(1, 1, 1, 0.05) : "transparent")
                Behavior on color { ColorAnimation { duration: Theme.durFast } }
                Text {
                    anchors.left: parent.left
                    anchors.leftMargin: 10
                    anchors.right: parent.right
                    anchors.rightMargin: 10
                    anchors.verticalCenter: parent.verticalCenter
                    text: modelData.label || ""
                    color: index === root.currentIndex ? Theme.text : Theme.textDim
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fsSmall
                    elide: Text.ElideRight
                }
                MouseArea {
                    id: itemMa
                    anchors.fill: parent
                    hoverEnabled: true
                    cursorShape: Qt.PointingHandCursor
                    onClicked: {
                        root.currentIndex = index
                        root.activated(index)
                        pop.close()
                    }
                }
            }
        }
    }
}
