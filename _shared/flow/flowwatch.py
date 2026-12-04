"""The flow watchdog's judgement (ambition lab, 2026-12-03): is this silence normal, or is something broken?

The supervisor already knows whether a service answers. It does not know whether work still flows
through it. Every silent failure in the rules book happened while the service answered: mail read
but never rated important (23 Nov), one market's headlines never reaching the judge (25 Nov),
Claude calls paid for and thrown away (24-28 Nov), a block rebooked ten times a day (23 Nov).

Five kinds of rule, all on plain counts from flow.py (no model, no network, no cost):
- quiet: fewer things passed a stage than chance allows, given what is normal for these hours.
  A count that is normally 30 a day and is 0 by noon is an alarm within hours; one that is normally
  2 a day needs days of nothing before the silence means anything. The test is the Poisson tail
  (the chance of seeing this few when that many were expected), over windows of 6 to 96 hours.
- ratio: a stage still runs but its outcome collapsed (40 mails judged in a row, none important).
  Binomial tail against the usual share, plus a run test: the chance of this many in a row.
- stale: a stage that normally repeats (the mail read) has not run for too long. A dead man's switch.
- burst: far more than normal (the same block booked again and again).
- waste: a counter that should stay at zero (a paid call that returned nothing).

"Normal" = the owner's own last 21 days (working days and weekends apart, with an hour-of-day
profile), mixed with a prior from the rule so the watchdog works from day one and also catches a
flow that never worked. Days inside an open incident never enter the baseline."""
from __future__ import annotations

import bisect
import math
from zoneinfo import ZoneInfo
from dataclasses import dataclass
from datetime import datetime, timedelta

IST = ZoneInfo("Asia/Kolkata")
READ_WINDOW = (8 * 60, 23 * 60 + 30)   # minutes of the day the Guardian reads mail (08:00 to 23:30); the supervisor passes his own
ALPHA = 0.002                 # chance of a false alarm per rule per check that we accept
QUIET_WINDOWS = (6, 12, 24, 48, 96)
RATIO_WINDOWS = (24, 72, 168)
HISTORY_DAYS = 21
PRIOR_DAYS = 3                # the rule's prior counts as this many days of history
PRIOR_DEN = 20                # the rule's prior share counts as this many judged things
ACTIVE = range(7, 23)         # hours of the day that carry the flow when there is no history yet
DISPERSION = (2.0, 10.0)     # burstiness (variance / mean of daily counts): assumed until 5 days are known, and the cap
RATIO_DISPERSION = 1.5        # shares swing from day to day too: 30 judged things count as 20


@dataclass(frozen=True)
class Rule:
    key: str
    kind: str                 # quiet | ratio | stale | burst | waste
    agent: str
    stage: str
    title: str
    part: str = ""            # "" = every part together; "*" (waste) = each part by itself
    per_day: float = 0.0      # prior: expected count on a working day
    per_day_off: float | None = None    # prior on Saturday / Sunday (None = the same)
    den: str = ""             # ratio: the stage it is a share of
    share: float = 0.0        # ratio: the prior share
    side: str = "low"         # ratio: alarm when the share is too "low" or too "high"
    gap_h: float = 0.0        # stale: the longest normal silence, in hours
    hard: int = 0             # burst / waste: never alarm below this count
    window_h: float = 24.0    # burst / waste: how far back to look
    windowed: bool = False    # stale: only judged inside the reading window
    ok_stage: str = ""        # waste: the stage that counts a good outcome of the same part
    heal: int = 0             # waste: this many good outcomes after the last bad one end the alarm (0 = never)


@dataclass
class Finding:
    key: str
    title: str
    body: str
    p: float = 0.0
    seen: float = 0.0
    expected: float = 0.0
    window_h: float = 0.0


DEFAULT_RULES = (
    Rule("mail-read", "stale", "guardian", "mail_read", "Mail is not being read", gap_h=3, windowed=True),
    Rule("mail-important", "ratio", "guardian", "mail_important", "Mail is read but nothing is rated important",
         den="mail_judged", share=0.2, side="low"),
    Rule("mail-keywords", "ratio", "guardian", "mail_keywords", "Mail is being rated by keywords, not Claude",
         den="mail_judged", share=0.03, side="high"),
    Rule("replan", "burst", "guardian", "ev", "The calendar is being rebooked again and again", part="replan",
         per_day=1.5, hard=5),
    Rule("news-in", "quiet", "equity", "judged", "India headlines are not reaching the judge", part="in",
         per_day=8, per_day_off=2),
    Rule("news-us", "quiet", "equity", "judged", "US headlines are not reaching the judge", part="us",
         per_day=8, per_day_off=2),
    Rule("news-filter-in", "ratio", "equity", "judged", "Almost every India headline is filtered out before the judge",
         part="in", den="seen", share=0.3, side="low"),
    Rule("news-filter-us", "ratio", "equity", "judged", "Almost every US headline is filtered out before the judge",
         part="us", den="seen", share=0.3, side="low"),
    Rule("claude-empty", "waste", "claude", "empty", "Paid Claude calls are returning nothing", part="*",
         hard=2, window_h=168, ok_stage="ok", heal=2),
)


# ---- small exact tails (counts here are tiny; no scipy) ----
def poisson_cdf(k: int, lam: float) -> float:
    """P(X <= k) for X ~ Poisson(lam)."""
    if k < 0:
        return 0.0
    if lam <= 0:
        return 1.0
    term = total = math.exp(-lam)
    for i in range(1, int(k) + 1):
        term *= lam / i
        total += term
    return min(1.0, total)


def binom_cdf(k: int, n: int, p: float) -> float:
    """P(X <= k) for X ~ Binomial(n, p)."""
    if k < 0:
        return 0.0
    if k >= n:
        return 1.0
    p = min(max(p, 1e-9), 1 - 1e-9)
    return min(1.0, sum(math.comb(n, i) * p ** i * (1 - p) ** (n - i) for i in range(int(k) + 1)))


# ---- counts ----
class Series:
    """The ticks of one stage in time order, with running totals, so a count over any span is two look-ups."""

    def __init__(self, items):
        items = sorted(items)
        self.t = [t for t, _ in items]
        self.n = [n for _, n in items]
        self.cum = [0]
        for n in self.n:
            self.cum.append(self.cum[-1] + n)

    def count(self, a: datetime, b: datetime) -> int:
        return self.cum[bisect.bisect_left(self.t, b)] - self.cum[bisect.bisect_left(self.t, a)]

    def items(self, a: datetime, b: datetime):
        i, j = bisect.bisect_left(self.t, a), bisect.bisect_left(self.t, b)
        return zip(self.t[i:j], self.n[i:j])

    def last(self, before: datetime):
        i = bisect.bisect_right(self.t, before)
        return self.t[i - 1] if i else None


class Index:
    """Rows from flow.rows() grouped by agent, stage and part. Build once, ask many times."""

    def __init__(self, rows: list[dict]):
        self.by: dict[tuple, list] = {}
        for r in rows:
            self.by.setdefault((r.get("a"), r.get("s"), r.get("p", "")), []).append((r["t"], r.get("n", 1)))
        self.start = min((r["t"] for r in rows), default=None)
        self._s: dict[tuple, Series] = {}

    def parts(self, agent: str, stage: str) -> list[str]:
        return sorted(p for a, s, p in self.by if a == agent and s == stage)

    def get(self, agent: str, stage: str, part: str = "") -> Series:
        k = (agent, stage, part)
        if k not in self._s:
            src = [v for (a, s, p), v in self.by.items() if a == agent and s == stage and (not part or p == part)]
            self._s[k] = Series([x for v in src for x in v])
        return self._s[k]


def count(ser: Series, a: datetime, b: datetime) -> int:
    return ser.count(a, b)


def _off(d) -> bool:
    return d.weekday() >= 5


def _days(now: datetime, start: datetime, cut: datetime):
    """Whole calendar days that lie after the log began and before `cut`, newest first, at most HISTORY_DAYS."""
    d0 = now.replace(hour=0, minute=0, second=0, microsecond=0)
    for i in range(1, HISTORY_DAYS + 30):
        a = d0 - timedelta(days=i)
        b = a + timedelta(days=1)
        if a < start:
            return
        if b <= cut:
            yield a, b


def baseline(ser, rule: Rule, now: datetime, start: datetime, cut: datetime) -> dict:
    """Expected count per day (working day, day off), the hour-of-day profile, and how bursty the flow is."""
    days = list(_days(now, start, cut))[:HISTORY_DAYS]
    per = {False: [], True: []}
    hours = [0.0] * 24
    for a, b in days:
        per[_off(a)].append(count(ser, a, b))
    for a, b in days:
        for t, n in ser.items(a, b):
            hours[t.hour] += n
    prior = {False: rule.per_day, True: rule.per_day if rule.per_day_off is None else rule.per_day_off}
    lam = {k: (PRIOR_DAYS * prior[k] + sum(v)) / (PRIOR_DAYS + len(v)) for k, v in per.items()}
    flat = [0.95 / len(ACTIVE) if h in ACTIVE else 0.05 / (24 - len(ACTIVE)) for h in range(24)]
    tot = sum(hours)
    w = 30.0                                                   # the flat profile counts as 30 things
    prof = [(w * flat[h] + hours[h]) / (w + tot) for h in range(24)]
    disp = 1.0 if any(len(v) >= 5 for v in per.values()) else DISPERSION[0]
    for v in per.values():                                     # variance / mean of the daily counts
        if len(v) >= 5 and sum(v):
            m = sum(v) / len(v)
            var = sum((x - m) ** 2 for x in v) / (len(v) - 1)
            disp = max(disp, var / m)
    return {"lam": lam, "prof": prof, "disp": min(disp, DISPERSION[1]), "days": len(days)}


def expected(base: dict, a: datetime, b: datetime) -> float:
    tot, t = 0.0, a
    while t < b:
        nxt = min(b, (t.replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)))
        frac = (nxt - t).total_seconds() / 3600
        tot += base["lam"][_off(t)] * base["prof"][t.hour] * frac
        t = nxt
    return tot


def _n(x: float) -> str:
    return str(int(round(x))) if x >= 10 or abs(x - round(x)) < 0.05 else f"{x:.1f}"


def _span(h: float) -> str:
    return f"{int(h)} hours" if h < 48 else f"{int(h // 24)} days"


# ---- the five checks ----
def _quiet(rule, rows, now, start, cut):
    ser = rows.get(rule.agent, rule.stage, rule.part)
    base = baseline(ser, rule, now, start, min(cut, now - timedelta(hours=QUIET_WINDOWS[-1])))   # never the hours on trial
    best = None
    for w in QUIET_WINDOWS:
        a = now - timedelta(hours=w)
        if a < start:
            break
        seen, exp = count(ser, a, now), expected(base, a, now)
        p = poisson_cdf(math.ceil(seen / base["disp"]), exp / base["disp"])
        if p < ALPHA / len(QUIET_WINDOWS) and (best is None or p < best.p):
            best = Finding(rule.key, rule.title, f"{seen} in the last {_span(w)}; about {_n(exp)} is normal for these hours.",
                           p, seen, exp, w)
    return best


def _ratio(rule, rows, now, start, cut):
    num, den = rows.get(rule.agent, rule.stage, rule.part), rows.get(rule.agent, rule.den, rule.part)
    cut = min(cut, now - timedelta(hours=RATIO_WINDOWS[-1]))             # never the days on trial
    days = list(_days(now, start, cut))[:HISTORY_DAYS]
    hn, hd = sum(count(num, a, b) for a, b in days), sum(count(den, a, b) for a, b in days)
    share = (PRIOR_DEN * rule.share + hn) / (PRIOR_DEN + hd)
    best = None
    if rule.side == "low":            # the run test: how many in a row since the last one that came out this way
        last = num.last(now)
        a = max(last, start) if last else start
        run = count(den, a, now)
        p = (1 - share) ** (run / RATIO_DISPERSION)
        if run >= 8 and p < ALPHA:
            h = (now - a).total_seconds() / 3600
            best = Finding(rule.key, rule.title, f"None of the last {run} (since {a:%d %b %H:%M}); about 1 in "
                           f"{max(2, round(1 / share))} is normal.", p, 0, share * run, h)
    for w in RATIO_WINDOWS:
        a = max(now - timedelta(hours=w), start)
        k, n = count(num, a, now), count(den, a, now)
        if n < 8:
            continue
        k = min(k, n)
        ke, ne = k / RATIO_DISPERSION, max(1, round(n / RATIO_DISPERSION))
        p = binom_cdf(math.ceil(ke), ne, share) if rule.side == "low" else 1 - binom_cdf(math.floor(ke) - 1, ne, share)
        if p < ALPHA / len(RATIO_WINDOWS) and (best is None or p < best.p):
            best = Finding(rule.key, rule.title, f"{k} of {n} in the last {_span(w)}; about {_n(share * n)} of {n} is normal.",
                           p, k, share * n, w)
    return best


def _stale(rule, rows, now, start, cut, window=READ_WINDOW):
    """Judged only inside the reading window (his local time). The gap runs from the later of the last
    finished read and today's window start, so a quiet night never counts."""
    ser = rows.get(rule.agent, rule.stage, rule.part)
    if rule.windowed:
        loc = now.astimezone(IST)
        mins = loc.hour * 60 + loc.minute
        if not window[0] <= mins <= window[1]:
            return None
        opened = loc.replace(hour=window[0] // 60, minute=window[0] % 60, second=0, microsecond=0)
        last = max(ser.last(now) or start, opened)
    else:
        last = ser.last(now) or start
    h = (now - last).total_seconds() / 3600
    if h > rule.gap_h:
        return Finding(rule.key, rule.title, f"Nothing for {_n(h)} hours; this normally happens at least every {_n(rule.gap_h)} hours.",
                       0.0, h, rule.gap_h, h)
    return None


def _burst(rule, rows, now, start, cut):
    ser = rows.get(rule.agent, rule.stage, rule.part)
    base = baseline(ser, rule, now, start, cut)
    a = max(now - timedelta(hours=rule.window_h), start)
    seen, exp = count(ser, a, now), expected(base, a, now)
    if seen < rule.hard:
        return None
    p = 1 - poisson_cdf(math.floor(seen / base["disp"]) - 1, exp / base["disp"])
    if p < ALPHA:
        return Finding(rule.key, rule.title, f"{seen} times in the last {_span(rule.window_h)}; about {_n(exp)} is normal.",
                       p, seen, exp, rule.window_h)
    return None


def _waste(rule, rows, now, start, cut):
    a = now - timedelta(hours=rule.window_h)
    parts = rows.parts(rule.agent, rule.stage) if rule.part == "*" else [rule.part]
    end = now + timedelta(seconds=1)
    by = {p: rows.get(rule.agent, rule.stage, p).count(a, end) for p in parts}
    bad = {k: n for k, n in by.items() if n >= rule.hard}
    if rule.heal and rule.ok_stage:                     # the fault is over once the same call worked again, HEAL times,
        for k in list(bad):                             # after its last empty answer (2026-12-04: the alarm stayed 7 days)
            last = rows.get(rule.agent, rule.stage, k).last(now)
            if last is not None and rows.get(rule.agent, rule.ok_stage, k).count(last, end) >= rule.heal:
                del bad[k]
    if not bad:
        return None
    what = ", ".join(f"{k or 'calls'} x{n}" for k, n in sorted(bad.items()))
    return Finding(rule.key, rule.title, f"In the last {_span(rule.window_h)}: {what}. Each was paid for and gave no answer.",
                   0.0, sum(bad.values()), 0.0, rule.window_h)


_CHECKS = {"quiet": _quiet, "ratio": _ratio, "stale": _stale, "burst": _burst, "waste": _waste}


def check(rows, now: datetime, rules=DEFAULT_RULES, since: dict | None = None,
          start: datetime | None = None, window: tuple = READ_WINDOW) -> list[Finding]:
    """Every rule that alarms right now. `rows` = flow.rows() or a ready Index. `since` = {rule key: when its
    open incident began}: history from then on is not "normal". `start` = when counting began (default: the
    first line in the log). Nothing after `now` is ever looked at."""
    idx = rows if isinstance(rows, Index) else Index(rows)
    start = start or idx.start
    if start is None or start > now:
        return []
    out = []
    for rule in rules:
        cut = (since or {}).get(rule.key) or now
        args = (rule, idx, now, start, min(cut, now))
        f = _stale(*args, window=window) if rule.kind == "stale" else _CHECKS[rule.kind](*args)
        if f:
            out.append(f)
    return out
