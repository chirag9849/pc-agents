"""Add an agent: copy `_template/`, fill the names, register the agent.

The Suite app's "Add an agent" button and `python -m suite add-agent <id> "<title>"` call `add_agent()`. It does four
things and nothing else:

1. copies `<root>/_template/` to `<root>/<id>/` (the agent's own folder, next to Guardian and Equity);
2. fills the placeholders in the copy: {{id}} {{title}} {{about}} {{num}} {{num2}} {{port}};
3. writes one line for the agent into `<root>/_shared/ledger/extra_agents.json`;
4. checks the filled `suite.json` against the contract (`contract.py`).

Step 3 is the whole registration. These read that file, so there is no other file to edit:

- `_shared/ledger/ledger.py`: adds the agent to `ledger.AGENTS` (its name and dial colour), so the Orchestrator's day
  dial, its health checks (`supervisor.discover`, by the number in `agent.toml`) and `present_agents()` all see it;
- `Orchestrator/orchestrator/overview.py`: its card text ("what", "when") and page;
- `Orchestrator/orchestrator/server.py` and `_shared/cloud/publisher.py`: its port (8780 + number), so the site
  publisher reads `http://127.0.0.1:<port>/api/state` and the website's buttons reach it;
- `_shared/cloud/build.py` (via `site_folders()` below): its `ui/` page, when it has one.

Numbers 6 to 9 are free (1 to 4 and 0 belong to the shipped agents and the Orchestrator, 5 and port 8785 are kept
for the next shipped agent; 8790 and up are demo ports), so a PC holds at most four added agents.

    python addagent.py add <id> "<title>" [--about "..."] [--when "..."] [--root DIR]
    python addagent.py list [--root DIR]
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import contract  # noqa: E402

EXTRA_FILE = Path("_shared") / "ledger" / "extra_agents.json"
TEMPLATE = "_template"
FIRST_NUMBER, LAST_NUMBER = 6, 9                 # 5 (port 8785) is kept for the next shipped agent
TITLE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 &'.,()-]{0,58}$")      # no quote, backslash or newline: safe in JSON, TOML and Python
ABOUT_RE = re.compile(r"^[^\"\\\x00-\x1f]{1,160}$")
RESERVED = {"orchestrator", "guardian", "placement", "academic", "equity", "relay", "demo", "api", "suite", "shared",
            "template", "data", "ui", "login", "logout", "assets"}
WINDOWS_DEVICES = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}
SHIPPED = {"guardian": 1, "placement": 2, "academic": 3, "equity": 4, "counter": 5}
COLORS = ["#c792ea", "#f2a65a", "#5ad1d1", "#e8c547", "#ff7a90"]       # dial colours for added agents (Sui ramp neighbours)
TEXT_FILES = {".json", ".py", ".toml", ".md", ".txt", ".html", ".js", ".css"}
PLACEHOLDER = re.compile(r"\{\{[a-z0-9]+\}\}")


class AddAgentError(Exception):
    """A plain-words reason the agent was not added. Nothing is left behind when this is raised."""


def extra_path(root) -> Path:
    return Path(root) / EXTRA_FILE


def load_extra(root) -> dict:
    """{id: {num, name, short, color, what, when, folder}}: the agents this PC added. Missing or broken file = none."""
    try:
        data = json.loads(extra_path(root).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def site_folders(root) -> list[tuple[str, str]]:
    """[(agent id, folder name)] of the added agents, for the site builder (it keeps those with a ui/index.html)."""
    return [(aid, str(m.get("folder") or aid)) for aid, m in load_extra(root).items() if isinstance(m, dict)]


def used_numbers(root) -> set[int]:
    nums = set(SHIPPED.values()) | {0}
    nums |= {m["num"] for m in load_extra(root).values() if isinstance(m, dict) and isinstance(m.get("num"), int)}
    import tomllib
    for f in Path(root).glob("*/agent.toml"):
        try:
            n = tomllib.loads(f.read_text(encoding="utf-8")).get("number")
        except (OSError, ValueError):
            continue
        if isinstance(n, int):
            nums.add(n)
    return nums


def next_number(root) -> int:
    used = used_numbers(root)
    for n in range(FIRST_NUMBER, LAST_NUMBER + 1):
        if n not in used:
            return n
    raise AddAgentError(f"All agent numbers {FIRST_NUMBER} to {LAST_NUMBER} are taken. Remove one first.")


def fill(text: str, values: dict, bare: bool = True) -> str:
    """Replace {{key}} with its value. A quoted number ("{{num}}", "{{port}}") becomes a bare number, so TOML gets an
    integer (not in JSON, where `bare` is False and a port stays text). A placeholder with no value is left alone
    (the check afterwards reports it)."""
    for k in ("num", "port"):
        if bare and k in values:
            text = text.replace('"{{%s}}"' % k, str(values[k]))
    return PLACEHOLDER.sub(lambda m: str(values.get(m.group(0)[2:-2], m.group(0))), text)


def values_for(agent_id: str, title: str, about: str, num: int) -> dict:
    return {"id": agent_id, "title": title, "about": about, "num": num, "num2": f"{num:02d}", "port": 8780 + num}


def _check_names(root: Path, agent_id: str, title: str, about: str) -> None:
    if not contract.ID_RE.match(agent_id or ""):
        raise AddAgentError("The id must be lower case letters, digits and hyphens, starting with a letter (2 to 31 characters).")
    if agent_id in RESERVED or agent_id.startswith("_") or agent_id.split(".")[0].upper() in WINDOWS_DEVICES:
        raise AddAgentError(f'"{agent_id}" is a reserved name. Choose another id.')
    if not TITLE_RE.match(title or ""):
        raise AddAgentError("The title must be 1 to 59 plain characters: letters, digits, spaces and & ' . , ( ) -")
    if not ABOUT_RE.match(about or ""):
        raise AddAgentError("The about line must be 1 to 160 characters, with no quote marks or backslashes.")
    if agent_id in load_extra(root) or (root / agent_id).exists():
        raise AddAgentError(f'An agent or folder called "{agent_id}" already exists.')


def add_agent(root, agent_id: str, title: str, about: str = "", when: str = "every 30 min") -> dict:
    """Make agent `agent_id` in `root` (the folder that holds `_template/` and `_shared/`). Returns
    {id, title, num, port, folder, suite_json, registered}. Raises AddAgentError with nothing left behind."""
    root = Path(root).resolve()
    template = root / TEMPLATE
    if not (template / "suite.json").is_file():
        raise AddAgentError(f"No {TEMPLATE} folder in {root}.")
    about = about.strip() or f"{title} is an agent added on this PC."
    when = when.strip()
    if not ABOUT_RE.match(when or "x"):
        raise AddAgentError("The schedule text must have no quote marks or backslashes.")
    _check_names(root, agent_id, title, about)
    num = next_number(root)
    vals = values_for(agent_id, title, about, num)
    dest = root / agent_id
    extra_before = extra_path(root).read_bytes() if extra_path(root).exists() else None
    try:
        shutil.copytree(template, dest, ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "data", ".venv"))
        for f in dest.rglob("*"):
            if f.is_file() and f.suffix in TEXT_FILES:
                f.write_text(fill(f.read_text(encoding="utf-8"), vals, f.suffix != ".json"), encoding="utf-8")
        left = [str(f.relative_to(dest)) for f in dest.rglob("*") if f.is_file() and f.suffix in TEXT_FILES
                and PLACEHOLDER.search(f.read_text(encoding="utf-8"))]
        if left:
            raise AddAgentError("The template has a placeholder with no value in: " + ", ".join(left))
        bad = contract.check_file(dest / "suite.json")
        if bad:
            raise AddAgentError("suite.json is not valid after filling: " + "; ".join(bad))
        register(root, agent_id, num, title, about, when)
    except BaseException:
        shutil.rmtree(dest, ignore_errors=True)
        if extra_before is None:
            extra_path(root).unlink(missing_ok=True)
        else:
            extra_path(root).write_bytes(extra_before)
        raise
    return {"id": agent_id, "title": title, "num": num, "port": vals["port"], "folder": str(dest),
            "suite_json": str(dest / "suite.json"), "registered": str(extra_path(root))}


def register(root, agent_id: str, num: int, title: str, about: str, when: str) -> None:
    """Write the one registry line (the whole registration, see the module text). Atomic: a half file never appears."""
    root = Path(root)
    data = load_extra(root)
    data[agent_id] = {"num": num, "name": title, "short": title.split(" ")[0][:14] or agent_id,
                      "color": COLORS[(num - FIRST_NUMBER) % len(COLORS)], "what": about, "when": when,
                      "folder": agent_id}
    p = extra_path(root)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    os.replace(tmp, p)


def main(argv=None, out=print) -> int:
    ap = argparse.ArgumentParser(prog="addagent")
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("add")
    a.add_argument("id")
    a.add_argument("title")
    a.add_argument("--about", default="")
    a.add_argument("--when", default="every 30 min")
    a.add_argument("--root", default=str(HERE.parent.parent))
    ls = sub.add_parser("list")
    ls.add_argument("--root", default=str(HERE.parent.parent))
    args = ap.parse_args(argv)
    try:
        if args.cmd == "list":
            for aid, m in sorted(load_extra(args.root).items(), key=lambda kv: kv[1].get("num", 99)):
                out(f'{m.get("num")}  {aid}  port {8780 + int(m.get("num", 0))}  {m.get("name")}')
            return 0
        info = add_agent(args.root, args.id, args.title, args.about, args.when)
    except AddAgentError as e:
        out(f"Not added: {e}")
        return 1
    out(json.dumps(info, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
