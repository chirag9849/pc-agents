"""Tests for the website's owner actions on the PC side (a design rule, _shared/OWNER_ACTIONS.md §2-4):
publisher.apply_site_act / sync_acts, and the owner's notes in the full vs public state.

Nothing real is touched: notes go to a temp notes.json, ledger lines are captured (never written), the
applied-ids file is a temp file, and the agents are one fake local HTTP server.

    "<path to>/python.exe" -m unittest discover -s _shared/cloud/tests
"""
from __future__ import annotations

import json
import sys
import tempfile
import threading
import unittest
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from zoneinfo import ZoneInfo

HERE = Path(__file__).resolve().parent
CLOUD = HERE.parent
sys.path.insert(0, str(CLOUD))
import publisher  # noqa: E402
import notes  # noqa: E402  (the same module object the publisher uses)
from redact import locked, public_state  # noqa: E402

TZ = ZoneInfo("Asia/Kolkata")


class FakeAgents:
    """One local server standing in for every agent's POST /api/owner/act. `answers[action]` = (status, body);
    an action not listed answers 404 {"error": "unknown action"}. Every request is recorded."""

    def __init__(self):
        self.answers: dict = {}
        self.calls: list = []
        fake = self

        class H(BaseHTTPRequestHandler):
            def do_POST(self):
                n = int(self.headers.get("content-length") or 0)
                body = json.loads(self.rfile.read(n) or b"{}")
                fake.calls.append((self.path, body))
                status, out = fake.answers.get(body.get("action"), (404, {"error": "unknown action"}))
                data = json.dumps(out).encode()
                self.send_response(status)
                self.send_header("content-type", "application/json")
                self.send_header("content-length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *a):
                pass

        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.port = self.srv.server_address[1]
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def close(self):
        self.srv.shutdown()
        self.srv.server_close()


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fake = FakeAgents()

    @classmethod
    def tearDownClass(cls):
        cls.fake.close()

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        tmp = Path(self.tmp.name)
        self.saved = (notes.FILE, publisher.AGENT_PORTS, publisher.APPLIED, publisher.ledger.record,
                      publisher.ledger.read, publisher.relay_stats)
        publisher.relay_stats = None     # never Relay's real counts: on the PC collect() starts its replay and a D1 query
        notes.FILE = tmp / "notes.json"
        publisher.APPLIED = tmp / "acts_applied.json"
        # every agent -> the fake server; a closed port for "down" tests is set per test
        publisher.AGENT_PORTS = {a: self.fake.port for a in ("orchestrator", "guardian", "placement", "academic", "equity")}
        self.acks: list = []
        publisher.ledger.record = lambda agent, kind, title, detail="", channels=(), outcome="", ref="", **k: \
            self.acks.append({"agent": agent, "kind": kind, "title": title, "detail": detail,
                              "channels": list(channels), "outcome": outcome, "ref": ref}) or self.acks[-1]
        publisher.ledger.read = lambda *a, **k: []
        self.fake.answers.clear()
        self.fake.calls.clear()

    def tearDown(self):
        (notes.FILE, publisher.AGENT_PORTS, publisher.APPLIED, publisher.ledger.record,
         publisher.ledger.read, publisher.relay_stats) = self.saved
        self.tmp.cleanup()

    def item(self, agent, ref, action, args=None, at="2026-11-22T10:00:00+05:30", id_="s_1"):
        return {"id": id_, "at": at, "src": "site", "agent": agent, "ref": ref, "action": action, "args": args or {}}


class ApplySiteAct(Base):
    def test_note_goes_to_store_not_agent_and_ack_hides_text(self):
        out = publisher.apply_site_act(self.item("placement", "role:abc", "note", {"text": "Interview on 28 Nov"}))
        self.assertEqual(out, "noted")
        self.assertEqual(notes.get("role:abc"), "Interview on 28 Nov")
        self.assertEqual(self.fake.calls, [])
        self.assertEqual(len(self.acks), 1)
        a = self.acks[0]
        self.assertEqual((a["kind"], a["ref"], a["outcome"], a["channels"]), ("note", "role:abc", "noted", []))
        self.assertEqual(a["detail"], "From the website")
        self.assertNotIn("28 Nov", json.dumps(a))

    def test_empty_note_deletes(self):
        notes.note("task:1", "old", "guardian")
        self.assertEqual(publisher.apply_site_act(self.item("guardian", "task:1", "note", {"text": ""})), "note removed")
        self.assertEqual(notes.get("task:1"), "")

    def test_mute_this_and_unmute(self):
        publisher.apply_site_act(self.item("equity", "stock:MAPLELEAF", "mute"))
        self.assertTrue(notes.muted("stock:MAPLELEAF"))
        self.assertEqual(self.fake.calls, [])
        publisher.apply_site_act(self.item("equity", "stock:MAPLELEAF", "unmute"))
        self.assertFalse(notes.muted("stock:MAPLELEAF"))
        self.assertEqual([a["outcome"] for a in self.acks], ["muted", "unmuted"])

    def test_mute_similar_uses_agent_prefix(self):
        self.fake.answers["mute"] = (200, {"ok": True, "prefix": "role-deadline:"})
        publisher.apply_site_act(self.item("placement", "role-deadline:abc", "mute", {"scope": "similar"}))
        self.assertTrue(notes.muted("role-deadline:xyz"))
        self.assertIn("role-deadline:", self.acks[0]["detail"])
        # unmute on any covered ref removes the prefix mute
        publisher.apply_site_act(self.item("placement", "role-deadline:xyz", "unmute"))
        self.assertFalse(notes.muted("role-deadline:abc"))

    def test_mute_similar_agent_unknown_falls_back_to_this(self):
        publisher.apply_site_act(self.item("placement", "role-deadline:abc", "mute", {"scope": "similar"}))
        self.assertTrue(notes.muted("role-deadline:abc"))
        self.assertFalse(notes.muted("role-deadline:xyz"))

    def test_mute_similar_rejects_too_wide_prefix(self):
        self.fake.answers["mute"] = (200, {"ok": True, "prefix": ":"})
        publisher.apply_site_act(self.item("placement", "role-deadline:abc", "mute", {"scope": "similar"}))
        self.assertFalse(notes.muted("task:1"))
        self.assertTrue(notes.muted("role-deadline:abc"))

    def test_snooze_minutes_from_queue_time_and_forwarded(self):
        self.fake.answers["snooze"] = (200, {"ok": True, "outcome": "snoozed", "detail": "task moved"})
        out = publisher.apply_site_act(self.item("guardian", "task:9", "snooze", {"minutes": 90}))
        self.assertEqual(out, "snoozed")
        until = "2026-11-22T11:30:00+05:30"
        self.assertEqual(notes._load()["snoozes"]["task:9"]["until"], until)
        path, body = self.fake.calls[0]
        self.assertEqual(path, "/api/owner/act")
        self.assertEqual(body, {"ref": "task:9", "action": "snooze", "args": {"minutes": 90, "until": until}})
        self.assertTrue(self.acks[0]["detail"].startswith("From the website; until 2026-11-22 11:30"))

    def test_snooze_until_date_and_naive_time_are_ist(self):
        self.assertEqual(publisher.snooze_until({"until": "2026-11-28"}), "2026-11-28T09:00:00+05:30")
        self.assertEqual(publisher.snooze_until({"until": "2026-11-28T18:00"}), "2026-11-28T18:00:00+05:30")
        self.assertEqual(publisher.snooze_until({"until": "2026-11-28T12:30:00Z"}), "2026-11-28T18:00:00+05:30")
        self.assertEqual(publisher.snooze_until({}, "2026-11-22T10:00:00+05:30"), "2026-11-22T11:00:00+05:30")
        with self.assertRaises(publisher.Refused):
            publisher.snooze_until({"until": "next week"})

    def test_universal_done_404_still_acks(self):
        out = publisher.apply_site_act(self.item("academic", "assess-reminder:x", "done"))
        self.assertEqual(out, "done")
        self.assertEqual(len(self.fake.calls), 1)
        self.assertEqual(self.acks[0]["outcome"], "done")

    def test_agent_action_uses_agent_answer(self):
        self.fake.answers["notinterested"] = (200, {"ok": True, "outcome": "not interested", "detail": "greyed out",
                                                    "title": "Acme · Analyst"})
        out = publisher.apply_site_act(self.item("placement", "role:abc", "notinterested", {"title": "ignored"}))
        self.assertEqual(out, "not interested")
        a = self.acks[0]
        self.assertEqual((a["title"], a["detail"]), ("Acme · Analyst", "From the website; greyed out"))

    def test_agent_action_title_falls_back_to_args_then_ref(self):
        self.fake.answers["review"] = (200, {"ok": True})
        publisher.apply_site_act(self.item("equity", "stock:MAPLELEAF", "review", {"title": "Maple Leaf Hotels"}))
        self.fake.answers["hide"] = (200, {})
        publisher.apply_site_act(self.item("guardian", "task:7", "hide"))
        self.assertEqual([(a["title"], a["outcome"]) for a in self.acks],
                         [("Maple Leaf Hotels", "review requested"), ("task:7", "hidden")])

    def test_agent_4xx_refused(self):
        self.fake.answers["applied"] = (400, {"error": "no such role"})
        with self.assertRaises(publisher.Refused):
            publisher.apply_site_act(self.item("placement", "role:zzz", "applied"))
        with self.assertRaises(publisher.Refused):         # unknown agent-specific action: 404 = refused
            publisher.apply_site_act(self.item("placement", "role:zzz", "remind"))
        self.assertEqual(self.acks, [])

    def test_agent_5xx_and_down_raise_for_retry(self):
        self.fake.answers["book"] = (503, {"error": "busy"})
        with self.assertRaises(publisher.requests.RequestException):
            publisher.apply_site_act(self.item("guardian", "task:1", "book"))
        publisher.AGENT_PORTS["guardian"] = 1                # nothing listens there
        with self.assertRaises(publisher.requests.RequestException):
            publisher.apply_site_act(self.item("guardian", "task:1", "done"))
        self.assertEqual(self.acks, [])

    def test_orchestrator_ack_goes_to_ping_agent(self):
        publisher.ledger.read = lambda *a, **k: [{"ref": "task:5", "agent": "guardian", "kind": "ping",
                                                  "title": "Up next: Draft", "channels": ["phone"]}]
        publisher.apply_site_act(self.item("orchestrator", "task:5", "done"))
        self.assertEqual((self.acks[0]["agent"], self.acks[0]["title"]), ("guardian", "Up next: Draft"))


class FakeSession:
    def __init__(self, items):
        self.items, self.acked = items, []

    def get(self, url, timeout=None):
        return FakeResp({"items": self.items})

    def post(self, url, json=None, timeout=None):
        self.acked.extend(json.get("ids") or [])
        return FakeResp({"ok": True})


class FakeResp:
    def __init__(self, body):
        self.body = body

    def raise_for_status(self):
        pass

    def json(self):
        return self.body


class SyncActs(Base):
    def test_site_items_applied_refused_dropped_down_kept(self):
        self.fake.answers["applied"] = (200, {"ok": True})
        self.fake.answers["interested"] = (409, {"error": "already"})
        self.fake.answers["book"] = (500, {})
        items = [self.item("placement", "role:a", "note", {"text": "x"}, id_="s_a"),
                 self.item("placement", "role:a", "applied", id_="s_b"),
                 self.item("placement", "role:a", "interested", id_="s_c"),     # 4xx: dropped, no ack line
                 self.item("guardian", "task:1", "book", id_="s_d")]            # 5xx: stays queued
        pub = type("P", (), {})()
        pub.url, pub.s = "https://site", FakeSession(items)
        n = publisher.sync_acts(pub)
        self.assertEqual(n, 3)
        self.assertEqual(pub.s.acked, ["s_a", "s_b", "s_c"])
        self.assertEqual([a["outcome"] for a in self.acks], ["noted", "applied"])
        # a second run (lost ack) never applies twice
        pub.s = FakeSession(items[:2])
        publisher.sync_acts(pub)
        self.assertEqual(len(self.acks), 2)


class NotesInState(Base):
    def test_agent_notes_full_and_public(self):
        notes.note("role:abc", "Interview on 28 Nov", "placement")
        notes.note("task:1", "2026-11-28", "guardian")      # a note that is only a date must still be masked
        notes.note("any:1", "for everyone", "")
        self.assertEqual(publisher.agent_notes("placement"), {"role:abc": "Interview on 28 Nov", "any:1": "for everyone"})
        self.assertEqual(set(publisher.agent_notes("orchestrator")), {"role:abc", "task:1", "any:1"})
        st = {"agent": "guardian", "tasks": [{"id": "1", "ref": "task:1", "title": "Draft"}],
              "notes": publisher.agent_notes("guardian")}
        full, pub = publisher.site_state("guardian", st)
        self.assertEqual(full["notes"]["task:1"], "2026-11-28")
        from redact import public_ref                      # a ref of a kind that may carry words is hashed (hunt M3)
        self.assertEqual(set(pub["notes"]), {"task:1", public_ref("any:1")})
        self.assertNotIn("any:1", pub["notes"])
        for agent in ("orchestrator", "guardian", "placement", "academic", "equity", "newagent"):
            _, p = publisher.site_state(agent, {"notes": {"r:1": "2026-11-28", "r:2": "secret words"}})
            self.assertTrue(all(locked(v) for v in p["notes"].values()), agent)
            self.assertNotIn("secret", json.dumps(p, ensure_ascii=False))
            self.assertNotIn("2026-11-28", json.dumps(p, ensure_ascii=False))

    def test_public_state_without_notes_unchanged(self):
        self.assertNotIn("notes", public_state("guardian", {"tasks": []}))

    def test_note_change_triggers_push(self):
        """sync_states hashes the full state including notes: a changed note means a push."""
        pushed = []

        class P(publisher.Publisher):
            def __init__(self):
                super().__init__("https://site", "t")
                self.login_ok, self.login_checked = True, 1e18

            def push(self, body):
                pushed.append(body)
                return {}

        real_get = publisher.requests.get
        publisher.requests.get = lambda url, timeout=None: FakeResp({"agent": "x", "tasks": []}) \
            if ":8781/" in url else (_ for _ in ()).throw(publisher.requests.RequestException("down"))
        publisher.AGENT_PORTS = {"guardian": 8781}
        try:
            p = P()
            self.assertEqual(p.sync_states(), ["guardian"])
            self.assertEqual(p.sync_states(), [])               # nothing changed
            notes.note("task:1", "call first", "guardian")
            self.assertEqual(p.sync_states(), ["guardian"])     # the note changed the hash
            self.assertEqual(pushed[-1]["state"]["notes"], {"task:1": "call first"})
            self.assertTrue(locked(pushed[-1]["public"]["notes"]["task:1"]))
        finally:
            publisher.requests.get = real_get


if __name__ == "__main__":
    unittest.main()
