"""Rule-based setting changes from the stats. Nothing is applied here: proposals wait in
proposals.json until the owner runs `python -m learn approve <id>` (or reject).

Only pings that could be marked handled count (a `ref` or an `outcome`), and only settled ones
(handled, or still open after 24 h), so a ping sent ten minutes ago is not "ignored".
"""
from __future__ import annotations

import json
import re
import tomllib
from datetime import datetime, timedelta
from pathlib import Path

from . import stats as S

PROPOSALS = S.HERE / "proposals.json"
WINDOW_DAYS = 28            # propose looks at the last four weeks
COOLDOWN_DAYS = 30          # a rejected proposal is not offered again for this long
QUIET = {"min_pings": 8, "min_days": 7, "max_share": 0.15}
MUTE = {"run": 5}           # a stock's last N solo alerts all ignored
KEEP = {"min_pings": 8, "min_days": 7, "min_fast_share": 0.80}

# where each agent's settings live and the code that would read them
AGENT_CFG = {
    "guardian": ("Outlook and Tasks Guardian skill/config.toml", "toml", "Outlook and Tasks Guardian skill/guardian"),
    "equity": ("Equity Intelligence skill/config.json", "json", "Equity Intelligence skill/equity"),
    "placement": ("Placement Intelligence skill/config.toml", "toml", "Placement Intelligence skill/placement"),
    "academic": ("Academic Command Center skill/config.toml", "toml", "Academic Command Center skill/academic"),
    "orchestrator": ("Orchestrator/config.toml", "toml", "Orchestrator/orchestrator"),
}
# levers the agents already read: (section, key, op, value, plain words)
QUIET_LEVERS = {
    "guardian up-next nudge": ("notify", "nudge_blocks", "set", False, "turn off 'Up next' nudges"),
    "guardian digest": ("notify", "digest_push", "set", False, "stop pushing the morning plan and evening wrap"),
    "equity stock alert": (None, "max_alerts_per_stock_per_day", "set", 1, "at most 1 alert per stock per day"),
}


# what the agent's code uses when its config file leaves the key out
CODE_DEFAULTS = {("guardian", "nudge_blocks"): False, ("guardian", "digest_push"): False,
                 ("equity", "max_alerts_per_stock_per_day"): 3}


def label(cat: str) -> str:
    return cat.split(" ", 1)[1] if " " in cat else cat


# ------------------------------------------------------------------ config access
def change_for(agent: str, section: str | None, key: str, op: str, value, words: str) -> dict:
    f, fmt, code = AGENT_CFG.get(agent, (f"{agent}/config.toml", "toml", agent))
    if fmt == "toml" and section is None:
        section = "learn"
    return {"agent": agent, "file": f, "format": fmt, "section": section, "key": key, "op": op,
            "value": value, "code_dir": code, "words": words}


def read_value(ch: dict, root: Path = S.ROOT):
    p = root / ch["file"]
    dflt = CODE_DEFAULTS.get((ch["agent"], ch["key"]))
    if not p.exists():
        return dflt
    try:
        d = json.loads(p.read_text(encoding="utf-8")) if ch["format"] == "json" else tomllib.loads(
            p.read_text(encoding="utf-8"))
    except (ValueError, tomllib.TOMLDecodeError):
        return None
    if ch.get("section") and ch["format"] == "toml":
        d = d.get(ch["section"], {})
    return d.get(ch["key"], dflt)


def target_value(ch: dict, current):
    if ch["op"] == "add":
        cur = list(current or [])
        return cur if ch["value"] in cur else cur + [ch["value"]]
    return ch["value"]


def is_noop(ch: dict, root: Path = S.ROOT) -> bool:
    cur = read_value(ch, root)
    if ch["op"] == "add":
        return ch["value"] in (cur or [])
    if ch["key"] == "max_alerts_per_stock_per_day":
        return cur is not None and cur <= ch["value"]
    return cur == ch["value"]


def code_reads(ch: dict, root: Path = S.ROOT) -> bool:
    """Does the owning agent's code read this key yet? If not, approving records "needs code"."""
    d = root / ch["code_dir"]
    if not d.is_dir():
        return False
    pat = re.compile(r"[\"']" + re.escape(ch["key"]) + r"[\"']")
    for p in d.rglob("*.py"):
        if "__pycache__" in p.parts or ".venv" in p.parts:
            continue
        try:
            if pat.search(p.read_text(encoding="utf-8", errors="ignore")):
                return True
        except OSError:
            continue
    return False


# ------------------------------------------------------------------ the rules
def candidates(st: dict, root: Path = S.ROOT) -> list[dict]:
    rs = [r for r in st["rows"] if r["ackable"] and r["settled"]]
    out = []
    cats = S.group(rs, lambda r: r["category"])
    for cat, a in cats.items():
        agent = cat.split(" ", 1)[0]
        if agent == "orchestrator":
            continue                                   # its own weekly note: nothing to tune
        share = a["settled_handled"] / a["settled"] if a["settled"] else None
        ev = {"pings": a["pings"], "handled": a["handled"], "share": round(share, 3) if share is not None else None,
              "median_min": a["median_min"], "open_24h": a["open_24h"], "days": a["span_days"],
              "fast": a["fast"], "from": a["first"], "to": a["last"]}
        # 1) mostly ignored -> quiet or a daily note
        if a["pings"] >= QUIET["min_pings"] and a["span_days"] >= QUIET["min_days"] and share < QUIET["max_share"]:
            if cat in QUIET_LEVERS:
                sec, key, op, val, words = QUIET_LEVERS[cat]
                ch = change_for(agent, sec, key, op, val, words)
            else:
                ch = change_for(agent, "notify", "daily_note_categories", "add", label(cat),
                                f"send {label(cat)} pings as one line in a daily note, not one by one")
            out.append({"key": f"quiet:{cat}", "rule": "quiet", "agent": agent, "category": cat, "evidence": ev,
                        "change": ch})
        # 3) handled fast -> keep (or make) high priority
        if a["pings"] >= KEEP["min_pings"] and a["span_days"] >= KEEP["min_days"] and a["settled"] and \
                a["fast"] / a["settled"] > KEEP["min_fast_share"]:
            if a["high"] * 2 >= a["pings"]:
                ch = None                               # already high: record the decision only
            else:
                ch = change_for(agent, "notify", "high_priority_categories", "add", label(cat),
                                f"mark {label(cat)} pings high priority")
            out.append({"key": f"keep:{cat}", "rule": "keep", "agent": agent, "category": cat, "evidence": ev,
                        "change": ch})
    # 2) a stock whose last N solo alerts were all ignored -> no solo alerts for it
    by_sym: dict[str, list] = {}
    for r in rs:
        if r["category"] == "equity stock alert" and r["symbol"]:
            by_sym.setdefault(r["symbol"], []).append(r)
    for sym, lst in sorted(by_sym.items()):
        lst.sort(key=lambda r: r["ts"])
        last = lst[-MUTE["run"]:]
        if len(last) == MUTE["run"] and not any(r["handled"] for r in last):
            a = S.aggregate(lst)
            ev = {"pings": a["pings"], "handled": a["handled"], "ignored_in_a_row": MUTE["run"],
                  "days": a["span_days"], "from": a["first"], "to": a["last"]}
            ch = change_for("equity", None, "mute_symbols", "add", sym,
                            f"no solo alerts for {sym} (its news stays on the Equity page)")
            out.append({"key": f"mute:{sym}", "rule": "mute", "agent": "equity", "category": "equity stock alert",
                        "symbol": sym, "evidence": ev, "change": ch})
    # drop changes that are already in place
    return [c for c in out if c["change"] is None or not is_noop(c["change"], root)]


# ------------------------------------------------------------------ wording
def plain(c: dict) -> tuple[str, str]:
    ev, cat = c["evidence"], label(c["category"])
    agent = c["agent"].capitalize()
    if c["rule"] == "quiet":
        title = f"Quieter {agent} {cat} pings"
        why = (f"You acted on {ev['handled']} of {ev['pings']} {cat} pings over {ev['days']:.0f} days "
               f"({round((ev['share'] or 0) * 100)}%). Suggest: {c['change']['words']}.")
    elif c["rule"] == "mute":
        title = f"No solo alerts for {c['symbol']}"
        why = (f"The last {ev['ignored_in_a_row']} {c['symbol']} alerts went without action "
               f"({ev['handled']} of {ev['pings']} handled). Suggest: {c['change']['words']}.")
    else:
        title = f"Keep {agent} {cat} pings high priority"
        why = (f"You acted on {ev['fast']} of {ev['pings']} {cat} pings within {S.FAST_MIN} min "
               f"(median {ev['median_min']} min).") + (f" Suggest: {c['change']['words']}." if c["change"] else
                                                       " No setting changes; this is noted in the rules book.")
    return title, why


SYSTEM = ("You word suggested notification-setting changes for a busy MBA student's personal AI agents. "
          "For each item write a title (at most 9 words) and a why (one or two plain sentences, at most 35 words) "
          "that keeps every number given and the suggested change. Everyday words, no jargon, no em dashes, "
          "no exclamation marks, no praise.")
SCHEMA = {"type": "object", "properties": {"items": {"type": "array", "items": {
    "type": "object", "properties": {"id": {"type": "string"}, "title": {"type": "string"}, "why": {"type": "string"}},
    "required": ["id", "title", "why"], "additionalProperties": False}}},
    "required": ["items"], "additionalProperties": False}


def claude_words(new: list[dict]) -> dict[str, tuple[str, str]]:
    """One Haiku call for all new proposals via _shared/claude/claudekit.py; {} if unavailable."""
    if not new:
        return {}
    try:
        import sys
        p = S.SHARED / "claude"
        if not (p / "claudekit.py").exists():
            return {}
        if str(p) not in sys.path:
            sys.path.insert(0, str(p))
        import claudekit  # type: ignore
        if not claudekit.available():
            return {}
        user = json.dumps([{"id": c["id"], "draft_title": c["title"], "draft_why": c["why"]} for c in new],
                          ensure_ascii=False)
        data = claudekit.ask("orchestrator", "learn-proposals", SYSTEM, user, SCHEMA, model=claudekit.HAIKU,
                             max_tokens=1200, effort=None, essential=False)
        if not isinstance(data, dict):
            return {}
        return {i["id"]: (i["title"].strip(), i["why"].strip()) for i in data.get("items", [])
                if i.get("id") and i.get("title") and i.get("why")}
    except Exception:  # noqa: BLE001  wording is optional; the templates stand
        return {}


# ------------------------------------------------------------------ the proposals file
def load(path: Path = PROPOSALS) -> dict:
    try:
        d = json.loads(Path(path).read_text(encoding="utf-8"))
        if isinstance(d, dict) and isinstance(d.get("proposals"), list):
            return d
    except (OSError, ValueError):
        pass
    return {"proposals": [], "runs": []}


def save(d: dict, path: Path = PROPOSALS) -> None:
    tmp = Path(path).with_suffix(".tmp")
    tmp.write_text(json.dumps(d, indent=2, ensure_ascii=False, default=str) + "\n", encoding="utf-8")
    tmp.replace(path)


def next_id(d: dict) -> str:
    n = max([int(p["id"][1:]) for p in d["proposals"] if re.fullmatch(r"L\d+", p.get("id", ""))] + [0])
    return f"L{n + 1:03d}"


def run(now: datetime | None = None, evs: list[dict] | None = None, path: Path = PROPOSALS,
        root: Path = S.ROOT, use_claude: bool = True) -> dict:
    """Compute candidates, merge them into proposals.json. Returns {"new": [...], "updated": [...], "stats": ...}."""
    now = now or datetime.now(S.TZ)
    st = S.compute(evs, now, WINDOW_DAYS)
    d = load(path)
    by_key = {p["key"]: p for p in d["proposals"]}
    new, updated = [], []
    for c in candidates(st, root):
        old = by_key.get(c["key"])
        if old and old["status"] == "pending":
            old["evidence"], old["updated"] = c["evidence"], now.isoformat(timespec="seconds")
            updated.append(old)
            continue
        if old and old["status"] == "approved":
            continue
        if old and old["status"] == "rejected" and S.parse(old.get("decided")) and \
                now - S.parse(old["decided"]) < timedelta(days=COOLDOWN_DAYS):
            continue
        p = {"id": next_id(d), "key": c["key"], "created": now.isoformat(timespec="seconds"),
             "updated": now.isoformat(timespec="seconds"), "agent": c["agent"], "category": c["category"],
             "symbol": c.get("symbol", ""), "rule": c["rule"], "evidence": c["evidence"], "change": c["change"],
             "current": read_value(c["change"], root) if c["change"] else None,
             "needs_code": bool(c["change"]) and not code_reads(c["change"], root),
             "status": "pending", "decided": None, "applied": False, "backup": None}
        p["title"], p["why"] = plain(p)
        p["worded_by"] = "template"
        if old:                                      # a rejected one past its cool-down: offer again
            d["proposals"].remove(old)
        d["proposals"].append(p)
        by_key[p["key"]] = p
        new.append(p)
    if use_claude:
        for pid, (t, w) in claude_words(new).items():
            for p in new:
                if p["id"] == pid:
                    p["title"], p["why"], p["worded_by"] = t[:90], w[:300], "claude-haiku"
    d["runs"] = (d.get("runs") or [])[-19:] + [{"at": now.isoformat(timespec="seconds"), "new": [p["id"] for p in new],
                                                "updated": [p["id"] for p in updated],
                                                "pings": st["total"]["pings"], "days": st["total"]["span_days"]}]
    save(d, path)
    return {"new": new, "updated": updated, "stats": st, "pending": [p for p in d["proposals"] if p["status"] == "pending"]}


def why_none(st: dict) -> str:
    """An honest line on why nothing was proposed."""
    rs = [r for r in st["rows"] if r["ackable"] and r["settled"]]
    t = st["total"]
    if not t["pings"]:
        return "No pings yet in the last four weeks."
    span = S.aggregate(rs)["span_days"] if rs else 0
    return (f"Not enough data yet: {t['pings']} pings over {t['span_days']:.1f} days, {len(rs)} of them can be judged "
            f"(have a ref and are handled or over 24 h old) across {span:.1f} days. The rules need a category with "
            f">= {QUIET['min_pings']} pings over >= {QUIET['min_days']} days, or {MUTE['run']} alerts in a row for one stock.")
