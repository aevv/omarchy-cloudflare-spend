import QtQuick
import Quickshell
import Quickshell.Io
import qs.Commons as Commons
import "Format.js" as Format

// Polls the collector on a cadence and holds the last report for every bar
// instance.
Item {
  id: root

  property var shell: null

  // "loading" | "ok" | "signed-out" | "offline" | "error"
  property string status: "loading"
  property string message: ""
  // Last good report; kept while offline so the numbers stay visible.
  property var report: null
  // Every account this login can see: [{ id, name }].
  property var accounts: []

  // Set by the bar widget from its settings; nothing is fetched until then.
  property bool configured: false
  property bool autoRefresh: true
  property int refreshSeconds: 300
  property string account: ""
  property string profile: ""
  property string plan: "auto"
  readonly property var collectorArgs: ["--account=" + account, "--profile=" + profile, "--plan=" + plan]

  // Another account's numbers must not linger, nor a run that was started for it.
  property bool outdated: false
  onCollectorArgsChanged: {
    if (!configured) return
    report = null
    accounts = []
    status = "loading"
    if (collectProc.running) outdated = true
    else if (autoRefresh) Qt.callLater(refreshIfEnabled)
  }

  readonly property bool refreshing: collectProc.running

  // Theme palette, for the chart colours: the four busiest Workers, then the rest.
  property var palette: ({})
  function themeColor(name, fallback) {
    return palette[name] || fallback
  }
  readonly property var workerColors: [
    themeColor("blue", "#2f9fe0"),
    themeColor("yellow", "#e5c76b"),
    themeColor("green", "#8fce3e"),
    themeColor("magenta", "#b59be6"),
    Commons.Util.alpha(Commons.Color.popups.text, 0.4)
  ]

  readonly property string collector: decodeURIComponent(Qt.resolvedUrl("collect").toString().replace(/^file:\/\//, ""))

  // Which products are open in the panel, kept across restarts.
  property var openSections: ({ workers: true })
  function isOpen(key) {
    return openSections[key] === true
  }
  function setOpen(key, open) {
    if (isOpen(key) === open) return
    var next = {}
    for (var k in openSections) next[k] = openSections[k]
    next[key] = open
    openSections = next
    openChanged = true
    saveOpen()
  }
  property bool openChanged: false // since the file was read, so it no longer counts

  function saveOpen() {
    if (saveProc.running) { saveProc.again = true; return }
    saveProc.command = [collector, "--save-open=" + Object.keys(openSections).filter(isOpen).join(",")]
    saveProc.running = true
  }

  Process {
    id: saveProc
    property bool again: false
    onExited: {
      if (!again) return
      again = false
      Qt.callLater(root.saveOpen)
    }
  }

  // The collector reads the files, as FileView has no size limit and follows links.
  function loadState() {
    if (stateProc.running) stateProc.again = true
    else stateProc.running = true
  }

  BoundedProcess {
    id: stateProc
    property bool again: false
    command: [root.collector, "--show-state"]
    onFinished: function(text) {
      var found = null
      try { found = JSON.parse(text) } catch (e) {}
      if (found && found.palette) root.palette = found.palette
      if (found && found.open && !root.openChanged) root.openSections = found.open
      if (!again) return
      again = false
      Qt.callLater(root.loadState)
    }
  }
  Component.onCompleted: loadState()

  function refreshIfEnabled() { if (autoRefresh) refresh() }

  function refresh() {
    if (collectProc.running) return
    // Set here, not bound: a binding would still hold the old account when a
    // change of account calls this. A login shell, so the mise-installed cf is on PATH.
    collectProc.command = ["/usr/bin/bash", "-lc", "exec \"$0\" \"$@\"", collector].concat(collectorArgs)
    collectProc.running = true
  }

  // cf prints a code to confirm, so sign in somewhere it can be read.
  function login() {
    Quickshell.execDetached(["omarchy-launch-floating-terminal-with-presentation", Format.loginCommand(collector, profile)])
  }

  function openDashboard(path) {
    var url = Format.dashboardUrl(report ? report.account : "", path)
    if (url) Quickshell.execDetached(["xdg-open", url])
  }

  function apply(raw) {
    var parsed = null
    try { parsed = JSON.parse(String(raw || "").trim()) } catch (e) {}
    if (!parsed || typeof parsed.status !== "string") {
      status = "error"
      message = "The collector returned nothing readable."
      return
    }
    message = String(parsed.message || "").slice(0, 300)
    if (parsed.status === "signed-out") {
      report = null
      accounts = []
    } else if (Array.isArray(parsed.accounts)) {
      accounts = parsed.accounts
      if (report && accounts.length && !accounts.some(a => a.id === report.account)) report = null
    }
    if (parsed.status === "ok") report = Format.keepLastGood(parsed, report)
    status = parsed.status
  }

  BoundedProcess {
    id: collectProc
    onFinished: function(text) {
      if (!root.outdated) return root.apply(text)
      root.outdated = false
      Qt.callLater(root.refreshIfEnabled)
    }
  }

  // The collector gives up by itself after two minutes; this is for a login
  // shell that never gets as far as starting it.
  Timer {
    interval: 150000
    running: collectProc.running
    onTriggered: collectProc.signal(9)
  }

  // A process whose output is dropped, and itself stopped, past a limit.
  component BoundedProcess: Process {
    id: bounded
    property string received: ""
    property bool overflowed: false
    signal finished(string text)
    stdout: SplitParser {
      splitMarker: "" // as it arrives, not line by line
      onRead: function(data) {
        if (bounded.overflowed) return
        bounded.received += data
        if (bounded.received.length <= 1048576) return
        bounded.overflowed = true
        bounded.received = ""
        bounded.signal(15)
      }
    }
    onExited: {
      var text = received
      received = ""
      overflowed = false
      finished(text)
    }
  }

  Timer {
    // Signed out, check often enough to notice a sign-in soon after it happens.
    interval: root.status === "signed-out" ? 30000 : root.refreshSeconds * 1000
    running: root.configured && root.autoRefresh
    repeat: true
    triggeredOnStart: true
    onTriggered: root.refresh()
  }

  // A theme switch changes the shell's own colours: the signal to read its palette again.
  Connections {
    target: Commons.Color
    function onAccentChanged() { root.loadState() }
    function onBackgroundChanged() { root.loadState() }
  }
}
