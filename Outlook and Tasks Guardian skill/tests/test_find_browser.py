"""The browser that reads Outlook is found by itself, whatever Chromium browser a person has (design note: a friend
was asked for "Brave.exe"). No registry and no real browser: both are passed in."""
from __future__ import annotations

import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from guardian import owaheadless  # noqa: E402

CHROME = "C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe"
EDGE = "C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe"


def find(env=None, prog="", command="", paths=None, files=()):
    def read(hive, path, name=""):
        if name == "ProgId":
            return prog
        if path == prog + r"\shell\open\command":
            return command
        return (paths or {}).get(path.rsplit("\\", 1)[-1], "")
    return owaheadless.find_browser(env or {}, read, lambda p: p in files)


class FindBrowser(unittest.TestCase):
    def test_a_browser_set_by_hand_wins(self):
        self.assertEqual(find({"BRAVE_EXE": "D:\\b\\x.exe"}, files=(owaheadless.USUAL_BRAVE,)), "D:\\b\\x.exe")

    def test_a_copy_that_reads_with_brave_keeps_it(self):
        self.assertEqual(find(prog="ChromeHTML", command=f'"{CHROME}" -- "%1"', files=(CHROME, owaheadless.USUAL_BRAVE)),
                         owaheadless.USUAL_BRAVE)

    def test_the_default_browser_then_any_other(self):
        self.assertEqual(find(prog="ChromeHTML", command=f'"{CHROME}" -- "%1"', files=(CHROME, EDGE)), CHROME)
        self.assertEqual(find(prog="FirefoxURL", command='"C:\\F\\firefox.exe" "%1"', paths={"msedge.exe": EDGE},
                              files=("C:\\F\\firefox.exe", EDGE)), EDGE)

    def test_none_is_found(self):
        self.assertEqual(find(), owaheadless.USUAL_BRAVE)      # as before: "not installed" is said by ready()

    def test_no_brand_in_what_a_person_reads(self):
        for name in ("state.py", "owner.py", "owamail.py", "__main__.py"):
            text = (ROOT / "guardian" / name).read_text(encoding="utf-8")
            said = [s for s in re.findall(r'f?"([^"\n]*)"', re.sub(r'""".*?"""', "", text, flags=re.S)) if "Brave" in s]
            self.assertEqual(said, [], name)


if __name__ == "__main__":
    unittest.main()
