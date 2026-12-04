"""python -m orchestrator run | overview | backfill [--from D --until D --force] | history [--from D --until D --refetch] [--port N]"""
import argparse
import json
import logging
import sys
from datetime import date, datetime, timedelta

from . import PORT, ROOT, ledger


def main(argv=None):
    ap = argparse.ArgumentParser(prog="orchestrator")
    ap.add_argument("cmd", choices=["run", "overview", "backfill", "history"])
    ap.add_argument("--port", type=int, default=PORT)
    ap.add_argument("--from", dest="start")
    ap.add_argument("--until")
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--refetch", action="store_true")
    a = ap.parse_args(argv)
    if a.cmd in ("backfill", "history"):
        print("Refused: the owner asked for real activity only (2026-11-20). History generators are off; see the author's notes.")
        return
    if a.cmd == "run":
        (ROOT / "data").mkdir(exist_ok=True)
        logging.basicConfig(filename=str(ROOT / "data" / "orchestrator.log"), level=logging.INFO,
                            format="%(asctime)s %(levelname)s %(message)s")
        from .server import serve
        serve(a.port)
    elif a.cmd == "overview":
        from .overview import build
        sys.stdout.reconfigure(encoding="utf-8")
        print(json.dumps(build(), indent=1, ensure_ascii=False))
    elif a.cmd == "history":
        from . import history
        sys.stdout.reconfigure(encoding="utf-8")
        start = date.fromisoformat(a.start or "2026-10-22")
        end = date.fromisoformat((a.until or "2026-11-18")[:10])
        print(json.dumps(history.run(start, end, a.refetch), indent=1))
        print(history.table(start, end + timedelta(days=1)))
    else:
        from . import backfill
        today = datetime.now(ledger.TZ).date()
        start = date.fromisoformat(a.start) if a.start else today - timedelta(days=6)
        end = date.fromisoformat(a.until[:10]) if a.until else today
        until = datetime.fromisoformat(a.until).replace(tzinfo=ledger.TZ) if a.until and "T" in a.until \
            else datetime(end.year, end.month, end.day, 23, 0, tzinfo=ledger.TZ)
        print(json.dumps(backfill.run(start, end, until, a.force), indent=1))


if __name__ == "__main__":
    main()
