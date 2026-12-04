"""localonly.refuse: the header rules on their own. Run from _shared: python -m unittest discover -s live"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import localonly  # noqa: E402

P = 8781


class Refuse(unittest.TestCase):
    def test_hosts(self):
        for h in ("127.0.0.1:8781", "localhost:8781", "LOCALHOST:8781", "[::1]:8781"):
            self.assertIsNone(localonly.refuse({"Host": h}, P), h)
        for h in ("", "127.0.0.1", "127.0.0.1:8784", "attacker.example:8781", "127.0.0.1.attacker.example:8781"):
            self.assertEqual(localonly.refuse({"Host": h}, P), "wrong host", h)

    def test_origins(self):
        ok = {"Host": "127.0.0.1:8781"}
        self.assertIsNone(localonly.refuse(dict(ok, Origin="http://127.0.0.1:8781"), P))
        self.assertIsNone(localonly.refuse(dict(ok, Origin="http://localhost:8781"), P))
        for o in ("https://evil.example", "null", "http://127.0.0.1:8780", "https://127.0.0.1:8781", ""):
            self.assertIsNotNone(localonly.refuse(dict(ok, Origin=o), P), o)

    def test_extension_only_on_bridge(self):
        ext = {"Host": "127.0.0.1:8781", "Origin": "chrome-extension://abc"}
        self.assertIsNone(localonly.refuse(ext, P, "/bridge/jobs"))
        self.assertIsNotNone(localonly.refuse(ext, P, "/api/owner/act"))
        fox = {"Host": "127.0.0.1:8781", "Origin": "moz-extension://abc"}
        self.assertIsNone(localonly.refuse(fox, P, "/bridge/jobs"))
        self.assertIsNotNone(localonly.refuse(fox, P, "/api/owner/act"))

    def test_trailing_slash_origin_is_its_own_page(self):
        self.assertIsNone(localonly.refuse({"Host": "127.0.0.1:8781", "Origin": "http://127.0.0.1:8781/"}, P))

    def test_host_rule_applies_to_loopback_callers_only(self):
        lan = {"Host": "192.168.1.20:8781"}
        for c in ("127.0.0.1", "::1", "::ffff:127.0.0.1", None):
            self.assertEqual(localonly.refuse(lan, P, "/api/state", c), "wrong host", c)
        self.assertIsNone(localonly.refuse(lan, P, "/api/state", "192.168.1.5"))       # its own key check follows
        self.assertIsNotNone(localonly.refuse(dict(lan, Origin="https://evil.example"), P, "/api/state", "192.168.1.5"))

    def test_network_caller_may_post_from_its_own_page(self):
        """A phone on the LAN that opened http://<lan-ip>:8781/?k=... posts with Origin = that address: allowed,
        as before the check existed (the key check follows). Another origin, or the same from loopback, is not."""
        lan = {"Host": "192.168.1.20:8781", "Origin": "http://192.168.1.20:8781"}
        self.assertIsNone(localonly.refuse(lan, P, "/api/task/t1/done", "192.168.1.5"))
        self.assertIsNotNone(localonly.refuse(dict(lan, Origin="http://192.168.1.21:8781"), P, "/api/task/t1/done",
                                              "192.168.1.5"))
        self.assertIsNotNone(localonly.refuse(lan, P, "/api/task/t1/done", "127.0.0.1"))

    def test_an_origin_that_only_starts_like_the_allowed_one_is_refused(self):
        for o in ("http://127.0.0.1:8781.evil.example", "http://localhost:8781@evil.example", "http://127.0.0.1:87810"):
            self.assertIsNotNone(localonly.refuse({"Host": "127.0.0.1:8781", "Origin": o}, 8781), o)


if __name__ == "__main__":
    unittest.main()
