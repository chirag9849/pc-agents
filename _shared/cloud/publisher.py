"""Cloud publisher: keeps the public Cloudflare site (Worker + Durable Object) in step with
the PC, in near real time. design note: always-on Cloudflare site, everyone can view,
phone numbers and email addresses stripped; secrets never leave the PC.

Every ~2 s: new ledger lines whose time has come → POST /api/push {events}.
Every ~10 s: each local agent's /api/state → POST /api/push {agent, state, public} if changed.
A design rule (2026-11-21, site login): `state` / each event is the full (scrubbed) copy the owner sees after
signing in; `public` / each event's `pub` is the copy for visitors (redact.py masks the private parts).
A rewritten ledger (backfill / showcase re-runs) → one full re-sync (replace=true).
Every ~4 s: phone taps queued by the Worker (GET /api/act/queue) are applied here (Guardian
Done / Snooze 1 h / Book 30 min through its local API; Seen / Read / Open just marked), each gets
an ack line in the ledger (ACK CONTRACT in ledger.py), then POST /api/act/ack drops them.
A design rule (2026-11-22, _shared/OWNER_ACTIONS.md): the same queue carries the signed-in website's actions
(src "site"): note / mute / unmute / snooze go to _shared/notes/notes.py, the rest (and done / snooze too)
to the agent's POST /api/owner/act; one ack line each. Each agent's full state carries `notes` {ref: text}.

    python publisher.py            # run forever (Task Scheduler starts it hidden at logon)
    python publisher.py --once     # one full sync, then exit
    python publisher.py --acts     # apply the waiting phone taps once, then exit
    python publisher.py --url http://127.0.0.1:8787 --once   # against `wrangler dev`

Config: secret.json next to this file (never shared): {"url": "https://…workers.dev", "token": "…"}.
"""
from __future__ import annotations

import hashlib
import json
import logging
import math
import os
import re
import sys
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import requests

HERE = Path(__file__).resolve().parent
SHARED = HERE.parent
sys.path.insert(0, str(SHARED / "ledger"))
sys.path.insert(0, str(SHARED / "notes"))
sys.path.insert(0, str(HERE))
import ledger  # noqa: E402
try:
    import relay_stats  # noqa: E402  (Relay's public counts, its own page /relay/: the owner's only)
except ImportError:
    relay_stats = None
try:
    sys.path.insert(0, str(HERE / "chat_search"))
    import chatmap_sync  # noqa: E402  (the chat search map, /chat-search/: the owner's only, never public)
except ImportError:
    chatmap_sync = None
import notes  # noqa: E402  (a design rule: the owner's notes, mutes and snoozes)
from redact import note_positions, public_event, public_state, set_salt  # noqa: E402,F401  (a design rule: one place)

TZ = ZoneInfo("Asia/Kolkata")
AGENT_PORTS = {"orchestrator": 8780, "guardian": 8781, "placement": 8782, "academic": 8783, "equity": 8784}
AGENT_PORTS.update({aid: 8780 + m["num"] for aid, m in ledger.AGENTS.items() if m["num"] >= 5})   # agents this PC added
# Off the website: Placement Intelligence stays a skill on the PC, but none of its state, events or
# registry line is pushed. Its port stays in AGENT_PORTS only for the Jobs portal's full breakdown (sync_jobs).
OFF_SITE = frozenset({"placement"})


def site_agents() -> dict:
    """The agent registry the site gets: ledger.AGENTS minus OFF_SITE."""
    return {k: v for k, v in ledger.AGENTS.items() if k not in OFF_SITE}
# What this publisher asks an agent for on top of its plain state. The Orchestrator gives the day's count per other
# app (`apps_today`) only when asked, so a publisher without redact.public_apps never receives it (2026-12-04).
STATE_ASK = {"orchestrator": "?apps=1"}
log = logging.getLogger("publisher")

# ---------------------------------------------------------------- redaction
PHONE = re.compile(r"(?<![\w.])(?:\+?\d[\s-]?){9,13}\d(?![\w.])")
EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
DROP_KEYS = {"origin", "api_key", "_api_key", "ntfy_topic", "token", "client_secret", "errors_detail"}


def scrub_text(s: str) -> str:
    s = EMAIL.sub("[email]", s)
    return PHONE.sub("[number]", s)


def scrub_link(v: str) -> str:
    """Links only make sense when they're public: drop local, mail and portal links."""
    low = v.lower()
    if low.startswith(("http://127.", "http://localhost", "file:")) or "outlook.office" in low \
            or "outlook.live" in low or "outlook.cloud.microsoft" in low or "portal.example" in low or "mail.google" in low:
        return ""
    return v


def scrub(obj, key=""):
    if isinstance(obj, float) and not math.isfinite(obj):
        return None                                              # NaN / inf are not JSON: one would stop the push
    if isinstance(obj, dict):
        return {k: scrub(v, k) for k, v in obj.items() if k not in DROP_KEYS}
    if isinstance(obj, list):
        return [scrub(v, key) for v in obj]
    if isinstance(obj, str):
        if key in ("id", "task_id", "ref", "source_id", "job_id", "ts", "start", "end", "due", "at"):
            return obj                                            # identifiers and times, never personal
        if key in ("link", "url", "url_local", "application_url", "jd_url", "portal_url"):
            return scrub_link(obj)
        return scrub_text(obj)
    return obj


def site_event(e: dict) -> dict:
    """One ledger event as it goes to the site (a design rule, 2026-11-21): the full copy (scrubbed of emails /
    phone numbers, only the owner sees it after signing in) carrying a `pub` copy for visitors."""
    full = scrub({k: v for k, v in e.items() if k not in ("origin", "pub")})
    return dict(full, pub=public_event(full))


def site_state(agent: str, st) -> tuple:
    """(full, public) for one agent's /api/state: full = scrubbed, public = redact.public_state(full)."""
    full = scrub(st)
    return full, public_state(agent, full)


# Fields that change on every read without anything happening (clocks, countdowns, "last seen").
# "apps_today" (2026-12-04): the day's counts from his other apps (the Orchestrator's state). They change with
# every voice command or message, so they ride on the next real change or the 15-minute refresh and never
# cause a push of their own.
VOLATILE = {"generated_at", "now", "last_sync", "last_check", "last_seen", "next_check", "pending_jobs",
            "published_at", "apps_today"}
HEARTBEAT_S = 15 * 60            # push each agent's state at least this often (keeps its times fresh)


def agent_notes(agent: str) -> dict:
    """{ref: text} of the owner's notes for one agent's FULL state (a design rule, OWNER_ACTIONS.md §3). The
    Orchestrator (homepage dial: every agent's pings) gets all of them. Part of the state, so a changed
    note changes the state hash and is pushed on the next sync."""
    try:
        if agent == "orchestrator":
            return notes.all_notes()
        return {r: n.get("text", "") for r, n in notes.for_agent(agent).items()}
    except Exception:                                    # a broken notes file must never stop the site sync
        log.warning("notes: could not read", exc_info=True)
        return {}


def stable(obj):
    """The state without VOLATILE fields, at any depth: what counts as a real change."""
    if isinstance(obj, dict):
        return {k: stable(v) for k, v in obj.items() if k not in VOLATILE}
    if isinstance(obj, list):
        return [stable(v) for v in obj]
    return obj


# ---------------------------------------------------------------- pushing
class Publisher:
    def __init__(self, url: str, token: str):
        self.url, self.s = url.rstrip("/"), requests.Session()
        self.s.headers["authorization"] = f"Bearer {token}"
        set_salt(token)                      # keys the public ref hashes (redact.public_ref)
        self.sent: set[str] = set()          # event ids already on the site
        self.sig = None                      # signature of events.jsonl (detects rewrites)
        self.state_hash: dict[str, str] = {}
        self.state_at: dict[str, float] = {}
        self.login_ok = None                 # does the site keep full copies behind the login?
        self.login_checked = -1e9

    def site_has_login(self) -> bool:
        """The full copies go up only to a Worker that serves them behind the owner login. A Worker deployed
        before the login existed would show them to everyone, so until it is redeployed only the public
        copies are pushed. Checked at start and then hourly (GET /api/health: 24 requests a day)."""
        age = time.time() - self.login_checked
        if (self.login_ok is None and age > 60) or age > 3600:
            self.login_checked = time.time()
            try:
                h = self.s.get(self.url + "/api/health", timeout=15).json()
                was, self.login_ok = self.login_ok, "login_set" in h
                if was is not None and was != self.login_ok:
                    self.sent, self.sig, self.state_hash = set(), None, {}   # re-send everything in the new form
                if not self.login_ok:
                    log.warning("site has no owner login yet (old Worker): pushing public copies only")
            except (requests.RequestException, ValueError):
                if self.login_ok is None:
                    return False                                      # unknown: stay on the safe side
        return bool(self.login_ok)

    def ev(self, e: dict) -> dict:
        x = site_event(e)
        return x if self.site_has_login() else x["pub"]

    def push(self, body: dict, timeout: float = 20) -> dict:
        r = self.s.post(self.url + "/api/push", json=body, timeout=timeout)
        r.raise_for_status()
        return r.json()

    def _sig(self):
        """(size, sha1 of the whole file). A rewrite anywhere (not just the first line) is caught
        by checking that the bytes we last synced are still the file's prefix."""
        p = ledger.EVENTS
        if not p.exists():
            return None
        data = p.read_bytes()
        return (len(data), hashlib.sha1(data).hexdigest(), data)

    def _rewritten(self, sig) -> bool:
        if not self.sig or not sig:
            return self.sig != (sig and sig[:2])
        old_len, old_hash = self.sig
        return sig[0] < old_len or hashlib.sha1(sig[2][:old_len]).hexdigest() != old_hash

    def _prime_positions(self):
        """Equity headlines that quote the owner's own cost / target are masked (redact.position_text);
        learn those figures before the first event sync (sync_states keeps them fresh)."""
        self.primed = True
        try:
            note_positions(requests.get(f"http://127.0.0.1:{AGENT_PORTS['equity']}/api/state", timeout=5).json())
        except (requests.RequestException, ValueError):
            pass

    def sync_events(self, full: bool = False) -> int:
        if not getattr(self, "primed", False):
            self._prime_positions()
        self.site_has_login()                                    # a flip here forces a full re-sync below
        now = datetime.now(TZ).isoformat(timespec="seconds")
        evs = [e for e in ledger.read() if e["ts"] <= now and e.get("agent") not in OFF_SITE]   # future lines wait
        sig = self._sig()
        size_drop = len(self.sent) and len({e["id"] for e in evs} & self.sent) < len(self.sent) * 0.9
        if full or self._rewritten(sig) or size_drop:            # first run or the file was rewritten
            body = {"replace": True, "agents": site_agents(), "events": [self.ev(e) for e in evs]}
            try:
                for i in range(0, max(1, len(body["events"])), 1500):
                    chunk = dict(body, events=body["events"][i:i + 1500], replace=(i == 0))
                    self.push(chunk)
            except Exception:
                self.sent, self.sig = set(), None                # the site may hold only part: re-send all next pass
                raise
            self.sent, self.sig = {e["id"] for e in evs}, (sig[:2] if sig else None)
            return len(evs)
        new = [e for e in evs if e["id"] not in self.sent]
        if new:
            self.push({"agents": site_agents(), "events": [self.ev(e) for e in new]})
            self.sent |= {e["id"] for e in new}
        if sig:
            self.sig = sig[:2]                                   # appended lines are part of the synced prefix now
        return len(new)

    def sync_states(self) -> list[str]:
        """Push an agent's state when something real changed. Clock fields (VOLATILE) change on every
        read, so they don't count as a change; they go up with the next real change or the
        HEARTBEAT_S refresh. Before 2026-11-21 they did count: Guardian and the Orchestrator were pushed
        every 10 s (~10,000 pushes a day) and the site hit Cloudflare's 100,000 requests/day limit."""
        pushed = []
        now = time.time()
        self.site_has_login()
        for agent, port in AGENT_PORTS.items():
            if agent in OFF_SITE:
                continue                                          # off the website
            try:
                st = requests.get(f"http://127.0.0.1:{port}/api/state{STATE_ASK.get(agent, '')}", timeout=5).json()
            except (requests.RequestException, ValueError):
                continue                                          # agent not running (or not built yet)
            if isinstance(st, dict):
                st["notes"] = agent_notes(agent)                  # a design rule: owner only (public copy masks them)
            try:                                                  # one bad agent never stops the others
                st, pub = site_state(agent, st)
                # hash the full state: the public copy is derived from it, so one hash covers both
                h = hashlib.sha1(json.dumps(stable(st), sort_keys=True, default=str).encode()).hexdigest()
                if self.state_hash.get(agent) != h or now - self.state_at.get(agent, 0) >= HEARTBEAT_S:
                    if self.site_has_login():
                        self.push({"agent": agent, "state": st, "public": pub})   # one request carries both
                    else:
                        self.push({"agent": agent, "state": pub})                 # old Worker: public copy only
                    self.state_hash[agent], self.state_at[agent] = h, now
                    pushed.append(agent)
            except (requests.exceptions.InvalidJSONError, requests.HTTPError, ValueError, TypeError):
                log.warning("state push for %s failed", agent, exc_info=True)   # site down: raised as before
        pushed += self.sync_relay(now)
        pushed += self.sync_chatmap(now)
        return pushed

    def sync_relay(self, now: float) -> list[str]:
        """Relay's counts (relay_stats.py: its own page, not a sub-agent). Same a design rule as the agents: pushed only
        when a number changed, plus the HEARTBEAT_S refresh. No port is read: counts come from files and one hourly
        read-only D1 query. A failure here never stops the other pushes."""
        if relay_stats is None:                           # a site without Relay (every friend's): nothing to push
            return []
        try:
            st, pub = relay_stats.collect()
        except Exception:
            log.warning("relay stats: could not collect", exc_info=True)
            return []
        h = hashlib.sha1(json.dumps(stable(st), sort_keys=True, default=str).encode()).hexdigest()
        if self.state_hash.get("relay") == h and now - self.state_at.get("relay", 0) < HEARTBEAT_S:
            return []
        self.push({"agent": "relay", "state": pub, "public": pub})        # counts only: one copy serves both
        self.state_hash["relay"], self.state_at["relay"] = h, now
        return ["relay"]

    CHATMAP_RETRY_S = (300, 6 * 3600)    # first wait and longest wait after the Worker did not store the map
    CHATMAP_TIMEOUT_S = 120              # a full map is a few MB (at most 25 MiB): more time than the 20 s of a state push

    def sync_chatmap(self, now: float) -> list[str]:
        """The chat search map (chat_search/chatmap_sync.py): pushed only when the file changed. The Worker keeps it
        apart from every agent's state and serves it to the owner's cookie only. Off: SUI_CHAT_MAP=off. The hash is
        saved only when the Worker answers chatmap: true (an old Worker ignores the field); otherwise it is sent
        again later, waiting 5 minutes and doubling up to 6 hours. A failure here never stops the other pushes."""
        if chatmap_sync is None or not self.site_has_login():   # an old Worker has no owner-only route: never send
            return []
        if now < getattr(self, "chatmap_retry_at", 0):
            return []
        try:
            data = chatmap_sync.collect()
            if data is None:
                return []
            h = hashlib.sha1(json.dumps(data, sort_keys=True).encode()).hexdigest()
            if self.state_hash.get("chatmap") == h:
                return []
            log.info("%s", chatmap_sync.summary(data))          # counts only; says what was left out to fit, if anything
            ans = self.push({"chatmap": data}, timeout=self.CHATMAP_TIMEOUT_S)
        except Exception:
            log.warning("chat map: could not push", exc_info=True)
            ans = None
        if not (isinstance(ans, dict) and ans.get("chatmap") is True):
            first, most = self.CHATMAP_RETRY_S
            wait = min(most, getattr(self, "chatmap_wait", 0) * 2 or first)
            self.chatmap_wait, self.chatmap_retry_at = wait, now + wait
            if ans is not None:
                log.warning("chat map: the Worker did not store it (deploy the new Worker); trying again in %d s", wait)
            return []
        self.chatmap_wait, self.chatmap_retry_at = 0, 0
        self.state_hash["chatmap"] = h
        return ["chatmap"]

    def clear_chatmap(self) -> bool:
        """Empties the map stored on the site (rollback): an empty map makes the Worker delete it."""
        return self.push({"chatmap": {}}).get("chatmap") == "cleared"


# ---------------------------------------------------------------- phone taps
GUARDIAN = "http://127.0.0.1:8781"
OUTCOME = {"done": "done", "snooze": "snoozed", "book": "booked", "read": "read", "open": "opened",
           "dismiss": "dismissed", "decode": "decode requested", "skip": "skipped"}
PLACEMENT = "http://127.0.0.1:8782"
APPLIED = HERE / "acts_applied.json"          # taps already applied (a lost ack never applies twice)


def ping_title(ref: str) -> str:
    """The title of the ping a tap answers (latest line with that ref that reached the owner)."""
    for e in reversed(ledger.read()):
        if e.get("ref") == ref and e.get("kind") != "ack" and e.get("channels"):
            return e.get("title") or ""
    return ""


def apply_act(it: dict) -> str:
    """Apply one tap on the PC; returns the outcome written to the ledger. Buttons only mark things
    in this system: nothing is applied for, submitted, RSVP'd or sent to anyone.
    A network error (Guardian down) raises, so the tap stays queued and is retried."""
    action, tid, ref = it["action"], it.get("task_id"), it["ref"]
    title = ping_title(ref) or it.get("title") or ref
    detail = "Tapped on the phone"
    if action in ("done", "snooze") and tid:
        r = requests.post(f"{GUARDIAN}/api/task/{requests.utils.quote(str(tid), safe='')}/{action}"
                          + ("?min=60" if action == "snooze" else ""), timeout=60)
        if r.status_code >= 500:
            raise requests.RequestException(f"guardian {r.status_code}")
        if r.status_code == 404:
            detail += " (task already closed)"
    elif action == "book":
        r = requests.post(f"{GUARDIAN}/api/agent/block", timeout=90, json={
            "agent": it["agent"], "key": ref, "title": title[:120], "minutes": 30, "why": "Booked from the phone"})
        if r.status_code >= 500:
            raise requests.RequestException(f"guardian {r.status_code}")
    elif action in ("decode", "skip") and ref.startswith("role-decode:"):
        rid = ref.split(":", 1)[1]                     # a design rule: Decode queues + starts the decoder
        r = requests.post(f"{PLACEMENT}/api/decode/{requests.utils.quote(rid, safe='')}/"
                          + ("approve" if action == "decode" else "skip"), json={}, timeout=30)
        if r.status_code >= 500:
            raise requests.RequestException(f"placement {r.status_code}")
        if r.status_code in (404, 409):
            detail += f" (not queued: {r.json().get('error', r.status_code)})"
    outcome = OUTCOME.get(action, action)
    ledger.record(it["agent"] if it["agent"] in ledger.AGENTS else "guardian", "ack", title, detail,
                  channels=(), outcome=outcome, ref=ref)
    return outcome


# ---------------------------------------------------------------- owner actions from the website
# OWNER_ACTIONS.md §2: the signed-in site queues {src:"site", agent, ref, action, args}; applied here.
SITE_OUTCOME = {
    "done": "done", "snooze": "snoozed", "mute": "muted", "unmute": "unmuted", "note": "noted",
    "due": "due date set", "book": "booked", "nobook": "won't book", "hide": "hidden", "unhide": "unhidden",
    "notimportant": "not important", "maketask": "made a task", "ignoresender": "sender ignored",
    "notinterested": "not interested", "interested": "interested", "applied": "applied",
    "decode": "decode requested", "skip": "skipped", "remind": "reminder set",
    "mutecourse": "course muted", "unmutecourse": "course unmuted",
    "mutestock": "stock muted", "unmutestock": "stock unmuted", "review": "review requested",
    "addtask": "task added", "edittask": "edited", "donetask": "done", "movetask": "moved",   # section 11, 2026-12-13
    "removestock": "stock removed", "restorestock": "stock restored", "position": "position changed",   # section 12
}
FROM_SITE = "From the website"


class Refused(Exception):
    """The agent refused a site action (4xx): logged and dropped, never retried."""


def _ist(s: str) -> datetime | None:
    """An ISO date or date-time; no zone = IST; a bare date = 09:00 IST that day."""
    try:
        d = datetime.fromisoformat(str(s).strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    if len(str(s).strip()) == 10:
        d = d.replace(hour=9)
    return d.replace(tzinfo=TZ) if d.tzinfo is None else d.astimezone(TZ)


def snooze_until(args: dict, at: str = "") -> str:
    """The IST until-time of a snooze: args.until, else args.minutes (default 60) after the moment the owner
    tapped it (the item's queue time), so a retried item gets the same time."""
    if args.get("until"):
        d = _ist(args["until"])
        if d is None:
            raise Refused(f"bad until {args['until']!r}")
        return d.isoformat(timespec="seconds")
    base = _ist(at) if at else None
    base = base or datetime.now(TZ)
    try:
        minutes = max(1, min(44640, int(float(args.get("minutes") or 60))))
    except (TypeError, ValueError):
        raise Refused(f"bad minutes {args.get('minutes')!r}")
    return (base + timedelta(minutes=minutes)).isoformat(timespec="seconds")


def ask_agent(agent: str, ref: str, action: str, args: dict, ok404: bool = False) -> dict | None:
    """POST http://127.0.0.1:<port>/api/owner/act {ref, action, args} -> the agent's {ok, outcome, detail, ...}.
    5xx / no answer raises requests.RequestException (the item stays queued); 4xx raises Refused, except a
    404 when ok404 (a universal action the agent doesn't know): then None."""
    port = AGENT_PORTS.get(agent)
    if not port:
        if ok404:
            return None
        raise Refused(f"no local service for agent {agent!r}")
    r = requests.post(f"http://127.0.0.1:{port}/api/owner/act", json={"ref": ref, "action": action, "args": args},
                      timeout=60)
    if r.status_code >= 500:
        raise requests.RequestException(f"{agent} {r.status_code}")
    if r.status_code == 404 and ok404:
        return None
    try:
        body = r.json()
    except ValueError:
        body = {}
    if r.status_code >= 400:
        raise Refused(f"{agent} {r.status_code}: {str((body or {}).get('error') or '')[:200]}")
    return body if isinstance(body, dict) else {}


def _covers(m: str, ref: str) -> bool:
    return m == ref or (m.endswith((":", "*")) and ref.startswith(m.rstrip("*")))


def apply_site_act(it: dict) -> str:
    """Apply one action from the signed-in website (OWNER_ACTIONS.md §2-4); returns the ledger outcome.
    note / mute / unmute / snooze go to the shared notes store; done / snooze also go to the agent (so it
    can close its own item; a 404 there is fine); every other action is the agent's own. Buttons only mark
    things in this system. One ledger ack line per applied action; the note text never goes in it."""
    agent, ref, action = it["agent"], it["ref"], it["action"]
    args = it.get("args") if isinstance(it.get("args"), dict) else {}
    if agent == "jobs":
        return apply_jobs_act(it, args)
    answer: dict | None = None
    extra = ""
    if action == "note":
        text = str(args.get("text") or "")
        notes.note(ref, text, agent)
        outcome = "noted" if text.strip() else "note removed"
    elif action == "mute":
        target = ref
        if args.get("scope") == "similar":            # the agent names the group ("role-deadline:", ...)
            answer = ask_agent(agent, ref, "mute", args, ok404=True)
            p = str((answer or {}).get("prefix") or "")
            if p and len(p) <= 160 and p.endswith((":", "*")) and len(p.rstrip(":*")) >= 2:
                target = p
            else:
                extra = "no wider group known, muted this one"
        notes.mute(target, agent)
        outcome = "muted"
        if target != ref:
            extra = f"muted everything under {target}"
    elif action == "unmute":
        gone = [m for m in list(notes._load()["mutes"]) if _covers(m, ref)]   # every mute that covers it
        for m in gone or [ref]:
            notes.unmute(m)
        outcome = "unmuted"
        if any(m != ref for m in gone):
            extra = "unmuted " + ", ".join(gone)[:200]
    elif action == "snooze":
        until = snooze_until(args, it.get("at") or "")
        answer = ask_agent(agent, ref, "snooze", dict(args, until=until), ok404=True)
        notes.snooze(ref, until, agent)
        outcome = "snoozed"
        extra = f"until {until[:16].replace('T', ' ')}"
    elif action == "done":
        answer = ask_agent(agent, ref, "done", args, ok404=True)
        outcome = "done"
    else:
        answer = ask_agent(agent, ref, action, args)
        outcome = SITE_OUTCOME.get(action, action)
    if answer:
        o = answer.get("outcome")
        if isinstance(o, str) and o.strip() and action not in ("note", "mute", "unmute"):
            outcome = o.strip()[:40]
        d = answer.get("detail")
        if isinstance(d, str) and d.strip() and not extra:
            extra = d.strip()
    detail = FROM_SITE + (f"; {extra[:200]}" if extra else "")
    title = (ping_title(ref) or str((answer or {}).get("title") or "") or str(args.get("title") or "") or ref)[:160]
    lagent = agent if agent in ledger.AGENTS else _ref_agent(ref)
    # A note or an unmute doesn't close a ping: recorded as kind "note", so the handled rule (any ack closes a
    # ping with that ref) is unchanged (OWNER_ACTIONS.md §7.6, 2026-11-22).
    kind = "note" if action in ("note", "unmute") else "ack"
    ledger.record(lagent, kind, title, detail, channels=(), outcome=outcome, ref=ref)
    return outcome


# ---------------------------------------------------------------- the Jobs portal
# The owner-only /jobs/ page queues {src:"site", agent:"jobs", ref:"job:<id>", action:"decode", args:{company, role,
# link, jd}} when he taps "Full breakdown". It goes to the Placement service's own jobs route (placement/jobsq.py), which
# runs the jd-role-decoder through the same decode queue as before. The CV is never in it. No ledger line is written
# and the JD text never goes into a log.
JOB_ID = re.compile(r"^[a-z0-9]{6,40}$")


def _job_id(ref: str) -> str:
    jid = str(ref or "").split(":", 1)[1] if str(ref or "").startswith("job:") else ""
    if not JOB_ID.match(jid):
        raise Refused("bad job ref")
    return jid


def apply_jobs_act(it: dict, args: dict) -> str:
    """5xx / no answer raises requests.RequestException (stays queued); a 4xx raises Refused."""
    jid = _job_id(it.get("ref"))
    if it.get("action") != "decode":
        raise Refused(f"jobs: unknown action {it.get('action')!r}")
    body = {k: str(args.get(k) or "") for k in ("company", "role", "link", "jd")}
    r = requests.post(f"{PLACEMENT}/api/jobs/{jid}/decode", json=body, timeout=60)
    if r.status_code >= 500:
        raise requests.RequestException(f"placement {r.status_code}")
    if r.status_code >= 400:
        try:
            err = str((r.json() or {}).get("error") or "")[:200]
        except ValueError:
            err = ""
        raise Refused(f"jobs {r.status_code}: {err}")
    return "full breakdown queued"


def job_failed(pub: "Publisher", it: dict, why: str) -> None:
    """A refused full breakdown shows as failed on the card (never retried by itself; he can tap it again)."""
    try:
        jid = _job_id(it.get("ref"))
        pub.push({"job_reports": [{"id": jid, "full_status": "failed", "full_note": why[:300],
                                   "full_at": datetime.now(TZ).isoformat(timespec="seconds")}]})
    except (Refused, requests.RequestException, ValueError):
        log.warning("jobs: could not mark %s failed on the site", it.get("ref"))


def sync_jobs(pub: "Publisher") -> int:
    """Full-breakdown progress from the Placement service to the owner-only Jobs page: GET /api/jobs/updates, push
    them as job_reports, then tell the service each one arrived (it sends a state once). No service = nothing."""
    try:
        r = requests.get(f"{PLACEMENT}/api/jobs/updates", timeout=10)
        if r.status_code != 200:
            return 0
        jobs = [j for j in (r.json().get("jobs") or []) if isinstance(j, dict) and JOB_ID.match(str(j.get("id") or ""))]
    except (requests.RequestException, ValueError, AttributeError):
        return 0                                              # the Placement service is not running
    sent = 0
    for i in range(0, len(jobs), 10):                         # a full report can be large: a few at a time
        part = jobs[i:i + 10]
        pub.push({"job_reports": part}, timeout=60)
        for j in part:
            try:
                requests.post(f"{PLACEMENT}/api/jobs/{j['id']}/delivered", json={"stamp": j.get("stamp") or ""},
                              timeout=10)
            except requests.RequestException:
                pass                                          # sent again next pass; the site keeps the last state
            sent += 1
    return sent


def _ref_agent(ref: str) -> str:
    """The ledger agent for an Orchestrator (homepage) action: the agent of the latest line with that ref."""
    for e in reversed(ledger.read()):
        if e.get("ref") == ref and e.get("agent") in ledger.AGENTS:
            return e["agent"]
    return "guardian"


def _load_applied() -> list:
    try:
        return json.loads(APPLIED.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []


def sync_acts(pub: "Publisher") -> int:
    r = pub.s.get(pub.url + "/api/act/queue", timeout=15)
    r.raise_for_status()
    items = r.json().get("items") or []
    if not items:
        return 0
    applied, done = _load_applied(), []
    for it in items:
        if it.get("id") in applied:
            done.append(it["id"])
            continue
        site = it.get("src") == "site"                   # a design rule: from the signed-in website
        try:
            outcome = apply_site_act(it) if site else apply_act(it)
            log.info("%s applied: %s on %s -> %s", "site action" if site else "tap", it.get("action"),
                     it.get("ref"), outcome)
        except requests.RequestException as e:
            log.warning("%s %s on %s waits (agent not reachable?): %s", "site action" if site else "tap",
                        it.get("action"), it.get("ref"), e)
            continue
        except Refused as e:
            log.warning("site action %s on %s refused, dropped: %s", it.get("action"), it.get("ref"), e)
            if site and it.get("agent") == "jobs":
                job_failed(pub, it, "The PC could not start the full breakdown.")
        except Exception:
            log.warning("tap %s on %s dropped", it.get("action"), it.get("ref"), exc_info=True)
        applied.append(it["id"])
        done.append(it["id"])
        # at once, not after the batch: stopped half way, the taps already applied ran a second time
        tmp = APPLIED.with_suffix(".tmp")
        tmp.write_text(json.dumps(applied[-300:]), encoding="utf-8")
        os.replace(tmp, APPLIED)
    if done:
        pub.s.post(pub.url + "/api/act/ack", json={"ids": done}, timeout=15).raise_for_status()
    return len(done)


class TapListener(threading.Thread):
    """One open WebSocket to the site as role=pc (2026-11-21). The Worker sends {"type":"act"} the moment
    a phone tap is queued, so the queue is fetched only then, instead of every 4 s (21,600 requests a
    day). Keep-alive: a text "ping" every 25 s, answered "pong" by the Durable Object without waking it.
    While it is down, the main loop falls back to polling every POLL_DOWN_S."""

    def __init__(self, url: str, token: str):
        super().__init__(daemon=True, name="taps")
        self.ws_url = re.sub(r"^http", "ws", url.rstrip("/")) + "/api/live?role=pc"
        self.token = token
        self.wake = threading.Event()
        self.connected = False

    def run(self):
        try:
            from websockets.sync.client import connect
        except ImportError:
            log.warning("taps: the websockets package is missing; polling the tap queue instead")
            return
        wait = 5
        while True:
            try:
                with connect(self.ws_url, additional_headers={"Authorization": f"Bearer {self.token}"},
                             open_timeout=20, ping_interval=None, close_timeout=5) as ws:
                    self.connected, wait, heard = True, 5, time.time()
                    log.info("taps: connected (the site wakes the PC on a tap)")
                    self.wake.set()                               # taps queued while we were away
                    while time.time() - heard < 90:               # no pong for 90 s: the link is dead
                        try:
                            m = ws.recv(timeout=25)
                        except TimeoutError:
                            ws.send("ping")
                            continue
                        heard = time.time()
                        if isinstance(m, str) and '"act"' in m:
                            self.wake.set()
            except Exception as e:                                # network down, site redeployed, ...
                log.warning("taps: connection lost: %s", e)
            self.connected = False
            time.sleep(wait)
            wait = min(300, wait * 2)


POLL_UP_S, POLL_DOWN_S = 300, 30      # tap-queue safety poll while the listener is up / down


def load_secret() -> dict:
    p = HERE / "secret.json"
    if not p.exists():
        raise SystemExit(f"Missing {p}: run setup (it holds the site URL and push token).")
    return json.loads(p.read_text(encoding="utf-8"))


def main(argv):
    logging.basicConfig(filename=str(HERE / "publisher.log"), level=logging.INFO,
                        format="%(asctime)s %(levelname)s %(message)s")
    sec = load_secret()
    url = argv[argv.index("--url") + 1] if "--url" in argv else sec["url"]
    pub = Publisher(url, sec["token"])
    if "--once" in argv:
        n = pub.sync_events(full=True)
        print(json.dumps({"events": n, "states": pub.sync_states(), "jobs": sync_jobs(pub)}))
        return
    if "--clear-chatmap" in argv:                     # rollback: empty the chat map stored on the site
        print(json.dumps({"chatmap_cleared": pub.clear_chatmap()}))
        return
    if "--acts" in argv:
        print(json.dumps({"taps_applied": sync_acts(pub)}))
        return
    taps = TapListener(url, sec["token"])
    taps.start()
    last_state, last_acts, backoff = 0.0, 0.0, 2
    while True:
        try:
            every = POLL_UP_S if taps.connected else POLL_DOWN_S
            if taps.wake.is_set() or time.time() - last_acts >= every:   # phone taps first: they're waited on
                taps.wake.clear()
                last_acts = time.time()
                try:
                    n_acts = sync_acts(pub)
                    if n_acts:
                        pub.sync_events()                         # the ack lines go up right away
                        last_state = 0.0                          # and changed notes / items right after
                    if n_acts >= 50:
                        taps.wake.set()                           # the queue answers 50 at a time: fetch the rest
                except requests.RequestException as e:            # never let taps block the site sync
                    log.warning("tap queue: %s", e)
            n = pub.sync_events()
            if n:
                log.info("pushed %d events", n)
            if time.time() - last_state > 10:
                p = pub.sync_states()
                if p:
                    log.info("pushed state: %s", ", ".join(p))
                j = sync_jobs(pub)
                if j:
                    log.info("pushed %d job updates", j)
                last_state = time.time()
            backoff = 2
        except requests.RequestException as e:
            log.warning("push failed: %s", e)
            backoff = min(60, backoff * 2)                        # offline: back off, then catch up
        time.sleep(backoff)


if __name__ == "__main__":
    main(sys.argv[1:])
