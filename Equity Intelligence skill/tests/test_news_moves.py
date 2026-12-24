"""design note: "Jensen Huang returned, stock went up 30%. I didn't get a news for that."
The reinstatement headlines were copied as the "same story" as an old downgrade (through a chain of look-alikes
sharing only "nvidia", "stock", "jensen", "huang"), so they were never judged. These tests cover the stricter
same_story(), twin copying only from recent Claude-judged headlines, a reversal being NEW news, and the price-move
safety net (8% or more in a session pings once, counts toward a design rule's cap, obeys a design rule's mutes).
Temp state and caches; Claude, the hub and the ledger are fakes.

    .venv\\Scripts\\python -I -m unittest discover -s tests -t tests
"""
import json
import shutil
import sys
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent)); import _sandbox  # noqa: E402,E702  no real data, network or key
from equity import core  # noqa: E402
FIX = Path(__file__).resolve().parent / "fixtures"     # made-up settings, never the owner's config.json
core.CONFIG = FIX / "config.json"

notes = core.notes
agentlive = core.agentlive
notes.FILE = Path(tempfile.mkdtemp(prefix="equity-notes-")) / "notes.json"    # never the owner's real store
NOW = datetime(2026, 11, 23, 20, 50, tzinfo=ZoneInfo("Asia/Kolkata"))           # 10:20 New York, US open
NM = core.name_words("NVDA", "Nvidia")
US = {"name": "US", "currency": "USD", "tz": "America/New_York"}
CFG = {"move_alert_pct": 8, "move_skip_after_news_hours": 6, "max_alerts_per_stock_per_day": 3,
       "notify_within_hours": 3, "max_live_pings_per_cycle": 3, "fast_model": "haiku", "model": "opus",
       "judge_every_min": 30,
       # the ping rules of 2026-11-20 to 12-02, which a design rule turned off by default; config brings them back
       "live_news_pings": "big", "research_pings": True, "move_pings": True, "digests": False}


def nvda(pct=33.71, day="2026-11-23", price=167.85):
    return {"symbol": "NVDA", "name": "Nvidia", "last": price, "last_date": day, "chg_pct": pct,
            "now": {"at": NOW.isoformat(), "freshness": "live", "price": price, "chg_pct": pct}}


def item(nid, title, hours_ago=0.2, sym="NVDA"):
    return {"id": nid, "symbol": sym, "company": "Nvidia", "at": (NOW - timedelta(hours=hours_ago)).isoformat(),
            "source": "Reuters", "title": title, "url": f"https://news/{nid}"}


class SameStory(unittest.TestCase):
    def test_reinstatement_is_not_the_old_downgrade(self):
        self.assertFalse(core.same_story("Nvidia reinstates Jensen Huang as CEO, igniting tech surge",
                                         "NVIDIA (NASDAQ:NVDA) Stock Falls 3.3% Following Analyst Downgrade", NM))
        self.assertFalse(core.same_story("Why Did Nvidia Stock Fall 39%?",
                                         "NVIDIA (NASDAQ:NVDA) Stock Falls 3.3% Following Analyst Downgrade", NM))
        self.assertFalse(core.same_story("Nvidia Stock Soars as Jensen Huang Returns as CEO",
                                         "Here's How Much Nvidia Stock Is Worth Without Jensen Huang, According to Dan Ives", NM))

    def test_reversal_is_new_news(self):
        self.assertFalse(core.same_story("Jensen Huang is back as Nvidia CEO",
                                         "Nvidia (NVDA) CEO Jensen Huang Resigned As The SEC Opened An Accounting Probe", NM))
        self.assertFalse(core.same_story("Nvidia shares surge on new chip order", "Nvidia shares plunge on chip order", NM))

    def test_two_outlets_same_event_still_match(self):
        self.assertTrue(core.same_story("Nvidia reinstates Jensen Huang as CEO, stock rockets",
                                        "Nvidia reinstates Jensen Huang as CEO, igniting tech surge", NM))
        self.assertTrue(core.same_story("Maple Leaf signs new hotel in Goa", "Maple Leaf Hotels signs Goa hotel deal",
                                        core.name_words("MAPLELEAF", "Maple Leaf Hotels")))


class Base(unittest.TestCase):
    def setUp(self):
        notes.FILE.write_text(json.dumps({"notes": {}, "mutes": {}, "snoozes": {}}), encoding="utf-8")
        self.tmp = Path(tempfile.mkdtemp())
        self.sent, self.lines, self.asks = [], [], []
        self.p = [mock.patch.object(core, "FLAGS", agentlive.Flags(self.tmp / "owner_flags.json")),
                  mock.patch.object(core, "STATE", self.tmp / "state.json"),
                  mock.patch.object(core, "JUDGED", self.tmp / "judged.json"),
                  mock.patch.object(core, "THESES", self.tmp / "theses.json"),
                  mock.patch.object(core, "DIGESTS", self.tmp / "digests.json"),
                  mock.patch.object(core, "READS", self.tmp / "research_reads.json"),
                  mock.patch.object(core, "cfg", return_value=CFG),
                  mock.patch.object(core, "notify", side_effect=lambda *a, **k: self.sent.append((a, k)) or {"ok": True}),
                  mock.patch.object(agentlive.ledger, "record", side_effect=lambda *a, **k: self.lines.append((a, k))),
                  mock.patch.object(core.ledger, "record", side_effect=lambda *a, **k: self.lines.append((a, k))),
                  mock.patch.object(core, "now", return_value=NOW)]
        for p in self.p:
            p.start()
        core._ALERTED.clear()

    def tearDown(self):
        for p in self.p:
            p.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)


class JudgeTwins(Base):
    def fake_ask(self, verdict):
        def f(sys_, user, schema, **k):
            self.asks.append((sys_, user))
            ids = [ln.split("id=")[1].split(" ")[0] for ln in user.splitlines() if ln.startswith("- id=")]
            return {"items": [dict(verdict, id=i) for i in ids]}
        return f

    def test_reinstatement_goes_to_claude_not_copied(self):
        core.save(core.JUDGED, {
            "old1": {"material": True, "big": False, "impact": "negative", "why": "downgrade", "summary": "",
                     "repeat": False, "symbol": "NVDA", "title": "NVIDIA (NASDAQ:NVDA) Stock Falls 3.3% Following Analyst Downgrade"},
            "old2": {"material": True, "big": False, "impact": "negative", "why": "downgrade", "summary": "", "repeat": False,
                     "symbol": "NVDA", "title": "Nvidia reinstates Jensen Huang as CEO, stock rockets",
                     "at": (NOW - timedelta(hours=1)).isoformat(), "dup_of": "old1"},
            "junk": {"material": False, "big": False, "impact": "neutral", "why": "", "summary": "", "symbol": "NVDA",
                     "title": "Is AMD the Stock to Buy With Nvidia in Limbo?", "skipped": "filter",
                     "at": (NOW - timedelta(hours=1)).isoformat()}})
        big = {"material": True, "big": True, "impact": "positive", "why": "CEO returns", "repeat": False,
               "summary": "Nvidia reinstated Jensen Huang as CEO.\nRemoves the leadership overhang."}
        with mock.patch.object(core, "ask", side_effect=self.fake_ask(big)):
            v = core.judge([item("new1", "Nvidia reinstates Jensen Huang as CEO, igniting tech surge"),
                            item("new2", "Nvidia's stock retraces more than one-third of its selloff with Huang's reinstatement")])
        self.assertEqual(len(self.asks), 1)
        self.assertIn("is NEW news", self.asks[0][0])
        self.assertIn("reinstated is a CEO change", self.asks[0][0])
        for nid in ("new1", "new2"):
            self.assertTrue(v[nid]["big"])
            self.assertNotIn("dup_of", v[nid])
            self.assertEqual(v[nid]["impact"], "positive")
            self.assertTrue(v[nid]["at"])

    def test_recent_twin_still_copies_without_a_call(self):
        core.save(core.JUDGED, {"a1": {"material": True, "big": True, "impact": "positive", "why": "CEO returns",
                                       "summary": "x\ny", "repeat": False, "symbol": "NVDA",
                                       "title": "Nvidia reinstates Jensen Huang as CEO, stock rockets",
                                       "at": (NOW - timedelta(hours=1)).isoformat()}})
        with mock.patch.object(core, "ask", side_effect=AssertionError("no call")):
            v = core.judge([item("b1", "Nvidia reinstates Jensen Huang as CEO, igniting tech surge")])
        self.assertEqual(v["b1"]["dup_of"], "a1")
        self.assertTrue(v["b1"]["big"])

    def test_old_twin_does_not_count(self):
        core.save(core.JUDGED, {"a1": {"material": True, "big": False, "impact": "negative", "why": "x", "summary": "",
                                       "repeat": False, "symbol": "NVDA",
                                       "title": "Nvidia reinstates Jensen Huang as CEO, stock rockets",
                                       "at": (NOW - timedelta(days=5)).isoformat()}})
        with mock.patch.object(core, "ask", side_effect=self.fake_ask({"material": True, "big": True, "impact": "positive",
                                                                       "why": "w", "summary": "s\nt", "repeat": False})):
            v = core.judge([item("b1", "Nvidia reinstates Jensen Huang as CEO, igniting tech surge")])
        self.assertNotIn("dup_of", v["b1"])


class MoveNet(Base):
    def run_moves(self, stocks, items=(), verdicts=None, pings=None, da=None, moved=None):
        self.da = da if da is not None else {}
        self.moved = moved if moved is not None else {}
        self.pings = pings if pings is not None else []
        return core.move_alerts("us", US, {"stocks": stocks}, list(items), verdicts or {}, NOW, self.da, self.pings,
                                self.moved, [], 3)

    def test_big_move_pings_once_with_best_headline(self):
        its = [item("h1", "Nvidia reinstates Jensen Huang as CEO, igniting tech surge", 0.1),
               item("h2", "Nvidia Stock Is About 5% of a Fund", 0.05),
               item("h3", "Top gainers today: Nvidia", 0.01)]
        out = self.run_moves([nvda()], its, {"h1": {"material": True, "big": True}})
        self.assertEqual(len(out), 1)
        (a, k), = self.sent
        self.assertEqual(a[0], "move:NVDA:2026-11-23")
        self.assertTrue(a[2].startswith("NVDA +33.7% today: Nvidia reinstates Jensen Huang as CEO"))
        self.assertIn("+33.7% vs the previous close", a[3])
        self.assertIn("not advice", a[3])
        self.assertEqual(a[4], "https://news/h1")
        self.assertEqual(k["ref"], "stock-news:NVDA:move-2026-11-23")
        self.assertEqual(out[0]["impact"], "positive")
        self.assertEqual(len(self.da["NVDA"]), 1)                 # counts as one of the day's 3
        self.assertIn("NVDA", core._ALERTED)
        out2 = core.move_alerts("us", US, {"stocks": [nvda()]}, its, {}, NOW + timedelta(minutes=15), self.da,
                                self.pings + out, self.moved, [], 3)
        self.assertEqual((out2, len(self.sent)), ([], 1))         # once a session

    def test_no_headline_still_pings_with_move_only(self):
        out = self.run_moves([nvda(pct=-9.2, price=120.0)])
        self.assertEqual(len(out), 1)
        a, k = self.sent[0]
        self.assertEqual(a[2], "NVDA -9.2% today")
        self.assertIn("No company headline found yet.", a[3])
        self.assertEqual(out[0]["impact"], "negative")

    def test_headline_pointing_the_other_way_is_not_used(self):
        its = [item("b1", "Falling Estimates And Rising Share Count Cloud AST SpaceMobile's Path", 2, sym="NVDA"),
               item("b2", "Nvidia shares slump on probe fears", 1)]
        self.run_moves([nvda(pct=14.1)], its, {"b1": {"material": True, "impact": "negative"}})
        self.assertEqual(self.sent[0][0][2], "NVDA +14.1% today")

    def test_small_or_stale_moves_stay_quiet(self):
        self.assertEqual(self.run_moves([nvda(pct=7.9)]), [])
        self.assertEqual(self.run_moves([nvda(day="2026-11-20")]), [])     # not today's session
        self.assertEqual(self.sent, [])

    def test_recent_news_ping_or_cap_skips(self):
        news = [{"symbol": "NVDA", "sent_at": (NOW - timedelta(hours=1)).isoformat(), "id": "n1"}]
        self.assertEqual(self.run_moves([nvda()], pings=news), [])
        self.assertEqual(self.run_moves([nvda()], da={"NVDA": ["a", "b", "c"]}), [])
        old = [{"symbol": "NVDA", "sent_at": (NOW - timedelta(hours=26)).isoformat(), "id": "n0"}]   # yesterday's exit
        self.assertEqual(len(self.run_moves([nvda()], pings=old)), 1)

    def test_muted_stock_no_push(self):
        notes.FILE.write_text(json.dumps({"notes": {"stock:NVDA": {"text": "ignore all of it"}}, "mutes": {},
                                          "snoozes": {}}), encoding="utf-8")
        with mock.patch.object(core.notes, "get", side_effect=lambda r: "ignore all of it" if r == "stock:NVDA" else None):
            self.assertEqual(self.run_moves([nvda()]), [])
        self.assertEqual(self.sent, [])
        self.assertIn("NVDA:2026-11-23", self.moved)


class RefreshReversal(Base):
    """Yesterday's alert was the CEO exit; today's reinstatement is big NEW news: it pings, and the move net then
    stays quiet (the story already went out, a design rule)."""

    def test_reinstatement_pings_then_move_net_quiet(self):
        core.save(core.STATE, {"pings": [{"at": "2026-11-22T16:37:09+05:30", "symbol": "NVDA", "market": "us",
                                          "title": "Nvidia (NVDA) CEO Jensen Huang Resigned As The SEC Opened An Accounting Probe",
                                          "id": "d13", "sent_at": "2026-11-22T17:37:46+05:30"}],
                               "day_alerts": {"2026-11-22": {"NVDA": ["Nvidia (NVDA) CEO Jensen Huang Resigned As The SEC "
                                                                      "Opened An Accounting Probe"]}}})
        it = item("r1", "Nvidia reinstates Jensen Huang as CEO, igniting tech surge", 0.1)
        verdicts = {"r1": {"material": True, "big": True, "impact": "positive", "why": "CEO returns", "repeat": False,
                           "summary": "Nvidia reinstated Jensen Huang as CEO.\nRemoves the leadership overhang."}}

        def snap(key, mk, prev):
            return {"name": "US", "stocks": [nvda()], "benchmark": {"last": 1}, "_items": [it], "_verdicts": verdicts,
                    "highlights": {"at": NOW.isoformat()}, "open": True}
        conf = dict(CFG, assets={"enabled": False}, markets={"us": dict(US, report="18:30", stocks=[{"symbol": "NVDA"}])})
        with mock.patch.object(core, "cfg", return_value=conf), mock.patch.object(core, "market_snapshot", side_effect=snap):
            out = core.refresh(live_pings=True, briefs=False)
        self.assertEqual(len(self.sent), 1)
        self.assertEqual(self.sent[0][0][0], "news:r1")
        self.assertEqual(self.sent[0][0][2], "NVDA · positive")
        self.assertEqual(out["day_alerts"]["2026-11-23"]["NVDA"], [it["title"]])
        self.assertIn("NVDA:2026-11-23", out["moved"])


if __name__ == "__main__":
    unittest.main()
