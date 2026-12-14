"""What visitors may see on the public site (a design rule, design note; contract: LOGIN_CONTRACT.md).

Owner: "if he logs in he sees everything in detail; other people see from outside how many pings, what
type of ping, but not details ... What stocks I own is fine, but not at what price I own them ... The way
you remove it is not by removing it entirely, but by entirely blurring it so that a person knows that
there was something here, but you can only see it after logging in."

So nothing is deleted from the public copy: private text is replaced by a MASK, a string that starts with
U+2063 (INVISIBLE SEPARATOR) followed by lorem filler with the same word-length shape, and private numbers
become "⁣0000⁤" / "⁣0000.00⁤". The site's UI (SUI.locked) blurs these. Masks are deterministic, so
the public copy only changes when the real state does.

    mask(value)                -> the masked form of one value (strings, numbers; containers walked)
    public_state(agent, state) -> the public copy of an agent's /api/state (already scrub()bed)
    public_event(e)            -> the public copy of one ledger event
    locked(value)              -> True for a masked string

Kept visible: ids, refs, kinds/types, statuses, levels, priorities, counts/KPI numbers, times and dates,
booleans, agent names, connection/health info, equity tickers + company names + sectors, market prices and
moves, the index benchmarks and market news headlines; each public event also gets `group` (its ping type).
Masked: every other text about the owner (tasks, mail, placement roles, courses and assignments, digests,
reasons) and his own equity position (cost, target, quantity, value, P&L/return, weight, analyst targets,
the thesis, its authorship and chats, notes), and the owner's own notes from the website (`notes`, a design rule).
Links to private pages are blanked (a masked href is useless).
A mask is "⁣" + filler + "⁤" (the closing U+2064 marks where it ends inside a longer string).
"""
from __future__ import annotations

import hashlib
import re

LOCK = "⁣"
END = "⁤"               # INVISIBLE PLUS: closes a mask (helps where a mask sits inside a longer string)
MAX_FILL = 120
_LOREM = ("loremipsumdolorsitametconsecteturadipiscingelitseddoeiusmodtemporincididuntutlaboreetdolore"
          "magnaaliquautenimadminimveniamquisnostrudexercitationullamcolaborisnisiutaliquipexeacommodo")
NUM_INT, NUM_FLOAT = LOCK + "0000" + END, LOCK + "0000.00" + END     # fixed shape: the size of a number is private too

# Equity: per-stock market price levels (last close, intraday price, 1-month closes, 52-week range) are
# public market data and stay visible (main session, 2026-11-21); his own cost, target, P&L, weights, the
# analyst targets and the thesis stay masked either way.
EQUITY_MARKET_PRICES_PUBLIC = True


def locked(v) -> bool:
    return isinstance(v, str) and v.startswith(LOCK)


def _fill(s: str) -> str:
    out, i = [], 0
    for ch in " ".join(s.split()):                   # newlines/tabs -> one space; word lengths kept
        if len(out) >= MAX_FILL:
            break
        if ch == " ":
            out.append(" ")
            continue
        c = _LOREM[i % len(_LOREM)]
        i += 1
        out.append(c.upper() if ch.isupper() else c)
    return "".join(out).rstrip()


def mask(v):
    """The masked form of a value. None, booleans, "" and masks stay; containers are walked."""
    if v is None or isinstance(v, bool):
        return v
    if isinstance(v, int):
        return NUM_INT
    if isinstance(v, float):
        return NUM_FLOAT
    if isinstance(v, str):
        if v == "" or locked(v):
            return v
        return LOCK + (_fill(v) or "x") + END
    if isinstance(v, (list, tuple)):
        return [mask(x) for x in v]
    if isinstance(v, dict):
        return {k: mask(x) for k, x in v.items()}
    return LOCK + "x" + END


# ---------------------------------------------------------------- shared leaf rules
# ISO dates/times ("2026-11-21", "2026-11-21T11:15:00+05:30", "2026-11-21 11:30") and clock times ("0:29")
TIMEISH = re.compile(r"^\d{4}-\d{2}-\d{2}([T ]\d{2}(:\d{2}){0,2}(\.\d+)?(Z|[+-]\d{2}:?\d{2})?)?$|^\d{1,2}:\d{2}(:\d{2})?$")
KEEP_KEYS = {
    "id", "task_id", "ref", "source_id", "job_id", "kind", "type", "status", "status_level", "level",
    "priority", "mode", "agent", "risk", "via", "freshness", "impact", "market", "symbol", "currency",
    "color", "page", "short", "name", "label", "due_label", "deadline_label", "posted", "when", "tag",
    "actions", "browser", "version", "decode_status", "outcome", "channels", "source",
    "sector", "report_time", "task_state", "how", "d", "t", "at", "ts", "start", "end", "due", "date",
    "day", "received", "position", "handled", "pinned",
}
TIME_KEYS = {"at", "ts", "t", "d", "date", "day", "start", "end", "due", "when", "received", "posted", "written",
             "updated", "added", "deadline", "until", "since"}


def time_key(key: str) -> bool:
    """Date/time fields stay visible at any depth (times are part of the public outline)."""
    return key in TIME_KEYS or key.endswith(("_at", "_date", "_ts", "_time"))


URL_KEYS = {"link", "url", "url_local", "application_url", "jd_url", "portal_url", "portal", "file_url"}
KEEP = object()
BLANK = object()


def _default(path: tuple, v, mask_numbers: bool = False):
    key = path[-1] if path else ""
    if v is None or isinstance(v, bool):
        return v
    if isinstance(v, (int, float)):
        return mask(v) if mask_numbers else v
    if not isinstance(v, str):
        return mask(v)
    if v == "" or locked(v):
        return v
    if key in URL_KEYS:
        return ""
    if TIMEISH.match(v) or key in KEEP_KEYS or time_key(key):
        return v
    return mask(v)


def _walk(o, path: tuple, leaf):
    """leaf(path, value) -> new value (or KEEP / BLANK). path = the dict keys down to here (no indices)."""
    if isinstance(o, dict):
        return {k: _walk(v, path + (k,), leaf) for k, v in o.items()}
    if isinstance(o, list):
        return [_walk(v, path, leaf) for v in o]
    r = leaf(path, o)
    return o if r is KEEP else "" if r is BLANK else r


# ---------------------------------------------------------------- equity position text
POSITION_TEXT = re.compile(
    r"(?i)\b(my|your|his)\s+(target|cost|avg|average|buy|position|stake|holding|holdings|shares|quantity|"
    r"p&l|return|entry)\b|\bavg\.?\s*cost|\baverage\s+(cost|price)\b|\bbought\s+at\b|\bbuy\s+price\b|"
    r"\bcost\s+basis\b|\bholding\s+until\b|\bunreali[sz]ed\b|\bp&l\b|\bqty\b|\bquantity\b|"
    r"\bportfolio\s+weight\b|\bto\s+target\b|\breturn\s+since\b|\bposition\s+(size|value)\b")
_positions: set[str] = set()       # his cost / target figures, from the last equity state seen


def note_positions(state) -> set[str]:
    """Remember the owner's own position figures (cost, target) so a headline that quotes them is masked."""
    found = set()
    for m in ((state or {}).get("markets") or {}).values() if isinstance(state, dict) else []:
        for s in (m or {}).get("stocks") or []:
            pos = s.get("position") if isinstance(s, dict) else None
            for k in ("avg_cost", "target", "buy_price", "cost"):
                x = (pos or {}).get(k)
                if isinstance(x, (int, float)) and not isinstance(x, bool) and x:
                    found.add(str(int(x)) if float(x).is_integer() else str(x))
    if found:
        _positions.clear()
        _positions.update(found)
    return found


def position_text(s: str) -> bool:
    if not isinstance(s, str) or not s:
        return False
    if POSITION_TEXT.search(s):
        return True
    for n in _positions:
        if re.search(r"(?<![\d.,])" + re.escape(n) + r"(?![\d])", s.replace(",", "")):
            return True
    return False


def _headline(v):
    """Market news text: visible, unless it talks about his own position or quotes his figures."""
    if isinstance(v, str) and v and not locked(v) and position_text(v):
        return mask(v)
    return v


# ---------------------------------------------------------------- per agent
# The homepage boxes (overview `home`, 2026-11-22): a whitelist. Flags, priorities, labels, refs and times
# stay; titles, subjects, senders, previews, course and list names are masked; stock symbols, names and %
# moves are public (owner, a design rule) and a stock's headline goes through _headline.
HOME_KEEP = {"ref", "priority", "label", "important", "handled", "pinned", "due", "at", "received", "ts",
             "usd_inr", "mail_other"}
HOME_EQUITY_KEEP = {"symbol", "name", "market", "level", "chg_pct", "ref", "ts"}
# "when" labels the overview writes: "Overdue 2 d", "Today", "Tomorrow 09:00–10:00", "Mon 24 Nov 10:15"
WHEN_LABEL = re.compile(r"^(?:(?:Overdue|Today|Tomorrow|Yesterday|Mon|Tue|Wed|Thu|Fri|Sat|Sun|Jan|Feb|Mar|Apr|"
                        r"May|Jun|Jul|Aug|Sep|Oct|Nov|Dec|d|h|days?|\d{1,4}(?::\d{2})?)(?:\s*[–-]\s*|\s+|$))+$")


def _home_leaf(path, v):
    key = path[-1] if path else ""
    if v is None or isinstance(v, bool):
        return KEEP
    if "equity" in path:
        if key == "title":
            return _headline(v)
        return KEEP if key in HOME_EQUITY_KEEP else mask(v)
    if key == "when":
        return KEEP if isinstance(v, str) and (v == "" or TIMEISH.match(v) or WHEN_LABEL.match(v)) else mask(v)
    if key in HOME_KEEP:
        return KEEP if not isinstance(v, str) or v == "" or key not in ("due", "at", "received", "ts") \
            or TIMEISH.match(v) else mask(v)
    return mask(v)


# The other apps on his PC (overview `apps_today`, 2026-12-04; the timeline's appfeed): the PC sends one count
# per app for the day. Visitors get the app's fixed name and a count bucket, nothing else. The public block is
# rebuilt from this whitelist, so a field added on the PC later can never reach a visitor; an id that is not
# listed here is dropped; the name comes from this table, never from the state.
APP_NAMES = {}
APP_BUCKETS = (100, 50, 20, 10, 5, 1)
_DAY = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def app_bucket(n) -> str | None:
    """12 -> "10+". None for anything that is not a whole number of 1 or more."""
    if isinstance(n, bool) or not isinstance(n, int) or n < 1:
        return None
    return next(f"{b}+" for b in APP_BUCKETS if n >= b)


def public_apps(block) -> dict | None:
    if not isinstance(block, dict) or not isinstance(block.get("apps"), list):
        return None
    apps, seen = [], set()
    for a in block["apps"]:
        aid = a.get("id") if isinstance(a, dict) else None
        bucket = app_bucket(a.get("n")) if isinstance(a, dict) else None
        if not isinstance(aid, str) or aid not in APP_NAMES or aid in seen or bucket is None:
            continue
        seen.add(aid)
        apps.append({"id": aid, "name": APP_NAMES[aid], "bucket": bucket})
    if not apps:
        return None
    day = block.get("day")
    return {"day": day if isinstance(day, str) and _DAY.match(day) else None, "apps": apps}


def _orchestrator(st: dict) -> dict:
    apps = public_apps(st.get("apps_today"))
    st = {k: v for k, v in st.items() if k != "apps_today"}      # never walked: only the rebuilt block goes out

    def leaf(path, v):
        if path[:1] == ("home",):
            return _home_leaf(path, v)
        if "health" in path or path[-1:] in (("what",), ("when",), ("currency",)):
            return KEEP if not isinstance(v, str) or path[-1] not in URL_KEYS else BLANK
        if "last_ping" in path and path[-1] == "title":
            return KEEP                                  # decided below, per agent
        return _default(path, v)

    out = _walk(st, (), leaf)
    for a in out.get("agents") or []:
        lp = a.get("last_ping") if isinstance(a, dict) else None
        if isinstance(lp, dict) and "title" in lp:
            lp["title"] = _headline(lp["title"]) if a.get("id") == "equity" else mask(lp["title"])
    if apps:
        out["apps_today"] = apps
    return out


def _guardian_mail(st: dict) -> dict:
    """Guardian's mail list keeps only {received, important, label, priority, sender_org} (since
    2026-11-21, first rule-31 step); sender_org is masked on top of that by the walk."""
    st = dict(st)
    def slim(m):                                          # 2026-11-22: + handled/pinned flags (never text)
        return {"received": m.get("received") or "", "important": bool(m.get("important")),
                "label": m.get("label") or "", "priority": m.get("priority") or "",
                "sender_org": m.get("sender_org") or "", "handled": bool(m.get("feedback")),
                "pinned": bool(m.get("pinned"))}
    st["mail"] = [slim(m) for m in (st.get("mail") or []) if isinstance(m, dict)]
    if "pinned" in st:                                    # Outlook pins: counted, never readable
        st["pinned"] = [dict(slim(m), pinned=True) for m in (st.get("pinned") or []) if isinstance(m, dict)]
    return st


def _guardian(st: dict) -> dict:
    def leaf(path, v):
        if "connections" in path and path[-1] in ("detail", "name", "id"):
            return KEEP                                   # connection health ("Last read failed: timeout")
        return _default(path, v)
    return _walk(_guardian_mail(st), (), leaf)


def _placement(st: dict) -> dict:
    def leaf(path, v):
        if "analysis" in path:
            return mask(v) if isinstance(v, str) and v else v          # the decoder's read on the role
        if "last_refresh" in path or "bridge" in path:
            return KEEP                                   # portal health
        return _default(path, v)
    return _walk(st, (), leaf)


def _academic(st: dict) -> dict:
    def leaf(path, v):
        if "mail_changes" in path:                        # 2026-11-23: class changes read from his mail; only times,
            key = path[-1] if path else ""                # kinds and refs stay (titles hide in via/partner/title)
            if v is None or isinstance(v, bool) or isinstance(v, (int, float)):
                return KEEP
            if isinstance(v, str) and (v == "" or time_key(key) or TIMEISH.match(v) or key in ("kind", "ref", "id", "status")):
                return KEEP
            return mask(v)
        if "last_refresh" in path or "bridge" in path:
            return KEEP
        if path[-1:] == ("name",) and "bridge" not in path:
            return mask(v)                                # course and file names
        return _default(path, v)
    return _walk(st, (), leaf)


EQ_PUBLIC_NUMS = {"chg_pct", "chg_7d_pct", "chg_1m_pct", "analysts", "revisions"}
EQ_MARKET_PRICE_KEYS = {"last", "price", "close", "low", "high"}
EQ_HEADLINE_PATHS = ("news", "highlights", "brief", "pings", "day_alerts")


# The Assets section (2026-12-13): public market data (prices, averages, ratio, rule lines with their numbers) stays
# visible; the research view's text is masked like an analyst digest (verdict, sources and links stay, as for broker research).
ASSET_TEXT_KEEP = {"reason", "label", "group", "name", "symbol", "kind", "state", "verdict", "skipped", "note", "bond_note",
                   "headline", "freshness", "currency", "source", "id", "brief", "from", "to", "as_of", "ref", "yahoo"}


def _asset_leaf(path, v):
    key = path[-1] if path else ""
    if v is None or isinstance(v, (bool, int, float)):
        return KEEP
    if not isinstance(v, str) or v == "" or locked(v):
        return KEEP
    if key == "url":
        return KEEP if v.startswith(("http://", "https://")) else ""
    if key in ASSET_TEXT_KEEP or TIMEISH.match(v) or time_key(key):
        return KEEP
    return mask(v)                                    # the research summary, and any field not listed: deny by default


# His stock controls (2026-12-13): the removed list and the results of removing / buying / selling are his alone.
# A visitor's copy has neither key at all, not even masked (a masked "removed" list would still show how many).
EQ_OWNER_ONLY = ("removed", "results")


def _equity(st: dict) -> dict:
    note_positions(st)
    st = {k: v for k, v in st.items() if k not in EQ_OWNER_ONLY}

    def leaf(path, v):
        key = path[-1] if path else ""
        if path[:1] == ("assets",):
            return _asset_leaf(path, v)
        if "position" in path:                            # his cost, target, return: all of it
            return mask(v)
        if "view" in path and "research" not in path:     # a design rule (2026-11-25): his stance, why, shaky, expected return
            if v is None or isinstance(v, bool) or (isinstance(v, str) and (TIMEISH.match(v) or time_key(key))):
                return KEEP
            if key in URL_KEYS:
                return ""                                 # like the thesis: no links
            if key in ("currency", "date", "updated"):
                return KEEP
            return mask(v)
        if "review" in path or "reviews" in path:         # a design rule: his "Review my position" answers are his
            return KEEP if v is None or isinstance(v, bool) or time_key(key) else mask(v)
        if "thesis" in path:                              # his thesis (and the analyst target in it)
            if v is None or isinstance(v, bool) or key in ("status", "intact", "currency") \
                    or (isinstance(v, str) and (TIMEISH.match(v) or time_key(key))):
                return KEEP
            if key in EQ_PUBLIC_NUMS:
                return KEEP
            return "" if key in URL_KEYS else mask(v)
        in_stock = "stocks" in path
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            if not in_stock or key in EQ_PUBLIC_NUMS:
                return KEEP                               # index levels, % moves, counts
            if EQUITY_MARKET_PRICES_PUBLIC and key in EQ_MARKET_PRICE_KEYS and "research" not in path:
                return KEEP
            return mask(v)
        if "research" in path:
            if key in ("broker", "rating", "source", "url", "date", "added", "by", "currency", "kind"):
                return KEEP
            return mask(v) if isinstance(v, str) and v and not TIMEISH.match(v) and not time_key(key) else KEEP
        if any(p in path for p in EQ_HEADLINE_PATHS) and key not in URL_KEYS:
            return _headline(v)
        if key in URL_KEYS and any(p in path for p in EQ_HEADLINE_PATHS):
            return KEEP                                   # public news links
        return _default(path, v)
    return _walk(st, (), leaf)


# ---------------------------------------------------------------- refs and key names (deny by default)
# A ref is "<kind>:<rest>". The rest is an opaque id for these kinds (Google task ids, mail hashes, role
# uuids, public tickers, system / agent health keys) and stays as it is. Any other kind can carry words:
# "assess:<course code>:<slug of the assessment title>", "course:<course code>". Their rest is replaced
# by a short keyed hash, the same for the same ref, so the visitor's page still pairs items with pings.
OPEN_REFS = {"task", "mail", "role", "role-deadline", "stock", "stock-news", "system", "agent"}
REF_KEYS = {"ref", "source_ref", "parent_ref"}
_SALT = b""


def set_salt(secret: str) -> None:
    """Key the ref hashes (the publisher passes its push token, which visitors never see), so a short
    private part such as a course code cannot be found by hashing every guess."""
    global _SALT
    _SALT = (secret or "").encode("utf-8")


def _hash(s: str, n: int = 12) -> str:
    return hashlib.sha256(_SALT + b"\0" + s.encode("utf-8")).hexdigest()[:n]


def public_ref(r, open_kinds=OPEN_REFS):
    """The public form of one ref: open kinds unchanged, any other kind keeps only its first part. An agent
    with no rules here passes no open kinds: all its refs are hashed."""
    if not isinstance(r, str) or not r or locked(r):
        return r
    kind, sep, rest = r.partition(":")
    if sep and kind in open_kinds:
        return r
    if not sep:
        return "h" + _hash(r)
    return kind + ":h" + _hash(rest)


PLAIN_KEY = re.compile(r"^[a-z_][a-z0-9_-]*$")


def _key(k) -> str:
    """A dict key that is data, not a field name (a portal's host name, an e-mail, a course code), becomes
    a short hash; ordinary field names stay."""
    k = str(k)
    return k if PLAIN_KEY.match(k) else "k" + _hash(k, 8)


def _refs_and_keys(o, keys: bool, open_kinds=OPEN_REFS):
    if isinstance(o, dict):
        return {(_key(k) if keys else k): (public_ref(v, open_kinds) if k in REF_KEYS
                                           else _refs_and_keys(v, keys, open_kinds))
                for k, v in o.items()}
    if isinstance(o, list):
        return [_refs_and_keys(v, keys, open_kinds) for v in o]
    return o


# An agent with no rules here (a friend's added agent, or a new one before its rules are written): deny by
# default. Every number and every text is masked; only the agent block's own status fields, enum-like
# fields and times stay, and field names outside this list are replaced too.
UNKNOWN_AGENT_KEEP = {"name", "short", "status", "status_level", "color", "page", "version", "mode"}
UNKNOWN_ENUMS = {"id", "kind", "type", "status", "status_level", "level", "priority", "agent"}
UNKNOWN_KEYS = KEEP_KEYS | TIME_KEYS | {"agent", "items", "title", "detail", "notes", "summary", "health",
                                         "last_refresh", "events", "list", "count"}


def _unknown(st: dict) -> dict:
    def leaf(path, v):
        key = path[-1] if path else ""
        if v is None or isinstance(v, bool):
            return KEEP
        if isinstance(v, str) and (v == "" or locked(v)):
            return KEEP
        if isinstance(v, str) and path[:1] == ("agent",) and len(path) == 2 and key in UNKNOWN_AGENT_KEEP:
            return KEEP
        if isinstance(v, str) and (TIMEISH.match(v) and (time_key(key) or key in TIME_KEYS)):
            return KEEP
        if isinstance(v, str) and key in UNKNOWN_ENUMS and re.fullmatch(r"[a-z_-]{1,24}|P\d", v):
            return KEEP
        if key in REF_KEYS:
            return KEEP                                   # hashed below
        return mask(v)

    def keys(o):
        if isinstance(o, dict):
            out, n = {}, 0
            for k, v in o.items():
                if str(k) in UNKNOWN_KEYS or time_key(str(k)):
                    out[k] = keys(v)
                else:
                    n += 1
                    out["field%d" % n] = keys(v)
            return out
        if isinstance(o, list):
            return [keys(v) for v in o]
        return o
    return keys(_walk(st, (), leaf))


RULES = {"orchestrator": _orchestrator, "guardian": _guardian, "placement": _placement,
         "academic": _academic, "equity": _equity}


def public_state(agent: str, st):
    """The public copy of one agent's state. Unknown agents are denied by default (_unknown). Refs whose
    rest can carry words are hashed, and data used as a key name is replaced (Equity keeps its tickers)."""
    if not isinstance(st, dict):
        return st
    apps = public_apps(st.get("apps_today"))             # whichever state carries it: rebuilt, never walked
    if "apps_today" in st:
        st = {k: v for k, v in st.items() if k != "apps_today"}
    fn = RULES.get(agent)
    out = fn(st) if fn else _unknown(st)
    out = _refs_and_keys(out, keys=agent != "equity", open_kinds=OPEN_REFS if fn else frozenset())
    if "notes" in st:
        out["notes"] = public_notes(st["notes"])
    if apps:
        out["apps_today"] = apps
    return out


# the agents with rules here, plus the ledger's own "system" lines and Relay's counts page
KNOWN_AGENTS = set(RULES) | {"system", "relay"}


def public_notes(n):
    """The owner's notes {ref: text}: every text masked, whatever it says (a note that is only a
    date would otherwise pass as a time). Refs go through public_ref, as on each item."""
    if isinstance(n, dict):
        return {public_ref(str(r)): (mask(t) if isinstance(t, str) and t else mask(str(t)) if t else "")
                for r, t in n.items()}
    return mask(n) if n else n


# ---------------------------------------------------------------- ledger events
# The site lists pings in plain groups worked out from the title's wording (groupOf in
# _shared/sui/agentpage.js). A masked title has no wording left, so the public copy carries `group`,
# worked out here from the full title with the same rules. Keep the two in step.
GROUPS = ["Urgent", "Deadlines", "Reminders", "New", "News", "Summaries ready", "Booked time", "Emails", "Tasks",
          "Done", "Updates", "Routine news"]
_G_SUMMARY = re.compile(r"^(summary ready|lecture summary|full analysis ready|revision pack|first draft|flashcards|"
                        r"tonight's brief)", re.I)
_G_REMIND_T, _G_REMIND_D = re.compile(r"^(reminder|cold-call|tomorrow's prep|up next)", re.I), re.compile(r"^up next", re.I)
_G_DEADLINE_T = re.compile(r"^(deadline|due |submitted|new assignment)|closes within", re.I)
_G_DEADLINE_D = re.compile(r"^deadline", re.I)
_G_NEWS_D = re.compile(r"^(positive|negative|neutral)\b", re.I)
_G_NEW_T, _G_NEW_D = re.compile(r"^new\b", re.I), re.compile(r"^new ", re.I)


def group_of(e: dict) -> str:
    """Python twin of groupOf() in _shared/sui/agentpage.js (2026-11-21)."""
    t, d = str(e.get("title") or ""), str(e.get("detail") or "")
    kind = e.get("kind")
    if e.get("group") in GROUPS:
        return e["group"]
    if e.get("priority") == "low":
        return "Routine news"
    if kind == "alert" or e.get("priority") == "high":
        return "Urgent"
    if kind == "digest" or _G_SUMMARY.search(t):
        return "Summaries ready"
    if _G_REMIND_T.search(t) or _G_REMIND_D.search(d):
        return "Reminders"
    if _G_DEADLINE_T.search(t) or _G_DEADLINE_D.search(d):
        return "Deadlines"
    if kind in ("block", "replan"):
        return "Booked time"
    if kind == "mail":
        return "Emails"
    if _G_NEWS_D.search(d):
        return "News"
    if _G_NEW_T.search(t) or _G_NEW_D.search(d):
        return "New"
    if kind == "done":
        return "Done"
    if kind in ("task", "merge"):
        return "Tasks"
    return "Updates"


EVENT_KEEP = {"id", "ts", "day", "agent", "kind", "channels", "outcome", "ref", "needs_decision", "span",
              "priority", "group"}
EQUITY_NEWS_KINDS = {"ping", "digest", "alert", "ack"}


def public_event(e: dict) -> dict:
    """Public copy of a ledger event: id, ts, agent, kind, channels, outcome, ref, span... stay; title and
    detail are masked, except Equity news / brief lines (market headlines), unless they need a decision
    about his position or quote his position."""
    eq_news = e.get("agent") == "equity" and e.get("kind") in EQUITY_NEWS_KINDS and not e.get("needs_decision")
    out = {}
    for k, v in e.items():
        if k in ("origin", "pub"):
            continue
        if k in REF_KEYS:
            out[k] = public_ref(v, OPEN_REFS if e.get("agent") in KNOWN_AGENTS else frozenset())
        elif k in EVENT_KEEP:
            out[k] = v
        elif k in ("title", "detail") and eq_news:
            out[k] = _headline(v)
        else:
            out[k] = mask(v)
    out["group"] = group_of(e)                    # from the full title: visitors still see the ping type
    return out
