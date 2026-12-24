"""The dashboard's JSON (also the orchestrator's view of this sub-agent: data/state.json)."""
from __future__ import annotations

import hashlib
from datetime import datetime, timedelta

from . import order as task_order, planner
from .owamail import pinned_view
from .store import conv_of


def _due_label(due: str | None, today) -> str:
    if not due:
        return ""
    d = datetime.fromisoformat(due[:10]).date()
    delta = (d - today).days
    if delta == 0:
        return "today" + (f" {due[11:16]}" if len(due) > 10 else "")
    if delta == 1:
        return "tomorrow"
    if delta == -1:
        return "yesterday"
    if 1 < delta < 7:
        return d.strftime("%a")
    return d.strftime("%d %b")


def _slot_label(s: datetime, e: datetime, now: datetime) -> str:
    day = "Today" if s.date() == now.date() else "Tmrw" if s.date() == (now + timedelta(days=1)).date() else s.strftime("%a")
    return f"{day} {s:%H:%M}–{e:%H:%M}"


def _browser_conn(s: dict, now: datetime) -> dict:
    """Outlook read through his Brave (owamail): say honestly whether it works right now."""
    last = ""
    if s.get("last_read"):
        try:
            d = datetime.fromisoformat(s["last_read"])
            last = f"last read {d:%H:%M}" if d.date() == now.date() else f"last read {d:%a %d %b %H:%M}"
        except ValueError:
            pass
    tail = f" · {last}" if last else ""
    c = {"id": "outlook", "name": "Outlook mail", "via": "browser", "last_read": s.get("last_read")}
    if s.get("result") == "signed_out":
        return dict(c, status="needs_auth", detail="Signed out of Outlook in your browser: mail not checked" + tail)
    if not s.get("online") or (s.get("result") == "no_answer" and not s.get("reading")):
        return dict(c, status="waiting", detail="Waiting for the Portal Bridge" + tail)
    if s.get("result") == "error":
        return dict(c, status="error", detail=f"Last read failed: {s.get('detail') or 'unknown'}"[:140] + tail)
    if s.get("reading"):
        return dict(c, status="ok", detail="Reading Outlook in your browser now" + tail)
    return dict(c, status="ok", detail="Read through your browser (Portal Bridge) every 30 min"
                + (tail or " · first read at the next half hour"))


def build(g, now: datetime) -> dict:
    st, cfg = g.store, g.cfg
    today = now.date()
    tasks_out, events, hidden_out = [], [], []
    open_n = overdue = stale = due_today = sched_today = focus = blocks = 0
    rows = st.tasks()
    # design note: the order he put his tasks in (Google Tasks order; "move" from the page); the page sorts by position.
    pos = task_order.keys(rows, st.get("gtasks_lists", []) or [])
    # task controls on his page: the lists he can choose, each task's list name and details (its
    # Google Tasks notes), and a subtask's parent as a ref (Google parent id -> the register's task)
    lists = [x for x in (st.get("gtasks_list_info") or []) if isinstance(x, dict) and x.get("id")]
    list_name = {x["id"]: x.get("title") or "" for x in lists}
    by_gid = {task_order.google_id(r): r["id"] for r in rows if task_order.google_id(r)}
    for t in rows:
        if t.get("hidden"):                           # a design rule: off the lists and the counts, no pings
            hidden_out.append({"id": t["id"], "ref": f"task:{t['id']}", "title": t["title"], "status": t["status"],
                               "priority": t["priority"] or "P2", "due": t["due"], "source": t["source"],
                               "hidden": True, "position": pos[t["id"]], "list_id": t.get("list_id") or ""})
            continue
        s = datetime.fromisoformat(t["slot_start"]) if t["slot_start"] else None
        e = datetime.fromisoformat(t["slot_end"]) if t["slot_end"] else None
        status = t["status"]
        if status != "done":
            open_n += 1
            if t["due"] and t["due"][:10] < today.isoformat():
                status = "overdue"
                overdue += 1
                if (today - datetime.fromisoformat(t["due"][:10]).date()).days > cfg["hours"]["stale_days"]:
                    stale += 1
            if t["due"] and t["due"][:10] <= today.isoformat():
                due_today += 1
                if s and s.date() == today:
                    sched_today += 1
            if s:
                blocks += 1
                focus += int((e - s).total_seconds() // 60)
        if s and s.date() == today:
            events.append({"kind": "block", "title": t["title"], "start": s.isoformat(), "end": e.isoformat(),
                           "done": t["status"] == "done", "task_id": t["id"]})
        tasks_out.append({
            "id": t["id"], "title": t["title"], "source": t["source"], "priority": t["priority"] or "P2",
            "est_min": t["est_min"] or 30, "status": status, "due": t["due"], "due_label": _due_label(t["due"], today),
            "slot": {"start": t["slot_start"], "end": t["slot_end"], "label": _slot_label(s, e, now)} if s else None,
            "why": t["why"] or "", "link": t["link"] or "", "done_at": t["done_at"], "missed": t["missed"] or 0,
            "agent": t["agent"] or "",
            "risk": t["risk"] or "",
            # task order (2026-11-22): sortable string, ascending = his order; list_id: "move" only within a list
            "position": pos[t["id"]], "list_id": t.get("list_id") or "",
            "google": bool(task_order.google_id(t) and t.get("list_id")), "parent": t.get("parent") or "",
            "parent_ref": f"task:{by_gid[t['parent']]}" if t.get("parent") and t["parent"] in by_gid else "",
            "list": list_name.get(t.get("list_id") or "", ""), "details": (t.get("notes") or "")[:600],
            # a design rule (owner actions): the ref the website's buttons and notes use, and how booking works for it
            "ref": f"task:{t['id']}", "book": bool(t.get("book")), "nobook": bool(t.get("nobook")),
            "booking": ("agent" if t["source"] == "agent" else "never" if t.get("nobook") else "tapped" if t.get("book")
                        else "auto" if planner.qualifies(t, now, cfg) else "tap")})
    order = {"overdue": 0, "open": 1, "done": 2}
    tasks_out.sort(key=lambda x: (order.get(x["status"], 1), x["slot"]["start"] if x["slot"] else "9",
                                  x["priority"], x["due"] or "9"))
    for e in g.busy_cache:
        if not e["guardian"] and not e["all_day"] and e["start"].date() == today:
            events.append({"kind": "meeting", "title": e["title"], "start": e["start"].isoformat(),
                           "end": e["end"].isoformat(), "done": e["end"] <= now})
    events.sort(key=lambda x: x["start"])

    pinned = pinned_view(st)                      # design note: Outlook's pinned mail, its own section
    pinned_set = {p.get("conv") for p in pinned if p.get("conv")}
    mail = []
    for m in st.mail(14):
        rec = datetime.fromisoformat(m["received"])
        # subject / from / reason stay local (dashboard, Jarvis); the publisher keeps only received,
        # important, label, priority and sender_org on the public site
        mail.append({"id": m["id"], "ref": "mail:" + hashlib.sha1(str(m["id"]).encode()).hexdigest()[:12],
                     "feedback": m.get("feedback") or "", "from": m["sender"], "subject": m["subject"], "important": bool(m["important"]),
                     "label": (m["label"] or "fyi").title(), "reason": m["reason"] or "", "task_id": m["task_id"],
                     "deadline": _due_label(m["deadline"], today) if m["deadline"] else "",
                     "when": f"{rec:%H:%M}" if rec.date() == today else rec.strftime("%a %H:%M"), "how": m["how"],
                     "received": m["received"], "priority": m["priority"] or "", "sender_org": m.get("org") or "",
                     "preview": m.get("preview") or "", "addr": m.get("sender_addr") or "",
                     "pinned": (m.get("conv") or conv_of(m["id"])) in pinned_set})
    scanned, important = st.mail_counts((now - timedelta(hours=24)).isoformat(timespec="seconds"))

    upcoming = sorted((t for t in rows if t["status"] != "done" and t["slot_start"] and not t.get("hidden")
                       and datetime.fromisoformat(t["slot_start"]) > now), key=lambda t: t["slot_start"])
    nxt = g.block_note(upcoming[0]) if upcoming else None

    last = st.get("last_sync")
    poll = cfg["general"]["poll_seconds"]
    left = poll
    if last:
        left = max(0, poll - int((now - datetime.fromisoformat(last)).total_seconds()))
    me = st.get("me", {})

    def on(src):
        try:
            return src is not None and src.connected()
        except Exception:
            return False

    o_on, g_on = on(g.outlook), on(g.gtasks)
    if o_on:
        mail_conn = {"id": "outlook", "name": "Outlook mail", "status": "ok",
                     "detail": g.errors.get("outlook") or me.get("mail") or "Work M365 · Microsoft Graph"}
    elif getattr(g, "owa", None) is not None:
        mail_conn = _browser_conn(g.owa.status(), now)
    else:
        mail_conn = {"id": "outlook", "name": "Outlook mail", "status": "needs_auth",
                     "detail": "Run: python -m guardian connect outlook"}
    conns = [
        mail_conn,
        {"id": "calendar", "name": "Calendar", "status": "ok" if g.cal_name() else "needs_auth",
         "detail": g.errors.get("calendar") or ("Outlook" if g.cal_name() == "outlook" else
                   "Google Calendar (until Outlook is approved)" if g.cal_name() == "google" else
                   "Run: python -m guardian connect google")},
        {"id": "google", "name": "Google Tasks",
         # 2026-11-24: changes waiting to reach Google Tasks are shown, never hidden behind "ok"
         "status": ("warn" if (st.get("gtasks_outbox") or []) else "ok") if g_on else "needs_auth",
         "detail": ((f"{len(st.get('gtasks_outbox') or [])} change(s) waiting to reach Google Tasks; "
                     if st.get("gtasks_outbox") else "") + (g.errors.get("google") or st.get("google_account")
                     or "your Google account")) if g_on else "Not signed in: run python -m guardian connect google"},
        {"id": "claude", "name": "Claude triage", "status": "ok" if g.triage.live else "off",
         "detail": g.errors.get("claude") or (f"{cfg['claude']['model']} · effort {cfg['claude']['effort']}" if g.triage.live else "No API key: keyword fallback")},
        {"id": "ntfy", "name": "Phone push (ntfy)", "status": "ok" if cfg["notify"]["ntfy_topic"] else "off",
         "detail": "Topic set" if cfg["notify"]["ntfy_topic"] else "Run: python -m guardian connect ntfy"},
        {"id": "digest", "name": "Email digest", "status": "ok" if cfg["notify"]["email_digest"] and o_on else "off",
         "detail": f"{cfg['notify']['morning_digest']} plan · {cfg['notify']['evening_digest']} wrap"},
    ]
    if g.dry:
        for c in conns:
            if c["id"] in ("outlook", "calendar", "google"):
                c["detail"] = "Sample source (demo)"

    warn = bool(g.errors) or overdue > 0
    p1_unslotted = [t for t in tasks_out if t["status"] != "done" and not t["slot"] and t["priority"] == "P1"]
    return {
        "version": g.version, "mode": "demo" if g.dry else "live", "generated_at": now.isoformat(timespec="seconds"),
        "agent": {"status": ("Waiting for Outlook" if not o_on and set(g.errors) <= {"calendar"} else "Attention")
                  if g.errors else ("Overdue items" if overdue else "Watching"),
                  "status_level": "warn" if warn else "ok", "last_sync": last or now.isoformat(),
                  "next_check": f"{left // 60}:{left % 60:02d}", "errors": g.errors},
        "kpis": {"open": open_n, "overdue": overdue, "stale": stale, "due_today": due_today, "scheduled_today": sched_today,
                 "important_mail": important, "mail_scanned": scanned, "focus_min": focus, "blocks": blocks,
                 "next_nudge_at": nxt["at"] if nxt else "", "next_nudge_what": nxt["title"] if nxt else "",
                 "p1_unslotted": len(p1_unslotted)},
        "day": {"date": today.isoformat(), "label": now.strftime("%a %d %b").upper(), "now": now.isoformat(),
                "start_hour": int(cfg["hours"]["day_start"][:2]) - 1, "end_hour": min(24, int(cfg["hours"]["day_end"][:2]) + 1),
                "events": events},
        "lists": lists, "results": (st.get("task_results") or [])[-20:],
        "tasks": tasks_out, "hidden_tasks": hidden_out, "mail": mail, "pinned": pinned,
        "calendar_mode": planner.mode(cfg), "activity": st.activity(40),
        "next_notification": nxt, "connections": conns,
        "notes": _owner_notes(),                  # a design rule: the PC dashboard shows the owner's notes too
    }


def _owner_notes() -> dict:
    try:
        from . import engine
        n = engine._notes
        return {r: v["text"] for r, v in n.for_agent("guardian").items()} if n else {}
    except Exception:
        return {}
