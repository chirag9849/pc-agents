"""The owner's actions from the website (a design rule, _shared/OWNER_ACTIONS.md §4 and §7).

The publisher applies a site tap with  POST http://127.0.0.1:8781/api/owner/act  {ref, action, args}.
Answer: 200 {ok, outcome, detail, title, prefix?} (outcome = the past tense for the ledger ack line, title =
the item's name), 404 {error} for an unknown ref or action, 400 {error} for bad args. The publisher stores
notes, mutes and snoozes in _shared/notes itself and writes the ack line; the Guardian only reads the store.

Refs: task:<id>, mail:<12-hex short id> (what /api/state and the mail pings carry; the full mail table id
works too), and Guardian ping refs (due:<task>:..., start:<task>:..., held:guardian:..., owa-signin-<day>).
Buttons only mark things in this system: nothing here sends, replies to, deletes or moves mail.
Two owner-requested exceptions (2026-11-22): "move" reorders a task (in Google Tasks too, for Google tasks), and
"pin" / "unpin" pin a conversation in his Outlook (the ONE mailbox change allowed; guardian/owamail.py).
Task controls on his page (design note, OWNER_ACTIONS.md section 11): "addtask" (ref task:new), "edittask",
"donetask" {done: true|false} and "movetask" {list}. Nothing deletes a task: marking it done is the way back.
Each is checked here as well as in the site's Worker (the PC page posts straight to this service)."""
from __future__ import annotations

import logging
import re
from datetime import date as _date, datetime, timedelta

from . import order, planner
from .engine import _short, note_date
from .owamail import pinned_view, public_title, sender_org
from .store import conv_of, fingerprint

TASK_ACTIONS = {"done", "snooze", "due", "book", "nobook", "hide", "unhide", "mute", "unmute", "note", "move",
                "edittask", "donetask", "movetask"}
CONTROL_ACTIONS = {"addtask", "edittask", "donetask", "movetask"}   # the page's task controls (section 11)
SAFE_ID = re.compile(r"^[A-Za-z0-9_-]{1,120}$")
REQ_ID = re.compile(r"^[a-z]{6,16}$")
TIME_RX = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
MAX_TITLE, MAX_NOTES = 160, 1000
IST = "+05:30"
MAIL_ACTIONS = {"notimportant", "maketask", "ignoresender", "done", "snooze", "mute", "unmute", "note", "pin", "unpin"}
PING_ACTIONS = {"done", "snooze", "mute", "unmute", "note"}


class Refused(Exception):
    def __init__(self, code: int, msg: str):
        super().__init__(msg)
        self.code = code


def act(g, ref: str, action: str, args: dict | None = None) -> tuple[int, dict]:
    ref, action, args = str(ref or "").strip(), str(action or "").strip().lower(), args or {}
    if not isinstance(args, dict):
        return 400, {"error": "args must be an object"}
    try:
        with g.lock:
            now = g.now_fn()
            if action == "addtask":
                out = _add_task(g, ref, args, now)
            else:
                kind, item = resolve(g, ref)
                if kind == "task":
                    out = _task(g, item, action, args, now)
                elif kind == "mail":
                    out = _mail(g, item, ref, action, args, now)
                else:
                    out = _ping(g, ref, action, args, now)
            if action in CONTROL_ACTIONS:
                _remember(g, action, args, True, out, now)
            g.version += 1
        return 200, dict({"ok": True}, **out)
    except Refused as e:
        if action in CONTROL_ACTIONS:
            with g.lock:
                _remember(g, action, args, False, {"error": str(e)}, g.now_fn())
                g.version += 1
        return e.code, {"error": str(e)}


def resolve(g, ref: str):
    """("task", row) | ("mail", row) | ("ping", None); Refused(404) when it isn't a Guardian item."""
    if ref.startswith("task:"):
        t = g.store.task(ref[5:])
        if not t:
            raise Refused(404, "unknown task")
        return "task", t
    if ref.startswith("mail:"):
        m = g.store.mail_row(ref[5:]) or _pinned_row(g, ref)
        if not m:
            raise Refused(404, "unknown mail")
        return "mail", m
    if ref.startswith(("due:", "start:")):            # a reminder / block ping's key: the task it is about
        t = g.store.task(ref.split(":")[1])
        if not t:
            raise Refused(404, "unknown task")
        return "task", t
    if ref.startswith(("held:guardian:", "owa-signin")):
        return "ping", None
    raise Refused(404, "unknown ref")


def _pinned_row(g, ref: str) -> dict | None:
    """A pinned conversation that was never triaged (only in the pinned section): a mail-row-like dict."""
    raw = list(((g.store.get("mail_pinned") or {}).get("items")) or [])   # also one being unpinned now
    for it in pinned_view(g.store) + raw:
        if it.get("ref") == ref or f"mail:{it.get('id')}" == ref:
            return {"id": it["id"], "conv": it.get("conv") or "", "sender": it.get("from") or "",
                    "subject": it.get("subject") or "", "sender_addr": it.get("addr") or "", "org": it.get("org") or "",
                    "preview": it.get("preview") or "", "received": it.get("received") or "", "when": it.get("when") or "",
                    "link": "https://outlook.cloud.microsoft/mail/", "important": 0, "task_id": None, "priority": "",
                    "deadline": "", "reason": "", "label": "", "how": "pinned", "feedback": "", "pinned_only": True}
    return None


def _until(args: dict, now: datetime) -> datetime:
    """args.until (IST ISO, what the publisher always sends) or args.minutes."""
    if args.get("until"):
        try:
            u = datetime.fromisoformat(str(args["until"]))
        except ValueError:
            raise Refused(400, "until must be an ISO date-time")
        u = u if u.tzinfo else u.replace(tzinfo=now.tzinfo)
    else:
        try:
            mins = int(args.get("minutes") or 60)
        except (TypeError, ValueError):
            raise Refused(400, "minutes must be a number")
        u = now + timedelta(minutes=max(5, mins))
    if u <= now:
        raise Refused(400, "until is in the past")
    return u


def _when(u: datetime, now: datetime) -> str:
    return f"{u:%H:%M}" if u.date() == now.date() else f"{u:%a %d %b %H:%M}"


def _slot_said(t: dict) -> str:
    if not t.get("slot_start"):
        return ""
    s, e = datetime.fromisoformat(t["slot_start"]), datetime.fromisoformat(t["slot_end"])
    return f"{s:%a %d %b %H:%M}-{e:%H:%M}"


# ---------------------------------------------------------------------------------------------- tasks
def _task(g, t: dict, action: str, args: dict, now: datetime) -> dict:
    if action not in TASK_ACTIONS:
        raise Refused(404, f"unknown action for a task: {action}")
    tid, title = t["id"], t["title"]
    base = {"title": title}
    if action in ("mute", "unmute", "note"):
        return dict(base, **_common(g, f"task:{tid}", action, args, now, task=t))
    if action == "edittask":
        return _edit_task(g, t, args, now)
    if action == "donetask":
        return _done_task(g, t, args, now)
    if action == "movetask":
        return _move_task(g, t, args, now)
    if action == "move":                              # design note: his own order (guardian/order.py)
        if "after" not in args:
            raise Refused(400, "move needs args.after: the ref of the task it goes after, or \"\" for the top")
        try:
            detail = order.move(g, t, str(args.get("after") or ""), now)
        except order.MoveRefused as e:
            raise Refused(e.code, str(e))
        return dict(base, outcome="moved", detail=detail)
    if action == "done":
        if t["status"] == "done":
            return dict(base, outcome="done", detail="Already done")
        went = g.complete(t, now, "Done (from the website)")
        # 2026-11-24: say what really happened in Google Tasks (it used to claim "also in Google Tasks" regardless)
        return dict(base, outcome="done", detail="Marked done" + (" (also in Google Tasks)" if went else
                    " here; Google Tasks didn't take it yet, Guardian retries every few minutes and pings you if it "
                    "keeps failing" if went is False else ""))
    if t["status"] == "done" and action not in ("hide", "unhide"):
        raise Refused(409, "the task is already done")
    if action == "snooze":
        u = _until(args, now)
        g.store.update_task(tid, now, snoozed_until=u.isoformat(timespec="seconds"), slot_start=None, slot_end=None)
        req = g.store.get("requested_reminders", {}) or {}      # he snoozed it, so he wants it back then
        req[str(tid)] = u.isoformat(timespec="minutes")
        g.store.put("requested_reminders", req)
        _keep("snooze", f"task:{tid}", u.isoformat(timespec="seconds"), "guardian")   # its pings wait too
        g.store.log(now, "snooze", f"Snoozed until {_when(u, now)} (website): {title[:60]}")
        g._ev(now, "replan", title, f"Snoozed until {_when(u, now)} by you", ref=f"task:{tid}",
              agent=t["agent"] or "guardian")
        g.replan_quiet(now)
        return dict(base, outcome="snoozed", detail=f"Until {_when(u, now)}")
    if action == "due":
        raw = str(args.get("date") if args.get("date") is not None else args.get("due") or "").strip()
        due = None
        if raw:
            try:
                datetime.fromisoformat(raw)
                due = raw
            except ValueError:
                due = note_date(raw, now)
            if not due:
                raise Refused(400, "date must be YYYY-MM-DD, an ISO date-time, '28 Nov' or '28/11'")
        g.store.update_task(tid, now, due=due)
        g.follow_due(t, due)
        said = f"Due {due[:16].replace('T', ' ')}" if due else "Due date cleared"
        # 2026-11-22: also in Google Tasks, else the hourly full read would put the old date back
        went = g.gtask_change(t, "set_due", now, due=due)
        if went:
            said += " (also in Google Tasks)"
        elif went is False:
            said += " (Google Tasks didn't take it yet; Guardian retries until it does)"
        g.store.log(now, "due", f"{said} (website): {title[:60]}")
        g._ev(now, "replan", title, f"{said} by you", ref=f"task:{tid}", agent=t["agent"] or "guardian")
        g.replan_quiet(now)
        return dict(base, outcome="due set" if due else "due cleared", detail=said)
    if action == "book":
        g.store.update_task(tid, now, book=1, nobook=0, hidden=0, snoozed_until=None)
        g.store.log(now, "book", f"Book time (website): {title[:60]}")
        g.replan_quiet(now)
        row = g.store.task(tid)
        slot = _slot_said(row)
        return dict(base, outcome="booked", detail=f"Booked {slot}" if slot else
                    (g.errors.get("calendar") or "No free time found yet; it keeps trying"))
    if action == "nobook":
        g.store.update_task(tid, now, nobook=1, book=0)
        g.store.log(now, "nobook", f"Never book (website): {title[:60]}")
        g.replan_quiet(now)
        note = " (another agent's request still gets its time)" if t["source"] == "agent" else ""
        return dict(base, outcome="unbooked", detail="Won't be put in your calendar" + note)
    if action == "hide":
        g.store.update_task(tid, now, hidden=1)
        g.store.log(now, "hide", f"Hidden (website): {title[:60]}")
        g.replan_quiet(now)
        return dict(base, outcome="hidden", detail="Off your lists, no pings; the Google Task is untouched")
    if action == "unhide":
        g.store.update_task(tid, now, hidden=0)
        g.store.log(now, "unhide", f"Shown again (website): {title[:60]}")
        g.replan_quiet(now)
        return dict(base, outcome="unhidden", detail="Back on your lists")
    raise Refused(404, f"unknown action: {action}")          # pragma: no cover


# ---------------------------------------------------------------------------------------------- task controls
#
def _only(args: dict, name: str, allowed: set):
    for k in args:
        if k not in allowed:
            raise Refused(400, f"{name} does not take {k}")


def _text(v, name: str, limit: int, multiline: bool = False, required: bool = False) -> str:
    if v is None:
        v = ""
    if not isinstance(v, str):
        raise Refused(400, f"{name} must be text")
    v = v.strip() if not multiline else v.replace("\r\n", "\n").strip()
    bad = r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]" if multiline else r"[\x00-\x1f\x7f]"
    if re.search(bad, v):
        raise Refused(400, f"{name} has characters that can't be saved")
    if len(v) > limit:
        raise Refused(400, f"{name} must be at most {limit} characters")
    if required and not v:
        raise Refused(400, f"{name} is required")
    return v


def _day(v, name: str = "date") -> str:
    """"" (none) or a real YYYY-MM-DD."""
    if v is None or v == "":
        return ""
    if not (isinstance(v, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", v)):
        raise Refused(400, f"{name} must be YYYY-MM-DD")
    try:
        d = _date.fromisoformat(v)
    except ValueError:
        raise Refused(400, f"{name} must be a real date (YYYY-MM-DD)")
    if not 2000 <= d.year <= 2100:
        raise Refused(400, f"{name} must be a year between 2000 and 2100")
    return v


def _clock(v) -> str:
    if v is None or v == "":
        return ""
    if not (isinstance(v, str) and TIME_RX.match(v)):
        raise Refused(400, "time must be HH:MM (24 hours)")
    return v


def _due(day: str, clock: str) -> str | None:
    """The stored due: the date alone, or date and time in IST. Google Tasks keeps the date only; the time lives
    here (the sync keeps it while Google's date is the same)."""
    if not day:
        return None
    return f"{day}T{clock}:00{IST}" if clock else day


def _safe(v, name: str) -> str:
    if v is None or v == "":
        return ""
    if not (isinstance(v, str) and SAFE_ID.match(v)):
        raise Refused(400, f"{name} must be an id")
    return v


def _lists(g) -> dict:
    """{id: title} of the Google Tasks lists the page can choose (those Guardian watches)."""
    return {x["id"]: x.get("title") or "" for x in (g.store.get("gtasks_list_info") or []) if isinstance(x, dict) and x.get("id")}


def _remember(g, action: str, args: dict, ok: bool, out: dict, now: datetime) -> None:
    """What became of a page request, by its one-off req id (like Equity's `added`): the page waits for it in
    /api/state `results`. Kept: the last 40."""
    req = args.get("req") if isinstance(args, dict) else None
    if not (isinstance(req, str) and REQ_ID.match(req)):
        return
    rows = [r for r in (g.store.get("task_results", []) or []) if r.get("req") != req][-39:]
    rows.append({"req": req, "at": now.isoformat(timespec="seconds"), "action": action, "ok": ok,
                 "outcome": str(out.get("outcome") or ("refused" if not ok else ""))[:40],
                 "detail": str(out.get("detail") or out.get("error") or "")[:200], "ref": out.get("task_ref") or ""})
    g.store.put("task_results", rows)


def _add_task(g, ref: str, args: dict, now: datetime) -> dict:
    from . import hub
    if ref != "task:new":
        raise Refused(400, "addtask needs ref task:new")
    _only(args, "addtask", {"task", "date", "time", "notes", "list", "parent", "req", "title"})
    title = _text(args.get("task"), "task", MAX_TITLE, required=True)
    day, clock = _day(args.get("date")), _clock(args.get("time"))
    if clock and not day:
        raise Refused(400, "a time needs a date")
    notes = _text(args.get("notes"), "notes", MAX_NOTES, multiline=True)
    lst, parent = _safe(args.get("list"), "list"), _safe(args.get("parent"), "parent")
    google = g._on(g.gtasks)
    p = {"title": title, "notes": notes, "due": _due(day, clock), "via": "site"}
    where = "a task here only (Google Tasks isn't signed in)"
    req = args.get("req")                              # the same tap again (the publisher stops waiting after 60 s
    for r in (g.store.get("task_results", []) or []) if isinstance(req, str) and REQ_ID.match(req) else ():
        if r.get("req") == req and r.get("ok") and r.get("action") == "addtask" and r.get("ref"):   # and resends)
            return {"outcome": r["outcome"], "title": title, "detail": r["detail"], "task_ref": r["ref"]}
    if (lst or parent) and not google:
        raise Refused(409, "Google Tasks isn't signed in, so a list or a parent task can't be used")
    if parent:
        row = g.store.task(parent)
        gid = order.google_id(row) if row else None
        if not row:
            raise Refused(404, "the task to put it under isn't there any more")
        if not gid or not row.get("list_id"):
            raise Refused(409, "Only a task in Google Tasks can have subtasks")
        if row["status"] == "done":
            raise Refused(409, "That task is done; mark it not done first")
        if row.get("parent"):
            raise Refused(409, "Google Tasks has one level of subtasks; pick the task above it")
        if lst and lst != row["list_id"]:
            raise Refused(400, "A subtask stays in its parent's list")
        p.update(list_id=row["list_id"], parent=gid)
        where = f"a subtask of “{row['title'][:50]}” in Google Tasks"
    elif lst:
        names = _lists(g)
        if lst not in names:
            raise Refused(400, "that isn't one of the Google Tasks lists Guardian watches")
        p["list_id"] = lst
        where = f"Google Tasks, list “{names[lst][:50]}”"
    elif google:
        where = "Google Tasks, your default list"
    r = hub.new_task(g, p)
    if not r.get("ok"):
        raise Refused(400, str(r.get("error") or "couldn't add it"))
    due = f" due {day}{' ' + clock if clock else ''}" if day else ""
    said = (f"Added here{due}; Google Tasks didn't take it yet, Guardian retries until it does" if r.get("queued")
            else f"Added in {where}{due}")
    return {"outcome": "task added", "title": r["title"], "detail": said, "task_ref": f"task:{r['task_id']}"}


def _edit_task(g, t: dict, args: dict, now: datetime) -> dict:
    _only(args, "edittask", {"task", "date", "time", "notes", "req", "title"})
    if not ({"task", "date", "time", "notes"} & set(args)):
        raise Refused(400, "edittask needs at least one of task, date, time, notes")
    tid, ch = t["id"], {}
    if "task" in args:
        title = _text(args["task"], "task", MAX_TITLE, required=True)
        if title != t["title"]:
            ch["title"] = title
    if "notes" in args:
        notes = _text(args["notes"], "notes", MAX_NOTES, multiline=True)
        if notes != (t.get("notes") or ""):
            ch["notes"] = notes
    cur = t.get("due") or ""
    cday, cclock = cur[:10], (cur[11:16] if len(cur) > 10 else "")
    day = _day(args["date"]) if "date" in args else cday
    clock = _clock(args["time"]) if "time" in args else cclock
    if not day:
        if clock and "time" in args:
            raise Refused(400, "a time needs a date")
        clock = ""
    due = _due(day, clock)
    if due != (cur or None):
        ch["due"] = due
    base = {"title": ch.get("title") or t["title"]}
    if not ch:
        return dict(base, outcome="no change", detail="Nothing was different")
    fields = dict(ch)
    if "title" in ch:
        fields["fingerprint"] = fingerprint(ch["title"])
    g.store.update_task(tid, now, **fields)
    if "due" in ch:                                    # a reminder he asked for keeps the old time otherwise
        req = g.store.get("requested_reminders", {}) or {}
        if str(tid) in req:
            if ch["due"]:
                req[str(tid)] = ch["due"]
            else:
                req.pop(str(tid), None)
            g.store.put("requested_reminders", req)
    said = ", ".join(k for k in ("title", "notes", "due") if k in ch)
    gch = {k: v for k, v in ch.items() if k != "due"}
    if "due" in ch and (ch["due"] or "")[:10] != cday:  # Google Tasks keeps the date only
        gch["due"] = (ch["due"] or "")[:10] or None
    went = g.gtask_change(t, "edit", now, **gch) if gch else None
    tail = (" (also in Google Tasks)" if went else " (Google Tasks didn't take it yet; Guardian retries until it does)"
            if went is False else "")
    g.store.log(now, "edit", f"Edited {said} (website): {base['title'][:60]}")
    g._ev(now, "replan", base["title"], f"Edited by you: {said}", ref=f"task:{tid}", agent=t["agent"] or "guardian")
    g.replan_quiet(now)
    return dict(base, outcome="edited", detail=f"Changed {said}{tail}")


def _done_task(g, t: dict, args: dict, now: datetime) -> dict:
    _only(args, "donetask", {"done", "req", "title"})
    want = args.get("done")
    if not isinstance(want, bool):
        raise Refused(400, "donetask needs done: true or false")
    if want:
        return _task(g, t, "done", {}, now)
    tid, base = t["id"], {"title": t["title"]}
    if t["status"] != "done":
        return dict(base, outcome="not done", detail="It was already open")
    g.store.update_task(tid, now, status="open", done_at=None)
    went = g.gtask_change(t, "reopen", now)
    g.store.log(now, "reopen", f"Marked not done (website): {t['title'][:60]}")
    g._ev(now, "replan", t["title"], "Marked not done by you", ref=f"task:{tid}", agent=t["agent"] or "guardian")
    g.replan_quiet(now)
    return dict(base, outcome="not done", detail="Back on your list" + (" (also in Google Tasks)" if went else
                " here; Google Tasks didn't take it yet, Guardian retries until it does" if went is False else ""))


def _move_task(g, t: dict, args: dict, now: datetime) -> dict:
    """To another Google Tasks list. Never deletes or copies: Google's own move, or a refusal."""
    _only(args, "movetask", {"list", "req", "title"})
    dst = _safe(args.get("list"), "list")
    if not dst:
        raise Refused(400, "movetask needs list")
    base = {"title": t["title"]}
    names = _lists(g)
    if dst not in names:
        raise Refused(400, "that isn't one of the Google Tasks lists Guardian watches")
    if t["source"] != "gtasks" or not t.get("list_id"):
        raise Refused(409, "Only a task that lives in Google Tasks can change list here")
    if t["status"] == "done":
        raise Refused(409, "It is done; mark it not done first")
    if t["list_id"] == dst:
        return dict(base, outcome="moved", detail=f"Already in “{names[dst][:50]}”")
    if not g._on(g.gtasks):
        raise Refused(409, "Google Tasks isn't signed in")
    gid = t["source_id"]
    if any((r.get("parent") or "") == gid for r in g.store.tasks("status != 'done'")):
        raise Refused(409, "It has subtasks, and Google Tasks would leave them behind; finish or move them first")
    try:
        new = g.gtasks.move_to_list(t["list_id"], gid, dst, copy_fallback=False)
    except Exception as e:  # noqa: BLE001
        msg = str(e)
        raise Refused(409 if any(f": {c} " in msg for c in ("400", "403", "404", "409")) else 503,
                      f"Google Tasks didn't take the move: {msg[:160]}")
    f = dict(list_id=dst, parent=None, position=None)
    if new and new != gid:
        f["source_id"] = new
    g.store.update_task(t["id"], now, **f)
    g.store.put("gtasks_full_at", None)                # the next sync reads every task again (new place)
    g.store.log(now, "move", f"Moved to list “{names[dst][:50]}” (website): {t['title'][:60]}")
    g._ev(now, "replan", t["title"], f"Moved to “{names[dst][:50]}” by you", ref=f"task:{t['id']}", agent=t["agent"] or "guardian")
    return dict(base, outcome="moved", detail=f"Moved to “{names[dst][:50]}” (also in Google Tasks)")


# ---------------------------------------------------------------------------------------------- mail
def _mail(g, m: dict, ref: str, action: str, args: dict, now: datetime) -> dict:
    if action not in MAIL_ACTIONS:
        raise Refused(404, f"unknown action for a mail: {action}")
    ref = f"mail:{_short(m['id'])}"
    org = m.get("org") or ""
    base = {"title": public_title(org)}                # the ledger is public: never the subject (2026-11-21)
    if action in ("mute", "unmute", "note", "snooze"):
        return dict(base, **_common(g, ref, action, args, now))
    if action in ("pin", "unpin"):
        return dict(base, **_pin(g, m, ref, action == "pin", now))
    if action == "done":
        g.store.update_mail(m["id"], feedback=m.get("feedback") or "handled")
        return dict(base, outcome="done", detail="Marked handled")
    if action == "notimportant":
        return dict(base, **_not_important(g, m, ref, now))
    if action == "maketask":
        if m.get("task_id"):
            t = g.store.task(m["task_id"])
            if t and t["status"] != "done":
                return dict(base, outcome="task made", detail="Already a task: " + t["title"][:60], title=t["title"])
        title = (args.get("title") or f"Email: {m['subject'] or '(no subject)'}")[:80]
        row, _ = g.store.upsert_task(now, "outlook", m["id"], title=title, priority=m.get("priority") or "P2",
                                     due=m.get("deadline") or None, why=m.get("reason") or "Made a task by you",
                                     link=m.get("link") or "", mail_id=m["id"], status="open", hidden=0)
        g.store.update_mail(m["id"], task_id=row["id"], important=1, feedback="made a task")
        g.store.log(now, "task", f"From an email{' (' + org + ')' if org else ''}, by you: {title[:60]}")
        g._ev(now, "task", title, f"From an email{' (' + org + ')' if org else ''}, made a task by you",
              ref=f"task:{row['id']}")
        g._mirror(row, now)
        g.replan_quiet(now)
        return dict(base, outcome="task made", detail=title, task_ref=f"task:{row['id']}")
    if action == "ignoresender":
        addr = (m.get("sender_addr") or "").strip().lower()
        key = addr or (f"name:{(m.get('sender') or '').strip().lower()}" if m.get("sender") else "")
        if not key or key == "name:?":
            raise Refused(400, "this mail has no sender to ignore")
        ign = g.store.get("ignored_senders", []) or []
        if key not in ign:
            ign.append(key)
            g.store.put("ignored_senders", ign)
        g.store.update_mail(m["id"], feedback="sender ignored")
        _learn(g, m, ref, "sender ignored", now)
        g.store.log(now, "mail", f"Ignoring a sender{' (' + org + ')' if org else ''} from now on")
        return dict(base, outcome="sender ignored", detail="Future mail from this sender is never important"
                    + ("" if addr else " (matched by name: no address was read)"))
    raise Refused(404, f"unknown action: {action}")          # pragma: no cover


def _pin(g, m: dict, ref: str, want: bool, now: datetime) -> dict:
    """Pin / unpin the conversation in his Outlook. Answers at once; the bridge job runs off
    this thread, the page shows the wanted state now and the next Outlook read confirms it (a failed job is logged
    and the page goes back)."""
    owa = getattr(g, "owa", None)
    if owa is None or not getattr(owa, "can_pin", lambda: False)():
        raise Refused(409, "Pinning works through the Outlook read in your browser, which isn't set up")
    conv = m.get("conv") or conv_of(m.get("id"))
    if not conv:
        raise Refused(409, "This email can't be pinned from here (no Outlook conversation id)")
    rec = m.get("received") or ""
    try:
        when = datetime.fromisoformat(rec).strftime("%d %b") if rec else ""
    except ValueError:
        when = ""
    org = m.get("org") or sender_org(m.get("sender") or "", m.get("sender_addr") or "")
    item = {"ref": ref, "id": m["id"], "conv": conv, "from": m.get("sender") or "", "addr": m.get("sender_addr") or "",
            "subject": m.get("subject") or "(no subject)", "preview": (m.get("preview") or "")[:600],
            "when": m.get("when") or when, "received": rec, "box": "", "org": org, "pinned": True}
    owa.pin(conv, want, item)
    word = "pinned" if want else "unpinned"
    return {"outcome": word, "detail": f"{word.title()} in Outlook in the background; the next mail read confirms it"}


def _not_important(g, m: dict, ref: str, now: datetime) -> dict:
    """Mark a mail not important and undo what it caused: a task made from it is closed (block removed,
    its Google Tasks mirror completed); a merge into an older task is undone when the old values were kept."""
    said = []
    g.store.update_mail(m["id"], important=0, feedback="not important")
    tid = m.get("task_id")
    t = g.store.task(tid) if tid else None
    if t and t["source"] == "outlook" and t["source_id"] == m["id"]:
        if t["status"] != "done":
            g._finish(t, now, "Email marked not important", quiet=True)
            g.gtask_change(t, "complete", now)        # queued and retried if Google doesn't take it
            said.append("closed the task it made")
    elif t:
        undo = g.store.get("merge_undo", {}) or {}
        old = undo.pop(m["id"], None)
        if old and t["status"] != "done":
            g.store.update_task(t["id"], now, **{k: old[k] for k in ("priority", "due", "mail_id", "why", "link")})
            g.store.put("merge_undo", undo)
            said.append("undid its merge into an older task")
            g.replan_quiet(now)
        elif t["status"] != "done":
            said.append("the task it merged into was left as is (merged before undo was kept)")
    if tid:
        g.store.update_mail(m["id"], task_id=None)
    _learn(g, m, ref, "not important", now)
    org = m.get("org") or ""
    g.store.log(now, "mail", f"Marked not important{' (' + org + ')' if org else ''}"
                + (f": {', '.join(said)}" if said else ""))
    return {"outcome": "not important", "detail": "Marked not important" + (f"; {', '.join(said)}" if said else "")}


def _learn(g, m: dict, ref: str, verdict: str, now: datetime):
    """What the learning module reads about mail triage (_shared/learn): the owner's verdict next to what
    triage said. Kept in the Guardian's own store (kv mail_feedback, last 300) and in the publisher's ack line
    (same ref as the mail's ledger line)."""
    fb = g.store.get("mail_feedback", []) or []
    fb.append({"at": now.isoformat(timespec="seconds"), "ref": ref, "verdict": verdict, "org": m.get("org") or "",
               "sender_addr": (m.get("sender_addr") or "").lower(), "label": m.get("label") or "",
               "priority": m.get("priority") or "", "was_important": bool(m.get("important")), "how": m.get("how") or ""})
    g.store.put("mail_feedback", fb[-300:])


# ---------------------------------------------------------------------------------------------- pings / universal
def _ping(g, ref: str, action: str, args: dict, now: datetime) -> dict:
    if action not in PING_ACTIONS:
        raise Refused(404, f"unknown action for a ping: {action}")
    if action == "done":
        return {"outcome": "done", "detail": "Marked handled"}
    return _common(g, ref, action, args, now)


def _store():
    """_shared/notes/notes.py (engine imports it), or None."""
    from . import engine
    return engine._notes


def _keep(fn: str, *a) -> None:
    """Write to the shared notes store (2026-11-22): the PC page posts straight to this agent, with no publisher
    in between, so the Guardian stores notes, mutes and snoozes itself, like agentlive does for the other agents.
    The publisher writes them too on the website path; the writes are idempotent, so twice is fine."""
    n = _store()
    if n is None:
        return
    try:
        getattr(n, fn)(*a)
    except Exception:                                 # a store problem never fails the action
        import logging
        logging.getLogger("guardian.owner").warning("notes %s failed", fn, exc_info=True)


def _covering_mutes(ref: str, task: dict | None) -> list[str]:
    """The ref itself and every stored mute prefix that covers it (so "unmute" really turns pings back on)."""
    out = [ref]
    p = _similar(ref, task)
    if p:
        out.append(p)
    n = _store()
    try:
        for m in (n._load().get("mutes") or {}) if n is not None and hasattr(n, "_load") else ():
            if m.endswith((":", "*")) and ref.startswith(m.rstrip("*")) and m not in out:
                out.append(m)
    except Exception:
        pass
    return out


def _common(g, ref: str, action: str, args: dict, now: datetime, task: dict | None = None) -> dict:
    """Universal actions. They are stored in _shared/notes here (the PC page has no publisher in between; the
    publisher also stores them on the website path, idempotently, §3, §7): mute "similar" names the prefix to
    store, a note is obeyed at once (§5)."""
    if action == "snooze":
        u = _until(args, now)
        _keep("snooze", ref, u.isoformat(timespec="seconds"), "guardian")
        return {"outcome": "snoozed", "detail": f"No pings about it until {_when(u, now)}"}
    if action == "mute":
        if str(args.get("scope") or "this") != "similar":
            _keep("mute", ref, "guardian")
            return {"outcome": "muted", "detail": "No more pings about this"}
        prefix = _similar(ref, task)
        _keep("mute", prefix or ref, "guardian")
        out = {"outcome": "muted", "detail": "No more pings like this" if prefix else "No more pings about this"}
        return dict(out, prefix=prefix) if prefix else out
    if action == "unmute":
        for m in _covering_mutes(ref, task):
            _keep("unmute", m)
        return {"outcome": "unmuted", "detail": "Pings are back on"}
    if action == "note":
        text = str(args.get("text") or "")
        _keep("note", ref, text, "guardian")           # empty text deletes it
        did = g.obey_note(task, text, now) if task and text else ""
        if task and text:                             # applied now: the cycle doesn't apply it again
            applied = g.store.get("notes_applied", {}) or {}
            applied[f"task:{task['id']}"] = text.strip()
            g.store.put("notes_applied", applied)
        if not text.strip():
            return {"outcome": "noted", "detail": "Note removed"}
        return {"outcome": "noted", "detail": {"done": "Your note closed the task", "hidden": "Your note hid the task",
                                               "due": "Your note set the due date"}.get(did, "Saved; read with the item")}
    raise Refused(404, f"unknown action: {action}")


def _similar(ref: str, task: dict | None) -> str | None:
    """The prefix for "stop pinging me about things like this" (OWNER_ACTIONS.md §7.4)."""
    if task:
        return f"due:{task['id']}:"                   # every reminder about this task (their keys)
    if ref.startswith("owa-signin"):
        return "owa-signin*"                          # "Outlook needs you to sign in again", every day
    if ref.startswith("held:guardian:"):
        return "held:guardian:"
    return None
