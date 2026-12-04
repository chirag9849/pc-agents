"""One worker thread that delivers accepted pings (pop-up, ntfy phone push, ledger line), in order.

Why (2026-12-04): other agents POST /api/agent/notify and waited for the cycle's lock (minutes) and then for
ntfy (15 s). Now the request is decided in milliseconds, written to the store's `outbox` table and queued; this
thread sends. A ping accepted but not yet sent when the service stops stays in the table and goes out at the next
start (logged at its real time, with "Sent late" in its detail)."""
from __future__ import annotations

import logging
import queue
import threading

log = logging.getLogger("guardian.outbox")


class Sender:
    def __init__(self, g, drain_s: float = 20.0):
        self.g, self.drain_s = g, drain_s
        self.q: queue.Queue = queue.Queue()
        self.thread: threading.Thread | None = None
        self.stopping = False
        self.idle = threading.Event()
        self.idle.set()

    # -------------------------------------------------------------- lifecycle
    def start(self):
        for oid, job in self.g.store.outbox_pending():       # left from a stop or a crash: first, in order
            self.idle.clear()
            self.q.put((oid, job, True))
        self.thread = threading.Thread(target=self._run, daemon=True, name="guardian-sender")
        self.thread.start()
        self.g.sender = self
        return self

    def stop(self):
        """Send what is queued (up to drain_s), then end. Whatever is left stays in the outbox for the next start."""
        self.stopping = True
        self.q.put(None)
        if self.thread:
            self.thread.join(self.drain_s)
        # g.sender stays set: a request that races the stop is persisted (submit -> False), never sent inline

    def wait_idle(self, timeout: float = 5.0) -> bool:
        return self.idle.wait(timeout)

    # -------------------------------------------------------------- work
    def submit(self, job: dict) -> bool:
        """Persist, then queue. False when stopping: the row stays for the next start (never lost, never inline
        in a request thread)."""
        oid = self.g.store.outbox_add(job["key"], job, self.g.now_fn())
        if self.stopping:
            return False
        self.idle.clear()
        self.q.put((oid, job, False))
        return True

    def _run(self):
        while True:
            item = self.q.get()
            if item is None:
                return
            oid, job, replay = item
            try:
                self.g.deliver(job, late=replay)
            except Exception:
                log.warning("delivery of %s failed", job.get("key"), exc_info=True)
                try:
                    self.g.store.log(self.g.now_fn(), "notify", f"Ping not delivered (error): {str(job.get('n', {}).get('title'))[:60]}")
                except Exception:
                    pass
            finally:
                try:
                    self.g.store.outbox_done(oid)
                except Exception:
                    log.warning("outbox delete failed", exc_info=True)
                if self.q.empty():
                    self.idle.set()
