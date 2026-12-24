"""Made-up states and events full of recognisable times, for test_hide_times.py, the Worker check beside it and the
pictures. `build(k)` gives the same day with every private time moved (k = 0 or 1): nothing a visitor gets may differ
between the two, so a time cannot be worked out from an order, a length or a label either."""
from __future__ import annotations

TODAY = "2026-12-22"
SYNC = "2026-12-22T11:08:09+05:30"            # kept: when an agent last synced (never Guardian's: it reads his mail)
NEWS = "2026-12-13T17:02:00+05:30"            # kept: when a public headline came out
KEPT = ("11:08", "17:02")

# (day, start, end) of each made-up thing, two versions; days stay in the same bucket (today, within 7 days, late, stale)
T = {
    "slot_today": (("2026-12-22", "19:17", "19:43"), ("2026-12-22", "13:51", "15:12")),
    "slot_next": (("2026-12-23", "09:07", "10:19"), ("2026-12-26", "16:39", "17:56")),
    "meet_a": (("2026-12-22", "14:13", "14:59"), ("2026-12-22", "17:22", "18:34")),
    "meet_b": (("2026-12-22", "16:41", "17:27"), ("2026-12-22", "12:06", "12:53")),
    "due_soon": (("2026-12-24", "18:23", ""), ("2026-12-27", "10:37", "")),
    "due_late": (("2026-12-19", "20:47", ""), ("2026-12-20", "07:14", "")),
    "due_stale": (("2026-11-04", "21:09", ""), ("2026-11-09", "23:33", "")),
    "done": (("2026-12-21", "22:03", ""), ("2026-12-18", "05:49", "")),
    "nudge": (("2026-12-22", "19:12", ""), ("2026-12-22", "13:46", "")),
    "class_a": (("2026-12-23", "08:16", "10:04"), ("2026-12-25", "11:26", "13:38")),
    "class_b": (("2026-12-28", "15:21", "17:11"), ("2026-12-24", "20:58", "22:44")),
    "assess": (("2026-12-26", "23:52", ""), ("2026-12-23", "04:27", "")),
    "assess_late": (("2026-12-17", "12:34", ""), ("2026-12-20", "03:18", "")),
    "interview": (("2026-12-24", "09:32", "10:47"), ("2026-12-29", "15:08", "16:24")),
    "closes": (("2026-12-23", "21:36", ""), ("2026-12-28", "06:57", "")),
    "acted": (("2026-12-22", "10:42", ""), ("2026-12-22", "07:29", "")),
    # second decision of the same day: when a mail arrived, when a past ping went out, when Guardian last looked
    "mail_a": (("2026-12-22", "08:46", ""), ("2026-12-22", "03:21", "")),
    "mail_b": (("2026-12-21", "18:12", ""), ("2026-12-16", "05:57", "")),
    "ping_a": (("2026-12-22", "06:31", ""), ("2026-12-22", "05:04", "")),
    "ping_b": (("2026-12-22", "06:44", ""), ("2026-12-22", "05:39", "")),
    "ping_c": (("2026-12-22", "06:53", ""), ("2026-12-22", "06:02", "")),
    "ping_d": (("2026-12-22", "06:58", ""), ("2026-12-22", "06:27", "")),
    "ping_old": (("2026-12-19", "21:18", ""), ("2026-12-15", "19:31", "")),
    "check": (("2026-12-22", "11:19", ""), ("2026-12-22", "11:37", "")),
}
MON = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


def iso(what, k, part=1):
    d = T[what][k]
    return f"{d[0]}T{d[part]}:00+05:30"


def epoch(what, k):
    from datetime import datetime
    return int(datetime.fromisoformat(iso(what, k)).timestamp())


def dm(what, k):
    d = T[what][k][0]
    return f"{int(d[8:]):02d} {MON[int(d[5:7]) - 1]}"


def label(what, k):
    d = T[what][k]
    return ("Today " if d[0] == TODAY else dm(what, k) + " ") + d[1] + (f"–{d[2]}" if d[2] else "")


def needles(k):
    """Every form a private time of build(k) could be read in."""
    out = set()
    for what, versions in T.items():
        day, a, b = versions[k]
        out |= {a, b} - {""}
        out |= {str(epoch(what, k))}
        if day != TODAY:
            d, m = int(day[8:]), MON[int(day[5:7]) - 1]
            out |= {day, f"{d:02d} {m}", f"{d} {m}", f"{m} {d}", day[5:]}
    return sorted(out)


def build(k: int = 0, tasks: int = 0) -> dict:
    slot = lambda w: {"start": iso(w, k), "end": iso(w, k, 2), "label": label(w, k)}      # noqa: E731
    mins = 41 if k else 26

    def task(i, title, **kw):
        t = {"id": f"tk{i}qz", "ref": f"task:tk{i}qz", "title": title, "source": "gtasks", "priority": "P2", "est_min": mins,
             "status": "open", "due": "", "due_label": "", "slot": None, "why": "", "link": "https://tasks.google.com/x", "done_at": None,
             "missed": k, "agent": "", "risk": "", "position": f"00{(i * 7 + k * 13) % 20:02d}", "list_id": "L1", "google": True, "parent": "",
             "parent_ref": "", "list": "Errands", "details": "", "book": bool(k), "nobook": False, "booking": "auto" if k else "tap"}
        return {**t, **kw}

    rows = [
        task(1, "Call the made-up bank", due=iso("due_soon", k), due_label=label("due_soon", k), slot=slot("slot_today"), priority="P1"),
        task(2, "Write the invented essay", due=TODAY, due_label="Today"),
        task(3, "Return the pretend book", status="overdue", due=iso("due_late", k), due_label="Overdue 3 d"),
        task(4, "Fix the fictional bike", status="overdue", risk="stale", due=iso("due_stale", k), due_label=dm("due_stale", k)),
        task(5, "Someday thing"),
        task(6, "Prepare the sample deck", slot=slot("slot_next")),
        task(7, "Finished thing", status="done", done_at=iso("done", k), due=iso("due_late", k), due_label=dm("due_late", k)),
    ] + [task(100 + i, f"Made-up task number {i}", due=iso("due_soon", k), due_label=label("due_soon", k),
              slot=slot("slot_next") if i % 3 == 0 else None, status="done" if i % 2 else "open", done_at=iso("done", k) if i % 2 else None)
         for i in range(tasks)]
    if k:
        rows.reverse()
    meet = [{"kind": "meeting", "title": "Made-up sync", "start": iso("meet_a", k), "end": iso("meet_a", k, 2), "done": bool(k)},
            {"kind": "meeting", "title": "Invented review", "start": iso("meet_b", k), "end": iso("meet_b", k, 2), "done": False},
            {"kind": "block", "title": rows[0]["title"], "start": iso("slot_today", k), "end": iso("slot_today", k, 2), "done": False, "task_id": "tk1qz"}]
    PING, CHECK, ago = iso("ping_a", k), iso("check", k), f"{3 + 4 * k} h ago"
    mail = [{"ref": f"mail:m{i}", "subject": f"Subject {i}", "from": "A Person", "sender_org": "Example Org", "received": iso("mail_a" if i < 3 else "mail_b", k), "important": i < 2,
             "label": "Reply needed", "priority": "P1" if i == 0 else "P2", "deadline": iso("closes", k)} for i in range(4)]
    guardian = {
        "version": "1.12", "mode": "live", "generated_at": CHECK, "agent": {"status": "Watching", "status_level": "ok", "last_sync": CHECK, "last_mail_at": iso("mail_a", k), "next_check": f"{1 + k}:30",
                                                                      "errors": [f"Outlook read failed at {T['check'][k][1]}"],
                                                                      "next_ping": {"at": iso("nudge", k), "title": "Call the made-up bank"}},
        "kpis": {"open": 6, "overdue": 2, "stale": 1, "due_today": 3, "scheduled_today": 1, "important_mail": 2, "mail_scanned": 9, "focus_min": mins * 2,
                 "blocks": 2, "next_nudge_at": iso("nudge", k), "next_nudge_what": "Call the made-up bank", "p1_unslotted": 0},
        "day": {"date": TODAY, "label": "TUE 22 DEC", "now": CHECK, "start_hour": 8, "end_hour": 23, "events": sorted(meet, key=lambda e: e["start"])},
        "lists": [{"id": "L1", "title": "Errands"}],
        "results": [{"req": "abcdefgh", "at": iso("acted", k), "action": "edittask", "ok": True, "outcome": "edited", "detail": f"Moved to {dm('due_soon', k)}", "ref": "task:tk1qz"}],
        "tasks": rows, "hidden_tasks": [task(8, "Hidden thing", due=iso("due_soon", k), due_label=dm("due_soon", k), hidden=True)],
        "mail": mail, "pinned": [dict(mail[3], pinned=True), {**mail[3], "ref": "mail:m9", "received": iso("ping_old", k), "pinned": True}], "calendar_mode": "urgent",
        "activity": [{"ts": iso("acted", k), "kind": "done", "title": f"Finished at {T['acted'][k][1]}"}],
        "next_notification": {"tag": f"Up next · {T['slot_today'][k][1]}", "title": "Call the made-up bank", "agent": "guardian", "body": f"{mins} min block until {T['slot_today'][k][2]}",
                              "actions": ["done"], "task_id": "tk1qz", "link": "", "at": iso("nudge", k), "epoch": epoch("nudge", k)},
        "connections": [{"id": "outlook", "name": "Outlook mail", "status": "ok", "detail": f"Last read {T['check'][k][1]}", "last_read": CHECK},
                        {"id": "calendar", "name": "Calendar", "status": "ok", "detail": f"Signed in · read {ago}"}],
    }
    cls = lambda w, **kw: {"at": iso(w, k), "end": iso(w, k, 2), "title": "Class", "where": "Room 9", "changed": None, **kw}   # noqa: E731
    first, later = ("class_a", "class_b") if T["class_a"][k] < T["class_b"][k] else ("class_b", "class_a")
    assess = [{"ref": "assess:ZQ1:sample-quiz", "title": "Sample quiz", "due_at": iso("assess", k), "due": iso("assess", k)[:10], "due_label": label("assess", k), "weight": "25%",
               "status": "pending", "snoozed_until": iso("nudge", k), "note": f"Hand in by {T['assess'][k][1]}", "group": False},
              {"ref": "assess:ZQ1:invented-case", "title": "Invented case", "due_at": iso("assess_late", k), "due_label": dm("assess_late", k), "weight": "30%", "status": "pending", "group": True},
              {"ref": "assess:ZQ1:old-memo", "title": "Old memo", "due_at": iso("done", k), "due_label": dm("done", k), "weight": "10%", "status": "submitted", "changed": {"note": f"Moved to {dm('done', k)}"}}]
    academic = {
        "generated_at": SYNC, "agent": {"status": "Watching", "status_level": "ok", "last_full": SYNC, "portal_read_at": SYNC,
                                           "next_ping": {"at": iso("assess", k), "title": "Sample quiz"}},
        "day": {"date": TODAY, "label": "TUE 22 DEC", "now": SYNC},
        "kpis": {"classes_today": 0, "classes_sub": f"next {T['class_a'][k][1]}", "due_7d": 1, "due_sub": f"next ZQ1 · {label('assess', k)}", "clashes": 1, "clashes_sub": dm("assess", k)},
        "today": [{"code": "ZQ1", "class": {"start": T["class_a"][k][1], "end": T["class_a"][k][2]}}],
        "tomorrow": {"date": T["class_a"][k][0], "label": dm("class_a", k), "classes": [{"start": T["class_a"][k][1]}]},
        "assignments": [{"id": "as1qz", "ref": "assess:ZQ1:sample-quiz", "course": "ZQ1", "title": "Sample quiz", "due": iso("assess", k), "due_label": label("assess", k), "due_raw": dm("assess", k),
                         "hours_left": 108.7 + k, "effort_h": 2.5 + k, "priority": "P1" if k else "P2", "draft_state": "queued", "status": "pending",
                         "blocks": [{"key": "b1", "minutes": mins, "slot": label("slot_next", k), "book_by": iso("slot_next", k)}], "moved": bool(k)}],
        "radar": {"days": [{"day": T["assess"][k][0], "n": 2}], "clashes": [{"day": T["assess"][k][0]}]},
        "announcements": [{"course": "ZQ1", "title": "Welcome", "posted": "2026-12-05"}],
        "monitoring": [{"id": "elearn", "name": "eLearn session", "status": "ok", "detail": "Signed in · checked 11:08"},
                       {"id": "guardian", "name": "Guardian hub", "status": "ok", "detail": f"Last call ok {T['ping_b'][k][1]}"}],
        "changes": [{"at": iso("acted", k), "kind": "moved", "title": "Sample quiz"}],
        "flashcards": {"ZQ1": {"name": "Zero Quant", "cards": [{"q": "What?", "a": "That.", "tag": f"ZQ1_{T['done'][k][0]}"}], "count": 1}},
        "subjects": [{"ref": "course:ZQ1", "code": "ZQ1", "name": "Zero Quant", "prof": "Prof Example", "next_class": cls(first), "later_classes": [cls(later)],
                      "assessments": list(reversed(assess)) if k else assess, "sessions": [{"n": 1, "title": "Opening", "date": T["done"][k][0], "bullets": ["A made-up point"]}],
                      "announcements": [{"posted": "05 Dec", "line": "Welcome", "todo": f"Read by {dm('assess', k)}"}]},
                     {"ref": "course:YW2", "code": "YW2", "name": "Yellow Writing", "prof": "", "next_class": None, "later_classes": [], "assessments": [], "sessions": [], "announcements": []}],
        "due_next": [{"kind": "class", "ref": "course:ZQ1", "at": iso(first, k), "title": "Class: Zero Quant"}, {"kind": "assess", "ref": "assess:ZQ1:sample-quiz", "at": iso("assess", k)}],
        "upcoming": [{"at": iso(first, k), "label": label(first, k), "kind": "class", "ref": "course:ZQ1"}], "term": "Term 9",
    }
    placement = {
        "generated_at": SYNC, "agent": {"status": "Watching 2 roles", "status_level": "ok", "last_check": SYNC}, "kpis": {"open": 2, "closing48": 1},
        "roles": [{"id": "r1qz", "ref": "role:r1qz", "company": "Example Capital", "title": "Analyst", "status": "open", "deadline": iso("closes", k), "deadline_label": f"closes {label('closes', k)}",
                   "closing48": not k, "slot": slot("slot_next"), "new_at": iso("acted", k), "status_changes": [{"at": iso("acted", k), "from": "Applied", "to": "Interview"}]},
                  {"id": "r2qz", "ref": "role:r2qz", "company": "Sample Bank", "title": "Associate", "status": "open", "deadline": iso("due_soon", k), "deadline_label": label("due_soon", k), "closing48": False}],
        "events": [{"ref": "role-deadline:r1qz", "kind": "event", "type": "interview", "at": iso("interview", k), "when": label("interview", k), "when_iso": iso("interview", k), "title": "Interview with Example Capital"}],
        "day": {"date": TODAY, "now": SYNC},
    }
    hrow = lambda t, when, at="": {"title": t["title"], "ref": t["ref"], "priority": t["priority"], "due": (t["due"] or "")[:10], "when": when, "at": at, "list": "Errands"}  # noqa: E731
    by = {t["ref"]: t for t in rows}
    need = {"agent": "guardian", "title": "Call the made-up bank", "priority": "P1", "ref": "task:tk1qz", "at": iso("slot_today", k), "due": iso("due_soon", k), "when": label("slot_today", k),
            "level": "warn" if k else "ok", "why": "Due soon", "pings": [{"id": "e1", "ts": PING}]}
    reg = {"guardian": {"num": 1, "name": "Outlook & Tasks Guardian", "short": "Guardian", "color": "#1e6cff"}, "placement": {"num": 2, "name": "Placement", "short": "Placement", "color": "#ffb02e"},
           "academic": {"num": 3, "name": "Academic Command Center", "short": "Academic", "color": "#eef2fa"}, "equity": {"num": 4, "name": "Equity Intelligence", "short": "Equity", "color": "#7fd6a0"}}
    orchestrator = {
        "version": 1, "generated_at": SYNC, "day": TODAY, "agent": {"status": "Watching 3 of 3 agents", "status_level": "ok", "last_sync": SYNC},
        "agents": [{"id": a, "num": m["num"], "name": m["name"], "short": m["short"], "color": m["color"], "online": True, "status": "Watching", "status_level": "ok", "last_sync": CHECK if a == "guardian" else SYNC, "what": "Watches",
                    "when": "Every 2 min", "page": f"/{a}/", "last_ping": {"ts": PING, "kind": "ping", "title": f"A made-up ping · sent at {T['ping_a'][k][1]}"}, "needs_you": [need] if a == "guardian" else []}
                   for a, m in reg.items() if a != "placement"],
        "needs_you": [need], "spoken_summary": f"Next is the bank at {T['slot_today'][k][1]}.",
        "health": {"agents": [{"id": "guardian", "short": "Guardian", "up": True, "last_check": CHECK}, {"id": "equity", "short": "Equity", "up": True, "last_check": SYNC}],
                   "incidents": [{"key": "down:academic", "title": "Academic is down", "since": iso("ping_d", k)}], "publisher": {"last_push": SYNC}},
        "costs": {"currency": "USD", "today_usd": 0.1, "today_inr": 9.0, "month_usd": 0.5, "month_inr": 44.0},
        "home": {"tasks": {"overdue": [hrow(by["task:tk3qz"], "3 days")], "today": [hrow(by["task:tk1qz"], label("slot_today", k)[6:], iso("slot_today", k)), hrow(by["task:tk2qz"], "Today")],
                           "next": [hrow(by["task:tk6qz"], label("slot_next", k), iso("slot_next", k))], "after_today": True},
                 "mail": [{"received": iso("mail_a", k), "subject": "Subject 0", "sender": "A Person", "preview": "Hello", "important": True, "label": "Reply needed", "priority": "P1", "handled": False, "pinned": False, "ref": "mail:m0"}],
                 "mail_rest": [{"received": iso("mail_b", k), "arrived": ago, "subject": "Subject 3", "sender": "A Person", "preview": "Hi", "important": False, "label": "", "priority": "", "handled": False, "pinned": False, "ref": "mail:m3"}],
                 "mail_other": 1, "academic": [{"title": "Sample quiz", "course": "ZQ1", "due": iso("assess", k), "when": label("assess", k), "ref": "assess:ZQ1:sample-quiz"}],
                 "equity": [{"symbol": "TCS", "name": "TCS", "market": "india", "level": "good", "chg_pct": 3.2, "title": "Up 3.2% today", "ref": "stock:TCS", "ts": PING}], "usd_inr": 88.0},
    }
    stock = {"symbol": "TCS", "name": "TCS", "sector": "IT", "ref": "stock:TCS", "chg_pct": 3.2, "last": 3200.0, "last_date": TODAY,
             "position": {"qty": 7, "avg_cost": 2875.5, "cost_note": "bought in two parts"},
             "news": [{"title": "TCS results beat estimates", "at": NEWS, "source": "Example Daily", "url": "https://news.example/a"}],
             "research": [{"broker": "Sample Broker", "rating": "Buy", "date": "2026-12-11", "source": "Example Daily"}],
             "digest": {"at": iso("ping_b", k), "date": iso("ping_b", k)[:10], "title": "TCS digest", "take": "A made-up take", "sources": [{"title": "A note", "date": "2026-12-11"}]},
             "digest_time": T["ping_b"][k][1], "review": {"at": iso("ping_old", k), "view": "A made-up view", "from": "digest"}}
    equity = {
        "version": 1, "generated_at": SYNC, "agent": {"status": "Watching 1 stock", "status_level": "ok", "last_check": SYNC},
        "markets": {"india": {"name": "India", "open": True, "price_as_of": SYNC, "report_time": T["ping_c"][k][1], "last_brief_at": iso("ping_old", k), "next_brief_at": iso("ping_c", k),
                              "benchmark": {"name": "Nifty 50", "last": 25000.0, "chg_pct": 0.4}, "stocks": [stock],
                              "brief": {"at": iso("ping_old", k), "ref": f"agent:equity:brief:india:{iso('ping_old', k)[:10]}", "headline": "Markets rose", "macro": ["Rates held"], "micro": []}}},
        "pings": [{"at": NEWS, "market": "india", "symbol": "TCS", "title": f"TCS results beat estimates (sent at {T['ping_c'][k][1]})", "why": "Big news", "url": "https://news.example/a", "impact": "positive",
                   "priority": "high", "id": "n1", "sent_at": iso("ping_c", k)},
                  {"at": iso("ping_d", k), "market": "india", "symbol": "TCS", "title": "TCS +3.2% today", "why": "Price moved", "url": "https://news.example/a", "impact": "positive",
                   "priority": "high", "id": "move-1", "sent_at": iso("ping_d", k), "move": True},
                  {"at": iso("ping_old", k), "market": "india", "symbol": "TCS", "title": "An older kind of ping", "why": "", "url": "", "impact": "neutral", "priority": "low", "id": "n0"}],
        "day_alerts": {iso("ping_old", k)[:10]: {"TCS": ["TCS results beat estimates"]}},
        "assets": {"items": [{"symbol": "GOLD", "name": "Gold", "ref": "asset:GOLD", "last": 100.0, "price_date": TODAY,
                              "signal": {"on": True, "rules_on": 2, "of": 3, "since": f"{TODAY}T{T['ping_b'][k][1]}:00+05:30"}}]},      # its ping goes out then
        "held": [{"ref": "stock:TCS", "symbol": "TCS", "title": "Later", "until": iso("ping_old", k)}],
    }
    ev = lambda i, ts, agent, kind, title, **kw: {"id": f"ev{i}qz", "ts": ts, "agent": agent, "kind": kind, "title": title, "detail": "", "channels": [], "outcome": "", "ref": "",  # noqa: E731
                                                  "span": None, "origin": "live", "priority": "", **kw}
    events = [
        ev(1, PING, "guardian", "ping", "Up next: call the bank", detail=f"Up next at {T['slot_today'][k][1]}", channels=["ntfy"], ref="task:tk1qz"),
        ev(2, iso("ping_a", k)[:17] + "20+05:30", "guardian", "block", "Call the made-up bank", ref="task:tk1qz", span=[iso("slot_today", k), iso("slot_today", k, 2)]),
        ev(3, iso("meet_a", k, 2), "guardian", "replan", "Prepare the sample deck", ref="task:tk6qz", span=[iso("slot_next", k), iso("slot_next", k, 2)]),
        ev(4, iso("acted", k), "guardian", "done", "Finished thing", ref="task:tk7qz"),
        ev(5, iso("acted", k)[:17] + "30+05:30", "guardian", "ack", "Call the made-up bank", ref="task:tk1qz", outcome="snoozed"),
        ev(6, iso("ping_b", k), "academic", "ping", f"Due {label('assess', k)}: sample quiz", channels=["ntfy"], ref="assess:ZQ1:sample-quiz"),
        ev(7, iso("ping_c", k), "equity", "ping", f"TCS up 3% after results · sent at {T['ping_c'][k][1]}", detail=f"Rs 3,200, +3.2% vs the previous close (delayed, {T['ping_c'][k][1]} IST)", channels=["ntfy"], ref="stock-news:TCS"),
        ev(8, iso("ping_d", k), "orchestrator", "health", "System check", outcome=f"sent {ago}"),
    ]
    events.sort(key=lambda e: e["ts"])
    return {"registry": reg, "states": {"guardian": guardian, "academic": academic, "placement": placement, "orchestrator": orchestrator, "equity": equity}, "events": events}
