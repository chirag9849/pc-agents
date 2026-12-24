"""The owner's "+ Add stock" form (action addstock on stock:new, _shared/OWNER_ACTIONS.md): finding the real listing
(Yahoo Finance search is faked: no network), refusing what isn't real, writing config.json and theses.json
(his thesis is HIS: status "owner", never "Drafted by Claude"; a design rule), updating only what he filled for a stock he
already has, the ledger line (names the stock, never his figures) and the page state. Temp copies of config.json and
theses.json; the refresh, the ledger and Claude are fakes. Decision support, not advice.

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
FIX = Path(__file__).resolve().parent / "fixtures"     # made-up settings, never the owner's config.json
core.CONFIG = FIX / "config.json"

notes = core.notes
notes.FILE = Path(tempfile.mkdtemp(prefix="equity-notes-")) / "notes.json"    # never the owner's real store
NOW = datetime(2026, 11, 22, 15, 0, tzinfo=ZoneInfo("Asia/Kolkata"))


def q(symbol, name, exchange, kind="EQUITY", **kw):
    return {"symbol": symbol, "longname": name, "shortname": name.upper(), "exchange": exchange, "quoteType": kind,
            "exchDisp": {"NSI": "NSE", "BSE": "Bombay", "NMS": "NASDAQ", "TOR": "Toronto", "NGM": "NASDAQ"}.get(exchange, exchange),
            **kw}


SEARCH = {
    "Zomato": [],
    "ETERNAL.NS": [q("ETERNAL.NS", "Eternal Limited", "NSI", sector="Consumer Cyclical", industry="Internet Retail"),
                   q("ETERNAL.BO", "Eternal Limited", "BSE", industry="Internet Retail")],
    "ETERNAL": [q("1717.TW", "Eternal Materials Co., Ltd.", "TAI"),
                q("ETERNAL.BO", "Eternal Limited", "BSE", industry="Internet Retail"),
                q("ETERNAL.NS", "Eternal Limited", "NSI", industry="Internet Retail")],
    "AAPL": [q("AAPU", "Direxion Daily AAPL Bull 2X Shares", "NGM", kind="ETF"),
             q("AAPL.TO", "Apple Inc.", "TOR", industry="Consumer Electronics"),
             q("AAPL", "Apple Inc.", "NMS", sector="Technology", industry="Consumer Electronics")],
    "Maple Leaf": [q("MAPLELEAF.NS", "Maple Leaf Hotels Limited", "NSI", industry="Lodging")],
    "Gone Co": [q("GONE.NS", "Gone Co Limited", "NSI")],
}


def search(term):
    return [dict(x) for x in SEARCH.get(term, [])]


def chart(sym):
    return None if sym.startswith("GONE") else {"price": 250.5, "currency": "INR" if "." in sym else "USD", "closes": []}


class AddStock(unittest.TestCase):
    def setUp(self):
        notes.FILE.write_text(json.dumps({"notes": {}, "mutes": {}, "snoozes": {}}), encoding="utf-8")
        self.tmp = Path(tempfile.mkdtemp())
        shutil.copy(FIX / "config.json", self.tmp / "config.json")
        shutil.copy(FIX / "theses.json", self.tmp / "theses.json")
        self.lines, self.refreshes, self.searched, self.suggest = [], [], [], []
        self.p = [mock.patch.object(core, "CONFIG", self.tmp / "config.json"),
                  mock.patch.object(core, "THESES", self.tmp / "theses.json"),
                  mock.patch.object(core, "ADDED", self.tmp / "added.json"),
                  mock.patch.object(core, "STATE", self.tmp / "state.json"),
                  mock.patch.object(core, "FLAGS", core.agentlive.Flags(self.tmp / "owner_flags.json")),
                  mock.patch.object(core, "yahoo_search", side_effect=lambda t: self.searched.append(t) or search(t)),
                  mock.patch.object(core, "chart", side_effect=chart),
                  mock.patch.object(core, "suggest_tickers", side_effect=lambda t, m: self.suggest.append(t) or
                                    {"Zomato": ["ETERNAL.NS"], "Made Up Inc": ["MADEUP"], "Gone Co": []}.get(t, [])),
                  mock.patch.object(core, "ask", side_effect=AssertionError("no Claude call expected")),
                  mock.patch.object(server, "_safe_refresh", side_effect=lambda: self.refreshes.append(1)),
                  mock.patch.object(server.ledger, "record", side_effect=lambda *a, **k: self.lines.append((a, k))),
                  mock.patch.object(core, "now", return_value=NOW)]
        for p in self.p:
            p.start()

    def tearDown(self):
        for p in self.p:
            p.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def act(self, args, ref="stock:new", page=False):
        out = server.owner_act_body(json.dumps({"ref": ref, "action": "addstock", "args": args}).encode(), from_page=page)
        for t in [t for t in __import__("threading").enumerate() if t.name == "addstock-refresh"]:
            t.join(2)
        return out

    def conf(self):
        return json.loads((self.tmp / "config.json").read_text(encoding="utf-8"))

    def stock(self, sym):
        for k, m in self.conf()["markets"].items():
            for s in m["stocks"]:
                if s["symbol"] == sym:
                    return k, s
        return None

    def theses(self):
        return json.loads((self.tmp / "theses.json").read_text(encoding="utf-8"))["stocks"]

    # ---- adding ----
    def test_add_by_old_name_resolves_verifies_and_stores_his_figures_and_thesis(self):
        args = {"stock": "Zomato", "buy_price": 212.5, "qty": 40, "buy_date": "2026-03-04", "target": 330,
                "thesis": "Quick commerce is the growth engine.\n\nFood delivery margins keep rising.",
                "sell_if": "Blinkit loses share two quarters in a row", "note": "Check Q3 numbers", "req": "abcdefgh",
                "title": "Zomato"}
        code, out = self.act(args, page=True)
        self.assertEqual((code, out["outcome"], out["symbol"], out["market"]), (200, "added", "ETERNAL", "india"))
        self.assertEqual(self.suggest, ["Zomato"])                    # Yahoo knew nothing: one ticker suggestion...
        self.assertIn("ETERNAL.NS", self.searched)                    # ...checked on Yahoo before use
        k, s = self.stock("ETERNAL")
        self.assertEqual((k, s["yahoo"], s["name"], s["query"], s["sector"]),
                         ("india", "ETERNAL.NS", "Eternal", "Eternal Ltd", "Internet Retail"))
        p = s["position"]
        self.assertEqual((p["avg_cost"], p["qty"], p["target"], p["buy_date"]), (212.5, 40, 330, "2026-03-04"))
        self.assertEqual((p["cost_note"], p["target_note"]), ("from the owner", "my target, holding until then"))
        T = self.theses()["ETERNAL"]
        o = T["original"]
        self.assertEqual((o["status"], o["label"]), ("owner", "My thesis"))
        self.assertNotIn("Claude", o["authorship"])                  # a design rule: his own, not "Drafted by Claude"
        self.assertNotIn("adopted", T)
        self.assertEqual(o["why_own"], ["Quick commerce is the growth engine.", "Food delivery margins keep rising."])
        self.assertTrue(core.original_intact(o))
        self.assertIn("212.5", o["liked_since"])
        self.assertEqual((T["mine"]["sell_if"], T["mine"]["note"]), (args["sell_if"], args["note"]))
        self.assertEqual((T["expected_return"]["target"], T["expected_return"]["basis"]), (330, "My target price vs current price"))
        self.assertEqual(self.refreshes, [1])                         # prices, news and thesis sections fill the normal way
        # one ledger line from the PC page: names the stock, never his price, quantity or thesis
        (a, kw), = self.lines
        self.assertEqual((a[0], a[1], kw["outcome"], kw["ref"]), ("equity", "ack", "added", "stock:new"))
        text = json.dumps([a, kw, out], ensure_ascii=False)
        for secret in ("212.5", "330", "40 ", "Quick commerce", "Blinkit", "Check Q3"):
            self.assertNotIn(secret, text)
        added = json.loads((self.tmp / "added.json").read_text(encoding="utf-8"))
        self.assertEqual((added[-1]["req"], added[-1]["outcome"], added[-1]["symbol"]), ("abcdefgh", "added", "ETERNAL"))
        self.assertNotIn("212.5", json.dumps(added))

    def test_website_path_writes_no_ledger_line_itself(self):
        code, out = self.act({"stock": "AAPL"})                       # no Origin: the publisher writes the line
        self.assertEqual((code, out["outcome"], out["symbol"], out["market"], out["title"]), (200, "added", "AAPL", "us", "AAPL · Apple"))
        self.assertEqual(self.lines, [])
        k, s = self.stock("AAPL")
        self.assertEqual((k, s["yahoo"], s["query"]), ("us", "AAPL", "Apple"))     # the US primary line, not the ETF or .TO
        self.assertNotIn("position", s)                               # nothing filled: no empty position
        o = self.theses()["AAPL"]["original"]
        self.assertEqual((o["status"], o["why_own"]), ("none", []))

    def test_nse_line_wins_over_bse(self):
        code, out = self.act({"stock": "ETERNAL"})
        self.assertEqual(self.stock("ETERNAL")[1]["yahoo"], "ETERNAL.NS")
        self.assertEqual(self.suggest, [])                            # Yahoo found it: no Claude

    def test_market_choice_is_respected(self):
        code, out = self.act({"stock": "Maple Leaf", "market": "us"})
        self.assertEqual((code, out["outcome"]), (422, "not found"))

    # ---- never invent ----
    def test_unknown_name_refused_even_if_claude_names_a_ticker(self):
        before = (self.tmp / "config.json").read_text(encoding="utf-8")
        code, out = self.act({"stock": "Made Up Inc", "req": "zzzzzzzz"})
        self.assertEqual((code, out["outcome"]), (422, "not found"))
        self.assertIn("MADEUP", self.searched)                        # Claude's guess was checked on Yahoo, found nothing
        self.assertEqual((self.tmp / "config.json").read_text(encoding="utf-8"), before)
        self.assertEqual(self.refreshes, [])
        added = json.loads((self.tmp / "added.json").read_text(encoding="utf-8"))
        self.assertEqual((added[-1]["req"], added[-1]["ok"], added[-1]["query"]), ("zzzzzzzz", False, "Made Up Inc"))

    def test_listing_without_a_price_refused(self):
        code, out = self.act({"stock": "Gone Co"})
        self.assertEqual(code, 422)
        self.assertIsNone(self.stock("GONE"))

    def test_yahoo_down_is_retryable(self):
        with mock.patch.object(core, "yahoo_search", side_effect=core.LookupDown("down")):
            code, out = self.act({"stock": "Something New"})
        self.assertEqual((code, out["outcome"]), (503, "error"))
        self.assertFalse((self.tmp / "added.json").exists())        # 5xx: the site's queue retries; no result yet

    # ---- a stock he already has: only what he filled ----
    def test_existing_stock_updates_only_filled_fields_without_lookup(self):
        th_before = self.theses()["MAPLELEAF"]
        code, out = self.act({"stock": "MAPLELEAF", "qty": 120})
        self.assertEqual((code, out["outcome"], out["symbol"]), (200, "updated", "MAPLELEAF"))
        self.assertEqual(self.searched, [])                           # typed its ticker: no lookup at all
        p = self.stock("MAPLELEAF")[1]["position"]
        self.assertEqual((p["avg_cost"], p["target"], p["qty"]), (100, 150, 120))
        self.assertEqual(self.theses()["MAPLELEAF"], th_before)       # his chat thesis untouched
        self.assertEqual(sum(1 for m in self.conf()["markets"].values() for s in m["stocks"] if s["symbol"] == "MAPLELEAF"), 1)

    def test_existing_by_name_via_lookup_and_nothing_to_change(self):
        cfg_before = (self.tmp / "config.json").read_text(encoding="utf-8")
        code, out = self.act({"stock": "Maple Leaf"})
        self.assertEqual((code, out["outcome"]), (200, "already there"))
        self.assertEqual((self.tmp / "config.json").read_text(encoding="utf-8"), cfg_before)
        self.assertEqual(self.refreshes, [])

    def test_his_thesis_replaces_a_drafted_one_and_keeps_the_draft(self):
        old = self.theses()["MSFT"]
        code, out = self.act({"stock": "x", "thesis": "Azure and Copilot", "sell_if": "Cloud growth under 15%"}, ref="stock:MSFT")
        self.assertEqual((code, out["outcome"]), (200, "updated"))
        T = self.theses()["MSFT"]
        self.assertEqual((T["original"]["status"], T["original"]["why_own"]), ("owner", ["Azure and Copilot"]))
        self.assertNotIn("adopted", T)
        self.assertEqual(T["earlier"][-1]["why_own"], old["original"]["why_own"])
        self.assertEqual(T["earlier"][-1]["adopted"], old["adopted"])
        self.assertEqual(T["expected_return"], old["expected_return"])   # analysts' target kept (he gave no target)
        self.assertEqual(self.stock("MSFT")[1].get("position"), None)

    def test_unknown_ticker_ref_refused(self):
        code, out = self.act({"stock": "x"}, ref="stock:NOPE")
        self.assertEqual(code, 404)

    # ---- checks ----
    def test_bad_input_refused_and_nothing_written(self):
        before = (self.tmp / "config.json").read_text(encoding="utf-8")
        for args in ({"stock": ""}, {"stock": "AAPL", "buy_price": -3}, {"stock": "AAPL", "qty": "lots"},
                     {"stock": "AAPL", "buy_date": "2030-01-01"}, {"stock": "AAPL", "buy_date": "2026-02-30"},
                     {"stock": "AAPL", "market": "uk"}, {"stock": "AAPL", "thesis": "x" * 1501},
                     {"stock": "AAPL", "target": float("inf")}, {"stock": "a" * 81}):
            code, out = self.act(args)
            self.assertEqual(code, 400, args)
        self.assertEqual((self.tmp / "config.json").read_text(encoding="utf-8"), before)
        self.assertEqual(self.searched, [])

    # ---- the page ----
    def test_state_shows_new_stock_at_once_with_his_thesis_bits(self):
        core.save(core.STATE, {"markets": {"india": {"name": "India", "currency": "INR", "stocks": [
            {"symbol": "MAPLELEAF", "name": "Maple Leaf Hotels", "last": 120.0, "news": [],
             "position": {"avg_cost": 1, "target": 2}}]}}, "pings": []})
        self.act({"stock": "Zomato", "buy_price": 200, "qty": 10, "sell_if": "growth stalls", "note": "n", "req": "qwertyui"})
        st = core.public_state()
        ss = {s["symbol"]: s for s in st["markets"]["india"]["stocks"]}
        self.assertTrue(ss["ETERNAL"]["pending"])
        self.assertEqual((ss["ETERNAL"]["ref"], ss["ETERNAL"]["position"]["avg_cost"]), ("stock:ETERNAL", 200))
        self.assertEqual((ss["ETERNAL"]["thesis"]["sell_if"], ss["ETERNAL"]["thesis"]["my_note"]), ("growth stalls", "n"))
        self.assertEqual(ss["MAPLELEAF"]["position"]["avg_cost"], 100)  # the position is read fresh from config.json
        lt = ss["MAPLELEAF"]["position"]
        self.assertEqual(lt["return_pct"], round((120 / 100 - 1) * 100, 1))
        self.assertEqual(st["added"][-1]["req"], "qwertyui")

    def test_value_from_quantity(self):
        core.save(core.STATE, {"markets": {"india": {"name": "India", "currency": "INR", "stocks": [
            {"symbol": "MAPLELEAF", "name": "Maple Leaf Hotels", "last": 120.0, "news": []}]}}, "pings": []})
        self.act({"stock": "MAPLELEAF", "qty": 10})
        lt = core.public_state()["markets"]["india"]["stocks"][0]["position"]
        self.assertEqual(lt["value"], 1200.0)

    def test_sell_condition_goes_into_the_review_prompt(self):
        self.act({"stock": "MAPLELEAF", "sell_if": "the demerger is called off"})
        m = {"stocks": [{"symbol": "MAPLELEAF", "chg_1m_pct": 2.0}]}
        self.assertIn("the demerger is called off", core._review_block(m, ["MAPLELEAF"]))


class Resolve(unittest.TestCase):
    def test_pick_rules(self):
        self.assertEqual(core.pick(search("AAPL"), "AAPL", None)["symbol"], "AAPL")
        self.assertEqual(core.pick(search("ETERNAL"), "ETERNAL", None)["symbol"], "ETERNAL.NS")
        self.assertIsNone(core.pick(search("ETERNAL"), "ETERNAL", "us"))
        self.assertIsNone(core.pick([q("1717.TW", "Eternal Materials", "TAI")], "x", None))
        etf = [q("NIFTYBEES.NS", "Nippon India ETF Nifty 50 BeES", "NSI", kind="ETF")]
        self.assertEqual(core.pick(etf, "NIFTYBEES", None)["symbol"], "NIFTYBEES.NS")
        self.assertEqual(core.clean_name("Apple Inc."), "Apple")
        self.assertEqual(core.clean_name("Maple Leaf Hotels Limited"), "Maple Leaf Hotels")


if __name__ == "__main__":
    unittest.main()
