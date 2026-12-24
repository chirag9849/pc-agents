"""Faults found on 2026-12-22 by reading as someone who did not build it: a price signal over the cycle's ping limit was
never sent, a Friday move bought a digest on Saturday and Sunday too, news judged late reached no digest, and broker
targets from before a split were compared with prices from after it. Temp files and fakes only."""
from __future__ import annotations

import sys
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent)); import _sandbox  # noqa: E402,E702,F401
from equity import core  # noqa: E402
import test_assets  # noqa: E402  (the module, so its own tests do not run twice)
from test_digest import CFG, IN, NOW, stock, thesis  # noqa: E402

T0, series = test_assets.T0, test_assets.series
FRI = datetime(2026, 12, 4, 17, 0, tzinfo=core.IST)


class SignalPings(test_assets.Cycle):
    """Only the new cases run here (the parent's own tests run in test_assets)."""

    def two(self, limit):
        self.c["assets"]["max_pings_per_cycle"] = limit
        self.c["assets"]["list"].append({"symbol": "SILVERBEES", "yahoo": "SILVERBEES.NS", "name": "Silver", "kind": "silver"})
        for s in ("GOLDBEES.NS", "SILVERBEES.NS"):
            self.prices[s] = series(200.0)
        self.run_(T0)
        for s in ("GOLDBEES.NS", "SILVERBEES.NS"):
            self.prices[s] = series(100.0, drift=-0.4)

    def test_a_signal_over_the_limit_is_sent_in_the_next_pass(self):
        self.two(1)
        self.run_(T0 + timedelta(days=1))
        self.assertEqual(len(self.sent), 1)
        self.run_(T0 + timedelta(days=1, hours=1))
        self.assertEqual(sorted(a[2].split()[0] for a, _ in self.sent), ["GOLDBEES", "SILVERBEES"])
        self.run_(T0 + timedelta(days=1, hours=2))
        self.assertEqual(len(self.sent), 2)

    def test_a_snoozed_signal_is_sent_after_the_snooze(self):
        self.two(3)
        core.agentlive.gate.return_value = ("snoozed", None)
        self.run_(T0 + timedelta(days=1))
        self.assertEqual(self.sent, [])
        core.agentlive.gate.return_value = (None, None)
        self.run_(T0 + timedelta(days=2))
        self.assertEqual(len(self.sent), 2)


for _n in [n for n in dir(test_assets.Cycle) if n.startswith("test_")]:
    setattr(SignalPings, _n, None)


class Digest(unittest.TestCase):
    def reasons(self, t, prev, **s):
        return core.digest_reasons("ITC", {**stock(chg=-9.0, last=360.0), **s}, IN, thesis(), prev, [], None, False, t, CFG)

    def test_fridays_move_is_not_a_reason_on_saturday_and_sunday(self):
        fri = {"at": FRI.isoformat(), "price": 360.0, "price_day": "2026-12-04"}
        self.assertEqual(self.reasons(FRI, None, last_date="2026-12-04"), ["move"])
        for d in (1, 2):
            self.assertEqual(self.reasons(FRI + timedelta(days=d), fri, last_date="2026-12-04"), [], d)
        self.assertIn("move", self.reasons(FRI + timedelta(days=3), fri, last_date="2026-12-07"))

    def test_a_split_is_not_a_move(self):
        last = {"at": FRI.isoformat(), "price": 400.0, "price_day": "2026-12-04"}
        got = self.reasons(FRI + timedelta(days=3), last, last=200.0, chg_pct=0.4, last_date="2026-12-07",
                           splits=[["2026-12-07", 2.0]])
        self.assertNotIn("move", got)

    def test_news_judged_after_the_digest_is_in_the_next_one(self):
        since = NOW - timedelta(days=1)
        it = {"id": "a", "symbol": "ITC", "title": "x", "at": (since - timedelta(hours=2)).isoformat()}
        late = {"a": {"material": True, "seen": (since + timedelta(hours=1)).isoformat()}}
        before = {"a": {"material": True, "seen": (since - timedelta(hours=1)).isoformat()}}
        self.assertEqual(len(core.digest_news("ITC", [it], late, since)), 1)
        self.assertEqual(core.digest_news("ITC", [it], before, since), [])          # it was in the last digest
        old = dict(it, at=(since - timedelta(days=9)).isoformat())
        self.assertEqual(core.digest_news("ITC", [old], late, since), [])            # old news found late stays out


class Splits(unittest.TestCase):
    SP = [["2026-12-01", 2.0]]

    def T(self):
        return {**thesis(), "research": [
            {"broker": "Jefferies", "target": 500.0, "prev_target": 480.0, "date": "2026-11-20"},
            {"broker": "CLSA", "target": 260.0, "prev_target": None, "date": "2026-12-01"}]}

    def test_targets_from_before_a_split_are_halved(self):
        T = self.T()
        got = core.research_after_splits(T, self.SP)
        self.assertEqual([r["target"] for r in got["research"]], [250.0, 260.0])
        self.assertEqual(got["research"][0]["prev_target"], 240.0)
        self.assertEqual(T["research"][0]["target"], 500.0)                          # his record is not rewritten
        self.assertEqual(core.recent_targets(got, NOW)["avg_target"], 255.0)
        self.assertIs(core.research_after_splits(T, []), T)

    def test_a_new_target_after_a_split_is_not_a_cut(self):
        item = {"id": "n1", "symbol": "ITC", "company": "ITC", "title": "Jefferies keeps Buy on ITC, target price Rs 255",
                "source": "Reuters", "url": "u", "at": NOW.isoformat()}
        reply = {"items": [{"id": "n1", "about_this_stock": True, "broker": "Jefferies", "kind": "reiterate",
                            "rating": "Buy", "prev_rating": "", "target": 255, "prev_target": None, "view": "v"}]}
        state = {"markets": {"india": {"stocks": [{"symbol": "ITC", "splits": self.SP}]}}}
        files = {core.THESES: {"stocks": {"ITC": self.T()}}, core.STATE: state}
        with mock.patch.object(core, "load", side_effect=lambda f, d: files.get(f, d)), \
                mock.patch.object(core, "save"), mock.patch.object(core, "cfg", return_value=CFG), \
                mock.patch.object(core, "ask", return_value=reply):
            new = core.research_scan("india", IN, [item], NOW)
        self.assertEqual((new[0]["kind"], new[0]["prev_target"], new[0]["ping"]), ("target_raise", 250.0, False))


if __name__ == "__main__":
    unittest.main()
