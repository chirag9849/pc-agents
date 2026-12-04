"""Task order and Outlook pins (design note: "the order in which I have put the things also matters" and
"an option to pin things, and that gets transferred to the email pin. Similarly, vice versa... Note them down as
pinned in a separate section"), plus the PC page's notes / mutes / snoozes stored in _shared/notes.

Run:  .venv\\Scripts\\python.exe -m unittest tests.test_order_pins -v   (in the Guardian folder)

Fake Google Tasks (moves recorded, nothing real is moved), fake bridge (nothing real is pinned), fake notes store,
fake ledger, temp database, fixed clock."""
from __future__ import annotations

import json
import sys
import unittest
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_owner import NOW, Base, FakeGTasks  # noqa: E402

from guardian import order, owaheadless, owner, state  # noqa: E402
from guardian.owamail import OwaMail, mail_ref, pinned_item  # noqa: E402

G1, G2 = "L1", "L2"


class OrderGTasks(FakeGTasks):
    """Google Tasks with positions; move() records the call and answers like the API (the moved task)."""

    def __init__(self, items=None):
        super().__init__()
        self.items, self.moves, self.list_order, self.fail = list(items or []), [], [G1, G2], None
        self.since = []

    def tasks(self, since=None):
        self.since.append(since)
        return [dict(i) for i in self.items]

    def move(self, list_id, task_id, previous=None, parent=None):
        if self.fail:
            raise RuntimeError(self.fail)
        self.moves.append((list_id, task_id, previous, parent))
        return {"id": task_id, "position": "00000000000000000005", "parent": parent}


def gt(gid, title, pos, lid=G1, parent="", done=False):
    return {"id": gid, "list_id": lid, "list": lid, "title": title, "notes": "", "due": None, "done": done,
            "deleted": False, "link": "", "position": pos, "parent": parent}


class TestTaskOrder(Base):
    def setUp(self):
        super().setUp()
        self.gt = OrderGTasks([gt("a", "Alpha", "00000000000000000002"), gt("b", "Bravo", "00000000000000000001"),
                               gt("a1", "Alpha sub", "00000000000000000000", parent="a"),
                               gt("c", "Charlie", "00000000000000000000", lid=G2)])
        self.g.gtasks = self.gt
        self.g.sync_gtasks(NOW)

    def ids(self):
        return {t["source_id"]: t["id"] for t in self.store.tasks("source='gtasks'")}

    def st(self):
        return state.build(self.g, NOW)

    def ordered(self):
        return [t["title"] for t in sorted(self.st()["tasks"], key=lambda t: t["position"])]

    def act(self, ref, action, **args):
        return owner.act(self.g, ref, action, args)

    def test_positions_from_google_lists_then_local(self):
        self.task("Local one", source="agent")
        self.assertEqual(self.ordered(), ["Bravo", "Alpha", "Alpha sub", "Charlie", "Local one"])
        t = next(t for t in self.st()["tasks"] if t["title"] == "Alpha sub")
        self.assertEqual(t["list_id"], G1)
        self.assertTrue(t["google"])
        self.assertEqual(self.store.get("gtasks_lists"), [G1, G2])

    def test_hourly_full_read_and_after_a_move(self):
        self.assertIsNone(self.gt.since[-1])                      # first sync: everything
        self.clock.t = NOW + timedelta(minutes=10)
        self.g.sync_gtasks(self.clock())
        self.assertIsNotNone(self.gt.since[-1])                   # then only what changed
        self.clock.t = NOW + timedelta(minutes=61)
        self.g.sync_gtasks(self.clock())
        self.assertIsNone(self.gt.since[-1])                      # every hour: all again (positions)
        self.act(f"task:{self.ids()['a']}", "move", after="")
        self.clock.t += timedelta(minutes=2)
        self.g.sync_gtasks(self.clock())
        self.assertIsNone(self.gt.since[-1])                      # right after a move: all again

    def test_move_google_task_calls_the_api_and_updates_position(self):
        ids = self.ids()
        code, r = self.act(f"task:{ids['b']}", "move", after=f"task:{ids['a']}")
        self.assertEqual(code, 200, r)
        self.assertEqual((r["outcome"], r["title"]), ("moved", "Bravo"))
        self.assertEqual(self.gt.moves, [(G1, "b", "a", None)])
        self.assertEqual(self.store.task(ids["b"])["position"], "00000000000000000005")
        code, r = self.act(f"task:{ids['a']}", "move", after="")
        self.assertEqual(self.gt.moves[-1], (G1, "a", None, None))
        self.assertIn("top", r["detail"])

    def test_other_list_refused_with_409(self):
        ids = self.ids()
        code, r = self.act(f"task:{ids['b']}", "move", after=f"task:{ids['c']}")
        self.assertEqual(code, 409)
        self.assertIn("own Google Tasks list", r["error"])
        self.assertEqual(self.gt.moves, [])

    def test_subtasks_stay_under_their_parent(self):
        ids = self.ids()
        self.gt.items.append(gt("a2", "Alpha sub 2", "00000000000000000001", parent="a"))
        self.g.sync_gtasks(NOW + timedelta(minutes=61))
        ids = self.ids()
        self.assertEqual(self.act(f"task:{ids['a2']}", "move", after=f"task:{ids['a']}")[0], 200)
        self.assertEqual(self.gt.moves[-1], (G1, "a2", None, "a"))       # first under its parent
        self.assertEqual(self.act(f"task:{ids['a1']}", "move", after=f"task:{ids['a2']}")[0], 200)
        self.assertEqual(self.gt.moves[-1], (G1, "a1", "a2", "a"))
        self.assertEqual(self.act(f"task:{ids['a1']}", "move", after=f"task:{ids['b']}")[0], 409)
        # a top-level task put "after" a subtask goes after that subtask's parent block
        self.assertEqual(self.act(f"task:{ids['b']}", "move", after=f"task:{ids['a1']}")[0], 200)
        self.assertEqual(self.gt.moves[-1], (G1, "b", "a", None))

    def test_google_task_after_a_local_task_goes_after_the_google_task_above_it(self):
        ids = self.ids()
        loc = self.task("Local", source="agent")
        self.act(f"task:{loc['id']}", "move", after=f"task:{ids['b']}")          # Bravo, Local, Alpha
        self.assertEqual(self.ordered()[:3], ["Bravo", "Local", "Alpha"])
        self.assertEqual(self.act(f"task:{ids['a']}", "move", after=f"task:{loc['id']}")[0], 200)
        self.assertEqual(self.gt.moves[-1], (G1, "a", "b", None))

    def test_local_moves_anchor_and_followers_stay(self):
        ids = self.ids()
        x, y = self.task("X", source="agent"), self.task("Y", source="manual")
        code, r = self.act(f"task:{x['id']}", "move", after="")
        self.assertEqual((code, r["outcome"]), (200, "moved"))
        self.assertEqual(self.ordered()[0], "X")
        self.act(f"task:{y['id']}", "move", after=f"task:{x['id']}")
        self.assertEqual(self.ordered()[:2], ["X", "Y"])
        self.act(f"task:{x['id']}", "move", after=f"task:{ids['a']}")    # X moves; Y stays at the top
        self.assertEqual(self.ordered(), ["Y", "Bravo", "Alpha", "Alpha sub", "X", "Charlie"])
        self.assertEqual(self.gt.moves, [])                               # local tasks never touch Google
        self.assertEqual(self.act(f"task:{x['id']}", "move", after=f"task:{x['id']}")[0], 400)
        self.assertEqual(self.act(f"task:{x['id']}", "move", after="task:nope")[0], 404)
        self.assertEqual(self.act(f"task:{x['id']}", "move")[0], 400)     # no args.after

    def test_google_errors(self):
        ids = self.ids()
        self.gt.fail = "Tasks POST /lists/L1/tasks/b/move: 400 bad"
        self.assertEqual(self.act(f"task:{ids['b']}", "move", after="")[0], 409)
        self.gt.fail = "HTTPSConnectionPool: timed out"
        self.assertEqual(self.act(f"task:{ids['b']}", "move", after="")[0], 503)   # the publisher retries
        self.g.gtasks = None
        self.assertEqual(self.act(f"task:{ids['b']}", "move", after="")[0], 409)

    def test_keys_loop_and_missing_anchor_fall_back(self):
        rows = [{"id": "p", "source": "agent", "anchor": "q", "position": "1", "created": "c1"},
                {"id": "q", "source": "agent", "anchor": "p", "position": "1", "created": "c2"},
                {"id": "r", "source": "agent", "anchor": "gone", "position": "1", "created": "c3"}]
        k = order.keys(rows, [])
        self.assertEqual(k["r"], "zc3")
        self.assertTrue(all(isinstance(v, str) and v for v in k.values()))


# ------------------------------------------------------------------------------------------------ pins
class PinBridge:
    """Answers mail() with queued reads and mailpin() with a result; records the pin calls."""

    def __init__(self):
        self.reads, self.pins, self.pin_result = [], [], None

    def online(self, within_s=180):
        return True

    def mail(self, timeout=200):
        return self.reads.pop(0)

    def mailpin(self, conv, pin, timeout=300):
        self.pins.append((conv, pin))
        return self.pin_result or SimpleNamespace(ok=True, signed_in=True, error=None, status=200,
                                                  body=json.dumps({"done": True, "found": True,
                                                                   "state": "pinned" if pin else "unpinned"}))


def read(rows):
    return SimpleNamespace(ok=True, signed_in=True, error=None, status=200,
                           body=json.dumps({"rows": rows, "boxes": 2, "url": "https://outlook.cloud.microsoft/mail/"}))


def orow(conv, when, subject, sender="Acme HR", frm="hr@acme.com", flags="Unread", aria="", preview="Body text"):
    return {"conv": conv, "box": "Focused", "sender": sender, "subject": subject, "when": when, "preview": preview,
            "from": frm, "unread": True, "flags": flags, "aria": aria or f"{flags} {sender} {subject} {when} {preview}"}


Northbridge = orow("AAQkNB01=", "", "", sender="Alex P", frm="", flags="Collapsed Has attachments Pinned",
           aria="Collapsed Has attachments Pinned Alex P Northbridge Ventures - Shortlists Thu 05/11 "
                "Hi All, first-round interviews tomorrow from 11:30 to 12:00", preview="")


class TestPins(Base):
    def setUp(self):
        super().setUp()
        self.br = PinBridge()
        self.owa = OwaMail(self.cfg, NOW.tzinfo, self.store, self.br, self.clock, sleep=lambda s: None, background=False)
        self.g.owa = self.owa
        self.changes = []
        self.owa.on_change = lambda: self.changes.append(1)

    def read_now(self, rows, at=None):
        self.clock.t = at or self.clock.t
        self.store.put("owa_slot", None)
        self.br.reads.append(read(rows))
        self.g.sync_mail(self.clock())

    def act(self, ref, action, **args):
        return owner.act(self.g, ref, action, args)

    def test_pinned_rows_kept_not_triaged_and_shown(self):
        new = orow("AAQkN1=", "09:40", "Deadline: submit the form")
        self.read_now([Northbridge, new])
        self.assertEqual([m["subject"] for m in self.triage.calls], ["Deadline: submit the form"])   # Northbridge never triaged
        st = state.build(self.g, self.clock())
        self.assertEqual(len(st["pinned"]), 1)
        p = st["pinned"][0]
        self.assertEqual((p["subject"], p["from"], p["when"], p["pinned"]),
                         ("Northbridge Ventures - Shortlists", "Alex P", "05 Nov", True))
        self.assertTrue(p["preview"].startswith("Hi All"))
        self.assertNotIn("", json.dumps(p))                 # Outlook's icon glyphs are dropped
        self.assertEqual(p["ref"], mail_ref("owa:AAQkNB01=|pinned"))
        self.assertFalse(st["mail"][0]["pinned"])
        self.assertEqual(self.store.mail_row(st["mail"][0]["id"])["conv"], "AAQkN1=")
        # the next read replaces the set: unpinned in Outlook -> gone here
        self.read_now([new], at=NOW + timedelta(minutes=31))
        self.assertEqual(state.build(self.g, self.clock())["pinned"], [])

    def test_a_triaged_mail_that_he_pinned_in_outlook_keeps_its_ref(self):
        self.read_now([orow("AAQkN1=", "09:40", "Deadline: submit the form")])
        mref = state.build(self.g, self.clock())["mail"][0]["ref"]
        self.read_now([orow("AAQkN1=", "", "Deadline: submit the form", flags="Pinned")], at=NOW + timedelta(minutes=31))
        st = state.build(self.g, self.clock())
        self.assertEqual(st["pinned"][0]["ref"], mref)            # same item, same ref
        self.assertTrue(st["mail"][0]["pinned"])

    def test_pin_from_the_page_goes_to_outlook_then_the_read_confirms(self):
        self.read_now([orow("AAQkN1=", "09:40", "Deadline: submit the form")])
        mref = state.build(self.g, self.clock())["mail"][0]["ref"]
        self.clock.t = NOW + timedelta(minutes=5)
        code, r = self.act(mref, "pin")
        self.assertEqual((code, r["outcome"]), (200, "pinned"))
        self.assertEqual(self.br.pins, [("AAQkN1=", True)])
        st = state.build(self.g, self.clock())
        self.assertTrue(st["mail"][0]["pinned"])                  # shown at once (pending)
        self.assertEqual([(p["ref"], p["pending"]) for p in st["pinned"]], [(mref, True)])
        self.assertEqual(self.changes, [1])
        self.assertIn("Pinned an email in Outlook (ACME)", self.store.activity(1)[0]["text"])
        # a read that started BEFORE the job finished doesn't overrule it
        self.read_now([orow("AAQkN1=", "09:40", "Deadline: submit the form")], at=NOW + timedelta(minutes=4))
        self.assertTrue(state.build(self.g, self.clock())["mail"][0]["pinned"])
        # a later read confirms it (Outlook now shows it pinned) and the pending entry goes
        self.read_now([orow("AAQkN1=", "", "Deadline: submit the form", flags="Pinned")], at=NOW + timedelta(minutes=31))
        st = state.build(self.g, self.clock())
        self.assertEqual([(p["ref"], p["pending"]) for p in st["pinned"]], [(mref, False)])
        self.assertEqual(self.store.get("mail_pin_pending"), {})

    def test_unpin_a_pinned_only_item(self):
        self.read_now([Northbridge])
        ref = state.build(self.g, self.clock())["pinned"][0]["ref"]
        code, r = self.act(ref, "unpin")
        self.assertEqual((code, r["outcome"]), (200, "unpinned"))
        self.assertEqual(self.br.pins, [("AAQkNB01=", False)])
        self.assertEqual(state.build(self.g, self.clock())["pinned"], [])
        self.assertEqual(self.act(ref, "note", text="Interview prep")[0], 200)   # other actions resolve too

    def test_a_failed_job_is_logged_and_the_page_goes_back(self):
        self.read_now([orow("AAQkN1=", "09:40", "Deadline: submit the form")])
        mref = state.build(self.g, self.clock())["mail"][0]["ref"]
        cases = [(SimpleNamespace(ok=True, body=json.dumps({"done": False, "found": False, "state": "unknown"}), error=None),
                  "wasn't in the Outlook list"),
                 (SimpleNamespace(ok=False, body="", error="refused: op not allowed: mailpin", signed_in=None),
                  "needs a reload (version 1.3.0)"),
                 (SimpleNamespace(ok=False, body="", error="needs sign-in", signed_in=False), "sign in again"),
                 (SimpleNamespace(ok=True, body=json.dumps({"done": True, "found": True, "state": "unpinned"}), error=None),
                  "didn't change")]
        for res, said in cases:
            self.br.pin_result = res
            self.assertEqual(self.act(mref, "pin")[0], 200)
            st = state.build(self.g, self.clock())
            self.assertFalse(st["mail"][0]["pinned"])
            self.assertEqual(st["pinned"], [])
            self.assertIn(said, self.store.activity(1)[0]["text"])
            self.assertNotIn("Deadline", self.store.activity(1)[0]["text"])     # the activity log is public

    def test_refusals(self):
        self.read_now([orow("AAQkN1=", "09:40", "Deadline: submit the form")])
        mref = state.build(self.g, self.clock())["mail"][0]["ref"]
        self.store.add_mail(id="graph-1", received=NOW.isoformat(), sender="X", subject="Graph mail", important=0)
        self.assertEqual(self.act(mail_ref("graph-1"), "pin")[0], 409)            # no Outlook conversation id
        self.g.owa = None
        self.assertEqual(self.act(mref, "pin")[0], 409)
        self.assertEqual(self.br.pins, [])

    def test_pinned_item_parsing(self):
        p = pinned_item(Northbridge, NOW)
        self.assertEqual(p["subject"], "Northbridge Ventures - Shortlists")
        self.assertEqual(p["received"][:10], "2026-11-05")
        self.assertIsNone(pinned_item(orow("c", "10:00", "Not pinned"), NOW))
        self.assertIsNone(pinned_item(dict(Northbridge, conv=""), NOW))
        timed = pinned_item(orow("AAQkT=", "Fri 22:48", "Timed pin", flags="Pinned"), NOW)
        self.assertEqual(timed["id"], "owa:AAQkT=|2026-11-20T22:48")
        self.assertEqual(timed["when"], "Fri 22:48")

    def test_headless_reader_uses_the_bridge_mailpin(self):
        src = owaheadless.lib_function("mailPin")
        self.assertTrue(src.startswith("async function mailPin(opts)") and src.rstrip().endswith("}"))
        self.assertIn("Keep this message at the top", src)
        h = owaheadless.HeadlessOutlook(brave=ROOT / "nope.exe", profile=ROOT / "nope")
        self.assertIn("refused", h.mailpin("bad conv id", True).error)


# ------------------------------------------------------------------------------- notes from the PC page
class TestNotesStoredHere(Base):
    """The PC page posts straight to /api/owner/act (no publisher): the Guardian stores notes, mutes and snoozes
    in _shared/notes itself (like agentlive for the other agents)."""

    def act(self, ref, action, **args):
        return owner.act(self.g, ref, action, args)

    def test_note_mute_unmute_snooze_reach_the_store(self):
        t = self.task("Write the memo")
        ref = f"task:{t['id']}"
        self.assertEqual(self.act(ref, "note", text="Ask Priya first")[0], 200)
        self.assertEqual(self.notes.get(ref), "Ask Priya first")
        self.assertEqual(self.act(ref, "note", text="Ask Priya first")[0], 200)      # idempotent
        code, r = self.act(ref, "note", text="")
        self.assertEqual((code, r["detail"]), (200, "Note removed"))
        self.assertEqual(self.notes.get(ref), "")
        self.act(ref, "mute")
        self.assertTrue(self.notes.muted(ref))
        self.act(ref, "mute", scope="similar")
        self.assertIn(f"due:{t['id']}:", self.notes.mutes)
        self.act(ref, "unmute")
        self.assertFalse(self.notes.muted(ref))
        self.assertFalse(self.notes.muted(f"due:{t['id']}:2026-11-23"))          # the covering prefix went too
        self.notes.mutes.add("held:guardian:")
        self.act("held:guardian:x1", "unmute")
        self.assertFalse(self.notes.muted("held:guardian:x1"))
        until = (NOW + timedelta(hours=2)).isoformat()
        self.act("held:guardian:x2", "snooze", until=until)
        self.assertTrue(self.notes.snoozed("held:guardian:x2", NOW))
        self.act(ref, "snooze", minutes=90)                       # a task snooze holds its pings too
        self.assertTrue(self.notes.snoozed(ref, NOW))

    def test_mail_mute_uses_the_short_ref(self):
        self.src.q = [{"id": "m1", "received": NOW - timedelta(minutes=30), "sender": "A", "sender_addr": "a@acme.com",
                       "subject": "Hello", "body": "x", "importance": "normal", "focused": True,
                       "link": "", "org": "Acme"}]
        self.g.sync_mail(NOW)
        self.act("mail:m1", "mute")
        self.assertTrue(self.notes.muted(mail_ref("m1")))


if __name__ == "__main__":
    unittest.main()
