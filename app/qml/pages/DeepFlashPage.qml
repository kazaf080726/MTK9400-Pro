import QtQuick
import QtQuick.Layouts
import "../theme"
import "../components"

Item {
    id: page

    Flickable {
        id: flick
        anchors.fill: parent
        contentWidth: width
        contentHeight: body.implicitHeight + 12
        clip: true
        boundsBehavior: Flickable.StopAtBounds

        Column {
            id: body
            width: parent.width - 8
            spacing: 16

            PageHeader { id: hdr
                eyebrow: "DEEP FLASH · DA1 HeapBait · 免授权"
                title: "深度刷机"
                subtitle: "把一个完整固件（scatter 目录 / ZIP / OFP / payload）解析成一张清单，再按你选的模式和分区逐个写入。"
            }

            // 新方案说明
            Card {
                width: parent.width
                height: heroCol.implicitHeight + 44
                tint: "#0E1E33"
                tintAlpha: 0.9
                border.color: Theme.alpha(Theme.accent, 0.4)

                Column {
                    id: heroCol
                    x: 22; y: 20
                    width: parent.width - 44
                    spacing: 10
                    Row {
                        spacing: 10
                        Text { text: "⚡"; color: Theme.accent; font.pixelSize: 20 }
                        Text { text: "新底层：DA1 HeapBait（Xyzstk / PR #414）"; color: Theme.text; font.family: Theme.fontFamily; font.pixelSize: Theme.fsHead; font.weight: Font.DemiBold }
                        Tag { text: "免授权"; tone: "good"; anchors.verticalCenter: parent.verticalCenter }
                    }
                    Text {
                        width: parent.width
                        text: "用 2024-08 的旧 DA1（ARB 是假函数、没修 heapb8）在 DA1 里拿到内存读写，改掉 DA2 的 SLA / ARB / 安全策略，再启动改过的 DA2。preloader 模式只要 DA；BROM 模式还要 auth。"
                        color: Theme.textDim; font.family: Theme.fontFamily; font.pixelSize: Theme.fsSmall
                        lineHeight: 1.5; wrapMode: Text.WordWrap
                    }
                }
            }

            // 固件来源
            Row {
                width: parent.width
                spacing: 12
                Repeater {
                    model: [
                        { t: "Scatter 目录", d: "文件夹里有 scatter.txt + 一堆 .img/.bin", i: "▦" },
                        { t: "ZIP 固件包", d: "解压后找 scatter 或 payload.bin", i: "▣" },
                        { t: "OFP 固件", d: "OPPO/一加官方 .ofp，解密后提取", i: "◈" },
                        { t: "payload.bin", d: "OTA 里的 payload，按需解包", i: "◉" }
                    ]
                    Card {
                        width: (body.width - 36) / 4
                        height: 104
                        hoverable: true
                        Column {
                            x: 16; y: 14
                            width: parent.width - 32
                            spacing: 5
                            Text { text: modelData.i; color: Theme.accent; font.pixelSize: 16 }
                            Text { text: modelData.t; color: Theme.text; font.family: Theme.fontFamily; font.pixelSize: Theme.fsBody; font.weight: Font.DemiBold }
                            Text { text: modelData.d; width: parent.width; color: Theme.textDim; font.family: Theme.fontFamily; font.pixelSize: Theme.fsTiny; wrapMode: Text.WordWrap; lineHeight: 1.4 }
                        }
                    }
                }
            }

            // 三种模式
            Card {
                width: parent.width
                height: modeCol.implicitHeight + 44

                Column {
                    id: modeCol
                    x: 22; y: 20
                    width: parent.width - 44
                    spacing: 10

                    Text { text: "刷机模式（先选一个）"; color: Theme.text; font.family: Theme.fontFamily; font.pixelSize: Theme.fsHead; font.weight: Font.DemiBold }

                    Row {
                        width: parent.width
                        spacing: 12
                        Repeater {
                            model: [
                                { t: "系统修复", s: "repair", d: "只写系统相关分区；不碰 preloader、不动 nvram / nvdata。新手首选。", tone: "good" },
                                { t: "全量固件", s: "full", d: "写除 preloader 外的所有固件分区，刷完会清 userdata/metadata/cache。", tone: "warn" },
                                { t: "专家模式", s: "all", d: "连 preloader / 关键分区都能写。必须手动确认 + 自动备份。", tone: "bad" }
                            ]
                            Rectangle {
                                width: (parent.width - 24) / 3
                                height: 96
                                radius: Theme.rMed
                                color: Theme.alpha(Theme.surfaceHi, 0.55)
                                border.width: 1
                                border.color: modelData.tone === "bad" ? Theme.alpha(Theme.bad, 0.4) : (modelData.tone === "warn" ? Theme.alpha(Theme.warn, 0.35) : Theme.alpha(Theme.good, 0.35))
                                Column {
                                    x: 14; y: 12
                                    width: parent.width - 28
                                    spacing: 4
                                    Row {
                                        spacing: 8
                                        Text { text: modelData.t; color: Theme.text; font.family: Theme.fontFamily; font.pixelSize: Theme.fsBody; font.weight: Font.DemiBold }
                                        Tag { text: modelData.s; tone: modelData.tone === "bad" ? "bad" : (modelData.tone === "warn" ? "warn" : "good"); anchors.verticalCenter: parent.verticalCenter }
                                    }
                                    Text { width: parent.width; text: modelData.d; color: Theme.textDim; font.family: Theme.fontFamily; font.pixelSize: Theme.fsTiny; lineHeight: 1.45; wrapMode: Text.WordWrap }
                                }
                            }
                        }
                    }
                }
            }

            // 步骤
            Card {
                width: parent.width
                height: stepCol.implicitHeight + 44

                Column {
                    id: stepCol
                    x: 22; y: 20
                    width: parent.width - 44
                    spacing: 12

                    Text { text: "深度刷机的每一步，都在界面上告诉你"; color: Theme.text; font.family: Theme.fontFamily; font.pixelSize: Theme.fsHead; font.weight: Font.DemiBold }

                    StepList {
                        width: parent.width
                        steps: [
                            { title: "① 选择固件路径", detail: "目录 / ZIP / OFP / payload.bin 都可以。解析在后台线程跑，界面不会卡。", state: "pending" },
                            { title: "② 解析出分区清单", detail: "每个条目显示：镜像名、对应分区、大小、风险等级、是否默认勾选。", state: "pending" },
                            { title: "③ 预检", detail: "检查重复分区、镜像是否存在、sparse 是否展开、镜像是否大于分区、逻辑分区警告。", state: "pending" },
                            { title: "④ 安全门禁", detail: "GPT 镜像一律拒写；preloader / bootloader 需要「专家模式 + 自动备份 + GPT 可读 + 输入确认」；关键分区必须自动备份。", state: "pending" },
                            { title: "⑤ 自动备份", detail: "在写之前，把 critical + boot + 要写的危险分区先备份到 auto_backup_时间戳/。", state: "pending" },
                            { title: "⑥ 逐条写入", detail: "对每个勾选的分区发 w <分区名> <镜像>；全量模式会追加擦 userdata / metadata / cache。", state: "pending" },
                            { title: "⑦ 看结果", detail: "任何一条失败就停。全绿之后重启设备；第一次开机可能要 5~15 分钟。", state: "pending" }
                        ]
                    }
                }
            }
        }
    }
}
