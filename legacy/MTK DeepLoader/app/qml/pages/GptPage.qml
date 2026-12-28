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
                eyebrow: "GPT · 分区表是地基"
                title: "GPT 分区表"
                subtitle: "GPT 记录「哪个分区在什么位置」。它是全仓库唯一会「写后读回校验」的流程 —— 最重要，也最不能出错。"
            }

            Row {
                width: parent.width
                spacing: 14
                Repeater {
                    model: [
                        { t: "备份 GPT", i: "⤓", d: "读主 GPT + 备 GPT 到 GPT_时间戳/（pgpt.bin、sgpt.bin、gpt.json，含 SHA256）。", tone: "good", btn: "开始备份" },
                        { t: "校验 GPT", i: "✓", d: "查保护 MBR、主备头、CRC32、分区重叠、容量/扇区。只读，随时可以点。", tone: "good", btn: "开始校验" },
                        { t: "恢复 GPT", i: "⤴", d: "选一个 GPT 备份 → 校验 → 对比容量/扇区/GUID → 写备 GPT → 写主 GPT → 读回再验。", tone: "warn", btn: "开始恢复" },
                        { t: "从 Scatter 重建 GPT（实验性）", i: "🛠", d: "【实验性】没备份时的最后手段：需要包含 pgpt/sgpt 的完整 scatter；用 EFI Basic Data + 随机 GUID。还没真机实测过写入。", tone: "warn", btn: "开始重建" }
                    ]
                    Card {
                        width: (body.width - 42) / 4
                        height: 200
                        hoverable: true
                        border.color: modelData.tone === "bad" ? Theme.alpha(Theme.bad, 0.45) : (modelData.tone === "warn" ? Theme.alpha(Theme.warn, 0.4) : Theme.stroke)

                        Column {
                            x: 16; y: 14
                            width: parent.width - 32
                            spacing: 6
                            Text { text: modelData.i; color: Theme.accent; font.pixelSize: 18 }
                            Text { text: modelData.t; color: Theme.text; font.family: Theme.fontFamily; font.pixelSize: Theme.fsBody; font.weight: Font.DemiBold }
                            Text { width: parent.width; text: modelData.d; color: Theme.textDim; font.family: Theme.fontFamily; font.pixelSize: Theme.fsTiny; lineHeight: 1.45; wrapMode: Text.WordWrap }
                            Item { width: 1; height: 2 }
                            AppButton {
                                text: modelData.btn
                                compact: true
                                variant: modelData.tone === "bad" ? "danger" : (modelData.tone === "warn" ? "soft" : "soft")
                                onClicked: {
                                    if (modelData.t === "备份 GPT") backend.gptBackup()
                                    else if (modelData.t === "校验 GPT") backend.gptVerify()
                                    else if (modelData.t === "恢复 GPT") backend.gptRestore()
                                    else if (modelData.t.indexOf("Scatter 重建") >= 0) backend.gptRebuild()
                                }
                            }
                        }
                    }
                }
            }

            Card {
                width: parent.width
                height: explCol.implicitHeight + 44

                Column {
                    id: explCol
                    x: 22; y: 20
                    width: parent.width - 44
                    spacing: 12

                    Text { text: "GPT 的四件事，各自在做什么？"; color: Theme.text; font.family: Theme.fontFamily; font.pixelSize: Theme.fsHead; font.weight: Font.DemiBold }

                    StepList {
                        width: parent.width
                        steps: [
                            { title: "GPT 是什么？", detail: "磁盘最开头的一小段「目录」：记着 97 个分区每个叫什么、从哪开始、多长、是什么类型。主 GPT 在开头，备份 GPT 在末尾。", state: "pending" },
                            { title: "备份 GPT = 把目录抄下来", detail: "读 0x0 开始的 0x10000 字节（主 GPT），再读磁盘末尾的 0x10000 字节（备 GPT）。存好 pgpt.bin / sgpt.bin / gpt.json。", state: "pending" },
                            { title: "恢复 GPT = 把抄下来的目录写回去", detail: "先校验备份是否完整，对比磁盘容量/扇区/GUID（对不上就拒绝），然后先写备 GPT、再写主 GPT，最后读回验证。", state: "pending" },
                            { title: "重建 GPT = 从 scatter 生成一个「差不多能用」的目录", detail: "只在没有 GPT 备份时用：需要完整 scatter（含 pgpt、sgpt）。生成的分区类型是 EFI Basic Data、GUID 是随机新生成的，不是原厂复制。", state: "pending" }
                        ]
                    }
                }
            }
        }
    }
}
