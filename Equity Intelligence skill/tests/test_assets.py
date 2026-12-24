"""Assets section (2026-12-13): the price rules, the signal's on / off memory, the one ping, and (2026-12-22) when a case is
read again and what a failed read leaves behind. Fake prices, fake clock, fake pages, fake Claude, fake hub. Never a network call, never a paid call.

    python3 -m unittest tests.test_assets      (from the skill folder)
"""
import copy
import sys
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent)); import _sandbox  # noqa: E402,E702  no real data, network or key
import test_asset_case as made_up  # noqa: E402  its pages and its answer
from equity import asset_case, asset_sources, assets, core  # noqa: E402

IST = ZoneInfo("Asia/Kolkata")
T0 = datetime(2026, 12, 11, 20, 0, tzinfo=IST)
S = assets.settings({})


def series(last, n=300, drift=0.0, end="2026-12-11"):
    """n daily closes ending at `end`, falling or rising linearly so that the last is `last`."""
    d0 = datetime.fromisoformat(end).date()
    first = last / (1 + drift) if drift else last
    out = []
    for i in range(n):
        v = first + (last - first) * i / (n - 1)
        out.append(((d0 - timedelta(days=n - 1 - i)).isoformat(), round(v, 2)))
    return out


def chart(closes, divs=()):
    return {"closes": closes, "dividends": list(divs), "price": closes[-1][1], "time": T0, "currency": "INR",
            "chg_pct": None, "high52": None, "low52": None, "open_at": None, "close_at": None}


class Rules(unittest.TestCase):
    def test_sma_needs_enough_closes(self):
        self.assertEqual(assets.sma([1, 2, 3, 4], 2), 3.5)
        self.assertIsNone(assets.sma([1, 2], 5))

    def test_trend_and_dip(self):
        r = assets.trend_rule(90.0, 100.0, 300, S)
        self.assertEqual(r["state"], "on")
        self.assertIn("10.0% under its 200-day average 100.00", r["reason"])
        self.assertEqual(assets.trend_rule(110.0, 100.0, 300, S)["state"], "off")
        self.assertEqual(assets.trend_rule(110.0, None, 50, S)["state"], "na")
        self.assertEqual(assets.dip_rule(88, 100, 10)["state"], "on")
        self.assertEqual(assets.dip_rule(95, 100, 10)["state"], "off")
        self.assertEqual(assets.dip_rule(95, None, 10)["state"], "na")

    def test_ratio_rule_both_ways(self):
        ratio = {"value": 85.7, "gold": 3743.7, "silver": 43.68, "as_of": "2026-12-11"}
        self.assertEqual(assets.ratio_rule("silver", ratio, S)["state"], "on")
        self.assertEqual(assets.ratio_rule("gold", ratio, S)["state"], "off")
        self.assertEqual(assets.ratio_rule("gold", dict(ratio, value=60.0), S)["state"], "on")
        self.assertEqual(assets.ratio_rule("gold", None, S)["state"], "na")

    def test_reit_yield_counts_only_the_last_year_and_needs_three_payouts(self):
        divs = [("2025-10-01", 9.0), ("2026-02-11", 6.0), ("2026-05-01", 6.0), ("2026-08-04", 6.0), ("2026-10-30", 7.0)]
        y = assets.reit_yield(400.0, divs, "2026-12-11", S)
        self.assertEqual((y["n"], y["ttm"], y["pct"]), (4, 25.0, 6.25))        # the 2025 payout is out of the window
        self.assertIsNone(assets.reit_yield(400.0, divs[:3], "2026-12-11", S)["pct"])   # 2 in the window: no yield

    def test_yield_rule_alone_when_the_bond_is_missing(self):
        y = {"pct": 7.0, "ttm": 28.0, "n": 4}
        r = assets.yield_rule(y, None, S)
        self.assertEqual(r["state"], "na")
        self.assertIn("7.00%", r["reason"])
        self.assertIn("could not be read", r["reason"])
        self.assertEqual(assets.yield_rule(y, {"yield": 7.2}, S)["state"], "on")      # -0.20 is within -0.5
        self.assertEqual(assets.yield_rule(y, {"yield": 7.8}, S)["state"], "off")
        self.assertEqual(assets.yield_rule({"pct": None, "n": 2}, {"yield": 7.2}, S)["state"], "na")

    def test_signal_needs_two_of_three_and_never_more_than_the_rules_it_has(self):
        on, off = {"state": "on"}, {"state": "off"}
        self.assertEqual(assets.signal_now([on, off, off], S)[0], False)
        self.assertEqual(assets.signal_now([on, on, off], S)[0], True)
        self.assertEqual(assets.signal_now([on], S)[2], 1)

    def test_bond_sentence(self):
        html = "x India 10Y Bond Yield eased to 7.22% on December 11, 2026, marking a 0.04 percentage points decrease"
        self.assertEqual(assets.parse_bond(html), {"yield": 7.22, "date": "2026-12-11"})
        self.assertIsNone(assets.parse_bond("India 10Y Bond Yield rose to 77.2% on December 11, 2026"))
        self.assertIsNone(assets.parse_bond("nothing here"))

    def test_bond_last_good_reading_is_kept_for_a_week_only(self):
        with mock.patch.object(assets.requests, "get", side_effect=assets.requests.RequestException("down")):
            self.assertEqual(assets.fetch_bond(T0, S, {"yield": 7.1, "date": "2026-12-08"})["yield"], 7.1)
            self.assertIsNone(assets.fetch_bond(T0, S, {"yield": 7.1, "date": "2026-11-20"}))
            self.assertIsNone(assets.fetch_bond(T0, S, None))


class Machine(unittest.TestCase):
    def test_first_sight_then_on_then_held_then_off_then_on_again(self):
        st, ev = assets.step(None, True, T0, S)
        self.assertEqual(ev, "baseline_on")
        st, ev = assets.step(st, True, T0 + timedelta(days=1), S)
        self.assertIsNone(ev)
        st, ev = assets.step(st, False, T0 + timedelta(days=2), S)           # slips: held, not off
        self.assertEqual((ev, st["on"]), (None, True))
        st, ev = assets.step(st, True, T0 + timedelta(days=3), S)           # back before 3 days: still the same signal
        self.assertEqual((ev, st["off_since"]), (None, None))
        st, _ = assets.step(st, False, T0 + timedelta(days=4), S)
        st, ev = assets.step(st, False, T0 + timedelta(days=8), S)
        self.assertEqual((ev, st["on"]), ("turned_off", False))
        st, ev = assets.step(st, True, T0 + timedelta(days=9), S)
        self.assertEqual(ev, "turned_on")


class FalseDates(unittest.TestCase):
    """His own file said "since 25 Nov": a test's clock, from before Assets existed (22 Dec 2026)."""

    def test_a_date_from_before_the_feature_is_not_shown_or_acted_on(self):
        bad = "2026-11-25T11:30:00+05:30"
        st = assets._true_dates({"on": True, "since": bad, "off_since": bad, "pinged": False})
        self.assertEqual(st, {"on": True, "since": None, "off_since": None, "pinged": True})
        self.assertEqual(assets.step(st, True, T0, S), (st, None))                # still on, no second ping
        self.assertEqual(assets.step(st, False, T0, S)[1], None)                  # and not switched off at once

    def test_a_real_date_stays(self):
        st = {"on": True, "since": "2026-12-14T09:20:00+05:30", "off_since": None, "pinged": True}
        self.assertEqual(assets._true_dates(st), st)


class MissingDay(unittest.TestCase):
    """22 Dec 2026: Yahoo lists the four NSE REITs as funds whose live price stopped on 24 July 2024, so the empty bar of
    21 Dec could not be filled and they stayed at 18 Dec while everything else moved on. The BSE listing has the day."""

    def fetch(self, bse):
        cl = [((T0 - timedelta(days=d)).date().isoformat(), 420.0) for d in range(60, 3, -1)]
        self.day = T0.date().isoformat()
        nse = {**chart(cl), "gaps": [self.day], "market_day": "2024-07-24", "price": 369.92, "chg_pct": 1.5}
        self.asked = []

        def get(sym, *a, **k):
            self.asked.append(sym)
            return nse if sym.endswith(".NS") else bse
        a = {"symbol": "EMBASSY", "yahoo": "EMBASSY.NS", "name": "Embassy", "kind": "reit"}
        with mock.patch.object(core, "chart", side_effect=get):
            ch = assets.fetch(a, T0, assets.settings({}))
        return assets.build_item(a, ch, None, None, assets.settings({}), T0)

    def test_the_missing_day_comes_from_the_other_exchange_and_says_so(self):
        d = T0.date().isoformat()
        it = self.fetch({**chart([(d, 422.36)]), "market_day": d, "price": 422.36, "chg_pct": 0.033})
        self.assertEqual((it["price"], it["price_date"], it["price_from"], it["chg_pct"]), (422.36, d, "BSE", 0.03))
        self.assertEqual(self.asked, ["EMBASSY.NS", "EMBASSY.BO"])

    def test_no_other_listing_keeps_the_true_date(self):
        it = self.fetch(None)
        self.assertEqual((it["price"], it["price_date"], it.get("price_from")), (420.0, (T0 - timedelta(days=4)).date().isoformat(), None))


class Cycle(unittest.TestCase):
    """run() end to end with fakes: GOLDBEES only (falling prices, so trend and dip are on)."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.sent, self.calls, self.spent = [], [], [0.0]
        self.prices = {"GOLDBEES.NS": series(100.0, drift=-0.4), "GC=F": series(3743.7), "SI=F": series(43.68)}
        cfg = {"assets": {"list": [{"symbol": "GOLDBEES", "yahoo": "GOLDBEES.NS", "name": "Gold", "kind": "gold"}],
                          "research": {"auto_paid": True}}}                       # his yes; the default is off, tested below
        self.c = cfg
        self.heads, self.gathered = [], []
        (self.tmp / "seed.json").write_text("{}", encoding="utf-8")
        self.p = [mock.patch.object(assets, "FILE", self.tmp / "assets.json"),
                  mock.patch.object(asset_case, "FILE", self.tmp / "asset_cases.json"),
                  mock.patch.object(asset_case, "SEED", self.tmp / "seed.json"),
                  mock.patch.object(core, "now", side_effect=lambda: self.now),
                  mock.patch.object(asset_sources, "headlines", side_effect=lambda *a, **k: self.heads),
                  mock.patch.object(asset_sources, "gather", side_effect=lambda a, *k: self.gathered.append((a["symbol"], k)) or (made_up.DOCS, [])),
                  mock.patch.object(core, "chart", side_effect=self.fake_chart),
                  mock.patch.object(core, "notify", side_effect=lambda *a, **k: self.sent.append((a, k)) or {"ok": True}),
                  mock.patch.object(core.agentlive, "gate", return_value=(None, None)),
                  mock.patch.object(core.claudekit, "request", side_effect=self.fake_request),
                  mock.patch.object(core.claudekit, "spent", side_effect=lambda a, p=None: self.spent[0]),
                  mock.patch.object(core.claudekit, "caps", return_value={})]
        for p in self.p:
            p.start()
        self.reply = None

    def tearDown(self):
        for p in self.p:
            p.stop()

    def fake_chart(self, sym, rng="1mo", events=False):
        """The prices move with the fake clock: the last close is always the day of the run."""
        cl = self.prices.get(sym)
        if not cl or cl[-1][0] < "2026-12-01":           # a series pinned to an old date stays old (the stale test)
            return chart(cl) if cl else None
        last = datetime.fromisoformat(cl[-1][0]).date()
        shift = self.now.date() - last
        return chart([((datetime.fromisoformat(d).date() + shift).isoformat(), v) for d, v in cl])

    def fake_request(self, agent, call, system, user, schema=None, **kw):
        self.calls.append((agent, call, kw, user))
        self.spent[0] += 0.05
        return self.reply or core.claudekit.Reply(data=copy.deepcopy(made_up.OUT), usd=0.05)

    def item(self, n=0):
        return assets.public(self.c)["items"][n]

    def seed(self, day, sym="GOLDBEES", **change):
        """A bundled first case of that day."""
        c, _ = asset_case.build(dict(made_up.A, symbol=sym), copy.deepcopy(made_up.OUT), made_up.DOCS, [], None, T0)
        c["sources"] = [dict(x, date=x["date"] if x["date"] <= day else "") for x in c["sources"]]
        have = core.load(asset_case.SEED, {})
        core.save(asset_case.SEED, {**have, sym: {**c, "as_of": day, "by": "cloud research", **change}})

    now = T0

    def run_(self, t, **k):
        self.now = t
        return assets.run(self.c, t, force=True, **k)

    def test_first_run_pings_nothing_and_writes_the_missing_case(self):
        self.assertTrue(assets.public(self.c)["items"][0]["pending"])
        self.assertIn("No case has been written yet", self.item()["case_status"]["text"])
        out = self.run_(T0)
        self.assertEqual(self.sent, [])
        self.assertEqual([(c[0], c[1], c[2]["model"]) for c in self.calls], [("equity_assets", "asset_case", "claude-sonnet-5-6")])
        self.assertTrue(out["items"]["GOLDBEES"]["signal"]["on"])
        it = self.item()
        self.assertEqual((it["case"]["view"]["lean"], it["case_status"]), ("balanced", {"state": "ok", "text": ""}))

    def test_one_ping_when_it_turns_on_none_while_it_stays_on_one_after_off_and_on(self):
        self.prices["GOLDBEES.NS"] = series(100.0, drift=0.0)         # flat: the rules are off at first
        self.prices["GOLDBEES.NS"] = series(200.0)
        self.run_(T0)
        self.assertEqual(self.sent, [])
        self.prices["GOLDBEES.NS"] = series(100.0, drift=-0.4)         # now on
        self.run_(T0 + timedelta(days=1))
        self.assertEqual(len(self.sent), 1)
        a, k = self.sent[0]
        self.assertEqual(a[2], "GOLDBEES · price signal on")
        self.assertIn("For: Supply still falls short of demand. Against: US rates are rising.", a[3])
        self.assertEqual(a[5:7], (False, None))
        self.assertTrue(a[4].endswith("#asset-GOLDBEES"))
        for d in (2, 3, 4):                                           # stays on: nothing more
            self.run_(T0 + timedelta(days=d))
        self.assertEqual(len(self.sent), 1)
        self.prices["GOLDBEES.NS"] = series(200.0)                    # off for good (3+ days) ...
        for d in (5, 6, 9):
            self.run_(T0 + timedelta(days=d))
        self.prices["GOLDBEES.NS"] = series(100.0, drift=-0.4)         # ... then on again
        self.run_(T0 + timedelta(days=10))
        self.assertEqual(len(self.sent), 2)

    def test_no_paid_read_starts_by_itself_until_he_allows_it(self):
        self.assertIs(assets.settings({})["research"]["auto_paid"], False)
        del self.c["assets"]["research"]
        self.seed("2026-10-01")                                                   # far older than a month, and a signal is on
        self.now = T0
        assets.run(self.c, T0, force=True)
        self.assertEqual((self.calls, self.gathered), ([], []))
        self.assertTrue(self.item()["case"])                                      # the case stays on the page
        self.assertIn("Automatic updates are off", self.item()["case_status"]["text"])

    def test_the_case_is_there_with_no_signal_and_before_any_price(self):
        """2026-12-22: research was only read while a price signal was on, so most assets had none."""
        self.seed("2026-12-10")
        self.assertEqual((self.item()["pending"], self.item()["case"]["as_of"]), (True, "2026-12-10"))
        self.prices["GOLDBEES.NS"] = series(200.0)
        self.run_(T0)
        self.assertEqual((self.item()["signal"]["on"], self.item()["case"]["as_of"], self.calls), (False, "2026-12-10", []))

    def test_read_again_every_month_and_the_old_version_is_kept(self):
        self.prices["GOLDBEES.NS"] = series(200.0)
        self.seed("2026-12-10", **{"for": self._points("An older reason")})
        self.run_(T0 + timedelta(days=28))
        self.assertEqual(self.calls, [])
        self.run_(T0 + timedelta(days=29))                            # 30 days after the case
        self.assertEqual(len(self.calls), 1)
        it = self.item()
        self.assertEqual((it["case"]["as_of"], it["case"]["by"], it["case"]["because"]), ("2027-01-09", "agent", "monthly"))
        h = it["case_history"][0]
        self.assertEqual((h["as_of"], h["replaced"]), ("2026-12-10", "2027-01-09"))
        self.assertIn("Why you might buy, gone: An older reason.", h["changed"])
        self.assertIn("Why you might buy, new: Investors are coming back.", h["changed"])

    @staticmethod
    def _points(title):
        c, _ = asset_case.build(made_up.A, copy.deepcopy(made_up.OUT), made_up.DOCS, [], None, T0)
        return [c["for"][0], dict(c["for"][1], title=title)]

    def test_a_signal_reads_again_only_when_the_case_is_a_week_old(self):
        self.prices["GOLDBEES.NS"] = series(200.0)
        self.seed("2026-12-10")
        self.run_(T0)
        self.prices["GOLDBEES.NS"] = series(100.0, drift=-0.4)
        self.run_(T0 + timedelta(days=1))                             # on, but the case is two days old
        self.assertEqual((len(self.sent), len(self.calls)), (1, 0))
        self.run_(T0 + timedelta(days=6))
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(self.item()["case"]["because"], "signal")
        self.run_(T0 + timedelta(days=20))                            # the same signal never asks twice
        self.assertEqual(len(self.calls), 1)

    def test_news_reads_again_only_when_two_known_outlets_report_the_same_event(self):
        self.prices["GOLDBEES.NS"] = series(200.0)
        self.seed("2026-12-05")
        n = lambda src, title: {"at": core.iso(T0 + timedelta(days=1)), "title": title, "source": src, "url": "https://x.example/1", "own": False}  # noqa: E731
        self.heads = [n("Reuters", "Centre raises gold import duty to 9%"), n("Reuters", "Gold import duty up")]
        self.run_(T0 + timedelta(days=2))
        self.assertEqual(self.calls, [])                              # one outlet, twice
        self.heads.append(n("Mint", "Import duty on gold is raised"))
        self.spent[0] = 1.5                                           # over 60% of the month: news waits
        self.run_(T0 + timedelta(days=3))
        self.assertEqual((self.calls, self.item()["case_status"]["state"]), ([], "ok"))
        self.spent[0] = 0.0
        self.run_(T0 + timedelta(days=4))
        self.assertEqual((len(self.calls), self.item()["case"]["because"]), (1, "news"))

    def test_over_the_cap_nothing_is_fetched_or_paid_and_the_page_says_so(self):
        self.prices["GOLDBEES.NS"] = series(200.0)
        self.seed("2026-11-01")
        self.spent[0] = 1.99
        self.run_(T0)
        self.prices["GOLDBEES.NS"] = series(100.0, drift=-0.4)
        self.run_(T0 + timedelta(days=1))
        self.assertEqual((self.calls, self.gathered, len(self.sent)), ([], [], 1))    # the price ping still comes
        pub = assets.public(self.c)
        self.assertTrue(pub["research_paused"])
        self.assertIn(asset_case.WHY["cap"], pub["items"][0]["case_status"]["text"])
        self.assertEqual(pub["items"][0]["case"]["as_of"], "2026-11-01")
        self.spent[0] = 0.0                                           # a new month
        self.run_(T0 + timedelta(days=22))
        self.assertEqual((len(self.calls), assets.public(self.c)["research_paused"]), (1, False))

    def test_a_failed_read_keeps_the_last_good_case_says_why_and_is_tried_again(self):
        """2026-12-22: any paid call closed the signal's episode, so a read that failed was never tried again."""
        self.seed("2026-11-01")
        self.reply = core.claudekit.Reply(error="answer cut at max_tokens", usd=0.05)
        self.run_(T0)
        it = self.item()
        self.assertEqual((it["case"]["as_of"], it["case_status"]["state"]), ("2026-11-01", "failed"))
        for x in (asset_case.WHY["cut"], "The case below is from 1 Nov 2026.", "Next try after 12 Dec 2026, 02:00."):
            self.assertIn(x, it["case_status"]["text"])
        for h, n in ((5, 1), (7, 2), (14, 2), (32, 3), (96, 3)):      # after 6 hours, then a day; three paid tries a week
            self.run_(T0 + timedelta(hours=h))
            self.assertEqual(len(self.calls), n, h)
        self.reply = None
        self.run_(T0 + timedelta(days=7, hours=1))
        self.assertEqual((self.item()["case"]["as_of"], self.item()["case_status"]["state"]), ("2026-12-18", "ok"))

    def test_a_thin_read_never_replaces_a_good_case(self):
        self.seed("2026-11-01")
        self.reply = core.claudekit.Reply(data={**copy.deepcopy(made_up.OUT), "for": []}, usd=0.05)
        self.run_(T0)
        self.assertEqual((self.item()["case"]["as_of"], self.item()["case"]["view"]["lean"]), ("2026-11-01", "balanced"))
        self.assertIn(asset_case.WHY["thin"], self.item()["case_status"]["text"])
        core.save(asset_case.SEED, {})
        core.save(asset_case.FILE, {})
        self.run_(T0)                                                 # with nothing better, the thin one is shown as what it is
        self.assertEqual(self.item()["case"]["view"]["lean"], "not enough evidence")

    def test_one_asset_a_pass_the_oldest_first(self):
        self.c["assets"]["list"].append({"symbol": "SILVERBEES", "yahoo": "GOLDBEES.NS", "name": "Silver", "kind": "silver"})
        self.prices["GOLDBEES.NS"] = series(200.0)
        self.seed("2026-11-05")
        self.seed("2026-11-01", "SILVERBEES")
        for n in range(1, 4):
            self.run_(T0 + timedelta(hours=n))
        self.assertEqual([g[0] for g in self.gathered], ["SILVERBEES", "GOLDBEES"])

    def test_a_crash_while_reading_never_stops_prices_and_a_broken_first_case_is_not_shown(self):
        self.seed("2026-12-10", what="")
        with mock.patch.object(asset_sources, "gather", side_effect=RuntimeError("boom")):
            self.assertIn("GOLDBEES", self.run_(T0)["items"])
        self.assertIsNone(self.item()["case"])
        self.assertIn(asset_case.WHY["broke"], self.item()["case_status"]["text"])

    def test_no_price_keeps_the_old_card_marked_old_and_judges_nothing(self):
        self.run_(T0)
        self.prices["GOLDBEES.NS"] = series(100.0, drift=-0.4, end="2026-11-01")     # a last close a month old
        out = self.run_(T0 + timedelta(days=1))
        self.assertTrue(out["items"]["GOLDBEES"]["stale"])

    def test_once_mode_changes_no_state_and_pays_nothing(self):
        self.run_(T0, live=False)
        self.assertEqual((self.calls, self.sent), ([], []))
        self.assertEqual(self.run_(T0 + timedelta(days=1), live=False)["sig"], {})

    def test_cached_within_the_hour(self):
        assets.run(self.c, T0, force=True)
        with mock.patch.object(core, "chart", side_effect=AssertionError("no fetch expected")):
            assets.run(self.c, T0 + timedelta(minutes=20))

    def test_a_trusts_own_payout_yield_is_a_document(self):
        it = {"yield": {"pct": 6.28, "ttm": 26.55, "n": 4}, "price": 423.0, "price_date": "2026-12-11"}
        a = {"symbol": "EMBASSY", "yahoo": "EMBASSY.NS", "name": "Embassy", "kind": "reit"}
        d = asset_case.own_document(a, it, {"yield": 6.9, "date": "2026-12-11"})[0]
        self.assertIn("payout yield of 6.28% before tax", d["text"])
        self.assertIn("0.62 points lower", d["text"])
        self.assertEqual((asset_case.own_document(a, dict(it, stale=True), None), asset_case.own_document(a, None, None)), ([], []))

    def test_reit_card_has_yield_and_the_bond_note_when_no_bond(self):
        d0 = [("2026-02-11", 6.5), ("2026-04-30", 6.5), ("2026-08-04", 6.3), ("2026-10-30", 7.0)]
        self.prices["EMBASSY.NS"] = series(432.0, drift=0.0)
        c = {"assets": {"list": [{"symbol": "EMBASSY", "yahoo": "EMBASSY.NS", "name": "Embassy", "kind": "reit"}]}}
        with mock.patch.object(core, "chart", side_effect=lambda sym, rng="1mo", events=False: chart(self.prices[sym], d0)), \
                mock.patch.object(assets.requests, "get", side_effect=assets.requests.RequestException("down")):
            assets.run(c, T0, force=True)
            pub = assets.public(c)
        it = pub["items"][0]
        self.assertEqual(it["yield"]["n"], 4)
        self.assertEqual([r["id"] for r in it["rules"]][0], "yield")
        self.assertEqual(it["rules"][0]["state"], "na")
        self.assertIn("10-year bond yield could not be read", pub["bond_note"])
        self.assertIn("The score uses the last reading, 7.22%", pub["bond_note"])

    def test_the_payout_check_and_the_price_rule_use_one_bond_yield(self):
        at = datetime(2026, 12, 23, 9, tzinfo=T0.tzinfo)
        self.assertEqual(assets.last_bond(None, at), {"yield": 7.22, "date": "2026-12-21"})        # nothing read yet: the hand-checked one
        old, new = {"yield": 7.1, "date": "2026-12-11"}, {"yield": 7.3, "date": "2026-12-22"}
        self.assertEqual((assets.last_bond(old, at)["yield"], assets.last_bond(new, at)["yield"]), (7.22, 7.3))
        got = assets.strength.load_bonds(at, live=new)["IN"]
        self.assertEqual((got["pct"], got["date"], got["source"]["date"]), (7.3, "2026-12-22", "2026-12-22"))
        self.assertEqual(assets.strength.load_bonds(at, live=old)["IN"]["pct"], 7.22)


if __name__ == "__main__":
    unittest.main()
