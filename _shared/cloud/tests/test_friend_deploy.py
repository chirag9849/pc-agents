"""deploy_friend.py: the friend's one-command deploy. Every test builds the PLAN (a list of steps) or runs it with a
fake runner: nothing is deployed, no command runs, no network.

    python -m unittest _shared/cloud/tests/test_friend_deploy.py     (from Sub-Agents/)
"""
from __future__ import annotations

import json
import re
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
CLOUD = HERE.parent
sys.path.insert(0, str(CLOUD))
import deploy_friend as df  # noqa: E402

EXAMPLE = (CLOUD / df.EXAMPLE).read_text(encoding="utf-8")
PASSWORD = "correct horse battery"


def settings(**kw):
    base = dict(name="my-agents", password=PASSWORD, token="tok-" + "a" * 40, topic="agents-topic-xyz",
                toml_text=df.render_wrangler(EXAMPLE, "my-agents"), root="/x/cloud", python="py", windows=True)
    base.update(kw)
    return df.Settings(**base)


class Names(unittest.TestCase):
    def test_good_and_bad_site_names(self):
        for ok in ("my-agents", "abc", "testfriend-sui-2"):
            self.assertIsNone(df.valid_name(ok), ok)
        for bad in ("", "ab", "My-Agents", "1abc", "abc-", "has space", "a" * 41, "my agents!", "www"):
            self.assertIsNotNone(df.valid_name(bad), bad)

    def test_password_rules(self):
        self.assertIsNone(df.valid_password(PASSWORD))
        for bad in ("short", " leading-space-1", "x" * 12 + "\n"):
            self.assertIsNotNone(df.valid_password(bad), repr(bad))
        # the Worker's /api/login refuses a password over 200 UTF-16 units: such a site could never be signed in to
        self.assertIsNone(df.valid_password("a" * 200))
        self.assertIsNone(df.valid_password("\U0001F511" * 100))
        for bad in ("a" * 201, "\U0001F511" * 101):
            self.assertIsNotNone(df.valid_password(bad), len(bad))


class Toml(unittest.TestCase):
    def test_the_example_has_one_slot_and_no_owner_values(self):
        self.assertIn(f'name = "{df.NAME_TOKEN}"', EXAMPLE)
        self.assertNotRegex(EXAMPLE, r"workers\.dev/|pages\.dev|\[vars\]")

    def test_fill(self):
        out = df.render_wrangler(EXAMPLE, "my-agents")
        self.assertIn('name = "my-agents"', out)
        self.assertNotIn("__", out)
        self.assertIn('class_name = "Hub"', out)

    def test_a_bad_name_or_a_broken_example_is_refused(self):
        with self.assertRaises(df.DeployError):
            df.render_wrangler(EXAMPLE, "Bad Name")
        with self.assertRaises(df.DeployError):
            df.render_wrangler("name = 'x'", "my-agents")
        with self.assertRaises(df.DeployError):
            df.render_wrangler(EXAMPLE + "\nother = '__OTHER__'", "my-agents")

    def test_the_filled_toml_parses(self):
        import tomllib
        t = tomllib.loads(df.render_wrangler(EXAMPLE, "my-agents"))
        self.assertEqual(t["name"], "my-agents")
        self.assertEqual(t["durable_objects"]["bindings"][0]["class_name"], "Hub")
        self.assertNotIn("vars", t)


class Plan(unittest.TestCase):
    def setUp(self):
        self.steps = df.build_plan(settings())
        self.ids = [s.id for s in self.steps]

    def test_the_order(self):
        self.assertEqual(self.ids, ["tools", "install", "login", "whoami", "toml", "build", "deploy", "secret-push-token",
                                    "secret-site-password", "secret-ntfy-topic", "publisher", "push", "done"])

    def test_login_is_wrangler_login_and_deploy_comes_after_the_toml_and_build(self):
        by = {s.id: s for s in self.steps}
        self.assertEqual(by["login"].cmd, ["npx.cmd", "wrangler", "login"])
        self.assertEqual(by["deploy"].cmd, ["npx.cmd", "wrangler", "deploy"])
        self.assertLess(self.ids.index("toml"), self.ids.index("build"))
        self.assertLess(self.ids.index("build"), self.ids.index("deploy"))
        self.assertLess(self.ids.index("login"), self.ids.index("deploy"))
        self.assertLess(self.ids.index("deploy"), self.ids.index("secret-push-token"))

    def test_unix_names_off_windows(self):
        steps = df.build_plan(settings(windows=False))
        self.assertEqual({s.cmd[0] for s in steps if s.id in ("login", "deploy")}, {"npx"})

    def test_secrets_go_on_stdin_never_on_a_command_line(self):
        s = settings()
        for st in self.steps:
            for word in st.cmd:
                for secret in (s.password, s.token, s.topic):
                    self.assertNotIn(secret, word, st.id)
        sec = {st.id: st for st in self.steps if st.id.startswith("secret-")}
        self.assertEqual(sec["secret-push-token"].cmd[-1], "PUSH_TOKEN")
        self.assertEqual(sec["secret-push-token"].input_text, s.token + "\n")
        self.assertEqual(sec["secret-site-password"].input_text, PASSWORD + "\n")
        self.assertEqual(sec["secret-ntfy-topic"].input_text, "agents-topic-xyz\n")

    def test_the_printed_plan_hides_every_secret(self):
        s = settings()
        shown = "\n".join(st.public() for st in self.steps)
        for secret in (s.password, s.token, s.topic):
            self.assertNotIn(secret, shown)
        self.assertIn("standard input", shown)

    def test_only_the_three_secrets_are_set(self):
        names = [st.cmd[-1] for st in self.steps if st.id.startswith("secret-")]
        self.assertEqual(names, list(df.SECRETS))

    def test_the_first_push_is_optional_and_nothing_else_is(self):
        self.assertEqual([st.id for st in self.steps if st.optional], ["push"])

    def test_deploy_reads_the_address(self):
        self.assertEqual([st.id for st in self.steps if st.capture_url], ["deploy"])

    def test_every_step_has_a_title(self):
        self.assertTrue(all(st.title for st in self.steps))


class Pieces(unittest.TestCase):
    def test_tokens_and_topics_are_random_and_long(self):
        self.assertNotEqual(df.new_token(), df.new_token())
        self.assertGreaterEqual(len(df.new_token()), 40)
        t = df.new_topic()
        self.assertRegex(t, r"^agents-[A-Za-z0-9_-]{20,}$")
        self.assertNotIn("_", t)
        self.assertNotEqual(t, df.new_topic())

    def test_site_address_from_wrangler_output(self):
        out = "Uploaded my-agents (3 sec)\nDeployed my-agents triggers\n  https://my-agents.testfriend-dev.workers.dev\nDone"
        self.assertEqual(df.site_from_output(out), "https://my-agents.testfriend-dev.workers.dev")
        self.assertEqual(df.site_from_output("nothing here"), "")

    def test_publisher_config_is_what_publisher_py_reads(self):
        d = json.loads(df.publisher_config("https://x.example.workers.dev", "tok", "topic-1", "my-agents"))
        self.assertEqual((d["url"], d["token"]), ("https://x.example.workers.dev", "tok"))
        self.assertEqual(d["ntfy_topic"], "topic-1")

    def test_node_check(self):
        ran = lambda cmd, **kw: type("R", (), {"stdout": "v22.1.0\n"})()
        old = lambda cmd, **kw: type("R", (), {"stdout": "v16.0.0\n"})()
        have = lambda name: "/bin/" + name
        self.assertEqual(df.check_tools(which=have, run=ran, windows=False), [])
        self.assertTrue(any("too old" in p for p in df.check_tools(which=have, run=old, windows=False)))
        self.assertTrue(any("not installed" in p for p in df.check_tools(which=lambda n: None, run=ran, windows=False)))
        only_node = lambda n: "/bin/node" if n == "node" else None
        self.assertTrue(any("npx" in p for p in df.check_tools(which=only_node, run=ran, windows=False)))

    def test_make_settings_reuses_an_old_token_and_topic(self):
        with tempfile.TemporaryDirectory() as t:
            root = Path(t)
            (root / df.EXAMPLE).write_text(EXAMPLE, encoding="utf-8")
            first = df.make_settings("my-agents", PASSWORD, root)
            (root / df.SECRET_FILE).write_text(df.publisher_config("https://x.workers.dev", first.token, first.topic, "my-agents"))
            again = df.make_settings("my-agents", PASSWORD, root)
            self.assertEqual((again.token, again.topic), (first.token, first.topic))
            with self.assertRaises(df.DeployError):
                df.make_settings("my-agents", "short", root)


class Run(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / df.EXAMPLE).write_text(EXAMPLE, encoding="utf-8")
        self.calls, self.said = [], []

    def tearDown(self):
        self.tmp.cleanup()

    def runner(self, fail=None, url="https://my-agents.testfriend.workers.dev"):
        def run(cmd, cwd, input_text=""):
            self.calls.append((list(cmd), input_text))
            if fail and fail in " ".join(cmd):
                return 1, "boom"
            return 0, f"Deployed\n {url}\n" if cmd[-1] == "deploy" else "ok"
        return run

    def main(self, argv, **kw):
        secrets_in = iter([PASSWORD, PASSWORD])
        problems = kw.pop("problems", [])
        return df.main(argv, ask=lambda p="": "", ask_secret=lambda p="": next(secrets_in), runner=kw.pop("runner", self.runner()),
                       say=self.said.append, root=self.root, tools=lambda windows=False: problems, windows=True)

    def test_a_full_run_in_order_and_writes_the_files(self):
        self.assertEqual(self.main(["--name", "my-agents"]), 0)
        self.assertEqual([" ".join(c[0][:3]) for c in self.calls][:3], ["npm.cmd install --no-audit", "npx.cmd wrangler login", "npx.cmd wrangler whoami"])
        order = [" ".join(c[0]) for c in self.calls]
        self.assertLess(order.index("npx.cmd wrangler deploy"), order.index("npx.cmd wrangler secret put PUSH_TOKEN"))
        self.assertTrue((self.root / "wrangler.toml").read_text(encoding="utf-8").count('name = "my-agents"') == 1)
        cfg = json.loads((self.root / df.SECRET_FILE).read_text(encoding="utf-8"))
        self.assertEqual(cfg["url"], "https://my-agents.testfriend.workers.dev")
        self.assertGreaterEqual(len(cfg["token"]), 40)
        out = "\n".join(self.said)
        self.assertIn(cfg["ntfy_topic"], out)                       # the topic is printed for the ntfy app
        self.assertIn("https://my-agents.testfriend.workers.dev", out)
        self.assertNotIn(cfg["token"], out)
        self.assertNotIn(PASSWORD, out)

    def test_the_secrets_sent_are_the_ones_written_locally(self):
        self.main(["--name", "my-agents"])
        cfg = json.loads((self.root / df.SECRET_FILE).read_text(encoding="utf-8"))
        sent = {c[0][-1]: c[1] for c in self.calls if c[1]}
        self.assertEqual(sent["PUSH_TOKEN"], cfg["token"] + "\n")
        self.assertEqual(sent["NTFY_TOPIC"], cfg["ntfy_topic"] + "\n")
        self.assertEqual(sent["SITE_PASSWORD"], PASSWORD + "\n")

    def test_plan_only_runs_nothing_and_writes_nothing(self):
        self.assertEqual(df.main(["--plan", "--name", "my-agents"], say=self.said.append, root=self.root, runner=self.runner()), 0)
        self.assertEqual(self.calls, [])
        self.assertFalse((self.root / "wrangler.toml").exists())
        self.assertFalse((self.root / df.SECRET_FILE).exists())
        self.assertEqual(len(self.said), 13)

    def test_help_prints_the_usage_and_runs_nothing(self):
        self.assertEqual(df.main(["--help"], say=self.said.append, root=self.root, runner=self.runner()), 0)
        self.assertIn("deploy_friend.py --plan", self.said[0])
        self.assertEqual(self.calls, [])

    def test_no_terminal_stops_with_a_message_not_a_traceback(self):
        def eof(_p=""):
            raise EOFError
        self.assertEqual(df.main([], ask=eof, ask_secret=eof, say=self.said.append, root=self.root, runner=self.runner()), 1)
        self.assertIn("typed in a terminal", self.said[-1])
        self.assertEqual(self.calls, [])

    def test_a_failing_step_stops_the_run_and_says_which(self):
        self.assertEqual(self.main(["--name", "my-agents"], runner=self.runner(fail="wrangler login")), 1)
        self.assertEqual(len(self.calls), 2)                         # install, then login: nothing after it
        self.assertIn("Sign in to your Cloudflare account", self.said[-1])
        self.assertFalse((self.root / df.SECRET_FILE).exists())

    def test_a_failed_first_push_is_not_fatal(self):
        self.assertEqual(self.main(["--name", "my-agents"], runner=self.runner(fail="publisher.py")), 0)

    def test_missing_node_stops_before_anything_runs(self):
        self.assertEqual(self.main(["--name", "my-agents"], problems=["Node.js is not installed."]), 1)
        self.assertEqual(self.calls, [])

    def test_no_address_in_the_output_asks_for_it(self):
        asked = []
        def ask(p=""):
            asked.append(p)
            return "https://my-agents.testfriend.workers.dev"
        secrets_in = iter([PASSWORD, PASSWORD])
        code = df.main(["--name", "my-agents"], ask=ask, ask_secret=lambda p="": next(secrets_in), runner=self.runner(url=""),
                       say=self.said.append, root=self.root, tools=lambda windows=False: [], windows=True)
        self.assertEqual(code, 0)
        self.assertTrue(asked)

    def test_a_bad_name_is_refused_with_the_reason(self):
        names = iter(["Bad Name", "good-name"])
        secrets_in = iter([PASSWORD, PASSWORD])
        df.main([], ask=lambda p="": next(names), ask_secret=lambda p="": next(secrets_in), runner=self.runner(),
                say=self.said.append, root=self.root, tools=lambda windows=False: [], windows=True)
        self.assertTrue(any("lower case" in s for s in self.said))
        self.assertIn('name = "good-name"', (self.root / "wrangler.toml").read_text(encoding="utf-8"))

    def test_the_two_passwords_must_match(self):
        secrets_in = iter(["first-password-1", "other-password-2", PASSWORD, PASSWORD])
        code = df.main(["--name", "my-agents"], ask=lambda p="": "", ask_secret=lambda p="": next(secrets_in), runner=self.runner(),
                       say=self.said.append, root=self.root, tools=lambda windows=False: [], windows=True)
        self.assertEqual(code, 0)
        self.assertIn("did not match", "\n".join(self.said))


class Docs(unittest.TestCase):
    def test_the_header_describes_the_same_steps_as_the_plan(self):
        doc = df.__doc__
        for word in ("wrangler login", "PUSH_TOKEN", "SITE_PASSWORD", "NTFY_TOPIC", "secret.json", "publisher.py"):
            self.assertIn(word, doc)
        self.assertNotRegex(doc, "[–—]")


if __name__ == "__main__":
    unittest.main()
