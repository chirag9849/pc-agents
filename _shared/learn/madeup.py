"""A made-up ledger history for testing `learn.rank`. Every name here is invented. Nothing is
written anywhere: `history()` returns a list of event dicts in the ledger's own shape.

The made-up person has habits the ranking can or cannot find:
  * he ignores "Up next" nudges and evening synopses, and acts on morning ones;
  * he acts on mail from some organisations and ignores others;
  * he acts on new roles in two sectors and ignores two (the sector is NOT in today's ledger
    line; `with_group=True` adds it as the optional `group` field);
  * must-see items (deadlines, urgent alerts, a fee reminder at night) he mostly acts on, but
    some sit in kinds he otherwise ignores;
  * from `shift_day` he starts acting on one organisation's mail that he used to ignore.
`pattern=False` gives the same stream with one flat act rate: the control, nothing to learn.
"""
from __future__ import annotations

import random
from datetime import datetime, timedelta

from . import stats as S

START = datetime(2026, 9, 7, 0, 0, tzinfo=S.TZ)          # a Monday
FLAT = 0.4
ORGS = {"Northfield Office": 0.9, "Careers Cell": 0.8, "Library Desk": 0.5, "Sports Club": 0.1,
        "Alumni News": 0.05, "Hostel Office": 0.5}
SHIFT_ORG = "Sports Club"
SECTORS = {"finance": (0.8, ["Harbor Capital", "Linden Trust", "Quill Partners"]),
           "consulting": (0.65, ["Brightwell", "Oakline Advisory", "Mason Reed"]),
           "operations": (0.1, ["Granite Logistics", "Tallow Foods", "Ferro Works"]),
           "sales": (0.05, ["Pepper Retail", "Juno Telecom", "Marlow Goods"])}
ROLES = ["Analyst", "Associate", "Management Trainee", "Summer Intern"]
COURSES = {"OPS1": 0.65, "FIN2": 0.6, "MKT3": 0.1, "LAW4": 0.08}
STOCKS = ["AAA", "BBB", "CCC"]
ACTS = ["done", "opened", "snoozed", "booked", "read"]
NOS = ["dismissed", "not important", "skipped"]


class _Gen:
    def __init__(self, seed, pattern, with_group, shift_day):
        self.r = random.Random(seed)
        self.pattern, self.with_group, self.shift_day = pattern, with_group, shift_day
        self.evs: list[dict] = []
        self.truth: dict[str, float] = {}             # ping id -> the act probability used
        self.n = 0

    def add(self, agent, title, at, p, ref_family, detail="", priority="", kind="ping", channels=("phone",),
            group="", silent=False, **kw):
        self.n += 1
        ref = "" if self.r.random() < 0.04 else f"{ref_family}:{self.n:06d}x"
        e = {"id": f"m{self.n}", "ts": at.isoformat(timespec="seconds"), "agent": agent, "kind": kind,
             "title": title, "detail": detail, "channels": list(channels), "outcome": "", "ref": ref,
             "span": None, "origin": "live"}
        if priority:
            e["priority"] = priority
        if group and self.with_group:
            e["group"] = group
        e.update(kw)
        p = p if self.pattern else FLAT
        self.truth[e["id"]] = p
        self.evs.append(e)
        if not ref or silent:
            return
        if self.r.random() < p:
            self.ack(agent, title, at + timedelta(minutes=self.r.randint(2, 240)), ref, self.r.choice(ACTS))
        elif self.r.random() < 0.3:
            self.ack(agent, title, at + timedelta(minutes=self.r.randint(1, 90)), ref, self.r.choice(NOS))

    def ack(self, agent, title, at, ref, outcome):
        self.n += 1
        self.evs.append({"id": f"m{self.n}", "ts": at.isoformat(timespec="seconds"), "agent": agent, "kind": "ack",
                         "title": title, "detail": "From the PC homepage", "channels": [], "outcome": outcome,
                         "ref": ref, "span": None, "origin": "live"})

    def at(self, day, h0, h1):
        return START + timedelta(days=day, hours=self.r.randint(h0, h1 - 1), minutes=self.r.randint(0, 59))

    def day(self, d):
        r = self.r
        for _ in range(r.randint(2, 4)):                                 # guardian "Up next" nudges
            t = self.at(d, 9, 22)
            self.add("guardian", f"Up next · {t:%H:%M}: Focus block {r.randint(1, 40)}", t, 0.07, "task",
                     detail=f"Up next · {t:%H:%M}")
        for _ in range(r.randint(1, 3)):                                 # guardian reminders, by time of day
            morning = r.random() < 0.5
            t = self.at(d, 7, 11) if morning else self.at(d, 22, 24)
            self.add("guardian", f"Read chapter {r.randint(1, 30)} notes", t, 0.75 if morning else 0.15, "task",
                     detail=f"Due · {t:%H:%M}", priority="P2")
        if r.random() < 0.12:                                            # a money item at night: must-see
            t = self.at(d, 22, 24)
            self.add("guardian", "Pay the hostel fee", t, 0.85, "task", detail=f"Due · {t:%H:%M}", priority="P2")
        for _ in range(r.randint(1, 3)):                                 # guardian mail alerts, by organisation
            org = r.choice(list(ORGS))
            p = ORGS[org]
            if org == SHIFT_ORG and self.shift_day is not None and d >= self.shift_day:
                p = 0.85
            self.add("guardian", f"Important email from {org}", self.at(d, 8, 21), p, "mail", group=f"org:{org}")
        for half, p in (("morning", 0.6), ("evening", 0.05)):            # placement synopses
            t = self.at(d, 9, 10) if half == "morning" else self.at(d, 17, 18)
            self.add("placement", f"Placement {half}: {r.randint(1, 6)} roles to look at", t, p, "agent:placement")
        for _ in range(r.randint(0, 3)):                                 # placement new roles, by sector
            sec = r.choice(list(SECTORS))
            p, cos = SECTORS[sec]
            co, role = f"{r.choice(cos)} {r.randint(1, 8)}", r.choice(ROLES)     # many firms, each seen rarely
            t = self.at(d, 8, 23)
            self.add("placement", f"New role: {co} · {role}", t, p, "role", group=f"sector:{sec}")
            if r.random() < 0.5:                                         # its 48 h deadline ping: must-see
                self.add("placement", f"Closes within 48 h: {co} · {role}", t + timedelta(days=2, hours=1),
                         0.75 if p > 0.5 else 0.3, "role-deadline", priority="high", group=f"sector:{sec}")
        for c, p in COURSES.items():                                     # academic class reminders, by course
            if r.random() < 0.45:
                self.add("academic", f"Reminder: {c} · class in 30 min", self.at(d, 8, 17), p, "course")
        if r.random() < 0.4:                                             # academic deadlines: must-see
            c = r.choice(list(COURSES))
            self.add("academic", f"Due within 48 h: {c} · Assignment {r.randint(1, 9)}", self.at(d, 9, 20),
                     0.9 if COURSES[c] > 0.5 else 0.6, "assess", priority="high")
        if r.random() < 0.5:                                             # equity: an alert that needs a decision
            s = r.choice(STOCKS)
            self.add("equity", f"{s}: results change the view", self.at(d, 9, 16), 0.5, f"stock-news:{s}",
                     priority="high", needs_decision=True, symbol=s)
        for _ in range(r.randint(0, 2)):                                 # equity news he only reads: no outcome
            s = r.choice(STOCKS)
            self.add("equity", f"{s}: sector note", self.at(d, 9, 20), 0.0, f"stock-news:{s}", priority="low",
                     symbol=s, silent=True)


def history(days: int = 84, seed: int = 1, pattern: bool = True, with_group: bool = False,
            shift_day: int | None = None) -> tuple[list[dict], dict[str, float]]:
    """(events oldest first, {ping id: the act probability the generator used})."""
    g = _Gen(seed, pattern, with_group, shift_day)
    for d in range(days):
        g.day(d)
    g.evs.sort(key=lambda e: e["ts"])
    return g.evs, g.truth
