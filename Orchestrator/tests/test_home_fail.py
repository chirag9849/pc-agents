"""A failed load on the homepage says so and never looks like "all clear" (2026-12-22). Runs the real classic.js in node on a
tiny made-up page: no browser, no network."""
import json
import shutil
import subprocess
import unittest
from pathlib import Path

JS = Path(__file__).resolve().parents[1] / "ui" / "classic.js"
PAGE = r"""
class Node { constructor(t) { this.tag = t; this.kids = []; this.attrs = {}; this.data = ""; this.className = ""; this.disabled = false; this.dataset = {};
    this.style = { setProperty() {} }; this.classList = { add() {}, remove() {}, contains: () => false }; }
  append(...k) { this.kids.push(...k.map((x) => (x instanceof Node ? x : text(x)))); } prepend() {} after() {} addEventListener() {}
  replaceChildren(...k) { this.kids = []; this.data = ""; this.append(...k); }
  setAttribute(k, v) { this.attrs[k] = v; } removeAttribute(k) { delete this.attrs[k]; } getBoundingClientRect() { return {}; }
  get textContent() { return this.data + this.kids.map((k) => k.textContent).join(" "); } set textContent(v) { this.kids = []; this.data = String(v); } }
const text = (s) => { const n = new Node("#"); n.data = String(s); return n; };
globalThis.Node = Node;
const els = {}, get = (s) => (els[s] = els[s] || new Node(s));
globalThis.document = { querySelector: get, querySelectorAll: () => [], getElementById: (i) => (i === "app-cards" ? null : get("#" + i)),
  createElement: (t) => new Node(t), createTextNode: text, addEventListener() {}, hidden: false, body: new Node("body"), documentElement: new Node("html") };
globalThis.window = globalThis; globalThis.location = { hostname: "sui.test", search: "", hash: "", protocol: "https:", host: "sui.test" };
globalThis.setInterval = () => 0; delete globalThis.WebSocket;
globalThis.SUI = { isPing: () => true, isNews: () => false, pingCounts: (e) => ({ pings: e.length, handled: 0, open: e.length, news: 0 }),
  dial: () => ({ update() {} }), dialRings: (a) => Object.keys(a), agentColor: (c) => c, locked: () => false };
const GO = __ANSWERS__;
globalThis.fetch = async (u) => { const k = Object.keys(GO).find((x) => u.startsWith(x)); return { ok: !!k, status: 500, json: async () => GO[k] }; };
"""
OUT = r"""
const links = () => { const out = []; const go = (n) => { if (n.attrs.href) out.push(n.attrs.href); if (n.href) out.push(n.href); n.kids.forEach(go); }; Object.values(els).forEach(go); return out; };
setTimeout(() => { const t = (s) => get(s).textContent, groups = get("#agents").kids, cards = [...get("#myday-cards").kids, ...groups.flatMap((g) => g.kids[g.kids.length - 1].kids)];
  console.log(JSON.stringify({ now: t("#now-text"), tasks: t("#tasks"), mail: t("#mail"), acad: t("#acad"), stocks: t("#stocks"),
    n: t("#n-tasks"), nmail: t("#n-mail"), cant: t("#dial-cant"), sys: t("#sys-rows"), bad: t("#sys-bad"), links: links(), page: Object.values(els).map((e) => e.textContent).join(" "), cards: cards.map((c) => c.textContent),
    groups: groups.map((g) => [g.kids[0].textContent, g.kids[1].textContent]),
    dots: cards.map((c) => c.kids[0].kids[1].attrs.title) })); }, 60);
"""
PAGES = {k: f"/{k}/" for k in ("guardian", "academic", "equity", "counter")}
AG = {k: {"num": n, "name": k.title() + " Agent", "short": k.title(), "color": "#fff"} for k, n in
      (("guardian", 1), ("academic", 3), ("equity", 4), ("counter", 5))}
LEDGER = {"day": "2026-12-22", "days": ["2026-12-22"], "now": "2026-12-22T18:00:00+05:30", "agents": AG,
          "events": [{"id": "1", "agent": "guardian", "kind": "ping", "ts": "2026-12-22T17:00:00+05:30", "title": "Pay the fee"}]}
HOME = {"tasks": {"overdue": [{"title": "A"}], "today": [{"title": "B", "priority": "P1"}], "next": [{"title": "C", "priority": "P2"}]},
        "mail": [{"subject": "M"}], "mail_other": 3, "mail_rest": [], "academic": [], "equity": []}


def state(home=HOME, off=()):
    return {"agents": [{"id": k, "online": k not in off} for k in AG], "needs_you": [], "home": home}


@unittest.skipUnless(shutil.which("node"), "needs node")
class Failed(unittest.TestCase):
    def page(self, js=None, **answers):
        go = {"/pages.json": PAGES, **{{"st": "/api/state", "led": "/api/ledger"}[k]: v for k, v in answers.items()}}
        src = PAGE.replace("__ANSWERS__", json.dumps(go)) + (js or JS.read_text(encoding="utf-8")) + OUT
        r = subprocess.run(["node", "-"], input=src, capture_output=True, text=True, encoding="utf-8", timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr[-800:])
        return json.loads(r.stdout)

    def test_no_state(self):
        o = self.page(led=LEDGER)
        for box in ("tasks", "mail", "stocks"):
            self.assertEqual(o[box], "Can't load this right now.")
        self.assertEqual(o["n"], "")
        self.assertEqual(len(o["cards"]), 2)
        self.assertEqual(set(o["dots"]), {"Status can't load"})
        self.assertIn("can't load the agents' status", o["now"])

    def test_no_state_and_no_log(self):
        o = self.page()
        # only the sections that have a card, each with its line, in the page's order; My Day (index.html) holds its own card
        self.assertEqual(o["groups"], [["Money and Investing", "See which stocks to watch."]])
        self.assertEqual(len(o["cards"]), 2)
        for c, name in zip(o["cards"], ("Outlook & Tasks Guardian", "Equity Intelligence")):
            self.assertIn(name, c)
            self.assertIn("Can't load today's counts.", c)
            self.assertNotRegex(c, r"\b0\b")
        self.assertEqual(set(o["dots"]), {"Status can't load"})
        self.assertIn("Can't load", o["now"])
        self.assertIn("Can't load", o["cant"])

    def test_no_log_only(self):
        o = self.page(st=state())
        self.assertIn("Can't load today's alerts", o["now"])
        self.assertEqual(set(o["dots"]), {"Active"})
        self.assertTrue(all("Can't load today's counts." in c for c in o["cards"]))

    def test_an_agent_that_is_not_running_is_not_all_clear(self):
        empty = {"tasks": {"overdue": [], "today": [], "next": []}, "mail": [], "mail_other": 0, "mail_rest": [], "academic": [], "equity": []}
        o = self.page(st=state(empty, off=("guardian",)), led=LEDGER)
        for box in ("tasks", "mail"):
            self.assertIn("is not running, so this can't load.", o[box])
            self.assertNotIn("Nothing", o[box])
        o = self.page(st=state(empty), led=LEDGER)
        self.assertIn("Nothing due today.", o["tasks"])

    def test_the_number_on_a_box_counts_the_rows_under_it(self):
        o = self.page(st=state(), led=LEDGER)
        self.assertEqual((o["n"], o["nmail"]), ("3", "4"))
        self.assertIn("High", o["tasks"])
        self.assertNotRegex(o["tasks"], r"\bP[123]\b")


if __name__ == "__main__":
    unittest.main()
