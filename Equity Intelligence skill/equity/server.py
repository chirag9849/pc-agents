"""HTTP service on 127.0.0.1:8784 (local callers only).
GET /                     the page (ui/index.html; ui/* and /_shared/sui/* as on the site)
GET /api/state            dashboard JSON (see SKILL.md)
GET /api/ledger?day=&agent=  the day dial (shared ledger)
GET /api/health           {ok, uptime_s, last_cycle, last_error, feeds: {yahoo, rss}} for the orchestrator's supervisor
POST /api/trigger         run a refresh now
POST /api/owner/act       {ref, action, args}: mutestock / unmutestock / review on stock:<TICKER>, plus done / snooze /
                          mute / unmute / note on stock and ping refs (a design rule, _shared/OWNER_ACTIONS.md);
                          addstock on stock:new (or stock:<TICKER>): the owner's "+ Add stock" form (core.add_stock);
                          removestock / restorestock / position on stock:<TICKER>: remove a stock (kept in an archive),
                          add it back, buy more / sell some (core.stock_act)"""
from __future__ import annotations

import json
import logging
import mimetypes
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, unquote, urlparse

from . import core
from .core import ledger

import localonly  # noqa: E402  (_shared/live, on the path via core; refuses other websites' requests)

log = logging.getLogger("equity")
UI = core.ROOT / "ui"


# ---- health (read by the orchestrator's supervisor) ----------------------------------------
# Feed failures are counted from core's own warnings ("price fetch failed for ...", "rss failed
# for ...") so core.py stays untouched. A cycle is "bad" for a feed when half or more of its
# fetches failed; `bad_cycles` counts bad cycles in a row (0 after a good one).
STARTED = time.time()
HEALTH = {"cycles": 0, "last_cycle": None, "last_cycle_s": None, "last_ok": None, "last_error": None,
          "last_error_at": None, "running": False,
          "feeds": {f: {"calls": 0, "failed": 0, "bad_cycles": 0, "last_failed_at": None} for f in ("yahoo", "rss")}}
_cyc = {"yahoo": [0, 0], "rss": [0, 0]}          # this cycle: [calls, failed]
_hlock = threading.Lock()


class _FeedFails(logging.Handler):
    def emit(self, record):
        msg = record.getMessage()
        f = "yahoo" if msg.startswith("price fetch failed") else "rss" if msg.startswith("rss failed") else None
        if f:
            with _hlock:
                _cyc[f][1] += 1


def _counted(fn, feed):
    def wrap(*a, **k):
        with _hlock:
            _cyc[feed][0] += 1
        return fn(*a, **k)
    wrap.__wrapped__ = fn
    return wrap


if not hasattr(core.chart, "__wrapped__"):
    core.chart = _counted(core.chart, "yahoo")
    core.rss = _counted(core.rss, "rss")
    logging.getLogger("equity").addHandler(_FeedFails())


def _iso_now():
    return core.now().isoformat(timespec="seconds")


def health() -> dict:
    with _hlock:
        h = json.loads(json.dumps(HEALTH))
    st = core.load(core.STATE, {})
    a = st.get("agent") or {}
    every = core.cfg()["news_every_min"]
    last = h["last_cycle"]
    stale = False
    if last:
        from datetime import datetime
        stale = (core.now() - datetime.fromisoformat(last)).total_seconds() > (every * 3 + 5) * 60
    feeds_ok = all(f["bad_cycles"] < 3 for f in h["feeds"].values())
    return {"ok": not stale and feeds_ok, "agent": "equity", "uptime_s": int(time.time() - STARTED),
            "started_at": datetime_iso(STARTED), "every_min": every, "stale": stale, "status": a.get("status"),
            "last_check": a.get("last_check"), **h}


def datetime_iso(t: float) -> str:
    from datetime import datetime
    return datetime.fromtimestamp(t, core.now().tzinfo).isoformat(timespec="seconds")


def ledger_day(day: str, agent: str = "") -> dict:
    now = core.now()
    day = day or now.date().isoformat()
    evs = ledger.shown(ledger.read(day, agent=agent or None, public=True), now)
    return {"day": day, "days": sorted(set(ledger.days()) | {now.date().isoformat()}), "agents": ledger.AGENTS,
            "agent": agent or None, "now": now.isoformat(timespec="seconds"), "events": evs}


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _json(self, code, obj):
        b = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def _local(self):
        """A local caller, and not another website acting through his browser (localonly)."""
        return (self.client_address[0] in ("127.0.0.1", "::1")
                and localonly.refuse(self.headers, self.server.server_address[1], urlparse(self.path).path,
                                self.client_address[0]) is None)

    def do_GET(self):
        if not self._local():
            return self._json(403, {"error": "local only"})
        u = urlparse(self.path)
        qs = parse_qs(u.query)
        if u.path == "/api/state":
            return self._json(200, core.public_state())
        if u.path == "/api/health":
            return self._json(200, health())
        if u.path == "/api/ledger":
            return self._json(200, ledger_day(qs.get("day", [""])[0][:10], qs.get("agent", [""])[0]))
        if u.path == "/api":
            return self._json(200, {"agent": "equity", "name": "Equity Intelligence", "endpoints": ["/api/state", "/api/ledger", "/api/health"]})
        # the page on the PC (2026-11-22): ui/ at the root, the Sui kit under /_shared/sui/ (same paths as the site)
        if u.path.startswith("/_shared/sui/"):
            return self._file(core.SHARED / "sui", u.path[len("/_shared/sui/"):])
        if not u.path.startswith("/api/"):
            return self._file(UI, "index.html" if u.path in ("/", "/index.html") else u.path.lstrip("/"))
        return self._json(404, {"error": "not found"})

    def _file(self, base, rel: str):
        try:
            p = (base / unquote(rel)).resolve()
        except (OSError, ValueError):
            p = None
        if p is None or base.resolve() not in p.parents or not p.is_file():
            return self._json(404, {"error": "not found"})
        ctype = mimetypes.guess_type(p.name)[0] or "application/octet-stream"
        if ctype.startswith("text/") or ctype.endswith(("javascript", "json")):
            ctype += "; charset=utf-8"
        b = p.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def do_POST(self):
        if not self._local():
            return self._json(403, {"error": "local only"})
        if urlparse(self.path).path == "/api/trigger":
            threading.Thread(target=_safe_refresh, daemon=True).start()
            return self._json(200, {"ok": True})
        if urlparse(self.path).path == "/api/owner/act":
            n = localonly.body_length(self.headers)
            if n is None:
                return self._json(400, {"ok": False, "outcome": "refused", "detail": "bad Content-Length"})
            if n > 16_000:
                return self._json(413, {"ok": False, "outcome": "refused", "detail": "body too large"})
            # A browser always sends Origin on a POST; the publisher and the Orchestrator (python requests) don't,
            # and they write their own ledger line. So Origin = the PC page posted here itself.
            code, out = owner_act_body(self.rfile.read(n) if n else b"", from_page=bool(self.headers.get("Origin")))
            return self._json(code, out)
        return self._json(404, {"error": "not found"})


# ---- owner actions (a design rule, _shared/OWNER_ACTIONS.md §4) ----------------------------------------------------
# Marks only: nothing here trades, orders or messages anyone. Decision support, not advice.
PING_FAMILIES = ("stock-news:", "agent:equity:", "equity:", "asset:")


def _stocks() -> dict:
    return {s["symbol"]: s for mk in core.cfg()["markets"].values() for s in mk["stocks"]}


def add_stock(ref: str, args: dict, from_page: bool = False) -> tuple[int, dict]:
    """addstock (the owner's "+ Add stock" form): core.add_stock finds the real listing and writes config.json and
    theses.json; then a refresh runs in the background so prices, news and the thesis sections fill in the normal
    way. On the PC page (from_page: the browser posted here directly) this writes the one ledger ack line itself;
    on the website path the publisher writes it from this answer. The line names the stock, never his figures."""
    code, out = core.add_stock(args, core.now(), ref)
    if code == 200 and out.get("outcome") in ("added", "updated"):
        threading.Thread(target=_safe_refresh, daemon=True, name="addstock-refresh").start()
    if code == 200 and from_page:
        ledger.record("equity", "ack", out.get("title") or ref, "From the Equity page; " + out.get("detail", ""),
                      channels=(), outcome=out.get("outcome"), ref=ref)
    return code, out


def stock_act(ref: str, action: str, args: dict, from_page: bool = False) -> tuple[int, dict]:
    """removestock / restorestock / position (the owner's stock controls): core.stock_act edits config.json and
    theses.json under the refresh lock. A restored stock gets a refresh so its prices fill in. Like addstock, the PC
    page writes the one ledger ack line itself; on the website path the publisher writes it from this answer."""
    code, out = core.stock_act(action, ref, args, core.now())
    if code == 200 and out.get("outcome") == "restored":
        threading.Thread(target=_safe_refresh, daemon=True, name="addstock-refresh").start()
    if code == 200 and from_page:
        ledger.record("equity", "ack", out.get("title") or ref, "From the Equity page; " + out.get("detail", ""),
                      channels=(), outcome=out.get("outcome"), ref=ref)
    return code, out


def owner_act(ref: str, action: str, args: dict, from_page: bool = False) -> tuple[int, dict] | None:
    agentlive = core.agentlive
    t = core.now()
    if action in core.STOCK_ACT_KEYS:
        return stock_act(ref, action, args, from_page)
    if action == "addstock" and (ref == "stock:new" or ref.startswith("stock:")):
        return add_stock(ref, args, from_page)
    stocks = _stocks()
    sym = ref[len("stock:"):] if ref.startswith("stock:") else ref.split(":")[1] if ref.startswith("stock-news:") else ""
    title = f"{sym} · {stocks[sym]['name']}" if sym in stocks else ""

    def ok(outcome, detail):
        code, out = agentlive.act_ok(outcome, detail)
        out["title"] = title
        return code, out

    if ref.startswith("stock:") and sym in stocks:
        if action == "mutestock":
            core.FLAGS.set(ref, muted=True)
            return ok("muted", "No news pings for this stock; it stays on the page.")
        if action == "unmutestock":
            core.FLAGS.set(ref, muted=None)
            return ok("unmuted", "News pings for this stock are back on.")
        if action == "review":
            core.FLAGS.set(ref, review_requested=True)
            if core.r45(core.cfg(), "digests"):         # a design rule on: the stock's own digest carries the review
                return ok("review requested", "A digest for this stock with a long-term view of the position comes "
                                              "within about 15 minutes (decision support, not advice).")
            return ok("review requested", "The next brief adds a long-term view of this position "
                                          "(decision support, not advice).")
    if action in agentlive.UNIVERSAL and ((ref.startswith("stock:") and sym in stocks) or ref.startswith(PING_FAMILIES)):
        return agentlive.universal_act("equity", ref, action, args, t, core.FLAGS, title=title)
    return None


def owner_act_body(body: bytes, from_page: bool = False) -> tuple[int, dict]:
    agentlive = core.agentlive
    try:
        data = json.loads(body.decode("utf-8") or "{}") if body else {}
    except (ValueError, UnicodeDecodeError):
        return agentlive.act_err(400, "body is not JSON")
    if not isinstance(data, dict):
        return agentlive.act_err(400, "body must be an object")
    ref, action, args = data.get("ref"), data.get("action"), data.get("args") or {}
    if not isinstance(ref, str) or not ref or len(ref) > 160 or not isinstance(action, str) or not action \
            or not isinstance(args, dict):
        return agentlive.act_err(400, "ref, action and args (an object) are required")
    out = owner_act(ref, action, args, from_page)
    if out is None:
        out = agentlive.act_err(404, f"unknown ref or action: {action} on {ref}")
    log.info("owner act %s %s -> %s %s", action, ref, out[0], out[1].get("outcome"))
    return out


def _safe_refresh():
    t0 = time.time()
    with _hlock:
        for f in _cyc:
            _cyc[f] = [0, 0]
        HEALTH["running"] = True
    err = None
    try:
        core.refresh()
    except Exception as e:  # noqa: BLE001  keep the service alive
        log.exception("refresh failed")
        err = f"{type(e).__name__}: {e}"[:300]
    with _hlock:
        HEALTH["running"] = False
        HEALTH["cycles"] += 1
        HEALTH["last_cycle"] = _iso_now()
        HEALTH["last_cycle_s"] = round(time.time() - t0, 1)
        if err:
            HEALTH["last_error"], HEALTH["last_error_at"] = err, HEALTH["last_cycle"]
        else:
            HEALTH["last_ok"] = HEALTH["last_cycle"]
        for f, (calls, failed) in _cyc.items():
            fd = HEALTH["feeds"][f]
            fd["calls"], fd["failed"] = calls, failed
            if failed:
                fd["last_failed_at"] = HEALTH["last_cycle"]
            if calls:
                fd["bad_cycles"] = fd["bad_cycles"] + 1 if failed * 2 >= calls else 0


def loop():
    every = core.cfg()["news_every_min"] * 60
    while True:
        _safe_refresh()
        time.sleep(every)


def serve():
    logging.basicConfig(filename=str(core.DATA / "service.log"), level=logging.INFO,
                        format="%(asctime)s %(levelname)s %(message)s")
    threading.Thread(target=loop, daemon=True).start()
    ThreadingHTTPServer(("127.0.0.1", core.cfg()["port"]), H).serve_forever()
