"""Real 7-day history into the shared ledger (origin "backfill"), idempotent: it replaces only
the equity agent's own backfill lines. Digests use real Yahoo closes; pings use real RSS
headlines Claude judges material (max 2 a day per market). Nothing is sent anywhere."""
from __future__ import annotations

import json
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from . import core
from .core import ledger


def run(days: int = 7) -> dict:
    c, t = core.cfg(), core.now()
    lines: list[dict] = []
    for key, mk in c["markets"].items():
        tz = ZoneInfo(mk["tz"])
        today = t.astimezone(tz).date()
        start = today - timedelta(days=days)
        h, mi = map(int, mk["report"].split(":"))
        bch = core.chart(mk["benchmark"]["symbol"])
        charts = {s["symbol"]: core.chart(s["yahoo"]) for s in mk["stocks"]}
        trading = sorted({d for d, _ in (bch or {}).get("closes", []) if start.isoformat() <= d < today.isoformat()})
        for d in trading:
            ts = datetime.fromisoformat(d).replace(hour=h, minute=mi, tzinfo=tz)
            bm = core.moves(bch, upto=d)
            mv = {s["symbol"]: core.moves(charts[s["symbol"]], upto=d) for s in mk["stocks"]}
            mv = {k: v for k, v in mv.items() if v.get("last_date") == d}
            if not mv:
                continue
            top = max(mv.items(), key=lambda kv: abs(kv[1]["chg_pct"] or 0))
            title = (f"{mk['name']} close {d}: {mk['benchmark']['name']} {core._p(bm['chg_pct'])}, "
                     f"top mover {top[0]} {core._p(top[1]['chg_pct'])}")
            detail = (f"{mk['benchmark']['name']} {bm['last']} ({core._p(bm['chg_pct'])}) · " +
                      " · ".join(f"{k} {v['last']} ({core._p(v['chg_pct'])})" for k, v in mv.items()))
            lines.append(_ev(ts, "digest", title, detail, ["popup", "email"], f"equity:brief:{key}:{d}"))
        # news pings
        items = []
        for s in mk["stocks"]:
            for n in core.rss(s["query"], mk["rss"], limit=40):
                at = datetime.fromisoformat(n["at"])
                if start.isoformat() <= at.astimezone(tz).date().isoformat() < today.isoformat():
                    items.append({**n, "symbol": s["symbol"], "company": s["name"]})
        per_stock: dict[str, list] = {}
        for i in items:                                     # cost cap: newest 8 per stock
            per_stock.setdefault(i["symbol"], [])
            if len(per_stock[i["symbol"]]) < 8:
                per_stock[i["symbol"]].append(i)
        items = [i for v in per_stock.values() for i in v]
        verdicts = core.judge(items)
        by_day: dict[str, list] = {}
        for i in items:
            v = verdicts.get(i["id"])
            if v and v["material"]:
                by_day.setdefault(i["at"][:10], []).append((i, v))
        for d, lst in by_day.items():
            lst.sort(key=lambda iv: (not iv[1]["big"], iv[0]["at"]))
            seen = set()
            for i, v in [iv for iv in lst if not (iv[0]["title"] in seen or seen.add(iv[0]["title"]))][:2]:
                ts = datetime.fromisoformat(i["at"])
                lines.append(_ev(ts, "ping", f"{i['symbol']}: {i['title']}",
                                 f"{v['impact'].capitalize()}: {v['why']} ({i['source']})",
                                 ["popup", "phone"], f"equity:news:{i['id']}"))
    lines = [e for e in lines if e["ts"] <= core.iso(t)]
    with ledger._file_lock():
        keep = []
        if ledger.EVENTS.exists():
            for ln in ledger.EVENTS.read_text(encoding="utf-8").splitlines():
                try:
                    e = json.loads(ln)
                except json.JSONDecodeError:
                    keep.append(ln)
                    continue
                if not (e.get("agent") == "equity" and e.get("origin") == "backfill"):
                    keep.append(ln)
        keep += [json.dumps(e, ensure_ascii=False) for e in lines]
        tmp = ledger.EVENTS.with_suffix(".tmp")
        tmp.write_text("\n".join(keep) + "\n", encoding="utf-8")
        tmp.replace(ledger.EVENTS)
    for d in sorted({e["ts"][:10] for e in lines}):
        ledger.render_day(d)
    n = {"digest": sum(e["kind"] == "digest" for e in lines), "ping": sum(e["kind"] == "ping" for e in lines)}
    return {"written": len(lines), **n}


def _ev(ts, kind, title, detail, channels, ref) -> dict:
    import uuid
    return {"id": uuid.uuid4().hex[:12], "ts": core.iso(ts), "agent": "equity", "kind": kind, "title": title,
            "detail": detail, "channels": channels, "outcome": "", "ref": ref, "span": None, "origin": "backfill"}
