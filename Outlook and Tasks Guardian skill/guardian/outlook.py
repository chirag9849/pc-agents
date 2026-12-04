"""Outlook (work Microsoft 365) through Microsoft Graph, delegated, signed in once with a
device code. The token cache lives in data/msal_cache.json (refresh tokens: keep private)."""
from __future__ import annotations

import json
import logging
import re
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import msal
import requests

from . import DATA

log = logging.getLogger("guardian.outlook")
GRAPH = "https://graph.microsoft.com/v1.0"
CACHE = DATA / "msal_cache.json"
UTC = ZoneInfo("UTC")


def _parse(dt: str, tz) -> datetime:
    """Graph returns '2026-11-19T09:30:00.0000000' (in the Prefer timezone) or ...Z."""
    dt = re.sub(r"(\.\d{6})\d+", r"\1", dt.replace("Z", "+00:00"))
    d = datetime.fromisoformat(dt)
    return d.astimezone(tz) if d.tzinfo else d.replace(tzinfo=tz)


class Outlook:
    def __init__(self, cfg: dict, tz):
        self.cfg, self.tz = cfg["outlook"], tz
        self.cache = msal.SerializableTokenCache()
        if CACHE.exists():
            self.cache.deserialize(CACHE.read_text(encoding="utf-8"))
        self.app = msal.PublicClientApplication(self.cfg["client_id"], authority=self.cfg["authority"],
                                                token_cache=self.cache)
        self.s = requests.Session()

    # ---- auth ----
    def _save(self):
        if self.cache.has_state_changed:
            DATA.mkdir(exist_ok=True)
            CACHE.write_text(self.cache.serialize(), encoding="utf-8")

    def token(self) -> str | None:
        accts = self.app.get_accounts()
        if not accts:
            return None
        r = self.app.acquire_token_silent(self.cfg["scopes"], account=accts[0])
        self._save()
        return r.get("access_token") if r else None

    def connected(self) -> bool:
        return self.token() is not None

    def sign_in(self, say=print) -> dict:
        flow = self.app.initiate_device_flow(scopes=self.cfg["scopes"])
        if "user_code" not in flow:
            raise RuntimeError(flow.get("error_description", "Couldn't start the sign-in"))
        say(flow["message"])
        r = self.app.acquire_token_by_device_flow(flow)
        self._save()
        if "access_token" not in r:
            err = r.get("error_description", "") or r.get("error", "")
            if "70016" in err or "authorization_pending" in err or "expired" in err.lower():
                raise SystemExit("Outlook sign-in didn't finish (the code expired, or your IT admin hasn't "
                                 "approved the app yet). Once approved, run:  python -m guardian connect outlook")
            if "65001" in err or "consent" in err.lower() or "admin" in err.lower():
                raise SystemExit("Your organisation needs an admin to approve this app first. "
                                 "After approval, run:  python -m guardian connect outlook")
            raise SystemExit(f"Outlook sign-in failed: {err[:200]}")
        return self.me()

    # ---- http ----
    def _req(self, method, path, **kw):
        tok = self.token()
        if not tok:
            raise RuntimeError("Outlook isn't connected: run  python -m guardian connect outlook")
        h = kw.pop("headers", {})
        h.update({"Authorization": f"Bearer {tok}",
                  "Prefer": 'outlook.timezone="India Standard Time", outlook.body-content-type="text"'})
        url = path if path.startswith("http") else GRAPH + path
        r = self.s.request(method, url, headers=h, timeout=30, **kw)
        if r.status_code >= 400:
            raise RuntimeError(f"Graph {method} {path}: {r.status_code} {r.text[:300]}")
        return r.json() if r.content else {}

    def _all(self, path, params=None, cap=200):
        out, url = [], path
        while url and len(out) < cap:
            j = self._req("GET", url, params=params)
            out += j.get("value", [])
            url, params = j.get("@odata.nextLink"), None
        return out

    # ---- reads ----
    def me(self) -> dict:
        j = self._req("GET", "/me", params={"$select": "displayName,mail,userPrincipalName"})
        return {"name": j.get("displayName"), "mail": j.get("mail") or j.get("userPrincipalName")}

    def new_mail(self, since: datetime) -> list[dict]:
        iso = since.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        rows = self._all("/me/mailFolders/inbox/messages", {
            "$filter": f"receivedDateTime ge {iso}", "$orderby": "receivedDateTime desc", "$top": "50",
            "$select": "id,subject,from,receivedDateTime,body,bodyPreview,importance,inferenceClassification,webLink,isRead"},
            cap=150)
        out = []
        for m in rows:
            frm = (m.get("from") or {}).get("emailAddress") or {}
            out.append({"id": m["id"], "received": _parse(m["receivedDateTime"], self.tz),
                        "sender": frm.get("name") or frm.get("address") or "?", "sender_addr": frm.get("address", ""),
                        "subject": m.get("subject") or "(no subject)",
                        "body": ((m.get("body") or {}).get("content") or m.get("bodyPreview") or "").strip(),
                        "importance": m.get("importance", "normal"),
                        "focused": m.get("inferenceClassification", "focused") == "focused",
                        "link": m.get("webLink", ""), "read": m.get("isRead", False)})
        return out

    def flagged(self) -> list[dict]:
        rows = self._all("/me/messages", {"$filter": "flag/flagStatus eq 'flagged'", "$top": "50",
                                         "$select": "id,subject,flag,webLink,receivedDateTime"}, cap=100)
        out = []
        for m in rows:
            due = (m.get("flag") or {}).get("dueDateTime")
            out.append({"id": m["id"], "subject": m.get("subject") or "(no subject)", "link": m.get("webLink", ""),
                        "due": _parse(due["dateTime"], ZoneInfo("UTC") if due.get("timeZone") == "UTC" else self.tz)
                        if due else None})
        return out

    def busy(self, start: datetime, end: datetime) -> list[dict]:
        rows = self._all("/me/calendarView", {
            "startDateTime": start.isoformat(), "endDateTime": end.isoformat(), "$top": "100",
            "$select": "id,subject,start,end,showAs,isAllDay,isCancelled,categories,webLink"}, cap=300)
        out = []
        for e in rows:
            if e.get("isCancelled"):
                continue
            out.append({"id": e["id"], "title": e.get("subject") or "(busy)",
                        "start": _parse(e["start"]["dateTime"], self.tz), "end": _parse(e["end"]["dateTime"], self.tz),
                        "show_as": e.get("showAs", "busy"), "all_day": e.get("isAllDay", False),
                        "guardian": self.cfg["block_category"] in (e.get("categories") or []),
                        "link": e.get("webLink", "")})
        return out

    # ---- writes ----
    def _event(self, title, start, end, body):
        tzname = "India Standard Time"
        return {"subject": self.cfg["block_prefix"] + title,
                "start": {"dateTime": start.strftime("%Y-%m-%dT%H:%M:%S"), "timeZone": tzname},
                "end": {"dateTime": end.strftime("%Y-%m-%dT%H:%M:%S"), "timeZone": tzname},
                "body": {"contentType": "text", "content": body},
                "categories": [self.cfg["block_category"]], "showAs": self.cfg["block_show_as"],
                "isReminderOn": False}

    def create_block(self, title, start, end, body="") -> str:
        return self._req("POST", "/me/events", json=self._event(title, start, end, body))["id"]

    def update_block(self, eid, title, start, end, body=""):
        self._req("PATCH", f"/me/events/{eid}", json=self._event(title, start, end, body))

    def delete_block(self, eid):
        try:
            self._req("DELETE", f"/me/events/{eid}")
        except RuntimeError as e:
            if "404" not in str(e):
                raise

    def send_mail(self, to: str, subject: str, html: str):
        self._req("POST", "/me/sendMail", json={"message": {
            "subject": subject, "body": {"contentType": "HTML", "content": html},
            "toRecipients": [{"emailAddress": {"address": to}}]}, "saveToSentItems": False})
