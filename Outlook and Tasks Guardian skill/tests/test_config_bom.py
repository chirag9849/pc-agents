"""A config.toml saved with a byte-order mark (Windows PowerShell 5, older Notepad) still loads."""
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from guardian import config  # noqa: E402


class Bom(unittest.TestCase):
    def test_a_bom_is_ignored(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "config.toml"
            p.write_bytes("﻿[made_up_section]\nvalue = 3\n".encode("utf-8"))
            self.assertEqual(config.load(p)["made_up_section"], {"value": 3})


if __name__ == "__main__":
    unittest.main()
