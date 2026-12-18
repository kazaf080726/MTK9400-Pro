import QtQuick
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
                eyebrow: "SETTINGS · 设置"
                title: "设置"
                subtitle: "动效、路径、关于。想安静一点就把动画关掉。"
            }

            Card {
                width: parent.width
                height: lookCol.implicitHeight + 44

                Column {
                    id: lookCol
                    x: 22; y: 20
                    width: parent.width - 44
                    spacing: 14

                    Text { text: "外观与动效"; color: Theme.text; font.family: Theme.fontFamily; font.pixelSize: Theme.fsHead; font.weight: Font.DemiBold }

                    Row {
                        width: parent.width
                        spacing: 12
                        Column {
                            width: parent.width - 90
                            spacing: 2
                            Text { text: "减少动效"; color: Theme.text; font.family: Theme.fontFamily; font.pixelSize: Theme.fsBody }
                            Text { text: "关闭极光漂移、呼吸灯等持续动画；页面切换变直接。适合低配机 / 远程桌面。"; color: Theme.textDim; font.family: Theme.fontFamily; font.pixelSize: Theme.fsTiny }
                        }
                        Toggle {
                            checked: backend.reduceMotion
                            onToggled: function (on) { backend.setReduceMotion(on) }
                            anchors.verticalCenter: parent.verticalCenter
                        }
                    }

                    Rectangle { width: parent.width; height: 1; color: Theme.stroke }

                    Row {
                        width: parent.width
                        spacing: 12
                        Column {
                            width: parent.width - 90
                            spacing: 2
                            Text { text: "主题"; color: Theme.text; font.family: Theme.fontFamily; font.pixelSize: Theme.fsBody }
                            Text { text: "Aurora Dark（深蓝黑 + 极光青紫）— 目前只有这一套，先定版。"; color: Theme.textDim; font.family: Theme.fontFamily; font.pixelSize: Theme.fsTiny }
                        }
                        Tag { text: "Aurora"; tone: "info"; anchors.verticalCenter: parent.verticalCenter }
                    }
                }
            }

            Card {
                width: parent.width
                height: pathCol.implicitHeight + 44

                Column {
                    id: pathCol
                    x: 22; y: 20
                    width: parent.width - 44
                    spacing: 12

                    Text { text: "路径"; color: Theme.text; font.family: Theme.fontFamily; font.pixelSize: Theme.fsHead; font.weight: Font.DemiBold }

                    Repeater {
                        model: [
                            ["DA 文件", backend.daPath],
                            ["Auth 文件", backend.authPath]
                        ]
                        Row {
                            spacing: 12
                            Text { width: 80; text: modelData[0]; color: Theme.textDim; font.family: Theme.fontFamily; font.pixelSize: Theme.fsSmall }
                            Rectangle {
                                width: pathCol.width - 92; height: 34; radius: Theme.rSmall
                                color: Theme.alpha(Theme.surfaceHi, 0.7)
                                border.width: 1; border.color: Theme.stroke
                                Text {
                                    anchors.left: parent.left; anchors.leftMargin: 10
                                    anchors.right: parent.right; anchors.rightMargin: 10
                                    anchors.verticalCenter: parent.verticalCenter
                                    text: modelData[1]
                                    color: Theme.textDim; font.family: Theme.fontFamily; font.pixelSize: Theme.fsTiny
                                    elide: Text.ElideMiddle
                                }
                            }
                        }
                    }
                }
            }

            Card {
                width: parent.width
                height: aboutCol.implicitHeight + 44
                tint: "#0E1A2C"

                Column {
                    id: aboutCol
                    x: 22; y: 20
                    width: parent.width - 44
                    spacing: 8

                    Text { text: "关于"; color: Theme.text; font.family: Theme.fontFamily; font.pixelSize: Theme.fsHead; font.weight: Font.DemiBold }
                    Text { text: "MTK DeepLoader · 重构版 0.2.0"; color: Theme.accent; font.family: Theme.fontFamily; font.pixelSize: Theme.fsBody; font.weight: Font.DemiBold }
                    Text {
                        width: parent.width
                        text: "面向 MediaTek MT6991（天玑 9400 / 9400+）的 Windows 维护工具。UI：PySide6 + Qt Quick (QML)。引擎：Xyzstk/mtkclient（bkerler/mtkclient fork，含 DA1 HeapBait 免授权深刷，PR #414）。"
                        color: Theme.textDim; font.family: Theme.fontFamily; font.pixelSize: Theme.fsSmall
                        lineHeight: 1.5; wrapMode: Text.WordWrap
                    }
                    Text {
                        width: parent.width
                        text: "⚠ 非官方工具。刷机有风险；请只操作自己的设备；刷前先备份。"
                        color: Theme.warn; font.family: Theme.fontFamily; font.pixelSize: Theme.fsSmall
                    }
                }
            }
        }
    }
}
