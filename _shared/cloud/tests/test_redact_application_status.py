"""A signed-out visitor never sees a placement role's application status (redact.py KEEP_KEYS).

The status is the portal's word on his application ("Shortlisted", "Not shortlisted", "In process"). The
2026-12-03 hunt (fable2/hunt-sub-agents.md, top action 2) found `application_status` in the global KEEP_KEYS,
so the public copy showed it in clear. It is now masked like the role's other text. Made-up values only.

    python -m unittest discover -s _shared/cloud/tests -p "test_redact_application_status.py"
"""
from __future__ import annotations

import copy
import json
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
CLOUD = HERE.parent
sys.path.insert(0, str(CLOUD))
sys.path.insert(0, str(CLOUD.parent / "ledger"))
import redact  # noqa: E402
from redact import locked, public_event, public_state  # noqa: E402

STATUSES = ("Shortlisted", "Not shortlisted", "In process", "Zqcanary status")


def leaves(o):
    if isinstance(o, dict):
        for v in o.values():
            yield from leaves(v)
    elif isinstance(o, list):
        for v in o:
            yield from leaves(v)
    elif isinstance(o, str) and o and not locked(o):
        yield o


def role(i, status):
    return {"id": f"r{i}", "ref": f"role:r{i}", "status": "open", "applied": True, "application_status": status,
            "company": "Made Up Co", "title": "Made Up Role", "deadline": "2026-12-10T18:00:00+05:30",
            "status_changes": [{"at": "2026-12-02T10:00:00+05:30", "from": "In process", "to": status}]}


def placement_state():
    return {"agent": {"name": "Placement", "status": "ok", "status_level": "ok"},
            "roles": [role(i, s) for i, s in enumerate(STATUSES)],
            "kpis": {"open": 4, "applied": 4}}


class ApplicationStatusHidden(unittest.TestCase):
    def assertNoStatus(self, public, where):
        seen = set(leaves(public))
        for s in STATUSES:
            self.assertNotIn(s, seen, f"{where}: '{s}' is visible signed out")
        dump = json.dumps(public, ensure_ascii=False)
        self.assertNotIn("Zqcanary", dump, f"{where}: the canary status is in the public copy")

    def test_not_in_the_kept_list(self):
        self.assertNotIn("application_status", redact.KEEP_KEYS)

    def test_placement_state(self):
        st = placement_state()
        before = copy.deepcopy(st)
        p = public_state("placement", st)
        self.assertNoStatus(p, "placement state")
        shown = {r["id"]: r for r in p["roles"]}                   # in no order of time ("Hide the times", design note)
        self.assertEqual(len(p["roles"]), len(st["roles"]))
        for r in st["roles"]:
            pr = shown[r["id"]]
            self.assertTrue(locked(pr["application_status"]), "the status is blurred, not dropped")
            self.assertEqual(pr["status"], r["status"])            # the role's open / closed state stays
            self.assertEqual(pr["deadline"], "")                   # its date does not (2026-12-22)
        self.assertEqual(p["kpis"], st["kpis"])
        self.assertEqual(st, before, "the owner's own copy is unchanged")

    def test_empty_status_stays_empty(self):
        p = public_state("placement", {"roles": [role(0, "")]})
        self.assertEqual(p["roles"][0]["application_status"], "")

    def test_nested_in_another_agent(self):
        """The status is masked at any depth and for any agent, the overview and an unknown agent included."""
        for agent in ("orchestrator", "guardian", "academic", "equity", "made-up-agent"):
            p = public_state(agent, {"items": [{"id": "x1", "application_status": "Shortlisted"}],
                                     "nested": {"role": {"application_status": "Zqcanary status"}}})
            self.assertNoStatus(p, agent)

    def test_ledger_event(self):
        e = {"id": "e1", "ts": "2026-12-03T10:00:00+05:30", "agent": "placement", "kind": "ping",
             "title": "Shortlisted: Made Up Co", "detail": "", "channels": [], "outcome": "",
             "ref": "role-status:r1:Shortlisted", "application_status": "Shortlisted"}
        self.assertNoStatus(public_event(e), "ledger event")


if __name__ == "__main__":
    unittest.main()
