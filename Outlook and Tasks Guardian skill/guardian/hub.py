"""The Guardian as the hub for the other sub-agents (_shared/CONTRACTS.md §2): they ask it
to book calendar time, to notify the owner, and tell it when the owner is busy (classes).
One calendar writer and one notifier means no double-booking and one set of quiet hours.

Agent tasks live in the same register as everything else: source "agent", source_id = the
caller's key, `agent` = the caller's ledger id, est_min = the exact minutes asked for,
due = book_by, snoozed_until = not_before."""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta

from . import notify, planner
from .gtasks import refused

AGENT_NAMES = {"placement": "Placement Intelligence", "academic": "Academic Command Center"}


def _dt(s):
    return datetime.fromisoformat(s) if s else None


def block(g, p: dict) -> dict:
    """Book (or update) time for another agent. Idempotent on `key`."""
    key, agent = str(p.get("key") or ""), str(p.get("agent") or "")
    if not key or not agent or not p.get("title"):
        return {"ok": False, "error": "agent, key and title are required"}
    minutes = max(10, min(180, int(p.get("minutes") or 15)))
    with g.lock:
        now = g.now_fn()
        prev = g.store.tasks("source='agent' AND source_id=?", (key,))
        fields = dict(title=str(p["title"])[:120], est_min=minutes, priority=p.get("priority") or "P2",
                      due=p.get("book_by"), why=str(p.get("why") or "")[:300], link=p.get("link") or "",
                      agent=agent, snoozed_until=p.get("not_before"))
        if prev and prev[0]["status"] == "done":
            fields["status"] = "open"                 # re-opened by the agent
        row, created = g.store.upsert_task(now, "agent", key, **fields)
        if created:
            g.store.log(now, "task", f"{AGENT_NAMES.get(agent, agent)} asked for {minutes} min: {row['title'][:60]}")
        try:
            g.replan(now)
        except Exception as e:                      # calendar trouble: keep the request, report it
            g.errors.setdefault("calendar", str(e)[:200])
        row = g.store.task(row["id"])
        g.version += 1
    slot = {"start": row["slot_start"], "end": row["slot_end"]} if row["slot_start"] else None
    return {"ok": True, "task_id": row["id"], "slot": slot, "calendar": g.cal_name(), "risk": row["risk"] or "",
            "note": None if slot and not row["risk"] else (g.errors.get("calendar") or
                    ("Booked after book_by: no free time before it" if slot else "No free time found"))}


def finish(g, key: str, cancel: bool = False) -> dict:
    with g.lock:
        now = g.now_fn()
        rows = g.store.tasks("source='agent' AND source_id=?", (key,))
        if not rows:
            return {"ok": False, "error": "unknown key"}
        t = rows[0]
        if t["status"] != "done":
            g._finish(t, now, "Cancelled by " + AGENT_NAMES.get(t["agent"], t["agent"] or "agent") if cancel
                      else "Done", quiet=cancel)
        g.version += 1
    return {"ok": True}


def agent_notify(g, p: dict) -> dict:
    """Pop-up + phone for another agent. Held during quiet hours unless urgent and its
    deadline is under 12 h away; held ones go out when quiet hours end."""
    agent, key = str(p.get("agent") or ""), str(p.get("key") or "")
    if not agent or not key or not p.get("title"):
        return {"ok": False, "error": "agent, key and title are required"}
    n = {"tag": str(p.get("tag") or AGENT_NAMES.get(agent, agent))[:40], "title": str(p["title"])[:120],
         "body": str(p.get("body") or "")[:300], "actions": ["Open"] if p.get("link") else [],
         "link": p.get("link") or "", "urgent": bool(p.get("urgent")), "agent": agent,
         "priority": p.get("priority") if p.get("priority") in ("low", "high") else None,
         # every ping carries a ref so a phone tap can ack it (ACK CONTRACT, ledger.py); the
         # ledger ping line and the button tokens both use this one
         "ref": str(p.get("ref") or f"agent:{agent}:{key}")[:120],
         "kind": "digest" if p.get("kind") == "digest" else "ping",
         "ask": "decode" if p.get("ask") == "decode" else None,     # a design rule: Decode / Skip buttons
         "due_at": p.get("due_at") or None,          # caught up after the PC was off: log at its real time
         "deliver": p.get("deliver") if p.get("deliver") in ("phone", "pc", "both") else "both"}
    # Only the small notify lock: a ping never waits for a cycle (which held `g.lock` for minutes). The decision
    # (duplicate, mute, snooze, quiet hours) is a few store reads; the pop-up, ntfy and ledger line are sent by
    # the outbox thread, so this returns at once with queued: true.
    with g.notify_lock:
        now = g.now_fn()
        full_key = f"agent:{agent}:{key}"
        if g.store.was_sent(full_key):
            return {"ok": True, "sent": False, "reason": "duplicate"}
        state, until = g.silenced(n["ref"], full_key, now)   # the owner's mutes / snoozes
        if state:                                     # _notify logs a muted one / keeps a snoozed one
            g._notify(now, full_key, n, force=True)
            return {"ok": True, "sent": False, "reason": "muted by the owner" if state == "muted"
                    else f"snoozed by the owner until {until}"}
        dl = _dt(p.get("deadline"))
        soon = bool(n["urgent"] and dl and dl - now < timedelta(hours=12))
        if notify.quiet(now, g.cfg) and not soon:
            held = g.store.get("held_notices", [])
            if full_key not in [h["key"] for h in held]:
                held.append({"key": full_key, "n": n})
                g.store.put("held_notices", held[-50:])
            return {"ok": True, "sent": False, "reason": "quiet hours: held until morning"}
        g._notify(now, full_key, n, force=True)
    return {"ok": True, "sent": True, "queued": g.sender is not None}


def flush_held(g, now):
    with g.notify_lock:
        held = g.store.get("held_notices", [])
        if not held or notify.quiet(now, g.cfg):
            return
        g.store.put("held_notices", [])
        by: dict[str, list] = {}
        for h in held:
            if g.silenced(h["n"].get("ref") or h["key"], h["key"], now)[0]:   # muted / snoozed since
                g._notify(now, h["key"], h["n"], force=True)
                continue
            if h["n"].get("ask"):                  # a design rule: a Decode / Skip question keeps its own buttons
                g._notify(now, h["key"], h["n"], force=True)
                continue
            by.setdefault(h["n"].get("agent") or "", []).append(h)
        for agent, hs in by.items():
            if len(hs) <= 2:
                for h in hs:
                    g._notify(now, h["key"], h["n"], force=True)
                continue
            # several held overnight: one notification, two lines, instead of a burst
            for h in hs:
                g.store.mark_sent(h["key"], now)
            # the urgent ones are named first, then the newest (an interview mail was hidden behind two later ones)
            top = sorted(reversed(hs), key=lambda h: not h["n"].get("urgent"))
            first, urgent = top[0]["n"], bool(top[0]["n"].get("urgent"))
            lines = [(h["n"].get("title") or "")[:70] for h in top[:4 if urgent else 2]]
            key = f"held:{agent}:{now:%Y%m%d%H%M}"
            title = f"{AGENT_NAMES.get(agent, agent)}: {len(hs)} updates overnight"
            private = any(h["n"].get("private") for h in hs)     # mail: subjects go to his devices only
            g._notify(now, key, dict(
                first, title=title, body="\n".join(lines), urgent=urgent, ref=key, priority=first.get("priority"),
                ask=None, private=private, public_title=f"{len(hs)} updates overnight" if private else None), force=True)


def busy(g, p: dict) -> dict:
    """Replace one agent's busy spans (e.g. the academic timetable)."""
    agent = str(p.get("agent") or "")
    spans = []
    for s in p.get("spans") or []:
        try:
            a, b = _dt(s["start"]), _dt(s["end"])
        except (KeyError, ValueError, TypeError):
            continue
        if a and b and b > a:
            spans.append({"start": a.isoformat(), "end": b.isoformat(), "title": str(s.get("title") or "busy")[:80]})
    allb = g.store.get("agent_busy", {})
    allb[agent] = spans[:300]
    g.store.put("agent_busy", allb)
    with g.lock:                                  # take effect now, not at the next cycle
        g.busy_cache = [e for e in g.busy_cache if not e.get("from_agent")] + busy_spans(g)
    return {"ok": True, "spans": len(spans)}


def busy_spans(g) -> list[dict]:
    """Busy entries from other agents in the same shape as calendar busy rows."""
    out = []
    for agent, spans in (g.store.get("agent_busy", {}) or {}).items():
        for s in spans:
            out.append({"id": f"{agent}:{s['start']}", "title": s["title"], "start": _dt(s["start"]),
                        "end": _dt(s["end"]), "show_as": "busy", "all_day": False, "guardian": False,
                        "link": "", "from_agent": agent})
    return out


def new_task(g, p: dict) -> dict:
    """Add a task (from Jarvis by voice, or any local caller): into Google Tasks (default list)
    when linked, and the register; then plan it. due: YYYY-MM-DD or ISO date-time (IST)."""
    title = str(p.get("title") or "").strip()
    if not title:
        return {"ok": False, "error": "title is required"}
    due = p.get("due") or None
    if due:
        try:
            datetime.fromisoformat(due)
        except ValueError:
            return {"ok": False, "error": "due must be YYYY-MM-DD or an ISO date-time"}
    notes = str(p.get("notes") or "").strip()
    via = str(p.get("via") or "api")
    pri = p.get("priority") if p.get("priority") in ("P1", "P2", "P3") else None
    minutes = int(p["minutes"]) if str(p.get("minutes") or "").isdigit() else None
    with g.lock:
        now = g.now_fn()
        google, why, into = False, "", None
        if g._on(g.gtasks):
            # his own asks (by voice via Jarvis, or from his page: via "site") go to his list, or the list he chose
            # (p["list_id"], 2026-12-13); tasks an agent decided on go to "From my agents". p["parent"] = the Google
            # id of a task in that list: the new task becomes its subtask.
            parent = str(p.get("parent") or "") or None
            want = str(p.get("list_id") or "") or None
            own = via in ("jarvis", "site")
            kw = {"parent": parent} if parent else {}
            into = want or (None if own else g._agent_list())
            fields = dict(title=title, notes=notes, due=due)
            if parent:
                fields["parent"] = parent
            try:
                lid, gid = g.gtasks.add(title, notes=notes, due=due, list_id=into, **kw)
                fields.update(list_id=lid, link="https://tasks.google.com/")
                source, sid, google = "gtasks", gid, True
            except Exception as e:  # noqa: BLE001
                if refused(e):
                    return {"ok": False, "error": f"Google Tasks didn't take it: {str(e)[:160]}"}
                # no answer: Google may or may not have it. Kept here and sent (or found) by the next cycles, never
                # lost and never added twice (2026-12-22)
                why, source, sid = str(e)[:200], "manual", "m-" + uuid.uuid4().hex[:10]
                fields["list_id"] = into
        else:
            fields = dict(title=title, notes=notes, due=due)
            source, sid = "manual", "m-" + uuid.uuid4().hex[:10]
            if g.store.get("gtasks_ok_at"):           # it worked before: only offline or signed out for now
                why, into, parent = "Google Tasks isn't signed in", str(p.get("list_id") or "") or None, None
        if minutes:
            fields["est_min"] = max(5, min(240, minutes))
        if pri:
            fields["priority"] = pri
        row, _ = g.store.upsert_task(now, source, sid, **fields)
        if why:
            g.queue_add(row, now, into, parent, why)
        if due:                                       # he asked for this task on a day / at a time
            req = g.store.get("requested_reminders", {}) or {}
            req[str(row["id"])] = due
            g.store.put("requested_reminders", req)
        who = "by voice via Jarvis" if via == "jarvis" else "from the website" if via == "site" else f"via {via}"
        g.store.log(now, "task", f"Added {who}: {title[:60]}")
        g._ev(now, "task", title, f"Added {who}", ref=f"task:{row['id']}")
        if not row["est_min"]:
            try:
                g.estimate_missing(now)
            except Exception:
                pass
        try:
            g.replan(now)
        except Exception as e:
            g.errors.setdefault("calendar", str(e)[:200])
        row = g.store.task(row["id"])
        g.version += 1
    slot = {"start": row["slot_start"], "end": row["slot_end"]} if row["slot_start"] else None
    return {"ok": True, "task_id": row["id"], "title": row["title"], "due": row["due"], "google_task": google, "queued": bool(why),
            "slot": slot, "calendar": g.cal_name(), "note": None if slot else g.errors.get("calendar") or (
                None if planner.qualifies(row, now, g.cfg) else
                "Not put in the calendar: only P1 tasks due within 48 h, or ones you tap Book time on")}
