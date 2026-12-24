"""The supervisor. Runs inside the
orchestrator service and, every 60 s:

- checks each agent (Guardian 8781, Equity 8784): GET /api/health,
  or /api/state where an agent has no health route. 3 failed checks in a row = restart its
  Task Scheduler task (Stop-ScheduledTask, kill its pythonw by command line, Start-ScheduledTask),
  at most 3 restarts an hour per agent. A disabled task is the owner's choice: never restarted.
- checks the public site's freshness (<site>/api/health -> last_push, the site's address from
  _shared/cloud/secret.json; no secret.json = no site, nothing checked) and the "Sub-Agents - Cloud Publisher" task.
- opens one "system" incident per problem and pings once per incident (never repeated): an agent
  still down after restarts (or 10 min down), the publisher silent for 20 min, Equity's Yahoo / RSS
  feeds failing 3 cycles running, a portal session that looks expired, the Guardian hub down.
  Pings go through the hub (`/api/agent/notify`, agent "orchestrator", deliver both); when the hub
  itself is down they go straight to ntfy (topic read from the Guardian's config.toml, never shown).
  A recovery closes the incident with a quiet ledger line, no ping.

Ledger lines are real and quiet (no channels): kind "restart" for a restart, "health" for a
recovery. The alert ping itself is logged by the hub (or here, when sent directly).
State: data/supervisor.json (read by the overview's `health` field); log: data/supervisor.log."""
from __future__ import annotations

import json
import logging
import os
import re
import subprocess
import threading
import time
import tomllib
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta

from . import ROOT, SHARED, SUBAGENTS, ledger, present_agents, shown_agents, HIDDEN, OFF

try:                                      # the flow watchdog (_shared/flow): off unless its config says enabled
    import sys as _sys
    if str(SUBAGENTS / "_shared" / "flow") not in _sys.path:
        _sys.path.insert(0, str(SUBAGENTS / "_shared" / "flow"))
    import flow
    import flowwatch
except ImportError:                       # pragma: no cover
    flow = flowwatch = None

TZ = ledger.TZ
STATE = ROOT / "data" / "supervisor.json"
LOGF = ROOT / "data" / "supervisor.log"
HUB = "http://127.0.0.1:8781/api/agent/notify"
PUBLISHER_TASK = "Sub-Agents - Cloud Publisher"
SITE_HEALTH = "https://your-site.example/api/health"
PAGE = "https://your-site.example/"
SECRET = SHARED / "cloud" / "secret.json"     # the site this PC publishes to (deploy_friend.py writes it)
EVERY_S, FAILS_TO_RESTART, MAX_RESTARTS_HOUR, GRACE_S = 60, 3, 3, 90
DOWN_ALERT_MIN, PUBLISH_STALE_MIN, FEED_BAD_CYCLES = 10, 20, 3
FLOW_SLEEP_MIN, FLOW_RESUME_MIN = 20, 30      # a gap this long between checks = the PC was off; no alarm for the next 30 min
FLOW_LONG_GAP_H, FLOW_REBASE_H = 6, 96           # a break this long: counting starts again from the wake, for 96 h
FLOW_AGENT = {"guardian": "Guardian", "equity": "Equity", "claude": "Claude calls"}
FLOW_EVERY_S, FLOW_CLEAR_MIN = 300, 60    # flow watchdog: judged every 5 min; an incident closes after 60 min of normal
NO_WINDOW = 0x08000000

log = logging.getLogger("orchestrator.supervisor")
_lock = threading.Lock()


def _now() -> datetime:
    return datetime.now(TZ)


def _iso(d: datetime | None) -> str | None:
    return d.isoformat(timespec="seconds") if d else None


def _dt(s):
    try:
        return datetime.fromisoformat(s) if s else None
    except (TypeError, ValueError):
        return None


def _setup_log():
    if not any(getattr(h, "_sup", False) for h in log.handlers):
        LOGF.parent.mkdir(exist_ok=True)
        fh = logging.FileHandler(LOGF, encoding="utf-8")
        fh.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
        fh._sup = True
        log.addHandler(fh)
        log.setLevel(logging.INFO)


# ---------------------------------------------------------------- discovery
def discover() -> dict:
    """Every agent folder with an agent.toml numbered 1-9 -> {ledger id: {...}}."""
    by_num = {m["num"]: aid for aid, m in ledger.AGENTS.items()}
    out = {}
    for f in sorted(SUBAGENTS.glob("*/agent.toml")):
        try:
            m = tomllib.loads(f.read_text(encoding="utf-8"))
        except (OSError, tomllib.TOMLDecodeError):
            continue
        num = m.get("number")
        aid = by_num.get(num)
        if not aid or not num:
            continue
        start = m.get("start") or ""
        args = start.split(".exe", 1)[1].strip() if ".exe" in start else start
        out[aid] = {"id": aid, "num": num, "short": ledger.AGENTS[aid]["short"], "folder": str(f.parent),
                    "port": 8780 + num, "start_args": args, "name": m.get("name") or aid}
    return out


def _ps(cmd: str, timeout=60) -> str:
    if os.name != "nt":                  # Task Scheduler is Windows only; elsewhere the health checks still run
        raise OSError("PowerShell tasks need Windows")
    r = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", cmd],
                       capture_output=True, text=True, timeout=timeout, creationflags=NO_WINDOW)
    return (r.stdout or "").strip()


def _q(s: str) -> str:
    return "'" + s.replace("'", "''") + "'"


def task_states() -> dict:
    """{task name: State} for the Sub-Agent tasks and the publisher."""
    try:
        raw = _ps("Get-ScheduledTask | Where-Object { $_.TaskName -like 'Sub-Agent*' } | "
                  "ForEach-Object { $_.TaskName + '|' + $_.State }", timeout=45)
    except (OSError, subprocess.SubprocessError):
        return {}
    return dict(line.split("|", 1) for line in raw.splitlines() if "|" in line)


def task_for(num: int, states: dict) -> str | None:
    pre = f"Sub-Agent {num:02d} - "
    return next((t for t in states if t.startswith(pre)), None)


def restart_task(task: str, match: list[str]) -> str:
    """Stop the task, kill its python process(es) found by command line, start the task."""
    cond = " -and ".join(f"$_.CommandLine.Contains({_q(m)})" for m in match)
    cmd = (f"Stop-ScheduledTask -TaskName {_q(task)} -ErrorAction SilentlyContinue; "
           "Get-CimInstance Win32_Process -Filter \"Name='pythonw.exe' OR Name='python.exe'\" | "
           f"Where-Object {{ $_.CommandLine -and {cond} }} | "
           "ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue; 'killed ' + $_.ProcessId }; "
           f"Start-Sleep -Seconds 2; Start-ScheduledTask -TaskName {_q(task)}; 'started'")
    return _ps(cmd, timeout=90)


# ---------------------------------------------------------------- probes
def _get(url: str, timeout=10):
    req = urllib.request.Request(url, headers={"User-Agent": "sui-orchestrator/1"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def probe(a: dict, st: dict) -> tuple[bool, dict | None, str]:
    """(answered, body, error). Uses /api/health; falls back to /api/state when that route is 404."""
    base = f"http://127.0.0.1:{a['port']}"
    paths = ["/api/state"] if st.get("no_health") else ["/api/health", "/api/state"]
    err = ""
    for p in paths:
        try:
            body = _get(base + p)
            if p == "/api/health" and isinstance(body, dict) and body.get("error") == "not found":
                st["no_health"] = True
                continue
            return True, body, ""
        except urllib.error.HTTPError as e:
            if e.code == 404 and p == "/api/health":
                st["no_health"] = True
                continue
            err = f"HTTP {e.code}"
            break
        except Exception as e:  # noqa: BLE001  any failure counts as a missed check
            err = type(e).__name__ + (f": {e.reason}" if hasattr(e, "reason") else "")
            break
    return False, None, err[:120]


def session_expired(body: dict | None) -> str:
    """A short reason when an agent's state says its portal session ended, else ''."""
    if not isinstance(body, dict):
        return ""
    ag = body.get("agent") or {}
    errs = ag.get("errors") or {}
    for v in (errs.values() if isinstance(errs, dict) else errs if isinstance(errs, list) else []):
        if isinstance(v, str) and re.search(r"session (has )?expired|sign in (again|to the)", v, re.I):
            return v[:140]
    for src in (body, ag, body.get("kpis") or {}, body.get("monitoring") or {}):
        if isinstance(src, dict):
            if src.get("portal_signed_in") is False:
                return "Portal shows signed out"
            if str(src.get("portal_session") or src.get("session") or "").lower() == "expired":
                return "Portal session expired"
    for c in body.get("connections") or []:
        if isinstance(c, dict) and c.get("status") == "needs_auth":
            return (c.get("detail") or "Portal needs sign-in")[:140]
    return ""


# ---------------------------------------------------------------- alerts
def _ntfy_cfg() -> tuple[str, str]:
    p = SUBAGENTS / "Outlook and Tasks Guardian skill" / "config.toml"
    try:
        n = tomllib.loads(p.read_text(encoding="utf-8")).get("notify") or {}
    except (OSError, tomllib.TOMLDecodeError):
        return "", ""
    return str(n.get("ntfy_server") or "https://ntfy.sh"), str(n.get("ntfy_topic") or "")


def site_urls() -> tuple[str, str] | None:
    """(health url, page link) of the site this PC publishes to, or None when it has no site.

    When PAGE is a real site (the owner's install), it is (SITE_HEALTH, PAGE), exactly as before. Only when PAGE
    is a stand-in (a reserved .example name, as in the public copy) is the address the "url" in
    _shared/cloud/secret.json, the same Worker the publisher pushes to, and the alert link that site's own page."""
    stand_in = (urllib.parse.urlparse(PAGE).hostname or "").endswith(".example")
    if not stand_in:
        return SITE_HEALTH, PAGE
    try:
        url = str(json.loads(SECRET.read_text(encoding="utf-8")).get("url") or "").strip().rstrip("/")
    except (OSError, ValueError, AttributeError):
        return None
    if not url.startswith("https://"):
        return None
    return url + "/api/health", url + "/"


def page_link() -> str:
    s = site_urls()
    return s[1] if s else PAGE


def site_health():
    """The site's /api/health answer, or None when this PC has no site set up (nothing to check)."""
    s = site_urls()
    return _get(s[0], 15) if s else None


def send_ntfy(title: str, body: str, link: str = PAGE) -> bool:
    server, topic = _ntfy_cfg()
    if not topic:
        return False
    msg = {"topic": topic, "title": f"System · {title}"[:250], "message": body, "tags": ["warning"],
           "priority": 4, "click": link, "actions": [{"action": "view", "label": "Open", "url": link}]}
    try:
        req = urllib.request.Request(server.rstrip("/") + "/", data=json.dumps(msg).encode("utf-8"),
                                     headers={"Content-Type": "application/json"}, method="POST")
        with urllib.request.urlopen(req, timeout=15) as r:
            return r.status < 300
    except Exception:  # noqa: BLE001
        log.warning("ntfy send failed (topic not shown)")
        return False


def send_hub(key: str, ref: str, title: str, body: str, link: str = PAGE) -> bool:
    p = {"agent": "orchestrator", "key": key, "ref": ref, "tag": "System", "title": title, "body": body,
         "link": link, "urgent": True, "priority": "high", "deliver": "both"}
    try:
        req = urllib.request.Request(HUB, data=json.dumps(p).encode("utf-8"),
                                     headers={"Content-Type": "application/json"}, method="POST")
        with urllib.request.urlopen(req, timeout=15) as r:
            return bool(json.loads(r.read().decode("utf-8")).get("ok"))
    except Exception:  # noqa: BLE001
        return False


def alert(key: str, title: str, body: str, hub_up: bool) -> str:
    """One system ping. Returns how it went out: hub | ntfy | failed."""
    ref = f"system:{key}"
    link = page_link()
    if hub_up and send_hub(f"system:{key}:{_now():%Y%m%d%H%M}", ref, title, body, link):
        return "hub"
    if send_ntfy(title, body, link):
        ledger.record("orchestrator", "ping", title, body, channels=["phone"], ref=ref, priority="high")
        return "ntfy"
    return "failed"


# ---------------------------------------------------------------- the loop state
def load() -> dict:
    try:
        return json.loads(STATE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save(s: dict):
    STATE.parent.mkdir(exist_ok=True)
    tmp = STATE.with_suffix(".tmp")
    tmp.write_text(json.dumps(s, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(STATE)


class Supervisor:
    def __init__(self, send=alert, restart=restart_task, tasks=task_states, site=site_health):
        self.s = load()
        self.s.setdefault("agents", {})
        self.s.setdefault("incidents", {})
        self.s.setdefault("publisher", {})
        self.s["started_at"] = _iso(_now())
        self.send, self.restart, self.tasks_fn, self.site_fn = send, restart, tasks, site
        self.agents = discover()
        self.states, self.states_at = {}, 0.0
        self.last_error = None

    # incidents: open once (ping once), close with a quiet line
    def open_incident(self, key: str, title: str, body: str, hub_up: bool, ping=True):
        inc = self.s["incidents"]
        old = inc.get(key)
        if old:                                        # one ping per incident, but one that never went out is tried again
            if ping and old.get("sent") == "failed":
                old["sent"] = self.send(key, title, body, hub_up)
            return
        how = self.send(key, title, body, hub_up) if ping else "line"
        inc[key] = {"key": key, "title": title, "body": body, "since": _iso(_now()), "sent": how}
        log.warning("incident opened %s: %s (%s)", key, title, how)

    def close_incident(self, key: str, line: str, detail: str = ""):
        inc = self.s["incidents"].pop(key, None)
        if inc:
            ledger.record("orchestrator", "health", line, detail or f"Open since {inc['since'][11:16]}",
                          ref=f"system:{key}")
            log.info("incident closed %s: %s", key, line)

    def task_states(self, force=False) -> dict:
        if force or time.time() - self.states_at > 300 or not self.states:
            st = self.tasks_fn()
            if st:
                self.states, self.states_at = st, time.time()
        return self.states

    def check_agent(self, a: dict, hub_up_hint: bool):
        now = _now()
        st = self.s["agents"].setdefault(a["id"], {"fails": 0, "restarts": []})
        task = task_for(a["num"], self.task_states())
        st["task"] = task
        st["task_state"] = self.states.get(task) if task else None
        st["restarts"] = [r for r in st.get("restarts", []) if _dt(r) and now - _dt(r) < timedelta(hours=1)]
        if st.get("grace_until") and now < _dt(st["grace_until"]):
            return
        ok, body, err = probe(a, st)
        st["last_check"] = _iso(now)
        if ok:
            restarted = st.get("restarted")
            st.update(fails=0, up=True, last_ok=_iso(now), error="", down_since=None, restarted=False)
            if isinstance(body, dict) and "ok" in body and "uptime_s" in body:
                st["health"] = {k: body.get(k) for k in ("ok", "uptime_s", "last_cycle", "last_error", "stale")}
            if f"down:{a['id']}" in self.s["incidents"]:
                self.close_incident(f"down:{a['id']}", f"{a['short']} is back up")
            elif restarted:
                ledger.record("orchestrator", "health", f"{a['short']} is back up",
                              "Answering again after the restart", ref=f"system:down:{a['id']}")
            self._agent_extras(a, body)
            return
        st["fails"] = st.get("fails", 0) + 1
        st["up"], st["error"] = False, err
        if a["id"] in OFF:                   # switched off on purpose: not answering is expected, no restart, no alert
            if self.s["incidents"].pop(f"down:{a['id']}", None):
                log.info("incident down:%s dropped: the agent is switched off on purpose", a["id"])
            st["down_since"] = st.get("down_since") or _iso(now)
            return
        st["down_since"] = st.get("down_since") or _iso(now)
        log.info("%s missed check %d (%s)", a["id"], st["fails"], err)
        down_min = (now - _dt(st["down_since"])).total_seconds() / 60
        if st["fails"] >= FAILS_TO_RESTART:
            disabled = (st.get("task_state") or "").lower() == "disabled"
            if task and not disabled and len(st["restarts"]) < MAX_RESTARTS_HOUR:
                states = self.task_states(force=True)
                st["task_state"] = states.get(task)
                if (st["task_state"] or "").lower() != "disabled":
                    out = ""
                    try:
                        out = self.restart(task, [a["folder"], a["start_args"]])
                    except Exception as e:  # noqa: BLE001
                        out = f"failed: {e}"
                        self.last_error = f"restart {a['id']}: {e}"[:200]
                    st["restarts"].append(_iso(now))
                    st["fails"], st["grace_until"], st["restarted"] = 0, _iso(now + timedelta(seconds=GRACE_S)), True
                    n = len(st["restarts"])
                    ledger.record("orchestrator", "restart", f"Restarted {a['short']}: it stopped answering",
                                  f"{FAILS_TO_RESTART} missed checks in a row · restart {n} of {MAX_RESTARTS_HOUR} this hour",
                                  ref=f"system:down:{a['id']}")
                    log.warning("restarted %s (task %s): %s", a["id"], task, out.replace("\n", " ")[:200])
                    return
            gave_up = len(st["restarts"]) >= MAX_RESTARTS_HOUR
            if gave_up or down_min >= DOWN_ALERT_MIN or not task:
                hub_up = a["id"] != "guardian" and hub_up_hint
                if a["id"] == "guardian":
                    title = "Guardian hub is down"
                    body = "Pings from the other agents can't get through. " + (
                        f"Restarted {len(st['restarts'])} times this hour; still not answering." if st["restarts"]
                        else "Not restarted (task missing or disabled).")
                else:
                    title = f"{a['short']} is down"
                    body = (f"Restarted {len(st['restarts'])} times this hour; still not answering."
                            if st["restarts"] else "Its task is missing or disabled, so it wasn't restarted.")
                self.open_incident(f"down:{a['id']}", title, body, hub_up)

    def _agent_extras(self, a: dict, body):
        """Feed failures (Equity) and expired portal sessions (Placement, Academic)."""
        hub_up = (self.s["agents"].get("guardian") or {}).get("up", False)
        if a["id"] == "equity" and isinstance(body, dict) and "feeds" in body:
            bad = {f: v.get("bad_cycles", 0) for f, v in (body.get("feeds") or {}).items()}
            worst = [f for f, n in bad.items() if n >= FEED_BAD_CYCLES]
            names = {"yahoo": "Yahoo prices", "rss": "Google News"}
            if worst:
                self.open_incident("feeds:equity", "Stock feeds keep failing",
                                   " and ".join(names.get(f, f) for f in worst) + f" failed {max(bad[f] for f in worst)} checks in a row.",
                                   hub_up)
            elif all(n == 0 for n in bad.values()):
                self.close_incident("feeds:equity", "Stock feeds are working again")
        if a["id"] in ("placement", "academic"):
            why = session_expired(body)
            key = f"session:{a['id']}"
            if why:
                portal = "placement portal" if a["id"] == "placement" else "eLearn"
                own = any(re.search(r"session expired", (e.get("title") or "") + (e.get("detail") or ""), re.I)
                          for e in ledger.read(_now().date().isoformat(), a["id"]))
                self.open_incident(key, f"{a['short']}: sign in to the {portal} again", why, hub_up, ping=not own)
            else:
                self.close_incident(key, f"{a['short']} portal session is fine again")

    def check_publisher(self):
        now = _now()
        p = self.s["publisher"]
        p["task_state"] = self.task_states().get(PUBLISHER_TASK)
        try:
            h = self.site_fn()
            if h is None:                    # no site set up on this PC: nothing to check, no incident
                p.update(site_ok=None, checked_at=_iso(now), error="", age_min=None)
                return
            p.update(site_ok=True, last_push=h.get("last_push"), viewers=h.get("viewers"), checked_at=_iso(now), error="")
        except Exception as e:  # noqa: BLE001  can't tell from here (PC offline or the network blocks it)
            p.update(site_ok=False, checked_at=_iso(now), error=type(e).__name__)
            return
        last = _dt(p.get("last_push"))
        if last and last.tzinfo is None:
            last = last.replace(tzinfo=TZ)
        age = (now - last).total_seconds() / 60 if last else None
        p["age_min"] = round(age, 1) if age is not None else None
        hub_up = (self.s["agents"].get("guardian") or {}).get("up", False)
        if age is not None and age >= PUBLISH_STALE_MIN:
            rs = [r for r in p.get("restarts", []) if _dt(r) and now - _dt(r) < timedelta(hours=1)]
            if len(rs) < MAX_RESTARTS_HOUR and (p.get("task_state") or "").lower() != "disabled" and \
                    (not rs or now - _dt(rs[-1]) > timedelta(minutes=10)):
                try:
                    self.restart(PUBLISHER_TASK, ["publisher.py", "Outlook and Tasks Guardian skill"])
                    rs.append(_iso(now))
                    ledger.record("orchestrator", "restart", "Restarted the site publisher",
                                  f"No push for {int(age)} min · restart {len(rs)} of {MAX_RESTARTS_HOUR} this hour",
                                  ref="system:publisher")
                except Exception as e:  # noqa: BLE001
                    self.last_error = f"restart publisher: {e}"[:200]
            p["restarts"] = rs
            self.open_incident("publisher", "The website stopped updating",
                               f"Last push from the PC was {int(age)} min ago.", hub_up)
        elif age is not None:
            self.close_incident("publisher", "The website is updating again")

    @staticmethod
    def _flow_window() -> tuple:
        """The minutes of the day the Guardian reads mail, from its own config.toml ([outlook] browser_slot_start,
        default 08:00; browser_slot_end, default 23:30, read only here). Anything unreadable: the defaults."""
        lo, hi = 8 * 60, 23 * 60 + 30
        try:
            c = tomllib.loads((SUBAGENTS / "Outlook and Tasks Guardian skill" / "config.toml").read_text(encoding="utf-8-sig"))
            o = c.get("outlook") or {}
            for key, dflt in (("browser_slot_start", lo), ("browser_slot_end", hi)):
                h, m = (str(o.get(key) or "")[:5] + ":0").split(":")[:2]
                v = int(h) * 60 + int(m or 0) if str(o.get(key) or "")[:2].isdigit() else dflt
                lo, hi = (v, hi) if key == "browser_slot_start" else (lo, v)
        except Exception:                                    # noqa: BLE001
            pass
        return (lo, hi) if 0 <= lo < hi <= 1439 else (8 * 60, 23 * 60 + 30)

    def _flow_absent(self) -> set:
        """Agents the watchdog has nothing to say about: not installed, or not answering (that is the down incident's
        job). Each is reported once, as one quiet ledger line, while it stays absent."""
        gone = set()
        for aid in ("guardian", "equity"):
            if aid not in self.agents or (self.s["agents"].get(aid) or {}).get("up") is False:
                gone.add(aid)
        was = set(self.s.get("flow_absent") or [])
        for aid in sorted(gone - was):
            ledger.record("orchestrator", "health", f"Flow watchdog: {FLOW_AGENT[aid]} is not running, so its flow is not checked",
                          "Reported once; checking resumes when it answers", ref=f"system:flow-absent:{aid}")
        self.s["flow_absent"] = sorted(gone)
        return gone

    def check_flow(self, now: datetime | None = None, rows: list | None = None):
        """The flow watchdog: is work still flowing through agents that answer? On by default; off only when
        _shared/flow/data/config.json holds {"enabled": false}. One incident per broken flow ("flow:<rule>"):
        pinged at most once a day for the same cause, closed after an hour of normal counts. Every opening
        and closing goes to _shared/flow/data/alarms.jsonl for the two-week review (python _shared/flow/trial.py)."""
        if flow is None:
            return
        now = now or _now()
        if not (flow.enabled() if rows is not None else flow.live()):
            for k in [k for k in self.s["incidents"] if k.startswith("flow:")]:     # switched off: nothing may stay open
                self.s["incidents"].pop(k, None)
                log.info("flow incident %s dropped: the watchdog is off", k)
            self.s.pop("flow", None)
            return
        if rows is None and time.time() - getattr(self, "_flow_at", 0.0) < FLOW_EVERY_S:
            return
        self._flow_at = time.time()
        prev = _dt((self.s.get("flow") or {}).get("checked_at"))
        if prev and now - prev > timedelta(minutes=FLOW_SLEEP_MIN):     # the PC was off or asleep: the agents need time to catch up
            self.s["flow_resume_at"] = _iso(now + timedelta(minutes=FLOW_RESUME_MIN))     # counted from this first cycle after wake
            if now - prev >= timedelta(hours=FLOW_LONG_GAP_H):          # a long break: counting starts again from now
                self.s["flow_wake_at"] = _iso(now)
        self.s.setdefault("flow", {})["checked_at"] = _iso(now)
        if rows is None:
            if self.s.get("flow_pruned") != now.date().isoformat():
                flow.prune(now)
                flow.trim_lines(flow.ALARMS)
                self.s["flow_pruned"] = now.date().isoformat()
            rows = flow.rows()
        if _dt(self.s.get("flow_resume_at")) and now < _dt(self.s["flow_resume_at"]):
            return
        inc = self.s["incidents"]
        since = {k[5:]: _dt(v["since"]) for k, v in inc.items() if k.startswith("flow:")}
        wake = _dt(self.s.get("flow_wake_at"))
        start = wake if wake and now - wake < timedelta(hours=FLOW_REBASE_H) else None      # the hours the PC was off do not count
        gone = self._flow_absent()
        rules = tuple(r for r in flowwatch.DEFAULT_RULES if r.agent not in gone)
        found = {f.key: f for f in flowwatch.check(rows, now, rules=rules, since=since, start=start, window=self._flow_window())}
        hub_up = (self.s["agents"].get("guardian") or {}).get("up", False)
        pinged = self.s.setdefault("flow_pinged", {})
        rules = {r.key: r for r in flowwatch.DEFAULT_RULES}
        for k in [k for k in inc if k.startswith("flow:") and rules.get(k[5:]) and rules[k[5:]].agent in gone]:
            inc.pop(k, None)                                  # its agent is not running: that is reported once, not as a flow warning
        for k, v in list(inc.items()):                        # a ping held while the Guardian (which keeps his quiet hours) was down
            if k.startswith("flow:") and (v.get("held") or v.get("sent") == "failed") and hub_up:
                v["sent"], v["held"] = self.send(k, v["title"], v["body"], True), False
                pinged[k[5:]] = now.date().isoformat()
        for key, f in found.items():
            ik = f"flow:{key}"
            if ik not in inc:
                loud = pinged.get(key) != now.date().isoformat()          # the same cause pings once a day at most
                held = loud and not hub_up                                # no hub: never bypass quiet hours and mutes, hold it
                loud = loud and hub_up
                r = rules.get(key)
                who = FLOW_AGENT.get(r.agent, r.agent) if r else ""
                title = f"{who}: {f.title}" if who else f.title
                self.open_incident(ik, title, f.body, hub_up, ping=loud)
                if ik in inc:
                    inc[ik]["flow_id"] = f"{key}@{now:%Y%m%dT%H%M}"
                    if held:
                        inc[ik]["held"] = True
                    if loud:
                        pinged[key] = now.date().isoformat()
                    flow.alarm_event("open", at=_iso(now), id=inc[ik]["flow_id"], key=key, agent=r.agent if r else "",
                                     kind=r.kind if r else "", seen=round(f.seen, 1), expected=round(f.expected, 1),
                                     window_h=round(f.window_h, 1), pinged=loud)
            inc[ik].pop("clear_since", None)
        for k in [k for k in inc if k.startswith("flow:") and k[5:] not in found]:
            first = _dt(inc[k].setdefault("clear_since", _iso(now)))
            if now - first >= timedelta(minutes=FLOW_CLEAR_MIN):
                opened = _dt(inc[k].get("since"))
                flow.alarm_event("close", at=_iso(now), id=inc[k].get("flow_id", k[5:]), key=k[5:],
                                 active_h=max(0.0, round((first - opened).total_seconds() / 3600, 2)) if opened else None)
                self.close_incident(k, "Flowing normally again: " + inc[k]["title"])
        self.s["flow"] = {"checked_at": _iso(now), "rules": len(flowwatch.DEFAULT_RULES), "alarms": sorted(found)}

    def cycle(self):
        with _lock:
            try:
                self.agents = discover() or self.agents
                g = self.agents.get("guardian")
                if g:
                    self.check_agent(g, False)
                hub_up = (self.s["agents"].get("guardian") or {}).get("up", False)
                for aid, a in sorted(self.agents.items(), key=lambda kv: kv[1]["num"]):
                    if aid != "guardian":
                        self.check_agent(a, hub_up)
                self.check_publisher()
                self.check_flow()
            except Exception as e:  # noqa: BLE001  the supervisor must never stop
                self.last_error = f"{type(e).__name__}: {e}"[:200]
                log.exception("supervisor cycle failed")
            self.s["checked_at"] = _iso(_now())
            self.s["last_error"] = self.last_error
            save(self.s)


def _about_hidden(key: str) -> bool:
    """True for an incident key that names a HIDDEN agent, e.g. "down:placement"."""
    return any(part in HIDDEN for part in str(key).split(":")[1:])


def _off_down(key: str) -> bool:
    """True for the "is down" incident of an agent switched off on purpose (OFF), e.g. "down:academic"."""
    kind, _, aid = str(key).partition(":")
    return kind == "down" and aid in OFF


def summary(now: datetime | None = None) -> dict:
    """The `health` field of /api/overview: small and plain, for the homepage's Health line."""
    s = load()
    now = now or _now()
    agents = []
    for aid, m in sorted(shown_agents().items(), key=lambda kv: kv[1]["num"]):   # a HIDDEN agent is not on the homepage
        a = (s.get("agents") or {}).get(aid) or {}
        agents.append({"id": aid, "short": m["short"], "up": bool(a.get("up")), "last_check": a.get("last_check"),
                       "last_ok": a.get("last_ok"), "task_state": a.get("task_state"),
                       "restarts_hour": len([r for r in a.get("restarts", []) if _dt(r) and now - _dt(r) < timedelta(hours=1)]),
                       "off": aid in OFF})
    p = s.get("publisher") or {}
    # an incident about a HIDDEN agent ("down:placement") is not shown either: the agent itself is off the homepage
    inc = [{"key": i["key"], "title": i["title"], "since": i["since"]} for i in (s.get("incidents") or {}).values()
           if not _about_hidden(i.get("key", "")) and not _off_down(i.get("key", ""))]
    checked = _dt(s.get("checked_at"))
    fresh = bool(checked and now - checked < timedelta(minutes=5))
    return {"checked_at": s.get("checked_at"), "supervising": fresh, "agents": agents,
            "publisher": {"last_push": p.get("last_push"), "age_min": p.get("age_min"), "site_ok": p.get("site_ok"),
                          "task_state": p.get("task_state")},
            "incidents": inc, "ok": fresh and not inc and all(a["up"] or a["off"] for a in agents)}


def run_forever(sup: Supervisor | None = None):
    _setup_log()
    sup = sup or Supervisor()
    log.info("supervisor started: %s", ", ".join(sorted(sup.agents)))
    time.sleep(20)                       # let the agents come up after a logon
    while True:
        t0 = time.time()
        sup.cycle()
        time.sleep(max(5, EVERY_S - (time.time() - t0)))
