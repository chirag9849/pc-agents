"""Odd request bodies get a 400 answer, not a closed socket and a traceback: a JSON body that is not an
object, a Content-Length that is not a number, a negative one, or one over the 1 MB cap. Local stand-in only."""
import datetime
import socket
import sys
import threading
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from guardian import server  # noqa: E402
import localonly  # noqa: E402


class _Bridge:
    def route(self, *a, **k):
        return None


class _StandIn:
    bridge = _Bridge()

    def now_fn(self):
        return datetime.datetime.now(datetime.timezone.utc)


class BodyLength(unittest.TestCase):
    def test_parsing(self):
        self.assertEqual(localonly.body_length({}), 0)
        self.assertEqual(localonly.body_length({"Content-Length": "12"}), 12)
        for bad in ("zz", "-5", "1e3", "²", "2000000"):
            self.assertIsNone(localonly.body_length({"Content-Length": bad}), bad)
        self.assertEqual(localonly.body_length({"Content-Length": "2000000"}, cap=None), 2_000_000)


class BadBodies(unittest.TestCase):
    def setUp(self):
        self.srv = server.serve(_StandIn(), "127.0.0.1", 0)
        self.port = self.srv.server_address[1]
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()

    def raw(self, path, length, body):
        s = socket.create_connection(("127.0.0.1", self.port), timeout=5)
        s.sendall(f"POST {path} HTTP/1.1\r\nHost: 127.0.0.1:{self.port}\r\nContent-Length: {length}\r\n\r\n".encode() + body)
        s.shutdown(socket.SHUT_WR)
        data = s.recv(200)
        s.close()
        return data.split(b"\r\n")[0]

    def test_each_odd_body_gets_400(self):
        for path, length, body in (("/api/task/new", 4, b"null"), ("/api/agent/block", 3, b'"x"'),
                                   ("/api/task/new", "zz", b"{}"), ("/api/task/new", "-5", b"{}"),
                                   ("/api/task/new", 5_000_000, b"{}"), ("/api/task/new", 2, b"\xff\xfe")):
            self.assertIn(b" 400 ", self.raw(path, length, body) + b" ", (path, length, body))


if __name__ == "__main__":
    unittest.main()
