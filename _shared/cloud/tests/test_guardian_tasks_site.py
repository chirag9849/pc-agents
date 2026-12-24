"""The Guardian page's task controls on the website (actions addtask, edittask, donetask, movetask,
_shared/OWNER_ACTIONS.md section 11): the Worker's argument rules (run in node from src/index.js, the same check as
the addstock one), the publisher forwarding them to the Guardian unchanged and writing one ack line from its answer,
and the public copy of the state hiding the new fields (lists, notes, results) from visitors.

    "<path to>/python.exe" -m unittest discover -s _shared/cloud/tests
"""
from __future__ import annotations

import json
import unittest

from test_owner_actions import Base, publisher
from redact import locked, public_state


class Forward(Base):
    ADD = {"task": "Call Sam", "date": "2026-12-14", "time": "15:30", "notes": "Bring the form", "list": "L2",
           "req": "abcdefgh", "title": "Call Sam"}

    def test_addtask_forwarded_unchanged_and_acked_from_the_answer(self):
        self.fake.answers["addtask"] = (200, {"ok": True, "outcome": "task added", "title": "Call Sam",
                                              "detail": "Added in Google Tasks, list Work due 2026-12-14 15:30",
                                              "task_ref": "task:ab12cd34ef"})
        out = publisher.apply_site_act(self.item("guardian", "task:new", "addtask", dict(self.ADD)))
        self.assertEqual(out, "task added")
        (path, body), = self.fake.calls
        self.assertEqual((path, body), ("/api/owner/act", {"ref": "task:new", "action": "addtask", "args": self.ADD}))
        (a,) = self.acks
        self.assertEqual((a["agent"], a["kind"], a["title"], a["outcome"], a["ref"]),
                         ("guardian", "ack", "Call Sam", "task added", "task:new"))
        self.assertNotIn("Bring the form", json.dumps(a))                      # the notes never reach the ledger

    def test_each_control_gets_its_own_outcome_word_when_the_guardian_names_none(self):
        for action, args, word in (("edittask", {"task": "x"}, "edited"), ("donetask", {"done": False}, "done"),
                                   ("movetask", {"list": "L2"}, "moved")):
            self.fake.answers[action] = (200, {"ok": True})
            self.assertEqual(publisher.apply_site_act(self.item("guardian", "task:ab12", action, args)), word)

    def test_a_refusal_is_dropped_and_a_busy_guardian_keeps_it_queued(self):
        self.fake.answers["movetask"] = (409, {"error": "It has subtasks"})
        with self.assertRaises(publisher.Refused):
            publisher.apply_site_act(self.item("guardian", "task:ab12", "movetask", {"list": "L2"}))
        self.assertEqual(self.acks, [])
        self.fake.answers["edittask"] = (503, {"error": "Google Tasks didn't answer"})
        with self.assertRaises(publisher.requests.RequestException):
            publisher.apply_site_act(self.item("guardian", "task:ab12", "edittask", {"task": "x"}))


class PublicCopy(unittest.TestCase):
    def test_visitors_get_no_task_text_list_names_notes_or_results(self):
        st = {"lists": [{"id": "L1", "title": "Placement prep"}],
              "tasks": [{"id": "t1", "ref": "task:t1", "title": "Call Sam about the offer", "status": "open", "priority": "P1",
                         "due": "2026-12-14", "list_id": "L1", "list": "Placement prep", "details": "Bring the signed form",
                         "parent": "gp", "parent_ref": "task:t0", "google": True}],
              "results": [{"req": "abcdefgh", "at": "2026-12-13T10:00:00+05:30", "action": "addtask", "ok": True,
                           "outcome": "task added", "detail": "Added in Google Tasks, list Placement prep", "ref": "task:t1"}]}
        p = public_state("guardian", st)
        text = json.dumps(p, ensure_ascii=False)
        for secret in ("Call Sam", "Placement prep", "signed form", "abcdefgh"):
            self.assertNotIn(secret, text)
        t = p["tasks"][0]
        for k in ("title", "list", "details", "parent", "parent_ref"):
            self.assertTrue(locked(t[k]), k)
        self.assertTrue(locked(p["lists"][0]["title"]))
        self.assertTrue(locked(p["results"][0]["detail"]))
        self.assertEqual((t["status"], t["due"]), ("open", ""))     # "Hide the times": the status stays, the date goes


if __name__ == "__main__":
    unittest.main()
