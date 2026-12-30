"""python3 -I tests/test_collect.py"""
import importlib.machinery
import importlib.util
import json
import os
import pathlib
import signal
import stat
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer
from unittest import mock

sys.dont_write_bytecode = True
path = str(pathlib.Path(__file__).resolve().parent.parent / "collect")
loader = importlib.machinery.SourceFileLoader("collect", path)
c = importlib.util.module_from_spec(importlib.util.spec_from_loader("collect", loader))
loader.exec_module(c)

NOW = datetime(2026, 12, 18, 12, 30, tzinfo=timezone.utc)
EMPTY = {
    "workers": {"workers": [], "hours": [], "pages": [], "pageHours": []}, "r2": {"calls": [], "stored": []}, "d1": {"usage": [], "stored": []},
    "objects": {"calls": [], "recent": [], "periodic": [], "stored": []}, "containers": {"usage": []},
    "builds": {"usage": []}, "domains": [], "kv": {"usage": [], "stored": []}, "queues": {"usage": []}, "ai": {"usage": []},
    "vectorize": {"usage": [], "stored": []}, "realtime": {"sfu": [], "turn": []},
    "images": {"images": [], "media": []}, "pipelines": {"read": [], "written": []},
    **{key: {"usage": []} for key in ("workflows", "browser", "hyperdrive", "analytics", "stream", "email")},
}


def policy(product, cents, threshold=100, action="notification"):
    return {"product_id": product, "enabled": True, "threshold_cents": threshold, "action": action,
            "current_state": {"billing_period_start": "2026-12-08T00:00:00Z",
                              "billing_period_end": "2027-01-08T00:00:00Z", "balance_cents": cents}}


def row(dims, **sums):
    return {"dimensions": dims, "sum": sums}


def worker(date, name, requests, errors=0, cpu=0):
    return row({"date": date, "scriptName": name}, requests=requests, errors=errors, cpuTimeUs=cpu)


def hour(requests, errors):
    return [row({"datetimeHour": "2026-12-18T12:00:00Z"}, requests=requests, errors=errors)]


def subscription(plan, **more):
    return {"rate_plan": {"id": plan, "scope": "account"}, "state": "Paid", "frequency": "monthly", "currency": "USD", "price": 0, **more}


PAID = [subscription("workers_paid", price=5)]
DATES = {"current_period_start": "2026-12-05T00:00:00Z", "current_period_end": "2027-01-05T00:00:00Z"}


def build(policies=(), names=None, now=NOW, subscriptions=PAID, plan="auto", today=None, **data):
    """data: product key -> the parts of its result that matter, or a Failure. today: the same, for today alone."""
    results = {}
    for key, empty in EMPTY.items():
        given = data.get(key)
        if isinstance(given, c.Failure):
            results[key] = given
        else:
            results[key] = ({**empty, **given} if isinstance(given, dict) else given or empty, (names or {}).get(key, []),
                            {**empty, **today[key]} if today and key in today else None)
    return c.build("a" * 32, results, list(policies), now, subscriptions, plan)


def section(report, key):
    return next((s for s in report["sections"] if s["key"] == key), None)


def meter(report, key, name):
    return next(m for m in section(report, key)["meters"] if m["name"] == name)


class Tests(unittest.TestCase):
    def test_every_product_has_an_empty_case_here(self):
        self.assertEqual(set(EMPTY), {p[0] for p in c.PRODUCTS})
        self.assertEqual(build()["sections"], [])  # nothing used: nothing shown

    def test_cost_only_past_included(self):
        requests = c.meter("requests", 0, 10e6, 0.30, 1e6)
        self.assertEqual(c.cost(requests, 10e6), 0)
        self.assertAlmostEqual(c.cost(requests, 15e6), 1.5)
        # The docs' own Durable Objects and R2 examples, billed in whole units.
        self.assertAlmostEqual(c.cost(c.meter("r", 0, 1e6, 0.15, 1e6, whole=True), 3.75e6), 0.45)
        self.assertAlmostEqual(c.cost(c.meter("d", 0, 400e3, 12.50, 1e6, whole=True), 11059200), 137.5)
        self.assertAlmostEqual(c.cost(c.meter("s", 0, 10e9, 0.0185, 1e9, whole=True), 1000e9), 18.315)

    def test_period(self):
        r = build([policy("workers", 0)], workers={"workers": [worker("2026-12-09", "x", 5)]})
        self.assertEqual((r["period"]["start"], r["period"]["end"], r["period"]["exact"]), ("2026-12-08", "2027-01-08", True))
        self.assertEqual((len(r["days"]), sum(d["future"] for d in r["days"])), (31, 20))
        r = build()
        self.assertEqual((r["period"]["start"], r["period"]["end"], r["period"]["exact"]), ("2026-12-01", "2027-01-01", False))

    def test_measured_balance_replaces_estimate(self):
        used = {"workers": [worker("2026-12-09", "x", 20e6)]}
        self.assertAlmostEqual(build(workers=used)["spend"]["total"], 3.0)
        r = build([policy("workers", 250, 10000)], workers=used)
        self.assertAlmostEqual(r["spend"]["total"], 2.5)
        self.assertEqual(r["spend"]["measured"], ["Workers"])
        self.assertGreater(r["spend"]["projected"], 2.5)

    def test_websocket_messages_bill_20_to_1(self):
        calls = [row({"namespaceId": "n", "type": t, "status": "success"}, requests=q, errors=0)
                 for t, q in (("hibernation", 2000), ("http", 5))]
        r = build(objects={"calls": calls})
        self.assertEqual(meter(r, "objects", "requests")["used"], 105)
        self.assertEqual(section(r, "objects")["rows"][0]["values"][0]["n"], 2005)

    def test_hangups_are_not_errors(self):
        def calls(status):
            return [row({"namespaceId": "n", "type": "http", "status": status}, requests=50, errors=50)]
        r = build(objects={"calls": calls("clientDisconnected"), "recent": calls("responseStreamDisconnected")})
        self.assertEqual((section(r, "objects")["errors"], r["alerts"]), (0, []))
        r = build(objects={"calls": calls("scriptThrewException"), "recent": calls("scriptThrewException")})
        self.assertEqual((section(r, "objects")["errors"], len(r["alerts"])), (50, 1))

    def test_storage_is_latest_level_not_a_sum(self):
        stored = [{"dimensions": {"date": d, "databaseId": "x"}, "max": {"databaseSizeBytes": b}}
                  for d, b in (("2026-12-10", 5), ("2026-12-09", 9))]
        m = meter(build(d1={"stored": stored}), "d1", "stored")
        self.assertEqual((m["used"], m["share"]), (5, m["projectedShare"]))

    def test_r2_classes(self):
        def call(action, n, kind="Standard"):
            return row({"bucketName": "b", "actionType": action, "storageClass": kind}, requests=n)
        r = build(r2={"calls": [call("GetObject", 7), call("PutObject", 3), call("DeleteObject", 100), call("NewThing", 1)]})
        self.assertEqual(meter(r, "r2", "reads (class B)")["used"], 7)
        self.assertEqual(meter(r, "r2", "writes (class A)")["used"], 4)
        self.assertEqual(section(r, "r2")["note"], "")
        r = build(r2={"calls": [call("GetObject", 7, "InfrequentAccess"), call("GetObject", 1)]})
        self.assertEqual(section(r, "r2")["rows"][0]["values"][0]["n"], 8)  # the row counts both classes
        rare = meter(r, "r2", "infrequent reads")  # no free amount: one read bills a whole million
        self.assertEqual((rare["share"], rare["included"], rare["cost"]), (None, None, 0.90))

    def test_r2_price_rise(self):
        stored = [{"dimensions": {"date": "2026-12-10", "bucketName": "b", "storageClass": "Standard"}, "max": {"payloadSize": 110e9}}]
        for when, price in ((datetime(2027, 3, 14, tzinfo=timezone.utc), 1.5), (datetime(2027, 3, 15, tzinfo=timezone.utc), 1.85)):
            self.assertAlmostEqual(build(now=when, r2={"stored": stored})["spend"]["total"], price)
        early = datetime(2027, 2, 1, tzinfo=timezone.utc)
        for created, price in (("2026-11-08T00:00:00Z", 1.5), ("2027-01-02T00:00:00Z", 1.85)):  # new subscribers pay it sooner
            r = build(now=early, r2={"stored": stored}, subscriptions=PAID + [subscription("r2_paid", created_date=created)])
            self.assertAlmostEqual(r["spend"]["total"], price)

    def test_container_units(self):
        used = [row({"applicationId": "a"}, cpuTimeSec=22500, allocatedMemory=25 * 2 ** 30 * 3600, allocatedDisk=200e9 * 3600, txBytes=0)]
        r = build(containers={"usage": used}, names={"containers": [{"id": "a", "name": "app"}]})
        for name in ("CPU time", "memory GiB-h", "disk GB-h"):
            self.assertAlmostEqual(meter(r, "containers", name)["share"], 1)
        self.assertAlmostEqual(r["spend"]["total"], 0)

    def test_only_products_with_usage_or_spend_are_shown(self):
        names = {"containers": [{"id": "a", "name": "app"}], "d1": [{"uuid": "d", "name": "idle"}], "domains": [{"id": "z", "name": "a.net"}],
                 "kv": [{"id": "n", "title": "cache"}], "objects": [{"id": "o", "class": "Room"}]}
        self.assertEqual(build(names=names, domains=[{"zoneTag": "z", "days": []}])["sections"], [])
        # On Free the meters cover today only, but usage earlier in the period counts.
        written = {"usage": [row({"namespaceId": "n", "actionType": "write"}, requests=3)]}
        r = build(names=names, kv=written, subscriptions=[], today={"kv": {}})
        self.assertEqual([(s["key"], s["meters"]) for s in r["sections"]], [("kv", [])])
        # Stored data is usage, and so is spend Cloudflare reports by itself.
        held = [{"dimensions": {"date": "2026-12-10", "databaseId": "d"}, "max": {"databaseSizeBytes": 5}}]
        self.assertEqual([s["key"] for s in build(d1={"stored": held})["sections"]], ["d1"])
        r = build([policy("durable_objects", 40), policy("workers", 0)], names=names)
        self.assertEqual([(s["key"], s["spend"]) for s in r["sections"]], [("objects", 0.4)])
        self.assertEqual(r["spend"]["measured"], ["Durable Objects"])

    def test_traffic_comes_from_workers_or_else_domains(self):
        site = {"names": {"domains": [{"id": "z", "name": "a.net"}]}, "domains": [{"zoneTag": "z", "days": [
            {"dimensions": {"date": "2026-12-03"}, "sum": {"requests": 9, "responseStatusMap": [{"edgeResponseStatus": 500, "requests": 2}]}}]}]}
        r = build(**site)
        self.assertEqual((r["traffic"], r["requests"], r["errors"], r["hours"], len(r["days"])), ("domains", 9, 2, [], 31))
        self.assertEqual((r["days"][2]["split"], r["days"][3]["requests"]), ([9, 0, 0, 0, 0], 0))
        r = build(workers={"workers": [worker("2026-12-09", "x", 5)]}, **site)
        self.assertEqual((r["traffic"], r["requests"], len(r["hours"])), ("workers", 5, 24))
        r = build()
        self.assertEqual((r["traffic"], r["requests"], r["days"]), ("", 0, []))

    def test_domains_show_only_yours(self):
        day = {"dimensions": {"date": "2026-12-09"}, "sum": {"requests": 10, "cachedRequests": 4, "bytes": 9, "responseStatusMap": [
            {"edgeResponseStatus": 200, "requests": 7}, {"edgeResponseStatus": 404, "requests": 1}, {"edgeResponseStatus": 525, "requests": 2}]}}
        data = [{"zoneTag": "mine", "days": [day, day]}, {"zoneTag": "theirs", "days": [day]}]
        s = section(build(domains=data, names={"domains": [{"id": "mine", "name": "a.net"}]}), "domains")
        self.assertEqual([r["name"] for r in s["rows"]], ["a.net"])
        self.assertEqual((s["errors"], [v["n"] for v in s["rows"][0]["values"]]), (4, [20, 40, 18]))

    def test_alerts(self):
        used = {"workers": [worker("2026-12-09", "x", 1)]}
        self.assertEqual(build([policy("workers", 79)], workers=used)["alerts"], [])
        self.assertIn("your $1.00 alert", build([policy("workers", 80)], workers=used)["alerts"][0])
        self.assertIn("limit", build([policy("workers", 90, action="usage_block")], workers=used)["alerts"][0])
        r = build(workers={"workers": [worker("2026-12-09", "x", 8e6)]})
        self.assertIn("80%", r["alerts"][0])
        self.assertEqual(section(r, "workers")["alerts"], r["alerts"])
        for requests, errors, alerts in ((100, 10, 1), (1000, 10, 0), (5, 5, 0)):  # a spike, noise, too few
            self.assertEqual(len(build(workers={**used, "hours": hour(requests, errors)})["alerts"]), alerts)

    def test_split_adds_up_and_matches_ranking(self):
        rows = [worker("2026-12-09", n, q) for n, q in (("a", 1), ("b", 2), ("c", 3), ("d", 4), ("e", 5), ("f", 6))]
        r = build(workers={"workers": rows})
        self.assertEqual(r["days"][8]["split"], [6, 5, 4, 3, 3])
        self.assertEqual([w["name"] for w in section(r, "workers")["rows"]][:2], ["f", "e"])

    def test_one_failure_stays_in_its_section(self):
        r = build(workers={"workers": [worker("2026-12-09", "x", 5)]}, d1=c.Failure("offline", "gone"), r2={"calls": [{}]})
        self.assertEqual(section(r, "d1")["error"], "gone")
        self.assertIn("KeyError", section(r, "r2")["error"])
        self.assertEqual((section(r, "workers")["error"], r["spend"]["partial"]), ("", True))

    def test_no_permission_is_told_apart(self):
        r = build(workers={"workers": [worker("2026-12-09", "x", 5)]}, d1=c.Denied(), kv=c.Failure("error", "gone"))
        self.assertEqual([section(r, k)["denied"] for k in ("workers", "d1", "kv")], [False, True, False])
        self.assertIn("permission", section(r, "d1")["error"])

    def test_names_that_may_not_be_read(self):
        with mock.patch.object(c, "listing", side_effect=c.Denied()):
            self.assertEqual(c.named({}, "a", "r2", (("x",), 0, 1), NOW), [])
            self.assertRaises(c.Denied, c.named, {}, "a", "domains", (("x",), 0, 1), NOW)

    def test_finds_the_plan(self):
        contract = {"rate_plan": {"id": "x", "is_contract": True}, "state": "Paid"}
        for subscriptions, policies, plan in (
                (PAID, [], "paid"), ([], [], "free"), ([subscription("r2_paid")], [], "free"), ([contract], [], "enterprise"),
                (PAID + [contract], [], "paid"), (None, [], "unknown"), (None, [policy("workers", 0)], "paid"),
                ([subscription("workers_paid", state="Cancelled")], [], "free")):
            self.assertEqual(c.find_plan(subscriptions, policies), plan)

    def test_fees_and_dates_from_subscriptions(self):
        r = build(subscriptions=[subscription("workers_paid", price=5, **DATES), subscription("pro", price=240, frequency="yearly")])
        self.assertEqual((r["fees"], r["period"]["start"], r["period"]["end"], r["period"]["exact"]), (5, "2026-12-05", "2027-01-05", True))

        def pro(name, price, **more):
            return {"rate_plan": {"id": "pro", "public_name": name, "scope": "zone"}, "state": "Paid", "frequency": "monthly", "price": price, **more}
        r = build(subscriptions=[pro("Pro Plan", 25), pro("Pro Plan", 25), pro("Big\u202e", 60, frequency="yearly"), pro("Off", 9, state="Cancelled"), pro("Free", 0)])
        self.assertEqual((r["plan"], r["fees"]), ("free", 50))
        self.assertEqual(r["plans"], [{"name": "Pro Plan", "count": 2, "price": 50, "every": "month"}, {"name": "Big ", "count": 1, "price": 60, "every": "year"}])

    def test_names_are_fetched_only_for_products_in_use(self):
        asked = []
        def cf(*args):
            asked.append(args)
            return {"authenticated": True, "accounts": [{"id": "a" * 32, "name": "A"}]} if args[1] == "whoami" else []
        def graphql(query, variables):
            if query == c.DOMAINS_QUERY:
                return {"zones": []}
            data = next(EMPTY[key] for key, _, q, *_ in c.PRODUCTS if q == query)
            return {"accounts": [{**data, "usage": [row({"queueId": "q"}, billableOperations=3)]} if query == c.QUEUES_QUERY else data]}
        login = {k: getattr(c.Login, k) for k in ("profile", "account", "source", "executable")}
        self.addCleanup(lambda: [setattr(c.Login, k, v) for k, v in login.items()])
        with mock.patch.multiple(c, cf=cf, graphql=graphql, cloudflare_cli=lambda p: "cf", load_cache=dict, save_cache=lambda x: None):
            r = c.collect(c.parse_options([]), [])
        self.assertEqual([s["key"] for s in r["sections"]], ["queues"])
        self.assertEqual({a[0] for a in asked}, {"auth", "billing", "accounts", "zones", "queues"})

    def through_sql(self, answers, plan="auto"):
        """A whole report for a login in the keyring. answers: dataset -> rows, or a Failure. Touching the token fails."""
        asked = []
        def cf(*args):
            asked.append(args)
            if args[1] == "whoami":
                return {"authenticated": True, "accounts": [{"id": "a" * 32, "name": "A"}],
                        "authSource": "OAuth token from /h/.config/cloudflare/config/default.enc"}
            if args[:2] == ("zones", "list"):
                return [{"id": "f" * 32, "name": "a.net"}]
            if args[0] == "sql":
                found = next((rows for name, rows in answers.items() if " %s " % name in args[2]), [])
                if isinstance(found, c.Failure):
                    raise found
                return {"data": found, "rows": len(found), "statistics": {}}
            return PAID if args[1] == "subscriptions" else []
        login = {k: getattr(c.Login, k) for k in ("profile", "account", "source", "executable")}
        self.addCleanup(lambda: [setattr(c.Login, k, v) for k, v in login.items()])
        never = mock.Mock(side_effect=AssertionError("the token is not ours to use"))
        with mock.patch.multiple(c, cf=cf, graphql=never, token=never, cloudflare_cli=lambda p: "cf", load_cache=dict, save_cache=lambda x: None):
            r = c.collect(c.parse_options(["--plan=" + plan]), [])
        never.assert_not_called()
        return r, asked

    def test_a_login_in_the_keyring_goes_through_cf(self):
        day = datetime.now(timezone.utc).strftime("%Y-%m-%d 00:00:00")
        answers = {
            "events.workersInvocations": [{"date": day, "datetimeHour": day, "scriptName": n, "requests": q, "errors": 1, "cpuTimeUs": 2000}
                                          for n, q in (("api", 7), ("pages-worker--1", 3))],
            "events.r2CombinedOperations": [{"bucketName": "b", "requests": 5e6}, {"bucketName": "", "requests": 1}],
            "states.r2CombinedStorage": [{"date": day, "bucketName": "b", "payloadSize": 109e9, "metadataSize": 1e9}],
            "events.d1BackendRequest": [{"date": day, "databaseId": "d", "rowsRead": 4, "rowsWritten": None}],
            "events.durableObjectsInvocations": [{"date": day, "namespaceId": "n", "type": "http", "status": "success", "requests": 9, "errors": 0}],
            "events.httpRequests": [{"date": day, "zoneTag": "f" * 32, "requests": 8, "bytes": 90, "errors": 2}, {"date": day, "zoneTag": "e" * 32, "requests": 1, "bytes": 1, "errors": 0}],
            "states.kvStorage": c.Failure("error", "Cloudflare is busy.")}
        r, asked = self.through_sql(answers)
        self.assertEqual([(s["key"], s["error"]) for s in r["sections"]], [(k, "") for k in ("workers", "r2", "d1", "objects", "domains")])
        self.assertEqual((r["keyring"], r["traffic"], r["requests"], r["errors"]), (True, "workers", 10, 2))
        self.assertEqual([(x["name"], x["detail"]) for x in section(r, "workers")["rows"]], [("api", ""), ("pages-worker--1", "Pages")])
        self.assertAlmostEqual(section(r, "r2")["spend"], 1.5)  # storage only: 5M operations of unknown kind have no price
        self.assertEqual([[v["suffix"] or v["unit"] for v in s["rows"][0]["values"]] for s in (section(r, "r2"), section(r, "objects"), section(r, "domains"))],
                         [["operations", "bytes"], ["count"], ["count", "bytes"]])
        self.assertTrue(section(r, "r2")["note"] and section(r, "objects")["note"])
        self.assertEqual([x["name"] for x in section(r, "domains")["rows"]], ["a.net"])
        for query in [a[2] for a in asked if a[0] == "sql"]:
            self.assertRegex(query, r"^SELECT .* WHERE accountTag = 'a{32}' AND \w+ >= '[\dTZ:-]+'.* GROUP BY .* LIMIT 10000$")

    def test_kv_without_its_storage(self):
        day = datetime.now(timezone.utc).strftime("%Y-%m-%d 00:00:00")
        r, _ = self.through_sql({"events.kvRequests": [{"date": day, "namespaceId": "n", "actionType": "read", "requests": 60e3}],
                                 "states.kvStorage": c.Failure("error", "Cloudflare is busy.")}, plan="free")
        kv = section(r, "kv")
        self.assertEqual((kv["error"], len(kv["rows"][0]["values"]), kv["meters"][0]["share"], kv["meters"][0]["today"]), ("", 2, 0.6, True))
        self.assertIn("storage", kv["note"])

    def test_one_sql_failure_stays_in_its_section(self):
        r, _ = self.through_sql({"events.queuesMessages": c.Denied()})
        self.assertEqual([(s["key"], s["denied"]) for s in r["sections"]], [("queues", True)])

    def test_warns_when_the_period_is_older_than_cf_sql_can_be_trusted_with(self):
        now = datetime(2026, 12, 30, 12, tzinfo=timezone.utc)
        for first, keyring, answer in ((8, True, True), (18, True, False), (8, False, False)):
            with mock.patch.object(c, "period", lambda *_: (datetime(2026, 12, first, tzinfo=timezone.utc), datetime(2027, 1, 8, tzinfo=timezone.utc), True)):
                r = c.build("a" * 32, {}, [], now, PAID, keyring=keyring)
            self.assertEqual((r["daysMissing"], r["truncated"]), (answer, False))

    def test_products_that_need_a_price(self):
        counted = lambda n, **dims: {"dimensions": dims, "count": n}
        held = lambda day, field, n, **dims: {"dimensions": {"date": day, **dims}, "max": {field: n}}
        r = build(vectorize={"usage": [row({"indexName": "a"}, queriedVectorDimensions=150e6)],
                             "stored": [held("2026-12-17", "storedVectorDimensions", 110e6, indexName="a"), held("2026-12-10", "storedVectorDimensions", 9e9, indexName="a")]},
                  browser={"usage": [row({"date": "2026-12-10"}, totalSessionDurationMs=50 * 3600e3)]},
                  stream={"usage": [row({"date": "2026-12-10"}, minutesViewed=2500)]},
                  realtime={"sfu": [row({"date": "2026-12-10"}, egressBytes=900e9)], "turn": [row({"date": "2026-12-10"}, egressBytes=300e9)]},
                  email={"usage": [counted(4000, sendingDomain="a.net"), counted(1000, sendingDomain="b.net")]},
                  hyperdrive={"usage": [counted(7e6, configId="h")]}, analytics={"usage": [counted(80e6, dataset="d")]},
                  objects={"periodic": [row({"namespaceId": "n"}, storageReadUnits=3e6, storageWriteUnits=2e6, storageDeletes=1e6)],
                           "keyValue": [held("2026-12-17", "storedBytes", 6e9), held("2026-12-10", "storedBytes", 90e9)]},
                  names={"hyperdrive": [{"id": "h", "name": "orders"}]})
        # Vectorize: 100M queried past 50M, 100M stored past 10M. Browser Run is the 50 h example in Cloudflare's docs.
        for key, spend in (("vectorize", 1.05), ("browser", 3.60), ("stream", 2.50), ("realtime", 10.0), ("email", 0.70), ("hyperdrive", 0), ("analytics", 0), ("objects", 0.40 + 1.00 + 1.00)):
            self.assertAlmostEqual(section(r, key)["spend"], spend, msg=key)
        self.assertEqual([x["name"] for x in section(r, "realtime")["rows"]], ["SFU", "TURN"])
        self.assertEqual([x["name"] for x in section(r, "hyperdrive")["rows"]], ["orders"])
        self.assertEqual(section(r, "analytics")["headline"][0]["n"], 80e6)
        self.assertEqual([a for a in r["alerts"] if "Hyperdrive" in a or "Analytics" in a], [])

    def test_images_are_billed_by_the_month_and_only_on_their_own_plan(self):
        made = {"images": [{"date": "2026-12-17", "transformations": 8000}, {"date": "2026-12-16", "transformations": 7000}, {"date": "2026-11-30", "transformations": 90e3}],
                "media": [{"date": "2026-12-17", "transformations": 1000}]}
        plan = subscription("images_any", component_values=[{"name": "image_unique_transformations", "value": 1}])
        for subscriptions, spend in ((PAID, 0), (PAID + [plan], 2.0), ([plan], 2.0)):
            s = section(build(subscriptions=subscriptions, images=made), "images")
            self.assertEqual((s["headline"][0]["n"], s["meters"][0]["share"]), (9000, 1.8))
            self.assertAlmostEqual(s["spend"], spend)

    def test_workflow_steps(self):
        used = {"usage": [row({"workflowName": "a"}, allStepCount=600e3), row({"workflowName": "b"}, allStepCount=100e3)]}
        s = section(build(workflows=used), "workflows")
        self.assertEqual([x["name"] for x in s["rows"]], ["a", "b"])
        self.assertAlmostEqual(s["spend"], 1.60)
        free = section(build(subscriptions=[], workflows=used, today={"workflows": {"usage": [row({"workflowName": "a"}, allStepCount=1500)]}}), "workflows")
        self.assertEqual((free["meters"][0]["share"], free["meters"][0]["today"], free["spend"]), (0.5, True, 0))
        day = datetime.now(timezone.utc).strftime("%Y-%m-%d 00:00:00")
        r, _ = self.through_sql({"events.workflows": [{"date": day, "workflowName": "a", "allStepCount": 12}]})
        self.assertEqual([(x["key"], x["headline"][0]["n"]) for x in r["sections"]], [("workflows", 12)])

    def test_pipelines_by_format(self):
        used = {"read": [row({"pipelineId": "p"}, bytesIn=500e9)], "written": [row({"sinkId": "i"}, uncompressedBytesWritten=300e9)]}
        price = lambda sinks, **more: section(build(pipelines={**used, **more}, names={"pipelines": c.plain_names(sinks)}), "pipelines")["spend"]
        iceberg, plain = {"id": "i", "name": "lake", "format": {"type": "parquet"}}, {"id": "j", "name": "logs", "format": {"type": "json"}}
        self.assertAlmostEqual(price([iceberg]), 33.0)  # the example in Cloudflare's docs
        self.assertAlmostEqual(price([]), 33.0)  # unknown format: the dearer price
        self.assertAlmostEqual(price([{**iceberg, "format": {"type": "json"}}]), 18 + 7.5)
        both = [row({"sinkId": k}, uncompressedBytesWritten=100e9) for k in "ij"]
        self.assertAlmostEqual(price([iceberg, plain], written=both), 18 + 150 * 0.045)
        self.assertEqual(c.plain_names(c.plain_names([plain])), [{"id": "j", "name": "logs", "format": "json"}])  # as reread from the cache

    def test_names_are_saved_without_the_rest(self):
        sink = {"id": "i", "name": "lake", "format": {"type": "json", "x": "SECRET"}, "config": {"credentials": {"secret_access_key": "SECRET"}}}
        database = {"id": "h", "name": "orders", "origin": {"host": "SECRET", "user": "SECRET"}, "password": "SECRET"}
        self.assertEqual(c.plain_names([sink, database]), [{"id": "i", "name": "lake", "format": "json"}, {"id": "h", "name": "orders"}])

    def test_those_products_on_workers_free(self):
        usage = {"browser": {"usage": [row({"date": "2026-12-18"}, totalSessionDurationMs=540e3)]},
                 "hyperdrive": {"usage": [{"dimensions": {"configId": "h"}, "count": 50e3}]}}
        r = build(subscriptions=[], today=usage, stream={"usage": [row({"date": "2026-12-10"}, minutesViewed=1000)]},
                  email={"usage": [{"dimensions": {"sendingDomain": "a.net"}, "count": 9000}]}, **usage)
        self.assertEqual([(m["share"], m["today"]) for k in ("browser", "hyperdrive") for m in section(r, k)["meters"]], [(0.9, True), (0.5, True)])
        self.assertEqual(section(r, "email")["meters"], [])
        self.assertAlmostEqual(r["spend"]["total"], 1.0)  # Stream is paid for on any plan

    def test_realtime_and_hyperdrive_with_a_login_in_the_keyring(self):
        day = datetime.now(timezone.utc).strftime("%Y-%m-%d 00:00:00")
        r, _ = self.through_sql({"events.callsTurnUsage": [{"date": day, "egressBytes": 5e9}], "events.hyperdriveEvents": [{"date": day, "configId": "h", "requests": 12}]})
        self.assertEqual([(s["key"], s["headline"][0]["n"], s["error"]) for s in r["sections"]], [("hyperdrive", 12, ""), ("realtime", 5e9, "")])

    def test_which_logins_are_in_the_keyring(self):
        for source, answer in (("OAuth token from /h/.config/cloudflare/config/default.enc", True), ("OAuth token from /h/a b/work.enc", True),
                               ("OAuth token from /h/.config/cloudflare/config/default.json", False),
                               ("CLOUDFLARE_API_TOKEN environment variable", False), ("none", False), ("", False)):
            self.assertEqual(c.in_keyring(source), answer)

    def test_free_plan_uses_todays_limits_and_costs_nothing(self):
        period = {"workers": [worker("2026-12-09", "x", 50e6, cpu=9e15)]}
        r = build(subscriptions=[], workers=period, today={"workers": {"workers": [worker("2026-12-18", "x", 85e3)]}})
        m = section(r, "workers")["meters"]
        self.assertEqual([(x["name"], x["used"], x["included"], x["today"]) for x in m], [("requests", 85e3, 100e3, True)])
        self.assertEqual((r["plan"], r["priced"], r["spend"]["total"], r["requests"]), ("free", True, 0, 50e6))
        self.assertIn("85% of today's free limit", r["alerts"][0])
        self.assertEqual(r["closest"], {"name": "Workers requests", "share": 0.85, "today": True})

    def test_free_plan_still_pays_for_r2(self):
        stored = [{"dimensions": {"date": "2026-12-10", "bucketName": "b", "storageClass": "Standard"}, "max": {"payloadSize": 110e9}}]
        self.assertAlmostEqual(build(subscriptions=[subscription("r2_paid")], r2={"stored": stored})["spend"]["total"], 1.5)

    def test_no_prices_without_a_known_plan(self):
        used = {"workers": [worker("2026-12-09", "x", 50e6)]}
        for r in (build(subscriptions=None, workers=used), build(plan="enterprise", workers=used)):
            m = meter(r, "workers", "requests")
            self.assertEqual((r["priced"], r["spend"]["total"], m["used"], m["share"], r["closest"], r["alerts"]), (False, 0, 50e6, None, None, []))

    def test_pages_functions_share_the_workers_allowance(self):
        data = {"workers": [worker("2026-12-09", "x", 5)], "pages": [row({"date": "2026-12-09", "scriptName": "pages-worker--1"}, requests=7, errors=2)],
                "pageHours": hour(7, 0)}
        r = build(workers=data, names={"workers": [{"name": "site", "production_script_name": "pages-worker--1"}]})
        self.assertEqual(meter(r, "workers", "requests")["used"], 12)
        self.assertEqual([(x["name"], x["detail"], x["errors"], x["path"]) for x in section(r, "workers")["rows"]][0], ("site", "Pages", 2, "pages/view/site"))
        self.assertEqual((r["requests"], r["days"][8]["requests"], r["hours"][-1]["requests"]), (12, 12, 7))

    def test_kv(self):
        usage = [row({"namespaceId": "n", "actionType": a}, requests=q) for a, q in (("read", 12e6), ("write", 2e6), ("delete", 1), ("list", 2))]
        r = build(kv={"usage": usage}, names={"kv": [{"id": "n", "title": "cache"}, {"id": "o", "title": "idle"}]})
        self.assertAlmostEqual(r["spend"]["total"], 2 * 0.50 + 1 * 5.00)
        self.assertEqual([(x["name"], x["values"][0]["n"], x["values"][1]["n"]) for x in section(r, "kv")["rows"]], [("cache", 12e6, 2e6 + 3), ("idle", 0, 0)])

    def test_queues(self):
        r = build(queues={"usage": [row({"queueId": "q"}, billableOperations=3e6)]}, names={"queues": [{"queue_id": "q", "queue_name": "jobs"}]})
        self.assertAlmostEqual(r["spend"]["total"], 0.80)
        self.assertEqual(section(r, "queues")["rows"][0]["name"], "jobs")

    def test_ai_allowance_is_per_day(self):
        # 30k in one day bills 20k; three days of 10k would bill nothing.
        usage = [row({"date": d, "modelId": "m"}, totalNeurons=n) for d, n in (("2026-12-09", 30e3), ("2026-12-10", 9e3), ("2026-12-18", 5e3))]
        r = build(ai={"usage": usage})
        self.assertAlmostEqual(r["spend"]["total"], 0.22)
        self.assertEqual((meter(r, "ai", "neurons")["used"], meter(r, "ai", "neurons")["share"], section(r, "ai")["headline"][0]["n"]), (5e3, 0.5, 44e3))
        self.assertEqual(build(ai={"usage": usage}, subscriptions=[])["spend"]["total"], 0)

    def test_choosing_an_account(self):
        a, b, gone = "a" * 32, "b" * 32, "c" * 32
        both = [{"id": a}, {"id": b}]
        with mock.patch.dict(os.environ, {"CLOUDFLARE_ACCOUNT_ID": ""}):
            self.assertEqual([c.choose_account(x, both) for x in (b, "")], [b, a])
        for invalid in (gone, "--evil"):
            self.assertRaises(c.Failure, c.choose_account, invalid, both)
        self.assertEqual(c.choose_account(gone, []), gone)  # a token that can't list accounts
        self.assertRaises(c.Failure, c.choose_account, "", [])

    def test_options_drop_anything_odd(self):
        o = c.parse_options(["--account=", "--profile=--local", "--plan=gold"])
        self.assertEqual((o.account, o.plan), ("", "auto"))
        with mock.patch.object(c, "cf") as cli:
            self.assertRaises(c.Failure, c.collect, o, [])
            cli.assert_not_called()
        self.assertEqual(c.parse_options(["--profile=work", "--plan=free"]).profile, "work")

    def test_token_only_from_cf_own_folder(self):
        base = os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"), "cloudflare/config")
        self.assertEqual(c.token_path("OAuth token from %s/work.json" % base), base + "/work.json")
        self.assertEqual(c.token_path("OAuth token from %s/../../x.json" % base), "")
        for unknown in ("something new", "none", "", "OAuth token from %s/default.enc" % base):
            self.assertEqual(c.token_path(unknown), "")

    def test_zones_are_asked_for_ten_at_a_time(self):
        asked, real = [], c.graphql
        c.graphql = lambda query, variables: asked.append(len(variables["zones"])) or {"zones": [{"zoneTag": z} for z in variables["zones"]]}
        try:
            self.assertEqual(len(c.fetch_zones("q", [{"id": "%032x" % i} for i in range(23)], "2026-12-08")), 23)
        finally:
            c.graphql = real
        self.assertEqual(asked, [10, 10, 3])

    def test_invalid_cached_zones_do_not_trigger_queries(self):
        with mock.patch.object(c, "graphql") as api:
            for zones in ([{"id": "a" * 32}] * 101, [{"id": "invalid"}]):
                self.assertRaises(c.Failure, c.fetch_zones, "q", zones, "2026-12-08")
            api.assert_not_called()

    def test_signed_out_does_not_reuse_cached_names(self):
        cache = {"a/k": {"at": 0, "list": [{"name": "private"}]}}
        with mock.patch.object(c, "listing", side_effect=c.Failure("signed-out")):
            self.assertRaises(c.Failure, c.named, cache, "a", "k", (("x",), 0, 1), NOW)

    def test_lists_are_read_to_the_last_page(self):
        pages, real = [[{}] * 10, [{}] * 10, [{}] * 4], c.listing
        c.listing = lambda *args: pages[int(args[-1]) - 1]
        try:
            self.assertEqual(len(c.listing_pages(("pages", "list"), 10, 5)), 24)
            self.assertEqual(len(c.listing_pages(("pages", "list"), 10, 2)), 20)
        finally:
            c.listing = real

    def test_names_cache(self):
        calls, real = [], c.listing
        def fake(*args):
            calls.append(args)
            if len(calls) > 1:
                raise c.Failure("offline")
            return [{"id": "1", "name": "n", "secret": "x"}]
        c.listing = fake
        try:
            cache, later = {}, datetime(2026, 12, 19, tzinfo=timezone.utc)
            for when in (NOW, NOW, later):  # fetched, reused, stale but offline
                self.assertEqual(c.named(cache, "a", "k", (("x",), 0, 1), when), [{"id": "1", "name": "n"}])
            self.assertEqual(len(calls), 2)
        finally:
            c.listing = real

    def test_classify(self):
        self.assertEqual(c.classify("fetch failed: ENOTFOUND api.cloudflare.com").status, "offline")
        self.assertEqual(c.classify("You are not logged in. Run cf auth login").status, "signed-out")
        for refusal in ("403 Forbidden", "[10000] Authentication error 403 Forbidden Run cf auth login"):
            self.assertEqual((c.classify(refusal).status, type(c.classify(refusal))), ("error", c.Denied))
        self.assertNotIsInstance(c.classify("500 oops"), c.Denied)
        self.assertEqual(c.classify("Status code: 503 503 Service Unavailable").status, "error")


class Files(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = folder.name
        for change in (mock.patch.dict(os.environ, {"HOME": self.home, "XDG_CACHE_HOME": self.home + "/cache", "XDG_CONFIG_HOME": self.home + "/config"}),
                       mock.patch.object(c.Login, "source", "")):
            change.start()
            self.addCleanup(change.stop)
        self.victim = self.put("victim", "precious")

    def put(self, name, content, mode=0o600):
        path = os.path.join(self.home, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            f.write(content)
        os.chmod(path, mode)
        return path

    def test_writing_replaces_a_link_and_stays_private(self):
        for path, write in ((c.cache_path(), lambda: c.save_cache({"a": 1})), (c.open_path(), lambda: c.save_open("r2"))):
            os.makedirs(os.path.dirname(path))
            os.symlink(self.victim, path)
            os.symlink(self.victim, path + ".new")  # the fixed name used before
            write()
            self.assertFalse(os.path.islink(path))
            self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o600)
            self.assertEqual(sorted(os.listdir(os.path.dirname(path))), sorted([os.path.basename(path), os.path.basename(path) + ".new"]))
        self.assertEqual(pathlib.Path(self.victim).read_text(), "precious")

    def test_reading_refuses_links_pipes_and_big_files(self):
        link, pipe = self.home + "/link", self.home + "/pipe"
        os.symlink(self.victim, link)
        os.mkfifo(pipe)
        for path in (link, pipe, self.home):
            self.assertRaises(OSError, c.read_file, path)
        self.assertEqual(c.read_file(self.victim, 8), "precious")
        self.assertRaises(OSError, c.read_file, self.victim, 7)
        os.chmod(self.victim, 0o622)
        self.assertRaises(OSError, c.read_file, self.victim, private=True)

    def test_a_damaged_cache_is_fetched_again(self):
        good = {"at": NOW.timestamp(), "list": [{"id": "1", "name": "n", "x": 1, "uuid": ["no"]}, 5]}
        self.put("cache/aevv.cloudflare-spend/names.json", json.dumps({"a/k": 5, "b/k": {"at": "x", "list": []}, "c/k": {"at": 1}, "d/k": good}))
        self.assertEqual(c.load_cache(), {"d/k": {"at": NOW.timestamp(), "list": [{"id": "1", "name": "n"}]}})
        for junk in ("[1]", "{", "[" * 100000, "\0"):
            self.put("cache/aevv.cloudflare-spend/names.json", junk)
            self.assertEqual(c.load_cache(), {})

    def test_token(self):
        login = "config/cloudflare/config/default.json"
        path = self.put(login, json.dumps({"oauth_token": "good.token"}))
        self.assertRaises(c.Failure, c.token)  # cf didn't say it used this file
        c.Login.source = "OAuth token from " + path
        self.assertEqual(c.token(), "good.token")
        self.put(login, json.dumps({"oauth_token": "SECRET"}), 0o644)
        self.assertRaises(c.Failure, c.token)
        for bad in ('{"oauth_token": "SECRET\\r\\nX-Other: 1"}', '{"oauth_token": 5}', '["SECRET"]', '{"oauth_token": ""}'):
            self.put(login, bad)
            with self.assertRaises(c.Failure) as failed:
                c.token()
            self.assertNotIn("SECRET", failed.exception.message)

    def test_panel_state(self):
        self.assertEqual(c.show_state(), {"palette": {}, "open": None})
        self.put(".local/state/omarchy/current/theme/colors.toml", 'mode = "dark"\nblue = "#2f7bff"\nred = "<img src=x>"\n')
        c.save_open("r2,nonsense,workers")
        state = c.show_state()
        self.assertEqual(state["palette"], {"blue": "#2f7bff"})
        colors = self.home + "/.local/state/omarchy/current/theme/colors.toml"
        os.rename(colors, self.home + "/theme.toml")
        os.symlink(self.home + "/theme.toml", colors)  # how Omarchy leaves a theme kept in dotfiles
        self.assertEqual(c.show_state()["palette"], {"blue": "#2f7bff"})
        os.unlink(self.home + "/theme.toml")
        os.mkfifo(self.home + "/theme.toml")
        self.assertEqual(c.show_state()["palette"], {})
        self.assertEqual({k for k, v in state["open"].items() if v}, {"r2", "workers"})
        self.assertEqual(set(state["open"]), {p[0] for p in c.PRODUCTS})
        c.save_open("")
        self.assertFalse(any(c.show_state()["open"].values()))


class Limits(unittest.TestCase):
    def test_processes_are_bounded_and_leave_nothing_behind(self):
        with self.assertRaises(c.Failure) as failed:
            c.run(["sh", "-c", "yes"], 10, 100000)
        self.assertEqual(failed.exception.status, "error")
        with tempfile.TemporaryDirectory() as folder:
            began = time.monotonic()  # a grandchild that ignores the polite signal
            script = 'sh -c \'trap "" TERM; echo $$ > %s/pid; while :; do sleep 0.1; done\' & sleep 30' % folder
            self.assertRaises(subprocess.TimeoutExpired, c.run, ["sh", "-c", script], 0.5, 1000)
            self.assertLess(time.monotonic() - began, 5)
            time.sleep(0.2)
            self.assertFalse(os.path.exists("/proc/" + pathlib.Path(folder + "/pid").read_text().strip()))
        self.assertEqual(c.run(["sh", "-c", "echo out; echo err >&2; exit 3"], 5, 100), (3, "out\n", "err\n"))
        self.assertEqual(c.children, set())

    def serve(self, answer):
        """A local stand-in for the API; answer(handler) replies. Returns its address and what it was sent."""
        asked = []

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                self.rfile.read(int(self.headers.get("Content-Length") or 0))
                asked.append(self.headers.get("Authorization"))
                answer(self)
            do_GET = do_POST

            def log_message(self, *args):
                pass
        server = HTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return "http://127.0.0.1:%d/" % server.server_port, asked

    def ask(self, address):
        with mock.patch.object(c, "GRAPHQL", address), mock.patch.object(c, "token", lambda: "SECRET"):
            with self.assertRaises(c.Failure) as failed:
                c.graphql("q", {})
        return failed.exception.status, failed.exception.message

    @staticmethod
    def reply(body, code=200, **headers):
        def answer(handler):
            handler.send_response(code)
            for name, content in headers.items():
                handler.send_header(name, content)
            handler.end_headers()
            try:
                handler.wfile.write(body)
            except OSError:
                pass
        return answer

    def test_the_token_never_follows_a_redirect(self):
        elsewhere, asked = self.serve(self.reply(b"{}"))
        for code in (301, 302, 303, 307, 308):
            address, _ = self.serve(self.reply(b"", code, Location=elsewhere))
            self.assertEqual(self.ask(address), ("error", "Analytics API returned HTTP %d" % code))
        self.assertEqual(asked, [])

    def test_api_diagnostics_stay_private(self):
        address, _ = self.serve(self.reply(b'{"errors":[{"message":"SECRET"}]}'))
        self.assertNotIn("SECRET", self.ask(address)[1])

    def test_refusals_from_the_api(self):
        for body, code in ((b"{}", 403), (b'{"errors":[{"message":"not authorized for that account SECRET"}]}', 200),
                           (b'{"errors":[{"message":"zone does not have access to the path"}]}', 200)):
            self.assertEqual(self.ask(self.serve(self.reply(body, code))[0]), ("error", c.Denied().message))

    def test_odd_answers_are_errors_not_offline(self):
        with mock.patch.object(c, "MAX_BYTES", 1000):
            self.assertEqual(self.ask(self.serve(self.reply(b'"' + b"x" * 2000 + b'"'))[0])[0], "error")
        for body in (b"[]", b"5", b"null", b'{"data": null}', b'{"errors": [5]}', b'{"errors": {"a": 1}}'):
            self.assertEqual(self.ask(self.serve(self.reply(body))[0])[0], "error", body)

    def test_an_absurd_period_is_ignored(self):
        odd = policy("workers", 0)
        odd["current_state"].update(billing_period_start="0001-01-02T00:00:00Z", billing_period_end="9999-12-30T00:00:00Z")
        self.assertEqual(len(build([odd], workers={"workers": [worker("2026-12-09", "x", 5)]})["days"]), 31)

    def test_text_is_plain_and_short(self):
        self.assertEqual(c.text("a\nb\x1b[1m\u202ec"), "a b [1m c")
        self.assertEqual(len(c.text("x" * 1000)), 80)
        r = build(workers={"workers": [worker("2026-12-09", "x" * 5000, 5)]})
        self.assertEqual(section(r, "workers")["rows"][0]["path"], "")
        self.assertEqual(len(c.Failure("error", "x" * 1000).message), 300)


# A cf that is signed in and answers every list with nothing, or as told.
CF = """#!/bin/sh
case "$1 $2" in
  "--help ") test -z "$CLOUDFLARE_API_TOKEN" || exit 2; echo "%s" ;;
  "auth whoami") %s ;;
  "auth login"|"auth create") echo "$@" ;;
  *) echo "[]" ;;
esac
"""
WHO = """echo '{"authenticated": true, "authSource": "CLOUDFLARE_API_TOKEN", "accounts": [{"id": "%s", "name": "<img src=x>"}]}'""" % ("a" * 32)


class WholeRuns(unittest.TestCase):
    """The collector as its own process, with a stand-in cf and no way to reach the network."""
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = folder.name

    def start(self, who, source=None, identity="The Cloudflare CLI", args=()):
        with open(self.home + "/cf", "w") as f:
            f.write(CF % (identity, who))
        os.chmod(self.home + "/cf", 0o755)
        program = path
        if source:
            program = self.home + "/collect"
            with open(program, "w") as f:
                f.write(source)
        # The proxy leads nowhere, so no request can leave this machine.
        env = {"HOME": self.home, "PATH": self.home + ":/usr/bin", "CLOUDFLARE_API_TOKEN": "SECRET", "https_proxy": "http://127.0.0.1:1"}
        return subprocess.Popen([sys.executable, "-I", program, *args], env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)

    def test_unrelated_cf_rejected_before_auth(self):
        for args in ((), ("--login",)):
            out, err = self.start('echo unexpected >&2', identity="Some other CLI", args=args).communicate(timeout=15)
            self.assertIn("not recognized as the Cloudflare CLI", out + err)
            self.assertNotIn("auth login", out + err)

    def test_interactive_login(self):
        for profile, expected in (("", "auth login"), ("default", "auth login"), ("work", "auth create work")):
            out, err = self.start(WHO, args=("--login", "--profile=" + profile)).communicate(timeout=15)
            self.assertEqual((out.strip(), err), (expected, ""))

    def test_cli_diagnostics_stay_private(self):
        out, err = self.start('echo "403 $CLOUDFLARE_API_TOKEN" >&2; exit 1').communicate(timeout=10)
        self.assertEqual(json.loads(out)["status"], "error")
        self.assertNotIn("SECRET", out + err)

    def test_offline(self):
        out, err = self.start(WHO).communicate(timeout=30)
        self.assertEqual((json.loads(out)["status"], err), ("offline", ""))
        self.assertNotIn("SECRET", out)

    def test_the_deadline_ends_a_stuck_run(self):
        source = pathlib.Path(path).read_text().replace("DEADLINE = 120 ", "DEADLINE = 1 ")
        out, err = self.start("echo $$ > %s/pid; sleep 30" % self.home, source).communicate(timeout=10)
        self.assertEqual((json.loads(out)["status"], err), ("offline", ""))
        self.assertFalse(os.path.exists("/proc/" + pathlib.Path(self.home + "/pid").read_text().strip()))

    def test_stopping_it_stops_cf(self):
        run = self.start("echo $$ > %s/pid; sleep 30" % self.home)
        while not (os.path.exists(self.home + "/pid") and pathlib.Path(self.home + "/pid").read_text().strip()):
            time.sleep(0.05)
        run.send_signal(signal.SIGTERM)
        run.communicate(timeout=10)
        self.assertFalse(os.path.exists("/proc/" + pathlib.Path(self.home + "/pid").read_text().strip()))


unittest.main()
