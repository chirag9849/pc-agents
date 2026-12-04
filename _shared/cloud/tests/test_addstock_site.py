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
from redact import locked, public_state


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


class PublicCopy(unittest.TestCase):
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
        for k, v in s["position"].items():
            self.assertTrue(locked(v), k)
        text = json.dumps(pub, ensure_ascii=False)
        for secret in ("212.5", "330", "10020", "Quick commerce", "Blinkit", "Check Q3", "2026-03-04"):
            self.assertNotIn(secret, text)
        self.assertEqual(full["markets"]["india"]["stocks"][0]["position"]["qty"], 40)          # the owner sees it all


if __name__ == "__main__":
    unittest.main()
