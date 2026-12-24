""""Hide the times": a visitor sees how many meetings, tasks, interviews, assignments and deadlines
there are, never when. Made-up states and events (hide_times_fixture.py) go through redact.py, and through the real Worker
(hide_times_check.mjs) three ways: as today's publisher pushes them, as an OLDER publisher's public copy (times still in
it), and with no public copy at all. No private time may appear in any signed-out answer or socket message in any common
form, and moving every private time must not change one byte of what a visitor gets. The owner's answers keep them all.

Second decision of the same day: "visitors should stop seeing when emails arrived and when past reminders were sent". So
the arrival of a mail, the moment of a sent ping (its day and "2 h ago" too) and Guardian's last check are private as well,
for every agent. A fourth way in, "marked", is the copy of a publisher that runs the first decision's rules only. SWEEP
below looks for any clock time, date or "ago" inside a mail or a ping, whatever the field is called.

    python -m unittest discover -s _shared/cloud/tests -p "test_hide_times.py"
"""
from __future__ import annotations

import copy
import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))
import redact  # noqa: E402
from hide_times_fixture import KEPT, T, build, needles  # noqa: E402

AGENTS = ("guardian", "academic", "placement", "orchestrator")
EVERY = AGENTS + ("equity",)
MAIL_OR_PING = re.compile(r"(^|_)(e?mails?|inbox|pinned|pings?|pinged|reminders?|nudges?|notifications?|alerts?|digests?|briefs?|reviews?)(_|$)")
CLOCK = re.compile(r"\d{4}-\d{2}-\d{2}|(?<!\d)\d{1,2}:\d{2}(?!\d)|\b\d+\s*(?:min|h|hours?|days?|d)\s+ago\b|just now|yesterday", re.I)
NEWS_DATES = {("pings", "at"), ("sources", "date")}      # when a public headline or report came out

HASHED_LATER = re.compile(r"agent:equity:brief:india:[\d-]+")      # the Worker hashes every ref (hide_times_check.mjs reads its answers)


def sweep(o, path=(), inside=False):
    """(path, text) of everything time-like inside a mail or a ping, by key or by value."""
    if isinstance(o, dict):
        for k, v in o.items():
            if inside and CLOCK.search(str(k)):
                yield path + (k,), k
            yield from sweep(v, path + (k,), inside or bool(MAIL_OR_PING.search(str(k))))
    elif isinstance(o, list):
        for v in o:
            yield from sweep(v, path, inside)
    elif inside and path[-2:] not in NEWS_DATES and not str(path[-1]).endswith("ref"):      # the Worker hashes every ref
        if isinstance(o, str) and CLOCK.search(o) or isinstance(o, (int, float)) and not isinstance(o, bool) and abs(o) >= 1e9:
            yield path, o


def dump(o) -> str:
    return json.dumps(o, ensure_ascii=False)


def leaks(text: str, k: int = 0) -> list:
    """The private times that can be read in `text` (digits must not run on: "19:17" is not in "119:170")."""
    return [n for n in needles(k) if re.search(r"(?<!\d)" + re.escape(n) + r"(?!\d)", text, re.I)]


def old_copy(agent, st):
    """What the publisher's public copy held before this decision: masked, times in it."""
    with mock.patch.object(redact, "hide_times", lambda a, p, f=None: p), mock.patch.object(redact, "hide_sent_times", lambda a, p: p, create=True), \
            mock.patch.object(redact, "hide_holdings", lambda st: st):
        return redact.public_state(agent, copy.deepcopy(st))


def old_event(e):
    with mock.patch.object(redact, "hide_event_times", lambda x: x, create=True):
        return redact.public_event(copy.deepcopy(e))


def marked_copy(agent, st):
    """The copy of a publisher with the first decision's rules: `times_hidden`, yet mail and ping times still in it."""
    with mock.patch.object(redact, "hide_sent_times", lambda a, p: p, create=True), \
            mock.patch.object(redact, "SYNC_KEYS", redact.SYNC_KEYS | {"received"}):
        return redact.public_state(agent, copy.deepcopy(st))


def marked_event(e):
    p = old_event(e)
    p["span"] = None
    if p["agent"] in ("guardian", "academic", "placement"):
        for k, v in p.items():
            if k in ("title", "detail", "outcome") and redact.has_time(v):
                p[k] = "handled" if k == "outcome" else ""
        if p["kind"] in ("done", "ack", "replan") and not p["channels"]:
            p.update(ts=p["ts"][:10] + "T23:59:59+05:30", untimed=True)
    return p


def bundle(k: int, tasks: int = 0) -> dict:
    b = build(k, tasks)
    b["new"] = {a: redact.public_state(a, copy.deepcopy(s)) for a, s in b["states"].items()}
    b["old"] = {a: old_copy(a, s) for a, s in b["states"].items()}
    b["new_events"] = [redact.public_event(copy.deepcopy(e)) for e in b["events"]]
    b["old_events"] = [old_event(e) for e in b["events"]]
    b["marked"] = {a: marked_copy(a, s) for a, s in b["states"].items()}
    b["marked_events"] = [marked_event(e) for e in b["events"]]
    b["needles"] = needles(k)
    return b


class Publisher(unittest.TestCase):
    def test_the_fixture_is_worth_testing(self):
        for a in AGENTS:
            self.assertGreater(len(leaks(dump(build(0)["states"][a]))), 3, a)
            self.assertGreater(len(leaks(dump(old_copy(a, build(0)["states"][a])))), 2, a)      # the old rules did show them

    def test_the_sweep_finds_them_in_an_old_copy(self):
        for a in ("guardian", "orchestrator", "equity"):
            for make in (old_copy, marked_copy):
                self.assertGreater(len(list(sweep(make(a, build(0)["states"][a])))), 2, a)

    def test_no_time_of_any_kind_in_a_mail_or_a_ping(self):
        for k in (0, 1):
            b = build(k)
            for a, st in b["states"].items():
                for how, pub in (("today's", redact.public_state(a, st)), ("an old copy", redact.hide_sent_times(a, old_copy(a, st))),
                                 ("a marked copy", redact.hide_sent_times(a, marked_copy(a, st)))):
                    self.assertEqual(list(sweep(pub)), [], f"{a}, {how}")
            for e in b["events"]:
                self.assertEqual(list(sweep({"ping": redact.public_event(e)})), [], e["id"])

    def test_cleaning_twice_changes_nothing(self):
        for a, st in build(0)["states"].items():
            once = redact.public_state(a, st)
            self.assertEqual(redact.hide_sent_times(a, once), once, a)
        for e in build(0)["events"]:
            once = redact.public_event(e)
            self.assertEqual(redact.hide_event_times(copy.deepcopy(once)), once)

    def test_words_that_say_when_a_ping_went_out(self):
        cut = redact.cut_sent
        for given, want in (("TCS up 3% · sent at 09:14", "TCS up 3%"), ("TCS up 3% (pinged you 2 h ago)", "TCS up 3%"),
                            ("Sent at 9:14 am: TCS up 3%", "TCS up 3%"), ("TCS up 3%, received today 09:14", "TCS up 3%"),
                            ("TCS up 3% · sent on 21 Dec", "TCS up 3%"), ("TCS up 3% · 20 min ago", "TCS up 3%"),
                            ("vs the previous close (delayed, 14:05 IST). Not advice", "vs the previous close (delayed). Not advice"),
                            # public news keeps its own dates and times
                            ("Orders received on 21 Dec lift TCS", "Orders received on 21 Dec lift TCS"), ("RBI speaks at 10:00 on Friday", "RBI speaks at 10:00 on Friday"),
                            ("Results on 24 Oct", "Results on 24 Oct"), ("", "")):
            self.assertEqual(cut(given), want, given)

    def test_no_private_time_in_any_state(self):
        for k in (0, 1):
            for a, st in build(k)["states"].items():
                before = copy.deepcopy(st)
                self.assertEqual(leaks(HASHED_LATER.sub("", dump(redact.public_state(a, st))), k), [], a)
                self.assertEqual(st, before, "his own copy is unchanged: " + a)

    def test_no_private_time_in_any_event(self):
        for k in (0, 1):
            self.assertEqual(leaks(dump([redact.public_event(e) for e in build(k)["events"]]), k), [])

    def test_moving_every_time_changes_nothing_a_visitor_gets(self):
        a, b = build(0), build(1)
        ref = lambda p: json.loads(HASHED_LATER.sub("", dump(p)))      # noqa: E731
        for agent in EVERY:
            self.assertEqual(ref(redact.public_state(agent, a["states"][agent])), ref(redact.public_state(agent, b["states"][agent])), agent)
        pub = [sorted((dump(redact.public_event(e)) for e in x["events"])) for x in (a, b)]
        self.assertEqual(pub[0], pub[1])

    def test_the_counts(self):
        p = {a: redact.public_state(a, s) for a, s in build(0)["states"].items() if a in AGENTS}
        self.assertEqual(p["guardian"]["how_many"], {"open": 6, "late": 1, "stale": 1, "due_today": 1, "booked": 2, "booked_today": 1, "meetings_today": 2})
        self.assertEqual(p["academic"]["how_many"], {"overdue": 1, "due_7d": 1, "due_later": 0, "undated": 0, "classes_today": 0, "classes_7d": 2})
        self.assertEqual([s["classes_ahead"] for s in p["academic"]["subjects"]], [2, 0])
        self.assertEqual(p["placement"]["how_many"], {"open": 2, "deadlines": 2, "events": 1})
        self.assertEqual(p["orchestrator"]["how_many"], {"tasks_overdue": 1, "tasks_today": 2, "tasks_next": 1, "academic_7d": 1, "needs_you": 1})
        self.assertTrue(all(x["times_hidden"] is True for x in p.values()))
        self.assertEqual(p["guardian"]["kpis"]["overdue"], 2)                       # the numbers he already showed stay
        self.assertEqual(len(p["guardian"]["tasks"]), 7)                           # every task is still there, blurred

    def test_what_stays_and_what_goes(self):
        p = {a: redact.public_state(a, s) for a, s in build(0)["states"].items()}
        g, o, a, q = p["guardian"], p["orchestrator"], p["academic"], p["equity"]
        # Guardian: every mail is there, without a time; no clock time of its last check anywhere
        self.assertEqual([m["received"] for m in g["mail"]], [""] * 4)
        self.assertEqual((g["generated_at"], g["day"]["now"], g["agent"]["last_sync"], g["agent"]["last_mail_at"], g["agent"]["next_check"]), ("",) * 5)
        self.assertEqual([c["detail"] for c in g["connections"]], ["", "Signed in"])
        self.assertEqual(CLOCK.findall(dump({**g, "day": {**g["day"], "date": ""}})), [])
        self.assertEqual((g["day"]["date"], g["day"]["start_hour"]), ("2026-12-22", 8))
        # the mail that is in the pinned list too is listed once: the page used the arrival time to see that
        self.assertEqual((len(g["pinned"]), [m["pinned"] for m in g["mail"]]), (1, [False, False, False, True]))
        # the homepage
        last = [x["last_ping"] for x in o["agents"]]
        self.assertEqual([x["ts"] for x in last], ["", "", ""])
        self.assertTrue(all(x["title"] for x in last))
        self.assertEqual(last[2]["title"], "A made-up ping")
        self.assertEqual([(x["id"], x["last_sync"][11:16]) for x in o["agents"]], [("guardian", ""), ("academic", "11:08"), ("equity", "11:08")])
        self.assertEqual([x["last_check"][11:16] for x in o["health"]["agents"]], ["", "11:08"])
        self.assertEqual(p["placement"]["agent"]["last_check"], "")                  # it reads his mail too
        self.assertEqual((o["home"]["mail"][0]["received"], o["home"]["mail_rest"][0]["arrived"], o["home"]["equity"][0]["ts"]), ("", "", ""))
        self.assertEqual((o["agents"][0]["when"], o["version"], g["version"]), ("Every 2 min", 1, "1.12"))
        self.assertEqual(o["home"]["equity"][0]["title"], "Up 3.2% today")
        self.assertIn("11:08", o["generated_at"])
        self.assertTrue(all(redact.locked(m["detail"]) for m in a["monitoring"]))
        open_ = redact.hide_sent_times("academic", {"monitoring": [{"id": "elearn", "detail": "Signed in · checked 11:08"}, {"id": "guardian", "detail": "Last call ok 06:31"}]})
        self.assertEqual([m["detail"] for m in open_["monitoring"]], ["Signed in · checked 11:08", ""])
        # Equity: a headline keeps the date it came out; when it was sent goes
        self.assertEqual([(x["at"][:16], x["sent_at"], x["title"]) for x in q["pings"]],
                         [("2026-12-13T17:02", "", "TCS results beat estimates"), ("", "", "TCS +3.2% today"), ("", "", "An older kind of ping")])
        self.assertEqual(q["day_alerts"], {})
        m, s = q["markets"]["india"], q["markets"]["india"]["stocks"][0]
        self.assertEqual((m["brief"]["at"], m["last_brief_at"], m["next_brief_at"], m["report_time"], s.keys() & {"digest", "digest_time", "review", "position"}), ("", "", "", "", set()))      # what is his is not there at all
        self.assertIn("11:08", m["price_as_of"])
        self.assertEqual((s["news"][0]["at"][:16], s["last_date"]), ("2026-12-13T17:02", "2026-12-22"))

    def test_events_have_no_moment_at_all(self):
        ev = {e["id"]: redact.public_event(e) for e in build(0)["events"]}
        for e in ev.values():
            self.assertEqual((e["ts"], e["span"], e["untimed"]), ("", None, True), e["id"])
        self.assertEqual((ev["ev7qz"]["title"], ev["ev7qz"]["detail"]), ("TCS up 3% after results", "Rs 3,200, +3.2% vs the previous close (delayed)"))
        self.assertEqual((ev["ev5qz"]["outcome"], ev["ev8qz"]["outcome"]), ("snoozed", "handled"))
        self.assertEqual(redact.public_event({"id": "x", "ts": "2026-12-22T06:31:00+05:30", "day": "2026-12-22", "agent": "equity", "kind": "ping", "sent_at": "06:31"}).get("day"), "")

    def test_the_ledger_of_equity_is_untouched(self):
        for agent in ("equity",):
            st = {"agent": {"last_sync": "2026-12-22T11:08:09+05:30"}, "day": {"date": "2026-12-22"}, "ledger": [{"date": "2026-12-04", "at": "2026-12-04T09:15:00+05:30"}]}
            self.assertEqual(redact.public_state(agent, st)["ledger"], st["ledger"])

    def test_a_new_kind_of_time_field_is_denied_by_default(self):
        for agent in EVERY + ("counter", "a-friends-agent"):          # and for mail and pings, in every agent
            st = {"generated_at": "2026-12-22T11:08:09+05:30", "last_mail": "2026-12-22T08:46:00+05:30", "x": {"received": "2026-12-22T08:46:00+05:30", "sent_at": "2026-12-22T06:31:00+05:30", "pinged_at": 1782300000},
                  "ping_log": [{"id": "a", "moment": "2026-12-22T06:31:00+05:30", "about": "20 min ago"}], "by_day": {"mail": {"2026-12-21": 3}}}
            text = dump({k: v for k, v in redact.public_state(agent, st).items() if k not in ("generated_at", "how_many")})
            self.assertEqual(CLOCK.findall(text) + re.findall(r"17823\d+", text), [], agent)
        st = {"generated_at": "2026-12-22T11:08:09+05:30", "extra": {"kind": "2026-12-29", "source": "by 19:17", "how": "4 Nov", "type": "Tomorrow", "n": 1782300000, "wait_min": 45, "count": 3}}
        for agent in AGENTS:
            self.assertEqual(redact.public_state(agent, st)["extra"], {"kind": "", "source": "", "how": "", "type": "", "n": None, "wait_min": None, "count": 3}, agent)


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class Worker(unittest.TestCase):
    def run_check(self, data: dict) -> str:
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / "fixture.json"
            f.write_text(dump(data), encoding="utf-8")
            r = subprocess.run(["node", str(HERE / "hide_times_check.mjs"), str(f)], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return r.stdout

    def test_every_signed_out_answer_and_the_owner(self):
        out = self.run_check({"a": bundle(0), "b": bundle(1), "kept": KEPT, "agents": EVERY})
        self.assertIn("all checks passed", out)


    def test_a_marked_copy_from_an_older_running_publisher(self):
        """The live leak of 22 Dec: marked as cleaned, but its agent block still held the next reminder's time."""
        given = {"times_hidden": True, "how_many": {"due_7d": 2}, "agent": {"next_check": "11:40", "last_sync": "11:20",
                 "next_ping": {"at": "2026-12-23T19:17:00+05:30", "title": "x"}}}
        code = ("import { hideTimes } from " + json.dumps((HERE.parent / "src" / "times.js").as_uri()) + ";"
                "const g = " + json.dumps(given) + ";"
                "console.log(JSON.stringify(['guardian','academic','placement','orchestrator'].map((a) => hideTimes(a, g, (x) => x, true))))")
        r = subprocess.run(["node", "--input-type=module", "-e", code], capture_output=True, text=True, encoding="utf-8", timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        for pub in json.loads(r.stdout):
            self.assertIsNone(pub["agent"]["next_ping"])
            self.assertEqual(pub["how_many"], {"due_7d": 2})
        # the countdown to the next look stays, except Guardian's (when it last looked, plus two minutes)
        self.assertEqual([x["agent"]["next_check"] for x in json.loads(r.stdout)], ["", "11:40", "", "11:40"])

    def test_both_languages_cut_the_same_words(self):
        """cut_sent in redact.py and cutSent in times.js, on every string of the fixture and a few more."""
        words = {"TCS up 3% · sent at 09:14", "TCS up 3% (pinged you 2 h ago)", "Sent at 9:14 am: TCS up 3%", "Orders received on 21 Dec lift TCS", "just now", "TCS up 3% · yesterday",
                 "(delayed, 14:05 IST).", "Reminder sent today at 09:14 for TCS", "RBI speaks at 10:00 on Friday", "sent on 21 Dec 2026", "a · · b"}

        def strings(o):
            for v in o.values() if isinstance(o, dict) else o if isinstance(o, list) else ():
                yield from strings(v)
            if isinstance(o, str):
                words.add(o)
        for _ in strings(build(0)["states"]), strings(build(0)["events"]):
            list(_)
        words = sorted(words)
        code = ("import { cutSent, cutChecks } from " + json.dumps((HERE.parent / "src" / "times.js").as_uri()) + ";"
                "const g = " + json.dumps(words) + "; console.log(JSON.stringify(g.map((w) => [cutSent(w), cutChecks(w)])))")
        r = subprocess.run(["node", "--input-type=module", "-e", code], capture_output=True, text=True, encoding="utf-8", timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout), [[redact.cut_sent(w), redact.cut_checks(w)] for w in words])


class Pages(unittest.TestCase):
    """The pages show counts only on a copy that carries the mark. The Worker check above proves the owner's answers are byte
    for byte what the PC pushed, and the PC's own state never has the mark, so his pages take the same path as before."""
    ROOT = HERE.parent.parent.parent

    def test_only_a_marked_copy_gets_the_counts(self):
        for f, gate in (("Outlook and Tasks Guardian skill/ui/app.js", "s.times_hidden === true"),
                        ("Outlook and Tasks Guardian skill/ui/classic.js", "S.times_hidden === true"),
                        ("Orchestrator/ui/classic.js", "O.times_hidden === true")):
            js = (self.ROOT / f).read_text(encoding="utf-8")
            self.assertIn(gate, js, f)
            self.assertRegex(js, r"(?i)sign in to see the times", f)
        for agent, st in build(0)["states"].items():
            self.assertNotIn("times_hidden", st, agent)

    def test_an_untimed_line_is_never_placed_on_the_dial(self):
        for f in ("_shared/sui/dial.js", "_shared/sui/agentpage.js", "Orchestrator/ui/classic.js"):
            self.assertIn(".untimed", (self.ROOT / f).read_text(encoding="utf-8"), f)


if __name__ == "__main__":
    unittest.main()
