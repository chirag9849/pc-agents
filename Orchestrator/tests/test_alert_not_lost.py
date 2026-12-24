"""A warning that could not go out is sent again, once (second look, 22 Dec 2026). With the internet down the hub and
ntfy both fail; the incident was then kept as opened and nothing ever reached the owner."""
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

from orchestrator import supervisor


class AlertNotLost(unittest.TestCase):
    def setUp(self):
        self.ways, self.sent = [], []
        for p in (mock.patch.object(supervisor, "STATE", Path(tempfile.mkdtemp()) / "supervisor.json"),
                  mock.patch.object(supervisor, "discover", lambda: {}), mock.patch.object(supervisor.ledger, "record")):
            p.start()
            self.addCleanup(p.stop)

        def send(key, *a):
            self.sent.append(key)
            return self.ways.pop(0)
        self.sup = supervisor.Supervisor(send=send, restart=lambda *a: "", tasks=lambda: {})

    def test_sent_again_until_it_goes_out_then_never(self):
        self.ways = ["failed", "failed", "ntfy"]
        for _ in range(6):
            self.sup.open_incident("down:guardian", "Guardian hub is down", "x", False)
        self.assertEqual(len(self.sent), 3)
        self.assertEqual(self.sup.s["incidents"]["down:guardian"]["sent"], "ntfy")

    def test_a_quiet_incident_stays_quiet(self):
        for _ in range(3):
            self.sup.open_incident("session:academic", "t", "x", True, ping=False)
        self.assertEqual(self.sent, [])

    @unittest.skipIf(supervisor.flow is None, "the flow watchdog is not installed")
    def test_a_flow_warning_too_and_only_through_the_hub(self):
        now = datetime(2026, 12, 22, 12, 0, tzinfo=supervisor.TZ)
        key = supervisor.flowwatch.DEFAULT_RULES[0].key
        f = supervisor.flowwatch.DEFAULT_RULES[0]
        found = mock.Mock(key=key, title="t", body="b", seen=0, expected=9, window_h=3)
        self.sup.agents = {"guardian": {}, "equity": {}}
        self.ways = ["failed", "hub"]
        with mock.patch.object(supervisor.flow, "enabled", lambda: True), mock.patch.object(supervisor.flow, "alarm_event"), \
                mock.patch.object(supervisor.flowwatch, "check", lambda *a, **k: [found]):
            for n, up in enumerate((True, False, True, True)):
                self.sup.s["agents"] = {"guardian": {"up": True}, "equity": {"up": True}}
                if not up:
                    self.sup.s["agents"]["guardian"] = {}
                self.sup.check_flow(now + timedelta(minutes=5 * n), rows=[])
                self.assertEqual(len(self.sent), [1, 1, 2, 2][n], (n, f.key))


if __name__ == "__main__":
    unittest.main()
