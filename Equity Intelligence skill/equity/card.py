"""The short card (design note, messages 308 and 329 to 332): a plain signal, how strong the case is out of 100, why
in one sentence, where the price may go, what speaks for and against it, and what changed.

The word follows the number's band (case.BANDS), so the two never disagree; gold, silver, banks and utilities have no number.

One shape for every asset and every stock, so the page reads the same everywhere:
{signal, meaning, case, what, thesis, as_of, outlook, points[<=3], for[<=2], against[<=2], risk, watch[<=2], changed}.

The signal and the strength come from case.py: a weighted score of checks, worked out by code from facts on record; no model
does. A price rule (moving average, distance from a high) or a broker's target never makes a signal. This file adds what
only he knows, on top of that signal and only ever towards more care: his own target reached, fresh bad news, a reason that
no longer stands. Everything longer stays behind the page's one "Full research" fold."""
from __future__ import annotations

import logging
import re
from datetime import date, datetime

from . import case as cases

log = logging.getLogger("equity.card")

SIGNALS = {
    "Buy slowly": "Worth buying, but in small equal amounts over a few months, not all at once. A single company: small, and in three parts.",
    "Watch": "An excellent company, but not yet.",
    "Hold": "Keep what you have. There is no strong reason to buy more or to sell.",
    "Reduce": "Bring it down to a small part of your money. The reasons against now weigh more.",
    "Sell": "The reason to own it no longer stands.",
    "Small share only": "It earns nothing by itself, so a small part of your money at most.",
    "Not scored": "These checks do not fit it, so there is no score.",
    "No signal yet": "There are not enough facts on record to say."}
SMALL_PART = 5                         # percent: the same limit a new single share gets here, and the line US law draws for a spread-out fund (75-5-10 rule)
# the two lines on every card: (if he doesn't own it, if he does). Both always show, so nothing here says what he owns. One
# small fixed set, the same words for the same case on every card (round 6); gold and silver have their own (case.SMALL)
DONT, KEEP = "Don't buy now.", "Keep it. Don't add now."
WHY_KEEP = ("We don't sell for a high price alone: selling costs tax, and a dear share can stay dear for years. "
            "If the business itself weakens, this word changes.")      # the same line on every dear company's card that says keep (round 8)
# why a rising price leaves the word alone, where the word never looks at the price's direction
SAME_WORD = {"gold": "A rising price would not change the word: gold earns nothing, so its price rests only on what the next buyer pays.",
             "silver": "A rising price would not change the word: silver earns nothing, so its price rests only on what the next buyer pays.",
             "reit": "A rising price would not change the word: it rests on the payout, the debt and the tenants, and a higher price makes the payout smaller against it."}
LINES = {"Buy slowly": ("Buy, a little at a time.", "Keep it. You can add a little at a time."),
         "Watch": (DONT, KEEP),
         "Hold": (DONT, KEEP),
         "Reduce": (DONT, f"Cut it to a small part of your money, at most {SMALL_PART}%."),
         "Sell": (DONT, "Sell it."),
         "Not scored": ("This page has no view on it.", "This page has no view on it."),
         "No signal yet": ("Don't buy now. Facts are missing.", "Nothing to do until the facts are in.")}
# nobody can buy an index itself, so its box says how (message D, 22 Dec 2026); no single fund house is named
FUND_LINES = {"index": ("Buy through a low-cost index fund, a little each month.", "Keep it. You can add a little each month, through an index fund."),
              "momentum": ("Buy a fund that follows it, a little each month.", "Keep it. You can add a little each month.")}
RANGE = {"Sell": (0, 19), "Reduce": (20, 44), "Hold": (45, 84), "Watch": (45, 84), "Buy slowly": (85, 100)}   # case.BANDS, both ends
POINTS, WATCH, KEEP_CHANGES = 3, 2, 6  # fixed counts: when something new comes in, the oldest leaves
POINT_DAYS = 60                        # how long a stock's key point may stay on the card
HOLD_CLOSES = 10                       # a word that only the price would change waits for this many closes in a row
PRICE_CHECKS = {"worth", "falling", "yield", "price"}      # the checks a price alone can move
NO_WORD = ("No signal yet", "Not scored", "Small share only")


def why_moved(c: dict, old: dict) -> str:
    """The real reason for a new word that figures or an event brought: what is new since the last day the old word stood."""
    new = [x["name"] for x in c["failed"] if x.get("id") in cases.BLOCKERS and x.get("id") not in (old.get("fails") or [])]
    if c["grey"] or new:
        return f"New: {c['tag'].lower() if c['grey'] else cases.listed([n[:1].lower() + n[1:] for n in new[:2]])}."
    was = old.get("marks") or {}
    parts = [f"{p['name']} is now \"{p['say']}\"" for p in c["parts"] if p["id"] not in PRICE_CHECKS and p["id"] in was and was[p["id"]] != p["marks"]]
    if not parts and (c["stale"] or c["unknown"]):
        return "Some of its figures are too old or missing now."
    return f"New figures moved a check. {'. '.join(parts[:2])}." if parts else "New figures came in."


def buy_line(word, price, t: datetime) -> float | None:
    """The highest price under today's at which the word of today's facts is still a buy, rounded down; None when no lower price
    makes it one, so when it is not the price that stands in the way."""
    hi = price
    for k in range(99, 39, -1) if price else ():
        if word(price * k / 100, t) == "Buy slowly":
            lo = price * k / 100
            while hi - lo > price / 1e5:
                m = (lo + hi) / 2
                lo, hi = (m, hi) if word(m, t) == "Buy slowly" else (lo, m)
            near = [float(round(lo))] if lo >= 100 else [float(round(lo)), round(lo, 2)]                 # the round figure when it is still a buy
            return next((p for p in near if p and p < price and word(p, t) == "Buy slowly"), int(lo) if lo >= 100 else int(lo * 100) / 100)
        hi = price * k / 100
    return None


def steady(c: dict, word, seen: dict | None, closes: list, t: datetime,
           price=None, currency: str | None = None) -> dict:
    """A word must not flicker (round 7). `word(price, day)`: the word of the same facts at another price and day; `seen`: what
    the log knows of this card (case.past); `closes`: [(day, close)], finished days only. A new result, a filed figure, an
    event or new rules change the word at once. When only the price would change it, the old word stays until it has been
    wrong on HOLD_CLOSES closes in a row. The word of the facts alone is compared, so his own reasons never come into it.
    The word waits, the action never does: when today's checks alone would not make a "Buy slowly" card a buy, for any
    reason, it says "Wait" at once with that reason (`wait`)."""
    seen, raw, c = seen or {}, c["signal"], {**c, "held": None, "moved": "", "wait": ""}
    last, old = seen.get("last"), seen.get("agreed") or {}
    if not last or raw == last or raw in NO_WORD or last in NO_WORD or seen.get("rules") != cases.RULES:
        return c
    before = [p for d, p in closes if d < (old.get("day") or "")]
    px = old.get("price")
    if px and before and not 0.6 < before[-1] / px < 1.67:
        px = before[-1]                                 # a share split since: the feed's closes are already in today's shares
    if c["grey"] or old.get("basis") != c["basis"] and (not px or word(px, t) != last):
        return {**c, "moved": why_moved(c, old)}        # at the old price too the word would be a new one: the facts did it
    # its own price did it when the old price still gives the old word, or when a fall brought a new low (then the old price does
    # not); else time, or the index
    stop = c["stop"] or {}
    by_price = bool(px) and word(px, t) == last or stop.get("n") == 11 or str(stop.get("why")).startswith("Down too much")
    n, start = 0, seen.get("date") or seen.get("since") or ""      # from the day the word shown began; a price inside a day neither counts nor breaks the row
    for d, p in reversed([x for x in closes if x[0] >= start]):
        if word(p, datetime.fromisoformat(d).replace(hour=12, tzinfo=t.tzinfo)) == last:
            break
        n += 1
        if n == HOLD_CLOSES:
            return {**c, "moved": f"{'The price' if by_price else 'Time or the wider market'} did it, not the business: {HOLD_CLOSES} closes in a row on this side of the line."}
    at, so_far = "at today's price" if by_price else "today", n or "none"
    line = f"Close to the line: {at} this would be {raw}. The word changes only after {HOLD_CLOSES} closes in a row like that; so far {so_far}."
    (lo, hi), today = RANGE[last], c["strength"]
    kept = None if today is None else min(max(today, lo), hi)
    c = {**c, "signal": last, "strength": kept, "cap_why": "" if kept == today else f"The number waits with its word. Today's checks alone give {today}.",
         "held": {"to": raw, "n": n}, "close": line, "closes": [], "sure": line}
    if {raw, last} <= {"Reduce", "Sell"}:               # the same reasons speak for both words
        return c
    if last == "Buy slowly":                            # the word waits, the action never does, whatever the reason
        top, end = buy_line(word, price, t), f"The word itself changes only if that lasts {HOLD_CLOSES} closes."
        if top:
            top = _cash(top, currency)
            return {**c, "tag": "Wait: above our buying price", "wait": f"Today's price is above the {top} we would pay.", "held": {**c["held"], "price": top},
                    "not_rare": "", "why": f"The price has moved above our buying price, so don't buy now. {end}"}
        stop = c["stop"] or {}
        return {**c, "tag": "Wait: not a buy today", "not_rare": "", "why": f"Today's checks no longer make it a buy, so don't buy now. {end}",
                "wait": f"Today's checks alone give {today}, and a buy needs {cases.BUY_AT}." if not stop else "The bad event is more than a year old, so it no longer explains the price." if stop["n"] == 6 else stop["why"]}
    if raw == "Buy slowly":
        return {**c, "tag": "Close to the line", "why": f"Today it passes our checks for a buy, but that has to last {HOLD_CLOSES} closes first.",
                "not_rare": f"Its price has not stayed low for {HOLD_CLOSES} closes in a row yet." if c["kind"] not in cases.ASSETS else ""}
    return {**c, "tag": "Close to the line", "why": f"Today's checks alone would say {raw}. That counts only when it lasts, so nothing changes yet."}


def lines(sig: str, c: dict | None = None) -> dict:
    kind, wait = (c or {}).get("kind"), (c or {}).get("wait")
    if sig == "Buy slowly" and wait:
        return {"if_out": f"Wait. {wait}", "if_own": KEEP, "own_why": ""}
    out, own = cases.SMALL[kind][2:] if sig == "Small share only" and kind in cases.SMALL else FUND_LINES[kind] if sig == "Buy slowly" and kind in FUND_LINES else LINES[sig]
    return {"if_out": out, "if_own": own, "own_why": WHY_KEEP if (c or {}).get("dear") and own == KEEP else ""}


def differs(o: dict | None, c: dict) -> dict | None:
    """The forecast with one line on why our word is more careful, when forecasters say "up" and we do not say buy."""
    if o and c.get("kind") in SAME_WORD:
        return {**o, "differs": SAME_WORD[c["kind"]]}
    if not o or o["direction"] != "up" or c["signal"] in ("Buy slowly", "Watch", "No signal yet", "Not scored"):
        return o
    bad = [x for x in c.get("five") or [] if x.get("marks") == 0] or sorted((x for x in c.get("parts") or [] if x.get("marks") in (0, 0.5)), key=lambda x: x["points"] - x["weight"])
    weak = next((x for f in c.get("failed") or [] for x in c.get("parts") or [] if x["id"] == f["id"]), None) or (bad[0] if bad else None)
    first = f"{weak['name'][0].lower()}{weak['name'][1:]}: {weak['say']}." if weak and weak.get("say") else ""
    return {**o, "differs": say("Why our word is more careful: a forecast is a guess at the price in about 12 months. We look 3 years ahead and count what could go wrong.",
                                f"The weakest check here is {first}" if first else "")}


def say(*parts: str) -> str:
    return " ".join(x for x in parts if x)


def _days(day, t: datetime) -> int | None:
    try:
        return (t.date() - date.fromisoformat(str(day)[:10])).days
    except ValueError:
        return None


def middle(xs: list[float]) -> float:
    s, n = sorted(xs), len(xs)
    return s[n // 2] if n % 2 else (s[n // 2 - 1] + s[n // 2]) / 2


def outlook(o: dict | None, srcs: dict, price: tuple | None = None) -> dict | None:
    """Where the price may go: every forecast as a return from `price` (the one in the page's header, with its day), else from
    the price the card was written at, plus income, less the fund's cost. None without a forecast: then the page says so."""
    fs = [f for f in (o or {}).get("forecasts") or [] if isinstance(f.get("value"), (int, float)) and f["value"] > 0]
    base = (o or {}).get("base")
    if not fs or not base:
        return None
    if price and price[0] and 0.5 < price[0] / base < 2:            # one price per asset on the page
        o = {**o, "base": price[0], "base_date": price[1]}
        base = price[0]
    extra = float(o.get("income_pct") or 0) - float(o.get("cost_pct") or 0)
    ret = lambda v: round((v / base - 1) * 100 + extra, 1)  # noqa: E731
    vals = [f["value"] for f in fs]
    move = (middle(vals) / base - 1) * 100
    rows = [{"who": f["who"], "value": f["value"], "pct": ret(f["value"]), "date": f.get("date") or s.get("date") or "",
             "source": s.get("publisher") or "", "url": s.get("url") or ""}
            for f in sorted(fs, key=lambda f: f["value"]) for s in [srcs.get(f.get("source_id")) or {}]]
    return {"direction": "up" if move > 3 else "down" if move < -3 else "flat", "base": base, "base_date": o.get("base_date") or "",
            "unit": o.get("unit") or "", "by": o.get("by") or "", "low": min(vals), "high": max(vals), "mid": middle(vals),
            "low_pct": ret(min(vals)), "mid_pct": ret(middle(vals)), "high_pct": ret(max(vals)), "n": len(fs),
            "income_pct": o.get("income_pct"), "cost_pct": o.get("cost_pct"), "horizon": "about 12 months",
            "text": o.get("text") or "", "forecasts": rows}


# ---------------------------------------------------------------------------------------------- assets
def same(p: dict, ch: dict | None) -> bool:
    """A key point that says what "What changed" says: the same source and two of the same figures (years aside)."""
    figs = lambda x: {n.rstrip(".,") for n in re.findall(r"\d[\d,.]*", x or "")} - {str(y) for y in range(2000, 2100)}  # noqa: E731
    return bool(ch and p["url"] and p["url"] == ch.get("url") and len(figs(p["text"]) & figs(ch.get("text"))) > 1)


def _side(rows: list, srcs: dict) -> list:
    """Two reasons of one side, each with its newest source."""
    out = []
    for p in rows[:2]:
        s = next((srcs[i] for i in p.get("source_ids") or [] if i in srcs), {})
        out.append({"text": p["title"].rstrip(".") + ".", "publisher": s.get("publisher") or "", "url": s.get("url") or "", "date": s.get("date") or ""})
    return out


def asset(case: dict | None, history: list, t: datetime, log_rows: list | None = None, price: tuple | None = None,
          kind: str = "", facts: dict | None = None, live: dict | None = None, bonds: dict | None = None, seen: dict | None = None,
          closes: list | None = None) -> dict:
    """The card of one asset: the score from its figures (`facts`, case.py) and its price block (`live`), the words from its
    research case (asset_case.py) and the case's `short` part."""
    view = (case or {}).get("view") or {}
    res = {"lean": view.get("lean"), "as_of": (case or {}).get("as_of")}
    at = lambda p, day: cases.asset(kind, facts, {**(live or {}), "price": p}, res, day, bonds)["signal"]  # noqa: E731
    said = {x["id"]: x for x in (case or {}).get("sources") or []}
    why2 = {side: next(iter(_side((case or {}).get(side) or [], said)), None) for side in ("for", "against")}     # the reason behind the lean; never part of the basis
    C = cases.asset(kind, facts, live, {**res, **why2}, t, bonds)
    C = steady({**C, "basis": cases.basis(C, facts, res, bonds)}, at, seen, closes or [], t, (live or {}).get("price"), "INR")
    sig, why = C["signal"], C["why"]
    two = lines(sig, C)
    C = {**C, **two, "changed": cases.changed(C, seen, t)}
    if not case:
        return {"signal": sig, "meaning": why, "case": C, **two, "what": "", "thesis": "", "as_of": None, "outlook": None, "points": [], "for": [], "against": [],
                "risk": "", "watch": [], "changed": told(once(moved(sig, log_rows), why), C)}
    srcs = {x["id"]: x for x in case.get("sources") or []}
    sh = case.get("short") or {}
    pts = [{"text": p["text"], "source": srcs[p["source_id"]]["publisher"], "url": srcs[p["source_id"]]["url"],
            "date": srcs[p["source_id"]].get("date") or ""} for p in sh.get("points") or [] if p.get("source_id") in srcs]
    if not pts:                                         # a case written before the short part existed: its own titles
        best = [p for pair in zip(case.get("for") or [], case.get("against") or []) for p in pair]
        pts = [{"text": p["title"] + ".", "source": srcs[p["source_ids"][0]]["publisher"], "url": srcs[p["source_ids"][0]]["url"],
                "date": srcs[p["source_ids"][0]].get("date") or ""} for p in best if p["source_ids"][0] in srcs]
    ch = dict(sh["changed"]) if isinstance(sh.get("changed"), dict) else None
    if ch and ch.get("source_id") in srcs:
        s = srcs[ch.pop("source_id")]
        ch.update(source=s["publisher"], url=s["url"])
    ch = moved(sig, log_rows, ch, history)
    pts = [p for p in pts if not same(p, ch)]           # a thing is said once
    return {"signal": sig, "meaning": why, "case": C, **two,
            "what": sh.get("what") or first(case.get("what"), 1), "thesis": sh.get("thesis") or first(view.get("text"), 3),
            "as_of": case["as_of"], "outlook": differs(outlook(sh.get("outlook"), srcs, price), C), "points": pts[:POINTS],
            "for": _side(case.get("for") or [], srcs), "against": _side(case.get("against") or [], srcs),
            "risk": sh.get("risk") or next((p["title"] + "." for p in case.get("against") or []), ""),
            "watch": [str(x) for x in (sh.get("watch") or case.get("change_mind") or [])][:WATCH],
            "changed": told(once(ch, why), C)}


def told(ch: dict | None, c: dict) -> dict:
    """"What changed" is never empty: his own log first, else what the facts' log says, down to "nothing since". A change
    that came from new scoring rules says so."""
    p = c["changed"]
    if ch and ch.get("from") and (ch["from"], ch["to"]) == (p.get("from"), p.get("to")) and p.get("text"):
        return {**ch, "text": p["text"]}
    return ch or p


def first(text, n: int) -> str:
    return " ".join(re.split(r"(?<=[.!?])\s+", " ".join(str(text or "").split()))[:n])


def once(ch: dict | None, why: str) -> dict | None:
    """The reason for a new signal already stands under the signal: "What changed" then gives only from and to."""
    return {**ch, "text": ""} if ch and ch.get("from") and ch.get("text") == why else ch


def moved(sig: str, rows: list | None, news: dict | None = None, history: list | None = None) -> dict | None:
    """What changed since the last idea: the old signal, the new one, the day and why."""
    rows = [r for r in rows or [] if isinstance(r, dict) and r.get("signal")]
    if len(rows) > 1 and rows[-1]["signal"] == sig:
        why = rows[-1].get("why")
        return {**({} if why else news or {}), "date": rows[-1]["at"][:10], "from": rows[-2]["signal"], "to": sig,
                "text": why or (news or {}).get("text") or ""}
    if history and (history[0].get("changed") or []):
        return {"date": history[0].get("replaced") or "", "from": "", "to": "", "text": " ".join(history[0]["changed"][:2])}
    return {**news, "from": "", "to": ""} if news else None


# ---------------------------------------------------------------------------------------------- stocks
_WORDS = {"strengthening": "My reason to own it is getting stronger.", "intact": "My reason to own it still stands.",
          "weakening": "My reason to own it is getting weaker.", "at_risk": "My reason to own it is at risk.",
          "broken": "My reason to own it no longer stands."}


def _cash(v, currency) -> str:
    return {"INR": "₹", "USD": "$"}.get(currency or "", "") + (f"{v:,.2f}".removesuffix(".00") if isinstance(v, (int, float)) else str(v))


def _targets(s: dict, px, t: datetime) -> list:
    """The newest target of each broker from the last 30 days, with what it means from today's price."""
    new = {}
    for r in sorted(s.get("research") or [], key=lambda r: r.get("date") or ""):
        a = _days(r.get("date") or "", t)
        if r.get("broker") and isinstance(r.get("target"), (int, float)) and a is not None and a <= 30 and px:
            new[r["broker"]] = {"who": r["broker"], "value": r["target"], "pct": round((r["target"] / px - 1) * 100, 1),
                                "date": str(r["date"])[:10], "source": r.get("source") or "", "url": r.get("url") or ""}
    return list(new.values()) if len(new) > 1 else []


def what(s: dict, market: str) -> str:
    """One plain sentence: "Nvidia is a company in the semiconductors sector, listed in the US."; "" when only its name is known."""
    name, sec = s.get("name") or s.get("symbol"), " ".join(str(s.get("sector") or "").replace(" / ", " and ").split())
    where = f"listed in {'the US' if market == 'US' else market}"
    if sec.upper() == "ETF":
        return f"{name} is an exchange-traded fund, {where}."
    if not sec or sec == "Equity":                      # Yahoo gave no line of business when he added it
        return ""
    sec = sec.replace("FMCG", "everyday goods")
    sec = " ".join(w if w.isupper() else w.lower() for w in sec.split())         # REIT stays as it is
    return f"{name} is a company in the {sec} sector, {where}."


def care(sig: str, why: str, s: dict, status: str | None, wait: str = "") -> tuple[str, str]:
    """What only he knows, on top of the facts, and only ever towards more care: a reason that no longer stands, his own
    target reached, fresh bad news. Returns the signal and the sentence under it."""
    T, V = s.get("thesis") or {}, s.get("view") or {}
    er = V.get("expected_return") or {}
    if status == "broken":
        return "Sell", "The reason to own it no longer stands."
    if V.get("stance") == "Trim" and sig != "Sell":     # his plan, not a view on the company
        alone = "" if sig == "Reduce" else "The facts alone give no signal." if sig in ("No signal yet", "Not scored") else f"On the facts alone this would be {sig}."
        return "Reduce", say(f"Your own target of {_cash(er.get('target'), er.get('currency'))} is reached.", alone)
    if status == "at_risk" and sig != "Sell":
        return "Reduce", "The newest news puts the reason to own it at risk." if sig != "Reduce" else why
    shaky, holds = T.get("shaky") or [], T.get("holds") or []
    if sig == "Buy slowly" and (status == "weakening" or V.get("stance") == "Review" or len(shaky) >= len(holds) > 0):
        return "Watch", f"There is fresh bad news to look at first. {wait}" if wait else \
            "It passes every check for a rare chance, but there is fresh bad news to look at first."
    return sig, why


def stock(s: dict, market: str, t: datetime, log_rows: list | None = None, facts: dict | None = None, px: dict | None = None, seen: dict | None = None) -> dict:
    """The card of one stock: the score from its fact sheet (`facts`, case.py) at today's prices (`px`), and the words from
    what is on record: the thesis, the newest digest, the research and the view."""
    T, V, D = s.get("thesis") or {}, s.get("view") or {}, s.get("digest") or {}
    shaky, er, age = T.get("shaky") or [], V.get("expected_return") or {}, _days(D.get("at") or "", t)
    status = D.get("status") if age is not None and age <= POINT_DAYS else None
    price = (s.get("now") or {}).get("price") or s.get("last")
    px = {**(px or {}), "price": (px or {}).get("price") or price}
    closes = px.pop("closes", None) or []
    at = lambda p, day: cases.word(facts, {**px, "price": p}, day)  # noqa: E731
    C = cases.company(facts, px, t)
    C = steady({**C, "basis": cases.basis(C, facts)}, at, seen, closes, t, px["price"], (facts or {}).get("currency"))
    C = {**C, **lines(C["signal"], C), "changed": cases.changed(C, seen, t)}
    sig, why = care(C["signal"], C["why"], s, status, C["wait"])
    fc = _targets(s, price, t)
    own = er.get("basis") == "My own target"
    if fc:                                              # what brokers expect comes before his own target: it is research
        mid = round(sum(f["value"] for f in fc) / len(fc), 2)
        exp = round((mid / price - 1) * 100, 1)
    else:
        mid, exp = er.get("target"), er.get("pct")
    text = lambda p: " ".join(str(p if isinstance(p, str) else (p or {}).get("text") or "").split())  # noqa: E731
    pts = []
    if age is not None and age <= POINT_DAYS:
        # the date of the page it came from, never the digest's own; none on record = no date (22 Dec 2026)
        dated = {x.get("url"): str(x.get("date") or x.get("at") or "")[:10] for x in [*(s.get("news") or []), *(s.get("research") or []),
                *((s.get("research_read") or {}).get("reports") or [])] if x.get("url")}
        pts = [{"text": p["text"], "source": p["source"], "url": p.get("url") or "", "date": p.get("date") or dated.get(p.get("url")) or ""}
               for p in D.get("points") or [] if p.get("text") and p.get("source")]
    for r in s.get("research") or []:
        a = _days(r.get("date") or "", t)
        if len(pts) < POINTS and r.get("view") and r.get("source") and a is not None and a <= POINT_DAYS and r.get("url") not in {p["url"] for p in pts}:
            pts.append({"text": f"{r.get('broker') or 'A broker'}: {text(r['view'])}", "source": r["source"], "url": r.get("url") or "", "date": r["date"]})
    out = None
    if isinstance(exp, (int, float)) and mid and price:
        fc2 = fc or [{"who": er.get("source") or er.get("basis") or "", "value": mid, "pct": exp, "date": str(er.get("date") or "")[:10],
                      "source": er.get("source") or "", "url": er.get("url") or ""}]
        vals = [f["value"] for f in fc2]
        out = {"direction": "up" if exp > 3 else "down" if exp < -3 else "flat", "base": price, "base_date": "", "unit": er.get("currency") or "",
               "by": "", "low": min(vals), "mid": mid, "high": max(vals), "low_pct": min(f["pct"] for f in fc2), "mid_pct": exp,
               "high_pct": max(f["pct"] for f in fc2), "n": len(fc2), "income_pct": None, "cost_pct": None,
               "horizon": "no set date" if own and not fc else "about 12 months",
               "text": f"Targets from {len(fc)} brokers in the last 30 days." if fc else "My own target, not a forecast."
               if own else f"{er.get('basis') or 'Broker target'}.", "forecasts": fc2}
    lc = T.get("last_change") or {}
    news = {"date": str(lc["at"])[:10], "text": lc.get("note") or "The reasons were updated."} if lc.get("at") else None
    take = first(D.get("take"), 3) if status else ""
    days = [str(x)[:10] for x in (D.get("at") if status else None, V.get("updated"), T.get("updated")) if x]
    return {"signal": sig, "meaning": why, "case": C, **lines(sig, C),
            "what": what(s, market),
            "thesis": " ".join(x for x in (_WORDS.get(status, ""), take or ("" if status else text(V.get("why")))) if x),
            "as_of": max(days) if days else None, "outlook": differs(out, C), "points": pts[:POINTS],
            "for": [], "against": [],                   # a company's own are in its case, sourced and public
            "risk": text((V.get("shaky") or shaky or [""])[0]), "watch": [x for x in [text(D.get("watch")) if status else "", text(T.get("sell_if"))] if x][:WATCH],
            "changed": told(once(moved(sig, log_rows, news), why), C)}


# ---------------------------------------------------------------------------------------------- the signals over time
def remember(book: dict, cards: dict, t: datetime) -> bool:
    """Write down each card's signal on the day it changes, the newest few only. True when something was added."""
    new = False
    for ref, c in cards.items():
        rows, facts = book.setdefault(ref, []), (c.get("case") or {}).get("signal") or c["signal"]
        if rows and rows[-1]["signal"] == c["signal"] and rows[-1].get("facts") != facts:
            rows[-1]["facts"] = facts                   # the word of the facts alone moved, or an older row has none yet
            new = True
        if c["signal"] in ("No signal yet", "Not scored") and not rows or rows and rows[-1]["signal"] == c["signal"]:
            continue
        rows.append({"at": t.isoformat(timespec="seconds"), "signal": c["signal"], "facts": facts, "why": c.get("meaning") or first(c.get("thesis"), 1)})
        del rows[:-KEEP_CHANGES]
        new = True
    for ref in [r for r in book if r not in cards]:
        del book[ref]                                   # an asset or stock taken off the list
        new = True
    return new
