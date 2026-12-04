"""Only the Sui kit is served under /_shared/: the rest of that folder holds the site push token
(cloud/secret.json), the full ledger, his notes and the Claude usage log."""
import datetime
import http.client
import sys
import threading
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from guardian import server  # noqa: E402


class _Bridge:
    def route(self, *a, **k):
        return None


class _StandIn:
    bridge = _Bridge()

    def now_fn(self):
        return datetime.datetime.now(datetime.timezone.utc)


class SharedFolder(unittest.TestCase):
    def setUp(self):
        self.srv = server.serve(_StandIn(), "127.0.0.1", 0)
        self.port = self.srv.server_address[1]
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()

    def get(self, path):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        c.request("GET", path)
        r = c.getresponse()
        out = r.status, r.read()
        c.close()
        return out

    def test_the_sui_kit_is_served(self):
        code, body = self.get("/_shared/sui/sui.css")
        self.assertEqual(code, 200)
        self.assertTrue(body)

    def test_the_rest_of_shared_is_not(self):
        # files that exist in every checkout; secret.json and events.jsonl sit next to them on his PC
        for path in ("/_shared/ledger/ledger.py", "/_shared/cloud/publisher.py", "/_shared/cloud/secret.json",
                     "/_shared/ledger/events.jsonl", "/_shared/notes/notes.py", "/_shared/sui/../cloud/publisher.py",
                     "/_shared/sui/%2e%2e/cloud/publisher.py"):
            code, body = self.get(path)
            self.assertEqual(code, 404, path)
            self.assertNotIn(b"def ", body, path)


if __name__ == "__main__":
    unittest.main()
