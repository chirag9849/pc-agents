"""Local service on 127.0.0.1:8780: the homepage UI, /api/overview (= /api/state) and
/api/ledger?day=&agent= (every agent by default), /api/health. Polls the agents every 30 s for
the overview; the supervisor (supervisor.py) checks and restarts them every 60 s."""
from __future__ import annotations

import json
import logging
import mimetypes
import threading
import time
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from . import ROOT, SHARED, ledger, present_agents
from .overview import build, save

import sys  # noqa: E402

if str(SHARED / "live") not in sys.path:
    sys.path.insert(0, str(SHARED / "live"))
import localonly  # noqa: E402  (refuses requests that other websites send through his browser)

# The cross-app timeline (2026-12-04): owner-only, on this PC. The public copy has no _shared/timeline, so it is off there.
if str(SHARED / "timeline") not in sys.path:
    sys.path.insert(0, str(SHARED / "timeline"))
try:
    from timeline import config as tl_config, web as tl_web  # noqa: E402
except Exception:                                   # missing or broken: the homepage runs without it
    tl_config = tl_web = None


def timeline_on() -> bool:
    try:
        return tl_web is not None and tl_config.enabled(tl_config.load())
    except Exception:
        return False

def apps_today(site: bool) -> dict | None:
    """Today's count per other app on this PC, from the timeline's appfeed: numbers and fixed words only, never
    what was said or read. `site=True` is the copy for /api/state?apps=1, which the publisher mirrors to the website
    ([apps] site = false keeps it on this PC). None when the timeline is off, missing or has counted nothing."""
    try:
        got = tl_web.apps_today(site=site)
        return got if isinstance(got, dict) and got.get("apps") else None
    except Exception:                               # the homepage must never fail on a side field
        return None


log = logging.getLogger("orchestrator")
UI = ROOT / "ui"
SUI = SHARED / "sui"


STARTED = time.time()
LAST = {"cycle": None, "error": None, "error_at": None}


class Cache:
    def __init__(self):
        self.ov, self.at, self.lock = None, 0.0, threading.Lock()

    def get(self, max_age=10):
        with self.lock:
            if not self.ov or time.time() - self.at > max_age:
                self.ov, self.at = build(), time.time()
                LAST["cycle"] = self.ov.get("generated_at")
                try:
                    save(self.ov)
                except OSError:
                    pass
            return self.ov


CACHE = Cache()


def _inside(base, f):
    try:
        return f.resolve().is_relative_to(base.resolve())
    except OSError:
        return False


class H(BaseHTTPRequestHandler):
    server_version = "SuiOrchestrator/1"

    def log_message(self, fmt, *a):
        pass

    def send(self, code, body: bytes, ctype="application/json; charset=utf-8"):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def js(self, obj, code=200):
        self.send(code, json.dumps(obj, ensure_ascii=False).encode("utf-8"))

    def _refused(self) -> bool:
        why = localonly.refuse(self.headers, self.server.server_address[1], urlparse(self.path).path,
                                self.client_address[0])
        if why:
            self.js({"error": "refused: " + why}, 403)
        return bool(why)

    def do_GET(self):
        if self._refused():
            return
        u = urlparse(self.path)
        p, q = u.path, {k: v[0] for k, v in parse_qs(u.query).items()}
        try:
            if p in ("/api/overview", "/api/state"):
                ov = dict(CACHE.get(), owner_act=True)                # the PC homepage can act (POST below)
                if timeline_on():
                    if p == "/api/overview":                          # not /api/state: the publisher mirrors that one
                        ov["timeline"] = "/timeline/"
                    # counts only; the one timeline field the site gets. /api/state gives it only when asked with
                    # ?apps=1: a publisher that does not know the block (and so has no visitor rule for it) never
                    # receives it, whichever of the two services is restarted first
                    apps = apps_today(site=False) if p == "/api/overview" else \
                        apps_today(site=True) if q.get("apps") == "1" else None
                    if apps:
                        ov["apps_today"] = apps
                return self.js(ov)
            if p.startswith("/api/timeline/"):
                if not timeline_on():
                    return self.js({"error": "not found"}, 404)
                code, obj = tl_web.answer(p, q)
                return self.js(obj, code)
            if p in ("/timeline", "/timeline/"):
                if not timeline_on() or not tl_web.PAGE.is_file():
                    return self.js({"error": "not found"}, 404)
                return self.send(200, tl_web.PAGE.read_bytes(), "text/html; charset=utf-8")
            if p == "/api/ledger":
                now = datetime.now(ledger.TZ)
                today = now.date().isoformat()
                day = (q.get("day") or today)[:10]
                days = sorted(d for d in set(ledger.days()) | {today} if d <= today)
                return self.js({"day": day, "days": days, "agents": present_agents(),
                                "now": now.isoformat(timespec="seconds"),
                                "events": ledger.shown(ledger.read(day, q.get("agent"), public=True), now)})
            if p == "/api/health":
                return self.js(health())
            f = None
            if p in ("/", "/index.html"):
                f = UI / "index.html"
            elif p.startswith("/_shared/sui/"):
                f = SUI / p[len("/_shared/sui/"):]
                f = f if _inside(SUI, f) else None
            else:
                f = UI / p.lstrip("/")
                f = f if _inside(UI, f) else None
            if f and f.is_file():
                ctype = mimetypes.guess_type(f.name)[0] or "application/octet-stream"
                if ctype.startswith("text/") or ctype.endswith("javascript"):
                    ctype += "; charset=utf-8"
                return self.send(200, f.read_bytes(), ctype)
            return self.js({"error": "not found"}, 404)
        except Exception as e:                              # one bad request never stops the service
            log.warning("GET %s failed: %s", p, e, exc_info=True)
            return self.js({"error": "internal"}, 500)

    def do_POST(self):
        """Owner actions from the PC homepage. The site path is Worker -> publisher; on the PC the homepage
        posts here and this forwards to the agent's own local /api/owner/act, storing notes, mutes and snoozes in
        _shared/notes like the publisher does, and writing the same ledger line. Local only (127.0.0.1)."""
        if self._refused():
            return
        if urlparse(self.path).path != "/api/owner/act":
            return self.js({"error": "read only"}, 405)
        try:
            n = localonly.body_length(self.headers)
            if n is None:
                return self.js({"error": "bad Content-Length"}, 400)
            if n > 8192:
                return self.js({"error": "too large"}, 413)
            body = json.loads(self.rfile.read(n) or b"{}")
            code, out = owner_act(body)
            return self.js(out, code)
        except (ValueError, TypeError):
            return self.js({"error": "bad json"}, 400)
        except Exception as e:
            log.warning("owner act failed: %s", e, exc_info=True)
            return self.js({"error": "internal"}, 500)


AGENT_PORTS = {"guardian": 8781, "equity": 8784}
AGENT_PORTS.update({aid: 8780 + m["num"] for aid, m in ledger.AGENTS.items() if m["num"] >= 5})   # agents this PC added


def _agent_post(agent: str, payload: dict) -> tuple[int, dict]:
    import urllib.error
    import urllib.request
    req = urllib.request.Request(f"http://127.0.0.1:{AGENT_PORTS[agent]}/api/owner/act", method="POST",
                                 data=json.dumps(payload).encode(), headers={"content-type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read() or b"{}")
        except ValueError:
            return e.code, {}


def owner_act(body: dict) -> tuple[int, dict]:
    import sys
    from datetime import timedelta
    if str(SHARED / "notes") not in sys.path:
        sys.path.insert(0, str(SHARED / "notes"))
    import notes
    agent, ref, action = str(body.get("agent") or ""), str(body.get("ref") or ""), str(body.get("action") or "")
    args = body.get("args") if isinstance(body.get("args"), dict) else {}
    if agent not in AGENT_PORTS:                        # homepage items carry their agent; else infer it from the ref
        pre = ref.split(":", 1)[0]
        agent = {"task": "guardian", "mail": "guardian", "stock": "equity",
                 "stock-news": "equity"}.get(pre, agent)
    if agent not in AGENT_PORTS or not ref or len(ref) > 160 or not action:
        return 400, {"error": "agent, ref and action are required"}
    now = datetime.now(ledger.TZ)
    if action == "note":
        notes.note(ref, str(args.get("text") or "")[:1000], agent)
    elif action == "snooze":
        until = args.get("until") or (now + timedelta(minutes=int(args.get("minutes") or 60))).isoformat(timespec="seconds")
        args = dict(args, until=until)
        notes.snooze(ref, until, agent)
    code, ans = (200, {})
    if action not in ("note",):
        code, ans = _agent_post(agent, {"ref": ref, "action": action, "args": args})
        if code == 404 and action in ("done", "snooze", "mute", "unmute"):
            code, ans = 200, {}                         # a ping the agent doesn't track: still recorded
        if code >= 400:
            return code, {"error": ans.get("error") or f"{agent} refused it"}
    if action == "mute":
        notes.mute(ans.get("prefix") or ref, agent)
    elif action == "unmute":
        notes.unmute(ref)
    outcome = (ans.get("outcome") if action not in ("note", "mute", "unmute") else None) or \
        {"note": "noted", "mute": "muted", "unmute": "unmuted", "snooze": "snoozed", "done": "done"}.get(action, action)
    title = str(args.get("title") or ans.get("title") or ref)[:160]
    ledger.record(agent, "note" if action in ("note", "unmute") else "ack", title,
                  "From the PC homepage" + (f"; {ans['detail'][:200]}" if ans.get("detail") else ""),
                  channels=(), outcome=outcome, ref=ref)
    return 200, {"ok": True, "outcome": outcome}


def health() -> dict:
    from . import supervisor
    sup = supervisor.summary()
    now = datetime.now(ledger.TZ)
    last = LAST["cycle"]
    stale = not last or (now - datetime.fromisoformat(last)).total_seconds() > 120
    return {"ok": not stale and sup["supervising"], "agent": "orchestrator", "uptime_s": int(time.time() - STARTED),
            "started_at": datetime.fromtimestamp(STARTED, ledger.TZ).isoformat(timespec="seconds"),
            "last_cycle": last, "last_error": LAST["error"], "last_error_at": LAST["error_at"],
            "supervisor": {"checked_at": sup["checked_at"], "running": sup["supervising"],
                           "incidents": len(sup["incidents"]), "last_error": supervisor.load().get("last_error")}}


def _poller():
    while True:
        try:
            CACHE.get(max_age=0)
        except Exception as e:
            LAST["error"] = f"{type(e).__name__}: {e}"[:200]
            LAST["error_at"] = datetime.now(ledger.TZ).isoformat(timespec="seconds")
            log.warning("poll failed", exc_info=True)
        time.sleep(30)


def _supervise():
    from .supervisor import run_forever
    try:
        run_forever()
    except Exception:
        log.exception("supervisor stopped")


def serve(port: int):
    srv = ThreadingHTTPServer(("127.0.0.1", port), H)      # bind first: a second copy exits here, before supervising
    threading.Thread(target=_poller, daemon=True).start()
    threading.Thread(target=_supervise, daemon=True, name="supervisor").start()
    if tl_web is not None:                                  # keeps the timeline's index up to date (off: returns at once)
        threading.Thread(target=tl_web.loop, daemon=True, name="timeline").start()
    log.info("orchestrator on http://127.0.0.1:%d", port)
    srv.serve_forever()
