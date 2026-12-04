"""The friend's copy of the agents site: the build works
without the owner's pages, the Suite invite routes behave, and an added agent's page reaches the site.
No network. Node tests run src/index.js in plain node (worker_harness.mjs); the build runs on a temporary copy.

    python -m unittest _shared/cloud/tests/test_friend_site.py     (from Sub-Agents/)
"""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
CLOUD = HERE.parent
SHARED = CLOUD.parent
ROOT = SHARED.parent


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class SuiteRoutesInNode(unittest.TestCase):
    def test_suite_invite_routes(self):
        r = subprocess.run(["node", str(HERE / "suite_invites_check.mjs")], capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=120)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)


class FriendBuild(unittest.TestCase):
    """build.py on a temporary copy that has only what a friend has: no relay_page, no suite_invites, no wrangler.toml."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        box = Path(cls.tmp.name)
        cloud = box / "_shared" / "cloud"
        cloud.mkdir(parents=True)
        shutil.copy(CLOUD / "build.py", cloud / "build.py")
        shutil.copytree(SHARED / "sui", box / "_shared" / "sui")
        shutil.copytree(SHARED / "suitekit", box / "_shared" / "suitekit", ignore=shutil.ignore_patterns("tests", "__pycache__"))
        shutil.copytree(ROOT / "Orchestrator" / "ui", box / "Orchestrator" / "ui")
        (box / "_shared" / "ledger").mkdir()
        # an agent this PC added, with a page
        agent = box / "demo-agent" / "ui"
        agent.mkdir(parents=True)
        (agent / "index.html").write_text('<!doctype html><html><head></head><body><script src="/app.js"></script></body></html>', encoding="utf-8")
        (agent / "app.js").write_text("// demo", encoding="utf-8")
        (box / "_shared" / "ledger" / "extra_agents.json").write_text(json.dumps(
            {"demo-agent": {"num": 5, "name": "Demo", "short": "Demo", "color": "#fff", "what": "x", "when": "y", "folder": "demo-agent"}}),
            encoding="utf-8")
        r = subprocess.run([sys.executable, "-B", str(cloud / "build.py")], capture_output=True, text=True, timeout=120)
        assert r.returncode == 0, r.stderr
        cls.pub = cloud / "public"

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_homepage_and_shared_kit_are_there(self):
        self.assertTrue((self.pub / "index.html").exists())
        self.assertTrue((self.pub / "_shared" / "sui" / "owner.js").exists())

    def test_an_unknown_address_has_a_404_page(self):
        # Pages answers 404 with 404.html; without it, any typo answered 200 with the homepage (2026-12-02 review)
        page = (self.pub / "404.html").read_text(encoding="utf-8")
        self.assertIn("This page does not exist", page)
        self.assertIn('href="/"', page)
        toml = (CLOUD / "wrangler.toml.example").read_text(encoding="utf-8")
        self.assertIn('not_found_handling = "404-page"', toml)        # the friend's Worker serves it too

    def test_no_owner_pages_on_a_friend_site(self):
        self.assertFalse((self.pub / "relay").exists())
        self.assertFalse((self.pub / "suite").exists())
        self.assertNotIn("/relay/", (self.pub / "index.html").read_text(encoding="utf-8"))

    def test_an_added_agent_page_reaches_the_site_with_its_paths_moved(self):
        page = (self.pub / "demo-agent" / "index.html").read_text(encoding="utf-8")
        self.assertIn('"/demo-agent/app.js', page)
        self.assertIn("‹ All agents", page)
        pages = json.loads((self.pub / "pages.json").read_text(encoding="utf-8")) if (self.pub / "pages.json").exists() else {}
        self.assertIn("demo-agent", json.dumps(pages))


if __name__ == "__main__":
    unittest.main()
