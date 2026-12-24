"""The Guardian page's mail rows (22 Dec 2026): a pinned mail whose time is unknown shows its date and never "00:00",
and a visitor gets one count line instead of a row reading "Email" for each private mail.

Run:  .venv\\Scripts\\python.exe -m unittest tests.test_mail_rows_page -v   (in the Guardian folder)"""
import json
import re
import shutil
import subprocess
import unittest
from pathlib import Path

UI = Path(__file__).resolve().parents[1] / "ui"
JS = (UI / "app.js").read_text(encoding="utf-8")


def run(expr: str):
    prep = re.search(r"\n  function prep\(s\) \{.*?\n  \}\n", JS, re.S).group(0)
    line = re.search(r"\n  function visitorLine\(.*?\n  \}\n", JS, re.S)
    code = f'const locked = () => false;{prep}{line.group(0) if line else ""};console.log(JSON.stringify({expr}))'
    r = subprocess.run(["node", "-e", code], capture_output=True, text=True, timeout=60)
    if r.returncode:
        raise AssertionError(r.stderr)
    return json.loads(r.stdout)


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class MailRows(unittest.TestCase):
    def test_a_date_without_a_time_shows_no_time(self):
        out = run('prep({mail: [{received: "2026-12-21T20:51:00+05:30"}], pinned: [{received: "2026-12-10T00:00+05:30"},'
                  ' {received: "2025-08-24T00:00+05:30"}, {when: "10 Dec", received: "2026-12-10T00:00+05:30"}]})')
        self.assertEqual(out["mail"][0]["when"], "Mon 20:51")
        self.assertEqual([m["when"] for m in out["pinned"]], ["10 Dec 2026", "24 Aug 2025", "10 Dec"])

    def test_a_visitor_gets_one_line_for_pinned_and_set_aside_mail(self):
        self.assertEqual(run('visitorLine("pinned", 7)'), "7 emails. Only the owner sees them.")
        self.assertEqual(run('visitorLine("aside", 1)'), "1 email. Only the owner sees it.")
        self.assertEqual(run('[visitorLine("mail", 4), visitorLine("now", 4)]'), ["", ""])


class TaskWords(unittest.TestCase):
    def test_every_task_source_has_its_own_words(self):
        src = re.search(r"const SRC = \{([^}]*)\}", JS).group(1)
        for key in ("gtasks", "outlook", "flagged", "agent"):          # "manual" is the one that was "Added here"
            self.assertRegex(src, rf'\b{key}: "')
        self.assertIn('flagged: "Flagged in Outlook"', src)

    def test_the_first_section_is_named_after_its_24_hour_rule(self):
        self.assertIn("mins(t.due) < 24 * 60", JS)
        self.assertIn('"Now · late, next 24 hours and urgent"', JS)

    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_a_link_says_where_it_goes(self):
        fn = re.search(r"const openIn = .*?;\n", JS).group(0)
        code = fn + 'console.log(JSON.stringify(["https://tasks.google.com/", "https://outlook.office.com/mail/1", "https://example.org/x"].map(openIn)))'
        r = subprocess.run(["node", "-e", code], capture_output=True, text=True, timeout=60)
        self.assertEqual(json.loads(r.stdout), ["Open in Google Tasks", "Open in Outlook", "Open the link"], r.stderr)


if __name__ == "__main__":
    unittest.main()
