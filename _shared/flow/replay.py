"""Measurement for the flow watchdog: replay the rules book's silent failures against simulated flow.

No real data exists in the repo (every data folder is git-ignored), so the flow is simulated. The
shape of each failure comes from the "Mistakes not to repeat" section of the author's private notes; the
normal rates below are assumptions, printed with the result. Counts are burstier than pure chance
(a busy day lifts every hour), market holidays and thin days are included, and the watchdog is run
exactly as the supervisor runs it (one incident per rule, closed after an hour of normal counts).

    python3 _shared/flow/replay.py [--seeds 40]
"""
from __future__ import annotations

import argparse
import random
import statistics
import sys
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parent))
import flowwatch  # noqa: E402

TZ = ZoneInfo("Asia/Kolkata")
DAY0 = datetime(2026, 10, 5, tzinfo=TZ)            # a Monday
MAIL = [0, 0, 0, 0, 0, 0, 1, 2, 5, 8, 9, 9, 7, 6, 7, 8, 8, 7, 6, 5, 4, 3, 2, 1]      # mail by hour of day
IN_H = [0, 0, 0, 0, 0, 0, 0, 2, 5, 9, 9, 8, 7, 7, 7, 8, 6, 4, 3, 3, 2, 1, 0, 0]      # India news
US_H = [3, 3, 2, 1, 0, 0, 0, 0, 0, 0, 0, 0, 1, 1, 2, 3, 4, 6, 8, 9, 9, 8, 7, 5]      # US news (IST)
RATES = {"mail weekday / weekend": (30, 12), "share of mail judged by Claude": 0.8, "share rated important": 0.2,
         "headlines seen per market weekday / weekend": (40, 8), "share reaching the judge": 0.35,
         "calendar rebookings a day": 1.0, "one-off empty paid call": "1 in 45 days",
         "market holidays": "1 weekday in 30 per market", "thin days (term break)": "1 day in 20, mail at 40%"}


def poisson(rng, lam):
    if lam <= 0:
        return 0
    L, k, p = pow(2.718281828459045, -lam), 0, 1.0
    while True:
        p *= rng.random()
        if p <= L:
            return k
        k += 1


def binom(rng, n, p):
    return sum(rng.random() < p for _ in range(n))


def simulate(seed: int, days: int, fault: dict | None = None) -> list[dict]:
    """Hour-by-hour counts. fault = {"name", "at": datetime}: from then on the named failure is on."""
    rng, rows = random.Random(seed), []
    f, f_at = (fault or {}).get("name"), (fault or {}).get("at")

    def add(t, a, s, n, p=""):
        if n > 0:
            rows.append({"t": t, "a": a, "s": s, "n": n, **({"p": p} if p else {})})

    empties = 0
    for d in range(days):
        day = DAY0 + timedelta(days=d)
        off = day.weekday() >= 5
        busy = rng.gammavariate(4, 0.25)                         # a busy or a slow day (mean 1)
        thin = 0.4 if rng.random() < 0.05 else 1.0
        hol = {m: (not off and rng.random() < 1 / 30) for m in ("in", "us")}
        imp_today = min(0.6, 0.2 * rng.gammavariate(6, 1 / 6))
        for h in range(24):
            t = day + timedelta(hours=h)
            on = lambda name: f == name and t >= f_at           # noqa: E731
            for m in (5, 35):                                    # the mail read, every 30 minutes
                if not on("mail never read"):
                    add(t + timedelta(minutes=m), "guardian", "mail_read", 1)
            new = 0 if on("mail never read") else poisson(rng, (12 if off else 30) * busy * thin * MAIL[h] / sum(MAIL))
            add(t + timedelta(minutes=6), "guardian", "mail_new", new)
            judged = binom(rng, new, 0.8)
            add(t + timedelta(minutes=6), "guardian", "mail_judged", judged)
            add(t + timedelta(minutes=6), "guardian", "mail_important",
                0 if on("triage rates everything fyi") else binom(rng, judged, imp_today))
            rb = (1 if 8 <= h <= 21 else 0) if on("replan loop") else poisson(rng, 1.0 * (1 / 14 if 8 <= h <= 21 else 0))
            add(t + timedelta(minutes=10), "guardian", "ev", rb, "replan")
            for mk, prof in (("in", IN_H), ("us", US_H)):
                base = 8 if (off or hol[mk]) else 40
                seen = poisson(rng, base * busy * prof[h] / sum(prof))
                share = 0.35
                if mk == "in" and on("India headlines never reach the judge"):
                    share = 0.03
                if mk == "us" and on("one stock's verdicts copied (same-story chain)"):
                    share = 0.35 * 0.85                         # one stock of about eight stops being judged
                add(t + timedelta(minutes=12), "equity", "seen", seen, mk)
                add(t + timedelta(minutes=12), "equity", "judged", binom(rng, seen, share), mk)
            if h == 6:                                           # the thesis update after the US close
                if f == "thesis calls paid and thrown away" and t >= f_at and (t - f_at).days in (0, 3, 4):
                    add(t + timedelta(minutes=30), "claude", "empty", 1, "equity:theses")   # 24, 27, 28 Nov
                elif rng.random() < 1 / 45:
                    empties += 1
                    add(t + timedelta(minutes=30), "claude", "empty", 1, rng.choice(["equity:brief", "guardian:mail"]))
    return rows


class Watch:
    """The supervisor's incident logic, without the supervisor: open once, close after an hour of normal."""

    def __init__(self, rows, start):
        self.idx, self.start, self.open, self.opened = flowwatch.Index(rows), start, {}, []

    def step(self, now):
        since = {k: v["since"] for k, v in self.open.items()}
        found = {f.key: f for f in flowwatch.check(self.idx, now, since=since, start=self.start)}
        for k, f in found.items():
            if k not in self.open:
                self.open[k] = {"since": now}
                self.opened.append((k, now, f.body))
            self.open[k].pop("clear", None)
        for k in [k for k in self.open if k not in found]:
            if now - self.open[k].setdefault("clear", now) >= timedelta(minutes=60):
                del self.open[k]


FAULTS = [  # name, the rule(s) that should catch it, hour of day it starts, how long it really went unseen
    ("triage rates everything fyi", {"mail-important"}, 0, "about a day (23 Nov)"),
    ("India headlines never reach the judge", {"news-in", "news-filter-in"}, 0, "4 days (found 25 Nov)"),
    ("thesis calls paid and thrown away", {"claude-empty"}, 6, "4 days (24 to 28 Nov)"),
    ("replan loop", {"replan"}, 8, "about a day (23 Nov, 10 bookings)"),
    ("mail never read", {"mail-read"}, 9, "2 days (19 to 21 Nov)"),
    ("one stock's verdicts copied (same-story chain)", {"news-us", "news-filter-us"}, 0, "about a day (23 Nov)"),
]


def detect(seeds: int, warm: int, look_days: int = 6) -> list[dict]:
    """Per failure: hours from its start to the first alarm of the right rule. warm = days of history first."""
    out = []
    for name, keys, hour, real in FAULTS:
        delays, missed = [], 0
        for seed in range(seeds):
            at = DAY0 + timedelta(days=warm, hours=hour)
            w = Watch(simulate(seed, warm + look_days, {"name": name, "at": at}), DAY0)
            t, hit = at, None
            while t <= at + timedelta(days=look_days) and hit is None:
                w.step(t)
                hit = next((x[1] for x in w.opened if x[0] in keys and x[1] >= at), None)
                t += timedelta(minutes=30)
            if hit is None:
                missed += 1
            else:
                delays.append((hit - at).total_seconds() / 3600)
        delays.sort()
        out.append({"failure": name, "real": real, "seeds": seeds, "missed": missed,
                    "median_h": statistics.median(delays) if delays else None,
                    "p90_h": delays[int(0.9 * (len(delays) - 1))] if delays else None})
    return out


def false_alarms(seeds: int, days: int) -> dict:
    """Healthy flow for `days` days from a cold start: how many incidents open, by rule."""
    by: dict[str, int] = {}
    for seed in range(1000, 1000 + seeds):
        w = Watch(simulate(seed, days), DAY0)
        t = DAY0 + timedelta(hours=1)
        while t < DAY0 + timedelta(days=days):
            w.step(t)
            t += timedelta(minutes=30)
        for k, _, _ in w.opened:
            by[k] = by.get(k, 0) + 1
    months = seeds * days / 30
    return {"months": months, "by_rule": by, "per_month": sum(by.values()) / months}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--seeds", type=int, default=40)
    a = ap.parse_args()
    print("Assumed normal flow:", RATES)
    for warm, label in ((0, "switched on the day the failure starts (no history, priors only)"),
                        (28, "after 28 days of history")):
        print(f"\nTime to the first alarm, {label}; {a.seeds} simulated runs each")
        for r in detect(a.seeds, warm):
            med = "never" if r["median_h"] is None else f"{r['median_h']:.1f} h"
            p90 = "-" if r["p90_h"] is None else f"{r['p90_h']:.1f} h"
            print(f"  {r['failure']:<48} median {med:>8}  9 in 10 within {p90:>8}  missed {r['missed']}/{r['seeds']}"
                  f"   really unseen: {r['real']}")
    fa = false_alarms(a.seeds, 60)
    print(f"\nFalse alarms on healthy flow: {sum(fa['by_rule'].values())} in {fa['months']:.0f} simulated months "
          f"= {fa['per_month']:.2f} a month; by rule: {fa['by_rule']}")


if __name__ == "__main__":
    main()
