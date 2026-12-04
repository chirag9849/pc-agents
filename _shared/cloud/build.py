"""Copy the dashboards and the Sui kit into public/ for `wrangler deploy`.

Site map (design note, evening): the orchestrator (sub-agent 00) is the homepage at /,
each agent has its own page under /<agent>/ (/guardian/, /placement/, /academic/ once its UI
exists). Agent UIs use root paths on the PC (/app.js); they are rewritten to /<agent>/...
here, and each gets a small "All agents" link back to the homepage. pages.json tells the
homepage which agent pages exist."""
import json
import os
import shutil
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent                      # Sub-Agents/
PUB = HERE / "public"
# Agents a person added themselves (suite "add-agent", _shared/suitekit/addagent.py): their pages go on the site too.
sys.path.insert(0, str(HERE.parent / "suitekit"))

if PUB.exists():
    shutil.rmtree(PUB)
(PUB / "_shared").mkdir(parents=True)
shutil.copytree(HERE.parent / "sui", PUB / "_shared" / "sui", ignore=shutil.ignore_patterns("*.md"))

# The homepage: the orchestrator's UI at the root.
orch = ROOT / "Orchestrator" / "ui"
for f in orch.iterdir():
    if f.is_file():
        shutil.copy(f, PUB / f.name)

BACK = ('<div style="max-width:1840px;margin:0 auto;padding:12px clamp(16px,2.2vw,40px) 0">'
        '<a href="/" class="sui-btn" style="text-decoration:none;display:inline-block">‹ All agents</a></div>')

# Each agent's own page. Add ("academic", "Academic Command Center skill") once its UI reads cloud data.
PUBLISH = [("guardian", "Outlook and Tasks Guardian skill"),
           ("placement", "Placement Intelligence skill"),
           ("academic", "Academic Command Center skill"),
           ("equity", "Equity Intelligence skill")]
try:
    import addagent
    PUBLISH += [(aid, folder) for aid, folder in addagent.site_folders(ROOT)]
except ImportError:                        # a copy without the suite kit
    pass
pages = {}
for agent, folder in PUBLISH:
    ui = ROOT / folder / "ui"
    if (ui / "index.html").exists():
        shutil.copytree(ui, PUB / agent)
        own = {p.name for p in ui.iterdir() if p.is_file()}
        for page in (PUB / agent).glob("*.html"):       # its UI uses root paths (/app.js); move them under /<agent>/
            t = page.read_text(encoding="utf-8")
            for name in own:
                t = t.replace(f'"/{name}"', f'"/{agent}/{name}"')
            if "/_shared/sui/simple.css" not in t:                # the public pages' clean-up layer
                t = t.replace("</head>", '<link rel="stylesheet" href="/_shared/sui/simple.css">\n</head>', 1)
                t = t.replace("</body>", '<script src="/_shared/sui/simple.js"></script>\n</body>', 1)
            if "‹ All agents</a>" not in t and "<body" in t:
                i = t.index(">", t.index("<body")) + 1
                t = t[:i] + "\n" + BACK + t[i:]
            page.write_text(t, encoding="utf-8")
        pages[agent] = f"/{agent}/"
# Relay (2026-11-28): the owner's model router, shown on its own page /relay/ and as its own card under the agents,
# marked as separate from the sub-agents. Not in pages.json (that lists agents). Counts only: see relay_stats.py.
# Only the owner's own site has the Relay and Suite pages (the folders are not in the public copy): a friend's site has none.
HAS_RELAY = (HERE / "relay_page").exists()
if HAS_RELAY:
    shutil.copytree(HERE / "relay_page", PUB / "relay")
RELAY_CARD = ('\n<a href="/relay/" class="sui-panel" style="display:flex;flex-wrap:wrap;align-items:center;gap:6px 14px;'
              'margin-top:16px;padding:14px 18px;text-decoration:none;color:inherit;border-top:3px solid var(--sui-grey)">'
              '<span class="sui-label" style="background:#f0f3fa;color:#080a10;padding:2px 8px;font-size:11px">Not a sub-agent</span>'
              '<b style="font-weight:400;font-size:19px">Relay</b>'
              '<span style="color:var(--sui-dim);flex:1 1 320px">Picks the right Claude model for each of my messages to save my usage. '
              'Friends using it, and how much it saves compared with default Claude.</span>'
              '<span style="color:var(--sui-dim)">Open ›</span></a>')
_home = PUB / "index.html"
_t = _home.read_text(encoding="utf-8")
_slot = '<div class="agents" id="agents"></div>'
if HAS_RELAY and _slot in _t and "/relay/" not in _t:
    _home.write_text(_t.replace(_slot, _slot + RELAY_CARD, 1), encoding="utf-8")
# Suite invites (2026-12-02): the owner's admin page /suite/ (owner-only, like the Relay one). Copied BEFORE the sign-in
# loop below so it gets the shared Sign in button. Its files hold no names or PINs; those come from /api/suite/*.
if (HERE / "suite_invites").exists():
    shutil.copytree(HERE / "suite_invites", PUB / "suite")
# Chat search map (2026-12-04): /chat-search/, the 3D word map of the owner's chats. Copied BEFORE the sign-in loop so
# it gets the Sign in button. The page carries made-up words only; his own map comes from GET /api/chatmap, which the
# Worker answers only for the owner's cookie (401 otherwise). The publisher's helper (chatmap_sync.py) stays on the PC.
# OFF unless the owner turns it on (his word of 4 Dec 2026: "Not now"): the page is built only when the user variable
# SUI_CHAT_MAP says on. A build from any shell, with or without his variables, leaves it out by default.
HAS_CHATMAP = (HERE / "chat_search").exists() and os.environ.get("SUI_CHAT_MAP", "").strip().lower() in ("on", "1", "true", "yes")
if HAS_CHATMAP:
    shutil.copytree(HERE / "chat_search", PUB / "chat-search", ignore=shutil.ignore_patterns("*.py", "__pycache__", "*.md"))
# Owner sign-in (a design rule, LOGIN_CONTRACT.md): every public page (homepage + agent pages) gets the
# "Sign in" button, the visitors' notice and the blur safety net for hidden values. Not /demo.
for page in PUB.rglob("*.html"):
    t = page.read_text(encoding="utf-8")
    if "/_shared/sui/owner.js" not in t and "</body>" in t:
        page.write_text(t.replace("</body>", '<script src="/_shared/sui/owner.js"></script>\n</body>', 1), encoding="utf-8")
# Relay invites (2026-11-28): the owner's admin page /relay/invites/. Copied after the loop above because it has its
# own sign-in form (no owner.js). Its files hold no names or PINs; those come from /api/relay/* with the owner cookie.
if (HERE / "relay_invites").exists():
    shutil.copytree(HERE / "relay_invites", PUB / "relay" / "invites")
# All Public Repositories (2026-12-02): the owner's portfolio page /repos/ (cards with a screenshot, a short description and a
# GitHub link) and a card for it on the homepage, under the agents. Copied after the sign-in loop: it has no sign-in button
# (nothing on it needs one). Owner's site only: the folder is not in the public copy, so a friend's site has no such page.
if (HERE / "repos_page").exists():
    shutil.copytree(HERE / "repos_page", PUB / "repos")
    _t = _home.read_text(encoding="utf-8")
    _card = ('\n<a href="/repos/" class="sui-panel" style="display:flex;flex-wrap:wrap;align-items:center;gap:6px 14px;'
             'margin-top:16px;padding:14px 18px;text-decoration:none;color:inherit;border-top:3px solid var(--sui-blue)">'
             '<b style="font-weight:400;font-size:19px">All Public Repositories</b>'
             '<span style="color:var(--sui-dim);flex:1 1 320px">The tools I have shared on GitHub, with a short description '
             'and a screenshot of each.</span>'
             '<span style="color:var(--sui-dim)">Open \u203a</span></a>')
    if "/repos/" not in _t:
        _after = _t.index(RELAY_CARD) + len(RELAY_CARD) if RELAY_CARD in _t else (_t.index(_slot) + len(_slot) if _slot in _t else -1)
        if _after >= 0:
            _home.write_text(_t[:_after] + _card + _t[_after:], encoding="utf-8")
# The chat search map's card on the homepage, after the repositories card (else after Relay's, else after the agents).
if HAS_CHATMAP:
    _t = _home.read_text(encoding="utf-8")
    _card = ('\n<a href="/chat-search/" class="sui-panel" style="display:flex;flex-wrap:wrap;align-items:center;gap:6px 14px;'
             'margin-top:16px;padding:14px 18px;text-decoration:none;color:inherit;border-top:3px solid var(--sui-blue)">'
             '<b style="font-weight:400;font-size:19px">Chat Search Map</b>'
             '<span style="color:var(--sui-dim);flex:1 1 320px">The words of my Claude chats as a 3D map, and how a search '
             'finds a chat.</span>'
             '<span style="color:var(--sui-dim)">Open \u203a</span></a>')
    if 'href="/chat-search/"' not in _t:
        _r = _t.find('<a href="/repos/"')
        _after = (_t.index("</a>", _r) + 4 if _r >= 0 else _t.index(RELAY_CARD) + len(RELAY_CARD) if RELAY_CARD in _t
                  else _t.index(_slot) + len(_slot) if _slot in _t else -1)
        if _after >= 0:
            _home.write_text(_t[:_after] + _card + _t[_after:], encoding="utf-8")
# Cache-busting: every deploy tags local scripts and styles with a version, so browsers never
# mix a new page with an old cached app.js.
import re, time
VER = str(int(time.time()))
for page in PUB.rglob("*.html"):
    s = page.read_text(encoding="utf-8")
    s = re.sub(r'((?:src|href)="/[^"?#]+\.(?:js|css))"', lambda m: f'{m.group(1)}?v={VER}"', s)
    page.write_text(s, encoding="utf-8")
(PUB / "pages.json").write_text(json.dumps(pages), encoding="utf-8")
# /demo: the frozen copy for the recorded demo (built by Demo Drill/build_demo.py)
DEMO = ROOT / "Demo Drill" / "site"
if DEMO.exists():
    shutil.copytree(DEMO, PUB / "demo")
    # A design rule (2026-11-21): the demo's frozen data is real (his tasks, contacts, roles, position, theses).
    # Serve only the public (blurred) version of it, like the live site shows visitors.
    import redact
    dd = PUB / "demo" / "data"
    eq = dd / "state_equity.json"
    if eq.exists():
        redact.note_positions(json.loads(eq.read_text(encoding="utf-8")))
    for f in dd.glob("state_*.json"):
        f.write_text(json.dumps(redact.public_state(f.stem[6:], json.loads(f.read_text(encoding="utf-8"))),
                                ensure_ascii=False), encoding="utf-8")
    lf = dd / "ledger.json"
    if lf.exists():
        led = json.loads(lf.read_text(encoding="utf-8"))
        if isinstance(led, dict) and isinstance(led.get("events"), list):
            led["events"] = [redact.public_event(e) for e in led["events"]]
            led["redacted"] = True
            lf.write_text(json.dumps(led, ensure_ascii=False), encoding="utf-8")
(PUB / "robots.txt").write_text("User-agent: *\nDisallow: /\n", encoding="utf-8")   # viewable by link, not indexed
# Portfolio images carry a content hash in their name (name.<8 hex>.avif|webp), so browsers may keep them a year. Pages applies
# _headers to static files itself; /repos/img/* never reaches pages/_worker.js (its _routes.json includes only /api/*).
(PUB / "_headers").write_text("/repos/img/*\n  Cache-Control: public, max-age=31536000, immutable\n", encoding="utf-8")
# An unknown address answers 404 with this page. Without it, Cloudflare Pages treats the site as a single-page app and
# answers 200 with the homepage, so a typo such as /guardain/ looked like the homepage (2026-12-02 review).
NOT_FOUND = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex">
<title>Page not found</title>
<link rel="stylesheet" href="/_shared/sui/sui.css">
</head>
<body class="sui-grain">
<main class="sui-panel" style="max-width:560px;margin:15vh auto;padding:28px 32px">
<h1 style="margin:0 0 10px;font-weight:500">This page does not exist</h1>
<p style="margin:0 0 20px;color:var(--sui-dim)">Check the address, or go back to the homepage.</p>
<a class="sui-btn" href="/" style="text-decoration:none">Back to the homepage</a>
</main>
</body>
</html>
"""
(PUB / "404.html").write_text(NOT_FOUND, encoding="utf-8")
print("public/ ready:", sorted(str(p.relative_to(PUB)) for p in PUB.rglob("*") if p.is_file()))
