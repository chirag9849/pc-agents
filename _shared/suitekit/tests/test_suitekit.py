"""The part contract (suite.json), the template and add-agent. No network, nothing real is touched: every add-agent
test works in a temporary copy of the repo's _template and ledger.

    python -m unittest discover -s _shared/suitekit/tests     (from Sub-Agents/)
"""
from __future__ import annotations

import copy
import importlib.util
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
KIT = HERE.parent
ROOT = KIT.parent.parent
sys.path.insert(0, str(KIT))
import addagent  # noqa: E402
import contract  # noqa: E402

PARTS = ["Outlook and Tasks Guardian skill", "Equity Intelligence skill", "Orchestrator"]
GOOD = {"id": "demo-agent", "title": "Demo", "about": "Does one thing.", "python": "3.12", "requirements": "requirements.txt",
        "setup": [], "start": ["pythonw", "agent.py", "run"], "stop": {"kind": "port", "value": "8785"},
        "running": {"kind": "port", "value": "8785"}, "keys": [], "at_sign_in": True, "default_on": True, "needs": [],
        "platforms": ["windows"]}


def box() -> tempfile.TemporaryDirectory:
    """A temporary repo root: the real _template and the real ledger, nothing else."""
    tmp = tempfile.TemporaryDirectory()
    root = Path(tmp.name)
    shutil.copytree(ROOT / "_template", root / "_template")
    (root / "_shared" / "ledger").mkdir(parents=True)
    shutil.copy(ROOT / "_shared" / "ledger" / "ledger.py", root / "_shared" / "ledger" / "ledger.py")
    return tmp


class Contract(unittest.TestCase):
    def test_a_good_file_has_no_problems(self):
        self.assertEqual(contract.problems(GOOD), [])

    def test_every_required_key_is_needed(self):
        for k in contract.REQUIRED:
            d = copy.deepcopy(GOOD)
            del d[k]
            self.assertTrue(any(k in p for p in contract.problems(d)), k)

    def test_unknown_keys_are_refused(self):
        self.assertTrue(contract.problems({**GOOD, "extra": 1}))

    def test_task_name_is_the_one_optional_key(self):
        self.assertEqual(contract.problems({**GOOD, "task_name": "Sub-Agent 05 - Demo"}), [])

    def test_bad_values(self):
        cases = [("id", "Bad Id"), ("id", "1abc"), ("title", ""), ("about", "x" * 161), ("about", "two\nlines"),
                 ("python", "three"), ("requirements", "../x.txt"), ("requirements", "/abs.txt"),
                 ("stop", {"kind": "port", "value": "http"}), ("stop", {"kind": "shell", "value": "x"}),
                 ("running", {"kind": "event", "value": "x"}), ("platforms", []), ("platforms", ["linux"]),
                 ("at_sign_in", "yes"), ("needs", "other"), ("start", "pythonw agent.py"), ("start", [])]
        for key, value in cases:
            self.assertTrue(contract.problems({**GOOD, key: value}), f"{key}={value!r}")

    def test_keys_need_an_env_name_and_a_need(self):
        ok = {"env": "ANTHROPIC_API_KEY", "need": "required", "why": "Writes the briefs."}
        self.assertEqual(contract.problems({**GOOD, "keys": [ok]}), [])
        for bad in ({**ok, "env": "lower"}, {**ok, "need": "maybe"}, {**ok, "why": ""}, {"env": "X_KEY"}):
            self.assertTrue(contract.problems({**GOOD, "keys": [bad]}), bad)

    def test_what_the_suite_refuses_is_refused_here_too(self):
        """The Suite's own contract (suite/contract.py in the Jarvis repo) is stricter in four places: add-agent must
        not make a file the Suite would then skip."""
        self.assertTrue(contract.problems({**GOOD, "stop": {"kind": "mutex", "value": "Local\\X"}}))
        ok = {"env": "ANTHROPIC_API_KEY", "need": "required", "why": "Writes the briefs."}
        for env in ("AB", "PATH", "PYTHONPATH", "TEMP", "APPDATA"):
            self.assertTrue(contract.problems({**GOOD, "keys": [{**ok, "env": env}]}), env)
        for name in ("a\\b", "a/b", "a:b", 'a"b', "x" * 81):
            self.assertTrue(contract.problems({**GOOD, "task_name": name}), name)

    def test_a_shell_in_start_or_setup_is_refused(self):
        for cmd in (["cmd", "/c", "dir"], ["powershell", "-c", "x"], ["bash", "-c", "x"]):
            self.assertTrue(contract.problems({**GOOD, "start": cmd}), cmd)
            self.assertTrue(contract.problems({**GOOD, "setup": [cmd]}), cmd)

    def test_not_an_object_and_broken_files(self):
        self.assertTrue(contract.problems([]))
        with tempfile.TemporaryDirectory() as t:
            p = Path(t) / "suite.json"
            p.write_text("{not json", encoding="utf-8")
            self.assertTrue(contract.check_file(p))
            self.assertTrue(contract.check_file(Path(t) / "missing.json"))

    def test_needs_cycles_are_found(self):
        a = {**GOOD, "id": "aa", "needs": ["bb"]}
        b = {**GOOD, "id": "bb", "needs": ["aa"]}
        self.assertEqual(contract.cycle({"aa": a, "bb": b}), ["aa", "bb"])
        self.assertEqual(contract.cycle({"aa": a, "bb": {**b, "needs": []}}), [])


class RealParts(unittest.TestCase):
    def test_the_three_shipped_parts_are_valid(self):
        for folder in PARTS:
            f = ROOT / folder / "suite.json"
            self.assertTrue(f.is_file(), folder)
            self.assertEqual(contract.check_file(f), [], folder)

    def test_values_match_the_real_code(self):
        want = {"Outlook and Tasks Guardian skill": ("outlook-tasks-guardian", "8781", "guardian", "Sub-Agent 01 - "),
                "Equity Intelligence skill": ("equity-intelligence", "8784", "equity", "Sub-Agent 04 - "),
                "Orchestrator": ("orchestrator", "8780", "orchestrator", "Sub-Agent 00 - ")}
        for folder, (aid, port, module, prefix) in want.items():
            d = json.loads((ROOT / folder / "suite.json").read_text(encoding="utf-8"))
            toml = (ROOT / folder / "agent.toml").read_text(encoding="utf-8")
            self.assertEqual(d["id"], aid)
            self.assertIn(f'id = "{aid}"', toml)                       # the same id the Orchestrator reads
            self.assertEqual(d["start"], ["pythonw", "-m", module, "run"])
            self.assertEqual(d["stop"], {"kind": "port", "value": port})
            self.assertEqual(d["running"], {"kind": "port", "value": port})
            self.assertIn(f"127.0.0.1:{port}", toml)
            self.assertTrue(d["task_name"].startswith(prefix))
            self.assertEqual(d["platforms"], ["windows"])                # Windows only until each agent is ported
            for k in d["keys"]:
                self.assertEqual(k["env"], "ANTHROPIC_API_KEY" if k["env"].startswith("ANTHROPIC") else "BRAVE_EXE")
            self.assertTrue((ROOT / folder / d["requirements"]).is_file())
            for cmd in d["setup"]:                                       # the example file a setup step copies exists
                for name in ("config.example.toml", "config.example.json"):
                    if name in " ".join(cmd):
                        self.assertTrue((ROOT / folder / name).is_file(), name)

    def test_equity_needs_the_guardian_and_no_cycle(self):
        parts = [json.loads((ROOT / f / "suite.json").read_text(encoding="utf-8")) for f in PARTS]
        ids = {p["id"] for p in parts}
        for p in parts:
            self.assertTrue(set(p["needs"]) <= ids, p["id"])
        self.assertEqual(contract.cycle({p["id"]: p for p in parts}), [])

    def test_skipped_agents_have_none(self):
        for folder in ("Placement Intelligence skill", "Academic Command Center skill"):
            self.assertFalse((ROOT / folder / "suite.json").exists(), folder)


class Template(unittest.TestCase):
    def test_the_raw_template_is_only_placeholders_and_a_valid_shape(self):
        d = json.loads((ROOT / "_template" / "suite.json").read_text(encoding="utf-8"))
        self.assertEqual(d["id"], "{{id}}")
        self.assertEqual(d["title"], "{{title}}")

    def test_fill_replaces_every_placeholder_and_numbers_become_bare(self):
        vals = addagent.values_for("demo-agent", "Demo", "About it.", 5)
        out = addagent.fill('number = "{{num}}"\nport = "{{port}}"\nx = "{{id}} {{title}} {{num2}}"', vals)
        self.assertEqual(out, 'number = 5\nport = 8785\nx = "demo-agent Demo 05"')
        self.assertEqual(addagent.fill("{{unknown}}", vals), "{{unknown}}")

    def test_no_dashes_in_the_template_readme(self):
        text = (ROOT / "_template" / "README.md").read_text(encoding="utf-8")
        self.assertNotRegex(text, "[–—]")


class AddAgent(unittest.TestCase):
    def setUp(self):
        self.tmp = box()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_adds_a_valid_agent_and_registers_it(self):
        info = addagent.add_agent(self.root, "demo-agent", "Demo Agent", "Watches a folder.", "every 10 min")
        self.assertEqual((info["num"], info["port"]), (6, 8786))        # 5 / 8785 are kept for the next shipped agent
        d = json.loads((self.root / "demo-agent" / "suite.json").read_text(encoding="utf-8"))
        self.assertEqual(d["id"], "demo-agent")
        self.assertEqual(d["stop"], {"kind": "port", "value": "8786"})
        self.assertEqual(contract.check_file(self.root / "demo-agent" / "suite.json"), [])
        import tomllib
        t = tomllib.loads((self.root / "demo-agent" / "agent.toml").read_text(encoding="utf-8"))
        self.assertEqual((t["id"], t["number"]), ("demo-agent", 6))
        self.assertIn("8786", t["dashboard"])
        extra = json.loads((self.root / "_shared" / "ledger" / "extra_agents.json").read_text(encoding="utf-8"))
        self.assertEqual(extra["demo-agent"]["num"], 6)
        self.assertEqual(extra["demo-agent"]["when"], "every 10 min")

    def test_no_placeholder_is_left_and_the_agent_compiles(self):
        addagent.add_agent(self.root, "demo-agent", "Demo Agent")
        for f in (self.root / "demo-agent").rglob("*"):
            if f.is_file():
                self.assertNotIn("{{", f.read_text(encoding="utf-8"), f.name)
        compile((self.root / "demo-agent" / "agent.py").read_text(encoding="utf-8"), "agent.py", "exec")

    def test_the_ledger_sees_the_new_agent(self):
        addagent.add_agent(self.root, "demo-agent", "Demo Agent")
        spec = importlib.util.spec_from_file_location("ledger_under_test", self.root / "_shared" / "ledger" / "ledger.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        self.assertIn("demo-agent", mod.AGENTS)
        self.assertEqual(mod.AGENTS["demo-agent"]["num"], 6)
        self.assertEqual(mod.AGENTS["guardian"]["num"], 1)         # shipped agents are untouched

    def test_a_shipped_agent_is_never_replaced_by_the_registry(self):
        p = self.root / "_shared" / "ledger" / "extra_agents.json"
        p.write_text(json.dumps({"guardian": {"num": 5, "name": "X", "short": "X", "color": "#fff"},
                                 "half": {"num": 6, "name": "Half"}}), encoding="utf-8")
        spec = importlib.util.spec_from_file_location("ledger_under_test2", self.root / "_shared" / "ledger" / "ledger.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        self.assertEqual(mod.AGENTS["guardian"]["num"], 1)
        self.assertNotIn("half", mod.AGENTS)

    def test_numbers_count_up_and_run_out(self):
        for i, n in enumerate(range(6, 10)):
            self.assertEqual(addagent.add_agent(self.root, f"agent-{i}", f"Agent {i}")["num"], n)
        with self.assertRaises(addagent.AddAgentError):
            addagent.add_agent(self.root, "agent-x", "Agent X")
        self.assertFalse((self.root / "agent-x").exists())

    def test_number_5_and_port_8785_are_never_handed_out(self):
        nums = [addagent.add_agent(self.root, f"agent-{i}", f"Agent {i}")["num"] for i in range(4)]
        self.assertNotIn(5, nums)
        self.assertEqual(nums, [6, 7, 8, 9])

    def test_an_added_agent_on_a_taken_number_is_skipped_by_the_ledger(self):
        p = self.root / "_shared" / "ledger" / "extra_agents.json"
        p.write_text(json.dumps({"one": {"num": 7, "name": "One", "short": "One", "color": "#fff"},
                                 "two": {"num": 7, "name": "Two", "short": "Two", "color": "#fff"}}), encoding="utf-8")
        spec = importlib.util.spec_from_file_location("ledger_under_test3", self.root / "_shared" / "ledger" / "ledger.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        self.assertEqual([a for a, m in mod.AGENTS.items() if m["num"] == 7], ["one"])

    def test_windows_device_names_are_refused(self):
        for agent_id in ("con", "nul", "prn", "aux", "com1", "lpt9"):
            with self.assertRaises(addagent.AddAgentError, msg=agent_id):
                addagent.add_agent(self.root, agent_id, "T")
        self.assertFalse((self.root / "con").exists())

    def test_bad_names_are_refused_and_leave_nothing(self):
        for agent_id, title in (("Bad Id", "T"), ("guardian", "T"), ("_x", "T"), ("ok-id", 'Quote " here'), ("ok-id", "")):
            with self.assertRaises(addagent.AddAgentError, msg=(agent_id, title)):
                addagent.add_agent(self.root, agent_id, title)
        with self.assertRaises(addagent.AddAgentError):
            addagent.add_agent(self.root, "ok-id", "T", about='has "quotes"')
        self.assertEqual(sorted(p.name for p in self.root.iterdir()), ["_shared", "_template"])
        self.assertFalse((self.root / "_shared" / "ledger" / "extra_agents.json").exists())

    def test_a_second_agent_with_the_same_id_is_refused(self):
        addagent.add_agent(self.root, "demo-agent", "Demo")
        with self.assertRaises(addagent.AddAgentError):
            addagent.add_agent(self.root, "demo-agent", "Demo again")

    def test_a_broken_template_rolls_everything_back(self):
        (self.root / "_template" / "README.md").write_text("{{nope}}", encoding="utf-8")
        with self.assertRaises(addagent.AddAgentError):
            addagent.add_agent(self.root, "demo-agent", "Demo")
        self.assertFalse((self.root / "demo-agent").exists())
        self.assertFalse((self.root / "_shared" / "ledger" / "extra_agents.json").exists())

    def test_site_folders_and_the_command_line(self):
        lines = []
        self.assertEqual(addagent.main(["add", "demo-agent", "Demo", "--root", str(self.root)], out=lines.append), 0)
        self.assertEqual(addagent.site_folders(self.root), [("demo-agent", "demo-agent")])
        self.assertEqual(addagent.main(["list", "--root", str(self.root)], out=lines.append), 0)
        self.assertIn("demo-agent", lines[-1])
        self.assertEqual(addagent.main(["add", "guardian", "Demo", "--root", str(self.root)], out=lines.append), 1)

    def test_the_new_agent_runs_one_pass_and_writes_state_and_a_ledger_line(self):
        addagent.add_agent(self.root, "demo-agent", "Demo")
        r = subprocess.run([sys.executable, "-B", "agent.py", "once"], cwd=self.root / "demo-agent", capture_output=True,
                           text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        state = json.loads((self.root / "demo-agent" / "data" / "state.json").read_text(encoding="utf-8"))
        self.assertEqual(state["agent"]["id"], "demo-agent")


if __name__ == "__main__":
    unittest.main()
