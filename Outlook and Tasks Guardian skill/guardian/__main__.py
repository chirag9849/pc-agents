"""python -m guardian <command>

  run                 the service: a cycle every poll_seconds + the dashboard (http://127.0.0.1:8781)
  once [--json]       one cycle, print a summary (the orchestrator calls this)
  connect outlook     sign in to your work Microsoft 365 (device code)
  connect google      sign in to Google Tasks (needs data/google_client_secret.json)
  connect ntfy        make a private ntfy topic for phone pushes and send a test
  status              what's linked
  demo [--serve] [--no-claude]   sample day on fake data; --serve opens it on port 8791
  popup-test          show the Sui pop-up once
"""
from __future__ import annotations

import json
import logging
import logging.handlers
import secrets
import sys
import time
from datetime import datetime, timedelta

from . import DATA, ROOT, config
from .engine import Guardian
from .store import Store


def _setup_log():
    DATA.mkdir(exist_ok=True)
    h = logging.handlers.RotatingFileHandler(DATA / "guardian.log", maxBytes=1_000_000, backupCount=3, encoding="utf-8")
    h.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    logging.basicConfig(level=logging.INFO, handlers=[h])


def _set_config(section: str, key: str, value: str):
    """Write one value into config.toml (created from the example if missing)."""
    p = ROOT / "config.toml"
    if not p.exists():
        p.write_text((ROOT / "config.example.toml").read_text(encoding="utf-8"), encoding="utf-8")
    lines = p.read_text(encoding="utf-8").splitlines()
    out, sec, done = [], None, False
    for ln in lines:
        s = ln.strip()
        if s.startswith("[") and s.endswith("]"):
            if sec == section and not done:
                out.append(f'{key} = "{value}"')
                done = True
            sec = s[1:-1]
        if sec == section and s.split("=")[0].strip() == key and not s.startswith("#"):
            ln, done = f'{key} = "{value}"', True
        out.append(ln)
    if not done:
        if sec != section:
            out.append(f"\n[{section}]")
        out.append(f'{key} = "{value}"')
    p.write_text("\n".join(out) + "\n", encoding="utf-8")


def build(cfg) -> Guardian:
    from .gtasks import GTasks
    from .outlook import Outlook
    from .triage import Triage
    tz = config.tz(cfg)
    store = Store(DATA / "guardian.db")
    key = store.get("api_key") or secrets.token_urlsafe(12)
    store.put("api_key", key)
    cfg["_api_key"] = key
    gt = GTasks(cfg, tz)
    g = Guardian(cfg, store, Outlook(cfg, tz), gt, Triage(cfg), lambda: datetime.now(tz))
    from .gcal import GCal
    g.gcal = GCal(cfg, tz, gt)                  # interim calendar until Outlook is approved
    mode = cfg["outlook"].get("browser_read", True)
    if mode:
        # design note: until IT approves Graph, read the Outlook inbox list in a browser; Graph takes over
        # by itself once linked (engine.mail_src). "headless" (default since 21 Nov ~12:00): an invisible Brave on
        # its own profile (owaheadless.py). True/"bridge": his Brave through the Portal Bridge, which needs a
        # visible window for Outlook to draw (the owner said no to that).
        import threading
        from . import SHARED
        from .owamail import OwaMail
        if str(SHARED / "bridge") not in sys.path:
            sys.path.insert(0, str(SHARED / "bridge"))
        import bridgekit
        g.bridge = bridgekit.Bridge("guardian")      # still served on /bridge/* (harmless when unused)
        if mode == "headless":
            from .owaheadless import HeadlessOutlook
            g.owa = OwaMail(cfg, tz, store, HeadlessOutlook(), g.now_fn)
        else:
            g.owa = OwaMail(cfg, tz, store, g.bridge, g.now_fn)
        g.owa.on_ready = lambda: threading.Thread(target=g.cycle, daemon=True, name="owa-cycle").start()
        g.owa.on_change = lambda: setattr(g, "version", g.version + 1)   # a pin job finished (2026-11-22)
    if (cfg.get("calendar") or {}).get("outlook_read"):
        # design note: his Outlook calendar (classes) through his Brave, Portal Bridge op "calendar" (owacal.py):
        # busy time for booking + _shared/calendar/outlook.json for the Academic agent. Read only.
        import threading
        from . import SHARED
        from .owacal import OwaCal
        if getattr(g, "bridge", None) is None:
            if str(SHARED / "bridge") not in sys.path:
                sys.path.insert(0, str(SHARED / "bridge"))
            import bridgekit
            g.bridge = bridgekit.Bridge("guardian")
        g.owacal = OwaCal(cfg, tz, store, g.bridge, g.now_fn)
        g.owacal.on_ready = lambda: threading.Thread(target=g.cycle, daemon=True, name="owacal-cycle").start()
    return g


def demo_port(text: str):
    """The demo's port from PORT, or None. Only ASCII digits: "²".isdigit() is True but int("²") raises."""
    if not (text.isascii() and text.isdecimal()):
        return None
    n = int(text)
    return n if 0 < n < 65536 else None


def port_in_use(e: OSError) -> bool:
    """True only for "address already in use" (10048 is Windows' own number), not for a permission error."""
    import errno
    return e.errno in (errno.EADDRINUSE, 10048) or getattr(e, "winerror", None) == 10048


def main(argv=None):
    argv = argv if argv is not None else sys.argv[1:]
    cmd = argv[0] if argv else "run"
    cfg = config.load()

    if cmd == "demo":
        from . import demo, server
        import os
        port_text = os.environ.get("PORT", "8791").strip()
        if "--serve" in argv and demo_port(port_text) is None:
            print(f"PORT must be a number from 1 to 65535, not {port_text!r}.")
            sys.exit(2)
        g = demo.run(use_claude="--no-claude" not in argv)
        s = demo.write_outputs(g)
        print(f"Made-up day done: {s['kpis']['open']} open tasks, {s['kpis']['blocks']} blocks, "
              f"{s['kpis']['important_mail']} important of {s['kpis']['mail_scanned']} mails, "
              f"{len(g.sent_log)} notifications, {g.triage.calls} Claude calls.")
        print(f"Outputs in {DATA}")
        if "--serve" in argv:
            port = int(port_text)
            try:
                server.serve(g, "127.0.0.1", port)
            except OSError as e:
                if not port_in_use(e):
                    print(f"Could not open port {port}: {e.strerror or e}. Pick a port above 1024: PORT=8792 python -m guardian demo --serve")
                    sys.exit(1)
                print(f"Port {port} is in use. Stop the other demo, or pick another port: PORT=8792 python -m guardian demo --serve")
                sys.exit(1)
            print(f"Dashboard: http://127.0.0.1:{port}/   (Ctrl+C to stop)", flush=True)
            while True:
                time.sleep(3600)
        return

    if cmd == "popup-test":
        from . import popup
        popup.main({"tag": "Up next · 15:00", "title": "Draft investor one-pager (Series A note)",
                    "body": "60 min block until 16:00 · Google Tasks", "actions": ["Start", "Snooze 15m", "Reschedule"]})
        return

    g = build(cfg)
    if cmd == "connect":
        what = argv[1] if len(argv) > 1 else ""
        if what == "outlook":
            me = g.outlook.sign_in()
            g.store.put("me", me)
            print(f"▲ Outlook linked: {me['name']} <{me['mail']}>")
        elif what == "google":
            g.gtasks.sign_in(login_hint=argv[2] if len(argv) > 2 else "")
            lists = g.gtasks.lists()
            g.store.put("google_account", f"{len(lists)} lists: " + ", ".join(L['title'] for L in lists[:4]))
            print(f"▲ Google Tasks linked: {len(lists)} lists ({', '.join(L['title'] for L in lists)})")
        elif what == "ntfy":
            topic = cfg["notify"]["ntfy_topic"] or "guardian-" + secrets.token_hex(8)
            _set_config("notify", "ntfy_topic", topic)
            cfg["notify"]["ntfy_topic"] = topic
            from . import notify
            ok = notify.ntfy({"tag": "Guardian", "title": "Phone linked", "body": "You'll get nudges here.", "actions": []}, cfg)
            print(f"▲ ntfy topic: {topic}\nInstall the ntfy app, tap +, subscribe to this topic. Test push sent: {ok}")
        else:
            print("connect outlook | google | ntfy")
        return

    if cmd in ("backfill", "showcase"):
        print("Refused: the owner asked for real activity only (2026-11-20). History generators are off; see the author's notes.")
        return
    if cmd == "backfill":
        from . import backfill
        tz = config.tz(cfg)
        arg = lambda k, d: argv[argv.index(k) + 1] if k in argv else d
        start = datetime.fromisoformat(arg("--from", (datetime.now(tz) - timedelta(days=4)).date().isoformat())).replace(tzinfo=tz)
        until = datetime.fromisoformat(arg("--until", datetime.now(tz).isoformat(timespec="minutes")))
        until = until if until.tzinfo else until.replace(tzinfo=tz)
        print(json.dumps(backfill.run(g, start, until), indent=1))
        return

    if cmd == "showcase":                       # the rest of today on the dial (ledger only)
        from . import showcase
        tz = config.tz(cfg)
        now = datetime.now(tz)
        frm = argv[argv.index("--from") + 1] if "--from" in argv else now.strftime("%H:%M:%S")
        h, m, *s = (int(x) for x in frm.split(":"))
        start = now.replace(hour=h, minute=m, second=s[0] if s else 0, microsecond=0)
        print(json.dumps(showcase.run(g, start), indent=1))
        return

    if cmd == "owa-signin":                     # one-time: sign in to Outlook in the invisible reader's own profile
        from .owaheadless import HeadlessOutlook
        print("A browser window opens on Outlook (a separate profile, only for Guardian's background reads).\n"
              "Sign in, tick 'Stay signed in', wait until your inbox shows, then close that window.")
        HeadlessOutlook().open_signin().wait()
        from .store import Store
        st = Store(DATA / "guardian.db")
        st.put("owa_paused", None)                # reads resume (they paused when Microsoft wanted a sign-in)
        st.put("owa_slot", None)                  # and read in the next cycle, not the next half hour
        print("Closed. Guardian reads Outlook in the background within the next 2 minutes.")
        return
    if cmd == "owa-test":                       # one headless read now, printing only counts (no triage, no pings)
        from .owaheadless import HeadlessOutlook
        r = HeadlessOutlook().mail()
        rows = json.loads(r.body).get("rows", []) if r.ok else []
        print(json.dumps({"ok": r.ok, "signed_in": r.signed_in, "error": r.error, "rows": len(rows),
                          "boxes": sorted({x.get("box") for x in rows})}))
        return
    if cmd == "status":
        from . import state
        for c in state.build(g, g.now_fn())["connections"]:
            print(f"{'▲' if c['status'] == 'ok' else '·'} {c['name']:<20} {c['status']:<11} {c['detail']}")
        return

    _setup_log()
    if cmd == "once":
        from . import state
        g.cycle()
        s = state.build(g, g.now_fn())
        (DATA / "state.json").write_text(json.dumps(s, indent=1, default=str), encoding="utf-8")
        if "--json" in argv:
            print(json.dumps({"agent": "outlook-tasks-guardian", "kpis": s["kpis"], "errors": g.errors}))
        else:
            k = s["kpis"]
            print(f"{k['open']} open · {k['due_today']} due today · {k['important_mail']} important mail · {k['blocks']} blocks")
        return

    if cmd == "run":
        from . import server, state
        from .outbox import Sender
        sender = Sender(g).start()                  # pings leave from this thread; a request never waits for ntfy
        srv = server.serve(g, cfg["server"]["host"], cfg["server"]["port"], g.store.get("api_key"))
        logging.getLogger("guardian").info("dashboard on %s:%s", cfg["server"]["host"], cfg["server"]["port"])
        import signal

        def _stop(*_):
            raise SystemExit(0)
        for name in ("SIGTERM", "SIGBREAK"):        # a stop from Task Scheduler / the console: drain the outbox first
            if hasattr(signal, name):
                try:
                    signal.signal(getattr(signal, name), _stop)
                except ValueError:
                    pass
        try:
            while True:
                t0 = time.time()
                g.cycle()
                try:
                    (DATA / "state.json").write_text(json.dumps(state.build(g, g.now_fn()), default=str), encoding="utf-8")
                except Exception:
                    logging.getLogger("guardian").warning("state.json", exc_info=True)
                time.sleep(max(15, cfg["general"]["poll_seconds"] - (time.time() - t0)))
        finally:
            sender.stop()                           # whatever is not sent stays in the outbox for the next start
    print(__doc__)


if __name__ == "__main__":
    main()
