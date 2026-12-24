"""The Equity "+ Add stock" form on the website (action addstock, _shared/OWNER_ACTIONS.md): the Worker's argument
rules (run in node from src/index.js), the publisher forwarding it to the agent unchanged and writing one ack line
from the agent's answer, and the public copy of the state hiding his position and thesis for a newly added stock.

    "<path to>/python.exe" -m unittest discover -s _shared/cloud/tests
"""
from __future__ import annotations

import json
import shutil
import subprocess
import unittest

from test_owner_actions import CLOUD, HERE, Base, publisher
from redact import public_state


class WorkerArgs(unittest.TestCase):
    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_checkOwnerAct_addstock_rules(self):
        r = subprocess.run(["node", str(HERE / "worker_args_check.mjs"), str(CLOUD / "src" / "index.js")],
                           capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)


class Forward(Base):
    ARGS = {"stock": "Zomato", "market": "india", "buy_price": 212.5, "qty": 40, "buy_date": "2026-03-04",
            "target": 330, "thesis": "Quick commerce", "sell_if": "share loss", "note": "n", "req": "abcdefgh",
            "title": "Zomato"}

    def test_addstock_forwarded_unchanged_and_acked_from_answer(self):
        self.fake.answers["addstock"] = (200, {"ok": True, "outcome": "added", "title": "ETERNAL · Eternal",
                                               "detail": "Added to India holdings (NSE).", "symbol": "ETERNAL"})
        out = publisher.apply_site_act(self.item("equity", "stock:new", "addstock", dict(self.ARGS)))
        self.assertEqual(out, "added")
        (path, body), = self.fake.calls
        self.assertEqual((path, body), ("/api/owner/act", {"ref": "stock:new", "action": "addstock", "args": self.ARGS}))
        (a,) = self.acks
        self.assertEqual((a["agent"], a["kind"], a["title"], a["outcome"], a["ref"]),
                         ("equity", "ack", "ETERNAL · Eternal", "added", "stock:new"))
        for secret in ("212.5", "330", "Quick commerce", "share loss"):
            self.assertNotIn(secret, json.dumps(a))

    def test_not_found_is_refused_and_dropped(self):
        self.fake.answers["addstock"] = (422, {"ok": False, "outcome": "not found", "detail": "Couldn't find it"})
        with self.assertRaises(publisher.Refused):
            publisher.apply_site_act(self.item("equity", "stock:new", "addstock", {"stock": "Nothing"}))
        self.assertEqual(self.acks, [])

    def test_busy_agent_keeps_it_queued(self):
        self.fake.answers["addstock"] = (503, {"ok": False, "outcome": "error"})
        with self.assertRaises(publisher.requests.RequestException):
            publisher.apply_site_act(self.item("equity", "stock:new", "addstock", {"stock": "AAPL"}))


class StockControlsForward(Base):
    """removestock / restorestock / position (OWNER_ACTIONS.md section 12): forwarded unchanged, acked from the answer
    (never his figures), a refusal is dropped (the page reads the reason from state `results`)."""
    POS = {"op": "sell", "qty": 4, "price": 187.25, "date": "2026-12-10", "req": "abcdefgh", "title": "Eternal"}

    def test_position_forwarded_unchanged_and_acked_without_figures(self):
        self.fake.answers["position"] = (200, {"ok": True, "outcome": "sold", "title": "ETERNAL · Eternal",
                                               "detail": "Sold some of ETERNAL. Your quantity is lower."})
        out = publisher.apply_site_act(self.item("equity", "stock:ETERNAL", "position", dict(self.POS)))
        self.assertEqual(out, "sold")
        (path, body), = self.fake.calls
        self.assertEqual((path, body), ("/api/owner/act", {"ref": "stock:ETERNAL", "action": "position", "args": self.POS}))
        (a,) = self.acks
        self.assertEqual((a["agent"], a["title"], a["outcome"], a["ref"]), ("equity", "ETERNAL · Eternal", "sold", "stock:ETERNAL"))
        self.assertNotIn("187", json.dumps(a))

    def test_remove_and_restore_are_forwarded(self):
        self.fake.answers["removestock"] = (200, {"ok": True, "outcome": "removed", "title": "ITC · ITC", "detail": "Off your list."})
        self.fake.answers["restorestock"] = (200, {"ok": True, "outcome": "restored", "title": "ITC · ITC", "detail": "Back."})
        self.assertEqual(publisher.apply_site_act(self.item("equity", "stock:ITC", "removestock", {"sell_price": 250})), "removed")
        self.assertEqual(publisher.apply_site_act(self.item("equity", "stock:ITC", "restorestock", {})), "restored")
        self.assertEqual([c[1]["action"] for c in self.fake.calls], ["removestock", "restorestock"])

    def test_refusal_is_dropped_and_busy_stays_queued(self):
        self.fake.answers["position"] = (422, {"ok": False, "outcome": "refused", "detail": "You hold 3"})
        with self.assertRaises(publisher.Refused):
            publisher.apply_site_act(self.item("equity", "stock:ETERNAL", "position", dict(self.POS)))
        self.assertEqual(self.acks, [])
        self.fake.answers["position"] = (503, {"ok": False, "outcome": "error"})
        with self.assertRaises(publisher.requests.RequestException):
            publisher.apply_site_act(self.item("equity", "stock:ETERNAL", "position", dict(self.POS)))


class PublicCopy(unittest.TestCase):
    def test_visitors_get_no_removed_list_no_results_and_no_sales(self):
        st = {"markets": {"india": {"name": "India", "currency": "INR", "stocks": [
            {"symbol": "ETERNAL", "name": "Eternal", "ref": "stock:ETERNAL", "last": 250.5,
             "position": {"avg_cost": 212.5, "qty": 36, "sales": [{"date": "2026-12-10", "qty": 4, "price": 187.25}]}}]}},
            "removed": [{"ref": "stock:ZOMATOX", "symbol": "ZOMATOX", "name": "Zomatox Ltd", "market": "india",
                         "removed": "2026-12-13", "sold": True}],
            "results": [{"req": "abcdefgh", "at": "2026-12-13T15:00:00+05:30", "action": "removestock", "ok": True,
                         "outcome": "removed", "symbol": "ZOMATOX", "name": "Zomatox Ltd", "market": "india",
                         "detail": "ZOMATOX is off your list."}]}
        full, pub = publisher.site_state("equity", st)
        self.assertNotIn("removed", pub)
        self.assertNotIn("results", pub)
        text = json.dumps(pub, ensure_ascii=False)
        for secret in ("ZOMATOX", "Zomatox", "187.25", "off your list", "abcdefgh", "212.5"):
            self.assertNotIn(secret, text)
        self.assertEqual(len(full["removed"]), 1)                                              # the owner's copy keeps both
        self.assertEqual(full["results"][0]["req"], "abcdefgh")
        self.assertEqual(public_state("equity", st).keys() & {"removed", "results"}, set())

    def test_new_stock_position_and_thesis_masked_for_visitors(self):
        st = {"markets": {"india": {"name": "India", "currency": "INR", "stocks": [
            {"symbol": "ETERNAL", "name": "Eternal", "ref": "stock:ETERNAL", "pending": True, "last": 250.5,
             "position": {"avg_cost": 212.5, "qty": 40, "target": 330, "buy_date": "2026-03-04",
                          "cost_note": "from the owner", "qty_note": "from the owner", "value": 10020.0,
                          "return_pct": 17.9, "updated": "2026-11-22"},
             "thesis": {"status": "owner", "label": "My thesis", "authorship": "My own thesis, written on the Equity page",
                        "why_own": ["Quick commerce is the growth engine."], "sell_if": "Blinkit loses share",
                        "my_note": "Check Q3", "liked_since": "Bought at about Rs 212.5 on 4 Mar 2026.",
                        "expected_return": {"target": 330, "basis": "My target price vs current price", "upside_pct": 31.7}}}]}},
            "added": [{"req": "abcdefgh", "at": "2026-11-22T15:00:00+05:30", "ok": True, "outcome": "added",
                       "symbol": "ETERNAL", "name": "Eternal", "market": "india", "detail": "Added to India holdings."}]}
        full, pub = publisher.site_state("equity", st)
        s = pub["markets"]["india"]["stocks"][0]
        self.assertEqual((s["symbol"], s["name"], s["last"]), ("ETERNAL", "Eternal", 250.5))   # tickers and prices public
        self.assertFalse({"position", "thesis", "view"} & set(s))                              # gone, not blurred: the key alone says that he owns it
        text = json.dumps(pub, ensure_ascii=False)
        for secret in ("212.5", "330", "10020", "Quick commerce", "Blinkit", "Check Q3", "2026-03-04"):
            self.assertNotIn(secret, text)
        self.assertEqual(full["markets"]["india"]["stocks"][0]["position"]["qty"], 40)          # the owner sees it all


if __name__ == "__main__":
    unittest.main()
