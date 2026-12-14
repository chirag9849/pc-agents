"""An agent switched off on purpose (Academic) gets no "is down" alert, old or new."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from orchestrator import supervisor


class OffAgents(unittest.TestCase):
    def _state(self, data):
        tmp = Path(tempfile.mkdtemp())
        state = tmp / "supervisor.json"
        state.write_text(json.dumps(data), encoding="utf-8")
        return state

    def test_the_old_down_alert_of_an_off_agent_is_left_out_and_it_reads_paused(self):
        state = self._state({"checked_at": None, "incidents": {
            "down:academic": {"key": "down:academic", "title": "Academic is down", "since": "2026-11-27T22:30:00+05:30"},
            "portal:academic": {"key": "portal:academic", "title": "Academic: sign in again", "since": "2026-12-13T10:00:00+05:30"},
            "down:equity": {"key": "down:equity", "title": "Equity is down", "since": "2026-12-13T10:00:00+05:30"},
        }})
        shown = {"academic": {"num": 3, "short": "Academic"}, "equity": {"num": 4, "short": "Equity"}}
        with mock.patch.object(supervisor, "STATE", state), mock.patch.object(supervisor, "shown_agents", lambda: shown), \
                mock.patch.object(supervisor, "OFF", frozenset({"academic"})), mock.patch.object(supervisor, "HIDDEN", frozenset()):
            out = supervisor.summary()
        self.assertEqual(sorted(i["key"] for i in out["incidents"]), ["down:equity", "portal:academic"])
        off = {a["id"]: a["off"] for a in out["agents"]}
        self.assertEqual(off, {"academic": True, "equity": False})

    def test_an_off_agent_alone_does_not_make_the_line_not_ok(self):
        from datetime import datetime
        now = datetime.fromisoformat("2026-12-13T15:50:00+05:30")
        state = self._state({"checked_at": "2026-12-13T15:49:00+05:30", "incidents": {},
                             "agents": {"academic": {"up": False}, "equity": {"up": True}}})
        shown = {"academic": {"num": 3, "short": "Academic"}, "equity": {"num": 4, "short": "Equity"}}
        with mock.patch.object(supervisor, "STATE", state), mock.patch.object(supervisor, "shown_agents", lambda: shown), \
                mock.patch.object(supervisor, "OFF", frozenset({"academic"})):
            self.assertTrue(supervisor.summary(now)["ok"])

    def test_no_down_alert_is_opened_and_an_old_one_is_dropped_quietly(self):
        state = self._state({"incidents": {"down:academic": {"key": "down:academic", "title": "Academic is down",
                                                              "since": "2026-11-27T22:30:00+05:30"}}})
        sent, restarts = [], []
        with mock.patch.object(supervisor, "STATE", state), mock.patch.object(supervisor, "OFF", frozenset({"academic"})), \
                mock.patch.object(supervisor, "discover", lambda: []), \
                mock.patch.object(supervisor, "probe", lambda a, st: (False, None, "refused")), \
                mock.patch.object(supervisor, "task_for", lambda num, states: "Academic task"), \
                mock.patch.object(supervisor.ledger, "record") as rec:
            sup = supervisor.Supervisor(send=lambda *a: sent.append(a) or "ping",
                                        restart=lambda *a: restarts.append(a), tasks=lambda: {"Academic task": "Ready"})
            a = {"id": "academic", "num": 3, "short": "Academic", "folder": "x", "start_args": ""}
            for _ in range(supervisor.FAILS_TO_RESTART + 2):
                sup.check_agent(a, True)
        self.assertEqual(sup.s["incidents"], {})
        self.assertEqual((sent, restarts), ([], []))
        rec.assert_not_called()                      # no "back up" or "restarted" line in the ledger

    def test_the_rule_is_only_for_down_alerts_of_off_agents(self):
        with mock.patch.object(supervisor, "OFF", frozenset({"academic"})):
            self.assertTrue(supervisor._off_down("down:academic"))
            self.assertFalse(supervisor._off_down("portal:academic"))
            self.assertFalse(supervisor._off_down("down:equity"))
            self.assertFalse(supervisor._off_down("academic"))


if __name__ == "__main__":
    unittest.main()
