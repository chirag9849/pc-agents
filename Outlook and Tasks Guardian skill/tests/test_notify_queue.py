"""A ping from another agent returns at once and is sent by the outbox thread (2026-12-04), and two processes can
write guardian.db at once.

Run:  .venv\\Scripts\\python.exe -m unittest tests.test_notify_queue -v   (in the Guardian folder)

Fake ntfy and pop-up, fake ledger and notes, temp database, fixed clock: nothing real is pinged or written."""
from __future__ import annotations

import sqlite3
import sys
import tempfile
import threading
import time
import unittest
from datetime import timedelta
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from guardian import hub, notify  # noqa: E402
from guardian.outbox import Sender  # noqa: E402
from guardian.store import Store, open_db  # noqa: E402
from tests import test_owner as T  # noqa: E402

PING = {"agent": "placement", "key": "new:job-1", "tag": "New role", "title": "Northbridge", "body": "Fit high"}


class Queue(T.Base):
    def setUp(self):
        super().setUp()
        self.phone_error = ""
        self.phone_ok = True
        self.phone_gate = None                     # an Event: the fake ntfy waits for it (a slow phone push)

        def ntfy(n, c):
            if self.phone_gate is not None:
                self.phone_gate.wait(10)
            notify._tl.error = self.phone_error
            self.pushes.append(("phone", n))
            return self.phone_ok
        p = mock.patch.object(notify, "ntfy", ntfy)
        p.start()
        self.patches.append(p)
        self.sender = Sender(self.g, drain_s=5).start()

    def tearDown(self):
        self.sender.stop()
        super().tearDown()

    def phones(self):
        return [n for ch, n in self.pushes if ch == "phone"]

    def test_returns_fast_while_a_cycle_holds_the_lock_then_sends_once(self):
        held, release = threading.Event(), threading.Event()

        def cycle():                                # a fake cycle: holds the lock until released ("30 s")
            with self.g.lock:
                held.set()
                release.wait(30)
        th = threading.Thread(target=cycle, daemon=True)
        th.start()
        self.assertTrue(held.wait(5))
        t0 = time.monotonic()
        r = hub.agent_notify(self.g, dict(PING))
        took = time.monotonic() - t0
        self.assertLess(took, 0.5)
        self.assertEqual((r["ok"], r["sent"], r["queued"]), (True, True, True))
        self.assertTrue(self.sender.wait_idle(5))   # delivered while the cycle still holds g.lock
        release.set()
        th.join(5)
        self.assertEqual([ch for ch, _ in self.pushes], ["pc", "phone"])
        line = self.ledger.lines[-1]
        self.assertEqual((line["agent"], line["channels"], line["ref"]), ("placement", ["popup", "phone"], "agent:placement:new:job-1"))

    def test_slow_phone_push_does_not_slow_the_request(self):
        self.phone_gate = threading.Event()
        t0 = time.monotonic()
        r = hub.agent_notify(self.g, dict(PING))
        self.assertLess(time.monotonic() - t0, 0.5)
        self.assertTrue(r["queued"])
        self.assertFalse(self.sender.wait_idle(0.1))     # still being sent
        self.phone_gate.set()
        self.assertTrue(self.sender.wait_idle(5))

    def test_retry_of_the_same_ping_sends_nothing_new(self):
        r1 = hub.agent_notify(self.g, dict(PING))
        r2 = hub.agent_notify(self.g, dict(PING))          # the client timed out and posted again, at once
        self.assertTrue(self.sender.wait_idle(5))
        r3 = hub.agent_notify(self.g, dict(PING))          # and again after it was sent
        self.assertEqual((r1["sent"], r2["reason"], r3["reason"]), (True, "duplicate", "duplicate"))
        self.assertEqual(len(self.phones()), 1)
        self.assertEqual(len(self.ledger.lines), 1)

    def test_two_requests_at_the_same_moment_send_once(self):
        out = []
        ts = [threading.Thread(target=lambda: out.append(hub.agent_notify(self.g, dict(PING)))) for _ in range(6)]
        [t.start() for t in ts]
        [t.join(5) for t in ts]
        self.assertTrue(self.sender.wait_idle(5))
        self.assertEqual(sorted(r.get("reason", "sent") for r in out), ["duplicate"] * 5 + ["sent"])
        self.assertEqual(len(self.phones()), 1)

    def test_phone_failure_is_in_the_ledger_and_the_log(self):
        self.phone_ok, self.phone_error = False, "ConnectTimeout"
        hub.agent_notify(self.g, dict(PING))
        self.assertTrue(self.sender.wait_idle(5))
        line = self.ledger.lines[-1]
        self.assertEqual(line["channels"], ["popup"])
        self.assertIn("Phone push failed: ConnectTimeout", line["detail"])
        self.assertTrue(any("Phone push failed (ConnectTimeout)" in a["text"] for a in self.store.activity()))
        self.assertTrue(self.store.was_sent("agent:placement:new:job-1"))      # not sent again by a retry
        self.assertEqual(hub.agent_notify(self.g, dict(PING))["reason"], "duplicate")

    def test_ntfy_not_configured_is_not_called_a_failure(self):
        self.phone_ok, self.phone_error = False, "not configured"
        hub.agent_notify(self.g, dict(PING))
        self.assertTrue(self.sender.wait_idle(5))
        self.assertNotIn("failed", self.ledger.lines[-1]["detail"])

    def test_order_per_agent_is_kept(self):
        for i in range(5):
            hub.agent_notify(self.g, dict(PING, key=f"k{i}", title=f"T{i}"))
        self.assertTrue(self.sender.wait_idle(5))
        self.assertEqual([n["title"] for n in self.phones()], [f"T{i}" for i in range(5)])

    def test_queue_drains_on_stop(self):
        self.phone_gate = threading.Event()
        for i in range(3):
            hub.agent_notify(self.g, dict(PING, key=f"k{i}", title=f"T{i}"))
        threading.Timer(0.2, self.phone_gate.set).start()
        self.sender.stop()                                  # waits for the three
        self.assertEqual(len(self.phones()), 3)
        self.assertEqual(self.store.outbox_pending(), [])

    def test_ping_accepted_but_not_sent_before_a_stop_goes_out_at_next_start(self):
        self.sender.stop()                                  # the service stops
        r = hub.agent_notify(self.g, dict(PING))            # a request that races the stop: accepted, kept
        self.assertTrue(r["ok"])
        self.assertEqual(len(self.phones()), 0)
        self.assertEqual(len(self.store.outbox_pending()), 1)
        self.clock.t = T.NOW + timedelta(minutes=30)
        self.sender = Sender(self.g, drain_s=5).start()     # the next start
        self.assertTrue(self.sender.wait_idle(5))
        self.assertEqual(len(self.phones()), 1)
        self.assertEqual(self.store.outbox_pending(), [])
        self.assertIn("Sent late", self.ledger.lines[-1]["detail"])
        self.assertEqual(hub.agent_notify(self.g, dict(PING))["reason"], "duplicate")

    def test_quiet_hours_mute_and_snooze_still_decide_before_the_queue(self):
        self.clock.t = T.NOW.replace(hour=3)
        self.assertEqual(hub.agent_notify(self.g, dict(PING))["reason"], "quiet hours: held until morning")
        self.assertEqual(self.store.outbox_pending(), [])
        self.notes.mutes.add("role:m")
        r = hub.agent_notify(self.g, dict(PING, key="m", ref="role:m"))
        self.assertEqual(r["reason"], "muted by the owner")
        self.assertEqual(self.store.outbox_pending(), [])
        self.assertEqual(self.sender.wait_idle(1), True)
        self.assertEqual(self.phones(), [])

    def test_held_pings_go_through_the_queue_when_quiet_hours_end(self):
        self.clock.t = T.NOW.replace(hour=3)
        hub.agent_notify(self.g, dict(PING))
        hub.flush_held(self.g, T.NOW.replace(hour=9))
        self.assertTrue(self.sender.wait_idle(5))
        self.assertEqual(len(self.phones()), 1)


class TwoProcesses(unittest.TestCase):
    def test_settings_of_every_connection(self):
        with tempfile.TemporaryDirectory() as d:
            db = open_db(Path(d) / "g.db")
            self.assertEqual(db.execute("PRAGMA journal_mode").fetchone()[0], "wal")
            self.assertEqual(db.execute("PRAGMA busy_timeout").fetchone()[0], 30000)
            db.close()

    def test_a_second_connection_writes_while_the_service_commits_in_bursts(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "g.db"
            service = Store(path)                           # the running service
            stop, errors = threading.Event(), []

            def burst():
                i = 0
                while not stop.is_set():
                    try:
                        for _ in range(20):                  # per-row commits, like a sync
                            i += 1
                            service.put(f"k{i % 50}", {"i": i})
                    except Exception as e:                  # noqa: BLE001
                        errors.append(e)
            th = threading.Thread(target=burst, daemon=True)
            th.start()
            try:
                other = Store(path)                         # `python -m guardian connect google`
                for i in range(60):
                    other.put("google_account", f"{i} lists")
                    self.assertEqual(other.get("google_account"), f"{i} lists")
            except sqlite3.OperationalError as e:
                self.fail(f"database is locked: {e}")
            finally:
                stop.set()
                th.join(5)
            self.assertEqual(errors, [])
            self.assertEqual(service.get("google_account"), "59 lists")
            service.close(); other.close()                  # Windows cannot remove an open database file

    def test_a_writer_holding_the_lock_does_not_stop_a_reader_and_the_waiting_writer_gets_in(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "g.db"
            a, b = Store(path), Store(path)
            a.put("x", 1)
            a.db.execute("BEGIN IMMEDIATE")
            a.db.execute("INSERT OR REPLACE INTO kv VALUES('x','2')")
            self.assertEqual(b.get("x"), 1)                 # WAL: a reader is not blocked by the open write
            threading.Timer(0.5, a.db.commit).start()
            t0 = time.monotonic()
            b.put("y", 3)                                   # waits for the writer instead of raising
            self.assertGreater(time.monotonic() - t0, 0.3)
            self.assertEqual((b.get("x"), b.get("y")), (2, 3))
            a.close(); b.close()


if __name__ == "__main__":
    unittest.main()
