"""The lean mail prompt (guardian/lean.py): "shadow" (default) and "off" leave the call exactly as today; "on", each
mail carries only the open tasks that share words with it and his earlier verdicts on the same sender. Shadow
also records one numbers-only line per mail (no paid call, no text)."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from datetime import timedelta
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from guardian import config as _cfg, lean  # noqa: E402
from guardian.triage import Triage  # noqa: E402
import lean_set  # noqa: E402
from test_mail_missed import MON, MailBase, DOM  # noqa: E402
from test_owamail import FakeBridge, NO_ANSWER, ok, row  # noqa: E402


def user_message(m, tasks, **claude_cfg):
    t = Triage.__new__(Triage)
    t.cfg = dict({"max_body_chars": 500, "model": "m", "effort": "low"}, **claude_cfg)
    t.about, t.client, t.calls = "", object(), 0
    seen = {}
    t._ask = lambda system, user, schema, **kw: seen.update(user=user) or None
    t.mail(dict(m, received=MON), MON.isoformat(), tasks)
    return seen["user"]


class TestOffByDefault(unittest.TestCase):
    def test_default_is_shadow_and_modes(self):
        self.assertEqual(_cfg.DEFAULTS["claude"]["lean_prompt"], "shadow")
        self.assertEqual([lean.mode({"lean_prompt": v}) for v in ("shadow", "on", "off", True, False, "junk", "ON")],
                         ["shadow", "on", "off", "on", "off", "shadow", "on"])
        self.assertEqual(lean.mode({}), "shadow")

    def test_off_sends_every_task_exactly_as_before(self):
        tasks, m = lean_set.tasks(60), lean_set.MAILS[0]
        no_key = user_message(m, tasks)
        off = user_message(m, tasks, lean_prompt="off", lean_tasks=8)
        self.assertEqual(no_key, off)
        self.assertEqual(off.count("\n- id="), 60)
        want = "\n".join(f"- id={t['id']} | due=none | {t['title']}" for t in tasks)
        self.assertIn(f"<open_tasks>\n{want}\n</open_tasks>", off)


class TestShadow(unittest.TestCase):
    def run_one(self, m, tasks, verdict, mode="shadow"):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = Path(tmp.name) / "lean_shadow.jsonl"
        t = Triage.__new__(Triage)
        t.cfg = {"max_body_chars": 500, "model": "m", "effort": "low", "lean_prompt": mode}
        t.about, t.client, t.calls = "", object(), 0
        seen = []
        t._ask = lambda system, user, schema, **kw: seen.append(user) or dict(verdict)
        with mock.patch.object(lean, "SHADOW", path):
            out = t.mail(dict(m, received=MON), MON.isoformat(), tasks)
        rows = [json.loads(x) for x in path.read_text().splitlines()] if path.exists() else []
        return seen, out, rows

    def test_shadow_sends_the_full_list_and_records_numbers_only(self):
        tasks, m = lean_set.tasks(60), lean_set.MAILS[1]
        want = user_message(m, tasks, lean_prompt="off")
        seen, out, rows = self.run_one(m, tasks, {"important": True, "duplicate_of": "t1"})
        self.assertEqual(seen, [want])                          # byte for byte what "off" sends
        self.assertEqual(out["how"], "claude")
        self.assertEqual(len(rows), 1)
        r = rows[0]
        self.assertEqual((r["full"], r["named"], r["named_open"]), (60, True, True))
        self.assertLessEqual(r["short"], 8)
        self.assertGreater(r["saved_chars"], 0)
        self.assertIsInstance(r["named_in_short"], bool)
        self.assertEqual(set(r), {"at", "full", "short", "named", "named_open", "named_in_short", "how", "msg_chars",
                                  "saved_chars"})
        self.assertNotIn(m["subject"], json.dumps(r))

    def test_named_task_inside_the_short_list(self):
        tasks, m = lean_set.tasks(60), lean_set.MAILS[1]
        tid = next(t["id"] for t in tasks if "Halden Bank application" in t["title"])
        _, _, rows = self.run_one(m, tasks, {"important": True, "duplicate_of": tid})
        self.assertIs(rows[0]["named_in_short"], True)

    def test_no_task_named_and_made_up_id(self):
        tasks, m = lean_set.tasks(60), lean_set.MAILS[1]
        _, _, rows = self.run_one(m, tasks, {"important": False, "duplicate_of": ""})
        self.assertEqual((rows[0]["named"], rows[0]["named_in_short"]), (False, None))
        _, _, rows = self.run_one(m, tasks, {"important": True, "duplicate_of": "nope"})
        self.assertEqual((rows[0]["named_open"], rows[0]["named_in_short"]), (False, None))

    def test_off_and_on_record_nothing(self):
        tasks, m = lean_set.tasks(60), lean_set.MAILS[1]
        for mode in ("off", "on"):
            self.assertEqual(self.run_one(m, tasks, {"important": True, "duplicate_of": "t1"}, mode)[2], [])

    def test_no_tasks_records_nothing_and_unittest_never_writes_the_real_file(self):
        self.assertEqual(self.run_one(lean_set.MAILS[1], [], {"important": True})[2], [])
        before = lean.SHADOW.read_bytes() if lean.SHADOW.exists() else None   # the live Guardian keeps this file
        lean.shadow_record({}, [{"id": "a"}], [], {}, 1, 1, 0)         # the real path under unittest: skipped
        after = lean.SHADOW.read_bytes() if lean.SHADOW.exists() else None
        self.assertEqual(before, after)


class TestReport(unittest.TestCase):
    def test_numbers(self):
        import lean_report
        self.assertIn("no mail recorded", lean_report.report([]))
        rows = [{"at": "2026-12-05T10:00:00", "full": 40, "short": 6, "named_in_short": True, "msg_chars": 4000, "saved_chars": 3000},
                {"at": "2026-12-06T10:00:00", "full": 20, "short": 4, "named_in_short": False, "msg_chars": 2000, "saved_chars": 1000},
                {"at": "2026-12-06T11:00:00", "full": 20, "short": 0, "named_in_short": None, "msg_chars": 2000, "saved_chars": 1000}]
        txt = lean_report.report(rows)
        for want in ("3 mails", "inside the short list: 1 of 2 (50%)", "26.7 full, 3.3 in the short list", "62% of the message",
                     "misses (task named but not in the short list): 1"):
            self.assertIn(want, txt)


class TestVerdict(unittest.TestCase):
    def rows(self, n, days, hit_every=1, msg=4000, saved=3000):
        out = []
        for i in range(n):
            named = True if i % 3 == 0 else None
            if named and hit_every > 1 and (i // 3) % hit_every == 0:
                named = False
            out.append({"at": f"2026-12-{4 + i * days // n:02d}T10:00:00", "full": 30, "short": 4,
                        "named_in_short": named, "msg_chars": msg, "saved_chars": saved})
        return out

    def test_a_good_week_switches_on(self):
        import lean_report
        v, why = lean_report.verdict(self.rows(60, 7))
        self.assertEqual(v, "switch on")
        self.assertIn('lean_prompt = "on"', why)
        self.assertIn("Verdict: switch on", lean_report.report(self.rows(60, 7)))

    def test_too_early(self):
        import lean_report
        self.assertEqual(lean_report.verdict([])[0], "too early")
        self.assertEqual(lean_report.verdict(self.rows(60, 3))[0], "too early")     # 3 days
        self.assertEqual(lean_report.verdict(self.rows(20, 7))[0], "too early")     # few mails

    def test_misses_or_small_saving_keep_shadow(self):
        import lean_report
        v, why = lean_report.verdict(self.rows(60, 7, hit_every=4))                  # 1 in 4 named tasks missed
        self.assertEqual(v, "keep shadow")
        self.assertIn("held the named task", why)
        v, why = lean_report.verdict(self.rows(60, 7, saved=400))                    # 10% saved
        self.assertEqual(v, "keep shadow")
        self.assertIn("saves 10%", why)


class TestShortlist(unittest.TestCase):
    def test_on_sends_a_short_list_that_holds_the_task(self):
        tasks, m = lean_set.tasks(60), lean_set.MAILS[1]              # the bank's application form
        on = user_message(m, tasks, lean_prompt="on", lean_tasks=8)
        self.assertLessEqual(on.count("\n- id="), 8)
        self.assertIn("| Fill Halden Bank application form", on)
        self.assertLess(len(on), len(user_message(m, tasks)) / 2)

    def test_initials_match_their_long_form_both_ways(self):
        tasks = lean_set.tasks(60)
        got = {t["title"] for t in lean.shortlist(lean_set.MAILS[0], tasks, 3)}       # "online assessment" and "OA"
        self.assertIn("Northwind Capital OA", got)
        mail = {"sender": "X", "sender_addr": "x@x.example", "subject": "OA link", "body": ""}
        many = tasks + [{"id": "z", "due": None, "title": "Do the online assessment for Zed"}]
        self.assertIn("z", {t["id"] for t in lean.shortlist(mail, many, 3)})

    def test_keeps_order_and_never_grows_a_short_list(self):
        tasks = lean_set.tasks(60)
        out = lean.shortlist(lean_set.MAILS[2], tasks, 8)
        self.assertEqual([t["id"] for t in out], sorted((t["id"] for t in out), key=lambda i: int(i[1:])))
        few = lean_set.tasks(5)
        self.assertEqual(lean.shortlist(lean_set.MAILS[2], few, 8), few)              # 8 or fewer: all of them
        self.assertEqual(lean.shortlist(lean_set.MAILS[2], [], 8), [])

    def test_unrelated_mail_sends_few_tasks_and_none_is_fine(self):
        m = {"sender": "Zq", "sender_addr": "zq@zq.example", "subject": "Xylophone", "body": "Vuvuzela."}
        self.assertEqual(lean.shortlist(m, lean_set.tasks(60), 8), [])
        self.assertIn("<open_tasks>\n(none)\n</open_tasks>", user_message(m, lean_set.tasks(60), lean_prompt="on"))

    def test_recall_on_the_invented_set(self):
        tasks = lean_set.tasks(60)
        dups = [m for m in lean_set.MAILS if m["dup"] is not None]
        hit = sum(f"t{m['dup']}" in {t["id"] for t in lean.shortlist(m, tasks, 8)} for m in dups)
        self.assertGreaterEqual(hit, 28, f"{hit}/{len(dups)}")       # measured 28 of 31; the three misses share no word


class TestSameSender(unittest.TestCase):
    ROWS = [{"sender": "A", "sender_addr": "a@one.example", "subject": "1", "feedback": "not important"},
            {"sender": "B", "sender_addr": "b@one.example", "subject": "2", "feedback": "made a task"},
            {"sender": "C", "sender_addr": "c@two.example", "subject": "3", "feedback": "not important"},
            {"sender": "D", "sender_addr": "d@freemail.example.com", "subject": "4", "feedback": "not important"}]

    def test_same_address_first_then_same_domain(self):
        got = lean.same_sender(self.ROWS, {"sender_addr": "b@one.example"})
        self.assertEqual([r["subject"] for r in got], ["2", "1"])

    def test_free_mail_domains_are_not_a_sender(self):
        with mock.patch.object(lean, "FREE_MAIL", lean.FREE_MAIL | {"freemail", "example"}):    # a made-up free-mail provider
            self._free()

    def _free(self):
        self.assertEqual(lean.same_sender(self.ROWS, {"sender_addr": "other@freemail.example.com"}), [])
        self.assertEqual([r["subject"] for r in lean.same_sender(self.ROWS, {"sender_addr": "d@freemail.example.com"})], ["4"])


class TestFlowMailRead(MailBase):
    """The flow watchdog's "mail read" count is a finished read, not a Guardian cycle."""

    def ticks(self, bridge):
        g = self.guardian(self.owa(bridge))
        seen = []
        g._flow = lambda stage, n=1, part="": seen.append(stage)
        g.sync_mail(self.clock())
        return seen

    def test_only_a_finished_read_counts(self):
        a = row("cA", "Mon 23/11/2026 17:10", "Request for Event Volunteers")
        self.store.put("owa_last_read", (MON - timedelta(minutes=30)).isoformat(timespec="seconds"))
        self.assertIn("mail_read", self.ticks(FakeBridge(ok([a]))))
        self.assertNotIn("mail_read", self.ticks(FakeBridge(NO_ANSWER)))


class TestEngineFeedback(MailBase):
    def _mail(self, mid, subject, addr, **kw):
        m = dict(id=mid, received=MON.isoformat(timespec="seconds"), sender="S", subject=subject, important=0,
                 label="fyi", priority="P3", reason="", deadline="", task_id=None, link="https://o/", how="claude",
                 org="X", sender_addr=addr, preview="text", conv=mid)
        m.update(kw)
        self.store.add_mail(**m)

    def test_feedback_block_only_this_sender_when_on(self):
        g = self.guardian(None)
        self._mail("f1", "Itinerary changed", "no-reply@airline.example", feedback="not important")
        self._mail("f2", "Shortlist", "p@" + DOM, feedback="made a task")
        new = {"id": "new", "sender_addr": "no-reply@airline.example"}
        both = g.mail_feedback(new)
        self.assertIn("Itinerary", both)
        self.assertIn("Shortlist", both)                       # today: every recent verdict, any sender
        g.cfg["claude"]["lean_prompt"] = "on"
        try:
            only = g.mail_feedback(new)
            self.assertIn("Itinerary", only)
            self.assertNotIn("Shortlist", only)
            self.assertEqual(g.mail_feedback({"id": "n2", "sender_addr": "x@nobody.example"}), "")
        finally:
            g.cfg["claude"]["lean_prompt"] = "shadow"


if __name__ == "__main__":
    unittest.main()
