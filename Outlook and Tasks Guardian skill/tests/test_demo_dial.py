"""The demo's day dial (2026-12-02 review): `python -m guardian demo --serve` showed "0 pings" on its dial because a dry
run wrote nothing anywhere. The dry engine now keeps its would-be ledger lines in memory (demo_events) and /api/ledger
serves them on the demo server only. Nothing reaches the shared ledger file, and no real ping is sent.
"""
import http.client
import json
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from guardian import demo, engine, server  # noqa: E402


class DemoDial(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="guardian-demo-"))
        cls.p = [mock.patch.object(demo, "DATA", cls.tmp)]
        if engine._ledger is not None:
            cls.p += [mock.patch.object(engine._ledger, "EVENTS", cls.tmp / "events.jsonl"),
                      mock.patch.object(engine._ledger, "record", side_effect=AssertionError("demo wrote the ledger"))]
        for p in cls.p:
            p.start()
        cls.g = demo.run(use_claude=False)
        cls.srv = server.serve(cls.g, "127.0.0.1", 0, "")
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()
        for p in cls.p:
            p.stop()

    def get(self, path):
        c = http.client.HTTPConnection("127.0.0.1", self.srv.server_address[1], timeout=10)
        c.request("GET", path)
        r = c.getresponse()
        out = r.status, json.loads(r.read())
        c.close()
        return out

    def test_the_demo_day_has_pings_and_quiet_work(self):
        evs = list(self.g.demo_events)
        self.assertTrue(any(e["kind"] == "ping" for e in evs), [e["kind"] for e in evs])
        self.assertTrue(any(e["kind"] != "ping" for e in evs))
        self.assertTrue(all(e["origin"] == "demo" for e in evs))
        self.assertEqual(len({e["id"] for e in evs}), len(evs))

    def test_api_ledger_serves_the_made_up_day(self):
        code, body = self.get("/api/ledger")
        self.assertEqual(code, 200)
        self.assertTrue(body["events"])
        self.assertIn("guardian", body["agents"])
        self.assertTrue(all(e["ts"].startswith(body["day"]) for e in body["events"]))

    def test_state_says_demo(self):
        code, body = self.get("/api/state")
        self.assertEqual((code, body["mode"]), (200, "demo"))

    def test_nothing_reached_the_shared_ledger(self):
        self.assertFalse((self.tmp / "events.jsonl").exists())


if __name__ == "__main__":
    unittest.main()
