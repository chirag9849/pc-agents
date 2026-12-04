"""End-to-end check (Outlook edition): the real agent side (bridgekit.Bridge) against the extension's real
poll code (core.js + lib.js, run by Node in tests/sim_extension.mjs).

    python -B tests/e2e_bridge.py

1. Starts a bridgekit Bridge("guardian") HTTP server on a free 127.0.0.1 port.
2. Agent threads ask the way Guardian does: bridge.mail(), bridge.calendar(), bridge.mailpin(...).
   A few jobs that must be refused are queued too.
3. Runs the Node simulator once (it polls /bridge/jobs, runs the jobs, posts /bridge/result
   and /bridge/hello). The Outlook tab itself is faked inside the simulator.
4. Checks every Result the agent got, the raw JSON shapes posted, and the heartbeat.
Prints PASS/FAIL lines; exit code 1 on any failure. No network beyond 127.0.0.1.
"""
from __future__ import annotations

import sys

sys.dont_write_bytecode = True     # keep __pycache__ out of the extension folder

import json
import shutil
import subprocess
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
EXT = HERE.parent
sys.path.insert(0, str(EXT.parent / "bridge"))
import bridgekit  # noqa: E402

CONTRACT = ["id", "ok", "status", "final_url", "content_type", "encoding", "body", "signed_in", "error", "fetched_at"]


class RecordingBridge(bridgekit.Bridge):
    """A real Bridge that also keeps the raw JSON the extension posted."""

    def __init__(self, agent):
        super().__init__(agent)
        self.posted = []

    def route(self, method, path, body=b""):
        if method == "POST" and path.startswith("/bridge/"):
            self.posted.append((path, json.loads(body or b"{}")))
        return super().route(method, path, body)


bridge = RecordingBridge("guardian")


class Handler(BaseHTTPRequestHandler):
    def _go(self, method):
        n = int(self.headers.get("Content-Length") or 0)
        r = bridge.route(method, self.path, self.rfile.read(n) if n else b"")
        status, body, ctype = r or (404, b"{}", "application/json")
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        self._go("GET")

    def do_POST(self):
        self._go("POST")

    def log_message(self, *a):
        pass


results: dict[str, bridgekit.Result] = {}


def ask(name, fn):
    t = threading.Thread(target=lambda: results.__setitem__(name, fn()), daemon=True)
    t.start()
    return t


def main() -> int:
    node = shutil.which("node")
    if not node:
        print("SKIP: node is not on PATH")
        return 0
    srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()

    threads = [
        ask("mail", lambda: bridge.mail(timeout=60)),
        ask("calendar", lambda: bridge.calendar(weeks=2, timeout=60)),
        ask("pin", lambda: bridge.mailpin("c1", True, timeout=60)),
        ask("signed_out", lambda: bridge.get("https://outlook.office.com/mail/", op="mail", timeout_s=150, timeout=60)),
        ask("bad_op", lambda: bridge.get(bridgekit.MAIL_URL, op="render", timeout=60)),
        ask("bad_post", lambda: bridge.get(bridgekit.MAIL_URL, op="mail", method="POST", body="x=1", timeout=60)),
        ask("bad_pin", lambda: bridge.get(bridgekit.MAIL_URL, op="mailpin", args={"conv": "c1", "pin": True, "click": "Delete"}, timeout=60)),
    ]
    # bridgekit itself refuses foreign hosts on submit, so queue that one by hand.
    evil = "j_evil00001"
    with bridge._lock:
        bridge._jobs[evil] = bridgekit._Job({"id": evil, "op": "fetch", "url": "https://example.com/", "method": "GET",
                                            "headers": {"Cookie": "x"}, "body": None, "as": "text", "wait_for": None, "timeout_s": 30})
    ask("evil", lambda: bridge.wait(evil, 60))
    try:
        bridge.submit("https://example.com/mail/", op="mail")
        foreign = "accepted"
    except ValueError as e:
        foreign = str(e)
    deadline = time.time() + 10
    while len(bridge._jobs) < 8 and time.time() < deadline:
        time.sleep(0.05)

    sim = subprocess.run([node, str(HERE / "sim_extension.mjs"), "--port", str(port)], cwd=EXT,
                         capture_output=True, text=True, timeout=120)
    for t in threads:
        t.join(15)
    bridge.wait(evil, 5)

    fails = 0

    def check(name, cond, detail=""):
        nonlocal fails
        print(("PASS " if cond else "FAIL ") + name + ("" if cond else f"  [{detail}]"))
        fails += 0 if cond else 1

    check("bridgekit refuses a foreign host on submit", "host not allowed" in foreign, foreign)
    check("simulator ran", sim.returncode == 0, sim.stderr[-800:])
    out = json.loads(sim.stdout.strip().splitlines()[-1]) if sim.returncode == 0 else {}
    check("summary counts", out.get("summary", {}).get("jobs") == 8 and out["summary"].get("refused") == 4, out.get("summary"))
    check("refused jobs never reached the tab", sorted(out.get("opened", [])) == ["calendar", "mail", "mail", "mailpin"], out.get("opened"))

    r = results.get("mail")
    rows = r.json()["rows"] if r and r.ok else []
    check("mail: rows only, signed in, +05:30 time", r and r.ok and r.signed_in is True and r.content_type == "application/json"
          and [x["conv"] for x in rows] == ["c1", "c2"] and r.fetched_at.endswith("+05:30")
          and r.final_url == "https://outlook.cloud.microsoft/", r)
    r = results.get("calendar")
    ev = r.json()["events"] if r and r.ok else []
    check("calendar: parsed events, weeks 2", r and r.ok and len(ev) == 15 and r.json()["weeks"] == 2
          and sorted(ev[0]) == ["all_day", "end", "location", "organizer", "show_as", "start", "title"], r)
    r = results.get("pin")
    check("mailpin: {done, found, state}", r and r.ok and r.json() == {"done": True, "found": True, "state": "pinned"}, r)
    r = results.get("signed_out")
    check("signed out: needs sign-in", r and not r.ok and r.signed_in is False and r.error == "needs sign-in", r)
    for name, frag in [("bad_op", "op not allowed: render"), ("bad_post", "GET only"), ("bad_pin", "arg not allowed: click"),
                       ("evil", "not allowed")]:
        r = results.get(name)
        check(f"refused: {name}", r and not r.ok and (r.error or "").startswith("refused:") and frag in r.error, r and r.error)

    posted = [b for p, b in bridge.posted if p == "/bridge/result"]
    check("8 results posted", len(posted) == 8, len(posted))
    check("results carry exactly the contract fields", all(list(b) == CONTRACT for b in posted),
          [list(b) for b in posted if list(b) != CONTRACT][:1])
    check("Result(**...) accepts every posted body", all(bridgekit.Result(**b).id == b["id"] for b in posted))

    h = bridge.hello
    check("hello shape", h.get("client") == "portal-bridge" and h.get("version") == json.loads((HERE.parent / "manifest.json").read_text())["version"] and h.get("browser") == "Brave"
          and sorted(h.get("portals", {})) == ["outlook.cloud.microsoft"]
          and all(set(v) == {"signed_in", "checked_at"} for v in h["portals"].values()), h)
    check("hello: Outlook sign-in state is known", h.get("portals", {}).get("outlook.cloud.microsoft", {}).get("signed_in") in (True, False), h)
    check("agent sees the bridge online", bridge.status()["online"] and bridge.status()["browser"] == "Brave", bridge.status())
    check("no jobs left pending", bridge.status()["pending_jobs"] == 0, bridge.status())

    srv.shutdown()
    print(f"\n{'ALL PASSED' if not fails else f'{fails} FAILED'}")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
