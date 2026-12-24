"""Read the Outlook inbox list in an invisible (headless) Brave.

Why: Outlook on the web draws nothing in a hidden background tab, and the owner didn't want a window parked
at the screen edge. A headless browser has no window at all, yet its pages count as visible, so Outlook draws.

How: a separate Brave profile at data/owa-profile (NOT his normal Brave profile). He signs in to Outlook in it
once (`python -m guardian owa-signin` opens a normal window of that profile; he signs in himself, ticks "Stay
signed in", closes it). Every read starts Brave headless on that profile, opens https://outlook.cloud.microsoft/mail/,
runs the same read-only `mailRows` function the Portal Bridge uses (_shared/portal-bridge/lib.js: reads the
Focused and Other list, never opens or selects a message, so nothing is marked read), and closes Brave.
The DevTools port is on 127.0.0.1 only and lives only during the read. Nothing here types, reads or stores a
password; the sign-in lives in that profile's own cookies.

The object looks like a bridgekit.Bridge to OwaMail: online() and mail(timeout) -> a Result-like namespace
(ok, signed_in, error, body = JSON {"rows": [...], "boxes": n, "url": ...}).

Pins: mailpin(conv, pin, timeout) loads the page the same way and runs the bridge's `mailPin`
(lib.js), which clicks ONLY that conversation's pin toggle; body = JSON {"done", "found", "state"}. The one mailbox
change allowed, on the owner's request."""
from __future__ import annotations

import json
import logging
import os
import re
import shutil
import socket
import subprocess
import threading
import time
import urllib.request
from pathlib import Path
from types import SimpleNamespace

from . import DATA, SHARED

log = logging.getLogger("guardian.owaheadless")

USUAL_BRAVE = r"C:\Program Files\BraveSoftware\Brave-Browser\Application\brave.exe"
CHROMIUM_EXES = ("chrome.exe", "msedge.exe", "brave.exe", "vivaldi.exe", "opera.exe", "chromium.exe")


def _registry_text(hive: str, path: str, name: str = "") -> str:
    try:
        import winreg
        with winreg.OpenKey(getattr(winreg, hive), path) as k:
            return str(winreg.QueryValueEx(k, name)[0] or "")
    except (OSError, ImportError):
        return ""


def find_browser(env=os.environ, read=_registry_text, is_file=os.path.isfile) -> str:
    """The browser that reads Outlook: BRAVE_EXE when it is set (the name is old; any Chromium browser works), Brave in
    its usual place (so a copy that already reads with it keeps its signed-in profile), the PC's default browser when
    it is a Chromium one, else any Chromium browser installed (every Windows 11 has Edge)."""
    if env.get("BRAVE_EXE"):
        return env["BRAVE_EXE"]
    tries = [USUAL_BRAVE]
    prog = read("HKEY_CURRENT_USER",
                r"Software\Microsoft\Windows\Shell\Associations\UrlAssociations\https\UserChoice", "ProgId")
    if prog:
        tries.append(read("HKEY_CLASSES_ROOT", prog + r"\shell\open\command"))
    tries += [read(hive, "Software\\Microsoft\\Windows\\CurrentVersion\\App Paths\\" + exe)
              for exe in CHROMIUM_EXES for hive in ("HKEY_CURRENT_USER", "HKEY_LOCAL_MACHINE")]
    for command in tries:
        found = re.match(r'"([^"]+)"', command.strip()) or re.match(r"(.+?\.exe)(?=\s|$)", command.strip(), re.IGNORECASE)
        exe = found.group(1) if found else ""
        if exe.rsplit("\\", 1)[-1].lower() in CHROMIUM_EXES and is_file(exe):
            return exe
    return USUAL_BRAVE


BRAVE = Path(find_browser())
PROFILE = DATA / "owa-profile"
# The owner's own "Outlook Stay Signed In" extension (2026-11-21, his ask): loaded into this profile so Microsoft
# sign-ins finish by themselves, also during headless reads (tested: it runs headless). He enters his details in
# its settings page in this profile once, himself; nothing here reads or copies them.
EXT = Path(os.environ.get("OUTLOOK_LOGIN_EXT", "") or (SHARED.parent / "Outlook Login" / "extension"))   # set OUTLOOK_LOGIN_EXT to put it elsewhere


def _ext_args() -> list[str]:
    return [f"--load-extension={EXT}", f"--disable-extensions-except={EXT}"] if EXT.is_dir() else []
OWA_URL = "https://outlook.cloud.microsoft/mail/"
LIB_JS = SHARED / "portal-bridge" / "lib.js"
LOGIN_HOSTS = ("login.microsoftonline.com", "login.microsoft.com", "login.live.com", "login.windows.net")
ROWS = '[role="option"][data-convid]'
MAIL_OPTS = {"max_rows": 60, "scrolls": 6}
LOAD_S = 120                         # Outlook's list must appear within this
SIGNED_OUT_S = 75                    # on Microsoft's sign-in page this long = signed out (his extension gets time)


def mail_rows_source() -> str:
    """The `mailRows` function from the bridge's lib.js (one source of truth for the read)."""
    return lib_function("mailRows")


def lib_function(name: str) -> str:
    """One self-contained `export async function <name>` from the bridge's lib.js (mailRows, mailPin)."""
    s = LIB_JS.read_text(encoding="utf-8")
    i = s.index(f"export async function {name}(")
    start = s.index(f"async function {name}(", i)
    depth, j = 0, s.index("{", start)
    for k in range(j, len(s)):
        if s[k] == "{":
            depth += 1
        elif s[k] == "}":
            depth -= 1
            if depth == 0:
                return s[start:k + 1]
    raise ValueError(f"{name} not found in lib.js")


def _free_port() -> int:
    with socket.socket() as so:
        so.bind(("127.0.0.1", 0))
        return so.getsockname()[1]


class _CDP:
    def __init__(self, ws_url: str):
        from websockets.sync.client import connect
        self.ws = connect(ws_url, max_size=None, open_timeout=20)
        self.n = 0

    def call(self, method: str, params: dict | None = None, timeout: float = 60):
        self.n += 1
        mid = self.n
        self.ws.send(json.dumps({"id": mid, "method": method, "params": params or {}}))
        end = time.time() + timeout
        while True:
            m = json.loads(self.ws.recv(timeout=max(1, end - time.time())))
            if m.get("id") == mid:
                if "error" in m:
                    raise RuntimeError(f"{method}: {m['error'].get('message')}")
                return m.get("result") or {}

    def eval(self, expr: str, timeout: float = 60, await_promise: bool = False):
        r = self.call("Runtime.evaluate", {"expression": expr, "returnByValue": True,
                                           "awaitPromise": await_promise}, timeout)
        if r.get("exceptionDetails"):
            raise RuntimeError(str(r["exceptionDetails"].get("text") or r["exceptionDetails"])[:200])
        return (r.get("result") or {}).get("value")

    def close(self):
        try:
            self.ws.close()
        except Exception:
            pass


class HeadlessOutlook:
    no_signin_retry = True                    # OwaMail: a signed-out read pauses reads instead of retrying (MFA pushes)

    def __init__(self, brave: Path = BRAVE, profile: Path = PROFILE):
        self.brave, self.profile = Path(brave), Path(profile)
        self.lock = threading.Lock()          # one browser on the profile at a time
        self.signin_proc = None

    # ---- what OwaMail asks ----
    def online(self) -> bool:
        """Ready to read: Brave is installed, the profile exists (he signed in once) and no sign-in window is open."""
        return self.brave.is_file() and self.profile.is_dir() and not self.signing_in()

    def signing_in(self) -> bool:
        return self.signin_proc is not None and self.signin_proc.poll() is None

    def mail(self, timeout: float = 280) -> SimpleNamespace:
        if not self.lock.acquire(timeout=5):
            return SimpleNamespace(ok=False, signed_in=None, error="busy: another read is running", body="")
        try:
            return self._read()
        finally:
            self.lock.release()

    def mailpin(self, conv: str, pin: bool, timeout: float = 300) -> SimpleNamespace:
        """Pin / unpin one conversation (2026-11-22). Waits for a running read to finish (one browser per profile)."""
        conv = str(conv or "")
        if not re.fullmatch(r"[A-Za-z0-9+/=_-]{1,300}", conv):
            return SimpleNamespace(ok=False, signed_in=None, error="refused: not an Outlook conversation id", body="")
        if not self.lock.acquire(timeout=max(5, timeout - 150)):
            return SimpleNamespace(ok=False, signed_in=None, error="busy: another read is running", body="")
        try:
            return self._read(pin={"conv": conv, "pin": bool(pin)})
        finally:
            self.lock.release()

    # ---- one-time sign-in (the owner, in a normal window of this profile) ----
    def open_signin(self) -> subprocess.Popen:
        self.profile.mkdir(parents=True, exist_ok=True)
        self.signin_proc = subprocess.Popen([str(self.brave), f"--user-data-dir={self.profile}", *_ext_args(),
                                             "--no-first-run", "--no-default-browser-check", "--new-window", OWA_URL])
        return self.signin_proc

    # ---- the read ----
    def _read(self, pin: dict | None = None) -> SimpleNamespace:
        """One headless session: open Outlook, wait for the list, then read it (mailRows) or, with `pin`, click
        that one row's pin toggle (mailPin)."""
        port = _free_port()
        ua = None
        proc = subprocess.Popen(
            [str(self.brave), "--headless=new", f"--user-data-dir={self.profile}", *_ext_args(),
             f"--remote-debugging-port={port}",
             "--remote-allow-origins=http://127.0.0.1", "--no-first-run", "--no-default-browser-check",
             "--window-size=1280,900", "--mute-audio", "about:blank"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        cdp = None
        try:
            tabs = None
            for _ in range(60):
                try:
                    tabs = json.load(urllib.request.urlopen(f"http://127.0.0.1:{port}/json", timeout=2))
                    if any(t.get("type") == "page" for t in tabs):
                        break
                except Exception:
                    pass
                if proc.poll() is not None:
                    return SimpleNamespace(ok=False, signed_in=None, error="the background browser exited (profile in use?)", body="")
                time.sleep(0.5)
            page = next((t for t in tabs or [] if t.get("type") == "page"), None)
            if not page:
                return SimpleNamespace(ok=False, signed_in=None, error="the background browser did not start", body="")
            cdp = _CDP(page["webSocketDebuggerUrl"])
            ua = cdp.eval("navigator.userAgent") or ""
            if "HeadlessChrome" in ua:                 # look like the normal browser to Outlook
                cdp.call("Network.setUserAgentOverride", {"userAgent": ua.replace("HeadlessChrome", "Chrome")})
            cdp.call("Page.enable")
            cdp.call("Page.navigate", {"url": OWA_URL})
            t0, on_login = time.time(), None
            while time.time() - t0 < LOAD_S:
                time.sleep(1)
                try:
                    st = cdp.eval(f"JSON.stringify({{h: location.hostname, n: document.querySelectorAll('{ROWS}').length}})")
                    st = json.loads(st or "{}")
                except Exception:
                    continue
                if st.get("h") in LOGIN_HOSTS:
                    on_login = on_login or time.time()
                    # Microsoft asking for phone approval / a code (MFA): stop at once, the owner must sign in
                    # himself; waiting would only leave an approval request hanging on his phone.
                    mfa = cdp.eval("/Verify your identity|Approve a request|Enter code|authenticator/i"
                                   ".test(document.body ? document.body.innerText : '')")
                    if mfa or time.time() - on_login >= SIGNED_OUT_S:
                        return SimpleNamespace(ok=False, signed_in=False, error="needs sign-in", body="")
                    continue
                on_login = None
                if st.get("n"):
                    break
            else:
                return SimpleNamespace(ok=False, signed_in=None, error="timeout: no messages appeared (headless)", body="")
            if pin is not None:
                out = cdp.eval(f"({lib_function('mailPin')})({json.dumps(dict(pin, scrolls=8))})", timeout=150,
                               await_promise=True)
                if not isinstance(out, dict) or "found" not in out:
                    return SimpleNamespace(ok=False, signed_in=True, error="failed: could not pin", body="")
                body = {"done": out.get("done") is True, "found": out.get("found") is True,
                        "state": out.get("state") if out.get("state") in ("pinned", "unpinned") else "unknown"}
                return SimpleNamespace(ok=True, signed_in=True, error=None, status=200, body=json.dumps(body))
            out = cdp.eval(f"({mail_rows_source()})({json.dumps(MAIL_OPTS)})", timeout=150, await_promise=True)
            if not isinstance(out, dict) or not isinstance(out.get("rows"), list):
                return SimpleNamespace(ok=False, signed_in=True, error="failed: could not read the message list", body="")
            return SimpleNamespace(ok=True, signed_in=True, error=None, status=200, body=json.dumps(out))
        except Exception as e:
            log.warning("headless read failed", exc_info=True)
            return SimpleNamespace(ok=False, signed_in=None, error=f"{type(e).__name__}: {e}"[:200], body="")
        finally:
            if cdp:
                try:
                    cdp.call("Browser.close", timeout=5)
                except Exception:
                    pass
                cdp.close()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
