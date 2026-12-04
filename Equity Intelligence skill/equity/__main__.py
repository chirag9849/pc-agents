"""python -m equity once | run | backfill [--days 7]"""
import json
import logging
import sys

from . import core

cmd = sys.argv[1] if len(sys.argv) > 1 else "once"
if cmd == "run":
    from .server import serve
    serve()
elif cmd == "backfill":
    raise SystemExit("Refused: the owner asked for real activity only (2026-11-20). History generators are off; see the author's notes.")
elif cmd == "_backfill_disabled":
    logging.basicConfig(level=logging.INFO)
    from .backfill import run
    days = int(sys.argv[sys.argv.index("--days") + 1]) if "--days" in sys.argv else 7
    print(json.dumps(run(days)))
else:
    logging.basicConfig(level=logging.INFO)
    # `once` records what it sees as already handled but sends no pings (no burst on a first run)
    st = core.refresh(live_pings="--ping" in sys.argv)
    for k, m in st["markets"].items():
        print(k, m["benchmark"]["name"], m["benchmark"]["last"], [(s["symbol"], s["last"], s["chg_pct"]) for s in m["stocks"]])
    print("pings:", len(st["pings"]))
