"""Finds focus slots for open tasks between his meetings and classes. Deterministic and stable: a booked block
stays where it is while it is still free and inside its window, so the calendar doesn't reshuffle through the day.
design note: blocks only in the evening ([calendar] earliest-latest), at most max_per_task_per_day per task."""
from __future__ import annotations

from datetime import datetime, timedelta

from .config import hhmm, ranges

PRI = {"P1": 0, "P2": 1, "P3": 2}


def _ceil(dt: datetime, snap: int) -> datetime:
    dt = dt.replace(second=0, microsecond=0)
    extra = (-dt.minute) % snap
    return dt + timedelta(minutes=extra)


def _overlaps(a0, a1, b0, b1) -> bool:
    return a0 < b1 and b0 < a1


def free_windows(now: datetime, busy: list[tuple[datetime, datetime]], cfg: dict,
                 day_start: str | None = None, day_end: str | None = None) -> list[list[datetime]]:
    """Free time between day_start and day_end (default [hours] day_start / day_end) on each day of the horizon,
    minus busy spans (with the buffer) and the daily breaks. The evening rule passes [calendar] earliest / latest."""
    h = cfg["hours"]
    d0, d1, buf = hhmm(day_start or h["day_start"]), hhmm(day_end or h["day_end"]), timedelta(minutes=h["buffer"])
    blocked = [(a - buf, b + buf) for a, b in busy]
    for i in range(h["horizon_days"]):
        day = (now + timedelta(days=i)).date()
        for a, b in ranges(h["breaks"]):
            blocked.append((datetime.combine(day, a, now.tzinfo), datetime.combine(day, b, now.tzinfo)))
    blocked.sort()
    out = []
    for i in range(h["horizon_days"]):
        day = (now + timedelta(days=i)).date()
        start = max(datetime.combine(day, d0, now.tzinfo), _ceil(now + timedelta(minutes=5), h["snap"]))
        end = datetime.combine(day, d1, now.tzinfo)
        if d1 <= d0:                                  # latest = "00:00": up to midnight
            end += timedelta(days=1)
        cur = start
        for a, b in blocked:
            if b <= cur or a >= end:
                continue
            if a > cur:
                out.append([cur, a])
            cur = max(cur, _ceil(b, h["snap"]))
        if cur < end:
            out.append([cur, end])
    return [w for w in out if (w[1] - w[0]).total_seconds() >= h["min_block"] * 60]


def evening(cfg: dict) -> tuple[str, str]:
    """The owner's booking window (2026-11-23: "Just book times for me in the evening, post like 6 p.m."):
    [calendar] earliest / latest, default 18:00-23:00."""
    c = cfg.get("calendar") or {}
    return str(c.get("earliest") or "18:00"), str(c.get("latest") or "23:00")


def window_kind(t: dict, now: datetime, cfg: dict) -> str:
    """"evening" for every block, except a task he tapped "Book time" on (or another agent asked for) that is due
    today BEFORE the evening starts: then "before_due" (the earliest free slot before the due time, outside
    classes, from [hours] day_start up to the deadline)."""
    if t.get("book") or t.get("source") == "agent":
        dl = deadline(t, now, cfg)
        ev0 = datetime.combine(now.date(), hhmm(evening(cfg)[0]), now.tzinfo)
        if dl and now < dl <= ev0:
            return "before_due"
    return "evening"


def fits_window(s: datetime, e: datetime, kind: str, dl, cfg: dict) -> bool:
    """Is an existing block still where the rules want it? (else it is moved once)"""
    if kind == "before_due":
        return not dl or e <= dl
    a, b = evening(cfg)
    lo = datetime.combine(s.date(), hhmm(a), s.tzinfo)
    hi = datetime.combine(s.date(), hhmm(b), s.tzinfo)
    if hi <= lo:
        hi += timedelta(days=1)
    return lo <= s and e <= hi


def deadline(t: dict, now: datetime, cfg: dict) -> datetime | None:
    """A timed due ('...T15:00+05:30') is that moment; a date-only due is the end of the day."""
    due = t.get("due")
    if not due:
        return None
    if len(due) > 10:
        d = datetime.fromisoformat(due)
        return d if d.tzinfo else d.replace(tzinfo=now.tzinfo)
    return datetime.combine(datetime.fromisoformat(due[:10]).date(), hhmm(cfg["hours"]["day_end"]), now.tzinfo)


def order_key(t: dict, now: datetime, cfg: dict):
    """Overdue, then due today (earliest deadline first), then P1, then due tomorrow, then P2."""
    today, tomorrow = now.date().isoformat(), (now + timedelta(days=1)).date().isoformat()
    due = t.get("due") or "9999-12-31"
    p = t.get("priority") or "P2"
    rank = (0 if due[:10] < today else 1 if due[:10] == today else 2 if p == "P1"
            else 3 if due[:10] == tomorrow else 4 if p == "P2" else 5)
    dl = deadline(t, now, cfg)
    return (rank, dl.isoformat() if dl else "9999", PRI.get(p, 1), t.get("created") or "")


def is_backlog(t: dict, now: datetime, cfg: dict) -> bool:
    """Undated, or due well beyond the planning horizon: drip-fed, a few a day, so a long
    to-do list never floods the calendar (2026-11-19: 18 undated tasks in the owner's list)."""
    if t.get("source") == "agent":
        return False
    due = t.get("due")
    if not due:
        return True
    far = (now + timedelta(days=cfg["hours"]["horizon_days"] + 7)).date().isoformat()
    return due[:10] > far


def mode(cfg: dict) -> str:
    return str((cfg.get("calendar") or {}).get("mode") or "urgent+tap")


def qualifies(t: dict, now: datetime, cfg: dict) -> bool:
    """May the Guardian put this task in the calendar? (design note, a design rule: "Urgent + when I tap")
    Other agents' block requests always; never a task he said not to book or hid; in mode "urgent+tap"
    only P1 tasks due within urgent_hours (overdue ones count: they're the most urgent) and tasks he
    tapped "Book time" on. Undated and far tasks are never drip-booked. Mode "all" = the old behaviour."""
    if t.get("source") == "agent":
        return True
    if t.get("nobook") or t.get("hidden"):
        return False
    if mode(cfg) == "all" or t.get("book"):
        return True
    if (t.get("priority") or "P2") != "P1":
        return False
    dl = deadline(t, now, cfg)
    hours = float((cfg.get("calendar") or {}).get("urgent_hours", 48))
    return dl is not None and dl <= now + timedelta(hours=hours)


def plan(now: datetime, tasks: list[dict], busy: list[tuple[datetime, datetime]], cfg: dict,
         full_days: dict | None = None) -> dict[str, tuple]:
    """tasks: open tasks (dicts with id, priority, due, est_min, slot_start, slot_end, snoozed_until, book, source).
    Returns {task_id: (start, end, risk) or None}; risk is "" (fits before its deadline), "tight" (shortened to
    finish by the deadline) or "late" (no room before it).

    design note ("It has just the entire day kept booking times for me... Just book times for me in the
    evening, post like 6 p.m.... do it once a day max... outside of the classes"):
    - blocks go in the evening window ([calendar] earliest-latest, 18:00-23:00), never over a busy span (Google
      Calendar events, his Outlook classes, other agents' busy spans); only a tapped / agent task due today before
      the evening gets the earliest free slot before its due time (window_kind "before_due");
    - a booked block STAYS PUT while it is free and inside its window (no reshuffling through the day);
    - full_days {task_id: {date, ...}}: days on which that task already used its max_per_task_per_day bookings
      (the engine counts them); a new block never lands on one, so a missed block gets one new block on a later
      evening at most."""
    h = cfg["hours"]
    full_days = full_days or {}
    tasks = [t for t in tasks if qualifies(t, now, cfg)]   # calendar mode: the rest get no block
    result: dict[str, tuple | None] = {}
    taken: list[tuple[datetime, datetime]] = []
    # 1) blocks stay put: one that is running, or a future one that is still free and inside its window
    for t in tasks:
        if not t.get("slot_start") or not t.get("slot_end"):
            continue
        s, e = datetime.fromisoformat(t["slot_start"]), datetime.fromisoformat(t["slot_end"])
        if e <= now:
            continue
        running = s <= now
        if not running:
            if any(_overlaps(s, e, a, b) for a, b in busy + taken):
                continue                                      # a class / event now sits there: moved once
            if t.get("snoozed_until") and datetime.fromisoformat(t["snoozed_until"]) > s:
                continue
            if not fits_window(s, e, window_kind(t, now, cfg), deadline(t, now, cfg), cfg):
                continue                                      # e.g. a daytime block from before the evening rule
        result[t["id"]] = (s, e, t.get("risk") or "")
        taken.append((s, e))

    # 2) place the rest, most urgent first, inside its window: the earliest slot that ends by the deadline;
    #    else a shortened block that still ends by it; else the earliest slot at all (after the deadline)
    snap, mn = h["snap"], timedelta(minutes=h["min_block"])
    per_day = int(h.get("backlog_per_day", 2))               # mode "all": undated / far tasks, 2 a day
    backlog_on: dict = {}
    for t in tasks:
        if t["id"] in result and is_backlog(t, now, cfg):
            d = result[t["id"]][0].date()
            backlog_on[d] = backlog_on.get(d, 0) + 1
    ev0, ev1 = evening(cfg)
    for t in sorted((t for t in tasks if t["id"] not in result), key=lambda t: order_key(t, now, cfg)):
        if t.get("source") == "agent":                        # another agent asked for exactly this long
            need = timedelta(minutes=max(10, min(180, int(t.get("est_min") or 15))))
        else:
            need = timedelta(minutes=max(h["min_block"], min(h["max_block"], int(t.get("est_min") or 30))))
        nb = _ceil(datetime.fromisoformat(t["snoozed_until"]) if t.get("snoozed_until") else now, snap)
        dl = deadline(t, now, cfg)
        if dl and dl <= now:                                  # already overdue: just as soon as possible
            dl = None
        kind = window_kind(t, now, cfg)
        evening_w = free_windows(now, busy + taken, cfg, ev0, ev1)
        if kind == "before_due":
            windows = [[w[0], min(w[1], dl)] for w in free_windows(now, busy + taken, cfg) if w[0] < dl]
        else:
            windows = evening_w
        backlog = is_backlog(t, now, cfg)
        full = set(full_days.get(t["id"]) or ())
        if backlog:
            full |= {d for d, n in backlog_on.items() if n >= per_day}
        pick = None
        for w in windows:                                     # a) full length, done by the deadline
            s = max(w[0], nb)
            if s.date() in full:
                continue
            if w[1] - s >= need and (not dl or s + need <= dl):
                pick = (s, s + need, "")
                break
        if not pick and dl:                                   # b) shorter, still done by the deadline
            for w in windows:
                s = max(w[0], nb)
                if s.date() in full:
                    continue
                e = min(w[1], dl, s + need)                   # never longer than the task needs
                if e - s >= max(mn, need / 2):
                    pick = (s, e, "tight")
                    break
        if not pick:                                          # c) the earliest evening slot at all
            for w in evening_w:
                s = max(w[0], nb)
                if s.date() in full:
                    continue
                if w[1] - s >= need:
                    pick = (s, s + need, "late" if dl and s + need > dl else "")
                    break
        if pick:
            s, e, risk = pick
            result[t["id"]] = (s, e, risk)
            taken.append((s, e))
            if backlog:
                backlog_on[s.date()] = backlog_on.get(s.date(), 0) + 1
        else:
            result[t["id"]] = None
    return result
