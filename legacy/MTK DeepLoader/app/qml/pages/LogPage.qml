import QtQuick
import QtQuick.Layouts
import "../theme"
import "../components"

Item {
    id: page
    readonly property var logs: backend.logs

    Column {
        anchors.fill: parent
        spacing: 14

        PageHeader {
            eyebrow: "LOG · 一切操作都有记录"
            title: "日志"
            subtitle: "每一步命令、每一个回复都写在这里。出问题时先看它 —— 别急着拔线或重刷。"
        }

        Card {
            width: parent.width
            height: parent.height - 96

            Column {
                anchors.fill: parent
                anchors.margins: 18
                spacing: 10

                Row {
                    spacing: 10
                    Text { text: "实时输出"; color: Theme.text; font.family: Theme.fontFamily; font.pixelSize: Theme.fsBody; font.weight: Font.DemiBold }
                    Tag { text: backend.logs.length + " 行"; tone: "info"; anchors.verticalCenter: parent.verticalCenter }
                    Item { width: 40; height: 1 }
                    AppButton { text: "清空"; icon: "⌫"; variant: "ghost"; compact: true; onClicked: backend.clearLogs() }
                    AppButton { text: "复制全部"; icon: "⧉"; variant: "ghost"; compact: true; onClicked: backend.copyAllLogs() }
                }

                ListView {
                    id: logList
                    width: parent.width
                    height: parent.height - 48
                    clip: true
                    model: backend.logs
                    spacing: 2
                    onCountChanged: Qt.callLater(function () { logList.positionViewAtEnd() })

                    delegate: Rectangle {
                        width: logList.width
                        height: 28
                        radius: 6
                        color: index % 2 === 0 ? Qt.rgba(1, 1, 1, 0.015) : "transparent"

                        Row {
                            anchors.verticalCenter: parent.verticalCenter
                            spacing: 10
                            Text {
                                width: 64
                                text: modelData.time
                                color: Theme.textFaint
                                font.family: Theme.monoFamily
                                font.pixelSize: Theme.fsTiny
                            }
                            Text {
                                width: 52
                                text: modelData.kind === "ok" ? "OK" : modelData.kind === "warn" ? "WARN" : modelData.kind === "err" ? "ERR" : "INFO"
                                color: modelData.kind === "ok" ? Theme.good : modelData.kind === "warn" ? Theme.warn : modelData.kind === "err" ? Theme.bad : Theme.accent
                                font.family: Theme.monoFamily
                                font.pixelSize: Theme.fsTiny
                                font.weight: Font.DemiBold
                            }
                            Text {
                                width: logList.width - 160
                                text: modelData.text
                                color: Theme.text
                                font.family: Theme.fontFamily
                                font.pixelSize: Theme.fsSmall
                                elide: Text.ElideRight
                            }
                        }
                    }
                }
            }
        }
    }
}
