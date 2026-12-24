"""A test run never touches the real data/ folder, the internet, his running services or a key (2026-12-22).

    python3 -m unittest tests.test_sandbox      (from the skill folder)
"""
import re
import socket
import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path[:0] = [str(HERE), str(ROOT)]
import _sandbox  # noqa: E402
from equity import asset_case, asset_sources, assets, core  # noqa: E402


class Sandbox(unittest.TestCase):
    def test_every_test_file_enters_the_sandbox_before_it_loads_the_agent(self):
        for f in sorted(HERE.glob("test_*.py")):
            src = f.read_text(encoding="utf-8")
            agent = re.search(r"^from (equity|test_\w+) import", src, re.M)
            if agent:
                box = re.search(r"^(?:.*; )?import _sandbox", src, re.M)
                self.assertTrue(box and box.start() < agent.start(), f"{f.name} loads the agent outside the sandbox")

    def test_no_file_the_agent_writes_is_a_real_one(self):
        real = [ROOT / "data", _sandbox.SHARED]
        for mod in (core, assets, asset_case, asset_sources, core.claudekit):
            for k, v in vars(mod).items():
                if isinstance(v, Path) and v.suffix in (".json", ".jsonl") and k not in ("CONFIG", "FX", "SEED"):
                    self.assertFalse(any(v.is_relative_to(d) for d in real), f"{mod.__name__}.{k} is the real {v}")
        self.assertEqual(core.DATA, _sandbox.TMP / "data")

    def test_the_internet_and_his_services_are_refused_and_the_refusal_is_loud(self):
        n = len(_sandbox.TRIED)
        with self.assertRaises(_sandbox.NetworkInTest):
            core.chart("GOLDBEES.NS")                    # not a quiet None
        with self.assertRaises(_sandbox.NetworkInTest):
            socket.create_connection(("127.0.0.1", 8781), 1)
        self.assertEqual(len(_sandbox.TRIED), n + 2)
        del _sandbox.TRIED[n:]

    def test_no_key_and_a_whole_assets_pass_pays_nothing(self):
        self.assertFalse(core.claudekit.available())
        rep = core.claudekit.request("equity_assets", "x", "s", "u")
        self.assertEqual((rep.usd, rep.calls), (0.0, 0))
        self.assertIn("no ANTHROPIC_API_KEY", rep.error)


if __name__ == "__main__":
    unittest.main()
