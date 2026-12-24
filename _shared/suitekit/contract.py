"""The part contract: one `suite.json` in each part folder (design: the Jarvis repo's suite-pack/DESIGN.md).

The installer and the Suite app read only this file, so a part needs no code of its own in them. An agent a friend
adds has the same file (`<agent id>/suite.json`), so it shows in the app like any other part.

    {"id": "guardian", "title": "...", "about": "one plain line",
     "python": "3.12", "requirements": "requirements.txt",
     "setup": [["python", "-c", "..."]],
     "start": ["pythonw", "-m", "guardian", "run"],
     "stop":  {"kind": "event|port|command", "value": "..."},
     "running": {"kind": "mutex|port|process", "value": "..."},
     "keys": [{"env": "ANTHROPIC_API_KEY", "need": "required|optional", "why": "..."}],
     "at_sign_in": true, "default_on": true, "needs": [], "platforms": ["windows"]}

A key may also have `name`, `get_url`, `test` and `shared` ("claude": the one Claude key every app uses, asked for once).
`icon` (a .ico in the folder), `page` (the agent's own address on this PC), `inputs` (details that are not keys, each with
env, label, kind, need and why) and `after_install` (a list of things to do once) are optional; the Suite checks their
details (suite/contract.py in the Jarvis repo).

One key beyond the contract is allowed: `task_name`, the Task Scheduler name for an `at_sign_in` part. The
Orchestrator's supervisor finds an agent's task by the prefix "Sub-Agent NN - ", so an agent's `task_name` starts
with that.

    python -m suitekit check <folder or suite.json> ...     -> prints problems, exit 1 if any
"""
from __future__ import annotations

import json
import re
from pathlib import Path

ID_RE = re.compile(r"^[a-z][a-z0-9-]{1,30}$")
ENV_RE = re.compile(r"^[A-Z][A-Z0-9_]{2,63}$")        # the Suite wants 3 characters or more
PYTHON_RE = re.compile(r"^3\.\d{1,2}$")
STOP_KINDS = ("event", "port", "command")             # a mutex can only be read, so it cannot stop a part
RUNNING_KINDS = ("mutex", "port", "process")
NEEDS = ("required", "optional")
# names the Suite refuses to write for a part (they steer Windows, Python or the loader); the same list as the Suite's
RESERVED_ENV = {
    "PATH", "PATHEXT", "COMSPEC", "WINDIR", "SYSTEMROOT", "SYSTEMDRIVE", "TEMP", "TMP", "USERPROFILE", "USERNAME",
    "HOME", "APPDATA", "LOCALAPPDATA", "PROGRAMFILES", "PROGRAMDATA", "PSMODULEPATH", "PYTHONPATH", "PYTHONHOME",
    "PYTHONSTARTUP", "PYTHONUSERBASE", "PYTHONIOENCODING", "LD_PRELOAD", "LD_LIBRARY_PATH", "DYLD_LIBRARY_PATH",
    "NODE_OPTIONS", "NODE_PATH",
}
SHELLS = ("cmd", "powershell", "pwsh", "bash", "sh", "zsh", "wscript", "cscript", "mshta")
PLATFORMS = ("windows", "mac")
REQUIRED = ("id", "title", "about", "python", "requirements", "setup", "start", "stop", "running", "keys",
            "at_sign_in", "default_on", "needs", "platforms")
OPTIONAL = ("task_name", "icon", "page", "inputs", "after_install")
KEY_FIELDS = {"env", "need", "why"}
KEY_EXTRAS = {"name", "get_url", "test", "shared"}
INPUT_FIELDS = {"env", "label", "kind", "need", "why"}
INPUT_EXTRAS = {"default", "choices", "find"}


def _text(v, limit=200) -> bool:
    return isinstance(v, str) and 0 < len(v.strip()) and len(v) <= limit and "\n" not in v


def _kind_value(name, v, kinds, out) -> None:
    if not isinstance(v, dict) or set(v) != {"kind", "value"}:
        out.append(f"{name} must be an object with kind and value")
        return
    if v["kind"] not in kinds:
        out.append(f"{name}.kind must be one of {', '.join(kinds)}")
    if not _text(v["value"]):
        out.append(f"{name}.value must be a short text")
    elif v["kind"] == "port" and not (v["value"].isdigit() and 1 <= int(v["value"]) <= 65535):
        out.append(f"{name}.value must be a port number as text")


def problems(d) -> list[str]:
    """Every way `d` (a parsed suite.json) breaks the contract. An empty list means it is valid."""
    out: list[str] = []
    if not isinstance(d, dict):
        return ["suite.json must hold one object"]
    for k in REQUIRED:
        if k not in d:
            out.append(f"missing key: {k}")
    for k in d:
        if k not in REQUIRED and k not in OPTIONAL:
            out.append(f"unknown key: {k}")
    if out:
        return out
    if not (isinstance(d["id"], str) and ID_RE.match(d["id"])):
        out.append("id must be lower case letters, digits and hyphens, starting with a letter")
    if not _text(d["title"], 60):
        out.append("title must be one short line")
    if not _text(d["about"], 160):
        out.append("about must be one plain line of at most 160 characters")
    if not (isinstance(d["python"], str) and PYTHON_RE.match(d["python"])):
        out.append('python must look like "3.12"')
    if not isinstance(d["requirements"], str) or len(d["requirements"]) > 120:
        out.append("requirements must be a file name (or empty text for none)")
    elif d["requirements"] and (d["requirements"].startswith(("/", "\\")) or ".." in Path(d["requirements"]).parts
                                or ":" in d["requirements"]):
        out.append("requirements must stay inside the part folder")
    cmds = [("start", d["start"])]
    if isinstance(d["setup"], list):
        cmds += [(f"setup[{i}]", c) for i, c in enumerate(d["setup"])]
    else:
        out.append("setup must be a list of commands")
    for name, c in cmds:
        if not (isinstance(c, list) and c and all(isinstance(x, str) and x for x in c)):
            out.append(f"{name} must be a list of words (program first), not one text")
        elif Path(c[0].replace("\\", "/")).stem.lower() in SHELLS:
            out.append(f"{name} must not start a shell ({c[0]}): name the program itself")
    _kind_value("stop", d["stop"], STOP_KINDS, out)
    _kind_value("running", d["running"], RUNNING_KINDS, out)
    if not isinstance(d["keys"], list):
        out.append("keys must be a list")
    else:
        for i, k in enumerate(d["keys"]):
            if not (isinstance(k, dict) and KEY_FIELDS <= set(k) <= KEY_FIELDS | KEY_EXTRAS):
                out.append(f"keys[{i}] needs env, need and why")
                continue
            for extra in sorted(KEY_EXTRAS & set(k)):
                if not _text(k[extra]):
                    out.append(f"keys[{i}].{extra} must be a short text")
            if not (isinstance(k["env"], str) and ENV_RE.match(k["env"])):
                out.append(f"keys[{i}].env must be an environment variable name (3 or more characters)")
            elif k["env"] in RESERVED_ENV:
                out.append(f"keys[{i}].env {k['env']} is a name the system uses; choose another")
            if k["need"] not in NEEDS:
                out.append(f"keys[{i}].need must be required or optional")
            if not _text(k["why"], 160):
                out.append(f"keys[{i}].why must be one short line")
    if "icon" in d and not (_text(d["icon"]) and d["icon"].lower().endswith(".ico") and ":" not in d["icon"]
                            and not d["icon"].startswith(("/", "\\")) and ".." not in d["icon"].replace("\\", "/").split("/")):
        out.append("icon must be a .ico file inside the part folder")
    if "page" in d and not (_text(d["page"]) and re.match(r"http://(127\.0\.0\.1|localhost):\d{1,5}(/|$)", d["page"])):
        out.append("page must be an address on this PC, like http://127.0.0.1:8780/")
    for i, row in enumerate(d["inputs"] if isinstance(d.get("inputs", []), list) and "inputs" in d else []):
        if not (isinstance(row, dict) and INPUT_FIELDS <= set(row) <= INPUT_FIELDS | INPUT_EXTRAS):
            out.append(f"inputs[{i}] needs env, label, kind, need and why")
        elif not (isinstance(row["env"], str) and ENV_RE.match(row["env"])) or row["env"] in RESERVED_ENV:
            out.append(f"inputs[{i}].env must be an environment variable name the system does not use")
    for k in ("inputs", "after_install"):
        if k in d and not isinstance(d[k], list):
            out.append(f"{k} must be a list")
    for k in ("at_sign_in", "default_on"):
        if not isinstance(d[k], bool):
            out.append(f"{k} must be true or false")
    if not (isinstance(d["needs"], list) and all(isinstance(x, str) and ID_RE.match(x) for x in d["needs"])):
        out.append("needs must be a list of part ids")
    elif d["id"] in d["needs"]:
        out.append("a part cannot need itself")
    if not (isinstance(d["platforms"], list) and d["platforms"] and all(p in PLATFORMS for p in d["platforms"])
            and len(set(d["platforms"])) == len(d["platforms"])):
        out.append("platforms must list windows and / or mac")
    if "task_name" in d and not (_text(d["task_name"], 80) and d["task_name"].isprintable()
                                 and not re.search(r'[\\/:*?"<>|]', d["task_name"])):
        out.append('task_name must be one short line without \\ / : * ? " < > |')
    return out


def load(path) -> dict:
    p = Path(path)
    if p.is_dir():
        p = p / "suite.json"
    return json.loads(p.read_text(encoding="utf-8"))


def check_file(path) -> list[str]:
    try:
        return problems(load(path))
    except (OSError, ValueError) as e:
        return [f"cannot read {path}: {e}"]


def cycle(parts: dict) -> list[str]:
    """Part ids that sit in a needs loop, given {id: suite.json dict}."""
    bad = set()
    for start in parts:
        seen, todo = set(), list(parts[start].get("needs", []))
        while todo:
            n = todo.pop()
            if n == start:
                bad.add(start)
                break
            if n in seen or n not in parts:
                continue
            seen.add(n)
            todo += parts[n].get("needs", [])
    return sorted(bad)
