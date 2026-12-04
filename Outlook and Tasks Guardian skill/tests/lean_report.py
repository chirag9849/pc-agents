"""The lean mail prompt's shadow week: numbers only, from data/lean_shadow.jsonl.

Run from the Guardian folder:  python3 tests/lean_report.py [days]      (default: every line in the file)

"Hit" = the task Claude named for a mail was inside the short list. The decision rule to move to "on":
read the hit share and the saving, then set [claude] lean_prompt = "on" in config.toml and restart the Guardian."""
from __future__ import annotations

import json
import sys
from datetime import datetime, timedelta
from pathlib import Path

PATH = Path(__file__).resolve().parents[1] / "data" / "lean_shadow.jsonl"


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
