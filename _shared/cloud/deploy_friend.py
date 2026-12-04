"""Put your own copy of the agents site on YOUR Cloudflare account.

    python deploy_friend.py                  asks for a site name and a password, then does everything
    python deploy_friend.py --plan           shows the steps and runs none of them (secrets are hidden)
    python deploy_friend.py --name my-agents --plan

What it does, in order (the same list `build_plan()` returns, which the tests check without running anything):

 1. checks that Node.js (20 or newer) and npx are installed;
 2. installs the site's one tool, Cloudflare's `wrangler` (npm install, in this folder);
 3. `npx wrangler login`: your browser opens and you approve. Nothing goes to anyone else's account;
 4. writes wrangler.toml from wrangler.toml.example with your site name (nothing else in it is anyone's);
 5. builds the site pages (build.py);
 6. deploys the Worker and its Durable Object to your account (`npx wrangler deploy`);
 7. sets three secrets: PUSH_TOKEN (random, made here), SITE_PASSWORD (the one you typed) and NTFY_TOPIC (random).
    A secret is passed on standard input, never on a command line;
 8. writes secret.json next to publisher.py: the publisher on this PC pushes to your site with it;
 9. tries one push (publisher.py --once), then prints the ntfy topic to subscribe to in the free ntfy app.

Running it again keeps your token and topic (they are read back from secret.json) and asks for the password again.
secret.json is private: it is git-ignored and never leaves this PC.
"""
from __future__ import annotations

import getpass
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import threading
from dataclasses import dataclass, field
from pathlib import Path

HERE = Path(__file__).resolve().parent
EXAMPLE = "wrangler.toml.example"
TOML = "wrangler.toml"
SECRET_FILE = "secret.json"
NAME_TOKEN = "__SITE_NAME__"
MIN_NODE = 20
NAME_RE = re.compile(r"^[a-z][a-z0-9-]{1,38}[a-z0-9]$")
URL_RE = re.compile(r"https://[a-z0-9][a-z0-9-]*(?:\.[a-z0-9-]+)*\.workers\.dev", re.I)
MIN_PASSWORD = 10
MAX_PASSWORD = 200                 # the Worker's /api/login refuses longer ones (counted in UTF-16 units, as JavaScript does)
SECRETS = ("PUSH_TOKEN", "SITE_PASSWORD", "NTFY_TOPIC")


class DeployError(Exception):
    """A plain-words reason the deploy stopped."""


@dataclass
class Step:
    id: str
    title: str
    kind: str = "run"                  # run | write | publisher_config | say
    cmd: list = field(default_factory=list)
    cwd: str = ""
    input_text: str = ""               # sent on standard input (a secret): never shown, never logged
    capture_url: bool = False          # read the site address out of this command's output
    optional: bool = False             # a failure is reported, not fatal
    path: str = ""                     # write / publisher_config: the file
    content: str = ""                  # write: its text

    def public(self) -> str:
        """One line for people to read. No secret, no file content."""
        if self.kind == "run":
            return f"{self.title}: {' '.join(self.cmd)}" + ("   (a secret is sent on standard input)" if self.input_text else "")
        if self.kind in ("write", "publisher_config"):
            return f"{self.title}: write {self.path}"
        return self.title


@dataclass
class Settings:
    name: str
    password: str
    token: str
    topic: str
    toml_text: str
    root: str = str(HERE)
    python: str = sys.executable
    windows: bool = os.name == "nt"


# ---------------------------------------------------------------- the pieces

def valid_name(name: str) -> str | None:
    """None when `name` can be a Worker name, else the reason."""
    if not NAME_RE.match(name or ""):
        return "Use 3 to 40 lower case letters, digits and hyphens, starting with a letter and not ending with a hyphen."
    if name in ("sui", "www", "api", "admin"):
        return "Choose a more particular name."
    return None


def valid_password(pw: str) -> str | None:
    if len(pw or "") < MIN_PASSWORD:
        return f"Use at least {MIN_PASSWORD} characters."
    if pw != pw.strip() or any(ord(c) < 32 for c in pw):
        return "No spaces at the ends and no control characters."
    if len(pw.encode("utf-16-le")) // 2 > MAX_PASSWORD:
        return f"Use at most {MAX_PASSWORD} characters (an emoji counts as two), or the site's sign-in refuses it."
    return None


def render_wrangler(example_text: str, name: str) -> str:
    """The example with your site name in it. Refuses a name that would not fit, and an example with no slot."""
    bad = valid_name(name)
    if bad:
        raise DeployError(bad)
    if NAME_TOKEN not in example_text:
        raise DeployError(f"{EXAMPLE} has no {NAME_TOKEN} to fill.")
    out = example_text.replace(NAME_TOKEN, name)
    left = re.findall(r"__[A-Z_]+__", out)
    if left:
        raise DeployError("The example still has a blank: " + ", ".join(sorted(set(left))))
    return out


def new_token() -> str:
    return secrets.token_urlsafe(32)


def new_topic() -> str:
    """A random ntfy topic: long enough that nobody guesses it (ntfy topics are public by name)."""
    return "agents-" + secrets.token_urlsafe(18).replace("_", "x")


def read_existing(root: Path) -> dict:
    try:
        d = json.loads((Path(root) / SECRET_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return d if isinstance(d, dict) else {}


def site_from_output(text: str) -> str:
    m = URL_RE.search(text or "")
    return m.group(0).lower() if m else ""


def publisher_config(url: str, token: str, topic: str, name: str) -> str:
    """secret.json: the publisher reads `url` and `token`; `ntfy_topic` and `name` are kept so a second run reuses them."""
    return json.dumps({"url": url, "token": token, "ntfy_topic": topic, "name": name}, indent=1) + "\n"


def npx(windows: bool) -> str:
    return "npx.cmd" if windows else "npx"


def npm(windows: bool) -> str:
    return "npm.cmd" if windows else "npm"


def build_plan(s: Settings) -> list[Step]:
    """Every step, in order, as data. Nothing runs here. Secrets sit in `input_text` of their own step only."""
    root = str(s.root)
    steps = [
        Step("tools", "Check that Node.js and npx are installed", kind="say"),
        Step("install", "Install Cloudflare's wrangler tool", cmd=[npm(s.windows), "install", "--no-audit", "--no-fund"], cwd=root),
        Step("login", "Sign in to your Cloudflare account (your browser opens)", cmd=[npx(s.windows), "wrangler", "login"], cwd=root),
        Step("whoami", "Check that the sign-in worked", cmd=[npx(s.windows), "wrangler", "whoami"], cwd=root),
        Step("toml", "Write your site's settings", kind="write", path=str(Path(root) / TOML), content=s.toml_text),
        Step("build", "Build the site pages", cmd=[s.python, "build.py"], cwd=root),
        Step("deploy", "Deploy the site to your account", cmd=[npx(s.windows), "wrangler", "deploy"], cwd=root, capture_url=True),
    ]
    for name, value in (("PUSH_TOKEN", s.token), ("SITE_PASSWORD", s.password), ("NTFY_TOPIC", s.topic)):
        steps.append(Step(f"secret-{name.lower().replace('_', '-')}", f"Set the secret {name}",
                          cmd=[npx(s.windows), "wrangler", "secret", "put", name], cwd=root, input_text=value + "\n"))
    steps += [
        Step("publisher", "Point the publisher on this PC at your site", kind="publisher_config", path=str(Path(root) / SECRET_FILE)),
        Step("push", "Send a first update from this PC", cmd=[s.python, "publisher.py", "--once"], cwd=root, optional=True),
        Step("done", "Show the address and the ntfy topic", kind="say"),
    ]
    return steps


def check_tools(which=shutil.which, run=subprocess.run, windows: bool = os.name == "nt") -> list[str]:
    """Problems with Node.js / npx (empty = fine). `which` and `run` are replaceable so a test needs neither."""
    out = []
    node = which("node")
    if not node:
        return ["Node.js is not installed. Install the LTS version from https://nodejs.org and run this again."]
    try:
        v = run([node, "--version"], capture_output=True, text=True, timeout=20).stdout.strip()
        major = int(v.lstrip("v").split(".")[0])
        if major < MIN_NODE:
            out.append(f"Node.js {v} is too old. Install version {MIN_NODE} or newer from https://nodejs.org.")
    except (OSError, ValueError, subprocess.SubprocessError):
        out.append("Could not read the Node.js version.")
    if not which(npx(windows)):
        out.append("npx was not found. It comes with Node.js: reinstall Node.js and open a new window.")
    return out


# ---------------------------------------------------------------- running

def tee(cmd, cwd, input_text="", echo=sys.stdout.write) -> tuple[int, str]:
    """Run a command, show its output as it comes (a prompt without a newline too) and keep it. -> (code, output)."""
    p = subprocess.Popen(cmd, cwd=cwd, stdin=subprocess.PIPE if input_text else None, stdout=subprocess.PIPE,
                         stderr=subprocess.STDOUT)
    seen = []

    def pump():
        while True:
            b = p.stdout.read1(256) if hasattr(p.stdout, "read1") else p.stdout.read(1)
            if not b:
                return
            t = b.decode("utf-8", "replace")
            seen.append(t)
            echo(t)
    th = threading.Thread(target=pump, daemon=True)
    th.start()
    if input_text:
        try:
            p.stdin.write(input_text.encode("utf-8"))
            p.stdin.close()
        except OSError:
            pass
    code = p.wait()
    th.join(5)
    return code, "".join(seen)


def execute(steps, *, runner=tee, write=None, say=print, ask=input, tools=check_tools, windows=os.name == "nt") -> dict:
    """Run the plan. `runner(cmd, cwd, input_text) -> (code, output)`; `write(path, text)`. Stops at the first failure
    unless the step is optional. -> {url, topic, token, name}."""
    write = write or (lambda p, t: Path(p).write_text(t, encoding="utf-8"))
    ctx = {"url": ""}
    for n, st in enumerate(steps, 1):
        say(f"[{n}/{len(steps)}] {st.title}")
        if st.id == "tools":
            bad = tools(windows=windows)
            if bad:
                raise DeployError(" ".join(bad))
        elif st.kind == "run":
            code, out = runner(st.cmd, st.cwd, st.input_text)
            if st.capture_url:
                ctx["url"] = site_from_output(out)
            if code != 0:
                if st.optional:
                    say(f"    That step did not work (code {code}). The site is deployed; you can run it again later.")
                    continue
                raise DeployError(f'"{st.title}" failed (code {code}). Nothing after it was done.')
        elif st.kind == "write":
            write(st.path, st.content)
        elif st.kind == "publisher_config":
            url = ctx["url"]
            while not url:
                url = site_from_output(ask("Paste your site's address (it ends in .workers.dev): ").strip())
            ctx["url"] = url
            write(st.path, st.content.replace("__URL__", url))
    return ctx


def make_settings(name: str, password: str, root: Path = HERE, **kw) -> Settings:
    """Everything the plan needs, with random secrets (an earlier secret.json's token and topic are reused)."""
    bad = valid_name(name) or valid_password(password)
    if bad:
        raise DeployError(bad)
    old = read_existing(root)
    toml = render_wrangler((Path(root) / EXAMPLE).read_text(encoding="utf-8"), name)
    return Settings(name=name, password=password, token=str(old.get("token") or new_token()),
                    topic=str(old.get("ntfy_topic") or new_topic()), toml_text=toml, root=str(root), **kw)


def finish_plan(s: Settings) -> list[Step]:
    """build_plan with the publisher file's content filled except the address (known only after the deploy)."""
    steps = build_plan(s)
    for st in steps:
        if st.kind == "publisher_config":
            st.content = publisher_config("__URL__", s.token, s.topic, s.name)
    return steps


def main(argv=None, *, ask=input, ask_secret=getpass.getpass, runner=tee, say=print, root: Path = HERE,
         tools=check_tools, windows: bool = os.name == "nt") -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if "-h" in argv or "--help" in argv:
        say((__doc__ or "").strip())
        return 0
    plan_only = "--plan" in argv
    name = argv[argv.index("--name") + 1] if "--name" in argv else ""
    try:
        old = read_existing(root)
        while not name or valid_name(name):
            if name:
                say(valid_name(name))
            if plan_only:
                name = "my-agents"
                break
            name = ask(f"A name for your site{' [' + old['name'] + ']' if old.get('name') else ''}: ").strip().lower() or str(old.get("name") or "")
        pw = "(hidden)" * 2
        if not plan_only:
            while True:
                pw = ask_secret("A password for the site (you type it again when you sign in on the site): ")
                bad = valid_password(pw)
                if bad:
                    say(bad)
                elif ask_secret("Type it again: ") != pw:
                    say("The two did not match.")
                else:
                    break
        s = make_settings(name, pw if not plan_only else "x" * MIN_PASSWORD, root, python=sys.executable, windows=windows)
        steps = finish_plan(s)
        if plan_only:
            for n, st in enumerate(steps, 1):
                say(f"{n}. {st.public()}")
            return 0
        problems = tools(windows=windows)
        if problems:
            say("\n".join(problems))
            return 1
        ctx = execute(steps, runner=runner, say=say, ask=ask, tools=tools, windows=windows)
    except DeployError as e:
        say(f"Stopped: {e}")
        return 1
    except KeyboardInterrupt:
        say("Stopped.")
        return 1
    except EOFError:                     # no terminal to type in (a pipe, a scheduled run)
        say("Stopped: it needs a site name and a password typed in a terminal. See --help, or --plan to only list the steps.")
        return 1
    say("")
    say(f"Your site: {ctx['url']}")
    say("Sign in on the site with the password you just typed.")
    say("For pings on your phone, install the free ntfy app and subscribe to this topic:")
    say(f"    {s.topic}")
    say("Keep the topic private: anyone who knows it can read your pings.")
    say("To keep the site updated, run publisher.py on this PC (install_publisher.ps1 starts it at every sign-in).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
