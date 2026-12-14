"""One agent's bad state (a NaN / inf number, or a body the site refuses) must not stop the
publisher from pushing the other agents. Fake site and agents only: no network, no real keys."""
import json
import math
import sys
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE.parent.parent / "ledger"))
import publisher  # noqa: E402
import requests  # noqa: E402


class _Resp:
    def __init__(self, d):
        self.d = d

    def json(self):
        return self.d


class PoisonTests(unittest.TestCase):
    def test_scrub_turns_non_finite_into_none(self):
        out = publisher.scrub({"a": float("inf"), "b": [float("nan"), 1.5], "c": -float("inf")})
        self.assertEqual(out, {"a": None, "b": [None, 1.5], "c": None})
        json.dumps(out, allow_nan=False)

    def _run(self, states, push_fail=()):
        port2agent = {v: k for k, v in publisher.AGENT_PORTS.items()}
        pushed = []

        def fake_get(url, **kw):
            return _Resp(states.get(port2agent[int(url.split(":")[2].split("/")[0])], {"ok": 1}))

        p = publisher.Publisher("http://site.invalid", "made-up-token")
        p.primed, p.login_ok, p.login_checked = True, True, 1e18

        def fake_push(body):
            if body["agent"] in push_fail:
                raise requests.HTTPError("400")
            json.dumps(body, allow_nan=False)
            pushed.append(body["agent"])
            return {}
        with mock.patch.object(publisher.requests, "get", fake_get), \
                mock.patch.object(publisher, "agent_notes", lambda a: {}), \
                mock.patch.object(publisher, "relay_stats", None), \
                mock.patch.object(p, "push", fake_push):
            p.sync_states()
        return pushed

    def test_inf_in_one_agent_does_not_stop_the_rest(self):
        pushed = self._run({"equity": {"markets": {"india": {"stocks": [{"symbol": "X", "last": math.inf}]}}},
                            "guardian": {"n": float("nan")}})
        self.assertEqual(set(pushed), set(publisher.AGENT_PORTS) - publisher.OFF_SITE)   # Placement is off the site

    def test_site_refusing_one_agent_does_not_stop_the_rest(self):
        pushed = self._run({}, push_fail=("guardian",))
        self.assertEqual(set(pushed), set(publisher.AGENT_PORTS) - {"guardian"} - publisher.OFF_SITE)


class ResyncTests(unittest.TestCase):
    def test_a_failed_second_chunk_forces_a_full_resync_next_pass(self):
        evs = [{"id": f"e{i}", "ts": "2026-01-01T00:00:00+05:30", "agent": "guardian", "kind": "mail",
                "title": "t", "detail": "", "channels": []} for i in range(1600)]
        p = publisher.Publisher("http://site.invalid", "made-up-token")
        p.primed, p.login_ok, p.login_checked = True, True, 1e18
        p.sent, p.sig = {"e1"}, (10, "x")
        calls = []

        def push(body):
            calls.append(len(body["events"]))
            if len(calls) == 2:
                raise requests.ConnectionError("cut")
            return {}
        with mock.patch.object(publisher.ledger, "read", lambda *a: evs), \
                mock.patch.object(p, "_sig", lambda: (99, "y", b"")), mock.patch.object(p, "push", push):
            with self.assertRaises(requests.ConnectionError):
                p.sync_events(full=True)
        self.assertEqual((p.sent, p.sig), (set(), None))
        self.assertTrue(p._rewritten((99, "y", b"")))           # the next pass re-sends everything


if __name__ == "__main__":
    unittest.main()
