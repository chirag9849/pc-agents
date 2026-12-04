"""2026-11-25: tasks the agents make go to their own Google Tasks list ("From my agents"), never his own list; the ones
already in his list are moved there (owner: "It shouldn't be on my original task list... shift the ones that are
currently there")."""
from __future__ import annotations

import unittest

from test_owner import NOW, Base, FakeGTasks

from guardian import hub


class ListGTasks(FakeGTasks):
    def __init__(self):
        super().__init__()
        self.moves, self.adds = [], []

    def agent_list_id(self):
        return "AGENTS"

    def add(self, title, notes="", due=None, list_id=None):
        self.adds.append((title, list_id))
        return list_id or "L1", f"g-{len(self.adds)}"

    def move_to_list(self, src, gid, dst):
        self.moves.append((src, gid, dst))
        return gid + "-moved"


class AgentList(Base):
    def setUp(self):
        super().setUp()
        self.g.gtasks = self.gt = ListGTasks()

    def test_mail_task_goes_to_agents_list(self):
        row = self.task("Check ACCT group", source="outlook")
        self.g._mirror(row, NOW)
        self.assertEqual(self.gt.adds, [("Check ACCT group", "AGENTS")])
        self.assertEqual(self.store.task(row["id"])["list_id"], "AGENTS")

    def test_existing_mirrors_move_once(self):
        a = self.task("Review elective status", source="outlook")
        self.store.update_task(a["id"], NOW, gtask_id="gA", list_id="@default")
        own = self.task("My own task")                                    # his task: never moved
        self.g.move_agent_tasks(NOW)
        self.assertEqual(self.gt.moves, [("@default", "gA", "AGENTS")])
        row = self.store.task(a["id"])
        self.assertEqual((row["list_id"], row["gtask_id"]), ("AGENTS", "gA-moved"))
        self.assertEqual(self.store.task(own["id"])["list_id"], "L1")
        self.g.move_agent_tasks(NOW)                                      # nothing left to move
        self.assertEqual(len(self.gt.moves), 1)

    def test_hub_jarvis_vs_agent(self):
        hub.new_task(self.g, {"title": "Call Sam", "via": "jarvis"})          # his own ask: his list
        hub.new_task(self.g, {"title": "Prepare HUL case", "via": "placement"}) # an agent's: the agents' list
        self.assertEqual([x[1] for x in self.gt.adds], [None, "AGENTS"])

if __name__ == "__main__":
    unittest.main()
