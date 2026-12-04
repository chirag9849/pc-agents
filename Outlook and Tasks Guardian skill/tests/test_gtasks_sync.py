"""2026-11-24 regression: the owner tapped Done on "Ashrut bill split" on the website; Guardian said "(also in Google
Tasks)" but Google never got it. Cause: google_token.json had a stray "}" (two threads refreshed the token at once),
every Google call failed, and complete() swallowed the error. Now: the token file is written atomically and repaired
on read; a Google change that fails is queued (kv gtasks_outbox) and retried every cycle; the website reply says what
really happened; and a Google Tasks problem pings the owner after 30 min."""
from __future__ import annotations

import json
import tempfile
import threading
import unittest
from datetime import timedelta
from pathlib import Path
from unittest import mock

from test_owner import NOW, Base

from guardian import gtasks


class TokenFile(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "google_token.json"
        p = mock.patch.object(gtasks, "TOKEN", self.path)
        p.start()
        self.addCleanup(p.stop)

    def test_torn_file_is_repaired_not_signed_out(self):
        tok = {"access_token": "a", "refresh_token": "r", "expires_at": 9e12, "scope": "s"}
        self.path.write_text(json.dumps(tok) + "}", encoding="utf-8")       # what we found on 24 Nov
        self.assertEqual(gtasks.read_token(), tok)
        self.assertEqual(json.loads(self.path.read_text(encoding="utf-8")), tok)   # file fixed on disk

    def test_unreadable_file_is_none(self):
        self.path.write_text("{oops", encoding="utf-8")
        self.assertIsNone(gtasks.read_token())

    def test_parallel_writes_never_tear(self):
        def w(i):
            for _ in range(50):
                gtasks.write_token({"access_token": "x" * (i * 7 + 1), "refresh_token": "r", "expires_at": 1})
        ts = [threading.Thread(target=w, args=(i,)) for i in range(6)]
        [t.start() for t in ts]
        [t.join() for t in ts]
        json.loads(self.path.read_text(encoding="utf-8"))                   # always one whole JSON object


class BrokenGTasks:
    def __init__(self):
        self.ok, self.completed, self.dues = False, [], []

    def connected(self):
        return True

    def tasks(self, since=None):
        if not self.ok:
            raise RuntimeError("Tasks GET: 401")
        return []

    def complete(self, list_id, task_id):
        if not self.ok:
            raise RuntimeError("connection reset")
        self.completed.append(task_id)

    def set_due(self, list_id, task_id, due):
        if not self.ok:
            raise RuntimeError("connection reset")
        self.dues.append((task_id, due))


class Outbox(Base):
    def setUp(self):
        super().setUp()
        self.g.gtasks = self.gt = BrokenGTasks()

    def test_done_is_honest_queued_and_retried(self):
        t = self.task("Ashrut bill split")
        code, r = self.act(f"task:{t['id']}", "done")
        self.assertEqual(code, 200)
        self.assertNotIn("also in Google Tasks", r["detail"])
        self.assertIn("didn't take it yet", r["detail"])
        self.assertEqual(self.store.task(t["id"])["status"], "done")        # done here at once
        box = self.store.get("gtasks_outbox")
        self.assertEqual([(x["op"], x["gid"]) for x in box], [("complete", "s-Ashrut bill split")])
        self.g.flush_gtasks_outbox(NOW)                                      # still failing: kept, tries counted
        self.assertEqual(self.store.get("gtasks_outbox")[0]["tries"], 2)
        self.gt.ok = True
        self.g.flush_gtasks_outbox(NOW)
        self.assertEqual(self.gt.completed, ["s-Ashrut bill split"])
        self.assertEqual(self.store.get("gtasks_outbox"), [])

    def test_done_when_google_works(self):
        self.gt.ok = True
        t = self.task("Essay")
        self.assertIn("also in Google Tasks", self.act(f"task:{t['id']}", "done")[1]["detail"])
        self.assertFalse(self.store.get("gtasks_outbox"))

    def test_due_queued_newest_wins(self):
        t = self.task("Yearbook")
        self.act(f"task:{t['id']}", "due", date="2026-11-23")
        self.act(f"task:{t['id']}", "due", date="2026-11-25")
        box = self.store.get("gtasks_outbox")
        self.assertEqual([x["args"]["due"] for x in box], ["2026-11-25"])
        self.gt.ok = True
        self.g.flush_gtasks_outbox(NOW)
        self.assertEqual(self.gt.dues, [("s-Yearbook", "2026-11-25")])

    def _checks(self, start_min, end_min, every=2):
        for m in range(start_min, end_min + 1, every):
            self.g.gtasks_health(NOW + timedelta(minutes=m))

    def _alarms(self):
        return [p for p in self.pushes if p[1].get("title") == "Google Tasks not syncing"]

    def test_one_alarm_per_outage_after_30_awake_minutes(self):
        """design note: "just have them given to me once"."""
        t = self.task("Ashrut bill split")
        self.act(f"task:{t['id']}", "done")
        self._checks(0, 20)
        self.assertFalse(self._alarms())
        self._checks(22, 40)                                             # 30+ awake minutes: one ping (PC + phone)
        self.assertEqual(len([p for p in self._alarms() if p[0] == "pc"]), 1)
        self.assertIn("Ashrut bill split", self._alarms()[0][1]["body"])
        self._checks(42, 60 * 30)                                        # the outage goes on for a day: no more
        self.assertEqual(len([p for p in self._alarms() if p[0] == "pc"]), 1)

    def test_sleep_does_not_count(self):
        """A PC that sleeps (gaps of 10+ min between checks) never trips the alarm on waking up."""
        self.g.gtasks_health(NOW)
        for h in (1, 2):                                                 # two 10-min wake-ups, 3 h apart
            self._checks(h * 180, h * 180 + 10)
        self.assertFalse(self._alarms())                                 # 3+ hours off, only ~20 awake minutes
        self._checks(3 * 180, 3 * 180 + 14)                              # 30+ awake minutes in all: one ping
        self.assertEqual(len([p for p in self._alarms() if p[0] == "pc"]), 1)

    def test_back_in_sync_ends_outage_quietly_then_new_outage_pings_again(self):
        self._checks(0, 40)
        self.assertEqual(len([p for p in self._alarms() if p[0] == "pc"]), 1)
        self.gt.ok = True
        n = len(self.pushes)
        self.g.sync_gtasks(NOW + timedelta(minutes=42))
        self.g.gtasks_health(NOW + timedelta(minutes=42))
        self.assertIsNone(self.store.get("gtasks_outage"))
        self.assertEqual(len(self.pushes), n)                            # no "back in sync" ping
        self.gt.ok = False
        self._checks(44, 90)
        self.assertEqual(len([p for p in self._alarms() if p[0] == "pc"]), 2)

    def test_sync_success_no_alarm(self):
        self.gt.ok = True
        for m in range(0, 60, 2):
            self.g.sync_gtasks(NOW + timedelta(minutes=m))
            self.g.gtasks_health(NOW + timedelta(minutes=m))
        self.assertFalse(self._alarms())

if __name__ == "__main__":
    unittest.main()
