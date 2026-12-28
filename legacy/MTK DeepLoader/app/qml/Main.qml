import QtQuick
import QtQuick.Controls
import QtQuick.Effects
import QtQuick.Layouts
import "theme"
import "components"
import "pages"

ApplicationWindow {
    id: win
    width: 1380
    height: 880
    minimumWidth: 1180
    minimumHeight: 760
    visible: true
    color: Theme.bg0
    title: "MTK DeepLoader · MTK9400 Pro"

    property bool reduceMotion: backend.reduceMotion
    property var pages: ["pages/ConnectPage.qml", "pages/DevicePage.qml", "pages/BackupPage.qml",
                         "pages/FlashPage.qml", "pages/GptPage.qml",
                         "pages/ToolsPage.qml", "pages/CatalogPage.qml", "pages/LogPage.qml",
                         "pages/SettingsPage.qml"]
    property var navItems: [
        { icon: "◉", label: "连接" },
        { icon: "▤", label: "设备与分区表" },
        { icon: "⤓", label: "备份与恢复" },
        { icon: "⤒", label: "刷入分区" },
        { icon: "▦", label: "GPT 分区表" },
        { icon: "⚒", label: "工具" },
        { icon: "✦", label: "深度刷机 · 功能大全" },
        { icon: "≡", label: "日志" },
        { icon: "⚙", label: "设置" }
    ]

    // ======================= 背景 =======================
    Rectangle {
        anchors.fill: parent
        gradient: Gradient {
            GradientStop { position: 0.0; color: "#050811" }
            GradientStop { position: 0.55; color: "#081120" }
            GradientStop { position: 1.0; color: "#060B16" }
        }
    }
    // 极光 blob x2（缓慢漂移）
    Item {
        anchors.fill: parent
        clip: true
        Rectangle {
            id: blob1
            width: 700; height: 700; radius: width / 2
            color: "#1D4ED8"
            opacity: 0.20
            x: -260; y: -300
            layer.enabled: true
            layer.effect: MultiEffect { blurEnabled: true; blur: 1.0; blurMax: 160; saturation: 0.2 }
            SequentialAnimation on x {
                loops: Animation.Infinite; running: !win.reduceMotion
                NumberAnimation { from: -260; to: -120; duration: 16000; easing.type: Easing.InOutSine }
                NumberAnimation { from: -120; to: -260; duration: 16000; easing.type: Easing.InOutSine }
            }
            SequentialAnimation on y {
                loops: Animation.Infinite; running: !win.reduceMotion
                NumberAnimation { from: -300; to: -200; duration: 19000; easing.type: Easing.InOutSine }
                NumberAnimation { from: -200; to: -300; duration: 19000; easing.type: Easing.InOutSine }
            }
        }
        Rectangle {
            id: blob2
            width: 620; height: 620; radius: width / 2
            color: "#7C3AED"
            opacity: 0.16
            x: win.width - 380; y: win.height - 420
            layer.enabled: true
            layer.effect: MultiEffect { blurEnabled: true; blur: 1.0; blurMax: 160; saturation: 0.2 }
            SequentialAnimation on x {
                loops: Animation.Infinite; running: !win.reduceMotion
                NumberAnimation { from: win.width - 380; to: win.width - 520; duration: 21000; easing.type: Easing.InOutSine }
                NumberAnimation { from: win.width - 520; to: win.width - 380; duration: 21000; easing.type: Easing.InOutSine }
            }
            SequentialAnimation on y {
                loops: Animation.Infinite; running: !win.reduceMotion
                NumberAnimation { from: win.height - 420; to: win.height - 300; duration: 17000; easing.type: Easing.InOutSine }
                NumberAnimation { from: win.height - 300; to: win.height - 420; duration: 17000; easing.type: Easing.InOutSine }
            }
        }
        Rectangle {
            id: blob3
            width: 420; height: 420; radius: width / 2
            color: "#0EA5E9"
            opacity: 0.10
            x: win.width * 0.42; y: -180
            layer.enabled: true
            layer.effect: MultiEffect { blurEnabled: true; blur: 1.0; blurMax: 120 }
        }
    }

    // ======================= 左侧 =======================
    Item {
        id: sidebar
        x: 22; y: 22
        width: 236
        height: win.height - 44

        // Logo
        Item {
            id: brand
            width: parent.width
            height: 86

            Rectangle {
                id: logoBox
                x: 8; y: 8
                width: 46; height: 46
                radius: 14
                gradient: Gradient {
                    orientation: Gradient.Horizontal
                    GradientStop { position: 0; color: Theme.accent }
                    GradientStop { position: 1; color: Theme.accent2 }
                }
                Text {
                    anchors.centerIn: parent
                    text: "M"
                    color: "#07111D"
                    font.family: Theme.fontFamily
                    font.pixelSize: 24
                    font.weight: Font.Black
                }
                // 呼吸光晕
                Rectangle {
                    anchors.fill: parent
                    anchors.margins: -6
                    radius: 20
                    color: "transparent"
                    border.width: 2
                    border.color: Theme.alpha(Theme.accent, 0.35)
                    opacity: 0
                    SequentialAnimation on opacity {
                        loops: Animation.Infinite; running: !win.reduceMotion
                        NumberAnimation { from: 0.0; to: 0.55; duration: 1600; easing.type: Easing.InOutSine }
                        NumberAnimation { from: 0.55; to: 0.0; duration: 1600; easing.type: Easing.InOutSine }
                    }
                    SequentialAnimation on scale {
                        loops: Animation.Infinite; running: !win.reduceMotion
                        NumberAnimation { from: 0.95; to: 1.10; duration: 1600; easing.type: Easing.InOutSine }
                        NumberAnimation { from: 1.10; to: 0.95; duration: 1600; easing.type: Easing.InOutSine }
                    }
                }
            }
            Column {
                anchors.left: logoBox.right
                anchors.leftMargin: 14
                anchors.verticalCenter: logoBox.verticalCenter
                spacing: 2
                Text {
                    text: "DeepLoader"
                    color: Theme.text
                    font.family: Theme.fontFamily
                    font.pixelSize: 18
                    font.weight: Font.Bold
                }
                Text {
                    text: "MTK9400 Pro · 重构版"
                    color: Theme.textFaint
                    font.family: Theme.fontFamily
                    font.pixelSize: 11
                }
            }
        }

        // 导航
        SideNav {
            id: nav
            x: 4
            y: 96
            width: sidebar.width - 8
            items: win.navItems
            current: backend.page
            onActivated: function (i) { backend.goPage(i) }
        }

        // 底部状态
        Rectangle {
            id: statusCard
            anchors.left: parent.left
            anchors.right: parent.right
            anchors.bottom: parent.bottom
            anchors.leftMargin: 4
            anchors.rightMargin: 4
            height: 78
            radius: Theme.rMed
            color: Theme.alpha(Theme.surface, 0.6)
            border.width: 1
            border.color: Theme.stroke

            Rectangle {
                id: dot
                x: 14; y: 18
                width: 9; height: 9; radius: 4.5
                color: backend.connState === "connected" ? Theme.good
                     : backend.connState === "connecting" ? Theme.accent
                     : backend.connState === "failed" ? Theme.bad : Theme.textFaint
                Behavior on color { ColorAnimation { duration: Theme.durNormal } }

                SequentialAnimation on opacity {
                    loops: Animation.Infinite
                    running: backend.connState === "connecting" && !win.reduceMotion
                    NumberAnimation { from: 1; to: 0.25; duration: 520 }
                    NumberAnimation { from: 0.25; to: 1; duration: 520 }
                }
            }
            Column {
                anchors.left: dot.right
                anchors.leftMargin: 10
                anchors.right: parent.right
                anchors.rightMargin: 10
                anchors.top: parent.top
                anchors.topMargin: 12
                spacing: 3
                Text {
                    text: backend.connState === "connected" ? "已连接 · " + backend.deviceName
                        : backend.connState === "connecting" ? "正在连接…"
                        : backend.connState === "failed" ? "连接失败" : "未连接"
                    color: Theme.text
                    font.family: Theme.fontFamily
                    font.pixelSize: 12
                    font.weight: Font.DemiBold
                    elide: Text.ElideRight
                    width: parent.width
                }
                Text {
                    text: backend.connState === "connected" ? (backend.connMode + " · " + backend.portLabel) : "选择 C16 / C17 开始"
                    color: Theme.textFaint
                    font.family: Theme.fontFamily
                    font.pixelSize: 11
                    elide: Text.ElideRight
                    width: parent.width
                }
            }
        }
    }

    // ======================= 右侧内容 =======================
    Item {
        id: contentArea
        x: sidebar.x + sidebar.width + 14
        y: 22
        width: win.width - x - 22
        height: win.height - 44

        // 页面栈：淡入 + 平移，逐页切换
        Item {
            id: pageHost
            anchors.fill: parent
            property int current: backend.page
            Repeater {
                model: win.pages
                Loader {
                    id: pageLoader
                    anchors.fill: parent
                    source: modelData
                    active: true
                    property bool isCurrent: index === pageHost.current
                    opacity: isCurrent ? 1 : 0
                    visible: opacity > 0.01
                    enabled: isCurrent
                    x: isCurrent ? 0 : (index < pageHost.current ? -30 : 30)
                    Behavior on opacity { NumberAnimation { duration: win.reduceMotion ? 0 : Theme.durNormal; easing.type: Easing.OutCubic } }
                    Behavior on x { NumberAnimation { duration: win.reduceMotion ? 0 : 280; easing.type: Easing.OutCubic } }
                }
            }
        }
    }

    // ======================= Toast =======================
    Rectangle {
        id: toast
        z: 999
        width: toastText.implicitWidth + 56
        height: 44
        radius: 22
        anchors.horizontalCenter: parent.horizontalCenter
        y: win.height - 62
        color: "#0E1B2E"
        border.width: 1
        border.color: toastKind === "ok" ? Theme.alpha(Theme.good, 0.6)
                    : toastKind === "err" ? Theme.alpha(Theme.bad, 0.6) : Theme.alpha(Theme.accent, 0.6)
        opacity: 0
        visible: opacity > 0.01
        property string toastKind: "info"

        Text {
            id: toastText
            anchors.centerIn: parent
            color: Theme.text
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fsBody
            text: ""
        }

        function show(msg, kind) {
            toastKind = kind || "info"
            toastText.text = msg
            toastAnim.restart()
        }

        SequentialAnimation {
            id: toastAnim
            NumberAnimation { target: toast; property: "opacity"; to: 1; duration: 180; easing.type: Easing.OutCubic }
            NumberAnimation { target: toast; property: "y"; from: win.height - 58; to: win.height - 76; duration: 220; easing.type: Easing.OutBack; easing.overshoot: 1.6 }
            PauseAnimation { duration: 2200 }
            NumberAnimation { target: toast; property: "opacity"; to: 0; duration: 260; easing.type: Easing.InCubic }
            NumberAnimation { target: toast; property: "y"; to: win.height - 62; duration: 1 }
        }
    }

    // ======================= 连上并读到分区表后：立即弹窗选备份存放位置 =======================
    Rectangle {
        z: 930
        visible: backend.pathPrompt
        anchors.fill: parent
        color: "#C0000000"

        MouseArea { anchors.fill: parent }

        Rectangle {
            width: 560
            height: pathCol.implicitHeight + 48
            anchors.centerIn: parent
            radius: Theme.rLarge
            color: Theme.surface
            border.width: 1
            border.color: Theme.alpha(Theme.accent, 0.55)

            Column {
                id: pathCol
                x: 28; y: 24
                width: parent.width - 56
                spacing: 12

                Text { text: "📁 请选择备份存放位置"; color: Theme.text; font.family: Theme.fontFamily; font.pixelSize: Theme.fsTitle; font.weight: Font.Bold }
                Text { width: parent.width; wrapMode: Text.WordWrap; text: "已连接并读到分区表。开始备份前请确认文件保存到哪里（之后「一键备份关键分区」会存到这个目录）。"; color: Theme.textDim; font.family: Theme.fontFamily; font.pixelSize: Theme.fsSmall }
                Rectangle {
                    width: parent.width; height: 42; radius: Theme.rSmall
                    color: Theme.alpha(Theme.surfaceHi, 0.9); border.width: 1; border.color: Theme.stroke
                    Text { anchors.left: parent.left; anchors.leftMargin: 12; anchors.right: parent.right; anchors.rightMargin: 12; anchors.verticalCenter: parent.verticalCenter; text: backend.backupRoot; color: Theme.text; font.family: Theme.monoFamily; font.pixelSize: Theme.fsSmall; elide: Text.ElideMiddle }
                }
                Row {
                    spacing: 12
                    AppButton { text: "选择文件夹…"; variant: "soft"; onClicked: backend.pickBackupDir() }
                    AppButton { text: "确认，用这个位置"; variant: "primary"; onClicked: backend.confirmBackupDir() }
                    AppButton { text: "稍后再说"; variant: "ghost"; onClicked: backend.dismissPathPrompt() }
                }
            }
        }
    }

    // ======================= 未连接锁：除「重启设备」外全锁 =======================
    Rectangle {
        z: 900
        visible: backend.connState !== "connected" && backend.connState !== "fastboot"
              && backend.connState !== "connecting" && backend.page !== 0
        anchors.fill: contentArea
        radius: Theme.rLarge
        color: "#E6070C18"

        Column {
            anchors.centerIn: parent
            width: 520
            spacing: 14

            Text { anchors.horizontalCenter: parent.horizontalCenter; text: "🔒 设备未连接 —— 功能已锁定"; color: Theme.text; font.family: Theme.fontFamily; font.pixelSize: Theme.fsTitle; font.weight: Font.Bold }
            Text { width: parent.width; horizontalAlignment: Text.AlignHCenter; wrapMode: Text.WordWrap; text: "请先到「连接」页连接设备。未连接时只有「重启设备」可用。"; color: Theme.textDim; font.family: Theme.fontFamily; font.pixelSize: Theme.fsSmall }
            Row {
                anchors.horizontalCenter: parent.horizontalCenter
                spacing: 12
                AppButton { text: "去连接页"; variant: "primary"; onClicked: backend.goPage(0) }
                AppButton { text: "⟳ 重启设备"; variant: "soft"; onClicked: backend.rebootDevice() }
            }
        }
    }

    // ======================= 操作日志弹窗（实时滚动 + 实时分析） =======================
    Rectangle {
        z: 950
        visible: backend.opTitle.length > 0
        width: 640
        height: 400
        radius: Theme.rMed
        color: "#0B1424"
        border.width: 1
        border.color: Theme.alpha(Theme.accent, 0.55)
        anchors.right: parent.right
        anchors.bottom: parent.bottom
        anchors.rightMargin: 22
        anchors.bottomMargin: 22

        Column {
            anchors.fill: parent
            anchors.margins: 14
            spacing: 8

            Row {
                width: parent.width
                spacing: 10
                Text { text: "▶ " + backend.opTitle; color: Theme.text; font.family: Theme.fontFamily; font.pixelSize: Theme.fsHead; font.weight: Font.DemiBold }
                Tag { text: backend.opBusy ? "进行中" : "完成"; tone: backend.opBusy ? "info" : "good"; anchors.verticalCenter: parent.verticalCenter }
                Item { width: Math.max(0, parent.width - 430); height: 1 }
                AppButton { text: "■ 停止"; variant: "danger"; compact: true; visible: backend.opBusy; onClicked: backend.cancelOp() }
                AppButton { text: "收起"; variant: "ghost"; compact: true; enabled: !backend.opBusy; onClicked: backend.dismissOp() }
                AppButton { text: "完整日志 →"; variant: "ghost"; compact: true; onClicked: backend.goPage(7) }
            }

            Text { text: backend.opDetail; color: Theme.accent; font.family: Theme.monoFamily; font.pixelSize: Theme.fsSmall }

            Row {
                width: parent.width
                spacing: 8
                Text { text: "总进度"; color: Theme.textDim; font.family: Theme.fontFamily; font.pixelSize: Theme.fsTiny; width: 46; anchors.verticalCenter: parent.verticalCenter }
                Rectangle {
                    width: parent.width - 110; height: 8; radius: 4; color: Theme.stroke
                    Rectangle { width: parent.width * Math.max(0, Math.min(1, backend.opPercent / 100)); height: parent.height; radius: 4; color: Theme.accent }
                }
                Text { text: backend.opPercent + "%"; color: Theme.text; font.family: Theme.monoFamily; font.pixelSize: Theme.fsTiny; anchors.verticalCenter: parent.verticalCenter }
            }
            Row {
                width: parent.width
                spacing: 8
                Text { text: "当前分区"; color: Theme.textDim; font.family: Theme.fontFamily; font.pixelSize: Theme.fsTiny; width: 46; anchors.verticalCenter: parent.verticalCenter }
                Rectangle {
                    width: parent.width - 110; height: 8; radius: 4; color: Theme.stroke
                    Rectangle { width: parent.width * Math.max(0, Math.min(1, backend.opPartPercent / 100)); height: parent.height; radius: 4; color: Theme.good }
                }
                Text { text: backend.opPartPercent + "%"; color: Theme.text; font.family: Theme.monoFamily; font.pixelSize: Theme.fsTiny; anchors.verticalCenter: parent.verticalCenter }
            }

            ListView {
                id: opLogList
                width: parent.width
                height: 230
                clip: true
                model: backend.logs
                spacing: 2
                onCountChanged: Qt.callLater(function () { opLogList.positionViewAtEnd() })
                delegate: Text {
                    width: opLogList.width
                    text: (modelData.kind === "ok" ? "✓ " : modelData.kind === "err" ? "✗ " : modelData.kind === "warn" ? "! " : "· ") + modelData.text
                    color: modelData.kind === "ok" ? Theme.good : modelData.kind === "err" ? Theme.bad : modelData.kind === "warn" ? Theme.warn : Theme.textDim
                    font.family: Theme.monoFamily
                    font.pixelSize: Theme.fsTiny
                    elide: Text.ElideRight
                }
            }
        }
    }

    Connections {
        target: backend
        function onToast(msg, kind) { toast.show(msg, kind) }
    }

    // 首屏入场
    opacity: 0
    NumberAnimation on opacity { from: 0; to: 1; duration: 420; easing.type: Easing.OutCubic }

    Component.onCompleted: {
        if (typeof backend.startup === "function") backend.startup()
    }
}
