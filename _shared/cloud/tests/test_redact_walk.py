"""Signed-out copies, walked in full: no made-up private value may reach a visitor in any key or any value.

Covers the refs that carry words ("assess:<course code>:<title slug>", "course:<code>"), data used as key
names (a school portal's host name under agent.bridge.portals), and an agent with no rules in redact.py
(a friend's added agent, or a new agent before its rules exist): deny by default. The owner's own copy
(publisher.site_state's full copy) keeps everything.
"""
from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

CLOUD = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(CLOUD))
sys.path.insert(0, str(CLOUD.parent / "ledger"))
import redact  # noqa: E402

# made-up private values; none may appear in a public copy, whole or in part
COURSE, SLUG, HOST, KEYNAME = "QZX9", "zebra-ledger-quiz", "portal.made-up-school.example", "secret_cost_basis"
AMOUNT, BANKNAME, TASKID = 123457, "Plumvale Bank", "tk-plumvale-77"
PRIVATE = [COURSE, SLUG, HOST, "made-up-school", BANKNAME, "Plumvale", str(AMOUNT), TASKID]


def academic_state():
    return {"agent": {"name": "Academic Command Center", "status": "ok", "status_level": "ok",
                      "bridge": {"browser": "Brave", "version": "1.4.0",
                                 "portals": {HOST: {"ok": True, "at": "2026-12-01T09:00:00+05:30"}}}},
            "subjects": [{"code": COURSE, "name": "Plumvale Bank strategy", "ref": "course:" + COURSE,
                          "assessments": [{"title": "Zebra ledger quiz", "ref": f"assess:{COURSE}:{SLUG}",
                                           "due": "2026-12-04T10:00:00+05:30", "status": "pending"}]}],
            "notes": {f"assess:{COURSE}:{SLUG}": "ask about Plumvale Bank"}}


def placement_state():
    return {"agent": {"status": "ok", "bridge": {"portals": {HOST: {"ok": False}}}},
            "roles": [{"id": "r1", "ref": "role:6f1c", "title": "Analyst at Plumvale Bank", "status": "open"}]}


def unknown_state():
    return {"agent": {"name": "News watch", "status": "ok", "status_level": "ok", "open": 3},
            "positions": [{"symbol": "PLUM", "qty": 40, KEYNAME: AMOUNT, "bank": BANKNAME,
                           "ref": "task:" + TASKID}],
            "by_host": {HOST: 1}}


def walk(o):
    """Every key and every leaf, as text."""
    if isinstance(o, dict):
        for k, v in o.items():
            yield str(k)
            yield from walk(v)
    elif isinstance(o, list):
        for v in o:
            yield from walk(v)
    else:
        yield json.dumps(o)


class SignedOutWalk(unittest.TestCase):
    def assertClean(self, out, also=()):
        for piece in walk(out):
            for secret in list(PRIVATE) + list(also):
                self.assertNotIn(secret.lower(), piece.lower(), f"{secret!r} in {piece!r}")

    def test_academic_refs_portal_hosts_and_notes(self):
        out = redact.public_state("academic", academic_state())
        self.assertClean(out)
        sub = out["subjects"][0]
        self.assertTrue(sub["ref"].startswith("course:h"))
        a = sub["assessments"][0]
        self.assertTrue(a["ref"].startswith("assess:h"))
        self.assertEqual(a["due"], "2026-12-04T10:00:00+05:30")            # the outline stays
        self.assertEqual(list(out["notes"]), [a["ref"]])                    # the note still pairs with its item
        self.assertEqual(len(out["agent"]["bridge"]["portals"]), 1)         # something was there, unreadable

    def test_placement_portal_hosts(self):
        out = redact.public_state("placement", placement_state())
        self.assertClean(out)
        self.assertEqual(out["roles"][0]["ref"], "role:6f1c")              # an opaque id stays as it was

    def test_an_agent_with_no_rules_is_denied_by_default(self):
        out = redact.public_state("news-watch", unknown_state())
        self.assertClean(out, also=[KEYNAME, "qty", "positions", "by_host", "40", "PLUM"])
        self.assertEqual((out["agent"]["name"], out["agent"]["status"]), ("News watch", "ok"))

    def test_ledger_lines(self):
        e = {"id": "e1", "ts": "2026-12-01T09:00:00+05:30", "agent": "academic", "kind": "ping",
             "title": "Zebra ledger quiz due", "ref": f"assess:{COURSE}:{SLUG}", "channels": ["ntfy"]}
        self.assertClean(redact.public_event(e))
        e2 = dict(e, agent="news-watch", ref="task:" + TASKID)
        self.assertClean(redact.public_event(e2))
        e3 = dict(e, agent="guardian", ref="task:abc123")
        self.assertEqual(redact.public_event(e3)["ref"], "task:abc123")    # Guardian's opaque task ids stay

    def test_the_salt_changes_the_hash(self):
        r = f"assess:{COURSE}:{SLUG}"
        try:
            redact.set_salt("")
            a = redact.public_ref(r)
            redact.set_salt("made-up-push-token")
            b = redact.public_ref(r)
            self.assertNotEqual(a, b)
            self.assertEqual(b, redact.public_ref(r))                       # stable for one salt
        finally:
            redact.set_salt("")

    def test_the_owner_copy_is_unchanged(self):
        try:
            import publisher
        except ImportError as e:                                            # requests missing on a bare machine
            self.skipTest(str(e))
        st = academic_state()
        full, _ = publisher.site_state("academic", json.loads(json.dumps(st)))
        self.assertEqual(full["subjects"][0]["assessments"][0]["ref"], f"assess:{COURSE}:{SLUG}")
        self.assertIn(HOST, full["agent"]["bridge"]["portals"])


if __name__ == "__main__":
    unittest.main()
