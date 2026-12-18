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
                eyebrow: "FLASH · 只写你确认过的分区"
                title: "刷入分区"
                subtitle: "把镜像写进指定分区。写之前会校验大小、目标分区；写错了可能开不了机，先备份。"
            }

            // ═════════ 系统包完整刷写（救砖）═════════
            Card {
                width: parent.width
                height: sysPkgCol.implicitHeight + 40
                tint: "#131A2E"
                tintAlpha: 0.95
                border.color: Theme.alpha(Theme.accent, 0.55)

                Column {
                    id: sysPkgCol
                    x: 22; y: 18
                    width: parent.width - 44
                    spacing: 8
                    Row {
                        spacing: 10
                        Text { text: "🧯 系统包完整刷写（救砖）"; color: Theme.text; font.family: Theme.fontFamily; font.pixelSize: Theme.fsHead; font.weight: Font.DemiBold }
                        Tag { text: "一键全量"; tone: "good"; anchors.verticalCenter: parent.verticalCenter }
                        Tag { text: "救砖"; tone: "warn"; anchors.verticalCenter: parent.verticalCenter }
                    }
                    Text {
                        width: parent.width
                        text: "选官方系统包 images 目录（boot.img / init_boot.img / vbmeta.img / system.img / vendor.img …）：自动映射 —— A/B GPT 分区写双槽（boot_a+b、init_boot_a+b…），super 逻辑分区按 LP metadata 的 extent 直接写进 super（system_a、vendor_a…），跳过 preloader。刷错分区后用它一键救回。"
                        color: Theme.textDim; font.family: Theme.fontFamily; font.pixelSize: Theme.fsSmall
                        lineHeight: 1.5; wrapMode: Text.WordWrap
                    }
                    AppButton { text: "选择系统包 images 目录 → 完整刷写"; variant: "primary"; compact: true; onClicked: backend.flashSystemPackage() }
                }
            }

            Row {
                width: parent.width
                spacing: 14
                Repeater {
                    model: [
                        { t: "刷入所选分区", i: "⇧", d: "先选镜像文件（.img / .bin）→ 再选要刷入的分区 → 确认 → w 写入。", tag: "常用" },
                        { t: "按 Scatter 刷入", i: "▦", d: "按 scatter.txt 的地址与文件名批量写入，适合整包。", tag: "进阶" },
                        { t: "自定义地址写入", i: "#", d: "【实验性】绕过分区名，直接按字节偏移写（wo）。最容易写错，慎用。", tag: "实验性" }
                    ]
                    Card {
                        width: (body.width - 28) / 3
                        height: 176
                        hoverable: true

                        Column {
                            x: 20; y: 18
                            width: parent.width - 40
                            spacing: 8
                            Row {
                                spacing: 8
                                Text { text: modelData.i; color: Theme.accent; font.pixelSize: 20 }
                                Tag { text: modelData.tag; tone: modelData.tag === "危险" ? "bad" : (modelData.tag === "实验性" ? "warn" : (modelData.tag === "常用" ? "good" : "info")); anchors.verticalCenter: parent.verticalCenter }
                            }
                            Text { text: modelData.t; color: Theme.text; font.family: Theme.fontFamily; font.pixelSize: Theme.fsBody; font.weight: Font.DemiBold }
                            Text {
                                width: parent.width
                                text: modelData.d
                                color: Theme.textDim; font.family: Theme.fontFamily; font.pixelSize: Theme.fsSmall
                                lineHeight: 1.5; wrapMode: Text.WordWrap
                            }
                            Text { text: "点击进入 →"; color: Theme.accent; font.family: Theme.fontFamily; font.pixelSize: Theme.fsTiny }
                        }
                        MouseArea {
                            anchors.fill: parent
                            hoverEnabled: true
                            cursorShape: Qt.PointingHandCursor
                            onClicked: {
                                if (modelData.t === "刷入所选分区") backend.flashFromDir()
                                else if (modelData.t === "按 Scatter 刷入") backend.flashScatter()
                                else if (modelData.t === "自定义地址写入") backend.flashCustom()
                            }
                        }
                    }
                }
            }

            Card {
                width: parent.width
                height: fwCol.implicitHeight + 44

                Column {
                    id: fwCol
                    x: 22; y: 20
                    width: parent.width - 44
                    spacing: 12

                    Row {
                        spacing: 10
                        Text { text: "刷入的步骤解析"; color: Theme.text; font.family: Theme.fontFamily; font.pixelSize: Theme.fsHead; font.weight: Font.DemiBold }
                        Tag { text: "每一步都会在界面上显示"; tone: "info"; anchors.verticalCenter: parent.verticalCenter }
                    }
                    StepList {
                        width: parent.width
                        steps: [
                            { title: "① 选镜像", detail: "点「选择目录」或「选择文件」。普通分区要满足：文件名 = 分区名（如 boot_a.img → 分区 boot_a）。", state: "pending" },
                            { title: "② 预检：目标对不对", detail: "检查：分区在不在你的 GPT 里、镜像大小是否超过分区、是不是逻辑分区（逻辑分区不能直接写）。", state: "pending" },
                            { title: "③ 确认", detail: "弹窗里列出「要写的分区 → 镜像文件 → 大小」。选错就取消。关键/危险分区还要额外确认。", state: "pending" },
                            { title: "④ 写入", detail: "对每个分区发 w <分区名> <文件>。进度按步数走；某一步失败会立刻停下，不会继续写后面的。", state: "pending" },
                            { title: "⑤ 看结果", detail: "日志里没有 Failed 才算成功。写完最好重启设备，确认能开机。", state: "pending" }
                        ]
                    }
                }
            }
        }
    }
}
