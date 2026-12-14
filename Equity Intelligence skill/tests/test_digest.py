"""A design rule (2026-12-02): live pings only for thesis-changing news; one analyst digest per stock at its own time of day,
with large moves, news, broker actions, research highlights and macro inside; the research reader (Claude with web
search) keeps only reports whose link its searches returned; the market wrap and the move / broker pings are off by
default. Temp files only; Claude, the hub, the ledger and the news feeds are fakes. No paid call.

    .venv\\Scripts\\python -I -m unittest discover -s tests -t tests
"""
import json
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
from equity import core  # noqa: E402

notes, agentlive, claudekit = core.notes, core.agentlive, core.claudekit
notes.FILE = Path(tempfile.mkdtemp(prefix="equity-notes-")) / "notes.json"    # never the owner's real store
IST = ZoneInfo("Asia/Kolkata")
NOW = datetime(2026, 12, 2, 18, 0, tzinfo=IST)                                 # a Wednesday, India evening

US = {"name": "US", "currency": "USD", "tz": "America/New_York", "report": "18:30", "rss": "", "macro_query": "m",
      "stocks": [{"symbol": "MSFT", "name": "Microsoft"}, {"symbol": "NVDA", "name": "Nvidia"},
                 {"symbol": "AMZN", "name": "Amazon"}]}
IN = {"name": "India", "currency": "INR", "tz": "Asia/Kolkata", "report": "18:30", "rss": "", "macro_query": "m",
      "stocks": [{"symbol": "ITC", "name": "ITC"}, {"symbol": "MAPLELEAF", "name": "Maple Leaf Hotels"}]}
CFG = {"model": "sonnet", "fast_model": "haiku", "move_alert_pct": 8, "markets": {"us": US, "india": IN},
       "rule45": True}                                   # the one setting (default false = the pings as before)


def stock(sym="ITC", last=400.0, chg=0.5):
    return {"symbol": sym, "name": sym, "sector": "FMCG", "last": last, "chg_pct": chg, "chg_7d_pct": 1.0,
            "chg_1m_pct": 2.0, "range52": {"low": 350, "high": 480}}


def thesis():
    return {"original": {"status": "owner", "why_own": ["Cigarette cash flows fund FMCG growth"],
                         "holds": [{"text": "Cigarette volumes steady", "source": "x", "url": "u", "date": "2026-11-01"}],
                         "shaky": [{"text": "Hotel demerger value unclear", "source": "x", "url": "u", "date": "2026-11-01"}],
                         "written": "2026-11-01"}, "research": [], "revisions": []}


class Slots(unittest.TestCase):
    def test_spread_over_the_window_and_owner_times_win(self):
        sl = core.digest_slots(dict(CFG, digest_slots={"nvda": "09:15"}))
        self.assertEqual(core.slot_label(sl["MSFT"]), "08:00 IST")
        self.assertEqual(core.slot_label(sl["AMZN"]), "13:00 IST")
        self.assertEqual(core.slot_label(sl["NVDA"]), "09:15 IST")          # his own time
        self.assertEqual(core.slot_label(sl["ITC"]), "16:00 IST")
        self.assertEqual(core.slot_label(sl["MAPLELEAF"]), "21:30 IST")
        self.assertEqual(len(set(sl.values())), 5)                          # every stock at its own time

    def test_due_once_a_day_after_its_time(self):
        slot = 17 * 60
        self.assertTrue(core.digest_due("ITC", slot, None, False, NOW))
        self.assertFalse(core.digest_due("ITC", slot, None, False, NOW.replace(hour=16)))
        self.assertFalse(core.digest_due("ITC", slot, {"date": "2026-12-02"}, False, NOW))
        self.assertFalse(core.digest_due("ITC", slot, None, False, NOW.replace(hour=23, minute=5)))
        # a review he asked for is served at once, even before the time and after today's digest
        self.assertTrue(core.digest_due("ITC", slot, {"date": "2026-12-02"}, True, NOW.replace(hour=10)))
        self.assertFalse(core.digest_due("ITC", slot, {"date": "2026-12-02", "review": True}, True, NOW))


class Reasons(unittest.TestCase):
    def r(self, **kw):
        a = dict(sym="ITC", s=stock(), mk=IN, T=thesis(), last={"at": (NOW - timedelta(days=1)).isoformat(), "price": 400},
                 news=[], read=None, review=False, t=NOW, c=CFG)
        a.update(kw)
        return core.digest_reasons(a["sym"], a["s"], a["mk"], a["T"], a["last"], a["news"], a["read"], a["review"],
                                   a["t"], a["c"])

    def test_nothing_to_say_means_no_digest(self):
        self.assertEqual(self.r(), [])

    def test_regular_update_after_three_days_on_a_weekday(self):
        self.assertEqual(self.r(last={"at": (NOW - timedelta(days=3)).isoformat(), "price": 400}), ["regular"])
        sat = datetime(2026, 12, 5, 18, 0, tzinfo=IST)
        self.assertEqual(self.r(last={"at": (sat - timedelta(days=4)).isoformat(), "price": 400}, t=sat), [])

    def test_large_move_news_research_and_thesis_change(self):
        self.assertIn("move", self.r(s=stock(chg=-9.2)))
        self.assertIn("move", self.r(s=stock(last=440)))                  # +10% since the last digest
        self.assertIn("news", self.r(news=[({"id": "n1"}, {})]))
        T = thesis()
        T["research"] = [{"broker": "CLSA", "by": "agent", "added": NOW.date().isoformat(), "date": "2026-12-02"}]
        self.assertIn("research", self.r(T=T))
        T = thesis()
        T["revisions"] = [{"at": (NOW - timedelta(hours=2)).isoformat(), "note": "n"}]
        self.assertIn("thesis", self.r(T=T))
        self.assertIn("review", self.r(review=True))

    def test_news_since_the_last_digest_only(self):
        items = [{"id": "a", "symbol": "ITC", "at": (NOW - timedelta(hours=2)).isoformat(), "title": "new"},
                 {"id": "b", "symbol": "ITC", "at": (NOW - timedelta(days=2)).isoformat(), "title": "old"},
                 {"id": "c", "symbol": "ITC", "at": (NOW - timedelta(hours=1)).isoformat(), "title": "repeat"},
                 {"id": "d", "symbol": "NTPC", "at": (NOW - timedelta(hours=1)).isoformat(), "title": "other"}]
        v = {"a": {"material": True}, "b": {"material": True}, "c": {"material": True, "repeat": True},
             "d": {"material": True}}
        got = core.digest_news("ITC", items, v, NOW - timedelta(days=1))
        self.assertEqual([i["id"] for i, _ in got], ["a"])


class LivePings(unittest.TestCase):
    def test_only_thesis_changing_news_pings_by_default(self):
        big = {"material": True, "big": True, "thesis_break": False}
        brk = {"material": True, "big": False, "thesis_break": True}
        self.assertFalse(core.ping_worthy(big, {"rule45": True}))
        self.assertTrue(core.ping_worthy(brk, {"rule45": True}))
        self.assertTrue(core.ping_worthy(big, {"live_news_pings": "big"}))   # the old rule, by config
        self.assertFalse(core.ping_worthy(brk, {"live_news_pings": "off"}))

    def test_off_by_default_keeps_the_old_pings(self):
        big = {"material": True, "big": True, "thesis_break": False}
        self.assertTrue(core.ping_worthy(big, {}))                            # no rule45: any big news, as before
        for k, v in core.RULE45_OFF.items():
            self.assertEqual(core.r45({}, k), v)
            self.assertEqual(core.r45({"rule45": False}, k), v)
            self.assertEqual(core.r45({"rule45": True}, k), core.RULE45_ON[k])
        self.assertFalse(core.r45({"rule45": True, "move_pings": False}, "move_pings"))
        self.assertTrue(core.r45({"rule45": True, "move_pings": True}, "move_pings"))   # his own key wins
        self.assertTrue(core.r45({"rule45": "yes"}, "move_pings"))            # only a real true turns it on
        b = [5]
        with mock.patch.object(core, "load", side_effect=AssertionError("no digest work while off")):
            core.run_digests("india", IN, {}, [], {}, NOW, {k: v for k, v in CFG.items() if k != "rule45"}, b)
        self.assertEqual(b, [5])

    def test_off_the_judge_is_as_before(self):
        tmp = Path(tempfile.mkdtemp())
        seen = {}

        def fake_ask(system, user, schema, **kw):
            seen["user"], seen["system"], seen["schema"] = user, system, schema
            return {"items": [{"id": "x1", "material": True, "why": "w", "impact": "negative", "big": True,
                               "summary": "a\nb", "repeat": False}]}
        off = {k: v for k, v in CFG.items() if k != "rule45"}
        with mock.patch.object(core, "JUDGED", tmp / "j.json"), mock.patch.object(core, "THESES", tmp / "t.json"), \
                mock.patch.object(core, "cfg", return_value=off), mock.patch.object(core, "ask", side_effect=fake_ask):
            core.save(core.THESES, {"stocks": {"ITC": thesis()}})
            core.judge([{"id": "x1", "symbol": "ITC", "company": "ITC", "at": NOW.isoformat(), "source": "Mint",
                         "title": "ITC loses its largest cigarette market to a new tax"}])
        self.assertNotIn("<thesis", seen["user"])
        self.assertNotIn("thesis_break", seen["system"])
        self.assertNotIn("thesis_break", json.dumps(seen["schema"]))

    def test_the_judge_sees_the_thesis_and_keeps_thesis_break(self):
        tmp = Path(tempfile.mkdtemp())
        seen = {}

        def fake_ask(system, user, schema, **kw):
            seen["user"], seen["system"] = user, system
            return {"items": [{"id": "x1", "material": True, "why": "w", "impact": "negative", "big": True,
                               "summary": "a\nb", "repeat": False, "thesis_break": True}]}
        with mock.patch.object(core, "JUDGED", tmp / "j.json"), mock.patch.object(core, "THESES", tmp / "t.json"), \
                mock.patch.object(core, "cfg", return_value=CFG), mock.patch.object(core, "ask", side_effect=fake_ask):
            core.save(core.THESES, {"stocks": {"ITC": thesis()}})
            out = core.judge([{"id": "x1", "symbol": "ITC", "company": "ITC", "at": NOW.isoformat(), "source": "Mint",
                               "title": "ITC loses its largest cigarette market to a new tax"}])
        self.assertIn('<thesis symbol="ITC">', seen["user"])
        self.assertIn("holds: Cigarette volumes steady", seen["user"])
        self.assertIn("thesis_break", seen["system"])
        self.assertTrue(out["x1"]["thesis_break"])


class ResearchRead(unittest.TestCase):
    def test_keeps_only_links_the_searches_returned(self):
        out = {"reports": [
            {"broker": "Motilal Oswal", "date": "2026-11-28", "title": "ITC Q2", "url": "https://www.example.in/itc-q2/",
             "rating": "Buy", "target": 515, "points": ["Cigarette volumes up 6%", "FMCG margin 10%"]},
            {"broker": "Made Up", "date": "2026-11-29", "url": "https://invented.example/x", "points": ["p"]},
            {"broker": "No Points", "url": "https://example.in/b", "points": []}], "consensus": "Mostly Buy."}
        src = [{"url": "https://example.in/itc-q2", "title": "t"}, {"url": "https://example.in/b", "title": "b"}]
        r = core.clean_read(out, src, "INR", NOW)
        self.assertEqual([x["broker"] for x in r["reports"]], ["Motilal Oswal"])
        self.assertEqual(r["reports"][0]["url"], "https://example.in/itc-q2")    # the link as the search returned it
        self.assertEqual(r["reports"][0]["target"], 515.0)
        self.assertEqual(r["consensus"], "Mostly Buy.")
        self.assertEqual(core.clean_read(None, src, "INR", NOW)["reports"], [])

    def test_json_in_a_text_answer(self):
        self.assertEqual(core._json_in('Here it is: {"reports": [], "consensus": ""} done'), {"reports": [], "consensus": ""})
        self.assertIsNone(core._json_in("no json"))

    def test_read_due_and_the_monthly_search_limit(self):
        c = dict(CFG, research_read_days=14, research_max_searches=3, research_searches_month=60)
        self.assertTrue(core.read_due("ITC", {}, thesis(), NOW, c))
        recent = {"stocks": {"ITC": [{"at": (NOW - timedelta(days=5)).isoformat()}]}}
        self.assertFalse(core.read_due("ITC", recent, thesis(), NOW, c))
        T = thesis()
        T["research"] = [{"by": "agent", "added": NOW.date().isoformat()}]
        self.assertTrue(core.read_due("ITC", recent, T, NOW, c))                # a new broker action, 5 days on
        self.assertFalse(core.read_due("ITC", {"searches": {"2026-12": 58}}, thesis(), NOW, c))

    def test_day_limit_spreads_the_reads(self):
        c = dict(CFG, research_read_days=14, research_max_searches=3, research_searches_month=60, research_searches_day=6)
        day = NOW.astimezone(core.IST).date().isoformat()
        self.assertTrue(core.read_due("ITC", {"searches_day": {day: 3}}, thesis(), NOW, c))
        self.assertFalse(core.read_due("ITC", {"searches_day": {day: 4}}, thesis(), NOW, c))
        self.assertTrue(core.read_due("ITC", {"searches_day": {"2026-01-01": 60}}, thesis(), NOW, c))


class RunDigests(unittest.TestCase):
    def setUp(self):
        notes.FILE.write_text(json.dumps({"notes": {}, "mutes": {}, "snoozes": {}}), encoding="utf-8")
        self.tmp = Path(tempfile.mkdtemp())
        self.sent, self.lines, self.calls = [], [], []
        self.p = [mock.patch.object(core, "FLAGS", agentlive.Flags(self.tmp / "owner_flags.json")),
                  mock.patch.object(core, "THESES", self.tmp / "theses.json"),
                  mock.patch.object(core, "DIGESTS", self.tmp / "digests.json"),
                  mock.patch.object(core, "READS", self.tmp / "research_reads.json"),
                  mock.patch.object(core, "rss", return_value=[{"source": "Mint", "title": "RBI holds rates"}]),
                  mock.patch.object(core, "notify", side_effect=lambda *a, **k: self.sent.append((a, k)) or {"ok": True}),
                  mock.patch.object(agentlive.ledger, "record", side_effect=lambda *a, **k: self.lines.append((a, k))),
                  mock.patch.object(core.ledger, "record", side_effect=lambda *a, **k: self.lines.append((a, k))),
                  mock.patch.object(claudekit, "request", side_effect=self.fake_request),
                  mock.patch.object(claudekit, "ask", side_effect=self.fake_ask)]
        for p in self.p:
            p.start()
        core.save(core.THESES, {"stocks": {"ITC": thesis(), "MAPLELEAF": thesis()}})

    def tearDown(self):
        for p in self.p:
            p.stop()

    def fake_request(self, agent, call, system, user, schema=None, **kw):
        self.calls.append((call, kw))
        ans = json.dumps({"reports": [{"broker": "ICICI Securities", "date": "2026-11-30", "title": "ITC note",
                                       "url": "https://example.in/itc", "rating": "Add", "target": 470,
                                       "points": ["FMCG margins widen", "Cigarette tax steady"]}],
                          "consensus": "Brokers see 10 to 15% upside."})
        return claudekit.Reply(data="I searched. " + ans, searches=2, sources=[{"url": "https://example.in/itc", "title": "t"}])

    def fake_ask(self, agent, call, system, user, schema=None, **kw):
        self.calls.append((call, kw))
        self.user = user
        return {"title": "ITC: FMCG margins widen while cigarette tax stays steady", "push": "FMCG margin up to 10%\nSupports the cash-flow thesis",
                "status": "strengthening", "take": "The thesis holds.", "points": [{"text": "Margins widened.", "ref": "a1"}],
                "analysts": "ICICI says Add.", "macro": "RBI held rates.", "move": "", "watch": "Q3 volumes.", "stance": "x"}

    def run_(self, m, t=NOW, c=None, budget=2):
        b = [budget]
        core.run_digests("india", IN, m, [], {}, t, c or CFG, b)
        return b

    def test_due_stock_gets_a_research_read_then_a_digest_on_the_phone(self):
        b = self.run_({"stocks": [stock("ITC"), stock("MAPLELEAF")]}, c=dict(CFG, digest_slots={"MAPLELEAF": "20:00"}))
        self.assertEqual([c[0] for c in self.calls], ["read_research", "write_digest"])   # MAPLELEAF not due yet
        self.assertEqual(self.calls[0][1]["web_search"], 3)
        self.assertIn("ICICI Securities", self.user)                             # the read goes into the digest
        self.assertIn("RBI holds rates", self.user)                               # and the macro headlines
        self.assertEqual(len(self.sent), 1)
        a, k = self.sent[0]
        self.assertTrue(a[2].startswith("ITC:"))
        self.assertEqual(a[3], "FMCG margin up to 10%\nSupports the cash-flow thesis")
        self.assertEqual(a[6:8], (None, "digest"))
        self.assertEqual(a[4], "https://your-site.example/equity/#digest-ITC")   # the tap opens that stock's digest
        d = core.load(core.DIGESTS, {})["ITC"][0]
        self.assertEqual(d["points"][0]["url"], "https://example.in/itc")         # ref label mapped back to the link
        self.assertEqual(d["stance"], "")                                         # no review asked: no stance
        self.assertEqual(core.load(core.READS, {})["searches"]["2026-12"], 2)
        T = core.load(core.THESES, {})["stocks"]["ITC"]
        self.assertEqual(T["research"][0]["by"], "web")                           # its target joins the record
        self.assertEqual(b, [1])
        self.calls.clear()
        self.run_({"stocks": [stock("ITC")]})                                     # same day again: nothing
        self.assertEqual(self.calls, [])

    def test_budget_and_mute(self):
        late = NOW.replace(hour=22)
        self.run_({"stocks": [stock("ITC"), stock("MAPLELEAF")]}, t=late, budget=1)
        self.assertEqual(len(self.sent), 1)                                       # one per cycle with budget 1
        core.FLAGS.set(core.stock_ref("MAPLELEAF"), muted=True)
        with mock.patch.object(agentlive, "record_muted") as rm:
            self.run_({"stocks": [stock("ITC"), stock("MAPLELEAF")]}, t=late + timedelta(minutes=15))
        self.assertEqual(len(self.sent), 1)                                       # muted: kept for the page, no push
        rm.assert_called_once()
        self.assertIn("MAPLELEAF", core.load(core.DIGESTS, {}))

    def test_review_is_served_by_the_digest(self):
        core.FLAGS.set(core.stock_ref("ITC"), review_requested=True)
        self.run_({"stocks": [dict(stock("ITC"), position={"avg_cost": 380, "target": 500})]}, t=NOW.replace(hour=10))
        self.assertIn("<review_requested>yes</review_requested>", self.user)
        self.assertIn("<position>", self.user)
        self.assertEqual(core.load(core.DIGESTS, {})["ITC"][0]["stance"], "x")
        self.assertFalse(core.FLAGS.get(core.stock_ref("ITC")).get("review_requested"))


class WebSearchCall(unittest.TestCase):
    """claudekit.request(web_search=N): a paused turn is resumed with the answer so far, the text after the last
    search is the answer, the sources are the pages returned, and the searches are priced in."""

    def test_pause_turn_resume_sources_and_cost(self):
        tmp = Path(tempfile.mkdtemp())
        u = lambda n: NS(input_tokens=1000, output_tokens=100, cache_read_input_tokens=0, cache_creation_input_tokens=0,  # noqa: E731
                         server_tool_use=NS(web_search_requests=n))
        r1 = NS(model="claude-haiku-5-5", stop_reason="pause_turn", usage=u(2), content=[
            NS(type="text", text="Let me search."), NS(type="server_tool_use"),
            NS(type="web_search_tool_result", content=[NS(url="https://a.in/r", title="A")])])
        r2 = NS(model="claude-haiku-5-5", stop_reason="end_turn", usage=u(1), content=[
            NS(type="server_tool_use"), NS(type="web_search_tool_result", content=NS(error_code="max_uses_exceeded")),
            NS(type="text", text='{"reports": [], '), NS(type="text", text='"consensus": ""}')])
        sent = []

        def create(**kw):
            sent.append(json.loads(json.dumps(kw, default=lambda o: "obj")))
            return [r1, r2][len(sent) - 1]
        fake = NS(beta=NS(messages=NS(create=create)))
        with mock.patch.object(claudekit, "client", return_value=fake), mock.patch.object(claudekit, "caps", return_value={}), \
                mock.patch.object(claudekit, "_budget_check", return_value=(None, "claude-haiku-5-5")), \
                mock.patch.object(claudekit, "USAGE", tmp / "usage.jsonl"):
            rep = claudekit.request("equity", "read_research", "sys", "find", model="claude-haiku-5-5", web_search=3)
        self.assertEqual(rep.data, '{"reports": [], "consensus": ""}')
        self.assertEqual(rep.sources, [{"url": "https://a.in/r", "title": "A"}])
        self.assertEqual(rep.searches, 3)
        self.assertEqual(sent[0]["tools"], [{"type": "web_search_20250305", "name": "web_search", "max_uses": 3}])
        self.assertEqual([m["role"] for m in sent[1]["messages"]], ["user", "assistant"])   # resumed, no "continue"
        lines = [json.loads(x) for x in (tmp / "usage.jsonl").read_text().splitlines()]
        self.assertEqual([x["searches"] for x in lines], [2, 1])
        self.assertAlmostEqual(lines[0]["usd"], claudekit.cost("claude-haiku-5-5", 1000, 100) + 0.02, places=6)
        self.assertEqual(claudekit.search_tool("claude-sonnet-5-5", 2)["type"], "web_search_20260209")

    def test_no_schema_with_web_search(self):
        rep = claudekit.request("equity", "x", "s", "u", {"type": "object"}, web_search=2)
        self.assertIsNone(rep.data)
        self.assertIn("no schema", rep.error)


class SearchLimit(unittest.TestCase):
    """F2 / F3 (4 Dec): one call never searches more than web_search, an attempt that searched is never retried,
    the month's count is saved even when the read raises, and the budget's worst case counts searches."""

    def fake(self, n_per, stops):
        u = lambda n: NS(input_tokens=1000, output_tokens=100, cache_read_input_tokens=0,  # noqa: E731
                         cache_creation_input_tokens=0, server_tool_use=NS(web_search_requests=n))
        self.sent = []

        def create(**kw):
            self.sent.append(json.loads(json.dumps(kw, default=lambda o: "obj")))
            i = len(self.sent) - 1
            want = kw["tools"][0]["max_uses"]
            return NS(model="claude-haiku-5-5", stop_reason=stops[min(i, len(stops) - 1)],
                      usage=u(min(n_per, want)), content=[NS(type="text", text="x")])
        return NS(beta=NS(messages=NS(create=create)))

    def call(self, fake, ws=3):
        tmp = Path(tempfile.mkdtemp())
        with mock.patch.object(claudekit, "client", return_value=fake), mock.patch.object(claudekit, "caps", return_value={}), \
                mock.patch.object(claudekit, "_budget_check", return_value=(None, "claude-haiku-5-5")), \
                mock.patch.object(claudekit, "USAGE", tmp / "usage.jsonl"):
            return claudekit.request("equity", "read_research", "sys", "find", model="claude-haiku-5-5", web_search=ws)

    def test_worst_case_never_passes_the_call_limit(self):
        rep = self.call(self.fake(3, ["pause_turn"]))                     # every turn pauses and searches all it may
        self.assertLessEqual(rep.searches, 3)
        self.assertEqual(len(self.sent), 1)                               # no resume once the limit is used
        self.assertIsNone(rep.data)
        rep = self.call(self.fake(1, ["pause_turn", "pause_turn", "end_turn"]))
        self.assertEqual(rep.searches, 3)
        self.assertEqual([s["tools"][0]["max_uses"] for s in self.sent], [3, 2, 1])   # only what is left

    def test_an_attempt_that_searched_is_not_retried(self):
        rep = self.call(self.fake(2, ["max_tokens"]))                     # Haiku would get a second attempt
        self.assertEqual(len(self.sent), 1)
        self.assertEqual(rep.searches, 2)

    def test_month_stays_at_or_under_the_limit(self):
        c = dict(CFG, research_max_searches=3, research_searches_month=60)
        reads = {"searches": {"2026-12": 0}}
        n = 0
        while core.read_due("ITC", reads, None, NOW, c) and n < 100:
            rep = self.call(self.fake(3, ["pause_turn", "pause_turn", "pause_turn", "pause_turn"]))
            reads["searches"]["2026-12"] += rep.searches
            n += 1
        self.assertLessEqual(reads["searches"]["2026-12"], 60)

    def test_count_survives_an_exception(self):
        tmp = Path(tempfile.mkdtemp())
        with mock.patch.object(core, "READS", tmp / "reads.json"), mock.patch.object(core, "THESES", tmp / "th.json"), \
                mock.patch.object(core, "DIGESTS", tmp / "dg.json"), \
                mock.patch.object(core, "FLAGS", agentlive.Flags(tmp / "flags.json")), \
                mock.patch.object(core, "rss", return_value=[]), \
                mock.patch.object(claudekit, "request", return_value=claudekit.Reply(data="not json at all", searches=3)), \
                mock.patch.object(core, "clean_read", side_effect=RuntimeError("bad read")), \
                mock.patch.object(claudekit, "ask", return_value=None):
            core.save(core.THESES, {"stocks": {"ITC": thesis()}})
            core.run_digests("india", IN, {"stocks": [stock("ITC")]}, [], {}, NOW,
                             dict(CFG, digest_slots={"MAPLELEAF": "20:00"}), [2])
            self.assertEqual(core.load(core.READS, {})["searches"]["2026-12"], 3)

    def test_budget_worst_case_counts_searches(self):
        with mock.patch.object(claudekit, "budget", return_value={"warn": 300, "optional": 380, "routine": 450, "hard": 500}), \
                mock.patch.object(claudekit, "month_inr", return_value=499.0), mock.patch.object(claudekit, "fx", return_value=88.0), \
                mock.patch.object(claudekit, "_heads_up"):
            plain, _ = claudekit._budget_check("equity", "read_research", False, "claude-haiku-5-5", "s", "u", 3000)
            why, _ = claudekit._budget_check("equity", "read_research", False, "claude-haiku-5-5", "s", "u", 3000, 3)
        self.assertNotIn("would pass", plain or "")
        self.assertIn("would pass the monthly limit", why)
        a = claudekit.cost("claude-haiku-5-5", 0, 3000) * 88
        self.assertLess(a, 1.0)                                           # without searches the call fits under Rs 500


class ReviewReply(unittest.TestCase):
    """F1: the "Review my position" reply promises a digest only when a design rule's digests are on."""

    def test_reply_follows_the_switch(self):
        from equity import server
        tmp = Path(tempfile.mkdtemp())
        st = {"symbol": "ITC", "name": "ITC"}
        for on, want in ((True, "within about 15 minutes"), (False, "The next brief adds")):
            with mock.patch.object(core, "FLAGS", agentlive.Flags(tmp / f"f{on}.json")), \
                    mock.patch.object(core, "cfg", return_value=dict(CFG, rule45=on)):
                out = server.owner_act("stock:ITC", "review", {})
            self.assertIsNotNone(out, on)
            self.assertIn(want, json.dumps(out[1]), on)


class Visitors(unittest.TestCase):
    """A design rule: visitors see the digest, the research read and the review blurred."""

    def test_digest_is_masked_for_visitors(self):
        sys.path.insert(0, str(ROOT.parent / "_shared" / "cloud"))
        import redact
        st = {"markets": {"india": {"stocks": [{"symbol": "ITC", "last": 400.0, "position": {"avg_cost": 380},
            "digest": {"at": NOW.isoformat(), "title": "ITC: margins widen", "take": "The thesis holds.",
                       "status": "strengthening", "stance": "Keep holding.",
                       "points": [{"text": "Margins widened.", "url": "https://example.in/itc", "source": "ICICI"}]},
            "research_read": {"at": NOW.isoformat(), "consensus": "Mostly Buy.",
                              "reports": [{"broker": "ICICI", "points": ["FMCG margins widen"], "url": "https://example.in/itc"}]},
            "review": {"at": NOW.isoformat(), "view": "Keep holding.", "from": "digest"}}]}}}
        p = redact.public_state("equity", st)["markets"]["india"]["stocks"][0]
        for path in (("digest", "title"), ("digest", "take"), ("digest", "stance"), ("research_read", "consensus"),
                     ("review", "view")):
            orig = st["markets"]["india"]["stocks"][0][path[0]][path[1]]
            self.assertNotEqual(p[path[0]][path[1]], orig, path)
        self.assertNotEqual(p["digest"]["points"][0]["text"], "Margins widened.")
        self.assertEqual(p["symbol"], "ITC")


if __name__ == "__main__":
    unittest.main()
