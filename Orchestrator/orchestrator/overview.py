"""The orchestrator's overview: every agent's status, today's pings and what needs the owner.
Served as GET /api/overview (and /api/state, which the cloud publisher mirrors as agent
"orchestrator"). Field names are a contract with Jarvis (_shared/CONTRACTS.md section 5): add
fields, don't rename or remove them.

Counting rule: `today` counts every line the dial shows (history included, for the homepage);
`live_today` and `spoken_summary` count only origin "live" lines, so Jarvis never reads out
history as if it had just happened (same rule as Jarvis's guardian.py)."""
from __future__ import annotations

import json
import urllib.request
from datetime import datetime, timedelta

from . import PORT, ROOT, ledger, shown_agents
from . import costs as _costs
from . import supervisor as _sup

TZ = ledger.TZ
HANDLED = ("mail", "task", "merge", "block", "replan", "done")
INFO = {
    "guardian": {"port": 8781, "page": "/guardian/",
                 "what": "Reads Outlook mail and Google Tasks, decides what matters, books focus blocks in the calendar and nudges five minutes before each one.",
                 "when": "Every 2 min, 09:00–22:30 · digests 08:00 and 21:30 · quiet 23:30–07:30"},
    "equity": {"port": 8784, "page": "/equity/",
               "what": "Watches my India and US stocks; pings when news changes how a stock is valued, and writes a digest per stock.",
               "when": "News every 15 min · stock digests after each close"},
}


def fetch_state(port: int, timeout: float = 3.0):
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/state", timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8"))
    except Exception:
        return None


def _dt(s):
    try:
        d = datetime.fromisoformat(s if "T" in s else s + "T23:59:00")
        return d if d.tzinfo else d.replace(tzinfo=TZ)
    except (TypeError, ValueError):
        return None


def needs_for(agent: str, st: dict | None, now: datetime) -> list[dict]:
    """What this agent says needs the owner next (at most 5, most urgent first)."""
    if not st:
        return []
    out = []
    if agent == "guardian":
        pri = {"P1": 0, "P2": 1, "P3": 2}
        for t in st.get("tasks") or []:
            if t.get("status") == "done" or t.get("risk") == "stale":
                continue
            due = t.get("due") or ""
            if t.get("status") == "overdue" or (due and due[:10] <= now.date().isoformat()):
                slot = (t.get("slot") or {}).get("label")
                out.append({"agent": agent, "title": t.get("title") or "", "priority": t.get("priority") or "",
                            "ref": t.get("ref") or f"task:{t.get('id')}", "at": (t.get("slot") or {}).get("start") or "",
                            "due": due, "when": slot or ("Overdue" if t.get("status") == "overdue" else "Today"),
                            "level": "ok" if slot else "warn", "why": t.get("why") or "",
                            "_k": (pri.get(t.get("priority"), 3), due)})
    elif agent == "placement":
        for r in st.get("roles") or []:
            if r.get("status") == "closed" or r.get("applied") or r.get("duplicate_of"):
                continue
            if r.get("closing48") or (r.get("new_today") and (r.get("fit") or {}).get("target")):
                out.append({"agent": agent, "title": f"{r.get('company')} · {r.get('title')}", "priority": "P1",
                            "ref": r.get("ref") or f"role:{r.get('id')}",
                            "due": r.get("deadline") or "", "when": r.get("deadline_label") or "",
                            "level": "warn" if r.get("closing48") else "ok",
                            "why": "Closes within 48 h, not applied" if r.get("closing48") else "New role in a target sector",
                            "_k": (0 if r.get("closing48") else 1, r.get("deadline") or "")})
    elif agent == "academic":
        for a in st.get("assignments") or []:
            d = _dt(a.get("due"))
            if a.get("status") == "submitted" or not d or d < now or d > now + timedelta(hours=72):
                continue
            out.append({"agent": agent, "title": f"{a.get('course')} · {a.get('title')}", "ref": a.get("ref") or "",
                        "priority": a.get("priority") or "P1", "due": a.get("due"), "when": a.get("due_label") or "",
                        "level": "warn" if d - now < timedelta(hours=24) else "ok",
                        "why": f"Draft {a.get('draft_state')}" if a.get("draft_state") not in (None, "n/a") else "Due soon",
                        "_k": (0, a.get("due"))})
    out.sort(key=lambda x: x.pop("_k"))
    return out[:5]


def _pings_of(n: dict, pings: list[dict]) -> list[dict]:
    """Today's pings about this needs-you item (homepage, 2026-11-22: one row per thing, its pings folded in):
    the same ref, the same id under another ref family (role-deadline:<id> for role:<id>), or the item's
    title inside the ping's title ("Due within 48 h: MKTG · Simulation 1")."""
    ref, title = n.get("ref") or "", n.get("title") or ""
    rid = ref.split(":", 1)[1] if ":" in ref else ""
    out = []
    for e in pings:
        if e["agent"] != n["agent"]:
            continue
        er = e.get("ref") or ""
        if (ref and er == ref) or (len(rid) >= 6 and er.endswith(":" + rid)) or (len(title) >= 6 and title in (e.get("title") or "")):
            out.append({"id": e["id"], "ts": e["ts"]})   # {id, ts}: both stay visible in the public copy
    return out


def _ping_handled(e, evs) -> bool:
    """Same rule as the dial (SUI.isHandled): an outcome on the ping, or the owner later closed,
    snoozed or rescheduled the same item."""
    if e.get("outcome"):
        return True
    if e.get("agent") == "equity" and not e.get("needs_decision"):   # design note: long-term investor
        return True
    ref = e.get("ref")
    return bool(ref) and any(x.get("ref") == ref and x["ts"] > e["ts"] and
                             (x["kind"] in ("ack", "done") or (x["kind"] == "replan" and
                              any(w in (x.get("detail") or "").lower() for w in ("snoozed", "by you"))))
                             for x in evs)


def _count(evs):
    """handled = quiet work done (mail, tasks, blocks...; Jarvis reads this). pings_handled /
    pings_open = pings the owner has dealt with or not; routine = low-priority stock news."""
    pings = [e for e in evs if ledger.is_ping(e)]
    hd = sum(1 for e in pings if _ping_handled(e, evs))
    return {"pings": len(pings), "handled": sum(1 for e in evs if e["kind"] in HANDLED), "events": len(evs),
            "pings_handled": hd, "pings_open": len(pings) - hd,
            "routine": sum(1 for e in pings if e.get("priority") == "low")}


def _plural(n, word):
    return f"{n} {word}" + ("" if n == 1 else "s")


def build(now: datetime | None = None, fetch=fetch_state) -> dict:
    now = now or datetime.now(TZ)
    day = now.date().isoformat()
    shown = ledger.shown(ledger.read(day), now)
    agents, needs, states = [], [], {}
    for aid, meta in sorted(shown_agents().items(), key=lambda kv: kv[1]["num"]):   # HIDDEN left out
        extra = ledger.extra_agents().get(aid) or {}          # an agent this PC added: its own card text
        info = INFO.get(aid, {"port": 8780 + meta["num"], "page": f"/{aid}/",
                              "what": str(extra.get("what") or ""), "when": str(extra.get("when") or "")})
        st = fetch(info["port"])
        states[aid] = st if isinstance(st, dict) else None
        a = (st or {}).get("agent") or {}
        mine = [e for e in shown if e["agent"] == aid]
        live = [e for e in mine if e.get("origin", "live") == "live"]
        pings = [e for e in mine if ledger.is_ping(e)]
        last = pings[-1] if pings else None
        n = needs_for(aid, st, now)
        for x in n:
            x["pings"] = _pings_of(x, pings)          # added 2026-11-22 (homepage redesign), with ref and at
        needs += n
        agents.append({
            "id": aid, "num": meta["num"], "name": meta["name"], "short": meta["short"], "color": meta["color"],
            "section": str(extra.get("section") or ""),            # an added agent's homepage section (classic.js)
            "port": info["port"], "online": st is not None,
            "status": a.get("status") or ("Running" if st else "Paused"),
            "status_level": (a.get("status_level") or "ok") if st else "off",
            "last_sync": a.get("last_sync") or a.get("last_check") or None,
            "what": info["what"], "when": info["when"], "page": info["page"],
            "url_local": f"http://127.0.0.1:{info['port']}/",
            "today": _count(mine), "live_today": _count(live),
            "last_ping": {"ts": last["ts"], "kind": last["kind"], "title": last["title"]} if last else None,
            "needs_you": n,
        })
    learned = _learned_rank(needs, now)        # on unless [learn] rank = false (owner yes 3 Dec; default on 4 Dec)
    if learned:
        needs = learned["needs"]
    lv = [e for e in shown if e.get("origin", "live") == "live"]
    running = sum(1 for a in agents if a["online"])
    try:
        health = _sup.summary(now)
    except Exception:  # noqa: BLE001  the overview must never fail on a side field
        health = None
    try:
        fx = _costs.usd_inr(now)      # (rate, as_of): rupee figures in costs and home (added 2026-11-22)
    except Exception:  # noqa: BLE001
        fx = (_costs.FX_DEFAULT, None)
    try:
        month = [e for e in ledger.shown(ledger.read(), now) if e["ts"][:7] == day[:7]]
        hm = _handled_pings(month)
        ht = _handled_pings([e for e in month if e["ts"][:10] == day])
        cost = _costs.summary(now, ht, hm, fx)
    except Exception:  # noqa: BLE001
        cost = None
    out = {
        "version": 1, "generated_at": now.isoformat(timespec="seconds"), "day": day,
        "orchestrator": {"num": 0, "name": "Orchestrator", "port": PORT, "status": "Watching",
                         "running": running, "of": len(agents)},
        "agent": {"status": f"Watching {running} of {len(agents)} agents", "status_level": "ok",
                  "last_sync": now.isoformat(timespec="seconds")},
        "totals": _count(shown), "live_totals": _count(lv),
        "agents": agents,
        "needs_you": needs[:12],
        "spoken_summary": spoken(agents, needs),
        "health": health,        # supervisor: agents up/down, publisher last push, open incidents (added 2026-11-20)
        "costs": cost,           # Claude spend today / this month per agent, cost per handled ping (added 2026-11-20)
        "home": _home_safe(states, now, fx[0]),   # homepage boxes beside the dial (added 2026-11-22)
    }
    if learned:                  # with the setting off (or no history) the overview is exactly as before
        moved_mail = _learned_mail(out["home"], learned["model"], now, states.get("guardian"))
        out["learned_rank"] = {"on": True, "history": learned["history"], "moved": learned["moved"],
                               "moved_mail": moved_mail}
    return out


def _learned_rank(needs: list[dict], now: datetime):
    """The "needs you" list in the learned order (_shared/learn/rank.py), each item with a `learned` field
    ({score, move, note, must_see, was, now}). None when the setting is off, when there is no history yet, or on
    any error: the list then stays exactly as it is today. Deadline, money, safety, urgent and system items keep
    their slot; nothing is removed."""
    try:
        import sys
        from . import SHARED
        if str(SHARED) not in sys.path:
            sys.path.insert(0, str(SHARED))
        from learn import rank as _rank
        if not _rank.enabled(ROOT / "config.toml"):
            return None
        model = _rank.build(None, now)
        if not model["n"]:
            return None
        ranked = _rank.rank(needs, model, now)
        return {"needs": ranked, "history": model["n"], "moved": sum(1 for x in ranked if x["learned"]["move"]),
                "model": model}
    except Exception:  # noqa: BLE001  the overview must never fail on a side field
        return None


def _learned_mail(home: dict, model: dict, now: datetime, guardian: dict | None = None) -> int:
    """The homepage's Important mail box in the learned order (2026-12-04, the owner's yes of 3 Dec: "you can
    reorder them"). Each mail row is scored as the Guardian's ledger line for it ("Important email from <org>",
    ref mail:<id>), so his earlier answers to mail from the same organisation, to that mail and to mail alerts in
    general count. P1 mail never moves (rule rank.must_see). Rows that move get `learned_note` (one plain line);
    nothing is added or removed. Returns how many rows moved; on any error the box stays as it is (0)."""
    try:
        from learn import rank as _rank
        rows = home.get("mail") if isinstance(home, dict) else None
        if not rows or len(rows) < 2:
            return 0
        org = {}                                    # ref -> the organisation the ledger line names (never shown)
        for m in ((guardian or {}).get("mail") or []) + ((guardian or {}).get("pinned") or []):
            if isinstance(m, dict) and m.get("ref"):
                o = m.get("org") or m.get("sender_org") or ""
                if isinstance(o, str) and o.strip():
                    org.setdefault(m["ref"], o.strip())
        items = [{"agent": "guardian", "kind": "mail", "ref": m.get("ref") or "", "priority": m.get("priority") or "",
                  "title": f"Important email from {org[m.get('ref')]}" if org.get(m.get("ref")) else "Important email",
                  "_i": i} for i, m in enumerate(rows)]
        ranked = _rank.rank(items, model, now)
        out, moved = [], 0
        for x in ranked:
            m = dict(rows[x["_i"]])
            ln = x["learned"]
            if ln["move"] and ln["note"]:
                m["learned_note"] = ln["note"]
                moved += 1
            out.append(m)
        home["mail"] = out
        return moved
    except Exception:  # noqa: BLE001
        return 0


# ---------------------------------------------------------------- home boxes (added 2026-11-22)
# The homepage boxes beside the dial: tasks (overdue / today / next), today's mail, academic due
# within 7 days, key stock moves. Built only from the agents' own /api/state; missing values stay
# "" / null. Each part is wrapped, so one agent's odd state never breaks the overview.
PRI = {"P1": 0, "P2": 1, "P3": 2}
WD = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
HOME_EMPTY = {"tasks": {"overdue": [], "today": [], "next": []}, "mail": [], "mail_other": 0, "mail_rest": [], "academic": [], "equity": [],
              "equity_waiting": True}


def _day_label(d, today) -> str:
    """'Today', 'Tomorrow', 'Yesterday' or 'Mon 24 Nov'."""
    n = (d - today).days
    if n == 0:
        return "Today"
    if n == 1:
        return "Tomorrow"
    if n == -1:
        return "Yesterday"
    return f"{WD[d.weekday()]} {d.day} {d.strftime('%b')}"


def _local(s):
    d = _dt(s) if isinstance(s, str) and s else None
    return d.astimezone(TZ) if d else None


def _due_date(due):
    """The due date (IST) of "YYYY-MM-DD" or an ISO time, or None."""
    if not isinstance(due, str) or len(due) < 10:
        return None
    if "T" not in due:
        try:
            return datetime.fromisoformat(due[:10]).date()
        except ValueError:
            return None
    d = _local(due)
    return d.date() if d else None


def _slot(t):
    sl = t.get("slot") if isinstance(t.get("slot"), dict) else {}
    return _local(sl.get("start")), _local(sl.get("end"))


def _slot_label(start, end, today) -> str:
    hm = start.strftime("%H:%M") + (f"–{end.strftime('%H:%M')}" if end else "")
    return hm if start.date() == today else f"{_day_label(start.date(), today)} {hm}"


def _task_item(t, when, start) -> dict:
    dd = _due_date(t.get("due"))
    return {"title": t.get("title") or "", "ref": t.get("ref") or (f"task:{t['id']}" if t.get("id") else ""),
            "priority": t.get("priority") if t.get("priority") in PRI else "",
            "due": dd.isoformat() if dd else "", "when": when,
            "at": start.isoformat(timespec="seconds") if start else "",
            "list": t.get("list") or t.get("list_name") or ""}


def _late_label(days: int) -> str:
    """Overdue rows show only how late: "1 day", "41 days" (no "Overdue" on each row, design note)."""
    return "Today" if days <= 0 else f"{days} day" + ("" if days == 1 else "s")


def home_tasks(st, now) -> dict:
    """Guardian's open tasks: overdue, today, up next. Each task shows in ONE section only (design note:
    "Why are certain things scheduled twice?"): due today stays in Today (even when it is booked tomorrow), then
    moves to Overdue; Up next = booked slots and due dates after that, for tasks not already listed."""
    today, out = now.date(), {"overdue": [], "today": [], "next": []}
    if not st:
        return out
    tasks = [t for t in (st.get("tasks") or []) if isinstance(t, dict) and t.get("status") != "done"
             and not t.get("hidden") and (t.get("title") or "").strip()]
    over, tod = [], []
    for t in tasks:
        dd, (start, end) = _due_date(t.get("due")), _slot(t)
        if t.get("status") == "overdue" or (dd and dd < today):
            late = (today - dd).days if dd else 0
            # live ones before stale ones (over a week late), then P1>P2>P3, then oldest due
            over.append(((t.get("risk") == "stale", PRI.get(t.get("priority"), 3), dd or today),
                         _task_item(t, _late_label(late), start)))
        elif dd == today or (start and start.date() == today):
            slotted = bool(start and start.date() == today)
            tod.append(((start.isoformat() if slotted else "~", PRI.get(t.get("priority"), 3)),
                        _task_item(t, _slot_label(start, end, today) if slotted else "Today", start)))
    out["overdue"] = [x for _, x in sorted(over, key=lambda kv: kv[0])][:8]
    out["today"] = [x for _, x in sorted(tod, key=lambda kv: kv[0])][:8]
    listed = {x["ref"] for x in out["overdue"] + out["today"]}
    nxt, seen = [], set()
    end_tomorrow = datetime.combine(today + timedelta(days=2), datetime.min.time(), TZ)
    for t in tasks:                                          # booked slots later today / tomorrow
        start, end = _slot(t)
        if start and now < start < end_tomorrow:
            it = _task_item(t, _slot_label(start, end, today), start)
            if it["ref"] in listed:
                continue
            nxt.append((start, it))
            seen.add(it["ref"])
    for t in tasks:                                          # due in the next 3 days, not listed yet
        dd, (start, _end) = _due_date(t.get("due")), _slot(t)
        if not dd or not (today < dd <= today + timedelta(days=3)):
            continue
        it = _task_item(t, _day_label(dd, today), start)
        if it["ref"] in listed or it["ref"] in seen:
            continue
        due = t.get("due") or ""
        at = _local(due) if "T" in due else datetime.combine(dd, datetime.max.time().replace(microsecond=0), TZ)
        nxt.append((at, it))
        seen.add(it["ref"])
    nxt.sort(key=lambda kv: (kv[0], PRI.get(kv[1]["priority"], 3)))
    out["next"] = [x for _, x in nxt][:6]
    # is any open task due or booked after today, however far off? The page says "Nothing after today." only when not
    out["after_today"] = any((_due_date(t.get("due")) or today) > today or (_slot(t)[0] or now).date() > today for t in tasks)
    return out


def _sender(m) -> str:
    """A display name or organisation, never an email address."""
    for v in (m.get("from"), m.get("sender_org"), m.get("org")):
        v = v.strip() if isinstance(v, str) else ""
        if "<" in v:
            v = v.split("<", 1)[0].strip().strip('"').strip()
        if v and "@" not in v:
            return v
    return ""


NOT_IMPORTANT = ("not important", "sender ignored")


def _notes():
    try:
        import sys
        from . import SHARED
        if str(SHARED / "notes") not in sys.path:
            sys.path.insert(0, str(SHARED / "notes"))
        import notes
        return notes
    except Exception:  # noqa: BLE001
        return None


def important_mail(m: dict) -> bool:
    """Guardian rated it important (or P1/P2) and the owner hasn't said otherwise."""
    if (m.get("feedback") or "") in NOT_IMPORTANT:
        return False
    return bool(m.get("important")) or m.get("priority") in ("P1", "P2")


def home_mail(st, now) -> list[dict]:
    """Today's IMPORTANT mail, open ones
    first, newest first, max 15; snoozed or muted mail leaves the box until its time. The rest is only counted
    (home.mail_other)."""
    return [m for m in mail_today(st, now) if m["important"] and not m["away"]][:15]


def home_mail_rest(st, now) -> list[dict]:
    """The other mail today (not important), open first, newest first, max 15: shown dimmed under the important
    ones so the box is never empty (design note: visitors should see blurred mails, not "No mail yet today")."""
    return [m for m in mail_today(st, now) if not m["important"] and not m["away"]][:15]


def home_mail_other(st, now) -> int:
    return sum(1 for m in mail_today(st, now) if not m["important"] and not m["away"])


def mail_today(st, now) -> list[dict]:
    """Mail received today (IST). Pinned mail (Outlook pins, a design rule) only when it also came in today."""
    if not st:
        return []
    today, by = now.date(), {}
    pinned = [m for m in (st.get("pinned") or []) if isinstance(m, dict)]
    pin_refs = {m.get("ref") for m in pinned if m.get("ref")}
    for m in [x for x in (st.get("mail") or []) if isinstance(x, dict)] + pinned:
        r = _local(m.get("received"))
        if not r or r.date() != today:
            continue
        key = m.get("ref") or f"{m.get('received')}|{m.get('subject')}"
        if key in by:                                        # the pinned copy of a mail already listed
            by[key]["pinned"] = True
            continue
        prev = " ".join(str(m.get("preview") or "").split())
        by[key] = {"received": r.isoformat(timespec="seconds"), "subject": m.get("subject") or "",
                   "sender": _sender(m), "preview": prev[:160].rstrip() + ("…" if len(prev) > 160 else ""),
                   "important": important_mail(m), "label": m.get("label") or "",
                   "priority": m.get("priority") or "", "handled": bool(m.get("feedback")),
                   "pinned": bool(m.get("pinned")) or m.get("ref") in pin_refs, "ref": m.get("ref") or ""}
    nt = _notes()
    for x in by.values():
        r = x["ref"]
        try:
            x["away"] = bool(nt and r and (nt.snoozed(r, now) or nt.muted(r)))
        except Exception:  # noqa: BLE001
            x["away"] = False
    out = sorted(by.values(), key=lambda x: x["received"], reverse=True)
    return sorted(out, key=lambda x: x["handled"])           # open first (stable: newest first within)


def home_academic(st, now) -> list[dict]:
    """Assessments not submitted (nor marked done or muted), due within the next 7 days, soonest first."""
    out = []
    for a in (st or {}).get("assignments") or []:
        if not isinstance(a, dict) or a.get("status") == "submitted" or a.get("done") or a.get("muted"):
            continue
        d = _local(a.get("due"))
        if not d or d < now or d > now + timedelta(days=7):
            continue
        out.append({"title": a.get("title") or "", "course": a.get("course") or "",
                    "due": d.isoformat(timespec="seconds"),
                    "when": f"{_day_label(d.date(), now.date())} {d.strftime('%H:%M')}", "ref": a.get("ref") or ""})
    return sorted(out, key=lambda x: x["due"])[:5]


def _num(v):
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def _move_title(chg, last_date, today) -> str:
    """'Down 4.2% today', or 'on Fri' when the latest session was an earlier day (weekends, US nights)."""
    ld = _due_date(last_date or "")
    if ld == today:
        on = " today"
    elif ld and 0 < (today - ld).days < 7:
        on = f" on {WD[ld.weekday()]}"
    elif ld:
        on = f" on {ld.day} {ld.strftime('%b')}"
    else:
        on = ""
    return f"{'Down' if chg < 0 else 'Up'} {abs(chg):.1f}%{on}"


def home_equity(st, now) -> list[dict]:
    """Key changes for every stock in the equity state: an important ping (high priority or
    needs_decision) or day alert today, or a move of 3% or more in the latest session. Bad first, then
    the biggest move."""
    if not st:
        return []
    today = now.date()
    da = st.get("day_alerts") if isinstance(st.get("day_alerts"), dict) else {}
    alerts = da.get(today.isoformat()) or {}
    all_pings = [p for p in (st.get("pings") or []) if isinstance(p, dict)]
    important = [p for p in all_pings if (p.get("priority") == "high" or p.get("needs_decision"))
                 and (_local(p.get("at")) or now - timedelta(days=9)).date() == today]
    markets = st.get("markets") or {}
    pairs = markets.items() if isinstance(markets, dict) else ((m.get("id") or "", m) for m in markets
                                                                if isinstance(m, dict))
    out = []
    for mk, m in pairs:
        for s in (m or {}).get("stocks") or []:
            sym = s.get("symbol") if isinstance(s, dict) else None
            if not sym:
                continue
            chg = _num(s.get("chg_pct"))
            if chg is None:
                chg = _num((s.get("now") or {}).get("chg_pct"))
            mine = sorted((p for p in important if p.get("symbol") == sym), key=lambda p: p.get("at") or "")
            heads = [h for h in (alerts.get(sym) or []) if isinstance(h, str) and h.strip()]
            ping = mine[-1] if mine else next((p for p in all_pings if p.get("symbol") == sym and heads
                                               and p.get("title") == heads[-1]), None)
            alert = bool(mine or heads)
            if not alert and (chg is None or abs(chg) < 3):
                continue
            price_at = (s.get("now") or {}).get("at") or ""
            impact = (ping or {}).get("impact") or ""
            if alert:
                title, ts = (ping or {}).get("title") or heads[-1], (ping or {}).get("at") or price_at
            else:
                title, ts = _move_title(chg, s.get("last_date"), today), price_at
            bad = (alert and impact == "negative") or (chg is not None and chg <= -3)
            good = (alert and impact == "positive") or (chg is not None and chg >= 3)
            out.append({"symbol": sym, "name": s.get("name") or "",
                        "market": mk if mk in ("india", "us") else (s.get("market") or mk or ""),
                        "chg_pct": round(chg, 2) if chg is not None else None, "title": title,
                        "level": "bad" if bad else "good" if good else "info", "ts": ts, "ref": f"stock:{sym}"})
    out.sort(key=lambda x: (x["level"] != "bad", -abs(x["chg_pct"] or 0)))
    return out[:6]


def home_equity_waiting(st, now) -> bool:
    """True while Equity has given no stocks yet (off, or just started): the page then says "Waiting for Equity", since
    "No big moves today" would be a claim nobody checked."""
    return not (isinstance(st, dict) and st.get("markets"))


def home(states: dict, now: datetime, usd_inr=None) -> dict:
    """The `home` block. states: {agent id: its /api/state or None}; usd_inr: the rupee rate in costs."""
    def safe(fn, st, key):
        try:
            return fn(st, now)
        except Exception:  # noqa: BLE001  one agent's odd state never breaks the overview
            return json.loads(json.dumps(HOME_EMPTY[key]))
    return {"tasks": safe(home_tasks, states.get("guardian"), "tasks"),
            "mail": [{k: v for k, v in m.items() if k != "away"} for m in safe(home_mail, states.get("guardian"), "mail")],
            "mail_other": safe(home_mail_other, states.get("guardian"), "mail_other"),
            "mail_rest": [{k: v for k, v in m.items() if k != "away"} for m in safe(home_mail_rest, states.get("guardian"), "mail_rest")],
            "academic": safe(home_academic, states.get("academic"), "academic"),
            "equity": safe(home_equity, states.get("equity"), "equity"),
            "equity_waiting": home_equity_waiting(states.get("equity"), now),
            "usd_inr": usd_inr}


def _home_safe(states, now, rate) -> dict:
    try:
        return home(states, now, rate)
    except Exception:  # noqa: BLE001
        return dict(json.loads(json.dumps(HOME_EMPTY)), usd_inr=rate)


def _handled_pings(evs) -> dict:
    out: dict[str, int] = {}
    for e in evs:
        if ledger.is_ping(e) and _ping_handled(e, evs):
            out[e["agent"]] = out.get(e["agent"], 0) + 1
    return out


def spoken(agents, needs) -> str:
    """Two to four short sentences Jarvis can say as is (live lines only)."""
    off = [a["short"] for a in agents if not a["online"]]
    p = sum(a["live_today"]["pings"] for a in agents)
    h = sum(a["live_today"]["handled"] for a in agents)
    parts = [f"Today your agents pinged you {_plural(p, 'time')} and handled {_plural(h, 'thing')}."]
    busy = sorted((a for a in agents if a["live_today"]["events"]), key=lambda a: -a["live_today"]["events"])
    if busy:
        parts.append(" ".join(f"{a['short']}: {_plural(a['live_today']['pings'], 'ping')}, "
                              f"{a['live_today']['handled']} handled." for a in busy[:3]))
    if off:
        parts.append(f"{' and '.join(off)} {'is' if len(off) == 1 else 'are'} paused on the PC.")
    if needs:
        top = ", ".join(n["title"] for n in needs[:3])
        verb = "needs" if len(needs) == 1 else "need"
        parts.append(f"{_plural(len(needs), 'thing')} {verb} you; first: {top}.")
    else:
        parts.append("Nothing needs you right now.")
    return " ".join(parts)


def save(ov: dict):
    p = ROOT / "data" / "state.json"
    p.parent.mkdir(exist_ok=True)
    p.write_text(json.dumps(ov, ensure_ascii=False, indent=1), encoding="utf-8")
