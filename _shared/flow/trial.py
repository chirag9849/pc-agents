"""The flow watchdog's two-week trial: numbers and marking. Counts and rule names only, never any text.

    python _shared/flow/trial.py              the trial's numbers
    python _shared/flow/trial.py list         every warning with its id, rule, time and mark
    python _shared/flow/trial.py mark ID real|false [note words]
                                              say whether a warning was a real failure or a false alarm

A warning with no mark counts as "probably real" if the flow stayed abnormal for an hour or more before it
recovered, "probably noise" if it recovered sooner, and "still open" until it closes. Your mark always wins."""
from __future__ import annotations

import sys
from collections import Counter
from datetime import datetime
from pathlib import Path
from statistics import median

sys.path.insert(0, str(Path(__file__).resolve().parent))
import flow  # noqa: E402

SHORT_H = 1.0


def warnings(rows: list[dict]) -> list[dict]:
    """One dict per opened warning: id, key, at, pinged, active_h (None = still open), mark (real|false|None)."""
    by: dict[str, dict] = {}
    for r in rows:
        ev, i = r.get("ev"), r.get("id")
        if ev == "open" and i:
            by[i] = {"id": i, "key": r.get("key", ""), "agent": r.get("agent", ""), "at": r.get("at", ""),
                     "pinged": bool(r.get("pinged")), "active_h": None, "closed": False, "mark": None, "note": ""}
        elif ev == "close" and i in by:
            by[i]["closed"], by[i]["active_h"] = True, r.get("active_h")
        elif ev == "mark" and i in by and r.get("label") in ("real", "false"):
            by[i]["mark"], by[i]["note"] = r["label"], r.get("note", "")
    return sorted(by.values(), key=lambda w: w["at"])


def verdict(w: dict) -> str:
    if w["mark"]:
        return w["mark"]
    if not w["closed"]:
        return "open"
    return "noise?" if (w["active_h"] or 0) < SHORT_H else "real?"


def report(rows: list[dict], flow_rows: list[dict] | None = None, now: datetime | None = None) -> str:
    ws = warnings(rows)
    ts = [r["t"] for r in flow_rows] if flow_rows else []
    days = ((now or datetime.now(flow.TZ)) - min(ts)).total_seconds() / 86400 if ts else 0.0
    out = [f"Flow watchdog trial: {days:.1f} days of counts, {len(ws)} warnings"]
    if days >= 1:
        out.append(f"  per 30 days: {len(ws) * 30 / days:.1f} warnings, {sum(w['pinged'] for w in ws) * 30 / days:.1f} pings")
    out.append(f"  pings sent: {sum(w['pinged'] for w in ws)}; repeats kept quiet (same cause, same day): "
               f"{sum(not w['pinged'] for w in ws)}")
    v = Counter(verdict(w) for w in ws)
    out.append(f"  marked by you: {v['real']} real, {v['false']} false alarm")
    out.append(f"  not marked: {v['real?']} probably real (lasted an hour or more), {v['noise?']} probably noise "
               f"(recovered sooner), {v['open']} still open")
    marked = v["real"] + v["false"]
    if marked:
        out.append(f"  false share of the marked ones: {100 * v['false'] / marked:.0f}%")
    act = [w["active_h"] for w in ws if w["active_h"] is not None]
    if act:
        out.append(f"  median time abnormal before recovery: {median(act):.1f} hours")
    for key, n in sorted(Counter(w["key"] for w in ws).items()):
        c = Counter(verdict(w) for w in ws if w["key"] == key)
        out.append(f"  {key}: {n} (real {c['real']}, false {c['false']}, probably real {c['real?']}, "
                   f"probably noise {c['noise?']}, open {c['open']})")
    unmarked = sum(1 for w in ws if not w["mark"])
    if unmarked:
        out.append(f"  {unmarked} warnings have no mark yet: `trial.py list`, then `trial.py mark ID real|false`")
    return "\n".join(out)


def main(argv: list[str]) -> int:
    rows = flow.alarm_rows()
    if argv[:1] == ["list"]:
        for w in warnings(rows):
            print(f"{w['id']}  {w['at'][:16]}  {w['key']}  {verdict(w)}" + ("" if w["pinged"] else "  (no ping)"))
        return 0
    if argv[:1] == ["mark"]:
        if len(argv) < 3 or argv[2] not in ("real", "false") or argv[1] not in {w["id"] for w in warnings(rows)}:
            print("usage: trial.py mark ID real|false [note]   (ids: trial.py list)")
            return 2
        flow.alarm_event("mark", id=argv[1], label=argv[2], note=" ".join(argv[3:])[:120])
        print(f"marked {argv[1]} as {argv[2]}")
        return 0
    print(report(rows, flow.rows()))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
