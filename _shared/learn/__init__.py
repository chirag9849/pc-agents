"""learn: the system learns which pings the owner acts on and which he ignores, and proposes
setting changes he approves (a design rule; IDEAS.md 2.3). Nothing changes silently.

    python -m learn stats [--days N]       (run from _shared)
    python -m learn propose
    python -m learn approve <id> | reject <id>
    python -m learn list
    python -m learn weekly                 (Task Scheduler "Sub-Agents - Learning", Fri 18:00)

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
