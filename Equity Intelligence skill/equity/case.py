"""The strength of a case (design note, messages 329 to 332): one weighted score out of 100, from facts on record.

CODE adds it up; no model is ever asked. It says how strong the case is, never the chance of making money: the chance is
one separate, sober line that does not move with the score. Two kinds of card use it:
  company()   a company, from equity/company_facts.json (official figures, a source on each) and today's price
  asset()     an index fund, gold, silver or a REIT, from equity/asset_facts.json, the live price block and the research case
The word follows the number's band (BANDS), so the two can never disagree. A bank, a utility, gold and silver have no
number; nor has a company whose accounts are under investigation, or one with too little on record.
Rules that never bend: a thing not known earns no marks and is named; a failed must-pass check holds the score in the
Reduce band and is named first; a price above the worth lowers the most the score can be; old facts hold it back, and very
old ones give no signal; a price rule alone never makes a buy signal; broker targets are never
read here, and a research lean never makes a Reduce or a Sell by itself.

The weights and pass marks are the tables below, and nowhere else.

    python -m equity.case import DIR     check fact sheets (DIR/*.json) and put the good ones into company_facts.json
    python -m equity.case show           every company's score, signal and deciding check (no network)
"""
from __future__ import annotations

import hashlib
import json
import logging
import math
import re
import sys
from datetime import date, datetime
from pathlib import Path

log = logging.getLogger("equity.case")
FACTS = Path(__file__).with_name("company_facts.json")
ASSET_FACTS = Path(__file__).with_name("asset_facts.json")

# ---------------------------------------------------------------------------------------------- the tables
# id: (weight, name on the page, what it asks, must pass). Weights: DESIGN of 22 Dec 2026, from the past test and the studies.
COMPANY = {
    "quality": (20, "What it earns on its money", "Does it earn a high return on the money it uses, year after year?", True),
    "debt": (15, "Its debt", "Can it carry what it owes, set against a year's profit before interest and tax, and its interest bill?", True),
    "worth": (14, "Price against its worth", "Is the price below what the company looks worth?", False),
    "cash": (13, "Its cash", "Does its profit arrive as cash, and is some left over after all spending?", True),
    "shares": (12, "New shares", "Does it avoid issuing new shares, which make each old share worth less?", False),
    "problem": (10, "Open problem", "Is there a serious problem now, and is it the kind that passes?", False),
    "growth": (6, "Its expansion", "Is it growing without piling up factories, stock and purchases?", False),
    "forecasts": (5, "Profit forecasts", "Have analysts kept their profit forecasts over the last 3 months?", False),
    "falling": (5, "Recent price", "Has it gone 3 months without a new 12-month low?", False)}
# the answer to each check, read after its name: (full marks, half marks, none). A check can give its own words instead.
VERDICT = {"quality": ("a lot", "a fair amount", "too little"), "debt": ("easy to carry", "bearable", "too heavy"), "worth": ("well below", "below", "above"),
           "cash": ("profit arrives as cash", "most profit arrives as cash", "too little profit arrives as cash"), "shares": ("none to speak of", "a few", "many"),
           "problem": ("none found", "mostly solved", "not solved yet"), "growth": ("under control", "fast", "too fast"), "forecasts": ("not cut", "cut a little", "cut"),
           "falling": ("no longer falling", "calm for a month", "still falling"),
           "broad": ("over many companies", "not very wide", "too narrow"), "record": ("good", "mixed", "weak"), "cost": ("low", "middling", "high"),
           "close": ("close to its value", "near its value", "away from its value"), "price": ("cheap", "about usual", "not cheap"), "now": ("for it", "mixed", "against it"),
           "lead": ("ahead", "level", "behind"), "spread": ("holds up", "often holds up", "falls too"), "rates": ("help it", "help a little", "work against it"),
           "buyers": ("still buying", "buying as usual", "buying less"), "calm": ("small", "large", "very large"), "supply": ("short", "about even", "plenty"),
           "demand": ("growing", "flat", "shrinking"), "yield": ("clearly higher", "a little higher", "lower"), "payout": ("growing", "about flat", "shrinking"),
           "full": ("full", "nearly full", "too empty"), "fixed": ("mostly fixed", "partly fixed", "mostly moves")}
BLOCKERS = {                            # any one of these is a failed must-pass check
    "accounts_in_doubt": "Its accounts are in doubt",
    "loss_with_cash_burn": "It loses money and burns cash",
    "shares_up_10pct": "It issued over 10% new shares in a year",
    "promoter_pledge": "Its main owners have pledged too many of their shares for loans"}
TAGS = {"quality": "Low return on its money", "debt": "Too much debt", "cash": "Too little cash", "accounts_in_doubt": "Accounts in doubt",
        "loss_with_cash_burn": "Loses money and burns cash", "shares_up_10pct": "Many new shares", "promoter_pledge": "Owners pledged shares"}   # beside the name in the list
SAY = {"quality": "it earns too little on the money it uses", "debt": "its debt is too heavy", "cash": "too little of its profit is cash it can keep",
       "accounts_in_doubt": "its accounts are in doubt", "loss_with_cash_burn": "it loses money and burns cash", "shares_up_10pct": "it issued many new shares",
       "promoter_pledge": "its main owners pledged too many of their shares"}
NOTHING_LEFT = "no cash was left over in"      # the words c_cash uses for this kind of failure
SPENDING, TAGS_SPENDING, OVERSPENDS = "it is spending more than it brings in", "Spends more than it brings in", "Spends too much"
SHORT_TAG = {"quality": "Return a little too low", "debt": "Debt a little too high", "cash": "Cash a little too low"}
BLOCKER_ASK = {"accounts_in_doubt": "whether its accounts can be trusted", "loss_with_cash_burn": "whether it loses money and burns cash",
               "shares_up_10pct": "whether it issued many new shares", "promoter_pledge": "whether its main owners pledged too many shares"}
# One rule for every company and fund (22 Dec 2026): the word follows the number's band, so the two can never disagree.
BANDS = ((85, "Buy"), (45, "Hold"), (20, "Reduce"), (0, "Sell"))
FAIL_CAP, WRONG_CAP, UNKNOWN_CAP, ALONE_CAP, BUY_AT, ONE_CAP = 44, 19, 64, 84, 85, 64
RULES = "2026-12-22 round 9"            # goes into the log with every score, so a change of ours is never told as a change of the company
NEEDS = "two failed key checks, one of the two strongest warnings, or an open inquiry into its accounts"
HARD = ("loss_with_cash_burn", "shares_up_10pct")      # the two warnings strong enough alone: 20 and 29 of 100 three-year periods ahead of the market
# FAIL_CAP: one of the HARD warnings, or two failed must-pass checks. ONE_CAP: a single failed one: "keep it, don't add"
# (round 5: our own data supports not adding, not selling). A failure just short of the bar counts as half, never as one of two.
# WRONG_CAP: a past figure was wrong, or the auditor left or refused. UNKNOWN_CAP: a must-pass check or the price cannot be judged. ALONE_CAP: one company alone, until it passes every gate of the rare chance.
STALE_DAYS, TOO_OLD = 130, 200          # facts this many days past the result they rest on are old; from the second on: no signal
CRASH = 15.0                            # percent: when the index itself is down this much, no single company is a rare chance
FALL = (30.0, 60.0)                     # a rare chance: this far below the 12-month high
WORSE = 15.0                            # and this many points worse than its index
OVER_GOOD = 1.10                        # the good case is a rough estimate: a price counts as above it only from 10% over
BAD_FLOOR = 0.85                        # and the bad case is worth at least this share of the price
NEED, NEED_UNSURE = 30.0, 40.0          # percent below our fair price; the second when it is hard to judge
FLAT = 0.5                              # a share count up this little a year (percent) is flat: staff shares, not a sale of new ones
WINDOW = 5                              # full years behind "what it earns on its money", the same newest five for every company (round 6)
CLOSE, NUDGE = 10, 5                    # percent: a worth, or any other figure, this much off that turns the signal = it could easily change
EDGE = 2                                # and so is a score this many points from the next word
MEET = 0.97                             # a bad case from this share of the middle one on: the two sums meet, so the worth is not usable
USUAL = 0.05                            # a multiple this close to its average is the usual price
DEAR, TOO_DEAR = 1.25, 1.50             # a bank's or utility's price against its own past average: don't add; far above it. Never a Reduce: price alone is no reason to sell (round 7)
MAX_NAMES = 2                           # names in the rare chance block
# Court cases, inquiries and bills, one rule for every company (rounds 8 and 9): the part of the "Open problem" marks that
# each kind costs. What sellers, customers or shareholders claim costs nothing until a court awards money or it is agreed.
# Each bill counts once: a final or agreed one is money owed (`owed`, what is still to be paid, in the sheet's millions or
# crore) and comes off the worth (`worth.bills_off`); one still disputed or under appeal costs marks and stays in the worth.
LEGAL = {"settled": (0.0, "Settled"), "private": (0.0, "Private claim"), "inquiry": (0.25, "Open inquiry, no charge"),
         "case": (0.5, "Official case or disputed bill"), "criminal": (1.0, "Criminal charge")}
SMALL_CLAIM, BIG_CLAIM = 5.0, 50.0      # percent of a year's profit, the open official claims together: under the first they cost nothing, over the second all
LEGAL_RULE = ("How it counts, the same for every company: an official inquiry without a charge costs a quarter of the marks for \"Open problem\", an official case, or a bill "
              "set by a court or an office that is still disputed or under appeal, half, a criminal charge all. Claims under 5% of a year's profit cost nothing, over half a year's profit all. "
              "Private claims without an award cost nothing. A settled or final bill is money owed: it costs nothing here, and what is still to be paid comes off our fair price. Each bill counts once.")
# The yearly rate behind each fair price: 5 points above a safe government bond in the money the sums are in (US about 5%, India
# about 7%, 22 Dec 2026). One rule, two currencies: rupee sales also grow faster because prices rise faster (round 8).
RATES = {"USD": 10, "INR": 12}

# What the past says about a failed key check, from the past test of groups (test/RESULT.md). It shows only under a failed
# check and only when it points the same way; where our past figures disagree, the line says so and gives none (round 6).
SAMPLE = " A rough guide: US companies, and only 8 separate three-year periods."
PAST = "The past points the same way: "
CHANCE = {"loss_with_cash_burn": PAST + "since 2001 the least profitable fifth of companies beat the whole market over three years in 20 of 100 cases." + SAMPLE,
          "shares_up_10pct": PAST + "since 2001 the companies that issued the most new shares beat the whole market over three years in 29 of 100 cases." + SAMPLE,
          "quality": PAST + "by our estimate a company that fails this check beats the whole market over three years in about 34 to 42 of 100 cases." + SAMPLE,
          "debt": "We have no past figure of our own for debt and share prices. But heavy debt can end a company: in India about 25 of 100 borrowers with a weak rating (B) failed to pay within 3 years, against under 1 of 100 with a strong one (A). Source: CRISIL.",
          "cash": "The past gives no clear answer here: our newer figures and the older ones disagree.",
          "spending": "The past gives no clear answer here: we have no past figure for this exact check, and the closest ones disagree.",
          "failed": PAST + "by our estimate a company that fails a key check beats the whole market over three years in about 34 to 42 of 100 cases." + SAMPLE}
CHANCE_ORDER = (*HARD, "quality", "debt", "cash")
# A bank lends money it borrowed, and a price-regulated utility builds with borrowed money the regulator lets it earn back.
# The checks above do not fit them, so they get no figure out of 100: five figures that do fit give Hold or Reduce, never a Buy.
# A row: which figure, whether it decides alone, good, weak (on the numbers in its value; between the two = neither), and the
# words for good and not good. One weak figure that decides, or any two weak = Reduce. The utility's lines come from its
# sheet (set before its figures were looked up), the bank's are our own, 22 Dec 2026.
FIVE = {"lender": ("a bank", "banks", [
    (r"bad loans", True, lambda v, was: v[0] <= 2, lambda v, was: v[0] > 4, "few of its loans go bad", "more of its loans go bad than at a strong bank"),
    (r"cushion|core capital", True, lambda v, was: v[0] >= 14, lambda v, was: v[0] < 11, "its cushion of own money is thick", "its cushion of own money is thin"),
    (r"margin", False, lambda v, was: not was or v[0] >= was[0], lambda v, was: v[0] < 2, "it earns as much on its lending as before", "it earns less on its lending than before"),
    (r"deposits", False, lambda v, was: v[0] <= 90, lambda v, was: v[0] > 105, "it has room to lend more", "it has little room to lend more"),
    (r"borrowed money|borrowings", False, lambda v, was: v[0] <= 6, lambda v, was: v[0] > 8, "it does not lean too hard on borrowed money", "it leans hard on borrowed money"),   # a lender without deposits
    (r"return on assets|everything it holds", True, lambda v, was: v[0] >= 1.2, lambda v, was: v[0] < 0.6, "it earns well on what it holds", "it earns little on what it holds")]),
    "regulated": ("a power company", "power companies", [
    (r"regulated equity|owners' money in its plants", False, lambda v, was: v[0] >= 15.5, lambda v, was: v[0] < 13.5, "it earns more than the regulator's base return", "it earns less than the regulator's base return"),
    (r"debt to equity|debt against", False, lambda v, was: v[0] <= 2.33 and len(v) > 1 and v[1] >= 2.5, lambda v, was: v[0] > 2.33 or len(v) > 1 and v[1] < 1.5, "it uses less debt than the rules expect", "its debt is heavy even for a utility"),
    (r"ready to run", False, lambda v, was: v[0] >= 85, lambda v, was: v[0] < 83, "its plants run well", "its plants stand still too often"),
    (r"bills owed", False, lambda v, was: v[0] <= 45, lambda v, was: v[0] > 90, "its buyers pay on time", "its buyers pay late"),
    (r"dividend cover", False, lambda v, was: v[0] >= 1.5, lambda v, was: v[0] < 1, "its profit covers the dividend", "its profit hardly covers the dividend")])}
NO_FACTS = "Not enough facts yet"
QUESTIONS = {"q1": "The bill can be counted", "q2": "Customers are still there", "q3": "The product still sells at the same price",
             "q4": "Rivals suffered the same", "q5": "It can pay from its own cash", "q6": "The accounts can be trusted",
             "q7": "The first bad news was the last"}
OPEN = {"q1": "what it will cost", "q2": "whether customers stay", "q3": "whether its prices hold", "q4": "why rivals did not suffer the same",
        "q5": "whether it can pay from its own cash", "q6": "whether the accounts can be trusted", "q7": "whether more bad news follows"}


# ---------------------------------------------------------------------------------------------- small helpers
def num(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def _day(v) -> date | None:
    try:
        return date.fromisoformat(str(v)[:10])
    except ValueError:
        return None


def pc(v: float, d: int = 0) -> str:
    return f"{abs(v):.{d}f}%"


def nice(d) -> str:
    x = _day(d)
    return f"{x.day} {x:%b %Y}" if x else ""


def _src(f: dict, ref) -> dict | None:
    """The source a figure names, ready for the page. `ref` is one id or a list; the newest one is shown (round 6)."""
    refs = ref if isinstance(ref, list) else [ref]
    s = max((s for s in f.get("sources") or [] if s["id"] in refs), key=lambda s: str(s.get("date") or ""), default=None)
    return s and {k: s.get(k) or "" for k in ("title", "publisher", "url", "date")}


OUR_PRICE = re.compile(r"\bour (?:own )?(?:fair price|bad case|good case|estimate)\b", re.I)


def ours(f: dict, text, src: dict | None) -> dict | None:
    """The source of a sentence that rests on our own fair price: the results that price is worked out from, marked `own`. The
    page then says "Our estimate, using figures from ...", so that nobody thinks the company set that price."""
    if not OUR_PRICE.search(str(text or "")):
        return src
    rows = [(f.get("worth") or {}).get("source"), (f.get("ttm") or {}).get("source"), next((y.get("source") for y in reversed(f.get("years") or []) if isinstance(y, dict)), None)]
    src = next((s for s in (_src(f, r) for r in rows if r) if s), None) or src
    return src and {**src, "own": True}


def part(cid: str, marks, found: str, source=None, table: dict = COMPANY, say: str = "", name: str = "", mixed: bool = False) -> dict:
    w, label, ask, must = table[cid]
    return {"id": cid, "name": name or label, "say": "not known" if marks is None else say or VERDICT[cid][0 if marks >= 0.9 else 1 if marks else 2],
            "ask": ask, "weight": w, "must": must, "marks": marks, "points": (marks or 0) * w, "found": found, "source": source, "mixed": mixed}


def yr(f: dict, *fys) -> str:
    """"2022", "2021, 2022 and 2024", or "2022 (year to March)" for a company whose year does not end in December."""
    end = f.get("year_end")
    return listed([str(_fy(y) or y) for y in fys], 5) + (f" (year{'s' if len(fys) > 1 else ''} to {end})" if end and end != "December" else "")


def listed(xs: list, most: int = 4) -> str:
    """"2021, 2022 and 2024", or the newest few "and 3 more years"."""
    if len(xs) > most:
        return f"{', '.join(xs[-most + 1:])} and {len(xs) - most + 1} more years"
    return " and ".join([", ".join(xs[:-1]), xs[-1]]) if len(xs) > 1 else "".join(xs)


def near(v: float, *lines) -> str:
    """One decimal, but two when one would put it on the wrong side of a line: 7.98 is not 8.0."""
    return f"{v:.2f}" if any(v < x <= round(v, 1) or round(v, 1) < x <= v for x in lines) else f"{v:.1f}"


def yearly(a: float, b: float, n: int) -> float:
    """Percent a year from a to b over n years."""
    return ((b / a) ** (1 / n) - 1) * 100


# ---------------------------------------------------------------------------------------------- the checks of a company
def _last(rows: list, n: int, *keys) -> list | None:
    """The last n years when every one has these figures, else None."""
    r = rows[-n:]
    return r if len(r) == n and all(num(y.get(k)) for y in r for k in keys) else None


def fcf(y: dict) -> float:
    return y["ocf"] - abs(y["capex"])


def today(m, year, last12) -> tuple:
    """The present has a say in a key check (round 6, the same for every company, both ways). `m`: its marks over its own
    window; `year` and `last12`: whether the last full year and the last 12 months pass the same line alone (None = not on
    record). Weak before and good in both now = half. Fine before and weak in both now = at most half. Else the window decides."""
    if m == 0 and year and last12:
        return 0.5, NOW_PASSES
    if m and year is False and last12 is False:
        return 0.5, NOW_WEAK
    return m, ""


NOW_PASSES, NOW_WEAK = "was weak, now passes", "was fine, now weak"
GOOD_RETURN = 15                        # percent a year after tax


def return_now(f: dict) -> float | None:
    """What it earned on its money in the last 12 months, after tax: the sheet's own figure, else worked out like a full
    year's: profit after the last year's tax rate over the average of its money then and now (debt and equity, less cash)."""
    x, y = f.get("ttm") or {}, f["years"][-1]
    if num(x.get("roce_after_tax")):
        return x["roce_after_tax"]
    if not (all(num(z.get(k)) for z in (x, y) for k in ("debt", "cash", "equity")) and num(x.get("ebit")) and num(y.get("tax_rate_used"))):
        return None
    used = sum(z["debt"] + z["equity"] - z["cash"] for z in (x, y)) / 2
    return x["ebit"] * (1 - y["tax_rate_used"] / 100) / used * 100 if used > 0 else None


def c_quality(f: dict, recent: bool = True) -> dict:
    rows = [y for y in f["years"][-WINDOW:] if num(y.get("roce_after_tax"))]
    if len(rows) < WINDOW:
        return part("quality", None, f"Only {len(rows)} of the last {WINDOW} full years of what it earns on its money are on record; all are needed.")
    v = [y["roce_after_tax"] for y in rows]
    avg, low = sum(v) / len(v), min(rows, key=lambda y: y["roce_after_tax"])
    bad = [y["fy"] for y in rows if y["roce_after_tax"] < 10]                 # one weak year is forgiven, a weak one now is not
    solid = len(bad) <= 1 and min(v[-2:]) >= 10
    m = 1 if avg >= 20 and low["roce_after_tax"] >= 15 else 0.5 if avg >= GOOD_RETURN and solid else 0
    say = f"It earned {near(avg, 15) if avg < 15 else f'{avg:.0f}'}% a year after tax on the money in the business, over the last {len(v)} full years. Its worst year was {yr(f, low['fy'])}, {low['roce_after_tax']:.0f}%."
    old = [y["roce_after_tax"] for y in f["years"][-10:] if num(y.get("roce_after_tax"))]
    if len(old) > WINDOW and (sum(old) / len(old) >= GOOD_RETURN) != (avg >= GOOD_RETURN):       # a longer look that tells another story is not hidden
        say += f" Over {len(old)} years it was {near(sum(old) / len(old), 15)}%."
    now = return_now(f)
    m, word = today(m, v[-1] >= GOOD_RETURN, None if now is None else now >= GOOD_RETURN) if recent else (m, "")
    if word:
        say += f" {'Now it passes' if word == NOW_PASSES else 'Now it is weak'}: {near(v[-1], 15)}% in {yr(f, rows[-1]['fy'])} and {near(now, 15)}% in the last 12 months, against the {GOOD_RETURN}% we ask."
    if not m:
        say += " It needs 15% on average, and 10% in at least four of the five years and in the last two." + (f" Under 10%: {yr(f, *bad)}." if len(bad) > 1 else "")
    return part("quality", m, say, _src(f, rows[-1].get("source")), say=word, mixed=bool(word))


def c_debt(f: dict, recent: bool = True) -> dict:
    """Can it carry what it owes: its debt after cash against a year's profit before interest and tax, and how often that
    profit covers the interest. The window is the last three full years together; the last full year and the last 12 months
    have their say as in `today`. Cash it spends is another question (c_cash), and never fails this one (round 5)."""
    rows, ttm = f["years"], f.get("ttm") or {}
    now = ttm if num(ttm.get("debt")) and num(ttm.get("cash")) else rows[-1]
    src = _src(f, now.get("source"))
    if rows[-1].get("net_cash"):                        # a rating agency's own finding on the group without its lender
        return part("debt", 1, "It has more cash than debt.", _src(f, rows[-1].get("net_cash_source") or rows[-1].get("source")), say="more cash than debt")
    if not (num(now.get("debt")) and num(now.get("cash"))):
        return part("debt", None, "Its debt and cash are not both on record.")
    net = now["debt"] - now["cash"]
    if net <= 0:
        return part("debt", 1, "It has more cash than debt.", src, say="more cash than debt")
    rows = [{**y, "interest": 0} if y.get("interest") is None and y.get("debt") == 0 else y for y in rows]       # no debt that year = no interest to pay
    three = _last(rows, 3, "ebit", "interest", "debt", "cash")
    if not three or not num(now.get("ebit")):
        return part("debt", None, "Three years of profit before interest and tax, interest, debt and cash are needed, and some are not on record.", src)

    def look(ys) -> tuple:                              # (years of profit it owes, how often its profit covers the interest)
        e, i, d = (sum(y[k] for y in ys) for k in ("ebit", "interest", "debt"))
        d -= sum(y["cash"] for y in ys)
        return math.inf if e <= 0 < d else max(d, 0) / e if e > 0 else 0.0, e / i if i > 0 else math.inf
    good = lambda x: x[0] <= 4 and x[1] >= 3  # noqa: E731
    says = lambda x: f"it owed {near(x[0], 2, 4)} years of profit and that profit covered its interest {near(x[1], 3, 8) if x[1] < 10 else f'{x[1]:.0f}'} times" if math.isfinite(x[0]) and math.isfinite(x[1]) else "it had no profit to pay with"  # noqa: E731
    A, Y = look(three), look(three[-1:])
    T = look([ttm]) if all(num(ttm.get(k)) for k in ("ebit", "interest", "debt", "cash")) else None
    word = today(int(good(A)), good(Y), None if T is None else good(T))[1] if recent else ""
    if word:
        return part("debt", 0.5, f"Over the last three years {says(A)}. {'Now it passes' if word == NOW_PASSES else 'Now it is weak'}: in {yr(f, three[-1]['fy'])} {says(Y)}, and in the last 12 months {says(T)}. "
                    "It should owe at most 4 years and cover the interest 3 times. Profit here is before interest and tax.", src, say=word, mixed=True)
    last = T or Y
    if last[0] is math.inf or A[0] is math.inf:
        return part("debt", 0.5 if good(A) else 0, "It owes more than its cash, and its business makes no profit before interest and tax to pay it with.", src)
    (d, when_d), (c, when_c) = max((last[0], "now"), (A[0], "over the last three years")), min((A[1], "over the last three years"), (last[1], "in the last 12 months" if T else "in the last full year"))
    even = net < now["ebit"] * 0.05
    say = ("Its debt is about as large as its cash." if even and d < 0.1 else f"After its cash, it owes {near(d, 2, 4)} years of its profit before interest and tax ({when_d}).")
    say += f" That profit covers the interest {near(c, 3, 8) if c < 10 else f'{c:.0f}'} times ({when_c})." if math.isfinite(c) else " It paid no interest."
    if not good(A):
        return part("debt", 0, say + " It should owe at most 4 years and cover the interest 3 times.", src)
    return part("debt", 1 if d <= 2 and c >= 8 else 0.5, say, src, say="about as large as its cash" if even and d < 0.1 and c >= 8 else "")


def cash_passes(y: dict) -> bool | None:
    """One year alone against the same line: 80% of its profit arrived as cash, and some was left after all spending."""
    if not all(num(y.get(k)) for k in ("ocf", "capex", "pat")):
        return None
    pat = y["pat"] - (y.get("one_off") or 0)
    return pat > 0 and fcf(y) > 0 and y["ocf"] >= 0.8 * pat


def c_cash(f: dict, recent: bool = True) -> dict:
    rows, ttm = f["years"], f.get("ttm") or {}
    neg = [y["fy"] for y in rows[-5:] if num(y.get("ocf")) and num(y.get("capex")) and fcf(y) <= 0]
    src, five = _src(f, rows[-1].get("source")), _last(rows, 5, "ocf", "capex", "pat")
    y1, y2 = cash_passes(rows[-1]), cash_passes(ttm)
    ratio = lambda y: y["ocf"] / (y["pat"] - (y.get("one_off") or 0)) * 100  # noqa: E731
    one = lambda y: f"{ratio(y):.0f}% of its profit arrived as cash and {'some' if fcf(y) > 0 else 'none'} was left over after all spending" if y["pat"] - (y.get("one_off") or 0) > 0 else "it made no profit"  # noqa: E731

    def out(m, text: str, say: str = "", need: str = "") -> dict:
        m, word = today(m, y1, y2) if recent else (m, "")
        if word == NOW_PASSES:
            return part("cash", m, f"{text} Now it passes: in {yr(f, rows[-1]['fy'])} and in the last 12 months, {' and '.join(f'{ratio(y):.0f}%' for y in (rows[-1], ttm))} of its profit arrived as cash, and some was left over after all spending.", _src(f, ttm.get("source")) or src, say=word, mixed=True)
        if word:
            return part("cash", m, f"{text} {'Now it passes' if word == NOW_PASSES else 'Now it is weak'}: in {yr(f, rows[-1]['fy'])} {one(rows[-1])}; in the last 12 months {one(ttm)}.", _src(f, ttm.get("source")) or src, say=word, mixed=True)
        return part("cash", m, text + need, src, say=say)
    if len(neg) > 1:
        src = (_src(f, ttm.get("source")) or src) if y2 is False and fcf(ttm) <= 0 else src       # the newest figure in the sentence is the one to look up
        return out(0, f"After buildings and equipment, no cash was left over in {len(neg)} of the last 5 years, {yr(f, *neg)}" + (", and none in the last 12 months." if y2 is False and fcf(ttm) <= 0 else "."), "spending more than it brings in")
    if not five:
        return part("cash", None, "Five full years of profit and cash are not on record.")
    pat = sum(y["pat"] - (y.get("one_off") or 0) for y in five)      # a paper gain brings no cash and says nothing about the business
    once = [y["fy"] for y in five if y.get("one_off")]
    if pat <= 0:
        return out(0, "It made no profit over the last 5 years together.")
    r = sum(y["ocf"] for y in five) / pat * 100
    say = f"Over 5 years, {r:.0f}% of its profit arrived as cash. Cash was left over after all spending in {'all' if not neg else 'four of the'} five years." + (f" A one-off paper gain in {yr(f, *once)} is left out." if once else "")
    thin = [y["fy"] for y in five if y["pat"] > 0 and y["ocf"] / y["pat"] < 0.8]
    return out(1 if r >= 100 and not neg else 0.5 if r >= 80 else 0, say, need=" It should be 80% or more." + (f" Weak in {yr(f, *thin)}." if thin else "") if r < 80 else "")


def split_like(a: float, b: float) -> bool:
    """A jump that looks like a bonus or split (3 for 2, 2 for 1, 5 for 1), not like shares sold for money."""
    r = b / a
    return r >= 1.45 and abs(r * 2 - round(r * 2)) < 0.06


def share_steps(f: dict) -> list:
    v = f["years"][-4:]
    return [(x["shares"], y["shares"], y["fy"]) for x, y in zip(v, v[1:]) if num(x.get("shares")) and num(y.get("shares")) and x["shares"] > 0]


def c_shares(f: dict) -> dict:
    v = _last(f["years"], 4, "shares")
    if not v or v[0]["shares"] <= 0:
        return part("shares", None, "Its share count for the last 3 years is not on record.")
    if any(split_like(a, b) for a, b, _ in share_steps(f)):
        return part("shares", None, "A share split or bonus is mixed into its share count, so new shares cannot be told apart.")
    g = yearly(v[0]["shares"], v[-1]["shares"], 3)
    say = "Its share count did not rise over 3 years." if g <= 0.05 else f"Its share count hardly rose: {pc(g, 1)} a year over 3 years." if g <= FLAT else f"Its share count rose {pc(g, 1)} a year over 3 years."
    return part("shares", 1 if g <= FLAT else 0.5 if g < 3 else 0, say, _src(f, v[-1].get("source")))


def _need(f: dict) -> float:
    """Hard to judge = our good case is more than twice our bad case. Then a bigger gap is asked for."""
    w = f.get("worth") or {}
    return NEED_UNSURE if num(w.get("good")) and num(w.get("bad")) and w["good"] > 2 * w["bad"] else NEED


def _below(p: float, mid: float, need: float) -> float:
    """Half marks at or below our fair price, full marks at the margin of safety, none above it, for every company (round 6:
    no exception for a company whose buyers paid more in the past)."""
    gap = (1 - p / mid) * 100
    return 1 if gap >= need else 0.5 if gap >= 0 else 0


def price_words(f: dict, px: dict) -> dict | None:
    """The one place that puts a price into words, by its distance alone, so that every card and row says the same for the
    same distance: {at, say, tag}. None when it cannot be judged. "Fair price" = the middle of our three cases."""
    w, p = f.get("worth") or {}, px.get("price")
    if not (num(w.get("middle")) and num(p)):
        return None
    mid, good, need = w["middle"], w.get("good"), _need(f)
    gap = (1 - p / mid) * 100
    if num(good) and p > good:
        far = "far above" if p > good * 1.5 else "well above" if p > good * OVER_GOOD else "above"
        return {"at": "over", "say": f"the price is too high: {far} even our good case", "tag": "Good, but price too high" if p <= good * OVER_GOOD else "Good, but price far too high"}
    if gap <= -NUDGE:
        return {"at": "above", "say": f"the price is too high: {pc(gap)} above our fair price", "tag": "Good, but price too high"}
    if gap < need:
        return {"at": "below", "say": f"the price is {'at' if abs(gap) < 1 else pc(gap) + (' below' if gap > 0 else ' above')} our fair price, and we buy only" + f" from {need:.0f}% below", "tag": "Good, but not cheap enough"}
    return {"at": "cheap", "say": f"the price is {pc(gap)} below our fair price", "tag": "Price well below its worth"}


def money(f: dict, v: float) -> str:
    return {"INR": "Rs ", "USD": "$"}.get(f.get("currency") or "", "") + f"{v:,.0f}"


def c_worth(f: dict, px: dict) -> dict:
    w, p = f.get("worth") or {}, px.get("price")
    if not num(w.get("middle")):
        return part("worth", None, w.get("why") or "There is no worked-out worth on record.")
    if not num(p):
        return part("worth", None, "There is no price today.")
    gap = (1 - p / w["middle"]) * 100
    side = "at" if abs(gap) < 1 else f"{pc(gap)} {'below' if gap > 0 else 'above'}"
    m = _below(p, w["middle"], _need(f))
    say = f"The price is {side} our fair price of {money(f, w['middle'])}."
    return part("worth", m, f"{say} Full marks need a price at least {_need(f):.0f}% below it, "
                + ("because our good and bad cases are far apart and we want more room for error." if _need(f) == NEED_UNSURE else "to leave room for our own mistakes."), ours(f, say, _src(f, w.get("source"))), say="about the same" if abs(gap) < 1 else "")


def answers(p: dict) -> dict:
    return {q: str(((p.get("answers") or {}).get(q) or {}).get("verdict") or "unknown").lower() for q in QUESTIONS}


def fixable(p: dict) -> tuple[int, bool]:
    """(answers that say it can be fixed, of seven; whether cash and accounts are among them)."""
    a = answers(p)
    return sum(v == "reversible" for v in a.values()), a["q5"] == a["q6"] == "reversible"


def unshown(p: dict) -> str:
    bad = [OPEN[q] for q, v in answers(p).items() if v != "reversible"]
    return "All signs say it can be fixed." if not bad else "Still open: " + "; ".join(bad[:3]) + ("." if len(bad) < 4 else f"; and {len(bad) - 3} more.")


def year_profit(f: dict) -> float | None:
    """The newest year's net profit on record: the last 12 months, else the last full year."""
    return next((x["pat"] for x in (f.get("ttm") or {}, (f.get("years") or [{}])[-1]) if num(x.get("pat"))), None)


def legal_cost(f: dict) -> tuple[float, dict | None]:
    """(the part of the marks its open official matters cost, the matter that weighs most). The worst one counts, never the sum;
    only the sizes of the claims are added up. No profit to pay from = any known claim is a big one."""
    ms, pat = [m for m in f["legal"]["matters"] if LEGAL[m["kind"]][0] > 0], year_profit(f)
    claims = sum(m["claim"] for m in ms if num(m.get("claim")))
    size = claims / pat * 100 if num(pat) and pat > 0 else math.inf if claims else 0.0
    ms = [m for m in ms if not num(m.get("claim")) or size >= SMALL_CLAIM]
    if not ms:
        return 0.0, None
    top = max(ms, key=lambda m: LEGAL[m["kind"]][0])     # the first of the heaviest kind: the sheet puts the most important first
    return (1.0 if size > BIG_CLAIM else LEGAL[top["kind"]][0]), top


def legal_box(f: dict) -> dict | None:
    """Every matter found, for the page, with the day and the places searched. It shows on a card without a score too."""
    x = f.get("legal")
    return x and {"on": x["on"], "where": x["where"], "rule": LEGAL_RULE,
                  "rows": [{"label": LEGAL[m["kind"]][1], "text": m["what"], "date": m["date"], "source": _src(f, m.get("source"))} for m in x["matters"]]}


def c_problem(f: dict, t: datetime) -> dict:
    """The one open question: is there a serious problem that may not pass? The heavier of two readings, never both together:
    the named problem with its seven questions, and the open official matters. "None found" needs a search with its day."""
    if "problem" not in f:
        return part("problem", None, "Nobody has checked yet whether it has a serious problem.")
    p, x = f["problem"], f.get("legal")
    if p:
        n, key = fixable(p)
        m = 1 if n == 7 else 0.5 if n == 6 and key else 0
        src = next((s for s in (_src(f, (v or {}).get("source")) for v in (p.get("answers") or {}).values()) if s), None)
        what = re.sub(rf"^{re.escape(p.get('name') or chr(0))}[.:] *", "", str(p["what"])).rstrip(".")          # its name already stands in front
        named = lambda: part("problem", m, f"{what[:1].upper()}{what[1:]}. {unshown(p)}", src, say="can pass" if m == 1 else "", name=p.get("name") or "")  # noqa: E731
        if not m:
            return named()
    if not x or (t.date() - _day(x["on"])).days > STALE_DAYS:
        return part("problem", None, "Court cases and official inquiries have not been searched for" + (f" since {nice(x['on'])}." if x else " yet."))
    cost, top = legal_cost(f)
    if p and m <= 1 - cost:
        return named()
    if top:
        more = len(x["matters"]) - 1
        return part("problem", 1 - cost, top["what"] + (f" {'One more matter is' if more == 1 else f'{more} more matters are'} in Full research." if more else ""), _src(f, top.get("source")),
                    say="its open claims are very large" if cost == 1 else {0.25: "an open inquiry", 0.5: "an open official case"}[cost])
    return part("problem", 1, f"No serious problem{'' if x['matters'] else ', official case or inquiry'} was found in the last 12 months{', only small or settled matters' if x['matters'] else ''}. Searched on {nice(x['on'])}: {x['where']}.",
                say="none that matters" if x["matters"] else "")


def c_growth(f: dict) -> dict:
    v = _last(f["years"], 4, "assets")
    if not v or v[0]["assets"] <= 0:
        return part("growth", None, "The size of its balance sheet over 3 years is not on record.")
    g, s = yearly(v[0]["assets"], v[-1]["assets"], 3), None
    if num(v[0].get("sales")) and num(v[-1].get("sales")) and v[0]["sales"] > 0 and v[-1]["sales"] > 0:
        s = yearly(v[0]["sales"], v[-1]["sales"], 3)
    ok = s is not None and s >= g
    say = f"What it owns grew {pc(g)} a year over 3 years" if g >= 0 else f"What it owns shrank {pc(g)} a year over 3 years"
    say += "." if s is None else f", and its sales {'grew' if s >= 0 else 'fell'} {pc(s)} a year."
    return part("growth", 1 if g < 10 or ok else 0.5 if g < 20 else 0, say, _src(f, v[-1].get("source")))


def c_forecasts(f: dict) -> dict:
    x = f.get("forecasts") or {}
    c, way, src = x.get("change_3m_pct"), str(x.get("direction") or "").lower(), _src(f, x.get("source"))
    if num(c):
        say = f"Profit forecasts were {'raised' if c > 0 else 'cut'} {pc(c, 1)} over about 3 months." if abs(c) >= 0.5 else "Profit forecasts hardly moved over about 3 months."
        return part("forecasts", 1 if c > -0.5 else 0.5 if c > -5 else 0, say, src)
    if way in ("up", "flat"):
        return part("forecasts", 1, f"Profit forecasts were {'raised' if way == 'up' else 'held'} over about 3 months.", src)
    if way == "down a little":
        return part("forecasts", 0.5, "Profit forecasts were cut a little over about 3 months.", src)
    if way == "mixed":
        return part("forecasts", 0.5, "Some profit forecasts were raised and some were cut over about 3 months.", src)
    if way == "down":
        return part("forecasts", 0, "Profit forecasts were cut over about 3 months; by how much is not on record.", src)
    return part("forecasts", None, "Which way profit forecasts moved is not on record.")


def low_day(f: dict, px: dict) -> tuple[date | None, bool]:
    """(day of the 12-month low when it is known, whether the last month made no new one). The fact sheet has the day; the
    page's own price feed says whether a lower price came after it."""
    r, low, month = f.get("price") or {}, px.get("low"), [c for c in px.get("month") or [] if num(c)]
    # a month's closes against the year's lowest price: 1% apart, since the feed's low can be a price inside the day
    calm = bool(num(low) and len(month) > 14 and min(month) > low * 1.01)
    if num(r.get("low_12m")) and _day(r.get("low_date")) and num(low) and low >= r["low_12m"] / px.get("split", 1) * 0.995:
        return _day(r["low_date"]), calm
    return None, calm


def c_falling(f: dict, px: dict, t: datetime) -> dict:
    d, calm = low_day(f, px)
    if d:
        n = (t.date() - d).days
        return part("falling", 1 if n >= 91 else 0.5 if n >= 30 else 0, f"Its lowest {'closing ' if re.search(r"clos", str((f.get("price") or {}).get("low_note")), re.I) else ''}price of the last 12 months was on {nice(d)}.",
                    _src(f, (f.get("price") or {}).get("source")))
    sp = f.get("price") or {}
    seen = _day(sp.get("date"))
    if sp.get("quiet_3m") is True and seen and 0 <= (t.date() - seen).days <= 30 and (calm or not num(px.get("low"))):
        return part("falling", 1, "The reports read show no new 12-month low in the last 3 months.", _src(f, sp.get("source")))
    if not num(px.get("low")):
        return part("falling", None, "Its lowest price of the last 12 months is not on record.")
    return part("falling", 0.5 if calm else 0, "It made no new 12-month low in the last month. Longer than that is not on record." if calm
                else "It was at or near its lowest price of 12 months within the last month.")


def accounts(f: dict) -> str:
    """"" = no doubt; "wrong" = a past figure was wrong, or the auditor left or refused; "open" = the controls failed or an
    investigation runs, and no past figure was found wrong. A doubt that does not say which counts as the worse one."""
    b = (f.get("blockers") or {}).get("accounts_in_doubt")
    return "" if not isinstance(b, dict) or b.get("value") is not True else "open" if b.get("kind") == "open" else "wrong"


def blockers(f: dict) -> dict:
    """{id: (True = there is one, False = clear, None = not known; what was found; source)}. Two of them are also worked out
    from the yearly figures, so a sheet that forgot them still shows them."""
    out, rows = {}, f["years"]
    for k in BLOCKERS:
        b = (f.get("blockers") or {}).get(k)
        b = b if isinstance(b, dict) else {"value": b}
        out[k] = (b.get("value") if isinstance(b.get("value"), bool) else None, str(b.get("why") or "").strip(), _src(f, b.get("source")))
    new = rows[-1] if rows else {}
    if num(new.get("pat")) and num(new.get("ocf")) and num(new.get("capex")) and (new["pat"] < 0 and fcf(new) < 0 or out["loss_with_cash_burn"][0] is None):
        bad = new["pat"] < 0 and fcf(new) < 0
        out["loss_with_cash_burn"] = (bad, out["loss_with_cash_burn"][1] or (f"In {new['fy']} it made a loss and spent more cash than came in." if bad else ""), _src(f, new.get("source")))
    steps = share_steps(f)[-1:]
    if steps and not split_like(*steps[0][:2]):
        a, b, fy = steps[0]
        up = (b / a - 1) * 100
        if up >= 10 or out["shares_up_10pct"][0] is None:
            out["shares_up_10pct"] = (up >= 10, out["shares_up_10pct"][1] or (f"Its share count rose {pc(up)} in {fy}." if up >= 10 else ""), _src(f, rows[-1].get("source")))
    if out["promoter_pledge"][0] is None and f["market"] == "US":
        out["promoter_pledge"] = (False, "", None)              # an Indian rule: US companies have no promoter group
    return out


# ---------------------------------------------------------------------------------------------- the gates of a rare chance
GATE_NAMES = {0: "Can we judge it?", 1: "A good business", 2: "Profit is real cash", 3: "Can carry its debt", 4: "No warning sign",
              5: "Down a lot", 6: "A named, recent cause", 7: "The problem can be fixed", 8: "Worth fell less than the price",
              9: "Clearly below its worth", 11: "Has stopped falling"}
FOUND = {"quality": "Too low a return", "cash": "Too little real cash", "debt": "Too much debt"}
WAIT = {9, 11}                          # a company held up only by these is a Watch


def gates(f: dict, px: dict, parts: dict, block: dict, t: datetime) -> list[dict]:
    """buffett.md section 4, in its order: [{n, name, ok, why}]. ok is True, False or None (not known), and None never passes."""
    out = []

    def add(n, ok, why):
        out.append({"n": n, "name": GATE_NAMES[n], "ok": ok, "why": why})
    j = f.get("judge") or {}
    add(0, j.get("ok") if isinstance(j.get("ok"), bool) else None, j.get("why") or "Nobody has written down yet whether the business is simple enough to judge.")
    for n, cid in ((1, "quality"), (2, "cash"), (3, "debt")):
        c = parts[cid]                                  # a check that only just turned, or only passes today, is not "excellent before the trouble"
        add(n, None if c["marks"] is None else c["marks"] > 0 and not c.get("near") and not c.get("mixed"), f"{'Not proven yet' if c['say'] == NOW_PASSES else 'Getting weaker' if c.get('mixed') else FOUND[cid]}: {c['found'][:1].lower() + c['found'][1:]}" if c["marks"] is not None and (not c["marks"] or c.get("near") or c.get("mixed")) else c["found"])
    hit, unk = [k for k, v in block.items() if v[0]], [k for k, v in block.items() if v[0] is None]
    add(4, False if hit else None if unk else True, BLOCKERS[hit[0]] + "." if hit else "Not checked yet: " + BLOCKER_ASK[unk[0]] + "." if unk else "None found.")
    p, hi, ip, ih = (px.get(k) for k in ("price", "high", "index", "index_high"))
    if not (num(p) and num(hi) and num(ip) and num(ih)):
        fall = None
        add(5, None, "Its fall from the 12-month high, or its market's fall, is not known.")
    else:
        fall, ifall = (1 - p / hi) * 100, (1 - ip / ih) * 100
        ok = FALL[0] <= fall <= FALL[1] and fall - ifall >= WORSE and ifall < CRASH
        add(5, ok, f"The whole market is {pc(ifall)} below its high. Then an index fund is the answer, not one company." if ifall >= CRASH else
            f"It is {pc(fall)} below its 12-month high; its whole market is {pc(ifall)} below." if ok else f"Not down enough: only {pc(fall)} below its high, and we ask for {FALL[0]:.0f}%." if fall < FALL[0] else
            f"Down too much: {pc(fall)} below its high. A fall of over {FALL[1]:.0f}% is more often a broken company." if fall > FALL[1] else f"Down about as much as its whole market: {pc(fall)} against {pc(ifall)}.")
    pr = f.get("problem")
    d = _day((pr or {}).get("date"))
    if "problem" not in f:
        add(6, None, "Nobody has checked yet why the price fell.")
    elif not pr:
        add(6, False, "There is no single bad event behind the price.")
    else:
        e = [y.get("ebit") for y in f["years"]]                 # the newest year, or the one before when the event is in it
        runs = [(e[i - 3], e[i]) for i in (len(e) - 1, len(e) - 2) if i >= 3 and num(e[i]) and num(e[i - 3])]
        fresh = bool(d and 0 <= (t.date() - d).days <= 365)
        rising = any(b >= a for a, b in runs) if runs else None
        add(6, False if not fresh or rising is False else rising, "The cause has no date from the last 12 months." if not fresh else
            "Its profit before interest and tax was already falling before the trouble." if rising is False else str(pr["what"]).rstrip(".") + ".")
    if pr:
        n, key = fixable(pr)
        add(7, n >= 6 and key, unshown(pr) if n >= 6 and key else "The problem may not pass. " + unshown(pr))
    else:
        add(7, None if "problem" not in f else False, "There is no problem on record to judge.")
    cut = (f.get("forecasts") or {}).get("cut_3y_pct")
    add(8, None if not num(cut) or fall is None else abs(min(cut, 0)) <= fall / 2, "How far the 3-year profit forecast was cut is not on record." if not num(cut) or fall is None
        else ("" if abs(min(cut, 0)) <= fall / 2 else "The business lost too much of its worth: ") + f"the profit forecast 3 years out was cut {pc(min(cut, 0))} and the price fell {pc(fall)}.")
    w = f.get("worth") or {}
    if not (num(w.get("middle")) and num(w.get("bad")) and num(p)):
        add(9, None, "Its worth has not been worked out.")
    else:
        gap = (1 - p / w["middle"]) * 100
        cheap, floor = gap >= _need(f), w["bad"] >= BAD_FLOOR * p
        add(9, cheap and floor, "Too much to lose: our bad case is worth much less than the price." if cheap and not floor else f"Cheap enough: {pc(gap)} below our fair price." if cheap else
            f"Not cheap enough: {'close to' if abs(gap) < NUDGE else pc(gap) + (' below' if gap > 0 else ' above')} our fair price, and we buy only from {_need(f):.0f}% below.")
    m, res = parts["falling"]["marks"], (pr or {}).get("results_since")
    add(11, False if m != 1 else None if not num(res) else res >= 2, ("" if m is None else "Too soon: ") + parts["falling"]["found"] if m != 1 else
        "Two sets of results since the bad news are needed" + (f"; so far {res:.0f}." if num(res) else "; how many came out is not on record."))
    return out


# ---------------------------------------------------------------------------------------------- a company
def prices(f: dict, px: dict) -> tuple[dict, dict]:
    """The sheet in today's shares: a split or bonus after it was written changes every price in it."""
    k = px.get("split") or 1.0
    w = f.get("worth")
    if k != 1.0 and w:
        f = {**f, "worth": {**w, **{x: round(w[x] / k, 4) for x in ("bad", "middle", "good") if num(w.get(x))}}}
    return f, {**px, "split": k}


def stale(f: dict, t: datetime) -> int | None:
    """Days since the result the facts rest on, when that is too many; else None."""
    d = _day(f.get("last_result") or f.get("as_of"))
    n = (t.date() - d).days if d else 10 ** 4
    return n if n > STALE_DAYS else None


def band(n: float) -> str:
    return next(w for at, w in BANDS if n >= at)


def ceiling(f: dict, px: dict) -> float:
    """The most the score can be at this price: owning it means owning it at today's price. 100 up to our fair price, a
    straight line down to 44 at our good case plus 10%, and on to 0 at twice our good case."""
    w, p = f.get("worth") or {}, px.get("price")
    if not (num(p) and all(num(w.get(k)) for k in ("middle", "good"))):
        return 100.0
    mid, top, end = w["middle"], w["good"] * OVER_GOOD, w["good"] * 2
    if p <= mid:
        return 100.0
    return 100 - (100 - FAIL_CAP) * (p - mid) / (top - mid) if p <= top else max(0.0, FAIL_CAP * (end - p) / (end - top))


def _worth(f: dict, px: dict) -> dict:
    w, p = f.get("worth") or {}, px.get("price")
    if not all(num(w.get(k)) for k in ("bad", "middle", "good")):
        return {"missing": w.get("why") or "Its worth has not been worked out yet."}
    return {**{k: w[k] for k in ("bad", "middle", "good")}, "price": p if num(p) else None, "currency": f.get("currency") or "",
            "unsure": _need(f) == NEED_UNSURE, "assume": assume(w, f), "drives": drives(f)}


SHOWN_BILL = 0.005                      # a bill taken off shows on the open card from half a percent of the fair price; the full list always stands behind the tap
BASIS = {"past": "The average sets the price against the past year's profit.",
         "next": "The average sets the price against the profit expected for the next year, as brokers do. That profit is usually the higher one, so the average runs a little low, and our fair price with it."}


def assume(w: dict, cur: dict | None = None) -> str:
    """One short line with what our fair price assumes; what drives it stands behind a tap (`drives`)."""
    a, b, cur = w.get("assume") or {}, w.get("bills_off") or {}, cur or {}
    if not all(num(a.get(k)) for k in ("growth", "margin", "multiple", "rate")):
        return ""
    return f"Our estimate: sales grow {a['growth']:g}% a year for 3 years, then buyers pay {a['multiple']:.0f} times a year's profit" + (", plus three years of dividends" if a.get("dividend") else "") + (
        f". About {cash_a_share(cur, b['per_share'])} a share comes off for {b['what']}." if num(b.get("per_share")) and b["per_share"] >= SHOWN_BILL * w["middle"] else ".")


def cash_a_share(f: dict, v: float) -> str:
    """A small amount for each share: Rs 14.50, $3.64."""
    return ("Rs " if f.get("currency") == "INR" else "$") + (f"{v:g}" if v == int(v) else f"{v:.2f}")


def drives(f: dict) -> list[str]:
    """What our fair price rests on, one line each and only where it applies (rounds 6 and 8)."""
    w = f.get("worth") or {}
    a, x, o = w.get("assume") or {}, w.get("stake") or {}, w.get("open") or {}
    if not assume(w):
        return []
    g, was, m, now, own, net, low, d = (a.get(k) for k in ("growth", "past_growth", "margin", "margin_now", "own_multiple", "margin_after_tax", "bad_multiple", "dividend"))
    back = num(now) and m - now >= 0.5
    since = f" since {a['since']}, before the pandemic" if a.get("since") else ""
    limit = f". That is our limit: they paid {own:.0f} on average before" + (f", and at that price our fair price would be {money(f, o['middle'])}." if num(o.get("middle")) else ".") if num(own) and own > a["multiple"] + 0.5 else f", {a.get('own_note') or 'its own past average'}."
    bond = {10: "a safe US government bond pays; the sums are in dollars", 12: "a safe Indian government bond pays; the sums are in rupees"}.get(a["rate"])
    out = [f"Sales grow {g:g}% a year" + (f": {'half' if abs(g / was - 0.5) < 0.02 else 'our limit, under half'} of the {was:g}% a year{since}." if num(was) and was > 0 else "."),
           f"{m:g}% of sales is profit {'after' if net else 'before'} tax" + ("" if net else "; tax then comes off") + (f". It is {now:g}% now, so part of the lost profit is assumed to come back." if back else f". It is {now:g}% now." if num(now) else "."),
           f"Buyers pay {a['multiple']:.0f} times a year's profit after tax{limit}" + (f" {BASIS[a['basis']]}" if a.get("basis") in BASIS else ""),
           f"Money counts {a['rate']:g}% less for each year we wait" + (f": 5 points more than {bond}." if bond else ".")]
    if num(d):
        out.append(f"Three years of dividends are added, {cash_a_share(f, d)} a share each year as in the last 12 months, without growth. Special dividends are left out." if d else "It pays no dividend, so none is added.")
    if num(low):
        out.append(f"The bad case: today's profit without growth, and buyers pay only {low:.0f} times it" + (". The extra wear on its new data centres comes off too." if a.get("bad_wear") else "."))
    out.append(bills_line(f))
    if num(x.get("per_share")):
        out.append(f"It includes {money(f, x['per_share'])} a share for its stake in {x['in']}, after tax. {x['how']}")
    return out


def owed(f: dict) -> float:
    """What is still to be paid on settled and final bills, in the sheet's millions or crore."""
    return sum(m["owed"] for m in (f.get("legal") or {}).get("matters") or [] if num(m.get("owed")))


def bills_line(f: dict) -> str:
    """Which bills are taken off our fair price, and that disputed ones are not (round 9)."""
    b, ms = (f.get("worth") or {}).get("bills_off") or {}, (f.get("legal") or {}).get("matters") or []
    say = f"Taken off, because the bill is settled: {b['what']}, about {cash_a_share(f, b['per_share'])} a share." if num(b.get("per_share")) else "No settled or final bill is waiting to be paid, so none is taken off."
    return say + (" Bills it still disputes are not taken off: they count under \"Open problem\"." if any(m["kind"] == "case" and num(m.get("claim")) for m in ms) else "")


def _lines(f: dict, side: str) -> list:
    return [{"text": x["text"], **(ours(f, x["text"], _src(f, x.get("source"))) or {})} for x in f.get(side) or []]          # the card shows the first two, Full research the rest


def news_of(f: dict) -> dict | None:
    """The newest dated news on the sheet, for "What changed"."""
    n = f.get("news")
    return n and {"date": n["date"], "text": n["text"], "source": ours(f, n["text"], _src(f, n.get("source")))}


def _base(f: dict, t: datetime) -> dict:
    return {"kind": f["kind"], "strength": None, "total": None, "cap": None, "cap_why": "", "signal": "No signal yet", "why": "",
            "parts": [], "failed": [], "unknown": [], "stop": None, "gates_left": None, "chance_line": "", "worth": None, "for": _lines(f, "for"),
            "against": _lines(f, "against"), "buy_if": f.get("buy_if") or "", "sell_if": f.get("sell_if") or "", "as_of": f.get("as_of") or "",
            "stale": bool(stale(f, t)), "share": "", "judged": "", "five": [], "left_out": "", "close": "", "closes": [], "sure": "", "tag": "",
            "gates": [], "add": True, "turn": (f.get("open_issue") or {}).get("turn") or "", "arm": None, "grey": False, "legal": legal_box(f), "news": news_of(f), "about": "", "dear": False, "price_line": "", "unscored": "", "beside": "", "never": "", "not_rare": "", "stay_out": False, "wait": ""}


def whole_group(f: dict, cid: str) -> str:
    """The same check on the whole group, its lender included: it stands behind the figure without it, never in its place."""
    G = [{**y, **(y.get("group") or {})} for y in f["years"] if y.get("group")]
    r = [y["roce_after_tax"] for y in G if num(y.get("roce_after_tax"))]
    five = _last(G, 5, "ocf", "pat")
    if cid == "quality" and r:
        return f" With its loan business included it earned {min(r):.0f} to {max(r):.0f}% a year."
    if cid == "debt" and G and num(G[-1].get("debt")) and num(G[-1].get("cash")):
        k = G[-1]["debt"] / G[-1]["cash"] if G[-1]["cash"] else None
        return f" With its loan business included it owes {k:.1f} times its cash." if k and k > 1 else ""
    if cid == "cash" and five and sum(y["pat"] for y in five) > 0:
        return f" With its loan business included, {sum(y['ocf'] for y in five) / sum(y['pat'] for y in five) * 100:.0f}% arrived as cash."
    return ""


def _nums(s) -> list:
    return [float(x.replace(",", "")) for x in re.findall(r"\d[\d,]*(?:\.\d+)?", str(s or ""))]


def _cap(s: str) -> str:
    return s[:1].upper() + s[1:] + "."


def five_rows(figures: list, kind: str) -> dict:
    """The five figures of a bank or a utility against their lines: the rows for the page, the words of the good, middling
    and weak ones, whether a weak one decides alone, and whether enough of them are on record."""
    table = FIVE[kind][2]
    rows, good, soft, weak, alone, must = [], {}, {}, {}, False, 0
    for x in (figures or [])[:5]:
        k = next((i for i, r in enumerate(table) if re.search(r[0], x["name"], re.I)), None)
        v, m = _nums(x["value"]), None
        if k is not None and v:
            _, decides, fine, poor, yes, no = table[k]
            m = 1 if fine(v, _nums(x.get("before"))) else 0 if poor(v, _nums(x.get("before"))) else 0.5
            (good if m == 1 else soft if m else weak)[k] = yes if m == 1 else no
            must, alone = must + decides, alone or decides and not m
        head, _, more = x["value"].partition("; ")
        rows.append({"name": x["name"], "found": head, "label": " ".join(t for t in (more[:1].upper() + more[1:] + "." if more else "", x.get("note") or "") if t),
                     "text": f"It was {x['before'][:1].lower() + x['before'][1:]}." if x.get("before") else f"The line: {x['line']}." if x.get("line") else "", "why": x.get("why") or "", "marks": m, "say": {1: "good", 0.5: "so-so", 0: "weak"}.get(m, "not judged"), "source": x.get("source")})
    return {"rows": rows, "good": good, "soft": soft, "weak": weak, "alone": alone,
            "enough": len(good) + len(soft) + len(weak) >= 4 and must == sum(r[1] for r in table)}


def _words(d: dict, n: int) -> str:
    return " and ".join(d[k] for k in sorted(d)[:n])


def price_past(f: dict, px: dict) -> tuple[float | None, str]:
    """A bank's or a utility's price against its own past average: (today's multiple / the average, the line for the page).
    The multiple on the sheet moves with today's price. It is no bargain test: a low one earns nothing."""
    m, p = f.get("multiple") or {}, px.get("price")
    if not (num(m.get("now")) and num(m.get("average")) and num(m.get("at_price")) and num(p)) or m["average"] <= 0:
        return None, "Price not judged: its average price over the past years is not on record."
    k = p / m["at_price"]
    now, last = m["now"] * k, m["last12"] * k if num(m.get("last12")) else None
    r = now / m["average"] if last is None else (now + last) / 2 / m["average"]          # two readings: the middle of the two
    usual = abs(r - 1) < USUAL
    side = "about its usual price" if usual else f"{pc((r - 1) * 100)} {'above' if r > 1 else 'below'} its usual price"
    read = f"{now:.1f} times {m['of']}" + (f" on one broker's forecast, {last:.1f} times that of the last 12 months" if last is not None else " on one broker's forecast")
    both = "" if m.get("basis") != "next" else " That average, too, rests on forecasts for the next year."
    return r, f"The price is {side}: {read}, against an average of {m['average']:g} {m['since']}." + both + (
        " Far above its own past." if r > TOO_DEAR else " That is dear, so don't add." if r > DEAR else "")


def five(f: dict, out: dict, px: dict, t: datetime) -> dict:
    """A bank or a price-regulated utility: no figure out of 100, a signal from the five figures that fit it. The best word
    here is Hold: these figures say whether it is safe, not whether its price is a bargain."""
    (what, many, _), issue = FIVE[f["kind"]], f.get("open_issue") or {}
    R = five_rows(f.get("five"), f["kind"])
    ratio, line = price_past(f, px)
    out = {**out, "judged": f"judged as {what}", "five": [{**x, "source": _src(f, x["source"])} for x in R["rows"]], "worth": None, "price_line": line,
           "unscored": what.removeprefix("a "), "never": f"Never a Buy here: we do not score {many}.", "buy_if": "", "add": not (ratio and ratio > DEAR)}
    doubt, old = accounts(f), stale(f, t)
    if doubt == "wrong":
        return {**out, "signal": "Sell", "tag": TAGS["accounts_in_doubt"], "why": WRONG}
    if old and old > TOO_OLD:
        return {**out, "tag": "Facts too old", "why": f"Facts too old: the newest results on record are {old} days old."}
    if doubt == "open":
        return {**out, "signal": "Reduce", "tag": "Under investigation", "why": under(f), "unscored": "under investigation"}
    good, soft, weak = R["good"], R["soft"], R["weak"]
    if R["alone"] or len(weak) > 1:
        return {**out, "signal": "Reduce", "tag": "Weak figures", "why": _cap(_words(weak, 2))}
    if not R["enough"]:
        return {**out, "tag": NO_FACTS, "why": f"{NO_FACTS}. Not every figure that decides about {what} is on record."}
    but = {**soft, **weak}
    why = _cap(_words(good, 2) + (", but " + _words(weak or but, 1) if but else ""))
    if issue.get("say"):
        why = issue["say"]
    elif ratio:
        why += " Its price is " + ("about its usual one, no bargain." if abs(ratio - 1) < USUAL else f"{pc((ratio - 1) * 100)} {'above' if ratio > 1 else 'below'} its usual one.")
    tag = "Sound, price not judged" if ratio is None else "Sound, but price far above its past" if ratio > TOO_DEAR else "Sound, at its usual price" if abs(ratio - 1) < USUAL else "Sound, but no bargain" if ratio > 1 else "Sound, below its usual price"
    return {**out, "signal": "Hold", "tag": issue.get("tag") or tag, "why": why}


WRONG = "Its accounts are in doubt: a past figure was wrong, or the auditor left or refused. Its other figures are not safe to rely on."
UNDER = "Under investigation. {} No past figure was found wrong."


def under(f: dict) -> str:
    """The first sentence of the sheet's own words on the open matter, between our two."""
    why = str(((f.get("blockers") or {}).get("accounts_in_doubt") or {}).get("why") or "").strip()
    first = re.split(r"(?<=[.!?])\s+(?=[A-Z])", why)[0].rstrip(".") + "." if why else "Its controls over the accounts failed, or an official inquiry is open."
    return UNDER.format(first)


NOT_SCORED = "Not scored while its accounts are under investigation."


def lender_arm(f: dict) -> dict | None:
    """A company is judged without its lending arm, and the arm gets the bank check beside it (22 Dec 2026)."""
    if not f.get("left_out"):
        return None
    R = five_rows(f.get("arm"), "lender")
    bad = R["alone"] or len(R["weak"]) > 1
    say = (_cap("its loan business looks weak: " + _words(R["weak"], 2)) if bad else "Its loan business has not been checked yet, so nothing above Hold is possible." if not R["enough"]
           else _cap("its loan business looks sound: " + _words(R["good"], 2) + (", but " + _words({**R["soft"], **R["weak"]}, 1) if R["soft"] or R["weak"] else "")))
    return {"rows": [{**x, "source": _src(f, x["source"])} for x in R["rows"]], "say": say, "ok": False if bad else True if R["enough"] else None}


# ------------------------------------------------------------ the few words beside the number
GOOD_FROM, MIXED_FROM = 0.75, 0.50      # the part of the marks the business itself earns, its price and its troubles left out
BUSINESS = ("quality", "debt", "cash", "shares", "growth")
BESIDE = {"yield": ("pays more than a bond", "pays less than a bond"), "payout": ("growing payout", "shrinking payout"), "debt": ("modest debt", "too much debt"),
          "full": ("well let", "too empty"), "fixed": ("steady interest bill", "interest bill can move"), "broad": ("many companies", "too few companies"),
          "record": ("good record", "weak record"), "cost": ("low cost", "high cost"), "close": ("follows its index", "drifts from its index"),
          "price": ("cheap now", "not cheap"), "lead": ("ahead of a plain index fund", "behind a plain index fund"), "now": ("news for it", "news against it")}


def beside(out: dict) -> str:
    """Next to the number of a Hold: "good business, price too high", so that a 78 is not read as "buy". By rule, from the
    card's own checks (round 9): how much of its marks the business earns, then the price. A fund or trust names the
    heaviest check that passes, then the heaviest that fails."""
    if out.get("signal") != "Hold" or out.get("strength") is None:
        return ""
    ps = {p["id"]: p for p in out["parts"]}
    if out["kind"] != "company":
        top = lambda m: next((p["id"] for p in sorted(ps.values(), key=lambda p: -p["weight"]) if p["marks"] == m and p["id"] in BESIDE), None)  # noqa: E731
        return ", but ".join(BESIDE[k][i] for i, k in enumerate((top(1), top(0))) if k)
    known = [ps[k] for k in BUSINESS if k in ps and ps[k]["marks"] is not None and ps[k]["weight"]]
    if not known:
        return ""
    good = sum(p["marks"] * p["weight"] for p in known) / sum(p["weight"] for p in known)
    w = out.get("worth") or {}
    at = price_words({"worth": w}, {"price": w.get("price")}) if num(w.get("middle")) else None
    price = "price not judged" if not at else {"cheap": "price low", "below": "price not low enough"}.get(at["at"]) or ("price far too high" if "far too high" in at["tag"] else "price too high")
    return ("good business" if good >= GOOD_FROM else "business with weak spots" if good >= MIXED_FROM else "weak business") + ", " + price


# ------------------------------------------------------------ how sure the word is
LABELS = {"ocf": "the cash its customers bring in", "sales": "its sales", "ebit": "its profit before interest and tax", "interest": "its interest bill", "pat": "its net profit",
          "capex": "its spending on buildings and equipment", "debt": "its debt", "cash": "its cash in hand", "shares": "its share count", "assets": "what it owns",
          "roce_after_tax": "its return on its money"}
_side = lambda k: "higher" if k > 1 else "lower"  # noqa: E731


def worth_by(f: dict, k: float, *keys) -> dict:
    w = f["worth"]
    return {**f, "worth": {**w, **{n: w[n] * k for n in keys or ("bad", "middle", "good") if num(w.get(n))}}}


def _text_by(text, i: int, k: float) -> str:
    """The i-th number in a figure's words, times k."""
    n = iter(range(99))
    return re.sub(r"\d[\d,]*(?:\.\d+)?", lambda m: f"{float(m[0].replace(',', '')) * k:.6f}" if next(n) == i else m[0], str(text))


def inputs(f: dict, px: dict) -> list:
    """Every figure the word rests on: [(how to change it by a factor, the words for that, the most percent to try)]."""
    out = []
    if num(px.get("price")):
        out.append((lambda k: (f, {**px, "price": px["price"] * k}), lambda n, k: f"at a price {n}% {_side(k)}", NUDGE))
    if num((f.get("worth") or {}).get("middle")):
        out.append((lambda k: (worth_by(f, k), px), lambda n, k: f"if it is worth {n}% {'more' if k > 1 else 'less'} than we think", CLOSE))
        out += [(lambda k, x=x: (worth_by(f, k, x), px), lambda n, k, x=x: f"if our {x} case is {n}% {_side(k)}", NUDGE) for x in ("bad", "middle", "good")]
    ys, ttm = f.get("years") or [], f.get("ttm") or {}
    for key, name in LABELS.items():
        at = [i for i, y in enumerate(ys) if num(y.get(key))]
        by = lambda k, only, key=key: ({**f, "years": [{**y, key: y[key] * k} if i in only else y for i, y in enumerate(ys)],  # noqa: E731
                                        **({"ttm": {**ttm, key: ttm[key] * k}} if num(ttm.get(key)) and len(only) != 1 else {})}, px)
        if at:
            out.append((lambda k, by=by, at=at: by(k, at), lambda n, k, name=name: f"if {name} were {n}% {_side(k)} in every year", NUDGE))
            out += [(lambda k, by=by, i=i: by(k, [i]), lambda n, k, name=name, i=i: f"if {name} were {n}% {_side(k)} in {yr(f, ys[i]['fy'])}", NUDGE) for i in at]
        if num(ttm.get(key)):
            out.append((lambda k, key=key: ({**f, "ttm": {**ttm, key: ttm[key] * k}}, px), lambda n, k, name=name: f"if {name} were {n}% {_side(k)} in the last 12 months", NUDGE))
    fc = f.get("forecasts") or {}
    out += [(lambda k, key=key: ({**f, "forecasts": {**fc, key: fc[key] * k}}, px), lambda n, k: f"if the change in profit forecasts were {n}% {'larger' if k > 1 else 'smaller'}", NUDGE)
            for key in ("change_3m_pct", "cut_3y_pct") if num(fc.get(key))]
    for side in ("five", "arm"):
        rows = f.get(side) or []
        for j, x in enumerate(rows):
            for i in range(min(2, len(_nums(x["value"])))):
                out.append((lambda k, side=side, rows=rows, j=j, i=i: ({**f, side: [{**y, "value": _text_by(y["value"], i, k)} if n == j else y for n, y in enumerate(rows)]}, px),
                            lambda n, k, x=x: f"if “{x['name']}” were {n}% {_side(k)}", NUDGE))
    mu = f.get("multiple") or {}
    out += [(lambda k, key=key: ({**f, "multiple": {**mu, key: mu[key] * k}}, px), lambda n, k, w=w: f"if its {w} price multiple were {n}% {_side(k)}", NUDGE)
            for key, w in (("now", "present"), ("average", "average past"), ("last12", "12-month")) if num(mu.get(key))]
    out += [(lambda k, key=key: (f, {**px, key: px[key] * k}), lambda n, k, w=w: f"if {w} were {n}% {_side(k)}", NUDGE)
            for key, w in (("high", "its 12-month high"), ("low", "its 12-month low"), ("index", "its whole market"), ("index_high", "its market's high")) if num(px.get(key))]
    return out


def sureness(out: dict, tries: list, judge) -> dict:
    """The close calls, if any: every figure that turns the word when it is a few percent off, the smallest change first,
    and a score within EDGE points of the next word."""
    found, now, near = [], out["signal"], out.pop("near_sell", "")
    if near or now == "Sell":                           # sturdy() has tried every figure already
        return {**out, "close": near, "closes": [near] if near else [], "sure": near}
    if out["strength"] is not None:
        e, top = min(out["total"], out["cap"] if out["cap"] is not None else 100), out["cap"] if out["cap"] is not None else 100
        for at in (20,) if top <= FAIL_CAP else ():     # a sum alone never makes a Reduce
            if e < at <= min(e + EDGE, top) or e >= at > e - EDGE:
                n, up = max(1, math.ceil(abs(at - e))), e < at
                pts = f"{n} point{'' if n == 1 else 's'} {'more' if up else 'fewer'}"
                found.append((0, f"Close to a Sell: {pts} is in the range of a Sell." if at == 20 else f"Could easily change: {pts} would make it {band(at if up else at - 1)}."))
    for change, words, most in tries:
        for up in (1, -1):
            if judge(*change(1 + up * most / 100))["signal"] == now:
                if most == NUDGE or judge(*change(1 + up * NUDGE / 100))["signal"] == now:
                    continue
            for n in range(1, most + 1):
                k = 1 + up * n / 100
                sig = judge(*change(k))["signal"]
                if sig != now:
                    found.append((n, f"Could easily change: {words(n, k)}, " + ("we could not judge it." if sig == "No signal yet" else f"this would be {sig}.")))
                    break
    found.sort(key=lambda x: x[0])
    closes = list(dict.fromkeys(x[1] for x in found))
    return {**out, "close": closes[0] if closes else "", "closes": closes[:4], "sure": closes[0] if closes else ""}


_memo: dict = {}


def company(f: dict | None, px: dict | None, t: datetime) -> dict:
    """The case of one company, and how sure its word is. Kept until a figure, the price or the day changes."""
    if not f:
        return firm(f, px, t)
    f = dict(f)
    key = json.dumps([f, px, t.date()], sort_keys=True, default=str)
    if key not in _memo:
        out = firm(f, px, t)
        if out["grey"]:
            out["sure"] = "Not settled: it depends on how the investigation ends."
        elif out["signal"] not in ("No signal yet", "Not scored"):
            out = sureness(out, inputs(f, px or {}), lambda a, b: firm(a, b, t))
        out["beside"] = beside(out)
        if len(_memo) > 200:
            _memo.clear()
        _memo[key] = out
    return json.loads(json.dumps(_memo[key]))


def word(f: dict | None, px: dict, t: datetime) -> str:
    """The word alone, at another price or day (card.steady asks it for each of the last closes)."""
    key = "word" + json.dumps([f, px, t.date()], sort_keys=True, default=str)
    if key not in _memo:
        if len(_memo) > 200:
            _memo.clear()
        _memo[key] = firm(f, px, t)["signal"]
    return _memo[key]


def firm(f: dict | None, px: dict | None, t: datetime) -> dict:
    """The case without its close calls, a Sell already tested (sturdy)."""
    return sturdy(_company(f, px, t), lambda: inputs(f, px or {}), lambda a, b: _company(a, b, t))


def sturdy(out: dict, tries, judge) -> dict:
    """A Sell has to be sturdy: when any one figure 5% off, or our worth 10% off, would already make it a Reduce, it is a
    Reduce, at 20, "close to a Sell". A Sell is hard to undo and buying slowly is forgiving, so only the Sell needs this."""
    if out["strength"] is None or out["strength"] >= 20:
        return out
    for change, words, most in tries():
        for up in (1, -1):
            if (judge(*change(1 + up * most / 100))["strength"] or 0) >= 20:
                n = next(n for n in range(1, most + 1) if (judge(*change(1 + up * n / 100))["strength"] or 0) >= 20)
                return {**out, "strength": 20, "signal": "Reduce", "near_sell": f"Close to a Sell: the checks give {out['strength']}, a Sell, but {words(n, 1 + up * n / 100)} they would give a Reduce.",
                        "cap_why": "A Sell is hard to undo, so it must hold when any one figure is a little off. This one does not, so it stops at 20, Reduce."}
    return out


def _company(f: dict | None, px: dict | None, t: datetime) -> dict:
    """The case of one company. `px`: {price, high, low (12 months), index, index_high, month: [closes], split: new shares per
    old one since the sheet}. Nothing here knows what he owns: the result is public."""
    if not f:
        return {**_base({"kind": "company"}, t), "stale": False, "why": NO_FACTS + ". Its figures have not been put on record.", "tag": NO_FACTS}
    f, px = prices(f, px or {})
    out = _base(f, t)
    if f["kind"] in FIVE:
        return five(f, out, px, t)
    if f["kind"] == "fund":
        return {**out, "signal": "Not scored", "why": "Not scored: this is a fund, not one company.", "tag": "A fund, not a company"}
    cs = [c_quality(f), c_debt(f), c_worth(f, px), c_cash(f), c_shares(f), c_problem(f, t), c_growth(f), c_forecasts(f), c_falling(f, px, t)]
    by, block, doubt, old = {c["id"]: c for c in cs}, blockers(f), accounts(f), stale(f, t)
    for c in cs:
        if c["must"] and c["marks"] == 0 and just_short(f, c["id"]):       # half a failure: half marks, and never one of the two a Reduce needs
            c.update(marks=0.5, points=c["weight"] / 2, near=True, say="misses by a little", found=c["found"] + " It misses by a little.")
    if by["cash"]["marks"] == 0 and NOTHING_LEFT in by["cash"]["found"]:      # heavy building counts once: it already failed its cash (round 6)
        by["growth"].update(marks=None, points=0, weight=0, say="counted once", found=by["growth"]["found"] + " It already failed the cash check for the same spending, so this check is left out and the rest counts to 100.")
        for c in cs:
            c["weight"] *= 100 / (100 - COMPANY["growth"][0])
            c["points"] = (c["marks"] or 0) * c["weight"]
    arm = lender_arm(f)
    if arm:
        out.update(left_out=f["left_out"], arm=arm)
        for c in cs:
            c["found"] += whole_group(f, c["id"]) if c["marks"] is not None else ""
    if doubt == "open":
        by["worth"].update(marks=None, points=0, say="not judged", found="Not judged while its accounts are under investigation.", source=None)      # the worth is hidden, so no figure from it either
        return {**out, "signal": "Reduce", "why": under(f), "tag": "Under investigation", "grey": True, "parts": cs, "cap_why": NOT_SCORED, "unscored": "under investigation"}
    hit = [k for k, v in block.items() if v[0]]
    for c in cs:
        if c["must"] and (c["marks"] == 0 or c.get("near")):
            c["when"] = when(f, c["id"], t)
    fails = [{"id": k, "name": BLOCKERS[k], "found": block[k][1], "when": when(f, "", t)} for k in hit]
    fails += [{"id": c["id"], "name": f"{c['name']}: {c['say']}", "found": c["found"], "when": c["when"], "near": bool(c.get("near"))} for c in cs if c["must"] and (c["marks"] == 0 or c.get("near"))]
    if arm and arm["ok"] is False:
        fails.append({"id": "arm", "name": "Its loan business", "found": arm["say"], "when": ""})
    unk = [{"name": c["name"], "found": c["found"], "ask": ASK_SHORT[c["id"]]} for c in cs if c["must"] and c["marks"] is None]
    unk += [{"name": BLOCKER_ASK[k], "found": f"Not checked yet: {BLOCKER_ASK[k]}.", "ask": BLOCKER_ASK[k]} for k, v in block.items() if v[0] is None][:1]
    total = sum(c["points"] for c in cs)
    G = gates(f, px, by, block, t)
    left = sorted((g for g in G if g["ok"] is not True), key=lambda g: g["ok"] is None)       # a gate it fails is named before one not known
    judged_price = num((f.get("worth") or {}).get("middle")) and num(px.get("price"))
    caps = [(100.0, ""), (ceiling(f, px), "Lowered because the price is above our fair price.")]
    if doubt:
        caps.append((WRONG_CAP, "Its accounts are in doubt, so the score cannot go above 19."))
    full = [x for x in fails if not x.get("near")]
    low = any(k in HARD for k in hit) or len(full) > 1
    if low:
        caps.append((FAIL_CAP, f"{'Two key checks failed' if not any(k in HARD for k in hit) else 'One of the two strongest warnings is here'}, so the score cannot go above {FAIL_CAP}."))
    elif fails:
        caps.append((ONE_CAP, f"A key check {'failed' if full else 'was missed by a little'}, so the score cannot go above {ONE_CAP}."))
    if not judged_price:
        caps.append((UNKNOWN_CAP, f"Its price could not be judged, so the score cannot go above {UNKNOWN_CAP}."))
    if old:
        caps.append((UNKNOWN_CAP, f"The facts are {old} days old, so the score cannot go above {UNKNOWN_CAP}."))
    if left or arm and arm["ok"] is None:
        caps.append((ALONE_CAP, f"One company alone stays at {ALONE_CAP} at most, until it passes every check for a rare chance."))
    cap, why = min(caps, key=lambda x: x[0])
    score = int(math.floor(min(total, cap) + 1e-9))     # never rounded up: 44.9 is not 45
    why = why if total > cap else ""
    if score < 45 and not low and not doubt:            # weak marks or a high price are a reason not to add, never one to sell (rounds 5 and 7)
        dear, score = total > cap and why.startswith("Lowered because the price"), 45
        why = "Lowered because the price is above our good case. Price alone never says Reduce, so it stops at 45, Hold." if dear else f"The checks add up to {math.floor(total)}. A Reduce needs {NEEDS}. So it stops at 45, Hold."
    out.update(dear=(price_words(f, px) or {}).get("at") in ("over", "above"),
               strength=score, total=total, cap=cap if cap < 100 else None, cap_why=why, parts=cs, failed=fails, unknown=unk, stay_out=bool(fails), add=not fails,
               worth=_worth(f, px), gates_left=len(left), stop=left[0] if left else None, gates=[g for g in G if g["n"] == 5], chance_line=chance_of(fails, by))
    if not fails and (old and old > TOO_OLD or unk):    # not enough to say a word: then no number either
        too = old and old > TOO_OLD
        first = unk[0] if unk else {}
        return {**out, "strength": None, "cap_why": "", "chance_line": "", "tag": "Facts too old" if too else "Not checked: " + first["ask"],
                "why": f"Facts too old: the newest results on record are {old} days old." if too else f"{NO_FACTS}. " + first["found"]}
    return {**out, **decide(f, px, out, left, old)}


def chance_of(fails: list, by: dict) -> str:
    """The past figure of the check that failed, the strongest warning first."""
    ids = [x["id"] for x in fails]
    if not ids:                                         # it shows only under a failed check (round 6)
        return ""
    k = next((k for k in CHANCE_ORDER if k in ids), "failed")
    return CHANCE["spending" if k == "cash" and NOTHING_LEFT in by["cash"]["found"] else k]


ASK_SHORT = {"quality": "its return on its money", "debt": "its debt", "cash": "whether its profit is cash"}


def decide(f: dict, px: dict, r: dict, left: list, old: int | None) -> dict:
    """The word from the score's band, the one plain sentence why, and the few words beside the name in the list. The most
    important open thing comes first: a failed check, then an open problem, then the price."""
    n, issue = r["strength"], f.get("open_issue") or {}
    word, pw = band(n), price_words(f, px)
    high = pw if pw and pw["at"] in ("over", "above") else None
    also = f" And {high['say']}." if high else ""          # a price that is too high is named on every card (round 6)
    price = pw["say"][:1].upper() + pw["say"][1:] + "." if pw else ""
    said = lambda g: re.split(r"(?<=[.!?])\s+(?=[A-Z])", g["why"])[0] if g["n"] in (1, 2, 3) else g["why"]  # noqa: E731  the finding, not its small print
    gate = lambda *ns: next((said(g) for k in ns for g in left if g["n"] == k), said(left[0]) if left else "")  # noqa: E731
    if r["failed"]:
        ids = [x["id"] for x in r["failed"]]
        if "accounts_in_doubt" in ids:
            return {"signal": word, "tag": TAGS["accounts_in_doubt"], "why": WRONG, "not_rare": WRONG}
        full = [x["id"] for x in r["failed"] if not x.get("near")] or ids
        say = [SPENDING if k == "cash" and NOTHING_LEFT in next(x["found"] for x in r["failed"] if x["id"] == k) else SAY.get(k) or "its loan business looks weak" for k in full]
        many = {1: "One key check fails", 2: "Two key checks fail", 3: "Three key checks fail", 4: "Four key checks fail"}.get(len(full), f"{len(full)} key checks fail")
        near = len(full) == 1 and bool(r["failed"][0].get("near")) and full[0] == ids[0]
        if near:
            many = "One key check is missed by a little"
        why = f"{many}: {', '.join(say[:-1]) + ', and ' + say[-1] if len(say) > 1 else say[0]}."
        rare = gate(*({"quality": 1, "cash": 2, "debt": 3}.get(k, 4) for k in full)) if full[0] != "arm" else "Its loan business looks weak."
        tag = SHORT_TAG[full[0]] if near else TAGS_SPENDING if say[0] == SPENDING else TAGS.get(full[0], "Weak loan business")
        if high:
            both = (OVERSPENDS if tag == TAGS_SPENDING else tag) + ", price too high"
            tag = both if len(both) <= TAG_MAX else tag
        return {"signal": word, "tag": tag, "not_rare": rare, "why": why + also + ("" if word in ("Sell", "Reduce") or also else " That is a reason not to add, not to sell.")}
    marks = {c["id"]: c for c in r["parts"]}
    good = marks["quality"]["marks"] == 1 and not any(c.get("mixed") for c in r["parts"])
    head = "A good company, but " if good else "No key check fails, but "
    tag = "Price not judged" if not pw else pw["tag"] if good else pw["tag"].removeprefix("Good, but ")[:1].upper() + pw["tag"].removeprefix("Good, but ")[1:]
    rare = "" if not left else ("Too expensive: " + pw["say"].partition(": ")[2] + "." if high else gate(9) if pw and pw["at"] == "below" else said(left[0]))
    if word == "Buy":
        size = 2 if (1 - px["price"] / px["high"]) * 100 >= 50 else 5
        return {"signal": "Buy slowly", "tag": "A rare chance", "not_rare": "", "why": f"A rare chance: an excellent company, down a lot for a reason that can pass. At most {size}% of your share money, in three parts."}
    before = f"The facts are {old} days old, so check the newest results first. " if old else ""
    if not left:
        return {"signal": "Watch", "tag": "Close to a rare chance", "not_rare": "", "why": before + f"Every check for a rare chance passes, but the case is {n} and {BUY_AT} is needed."}
    if {g["n"] for g in left} <= WAIT:
        return {"signal": "Watch", "tag": "Good, but wait", "not_rare": left[0]["why"], "why": before + "An excellent company with a problem that can pass, but wait. " + left[0]["why"]}
    if issue:
        return {"signal": "Hold", "tag": issue["tag"], "not_rare": f"{issue['tag']}. {rare if high else ''}".strip(), "why": before + issue["say"] + " " + (price or "Its price could not be judged.")}
    if f.get("problem") and (marks["problem"]["marks"] or 0) < 1:
        first = next((x["text"] for x in f.get("against") or []), str(f["problem"]["what"]).rstrip(".") + ".")
        kind = f.get("problem", {}).get("name") or "Open problem"
        return {"signal": "Hold", "tag": tag if high else kind, "not_rare": rare if high else f"{kind}. {unshown(f['problem'])}",
                "why": before + (f"{price} And it has an open problem: {kind[:1].lower() + kind[1:]}." if high else f"A sound company with an open problem. {first}")}
    how = "its price could not be judged." if not pw else pw["say"] + "." if pw["at"] != "cheap" else "not a rare chance. " + rare
    return {"signal": "Hold", "tag": tag, "not_rare": rare, "why": before + head + how}


# ---------------------------------------------------------------------------------------------- when a failed check could change
MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December")


def next_on(text) -> dict | None:
    """The day or month of the next results in a sheet's own words: {"date": "2027-01-21" or "2027-01", "say", "full_year"}."""
    text = str(text or "")
    a, b = re.search(r"(\d{4})-(\d{2})-(\d{2})", text), re.search(rf"(?:(\d{{1,2}}|early|mid|late) )?({'|'.join(MONTHS)}) (\d{{4}})", text)
    if a:
        out = {"date": a[0], "say": f"{int(a[3])} {MONTHS[int(a[2]) - 1]} {a[1]}"}
    elif b:
        out = {"date": f"{b[3]}-{MONTHS.index(b[2]) + 1:02d}" + (f"-{int(b[1]):02d}" if b[1] and b[1].isdigit() else ""), "say": b[0]}
    else:
        return None
    return {**out, "full_year": bool(re.search(r"full.year", text, re.I))}


KEYS = {"quality": ("roce_after_tax",), "debt": ("ebit", "interest", "debt", "cash"), "cash": ("ocf", "capex", "pat")}


def rolled(f: dict, k: int) -> dict:
    """The sheet as if the last 12 months were its next k full years."""
    y = f["years"][-1]
    last, fy = {**y, **{x: v for x, v in (f.get("ttm") or {}).items() if x in FIGURES and num(v)}}, _fy(y["fy"]) or 0
    return {**f, "years": f["years"] + [{**last, "fy": str(fy + i)} for i in range(1, k + 1)]}


def just_short(f: dict, cid: str) -> bool:
    """Whether a failed check is a close call: it passes when the last 12 months stand in for its oldest year, or when one of
    its figures is 5% off in every year (the same small step as `inputs`)."""
    check, ttm = {"quality": c_quality, "debt": c_debt, "cash": c_cash}[cid], f.get("ttm") or {}
    if any(num(ttm.get(k)) for k in KEYS[cid]) and check(rolled(f, 1), False)["marks"]:
        return True
    shift = lambda d, key, k: {**d, key: d[key] * k} if num(d.get(key)) else d  # noqa: E731
    return any(check({**f, "years": [shift(y, key, k) for y in f["years"]], "ttm": shift(ttm, key, k)}, False)["marks"]
               for key in KEYS[cid] for k in (1 - NUDGE / 100, 1 + NUDGE / 100))


def when(f: dict, cid: str, t: datetime) -> str:
    """When the next accounts could change a failed check: the same check again, with the last 12 months standing in for the
    next full years. It says what would have to stay as it is; it is no forecast."""
    check, y = {"quality": c_quality, "debt": c_debt, "cash": c_cash}.get(cid), f["years"][-1]
    n, day = f.get("next_result") or {}, ""
    if n and str(n["date"]) >= f"{t:%Y-%m-%d}"[:len(str(n["date"]))]:
        day = ("on about " if len(n["date"]) > 7 else "in ") + n["say"]
    out = next((str((_src(f, r) or {}).get("date") or "") for r in ([y.get("source")] if not isinstance(y.get("source"), list) else y["source"])), "")
    gap = (int(n["date"][:4]) - int(out[:4])) * 12 + int(n["date"][5:7]) - int(out[5:7]) if day and re.match(r"\d{4}-\d{2}", out) else 0
    full = bool(day) and (n.get("full_year") or 9 <= gap <= 15)          # a yearly check moves with the full-year accounts only
    due = f" The next results are due {day}." if day else ""
    if not check:
        return due.strip()
    fy = _fy(y["fy"]) or 0
    for k in range(1, 9):
        if check(rolled(f, k))["marks"]:
            if k == 1:
                return f"Earliest change: the {fy + 1} accounts" + (f", due {day}" if full else "") + ", if this year ends like the last 12 months."
            return f"Earliest change: the {fy + k} accounts, if the business stays as it is now."
    return "If the business stays as it is now, this does not change." + due


# ---------------------------------------------------------------------------------------------- the rare chance block
SEARCH_DAYS = 45                        # a search is monthly; an older one no longer speaks for "this month"
MISSED = "Names came from press lists, so some, mainly smaller Indian ones, may be missing."
TAG_MAX = 40                            # the few words beside a name in the list
SHORT_MAX = 100                         # one line on the page: why it stops, and what would change it


def sheet_px(f: dict) -> dict:
    """The prices the sheet itself was written with, for a company the page has no price for."""
    p = f.get("price") or {}
    i = p.get("index") if isinstance(p.get("index"), dict) else {}
    x, down = i.get("close"), i.get("below_high_pct")
    return {"price": p.get("close"), "high": p.get("high_12m"), "low": p.get("low_12m"), "index": x,
            "index_high": i.get("high") or (x / (1 - down / 100) if num(x) and num(down) and down < 100 else None)}


def chance_block(cases: dict, search: dict | None = None, t: datetime | None = None) -> dict | None:
    """The block on top of the page, from {symbol: (name, case)}: up to two names that pass every gate, else the one or two
    closest and the ONE gate that stops each. `search`: the newest wider search (company_facts.json "search"); its names have
    no card, only this block, and code judges them like any other. No percentage here: a high score that stops at a gate
    must not read as a pass. None when no company is scored: then nothing can be said."""
    d = _day((search or {}).get("date"))
    fresh = bool(d and t and 0 <= (t.date() - d).days <= SEARCH_DAYS)
    judged = lambda c: bool(c and c.get("parts") and not c.get("grey"))  # noqa: E731  under investigation = not judged at all
    scored = {s: (n, c) for s, (n, c) in cases.items() if judged(c)}
    found = {s: (f["name"], company(f, sheet_px(f), t)) for s, f in ((search or {}).get("companies") or {}).items() if s not in scored} if fresh else {}
    every = {**scored, **{s: v for s, v in found.items() if judged(v[1])}}
    if not every:
        return None
    ok = sorted((s for s, (_, c) in every.items() if c["signal"] == "Buy slowly" and not c.get("wait")), key=lambda s: -every[s][1]["total"])
    near = [s for s, (_, c) in every.items() if s not in ok and not c["failed"] and not c["unknown"] and c["stop"]]
    near.sort(key=lambda s: (every[s][1]["gates_left"], -every[s][1]["total"]))
    if fresh:                                           # the search named its closest; the gate that stops each is worked out here
        near = [s for s in search.get("closest") or [] if s in found and s not in ok and not found[s][1]["failed"] and (found[s][1]["stop"] or {}).get("ok") is False] or near
    row = lambda s: {"symbol": s, "name": every[s][0]}  # noqa: E731
    # a word that waits for its 10 closes (card.steady): no buy on today's checks, or a rare chance that has not lasted yet
    held = [s for s, (_, c) in every.items() if c.get("wait") or (c.get("held") or {}).get("to") == "Buy slowly"]
    near = held + [s for s in near if s not in held]
    also = lambda c: "" if not c["unknown"] else f" {'One check' if len(c['unknown']) == 1 else ('Two' if len(c['unknown']) == 2 else str(len(c['unknown']))) + ' checks'} could not be made yet."  # noqa: E731

    def near_row(s: str) -> dict:                       # the gate comes from code; the sheet's own plain words are used only while they speak of that gate
        c = every[s][1]
        if s in held:
            top = c["held"].get("price")
            return {**row(s), "gate": "Price" if top or not c.get("wait") else (c["stop"] or {}).get("name") or "Score", "why": c.get("wait") or c["close"],
                    "change": f"A price of {top} or less." if top else re.split(r"(?<=[.!?])\s+(?=[A-Z])", c["buy_if"])[0] if c.get("wait") else "That many closes in a row."}
        f = ((search or {}).get("companies") or {}).get(s) or {}
        w = f.get("short") if s in found and (f.get("short") or {}).get("gate") == c["stop"]["name"] else {}
        return {**row(s), "gate": c["stop"]["name"], "why": (w.get("why") or c.get("not_rare") or c["stop"]["why"]) + also(c),
                "change": w.get("change") or re.split(r"(?<=[.!?])\s+(?=[A-Z])", c["buy_if"])[0]}
    return {"pass": [{**row(s), "why": every[s][1]["why"]} for s in ok[:MAX_NAMES]], "checked": len(every),
            "near": [] if ok else [near_row(s) for s in near[:MAX_NAMES]],
            "date": search["date"] if fresh else "", "missed": MISSED if fresh else "",
            "crash": any(g["n"] == 5 and g["ok"] is False and g["why"].startswith("The whole market") for _, c in cases.values() for g in (c or {}).get("gates") or [])}


# ---------------------------------------------------------------------------------------------- the assets
# Index funds, gold, silver and REITs are not companies: each kind has its own table, from assets.md and index_price.md
# (22 Dec 2026). What the studies said about price decides its weight: leaning by price did not help an index fund, so a
# cheap price earns a little and a dear one never counts against it; for the rest price is a label, not a mark.
# The price trend earns nothing since round 3 (22 Dec 2026): with one word for each band, five points for a price above its
# 200-day average would have turned Nifty 50 from Buy slowly to Hold on a price rule alone. The page still shows the trend.
_BROAD = (30, "Spread", "If one company fails, do you hardly notice?", True)          # the one free lunch
_LOW = (20, "Yearly cost", "Does the fund keep almost nothing for itself?", True)                           # a cost is certain, a gain is not
_CLOSE = (10, "Trading price", "Can you buy and sell it at what its shares are worth?", True)    # a gap is a hidden cost
_NOW = (5, "Latest research", "Do the latest facts speak for it?", False)                     # a view for months, not for 3 years
_RATES = "Are safe interest rates low, so that you miss little by holding it?"
ASSETS = {
    "index": {"broad": _BROAD, "record": (25, "Its 3-year record", "Did it beat cash in at least two of three past 3-year periods?", False),
              "cost": _LOW, "close": _CLOSE, "price": (10, "Price against its past", "Is it in the cheapest fifth of its last 20 years?", False),
              "now": _NOW},
    "momentum": {"broad": (25, *_BROAD[1:]), "record": (25, "Its 3-year record", "Did it beat cash in at least two of three past 3-year periods?", False),
                 "cost": _LOW, "close": _CLOSE, "lead": (15, "Against a plain index fund", "Did it beat a plain index fund over the last 5 years?", False),   # else why hold it
                 "now": _NOW},
    "gold": {"spread": (25, "When shares fall", "Does it hold up when shares fall?", False),                                                    # the only good reason to own it
             "record": (20, "Its 3-year record", "Was it higher after most 3-year periods?", False),
             "rates": (15, "Interest rates", _RATES, False),                                    # the driver with the best evidence
             "cost": (15, "Yearly cost", "Does the fund keep little for itself?", False), "buyers": (10, "Central banks", "Are central banks still buying more than usual?", False),
             "price": (10, "Price against its past", "Is it in the cheapest fifth of its last 20 years, after inflation?", False)},
    "silver": {"record": (20, "Its 3-year record", "Was it higher after most 3-year periods?", False),
               "calm": (20, "Price swings", "Was its worst year a fall of under 20%?", False),   # the reason to hold less of it than gold
               "supply": (15, "Supply", "Is less dug up than used?", False), "demand": (15, "Factory demand", "Is industry using more?", False),
               "cost": (15, "Yearly cost", "Does the fund keep little for itself?", False), "rates": (10, "Interest rates", _RATES, False)},
    # a trust listed only since 2019 has no 3-year record to judge: that check is left out and the rest counts to 100 (round 5)
    "reit": {"yield": (22, "Payout against a safe bond", "Is the payout, as a share of the price, above what a government bond pays?", False),
             "payout": (11, "Its payout", "Did it pay more per unit in the last four quarters than in the four before?", True),   # the payout is most of the return
             "debt": (28, "Its debt", "Is its debt under 35% of what its buildings are worth?", True),
             "full": (22, "Its buildings", "Do tenants fill at least 95% of the space?", False),
             "fixed": (11, "Interest on its debt", "Is most of its debt safe from rate rises?", False), "now": (6, *_NOW[1:])}}
ONE_OWNER = {"reit"}                    # one trust is one owner of a few buildings: like a single company it stays at ALONE_CAP
SMALL = {                               # gold and silver earn nothing by themselves, so a figure out of 100 would mislead: their own few figures, one word
    "gold": ("For spreading risk", "Good for spreading risk, but it earns nothing by itself.", "If you want gold, buy it through a gold fund and keep it to 5 to 10% of your money. No rush.", "Keep it within 5 to 10% of your money."),
    "silver": ("Swings hard, earns nothing", "It earns nothing by itself and swings harder than gold.", "If you want silver, buy it through a silver fund and keep it well below your gold. You can do without it.", "Keep it well below your gold.")}
RESEARCH_DAYS = 90
BOND_DAYS = 45                          # how long a government bond's yield may stand as the yardstick
FLAT_PAYOUT = 2.0                       # percent: a payout within this much of the year before has neither grown nor fallen
SOFT = {"record"}                       # a glide between the two lines, so that a point more or less never turns a word (round 8)
FLOOR = {"broad": (40, 25), "cost": (0.3, 1.0), "record": (200 / 3, 55), "debt": (35, 45), "full": (95, 85), "fixed": (75, 50),
         "rates": (0.5, 1.5), "calm": (-20, -30)}               # (full marks, half marks); low is good for cost, debt and rates


def grade(cid: str, x: dict):
    v, (full, half) = x.get("v"), FLOOR.get(cid, (1, 0.5))
    if cid == "close":
        m = 1 if v is True else 0 if v is False else None
    elif cid == "price":
        m = {"cheaper": 1, "usual": 0, "dearer": 0}.get(v)
    elif not num(v):
        m = None
    elif cid == "lead":
        m = 1 if v > 0 else 0
    elif cid in ("cost", "debt", "rates"):
        m = 1 if v <= full else 0.5 if v <= half else 0
    elif cid == "broad" and (x.get("largest_pct") or 0) > 25:
        m = 0
    else:
        m = 1 if v >= full else (0.5 + 0.5 * (v - half) / (full - half) if cid in SOFT else 0.5) if v >= half else 0
    if cid == "record" and m and (x.get("periods") or 0) < 5:
        m = 0
    return m if m is None or not num(x.get("max")) else min(m, x["max"])


ASSET_LABELS = [("companies", "v", "the number of companies in it"), ("companies", "largest_pct", "its largest company's share"), ("record", "v", "its 3-year record"),
                ("cost", "v", "its yearly cost"), ("lead", "v", "its lead over a plain index fund"), ("payout", "last_4", "its last four payouts"),
                ("payout", "before_4", "the four payouts before those"), ("debt", "v", "its debt"), ("full", "v", "the share of its space that is let"), ("fixed", "v", "the fixed part of its debt")]


def pay(facts: dict, live: dict, bond: dict | None) -> tuple:
    """A property trust's payout: ((points above the bond, what to say), (growth in percent, what to say)). Both from the
    last four quarters, one good or bad quarter turns neither."""
    x = facts.get("payout") or {}
    four, was, p = x.get("last_4"), x.get("before_4"), live.get("price") if num(live.get("price")) else x.get("price")
    y = four / p * 100 if num(four) and num(p) and p > 0 else None
    over = None if y is None or not bond else y - bond["pct"]
    grow = (four / was - 1) * 100 if num(four) and num(was) and was > 0 else None
    return ((over, "Not on record." if over is None else f"Its last four payouts are {y:.1f}% of the price. A government bond pays {bond['pct']:g}%."),
            (grow, "Not on record." if grow is None else f"Its last four payouts were together {pc(grow, 1)} {'higher' if grow >= 0 else 'lower'} than the four before."
             + (" That is about flat." if abs(grow) <= FLAT_PAYOUT else "")))


def asset(kind: str, facts: dict | None, live: dict | None, research: dict | None, t: datetime, bonds: dict | None = None) -> dict:
    """The case of one asset, with how sure its word is. `live`: {price, stale} from the price block; `research`: {lean, as_of}
    of its written case, with its first point `for` and `against` (they give the reason, never marks); `bonds`: what government bonds pay (load_bonds)."""
    live = {**(live or {})}
    if live.get("stale"):
        live["price"] = None
    raw = lambda f, x: _asset(kind, f, x, research, t, bonds)  # noqa: E731
    judge = lambda f, x: sturdy(raw(f, x), lambda: _tries(f, x), raw)  # noqa: E731
    out = judge(facts, live)
    if out["signal"] == "No signal yet":
        return out
    if kind in SMALL:
        return out
    out = sureness(out, _tries(facts, live), judge)
    return {**out, "beside": beside(out)}


def _tries(facts: dict, live: dict) -> list:
    """The figures of an asset, like inputs()."""
    tries = [(lambda k, c=c, key=key: ({**facts, c: {**facts[c], key: facts[c][key] * k}}, live), lambda n, k, name=name: f"if {name} were {n}% {_side(k)}", NUDGE)
             for c, key, name in ASSET_LABELS if isinstance(facts.get(c), dict) and num(facts[c].get(key))]
    if num(live.get("price")):
        tries.append((lambda k: (facts, {**live, "price": live["price"] * k}), lambda n, k: f"at a price {n}% {_side(k)}", NUDGE))
    return tries


def _asset(kind: str, facts: dict | None, live: dict, research: dict | None, t: datetime, bonds: dict | None) -> dict:
    out, table = _base({"kind": kind}, t), ASSETS.get(kind)
    out.update(stale=False, about=(facts or {}).get("about") or "")
    research = research or {}
    if not facts or not table:
        return {**out, "why": NO_FACTS + ".", "tag": NO_FACTS}
    cs, paid = [], pay(facts, live, (bonds or {}).get("IN")) if kind == "reit" else None
    for cid in table:
        x = facts.get({"broad": "companies", "yield": "payout"}.get(cid, cid)) or {}
        d = _day(x.get("date"))
        old = not d or (t.date() - d).days > (x.get("good_days") or 0)
        if cid == "now":
            d = _day(research.get("as_of"))
            m = {"for": 1, "balanced": 0.5, "against": 0}.get(research.get("lean")) if d and (t.date() - d).days <= RESEARCH_DAYS else None
            two = [(k, research.get(side) or {}) for k, side in (("A point for it", "for"), ("A point against it", "against"))] if m is not None else []
            two = [(k, x) for k, x in two if x.get("text")]
            say = {1: "The research on record speaks for it.", 0.5: "The research on record is mixed.", 0: "The research on record speaks against it."}.get(m) or "There is no recent research on record."
            cs.append(part(cid, m, " ".join([say, *(f"{k}: {x['text']}" for k, x in two)]), [{k: x.get(k) or "" for k in ("title", "publisher", "url", "date")} for _, x in two if x.get("publisher")] or None, table))
        elif cid in ("yield", "payout") and not (old and x):
            v, say = paid[cid == "payout"]
            # half marks from the bond up, full from one point above it; "barely grown" is never full marks (22 Dec 2026)
            m = None if v is None else (1 if v >= 1 else 0.5 if v >= 0 else 0) if cid == "yield" else 1 if v > FLAT_PAYOUT else 0 if v < -FLAT_PAYOUT else 0.5
            cs.append(part(cid, m, say, x.get("source"), table))
        else:
            m = None if old and x else grade(cid, x)
            say = x.get("say") or (f"It holds {x['v']} companies. The largest is {x['largest_pct']:g}% of it." if cid == "broad" and num(x.get("v")) and num(x.get("largest_pct")) else "Not on record.")
            word = {"cheaper": "cheap", "usual": "about usual", "dearer": "dear"}.get(x.get("v"), "") if cid == "price" and m is not None else ""
            cs.append(part(cid, m, f"The last reading, from {nice(d)}, is too old to use." if old and x else say, x.get("source"), table, word))
    lab = facts.get("label") or {}
    d = _day(lab.get("date"))
    out.update(share=facts.get("share") or "", note=facts.get("note") or None,
               label=lab.get("say") or "" if d and (t.date() - d).days <= (lab.get("good_days") or 0) else "")
    if kind in SMALL:
        tag, why, _, _ = SMALL[kind]
        rows = [{"name": c["name"], "found": "", "label": "", "text": c["found"], "why": "", "marks": c["marks"], "say": c["say"], "source": c["source"]} for c in cs]
        if all(c["marks"] is None for c in cs):
            return {**out, "why": NO_FACTS + ".", "tag": NO_FACTS}
        return {**out, "signal": "Small share only", "tag": tag, "why": why, "judged": f"judged as {kind}, on its own few figures", "five": rows, "unscored": "earns nothing"}
    fails = [{"id": c["id"], "name": c["name"], "found": c["found"]} for c in cs if c["must"] and c["marks"] == 0]
    unk = [{"name": c["name"], "found": c["found"]} for c in cs if c["must"] and c["marks"] is None]
    total = sum(c["points"] for c in cs)
    cap = FAIL_CAP if len(fails) > 1 else ONE_CAP if fails else UNKNOWN_CAP if unk else ALONE_CAP if kind in ONE_OWNER else None
    score = int(math.floor(min(total, 100 if cap is None else cap) + 1e-9))
    view = next((c for c in cs if c["id"] == "now"), None)       # a research lean moves points, but never makes a Reduce or a Sell by itself
    if view and not view["marks"]:
        fair = band(min(total + view["weight"] / 2, 100 if cap is None else cap))
        if band(score) != fair and fair != "Buy":
            score = next(at for at, w in BANDS if w == fair)
    floor = score < 45 and len(fails) < 2               # the same rule as for a company (round 7)
    score = 45 if floor else score
    out.update(strength=score, total=total, cap=cap, parts=cs, failed=fails, unknown=unk)
    out["cap_why"] = f"The checks add up to {math.floor(total)}. A Reduce needs two failed key checks. So it stops at 45, Hold." if floor else "" if cap is None or total <= cap else (
        f"{'Two key checks' if len(fails) > 1 else 'A key check'} failed, so the score cannot go above {cap}." if fails else
        f"A key check is not known, so the score cannot go above {UNKNOWN_CAP}." if unk else
        f"One trust alone stays at {ALONE_CAP} at most.")
    best = [f"{c['name'].lower()} {c['say']}" for c in sorted(cs, key=lambda c: -c["points"]) if c["marks"] == 1][:3]
    worst = next((c for c in sorted(cs, key=lambda c: -c["weight"]) if c["marks"] == 0), None)
    word = band(score)
    out["signal"] = {"Buy": "Buy slowly"}.get(word, word)
    if fails:
        out["why"], out["tag"] = f"{'A key check fails' if len(fails) == 1 else f'{len(fails)} key checks fail'}. {fails[0]['name']}: {next(c['say'] for c in cs if c['id'] == fails[0]['id'])}. {fails[0]['found']}", "A key check fails" if len(fails) == 1 else "Key checks fail"
    elif word == "Buy":
        out["tag"] = "Broad, low cost, long record" if kind == "index" else "Most checks pass"
        out["why"] = ("A strong home for long-term money: many companies, low cost, a long record. Price is no reason to wait with an index fund."
                      if kind == "index" else "The case is strong: " + ", ".join(best) + ".")
    elif word != "Hold":
        out["why"], out["tag"] = "Too few of the reasons to own it hold.", "Few reasons hold"
    else:
        under = next((c for c in cs if c["id"] == "yield" and c["marks"] == 0), None)
        out["tag"], out["why"] = (("Pays less than a bond", "It pays less than a government bond, so its payout has to keep growing.") if under else
                                  ("Behind a plain index fund", "It buys the 30 big shares that rose most lately, and over the last 5 years it has not beaten a plain index fund.") if kind == "momentum" and (worst or {}).get("id") == "lead" else
                                  ("Not enough for more", f"Its weakest check is {worst['name'][0].lower()}{worst['name'][1:]}: {worst['say']}." if worst else "The case is not strong enough to add more."))
    return out


def load_assets(path: Path | None = None) -> dict:
    """{symbol: figures}. An entry with an odd shape is left out: that asset shows "Not enough facts yet"."""
    try:
        rows = json.loads((path or ASSET_FACTS).read_text(encoding="utf-8")).get("assets") or {}
        return {k: v for k, v in rows.items() if isinstance(v, dict) and v.get("kind") in ASSETS
                and all(isinstance(v[c], dict) for c in ("companies", "label", *ASSETS[v["kind"]]) if c in v)}
    except FileNotFoundError:
        return {}
    except (OSError, ValueError, AttributeError):
        log.warning("asset facts could not be read")
        return {}


def load_bonds(t: datetime, path: Path | None = None, live: dict | None = None) -> dict:
    """{market: {pct, date, source}}: what a ten-year government bond pays, the yardstick for every share. An old reading is
    left out. `live`: India's own daily reading {yield, date}; the newer of the two counts everywhere (round 9)."""
    try:
        rows = json.loads((path or ASSET_FACTS).read_text(encoding="utf-8")).get("bonds") or {}
        rows = {k: v for k, v in rows.items() if num(v.get("pct")) and _day(v.get("date")) and (t.date() - _day(v["date"])).days <= BOND_DAYS}
        if live and num(live.get("yield")) and _day(live.get("date")) and "IN" in rows and live["date"] > rows["IN"]["date"]:
            rows["IN"] = {**rows["IN"], "pct": live["yield"], "date": live["date"], "source": {**(rows["IN"].get("source") or {}), "date": live["date"]}}
        return rows
    except (OSError, ValueError, AttributeError):
        return {}


# ---------------------------------------------------------------------------------------------- the facts on record
KINDS, MARKETS = ("company", "lender", "regulated", "fund"), ("IN", "US")
FIGURES = ("sales", "ebit", "interest", "pat", "ocf", "capex", "debt", "cash", "equity", "shares", "assets", "roce_after_tax")
PRIVATE = re.compile(r"^(position|qty|quantity|avg_cost|buy_price|bought|buy_date|holding|holdings|my_.*|owner(?!_earnings).*|own_target|target)$", re.I)


def problems(e) -> list[str]:
    """Everything wrong with one entry; an empty list means it can be used. A wrong entry is refused whole: that company
    then shows "Not enough facts yet"."""
    if not isinstance(e, dict):
        return ["not an entry"]
    out = []
    bad = lambda cond, text: out.append(text) if cond else None  # noqa: E731

    def private(v, at=""):
        for k, x in (v.items() if isinstance(v, dict) else enumerate(v) if isinstance(v, list) else ()):
            if isinstance(k, str) and PRIVATE.match(k):
                out.append(f"{at}{k}: a personal fact does not belong here")
            if isinstance(x, float) and not math.isfinite(x):
                out.append(f"{at}{k}: not a number")
            private(x, f"{at}{k}.")
    private(e)
    bad(not isinstance(e.get("symbol"), str) or not e.get("symbol"), "no symbol")
    bad(not isinstance(e.get("name"), str) or not e.get("name"), "no name")
    bad(e.get("kind") not in KINDS, "kind must be company, lender, regulated or fund")
    bad(e.get("market") not in MARKETS, "market must be IN or US")
    bad(not _day(e.get("as_of")), "as_of is not a date")
    n = e.get("next_result")
    bad(n is not None and not (isinstance(n, dict) and re.fullmatch(r"\d{4}-\d{2}(-\d{2})?", str(n.get("date"))) and n.get("say")), "next_result needs a date and its words")
    srcs = e.get("sources")
    if not isinstance(srcs, list) or any(not isinstance(s, dict) or not s.get("id") or not s.get("title") for s in srcs):
        return out + ["sources must be a list with an id and a title each"]
    ids = {s["id"] for s in srcs}
    bad(len(ids) != len(srcs), "two sources share an id")
    for s in srcs:
        bad(not str(s.get("url") or "").startswith(("https://", "http://")), f"source {s['id']} has no web address")

    def cited(where, ref, need=True):
        refs = ref if isinstance(ref, list) else [ref] if ref else []
        bad(need and not refs, f"{where}: no source")
        bad(any(r not in ids for r in refs), f"{where}: names a source that is not listed")
    ys = e.get("years")
    if not isinstance(ys, list) or any(not isinstance(y, dict) or not str(y.get("fy") or "") for y in ys):
        return out + ["years must be a list, each with its fy"]
    bad(e.get("kind") == "company" and not ys, "a company needs its years")
    order = [_fy(y["fy"]) for y in ys]
    bad(None in order or order != sorted(set(order)), "years must be in order, each once")
    for y in [*ys, *([e["ttm"]] if isinstance(e.get("ttm"), dict) else [])]:
        for k in FIGURES:
            bad(y.get(k) is not None and not num(y[k]), f"{y.get('fy') or 'ttm'} {k}: not a number")
        if any(num(y.get(k)) for k in FIGURES):
            cited(str(y.get("fy") or "ttm"), y.get("source"))
        r = y.get("roce_after_tax")
        bad(num(r) and not -300 < r < 500, f"{y.get('fy')}: return on capital {r} cannot be right")
        bad(any(num(y.get(k)) and y[k] < 0 for k in ("sales", "interest", "debt", "cash", "shares", "assets")), f"{y.get('fy')}: a figure that cannot be below zero is")
    v = [y["roce_after_tax"] for y in ys if num(y.get("roce_after_tax"))]
    bad(len(v) > 4 and max(map(abs, v)) < 1.5, "return on capital must be in percent, not a fraction")
    b = e.get("blockers")
    bad(b is not None and (not isinstance(b, dict) or set(b) - set(BLOCKERS)), "blockers: an unknown name")
    for k, x in (b.items() if isinstance(b, dict) else ()):
        bad(not isinstance(x, dict) or not (x.get("value") is None or isinstance(x["value"], bool)), f"blocker {k}: value must be true, false or null")
        if isinstance(x, dict) and x.get("value") is not None:
            cited(f"blocker {k}", x.get("source"))
        bad(isinstance(x, dict) and x.get("kind") not in (None, "wrong", "open"), f"blocker {k}: kind must be wrong or open")
    p = e.get("problem")
    if p is not None:
        if not isinstance(p, dict) or not p.get("what") or not _day(p.get("date")) or not isinstance(p.get("answers"), dict):
            out.append("problem needs what, date and answers")
        else:
            bad(set(p["answers"]) - set(QUESTIONS), "problem: an unknown question")
            bad(not isinstance(p.get("name") or "", str) or len(p.get("name") or "") > 30, "problem: its name is a few words")
            for q, a in p["answers"].items():
                if not isinstance(a, dict) or a.get("verdict") not in ("reversible", "broken", "unknown"):
                    out.append(f"problem {q}: verdict must be reversible, broken or unknown")
                elif a["verdict"] != "unknown":
                    cited(f"problem {q}", a.get("source"))
    w = e.get("worth")
    if w is not None:
        if not isinstance(w, dict):
            out.append("worth must be an object or null")
        elif w.get("middle") is not None:
            x = [w.get(k) for k in ("bad", "middle", "good")]
            bad(not all(num(n) and n > 0 for n in x) or x != sorted(x), "worth: bad, middle and good must rise and be above zero")
            bad(not w.get("method") or not w.get("inputs"), "worth: no method or inputs, so nobody could repeat it")
            o = w.get("open")
            bad(o is not None and not (isinstance(o, dict) and all(num(o.get(k)) and o[k] > 0 for k in ("middle", "multiple"))), "worth: open needs its middle and its multiple")
    f = e.get("forecasts")
    bad(f is not None and not isinstance(f, dict), "forecasts must be an object or null")
    if isinstance(f, dict):
        bad(any(f.get(k) is not None and not num(f[k]) for k in ("change_3m_pct", "cut_3y_pct")), "forecasts: not a number")
        if num(f.get("change_3m_pct")) or num(f.get("cut_3y_pct")) or f.get("direction") in ("up", "flat", "down", "down a little"):
            cited("forecasts", f.get("source"))
    r = e.get("price")
    bad(r is not None and not isinstance(r, dict), "price must be an object or null")
    for side in ("for", "against"):
        xs = e.get(side) or []
        if not isinstance(xs, list) or any(not isinstance(x, dict) or not x.get("text") for x in xs):
            out.append(f"{side}: each line needs its text")
        else:
            for x in xs:
                cited(side, x.get("source"))
    bad(any(e.get(k) is not None and not isinstance(e[k], str) for k in ("buy_if", "sell_if")), "buy_if and sell_if must be text")
    for part_, what_ in (("five", "figure"), ("arm", "lending arm")):
        v5 = e.get(part_)
        if v5 is not None:
            ok5 = isinstance(v5, list) and all(isinstance(x, dict) and all(isinstance(x.get(k) or "", str) for k in ("name", "value", "before", "why", "line", "note")) and x.get("name") and x.get("value") for x in v5)
            bad(not ok5, f"{part_}: each figure needs a name and a value, in words")
            for x in v5 if ok5 else ():
                cited(f"{what_} {x['name']}", x.get("source"))
    mu = e.get("multiple")
    if mu is not None:
        ok5 = isinstance(mu, dict) and all(num(mu.get(k)) and mu[k] > 0 for k in ("now", "average", "at_price")) and all(isinstance(mu.get(k), str) and mu[k] for k in ("of", "since"))
        bad(not ok5, "multiple: it needs now, average and at_price above zero, and of and since in words")
        cited("multiple", mu.get("source") if isinstance(mu, dict) else None)
    g = e.get("legal")
    if g is not None:                                   # court cases and inquiries: what was found, or that nothing was, with the day and the places
        ok5 = isinstance(g, dict) and _day(g.get("on")) and isinstance(g.get("where"), str) and g["where"] and isinstance(g.get("matters"), list)
        bad(not ok5, "legal: it needs the day (on), the places searched (where) and its matters, an empty list when none")
        for m in g["matters"] if ok5 else ():
            if not isinstance(m, dict) or m.get("kind") not in LEGAL or not isinstance(m.get("what"), str) or not m["what"] or not re.match(r"\d{4}-\d{2}", str(m.get("date"))):
                out.append(f"legal: each matter needs a kind ({', '.join(LEGAL)}), what and a date")
            else:
                bad(m.get("claim") is not None and not (num(m["claim"]) and m["claim"] >= 0), "legal: a claim must be a number")
                bad(m["kind"] == "settled" and not (num(m.get("owed")) and m["owed"] >= 0), "legal: a settled matter must say what is still owed, 0 when nothing")
                bad(m["kind"] != "settled" and m.get("owed") is not None, "legal: only a settled or final bill is owed; a disputed one is a claim")
                cited("legal", m.get("source"))
    w = e.get("worth")
    if isinstance(g, dict) and isinstance(g.get("matters"), list) and isinstance(w, dict) and w.get("middle") is not None and not out:
        b, due = w.get("bills_off"), owed(e)                      # each bill counts once: what is owed is taken off the worth, all of it and nothing else
        bad(bool(due) != bool(b) or b is not None and not (isinstance(b, dict) and b.get("amount") == due and num(b.get("per_share")) and b["per_share"] > 0 and isinstance(b.get("what"), str) and b["what"]),
            f"worth: the settled bills still owed ({due:g}) must be taken off it, with their amount, per_share and what")
    n = e.get("news")
    if n is not None:
        bad(not isinstance(n, dict) or not _day(n.get("date")) or not isinstance(n.get("text"), str) or not n["text"], "news needs a date and its text")
        cited("news", n.get("source") if isinstance(n, dict) else None)
    oi = e.get("open_issue")
    if oi is not None:                                  # the real open matter, named first on the card
        ok5 = isinstance(oi, dict) and all(isinstance(oi.get(k), str) and oi[k] for k in ("say", "tag")) and isinstance(oi.get("turn") or "", str)
        bad(not ok5 or len(oi["tag"]) > TAG_MAX, f"open_issue: it needs say and tag (at most {TAG_MAX} characters)")
        cited("open_issue", oi.get("source") if isinstance(oi, dict) else None)
    bad(e.get("year_end") is not None and e["year_end"] not in MONTHS, "year_end must be a month")
    bad(e.get("left_out") is not None and not isinstance(e["left_out"], str), "left_out must be text")
    sh = e.get("short")
    if sh is not None:                                  # two plain lines for the rare chance block, and the gate they speak of
        bad(not isinstance(sh, dict) or sh.get("gate") not in GATE_NAMES.values() or not all(isinstance(sh.get(k), str) and 0 < len(sh[k]) <= SHORT_MAX for k in ("why", "change")),
            f"short: it needs a gate, and why and change of at most {SHORT_MAX} characters")
    return out


def _fy(v) -> int | None:
    """The year a financial year ends in: "FY26", "FY2026", "2025-26", "2025", "year to Mar 2026" -> 2026, 2025."""
    m = re.search(r"(20\d\d)\s*[-/\u2013]\s*(\d\d)\b", str(v))
    if m:
        return int(m[1][:2] + m[2])
    m = re.findall(r"20\d\d", str(v))
    if m:
        return int(m[-1])
    m = re.search(r"FY\s*'?(\d\d)\b", str(v), re.I)
    return 2000 + int(m[1]) if m else None


def load(path: Path | None = None) -> dict:
    """{symbol: entry}, only the entries that pass `problems`. A missing or broken file is an empty one: the page never breaks."""
    try:
        d = json.loads((path or FACTS).read_text(encoding="utf-8"))
        rows = d.get("companies") if isinstance(d, dict) else None
        rows = rows if isinstance(rows, dict) else {}
    except FileNotFoundError:
        return {}
    except (OSError, ValueError):
        log.warning("company facts could not be read")
        return {}
    out = {}
    for sym, e in rows.items():
        try:
            why = problems(e) or ([] if e["symbol"] == sym else ["the symbol does not match"])
        except Exception:  # noqa: BLE001  an odd shape is a broken entry, never a broken page
            why = ["its shape is not right"]
        if why:
            log.warning("facts for %s refused: %s", sym, "; ".join(why[:3]))
        else:
            out[sym] = e
    return out


# ---------------------------------------------------------------------------------------------- putting fact sheets on record
KEEP = ("symbol", "name", "kind", "market", "currency", "unit", "as_of", "last_result", "sources", "years", "ttm", "judge", "blockers", "problem", "worth",
        "price", "forecasts", "for", "against", "buy_if", "sell_if", "next_result", "short", "five", "left_out", "arm", "multiple", "open_issue", "year_end", "legal", "news")
PLAIN = ((re.compile(r"free cash flow", re.I), "cash left after all spending"), (re.compile(r"\bP/E\b"), "price to profit"),
         (re.compile(r"\bcapex\b", re.I), "spending on buildings and equipment"), (re.compile(r"return on capital", re.I), "profit on the money in the business"), (re.compile(r" \(core capital\)", re.I), ""), (re.compile(r"\bcore capital\b", re.I), "own money kept against losses"),
         (re.compile(r"\bI found\b"), "we found"), (re.compile(r"\bI may\b"), "we may"),
         (re.compile(r"\bour middle worth\b"), "our fair price"), (re.compile(r"^Operating profit\b"), "Profit before interest and tax"), (re.compile(r"\boperating profit\b"), "profit before interest and tax"))     # words a first-time reader stopped at (22 Dec 2026)
_Q = {"1": ("April to June", -1), "2": ("July to September", -1), "3": ("October to December", -1), "4": ("January to March", 0)}
_YEAR = lambda y: int(y) + (2000 if len(y) == 2 else 0)  # noqa: E731
SIMPLE = ((re.compile(r"\bQ([1-4]) ?FY ?((?:20)?\d\d)\b"), lambda m: f"{_Q[m[1]][0]} {_YEAR(m[2]) + _Q[m[1]][1]}"),        # an Indian money year ends in March
          (re.compile(r"\bfrom FY ?((?:20)?\d\d) to FY ?((?:20)?\d\d)\b"), lambda m: f"from the year to March {_YEAR(m[1])} to the year to March {_YEAR(m[2])}"),
          (re.compile(r"^FY ?((?:20)?\d\d)\b"), lambda m: f"Year to March {_YEAR(m[1])}"),
          (re.compile(r"\bFY ?((?:20)?\d\d)\b"), lambda m: f"the year to March {_YEAR(m[1])}"),
          (re.compile(r"\bthe parent index\b"), "the plain basket it is picked from"), (re.compile(r"\btrails its parent\b"), "trails the plain basket"), (re.compile(r"\bits parent\b"), "the plain basket"),
          (re.compile(r"\bthe parent's\b"), "the plain basket's"), (re.compile(r"\bstarting yield\b"), "starting payout"), (re.compile(r"\bREITs\b"), "property trusts"), (re.compile(r"(?<!\w )\bREIT\b"), "property trust"),
          (re.compile(r"^Yield\b(?! on)"), "Payout as a share of the price"), (re.compile(r"^Yield on this year's guidance"), "This year's expected payout as a share of the price"),
          (re.compile(r"\bincome yield\b"), "payout"), (re.compile(r"(\d+) ?bps? \(([^)]+)\)"), r"\2"), (re.compile(r"\bslab rate\b"), "own income tax rate"), (re.compile(r"\bslab-taxed interest\b"), "interest taxed at your own rate"),
          (re.compile(r"\brepo rate\b"), "central bank's main rate"), (re.compile(r"10% basic duty and 5% farm cess"), "10% import tax and 5% for farm projects"),
          (re.compile(r"Surcharge and cess are extra"), "Smaller extra taxes come on top"),
          (re.compile(r"\bI would\b"), "we would"), (re.compile(r"\bI see\b"), "We see"), (re.compile(r"\bI found\b"), "we found"))


def simple(v, key: str = ""):
    """An asset's research text in everyday words, for the page only: quotes, sources and the saved case stay as they are."""
    if isinstance(v, dict):
        return {k: x if k in ("sources", "quote", "url", "id", "source_id", "source_ids") else simple(x, k) for k, x in v.items()}
    if isinstance(v, list):
        return [simple(x) for x in v]
    if isinstance(v, str):
        for a, b in SIMPLE:
            v = a.sub(b, v)
    return v


# Short forms in a quote. The quote itself stays exact, so one plain sentence stands in front of it (message D, 22 Dec 2026)
QUOTE_WORDS = ((r"\bYoY\b", "YoY", "compared with a year earlier"), (r"\bQoQ\b", "QoQ", "compared with three months earlier"), (r"\by-t-d\b", "y-t-d", "since 1 January"),
               (r"\bPAT\b", "PAT", "profit after tax"), (r"\bNOI\b", "NOI", "rent left after the costs of running the buildings"), (r"\bDPU\b", "DPU", "the payout for each unit"),
               (r"\bNet Asset Value\b", "Net Asset Value", "the stated value of the buildings less the debt"), (r"\bLTV\b", "LTV", "debt as a share of what the buildings are worth"),
               (r"\bMSF\b", "MSF", "million square feet"), (r"\bGCCs\b", "GCCs", "foreign firms' own offices in India"),
               (r"\bSPVs\b|\bSpecial Purpose Vehicles\b", "SPVs", "the companies through which the trust owns its buildings"), (r"\bMREIT\b", "MREIT", "this trust"),
               (r"\d ?bps?\b|\bbasis points\b", "basis points", "hundredths of a percentage point"), (r"\bCAGR\b|\bcompound annual growth rate\b", "CAGR", "the average growth a year"),
               (r"\bforward earnings\b", "forward earnings", "the profit expected for the next year"), (r"\bslab rate\b", "slab rate", "your own income tax rate"),
               (r"\bAUM\b", "AUM", "the money in the fund"), (r"\bEPS\b", "EPS", "profit for each share"))


def quote_words(quote) -> str:
    """One plain sentence for the short forms in a quote, "" when it has none."""
    q = str(quote or "")
    hit = [(w if w in q else m[0].lstrip("0123456789 "), say) for at, w, say in QUOTE_WORDS for m in [re.search(at, q)] if m]
    return f"In the quote, {listed([f'"{w}" stands for {say}' for w, say in hit], 9)}." if hit else ""


def with_quote_words(case: dict | None) -> dict | None:
    """A written case for the page: every quote with short forms gets its plain sentence."""
    if not case:
        return case
    say = lambda p: {**p, "quote_words": quote_words(p.get("quote"))} if quote_words(p.get("quote")) else p  # noqa: E731
    return {**case, **{side: [say(p) for p in case.get(side) or []] for side in ("for", "against")}}


def with_answers(case: dict | None, facts: dict | None, t: datetime) -> dict | None:
    """A gap the research could not close, but a check on the same card has since: the page shows the answer in its place, so
    the card never says two things (round 9). The stored research is not touched. facts.answered: [{check, gap: how it starts, now}]"""
    ok = [x for x in (facts or {}).get("answered") or [] for c in [(facts.get(x["check"]) or {})] if _day(c.get("date")) and (t.date() - _day(c["date"])).days <= (c.get("good_days") or 0)]
    if not case or not ok:
        return case
    return {**case, "gaps": [next((x["now"] for x in ok if str(g).startswith(x["gap"])), g) for g in case.get("gaps") or []]}


LENDER_WORDS = re.compile(r"owns a lender, ([^.]+)\.")


def _tidy(v):
    """Plain dashes and spaces in every text; the page's words use no long dash."""
    if isinstance(v, str):
        return re.sub(r"[^\S\n]+", " ", re.sub(r"(?<=\d)\s*[\u2013\u2014]\s*(?=\d)", " to ", v).replace(" \u2014 ", ", ").replace("\u2014", ", ").replace("\u2013", "-").replace("my middle worth", "our fair price")).strip()
    return {k: _tidy(x) for k, x in v.items()} if isinstance(v, dict) else [_tidy(x) for x in v] if isinstance(v, list) else v


def plain(v):
    """The card's own sentences in everyday words."""
    if isinstance(v, str):
        for a, b in PLAIN:
            v = a.sub(lambda m, b=b: b[0].upper() + b[1:] if m[0][0].isupper() and m.start() == 0 else b, v)
        return v
    return v


def normal(d: dict) -> dict:
    """A research helper's sheet in the one shape `problems` checks. It moves things, it never fills in a figure."""
    e = _tidy({k: d[k] for k in KEEP if k in d})
    e["symbol"] = str(e.get("symbol") or "").upper().removesuffix(".NS")
    e["symbol"] = {"MM": "M&M", "M_M": "M&M"}.get(e["symbol"], e["symbol"])     # a file name cannot always carry the "&"
    e["market"] = {"INDIA": "IN", "USA": "US", "NSE": "IN"}.get(str(e.get("market")).upper(), e.get("market"))
    e.setdefault("currency", {"IN": "INR", "US": "USD"}.get(e.get("market"), ""))
    rows, years = e.get("years") or [], []
    for y in rows if isinstance(rows, list) else []:
        if isinstance(y, dict):
            (years.append(y) if not re.search(r"ttm|ltm|twelve|12 months|quarter", str(y.get("fy")), re.I) else e.setdefault("ttm", y))
    if isinstance(rows, list):
        e["years"] = sorted(years, key=lambda y: _fy(y.get("fy")) or 0)
    alone = d.get("use_for_checks") == "without_finance_arm" and LENDER_WORDS.search(str(d.get("finance_arm") or ""))
    if alone:                                           # a lender inside a group: its loans are its goods, so return, debt and cash are read without it
        e["left_out"] = f"Its loan business, {alone[1]}, is left out of return, debt and cash: borrowing is how a lender works."
        ids0 = [x.get("id") for x in e.get("sources") or [] if isinstance(x, dict) and "India Ratings" in str(x.get("publisher"))]
        for y in years:
            a = y.get("without_finance_arm") or {}
            y["group"] = {**{k: y.get(k) for k in ("ebit", "interest", "ocf", "debt", "cash")}, "roce_after_tax": y.get("roce_after_tax_whole_group")}
            y.update({k: a.get(k) for k in ("ebit", "interest", "ocf")}, debt=None, cash=None)
            if str(a.get("net_cash") or "").startswith("yes"):
                y.update(net_cash=True, net_cash_source=ids0[:1] or None)
        if isinstance(e.get("ttm"), dict):              # the newest 12 months are on record for the whole group only
            e["ttm"] = {k: v for k, v in e["ttm"].items() if k not in ("ebit", "interest", "ocf", "debt", "cash")}
    for y in years:                                     # a one-off gain a sheet names in words: "includes a one-off paper gain of 15,128.81"
        m = re.search(r"Net profit includes a one-off paper gain of ([\d,.]*\d)", str(y.get("note") or ""))
        if m:
            y["one_off"] = float(m[1].replace(",", ""))
    e["five"] = next((d[k] for k in d if k.endswith("_figures") and k != "lender_figures" and isinstance(d[k], list)), None) if "five" not in d else e["five"]
    if e["five"] is None:
        del e["five"]
    if isinstance(d.get("lender_figures"), list) and "arm" not in e:
        e["arm"] = _tidy(d["lender_figures"])
    for name, of in (("price_to_book", "its own money behind each share"), ("price_to_profit", "a year's profit per share")):
        m = d.get(name)
        if isinstance(m, dict) and num(m.get("now")) and num(m.get("average_10y")) and num((e.get("price") or {}).get("close")):
            late = m.get("average_since_merger")         # the lower of the two averages, so an old better time does not flatter it
            low = num(late) and late < m["average_10y"]
            e["multiple"] = {"now": m["now"], "average": late if low else m["average_10y"], "at_price": e["price"]["close"], "of": of,
                             "since": "since its merger" if low else "over ten years", "source": m.get("source"), **({"last12": m["last_12_months"]} if num(m.get("last_12_months")) else {})}
    row = lambda y: {k: y[k] for k in ("fy", *FIGURES, "tax_rate_used", "source", "one_off", "group", "net_cash", "net_cash_source") if k in y} | ({"fy": re.sub(r"\s*\(.*?\)", "", str(y["fy"]))} if "fy" in y else {})  # noqa: E731
    if isinstance(e.get("years"), list):
        e["years"] = [row(y) for y in e["years"]]
    new = d.get("newest_12_months")
    if isinstance(new, dict) and "ttm" not in e:        # the twelve months' sums, with the balance of their last day
        e["ttm"] = {**new, **{k: v for k, v in (new.get("balance") or {}).items() if k in FIGURES}}
    if isinstance(e.get("ttm"), dict):
        e["ttm"] = row(e["ttm"])
    if d.get("currency_unit") and not e.get("unit"):
        e["unit"] = _tidy(re.sub(r"\s*\(.*", "", str(d["currency_unit"])))
    if not isinstance(e.get("next_result"), dict):
        e["next_result"] = next_on(e.get("next_result"))
    ids = {x.get("id"): x for x in e.get("sources") or [] if isinstance(x, dict)}
    for y in [*(e.get("years") or []), e.get("ttm")]:   # "SEC; free cash flow from FY25" names two sources
        if isinstance(y, dict) and isinstance(y.get("source"), str) and y["source"] not in ids:
            y["source"] = [w for w in re.findall(r"[\w-]+", y["source"]) if w in ids] or y["source"]
    ref = (e.get("ttm") or {}).get("source") or (e["years"][-1].get("source") if e.get("years") else None)
    days = [str((ids.get(r) or {}).get("date") or "")[:10] for r in (ref if isinstance(ref, list) else [ref])]
    days = [d + "-01" if len(d) == 7 else d for d in days if d]
    if not e.get("last_result") and days:               # the day of the newest result the newest figures come from
        e["last_result"] = max(days)
    p = e.get("price")
    if isinstance(p, dict) and not p.get("low_date"):   # the low in a sheet's own words
        words = str(p.get("low_note") or "")
        m = re.search(rf"\$([\d,.]+\d) on (\d{{1,2}}) ({'|'.join(MONTHS)}) (\d{{4}})", words)
        if m:
            p.update(low_12m=float(m[1].replace(",", "")), low_date=f"{m[4]}-{MONTHS.index(m[3]) + 1:02d}-{int(m[2]):02d}")
        elif re.match(r"No new 12-month low in the last three months", words):
            p["quiet_3m"] = True
    b = e.get("blockers")
    if isinstance(b, dict) and any(not isinstance(v, dict) for v in b.values()):
        note, src = b.get("note") or "", b.get("source")
        flat = {k.removesuffix("_in_a_year"): v for k, v in b.items() if k not in ("note", "source")}
        e["blockers"] = {k: v if isinstance(v, dict) else {"value": v if src else None, "why": note if v or v is None or not src else "", "source": src} for k, v in flat.items()}
    for v in (e.get("blockers") or {}).values() if isinstance(e.get("blockers"), dict) else ():
        if isinstance(v, dict) and "verdict" in v and "value" not in v:         # "yes" = there is such a warning sign
            v["value"] = {"yes": True, "no": False, "not applicable": False}.get(str(v.pop("verdict")).lower())
            v["value"] = v["value"] if v.get("source") else None
    doubt = (e.get("blockers") or {}).get("accounts_in_doubt") if isinstance(e.get("blockers"), dict) else None
    if isinstance(doubt, dict) and doubt.get("value") is True and not doubt.get("kind"):
        doubt["kind"] = "open" if re.search(r"no past figure (was|has been|were) (found )?wrong", str(doubt.get("why")), re.I) else "wrong"
    for ans in ((e.get("problem") or {}).get("answers") or {}).values() if isinstance(e.get("problem"), dict) else ():
        if isinstance(ans, dict):                       # "yes" = the good answer (buffett.md section 3), "no" = the bad one
            ans["verdict"] = {"yes": "reversible", "no": "broken"}.get(str(ans.get("verdict")).lower(), "unknown" if str(ans.get("verdict")).startswith("not known") else ans.get("verdict"))
    w = e.get("worth")
    if isinstance(w, dict) and num(w.get("bad")) and num(w.get("middle")) and w["bad"] >= w["middle"] * MEET:
        e["worth"] = w = {"bad": None, "middle": None, "good": None, "source": w.get("source"),
                          "why": "We could not work out a usable worth: our worst case came out as high as our middle case, so the sums do not hold together."}
    if isinstance(w, dict):
        refs = e["worth"].get("source")
        if not refs or any(r not in ids for r in (refs if isinstance(refs, list) else [refs])):
            e["worth"]["source"] = None                 # worked out by us from the inputs beside it
        if not num(e["worth"].get("middle")):
            e["worth"]["why"] = e["worth"].get("why") or e["worth"].get("why_hard_to_judge") or e["worth"].get("method") or ""
    if d.get("worth_note") and not e.get("worth"):
        e["worth"] = {"bad": None, "middle": None, "good": None, "why": _tidy(d["worth_note"].get("why") or "" if isinstance(d["worth_note"], dict) else str(d["worth_note"]))}
    for part_, k in (("worth", "why"), ("problem", "what")):
        if isinstance(e.get(part_), dict) and e[part_].get(k):
            e[part_][k] = plain(e[part_][k])
    f = e.get("forecasts")
    if isinstance(f, dict):
        f["direction"] = {"flat to up": "flat", "mixed, about flat": "mixed"}.get(str(f.get("direction")), f.get("direction"))
    if isinstance(f, dict) and str(f.get("direction")).startswith("down"):
        words = str(f.get("size") or f.get("detail") or "")
        m = re.search(r"(?:cut of|average of the \w+ is|(just under)) (\d+(?:\.\d+)?)%|(\d+(?:\.\d+)?)% lower", words) if "profit" in words.lower() else None
        if m and not num(f.get("change_3m_pct")):       # the size the sheet states in words
            f["change_3m_pct"] = -(float(m[2] or m[3]) - (0.05 if m[1] else 0))
        f["direction"] = "down a little" if f["direction"] != "down" else "down"
    for side in ("for", "against"):
        e[side] = [{**x, "text": plain(x.get("text"))} if isinstance(x, dict) else {"text": plain(x)} for x in e.get(side) or []]
    for k in ("buy_if", "sell_if"):
        if isinstance(e.get(k), dict):
            e[k] = e[k].get("text") or ""
        elif isinstance(e.get(k), list):
            e[k] = " ".join(str(x) for x in e[k])
        e[k] = plain(e.get(k) or "")
    return e


def take_in(folder: Path, path: Path | None = None) -> list[str]:
    """Check every DIR/*.json and put the good ones on record; a refused sheet leaves the old entry as it was."""
    path, out, book = path or FACTS, [], _book(path or FACTS)
    for p in sorted(folder.glob("*.json")):
        try:
            e = normal(json.loads(p.read_text(encoding="utf-8")))
            why = problems(e)
        except Exception as x:  # noqa: BLE001  a broken sheet is reported, the others still go in
            e, why = {}, [f"could not be read ({type(x).__name__})"]
        if why:
            out.append(f"REFUSED {p.name}: " + "; ".join(why[:6]))
        else:
            book["companies"][e["symbol"]] = e
            out.append(f"ok {e['symbol']}")
    _keep(path, book)
    return out


def take_search(folder: Path, day: str, closest: list, path: Path | None = None) -> list[str]:
    """Put a wider search for a rare chance on record: its sheets, its day and the names it came closest with. These companies
    get no card, so their reasons for and against (often without a source) are left out."""
    path, out, rows = path or FACTS, [], {}
    for p in sorted(folder.glob("*.json")):
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
            e = normal({**d, "for": [], "against": []})
            why = problems(e)
        except Exception as x:  # noqa: BLE001
            e, why = {}, [f"could not be read ({type(x).__name__})"]
        if why:
            out.append(f"REFUSED {p.name}: " + "; ".join(why[:6]))
        else:
            rows[e["symbol"]] = e
            out.append(f"ok {e['symbol']}")
    if not _day(day) or not rows or any(s not in rows for s in closest):
        return out + ["REFUSED search: it needs a day, and a good sheet for each closest name"]
    _keep(path, {**_book(path), "search": {"date": day, "closest": closest, "companies": rows}})
    return out


def _book(path: Path) -> dict:
    try:
        book = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        book = {}
    return book if isinstance(book, dict) and isinstance(book.get("companies"), dict) else {"companies": {}}


def _keep(path: Path, book: dict) -> None:
    book = {"_note": "Public figures only, a source on each. Checked by equity/case.py `problems`; put in by `python -m equity.case import DIR`.",
            "companies": dict(sorted(book["companies"].items())), **({"search": book["search"]} if book.get("search") else {})}
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(book, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    tmp.replace(path)


def load_search(path: Path | None = None) -> dict | None:
    """The newest search, its broken sheets left out; None without one."""
    s = _book(path or FACTS).get("search")
    if not isinstance(s, dict) or not isinstance(s.get("companies"), dict):
        return None
    return {"date": s.get("date"), "closest": [x for x in s.get("closest") or [] if isinstance(x, str)] if isinstance(s.get("closest"), list) else [],
            "companies": {k: f for k, f in s["companies"].items() if not problems(f)}}


# ---------------------------------------------------------------------------------------------- every score, kept
_last_rows: dict = {}


def basis(c: dict, *facts) -> str:
    """A short mark of every figure a case rests on except its price: when it changes, a result, a filed figure or an event
    came in; when it does not, only the price or the calendar can have moved the word (card.steady)."""
    known = [c["stale"], c["grey"], sorted(x["name"] for x in c["unknown"])]
    return hashlib.sha1(json.dumps([facts, known], sort_keys=True, default=str).encode()).hexdigest()[:12]


def log_scores(path: Path, cases: dict, t: datetime) -> int:
    """Append-only: one line for each card on the first run of a day, and again when its score or signal changes, with the
    marks and the price it rested on, so the score can be tested later. {ref: (case, price)}. Rows are never changed."""
    seen = _last_rows.get(path)
    if seen is None:
        seen = _last_rows[path] = {}
        for r in _log_rows(path):
            seen[r["ref"]] = (r["at"][:10], r["strength"], r["signal"], r.get("rules") or "")
    rows, day = [], t.isoformat(timespec="seconds")
    for ref, (c, price) in cases.items():
        if not c or c.get("signal") in (None, "No signal yet", "Not scored") or seen.get(ref) == (day[:10], c["strength"], c["signal"], RULES):
            continue
        rows.append({"at": day, "ref": ref, "strength": c["strength"], "signal": c["signal"], "cap": c["cap"], "price": price if num(price) else None,
                     "facts": c.get("as_of") or "", "marks": {p["id"]: p["marks"] for p in c["parts"]}, "rules": RULES,
                     "basis": c.get("basis") or "", "fails": [x.get("id") for x in c["failed"]],
                     **({"held": c["held"]["to"]} if c.get("held") else {}),
                     **({"text": c["changed"]["text"]} if (c.get("changed") or {}).get("to") == c["signal"] and c["changed"].get("date") == day[:10] and c["changed"].get("text") else {})})
    if rows:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as fh:
            fh.write("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows))
        for r in rows:
            seen[r["ref"]] = (day[:10], r["strength"], r["signal"], RULES)
    return len(rows)


def _log_rows(path: Path) -> list[dict]:
    out = []
    if path.exists():
        for ln in path.read_text(encoding="utf-8", errors="replace").splitlines():
            try:
                r = json.loads(ln)
                out.append({**r, "ref": r["ref"], "at": str(r["at"]), "strength": r["strength"], "signal": r["signal"]})
            except (ValueError, KeyError, TypeError):
                continue
    return out


_past: dict = {}


def past(path: Path) -> dict:
    """{ref: {since, date, from, to, ours, text, last, rules, agreed}} from the log of every score shown: the day of the first
    line, the last time the word of the facts changed and why, and `agreed`: the last day on which the word shown was also the
    word of that day's price {day, price, basis, marks, fails}. Read again only when the file grew."""
    try:
        size = path.stat().st_size
    except OSError:
        return {}
    if _past.get(path, (None,))[0] != size:
        out: dict = {}
        for r in _log_rows(path):
            p = out.setdefault(r["ref"], {"since": r["at"][:10], "last": r["signal"], "rules": r.get("rules") or ""})
            if r["signal"] != p["last"]:
                p.update({"date": r["at"][:10], "from": p["last"], "to": r["signal"], "ours": (r.get("rules") or "") != p["rules"], "text": r.get("text") or ""})
            if not r.get("held"):
                p["agreed"] = {"day": r["at"][:10], **{k: r.get(k) for k in ("price", "basis", "marks", "fails")}}
            p.update(last=r["signal"], rules=r.get("rules") or "")
        _past[path] = (size, out)
    return _past[path][1]


def changed(c: dict, p: dict | None, t: datetime) -> dict:
    """"What changed" for every card, from public facts alone: {date, from, to, text}, or {since} when nothing did."""
    p = p or {}
    if p.get("last") and p["last"] != c["signal"] and c["signal"] != "No signal yet":        # it changed since the last line of the log
        p = {**p, "date": f"{t:%Y-%m-%d}", "from": p["last"], "to": c["signal"], "ours": p.get("rules") != RULES, "text": c.get("moved") or ""}
    if p.get("from"):
        return {"date": p["date"], "from": p["from"], "to": p["to"], "text": OURS if p["ours"] else p.get("text") or ""}
    return {"since": p.get("since") or f"{t:%Y-%m-%d}"}


OURS = "We changed how we score. The company did not change."


def main(argv: list[str]) -> int:
    if len(argv) == 2 and argv[0] == "import":
        lines = take_in(Path(argv[1]))
        print("\n".join(lines) or "No sheets found.")
        return int(any(x.startswith("REFUSED") for x in lines))
    if len(argv) >= 4 and argv[0] == "search":          # search DIR 2026-12-22 ADBE INFY (the closest first)
        lines = take_search(Path(argv[1]), argv[2], argv[3:])
        print("\n".join(lines))
        return int(any(x.startswith("REFUSED") for x in lines))
    if argv == ["show"]:
        for sym, f in load().items():
            c = company(f, sheet_px(f), datetime.now().astimezone())       # the sheet's own prices; the page uses today's
            print(f"{sym}: {c['strength'] if c['strength'] is not None else '-'} {c['signal']}. {c['why']} {c['cap_why']} [{c['tag']}] {c['sure']}")
            for x in c["parts"]:
                print(f"    {x['points']:>4g}/{x['weight']:<3} {x['name']}: {x['say']}. {x['found']}")
            if c["stop"]:
                print(f"    First gate not passed: {c['stop']['name']} {c['stop']['why']} ({c['gates_left']} left)")
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
