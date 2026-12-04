"""The demo's PORT check: a superscript digit or a permission error gets a plain message, not a traceback."""
import errno
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from guardian.__main__ import demo_port, port_in_use  # noqa: E402


class DemoPort(unittest.TestCase):
    def test_only_plain_ascii_ports_in_range(self):
        self.assertEqual(demo_port("8791"), 8791)
        for bad in ("²", "8²7", "٨٧٩١", "0", "65536", "", "-1", "80a", " "):
            self.assertIsNone(demo_port(bad), repr(bad))

    def test_in_use_versus_permission(self):
        self.assertTrue(port_in_use(OSError(errno.EADDRINUSE, "in use")))
        self.assertTrue(port_in_use(OSError(10048, "in use")))
        self.assertFalse(port_in_use(OSError(errno.EACCES, "permission denied")))


if __name__ == "__main__":
    unittest.main()
