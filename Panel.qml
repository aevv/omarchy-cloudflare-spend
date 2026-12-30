import QtQuick
import QtQuick.Controls as Controls
import qs.Commons
import qs.Commons as Commons
import qs.Ui
import "Format.js" as Format

Panel {
  id: root
  moduleName: "aevv.cloudflare-spend"
  manageIpc: false

  property var anchorItem: null
  // The bar identifies a panel by the widget mounted in its slot, not by this
  // nested panel, so popout bookkeeping goes through the host widget.
  property var hostWidget: null
  readonly property var barIdentity: hostWidget || root
  property var service: null

  readonly property string status: service ? service.status : "loading"
  readonly property var report: service ? service.report : null
  readonly property bool signedOut: status === "signed-out"
  readonly property bool showReport: report !== null && !signedOut
  readonly property var workerColors: service ? service.workerColors : []

  readonly property color fg: Commons.Color.popups.text
  readonly property color dim: Util.alpha(fg, 0.6)

  readonly property bool hasTraffic: showReport && report.traffic !== ""

  // Requests per day, stacked busiest Worker or domain first; days still to come are empty.
  readonly property var dayBars: {
    var bars = []
    if (!report) return bars
    for (var i = 0; i < report.days.length; i++) {
      var d = report.days[i], from = 0, segments = []
      for (var j = 0; j < d.split.length; j++) {
        segments.push({ from: from, value: d.split[j], color: workerColors[j] || fg })
        from += d.split[j]
      }
      bars.push({ total: from, segments: segments })
    }
    return bars
  }

  readonly property var sections: showReport ? report.sections : []

  readonly property var accounts: service ? service.accounts : []
  readonly property string focusOn: report ? Format.focus(report) : "spend"
  property bool choosingAccount: false
  readonly property string accountId: report ? report.account : (service ? service.account : "")
  readonly property string accountName: {
    for (var i = 0; i < accounts.length; i++) if (accounts[i].id === accountId) return accounts[i].name
    return accounts.length ? "Choose an account" : ""
  }
  function chooseAccount(id) {
    choosingAccount = false
    if (hostWidget && id !== accountId) hostWidget.chooseAccount(id)
  }
  function nextAccount() {
    for (var i = 0; i < accounts.length; i++)
      if (accounts[i].id === accountId) return chooseAccount(accounts[(i + 1) % accounts.length].id)
    if (accounts.length) chooseAccount(accounts[0].id)
  }

  // Keyboard position in the product list; -1 until an arrow key is used.
  property int cursor: -1
  onOpenedChanged: { cursor = -1; choosingAccount = false }

  function moveCursor(step) {
    if (sections.length === 0) return
    cursor = cursor < 0 ? (step > 0 ? 0 : sections.length - 1) : Math.max(0, Math.min(sections.length - 1, cursor + step))
  }
  function setOpenAtCursor(open) {
    var s = sections[cursor]
    if (s && service) service.setOpen(s.key, open === undefined ? !service.isOpen(s.key) : open)
  }

  function dayDetail(index) {
    var d = report.days[index]
    if (d.future) return Format.dayLabel(d.date)
    return Format.dayLabel(d.date) + " · " + Format.plural(d.requests, "request")
      + (d.errors > 0 ? " · " + Format.plural(d.errors, "error") : "")
  }

  function open() {
    setCenterHoverRevealSuppressed(false)
    root.controller.show()
    if (service) service.refresh()
  }

  function openFromHotkey() {
    root.controller.show()
    if (service) service.refresh()
    Qt.callLater(function() { if (root.opened) setCenterHoverRevealSuppressed(true) })
  }

  function close() {
    setCenterHoverRevealSuppressed(false)
    root.controller.hide()
  }

  function toggle() {
    if (root.opened) root.close()
    else root.openFromHotkey()
  }

  function switchPanel(direction) {
    if (root.bar && typeof root.bar.switchPanelFrom === "function")
      return root.bar.switchPanelFrom(root.barIdentity, direction)
    return false
  }

  function setCenterHoverRevealSuppressed(value) {
    if (root.bar && typeof root.bar.setCenterHoverRevealSuppressed === "function")
      root.bar.setCenterHoverRevealSuppressed(value)
  }

  component Label: Text {
    textFormat: Text.PlainText
    color: Commons.Color.popups.text
    font.family: Style.font.family
    font.pixelSize: Style.font.body
  }

  component Caption: Label {
    color: Util.alpha(Commons.Color.popups.text, 0.6)
    font.pixelSize: Style.font.caption
    font.letterSpacing: 1
  }

  component Stat: Column {
    property string label: ""
    property string value: ""
    spacing: Style.space(5)
    Caption { text: parent.label }
    Label { text: parent.value; font.pixelSize: Style.font.title }
  }

  // Bars of stacked segments: bars is [{ total, segments: [{ from, value, color }] }].
  component Chart: Item {
    id: chart
    property var bars: []
    readonly property int hoverIndex: chartMouse.containsMouse ? chartMouse.index : -1
    readonly property real slot: width / Math.max(1, bars.length)
    // Segments as shares of the tallest bar. Scaled together with the list, since
    // a separate peak property can still be stale when the Repeater makes its bars.
    readonly property var scaled: {
      var peak = 0.000001
      for (var i = 0; i < bars.length; i++) peak = Math.max(peak, bars[i].total)
      return bars.map(function(b) {
        return b.segments.map(function(s) { return { from: s.from / peak, value: s.value / peak, color: s.color } })
      })
    }

    Rectangle {
      anchors.left: parent.left
      anchors.right: parent.right
      anchors.bottom: parent.bottom
      height: Style.spacing.hairline
      color: Commons.Color.popups.text
      opacity: 0.18
    }

    Repeater {
      model: chart.scaled

      Item {
        id: bar
        required property var modelData
        required property int index
        x: index * chart.slot
        width: chart.slot
        height: chart.height

        Rectangle {
          anchors.fill: parent
          visible: bar.index === chart.hoverIndex
          color: Util.alpha(Commons.Color.popups.text, 0.07)
        }

        Repeater {
          model: bar.modelData

          Rectangle {
            required property var modelData
            readonly property real unit: chart.height - Style.space(2)
            width: Math.max(1, Math.round(bar.width * 0.68))
            x: Math.round((bar.width - width) / 2)
            height: modelData.value > 0 ? Math.max(1, modelData.value * unit) : 0
            y: chart.height - modelData.from * unit - height
            color: modelData.color
          }
        }
      }
    }

    MouseArea {
      id: chartMouse
      property int index: 0
      anchors.fill: parent
      hoverEnabled: true
      acceptedButtons: Qt.NoButton
      onPositionChanged: function(mouse) {
        index = Math.max(0, Math.min(chart.bars.length - 1, Math.floor(mouse.x / chart.slot)))
      }
    }
  }

  // One resource: a name, its numbers, and a click through to the dashboard.
  component ResourceRow: Item {
    id: row
    property string name: ""
    property string detail: ""
    property string numbers: ""
    property int errors: 0
    property var dot: null
    property string path: ""
    width: parent ? parent.width : 0
    height: nameLabel.height + Style.space(5)

    Rectangle {
      anchors.fill: parent
      anchors.leftMargin: -Style.space(6)
      anchors.rightMargin: -Style.space(6)
      radius: Math.min(4, Style.cornerRadius)
      color: Util.alpha(Commons.Color.popups.text, 0.07)
      visible: rowMouse.containsMouse
    }
    Rectangle {
      id: dotMark
      visible: row.dot !== null
      width: visible ? Style.space(7) : 0
      height: width
      radius: width / 2
      color: row.dot || "transparent"
      anchors.verticalCenter: parent.verticalCenter
    }
    Label {
      id: nameLabel
      anchors.left: dotMark.right
      anchors.leftMargin: row.dot !== null ? Style.space(8) : 0
      anchors.verticalCenter: parent.verticalCenter
      width: Math.min(implicitWidth, row.width - numbersRow.width - Style.space(28))
      elide: Text.ElideMiddle
      text: row.name
    }
    Label {
      anchors.left: nameLabel.right
      anchors.leftMargin: Style.space(8)
      anchors.right: numbersRow.left
      anchors.rightMargin: Style.space(8)
      anchors.verticalCenter: parent.verticalCenter
      elide: Text.ElideRight
      color: Util.alpha(Commons.Color.popups.text, 0.6)
      font.pixelSize: Style.font.bodySmall
      text: row.detail
    }
    Row {
      id: numbersRow
      anchors.right: parent.right
      anchors.verticalCenter: parent.verticalCenter
      spacing: Style.space(8)
      Label {
        visible: row.errors > 0
        text: Format.plural(row.errors, "error") + " ·"
        color: Commons.Color.urgent
      }
      Label {
        text: row.numbers
        color: Util.alpha(Commons.Color.popups.text, 0.6)
      }
    }
    MouseArea {
      id: rowMouse
      anchors.fill: parent
      hoverEnabled: true
      cursorShape: Qt.PointingHandCursor
      onClicked: if (root.service) { root.service.openDashboard(row.path); root.close() }
    }
  }

  // One product: a header that always says something, and a body that opens.
  component ProductSection: Column {
    id: product
    required property int index
    // Falls back to an empty product while the list is shrinking.
    readonly property var info: root.sections[index] || { key: "", title: "", error: "", denied: false, headline: [], rows: [], more: 0, errors: 0, meters: [], note: "", alerts: [], stale: false }
    readonly property bool expanded: !!root.service && root.service.isOpen(info.key)
    readonly property var worst: info.meters.length && info.meters[0].share !== null ? info.meters[0] : null
    readonly property bool alerting: info.alerts.length > 0
    width: parent ? parent.width : 0
    spacing: Style.space(6)

    Item {
      id: header
      width: parent.width
      height: titleLabel.height + Style.space(8)

      Rectangle {
        anchors.fill: parent
        anchors.leftMargin: -Style.space(6)
        anchors.rightMargin: -Style.space(6)
        radius: Math.min(4, Style.cornerRadius)
        color: Util.alpha(root.fg, root.cursor === product.index ? 0.12 : 0.07)
        visible: headerMouse.containsMouse || root.cursor === product.index
      }
      Label {
        id: chevron
        anchors.verticalCenter: parent.verticalCenter
        width: Style.space(18)
        text: String.fromCodePoint(product.expanded ? 0xF0140 : 0xF0142) // nf-md-chevron_down / _right
        color: root.dim
      }
      Label {
        id: titleLabel
        anchors.left: chevron.right
        anchors.verticalCenter: parent.verticalCenter
        text: product.info.title
        font.bold: true
        color: product.alerting ? Commons.Color.urgent : root.fg
      }
      Label {
        anchors.left: titleLabel.right
        anchors.leftMargin: Style.space(10)
        anchors.right: errorLabel.left
        anchors.rightMargin: Style.space(8)
        anchors.verticalCenter: parent.verticalCenter
        elide: Text.ElideRight
        color: product.info.error && !product.info.denied ? Commons.Color.urgent : root.dim
        font.pixelSize: Style.font.bodySmall
        text: product.info.denied ? "no permission" : product.info.error ? "unavailable"
          : (product.info.headline.length ? Format.values(product.info.headline) : "no usage") + (product.info.stale ? " · old" : "")
      }
      Label {
        id: errorLabel
        anchors.right: gauge.left
        anchors.rightMargin: text && gauge.visible ? Style.space(10) : 0
        anchors.verticalCenter: parent.verticalCenter
        text: product.info.errors > 0 ? Format.plural(product.info.errors, "error") : ""
        color: Commons.Color.urgent
        font.pixelSize: Style.font.bodySmall
      }
      // The allowance closest to running out.
      Row {
        id: gauge
        anchors.right: parent.right
        anchors.verticalCenter: parent.verticalCenter
        spacing: Style.space(8)
        visible: product.worst !== null
        width: visible ? implicitWidth : 0
        Label {
          width: Style.space(44)
          horizontalAlignment: Text.AlignRight
          anchors.verticalCenter: parent.verticalCenter
          text: product.worst ? Format.percent(product.worst.share) : ""
          color: root.dim
          font.pixelSize: Style.font.bodySmall
        }
        Meter { width: Style.space(70); anchors.verticalCenter: parent.verticalCenter; meter: product.worst }
      }
      MouseArea {
        id: headerMouse
        anchors.fill: parent
        hoverEnabled: true
        cursorShape: Qt.PointingHandCursor
        onClicked: if (root.service) root.service.setOpen(product.info.key, !product.expanded)
      }
    }

    // Built only while open, so closed products cost nothing.
    Loader {
      active: product.expanded
      visible: active
      x: chevron.width
      width: parent.width - x
      sourceComponent: Column {
        width: parent ? parent.width : 0
        spacing: Style.space(8)
        bottomPadding: Style.space(6)

        Label {
          visible: text !== ""
          width: parent.width
          wrapMode: Text.Wrap
          color: root.dim
          font.pixelSize: Style.font.bodySmall
          text: product.info.error || product.info.note
        }
        Column {
          visible: product.info.rows.length > 0
          width: parent.width
          Repeater {
            model: product.info.rows
            ResourceRow {
              required property var modelData
              required property int index
              name: modelData.name
              detail: modelData.detail
              errors: modelData.errors
              // The Workers dots are the daily chart's legend.
              dot: product.info.key === "workers" ? (root.workerColors[Math.min(index, 4)] || root.fg) : null
              numbers: Format.values(modelData.values)
              path: modelData.path
            }
          }
          Label {
            visible: product.info.more > 0
            text: "and " + product.info.more + " more"
            color: root.dim
            font.pixelSize: Style.font.bodySmall
          }
        }
        Column {
          visible: product.info.meters.length > 0
          width: parent.width
          spacing: Style.space(7)
          Repeater {
            model: product.info.meters
            Column {
              required property var modelData
              width: parent.width
              spacing: Style.space(3)
              Item {
                width: parent.width
                height: meterName.height
                Label { id: meterName; text: modelData.name; font.pixelSize: Style.font.bodySmall; color: root.dim }
                Label {
                  anchors.right: parent.right
                  color: root.dim
                  font.pixelSize: Style.font.bodySmall
                  text: Format.usage(modelData)
                }
              }
              Meter { visible: modelData.share !== null; width: parent.width; meter: modelData }
            }
          }
        }
      }
    }
  }

  // Solid is used, faint is where this pace ends up.
  component Meter: Rectangle {
    id: track
    property var meter: null
    height: Style.space(4)
    color: Util.alpha(Commons.Color.popups.text, 0.1)
    Rectangle {
      height: parent.height
      width: track.meter ? parent.width * Math.min(1, track.meter.projectedShare) : 0
      color: Util.alpha(track.meter && track.meter.projectedShare >= 1 ? Commons.Color.urgent : Commons.Color.accent, 0.35)
    }
    Rectangle {
      height: parent.height
      width: track.meter ? parent.width * Math.min(1, track.meter.share) : 0
      color: track.meter && track.meter.share >= 0.8 ? Commons.Color.urgent : Commons.Color.accent
    }
  }

  KeyboardPanel {
    id: panel
    anchorItem: root.anchorItem
    owner: root.barIdentity
    bar: root.bar
    open: root.opened
    centerOnBar: false
    focusTarget: panel.loadedContent
    contentWidth: panel.fittedContentWidth(Style.space(460))
    contentHeight: panel.fittedContentHeight(panel.loadedContentHeight)

    content: PanelKeyCatcher {
      implicitHeight: column.implicitHeight
      anchors.fill: parent
      onCloseRequested: root.close()
      onTabRequested: function(direction) { root.switchPanel(direction) }
      onMoveRequested: function(dx, dy) {
        if (dy !== 0) root.moveCursor(dy)
        else root.setOpenAtCursor(dx > 0)
        flick.showCursor()
      }
      onActivateRequested: root.setOpenAtCursor()
      onTextKey: function(key) { if (key === "a" && root.accounts.length > 1) root.nextAccount() }

      Flickable {
        id: flick
        anchors.fill: parent
        contentWidth: width
        contentHeight: column.implicitHeight
        clip: interactive
        boundsBehavior: Flickable.StopAtBounds
        interactive: contentHeight > height
        // Keep the keyboard's row in view.
        function showCursor() {
          var item = products.itemAt(root.cursor)
          if (!item || !interactive) return
          var top = item.mapToItem(column, 0, 0).y
          if (top < contentY) contentY = top
          else if (top + Style.space(40) > contentY + height) contentY = Math.min(contentHeight - height, top + Style.space(40) - height)
        }
        Controls.ScrollBar.vertical: Controls.ScrollBar { policy: flick.interactive ? Controls.ScrollBar.AsNeeded : Controls.ScrollBar.AlwaysOff }

        Column {
          id: column
          width: flick.width
          spacing: Style.space(12)

          // ---- Title: service, freshness, refresh, dashboard.
          Item {
            width: parent.width
            height: Math.max(titleRow.height, refreshButton.height)

            Row {
              id: titleRow
              anchors.left: parent.left
              anchors.verticalCenter: parent.verticalCenter
              spacing: Style.space(8)
              Label {
                text: String.fromCodePoint(0xE792) // nf-dev-cloudflare
                color: Format.ORANGE
                font.pixelSize: Style.font.title
                anchors.verticalCenter: parent.verticalCenter
              }
              Label {
                text: "Usage & Spend"
                font.bold: true
                anchors.verticalCenter: parent.verticalCenter
              }
            }

            Label {
              anchors.right: refreshButton.left
              anchors.rightMargin: Style.space(8)
              anchors.verticalCenter: parent.verticalCenter
              color: root.status === "offline" || root.status === "error" ? Commons.Color.urgent : root.dim
              font.pixelSize: Style.font.bodySmall
              text: {
                if (root.service && root.service.refreshing) return "refreshing…"
                if (root.status === "offline") return root.report ? "offline · last " + root.report.updated : "offline"
                if (root.status === "error") return root.report ? "refresh failed · last " + root.report.updated : "refresh failed"
                return root.showReport ? "updated " + root.report.updated : ""
              }
            }

            PanelActionButton {
              id: refreshButton
              anchors.right: dashButton.visible ? dashButton.left : parent.right
              anchors.verticalCenter: parent.verticalCenter
              iconText: String.fromCodePoint(0xF0450) // nf-md-refresh
              tooltipText: "Refresh now"
              foreground: root.fg
              enabled: !!root.service && !root.service.refreshing
              onClicked: root.service.refresh()
            }
            PanelActionButton {
              id: dashButton
              visible: root.showReport
              anchors.right: parent.right
              anchors.verticalCenter: parent.verticalCenter
              iconText: String.fromCodePoint(0xF03CC) // nf-md-open_in_new
              tooltipText: "Open the dashboard"
              foreground: root.fg
              onClicked: { root.service.openDashboard(root.hasTraffic && root.report.traffic === "workers" ? "workers-and-pages" : ""); root.close() }
            }
          }

          // ---- Which account, for logins that can see several.
          Column {
            visible: root.accounts.length > 0 && (root.accounts.length > 1 || root.accounts[0].id !== root.accountId) && !root.signedOut
            width: parent.width
            Repeater {
              model: root.choosingAccount ? root.accounts : [{ id: "", name: root.accountName }]
              Item {
                id: accountRow
                required property var modelData
                width: parent.width
                height: accountLabel.height + Style.space(8)
                Rectangle {
                  anchors.fill: parent
                  anchors.leftMargin: -Style.space(6)
                  anchors.rightMargin: -Style.space(6)
                  radius: Math.min(4, Style.cornerRadius)
                  color: Util.alpha(root.fg, 0.07)
                  visible: accountMouse.containsMouse
                }
                Label {
                  id: accountLabel
                  anchors.verticalCenter: parent.verticalCenter
                  width: parent.width - accountChevron.width
                  elide: Text.ElideRight
                  text: accountRow.modelData.name
                  color: !root.choosingAccount || accountRow.modelData.id === root.accountId ? root.fg : root.dim
                }
                Label {
                  id: accountChevron
                  anchors.right: parent.right
                  anchors.verticalCenter: parent.verticalCenter
                  text: root.choosingAccount ? "" : String.fromCodePoint(0xF0140) // nf-md-chevron_down
                  color: root.dim
                }
                MouseArea {
                  id: accountMouse
                  anchors.fill: parent
                  hoverEnabled: true
                  cursorShape: Qt.PointingHandCursor
                  onClicked: root.choosingAccount ? root.chooseAccount(accountRow.modelData.id) : (root.choosingAccount = true)
                }
              }
            }
          }

          // ---- Signed out: one button to run cf auth login.
          Column {
            visible: root.signedOut
            width: parent.width
            spacing: Style.space(12)
            topPadding: Style.space(8)
            bottomPadding: Style.space(8)
            Label {
              anchors.horizontalCenter: parent.horizontalCenter
              text: "Signed out of Cloudflare"
              font.pixelSize: Style.font.title
            }
            Button {
              anchors.horizontalCenter: parent.horizontalCenter
              bordered: true
              foreground: root.fg
              text: "Sign in"
              onClicked: { if (root.service) root.service.login(); root.close() }
            }
          }

          // ---- Nothing to show yet.
          Label {
            visible: !root.showReport && !root.signedOut
            width: parent.width
            wrapMode: Text.Wrap
            color: root.dim
            text: root.status === "offline" ? "Can't reach Cloudflare."
              : root.status === "error" ? ("Couldn't read usage. " + (root.service ? root.service.message : ""))
              : "Fetching usage…"
          }

          // ---- An account with nothing in use.
          Label {
            visible: root.showReport && root.sections.length === 0
            width: parent.width
            wrapMode: Text.Wrap
            color: root.dim
            text: "Nothing in use on this account this billing period. Products show up here once they have usage."
          }

          // ---- Hero: spend this billing period, or what stands in for it.
          Item {
            visible: root.showReport && root.focusOn !== "none"
            width: parent.width
            height: Math.max(heroLeft.height, heroStats.height)

            Column {
              id: heroLeft
              anchors.left: parent.left
              anchors.verticalCenter: parent.verticalCenter
              width: parent.width - heroStats.width - Style.space(24)
              spacing: Style.space(2)
              Caption {
                text: root.focusOn === "limit" ? "CLOSEST TO A FREE LIMIT"
                  : root.focusOn === "requests" ? "REQUESTS THIS PERIOD"
                  : root.focusOn === "fees" ? "PLAN FEES A MONTH" : "SPEND THIS PERIOD"
              }
              Label {
                text: root.report ? Format.barAmount(root.report) : ""
                font.pixelSize: 44
                font.bold: true
              }
              Label {
                visible: root.focusOn === "limit"
                text: root.report && root.report.closest ? root.report.closest.name + (root.report.closest.today ? " today" : "") : "nothing used today"
                color: root.dim
                font.pixelSize: Style.font.bodySmall
              }
              Repeater {
                model: root.report ? Format.fees(root.report) : []
                Label {
                  required property var modelData
                  width: heroLeft.width
                  wrapMode: Text.Wrap
                  text: (root.focusOn === "fees" ? "" : "+ ") + modelData
                  color: root.dim
                  font.pixelSize: Style.font.bodySmall
                }
              }
              Label {
                visible: root.focusOn !== "fees"
                text: root.report && root.focusOn === "limit" && root.report.closest && root.report.closest.today ? "resets at 00:00 UTC"
                  : root.report ? "resets " + Format.dayLabel(root.report.period.end) + " · "
                  + root.report.period.daysLeft + (root.report.period.daysLeft === 1 ? " day left" : " days left") : ""
                color: root.dim
                font.pixelSize: Style.font.bodySmall
              }
            }

            Row {
              id: heroStats
              anchors.right: parent.right
              anchors.verticalCenter: parent.verticalCenter
              spacing: Style.space(24)
              Stat { visible: root.focusOn === "spend"; label: "PROJECTED"; value: root.report ? Format.money(root.report.spend.projected) : "" }
              Stat { visible: root.hasTraffic && root.focusOn !== "requests"; label: "REQUESTS"; value: root.report ? Format.count(root.report.requests) : "" }
              Stat { visible: root.hasTraffic; label: "ERRORS"; value: root.report ? Format.count(root.report.errors) : "" }
            }
          }

          // ---- Whatever turned the bar icon red.
          Repeater {
            model: root.showReport ? root.report.alerts : []
            Label {
              required property var modelData
              width: column.width
              wrapMode: Text.Wrap
              color: Commons.Color.urgent
              text: String.fromCodePoint(0xF0026) + "  " + modelData // nf-md-alert
            }
          }

          PanelSeparator { visible: root.hasTraffic; width: parent.width; foreground: root.fg }

          // ---- Requests per day across the billing period.
          Column {
            visible: root.hasTraffic
            width: parent.width
            spacing: Style.space(8)

            Item {
              width: parent.width
              height: dayHeader.height
              PanelSectionHeader { id: dayHeader; text: root.hasTraffic && root.report.traffic === "domains" ? "DOMAIN REQUESTS PER DAY" : "REQUESTS PER DAY"; foreground: root.fg }
              Label {
                anchors.right: parent.right
                anchors.verticalCenter: parent.verticalCenter
                visible: dayChart.hoverIndex >= 0
                text: dayChart.hoverIndex >= 0 && root.report ? root.dayDetail(dayChart.hoverIndex) : ""
                color: root.dim
                font.pixelSize: Style.font.bodySmall
              }
            }
            Chart {
              id: dayChart
              width: parent.width
              height: Style.space(72)
              bars: root.dayBars
            }
            Item {
              width: parent.width
              height: dayAxis.height
              Caption { id: dayAxis; text: root.hasTraffic ? Format.dayLabel(root.report.days[0].date) : "" }
              Caption {
                anchors.right: parent.right
                text: root.hasTraffic ? Format.dayLabel(root.report.days[root.report.days.length - 1].date) : ""
              }
            }
          }

          PanelSeparator { visible: root.sections.length > 0; width: parent.width; foreground: root.fg }

          Caption {
            visible: root.showReport && root.report.daysMissing === true
            width: parent.width
            wrapMode: Text.Wrap
            font.letterSpacing: 0
            text: "Usage and estimated spend may be too low. With a login in the system keyring, cf leaves out the older days of this billing period."
          }

          // ---- Products. Counted, not listed, so a refresh updates the rows in
          // place instead of rebuilding them and losing the scroll position.
          Column {
            id: productList
            visible: root.showReport
            width: parent.width
            spacing: Style.space(2)
            Repeater {
              id: products
              model: root.sections.length
              ProductSection {}
            }
          }

          Caption {
            visible: root.showReport && text !== ""
            width: parent.width
            wrapMode: Text.Wrap
            font.letterSpacing: 0
            text: {
              if (!root.report) return ""
              var measured = root.report.spend.measured
              var metered = Format.metered(root.report)
              // Workers Free says nothing about an account that doesn't use them.
              var plan = metered || root.report.plan !== "free" ? Format.planName(root.report.plan) + ". " : ""
              var gaps = (root.report.keyring ? " Your login is in the system keyring, so Builds, Containers, Vectorize, Browser Run, Images, Pipelines, Stream, Email Sending and Analytics Engine can't be read, nor can some of R2 and Durable Objects." : "")
                + (root.report.spend.partial ? " Some products couldn't be read." : "")
                + (root.report.truncated ? " Some usage was cut off, so totals are low." : "")
                + (root.report.period.exact ? "" : " Billing dates unknown, so this is the calendar month.")
              if (root.report.plan === "unknown")
                return plan + "This login can't read the account's subscriptions, so no prices are shown. Set the plan in the widget's settings." + gaps
              if (!root.report.priced) return plan + "Contract prices aren't public, so this shows usage only." + gaps
              if (!metered) return plan + (root.sections.length ? "Traffic to your domains isn't billed by usage." : "") + gaps
              if (root.focusOn === "limit") return plan + "Daily limits reset at 00:00 UTC. Going over one stops that product rather than costing money." + gaps
              return plan + (measured.length ? measured.join(" and ") + " spend is Cloudflare's own figure; the rest is" : "All spend is")
                + " estimated from usage and list prices. Leaves out plan fees and products not listed." + gaps
            }
          }
        }
      }
    }
  }
}
