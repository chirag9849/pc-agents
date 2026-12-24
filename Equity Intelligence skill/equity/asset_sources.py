"""Free evidence for an asset's case (2026-12-22): fixed pages per kind of asset, fetched by this code, plus the newest
headlines from Google News. No Claude call here. Claude later sees only these numbered documents and may cite only them.

    plan_for(asset)      the pages, each tied to one driver (what it should tell us)
    fetch_page(src)      one page as text, or a true reason why not
    gather(asset, ...)   -> (documents, gaps)
    check(...)           `python -m equity --check-asset-sources`: every planned page once, reached / refused / no text

Safety: https only; only the hosts in the plan, also for every redirect; at most 3 MB and 25 seconds a page; HTML only
(reading a PDF would need the pypdf package, which this agent does not install, so a PDF is a named gap). A page is data:
its tags are dropped here and < > are replaced, so nothing in it can close the fence it is put in for Claude.
"""
from __future__ import annotations

import logging
import re
import time
from datetime import datetime, timedelta
from html.parser import HTMLParser
from urllib.parse import urljoin, urlparse

import requests

from . import core

log = logging.getLogger("equity")
MAX_BYTES, MAX_SECONDS, MAX_HOPS = 3_000_000, 25, 4
DOC_CHARS, TOTAL_CHARS = 7000, 45000        # what Claude is given: per page, and for one asset
MIN_TEXT = 400                              # fewer readable characters than this is no page
HEADLINES, HEAD_DAYS = 12, 45


# ---------------------------------------------------------------------------------------------- the plan
def _s(sid, driver, publisher, typ, url, needs, follow=None, n=1, pick="first", then="", drop=None, hosts=()):
    """One planned page. needs: a word pattern the text must hold, else the page has changed. follow: the page is only a
    list; read the first (or, pick="max", the newest by address) `n` links whose address matches, `then` = one of the
    report's own chapters. drop: lines never to use (Screener's yield for a trust leaves out most of its payout)."""
    return {"id": sid, "driver": driver, "publisher": publisher, "type": typ, "url": url, "needs": needs, "follow": follow,
            "n": n, "pick": pick, "then": then, "drop": drop, "hosts": [urlparse(url).hostname, *hosts]}


_FED = _s("fed", "US interest rates", "US Federal Reserve", "official",
          "https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm", r"federal funds rate",
          follow=r"/newsevents/pressreleases/monetary\d{8}a\.htm$", pick="max")
_RBI = _s("rbi", "Indian interest rates", "Trading Economics", "news", "https://tradingeconomics.com/india/interest-rate",
          r"repo rate")
_BOND = _s("bond", "India's 10-year government bond yield", "Trading Economics", "news",
           "https://tradingeconomics.com/india/government-bond-yield", r"10Y|10-year")
_ECON = _s("economy", "Indian growth and inflation", "India Brand Equity Foundation", "official",
           "https://www.ibef.org/economy/monthly-economic-report", r"GDP|inflation")


def _city(slug: str, name: str) -> dict:
    return _s("market", f"Office demand and new supply in {name}", "Cushman & Wakefield", "primary",
              f"https://www.cushmanwakefield.com/en/india/insights/marketbeat-india/{slug}-marketbeat", r"vacancy|leasing|supply")


PLANS = {
    "gold": [
        _s("wgc_demand", "World gold demand", "World Gold Council", "primary",
           "https://www.gold.org/goldhub/research/gold-demand-trends", r"tonnes|\bt\b",
           follow=r"/gold-demand-trends-(q\d|full-year)-\d{4}$"),
        _s("wgc_banks", "Central-bank buying", "World Gold Council", "primary",
           "https://www.gold.org/goldhub/research/gold-demand-trends", r"central bank",
           follow=r"/gold-demand-trends-(q\d|full-year)-\d{4}$", then="/central-banks"),
        _s("wgc_market", "Gold funds, rates and the dollar", "World Gold Council", "primary",
           "https://www.gold.org/goldhub/research/gold-market-commentary", r"gold"),
        _FED],
    "silver": [
        _s("si_balance", "Silver supply and demand", "The Silver Institute", "primary",
           "https://silverinstitute.org/silver-supply-demand/", r"deficit|demand"),
        _s("si_news", "Industrial and solar demand", "The Silver Institute", "primary",
           "https://silverinstitute.org/category/press-releases/", r"silver", follow=r"silverinstitute\.org/(?!all-|[a-z0-9-]*survey)"
           r"(?=[a-z0-9-]*(market|deficit|demand|supply|industr|invest))[a-z0-9-]{25,}/$",
           n=2),
        _FED],
    "reit": [_BOND, _RBI],
    "index": [
        _s("valuation", "Valuation of the Nifty 50", "Screener", "news", "https://www.screener.in/company/NIFTY/", r"P/E"),
        _ECON, _RBI],
    "momentum": [
        _s("method", "How the index picks its shares", "NSE Indices", "primary",
           "https://www.niftyindices.com/indices/equity/strategy-indices/nifty200-momentum-30", r"momentum",
           drop=r"(?i)^nifty[^.,|]*$"),
        _ECON, _RBI],
}
SYMBOL_PLANS = {
    "EMBASSY": [
        _s("company", "Occupancy, rents and payouts", "Embassy Office Parks REIT", "company",
           "https://www.embassyofficeparks.com/investors/", r"occupancy|distribution|NOI"),
        _s("accounts", "Income, debt and payouts on record", "Screener", "news",
           "https://www.screener.in/company/EMBASSY/consolidated/", r"Borrowings|Sales",
           drop=r"Dividend (Yield|Payout)|P/E"),
        _city("bengaluru", "Bengaluru")],
    "MINDSPACE": [
        _s("company", "Occupancy, rents and payouts", "Mindspace Business Parks REIT", "company",
           "https://www.mindspacereit.com/investor-relations/overview", r"occupancy|distribution|NOI"),
        _s("accounts", "Income, debt and payouts on record", "Screener", "news",
           "https://www.screener.in/company/MINDSPACE/consolidated/", r"Borrowings|Sales",
           drop=r"Dividend (Yield|Payout)|P/E")],
    "BIRET": [
        _s("company", "Occupancy, rents and payouts", "Brookfield India Real Estate Trust", "company",
           "https://www.brookfieldindiareit.in/", r"occupancy|distribution|sq"),
        _s("accounts", "Income, debt and payouts on record", "Screener", "news",
           "https://www.screener.in/company/BIRET/consolidated/", r"Borrowings|Sales",
           drop=r"Dividend (Yield|Payout)|P/E"),
        _city("delhi-ncr", "Delhi NCR")],
    "NXST": [
        _s("company", "Occupancy, tenant sales and payouts", "Nexus Select Trust", "company",
           "https://www.nexusselecttrust.com/investor-relation", r"occupancy|distribution|consumption"),
        _s("accounts", "Income, debt and payouts on record", "Screener", "news",
           "https://www.screener.in/company/NXST/consolidated/", r"Borrowings|Sales",
           drop=r"Dividend (Yield|Payout)|P/E")],
}
NEWS = {    # Google News searches per kind; {name} is the asset's own name. Free, titles only.
    "gold": ["gold demand central bank buying", "gold ETF inflows India", "gold import duty India"],
    "silver": ["silver demand solar deficit", "silver ETF India", "silver import duty India"],
    "reit": ["\"{name}\" occupancy OR distribution OR acquisition OR results", "India office REIT leasing"],
    "index": ["Nifty 50 earnings growth valuation", "FPI flows Indian equities", "RBI repo rate policy"],
    "momentum": ["momentum index fund India Nifty 200 Momentum 30", "momentum factor investing India"],
}
NEWS_NAME = {"EMBASSY": "Embassy Office Parks", "MINDSPACE": "Mindspace Business Parks", "BIRET": "Brookfield India",
             "NXST": "Nexus Select Trust"}
NEWS_KEEP = {   # a headline must name the subject itself
    "gold": r"\bgold\b", "silver": r"\bsilver\b", "reit": r"\breits?\b|\boffice\b|{name}",
    "index": r"nifty|\bfpis?\b|\bfiis?\b|\brbi\b|earnings", "momentum": r"momentum"}
# headlines about today's price or a chart are not research (the case may not rest on price)
PRICE_TALK = re.compile(r"(price|rate)s? today|today'?s? (gold|silver) (price|rate)|gold,? silver (price|rate)|technical|"
                        r"\bchart|support|resistance|intraday|should you (buy|sell|invest)|stocks? to (buy|watch)|horoscope|"
                        r"share price|tumbl|\bslid(e|es|ing)\b|sell-?off|top performers|highest .{0,12}returns|(soar|surge|jump|crash|plunge|slip|gain|fall|rise|drop|rall)\w* .{0,25}(₹|rs\.?|\$|%)", re.I)


def plan_for(a: dict) -> list[dict]:
    return SYMBOL_PLANS.get(a["symbol"], []) + PLANS.get(a["kind"], [])


# ---------------------------------------------------------------------------------------------- one page, safely
class Refused(Exception):
    """Why a page gave nothing. `kind`: "refused" (the site or our own safety rule) or "no text"."""

    def __init__(self, kind: str, why: str):
        super().__init__(why)
        self.kind, self.why = kind, why


def allowed(url: str, hosts) -> bool:
    """https, the standard port, no name or password in it, and a planned host exactly."""
    try:
        u = urlparse(url)
        port = u.port
    except ValueError:
        return False
    return u.scheme == "https" and port in (None, 443) and u.username is None and u.password is None \
        and (u.hostname or "").lower() in hosts


def _get(url: str, hosts) -> tuple[str, str]:
    """(final address, HTML). Redirects are followed by hand so that each hop is checked before it is asked for."""
    end = time.monotonic() + MAX_SECONDS
    for _ in range(MAX_HOPS + 1):
        if not allowed(url, hosts):
            raise Refused("refused", "it sent us to a site that is not on the plan")
        try:
            with requests.get(url, headers=core.UA, timeout=(8, 12), stream=True, allow_redirects=False) as r:
                if r.status_code in (301, 302, 303, 307, 308) and r.headers.get("location"):
                    url = urljoin(url, r.headers["location"])
                    continue
                if r.status_code in (401, 403, 406, 429, 451):
                    raise Refused("refused", f"the site refused our reader (code {r.status_code})")
                if r.status_code != 200:
                    raise Refused("refused", f"the page is gone or the site is down (code {r.status_code})")
                kind = (r.headers.get("content-type") or "").lower()
                if "pdf" in kind:
                    raise Refused("no text", "it is a PDF, which this agent cannot read")
                if "html" not in kind:
                    raise Refused("no text", "it is not a web page")
                buf = bytearray()
                for chunk in r.iter_content(65536):
                    buf += chunk
                    if len(buf) > MAX_BYTES:
                        raise Refused("refused", "the page is too large")
                    if time.monotonic() > end:
                        raise Refused("refused", "the page took too long")
                m = re.search(r"charset=([\w-]+)", kind) or re.search(rb"<meta[^>]+charset=[\"']?([\w-]+)", bytes(buf[:4096]))
                enc = (m.group(1).decode() if m and isinstance(m.group(1), bytes) else m.group(1)) if m else "utf-8"
                try:
                    return url, bytes(buf).decode(enc, "replace")
                except LookupError:
                    return url, bytes(buf).decode("utf-8", "replace")
        except requests.RequestException as e:
            raise Refused("refused", "the site did not answer" if not isinstance(e, requests.TooManyRedirects)
                          else "the page keeps sending us on") from e
    raise Refused("refused", "the page keeps sending us on")


# ---------------------------------------------------------------------------------------------- HTML to text
_SKIP = {"script", "style", "noscript", "template", "svg", "nav", "footer", "select", "iframe", "form"}
_HARD = {"script", "style", "noscript", "template", "svg"}
_INLINE = {"a", "button", "span", "b", "i", "em", "strong", "sup", "sub", "small", "font", "u", "abbr", "time", "mark", "label", "img", "code"}
_VOID = {"br", "img", "input", "meta", "link", "hr", "source", "area", "base", "col", "embed", "track", "wbr"}


_WALL = re.compile(r"access denied|enable javascript|captcha|just a moment|unusual traffic|are you a robot|request unsuccessful", re.I)
_FACTS = re.compile(r"\d")
_TOPIC = re.compile(r"demand|supply|deficit|surplus|central bank|inflow|outflow|interest rate|repo|yield|inflation|occupancy|"
                    r"leas|rent|distribution|payout|debt|borrowing|loan|acqui|NOI|net asset value|\bNAV\b|P/E|earnings|valuation|"
                    r"dividend|momentum|rebalanc|volatil|solar|industrial|growth|GDP|risk|dollar|rupee|duty|tariff|tonnes|"
                    r"million ounces|vacanc|tenant|consumption", re.I)
_ARCHIVE = re.compile(r"[A-Z][a-z]+ (19|20)\d\d$|\d$")      # a blog's month list, a lone digit
_BOILER = re.compile(r"cookie|all rights reserved|disclaimer|warrant(y|ies)|liabilit|copyright|©|privacy policy|subscribe|"
                     r"skip to|forward-looking statements|past performance|without (the )?prior|social media|log ?in\b|"
                     r"sign ?up|javascript|using your browser|programing language|tab is minimi[sz]ed|"
                     r"^(current price|high / low|intraday (high|low)|52.week|today's open|previous close|% change)|"
                     r"\.gov website|newsletter|terms (of|and)", re.I)


class _Text(HTMLParser):
    def __init__(self, skip):
        super().__init__(convert_charrefs=True)
        self.skip, self.stack, self.out, self.links, self.menu, self.title, self.date = skip, [], [], [], [], "", ""
        self._t, self.cell = False, 0

    def handle_starttag(self, tag, attrs):
        at = dict(attrs)
        if tag == "a" and at.get("href"):
            (self.menu if self.stack else self.links).append(at["href"])
        if tag == "meta":
            k = (at.get("property") or at.get("name") or "").lower()
            if k in ("article:published_time", "article:modified_time", "date", "dcterms.date", "og:updated_time"):
                self.date = self.date or (at.get("content") or "")[:10]
        if tag == "title" and not self.title:
            self._t = True
        if tag in self.skip:
            self.stack.append(tag)
        elif not self.stack:
            if tag in ("td", "th"):
                self.cell = 1
            elif tag in ("tr", "table"):
                self.cell = 0
            self.out.append(" | " if tag in ("td", "th") else " " if tag in _INLINE or self.cell else "\n")

    def handle_endtag(self, tag):
        if tag == "title":
            self._t = False
        if tag in self.stack:                        # a tag left open inside closes with it
            while self.stack.pop() != tag:
                pass
        elif tag in ("tr", "table"):
            self.cell = 0
            self.out.append("\n")
        elif not self.stack and tag not in _INLINE and tag not in ("td", "th"):
            self.out.append(" " if self.cell else "\n")

    def handle_data(self, d):
        if self._t:
            self.title += d
        elif not self.stack:
            self.out.append(re.sub(r"\s+", " ", d))     # a line break in the source is only a space on the page


def squash(s: str) -> str:
    """One spelling for spaces, quotes and dashes, and no < or >: used on every page and on every quote compared to it."""
    s = s.replace("<", "(").replace(">", ")")
    for a, b in (("\ufb03", "ffi"), ("\ufb04", "ffl"), ("\ufb00", "ff"), ("\ufb01", "fi"), ("\ufb02", "fl")):
        s = s.replace(a, b)
    s = re.sub("[\u2018\u2019\u201a\u2032]", "'", re.sub("[\u201c\u201d\u201e\u2033]", '"', s))
    s = re.sub("[\u2010-\u2015\u2212]", "-", re.sub("[\u200b-\u200f\u2060\ufeff\u00ad]", "", s))
    return re.sub(r"\s+", " ", s).strip()


_LD_DATE = re.compile(r'"(?:datePublished|dateModified)"\s*:\s*"(\d{4}-\d{2}-\d{2})')


def html_text(html: str) -> dict:
    """{"title", "date", "text", "links"}: the readable lines of a page, without menus, scripts and forms."""
    p = None
    for skip in (_SKIP, _HARD):                         # a menu that is never closed would swallow the page: read it plainly
        p = _Text(skip)
        p.feed(html)
        p.close()
        lines, seen = [], set()
        for ln in "".join(p.out).split("\n"):
            ln = re.sub(r"(\| )+\|", "|", squash(ln)).strip(" |")
            if not ln or ln in seen or _ARCHIVE.match(ln) or _BOILER.search(ln):
                continue
            if len(ln) > 40:                            # a repeated menu line; a repeated figure must stay
                seen.add(ln)
            lines.append(ln)
        lines = [x for i, x in enumerate(lines) if len(x) > 30 or _FACTS.search(x) or _TOPIC.search(x)
                 or any(_FACTS.search(y) and len(y) < 30 for y in lines[max(0, i - 1):i] + lines[i + 1:i + 2])]
        text = "\n".join(lines)
        if len(text) >= MIN_TEXT:
            break
    m = _LD_DATE.search(html)
    d = p.date if core.DATE_OK.match(p.date) else m.group(1) if m else ""
    return {"title": squash(p.title)[:160], "date": d, "text": text, "links": p.links or p.menu,
            "wall": len(text) < 1500 and bool(_WALL.search("".join(p.out)[:4000]))}


def _worth(i: int, x: str) -> int:
    fig = bool(_FACTS.search(x))
    return 3 * (i < 4) + min(3, len(_TOPIC.findall(x))) + fig + (len(x) > 80) - 3 * (not fig and len(x) < 60)


def pick_text(text: str, limit: int = DOC_CHARS) -> str:
    """The parts of a long page worth sending: its opening, then the lines with topic words and figures, in page order."""
    if len(text) <= limit:
        return text
    lines = text.split("\n")
    order = sorted(range(len(lines)), key=lambda i: (-_worth(i, lines[i]), i))
    keep, used = set(), 0
    for i in order:
        n = min(len(lines[i]), 1500) + 1
        if used + n > limit:
            continue
        keep.add(i)
        used += n
    out, last = [], -1
    for i in sorted(keep):
        if i != last + 1:
            out.append("[...]")                         # so that a quote can never run across a gap
        out.append(lines[i][:1500])
        last = i
    return "\n".join(out)


_MON = "jan feb mar apr may jun jul aug sep oct nov dec".split()
_DAY = re.compile(r"\b(?:([A-Z][a-z]{2,8})\.? (\d{1,2}),? (20\d\d)|(\d{1,2}) ([A-Z][a-z]{2,8}),? (20\d\d))\b")


def report_date(url: str, text: str) -> str:
    """A report's own date: from its address (…20261209a.htm), else the first date near its top; "" when there is none."""
    m = re.search(r"(20\d\d)(\d\d)(\d\d)\D", url)
    got = [m.groups()] if m else []
    for x in _DAY.finditer(text[:1500]):
        mon, d, y = (x[1], x[2], x[3]) if x[1] else (x[5], x[4], x[6])
        if mon[:3].lower() in _MON:
            got.append((y, _MON.index(mon[:3].lower()) + 1, d))
    for y, mo, d in got:
        try:
            day = datetime(int(y), int(mo), int(d)).date()
        except ValueError:
            continue
        if day <= core.now().date():
            return day.isoformat()
    return ""


def _pages(src: dict) -> list[tuple[str, dict]]:
    url, html = _get(src["url"], src["hosts"])
    page = html_text(html)
    if not src["follow"]:
        return [(url, page)]
    links = [u for u in dict.fromkeys(urljoin(url, x).split("#")[0].split("?")[0] for x in page["links"])
             if re.search(src["follow"], u) and allowed(u, src["hosts"]) and u != url]
    if src["pick"] == "max":
        links.sort(reverse=True)
    if not links:
        raise Refused("no text", "the list page no longer links to the report")
    out = []
    for u in links[:src["n"]]:
        u2, html = _get(u + src["then"], src["hosts"])
        p = html_text(html)
        p["date"] = p["date"] or report_date(u2, p["text"])
        out.append((u2, p))
    return out


def fetch_page(src: dict) -> list[dict]:
    """The page(s) of one planned source as documents (no id yet). Raises Refused with a plain reason."""
    out = []
    for url, p in _pages(src):
        if src["drop"]:
            p["text"] = "\n".join(x for x in p["text"].split("\n") if not re.search(src["drop"], x))
        if p["wall"]:
            raise Refused("refused", "the site asked for a robot check")
        if len(p["text"]) < MIN_TEXT:
            raise Refused("no text", "it has almost no readable text (a script draws it)")
        if not re.search(src["needs"], p["text"], re.I):
            raise Refused("no text", "it no longer holds what we read it for")
        out.append({"driver": src["driver"], "publisher": src["publisher"], "type": src["type"], "title": p["title"] or src["driver"],
                    "url": url, "date": p["date"], "text": pick_text(p["text"])})
    return out


# ---------------------------------------------------------------------------------------------- headlines
def headlines(a: dict, t: datetime, params: str, days: int = HEAD_DAYS, limit: int = HEADLINES) -> list[dict]:
    """The newest headlines about this asset from known outlets (core.REPUTED). Titles only: Google hides the article."""
    name = NEWS_NAME.get(a["symbol"], re.sub(r"\s*\(.*?\)", "", a["name"]))
    keep = re.compile(NEWS_KEEP.get(a["kind"], "{name}").replace("{name}", re.escape(name)), re.I)
    cut, seen, out = core.iso(t - timedelta(days=days)), set(), []
    for q in NEWS.get(a["kind"], []):
        for n in core.rss(q.replace("{name}", name) + f" when:{days}d", params, limit=40, suffix=False):
            k = core._norm_title(n["title"])
            if k in seen or not n["at"] or n["at"] < cut or not core.REPUTED.search(n["source"] or "") \
                    or core.LOW_SOURCES.search(n["source"] or "") or not keep.search(n["title"]) or PRICE_TALK.search(n["title"]):
                continue
            seen.add(k)
            out.append(dict(n, own=bool(re.search(re.escape(name), n["title"], re.I))))
    out.sort(key=lambda n: (n["own"], n["at"]), reverse=True)
    return out[:limit]


# ---------------------------------------------------------------------------------------------- the documents of one asset
def gather(a: dict, t: datetime, params: str = "hl=en-IN&gl=IN&ceid=IN:en", own: list | None = None) -> tuple[list[dict], list[str]]:
    """(documents, gaps). Each document: id, driver, publisher, type, title, url, date, text. A planned page that failed is
    one plain line in gaps, never silence. own: documents this agent worked out itself (a REIT's yield)."""
    docs, gaps = list(own or []), []
    for src in plan_for(a):
        try:
            docs += fetch_page(src)
        except Refused as e:
            log.info("asset source %s %s: %s", a["symbol"], src["id"], e.why)
            gaps.append(f"{src['driver']} ({src['publisher']}): {e.why}.")
        except Exception:  # noqa: BLE001  one odd page never stops the others
            log.exception("asset source %s %s failed", a["symbol"], src["id"])
            gaps.append(f"{src['driver']} ({src['publisher']}): the page could not be read.")
    heads = headlines(a, t, params)
    if not heads:
        gaps.append("Recent news: no headline from a known outlet was found.")
    docs += [{"driver": "Recent news", "publisher": n["source"], "type": "news", "title": squash(n["title"]), "url": n["url"],
              "date": n["at"][:10], "text": squash(n["title"]), "headline": True} for n in heads]
    total, out, cut = 0, [], []
    for d in docs:
        if total + len(d["text"]) > TOTAL_CHARS:
            cut.append(d)
            continue
        total += len(d["text"])
        out.append(dict(d, id=f"s{len(out) + 1}"))
    gaps += [f"{d['driver']} ({d['publisher']}): left out, the pages were too long together." for d in cut if not d.get("headline")]
    return out, gaps


def check(listed: list[dict], out=print, dump: bool = False) -> dict:
    """Every planned page once, free: one line each. Returns the counts."""
    n, seen = {"reached": 0, "refused": 0, "no text": 0}, {}
    for a in listed:
        out(f"\n{a['symbol']}  {a['name']}")
        for src in plan_for(a):
            key = (src["url"], src["follow"], src["then"])
            if key not in seen:
                try:
                    ds = fetch_page(src)
                    seen[key] = ("reached", f"{sum(len(d['text']) for d in ds)} characters, "
                                 + ", ".join((d["date"] or "no date") + " " + d["url"] for d in ds), ds)
                except Refused as e:
                    seen[key] = (e.kind, e.why, [])
                except Exception as e:  # noqa: BLE001
                    seen[key] = ("refused", type(e).__name__, [])
                n[seen[key][0]] += 1
            state, why, ds = seen[key]
            out(f"  {state:<8} {src['driver']} ({src['publisher']}): {why}")
            if dump:
                for d in ds:
                    out("    ---- " + d["title"] + "\n    " + d["text"].replace("\n", "\n    "))
        heads = headlines(a, core.now(), "hl=en-IN&gl=IN&ceid=IN:en")
        out(f"  {'reached' if heads else 'no text':<8} Recent news (Google News, known outlets only): {len(heads)} headlines")
        if dump:
            for h in heads:
                out(f"    {h['at'][:10]} {h['source']}: {h['title']}")
    out(f"\n{n['reached']} reached, {n['refused']} refused, {n['no text']} without text.")
    return n
