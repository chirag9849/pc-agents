"""The owner's notes, mutes and snoozes for any item, from the website (a design rule, _shared/OWNER_ACTIONS.md §3).

One JSON file (notes.json next to this module), written atomically under a lock, shared by every agent and the
publisher. Refs are the item ids from OWNER_ACTIONS.md §1 (task:<id>, role:<job_id>, stock:<TICKER>, a ping's ref...).

    import notes
    notes.note("role:abc", "Interview is on 28 Nov", "placement")
    notes.mute("role-deadline:abc", "placement")          # a ref, or a prefix ending in ":" or "*"
    if notes.muted(ref) or notes.snoozed(ref, now): ...    # check before sending a ping
"""
from __future__ import annotations

import json
import os
import threading
import time
from datetime import datetime
from pathlib import Path

FILE = Path(__file__).resolve().parent / "notes.json"
_lock = threading.Lock()
MAX_TEXT = 1000


def _load() -> dict:
    try:
        d = json.loads(FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        d = {}
    for k in ("notes", "mutes", "snoozes"):
        d.setdefault(k, {})
    return d


def _save(d: dict):
    tmp = FILE.with_suffix(f".{os.getpid()}.tmp")
    tmp.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    for _ in range(5):                                   # another process may hold the file a moment (Windows)
        try:
            tmp.replace(FILE)
            return
        except PermissionError:
            time.sleep(0.1)
    tmp.replace(FILE)


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


# ---- notes ----
def note(ref: str, text: str, agent: str = "") -> None:
    """Add or replace the owner's note for ref; empty text deletes it."""
    text = (text or "").strip()[:MAX_TEXT]
    with _lock:
        d = _load()
        if text:
            d["notes"][ref] = {"text": text, "agent": agent, "at": _now()}
        else:
            d["notes"].pop(ref, None)
        _save(d)


def get(ref: str) -> str:
    return (_load()["notes"].get(ref) or {}).get("text", "")


def for_agent(agent: str) -> dict:
    """{ref: {text, at}} for one agent (notes saved without an agent count for everyone)."""
    return {r: {"text": n["text"], "at": n.get("at")} for r, n in _load()["notes"].items()
            if not n.get("agent") or n.get("agent") == agent}


def all_notes() -> dict:
    return {r: n["text"] for r, n in _load()["notes"].items()}


# ---- mutes ("stop pinging me about this") ----
def mute(ref_or_prefix: str, agent: str = "") -> None:
    with _lock:
        d = _load()
        d["mutes"][ref_or_prefix] = {"agent": agent, "at": _now()}
        _save(d)


def unmute(ref_or_prefix: str) -> None:
    with _lock:
        d = _load()
        d["mutes"].pop(ref_or_prefix, None)
        _save(d)


def muted(ref: str) -> bool:
    if not ref:
        return False
    for m in _load()["mutes"]:
        if m == ref or (m.endswith((":", "*")) and ref.startswith(m.rstrip("*"))):
            return True
    return False


# ---- snoozes ----
def snooze(ref: str, until_iso: str, agent: str = "") -> None:
    with _lock:
        d = _load()
        d["snoozes"][ref] = {"until": until_iso, "agent": agent, "at": _now()}
        _save(d)


def snoozed(ref: str, now: datetime) -> str | None:
    """The until-time if ref is snoozed past now, else None (expired snoozes are ignored)."""
    s = _load()["snoozes"].get(ref)
    if not s:
        return None
    try:
        until = datetime.fromisoformat(s["until"])
    except (KeyError, ValueError):
        return None
    if until.tzinfo is None and now.tzinfo is not None:
        until = until.replace(tzinfo=now.tzinfo)
    return s["until"] if until > now else None
