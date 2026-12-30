.pragma library

// Cloudflare's orange, the same in every theme.
var ORANGE = "#f6821f"

function money(value) {
  var v = Number(value) || 0
  if (v > 0 && v < 0.005) return "<$0.01"
  return "$" + v.toFixed(2)
}

// One decimal, unless it would be ".0".
function short(v) {
  return v.toFixed(1).replace(/\.0$/, "")
}

function count(value) {
  var v = Number(value) || 0
  if (v >= 999.95e6) return short(v / 1e9) + "B"
  if (v >= 999.95e3) return short(v / 1e6) + "M"
  if (v >= 1e3) return short(v / 1e3) + "k"
  return String(Math.round(v))
}

// Decimal units, as Cloudflare bills them.
function bytes(value) {
  var v = Number(value) || 0
  if (v >= 1e9) return short(v / 1e9) + " GB"
  if (v >= 1e6) return short(v / 1e6) + " MB"
  if (v >= 1e3) return Math.round(v / 1e3) + " KB"
  return Math.round(v) + " B"
}

function duration(ms) {
  var s = (Number(ms) || 0) / 1000
  if (s >= 7200) return short(s / 3600) + "h"
  if (s >= 120) return Math.round(s / 60) + "m"
  return s > 0 && s < 1 ? "<1s" : Math.round(s) + "s"
}

function percent(share) {
  var p = (Number(share) || 0) * 100
  if (p > 0 && p < 0.1) return "<0.1%"
  return (p < 10 ? p.toFixed(1) : String(Math.round(p))) + "%"
}

function plural(n, word) {
  return count(n) + " " + word + (n === 1 ? "" : "s")
}

// Why a login in the system keyring shows less, and how to sign in without it.
function keyringHelp(profile) {
  // Only login has the option, but it is remembered for every profile signed in after.
  var named = profile && profile !== "default" ? "\ncf auth create " + profile : ""
  return "Your Cloudflare login is in the system keyring, where only cf can read it. That leaves out older days of the "
    + "billing period, and products such as Builds, Containers and Analytics Engine.\n\n"
    + "To see everything, sign in again with:\ncf auth login --force --no-use-keyring" + named + "\n\n"
    + "This keeps the login in a file on this computer, without encryption."
}

// What matters most on this account: spend, how close a free account is to a
// limit, plan fees, plain requests, or "none" if there is nothing to lead with.
function focus(report) {
  if (report.priced && (report.plan !== "free" || report.spend.total > 0)) return "spend"
  if (report.priced && (report.closest || report.traffic === "workers")) return "limit"
  if (report.priced && report.fees > 0) return "fees"
  return report.traffic ? "requests" : "none"
}

// "$25.00 a month for Pro Plan", naming the dearest few.
function fees(report) {
  return ["month", "year"].map(function(every) {
    var plans = report.plans.filter(function(p) { return p.every === every })
    if (!plans.length) return ""
    var names = plans.slice(0, 3).map(function(p) { return p.name + (p.count > 1 ? " ×" + p.count : "") })
    if (plans.length > 3) names.push((plans.length - 3) + " more")
    var sum = plans.reduce(function(n, p) { return n + p.price }, 0)
    return money(sum) + " a " + every + " for " + names.join(", ")
  }).filter(function(line) { return line })
}

// The bar's small chart, as shares of its busiest moment: Worker requests per
// hour, or per day for domains, which have no hourly figures here.
function spark(report) {
  var list = report.hours.length ? report.hours : report.days.filter(function(d) { return !d.future })
  var recent = list.slice(-12).map(function(x) { return x.requests })
  var max = Math.max.apply(null, [1].concat(recent))
  return recent.map(function(n) { return n / max })
}

function barAmount(report) {
  var kind = focus(report)
  if (kind === "none") return ""
  if (kind === "requests") return count(report.requests)
  if (kind === "fees") return money(report.fees)
  if (kind === "limit") return percent(report.closest ? report.closest.share : 0)
  return money(report.spend.total)
}

// "1.2M of 10M · 12%", as far as there is a limit to compare with.
function usage(m) {
  var used = value({ n: m.used, unit: m.unit })
  var when = m.today ? " today" : ""
  if (m.share === null) return used + when + (m.cost > 0 ? " · " + money(m.cost) : "")
  return used + " of " + value({ n: m.included, unit: m.unit }) + when + " · " + percent(m.share)
}

// The terminal wrapper runs a shell. Pass paths as positional arguments to bash.
function loginCommand(collector, profile) {
  function quote(value) { return "'" + value.replace(/'/g, "'\\''") + "'" }
  return "bash -lc 'exec \"$0\" --login \"$1\"' " + quote(collector) + " " + quote("--profile=" + profile)
}

// One of the collector's numbers: { n, unit, suffix }.
function value(v) {
  var out = v.unit === "bytes" ? bytes(v.n)
    : v.unit === "ms" ? duration(v.n)
    : v.unit === "percent" ? Math.round(v.n) + "%"
    : v.n > 0 && v.n < 10 && v.n % 1 !== 0 ? short(v.n) : count(v.n)
  return v.suffix ? out + " " + v.suffix : out
}

function values(list) {
  return list.map(value).join(" · ")
}

// A product that failed this time keeps its last good numbers, marked stale. Not
// one the login may not read: that won't pass, and old numbers would hide it.
function keepLastGood(next, last) {
  if (!last || !next.account || next.account !== last.account) return next
  next.sections = next.sections.map(function(s) {
    if (!s.error || s.denied) return s
    var old = last.sections.filter(function(o) { return o.key === s.key && !o.error })[0]
    if (!old) return s
    var kept = {}
    for (var k in old) kept[k] = old[k]
    kept.stale = true
    kept.alerts = []
    return kept
  })
  // The chart goes with the product it's about, unless Workers can lead instead.
  if (next.traffic !== "workers" && next.sections.some(function(s) { return s.key === last.traffic && s.stale })) {
    next.traffic = last.traffic
    next.days = last.days
    next.hours = last.hours
    next.requests = last.requests
    next.errors = last.errors
  }
  return next
}

// The refresh setting within what its form allows. Unbounded, a large one would
// overflow the timer and refresh without pause.
function refreshSeconds(setting) {
  return Math.min(3600, Math.max(60, parseInt(setting, 10) || 300))
}

// "2026-12-03" -> "3 Dec"
function dayLabel(date) {
  var parts = String(date || "").split("-")
  var months = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
  if (parts.length !== 3) return ""
  return Number(parts[2]) + " " + (months[Number(parts[1]) - 1] || "")
}

// A dashboard page for this account, or "" if either part looks wrong.
function dashboardUrl(account, path) {
  if (!/^[0-9a-f]{32}$/.test(String(account || ""))) return ""
  if (!/^[A-Za-z0-9_.\/-]*$/.test(String(path || ""))) return ""
  return "https://dash.cloudflare.com/" + account + "/" + path
}
