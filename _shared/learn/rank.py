"""Learn from what the owner ignores: rank (and mark for quiet delivery) items by how he treated
earlier items like them. No AI call, nothing sent anywhere, nothing written: it only reads the ledger.

ON by default since 2026-12-04 (owner's yes of 3 Dec 01:10: "you can reorder them"). It is turned off
only by `Orchestrator/config.toml` with

    [learn]
    rank = false

(a broken config file also turns it off). It was off by default in the 3 Dec proposal.

How an earlier ping ended (read from the ledger, see `outcome`):
    acted      a later line with the ping's ref that he made and that is not a refusal: an ack
               (done, snoozed, opened, read, booked, applied...), a "done" line, a replan "by you"
    dismissed  an ack that says no: dismissed, skipped, not important, not interested, hidden,
               muted, sender ignored, won't book
    lapsed     a ping with a ref, more than 24 h old, with no line from him at all
    unknown    everything else (no ref, under 24 h old, missed while the PC was off, stock news he
               only reads): never counted

"Like this" means one of these keys (`keys`): the same item, the same group (only when the ping
line carries the optional `group` field), the same topic (company, course, stock, sending
organisation), the same kind at the same time of day, the same kind, the same source, the same
agent. Each key keeps its own history. The estimate starts at his overall rate and is corrected
key by key from the broadest to the most exact, each key pulling it by as much as its history is
long (`score`). Older outcomes count less (half as much every 28 days), so
a changed habit is picked up. A lapse counts 0.6 of a dismissal: he may not have seen the ping.

THE FLOOR. `must_see` items (a deadline within 48 h or overdue, a warning, urgent / needs a
decision, a Guardian P1, a money or safety word, a system alert) are never moved and never marked
quiet. `rank` keeps every must-see item in exactly the slot it has today and only reorders the
other items among the remaining slots. Nothing is ever removed from a list.

Every moved item carries one plain line, e.g. "Shown lower because you ignored the last 6 like
this (placement new role)."
"""
from __future__ import annotations

import re
import tomllib
from datetime import datetime, timedelta
from pathlib import Path

from . import stats as S

CONFIG = S.ROOT / "Orchestrator" / "config.toml"
HALF_LIFE_DAYS = 28.0
LAPSE_WEIGHT = 0.6          # a lapse is weaker evidence than a dismissal
MIN_N = 6                   # a key needs this many settled outcomes before it counts
PRIOR = 3.0                 # pulls a thin history toward his overall rate
MOVE = 0.12                 # below / above his overall rate by this much = "lower" / "higher"
QUIET_DELTA = 0.25          # quiet delivery needs this much below his overall rate...
QUIET_RUN = 5               # ...and the last N like it all ignored
RECENT = 8                  # the explanation line counts the last N outcomes
MUST_SEE_HOURS = 48
NAME_FIRST = ("kind", "topic", "group", "item", "time", "source", "agent")
ORDER = ("agent", "source", "kind", "time", "topic", "group", "item")     # broad first, exact last

DISMISSED = {"dismissed", "skipped", "not important", "not interested", "hidden", "muted", "sender ignored",
             "won't book", "course muted", "stock muted"}
NEUTRAL = {"noted", "unmuted", "unhidden", "expired"}      # says nothing about the ping

_MONEY = re.compile(r"\b(fees?|pay|payment|paid|invoice|refund|bank|rent|bill|tax|salary|stipend|loan|emi|"
                    r"insurance|rs\.?|inr|rupees?)\b|₹", re.I)
_SAFETY = re.compile(r"\b(passwords?|security|otp|sign[- ]?in|log[- ]?in|verify|verification|fraud|suspicious|"
                     r"blocked|breach|medical|hospital|emergency|urgent|police|legal|visa|passport|exam|"
                     r"interview|offer)\b", re.I)
_DEADLINE = re.compile(r"\b(deadline|closes within|closing|due within|due today|overdue|last date|last day|"
                       r"expir(es|ing|y))\b", re.I)
_LEAD = re.compile(r"^(closes within|due within|due|new role|new|reminder|changed|update)[^:·]{0,24}:\s*", re.I)
_MAIL = re.compile(r"^important email from (.+)$", re.I)
BANDS = ((5, "morning"), (12, "afternoon"), (17, "evening"), (22, "night"))


def enabled(path: Path | None = None) -> bool:
    """On unless `rank = false` under [learn] (owner's yes, 3 Dec 2026; default on since 4 Dec). No file = on;
    a file that cannot be read or parsed = off (the safe side: today's fixed order)."""
    p = Path(path or CONFIG)
    if not p.exists():
        return True
    try:
        cfg = tomllib.loads(p.read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError):
        return False
    return (cfg.get("learn") or {}).get("rank") is not False


# ------------------------------------------------------------------ how an earlier ping ended
def _word(outcome: str) -> str | None:
    o = (outcome or "").strip().lower()
    if not o or o in NEUTRAL:
        return None
    return "dismissed" if o in DISMISSED else "acted"


def outcome(ping: dict, by_ref: dict[str, list[dict]], now: datetime) -> tuple[str | None, datetime | None]:
    """("acted" | "dismissed" | "lapsed" | None, the time it became known). Only lines up to `now` count."""
    t0 = S.parse(ping["ts"])
    if "missed" in (ping.get("channels") or []):
        return None, None
    own = _word(ping.get("outcome"))
    if own:
        return own, S.parse(ping.get("handled_at")) or t0
    ref = ping.get("ref")
    if not ref:
        return None, None
    said_no = None
    for x in by_ref.get(ref, []):
        tx = S.parse(x["ts"])
        if not (t0 < tx <= now):
            continue
        if x.get("kind") == "ack":
            w = _word(x.get("outcome"))
            if w == "acted":
                return "acted", tx
            if w == "dismissed" and said_no is None:
                said_no = tx
        elif S._owner_handles(x):                      # a "done" line, or a replan he made
            return "acted", tx
    if said_no:
        return "dismissed", said_no
    if ping.get("agent") == "equity" and not ping.get("needs_decision"):
        return None, None                              # design note: stock news is read, not acted on
    known = t0 + timedelta(hours=S.OPEN_AFTER_H)
    return ("lapsed", known) if known <= now else (None, None)


# ------------------------------------------------------------------ what "like this" means
def band(ts: datetime) -> str:
    h, name = ts.hour, "night"
    for start, label in BANDS:
        if h >= start:
            name = label
    return name


def topic(e: dict) -> str:
    """The company, course, stock or sending organisation an item is about ("" when the title names none)."""
    a, t = e.get("agent") or "", (e.get("title") or "").strip()
    if a == "equity":
        return S.symbol(e)
    m = _MAIL.match(t)
    if m:
        return m.group(1).strip().lower()
    if a == "guardian":
        return ""                                      # a task title is the task itself, not a topic
    t = _LEAD.sub("", t)
    return t.split(" · ", 1)[0].strip().lower() if " · " in t else ""


def keys(e: dict, ts: datetime | None = None) -> list[tuple[str, str]]:
    """[(level, key)], most specific first. An item without a time (a homepage row) gets no time key."""
    a = e.get("agent") or "?"
    ref = e.get("ref") or ""
    fam, _, rid = ref.partition(":")
    out = []
    if len(rid) >= 6:                                  # role:<id> and role-deadline:<id> are one item
        out.append(("item", f"{a}|{rid.rsplit(':', 1)[-1] if a != 'equity' else rid}"))
    elif rid:
        out.append(("item", f"{a}|{ref}"))
    if e.get("group"):
        out.append(("group", f"{a}|{str(e['group']).lower()}"))
    tp = topic(e)
    if tp:
        out.append(("topic", f"{a}|{tp}"))
    if e.get("kind") or e.get("category"):
        cat = S.category(e)
        if ts:
            out.append(("time", f"{cat}|{band(ts)}"))
        out.append(("kind", cat))
    if fam and rid:
        out.append(("source", f"{a}|{fam}"))
    out.append(("agent", a))
    return out


def _label(level: str, key: str) -> str:
    tail = key.split("|", 1)[-1]
    if level == "item":
        return "this same item"
    if level == "group":
        return f"group {tail}"
    if level == "topic":
        return f"about {tail.upper() if tail.isupper() or len(tail) <= 5 else tail.title()}"
    if level == "time":
        cat, b = key.split("|", 1)
        return f"{cat} in the {b}" if b != "night" else f"{cat} at night"
    if level == "source":
        return f"{key.split('|', 1)[0]} {tail} items"
    if level == "agent":
        return f"from the {key.title()} agent"
    return key


# ------------------------------------------------------------------ the history
_EVENTS_CACHE: dict = {}


def cached_events(path: Path | None = None) -> list[dict]:
    """S.load_events, read again only when the ledger's size or modification time changed (4 Dec: the homepage
    asks for /api/overview often and the whole ledger was parsed on every request). A fresh list each call."""
    p = Path(path or S.EVENTS)
    reader = S.load_events
    try:
        st = p.stat()
        sig = (str(p), st.st_size, st.st_mtime_ns)
    except OSError:
        return reader(p)
    # The reader itself is kept and compared with "is", never by id(): a replaced reader (tests patch it) that was
    # freed could leave its id to the next one and hand back its old rows (13 Dec, J217 on the PC).
    if _EVENTS_CACHE.get("sig") != sig or _EVENTS_CACHE.get("reader") is not reader:
        _EVENTS_CACHE["evs"] = reader(p)
        _EVENTS_CACHE["sig"] = sig
        _EVENTS_CACHE["reader"] = reader
    return list(_EVENTS_CACHE["evs"])


def build(evs: list[dict] | None = None, now: datetime | None = None) -> dict:
    """{"p0": his overall act rate, "n": outcomes counted, "keys": {(level, key): [(ts, outcome), ...]}}
    from every ping whose outcome was known by `now`."""
    now = now or datetime.now(S.TZ)
    evs = cached_events() if evs is None else evs
    by_ref: dict[str, list[dict]] = {}
    for x in evs:
        if x.get("ref"):
            by_ref.setdefault(x["ref"], []).append(x)
    hist: dict[tuple[str, str], list] = {}
    n = 0
    wa = wt = 0.0
    for e in evs:
        if not S.is_ping(e):
            continue
        ts = S.parse(e["ts"])
        if ts > now:
            continue
        o, known = outcome(e, by_ref, now)
        if not o or (known and known > now):
            continue
        n += 1
        w = _w(ts, o, now)
        wt += w
        wa += w if o == "acted" else 0.0
        for k in keys(e, ts):
            hist.setdefault(k, []).append((ts, o))
    for v in hist.values():
        v.sort(key=lambda x: x[0])
    return {"p0": (wa / wt) if wt else 0.5, "n": n, "keys": hist, "now": now}


def _w(ts: datetime, o: str, now: datetime) -> float:
    age = max(0.0, (now - ts).total_seconds() / 86400)
    return (LAPSE_WEIGHT if o == "lapsed" else 1.0) * 0.5 ** (age / HALF_LIFE_DAYS)


def _key_stat(model: dict, k: tuple[str, str]) -> dict | None:
    h = model["keys"].get(k)
    if not h or len(h) < MIN_N:
        return None
    now, p0 = model["now"], model["p0"]
    wa = wt = 0.0
    for ts, o in h:
        w = _w(ts, o, now)
        wt += w
        wa += w if o == "acted" else 0.0
    last = h[-RECENT:]
    run = 0
    for _, o in reversed(h):
        if o == "acted":
            break
        run += 1
    return {"level": k[0], "key": k[1], "n": len(h), "wa": wa, "wt": wt, "rate": (wa + PRIOR * p0) / (wt + PRIOR),
            "run": run,
            "recent": len(last), "recent_acted": sum(1 for _, o in last if o == "acted")}


# ------------------------------------------------------------------ the floor
def _when(v) -> datetime | None:
    if not v:
        return None
    s = str(v)
    return S.parse(s if "T" in s else s + "T23:59:00")


def must_see(e: dict, now: datetime | None = None) -> str:
    """Why this item may never be lowered or made quiet ("" = it may). Deadlines, money, safety."""
    now = now or datetime.now(S.TZ)
    text = f"{e.get('title') or ''} {e.get('detail') or ''} {e.get('why') or ''}"
    if e.get("agent") == "orchestrator":
        return "system alert"
    if e.get("level") in ("warn", "bad"):
        return "warning"
    if e.get("priority") == "high" or e.get("needs_decision"):
        return "urgent"
    if e.get("agent") == "guardian" and e.get("priority") == "P1":
        return "top priority"
    for f in ("due", "deadline"):
        d = _when(e.get(f))
        if d and d <= now + timedelta(hours=MUST_SEE_HOURS):
            return "deadline"
    if _DEADLINE.search(text) or ((e.get("kind") or e.get("category")) and S.category(e).endswith("deadline")):
        return "deadline"
    if _MONEY.search(text):
        return "money"
    if _SAFETY.search(text):
        return "safety"
    return ""


# ------------------------------------------------------------------ score, explain, rank
def score(e: dict, model: dict, now: datetime | None = None) -> dict:
    """{"score", "delta" (against his overall rate), "move": "lower" | "higher" | "", "note", "quiet",
    "must_see", "evidence"} for one item. With no history like it: score = his overall rate, move ""."""
    now = now or model["now"]
    ts = S.parse(e.get("ts")) if e.get("ts") else None
    sts = [s for s in (_key_stat(model, k) for k in keys(e, ts)) if s]
    p0 = sc = model["p0"]
    for s in sorted(sts, key=lambda s: ORDER.index(s["level"])):
        nxt = (s["wa"] + PRIOR * sc) / (s["wt"] + PRIOR)         # this key corrects the estimate so far
        s["step"], sc = nxt - sc, nxt
    delta = sc - p0
    floor = must_see(e, now)
    move = "lower" if delta <= -MOVE else "higher" if delta >= MOVE else ""
    best = None
    if move:
        sign = -1 if move == "lower" else 1
        # the line names the key whose own history says it most strongly; on a tie the plainest one (the kind)
        cands = [s for s in sts if sign * (s["rate"] - p0) > 0]
        best = max(cands, key=lambda s: (round(abs(s["rate"] - p0), 2), -NAME_FIRST.index(s["level"])), default=None)
    note, quiet = "", False
    if best:
        lab = _label(best["level"], best["key"])
        if move == "lower":
            ignored = best["recent"] - best["recent_acted"]
            how = f"you ignored the last {best['run']} like this" if best["run"] >= 3 else \
                f"you ignored {ignored} of the last {best['recent']} like this"
            if floor:
                note = f"Kept in place ({floor}): {how} ({lab}), but this kind is never lowered."
                move = ""
            else:
                note = f"Shown lower because {how} ({lab})."
                quiet = delta <= -QUIET_DELTA and best["run"] >= QUIET_RUN
        else:
            note = f"Shown higher because you acted on {best['recent_acted']} of the last {best['recent']} like this ({lab})."
            if floor:
                note, move = "", ""                    # a must-see item stays in its slot either way
    else:
        move = ""
    return {"score": round(sc, 3), "delta": round(delta, 3), "move": move, "note": note, "quiet": quiet,
            "must_see": floor, "evidence": best["n"] if best else 0}


def rank(items: list[dict], model: dict, now: datetime | None = None, floor: bool = True) -> list[dict]:
    """The same items in the learned order, each with a `learned` field. Must-see items keep exactly
    the slot they have in `items`; the others are sorted by score (ties keep today's order) into the
    remaining slots. `floor=False` exists only so the measurement can show what the floor prevents."""
    now = now or model["now"]
    out = [dict(x, learned=score(x, model, now)) for x in items]
    fixed = [i for i, x in enumerate(out) if x["learned"]["must_see"]] if floor else []
    free = [i for i in range(len(out)) if i not in set(fixed)]
    # an item with no clear history like it sorts at his overall rate, so it keeps today's relative order
    eff = {i: out[i]["learned"]["score"] if abs(out[i]["learned"]["delta"]) >= MOVE else model["p0"] for i in free}
    order = sorted(free, key=lambda i: (-eff[i], i))
    place = {i: i for i in fixed}
    place.update({i: slot for slot, i in zip(free, order)})
    res: list = [None] * len(out)
    for i, slot in place.items():
        x = out[i]
        ln = x["learned"]
        ln["was"], ln["now"] = i + 1, slot + 1
        if slot == i or (slot > i) != (ln["move"] == "lower"):
            if ln["move"]:                             # the place did not change the way the note says
                ln["note"] = ""
            ln["move"] = ""
        res[slot] = x
    return res


def explain(evs: list[dict] | None = None, now: datetime | None = None, top: int = 12) -> str:
    """Read-only: what the history says today, in plain lines (`python -m learn rank`)."""
    now = now or datetime.now(S.TZ)
    m = build(evs, now)
    lines = [f"Learned ranking is {'ON' if enabled() else 'OFF'} (Orchestrator/config.toml, [learn] rank).",
             f"{m['n']} past pings with a known outcome; he acted on {round(m['p0'] * 100)}% of them overall.", ""]
    sts = [s for s in (_key_stat(m, k) for k in m["keys"]) if s and s["level"] in ("kind", "topic", "time", "group")]
    low = sorted((s for s in sts if s["rate"] - m["p0"] <= -MOVE), key=lambda s: s["rate"])[:top]
    high = sorted((s for s in sts if s["rate"] - m["p0"] >= MOVE), key=lambda s: -s["rate"])[:top]
    for title, rows in (("Would be shown lower", low), ("Would be shown higher", high)):
        lines.append(f"{title}:" if rows else f"{title}: nothing yet.")
        for s in rows:
            lines.append(f"  {_label(s['level'], s['key'])}: acted on {s['recent_acted']} of the last {s['recent']}"
                         f" ({s['n']} in all)" + (f", last {s['run']} ignored" if s["run"] >= 3 else ""))
    lines += ["", "Deadlines, money, safety, urgent and system items are never lowered or made quiet."]
    return "\n".join(lines)
