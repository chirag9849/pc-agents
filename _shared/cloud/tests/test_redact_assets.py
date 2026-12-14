"""The Assets block (2026-12-13): market numbers, rule lines, verdicts and source links stay visible to visitors; the
research summary is blurred like an analyst digest; an unlisted text field is blurred (deny by default).

    python3 -m unittest tests.test_redact_assets      (from _shared/cloud)
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import redact  # noqa: E402

ITEM = {"symbol": "GOLDBEES", "name": "Gold (GOLDBEES ETF)", "kind": "gold", "group": "Gold", "ref": "asset:GOLDBEES",
        "price": 104.37, "price_date": "2026-12-11", "chg_pct": -0.4, "closes": [100.0, 101.5], "ma_series": [None, 100.2],
        "from": "2025-12-11", "to": "2026-12-11", "headline": "2 of 3 rules on: 6.2% under its 200-day average.",
        "rules": [{"id": "trend", "label": "Under the 200-day average", "state": "on", "reason": "Price 104.37 is 6.2% under its 200-day average 111.30.",
                   "brief": "6.2% under its 200-day average", "value": -6.2}],
        "signal": {"on": True, "since": "2026-12-11T20:00:00+05:30", "rules_on": 2, "need": 2, "of": 3, "held": False},
        "research": {"at": "2026-12-11T20:01:00+05:30", "verdict": "agree", "summary": "Central banks keep buying gold.",
                     "sources": [{"name": "World Gold Council", "url": "https://www.gold.org/goldhub/x", "date": "2026-11-20"}], "note": "",
                     "secret_field": "owner private text"}}


class Assets(unittest.TestCase):
    def setUp(self):
        st = {"markets": {}, "assets": {"updated": "2026-12-11T20:00:00+05:30", "items": [ITEM], "need_rules": 2,
                                        "bond": {"yield": 7.22, "date": "2026-12-11", "source": "tradingeconomics.com"},
                                        "bond_note": None, "research_paused": False}}
        self.a = redact.public_state("equity", st)["assets"]
        self.it = self.a["items"][0]

    def test_market_data_and_rule_lines_stay(self):
        self.assertEqual((self.it["symbol"], self.it["price"], self.it["closes"]), ("GOLDBEES", 104.37, [100.0, 101.5]))
        self.assertEqual(self.it["rules"][0]["reason"], ITEM["rules"][0]["reason"])
        self.assertEqual(self.it["headline"], ITEM["headline"])
        self.assertEqual(self.it["signal"]["since"], ITEM["signal"]["since"])
        self.assertEqual(self.a["bond"]["yield"], 7.22)

    def test_verdict_and_sources_stay_but_the_summary_and_unknown_text_blur(self):
        r = self.it["research"]
        self.assertEqual(r["verdict"], "agree")
        self.assertEqual(r["sources"][0]["url"], "https://www.gold.org/goldhub/x")
        self.assertEqual(r["sources"][0]["name"], "World Gold Council")
        self.assertTrue(redact.locked(r["summary"]))
        self.assertTrue(redact.locked(r["secret_field"]))
        self.assertNotIn("Central banks", r["summary"])

    def test_a_non_http_source_link_is_blanked(self):
        st = {"assets": {"items": [dict(ITEM, research=dict(ITEM["research"], sources=[{"name": "x", "url": "javascript:1"}]))]}}
        self.assertEqual(redact.public_state("equity", st)["assets"]["items"][0]["research"]["sources"][0]["url"], "")


if __name__ == "__main__":
    unittest.main()
