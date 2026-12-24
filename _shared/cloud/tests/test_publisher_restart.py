"""A tap that was applied is remembered at once: the publisher stopped in the middle of a batch (a restart, a crash)
does not apply the first taps again. Fakes only; nothing leaves this machine."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parents[1]
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
import publisher  # noqa: E402


class _S:
    def __init__(self, items):
        self.items, self.acked = items, []

    def get(self, *a, **k):
        return mock.Mock(json=lambda: {"items": list(self.items)}, raise_for_status=lambda: None)

    def post(self, url, json=None, **k):
        self.acked += json["ids"]
        return mock.Mock(raise_for_status=lambda: None)


class Restart(unittest.TestCase):
    def test_stopped_half_way(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(publisher, "APPLIED", Path(d) / "acts.json"):
            pub = mock.Mock(url="http://x", s=_S([{"id": i, "src": "site", "action": "position", "ref": "stock:X"} for i in "ab"]))
            ran = []

            def apply(it):
                if it["id"] == "b" and "b" not in ran and ran.count("stop") == 0:
                    ran.append("stop")
                    raise KeyboardInterrupt
                ran.append(it["id"])
                return "bought"
            with mock.patch.object(publisher, "apply_site_act", apply):
                with self.assertRaises(KeyboardInterrupt):
                    publisher.sync_acts(pub)
                publisher.sync_acts(pub)
            self.assertEqual(ran, ["a", "stop", "b"])
            self.assertEqual(json.loads((Path(d) / "acts.json").read_text()), ["a", "b"])
            self.assertEqual(sorted(pub.s.acked), ["a", "b"])


if __name__ == "__main__":
    unittest.main()
