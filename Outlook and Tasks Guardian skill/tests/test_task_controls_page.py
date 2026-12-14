"""The Guardian page's task controls, static checks: the script parses, the "+ Add task" button is
hidden until the page knows the viewer is the owner (visitors on the public site never get the form), every action
the page sends is one the Worker and the Guardian both know, and the page never offers a delete.

Run:  .venv\\Scripts\\python.exe -m unittest tests.test_task_controls_page -v   (in the Guardian folder)"""
from __future__ import annotations

import re
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

UI = Path(__file__).resolve().parents[1] / "ui"
WORKER = Path(__file__).resolve().parents[2] / "_shared" / "cloud" / "src" / "index.js"
JS = (UI / "app.js").read_text(encoding="utf-8")


class Page(unittest.TestCase):
    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_script_parses(self):
        r = subprocess.run(["node", "--check", str(UI / "app.js")], capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_add_button_starts_hidden_and_only_the_owner_gets_the_form(self):
        html = (UI / "index.html").read_text(encoding="utf-8")
        self.assertRegex(html, r'<button[^>]*id="addbtn"[^>]*\bhidden\b')
        self.assertIn('$("#addbtn").hidden = !OWNER;', JS)
        self.assertRegex(JS, r"function openForm\(mode, x\) \{\s*if \(!OWNER\) return;")
        self.assertRegex(JS, r"async function reopen\(x\) \{[^\n]*\n\s*if \(!OWNER")

    def test_every_action_the_page_sends_is_known_to_the_worker_and_the_guardian(self):
        sent = set(re.findall(r'action: "([a-z]+)"', JS))
        sent |= set(re.findall(r'act\([a-z]+, "([a-z]+)"', JS))
        for a in ("addtask", "edittask", "donetask", "movetask"):
            self.assertIn(a, sent)
        worker = WORKER.read_text(encoding="utf-8")
        guardian_set = re.search(r"guardian: new Set\(\[(.*?)\]\)", worker, re.S).group(1)
        universal = {"done", "snooze", "mute", "unmute", "note"}
        for a in sent - universal:
            self.assertIn(f'"{a}"', guardian_set, a)
        from guardian import owner
        self.assertTrue({"addtask", "edittask", "donetask", "movetask"} <= owner.CONTROL_ACTIONS)

    def test_no_delete_anywhere(self):
        self.assertNotRegex(JS, r'action: "(delete|remove)[a-z]*"')
        self.assertNotRegex(JS, r'data-a="(delete|remove)')
        self.assertNotIn("delete_task", (UI / "index.html").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
