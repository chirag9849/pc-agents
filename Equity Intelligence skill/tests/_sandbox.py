"""Imported first by every test file (tests/test_sandbox.py checks that). A test run must never touch the real data/
folder or the shared logs, reach the internet or one of his running services, or see a real Claude key.

Why (2026-12-22): two test files ran core.refresh() without moving the Assets file, so a test run wrote the real
data/assets.json, fetched live prices, and with a key on the PC could have paid for a Claude call.

    sys.path.insert(0, str(Path(__file__).resolve().parent)); import _sandbox
"""
import atexit
import os
import shutil
import socket
import sys
import tempfile
from pathlib import Path

if "equity.core" in sys.modules:
    raise RuntimeError("import _sandbox before anything from equity")

TMP = Path(tempfile.mkdtemp(prefix="equity-tests-"))
atexit.register(shutil.rmtree, TMP, True)
ROOT = Path(__file__).resolve().parent.parent
SHARED = ROOT.parent / "_shared"
TRIED: list = []                                    # every refused address, so a test can say "none"


class NetworkInTest(AssertionError):
    """Not an OSError on purpose: requests would turn that into a polite "no connection" and the test would pass."""


def _check(host, port) -> None:
    h = (host.decode() if isinstance(host, bytes) else str(host or "")).lower()
    mine = h in ("127.0.0.1", "::1", "localhost") and not 8780 <= int(port or 0) <= 8799    # 87NN: his live services
    if not mine:
        TRIED.append((h, port))
        raise NetworkInTest(f"a test tried to reach {h}:{port}")


_connect, _connect_ex, _info = socket.socket.connect, socket.socket.connect_ex, socket.getaddrinfo


def _guard(fn):
    def call(self, addr, *a):
        if isinstance(addr, tuple):
            _check(addr[0], addr[1])
        return fn(self, addr, *a)
    return call


def _getaddrinfo(host, port, *a, **k):
    _check(host, port if isinstance(port, int) else 0)
    return _info(host, port, *a, **k)


socket.socket.connect, socket.socket.connect_ex = _guard(_connect), _guard(_connect_ex)
socket.getaddrinfo = _getaddrinfo

os.environ["EQUITY_DATA"] = str(TMP / "data")
os.environ["CLAUDEKIT_NO_PING"] = "1"
for _k in list(os.environ):                          # no key, and no local proxy that would carry a call out
    if _k in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN") or _k.lower().endswith("_proxy"):
        os.environ.pop(_k, None)
os.environ["NO_PROXY"] = "*"
for _p in ("claude", "ledger", "notes"):
    sys.path.insert(0, str(SHARED / _p))
import claudekit  # noqa: E402
import ledger  # noqa: E402
import notes  # noqa: E402

claudekit.key = lambda: None                         # also hides a key kept in the Windows user environment
for _n in ("USAGE", "CAPS", "DECISIONS", "BUDGET_STATE"):
    setattr(claudekit, _n, TMP / getattr(claudekit, _n).name)
ledger.EVENTS, ledger.LOGDIR = TMP / "events.jsonl", TMP / "log"
notes.FILE = TMP / "notes.json"
