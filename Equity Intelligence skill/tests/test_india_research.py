"""design note: "Indian news don't even come in that... for Indian companies, I'm not even getting notifications"
and "take info from equity research reports and news as soon as they become available from reputed brands".
Covers: India feeds (title query, name / exclude / context checks, low-grade sources dropped), the junk filter not
dropping Indian event headlines, same_story keeping a broker target hike apart from another note by the same broker,
pings deferred by the per-cycle budget going out next cycle (they used to be lost), late-listed items, the research
scan (candidates, checks against the headline, dedupe, the 10% / rating-change ping), research fed to update_theses,
and the per-stock `view` block. Network, Claude, the hub and the ledger are fakes.

    .venv\\Scripts\\python -I -m unittest discover -s tests -t tests
"""
import json
import shutil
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
from equity import core  # noqa: E402
FIX = Path(__file__).resolve().parent / "fixtures"     # made-up settings, never the owner's config.json
core.CONFIG = FIX / "config.json"

notes = core.notes
agentlive = core.agentlive
notes.FILE = Path(tempfile.mkdtemp(prefix="equity-notes-")) / "notes.json"    # never the owner's real store
NOW = datetime(2026, 11, 25, 11, 30, tzinfo=ZoneInfo("Asia/Kolkata"))           # NSE open
REAL = core.cfg()                                                               # the real config (aliases etc.)
IND = REAL["markets"]["india"]
STOCK = {s["symbol"]: s for s in IND["stocks"]}
CFG = {"move_alert_pct": 8, "move_skip_after_news_hours": 6, "max_alerts_per_stock_per_day": 3,
       "notify_within_hours": 3, "max_live_pings_per_cycle": 3, "fast_model": "haiku", "model": "opus",
       "judge_every_min": 30, "news_per_stock": 25, "late_listing_hours": 12, "research_ping_pct": 10,
       "research_notify_hours": 12, "thesis_every_hours": 20,
       # the ping rules of 2026-11-20 to 12-02, which a design rule turned off by default; config brings them back
       "live_news_pings": "big", "research_pings": True, "move_pings": True, "digests": False}


def item(nid, title, sym="ITC", hours_ago=0.3, source="The Economic Times", company=None):
    return {"id": nid, "symbol": sym, "company": company or STOCK.get(sym, {}).get("name", sym),
            "at": (NOW - timedelta(hours=hours_ago)).isoformat(), "source": source, "title": title,
            "url": f"https://news/{nid}"}


class Feeds(unittest.TestCase):
    def test_names_and_lookalikes(self):
        mm, itc, ntpc = STOCK["M&M"], STOCK["ITC"], STOCK["NTPC"]
        self.assertTrue(core.mentions(mm, "M&M Q2 results: net profit jumps 20%, SUV volumes strong"))
        self.assertTrue(core.mentions(mm, "Mahindra & Mahindra shares rise after tractor sales beat"))
        self.assertFalse(core.mentions(mm, "Tech Mahindra sets Nov 30 record date for 1:1 bonus shares"))
        self.assertFalse(core.mentions(mm, "Kotak Mahindra Bank shares rally 3%"))
        self.assertFalse(core.mentions(mm, "Mahindra Finance Denies Report On Gold Loan Acquisition Plans"))
        self.assertFalse(core.mentions(mm, "M&M’s Newest Flavor Was Just Spotted"))
        self.assertTrue(core.mentions(itc, "ITC shares jump 4% after cigarette price hike"))
        self.assertFalse(core.mentions(itc, "ITC Hotels unveils MS Dhoni Tribute Room at ITC Grand Chola"))
        self.assertFalse(core.mentions(itc, "GST ITC Deadline for FY 2025-26: Why Early GSTR-9 Filing Can Cost You"))
        self.assertFalse(core.mentions(itc, "ITC Michigan Files Construction Plan for Oneida-Sabine Lake Project"))
        self.assertTrue(core.mentions(ntpc, "NTPC Q2 profit rises 8% on higher power generation"))
        self.assertFalse(core.mentions(ntpc, "RRB NTPC UG CBTST Admit Card 2026 Out, Download Hall Ticket"))
        self.assertFalse(core.mentions(ntpc, "Nvidia stock skyrockets 30% after Jensen Huang becomes CEO again"))

    WRONG = [("M&M", "M&M Beef and Steak Opens Storefront in Omaha"),              # his page, 22 Dec 2026
             ("M&M", "2026 Generation Next winner Gregory Krikorian (M&M Food Market)"),
             ("VBL", 'VBL (@vblgoldfix): "Gold and Silver: Coiled for a Christmas Breakout"'),
             ("NTPC", "RRB Chandigarh NTPC (G) Result 2026 Released")]
    TRUE = [("M&M", "Mahindra & Mahindra rises Monday, outperforms competitors"),
            ("M&M", "Mahindra & Mahindra receives Rs 1349.95 crore LNTP from Ministry of Defence for Navy IADS project"),
            ("M&M", "M&M to hike SUV prices from January"),
            ("ITC", "ITC Poised to Benefit from Thailand\u2019s Pet Food Export Boom as Maybank Lifts Target Price"),
            ("ITC", "Cigarette Sold Above MRP: Aligarh Consumer Commission Holds ITC Liable For Retailer's Unfair Trade..."),
            ("ITC", "Godfrey, VST Industries, ITC \u2014 Tobacco Stocks Tumble On Fear Of Possible GST Hike On Cigarettes"),
            ("HDFCBANK", "HDFC Bank Names Former World Bank CFO Anshula Kant, Two Others As Directors"),
            ("HDFCBANK", "HDFC Bank Reviews Senior Management, Branch Network And Work Culture"),
            ("NTPC", "Ge Power wins Rs 32.75 crore order from NTPC and Hindustan Zinc"),
            ("NTPC", "NTPC cuts SOx emissions 22%, boosts renewable energy use in FY26"),
            ("VBL", "Dairibord-Varun Beverages deal collapses"),
            ("VBL", "PNB Housing, Varun Beverages Set For Market Debut"),
            ("MAPLELEAF", "Maple Leaf Hotels receives tax demand order of Rs. 28,93,350"),
            ("MAPLELEAF", "Maple Leaf Signs McLeodganj and Madurai Hotels")]

    def test_other_companies_and_no_real_story_lost(self):
        st = {**STOCK, "MAPLELEAF": {**STOCK["MAPLELEAF"], "aliases": ["Maple Leaf"]}}
        for sym, title in self.WRONG:
            self.assertFalse(core.mentions(st[sym], title), title)
        for sym, title in self.TRUE:
            self.assertTrue(core.mentions(st[sym], title), title)
        self.assertFalse(core.mentions(st["MAPLELEAF"], "How to prune a maple leaf tree in winter"))

    def test_stored_wrong_rows_are_hidden(self):
        row = lambda i, t: {"id": i, "title": t, "source": "x", "url": "", "at": "2026-12-22T07:00:00+05:30"}  # noqa: E731
        stocks = [{"symbol": "M&M", "news": [row("a", self.WRONG[0][1]), row("b", self.TRUE[0][1])]}]
        us = [{"symbol": "META", "news": [row("c", "Zuckerberg opens a school")]}]
        state = {"markets": {"india": {"stocks": stocks}, "us": {"stocks": us}}}
        with mock.patch.object(core, "cfg", return_value={**CFG, "markets": REAL["markets"]}), \
                mock.patch.object(core, "load", side_effect=lambda p, d: state if p == core.STATE else d):
            m = core.public_state()["markets"]
        ids = lambda k, sym: [n["id"] for s in m[k]["stocks"] if s["symbol"] == sym for n in s["news"]]  # noqa: E731
        self.assertEqual(ids("india", "M&M"), ["b"])
        self.assertEqual(ids("us", "META"), ["c"])               # the US has no name-in-title rule

    def test_stock_feed_queries_filters_and_dedupes(self):
        calls = []

        def fake_rss(q, params, limit=40, suffix=True):
            calls.append((q, suffix))
            if suffix:
                return [item("a1", "Nvidia stock skyrockets 30% after Jensen Huang becomes CEO again", "NTPC", 1, "Livemint"),
                        item("a2", "NTPC Q2 profit rises 8% on higher power generation", "NTPC", 2, "Business Standard")]
            if "when:2d" in q:
                return [item("b1", "NTPC Q2 profit rises 8% on higher power generation", "NTPC", 1.5, "Moneycontrol.com"),
                        item("b2", "NTPC Green Energy Share Price: price action and valuation", "NTPC", 3, "Univest"),
                        item("b3", "NTPC bags 1,000 MW coal plant order approval", "NTPC", 4, "The Economic Times")]
            return [item("c1", "Jefferies raises NTPC target to ₹450, keeps Buy", "NTPC", 0.5, "The Economic Times")]
        with mock.patch.object(core, "rss", side_effect=fake_rss), mock.patch.object(core, "cfg", return_value=CFG):
            plain = core.stock_feed(STOCK["NTPC"], IND, research=False)
            withr = core.stock_feed(STOCK["NTPC"], IND, research=True)
        self.assertEqual([n["id"] for n in plain], ["b1", "b3"])        # Nvidia story, Univest and the 2nd outlet gone
        self.assertIn('intitle:"NTPC"', calls[1][0])
        self.assertEqual(len(calls), 5)                                  # base + title, then base + title + research
        self.assertIn("downgrade", calls[4][0])
        self.assertEqual(withr[0]["id"], "c1")
        self.assertTrue(withr[0]["research_q"])

    def test_us_market_feed_unchanged(self):
        us = REAL["markets"]["us"]
        with mock.patch.object(core, "rss", return_value=[item("u1", "Zuckerberg says Meta AI hits 1bn users", "META")]) as r, \
                mock.patch.object(core, "cfg", return_value=CFG):
            out = core.stock_feed(us["stocks"][3], us, research=False)
        self.assertEqual(r.call_count, 1)                                # no title query for the US
        self.assertEqual([n["id"] for n in out], ["u1"])                 # no name-in-title rule for the US


class JunkAndTwins(unittest.TestCase):
    def test_indian_event_headlines_are_not_junk(self):
        self.assertFalse(core.junk("Varun Beverages stock in focus after Q3 results; profit up 14%"))
        self.assertFalse(core.junk("HDFC Bank shares in focus as RBI imposes penalty"))
        self.assertTrue(core.junk("HDFC Bank Share Price Live Updates: HDFC Bank Stock Price History"))
        self.assertTrue(core.junk("Varun Beverages Ltd Sees Sharp Open Interest Surge Amid Rising Market Activity"))
        self.assertTrue(core.junk("Top gainers today: Nvidia"))

    def test_target_hike_is_not_the_other_jefferies_note(self):
        nm = core.name_words("HDFCBANK", "HDFC Bank")
        self.assertFalse(core.same_story("HDFC Bank, ICICI, Kotak, Axis Bank, IIB, SBI, PNB: Jefferies ups targets; here's why",
                                         "HDFC Bank, Kotak, Axis need faster retail deposit growth for share re-rating: Jefferies", nm))
        self.assertFalse(core.same_story("Bank Nifty jumps nearly 1,300 pts as HDFC Bank, ICICI Bank rally over 3% each",
                                         "Big 5! ICICI Bank, HDFC Bank, RIL, Airtel, SBI drive 45% of Nifty rally", nm))
        self.assertTrue(core.same_story("Maple Leaf Hotels signs agreement for 96-room hotel in Pune",
                                        "Maple Leaf Hotels signs 96-room hotel agreement in Pune's Hinjewadi",
                                        core.name_words("MAPLELEAF", "Maple Leaf Hotels")))

    def test_late_listing_is_still_fresh(self):
        it = item("x", "t", hours_ago=5)
        self.assertTrue(core.fresh_enough(it, {"seen": (NOW - timedelta(minutes=10)).isoformat()}, NOW, 3))
        self.assertFalse(core.fresh_enough(it, {"seen": (NOW - timedelta(hours=2)).isoformat()}, NOW, 3))
        self.assertFalse(core.fresh_enough(item("y", "t", hours_ago=20), {"seen": NOW.isoformat()}, NOW, 3))
        self.assertTrue(core.fresh_enough(item("z", "t", hours_ago=1), {}, NOW, 3))


class Base(unittest.TestCase):
    def setUp(self):
        notes.FILE.write_text(json.dumps({"notes": {}, "mutes": {}, "snoozes": {}}), encoding="utf-8")
        self.tmp = Path(tempfile.mkdtemp())
        self.sent, self.lines, self.asks = [], [], []
        self.p = [mock.patch.object(core, "FLAGS", agentlive.Flags(self.tmp / "owner_flags.json")),
                  mock.patch.object(core, "STATE", self.tmp / "state.json"),
                  mock.patch.object(core, "JUDGED", self.tmp / "judged.json"),
                  mock.patch.object(core, "THESES", self.tmp / "theses.json"),
                  mock.patch.object(core, "DIGESTS", self.tmp / "digests.json"),
                  mock.patch.object(core, "READS", self.tmp / "research_reads.json"),
                  mock.patch.object(core, "cfg", return_value=CFG),
                  mock.patch.object(core, "notify", side_effect=lambda *a, **k: self.sent.append((a, k)) or {"ok": True}),
                  mock.patch.object(agentlive.ledger, "record", side_effect=lambda *a, **k: self.lines.append((a, k))),
                  mock.patch.object(core.ledger, "record", side_effect=lambda *a, **k: self.lines.append((a, k))),
                  mock.patch.object(core, "now", return_value=NOW)]
        for p in self.p:
            p.start()
        core._ALERTED.clear()
        core.save(core.THESES, {"stocks": {s: {"original": {"status": "draft", "holds": [{"text": "h"}], "shaky": [{"text": "s"}],
                                                            "why_own": ["w"], "written": "2026-11-19"},
                                               "research": [], "revisions": []} for s in ("ITC", "HDFCBANK", "MAPLELEAF", "MSFT")}})

    def tearDown(self):
        for p in self.p:
            p.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def fake_ask(self, by_id):
        def f(sys_, user, schema, **k):
            self.asks.append((sys_, user))
            ids = [ln.split("id=")[1].split(" ")[0] for ln in user.splitlines() if ln.startswith("- id=")]
            return {"items": [dict(by_id[i], id=i) for i in ids if i in by_id]}
        return f


RS = {"about_this_stock": True, "broker": "Jefferies", "kind": "target_cut", "rating": "Hold", "prev_rating": "",
      "target": 360, "prev_target": 420, "view": "Cuts target on slower cigarette volumes."}


class Research(Base):
    def test_target_cut_recorded_and_ping_worthy(self):
        it = item("r1", "Jefferies cuts ITC target to ₹360 from ₹420, keeps Hold")
        with mock.patch.object(core, "ask", side_effect=self.fake_ask({"r1": RS})):
            new = core.research_scan("india", IND, [it], NOW)
        self.assertEqual(len(new), 1)
        r = new[0]
        self.assertTrue(r["ping"])
        self.assertEqual((r["kind"], r["target"], r["prev_target"], r["rating"]), ("target_cut", 360.0, 420.0, "Hold"))
        self.assertEqual(r["added"], NOW.isoformat(timespec="seconds"))
        self.assertEqual(core.research_title(r, "ITC"), "Jefferies cuts ITC target to ₹360 (from ₹420), keeps Hold")
        th = core.load(core.THESES, {})
        rs = th["stocks"]["ITC"]["research"]
        self.assertEqual(len(rs), 1)
        for k in ("broker", "rating", "target", "currency", "date", "view", "source", "url", "added", "kind"):
            self.assertIn(k, rs[0])
        self.assertEqual(rs[0]["date"], it["at"][:10])
        # the same action from a second outlet is not added again, and the first headline is never re-asked
        it2 = item("r2", "Jefferies cuts ITC target price to ₹360 from ₹420; keeps Hold rating", source="Livemint")
        with mock.patch.object(core, "ask", side_effect=self.fake_ask({"r2": RS})):
            self.assertEqual(core.research_scan("india", IND, [it, it2], NOW), [])
        self.assertEqual(len(core.load(core.THESES, {})["stocks"]["ITC"]["research"]), 1)

    def test_numbers_not_in_the_headline_are_never_kept(self):
        it = item("r1", "Jefferies cuts ITC target, keeps Hold")
        with mock.patch.object(core, "ask", side_effect=self.fake_ask({"r1": dict(RS, target=999, prev_target=420)})):
            r, = core.research_scan("india", IND, [it], NOW)
        self.assertIsNone(r["target"])
        self.assertIsNone(r["prev_target"])
        self.assertFalse(r["ping"])                                     # no numbers, not a rating change: page only

    def test_only_reputed_outlets_and_named_brokers_reach_claude(self):
        its = [item("n1", "ITC stock: Religare revises target to INR 408, keeps Buy view", source="ad-hoc-news.de"),
               item("n2", "ITC shares rise 2% on cigarette price hike"),
               item("n3", "Someone cuts ITC target to ₹380", source="Reuters")]
        with mock.patch.object(core, "ask", side_effect=AssertionError("no call")):
            self.assertEqual(core.research_scan("india", IND, its, NOW), [])

    def test_minor_broker_or_small_change_is_page_only(self):
        its = [item("m1", "Religare raises ITC target to ₹408 from ₹400, keeps Buy", source="Business Standard"),
               item("m2", "Jefferies raises ITC target to ₹430 from ₹420, keeps Buy", source="Moneycontrol.com")]
        answers = {"m1": dict(RS, broker="Religare", kind="target_raise", rating="Buy", target=408, prev_target=400),
                   "m2": dict(RS, kind="target_raise", rating="Buy", target=430, prev_target=420)}
        with mock.patch.object(core, "ask", side_effect=self.fake_ask(answers)):
            new = core.research_scan("india", IND, its, NOW)
        self.assertEqual(sorted((r["broker"], r["ping"]) for r in new), [("Jefferies", False), ("Religare", False)])

    def test_upgrade_pings_and_prev_target_from_our_own_record(self):
        th = core.load(core.THESES, {})
        th["stocks"]["HDFCBANK"]["research"] = [{"broker": "Jefferies", "rating": "Hold", "target": 900.0,
                                                 "currency": "INR", "date": "2026-10-19", "view": "v", "source": "Mint",
                                                 "url": "u"}]
        core.save(core.THESES, th)
        it = item("u1", "Jefferies upgrades HDFC Bank to Buy, target ₹1,050", "HDFCBANK", source="CNBC TV18")
        ans = {"u1": dict(RS, kind="upgrade", rating="Buy", prev_rating="", target=1050, prev_target=None)}
        with mock.patch.object(core, "ask", side_effect=self.fake_ask(ans)):
            r, = core.research_scan("india", IND, [it], NOW)
        self.assertTrue(r["ping"])
        self.assertEqual((r["prev_target"], r["prev_from"]), (900.0, "earlier note 2026-10-19"))
        self.assertEqual(core.research_title(r, "HDFC Bank"), "Jefferies upgrades HDFC Bank to Buy, target ₹1,050")


class Pings(Base):
    def refresh_with(self, per_market):
        def snap(key, mk, prev):
            its, vs = per_market.get(key, ([], {}))
            return {"name": key, "currency": mk.get("currency"), "stocks": [], "benchmark": {"last": 1}, "_items": its,
                    "_verdicts": vs, "_judged_now": True, "highlights": {"at": NOW.isoformat()}, "open": True}
        conf = dict(CFG, assets={"enabled": False}, markets={"us": {"name": "US", "currency": "USD", "tz": "America/New_York", "report": "18:30",
                                         "rss": "", "stocks": [{"symbol": "MSFT", "name": "Microsoft"}]},
                                  "india": dict(IND, report="18:30")})
        with mock.patch.object(core, "cfg", return_value=conf), mock.patch.object(core, "market_snapshot", side_effect=snap):
            return core.refresh(live_pings=True, briefs=False)

    def big(self, why="w"):
        return {"material": True, "big": True, "impact": "positive", "why": why, "repeat": False,
                "summary": "line one\nline two", "seen": NOW.isoformat()}

    def test_india_big_news_over_the_cycle_budget_goes_out_next_cycle(self):
        heads = ["Microsoft wins $10bn Pentagon cloud contract", "Microsoft CFO Amy Hood to retire in March",
                 "EU fines Microsoft $2bn over Teams bundling"]
        us = [item(f"u{k}", h, "MSFT", company="Microsoft") for k, h in enumerate(heads)]
        uv = {i["id"]: self.big() for i in us}
        ind = [item("i1", "ITC Q2 profit jumps 25%, beats estimates; FMCG margins expand")]
        iv = {"i1": self.big()}
        out = self.refresh_with({"us": (us, uv), "india": (ind, iv)})
        self.assertEqual(len(self.sent), 3)
        self.assertNotIn("i1", out["notified"])                         # deferred, not lost
        out = self.refresh_with({"us": (us, uv), "india": (ind, iv)})
        self.assertEqual([a[0] for a, k in self.sent[3:]], ["news:i1"])
        self.assertIn("i1", out["notified"])

    def test_research_ping_counts_toward_the_daily_cap(self):
        it = item("r1", "Jefferies cuts ITC target to ₹360 from ₹420, keeps Hold")
        with mock.patch.object(core, "ask", side_effect=self.fake_ask({"r1": RS})):
            out = self.refresh_with({"india": ([it], {})})
        self.assertEqual(len(self.sent), 1)
        a, k = self.sent[0]
        self.assertEqual(a[2], "Jefferies cuts ITC target to ₹360 (from ₹420), keeps Hold")
        self.assertIn("Decision support, not advice", a[3])
        self.assertEqual(out["day_alerts"]["2026-11-25"]["ITC"], [a[2]])
        p = next(p for p in out["pings"] if p.get("research"))
        self.assertEqual((p["kind"], p["broker"], p["impact"]), ("target_cut", "Jefferies", "negative"))

    def test_research_ping_obeys_a_mute(self):
        it = item("r1", "Jefferies cuts ITC target to ₹360 from ₹420, keeps Hold")
        with mock.patch.object(core.notes, "get", side_effect=lambda r: "ignore" if r == "stock:ITC" else None), \
                mock.patch.object(core, "ask", side_effect=self.fake_ask({"r1": RS})):
            self.refresh_with({"india": ([it], {})})
        self.assertEqual(self.sent, [])


class Theses(Base):
    def test_new_research_reaches_update_theses(self):
        th = core.load(core.THESES, {})
        th["stocks"]["ITC"]["research"] = [{"broker": "Jefferies", "rating": "Hold", "target": 380.0, "currency": "INR",
                                            "date": "2026-11-25", "view": "Cuts target on slower cigarette volumes.",
                                            "source": "The Economic Times", "url": "https://news/r1",
                                            "added": NOW.isoformat(), "kind": "target_cut", "prev_target": 420.0,
                                            "by": "agent"}]
        core.save(core.THESES, th)
        out = {"items": [{"symbol": "ITC", "changed": True, "note": "Jefferies cut its target.", "research": [],
                          "add_holds": [], "remove": [],
                          "add_shaky": [{"text": "Jefferies cut its target to Rs 380 on slower cigarette volumes.",
                                         "source": "The Economic Times", "url": "https://news/r1", "date": "2026-11-25"}]}]}
        with mock.patch.object(core, "ask", side_effect=lambda s, u, *a, **k: self.asks.append(u) or out):
            core.update_theses("india", IND, {}, [], {}, NOW + timedelta(hours=8))
        self.assertIn("new_broker_research", self.asks[0])
        self.assertIn("Jefferies target cut", self.asks[0])
        rev = core.load(core.THESES, {})["stocks"]["ITC"]["revisions"][-1]
        self.assertEqual(rev["shaky"][-1]["url"], "https://news/r1")     # sourced, link kept
        with mock.patch.object(core, "ask", side_effect=AssertionError("fed once")):
            core.update_theses("india", IND, {}, [], {}, NOW + timedelta(hours=30))

    def test_the_model_is_told_ratings_and_targets_are_never_thesis_points(self):
        """2026-11-28 retest: broker ratings became thesis points. They belong only under research."""
        th = core.load(core.THESES, {})
        th["stocks"]["ITC"]["research"] = [{"broker": "Jefferies", "rating": "Hold", "target": 380.0, "currency": "INR",
                                            "date": "2026-11-25", "view": "v", "source": "Mint", "url": "https://news/r1",
                                            "added": NOW.isoformat(), "kind": "target_cut", "prev_target": 420.0,
                                            "by": "agent"}]
        core.save(core.THESES, th)
        got = []
        with mock.patch.object(core, "ask", side_effect=lambda s, u, *a, **k: got.append((s, u))):
            core.update_theses("india", IND, {}, [], {}, NOW + timedelta(hours=8))
        (system, user), = got
        self.assertIn("is never a holds or shaky point", system)
        self.assertNotIn("evidence for holds", user)         # the research lines no longer invite it
        self.assertIn("never a holds or shaky point", user)

    def test_links_go_in_as_labels_and_come_back_as_urls(self):
        """A design rule (2026-11-28): long URLs cost tokens both ways; the model sees u1, u2... and copies the label."""
        it = item("b1", "ITC CEO steps down", "ITC")
        out = {"items": [{"symbol": "ITC", "changed": True, "note": "CEO exit.", "research": [],
                          "add_holds": [], "remove": [],
                          "add_shaky": [{"text": "CEO left.", "source": "Mint", "url": "u1", "date": "2026-11-25"},
                                        {"text": "made up", "source": "x", "url": "u99", "date": "2026-11-25"}]}]}
        with mock.patch.object(core, "ask", side_effect=lambda s, u, *a, **k: self.asks.append(u) or out):
            core.update_theses("india", IND, {}, [it], {"b1": {"material": True, "big": True, "why": "CEO"}}, NOW)
        self.assertNotIn(it["url"], self.asks[0])
        rev = core.load(core.THESES, {})["stocks"]["ITC"]["revisions"][-1]
        self.assertEqual([p["url"] for p in rev["shaky"][-2:]], [it["url"], None])   # unknown label: no link

    def test_one_call_per_stock_and_a_failed_one_is_retried_alone(self):
        """2026-11-28: one call for all stocks was cut at max_tokens and the whole paid answer thrown away."""
        its = [item("t1", "ITC Q2 profit jumps 25%", "ITC"),
               item("t2", "HDFC Bank Q2 net profit falls 8%", "HDFCBANK")]
        vs = {i["id"]: {"material": True, "why": "results"} for i in its}
        th = core.load(core.THESES, {})
        for sym in ("ITC", "HDFCBANK"):
            th["stocks"][sym]["research"] = [{"broker": "Jefferies", "rating": "Hold", "target": 1.0, "currency": "INR",
                                              "date": "2026-11-25", "view": f"view {sym}", "source": "Mint",
                                              "url": f"https://news/{sym}", "added": (NOW - timedelta(hours=1)).isoformat(),
                                              "kind": "target_cut", "prev_target": 2.0, "by": "agent"}]
        core.save(core.THESES, th)

        def fake(failing):
            def f(sys_, user, schema, **k):
                self.asks.append(user)
                sym = user.split('<stock symbol="')[1].split('"')[0]
                if sym in failing:
                    return None                                          # cut or refused: claudekit gives None
                pt = {"text": f"new point {sym}", "source": "Mint", "url": "", "date": "2026-11-25"}
                return {"items": [{"symbol": sym, "changed": True, "note": "n", "add_holds": [pt], "add_shaky": [],
                                   "remove": [], "research": []}]}
            return f

        with mock.patch.object(core, "ask", side_effect=fake({"HDFCBANK"})):
            core.update_theses("india", IND, {}, its, vs, NOW)
        self.assertEqual([u.count("<stock symbol=") for u in self.asks], [1, 1])
        th = core.load(core.THESES, {})
        self.assertEqual(th["stocks"]["ITC"]["revisions"][-1]["holds"][-1]["text"], "new point ITC")
        self.assertEqual(th["stocks"]["HDFCBANK"]["revisions"], [])
        self.assertEqual(th["_agent"]["seen"], ["t1"])                   # the failed stock's news is not used up
        self.asks.clear()
        with mock.patch.object(core, "ask", side_effect=fake(set())):
            core.update_theses("india", IND, {}, its, vs, NOW + timedelta(hours=21))
        self.assertEqual(len(self.asks), 1)                              # only the failed stock is asked again
        self.assertIn('<stock symbol="HDFCBANK">', self.asks[0])
        self.assertIn("view HDFCBANK", self.asks[0])                     # its broker research is fed again too
        self.assertEqual(len(core.load(core.THESES, {})["stocks"]["HDFCBANK"]["revisions"]), 1)
        with mock.patch.object(core, "ask", side_effect=AssertionError("all fed once")):
            core.update_theses("india", IND, {}, its, vs, NOW + timedelta(hours=42))


    def test_ordinary_news_waits_for_the_weekly_rollup_big_news_goes_now(self):
        """A design rule (2026-11-28, cost): only big news or new research calls a stock the same evening."""
        its = [item("w1", "ITC launches new biscuit range", "ITC"),
               item("w2", "HDFC Bank CEO resigns with immediate effect", "HDFCBANK")]
        vs = {"w1": {"material": True, "big": False, "why": "new product"},
              "w2": {"material": True, "big": True, "why": "CEO exit"}}
        out = lambda sym: {"items": [{"symbol": sym, "changed": False, "note": "", "holds": [], "shaky": [],  # noqa: E731
                                      "research": []}]}
        with mock.patch.object(core, "ask", side_effect=lambda s, u, *a, **k: self.asks.append(u) or
                               out(u.split('<stock symbol="')[1].split('"')[0])):
            core.update_theses("india", IND, {}, its, vs, NOW)
            self.assertEqual(len(self.asks), 1)
            self.assertIn('<stock symbol="HDFCBANK">', self.asks[0])         # big: asked now
            core.update_theses("india", IND, {}, [], {}, NOW + timedelta(days=2))
            self.assertEqual(len(self.asks), 1)                              # ordinary: still waiting
            core.update_theses("india", IND, {}, [], {}, NOW + timedelta(days=8))
        self.assertEqual(len(self.asks), 2)
        self.assertIn("ITC launches new biscuit range", self.asks[1])        # rolled up after 7 days
        self.assertEqual(core.load(core.THESES, {})["_agent"]["pending"], {})


class KeptPoints(Base):
    """2026-11-28 Sonnet test: the model returned whole lists, so every point it left out was deleted. Now the code
    keeps the points; the model can only add, or remove one by naming the headline that overturns it."""

    OLD = {"text": "OpenAI is 11% of revenue.", "source": "24/7 Wall St.", "url": "https://old/a", "date": "2026-11-02"}

    def start(self, holds=(), shaky=()):
        th = core.load(core.THESES, {})
        th["stocks"]["ITC"]["original"].update(holds=list(holds), shaky=list(shaky))
        core.save(core.THESES, th)

    def run_with(self, add_holds=(), add_shaky=(), remove=()):
        """One big headline (its link is the only new one) and a model answer; returns the ITC record."""
        it = item("k1", "ITC CEO steps down", "ITC", source="Mint")
        out = {"items": [{"symbol": "ITC", "changed": True, "note": "n", "research": [],
                          "add_holds": list(add_holds), "add_shaky": list(add_shaky), "remove": list(remove)}]}

        def fake(sys_, user, schema, **k):
            self.asks.append(user)
            line = next(ln for ln in user.splitlines() if ln.startswith("- news_id=k1"))
            lab = line.split(" | ")[4]                                       # the headline's own label
            for r in out["items"][0]["remove"] + out["items"][0]["add_holds"] + out["items"][0]["add_shaky"]:
                if r.get("url") == "NEWS":
                    r["url"] = lab
            return out
        with mock.patch.object(core, "ask", side_effect=fake):
            core.update_theses("india", IND, {}, [it], {"k1": {"material": True, "big": True, "why": "CEO"}}, NOW)
        return core.load(core.THESES, {})["stocks"]["ITC"]

    def pt(self, text, url="NEWS", **k):
        return {"text": text, "source": k.get("source", "Mint"), "url": url, "date": k.get("date", "2026-11-25")}

    def test_old_points_stay_word_for_word_when_a_point_is_added(self):
        self.start(holds=[self.OLD], shaky=[{**self.OLD, "text": "Margins are slipping."}])
        rev = self.run_with(add_shaky=[self.pt("The CEO is leaving.")])["revisions"][-1]
        self.assertEqual(rev["holds"], [self.OLD])
        self.assertEqual([p["text"] for p in rev["shaky"]], ["Margins are slipping.", "The CEO is leaving."])
        self.assertEqual(rev["shaky"][0], {**self.OLD, "text": "Margins are slipping."})
        self.assertIn('"id": "h1"', self.asks[0])
        self.assertIn('"id": "s1"', self.asks[0])

    def test_a_point_goes_only_when_a_new_headline_is_named(self):
        two = [self.OLD, {**self.OLD, "text": "Windows sales fell 22%."}]
        self.start(shaky=two)
        T = self.run_with(remove=[{"point": "s1", "url": "NEWS", "why": "the CEO exit ends it"},
                                  {"point": "s2", "url": "u1", "why": "its own old link"},
                                  {"point": "s2", "url": "u99", "why": "made-up label"},
                                  {"point": "s9", "url": "NEWS", "why": "no such point"}])
        rev = T["revisions"][-1]
        self.assertEqual([p["text"] for p in rev["shaky"]], ["Windows sales fell 22%."])
        self.assertEqual(rev["removed"], [{"side": "shaky", "text": self.OLD["text"], "why": "the CEO exit ends it",
                                           "url": "https://news/k1"}])

    def test_nothing_accepted_means_no_new_version(self):
        self.start(shaky=[self.OLD])
        T = self.run_with(remove=[{"point": "s1", "url": "u1", "why": "no new headline"}],
                          add_shaky=[self.pt(self.OLD["text"])])           # a repeat of what is there
        self.assertEqual(T["revisions"], [])

    def test_a_new_points_source_and_date_come_from_its_headline(self):
        self.start()
        rev = self.run_with(add_holds=[self.pt("The CEO is leaving.", source="Dataconomy", date="2026-11-01")])
        got = rev["revisions"][-1]["holds"][0]
        self.assertEqual((got["source"], got["date"], got["url"]), ("Mint", "2026-11-25", "https://news/k1"))

    def test_age_alone_never_removes_a_point(self):
        """THESIS_MAX is only what the model is asked to aim for: an old point still goes only if news overturns it."""
        old = [{**self.OLD, "text": f"point {n}", "date": f"2026-10-{n + 10}"} for n in range(core.THESIS_MAX)]
        self.start(holds=old)
        rev = self.run_with(add_holds=[self.pt("The newest point.")])["revisions"][-1]
        self.assertEqual([p["text"] for p in rev["holds"]], [p["text"] for p in old] + ["The newest point."])
        self.assertEqual(rev["removed"], [])


class View(unittest.TestCase):
    T = {"original": {"holds": [{"text": "a"}, {"text": "b"}], "shaky": [{"text": "c"}], "written": "2026-11-19"},
         "revisions": [], "research": []}
    TH = {"holds": [{"text": "a"}, {"text": "b"}], "shaky": [{"text": "c"}], "why_own": ["x"], "updated": "2026-11-19",
          "expected_return": {"basis": "Average analyst target price vs current price", "target": 964.27,
                              "source": "Trendlyne", "date": "2026-11-19", "url": "https://t"}}

    def v(self, T=None, th=None, pos=None, price=800.0, pings=None):
        return core.position_view(T or self.T, th or self.TH, pos, price, "INR", NOW, pings, name="HDFC Bank")

    def test_shape_and_add_on_dips_from_sourced_target(self):
        v = self.v()
        self.assertEqual(set(v) >= {"stance", "why", "shaky", "expected_return", "updated"}, True)
        self.assertEqual(v["stance"], "Add on dips")                   # +20.5% to the analyst average (>= 20)
        er = v["expected_return"]
        self.assertEqual((er["target"], er["source"], er["date"], er["currency"], er["pct"]),
                         (964.27, "Trendlyne", "2026-11-19", "INR", 20.5))
        self.assertIn("₹964", v["why"])

    def test_hold_review_trim(self):
        self.assertEqual(self.v(price=930.0)["stance"], "Hold")
        down = dict(self.T, research=[{"broker": "Jefferies", "kind": "downgrade", "rating": "Hold", "target": 850.0,
                                       "date": "2026-11-24", "source": "Mint", "currency": "INR"}])
        v = self.v(T=down)
        self.assertEqual(v["stance"], "Review")
        self.assertIn("Jefferies downgrades HDFC Bank to Hold", v["why"])
        t = self.v(pos={"avg_cost": 100, "target": 150}, price=152.0)
        self.assertEqual((t["stance"], t["expected_return"]["basis"]), ("Trim", "My own target"))
        bad = [{"symbol": "HDFCBANK", "impact": "negative", "title": "RBI bars HDFC Bank from new cards",
                "sent_at": (NOW - timedelta(days=1)).isoformat()}]
        self.assertEqual(self.v(pings=bad)["stance"], "Review")

    def test_nothing_invented_without_data(self):
        v = core.position_view({}, {"holds": [], "shaky": [], "why_own": []}, None, 23.6, "USD", NOW, [], name="ASTS")
        self.assertIsNone(v["stance"])
        self.assertIsNone(v["expected_return"])
        v = self.v(th=dict(self.TH, expected_return=None))
        self.assertIsNone(v["expected_return"])
        self.assertEqual(v["stance"], "Hold")

    def test_recent_broker_targets_beat_an_older_consensus(self):
        rs = [{"broker": b, "target": tg, "date": "2026-11-24", "currency": "INR", "source": "ET", "kind": "target_raise"}
              for b, tg in (("Jefferies", 1000.0), ("Nomura", 980.0))]
        v = self.v(T=dict(self.T, research=rs))
        self.assertEqual(v["expected_return"]["target"], 990.0)
        self.assertIn("Average of 2 broker targets", v["expected_return"]["basis"])


class PublicView(Base):
    def test_every_stock_gets_a_view(self):
        core.save(core.STATE, {"markets": {"india": {"currency": "INR", "stocks": [
            {"symbol": "ITC", "name": "ITC", "last": 310.0, "news": [], "now": {"price": 310.0}}]}}, "pings": []})
        conf = dict(CFG, markets={"india": {"stocks": [{"symbol": "ITC", "name": "ITC"}]}})
        with mock.patch.object(core, "cfg", return_value=conf):
            st = core.public_state()
        s = st["markets"]["india"]["stocks"][0]
        self.assertIn("view", s)
        self.assertIn(s["view"]["stance"], core.STANCES)


if __name__ == "__main__":
    unittest.main()
