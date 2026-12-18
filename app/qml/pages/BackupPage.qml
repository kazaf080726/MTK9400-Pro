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
                eyebrow: "SAFETY FIRST · 先备份，再动刀"
                title: "备份与恢复"
                subtitle: "备份是刷机的保险绳。先备份关键分区（IMEI/基带/安全状态），万一刷坏还能恢复。"
            }

            // 置顶提示
            Card {
                width: parent.width
                height: warnCol.implicitHeight + 44
                tint: "#2A1E12"
                tintAlpha: 0.85
                border.color: Theme.alpha(Theme.warn, 0.5)

                Column {
                    id: warnCol
                    x: 22; y: 20
                    width: parent.width - 44
                    spacing: 10

                    Row {
                        spacing: 10
                        Text { text: "⚠"; color: Theme.warn; font.pixelSize: 20 }
                        Text {
                            text: "刷机前，先做这一件事"
                            color: Theme.text
                            font.family: Theme.fontFamily
                            font.pixelSize: Theme.fsHead
                            font.weight: Font.DemiBold
                        }
                    }
                    Text {
                        width: parent.width
                        text: "至少备份：nvram · nvdata · persist · proinfo · seccfg · frp · misc，外加 boot 和 GPT。没有它们，刷坏了可能救不回 IMEI / 基带校准。"
                        color: Theme.textDim
                        font.family: Theme.fontFamily
                        font.pixelSize: Theme.fsSmall
                        lineHeight: 1.5
                        wrapMode: Text.WordWrap
                    }
                    Row {
                        spacing: 10
                        AppButton {
                            text: "一键备份关键分区"
                            icon: "⤓"
                            variant: "primary"
                            onClicked: {
                                backend.backupCritical()
                            }
                        }
                        AppButton {
                            text: "查看关键分区清单"
                            variant: "ghost"
                            onClicked: backend.goPage(6)
                        }
                    }
                }
            }

            // 备份保存位置（用户实时选择）
            Row {
                spacing: 10
                Text { text: "💾 保存位置"; color: Theme.textDim; font.family: Theme.fontFamily; font.pixelSize: Theme.fsSmall; anchors.verticalCenter: parent.verticalCenter }
                Rectangle {
                    width: 520; height: 36; radius: Theme.rSmall
                    color: Theme.alpha(Theme.surfaceHi, 0.8); border.width: 1; border.color: Theme.stroke
                    Text { anchors.left: parent.left; anchors.leftMargin: 10; anchors.right: parent.right; anchors.rightMargin: 10; anchors.verticalCenter: parent.verticalCenter; text: backend.backupRoot; color: Theme.textDim; font.family: Theme.monoFamily; font.pixelSize: Theme.fsTiny; elide: Text.ElideMiddle }
                }
                AppButton { text: "选择…"; variant: "soft"; compact: true; onClicked: backend.pickBackupDir(); anchors.verticalCenter: parent.verticalCenter }
                AppButton { text: "解析 super.bin…"; variant: "soft"; compact: true; onClicked: backend.analyzeSuper(); anchors.verticalCenter: parent.verticalCenter }
            }

            // super 内逻辑分区（LP metadata 解析结果）
            Column {
                visible: backend.superParts.length > 0
                width: parent.width
                spacing: 3
                Text { text: "🧩 super 内逻辑分区（" + backend.superParts.length + " 个）"; color: Theme.text; font.family: Theme.fontFamily; font.pixelSize: Theme.fsSmall; font.weight: Font.DemiBold }
                Repeater {
                    model: backend.superParts
                    Text { text: "  · " + modelData; color: Theme.textDim; font.family: Theme.monoFamily; font.pixelSize: Theme.fsTiny }
                }
            }

            // ★ 操作状态：进行中显示 当前第几个/什么分区/进度条/最近日志，不再是"闷声备份"
            Card {
                width: parent.width
                height: opStatusCol.implicitHeight + 36
                visible: backend.opBusy || backend.opTitle.length > 0
                tint: "#0F1B2E"
                tintAlpha: 0.9

                Column {
                    id: opStatusCol
                    x: 20; y: 16
                    width: parent.width - 40
                    spacing: 8

                    Row {
                        spacing: 10
                        Text { text: "▶ " + (backend.opTitle || "操作"); color: Theme.text; font.family: Theme.fontFamily; font.pixelSize: Theme.fsHead; font.weight: Font.DemiBold }
                        Tag { text: backend.opBusy ? "进行中" : "完成"; tone: backend.opBusy ? "info" : "good"; anchors.verticalCenter: parent.verticalCenter }
                    }
                    Text { text: backend.opDetail; color: Theme.accent; font.family: Theme.fontFamily; font.pixelSize: Theme.fsSmall }
                    Text { text: "总 " + backend.opPercent + "%   ·   当前分区 " + backend.opPartPercent + "%"; color: Theme.textDim; font.family: Theme.monoFamily; font.pixelSize: Theme.fsTiny }
                    Rectangle {
                        width: parent.width; height: 6; radius: 3
                        color: Theme.stroke
                        Rectangle { width: parent.width * Math.max(0, Math.min(1, backend.opPercent / 100)); height: parent.height; radius: 3; color: Theme.accent }
                    }
                    Rectangle {
                        width: parent.width; height: 6; radius: 3
                        color: Theme.stroke
                        Rectangle { width: parent.width * Math.max(0, Math.min(1, backend.opPartPercent / 100)); height: parent.height; radius: 3; color: Theme.good }
                    }
                    Text {
                        width: parent.width
                        text: "最近日志：" + (backend.logs.length > 0 ? backend.logs[backend.logs.length - 1].text : "—")
                        elide: Text.ElideRight
                        color: Theme.textDim
                        font.family: Theme.monoFamily
                        font.pixelSize: Theme.fsTiny
                    }
                    AppButton { text: "打开日志页 →"; variant: "ghost"; compact: true; onClicked: backend.goPage(7) }
                }
            }

            // 4 个操作
            Row {
                width: parent.width
                spacing: 14
                Repeater {
                    model: [
                        { t: "备份关键分区", i: "◈", one: "把上面清单里的分区逐个读出来，存成 .bin + manifest.json（含 SHA256）。", tone: "info" },
                        { t: "备份全部分区", i: "⤓", one: "整个盘都读一遍（含 super / userdata，很大，需要足够磁盘空间）。", tone: "info" },
                        { t: "恢复备份", i: "⤒", one: "先校验 SHA256，再按 manifest 里的 LBA / 分区名写回去。", tone: "warn" },
                        { t: "校验备份", i: "✓", one: "重新算每个文件的 SHA256，确认备份没损坏、没被动过。", tone: "good" }
                    ]
                    Card {
                        width: (body.width - 42) / 4
                        height: 158
                        hoverable: true

                        Column {
                            x: 18; y: 16
                            width: parent.width - 36
                            spacing: 6
                            Text { text: modelData.i; color: Theme.accent; font.pixelSize: 18 }
                            Text { text: modelData.t; color: Theme.text; font.family: Theme.fontFamily; font.pixelSize: Theme.fsBody; font.weight: Font.DemiBold }
                            Text {
                                width: parent.width
                                text: modelData.one
                                color: Theme.textDim
                                font.family: Theme.fontFamily
                                font.pixelSize: Theme.fsTiny
                                lineHeight: 1.45
                                wrapMode: Text.WordWrap
                            }
                        }
                        MouseArea {
                            anchors.fill: parent
                            hoverEnabled: true
                            cursorShape: Qt.PointingHandCursor
                            onClicked: {
                                if (modelData.t === "备份关键分区") backend.backupCritical()
                                else if (modelData.t === "备份全部分区") backend.backupAll()
                                else if (modelData.t === "恢复备份") backend.restoreBackup()
                                else if (modelData.t === "校验备份") backend.verifyBackup()
                            }
                        }
                        Row {
                            visible: modelData.t === "备份全部分区"
                            anchors.right: parent.right
                            anchors.rightMargin: 12
                            anchors.top: parent.top
                            anchors.topMargin: 10
                            spacing: 6

                            Text { text: "含 userdata"; color: Theme.textDim; font.family: Theme.fontFamily; font.pixelSize: Theme.fsTiny; anchors.verticalCenter: parent.verticalCenter }
                            Toggle {
                                checked: backend.backupUserdata
                                onToggled: function (v) { backend.setBackupUserdata(v) }
                            }
                        }
                    }
                }
            }

            // 步骤解析
            Card {
                width: parent.width
                height: stepCol.implicitHeight + 44

                Column {
                    id: stepCol
                    x: 22; y: 20
                    width: parent.width - 44
                    spacing: 12

                    Row {
                        spacing: 10
                        Text { text: "备份是怎么做的（4 步）"; color: Theme.text; font.family: Theme.fontFamily; font.pixelSize: Theme.fsHead; font.weight: Font.DemiBold }
                        Tag { text: "小白也能懂"; tone: "info"; anchors.verticalCenter: parent.verticalCenter }
                    }

                    StepList {
                        width: parent.width
                        steps: [
                            { title: "① 确认分区表", detail: "先读 GPT，确保知道每个分区叫什么、在磁盘的什么位置、有多大。没读分区表就不要开始备份。", state: "pending" },
                            { title: "② 选择要备份的分区", detail: "新手建议选「关键分区」（nvram、nvdata、persist…）；他们体积小，却是最宝贵的数据。", state: "pending" },
                            { title: "③ 逐个读出来", detail: "工具对每个分区发 r <分区名> <保存路径>，设备把数据传回，存成 .bin。进度会显示 3/8 这样的数字。", state: "pending" },
                            { title: "④ 生成 manifest 并校验", detail: "每个文件算 SHA256，记下起始 LBA / 大小 / 分组写进 manifest.json。以后恢复前会先核对它。", state: "pending" }
                        ]
                    }
                }
            }
        }
    }
}
