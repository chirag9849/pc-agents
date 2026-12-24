"""What tells visitors which stocks he owns is taken out twice, by the publisher (redact.hide_holdings) and by the site for a
copy an older publisher sent (hideHoldings in src/times.js). Both must take out the same (22 Dec 2026)."""
import copy
import json
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import redact  # noqa: E402

CASE = {"signal": "Hold", "why": "Fine.", "if_out": "Wait.", "if_own": "Keep it.", "strength": 67}
STOCK = {"symbol": "ITC", "name": "ITC", "ref": "stock:ITC", "last": 300.0, "a_new_field": "his", "research": [{"broker": "ICICI"}], "position": {"qty": 1}, "thesis": {"intact": True}, "view": {"stance": "Trim"},
         "digest": {"status": "intact", "title": "x"}, "digest_time": "18:00", "review": {"view": "x"}, "review_requested": True, "muted": True, "news_muted": True, "done": False,
         "snoozed_until": "2026-12-24", "news": [{"title": "Sales fall", "why": "Profit fell. This breaks the thesis.", "thesis_break": True}],
         "now": {"price": 300.0, "highlights": ["Sales fell.", "The thesis is weaker."]},
         "card": {"signal": "Reduce", "meaning": "Your own target is reached.", "what": "A company.", "thesis": "x", "outlook": {"horizon": "no set date"}, "changed": {"from": "Hold"}, "case": CASE}}
STATE = {"generated_at": "2026-12-22T12:00:00+05:30", "held": [{"title": "Later"}], "added": [{"outcome": "updated"}],
         "pings": [{"title": "ITC \u00b7 changes the thesis (negative)", "why": "Profit fell."}],
         "markets": {"india": {"name": "India", "stocks": [STOCK, {"symbol": "TCS", "card": {"signal": "Sell", "meaning": "his"}}, None], "brief": {"headline": "x", "reviews": [{"symbol": "ITC"}]}}, "us": None}}
EVENTS = [{"id": "a", "agent": "equity", "kind": "ack", "title": "ITC \u00b7 ITC", "detail": "Added to your ITC position.", "outcome": "bought", "ref": "stock:ITC", "ts": "2026-12-22T10:00:00+05:30"},
          {"id": "b", "agent": "equity", "kind": "ping", "title": "ITC \u00b7 changes the thesis (negative)", "detail": "Profit fell. The thesis is weaker.", "outcome": "", "ref": "stock-news:ITC:n", "ts": "2026-12-22T10:00:00+05:30"}]


class Hidden(unittest.TestCase):
    def test_what_stays(self):
        st = redact.hide_holdings(copy.deepcopy(STATE))
        s, t, _ = st["markets"]["india"]["stocks"]
        self.assertEqual(set(s), {"symbol", "name", "ref", "last", "news", "now", "card"})
        self.assertEqual(s["card"], {"signal": "Hold", "meaning": "Fine.", "if_out": "Wait.", "if_own": "Keep it.", "what": "A company.", "case": CASE})
        self.assertIsNone(t["card"])                    # a card from before the public case: his own signal, so nothing
        self.assertEqual((s["news"], s["now"]["highlights"]), ([{"title": "Sales fall", "why": "Profit fell."}], ["Sales fell."]))
        self.assertEqual((st["pings"][0]["title"], st.keys() & {"held", "added"}, st["markets"]["india"]["brief"]), ("ITC \u00b7 big news (negative)", set(), {"headline": "x"}))
        self.assertNotIn("thesis", json.dumps(st))

    def test_a_masked_public_copy_never_masks_by_holding(self):
        s = redact.public_state("equity", copy.deepcopy(STATE))["markets"]["india"]["stocks"][0]
        self.assertEqual((s["card"]["signal"], s["card"]["meaning"]), ("Hold", "Fine."))

    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_the_site_takes_out_the_same(self):
        r = subprocess.run(["node", str(HERE / "holdings_hidden_check.mjs")], input=json.dumps({"state": STATE, "events": EVENTS}), capture_output=True, text=True, encoding="utf-8", timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        js = json.loads(r.stdout)
        self.assertEqual(tuple(js["keys"]), redact.STOCK_PUBLIC)
        self.assertEqual(js["state"], json.loads(json.dumps(redact.hide_holdings(copy.deepcopy(STATE)))))
        for e, x in zip(EVENTS, js["events"]):
            p = redact.public_event(copy.deepcopy(e))
            self.assertEqual([x[k] for k in ("title", "detail", "outcome")], [p[k] for k in ("title", "detail", "outcome")])
        self.assertEqual([(x["outcome"], x["detail"]) for x in js["events"]], [("handled", ""), ("", "Profit fell.")])


if __name__ == "__main__":
    unittest.main()
