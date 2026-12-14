"""The task controls on his Guardian page (design note, _shared/OWNER_ACTIONS.md section 11):
addtask, edittask, donetask {done}, movetask, their argument rules, what reaches Google Tasks (fake), the outbox when
Google doesn't answer, the sync not undoing a "Not done", and the new fields in /api/state.

Run:  .venv\\Scripts\\python.exe -m unittest tests.test_task_controls -v   (in the Guardian folder)

A fake Google Tasks client records every call; no network, no real Google, a temp database, a fixed clock."""
from __future__ import annotations

import unittest

from test_owner import NOW, Base, FakeGTasks

from guardian import state


class ControlGTasks(FakeGTasks):
    def __init__(self):
        super().__init__()
        self.calls, self.fail, self.listing = [], False, []
        self.list_order = ["L1", "L2"]
        self.list_titles = {"L1": "My tasks", "L2": "Work"}

    def _do(self, *call):
        if self.fail:
            raise RuntimeError("Tasks PATCH: 503 down")
        self.calls.append(call)

    def add(self, title, notes="", due=None, list_id=None, parent=None):
        self._do("add", title, notes, due, list_id, parent)
        self.added.append(title)
        return list_id or "L1", f"g-{len(self.added)}"

    def reopen(self, list_id, task_id):
        self._do("reopen", list_id, task_id)

    def edit(self, list_id, task_id, **f):
        self._do("edit", list_id, task_id, f)

    def complete(self, list_id, task_id):
        self._do("complete", list_id, task_id)

    def move_to_list(self, src, gid, dst, copy_fallback=True):
        self._do("move_list", src, gid, dst, copy_fallback)
        return gid

    def tasks(self, since=None):
        return list(self.listing)


class Controls(Base):
    def setUp(self):
        super().setUp()
        self.g.gtasks = self.gt = ControlGTasks()
        self.store.put("gtasks_list_info", [{"id": "L1", "title": "My tasks"}, {"id": "L2", "title": "Work"}])

    def row(self, ref):
        return self.store.task(ref.split(":")[1])

    # ---------------------------------------------------------------- addtask
    def test_add_full_task_into_a_chosen_list(self):
        code, r = self.act("task:new", "addtask", task="Call Sam", date="2026-12-14", time="15:30",
                           notes="Bring the form\nand the ID", list="L2", req="abcdefgh")
        self.assertEqual((code, r["ok"], r["outcome"], r["title"]), (200, True, "task added", "Call Sam"))
        self.assertEqual(self.gt.calls, [("add", "Call Sam", "Bring the form\nand the ID", "2026-12-14T15:30:00+05:30", "L2", None)])
        row = self.row(r["task_ref"])
        self.assertEqual((row["list_id"], row["due"], row["source"]), ("L2", "2026-12-14T15:30:00+05:30", "gtasks"))
        self.assertIn("Work", r["detail"])
        res = self.store.get("task_results")
        self.assertEqual([(x["req"], x["ok"], x["ref"]) for x in res], [("abcdefgh", True, r["task_ref"])])

    def test_add_without_list_goes_to_his_default_not_the_agents_list(self):
        self.gt.agent_list_id = lambda: "AGENTS"
        self.act("task:new", "addtask", task="Buy milk")
        self.assertEqual(self.gt.calls[0][4], None)            # None = his default list (mirror_list / @default)

    def test_add_subtask_uses_the_parents_list_and_google_id(self):
        par = self.task("Write essay")                         # source gtasks, list L1, google id s-Write essay
        code, r = self.act("task:new", "addtask", task="Outline", parent=par["id"])
        self.assertEqual(code, 200, r)
        self.assertEqual(self.gt.calls[0], ("add", "Outline", "", None, "L1", "s-Write essay"))
        self.assertEqual(self.row(r["task_ref"])["parent"], "s-Write essay")

    def test_subtask_rules(self):
        par = self.task("Write essay")
        sub, _ = self.store.upsert_task(NOW, "gtasks", "gsub", title="Outline", list_id="L1", parent="s-Write essay")
        done = self.task("Old", status="done")
        loc, _ = self.store.upsert_task(NOW, "manual", "m-1", title="Local only")
        for parent, code in ((sub["id"], 409), (done["id"], 409), (loc["id"], 409), ("nope", 404)):
            self.assertEqual(self.act("task:new", "addtask", task="x", parent=parent)[0], code, parent)
        self.assertEqual(self.act("task:new", "addtask", task="x", parent=par["id"], list="L2")[0], 400)
        self.assertEqual(self.gt.calls, [])

    def test_add_refusals_never_reach_google(self):
        bad = [dict(task=""), dict(task="  "), dict(task="x" * 161), dict(task="a\nb"), dict(task="x", date="2026-02-30"),
               dict(task="x", date="14/12/2026"), dict(task="x", time="15:30"), dict(task="x", date="2026-12-14", time="25:00"),
               dict(task="x", date="2026-12-14", time="9:30"), dict(task="x", notes="n" * 1001), dict(task="x", list="NOPE"),
               dict(task="x", list="a b"), dict(task="x", extra=1), dict(task=5), dict(task="x", date="1999-01-01")]
        for a in bad:
            code, r = self.act("task:new", "addtask", **a)
            self.assertEqual(code, 400, a)
            self.assertIn("error", r)
        self.assertEqual(self.act("task:abc", "addtask", task="x")[0], 400)
        self.assertEqual(self.gt.calls, [])

    def test_add_without_google_is_a_local_task_and_a_list_is_refused(self):
        self.g.gtasks = None
        code, r = self.act("task:new", "addtask", task="Local one")
        self.assertEqual(code, 200)
        self.assertEqual(self.row(r["task_ref"])["source"], "manual")
        self.assertEqual(self.act("task:new", "addtask", task="x", list="L2")[0], 409)

    def test_refused_request_is_remembered_by_its_req(self):
        code, _ = self.act("task:new", "addtask", task="", req="zzzzzzzz")
        self.assertEqual(code, 400)
        (x,) = self.store.get("task_results")
        self.assertEqual((x["req"], x["ok"], x["outcome"]), ("zzzzzzzz", False, "refused"))
        self.act("task:new", "addtask", task="", req="BAD")       # a malformed req is never stored
        self.assertEqual(len(self.store.get("task_results")), 1)

    # ---------------------------------------------------------------- edittask
    def test_edit_title_date_time_notes(self):
        t = self.task("Essay", due="2026-12-01")
        code, r = self.act(f"task:{t['id']}", "edittask", task="Essay v2", date="2026-12-05", time="18:00", notes="2 pages")
        self.assertEqual((code, r["outcome"]), (200, "edited"))
        row = self.store.task(t["id"])
        self.assertEqual((row["title"], row["due"], row["notes"]), ("Essay v2", "2026-12-05T18:00:00+05:30", "2 pages"))
        self.assertEqual(self.gt.calls, [("edit", "L1", "s-Essay", {"title": "Essay v2", "notes": "2 pages", "due": "2026-12-05"})])

    def test_time_only_change_stays_local_because_google_keeps_the_date_only(self):
        t = self.task("Essay", due="2026-12-05")
        self.act(f"task:{t['id']}", "edittask", time="18:00")
        self.assertEqual(self.store.task(t["id"])["due"], "2026-12-05T18:00:00+05:30")
        self.assertEqual(self.gt.calls, [])

    def test_clear_date_clears_the_time_and_the_reminder(self):
        t = self.task("Essay", due="2026-12-05T18:00:00+05:30")
        self.store.put("requested_reminders", {t["id"]: "2026-12-05T18:00:00+05:30"})
        self.act(f"task:{t['id']}", "edittask", date="")
        self.assertIsNone(self.store.task(t["id"])["due"])
        self.assertEqual(self.store.get("requested_reminders"), {})
        self.assertEqual(self.gt.calls, [("edit", "L1", "s-Essay", {"due": None})])

    def test_a_new_due_moves_a_requested_reminder(self):
        t = self.task("Essay", due="2026-12-05")
        self.store.put("requested_reminders", {t["id"]: "2026-12-05"})
        self.act(f"task:{t['id']}", "edittask", date="2026-12-09")
        self.assertEqual(self.store.get("requested_reminders"), {t["id"]: "2026-12-09"})

    def test_edit_refusals_and_no_change(self):
        t = self.task("Essay", due="2026-12-05")
        ref = f"task:{t['id']}"
        for a in (dict(), dict(req="abcdefgh"), dict(task=""), dict(date="nope"), dict(time="7:00"), dict(foo=1), dict(notes="x" * 1001)):
            self.assertEqual(self.act(ref, "edittask", **a)[0], 400, a)
        self.store.update_task(t["id"], NOW, due=None)
        self.assertEqual(self.act(ref, "edittask", time="09:00")[0], 400)            # a time with no date
        self.assertEqual(self.gt.calls, [])
        code, r = self.act(ref, "edittask", task="Essay")
        self.assertEqual((code, r["outcome"]), (200, "no change"))
        self.assertEqual(self.act("task:missing", "edittask", task="x")[0], 404)

    def test_edit_when_google_is_down_is_queued_and_merged(self):
        t = self.task("Essay")
        self.gt.fail = True
        r = self.act(f"task:{t['id']}", "edittask", task="Essay 2")[1]
        self.assertIn("didn't take it yet", r["detail"])
        self.act(f"task:{t['id']}", "edittask", notes="more")
        (q,) = self.store.get("gtasks_outbox")
        self.assertEqual((q["op"], q["args"]), ("edit", {"title": "Essay 2", "notes": "more"}))
        self.gt.fail = False
        self.g.flush_gtasks_outbox(NOW)
        self.assertEqual(self.gt.calls, [("edit", "L1", "s-Essay", {"title": "Essay 2", "notes": "more"})])
        self.assertEqual(self.store.get("gtasks_outbox"), [])

    def test_edit_of_a_task_with_no_google_task_is_local(self):
        loc, _ = self.store.upsert_task(NOW, "manual", "m-1", title="Local only")
        r = self.act(f"task:{loc['id']}", "edittask", task="Local renamed")[1]
        self.assertEqual(r["outcome"], "edited")
        self.assertEqual(self.gt.calls, [])

    # ---------------------------------------------------------------- donetask
    def test_not_done_reopens_here_and_in_google(self):
        t = self.task("Pay fee")
        ref = f"task:{t['id']}"
        self.assertEqual(self.act(ref, "donetask", done=True)[1]["outcome"], "done")
        self.assertEqual(self.store.task(t["id"])["status"], "done")
        code, r = self.act(ref, "donetask", done=False)
        self.assertEqual((code, r["outcome"]), (200, "not done"))
        row = self.store.task(t["id"])
        self.assertEqual((row["status"], row["done_at"]), ("open", None))
        self.assertEqual(self.gt.calls[-1], ("reopen", "L1", "s-Pay fee"))
        self.assertEqual(self.act(ref, "donetask", done=False)[1]["detail"], "It was already open")

    def test_donetask_needs_a_real_boolean(self):
        t = self.task("Pay fee")
        for v in ("yes", 1, None):
            self.assertEqual(self.act(f"task:{t['id']}", "donetask", done=v)[0], 400)
        self.assertEqual(self.act(f"task:{t['id']}", "donetask")[0], 400)

    def test_queued_not_done_is_not_undone_by_the_next_sync(self):
        t = self.task("Pay fee")
        ref = f"task:{t['id']}"
        self.act(ref, "donetask", done=True)
        self.gt.fail = True
        self.act(ref, "donetask", done=False)                      # Google down: queued
        self.assertEqual([x["op"] for x in self.store.get("gtasks_outbox")], ["reopen"])
        self.gt.listing = [{"id": "s-Pay fee", "list_id": "L1", "list": "My tasks", "title": "Pay fee", "notes": "",
                            "due": None, "done": True, "deleted": False, "link": "", "position": "1", "parent": ""}]
        self.g.sync_gtasks(NOW)
        self.assertEqual(self.store.task(t["id"])["status"], "open")   # Google still says done: ignored for now
        self.gt.fail = False
        self.g.flush_gtasks_outbox(NOW)
        self.assertEqual(self.gt.calls[-1], ("reopen", "L1", "s-Pay fee"))

    def test_done_after_a_queued_reopen_cancels_it(self):
        t = self.task("Pay fee")
        ref = f"task:{t['id']}"
        self.act(ref, "donetask", done=True)
        self.gt.fail = True
        self.act(ref, "donetask", done=False)
        self.act(ref, "donetask", done=True)
        self.assertEqual([x["op"] for x in self.store.get("gtasks_outbox")], ["complete"])

    # ---------------------------------------------------------------- movetask
    def test_move_to_another_list_never_copies_or_deletes(self):
        t = self.task("Essay")
        code, r = self.act(f"task:{t['id']}", "movetask", list="L2")
        self.assertEqual((code, r["outcome"]), (200, "moved"))
        self.assertEqual(self.gt.calls, [("move_list", "L1", "s-Essay", "L2", False)])
        row = self.store.task(t["id"])
        self.assertEqual((row["list_id"], row["parent"], row["position"]), ("L2", None, None))
        self.assertIsNone(self.store.get("gtasks_full_at"))
        self.assertIn("already", self.act(f"task:{t['id']}", "movetask", list="L2")[1]["detail"].lower())

    def test_move_refusals(self):
        t = self.task("Essay")
        par = self.task("Parent")
        self.store.upsert_task(NOW, "gtasks", "gsub", title="Child", list_id="L1", parent="s-Parent")
        done = self.task("Old", status="done")
        loc, _ = self.store.upsert_task(NOW, "manual", "m-1", title="Local only")
        mir = self.task("Mirror", source="outlook", gtask_id="gm")
        ref = lambda x: f"task:{x['id']}"
        self.assertEqual(self.act(ref(t), "movetask", list="NOPE")[0], 400)
        self.assertEqual(self.act(ref(t), "movetask")[0], 400)
        self.assertEqual(self.act(ref(par), "movetask", list="L2")[0], 409)       # has an open subtask
        self.assertEqual(self.act(ref(done), "movetask", list="L2")[0], 409)
        self.assertEqual(self.act(ref(loc), "movetask", list="L2")[0], 409)
        self.assertEqual(self.act(ref(mir), "movetask", list="L2")[0], 409)       # agent-made: stays in its own list
        self.assertEqual(self.gt.calls, [])

    def test_google_refusing_a_move_is_a_plain_refusal(self):
        t = self.task("Essay")
        self.gt.move_to_list = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("Tasks POST: 400 no"))
        code, r = self.act(f"task:{t['id']}", "movetask", list="L2")
        self.assertEqual(code, 409)
        self.assertEqual(self.store.task(t["id"])["list_id"], "L1")

    def test_google_down_for_a_move_asks_the_site_to_retry(self):
        t = self.task("Essay")
        self.gt.move_to_list = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("timed out"))
        self.assertEqual(self.act(f"task:{t['id']}", "movetask", list="L2")[0], 503)

    # ---------------------------------------------------------------- state
    def test_state_carries_lists_list_names_details_parent_and_results(self):
        par = self.task("Parent", notes="Parent notes")
        sub, _ = self.store.upsert_task(NOW, "gtasks", "gsub", title="Child", list_id="L2", parent="s-Parent")
        self.act("task:new", "addtask", task="New one", req="abcdefgh")
        s = state.build(self.g, NOW)
        self.assertEqual(s["lists"], [{"id": "L1", "title": "My tasks"}, {"id": "L2", "title": "Work"}])
        by = {t["title"]: t for t in s["tasks"]}
        self.assertEqual((by["Parent"]["list"], by["Parent"]["details"]), ("My tasks", "Parent notes"))
        self.assertEqual((by["Child"]["list"], by["Child"]["parent_ref"]), ("Work", f"task:{par['id']}"))
        self.assertEqual(by["Parent"]["parent_ref"], "")
        self.assertEqual([(r["req"], r["ok"]) for r in s["results"]], [("abcdefgh", True)])

    def test_list_titles_are_saved_by_the_sync(self):
        self.g.sync_gtasks(NOW)
        self.assertEqual(self.store.get("gtasks_list_info"), [{"id": "L1", "title": "My tasks"}, {"id": "L2", "title": "Work"}])


if __name__ == "__main__":
    unittest.main()
