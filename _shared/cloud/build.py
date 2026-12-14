"""Copy the dashboards and the Sui kit into public/ for `wrangler deploy`.

Site map (design note, evening): the orchestrator (sub-agent 00) is the homepage at /,
each agent has its own page under /<agent>/ (/guardian/, /academic/, /equity/ once its UI
exists). Agent UIs use root paths on the PC (/app.js); they are rewritten to /<agent>/...
here, and each gets a small "All agents" link back to the homepage. pages.json tells the
homepage which agent pages exist."""
import html
import json
import os
import re
import shutil
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent                      # Sub-Agents/
PUB = HERE / "public"
# The site's display name (2026-12-13, owner: "rename the website"; the final name is not decided yet). ONE place: every
# element with a data-site-name attribute (the homepage title and heading, the projects page brand) gets this text at
# build time. The PC homepage keeps its own default. Never the domain, the Worker names or the "Sui" kit name.
# build.py is a friend file (no owner value in it): the owner's own name is the one line of site_name.txt next to it,
# which is private (.publicignore); a friend's site, with no such file, says SITE_NAME.
SITE_NAME = "My Agents"
_name_file = HERE / "site_name.txt"
if _name_file.is_file():
    SITE_NAME = (_name_file.read_text(encoding="utf-8").strip().splitlines() or [SITE_NAME])[0].strip() or SITE_NAME


def word_mark(name: str) -> str:
    """The site's word-mark (design note: the main word large, "by <who>" small under it, a logo-type on the top left
    of the header): a small infinity in the site blue, the main word, and "by <who>" small under it; a link home. A name without " by " (a friend's "My Agents") is one line.
    Colours and type come from sui.css (.sui-mark), so both themes follow the variables."""
    main, by, who = name.rpartition(" by ")
    if not by:
        main, who = name, ""
    e = lambda s: html.escape(s, quote=True)
    return (f'<a class="sui-mark" href="/" aria-label="{e(name)}, home">'
            '<svg class="sui-mark-glyph" viewBox="0 0 32 16" aria-hidden="true" focusable="false">'
            '<path d="M16 8C13 4.6 11 3 8 3a5 5 0 0 0 0 10c3 0 5-1.6 8-5s5-5 8-5a5 5 0 0 1 0 10c-3 0-5-1.6-8-5z"/></svg>'
            f'<span class="sui-mark-txt"><span class="sui-mark-main">{e(main)}</span>'
            + (f'<span class="sui-mark-by">by {e(who)}</span>' if who else '') + '</span></a>')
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
# Placement Intelligence is off the site since 2026-12-13 (owner): the skill stays on the PC, its page is gone, and old
# /placement/ links go to /role-decoder/ in the Worker (Role Decoder took its place). Do not add it back here.
PUBLISH = [("guardian", "Outlook and Tasks Guardian skill"),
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
# Relay (2026-11-28): the owner's model router, its own page /relay/ (counts only: see relay_stats.py). Only the owner's own
# site has the Relay and Suite pages (the folders are not in the public copy): a friend's site has none.
HAS_RELAY = (HERE / "relay_page").exists()
if HAS_RELAY:
    shutil.copytree(HERE / "relay_page", PUB / "relay")
_home = PUB / "index.html"
_slot = '<div class="agents" id="agents"></div>'
# Friend Suite (2026-12-04): /suite/ says what the Suite is (parts from each part's suite.json, install steps, systems,
# release); its counts come from /api/suite/overview for the owner only, blurred for visitors. The invite tools moved
# to /suite/invites/ (owner-only, as on 2 Dec at /suite/). Both are copied BEFORE the sign-in loop below so they get the
# shared Sign in button. Their files hold no names or PINs; those come from /api/suite/* with the owner cookie.
HAS_SUITE = (HERE / "suite_page").exists()
if HAS_SUITE:
    shutil.copytree(HERE / "suite_page", PUB / "suite")
if (HERE / "suite_invites").exists():
    shutil.copytree(HERE / "suite_invites", PUB / "suite" / "invites")
# Chat search map (2026-12-04): /chat-search/, the 3D word map of the owner's chats. Copied BEFORE the sign-in loop so
# it gets the Sign in button. The page carries made-up words only; his own map comes from GET /api/chatmap, which the
# Worker answers only for the owner's cookie (401 otherwise). The publisher's helper (chatmap_sync.py) stays on the PC.
# OFF unless the owner turns it on (his word of 4 Dec 2026: "Not now"): the page is built only when the user variable
# SUI_CHAT_MAP says on. A build from any shell, with or without his variables, leaves it out by default.
HAS_CHATMAP = (HERE / "chat_search").exists() and os.environ.get("SUI_CHAT_MAP", "").strip().lower() in ("on", "1", "true", "yes")
if HAS_CHATMAP:
    shutil.copytree(HERE / "chat_search", PUB / "chat-search", ignore=shutil.ignore_patterns("*.py", "__pycache__", "*.md"))
# Role Decoder (2026-12-13): /role-decoder/, for everyone. It replaced Placement and the owner's /jobs/ page (his
# applications now sit in its owner view, role_decoder_page/owner/). The Worker serves all of /role-decoder/*
# (src/roledecoder.js rdPage): owner/* only to his cookie, 404 for everyone else; Pages never serves it (deploy_pages.py
# drops it from its copy and routes /role-decoder/* to the Worker). /jobs/ and /placement/ links go to /role-decoder/.
# Copied BEFORE the sign-in loop so it gets the Sign in button. The files hold no job text, PIN or spend.
HAS_ROLE_DECODER = (HERE / "role_decoder_page").exists()
if HAS_ROLE_DECODER:
    shutil.copytree(HERE / "role_decoder_page", PUB / "role-decoder")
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
# Relay and Relay Memory as cards among the agents (2026-12-04, owner: "show Relay and this Relay memory thing also as an
# agent only, so it's simpler to understand"). ONE place for their names, lines and links. Relay Memory is Chat Search being
# merged into Relay; until the merge lands its card opens the chat map page (made-up words for visitors; his own map stays
# owner-only). When the merge lands, change "name" / "href" / "text" here only. classic.js draws them after the agents.
# A card whose page is not in this build has no link (the chat map is built only with SUI_CHAT_MAP on).
APP_CARDS = [
    # Role Decoder (2026-12-13): the public page that replaced Placement on the site. Free for anyone; deep research by PIN.
    {"name": "Role Decoder", "status": "In use", "href": "/role-decoder/", "needs": HAS_ROLE_DECODER, "color": "var(--sui-grey)",
     "text": "Paste any job description and see what the role really is, who gets hired and where people go next."},
    {"name": "Relay", "status": "In use", "href": "/relay/", "needs": HAS_RELAY, "color": "var(--sui-grey)",
     "text": "Picks the cheapest Claude model for each message."},
    {"name": "Relay Memory", "status": "In use", "href": "/chat-search/", "needs": HAS_RELAY, "linked": HAS_CHATMAP,
     "color": "var(--sui-grey)",
     "text": ("Searches my chats. Visitors see made-up words."
              if HAS_CHATMAP else "Searches my past Claude chats.")},
    # Friend Suite (2026-12-04, owner: "why is it not on my website? ... similar to how relay I can send from my own
    # website, through pins"). The page /suite/ was built and deployed on 2 Dec but nothing linked to it. Visitors see
    # one line there; the invite tools show only to the signed-in owner. 2026-12-04 23:2x, owner: "make this like the final
    # version": statuses read In use / Invite only (no "being built" or "not released" wording on the homepage).
    # 2026-12-13: the Friend Suite is now called Nova (its page is rebuilt separately); the card keeps /suite/.
    {"name": "Nova", "status": "Invite only", "href": "/suite/", "needs": HAS_SUITE,
     "color": "var(--sui-grey)",
     "text": "Jarvis, Second Brain and the agents. One PIN."},
]
_apps = [{k: c[k] for k in ("name", "status", "text", "color")} | ({"href": c["href"]} if c.get("linked", True) else {})
         for c in APP_CARDS if c["needs"]]
_t = _home.read_text(encoding="utf-8")
if _apps and _slot in _t and 'id="app-cards"' not in _t:
    _json = json.dumps(_apps, ensure_ascii=False).replace("<", "\\u003c")
    _t = _t.replace(_slot, _slot + f'\n<script type="application/json" id="app-cards">{_json}</script>', 1)
    _home.write_text(_t, encoding="utf-8")
# Projects (2026-12-02 as "All Public Repositories"; renamed and made prominent 2026-12-04, owner: "a bigger button ...
# Maybe write it as 'Portfolio' or something"). Not "Portfolio": on this site that reads as a stock portfolio (Equity, the
# strategy's "My portfolio"). The page stays at /repos/ (cards with a picture, a short description and a GitHub link).
# On the homepage: a wide Projects panel after the agents, with three of the page's own pictures (2026-12-13: one heading,
# the count and one link; the "See my projects" intro button is gone, the panel is the way in). The Health / Costs / Apps
# block (#sys) comes after it. Copied after the sign-in loop: no sign-in button (nothing on it needs one). Owner's site only:
# the folder is not in the public copy, so a friend's site has no such page.
PROJECTS_PICS = ["jarvis-voice", "relay-public", "latest-first-public"]       # slugs of /repos/img pictures on the panel
if (HERE / "repos_page").exists():
    shutil.copytree(HERE / "repos_page", PUB / "repos")
    import re as _re
    _repos = (HERE / "repos_page" / "index.html").read_text(encoding="utf-8")
    _count = len(_re.findall(r'<article class="sui-panel repo">', _repos))
    _pics = []
    for _slug in PROJECTS_PICS:
        _av = _re.search(rf'/repos/img/({_re.escape(_slug)}-480\.[0-9a-f]{{8}}\.avif)', _repos)
        _wb = _re.search(rf'/repos/img/({_re.escape(_slug)}-480\.[0-9a-f]{{8}}\.webp)', _repos)
        if _av and _wb:
            _pics.append(f'<picture><source type="image/avif" srcset="/repos/img/{_av.group(1)}">'
                         f'<img src="/repos/img/{_wb.group(1)}" alt="" width="480" height="300" loading="lazy" decoding="async"></picture>')
    _panel = ('\n<h2>Projects</h2>\n<a href="/repos/" class="sui-panel projects" id="projects">'
              '<div class="pj-band sui-stepped-blue" aria-hidden="true"></div>'
              '<div class="pj-text">'
              f'<span class="pj-n">{_count}</span><span class="pj-l">apps on GitHub</span>'
              '<span class="sui-btn primary">See all \u203a</span></div>'
              + (f'<div class="pj-shots" aria-hidden="true">{"".join(_pics)}</div>' if _pics else '') + '</a>')
    _t = _home.read_text(encoding="utf-8")
    if 'id="projects"' not in _t and _slot in _t:
        _end = _t.index(_slot) + len(_slot)
        _j = _t.find('<script type="application/json" id="app-cards">', _end)
        if _j == _end + 1:                                   # keep the app cards' data right after the grid
            _end = _t.index("</script>", _j) + len("</script>")
        _t = _t[:_end] + _panel + _t[_end:]
        _home.write_text(_t, encoding="utf-8")
# The site's name (SITE_NAME above) into every element marked data-site-name, on every built page.
_name_rx = re.compile(r'(<[a-z0-9]+\b[^>]*\bdata-site-name\b[^>]*>)[^<]*(</)')
_site_name = html.escape(SITE_NAME, quote=False)
for page in PUB.rglob("*.html"):
    s = page.read_text(encoding="utf-8")
    if "data-site-name" in s:
        page.write_text(_name_rx.sub(lambda m: m.group(1) + _site_name + m.group(2), s), encoding="utf-8")
# The word-mark (word_mark above) first in the header of every page (.top or .ap-top; a page with none gets a header of its
# own), and every other page's title ends with the site's name ("Relay · <site name>"). The homepage: the mark is its
# heading (an h1 in the header) and the old big name under the header goes, so the name is said once. Redirect pages: none.
_MARK = word_mark(SITE_NAME)
_top_rx = re.compile(r'<(?:header|div)\b[^>]*\bclass="(?:[^"]*\s)?(?:top|ap-top)(?:\s[^"]*)?"[^>]*>')
_title_rx = re.compile(r"<title>([^<]+)</title>")
for page in PUB.rglob("*.html"):
    s = page.read_text(encoding="utf-8")
    if 'http-equiv="refresh"' in s or 'class="sui-mark"' in s:
        continue
    home = page == _home
    mark = f'<h1 class="sui-mark-h">{_MARK}</h1>' if home else _MARK
    m = _top_rx.search(s)
    if m:
        s = s[:m.end()] + "\n" + mark + s[m.end():]
    elif "<body" in s:
        i = s.index(">", s.index("<body")) + 1
        s = s[:i] + f'\n<header class="top sui-mark-bar">{mark}</header>' + s[i:]
    if home:
        s = re.sub(r'\s*<section class="intro">\s*<h1 data-site-name>[^<]*</h1>\s*</section>', "", s, count=1)
    s = _title_rx.sub(lambda t: t.group(0) if _site_name in t.group(1)
                      else f"<title>{t.group(1)} · {_site_name}</title>", s, count=1)
    page.write_text(s, encoding="utf-8")
# Cache-busting: every deploy tags local scripts and styles with a version, so browsers never
# mix a new page with an old cached app.js.
import time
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
<title>Page not found · __NAME__</title>
<link rel="stylesheet" href="/_shared/sui/sui.css">
</head>
<body class="sui-grain">
<header class="top sui-mark-bar">__MARK__</header>
<main class="sui-panel" style="max-width:560px;margin:12vh auto;padding:28px 32px">
<h1 style="margin:0 0 10px;font-weight:500">This page does not exist</h1>
<p style="margin:0 0 20px;color:var(--sui-dim)">Check the address, or go back to the homepage.</p>
<a class="sui-btn" href="/" style="text-decoration:none">Back to the homepage</a>
</main>
</body>
</html>
"""
(PUB / "404.html").write_text(NOT_FOUND.replace("__MARK__", _MARK).replace("__NAME__", _site_name), encoding="utf-8")
# Dark / light switch: theme.js goes in the <head> of EVERY page this build emits (404 included), first, so
# data-theme is set before the first paint (no dark flash in light mode). It also puts the sun / moon button in the header.
# Done last so no page written above is missed; the tag carries the same cache-busting version as the other local files.
_THEME_TAG = f'<script src="/_shared/sui/theme.js?v={VER}"></script>'
for page in PUB.rglob("*.html"):
    s = page.read_text(encoding="utf-8")
    if "/_shared/sui/theme.js" in s or 'http-equiv="refresh"' in s:      # a redirect page has no script (test_relay_invites) and nothing to switch
        continue
    s2 = re.sub(r"(<head[^>]*>)", lambda m: m.group(1) + "\n" + _THEME_TAG, s, count=1, flags=re.I)
    if s2 == s:                                   # a fragment with no <head>: put it first
        s2 = _THEME_TAG + "\n" + s
    page.write_text(s2, encoding="utf-8")
print("public/ ready:", sorted(str(p.relative_to(PUB)) for p in PUB.rglob("*") if p.is_file()))
