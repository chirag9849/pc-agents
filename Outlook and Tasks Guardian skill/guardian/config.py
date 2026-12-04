"""Settings: defaults here, overridden by config.toml in the skill folder."""
from __future__ import annotations

import copy
import tomllib
from datetime import time
from zoneinfo import ZoneInfo

from . import ROOT

DEFAULTS: dict = {
    "general": {
        "timezone": "Asia/Kolkata",
        "poll_seconds": 120,            # how often Outlook + Google Tasks are checked
        "about_me": "",                 # one or two lines Claude uses to judge importance
    },
    "hours": {
        "day_start": "09:00",           # earliest a block may start
        "day_end": "22:30",             # latest a block may end
        "breaks": ["13:00-14:00", "20:00-20:45"],
        "horizon_days": 3,              # plan today + the next N-1 days
        "min_block": 20, "max_block": 90, "buffer": 10, "snap": 15,
        "stale_days": 7,
        "backlog_per_day": 2,           # undated / far-off tasks booked per day, best first                # overdue longer than this: not auto-booked, listed to clean up
    },
    "calendar": {
        # design note (a design rule, "Urgent + when I tap"): auto-book ONLY P1 tasks due within
        # urgent_hours, tasks he tapped "Book time" on (book), and other agents' /api/agent/block
        # requests. Undated / far tasks are never drip-booked; "nobook" tasks never (agent ones excepted).
        # "all" = the old behaviour (every open task, backlog drip-fed backlog_per_day a day).
        "mode": "urgent+tap",
        "urgent_hours": 48,
        # design note ("Just book times for me in the evening, post like 6 p.m. for these stuff, and do it
        # once a day max... outside of the classes"): every block starts at or after `earliest` and ends by
        # `latest`, never over his classes / events; a booked block stays put; a task gets at most
        # max_per_task_per_day bookings a day (a missed block: one new block on a later evening). Only a tapped
        # (or agent) task due today before `earliest` gets the earliest free slot before its due time.
        "earliest": "18:00",
        "latest": "23:00",
        "max_per_task_per_day": 1,
        # His Outlook calendar (classes) read through his Brave (Portal Bridge op "calendar", extension 1.4.0),
        # at these times (IST) when the bridge is online; written to _shared/calendar/outlook.json and used as
        # busy time. [] = off.
        "outlook_read": ["07:30", "13:30"],
        "outlook_days": 14,
    },
    "outlook": {
        # Public client of Microsoft Graph Command Line Tools (what Connect-MgGraph uses).
        # Replace with your own Entra app registration's client id if your tenant wants that.
        "client_id": "14d82eec-204b-4c2f-b7e8-296a70dab67e",  # gitleaks:allow (Microsoft's public Graph CLI client id, not a secret)
        "authority": "https://login.microsoftonline.com/organizations",
        "scopes": ["Mail.Read", "Mail.Send", "Calendars.ReadWrite", "User.Read"],
        "first_sync_hours": 24,         # look back this far on the very first run
        "skip_other_inbox": False,      # True = "Other" (not Focused) mail gets no Claude call (off: design note, important mail lands in Other)
        "watch_flagged": True,          # flagged emails become tasks (Graph only)
        # design note: until IT approves Graph, read the inbox list through his Brave (Portal
        # Bridge op "mail", guardian/owamail.py) once per 30-min slot 08:00-23:30. "Other" mail is
        # read too (placement mail lands there): browser rows always count as focused.
        "browser_read": True,
        "browser_first_sync_hours": 18, # first browser read: only mail from the last 18 h is new
        "browser_max_triage": 40,       # Claude calls per read at most (the rest: keyword fallback)
        "browser_promo_filter_over": 10,  # more new rows than this: promos set aside by keyword first
        "browser_slot_start": "08:00",
        "block_category": "Guardian",
        "block_prefix": "▲ ",
        "block_show_as": "busy",        # busy | tentative | free
    },
    "google": {
        "client_secret_file": "data/google_client_secret.json",
        "lists": [],                    # empty = every list
        "mirror_mail_tasks": True,      # tasks made from Outlook mail also go to Google Tasks
        "mirror_list": "",              # empty = your default list (old setting; agent tasks use agent_list)
        # design note: tasks the agents make for him (from emails, other agents' requests) go to their own list,
        # never his own one; created on first use
        "agent_list": "From my agents",
    },
    "claude": {
        "model": "claude-opus-5-5",     # set "claude-haiku-5-5" to match Jarvis's cheaper tier
        "effort": "low",
        "max_body_chars": 6000,
        "lean_prompt": "shadow",        # "shadow" = measure a short task list for free, send the full list; "on" = send the short list; "off" = nothing (guardian/lean.py)
        "lean_tasks": 8,                # lean_prompt: at most this many open tasks per mail
    },
    "notify": {
        "popup": True,                  # Sui island pop-up on the PC
        "ntfy_server": "https://ntfy.sh",
        "ntfy_topic": "",               # set by `python -m guardian connect ntfy`
        "phone_actions_base": "",       # e.g. http://192.168.1.20:8781 (same Wi-Fi only)
        "email_digest": True,
        "digest_to": "",                # empty = your own Outlook address
        "morning_digest": "08:00",
        "evening_digest": "21:30",
        "lead_minutes": 5,              # nudge this long before a block starts
        # design note: no automatic reminders. Ping only for a task he asked to be reminded
        # about (added with a time or a day); no "Up next" block nudges; digests are not pushed.
        "nudge_blocks": False,
        "remind_only_requested": True,
        "requested_day_time": "09:00",  # a reminder asked for a day (no time) goes out then
        "digest_push": False,
        "quiet": ["23:30-07:30"],       # no pop-ups or pushes in these windows
    },
    # The owner's college mail setup. Blank by default; fill in config.toml (see config.example.toml).
    "college": {
        "name": "your college",         # shown in the triage prompt
        "programme": "",                # e.g. "MBA, class of 2027"
        "domain": "college.example",    # staff and student mail domain, never dropped by the promo filter
        "placement_office": "placements@college.example",   # the placement office mailbox
        "lms_sender": "lms@college.example",                # course LMS notice sender
        "timetable_sender_prefix": "timetable",             # timetable mails come from <prefix>...@<domain>
    },
    "server": {"host": "127.0.0.1", "port": 8781},   # sub-agent NN -> port 87NN (01 -> 8781)
}


def _merge(base: dict, over: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in (over or {}).items():
        out[k] = _merge(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
    return out


def load(path=None) -> dict:
    p = path or (ROOT / "config.toml")
    over = tomllib.loads(p.read_text(encoding="utf-8-sig")) if p.exists() else {}
    return _merge(DEFAULTS, over)


def tz(cfg: dict) -> ZoneInfo:
    return ZoneInfo(cfg["general"]["timezone"])


def hhmm(s: str) -> time:
    h, m = s.split(":")
    return time(int(h), int(m))


def ranges(items: list[str]) -> list[tuple[time, time]]:
    out = []
    for r in items:
        a, b = r.split("-")
        out.append((hhmm(a.strip()), hhmm(b.strip())))
    return out


def college() -> dict:
    return load()["college"]
