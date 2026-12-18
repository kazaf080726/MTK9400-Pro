import QtQuick
import QtQuick.Layouts
import "../theme"
import "../components"

Item {
    id: page
    property int waitingSec: 0

    Timer {
        interval: 1000
        repeat: true
        running: backend.connState === "connecting"
        onTriggered: page.waitingSec += 1
        onRunningChanged: if (running) page.waitingSec = 0
    }

    function remainText() {
        var s = Math.max(0, 180 - page.waitingSec)
        var m = Math.floor(s / 60)
        var ss = s % 60
        return (m < 10 ? "0" + m : "" + m) + ":" + (ss < 10 ? "0" + ss : "" + ss)
    }

    function stageTitle() {
        var st = backend.connState
        if (st === "connected") return "已连接 · MT6991 · " + ((backend.device && backend.device.partitions) || 0) + " 个分区"
        if (st === "fastboot") return "⚡ 检测到 Fastboot 设备 —— 要不要重启进入 MTK 深刷模式？"
        if (st === "failed") {
            if ((backend.failMsg || "").indexOf("Fastboot") >= 0) return "握手无响应 —— 可能是 Fastboot 模式"
            return "连接失败 —— " + (backend.failMsg || "没拿到分区表")
        }
        if (st !== "connecting") return "待命中 —— 插上手机后会自动检测并连接"
        switch (backend.connStage) {
            case "waiting":   return "正在监听设备… 已等待 " + page.waitingSec + " 秒 · 剩余 " + page.remainText()
            case "handshake": return "已发现端口，正在握手…"
            case "chip":      return "已握手 · 正在确认芯片（HW code）…"
            case "da1":       return "正在载入 DA1（xflash stage 1）…"
            case "heapbait":  return "正在准备 DA2（DA1 HeapBait）…"
            case "da2":       return "正在载入 DA2 · " + backend.progress + "%"
            case "gpt":       return "正在读取分区表（printgpt）…"
            default:          return "正在连接… 已等待 " + page.waitingSec + " 秒"
        }
    }

    function stageSub() {
        var st = backend.connState
        if (st === "connected") return "只读握手与分区表读取完成，未写入任何数据。用时 " + page.waitingSec + " 秒。去「设备与分区表」页查看。"
        if (st === "fastboot") return "按提示操作：音量上+音量下+电源键，或 音量上+音量下。点确认后弹窗立刻消失，并快速监听 MTK 端口、自动握手。"
        if (st === "failed") {
            if ((backend.failMsg || "").indexOf("Fastboot") >= 0)
                return "已发现 0e8d:201c，但 12 秒内没等到 MTK 握手响应。0e8d:201c 在 Preloader 和 Fastboot 两种状态下都会出现（接口都是 FF/42/03），只能靠试握手区分。如果手机现在在 Fastboot / 开机状态：请完全关机 → 不按任何键 → 插 USB 数据线，再试一次。"
            return "① 确认手机有电并已完全关机 ② 重新插线时按住正确按键 ③ 看「日志」页末尾的真实错误。点下方按钮可立即重新监听。"
        }
        if (st !== "connecting") return "也可以点下面「连接设备」立刻开始监听 —— 会一直等到设备出现（最多 180 秒），期间随时可停。"
        switch (backend.connStage) {
            case "waiting":
                return backend.connVia === "brom"
                    ? "现在请：完全关机 → 按住音量键（部分机型需加按电源）→ 插线，出现端口后松手。COM 与 USB 每 0.25 秒同时检测。"
                    : "现在请：完全关机 → 不按任何键 → 插入 USB 数据线。COM 与 USB 每 0.25 秒同时检测…"
            case "handshake": return "端口已出现，引擎正在握手（通常 1–2 秒）。请勿拔线；若 10 秒没反应会重试。"
            case "chip":      return "握手成功，正在读 HW code / preloader 信息…"
            case "da1":       return "正在把 DA1 载入 SRAM… 请勿拔线。"
            case "heapbait":  return "DA1 已载入，正在用 DA1 HeapBait 准备 DA2（免授权阶段）…"
            case "da2":       return "正在上传 DA2（" + backend.progress + "%）… 请勿拔线。"
            case "gpt":       return "DA2 已启动，正在等待设备返回分区表…"
            default:          return "请保持手机连接…"
        }
    }

    readonly property var modeDesc: backend.connMode === "C17"
        ? "C17（ColorOS 17）preloader 禁用了 0xE1 GET_ME_ID —— 连接时直接跳过这一步，不发送该命令，避免卡死。"
        : "C16（ColorOS 16 及更早）：先尝试 0xE1 读取 MEID；读不到或超时，自动回退为跳过。"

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
                eyebrow: "STEP 01 · 先握手，再读表"
                title: "连接设备"
                subtitle: "选好 C16 / C17 → 端口 → 点「连接设备」。连接本身只握手、只读，不会改动设备里的任何数据。"
            }

            // ★ 状态总览：不管点按钮还是自动检测，用户都能一眼看到「正在干什么 / 在等什么」
            Rectangle {
                width: parent.width
                height: statusCol.implicitHeight + 30
                radius: Theme.rMed
                color: backend.connState === "connected" ? Theme.alpha(Theme.good, 0.12)
                     : backend.connState === "failed" ? Theme.alpha(Theme.bad, 0.10)
                     : backend.connState === "connecting" ? Theme.alpha(Theme.accent, 0.14)
                     : Theme.alpha(Theme.surfaceHi, 0.75)
                border.width: 1
                border.color: backend.connState === "connected" ? Theme.alpha(Theme.good, 0.35)
                            : backend.connState === "connecting" ? Theme.alpha(Theme.accent, 0.45)
                            : Theme.stroke

                Row {
                    id: statusCol
                    x: 20; y: 15
                    width: parent.width - 40
                    spacing: 12

                    Rectangle {
                        width: 12; height: 12; radius: 6
                        anchors.verticalCenter: stTextCol.verticalCenter
                        color: backend.connState === "connected" ? Theme.good
                             : backend.connState === "failed" ? Theme.bad
                             : backend.connState === "connecting" ? Theme.accent : Theme.textFaint
                        SequentialAnimation on opacity {
                            running: backend.connState === "connecting"
                            loops: Animation.Infinite
                            NumberAnimation { from: 1.0; to: 0.2; duration: 500 }
                            NumberAnimation { from: 0.2; to: 1.0; duration: 500 }
                        }
                    }

                    Column {
                        id: stTextCol
                        width: parent.width - 24
                        spacing: 3

                        Text {
                            text: page.stageTitle()
                            color: Theme.text
                            font.family: Theme.fontFamily
                            font.pixelSize: Theme.fsHead
                            font.weight: Font.DemiBold
                        }

                        Text {
                            width: parent.width
                            wrapMode: Text.WordWrap
                            lineHeight: 1.4
                            text: page.stageSub()
                            color: Theme.textDim
                            font.family: Theme.fontFamily
                            font.pixelSize: Theme.fsSmall
                        }
                    }
                }
            }

            Row {
                id: mainRow
                width: parent.width
                spacing: 18

                // ============ 左列：连接操作 ============
                Column {
                    id: leftCol
                    width: (parent.width - 18) * 0.62
                    spacing: 16

                    // ① preloader 代际
                    Card {
                        width: parent.width
                        height: modeCol.implicitHeight + 44

                        Column {
                            id: modeCol
                            x: 22; y: 20
                            width: parent.width - 44
                            spacing: 12

                            Row {
                                spacing: 10
                                Text {
                                    text: "① 选择 preloader 代际"
                                    color: Theme.text
                                    font.family: Theme.fontFamily
                                    font.pixelSize: Theme.fsHead
                                    font.weight: Font.DemiBold
                                }
                                Tag { text: "关键"; tone: "info"; anchors.verticalCenter: parent.verticalCenter }
                            }

                            Segmented {
                                width: parent.width
                                height: 48
                                options: [
                                    { value: "C16", label: "C16 · ColorOS 16" },
                                    { value: "C17", label: "C17 · ColorOS 17" }
                                ]
                                current: backend.connMode
                                onChanged: function (v) { backend.setConnMode(v) }
                            }

                            Text {
                                width: parent.width
                                text: page.modeDesc
                                color: Theme.textDim
                                font.family: Theme.fontFamily
                                font.pixelSize: Theme.fsSmall
                                lineHeight: 1.45
                                wrapMode: Text.WordWrap
                            }
                        }
                    }

                    // ② 连接设置
                    Card {
                        width: parent.width
                        height: connCol.implicitHeight + 44

                        Column {
                            id: connCol
                            x: 22; y: 20
                            width: parent.width - 44
                            spacing: 12

                            Text {
                                text: "② 连接设置"
                                color: Theme.text
                                font.family: Theme.fontFamily
                                font.pixelSize: Theme.fsHead
                                font.weight: Font.DemiBold
                            }

                            // 入口方式
                            Row {
                                spacing: 12
                                Text {
                                    width: 66; anchors.verticalCenter: parent.verticalCenter
                                    text: "入口"
                                    color: Theme.textDim; font.family: Theme.fontFamily; font.pixelSize: Theme.fsSmall
                                }
                                Segmented {
                                    width: 300
                                    height: 40
                                    options: [
                                        { value: "preloader", label: "Preloader（只要 DA）" },
                                        { value: "brom", label: "BROM（需要 auth）" }
                                    ]
                                    current: backend.connVia
                                    onChanged: function (v) { backend.setConnVia(v) }
                                }
                            }

                            // 端口
                            Row {
                                spacing: 12
                                Text {
                                    width: 66; anchors.verticalCenter: parent.verticalCenter
                                    text: "端口"
                                    color: Theme.textDim; font.family: Theme.fontFamily; font.pixelSize: Theme.fsSmall
                                }
                                Dropdown {
                                    width: 360
                                    options: backend.ports
                                    currentIndex: backend.portIndex
                                    onActivated: function (i) { backend.selectPort(i) }
                                }
                                AppButton {
                                    text: "刷新"
                                    icon: "↻"
                                    variant: "soft"
                                    compact: true
                                    onClicked: backend.refreshPorts()
                                    anchors.verticalCenter: parent.verticalCenter
                                }
                            }

                            // DA
                            Row {
                                spacing: 12
                                Text {
                                    width: 66; anchors.verticalCenter: parent.verticalCenter
                                    text: "DA 文件"
                                    color: Theme.textDim; font.family: Theme.fontFamily; font.pixelSize: Theme.fsSmall
                                }
                                Rectangle {
                                    width: 360; height: 40; radius: Theme.rSmall
                                    color: Theme.alpha(Theme.surfaceHi, 0.8)
                                    border.width: 1; border.color: Theme.stroke
                                    Text {
                                        anchors.left: parent.left; anchors.leftMargin: 12
                                        anchors.right: parent.right; anchors.rightMargin: 12
                                        anchors.verticalCenter: parent.verticalCenter
                                        text: backend.daPath
                                        color: Theme.textDim
                                        font.family: Theme.fontFamily
                                        font.pixelSize: Theme.fsTiny
                                        elide: Text.ElideMiddle
                                    }
                                }
                                AppButton { text: "选择"; variant: "soft"; compact: true; onClicked: backend.pickDA(); anchors.verticalCenter: parent.verticalCenter }
                            }

                            // auth
                            Row {
                                spacing: 12
                                Text {
                                    width: 66; anchors.verticalCenter: parent.verticalCenter
                                    text: "Auth 文件"
                                    color: backend.connVia === "brom" ? Theme.textDim : Theme.textFaint
                                    font.family: Theme.fontFamily; font.pixelSize: Theme.fsSmall
                                }
                                Rectangle {
                                    width: 360; height: 40; radius: Theme.rSmall
                                    color: Theme.alpha(Theme.surfaceHi, 0.8)
                                    border.width: 1; border.color: Theme.stroke
                                    opacity: backend.connVia === "brom" ? 1 : 0.45
                                    Text {
                                        anchors.left: parent.left; anchors.leftMargin: 12
                                        anchors.right: parent.right; anchors.rightMargin: 12
                                        anchors.verticalCenter: parent.verticalCenter
                                        text: backend.authPath
                                        color: Theme.textDim
                                        font.family: Theme.fontFamily
                                        font.pixelSize: Theme.fsTiny
                                        elide: Text.ElideMiddle
                                    }
                                }
                                AppButton { text: "选择"; variant: "soft"; compact: true; enabled: backend.connVia === "brom"; onClicked: backend.pickAuth(); anchors.verticalCenter: parent.verticalCenter }
                            }

                            Text {
                                text: backend.connVia === "brom"
                                    ? "BROM 模式：设备必须提供 auth 文件，否则会被 DAA/SLA 拦住。"
                                    : "Preloader 模式：只要 DA 文件；不需要 auth。"
                                color: Theme.textFaint
                                font.family: Theme.fontFamily
                                font.pixelSize: Theme.fsTiny
                            }
                        }
                    }

                    // ③ 动作
                    Row {
                        spacing: 14
                        AppButton {
                            text: backend.connState === "connected" ? "断开连接"
                                : backend.connState === "connecting" ? "■ 停止监听（" + page.waitingSec + "s）"
                                : backend.connState === "failed" ? "重新插线，再试一次"
                                : "⚡ 连接设备"
                            icon: backend.connState === "connected" ? "⏻" : "⚡"
                            variant: backend.connState === "connected" || backend.connState === "connecting" ? "soft" : "primary"
                            implicitWidth: 210
                            implicitHeight: 48
                            onClicked: backend.connectDevice()
                        }
                        AppButton {
                            text: "只读自检"
                            icon: "✓"
                            variant: "ghost"
                            implicitHeight: 48
                            onClicked: backend.selfTest()
                        }
                        Column {
                            anchors.verticalCenter: parent.verticalCenter
                            spacing: 2
                            Text { text: "当前：" + backend.connMode + " · " + (backend.connVia === "brom" ? "BROM" : "Preloader"); color: Theme.textDim; font.family: Theme.fontFamily; font.pixelSize: Theme.fsSmall }
                            Text { text: "连接不会写数据 · 可随时断开"; color: Theme.textFaint; font.family: Theme.fontFamily; font.pixelSize: Theme.fsTiny }
                        }
                    }

                    Text {
                        visible: backend.deviceDetected && backend.connState !== "connected"
                        text: backend.fastbootDetected
                              ? "⚡ " + backend.detectedText + " 是 Fastboot 模式 —— 不做 MTK 握手；请关机后重新进入 Preloader/BROM"
                              : "✦ 已发现端口：" + backend.detectedText + "  → 正在握手…"
                        color: backend.fastbootDetected ? Theme.warn : Theme.good
                        font.family: Theme.fontFamily
                        font.pixelSize: Theme.fsSmall
                    }

                    // ④ 步骤解析
                    Card {
                        width: parent.width
                        height: stepsCol.implicitHeight + 44
                        tint: "#0F1B2E"
                        tintAlpha: 0.8

                        Column {
                            id: stepsCol
                            x: 22; y: 20
                            width: parent.width - 44
                            spacing: 12

                            Row {
                                spacing: 10
                                Text {
                                    text: "连接步骤解析"
                                    color: Theme.text
                                    font.family: Theme.fontFamily
                                    font.pixelSize: Theme.fsHead
                                    font.weight: Font.DemiBold
                                }
                                Tag {
                                    text: backend.connState === "connecting" ? "进行中" : (backend.connState === "connected" ? "完成" : "预备")
                                    tone: backend.connState === "connected" ? "good" : (backend.connState === "connecting" ? "info" : "muted")
                                    anchors.verticalCenter: parent.verticalCenter
                                }
                            }
                            StepList {
                                width: parent.width
                                steps: backend.steps
                            }
                        }
                    }
                }

                // ============ 右列：解释 ============
                Column {
                    id: rightCol
                    width: parent.width - ((parent.width - 18) * 0.62) - 18
                    spacing: 16

                    Card {
                        width: parent.width
                        height: whyCol.implicitHeight + 40
                        tint: "#101B30"

                        Column {
                            id: whyCol
                            x: 20; y: 18
                            width: parent.width - 40
                            spacing: 10

                            Text {
                                text: "💡 C16 / C17 到底差什么？"
                                color: Theme.text
                                font.family: Theme.fontFamily
                                font.pixelSize: Theme.fsBody
                                font.weight: Font.DemiBold
                            }
                            Text {
                                width: parent.width
                                text: "新的 C17（以及部分 C16）preloader 把 0xE1（GET_ME_ID）这条命令禁用了。mtkclient 握手完默认会去读 MEID，就会一直等回复 —— 表现为「卡住不动」。"
                                color: Theme.textDim
                                font.family: Theme.fontFamily
                                font.pixelSize: Theme.fsSmall
                                lineHeight: 1.5
                                wrapMode: Text.WordWrap
                            }
                            Rectangle {
                                width: parent.width; height: 1; color: Theme.stroke
                            }
                            Row {
                                spacing: 8
                                Tag { text: "C16"; tone: "info" }
                                Text {
                                    width: whyCol.width - 70
                                    text: "先发 0xE1 试读 MEID；超时/失败就自动跳过。"
                                    color: Theme.textDim; font.family: Theme.fontFamily; font.pixelSize: Theme.fsSmall
                                    wrapMode: Text.WordWrap
                                }
                            }
                            Row {
                                spacing: 8
                                Tag { text: "C17"; tone: "warn" }
                                Text {
                                    width: whyCol.width - 70
                                    text: "根本不发 0xE1，直接跳过 MEID，hwparam 用空占位。"
                                    color: Theme.textDim; font.family: Theme.fontFamily; font.pixelSize: Theme.fsSmall
                                    wrapMode: Text.WordWrap
                                }
                            }
                        }
                    }

                    Card {
                        width: parent.width
                        height: tipsCol.implicitHeight + 40

                        Column {
                            id: tipsCol
                            x: 20; y: 18
                            width: parent.width - 40
                            spacing: 10

                            Text {
                                text: "🧭 小白提示"
                                color: Theme.text
                                font.family: Theme.fontFamily
                                font.pixelSize: Theme.fsBody
                                font.weight: Font.DemiBold
                            }
                            Repeater {
                                model: [
                                    "Preloader：完全关机 → 不按任何键 → 插 USB 数据线。",
                                    "BROM：需要 auth 文件；本工具已自带 OPLUS_mt6991.auth。",
                                    "Windows 上如果连不上：用 Zadig 把端口绑成 WinUSB。",
                                    "连接成功后先读分区表——这是只读的，不会改坏什么。"
                                ]
                                Row {
                                    spacing: 8
                                    Rectangle {
                                        y: 6
                                        width: 5; height: 5; radius: 2.5
                                        color: Theme.accent
                                    }
                                    Text {
                                        width: tipsCol.width - 16
                                        text: modelData
                                        color: Theme.textDim
                                        font.family: Theme.fontFamily
                                        font.pixelSize: Theme.fsSmall
                                        lineHeight: 1.45
                                        wrapMode: Text.WordWrap
                                    }
                                }
                            }
                        }
                    }

                    Card {
                        width: parent.width
                        height: nextCol.implicitHeight + 40
                        tint: "#0F1E2B"

                        Column {
                            id: nextCol
                            x: 20; y: 18
                            width: parent.width - 40
                            spacing: 8
                            Text {
                                text: "连接成功之后……"
                                color: Theme.text
                                font.family: Theme.fontFamily
                                font.pixelSize: Theme.fsBody
                                font.weight: Font.DemiBold
                            }
                            Text {
                                width: parent.width
                                text: "① 读分区表 → ② 先备份关键分区 → ③ 再刷入或深度刷机。\n右边的「功能大全」把全部功能都摊开写了：每个功能是什么、什么时候用、有哪几步、风险在哪。"
                                color: Theme.textDim
                                font.family: Theme.fontFamily
                                font.pixelSize: Theme.fsSmall
                                lineHeight: 1.5
                                wrapMode: Text.WordWrap
                            }
                        }
                    }
                }
            }
        }
    }
    // ===== Fastboot 弹窗：检测到 Fastboot（0e8d:201c）→ 问要不要重启进 MTK 深刷模式 =====
    Rectangle {
        visible: backend.connState === "fastboot"
        anchors.fill: parent
        color: "#C0000000"
        z: 500

        MouseArea { anchors.fill: parent }

        Rectangle {
            width: 560
            height: fbCol.implicitHeight + 48
            anchors.centerIn: parent
            radius: Theme.rLarge
            color: Theme.surface
            border.width: 1
            border.color: Theme.alpha(Theme.warn, 0.55)

            Column {
                id: fbCol
                x: 28; y: 24
                width: parent.width - 56
                spacing: 12

                Text { text: "⚡ 检测到 Fastboot 设备"; color: Theme.warn; font.family: Theme.fontFamily; font.pixelSize: Theme.fsTitle; font.weight: Font.Bold }
                Text { text: "序列号：" + backend.fastbootSerial; color: Theme.textDim; font.family: Theme.monoFamily; font.pixelSize: Theme.fsSmall }
                Text { text: "要不要重启进入 MTK 深刷模式？"; color: Theme.text; font.family: Theme.fontFamily; font.pixelSize: Theme.fsHead; font.weight: Font.DemiBold }
                Text {
                    width: parent.width
                    wrapMode: Text.WordWrap
                    lineHeight: 1.5
                    text: "请按：① 音量上 + 音量下 + 电源键   或   ② 音量上 + 音量下\n\n点「确认」后本弹窗立刻消失，工具会马上快速监听 MTK 端口并自动握手。"
                    color: Theme.textDim
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fsSmall
                }
                Row {
                    spacing: 12
                    AppButton { text: "确认 · 进入 MTK 深刷模式"; variant: "primary"; onClicked: backend.confirmFastboot() }
                    AppButton { text: "先不，留在 Fastboot"; variant: "ghost"; onClicked: backend.cancelFastboot() }
                }
            }
        }
    }
}
