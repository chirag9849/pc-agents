"""Runs tests/hash_check.mjs (Playwright, Chromium, made-up /api answers) for the ping-link hash on the Equity page.
Skipped where node, Playwright or Chromium is missing."""
import shutil
import subprocess
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent


class HashCheck(unittest.TestCase):
    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_digest_hash_opens_the_stock_digest(self):
        r = subprocess.run(["node", str(HERE / "hash_check.mjs")], capture_output=True, text=True, timeout=180)
        if "Cannot find module" in r.stderr or "Executable doesn't exist" in r.stderr:
            self.skipTest("Playwright or Chromium is not installed")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)


if __name__ == "__main__":
    unittest.main()
