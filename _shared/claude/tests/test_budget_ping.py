"""The once-a-month budget warning survives a hub that is down when it is first tried (22 Dec 2026). No real call."""
import json
import sys
import tempfile
import threading
import unittest
import urllib.request
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import claudekit  # noqa: E402


class HubDown(unittest.TestCase):
    def test_it_is_tried_again_and_then_only_once(self):
        up, sent = [False], []

        def urlopen(req, timeout=0):
            if not up[0]:
                raise OSError("hub down")
            sent.append(json.loads(req.data)["key"])
            return mock.Mock()

        def heads_up():
            claudekit._heads_up("warn", 310.0, {"hard": 500})
            for t in threading.enumerate():
                if t is not threading.current_thread() and t.daemon:
                    t.join(5)
        with tempfile.TemporaryDirectory() as d, mock.patch.object(claudekit, "BUDGET_STATE", Path(d) / "b.json"), \
                mock.patch.object(claudekit, "_btold", set()), mock.patch.object(urllib.request, "urlopen", urlopen), \
                mock.patch.dict("os.environ"):
            claudekit.os.environ.pop("CLAUDEKIT_NO_PING", None)
            heads_up()
            self.assertEqual(sent, [])
            up[0] = True
            heads_up()                                       # the same process
            self.assertEqual(len(sent), 1)
            claudekit._btold.clear()                         # another agent, another process
            heads_up()
            self.assertEqual(len(sent), 1)


if __name__ == "__main__":
    unittest.main()
