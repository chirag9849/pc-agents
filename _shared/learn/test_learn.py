"""Tests for learn on a small synthetic event list (synthetic data lives only here, never in the ledger).

    cd "<path to Sub-Agents>/_shared"; python -m unittest learn.test_learn -v
"""
from __future__ import annotations

import json
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path

from learn import apply as A
from learn import propose as P
from learn import stats as S

NOW = datetime(2026, 12, 1, 12, 0, tzinfo=S.TZ)
_n = 0


def ev(agent, kind, title, at, channels=("phone",), ref="", detail="", outcome="", **kw):
    global _n
    _n += 1
    e = {"id": f"t{_n}", "ts": at.isoformat(timespec="seconds"), "agent": agent, "kind": kind, "title": title,
         "detail": detail, "channels": list(channels), "outcome": outcome, "ref": ref, "span": None, "origin": "live"}
    e.update(kw)
    return e


def ack(ref, at, kind="ack", detail=""):
    return ev("guardian", kind, "x", at, channels=(), ref=ref, detail=detail, outcome="done")


class Handled(unittest.TestCase):
    def test_ack_done_and_owner_replan_count_system_replan_does_not(self):
        t = NOW - timedelta(hours=30)
        evs = [ev("guardian", "ping", "a", t, ref="r1", detail="Due · 09:00"), ack("r1", t + timedelta(minutes=10)),
               ev("guardian", "ping", "b", t, ref="r2", detail="Due · 09:00"),
               ack("r2", t + timedelta(minutes=5), "replan", "Moved to Fri 10:00 in Google Calendar"),
               ev("guardian", "ping", "c", t, ref="r3", detail="Due · 09:00"),
               ack("r3", t + timedelta(minutes=40), "replan", "Snoozed 1 h"),
               ev("guardian", "ping", "d", t, ref="r4", detail="Due · 09:00"),
               ack("r4", t + timedelta(minutes=20), "done"),
               ev("guardian", "ping", "e", t, ref="r5", outcome="opened",
                  handled_at=(t + timedelta(minutes=3)).isoformat())]
        rs = {r["title"]: r for r in S.rows(sorted(evs, key=lambda e: e["ts"]), NOW)}
        self.assertEqual((rs["a"]["handled"], rs["a"]["minutes"]), (True, 10.0))
        self.assertFalse(rs["b"]["handled"])
        self.assertTrue(rs["b"]["open_24h"])
        self.assertEqual(rs["c"]["minutes"], 40.0)
        self.assertEqual(rs["d"]["minutes"], 20.0)
        self.assertEqual(rs["e"]["minutes"], 3.0)
        a = S.aggregate(list(rs.values()))
        self.assertEqual((a["pings"], a["handled"], a["open_24h"]), (5, 4, 1))
        self.assertEqual(a["median_min"], 15.0)          # median of 3, 10, 20, 40
        self.assertEqual(a["share"], 0.8)

    def test_ack_before_the_ping_or_another_ref_does_not_count(self):
        t = NOW - timedelta(hours=2)
        evs = [ack("r1", t - timedelta(minutes=1)), ev("placement", "ping", "Closes within 48 h: X", t, ref="r1"),
               ack("r9", t + timedelta(minutes=1))]
        r = S.rows(evs, NOW)[0]
        self.assertFalse(r["handled"])
        self.assertFalse(r["settled"])                  # 2 h old and open: not judged yet
        self.assertFalse(r["open_24h"])

    def test_no_ref_and_window(self):
        evs = [ev("equity", "ping", "NVDA · Negative", NOW - timedelta(days=10), priority="high"),
               ev("equity", "ping", "NVDA · Negative", NOW - timedelta(days=1), priority="high")]
        self.assertEqual(len(S.rows(evs, NOW, days=7)), 1)
        self.assertFalse(S.rows(evs, NOW)[0]["ackable"])

    def test_categories_and_symbols(self):
        t = NOW
        c = S.category
        self.assertEqual(c(ev("equity", "ping", "NVDA · Negative", t, priority="high")), "equity stock alert")
        self.assertEqual(c(ev("equity", "digest", "India close: ...", t, priority="low")), "equity daily brief")
        self.assertEqual(c(ev("equity", "ping", "Stock news · 2 updates", t, priority="low")), "equity stock roundup")
        self.assertEqual(c(ev("placement", "ping", "Closes within 48 h: A · B", t)), "placement deadline")
        self.assertEqual(c(ev("academic", "ping", "Due within 48 h: OPER · Quiz", t)), "academic deadline")
        self.assertEqual(c(ev("guardian", "ping", "incedo", t, detail="Up next · 15:45 · 45 min")), "guardian up-next nudge")
        self.assertEqual(c(ev("guardian", "digest", "Evening wrap", t, detail="Evening wrap · 34 open")), "guardian digest")
        known = {"NVDA", "M&M"}
        self.assertEqual(S.symbol(ev("equity", "ping", "NVDA · Negative", t), known), "NVDA")
        self.assertEqual(S.symbol(ev("equity", "ping", "M&M: SML shares fall", t), known), "M&M")
        self.assertEqual(S.symbol(ev("equity", "ping", "Jensen steps away", t, detail="NVDA · US · Negative"), known), "NVDA")


def series(agent, title, n, days, handled=0, mins=5, priority=None, prefix="r", detail="", **kw):
    """n pings spread over `days` days ending 2 days before NOW; the first `handled` get an ack."""
    out = []
    start = NOW - timedelta(days=days + 2)
    step = timedelta(days=days) / max(n - 1, 1)
    for i in range(n):
        t = start + step * i
        ref = f"{prefix}{i}"
        out.append(ev(agent, "ping", title, t, ref=ref, priority=priority, detail=detail, **kw))
        if i < handled:
            out.append(ack(ref, t + timedelta(minutes=mins)))
    return sorted(out, key=lambda e: e["ts"])


class Rules(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        eq = self.root / "Equity Intelligence skill"
        (eq / "equity").mkdir(parents=True)
        (eq / "config.json").write_text(json.dumps({"port": 8784, "max_alerts_per_stock_per_day": 3}, indent=2) + "\n",
                                        encoding="utf-8")
        (eq / "equity" / "core.py").write_text('cap = c.get("max_alerts_per_stock_per_day", 3)\n', encoding="utf-8")
        g = self.root / "Outlook and Tasks Guardian skill"
        (g / "guardian").mkdir(parents=True)
        (g / "config.toml").write_text('[general]\nname = "x"\n\n[notify]\npopup = true  # keep\n\n[claude]\nmodel = "m"\n',
                                       encoding="utf-8")
        (g / "guardian" / "config.py").write_text('"nudge_blocks": False, "digest_push": False\n', encoding="utf-8")
        (self.root / "SUBAGENTS_RULES.md").write_text(
            "# R\n\n## Decisions the owner made\n\n- old one\n\n## Defaults Claude chose\n\n- d\n", encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def cands(self, evs):
        return P.candidates(S.compute(evs, NOW, P.WINDOW_DAYS), self.root)

    def test_quiet_needs_8_pings_7_days_and_under_15_percent(self):
        t = "Closes within 48 h: A · B"
        self.assertEqual([c["key"] for c in self.cands(series("placement", t, 8, 8, handled=1))],
                         ["quiet:placement deadline"])          # 1 of 8 = 12.5 %
        self.assertEqual(self.cands(series("placement", t, 7, 8)), [])        # too few
        self.assertEqual(self.cands(series("placement", t, 8, 6)), [])        # too short
        self.assertEqual(self.cands(series("placement", t, 8, 8, handled=2)), [])   # 25 %
        c = self.cands(series("placement", t, 8, 8))[0]
        self.assertEqual((c["change"]["key"], c["change"]["op"], c["change"]["value"]),
                         ("daily_note_categories", "add", "deadline"))

    def test_quiet_equity_alerts_lowers_the_cap(self):
        evs = series("equity", "AMZN · Positive", 8, 8, priority="high", needs_decision=True)
        c = [x for x in self.cands(evs) if x["rule"] == "quiet"][0]
        self.assertEqual((c["change"]["key"], c["change"]["value"]), ("max_alerts_per_stock_per_day", 1))

    def test_mute_after_5_ignored_in_a_row(self):
        evs = series("equity", "NVDA · Negative", 5, 3, priority="high", needs_decision=True)
        keys = [c["key"] for c in self.cands(evs)]
        self.assertIn("mute:NVDA", keys)
        evs2 = series("equity", "NVDA · Negative", 6, 3, priority="high", needs_decision=True)
        evs2.append(ack("r5", NOW - timedelta(days=1)))              # the latest one was handled
        self.assertNotIn("mute:NVDA", [c["key"] for c in self.cands(sorted(evs2, key=lambda e: e["ts"]))])
        self.assertEqual(self.cands(series("equity", "NVDA · Negative", 4, 3, priority="high", needs_decision=True)), [])

    def test_plain_stock_news_is_never_ignored(self):
        # design note: long-term investor; news is read, so no mute / quiet proposals for it
        self.assertEqual(self.cands(series("equity", "NVDA · Negative", 8, 8, priority="high")), [])

    def test_keep_high_when_handled_fast(self):
        evs = series("academic", "Due within 48 h: X", 8, 8, handled=8, mins=5, priority="high")
        c = self.cands(evs)
        self.assertEqual([(x["key"], x["change"]) for x in c], [("keep:academic deadline", None)])
        slow = series("academic", "Due within 48 h: X", 8, 8, handled=8, mins=30, priority="high")
        self.assertEqual(self.cands(slow), [])

    def test_pings_without_ref_are_left_out(self):
        evs = [dict(e, ref="") for e in series("placement", "Closes within 48 h: A", 10, 9) if e["channels"]]
        self.assertEqual(self.cands(evs), [])

    def test_noop_is_dropped(self):
        evs = series("guardian", "t", 8, 8, detail="Up next · 15:00")
        self.assertEqual(self.cands(evs), [])     # nudge_blocks is off by the code default (key not in the file)
        A.apply_change(P.change_for("guardian", "notify", "nudge_blocks", "set", False, "w"), "T", NOW, self.root,
                       self.root / "bak")
        self.assertEqual(self.cands(evs), [])

    def test_toml_set_keeps_other_lines(self):
        src = '[general]\nname = "x"\n\n[notify]\npopup = true  # keep\nnudge_blocks = true\n\n[claude]\nmodel = "m"\n'
        out = A.toml_set(src, "notify", "nudge_blocks", False)
        self.assertIn("nudge_blocks = false\n", out)
        self.assertIn("popup = true  # keep\n", out)
        self.assertEqual(out.count("[claude]"), 1)
        out2 = A.toml_set(src, "notify", "digest_push", False)
        self.assertLess(out2.index("digest_push = false"), out2.index("[claude]"))
        out3 = A.toml_set(src, "learn", "daily_note_categories", ["deadline"])
        self.assertTrue(out3.endswith('[learn]\ndaily_note_categories = ["deadline"]\n'))

    def test_propose_then_approve_and_reject(self):
        path = self.root / "proposals.json"
        evs = series("equity", "NVDA · Negative", 8, 8, priority="high", needs_decision=True)
        r = P.run(NOW, evs, path, self.root, use_claude=False)
        ids = {p["rule"]: p["id"] for p in r["new"]}
        self.assertEqual(set(ids), {"quiet", "mute"})
        mute = next(p for p in r["new"] if p["rule"] == "mute")
        self.assertTrue(mute["needs_code"])                  # no code reads mute_symbols
        # a second run does not duplicate
        r2 = P.run(NOW + timedelta(hours=1), evs, path, self.root, use_claude=False)
        self.assertEqual((len(r2["new"]), len(r2["updated"])), (0, 2))
        rules = self.root / "SUBAGENTS_RULES.md"
        out = A.decide(ids["quiet"], "approved", NOW, path, self.root, rules, self.root / "bak")
        self.assertTrue(out["ok"], out)
        cfg = json.loads((self.root / "Equity Intelligence skill" / "config.json").read_text(encoding="utf-8"))
        self.assertEqual(cfg["max_alerts_per_stock_per_day"], 1)
        self.assertEqual(len(list((self.root / "bak").glob("*.bak"))), 1)
        out = A.decide(ids["mute"], "approved", NOW, path, self.root, rules, self.root / "bak")
        self.assertIn("needs code", out["message"])
        cfg = json.loads((self.root / "Equity Intelligence skill" / "config.json").read_text(encoding="utf-8"))
        self.assertNotIn("mute_symbols", cfg)
        t = rules.read_text(encoding="utf-8")
        dec = t[t.index("## Decisions"):t.index("## Defaults")]
        self.assertIn(f"Learning {ids['quiet']} approved (2026-12-01)", dec)
        self.assertIn("Needs code in equity", dec)
        self.assertIn("- old one", dec)
        self.assertFalse(A.decide(ids["quiet"], "rejected", NOW, path, self.root, rules)["ok"])   # already decided
        # once the code exists, approving again applies it
        (self.root / "Equity Intelligence skill" / "equity" / "mute.py").write_text('m = c.get("mute_symbols", [])\n',
                                                                                     encoding="utf-8")
        out = A.decide(ids["mute"], "approved", NOW, path, self.root, rules, self.root / "bak")
        cfg = json.loads((self.root / "Equity Intelligence skill" / "config.json").read_text(encoding="utf-8"))
        self.assertEqual(cfg["mute_symbols"], ["NVDA"])

    def test_rejected_is_not_offered_again_within_cooldown(self):
        path = self.root / "proposals.json"
        evs = series("placement", "Closes within 48 h: A · B", 8, 8)
        pid = P.run(NOW, evs, path, self.root, use_claude=False)["new"][0]["id"]
        A.decide(pid, "rejected", NOW, path, self.root, self.root / "SUBAGENTS_RULES.md")
        self.assertEqual(P.run(NOW + timedelta(days=5), evs, path, self.root, use_claude=False)["new"], [])
        shift = [dict(e, ts=(S.parse(e["ts"]) + timedelta(days=31)).isoformat()) for e in evs]
        later = P.run(NOW + timedelta(days=31), shift, path, self.root, use_claude=False)["new"]
        self.assertEqual(len(later), 1)
        self.assertNotEqual(later[0]["id"], pid)


if __name__ == "__main__":
    unittest.main()
