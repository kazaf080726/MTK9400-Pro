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
                eyebrow: "TOOLBOX · 小工具与高级操作"
                title: "工具"
                subtitle: "擦除、重启、槽位、vbmeta、FRP、RPMB、Preloader、BL 锁、BROM、密钥、内存读写…… 每一个都标了风险。"
            }

            Flow {
                width: parent.width
                spacing: 12
                Repeater {
                    model: [
                        { t: "擦除分区", i: "⌫", d: "【实验性】e <分区> / es <分区> <扇区数>；这台 DA 的 erase 实测报 xread: Wrong length → 失败（DA 侧问题，不是封装问题）。", risk: "实验性", tone: "warn" },
                        { t: "恢复出厂设置", i: "↺", d: "【当前工具无法实现】清除数据（userdata + metadata）。这台 DA 的 erase 不支持 → 请用 Recovery：清除数据 → 格式化数据分区。", risk: "无法实现", tone: "warn" },
                        { t: "重启设备", i: "⟳", d: "重启到系统 / Recovery / Fastboot / BROM（crash）。拔线前先等日志跑完。", risk: "安全", tone: "good" },
                        { t: "A/B 槽位", i: "⇄", d: "查看当前槽位；改 misc 的 0x800 两个字节，设成 A 或 B。", risk: "写入", tone: "warn" },
                        { t: "vbmeta 修补", i: "◇", d: "da vbmeta <0-3>：处理 verified boot 校验（4 个档位）。", risk: "写入", tone: "warn" },
                        { t: "清除 FRP", i: "⊘", d: "【实验性】擦 frp 分区（e/es，这台 DA 实测报 xread: Wrong length）清 Google 账户锁（仅限自己的设备）。", risk: "实验性", tone: "warn" },
                        { t: "BL 解锁 / 上锁", i: "🔓", d: "da seccfg unlock / lock：直接改 seccfg。改错可能变砖。", risk: "危险", tone: "bad" },
                        { t: "RPMB 读 / 写 / 擦", i: "▣", d: "da rpmb r/w/e：安全存储分区，写坏了不可恢复。", risk: "危险", tone: "bad" },
                        { t: "Preloader 读 / 写 / 擦", i: "▤", d: "读取、写入或擦除 preloader。写错 preloader 直接变砖 —— 除非你能修回来。", risk: "危险", tone: "bad" },
                        { t: "导出 BROM", i: "⤓", d: "da dumpbrom：尝试把 BROM 读出来（多数新芯片读不到，会返回 b . 指令）。", risk: "安全", tone: "good" },
                        { t: "生成密钥", i: "🔑", d: "da generatekeys：生成一台机器唯一的密钥（会断开连接）。", risk: "写入", tone: "warn" },
                        { t: "自定义地址读写", i: "#", d: "ro / wo 0x偏移 0x长度 文件：绕过分区名直接按字节读写。", risk: "危险", tone: "bad" },
                        { t: "内存读写（da poke）", i: "◎", d: "在 DA 内存里读/写/跳转（READ-MEMORY / WRITE-MEMORY / EXECUTE-MEMORY）。", risk: "危险", tone: "bad" },
                        { t: "super 解包 / 打包", i: "□", d: "lpunpack / lpmake / lpdump / simg2img：拆 super、看元数据、重新打包、sparse→raw。", risk: "安全", tone: "good" }
                    ]
                    Card {
                        width: (body.width - 24) / 3
                        height: 116
                        hoverable: true

                        Column {
                            x: 16; y: 13
                            width: parent.width - 32
                            spacing: 4
                            Row {
                                spacing: 8
                                Text { text: modelData.i; color: Theme.accent; font.pixelSize: 15 }
                                Text { text: modelData.t; color: Theme.text; font.family: Theme.fontFamily; font.pixelSize: Theme.fsBody; font.weight: Font.DemiBold }
                                Item { width: 1; height: 1 }
                                Tag { text: modelData.risk; tone: modelData.tone; anchors.verticalCenter: parent.verticalCenter }
                            }
                            Text {
                                width: parent.width
                                text: modelData.d
                                color: Theme.textDim
                                font.family: Theme.fontFamily
                                font.pixelSize: Theme.fsTiny
                                lineHeight: 1.42
                                wrapMode: Text.WordWrap
                                maximumLineCount: 3
                                elide: Text.ElideRight
                            }
                        }
                        MouseArea {
                            anchors.fill: parent
                            hoverEnabled: true
                            cursorShape: Qt.PointingHandCursor
                            onClicked: {
                                if (modelData.t === "重启设备") backend.rebootDevice()
                                else backend.runTool(modelData.t)
                            }
                        }
                    }
                }
            }
        }
    }
}
