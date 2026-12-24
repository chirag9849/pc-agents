"""One Claude key for every agent, and the fields that carry it."""
import json
import struct
import sys
import unittest
from pathlib import Path

SHARED = Path(__file__).resolve().parents[2]
REPO = SHARED.parent
sys.path.insert(0, str(SHARED / "suitekit"))

import contract  # noqa: E402

PARTS = [p for p in sorted(REPO.glob("*/suite.json")) if not p.parent.name.startswith("_")]     # not the template


def problems(data, **more):
    return contract.problems({**data, **more})


class SharedKey(unittest.TestCase):
    def test_every_agent_shares_the_claude_key_and_names_no_brand(self):
        self.assertGreaterEqual(len(PARTS), 3)          # the public copy leaves one out
        for path in PARTS:
            d = json.loads(path.read_text(encoding="utf-8"))
            with self.subTest(agent=d["id"]):
                for k in d["keys"]:
                    if k["env"] == "ANTHROPIC_API_KEY":
                        self.assertEqual(k.get("shared"), "claude")
                self.assertNotIn("BRAVE_EXE", [k["env"] for k in d["keys"]])
                self.assertNotIn("Brave", " ".join(i["label"] for i in d.get("inputs", [])))

    def test_every_agent_has_its_own_picture(self):
        for path in PARTS:
            d = json.loads(path.read_text(encoding="utf-8"))
            data = (path.parent / d["icon"]).read_bytes()
            self.assertEqual(struct.unpack("<HH", data[:4]), (0, 1), path)

    def test_wrong_extras_are_refused(self):
        good = json.loads(PARTS[0].read_text(encoding="utf-8"))
        self.assertEqual(problems(good), [])
        key = {"env": "A_KEY", "need": "required", "why": "x"}
        self.assertEqual(problems(good, keys=[{**key, "shared": "claude", "name": "A"}]), [])
        for more in ({"keys": [{**key, "shared": ""}]}, {"keys": [{**key, "colour": "x"}]}, {"icon": "../x.ico"},
                     {"icon": "x.png"}, {"page": "https://example.com/"}, {"inputs": [{"env": "X"}]}, {"inputs": "x"}):
            self.assertNotEqual(problems(good, **more), [], more)


if __name__ == "__main__":
    unittest.main()
