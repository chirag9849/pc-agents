"""The three ways the Guardian reaches you: the Sui pop-up on the PC (a separate pythonw
process, guardian/popup.py), an ntfy push to the phone, and the email digest."""
from __future__ import annotations

import base64
import hashlib
import hmac
import html
import json
import logging
import secrets
import subprocess
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

import requests

from . import ROOT, SHARED
from .config import ranges

log = logging.getLogger("guardian.notify")

NTFY_TIMEOUT = (3, 5)         # connect, read: a push is sent from the delivery thread, never from a request
NTFY_TRIES = 2                # one retry
NTFY_RETRY_PAUSE_S = 1.0
_tl = threading.local()


def last_ntfy_error() -> str:
    """Why the last ntfy() on this thread did not go: "" = it went, "not configured", else the reason."""
    return getattr(_tl, "error", "")

# Phone buttons that act. A tap goes to the public site (never to the PC):
# POST <ACT_BASE>/api/act?t=<token>. The Worker checks the token and queues it; the PC publisher
# pulls the queue and applies it here (Done / Snooze through /api/task/<id>/...) and writes the
# ack line. token = b64url(JSON payload) "." b64url(HMAC-SHA256(PUSH_TOKEN, first part)).
# payload: agent, ref, action, task_id (optional), exp (unix s, 24 h), nonce, ti (title), u (open link).
ACT_BASE = "https://your-site.example"        # a design rule: the address that opens on campus Wi-Fi
ACT_TTL = 24 * 3600
SITE_PAGES = ("guardian", "academic", "equity")   # Placement is off the site: its taps open the homepage
_secret: dict | None = None


def _act_key() -> str:
    """The Worker's PUSH_TOKEN, read from _shared/cloud/secret.json (never logged or printed)."""
    global _secret
    if _secret is None:
        try:
            _secret = json.loads((SHARED / "cloud" / "secret.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            _secret = {}
    return str(_secret.get("token") or "")


def _b64u(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def act_token(agent: str, ref: str, action: str, task_id=None, title: str = "", link: str = "",
              key: str | None = None, ttl: int = ACT_TTL) -> str:
    key = key if key is not None else _act_key()
    if not key:
        return ""
    p = {"agent": agent, "ref": ref, "action": action, "exp": int(time.time()) + ttl,
         "nonce": secrets.token_urlsafe(9)}
    if task_id is not None:
        p["task_id"] = str(task_id)
    if title:
        p["ti"] = title[:60]
    if link:
        p["u"] = link
    body = _b64u(json.dumps(p, separators=(",", ":"), ensure_ascii=False).encode())
    return body + "." + _b64u(hmac.new(key.encode(), body.encode(), hashlib.sha256).digest())


def act_url(agent, ref, action, **kw) -> str:
    t = act_token(agent, ref, action, **kw)
    return f"{ACT_BASE}/api/act?t={t}" if t else ""


def phone_buttons(n: dict) -> tuple[list[dict], str]:
    """(ntfy actions, click url). Task pings: Done, Snooze 1 h, Open. Equity: Read, Open.
    Everything else (Placement, Academic, mail): Seen, Open. Open goes through the Worker so the
    tap is logged as "opened", then redirects. Buttons only mark things here."""
    agent, link = n.get("agent") or "guardian", n.get("link") or ""
    ref = n.get("ref") or (f"task:{n['task_id']}" if n.get("task_id") else "")
    target = link if link.startswith("https://") else \
        f"{ACT_BASE}/{agent}/" if agent in SITE_PAGES else f"{ACT_BASE}/"
    if not ref or not _act_key():
        return ([{"action": "view", "label": "Open", "url": link}] if link else []), link
    # mail: the token's title can end up in a public ack line, so only the headline
    title = (n.get("public_title") if n.get("private") else None) or n.get("title") or ""
    tid = n.get("task_id")

    def tap(label, action, **kw):
        return {"action": "http", "label": label, "method": "POST", "clear": True,
                "url": act_url(agent, ref, action, title=title, **kw)}

    opener = act_url(agent, ref, "open", title=title, link=target)
    if n.get("ask") == "decode":                       # a design rule: run the JD decoder only on Decode
        acts = [tap("Decode", "decode"), tap("Skip", "skip")]
    elif tid is not None:
        acts = [tap("Done", "done", task_id=tid), tap("Snooze 1 h", "snooze", task_id=tid)]
    else:
        acts = [tap("Read" if agent == "equity" else "Seen", "read")]
    acts.append({"action": "view", "label": "Open", "url": opener, "clear": True})
    return acts[:3], opener


def quiet(now: datetime, cfg: dict) -> bool:
    t = now.time()
    for a, b in ranges(cfg["notify"]["quiet"]):
        if (a <= t < b) if a < b else (t >= a or t < b):
            return True
    return False


def popup(n: dict, cfg: dict) -> bool:
    """n: {tag, title, body, actions:[label], task_id}. Never blocks the service."""
    if not cfg["notify"]["popup"]:
        return False
    exe = Path(sys.executable)
    pyw = exe.with_name("pythonw.exe") if exe.with_name("pythonw.exe").exists() else exe
    payload = dict(n, api=f"http://127.0.0.1:{cfg['server']['port']}")
    try:
        subprocess.Popen([str(pyw), "-m", "guardian.popup", json.dumps(payload)], cwd=str(ROOT),
                         creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return True
    except OSError:
        log.warning("popup failed", exc_info=True)
        return False


def ntfy(n: dict, cfg: dict, sleep=time.sleep) -> bool:
    c = cfg["notify"]
    _tl.error = ""
    if not c["ntfy_topic"]:
        _tl.error = "not configured"
        return False
    try:
        actions, click = phone_buttons(n)      # via the public Worker; the PC is never opened up
    except Exception:
        log.warning("phone buttons failed", exc_info=True)
        actions, click = ([{"action": "view", "label": "Open", "url": n["link"]}] if n.get("link") else []), n.get("link") or ""
    body = {"topic": c["ntfy_topic"], "title": f"{n['tag']} · {n['title']}"[:250], "message": n.get("body", ""),
            "tags": ["small_blue_diamond"], "priority": 4 if n.get("urgent") else 3, "actions": actions[:3]}
    if click:
        body["click"] = click
    data = json.dumps(body).encode()
    for attempt in range(NTFY_TRIES):
        try:
            r = requests.post(c["ntfy_server"].rstrip("/") + "/", data=data, timeout=NTFY_TIMEOUT)
            if r.status_code < 300:
                _tl.error = ""
                return True
            _tl.error = f"ntfy answered HTTP {r.status_code}"
            if r.status_code < 500 and r.status_code != 429:
                break                                  # a refusal will not change on a retry
        except requests.RequestException as e:
            _tl.error = f"{type(e).__name__}"
            log.warning("ntfy failed (try %d)", attempt + 1, exc_info=True)
            if isinstance(e, requests.ReadTimeout):
                break                                  # it may have arrived: a retry could buzz twice
        if attempt + 1 < NTFY_TRIES:
            sleep(NTFY_RETRY_PAUSE_S)
    return False


# ---- the email digest (email-safe tables, Sui colours inline) ----

def _e(s) -> str:
    return html.escape(str(s or ""))


def digest_html(kind: str, s: dict) -> str:
    """kind: morning | evening. s: the dashboard state (guardian.state.build)."""
    blue, black, panel, line, dim, white = "#1e6cff", "#040509", "#06080e", "#283450", "#96a0b6", "#eef2fa"
    mono = "Consolas,'Courier New',monospace"
    sans = "'Segoe UI Light','Segoe UI',Arial,sans-serif"

    def tag(t):
        return (f"<span style=\"background:#f0f3fa;color:#080a10;font:11px {mono};letter-spacing:.04em;"
                f"padding:3px 7px;text-transform:uppercase\"><span style=\"color:{blue}\">&#9650;</span> {_e(t)}</span>")

    steps = "".join(f"<td style=\"background:{c};height:6px;width:14%\"></td>"
                    for c in ("#040509", "#060f2d", "#081646", "#133e9c", "#1e6cff", "#86aef8", "#eef2fa"))
    k = s["kpis"]
    rows = []
    blocks = [e for e in s["day"]["events"] if e["kind"] == "block"]
    meets = [e for e in s["day"]["events"] if e["kind"] == "meeting"]
    if kind == "morning":
        head, lead = "Morning plan", f"{k['open']} open tasks · {k['due_today']} due today · {len(meets)} meetings"
        items = sorted(blocks + meets, key=lambda e: e["start"])
        for e in items:
            rows.append((f"{e['start'][11:16]}–{e['end'][11:16]}", e["title"],
                         "Guardian block" if e["kind"] == "block" else "Outlook"))
    else:
        done = [t for t in s["tasks"] if t["status"] == "done" and (t.get("done_at") or "")[:10] == s["day"]["date"]]
        left = [t for t in s["tasks"] if t["status"] in ("open", "overdue")]
        head, lead = "Evening wrap", f"{len(done)} done today · {len(left)} still open"
        rows += [("Done", t["title"], "") for t in done]
        rows += [(t["priority"], t["title"], t["slot"]["label"] if t.get("slot") else "No slot yet") for t in left[:12]]
    mail = [m for m in s["mail"] if m["important"]][:5]
    trs = "".join(
        f"<tr><td style=\"padding:9px 0;border-bottom:1px solid #161d2e;font:12px {mono};color:{dim};width:96px;vertical-align:top\">{_e(a)}</td>"
        f"<td style=\"padding:9px 0;border-bottom:1px solid #161d2e;font:15px {sans};color:{white}\">{_e(b)}"
        f"<div style=\"font:11px {mono};color:#8fb4ff;text-transform:uppercase;margin-top:3px\">{_e(c)}</div></td></tr>" for a, b, c in rows)
    mtrs = "".join(
        f"<tr><td style=\"padding:8px 0;border-bottom:1px solid #161d2e;font:14px {sans};color:{white}\">"
        f"<span style=\"font:12px {mono};color:{dim}\">{_e(m['from'])}</span><br>{_e(m['subject'])}"
        f"<div style=\"font:12.5px {sans};color:{dim};border-left:2px solid {blue};padding-left:8px;margin-top:4px\">{_e(m['reason'])}</div></td></tr>"
        for m in mail)
    return f"""<!doctype html><html><body style="margin:0;background:{black}">
<table width="100%" cellpadding="0" cellspacing="0" style="background:{black}"><tr><td align="center" style="padding:24px 12px">
<table width="600" cellpadding="0" cellspacing="0" style="max-width:600px;width:100%;background:{panel};border:1px solid {line}">
<tr><td><table width="100%" cellpadding="0" cellspacing="0"><tr>{steps}</tr></table></td></tr>
<tr><td style="padding:22px 24px 8px">
<div style="font:11px {mono};color:{dim};letter-spacing:.06em;text-transform:uppercase">Sub-agent 01 · Outlook &amp; Tasks Guardian</div>
<div style="font:300 28px {sans};color:{white};margin:8px 0 10px">{head}</div>{tag(s['day']['label'])}
<div style="font:14px {sans};color:{dim};margin-top:12px">{_e(lead)}</div></td></tr>
<tr><td style="padding:8px 24px 6px"><table width="100%" cellpadding="0" cellspacing="0">{trs}</table></td></tr>
{f'<tr><td style="padding:16px 24px 4px;font:11px {mono};color:{dim};text-transform:uppercase;letter-spacing:.06em">Mail that needs you</td></tr><tr><td style="padding:0 24px 8px"><table width="100%">{mtrs}</table></td></tr>' if mtrs else ''}
<tr><td style="padding:16px 24px 22px;font:12px {mono};color:{dim}">Dashboard: http://127.0.0.1:8781/ · times IST</td></tr>
</table></td></tr></table></body></html>"""
