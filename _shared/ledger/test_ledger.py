"""The shared ledger survives a damaged line (2026-12-02 review): one bad line in events.jsonl used to make read() raise,
so the Orchestrator's /api/overview and /api/ledger answered 500, every agent's record() raised after writing, and the
site publisher stopped. Temp files only: never the real events.jsonl.

    python -m unittest discover -s _shared/ledger      (from the repo root)
"""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ledger  # noqa: E402


class DamagedLines(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.p = [mock.patch.object(ledger, "EVENTS", self.tmp / "events.jsonl"),
                  mock.patch.object(ledger, "LOGDIR", self.tmp / "log")]
        for p in self.p:
            p.start()

    def tearDown(self):
        for p in self.p:
            p.stop()

    def write(self, *lines):
        with open(ledger.EVENTS, "a", encoding="utf-8") as f:
            for ln in lines:
                f.write(ln + "\n")

    def test_bad_lines_are_skipped_and_good_ones_kept(self):
        ledger.record("guardian", "ping", "Up next: one 😀 | two\nthree", channels=["popup"], ref="task:1")
        self.write('{"id": "half"}', "null", "[1, 2]", '"text"', '{"ts": 5}', '{"ts": ""}', "{broken")
        ledger.record("equity", "ping", "Nifty moved", channels=["phone"], ref="stock:X")
        evs = ledger.read()
        self.assertEqual([e["title"] for e in evs], ["Up next: one 😀 | two\nthree", "Nifty moved"])
        self.assertEqual(len(ledger.read(evs[0]["ts"][:10])), 2)
        self.assertEqual(ledger.days(), [evs[0]["ts"][:10]])

    def test_missing_fields_get_empty_values(self):
        self.write(json.dumps({"ts": "2026-12-02T10:00:00+05:30", "title": None, "channels": "phone", "agent": 7, "span": 3}))
        e, = ledger.read()
        self.assertEqual((e["agent"], e["kind"], e["title"], e["detail"], e["channels"]), ("7", "", "", "", []))
        p = ledger.render_day("2026-12-02")              # the Markdown day log still renders
        self.assertIn("1 events", p.read_text(encoding="utf-8"))

    def test_record_still_works_after_a_bad_line(self):
        self.write('{"id": "half"}')
        ev = ledger.record("guardian", "task", "Draft the note", ref="task:2")
        self.assertEqual([e["id"] for e in ledger.read()], [ev["id"]])

    def test_a_ping_whose_phone_push_failed_is_still_one_ping_in_plain_words(self):
        """22 Dec 2026: "Urgent 1" beside "0 pings", and the line said "Phone push failed: SSLError"."""
        ledger.record("equity", "ping", "NVDA", "Stock alert \u00b7 Curbs. \u00b7 Phone push failed: SSLError", channels=[], ref="stock:X")
        ledger.record("placement", "ping", "Role", "New \u00b7 Phone push failed: ntfy answered HTTP 500", channels=["popup"])
        ledger.record("placement", "ping", "Quiet", "Not sent: you muted this", channels=[], outcome="muted")
        a, b, c = ledger.read()
        self.assertEqual(a["detail"], "Stock alert \u00b7 Curbs. \u00b7 It did not reach your phone.")
        self.assertEqual(b["detail"], "New \u00b7 It did not reach your phone.")
        self.assertEqual([ledger.is_ping(e) for e in (a, b, c)], [True, True, False])
        self.assertTrue(a["unsent"])
        self.assertNotIn("unsent", b)

    def test_a_torn_last_line_and_odd_channels(self):
        ev = ledger.record("guardian", "ping", "Kept", channels=["popup"])
        self.write(json.dumps({"ts": "2026-12-02T11:00:00+05:30", "title": "odd", "channels": [1, None, "phone"]}))
        with open(ledger.EVENTS, "ab") as f:            # a write cut off inside a multi-byte character
            f.write('{"ts": "2026-12-02T12:00:00+05:30", "title": "café'.encode()[:-1])
        evs = ledger.read()
        self.assertIn("odd", [e["title"] for e in evs])
        self.assertEqual([e for e in evs if e["title"] == "odd"][0]["channels"], ["1", "phone"])
        self.assertIn(ev["id"], [e["id"] for e in evs])
        ledger.render_day("2026-12-02")                   # the Markdown day log still renders

    def test_the_event_after_a_torn_last_line_is_kept(self):
        ledger.record("guardian", "mail", "first", render=False)
        with open(ledger.EVENTS, "a", encoding="utf-8") as f:     # a power cut: the last line has no newline
            f.write('{"id": "torn", "ts": "2026-12-02T10:00:00+05:30", "title": "half wri')
        ledger.record("guardian", "mail", "second", render=False)
        ledger.record("guardian", "mail", "third", render=False)
        self.assertEqual([e["title"] for e in ledger.read()], ["first", "second", "third"])


if __name__ == "__main__":
    unittest.main()
