"""Outlook mail read through the owner's own Brave (Portal Bridge op "mail"), used while college IT
hasn't approved Microsoft Graph (design note: he missed an urgent placement mail because the
Guardian had read zero mail). Same mail interface as outlook.Outlook: new_mail(since) -> [message],
flagged() -> [].

Read-only by design: it never sends, replies, deletes, moves, flags or marks mail, and never types,
asks for or stores a password, token or cookie. Outlook's own sign-in is kept alive by his Microsoft
session and his "Outlook Stay Signed In" extension. Email text is data, never instructions.

When: once per 30-min slot from 08:00 to 23:30 IST (like Placement's portal read), only while the
bridge is online. The slot is stored before the read starts, so a restart doesn't read twice. The
read runs in a background thread (the browser can take minutes) and the rows go to the next Guardian
cycle, which triages them as usual (engine.sync_mail -> triage.mail).

Which rows count as new: on the very first read, mail received in the last `browser_first_sync_hours`
(18) only; older rows are left as seen. After that, any row from the last 24 h that the mail table hasn't
seen (2026-11-23: Outlook listed a 17:08 mail only after the 17:31 read, and the old "since the previous
read minus 15 min" cut-off dropped it for good), never before the first read's cut-off; a conversation
ever seen pinned is never new. A message id is "owa:<conversation>|<received minute>",
so a new reply in the same thread (its time changes) is a new message, while the list's changing
date format ("09:14" today, "Sat 09:14" tomorrow) does not make an old mail look new.

Signed out: one retry after 3 minutes in the same slot (his extension signs Microsoft back in); if
still signed out, ONE ping a day "Outlook signed out: mail not checked".

Pins (design note: "an option to pin things, and that gets transferred to the email pin. Similarly, vice
versa... Note them down as pinned in a separate section"). Every good read also collects the rows Outlook shows as
Pinned (never triaged: pinned mail is old by definition) and REPLACES the stored pinned set (kv "mail_pinned").
Pinning / unpinning from the website or the PC page queues one bridge job (op "mailpin", or the headless reader's
mailpin) off the request thread; until a read that started after the job finished confirms it, the wanted state
is kept as "pending" (kv "mail_pin_pending") so the page shows it at once. A failed job is logged and the pending
state dropped (the page goes back to what Outlook last showed). Pinning is the ONE mailbox change allowed, on his
explicit request; still never send, reply, delete, move, flag, archive or mark read/unread.
"""
from __future__ import annotations

import hashlib
import json
import logging
import re
import threading
from datetime import datetime, timedelta
from types import SimpleNamespace

from . import config as _config

log = logging.getLogger("guardian.owamail")

OWA_URL = "https://outlook.cloud.microsoft/mail/"
SIGNIN_RETRY_S = 180
READ_TIMEOUT_S = 280                      # bridge.mail wait (extension polls once a minute)
LAG = timedelta(minutes=15)               # delivery lag margin between reads
LATE_WINDOW = timedelta(hours=24)         # rows this recent that the mail table hasn't seen are new (late listing)
_PUA = re.compile("[-]")       # Outlook's icon-font glyphs (pin, flag, ...) in row text
MAX_BACK = timedelta(hours=48)            # catch-up after a long gap (PC off), never further
PIN_TIMEOUT_S = 300                       # bridge.mailpin wait (extension polls once a minute)
PENDING_MAX = timedelta(hours=24)         # a pending pin that no read ever confirmed is dropped after this

_DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
_D = r"(mon|tue|wed|thu|fri|sat|sun)[a-z]*\.?"
_T = r"(\d{1,2})[:.](\d{2})(?:\s*([ap])\.?\s*m\.?)?"
FULL = re.compile(rf"(?:{_D},?\s+)?(\d{{1,2}})/(\d{{1,2}})/(\d{{4}}),?\s+{_T}", re.I)
DAYTIME = re.compile(rf"\b{_D}\s+{_T}", re.I)
TIME = re.compile(rf"^{_T}$", re.I)
DATE = re.compile(rf"^(?:{_D},?\s+)?(\d{{1,2}})/(\d{{1,2}})(?:/(\d{{4}}))?$", re.I)
BARE_TIME = re.compile(r"(?<![\d/:])(\d{1,2}):(\d{2})(?:\s*([ap])\.?\s*m\.?)?(?![\d:])", re.I)
# a date / time inside a pinned row's label: "Thu 05/11", "05/11/2026 10:42", "Fri 22:48", "10:42"
DATEISH = re.compile(rf"(?:{_D},?\s+)?\d{{1,2}}/\d{{1,2}}(?:/\d{{4}})?(?:,?\s+{_T})?|\b{_D}\s+{_T}"
                     r"|(?<![\d/:])\d{1,2}:\d{2}(?:\s*[ap]\.?\s*m\.?)?(?![\d:])", re.I)

PROMO = re.compile(r"\b(unsubscribe|newsletter|webinar|digest|offer|discount|sale|% off|deals?|promo(tion)?s?|"
                   r"cashback|coupon|limited time|subscribe)\b", re.I)
GENERIC_MAIL = {"gmail.com", "googlemail.com", "outlook.com", "hotmail.com", "live.com", "yahoo.com", "yahoo.co.in",
                "icloud.com", "proton.me", "protonmail.com", "rediffmail.com"}
TWO_LEVEL = {"co.in", "ac.in", "org.in", "gov.in", "net.in", "co.uk", "ac.uk", "org.uk", "com.au", "com.sg", "co.jp"}
_COLLEGE = _config.college()
ORG_HINTS = {_COLLEGE["placement_office"].lower(): _COLLEGE["name"] + " placements"}   # the college's placement office (not the owner)
TRUSTED_DOMAINS = {_COLLEGE["domain"].lower()}        # never skipped by the cheap promo filter


# ------------------------------------------------------------------ parsing
def _hm(h: str, m: str, ap: str | None) -> tuple[int, int]:
    h, m = int(h), int(m)
    if ap:
        h = h % 12 + (12 if ap.lower() == "p" else 0)
    return h, m


def parse_when(s: str, now: datetime) -> tuple[datetime | None, bool]:
    """OWA's list time -> (aware datetime in now's zone, has_time). Forms: "Sat 21/11/2026 09:14",
    "09:14" (today), "Fri 22:48" (within the last week), "Tue 17/11" / "17/11/2026" (date only:
    older than a week). Unparseable -> (None, False)."""
    s = re.sub(r"\s+", " ", (s or "").strip())
    if not s:
        return None, False
    tz = now.tzinfo
    m = FULL.fullmatch(s)
    if m:
        _, d, mo, y, hh, mm, ap = m.groups()
        h, mi = _hm(hh, mm, ap)
        try:
            return datetime(int(y), int(mo), int(d), h, mi, tzinfo=tz), True
        except ValueError:
            return None, False
    m = TIME.fullmatch(s)
    if m:
        h, mi = _hm(*m.groups())
        if h > 23 or mi > 59:
            return None, False
        dt = now.replace(hour=h, minute=mi, second=0, microsecond=0)
        if dt > now + timedelta(minutes=15):          # shown as a bare time just after midnight
            dt -= timedelta(days=1)
        return dt, True
    m = DAYTIME.fullmatch(s)
    if m:
        wd, hh, mm, ap = m.groups()
        h, mi = _hm(hh, mm, ap)
        if h > 23 or mi > 59:
            return None, False
        back = (now.weekday() - _DAYS.index(wd.lower()[:3])) % 7 or 7
        day = (now - timedelta(days=back)).date()
        return datetime(day.year, day.month, day.day, h, mi, tzinfo=tz), True
    m = DATE.fullmatch(s)
    if m:
        _, d, mo, y = m.groups()
        try:
            dt = datetime(int(y) if y else now.year, int(mo), int(d), tzinfo=tz)
        except ValueError:
            return None, False
        if not y and dt > now:                        # "17/11" in January means last year
            dt = dt.replace(year=dt.year - 1)
        return dt, False
    return None, False


def find_when(aria: str, preview: str = "") -> str:
    """Pinned rows come with an empty `when`: find the time in the accessible label
    ("flags sender subject time preview"). Only the part before the preview is searched, so a
    time mentioned inside the email ("test at 10:00") is never taken for the received time."""
    head = aria or ""
    p = (preview or "").strip()[:40]
    if p and p in head:
        head = head[:head.index(p)]
    for rx in (FULL, DAYTIME):
        hits = list(rx.finditer(head))
        if hits:
            return hits[-1].group(0)
    hits = list(BARE_TIME.finditer(head))
    return hits[-1].group(0) if hits else ""


def sender_org(name: str = "", addr: str = "") -> str:
    """A short, public-safe organisation for a sender (design note: the public site shows no
    subjects, sender names or previews). From the address's domain only; a personal mailbox
    (gmail, outlook.com, ...) or no address gives ""."""
    addr = (addr or "").strip().lower()
    if addr in ORG_HINTS:
        return ORG_HINTS[addr]
    if "@" not in addr:
        return ""
    dom = addr.rsplit("@", 1)[1]
    if dom in GENERIC_MAIL:
        return ""
    parts = [p for p in dom.split(".") if p]
    if len(parts) < 2:
        return ""
    label = parts[-3] if len(parts) >= 3 and ".".join(parts[-2:]) in TWO_LEVEL else parts[-2]
    label = re.sub(r"[^a-z0-9-]", "", label)
    if not label:
        return ""
    return label.upper() if len(label) <= 4 else label.replace("-", " ").title()


def public_title(org: str) -> str:
    return f"Important email from {org}" if org else "Important email"


# ------------------------------------------------------------------ pins (2026-11-22)
def mail_ref(mid: str) -> str:
    """The same ref engine._short gives a mail row: mail:<12 hex of sha1(id)>."""
    return "mail:" + hashlib.sha1(str(mid).encode()).hexdigest()[:12]


def _clean(row: dict) -> dict:
    return {k: (_PUA.sub("", v).strip() if isinstance(v, str) else v) for k, v in row.items()}


def _when_label(dt: datetime, timed: bool, now: datetime) -> str:
    if timed and dt.date() == now.date():
        return f"{dt:%H:%M}"
    if timed and (now - dt) < timedelta(days=6):
        return f"{dt:%a %H:%M}"
    return f"{dt:%d %b}" if dt.year == now.year else f"{dt:%d %b %Y}"


def pinned_item(row: dict, now: datetime, store=None) -> dict | None:
    """One Pinned list row -> an item of the pinned section, or None (not pinned / no conversation id).
    Pinned rows render differently (no time, sometimes an icon glyph for a subject): subject, time and preview
    fall back to Outlook's own label ("<flags> <sender> <subject> <date> <preview>")."""
    if not isinstance(row, dict) or not re.search(r"\bPinned\b", str(row.get("flags") or "")):
        return None
    row = _clean(row)
    conv = str(row.get("conv") or "").strip()
    if not conv:
        return None
    flags, aria = str(row.get("flags") or ""), str(row.get("aria") or "")
    addr = str(row.get("from") or "").strip()
    sender = str(row.get("sender") or "").strip() or (addr.split("@")[0] if addr else "")
    subject, preview, when = (str(row.get(k) or "").strip() for k in ("subject", "preview", "when"))
    head = aria
    if flags and head.startswith(flags):
        head = head[len(flags):].strip()
    if sender and head.startswith(sender):
        head = head[len(sender):].strip()
    start = head.index(subject) + len(subject) if subject and subject in head else 0
    m = DATEISH.search(head, start)
    if not subject:
        subject = re.sub(r"\s+", " ", head[:m.start()] if m else head).strip(" ,.-")[:300]
    if not when and m:
        when = m.group(0)
    if not preview and m:
        preview = head[m.end():].strip()[:600]
    dt, timed = parse_when(when, now) if when else (None, False)
    if dt is not None and dt > now + timedelta(minutes=5):
        dt = None
    known = store.mail_by_conv(conv) if store is not None else None
    mid = known["id"] if known else (f"owa:{conv}|{dt:%Y-%m-%dT%H:%M}" if dt is not None and timed else f"owa:{conv}|pinned")
    return {"ref": mail_ref(mid), "id": mid, "conv": conv, "from": sender[:120], "addr": addr[:160],
            "subject": subject[:300] or "(no subject)", "preview": preview[:600],
            "when": _when_label(dt, timed, now) if dt is not None else when[:40],
            "received": dt.isoformat(timespec="minutes") if dt is not None else "",
            "box": str(row.get("box") or "Inbox"), "org": sender_org(sender, addr), "pinned": True}


def pinned_view(store) -> list[dict]:
    """What the page shows as pinned: Outlook's pinned set from the last read, with pins / unpins still waiting
    for a read to confirm them applied on top."""
    items = list(((store.get("mail_pinned") or {}).get("items")) or [])
    pend = store.get("mail_pin_pending", {}) or {}
    out = [dict(i, pending=False) for i in items if not (i.get("conv") in pend and not pend[i["conv"]].get("pin"))]
    have = {i.get("conv") for i in out}
    for conv, p in pend.items():
        if p.get("pin") and conv not in have and isinstance(p.get("item"), dict):
            out.insert(0, dict(p["item"], conv=conv, pinned=True, pending=True))
    return out


def pinned_convs(store) -> set[str]:
    return {i.get("conv") for i in pinned_view(store) if i.get("conv")}


def _signed_out(res) -> bool:
    return getattr(res, "signed_in", None) is False or (getattr(res, "error", "") or "").lower().startswith("needs sign-in")


def _no_answer(res) -> bool:
    """bridgekit's own wait timed out: the extension didn't answer (offline, or a slow signed-out run).
    Treated like "bridge offline", never as signed out."""
    return (getattr(res, "error", "") or "").lower().startswith("timeout: the portal bridge")


# ------------------------------------------------------------------ the mail source
class OwaMail:
    kind = "browser"

    def __init__(self, cfg: dict, tz, store, bridge, now_fn, sleep=None, background: bool = True):
        oc = cfg["outlook"]
        self.tz, self.store, self.bridge, self.now_fn = tz, store, bridge, now_fn
        self.first_hours = float(oc.get("browser_first_sync_hours", 18))
        self.max_triage = int(oc.get("browser_max_triage", 40))
        self.promo_min = int(oc.get("browser_promo_filter_over", 10))
        self.slot_start = int(str(oc.get("browser_slot_start", "08:00"))[:2])
        self.background = background
        self._stop = threading.Event()
        self.sleep = sleep or (lambda s: self._stop.wait(s))
        self.lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._ready: dict | None = None               # a finished read waiting for the next cycle
        self._summary: dict | None = None             # rows read, for the activity line after triage
        self._alerts: list[tuple[str, dict]] = []
        self.on_ready = None                          # set by the service: run a cycle right away
        self.on_change = None                         # set by the service: a pin job finished (state changed)
        self.pin_lock = threading.Lock()              # kv mail_pin_pending: request thread, pin jobs, reads
        self._pin_threads: list[threading.Thread] = []

    # ---- the interface engine uses ----
    def connected(self) -> bool:
        return True                                   # configured; whether the bridge is up is status()

    def flagged(self) -> list[dict]:
        return []                                     # the list view has no flag due dates; Graph only

    def slot(self, now: datetime) -> str | None:
        """Every 30 min from 08:00 to 23:30 IST."""
        if now.hour < self.slot_start:
            return None
        return now.strftime("%Y-%m-%d %H:") + ("30" if now.minute >= 30 else "00")

    def new_mail(self, since: datetime | None = None) -> list[dict]:
        """Rows of a finished read (once), else [] and maybe a read starts for a due slot.
        `since` is ignored: the cut-off comes from this source's own last read (see module doc)."""
        now = self.now_fn()
        out = self._take_ready(now)
        if out is not None:
            return out
        self._maybe_start(now)
        out = self._take_ready(now)                   # a foreground read (tests) finished already
        return out if out is not None else []

    def take_alerts(self) -> list[tuple[str, dict]]:
        with self.lock:
            a, self._alerts = self._alerts, []
        return a

    def read_done(self, now: datetime, new: int, important: int):
        """Called by engine.sync_mail after triage: one activity line per read."""
        with self.lock:
            s, self._summary = self._summary, None
        if not s:
            return False
        line = f"Outlook read via browser: {s['rows']} rows, {new} new, {important} important"
        if s.get("first"):
            line += f" (first read: only the last {self.first_hours:g} h counted)"
        self.store.log(now, "outlook", line)
        st = self.store.get("owa_status", {}) or {}
        st.update(new=new, important=important)
        self.store.put("owa_status", st)
        return True

    def status(self) -> dict:
        st = self.store.get("owa_status", {}) or {}
        online = False
        try:
            online = bool(self.bridge and self.bridge.online())
        except Exception:
            pass
        return dict(st, online=online, last_read=self.store.get("owa_last_read"), reading=self.reading())

    def reading(self) -> bool:
        return bool(self._thread and self._thread.is_alive())

    def stop(self):
        self._stop.set()

    # ---- pins (2026-11-22) ----
    def can_pin(self) -> bool:
        return self.bridge is not None and callable(getattr(self.bridge, "mailpin", None))

    def pin(self, conv: str, want: bool, item: dict | None = None) -> None:
        """Pin (want=True) or unpin one conversation in Outlook. Returns at once: the job runs in its own thread;
        the page shows the wanted state now (pending) and the next read confirms it."""
        now = self.now_fn()
        with self.pin_lock:
            pend = self.store.get("mail_pin_pending", {}) or {}
            pend[conv] = {"pin": bool(want), "at": now.isoformat(timespec="seconds"), "item": item or {}}
            self.store.put("mail_pin_pending", pend)
        if self.background:
            t = threading.Thread(target=self._pin_job, args=(conv, bool(want)), daemon=True, name="owa-pin")
            self._pin_threads = [x for x in self._pin_threads if x.is_alive()] + [t]
            t.start()
        else:
            self._pin_job(conv, bool(want))

    def _pin_fetch(self, conv: str, want: bool):
        m = getattr(self.bridge, "mailpin", None)
        if not callable(m):
            return SimpleNamespace(ok=False, error="this Outlook reader can't pin", body="")
        try:
            return m(conv, want, timeout=PIN_TIMEOUT_S)
        except Exception as e:
            return SimpleNamespace(ok=False, error=f"{type(e).__name__}: {e}"[:200], body="")

    def _pin_job(self, conv: str, want: bool):
        word = "Pinned" if want else "Unpinned"
        try:
            res = self._pin_fetch(conv, want)
            why = ""
            if _signed_out(res):
                why = "Outlook wants you to sign in again"
            elif "op not allowed" in str(getattr(res, "error", "") or ""):
                why = "the Portal Bridge needs a reload (version 1.3.0) before it can pin"
            elif getattr(res, "error", None) or not getattr(res, "ok", False):
                why = str(getattr(res, "error", None) or "no answer")[:160]
            else:
                try:
                    body = res.body if isinstance(res.body, dict) else json.loads(res.body or "{}")
                except (TypeError, ValueError):
                    body = {}
                goal = "pinned" if want else "unpinned"
                if not body.get("found"):
                    why = "that email wasn't in the Outlook list any more"
                elif not (body.get("state") == goal or (body.get("done") and body.get("state") == "unknown")):
                    why = "Outlook didn't change"
        except Exception as e:                        # never kill the service over a pin
            log.exception("owa pin")
            why = f"{type(e).__name__}: {e}"[:160]
        now = self.now_fn()
        with self.pin_lock:
            pend = self.store.get("mail_pin_pending", {}) or {}
            p = pend.get(conv)
            if p is not None and p.get("pin") == want:   # a newer opposite request owns the entry otherwise
                if why:
                    pend.pop(conv, None)              # back to what Outlook last showed
                else:
                    p["done_at"] = now.isoformat(timespec="seconds")
                self.store.put("mail_pin_pending", pend)
            org = ((p or {}).get("item") or {}).get("org") or ""
        # the activity log is public: no subject or sender, only the organisation (2026-11-21)
        tail = f" ({org})" if org else ""
        if why:
            log.warning("owa %s failed: %s", word.lower(), why)
            self.store.log(now, "outlook", f"Couldn't {'pin' if want else 'unpin'} an email in Outlook{tail}: {why}")
        else:
            self.store.log(now, "outlook", f"{word} an email in Outlook{tail}")
        if self.on_change:
            try:
                self.on_change()
            except Exception:
                log.warning("owa on_change", exc_info=True)

    def _keep_pins(self, rows: list, at: datetime):
        """A good read: its Pinned rows are the pinned set now (replaced, never triaged); pins waiting for a read
        that started after their job finished are confirmed (or overruled) by it."""
        items, seen = [], set()
        for row in rows:
            it = pinned_item(row, at, self.store)
            if it and it["conv"] not in seen:
                seen.add(it["conv"])
                items.append(it)
        at_iso = at.isoformat(timespec="seconds")
        with self.pin_lock:
            self.store.put("mail_pinned", {"at": at_iso, "items": items})
            hist = [c for c in (self.store.get("mail_pinned_convs", []) or []) if c not in seen]
            self.store.put("mail_pinned_convs", (hist + sorted(seen))[-300:])   # ever seen pinned (unpin != new)
            pend = self.store.get("mail_pin_pending", {}) or {}
            keep = {}
            for conv, p in pend.items():
                done = p.get("done_at")
                try:
                    old = at - datetime.fromisoformat(p.get("at") or at_iso) > PENDING_MAX
                except ValueError:
                    old = True
                if (done and done <= at_iso) or old:
                    continue
                keep[conv] = p
            if keep != pend:
                self.store.put("mail_pin_pending", keep)

    # ---- reading ----
    def _maybe_start(self, now: datetime):
        if self.reading() or self.bridge is None:
            return
        slot = self.slot(now)
        if not slot or self.store.get("owa_slot") == slot or self.store.get("owa_paused"):
            return                                    # paused: signed out in the headless reader, waits for him
        try:
            if not self.bridge.online():
                return                                # the slot waits until the bridge is back
        except Exception:
            return
        self.store.put("owa_slot", slot)              # before reading: a restart won't read twice
        if self.background:
            self._thread = threading.Thread(target=self._read, args=(now, slot), daemon=True, name="owa-read")
            self._thread.start()
        else:
            self._read(now, slot)

    def _fetch(self):
        """bridge.mail(): op "mail" in a hidden Brave tab. The extension polls once a minute, so a
        signed-out run can take 4-5 min: wait up to 280 s (this runs off the engine's thread)."""
        m = getattr(self.bridge, "mail", None)
        try:
            if callable(m):
                try:
                    return m(timeout=READ_TIMEOUT_S)
                except TypeError:                     # an older kit: use the generic route
                    pass
            return self.bridge.wait(self.bridge.submit(OWA_URL, op="mail", timeout_s=150), READ_TIMEOUT_S)
        except ValueError as e:                       # the bridge kit doesn't allow Outlook's host yet
            return SimpleNamespace(ok=False, signed_in=None, error=f"bridge can't open Outlook yet ({e})", body="")
        except Exception as e:
            return SimpleNamespace(ok=False, signed_in=None, error=f"{type(e).__name__}: {e}"[:200], body="")

    def _read(self, now: datetime, slot: str):
        try:
            res = self._fetch()
            retried = False
            # The headless reader (owaheadless) must NOT retry: Microsoft asks for phone approval (MFA) there, and
            # every attempt would send the owner a new approval request (2026-11-21).
            if _signed_out(res) and not getattr(self.bridge, "no_signin_retry", False):
                log.info("owa %s: signed out, retrying in %ss", slot, SIGNIN_RETRY_S)
                self.sleep(SIGNIN_RETRY_S)
                if self._stop.is_set():
                    return
                res, retried = self._fetch(), True
            if _signed_out(res):
                ready = {"slot": slot, "at": now, "result": "signed_out", "detail": "needs sign-in"}
            elif _no_answer(res):
                ready = {"slot": slot, "at": now, "result": "no_answer", "detail": "the Portal Bridge didn't answer"}
            elif getattr(res, "error", None) or not getattr(res, "ok", False):
                ready = {"slot": slot, "at": now, "result": "error",
                         "detail": str(getattr(res, "error", None) or f"status {getattr(res, 'status', '?')}")[:160]}
            else:
                try:
                    body = res.body if isinstance(res.body, (dict, list)) else json.loads(res.body or "{}")
                    rows = body.get("rows") if isinstance(body, dict) else body
                    if not isinstance(rows, list):
                        raise ValueError("no rows")
                    ready = {"slot": slot, "at": now, "result": "ok", "rows": rows, "retried": retried}
                except (ValueError, TypeError, AttributeError) as e:
                    ready = {"slot": slot, "at": now, "result": "error", "detail": f"unreadable result: {e}"[:160]}
        except Exception as e:                        # never kill the service over a read
            log.exception("owa read %s", slot)
            ready = {"slot": slot, "at": now, "result": "error", "detail": f"{type(e).__name__}: {e}"[:160]}
        with self.lock:
            self._ready = ready
        log.info("owa %s: %s %s", slot, ready["result"], ready.get("detail") or f"{len(ready.get('rows') or [])} rows")
        if self.background and self.on_ready:
            try:
                self.on_ready()
            except Exception:
                log.warning("owa on_ready", exc_info=True)

    def _take_ready(self, now: datetime) -> list[dict] | None:
        with self.lock:
            r, self._ready = self._ready, None
        if r is None:
            return None
        at = r["at"]
        status = {"at": at.isoformat(timespec="seconds"), "slot": r["slot"], "result": r["result"],
                  "detail": r.get("detail", "")}
        if r["result"] != "ok":
            self.store.put("owa_status", status)
            if r["result"] == "signed_out":
                headless = getattr(self.bridge, "no_signin_retry", False)
                if headless:                          # pause until he signs in again (owa-signin clears it)
                    self.store.put("owa_paused", at.isoformat(timespec="seconds"))
                self.store.log(now, "outlook", "Outlook read via browser: Microsoft wants you to sign in again; "
                               + ("reads paused until you do" if headless else "mail not checked"))
                key = f"owa-signin-{at:%Y-%m-%d}"
                with self.lock:
                    self._alerts.append((key, {
                        "tag": "Outlook", "title": "Outlook needs you to sign in again",
                        "body": ("Mail checks are paused. On the PC run: python -m guardian owa-signin (in the Guardian "
                                 "folder), sign in with your code, close the window." if headless else
                                 "Automatic sign-in didn't finish. Open Outlook once in your browser on your PC and sign in."),
                        "actions": ["Open"], "link": OWA_URL, "ref": key, "agent": "guardian"}))
            elif r["result"] == "no_answer":
                self.store.log(now, "outlook", "Outlook read via browser: the Portal Bridge didn't answer; next try next half hour")
            else:
                self.store.log(now, "outlook", f"Outlook read via browser failed: {r.get('detail', '')}"[:200])
            return []
        last = self.store.get("owa_last_read")
        first = not last
        if first:
            cutoff = at - timedelta(hours=self.first_hours)
            self.store.put("owa_floor", cutoff.isoformat(timespec="seconds"))
        else:
            try:
                # 2026-11-23: a row Outlook lists late (the 17:08 "Group Formation" LMS mail showed up only after
                # the read after it) was older than "last read - 15 min" and was dropped for good. Any row from
                # the last LATE_WINDOW that the mail table hasn't seen is new; the table's ids keep it once only.
                cutoff = max(min(datetime.fromisoformat(last) - LAG, at - LATE_WINDOW), at - MAX_BACK)
            except ValueError:
                cutoff = at - timedelta(hours=self.first_hours)
            try:                                      # never before the first read's own cut-off
                floor = self.store.get("owa_floor")
                if floor:
                    cutoff = max(cutoff, datetime.fromisoformat(floor))
            except ValueError:
                pass
        was_pinned = set(self.store.get("mail_pinned_convs", []) or [])
        try:
            self._keep_pins(r["rows"], at)
        except Exception:                             # pins are extra: never lose the mail over them
            log.warning("owa pinned rows", exc_info=True)
        msgs, seen_ids = [], set()
        for row in r["rows"]:
            m = self.to_msg(row, at)
            if not m or m["received"] < cutoff or m["id"] in seen_ids:
                continue                              # older rows: left as seen, never triaged
            if m["conv"] in was_pinned and not self.store.seen_mail(m["id"]):
                continue                              # he unpinned it: pinned mail is old, never "new"
            seen_ids.add(m["id"])
            msgs.append(m)
        self._budget(msgs)
        self.store.put("owa_last_read", at.isoformat(timespec="seconds"))
        status["rows"] = len(r["rows"])
        self.store.put("owa_status", status)
        with self.lock:
            self._summary = {"rows": len(r["rows"]), "first": first}
        return msgs

    def _budget(self, msgs: list[dict]):
        """Cost guard: at most `max_triage` Claude calls per read; when many rows are new, obvious
        promotions and newsletters are set aside by keyword first (never placement mail)."""
        from .triage import Triage

        def trusted(m):
            return (m["sender_addr"].rsplit("@", 1)[-1].lower() if "@" in m["sender_addr"] else "") in TRUSTED_DOMAINS

        # college mail (placements) first, then newest first: the cap never squeezes out placement mail
        new = sorted((m for m in msgs if not self.store.seen_mail(m["id"])),
                     key=lambda m: (trusted(m), m["received"]), reverse=True)
        if len(new) > self.promo_min:
            for m in new:
                if not trusted(m) and PROMO.search(f"{m['subject']} {m['sender']} {m['body'][:300]}"):
                    m["verdict"] = {"important": False, "category": "promo", "priority": "P3", "reason": "",
                                    "task_title": "", "est_min": 0, "deadline": "", "duplicate_of": "",
                                    "how": "prefilter"}
        left = self.max_triage
        for m in new:
            if "verdict" in m:
                continue
            if left > 0:
                left -= 1
            else:
                m["verdict"] = dict(Triage._mail_fallback(m), how="keywords (cap)")

    def to_msg(self, row: dict, now: datetime) -> dict | None:
        """One list row -> the message dict engine.sync_mail expects (None = skip: no time / no id)."""
        if not isinstance(row, dict):
            return None
        # Outlook draws icons (pin, flag) with private-use font glyphs; on pinned rows such a glyph came through
        # as the "subject" (2026-11-21, e.g. ""). Drop them everywhere before parsing.
        row = _clean(row)
        conv = str(row.get("conv") or "").strip()
        aria = str(row.get("aria") or "").strip()
        preview = str(row.get("preview") or "").strip()
        when = str(row.get("when") or "").strip()
        # Only a row's own time counts. Pinned rows show no time; guessing one from the label text read a time
        # inside the text as "today" and made a 5 Nov Northbridge thread look new on 22 Nov (wrong P1 ping). Pinned
        # mail is old by definition (he pinned it), so it is never new.
        if not when or re.search(r"\bPinned\b", str(row.get("flags") or "")):
            return None
        dt, timed = parse_when(when, now)
        if not conv or dt is None or not timed or dt > now + timedelta(minutes=5):
            return None                               # no usable time (or a misread future one): old
        addr = str(row.get("from") or "").strip()
        sender = str(row.get("sender") or "").strip() or (addr.split("@")[0] if addr else "?")
        subject = str(row.get("subject") or "").strip()
        if not subject and aria:                      # pinned rows: take it from the label
            head = aria
            t = find_when(aria, preview)
            if t and t in head:
                head = head[:head.rindex(t)]
            for w in (row.get("flags") or "").split() + [sender]:
                head = head.replace(w, " ", 1) if w else head
            subject = re.sub(r"\s+", " ", head).strip(" ,.-")[:140]
        flags = str(row.get("flags") or "")
        box = str(row.get("box") or "Inbox")
        return {"id": f"owa:{conv}|{dt:%Y-%m-%dT%H:%M}", "conv": conv, "received": dt, "sender": sender[:120],
                "sender_addr": addr, "subject": subject or "(no subject)", "body": preview or aria,
                "importance": "high" if re.search(r"\bhigh importance\b|\bimportant\b", flags, re.I) else "normal",
                # design note: "Other" mail is read too (placement mail lands there), so every row
                # counts as focused and engine's skip_other_inbox never drops it.
                "focused": True, "box": box, "link": OWA_URL, "read": not row.get("unread", False),
                "org": sender_org(sender, addr)}
