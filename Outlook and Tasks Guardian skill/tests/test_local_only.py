"""The dashboard refuses requests that another website sends through the owner's browser (localonly).

A real server on a free port, a stand-in for the Guardian object: every refused request is answered before the
Guardian is touched, so the stand-in records what reached it.
"""
import http.client
import json
import sys
import threading
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from guardian import server  # noqa: E402


class StandIn:
    def __init__(self):
        self.cycles = 0

    def cycle(self):
        self.cycles += 1


class LocalOnly(unittest.TestCase):
    def setUp(self):
        self.g = StandIn()
        self.srv = server.serve(self.g, "127.0.0.1", 0, "")
        self.port = self.srv.server_address[1]
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()

    def ask(self, method, path, headers):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        c.putrequest(method, path, skip_host=True)
        for k, v in headers.items():
            c.putheader(k, v)
        body = b'{"title": "x"}' if method == "POST" else b""
        c.putheader("Content-Length", str(len(body)))
        c.endheaders(body)
        r = c.getresponse()
        out = r.status, r.read()
        c.close()
        return out

    def host(self, name="127.0.0.1"):
        return f"{name}:{self.port}"

    def test_another_websites_post_is_refused(self):
        code, body = self.ask("POST", "/api/sync", {"Host": self.host(), "Origin": "https://evil.example",
                                                    "Content-Type": "text/plain"})
        self.assertEqual(code, 403)
        self.assertIn(b"refused", body)
        self.assertEqual(self.g.cycles, 0)

    def test_a_rebound_host_is_refused_for_reads_and_writes(self):
        for method, path in (("GET", "/api/state"), ("POST", "/api/sync")):
            code, _ = self.ask(method, path, {"Host": "attacker.example:%d" % self.port})
            self.assertEqual(code, 403, (method, path))
        self.assertEqual(self.g.cycles, 0)

    def test_its_own_page_and_python_callers_still_work(self):
        for headers in ({"Host": self.host(), "Origin": "http://127.0.0.1:%d" % self.port},
                        {"Host": self.host("localhost"), "Origin": "http://localhost:%d" % self.port},
                        {"Host": self.host()}):                     # the publisher: no Origin
            code, body = self.ask("POST", "/api/sync", headers)
            self.assertEqual((code, json.loads(body)), (202, {"ok": True}), headers)

    def test_the_bridge_extension_may_use_bridge_routes_only(self):
        ext = {"Host": self.host(), "Origin": "chrome-extension://abcdefghijklmnop"}
        code, _ = self.ask("POST", "/bridge/hello", ext)
        self.assertNotEqual(code, 403)                               # past the guard (no bridge here: 404)
        code, _ = self.ask("POST", "/api/sync", ext)
        self.assertEqual(code, 403)


if __name__ == "__main__":
    unittest.main()
