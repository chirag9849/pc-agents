"""The shared ledger: every sub-agent records what it did here, the orchestrator's day dial
reads it. One JSON line per event in events.jsonl, and the same day as Markdown in
log/YYYY-MM-DD.md (rewritten on every record).

    import sys; sys.path.insert(0, r"<path to Sub-Agents>/_shared/ledger")
    import ledger
    ledger.record("guardian", "ping", "Up next · 15:00: Draft Northbridge one-pager",
                  channels=["popup", "phone"], ref="task:ab12")

Event fields: id, ts (ISO, Asia/Kolkata), agent, kind, title, detail, channels (where it
reached the owner: popup | phone | email; empty = done quietly), outcome (on a ping:
non-empty = the owner handled it; on mail/task: its priority), ref, priority (optional:
"low" | "high"). ACK CONTRACT (2026-11-20): when the owner acts on a ping (phone button, dashboard
Done/Snooze, ...), the agent records ledger.record(agent, "ack", <ping title>, outcome=<done |
snoozed | opened | read | dismissed | booked>, ref=<the ping's ref>, channels=()). Every ping must
carry a ref so it can be acked. A ping is handled when a later line with its ref is an ack, a done,
or a replan the owner made. Old note on priority (optional:
"low" = routine background, e.g. stock-news roundups; "high" = urgent),
span ([start, end] for things with a duration, e.g. a booked block), origin (live |
backfill; never shown on any view).
"""
from __future__ import annotations

import json
import os
import re
import threading
import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

HERE = Path(__file__).resolve().parent
EVENTS = HERE / "events.jsonl"
LOGDIR = HERE / "log"
TZ = ZoneInfo("Asia/Kolkata")

# Every sub-agent, for names and dial colours (Sui ramp). Add new agents here.
AGENTS = {
    "guardian": {"num": 1, "name": "Outlook & Tasks Guardian", "short": "Guardian", "color": "#1e6cff"},
    "placement": {"num": 2, "name": "Placement Intelligence", "short": "Placement", "color": "#86aef8"},
    "academic": {"num": 3, "name": "Academic Command Center", "short": "Academic", "color": "#eef2fa"},
    "equity": {"num": 4, "name": "Equity Intelligence", "short": "Equity", "color": "#7fd6a0"},
}

EXTRA = HERE / "extra_agents.json"    # agents this PC added (suite "add-agent", _shared/suitekit/addagent.py); git-ignored


def extra_agents() -> dict:
    """{id: {num, name, short, color, what, when, folder}} of the added agents. No file, or a broken one = none."""
    try:
        data = json.loads(EXTRA.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


for _id, _m in extra_agents().items():     # never replaces a shipped agent or takes its number; a half-filled line is skipped
    if _id not in AGENTS and isinstance(_m, dict) and isinstance(_m.get("num"), int) and 5 <= _m["num"] <= 9 \
            and _m["num"] not in {a["num"] for a in AGENTS.values()} \
            and all(isinstance(_m.get(k), str) and _m[k] for k in ("name", "short", "color")):
        AGENTS[_id] = {k: _m[k] for k in ("num", "name", "short", "color")}

KINDS = {
    "ping": "Pinged you",            # a nudge / alert that reached the owner
    "mail": "Triaged mail",          # important mail found
    "task": "Created task",
    "merge": "Merged duplicate",
    "block": "Booked time",
    "replan": "Re-planned",
    "done": "Closed task",
    "digest": "Sent digest",
    "alert": "Raised alert",
    "note": "Owner note",            # a note / unmute from the website: never closes a ping
}

_lock = threading.Lock()


@contextmanager
def _file_lock():
    """Cross-process lock (several agents append to one file)."""
    lock = HERE / ".lock"
    with _lock:
        fh = open(lock, "a+")
        try:
            if os.name == "nt":
                import msvcrt
                for _ in range(200):
                    try:
                        msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
                        break
                    except OSError:
                        threading.Event().wait(0.02)
            yield
        finally:
            if os.name == "nt":
                try:
                    import msvcrt
                    fh.seek(0)
                    msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
                except OSError:
                    pass
            fh.close()


def _iso(dt: datetime) -> str:
    return dt.astimezone(TZ).isoformat(timespec="seconds")


def record(agent: str, kind: str, title: str, detail: str = "", channels=(), outcome: str = "",
           ref: str = "", ts: datetime | None = None, span: tuple | None = None,
           origin: str = "live", render: bool = True, **extra) -> dict:
    """extra: optional fields, e.g. priority ("low" | "high") or handled_at."""
    if origin != "live":
        raise ValueError("real activity only: no backfill lines")
    ts = ts or datetime.now(TZ)
    ev = {"id": uuid.uuid4().hex[:12], "ts": _iso(ts), "agent": agent, "kind": kind, "title": title,
          "detail": detail, "channels": list(channels), "outcome": outcome, "ref": ref,
          "span": [_iso(span[0]), _iso(span[1])] if span else None, "origin": origin}
    ev.update({k: v for k, v in extra.items() if v not in (None, "")})
    with _file_lock():
        torn = False                                  # a crash can leave a last line with no newline
        try:
            if EVENTS.stat().st_size:
                with open(EVENTS, "rb") as f:
                    f.seek(-1, 2)
                    torn = f.read(1) != b"\n"
        except OSError:
            pass
        with open(EVENTS, "a", encoding="utf-8") as f:
            f.write(("\n" if torn else "") + json.dumps(ev, ensure_ascii=False) + "\n")
    if render:
        render_day(ts.astimezone(TZ).date().isoformat())
    return ev


_PUSH_FAILED = re.compile(r"(\s*\u00b7\s*|^)Phone push failed: [^\u00b7]*")
NOT_SENT = "It did not reach your phone."


def is_ping(e: dict) -> bool:
    """A ping: it reached him, or it was sent and did not arrive (`unsent`). The one count for every page
    (isPing in _shared/sui/dial.js is the same rule)."""
    return bool(e.get("channels") or e.get("unsent"))


def _clean(e) -> dict | None:
    """One parsed line as an event every reader can use, or None when it is not one (no object, no text ts).
    Missing or wrong-typed fields get the empty value record() would have written."""
    if not isinstance(e, dict) or not isinstance(e.get("ts"), str) or not e["ts"]:
        return None
    for k in ("id", "agent", "kind", "title", "detail", "outcome", "ref"):
        if not isinstance(e.get(k), str):
            e[k] = "" if e.get(k) is None else str(e[k])
    ch = e.get("channels")
    e["channels"] = [str(c) for c in ch if c is not None] if isinstance(ch, list) else []
    if "Phone push failed: " in e["detail"]:         # the file keeps the technical reason; every reader gets plain words
        e["detail"] = _PUSH_FAILED.sub(lambda m: (" \u00b7 " if m.start() else "") + NOT_SENT, e["detail"])
        if not e["channels"]:
            e["unsent"] = True
    sp = e.get("span")
    if sp is not None and not (isinstance(sp, list) and len(sp) == 2 and all(isinstance(x, str) for x in sp)):
        e["span"] = None
    return e


def read(day: str | None = None, agent: str | None = None, public: bool = False) -> list[dict]:
    """Events of one day (YYYY-MM-DD, IST) or all; public=True drops internal fields."""
    if not EVENTS.exists():
        return []
    out = []
    with open(EVENTS, encoding="utf-8", errors="replace") as f:      # a torn multi-byte character spoils one line only
        for line in f:
            try:
                e = _clean(json.loads(line))
            except json.JSONDecodeError:
                continue
            if e is None:                    # a damaged or foreign line never stops the dial, the site or record()
                continue
            if day and not e["ts"].startswith(day):
                continue
            if agent and e["agent"] != agent:
                continue
            if public:
                e = {k: v for k, v in e.items() if k != "origin"}
            out.append(e)
    out.sort(key=lambda e: e["ts"])
    return out


def days() -> list[str]:
    return sorted({e["ts"][:10] for e in read()})


def _md_escape(s: str) -> str:
    return (s or "").replace("|", "/").replace("\n", " ").strip()


def shown(evs: list[dict], now: datetime | None = None) -> list[dict]:
    """Only what has happened by `now`: a line written ahead of its time (showcase.py's
    evening) appears on the dial and in the day's log once its time comes."""
    cut = _iso(now or datetime.now(TZ))
    return [e for e in evs if e["ts"] <= cut]


def render_day(day: str) -> Path:
    evs = shown(read(day))
    LOGDIR.mkdir(exist_ok=True)
    d = datetime.fromisoformat(day)
    pings = [e for e in evs if is_ping(e)]
    solved = [e for e in evs if e["kind"] in ("task", "merge", "block", "replan", "done", "mail")]
    lines = [f"# {d:%A, %d %B %Y}", "",
             f"**{len(pings)} pings · {len(solved)} things handled · {len(evs)} events**", ""]
    by_agent: dict[str, int] = {}
    for e in evs:
        by_agent[e["agent"]] = by_agent.get(e["agent"], 0) + 1
    for a, n in sorted(by_agent.items()):
        lines.append(f"- {AGENTS.get(a, {}).get('name', a)}: {n} events")
    lines += ["", "| Time | Agent | What | Details | Reached you via |", "|---|---|---|---|---|"]
    for e in evs:
        t = e["ts"][11:16]
        if e.get("span"):
            t += f" ({e['span'][0][11:16]}–{e['span'][1][11:16]})"
        lines.append(f"| {t} | {AGENTS.get(e['agent'], {}).get('short', e['agent'])} | "
                     f"{KINDS.get(e['kind'], e['kind'])}: {_md_escape(e['title'])} | {_md_escape(e['detail'])} | "
                     f"{', '.join(e['channels']) or '—'} |")
    p = LOGDIR / f"{day}.md"
    p.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return p


def render_all():
    for d in days():
        render_day(d)
