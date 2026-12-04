"""Which pings the owner acts on and which he ignores, from the live ledger only.

A ping = an event with non-empty `channels`. Handled = the ACK CONTRACT in
`_shared/ledger/ledger.py` (same rule as `Orchestrator/orchestrator/overview.py` `_ping_handled`):
an `outcome` on the ping, or a later line with the same `ref` whose kind is "ack" or "done", or a
"replan" the owner made (detail says "snoozed" or "by you"). The time to handle is that later
line's time (or the ping's own `handled_at`).
"""
from __future__ import annotations

import json
import re
import statistics
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

HERE = Path(__file__).resolve().parent
SHARED = HERE.parent
ROOT = SHARED.parent
EVENTS = SHARED / "ledger" / "events.jsonl"
EQUITY_CFG = ROOT / "Equity Intelligence skill" / "config.json"
TZ = ZoneInfo("Asia/Kolkata")
OPEN_AFTER_H = 24          # a ping still open after this long counts as ignored
FAST_MIN = 15              # "handled fast" = within this many minutes


def parse(s) -> datetime | None:
    if not s:
        return None
    try:
        d = datetime.fromisoformat(str(s))
    except ValueError:
        return None
    return d if d.tzinfo else d.replace(tzinfo=TZ)


def load_events(path: Path = EVENTS) -> list[dict]:
    """Live lines only, oldest first."""
    out = []
    if not Path(path).exists():
        return out
    with open(path, encoding="utf-8") as f:
        for line in f:
            try:
                e = json.loads(line)
            except json.JSONDecodeError:
                continue
            if e.get("origin", "live") != "live" or not parse(e.get("ts")):
                continue
            out.append(e)
    out.sort(key=lambda e: parse(e["ts"]))
    return out


def is_ping(e: dict) -> bool:
    return bool(e.get("channels"))


def _owner_handles(x: dict) -> bool:
    if x.get("kind") in ("ack", "done"):
        return True
    return x.get("kind") == "replan" and any(w in (x.get("detail") or "").lower() for w in ("snoozed", "by you"))


def handled(ping: dict, by_ref: dict[str, list[dict]]) -> tuple[bool, datetime | None]:
    """(handled?, when). `when` is None when handled but the time is unknown."""
    if ping.get("outcome"):
        return True, parse(ping.get("handled_at"))
    if ping.get("agent") == "equity" and not ping.get("needs_decision"):
        return True, None        # design note: long-term investor; stock news is read, not acted on
    ref = ping.get("ref")
    if not ref:
        return False, None
    t0 = parse(ping["ts"])
    for x in by_ref.get(ref, []):
        tx = parse(x["ts"])
        if tx > t0 and _owner_handles(x):
            return True, tx
    return False, None


# ------------------------------------------------------------------ categories
def _known_symbols() -> set[str]:
    try:
        c = json.loads(EQUITY_CFG.read_text(encoding="utf-8"))
        return {s["symbol"].upper() for m in c["markets"].values() for s in m["stocks"]}
    except (OSError, ValueError, KeyError, TypeError):
        return set()


_SYMS: set[str] | None = None


def symbol(e: dict, known: set[str] | None = None) -> str:
    """The stock an Equity ping is about: an explicit field, else the title's or detail's first token
    ("NVDA · Negative", "NVDA: headline", detail "NVDA · US · ...")."""
    global _SYMS
    if known is None:
        if _SYMS is None:
            _SYMS = _known_symbols()
        known = _SYMS
    cands = [e.get("symbol") or ""]
    for s in (e.get("title") or "", e.get("detail") or ""):
        cands.append(re.split(r"\s+·\s+|:\s", s, maxsplit=1)[0].strip())
    for c in cands:
        c = c.upper()
        if c and (c in known or (not known and re.fullmatch(r"[A-Z&]{1,12}", c))):
            return c
    return ""


def category(e: dict) -> str:
    """agent + kind + tag/priority, in plain words, e.g. "equity stock alert", "placement deadline"."""
    a, k = e.get("agent") or "?", e.get("kind") or "ping"
    if e.get("category"):
        return f"{a} {e['category']}".lower()
    t, d = (e.get("title") or "").lower(), (e.get("detail") or "").lower()
    pr = e.get("priority")
    if a == "equity":
        if k == "digest" or d.startswith(("india brief", "us brief")) or t.startswith(("india close", "us close")):
            return "equity daily brief"
        if t.startswith("stock news"):
            return "equity stock roundup"
        return "equity stock alert" if pr == "high" else "equity stock news"
    if a == "placement":
        if "closes within" in t:
            return "placement deadline"
        if t.startswith("placement morning") or t.startswith("placement evening"):
            return "placement synopsis"
        if t.startswith("new"):
            return "placement new role"
        return "placement update"
    if a == "academic":
        if t.startswith("due"):
            return "academic deadline"
        if t.startswith("reminder"):
            return "academic class reminder"
        return "academic update"
    if a == "guardian":
        if k == "digest" or d.startswith(("morning plan", "evening wrap")):
            return "guardian digest"
        if d.startswith("up next"):
            return "guardian up-next nudge"
        if d.startswith("due ·") or d.startswith("due "):
            return "guardian reminder"
        if (e.get("ref") or "").startswith("mail:") or k == "mail":
            return "guardian mail alert"
        return "guardian reminder"
    if a == "orchestrator":
        return "orchestrator suggestions" if (e.get("ref") or "").startswith("learn:") else "orchestrator notice"
    return f"{a} {k}"


# ------------------------------------------------------------------ rows and aggregates
def rows(evs: list[dict], now: datetime | None = None, days: float | None = None) -> list[dict]:
    """One row per ping in the window, with handled / minutes / open-24h worked out."""
    now = now or datetime.now(TZ)
    since = now - timedelta(days=days) if days else None
    by_ref: dict[str, list[dict]] = {}
    for x in evs:
        if x.get("ref"):
            by_ref.setdefault(x["ref"], []).append(x)
    out = []
    for e in evs:
        if not is_ping(e):
            continue
        ts = parse(e["ts"])
        if ts > now or (since and ts < since):
            continue
        h, when = handled(e, by_ref)
        if when and when > now:
            h, when = False, None
        mins = round((when - ts).total_seconds() / 60, 1) if (h and when) else None
        age_h = (now - ts).total_seconds() / 3600
        out.append({"ts": ts, "agent": e.get("agent") or "?", "category": category(e),
                    "symbol": symbol(e) if e.get("agent") == "equity" else "",
                    "title": e.get("title") or "", "priority": e.get("priority") or "", "ref": e.get("ref") or "",
                    "handled": h, "minutes": mins, "open_24h": (not h) and age_h > OPEN_AFTER_H,
                    "settled": h or age_h > OPEN_AFTER_H, "ackable": bool(e.get("ref") or e.get("outcome"))})
    return out


def aggregate(rs: list[dict]) -> dict:
    n = len(rs)
    hd = [r for r in rs if r["handled"]]
    mins = [r["minutes"] for r in hd if r["minutes"] is not None]
    settled = [r for r in rs if r["settled"]]
    fast = [r for r in hd if r["minutes"] is not None and r["minutes"] <= FAST_MIN]
    first = min((r["ts"] for r in rs), default=None)
    last = max((r["ts"] for r in rs), default=None)
    return {"pings": n, "handled": len(hd), "share": round(len(hd) / n, 3) if n else None,
            "median_min": round(statistics.median(mins), 1) if mins else None,
            "open_24h": sum(1 for r in rs if r["open_24h"]), "no_ref": sum(1 for r in rs if not r["ackable"]),
            "settled": len(settled), "settled_handled": sum(1 for r in settled if r["handled"]),
            "fast": len(fast), "high": sum(1 for r in rs if r["priority"] == "high"),
            "low": sum(1 for r in rs if r["priority"] == "low"),
            "first": first.isoformat(timespec="minutes") if first else None,
            "last": last.isoformat(timespec="minutes") if last else None,
            "span_days": round((last - first).total_seconds() / 86400, 2) if first else 0.0}


def group(rs: list[dict], key) -> dict[str, dict]:
    g: dict[str, list] = {}
    for r in rs:
        k = key(r)
        if k:
            g.setdefault(k, []).append(r)
    return {k: aggregate(v) for k, v in sorted(g.items())}


def compute(evs: list[dict] | None = None, now: datetime | None = None, days: float | None = None) -> dict:
    now = now or datetime.now(TZ)
    evs = load_events() if evs is None else evs
    rs = rows(evs, now, days)
    return {"now": now.isoformat(timespec="minutes"), "days": days,
            "data_from": evs[0]["ts"][:16] if evs else None, "rows": rs, "total": aggregate(rs),
            "by_agent": group(rs, lambda r: r["agent"]), "by_category": group(rs, lambda r: r["category"]),
            "by_symbol": group([r for r in rs if r["category"] == "equity stock alert"], lambda r: r["symbol"])}


# ------------------------------------------------------------------ printing
def _pct(x) -> str:
    return "-" if x is None else f"{round(x * 100)}%"


def _num(x) -> str:
    return "-" if x is None else (f"{x:g}")


def table(title: str, groups: dict[str, dict]) -> list[str]:
    w = max([len(title)] + [len(k) for k in groups]) + 2
    out = [f"{title:<{w}}{'pings':>6}{'handled':>9}{'share':>7}{'median min':>12}{'open >24h':>11}{'no ref':>8}"]
    for k, a in groups.items():
        out.append(f"{k:<{w}}{a['pings']:>6}{a['handled']:>9}{_pct(a['share']):>7}{_num(a['median_min']):>12}"
                   f"{a['open_24h']:>11}{a['no_ref']:>8}")
    return out


def report(st: dict) -> str:
    t = st["total"]
    span = f"last {st['days']:g} days" if st["days"] else "all live data"
    lines = [f"Pings the owner handled ({span}, live ledger since {st['data_from'] or '-'}, now {st['now']})", ""]
    if not t["pings"]:
        return "\n".join(lines + ["No pings in this window yet."])
    lines += table("Agent", st["by_agent"]) + [""] + table("Category", st["by_category"])
    if st["by_symbol"]:
        lines += [""] + table("Stock alerts", st["by_symbol"])
    lines += ["", f"Total: {t['pings']} pings, {t['handled']} handled ({_pct(t['share'])}), "
                  f"median {_num(t['median_min'])} min to handle, {t['open_24h']} open > 24 h.",
              f"'no ref' = pings with no ref and no outcome: nothing can mark them handled, so they"
              f" are left out of suggestions ({t['no_ref']} of {t['pings']})."]
    return "\n".join(lines)
