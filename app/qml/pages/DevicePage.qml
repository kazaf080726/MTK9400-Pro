import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "../theme"
import "../components"

Item {
    id: page

    Flickable {
        anchors.fill: parent
        contentWidth: width
        contentHeight: body.implicitHeight + 12
        clip: true
        boundsBehavior: Flickable.StopAtBounds

        Column {
            id: body
            width: parent.width - 8
            spacing: 16

            PageHeader {
                eyebrow: "DEVICE · 设备与分区表"
                title: "设备档案"
                subtitle: "读出来的芯片信息与分区表。分区表是后面所有操作的地基 —— 备份、刷入、GPT 校验都靠它。"
            }

            // 未连接的空状态
            Card {
                visible: backend.connState !== "connected"
                width: parent.width
                height: 260

                Column {
                    anchors.centerIn: parent
                    spacing: 14
                    Text {
                        anchors.horizontalCenter: parent.horizontalCenter
                        text: "◌"
                        color: Theme.textFaint
                        font.pixelSize: 44
                    }
                    Text {
                        anchors.horizontalCenter: parent.horizontalCenter
                        text: "还没有连接设备"
                        color: Theme.text
                        font.family: Theme.fontFamily
                        font.pixelSize: 18
                        font.weight: Font.DemiBold
                    }
                    Text {
                        anchors.horizontalCenter: parent.horizontalCenter
                        text: "先去「连接」页握手，然后这里会显示芯片信息和 97 个分区。"
                        color: Theme.textDim
                        font.family: Theme.fontFamily
                        font.pixelSize: Theme.fsBody
                    }
                    AppButton {
                        anchors.horizontalCenter: parent.horizontalCenter
                        text: "去连接设备"
                        icon: "◉"
                        onClicked: backend.goPage(0)
                    }
                }
            }

            // 已连接
            Column {
                visible: backend.connState === "connected"
                width: parent.width
                spacing: 16

                // 4 个统计卡
                Row {
                    width: parent.width
                    spacing: 14
                    Repeater {
                        model: [
                            { k: "芯片", v: backend.device.chip || "—", s: backend.device.name || "" },
                            { k: "分区数", v: String(backend.device.partitions || 0), s: "来自 printgpt" },
                            { k: "磁盘容量", v: backend.device.disk || "—", s: "扇区 " + (backend.device.sector || "—") },
                            { k: "入口", v: backend.device.mode || "—", s: "preloader " + (backend.device.preloader || "—") }
                        ]
                        Card {
                            width: (body.width - 42) / 4
                            height: 96
                            hoverable: true

                            Column {
                                x: 18; y: 16
                                spacing: 4
                                Text { text: modelData.k; color: Theme.textFaint; font.family: Theme.fontFamily; font.pixelSize: Theme.fsTiny }
                                Text { text: modelData.v; color: Theme.text; font.family: Theme.fontFamily; font.pixelSize: 22; font.weight: Font.Bold }
                                Text { text: modelData.s; color: Theme.textDim; font.family: Theme.fontFamily; font.pixelSize: Theme.fsTiny }
                            }
                        }
                    }
                }

                // 设备信息卡
                Card {
                    width: parent.width
                    height: infoFlow.implicitHeight + 44
                    tint: "#0F1B2E"

                    Column {
                        id: infoFlow
                        x: 22; y: 20
                        width: parent.width - 44
                        spacing: 12

                        Row {
                            spacing: 10
                            Text { text: "芯片信息"; color: Theme.text; font.family: Theme.fontFamily; font.pixelSize: Theme.fsHead; font.weight: Font.DemiBold }
                            Tag { text: backend.connState === "connected" ? "实时数据" : "未连接"; tone: backend.connState === "connected" ? "good" : "muted"; anchors.verticalCenter: parent.verticalCenter }
                        }

                        Flow {
                            width: parent.width
                            spacing: 10
                            Repeater {
                                model: [
                                    ["HW code", backend.device.hwcode || "—"],
                                    ["HW 版本", "0x0000"],
                                    ["SW 版本", "0x0000"],
                                    ["MEID", backend.device.meid || "—"],
                                    ["SOC ID", backend.device.socid || "—"],
                                    ["连接模式", backend.connMode],
                                    ["入口", backend.device.mode || "—"],
                                    ["认证", backend.connVia === "brom" ? "auth 已用" : "免 auth（DA1 HeapBait）"]
                                ]
                                Rectangle {
                                    width: 180; height: 56; radius: Theme.rSmall
                                    color: Theme.alpha(Theme.surfaceHi, 0.7)
                                    border.width: 1; border.color: Theme.stroke
                                    Column {
                                        x: 12; y: 9
                                        spacing: 2
                                        Text { text: modelData[0]; color: Theme.textFaint; font.family: Theme.fontFamily; font.pixelSize: Theme.fsTiny }
                                        Text { text: modelData[1]; color: Theme.text; font.family: Theme.fontFamily; font.pixelSize: Theme.fsSmall; font.weight: Font.DemiBold }
                                    }
                                }
                            }
                        }
                    }
                }

                // 分区表
                Card {
                    width: parent.width
                    height: 520

                    Column {
                        anchors.fill: parent
                        anchors.margins: 20
                        spacing: 12

                        Row {
                            width: parent.width
                            spacing: 10
                            Text { text: "分区表"; color: Theme.text; font.family: Theme.fontFamily; font.pixelSize: Theme.fsHead; font.weight: Font.DemiBold }
                            Tag { text: (backend.partitions || []).length + " 个分区"; tone: "info"; anchors.verticalCenter: parent.verticalCenter }

                            Item { width: parent.width - 300; height: 1 }
                            AppButton { text: "刷新"; icon: "↻"; variant: "ghost"; compact: true; onClicked: backend.refreshPartitions() }
                        }

                        // 搜索
                        Rectangle {
                            width: parent.width
                            height: 38
                            radius: Theme.rSmall
                            color: Theme.alpha(Theme.surfaceHi, 0.75)
                            border.width: 1
                            border.color: searchField.activeFocus ? Theme.accent : Theme.stroke
                            Behavior on border.color { ColorAnimation { duration: Theme.durFast } }

                            TextField {
                                id: searchField
                                anchors.fill: parent
                                anchors.leftMargin: 12
                                anchors.rightMargin: 12
                                placeholderText: "搜索分区名…（如 boot、nvram、super）"
                                placeholderTextColor: Theme.textFaint
                                color: Theme.text
                                font.family: Theme.fontFamily
                                font.pixelSize: Theme.fsSmall
                                background: Item {}
                                selectByMouse: true
                                onTextChanged: page.filter = text
                            }
                        }

                        // 表头
                        Row {
                            width: parent.width
                            spacing: 8
                            Text { width: 220; text: "分区名"; color: Theme.textFaint; font.family: Theme.fontFamily; font.pixelSize: Theme.fsTiny }
                            Text { width: 180; text: "起始偏移"; color: Theme.textFaint; font.family: Theme.fontFamily; font.pixelSize: Theme.fsTiny }
                            Text { width: 150; text: "大小"; color: Theme.textFaint; font.family: Theme.fontFamily; font.pixelSize: Theme.fsTiny }
                            Text { text: "风险"; color: Theme.textFaint; font.family: Theme.fontFamily; font.pixelSize: Theme.fsTiny }
                        }

                        ListView {
                            id: partList
                            width: parent.width
                            height: parent.height - 118
                            clip: true
                            model: (backend.partitions || []).filter(function (p) {
                                return page.filter.length === 0 || p.name.toLowerCase().indexOf(page.filter.toLowerCase()) >= 0
                            })
                            spacing: 2

                            delegate: Rectangle {
                                width: partList.width
                                height: 34
                                radius: 8
                                color: rowMa.containsMouse ? Qt.rgba(1, 1, 1, 0.045) : "transparent"
                                Behavior on color { ColorAnimation { duration: Theme.durFast } }

                                Row {
                                    anchors.verticalCenter: parent.verticalCenter
                                    spacing: 8
                                    Text { width: 220; text: modelData.name; color: Theme.text; font.family: Theme.monoFamily; font.pixelSize: Theme.fsSmall }
                                    Text { width: 180; text: modelData.offset; color: Theme.textDim; font.family: Theme.monoFamily; font.pixelSize: Theme.fsSmall }
                                    Text { width: 150; text: modelData.size; color: Theme.textDim; font.family: Theme.monoFamily; font.pixelSize: Theme.fsSmall }
                                    Tag { text: modelData.risk; tone: modelData.risk === "危险" ? "bad" : modelData.risk === "关键" ? "warn" : "muted" }
                                }
                                MouseArea {
                                    id: rowMa
                                    anchors.fill: parent
                                    hoverEnabled: true
                                }
                            }
                        }
                    }
                }
            }
        }
    }

    property string filter: ""
}
