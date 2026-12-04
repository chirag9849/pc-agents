"""{{title}} (agent {{num2}}): a minimal agent. It does one thing, writes it to the shared ledger and keeps a state file.

    python agent.py once    one pass: look, write ledger lines, write data/state.json
    python agent.py run     the service: a pass every 30 min, and /api/state and /api/health on 127.0.0.1:{{port}}

Put your own work in check(). The rest is the same as every other agent: the ledger line is what the Orchestrator's
day dial shows, and /api/state is what the Orchestrator and the site publisher read.
"""
from __future__ import annotations

import json
import sys
import threading
import time
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ID, NAME, PORT = "{{id}}", "{{title}}", {{port}}
EVERY_S = 30 * 60
ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"
STATE = DATA / "state.json"
sys.path.insert(0, str(ROOT.parent / "_shared" / "ledger"))
import ledger  # noqa: E402


def check() -> list[dict]:
    """YOUR WORK GOES HERE. Return what you found, one dict per thing: {"ref": "a stable id", "title": "...",
    "detail": "..."}. Each new ref becomes one ping on the dial. Return [] when there is nothing."""
    return []


def _read(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def once() -> dict:
    """One pass. A ref seen before is not pinged again."""
    DATA.mkdir(exist_ok=True)
    old = _read(STATE, {})
    seen = set(old.get("seen", []))
    items = check()
    for it in items:
        if it["ref"] not in seen:
            # a ping carries a ref, so a later "ack" line can close it (ledger.py, ACK CONTRACT)
            ledger.record(ID, "ping", it["title"], it.get("detail", ""), channels=["popup"], ref=f"{ID}:{it['ref']}")
            seen.add(it["ref"])
    now = datetime.now(ledger.TZ).isoformat(timespec="seconds")
    state = {"agent": {"id": ID, "name": NAME, "status": "Running", "status_level": "ok", "last_sync": now},
             "items": items, "seen": sorted(seen)[-500:], "notes": {}}
    tmp = STATE.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
    tmp.replace(STATE)
    return state


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def _send(self, code: int, body: dict):
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("content-type", "application/json; charset=utf-8")
        self.send_header("content-length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.client_address[0] not in ("127.0.0.1", "::1"):
            return self._send(403, {"error": "local only"})
        path = self.path.split("?")[0]
        if path == "/api/health":
            return self._send(200, {"ok": True, "agent": ID})
        if path == "/api/state":
            return self._send(200, _read(STATE, {"agent": {"id": ID, "name": NAME, "status": "Starting",
                                                          "status_level": "ok"}, "items": [], "notes": {}}))
        self._send(404, {"error": "not found"})


def run() -> None:
    def loop():
        while True:
            try:
                once()
            except Exception as e:  # noqa: BLE001  one bad pass must not stop the service
                DATA.mkdir(exist_ok=True)
                (DATA / "error.log").write_text(f"{type(e).__name__}: {e}\n", encoding="utf-8")
            time.sleep(EVERY_S)
    threading.Thread(target=loop, daemon=True).start()
    ThreadingHTTPServer(("127.0.0.1", PORT), Handler).serve_forever()


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "once"
    if cmd == "run":
        run()
    else:
        print(json.dumps(once(), ensure_ascii=False))
