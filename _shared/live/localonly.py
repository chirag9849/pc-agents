"""Refuse requests that another website makes through the owner's own browser.

The agents listen on 127.0.0.1 only, so a check of the caller's address is not enough: a page on any site the
owner opens can still send a POST to http://127.0.0.1:<port>/... (a "cross-site request"), and a site whose
name is pointed at 127.0.0.1 can even read the answers ("DNS rebinding"). Two header checks close both:

- Host must be this PC's loopback address with this server's port.
  Rebinding always arrives from this PC itself, so the Host check applies to loopback callers only; a caller
  on the network (the Guardian's optional ?k=<key> access) keeps its own key check, and its own page (an Origin
  equal to the Host it asked for) may post, as it could before this check existed.
- Origin, which every browser sends on a POST, must be this server's own page. The Portal Bridge extension
  (an Origin starting with chrome-extension:// or moz-extension://) may use /bridge/ only. Python callers
  (the publisher, the Orchestrator) send no Origin and are let through.

Standard library only. Used by the Guardian, Equity, the Orchestrator and agentlive.
"""
from __future__ import annotations


def hosts(port: int) -> set[str]:
    return {f"127.0.0.1:{port}", f"localhost:{port}", f"[::1]:{port}"}


LOOPBACK = {"127.0.0.1", "::1", "::ffff:127.0.0.1"}
EXTENSIONS = ("chrome-extension://", "moz-extension://")


def refuse(headers, port: int, path: str = "", client: str | None = None) -> str | None:
    """None when the request may go on, else a short reason for a 403 answer.

    client is the caller's address (self.client_address[0]); None means "treat it as this PC"."""
    ok = hosts(port)
    if (client is None or client in LOOPBACK) and (headers.get("Host") or "").strip().lower() not in ok:
        return "wrong host"
    origin = headers.get("Origin")
    if origin is None:
        return None
    origin = origin.strip().lower().rstrip("/")
    if origin.startswith(EXTENSIONS) and path.startswith("/bridge/"):
        return None
    if origin in {"http://" + h for h in ok}:
        return None
    if client is not None and client not in LOOPBACK:
        # A caller on the network (the Guardian bound to a LAN address, opened as http://<lan-ip>:<port>/?k=...)
        # posts from its own page: Origin equals the Host it asked for. A cross-site page in the owner's own
        # browser reaches only the loopback address, so this never lets one through; the key check still applies.
        host = (headers.get("Host") or "").strip().lower()
        if host and origin == "http://" + host:
            return None
    return "not from this PC's own page"


API_BODY_MAX = 1_000_000          # an API call's JSON body; the Portal Bridge's results have no cap (pass cap=None)


def body_length(headers, cap: int | None = API_BODY_MAX) -> int | None:
    """Content-Length as a safe number: 0 when absent, None when it is not plain digits or is over `cap`
    (the caller answers 400 / 413 instead of crashing on int("zz") or waiting for a huge body)."""
    text = (headers.get("Content-Length") or "").strip()
    if not text:
        return 0
    if not (text.isascii() and text.isdecimal()):
        return None
    n = int(text)
    return None if cap is not None and n > cap else n
