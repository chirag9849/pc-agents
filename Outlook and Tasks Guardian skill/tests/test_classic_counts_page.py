"""Guardian's Classic view counts late and stale tasks apart, as the new view does (22 Dec 2026: "12 Overdue" stood above
a list of one, because eleven of the twelve were in the Stale list), and one of a thing is singular.

Run:  .venv\\Scripts\\python.exe -m unittest tests.test_classic_counts_page -v   (in the Guardian folder)"""
import json
import re
import shutil
import subprocess
import unittest
from pathlib import Path

UI = Path(__file__).resolve().parents[1] / "ui"
JS = (UI / "classic.js").read_text(encoding="utf-8")


def stats(state: dict) -> list:
    """The numbers row of classic.js's render(), as [number, words] pairs."""
    pick = lambda name: re.search(rf"\n  function {name}\(.*?\n  \}}\n", JS, re.S).group(0)
    row = re.search(r'\$\("#stats"\)\.replaceChildren\((.*?)\);\n    \$\("#open-n"\)', JS, re.S).group(1)
    code = ('const ymd = (iso) => (iso ? String(iso).slice(0, 10) : ""), hm = (x) => x, focus = "0";'
            'const addDays = (d, n) => { const x = new Date(d + "T12:00:00Z"); x.setUTCDate(x.getUTCDate() + n); return x.toISOString().slice(0, 10); };'
            'const h = (tag, a, ...kids) => tag === "div" ? kids : kids[0];'
            f'const S = {json.dumps(state)}, k = S.kpis;{pick("buckets")}const b = buckets();'
            f'console.log(JSON.stringify([{row}]))')
    r = subprocess.run(["node", "-e", code], capture_output=True, text=True, timeout=60)
    if r.returncode:
        raise AssertionError(r.stderr)
    return json.loads(r.stdout)


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class ClassicCounts(unittest.TestCase):
    def state(self, blocks):
        late = {"status": "overdue", "due": "2026-12-20T10:00:00+05:30"}
        return {"day": {"date": "2026-12-22"}, "tasks": [late] + [{**late, "risk": "stale"}] * 11,
                "kpis": {"open": 12, "overdue": 12, "blocks": blocks}}

    def test_late_and_stale_are_counted_apart(self):
        got = stats(self.state(1))
        self.assertIn([1, "Late"], got)
        self.assertIn([11, "Stale"], got)
        self.assertNotIn("Overdue", json.dumps(got))

    def test_one_block_is_singular(self):
        self.assertIn(["0", "Booked in 1 block"], stats(self.state(1)))
        self.assertIn(["0", "Booked in 2 blocks"], stats(self.state(2)))


if __name__ == "__main__":
    unittest.main()
