import QtQuick
import qs.Commons
import qs.Commons as Commons
import qs.Ui
import "Format.js" as Format

BarWidget {
  id: root
  moduleName: "aevv.cloudflare-spend"

  readonly property var service: bar && bar.shell ? bar.shell.firstPartyServiceFor("aevv.cloudflare-spend") : null
  readonly property string status: service ? service.status : "loading"
  readonly property var report: service ? service.report : null
  readonly property bool signedOut: status === "signed-out"
  readonly property bool alerting: signedOut || (report !== null && report.alerts.length > 0)
  // Requests per hour as shares of the busiest hour. Scaled together with the list,
  // since a separate maximum can still be stale when the Repeater makes its bars.
  readonly property var spark: {
    var hours = report ? report.hours.slice(-12) : [], max = 1
    for (var i = 0; i < hours.length; i++) max = Math.max(max, hours[i].requests)
    return hours.map(function(h) { return h.requests / max })
  }

  readonly property string amount: signedOut ? "sign in"
    : (report ? Format.barAmount(report) : (status === "loading" ? "…" : "–"))

  function injectPanel() {
    var target = panelLoader.item
    if (!target) return
    target.bar = root.bar
    target.settings = root.settings
    target.anchorItem = button
    target.hostWidget = root
    target.service = root.service
  }

  // Shape contract for the bar's popout routing: open/close/opened on the root.
  readonly property bool opened: panelLoader.item ? panelLoader.item.opened === true : false
  function open() { if (panelLoader.item) panelLoader.item.openFromHotkey() }
  function close() { if (panelLoader.item) panelLoader.item.close() }
  function togglePanel() { if (panelLoader.item) panelLoader.item.toggle() }
  readonly property bool popoutSwitchClosing: panelLoader.item ? panelLoader.item.popoutSwitchClosing === true : false
  function closeForPopoutSwitch() { if (panelLoader.item) panelLoader.item.closeForPopoutSwitch() }

  implicitWidth: vertical ? barSize : content.implicitWidth + Style.space(16)
  implicitHeight: vertical ? Style.bar.iconSlot : barSize

  onBarChanged: injectPanel()
  onSettingsChanged: { injectPanel(); configureService() }
  onServiceChanged: { injectPanel(); configureService() }
  Component.onCompleted: configureService()

  // The service has no settings of its own, so it gets this widget's.
  function configureService() {
    if (!service) return
    service.autoRefresh = setting("autoRefresh", true) === true
    service.refreshSeconds = Format.refreshSeconds(setting("refreshSeconds", 300))
    service.account = String(setting("accountId", ""))
    service.profile = String(setting("profile", ""))
    service.plan = String(setting("plan", "auto"))
    service.configured = true
  }

  // Saved in this widget's shell.json entry, beside whatever else is there.
  function chooseAccount(id) {
    var entry = { id: moduleName }
    for (var key in settings) if (key !== "id") entry[key] = settings[key]
    entry.accountId = id
    settings = entry
    if (bar && bar.shell && typeof bar.shell.updateEntryInline === "function")
      bar.shell.updateEntryInline(moduleName, entry)
  }

  Loader {
    id: panelLoader
    active: true
    source: Qt.resolvedUrl("Panel.qml")
    visible: false
    onLoaded: {
      root.injectPanel()
      Qt.callLater(root.injectPanel)
    }
  }

  WidgetButton {
    id: button
    anchors.fill: parent
    bar: root.bar
    hasVisualContent: true
    labelVisible: false
    fixedWidth: root.implicitWidth
    fixedHeight: root.implicitHeight
    tooltipText: ""

    onPressed: function(b) {
      if (b === Qt.MiddleButton) {
        if (root.service) root.service.refresh()
        return
      }
      root.togglePanel()
    }

    Row {
      id: content
      anchors.centerIn: parent
      spacing: Style.space(6)
      scale: button.pressScale
      opacity: root.status === "offline" ? 0.5 : 1

      Text {
        textFormat: Text.PlainText
        anchors.verticalCenter: parent.verticalCenter
        text: String.fromCodePoint(0xE792) // nf-dev-cloudflare
        // The amount beside it turns red for an alert; a vertical bar has no room for one.
        color: root.vertical && root.alerting ? button.activeColor : Format.ORANGE
        font.family: button.fontFamily
        font.pixelSize: Style.bar.iconFont
      }

      // Worker requests per hour over the last twelve hours.
      Row {
        id: sparkRow
        visible: !root.vertical && !root.signedOut && root.spark.length > 0
        anchors.verticalCenter: parent.verticalCenter
        height: Style.space(11)
        spacing: Style.space(1)

        Repeater {
          model: root.spark

          Rectangle {
            required property var modelData
            required property int index
            width: Style.space(2)
            height: Math.max(Style.space(1), Math.round(sparkRow.height * modelData))
            anchors.bottom: parent.bottom
            color: modelData > 0 ? Commons.Color.accent : button.foreground
            opacity: modelData > 0 ? 1 : 0.25
          }
        }
      }

      Text {
        textFormat: Text.PlainText
        visible: !root.vertical
        anchors.verticalCenter: parent.verticalCenter
        text: root.amount
        color: root.alerting ? button.activeColor : button.foreground
        font.family: button.fontFamily
        font.pixelSize: Style.font.body
        renderType: Text.NativeRendering
      }
    }
  }
}
