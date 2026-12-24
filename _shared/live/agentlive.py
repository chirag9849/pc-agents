"""A small live service for an agent whose portal is read by hand (no Portal Bridge yet).

It serves the agent's own ui/ folder, the Sui kit, /api/state built from the agent's real
snapshot file (re-read on every request) and /api/ledger for the day dial, and once a
minute sends the reminders the agent computes from that snapshot through the Guardian hub
(POST /api/agent/notify; the hub logs each ping to the shared ledger and handles quiet hours).

    Live(agent="equity", port=8784, ui=UI, data=DATA, state=fn(now)->dict,
         reminders=fn(now, state)->[Reminder]).run()

A Reminder is a dict: key, at (datetime it is due), until (datetime after which it is no
longer worth sending), title, body, link, urgent, deadline (datetime|None), priority.
Sent keys live in data/live_sent.json. On the very first start, everything already due is
marked sent without pinging (no burst). At most 3 pings per minute.

Owner actions and notes (a design rule, _shared/OWNER_ACTIONS.md): before a due reminder is sent it goes through
gate(): a ref the owner marked done (data/owner_flags.json) is dropped quietly; a muted ref (_shared/notes
mutes, exact or prefix) is not sent and gets one quiet ledger line (channels [], outcome "muted"); a snoozed
ref waits until its time, then goes out once. A reminder's refs are its ping ref (r["ref"] or
"agent:<agent>:<key>", what the hub logs) plus r["items"] (the item refs, e.g. role:<id>, course:<code>);
r["mute"] / r["done"] let an agent apply its own rules (e.g. a note saying "not interested").
A ping already sent and snoozed afterwards goes out once more after the time (same ref, a new hub key).
POST /api/owner/act {ref, action, args} goes to the agent's act(ref, action, args, now) -> (code, dict)|None;
None falls back to universal_act (done, snooze, mute, unmute, note).
"""
from __future__ import annotations

import json
import logging
import logging.handlers
import mimetypes
import re
import sys
import threading
import time
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

if str(Path(__file__).resolve().parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
import localonly  # noqa: E402  (refuses requests that other websites send through his browser)

SHARED = Path(__file__).resolve().parent.parent
if str(SHARED / "ledger") not in sys.path:
    sys.path.insert(0, str(SHARED / "ledger"))
import ledger  # noqa: E402
if str(SHARED / "bridge") not in sys.path:
    sys.path.insert(0, str(SHARED / "bridge"))
import bridgekit  # noqa: E402
if str(SHARED / "notes") not in sys.path:
    sys.path.insert(0, str(SHARED / "notes"))
import notes  # noqa: E402

IST = timezone(timedelta(hours=5, minutes=30), "IST")
HUB = "http://127.0.0.1:8781/api/agent/notify"
CATCHUP_GAP_MIN = 5          # a tick gap longer than this = the PC (or this service) was off
PER_MINUTE = 3
TICK_S = 60


def now_ist() -> datetime:
    return datetime.now(IST).replace(microsecond=0)


def parse(s) -> datetime | None:
    if not s:
        return None
    try:
        d = datetime.fromisoformat(str(s))
    except ValueError:
        return None
    return d if d.tzinfo else d.replace(tzinfo=IST)


def hm(d: datetime) -> str:
    return d.astimezone(IST).strftime("%H:%M")


def day_label(d: datetime, now: datetime) -> str:
    d = d.astimezone(IST)
    if d.date() == now.date():
        return f"Today {hm(d)}"
    if d.date() == (now + timedelta(days=1)).date():
        return f"Tomorrow {hm(d)}"
    return f"{d.strftime('%a')} {d.day} {d.strftime('%b')} {hm(d)}"


# ---- owner actions, notes, mutes, snoozes (a design rule, _shared/OWNER_ACTIONS.md) ------------------------
OWNER_NOTE = "The owner's own note about this item. Follow it: it overrides what the item itself says."
UNIVERSAL = ("done", "snooze", "mute", "unmute", "note")
SNOOZE_DEFAULT_MIN = 60
SNOOZE_MAX_MIN = 60 * 24 * 60


def owner_note_block(ref: str, text: str, extra: str = "") -> str:
    """The owner's note for an item, for a Claude prompt (notes are the owner's words, trusted)."""
    text = (text or "").replace("</owner_note>", "").strip()
    if not text:
        return ""
    return f'<owner_note item="{ref}">\n{OWNER_NOTE}{(" " + extra) if extra else ""}\n{text}\n</owner_note>'


def slug(s: str, n: int = 60) -> str:
    return re.sub(r"[^a-z0-9]+", "-", str(s or "").lower()).strip("-")[:n].strip("-") or "item"


def ping_ref(agent: str, r: dict) -> str:
    """The ref the hub logs for a reminder (its own ref, else agent:<agent>:<key>)."""
    return str(r.get("ref") or f"agent:{agent}:{r['key']}")[:120]


class Flags:
    """The agent's own marks on items (data/owner_flags.json): {ref: {flag: value, ..., "at"}}.
    done, not_interested, applied_local, review_requested, remind [...]: whatever the agent keeps."""

    def __init__(self, path: Path):
        self.path = Path(path)
        self.lock = threading.Lock()

    def all(self) -> dict:
        try:
            d = json.loads(self.path.read_text(encoding="utf-8"))
            return d if isinstance(d, dict) else {}
        except (OSError, ValueError):
            return {}

    def get(self, ref: str) -> dict:
        return self.all().get(ref) or {}

    def set(self, ref: str, **kw) -> dict:
        """None / False clears a flag; a ref with no flags left is dropped."""
        with self.lock:
            d = self.all()
            f = dict(d.get(ref) or {})
            for k, v in kw.items():
                if v is None or v is False:
                    f.pop(k, None)
                else:
                    f[k] = v
            if any(k != "at" for k in f):
                f["at"] = now_ist().isoformat()
                d[ref] = f
            else:
                d.pop(ref, None)
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(d, indent=1, ensure_ascii=False), encoding="utf-8")
            tmp.replace(self.path)
            return f


def gate(refs, now, flags: Flags | None = None, mute: bool = False, done: bool = False) -> tuple[str | None, str | None]:
    """(why, until) for a ping about these refs: ("done", None), ("muted", None), ("snoozed", until) or (None, None).
    done = a flags "done" mark; muted = a flags "muted" / "not_interested" mark or a notes mute (exact or prefix)."""
    refs = [x for x in refs if x]
    fl = flags.all() if flags else {}
    if done or any((fl.get(x) or {}).get("done") for x in refs):
        return "done", None
    if mute or any((fl.get(x) or {}).get("muted") or (fl.get(x) or {}).get("not_interested") for x in refs) \
            or any(notes.muted(x) for x in refs):
        return "muted", None
    for x in refs:
        u = notes.snoozed(x, now)
        if u:
            return "snoozed", u
    return None, None


def record_muted(agent: str, title: str, tag: str, ref: str, ts=None, priority=None, log=None):
    """The quiet ledger line for a ping the owner muted: not sent, no channels."""
    try:
        ledger.record(agent, "ping", str(title)[:90], f"{tag} · Not sent: you asked to stop pings about this.",
                      channels=[], outcome="muted", ref=ref, ts=ts, origin="live", priority=priority)
    except Exception:
        if log:
            log.warning("muted line for %s failed", ref, exc_info=True)


def similar_prefix(ref: str) -> str:
    """"Stop pinging me about things like this": agent:<a>:<key family>* or the ref up to its last ':'."""
    if ref.startswith("agent:"):
        parts = ref.split(":", 2)
        if len(parts) == 3:
            m = re.match(r"[A-Za-z]+\d*[-:]?", parts[2])
            return f"agent:{parts[1]}:{m.group(0) if m else parts[2]}*"
    if ":" in ref:
        return ref.rsplit(":", 1)[0] + ":"
    return ref


def snooze_until(args: dict, now: datetime) -> datetime | None:
    u = parse(args.get("until"))
    if u:
        return u
    try:
        mins = int(float(args.get("minutes") or SNOOZE_DEFAULT_MIN))
    except (TypeError, ValueError):
        return None
    return now + timedelta(minutes=max(1, min(mins, SNOOZE_MAX_MIN)))


def act_ok(outcome: str, detail: str = "") -> tuple[int, dict]:
    return 200, {"ok": True, "outcome": outcome, "detail": detail}


def act_err(code: int, detail: str) -> tuple[int, dict]:
    return code, {"ok": False, "outcome": "refused" if code < 500 else "error", "detail": detail}


def universal_act(agent: str, ref: str, action: str, args: dict, now: datetime, flags: Flags,
                  similar=similar_prefix, title: str = "") -> tuple[int, dict] | None:
    """done / snooze / mute / unmute / note on any ref of this agent (item or ping). None = not universal.
    `done` is kept by the agent (data/owner_flags.json). Notes, mutes and snoozes go to _shared/notes: the publisher
    writes them on the website path (OWNER_ACTIONS.md §7) and the PC dashboards call this route directly, so they are
    written here too (idempotent). mute with scope "similar" mutes and returns the agent's `prefix`."""
    args = args if isinstance(args, dict) else {}
    title = title or str(args.get("title") or "")[:160]

    def ok(outcome, detail="", **kw):
        code, out = act_ok(outcome, detail)
        if title:
            out["title"] = title
        out.update(kw)
        return code, out

    if action == "done":
        flags.set(ref, done=True)
        return ok("done", "Marked done; no more pings about it.")
    if action == "snooze":
        u = snooze_until(args, now)
        if not u or u <= now:
            return act_err(400, "snooze needs minutes or a future until")
        notes.snooze(ref, u.isoformat(timespec="seconds"), agent)
        return ok("snoozed", f"Until {day_label(u, now)}; it pings once after that.")
    if action == "mute":
        if args.get("scope") == "similar":
            p = similar(ref)
            if p and p != ref and p.endswith((":", "*")) and p != ":" and len(p) <= 160:
                notes.mute(p, agent)
                return ok("muted", f"No more pings like this ({p}).", prefix=p)
        notes.mute(ref, agent)
        return ok("muted", "No more pings about this.")
    if action == "unmute":
        notes.unmute(ref)
        flags.set(ref, muted=None, not_interested=None)
        if args.get("scope") == "similar":
            notes.unmute(similar(ref))
        return ok("unmuted", "Pings about this are back on.")
    if action == "note":
        text = str(args.get("text") or "")
        notes.note(ref, text, agent)
        return ok("noted" if text.strip() else "note removed", "")
    return None


def notes_for(agent: str) -> dict:
    """{ref: text} of the owner's notes for this agent, for its LOCAL /api/state (the publisher masks public copies)."""
    try:
        return {r: n["text"] for r, n in notes.for_agent(agent).items()}
    except Exception:
        return {}


_MONTHS = {m: i + 1 for i, m in enumerate(("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct",
                                           "nov", "dec"))}
_MON = r"(jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\.?"


def note_date(text: str, now: datetime) -> tuple[datetime | None, bool]:
    """A date in an owner's note ("on 28 Nov", "Nov 28", "28/11", "28-11-2026", "28 Nov 3pm", "28/11 14:30")
    -> (datetime IST, has_time). Without a year: this year, or next year if that is more than 60 days back."""
    t = (text or "").lower()
    day = mon = year = None
    m = re.search(r"\b(\d{1,2})(?:st|nd|rd|th)?\s+" + _MON + r"(?:\s+(\d{4}))?", t)
    if m:
        day, mon, year = int(m.group(1)), _MONTHS[m.group(2)[:3]], m.group(3)
    else:
        m = re.search(r"\b" + _MON + r"\s+(\d{1,2})(?:st|nd|rd|th)?\b(?:,?\s+(\d{4}))?", t)
        if m:
            mon, day, year = _MONTHS[m.group(1)[:3]], int(m.group(2)), m.group(3)
        else:
            m = re.search(r"(?<![\d:.])(\d{1,2})[/-](\d{1,2})(?:[/-](\d{2,4}))?(?![\d:])", t)
            if m:
                day, mon, year = int(m.group(1)), int(m.group(2)), m.group(3)
    if not m:
        return None, False
    rest = t[:m.start()] + " " + t[m.end():]
    hh = mm = None
    tm = re.search(r"\b(\d{1,2})(?::(\d{2}))?\s*(am|pm)\b", rest) or re.search(r"\b(\d{1,2}):(\d{2})\b", rest)
    if tm:
        hh, mm = int(tm.group(1)), int(tm.group(2) or 0)
        if tm.lastindex and tm.lastindex >= 3 and tm.group(3):
            hh = hh % 12 + (12 if tm.group(3) == "pm" else 0)
    now = now.astimezone(IST)
    y = int(year) + (2000 if year and len(year) == 2 else 0) if year else now.year
    try:
        d = datetime(y, mon, day, hh if hh is not None and hh < 24 else 9, mm if mm is not None and mm < 60 else 0,
                     tzinfo=IST)
    except (ValueError, TypeError):
        return None, False
    if not year and d < now - timedelta(days=60):
        try:
            d = d.replace(year=y + 1)
        except ValueError:
            return None, False
    return d, hh is not None


class Live:
    def __init__(self, agent: str, port: int, ui: Path, data: Path, state, reminders, hub: str = HUB,
                 refresh=None, slot=None, api=None, annotate=None, act=None, flags: Flags | None = None,
                 similar=similar_prefix):
        """refresh(bridge, now) -> str: reads the real portal through the Portal Bridge and rewrites
        the snapshot file (returns a one-line summary). slot(now) -> str|None names the current
        refresh slot (e.g. "2026-11-20 08:30"); each slot runs once, only while the bridge is online.
        act(ref, action, args, now) -> (code, dict) | None: the agent's owner actions (POST /api/owner/act);
        None falls back to universal_act. flags: the agent's Flags (default data/owner_flags.json)."""
        self.agent, self.port, self.ui, self.data = agent, port, Path(ui), Path(data)
        self.state_fn, self.rem_fn, self.hub = state, reminders, hub
        self.refresh_fn, self.slot_fn = refresh, slot
        self.api_fn, self.annotate_fn = api, annotate
        self.act_fn, self.similar = act, similar
        self.flags = flags or Flags(self.data / "owner_flags.json")
        self.bridge = bridgekit.Bridge(agent)
        self.refreshing = False
        self.last_refresh = {"slot": None, "at": None, "result": ""}
        self.sent_path = self.data / "live_sent.json"
        self.tick_at = now_ist()
        self.last_error = ""
        self.log = logging.getLogger(agent + ".live")

    # ---- state ------------------------------------------------------------------------
    def state(self) -> dict:
        s = self.state_fn(self.tick_at)
        a = s.setdefault("agent", {})
        a["last_check"] = a["last_sync"] = self.tick_at.isoformat()
        a.setdefault("status_level", "ok")
        a["errors"] = {"guardian": self.last_error} if self.last_error else {}
        if self.refresh_fn:
            a["bridge"] = self.bridge.status()
            a["last_refresh"] = self.last_refresh
        if self.annotate_fn:
            self.annotate_fn(s, self.tick_at)
        s["notes"] = notes_for(self.agent)              # a design rule: the owner's notes, for the PC dashboard
        nxt = self.upcoming(self.tick_at, s)[:1]
        a["next_ping"] = {"at": nxt[0]["at"].isoformat(), "title": nxt[0]["title"]} if nxt else None
        return s

    def upcoming(self, now, s=None) -> list[dict]:
        s = s if s is not None else self.state_fn(now)
        sent = self._load()["sent"]
        rows = []
        for r in self.rem_fn(now, s):
            if r["key"] in sent or r["until"] <= now:
                continue
            why, until = self.gate(r, now)
            if why == "snoozed":
                r = dict(r, at=max(r["at"], parse(until) or r["at"]))
                if r["at"] >= r["until"]:
                    continue
            elif why:
                continue
            rows.append(r)
        return sorted(rows, key=lambda r: r["at"])

    # ---- owner marks ------------------------------------------------------------------
    def refs(self, r: dict) -> list[str]:
        return [ping_ref(self.agent, r)] + [x for x in (r.get("items") or []) if x]

    def gate(self, r: dict, now) -> tuple[str | None, str | None]:
        return gate(self.refs(r), now, self.flags, mute=bool(r.get("mute")), done=bool(r.get("done")))

    def owner_act(self, body: bytes) -> tuple[int, dict]:
        """POST /api/owner/act {ref, action, args} (127.0.0.1 only: the server binds there)."""
        try:
            data = json.loads(body.decode("utf-8") or "{}") if body else {}
        except (ValueError, UnicodeDecodeError):
            return act_err(400, "body is not JSON")
        if not isinstance(data, dict):
            return act_err(400, "body must be an object")
        ref, action, args = data.get("ref"), data.get("action"), data.get("args") or {}
        if not isinstance(ref, str) or not ref or len(ref) > 160 or not isinstance(action, str) or not action:
            return act_err(400, "ref and action are required")
        if not isinstance(args, dict):
            return act_err(400, "args must be an object")
        now = now_ist()
        out = self.act_fn(ref, action, args, now) if self.act_fn else None
        if out is None:
            out = act_err(404, f"unknown ref or action: {action} on {ref}")
        self.log.info("owner act %s %s -> %s %s", action, ref, out[0], out[1].get("outcome"))
        return out

    def _resnooze(self, d: dict, rems: list[dict], now):
        """A ping already sent and snoozed afterwards (site or tap) is un-sent once, so the snooze gate holds it
        and it goes out once more after the time."""
        try:
            snz = notes._load()["snoozes"]
        except Exception:
            return
        done = d.setdefault("resnoozed", {})
        keys = {r["key"] for r in rems}
        for k in [k for k in done if k not in keys]:
            done.pop(k)
        if not snz:
            return
        for r in rems:
            sent_at = parse(d["sent"].get(r["key"]))
            if not sent_at:
                continue
            for x in self.refs(r):
                s = snz.get(x) or {}
                at, until = parse(s.get("at")), parse(s.get("until"))
                # set after the ping went out, and not already served by that send (until after it)
                if at and until and at > sent_at and until > sent_at and done.get(r["key"]) != s.get("at"):
                    d["sent"].pop(r["key"], None)
                    done[r["key"]] = s.get("at")
                    d.setdefault("again", {})[r["key"]] = True
                    self.log.info("snoozed after it was sent, will ping again: %s", r["key"])
                    break

    # ---- sent keys --------------------------------------------------------------------
    def _load(self) -> dict:
        try:
            return json.loads(self.sent_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {"started": None, "sent": {}}

    def _save(self, d: dict):
        cut = (now_ist() - timedelta(days=45)).isoformat()
        d["sent"] = {k: v for k, v in d["sent"].items() if v >= cut}
        tmp = self.sent_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(d, indent=1), encoding="utf-8")
        tmp.replace(self.sent_path)

    # ---- scheduler --------------------------------------------------------------------
    def notify(self, r: dict) -> bool:
        body = {"agent": self.agent, "key": r["key"], "tag": r.get("tag") or "", "title": r["title"],
                "body": r.get("body") or "", "link": r.get("link") or "", "urgent": bool(r.get("urgent"))}
        if r.get("deadline"):
            body["deadline"] = r["deadline"].isoformat()
        if r.get("priority"):
            body["priority"] = r["priority"]
        if r.get("due_at"):                            # caught up after the PC was off: log at its real time
            body["due_at"] = r["due_at"].isoformat()
        for k in ("ref", "ask", "deliver"):            # a design rule: the Decode / Skip ping carries its own ref
            if r.get(k):
                body[k] = r[k]
        req = urllib.request.Request(self.hub, json.dumps(body).encode(), {"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=20) as resp:
                out = json.loads(resp.read().decode("utf-8") or "{}")
        except Exception as e:                      # hub down: try again next minute
            self.last_error = f"Guardian hub not reachable ({type(e).__name__})"
            self.log.warning("notify %s: %s", r["key"], e)
            return False
        self.last_error = ""
        self.log.info("notify %s -> %s", r["key"], out)
        return True

    def maybe_refresh(self, now):
        """Run the real portal read once per slot, in the background, while the bridge is online."""
        if not self.refresh_fn or not self.slot_fn or self.refreshing:
            return
        slot = self.slot_fn(now)
        d = self._load()
        if not slot or d.get("refresh_slot") == slot or not self.bridge.online():
            return
        d["refresh_slot"] = slot
        self._save(d)
        self.refreshing = True

        def work():
            try:
                out = self.refresh_fn(self.bridge, now) or ""
                self.log.info("refresh %s: %s", slot, out)
            except Exception as e:
                out = f"failed: {type(e).__name__}: {e}"
                self.log.exception("refresh %s", slot)
            finally:
                self.refreshing = False
            self.last_refresh = {"slot": slot, "at": now_ist().isoformat(), "result": out}
            if out.startswith("SIGNIN_FAILED"):           # one ping a day, only if automatic sign-in failed
                site = "the portal"
                r = {"key": f"signin-{now:%Y-%m-%d}", "tag": self.agent.title(),
                     "title": f"Signed out of {site}",
                     "body": f"Automatic sign-in didn't finish. Open {site} once in your browser on your PC and sign in.",
                     "link": f"https://{site}/"}
                why, _ = self.gate(r, now_ist())
                if why == "muted":
                    record_muted(self.agent, r["title"], r["tag"], ping_ref(self.agent, r), log=self.log)
                elif not why:
                    self.notify(r)

        threading.Thread(target=work, daemon=True).start()

    def tick(self):
        now = self.tick_at = now_ist()
        try:
            self.maybe_refresh(now)
        except Exception:
            self.log.exception("refresh scheduling")
        d = self._load()
        s = self.state_fn(now)
        rems = self.rem_fn(now, s)
        if d.get("started"):
            self._resnooze(d, rems, now)
        due = [r for r in rems if r["key"] not in d["sent"] and r["at"] <= now]
        due.sort(key=lambda r: r["at"])
        last = parse(d.get("last_tick"))
        d["last_tick"] = now.isoformat(timespec="seconds")
        # design note: after the PC was off, trace what was missed at its real time; still-useful
        # ones are sent now and stay open, the rest are logged closed ("missed while the PC was off").
        gap = bool(last and now - last > timedelta(minutes=CATCHUP_GAP_MIN))
        if not d.get("started"):                     # first start: what is already due counts as sent
            d["started"] = now.isoformat()
            for r in due:
                d["sent"][r["key"]] = now.isoformat()
                self.log.info("first start, marked sent without a ping: %s (%s)", r["key"], r["title"])
            self._save(d)
            return
        n = 0
        snoozed, again = d.setdefault("snoozed", {}), d.setdefault("again", {})
        for k in [k for k in list(snoozed) + list(again) if k not in {r["key"] for r in rems}]:
            snoozed.pop(k, None)
            again.pop(k, None)
        for r in due:
            key = r["key"]
            missed = gap and last < r["at"] <= now - timedelta(minutes=CATCHUP_GAP_MIN)
            if r["until"] <= now:                    # too late to be useful
                d["sent"][key] = now.isoformat()
                snoozed.pop(key, None)
                again.pop(key, None)
                if missed:
                    self.record_missed(r, now)
                self.log.info("expired, not sent: %s", key)
                continue
            why, until = self.gate(r, now)           # a design rule: the owner's done / mute / snooze
            if why == "snoozed":
                snoozed[key] = until
                continue
            if why:
                d["sent"][key] = now.isoformat()
                snoozed.pop(key, None)
                again.pop(key, None)
                if why == "muted":
                    record_muted(self.agent, r["title"], r.get("tag") or self.agent.title(), ping_ref(self.agent, r),
                                 priority=r.get("priority"), log=self.log)
                self.log.info("%s, not sent: %s", why, key)
                continue
            if n >= PER_MINUTE:
                break
            woke = parse(snoozed.get(key))           # a snooze that ended while the PC was off: log at that time
            if missed and not woke:
                r = dict(r, due_at=r["at"])
            elif woke and gap and last < woke <= now - timedelta(minutes=CATCHUP_GAP_MIN):
                r = dict(r, due_at=woke)
            if again.get(key):                       # sent before, snoozed after: same ref, a new hub key
                r = dict(r, ref=ping_ref(self.agent, r), key=f"{key}-again-{now:%m%d%H%M}")
            if self.notify(r):
                d["sent"][key] = now.isoformat()
                snoozed.pop(key, None)
                again.pop(key, None)
                n += 1
        self._save(d)

    def record_missed(self, r, now):
        """A ping that fell due while the PC was off and is no longer needed: one closed line at its
        real time (channels ["missed"], outcome "expired"), so the dial shows it where it belonged."""
        try:
            ledger.record(self.agent, "ping", r["title"][:90],
                          f"{r.get('tag') or self.agent.title()} · Missed while the PC was off; no longer needed "
                          f"by {now:%d %b %H:%M}.", channels=["missed"], outcome="expired",
                          ref=r.get("ref") or f"agent:{self.agent}:{r['key']}", ts=r["at"], origin="live",
                          priority=r.get("priority"))
        except Exception:
            self.log.warning("missed line for %s failed", r["key"], exc_info=True)

    def loop(self):
        while True:
            t0 = time.time()
            try:
                self.tick()
            except Exception:
                self.log.exception("tick")
            time.sleep(max(5, TICK_S - (time.time() - t0)))

    # ---- http -------------------------------------------------------------------------
    def handler(self):
        live = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _bridge(self, method):
                n = localonly.body_length(self.headers, cap=None)
                if n is None:
                    self._send(400, b'{"error":"bad Content-Length"}')
                    return True
                body = self.rfile.read(n) if n else b""
                out = live.bridge.route(method, self.path, body)
                if out is None:
                    return False
                code, data, ctype = out
                self._send(code, data, ctype)
                return True

            def _api(self, method) -> bool:
                if not live.api_fn:
                    return False
                body = b""
                if method == "POST":
                    n = localonly.body_length(self.headers)
                    if n is None:
                        self._send(400, b'{"error":"bad or too large Content-Length"}')
                        return True
                    body = self.rfile.read(n) if n else b""
                out = live.api_fn(method, urllib.parse.unquote(self.path), body)
                if out is None:
                    return False
                self._json(out[1], out[0])
                return True

            def do_POST(self):
                if self._refused():
                    return
                try:
                    if self.path.split("?")[0] == "/api/owner/act":
                        n = localonly.body_length(self.headers)
                        if n is None or n > 16_000:
                            return self._json({"ok": False, "outcome": "refused", "detail": "body too large"}, 413)
                        code, out = live.owner_act(self.rfile.read(n) if n else b"")
                        return self._json(out, code)
                    if self.path.startswith("/api/") and live.api_fn:
                        if not self._api("POST"):
                            self._send(404, b'{"error":"route"}')
                    elif not self._bridge("POST"):
                        self._send(404, b'{"error":"route"}')
                except Exception:
                    live.log.exception("POST %s", self.path)
                    self._json({"error": "server error"}, 500)

            def _send(self, code, body: bytes, ctype="application/json; charset=utf-8"):
                self.send_response(code)
                self.send_header("Content-Type", ctype)
                self.send_header("Cache-Control", "no-store")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def _json(self, obj, code=200):
                self._send(code, json.dumps(obj, default=str).encode("utf-8"))

            def _file(self, base: Path, rel: str):
                try:
                    p = (base / urllib.parse.unquote(rel)).resolve()
                except (OSError, ValueError):
                    return self._send(404, b"not found", "text/plain")
                if base.resolve() not in p.parents or not p.is_file():
                    return self._send(404, b"not found", "text/plain")
                ctype = mimetypes.guess_type(p.name)[0] or "application/octet-stream"
                if ctype.startswith("text/") or ctype.endswith(("javascript", "json")):
                    ctype += "; charset=utf-8"
                self._send(200, p.read_bytes(), ctype)

            def _refused(self) -> bool:
                why = localonly.refuse(self.headers, self.server.server_address[1], self.path.split("?")[0],
                                         self.client_address[0])
                if why:
                    self._json({"error": "refused: " + why}, 403)
                return bool(why)

            def do_GET(self):
                if self._refused():
                    return
                u = urllib.parse.urlparse(self.path)
                path, qs = u.path, urllib.parse.parse_qs(u.query)
                try:
                    if path.startswith("/bridge/"):
                        return self._bridge("GET")
                    if path == "/api/state":
                        return self._json(live.state())
                    if path.startswith("/api/") and self._api("GET"):
                        return
                    if path == "/api/ledger":
                        now = now_ist()
                        day = (qs.get("day", [""])[0] or now.date().isoformat())[:10]
                        agent = qs.get("agent", [""])[0] or live.agent
                        days = sorted(set(ledger.days()) | {now.date().isoformat()})
                        return self._json({"day": day, "days": days, "agents": ledger.AGENTS,
                                           "now": now.isoformat(),
                                           "events": ledger.shown(ledger.read(day, agent, public=True), now)})
                    if path == "/api/upcoming":
                        return self._json([{**r, "at": r["at"].isoformat(), "until": r["until"].isoformat(),
                                            "deadline": r["deadline"].isoformat() if r.get("deadline") else None}
                                           for r in live.upcoming(now_ist())])
                    if path.startswith("/_shared/sui/"):
                        return self._file(SHARED / "sui", path[len("/_shared/sui/"):])
                    if path in ("/", "/index.html"):
                        return self._file(live.ui, "index.html")
                    return self._file(live.ui, path.lstrip("/"))
                except Exception:
                    live.log.exception("GET %s", self.path)
                    return self._json({"error": "server error"}, 500)

        return H

    def run(self):
        self.data.mkdir(parents=True, exist_ok=True)
        h = logging.handlers.RotatingFileHandler(self.data / "live.log", maxBytes=500_000, backupCount=2, encoding="utf-8")
        h.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
        logging.basicConfig(level=logging.INFO, handlers=[h])
        srv = ThreadingHTTPServer(("127.0.0.1", self.port), self.handler())
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.log.info("live on 127.0.0.1:%s", self.port)
        self.loop()
