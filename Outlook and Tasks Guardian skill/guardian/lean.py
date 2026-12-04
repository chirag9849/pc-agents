"""Lean mail prompt (ambition lab, 2026-12-03). `[claude] lean_prompt` = "shadow" (default) | "on" | "off".

shadow: every mail call is exactly as before (the whole task list), and the short list is only worked out
locally, free, and compared with the task Claude named: one line per mail in data/lean_shadow.jsonl, numbers
only (sizes, whether the named task was inside the short list, characters saved). No extra paid call, no mail
text. `python3 tests/lean_report.py` prints the numbers. After a week of real mail, "on" switches it live;
"off" turns the whole thing off (no short list, no record). The text below describes "on".

Every mail is judged in its own Claude call, and each call carries the whole open-task list (up to
60 lines) so Claude can say "this is the same job as task X". The list is the largest part of what
is paid for per mail, and for most mail no task is related at all. With lean_prompt on:

- only the open tasks that share words with this mail go along (at most `lean_tasks`, default 8),
  picked here for free: rare shared words count more, the subject and the sender count double, and
  initials match their long form ("NB" and "Northbridge Bank", "OA" and "online assessment");
- only the owner's earlier verdicts on mail from the same sender (or the sender's domain) go along,
  which is what the prompt itself says they are for.

If the short list misses the right task, the Guardian's own free duplicate check on the new task's
title (store.find_duplicate) still runs afterwards, exactly as today."""
from __future__ import annotations

import json
import math
import re
import sys
from datetime import datetime
from pathlib import Path

from . import DATA

SHADOW = DATA / "lean_shadow.jsonl"
_REAL_SHADOW = SHADOW


def mode(cfg: dict) -> str:
    """"off" | "shadow" | "on". Anything unknown (and a missing key) is "shadow": the call stays as it is today."""
    v = cfg.get("lean_prompt", "shadow")
    if v is True or str(v).lower() == "on":
        return "on"
    if v is False or str(v).lower() == "off":
        return "off"
    return "shadow"


def shadow_record(m: dict, full: list[dict], short: list[dict], verdict: dict, msg_chars: int,
                  full_chars: int, short_chars: int) -> None:
    """One line, numbers only. Never raises; never writes into the real data folder from a unittest run."""
    try:
        if "unittest" in sys.modules and SHADOW == _REAL_SHADOW:
            return
        named = (verdict or {}).get("duplicate_of") or ""
        ids = {t["id"] for t in short}
        known = bool(named) and any(t["id"] == named for t in full)
        row = {"at": datetime.now().isoformat(timespec="seconds"), "full": len(full), "short": len(short),
               "named": bool(named), "named_open": known, "named_in_short": (named in ids) if known else None,
               "how": (verdict or {}).get("how", ""), "msg_chars": msg_chars, "saved_chars": max(0, full_chars - short_chars)}
        SHADOW.parent.mkdir(exist_ok=True)
        with open(SHADOW, "a", encoding="utf-8") as f:
            f.write(json.dumps(row) + "\n")
        if SHADOW.stat().st_size > 1_500_000:                 # keep the newest 5,000 lines
            keep = SHADOW.read_text(encoding="utf-8").splitlines(keepends=True)[-5000:]
            SHADOW.write_text("".join(keep), encoding="utf-8")
    except Exception:                                     # noqa: BLE001  never the mail's problem
        pass

STOP = set("""a an and are as at be by for from has have in is it its of on or that the this to was were will with
you your our we us me my i he she they them his her their not no yes if but so do does did can could should would
please kindly dear hi hello regards thanks thank team sir madam mr ms dr re fw fwd mail email message update updates
reminder notice new about into over per via all any more today tomorrow now""".split())
_WORD = re.compile(r"[a-z0-9]+")
_CAPS = re.compile(r"\b[A-Z][A-Za-z0-9&]*\b")
FREE_MAIL = {"gmail", "outlook", "hotmail", "yahoo", "live", "icloud", "proton", "protonmail"}


def stem(w: str) -> str:
    for end, put in (("ies", "y"), ("sses", "ss"), ("ing", ""), ("ed", ""), ("s", "")):
        if w.endswith(end) and len(w) - len(end) >= 3 and not (end == "s" and w.endswith("ss")):
            return w[: len(w) - len(end)] + put
    return w


def words(text: str) -> list[str]:
    return [stem(w) for w in _WORD.findall((text or "").lower()) if len(w) >= 2 and w not in STOP]


def initials(text: str) -> set[str]:
    """Initials of every run of 2 to 4 words: "Northbridge Bank online assessment" gives nb, bo, oa, nbo...
    Capitalised runs and plain runs both count, because a task title is often typed in lower case."""
    out = set()
    toks = [w for w in re.findall(r"[A-Za-z]+", text or "") if w.lower() not in STOP]
    for n in (2, 3, 4):
        for i in range(len(toks) - n + 1):
            out.add("".join(w[0] for w in toks[i:i + n]).lower())
    return out


def domain_words(addr: str) -> list[str]:
    dom = (addr or "").rsplit("@", 1)[-1].lower()
    parts = [p for p in dom.split(".") if p and p not in ("com", "co", "in", "org", "net", "edu", "ac", "mail", "www")]
    return [p for p in parts if p not in FREE_MAIL]


def _mail_weights(m: dict) -> tuple[dict[str, float], set[str]]:
    w: dict[str, float] = {}
    for x in words(m.get("body", "")[:600]):
        w[x] = max(w.get(x, 0), 1.0)
    for x in words(m.get("subject", "")) + words(m.get("sender", "")) + domain_words(m.get("sender_addr", "")):
        w[x] = 2.0
    head = f"{m.get('sender', '')}. {m.get('subject', '')}"
    return w, initials(head) | initials(m.get("body", "")[:300])


def shortlist(m: dict, tasks: list[dict], k: int = 8) -> list[dict]:
    """The open tasks that could be the same job as this mail, at most k, in their original order."""
    tasks = list(tasks or [])
    if len(tasks) <= k:
        return tasks
    tw = [set(words(t.get("title", ""))) for t in tasks]
    df: dict[str, int] = {}
    for s in tw:
        for x in s:
            df[x] = df.get(x, 0) + 1
    n = len(tasks)
    mw, minit = _mail_weights(m)
    mset = set(mw)
    scored = []
    for i, (t, s) in enumerate(zip(tasks, tw)):
        sc = sum(mw[x] * math.log(1 + n / df[x]) for x in s & mset)
        short = {x for x in s if 2 <= len(x) <= 4}
        if short & minit:                                   # the task says "NB", the mail "Northbridge Bank"
            sc += 2.0 * math.log(1 + n)
        if initials(t.get("title", "")) & {x for x in mset if 2 <= len(x) <= 4}:     # and the other way round
            sc += 2.0 * math.log(1 + n)
        if sc > 0:
            scored.append((sc, i))
    keep = sorted(i for _, i in sorted(scored, reverse=True)[:k])
    return [tasks[i] for i in keep]


def same_sender(rows: list[dict], m: dict, cap: int = 6) -> list[dict]:
    """Of the owner's earlier verdicts, those on mail from this sender (same address, else same domain)."""
    addr = (m.get("sender_addr") or "").lower()
    dom = domain_words(addr)
    exact = [r for r in rows if addr and (r["sender_addr"] or "").lower() == addr]
    near = [r for r in rows if r not in exact and dom and domain_words(r["sender_addr"] or "") == dom]
    return (exact + near)[:cap]
