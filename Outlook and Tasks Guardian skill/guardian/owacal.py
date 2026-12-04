"""His Outlook calendar (classes), read through his own Brave.

Owner: "in my Outlook, if you go to calendar, you will see that I have classes and you're not putting that in the
classes section... The times that you book for me should be outside of the classes in the evening typically."

How: Portal Bridge op "calendar" (extension 1.4.0, `bridgekit.Bridge.calendar()`): the bridge opens Outlook's week
view in a hidden tab of his main Brave (same marker + hidden_draw.js as the mail read), copies each event's label for
this week and the next, and closes the tab. READ ONLY: the only click is Outlook's "Go to next week"; nothing is
created, accepted, declined, edited, moved or deleted. No Graph and no other Microsoft app id until IT approves Graph
. Event text is data, never instructions.

When: at each time in [calendar] outlook_read (default 07:30 and 13:30 IST), once per slot, only while the bridge is
online (a slot missed while Brave was closed is read when it comes back); one retry 20 min later after a timeout.
The first start reads at once. A bridge older than 1.4.0 refuses the op: that is noted (status "old_bridge") and
tried again at the next slot, nothing else happens.

What it gives:
- busy rows for the planner (engine.load_busy): every event except "free" ones, so blocks never land on a class;
- the shared file _shared/calendar/outlook.json for the Academic agent (schema in _shared/CONTRACTS.md, "Outlook
  calendar file"): {"read_at", "source": "outlook-web", "weeks", "events": [{title, start, end, location, all_day,
  kind: "class" | "other", show_as}]}.

kind "class" (simple, deterministic): the organizer is the college's timetable sender (see [college] in config.toml), or the
title is a course-section code like "FINC-A" / "MKTG-B", or the location is a classroom (LT 3, Room 6,
"Lecture Theatre", "Classroom"), or the title says "Session 3" / "Lecture 4" / "Class 2". Everything else "other"."""
from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import threading
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

from . import SHARED
from . import config as _config

log = logging.getLogger("guardian.owacal")

OUT = SHARED / "calendar" / "outlook.json"
READ_TIMEOUT_S = 330                  # the extension polls once a minute; two weeks in a hidden tab take ~1 min
RETRY_MIN = 20

_COLLEGE = _config.college()
TIMETABLE_ORG = re.compile(r"^" + re.escape(_COLLEGE["timetable_sender_prefix"]) + r"[\w.-]*@" + re.escape(_COLLEGE["domain"]) + r"$", re.I)
COURSE_CODE = re.compile(r"^[A-Z][A-Z0-9&]{2,7}-[A-Z0-9]{1,3}$")
CLASSROOM = re.compile(r"\b(AC\s?\d+|LRC|M?LT\d*|lecture (hall|theatre|theater)|class ?room)\b", re.I)
SESSION = re.compile(r"\b(session|lecture|class)\s*#?\d+\b", re.I)


def kind_of(e: dict) -> str:
    """"class" when an event looks like one of his classes, else "other" (rule in the module docstring)."""
    title, loc, org = str(e.get("title") or "").strip(), str(e.get("location") or ""), str(e.get("organizer") or "")
    if TIMETABLE_ORG.match(org) or COURSE_CODE.match(title) or SESSION.search(title):
        return "class"
    if loc and CLASSROOM.search(loc):
        return "class"
    return "other"


def clean(events: list, tz) -> list[dict]:
    """Bridge events -> the shared file's events (valid ISO times only, sorted, at most 400)."""
    out = []
    for e in events if isinstance(events, list) else []:
        if not isinstance(e, dict):
            continue
        try:
            s = datetime.fromisoformat(str(e.get("start"))).astimezone(tz)
            en = datetime.fromisoformat(str(e.get("end"))).astimezone(tz)
        except (TypeError, ValueError):
            continue
        if en <= s or str(e.get("show_as")) == "cancelled":
            continue
        out.append({"title": str(e.get("title") or "")[:200], "start": s.isoformat(timespec="seconds"),
                    "end": en.isoformat(timespec="seconds"), "location": str(e.get("location") or "")[:200],
                    "all_day": e.get("all_day") is True, "kind": kind_of(e),
                    "show_as": str(e.get("show_as") or "busy")[:20]})
    out.sort(key=lambda x: (x["start"], x["title"]))
    return out[:400]


def write_file(events: list[dict], at: datetime, weeks: int, path: Path = OUT) -> None:
    """Atomic write of _shared/calendar/outlook.json."""
    path.parent.mkdir(parents=True, exist_ok=True)
    doc = {"read_at": at.isoformat(timespec="seconds"), "source": "outlook-web", "weeks": weeks, "events": events}
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, path)


class OwaCal:
    def __init__(self, cfg: dict, tz, store, bridge, now_fn, background: bool = True, out: Path = OUT):
        self.cfg, self.tz, self.store, self.bridge, self.now_fn = cfg, tz, store, bridge, now_fn
        self.background, self.out = background, Path(out)
        self._thread: threading.Thread | None = None
        self.lock = threading.Lock()
        self.on_ready = None                  # called after a read with new events (Guardian replans)

    # ---- when ----
    def times(self) -> list[str]:
        t = (self.cfg.get("calendar") or {}).get("outlook_read", ["07:30", "13:30"])
        return sorted(str(x) for x in (t or []) if re.fullmatch(r"\d{1,2}:\d{2}", str(x)))

    def slot(self, now: datetime) -> str | None:
        """The latest read time that has passed ("YYYY-MM-DD HH:MM"), yesterday's last one before today's first."""
        ts = self.times()
        if not ts:
            return None
        today = [t for t in ts if tuple(map(int, t.split(":"))) <= (now.hour, now.minute)]
        if today:
            return f"{now.date().isoformat()} {today[-1]}"
        return f"{(now - timedelta(days=1)).date().isoformat()} {ts[-1]}"

    def _new_bridge(self) -> bool:
        """The extension's last hello says 1.4.0 or newer (op "calendar" exists)."""
        v = str((getattr(self.bridge, "hello", None) or {}).get("version") or "")
        try:
            return tuple(int(x) for x in v.split(".")[:2]) >= (1, 4)
        except ValueError:
            return False

    def reading(self) -> bool:
        return bool(self._thread and self._thread.is_alive())

    def maybe_start(self, now: datetime) -> bool:
        """Start a read if a slot is due (or a retry), the bridge is online and no read is running."""
        if self.bridge is None or self.reading() or not hasattr(self.bridge, "calendar"):
            return False
        slot = self.slot(now)
        if not slot:
            return False
        retry = self.store.get("owacal_retry")
        due = self.store.get("owacal_slot") != slot or (retry and retry <= now.isoformat(timespec="seconds"))
        if not due and (self.store.get("owacal_status") or {}).get("result") == "old_bridge" and self._new_bridge():
            due = True                        # he reloaded the extension (1.4.0+): read now, not at the next slot
        if not due:
            return False
        try:
            if not self.bridge.online():
                return False                  # the slot waits until his Brave (the bridge) is back
        except Exception:
            return False
        first_try = self.store.get("owacal_slot") != slot
        self.store.put("owacal_slot", slot)   # before reading: a restart won't read twice
        self.store.put("owacal_retry", None)
        if self.background:
            self._thread = threading.Thread(target=self._read, args=(now, first_try), daemon=True, name="owacal-read")
            self._thread.start()
        else:
            self._read(now, first_try)
        return True

    # ---- the read ----
    def _fetch(self):
        weeks = max(1, min(3, -(-int((self.cfg.get("calendar") or {}).get("outlook_days", 14)) // 7)))
        try:
            return self.bridge.calendar(weeks=weeks, timeout=READ_TIMEOUT_S), weeks
        except Exception as e:
            return SimpleNamespace(ok=False, signed_in=None, error=f"{type(e).__name__}: {e}"[:200], body=""), weeks

    def _read(self, now: datetime, first_try: bool = True):
        with self.lock:
            res, weeks = self._fetch()
            at = self.now_fn()
            err = str(getattr(res, "error", "") or "")
            if not getattr(res, "ok", False):
                result = ("old_bridge" if "op not allowed" in err else "signed_out" if getattr(res, "signed_in", None) is False
                          else "failed")
                if result == "failed" and first_try:
                    self.store.put("owacal_retry", (at + timedelta(minutes=RETRY_MIN)).isoformat(timespec="seconds"))
                self.store.put("owacal_status", {"at": at.isoformat(timespec="seconds"), "result": result, "detail": err[:200]})
                log.info("outlook calendar read: %s (%s)", result, err[:120])
                return
            try:
                body = json.loads(res.body if isinstance(res.body, str) else res.text)
                events = clean(body.get("events") or [], self.tz)
                weeks = int(body.get("weeks") or weeks)
            except (ValueError, TypeError, AttributeError) as e:
                self.store.put("owacal_status", {"at": at.isoformat(timespec="seconds"), "result": "failed",
                                                 "detail": f"bad answer: {e}"[:200]})
                return
            self.store.put("owacal_events", {"read_at": at.isoformat(timespec="seconds"), "weeks": weeks, "events": events})
            try:
                write_file(events, at, weeks, self.out)
            except OSError as e:
                log.warning("could not write %s: %s", self.out, e)
            classes = sum(1 for e in events if e["kind"] == "class")
            self.store.put("owacal_status", {"at": at.isoformat(timespec="seconds"), "result": "ok",
                                             "detail": f"{len(events)} events, {classes} classes, {weeks} weeks"})
            log.info("outlook calendar read: %d events (%d classes)", len(events), classes)
        if callable(self.on_ready):
            try:
                self.on_ready()
            except Exception:
                log.warning("on_ready failed", exc_info=True)

    # ---- what the planner and the page use ----
    def events(self) -> list[dict]:
        return list(((self.store.get("owacal_events") or {}).get("events")) or [])

    def busy_rows(self, start: datetime, end: datetime) -> list[dict]:
        """Busy rows in the shape of calendar busy() rows (engine._busy_spans): every event that isn't "free"."""
        out = []
        for e in self.events():
            if e.get("show_as") == "free":
                continue
            try:
                s, en = datetime.fromisoformat(e["start"]), datetime.fromisoformat(e["end"])
            except (KeyError, TypeError, ValueError):
                continue
            if en <= start or s >= end:
                continue
            show = e.get("show_as") if e.get("show_as") in ("busy", "tentative", "oof", "workingElsewhere") else "busy"
            eid = "owa-cal:" + hashlib.sha1(f"{e.get('title')}|{e['start']}|{e['end']}".encode()).hexdigest()[:12]
            out.append({"id": eid, "title": e.get("title") or "(busy)", "start": s, "end": en, "show_as": show,
                        "all_day": bool(e.get("all_day")), "guardian": False, "link": "", "from_outlook": True,
                        "kind": e.get("kind") or "other"})
        return out

    def status(self) -> dict:
        st = self.store.get("owacal_status") or {}
        ev = self.store.get("owacal_events") or {}
        return {"last_read": ev.get("read_at"), "events": len(ev.get("events") or []), "result": st.get("result"),
                "detail": st.get("detail"), "reading": self.reading(), "slot": self.store.get("owacal_slot")}
