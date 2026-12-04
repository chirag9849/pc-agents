"""Measure the lean mail prompt: how much smaller the paid part of each mail's call gets, and how often the
short task list still holds the task the mail is about. No Claude call is made: this builds the exact user
message Triage.mail would send, both ways, and counts it.

Run from the Guardian folder:  python3 tests/lean_measure.py"""
from __future__ import annotations

import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from guardian import lean                      # noqa: E402
from guardian.triage import Triage             # noqa: E402
import lean_set                                # noqa: E402

CHARS_PER_TOKEN = 3.6          # English with ids and punctuation; an estimate, the API's own count is the truth
OUT_TOKENS = 150               # the verdict JSON
PRICES = {"claude-opus-5-5": (4.0, 20.0), "claude-sonnet-5-5": (2.0, 10.0), "claude-haiku-5-5": (0.10, 0.50)}   # claudekit.PRICE
INR = 89.0                     # rupees a dollar, the figure the report uses
MAILS_A_MONTH = 600            # about 20 judged a day


def user_message(m: dict, tasks: list[dict], fb_rows: list[dict], on: bool, k: int = 8) -> str:
    t = Triage.__new__(Triage)
    t.cfg = {"max_body_chars": 6000, "model": "m", "effort": "low", "lean_prompt": on, "lean_tasks": k}
    t.about, t.client, t.calls = "", object(), 0
    seen = {}
    t._ask = lambda system, user, schema, **kw: seen.update(user=user) or None
    rows = lean.same_sender(fb_rows, m) if on else fb_rows[:12]
    mm = dict(m, received=datetime(2026, 12, 1, 10, 0))
    if rows:
        mm["owner_feedback"] = "<owner_feedback>\n" + "\n".join(
            f"- NOT important: from {r['sender'][:40]} <{r['sender_addr']}> | {r['subject'][:90]}" for r in rows) + "\n</owner_feedback>"
    t.mail(mm, "2026-12-01T10:00:00+05:30", tasks)
    return seen["user"]


def feedback_rows() -> list[dict]:
    """Twelve earlier verdicts from mixed senders, as the store would hold them."""
    return [{"sender": m["sender"], "sender_addr": m["sender_addr"], "subject": m["subject"], "feedback": "not important"}
            for m in lean_set.MAILS[31:43]]


def main() -> None:
    fb = feedback_rows()
    print("Uncached input per mail (the user message), 47 invented mails, 12 earlier verdicts on file")
    print(f"{'open tasks':>10} {'today chars':>12} {'lean chars':>11} {'cut':>6}   rupees a month today -> lean (Opus | Sonnet | Haiku)")
    for n in (20, 40, 60):
        tasks = lean_set.tasks(n)
        a = sum(len(user_message(m, tasks, fb, False)) for m in lean_set.MAILS) / len(lean_set.MAILS)
        b = sum(len(user_message(m, tasks, fb, True)) for m in lean_set.MAILS) / len(lean_set.MAILS)
        cost = []
        for model, (pin, pout) in PRICES.items():
            f = lambda ch: (ch / CHARS_PER_TOKEN * pin + OUT_TOKENS * pout) / 1e6 * INR * MAILS_A_MONTH
            cost.append(f"{f(a):.0f} -> {f(b):.0f}")
        print(f"{n:>10} {a:>12.0f} {b:>11.0f} {100 * (1 - b / a):>5.0f}%   " + " | ".join(cost))
    print()
    tasks = lean_set.tasks(60)
    dups = [m for m in lean_set.MAILS if m["dup"] is not None]
    for k in (3, 5, 8, 12):
        hit = [m for m in dups if f"t{m['dup']}" in {t["id"] for t in lean.shortlist(m, tasks, k)}]
        hard = [m for m in dups if m["hard"]]
        hh = [m for m in hit if m["hard"]]
        size = sum(len(lean.shortlist(m, tasks, k)) for m in lean_set.MAILS) / len(lean_set.MAILS)
        print(f"short list of {k:>2}: holds the right task for {len(hit)}/{len(dups)} mails that have one "
              f"(hard ones {len(hh)}/{len(hard)}); tasks sent per mail on average {size:.1f} of 60")
    miss = [m["subject"] for m in dups if f"t{m['dup']}" not in {t["id"] for t in lean.shortlist(m, tasks, 8)}]
    print("missed at 8:", miss or "none")
    none = [m for m in lean_set.MAILS if m["dup"] is None]
    print(f"mails with no task behind them: {sum(len(lean.shortlist(m, tasks, 8)) for m in none) / len(none):.1f} tasks sent on average (today 60)")


if __name__ == "__main__":
    main()
