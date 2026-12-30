// node tests/test_format.js
const fs = require("fs"), path = require("path"), assert = require("assert")
const src = fs.readFileSync(path.join(__dirname, "../Format.js"), "utf8").replace(".pragma library", "")
const f = new Function(src + "; return { count, bytes, duration, percent, value, dashboardUrl, keepLastGood, refreshSeconds, barAmount, usage, loginCommand, focus, fees, spark, keyringHelp }")()

assert.deepEqual([f.count(999960), f.count(1947303), f.count(25e9), f.count(10e6)], ["1M", "1.9M", "25B", "10M"])
assert.deepEqual([f.duration(3444961), f.duration(541), f.duration(30e6), f.duration(0)], ["57m", "<1s", "8.3h", "0s"])
assert.deepEqual([f.bytes(118108160), f.percent(0.194), f.percent(2.8e-4)], ["118.1 MB", "19%", "<0.1%"])
assert.deepEqual([f.value({ n: 2.5, unit: "count", suffix: "GiB-h" }), f.value({ n: 39.6, unit: "percent", suffix: "cached" })], ["2.5 GiB-h", "40% cached"])

const id = "a".repeat(32)
assert.equal(f.dashboardUrl(id, "example.com"), "https://dash.cloudflare.com/" + id + "/example.com")
assert.equal(f.dashboardUrl(id, "x/<b>"), "")
assert.equal(f.dashboardUrl("nope", "x"), "")

const good = { account: id, traffic: "workers", sections: [{ key: "workers", error: "", rows: [1], alerts: ["a"] }], days: [1], hours: [1], requests: 5, errors: 1 }
const bad = () => ({ account: id, traffic: "", sections: [{ key: "workers", error: "gone", rows: [], alerts: [] }, { key: "r2", error: "gone" }], days: [], hours: [], requests: 0, errors: 0 })
const switched = f.keepLastGood({ ...bad(), account: "b".repeat(32) }, good)
assert.deepEqual([switched.sections[0].rows, switched.days, switched.requests], [[], [], 0])
const kept = f.keepLastGood(bad(), good)
assert.deepEqual([kept.sections[0].rows, kept.sections[0].stale, kept.sections[0].alerts, kept.days, kept.requests], [[1], true, [], [1], 5])
assert.equal(kept.sections[1].error, "gone")
assert.equal(good.sections[0].stale, undefined)
assert.equal(kept.traffic, "workers")
// Domains that failed keep their chart, unless Workers now lead.
const site = { account: id, traffic: "domains", sections: [{ key: "domains", error: "" }], days: [2], hours: [], requests: 7, errors: 0 }
const siteFailed = more => f.keepLastGood({ account: id, traffic: "", sections: [{ key: "domains", error: "gone" }], days: [], hours: [], requests: 0, errors: 0, ...more }, site)
assert.deepEqual([siteFailed({}).traffic, siteFailed({}).requests, siteFailed({ traffic: "workers", requests: 3 }).requests], ["domains", 7, 3])
const refused = bad()
refused.sections[0].denied = true
assert.equal(f.keepLastGood(refused, good).sections[0].error, "gone")
assert.equal(f.keepLastGood(bad(), null).requests, 0)

const report = (plan, total, share, more) => ({ traffic: "workers", fees: 0, plans: [], sections: [], ...more, plan, priced: plan === "paid" || plan === "free", requests: 1500, spend: { total }, closest: share === null ? null : { share } })
assert.deepEqual([report("paid", 0, 0.2), report("free", 0, 0.2), report("free", 1.5, 0.2), report("free", 0, null), report("unknown", 0, null)].map(f.barAmount),
  ["$0.00", "20%", "$1.50", "0.0%", "1.5k"])
const lead = (...args) => f.focus(report(...args))
assert.deepEqual([lead("paid", 0, null, { traffic: "" }), lead("free", 0, null, { traffic: "domains", fees: 25 }), lead("free", 0, 0.1, { traffic: "domains", fees: 25 }),
  lead("free", 0, null, { traffic: "domains" }), lead("free", 0, null, { traffic: "" }), lead("enterprise", 0, null, { traffic: "" })],
  ["spend", "fees", "limit", "requests", "none", "none"])
assert.deepEqual([f.barAmount(report("free", 0, null, { traffic: "" })), f.barAmount(report("free", 0, null, { traffic: "domains", fees: 25 }))], ["", "$25.00"])
const fee = (name, price, count = 1, every = "month") => ({ name, price, count, every })
assert.deepEqual(f.fees({ plans: [fee("Pro Plan", 50, 2), fee("Workers Paid", 5), fee("Biz", 240, 1, "year")] }), ["$55.00 a month for Pro Plan ×2, Workers Paid", "$240.00 a year for Biz"])
assert.deepEqual([f.fees({ plans: "abcde".split("").map(n => fee(n, 1)) }), f.fees({ plans: [] })], [["$5.00 a month for a, b, c, 2 more"], []])
assert.deepEqual(f.spark({ hours: [{ requests: 2 }, { requests: 4 }], days: [] }), [0.5, 1])
assert.deepEqual(f.spark({ hours: [], days: [{ requests: 3 }, { requests: 0 }, { requests: 0, future: true }] }), [1, 0])
assert.deepEqual(f.spark({ hours: [], days: [] }), [])
assert.deepEqual(["", "default", "work"].map(p => f.keyringHelp(p).split("\n").filter(l => l.startsWith("cf "))),
  [["cf auth login --force --no-use-keyring"], ["cf auth login --force --no-use-keyring"], ["cf auth login --force --no-use-keyring", "cf auth create work"]])
const m = { used: 5000, included: 1e4, unit: "count", today: true, share: 0.5, cost: 0 }
assert.equal(f.usage(m), "5k of 10k today · 50%")
assert.equal(f.usage({ ...m, today: false, share: null, included: null, cost: 0.9 }), "5k · $0.90")
// A large setting used to overflow the timer into refreshing nonstop.
assert.deepEqual([300, 5, 3000000, "junk", -1, "1e9", undefined].map(f.refreshSeconds), [300, 60, 3600, 300, 60, 60, 300])
for (const s of ["<img src=x>", "a b", "a?b", "a@b", "a\\b", "a\nb"]) assert.equal(f.dashboardUrl(id, s), "")
const command = f.loginCommand("/tmp/user's folder/collect", "a'b $(x)")
assert.equal(command, String.raw`bash -lc 'exec "$0" --login "$1"' '/tmp/user'\''s folder/collect' '--profile=a'\''b $(x)'`)
console.log("format ok")
