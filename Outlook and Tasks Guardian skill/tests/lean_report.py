"""The lean mail prompt's shadow week: numbers only, from data/lean_shadow.jsonl.

Run from the Guardian folder:  python3 tests/lean_report.py [days]      (default: every line in the file)

"Hit" = the task Claude named for a mail was inside the short list. The last line is the verdict (`verdict`,
2026-12-04, for the 11 Dec week check): "switch on" only with at least MIN_DAYS days and MIN_MAILS mails on file,
at least MIN_NAMED mails that named an open task, a hit share of at least MIN_HIT and a saving of at least
MIN_SAVED of the message. Then set [claude] lean_prompt = "on" in config.toml and restart the Guardian; "shadow"
puts it back. A miss is not lost work: the Guardian's own duplicate check on the new task's title still runs."""
from __future__ import annotations

import json
import sys
from datetime import datetime, timedelta
from pathlib import Path

PATH = Path(__file__).resolve().parents[1] / "data" / "lean_shadow.jsonl"
MIN_DAYS, MIN_MAILS, MIN_NAMED = 6, 40, 8         # a week of real mail, about 20 judged a day (lean_measure.py)
MIN_HIT, MIN_SAVED = 0.85, 0.30                   # the invented set held 28 of 31 (90%) and cut 71 to 81%


def verdict(rows: list[dict]) -> tuple[str, str]:
    """("switch on" | "keep shadow" | "too early", the reason in one line). Numbers only."""
    if not rows:
        return "too early", "no mail recorded yet"
    try:
        first = datetime.fromisoformat(rows[0]["at"][:19])
        last = datetime.fromisoformat(rows[-1]["at"][:19])
        days = (last - first).days + 1
    except (KeyError, ValueError):
        days = 0
    named = [r for r in rows if r.get("named_in_short") is not None]
    if days < MIN_DAYS or len(rows) < MIN_MAILS or len(named) < MIN_NAMED:
        return "too early", (f"{days} days, {len(rows)} mails, {len(named)} named a task "
                             f"(needs {MIN_DAYS}, {MIN_MAILS}, {MIN_NAMED})")
    hit = sum(1 for r in named if r["named_in_short"]) / len(named)
    total = sum(r.get("msg_chars", 0) for r in rows)
    saved = sum(r.get("saved_chars", 0) for r in rows) / total if total else 0.0
    if hit < MIN_HIT:
        return "keep shadow", f"the short list held the named task for {100 * hit:.0f}% (needs {100 * MIN_HIT:.0f}%)"
    if saved < MIN_SAVED:
        return "keep shadow", f"it saves {100 * saved:.0f}% of the message (needs {100 * MIN_SAVED:.0f}%)"
    return "switch on", (f"held the named task for {100 * hit:.0f}%, saves {100 * saved:.0f}% of the message; "
                         f'set [claude] lean_prompt = "on" and restart the Guardian')


def report(rows: list[dict]) -> str:
    if not rows:
        return "Lean mail shadow: no mail recorded yet."
    named = [r for r in rows if r.get("named_in_short") is not None]
    hit = sum(1 for r in named if r["named_in_short"])
    saved = sum(r["saved_chars"] for r in rows)
    total = sum(r["msg_chars"] for r in rows)
    out = [f"Lean mail shadow: {len(rows)} mails judged by Claude, {rows[0]['at'][:10]} to {rows[-1]['at'][:10]}",
           f"  mails where Claude named an open task: {len(named)}"]
    if named:
        out.append(f"  named task inside the short list: {hit} of {len(named)} ({100 * hit / len(named):.0f}%)")
    out.append(f"  open tasks per mail: {sum(r['full'] for r in rows) / len(rows):.1f} full, "
               f"{sum(r['short'] for r in rows) / len(rows):.1f} in the short list")
    out.append(f"  paid input saved by the short list: {100 * saved / total:.0f}% of the message "
               f"({saved // len(rows)} characters per mail on average)" if total else "  no message sizes recorded")
    if named:
        out.append(f"  misses (task named but not in the short list): {len(named) - hit}")
    v, why = verdict(rows)
    out.append(f"Verdict: {v}: {why}")
    return "\n".join(out)


def load(path: Path = PATH, days: int | None = None) -> list[dict]:
    rows = []
    try:
        for line in open(path, encoding="utf-8"):
            try:
                rows.append(json.loads(line))
            except ValueError:
                continue
    except OSError:
        pass
    if days:
        cut = (datetime.now() - timedelta(days=days)).isoformat()
        rows = [r for r in rows if r.get("at", "") >= cut]
    return rows


if __name__ == "__main__":
    print(report(load(days=int(sys.argv[1]) if len(sys.argv) > 1 else None)))
