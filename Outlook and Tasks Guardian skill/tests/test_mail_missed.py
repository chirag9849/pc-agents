"""Regression tests for the 2026-11-23 complaint: "It didn't ping me anything today... important emails... going to
'other'". Bugs found that day:

1. A row Outlook listed late (received 17:08, first in the list after the 17:31 read) was older than
   "last read - 15 min" at the next read and was dropped for good, never triaged.
2. Triage rated every mail of the day "not important" (course session swap, elective registration update,
   a recruiter's application update): the prompt only counted mail with an explicit ask in the preview.
3. Graph mode still had skip_other_inbox on: Outlook's "Other" box mail got no Claude call.
4. Nothing sent the missed ones: catch_up_mail re-judges them and sends ONE combined ping.

Run:  .venv\\Scripts\\python.exe -m unittest discover -s tests   (in the Guardian folder)"""
from __future__ import annotations

import sys
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from guardian import triage as triage_mod  # noqa: E402
from guardian.triage import Triage  # noqa: E402
from test_owamail import TZ, Base, FakeBridge, ok, row  # noqa: E402

from guardian import config as _cfg
_C = _cfg.college()
DOM, PL, LMS = _C["domain"], _C["placement_office"], _C["lms_sender"]
TT = _C["timetable_sender_prefix"] + "_main@" + DOM


MON = datetime(2026, 11, 23, 17, 31, tzinfo=TZ)           # Monday


class JudgeTriage:
    """Says important for course / recruiter mail, like the fixed prompt should."""
    live = True

    def __init__(self):
        self.calls = []

    def mail(self, m, now_iso, open_tasks=None):
        self.calls.append(m)
        imp = any(w in m["subject"] for w in ("Session Swap", "Group Formation", "Elective"))
        return {"important": imp, "category": "action" if imp else "fyi", "priority": "P2" if imp else "P3",
                "reason": "Course change for you." if imp else "", "task_title": "", "est_min": 0, "deadline": "",
                "duplicate_of": "", "how": "claude"}

    def estimate(self, tasks, today):
        return {}


class MailBase(Base):
    def setUp(self):
        super().setUp()
        self.clock.t = MON

    def guardian(self, owa):
        g = super().guardian(owa)
        g.triage = self.triage = JudgeTriage()
        return g


class TestLateRows(MailBase):
    def test_row_listed_late_is_still_triaged(self):
        """17:31 read lists only 17:10; the 18:00 read lists 17:08 too (now before 'last read - 15 min')."""
        a = row("cA", "Mon 23/11/2026 17:10", "Request for Event Volunteers")
        b = row("cB", "Mon 23/11/2026 17:08", "ACCT_T8: Group Formation Update", frm=LMS)
        self.store.put("owa_last_read", (MON - timedelta(minutes=30)).isoformat(timespec="seconds"))
        bridge = FakeBridge(ok([a]))
        o = self.owa(bridge)
        g = self.guardian(o)
        g.sync_mail(self.clock())
        self.assertEqual([m["subject"] for m in self.triage.calls], [a["subject"]])
        self.clock.t = MON.replace(hour=18, minute=1)
        bridge.results = [ok([a, b])]
        g.sync_mail(self.clock())
        self.assertEqual([m["subject"] for m in self.triage.calls], [a["subject"], b["subject"]])
        self.assertEqual(len(self.store._all("SELECT id FROM mail")), 2)
        self.clock.t = MON.replace(hour=18, minute=31)    # listed again: seen, never judged twice
        bridge.results = [ok([a, b])]
        g.sync_mail(self.clock())
        self.assertEqual(len(self.triage.calls), 2)
        self.assertEqual(sum(1 for p in self.pushes if p[0] == "phone"), 1)   # one ping, for the course mail

    def test_older_than_a_day_or_before_first_read_is_not_new(self):
        old = row("cO", "Sun 22/11/2026 09:00", "Old elective note")
        early = row("cE", "Mon 23/11/2026 01:00", "Elective before the first read")
        bridge = FakeBridge(ok([]))
        o = self.owa(bridge)
        g = self.guardian(o)
        self.clock.t = MON.replace(hour=20, minute=0)     # first read: only the last 18 h (from 02:00)
        g.sync_mail(self.clock())
        self.clock.t = MON.replace(hour=20, minute=31)
        bridge.results = [ok([old, early])]
        g.sync_mail(self.clock())
        self.assertEqual(self.triage.calls, [])

    def test_unpinned_mail_is_not_new(self):
        pinned = row("cP", "", "Session Swap pinned thread", flags="Pinned")
        unpinned = row("cP", "Mon 23/11/2026 16:00", "Session Swap pinned thread")
        self.store.put("owa_last_read", (MON - timedelta(minutes=30)).isoformat(timespec="seconds"))
        bridge = FakeBridge(ok([pinned]))
        o = self.owa(bridge)
        g = self.guardian(o)
        g.sync_mail(self.clock())
        self.clock.t = MON.replace(hour=18, minute=1)
        bridge.results = [ok([unpinned])]
        g.sync_mail(self.clock())
        self.assertEqual(self.triage.calls, [])


class TestOtherBox(MailBase):
    def test_graph_other_box_is_judged_by_default(self):
        g = self.guardian(None)
        m = {"id": "g1", "received": MON, "sender": "Prof", "sender_addr": "prof@" + DOM,
             "subject": "MKTG_T8: Session Swap (4 & 5)", "body": "", "link": "", "focused": False}
        v = g.judge_mail(MON, m)
        self.assertTrue(v["important"])
        self.assertEqual(len(self.triage.calls), 1)


class TestTriagePrompt(unittest.TestCase):
    def test_prompt_counts_course_and_recruiter_mail_and_other_box(self):
        s = triage_mod.SYSTEM.format(about="", **triage_mod._school())
        for words in ("NOT a signal", LMS, "electives", "recruiter", "group formation",
                      "<owner_feedback>"):
            self.assertIn(words, s)
        self.assertNotIn("true only if the owner must act", s)

    def test_owner_feedback_goes_to_claude_outside_the_email(self):
        t = Triage.__new__(Triage)
        t.cfg, t.about, t.client, t.calls = {"max_body_chars": 500, "model": "m", "effort": "low"}, "", object(), 0
        seen = {}

        def ask(system, user, schema, **kw):
            seen["user"] = user
            return {"important": True, "category": "action", "priority": "P2", "reason": "r", "task_title": "",
                    "est_min": 0, "deadline": "", "duplicate_of": ""}

        t._ask = ask
        m = {"sender": "x", "sender_addr": "x@y.z", "received": MON, "subject": "s", "body": "b",
             "owner_feedback": "<owner_feedback>\n- NOT important: from goIndiGo\n</owner_feedback>"}
        t.mail(m, MON.isoformat())
        self.assertIn("</email>\n<owner_feedback>", seen["user"])

    def test_keyword_fallback_flags_course_and_placement_words(self):
        for subj in ("MKTG_T8: Session Swap (4 & 5)", "Application Shortlisted - Northbridge Bank",
                     "Elective Courses Update After Phase 2"):
            v = Triage._mail_fallback({"subject": subj, "body": ""})
            self.assertTrue(v["important"], subj)
        self.assertFalse(Triage._mail_fallback({"subject": "Food festival at the food court", "body": ""})["important"])


class TestFeedbackAndCatchUp(MailBase):
    def _mail(self, mid, subject, received, **kw):
        m = dict(id=mid, received=received.isoformat(timespec="seconds"), sender="S", subject=subject, important=0,
                 label="fyi", priority="P3", reason="", deadline="", task_id=None, link="https://o/", how="claude",
                 org="College", sender_addr="s@" + DOM, preview="text", conv=mid)
        m.update(kw)
        self.store.add_mail(**m)

    def test_feedback_block_lists_his_verdicts(self):
        g = self.guardian(None)
        self._mail("f1", "Your Revised IndiGo Itinerary", MON, feedback="not important", sender="goIndiGo")
        self._mail("f2", "Shortlist <b>", MON, feedback="made a task")
        self._mail("f3", "Untouched", MON)
        fb = g.mail_feedback({"id": "new"})
        self.assertIn("NOT important: from goIndiGo", fb)
        self.assertIn("important (he made a task of it)", fb)
        self.assertNotIn("Untouched", fb)
        self.assertNotIn("<b>", fb)                       # mail text can't open or close tags in the prompt
        g.judge_mail(MON, {"id": "n1", "received": MON, "sender": "goIndiGo", "subject": "Flight changed",
                           "body": "", "link": ""})
        self.assertIn("goIndiGo", self.triage.calls[-1]["owner_feedback"])

    def test_catch_up_sends_one_combined_ping(self):
        g = self.guardian(None)
        day = MON.replace(hour=9)
        self._mail("c1", "MKTG_T8: Session Swap (4 & 5)", day.replace(hour=9, minute=7))
        self._mail("c2", "Elective Courses Update After Phase 2", day.replace(hour=12, minute=53))
        self._mail("c3", "Food Festival", day.replace(hour=11, minute=31))
        self._mail("c4", "Elective thing he already rated", day.replace(hour=10), feedback="not important")
        rows = self.store._all("SELECT * FROM mail")
        msgs = [dict(r, received=datetime.fromisoformat(r["received"]), body=r["preview"]) for r in rows]
        missed = {"id": "c5", "received": MON.replace(hour=17, minute=8), "sender": "Test Sender (via College)",
                  "sender_addr": LMS, "subject": "ACCT_T8: Group Formation Update", "body": "",
                  "link": "https://o/", "conv": "c5", "org": "College"}
        out = g.catch_up_mail(MON, msgs + [missed])
        self.assertEqual(out["important"], 3)
        self.assertTrue(out["pinged"])
        self.assertEqual(len(self.triage.calls), 4)       # c4 (his own verdict) is not judged again
        phone = [n for ch, n in self.pushes if ch == "phone"]
        self.assertEqual(len(phone), 1)                   # ONE ping, not one per mail
        self.assertIn("3 important emails", phone[0]["title"])
        self.assertIn("Session Swap", phone[0]["body"])
        pings = [x for x in self.ledger.lines if x["kind"] == "ping"]
        self.assertEqual(len(pings), 1)
        self.assertNotIn("Swap", pings[0]["title"])       # the ledger is public: headline only
        self.assertEqual(self.store.mail_row("c5")["important"], 1)
        self.assertEqual(self.store.mail_row("c4")["feedback"], "not important")
        for mid in ("c1", "c2", "c5"):                    # never pinged again one by one
            self.assertTrue(self.store.was_sent(f"mail:{mid}"))
        again = g.catch_up_mail(MON + timedelta(minutes=5), msgs + [missed])
        self.assertEqual(again["important"], 0)
        self.assertEqual(len([n for ch, n in self.pushes if ch == "phone"]), 1)

    def test_queued_catch_up_runs_with_the_next_read_and_folds_its_rows_in(self):
        self._mail("c1", "MKTG_T8: Session Swap (4 & 5)", MON.replace(hour=9, minute=7))
        self._mail("y1", "Elective note from yesterday", MON.replace(day=22, hour=20))
        self.store.put("owa_last_read", (MON - timedelta(minutes=30)).isoformat(timespec="seconds"))
        self.store.put("mail_catchup", {"day": "2026-11-23", "at": MON.isoformat()})
        late = row("cL", "Mon 23/11/2026 17:08", "ACCT_T8: Group Formation Update", frm=LMS)
        o = self.owa(FakeBridge(ok([late])))
        g = self.guardian(o)
        g.sync_mail(self.clock())
        phone = [n for ch, n in self.pushes if ch == "phone"]
        self.assertEqual(len(phone), 1)
        self.assertIn("2 important emails", phone[0]["title"])
        self.assertEqual({m["subject"][:8] for m in self.triage.calls}, {"MKTG_T8:", "ACCT_T8:"})   # not yesterday's
        self.assertIsNone(self.store.get("mail_catchup"))
        self.assertEqual(self.store.get("mail_catchup_done")["important"], 2)
        self.clock.t = MON.replace(hour=18, minute=1)     # later reads are normal again
        g.sync_mail(self.clock())
        self.assertEqual(len([n for ch, n in self.pushes if ch == "phone"]), 1)


if __name__ == "__main__":
    unittest.main()
