"""learn: the system learns which pings the owner acts on and which he ignores, and proposes
setting changes he approves (a design rule; IDEAS.md 2.3). Nothing changes silently.

    python -m learn stats [--days N]       (run from _shared)
    python -m learn propose
    python -m learn approve <id> | reject <id>
    python -m learn list
    python -m learn weekly                 (Task Scheduler "Sub-Agents - Learning", Fri 18:00)
    python -m learn rank                   (read-only: what the learned ranking would move, and why)
    python -m learn.measure                (the ranking scored on a made-up history, learn/madeup.py)

learn/rank.py (2026-12-03; ON by default since 2026-12-04 after his yes, off with [learn] rank = false in
Orchestrator/config.toml): orders the homepage's "needs you" list and Important mail box by how he treated
earlier items like each one, with one plain line per moved item; deadline, money, safety, urgent, P1 and
system items never move.

For the orchestrator homepage:

    import sys; sys.path.insert(0, r"<path to Sub-Agents>/_shared")
    import learn; learn.summary()  -> {"pending": [...], "stats_by_agent": {...}, ...}
"""
from __future__ import annotations

from datetime import datetime


def summary(days: float = 7, now: datetime | None = None) -> dict:
    """Read-only: pending proposals and per-agent ping stats for the last `days` days."""
    from . import propose as P
    from . import stats as S
    st = S.compute(None, now, days)
    pend = [{k: p.get(k) for k in ("id", "created", "agent", "category", "symbol", "rule", "title", "why",
                                   "evidence", "change", "needs_code")}
            for p in P.load()["proposals"] if p.get("status") == "pending"]
    return {"pending": pend, "pending_count": len(pend), "days": days, "now": st["now"],
            "stats_by_agent": {a: {k: v[k] for k in ("pings", "handled", "share", "median_min", "open_24h", "no_ref")}
                               for a, v in st["by_agent"].items()},
            "total": {k: st["total"][k] for k in ("pings", "handled", "share", "median_min", "open_24h", "no_ref")}}
