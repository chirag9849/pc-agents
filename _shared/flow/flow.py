"""Flow counters for the flow watchdog (ambition lab, 2026-12-03). OFF by default.

An agent calls `flow.tick("guardian", "judged")` each time something passes a stage of its work
(mail read, mail judged, rated important, headline judged, ...). The Orchestrator's supervisor then
compares today's counts with what is normal (see watch.py) and opens one incident when the flow
has stopped or collapsed while the service itself still answers.

ON by default (owner's two-week trial, 2026-12-04). To turn it off, create `_shared/flow/data/config.json`
containing {"enabled": false} (delete the file to turn it back on). Only a literal false switches it off.
`tick` never raises: a counter must never break an agent. Under unittest nothing is ever written to the
real data folder (tests patch DATA).
Lines go to `_shared/flow/data/flow.jsonl` (git-ignored): {"at", "a", "s", "p", "n"}. Counts only:
never a subject, a sender, a headline or a ticker."""
from __future__ import annotations

import json
import os
import sys
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"
CONFIG = DATA / "config.json"
LOG = DATA / "flow.jsonl"
ALARMS = DATA / "alarms.jsonl"          # every warning: opened / closed / marked real or false (trial review)
_REAL_DATA = DATA
TZ = ZoneInfo("Asia/Kolkata")
KEEP_DAYS = 35
_lock = threading.Lock()
_cache = {"at": 0.0, "cfg": {}}


def config(fresh: bool = False) -> dict:
    """The settings file, read at most every 30 s. Missing or broken = {} = the default = ON."""
    if fresh or time.time() - _cache["at"] > 30:
        try:
            c = json.loads(CONFIG.read_text(encoding="utf-8-sig"))   # utf-8-sig: a byte-order mark never hides the switch
            _cache["cfg"] = c if isinstance(c, dict) else {}
        except (OSError, ValueError):
            _cache["cfg"] = {}
        _cache["at"] = time.time()
    return _cache["cfg"]


def enabled() -> bool:
    return config().get("enabled") is not False


def live() -> bool:
    """On, and not a unittest run pointed at the real data folder."""
    return enabled() and not ("unittest" in sys.modules and DATA == _REAL_DATA)


def tick(agent: str, stage: str, n: int = 1, part: str = "", at: datetime | None = None) -> None:
    """Count `n` things passing `stage` of `agent` (`part` = a market, a call name...). Off = nothing."""
    try:
        if not live() or not n or n < 0:
            return
        row = {"at": (at or datetime.now(TZ)).isoformat(timespec="seconds"), "a": agent, "s": stage, "n": int(n)}
        if part:
            row["p"] = str(part)[:40]
        with _lock:
            DATA.mkdir(exist_ok=True)
            with open(LOG, "a", encoding="utf-8") as f:
                f.write(json.dumps(row) + "\n")
    except Exception:                       # noqa: BLE001  never the agent's problem
        pass


def alarm_event(ev: str, **fields) -> None:
    """One line in alarms.jsonl: {"at", "ev": open|close|mark, "id", ...}. Counts and rule names only. Never raises."""
    try:
        if not live():
            return
        row = {"at": datetime.now(TZ).isoformat(timespec="seconds"), "ev": ev, **fields}
        with _lock:
            DATA.mkdir(exist_ok=True)
            with open(ALARMS, "a", encoding="utf-8") as f:
                f.write(json.dumps(row) + "\n")
    except Exception:                       # noqa: BLE001
        pass


def trim_lines(path: Path, keep: int = 5000) -> int:
    """Keep only the newest `keep` lines of a small log. Returns lines dropped. Never raises."""
    try:
        with _lock:
            lines = Path(path).read_text(encoding="utf-8").splitlines(keepends=True)
            if len(lines) <= keep:
                return 0
            tmp = Path(path).with_suffix(".tmp")
            tmp.write_text("".join(lines[-keep:]), encoding="utf-8")
            os.replace(tmp, path)
            return len(lines) - keep
    except Exception:                       # noqa: BLE001
        return 0


def alarm_rows(path: Path | None = None) -> list[dict]:
    out = []
    try:
        with open(path or ALARMS, encoding="utf-8") as f:
            for line in f:
                try:
                    out.append(json.loads(line))
                except ValueError:
                    continue
    except OSError:
        pass
    return out


def rows(path: Path | None = None) -> list[dict]:
    out = []
    try:
        with open(path or LOG, encoding="utf-8") as f:
            for line in f:
                try:
                    r = json.loads(line)
                    r["t"] = datetime.fromisoformat(r["at"])
                    out.append(r)
                except (ValueError, KeyError, TypeError):
                    continue
    except OSError:
        pass
    return out


def prune(now: datetime | None = None, keep_days: int = KEEP_DAYS) -> int:
    """Drop lines older than keep_days (the supervisor calls it once a day). Returns lines dropped."""
    now = now or datetime.now(TZ)
    cut = now - timedelta(days=keep_days)
    with _lock:
        rs = rows()
        keep = [r for r in rs if r["t"] >= cut]
        if len(keep) == len(rs):
            return 0
        tmp = LOG.with_suffix(".tmp")
        with open(tmp, "w", encoding="utf-8") as f:
            for r in keep:
                f.write(json.dumps({k: v for k, v in r.items() if k != "t"}) + "\n")
        os.replace(tmp, LOG)
        return len(rs) - len(keep)
