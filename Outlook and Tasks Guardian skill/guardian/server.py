"""The dashboard + its JSON API on 127.0.0.1:8781 (stdlib only).
GET  /              the Sui dashboard (ui/)        GET /_shared/sui/*  the shared kit
GET  /api/state     dashboard JSON                 POST /api/sync      run a cycle now
POST /api/owner/act {ref, action, args}  the owner's website taps via the publisher (local only, a design rule)
POST /api/task/<id>/<done|snooze|move|start>[?min=N]  (dashboard, pop-up, and the phone's buttons,
which reach the PC only through the Worker queue: publisher.py calls this locally; non-local
callers must add ?k=<api key>)."""
from __future__ import annotations

import json
import mimetypes
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import SHARED, UI, state

import sys  # noqa: E402

if str(SHARED / "live") not in sys.path:
    sys.path.insert(0, str(SHARED / "live"))
import localonly  # noqa: E402  (refuses requests that other websites send through his browser)


def serve(g, host="127.0.0.1", port=8781, api_key="") -> ThreadingHTTPServer:
    class H(BaseHTTPRequestHandler):
        def _send(self, code, body: bytes, ctype="application/json"):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _state(self):
            return json.dumps(state.build(g, g.now_fn()), default=str).encode()

        def _file(self, base: Path, rel: str):
            p = (base / rel).resolve()
            if base.resolve() not in p.parents or not p.is_file():
                return self._send(404, b"not found", "text/plain")
            ctype = mimetypes.guess_type(p.name)[0] or "application/octet-stream"
            if ctype.startswith("text/") or ctype.endswith("javascript"):
                ctype += "; charset=utf-8"
            self._send(200, p.read_bytes(), ctype)

        def _bridge(self, method) -> bool:
            """Portal Bridge routes (/bridge/jobs|result|hello), like Placement and Academic: the
            extension in his Brave polls this port and reads Outlook for owamail (2026-11-21)."""
            br = getattr(g, "bridge", None)
            if br is None or not self.path.startswith("/bridge/"):
                return False
            n = localonly.body_length(self.headers, cap=None)
            if n is None:
                self._send(400, b'{"error":"bad Content-Length"}')
                return True
            out = br.route(method, self.path, self.rfile.read(n) if n else b"")
            if out is None:
                return False
            code, data, ctype = out
            self._send(code, data, ctype)
            return True

        def _refused(self, path: str) -> bool:
            why = localonly.refuse(self.headers, self.server.server_address[1], path,
                                     self.client_address[0])
            if why:
                self._send(403, json.dumps({"error": "refused: " + why}).encode())
            return bool(why)

        def do_GET(self):
            u = urllib.parse.urlparse(self.path)
            path = u.path
            if self._refused(path):
                return
            if path.startswith("/bridge/") and self._bridge("GET"):
                return
            if path == "/api/state":
                return self._send(200, self._state())
            if path == "/api/ledger":                 # the day dial: all agents, one day
                from .engine import _ledger
                now = g.now_fn()
                day = urllib.parse.parse_qs(u.query).get("day", [now.date().isoformat()])[0][:10]
                if g.dry or _ledger is None:
                    evs = [e for e in getattr(g, "demo_events", []) if e["ts"].startswith(day)]
                    agents = {a: _ledger.AGENTS[a] for a in {e["agent"] for e in evs} if a in _ledger.AGENTS} if _ledger else {}
                    body = {"day": day, "days": [day], "agents": agents, "events": evs, "now": now.isoformat()}
                else:
                    days = sorted(set(_ledger.days()) | {now.date().isoformat()})
                    body = {"day": day, "days": days, "agents": _ledger.AGENTS, "now": now.isoformat(timespec="seconds"),
                            "events": _ledger.shown(_ledger.read(day, public=True), now)}
                return self._send(200, json.dumps(body, default=str).encode())
            # only the Sui kit: the rest of _shared/ holds the push token, the ledger and notes
            if path.startswith("/_shared/sui/"):
                return self._file(SHARED / "sui", path[len("/_shared/sui/"):])
            if path.startswith("/_shared/"):
                return self._send(404, b"not found", "text/plain")
            return self._file(UI, "index.html" if path in ("/", "") else path.lstrip("/"))

        def do_POST(self):
            u = urllib.parse.urlparse(self.path)
            if self._refused(u.path):
                return
            local = self.client_address[0] in ("127.0.0.1", "::1")
            if local and u.path.startswith("/bridge/") and self._bridge("POST"):
                return
            if not local and urllib.parse.parse_qs(u.query).get("k", [""])[0] != api_key:
                return self._send(403, b'{"error":"key"}')
            parts = u.path.strip("/").split("/")
            if parts[:2] == ["api", "agent"] or parts in (["api", "task", "new"], ["api", "owner", "act"]):   # local only
                if not local:
                    return self._send(403, b'{"error":"local only"}')
                n = localonly.body_length(self.headers)
                if n is None:
                    return self._send(400, b'{"ok":false,"error":"bad or too large Content-Length"}')
                try:
                    p = json.loads(self.rfile.read(n) or b"{}")
                except (json.JSONDecodeError, UnicodeDecodeError):
                    return self._send(400, b'{"ok":false,"error":"json"}')
                if not isinstance(p, dict):
                    return self._send(400, b'{"ok":false,"error":"body must be an object"}')
                from . import hub
                if parts == ["api", "owner", "act"]:      # the owner's taps on the website
                    from . import owner
                    if not isinstance(p, dict):
                        return self._send(400, b'{"error":"body must be an object"}')
                    code, r = owner.act(g, p.get("ref"), p.get("action"), p.get("args"))
                    return self._send(code, json.dumps(r, default=str).encode())
                if parts == ["api", "task", "new"]:
                    r = hub.new_task(g, p)
                elif parts == ["api", "agent", "block"]:
                    r = hub.block(g, p)
                elif len(parts) == 5 and parts[2] == "block" and parts[4] in ("done", "cancel"):
                    r = hub.finish(g, urllib.parse.unquote(parts[3]), cancel=parts[4] == "cancel")
                elif parts == ["api", "agent", "notify"]:
                    r = hub.agent_notify(g, p)
                elif parts == ["api", "agent", "busy"]:
                    r = hub.busy(g, p)
                else:
                    return self._send(404, b'{"error":"route"}')
                return self._send(200 if r.get("ok") else 400, json.dumps(r, default=str).encode())
            if parts == ["api", "sync"]:
                threading.Thread(target=g.cycle, daemon=True).start()
                return self._send(202, b'{"ok":true}')
            if len(parts) == 4 and parts[:2] == ["api", "task"] and parts[3] in ("done", "snooze", "move", "start"):
                mins = urllib.parse.parse_qs(u.query).get("min", [""])[0]   # ?min=60: the phone's Snooze 1 h
                ok = g.act(parts[2], parts[3], minutes=int(mins) if mins.isdigit() else None)
                return self._send(200 if ok else 404, self._state())
            self._send(404, b'{"error":"route"}')

        def log_message(self, *a):
            pass

    srv = ThreadingHTTPServer((host, port), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv
