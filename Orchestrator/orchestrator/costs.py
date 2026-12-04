"""What the agents cost (a design rule / IDEAS 2.7): dollars today and this month per agent, and
cost per handled ping. Reads `_shared/claude/usage.jsonl` (one JSON per Claude call: at, agent,
call, model, in, out, usd) and, for Equity calls made before it moved to the shared log,
`Equity Intelligence skill/data/usage.jsonl` (same lines without "agent"). A handled ping is one
the owner dealt with (same rule as SUI.isHandled / overview._ping_handled). Testing calls are left out
: rows tagged "test", the "modeltest" agent, and rows listed in _shared/claude/test_runs.json
(which also lists the three thesis updates a bug wasted: he asked for those to be left out too).

Rupees: every `*_usd` figure also has an `*_inr` twin, at the day's USD->INR rate
from Yahoo (INR=X), fetched once a day and cached in data/fx.json; the last cached rate (or 88.0 with
`usd_inr_as_of: null`) when Yahoo can't be reached. The fetch never holds the overview for more than ~3 s."""
from __future__ import annotations

import json
import threading
import time
import urllib.request
from datetime import datetime

from . import ROOT, SUBAGENTS, SHARED, ledger, present_agents

SHARED_LOG = SHARED / "claude" / "usage.jsonl"
EQUITY_LOG = SUBAGENTS / "Equity Intelligence skill" / "data" / "usage.jsonl"
TEST_RUNS = SHARED / "claude" / "test_runs.json"
FX_FILE = ROOT / "data" / "fx.json"
FX_URL = "https://query1.finance.yahoo.com/v8/finance/chart/INR=X?range=1d&interval=1d"
FX_DEFAULT = 88.0
FX_RETRY_S = 30 * 60             # a failed fetch is tried again at most every 30 min
FX_TIMEOUT_S = 3.0
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/130.0 Safari/537.36"}
_fx_tried = {"day": None, "at": 0.0}


def fetch_usd_inr(timeout: float = FX_TIMEOUT_S) -> float | None:
    """Today's USD->INR from Yahoo's chart API, or None. Runs in a thread so the caller never waits
    more than `timeout` seconds in all (connect + read)."""
    box: dict = {}

    def run():
        try:
            req = urllib.request.Request(FX_URL, headers=UA)
            with urllib.request.urlopen(req, timeout=timeout) as r:
                meta = json.loads(r.read().decode("utf-8"))["chart"]["result"][0]["meta"]
            box["rate"] = float(meta["regularMarketPrice"])
        except Exception:  # noqa: BLE001  any failure means "no fresh rate"
            pass

    t = threading.Thread(target=run, daemon=True)
    t.start()
    t.join(timeout)
    rate = box.get("rate")
    return rate if rate and 40.0 < rate < 250.0 else None     # a sane rupee rate, nothing else


def _fx_cached() -> dict | None:
    try:
        c = json.loads(FX_FILE.read_text(encoding="utf-8"))
        return c if isinstance(c, dict) and float(c.get("rate") or 0) > 0 else None
    except (OSError, ValueError, TypeError):
        return None


def usd_inr(now: datetime, fetch=None) -> tuple[float, str | None]:
    """(rate, as_of date) for rupee figures. Fetched once a day; else the last cached rate; else 88.0, None."""
    day = now.date().isoformat()
    cached = _fx_cached()
    if cached and cached.get("date") == day:
        return float(cached["rate"]), day
    if _fx_tried["day"] != day or time.time() - _fx_tried["at"] >= FX_RETRY_S:
        _fx_tried.update(day=day, at=time.time())
        try:
            rate = (fetch or fetch_usd_inr)()
        except Exception:  # noqa: BLE001
            rate = None
        if rate:
            rate = round(float(rate), 4)
            try:
                FX_FILE.parent.mkdir(exist_ok=True)
                FX_FILE.write_text(json.dumps({"rate": rate, "date": day, "source": "Yahoo Finance INR=X",
                                               "fetched_at": now.isoformat(timespec="seconds")}), encoding="utf-8")
            except OSError:
                pass
            return rate, day
    if cached:
        return float(cached["rate"]), cached.get("date") or None
    return FX_DEFAULT, None


def _inr(usd, rate):
    return None if usd is None else round(usd * rate, 2)


def _lines(p, agent=None):
    try:
        with open(p, encoding="utf-8") as f:
            for line in f:
                try:
                    r = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if isinstance(r, dict) and r.get("at"):
                    if agent and not r.get("agent"):
                        r["agent"] = agent
                    yield r
    except OSError:
        return


def usage() -> list[dict]:
    shared = list(_lines(SHARED_LOG))
    first_eq = min((r["at"] for r in shared if r.get("agent") == "equity"), default=None)
    old = [r for r in _lines(EQUITY_LOG, "equity") if not first_eq or r["at"] < first_eq]
    return old + shared


def _listed_tests() -> set:
    """(at, agent, call) of testing calls recorded after the fact in test_runs.json."""
    try:
        return {(r["at"], r["agent"], r["call"]) for r in json.loads(TEST_RUNS.read_text(encoding="utf-8"))["rows"]}
    except (OSError, ValueError, KeyError, TypeError):
        return set()


def _testing(r: dict, listed: set) -> bool:
    """A call the websites never show: testing or improving the agents, or listed by the owner's choice."""
    return bool(r.get("test")) or r.get("agent") == "modeltest" \
        or (r.get("at"), r.get("agent"), r.get("call")) in listed


def _day(at: str) -> str:
    try:
        return datetime.fromisoformat(at).astimezone(ledger.TZ).date().isoformat()
    except (TypeError, ValueError):
        return at[:10]


def summary(now: datetime, handled_today: dict, handled_month: dict, fx: tuple | None = None) -> dict:
    """handled_*: {agent: pings the owner dealt with}. Dollars rounded to 4 decimals, rupees to 2.
    fx = (usd_inr, as_of) from usd_inr(); looked up here when not given."""
    rate, as_of = fx or usd_inr(now)
    today, month = now.date().isoformat(), now.date().isoformat()[:7]
    per: dict[str, dict] = {}
    listed = _listed_tests()
    for r in usage():
        if _testing(r, listed):
            continue
        d = _day(r["at"])
        if d[:7] != month:
            continue
        a = per.setdefault(r.get("agent") or "other", {"today_usd": 0.0, "month_usd": 0.0, "calls_today": 0, "calls_month": 0})
        usd = float(r.get("usd") or 0)
        a["month_usd"] += usd
        a["calls_month"] += 1
        if d == today:
            a["today_usd"] += usd
            a["calls_today"] += 1
    ids = sorted(set(per) | set(present_agents()), key=lambda x: ledger.AGENTS.get(x, {}).get("num", 99))
    agents = []
    for aid in ids:
        a = per.get(aid, {"today_usd": 0.0, "month_usd": 0.0, "calls_today": 0, "calls_month": 0})
        ht, hm = handled_today.get(aid, 0), handled_month.get(aid, 0)
        agents.append({"id": aid, "short": ledger.AGENTS.get(aid, {}).get("short", aid.capitalize()),
                       "today_usd": round(a["today_usd"], 4), "month_usd": round(a["month_usd"], 4),
                       "calls_today": a["calls_today"], "calls_month": a["calls_month"],
                       "handled_today": ht, "handled_month": hm,
                       "per_handled_today": round(a["today_usd"] / ht, 4) if ht else None,
                       "per_handled_month": round(a["month_usd"] / hm, 4) if hm else None,
                       "today_inr": _inr(a["today_usd"], rate), "month_inr": _inr(a["month_usd"], rate),
                       "per_handled_today_inr": _inr(a["today_usd"] / ht, rate) if ht else None,
                       "per_handled_month_inr": _inr(a["month_usd"] / hm, rate) if hm else None})
    td, mo = sum(a["today_usd"] for a in agents), sum(a["month_usd"] for a in agents)
    ht, hm = sum(handled_today.values()), sum(handled_month.values())
    return {"currency": "USD", "today_usd": round(td, 4), "month_usd": round(mo, 4),
            "handled_today": ht, "handled_month": hm,
            "per_handled_today": round(td / ht, 4) if ht else None,
            "per_handled_month": round(mo / hm, 4) if hm else None,
            "today_inr": _inr(td, rate), "month_inr": _inr(mo, rate),
            "per_handled_today_inr": _inr(td / ht, rate) if ht else None,
            "per_handled_month_inr": _inr(mo / hm, rate) if hm else None,
            "usd_inr": rate, "usd_inr_as_of": as_of,
            "agents": agents, "source": "shared" if SHARED_LOG.exists() else "equity"}
