"""Optional: the Worker in Cloudflare's real runtime (workerd, through `wrangler dev --local`), no network, no account.
Catches what node cannot, such as Cloudflare's upload error 10021 (random values at module scope, 2026-12-02).
Runs only after `npm ci` in _shared/cloud (it uses node_modules/.bin/wrangler); skipped otherwise.

    python -m unittest _shared/cloud/tests/test_workerd_local.py     (from Sub-Agents/)
"""
from __future__ import annotations

import json
import os
import shutil
import signal
import socket
import subprocess
import tempfile
import time
import unittest
import urllib.request
from pathlib import Path

CLOUD = Path(__file__).resolve().parent.parent
WRANGLER = CLOUD / "node_modules" / ".bin" / ("wrangler.cmd" if os.name == "nt" else "wrangler")
PUSH, PASSWORD = "made-up-push-token-123456", "made-up-password"
COURSE, HOST = "ZQKW7", "portal.zorkwood-school.test"


def _free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


# wrangler starts workerd as a child: stop the whole group, or workerd outlives the test
_GROUP = {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP} if os.name == "nt" else {"start_new_session": True}


def _stop(proc):
    if os.name == "nt":
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)], capture_output=True)
    else:
        try:
            os.killpg(proc.pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
    try:
        proc.wait(timeout=15)
    except subprocess.TimeoutExpired:
        if os.name != "nt":
            os.killpg(proc.pid, signal.SIGKILL)
        proc.wait(timeout=5)


_OPEN = urllib.request.build_opener(urllib.request.ProxyHandler({}))   # localhost: never through a proxy


def _call(url, body=None, headers=None):
    req = urllib.request.Request(url, data=json.dumps(body).encode() if body is not None else None,
                                 headers=headers or {}, method="POST" if body is not None else "GET")
    with _OPEN.open(req, timeout=10) as r:
        return r.status, r.read().decode()


@unittest.skipUnless(WRANGLER.exists(), "run `npm ci` in _shared/cloud first (wrangler and workerd)")
class InWorkerd(unittest.TestCase):
    def test_starts_and_masks_signed_out(self):
        tmp = Path(tempfile.mkdtemp())
        try:
            shutil.copy(CLOUD / "package.json", tmp / "package.json")
            if (CLOUD / "wrangler.toml").exists():
                shutil.copy(CLOUD / "wrangler.toml", tmp / "wrangler.toml")
            else:   # the public copy ships only the example: fill its name for this local run
                text = (CLOUD / "wrangler.toml.example").read_text(encoding="utf-8")
                (tmp / "wrangler.toml").write_text(text.replace("__SITE_NAME__", "local-check"), encoding="utf-8")
            shutil.copytree(CLOUD / "src", tmp / "src")
            (tmp / "public").mkdir()
            (tmp / "public" / "index.html").write_text("ok", encoding="utf-8")
            (tmp / ".dev.vars").write_text(f"PUSH_TOKEN={PUSH}\nSITE_PASSWORD={PASSWORD}\n", encoding="utf-8")
            port = _free_port()
            log = open(tmp / "dev.log", "w", encoding="utf-8")
            env = {**os.environ, "WRANGLER_SEND_METRICS": "false", "CI": "1"}
            proc = subprocess.Popen([str(WRANGLER), "dev", "--local", "--ip", "127.0.0.1", "--port", str(port)], cwd=tmp,
                                    env=env, stdout=log, stderr=subprocess.STDOUT, text=True,
                                    encoding="utf-8", errors="replace", **_GROUP)
            base = f"http://127.0.0.1:{port}"
            try:
                for _ in range(90):
                    if proc.poll() is not None:
                        break
                    try:
                        _call(base + "/api/health")
                        break
                    except Exception:
                        time.sleep(1)
                self.assertIsNone(proc.poll(), "workerd did not start:\n" + (tmp / "dev.log").read_text(encoding="utf-8", errors="replace")[-2000:])
                state = {"subjects": [{"ref": f"assess:{COURSE}:zephyr-sprint"}],
                         "agent": {"bridge": {"portals": {HOST: {"signed_in": True}}}}}
                code, _ = _call(base + "/api/push", {"agent": "academic", "state": state},
                                {"authorization": "Bearer " + PUSH, "content-type": "application/json"})
                self.assertEqual(code, 200)
                code, text = _call(base + "/api/state?agent=academic")
                self.assertEqual(code, 200)
                low = text.lower()
                for private in (COURSE.lower(), "zephyr", "zorkwood"):
                    self.assertNotIn(private, low)
                body = json.loads(text)
                self.assertRegex(body["subjects"][0]["ref"], r"^assess:[0-9a-f]{12}$")
                self.assertEqual(list(body["agent"]["bridge"]["portals"]), ["portal-1"])
            finally:
                _stop(proc)
                log.close()
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
