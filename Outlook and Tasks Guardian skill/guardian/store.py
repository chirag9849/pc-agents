"""The task register (SQLite): one row per task whatever its source, mail seen, activity,
notifications already sent. Dedup: same source id, or a near-identical open title."""
from __future__ import annotations

import difflib
import json
import re
import sqlite3
import threading
import uuid
from datetime import datetime
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS tasks(
  id TEXT PRIMARY KEY, source TEXT, source_id TEXT, list_id TEXT, title TEXT, notes TEXT,
  due TEXT, priority TEXT DEFAULT 'P2', est_min INTEGER, status TEXT DEFAULT 'open',
  why TEXT, link TEXT, fingerprint TEXT, mail_id TEXT, gtask_id TEXT,
  slot_start TEXT, slot_end TEXT, event_id TEXT, snoozed_until TEXT, missed INTEGER DEFAULT 0, risk TEXT,
  created TEXT, updated TEXT, done_at TEXT);
CREATE UNIQUE INDEX IF NOT EXISTS tasks_src ON tasks(source, source_id);
CREATE TABLE IF NOT EXISTS mail(
  id TEXT PRIMARY KEY, received TEXT, sender TEXT, subject TEXT, important INTEGER,
  label TEXT, priority TEXT, reason TEXT, deadline TEXT, task_id TEXT, link TEXT, how TEXT);
CREATE TABLE IF NOT EXISTS activity(t TEXT, kind TEXT, text TEXT);
CREATE TABLE IF NOT EXISTS sent(key TEXT PRIMARY KEY, t TEXT);
CREATE TABLE IF NOT EXISTS kv(k TEXT PRIMARY KEY, v TEXT);
CREATE TABLE IF NOT EXISTS outbox(id INTEGER PRIMARY KEY AUTOINCREMENT, key TEXT, job TEXT, t TEXT);
"""

BUSY_MS = 30000          # how long a second process (e.g. `connect google`) waits for the service's write


def open_db(path, timeout_s: float = BUSY_MS / 1000) -> sqlite3.Connection:
    """The one way every Guardian process opens guardian.db: a 30 s busy wait (the default 5 s lost to a burst of
    per-row commits, 2026-12-04: "database is locked" in `connect google`) and WAL, so a reader and the writer do
    not block each other. WAL is set once (it stays in the file); a read-only or odd path just keeps the old mode."""
    db = sqlite3.connect(path, timeout=timeout_s, check_same_thread=False)
    try:
        db.execute(f"PRAGMA busy_timeout={int(timeout_s * 1000)}")
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("PRAGMA synchronous=NORMAL")
    except sqlite3.Error:
        pass
    return db


def conv_of(mid: str) -> str:
    """The Outlook conversation id inside an OWA mail id ("owa:<conv>|<received minute>"), else ""."""
    mid = str(mid or "")
    return mid[4:].split("|", 1)[0] if mid.startswith("owa:") else ""


def fingerprint(title: str) -> str:
    words = re.sub(r"[^a-z0-9 ]+", " ", title.lower()).split()
    stop = {"the", "a", "an", "to", "for", "of", "on", "and", "re", "fw", "fwd", "please", "my", "your",
            "you", "can", "i", "me", "with", "by", "before", "in", "at", "is", "it", "this", "that"}
    return " ".join(w for w in words if w not in stop)


class Store:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.db = open_db(path)
        self.db.row_factory = sqlite3.Row
        # One connection shared by the service's threads (poll loop, HTTP handlers, hub calls).
        # Every statement, reads included, runs under this lock and fetches its rows inside it:
        # an unlocked read racing a write raised "IndexError: tuple index out of range" (20 Nov).
        self.lock = threading.RLock()
        with self.lock:
            self.db.executescript(SCHEMA)
            cols = {r[1] for r in self.db.execute("PRAGMA table_info(tasks)")}
            for col in ("risk", "agent", "event_cal"):     # added after the first release
                if col not in cols:
                    self.db.execute(f"ALTER TABLE tasks ADD COLUMN {col} TEXT")
            # 2026-11-22 (a design rule, owner actions from the website): book = the owner tapped "Book time"
            # (keeps booking it), nobook = never auto-book, hidden = dropped from lists, no pings
            for col in ("book", "nobook", "hidden"):
                if col not in cols:
                    self.db.execute(f"ALTER TABLE tasks ADD COLUMN {col} INTEGER DEFAULT 0")
            # 2026-11-22 (owner: "the order in which I have put the things also matters"): position = Google's
            # own sort key (or, for a task that isn't a Google task, the local tie-break written by a "move"),
            # parent = a Google subtask's parent, anchor = for a local task the task id it was moved after
            # ("^" = top); NULL = never moved (orders after the Google tasks by created). See guardian/order.py.
            for col in ("position", "parent", "anchor"):
                if col not in cols:
                    self.db.execute(f"ALTER TABLE tasks ADD COLUMN {col} TEXT")
            mcols = {r[1] for r in self.db.execute("PRAGMA table_info(mail)")}
            if "org" not in mcols:                         # 2026-11-21: public-safe sender organisation
                self.db.execute("ALTER TABLE mail ADD COLUMN org TEXT")
            for col in ("sender_addr", "feedback", "preview"):   # 2026-11-22: ignoresender / notimportant / mail text
                if col not in mcols:
                    self.db.execute(f"ALTER TABLE mail ADD COLUMN {col} TEXT")
            if "conv" not in mcols:                        # 2026-11-22: Outlook conversation id (pin / unpin)
                self.db.execute("ALTER TABLE mail ADD COLUMN conv TEXT")
                for r in self.db.execute("SELECT id FROM mail WHERE id LIKE 'owa:%'").fetchall():
                    self.db.execute("UPDATE mail SET conv=? WHERE id=?", (conv_of(r[0]), r[0]))
            self.db.commit()

    def _all(self, sql, args=()) -> list[dict]:
        with self.lock:
            return [dict(r) for r in self.db.execute(sql, args).fetchall()]

    def _one(self, sql, args=()):
        with self.lock:
            return self.db.execute(sql, args).fetchone()

    # ---- kv ----
    def get(self, k, default=None):
        r = self._one("SELECT v FROM kv WHERE k=?", (k,))
        return json.loads(r[0]) if r else default

    def put(self, k, v):
        with self.lock:
            self.db.execute("INSERT OR REPLACE INTO kv VALUES(?,?)", (k, json.dumps(v)))
            self.db.commit()

    # ---- tasks ----
    def tasks(self, where="1=1", args=()) -> list[dict]:
        return self._all(f"SELECT * FROM tasks WHERE {where}", args)

    def task(self, tid) -> dict | None:
        r = self._one("SELECT * FROM tasks WHERE id=?", (tid,))
        return dict(r) if r else None

    def find_duplicate(self, title: str, exclude_source: str | None = None) -> dict | None:
        fp = fingerprint(title)
        for t in self.tasks("status != 'done'"):
            if exclude_source and t["source"] == exclude_source:
                continue
            if t["fingerprint"] == fp or difflib.SequenceMatcher(None, t["fingerprint"], fp).ratio() > 0.86:
                return t
            a, b = set(t["fingerprint"].split()), set(fp.split())      # same words, other order
            inter = len(a & b)
            if inter >= 3 and inter / max(1, min(len(a), len(b))) >= 0.75:
                return t
        return None

    def upsert_task(self, now: datetime, source: str, source_id: str, **f) -> tuple[dict, bool]:
        """Insert or update by (source, source_id). Returns (row, created)."""
        with self.lock:
            r = self.db.execute("SELECT * FROM tasks WHERE source=? AND source_id=?",
                                (source, source_id)).fetchone()
            ts = now.isoformat(timespec="seconds")
            if "title" in f:
                f["fingerprint"] = fingerprint(f["title"])
            if r:
                if f:
                    sets = ", ".join(f"{k}=?" for k in f) + ", updated=?"
                    self.db.execute(f"UPDATE tasks SET {sets} WHERE id=?", (*f.values(), ts, r["id"]))
                    self.db.commit()
                return self.task(r["id"]), False
            tid = uuid.uuid4().hex[:10]
            cols = {"id": tid, "source": source, "source_id": source_id, "created": ts, "updated": ts, **f}
            self.db.execute(f"INSERT INTO tasks({','.join(cols)}) VALUES({','.join('?' * len(cols))})",
                            tuple(cols.values()))
            self.db.commit()
            return self.task(tid), True

    def update_task(self, tid, now: datetime, **f):
        with self.lock:
            sets = ", ".join(f"{k}=?" for k in f) + ", updated=?"
            self.db.execute(f"UPDATE tasks SET {sets} WHERE id=?",
                            (*f.values(), now.isoformat(timespec="seconds"), tid))
            self.db.commit()

    # ---- mail ----
    def seen_mail(self, mid) -> bool:
        return self._one("SELECT 1 FROM mail WHERE id=?", (mid,)) is not None

    def add_mail(self, **m):
        with self.lock:
            self.db.execute(f"INSERT OR REPLACE INTO mail({','.join(m)}) VALUES({','.join('?' * len(m))})",
                            tuple(m.values()))
            self.db.commit()

    def mail(self, limit=12) -> list[dict]:
        return self._all("SELECT * FROM mail ORDER BY important DESC, received DESC LIMIT ?", (limit,))

    def mail_row(self, key: str) -> dict | None:
        """A mail row by its table id or by the short ref engine._short gives it (mail:<12 hex>)."""
        r = self._one("SELECT * FROM mail WHERE id=?", (key,))
        if r:
            return dict(r)
        if re.fullmatch(r"[0-9a-f]{12}", key or ""):
            import hashlib
            for m in self._all("SELECT * FROM mail"):
                if hashlib.sha1(str(m["id"]).encode()).hexdigest()[:12] == key:
                    return m
        return None

    def mail_by_conv(self, conv: str) -> dict | None:
        """The newest mail row of one Outlook conversation (pins, 2026-11-22)."""
        if not conv:
            return None
        r = self._one("SELECT * FROM mail WHERE conv=? ORDER BY received DESC LIMIT 1", (conv,))
        return dict(r) if r else None

    def update_mail(self, mid, **f):
        with self.lock:
            self.db.execute(f"UPDATE mail SET {', '.join(f'{k}=?' for k in f)} WHERE id=?", (*f.values(), mid))
            self.db.commit()

    def mail_counts(self, since_iso: str) -> tuple[int, int]:
        r = self._one("SELECT COUNT(*), COALESCE(SUM(important),0) FROM mail WHERE received >= ?",
                      (since_iso,))
        return r[0], r[1]

    # ---- activity / sent ----
    def log(self, now: datetime, kind: str, text: str):
        with self.lock:
            self.db.execute("INSERT INTO activity VALUES(?,?,?)", (now.isoformat(timespec="seconds"), kind, text))
            self.db.commit()

    def activity(self, limit=40) -> list[dict]:
        return self._all("SELECT * FROM activity ORDER BY rowid DESC LIMIT ?", (limit,))

    def was_sent(self, key) -> bool:
        return self._one("SELECT 1 FROM sent WHERE key=?", (key,)) is not None

    def mark_sent(self, key, now: datetime):
        with self.lock:
            self.db.execute("INSERT OR IGNORE INTO sent VALUES(?,?)", (key, now.isoformat(timespec="seconds")))
            self.db.commit()

    # ---- outbox: accepted pings not yet delivered (survives a stop or a crash) ----
    def outbox_add(self, key: str, job: dict, now: datetime) -> int:
        with self.lock:
            cur = self.db.execute("INSERT INTO outbox(key, job, t) VALUES(?,?,?)",
                                  (key, json.dumps(job, default=str), now.isoformat(timespec="seconds")))
            self.db.commit()
            return cur.lastrowid

    def outbox_pending(self) -> list[tuple[int, dict]]:
        out = []
        for r in self._all("SELECT id, job FROM outbox ORDER BY id"):
            try:
                out.append((r["id"], json.loads(r["job"])))
            except ValueError:
                self.outbox_done(r["id"])
        return out

    def outbox_done(self, oid: int):
        with self.lock:
            self.db.execute("DELETE FROM outbox WHERE id=?", (oid,))
            self.db.commit()

    def close(self):
        with self.lock:
            self.db.close()
