"""The Assets block (2026-12-13): market numbers, rule lines, verdicts, source links and the case for and
against (our own research from public sources) stay visible to visitors; an unlisted text field is blurred (deny by default).

    python3 -m unittest tests.test_redact_assets      (from _shared/cloud)
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import redact  # noqa: E402

ITEM = {"symbol": "GOLDBEES", "name": "Gold (GOLDBEES ETF)", "kind": "gold", "group": "Gold", "ref": "asset:GOLDBEES",
        "price": 104.37, "price_date": "2026-12-11", "chg_pct": -0.4, "closes": [100.0, 101.5], "ma_series": [None, 100.2],
        "from": "2025-12-11", "to": "2026-12-11", "headline": "Price signal on: 6.2% under its 200-day average.",
        "rules": [{"id": "trend", "label": "Under the 200-day average", "state": "on", "reason": "Price 104.37 is 6.2% under its 200-day average 111.30.",
                   "brief": "6.2% under its 200-day average", "value": -6.2}],
        "signal": {"on": True, "since": "2026-12-11T20:00:00+05:30", "rules_on": 2, "need": 2, "of": 3, "held": False},
        "research": {"at": "2026-12-11T20:01:00+05:30", "verdict": "agree", "summary": "Central banks keep buying gold.",
                     "sources": [{"name": "World Gold Council", "url": "https://www.gold.org/goldhub/x", "date": "2026-11-20"}], "note": "",
                     "secret_field": "owner private text"},
        "case_status": {"state": "failed", "text": "Claude's answer was cut off before it was finished."},
        "case_history": [{"as_of": "2026-11-01", "by": "agent", "lean": "for", "text": "Demand was strong.", "replaced": "2026-12-01",
                          "changed": ["Why you might buy, new: Central banks buy."]}],
        "case": {"symbol": "GOLDBEES", "as_of": "2026-12-01", "by": "cloud research", "what": "A gold fund.",
                 "view": {"lean": "balanced", "text": "Demand is firm but rates rise.", "confidence": "medium", "why_confidence": "Good sources."},
                 "for": [{"title": "Central banks buy", "text": "They bought 230 tonnes.", "source_ids": ["s1"], "quote": "net purchases of 230t", "from": "2026-11-01"}],
                 "against": [{"title": "Rates rise", "text": "Cash pays more.", "source_ids": ["s1"], "quote": "rates were raised again"}],
                 "change_mind": ["Banks stop buying."], "gaps": ["No Indian figure."], "surprise": "owner private text", "count": 7,
                 "facts": [{"label": "Bank buying", "value": "230 tonnes", "period": "Q3 2026", "source_id": "s1"}],
                 "sources": [{"id": "s1", "publisher": "World Gold Council", "title": "Demand Trends", "url": "https://www.gold.org/goldhub/x",
                              "date": "2026-11-03", "type": "primary"},
                             {"id": "s2", "publisher": "Odd", "title": "Odd", "url": "javascript:1", "date": "", "type": "news"}]}}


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
        self.assertEqual(self.it["signal"]["since"], ITEM["signal"]["since"][:10])      # the day only: the clock is when its ping went out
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

    def test_the_case_is_readable_and_only_an_unknown_field_is_hidden(self):
        c = self.it["case"]
        self.assertEqual((c["view"]["lean"], c["view"]["confidence"], c["as_of"], c["by"]), ("balanced", "medium", "2026-12-01", "cloud research"))
        self.assertEqual(c["sources"][0], ITEM["case"]["sources"][0])
        self.assertEqual(c["sources"][1]["url"], "")
        self.assertEqual((c["for"][0]["source_ids"], c["for"][0]["from"]), (["s1"], "2026-11-01"))
        for k in ("what", "view", "change_mind", "gaps", "for", "against", "facts"):
            self.assertEqual(c[k], ITEM["case"][k], k)
        self.assertEqual(self.it["case_history"], ITEM["case_history"])
        self.assertTrue(redact.locked(c["surprise"]))
        self.assertNotEqual(c["count"], 7)
        self.assertEqual(self.it["case_history"][0]["lean"], "for")
        self.assertEqual(self.it["case_status"], ITEM["case_status"])

    def test_the_line_about_his_switch_is_his_alone(self):
        """22 Dec 2026: visitors read "Automatic updates are off until you allow them."."""
        src = (Path(redact.__file__).parents[2] / "Equity Intelligence skill/equity/asset_case.py").read_text(encoding="utf-8")
        self.assertIn(redact.CASE_OWNER_LINE, src)               # the agent still writes this very sentence
        leaf = lambda t: redact._asset_leaf(("assets", "items", 0, "case_status", "text"), t)  # noqa: E731
        self.assertEqual(leaf(redact.CASE_OWNER_LINE + " This case is 50 days old."), "This case is 50 days old.")
        self.assertEqual(leaf(redact.CASE_OWNER_LINE), "")

    def test_the_ping_line_with_the_case_in_it_blurs_too(self):
        e = {"id": "1", "agent": "equity", "kind": "ping", "ref": "asset:GOLDBEES", "title": "GOLDBEES \u00b7 price signal on",
             "detail": "Price signal on.\nFor: Central banks buy. Against: Rates rise."}
        p = redact.public_event(e)
        self.assertEqual(p["title"], e["title"])
        self.assertTrue(redact.locked(p["detail"]))
        self.assertNotIn("Central banks", p["detail"])

    CASE = {"kind": "company", "strength": 49, "total": 71, "cap": 49, "cap_why": "A must-pass check failed.", "signal": "Reduce", "why": "It fails a check.", "if_out": "Stay out.", "if_own": "Sell a part.",
            "parts": [{"id": "debt", "name": "Can carry its debt", "ask": "?", "weight": 15, "must": True, "marks": 0, "points": 0, "found": "3.1 times.",
                                    "source": {"title": "Annual report", "publisher": "Alpha", "url": "https://example.com/ar", "date": "2026-05-24"}}],
            "failed": [{"name": "Can carry its debt", "found": "3.1 times.", "when": "The next results are due in May.", "near": False}], "unknown": [], "stop": {"n": 3, "name": "Can carry its debt", "ok": False, "why": "3.1"},
            "gates_left": 4, "chance_line": "c", "worth": {"bad": 80.0, "middle": 100.0, "good": 120.0, "price": 101.0, "currency": "INR", "unsure": False, "method": "m", "assume": "We assume a lot.", "drives": ["Sales grow 5% a year."]},
            "for": [{"text": "It earns a lot.", "publisher": "Alpha", "url": "https://example.com/ar", "date": "2026-05-24", "title": "Annual report"}], "against": [],
            "buy_if": "Under 70.", "sell_if": "Fraud.", "as_of": "2026-12-01", "stale": False, "share": "", "label": "", "unscored": "", "never": "", "stay_out": True,
            "changed": {"date": "2026-12-22", "from": "Hold", "to": "Reduce", "text": "We changed how we score."}}

    def test_the_strength_of_a_case_is_public_for_a_stock_and_an_asset(self):
        card = {**self.CARD, "case": {**self.CASE, "surprise": "owner private text", "worth": {**self.CASE["worth"], "my_cost": 55.5}}}
        st = {"markets": {"india": {"stocks": [{"symbol": "AAA", "last": 100, "card": card}]}}, "assets": {"items": [{"symbol": "GOLDBEES", "card": card}]}}
        out = redact.public_state("equity", st)
        for c in (out["markets"]["india"]["stocks"][0]["card"]["case"], out["assets"]["items"][0]["card"]["case"]):
            self.assertTrue(redact.locked(c.pop("surprise")))
            self.assertNotEqual(c["worth"].pop("my_cost"), 55.5)
            self.assertEqual(c, self.CASE)
        s = out["markets"]["india"]["stocks"][0]["card"]
        self.assertEqual((s["signal"], s["meaning"]), (self.CASE["signal"], self.CASE["why"]))      # the facts' word: his own signal can carry his target
        self.assertEqual(set(s), {"signal", "meaning", "if_out", "if_own", "what", "case"})

    def test_the_rare_chance_block_hides_what_he_holds_back(self):
        block = {"pass": [{"symbol": "AAA", "name": "Alpha", "why": "w"}], "near": [{"symbol": "BBB", "name": "Beta", "gate": "Down a lot", "why": "w", "change": "A lower price."}],
                 "checked": 12, "date": "2026-12-22", "missed": "Some names may be missing."}
        out = redact.public_state("equity", {"markets": {}, "chance": {**block, "held_back": ["AAA"]}})["chance"]
        self.assertEqual(out, block)
        self.assertIsNone(redact.public_state("equity", {"markets": {}, "chance": None})["chance"])

    CARD = {"signal": "Buy slowly", "meaning": "Worth buying in small amounts.", "confidence": 59, "what": "A gold fund.",
            "checks": [{"text": "Four or more publishers", "ok": True}], "thesis": "Banks keep buying.", "as_of": "2026-12-22",
            "outlook": {"direction": "up", "base": 100, "base_date": "2026-12-21", "unit": "$ an ounce", "by": "end of 2027", "low": 113,
                        "high": 144, "mid": 130, "low_pct": 12.6, "mid_pct": 32.6, "high_pct": 44.4, "horizon": "about 12 months",
                        "text": "They disagree.", "forecasts": [{"who": "Commerzbank", "value": 4100, "pct": 12.6, "date": "2026-12-16",
                                                                "source": "Kitco", "url": "https://www.kitco.com/x"}]},
            "points": [{"text": "A point.", "source": "Kitco", "url": "https://www.kitco.com/x", "date": "2026-12-16"}],
            "risk": "Tax cut.", "watch": ["The Fed."], "changed": {"date": "2026-12-16", "from": "Hold", "to": "Buy slowly", "text": "Cut."},
            "surprise": "owner private text"}

    def test_an_assets_card_is_readable_and_only_an_unknown_field_is_hidden(self):
        st = {"markets": {}, "assets": {"items": [{"symbol": "GOLDBEES", "case": {"card": self.CARD}}, {"symbol": "GOLDBEES", "card": self.CARD}]}}
        a, b = redact.public_state("equity", st)["assets"]["items"]
        for c in (a["case"]["card"], b["card"]):
            self.assertTrue(redact.locked(c.pop("surprise")))
            self.assertEqual(c, {k: v for k, v in self.CARD.items() if k != "surprise"})

    def test_a_stocks_card_shows_nothing_he_thinks(self):
        st = {"markets": {"india": {"stocks": [{"symbol": "AAA", "last": 100, "card": self.CARD}]}}}
        self.assertIsNone(redact.public_state("equity", st)["markets"]["india"]["stocks"][0]["card"])       # no public case: nothing at all


if __name__ == "__main__":
    unittest.main()
