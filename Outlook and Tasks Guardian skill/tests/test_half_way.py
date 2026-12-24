"""Second look, 22 Dec 2026: a task is never lost and never doubled when the network fails half way, what he does in
Google Tasks itself (delete, un-tick, move, new date) reaches Guardian, and a reminder he asked for always goes out.

The real GTasks class runs against an in-memory stand-in for the Tasks API (its rules taken from Google's reference:
deleted tasks are left out unless showDeleted is asked for, dates have no time). No network, a temp database.

Run:  .venv\\Scripts\\python.exe -m unittest tests.test_half_way -v   (in the Guardian folder)"""
from __future__ import annotations

import unittest
from datetime import timedelta

from test_owner import NOW, Base, msg

from guardian.gtasks import GTasks


class Google(GTasks):
    """The Tasks API in memory. `drop` = "before" (the request never arrives), "after" (Google did it, the answer is
    lost) or a status code; `only` limits that to one HTTP method."""

    def __init__(self, cfg, tz, clock):
        super().__init__(cfg, tz)
        self.clock, self.drop, self.only, self.n, self.log = clock, None, None, 0, []
        self.L = {"L1": "My Tasks", "AG": "From my agents", "L2": "Work"}
        self.T = {}                                   # id -> {"list", ...the API's own fields}

    def connected(self):
        return True

    def live(self, title=None):
        return [t for t in self.T.values() if not t.get("deleted") and (title is None or t["title"] == title)]

    def put(self, title, lst="L1", **f):
        self.n += 1
        t = dict({"id": f"gid{self.n}", "list": lst, "title": title, "status": "needsAction", "position": f"{self.n:020d}",
                  "updated": self.stamp()}, **f)
        self.T[t["id"]] = t
        return t

    def stamp(self):
        from guardian.gtasks import UTC
        return self.clock().astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.000Z")

    def _req(self, method, path, params=None, json=None, **kw):
        hit = self.drop and (not self.only or method == self.only)
        if hit and self.drop == "before":
            raise ConnectionError("no network")
        if hit and isinstance(self.drop, int):
            raise RuntimeError(f"Tasks {method} {path}: {self.drop} no")
        out = self._do(method, path, params or {}, json)
        if hit and self.drop == "after":
            raise ConnectionError("read timed out")
        return out

    def _do(self, method, path, p, body):
        self.log.append((method, path))
        bits = path.strip("/").split("/")
        if bits[0] == "users":
            return {"items": [{"id": k, "title": v} for k, v in self.L.items()]}
        lst = "L1" if bits[1] == "@default" else bits[1]
        if len(bits) == 3:
            if method == "POST":
                return dict(self.put(body["title"], lst, **{k: v for k, v in body.items() if k != "title"},
                                     **({"parent": p["parent"]} if p.get("parent") else {})))
            rows = [t for t in self.T.values() if t["list"] == lst and (not t.get("deleted") or p.get("showDeleted") == "true")
                    and (not p.get("updatedMin") or t["updated"] >= p["updatedMin"])]
            return {"items": [dict(t) for t in rows]}
        t = self.T.get(bits[3])
        if not t or t["list"] != lst or (t.get("deleted") and method != "GET"):
            raise RuntimeError(f"Tasks {method} {path}: 404 not found")
        if method == "PATCH":
            t.update({k: v for k, v in body.items()}, updated=self.stamp())
        elif method == "DELETE":
            t.update(deleted=True, updated=self.stamp())
        return dict(t)


class Half(Base):
    def setUp(self):
        super().setUp()
        self.g.gtasks = self.gt = Google(self.cfg, NOW.tzinfo, self.clock)
        self.cfg["google"]["client_secret_file"] = "x"

    def tick(self, minutes=2):
        """One Guardian cycle, `minutes` later."""
        self.clock.t = self.clock.t + timedelta(minutes=minutes)
        self.g.cycle()

    def open_(self, title):
        return [t for t in self.store.tasks("status!='done'") if t["title"] == title]

    def popups(self, title):
        return [n for where, n in self.pushes if where == "pc" and n["title"] == title]


class AddTask(Half):
    def add(self, title="Buy milk", **a):
        return self.act("task:new", "addtask", task=title, req=a.pop("req", "abcdefgh"), **a)

    def test_no_network_keeps_the_task_and_sends_it_later(self):
        self.tick()
        self.gt.drop = "before"
        code, r = self.add(date="2026-11-23", time="15:00")
        self.assertEqual(code, 200)
        self.assertIn("retries", r["detail"])
        self.assertEqual(len(self.open_("Buy milk")), 1)
        self.tick()
        self.gt.drop = None
        self.tick()
        self.tick()
        self.assertEqual(len(self.gt.live("Buy milk")), 1)
        row, = self.open_("Buy milk")
        self.assertEqual((row["source"], row["source_id"]), ("gtasks", self.gt.live("Buy milk")[0]["id"]))
        self.assertEqual(row["due"], "2026-11-23T15:00:00+05:30")
        self.assertEqual(self.store.get("gtasks_outbox"), [])

    def test_answer_lost_never_doubles(self):
        self.tick()
        self.gt.drop, self.gt.only = "after", "POST"       # Google made it; we never heard
        self.add()
        self.gt.drop = None
        self.tick()
        self.tick(61)
        self.assertEqual(len(self.gt.live("Buy milk")), 1)
        self.assertEqual(len(self.open_("Buy milk")), 1)

    def test_answer_lost_then_done_before_google_is_back(self):
        self.tick()
        self.gt.drop, self.gt.only = "after", "POST"
        _, r = self.add()
        self.assertEqual(self.act(r["task_ref"], "donetask", done=True)[0], 200)
        self.gt.drop = None
        self.tick()
        self.tick(61)
        self.assertEqual([t["status"] for t in self.gt.live("Buy milk")], ["completed"])
        self.assertEqual(self.open_("Buy milk"), [])

    def test_edited_while_waiting(self):
        self.tick()
        self.gt.drop, self.gt.only = "after", "POST"
        _, r = self.add()
        self.act(r["task_ref"], "edittask", task="Buy oat milk")
        self.gt.drop = None
        self.tick()
        self.tick(61)
        self.assertEqual([t["title"] for t in self.gt.live()], ["Buy oat milk"])
        self.assertEqual(len(self.store.tasks("status!='done'")), 1)

    def test_an_older_task_with_the_same_name_is_not_taken_for_it(self):
        self.gt.put("Buy milk")
        self.tick()
        self.gt.drop = "before"
        self.add()
        self.gt.drop = None
        self.tick()
        self.assertEqual(len(self.gt.live("Buy milk")), 2)
        self.assertEqual(len(self.open_("Buy milk")), 2)

    def test_publisher_sends_the_same_request_twice(self):
        """ask_agent gives up after 60 s while a long cycle holds the lock, then sends the tap again."""
        self.tick()
        a = self.add(req="qwertyui")
        b = self.add(req="qwertyui")
        self.assertEqual(a[1]["task_ref"], b[1]["task_ref"])
        self.assertEqual(len(self.gt.live("Buy milk")), 1)

    def test_google_refuses_it_outright(self):
        self.tick()
        self.gt.drop, self.gt.only = 400, "POST"
        code, r = self.add()
        self.assertEqual(code, 400)
        self.assertEqual(self.open_("Buy milk"), [])


class MailTask(Half):
    def test_mail_task_reaches_google_after_a_failure_once(self):
        for how in ("before", "after"):
            with self.subTest(how):
                self.tick()
                self.gt.drop, self.gt.only = how, "POST"
                self.src.q = [msg(f"m-{how}", "Deadline tomorrow")]
                self.triage.mail = lambda m, *a: {"important": True, "category": "deadline", "priority": "P1", "reason": "r",
                    "task_title": f"Form {how}", "est_min": 30, "deadline": "2026-11-23", "duplicate_of": "", "how": "claude"}
                self.tick()
                self.gt.drop = None
                self.tick()
                self.tick(61)
                self.assertEqual(len(self.gt.live(f"Form {how}")), 1)
                row, = self.open_(f"Form {how}")
                self.assertEqual(row["gtask_id"], self.gt.live(f"Form {how}")[0]["id"])


class HisOwnChanges(Half):
    def test_deleted_in_google_tasks_goes_here_too(self):
        g = self.gt.put("Old errand")
        self.gt.put("Keep me")
        self.tick()
        g["deleted"] = True
        self.tick(61)
        self.assertEqual(self.open_("Old errand"), [])
        self.assertEqual(len(self.open_("Keep me")), 1)

    def test_a_list_missing_one_task_is_not_a_delete(self):
        """Google still has it when asked for by id: nothing is closed."""
        self.gt.put("Keep me")
        self.tick()
        real = self.gt.tasks
        self.gt.tasks = lambda since=None: [t for t in real(since) if t["title"] != "Keep me"]
        self.tick(61)
        self.assertEqual(len(self.open_("Keep me")), 1)

    def test_unticked_in_google_tasks_opens_it_again(self):
        g = self.gt.put("Essay")
        self.tick()
        g.update(status="completed", updated=self.gt.stamp())
        self.tick()
        self.assertEqual(self.open_("Essay"), [])
        self.clock.t += timedelta(minutes=5)
        g.update(status="needsAction", updated=self.gt.stamp())
        self.tick()
        self.assertEqual(len(self.open_("Essay")), 1)

    def test_done_here_and_waiting_for_google_stays_done(self):
        self.gt.put("Essay")
        self.tick()
        row, = self.open_("Essay")
        self.gt.drop, self.gt.only = "before", "PATCH"
        self.act(f"task:{row['id']}", "done")
        self.tick()
        self.tick(61)
        self.assertEqual(self.open_("Essay"), [])

    def test_moved_to_another_list_with_a_new_id_keeps_his_settings(self):
        g = self.gt.put("Essay", notes="2 pages")
        self.tick()
        row, = self.open_("Essay")
        self.store.update_task(row["id"], NOW, priority="P1", book=1)
        self.gt.T.pop(g["id"])
        self.gt.put("Essay", "L2", notes="2 pages")
        self.tick(61)
        now, = self.open_("Essay")
        self.assertEqual((now["id"], now["priority"], now["list_id"]), (row["id"], "P1", "L2"))

    def test_new_date_in_google_moves_the_reminder(self):
        self.tick()
        self.act("task:new", "addtask", task="Pay fee", date="2026-11-24", req="zxcvbnmq")
        g, = self.gt.live("Pay fee")
        g.update(due="2026-11-23T00:00:00.000Z", updated=self.gt.stamp())
        self.tick()
        self.clock.t = NOW.replace(day=23, hour=8, minute=56)
        self.g.cycle()
        self.assertEqual(len(self.popups("Pay fee")), 1, "reminded on the new day")

    def test_tomorrow_on_the_homepage_moves_the_reminder(self):
        self.tick()
        self.act("task:new", "addtask", task="Pay fee", date="2026-11-23", req="zxcvbnmq")
        row, = self.open_("Pay fee")
        self.act(f"task:{row['id']}", "due", date="2026-11-24")
        for day, want in ((23, 0), (24, 1)):
            self.clock.t = NOW.replace(day=day, hour=8, minute=56)
            self.g.cycle()
            self.assertEqual(len(self.popups("Pay fee")), want, day)

    def test_a_date_in_his_note_survives_the_next_full_read(self):
        self.gt.put("Pay fee")
        self.tick()
        row, = self.open_("Pay fee")
        self.act(f"task:{row['id']}", "note", text="28 Nov please")
        self.tick(61)
        self.assertEqual(self.open_("Pay fee")[0]["due"], "2026-11-28")
        self.assertEqual(self.gt.live("Pay fee")[0]["due"][:10], "2026-11-28")

    def test_a_timed_edit_waiting_for_google_is_not_undone_by_the_read(self):
        self.gt.put("Pay fee", due="2026-11-24T00:00:00.000Z")
        self.tick()
        row, = self.open_("Pay fee")
        self.gt.drop, self.gt.only = 503, "PATCH"
        self.act(f"task:{row['id']}", "edittask", date="2026-11-25", time="16:00")
        self.tick(61)
        self.assertEqual(self.open_("Pay fee")[0]["due"], "2026-11-25T16:00:00+05:30")
        self.gt.drop = None
        self.tick()
        self.tick(61)
        self.assertEqual(self.open_("Pay fee")[0]["due"], "2026-11-25T16:00:00+05:30")
        self.assertEqual(self.gt.live("Pay fee")[0]["due"][:10], "2026-11-25")

    def test_a_change_for_a_task_google_no_longer_has_does_not_wait_for_ever(self):
        """It kept the outbox full, so the "not syncing" alarm could never fire again."""
        g = self.gt.put("Gone")
        self.tick()
        row, = self.open_("Gone")
        self.gt.T.pop(g["id"])
        self.act(f"task:{row['id']}", "done")
        for _ in range(6):
            self.tick()
        self.assertEqual(self.store.get("gtasks_outbox"), [])


class Reminders(Half):
    def test_a_reminder_he_asked_for_inside_quiet_hours_goes_out(self):
        self.tick()
        self.act("task:new", "addtask", task="Leave for airport", date="2026-11-23", time="06:30", req="zxcvbnmq")
        self.clock.t = NOW.replace(day=23, hour=6, minute=20)
        for _ in range(8):
            self.tick()
        self.assertEqual(len(self.popups("Leave for airport")), 1)


class OddMail(Half):
    def test_half_an_emoji_does_not_stop_the_mail_after_it(self):
        self.src.q = [msg("a", "Deadline \ud83d", when=NOW - timedelta(minutes=9)), msg("b", "Deadline: form")]
        self.tick()
        self.assertTrue(self.store.seen_mail("a"))
        self.assertTrue(self.store.seen_mail("b"))
        self.assertNotIn("outlook", self.g.errors)

    def test_a_deadline_that_is_no_date_does_not_break_planning(self):
        from guardian.triage import clean_deadline
        self.assertEqual(clean_deadline("Friday 5 pm"), "")
        self.assertEqual(clean_deadline("2026-11-23"), "2026-11-23")
        self.assertEqual(clean_deadline("2026-11-23T09:30:00Z"), "2026-11-23T15:00:00+05:30")
        self.assertEqual(clean_deadline("2026-11-23T15:00"), "2026-11-23T15:00:00+05:30")

    def test_an_estimate_claude_left_out_is_not_asked_again_every_cycle(self):
        from guardian.triage import Triage
        t = Triage({"claude": self.cfg["claude"], "general": self.cfg["general"]})
        t.client, asked = object(), []
        t._ask = lambda *a, **k: asked.append(1) or {"tasks": [{"id": "one", "est_min": 20, "priority": "P2", "why": ""}]}
        got = t.estimate([{"id": "one", "title": "A"}, {"id": "two", "title": "B"}], "2026-11-22")
        self.assertEqual(sorted(got), ["one", "two"])


if __name__ == "__main__":
    unittest.main()
