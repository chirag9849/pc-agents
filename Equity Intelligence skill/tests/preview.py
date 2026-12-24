"""Look at the Equity page on this computer: the real fact sheets with the prices written in them, no network, no real data.

    python3 tests/preview.py --port 8899 --view owner
    python3 tests/preview.py --port 8899 --view visitor

What is made up, only so the owner's view has something of his own to show: he holds ITC and Varun Beverages (10 shares each), ITC
has a digest and three broker targets. Price moves and price charts are left empty, and so is a price the sheets do not have
(the gold and silver funds, the momentum fund). Buttons answer but save nothing."""
from __future__ import annotations

import argparse
import json
import sys
from datetime import timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import _sandbox  # noqa: E402, F401
SKILL, ROOT = HERE.parent, HERE.parents[1]
sys.path[:0] = [str(SKILL), str(ROOT / "_shared" / "cloud")]
import redact  # noqa: E402
from equity import asset_case, assets, card, case, core  # noqa: E402, F401

HELD = ("ITC", "VBL")
TYPES = {".js": "text/javascript", ".css": "text/css", ".html": "text/html", ".json": "application/json", ".svg": "image/svg+xml", ".woff2": "font/woff2"}


def state() -> dict:
    t = core.now()
    ago = lambda n: (t - timedelta(days=n)).isoformat(timespec="seconds")  # noqa: E731
    facts, markets = case.load(), {}
    for key, name, cur, index in (("india", "India", "INR", "Nifty 50"), ("us", "US", "USD", "S&P 500")):
        rows, px = [], {}
        for s, f in facts.items():
            if f.get("currency") != cur:
                continue
            p, px = f["price"], case.sheet_px(f)
            rows.append({"symbol": s, "name": f["name"], "sector": "", "currency": cur, "last": px["price"], "last_date": p["date"], "chg_pct": None,
                         "chg_7d_pct": None, "chg_1m_pct": None, "now": {"price": px["price"], "chg_pct": None, "freshness": "closed", "at": None},
                         "range52": {"low": px["low"], "high": px["high"], "closing": "clos" in str((f.get("price") or {}).get("low_note"))}, "history": [], "history_1m": [], "news": []})
        markets[key] = {"name": name, "currency": cur, "open": False, "stocks": rows,
                        "benchmark": {"name": index, "symbol": index, "last": px["index"], "chg_pct": None, "last_date": "2026-12-21", "range52": {"high": px["index_high"], "low": None}}}
    conf = {"markets": {k: {"stocks": [{"symbol": s["symbol"], "name": s["name"], "sector": "", **({"position": {"qty": 10, "avg_cost": round(s["last"] * 0.95, 1)}} if s["symbol"] in HELD else {})}
                                       for s in m["stocks"]]} for k, m in markets.items()}}
    seeds = asset_case.seeds()
    nifty = markets["india"]["benchmark"]["last"]
    base = {k: ((v.get("short") or {}).get("outlook") or {}) for k, v in seeds.items()}
    price = {k: o.get("base") for k, o in base.items() if o.get("unit") == "Rs a unit"} | {"NIFTY50": nifty}
    items = {a["symbol"]: {"symbol": a["symbol"], "name": a["name"], "kind": a["kind"], "group": assets.GROUPS.get(a["kind"]), "ref": "asset:" + a["symbol"], "currency": "INR",
                           "price": price.get(a["symbol"]), "price_date": "2026-12-21", "freshness": "closed", "chg_pct": None, "chg_1m_pct": None, "chg_1y_pct": None, "ma": None,
                           "high52": None, "low52": None, "closes": [], "ma_series": [], "rules": [], "stale": False, "signal": {"on": False, "rules_on": 0, "need": 2, "of": 3}}
             for a in assets.settings({"markets": {}})["list"]}
    digest = {"ITC": [{"at": ago(1), "date": ago(1)[:10], "status": "intact", "title": "ITC: made-up digest", "take": "Made up for this preview.",
                       "points": [{"text": "A made-up point.", "source": "Example", "url": "https://example.com/x"}], "watch": "The February budget."}]}
    theses = {"stocks": {"ITC": {"original": {"why_own": ["Made up: strong cash"]}, "research": [
        {"broker": b, "target": v, "date": ago(4)[:10], "rating": "Buy", "view": "Made up.", "source": "Example", "url": "https://example.com/y", "kind": "none"}
        for b, v in (("Broker A", 340), ("Broker B", 365), ("Broker C", 350))]}}}
    files, real = {core.STATE: {"generated_at": t.isoformat(), "markets": markets, "pings": []}, core.DIGESTS: digest, core.THESES: theses,
                   assets.FILE: {"at": t.isoformat(), "items": items}}, core.load
    with mock.patch.object(core, "load", lambda p, d: files[p] if p in files else real(p, d)), mock.patch.object(core, "cfg", lambda: conf):
        return json.loads(json.dumps(core.public_state()))


def handler(body: bytes, visitor: bool):
    class H(BaseHTTPRequestHandler):
        def send(self, code: int, data: bytes, kind: str = "application/json", **head) -> None:
            self.send_response(code)
            for k, v in {"Content-Type": kind + "; charset=utf-8", "Content-Length": str(len(data)), "Cache-Control": "no-store", **head}.items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self) -> None:
            path, _, query = self.path.partition("?")
            if path == "/" and visitor and "live" not in query:      # the page takes a local address for his own PC; ?live makes it the site
                return self.send(302, b"", Location="/?live")
            if path.startswith("/api/"):
                return self.send(200, body if path == "/api/state" else b"{}")
            base = ROOT if path.startswith("/_shared/sui/") else SKILL / "ui"
            f = (base / (path.lstrip("/") or "index.html")).resolve()
            if not f.is_relative_to(ROOT / "_shared" / "sui" if base is ROOT else base) or not f.is_file():
                return self.send(404, b"")
            data = f.read_bytes()
            if visitor and f.name == "index.html":                   # the site's build adds the light / dark script (build.py _THEME_TAG)
                data = data.replace(b"<head>", b'<head>\n<script src="/_shared/sui/theme.js"></script>', 1)
            self.send(200, data, TYPES.get(f.suffix, "application/octet-stream"))

        def do_POST(self) -> None:
            self.send(200, b'{"ok": true}')

        def log_message(self, *a) -> None:
            pass
    return H


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--port", type=int, default=8899)
    p.add_argument("--view", choices=("owner", "visitor"), default="owner")
    a = p.parse_args()
    if not case.load():
        return print("No fact sheets here: equity/company_facts.json is missing.")
    st = state()
    if a.view == "visitor":
        st = {**redact.public_state("equity", st), "redacted": True}
    for s in [x for m in st["markets"].values() for x in m["stocks"]] + st["assets"]["items"]:
        c = s["card"]["case"]
        print(f"{s['symbol']:11}{'no number' if c['strength'] is None else c['strength']!s:>10}  {s['card']['signal']}")
    srv = ThreadingHTTPServer(("127.0.0.1", a.port), handler(json.dumps(st, ensure_ascii=False).encode(), a.view == "visitor"))
    print(f"\n{a.view} view: http://127.0.0.1:{srv.server_port}/{'?live' if a.view == 'visitor' else ''}   (Ctrl+C stops it)", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
