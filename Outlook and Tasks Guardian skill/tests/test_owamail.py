"""Outlook through the owner's Brave (guardian/owamail.py) + the mail privacy rules (2026-11-21).

Run:  .venv\\Scripts\\python.exe -m unittest tests.test_owamail -v   (in the Guardian folder)

Fake bridge, fixed clock, temp database, fake ledger, fake pop-up / phone: nothing real is read,
sent or written."""
from __future__ import annotations

import copy
import importlib.util
import json
import sys
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest import mock
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from guardian import config, engine, notify  # noqa: E402
from guardian.engine import Guardian  # noqa: E402
from guardian.owamail import OwaMail, find_when, parse_when, sender_org  # noqa: E402
from guardian.store import Store  # noqa: E402

from guardian import config as _cfg
_C = _cfg.college()
DOM, PL, LMS = _C["domain"], _C["placement_office"], _C["lms_sender"]
TT = _C["timetable_sender_prefix"] + "_main@" + DOM


TZ = ZoneInfo("Asia/Kolkata")
SAT = datetime(2026, 11, 21, 12, 5, tzinfo=TZ)            # Saturday
SUBJECT = "Northbridge Bank | Application Registration and Online Assessment"


def ok(rows):
    return SimpleNamespace(ok=True, signed_in=True, error=None, status=200,
                           body=json.dumps({"rows": rows, "boxes": 2, "url": "https://outlook.cloud.microsoft/mail/"}))


SIGNED_OUT = SimpleNamespace(ok=False, signed_in=False, error="needs sign-in", status=0, body="")
NO_ANSWER = SimpleNamespace(ok=False, signed_in=None, status=0, body="",
                            error="timeout: the Portal Bridge extension didn't answer (is the browser open?)")


def row(conv, when, subject="Hello", box="Focused", sender="Someone", frm="", preview="Some text", **kw):
    r = dict(conv=conv, box=box, sender=sender, subject=subject, when=when, preview=preview, **{"from": frm},
             unread=True, flags="Unread", aria=f"Unread {sender} {subject} {when} {preview}")
    r.update(kw)
    return r


SC = row("AAQkSC1", "Fri 22:48", SUBJECT, box="Other", sender="Careers Team", frm=PL,
         preview="Dear students, register by 22 Nov 23:59 and take the online assessment.")


class FakeBridge:
    def __init__(self, *results):
        self.results, self.calls, self.up = list(results), 0, True

    def online(self, within_s=180):
        return self.up

    def mail(self, timeout=200):
        self.calls += 1
        return self.results.pop(0) if len(self.results) > 1 else self.results[0]


class Clock:
    def __init__(self, t):
        self.t = t

    def __call__(self):
        return self.t


class FakeTriage:
    live = True

    def __init__(self):
        self.calls = []

    def mail(self, m, now_iso, open_tasks=None):
        self.calls.append(m)
        imp = "Northbridge Bank" in m["subject"]
        return {"important": imp, "category": "deadline" if imp else "fyi", "priority": "P1" if imp else "P3",
                "reason": "Register and take the online assessment by 22 Nov 23:59." if imp else "",
                "task_title": "Register for Northbridge Bank assessment" if imp else "", "est_min": 30 if imp else 0,
                "deadline": "2026-11-22T23:59:00+05:30" if imp else "", "duplicate_of": "", "how": "claude"}

    def estimate(self, tasks, today):
        return {}


class FakeLedger:
    AGENTS = {}

    def __init__(self):
        self.lines = []

    def record(self, agent, kind, title, detail="", channels=(), outcome="", ref="", **kw):
        self.lines.append({"agent": agent, "kind": kind, "title": title, "detail": detail, "channels": list(channels),
                           "outcome": outcome, "ref": ref})


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.tmp.name) / "g.db")
        self.cfg = copy.deepcopy(config.DEFAULTS)
        self.cfg["notify"]["ntfy_topic"] = "test-topic-not-real"
        self.clock = Clock(SAT)
        self.ledger = FakeLedger()
        self.pushes = []
        self.patches = [mock.patch.object(engine, "_ledger", self.ledger),
                        mock.patch.object(notify, "popup", lambda n, c: self.pushes.append(("pc", n)) or True),
                        mock.patch.object(notify, "ntfy", lambda n, c: self.pushes.append(("phone", n)) or True)]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self.store.db.close()
        self.tmp.cleanup()

    def owa(self, bridge, store=None):
        self.sleeps = []
        return OwaMail(self.cfg, TZ, store or self.store, bridge, self.clock, sleep=self.sleeps.append, background=False)

    def guardian(self, owa):
        self.triage = FakeTriage()
        g = Guardian(self.cfg, self.store, None, None, self.triage, self.clock, dry=False)
        g.owa = owa
        return g


class TestParsing(unittest.TestCase):
    def test_when_forms(self):
        cases = {
            "Sat 21/11/2026 09:14": (datetime(2026, 11, 21, 9, 14, tzinfo=TZ), True),
            "21/11/2026 09:14": (datetime(2026, 11, 21, 9, 14, tzinfo=TZ), True),
            "09:14": (datetime(2026, 11, 21, 9, 14, tzinfo=TZ), True),
            "Fri 22:48": (datetime(2026, 11, 20, 22, 48, tzinfo=TZ), True),
            "Sat 10:00": (datetime(2026, 11, 14, 10, 0, tzinfo=TZ), True),        # same weekday = a week ago
            "Mon 08:30": (datetime(2026, 11, 16, 8, 30, tzinfo=TZ), True),
            "Tue 17/11": (datetime(2026, 11, 17, tzinfo=TZ), False),               # date only: old
            "17/11/2026": (datetime(2026, 11, 17, tzinfo=TZ), False),
            "23:50": (datetime(2026, 11, 20, 23, 50, tzinfo=TZ), True),            # later than now = yesterday
            "9:05 AM": (datetime(2026, 11, 21, 9, 5, tzinfo=TZ), True),
        }
        for s, want in cases.items():
            self.assertEqual(parse_when(s, SAT), want, s)
        for bad in ("", "Pinned", "yesterday-ish", "31/02/2026 10:00"):
            self.assertEqual(parse_when(bad, SAT), (None, False), bad)

    def test_december_date_in_january_is_last_year(self):
        jan = datetime(2027, 1, 3, 10, 0, tzinfo=TZ)
        self.assertEqual(parse_when("Tue 29/12", jan)[0].year, 2026)

    def test_time_from_aria_not_from_preview(self):
        aria = "Pinned Unread Careers Team Interview at 10:00 slots Fri 22:48 Test starts at 18:00 sharp"
        self.assertEqual(find_when(aria, "Test starts at 18:00 sharp"), "Fri 22:48")
        self.assertEqual(find_when("Pinned Someone Hello 09:14 body 11:00", "body 11:00"), "09:14")

    def test_sender_org(self):
        self.assertEqual(sender_org("Careers Team", PL), _C["name"] + " placements")
        self.assertEqual(sender_org("Exam cell", "exams@" + DOM).lower(), DOM.split(".")[0])
        self.assertEqual(sender_org("SC Campus", "campus@mail.northbridgebank.example"), "Northbridgebank")
        self.assertEqual(sender_org("Friend", "friend@gmail.com"), "")
        self.assertEqual(sender_org("No address", ""), "")
        self.assertEqual(sender_org("x", "a@b.iitb.ac.in"), "IITB")


class TestSlots(Base):
    def test_slot_hours(self):
        o = self.owa(FakeBridge(ok([])))
        self.assertIsNone(o.slot(SAT.replace(hour=7, minute=59)))
        self.assertEqual(o.slot(SAT.replace(hour=8, minute=0)), "2026-11-21 08:00")
        self.assertEqual(o.slot(SAT.replace(hour=12, minute=29)), "2026-11-21 12:00")
        self.assertEqual(o.slot(SAT.replace(hour=23, minute=45)), "2026-11-21 23:30")

    def test_once_per_slot_and_restart_does_not_reread(self):
        b = FakeBridge(ok([]))
        o = self.owa(b)
        o.new_mail()
        o.new_mail()
        self.assertEqual(b.calls, 1)
        o2 = self.owa(b)                                  # service restarted, same database, same slot
        o2.new_mail()
        self.assertEqual(b.calls, 1)
        self.clock.t = SAT.replace(hour=12, minute=31)    # next slot
        o2.new_mail()
        self.assertEqual(b.calls, 2)

    def test_no_read_before_8_or_while_bridge_offline(self):
        b = FakeBridge(ok([]))
        self.clock.t = SAT.replace(hour=7, minute=40)
        o = self.owa(b)
        o.new_mail()
        self.assertEqual(b.calls, 0)
        self.clock.t = SAT.replace(hour=8, minute=5)
        b.up = False
        o.new_mail()
        self.assertEqual(b.calls, 0)
        self.assertIsNone(self.store.get("owa_slot"))     # the slot waits for the bridge
        b.up = True
        o.new_mail()
        self.assertEqual(b.calls, 1)


class TestRows(Base):
    def test_first_run_only_last_18h(self):
        rows = [SC, row("old1", "Fri 09:00", "Old notice"), row("old2", "Tue 17/11", "Older"),
                row("pin", "", "", aria="Pinned Someone Pinned thing"), row("today", "11:40", "Today mail")]
        msgs = self.owa(FakeBridge(ok(rows))).new_mail()
        got = {m["subject"] for m in msgs}
        self.assertEqual(got, {SUBJECT, "Today mail"})    # Fri 22:48 is inside 18 h of Sat 12:05
        sc = next(m for m in msgs if m["subject"] == SUBJECT)
        self.assertEqual(sc["received"], datetime(2026, 11, 20, 22, 48, tzinfo=TZ))
        self.assertEqual(sc["id"], "owa:AAQkSC1|2026-11-20T22:48")
        self.assertEqual(sc["body"], SC["preview"])
        self.assertEqual(sc["link"], "https://outlook.cloud.microsoft/mail/")

    def test_pinned_old_thread_with_a_time_in_its_text_is_never_new(self):
        """22 Nov: a pinned Northbridge thread from Thu 5 Nov ("first-round interviews ... tomorrow", times in the text)
        had no time of its own; a time guessed from its label made it look new and gave a wrong P1 ping."""
        pinned = row("northbridge", "", "Northbridge Ventures - Shortlists", flags="Collapsed Has attachments Pinned",
                     aria="Collapsed Has attachments Pinned Alex P Northbridge Ventures - Shortlists Thu 05/11 "
                          "Hi All, first-round interviews tomorrow from 11:30 to 12:00",
                     preview="Hi All, first-round interviews tomorrow from 11:30 to 12:00")
        no_time = row("nt", "", "Some subject", aria="Someone Some subject 11:50 text")
        pinned_timed = row("pt", "11:50", "Pinned but timed", flags="Pinned")
        msgs = self.owa(FakeBridge(ok([pinned, no_time, pinned_timed, row("today", "11:40", "Today mail")]))).new_mail()
        self.assertEqual([m["subject"] for m in msgs], ["Today mail"])

    def test_thread_reply_is_new_but_date_format_change_is_not(self):
        b = FakeBridge(ok([row("c1", "11:40", "Thread")]), ok([row("c1", "11:40", "Thread"), row("c2", "12:20", "x")]),
                       ok([row("c1", "12:50", "Thread"), row("c2", "12:20", "x")]))
        o = self.owa(b)
        g = self.guardian(o)
        g.sync_mail(self.clock())
        self.clock.t = SAT.replace(hour=12, minute=35)
        g.sync_mail(self.clock())                         # c1 unchanged: seen, not triaged again
        self.assertEqual([m["subject"] for m in self.triage.calls], ["Thread", "x"])
        self.clock.t = SAT.replace(hour=13, minute=2)
        g.sync_mail(self.clock())                         # a reply in c1: its time changed -> new message
        self.assertEqual([m["id"] for m in self.triage.calls][-1], "owa:c1|2026-11-21T12:50")
        self.assertEqual(len(self.triage.calls), 3)
        # tomorrow the list shows "Sat 11:40" for the same mail: the same id, so never re-triaged
        sun = SAT + timedelta(days=1)
        self.assertEqual(o.to_msg(row("c1", "Sat 11:40"), sun)["id"], "owa:c1|2026-11-21T11:40")
        self.assertEqual(o.to_msg(row("c1", "Sat 21/11/2026 11:40"), sun)["id"], "owa:c1|2026-11-21T11:40")

    def test_other_box_rows_kept_and_triaged(self):
        o = self.owa(FakeBridge(ok([SC])))
        g = self.guardian(o)
        self.assertFalse(self.cfg["outlook"]["skip_other_inbox"])   # off since 2026-11-23: Other is no signal
        g.sync_mail(self.clock())
        self.assertEqual(len(self.triage.calls), 1)       # not dropped as "Other inbox"
        self.assertTrue(self.triage.calls[0]["focused"])
        self.assertEqual(self.triage.calls[0]["box"], "Other")

    def test_cost_cap_and_promo_filter(self):
        rows = [row(f"p{i}", f"11:{i:02d}", f"Big sale {i}% off", sender="Shop", frm=f"deals@shop{i}.com") for i in range(15)]
        rows += [row(f"n{i}", f"10:{i:02d}", f"Note {i}") for i in range(45)]
        rows.append(SC)
        o = self.owa(FakeBridge(ok(rows)))
        g = self.guardian(o)
        g.sync_mail(self.clock())
        self.assertLessEqual(len(self.triage.calls), 40)
        self.assertIn(SUBJECT, [m["subject"] for m in self.triage.calls])   # placement mail always gets Claude
        hows = {r["how"] for r in self.store._all("SELECT how FROM mail")}
        self.assertTrue({"prefilter", "keywords (cap)", "claude"} <= hows)
        self.assertEqual(len(self.store._all("SELECT id FROM mail")), 61)


class TestSignIn(Base):
    def test_signed_out_retries_once_then_one_ping_a_day(self):
        b = FakeBridge(SIGNED_OUT)
        o = self.owa(b)
        g = self.guardian(o)
        g.sync_mail(self.clock())
        self.assertEqual(b.calls, 2)                      # one retry...
        self.assertEqual(self.sleeps, [180])              # ...after 3 minutes
        pings = [n for _, n in self.pushes if n["title"] == "Outlook needs you to sign in again"]
        self.assertEqual(len(pings), 2)                   # one notification on PC + phone
        self.assertEqual(pings[0]["ref"], "owa-signin-2026-11-21")
        self.clock.t = SAT.replace(hour=12, minute=35)    # next slot, still signed out: no second ping
        g.sync_mail(self.clock())
        self.assertEqual(b.calls, 4)
        self.assertEqual(len([1 for _, n in self.pushes if "sign in again" in n["title"]]), 2)
        self.assertEqual(g.owa.status()["result"], "signed_out")

    def test_headless_never_retries_and_pauses(self):
        """2026-11-21: Microsoft asks for phone approval in the headless reader; a retry would send another
        approval request, so it pauses reads until the owner signs in (owa-signin clears owa_paused)."""
        b = FakeBridge(SIGNED_OUT, SIGNED_OUT)
        b.no_signin_retry = True
        o = self.owa(b)
        g = self.guardian(o)
        g.sync_mail(self.clock())
        self.assertEqual(b.calls, 1)
        self.assertEqual(self.sleeps, [])
        self.assertTrue(self.store.get("owa_paused"))
        self.clock.t = SAT.replace(hour=12, minute=35)
        g.sync_mail(self.clock())
        self.assertEqual(b.calls, 1)                      # paused: no new read, no new approval request
        self.assertEqual(len([1 for _, n in self.pushes if "sign in again" in n["title"]]), 2)

    def test_signed_out_then_back_after_retry(self):
        b = FakeBridge(SIGNED_OUT, ok([SC]))
        o = self.owa(b)
        g = self.guardian(o)
        g.sync_mail(self.clock())
        self.assertEqual(b.calls, 2)
        self.assertFalse([n for _, n in self.pushes if "sign in again" in n["title"]])
        self.assertEqual(len(self.triage.calls), 1)

    def test_no_answer_is_not_signed_out(self):
        b = FakeBridge(NO_ANSWER)
        o = self.owa(b)
        g = self.guardian(o)
        g.sync_mail(self.clock())
        self.assertEqual(b.calls, 1)                      # no sign-in retry
        self.assertFalse(self.pushes)
        self.assertEqual(o.status()["result"], "no_answer")
        from guardian import state
        conn = next(c for c in state.build(g, self.clock())["connections"] if c["id"] == "outlook")
        self.assertEqual(conn["status"], "waiting")


class TestPrivacy(Base):
    def test_ledger_has_no_subject_but_the_ping_does(self):
        o = self.owa(FakeBridge(ok([SC])))
        g = self.guardian(o)
        g.sync_mail(self.clock())
        self.assertTrue(self.ledger.lines)
        for ln in self.ledger.lines:
            blob = f"{ln['title']} {ln['detail']}"
            for secret in ("Northbridge Bank |", "Application Registration", "Careers Team", PL, "Dear students"):
                self.assertNotIn(secret, blob, ln)
        mail = [ln for ln in self.ledger.lines if ln["kind"] == "mail"]
        self.assertEqual(mail[0]["title"], "Important email from " + _C["name"] + " placements")
        self.assertEqual(mail[0]["detail"], "")
        ping = [ln for ln in self.ledger.lines if ln["kind"] == "ping"]
        self.assertEqual(ping[0]["title"], "Important email from " + _C["name"] + " placements")
        self.assertEqual(ping[0]["detail"], "")
        task = [ln for ln in self.ledger.lines if ln["kind"] == "task"]
        self.assertEqual(task[0]["title"], "Register for Northbridge Bank assessment")   # tasks stay visible
        phone = [n for ch, n in self.pushes if ch == "phone"]
        self.assertEqual(phone[0]["title"], SUBJECT)                 # his phone gets the full subject
        self.assertIn("online assessment", phone[0]["body"])
        acts = " ".join(a["text"] for a in self.store.activity(20))
        self.assertNotIn("Application Registration", acts)
        self.assertNotIn("Careers Team", acts)
        self.assertIn("Outlook read via browser: 1 rows, 1 new, 1 important", acts)

    def test_quiet_hours_hold_mail_ping(self):
        self.clock.t = SAT.replace(hour=23, minute=40)
        late = row("c9", "23:10", "Northbridge Bank reminder", sender="Careers Team", frm=PL)
        o = self.owa(FakeBridge(ok([late])))
        g = self.guardian(o)
        with mock.patch.object(self.triage, "mail", lambda m, n, t=None: dict(FakeTriage().mail(m, n), deadline="2026-11-24")):
            g.sync_mail(self.clock())
        self.assertFalse(self.pushes)                    # held, not lost
        self.assertEqual(len(self.store.get("held_notices")), 1)

    def test_publisher_public_state(self):
        self.skipTest("the site publisher (_shared/cloud) is not in this copy"); spec = None
        pub = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(pub)
        o = self.owa(FakeBridge(ok([SC])))
        g = self.guardian(o)
        g.sync_mail(self.clock())
        from guardian import state
        st = json.loads(json.dumps(state.build(g, self.clock()), default=str))
        self.assertEqual(st["mail"][0]["subject"], SUBJECT)          # local dashboard keeps it
        out = json.dumps(pub.scrub(pub.public_state("guardian", st)))
        for secret in ("Application Registration", "Careers Team", "online assessment by", "outlook.cloud.microsoft"):
            self.assertNotIn(secret, out)
        m = pub.public_state("guardian", st)["mail"][0]
        self.assertEqual(set(m), {"received", "important", "label", "priority", "sender_org", "handled", "pinned"})
        # a design rule (site login, 2026-11-21): visitors see a blurred mask where the org and task titles were;
        # the owner sees them after signing in (the full copy keeps them)
        self.assertTrue(m["sender_org"].startswith("⁣"))
        self.assertNotIn(_C["name"] + " placements", out)
        self.assertNotIn("Register for Northbridge Bank assessment", out)
        full, _ = pub.site_state("guardian", st)
        self.assertEqual(full["mail"][0]["subject"], SUBJECT)
        self.assertIs(pub.public_state("placement", {"mail": [1]})["mail"][0], 1)


if __name__ == "__main__":
    unittest.main()
