"""approve / reject a proposal. Approve writes the exact change into the owning agent's config
(after a backup in _shared/learn/backups/, which can hold private config: never publish it) and
adds a dated line to SUBAGENTS_RULES.md under "Decisions the owner made". A change whose key the
agent's code doesn't read yet is recorded as "needs code" and the config is left alone; approving
it again once the code exists applies it.
"""
from __future__ import annotations

import json
import re
import shutil
from datetime import datetime
from pathlib import Path

from . import propose as P
from . import stats as S

BACKUPS = S.HERE / "backups"
RULES = S.ROOT / "SUBAGENTS_RULES.md"
RESTART = {"guardian": "Sub-Agent 01 - Outlook and Tasks Guardian", "placement": "Sub-Agent 02 - Placement Intelligence",
           "academic": "Sub-Agent 03 - Academic Command Center", "orchestrator": "Sub-Agent 00 - Orchestrator"}
# Equity re-reads config.json every cycle, so it needs no restart.


def toml_lit(v) -> str:
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return str(v)
    if isinstance(v, (list, tuple)):
        return "[" + ", ".join(toml_lit(x) for x in v) + "]"
    return json.dumps(str(v), ensure_ascii=False)


def toml_set(text: str, section: str, key: str, value, note: str = "") -> str:
    """Set `key = value` inside [section], keeping every other line (and its comments) as it was."""
    line = f"{key} = {toml_lit(value)}" + (f"  # {note}" if note else "") + "\n"
    lines = text.splitlines(keepends=True)
    if lines and not lines[-1].endswith("\n"):
        lines[-1] += "\n"
    head = next((i for i, x in enumerate(lines) if x.strip() == f"[{section}]"), None)
    if head is None:
        return "".join(lines) + ("\n" if lines and lines[-1].strip() else "") + f"[{section}]\n" + line
    end = next((j for j in range(head + 1, len(lines)) if lines[j].lstrip().startswith("[")), len(lines))
    pat = re.compile(rf"^\s*{re.escape(key)}\s*=")
    for j in range(head + 1, end):
        if pat.match(lines[j]):
            lines[j] = line
            return "".join(lines)
    last = head
    for j in range(head + 1, end):
        if lines[j].strip():
            last = j
    lines.insert(last + 1, line)
    return "".join(lines)


def apply_change(ch: dict, pid: str, now: datetime, root: Path = S.ROOT, backups: Path = BACKUPS) -> str:
    """Write the change; returns the backup path (relative to root when possible)."""
    p = root / ch["file"]
    backups.mkdir(parents=True, exist_ok=True)
    bak = None
    if p.exists():
        bak = backups / f"{ch['agent']}-{p.name}.{now:%Y%m%d-%H%M%S}.{pid}.bak"
        shutil.copy2(p, bak)
    cur = P.read_value(ch, root)
    val = P.target_value(ch, cur)
    if ch["format"] == "json":
        raw = p.read_text(encoding="utf-8") if p.exists() else "{}"
        d = json.loads(raw)
        d[ch["key"]] = val
        p.write_text(json.dumps(d, indent=2, ensure_ascii=False) + ("\n" if raw.endswith("\n") else ""), encoding="utf-8")
    else:
        raw = p.read_text(encoding="utf-8") if p.exists() else ""
        p.write_text(toml_set(raw, ch["section"] or "learn", ch["key"], val, f"learn {pid}, {now:%Y-%m-%d}"),
                     encoding="utf-8")
    if bak is None:
        return "(new file)"
    try:
        return str(bak.relative_to(root)).replace("\\", "/")
    except ValueError:
        return str(bak)


def describe(ch: dict | None) -> str:
    if not ch:
        return "no setting change"
    where = f"{ch['file']}" + (f" [{ch['section']}]" if ch["format"] == "toml" and ch.get("section") else "")
    op = "+=" if ch["op"] == "add" else "="
    return f"{where} {ch['key']} {op} {json.dumps(ch['value'], ensure_ascii=False)}"


def rules_line(p: dict, now: datetime, verdict: str) -> str:
    ev = p["evidence"]
    nums = ", ".join(f"{k} {v}" for k, v in ev.items() if k in ("pings", "handled", "share", "median_min",
                                                                     "open_24h", "days", "ignored_in_a_row")
                     and v is not None)
    if verdict == "rejected":
        return (f"- **Learning {p['id']} rejected ({now:%Y-%m-%d}):** {p['title']}. Keep as is; not offered again "
                f"for {P.COOLDOWN_DAYS} days. Evidence: {nums}.")
    tail = (f" Needs code in {p['agent']} before it takes effect (config not changed)." if p.get("needs_code")
            else (f" Backup: `{p['backup']}`." if p.get("backup") else ""))
    return (f"- **Learning {p['id']} approved ({now:%Y-%m-%d}):** {p['title']}: {describe(p['change'])}. "
            f"Evidence: {nums}.{tail}")


def add_rules_line(text_line: str, path: Path = RULES) -> bool:
    """Append under "## Decisions the owner made" (at the end of that section)."""
    if not path.exists():
        return False
    t = path.read_text(encoding="utf-8")
    m = re.search(r"^## Decisions the owner made\s*$", t, re.M)
    if not m:
        return False
    nxt = re.search(r"^## ", t[m.end():], re.M)
    end = m.end() + nxt.start() if nxt else len(t)
    body = t[:end].rstrip("\n")
    path.write_text(body + "\n" + text_line + "\n\n" + t[end:].lstrip("\n"), encoding="utf-8")
    return True


def decide(pid: str, verdict: str, now: datetime | None = None, path: Path = P.PROPOSALS, root: Path = S.ROOT,
           rules: Path = RULES, backups: Path = BACKUPS) -> dict:
    now = now or datetime.now(S.TZ)
    d = P.load(path)
    p = next((x for x in d["proposals"] if x["id"].lower() == pid.lower()), None)
    if not p:
        return {"ok": False, "error": f"no proposal {pid}"}
    redo = verdict == "approved" and p["status"] == "approved" and p.get("needs_code") and not p.get("applied")
    if p["status"] != "pending" and not redo:
        return {"ok": False, "error": f"{p['id']} is already {p['status']}"}
    msg = ""
    if verdict == "approved" and p["change"]:
        p["needs_code"] = not P.code_reads(p["change"], root)
        if p["needs_code"]:
            msg = f"Approved, but {p['agent']} doesn't read '{p['change']['key']}' yet: recorded as needs code."
        elif P.is_noop(p["change"], root):
            p["applied"], msg = True, "Approved; the setting was already in place."
        else:
            p["backup"] = apply_change(p["change"], p["id"], now, root, backups)
            p["applied"] = True
            msg = f"Applied: {describe(p['change'])}."
            if p["agent"] in RESTART:
                msg += f" Restart the task \"{RESTART[p['agent']]}\" so it reads the new setting."
    elif verdict == "approved":
        p["applied"], msg = True, "Approved: noted in the rules book (no setting to change)."
    else:
        msg = "Rejected: nothing changed."
    if not redo or p.get("applied"):
        add_rules_line(rules_line(p, now, verdict), rules)
    p["status"], p["decided"] = verdict, now.isoformat(timespec="seconds")
    P.save(d, path)
    return {"ok": True, "proposal": p, "message": msg}
