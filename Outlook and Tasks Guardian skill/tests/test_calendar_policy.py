"""Evening-only booking, one block per task per day, blocks stay put, Outlook classes are busy (design note:
"It has just the entire day kept booking times for me... Just book times for me in the evening, post like 6 p.m.
for these stuff, and do it once a day max... The times that you book for me should be outside of the classes").

Run:  .venv\\Scripts\\python.exe -m unittest tests.test_calendar_policy -v   (in the Guardian folder)

Fake calendar, fake bridge, temp database and temp shared file, fixed clock: nothing real is booked or read."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from guardian import owacal, planner  # noqa: E402
from guardian.owacal import OwaCal, kind_of  # noqa: E402
from test_owner import NOW, TZ, Base  # noqa: E402   (Sunday 22 Nov 2026 10:00 IST)

from guardian import config as _cfg
_C = _cfg.college()
DOM, PL, LMS = _C["domain"], _C["placement_office"], _C["lms_sender"]
TT = _C["timetable_sender_prefix"] + "_main@" + DOM


FIX = ROOT.parent / "_shared" / "portal-bridge" / "tests" / "fixtures" / "outlook_calendar_labels.json"


def at(day: int, hh: int, mm: int = 0) -> datetime:
    return datetime(2026, 11, day, hh, mm, tzinfo=TZ)


def ev(title, s: datetime, e: datetime, location="", organizer=TT, show_as="tentative"):
    return {"title": title, "start": s.isoformat(), "end": e.isoformat(), "all_day": False, "location": location,
            "organizer": organizer, "show_as": show_as}


class FakeBridge:
    """Like bridgekit.Bridge for op "calendar": answers from a list of events, or an error."""

    def __init__(self, events=None, error=None, signed_in=True, online=True):
        self.events, self.error, self.signed_in, self._online, self.calls = events or [], error, signed_in, online, []

    def online(self):
        return self._online

    def calendar(self, weeks=2, timeout=300):
        self.calls.append(weeks)
        if self.error:
            return SimpleNamespace(ok=False, signed_in=self.signed_in, error=self.error, body="")
        return SimpleNamespace(ok=True, signed_in=True, error=None,
                               body=json.dumps({"events": self.events, "weeks": weeks, "url": "https://outlook.cloud.microsoft/"}))


class PolicyBase(Base):
    def setUp(self):
        super().setUp()
        self.out = Path(self.tmp.name) / "calendar" / "outlook.json"

    def outlook(self, events, **kw):
        """His Outlook calendar through a fake bridge, read once now (no background thread)."""
        self.bridge = FakeBridge(events, **kw)
        self.g.owacal = OwaCal(self.cfg, TZ, self.store, self.bridge, self.clock, background=False, out=self.out)
        self.g.owacal.maybe_start(self.clock())

    def at(self, t: datetime):
        self.clock.t = t
        self.replan()

    def blocks(self, kind="block"):
        return [ln for ln in self.ledger.lines if ln["kind"] == kind]

    def span(self, t):
        r = self.store.task(t["id"])
        return (datetime.fromisoformat(r["slot_start"]), datetime.fromisoformat(r["slot_end"])) if r["slot_start"] else None


# ------------------------------------------------------------------------------------------- the evening rule
class TestEveningRule(PolicyBase):
    def test_books_in_the_evening_only(self):
        t = self.task("Submit medical", priority="P1", due="2026-11-23")
        self.replan()                                         # Sunday 10:00: the evening, not the morning
        s, e = self.span(t)
        self.assertEqual((s, e), (at(22, 18), at(22, 18, 30)))
        self.assertEqual(len(self.blocks()), 1)

    def test_config_knobs(self):
        self.cfg["calendar"].update(earliest="19:00", latest="21:00")
        t = self.task("yearbook", priority="P1", due="2026-11-23", est_min=60)
        self.replan()
        s, e = self.span(t)
        self.assertGreaterEqual(s, at(22, 19))
        self.assertLessEqual(e, at(22, 21))
        self.assertTrue(e <= at(22, 20) or s >= at(22, 20, 45), "never over the 20:00-20:45 break")

    def test_never_over_outlook_classes(self):
        self.outlook([ev("FINC-A", at(22, 17, 30), at(22, 20, 15), "LT 6")])
        t = self.task("Submit medical", priority="P1", due="2026-11-23")
        self.replan()
        s, e = self.span(t)
        self.assertGreaterEqual(s, at(22, 20, 45))            # after the class (+buffer) and the break
        self.assertLessEqual(e, at(22, 23))

    def test_a_full_evening_moves_to_the_next_evening(self):
        self.outlook([ev("Evening event", at(22, 17), at(22, 23, 30), organizer="Someone", show_as="busy")])
        t = self.task("Submit medical", priority="P1", due="2026-11-21")   # overdue
        self.replan()
        self.assertEqual(self.span(t)[0], at(23, 18))

    def test_free_outlook_events_are_not_busy(self):
        self.outlook([ev("Optional talk", at(22, 18), at(22, 19), organizer="Club", show_as="free")])
        t = self.task("Submit medical", priority="P1", due="2026-11-23")
        self.replan()
        self.assertEqual(self.span(t)[0], at(22, 18))


# ------------------------------------------------------------------------------------------- once a day, stays put
class TestOnceADay(PolicyBase):
    def test_stays_put_through_the_day(self):
        t = self.task("Submit medical", priority="P1", due="2026-11-21")   # overdue P1: the case that flooded
        y = self.task("yearbook", priority="P1", due="2026-11-22", est_min=60)
        for h in range(10, 18):                               # a replan every hour, like the service
            self.at(at(22, h, 8))
        self.assertEqual(len(self.cal.created), 2)
        self.assertEqual(self.cal.updated, [])
        self.assertEqual(len(self.blocks()), 2)
        self.assertEqual(self.blocks("replan"), [])
        self.assertGreaterEqual(self.span(t)[0], at(22, 18))
        self.assertGreaterEqual(self.span(y)[0], at(22, 18))

    def test_missed_block_gets_one_new_block_on_a_later_evening(self):
        t = self.task("Submit medical", priority="P1", due="2026-11-21")
        self.replan()
        first = self.span(t)
        self.assertEqual(first[0], at(22, 18))
        for h, m in [(18, 45), (19, 30), (21, 0), (22, 30), (23, 50)]:   # missed; replans the rest of the evening
            self.at(at(22, h, m))
        second = self.span(t)
        self.assertEqual(second[0].date(), at(23, 0).date(), "the next block is on the NEXT evening")
        self.assertGreaterEqual(second[0], at(23, 18))
        self.assertEqual(len(self.blocks()), 2, "one block line per day")
        self.assertEqual(len(self.cal.created), 2)
        self.assertEqual(self.cal.deleted, [], "the missed block stays in the calendar as it was")
        self.assertEqual(self.cal.updated, [], "the missed block is never moved")
        self.assertEqual(self.store.task(t["id"])["missed"], 1)
        for h in range(9, 18):                                # Monday daytime: nothing new
            self.at(at(23, h, 5))
        self.assertEqual(len(self.blocks()), 2)

    def test_old_daytime_block_moves_once_to_the_evening(self):
        t = self.task("Submit medical", priority="P1", due="2026-11-21")
        self.store.update_task(t["id"], NOW, slot_start=at(22, 11).isoformat(), slot_end=at(22, 11, 30).isoformat(),
                               event_id="old1", event_cal="google")
        self.cal.events["old1"] = {"id": "old1", "title": "▲ Submit medical", "start": at(22, 11), "end": at(22, 11, 30),
                                   "show_as": "busy", "all_day": False, "guardian": True, "link": ""}
        self.replan()
        self.assertEqual(self.span(t)[0], at(22, 18))
        self.assertEqual(self.cal.created, [])                # the same event, moved (not a second one)
        self.assertEqual(len(self.cal.updated), 1)
        self.at(at(22, 12))
        self.at(at(22, 15))
        self.assertEqual(len(self.cal.updated), 1)
        self.assertEqual(self.store.get("block_days")[t["id"]]["days"], {"2026-11-22": 1})

    def test_a_class_that_appears_later_moves_the_block_once_same_day(self):
        t = self.task("Submit medical", priority="P1", due="2026-11-23")
        self.replan()
        self.assertEqual(self.span(t)[0], at(22, 18))
        self.clock.t = at(22, 13, 30)
        self.outlook([ev("OPER-A", at(22, 17, 45), at(22, 19, 0), "LT 3")])   # the 13:30 read finds a clash
        self.replan()
        s, _ = self.span(t)
        self.assertEqual(s.date(), at(22, 0).date())
        self.assertGreaterEqual(s, at(22, 19, 15))
        self.assertEqual(len(self.blocks()), 1)
        self.assertEqual(len(self.blocks("replan")), 1)
        self.assertEqual(self.store.get("block_days")[t["id"]]["days"], {"2026-11-22": 1})

    def test_max_per_task_per_day_two(self):
        self.cfg["calendar"]["max_per_task_per_day"] = 2
        t = self.task("Submit medical", priority="P1", due="2026-11-21")
        self.replan()
        self.at(at(22, 18, 45))                               # missed the 18:00 one: a second one the same evening
        self.assertEqual(self.span(t)[0].date(), at(22, 0).date())


# ------------------------------------------------------------------------------------------- taps
class TestTaps(PolicyBase):
    def test_tap_books_the_evening(self):
        t = self.task("Read case", book=1)
        self.replan()
        self.assertEqual(self.span(t)[0], at(22, 18))

    def test_tap_due_before_the_evening_books_before_the_due_time_outside_classes(self):
        self.outlook([ev("MKTG-A", at(22, 10), at(22, 12, 15), "LT 6")])
        t = self.task("Submit form", book=1, due=at(22, 15).isoformat())
        self.g.load_busy(NOW)                                 # the service's cycle has the busy times already
        code, r = self.act(f"task:{t['id']}", "book")
        self.assertEqual(r["outcome"], "booked")
        s, e = self.span(t)
        self.assertGreaterEqual(s, at(22, 12, 25))            # after the class + buffer
        self.assertLessEqual(e, at(22, 15))
        self.assertFalse(at(22, 13) <= s < at(22, 14), "not in the lunch break")

    def test_agent_request_goes_to_the_evening(self):
        t = self.task("Review JD", source="agent", agent="placement", est_min=15)
        self.replan()
        self.assertGreaterEqual(self.span(t)[0], at(22, 18))


# ------------------------------------------------------------------------------------------- the Outlook calendar read
class TestOutlookCalendar(PolicyBase):
    def test_kind_rule(self):
        self.assertEqual(kind_of({"title": "FINC-A", "organizer": TT}), "class")
        self.assertEqual(kind_of({"title": "MKTG-B", "organizer": ""}), "class")
        self.assertEqual(kind_of({"title": "Guest talk", "location": "LT 3"}), "class")
        self.assertEqual(kind_of({"title": "Valuation Session 4", "location": ""}), "class")
        self.assertEqual(kind_of({"title": "Interview :- Example Co (Design, Research)", "organizer": "A Recruiter"}), "other")
        self.assertEqual(kind_of({"title": "Team photo at the main building", "organizer": "A Classmate"}), "other")
        self.assertEqual(kind_of({"title": "IndiGo flight 1234 to Goa (ABC12X)", "location": ""}), "other")

    def test_read_writes_the_shared_file(self):
        self.outlook([ev("MKTG-A", at(24, 10, 15), at(24, 12, 15), "LT 6"),
                      ev("Mock interview", at(24, 19), at(24, 20), organizer="Club", show_as="busy"),
                      ev("Gone", at(24, 9), at(24, 10), show_as="cancelled")])
        doc = json.loads(self.out.read_text(encoding="utf-8"))
        self.assertEqual(doc["source"], "outlook-web")
        self.assertEqual(doc["read_at"], NOW.isoformat(timespec="seconds"))
        self.assertEqual([(e["title"], e["kind"]) for e in doc["events"]], [("MKTG-A", "class"), ("Mock interview", "other")])
        self.assertEqual(set(doc["events"][0]), {"title", "start", "end", "location", "all_day", "kind", "show_as"})
        self.assertEqual(doc["events"][0]["start"], "2026-11-24T10:15:00+05:30")
        self.assertEqual(self.bridge.calls, [2])              # 14 days = two weeks
        self.assertEqual(self.g.owacal.status()["result"], "ok")

    def test_reads_once_per_slot(self):
        self.outlook([])
        self.assertEqual(self.bridge.calls, [2])              # the first start reads at once
        for t in (at(22, 11), at(22, 13, 29)):
            self.g.owacal.maybe_start(t)
        self.assertEqual(len(self.bridge.calls), 1)
        self.g.owacal.maybe_start(at(22, 13, 30))             # the 13:30 slot
        self.g.owacal.maybe_start(at(22, 18))
        self.assertEqual(len(self.bridge.calls), 2)
        self.g.owacal.maybe_start(at(23, 7, 31))              # next morning
        self.assertEqual(len(self.bridge.calls), 3)

    def test_waits_for_the_bridge(self):
        self.outlook([], online=False)
        self.assertEqual(self.bridge.calls, [])
        self.bridge._online = True
        self.g.owacal.maybe_start(at(22, 10, 5))
        self.assertEqual(self.bridge.calls, [2])

    def test_old_bridge_degrades_quietly(self):
        self.outlook([], error="refused: op not allowed: calendar")
        st = self.g.owacal.status()
        self.assertEqual(st["result"], "old_bridge")
        self.assertFalse(self.out.exists())
        self.g.owacal.maybe_start(at(22, 10, 30))             # no retry until the next slot
        self.assertEqual(len(self.bridge.calls), 1)
        t = self.task("Submit medical", priority="P1", due="2026-11-23")
        self.replan()                                         # booking still works without the Outlook calendar
        self.assertEqual(self.span(t)[0], at(22, 18))
        self.bridge.hello = {"version": "1.4.0"}              # he reloaded the extension: read at once
        self.bridge.error = None
        self.g.owacal.maybe_start(at(22, 10, 40))
        self.assertEqual(len(self.bridge.calls), 2)
        self.assertEqual(self.g.owacal.status()["result"], "ok")
        self.g.owacal.maybe_start(at(22, 10, 45))             # and then only at the next slot again
        self.assertEqual(len(self.bridge.calls), 2)

    def test_timeout_retries_once_after_20_min(self):
        self.outlook([], error="timeout: the calendar did not appear", signed_in=None)
        self.assertEqual(self.g.owacal.status()["result"], "failed")
        self.g.owacal.maybe_start(at(22, 10, 10))
        self.assertEqual(len(self.bridge.calls), 1)
        self.g.owacal.maybe_start(at(22, 10, 21))
        self.assertEqual(len(self.bridge.calls), 2)
        self.g.owacal.maybe_start(at(22, 11, 0))              # the retry failed too: wait for 13:30
        self.assertEqual(len(self.bridge.calls), 2)

    def test_previous_events_kept_when_a_read_fails(self):
        self.outlook([ev("MKTG-A", at(22, 18), at(22, 19), "LT 6")])
        self.bridge.error = "needs sign-in"
        self.bridge.signed_in = False
        self.g.owacal.maybe_start(at(22, 13, 30))
        self.assertEqual(self.g.owacal.status()["result"], "signed_out")
        self.assertEqual(len(self.g.owacal.events()), 1)

    def test_fixture_labels_end_to_end(self):
        """The labels saved from his Outlook, parsed by the bridge's own parser (node), then classified here."""
        import shutil
        import subprocess
        node = shutil.which("node")
        if not node:
            self.skipTest("node not installed")
        lib = (ROOT.parent / "_shared" / "portal-bridge" / "lib.js").as_uri()
        script = (f"import('{lib}').then(m => {{ const f = JSON.parse(require('fs').readFileSync(process.argv[1], 'utf8'));"
                  f" console.log(JSON.stringify(m.parseCalendar(f.labels))); }})")
        out = subprocess.run([node, "-e", script, str(FIX)], capture_output=True, text=True, encoding="utf-8", timeout=60)
        self.assertEqual(out.returncode, 0, out.stderr)
        events = owacal.clean(json.loads(out.stdout), TZ)
        kinds = {e["title"]: e["kind"] for e in events}
        for code in ("FINC-A", "OPER-A", "MKTG-A", "ACCT-A"):
            self.assertEqual(kinds[code], "class", code)
        self.assertEqual(kinds["Interview :- Example Co (Design, Research)"], "other")
        self.assertEqual(kinds["Team photo at the main building"], "other")


if __name__ == "__main__":
    unittest.main()
