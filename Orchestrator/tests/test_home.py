"""Tests for the overview's `home` block and the rupee cost fields (2026-11-22). No network: agent
states come from fake fetch functions and the USD->INR fetch is mocked.

    cd Orchestrator && .venv\\Scripts\\python.exe -m unittest discover -s tests
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from orchestrator import costs, overview  # noqa: E402

TZ = overview.TZ
NOW = datetime(2026, 11, 22, 20, 5, tzinfo=TZ)          # a Sunday evening


def task(i, title, status="open", priority="P2", due=None, slot=None, risk="", **kw):
    return dict({"id": i, "ref": f"task:{i}", "title": title, "status": status, "priority": priority, "due": due,
                 "slot": slot, "risk": risk}, **kw)


def slot(start, end):
    return {"start": start, "end": end, "label": "x"}


GUARDIAN = {
    "tasks": [
        task("a", "Submit medical", "overdue", "P1", "2026-11-21T12:00:00+05:30",
             slot("2026-11-22T21:30:00+05:30", "2026-11-22T22:00:00+05:30")),
        task("b", "Old call", "overdue", "P1", "2026-10-12", risk="stale"),
        task("c", "Bill split", "overdue", "P2", "2026-11-21"),
        task("d", "Bank form", "overdue", "P3", "2026-11-19"),
        task("e", "Northbridge Bank", "open", "P1", "2026-11-22",
             slot("2026-11-22T20:45:00+05:30", "2026-11-22T21:15:00+05:30")),
        task("f", "northbridge", "open", "P3", "2026-11-22"),
        task("g", "Yearbook", "open", "P1", "2026-11-22",
             slot("2026-11-23T09:00:00+05:30", "2026-11-23T10:00:00+05:30")),
        task("h", "Quiz email", "open", "P2", "2026-11-23", list="College"),
        task("i", "Prep northbridge", "open", "P1", "2026-11-25"),
        task("j", "Far away", "open", "P2", "2026-12-20"),
        task("k", "Undated", "open", "P2", None),
        task("l", "Done thing", "done", "P1", "2026-11-22"),
        task("m", "Morning slot", "open", "P2", None, slot("2026-11-22T09:00:00+05:30", "2026-11-22T09:30:00+05:30")),
    ],
    "mail": [
        {"ref": "mail:1", "from": "Careers Office", "subject": "Case Quest", "received": "2026-11-22T12:51:00+05:30",
         "preview": "x" * 200, "important": False, "label": "Fyi", "priority": "P3", "feedback": "", "pinned": False},
        {"ref": "mail:2", "from": "no-reply@bank.example", "sender_org": "NB", "subject": "Invitation",
         "received": "2026-11-22T09:00+05:30", "important": True, "label": "Action", "priority": "P1",
         "feedback": "done", "preview": ""},
        {"ref": "mail:3", "from": "Old", "subject": "Yesterday", "received": "2026-11-21T23:59:00+05:30"},
        {"ref": "mail:4", "from": "Jane Doe <jane@x.com>", "subject": "Early", "received": "2026-11-22T00:10:00+05:30"},
    ],
    "pinned": [
        {"ref": "mail:2", "from": "Northbridge Bank", "subject": "Invitation", "received": "2026-11-22T09:00+05:30",
         "pinned": True},
        {"ref": "mail:9", "from": "Pinned long ago", "subject": "Keep", "received": "2026-11-10T09:00+05:30",
         "pinned": True},
        {"ref": "mail:8", "from": "Pinned today", "addr": "p@x.com", "subject": "Pin", "received": "2026-11-22T15:00+05:30",
         "pinned": True},
    ],
}

ACADEMIC = {"assignments": [
    {"course": "MKTG", "title": "Simulation 1", "status": "pending", "due": "2026-11-24T10:15:00+05:30",
     "ref": "assess:MKTG:sim1"},
    {"course": "MKTG", "title": "Simulation 2", "status": "pending", "due": "2026-12-03T10:15:00+05:30", "ref": "s2"},
    {"course": "FINC", "title": "Milestone 1", "status": "submitted", "due": "2026-11-23T08:00:00+05:30", "ref": "m1"},
    {"course": "OPER", "title": "Mid-term", "status": "pending", "due": None, "ref": "mid"},
    {"course": "ACCT", "title": "Quiz", "status": "pending", "due": "2026-11-23T23:59:00+05:30", "ref": "q"},
    {"course": "ACCT", "title": "Past", "status": "pending", "due": "2026-11-22T10:00:00+05:30", "ref": "p"},
    {"course": "ACCT", "title": "Muted", "status": "pending", "due": "2026-11-23T10:00:00+05:30", "ref": "mu",
     "muted": True},
]}


def stock(sym, name, chg, last_date="2026-11-20", at="2026-11-21T02:30:00+05:30"):
    return {"symbol": sym, "name": name, "chg_pct": chg, "last_date": last_date, "now": {"at": at, "chg_pct": chg}}


EQUITY = {
    "markets": {
        "india": {"stocks": [stock("ITC", "ITC", -0.63, at="2026-11-20T15:28:10+05:30"),
                             stock("HDFCBANK", "HDFC Bank", 2.94), stock("VBL", "Varun Beverages", 3.5)]},
        "us": {"stocks": [stock("NVDA", "Nvidia", -14.01), stock("META", "Meta Platforms", -5.93),
                          stock("AMZN", "Amazon", -4.1), stock("MSFT", "Microsoft", -2.77),
                          stock("NFLX", "Netflix", None)]},
    },
    "pings": [
        {"at": "2026-11-22T16:37:09+05:30", "symbol": "NVDA", "title": "Nvidia CEO resigns", "impact": "negative",
         "priority": "high"},
        {"at": "2026-11-21T20:47:10+05:30", "symbol": "NVDA", "title": "Yesterday's news", "impact": "negative",
         "priority": "high"},
        {"at": "2026-11-22T10:00:00+05:30", "symbol": "MSFT", "title": "Stock news update", "priority": "low"},
        {"at": "2026-11-22T11:00:00+05:30", "symbol": "ITC", "title": "ITC wins big contract", "impact": "positive"},
    ],
    "day_alerts": {"2026-11-22": {"NVDA": ["Nvidia CEO resigns"], "ITC": ["ITC wins big contract"]},
                   "2026-11-21": {"MSFT": ["Old alert"]}},
}

STATES = {8781: GUARDIAN, 8782: {"roles": []}, 8783: ACADEMIC, 8784: EQUITY}


class Tasks(unittest.TestCase):
    def setUp(self):
        self.t = overview.home_tasks(GUARDIAN, NOW)

    def test_overdue(self):
        o = self.t["overdue"]
        self.assertEqual([x["title"] for x in o], ["Submit medical", "Bill split", "Bank form", "Old call"])
        self.assertEqual(o[0], {"title": "Submit medical", "ref": "task:a", "priority": "P1", "due": "2026-11-21",
                                "when": "1 day", "at": "2026-11-22T21:30:00+05:30", "list": ""})
        self.assertEqual(o[2]["when"], "3 days")

    def test_today(self):
        d = self.t["today"]
        self.assertEqual([x["title"] for x in d], ["Morning slot", "Northbridge Bank", "Yearbook", "northbridge"])
        self.assertEqual([x["when"] for x in d], ["09:00–09:30", "20:45–21:15", "Today", "Today"])
        self.assertEqual(d[0]["due"], "")

    def test_next(self):
        # design note: a task shows in one section only (Northbridge Bank / Yearbook stay in Today,
        # Submit medical in Overdue, even though they have slots later)
        n = self.t["next"]
        self.assertEqual([x["title"] for x in n], ["Quiz email", "Prep northbridge"])
        self.assertEqual([x["when"] for x in n], ["Tomorrow", "Wed 25 Nov"])
        self.assertEqual(n[0]["list"], "College")
        self.assertEqual(n[0]["at"], "")
        listed = [x["ref"] for k in ("overdue", "today", "next") for x in self.t[k]]
        self.assertEqual(len(listed), len(set(listed)))

    def test_after_today_is_false_only_when_nothing_is_due_or_booked_later(self):
        self.assertTrue(self.t["after_today"])
        for t, later in ((task("a", "Now", "open", "P1", "2026-11-22"), False),
                         (task("b", "Old", "overdue", "P1", "2026-11-01"), False),
                         (task("c", "In ten days", "open", "P1", "2026-12-02"), True)):
            self.assertIs(overview.home_tasks({"tasks": [t]}, NOW)["after_today"], later, t["title"])

    def test_late_label(self):
        self.assertEqual([overview._late_label(d) for d in (0, 1, 2, 41)], ["Today", "1 day", "2 days", "41 days"])

    def test_caps_and_empty(self):
        many = {"tasks": [task(str(i), f"T{i}", "overdue", "P1", "2026-11-01") for i in range(20)]}
        self.assertEqual(len(overview.home_tasks(many, NOW)["overdue"]), 8)
        self.assertEqual(overview.home_tasks(None, NOW), {"overdue": [], "today": [], "next": []})


class Mail(unittest.TestCase):
    def setUp(self):
        p = mock.patch.object(overview, "_notes", return_value=None)
        p.start()
        self.addCleanup(p.stop)

    def test_important_only(self):
        """design note: the homepage lists only important mail; the rest is counted."""
        self.assertEqual([x["ref"] for x in overview.home_mail(GUARDIAN, NOW)], ["mail:2"])
        self.assertEqual(overview.home_mail_other(GUARDIAN, NOW), 3)
        self.assertEqual([x["ref"] for x in overview.home_mail_rest(GUARDIAN, NOW)], ["mail:8", "mail:1", "mail:4"])
        st = {"mail": [{"ref": "mail:a", "subject": "s", "received": "2026-11-22T10:00:00+05:30", "important": True,
                        "feedback": "not important"},
                       {"ref": "mail:b", "subject": "s", "received": "2026-11-22T11:00:00+05:30", "priority": "P2"}]}
        self.assertEqual([x["ref"] for x in overview.home_mail(st, NOW)], ["mail:b"])

    def test_snoozed_or_muted_leave(self):
        class N:
            @staticmethod
            def snoozed(ref, now):
                return "2026-11-23T09:00:00+05:30" if ref == "mail:b" else None

            @staticmethod
            def muted(ref):
                return ref == "mail:c"
        st = {"mail": [{"ref": f"mail:{x}", "subject": "s", "received": "2026-11-22T10:00:00+05:30", "important": True}
                       for x in "abc"] + [{"ref": "mail:d", "subject": "s", "received": "2026-11-22T10:00:00+05:30"}]}
        with mock.patch.object(overview, "_notes", return_value=N):
            self.assertEqual([x["ref"] for x in overview.home_mail(st, NOW)], ["mail:a"])
            self.assertEqual(overview.home_mail_other(st, NOW), 1)

    def test_today_only_open_first_no_addresses(self):
        m = overview.mail_today(GUARDIAN, NOW)
        self.assertEqual([x["ref"] for x in m], ["mail:8", "mail:1", "mail:4", "mail:2"])
        self.assertNotIn("@", json.dumps([x["sender"] for x in m]))
        by = {x["ref"]: x for x in m}
        self.assertEqual(by["mail:2"]["sender"], "NB")
        self.assertEqual(by["mail:4"]["sender"], "Jane Doe")
        self.assertTrue(by["mail:2"]["pinned"] and by["mail:2"]["handled"] and by["mail:2"]["important"])
        self.assertTrue(by["mail:8"]["pinned"])
        self.assertFalse(by["mail:1"]["pinned"] or by["mail:1"]["handled"])
        self.assertEqual(len(by["mail:1"]["preview"]), 161)
        self.assertEqual(by["mail:2"]["received"], "2026-11-22T09:00:00+05:30")
        self.assertEqual(set(m[0]), {"received", "subject", "sender", "preview", "important", "label", "priority",
                                     "handled", "pinned", "ref", "away"})

    def test_cap(self):
        st = {"mail": [{"ref": f"mail:{i}", "subject": "s", "received": f"2026-11-22T{i:02d}:00:00+05:30", "important": True}
                       for i in range(20)]}
        m = overview.home_mail(st, NOW)
        self.assertEqual(len(m), 15)
        self.assertEqual(m[0]["ref"], "mail:19")


class Academic(unittest.TestCase):
    def test_due_within_7_days(self):
        a = overview.home_academic(ACADEMIC, NOW)
        self.assertEqual([x["ref"] for x in a], ["q", "assess:MKTG:sim1"])
        self.assertEqual(a[0], {"title": "Quiz", "course": "ACCT", "due": "2026-11-23T23:59:00+05:30",
                                "when": "Tomorrow 23:59", "ref": "q"})
        self.assertEqual(a[1]["when"], "Tue 24 Nov 10:15")


class Equity(unittest.TestCase):
    def test_selection_and_order(self):
        e = overview.home_equity(EQUITY, NOW)
        self.assertEqual([x["symbol"] for x in e], ["NVDA", "META", "AMZN", "VBL", "ITC"])
        nv = e[0]
        self.assertEqual(nv, {"symbol": "NVDA", "name": "Nvidia", "market": "us", "chg_pct": -14.01,
                              "title": "Nvidia CEO resigns", "level": "bad", "ts": "2026-11-22T16:37:09+05:30",
                              "ref": "stock:NVDA"})
        self.assertEqual((e[1]["title"], e[1]["level"], e[1]["ts"]),
                         ("Down 5.9% on Fri", "bad", "2026-11-21T02:30:00+05:30"))
        self.assertEqual((e[3]["title"], e[3]["level"], e[3]["market"]), ("Up 3.5% on Fri", "good", "india"))
        # ITC: a day alert today (its ping isn't high priority, but the alert is), positive news, small move
        self.assertEqual((e[4]["title"], e[4]["level"], e[4]["ts"]),
                         ("ITC wins big contract", "good", "2026-11-22T11:00:00+05:30"))

    def test_today_label_and_none(self):
        st = {"markets": {"india": {"stocks": [stock("X", "X Ltd", -3.04, last_date="2026-11-22")]}}}
        self.assertEqual(overview.home_equity(st, NOW)[0]["title"], "Down 3.0% today")
        quiet = {"markets": {"us": {"stocks": [stock("MSFT", "Microsoft", -2.77), stock("NFLX", "Netflix", None)]}}}
        self.assertEqual(overview.home_equity(quiet, NOW), [])
        self.assertEqual(overview.home_equity(None, NOW), [])
        for st, want in ((None, True), ({}, True), ({"markets": {}}, True), (quiet, False)):      # "No big moves" only when it looked
            self.assertIs(overview.home({"equity": st}, NOW)["equity_waiting"], want)
        self.assertEqual(overview._count([{"id": "1", "ts": "t", "agent": "equity", "kind": "ping", "channels": [], "unsent": True}])["pings"], 1)


class HomeBlock(unittest.TestCase):
    def test_broken_state_never_breaks(self):
        bad = {"tasks": "oops", "mail": [1, None], "assignments": 5}
        h = overview.home({"guardian": bad, "academic": {"assignments": [{"due": object()}]},
                           "equity": {"markets": ["x"]}}, NOW, 90.0)
        self.assertEqual(set(h), {"tasks", "mail", "mail_other", "mail_rest", "academic", "equity", "equity_waiting", "usd_inr"})
        self.assertEqual(h["usd_inr"], 90.0)
        self.assertEqual(h["mail"], [])


class Rupees(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.fx = Path(self.tmp.name) / "fx.json"
        self.p = [mock.patch.object(costs, "FX_FILE", self.fx),
                  mock.patch.dict(costs._fx_tried, {"day": None, "at": 0.0})]
        for p in self.p:
            p.start()

    def tearDown(self):
        for p in self.p:
            p.stop()
        self.tmp.cleanup()

    def test_fetch_once_a_day_and_cache(self):
        calls = []
        f = lambda: calls.append(1) or 92.66   # noqa: E731
        self.assertEqual(costs.usd_inr(NOW, f), (92.66, "2026-11-22"))
        self.assertEqual(costs.usd_inr(NOW, f), (92.66, "2026-11-22"))
        self.assertEqual(len(calls), 1)
        self.assertEqual(json.loads(self.fx.read_text())["date"], "2026-11-22")

    def test_fallbacks(self):
        self.assertEqual(costs.usd_inr(NOW, lambda: None), (88.0, None))
        self.fx.write_text(json.dumps({"rate": 91.5, "date": "2026-11-20"}))
        costs._fx_tried.update(day=None, at=0.0)
        boom = mock.Mock(side_effect=OSError("offline"))
        self.assertEqual(costs.usd_inr(NOW, boom), (91.5, "2026-11-20"))
        self.assertEqual(costs.usd_inr(NOW, boom), (91.5, "2026-11-20"))
        self.assertEqual(boom.call_count, 1)                   # not retried on every overview

    def test_summary_rupee_fields(self):
        rows = [{"at": "2026-11-22T10:00:00+05:30", "agent": "guardian", "usd": 0.1},
                {"at": "2026-11-05T10:00:00+05:30", "agent": "guardian", "usd": 0.2},
                {"at": "2026-11-22T11:00:00+05:30", "agent": "equity", "usd": 0.05}]
        with mock.patch.object(costs, "usage", return_value=rows):
            s = costs.summary(NOW, {"guardian": 2}, {"guardian": 4, "equity": 0}, (90.0, "2026-11-22"))
        self.assertEqual((s["today_usd"], s["today_inr"], s["month_inr"]), (0.15, 13.5, 31.5))
        self.assertEqual((s["per_handled_today_inr"], round(s["per_handled_month_inr"], 1)), (6.75, 7.9))
        self.assertEqual((s["usd_inr"], s["usd_inr_as_of"], s["currency"]), (90.0, "2026-11-22", "USD"))
        g = next(a for a in s["agents"] if a["id"] == "guardian")
        self.assertEqual((g["today_inr"], g["month_inr"], g["per_handled_today_inr"], g["per_handled_month_inr"]),
                         (9.0, 27.0, 4.5, 6.75))
        e = next(a for a in s["agents"] if a["id"] == "equity")
        self.assertEqual((e["today_inr"], e["per_handled_today_inr"], e["per_handled_month_inr"]), (4.5, None, None))
        for k in ("today_usd", "month_usd", "per_handled_today", "per_handled_month"):
            self.assertIn(k, s)                                # the dollar fields stay (contract)


class RunningCostsOnly(unittest.TestCase):
    """design note: the websites show only what running the agents cost, never testing."""

    def test_testing_calls_are_left_out(self):
        def row(at, agent, call, usd, **extra):
            return {"at": at, "agent": agent, "call": call, "in": 100, "out": 10, "usd": usd, **extra}
        rows = [row("2026-11-22T10:00:00+05:30", "equity", "judge", 0.10),              # running
                row("2026-11-22T10:01:00+05:30", "modeltest", "mail", 1.0),             # a model comparison
                row("2026-11-22T10:02:00+05:30", "equity", "brief", 1.0, test=True),    # tagged when run
                row("2026-11-22T10:03:00+05:30", "equity", "update_theses", 1.0),       # listed afterwards
                row("2026-11-22T10:03:00+05:30", "guardian", "mail", 0.20)]             # same second, running
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        listed = Path(tmp.name) / "test_runs.json"
        listed.write_text(json.dumps({"rows": [{"at": "2026-11-22T10:03:00+05:30", "agent": "equity",
                                                "call": "update_theses", "why": "hand-run check"}]}))
        with mock.patch.object(costs, "usage", return_value=rows), \
                mock.patch.object(costs, "TEST_RUNS", listed, create=True):
            s = costs.summary(NOW, {}, {}, (100.0, "2026-11-22"))
        self.assertEqual((s["today_inr"], s["month_inr"]), (30.0, 30.0))
        per = {a["id"]: (a["month_inr"], a["calls_month"]) for a in s["agents"] if a["calls_month"]}
        self.assertEqual(per, {"equity": (10.0, 1), "guardian": (20.0, 1)})


    def test_wrapper_tags_calls_made_while_testing(self):
        sys.path.insert(0, str(costs.SHARED / "claude"))
        import claudekit
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        log = Path(tmp.name) / "usage.jsonl"
        with mock.patch.object(claudekit, "USAGE", log), mock.patch.dict(os.environ):
            os.environ.pop("CLAUDEKIT_TEST", None)
            claudekit.log_usage("equity", "judge", claudekit.HAIKU, 100, 10)
            os.environ["CLAUDEKIT_TEST"] = "1"
            claudekit.log_usage("equity", "judge", claudekit.HAIKU, 100, 10)
        self.assertEqual([json.loads(ln).get("test") for ln in log.read_text().splitlines()], [None, True])

    def test_budget_ping_never_states_the_amount_spent(self):
        """The ping shows on the website, and the amount behind it includes testing."""
        sys.path.insert(0, str(costs.SHARED / "claude"))
        import claudekit
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        sent = []

        def now_thread(target=None, **kw):
            return mock.Mock(start=target)
        with mock.patch.object(claudekit, "BUDGET_STATE", Path(tmp.name) / "b.json"), \
                mock.patch.object(claudekit, "_btold", set()), mock.patch.dict(os.environ), \
                mock.patch.object(claudekit.threading, "Thread", now_thread), \
                mock.patch("urllib.request.urlopen", lambda req, **kw: sent.append(json.loads(req.data)) or mock.Mock()):
            os.environ.pop("CLAUDEKIT_NO_PING", None)
            for level in ("warn", "optional", "routine", "hard"):
                claudekit._heads_up(level, 327.6, claudekit.DEFAULT_BUDGET)
        self.assertEqual(len(sent), 4)
        for p in sent:
            self.assertNotIn("328", p["title"] + p["body"])
            self.assertTrue(p["title"].startswith("Claude budget"))
        self.assertEqual(len({p["title"] for p in sent}), 4)


class Build(unittest.TestCase):
    def test_overview_has_home_and_rupees(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        with mock.patch.object(costs, "FX_FILE", Path(tmp.name) / "fx.json"), \
                mock.patch.dict(costs._fx_tried, {"day": None, "at": 0.0}), \
                mock.patch.object(costs, "fetch_usd_inr", return_value=92.5):
            ov = overview.build(NOW, fetch=lambda port: STATES.get(port))
        h = ov["home"]
        self.assertEqual(h["usd_inr"], 92.5)
        self.assertEqual(h["tasks"]["overdue"][0]["title"], "Submit medical")
        self.assertEqual(h["academic"], [])   # no Academic agent in this copy
        self.assertEqual(h["equity"][0]["symbol"], "NVDA")
        self.assertEqual(ov["costs"]["usd_inr"], 92.5)
        for k in ("version", "agents", "needs_you", "totals", "health", "costs", "spoken_summary"):
            self.assertIn(k, ov)

    def test_offline_agents(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        with mock.patch.object(costs, "FX_FILE", Path(tmp.name) / "fx.json"), \
                mock.patch.dict(costs._fx_tried, {"day": None, "at": 0.0}), \
                mock.patch.object(costs, "fetch_usd_inr", return_value=None):
            ov = overview.build(NOW, fetch=lambda port: None)
        self.assertEqual(ov["home"], {"tasks": {"overdue": [], "today": [], "next": []}, "mail": [], "mail_other": 0, "mail_rest": [],
                                      "academic": [], "equity": [], "equity_waiting": True, "usd_inr": 88.0})
        self.assertIsNone(ov["costs"]["usd_inr_as_of"])


if __name__ == "__main__":
    unittest.main()
