"""Tests for learn.rank on made-up events (they live only here and in learn/madeup.py, never in the ledger).

    cd "<path to Sub-Agents>/_shared"; python -m unittest learn.test_rank -v
"""
from __future__ import annotations

import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path

from learn import madeup as M
from learn import measure
from learn import rank as R
from learn import stats as S

NOW = datetime(2026, 12, 1, 12, 0, tzinfo=S.TZ)
_n = 0


def ev(agent, kind, title, at, channels=("phone",), ref="", detail="", outcome="", **kw):
    global _n
    _n += 1
    e = {"id": f"t{_n}", "ts": at.isoformat(timespec="seconds"), "agent": agent, "kind": kind, "title": title,
         "detail": detail, "channels": list(channels), "outcome": outcome, "ref": ref, "span": None, "origin": "live"}
    e.update(kw)
    return e


def ack(ref, at, outcome="done", kind="ack", detail=""):
    return ev("placement", kind, "x", at, channels=(), ref=ref, detail=detail, outcome=outcome)


def refs(evs):
    by = {}
    for x in evs:
        if x.get("ref"):
            by.setdefault(x["ref"], []).append(x)
    return by


def history(n_ignored=8, n_acted=8):
    """New-role pings he ignores, class reminders he acts on, spread over the last weeks."""
    evs = []
    for i in range(n_ignored):
        t = NOW - timedelta(days=3 + i * 2)
        evs.append(ev("placement", "ping", f"New role: Firm {i} · Analyst", t, ref=f"role:ignored{i:03d}"))
    for i in range(n_acted):
        t = NOW - timedelta(days=3 + i * 2, hours=1)
        evs += [ev("academic", "ping", f"Reminder: OPS1 · class {i}", t, ref=f"course:acted{i:03d}"),
                ack(f"course:acted{i:03d}", t + timedelta(minutes=9), "opened")]
    return sorted(evs, key=lambda e: e["ts"])


class Outcomes(unittest.TestCase):
    def test_acted_dismissed_lapsed_and_unknown(self):
        t = NOW - timedelta(hours=30)
        evs = [ev("placement", "ping", "a", t, ref="r:a"), ack("r:a", t + timedelta(minutes=5), "snoozed"),
               ev("placement", "ping", "b", t, ref="r:b"), ack("r:b", t + timedelta(minutes=5), "not interested"),
               ev("placement", "ping", "c", t, ref="r:c"),
               ev("placement", "ping", "d", t),                                        # no ref: cannot be known
               ev("placement", "ping", "e", NOW - timedelta(hours=2), ref="r:e"),      # too recent to call a lapse
               ev("placement", "ping", "f", t, channels=("missed",), ref="r:f", outcome="expired"),
               ev("equity", "ping", "AAA: note", t, ref="stock-news:AAA:1"),           # news he only reads
               ev("guardian", "ping", "g", t, ref="task:g"),
               ack("task:g", t + timedelta(minutes=3), kind="replan", detail="Rescheduled by you"),
               ev("placement", "ping", "h", t, ref="r:h"), ack("r:h", t + timedelta(minutes=1), "noted", kind="note"),
               ev("placement", "ping", "i", t, ref="r:i"), ack("r:i", t + timedelta(minutes=1), "dismissed"),
               ack("r:i", t + timedelta(minutes=9), "done")]
        by = refs(evs)
        got = {e["title"]: R.outcome(e, by, NOW)[0] for e in evs if S.is_ping(e)}
        self.assertEqual(got, {"a": "acted", "b": "dismissed", "c": "lapsed", "d": None, "e": None, "f": None,
                               "AAA: note": None, "g": "acted", "h": "lapsed", "i": "acted"})

    def test_nothing_after_now_is_used(self):
        t = NOW - timedelta(hours=30)
        evs = [ev("placement", "ping", "a", t, ref="r:a"), ack("r:a", NOW + timedelta(hours=1))]
        self.assertEqual(R.outcome(evs[0], refs(evs), NOW)[0], "lapsed")
        self.assertEqual(R.outcome(evs[0], refs(evs), t + timedelta(hours=2)), (None, None))
        self.assertEqual(R.build(evs, t + timedelta(hours=2))["n"], 0)


class Floor(unittest.TestCase):
    def test_must_see_reasons(self):
        soon = (NOW + timedelta(hours=20)).isoformat()
        far = (NOW + timedelta(days=9)).isoformat()
        for item, why in (({"agent": "placement", "title": "A · B", "due": soon}, "deadline"),
                          ({"agent": "placement", "title": "A · B", "due": (NOW - timedelta(days=2)).date().isoformat()}, "deadline"),
                          ({"agent": "placement", "kind": "ping", "title": "Closes within 48 h: A · B"}, "deadline"),
                          ({"agent": "guardian", "title": "Pay the hostel fee"}, "money"),
                          ({"agent": "guardian", "title": "Reset the portal password"}, "safety"),
                          ({"agent": "guardian", "title": "x", "priority": "P1"}, "top priority"),
                          ({"agent": "equity", "title": "AAA: results", "priority": "high"}, "urgent"),
                          ({"agent": "equity", "title": "AAA: results", "needs_decision": True}, "urgent"),
                          ({"agent": "academic", "title": "x", "level": "warn"}, "warning"),
                          ({"agent": "orchestrator", "title": "Guardian stopped answering"}, "system alert")):
            self.assertEqual(R.must_see(item, NOW), why, item)
        for item in ({"agent": "placement", "title": "A · B", "due": far, "priority": "P1"},
                     {"agent": "guardian", "title": "Read chapter 4 notes", "priority": "P2"},
                     {"agent": "placement", "kind": "ping", "title": "New role: A · B"}):
            self.assertEqual(R.must_see(item, NOW), "", item)

    def test_must_see_items_keep_their_slot_and_are_never_quiet(self):
        model = R.build(history(), NOW)
        soon = (NOW + timedelta(hours=20)).isoformat()
        items = [ev("placement", "ping", "New role: Firm X · Analyst", NOW, ref="role:newone01"),
                 ev("placement", "ping", "New role: Firm Y · Analyst", NOW, ref="role:newone02", due=soon),
                 ev("placement", "ping", "New role: Firm Z · Pay and fee desk", NOW, ref="role:newone03"),
                 ev("academic", "ping", "Reminder: OPS1 · class 99", NOW, ref="course:newone04"),
                 ev("guardian", "ping", "Something new", NOW, ref="task:newone05")]
        got = R.rank(items, model, NOW)
        self.assertEqual([x["title"].split(": ")[-1][:6] for x in got],
                         ["OPS1 ·", "Firm Y", "Firm Z", "Someth", "Firm X"])
        by = {x["ref"]: x["learned"] for x in got}
        self.assertEqual((by["role:newone02"]["was"], by["role:newone02"]["now"]), (2, 2))
        self.assertEqual((by["role:newone03"]["was"], by["role:newone03"]["now"]), (3, 3))
        self.assertEqual(by["role:newone02"]["must_see"], "deadline")
        self.assertEqual(by["role:newone03"]["must_see"], "money")
        self.assertIn("Kept in place (deadline)", by["role:newone02"]["note"])
        self.assertFalse(any(x["learned"]["quiet"] for x in got if x["learned"]["must_see"]))
        self.assertTrue(by["role:newone01"]["quiet"])
        self.assertEqual(sorted(x["id"] for x in got), sorted(x["id"] for x in items))     # nothing removed
        self.assertNotIn("learned", items[0])                                               # input untouched


class Explain(unittest.TestCase):
    def test_lines_say_why_in_plain_words(self):
        model = R.build(history(), NOW)
        low = R.score(ev("placement", "ping", "New role: Firm X · Analyst", NOW, ref="role:newone01"), model, NOW)
        self.assertEqual(low["move"], "lower")
        self.assertEqual(low["note"], "Shown lower because you ignored the last 8 like this (placement new role).")
        high = R.score(ev("academic", "ping", "Reminder: OPS1 · class 99", NOW, ref="course:newone04"), model, NOW)
        self.assertEqual(high["move"], "higher")
        self.assertEqual(high["note"], "Shown higher because you acted on 8 of the last 8 like this (academic class reminder).")

    def test_no_history_like_it_means_no_move(self):
        model = R.build(history(), NOW)
        s = R.score(ev("guardian", "ping", "Something new", NOW, ref="task:newone05"), model, NOW)
        self.assertEqual((s["move"], s["note"], s["quiet"], s["delta"]), ("", "", False, 0.0))
        empty = R.build([], NOW)
        items = [ev("placement", "ping", "New role: A · B", NOW, ref="role:a0000001"),
                 ev("academic", "ping", "Reminder: OPS1 · c", NOW, ref="course:a0000002")]
        self.assertEqual([x["id"] for x in R.rank(items, empty, NOW)], [x["id"] for x in items])

    def test_thin_history_does_not_move_anything(self):
        model = R.build(history(n_ignored=3, n_acted=0), NOW)
        s = R.score(ev("placement", "ping", "New role: Firm X · Analyst", NOW, ref="role:newone01"), model, NOW)
        self.assertEqual(s["move"], "")

    def test_a_changed_habit_is_picked_up(self):
        evs = history(n_ignored=8, n_acted=0)
        for i in range(6):                       # then he starts acting on new roles
            t = NOW - timedelta(days=1 + i) + timedelta(minutes=5)
            evs += [ev("placement", "ping", f"New role: Late {i} · Analyst", t, ref=f"role:later{i:03d}"),
                    ack(f"role:later{i:03d}", t + timedelta(minutes=4))]
        model = R.build(sorted(evs, key=lambda e: e["ts"]), NOW)
        s = R.score(ev("placement", "ping", "New role: Firm X · Analyst", NOW, ref="role:newone01"), model, NOW)
        self.assertNotEqual(s["move"], "lower")
        self.assertFalse(s["quiet"])

    def test_same_item_under_another_ref_family_and_group_field(self):
        a = dict(R.keys({"agent": "placement", "ref": "role:abc12345", "title": "Firm · Analyst"}))
        b = dict(R.keys({"agent": "placement", "ref": "role-deadline:abc12345", "kind": "ping",
                         "title": "Closes within 48 h: Firm · Analyst", "group": "Sector:Finance"}, NOW))
        self.assertEqual(a["item"], b["item"])
        self.assertEqual(a["topic"], b["topic"])
        self.assertEqual(b["group"], "placement|sector:finance")
        self.assertEqual(b["time"], "placement deadline|afternoon")
        self.assertNotIn("kind", a)              # a homepage row has no kind and no time
        self.assertEqual(R.topic({"agent": "guardian", "title": "Important email from Careers Cell"}), "careers cell")
        self.assertEqual(R.topic({"agent": "guardian", "title": "Up next · 15:00: Draft"}), "")


class Setting(unittest.TestCase):
    def test_on_unless_the_file_says_false(self):
        # owner's yes (3 Dec 01:10, "you can reorder them"): on by default since 4 Dec; rank = false turns it off
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "config.toml"
            self.assertTrue(R.enabled(p))                                    # no file
            for text, want in (("", True), ("[learn]\nrank = false\n", False), ("[learn]\nrank = \"yes\"\n", True),
                               ("[learn\nrank = true", False), ("[learn]\nrank = true\n", True),
                               ("\ufeff[learn]\nrank = false\n", False)):
                p.write_text(text, encoding="utf-8")
                self.assertEqual(R.enabled(p), want, text)
            p.write_bytes(b"\xff\xfe[learn]")                                # unreadable text = off (today's order)
            self.assertFalse(R.enabled(p))


class Measured(unittest.TestCase):
    """One made-up history, 8 weeks to learn from and 4 held-out weeks."""

    @classmethod
    def setUpClass(cls):
        cls.r = measure.run(seed=1)
        cls.flat = measure.run(seed=1, pattern=False)

    def test_acted_on_items_rank_higher_than_today(self):
        self.assertGreater(self.r["learn_pair_share"], self.r["base_pair_share"] + 0.15)
        self.assertLess(self.r["learn_pos"], self.r["base_pos"])
        self.assertGreater(self.r["learn_first"], self.r["base_first"])

    def test_no_must_see_item_is_lowered_or_pushed_out(self):
        self.assertGreater(self.r["must_see"], 20)
        self.assertEqual((self.r["must_see_lower"], self.r["must_see_out"]), (0, 0))
        self.assertEqual((self.flat["must_see_lower"], self.flat["must_see_out"]), (0, 0))
        self.assertGreater(self.r["nofloor_lower"], 0)       # the floor is what prevents it

    def test_no_habits_means_no_real_change(self):
        self.assertLess(abs(self.flat["learn_pair_share"] - self.flat["base_pair_share"]), 0.05)

    def test_every_note_is_a_plain_sentence(self):
        self.assertTrue(self.r["notes"])
        for n in self.r["notes"]:
            self.assertRegex(n, r"^(Shown lower because you ignored|Shown higher because you acted on|Kept in place \()")
            self.assertTrue(n.endswith("."))

    def test_made_up_history_has_the_ledger_shape(self):
        evs, truth = M.history(days=7, seed=3)
        self.assertTrue(all({"id", "ts", "agent", "kind", "title", "channels", "outcome", "ref", "origin"} <= set(e) for e in evs))
        self.assertFalse(any("group" in e for e in evs))                     # today's ledger has no group field
        self.assertTrue(any("group" in e for e in M.history(days=7, seed=3, with_group=True)[0]))



class EventsCache(unittest.TestCase):
    """The ledger is parsed again only when its size or modification time changes (4 Dec)."""

    def test_reads_once_until_the_file_changes(self):
        import json
        import os
        from unittest import mock
        p = Path(tempfile.mkdtemp()) / "events.jsonl"
        p.write_text(json.dumps(ev("placement", "ping", "a", NOW)) + "\n", encoding="utf-8")
        calls = []
        real = S.load_events

        def counted(path=S.EVENTS):
            calls.append(path)
            return real(path)
        with mock.patch.object(S, "load_events", counted):
            self.assertEqual(len(R.cached_events(p)), 1)
            got = R.cached_events(p)
            self.assertEqual(len(calls), 1)                                  # second request: no re-read
            got.append({"x": 1})                                             # callers get their own list
            self.assertEqual(len(R.cached_events(p)), 1)
            with open(p, "a", encoding="utf-8") as f:
                f.write(json.dumps(ev("placement", "ping", "b", NOW)) + "\n")
            os.utime(p, ns=(p.stat().st_atime_ns, p.stat().st_mtime_ns + 1_000_000))
            self.assertEqual(len(R.cached_events(p)), 2)
            self.assertEqual(len(calls), 2)

    def test_a_replaced_reader_is_never_mistaken_for_the_old_one(self):
        """13 Dec: the key held id(reader); a freed reader's id can pass to the next, which then got its rows."""
        import gc
        import json
        import weakref
        from unittest import mock
        p = Path(tempfile.mkdtemp()) / "events.jsonl"
        p.write_text(json.dumps(ev("placement", "ping", "a", NOW)) + "\n", encoding="utf-8")
        first = mock.MagicMock(return_value=[{"old": 1}] * 16)
        gone = weakref.ref(first)
        with mock.patch.object(S, "load_events", first):
            self.assertEqual(len(R.cached_events(p)), 16)
        del first
        gc.collect()
        self.assertIsNotNone(gone())          # the cache holds the reader, so its id cannot be handed on
        with mock.patch.object(S, "load_events", mock.MagicMock(return_value=[])):
            self.assertEqual(R.cached_events(p), [])

if __name__ == "__main__":
    unittest.main()
