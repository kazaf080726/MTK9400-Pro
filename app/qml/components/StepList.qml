import QtQuick
import "../theme"

// 步骤时间线：pending（灰）/ running（呼吸发光）/ done（绿勾）/ fail（红叉）
Item {
    id: root
    property var steps: []            // [{title, detail, state}]
    implicitHeight: col.implicitHeight

    Column {
        id: col
        width: parent.width
        spacing: 0

        Repeater {
            model: root.steps
            Item {
                id: rowItem
                width: col.width
                height: body.implicitHeight + 20

                property string st: modelData.state || "pending"
                property color stColor: st === "done" ? Theme.good
                                      : st === "running" ? Theme.accent
                                      : st === "fail" ? Theme.bad
                                      : Theme.textFaint

                // 连接线
                Rectangle {
                    visible: index < root.steps.length - 1
                    x: 13
                    y: 30
                    width: 2
                    height: rowItem.height - 22
                    radius: 1
                    color: rowItem.st === "done" ? Theme.alpha(Theme.good, 0.45) : Theme.stroke
                    Behavior on color { ColorAnimation { duration: Theme.durNormal } }
                }

                // 圆点
                Item {
                    id: dot
                    x: 0
                    y: 4
                    width: 28
                    height: 28

                    Rectangle {
                        anchors.fill: parent
                        radius: width / 2
                        color: rowItem.st === "pending" ? Theme.alpha(Theme.surfaceHi, 0.9) : Theme.alpha(rowItem.stColor, 0.16)
                        border.width: 1.5
                        border.color: rowItem.st === "pending" ? Theme.stroke : rowItem.stColor
                        Behavior on color { ColorAnimation { duration: Theme.durNormal } }
                        Behavior on border.color { ColorAnimation { duration: Theme.durNormal } }
                    }

                    // running 呼吸环
                    Rectangle {
                        anchors.fill: parent
                        anchors.margins: -3
                        radius: width / 2
                        color: "transparent"
                        border.width: 1.5
                        border.color: Theme.accent
                        opacity: 0
                        visible: rowItem.st === "running"
                        SequentialAnimation on opacity {
                            running: rowItem.st === "running"
                            loops: Animation.Infinite
                            NumberAnimation { from: 0.65; to: 0; duration: 1100; easing.type: Easing.OutCubic }
                            PauseAnimation { duration: 120 }
                        }
                        SequentialAnimation on scale {
                            running: rowItem.st === "running"
                            loops: Animation.Infinite
                            NumberAnimation { from: 0.9; to: 1.5; duration: 1100; easing.type: Easing.OutCubic }
                            PauseAnimation { duration: 120 }
                        }
                    }

                    Text {
                        anchors.centerIn: parent
                        text: rowItem.st === "done" ? "✓" : rowItem.st === "fail" ? "✕" : String(index + 1)
                        color: rowItem.st === "pending" ? Theme.textFaint : rowItem.stColor
                        font.family: Theme.fontFamily
                        font.pixelSize: rowItem.st === "pending" ? 12 : 13
                        font.weight: Font.DemiBold
                        scale: rowItem.st === "done" ? 1.12 : 1.0
                        Behavior on scale { NumberAnimation { duration: Theme.durNormal; easing.type: Easing.OutBack } }
                        Behavior on color { ColorAnimation { duration: Theme.durNormal } }
                    }
                }

                // 文字
                Column {
                    id: body
                    x: 44
                    width: parent.width - 44
                    y: 2
                    spacing: 4
                    Text {
                        text: modelData.title
                        color: rowItem.st === "pending" ? Theme.textDim : Theme.text
                        font.family: Theme.fontFamily
                        font.pixelSize: Theme.fsBody
                        font.weight: Font.DemiBold
                        Behavior on color { ColorAnimation { duration: Theme.durNormal } }
                    }
                    Text {
                        visible: (modelData.detail || "").length > 0
                        text: modelData.detail || ""
                        color: modelData.state === "running" ? Theme.text : Theme.textDim
                        font.family: Theme.fontFamily
                        font.pixelSize: Theme.fsSmall
                        lineHeight: 1.45
                        wrapMode: Text.WordWrap
                        width: parent.width
                        Behavior on color { ColorAnimation { duration: Theme.durNormal } }
                    }
                }
            }
        }
    }
}
