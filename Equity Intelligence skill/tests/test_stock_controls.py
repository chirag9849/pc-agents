"""The owner's stock controls (actions removestock / restorestock / position on stock:<TICKER>,
_shared/OWNER_ACTIONS.md section 12): removing a stock into an archive with its thesis, adding it back, buying more
(weighted average), selling some (quantity down, average unchanged, sales kept), the refusals, and the page state.
Temp copies of config.json and theses.json with made-up stocks; the refresh and the ledger are fakes.
No money moves anywhere: it edits tracking records only.

    .venv\\Scripts\\python -I -m unittest discover -s tests -t tests
"""
import json
import shutil
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent)); import _sandbox  # noqa: E402,E702  no real data, network or key
from equity import core, server  # noqa: E402
FIX = Path(__file__).resolve().parent / "fixtures"
core.CONFIG = FIX / "config.json"
NOW = datetime(2026, 12, 13, 15, 0, tzinfo=ZoneInfo("Asia/Kolkata"))
BUY = {"op": "buy", "qty": 10, "price": 120, "date": "2026-12-10"}


class Controls(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        shutil.copy(FIX / "config.json", self.tmp / "config.json")
        shutil.copy(FIX / "theses.json", self.tmp / "theses.json")
        self.lines, self.refreshes = [], []
        self.p = [mock.patch.object(core, "CONFIG", self.tmp / "config.json"),
                  mock.patch.object(core, "THESES", self.tmp / "theses.json"),
                  mock.patch.object(core, "ADDED", self.tmp / "added.json"),
                  mock.patch.object(core, "RESULTS", self.tmp / "results.json"),
                  mock.patch.object(core, "STATE", self.tmp / "state.json"),
                  mock.patch.object(core, "FLAGS", core.agentlive.Flags(self.tmp / "owner_flags.json")),
                  mock.patch.object(server, "_safe_refresh", side_effect=lambda: self.refreshes.append(1)),
                  mock.patch.object(server.ledger, "record", side_effect=lambda *a, **k: self.lines.append((a, k))),
                  mock.patch.object(core, "now", return_value=NOW)]
        for p in self.p:
            p.start()
        self.setpos(None)

    def tearDown(self):
        for p in self.p:
            p.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def conf(self):
        return json.loads((self.tmp / "config.json").read_text(encoding="utf-8"))

    def stock(self, sym="MAPLELEAF"):
        hit = core._find(self.conf(), sym=sym)
        return hit[1] if hit else None

    def setpos(self, pos, sym="MAPLELEAF"):
        c = self.conf()
        core._find(c, sym=sym)[1].pop("position", None)
        if pos is not None:
            core._find(c, sym=sym)[1]["position"] = pos
        core.save_cfg(c)

    def act(self, action, args=None, ref="stock:MAPLELEAF", page=False):
        out = server.owner_act_body(json.dumps({"ref": ref, "action": action, "args": args or {}}).encode(), from_page=page)
        for t in [t for t in __import__("threading").enumerate() if t.name == "addstock-refresh"]:
            t.join(2)
        return out

    def theses(self):
        return json.loads((self.tmp / "theses.json").read_text(encoding="utf-8"))

    # ---------------------------------------------------------------- position: buy
    def test_buy_is_a_weighted_average(self):
        self.setpos({"avg_cost": 100, "qty": 10, "target": 150})
        code, out = self.act("position", BUY)
        self.assertEqual((code, out["outcome"]), (200, "bought"))
        p = self.stock()["position"]
        self.assertEqual((p["qty"], p["avg_cost"], p["target"]), (20, 110, 150))
        self.assertEqual(p["buy_date"], "2026-12-10")       # no earlier date was recorded: this one is the first
        self.assertNotIn("sales", p)

    def test_buy_keeps_the_first_date_and_records_the_last(self):
        self.setpos({"avg_cost": 100, "qty": 10, "buy_date": "2026-01-05"})
        self.act("position", dict(BUY, qty=5, price=130))
        p = self.stock()["position"]
        self.assertEqual((p["qty"], p["avg_cost"], p["buy_date"], p["last_buy"]), (15, 110, "2026-01-05", "2026-12-10"))

    def test_buy_with_no_position_starts_one(self):
        code, out = self.act("position", BUY)
        self.assertEqual(code, 200)
        p = self.stock()["position"]
        self.assertEqual((p["qty"], p["avg_cost"]), (10, 120))

    def test_buy_refuses_half_recorded_positions(self):
        self.setpos({"qty": 10})
        code, out = self.act("position", BUY)
        self.assertEqual((code, out["outcome"]), (422, "refused"))
        self.assertIn("no average buy price", out["detail"])
        self.setpos({"avg_cost": 100})
        self.assertEqual(self.act("position", BUY)[0], 422)
        self.assertEqual(self.stock()["position"], {"avg_cost": 100})

    # ---------------------------------------------------------------- position: sell
    def test_sell_some_lowers_the_quantity_and_keeps_the_average(self):
        self.setpos({"avg_cost": 100, "qty": 10})
        code, out = self.act("position", dict(BUY, op="sell", qty=4, price=180))
        self.assertEqual((code, out["outcome"]), (200, "sold"))
        p = self.stock()["position"]
        self.assertEqual((p["qty"], p["avg_cost"], p["sales"]), (6, 100, [{"date": "2026-12-10", "qty": 4, "price": 180}]))
        self.act("position", dict(BUY, op="sell", qty=1, price=190, date="2026-12-11"))
        self.assertEqual(len(self.stock()["position"]["sales"]), 2)

    def test_sell_more_than_held_is_refused(self):
        self.setpos({"avg_cost": 100, "qty": 10})
        code, out = self.act("position", dict(BUY, op="sell", qty=11))
        self.assertEqual((code, out["outcome"]), (422, "refused"))
        self.assertIn("can't sell", out["detail"])
        self.assertEqual(self.stock()["position"], {"avg_cost": 100, "qty": 10})

    def test_sell_with_no_quantity_recorded_is_refused_clearly(self):
        self.setpos({"avg_cost": 100, "target": 150})
        code, out = self.act("position", dict(BUY, op="sell", qty=1))
        self.assertEqual(code, 422)
        self.assertIn("No quantity is recorded", out["detail"])
        code, out = self.act("position", dict(BUY, op="sell", qty=1), ref="stock:ITC")      # no position at all
        self.assertEqual(code, 422)

    def test_sell_all_keeps_a_watch_by_default(self):
        self.setpos({"avg_cost": 100, "qty": 10})
        code, out = self.act("position", dict(BUY, op="sell", qty=10, price=150))
        self.assertEqual((code, out["outcome"]), (200, "sold"))
        self.assertEqual(self.stock()["position"]["qty"], 0)
        self.assertEqual(self.conf().get("removed", []), [])

    def test_sell_all_with_remove_archives_it_with_the_sale(self):
        self.setpos({"avg_cost": 100, "qty": 10})
        code, out = self.act("position", dict(BUY, op="sell", qty=10, price=150, remove=True))
        self.assertEqual((code, out["outcome"]), (200, "sold and removed"))
        self.assertIsNone(self.stock())
        (r,) = self.conf()["removed"]
        self.assertEqual((r["stock"]["symbol"], r["sell_price"], r["sell_date"]), ("MAPLELEAF", 150, "2026-12-10"))
        self.assertEqual(r["stock"]["position"]["sales"][0]["qty"], 10)

    def test_remove_flag_is_refused_on_a_buy_and_on_a_partial_sell_it_does_nothing(self):
        self.assertEqual(self.act("position", dict(BUY, remove=True))[0], 400)
        self.setpos({"avg_cost": 100, "qty": 10})
        self.act("position", dict(BUY, op="sell", qty=3, remove=True))
        self.assertIsNotNone(self.stock())

    # ---------------------------------------------------------------- remove and restore
    def test_remove_archives_the_entry_and_its_thesis_and_restore_brings_both_back(self):
        self.setpos({"avg_cost": 100, "qty": 10, "target": 150})
        th0 = self.theses()
        had = "MAPLELEAF" in th0["stocks"]
        code, out = self.act("removestock", {"sell_price": 160, "sell_date": "2026-12-12"})
        self.assertEqual((code, out["outcome"], out["symbol"]), (200, "removed", "MAPLELEAF"))
        self.assertIsNone(self.stock())
        self.assertNotIn("MAPLELEAF", self.theses()["stocks"])
        (r,) = self.conf()["removed"]
        self.assertEqual((r["market"], r["removed"], r["sell_price"], r["sell_date"]), ("india", "2026-12-13", 160, "2026-12-12"))
        self.assertEqual(r["thesis"], th0["stocks"].get("MAPLELEAF"))
        self.assertEqual(r["stock"]["position"]["qty"], 10)
        code, out = self.act("restorestock")
        self.assertEqual((code, out["outcome"]), (200, "restored"))
        self.assertEqual(self.stock()["position"], {"avg_cost": 100, "qty": 10, "target": 150})
        self.assertEqual(self.theses()["stocks"].get("MAPLELEAF"), th0["stocks"].get("MAPLELEAF"))
        self.assertEqual(self.conf()["removed"], [])
        self.assertEqual(self.refreshes, [1])
        self.assertTrue(had or self.theses()["stocks"].get("MAPLELEAF") is None)

    def test_remove_without_sale_details_and_unknown_stock(self):
        self.assertEqual(self.act("removestock")[1]["outcome"], "removed")
        (r,) = self.conf()["removed"]
        self.assertNotIn("sell_price", r)
        code, out = self.act("removestock", ref="stock:NOPE")
        self.assertEqual((code, out["outcome"]), (404, "refused"))
        self.assertEqual(self.act("restorestock", ref="stock:NOPE")[0], 404)
        self.assertEqual(self.act("restorestock", ref="stock:ITC")[0], 409)         # already on the page

    def test_removed_stock_leaves_the_state_at_once_and_visitors_data_is_not_needed(self):
        state = {"markets": {"india": {"stocks": [{"symbol": "ITC", "name": "ITC"}, {"symbol": "MAPLELEAF", "name": "Lemon"}]}},
                 "pings": [{"symbol": "MAPLELEAF", "id": "a", "title": "t"}, {"symbol": "ITC", "id": "b", "title": "u"}]}
        core.save(core.STATE, state)
        self.act("removestock")
        st = core.public_state()
        syms = [s["symbol"] for s in st["markets"]["india"]["stocks"]]
        self.assertNotIn("MAPLELEAF", syms)
        self.assertEqual([p["symbol"] for p in st["pings"]], ["ITC"])
        self.assertEqual([r["symbol"] for r in st["removed"]], ["MAPLELEAF"])
        self.assertEqual(set(st["removed"][0]), {"ref", "symbol", "name", "market", "removed", "sold"})   # no figures, no thesis

    # ---------------------------------------------------------------- the same checks as the website's
    def test_bad_arguments_are_refused_and_nothing_changes(self):
        self.setpos({"avg_cost": 100, "qty": 10})
        before = (self.tmp / "config.json").read_text()
        bad = [("position", dict(BUY, op="hold")), ("position", dict(BUY, qty=0)), ("position", dict(BUY, qty=-1)),
               ("position", dict(BUY, qty="10")), ("position", dict(BUY, qty=True)), ("position", dict(BUY, qty=float("inf"))),
               ("position", dict(BUY, price=0)), ("position", dict(BUY, price=1e9)), ("position", dict(BUY, date="2027-01-01")),
               ("position", dict(BUY, date="2026-02-30")), ("position", dict(BUY, date="10/12/2026")),
               ("position", {"op": "buy", "qty": 1, "price": 1}), ("position", dict(BUY, extra=1)),
               ("position", dict(BUY, req="ABC")), ("removestock", {"sell_price": -3}), ("removestock", {"sell_date": "2099-01-01"}),
               ("removestock", {"qty": 3}), ("restorestock", {"sell_price": 3})]
        for action, args in bad:
            code, out = self.act(action, args)
            self.assertEqual((code, out["outcome"]), (400, "refused"), (action, args))
        for ref in ("stock:new", "stock:itc", "task:1"):
            self.assertEqual(self.act("position", BUY, ref=ref)[0], 400 if ref != "task:1" else 400, ref)
        self.assertEqual((self.tmp / "config.json").read_text(), before)

    # ---------------------------------------------------------------- results and the ledger
    def test_results_carry_the_req_and_never_his_figures(self):
        self.setpos({"avg_cost": 100, "qty": 10})
        self.act("position", dict(BUY, op="sell", qty=3, price=187.25, req="abcdefgh"))
        self.act("position", dict(BUY, op="sell", qty=30, price=187.25, req="ijklmnop"))
        rows = json.loads((self.tmp / "results.json").read_text())
        self.assertEqual([(r["req"], r["ok"], r["outcome"]) for r in rows], [("abcdefgh", True, "sold"), ("ijklmnop", False, "refused")])
        self.assertNotIn("187", json.dumps(rows[0]))
        self.assertEqual(rows[0]["symbol"], "MAPLELEAF")

    def test_page_post_writes_one_ledger_line_without_figures(self):
        self.setpos({"avg_cost": 100, "qty": 10})
        self.act("position", dict(BUY, op="sell", qty=3, price=187.25), page=True)
        (a, k), = self.lines
        self.assertEqual(a[0], "equity")
        self.assertEqual(k["ref"], "stock:MAPLELEAF")
        self.assertNotIn("187", json.dumps([a, k], default=str))
        self.lines.clear()
        self.act("position", dict(BUY, qty=999999999999))              # refused: no ack line
        self.assertEqual(self.lines, [])
        self.act("removestock")                                         # the website path: no Origin, the publisher acks
        self.assertEqual(self.lines, [])


if __name__ == "__main__":
    unittest.main()
