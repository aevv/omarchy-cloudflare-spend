// node tests/test_format.js
const fs = require("fs"), path = require("path"), assert = require("assert")
const src = fs.readFileSync(path.join(__dirname, "../Format.js"), "utf8").replace(".pragma library", "")
const f = new Function(src + "; return { count, bytes, duration, percent, value, dashboardUrl, keepLastGood, refreshSeconds, barAmount, usage, loginCommand }")()

assert.deepEqual([f.count(999960), f.count(1947303), f.count(25e9), f.count(10e6)], ["1M", "1.9M", "25B", "10M"])
assert.deepEqual([f.duration(3444961), f.duration(541), f.duration(30e6), f.duration(0)], ["57m", "<1s", "8.3h", "0s"])
assert.deepEqual([f.bytes(118108160), f.percent(0.194), f.percent(2.8e-4)], ["118.1 MB", "19%", "<0.1%"])
assert.deepEqual([f.value({ n: 2.5, unit: "count", suffix: "GiB-h" }), f.value({ n: 39.6, unit: "percent", suffix: "cached" })], ["2.5 GiB-h", "40% cached"])

const id = "a".repeat(32)
assert.equal(f.dashboardUrl(id, "example.com"), "https://dash.cloudflare.com/" + id + "/example.com")
assert.equal(f.dashboardUrl(id, "x/<b>"), "")
assert.equal(f.dashboardUrl("nope", "x"), "")

const good = { account: id, sections: [{ key: "workers", error: "", rows: [1], alerts: ["a"] }], days: [1], hours: [1], requests: 5, errors: 1 }
const bad = () => ({ account: id, sections: [{ key: "workers", error: "gone", rows: [], alerts: [] }, { key: "r2", error: "gone" }], days: [], hours: [], requests: 0, errors: 0 })
const switched = f.keepLastGood({ ...bad(), account: "b".repeat(32) }, good)
assert.deepEqual([switched.sections[0].rows, switched.days, switched.requests], [[], [], 0])
const kept = f.keepLastGood(bad(), good)
assert.deepEqual([kept.sections[0].rows, kept.sections[0].stale, kept.sections[0].alerts, kept.days, kept.requests], [[1], true, [], [1], 5])
assert.equal(kept.sections[1].error, "gone")
assert.equal(good.sections[0].stale, undefined)
assert.equal(f.keepLastGood(bad(), null).requests, 0)

const report = (plan, total, share) => ({ plan, priced: plan === "paid" || plan === "free", requests: 1500, spend: { total }, closest: share === null ? null : { share } })
assert.deepEqual([report("paid", 0, 0.2), report("free", 0, 0.2), report("free", 1.5, 0.2), report("free", 0, null), report("unknown", 0, null)].map(f.barAmount),
  ["$0.00", "20%", "$1.50", "0.0%", "1.5k"])
const m = { used: 5000, included: 1e4, unit: "count", today: true, share: 0.5, cost: 0 }
assert.equal(f.usage(m), "5k of 10k today · 50%")
assert.equal(f.usage({ ...m, today: false, share: null, included: null, cost: 0.9 }), "5k · $0.90")
// A large setting used to overflow the timer into refreshing nonstop.
assert.deepEqual([300, 5, 3000000, "junk", -1, "1e9", undefined].map(f.refreshSeconds), [300, 60, 3600, 300, 60, 60, 300])
for (const s of ["<img src=x>", "a b", "a?b", "a@b", "a\\b", "a\nb"]) assert.equal(f.dashboardUrl(id, s), "")
const command = f.loginCommand("/tmp/user's folder/collect", "a'b $(x)")
assert.equal(command, String.raw`bash -lc 'exec "$0" --login "$1"' '/tmp/user'\''s folder/collect' '--profile=a'\''b $(x)'`)
console.log("format ok")
