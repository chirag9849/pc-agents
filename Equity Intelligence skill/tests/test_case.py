"""The strength of a case (messages 329 to 332): code adds it up from facts on record; what is not known earns nothing and is named."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _sandbox  # noqa: E402,F401  (first: the tests never touch the real data folder)
import copy
import json
import logging
import random
import tempfile
import unittest
from datetime import datetime, timedelta, timezone

from equity import case

# the companies' own sheets are private (company_facts.json): a copy without them skips the tests that read them
REAL_SHEETS = unittest.skipUnless(case.load(), "needs equity/company_facts.json")

T = datetime(2026, 12, 22, 9, 0, tzinfo=timezone.utc)
day = lambda n: (T - timedelta(days=n)).date().isoformat()  # noqa: E731
PX = {"price": 60.0, "high": 100.0, "low": 50.0, "index": 95.0, "index_high": 100.0, "month": [58.0, 59.0, 60.0] * 7}


def sheet(**kw):
    """A made-up company that passes every check and every gate at a price of 60."""
    years = [{"fy": f"FY{y}", "sales": 1000 + 50 * i, "ebit": 300 + 10 * i, "interest": 5, "pat": 200 + 5 * i, "ocf": 230 + 5 * i, "capex": 40,
              "debt": 50, "cash": 100, "equity": 900, "shares": 100, "assets": 1200 + 20 * i, "roce_after_tax": 25 + i % 3, "source": "s1"}
             for i, y in enumerate(range(17, 27))]
    e = {"symbol": "AAA", "name": "Alpha", "kind": "company", "market": "IN", "currency": "INR", "unit": "INR crore", "as_of": day(20), "last_result": day(40),
         "judge": {"ok": True, "why": "It sells one simple thing.", "source": "s1"}, "years": years,
         "blockers": {k: {"value": False, "why": "", "source": "s1"} for k in case.BLOCKERS},
         "problem": {"what": "A one-off recall", "date": day(200), "results_since": 2,
                     "answers": {q: {"verdict": "reversible", "why": "x", "source": "s1"} for q in case.QUESTIONS}},
         "legal": {"on": day(5), "where": "its reports and the press", "matters": []},
         "worth": {"bad": 66.0, "middle": 100.0, "good": 130.0, "method": "m", "inputs": {"a": 1}, "source": "s1"},
         "forecasts": {"change_3m_pct": 0, "cut_3y_pct": -10, "source": "s1", "date": day(5)},
         "price": {"low_12m": 50.0, "low_date": day(120), "source": "s1"},
         "for": [{"text": "It earns a lot.", "source": "s1"}], "against": [{"text": "It may lose buyers.", "source": "s1"}],
         "buy_if": "Under 70.", "sell_if": "Accounts in doubt.", "sources": [{"id": "s1", "title": "Annual report", "publisher": "Alpha", "url": "https://example.com/ar", "date": day(40), "read": True}]}
    return {**copy.deepcopy(e), **kw}


def run(f=None, **px):
    return case.company(f or sheet(), {**PX, **px}, T)


def rows(f, **kw):
    """Change the newest year."""
    f = copy.deepcopy(f)
    f["years"][-1].update(kw)
    return f


def marks(c, cid):
    return next(p["marks"] for p in c["parts"] if p["id"] == cid)


class Tables(unittest.TestCase):
    def test_every_table_adds_up_to_100_and_every_row_has_words(self):
        for name, t in [("company", case.COMPANY), *case.ASSETS.items()]:
            if name not in case.SMALL:                                          # gold and silver have no number
                self.assertEqual(sum(v[0] for v in t.values()), 100, name)
            self.assertTrue(all(v[1] and v[2].endswith("?") for v in t.values()), name)

    def test_price_is_worth_10_at_most_for_an_index(self):
        self.assertLessEqual(case.ASSETS["index"]["price"][0], 10)
        for k in ("momentum", "silver", "reit"):
            self.assertNotIn("price", case.ASSETS[k])


class Strength(unittest.TestCase):
    def test_the_full_case(self):
        c = run()
        self.assertEqual((c["strength"], c["cap"], c["failed"], c["unknown"], c["signal"]), (100, None, [], [], "Buy slowly"))
        self.assertIn("At most 5%", c["why"])
        self.assertIn("2%", run(price=50.0, low=50.0)["why"])                    # down 50% or more: a smaller share

    def test_half_marks_are_half_the_weight(self):
        f = sheet()
        for y in f["years"]:
            y["roce_after_tax"] = 16
        self.assertEqual(run(f)["total"], 90)

    def test_one_failed_key_check_caps_at_64_and_is_named_first(self):
        f = sheet()
        for y in f["years"]:
            y["roce_after_tax"] = 8
        c = run(f)
        self.assertEqual((c["strength"], c["cap"], c["signal"], c["total"], c["stay_out"]), (64, 64, "Hold", 80, True))
        self.assertEqual(c["why"], "One key check fails: it earns too little on the money it uses. That is a reason not to add, not to sell.")
        self.assertEqual(c["failed"][0]["name"], "What it earns on its money: too little")
        self.assertEqual(c["chance_line"], case.CHANCE["quality"])

    def test_each_must_pass_check_can_fail(self):
        for f, name in ((sheet(years=[{**y, "interest": 150} for y in sheet()["years"]]), "Its debt: too heavy"), (sheet(years=[{**y, "ocf": 60} for y in sheet()["years"]]), "Its cash: too little profit arrives as cash")):
            for y in f["years"]:
                y.update(debt=400)
            c = run(f)
            self.assertIn(name, [x["name"] for x in c["failed"]])
            self.assertEqual((c["cap"], c["signal"]), (64, "Hold"))

    def test_only_two_failures_or_a_hard_warning_make_a_reduce(self):
        """Round 5: a word may never be stronger than its evidence."""
        def bad(cash=False, **block):
            f = sheet()
            for y in f["years"]:
                y.update(roce_after_tax=8, **({"ocf": 60} if cash else {}))
            for k in block:
                f["blockers"][k] = {"value": True, "why": "Seen.", "source": "s1"}
            return run(f)
        self.assertEqual([(c["signal"], c["cap"]) for c in (bad(), bad(cash=True))], [("Hold", 64), ("Reduce", 44)])
        for k in case.HARD:
            f = sheet()
            f["blockers"][k] = {"value": True, "why": "Seen.", "source": "s1"}
            c = run(f)
            self.assertEqual((c["signal"], c["cap"], c["chance_line"]), ("Reduce", 44, case.CHANCE[k]))
        self.assertIn("20 of 100", case.CHANCE["loss_with_cash_burn"])
        self.assertIn("29 of 100", case.CHANCE["shares_up_10pct"])
        for k, say in case.CHANCE.items():                                          # a figure names its small sample; no figure that argues the other way
            self.assertRegex(say, "The past points the same way: .*8 separate three-year periods|The past gives no clear answer here|heavy debt can end a company", k)
            self.assertFalse("no clear answer" in say and " of 100" in say, k)

    def test_a_failure_just_short_of_the_bar_is_half_and_never_makes_a_reduce(self):
        f = sheet()
        for y in f["years"]:
            y.update(roce_after_tax=14.5, ocf=60)                                # 14.5 is within 5% of 15; the cash check fails outright
        c = run(f)
        self.assertEqual((marks(c, "quality"), marks(c, "cash"), c["signal"], c["cap"]), (0.5, 0, "Hold", 64))
        self.assertEqual([x["near"] for x in c["failed"]], [True, False])
        self.assertEqual(c["why"], "One key check fails: too little of its profit is cash it can keep. That is a reason not to add, not to sell.")
        for y in f["years"]:
            y.update(ocf=230)
        c = run(f)                                                              # alone: still "don't add", and never a rare chance
        self.assertIn("missed by a little", c["why"])
        self.assertEqual((c["cap"], c["stop"]["n"]), (64, 1))
        for y in f["years"]:
            y.update(roce_after_tax=14.0)
        self.assertEqual(marks(run(f), "quality"), 0)

    def test_weak_marks_alone_stop_at_45(self):
        f = sheet(forecasts={"change_3m_pct": -20, "cut_3y_pct": -30, "source": "s1", "date": day(5)}, price={"low_12m": 50.0, "low_date": day(3), "source": "s1"})
        for i, y in enumerate(f["years"]):
            y.update(roce_after_tax=14.5, assets=1000 * 1.4 ** i, shares=100 * 1.06 ** i, ocf=190, ebit=100, interest=15, debt=300)
        f["problem"]["answers"] = {q: {"verdict": "broken", "why": "x", "source": "s1"} for q in case.QUESTIONS}
        c = run(f, price=101.0, high=140.0, low=101.0)
        self.assertLess(c["total"], 45)
        self.assertEqual((c["strength"], c["signal"]), (45, "Hold"))
        self.assertIn("A Reduce needs two failed key checks", c["cap_why"])

    def test_a_good_business_may_have_one_weak_year_in_five_but_not_a_weak_one_now(self):
        def q(*low, n=10):
            f = sheet()
            for i in low:
                f["years"][i]["roce_after_tax"] = 5
            f["years"] = f["years"][-n:]
            return marks(run(f), "quality")
        self.assertEqual((q(), q(0, 3), q(5), q(5, 6)), (1, 1, 0.5, 0))
        self.assertEqual((q(9), q(8)), (0, 0))                                    # one of the last two years
        self.assertEqual((q(6, n=5), q(5, 6, n=5), q(n=4)), (0.5, 0, None))       # five years, the newest, for every company

    def test_debt_is_set_against_operating_profit_and_never_against_cash_left_over(self):
        def debt(**kw):
            f = sheet()
            for y in f["years"]:
                y.update({"ebit": 100, "interest": 5, "cash": 0, **kw})
            c = run(f)
            return marks(c, "debt"), marks(c, "cash")
        self.assertEqual([debt(debt=d)[0] for d in (200, 201, 400, 401 * 1.06)], [1, 0.5, 0.5, 0])
        self.assertEqual([debt(debt=100, interest=i)[0] for i in (12.5, 13, 33, 36)], [1, 0.5, 0.5, 0])
        self.assertEqual(debt(debt=100, capex=500), (1, 0))                       # it spends more than it brings in: one question, one failure
        self.assertEqual(debt(debt=3, cash=1)[0], 1)
        f = sheet()
        for y in f["years"]:
            y.update(debt=102, cash=100, ebit=100)
        self.assertIn("about as large as its cash", next(p["found"] for p in run(f)["parts"] if p["id"] == "debt"))

    def test_what_each_warning_caps_at(self):
        for k, name in case.BLOCKERS.items():
            f = sheet()
            f["blockers"][k] = {"value": True, "why": "Seen.", "source": "s1"}
            c = run(f)
            wrong = k == "accounts_in_doubt"
            self.assertEqual((c["cap"], c["failed"][0]["name"], c["signal"]), (19, name, "Sell") if wrong else (44, name, "Reduce") if k in case.HARD else (64, name, "Hold"))

    def test_two_failed_must_pass_checks_are_a_reduce_until_the_price_is_far_above_its_worth(self):
        f = sheet()
        for y in f["years"]:
            y.update(roce_after_tax=8, ocf=60)
        c = run(f)
        self.assertEqual(c["signal"], "Reduce")
        self.assertEqual(c["why"], "Two key checks fail: it earns too little on the money it uses, and too little of its profit is cash it can keep.")
        self.assertEqual((run(f, price=144.0, high=144.0)["signal"], run(f, price=240.0, high=240.0)["signal"]), ("Reduce", "Sell"))

    def test_the_ceiling_falls_with_the_price_in_a_line_and_without_a_cliff(self):
        f = sheet()                                                              # middle 100, good 130: the line runs to 44 at 143 and to 0 at 260
        for p, want in ((60, 100), (100, 100), (121.5, 72), (143, 44), (201.5, 22), (260, 0), (400, 0)):
            self.assertAlmostEqual(case.ceiling(f, {"price": p}), want, 6, p)
        tops = [case.ceiling(f, {"price": p / 10}) for p in range(900, 2700)]
        self.assertLess(max(a - b for a, b in zip(tops, tops[1:])), 0.2)
        c = run(price=140.0, high=140.0)
        self.assertEqual((c["strength"], c["cap_why"], c["signal"]), (47, "Lowered because the price is above our fair price.", "Hold"))
        self.assertEqual(run(price=100.0, high=140.0)["cap_why"], "One company alone stays at 84 at most, until it passes every check for a rare chance." if run(price=100.0, high=140.0)["total"] > 84 else "")

    def test_a_failed_check_names_its_years_and_when_it_could_change(self):
        f = sheet(next_result=case.next_on(f"{T.year + 1}-05-20 (from press)"))
        for i in (5, 6):
            f["years"][i]["roce_after_tax"] = 8                                   # the older of two weak years leaves with the next accounts
        f["sources"][0]["date"] = f"{T.year}-05-15"
        x = run(f)["failed"][0]
        self.assertIn("2022 and 2023", x["found"])
        self.assertEqual(x["when"], f"Earliest change: the 2027 accounts, due on about 20 May {T.year + 1}, if this year ends like the last 12 months.")
        f["years"][5]["roce_after_tax"], f["years"][7]["roce_after_tax"] = 25, 8
        x = run(f)["failed"][0]
        self.assertEqual(x["when"], "Earliest change: the 2028 accounts, if the business stays as it is now.")
        for y in f["years"][3:]:
            y["roce_after_tax"] = 8
        x = run(f)["failed"][0]
        self.assertIn("Under 10%: 2022, 2023, 2024, 2025 and 2026", x["found"])
        self.assertIn("this does not change. The next results are due", x["when"])
        self.assertNotIn("due", run({**f, "next_result": None})["failed"][0]["when"])

    def test_the_low_in_a_sheets_own_words(self):
        raw = lambda note: case.normal({**sheet(), "price": {"close": 60.0, "date": day(1), "source": "s1", "low_note": note}})  # noqa: E731
        p = raw("Lowest close $119.18 on 15 December 2026 (WP), so the fall is only days old")["price"]
        self.assertEqual((p["low_12m"], p["low_date"]), (119.18, "2026-12-15"))
        f = raw("No new 12-month low in the last three months in the reports read")
        self.assertEqual(marks(case.company(f, {"price": 60.0}, T), "falling"), 1)
        self.assertEqual(marks(case.company(f, {"price": 60.0, "low": 59.0, "month": [62.0, 59.0, 60.0]}, T), "falling"), 0)       # a new low on the page wins
        self.assertIsNone(marks(case.company({**f, "price": {**f["price"], "date": day(40)}}, {"price": 60.0}, T), "falling"))     # an old reading says nothing
        self.assertNotIn("quiet_3m", raw("12-month low $349.20 came earlier in 2026; the exact date was not found")["price"])

    def test_the_next_results_in_a_sheets_own_words(self):
        for text, want in (("2027-01-21 (from press)", ("2027-01-21", "21 January 2027", False)), ("late February 2027, exact day not found", ("2027-02", "late February 2027", False)),
                           ("Not announced. Full-year 2026 results are expected in February 2027.", ("2027-02", "February 2027", True)), ("13 January 2027 (press)", ("2027-01-13", "13 January 2027", False))):
            n = case.next_on(text)
            self.assertEqual((n["date"], n["say"], n["full_year"]), want)
        self.assertIsNone(case.next_on("Not announced."))

    def test_new_shares_over_10_percent_are_found_even_when_the_sheet_forgot(self):
        f = rows(sheet(), shares=115)
        f["blockers"].pop("shares_up_10pct")
        self.assertIn(case.BLOCKERS["shares_up_10pct"], [x["name"] for x in run(f)["failed"]])
        f = rows(f, shares=200)                                                 # two for one is a split, not new money
        self.assertNotIn(case.BLOCKERS["shares_up_10pct"], [x["name"] for x in run(f)["failed"]])

    def test_the_chance_line_does_not_move_with_the_score(self):
        weak = sheet(forecasts=None, worth=None)
        self.assertNotEqual(run(weak)["strength"], run()["strength"])
        self.assertEqual(run(weak)["chance_line"], run()["chance_line"])


class Unknown(unittest.TestCase):
    def test_a_missing_must_pass_figure_gives_no_number_and_is_named(self):
        f = sheet()
        for y in f["years"]:
            y["roce_after_tax"] = None
        c = run(f)
        self.assertEqual((c["strength"], c["signal"], c["tag"]), (None, "No signal yet", "Not checked: its return on its money"))
        self.assertIn("Not enough facts", c["why"])
        self.assertIsNone(marks(c, "quality"))

    def test_a_missing_figure_never_counts_as_passed(self):
        for key, cid in (("worth", "worth"), ("forecasts", "forecasts")):
            c = run(sheet(**{key: None}))
            self.assertIsNone(marks(c, cid))
            self.assertEqual(c["total"], 100 - case.COMPANY[cid][0])
            self.assertNotEqual(c["signal"], "Buy slowly")
        f = sheet()
        del f["problem"]                                                        # nobody looked: not the same as "none found"
        self.assertIsNone(marks(run(f), "problem"))
        self.assertEqual(marks(run(sheet(problem=None)), "problem"), 1)

    def test_an_unchecked_warning_sign_is_not_a_clear_one(self):
        f = sheet()
        f["blockers"]["accounts_in_doubt"] = {"value": None}
        c = run(f)
        self.assertEqual((c["strength"], c["signal"], c["tag"]), (None, "No signal yet", "Not checked: whether its accounts can be trusted"))

    def test_no_sheet_no_price(self):
        c = case.company(None, PX, T)
        self.assertEqual((c["strength"], c["signal"]), (None, "No signal yet"))
        self.assertIn("Not enough facts yet", c["why"])
        c = case.company(sheet(), {}, T)
        self.assertNotEqual(c["signal"], "Buy slowly")
        self.assertIsNone(marks(c, "worth"))

    def test_an_old_sheet_says_so_and_is_capped(self):
        c = run(sheet(last_result=day(131)))
        self.assertEqual((c["strength"], c["stale"]), (64, True))
        self.assertIn("old", c["why"])
        self.assertIn("131 days", c["cap_why"])
        self.assertEqual(run(sheet(last_result=day(130)))["strength"], 100)

    def test_a_bank_has_no_figure_and_a_signal_from_its_five(self):
        fig = lambda bad, own="17.1%", margin="3.16%", earns="1.8%": [{"name": n, "value": v, "before": b, "why": "w", "source": "s1"} for n, v, b in (  # noqa: E731
            ("Bad loans, share of all loans", bad, "1.24% a year before"), ("Own money kept as a cushion (core capital)", own, ""), ("Margin on lending", margin, "3.26% in the quarter before"),
            ("Loans for every 100 of deposits", "96.0", ""), ("Profit on everything it holds (return on assets)", earns, ""))]
        bank = lambda *a, **kw: run(sheet(kind="lender", five=fig(*a), **kw))  # noqa: E731
        c = bank("1.11%")
        self.assertEqual((c["strength"], c["signal"], c["judged"], c["parts"], len(c["five"])), (None, "Hold", "judged as a bank", [], 5))
        self.assertIn("but it earns less on its lending than before", c["why"])
        self.assertEqual([x["marks"] for x in c["five"]], [1, 1, 0.5, 0.5, 1])
        self.assertEqual((bank("6%")["signal"], bank("1%", "8%")["signal"]), ("Reduce", "Reduce"))
        self.assertEqual(run(sheet(kind="lender"))["signal"], "No signal yet")                  # no figures: nothing is said
        doubt = {k: {"value": k == "accounts_in_doubt", "why": "", "source": "s1"} for k in case.BLOCKERS}
        self.assertEqual(bank("1.11%", blockers=doubt)["signal"], "Sell")
        self.assertEqual(run(sheet(kind="fund"))["signal"], "Not scored")

    def test_a_regulated_utility_is_judged_on_its_own_five(self):
        def util(ret="about 20%", ready="90.3%", owed="about 20 days of sales", debt="1.26 times; profit covers interest 3.0 times"):
            fig = (("Return earned on regulated equity", ret), ("Coal plants ready to run", ready), ("Bills owed by state buyers", owed), ("Debt to equity, with interest cover", debt), ("Dividend cover", "3.1 times"))
            return run(case.normal({**sheet(kind="regulated"), "regulated_figures": [{"name": n, "value": v, "line": "x", "note": "Our own sum.", "why": "w", "source": "s1"} for n, v in fig]}))
        c = util()
        self.assertEqual((c["strength"], c["signal"], c["judged"], [x["marks"] for x in c["five"]]), (None, "Hold", "judged as a power company", [1] * 5))
        self.assertEqual((c["five"][3]["found"], c["five"][3]["label"]), ("1.26 times", "Profit covers interest 3.0 times. Our own sum."))
        self.assertEqual((util(ret="12%")["signal"], util(ret="12%", ready="80%")["signal"]), ("Hold", "Reduce"))        # one weak figure is named, two are a reason to sell a part
        self.assertIn("but it earns less", util(ret="12%")["why"])
        self.assertEqual(util(debt="1.26 times; profit covers interest 1.2 times")["five"][3]["marks"], 0)

    def test_a_close_call_names_the_smallest_change_of_worth_that_turns_the_signal(self):
        f = sheet(worth={**sheet()["worth"], "good": 110.0})
        for y in f["years"]:
            y.update(roce_after_tax=12, ocf=60)                                            # two failed must-pass checks, so above the good case is a Sell
        far, held = run(f, price=240.0, high=240.0), run(f, price=180.0, high=180.0)
        self.assertEqual((far["signal"], far["sure"]), ("Sell", ""))
        # a Sell that is gone with the worth 10% higher is no Sell: Reduce, at the foot of its band
        self.assertEqual((case._company(f, {**PX, "price": 180.0}, T)["signal"], held["signal"], held["strength"]), ("Sell", "Reduce", 20))
        self.assertIn("A Sell is hard to undo", held["cap_why"])
        self.assertTrue(held["sure"].startswith("Close to a Sell: "), held["sure"])
        c = run(sheet(), price=68.0, high=110.0)
        self.assertEqual((c["signal"], c["close"][:20]), ("Buy slowly", "Could easily change:"))
        self.assertRegex(c["close"], "this would be (Hold|Watch)")

    def test_staff_shares_up_to_half_a_percent_a_year_are_flat(self):
        for last, want in ((101.4, 1), (102.0, 0.5), (110.0, 0)):
            self.assertEqual(marks(run(rows(sheet(), shares=last)), "shares"), want, last)

    def test_a_group_with_a_lender_inside_is_judged_without_it(self):
        s = sheet()
        ys = [{**y, "debt": 9000, "cash": 100, "ocf": -500, "ebit": 400, "interest": 300, "roce_after_tax_whole_group": 9,
               "without_finance_arm": {"ebit": 300, "interest": 5, "ocf": 260, "net_cash": "yes, India Ratings"}} for y in s["years"]]
        raw = {**s, "years": ys, "use_for_checks": "without_finance_arm", "finance_arm": "The group owns a lender, Alpha Finance. Its loans are its goods."}
        f = case.normal(raw)
        self.assertEqual(case.problems(f), [])
        c = run(f)
        self.assertEqual([marks(c, k) for k in ("quality", "debt", "cash")], [1, 1, 1])
        self.assertIn("Its loan business, Alpha Finance, is left out", c["left_out"])
        found = {p["id"]: p["found"] for p in c["parts"]}
        self.assertIn("With its loan business included it earned 9 to 9%", found["quality"])
        self.assertIn("owes 90.0 times its cash", found["debt"])
        self.assertEqual(c["failed"], [])

    def test_a_one_off_paper_gain_is_not_counted_as_profit(self):
        s = sheet()
        s["years"][-2].update(pat=1200, note="Net profit includes a one-off paper gain of 1,000.00 from a split.")
        self.assertEqual(marks(run(s), "cash"), 0)
        c = run(case.normal(s))
        self.assertEqual(marks(c, "cash"), 1)
        self.assertIn("one-off paper gain in 2025 is left out", next(p["found"] for p in c["parts"] if p["id"] == "cash"))


class RareChance(unittest.TestCase):
    def one_gate(self, f=None, **px):
        c = run(f, **px)
        self.assertEqual(c["gates_left"], 1, c["stop"])
        self.assertNotEqual(c["signal"], "Buy slowly")
        return c["stop"]["n"], c["signal"]

    def test_each_gate_alone_stops_a_buy(self):
        s = sheet()
        self.assertEqual(self.one_gate(sheet(judge={"ok": False, "why": "Too complex.", "source": "s1"})), (0, "Hold"))
        self.assertEqual(self.one_gate(index=70.0), (5, "Hold"))                # the whole market fell too
        self.assertEqual(self.one_gate(sheet(problem={**s["problem"], "date": day(500)})), (6, "Hold"))
        bad = copy.deepcopy(s["problem"])
        bad["answers"]["q6"]["verdict"] = "unknown"                             # cash or accounts not shown: never
        self.assertEqual(self.one_gate(sheet(problem=bad)), (7, "Hold"))
        self.assertEqual(self.one_gate(sheet(forecasts={**s["forecasts"], "cut_3y_pct": -30})), (8, "Hold"))
        self.assertEqual(self.one_gate(sheet(worth={**s["worth"], "middle": 80.0})), (9, "Watch"))
        self.assertEqual(self.one_gate(sheet(worth={**s["worth"], "bad": 40.0})), (9, "Watch"))
        self.assertEqual(self.one_gate(sheet(price={**s["price"], "low_date": day(60)})), (11, "Watch"))
        self.assertEqual(self.one_gate(sheet(problem={**s["problem"], "results_since": 1})), (11, "Watch"))

    def test_a_gate_it_fails_is_named_before_one_not_known(self):
        c = run(sheet(judge=None, problem=None))
        self.assertEqual(c["stop"]["n"], 6)

    def test_a_hard_to_judge_worth_needs_a_bigger_gap(self):
        f = sheet()
        f["worth"].update(middle=90.0)                                           # 33% below: enough while the good case is at most twice the bad one
        self.assertNotIn(9, [run(f)["stop"] and run(f)["stop"]["n"]])
        f["worth"].update(bad=51.0, good=103.0, uncertainty="low")               # what the sheet says about it does not count
        self.assertEqual(self.one_gate(f)[0], 9)
        self.assertTrue(run(f)["worth"]["unsure"])

    def test_a_low_price_alone_never_makes_a_signal(self):
        f = sheet(problem=None)
        self.assertEqual(run(f, price=30.0, low=30.0)["signal"], "Hold")

    def test_above_the_good_case_is_a_hold(self):
        self.assertEqual((run(price=144.0, high=144.0)["signal"], run(price=900.0, high=900.0)["signal"]), ("Hold", "Hold"))      # price alone never says Reduce (round 7)

    def test_a_split_after_the_sheet_does_not_look_like_a_fall(self):
        c = case.company(sheet(), {**PX, "price": 30.0, "high": 50.0, "low": 25.0, "split": 2.0, "month": [29.0] * 20}, T)
        self.assertEqual((c["signal"], c["worth"]["middle"]), ("Buy slowly", 50.0))

    def test_a_new_low_in_the_feed_beats_the_date_on_the_sheet(self):
        self.assertEqual(marks(run(low=45.0, month=[45.0] * 20), "falling"), 0)

    def test_the_block_names_two_at_most_and_the_one_gate(self):
        ok, watch = run(), run(sheet(price={"low_12m": 50.0, "low_date": day(60), "source": "s1"}))
        far, lender = run(sheet(problem=None)), run(sheet(kind="lender"))
        b = case.chance_block({s: (s, c) for s, c in (("A", ok), ("B", ok), ("C", ok), ("D", watch))})
        self.assertEqual((len(b["pass"]), b["near"]), (2, []))
        b = case.chance_block({s: (s, c) for s, c in (("F", far), ("D", watch), ("L", lender), ("E", far))})
        self.assertEqual((b["pass"], [x["symbol"] for x in b["near"]][0], len(b["near"]), b["checked"]), ([], "D", 2, 3))
        self.assertEqual(b["near"][0]["gate"], "Has stopped falling")
        self.assertIsNone(case.chance_block({"L": ("L", lender)}))
        self.assertNotIn("%", "".join(x["name"] + x["gate"] for x in b["near"]))
        self.assertNotIn("strength", b["near"][0])                                # a high score that stops at a gate must not read as a pass

    def test_a_wider_search_names_its_closest_and_code_finds_the_gate(self):
        stuck = lambda s, **kw: {**sheet(symbol=s, name=s.title(), price={"close": 60.0, "high_12m": PX["high"], "low_12m": 50.0, "low_date": day(120),  # noqa: E731
                                                                    "index": {"close": PX["index"], "high": PX["index_high"]}}), **kw}
        prob = copy.deepcopy(sheet()["problem"])
        for q in ("q1", "q3", "q7"):
            prob["answers"][q]["verdict"] = "broken"
        odd = stuck("CCC", problem=prob)
        odd["blockers"]["promoter_pledge"]["value"] = None
        look = {"date": day(1), "closest": ["CCC", "BBB"], "companies": {"BBB": stuck("BBB", problem=prob), "CCC": odd}}
        b = case.chance_block({}, look, T)
        self.assertEqual(([x["symbol"] for x in b["near"]], b["pass"], b["date"]), (["CCC", "BBB"], [], day(1)))
        self.assertEqual({x["gate"] for x in b["near"]}, {"The problem can be fixed"})
        self.assertTrue(b["near"][0]["why"].endswith("One check could not be made yet."))
        self.assertEqual(b["near"][1]["change"], "Under 70.")
        self.assertIn("smaller Indian ones", b["missed"])
        words = {"gate": "The problem can be fixed", "why": "Two short words.", "change": "One good result."}
        look["companies"]["BBB"]["short"] = words
        self.assertEqual({k: case.chance_block({}, look, T)["near"][1][k] for k in ("why", "change")}, {"why": "Two short words.", "change": "One good result."})
        look["companies"]["BBB"]["short"] = {**words, "gate": "Has stopped falling"}                          # words about another gate are not used
        self.assertNotIn("Two short", case.chance_block({}, look, T)["near"][1]["why"])
        self.assertIn("short", " ".join(case.problems({**sheet(), "short": {**words, "why": "x" * 200}})))
        self.assertIsNone(case.chance_block({}, {**look, "date": day(case.SEARCH_DAYS + 1)}, T))             # an old search says nothing about this month
        look["companies"]["BBB"] = stuck("BBB")
        self.assertEqual([x["symbol"] for x in case.chance_block({}, look, T)["pass"]], ["BBB"])


class Facts(unittest.TestCase):
    def setUp(self):
        logging.disable(logging.CRITICAL)
        self.addCleanup(logging.disable, logging.NOTSET)
        self.dir = Path(tempfile.mkdtemp())

    def put(self, text):
        p = self.dir / "f.json"
        p.write_text(text if isinstance(text, str) else json.dumps(text), encoding="utf-8")
        return p

    def test_a_good_sheet_has_no_problems(self):
        self.assertEqual(case.problems(sheet()), [])

    def test_a_broken_entry_is_refused_and_the_others_stay(self):
        f = sheet()
        f["years"][3]["sales"] = "about 1000"
        self.assertEqual(list(case.load(self.put({"companies": {"AAA": sheet(), "BBB": {**f, "symbol": "BBB"}, "CCC": 7, "DDD": sheet()}}))), ["AAA"])

    def test_a_broken_file_is_an_empty_one(self):
        for text in ("{", "[]", '{"companies": 3}', "", "null"):
            self.assertEqual(case.load(self.put(text)), {}, text)
        self.assertEqual(case.load(self.dir / "none.json"), {})
        self.assertEqual(case.load_assets(self.put('{"assets": {"X": 3, "Y": {"kind": "index", "cost": 4}}}')), {})

    def test_what_is_refused(self):
        s = sheet()
        for kw, word in (({"position": {"qty": 3}}, "personal"), ({"kind": "bank"}, "kind"), ({"sources": []}, "not listed"),
                         ({"years": s["years"][::-1]}, "order"), ({"worth": {**s["worth"], "bad": 200.0}}, "rise"),
                         ({"worth": {**s["worth"], "inputs": None}}, "repeat"), ({"for": [{"text": "x"}]}, "no source"),
                         ({"years": [{**y, "roce_after_tax": 0.2} for y in s["years"]]}, "percent"),
                         ({"blockers": {"accounts_in_doubt": {"value": "no"}}}, "true, false")):
            self.assertIn(word, " ".join(case.problems(sheet(**kw))), kw.keys())

    def test_import_keeps_the_old_entry_when_the_new_one_is_broken(self):
        d, out = self.dir / "in", self.dir / "out.json"
        d.mkdir()
        (d / "A.json").write_text(json.dumps(sheet()), encoding="utf-8")
        self.assertEqual(case.take_in(d, out), ["ok AAA"])
        (d / "A.json").write_text(json.dumps(sheet(kind="x")), encoding="utf-8")
        self.assertTrue(case.take_in(d, out)[0].startswith("REFUSED"))
        self.assertEqual(list(case.load(out)), ["AAA"])

    def test_a_research_sheet_is_put_in_shape_without_filling_anything_in(self):
        s = sheet()
        d = {**s, "currency_unit": "USD million (shares in millions)", "market": "US",
             "years": [{**s["years"][0], "fy": "FY17 (June)", "pretax": 9}, *s["years"][1:]], "newest_12_months": {"fy": "newest", "sales": 5, "source": "s1", "balance": {"debt": 1, "cash": 2, "source": "s1"}},
             "blockers": {"accounts_in_doubt": False, "shares_up_10pct_in_a_year": False, "note": "The opinion was not opened.", "source": None},
             "problem": {**s["problem"], "answers": {"q1": {"verdict": "yes", "source": "s1"}, "q2": {"verdict": "no", "source": "s1"}}},
             "forecasts": {"direction": "down a little", "source": "s1"}, "worth": {**s["worth"], "source": "computed"}}
        for k in ("unit", "currency", "last_result"):
            d.pop(k)
        e = case.normal(d)
        self.assertEqual(case.problems(e), [])
        self.assertEqual((e["unit"], e["currency"], e["years"][0]["fy"], e["ttm"]["debt"], e["last_result"]), ("USD million", "USD", "FY17", 1, day(40)))
        self.assertIsNone(e["blockers"]["accounts_in_doubt"]["value"])          # "no" without a source is not known
        self.assertEqual([e["problem"]["answers"][q]["verdict"] for q in ("q1", "q2")], ["reversible", "broken"])
        self.assertEqual(marks(run(e), "forecasts"), 0.5)

    def test_the_real_files_pass_their_own_check(self):
        if case.FACTS.exists():
            raw = json.loads(case.FACTS.read_text(encoding="utf-8"))["companies"]
            self.assertEqual({s: case.problems(e) for s, e in raw.items() if case.problems(e)}, {})
        raw = json.loads(case.ASSET_FACTS.read_text(encoding="utf-8"))["assets"]
        self.assertEqual(set(case.load_assets()), set(raw))
        for text in (case.FACTS.read_text(encoding="utf-8") if case.FACTS.exists() else "", case.ASSET_FACTS.read_text(encoding="utf-8")):
            self.assertNotRegex(text, "[\u2013\u2014]")


class Assets(unittest.TestCase):
    F = case.load_assets()

    def one(self, sym, lean="balanced", live=None, **change):
        f = {**copy.deepcopy(self.F[sym]), **change}
        return case.asset(f["kind"], f, live or {"price": 110, "ma": 100}, {"lean": lean, "as_of": day(1)}, T)

    def test_the_broad_index_is_a_slow_buy_and_a_dear_price_does_not_change_that(self):
        for price in ("usual", "dearer"):
            c = self.one("NIFTY50", price={**self.F["NIFTY50"]["price"], "v": price}, live={"price": 80, "ma": 100})
            self.assertEqual((c["signal"], c["cap"]), ("Buy slowly", None), price)
        cheap = self.one("NIFTY50", price={**self.F["NIFTY50"]["price"], "v": "cheaper"})
        self.assertEqual(cheap["total"] - self.one("NIFTY50")["total"], 10)
        self.assertIn("no reason to wait", cheap["why"])

    def test_gold_and_silver_have_no_number_and_their_own_word(self):
        for sym in ("GOLDBEES", "SILVERBEES"):
            for lean in ("for", "against"):
                c = self.one(sym, lean=lean)
                self.assertEqual((c["signal"], c["strength"], c["parts"], len(c["five"])), ("Small share only", None, [], len(case.ASSETS[c["kind"]])), sym)

    def test_momentum_and_reits_are_holds(self):
        for sym in ("MOMENTUM30", "EMBASSY", "MINDSPACE", "BIRET", "NXST"):
            c = self.one(sym, lean="for")
            self.assertEqual(c["signal"], "Hold", sym)
            self.assertLessEqual(c["strength"], case.ALONE_CAP)
            self.assertTrue(c["share"], sym)
            self.assertEqual(c["chance_line"], "")                              # past figures are about companies, and only under a failed key check

    def test_a_fund_is_a_reduce_only_with_two_failed_key_checks(self):
        c = self.one("NIFTY50", cost={**self.F["NIFTY50"]["cost"], "v": 2.0})
        self.assertEqual((c["signal"], c["cap"]), ("Hold", 64))
        self.assertIn("Yearly cost: high", c["why"])
        c = self.one("NIFTY50", cost={**self.F["NIFTY50"]["cost"], "v": 2.0}, companies={**self.F["NIFTY50"]["companies"], "v": 5, "largest_pct": 60})
        self.assertEqual((c["signal"], c["cap"], c["tag"]), ("Reduce", 44, "Key checks fail"))
        for sym in self.F:
            words = [self.one(sym, lean=x)["signal"] for x in ("for", "balanced", "against", "")]
            self.assertFalse({"Reduce", "Sell"} & set(words[2:]) - {words[1]}, (sym, words))

    def test_a_property_trust_is_set_against_the_government_bond(self):
        f, bond = self.F["EMBASSY"], {"IN": {"pct": 7.0, "date": day(1)}}
        def reit(last, before, price=100.0, b=bond):
            x = case.asset("reit", {**f, "payout": {**f["payout"], "last_4": last, "before_4": before}}, {"price": price}, None, T, b)
            return marks(x, "yield"), marks(x, "payout")
        self.assertEqual([reit(v, v)[0] for v in (6.9, 7.0, 7.9, 8.0)], [0, 0.5, 0.5, 1])
        self.assertEqual([reit(8.0, 8.0 / k)[1] for k in (0.97, 0.985, 1.015, 1.03)], [0, 0.5, 0.5, 1])       # within 2% = flat, never full marks
        self.assertIsNone(reit(8.0, 8.0, b={})[0])                              # no bond on record: not judged

    def test_an_old_bond_reading_is_no_yardstick(self):
        now = case.load_bonds(datetime(2026, 12, 22, tzinfo=timezone.utc))
        self.assertEqual({k for k in now}, {"IN", "US"})
        self.assertEqual(case.load_bonds(datetime(2027, 3, 22, tzinfo=timezone.utc)), {})

    def test_an_old_reading_counts_as_not_known(self):
        c = self.one("NIFTY50", cost={**self.F["NIFTY50"]["cost"], "date": day(500)})
        self.assertEqual((marks(c, "cost"), c["cap"], c["signal"]), (None, 64, "Hold"))
        self.assertIn("too old", c["unknown"][0]["found"])

    def test_no_facts(self):
        self.assertEqual(case.asset("index", None, None, None, T)["signal"], "No signal yet")
        self.assertEqual(case.asset("other", {"a": {}}, None, None, T)["signal"], "No signal yet")
        self.assertNotIn("trend", case.ASSETS["index"])                          # a price rule alone never turns a word


class Log(unittest.TestCase):
    def test_append_only_once_a_day_and_on_a_change(self):
        p, c = Path(tempfile.mkdtemp()) / "case_log.jsonl", run()
        self.assertEqual(case.log_scores(p, {"stock:AAA": (c, 60.0), "stock:L": (run(sheet(kind="lender")), 1.0)}, T), 1)
        self.assertEqual(case.log_scores(p, {"stock:AAA": (c, 61.0)}, T), 0)
        self.assertEqual(case.log_scores(p, {"stock:AAA": (run(sheet(worth=None)), 61.0)}, T), 1)
        case._last_rows.clear()                                                 # a restart reads the file back
        self.assertEqual(case.log_scores(p, {"stock:AAA": (run(sheet(worth=None)), 61.0)}, T), 0)
        self.assertEqual(case.log_scores(p, {"stock:AAA": (c, 61.0)}, T + timedelta(days=1)), 1)
        got = [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines()]
        self.assertEqual([r["strength"] for r in got], [100, 64, 100])                       # no worth on record: 64 at most
        self.assertEqual((got[0]["price"], set(got[0]["marks"])), (60.0, set(case.COMPANY)))


def leaves(x, path=()):
    """Every number in a sheet, by its path."""
    if isinstance(x, bool):
        return
    if isinstance(x, (int, float)):
        yield path
    for k, v in (x.items() if isinstance(x, dict) else enumerate(x) if isinstance(x, list) else ()):
        yield from leaves(v, (*path, k))


def times(x, path, k):
    if not path:
        return x * k
    y = dict(x) if isinstance(x, dict) else list(x)
    y[path[0]] = times(x[path[0]], path[1:], k)
    return y


WORDS = {"Sell": (0, 19), "Reduce": (20, 44), "Hold": (45, 84), "Watch": (45, 84), "Buy slowly": (85, 100)}


class WordAndNumber(unittest.TestCase):
    """Round 3 (22 Dec 2026): one rule for every company and fund, the word is the number's band."""
    AT = datetime(2026, 12, 22, 9, 0, tzinfo=timezone.utc)
    REAL = case.load()

    def agree(self, c, note=""):
        if c["strength"] is None:
            self.assertIn(c["signal"], ("No signal yet", "Not scored", "Small share only", "Hold", "Reduce", "Sell"), note)
            return
        lo, hi = WORDS[c["signal"]]
        self.assertTrue(lo <= c["strength"] <= hi, (note, c["signal"], c["strength"]))

    def test_on_every_sheet_at_every_price(self):
        for s, f in self.REAL.items():
            px = case.sheet_px(f)
            for k in [x / 20 for x in range(4, 80)]:
                self.agree(case.firm(f, {**px, "price": px["price"] * k}, self.AT), (s, k))
        for s, f in Assets.F.items():
            for lean in ("for", "balanced", "against", None):
                for p in (1, 100, 400, 1000, None):
                    self.agree(case.asset(f["kind"], f, {"price": p}, {"lean": lean, "as_of": "2026-12-20"}, self.AT, case.load_bonds(self.AT)), (s, lean))

    def test_on_random_figures(self):
        rnd = random.Random(7)
        seen = set()
        for i in range(1200):
            f = copy.deepcopy(sheet())
            for y in f["years"]:
                for k in ("ebit", "interest", "pat", "ocf", "capex", "debt", "cash", "shares", "assets", "sales", "roce_after_tax"):
                    if rnd.random() < 0.25:
                        y[k] = rnd.choice([None, 0, y[k] * rnd.uniform(0.1 if k in ("shares", "assets", "sales") else -1, 3)])
            f["worth"].update(zip(("bad", "middle", "good"), sorted(rnd.uniform(5, 300) for _ in range(3))))
            for k in case.BLOCKERS:
                if rnd.random() < 0.1:
                    f["blockers"][k] = {"value": rnd.choice([True, None]), "why": "x", "kind": rnd.choice(["open", "wrong"]), "source": "s1"}
            f["last_result"] = day(rnd.choice([40, 40, 40, 150, 230]))
            f["forecasts"]["change_3m_pct"] = rnd.uniform(-9, 5)
            c = case.firm(f, {**PX, "price": rnd.uniform(1, 500)}, T)
            self.agree(c, i)
            seen.add(c["signal"])
        self.assertTrue({"Sell", "Reduce", "Hold", "No signal yet"} <= seen, seen)

    @REAL_SHEETS
    def test_a_sell_is_sturdy_and_any_other_one_is_a_reduce_at_20(self):
        """No figure 5% off, nor the worth 10% off, may lift a Sell to a Reduce."""
        off = {**sheet(), "years": [{**y, "ocf": 60} for y in sheet()["years"]]}
        seen = set()
        for s, f in {**{k: v for k, v in self.REAL.items() if k in ("VBL", "ASTS", "MAPLELEAF", "AMZN")}, "low": off}.items():
            px = {**PX, **{k: v for k, v in case.sheet_px(f).items() if v}}
            for k in (1, 1.5, 2, 3, 4):
                x = {**px, "price": px["price"] * k}
                raw, c = case._company(f, x, self.AT), case.company(f, x, self.AT)
                if raw["signal"] != "Sell":
                    continue
                lifted = any(case._company(*change(1 + up * most / 100), self.AT)["strength"] >= 20 for change, _, most in case.inputs(f, x) for up in (1, -1))
                self.assertEqual((c["signal"], c["strength"]), ("Reduce", 20) if lifted else ("Sell", raw["strength"]), (s, k))
                self.assertTrue(c["sure"].startswith("Close to a Sell: ") if lifted else c["sure"] == "", c["sure"])
                self.assertNotIn("near_sell", c)
                seen.add(lifted)
        self.assertIn(False, seen)                                               # today only AST SpaceMobile, on every figure; the lifted kind is tested on the made-up sheet

    @REAL_SHEETS
    def test_todays_sells(self):
        c = {s: case.company(f, case.sheet_px(f), self.AT) for s, f in self.REAL.items() if s in ("VBL", "ASTS")}
        self.assertEqual((c["ASTS"]["signal"], c["VBL"]["signal"], c["VBL"]["strength"]), ("Sell", "Hold", 45))
        self.assertEqual(c["VBL"]["sure"], "")                                   # a higher price alone turns nothing

    def test_every_flip_within_5_percent_is_shown_as_a_close_call(self):
        """Stability: every number on every sheet, and the price, 5% up and down, one at a time."""
        for s, f in self.REAL.items():
            px = case.sheet_px(f)
            now = case.company(f, px, self.AT)
            if now["grey"] or now["signal"] in ("No signal yet", "Not scored", "Sell"):       # a Sell: the test above
                continue
            if now["sure"].startswith("Close to a Sell: "):
                continue
            flips = [("price", k) for k in (0.95, 1.05) if case.firm(f, {**px, "price": px["price"] * k}, self.AT)["signal"] != now["signal"]]
            use = {k: f[k] for k in ("years", "ttm", "worth", "forecasts", "multiple", "price") if k in f}
            for p in leaves({**use, "worth": {k: v for k, v in (f.get("worth") or {}).items() if k in ("bad", "middle", "good")}}):
                for k in (0.95, 1.05):
                    if case.firm(times(f, p, k), px, self.AT)["signal"] != now["signal"]:
                        flips.append((p, k))
            self.assertTrue(not flips or now["sure"].startswith("Could easily change: "), (s, now["sure"], flips[:4]))
            self.assertTrue(now["sure"] == "" or now["sure"].startswith("Could easily change: "), s)       # nothing to say when nothing is close


class RoundThree(unittest.TestCase):
    def test_no_rounding_before_a_line(self):
        f = sheet()
        for y in f["years"]:
            y.update(ebit=39.9, interest=5, debt=160, cash=100)                  # 7.98 times: below 8
        c = run(f)
        self.assertEqual(marks(c, "debt"), 0.5)
        self.assertIn("7.98 times", next(p["found"] for p in c["parts"] if p["id"] == "debt"))

    def test_facts_older_than_200_days_give_no_signal(self):
        five = [{"name": n, "value": v, "why": "w", "source": "s1"} for n, v in (("Bad loans", "1%"), ("cushion", "17%"), ("Margin", "3%"), ("deposits", "80"), ("return on assets", "2%"))]
        for kw in ({}, {"kind": "lender", "five": five}):
            ok, old = run(sheet(last_result=day(200), **kw)), run(sheet(last_result=day(201), **kw))
            self.assertNotEqual(ok["signal"], "No signal yet")
            self.assertEqual((old["signal"], old["strength"], old["tag"]), ("No signal yet", None, "Facts too old"))

    def test_an_open_investigation_is_a_reduce_without_a_number(self):
        f = sheet()
        f["blockers"]["accounts_in_doubt"] = {"value": True, "kind": "open", "why": "Its controls failed. More words.", "source": "s1"}
        c = run(f)
        self.assertEqual((c["signal"], c["strength"], c["worth"], c["grey"], c["tag"]), ("Reduce", None, None, True, "Under investigation"))
        self.assertEqual(c["why"], "Under investigation. Its controls failed. No past figure was found wrong.")
        self.assertEqual(c["cap_why"], "Not scored while its accounts are under investigation.")
        self.assertIsNone(case.chance_block({"A": ("A", c)}))                    # it is not judged, so the block does not count it
        b = run({**f, "kind": "lender", "five": []})                             # the same for a bank or a utility
        self.assertEqual((b["signal"], b["tag"]), ("Reduce", "Under investigation"))

    def test_a_bad_case_that_meets_the_middle_one_is_no_worth(self):
        for bad, ok in ((96.0, True), (97.0, False)):
            f = case.normal({**sheet(), "worth": {**sheet()["worth"], "bad": bad}})
            c = run(f)
            self.assertEqual("middle" in c["worth"], ok, bad)
            if not ok:
                self.assertIsNone(marks(c, "worth"))
                self.assertLessEqual(c["strength"], 64)

    def test_the_worse_of_three_years_and_the_last_12_months_counts_for_debt(self):
        f = sheet()
        for y in f["years"]:
            y.update(debt=400, cash=0, ebit=400)
        self.assertEqual(marks(run(f), "debt"), 1)
        f["ttm"] = {"ebit": 80, "interest": 5, "debt": 400, "cash": 0, "source": "s1"}
        c = run(f)
        self.assertEqual(marks(c, "debt"), 0.5)                                   # only one of the two is weak now: never full marks, no failed key check
        self.assertIn("5.0 years of its profit before interest and tax (now)", next(p["found"] for p in c["parts"] if p["id"] == "debt"))

    def test_heavy_building_costs_no_marks_for_debt(self):
        f = sheet()
        for i, y in enumerate(f["years"]):
            y.update(capex=300, debt=400, cash=0, assets=1000 * 1.3 ** i)
        c = run(f)
        self.assertEqual([marks(c, k) for k in ("cash", "debt", "growth")], [0, 1, None])     # the same spending counts once
        for y in f["years"]:
            y.update(capex=40, debt=0, cash=100)
        self.assertEqual(marks(run(f), "growth"), 0)

    def test_a_bank_or_utility_against_its_own_past_price(self):
        five = [{"name": n, "value": v, "why": "w", "source": "s1"} for n, v in (("Bad loans", "1%"), ("cushion", "17%"), ("Margin", "3%"), ("deposits", "80"), ("return on assets", "2%"))]
        m = {"now": 2.0, "average": 2.0, "at_price": 60.0, "of": "its own money per share", "since": "over ten years"}
        at = lambda p, **kw: run(sheet(kind="lender", five=five, multiple={**m, **kw}), price=p)  # noqa: E731
        self.assertEqual([(at(p)["signal"], at(p)["add"]) for p in (30.0, 75.0, 75.1, 90.0, 90.1)],
                         [("Hold", True), ("Hold", True), ("Hold", False), ("Hold", False), ("Hold", False)])
        self.assertEqual(at(90.1)["tag"], "Sound, but price far above its past")
        self.assertIn("broker's forecast", at(60.0)["price_line"])
        self.assertIn("Price not judged", run(sheet(kind="lender", five=five))["price_line"])

    @REAL_SHEETS
    def test_a_hold_says_how_the_price_stands_against_its_past(self):
        f = case.load()["NTPC"]
        px = case.sheet_px(f)
        for now, tag, said in ((12.3, "Sound, at its usual price", "about its usual one"), (16, "Sound, but no bargain", "above its usual one"), (8, "Sound, below its usual price", "below its usual one"), (None, "Sound, price not judged", "")):
            c = case.company({**f, "multiple": {**f["multiple"], "now": now}}, px, WordAndNumber.AT)
            self.assertEqual((c["signal"], c["tag"], said in c["why"]), ("Hold", tag, True))
        line = case.company(f, px, WordAndNumber.AT)["price_line"]
        self.assertIn("12.3 times a year's profit per share on one broker's forecast, 10.4 times that of the last 12 months, against an average of 11.1", line)

    def test_a_lending_arm_gets_the_bank_check_beside_it(self):
        arm = lambda bad, own: [{"name": n, "value": v, "why": "w", "source": "s1"} for n, v in (  # noqa: E731
            ("Bad loans", bad), ("cushion", own), ("Margin", "7%"), ("Borrowings to own money", "5.5 times"), ("return on assets", "2.2%"))]
        c = {k: run(sheet(left_out="Judged without its lender.", **kw)) for k, kw in
             (("none", {}), ("good", {"arm": arm("1%", "17%")}), ("mid", {"arm": arm("3.4%", "17%")}), ("bad", {"arm": arm("6%", "9%")}))}
        self.assertEqual({k: x["signal"] for k, x in c.items()}, {"none": "Hold" if c["none"]["gates_left"] else "Watch", "good": "Buy slowly", "mid": "Buy slowly", "bad": "Hold"})
        self.assertIn("not been checked yet", c["none"]["arm"]["say"])
        self.assertIn("more of its loans go bad than at a strong bank", c["mid"]["arm"]["say"])
        self.assertEqual(c["bad"]["tag"], "Weak loan business")

    def test_in_a_crash_no_single_company_is_a_rare_chance(self):
        c = run(price=50.0, low=50.0, index=84.0)
        self.assertNotEqual(c["signal"], "Buy slowly")
        self.assertIn("The whole market is 16% below", c["stop"]["why"])
        self.assertTrue(case.chance_block({"A": ("A", c)})["crash"])
        self.assertFalse(case.chance_block({"A": ("A", run())})["crash"])

    def test_a_named_open_matter_comes_first(self):
        c = run(sheet(open_issue={"tag": "Tax still open", "say": "A sound company, but the tax is open.", "source": "s1"}, worth={**sheet()["worth"], "middle": 62.0, "bad": 50.0}), index=70.0)
        self.assertEqual((c["signal"], c["tag"]), ("Hold", "Tax still open"))
        self.assertTrue(c["why"].startswith("A sound company, but the tax is open."))


class RoundFive(unittest.TestCase):
    """22 Dec 2026: the owner's reader and sceptic."""
    AT = WordAndNumber.AT

    def test_price_marks_half_at_the_worth_full_at_the_margin_of_safety_none_above(self):
        self.assertEqual([marks(run(price=p, high=140.0), "worth") for p in (69.0, 70.0, 71.0, 99.0, 100.0, 101.0)], [1, 1, 0.5, 0.5, 0.5, 0])
        self.assertEqual(case.COMPANY["worth"][0], 14)                          # not 20: the evidence for cheapness is weaker (evidence.md 8a)

    def test_no_company_gets_marks_for_a_price_above_our_fair_price(self):
        """Round 6 (S4): also when a higher limit on the price to profit figure would give a higher estimate."""
        f = sheet()
        f["worth"].update(open={"middle": 200.0, "good": 260.0, "multiple": 60.0}, assume={"growth": 10, "margin": 20, "multiple": 30, "own_multiple": 60, "rate": 10})
        self.assertEqual(marks(run(f, price=150.0, high=160.0), "worth"), 0)
        self.assertLess(case.ceiling(f, {"price": 150.0}), 45)
        for s, f in case.load().items():
            px = case.sheet_px(f)
            c = case.company(f, px, self.AT)
            mid = (c.get("worth") or {}).get("middle")
            if mid and px["price"] > mid:
                self.assertIn(marks(c, "worth"), (0, None), s)

    @REAL_SHEETS
    def test_a_card_that_is_not_scored_says_why_in_two_words(self):
        c = {s: case.company(f, case.sheet_px(f), self.AT) for s, f in case.load().items()}
        self.assertEqual({s: x["unscored"] for s, x in c.items() if x["strength"] is None}, {"HDFCBANK": "bank", "NTPC": "power company", "NVDA": "under investigation"})
        self.assertEqual({s: x["never"] for s, x in c.items() if x["never"]}, {"HDFCBANK": "Never a Buy here: we do not score banks.", "NTPC": "Never a Buy here: we do not score power companies."})
        self.assertEqual((c["HDFCBANK"]["buy_if"], c["M&M"]["tag"]), ("", "Good, but price too high"))
        self.assertNotRegex(json.dumps(next(p for p in c["NVDA"]["parts"] if p["id"] == "worth")), "[0-9]%")       # the worth is hidden, so no figure from it

    @REAL_SHEETS
    def test_todays_words(self):
        c = {s: case.company(f, case.sheet_px(f), self.AT) for s, f in case.load().items()}
        self.assertEqual({s for s, x in c.items() if x["signal"] in ("Reduce", "Sell")}, {"NVDA", "ASTS"})
        self.assertEqual([(c[s]["signal"], c[s]["stay_out"]) for s in ("AMZN", "NFLX", "MAPLELEAF", "VBL")], [("Hold", True), ("Hold", False), ("Hold", True), ("Hold", False)])

    def test_every_check_reads_right_with_its_answer(self):
        for name, t in [("company", case.COMPANY), *case.ASSETS.items()]:
            for cid in t:
                self.assertIn(cid, case.VERDICT, name)
        c = run(sheet(problem={**sheet()["problem"], "name": "Tax problem", "answers": {q: {"verdict": "broken", "why": "x", "source": "s1"} for q in case.QUESTIONS}}, price={"low_12m": 50.0, "low_date": day(3), "source": "s1"}))
        said = {p["id"]: f"{p['name']}: {p['say']}" for p in c["parts"]}
        self.assertEqual((said["problem"], said["falling"]), ("Tax problem: not solved yet", "Recent price: still falling"))

    def test_a_property_trust_loses_nothing_for_being_young(self):
        self.assertNotIn("record", case.ASSETS["reit"])
        self.assertFalse([1 for f in Assets.F.values() if f["kind"] == "reit" and "record" in f])

    def test_money_years_in_plain_words(self):
        f = {**sheet(), "year_end": "March"}
        self.assertEqual((case.yr(f, "FY21"), case.yr(f, "FY21", "FY22"), case.yr(sheet(), "FY21")), ("2021 (year to March)", "2021 and 2022 (years to March)", "2021"))
        for a, b in (("Rents rose in Q2 FY27.", "Rents rose in July to September 2026."), ("Q4 FY27", "January to March 2027"), ("FY28 payout", "Year to March 2028 payout"),
                     ("a range for FY27", "a range for the year to March 2027"), ("Indian REITs", "Indian property trusts"), ("Embassy REIT", "Embassy REIT")):
            self.assertEqual(case.simple(a), b)
        self.assertEqual(case.simple({"quote": "Q2 FY27", "text": "Q2 FY27", "sources": [{"title": "Q2 FY27"}]}), {"quote": "Q2 FY27", "text": "July to September 2026", "sources": [{"title": "Q2 FY27"}]})

    def test_what_changed_is_never_empty_and_says_when_it_was_us(self):
        p = Path(tempfile.mkdtemp()) / "case_log.jsonl"
        c = run()
        self.assertEqual(case.past(p), {})
        self.assertEqual(case.changed(c, None, T), {"since": "2026-12-22"})     # the day it was first scored: today
        old = {"ref": "stock:AAA", "strength": 40, "signal": "Reduce"}
        p.write_text(json.dumps({**old, "at": "2026-12-20T09:00:00+00:00"}) + "\n", encoding="utf-8")
        got = case.changed(c, case.past(p)["stock:AAA"], T)                      # an older line has no rules on it: the change is ours
        self.assertEqual(got, {"date": "2026-12-22", "from": "Reduce", "to": "Buy slowly", "text": case.OURS})
        case.log_scores(p, {"stock:AAA": (c, 60.0)}, T)
        self.assertEqual(case.changed(c, case.past(p)["stock:AAA"], T + timedelta(days=9)), got)
        hold = run(sheet(forecasts=None))
        case.log_scores(p, {"stock:AAA": (hold, 60.0)}, T + timedelta(days=2))   # the same rules: a change of the facts
        self.assertEqual(case.changed(hold, case.past(p)["stock:AAA"], T + timedelta(days=3)), {"date": "2026-12-24", "from": "Buy slowly", "to": hold["signal"], "text": ""})


class RoundSix(unittest.TestCase):
    """22 Dec 2026: the second reader and the second sceptic."""
    AT = WordAndNumber.AT

    def real(self):
        return {s: case.company(f, case.sheet_px(f), self.AT) for s, f in case.load().items()}

    def test_the_present_has_a_say_both_ways_and_only_when_the_year_and_the_12_months_agree(self):
        T_, F_ = True, False
        self.assertEqual([case.today(0, a, b)[0] for a, b in ((T_, T_), (T_, F_), (F_, T_), (T_, None), (None, T_))], [0.5, 0, 0, 0, 0])
        for m in (0.5, 1):
            self.assertEqual([case.today(m, a, b)[0] for a, b in ((F_, F_), (T_, F_), (F_, T_), (F_, None))], [0.5, m, m, m])
        self.assertEqual((case.today(0, T_, T_)[1], case.today(1, F_, F_)[1]), ("was weak, now passes", "was fine, now weak"))

    def test_cash_that_was_weak_and_passes_now_is_half_with_both_figures(self):
        f = sheet()
        for y in f["years"][:-1]:
            y.update(ocf=60)
        last = f["years"][-1]
        self.assertEqual(marks(run(f), "cash"), 0)                              # no 12 months on record: the five years decide
        f["ttm"] = {**(f.get("ttm") or {}), "ocf": last["ocf"], "capex": last["capex"], "pat": last["pat"], "source": "s1"}
        p = next(p for p in run(f)["parts"] if p["id"] == "cash")
        self.assertEqual((p["marks"], p["say"], p["mixed"]), (0.5, "was weak, now passes", True))
        self.assertIn("Over 5 years", p["found"])
        self.assertIn("in the last 12 months", p["found"])

    def test_every_company_is_judged_over_the_same_five_years(self):
        self.assertEqual(case.WINDOW, 5)
        for s, c in self.real().items():
            p = next((p for p in c["parts"] if p["id"] == "quality"), None)
            if p and p["marks"] is not None:
                self.assertIn("over the last 5 full years", p["found"], s)

    @REAL_SHEETS
    def test_heavy_building_counted_once_leaves_the_other_weights_in_step(self):
        c = self.real()["AMZN"]
        w = {p["id"]: p for p in c["parts"]}
        self.assertEqual((w["cash"]["marks"], w["growth"]["marks"], w["growth"]["weight"], w["growth"]["say"]), (0, None, 0, "counted once"))
        self.assertAlmostEqual(sum(p["weight"] for p in c["parts"]), 100, 6)
        self.assertAlmostEqual(w["quality"]["weight"] / w["debt"]["weight"], case.COMPANY["quality"][0] / case.COMPANY["debt"][0], 6)

    def test_a_price_above_the_fair_price_is_named_in_the_box_with_the_same_words(self):
        f = case.normal(sheet())
        said = {p: case.price_words(f, {"price": p})["say"] for p in (107.0, 135.0)}
        g = case.normal(sheet(name="Beta"))
        self.assertEqual(said, {p: case.price_words(g, {"price": p})["say"] for p in said})
        self.assertNotEqual(said[107.0], said[135.0])
        for s, c in self.real().items():
            mid = (c.get("worth") or {}).get("middle")
            px = case.sheet_px(case.load()[s])["price"]
            if mid and px > mid and not c["grey"]:
                self.assertRegex(c["why"], "price|fair", s)

    @REAL_SHEETS
    def test_the_rare_chance_line_gives_the_cards_own_main_reason_and_never_a_checks_name(self):
        for s, c in self.real().items():
            self.assertNotRegex(json.dumps(c["stop"] or {}) + (c["not_rare"] or ""), r"Down far enough|Cheap enough|Bought well", s)
        self.assertTrue(any(c["not_rare"] for c in self.real().values()))

    def test_the_past_is_quoted_only_under_a_failed_key_check(self):
        for s, c in self.real().items():
            if c["chance_line"]:
                self.assertTrue(c["failed"], s)
        self.assertEqual(run()["chance_line"], "")

    def test_the_newest_source_is_shown(self):
        f = sheet()
        f["sources"] = [{"id": "old", "date": "2026-05-01", "publisher": "A", "title": "a"}, {"id": "new", "date": "2026-11-01", "publisher": "B", "title": "b"}]
        self.assertEqual(case._src(f, ["old", "new"])["publisher"], "B")

    @REAL_SHEETS
    def test_the_estimate_says_what_drives_it(self):
        c = self.real()
        self.assertTrue(any("stake" in x for x in c["AMZN"]["worth"]["drives"]))
        self.assertTrue(any("tax" in x for x in c["ITC"]["worth"]["drives"]))
        self.assertNotRegex(json.dumps(case.load()["AMZN"]), r"Anthropic[^.]{0,80}(fast|strong|leading|best)")       # its maker also writes this page: a public price, nothing more

    def test_a_small_fixed_set_of_things_to_do(self):
        from equity import card
        c = self.real()
        said = {(x["if_out"], x["if_own"]) for x in c.values() if x.get("if_out")}
        self.assertTrue({a for a, _ in said} <= {card.DONT} | {a for a, _ in card.LINES.values()} | {"Don't buy now. Facts are missing."})
        self.assertNotRegex(json.dumps(list(said)), "Stay out|Wait")


class RoundSeven(unittest.TestCase):
    """22 Dec 2026: price alone never says Reduce."""
    AT = WordAndNumber.AT

    def test_no_price_turns_a_real_name_into_a_reduce(self):
        names = {**case.load(), **((case.load_search() or {}).get("companies") or {})}
        for s, f in names.items():
            px = case.sheet_px(f)
            at = {k: case.firm(f, {**px, "price": px["price"] * k, "high": max(px["high"] or 0, px["price"] * k)}, self.AT) for k in (0.5, 0.8, 1, 1.05, 1.5, 3, 20)}
            for k, c in at.items():
                if c["signal"] in ("Reduce", "Sell"):
                    full = [x for x in c["failed"] if not x.get("near")]
                    self.assertTrue(c["grey"] or len(full) > 1 or {x["id"] for x in full} & {*case.HARD, "accounts_in_doubt"}, (s, k))

    @REAL_SHEETS
    def test_amazon_and_intuitive_surgical_read_alike(self):
        names = {**case.load(), **(case.load_search() or {}).get("companies", {})}
        a, b = (case.company(names[s], case.sheet_px(names[s]), self.AT) for s in ("AMZN", "ISRG"))
        for c in (a, b):
            self.assertEqual(c["signal"], "Hold")
            self.assertIn("price is too high: ", c["why"].lower())


def matter(kind, claim=None, what="A case."):
    return {"kind": kind, "what": what, "claim": claim, "date": day(30), "source": "s1", **({"owed": 0} if kind == "settled" else {})}


class RoundEight(unittest.TestCase):
    """Court cases by one rule, dividends in every estimate, a rate from the bond of the money used, plain cards."""
    AT = WordAndNumber.AT
    ALL = {**case.load(), **(case.load_search() or {}).get("companies", {})}

    def legal(self, *matters, on=5, **kw):
        return sheet(problem=None, legal={"on": day(on), "where": "its reports and the press", "matters": list(matters)}, **kw)

    def test_what_each_kind_costs(self):
        pat = sheet()["years"][-1]["pat"]
        for ms, want in (([], 1), ([matter("settled")], 1), ([matter("private", pat * 9)], 1), ([matter("inquiry")], 0.75), ([matter("case")], 0.5), ([matter("criminal")], 0),
                         ([matter("case", pat * 0.04)], 1), ([matter("case", pat * 0.06)], 0.5), ([matter("inquiry", pat * 0.6)], 0),
                         ([matter("inquiry"), matter("case")], 0.5), ([matter("inquiry")] * 5, 0.75),       # the worst counts, never the sum
                         ([matter("case", pat * 0.3), matter("case", pat * 0.3)], 0)):                       # the sizes are added up
            f = self.legal(*ms)
            self.assertEqual(case.problems(f), [])
            self.assertEqual(marks(run(f), "problem"), want, ms)

    def test_none_found_only_with_its_search(self):
        p = next(x for x in run(self.legal())["parts"] if x["id"] == "problem")
        self.assertIn("its reports and the press", p["found"])
        self.assertIn("Searched on", p["found"])
        f = self.legal()
        del f["legal"]
        self.assertIsNone(marks(run(f), "problem"))
        self.assertIsNone(marks(run(self.legal(on=case.STALE_DAYS + 5)), "problem"))

    def test_a_named_problem_and_a_case_never_add_up(self):
        bad = {**sheet()["problem"], "answers": {q: {"verdict": "broken", "why": "x", "source": "s1"} for q in case.QUESTIONS}}
        self.assertEqual(marks(run(sheet(problem=bad)), "problem"), 0)
        self.assertEqual(marks(run(sheet(legal={"on": day(5), "where": "the press", "matters": [matter("case")]})), "problem"), 0.5)

    def test_every_company_was_searched(self):
        for s, f in self.ALL.items():
            self.assertTrue(f["legal"]["where"] and f["legal"]["on"], s)
            box = case.company(f, case.sheet_px(f), self.AT)["legal"]                # on every card, also one without a score
            self.assertEqual(len(box["rows"]), len(f["legal"]["matters"]), s)
            self.assertTrue(all(r["source"] and r["date"] for r in box["rows"]), s)

    def test_a_broken_record_is_refused(self):
        for x in ({"on": "soon", "where": "x", "matters": []}, {"on": day(5), "where": "", "matters": []}, {"on": day(5), "where": "x", "matters": [{"kind": "rumour", "what": "x", "date": day(5)}]},
                  {"on": day(5), "where": "x", "matters": [{**matter("case"), "claim": "big"}]}):
            self.assertIn("legal", " ".join(case.problems(sheet(legal=x))), x)

    def test_every_estimate_follows_the_same_rules(self):
        for s, f in self.ALL.items():
            w = f.get("worth") or {}
            if not w.get("middle"):
                continue
            i, a = w["inputs"], w["assume"]
            self.assertEqual(a["rate"], case.RATES["USD" if f["currency"] == "USD" or s == "INFY" else "INR"], s)      # Infosys: its sums are in dollars
            self.assertEqual(i["discount_rate_pct"], a["rate"], s)
            self.assertEqual((a["dividend"], bool(i["dividend"].get("source"))), (i["dividend"]["a_share_a_year"], a["dividend"] > 0), s)
            self.assertAlmostEqual(a["growth"], min(a["past_growth"] / 2, 15), delta=0.11, msg=s)
            self.assertNotRegex(str(i["growth_from"]["start"]), "2021", s)
            said = " ".join(case.drives(f))
            for word in ("safe", "dividend", "bad case", "before the pandemic"):
                self.assertIn(word, said, s)

    @REAL_SHEETS
    def test_a_dear_company_says_why_nothing_is_sold(self):
        from equity import card
        for sig, dear, want in (("Hold", True, card.WHY_KEEP), ("Hold", False, ""), ("Reduce", True, ""), ("Sell", True, "")):
            self.assertEqual(card.lines(sig, {"kind": "company", "dear": dear})["own_why"], want)
        dear = {s for s, f in self.ALL.items() if case.company(f, case.sheet_px(f), self.AT)["dear"]}
        self.assertLessEqual({"AMZN", "M&M", "VBL"}, dear)

    def test_a_record_a_point_off_moves_the_word_nowhere(self):
        at = lambda v: case.grade("record", {"v": v, "periods": 11})  # noqa: E731
        self.assertEqual((at(68), at(54.9), at(55)), (1, 0, 0.5))
        self.assertGreater(at(66), 0.95)
        self.assertEqual(case.grade("record", {"v": 84, "periods": 8, "max": 0.5}), 0.5)

    def test_the_news_on_a_card_is_the_sheets_own(self):
        for s, f in case.load().items():
            n = case.company(f, case.sheet_px(f), self.AT)["news"]
            self.assertTrue(n["text"] and n["date"] and n["source"]["url"], s)
        self.assertIn("news", " ".join(case.problems(sheet(news={"date": "soon", "text": "x"}))))


class RoundNine(unittest.TestCase):
    """Each bill counts once, one basis named for each multiple, words beside the number, no card that says two things."""
    AT, ALL = RoundEight.AT, RoundEight.ALL

    def test_a_settled_bill_comes_off_the_worth_and_a_disputed_one_costs_marks(self):
        f = sheet(problem=None, legal={"on": day(5), "where": "the press", "matters": [{**matter("settled"), "owed": 40}]})
        self.assertIn("must be taken off", " ".join(case.problems(f)))
        f["worth"] = {**f["worth"], "bills_off": {"amount": 40, "per_share": 2.5, "what": "the settlement"}}
        self.assertEqual(case.problems(f), [])
        self.assertEqual(marks(run(f), "problem"), 1)
        self.assertIn("Taken off, because the bill is settled: the settlement", case.bills_line(f))
        f["legal"]["matters"] = [matter("case", 40)]
        self.assertIn("must be taken off", " ".join(case.problems(f)))             # disputed, yet taken off: counted twice
        f["legal"]["matters"] = [{**matter("case", 40), "owed": 40}]
        self.assertIn("only a settled or final bill", " ".join(case.problems(f)))
        f["legal"]["matters"] = [{k: v for k, v in matter("settled").items() if k != "owed"}]
        self.assertIn("still owed", " ".join(case.problems(f)))

    @REAL_SHEETS
    def test_every_sheet_follows_the_one_rule_for_bills(self):
        for s, f in self.ALL.items():
            w = f.get("worth") or {}
            self.assertEqual(case.problems(f), [], s)
            if w.get("middle") is None:
                continue
            due, i = case.owed(f), w["inputs"]
            if s != "NVDA":                                                     # its `bills` are guarantees, in the bad case only
                self.assertEqual(i.get("bills") or 0, due, s)
            if due:
                self.assertAlmostEqual(w["bills_off"]["per_share"], due / (i.get("diluted_shares_m") or i["shares_m"]), delta=0.05, msg=s)
            self.assertTrue(any("taken off" in x.lower() for x in case.drives(f)), s)
        meta = self.ALL["META"]
        kinds = {m["claim"]: m["kind"] for m in meta["legal"]["matters"] if m.get("claim")}
        self.assertEqual((kinds[25000], kinds[16000], case.owed(meta)), ("case", "case", 18590))
        self.assertNotIn("18.59", meta["problem"]["what"])

    @REAL_SHEETS
    def test_every_multiple_says_which_profit_it_uses(self):
        for s, f in self.ALL.items():
            w = f.get("worth") or {}
            if w.get("middle") is not None:
                want = "next" if s in ("ITC", "M&M") else "past"
                self.assertEqual(w["assume"]["basis"], want, s)
                self.assertIn(case.BASIS[want], " ".join(case.drives(f)), s)
        for s in ("HDFCBANK", "NTPC"):
            self.assertIn("forecasts for the next year", case.company(self.ALL[s], case.sheet_px(self.ALL[s]), self.AT)["price_line"])

    @REAL_SHEETS
    def test_the_words_beside_the_number_follow_the_parts(self):
        part = lambda k, m: {"id": k, "marks": m, "weight": case.COMPANY[k][0]}  # noqa: E731
        def say(m, price, sig="Hold", n=70):
            return case.beside({"kind": "company", "signal": sig, "strength": n, "parts": [part(k, m) for k in case.BUSINESS], "worth": {"bad": 80, "middle": 100, "good": 130, "price": price}})
        self.assertEqual([say(1, p) for p in (60, 95, 120, 300)], ["good business, price low", "good business, price not low enough", "good business, price too high", "good business, price far too high"])
        self.assertEqual((say(0.5, None), say(0, 95)), ("business with weak spots, price not judged", "weak business, price not low enough"))
        self.assertEqual((say(1, 95, "Buy slowly"), say(1, 95, n=None)), ("", ""))
        c = lambda s: case.company(self.ALL[s], case.sheet_px(self.ALL[s]), self.AT)  # noqa: E731
        self.assertEqual((c("M&M")["beside"], c("NTPC")["beside"]), ("good business, price too high", ""))

    def test_an_answered_gap_is_shown_answered_and_the_research_is_kept(self):
        f, old = Assets.F["NIFTY50"], {"gaps": ["No page we could open gave the Nifty's long-run average valuation, so it is not settled here.", "Another gap."]}
        new = case.with_answers(old, f, self.AT)
        self.assertIn("about usual", new["gaps"][0])
        self.assertEqual((new["gaps"][1], "not settled" in old["gaps"][0]), ("Another gap.", True))
        self.assertEqual(case.with_answers(old, f, self.AT + timedelta(days=90)), old)          # the check itself is too old: the gap is open again

    @REAL_SHEETS
    def test_a_fair_price_names_itself_as_our_estimate(self):
        src = {"title": "Report", "publisher": "The company", "url": "https://x", "date": "2026-11-05"}
        f = self.ALL["M&M"]
        self.assertTrue(case.ours(f, "The price is above our fair price.", src)["own"])
        self.assertNotIn("own", case.ours(f, "Tractor sales fell 6%.", src) or {})


class Words(unittest.TestCase):
    def test_no_long_dash_and_no_old_words(self):
        text = json.dumps([run(), run(sheet(last_result=day(200))), run(sheet(worth=None)), *(Assets().one(s) for s in Assets.F)], ensure_ascii=False)
        self.assertNotRegex(text, "[\u2013\u2014]")
        self.assertNotRegex(text, r"% sure|of \d+ checks")


if __name__ == "__main__":
    unittest.main()
