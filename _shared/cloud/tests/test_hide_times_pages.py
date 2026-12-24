"""The pages a visitor sees, in a real browser at 1920 and 390 px, fed with the real Worker's signed-out answers to the
made-up fixture (hide_times_fixture.py): no time of a mail or a sent ping, no "Checked", no "2 h ago", and nothing broken
in their place ("Invalid Date", "NaN", an empty time label). The owner's pages still show them. Local files only; skipped
where Playwright is missing. HIDE_TIMES_SHOTS=<folder> also saves a picture of each page.

    python -m unittest discover -s _shared/cloud/tests -p "test_hide_times_pages.py"
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from hide_times_fixture import KEPT, T, TODAY  # noqa: E402
import test_hide_times as H  # noqa: E402

try:
    from playwright.sync_api import Error, sync_playwright
except ImportError:
    sync_playwright = None

ROOT = HERE.parent.parent.parent
UI = {"hub": ("Orchestrator", "index.html"), "guardian": ("Outlook and Tasks Guardian skill", "index.html"),
      "guardian classic": ("Outlook and Tasks Guardian skill", "classic.html"),
      "equity": ("Equity Intelligence skill", "index.html"), "equity classic": ("Equity Intelligence skill", "classic.html")}
SENT = [T[w][0] for w in ("mail_a", "mail_b", "ping_a", "ping_b", "ping_c", "ping_d", "ping_old", "check")]
FIXED = {"placement classic": ("08:00", "23:30", "09:00", "17:00")}      # the page's own words on when the portal is read
# everything a person can read: the text, and what a hover or a screen reader says. Left out: the running clock, and the
# site's own "updated 2 min ago" (its last push)
READ = """() => { const out = [document.body.innerText];
  for (const e of document.querySelectorAll("[title], [aria-label]")) out.push(e.getAttribute("title") || "", e.getAttribute("aria-label") || "");
  for (const e of document.querySelectorAll("svg text")) out.push(e.textContent);
  for (const s of ["#clock", "#sys .dim"]) for (const e of document.querySelectorAll(s)) out[0] = out[0].replace(e.innerText, "");
  return out.join("\\n"); }"""
EMPTY = """() => [...document.querySelectorAll(".tm, .item .m > span, .it > .w, .cite, .bh > span")].filter((e) => e.offsetParent && !e.textContent.trim() && !e.classList.contains("dot")).map((e) => e.className + " in " + (e.parentElement.innerText || "").slice(0, 60))"""


def serve(answers: dict):
    class Site(SimpleHTTPRequestHandler):
        def do_GET(self):
            u = urlsplit(self.path)
            q, page = parse_qs(u.query), self.server.page
            if u.path.startswith("/api/") or u.path == "/pages.json":
                key = {"/api/state": "state " + q.get("agent", [""])[0], "/api/health": "health", "/api/ledger": "ledger " + q["agent"][0] if "agent" in q else "ledger"}.get(u.path)
                body = answers.get(key) if key else "{}" if u.path == "/pages.json" else None
                return self.reply(200 if body else 404, (body or "{}").encode(), "application/json")
            folder = ROOT / "_shared" / "sui" if u.path.startswith("/_shared/sui/") else ROOT / page[0] / "ui"
            f = folder / (u.path.replace("/_shared/sui/", "/").lstrip("/") or page[1])
            kind = {".js": "text/javascript", ".css": "text/css", ".html": "text/html; charset=utf-8", ".svg": "image/svg+xml"}.get(f.suffix, "application/octet-stream")
            return self.reply(200, f.read_bytes(), kind) if f.is_file() else self.reply(404, b"", "text/plain")

        def reply(self, code, body, kind):
            self.send_response(code)
            self.send_header("content-type", kind)
            self.send_header("content-length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):
            pass
    srv = ThreadingHTTPServer(("127.0.0.1", 0), Site)
    srv.page = UI["hub"]
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


@unittest.skipIf(sync_playwright is None or not shutil.which("node"), "Playwright or node is not installed here")
class VisitorPages(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        a = H.bundle(0)
        with tempfile.TemporaryDirectory() as tmp:
            f, out = Path(tmp) / "fixture.json", Path(tmp) / "out.json"
            f.write_text(H.dump({"a": a, "b": H.bundle(1), "kept": KEPT, "agents": H.EVERY}), encoding="utf-8")
            subprocess.run(["node", str(HERE / "hide_times_check.mjs"), str(f), str(out)], capture_output=True, timeout=120)
            cls.visitor = json.loads(out.read_text(encoding="utf-8"))
        cls.owner = {"state " + k: H.dump({**v, "published_at": "2026-12-22T11:08:09+05:30", "readonly": True, "redacted": False}) for k, v in a["states"].items()}
        led = {"day": TODAY, "days": ["2026-12-21", TODAY], "agents": a["registry"], "now": "2026-12-22T23:59:00+05:30", "redacted": False}
        cls.owner["ledger"] = H.dump({**led, "events": a["events"]})
        for k in H.EVERY:
            cls.owner["ledger " + k] = H.dump({**led, "events": [e for e in a["events"] if e["agent"] == k]})
        cls.pw = sync_playwright().start()
        cls.addClassCleanup(cls.pw.stop)
        exe = os.environ.get("CHROME") or shutil.which("google-chrome")
        try:
            cls.browser = cls.pw.chromium.launch(args=["--host-resolver-rules=MAP site.test 127.0.0.1", "--no-proxy-server"], **({"executable_path": exe} if exe else {}))
        except Error as e:
            raise unittest.SkipTest(f"no browser: {e}")
        cls.addClassCleanup(cls.browser.close)

    def look(self, answers: dict, name: str, width: int, who: str):
        srv = serve(answers)
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        srv.page = UI[name]
        page = self.browser.new_page(viewport={"width": width, "height": 1000})
        self.addCleanup(page.close)
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(f"http://site.test:{srv.server_port}/", wait_until="load")
        page.wait_for_timeout(500)
        btn = page.query_selector("#dialbtn")
        shown = btn is None or btn.is_visible()
        if name == "equity":                                  # its dial is the owner's alone (22 Dec 2026)
            self.assertEqual(shown, who == "owner", "the dial button on the Equity page")
        if btn and shown:
            btn.click()
        if shown:
            page.wait_for_selector(".sui-dial svg .hub", timeout=5000)
        page.wait_for_timeout(300)
        if os.environ.get("HIDE_TIMES_SHOTS"):
            page.screenshot(path=str(Path(os.environ["HIDE_TIMES_SHOTS"]) / f"{who}-{name.replace(' ', '-')}-{width}.png"), full_page=True)
        self.assertEqual(errors, [], name)
        return page, page.evaluate(READ)

    def test_a_visitor_reads_no_time(self):
        for name in UI:
            for width in (1920, 390):
                with self.subTest(page=name, width=width):
                    page, text = self.look(self.visitor, name, width, "visitor")
                    clocks = [c for c in re.findall(r"(?<!\d)\d{1,2}:\d{2}(?!\d)", text) if c not in KEPT + FIXED.get(name, ())]
                    self.assertEqual(clocks, [])
                    self.assertEqual(re.findall(r"Invalid Date|NaN|undefined|null|\[object", text), [])
                    self.assertEqual(re.findall(r"(?i)\b\d+ (?:min|h|d) ago|just now|yesterday|mail today|today's dial|replay(?! )|next brief|\b(?:its time|usually at)\b|checked (?!11:08)\d", text), [])
                    self.assertEqual(page.evaluate(EMPTY), [])
                    self.assertEqual(page.evaluate("() => document.querySelectorAll('.sui-dial .hour, .sui-dial .now, .sui-dial .work').length"), 0)
                    self.assertTrue(page.evaluate("() => document.documentElement.scrollWidth <= innerWidth"), "sideways scroll")

    def test_the_owner_still_reads_them(self):
        for name in ("hub", "guardian", "guardian classic", "equity"):
            with self.subTest(page=name):
                page, text = self.look(self.owner, name, 1920, "owner")
                self.assertTrue(any(day[1] in text for day in SENT), "no arrival or sent time on his page")
                self.assertEqual(page.evaluate("() => document.querySelectorAll('.sui-dial .hour').length"), 8)
                self.assertIn("Today", text)


if __name__ == "__main__":
    unittest.main()
