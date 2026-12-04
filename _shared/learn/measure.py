"""Measure `learn.rank` on a made-up history (learn/madeup.py): train on the first weeks, test on
the held-out last weeks, one day at a time. On each test day the ranking only knows outcomes that
were known before that day began.

    cd _shared && python -m learn.measure [--seeds 5] [--weeks 12] [--test-weeks 4]

"Today's order" = the homepage's order: agent number, then urgent first, then time.
"""
from __future__ import annotations

import argparse
import json
from datetime import timedelta

from . import madeup as M
from . import rank as R
from . import stats as S

AGENT_NUM = {"guardian": 1, "placement": 2, "academic": 3, "equity": 4}
TOP = 12                    # the homepage shows at most 12
FIRST = 5


def todays_order(items: list[dict], newest_first: bool = False) -> list[dict]:
    if newest_first:
        return sorted(items, key=lambda e: e["ts"], reverse=True)
    return sorted(items, key=lambda e: (AGENT_NUM.get(e["agent"], 9), 0 if e.get("priority") in ("high", "P1") else 1,
                                        e["ts"]))


def _pairs(order: list[dict], final: dict, only: str = "") -> tuple[int, int]:
    """(pairs where the acted-on item is above the ignored one, all such pairs). `only`: titles that start so."""
    good = tot = 0
    order = [e for e in order if e["title"].startswith(only)]
    for i, a in enumerate(order):
        for b in order[i + 1:]:
            oa, ob = final.get(a["id"]), final.get(b["id"])
            if not oa or not ob or (oa == "acted") == (ob == "acted"):
                continue
            tot += 1
            good += oa == "acted"
    return good, tot


def run(seed: int = 1, weeks: int = 12, test_weeks: int = 4, pattern: bool = True, with_group: bool = False,
        shift_day: int | None = None, newest_first: bool = False) -> dict:
    days = weeks * 7
    evs, _ = M.history(days, seed, pattern, with_group, shift_day)
    end = M.START + timedelta(days=days + 3)
    by_ref: dict[str, list[dict]] = {}
    for x in evs:
        if x.get("ref"):
            by_ref.setdefault(x["ref"], []).append(x)
    pings = [e for e in evs if S.is_ping(e)]
    final = {e["id"]: R.outcome(e, by_ref, end)[0] for e in pings}
    out = {"days": 0, "items": 0, "known": 0, "acted": 0, "pairs": 0, "base_pairs": 0, "learn_pairs": 0,
           "base_pos": 0.0, "learn_pos": 0.0, "base_first": 0, "learn_first": 0, "first_slots": 0,
           "must_see": 0, "must_see_lower": 0, "must_see_out": 0, "nofloor_lower": 0, "nofloor_out": 0,
           "role_pairs": 0, "base_role": 0, "learn_role": 0, "quiet": 0, "quiet_acted": 0, "ignored": 0, "moved_lower": 0, "moved_higher": 0, "notes": []}
    for d in range(days - test_weeks * 7, days):
        now = M.START + timedelta(days=d)
        today = [e for e in pings if now <= S.parse(e["ts"]) < now + timedelta(days=1)]
        if not today:
            continue
        base = todays_order(today, newest_first)
        model = R.build(evs, now)
        learn = R.rank(base, model, now)
        free = R.rank(base, model, now, floor=False)
        out["days"] += 1
        out["items"] += len(base)
        g, t = _pairs(base, final)
        out["base_pairs"] += g
        out["pairs"] += t
        out["learn_pairs"] += _pairs(learn, final)[0]
        g, t = _pairs(base, final, "New role")
        out["base_role"] += g
        out["role_pairs"] += t
        out["learn_role"] += _pairs(learn, final, "New role")[0]
        bpos = {e["id"]: i for i, e in enumerate(base)}
        lpos = {e["id"]: i for i, e in enumerate(learn)}
        fpos = {e["id"]: i for i, e in enumerate(free)}
        out["first_slots"] += min(FIRST, len(base))
        out["base_first"] += sum(1 for e in base[:FIRST] if final[e["id"]] == "acted")
        out["learn_first"] += sum(1 for e in learn[:FIRST] if final[e["id"]] == "acted")
        for e in learn:
            i, ln, o = e["id"], e["learned"], final[e["id"]]
            if o:
                out["known"] += 1
            if o == "acted":
                out["acted"] += 1
                out["base_pos"] += bpos[i] + 1
                out["learn_pos"] += lpos[i] + 1
            elif o:
                out["ignored"] += 1
            if ln["must_see"]:
                out["must_see"] += 1
                out["must_see_lower"] += lpos[i] > bpos[i]
                out["must_see_out"] += bpos[i] < TOP <= lpos[i]
                out["nofloor_lower"] += fpos[i] > bpos[i]
                out["nofloor_out"] += bpos[i] < TOP <= fpos[i]
            if ln["quiet"]:
                out["quiet"] += 1
                out["quiet_acted"] += o == "acted"
            out["moved_lower"] += ln["move"] == "lower"
            out["moved_higher"] += ln["move"] == "higher"
            if ln["note"] and len(out["notes"]) < 400:
                out["notes"].append(ln["note"])
    a = out["acted"] or 1
    out["base_pair_share"] = round(out["base_pairs"] / (out["pairs"] or 1), 3)
    out["learn_pair_share"] = round(out["learn_pairs"] / (out["pairs"] or 1), 3)
    out["base_pos"] = round(out["base_pos"] / a, 2)
    out["learn_pos"] = round(out["learn_pos"] / a, 2)
    out["per_day"] = round(out["items"] / (out["days"] or 1), 1)
    return out


def average(rs: list[dict]) -> dict:
    keys = [k for k, v in rs[0].items() if isinstance(v, (int, float))]
    tot = {k: sum(r[k] for r in rs) for k in keys}
    n = len(rs)
    return {"seeds": n, "per_day": round(tot["per_day"] / n, 1),
            "pair_share": (round(tot["base_pairs"] / max(1, tot["pairs"]), 3), round(tot["learn_pairs"] / max(1, tot["pairs"]), 3)),
            "pair_share_range": (min(r["learn_pair_share"] - r["base_pair_share"] for r in rs),
                                 max(r["learn_pair_share"] - r["base_pair_share"] for r in rs)),
            "acted_pos": (round(tot["base_pos"] / n, 2), round(tot["learn_pos"] / n, 2)),
            "first5_acted": (round(tot["base_first"] / max(1, tot["first_slots"]), 3),
                             round(tot["learn_first"] / max(1, tot["first_slots"]), 3)),
            "new_roles": (round(tot["base_role"] / max(1, tot["role_pairs"]), 3),
                          round(tot["learn_role"] / max(1, tot["role_pairs"]), 3), tot["role_pairs"]),
            "must_see": tot["must_see"], "must_see_lower": tot["must_see_lower"], "must_see_out": tot["must_see_out"],
            "nofloor_lower": tot["nofloor_lower"], "nofloor_out": tot["nofloor_out"],
            "quiet": tot["quiet"], "quiet_acted": tot["quiet_acted"], "ignored": tot["ignored"],
            "known": tot["known"], "items": tot["items"],
            "moved_lower": tot["moved_lower"], "moved_higher": tot["moved_higher"]}


def shift(seed: int = 1, weeks: int = 12, shift_week: int = 8) -> list[tuple[int, float]]:
    """After he starts acting on mail he used to ignore: [(days since the change, share of that mail
    still shown lower)] in 7-day steps."""
    days, sd = weeks * 7, shift_week * 7
    evs, _ = M.history(days, seed, True, False, sd)
    out = []
    for w in range((days - sd) // 7):
        low = n = 0
        for d in range(sd + w * 7, sd + w * 7 + 7):
            now = M.START + timedelta(days=d)
            model = R.build(evs, now)
            for e in evs:
                if S.is_ping(e) and M.SHIFT_ORG in e["title"] and now <= S.parse(e["ts"]) < now + timedelta(days=1):
                    n += 1
                    low += R.score(e, model, now)["delta"] <= -R.MOVE
        out.append((w * 7, round(low / n, 2) if n else None))
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m learn.measure")
    ap.add_argument("--seeds", type=int, default=5)
    ap.add_argument("--weeks", type=int, default=12)
    ap.add_argument("--test-weeks", type=int, default=4)
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    seeds = range(1, a.seeds + 1)
    res = {}
    for name, kw in (("habits, today's ledger fields", {}),
                     ("habits, with the extra group field", {"with_group": True}),
                     ("habits, against newest-first order", {"newest_first": True}),
                     ("control: no habits to learn", {"pattern": False})):
        res[name] = average([run(s, a.weeks, a.test_weeks, **kw) for s in seeds])
    res["after a changed habit"] = shift(1, a.weeks)
    if a.json:
        print(json.dumps(res, indent=1))
        return 0
    for name, r in res.items():
        if isinstance(r, list):
            print(f"\n{name} (share of that mail still shown lower, by days since the change): {r}")
            continue
        print(f"\n{name} ({r['seeds']} made-up histories, {r['per_day']} pings a day, {r['known']} of {r['items']} with a known outcome)")
        print(f"  acted-on above ignored, share of pairs: {r['pair_share'][0]:.1%} -> {r['pair_share'][1]:.1%}"
              f"  (change per history {r['pair_share_range'][0]:+.3f} to {r['pair_share_range'][1]:+.3f})")
        print(f"  average place of an acted-on item:      {r['acted_pos'][0]} -> {r['acted_pos'][1]}")
        print(f"  acted-on share of the first five shown: {r['first5_acted'][0]:.1%} -> {r['first5_acted'][1]:.1%}")
        print(f"  the same, new-role pings only:          {r['new_roles'][0]:.1%} -> {r['new_roles'][1]:.1%}  ({r['new_roles'][2]} pairs)")
        print(f"  must-see items: {r['must_see']}; placed lower: {r['must_see_lower']}; pushed out of the first {TOP}: {r['must_see_out']}"
              f"  (without the floor: {r['nofloor_lower']} lower, {r['nofloor_out']} pushed out)")
        print(f"  marked quiet: {r['quiet']} pings ({r['ignored']} were ignored in all); he acted on {r['quiet_acted']} of the marked ones")
        print(f"  items moved lower / higher with a line: {r['moved_lower']} / {r['moved_higher']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
