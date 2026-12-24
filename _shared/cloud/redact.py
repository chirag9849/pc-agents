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

Kept visible: ids, refs, kinds/types, statuses, levels, priorities, counts/KPI numbers, booleans,
the times of the site itself (last sync and publish, connection health; never Guardian's), agent names, connection/health info, equity tickers + company names + sectors, market prices and
moves, the index benchmarks and market news headlines; each public event also gets `group` (its ping type).
Masked: every other text about the owner (tasks, mail, placement roles, courses and assignments, digests,
reasons) and his own equity position (cost, target, quantity, value, P&L/return, weight, analyst targets,
the thesis, its authorship and chats, notes), and the owner's own notes from the website (`notes`, a design rule).
Links to private pages are blanked (a masked href is useless).
Removed, not masked ("Hide the times", design note): every start, end, due, finished, booked and next-reminder time
or date of his meetings, tasks, interviews, assignments and deadlines, and whatever gives one away (durations, "Today" /
"Overdue" on a single item, lists sorted by time). Since the same day also when a mail arrived, when a ping went out (its
day and "2 h ago" too) and when Guardian last looked, for every agent (hide_sent_times below); a ping about public news
keeps the date the news came out. `how_many` says how many there are instead (hide_times below; its twin
is src/times.js, which cleans stored rows and older public copies in the Worker at read time). Equity and Counter are not touched.
A mask is "⁣" + filler + "⁤" (the closing U+2064 marks where it ends inside a longer string).
"""
from __future__ import annotations

import hashlib
import json
import re
from datetime import date, timedelta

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
    return _no_thesis(v)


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
        if "health" in path or path[-1:] in (("what",), ("when",), ("currency",), ("section",)):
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
                   "headline", "freshness", "currency", "source", "id", "brief", "from", "to", "as_of", "ref", "yahoo", "price_from"}


# The case for and against a fund, gold or a property trust (22 Dec 2026, round 5): our own research from public sources, with
# nothing of his in it, so a visitor reads it like a company's case. By field name: a field added later is masked, a number too.
ASSET_CASE_KEEP = {"lean", "confidence", "as_of", "by", "symbol", "id", "type", "date", "from", "source_id", "source_ids", "replaced", "because",
                   "what", "text", "title", "quote", "quote_words", "why_confidence", "change_mind", "gaps", "label", "value", "period", "changed", "thesis", "risk", "watch"}


# The short card (2026-12-22, message 308). An asset's card is public research with no holding in it, so all its listed fields
# stay readable (round 5). A stock's card is his own view of a stock he holds, so his copy of it is replaced by the public
# case's words first (hide_holdings).
CARD_ASSET_KEEP = {"signal", "meaning", "if_out", "if_own", "own_why", "what", "as_of", "date", "base_date", "by", "unit", "direction", "horizon", "source",
                   "who", "from", "to", "publisher", "thesis", "risk", "watch", "text", "differs", "since"}
CARD_STOCK_KEEP = {"what", "signal", "meaning", "if_out", "if_own", "own_why"}      # hide_holdings has put the public case's own there
# The strength of a case (2026-12-22, messages 329 to 332; equity/case.py): added up from public figures only, his holding,
# cost and target never go into it, so `card.case` and the rare chance block are readable, for a stock too. By field name:
# a field added later is masked until it is listed here.
CASE_KEEP = {"kind", "strength", "total", "cap", "cap_why", "signal", "why", "parts", "failed", "unknown", "stop", "gates_left",
             "chance_line", "worth", "for", "against", "buy_if", "sell_if", "as_of", "stale", "share", "label", "if_out", "if_own", "judged", "five", "left_out", "close",
             "closes", "sure", "tag", "add", "turn", "arm", "grey", "price_line", "gates", "unscored", "never", "not_rare", "stay_out", "changed", "held", "moved", "basis", "wait",
             "own_why", "dear", "legal", "news", "about", "note", "beside"}
CASE_INNER = {"id", "name", "ask", "weight", "must", "marks", "points", "found", "source", "title", "publisher", "date", "n", "ok", "why",
              "bad", "middle", "good", "price", "currency", "unsure", "method", "missing", "text", "when", "label", "rows", "say", "near", "mixed", "assume", "drives", "since", "from", "to", "on", "where", "rule", "own"}
CHANCE_KEEP = {"symbol", "name", "why", "gate", "checked", "change", "date", "missed", "crash"}
BOND_KEEP = {"name", "pct", "date", "source", "publisher", "title"}      # what a government bond pays: a public yardstick


def _in_case(path) -> int | None:
    """Where the public case starts in this path (just after card.case), else None."""
    return next((i + 2 for i in range(len(path) - 2) if path[i] == "card" and path[i + 1] == "case"), None)


def _case_leaf(path, v, at: int):
    if v is None or v == "" or locked(v):
        return KEEP
    if path[-1] == "url":
        return KEEP if str(v).startswith(("http://", "https://")) else ""
    keys = [k for k in path[at:] if isinstance(k, str)]
    if keys and keys[0] in CASE_KEEP and all(k in CASE_INNER for k in keys[1:]):
        return KEEP
    return None if isinstance(v, bool) else mask(v)


def _name(path) -> str:
    """The field a text belongs to: for a line in a list, the list's own name."""
    return next((k for k in reversed(path) if isinstance(k, str)), "")


def _card_leaf(path, v, keep: set, public: bool):
    key, at = _name(path), _in_case(path)
    if at:
        return _case_leaf(path, v, at)
    if v is None or v == "" or locked(v):
        return KEEP
    if isinstance(v, bool):
        return KEEP if public else None                   # which checks passed says how a holding is doing
    if key == "url":
        return KEEP if public and str(v).startswith(("http://", "https://")) else ""
    if isinstance(v, (int, float)):
        return KEEP if public else mask(v)
    return KEEP if key in keep or "checks" in path and key == "text" else mask(v)


CASE_OWNER_LINE = "Automatic updates are off until you allow them."      # equity/asset_case.py public(); owner only


def _asset_leaf(path, v):
    key = _name(path)
    if "card" in path:
        return _card_leaf(path, v, CARD_ASSET_KEEP, True)
    if "case" in path or "case_history" in path:
        if v is None or isinstance(v, bool) or v == "" or locked(v):
            return KEEP
        if key == "url":
            return KEEP if str(v).startswith(("http://", "https://")) else ""
        return KEEP if key in ASSET_CASE_KEEP or ("sources" in path and key in ("publisher", "title")) else mask(v)
    if path[-2:] == ("case_status", "text"):
        # why a read failed, when it is tried again, a public headline: no research in it. The switch is his to turn on
        return v.replace(CASE_OWNER_LINE, "").strip() if isinstance(v, str) and CASE_OWNER_LINE in v else KEEP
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
# The rare chance block: which names passed on public facts is public; which of them his own reasons hold back is not.


# (which stocks he owns, and what he thinks of them, is taken out before this by hide_holdings)


def _equity(st: dict) -> dict:
    note_positions(st)
    st = {k: v for k, v in st.items() if k not in EQ_OWNER_ONLY}
    if isinstance(st.get("chance"), dict):
        st["chance"] = {k: v for k, v in st["chance"].items() if k in ("pass", "near", "checked", "date", "missed", "crash")}

    def leaf(path, v):
        key = path[-1] if path else ""
        if path[:1] == ("chance",):
            return KEEP if v is None or key in CHANCE_KEEP else mask(v)
        if path[:1] == ("bonds",):
            if key == "url":
                return KEEP if str(v).startswith(("http://", "https://")) else ""
            return KEEP if v is None or key in BOND_KEEP else mask(v)
        if path[:1] == ("assets",):
            return _asset_leaf(path, v)
        if "card" in path:                                # the short card of a stock: his stance, confidence, thesis, return
            return _card_leaf(path, v, CARD_STOCK_KEEP, False)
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
    """Times are denied too ("Hide the times", 2026-12-22): only the agent block's own (its last sync) stay."""
    def leaf(path, v):
        key = path[-1] if path else ""
        if v is None or isinstance(v, bool):
            return KEEP
        if isinstance(v, str) and (v == "" or locked(v)):
            return KEEP
        if isinstance(v, str) and path[:1] == ("agent",) and len(path) == 2 and key in UNKNOWN_AGENT_KEEP:
            return KEEP
        if isinstance(v, str) and TIMEISH.match(v) and (time_key(key) or key in SYNC_KEYS):
            return KEEP if path[:1] == ("agent",) or key in SYNC_KEYS else BLANK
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


# ---------------------------------------------------------------- "Hide the times"
# Visitors see how many meetings, tasks, interviews, assignments and deadlines there are, never when. This runs over the
# public copy of the agents that carry his schedule and denies by default: a string that is, holds or stands for a time is
# emptied wherever it is, unless it sits in one of the places listed as kept. The Worker runs the same rules at read time on
# any copy without the `times_hidden` mark (src/times.js): change both together (tests/test_hide_times.py compares them).
TIMED_AGENTS = {"guardian", "academic", "placement", "orchestrator"}
# kept: the site's own times (sync, publish, health) and when a post was made. What sits under last_ping / pings / equity
# was cleaned by hide_sent_times before this runs
SYNC_KEYS = {"generated_at", "published_at", "last_sync", "now", "posted", "last_push", "as_of"}
KEEP_UNDER = {"health", "connections", "monitoring", "bridge", "last_refresh", "costs", "last_ping", "pings", "equity",
              "apps_today"}
MAIL_LISTS = {"mail", "pinned", "mail_rest"}
WHEN_KEYS = TIME_KEYS | {"due_label", "due_raw", "deadline_label", "tag", "time", "book_by", "slot", "next", "position",
                         "when_iso", "first_discovered", "created", "report", "booking", "risk"}
LENGTHS = re.compile(r"(^|_)(mins?|minutes|hours?|h|days|secs?|seconds|left|late)$")     # durations: they give an end time away
SCHEDULE_FLAGS = {"closing48", "missed", "moved", "book", "nobook", "changed"}           # true only near a date
_MON3 = r"(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*"
HAS_TIME = re.compile(rf"(?<!\d)\d{{4}}-\d{{2}}-\d{{2}}|(?<!\d)\d{{1,2}}:\d{{2}}(?!\d)|\b\d{{1,2}}(?:st|nd|rd|th)?\s+{_MON3}\b"
                      rf"|\b{_MON3}\s+\d{{1,2}}\b|\b\d{{1,2}}(?:\.\d{{2}})?\s?[ap]m\b|(?<!\d)1[5-9]\d{{8}}(?:\d{{3}})?(?!\d)"
                      r"|^(?:today|tonight|tomorrow|tmrw|yesterday|overdue|(?:mon|tue|wed|thu|fri|sat|sun)[a-z]*)\b", re.I)
_DATE_IN = re.compile(r"\d{4}-\d{2}-\d{2}")
_ENDED = {"submitted", "done", "held", "ongoing"}
# lists whose order is not a time order; every other list of items is put in the order of its (hashed) refs
ORDERED = {"subjects", "sessions", "agents", "courses", "lists", "connections", "monitoring", "announcements", "pings",
           "equity", "incidents", "apps", "cards"} | MAIL_LISTS


def has_time(s: str) -> bool:
    return bool(HAS_TIME.search(re.sub(re.escape(LOCK) + r"[^" + re.escape(END) + r"]*" + re.escape(END), "", s)))


def _day(v) -> str:
    return v[:10] if isinstance(v, str) and _DATE_IN.match(v) else ""


def _dicts(v) -> list:
    return [x for x in v if isinstance(x, dict)] if isinstance(v, list) else []


def _state_day(st: dict) -> str:
    d = st.get("day")
    return _day(d.get("date") if isinstance(d, dict) else d) or _day(st.get("generated_at"))


def _add_days(day: str, n: int) -> str:
    try:
        return (date.fromisoformat(day) + timedelta(days=n)).isoformat()
    except ValueError:
        return ""


def time_counts(agent: str, st: dict) -> dict:
    """How many there are, by whole days as of the state's own day, so a count never moves at the exact time."""
    today = _state_day(st)
    week = _add_days(today, 7)
    if agent == "guardian":
        left = [t for t in _dicts(st.get("tasks")) if t.get("status") != "done"]
        day = st.get("day") if isinstance(st.get("day"), dict) else {}
        ev = _dicts(day.get("events"))
        return {"open": len(left),
                "late": sum(1 for t in left if t.get("status") == "overdue" and t.get("risk") != "stale"),
                "stale": sum(1 for t in left if t.get("risk") == "stale"),
                "due_today": sum(1 for t in left if today and _day(t.get("due")) == today),
                "booked": sum(1 for t in left if t.get("slot")),
                "booked_today": sum(1 for e in ev if e.get("kind") == "block"),
                "meetings_today": sum(1 for e in ev if e.get("kind") == "meeting")}
    if agent == "academic":
        subs = _dicts(st.get("subjects"))
        dues = [_day(a.get("due_at") or a.get("due")) for s in subs for a in _dicts(s.get("assessments"))
                if a.get("done") is not True and a.get("status") not in _ENDED]
        cls = [_day(c.get("at")) for s in subs for c in _classes(s)]
        return {"overdue": sum(1 for d in dues if d and d < today), "due_7d": sum(1 for d in dues if d and today <= d <= week),
                "due_later": sum(1 for d in dues if d and d > week), "undated": sum(1 for d in dues if not d),
                "classes_today": sum(1 for d in cls if d and d == today), "classes_7d": sum(1 for d in cls if d and today <= d <= week)}
    if agent == "placement":
        roles = [r for r in _dicts(st.get("roles")) if r.get("status") != "closed"]
        return {"open": len(roles), "deadlines": sum(1 for r in roles if r.get("deadline")),
                "events": len(_dicts(st.get("events")))}
    if agent == "orchestrator":
        home = st.get("home") if isinstance(st.get("home"), dict) else {}
        tk = home.get("tasks") if isinstance(home.get("tasks"), dict) else {}
        return {"tasks_overdue": len(_dicts(tk.get("overdue"))), "tasks_today": len(_dicts(tk.get("today"))),
                "tasks_next": len(_dicts(tk.get("next"))), "academic_7d": len(_dicts(home.get("academic"))),
                "needs_you": len(_dicts(st.get("needs_you")))}
    return {}


def _classes(sub: dict) -> list:
    return [c for c in _dicts([sub.get("next_class")]) + _dicts(sub.get("later_classes")) if c.get("cancelled") is not True]


# the agent's own block keeps its check times, but nothing about what comes next for him (next_ping holds the time of his
# next reminder); next_check is only the countdown to the agent's next look
_AHEAD = re.compile(r"(next|upcoming|due|deadline|until|slot|start|end)")


def _agent_block(o):
    if isinstance(o, dict):
        return {k: None if k != "next_check" and _AHEAD.match(str(k)) else _agent_block(v) for k, v in o.items()}
    return [_agent_block(v) for v in o] if isinstance(o, list) else o


def _no_times(o, path: tuple = ()):
    if path[:1] == ("agent",):
        return _agent_block(o)
    if not KEEP_UNDER.isdisjoint(path):
        return o
    key = path[-1] if path else ""
    if key == "slot" and isinstance(o, dict):
        return None
    if isinstance(o, dict):
        out = {}
        for k, v in o.items():
            name = str(k)
            out["k%d" % (len(out) + 1) if _DATE_IN.search(name) or TIMEISH.match(name) else k] = _no_times(v, path + (name,))
        return out
    if isinstance(o, list):
        rows = [_no_times(v, path) for v in o]
        return sorted(rows, key=_shuffle_key) if key not in ORDERED and len(_dicts(rows)) == len(rows) else rows
    if o is None or o == "" or key in SYNC_KEYS:
        return o
    if path[:1] == ("day",) and len(path) == 2 or path in (("day",), ("agents", "when")):
        return o                                          # the state's own day and working hours; the agents' check times
    if isinstance(o, bool):
        return None if key in SCHEDULE_FLAGS else o
    if isinstance(o, (int, float)):
        return None if key == "missed" or abs(o) >= 1e9 or LENGTHS.search(key) else o
    if not isinstance(o, str):
        return ""
    if key in REF_KEYS or key == "id" or key.endswith("_id"):
        return public_ref(o, frozenset()) if _DATE_IN.search(o) else o
    if key == "status":
        return "open" if o.lower() == "overdue" else o
    if key in WHEN_KEYS or time_key(key) or path[:1] == ("kpis",) or has_time(o):
        return ""                                         # a masked label goes too: its shape says "Overdue 2 d"
    return o


def _shuffle_key(d: dict) -> tuple:
    return _hash(str(d.get("ref") or d.get("id") or "")), json.dumps(d, sort_keys=True, default=str)


def _empty(o: dict, *keys) -> None:
    for k in keys:
        if k in o:
            o[k] = [] if isinstance(o[k], list) else {} if isinstance(o[k], dict) and k in ("radar", "tomorrow") else None


def hide_times(agent: str, pub: dict, full: dict) -> dict:
    """`pub` (an agent's public copy) without any time of his schedule, plus `how_many` (from `full`, his own state) and
    `times_hidden`."""
    if agent not in TIMED_AGENTS:
        return pub
    counts, today = time_counts(agent, full), _state_day(full)
    ahead = [sum(1 for c in _classes(s) if _day(c.get("at")) and _day(c.get("at")) >= today) for s in _dicts(full.get("subjects"))]
    # items whose place in a list is itself a date ("Today", "Up next", "due in 7 days") go; only their number stays
    pub = {k: v for k, v in pub.items() if k not in ("how_many", "times_hidden")}
    if agent == "guardian":
        _empty(pub, "next_notification", "activity")
        if isinstance(pub.get("day"), dict):
            pub["day"] = {**pub["day"], "events": []}
    elif agent == "academic":
        _empty(pub, "today", "tomorrow", "radar", "due_next", "upcoming", "activity", "mail_changes")
        if "subjects" in pub:
            pub["subjects"] = [{**s, "classes_ahead": n,
                                **({"next_class": None} if "next_class" in s else {}),
                                **({"later_classes": []} if "later_classes" in s else {})}
                               for s, n in zip(_dicts(pub["subjects"]), ahead)]
        if "assignments" in pub:                          # priority P1 and the draft's stage follow the due time
            pub["assignments"] = [{**a, "priority": "", "draft_state": "", "blocks": [], "draft": None} for a in _dicts(pub["assignments"])]
    elif agent == "placement":
        _empty(pub, "activity", "decode_queue")
    elif agent == "orchestrator":
        own = [n for n in _dicts(pub.get("needs_you")) if n.get("agent") in ("equity", "counter")]
        if "needs_you" in pub:
            pub["needs_you"] = own
        if "agents" in pub:
            pub["agents"] = [{**a, "needs_you": []} if "needs_you" in a and a.get("id") not in ("equity", "counter") else a
                             for a in _dicts(pub["agents"])]
        if isinstance(pub.get("home"), dict):
            home = dict(pub["home"])
            if isinstance(home.get("tasks"), dict):
                home["tasks"] = {**home["tasks"], "overdue": [], "today": [], "next": []}
            _empty(home, "academic")
            pub["home"] = home
    out = _no_times(pub)
    out["how_many"] = counts
    out["times_hidden"] = True
    return out


# ---- when mail arrived and when pings went out (design note: "visitors should stop seeing when emails arrived and
# when past reminders were sent"). Runs first, over EVERY agent's public copy, and is safe to run twice: the Worker runs its
# twin (hideSentTimes in src/times.js) on every copy it serves, also one already marked `times_hidden`. By zone:
#   mail  (under mail, pinned, inbox, ...)          any string or number that is or holds a time goes
#   ping  (under pings, last_ping, alerts, ...)     time fields go; from a text only the words that say when it was sent
#   own   (a digest, brief or review of Equity's)   its own at / date go: a ping went out with it
#   check (Guardian's agent block and connections)  when it last looked goes
# A ping about public news has the news' own date in `at` and the sent time in `sent_at`: the news date stays.
_DAYWORD = (rf"(?:today|tonight|yesterday|(?:mon|tue|wed|thu|fri|sat|sun)(?:day|sday|nesday|rsday|urday)?|\d{{4}}-\d{{2}}-\d{{2}}(?:[T ][\d:.]+(?:Z|[+-]\d{{2}}:?\d{{2}})?)?"
            rf"|\d{{1,2}}\s+{_MON3}(?:\s+\d{{4}})?|{_MON3}\s+\d{{1,2}}(?:,?\s+\d{{4}})?)")
_CLOCKWORD = r"(?:\d{1,2}:\d{2}(?::\d{2})?(?:\s?[ap]m)?(?:\s+IST)?|\d{1,2}\s?[ap]m)"
_AGOWORD = (r"(?:(?:\d+|an?|half\s+an|a\s+few)\s*(?:secs?|seconds?|mins?|minutes?|hrs?|hours?|days?|weeks?|[smhdw])\s+ago|just\s+now)")
_WHENWORD = rf"(?:(?:at|on)\s+)?(?:{_AGOWORD}|{_DAYWORD}|{_CLOCKWORD})"
_SENTWORD = (r"(?:\b(?:was|were)\s+)?\b(?:sent|pinged|received|arrived|delivered|notified|alerted|reminded)\b"
             r"(?:\s+(?:you|me|them|to\s+(?:your\s+|my\s+)?phone))?:?\s+")
AGO = re.compile(rf"\b{_AGOWORD}\b", re.I)
SENT_WORDS = re.compile(rf"{_SENTWORD}(?:{_WHENWORD}[\s,]+)*(?:at\s+)?(?:{_AGOWORD}|{_CLOCKWORD})\b"                  # sent [today] at 09:14
                        rf"|(?:(?<=^)|(?<=[·(,|])|(?<=[·(,|]\s)){_SENTWORD}{_WHENWORD}(?=\s*(?:$|[·),|.:]))"       # "· sent on 21 Dec"
                        r"|,\s*\d{1,2}:\d{2}\s*IST(?=\))", re.I)                                               # "(delayed, 14:05 IST)"
_ONLY_WHEN = re.compile(rf"\s*{_WHENWORD}(?:[\s,]+{_WHENWORD})*\s*", re.I)
_TIME_TAIL = re.compile(rf"\s+(?:at|since|on)\s+(?:{_DAYWORD}[\s,]+)?(?:{_CLOCKWORD}|{_DAYWORD})\s*$", re.I)


def _whole_mask(s: str) -> bool:
    return locked(s) and s.find(END) == len(s) - 1


def cut_sent(s: str) -> str:
    """A ping's text without the words that say when it was sent. Dates of the news itself stay."""
    if not s or _whole_mask(s):
        return s
    out = SENT_WORDS.sub("", s)
    parts = out.split(" · ")
    kept = [p for p in parts if not _ONLY_WHEN.fullmatch(p)]
    if out == s and len(kept) == len(parts):
        return s
    out = re.sub(r"\s*\(\s*\)", "", " · ".join(kept))
    out = re.sub(r"\s*·\s*(?=·|$)", "", re.sub(r" {2,}", " ", out))
    return re.sub(r"^[\s·:,|]+|[\s·:,|(]+$", "", out)


def cut_checks(s: str) -> str:
    """A status line without the part that says when something was last read ("Signed in · read 11:08" -> "Signed in")."""
    timed = lambda p: has_time(p) or bool(AGO.search(p))      # noqa: E731
    if not s or _whole_mask(s) or not timed(s):
        return s
    parts = [_TIME_TAIL.sub("", p) for p in s.split(" · ")]
    return " · ".join(p for p in parts if not timed(p))


_SENT_KEY = re.compile(r"^(received|arrived|sent|delivered|pinged|alerted|notified|reminded)(_(at|on|ts|time|date|day))?$"
                       r"|^last_(e?mail|ping|alert|reminder|digest|brief)(_(at|on|ts|time|date))?$|^next_brief_at$|^digest_time$|^report_time$")
_MAIL_ZONE = re.compile(r"(^|_)(e?mails?|inbox|pinned)(_|$)")
_PING_ZONE = re.compile(r"(^|_)(pings?|pinged|reminders?|nudges?|notifications?|alerts?)(_|$)")
_OWN_ZONE = re.compile(r"(^|_)(digests?|briefs?|reviews?)(_|$)")
_ANY_ZONE = re.compile("|".join(z.pattern for z in (_MAIL_ZONE, _PING_ZONE, _OWN_ZONE)))
_ZONE_WHEN = re.compile(r"^(at|ts|t|time|date|day|when|since|until)$|_(at|date|ts|time)$")
_CHECK_KEY = re.compile(r"^last_|^next_check$|checked|(_at|_ts|_time)$")
_MAIL_READERS = {"guardian", "placement", "outlook", "mail", "email"}        # an item with this id says when his mail was last looked at


def _sent_leaf(o, key: str, zone: str):
    if o is None or isinstance(o, bool) or o == "":
        return o
    timed_key = bool(_SENT_KEY.search(key)) or bool(_ANY_ZONE.search(key)) and (isinstance(o, (int, float)) and abs(o) >= 1e9
                                                                               or isinstance(o, str) and bool(TIMEISH.match(o)))
    if isinstance(o, (int, float)):
        gone = (zone or timed_key) and abs(o) >= 1e9 or zone in ("mail", "ping") and (key == "age" or LENGTHS.search(key))
        return None if gone else o
    if not isinstance(o, str) or key in REF_KEYS or key == "id" or key.endswith("_id"):
        return o
    if timed_key:
        return ""
    if zone == "check":
        return "" if _CHECK_KEY.search(key) else cut_checks(o)
    if not zone or _whole_mask(o):
        return o
    if _ZONE_WHEN.search(key) or TIMEISH.match(o):
        return ""
    if zone == "mail":
        return "" if has_time(o) or AGO.search(o) else o
    return cut_sent(o)


def _news_ping(p: dict) -> str:
    """The date the news came out, or "": `at` is that date only when the ping has its own `sent_at` (a cleaned copy keeps
    an empty one); a price-move ping and an older kind have only the moment they were sent."""
    at, sent = p.get("at"), p.get("sent_at")
    return at if isinstance(at, str) and isinstance(sent, str) and sent != at and not p.get("move") else ""


def _sent(o, key: str, zone: str, agent: str):
    if isinstance(o, list):
        rows = [_sent(v, key, zone, agent) for v in o]
        return [v for v in rows if v != ""] if zone == "check" else rows
    if not isinstance(o, dict):
        return _sent_leaf(o, key, zone)
    if key == "day_alerts":
        return {}                                          # {day: {stock: [headlines sent that day]}}
    reader = str(o.get("id") or "") in _MAIL_READERS
    out, n = {}, 0
    for k, v in o.items():
        name = str(k)
        n += 1
        if isinstance(v, (dict, list)):
            sub = ("mail" if _MAIL_ZONE.search(name) else "ping" if _PING_ZONE.search(name) or agent == "equity" and name == "held"
                   else "own" if _OWN_ZONE.search(name) else "check" if agent in ("guardian", "placement") and not key and name in ("agent", "connections")
                   else "" if zone == "own" else zone)     # only the digest's own date: its sources keep theirs
        else:
            sub = "check" if reader and not zone else zone
        if agent == "equity" and name == "since" and not zone and _day(v):
            v = _day(v)                                    # a price signal's day; its ping went out within minutes
        out["k%d" % n if zone in ("mail", "ping") and (_DATE_IN.search(name) or TIMEISH.match(name)) else k] = _sent(v, name, sub, agent)
    if agent == "equity" and zone == "ping" and key == "pings" and "at" in o:
        out["at"] = _news_ping(o)
        out["sent_at"] = ""
    return out


def _pinned_once(pub: dict) -> dict:
    """A pinned mail that is in the mail list too is listed once: the page told it by the arrival time, which goes."""
    mail, pinned = [dict(m) for m in _dicts(pub.get("mail"))], []
    for p in _dicts(pub.get("pinned")):
        same = next((m for m in mail if p.get("received") and m.get("received") == p["received"]), None)
        if same:
            same["pinned"] = True
        else:
            pinned.append(p)
    return {**pub, "mail": mail, "pinned": pinned}


def hide_sent_times(agent: str, pub):
    """`pub` (any agent's public copy) without the moment a mail arrived, a ping went out or Guardian last looked."""
    if not isinstance(pub, dict):
        return pub
    if agent == "guardian" and isinstance(pub.get("mail"), list) and isinstance(pub.get("pinned"), list):
        pub = _pinned_once(pub)
    out = _sent(pub, "", "", agent)
    if agent == "guardian":
        for k in ("generated_at", "published_at"):
            if k in out:
                out[k] = ""
        if isinstance(out.get("day"), dict) and "now" in out["day"]:
            out["day"]["now"] = ""
    elif agent == "orchestrator":
        home, health = (out.get(k) if isinstance(out.get(k), dict) else {} for k in ("home", "health"))
        for e in _dicts(home.get("equity")):
            if "ts" in e:
                e["ts"] = ""                               # a price-move ping's sent time, a headline's or a price's: never said which
        for i in _dicts(health.get("incidents")):
            if "since" in i:
                i["since"] = ""                            # his alert went out then
    return out


RULES = {"orchestrator": _orchestrator, "guardian": _guardian, "placement": _placement,
         "academic": _academic, "equity": _equity}


# What a visitor's copy of one stock may hold (22 Dec 2026). A masked block on one stock told visitors that he owns it, and so
# did a chip, a review or a signal turned by his own target. Broker actions (`research`) are read only for a stock with a thesis
# on file, so they and their count go too; `research_read` is made for every stock he follows and stays. So nothing that rests on his holding, his thesis or his taps is
# there at all: the copy of a stock he owns is the copy of one he does not. Deny by default: a new field is left out until it is
# listed here. Twins in src/times.js: STOCK_PUBLIC, hideHoldings.
STOCK_PUBLIC = ("symbol", "yahoo", "name", "sector", "currency", "ref", "last", "last_date", "chg_pct", "chg_7d_pct", "chg_1m_pct", "now",
                "range52", "history", "history_1m", "news", "research_read", "pending", "card")
EQ_HIS_TAPS = ("held", "added")                           # what he snoozed, added or changed
_THESIS = re.compile(r"\bchanges the thesis\b", re.I)     # a ping's own words (equity/core.py)
_HIS_WORDS = re.compile(r"\b(?:thesis|theses)\b", re.I)


def _no_thesis(v):
    """A public text without a sentence about his thesis; a ping's fixed words become plain ones."""
    if not isinstance(v, str) or not _HIS_WORDS.search(v):
        return v
    v = _THESIS.sub("big news", v)
    return " ".join(x for x in re.split(r"(?<=[.!?])\s+", v) if not _HIS_WORDS.search(x))


def _news_rows(rows):
    """News or pings without the ones that quote his figures (a masked headline beside its public link would give them away)."""
    return [{k: _no_thesis(v) if k in ("title", "why", "summary", "headline") else v for k, v in n.items() if k != "thesis_break"} if isinstance(n, dict) else n
            for n in rows if not (isinstance(n, dict) and position_text(str(n.get("title") or "")))]


def _public_stock(s):
    if not isinstance(s, dict):
        return s
    s = {k: s[k] for k in s if k in STOCK_PUBLIC}
    if "card" in s:                                       # the word of the facts alone, never the one his own reasons turned
        c = s["card"] if isinstance(s["card"], dict) else {}
        k = c.get("case") if isinstance(c.get("case"), dict) and c["case"].get("signal") else None
        s["card"] = {"signal": k["signal"], "meaning": k.get("why") or "", "if_out": k.get("if_out") or "", "if_own": k.get("if_own") or "", "what": c.get("what") or "", "case": k} if k else None
    if isinstance(s.get("news"), list):
        s["news"] = _news_rows(s["news"])
    if isinstance(s.get("now"), dict) and isinstance(s["now"].get("highlights"), list):
        s["now"] = {**s["now"], "highlights": [x for x in map(_no_thesis, s["now"]["highlights"]) if x and not position_text(str(x))]}
    return s


def hide_holdings(st: dict) -> dict:
    """Equity's state without anything that tells visitors which stocks he owns (22 Dec 2026).
    Twin: hideHoldings in src/times.js (the site cleans what an older publisher sends)."""
    st = {k: v for k, v in st.items() if k not in EQ_HIS_TAPS}
    if isinstance(st.get("pings"), list):
        st["pings"] = _news_rows(st["pings"])
    if not isinstance(st.get("markets"), dict):
        return st
    out = {}
    for key, m in st["markets"].items():
        if isinstance(m, dict):
            m = {**m}
            if isinstance(m.get("stocks"), list):
                m["stocks"] = [_public_stock(s) for s in m["stocks"]]
            if isinstance(m.get("brief"), dict):          # its reviews are the ones he asked for
                m["brief"] = {k: v for k, v in m["brief"].items() if k != "reviews"}
        out[key] = m
    return {**st, "markets": out}


def public_state(agent: str, st):
    """The public copy of one agent's state. Unknown agents are denied by default (_unknown). Refs whose
    rest can carry words are hashed, and data used as a key name is replaced (Equity keeps its tickers)."""
    if not isinstance(st, dict):
        return st
    apps = public_apps(st.get("apps_today"))             # whichever state carries it: rebuilt, never walked
    if "apps_today" in st:
        st = {k: v for k, v in st.items() if k != "apps_today"}
    fn = RULES.get(agent)
    if agent == "equity":
        note_positions(st)                               # his numbers stay known to the masks of text that quotes them
        st = hide_holdings(st)
    out = hide_times(agent, hide_sent_times(agent, fn(st)), st) if fn else hide_sent_times(agent, _unknown(st))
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
              "priority", "group", "unsent"}
# whether his phone got a ping is his: the words go, the raw reason of an older line too
PHONE_NOTE = re.compile(r"(\s*\u00b7\s*|^)(?:Phone push failed: [^\u00b7]*|It did not reach your phone\.)")
EQUITY_NEWS_KINDS = {"ping", "digest", "alert", "ack"}


def hide_event_times(e: dict) -> dict:
    """"Hide the times": no booked slot, no moment and no day on any event of any agent (`untimed`); a headline keeps the
    dates of the news itself. The Worker puts finished items last and says which pings he dealt with (`handled`), since
    that was read off the times. Twin: hideEventTimes in src/times.js."""
    if e.get("span"):
        e["span"] = None
    his = e.get("agent") in TIMED_AGENTS - {"orchestrator"}
    for k, v in e.items():
        if not isinstance(v, str) or k in REF_KEYS or k == "id":
            continue
        if k in WHEN_KEYS or time_key(k) or _SENT_KEY.search(k) or TIMEISH.match(v):
            e[k] = ""
        elif k == "outcome":
            e[k] = "handled" if has_time(v) or AGO.search(v) else v
        elif not _whole_mask(v):
            e[k] = "" if his and (has_time(v) or AGO.search(v)) else cut_sent(v)
    e["ts"] = ""
    e["untimed"] = True
    return e


def public_event(e: dict) -> dict:
    """Public copy of a ledger event: id, agent, kind, channels, outcome, ref... stay; title and
    detail are masked, except Equity news / brief lines (market headlines), unless they need a decision
    about his position or quote his position."""
    eq_news = e.get("agent") == "equity" and e.get("kind") in EQUITY_NEWS_KINDS and not e.get("needs_decision")
    out = {}
    for k, v in e.items():
        if k in ("origin", "pub"):
            continue
        if k == "detail" and isinstance(v, str):
            v = PHONE_NOTE.sub("", v)
        if k in REF_KEYS:
            out[k] = public_ref(v, OPEN_REFS if e.get("agent") in KNOWN_AGENTS else frozenset())
        elif k in EVENT_KEEP:
            out[k] = v
        elif k == "detail" and str(e.get("ref") or "").startswith("asset:"):
            out[k] = mask(v)                      # an asset's ping carries a line of its case (research text)
        elif k in ("title", "detail") and eq_news:
            out[k] = _headline(v)
        else:
            out[k] = mask(v)
    if e.get("agent") == "equity" and e.get("kind") in ("ack", "note"):      # "bought", "sold", "review requested": his taps
        out["outcome"], out["detail"] = "handled" if e.get("outcome") else e.get("outcome"), ""
    out["group"] = group_of(e)                    # from the full title: visitors still see the ping type
    return hide_event_times(out)
