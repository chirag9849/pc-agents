"""A design rule hotfix (2026-12-02, audit M3): what a signed-out visitor reads from the Worker. public_mask_check.mjs runs the
real src/index.js in node with an in-memory Durable Object, pushes made-up private refs, ids and portal host names the way
the PC publisher does, and fails if any of them can be read signed out (state, ledger, live socket), or if the owner's
answers change by one byte. No network.

    python -m unittest _shared/cloud/tests/test_public_mask.py     (from Sub-Agents/)
"""
from __future__ import annotations

import shutil
import subprocess
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class SignedOut(unittest.TestCase):
    def test_no_private_refs_ids_or_hosts_and_owner_unchanged(self):
        r = subprocess.run(["node", str(HERE / "public_mask_check.mjs")], capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=120)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("all checks passed", r.stdout)


if __name__ == "__main__":
    unittest.main()
