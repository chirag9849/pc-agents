"""Visitors must not be able to tell which stocks he owns (22 Dec 2026). The same made-up market twice: once he owns ITC, has
his own target for it (reached), a thesis, a digest written against it, a review, notes and taps; once he has none of that.
The public copies must be equal to the letter, and so must the pages drawn from them, on a wide screen and on a phone.

    python -m unittest tests.test_visitor_same"""
from __future__ import annotations

import copy
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from datetime import timedelta
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import _sandbox  # noqa: E402, F401
sys.path[:0] = [str(HERE.parent), str(HERE.parents[1] / "_shared" / "cloud")]
import redact  # noqa: E402
from equity import case, core  # noqa: E402

NOW = core.now()


def ago(n: int) -> str:
    return (NOW - timedelta(days=n)).isoformat(timespec="seconds")


def row(sym: str, name: str, price: float) -> dict:
    return {"symbol": sym, "name": name, "sector": "FMCG", "last": price, "last_date": ago(1)[:10], "chg_pct": 0.6, "chg_7d_pct": 1.0, "chg_1m_pct": -2.0,
            "now": {"price": price, "chg_pct": 0.6, "freshness": "closed", "at": None}, "range52": {"low": price * 0.8, "high": price * 1.3},
            "history": [], "history_1m": [{"d": ago(n)[:10], "close": price} for n in range(20, 0, -1)],
            "news": [{"id": "n1", "title": "ITC results: cigarette sales fall", "url": "https://news.example/a", "source": "Example Daily", "at": ago(1), "material": True,
                      "why": "Profit fell.", "impact": "negative"}]}


def state(held: bool) -> dict:
    """core.public_state() on made-up files, the way the agent serves it."""
    itc, tcs = row("ITC", "ITC", 301.5), row("TCS", "TCS", 3200.0)
    research = [{"broker": b, "target": v, "date": ago(4)[:10], "rating": "Buy", "view": "Fine.", "source": "Mint", "url": "https://www.livemint.com/y", "kind": "none"}
                for b, v in (("Jefferies", 340), ("Citi", 365))]
    if held:
        itc["news"][0].update(thesis_break=True, why="Profit fell. This breaks the thesis.")
        itc["news"].append({"id": "n2", "title": "ITC trades at 212.5 again", "url": "https://news.example/b", "source": "Example Daily", "at": ago(2)})
    markets = {"india": {"name": "India", "currency": "INR", "open": False, "stocks": [itc, tcs],
                         "highlights": {"at": ago(0), "by": {"ITC": ["Sales fell."] + (["It is above your target."] if held else [])}},
                         "brief": {"at": ago(1), "headline": "Markets rose", "macro": [], "micro": [], **({"reviews": [{"symbol": "ITC", "view": "Keep your shares."}]} if held else {})},
                         "benchmark": {"name": "Nifty 50", "symbol": "^NSEI", "last": 26000.0, "chg_pct": 0.3, "last_date": ago(1)[:10], "range52": {"high": 27500, "low": 21000}}}}
    conf = {"markets": {"india": {"stocks": [{"symbol": "ITC", "name": "ITC", "sector": "FMCG",
                                              **({"position": {"qty": 10, "avg_cost": 212.5, "target": 300.0, "buy_date": "2026-03-04"}} if held else {})},
                                             {"symbol": "TCS", "name": "TCS", "sector": "FMCG"}]}}}
    ping = {"id": "p1", "at": ago(1), "sent_at": ago(1), "symbol": "ITC", "title": f"ITC \u00b7 {'changes the thesis' if held else 'big news'} (negative)", "why": "Profit fell.", "url": "https://news.example/a"}
    thesis = {"original": {"why_own": ["Strong cash"], "status": "owner"}, "mine": {"sell_if": "The tax rises again", "note": "Check in May"},
              "revisions": [{"at": ago(2), "note": "Weaker", "shaky": [{"text": "Tax", "date": ago(2)[:10]}]}]}
    files = {core.STATE: {"generated_at": NOW.isoformat(), "markets": markets, "pings": [ping],
                          **({"held": [{"ref": "stock-news:ITC:n1", "symbol": "ITC", "title": "Later", "until": ago(-1)}]} if held else {})},
             core.THESES: {"stocks": {"ITC": {"research": research, **thesis}} if held else {}},
             core.DIGESTS: {"ITC": [{"at": ago(1), "date": ago(1)[:10], "status": "at_risk", "title": "ITC: a weak quarter", "take": "The thesis is at risk.", "stance": "Trim.",
                                     "review": True, "points": [{"text": "Volumes fell.", "source": "Mint", "url": "https://www.livemint.com/x"}]}]} if held else {},
             core.SIGNALS: {"stock:ITC": [{"at": ago(9), "signal": "Hold", "facts": "Hold", "why": "x"}, {"at": ago(3), "signal": "Reduce", "facts": "Hold", "why": "Your own target"}]} if held else {},
             core.ADDED: [{"req": "r", "ok": True, "outcome": "updated", "symbol": "ITC", "name": "ITC"}] if held else [],
             core.RESULTS: [{"req": "r", "outcome": "bought"}] if held else []}
    flags = {"stock:ITC": {"muted": True, "review_requested": True}} if held else {}
    real = core.load
    with mock.patch.object(core, "load", lambda p, d: copy.deepcopy(files[p]) if p in files else real(p, d)), mock.patch.object(core, "cfg", lambda: conf), \
            mock.patch.object(core, "now", lambda: NOW), mock.patch.object(core.FLAGS, "all", lambda: flags):
        return json.loads(json.dumps(core.public_state()))


@unittest.skipUnless("ITC" in case.load(), "the fact sheets are not in this copy")
class Same(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        redact._positions.clear()
        cls.full = {k: state(k == "held") for k in ("held", "free")}
        cls.pub = {k: redact.public_state("equity", copy.deepcopy(v)) for k, v in cls.full.items()}
        redact._positions.clear()

    def test_the_owner_does_see_the_difference(self):
        a, b = (self.full[k]["markets"]["india"]["stocks"][0] for k in ("held", "free"))
        self.assertEqual((a["card"]["signal"], a["card"]["case"]["signal"], b["card"]["signal"]), ("Reduce", "Hold", "Hold"))
        self.assertTrue({"position", "thesis", "view", "research", "digest", "review", "muted"} <= {k for k, v in a.items() if v})

    def test_the_public_copy_is_the_same_to_the_letter(self):
        a, b = (json.dumps(self.pub[k], ensure_ascii=False, sort_keys=False) for k in ("held", "free"))
        self.assertEqual(a, b)
        s = self.pub["held"]["markets"]["india"]["stocks"][0]
        self.assertEqual((s["card"]["signal"], s["card"]["case"]["strength"], len(s["news"])), ("Hold", 74, 1))        # and it is not empty

    def test_a_tap_on_a_stock_says_only_that_it_was_a_tap(self):
        e = {"id": "x", "ts": ago(0), "day": ago(0)[:10], "agent": "equity", "kind": "ack", "title": "ITC \u00b7 ITC", "ref": "stock:ITC", "channels": []}
        bought = redact.public_event({**e, "outcome": "bought", "detail": "Added to your ITC position."})
        self.assertEqual(bought, redact.public_event({**e, "outcome": "muted", "detail": "No news pings for this stock."}))
        self.assertEqual((bought["outcome"], bought["detail"]), ("handled", ""))

    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_the_page_is_the_same_to_the_letter(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "states.json"
            p.write_text(json.dumps(self.pub, ensure_ascii=False), encoding="utf-8")
            r = subprocess.run(["node", str(HERE / "visitor_same_check.mjs"), str(p)], capture_output=True, text=True, encoding="utf-8", timeout=180)
        if "Cannot find module 'playwright'" in r.stderr or "Executable doesn't exist" in r.stderr:
            self.skipTest("Playwright is not installed")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)


if __name__ == "__main__":
    unittest.main()
