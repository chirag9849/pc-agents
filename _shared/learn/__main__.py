"""python -m learn stats [--days N] | propose | list | approve <id> | reject <id> | weekly"""
from __future__ import annotations

import argparse
import json
import logging
import sys
import urllib.request
from datetime import datetime

from . import apply as A
from . import propose as P
from . import stats as S

HUB = "http://127.0.0.1:8781/api/agent/notify"
SITE = "https://your-site.example/"
LOG = S.HERE / "learn.log"


def _out(s: str = "") -> None:
    if sys.stdout is not None:                       # pythonw has no console
        try:
            print(s)
        except UnicodeEncodeError:
            print(s.encode("ascii", "replace").decode())


def show(p: dict) -> str:
    code = " (needs code)" if p.get("needs_code") else ""
    return f"{p['id']}  [{p['status']}]  {p['title']}{code}\n      {p['why']}\n      change: {A.describe(p['change'])}"


def cmd_propose(use_claude: bool = True) -> dict:
    r = P.run(use_claude=use_claude)
    if r["new"]:
        _out(f"{len(r['new'])} new suggestion(s):")
        for p in r["new"]:
            _out(show(p))
    if r["updated"]:
        _out(f"{len(r['updated'])} pending suggestion(s) got fresh numbers: " + ", ".join(p["id"] for p in r["updated"]))
    if not r["new"] and not r["updated"]:
        _out("No suggestions. " + P.why_none(r["stats"]))
    if r["pending"]:
        _out(f"\nWaiting for you: {len(r['pending'])}. Approve or reject with: python -m learn approve <id> / reject <id>")
    return r


def notify(new: list[dict], pending: int, now: datetime) -> dict:
    """ONE ping through the Guardian hub; key/ref stable per ISO week so a re-run never sends twice."""
    y, w, _ = now.isocalendar()
    key = f"learn:{y}-W{w:02d}"
    n = len(new)
    title = f"{n} suggestion{'s' * (n != 1)} from this week"
    first = new[0]["title"] + (f" (+{n - 1} more)" if n > 1 else "")
    body = f"{first}\n{pending} waiting. Approve or reject on the PC: python -m learn list"
    payload = {"agent": "orchestrator", "key": key, "ref": key, "tag": "Suggestions", "title": title,
               "body": body, "link": SITE, "urgent": False, "deliver": "both"}
    try:
        req = urllib.request.Request(HUB, data=json.dumps(payload).encode(), method="POST",
                                     headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=15) as r:
            return json.loads(r.read().decode() or "{}")
    except (OSError, ValueError) as e:
        return {"ok": False, "error": str(e)[:200]}


def cmd_weekly() -> int:
    logging.basicConfig(filename=LOG, level=logging.INFO, format="%(asctime)s %(message)s", encoding="utf-8")
    now = datetime.now(S.TZ)
    r = P.run(now=now)
    msg = f"weekly: {len(r['new'])} new, {len(r['pending'])} pending, {r['stats']['total']['pings']} pings in 28 days"
    if r["new"]:
        res = notify(r["new"], len(r["pending"]), now)
        msg += f"; ping: {res}"
    else:
        msg += "; no ping. " + P.why_none(r["stats"])
    logging.info(msg)
    _out(msg)
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m learn", description="Learn from which pings the owner handles.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("stats", help="pings, share handled, median minutes to handle, open > 24 h")
    s.add_argument("--days", type=float, default=None, help="only the last N days (default: all live data)")
    s.add_argument("--json", action="store_true")
    p = sub.add_parser("propose", help="rule-based setting changes from the stats (nothing is applied)")
    p.add_argument("--no-claude", action="store_true", help="word them without the Haiku call")
    sub.add_parser("list", help="every suggestion and its status")
    for v in ("approve", "reject"):
        x = sub.add_parser(v)
        x.add_argument("id")
    sub.add_parser("weekly", help="propose, and ping once if there is anything new")
    sub.add_parser("rank", help="read-only: what the learned ranking would show lower or higher, and why")
    a = ap.parse_args(argv)
    if a.cmd == "stats":
        st = S.compute(None, None, a.days)
        if a.json:
            _out(json.dumps({k: v for k, v in st.items() if k != "rows"}, indent=2, default=str))
        else:
            _out(S.report(st))
        return 0
    if a.cmd == "propose":
        cmd_propose(not a.no_claude)
        return 0
    if a.cmd == "list":
        ps = P.load()["proposals"]
        _out("\n".join(show(p) for p in ps) if ps else "No suggestions yet.")
        return 0
    if a.cmd in ("approve", "reject"):
        r = A.decide(a.id, "approved" if a.cmd == "approve" else "rejected")
        _out(r.get("message") or r.get("error"))
        return 0 if r["ok"] else 1
    if a.cmd == "rank":
        from . import rank as R
        _out(R.explain())
        return 0
    if a.cmd == "weekly":
        return cmd_weekly()
    return 2


if __name__ == "__main__":
    sys.exit(main())
