"""The Assets section (2026-12-13, owner: "one new section ... commodities or assets ... track gold, silver, some REITs,
the index itself, a momentum index ... for the Indian market ... it should also suggest when the right time to buy gold
is, right time to buy these REITs or these other assets, basically alternate ideas").

India only. The list of assets, every threshold and the research settings are in config.json under "assets" (defaults
below; config.example.json shows them). Prices come from Yahoo's chart API through core.chart (a 2-year daily series, with
distributions for the REITs). Nothing here trades or advises: it is decision support, like the rest of the agent.

Price signals, free and deterministic (each rule is on, off or not available, with a one-line reason and its numbers):
  trend   price under its 200-day average (a simple average of the last 200 closes)
  dip     price this far under its 52-week closing high (gold 10%, silver 15%, REITs 8%, indices 8%, momentum 10%)
  ratio   gold-silver ratio (COMEX gold / COMEX silver, both in US dollars an ounce): 80 or more makes silver cheap
          against gold (silver rule), 65 or less makes gold cheap against silver (gold rule)
  yield   REIT distribution yield (distributions of the last 12 months / price) minus India's 10-year government bond
          yield is at least -0.5 points
An asset's price signal is ON when at least `need_rules` (2) of its rules are on. It turns OFF only after the rules have
been short for `off_days` (3) days in a row, so one noisy day cannot ping twice. One phone ping when a signal turns ON,
none while it stays on, a new one only after it turned off and on again. The first run records what is already on and
pings nothing (`ping_on_first_run`).

The case for and against each asset (2026-12-22) is separate from the price rules and always shown: asset_case.py writes and
checks it, asset_sources.py gathers its evidence for free. Here `run` only says when a price signal turned on, and the ping
carries one line of the case each way. A price signal is about price only; it is never called a reason to buy.

Never invent a number: a rule with missing data says so and stays off. The 10-year yield comes from one free source
(Trading Economics' public India page, a sentence with the yield and its date); without a fresh reading the REIT yield is
shown alone and the yield rule is off.
"""
from __future__ import annotations

import json
import logging
import re
from datetime import datetime, timedelta

import requests

from . import asset_case, card, core
from . import case as strength

log = logging.getLogger("equity")
FILE = core.DATA / "assets.json"
PAGE_HASH = "asset-"

DEFAULT_LIST = [
    {"symbol": "GOLDBEES", "yahoo": "GOLDBEES.NS", "name": "Gold (GOLDBEES ETF)", "kind": "gold"},
    {"symbol": "SILVERBEES", "yahoo": "SILVERBEES.NS", "name": "Silver (SILVERBEES ETF)", "kind": "silver"},
    {"symbol": "EMBASSY", "yahoo": "EMBASSY.NS", "name": "Embassy Office Parks REIT", "kind": "reit"},
    {"symbol": "MINDSPACE", "yahoo": "MINDSPACE.NS", "name": "Mindspace Business Parks REIT", "kind": "reit"},
    {"symbol": "BIRET", "yahoo": "BIRET.NS", "name": "Brookfield India Real Estate Trust", "kind": "reit"},
    {"symbol": "NXST", "yahoo": "NXST.NS", "name": "Nexus Select Trust (shopping malls)", "kind": "reit"},
    {"symbol": "NIFTY50", "yahoo": "^NSEI", "name": "Nifty 50", "kind": "index"},
    {"symbol": "MOMENTUM30", "yahoo": "MOM30IETF.NS", "yahoo_alt": "MOMENTUM.NS",
     "name": "Nifty 200 Momentum 30 (MOM30IETF ETF)", "kind": "momentum"},
]
GROUPS = {"gold": "Gold", "silver": "Silver", "reit": "Property trusts", "index": "Indices", "momentum": "Indices"}
DEFAULTS = {
    "enabled": True,
    "every_min": 60,             # prices are fetched at most this often
    "stale_days": 7,             # a last close older than this is not judged
    "need_rules": 2,             # rules that must be on for the price signal
    "off_days": 3,               # days the rules must stay short before a signal turns off (stops a double ping)
    "ma_days": 200,
    "high_days": 252,            # 52 weeks of trading days
    "ma_margin_pct": 0.0,        # trend rule: price at least this % under the average (0 = just under)
    "dip_pct": {"gold": 10.0, "silver": 15.0, "reit": 8.0, "index": 8.0, "momentum": 10.0},
    "ratio_silver_min": 80.0,    # silver cheap against gold
    "ratio_gold_max": 65.0,      # gold cheap against silver
    "ratio_symbols": {"gold": "GC=F", "silver": "SI=F"},
    "reit_min_spread_pp": -0.5,  # REIT yield minus the 10-year yield, in points
    "reit_min_payouts": 3,       # distributions needed in the last 12 months to work out a yield
    "bond_url": "https://tradingeconomics.com/india/government-bond-yield",
    "bond_max_age_days": 7,
    "ping_on_first_run": False,
    "max_pings_per_cycle": 3,
    "chart_days": 252,
    "research": {                # the cases; the older keys "model", "min_days" and "trusted" are no longer read
        "enabled": True,
        "auto_paid": False,      # may the agent start a paid read by itself? Only on his yes (22 Dec 2026)
        "case_model": "claude-sonnet-5-6", "effort": "low", "max_tokens": 7000,
        "cap_usd": 2.0,          # a month, for all assets together: a hard limit, checked with a call's worst case
        "refresh_days": 30,      # a case is written again after this many days,
        "signal_days": 7,        # or when a price signal turns on and the case is at least this old,
        "news_days": 7,          # or when two known outlets report an event that matters, and it is at least this old
        "news_every_h": 12, "news_share": 0.6,      # news may start a read only while under 60% of the cap is used
        "retry_h": 6, "max_paid_week": 3, "per_run": 1, "rss": "hl=en-IN&gl=IN&ceid=IN:en"},
    "list": DEFAULT_LIST,
}


def settings(c: dict | None = None) -> dict:
    """Defaults, then config.json "assets" over them (the two small dicts are merged key by key)."""
    c = c if c is not None else core.cfg()
    mine = c.get("assets") or {}
    out = json.loads(json.dumps(DEFAULTS))
    for k, v in mine.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k].update(v)
        else:
            out[k] = v
    out["research"]["model"] = out["research"]["case_model"]
    return out


# ---------------------------------------------------------------------------------------------- the maths (pure)
def sma(closes: list[float], n: int) -> float | None:
    return sum(closes[-n:]) / n if n > 0 and len(closes) >= n else None


def n2(x: float, d: int = 2) -> str:
    return f"{x:,.{d}f}"


def rule(rid: str, label: str, state: str, reason: str, brief: str = "", value=None) -> dict:
    return {"id": rid, "label": label, "state": state, "reason": reason, "brief": brief if state == "on" else "",
            "value": None if value is None else round(float(value), 2)}


def trend_rule(price: float, ma: float | None, have: int, s: dict) -> dict:
    lab = f"Under the {s['ma_days']}-day average"
    if ma is None:
        return rule("trend", lab, "na", f"Needs {s['ma_days']} daily closes; only {have} on record.")
    gap = (price / ma - 1) * 100
    if price < ma * (1 - s["ma_margin_pct"] / 100):
        return rule("trend", lab, "on", f"Price {n2(price)} is {abs(gap):.1f}% under its {s['ma_days']}-day average {n2(ma)}.",
                    f"{abs(gap):.1f}% under its {s['ma_days']}-day average", gap)
    return rule("trend", lab, "off", f"Price {n2(price)} is {abs(gap):.1f}% over its {s['ma_days']}-day average {n2(ma)}.",
                value=gap)


def dip_rule(price: float, high: float | None, need: float) -> dict:
    lab = f"{need:g}% or more under the 52-week high"
    if not high:
        return rule("dip", lab, "na", "No 52-week closing high on record.")
    fall = (1 - price / high) * 100
    txt = f"Price {n2(price)} is {fall:.1f}% under its 52-week closing high {n2(high)} (the rule is {need:g}% or more)."
    return rule("dip", lab, "on" if fall >= need else "off", txt, f"{fall:.1f}% under its 52-week high", fall)


def ratio_rule(kind: str, ratio: dict | None, s: dict) -> dict:
    gold = kind == "gold"
    lab = "Gold cheap against silver" if gold else "Silver cheap against gold"
    if not ratio:
        return rule("ratio", lab, "na", "The gold-silver ratio is not available today.")
    r = ratio["value"]
    face = f"Gold-silver ratio {r:.1f} (COMEX gold {n2(ratio['gold'])} / silver {n2(ratio['silver'])} US$ an ounce)"
    if gold:
        on = r <= s["ratio_gold_max"]
        return rule("ratio", lab, "on" if on else "off", f"{face}; gold is cheap against silver at {s['ratio_gold_max']:g} or less.",
                    f"gold-silver ratio {r:.1f}", r)
    on = r >= s["ratio_silver_min"]
    return rule("ratio", lab, "on" if on else "off", f"{face}; silver is cheap against gold at {s['ratio_silver_min']:g} or more.",
                f"gold-silver ratio {r:.1f}", r)


def reit_yield(price: float, divs: list, asof: str, s: dict) -> dict | None:
    """Last 12 months of distributions (ex-dates in the year to `asof`) over the price. None when fewer than
    `reit_min_payouts` payouts are on record: a yield from a part of a year would be wrong."""
    cut = (datetime.fromisoformat(asof) - timedelta(days=365)).date().isoformat()
    last = [(d, a) for d, a in divs if cut < d <= asof]
    if len(last) < s["reit_min_payouts"] or price <= 0:
        return {"pct": None, "n": len(last)}
    ttm = sum(a for _, a in last)
    return {"pct": round(ttm / price * 100, 2), "ttm": round(ttm, 3), "n": len(last), "last": last[-1][0]}


def yield_rule(y: dict | None, bond: dict | None, s: dict) -> dict:
    lab = "Yield against the 10-year bond"
    if not y or y.get("pct") is None:
        n = (y or {}).get("n", 0)
        return rule("yield", lab, "na", f"Only {n} payouts on record for 12 months (needs {s['reit_min_payouts']}); no yield worked out.")
    face = f"Distribution yield {y['pct']:.2f}% ({y['n']} payouts, {n2(y['ttm'])} a unit in 12 months)"
    if not bond:
        return rule("yield", lab, "na", f"{face}. The 10-year bond yield could not be read, so this rule is off.",
                    value=y["pct"])
    spread = y["pct"] - bond["yield"]
    txt = f"{face} against the 10-year bond {bond['yield']:.2f}%: {spread:+.2f} points (on at {s['reit_min_spread_pp']:+g} or more)."
    return rule("yield", lab, "on" if spread >= s["reit_min_spread_pp"] else "off", txt,
                f"yield {y['pct']:.2f}% against the 10-year {bond['yield']:.2f}%", spread)


def rules_for(a: dict, closes: list[float], divs: list, asof: str, bond, ratio, s: dict) -> list[dict]:
    price = closes[-1]
    ma = sma(closes, s["ma_days"])
    window = closes[-s["high_days"]:]
    high = max(window) if len(window) >= 60 else None
    kind = a["kind"]
    out = [trend_rule(price, ma, len(closes), s), dip_rule(price, high, float(s["dip_pct"].get(kind, 8.0)))]
    if kind in ("gold", "silver"):
        out.append(ratio_rule(kind, ratio, s))
    if kind == "reit":
        out.insert(0, yield_rule(reit_yield(price, divs, asof, s), bond, s))
    return out


def signal_now(rules: list[dict], s: dict) -> tuple[bool, int, int]:
    """(on, rules on, rules needed). Needed never exceeds the rules this kind of asset has."""
    need = max(1, min(int(s["need_rules"]), len(rules)))
    n_on = sum(1 for r in rules if r["state"] == "on")
    return n_on >= need, n_on, need


def step(prev: dict | None, on: bool, t: datetime, s: dict) -> tuple[dict, str | None]:
    """The signal's state machine. Returns (new state, event): "turned_on", "baseline_on", "turned_off" or None."""
    ts = core.iso(t)
    if prev is None:
        return ({"on": on, "since": ts if on else None, "off_since": None, "pinged": False}, "baseline_on" if on else None)
    st = dict(prev)
    if on:
        st["off_since"] = None
        if not st.get("on"):
            st.update(on=True, since=ts, pinged=False)
            return st, "turned_on"
        return st, None
    if st.get("on"):
        if not st.get("off_since"):
            st["off_since"] = ts
        elif t - datetime.fromisoformat(st["off_since"]) >= timedelta(days=s["off_days"]):
            st.update(on=False, since=None, off_since=None)
            return st, "turned_off"
    return st, None


FIRST_DATE = "2026-12-01"      # Assets was built on 13 Dec 2026: an older date in the memory is a test's clock, not a fact


def _true_dates(state: dict) -> dict:
    """Two old tests wrote the real data file with their own clock (25 Nov 2026, 11:30; found on his PC, 22 Dec 2026).
    A signal stays on, but the page no longer says since when, and nothing is pinged or switched off because of that date."""
    st = dict(state or {})
    if (st.get("since") or "9") < FIRST_DATE:
        st.update(since=None, pinged=True)
    if (st.get("off_since") or "9") < FIRST_DATE:
        st["off_since"] = None
    return st


# ---------------------------------------------------------------------------------------------- data
def _fresh(closes: list, t: datetime, s: dict) -> bool:
    if not closes:
        return False
    return (t.date() - datetime.fromisoformat(closes[-1][0]).date()).days <= s["stale_days"]


def fill_days(ch: dict, bse: dict | None) -> dict:
    """Days Yahoo left empty in the NSE series, from the same unit's BSE listing. Yahoo lists the four NSE REITs as funds
    whose live price stopped on 24 July 2024, so core.chart cannot fill their newest day (seen on 22 Dec 2026: they stayed at
    18 Dec for a full trading day). `price_from` says when the newest price is BSE's."""
    got = {d: p for d, p in (bse or {}).get("closes") or [] if d in ch["gaps"]}
    if not got:
        return ch
    out = {**ch, "closes": sorted([*ch["closes"], *got.items()])}
    day = out["closes"][-1][0]
    if day in got:
        out["price_from"] = "BSE"
        if day == bse.get("market_day"):
            out.update(market_day=day, chg_pct=bse.get("chg_pct"))      # its own 1D, not one across two exchanges
    return out


def fetch(a: dict, t: datetime, s: dict) -> dict | None:
    """core.chart for the asset (its alternative symbol when the first has no usable series)."""
    for sym in [a["yahoo"], a.get("yahoo_alt")]:
        if not sym:
            continue
        ch = core.chart(sym, "2y", events=a["kind"] == "reit")
        if ch and ch.get("gaps") and sym.endswith(".NS"):
            ch = fill_days(ch, core.chart(sym[:-3] + ".BO", "1mo"))
        if ch and len(ch["closes"]) >= 30 and _fresh(ch["closes"], t, s) and ch["closes"][-1][1] > 0:
            return ch
    return None


def fetch_ratio(t: datetime, s: dict) -> dict | None:
    got = {}
    for k, sym in s["ratio_symbols"].items():
        ch = core.chart(sym, "1mo")
        if not ch or not ch["closes"] or not _fresh(ch["closes"], t, s):
            return None
        got[k] = ch["closes"][-1]
    g, sv = got["gold"][1], got["silver"][1]
    if not (g > 0 and sv > 0):
        return None
    return {"value": round(g / sv, 2), "gold": g, "silver": sv, "as_of": min(got["gold"][0], got["silver"][0])}


BOND_RX = re.compile(r"India 10Y Bond Yield[^%<]{0,80}?(\d{1,2}\.\d{1,3})%\s+on\s+([A-Z][a-z]+ \d{1,2}, \d{4})")


def parse_bond(html: str) -> dict | None:
    m = BOND_RX.search(html or "")
    if not m:
        return None
    try:
        y, d = float(m.group(1)), datetime.strptime(m.group(2), "%B %d, %Y").date()
    except ValueError:
        return None
    return {"yield": y, "date": d.isoformat()} if 3.0 < y < 15.0 else None


def last_bond(live: dict | None, t: datetime) -> dict | None:
    """The newest reading on record, the page's own or the hand-checked one: one yield for the payout check and the price rule."""
    b = strength.load_bonds(t, live=live).get("IN")
    return {"yield": b["pct"], "date": b["date"]} if b and b["date"] <= f"{t:%Y-%m-%d}" else live


def fetch_bond(t: datetime, s: dict, last: dict | None) -> dict | None:
    """India's 10-year government bond yield, a % and its date, or None. One free source; the last good reading
    is kept for `bond_max_age_days`, labelled with its own date."""
    got = None
    try:
        r = requests.get(s["bond_url"], headers=core.UA, timeout=20)
        got = parse_bond(r.text) if r.ok else None
    except requests.RequestException:
        log.warning("bond yield fetch failed")
    cand = got or last
    if not cand:
        return None
    if (t.date() - datetime.fromisoformat(cand["date"]).date()).days > s["bond_max_age_days"]:
        return None
    return {**cand, "source": "tradingeconomics.com"}


def _pct(a: float, b: float | None) -> float | None:
    return round((a / b - 1) * 100, 2) if b else None


def build_item(a: dict, ch: dict, bond, ratio, s: dict, t: datetime) -> dict:
    closes = [c for _, c in ch["closes"]]
    dates = [d for d, _ in ch["closes"]]
    price, asof = closes[-1], dates[-1]
    rules = rules_for(a, closes, ch.get("dividends") or [], asof, bond, ratio, s)
    on, n_on, need = signal_now(rules, s)
    n = min(int(s["chart_days"]), len(closes))
    ma_series = []
    for i in range(len(closes) - n, len(closes)):
        v = sma(closes[:i + 1], s["ma_days"])
        ma_series.append(None if v is None else round(v, 2))
    ma, win = sma(closes, s["ma_days"]), closes[-s["high_days"]:]
    nb = core.now_block(ch, t)
    item = {"symbol": a["symbol"], "yahoo": a["yahoo"], "name": a["name"], "kind": a["kind"],
            "group": GROUPS.get(a["kind"], "Other"), "ref": f"asset:{a['symbol']}", "currency": ch.get("currency") or "INR",
            "price": round(price, 2), "price_date": asof, "freshness": nb["freshness"],
            "price_from": ch.get("price_from"), "chg_pct": core.moves(ch)["chg_pct"], "chg_1m_pct": _pct(price, closes[-22] if len(closes) > 22 else None),
            "chg_1y_pct": _pct(price, closes[-253] if len(closes) > 252 else closes[0] if len(closes) > 200 else None),
            "ma": None if ma is None else round(ma, 2), "high52": round(max(win), 2), "low52": round(min(win), 2),
            "closes": [round(c, 2) for c in closes[-n:]], "ma_series": ma_series, "from": dates[-n], "to": asof,
            "last_closes": [[d, round(c, 2)] for d, c in list(zip(dates, closes))[-25:]
                            if not (nb["freshness"] in ("live", "delayed") and d == datetime.fromisoformat(nb["at"]).astimezone(core.IST).date().isoformat())],
            "rules": rules, "stale": False}
    if a["kind"] == "reit":
        item["yield"] = reit_yield(price, ch.get("dividends") or [], asof, s)
    item["signal"] = {"on": on, "rules_on": n_on, "need": need, "of": len(rules)}
    return item


def headline(item: dict) -> str:
    sg = item["signal"]
    bits = "; ".join(r["brief"] for r in item["rules"] if r["state"] == "on")
    return f"Price signal on: {bits}." if bits else f"Price signal {'on' if sg.get('on') else 'off'}."


def _ping(a: dict, item: dict, case: dict | None, t: datetime) -> str:
    """One phone ping through the hub (a design rule mutes honoured). Returns "sent", "muted", "snoozed", "done" or "down"."""
    ref = item["ref"]
    why, _until = core.agentlive.gate([ref], t, core.FLAGS)
    title = f"{a['symbol']} \u00b7 price signal on"
    if why == "muted":
        core.agentlive.record_muted("equity", title, "Price signal", ref, ts=t, log=log)
        return "muted"
    if why in ("done", "snoozed"):
        return why
    side = lambda k: case[k][0]["title"].rstrip(".") if case and case[k] else "nothing found yet"  # noqa: E731
    line2 = f"For: {side('for')}. Against: {side('against')}." if case else "Price only. No case for or against is written yet."
    body = f"{headline(item)}\n{line2}"
    r = core.notify(f"asset:{a['symbol']}:{item['signal']['since'][:10]}", "Price signal", title, body,
                    f"{core.PAGE}#{PAGE_HASH}{a['symbol']}", False, None, "ping", ref=ref)
    if not r.get("ok"):                                 # the hub is down: the ledger still gets the line
        core.ledger.record("equity", "ping", title, body[:300], channels=["phone"], ref=ref)
        return "down"
    return "sent"


def run(c: dict, t: datetime, live: bool = True, force: bool = False) -> dict | None:
    """One pass: prices (at most every `every_min`), rules, signal states, pings, then the cases that are due.
    Saves data/assets.json (and data/asset_cases.json)."""
    s = settings(c)
    if not s["enabled"]:
        return None
    st = core.load(FILE, {})
    items = st.get("items") or {}
    listed = [a for a in s["list"] if a.get("symbol") and a.get("yahoo") and a.get("kind") in GROUPS]
    last = datetime.fromisoformat(st["at"]) if st.get("at") else None
    if not force and last and t - last < timedelta(minutes=s["every_min"]) and all(a["symbol"] in items for a in listed):
        return st
    bond = ratio = None
    if any(a["kind"] == "reit" for a in listed):
        bond = fetch_bond(t, s, last_bond(st.get("bond"), t))
    if any(a["kind"] in ("gold", "silver") for a in listed):
        ratio = fetch_ratio(t, s)
    sig = {k: _true_dates(v) for k, v in (st.get("sig") or {}).items()}
    pings, new_items, events, notify = 0, {}, [], []
    for a in listed:
        ch = fetch(a, t, s)
        if ch is None:                                   # keep yesterday's card, marked stale; never judge old data
            old = items.get(a["symbol"])
            if old:
                new_items[a["symbol"]] = dict(old, stale=True)
            continue
        item = build_item(a, ch, bond, ratio, s, t)
        new_items[a["symbol"]] = item
        if not live:
            continue
        sym = a["symbol"]
        rule_on = item["signal"]["on"]
        new, ev = step(sig.get(sym), rule_on, t, s)
        sig[sym] = new
        item["signal"].update(on=bool(new.get("on")), since=new.get("since"), held=bool(new.get("off_since")))
        if ev == "turned_off":
            events.append((sym, "off"))
        # a signal still on whose ping was over the limit or snoozed is tried again (it used to be lost for good)
        waiting = ev is None and rule_on and new.get("on") and new.get("since") and new.get("pinged") is False
        if ev == "turned_on" or waiting or (ev == "baseline_on" and s["ping_on_first_run"]):
            notify.append((a, item, new))
        elif ev == "baseline_on":
            new["pinged"] = True
    book, seed = core.load(asset_case.FILE, {}), asset_case.seeds()
    for a, item, new in notify:
        if new.get("pinged") or pings >= s["max_pings_per_cycle"]:
            continue
        res = _ping(a, item, asset_case.current(a["symbol"], book.get(a["symbol"]) or {}, seed), t)
        if res in ("sent", "down", "muted"):
            new["pinged"] = True
        elif res in ("snoozed", "done"):
            continue                                    # nothing went out: it uses up no place in the limit
        pings += 1
        events.append((a["symbol"], "ping:" + res))
    out = {"at": core.iso(t), "bond": bond or st.get("bond"), "ratio": ratio, "items": {**items, **new_items},
           "sig": sig, "events": events[-20:]}
    core.save(FILE, out)                                # before the slow part: a stop during a read loses no ping mark
    if live and s["research"]["enabled"]:
        try:
            read = asset_case.refresh(listed, new_items, sig, bond, t, s["research"])
            out["events"] = (events + [(sym, f"case:{why}:{bad or 'ok'}") for sym, why, bad in read])[-20:]
            core.save(FILE, out)
        except Exception:  # noqa: BLE001  a failed read must never stop prices and pings
            log.exception("asset cases failed")
    return out


# ---------------------------------------------------------------------------------------------- the page's block
def public(c: dict | None = None) -> dict | None:
    """The `assets` block of /api/state: configured assets in order, with their latest card. None when switched off."""
    try:
        s = settings(c)
    except (OSError, ValueError):
        return None
    if not s["enabled"]:
        return None
    st, out = core.load(FILE, {}), []
    book, seed, t = core.load(asset_case.FILE, {}), asset_case.seeds(), core.now()
    sigs, facts, bonds, seen = core.load(core.SIGNALS, {}), strength.load_assets(), strength.load_bonds(t, live=st.get("bond")), strength.past(core.CASE_LOG)
    for a in s["list"]:
        case = strength.simple(asset_case.public(a.get("symbol"), book, seed, t, s["research"]))     # shown with a signal or without, price or no price
        case["case"] = strength.with_answers(strength.with_quote_words(case["case"]), facts.get(a.get("symbol")), t)
        it = (st.get("items") or {}).get(a.get("symbol"))
        same = it and a.get("kind") in ("reit", "index")        # the forecast is for this very price, not for an ounce of metal
        case["card"] = card.asset(case["case"], case["case_history"], t, sigs.get(f"asset:{a.get('symbol')}"),
                                  (it["price"], it["price_date"]) if same else None, (facts.get(a.get("symbol")) or {}).get("kind") or "",
                                  facts.get(a.get("symbol")), {k: it.get(k) for k in ("price", "ma", "stale")} if it else None, bonds, seen.get(f"asset:{a.get('symbol')}"),
                                  (it or {}).get("last_closes"))
        if not it:
            out.append({"symbol": a.get("symbol"), "name": a.get("name"), "kind": a.get("kind"),
                        "group": GROUPS.get(a.get("kind"), "Other"), "ref": f"asset:{a.get('symbol')}", "pending": True, **case})
            continue
        it = {**it, **case, "group": GROUPS.get(a.get("kind"), "Other")}
        it.pop("last_closes", None)                     # only for the wait above; the page has its own chart
        it["signal"] = dict(it.get("signal") or {})
        it["headline"] = headline(it) if it["signal"].get("on") else None
        out.append(it)
    bond, ratio = st.get("bond"), None
    cap_hit = any(((v or {}).get("fail") or {}).get("why") == "cap" for v in book.values())
    r = st.get("ratio")
    if r:
        ratio = {k: r.get(k) for k in ("value", "gold", "silver", "as_of")}
    return {"updated": st.get("at"), "items": out, "need_rules": s["need_rules"], "bond": bond, "ratio": ratio,
            "research_paused": bool(cap_hit),
            "bond_note": None if bond or not any(a.get("kind") == "reit" for a in s["list"])
            else "India's 10-year bond yield could not be read today, so its rule here is off." + (
                f" The score uses the last reading, {bonds['IN']['pct']:g}% on {strength.nice(bonds['IN']['date'])}." if bonds.get("IN") else "")}
