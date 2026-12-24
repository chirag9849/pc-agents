"""Tests for redact.py (a design rule, site login): what visitors may see.

Uses the agents' REAL current states, fetched live from 127.0.0.1:8780-8784 (nothing private is saved in
this folder), plus the real ledger. An agent that isn't running is skipped. Synthetic cases cover the rest.

    "<path to>/python.exe" -m unittest discover -s _shared/cloud/tests
"""
from __future__ import annotations

import json
import sys
import unittest
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
CLOUD = HERE.parent
sys.path.insert(0, str(CLOUD))
sys.path.insert(0, str(CLOUD.parent / "ledger"))
import redact  # noqa: E402
from redact import END, LOCK, group_of, locked, mask, public_event, public_state  # noqa: E402

PORTS = {"orchestrator": 8780, "guardian": 8781, "placement": 8782, "academic": 8783, "equity": 8784}
_cache: dict = {}


def live(agent):
    if agent not in _cache:
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{PORTS[agent]}/api/state", timeout=8) as r:
                _cache[agent] = json.loads(r.read().decode("utf-8"))
        except Exception:
            _cache[agent] = None
    return _cache[agent]


def leaves(o):
    """Every visible (unmasked) string and number in a structure."""
    if isinstance(o, dict):
        for v in o.values():
            yield from leaves(v)
    elif isinstance(o, list):
        for v in o:
            yield from leaves(v)
    elif isinstance(o, str):
        if o and not locked(o):
            yield o
    elif isinstance(o, (int, float)) and not isinstance(o, bool):
        yield o


def visible_text(o) -> str:
    return "\n".join(x for x in leaves(o) if isinstance(x, str))


class Base(unittest.TestCase):
    def state(self, agent):
        st = live(agent)
        if st is None:
            self.skipTest(f"{agent} is not running on port {PORTS[agent]}")
        return st

    def assertHidden(self, private: str, pub, what=""):
        """A private value must not be visible: not as a whole value, and (when long enough to be
        distinctive) not inside any visible text."""
        if not isinstance(private, str) or len(private.strip()) < 4 or locked(private):
            return
        vis = list(x for x in leaves(pub) if isinstance(x, str))
        self.assertNotIn(private, vis, f"{what} visible: {private[:60]!r}")
        if len(private) >= 12:
            self.assertNotIn(private, "\n".join(vis), f"{what} visible inside text: {private[:60]!r}")


class MaskFormat(unittest.TestCase):
    def test_shape(self):
        m = mask("Northern Bankfield")
        self.assertTrue(m.startswith(LOCK) and m.endswith(END))
        self.assertTrue(locked(m))
        self.assertEqual([len(w) for w in m[1:-1].split(" ")], [8, 9])   # same word-length shape
        self.assertTrue(m[1].isupper() and m[10].isupper())
        self.assertNotIn("Standard", m)

    def test_deterministic_and_idempotent(self):
        self.assertEqual(mask("Register for the test"), mask("Register for the test"))
        self.assertEqual(mask(mask("abc def")), mask("abc def"))

    def test_cap_and_whitespace(self):
        m = mask("word " * 100)
        self.assertLessEqual(len(m), 2 + redact.MAX_FILL)
        self.assertNotIn("\n", mask("two\nlines"))

    def test_numbers_and_passthrough(self):
        self.assertEqual(mask(105), LOCK + "0000" + END)
        self.assertEqual(mask(127.9), LOCK + "0000.00" + END)
        self.assertEqual(mask(-21.8), LOCK + "0000.00" + END)              # no sign: gain or loss is private too
        for v in (None, True, False, ""):
            self.assertIs(mask(v), v)
        self.assertEqual(mask({"a": [1, "x"]}), {"a": [LOCK + "0000" + END, mask("x")]})
        self.assertEqual(mask(["ab", "cd e"]), [mask("ab"), mask("cd e")])          # lists item by item


class Synthetic(unittest.TestCase):
    def test_guardian_mail_and_tasks(self):
        st = {"mail": [{"id": "m1", "from": "Jane Doe", "subject": "Offer letter from Acme Bank", "reason": "x",
                        "received": "2026-11-21T10:00:00+05:30", "important": True, "label": "Placement",
                        "priority": "P1", "sender_org": "Acme Bank"}],
              "tasks": [{"id": "t1", "title": "Pay hostel fee", "why": "Due Friday", "status": "open", "priority": "P1",
                         "due": "2026-11-22", "est_min": 30, "link": "https://tasks.google.com/task/abc",
                         "slot": {"start": "2026-11-21T14:00:00+05:30", "label": "Today 14:00"}}],
              "kpis": {"open": 3, "next_nudge_what": "Pay hostel fee"}}
        p = public_state("guardian", st)
        self.assertEqual(set(p["mail"][0]), {"received", "important", "label", "priority", "sender_org", "handled", "pinned"})
        self.assertTrue(locked(p["mail"][0]["sender_org"]))
        text = json.dumps(p)
        for s in ("Jane Doe", "Offer letter", "Acme Bank", "Pay hostel fee", "Due Friday"):
            self.assertNotIn(s, text)
        t = p["tasks"][0]
        # "Hide the times": how many, never when
        self.assertEqual((t["id"], t["status"], t["priority"], t["due"], t["est_min"], t["slot"]), ("t1", "open", "P1", "", None, None))
        self.assertEqual(t["link"], "")
        self.assertEqual((p["how_many"]["open"], p["how_many"]["booked"]), (1, 1))
        self.assertEqual(p["kpis"]["open"], 3)

    def test_orchestrator_home_and_rupees(self):
        """Homepage boxes (2026-11-22): text masked, flags/labels kept, stocks public, rupees like dollars.
        Tasks and classes are counts only ("Hide the times", design note)."""
        task = {"title": "Pay hostel fee", "ref": "task:t1", "priority": "P1", "due": "2026-11-21",
                "when": "1 day", "at": "2026-11-22T21:30:00+05:30", "list": "College admin"}
        st = {"home": {
            "tasks": {"overdue": [task],
                      "today": [dict(task, when="20:45–21:15", ref="task:t2")],
                      "next": [dict(task, when="Tomorrow 09:00–10:00", ref="task:t3"),
                               dict(task, when="Call Jane re offer", ref="task:t4"),
                               dict(task, when="Mon 24 Nov", ref="task:t5")]},
            "mail": [{"received": "2026-11-22T12:51:00+05:30", "subject": "Offer letter from Acme Bank",
                      "sender": "Jane Doe", "preview": "Dear Sam, please sign the attached offer by Friday",
                      "important": True, "label": "Action", "priority": "P1", "handled": False, "pinned": True,
                      "ref": "mail:abc"}],
            "academic": [{"title": "Simulation 1", "course": "MKTG", "due": "2026-11-24T10:15:00+05:30",
                          "when": "Tue 24 Nov 10:15", "ref": "assess:MKTG:simulation-1"}],
            "equity": [{"symbol": "NVDA", "name": "Nvidia", "market": "us", "chg_pct": -14.01,
                        "title": "Nvidia CEO resigns as SEC opens probe", "level": "bad",
                        "ts": "2026-11-22T16:37:09+05:30", "ref": "stock:NVDA"},
                       {"symbol": "MAPLELEAF", "name": "Maple Leaf Hotels", "market": "india", "chg_pct": 3.2,
                        "title": "Maple Leaf near my target price of 150", "level": "good",
                        "ts": "2026-11-20T15:29:59+05:30", "ref": "stock:MAPLELEAF"}],
            "usd_inr": 92.66},
            "costs": {"currency": "USD", "today_usd": 0.108, "today_inr": 10.01, "month_usd": 0.51, "month_inr": 47.48,
                      "per_handled_today": 0.054, "per_handled_today_inr": 5.0, "usd_inr": 92.66,
                      "usd_inr_as_of": "2026-11-22",
                      "agents": [{"id": "guardian", "today_usd": 0.1, "today_inr": 9.27, "per_handled_month_inr": None}]}}
        p = public_state("orchestrator", st)
        h = p["home"]
        text = json.dumps(p, ensure_ascii=False)
        for s in ("Pay hostel fee", "College admin", "Offer letter", "Jane Doe", "Dear Sam",
                  "Simulation 1", "Call Jane", "my target price"):
            self.assertNotIn(s, text)
        self.assertEqual((h["tasks"]["overdue"], h["tasks"]["today"], h["tasks"]["next"], h["academic"]), ([], [], [], []))
        n = p["how_many"]
        self.assertEqual((n["tasks_overdue"], n["tasks_today"], n["tasks_next"], n["academic_7d"]), (1, 1, 3, 1))
        for s in ("21:30", "20:45", "09:00", "24 Nov", "10:15", "2026-11-21", "2026-11-24", "MKTG", "simulation"):
            self.assertNotIn(s, text)
        m = h["mail"][0]
        self.assertTrue(all(locked(m[k]) for k in ("subject", "sender", "preview")))
        self.assertEqual({k: m[k] for k in ("received", "important", "label", "priority", "handled", "pinned", "ref")},
                         {"received": "", "important": True, "label": "Action",
                          "priority": "P1", "handled": False, "pinned": True, "ref": "mail:abc"})
        e0, e1 = h["equity"]
        self.assertEqual({k: e0[k] for k in ("symbol", "name", "market", "chg_pct", "level", "ts", "ref", "title")},
                         {**st["home"]["equity"][0], "ts": ""})         # public market news stays readable; `ts` may be a sent time
        self.assertTrue(locked(e1["title"]))                            # talks about his own position
        self.assertEqual((e1["name"], e1["chg_pct"]), ("Maple Leaf Hotels", 3.2))
        self.assertEqual(h["usd_inr"], 92.66)
        c = p["costs"]                                                  # rupees treated like dollars
        for k in ("today_usd", "today_inr", "month_inr", "per_handled_today_inr", "usd_inr", "usd_inr_as_of"):
            self.assertEqual(c[k], st["costs"][k])
        self.assertEqual(c["agents"][0]["today_inr"], 9.27)
        self.assertIsNone(c["agents"][0]["per_handled_month_inr"])

    def test_equity_view_is_private(self):
        """a design rule (2026-11-25): the stance / why / shaky / expected return block is his, like the thesis."""
        st = {"markets": {"india": {"stocks": [{"symbol": "ITC", "name": "ITC", "last": 410.0, "chg_pct": -1.2,
              "view": {"stance": "Review", "why": "Cigarette volumes fell after the tax rise.",
                       "shaky": [{"text": "Cigarette EBIT fell 27%", "source": "Reuters", "url": "https://r.example/a",
                                  "date": "2026-11-20"}],
                       "expected_return": {"pct": 12.4, "target": 461.0, "currency": "INR", "basis": "Average target",
                                           "source": "Trendlyne", "date": "2026-11-24"},
                       "updated": "2026-11-25T10:00:00+05:30"}}]}}}
        s = public_state("equity", st)["markets"]["india"]["stocks"][0]
        self.assertEqual(s["symbol"], "ITC")
        self.assertNotIn("view", s)                     # since 22 Dec 2026 not even blurred: a block on one stock says that he owns it

    def test_equity_position_and_headlines(self):
        st = {"markets": {"india": {"name": "India", "benchmark": {"symbol": "^NSEI", "last": 25800.6},
              "stocks": [{"symbol": "MAPLELEAF", "name": "Maple Leaf Hotels", "sector": "Hotels", "last": 127.9,
                          "chg_pct": 1.2, "now": {"price": 127.9, "chg_pct": 1.2, "highlights": ["Hotel demand rises"]},
                          "history_1m": [{"d": "2026-11-20", "close": 127.9}], "range52": {"low": 90.5, "high": 160.0},
                          "position": {"avg_cost": 100, "target": 150, "target_note": "target from my notes",
                                       "return_pct": 21.8, "buy_date": None},
                          "thesis": {"status": "draft", "why_own": ["Strong brand"], "written": "2026-11-19",
                                     "authorship": "Drafted by Claude", "adopted": {"line": "At my request", "at": "2026-11-19"},
                                     "chats": [{"name": "Hotel sector notes", "dates": "Sep to Oct"}],
                                     "holds": [{"text": "RevPAR up", "date": "2026-11-03"}],
                                     "expected_return": {"target": 160.0, "upside_pct": 25.1, "analysts": 7}},
                          "research": [{"broker": "ICICI", "rating": "Buy", "target": 170.0, "view": "Likes it", "date": "3 Nov"}],
                          "news": [{"title": "Maple Leaf opens 10 hotels", "url": "https://news.example/a", "why": ""},
                                   {"title": "Maple Leaf near my target of 150", "url": "https://news.example/b"},
                                   {"title": "Hotel stock trades at 100 again", "url": "https://news.example/c"}]}]}}}
        p = public_state("equity", st)
        s = p["markets"]["india"]["stocks"][0]
        self.assertEqual((s["symbol"], s["name"], s["sector"], s["chg_pct"]), ("MAPLELEAF", "Maple Leaf Hotels", "Hotels", 1.2))
        # market prices are public market data (main session 2026-11-21); his position is not
        self.assertEqual((s["last"], s["now"]["price"], s["history_1m"][0]["close"], s["range52"]["low"]),
                         (127.9, 127.9, 127.9, 90.5))
        self.assertFalse({"position", "thesis", "view", "research"} & set(s))     # since 22 Dec 2026 gone, not blurred: the key alone says that he owns it
        self.assertEqual(p["markets"]["india"]["benchmark"]["last"], 25800.6)        # the index is not his
        self.assertEqual(s["news"][0]["title"], "Maple Leaf opens 10 hotels")
        self.assertEqual(s["news"][0]["url"], "https://news.example/a")
        self.assertEqual(len(s["news"]), 1)             # the two about his target and his cost are gone: masked beside their public link they gave the figure away
        self.assertEqual(s["now"]["highlights"], ["Hotel demand rises"])

    def test_events(self):
        e = {"id": "e1", "ts": "2026-11-21T10:00:14+05:30", "agent": "placement", "kind": "ping",
             "title": "Closes within 48 h: Acme · Analyst", "detail": "Apply by Mon", "channels": ["phone"],
             "outcome": "", "ref": "agent:placement:x", "span": None, "origin": "live", "priority": "P1"}
        p = public_event(e)
        self.assertNotIn("origin", p)
        for k in ("id", "agent", "kind", "channels", "outcome", "ref", "span", "priority"):
            self.assertEqual(p[k], e[k])
        self.assertEqual((p["ts"], p["untimed"]), ("", True))         # when it was sent is his (2026-12-22)
        self.assertTrue(locked(p["title"]) and locked(p["detail"]))
        self.assertEqual(p["group"], "Deadlines")                     # ping type survives the mask
        news = dict(e, agent="equity", title="Nvidia falls 14% on SEC probe", detail="NVDA · US · Negative")
        self.assertEqual(public_event(news)["title"], news["title"])
        self.assertEqual(public_event(news)["detail"], news["detail"])
        for tail in ("Phone push failed: SSLError", "It did not reach your phone."):       # his phone is not a visitor's business
            q = public_event(dict(news, detail=news["detail"] + " \u00b7 " + tail, channels=[], unsent=True))
            self.assertEqual((q["detail"], q["unsent"]), (news["detail"], True))
        decide = dict(news, needs_decision=True, title="MAPLELEAF hit your target: sell?")
        self.assertTrue(locked(public_event(decide)["title"]))
        self.assertTrue(public_event(decide)["needs_decision"])


class Groups(unittest.TestCase):
    def test_group_of_matches_frontend_rules(self):
        g = lambda **e: group_of(dict({"kind": "ping", "title": "", "detail": ""}, **e))  # noqa: E731
        self.assertEqual(g(priority="low"), "Routine news")
        self.assertEqual(g(kind="alert"), "Urgent")
        self.assertEqual(g(priority="high"), "Urgent")
        self.assertEqual(g(kind="digest"), "Summaries ready")
        self.assertEqual(g(title="Lecture summary: OPER 3"), "Summaries ready")
        self.assertEqual(g(title="Reminder: call"), "Reminders")
        self.assertEqual(g(detail="Up next · 12:00"), "Reminders")
        self.assertEqual(g(title="Closes within 48 h: X"), "Deadlines")
        self.assertEqual(g(title="Due tomorrow: Y"), "Deadlines")
        self.assertEqual(g(kind="block", title="L2"), "Booked time")
        self.assertEqual(g(kind="mail", title="x"), "Emails")
        self.assertEqual(g(detail="Negative: CEO leaves"), "News")
        self.assertEqual(g(title="New role: Analyst"), "New")
        self.assertEqual(g(kind="done", title="x"), "Done")
        self.assertEqual(g(kind="task", title="x"), "Tasks")
        self.assertEqual(g(title="Something else"), "Updates")
        self.assertEqual(g(group="News", title="whatever"), "News")

    def test_frontend_source_in_step(self):
        """The regexes in agentpage.js must still be the ones group_of() copies."""
        js = CLOUD.parent / "sui" / "agentpage.js"
        if not js.exists():
            self.skipTest("agentpage.js not found")
        src = js.read_text(encoding="utf-8")
        for frag in ("summary ready|lecture summary|full analysis ready|revision pack|first draft|flashcards|tonight's brief",
                     "reminder|cold-call|tomorrow's prep|up next", "deadline|due |submitted|new assignment)|closes within",
                     "positive|negative|neutral"):
            self.assertIn(frag, src)


class LiveStates(Base):
    """Against the real, current states."""

    def test_placement(self):
        st = self.state("placement")
        p = public_state("placement", st)
        roles = st.get("roles") or []
        self.assertTrue(roles)
        for r, pr in zip(roles, p["roles"]):
            self.assertEqual(pr["id"], r["id"])
            self.assertEqual(pr.get("status"), r.get("status"))
            for k in ("company", "title", "location", "ctc"):
                self.assertHidden(r.get(k), p, f"placement {k}")
            for v in (r.get("analysis") or {}).values():
                self.assertHidden(v, p, "placement analysis")
            self.assertIn(pr.get("jd_url", ""), ("",))
        for e in st.get("events") or []:
            self.assertHidden(e.get("title"), p, "placement event")
            self.assertHidden(e.get("company"), p, "placement event company")
        self.assertEqual(p["kpis"], st["kpis"])

    def test_equity(self):
        st = self.state("equity")
        p = public_state("equity", st)
        vis_nums = [x for x in leaves(p) if isinstance(x, (int, float))]
        for mk, m in st["markets"].items():
            for s, ps in zip(m["stocks"], p["markets"][mk]["stocks"]):
                self.assertEqual(ps["symbol"], s["symbol"])                   # tickers stay
                self.assertEqual(ps["name"], s["name"])
                self.assertEqual(ps.get("last"), s.get("last"))              # market prices are public
                self.assertEqual((ps.get("now") or {}).get("price"), (s.get("now") or {}).get("price"))
                self.assertFalse({"position", "thesis", "view"} & set(ps), s["symbol"])
                th = s.get("thesis") or {}
                for t in th.get("why_own") or []:
                    self.assertHidden(t, p, "thesis")
                for h in (th.get("holds") or []) + (th.get("shaky") or []):
                    self.assertHidden(h.get("text"), p, "thesis evidence")
                for k in ("authorship", "label"):
                    self.assertHidden(th.get(k), p, f"thesis {k}")
                for c in th.get("chats") or []:
                    self.assertHidden(c.get("name"), p, "thesis chat name")
                # his cost and target never appear as visible numbers anywhere in that stock
                pos = s.get("position")
                for k in ("avg_cost", "target"):
                    if pos and isinstance(pos.get(k), (int, float)):
                        self.assertNotIn(pos[k], [x for x in leaves({kk: vv for kk, vv in ps.items()
                                                                     if kk not in ("history", "history_1m", "range52")})
                                                  if isinstance(x, (int, float))])
        self.assertTrue(vis_nums)                                             # index levels, % moves stay
        # headlines stay
        heads = [n["title"] for m in st["markets"].values() for s in m["stocks"] for n in s.get("news") or []]
        if heads:
            kept = sum(1 for h in heads if h in visible_text(p))
            self.assertGreater(kept, len(heads) // 2)

    def test_academic(self):
        st = self.state("academic")
        p = public_state("academic", st)
        for a in st.get("assignments") or []:
            self.assertHidden(a.get("title"), p, "assignment")
            self.assertHidden(a.get("course"), p, "assignment course")
        for s in st.get("subjects") or []:
            for k in ("code", "name", "prof", "next_topic"):
                self.assertHidden(s.get(k), p, f"subject {k}")
            for a in s.get("assessments") or []:
                self.assertHidden(a.get("title"), p, "assessment")
                self.assertHidden(a.get("note"), p, "assessment note")
            for x in s.get("sessions") or []:
                self.assertHidden(x.get("title"), p, "session")
                for b in x.get("bullets") or []:
                    self.assertHidden(b, p, "summary bullet")
        self.assertHidden(st.get("term"), p, "term")
        self.assertEqual({k: v for k, v in p["kpis"].items() if isinstance(v, int)},       # numbers stay, "next 23 Dec" texts go (2026-12-22)
                         {k: v for k, v in st["kpis"].items() if isinstance(v, int)})

    def test_guardian(self):
        st = self.state("guardian")
        p = public_state("guardian", st)
        for t in st.get("tasks") or []:
            self.assertHidden(t.get("title"), p, "task title")
            self.assertHidden(t.get("why"), p, "task why")
        for m in st.get("mail") or []:
            for k in ("subject", "from", "reason", "sender_org"):
                self.assertHidden(m.get(k), p, f"mail {k}")
        for e in (st.get("day") or {}).get("events") or []:
            self.assertHidden(e.get("title"), p, "calendar title")
        for a in st.get("activity") or []:
            self.assertHidden(a.get("text"), p, "activity")
        self.assertEqual({k: v for k, v in p["kpis"].items() if isinstance(v, int)},       # focus_min is a length of booked time (2026-12-22)
                         {k: v for k, v in st["kpis"].items() if isinstance(v, int) and k != "focus_min"})
        self.assertEqual([c["status"] for c in p["connections"]], [c["status"] for c in st["connections"]])

    def test_orchestrator(self):
        st = self.state("orchestrator")
        p = public_state("orchestrator", st)
        for n in st.get("needs_you") or []:
            self.assertHidden(n.get("title"), p, "needs_you title")
            self.assertHidden(n.get("why"), p, "needs_you why")
        self.assertHidden(st.get("spoken_summary"), p, "spoken summary")
        self.assertEqual([a["name"] for a in p["agents"]], [a["name"] for a in st["agents"]])
        self.assertEqual(p["totals"], st["totals"])
        for a, pa in zip(st["agents"], p["agents"]):
            lp = a.get("last_ping") or {}
            if lp.get("title") and a["id"] != "equity":
                self.assertTrue(locked(pa["last_ping"]["title"]))
        h, ph = st.get("home"), p.get("home")
        if not h:
            return
        for k in ("overdue", "today", "next"):
            for t in h["tasks"][k]:
                self.assertHidden(t["title"], ph, "home task title")
            self.assertEqual((ph["tasks"][k], p["how_many"]["tasks_" + k]), ([], len(h["tasks"][k])))      # counts only (2026-12-22)
        for m, pm in zip(h["mail"], ph["mail"]):
            for f in ("subject", "sender", "preview"):
                self.assertHidden(m[f], ph, f"home mail {f}")
            self.assertEqual({k: pm[k] for k in ("received", "important", "label", "priority", "handled", "pinned")},
                             {**{k: m[k] for k in ("important", "label", "priority", "handled", "pinned")}, "received": ""})
        for x in h["academic"]:
            self.assertHidden(x["title"], ph, "home academic title")
        self.assertEqual((ph["academic"], p["how_many"]["academic_7d"]), ([], len(h["academic"])))
        for e, pe in zip(h["equity"], ph["equity"]):
            self.assertEqual({k: pe[k] for k in ("symbol", "name", "market", "chg_pct", "level", "ref", "ts")},
                             {**{k: e[k] for k in ("symbol", "name", "market", "chg_pct", "level", "ref")}, "ts": ""})
        c, pc = st.get("costs") or {}, p.get("costs") or {}
        for k in ("today_usd", "today_inr", "month_inr", "usd_inr", "usd_inr_as_of"):
            if k in c:
                self.assertEqual(pc[k], c[k])


class LiveLedger(Base):
    def test_events(self):
        import ledger
        eq = live("equity")
        if eq:
            public_state("equity", eq)                    # learns his position figures
        evs = ledger.read()
        if not evs:
            self.skipTest("no ledger events on this PC yet (a fresh copy)")
        kept_eq = 0
        for e in evs:
            p = public_event(e)
            self.assertNotIn("origin", p)
            self.assertEqual((p["id"], p["agent"], p["kind"]), (e["id"], e["agent"], e["kind"]))
            self.assertEqual((p["ts"], p["untimed"]), ("", True), e["id"])      # "Hide the times": no moment and no day
            if e["agent"] != "equity" and e.get("title"):
                self.assertTrue(locked(p["title"]), e["id"])
                if e.get("detail"):
                    rest = redact.PHONE_NOTE.sub("", e["detail"])      # "how it reached the phone" is dropped, not masked
                    if rest:
                        self.assertTrue(locked(p["detail"]), e["id"])
                    else:
                        self.assertEqual(p["detail"], "", e["id"])     # that note was all there was: nothing is shown
            elif e["agent"] == "equity" and p.get("title") == e.get("title"):
                kept_eq += 1
        if any(e["agent"] == "equity" for e in evs):
            self.assertGreater(kept_eq, 0)                # market headlines stay


class Publisher(unittest.TestCase):
    def test_site_event_and_state(self):
        import publisher
        e = {"id": "x1", "ts": "2026-11-21T10:00:00+05:30", "agent": "guardian", "kind": "ping",
             "title": "Call 98765 43210 about the form", "detail": "from jane@example.com", "channels": ["phone"],
             "outcome": "", "ref": "task:1", "span": None, "origin": "live"}
        out = publisher.site_event(e)
        self.assertNotIn("origin", out)
        self.assertIn("[number]", out["title"])           # scrub stays on the full copy
        self.assertIn("[email]", out["detail"])
        self.assertTrue(locked(out["pub"]["title"]))
        self.assertNotIn("pub", out["pub"])
        full, pub = publisher.site_state("guardian", {"tasks": [{"id": "1", "title": "Mail a@b.co"}], "token": "s"})
        self.assertNotIn("token", full)
        self.assertEqual(full["tasks"][0]["title"], "Mail [email]")
        self.assertTrue(locked(pub["tasks"][0]["title"]))


class PublisherOldWorker(unittest.TestCase):
    """Against a Worker without the login (deployed before a design rule) only public copies go up."""

    def test_public_only_until_login_exists(self):
        import publisher

        class Resp:
            def __init__(self, body): self.body = body
            def json(self): return self.body
            def raise_for_status(self): pass

        class FakeSession:
            def __init__(self, health): self.health, self.posts, self.headers = health, [], {}
            def get(self, url, timeout=0): return Resp(self.health)
            def post(self, url, json=None, timeout=0):
                self.posts.append(json)
                return Resp({"ok": True})

        e = {"id": "x", "ts": "2026-11-21T10:00:00+05:30", "agent": "guardian", "kind": "ping", "title": "Pay fee"}
        for health, full in (({"ok": True}, False), ({"ok": True, "login_set": False}, True)):
            p = publisher.Publisher("http://site.invalid", "t")
            p.s = FakeSession(health)
            out = p.ev(e)
            self.assertEqual("pub" in out, full)
            self.assertEqual(locked(out["title"]) if not full else out["title"] == "Pay fee", True)


if __name__ == "__main__":
    unittest.main()
