"""python -m equity once | run | backfill [--days 7]
python -m equity --check-asset-sources [SYMBOL ...] [--text]    free: tries every page the asset cases rest on, once
python -m equity --try-asset-case SYMBOL      PAID (about US$0.10 at most, inside the monthly limit): one read, printed, not saved"""
import json
import logging
import sys

from . import core

cmd = sys.argv[1] if len(sys.argv) > 1 else "once"
if cmd == "run":
    from .server import serve
    serve()
elif cmd == "--check-asset-sources":
    from . import asset_sources, assets
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")      # a Windows console that is not UTF-8
    try:
        listed = assets.settings()["list"]
    except (OSError, ValueError):
        listed = assets.DEFAULT_LIST                                    # no config.json yet
    want = [x.upper() for x in sys.argv[2:] if not x.startswith("-")]
    asset_sources.check([a for a in listed if not want or a["symbol"] in want], dump="--text" in sys.argv)
elif cmd == "--try-asset-case":
    from . import asset_case, assets
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    asset_case.trial(sys.argv[2].upper() if len(sys.argv) > 2 else "", assets.settings())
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
