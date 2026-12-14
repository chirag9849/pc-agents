"""A HIDDEN agent's old incident ("Placement is down") stays off the homepage's Health line (2026-12-13)."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from orchestrator import supervisor


class HiddenIncidents(unittest.TestCase):
    def test_incidents_about_a_hidden_agent_are_left_out(self):
        tmp = Path(tempfile.mkdtemp())
        state = tmp / "supervisor.json"
        state.write_text(json.dumps({"incidents": {
            "down:placement": {"key": "down:placement", "title": "Placement is down", "since": "2026-11-27T22:30:00+05:30"},
            "down:academic": {"key": "down:academic", "title": "Academic is down", "since": "2026-11-27T22:30:00+05:30"},
            "site": {"key": "site", "title": "The site is not answering", "since": "2026-12-13T10:00:00+05:30"},
        }}), encoding="utf-8")
        with mock.patch.object(supervisor, "STATE", state), mock.patch.object(supervisor, "HIDDEN", frozenset({"placement"})), \
                mock.patch.object(supervisor, "OFF", frozenset()):      # the hidden rule alone (OFF: test_off_agents)
            keys = [i["key"] for i in supervisor.summary()["incidents"]]
        self.assertEqual(sorted(keys), ["down:academic", "site"])

    def test_the_rule_reads_the_agent_part_only(self):
        with mock.patch.object(supervisor, "HIDDEN", frozenset({"placement"})):
            self.assertTrue(supervisor._about_hidden("down:placement"))
            self.assertFalse(supervisor._about_hidden("placement"))      # no agent part
            self.assertFalse(supervisor._about_hidden("down:academic"))


if __name__ == "__main__":
    unittest.main()
