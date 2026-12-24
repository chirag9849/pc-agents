"""claudekit: the one Claude call path for every sub-agent (a design rule, IDEAS.md 2.7).

    ask(agent, call, system, user, schema=None, model=..., max_tokens=..., effort=..., cache_prefix=None)
        -> parsed JSON (schema given) or text, or None (no key, error, refusal, or skipped by the cap)
    request(...) -> Reply with .data, .error, .usd, .tokens, .model, .skipped (for callers that keep tallies)

- Structured JSON output via output_config.format. The server-side refusal fallback (beta) is sent
  only on Opus. Haiku has none: a failed Haiku call is retried once on Haiku, then skipped until the
  caller's next run (never escalated to Opus, which costs ~40x).
- One usage log for all agents: usage.jsonl here, one line per call:
  {"at", "agent", "call", "model", "in", "out", "cache_read", "cache_write", "usd"}
  A paid call made to test or improve an agent must run with CLAUDEKIT_TEST=1: its line gets "test": true,
  the websites leave it out of the cost figures, and the rupee limit still counts it (real money).
- Monthly cap per agent in caps.json (owner edits it): from 80% of the cap Opus calls run on Haiku;
  from 100% non-essential calls (essential=False) are skipped and return None. Each decision is
  logged once per agent/call/day to decisions.jsonl.
- cache_prefix=True marks the system prompt for prompt caching; a string is sent as a cached first
  system block ahead of `system`. Prefixes under the model's minimum (512 tokens on the 5.5 and 5.6 models)
  simply don't cache; cache_read / cache_write in the log show what happened.
- An answer is read only when Claude finished it. A refusal, an answer cut at max_tokens, or one that never matched
  its schema (stop_reason "schema_enforcement_failed", a billed 200 on Opus 5.6 and Sonnet 5.6) gives None and an
  error: the caller uses its fallback or asks again on its next run. Thinking is always on and counts in max_tokens.
- web_search=N (2026-12-02, Equity research reader) gives Claude the server-side web search tool, at most N
  searches. The answer is text (no schema: web search answers carry citations, which structured output
  refuses); Reply.sources lists the pages the searches returned, so a caller can refuse a link Claude did
  not actually find. A paused turn (pause_turn) is resumed up to 3 times, each paused answer added to the history
  unchanged. Searches cost $10 per 1,000 on top of tokens; the log line carries "searches" and the dollars include them.
- The API key comes from ANTHROPIC_API_KEY or the Windows user environment. It is never printed or logged.
"""
from __future__ import annotations

import json
import logging
import os
import re
import sys
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

HERE = Path(__file__).resolve().parent
USAGE = HERE / "usage.jsonl"
CAPS = HERE / "caps.json"
DECISIONS = HERE / "decisions.jsonl"
IST = ZoneInfo("Asia/Kolkata")
log = logging.getLogger("claudekit")

OPUS, SONNET, HAIKU = "claude-opus-5-6", "claude-sonnet-5-6", "claude-haiku-5-5"
FALLBACK_BETA = "server-side-fallback-2026-07-01"
BINDING_BETA = "thinking-binding-controls-2026-08-01"
# $ per million tokens: input, output, cache read, cache write (5-minute TTL = 1.25x input).
# Batch API = 50% of all four. Source: claude-api skill, 5.6 rows added 2026-12-22.
PRICE = {
    OPUS: (4.0, 20.0, 0.20, 5.0),
    SONNET: (2.0, 10.0, 0.10, 2.5),
    HAIKU: (0.10, 0.50, 0.01, 0.125),
    "claude-opus-5-5": (4.0, 20.0, 0.20, 5.0),     # earlier models: old log lines, configs that still name them,
    "claude-sonnet-5-5": (2.0, 10.0, 0.10, 2.5),   # and the models a refused Opus call can be answered by
    "claude-opus-5": (5.0, 25.0, 0.50, 6.25),
    "claude-opus-4-8": (5.0, 25.0, 0.50, 6.25),
    "claude-sonnet-5": (2.0, 10.0, 0.20, 2.5),
}
HAIKU_LONG = (0.50, 2.50, 0.05, 0.625)             # Haiku 5.5 prompts over 100K tokens
DEFAULT_CAPS = {"equity": 2.5, "guardian": 2.0, "placement": 0.5, "academic": 0.5,
                "equity_assets": 2.0}      # 2026-12-13: the Assets research reads (Equity), a hard US$2 a month of their own
DROP_AT, SKIP_AT = 0.8, 1.0
# A design rule (2026-11-28): one monthly limit in rupees for ALL agents together ("_budget_inr" in caps.json).
# warn: one heads-up ping and Opus runs on Sonnet; optional: non-essential calls stop; routine: every call
# except the core ones stops; hard: everything stops (checked with the call's worst-case cost first).
DEFAULT_BUDGET = {"warn": 300, "optional": 380, "routine": 450, "hard": 500}
CORE = {("guardian", "mail"), ("equity", "judge")}     # mail and big-news alerts stop last
FX = HERE.parents[1] / "Orchestrator" / "data" / "fx.json"
BUDGET_STATE = HERE / "budget_state.json"
HUB = "http://127.0.0.1:8781/api/agent/notify"


def now_iso() -> str:
    return datetime.now(IST).isoformat(timespec="seconds")


# ------------------------------------------------------------------ prices and the log
def _price(model: str | None) -> tuple:
    m = model or OPUS
    if m in PRICE:
        return PRICE[m]
    for k in sorted(PRICE, key=len, reverse=True):     # dated or suffixed ids
        if m.startswith(k):
            return PRICE[k]
    return PRICE[OPUS]


def cost(model: str | None, inp: int, out: int, cache_read: int = 0, cache_write: int = 0,
         batch: bool = False) -> float:
    p = _price(model)
    if p is PRICE[HAIKU] and inp + cache_read + cache_write > 100_000:
        p = HAIKU_LONG
    usd = (inp * p[0] + out * p[1] + cache_read * p[2] + cache_write * p[3]) / 1e6
    return usd * (0.5 if batch else 1.0)


_wlock = threading.Lock()


def log_usage(agent: str, call: str, model: str | None, inp: int, out: int, cache_read: int = 0,
              cache_write: int = 0, usd: float | None = None, at: str | None = None, **extra) -> float:
    """Append one line to usage.jsonl and return its dollars. Never raises."""
    if usd is None:
        usd = cost(model, inp, out, cache_read, cache_write, batch=bool(extra.get("batch")))
    row = {"at": at or now_iso(), "agent": agent, "call": call, "model": model, "in": int(inp or 0),
           "out": int(out or 0), "cache_read": int(cache_read or 0), "cache_write": int(cache_write or 0),
           "usd": round(usd, 6)}
    row.update({k: v for k, v in extra.items() if v not in (None, "", False)})
    if os.environ.get("CLAUDEKIT_TEST"):               # testing, not running: the websites leave it out
        row["test"] = True
    try:
        with _wlock, open(USAGE, "a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
    except OSError:
        log.debug("usage log failed", exc_info=True)
    return usd


def rows() -> list[dict]:
    out = []
    try:
        with open(USAGE, encoding="utf-8") as f:
            for ln in f:
                try:
                    out.append(json.loads(ln))
                except ValueError:
                    continue
    except OSError:
        pass
    return out


_tot = {"pos": 0, "by": {}}                          # (agent, "YYYY-MM" or "YYYY-MM-DD") -> [usd, calls]
_rlock = threading.Lock()


def _totals() -> dict:
    """Running totals read incrementally from usage.jsonl (other agents append to it too)."""
    with _rlock:
        try:
            size = USAGE.stat().st_size
        except OSError:
            return _tot["by"]
        if size < _tot["pos"]:
            _tot.update(pos=0, by={})
        if size > _tot["pos"]:
            with open(USAGE, "rb") as f:
                f.seek(_tot["pos"])
                chunk = f.read()
            end = chunk.rfind(b"\n") + 1
            for ln in chunk[:end].splitlines():
                try:
                    r = json.loads(ln)
                    a, at, usd = r.get("agent") or "?", r.get("at") or "", float(r.get("usd") or 0)
                except (ValueError, TypeError):
                    continue
                for k in ((a, at[:7]), (a, at[:10])):
                    v = _tot["by"].setdefault(k, [0.0, 0])
                    v[0] += usd
                    v[1] += 1
            _tot["pos"] += end
        return _tot["by"]


def caps() -> dict:
    try:
        c = json.loads(CAPS.read_text(encoding="utf-8"))
        return {k: float(v) for k, v in c.items() if not k.startswith("_")}
    except (OSError, ValueError, TypeError):
        if not CAPS.exists():
            try:
                CAPS.write_text(json.dumps({"_note": "Monthly Claude cap per agent in US$. From 80% Opus calls run on "
                                            "Haiku; from 100% non-essential calls are skipped.", **DEFAULT_CAPS},
                                           indent=1), encoding="utf-8")
            except OSError:
                pass
        return dict(DEFAULT_CAPS)


def spent(agent: str, period: str | None = None) -> float:
    """Dollars logged for an agent in a period: "YYYY-MM" (default: this month) or "YYYY-MM-DD"."""
    return _totals().get((agent, period or now_iso()[:7]), [0.0, 0])[0]


def summary() -> dict:
    """Per agent: today's $, month-to-date $, calls, the cap and how much of it is used."""
    t = now_iso()
    by, cp = _totals(), caps()
    agents = sorted({a for a, _ in by} | set(cp))
    out = {}
    for a in agents:
        d, m = by.get((a, t[:10]), [0.0, 0]), by.get((a, t[:7]), [0.0, 0])
        cap = cp.get(a)
        out[a] = {"today_usd": round(d[0], 4), "calls_today": d[1], "month_usd": round(m[0], 4),
                  "calls_month": m[1], "cap_usd": cap, "cap_used_pct": round(m[0] / cap * 100, 1) if cap else None,
                  "mode": _mode(m[0], cap)}
    return out


def _mode(month_usd: float, cap: float | None) -> str:
    if not cap:
        return "normal"
    f = month_usd / cap
    return "skip non-essential" if f >= SKIP_AT else "Opus->Sonnet" if f >= DROP_AT else "normal"


# ------------------------------------------------------------------ the all-agents rupee budget
def fx() -> float:
    """Rupees per dollar from the orchestrator's daily rate; 92.98 if it can't be read."""
    try:
        return float(json.loads(FX.read_text(encoding="utf-8"))["rate"]) or 92.98
    except (OSError, ValueError, KeyError, TypeError):
        return 92.98


def budget() -> dict:
    try:
        b = json.loads(CAPS.read_text(encoding="utf-8")).get("_budget_inr") or {}
        return {k: float(b.get(k, v)) for k, v in DEFAULT_BUDGET.items()}
    except (OSError, ValueError, TypeError, AttributeError):
        return {k: float(v) for k, v in DEFAULT_BUDGET.items()}


def month_inr(period: str | None = None) -> float:
    """Rupees logged this month by every agent together."""
    p = period or now_iso()[:7]
    return sum(v[0] for (a, k), v in _totals().items() if k == p) * fx()


def tier(agent: str, call: str, essential: bool) -> str:
    return "core" if (agent, call) in CORE else "routine" if essential else "optional"


def budget_status() -> dict:
    b, m = budget(), month_inr()
    level = next((k for k in ("hard", "routine", "optional", "warn") if m >= b[k]), "normal")
    stops = {"normal": "nothing", "warn": "nothing yet; Opus calls run on Sonnet",
             "optional": "optional calls (task estimates, quick takes, highlights, drafts)",
             "routine": "everything except mail rating and Equity news judging",
             "hard": "every Claude call"}[level]
    return {"month_inr": round(m, 1), "fx": fx(), "levels": b, "level": level, "stopped": stops}


_btold: set = set()


def _heads_up(level: str, m: float, b: dict) -> None:
    """One ping per level per month through the Guardian hub, remembered in budget_state.json."""
    month = now_iso()[:7]
    if (month, level) in _btold:
        return
    _btold.add((month, level))
    try:
        st = json.loads(BUDGET_STATE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        st = {}
    if st.get("month") != month:
        st = {"month": month, "told": []}
    if level in st["told"]:
        return
    # No spend figure in the ping or in a skip reason: both can show on the websites, and the amount behind
    # them includes testing calls. The figure goes to the local log only.
    title, body = {"warn": ("first warning", "At the next level optional calls stop (task estimates, quick takes, highlights)."),
                   "optional": ("optional calls stopped", "At the next level briefs, theses and Academic stop too."),
                   "routine": ("only mail and news alerts run", "Everything stops at the monthly limit."),
                   "hard": ("limit reached", "Every Claude call has stopped until the 1st; keyword fallbacks keep mail working.")}[level]
    title = f"Claude budget: {title}"
    log.warning("claude budget: Rs %.0f of Rs %.0f for all agents. %s", m, b["hard"], body)
    if os.environ.get("CLAUDEKIT_NO_PING"):
        return

    def send():
        import urllib.request
        p = {"agent": "orchestrator", "key": f"budget:{month}:{level}", "ref": f"budget:{month}", "tag": "System",
             "title": title, "body": body, "deliver": "both"}
        try:
            req = urllib.request.Request(HUB, data=json.dumps(p).encode("utf-8"),
                                         headers={"Content-Type": "application/json"}, method="POST")
            urllib.request.urlopen(req, timeout=10).close()
        except Exception:  # noqa: BLE001  the hub may be down: not marked as told, so the next call tries again
            log.debug("budget ping failed", exc_info=True)
            _btold.discard((month, level))
            return
        st["told"].append(level)                        # only once it went out (it was marked first, so a hub that was
        try:                                            # restarting lost the month's one warning); the hub drops repeats
            BUDGET_STATE.write_text(json.dumps(st), encoding="utf-8")
        except OSError:
            pass
    threading.Thread(target=send, daemon=True).start()


def _worst_usd(model: str, system: str, user: str, max_tokens: int, web_search: int = 0) -> float:
    usd = cost(model, (len(system or "") + len(user or "")) // 3, max_tokens)
    if web_search:                                      # F3 (4 Dec): searches and their result pages count too
        rounds = 4                                      # the first request and up to 3 resumes, each re-reading results
        usd += web_search * SEARCH_USD + cost(model, web_search * SEARCH_RESULT_TOKENS * rounds,
                                              max_tokens * (rounds - 1))
    return usd


def _budget_check(agent: str, call: str, essential: bool, model: str, system: str, user: str,
                  max_tokens: int, web_search: int = 0) -> tuple[str | None, str]:
    """(reason to skip or None, model to use). The hard stop counts this call's worst case first, so
    real spend can't pass it: input estimated at 1 token per 3 characters, output at max_tokens."""
    b, m, t = budget(), month_inr(), tier(agent, call, essential)
    level = next((k for k in ("hard", "routine", "optional", "warn") if m >= b[k]), None)
    if level:
        _heads_up(level, m, b)
    worst = _worst_usd(model, system, user, max_tokens, web_search) * fx()
    if m + worst > b["hard"]:
        return f"monthly budget: this call (up to Rs {worst:.1f}) would pass the monthly limit", model
    if t != "core" and m >= b["routine"]:
        return "monthly budget: routine stop reached", model
    if t == "optional" and m >= b["optional"]:
        return "monthly budget: optional stop reached", model
    if m >= b["warn"] and model.startswith("claude-opus"):
        return None, SONNET
    return None, model


_told: set = set()


def _decide(agent: str, call: str, what: str, month_usd: float, cap: float) -> None:
    key = (agent, call, what, now_iso()[:10])
    if key in _told:
        return
    _told.add(key)
    log.warning("claude cap: %s %s -> %s (month $%.2f of $%.2f)", agent, call, what, month_usd, cap)
    try:
        with _wlock, open(DECISIONS, "a", encoding="utf-8") as f:
            f.write(json.dumps({"at": now_iso(), "agent": agent, "call": call, "decision": what,
                                "month_usd": round(month_usd, 4), "cap_usd": cap}) + "\n")
    except OSError:
        pass


# ------------------------------------------------------------------ client
def key() -> str | None:
    """ANTHROPIC_API_KEY from the process, else the Windows user environment (a service started
    before the key was set doesn't see it in os.environ). Never print the value."""
    if os.environ.get("ANTHROPIC_API_KEY"):
        return os.environ["ANTHROPIC_API_KEY"]
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as k:
            return winreg.QueryValueEx(k, "ANTHROPIC_API_KEY")[0]
    except (OSError, ImportError):
        return None


def available() -> bool:
    return bool(key())


_client = None
_clock = threading.Lock()


def client():
    global _client
    with _clock:
        if _client is None:
            k = key()
            if not k:
                return None
            import anthropic
            _client = anthropic.Anthropic(api_key=k, max_retries=0, timeout=120)   # retries: _send
    return _client


# ------------------------------------------------------------------ calls
RETRIES = 3


class _Late(Exception):
    """The request went out and no answer came in time. Claude may well have written (and charged for) the answer."""


def _send(once, retries: int):
    """`once()` with the SDK's own retries (busy, rate limit, no connection), except after a read timeout: the SDK sent
    the same paid question up to 3 more times then, and nothing was logged for any of them (22 Dec 2026)."""
    import anthropic
    for n in range(retries + 1):
        try:
            return once()
        except Exception as e:  # noqa: BLE001  sorted below, everything else goes on up
            if "ReadTimeout" in (type(e).__name__, type(e.__cause__).__name__):
                raise _Late() from e
            head = {}
            if isinstance(e, anthropic.APIStatusError):
                head = getattr(e.response, "headers", None) or {}
                again = {"true": True, "false": False}.get(head.get("x-should-retry"),
                                                           e.status_code in (408, 409, 429) or e.status_code >= 500)
            else:
                again = isinstance(e, anthropic.APIConnectionError)
            if not again or n >= retries:
                raise
            try:
                wait = float(head.get("retry-after") or 0)
            except ValueError:
                wait = 0.0
            time.sleep(wait if 0 < wait <= 60 else min(0.5 * 2 ** n, 8.0))


def _replaced(r) -> list:
    """The attempts a refusal fallback replaced: `usage` covers only the model that answered (usage.iterations has all)."""
    its = getattr(r.usage, "iterations", None)
    its = its if isinstance(its, (list, tuple)) else []
    if not any(getattr(i, "type", "") == "fallback_message" for i in its):
        return []
    return [i for i in its if getattr(i, "type", "") == "message" and getattr(i, "model", None) not in (None, r.model)]


@dataclass
class Reply:
    data: object = None
    error: str | None = None
    model: str | None = None
    stop: str | None = None
    usd: float = 0.0
    tokens: dict = field(default_factory=lambda: {"in": 0, "out": 0, "cache_read": 0, "cache_write": 0})
    skipped: str | None = None
    calls: int = 0
    sources: list = field(default_factory=list)       # web_search: [{"url", "title"}] the searches returned
    searches: int = 0

    @property
    def ok(self) -> bool:
        return self.data is not None


def _flow_tick(stage: str, agent: str, call: str):
    """One count for the flow watchdog (_shared/flow; off unless switched on). Never for test calls."""
    if os.environ.get("CLAUDEKIT_TEST"):
        return
    try:
        fdir = str(Path(__file__).resolve().parents[1] / "flow")
        if fdir not in sys.path:
            sys.path.insert(0, fdir)
        import flow
        flow.tick("claude", stage, 1, f"{agent}:{call}")
    except Exception:                                   # noqa: BLE001
        pass


def _system(system: str, cache_prefix) -> object:
    if not cache_prefix:
        return system
    cc = {"type": "ephemeral"}
    if isinstance(cache_prefix, str):
        blocks = [{"type": "text", "text": cache_prefix, "cache_control": cc}]
        if system:
            blocks.append({"type": "text", "text": system})
        return blocks
    return [{"type": "text", "text": system, "cache_control": cc}]


SEARCH_USD = 0.01                                   # $10 per 1,000 web searches
SEARCH_RESULT_TOKENS = 12_000                       # worst-case allowance: input tokens one search's result pages add
# the dynamic-filtering web search version; other models get the basic one
SEARCH_NEW = ("claude-opus-5", "claude-opus-4-8", "claude-sonnet-5", "claude-fable", "claude-mythos")


_UNREACHABLE: set[str] = set()   # sites the search API said it cannot read (a 400 names them); dropped from later calls


def refused_domains(message: str) -> list[str]:
    """The sites a 400 names as 'not accessible to our user agent: [...]' (13 Dec 2026), else []."""
    import ast
    m = re.search(r"not accessible to our user agent:\s*(\[[^\]]*\])", message or "")
    if not m:
        return []
    try:
        got = ast.literal_eval(m.group(1))
    except (ValueError, SyntaxError):
        return []
    return [str(d).strip().lower() for d in got if str(d).strip()]


def search_tool(model: str, max_uses: int, allowed_domains=None) -> dict:
    kind = "web_search_20260209" if model.startswith(SEARCH_NEW) else "web_search_20250305"
    tool = {"type": kind, "name": "web_search", "max_uses": max(1, int(max_uses))}
    if allowed_domains:                                 # 2026-12-13: the search only returns pages from these sites
        tool["allowed_domains"] = list(allowed_domains)
    return tool


def _answer_text(blocks: list) -> str:
    """The answer after the last search: text blocks joined (citations split one answer into several blocks)."""
    last = max((n for n, b in enumerate(blocks) if getattr(b, "type", "") in ("web_search_tool_result",
                                                                             "server_tool_use")), default=-1)
    return "".join(getattr(b, "text", "") for b in blocks[last + 1:] if getattr(b, "type", "") == "text").strip()


def _sources(blocks: list) -> list:
    out, seen = [], set()
    for b in blocks:
        if getattr(b, "type", "") != "web_search_tool_result" or not isinstance(getattr(b, "content", None), list):
            continue                                    # an error comes back as an object, not a list
        for r in b.content:
            u = getattr(r, "url", None)
            if u and u not in seen:
                seen.add(u)
                out.append({"url": u, "title": getattr(r, "title", "") or ""})
    return out


def request(agent: str, call: str, system: str, user: str, schema: dict | None = None, *,
            model: str | None = None, max_tokens: int = 3000, effort: str | None = "low",
            cache_prefix=None, essential: bool = True, stream: bool = False,
            timeout: float | None = None, max_retries: int | None = None, web_search: int = 0,
            allowed_domains=None) -> Reply:
    rep = Reply()
    if web_search and schema:
        rep.error = "web_search answers are text: no schema"
        return rep
    c = client()
    if c is None:
        rep.error = "no ANTHROPIC_API_KEY"
        log.warning("claude (%s %s): %s", agent, call, rep.error)
        return rep
    use = model or OPUS
    cap = caps().get(agent)
    note = None
    if cap:
        m = spent(agent)
        if m >= cap * SKIP_AT and not essential:
            _decide(agent, call, "skipped (over cap)", m, cap)
            rep.skipped = rep.error = "over monthly cap"
            return rep
        if m >= cap * DROP_AT and use.startswith("claude-opus"):   # 2026-11-28: Sonnet, not Haiku
            _decide(agent, call, f"{use} -> {SONNET}", m, cap)
            note, use = f"cap: {use} -> sonnet", SONNET
    why, to = _budget_check(agent, call, essential, use, system, user, max_tokens, web_search)
    if why:
        _decide(agent, call, "skipped (" + why + ")", spent(agent), cap or 0)
        rep.skipped = rep.error = why
        return rep
    if to != use:
        _decide(agent, call, f"{use} -> {to} (budget warn level)", spent(agent), cap or 0)
        note, use = f"budget: {use} -> sonnet", to
    import anthropic
    cl = c.with_options(timeout=timeout) if timeout is not None else c
    again = RETRIES if max_retries is None else max_retries
    kw = dict(model=use, max_tokens=max_tokens, system=_system(system, cache_prefix),
              messages=[{"role": "user", "content": user}])
    oc = {}
    if effort:
        oc["effort"] = effort
    if schema:
        oc["format"] = {"type": "json_schema", "schema": schema}
    if oc:
        kw["output_config"] = oc
    if use.startswith("claude-opus"):
        kw.update(betas=[FALLBACK_BETA], fallbacks="default")
    tries = 2 if use == HAIKU else 1                    # Haiku: once more on Haiku, then skip
    if allowed_domains:
        allowed_domains = [d for d in allowed_domains if d.lower() not in _UNREACHABLE]
        if not allowed_domains:                         # never fall back to the open web
            rep.error = "no reachable trusted site"
            log.warning("claude (%s %s): %s", agent, call, rep.error)
            return rep
    attempt, domain_retry = 0, False
    while attempt < tries:
        try:
            blocks: list = []
            msg = dict(kw)                              # this attempt's request; a resume changes only the copy
            if web_search:
                msg["tools"] = [search_tool(use, web_search, allowed_domains)]
            for turn in range(4 if web_search else 1):  # web search: a paused turn is resumed, at most 3 times
                if turn:
                    left = web_search - rep.searches    # the call's search limit holds across resumes (F2, 4 Dec)
                    if left <= 0:
                        break
                    msg["messages"] = msg["messages"] + [{"role": "assistant", "content": list(r.content)}]
                    if left < web_search and "thinking" not in msg:
                        # A smaller max_uses is a changed tool list, so the thinking sent back no longer fits it: a 400
                        # on the 5.6 models. The search limit is money, so it stays and that thinking is dropped.
                        msg["betas"] = msg.get("betas", []) + [BINDING_BETA]
                        msg["thinking"] = {"type": "adaptive",
                                           "block_binding": {"prefix_mismatch_behavior": "drop_block"}}
                    msg["tools"] = [search_tool(use, left, allowed_domains)]
                    box = getattr(getattr(r, "container", None), "id", None)
                    if box:                             # the search filter's sandbox: the resumed turn needs the same one
                        msg["container"] = box
                def once():
                    if not stream:
                        return cl.beta.messages.create(**msg)
                    with cl.beta.messages.stream(**msg) as st:
                        return st.get_final_message()
                r = _send(once, again)
                rep.calls += 1
                for i in _replaced(r):
                    i_n = [getattr(i, k, 0) or 0 for k in ("input_tokens", "output_tokens", "cache_read_input_tokens",
                                                           "cache_creation_input_tokens")]
                    rep.usd += log_usage(agent, call, i.model, *i_n, usd=cost(i.model, *i_n), note="declined, then fell back")
                u = r.usage
                tk = {"in": u.input_tokens or 0, "out": u.output_tokens or 0,
                      "cache_read": getattr(u, "cache_read_input_tokens", 0) or 0,
                      "cache_write": getattr(u, "cache_creation_input_tokens", 0) or 0}
                for k2, v in tk.items():
                    rep.tokens[k2] += v
                rep.model, rep.stop = r.model, r.stop_reason
                stu = getattr(u, "server_tool_use", None)
                n_s = int(getattr(stu, "web_search_requests", 0) or 0) if stu is not None else 0
                rep.searches += n_s
                usd = cost(r.model, tk["in"], tk["out"], tk["cache_read"], tk["cache_write"]) + n_s * SEARCH_USD
                rep.usd += log_usage(agent, call, r.model, tk["in"], tk["out"], tk["cache_read"], tk["cache_write"],
                                     usd=usd, note=note, retry=attempt > 0, searches=n_s)
                blocks = blocks + list(r.content)
                if r.stop_reason != "pause_turn":
                    break
            if r.stop_reason == "pause_turn":
                raise ValueError("search still paused after 3 resumes")
            if r.stop_reason == "refusal":
                raise ValueError(f"refused: {getattr(r, 'stop_details', None)}")
            if r.stop_reason in ("max_tokens", "model_context_window_exceeded"):
                raise ValueError(f"answer cut at {r.stop_reason}")
            if r.stop_reason == "schema_enforcement_failed":    # billed, and the JSON can be cut short: never read it
                raise ValueError("answer did not match its schema")
            if web_search:
                rep.sources = _sources(blocks)
                text = [_answer_text(blocks)] if _answer_text(blocks) else []
            else:
                text = [b.text for b in r.content if b.type == "text"]
            if not text:
                raise ValueError("no text in answer")
            rep.data = json.loads(text[-1]) if schema else text[-1]
            rep.error = None
            _flow_tick("ok", agent, call)
            return rep
        except _Late:                                   # counted at its worst case, and never asked a second time
            rep.error = "no answer in time"
            rep.usd += log_usage(agent, call, use, 0, 0, usd=_worst_usd(use, system, user, max_tokens, web_search),
                                 note="no answer in time: counted at its worst case")
            log.warning("claude (%s %s, %s): %s", agent, call, use, rep.error)
            break
        except anthropic.RateLimitError:
            rep.error = "rate limited"
        except anthropic.APIStatusError as e:
            rep.error = f"API {e.status_code}: {str(e)[:160]}"
            gone = refused_domains(str(e)) if (allowed_domains and e.status_code == 400) else []
            if gone and not domain_retry and not rep.searches:   # a 400 costs nothing: drop those sites, try once more
                _UNREACHABLE.update(gone)
                allowed_domains = [d for d in allowed_domains if d.lower() not in _UNREACHABLE]
                log.warning("claude (%s %s): the search cannot read %d site(s), left out: %s",
                            agent, call, len(gone), ", ".join(sorted(gone)))
                if allowed_domains:
                    domain_retry = True
                    continue
                rep.error = "no reachable trusted site"
        except anthropic.APIConnectionError:
            rep.error = "no connection"
        except (json.JSONDecodeError, IndexError):
            rep.error = "unreadable answer"
        except ValueError as e:
            rep.error = str(e)[:200]
        log.warning("claude (%s %s, %s): %s", agent, call, use, rep.error)
        if web_search and rep.searches:             # never search again for an attempt that already searched (F2)
            break
        attempt += 1
    if rep.usd > 0:                                     # paid for, and no answer came back
        _flow_tick("empty", agent, call)
    return rep


def ask(agent: str, call: str, system: str, user: str, schema: dict | None = None, **kw):
    """Parsed JSON (with a schema) or text, or None. Keyword arguments as in request()."""
    return request(agent, call, system, user, schema, **kw).data


def print_summary() -> None:
    s = summary()
    print(f"Claude spend (usage log: {USAGE})")
    print(f"{'agent':<13}{'today $':>10}{'calls':>7}{'month $':>11}{'calls':>7}{'cap $':>8}{'used':>8}  mode")
    tot_d = tot_m = 0.0
    for a, v in s.items():
        tot_d += v["today_usd"]
        tot_m += v["month_usd"]
        cap = f"{v['cap_usd']:.2f}" if v["cap_usd"] else "-"
        used = f"{v['cap_used_pct']:.1f}%" if v["cap_used_pct"] is not None else "-"
        print(f"{a:<13}{v['today_usd']:>10.4f}{v['calls_today']:>7}{v['month_usd']:>11.4f}{v['calls_month']:>7}"
              f"{cap:>8}{used:>8}  {v['mode']}")
    print(f"{'total':<13}{tot_d:>10.4f}{'':>7}{tot_m:>11.4f}")
