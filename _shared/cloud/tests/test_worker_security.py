"""The Worker's sign-in limits, phone-tap budget, odd bodies and signed-out fallback masks
(worker_security_check.mjs runs src/index.js in node; no network, made-up values only).

    python -m unittest _shared/cloud/tests/test_worker_security.py     (from the repo root)
"""
from __future__ import annotations

import shutil
import subprocess
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class WorkerSecurity(unittest.TestCase):
    def test_limits_bodies_and_masks(self):
        r = subprocess.run(["node", str(HERE / "worker_security_check.mjs")], capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=300)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("ALL PASSED", r.stdout)


if __name__ == "__main__":
    unittest.main()
