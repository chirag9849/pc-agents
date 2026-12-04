"""Google Calendar (your Google account, primary calendar), the Guardian's calendar
until Outlook is approved by college IT (owner's decision 2026-11-19). Same interface as
the calendar half of outlook.Outlook: connected / busy / create_block / update_block /
delete_block. Uses the Google sign-in in gtasks.py (scope calendar.events added there).
Guardian blocks carry extendedProperties.private.guardian = "1" and the block prefix."""
from __future__ import annotations

import logging
from datetime import datetime
from zoneinfo import ZoneInfo

import requests

log = logging.getLogger("guardian.gcal")
API = "https://www.googleapis.com/calendar/v3"
SCOPE = "https://www.googleapis.com/auth/calendar.events"


class GCal:
    def __init__(self, cfg: dict, tz, gtasks):
        self.cfg, self.tz, self.g = cfg, tz, gtasks
        self.cal_id = cfg.get("google", {}).get("calendar_id", "primary")
        self.s = requests.Session()

    def connected(self) -> bool:
        try:
            return self.g.connected() and SCOPE in (self.g.scopes() or "")
        except Exception:
            return False

    def _req(self, method, path, **kw):
        tok = self.g.token()
        if not tok:
            raise RuntimeError("Google isn't connected: run  python -m guardian connect google")
        r = self.s.request(method, API + path, headers={"Authorization": f"Bearer {tok}"}, timeout=20, **kw)
        if r.status_code == 404 and method == "DELETE":
            return {}
        if r.status_code == 410 and method == "DELETE":       # already deleted
            return {}
        if r.status_code >= 400:
            raise RuntimeError(f"Calendar {method} {path}: {r.status_code} {r.text[:300]}")
        return r.json() if r.content else {}

    @staticmethod
    def _when(d: dict, tz) -> tuple[datetime, bool]:
        if "dateTime" in d:
            return datetime.fromisoformat(d["dateTime"].replace("Z", "+00:00")).astimezone(tz), False
        return datetime.fromisoformat(d["date"]).replace(tzinfo=tz), True

    def busy(self, start: datetime, end: datetime) -> list[dict]:
        out, page = [], None
        while True:
            p = {"timeMin": start.isoformat(), "timeMax": end.isoformat(), "singleEvents": "true",
                 "orderBy": "startTime", "maxResults": 250}
            if page:
                p["pageToken"] = page
            j = self._req("GET", f"/calendars/{self.cal_id}/events", params=p)
            for e in j.get("items", []):
                if e.get("status") == "cancelled":
                    continue
                s, all_day = self._when(e["start"], self.tz)
                en, _ = self._when(e["end"], self.tz)
                priv = (e.get("extendedProperties") or {}).get("private") or {}
                out.append({"id": e["id"], "title": e.get("summary") or "(busy)", "start": s, "end": en,
                            "show_as": "free" if e.get("transparency") == "transparent" else "busy",
                            "all_day": all_day, "guardian": priv.get("guardian") == "1",
                            "link": e.get("htmlLink", "")})
            page = j.get("nextPageToken")
            if not page:
                return out

    def _event(self, title, start, end, body, link=""):
        ev = {"summary": self.cfg["outlook"]["block_prefix"] + title,
              "description": body + (f"\n\nOpen: {link}" if link and link not in body else ""),
              "start": {"dateTime": start.isoformat(), "timeZone": "Asia/Kolkata"},
              "end": {"dateTime": end.isoformat(), "timeZone": "Asia/Kolkata"},
              "colorId": "9",                         # Blueberry: the Sui blue
              "transparency": "transparent" if self.cfg["outlook"]["block_show_as"] == "free" else "opaque",
              "reminders": {"useDefault": False, "overrides": []},   # the Guardian nudges itself
              "extendedProperties": {"private": {"guardian": "1"}}}
        if link:
            ev["source"] = {"title": "Open in Guardian", "url": link}
        return ev

    def create_block(self, title, start, end, body="", link="") -> str:
        return self._req("POST", f"/calendars/{self.cal_id}/events", json=self._event(title, start, end, body, link))["id"]

    def update_block(self, eid, title, start, end, body="", link=""):
        self._req("PATCH", f"/calendars/{self.cal_id}/events/{eid}", json=self._event(title, start, end, body, link))

    def delete_block(self, eid):
        self._req("DELETE", f"/calendars/{self.cal_id}/events/{eid}")
