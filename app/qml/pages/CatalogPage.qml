import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "../theme"
import "../components"

Item {
    id: page
    property string searchText: ""
    property string catFilter: "all"
    property var filtered: []
    property var detail: null

    readonly property var allFeatures: backend.catalogData.features
    readonly property var categories: backend.catalogData.categories
    readonly property var chipModel: [{ id: "all", label: "全部" }].concat(backend.catalogData.categories)

    function recompute() {
        var q = page.searchText.trim().toLowerCase()
        var out = []
        for (var i = 0; i < page.allFeatures.length; i++) {
            var f = page.allFeatures[i]
            if (page.catFilter !== "all" && f.cat !== page.catFilter) continue
            if (q.length > 0) {
                var hay = (f.title + " " + f.one + " " + f.what + " " + f.tag + " " + f.cat).toLowerCase()
                if (hay.indexOf(q) < 0) continue
            }
            out.push(f)
        }
        page.filtered = out
    }

    function selectFeature(f) {
        page.detail = f
    }

    Component.onCompleted: {
        recompute()
        if (page.allFeatures.length > 0) page.detail = page.allFeatures[0]
    }
    onSearchTextChanged: recompute()
    onCatFilterChanged: recompute()

    Column {
        anchors.fill: parent
        spacing: 12

        PageHeader {
            eyebrow: "DEEP FLASH & FEATURE BOOK · 深度刷机 + 全部功能都在这一页"
            title: "深度刷机 · 功能大全"
            subtitle: "深度刷机怎么工作（DA1 HeapBait / 固件来源 / 三种模式）+ 共 " + allFeatures.length + " 个功能的「是什么 / 什么时候用 / 注意什么 / 每一步在干嘛」。左边搜，右边读。"
        }

        Row {
            width: parent.width
            height: parent.height - 100
            spacing: 16

            // ============ 左：搜索 + 分类 + 列表 ============
            Column {
                width: (parent.width - 16) * 0.44
                height: parent.height
                spacing: 10

                Rectangle {
                    width: parent.width
                    height: 40
                    radius: Theme.rMed
                    color: Theme.alpha(Theme.surfaceHi, 0.8)
                    border.width: 1
                    border.color: searchField.activeFocus ? Theme.accent : Theme.stroke
                    Behavior on border.color { ColorAnimation { duration: Theme.durFast } }

                    Text { anchors.left: parent.left; anchors.leftMargin: 12; anchors.verticalCenter: parent.verticalCenter; text: "⌕"; color: Theme.textFaint; font.pixelSize: 15 }
                    TextField {
                        id: searchField
                        anchors.left: parent.left; anchors.leftMargin: 32
                        anchors.right: parent.right; anchors.rightMargin: 12
                        anchors.verticalCenter: parent.verticalCenter
                        placeholderText: "搜功能：备份、GPT、擦除、C17…"
                        placeholderTextColor: Theme.textFaint
                        color: Theme.text
                        font.family: Theme.fontFamily
                        font.pixelSize: Theme.fsSmall
                        background: Item {}
                        selectByMouse: true
                        onTextChanged: page.searchText = text
                    }
                }

                Flow {
                    width: parent.width
                    spacing: 6
                    Repeater {
                        model: page.chipModel
                        Rectangle {
                            height: 26
                            width: chipText.implicitWidth + 18
                            radius: 13
                            color: page.catFilter === modelData.id ? Theme.alpha(Theme.accent, 0.22) : Theme.alpha(Theme.surface, 0.7)
                            border.width: 1
                            border.color: page.catFilter === modelData.id ? Theme.alpha(Theme.accent, 0.6) : Theme.stroke
                            Behavior on color { ColorAnimation { duration: Theme.durFast } }
                            Text {
                                id: chipText
                                anchors.centerIn: parent
                                text: modelData.label
                                color: page.catFilter === modelData.id ? Theme.text : Theme.textDim
                                font.family: Theme.fontFamily
                                font.pixelSize: Theme.fsTiny
                            }
                            MouseArea {
                                anchors.fill: parent
                                cursorShape: Qt.PointingHandCursor
                                onClicked: page.catFilter = modelData.id
                            }
                        }
                    }
                }

                Text {
                    text: "共 " + page.filtered.length + " 个功能"
                    color: Theme.textFaint
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fsTiny
                }

                ListView {
                    width: parent.width
                    height: parent.height - 92
                    clip: true
                    model: page.filtered
                    spacing: 6

                    delegate: Rectangle {
                        width: ListView.view.width
                        height: 74
                        radius: Theme.rMed
                        color: page.detail && page.detail.id === modelData.id ? Theme.alpha(Theme.accent, 0.12)
                             : (fma.containsMouse ? Theme.alpha(Theme.surfaceHi, 0.7) : Theme.alpha(Theme.surface, 0.55))
                        border.width: 1
                        border.color: page.detail && page.detail.id === modelData.id ? Theme.alpha(Theme.accent, 0.55) : Theme.stroke
                        Behavior on color { ColorAnimation { duration: Theme.durFast } }

                        Column {
                            x: 14; y: 10
                            width: parent.width - 28
                            spacing: 3
                            Row {
                                spacing: 8
                                Text {
                                    text: modelData.title
                                    color: Theme.text
                                    font.family: Theme.fontFamily
                                    font.pixelSize: Theme.fsSmall
                                    font.weight: Font.DemiBold
                                }
                                Tag {
                                    text: modelData.tag
                                    tone: modelData.tone === "danger" ? "bad" : (modelData.tone === "write" ? "warn" : "good")
                                    anchors.verticalCenter: parent.verticalCenter
                                }
                            }
                            Text {
                                width: parent.width
                                text: modelData.one
                                color: Theme.textDim
                                font.family: Theme.fontFamily
                                font.pixelSize: Theme.fsTiny
                                wrapMode: Text.Wrap
                                maximumLineCount: 2
                                elide: Text.ElideRight
                            }
                        }
                        MouseArea {
                            id: fma
                            anchors.fill: parent
                            hoverEnabled: true
                            cursorShape: Qt.PointingHandCursor
                            onClicked: page.selectFeature(modelData)
                        }
                    }
                }
            }

            // ============ 右：详情 ============
            Card {
                width: parent.width - ((parent.width - 16) * 0.44) - 16
                height: parent.height
                tint: "#0F1A2D"
                tintAlpha: 0.82

                // 空状态
                Column {
                    visible: page.detail === null
                    anchors.centerIn: parent
                    spacing: 10
                    Text { anchors.horizontalCenter: parent.horizontalCenter; text: "☞"; color: Theme.textFaint; font.pixelSize: 32 }
                    Text { anchors.horizontalCenter: parent.horizontalCenter; text: "左边选一个功能"; color: Theme.textDim; font.family: Theme.fontFamily; font.pixelSize: Theme.fsBody }
                }

                Flickable {
                    visible: page.detail !== null
                    anchors.fill: parent
                    anchors.margins: 22
                    contentWidth: width
                    contentHeight: detailCol.implicitHeight
                    clip: true
                    boundsBehavior: Flickable.StopAtBounds

                    Column {
                        id: detailCol
                        width: parent.width
                        spacing: 12

                        Row {
                            spacing: 10
                            Text {
                                text: page.detail ? page.detail.title : ""
                                color: Theme.text
                                font.family: Theme.fontFamily
                                font.pixelSize: Theme.fsTitle
                                font.weight: Font.Bold
                            }
                            Tag {
                                text: page.detail ? page.detail.tag : ""
                                tone: page.detail ? (page.detail.tone === "danger" ? "bad" : (page.detail.tone === "write" ? "warn" : "good")) : "info"
                                anchors.verticalCenter: parent.verticalCenter
                            }
                            Tag {
                                text: page.detail ? (page.detail.cat) : ""
                                tone: "muted"
                                anchors.verticalCenter: parent.verticalCenter
                            }
                        }

                        Text {
                            width: parent.width
                            text: page.detail ? page.detail.one : ""
                            color: Theme.accent
                            font.family: Theme.fontFamily
                            font.pixelSize: Theme.fsBody
                            font.weight: Font.DemiBold
                            wrapMode: Text.WordWrap
                            lineHeight: 1.5
                        }

                        Rectangle { width: parent.width; height: 1; color: Theme.stroke }

                        // 是什么
                        Text { text: "是什么"; color: Theme.textFaint; font.family: Theme.fontFamily; font.pixelSize: Theme.fsTiny; font.letterSpacing: 1.5 }
                        Text {
                            width: parent.width
                            text: page.detail ? page.detail.what : ""
                            color: Theme.text
                            font.family: Theme.fontFamily
                            font.pixelSize: Theme.fsSmall
                            lineHeight: 1.55
                            wrapMode: Text.WordWrap
                        }

                        // 什么时候用
                        Text { text: "什么时候用"; color: Theme.textFaint; font.family: Theme.fontFamily; font.pixelSize: Theme.fsTiny; font.letterSpacing: 1.5 }
                        Text {
                            width: parent.width
                            text: page.detail ? page.detail.when : ""
                            color: Theme.text
                            font.family: Theme.fontFamily
                            font.pixelSize: Theme.fsSmall
                            lineHeight: 1.55
                            wrapMode: Text.WordWrap
                        }

                        // 注意
                        Rectangle {
                            width: parent.width
                            height: riskCol.implicitHeight + 20
                            radius: Theme.rSmall
                            color: Theme.alpha(Theme.warn, 0.08)
                            border.width: 1
                            border.color: Theme.alpha(Theme.warn, 0.28)

                            Column {
                                id: riskCol
                                x: 12; y: 10
                                width: parent.width - 24
                                spacing: 3
                                Text { text: "⚠ 要注意"; color: Theme.warn; font.family: Theme.fontFamily; font.pixelSize: Theme.fsTiny; font.weight: Font.DemiBold }
                                Text {
                                    width: parent.width
                                    text: page.detail ? page.detail.risk : ""
                                    color: Theme.textDim
                                    font.family: Theme.fontFamily
                                    font.pixelSize: Theme.fsSmall
                                    lineHeight: 1.5
                                    wrapMode: Text.WordWrap
                                }
                            }
                        }

                        Rectangle { width: parent.width; height: 1; color: Theme.stroke }

                        Text { text: "每一步在做什么（" + (page.detail ? page.detail.steps.length : 0) + " 步）"; color: Theme.text; font.family: Theme.fontFamily; font.pixelSize: Theme.fsHead; font.weight: Font.DemiBold }

                        StepList {
                            width: parent.width
                            steps: page.detail ? page.detail.steps.map(function (s) {
                                return { title: s.title, detail: s.detail, state: "pending" }
                            }) : []
                        }
                    }
                }
            }
        }
    }
}
