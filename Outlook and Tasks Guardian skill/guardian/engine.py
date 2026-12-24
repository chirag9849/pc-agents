"""One Guardian cycle: Google Tasks -> Outlook mail (Claude triage) -> flagged mail ->
Outlook calendar -> estimates -> plan -> calendar blocks -> notifications. Runs every
poll_seconds; any source that's down is skipped and shown on the dashboard, never fatal."""
from __future__ import annotations

import hashlib
import logging
import re
import sys
import collections
import threading
from datetime import datetime, timedelta

from . import SHARED, hub, notify, planner
from .gtasks import refused, same_words
from .owamail import public_title, sender_org
from .store import Store, conv_of

log = logging.getLogger("guardian.engine")
sys.path.insert(0, str(SHARED / "ledger"))
try:                                      # the shared ledger the orchestrator's day dial reads
    import ledger as _ledger
except ImportError:                       # pragma: no cover
    _ledger = None
sys.path.insert(0, str(SHARED / "notes"))
try:                                      # the owner's notes, mutes and snoozes from the website
    import notes as _notes
except ImportError:                       # pragma: no cover
    _notes = None
sys.path.insert(0, str(SHARED / "flow"))
try:                                      # flow counters for the flow watchdog: nothing happens unless it is switched on
    import flow as _flow
except ImportError:                       # pragma: no cover
    _flow = None

NOTE_WORDS = "The owner's own note about this item. Follow it: it overrides what the item itself says."


def owner_note_block(text: str, about: str = "") -> str:
    """One <owner_note> block (OWNER_ACTIONS.md §5). The note is the owner's words (trusted); tags inside
    it are dropped so it can't close the block early."""
    text = (text or "").replace("<owner_note>", "").replace("</owner_note>", "").strip()
    head = f' about="{about}"' if about else ""
    return f"<owner_note{head}>\n{NOTE_WORDS}\n{text}\n</owner_note>"


class Guardian:
    def __init__(self, cfg, store: Store, outlook, gtasks, triage, now_fn, dry: bool = False):
        self.cfg, self.store, self.outlook, self.gtasks, self.triage = cfg, store, outlook, gtasks, triage
        self.now_fn, self.dry = now_fn, dry
        # demo / dry runs: the day dial reads these, in memory only (never the shared ledger); capped for a long demo
        self.demo_events: collections.deque = collections.deque(maxlen=1000)
        self._demo_n = 0
        self.lock = threading.RLock()
        # Small lock for the ping bookkeeping (sent keys, held and snoozed lists). A ping request takes only this,
        # never `lock`, so it does not wait for a cycle (2026-12-04). Holders of it never take `lock`.
        self.notify_lock = threading.RLock()
        self.sender = None                      # outbox.Sender once the service runs; None = deliver inline (tests, demo)
        self.busy_cache: list[dict] = []
        self.errors: dict[str, str] = {}
        self.sent_log: list[dict] = []          # what fired (dry runs keep it for the demo)
        self.version = 0
        self.gcal = None                        # Google Calendar, used until Outlook is approved
        self.owa = None                         # Outlook mail through his Brave, until Graph is approved

    # ------------------------------------------------------------------ calendar choice
    def cal(self):
        """Outlook when linked (owner's choice), else Google Calendar (interim), else None."""
        if self._on(self.outlook):
            return self.outlook
        if self._on(self.gcal):
            return self.gcal
        return None

    def cal_name(self):
        c = self.cal()
        return None if c is None else ("outlook" if c is self.outlook else "google")

    def _cal_by_name(self, name):
        return {"outlook": self.outlook, "google": self.gcal}.get(name or "outlook")

    # ------------------------------------------------------------------ cycle
    def cycle(self) -> None:
        with self.lock:
            now = self.now_fn()
            self.errors = {}
            self._step("google", self.flush_gtasks_outbox, now)   # queued website changes first (2026-11-24)
            self._step("google", self.sync_gtasks, now)
            self._step("google", self.move_agent_tasks, now)     # agent-made tasks live in their own list
            self._step("google", self.gtasks_health, now)
            self._step("outlook", self.sync_mail, now)
            if self.cfg["outlook"]["watch_flagged"]:
                self._step("outlook", self.sync_flagged, now)
            self._step("notes", self.apply_notes, now)
            self._step("calendar", self.load_busy, now)
            self._step("claude", self.estimate_missing, now)
            self._step("calendar", self.replan, now)
            self._step("notify", self.notifications, now)
            if not self.dry and _ledger is not None:
                # Today's Markdown log catches up with lines whose time has come
                # (showcase.py writes the evening ahead; ledger.shown hides the rest).
                self._step("ledger", lambda n: _ledger.render_day(n.date().isoformat()), now)
            self.store.put("last_sync", now.isoformat(timespec="seconds"))
            self.version += 1

    def _step(self, name, fn, now):
        try:
            fn(now)
        except Exception as e:                    # one source failing never stops the rest
            log.warning("%s failed: %s", name, e, exc_info=log.isEnabledFor(logging.DEBUG))
            self.errors.setdefault(name, str(e)[:200])

    def _flow(self, stage: str, n: int = 1, part: str = ""):
        """One count for the flow watchdog (_shared/flow). Off by default; never in demo / dry runs."""
        if _flow is not None and not self.dry:
            _flow.tick("guardian", stage, n, part)

    def _ev(self, now, kind, title, detail="", channels=(), outcome="", ref="", span=None, agent="guardian", **extra):
        """One line in the shared ledger (never in demo / dry runs). Work done for another
        agent (its blocks, its pings) is logged under that agent's id."""
        if self.dry:                              # demo / dry run: kept in memory for the demo dial only
            if _ledger is not None:
                self._demo_n += 1
                self.demo_events.append({"id": f"demo{self._demo_n}", "ts": _ledger._iso(now), "agent": agent or "guardian",
                    "kind": kind, "title": title, "detail": detail, "channels": list(channels), "outcome": outcome,
                    "ref": ref, "span": [_ledger._iso(span[0]), _ledger._iso(span[1])] if span else None, "origin": "demo",
                    **{k: v for k, v in extra.items() if v not in (None, "")}})
            return
        if _ledger is None:
            return
        self._flow("ev", 1, kind)
        try:
            _ledger.record(agent or "guardian", kind, title, detail, channels, outcome, ref, ts=now, span=span, **extra)
        except Exception:
            log.warning("ledger write failed", exc_info=True)

    def _on(self, src) -> bool:
        try:
            return src is not None and src.connected()
        except Exception:
            return False

    # ------------------------------------------------------------------ sources
    def sync_gtasks(self, now):
        if not self._on(self.gtasks):
            self.errors.setdefault("google", "Google Tasks isn't signed in")
            return
        since = self.store.get("gtasks_since")
        # Task order: reordering in Google Tasks may not change a task's `updated`, so every
        # hour (and right after a move from the website) every task is read again for its position.
        full = self.store.get("gtasks_full_at")
        try:
            full_due = not full or now - datetime.fromisoformat(full) >= timedelta(minutes=60)
        except ValueError:
            full_due = True
        items = self.gtasks.tasks(None if full_due or not since else datetime.fromisoformat(since) - timedelta(minutes=5))
        self.store.put("gtasks_ok_at", now.isoformat(timespec="seconds"))     # Google answered (gtasks_health)
        order = getattr(self.gtasks, "list_order", None)
        if isinstance(order, list) and order:
            self.store.put("gtasks_lists", order)
            titles = getattr(self.gtasks, "list_titles", None)
            if isinstance(titles, dict) and titles:        # the lists he can choose on the page (2026-12-13)
                self.store.put("gtasks_list_info", [{"id": i, "title": str(titles.get(i) or "")[:80]} for i in order])
        mirrors = {t["gtask_id"]: t for t in self.store.tasks("gtask_id IS NOT NULL")}
        # a "Not done" from the page that Google hasn't taken yet: its old "completed" must not close the task again
        reopening = {x["gid"] for x in (self.store.get("gtasks_outbox", []) or []) if x.get("op") == "reopen"}
        box = self.store.get("gtasks_outbox", []) or []
        closing = {x["gid"] for x in box if x.get("op") == "complete"}
        editing = {x["gid"] for x in box if x.get("op") in ("edit", "set_due")}   # his newer words wait for Google
        adding = [x.get("args") or {} for x in box if x.get("op") == "add"]
        if full_due and since:
            self._follow_moves(items, now)
        for g in items:
            pos = {k: g[k] or None for k in ("position", "parent") if k in g}
            if g["id"] in mirrors:                    # a task we mirrored from Outlook
                m = mirrors[g["id"]]
                if pos and any((m.get(k) or None) != v for k, v in pos.items()):
                    self.store.update_task(m["id"], now, **pos)
                if (g["done"] or g["deleted"]) and m["status"] != "done" and g["id"] not in reopening:
                    self._finish(m, now, "Done in Google Tasks")
                elif not g["done"] and m["status"] == "done" and g["id"] not in closing:
                    self._reopened(m, g, now)
                continue
            if g["deleted"]:
                row = self.store.tasks("source='gtasks' AND source_id=?", (g["id"],))
                if row and row[0]["status"] != "done":
                    self._finish(row[0], now, "Deleted in Google Tasks", quiet=True)
                continue
            fields = dict(list_id=g["list_id"], title=g["title"], notes=g["notes"], due=g["due"], link=g["link"], **pos)
            prev = self.store.tasks("source='gtasks' AND source_id=?", (g["id"],))
            if not prev and any(same_words(g["title"], g["notes"], a.get("title"), a.get("notes")) for a in adding):
                continue                              # maybe an add whose answer was lost: flush_gtasks_outbox decides
            if prev and g["id"] in editing:
                fields = dict(list_id=g["list_id"], link=g["link"], **pos)
            elif prev and prev[0]["due"] and len(prev[0]["due"]) > 10 and g["due"] == prev[0]["due"][:10]:
                fields["due"] = prev[0]["due"]        # Google keeps dates only; keep the time a mail gave
            row, created = self.store.upsert_task(now, "gtasks", g["id"], **fields)
            if prev and "due" in fields:
                self.follow_due(prev[0], fields["due"])
            if not g["done"] and row["status"] == "done" and g["id"] not in closing:
                self._reopened(row, g, now)
            elif g["done"] and row["status"] != "done" and g["id"] not in reopening:
                # an old finished task first seen by the hourly full read: stored as done, no "done" line today
                self._finish(row, now, "Done in Google Tasks", quiet=created and full_due and bool(since))
            elif created and not g["done"]:
                self.store.log(now, "task", f"New from Google Tasks ({g['list']}): {g['title']}")
                self._ev(now, "task", g["title"], f"Picked up from Google Tasks ({g['list']})", ref=f"task:{row['id']}")
        self.store.put("gtasks_since", now.isoformat(timespec="seconds"))
        if full_due and since:
            self._close_deleted({g["id"] for g in items}, now)
        if full_due or not since:
            self.store.put("gtasks_full_at", now.isoformat(timespec="seconds"))

    def _reopened(self, t: dict, g: dict, now):
        """He un-ticked it in Google Tasks after it was done here: open again (until 2026-12-22 it stayed done)."""
        if not _later(g.get("updated"), t["done_at"]):
            return
        self.store.update_task(t["id"], now, status="open", done_at=None)
        self.store.log(now, "reopen", f"Not done after all in Google Tasks: {t['title'][:60]}")
        self._ev(now, "replan", t["title"], "Marked not done in Google Tasks", ref=f"task:{t['id']}", agent=t["agent"] or "guardian")

    def _missing(self, have: set[str]) -> list[dict]:
        """Open tasks that live in a watched Google list but weren't in a full read of those lists."""
        watched = set(getattr(self.gtasks, "list_order", None) or [])
        if not watched:
            return []
        if not self.cfg["google"]["lists"]:           # every list is watched: a list that vanished took its tasks along
            watched |= {t["list_id"] for t in self.store.tasks("status!='done' AND list_id IS NOT NULL")}
        return [t for t in self.store.tasks("status!='done' AND (source='gtasks' OR gtask_id IS NOT NULL)")
                if self._gref(t)[1] not in have and (t["list_id"] or "@default") in watched]

    def _follow_moves(self, items: list[dict], now):
        """A task that got a new id when it changed list keeps its row here (priority, time, reminder, booking)
        instead of being closed and picked up again as a new one (2026-12-22)."""
        fresh = [g for g in items if not g["done"] and not g["deleted"]
                 and not self.store.tasks("source_id=? OR gtask_id=?", (g["id"], g["id"]))]
        for t in self._missing({g["id"] for g in items}) if fresh else ():
            hit = [g for g in fresh if g["list_id"] != t["list_id"]
                   and same_words(g["title"], g["notes"] if t["source"] == "gtasks" else "", t["title"],
                                  t["notes"] if t["source"] == "gtasks" else "")]
            if len(hit) != 1 or not self.gtasks.gone(*self._gref(t)):
                continue
            fresh.remove(hit[0])
            self.store.update_task(t["id"], now, list_id=hit[0]["list_id"],
                                   **{"source_id" if t["source"] == "gtasks" else "gtask_id": hit[0]["id"]})

    def _close_deleted(self, have: set[str], now):
        """Tasks he deleted in Google Tasks are closed here too. Google leaves them out of its lists, so until
        2026-12-22 they stayed open here for good. Each one is looked up by its id first; no answer closes nothing."""
        if not hasattr(self.gtasks, "gone"):
            return
        for t in self._missing(have):
            if self.gtasks.gone(*self._gref(t)):
                self._finish(t, now, "Deleted in Google Tasks", quiet=True)

    def follow_due(self, t: dict, due: str | None):
        """A reminder he asked for on a task's own date moves when that date moves (one he snoozed to another time
        stays)."""
        req = self.store.get("requested_reminders", {}) or {}
        tid = str(t["id"])
        if tid not in req or req[tid] != t["due"] or req[tid] == due:
            return
        if due:
            req[tid] = due
        else:
            req.pop(tid)
        self.store.put("requested_reminders", req)

    def mail_src(self):
        """Graph when linked; until college IT approves it, Outlook read through his
        own Brave by the Portal Bridge (owamail.OwaMail). Calendar and flagged mail stay Graph-only."""
        if self._on(self.outlook):
            return self.outlook
        return self.owa if self._on(self.owa) else None

    def sync_mail(self, now):
        src = self.mail_src()
        if src is None:
            return
        since = self.store.get("mail_since")
        since = datetime.fromisoformat(since) if since else now - timedelta(hours=self.cfg["outlook"]["first_sync_hours"])
        msgs = sorted(({k: _whole(v) for k, v in m.items()} for m in src.new_mail(since - timedelta(minutes=2))),
                      key=lambda m: m["received"])
        if not hasattr(src, "read_done"):             # Graph: the call itself is the read
            self._flow("mail_read")
        newest = since
        new_n = imp_n = 0
        # A one-off catch-up queued by hand (kv "mail_catchup" = {"day": "YYYY-MM-DD", "at": iso}): runs with the
        # next read that brings rows (or 45 min after it was queued), so mail a read missed joins the same ping.
        cq = self.store.get("mail_catchup") or None
        catch = None
        if isinstance(cq, dict) and cq.get("day"):
            try:
                waited = now - datetime.fromisoformat(cq.get("at") or now.isoformat()) > timedelta(minutes=45)
            except ValueError:
                waited = True
            if msgs or waited:
                catch = []
        for m in msgs:
            newest = max(newest, m["received"])
            if self.store.seen_mail(m["id"]):
                continue
            new_n += 1
            if catch is not None:                     # judged together with the day's mail below: one ping
                catch.append(m)
                continue
            v, tid, org = self.take_mail(now, m)
            if v["important"]:
                imp_n += 1
                self._ping(now, f"mail:{m['id']}", self.mail_ping(m, v, tid, org),
                           soon=v["priority"] == "P1" and _within(v["deadline"], now, hours=12))
        if catch is not None:
            res = self.run_catch_up(now, catch)
            imp_n += res["important"]
        for key, n in (src.take_alerts() if hasattr(src, "take_alerts") else []):
            self._ping(now, key, n)                   # e.g. "Outlook signed out: mail not checked" (once a day)
        if hasattr(src, "read_done"):
            if src.read_done(now, new_n, imp_n) is True:   # the browser source: only a finished read counts (flow watchdog)
                self._flow("mail_read")
        self._flow("mail_new", new_n)
        self.store.put("mail_since", newest.isoformat(timespec="seconds"))

    def judge_mail(self, now, m: dict) -> dict:
        """The verdict for one mail: ignored sender / the source's cost guard / Claude (with the owner's notes and
        his earlier verdicts)."""
        if self.sender_ignored(m):                    # owner tapped "Ignore sender": no Claude call
            return {"important": False, "category": "fyi", "priority": "P3", "reason": "", "task_title": "",
                    "est_min": 0, "deadline": "", "duplicate_of": "", "how": "ignored-sender"}
        if m.get("verdict"):                          # set by the source's cost guard (promo / cap)
            return dict(m["verdict"])
        # Outlook's Focused / Other split is not a signal (design note / 23: important mail lands in Other);
        # skip_other_inbox is off by default and only a config can turn it back on.
        if not m.get("focused", True) and self.cfg["outlook"].get("skip_other_inbox", False):
            return {"important": False, "category": "fyi", "priority": "P3", "reason": "", "task_title": "",
                    "est_min": 0, "deadline": "", "duplicate_of": "", "how": "other-inbox"}
        note = self.mail_note(m)                      # the owner's note on this mail / this sender (§5)
        if note:
            m = dict(m, owner_note=note)
        fb = self.mail_feedback(m)
        if fb:
            m = dict(m, owner_feedback=fb)
        return self.triage.mail(m, now.isoformat(timespec="minutes"), self.store.tasks("status!='done'"))

    def mail_feedback(self, m: dict, limit: int = 12) -> str:
        """The owner's own verdicts on earlier mail (2026-11-23), so triage learns what he does and doesn't want:
        "not important" / "sender ignored" taps, and mail he made a task of. Ready <owner_feedback> block or ""."""
        from . import lean
        lean_on = lean.mode(self.cfg.get("claude", {})) == "on"           # only "on" changes the call (guardian/lean.py)
        try:
            rows = self.store._all("SELECT sender, sender_addr, subject, feedback FROM mail WHERE feedback IN "
                                   "('not important', 'sender ignored', 'made a task') AND id != ? "
                                   "ORDER BY received DESC LIMIT ?", (m.get("id") or "", 60 if lean_on else limit))
        except Exception:
            log.warning("mail feedback read failed", exc_info=True)
            return ""
        if lean_on:                                   # only his verdicts on this sender's mail go along
            rows = lean.same_sender(rows, m)
        if not rows:
            return ""
        lines = []
        for r in rows:
            verdict = "important (he made a task of it)" if r["feedback"] == "made a task" else "NOT important"
            subj = re.sub(r"[<>]", "", str(r["subject"] or ""))[:90]
            lines.append(f"- {verdict}: from {str(r['sender'] or '')[:40]} <{r['sender_addr'] or ''}> | {subj}")
        return "<owner_feedback>\n" + "\n".join(lines) + "\n</owner_feedback>"

    def take_mail(self, now, m: dict, v: dict | None = None) -> tuple[dict, str | None, str]:
        """Judge one new mail (unless `v` is given), make or merge its task, store it, and log an important one
        (activity line + ledger "mail" line). Returns (verdict, task id, org). The ping is the caller's."""
        # design note: the public site (ledger, activity) never shows subjects, sender names or
        # previews; only a short organisation from the sender's domain. Phone/PC pings keep the full text.
        org = m["org"] if "org" in m else sender_org(m["sender"], m.get("sender_addr", ""))
        if v is None:
            v = self.judge_mail(now, m)
        if v.get("how") in ("claude", "keywords"):    # flow watchdog: judged, by what, and how it came out
            self._flow("mail_judged")
            self._flow("mail_keywords", int(v["how"] == "keywords"))
            self._flow("mail_important", int(bool(v["important"])))
        tid = None
        if v["important"] and v["task_title"]:
            dup = self.store.task(v.get("duplicate_of") or "") or self.store.find_duplicate(v["task_title"])
            if dup and dup["status"] == "done":
                dup = None
            if dup:                               # same job: keep one task, take the stricter terms
                tid = dup["id"]
                pri = min(dup["priority"] or "P3", v["priority"])
                dues = [d for d in (dup["due"], v["deadline"] or None) if d]   # date-only = end of that day
                due = min(dues, key=lambda d: d if len(d) > 10 else d + "T23:59") if dues else None
                undo = self.store.get("merge_undo", {}) or {}   # so "Not important" can undo this merge
                undo[m["id"]] = {k: dup[k] for k in ("priority", "due", "mail_id", "why", "link")} | {"task_id": tid}
                self.store.put("merge_undo", dict(list(undo.items())[-200:]))
                self.store.update_task(tid, now, priority=pri, due=due, mail_id=m["id"],
                                       why=v["reason"] or dup["why"], link=m["link"] or dup["link"])
                self.store.log(now, "dedupe", f"An email{' from ' + org if org else ''} is the same job as '{dup['title'][:48]}': merged, {pri}"
                               + (f", due {due[:16].replace('T', ' ')}" if due else ""))
                self._ev(now, "merge", dup["title"], f"An email{' from ' + org if org else ''} is the same job; kept one task, {pri}"
                         + (f", due {due[:16].replace('T', ' ')}" if due else ""), ref=f"task:{tid}")
            else:
                row, _ = self.store.upsert_task(
                    now, "outlook", m["id"], title=v["task_title"], priority=v["priority"],
                    est_min=v["est_min"] or 30, due=v["deadline"] or None, why=v["reason"], link=m["link"],
                    mail_id=m["id"])
                tid = row["id"]
                self.store.log(now, "task", f"From an email{' (' + org + ')' if org else ''}: {v['task_title']}")
                self._ev(now, "task", v["task_title"], f"From an email{' (' + org + ')' if org else ''}", outcome=v["priority"], ref=f"task:{tid}")
                self._mirror(row, now)
        self.store.add_mail(id=m["id"], received=m["received"].isoformat(timespec="seconds"), sender=m["sender"],
                            subject=m["subject"], important=int(v["important"]), label=v["category"],
                            priority=v["priority"], reason=v["reason"], deadline=v["deadline"], task_id=tid,
                            link=m["link"], how=v["how"], org=org, sender_addr=m.get("sender_addr") or "",
                            preview=(m.get("body") or "")[:1200], conv=m.get("conv") or conv_of(m["id"]))
        if v["important"]:
            pub, ref = public_title(org), f"mail:{_short(m['id'])}"
            self.store.log(now, "mail", f"{pub} ({v['priority']})")
            self._ev(now, "mail", pub, "", outcome=v["priority"], ref=ref)
        return v, tid, org

    def mail_ping(self, m: dict, v: dict, tid, org: str) -> dict:
        ref = f"mail:{_short(m['id'])}"
        return {"tag": f"{v['category']} · {m['sender'][:24]}", "title": m["subject"][:90], "body": v["reason"],
                "actions": ["Open"] + (["Snooze 15m"] if tid else []), "task_id": tid, "link": m["link"],
                "urgent": v["priority"] == "P1", "ref": f"task:{tid}" if tid else ref,
                "private": True, "public_title": public_title(org)}   # the ledger / site get only the headline

    def run_catch_up(self, now, new_msgs: list[dict]) -> dict:
        """The queued catch-up (kv "mail_catchup"): that day's stored mail rated not important that he never rated,
        plus this read's new rows, through catch_up_mail; then the queue is cleared and one activity line written."""
        cq = self.store.get("mail_catchup") or {}
        day = str(cq.get("day") or now.date().isoformat())
        rows = self.store._all("SELECT * FROM mail WHERE received >= ? AND received < ? AND important = 0 "
                               "AND (feedback IS NULL OR feedback = '')", (day, day + "T99"))
        have = {m["id"] for m in new_msgs}
        msgs = list(new_msgs)
        for r in rows:
            if r["id"] in have:
                continue
            try:
                rec = datetime.fromisoformat(r["received"])
            except (TypeError, ValueError):
                continue
            msgs.append(dict(r, received=rec, body=r.get("preview") or "", focused=True))
        res = self.catch_up_mail(now, msgs)
        self.store.put("mail_catchup", None)
        self.store.put("mail_catchup_done", dict(res, at=now.isoformat(timespec="seconds"), day=day))
        self.store.log(now, "mail", f"Catch-up for {day}: {res['judged']} emails judged again, {res['important']} "
                       f"important" + (", one ping sent" if res["pinged"] else ""))
        return res

    def catch_up_mail(self, now, msgs: list[dict]) -> dict:
        """design note ("It didn't ping me anything today... important emails... no pings"): judge these
        mails again (today's rows rated not important that he never rated himself, plus rows a read had missed)
        and send ONE combined ping for the ones that are important now, instead of one ping per mail. Each such
        mail is marked as pinged, so it never pings again on its own. Returns a summary."""
        hits = []
        for m in sorted(msgs, key=lambda x: x["received"]):
            row = self.store.mail_row(m["id"])
            if row and (row.get("feedback") or row.get("important")):
                continue                              # he rated it, or it was important (and pinged) already
            v = self.judge_mail(now, m)
            if not v["important"]:
                if not row:                           # a missed row: store the verdict like any read would
                    self.take_mail(now, m, v)
                continue
            v, tid, org = self.take_mail(now, m, v)
            hits.append((m, v, tid, org))
        out = {"judged": len(msgs), "important": len(hits), "pinged": False,
               "subjects": [m["subject"][:60] for m, *_ in hits]}
        if not hits:
            return out
        for m, *_ in hits:                            # never pinged one by one later
            self.store.mark_sent(f"mail:{m['id']}", now)
        top = min((v["priority"] for _, v, _, _ in hits), default="P3")
        lines = [f"{m['subject'][:70]} ({v['priority']})" for m, v, _, _ in hits]
        n = len(hits)
        key = f"mail-catchup:{now:%Y-%m-%dT%H:%M}"
        self._ping(now, key, {
            "tag": "Outlook · catch-up", "title": f"{n} important email{'s' if n > 1 else ''} today without a ping",
            "body": "; ".join(lines)[:600], "actions": ["Open"], "link": hits[0][0]["link"],
            "urgent": top == "P1", "ref": key, "private": True,
            "public_title": f"{n} important email{'s' if n > 1 else ''} (catch-up)"})
        out["pinged"] = self.store.was_sent(key)
        return out

    def _ping(self, now, key, n, soon=False):
        """Mail pings: held over quiet hours and sent when they end (like other agents' notices),
        unless urgent with a deadline under 12 h. Before 2026-11-21 a mail ping in quiet hours was
        marked sent and never delivered."""
        with self.notify_lock:
            if notify.quiet(now, self.cfg) and not soon and not self.store.was_sent(key):
                held = self.store.get("held_notices", []) or []
                if key not in [h["key"] for h in held]:
                    held.append({"key": key, "n": dict(n, agent=n.get("agent") or "guardian")})
                    self.store.put("held_notices", held[-50:])
                return
            self._notify(now, key, n, force=soon)

    def _mirror(self, row, now):
        if not self.cfg["google"]["mirror_mail_tasks"] or self.gtasks is None:
            return
        if not self._on(self.gtasks):
            if self.store.get("gtasks_ok_at"):        # it worked before: only offline or signed out for now
                self.queue_add(row, now, None, None, "Google Tasks isn't signed in")
            return
        try:
            lid, gid = self.gtasks.add(row["title"], notes=_mirror_notes(row), due=row.get("due"), list_id=self._agent_list())
            self.store.update_task(row["id"], now, gtask_id=gid, list_id=lid)
        except Exception as e:  # noqa: BLE001
            # until 2026-12-22 it was tried once: a mail task made while Google was away never reached Google Tasks,
            # or stood here twice when only Google's answer was lost
            self.queue_add(row, now, None, None, str(e))

    def sync_flagged(self, now):
        if not self._on(self.outlook):                # Graph only (the browser list has no flag dates)
            return
        flagged = self.outlook.flagged()
        ids = {f["id"] for f in flagged}
        for f in flagged:
            if self.store.tasks("source='outlook' AND source_id=?", (f["id"],)):
                continue                              # already a task from triage
            row, created = self.store.upsert_task(now, "flagged", f["id"], title=f["subject"][:80], link=f["link"],
                                                  due=f["due"].date().isoformat() if f["due"] else None)
            if created:
                self.store.log(now, "task", f"Flagged in Outlook: {f['subject'][:60]}")
                self._ev(now, "task", f["subject"][:80], "Flagged in Outlook", ref=f"task:{row['id']}")
        for t in self.store.tasks("source='flagged' AND status!='done'"):
            if t["source_id"] not in ids:
                self._finish(t, now, "Flag cleared in Outlook")

    def load_busy(self, now):
        cal = self.cal()
        start = now.replace(hour=0, minute=0, second=0, microsecond=0)
        end = start + timedelta(days=self.cfg["hours"]["horizon_days"])
        rows = cal.busy(start, end) if cal else []
        # design note: his Outlook calendar (classes), read through his Brave twice a day (owacal.py), is busy
        # time too. Once Outlook itself is the linked calendar (Graph), its busy() already has these events.
        oc = getattr(self, "owacal", None)
        if oc is not None:
            try:
                oc.maybe_start(now)
            except Exception as e:                    # never stops planning
                self.errors.setdefault("calendar", f"Outlook calendar read: {e}"[:200])
            if cal is not self.outlook:
                rows = rows + oc.busy_rows(start, end)
        self.busy_cache = rows + hub.busy_spans(self)          # + classes etc. from other agents

    def estimate_missing(self, now):
        todo = self.store.tasks("status!='done' AND est_min IS NULL")
        if not todo:
            return
        todo = [dict(t, owner_note=self.note_for(f"task:{t['id']}")) for t in todo]   # §5: notes obeyed
        est = self.triage.estimate(todo, now.date().isoformat())
        for t in todo:
            e = est.get(t["id"])
            if e:
                self.store.update_task(t["id"], now, est_min=max(5, min(240, e["est_min"])),
                                       priority=e["priority"], why=t.get("why") or e["why"])

    # ------------------------------------------------------------------ owner notes, mutes, snoozes
    def note_for(self, ref: str) -> str:
        if _notes is None or not ref:
            return ""
        try:
            return _notes.get(ref) or ""
        except Exception:
            log.warning("notes read failed", exc_info=True)
            return ""

    def _guardian_notes(self) -> dict:
        if _notes is None:
            return {}
        try:
            return _notes.for_agent("guardian") or {}
        except Exception:
            log.warning("notes read failed", exc_info=True)
            return {}

    def sender_ignored(self, m: dict) -> bool:
        """The owner tapped "Ignore sender" on an earlier mail from this address (or this sender name when
        the earlier row had no address)."""
        ign = set(self.store.get("ignored_senders", []) or [])
        if not ign:
            return False
        addr = (m.get("sender_addr") or "").strip().lower()
        name = (m.get("sender") or "").strip().lower()
        return bool((addr and addr in ign) or (name and f"name:{name}" in ign))

    def mail_note(self, m: dict) -> str:
        """The owner's notes Claude should see for a new mail (OWNER_ACTIONS.md §5): one on this mail, and
        ones he left on earlier mail from the same sender. Returns ready <owner_note> blocks, or ""."""
        allnotes = {r: n for r, n in self._guardian_notes().items() if r.startswith("mail:")}
        if not allnotes:
            return ""
        out = []
        own = allnotes.pop(f"mail:{_short(m['id'])}", None) or allnotes.pop(f"mail:{m['id']}", None)
        if own:
            out.append(owner_note_block(own["text"], "this email"))
        addr = (m.get("sender_addr") or "").strip().lower()
        name = (m.get("sender") or "").strip().lower()
        for ref, n in allnotes.items():
            row = self.store.mail_row(ref[5:])
            if not row:
                continue
            raddr, rname = (row.get("sender_addr") or "").strip().lower(), (row.get("sender") or "").strip().lower()
            if (addr and raddr == addr) or (not (addr and raddr) and name and rname == name):
                out.append(owner_note_block(n["text"], "an earlier email from this sender"))
        return "\n".join(out[:5])

    def silenced(self, ref: str, key: str, now) -> tuple[str, str | None]:
        """("muted", None) | ("snoozed", until) | ("", None) for a ping about to go out."""
        if ref.startswith("task:"):
            t = self.store.task(ref[5:])
            if t and t.get("hidden"):
                return "muted", None                  # hidden task: no pings
        if _notes is None:
            return "", None
        try:
            if _notes.muted(ref) or (key != ref and _notes.muted(key)):
                return "muted", None
            until = _notes.snoozed(ref, now) or (key != ref and _notes.snoozed(key, now)) or None
        except Exception:
            log.warning("notes read failed", exc_info=True)
            return "", None
        return ("snoozed", until) if until else ("", None)

    def _release_snoozed(self, now):
        """Pings held by a snooze go out once, after it ends (quiet hours still hold them)."""
        with self.notify_lock:
            held = self.store.get("snoozed_notices", []) or []
            if not held:
                return
            keep = []
            for h in held:
                ref = h["n"].get("ref") or h["key"]
                state, _ = self.silenced(ref, h["key"], now)
                if state == "snoozed":
                    keep.append(h)
            self.store.put("snoozed_notices", keep)
            for h in held:
                if h in keep or self.store.was_sent(h["key"]):
                    continue
                if notify.quiet(now, self.cfg):
                    q = self.store.get("held_notices", []) or []
                    if h["key"] not in [x["key"] for x in q]:
                        q.append({"key": h["key"], "n": h["n"]})
                        self.store.put("held_notices", q[-50:])
                else:
                    self._notify(now, h["key"], h["n"], force=True)

    def apply_notes(self, now):
        """Deterministic note rules (OWNER_ACTIONS.md §5) for tasks: a note starting "done" closes the task,
        "ignore" hides it, a date in it ("28 Nov", "28/11", "2026-11-28") sets its due. Each note once (by
        its text), so a changed note is applied again."""
        notes_ = {r: n for r, n in self._guardian_notes().items() if r.startswith("task:")}
        applied = self.store.get("notes_applied", {}) or {}
        changed = False
        for ref, n in notes_.items():
            stamp = n["text"].strip()
            if applied.get(ref) == stamp:
                continue
            applied[ref] = stamp
            changed = True
            t = self.store.task(ref[5:])
            if t:
                self.obey_note(t, n["text"], now)
        if changed:
            self.store.put("notes_applied", dict(list(applied.items())[-500:]))

    def obey_note(self, t: dict, text: str, now) -> str:
        """Apply one task note; returns what it did ("" = nothing, the note is for Claude only)."""
        low = (text or "").strip().lower()
        if re.match(r"done\b", low):
            if t["status"] != "done":
                self.complete(t, now, "Done (your note)")
                return "done"
            return ""
        if re.match(r"ignore\b", low):
            if not t.get("hidden"):
                self.store.update_task(t["id"], now, hidden=1)
                self.store.log(now, "hide", f"Hidden (your note): {t['title'][:60]}")
                self.replan_quiet(now)
                return "hidden"
            return ""
        d = note_date(text, now)
        if d and t["status"] != "done" and (t["due"] or "")[:10] != d:
            self.store.update_task(t["id"], now, due=d)
            self.follow_due(t, d)
            self.gtask_change(t, "set_due", now, due=d)   # else the hourly full read puts Google's old date back
            self.store.log(now, "due", f"Due {d} (your note): {t['title'][:60]}")
            self._ev(now, "replan", t["title"], f"Due {d} from your note", ref=f"task:{t['id']}",
                     agent=t["agent"] or "guardian")
            self.replan_quiet(now)
            return "due"
        return ""

    def replan_quiet(self, now):
        try:
            self.replan(now)
        except Exception as e:                        # calendar trouble: the change is kept, shown on the page
            self.errors.setdefault("calendar", str(e)[:200])

    def complete(self, t: dict, now, why: str):
        """Done everywhere: the register, its future block, and the Google Task (like the Done button).
        Returns True (Google Tasks has it), False (queued: Google didn't take it, retried every cycle) or None (no
        Google Task behind it)."""
        self._finish(t, now, why)
        return self.gtask_change(t, "complete", now)

    # ---- changes to his Google Tasks never get lost
    def _gref(self, t: dict):
        if t.get("source") == "gtasks" and t.get("source_id"):
            return t.get("list_id") or "@default", t["source_id"]
        if t.get("gtask_id"):
            return t.get("list_id") or "@default", t["gtask_id"]
        return None

    def _gdo(self, op: str, lid: str, gid: str, args: dict):
        if not self._on(self.gtasks):
            raise RuntimeError("Google Tasks isn't signed in")
        if op == "complete":
            self.gtasks.complete(lid, gid)
        elif op == "set_due":
            self.gtasks.set_due(lid, gid, args.get("due"))
        elif op == "reopen":
            self.gtasks.reopen(lid, gid)
        elif op == "edit":
            self.gtasks.edit(lid, gid, **args)
        else:
            raise ValueError(op)

    def gtask_change(self, t: dict, op: str, now, **args):
        """Do one change to his Google Task now; if Google doesn't take it, keep it in kv gtasks_outbox and retry
        every cycle until it does (a newer change of the same kind to the same task replaces the older one)."""
        ref = self._gref(t)
        if not ref or self.gtasks is None:
            return None
        lid, gid = ref
        cancels = {op} | ({"complete": {"reopen"}, "reopen": {"complete"}}.get(op, set()))
        if op == "edit":                              # an earlier queued edit of this task: its fields ride along
            queued = [x for x in (self.store.get("gtasks_outbox", []) or []) if x["gid"] == gid and x["op"] == "edit"]
            if queued:
                args = dict(queued[-1].get("args") or {}, **args)
        try:
            self._gdo(op, lid, gid, args)
            left = self.store.get("gtasks_outbox", []) or []
            if any(x["gid"] == gid and x["op"] in cancels for x in left):     # an older queued word is now stale
                self.store.put("gtasks_outbox", [x for x in left if not (x["gid"] == gid and x["op"] in cancels)])
            return True
        except Exception as e:  # noqa: BLE001
            # a newer change replaces the older of the same kind; complete and reopen cancel each other (the newest
            # word wins), and queued edits of one task were merged above (2026-12-13)
            box = [x for x in (self.store.get("gtasks_outbox", []) or []) if not (x["gid"] == gid and x["op"] in cancels)]
            box.append({"op": op, "lid": lid, "gid": gid, "args": args, "task": t.get("id"), "title": (t.get("title") or "")[:80],
                        "at": now.isoformat(timespec="seconds"), "tries": 1, "error": str(e)[:200]})
            self.store.put("gtasks_outbox", box)
            self.errors.setdefault("google", f"queued {op}: {e}"[:200])
            log.warning("Google Tasks %s failed for %s, queued: %s", op, t.get("id"), e)
            return False

    def queue_add(self, t: dict, now, lid: str | None, parent: str | None, why: str):
        """A new task Google hasn't confirmed: kept in the outbox and sent (or found) by flush_gtasks_outbox. The row
        here is already real. gid = "new:<row id>" until Google gives it one."""
        mail = t["source"] == "outlook"
        box = [x for x in (self.store.get("gtasks_outbox", []) or []) if x["gid"] != f"new:{t['id']}"]
        box.append({"op": "add", "lid": lid, "gid": f"new:{t['id']}", "task": t["id"], "title": (t.get("title") or "")[:80],
                    "args": {"title": t["title"], "notes": _mirror_notes(t) if mail else (t.get("notes") or ""),
                             "due": t.get("due"), "parent": parent, "mail": mail},
                    "at": now.isoformat(timespec="seconds"), "tries": 1, "error": why[:200]})
        self.store.put("gtasks_outbox", box)
        self.errors.setdefault("google", f"queued add: {why}"[:200])
        log.warning("Google Tasks add failed for %s, queued: %s", t["id"], why[:200])

    def _add_now(self, x: dict, now):
        """Send one queued add. First look whether the earlier try arrived after all (only its answer was lost), so the
        task is never made twice; then bring it up to date with what he changed here meanwhile."""
        t, a = self.store.task(x["task"]), x["args"]
        if not t:
            return
        if not self._on(self.gtasks):
            raise RuntimeError("Google Tasks isn't signed in")
        lid = self._agent_list() if a.get("mail") else x["lid"]
        since = datetime.fromisoformat(x["at"]) - timedelta(minutes=10)      # room for a PC clock that runs ahead
        found = [i for i in self.gtasks.find_new(lid, a["title"], a["notes"], since)
                 if not self.store.tasks("source_id=? OR gtask_id=?", (i, i))]
        words = {"title": t["title"], "notes": a["notes"] if a.get("mail") else (t["notes"] or ""), "due": t["due"]}
        if found:
            gid, lid = found[0], lid or "@default"
        elif t["status"] == "done":
            return                                    # finished here before Google ever had it
        else:
            kw = {"parent": a["parent"]} if a.get("parent") else {}
            lid, gid = self.gtasks.add(words["title"], notes=words["notes"], due=words["due"], list_id=lid, **kw)
        own = {"gtask_id": gid} if a.get("mail") else {"source": "gtasks", "source_id": gid, "link": "https://tasks.google.com/"}
        self.store.update_task(t["id"], now, list_id=lid, **own)
        t = self.store.task(t["id"])
        ch = {k: v for k, v in words.items() if (v or "")[:10 if k == "due" else None] !=
              (a.get(k) or "")[:10 if k == "due" else None]} if found else {}
        if ch:
            self.gtask_change(t, "edit", now, **ch)
        if t["status"] == "done":
            self.gtask_change(t, "complete", now)

    def _agent_list(self):
        """The "From my agents" list id (None = his default list, only when Google can't make the list)."""
        try:
            return self.gtasks.agent_list_id() if hasattr(self.gtasks, "agent_list_id") else None
        except Exception as e:  # noqa: BLE001
            log.warning("agent task list unavailable: %s", e)
            return None

    def move_agent_tasks(self, now):
        """Tasks the agents made that still sit in his own list move to "From my agents" (design note: "shift
        the ones that are currently there"). Runs every cycle; does nothing once they are all there."""
        if not self._on(self.gtasks) or not hasattr(self.gtasks, "move_to_list"):
            return
        rows = [t for t in self.store.tasks("gtask_id IS NOT NULL")]
        if not rows:
            return
        dst = self._agent_list()
        if not dst:
            return
        for t in rows:
            if (t["list_id"] or "@default") == dst:
                continue
            try:
                gid = self.gtasks.move_to_list(t["list_id"] or "@default", t["gtask_id"], dst)
                self.store.update_task(t["id"], now, list_id=dst, gtask_id=gid)
                log.info("moved agent task %s to the agents' list", t["id"])
            except Exception as e:  # noqa: BLE001
                if ": 404 " in str(e):                # gone from Google: forget the mirror
                    self.store.update_task(t["id"], now, gtask_id=None)
                else:
                    self.errors.setdefault("google", f"move to agents' list: {e}"[:200])
                    return

    def flush_gtasks_outbox(self, now):
        box = list(self.store.get("gtasks_outbox", []) or [])
        if not box:
            return
        done, retry = [], {}
        for x in box:
            key = (x["op"], x["gid"])
            try:
                if x["op"] == "add":
                    self._add_now(x, now)
                else:
                    t = self.store.task(x.get("task")) or {}
                    lid, gid = self._gref(t) or (x["lid"], x["gid"])          # it may have changed list since
                    self._gdo(x["op"], lid, gid, x.get("args") or {})
                done.append(key)
                self.store.log(now, "google", f"Google Tasks caught up: {x['op']} {x.get('title', '')[:60]}")
                log.info("Google Tasks outbox: %s done for %s", x["op"], x.get("task"))
            except Exception as e:  # noqa: BLE001
                x["tries"] = int(x.get("tries") or 0) + 1
                x["error"] = str(e)[:200]
                if refused(e):                        # Google has no such task (deleted, or moved to another list)
                    if x["op"] == "add" and hasattr(self.gtasks, "_agent_lid"):
                        self.gtasks._agent_lid = None          # the agents' list itself may be gone: look again
                    if x["tries"] <= 3:
                        self.store.put("gtasks_full_at", None)       # read every task again: finds its new place
                    else:                             # kept for ever it hid every later "not syncing" alarm
                        log.warning("Google Tasks %s given up for %s: %s", x["op"], x.get("task"), x["error"])
                        self.store.log(now, "google", f"Google Tasks has no such task any more: {x.get('title', '')[:60]}")
                        done.append(key)
                        continue
                retry[key] = x
        # read again: _add_now can queue an edit of the task it just sent
        self.store.put("gtasks_outbox", [retry.get((x["op"], x["gid"]), x) for x in
                                         (self.store.get("gtasks_outbox", []) or []) if (x["op"], x["gid"]) not in done])

    GTASKS_ALARM_MIN = 30
    GTASKS_ASLEEP_MIN = 10                            # a gap this long between checks = the PC was asleep or off

    def gtasks_health(self, now):
        """A Google Tasks problem is never silent, but it is said ONCE (design note: "I get a lot of these not
        syncing... notifications... just have them given to me once maybe, and then it syncs. Because my PC isn't
        going to be like on every time."):
        - an outage starts at the first failed check; only time the PC is awake counts toward the 30 minutes (a gap
          of 10+ min between checks = asleep/off, so waking up never triggers it by itself);
        - one ping per outage (PC + phone); nothing more until Google Tasks works again, which ends the outage
          quietly; queued website changes go through by themselves then (flush_gtasks_outbox)."""
        if self.gtasks is None:
            return
        last_check = self.store.get("gtasks_last_check")
        self.store.put("gtasks_last_check", now.isoformat(timespec="seconds"))
        ok = self.store.get("gtasks_ok_at")
        box = self.store.get("gtasks_outbox", []) or []
        out = self.store.get("gtasks_outage") or None      # {"since", "awake_min", "alarmed"}
        try:
            healthy = bool(ok) and (not last_check or ok >= last_check) and not box
        except TypeError:
            healthy = False
        if healthy:                                       # synced in this cycle and nothing waiting
            if out:
                log.info("Google Tasks back in sync (outage since %s)", out.get("since"))
            self.store.put("gtasks_outage", None)
            return
        if not out:
            self.store.put("gtasks_outage", {"since": now.isoformat(timespec="seconds"), "awake_min": 0.0, "alarmed": False})
            return
        try:
            gap = (now - datetime.fromisoformat(last_check)).total_seconds() / 60 if last_check else 0.0
        except ValueError:
            gap = 0.0
        if 0 < gap < self.GTASKS_ASLEEP_MIN:              # awake time only
            out["awake_min"] = round(float(out.get("awake_min") or 0) + gap, 1)
        self.store.put("gtasks_outage", out)
        if out.get("alarmed") or out["awake_min"] < self.GTASKS_ALARM_MIN:
            return
        signed = self._on(self.gtasks)
        why = ("Google Tasks sign-in expired: run  python -m guardian connect google  once" if not signed
               else "Google Tasks isn't answering")
        body = why + (f". {len(box)} change{'s' if len(box) != 1 else ''} from the website wait"
                      f" ({', '.join(x.get('title', '')[:30] for x in box[:3])}) and go through by themselves once it"
                      " works. I won't remind you again for this." if box
                      else ". Tasks you change in Google Tasks show here again once it works. I won't remind you again for this.")
        out["alarmed"] = True
        self.store.put("gtasks_outage", out)
        self.store.put("gtasks_alarm", now.isoformat(timespec="seconds"))
        key = f"gtasks-down:{out['since']}"
        self._ev(now, "alert", "Google Tasks not syncing", body, ref="guardian:gtasks", agent="guardian")
        self._ping(now, key, {"tag": "Guardian · Google Tasks", "title": "Google Tasks not syncing", "body": body,
                              "actions": ["Open"], "urgent": True, "ref": "guardian:gtasks",
                              "public_title": "Google Tasks not syncing"}, soon=True)

    # ------------------------------------------------------------------ planning
    def _busy_spans(self):
        return [(e["start"], e["end"]) for e in self.busy_cache
                if not e["guardian"] and not e["all_day"] and e["show_as"] in ("busy", "oof", "tentative", "workingElsewhere")]

    def _block_days(self, open_, now) -> dict:
        """kv block_days {task_id: {"days": {YYYY-MM-DD: bookings}, "live": day of its current block or None}}
       . A task with a block and no record (from before this rule)
        counts that block's day once."""
        bd = self.store.get("block_days", {}) or {}
        for t in open_:
            if t["slot_start"] and t["event_id"] and t["id"] not in bd:
                d = t["slot_start"][:10]
                bd[t["id"]] = {"days": {d: 1}, "live": d}
        return bd

    def _save_block_days(self, bd: dict, now):
        keep = (now - timedelta(days=3)).date().isoformat()
        open_ids = {t["id"] for t in self.store.tasks("status!='done'")}
        out = {}
        for tid, rec in bd.items():
            days = {d: n for d, n in (rec.get("days") or {}).items() if d >= keep and n > 0}
            if tid in open_ids and (days or rec.get("live")):
                out[tid] = {"days": days, "live": rec.get("live")}
        self.store.put("block_days", out)

    def replan(self, now):
        calobj, calname = self.cal(), self.cal_name()
        cal = calobj is not None
        if not cal:                                   # without a calendar we can't see meetings:
            self.errors.setdefault("calendar", "Planning paused until a calendar is linked "
                                   "(Google: python -m guardian connect google; Outlook: python -m guardian connect outlook)")
            return
        label = "Outlook" if calname == "outlook" else "Google Calendar"
        open_ = self.store.tasks("status!='done'")
        bd = self._block_days(open_, now)
        for t in open_:                               # a block passed and the task is still open
            if t["slot_end"] and datetime.fromisoformat(t["slot_end"]) <= now:
                # design note: the passed block stays in his calendar as it was (before, the same event was
                # moved to the next free slot every time a block passed: ~10 "block" lines a day for one task).
                # Its day is already counted, so the next block lands on a later evening at most.
                self.store.update_task(t["id"], now, slot_start=None, slot_end=None, event_id=None, event_cal=None,
                                       missed=(t["missed"] or 0) + 1)
                bd.setdefault(t["id"], {"days": {}, "live": None})["live"] = None
                self.store.log(now, "replan", f"Block passed, not done: {t['title'][:60]}. Next evening at most.")
        open_ = self.store.tasks("status!='done'")
        cutoff = (now - timedelta(days=self.cfg["hours"]["stale_days"])).date().isoformat()
        stale = {t["id"] for t in open_ if t["due"] and t["due"][:10] < cutoff}
        # calendar mode (design note, a design rule): only tasks that qualify get a block; blocks of tasks
        # that no longer qualify are deleted below (new = None, event_id set -> delete path)
        ok = {t["id"] for t in open_ if planner.qualifies(t, now, self.cfg)}
        cap = max(1, int((self.cfg.get("calendar") or {}).get("max_per_task_per_day", 1)))
        full = {}                                     # days a task already used its bookings (its own live block's day aside)
        for tid, rec in bd.items():
            days = {d for d, n in (rec.get("days") or {}).items() if n >= cap}
            if rec.get("live"):
                days.discard(rec["live"])
            full[tid] = {datetime.fromisoformat(d).date() for d in days}
        slots = planner.plan(now, [t for t in open_ if t["id"] not in stale and t["id"] in ok],
                             self._busy_spans(), self.cfg, full_days=full)
        deleted = set()
        for t in open_:
            if t["id"] not in ok and t["slot_start"] and datetime.fromisoformat(t["slot_start"]) <= now:
                continue                              # a block already running stays; it just isn't rebooked
            new = slots.get(t["id"])
            dl = planner.deadline(t, now, self.cfg)
            if t["id"] not in ok:                     # not booked by choice: no "late" alerts for it
                risk = "stale" if t["id"] in stale else ""
            else:
                risk = new[2] if new else ("stale" if t["id"] in stale
                                           else "backlog" if planner.is_backlog(t, now, self.cfg)
                                           else "late" if dl and dl > now else "")
            if risk != (t["risk"] or ""):
                self.store.update_task(t["id"], now, risk=risk)
                if risk in ("tight", "late"):
                    msg = "Shortened to meet the deadline" if risk == "tight" else "No free time before the deadline"
                    self.store.log(now, "risk", f"{msg}: {t['title'][:60]}")
                    self._ev(now, "alert", t["title"], msg, ref=f"task:{t['id']}", agent=t["agent"] or "guardian")
            old = (t["slot_start"], t["slot_end"])
            newv = (new[0].isoformat(timespec="seconds"), new[1].isoformat(timespec="seconds")) if new else (None, None)
            eid = t["event_id"]
            if eid and (t["event_cal"] or "outlook") != calname:   # calendar switched (e.g. Google -> Outlook)
                old_cal = self._cal_by_name(t["event_cal"])
                try:
                    if self._on(old_cal):
                        old_cal.delete_block(eid)
                except Exception as e:
                    self.errors.setdefault("calendar", f"old block: {e}"[:200])
                eid = None
            # same slot and already in the calendar (or no slot and no block): nothing to do. Before 2026-11-22
            # a task with a block but no slot (snoozed, not rebooked) kept its stale block for ever.
            if newv == old and bool(new) == bool(eid):
                continue
            body = f"{t.get('why') or ''}\nSource: {t['source']}{' · ' + t['agent'] if t['agent'] else ''}\n{t.get('link') or ''}".strip()
            rec = bd.setdefault(t["id"], {"days": {}, "live": None})
            moved = bool(new and eid)
            if new and eid:
                calobj.update_block(eid, t["title"], new[0], new[1], body)
            elif new:
                eid = calobj.create_block(t["title"], new[0], new[1], body)
            elif eid:
                calobj.delete_block(eid)
                deleted.add(eid)
                if t["id"] not in ok and old[0]:
                    self.store.log(now, "block", f"Removed from the calendar (not urgent, not tapped): {t['title'][:60]}")
                eid = None
            if new:                                   # one booking per task per day: count it on its day
                day = new[0].date().isoformat()
                if moved and rec.get("live") and rec["live"] != day:
                    rec["days"][rec["live"]] = max(0, rec["days"].get(rec["live"], 1) - 1)
                if not (moved and rec.get("live") == day):
                    rec["days"][day] = rec["days"].get(day, 0) + 1
                rec["live"] = day
            else:
                rec["live"] = None
            self.store.update_task(t["id"], now, slot_start=newv[0], slot_end=newv[1], event_id=eid,
                                   event_cal=calname if eid else None)
            if new:
                said = "Moved to" if moved else "Booked"
                self.store.log(now, "block", f"{said} {new[0]:%a %H:%M}–{new[1]:%H:%M}: {t['title'][:60]}")
                self._ev(now, "replan" if moved else "block", t["title"],
                         f"{said} {new[0]:%a %H:%M}–{new[1]:%H:%M} in {label}",
                         ref=f"task:{t['id']}", span=(new[0], new[1]), agent=t["agent"] or "guardian")
        self._save_block_days(bd, now)
        owned = {t["event_id"] for t in self.store.tasks("event_id IS NOT NULL")}   # blocks nobody owns any more
        for e in self.busy_cache:
            if e["guardian"] and e["id"] not in owned and e["id"] not in deleted and e["start"] > now:
                calobj.delete_block(e["id"])
                deleted.add(e["id"])
        if deleted:                                   # deleted blocks aren't busy any more
            self.busy_cache = [e for e in self.busy_cache if e["id"] not in deleted]

    # ------------------------------------------------------------------ notifications
    def _notify(self, now, key, n, force=False):
        """force: the caller already decided about quiet hours (hub notices). Decides under the small lock, then
        hands the sending to the outbox thread (or sends inline when none runs: tests, demo)."""
        with self.notify_lock:
            job = self._notify_decide(now, key, n, force)
        if job is None:
            return
        if self.sender is not None and self.sender.submit(job):
            return
        if self.sender is not None:                   # stopping: stays in the outbox, goes out at the next start
            return
        self.deliver(job)

    def _notify_decide(self, now, key, n, force=False) -> dict | None:
        if self.store.was_sent(key):
            return None
        # every ping carries a ref (ACK CONTRACT): the ledger line and the phone buttons share it
        ref = n.get("ref") or (f"task:{n['task_id']}" if n.get("task_id") else key)
        # the owner's mutes and snoozes from the website (OWNER_ACTIONS.md §3)
        state, until = self.silenced(ref, key, now)
        if state == "snoozed":                        # wait; _release_snoozed sends it once afterwards
            held = self.store.get("snoozed_notices", []) or []
            if key not in [h["key"] for h in held]:
                held.append({"key": key, "n": dict(n, ref=ref), "until": until})
                self.store.put("snoozed_notices", held[-100:])
            return None
        self.store.mark_sent(key, now)                # the dedupe: a caller's retry now reads "duplicate"
        if state == "muted":                          # not sent; one quiet ledger line
            pub = n.get("public_title") if n.get("private") else None
            self.store.log(now, "muted", f"Not sent (muted): {pub or n['title'][:60]}")
            self._ev(now, n.get("kind") or "ping", pub or n["title"][:90], "Not sent: you muted this",
                     channels=[], outcome="muted", ref=ref, agent=n.get("agent") or "guardian")
            return None
        n = dict(n, at=now.isoformat(timespec="seconds"), ref=ref)
        self.sent_log.append(n)
        if self.dry:                                  # demo: show the ping on the demo dial, send nothing
            pub = n.get("public_title") if n.get("private") else None
            self._ev(now, n.get("kind") or "ping", pub or n["title"][:90], n.get("body", "")[:200],
                     channels=["popup"], ref=ref, agent=n.get("agent") or "guardian")
            return None
        if notify.quiet(now, self.cfg) and not force:
            return None
        return {"key": key, "n": n, "at": now.isoformat(timespec="seconds")}

    def deliver(self, job: dict, late: bool = False):
        """The slow half of a ping: pop-up, ntfy (3 s connect, 5 s read, one retry), activity line, ledger line.
        Runs on the outbox thread. The ledger line says when the phone push failed."""
        n = job["n"]
        now = datetime.fromisoformat(job["at"]) if isinstance(job.get("at"), str) else self.now_fn()
        ref = n["ref"]
        dv = n.get("deliver") or "both"      # stock news: phone only; placement, academic, mail: both
        ch = ["popup"] if dv != "phone" and notify.popup(n, self.cfg) else []
        failed = ""
        if dv != "pc":
            if notify.ntfy(n, self.cfg):
                ch.append("phone")
            else:
                why = notify.last_ntfy_error()
                if why and why != "not configured":
                    failed = why
        # mail: the activity log and ledger are public, so they get only the headline
        pub = n.get("public_title") if n.get("private") else None
        self.store.log(now, "notify", pub or f"{n['tag']}: {n['title'][:60]}")
        if failed:
            self.store.log(now, "notify", f"Phone push failed ({failed}): {pub or n['title'][:50]}")
            log.warning("phone push failed for %s: %s", job.get("key"), failed)
        at, tail = now, ""
        try:                                          # missed while the PC was off: log at its real time
            due = datetime.fromisoformat(n["due_at"]) if n.get("due_at") else None
            if due and due.tzinfo is None:
                due = due.replace(tzinfo=now.tzinfo)
            if due and due < now - timedelta(minutes=5):
                at, tail = due, f" · Sent late at {self.now_fn():%d %b %H:%M} (the PC was off)"
            elif late and self.now_fn() - now > timedelta(minutes=5):
                tail = f" · Sent late at {self.now_fn():%d %b %H:%M} (the service was stopped)"
        except (TypeError, ValueError):
            pass
        if failed:
            tail += f" · Phone push failed: {failed}"
        detail = "" if pub else f"{n['tag']}" + (f" · {n['body']}" if n.get("body") else "")
        self._ev(at, n.get("kind") or "ping", pub or n["title"][:90], detail + tail,
                 channels=ch, ref=ref, agent=n.get("agent") or "guardian", priority=n.get("priority"))

    def notifications(self, now):
        hub.flush_held(self, now)                     # other agents' notices held over quiet hours
        self._release_snoozed(now)                    # pings the owner snoozed from the website
        lead = timedelta(minutes=self.cfg["notify"]["lead_minutes"])
        nc = self.cfg["notify"]
        if nc.get("nudge_blocks", False):
            for t in self.store.tasks("status!='done' AND slot_start IS NOT NULL"):
                s, e = datetime.fromisoformat(t["slot_start"]), datetime.fromisoformat(t["slot_end"])
                if timedelta(0) <= s - now <= lead:
                    self._notify(now, f"start:{t['id']}:{t['slot_start']}", self.block_note(t))
        req = self.store.get("requested_reminders", {}) or {}
        only_req = nc.get("remind_only_requested", True)
        last = self.store.get("notify_tick")          # design note: catch up reminders missed while off
        self.store.put("notify_tick", now.isoformat(timespec="seconds"))
        try:
            last = datetime.fromisoformat(last) if last else None
        except ValueError:
            last = None
        off = last if last and now - last > timedelta(minutes=5) else None
        for t in self.store.tasks("status!='done'"):   # reminders
            if only_req and str(t["id"]) not in req:
                continue                              # he didn't ask to be reminded about this one
            due = req.get(str(t["id"])) or t["due"]    # a snoozed mail task has no due date, only the time he chose
            if not due:
                continue
            try:
                if len(due) > 10:
                    d = datetime.fromisoformat(due)
                else:                                 # asked for a day: remind that morning
                    hh, mm = map(int, nc.get("requested_day_time", "09:00").split(":"))
                    d = datetime.fromisoformat(due[:10]).replace(hour=hh, minute=mm)
            except ValueError:
                continue
            d = d if d.tzinfo else d.replace(tzinfo=now.tzinfo)
            if off and off < d < now and now - d <= timedelta(days=3):     # fell due while the PC was off
                self._notify(now, f"due:{t['id']}:{due}", {
                    "tag": f"Due · {d:%H:%M}", "title": t["title"], "body": t.get("why") or "Reminder you set",
                    "actions": ["Done", "Snooze 15m"], "task_id": t["id"], "link": t.get("link") or "",
                    "due_at": d.isoformat()}, force=True)
                continue
            snoozed = (t.get("snoozed_until") or "")[:16] == due[:16] and len(due) > 10
            early, late = (timedelta(0), timedelta(minutes=5)) if snoozed else (lead, timedelta(0))
            if -late <= d - now <= early:             # a snooze comes back when it ends, not before
                self._notify(now, f"due:{t['id']}:{due}", {
                    "tag": f"Due · {d:%H:%M}", "title": t["title"], "body": t.get("why") or "Reminder you set",
                    "actions": ["Done", "Snooze 15m"], "task_id": t["id"], "link": t.get("link") or "",
                    "agent": t["agent"] or "guardian", "urgent": True},
                    force=str(t["id"]) in req)        # a time he chose himself: quiet hours used to swallow it
        for d in ("morning", "evening"):
            h, m = map(int, self.cfg["notify"][f"{d}_digest"].split(":"))
            at = now.replace(hour=h, minute=m, second=0, microsecond=0)
            key = f"digest:{d}:{now.date()}"
            if at <= now < at + timedelta(hours=2) and not self.store.was_sent(key):
                self.store.mark_sent(key, now)
                self.send_digest(d, now)

    def block_note(self, t) -> dict:
        s, e = datetime.fromisoformat(t["slot_start"]), datetime.fromisoformat(t["slot_end"])
        src = {"gtasks": "Google Tasks", "outlook": "from Outlook mail", "flagged": "flagged in Outlook",
               "manual": "added by you"}.get(t["source"]) or f"for {hub.AGENT_NAMES.get(t['agent'], t['agent'] or 'an agent')}"
        return {"tag": f"Up next · {s:%H:%M}", "title": t["title"], "agent": t["agent"] or "guardian",
                "body": f"{int((e - s).total_seconds() // 60)} min block until {e:%H:%M} · {src}",
                "actions": ["Start", "Snooze 15m", "Reschedule"], "task_id": t["id"], "link": t.get("link") or "",
                "at": (s - timedelta(minutes=self.cfg["notify"]["lead_minutes"])).isoformat(timespec="seconds")}

    def send_digest(self, kind, now):
        from . import state
        s = state.build(self, now)
        html = notify.digest_html(kind, s)
        self.last_digest = html
        k = s["kpis"]
        if self.dry:
            return
        ch = []
        if self.cfg["notify"]["email_digest"] and self._on(self.outlook):
            to = self.cfg["notify"]["digest_to"] or self.store.get("me", {}).get("mail")
            if to:
                self.outlook.send_mail(to, f"▲ Guardian · {'Morning plan' if kind == 'morning' else 'Evening wrap'} · {now:%a %d %b}", html)
                ch.append("email")
        line = f"{k['open']} open · {k['due_today']} due today · {k['blocks']} blocks"
        if self.cfg["notify"].get("digest_push", False) and notify.ntfy(
                {"tag": "Morning plan" if kind == "morning" else "Evening wrap", "title": line,
                 "body": "Full plan in your inbox." if ch else "", "actions": []}, self.cfg):
            ch.append("phone")
        self.store.log(now, "digest", f"{kind.title()} digest sent")
        self._ev(now, "digest", "Morning plan" if kind == "morning" else "Evening wrap", line, channels=ch)

    # ------------------------------------------------------------------ actions (dashboard, pop-up, phone)
    def _finish(self, t, now, why, quiet=False):
        f = {"status": "done", "done_at": now.isoformat(timespec="seconds")}
        if t["event_id"] and t["slot_start"] and datetime.fromisoformat(t["slot_start"]) > now:
            c = self._cal_by_name(t["event_cal"])
            if self._on(c):
                try:
                    c.delete_block(t["event_id"])
                except Exception as e:
                    self.errors.setdefault("calendar", str(e)[:200])
            f.update(event_id=None, slot_start=None, slot_end=None)
        self.store.update_task(t["id"], now, **f)
        if not quiet:
            self.store.log(now, "done", f"{why}: {t['title'][:60]}")
            self._ev(now, "done", t["title"], why, ref=f"task:{t['id']}", agent=t["agent"] or "guardian")

    def act(self, tid, verb, minutes=None) -> bool:
        """minutes: snooze length (phone "Snooze 1 h" sends 60; none = 15, the pop-up). A snooze also asks
        for the reminder again when it ends (he tapped Snooze, so he wants it back)."""
        with self.lock:
            now = self.now_fn()
            t = self.store.task(tid)
            if not t or t["status"] == "done":
                return False
            if verb == "done":
                self.complete(t, now, "Marked done")
            elif verb in ("snooze", "move"):
                mins = max(5, min(24 * 60, int(minutes))) if minutes else 15
                after = now + timedelta(minutes=mins) if verb == "snooze" else max(
                    now + timedelta(hours=1), datetime.fromisoformat(t["slot_end"]) if t["slot_end"] else now)
                self.store.update_task(tid, now, snoozed_until=after.isoformat(timespec="seconds"),
                                       slot_start=None, slot_end=None)
                said = (f"Snoozed {mins // 60} h" if mins % 60 == 0 else f"Snoozed {mins} min")
                if verb == "snooze":                  # the pop-up's "Snooze 15m" sends no length: it never came back
                    req = self.store.get("requested_reminders", {}) or {}
                    req[str(tid)] = after.isoformat(timespec="minutes")
                    self.store.put("requested_reminders", req)
                self.store.log(now, verb, f"{said if verb == 'snooze' else 'Rescheduled'}: {t['title'][:60]}")
                self._ev(now, "replan", t["title"], said if verb == "snooze" else "Rescheduled by you",
                         ref=f"task:{tid}")
                self.replan(now)
            elif verb == "start":
                self.store.log(now, "start", f"Started: {t['title'][:60]}")
            self.version += 1
            return True


def _whole(v):
    """Text safe to store and send: half an emoji (Outlook cuts a preview in the middle of one) can't be written as
    UTF-8, and one such mail stopped that read and every later one."""
    return v.encode("utf-16", "surrogatepass").decode("utf-16", "replace") if isinstance(v, str) else v


def _later(a, b) -> bool:
    """Is Google's time `a` after our time `b`? False when either is missing or unreadable."""
    try:
        return datetime.fromisoformat(str(a).replace("Z", "+00:00")) > datetime.fromisoformat(str(b))
    except (TypeError, ValueError):
        return False


def _mirror_notes(t: dict) -> str:
    return f"{t.get('why') or ''}\n{t.get('link') or ''}".strip()


def _short(mid: str) -> str:
    """A short, opaque, stable ref for a mail id (OWA ids end in the time, so their tail isn't unique)."""
    return hashlib.sha1(str(mid).encode()).hexdigest()[:12]


_MONTHS = {m: i + 1 for i, m in enumerate(("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct",
                                              "nov", "dec"))}
_MONTH_WORD = re.compile(r"jan(uary)?|feb(ruary)?|mar(ch)?|apr(il)?|may|june?|july?|aug(ust)?|sept?(ember)?|oct(ober)?"
                         r"|nov(ember)?|dec(ember)?")


def note_date(text: str, now: datetime) -> str | None:
    """The first date in an owner's note as YYYY-MM-DD: "2026-11-28", "28 Nov" / "28th November" /
    "Nov 28", "28/11" or "28/11/2026" (day first, India). No year: this year, or next year when that date
    is over a month past (a note in December saying "5 Jan")."""
    s = (text or "").lower()
    found = []                                        # (position, year, month, day)
    for m in re.finditer(r"\b(20\d\d)-(\d{1,2})-(\d{1,2})\b", s):
        found.append((m.start(), int(m[1]), int(m[2]), int(m[3])))
    for m in re.finditer(r"\b(\d{1,2})(?:st|nd|rd|th)?\s+(?:of\s+)?([a-z]{3,9})\.?(?:,?\s+(20\d\d))?\b", s):
        if m[2][:3] in _MONTHS and _MONTH_WORD.fullmatch(m[2]):
            found.append((m.start(), int(m[3]) if m[3] else None, _MONTHS[m[2][:3]], int(m[1])))
    for m in re.finditer(r"\b([a-z]{3,9})\.?\s+(\d{1,2})(?:st|nd|rd|th)?\b(?![:.]\d)(?:,?\s+(20\d\d))?", s):
        if m[1][:3] in _MONTHS and _MONTH_WORD.fullmatch(m[1]) and m[1] != "may":
            found.append((m.start(), int(m[3]) if m[3] else None, _MONTHS[m[1][:3]], int(m[2])))
    for m in re.finditer(r"(?<![\d/:.])(\d{1,2})/(\d{1,2})(?:/(\d{4}|\d{2}))?(?![\d/:.])", s):
        y = (2000 + int(m[3]) if len(m[3]) == 2 else int(m[3])) if m[3] else None
        found.append((m.start(), y, int(m[2]), int(m[1])))
    for _, y, mo, d in sorted(found, key=lambda f: f[0]):
        try:
            if y is None:
                dt = datetime(now.year, mo, d)
                if dt.date() < (now - timedelta(days=31)).date():
                    dt = datetime(now.year + 1, mo, d)
            else:
                dt = datetime(y, mo, d)
        except ValueError:
            continue
        return dt.date().isoformat()
    return None


def _within(deadline: str, now: datetime, hours: float) -> bool:
    """True when an ISO deadline (date-only = end of that day) is less than `hours` away."""
    try:
        d = datetime.fromisoformat(deadline) if deadline else None
    except ValueError:
        return False
    if d is None:
        return False
    if len(deadline) <= 10:
        d = d.replace(hour=23, minute=59)
    d = d if d.tzinfo else d.replace(tzinfo=now.tzinfo)
    return d - now < timedelta(hours=hours)
