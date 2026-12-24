"""The short card (message 308): one signal, how sure, the expected return, and few words, the same for assets and stocks."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _sandbox  # noqa: E402,F401  (first: the tests never touch the real data folder)
import json
import re
import shutil
import subprocess
import tempfile
import unittest
from datetime import timedelta
from unittest import mock

import test_case  # noqa: E402  (its made-up fact sheet)
from equity import asset_case, assets, card, case, core

T0 = core.now()
SEED = json.loads((Path(__file__).resolve().parent.parent / "equity" / "asset_cases_seed.json").read_text(encoding="utf-8"))
CASES = SEED.get("cases", SEED)
ago = lambda n: (T0 - timedelta(days=n)).isoformat(timespec="seconds")  # noqa: E731


def stock(**kw):
    pts = [{"text": f"Point {i}.", "source": "Example Times", "url": f"https://example.com/{i}"} for i in range(5)]
    s = {"symbol": "AAA", "name": "Alpha", "sector": "Soap", "last": 100.0,
         "thesis": {"why_own": ["x"], "holds": ["a", "b"], "shaky": [], "updated": ago(3)},
         "view": {"stance": "Hold", "why": "It holds.", "expected_return": {"target": 400.0, "pct": 300.0, "basis": "My own target", "currency": "INR"}},
         "digest": {"at": ago(1), "date": ago(1)[:10], "status": "strengthening", "take": "Good quarter.", "points": pts, "watch": "Results."},
         "research": [{"broker": b, "target": v, "date": ago(4)[:10], "view": "Fine.", "source": "Example", "url": f"https://example.com/{b}"}
                      for b, v in (("A", 115), ("B", 120), ("C", 125))]}
    return {**s, **kw}


def good(**kw):
    """A made-up company that passes every check at 60 (test_case.py keeps the sheet), dated from today."""
    return test_case.sheet(**{"as_of": ago(20)[:10], "last_result": ago(40)[:10], "price": {"low_12m": 50.0, "low_date": ago(120)[:10], "source": "s1"},
                              "problem": {**test_case.sheet()["problem"], "date": ago(200)[:10]}, **kw})


def scored(s=None, sheet=None, rows=None, **px):
    return card.stock(s or stock(), "India", T0, rows, sheet or good(), {**test_case.PX, **px})


class Signals(unittest.TestCase):
    def test_every_signal_has_a_plain_meaning(self):
        for sig in ("Buy slowly", "Watch", "Hold", "Reduce", "Sell", "Small share only", "Not scored", "No signal yet"):
            self.assertTrue(card.SIGNALS[sig])

    def test_the_signal_and_the_strength_come_from_the_facts(self):
        c = scored()
        self.assertEqual((c["signal"], c["case"]["strength"]), ("Buy slowly", 100))
        self.assertNotIn("confidence", c)
        self.assertNotIn("checks", c)

    def test_broker_targets_never_make_a_signal(self):
        for v in (1.0, 9000.0):
            s = stock(research=[{**r, "target": v} for r in stock()["research"]])
            self.assertEqual(scored(s, good(problem=None))["signal"], "Hold")
            self.assertEqual(card.stock(s, "India", T0)["signal"], "No signal yet")

    def test_a_dear_bank_is_kept_but_not_added_to(self):
        five = [{"name": n, "value": v, "why": "w", "source": "s1"} for n, v in (("Bad loans", "1%"), ("cushion", "17%"), ("Margin", "3%"), ("deposits", "80"), ("return on assets", "2%"))]
        m = {"now": 2.0, "average": 1.5, "at_price": 60.0, "of": "its own money per share", "since": "over ten years"}
        c = scored(None, good(kind="lender", five=five, multiple=m), price=60.0)
        self.assertEqual((c["signal"], c["if_own"], c["case"]["if_own"]), ("Hold", card.KEEP, card.KEEP))


class Steady(unittest.TestCase):
    """Round 7: a word that only the price would change waits for 10 closes in a row; figures and events count at once."""
    def play(self, prices, facts=None, first=None, change=None, live=lambda i, p: p):
        """Each weekday: the morning card at the last close, a second look at a live price, both in the log. -> [(word, card)]"""
        path, out, day, closes = Path(tempfile.mkdtemp()) / "log.jsonl", [], T0.replace(hour=9, minute=0, second=0, microsecond=0), []
        f = facts or good()
        for i, p in enumerate(prices):
            while day.weekday() > 4:
                day += timedelta(days=1)
            f = change[1] if change and i == change[0] else f
            for t, px in ((day, closes[-1][1] if closes else p), (day.replace(hour=14), live(i, p))):
                c = card.stock(stock(), "India", t, None, f, {**test_case.PX, "price": px, "closes": list(closes)}, case.past(path).get("stock:AAA"))
                case.log_scores(path, {"stock:AAA": (c["case"], px)}, t)
                out.append((c["signal"], c))
            closes.append((day.date().isoformat(), p))
            day += timedelta(days=1)
        return out

    @staticmethod
    def turns(out):
        w = [x[0] for x in out]
        return [(a, b) for a, b in zip(w, w[1:]) if a != b]

    def bad(self):                                      # two failed key checks: only then can a price lead to a Sell
        f = good()
        for y in f["years"]:
            y.update(roce_after_tax=8, ocf=60)
        return f

    def line(self, f, words, lo, hi):
        """The price at which the word of the facts turns."""
        word = lambda p: case.firm(f, {**test_case.PX, "price": p}, T0)["signal"]  # noqa: E731
        self.assertEqual((word(lo), word(hi)), words)
        while hi - lo > 0.01:
            m = (lo + hi) / 2
            lo, hi = (m, hi) if word(m) == words[0] else (lo, m)
        return lo

    def test_a_price_that_wobbles_3_percent_for_60_days_changes_nothing(self):
        waves, twice = [(1, -1), (1, 1, 1, -1, -1, -1), (1,) * 9 + (-1,) * 9], lambda i, v: v * (1.01 if i % 2 else 0.99)  # noqa: E731
        for f, words, lo, hi, some, live in ((good(), ("Buy slowly", "Hold"), 60, 90, [(a, w) for a in (1, -1) for w in waves], twice),
                                             (self.bad(), ("Reduce", "Sell"), 100, 400, [(1, waves[2])], lambda i, v: v)):       # a Sell is slow to work out
            x = self.line(f, words, lo, hi)
            for start, wave in some:
                p = [x * (1 + 0.03 * start * wave[i % len(wave)]) for i in range(60)]
                self.assertEqual({case.firm(f, {**test_case.PX, "price": v}, T0)["signal"] for v in set(p)}, set(words))      # the word of the day alone would flicker
                with mock.patch.object(case, "sureness", lambda out, *_: {k: v for k, v in out.items() if k != "near_sell"}):       # slow, and not what is tested
                    self.assertEqual(self.turns(self.play(p, f, live=live)), [], (words, start, wave))

    def test_a_price_that_crosses_and_stays_changes_the_word_once_after_10_closes(self):
        x = self.line(good(), ("Buy slowly", "Hold"), 60, 90)
        out = self.play([x * 0.97] * 20 + [x * 1.03] * 40, live=lambda i, p: x * 0.97 if i == 25 else p)      # one look inside a day, back over the line, breaks nothing
        self.assertEqual(self.turns(out), [("Buy slowly", "Hold")])
        i = next(i for i, (w, _) in enumerate(out) if w == "Hold")
        self.assertEqual(i, 2 * 30)                                        # the morning after the 10th close
        held, new = out[i - 1][1]["case"], out[i][1]["case"]
        self.assertEqual(held["held"], {"to": "Hold", "n": 9, "price": "₹70"})
        self.assertIn("Close to the line: at today's price this would be Hold", held["sure"])
        self.assertEqual((held["signal"], held["strength"] >= 85, new["held"]), ("Buy slowly", True, None))
        self.assertEqual((new["changed"]["from"], new["changed"]["to"]), ("Buy slowly", "Hold"))
        self.assertIn("The price did it, not the business: 10 closes in a row", new["changed"]["text"])
        self.assertEqual(out[-1][1]["case"]["changed"]["text"], new["changed"]["text"])       # and it is still told weeks later

    def test_a_new_figure_changes_the_word_at_once_and_says_which(self):
        out = self.play([90.0] * 10, change=(5, self.bad()))
        self.assertEqual(self.turns(out), [("Hold", "Reduce")])
        self.assertEqual(out[10][0], "Reduce")
        self.assertIn("New figures moved a check. ", out[10][1]["case"]["changed"]["text"])
        event = good()
        event["blockers"]["loss_with_cash_burn"] = {"value": True, "why": "Seen.", "source": "s1"}
        out = self.play([90.0] * 10, change=(5, event))
        self.assertEqual((self.turns(out), out[-1][1]["case"]["changed"]["text"]), ([("Hold", "Reduce")], "New: it loses money and burns cash."))
        open_ = good()
        open_["blockers"]["accounts_in_doubt"] = {"value": True, "kind": "open", "why": "Its controls failed.", "source": "s1"}
        self.assertEqual(self.play([90.0] * 10, change=(5, open_))[10][0], "Reduce")

    def test_a_new_figure_that_moves_nothing_does_not_end_the_wait(self):
        x = self.line(good(), ("Buy slowly", "Hold"), 60, 90)
        out = self.play([x * 0.97] * 5 + [x * 1.03] * 8, change=(8, good(buy_if="Another line.")))
        self.assertEqual(self.turns(out), [])

    def test_a_fund_waits_for_10_closes_too(self):
        word = lambda p, day: "Hold" if p > 100 else "Watch"  # noqa: E731
        c = {**case.asset("index", None, None, None, T0), "signal": "Hold", "strength": 60, "basis": "b"}
        seen = {"since": ago(60)[:10], "last": "Watch", "rules": case.RULES, "agreed": {"day": ago(12)[:10], "price": 99, "basis": "b"}}
        closes = lambda *up: [(ago(20 - i)[:10], 101 if u else 99) for i, u in enumerate(up)]  # noqa: E731
        for up, sig in (((0,) + (1,) * 9, "Watch"), ((0,) + (1,) * 10, "Hold"), ((1,) * 9 + (0,) + (1,) * 9, "Watch"), ((), "Watch")):
            self.assertEqual(card.steady(c, word, seen, closes(*up), T0)["signal"], sig, up)

    def agrees(self, c, price, line):
        """For a first-time reader: the word, the number, the action line and the sentence under the word say one thing."""
        K, low = c["case"], price <= line
        if c["signal"] == "Buy slowly":
            self.assertGreaterEqual(K["strength"], 85)
            self.assertEqual(c["if_out"].startswith("Buy, "), low, price)
            self.assertEqual(c["if_out"].startswith("Wait. Today's price is above the "), not low, price)
            self.assertEqual("You can add" in c["if_own"], low)
            if not low:
                shown = float(re.search(r"[\d,.]*\d", K["held"]["price"])[0].replace(",", ""))
                self.assertTrue(line - 1 < shown <= line + 0.02 and shown < price, (shown, line, price))
                self.assertIn("don't buy now", K["why"])
                self.assertIn("so far", K["sure"])
                self.assertNotIn("rare chance", (K["why"] + K["tag"]).lower())
        else:
            self.assertLess(K["strength"], 85)
            self.assertEqual((c["if_out"], K["wait"]), (card.DONT, ""))
            if low:                                     # a rare chance waits, and the card says so from the first day
                self.assertEqual(K["held"]["to"], "Buy slowly")
                self.assertRegex(K["sure"], r"^Close to the line: at today's price this would be Buy slowly\..*; so far (none|\d)\.$")
        self.assertIn(c["signal"], ("Buy slowly", "Watch", "Hold"))
        rows = case.chance_block({"AAA": ("Alpha", K)})
        self.assertEqual([p["symbol"] for p in rows["pass"]], ["AAA"] if c["signal"] == "Buy slowly" and low else [])
        if K["wait"] or low and c["signal"] != "Buy slowly":
            self.assertEqual(rows["near"][0]["gate"], "Price")

    def test_the_card_never_says_buy_above_the_line(self):
        x = self.line(good(), ("Buy slowly", "Hold"), 60, 90)
        looks = []
        live = lambda i, p: (looks.append(p), p)[1]  # noqa: E731
        out = self.play([x * 0.97] * 3 + [x * 1.03] * 14, live=live)
        px = [v for i, p in enumerate(looks) for v in ((looks[i - 1] if i else p), p)]
        for (_, c), p in zip(out, px):
            self.agrees(c, p, x)
        first = next(c for (_, c), p in zip(out, px) if p > x)              # the first look above the line
        self.assertEqual((first["signal"], first["case"]["held"], first["case"]["tag"]), ("Buy slowly", {"to": "Hold", "n": 0, "price": "₹70"}, "Wait: above our buying price"))
        self.assertIn("The number waits with its word", first["case"]["cap_why"])
        self.assertIn("so far none.", first["case"]["sure"])
        self.assertEqual(self.turns(out), [("Buy slowly", "Hold")])

    def test_the_action_line_follows_a_wobble_while_the_word_stands(self):
        x = self.line(good(), ("Buy slowly", "Hold"), 60, 90)
        for start, word in ((-1, "Buy slowly"), (1, "Hold")):
            p = [x * (1 + 0.03 * start * (-1) ** (i // 2)) for i in range(30)]
            out = self.play(p)
            for i, (w, c) in enumerate(out):
                self.assertEqual(w, word)
                self.agrees(c, p[i // 2] if i % 2 or not i else p[i // 2 - 1], x)
            self.assertEqual(len({c["if_out"][:5] for _, c in out}), 2 if word == "Buy slowly" else 1)

    def test_a_rare_chance_says_it_waits_from_the_first_day(self):
        x = self.line(good(), ("Buy slowly", "Hold"), 60, 90)
        out = self.play([x * 1.03] * 3 + [x * 0.97] * 14)
        c = out[7][1]                                                      # the second look of the day it fell
        self.assertEqual((out[6][0], c["signal"], c["case"]["held"]), ("Hold", "Hold", {"to": "Buy slowly", "n": 0}))
        self.agrees(c, x * 0.97, x)
        self.assertEqual(self.turns(out), [("Hold", "Buy slowly")])
        self.assertTrue(out[-1][1]["if_out"].startswith("Buy, "))

    def waits(self, f, words, **px):
        """A Buy slowly that today's checks alone would not give: it says Wait with the reason, at once, everywhere; then the word follows."""
        x, day = {**test_case.PX, "price": 60.0}, T0 - timedelta(days=1)
        before = card.stock(stock(), "India", day, None, good(problem={**good()["problem"], "date": f["problem"]["date"]}), x)
        self.assertEqual((before["signal"], before["if_out"][:4]), ("Buy slowly", "Buy,"))
        seen = {"since": ago(40)[:10], "last": "Buy slowly", "rules": case.RULES, "agreed": {"day": day.date().isoformat(), "price": 60.0, "basis": before["case"]["basis"]}}
        now = {**x, **px}
        c = card.stock(stock(), "India", T0, None, f, now, seen)
        K = c["case"]
        self.assertEqual((c["signal"], c["if_own"], K["tag"], K["held"]), ("Buy slowly", card.KEEP, "Wait: not a buy today", {"to": K["held"]["to"], "n": 0}))
        self.assertEqual(c["if_out"], "Wait. " + words)
        self.assertGreaterEqual(K["strength"], 85)
        self.assertIn("don't buy now", K["why"])
        self.assertIn("so far none", K["sure"])
        rows = case.chance_block({"AAA": ("Alpha", K)})
        self.assertEqual((rows["pass"], rows["near"][0]["why"]), ([], words))
        after = card.stock(stock(), "India", T0 + timedelta(days=30), None, f, {**now, "closes": [((T0 + timedelta(days=i)).date().isoformat(), now["price"]) for i in range(1, 11)]}, seen)
        self.assertEqual(after["signal"], K["held"]["to"])
        self.assertEqual(after["if_out"], card.DONT)
        return after["case"]

    def test_wait_when_the_price_fell_too_far(self):
        K = self.waits(good(), "Down too much: 61% below its high. A fall of over 60% is more often a broken company.", price=39.0, low=39.0)
        self.assertIn("The price did it, not the business", K["moved"])
        self.assertTrue(K["changed"]["text"].startswith("The price did it"))

    def test_wait_when_the_whole_market_crashed(self):
        K = self.waits(good(), "The whole market is 25% below its high. Then an index fund is the answer, not one company.", index=75.0, index_high=100.0)
        self.assertIn("Time or the wider market did it", K["moved"])

    def test_wait_when_the_event_is_older_than_a_year(self):
        K = self.waits(good(problem={**good()["problem"], "date": ago(366)[:10]}), "The bad event is more than a year old, so it no longer explains the price.")
        self.assertIn("Time or the wider market did it", K["moved"])

    def test_a_word_that_time_moved_is_not_told_as_a_price(self):
        c = {**case.asset("index", None, None, None, T0), "signal": "Hold", "strength": 60, "basis": "b"}
        seen = {"since": ago(60)[:10], "last": "Buy slowly", "rules": case.RULES, "agreed": {"day": ago(12)[:10], "price": 99, "basis": "b"}}
        K = card.steady(c, lambda p, day: "Hold", seen, [], T0, 100, "INR")
        self.assertEqual((K["wait"], K["sure"][:46]), ("Today's checks alone give 60, and a buy needs 85.", "Close to the line: today this would be Hold. T"))
        K = card.steady(c, lambda p, day: "Hold", {**seen}, [(ago(12 - i)[:10], 99) for i in range(11)], T0, 100, "INR")
        self.assertIn("Time or the wider market did it", K["moved"])

    def test_his_own_bad_news_and_a_price_above_the_line_agree(self):
        x = self.line(good(), ("Buy slowly", "Hold"), 60, 90)
        seen = {"since": ago(9)[:10], "last": "Buy slowly", "rules": case.RULES, "agreed": {"day": ago(3)[:10], "price": x * 0.97, "basis": ""}}
        s = stock(digest={**stock()["digest"], "status": "weakening"})
        for k, words in ((1.03, "Today's price is above the"), (0.97, "It passes every check")):
            c = card.stock(s, "India", T0, None, good(), {**test_case.PX, "price": x * k}, seen)
            self.assertEqual((c["signal"], c["if_out"]), ("Watch", card.DONT))
            self.assertIn(words, c["meaning"])

    def test_a_fund_and_a_property_trust_say_wait_too(self):
        day = T0.date().isoformat()
        of = lambda **k: {"date": day, "good_days": 200, **k}  # noqa: E731
        facts = {"kind": "reit", "payout": of(last_4=11.0, before_4=10.0), "debt": of(v=20), "full": of(v=97), "fixed": of(v=90)}
        bonds, cse = {"IN": {"pct": 7.0, "date": day}}, {"view": {"lean": "for"}, "as_of": day}
        with mock.patch.object(case, "ONE_OWNER", set()):                  # today a trust stops at 84, so this line is only reached if that ever changes
            word = lambda p: case.asset("reit", facts, {"price": p}, {"lean": "for", "as_of": day}, T0, bonds)["signal"]  # noqa: E731
            lo, hi = 100.0, 200.0
            self.assertEqual((word(lo), word(hi)), ("Buy slowly", "Hold"))
            while hi - lo > 0.01:
                m = (lo + hi) / 2
                lo, hi = (m, hi) if word(m) == "Buy slowly" else (lo, m)
            seen = {"since": ago(30)[:10], "last": "Buy slowly", "rules": case.RULES, "agreed": {"day": ago(2)[:10], "price": lo * 0.97, "basis": ""}}
            for k in (1.03, 0.97, 1.001, 0.999):
                c = card.asset(cse, [], T0, None, None, "reit", facts, {"price": lo * k}, bonds, seen, [])
                self.assertEqual((c["signal"], c["if_out"][:4]), ("Buy slowly", "Wait" if k > 1 else "Buy,"))
        c = {**case.asset("index", None, None, None, T0), "signal": "Hold", "strength": 80, "basis": "b"}
        K = card.steady(c, lambda p, d: "Buy slowly" if p <= 25000.7 else "Hold", {**seen, "agreed": {**seen["agreed"], "price": 24000, "basis": "b"}}, [], T0, 25900.0, "INR")
        self.assertEqual((K["held"]["price"], card.lines("Buy slowly", K)["if_out"], K["strength"]), ("₹25,000", "Wait. Today's price is above the ₹25,000 we would pay.", 85))

    def test_new_rules_change_the_word_at_once(self):
        x = self.line(good(), ("Buy slowly", "Hold"), 60, 90)
        seen = {"since": "2026-12-01", "last": "Hold", "rules": "older", "agreed": {"day": "2026-12-01", "price": x * 1.03, "basis": "", "marks": {}, "fails": []}}
        c = card.stock(stock(), "India", T0, None, good(), {**test_case.PX, "price": x * 0.97}, seen)
        self.assertEqual((c["signal"], c["case"]["changed"]["text"]), ("Buy slowly", case.OURS))

    def test_todays_price_is_not_a_close_while_the_session_is_on(self):
        s = {"last": 100, "last_date": "2026-12-22", "history_1m": [{"d": "2026-12-21", "close": 99}, {"d": "2026-12-22", "close": 100}]}
        for fresh, n in (("live", 1), ("delayed", 1), ("last close", 2)):
            s["now"] = {"price": 100, "at": "2026-12-22T11:00:00+05:30", "freshness": fresh}
            self.assertEqual(len(core.case_px(s, {"currency": "INR"}, None)["closes"]), n)


class What(unittest.TestCase):
    def test_a_stock_is_described_in_one_natural_sentence(self):
        for s, m, want in (
                ({"name": "Nvidia", "sector": "Semiconductors"}, "US", "Nvidia is a company in the semiconductors sector, listed in the US."),
                ({"name": "ITC", "sector": "FMCG"}, "India", "ITC is a company in the everyday goods sector, listed in India."),
                ({"name": "Amazon", "sector": "Internet retail / cloud"}, "US", "Amazon is a company in the internet retail and cloud sector, listed in the US."),
                ({"symbol": "QQQ", "sector": "ETF"}, "US", "QQQ is an exchange-traded fund, listed in the US."),
                ({"name": "Acme", "sector": "Equity"}, "India", ""),
                ({"symbol": "X"}, "India", "")):
            self.assertEqual(card.what(s, m), want)

    def test_the_checks_are_no_longer_private(self):
        js = (Path(card.__file__).parents[1] / "ui" / "eq.js").read_text(encoding="utf-8")
        self.assertNotIn("Which checks passed", js)                             # 22 Dec 2026: the checks are public facts now


FACTS = case.load_assets()


def acard(k, c=None, rows=None, price=None):
    return card.asset(c or CASES[k], [], T0, rows or [], price, FACTS[k]["kind"], FACTS[k], {"price": 110.0, "ma": 100.0})


class Assets(unittest.TestCase):
    def cards(self):
        self.assertEqual(len(CASES), 8)
        return {k: acard(k) for k in CASES}

    def test_the_eight_cards_have_one_shape_and_few_words(self):
        keys = None
        for k, c in self.cards().items():
            keys = keys or set(c)
            self.assertEqual(set(c), keys, k)
            self.assertIn(c["signal"], card.SIGNALS)
            n = c["case"]["strength"]
            self.assertTrue(n is None if FACTS[k]["kind"] in case.SMALL else 0 < n <= 100, k)
            self.assertLessEqual(len(c["points"]), 3)
            self.assertLessEqual(len(c["watch"]), 2)
            self.assertTrue(all(p["source"] and p["url"].startswith("https://") for p in c["points"]), k)
            words = " ".join([c["what"], c["thesis"], c["risk"], c["changed"]["text"], *c["watch"], *(p["text"] for p in c["points"])])
            self.assertLess(len(words.split()), 200, k)
            self.assertNotRegex(words, r"[\u2013\u2014]")

    def test_returns_come_from_the_named_forecasts(self):
        for k, c in self.cards().items():
            o = c["outlook"]
            if not o:
                self.assertEqual(k, "MOMENTUM30")
                continue
            self.assertTrue(all(f["who"] and f["url"].startswith("https://") for f in o["forecasts"]), k)
            extra = (o["income_pct"] or 0) - (o["cost_pct"] or 0)
            self.assertAlmostEqual(o["low_pct"], (o["low"] / o["base"] - 1) * 100 + extra, delta=1.0, msg=k)
            self.assertTrue(o["low_pct"] <= o["mid_pct"] <= o["high_pct"], k)

    def test_the_card_uses_the_price_in_the_header(self):
        """Embassy, 22 Dec 2026: 421.79 in the header, 423 on the card."""
        c = acard("EMBASSY", price=(420.0, "2026-12-21"))
        self.assertEqual((c["outlook"]["base"], c["outlook"]["base_date"]), (420.0, "2026-12-21"))
        self.assertAlmostEqual(c["outlook"]["mid_pct"], (455 / 420 - 1) * 100 + 6.6, delta=0.1)
        for k in ("EMBASSY", "BIRET"):
            self.assertFalse([p for p in CASES[k]["short"]["points"] if "costs Rs" in p["text"]], k)

    def test_a_thing_is_said_once(self):
        """Gold, 22 Dec 2026: the same Commerzbank cut stood in the key points and in what changed."""
        for k, c in self.cards().items():
            self.assertFalse([p for p in c["points"] if card.same(p, c["changed"])], k)
        gold = json.loads(json.dumps(CASES["GOLDBEES"]))
        gold["short"]["points"][2] = {"text": "It expects $4,100 by the end of 2027, down from $5,000.", "source_id": "s13"}
        self.assertEqual(len(card.asset(gold, [], T0, [])["points"]), 2)

    def test_the_seeds_pass_the_agents_own_checks(self):
        for k, c in CASES.items():
            self.assertFalse(asset_case.problems(c), k)


class Stocks(unittest.TestCase):
    def test_broker_targets_come_before_his_own(self):
        c = card.stock(stock(), "India", T0, [])
        self.assertEqual((c["outlook"]["low"], c["outlook"]["high"], c["outlook"]["mid_pct"]), (115, 125, 20.0))

    def test_his_own_target_alone_never_makes_a_buy(self):
        c = card.stock(stock(research=[]), "India", T0, [])
        self.assertEqual(c["signal"], "No signal yet")
        self.assertIn("My own target", c["outlook"]["text"])

    def test_his_own_target_is_named_as_one(self):
        self.assertEqual(card.stock(stock(research=[]), "India", T0)["outlook"]["text"], "My own target, not a forecast.")

    def test_old_items_leave_the_card(self):
        s = stock()
        s["digest"]["at"] = ago(card.POINT_DAYS + 5)
        for r in s["research"]:
            r["date"] = ago(card.POINT_DAYS + 5)[:10]
        c = card.stock(s, "India", T0, [])
        self.assertEqual((c["points"], c["watch"]), ([], []))
        self.assertNotIn("Good quarter", c["thesis"])
        self.assertLessEqual(len(card.stock(stock(), "India", T0, [])["points"]), 3)

    def test_no_facts_on_record_means_no_signal(self):
        c = card.stock({"symbol": "Z", "name": "Zed", "last": 10}, "India", T0, None)
        self.assertEqual((c["signal"], c["case"]["strength"], c["outlook"]), ("No signal yet", None, None))

    def test_same_shape_as_an_asset(self):
        self.assertEqual(set(card.stock(stock(), "India", T0, [])), set(card.asset(CASES["GOLDBEES"], [], T0, [])))

    def test_a_broken_thesis_is_a_sell(self):
        s = stock()
        s["digest"]["status"] = "broken"
        self.assertEqual(card.stock(s, "India", T0, [])["signal"], "Sell")
        self.assertEqual(scored(s)["signal"], "Sell")

    def test_fresh_bad_news_holds_a_buy_back(self):
        weak, shaky = stock(), stock()
        weak["digest"]["status"] = "weakening"
        shaky["thesis"]["shaky"] = ["x", "y"]
        for s in (weak, shaky, stock(view={"stance": "Review", "why": "x"})):
            c = scored(s)
            self.assertEqual((c["signal"], c["case"]["signal"]), ("Watch", "Buy slowly"))
            self.assertIn("bad news", c["meaning"])
        risk = stock()
        risk["digest"]["status"] = "at_risk"
        self.assertEqual(scored(risk)["signal"], "Reduce")

    def test_a_lender_can_still_be_a_sell_by_its_own_reason(self):
        self.assertEqual(scored(sheet=good(kind="lender"))["signal"], "No signal yet")
        s = stock()
        s["digest"]["status"] = "broken"
        self.assertEqual(scored(s, good(kind="lender"))["signal"], "Sell")


class Reasons(unittest.TestCase):
    """2026-12-22: the sentence under a signal names what really set it."""
    def test_his_own_target_reached_says_so(self):
        s = stock(position={"qty": 5, "avg_cost": 60.0, "target": 95.0},
                  view={"stance": "Trim", "why": "Past my target.", "expected_return": {"target": 95.0, "pct": -5.0, "basis": "My own target", "currency": "USD"}})
        c = card.stock(s, "US", T0, [], good(), test_case.PX)
        self.assertEqual(c["signal"], "Reduce")
        self.assertEqual(c["meaning"], "Your own target of $95 is reached. On the facts alone this would be Buy slowly.")
        self.assertIn("The facts alone give no signal", card.stock(s, "US", T0, [])["meaning"])

    def test_every_signal_says_what_to_do_with_and_without_the_share(self):
        for sig in card.SIGNALS:
            x = card.lines(sig, {"kind": "gold"} if sig == "Small share only" else None)
            self.assertTrue(x["if_out"].endswith(".") and x["if_own"].endswith("."), sig)
        s = stock(position={"qty": 5, "avg_cost": 60.0})
        own, other = (card.stock(x, "US", T0, [], good(), test_case.PX) for x in (s, stock(position=None)))
        self.assertEqual((own["if_out"], own["if_own"]), (other["if_out"], other["if_own"]))         # both lines, so neither says what he owns
        s["view"] = {"stance": "Trim", "why": "x", "expected_return": {"target": 95.0, "currency": "USD"}}
        c = card.stock(s, "US", T0, [], good(), test_case.PX)
        self.assertEqual((c["if_own"], c["case"]["if_own"]), (card.LINES["Reduce"][1], card.LINES["Buy slowly"][1]))    # the public case does not show his target

    def test_a_point_carries_its_sources_date_or_none(self):
        s = stock(news=[{"url": "https://example.com/0", "at": "2026-12-03T10:00:00+05:30", "title": "x"}])
        p = card.stock(s, "India", T0, [])["points"]
        self.assertEqual(p[0]["date"], "2026-12-03")
        self.assertEqual({q["date"] for q in p[1:]}, {""})


class Forecasts(unittest.TestCase):
    """2026-12-22: a forecaster on record for the same end date is in the list the range is made from."""
    def test_gold_and_nifty_use_every_forecaster_on_record(self):
        for k, who, low, mid, high, sig in (("GOLDBEES", "J.P. Morgan", 4100, 4650, 5250, "Small share only"), ("NIFTY50", "Jefferies", 28000, 28750, 30230, "Buy slowly")):
            c = acard(k)
            o = c["outlook"]
            self.assertIn(who, [f["who"] for f in o["forecasts"]])
            self.assertEqual((o["low"], o["mid"], o["high"], c["signal"]), (low, mid, high, sig))

    def test_silver_says_why_the_yearly_averages_are_left_out(self):
        self.assertIn("are left out: they are not for the end of the year", card.asset(CASES["SILVERBEES"], [], T0, [])["outlook"]["text"])


class PageWords(unittest.TestCase):
    JS = (Path(card.__file__).parents[1] / "ui" / "eq.js").read_text(encoding="utf-8")

    def test_a_move_that_rounds_to_zero_is_neither_up_nor_down_and_an_open_market_has_no_close_today(self):
        whole = subprocess.run(["node", "--check", str(Path(card.__file__).parents[1] / "ui" / "eq.js")], capture_output=True, timeout=60)
        self.assertEqual(whole.returncode, 0, whole.stderr[:400])       # one name used twice stops the whole page
        pre = "const L=()=>false,isNum=(v)=>typeof v==='number'&&isFinite(v);"
        rows = "\n".join(re.search(r"^  const %s = .*$" % n, self.JS, re.M).group(0) for n in ("rnd0", "signed"))
        out = subprocess.run(["node", "-e", pre + rows + ";console.log(JSON.stringify([-0.04,0.04,-0.06,1.23].map((v)=>signed(v,1))))"],
                             capture_output=True, text=True, encoding="utf-8", timeout=60).stdout
        self.assertEqual(json.loads(out), ["0.0%", "0.0%", "\u22120.1%", "+1.2%"])
        self.assertIn('=== "today" && indiaOpen() ? "price" : "close"', self.JS)


    def test_the_words_and_their_bands_on_the_page_are_the_ones_in_the_code(self):
        rows = re.findall(r'\["(\d+) to (\d+)", "([\w ]+)"\]', re.search(r"const BANDS = .*", self.JS).group(0))
        self.assertEqual([(int(a), w.split()[0]) for a, _, w in rows], [(a, w) for a, w in case.BANDS])
        self.assertEqual([int(b) for _, b, _ in rows], [100, *(a - 1 for a, _ in case.BANDS[:-1])])

    def test_a_visitor_sees_no_block_about_his_position(self):
        self.assertIn("if (own && (!C || blk.children.length > 2)) rest.push(blk);", self.JS)
        self.assertIn("if (T && own) {", self.JS)

    def test_his_target_has_its_own_heading(self):
        self.assertIn('er.basis === OWN_TARGET ? "To my own target"', self.JS)

    @unittest.skipUnless(shutil.which("node"), "needs node")
    def test_a_source_line_never_starts_with_a_comma(self):
        i = self.JS.index("  function cite(")
        src = ("const L = () => false, fmtDay = (d) => d, h = (t, a, ...k) => k.flat().filter(Boolean).join('');\n" + self.JS[i:self.JS.index("\n  }", i) + 4]
               + "\nconsole.log(JSON.stringify([cite({date:'2026-12-03'}, ''), cite({source:'Mint',date:'2026-12-03'}), cite({source:'Mint'}), cite({})]))")
        r = subprocess.run(["node", "-e", src], capture_output=True, text=True, encoding="utf-8", timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout), ["2026-12-03", " \u00b7 Mint, 2026-12-03", " \u00b7 Mint", None])

    def test_a_failed_load_says_so(self):
        self.assertNotIn("Waiting for the first price check from the PC", self.JS)
        self.assertIn("Can't load the prices right now.", self.JS)
        for box in ("#list", "#alist", "#nlist"):
            self.assertRegex(self.JS, rf'\["{box}", "the \w+"\]')


class Log(unittest.TestCase):
    def test_a_change_is_kept_once_and_the_log_stays_short(self):
        book = {}
        for i, sig in enumerate(["Hold", "Hold", "Buy", "Hold", "Buy", "Hold", "Buy", "Hold", "Buy"]):
            card.remember(book, {"stock:A": {"signal": sig, "thesis": "Because."}}, T0 + timedelta(days=i))
        rows = book["stock:A"]
        self.assertLessEqual(len(rows), 6)
        self.assertTrue(all(a["signal"] != b["signal"] for a, b in zip(rows, rows[1:])))

    def test_what_changed_says_from_and_to(self):
        rows = [{"at": ago(9), "signal": "Hold", "why": "a"}, {"at": ago(2), "signal": "Buy", "why": "New orders."}]
        m = card.moved("Buy", rows, {"date": ago(20)[:10], "text": "Old."})
        self.assertEqual((m["from"], m["to"], m["text"], m["date"]), ("Hold", "Buy", "New orders.", ago(2)[:10]))


class Page(unittest.TestCase):
    def test_one_closed_fold_and_one_card_for_both(self):
        js = (Path(__file__).resolve().parent.parent / "ui" / "eq.js").read_text(encoding="utf-8")
        self.assertRegex(js, r"folds = \{ full: false")
        self.assertEqual(len(re.findall(r"function shortCard\(", js)), 1)
        self.assertGreaterEqual(len(re.findall(r"shortCard\(C", js)), 4)      # the function, two asset paths, one stock path


class State(unittest.TestCase):
    """public_state with and without fact sheets: an old saved state still opens."""
    def state(self, sheets, saved=None, digest=None):
        row = {"symbol": "AAA", "name": "Alpha", "sector": "Soap", "last": 60.0, "range52": {"low": 50.0, "high": 100.0}, "news": [],
               "history_1m": [{"d": "x", "close": 59.0}] * 20, **(saved or {})}
        m = {"name": "India", "currency": "INR", "stocks": [row], "benchmark": {"last": 95.0, "range52": {"low": 80.0, "high": 100.0}}}
        c = {"markets": {"india": {"stocks": [{"symbol": "AAA", "name": "Alpha"}]}}}
        load = lambda p, d: {"markets": {"india": m}} if p == core.STATE else {"AAA": [digest]} if digest and p == core.DIGESTS else d  # noqa: E731
        with mock.patch.object(core, "load", load), mock.patch.object(core, "cfg", lambda: c), mock.patch.object(case, "load", lambda: sheets), mock.patch.object(case, "load_search", lambda: None):
            return core.public_state()

    def test_a_rare_chance_is_on_top(self):
        st = self.state({"AAA": good()})
        self.assertEqual([p["symbol"] for p in st["chance"]["pass"]], ["AAA"])
        self.assertEqual(st["chance"]["held_back"], [])
        st = self.state({"AAA": good()}, digest={"at": ago(1), "status": "weakening"})
        self.assertEqual((st["chance"]["held_back"], st["markets"]["india"]["stocks"][0]["card"]["signal"]), (["AAA"], "Watch"))

    def test_an_old_state_without_facts_opens(self):
        st = self.state({}, {"card": {"signal": "Buy", "confidence": 85, "checks": []}})
        c = st["markets"]["india"]["stocks"][0]["card"]
        self.assertEqual((c["signal"], c["case"]["strength"], st["chance"]), ("No signal yet", None, None))
        self.assertIn("Not enough facts yet", c["meaning"])
        c = self.state({}, {"range52": None, "history_1m": None, "last": None})["markets"]["india"]["stocks"][0]["card"]
        self.assertEqual(c["signal"], "No signal yet")


class Visitors(unittest.TestCase):
    """The visitors' copy: a company's public facts are readable, whatever only he knows is gone."""
    @test_case.REAL_SHEETS
    def test_every_field_of_a_real_case_is_readable_and_nothing_of_his_is(self):
        sys.path.insert(0, str(Path(card.__file__).resolve().parents[2] / "_shared" / "cloud"))
        import redact
        at = case.datetime(2026, 12, 22, 9, 0, tzinfo=T0.tzinfo)
        real = {s: case.company(f, case.sheet_px(f), at) for s, f in case.load().items()}
        rows = [{"symbol": s, "name": s, "position": {"qty": 3, "avg_cost": 71.0}, "thesis": {"status": "owner"}, "view": {"stance": "Trim"},
                 "card": {"signal": "Reduce", "meaning": "Your own target is reached.", "case": c, "outlook": {"horizon": "no set date", "mid": 95.0}}} for s, c in real.items()]
        funds = [{"symbol": s, "card": {"signal": "Hold", "case": case.asset(f["kind"], f, {"price": 100.0}, None, at, case.load_bonds(at))}} for s, f in FACTS.items()]
        pub = redact.public_state("equity", {"markets": {"india": {"stocks": rows}}, "assets": {"items": funds}, "bonds": case.load_bonds(at)})
        self.assertGreater(len(rows), 9)
        for s in pub["markets"]["india"]["stocks"]:
            self.assertEqual(s["card"]["case"], json.loads(json.dumps(real[s["symbol"]])), s["symbol"])
            self.assertFalse({"position", "thesis", "view"} & set(s))
            self.assertNotIn("outlook", s["card"])
            self.assertEqual(s["card"]["signal"], real[s["symbol"]]["signal"])
            self.assertNotIn("own target", json.dumps(s))
        self.assertEqual([a["card"]["case"] for a in pub["assets"]["items"]], [json.loads(json.dumps(a["card"]["case"])) for a in funds])
        self.assertEqual(pub["bonds"], case.load_bonds(at))


class Briefs(unittest.TestCase):
    """A design rule turned the market brief off: the page promised one at 18:30 and showed those of 3 and 4 Dec on 22 Dec."""

    def state(self, days, **cfg):
        m = {"name": "India", "stocks": [], "next_brief_at": ago(-1), "last_brief_at": ago(days), "brief": {"at": ago(days), "headline": "x"}}
        c = {"markets": {"india": {"stocks": []}}, **cfg}
        load = lambda p, d: {"markets": {"india": m}} if p == core.STATE else d  # noqa: E731
        with mock.patch.object(core, "load", load), mock.patch.object(core, "cfg", lambda: c):
            return core.public_state()["markets"]["india"]

    def test_an_old_brief_and_a_brief_that_never_comes_are_not_shown(self):
        m = self.state(18, rule45=True)
        self.assertIsNone(m["brief"])
        self.assertIsNone(m["next_brief_at"])

    def test_with_briefs_on_nothing_changes(self):
        m = self.state(1)
        self.assertEqual(m["brief"]["headline"], "x")
        self.assertTrue(m["next_brief_at"])
        self.assertIsNone(self.state(4)["brief"])


if __name__ == "__main__":
    unittest.main()
