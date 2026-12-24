"""Google Tasks (your Google account) through the Tasks REST API.
Sign-in: OAuth for installed apps with PKCE on a loopback port; needs a Desktop OAuth
client from Google Cloud saved as data/google_client_secret.json. Tokens: data/google_token.json."""
from __future__ import annotations

import base64
import hashlib
import http.server
import json
import logging
import os
import re
import secrets
import threading
import time
import urllib.parse
import webbrowser
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import requests

from . import DATA, ROOT

API = "https://tasks.googleapis.com/tasks/v1"
SCOPE = "https://www.googleapis.com/auth/tasks https://www.googleapis.com/auth/calendar.events"
TOKEN = DATA / "google_token.json"
UTC = ZoneInfo("UTC")


# 2026-11-24: two threads (the cycle and a website tap) refreshed the token at the same moment and left a stray "}" in
# google_token.json; every Google call then failed silently for a day (the owner's Done never reached Google Tasks).
# Now: one lock around read-refresh-write, an atomic write (tmp + replace), and a damaged file is repaired on read.
_TOKEN_LOCK = threading.RLock()
log = logging.getLogger("guardian.gtasks")


def write_token(t: dict) -> None:
    with _TOKEN_LOCK:
        tmp = TOKEN.with_suffix(".tmp")
        tmp.write_text(json.dumps(t), encoding="utf-8")
        os.replace(tmp, TOKEN)


def read_token() -> dict | None:
    """The saved sign-in; a file with junk after the JSON (an old torn write) is repaired, never treated as signed out."""
    with _TOKEN_LOCK:
        if not TOKEN.exists():
            return None
        s = TOKEN.read_text(encoding="utf-8")
        try:
            return json.loads(s)
        except json.JSONDecodeError:
            try:
                obj, _end = json.JSONDecoder().raw_decode(s.strip())
            except json.JSONDecodeError:
                log.error("google_token.json is unreadable: Google Tasks needs a new sign-in")
                return None
            if isinstance(obj, dict) and obj.get("refresh_token"):
                log.warning("google_token.json had junk after the JSON (a torn write); repaired")
                write_token(obj)
                return obj
            return None


def same_words(title, notes, title2, notes2) -> bool:
    return (title or "").strip() == (title2 or "").strip() and (notes or "").strip() == (notes2 or "").strip()


def refused(e: Exception) -> bool:
    """Google answered and said no for good (400 / 404 / 410): sending the same thing again can't work."""
    return bool(re.search(r": (400|404|410) ", str(e)))


class GTasks:
    def __init__(self, cfg: dict, tz):
        self.cfg, self.tz = cfg["google"], tz
        self.secret_path = ROOT / self.cfg["client_secret_file"]
        self.s = requests.Session()

    # ---- auth ----
    def _client(self) -> dict:
        if not self.secret_path.exists():
            raise RuntimeError(f"Put your Google OAuth client file at {self.secret_path}")
        j = json.loads(self.secret_path.read_text(encoding="utf-8"))
        return j.get("installed") or j.get("web") or j

    def _tok(self) -> dict | None:
        return read_token()

    def token(self) -> str | None:
        with _TOKEN_LOCK:                             # one refresh at a time (see write_token)
            t = self._tok()
            if not t:
                return None
            if t.get("expires_at", 0) - 60 > time.time():
                return t["access_token"]
            c = self._client()
            r = self.s.post("https://oauth2.googleapis.com/token", data={
                "client_id": c["client_id"], "client_secret": c.get("client_secret", ""),
                "refresh_token": t["refresh_token"], "grant_type": "refresh_token"}, timeout=20)
            if r.status_code != 200:
                return None
            n = r.json()
            t.update(access_token=n["access_token"], expires_at=time.time() + n.get("expires_in", 3600))
            write_token(t)
            return t["access_token"]

    def connected(self) -> bool:
        try:
            return self.token() is not None
        except RuntimeError:
            return False

    def scopes(self) -> str:
        """What the owner granted at sign-in (older tokens: Tasks only)."""
        t = self._tok() or {}
        return t.get("scope") or "https://www.googleapis.com/auth/tasks"

    def sign_in(self, say=print, login_hint: str = "") -> None:
        c = self._client()
        verifier = secrets.token_urlsafe(64)
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
        state, got = secrets.token_urlsafe(16), {}

        class H(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
                if q.get("state", [""])[0] == state:
                    got.update({k: v[0] for k, v in q.items()})
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.end_headers()
                self.wfile.write("<body style='background:#040509;color:#eef2fa;font:16px Segoe UI'>"
                                 "<p>▲ Google Tasks linked. You can close this tab.</p>".encode())

            def log_message(self, *a):
                pass

        srv = http.server.HTTPServer(("127.0.0.1", 0), H)
        redirect = f"http://127.0.0.1:{srv.server_port}"
        params = {"client_id": c["client_id"], "redirect_uri": redirect, "response_type": "code",
                  "scope": SCOPE, "access_type": "offline", "prompt": "consent", "state": state,
                  "code_challenge": challenge, "code_challenge_method": "S256"}
        if login_hint:
            params["login_hint"] = login_hint
        url = "https://accounts.google.com/o/oauth2/v2/auth?" + urllib.parse.urlencode(params)
        say(f"Opening Google sign-in. If no browser opens, visit:\n{url}")
        webbrowser.open(url)
        t = threading.Thread(target=lambda: [srv.handle_request() for _ in range(3) if not got], daemon=True)
        t.start()
        t.join(300)
        srv.server_close()
        if "code" not in got:
            raise RuntimeError(got.get("error", "No answer from Google within 5 minutes"))
        r = self.s.post("https://oauth2.googleapis.com/token", data={
            "client_id": c["client_id"], "client_secret": c.get("client_secret", ""), "code": got["code"],
            "code_verifier": verifier, "grant_type": "authorization_code", "redirect_uri": redirect}, timeout=20)
        r.raise_for_status()
        n = r.json()
        DATA.mkdir(exist_ok=True)
        write_token({"access_token": n["access_token"], "refresh_token": n["refresh_token"],
                     "expires_at": time.time() + n.get("expires_in", 3600), "scope": n.get("scope", "")})

    # ---- http ----
    def _req(self, method, path, **kw):
        tok = self.token()
        if not tok:
            raise RuntimeError("Google Tasks isn't connected: run  python -m guardian connect google")
        r = self.s.request(method, API + path, headers={"Authorization": f"Bearer {tok}"}, timeout=20, **kw)
        if r.status_code >= 400:
            raise RuntimeError(f"Tasks {method} {path}: {r.status_code} {r.text[:300]}")
        return r.json() if r.content else {}

    def lists(self) -> list[dict]:
        return self._req("GET", "/users/@me/lists", params={"maxResults": 100}).get("items", [])

    def tasks(self, updated_since: datetime | None = None) -> list[dict]:
        """Every task of the watched lists. `position` (Google's own sort key, a zero-padded string: the order the
        owner put them in) and `parent` (a subtask's parent task id) are kept since 2026-11-22 (owner: "the order
        in which I have put the things also matters"). self.list_order = the watched lists' ids in Google's order."""
        want = set(self.cfg["lists"] or [])
        out = []
        self.list_order = []
        self.list_titles = {}                         # id -> title of the watched lists (the page's "which list")
        for L in self.lists():
            if want and L["title"] not in want and L["id"] not in want:
                continue
            self.list_order.append(L["id"])
            self.list_titles[L["id"]] = L["title"]
            page = None
            while True:
                p = {"maxResults": 100, "showCompleted": "true", "showHidden": "true"}
                if updated_since:
                    p["updatedMin"] = updated_since.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.000Z")
                if page:
                    p["pageToken"] = page
                j = self._req("GET", f"/lists/{L['id']}/tasks", params=p)
                for t in j.get("items", []):
                    if not re.search(r"\w", t.get("title", "")):   # blank or a separator line (-----)
                        continue
                    due = t.get("due")      # RFC 3339, date part only is meaningful
                    out.append({"id": t["id"], "list_id": L["id"], "list": L["title"], "title": t["title"].strip(),
                                "notes": t.get("notes", ""), "due": due[:10] if due else None,
                                "done": t.get("status") == "completed", "deleted": t.get("deleted", False),
                                "link": t.get("webViewLink", "https://tasks.google.com/"),
                                "position": t.get("position") or "", "parent": t.get("parent") or "",
                                "updated": t.get("updated") or ""})
                page = j.get("nextPageToken")
                if not page:
                    break
        return out

    def gone(self, list_id: str, task_id: str) -> bool:
        """Is this one task really deleted (or no longer in that list)? tasks() can't say: Google leaves deleted tasks
        out of a list unless showDeleted is asked for, so a missing task is looked up by its id (2026-12-22)."""
        try:
            return bool(self._req("GET", f"/lists/{list_id}/tasks/{task_id}").get("deleted"))
        except RuntimeError as e:
            if ": 404 " in str(e):
                return True
            raise

    def find_new(self, list_id: str | None, title: str, notes: str, since: datetime) -> list[str]:
        """Ids of the tasks in that list changed since then with exactly this title and notes: did an add whose answer
        was lost arrive after all? (Google has no way to send the same add twice safely.)"""
        out, page = [], None
        while True:
            p = {"maxResults": 100, "showCompleted": "true", "showHidden": "true",
                 "updatedMin": since.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.000Z")}
            if page:
                p["pageToken"] = page
            j = self._req("GET", f"/lists/{list_id or self.cfg['mirror_list'] or '@default'}/tasks", params=p)
            out += [t["id"] for t in j.get("items", []) if same_words(t.get("title"), t.get("notes"), title, notes)]
            page = j.get("nextPageToken")
            if not page:
                return out

    def move(self, list_id: str, task_id: str, previous: str | None = None, parent: str | None = None) -> dict:
        """Reorder one task inside its list (Google Tasks API tasks.move, design note). previous = the task it
        goes right after (same list, same parent); none = first. parent = keep it a subtask of that task.
        Returns the moved task: {"id", "position", "parent", ...}."""
        params = {}
        if previous:
            params["previous"] = previous
        if parent:
            params["parent"] = parent
        return self._req("POST", f"/lists/{list_id}/tasks/{task_id}/move", params=params)

    def agent_list_id(self) -> str:
        """The Google Tasks list for tasks the agents make (design note: "It shouldn't be on my original task
        list, in which I put my own tasks"). Found by name, created once if missing."""
        lid = getattr(self, "_agent_lid", None)
        if lid:
            return lid
        name = (self.cfg.get("agent_list") or "From my agents").strip()
        for L in self.lists():
            if L.get("title") == name:
                self._agent_lid = L["id"]
                return L["id"]
        j = self._req("POST", "/users/@me/lists", json={"title": name})
        self._agent_lid = j["id"]
        return j["id"]

    def move_to_list(self, src_list: str, task_id: str, dst_list: str, copy_fallback: bool = True) -> str:
        """Move one task to another list; returns its id there. Google's tasks.move with destinationTasklist keeps it
        whole; if Google refuses that, the task is copied (title, notes, due, done) and the original deleted.
        copy_fallback=False (the owner's own move from the page, 2026-12-13): never deletes anything; Google's refusal
        is raised instead."""
        try:
            j = self._req("POST", f"/lists/{src_list}/tasks/{task_id}/move", params={"destinationTasklist": dst_list})
            if j.get("id"):
                return j["id"]
        except RuntimeError as e:
            if not copy_fallback or ": 404 " in str(e):
                raise
        if not copy_fallback:
            raise RuntimeError("Google Tasks gave no id for the moved task")
        t = self._req("GET", f"/lists/{src_list}/tasks/{task_id}")
        body = {k: t[k] for k in ("title", "notes", "due", "status") if t.get(k)}
        n = self._req("POST", f"/lists/{dst_list}/tasks", json=body)
        self._req("DELETE", f"/lists/{src_list}/tasks/{task_id}")
        return n["id"]

    def set_due(self, list_id, task_id, due: str | None):
        """Change a task's due date in Google Tasks (design note: "Tomorrow" on the homepage). Google keeps the
        date only; None clears it."""
        self._req("PATCH", f"/lists/{list_id}/tasks/{task_id}", json={"due": f"{due[:10]}T00:00:00.000Z" if due else None})

    def complete(self, list_id, task_id):
        self._req("PATCH", f"/lists/{list_id}/tasks/{task_id}", json={"status": "completed"})

    def reopen(self, list_id, task_id):
        """Mark a finished task not done again (the page's "Not done", 2026-12-13): tasks.patch status needsAction;
        completed is cleared too, as Google's own app does."""
        self._req("PATCH", f"/lists/{list_id}/tasks/{task_id}", json={"status": "needsAction", "completed": None})

    def edit(self, list_id, task_id, **fields):
        """tasks.patch of the fields given: title, notes, due (date text or None to clear; Google keeps the date only)."""
        body = {}
        if "title" in fields:
            body["title"] = fields["title"]
        if "notes" in fields:
            body["notes"] = fields["notes"] or ""
        if "due" in fields:
            d = fields["due"]
            body["due"] = f"{d[:10]}T00:00:00.000Z" if d else None
        if body:
            self._req("PATCH", f"/lists/{list_id}/tasks/{task_id}", json=body)

    def add(self, title, notes="", due: str | None = None, list_id: str | None = None,
            parent: str | None = None) -> tuple[str, str]:
        """parent = a Google task id in the same list: the new task is made its subtask (tasks.insert parent)."""
        lid = list_id or self.cfg["mirror_list"] or "@default"
        body = {"title": title, "notes": notes}
        if due:
            body["due"] = f"{due[:10]}T00:00:00.000Z"
        j = self._req("POST", f"/lists/{lid}/tasks", json=body, params={"parent": parent} if parent else None)
        return lid, j["id"]
