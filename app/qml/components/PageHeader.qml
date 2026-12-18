import QtQuick
import "../theme"

Item {
    id: root
    property string eyebrow: ""
    property string title: ""
    property string subtitle: ""
    width: parent ? parent.width : 0
    implicitHeight: 76

    Column {
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.top: parent.top
        spacing: 6

        Text {
            visible: root.eyebrow.length > 0
            text: root.eyebrow
            color: Theme.accent
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fsTiny
            font.letterSpacing: 2
        }
        Text {
            text: root.title
            color: Theme.text
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fsDisplay
            font.weight: Font.Bold
        }
        Text {
            visible: root.subtitle.length > 0
            text: root.subtitle
            color: Theme.textDim
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fsBody
            wrapMode: Text.WordWrap
            width: parent.width
        }
    }
}
