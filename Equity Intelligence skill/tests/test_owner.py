"""A design rule (owner actions and notes, _shared/OWNER_ACTIONS.md) for Equity: POST /api/owner/act (mutestock,
unmutestock, review, universal), the mute / snooze gate on news alerts, and the owner's notes inside <owner_note>
in Claude's prompts. Temp state, flags, judged cache and notes store; Claude, the hub, the ledger and the news feeds
are fakes. Decision support, not advice.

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
from equity import core, server  # noqa: E402
FIX = Path(__file__).resolve().parent / "fixtures"     # made-up settings, never the owner's config.json
core.CONFIG = FIX / "config.json"

notes = core.notes
agentlive = core.agentlive
notes.FILE = Path(tempfile.mkdtemp(prefix="equity-notes-")) / "notes.json"    # never the owner's real store
NOW = datetime(2026, 11, 21, 10, 0, tzinfo=ZoneInfo("Asia/Kolkata"))


def market():
    return {"price_as_of": NOW.isoformat(), "stocks": [
        {"symbol": "MAPLELEAF", "name": "Maple Leaf Hotels", "sector": "Hotels", "chg_pct": 1.0, "chg_1m_pct": 4.0,
         "news": [{"id": "n1", "at": NOW.isoformat(), "source": "Mint", "title": "Maple Leaf Hotels adds 5 hotels",
                   "material": True, "why": "growth"}]},
        {"symbol": "ITC", "name": "ITC", "sector": "FMCG", "chg_pct": -0.5, "news": []}]}


class EquityOwner(unittest.TestCase):
    def setUp(self):
        notes.FILE.write_text(json.dumps({"notes": {}, "mutes": {}, "snoozes": {}}), encoding="utf-8")
        self.tmp = Path(tempfile.mkdtemp())
        self.flags = agentlive.Flags(self.tmp / "owner_flags.json")
        self.sent, self.lines, self.asks = [], [], []
        self.p = [mock.patch.object(core, "FLAGS", self.flags),
                  mock.patch.object(core, "STATE", self.tmp / "state.json"),
                  mock.patch.object(core, "JUDGED", self.tmp / "judged.json"),
                  mock.patch.object(core, "THESES", self.tmp / "theses.json"),
                  mock.patch.object(core, "notify", side_effect=lambda *a, **k: self.sent.append((a, k)) or {"ok": True}),
                  mock.patch.object(agentlive.ledger, "record", side_effect=lambda *a, **k: self.lines.append((a, k))),
                  mock.patch.object(core, "now", return_value=NOW)]
        for p in self.p:
            p.start()

    def tearDown(self):
        for p in self.p:
            p.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def alert(self, sym="MAPLELEAF", nid="n1"):
        return {"key": f"news:{nid}", "ref": core.news_ref(sym, nid), "symbol": sym, "title": f"{sym} · positive",
                "headline": "Maple Leaf adds 5 hotels", "body": "line 1\nline 2", "link": "https://x", "why": "growth",
                "at": NOW.isoformat()}

    def act(self, ref, action, args=None):
        return server.owner_act_body(json.dumps({"ref": ref, "action": action, "args": args or {}}).encode())

    # ---- actions ----
    def test_mutestock_stops_news_pings_but_stays_shown(self):
        code, out = self.act("stock:MAPLELEAF", "mutestock")
        self.assertEqual((code, out["outcome"], out["title"]), (200, "muted", "MAPLELEAF · Maple Leaf Hotels"))
        held = []
        self.assertEqual(core.gate_alert(self.alert(), NOW, held), "muted")
        self.assertEqual(self.sent, [])
        (a, k), = self.lines
        self.assertEqual((k["outcome"], k["channels"], k["ref"]), ("muted", [], "stock-news:MAPLELEAF:n1"))
        self.assertEqual(core.gate_alert(self.alert("ITC", "n2"), NOW, held), "sent")    # other stocks still ping
        core.save(core.STATE, {"markets": {"india": dict(market(), name="India")}, "pings": []})
        st = core.public_state()
        lt = st["markets"]["india"]["stocks"][0]
        self.assertEqual((lt["ref"], lt["muted"], lt["review_requested"]), ("stock:MAPLELEAF", True, False))
        self.assertEqual(lt["news"][0]["ref"], "stock-news:MAPLELEAF:n1")
        self.assertEqual(self.act("stock:MAPLELEAF", "unmutestock")[1]["outcome"], "unmuted")
        self.assertEqual(core.gate_alert(self.alert(), NOW, held), "sent")

    def test_unknown_and_universal(self):
        self.assertEqual(self.act("stock:NOPE", "mutestock")[0], 404)
        self.assertEqual(self.act("stock:ITC", "buy")[0], 404)
        self.assertEqual(self.act("role:x", "done")[0], 404)
        self.assertEqual(server.owner_act_body(b"{oops")[0], 400)
        code, out = self.act("stock-news:ITC:abc", "mute", {"scope": "similar"})
        self.assertEqual((code, out["prefix"]), (200, "stock-news:ITC:"))
        self.assertEqual(self.act("stock:ITC", "done")[1]["outcome"], "done")
        self.assertEqual(core.gate_alert(self.alert("ITC", "n9"), NOW, []), "done")

    def test_note_ignore_mutes(self):
        notes.note("stock:MAPLELEAF", "ignore the hotel-count stories", "equity")
        self.assertEqual(core.gate_alert(self.alert(), NOW, []), "muted")

    def test_snoozed_stock_held_then_sent_once(self):
        notes.snooze("stock:MAPLELEAF", (NOW + timedelta(hours=1)).isoformat(), "equity")
        held = []
        self.assertEqual(core.gate_alert(self.alert(), NOW, held), "held")
        self.assertEqual(self.sent, [])
        st = {"held": held, "pings": []}
        self.assertEqual(len(core.release_held(st, NOW + timedelta(minutes=30), True)), 1)   # still waiting
        self.assertEqual(core.release_held(st, NOW + timedelta(hours=1, minutes=1), True), [])
        self.assertEqual(len(self.sent), 1)
        self.assertEqual(self.sent[0][1]["ref"], "stock-news:MAPLELEAF:n1")

    def test_snooze_after_sent_pings_again(self):
        st = {"pings": [{"at": NOW.isoformat(), "symbol": "NVDA", "title": "Nvidia CEO exit", "why": "CEO change",
                         "url": "https://x", "impact": "negative", "id": "z1", "sent_at": NOW.isoformat()}]}
        notes.FILE.write_text(json.dumps({"notes": {}, "mutes": {}, "snoozes": {"stock-news:NVDA:z1": {
            "until": (NOW + timedelta(hours=2)).isoformat(), "at": (NOW + timedelta(minutes=10)).isoformat()}}}),
            encoding="utf-8")
        t1 = NOW + timedelta(minutes=11)
        st["held"] = core.release_held(st, t1, True)
        self.assertEqual((len(st["held"]), self.sent), (1, []))
        st["held"] = core.release_held(st, t1 + timedelta(minutes=5), True)    # not added twice
        self.assertEqual(len(st["held"]), 1)
        st["held"] = core.release_held(st, NOW + timedelta(hours=2, minutes=1), True)
        self.assertEqual(len(self.sent), 1)
        a, k = self.sent[0]
        self.assertTrue(a[0].startswith("news:z1-again-"))
        self.assertEqual(k["ref"], "stock-news:NVDA:z1")

    # ---- notes into prompts, review ----
    def test_owner_note_in_news_and_brief_prompts(self):
        notes.note("stock:MAPLELEAF", "I hold for 5 years; ignore quarterly RevPAR noise", "equity")
        rows = core._news_rows({}, market(), [], NOW - timedelta(days=1))
        self.assertIn('<owner_note item="stock:MAPLELEAF">', rows)
        self.assertIn(agentlive.OWNER_NOTE, rows)
        self.assertIn("long-term investor", rows)
        self.assertIn("I hold for 5 years", rows)
        self.assertNotIn('item="stock:ITC"', rows)
        got = []
        with mock.patch.object(core, "ask", side_effect=lambda s, u, *a, **k: got.append(u) or {"items": []}):
            core.judge([{"id": "h1", "symbol": "MAPLELEAF", "company": "Maple Leaf", "at": NOW.isoformat(),
                         "source": "Mint", "title": "Maple Leaf signs a new hotel in Goa", "url": "u"}])
        self.assertIn("<owner_note", got[0])
        self.assertIn("I hold for 5 years", got[0])

    def test_review_goes_into_next_brief_then_clears(self):
        self.assertEqual(self.act("stock:MAPLELEAF", "review")[1]["outcome"], "review requested")
        got = []

        def fake_ask(sys_, user, schema, **k):
            got.append((sys_, user, schema))
            return {"headline": "h", "macro": ["m"], "micro": [],
                    "reviews": [{"symbol": "MAPLELEAF", "view": "The thesis holds; watch new openings."},
                                {"symbol": "ITC", "view": "not asked"}]}

        m = market()
        with mock.patch.object(core, "ask", side_effect=fake_ask), mock.patch.object(core, "rss", return_value=[]):
            m["benchmark"] = {"name": "Nifty 50", "last": 1, "chg_pct": 0.1}
            core.run_brief("india", {"name": "India", "macro_query": "x", "rss": ""}, m, NOW)
        sys_, user, schema = got[0]
        self.assertIn("<long_term_review_requested>", user)
        self.assertIn('symbol="MAPLELEAF"', user.split("<long_term_review_requested>")[1])
        self.assertIn("not advice", sys_)
        self.assertIn("reviews", schema["required"])
        self.assertEqual([r["symbol"] for r in m["brief"]["reviews"]], ["MAPLELEAF"])
        self.assertFalse(self.flags.get("stock:MAPLELEAF").get("review_requested"))
        self.assertNotIn("needs_decision", json.dumps(self.sent))           # a review never asks for a decision
        got.clear()
        with mock.patch.object(core, "ask", side_effect=fake_ask), mock.patch.object(core, "rss", return_value=[]):
            core.run_brief("india", {"name": "India", "macro_query": "x", "rss": ""}, m, NOW)
        self.assertNotIn("<long_term_review_requested>", got[0][1])           # served once


if __name__ == "__main__":
    unittest.main()
