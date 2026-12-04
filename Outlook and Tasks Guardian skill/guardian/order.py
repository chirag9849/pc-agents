"""Task order: the order the owner put his tasks in (design note: "the order in which I have put the things
also matters").

Every task gets one sortable `position` string in /api/state (plain string compare, ascending):
  - a Google task (source gtasks, or an Outlook task mirrored to Google Tasks): "a<list rank>.<Google position>",
    a subtask "a<list rank>.<parent's position>.<own position>" (right under its parent). Lists in Google's own
    list order; Google's position is its zero-padded sort key, so string order = his order in Google Tasks.
  - any other task (agent blocks, flagged mail, mail tasks not mirrored): "z<created>" (after the Google tasks),
    until he moves one; then "<position of the task it was moved after>~<tie-break>" (or "0~<tie-break>" for the
    top), so it stays right after that task even when that task moves later. "~" sorts after "." and digits, so
    it comes after that task's subtasks too.

Moving ("move" {after: ref | ""}): a Google task is moved in Google Tasks itself (tasks.move, previous = the Google
task it goes after, in the SAME list; another list = 409); the next sync confirms. Any other task stores its anchor
locally. Tasks that were anchored to the moved task stay where they were (re-anchored to its old neighbour)."""
from __future__ import annotations

import time
from datetime import datetime

TOP = "^"                                   # anchor of a local task moved to the very top


class MoveRefused(Exception):
    def __init__(self, code: int, msg: str):
        super().__init__(msg)
        self.code = code


def google_id(t: dict) -> str | None:
    """The Google Tasks id of a task: its own (source gtasks) or its mirror's; None for a local-only task."""
    if t.get("source") == "gtasks":
        return t.get("source_id") or None
    return t.get("gtask_id") or None


def keys(rows: list[dict], list_order: list[str] | None) -> dict[str, str]:
    """{task id: position string} for every row (see the module doc)."""
    by_id = {t["id"]: t for t in rows}
    by_gid = {google_id(t): t for t in rows if google_id(t)}
    rank = {lid: i for i, lid in enumerate(list_order or [])}
    memo: dict[str, str] = {}

    def prefix(t):
        lid = t.get("list_id") or ""
        return f"a{rank[lid]:03d}" if lid in rank else f"a999{lid}"

    def local_default(t):
        return "z" + (t.get("created") or "")

    def key(t, seen):
        tid = t["id"]
        if tid in memo:
            return memo[tid]
        if google_id(t):
            pos = t.get("position") or ""
            if not pos:
                k = f"{prefix(t)}.~{t.get('created') or ''}"       # not synced with positions yet: end of its list
            else:
                par = by_gid.get(t.get("parent") or "")
                k = f"{prefix(t)}.{par.get('position')}.{pos}" if par is not None and par.get("position") \
                    else f"{prefix(t)}.{pos}"
        else:
            anchor = t.get("anchor") or ""
            tie = t.get("position") or ""
            if not anchor:
                k = local_default(t)
            elif anchor == TOP:
                k = "0~" + tie
            else:
                a = by_id.get(anchor)
                if a is None or anchor in seen:                     # gone, or a loop: back to the default place
                    k = local_default(t)
                else:
                    k = key(a, seen | {tid}) + "~" + tie
        memo[tid] = k
        return k

    return {t["id"]: key(t, frozenset()) for t in rows}


def _tie() -> str:
    """Later moves sort first among tasks moved after the same task (the newest move lands right after it)."""
    return f"{10 ** 13 - int(time.time() * 1000):013d}"


def move(g, t: dict, after_ref: str, now: datetime) -> str:
    """Move task t right after the task `after_ref` ("task:<id>", a bare id, or "" for the top). Returns the
    detail line. Raises MoveRefused(code, plain message)."""
    st = g.store
    after_id = str(after_ref or "").strip()
    after_id = after_id[5:] if after_id.startswith("task:") else after_id
    after = None
    if after_id:
        after = st.task(after_id)
        if not after:
            raise MoveRefused(404, "the task to put it after isn't there any more")
        if after["id"] == t["id"]:
            raise MoveRefused(400, "a task can't go after itself")
    rows = st.tasks()
    order = keys(rows, st.get("gtasks_lists", []) or [])
    _release_followers(st, t, rows, order, now)
    if google_id(t) and t.get("list_id"):
        detail = _move_google(g, t, after, rows, order, now)
    else:
        st.update_task(t["id"], now, anchor=after["id"] if after else TOP, position=_tie())
        detail = f"Moved after “{after['title'][:60]}”" if after else "Moved to the top"
    st.log(now, "move", f"{detail} (website): {t['title'][:60]}")
    return detail


def _release_followers(st, t: dict, rows: list[dict], order: dict, now: datetime):
    """Local tasks anchored right after t stay where they are: they take the task before t as their anchor."""
    followers = [r for r in rows if not google_id(r) and r.get("anchor") == t["id"]]
    if not followers:
        return
    fset = {r["id"] for r in followers} | {t["id"]}
    before = [r for r in rows if r["id"] not in fset and order[r["id"]] < order[t["id"]]]
    prev = max(before, key=lambda r: order[r["id"]]) if before else None
    for r in followers:
        st.update_task(r["id"], now, anchor=prev["id"] if prev else TOP)


def _move_google(g, t: dict, after: dict | None, rows: list[dict], order: dict, now: datetime) -> str:
    if not g._on(g.gtasks):
        raise MoveRefused(409, "Google Tasks isn't connected, so its order can't change from here")
    lid, gid, parent = t["list_id"], google_id(t), t.get("parent") or None
    shown = after
    if after is not None and not (google_id(after) and after.get("list_id")):
        # a local task: go after the nearest Google task of the same list above it (or to the top of the list)
        above = [r for r in rows if r["id"] != t["id"] and google_id(r) and r.get("list_id") == lid
                 and order[r["id"]] < order[after["id"]]]
        after = max(above, key=lambda r: order[r["id"]]) if above else None
    previous = None
    if after is not None:
        if after.get("list_id") != lid:
            raise MoveRefused(409, "Tasks only move within their own Google Tasks list; that task is in another list")
        agid, apar = google_id(after), after.get("parent") or None
        if parent:                                         # a subtask stays under its parent
            if agid == parent:
                previous = None
            elif apar == parent:
                previous = agid
            else:
                raise MoveRefused(409, "A subtask only moves among its parent's subtasks")
        else:
            previous = apar or agid                        # after a subtask = after its parent's whole block
    try:
        res = g.gtasks.move(lid, gid, previous=previous, parent=parent)
    except Exception as e:
        msg = str(e)
        code = 409 if any(f": {c}" in msg for c in ("400", "403", "404", "409")) else 503
        raise MoveRefused(code, f"Google Tasks didn't take the move: {msg[:160]}")
    res = res or {}
    g.store.update_task(t["id"], now, position=res.get("position") or t.get("position"),
                        parent=res.get("parent") or None)
    g.store.put("gtasks_full_at", None)                    # next sync reads every task again (others may renumber)
    if shown is None:
        return "Moved to the top" + (" of its parent's subtasks" if parent else " of its Google Tasks list")
    return f"Moved after “{shown['title'][:60]}” (also in Google Tasks)"
