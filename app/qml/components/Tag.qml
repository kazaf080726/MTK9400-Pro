import QtQuick
import "../theme"

// 小标签：safely / write / danger / info / good / warn / muted
Rectangle {
    id: root
    property string text: ""
    property string tone: "info"
    implicitWidth: label.implicitWidth + 18
    implicitHeight: 22
    radius: 11

    readonly property color toneColor: tone === "good" ? Theme.good
                                   : tone === "warn" ? Theme.warn
                                   : tone === "bad" || tone === "danger" ? Theme.bad
                                   : tone === "muted" ? Theme.textFaint
                                   : Theme.accent

    color: Theme.alpha(toneColor, 0.13)
    border.width: 1
    border.color: Theme.alpha(toneColor, 0.35)

    Text {
        id: label
        anchors.centerIn: parent
        text: root.text
        color: root.toneColor
        font.family: Theme.fontFamily
        font.pixelSize: Theme.fsTiny
        font.weight: Font.DemiBold
    }
}
