"""Assets section (2026-12-13): the rules, the signal's on / off memory, the paid reading's limits and the one ping.
Fake prices, fake clock, fake Claude, fake hub. Never a network call, never a paid call.

    python3 -m unittest tests.test_assets      (from the skill folder)
"""
import json
import re
import sys
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace as NS
from unittest import mock
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from equity import assets, core  # noqa: E402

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
        self.assertIn("not available", r["reason"])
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


class View(unittest.TestCase):
    SRC = [{"url": "https://www.gold.org/goldhub/research/x", "title": "t"}, {"url": "https://blog.example.com/p", "title": "b"}]

    def test_only_returned_and_trusted_sources_survive(self):
        out = {"verdict": "agree", "summary": "Central banks keep buying.",
               "sources": [{"name": "WGC", "url": "https://www.gold.org/goldhub/research/x", "date": "2026-11-20"},
                           {"name": "Blog", "url": "https://blog.example.com/p", "date": ""},
                           {"name": "Made up", "url": "https://www.rbi.org.in/never-returned", "date": ""}]}
        v = assets.clean_view(out, self.SRC, assets.TRUSTED, T0)
        self.assertEqual([x["name"] for x in v["sources"]], ["WGC"])
        self.assertEqual(v["verdict"], "agree")

    def test_no_trusted_source_means_unclear_and_no_text(self):
        out = {"verdict": "agree", "summary": "Buy now.", "sources": [{"name": "Blog", "url": "https://blog.example.com/p"}]}
        v = assets.clean_view(out, self.SRC, assets.TRUSTED, T0)
        self.assertEqual((v["verdict"], v["summary"], v["sources"]), ("unclear", "", []))
        self.assertEqual(assets.clean_view("junk", [], assets.TRUSTED, T0)["verdict"], "unclear")

    def test_a_lookalike_host_is_not_trusted(self):
        self.assertTrue(assets.host_ok("https://research.gold.org/a", assets.TRUSTED))
        self.assertFalse(assets.host_ok("https://gold.org.evil.com/a", assets.TRUSTED))
        self.assertFalse(assets.host_ok("javascript:alert(1)", assets.TRUSTED))


class Cycle(unittest.TestCase):
    """run() end to end with fakes: GOLDBEES only (falling prices, so trend and dip are on)."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.sent, self.calls, self.spent = [], [], [0.0]
        self.prices = {"GOLDBEES.NS": series(100.0, drift=-0.4), "GC=F": series(3743.7), "SI=F": series(43.68)}
        cfg = {"assets": {"list": [{"symbol": "GOLDBEES", "yahoo": "GOLDBEES.NS", "name": "Gold", "kind": "gold"}]}}
        self.c = cfg
        self.p = [mock.patch.object(assets, "FILE", self.tmp / "assets.json"),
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
        syms = re.findall(r"symbol (\w+):", user)
        one = {"verdict": "agree", "summary": "Central banks keep buying gold.", "reasoning": "Buying > demand > support.",
               "drivers": [{"name": "Central-bank buying", "reading": "Strong.", "url": "https://www.gold.org/goldhub/x"},
                           {"name": "Made up", "reading": "No page.", "url": ""}],
               "news": [{"date": "2026-12-10", "headline": "Banks add gold", "url": "https://www.gold.org/goldhub/x"}],
               "sources": [{"name": "World Gold Council", "url": "https://www.gold.org/goldhub/x", "date": "2026-11-20"}]}
        ans = self.reply or json.dumps({"assets": [dict(one, symbol=x) for x in syms]})
        self.spent[0] += 0.05
        return core.claudekit.Reply(data=ans, usd=0.05, searches=2, sources=[{"url": "https://www.gold.org/goldhub/x", "title": "t"}])

    now = T0

    def run_(self, t, **k):
        self.now = t
        return assets.run(self.c, t, force=True, **k)

    def test_first_run_pings_nothing_but_reads_research_once(self):
        out = self.run_(T0)
        self.assertEqual(self.sent, [])
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(self.calls[0][0], "equity_assets")
        self.assertEqual(self.calls[0][2]["model"], "claude-haiku-5-5")
        self.assertTrue(out["items"]["GOLDBEES"]["signal"]["on"])
        pub = assets.public(self.c)["items"][0]
        self.assertEqual(pub["research"]["verdict"], "agree")
        self.assertEqual(pub["research"]["sources"][0]["name"], "World Gold Council")

    def test_one_ping_when_it_turns_on_none_while_it_stays_on_one_after_off_and_on(self):
        self.prices["GOLDBEES.NS"] = series(100.0, drift=0.0)         # flat: the rules are off at first
        self.prices["GOLDBEES.NS"] = series(200.0)
        self.run_(T0)
        self.assertEqual((self.sent, self.calls), ([], []))
        self.prices["GOLDBEES.NS"] = series(100.0, drift=-0.4)         # now on
        self.run_(T0 + timedelta(days=1))
        self.assertEqual(len(self.sent), 1)
        a, k = self.sent[0]
        self.assertEqual(a[2], "GOLDBEES · buy signal on")
        self.assertIn("Research agrees", a[3])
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

    def test_research_at_most_once_in_seven_days_per_asset(self):
        self.run_(T0)
        self.assertEqual(len(self.calls), 1)
        self.prices["GOLDBEES.NS"] = series(200.0)
        for d in (1, 2, 3, 4):
            self.run_(T0 + timedelta(days=d))                         # off now, signal gone
        self.prices["GOLDBEES.NS"] = series(100.0, drift=-0.4)
        self.run_(T0 + timedelta(days=5))                             # on again 5 days after the read: no second call
        self.assertEqual(len(self.calls), 1)
        self.run_(T0 + timedelta(days=9))
        self.assertEqual(len(self.calls), 1)                          # the same episode is not read again
        self.prices["GOLDBEES.NS"] = series(200.0)
        for d in (10, 11, 14):
            self.run_(T0 + timedelta(days=d))
        self.prices["GOLDBEES.NS"] = series(100.0, drift=-0.4)
        self.run_(T0 + timedelta(days=15))                            # new episode, 15 days after the last read
        self.assertEqual(len(self.calls), 2)

    def test_over_the_cap_the_signal_and_ping_still_come_with_the_skip_line(self):
        self.prices["GOLDBEES.NS"] = series(200.0)
        self.run_(T0)
        self.spent[0] = 1.99                                          # 1.99 + 0.08 passes US$2
        self.prices["GOLDBEES.NS"] = series(100.0, drift=-0.4)
        self.run_(T0 + timedelta(days=1))
        self.assertEqual(self.calls, [])
        self.assertEqual(len(self.sent), 1)
        self.assertIn("Research skipped: monthly cap.", self.sent[0][0][3])
        pub = assets.public(self.c)
        self.assertEqual(pub["items"][0]["research"]["skipped"], "monthly cap")
        self.assertTrue(pub["research_paused"])

    def test_untrusted_answer_shows_no_summary(self):
        self.reply = json.dumps({"assets": [{"symbol": "GOLDBEES", "verdict": "agree", "summary": "Buy.",
                                             "sources": [{"name": "x", "url": "https://blog.example.com/p"}]}]})
        self.run_(T0)
        r = assets.public(self.c)["items"][0]["research"]
        self.assertEqual((r["verdict"], r["summary"]), ("unclear", ""))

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
        self.assertIn("10-year bond yield is not available", pub["bond_note"])


if __name__ == "__main__":
    unittest.main()


class BatchResearch(unittest.TestCase):
    """2026-12-13: one call for every asset whose signal is on; trusted sites per kind; sourced claims only."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.calls, self.spent = [], [0.0]
        self.list = [{"symbol": "GOLDBEES", "yahoo": "G.NS", "name": "Gold", "kind": "gold"},
                     {"symbol": "SILVERBEES", "yahoo": "S.NS", "name": "Silver", "kind": "silver"},
                     {"symbol": "EMBASSY", "yahoo": "E.NS", "name": "Embassy REIT", "kind": "reit"}]
        self.p = [mock.patch.object(core.claudekit, "request", side_effect=self.fake),
                  mock.patch.object(core.claudekit, "spent", side_effect=lambda a, p=None: self.spent[0]),
                  mock.patch.object(core.claudekit, "caps", return_value={})]
        for p in self.p:
            p.start()
        self.s = assets.settings({"assets": {"list": self.list}})
        self.rule = {"state": "on", "brief": "18% under its 200-day average"}
        self.batch = [(a, {"rules": [self.rule], "price": 100.0, "chg_1y_pct": 5.0, "signal": {"since": "x"}}) for a in self.list]

    def tearDown(self):
        for p in self.p:
            p.stop()

    def fake(self, agent, call, system, user, schema=None, **kw):
        self.calls.append((system, user, kw))
        a = [{"symbol": "GOLDBEES", "verdict": "agree", "summary": "Rates are falling.", "reasoning": "a > b",
              "sources": [{"name": "WGC", "url": "https://www.gold.org/x"}]},
             {"symbol": "SILVERBEES", "verdict": "mixed", "summary": "Solar demand up.",
              "sources": [{"name": "Silver Institute", "url": "https://www.silverinstitute.org/y"},
                          {"name": "Embassy", "url": "https://www.embassyofficeparks.com/z"}]},
             {"symbol": "EMBASSY", "verdict": "agree", "summary": "Occupancy is high.",
              "sources": [{"name": "Embassy", "url": "https://www.embassyofficeparks.com/z"}]}]
        srcs = [{"url": u, "title": ""} for u in ("https://www.gold.org/x", "https://www.silverinstitute.org/y",
                                                    "https://www.embassyofficeparks.com/z")]
        return core.claudekit.Reply(data=json.dumps({"assets": a}), usd=0.1, searches=4, sources=srcs)

    def test_one_call_covers_every_asset_and_each_gets_a_view(self):
        reads = {}
        views = assets.research(self.batch, reads, T0, self.s)
        self.assertEqual(len(self.calls), 1)
        for sym in ("GOLDBEES", "SILVERBEES", "EMBASSY"):
            self.assertIn(f"symbol {sym}:", self.calls[0][1])
        self.assertEqual({k: v["verdict"] for k, v in views.items()},
                         {"GOLDBEES": "agree", "SILVERBEES": "mixed", "EMBASSY": "agree"})
        self.assertEqual(reads["GOLDBEES"]["episode"], "x")
        self.assertEqual(self.calls[0][2]["web_search"], 7)               # 3 + 2 per extra asset, at most 8

    def test_a_site_fits_only_its_own_kind(self):
        v = assets.research(self.batch, {}, T0, self.s)
        self.assertEqual([x["name"] for x in v["SILVERBEES"]["sources"]], ["Silver Institute"])   # a REIT site, not for silver
        self.assertEqual(v["EMBASSY"]["sources"][0]["name"], "Embassy")
        self.assertTrue(assets.host_ok("https://www.lbma.org.uk/a", assets.TRUSTED_BY_KIND["gold"]))
        self.assertFalse(assets.host_ok("https://www.silverinstitute.org/a", assets.TRUSTED_BY_KIND["reit"]))

    def test_the_search_is_limited_to_the_trusted_sites_and_asks_for_fundamentals(self):
        assets.research(self.batch, {}, T0, self.s)
        system, _user, kw = self.calls[0]
        self.assertIn("gold.org", kw["allowed_domains"])
        self.assertIn("embassyofficeparks.com", kw["allowed_domains"])
        for w in ("real interest rates", "central-bank buying", "solar", "occupancy", "chain of reasoning", "latest news"):
            self.assertIn(w, system)

    def test_claims_without_a_trusted_returned_page_are_dropped(self):
        src = [{"url": "https://www.gold.org/x", "title": ""}]
        out = {"verdict": "agree", "summary": "Buy.", "reasoning": "r", "sources": [{"url": "https://www.gold.org/x"}],
               "drivers": [{"name": "A", "reading": "ok", "url": "https://www.gold.org/x"},
                           {"name": "B", "reading": "no page", "url": ""},
                           {"name": "C", "reading": "blog", "url": "https://blog.example.com/p"}],
               "news": [{"date": "2026-12-01", "headline": "H", "url": "https://www.rbi.org.in/never-returned"}]}
        v = assets.clean_view(out, src, assets.TRUSTED_BY_KIND["gold"], T0)
        self.assertEqual([d["name"] for d in v["drivers"]], ["A"])
        self.assertEqual(v["news"], [])

    def test_the_cap_check_counts_every_asset_and_skips_all_together(self):
        self.spent[0] = 1.9                                              # one read fits (0.08), a batch of 3 (0.16) does not
        reads = {}
        self.assertTrue(assets.cap_left(self.s, 1)[0])
        views = assets.research(self.batch, reads, T0, self.s)
        self.assertEqual(self.calls, [])
        self.assertTrue(all(v["skipped"] == "monthly cap" for v in views.values()))
