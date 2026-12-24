"""Second look, 22 Dec 2026: what Yahoo really answered that night (daily bars with a null close), stock splits, and a
buy that arrives twice. Fake requests.get and temp files only.

    .venv\\Scripts\\python -I -m unittest discover -s tests -t tests
"""
import json
import sys
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
for p in (HERE.parent, HERE):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))
sys.path.insert(0, str(Path(__file__).resolve().parent)); import _sandbox  # noqa: E402,E702  no real data, network or key
from equity import core  # noqa: E402
from test_stock_controls import BUY, NOW, Controls as _Base  # noqa: E402

IST = core.IST


def answer(days, price, at, pct=None, splits=None):
    """Yahoo's chart JSON for Indian daily bars: [("2026-12-18", 305.0), ("2026-12-21", None)]."""
    ts = lambda d: int(datetime.fromisoformat(d + "T09:15:00+05:30").timestamp())  # noqa: E731
    meta = {"gmtoffset": 19800, "regularMarketPrice": price, "currency": "INR",
            "regularMarketTime": int(datetime.fromisoformat(at).timestamp()), "regularMarketChangePercent": pct}
    res = {"meta": meta, "timestamp": [ts(d) for d, _ in days],
           "indicators": {"quote": [{"close": [c for _, c in days]}]}}
    if splits:
        res["events"] = {"splits": {str(ts(d)): {"date": ts(d), "numerator": float(n), "denominator": float(k)}
                                    for d, n, k in splits}}

    class R:
        def json(self):
            return {"chart": {"result": [res]}}
    with mock.patch.object(core.requests, "get", lambda *a, **k: R()):
        return core.chart("ITC.NS")


class NullBars(unittest.TestCase):
    def test_todays_null_close_is_the_market_price(self):
        """ITC, 21 Dec 2026 after the close: the bar is there, its close is null, the price is in meta."""
        ch = answer([("2026-12-17", 304.4), ("2026-12-18", 305.0), ("2026-12-21", None)], 301.0,
                    "2026-12-21T15:39:03+05:30", -1.311)
        m = core.moves(ch)
        self.assertEqual((m["last_date"], m["last"], m["chg_pct"]), ("2026-12-21", 301.0, -1.31))

    def test_a_hole_before_the_last_day_does_not_double_the_day_change(self):
        """GOLDBEES, 21 Dec 2026: 18 Dec stayed null, so "1D" was a two-day change."""
        ch = answer([("2026-12-17", 103.04), ("2026-12-18", None), ("2026-12-21", None)], 102.4,
                    "2026-12-21T15:30:03+05:30", 0.01)
        self.assertEqual(core.moves(ch)["chg_pct"], 0.01)

    def test_an_old_price_never_fills_a_newer_bar(self):
        """Before the open the bar can be there already while the price is still the last session's."""
        ch = answer([("2026-12-18", 305.0), ("2026-12-21", None)], 305.0, "2026-12-18T15:39:03+05:30", 0.2)
        self.assertEqual(core.moves(ch)["last_date"], "2026-12-18")


class Splits(_Base):
    def market(self, splits, price=100.0):
        def chart(sym, rng="1mo", events=False):
            t = NOW
            return {"closes": [("2026-12-11", price), ("2026-12-13", price)], "dividends": [], "splits": splits,
                    "price": price, "time": t, "currency": "INR", "chg_pct": 0.0, "high52": 1, "low52": 1,
                    "open_at": None, "close_at": None}
        c = self.conf()
        prev = core.load(core.STATE, {}).get("markets", {})
        with mock.patch.object(core, "chart", chart), mock.patch.object(core, "stock_feed", lambda *a, **k: []), \
                mock.patch.object(core, "judge", lambda *a, **k: {}):
            out = {k: core.market_snapshot(k, mk, prev.get(k, {})) for k, mk in c["markets"].items()}
        for m in out.values():
            [m.pop(k) for k in list(m) if k.startswith("_")]
        core.save(core.STATE, {"markets": out, "pings": []})

    def shown(self):
        return next(s for m in core.public_state()["markets"].values() for s in m["stocks"] if s["symbol"] == "MAPLELEAF")

    def test_a_split_after_he_entered_the_position(self):
        self.setpos({"avg_cost": 400, "qty": 10, "target": 1000, "updated": "2026-12-01"})
        self.market([("2026-12-11", 5.0)])
        p = self.shown()["position"]
        self.assertEqual((p["qty"], p["avg_cost"], p["target"], p["return_pct"], p["value"]), (50, 80, 200, 25.0, 5000))
        self.market([])                                    # a month later Yahoo's answer no longer lists it
        self.assertEqual(self.shown()["position"]["return_pct"], 25.0)
        self.assertEqual(self.stock()["position"]["avg_cost"], 400, "his own record is not rewritten by itself")
        self.act("position", dict(BUY, qty=50, price=100, date="2026-12-12"))
        p = self.shown()["position"]
        self.assertEqual((p["qty"], p["avg_cost"]), (100, 90))

    def test_figures_entered_after_the_split_are_left_alone(self):
        self.setpos({"avg_cost": 80, "qty": 50, "updated": "2026-12-12"})
        self.market([("2026-12-11", 5.0)])
        self.assertEqual(self.shown()["position"]["avg_cost"], 80)

    def test_yahoo_split_events_are_read(self):
        ch = answer([("2026-12-17", 304.4), ("2026-12-18", 305.0)], 305.0, "2026-12-18T15:39:03+05:30",
                    splits=[("2026-12-18", 2, 1)])
        self.assertEqual(ch["splits"], [("2026-12-18", 2.0)])


class Twice(_Base):
    def test_the_same_buy_sent_twice_counts_once(self):
        self.setpos({"avg_cost": 100, "qty": 10})
        a = self.act("position", dict(BUY, req="abcdefgh"))
        b = self.act("position", dict(BUY, req="abcdefgh"))
        self.assertEqual((a[0], b[0], b[1]["outcome"]), (200, 200, "bought"))
        self.assertEqual(self.stock()["position"]["qty"], 20)

    def test_buying_again_after_selling_everything(self):
        self.setpos({"avg_cost": 100, "qty": 10, "buy_date": "2026-01-05"})
        self.act("position", dict(BUY, op="sell", qty=10, price=150))
        code, _ = self.act("position", dict(BUY, qty=5, price=130, date="2026-12-12"))
        self.assertEqual(code, 200)
        p = self.stock()["position"]
        self.assertEqual((p["qty"], p["avg_cost"], p["buy_date"]), (5, 130, "2026-12-12"))


class NothingLost(_Base):
    def test_a_removal_that_stops_half_way_keeps_the_thesis(self):
        """The thesis left theses.json before config.json was written: the stock stayed and its thesis was gone."""
        th = self.theses()
        th["stocks"]["MAPLELEAF"] = {"thesis": "made up"}
        core.save(core.THESES, th)
        with mock.patch.object(core, "save_cfg", side_effect=OSError("disk full")), self.assertRaises(OSError):
            self.act("removestock")
        self.assertIsNotNone(self.stock())
        self.assertEqual(self.theses()["stocks"].get("MAPLELEAF"), {"thesis": "made up"})


del _Base
if __name__ == "__main__":
    unittest.main()
