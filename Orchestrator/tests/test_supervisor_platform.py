"""The supervisor off Windows (2026-12-02 review): _ps() passed creationflags=CREATE_NO_WINDOW, which Python refuses on
macOS and Linux (ValueError), so every cycle stopped before any agent was checked and the homepage's Health line showed
every agent as down, running or not. Off Windows there is no Task Scheduler: the health checks must still run.
Fakes only: no PowerShell, no network, no real state file, no ledger line.
"""
import sys
import types
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from orchestrator import supervisor  # noqa: E402

AGENT = {"id": "guardian", "num": 1, "short": "Guardian", "folder": "x", "port": 8781, "start_args": "-m guardian run",
         "name": "Guardian"}


class OffWindows(unittest.TestCase):
    def setUp(self):
        tmp = Path(tempfile.mkdtemp())
        never = mock.Mock(side_effect=AssertionError("no PowerShell off Windows"))
        self.p = [mock.patch("orchestrator.supervisor.os", types.SimpleNamespace(name="posix"), create=True),
                  mock.patch.object(supervisor.subprocess, "run", never),
                  mock.patch.object(supervisor, "STATE", tmp / "supervisor.json"),
                  mock.patch.object(supervisor, "discover", return_value={"guardian": dict(AGENT)}),
                  mock.patch.object(supervisor, "probe", return_value=(True, {"ok": True, "uptime_s": 5}, "")),
                  mock.patch.object(supervisor.ledger, "record")]
        for p in self.p:
            p.start()

    def tearDown(self):
        for p in self.p:
            p.stop()

    def test_task_states_is_empty_not_an_error(self):
        self.assertEqual(supervisor.task_states(), {})

    def test_a_cycle_checks_the_agents(self):
        sup = supervisor.Supervisor(send=lambda *a: "line", site=lambda: {"last_push": None})
        sup.cycle()
        self.assertIsNone(sup.last_error)
        g = sup.s["agents"]["guardian"]
        self.assertTrue(g["up"])
        self.assertIsNone(g["task"])
        self.assertTrue(supervisor.summary()["agents"][0]["up"] if supervisor.present_agents().get("guardian") else True)


class SiteAddress(unittest.TestCase):
    """With a stand-in PAGE (the public copy) the site check probes the site this PC publishes to (secret.json),
    never the stand-in address. A real PAGE (the owner's install) keeps its fixed SITE_HEALTH check."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.seen = []
        self.p = [mock.patch.object(supervisor, "SECRET", self.tmp / "secret.json"),
                  mock.patch.object(supervisor, "STATE", self.tmp / "supervisor.json"),
                  mock.patch.object(supervisor, "discover", return_value={}),
                  mock.patch.object(supervisor, "_get", side_effect=self.fake_get),
                  mock.patch.object(supervisor, "PAGE", "https://your-site.example/"),
                  mock.patch.object(supervisor.ledger, "record")]
        for p in self.p:
            p.start()

    def tearDown(self):
        for p in self.p:
            p.stop()

    def fake_get(self, url, timeout=10):
        self.seen.append(url)
        return {"last_push": None}

    def secret(self, url):
        (self.tmp / "secret.json").write_text('{"url": "%s", "token": "t"}' % url, encoding="utf-8")

    def test_probes_the_url_in_secret_json(self):
        self.secret("https://friend-agents.someone.workers.dev/")
        sup = supervisor.Supervisor(send=lambda *a: "line", tasks=lambda: {})
        sup.check_publisher()
        self.assertEqual(self.seen, ["https://friend-agents.someone.workers.dev/api/health"])
        self.assertTrue(sup.s["publisher"]["site_ok"])

    def test_no_site_means_no_check_and_no_error(self):
        sup = supervisor.Supervisor(send=lambda *a: "line", tasks=lambda: {})
        sup.check_publisher()
        self.assertEqual(self.seen, [])
        self.assertIsNone(sup.s["publisher"]["site_ok"])
        self.assertEqual(sup.s["publisher"]["error"], "")
        self.assertNotIn("publisher", sup.s["incidents"])

    def test_alert_link_is_the_sites_own_page_when_page_is_a_stand_in(self):
        self.secret("https://friend-agents.someone.workers.dev")
        with mock.patch.object(supervisor, "PAGE", "https://your-site.example/"):
            self.assertEqual(supervisor.page_link(), "https://friend-agents.someone.workers.dev/")
        with mock.patch.object(supervisor, "PAGE", "https://owner.pages.dev/"):
            self.assertEqual(supervisor.page_link(), "https://owner.pages.dev/")

    def test_a_real_page_keeps_its_fixed_health_check(self):
        # The owner's install (a real PAGE) probes SITE_HEALTH as before, with or without secret.json.
        with mock.patch.object(supervisor, "PAGE", "https://owner.pages.dev/"), \
                mock.patch.object(supervisor, "SITE_HEALTH", "https://owner.pages.dev/api/health"):
            self.assertEqual(supervisor.site_urls(), ("https://owner.pages.dev/api/health", "https://owner.pages.dev/"))
            self.secret("https://other.workers.dev")
            sup = supervisor.Supervisor(send=lambda *a: "line", tasks=lambda: {})
            sup.check_publisher()
            self.assertEqual(self.seen, ["https://owner.pages.dev/api/health"])
            self.assertEqual(supervisor.page_link(), "https://owner.pages.dev/")

    def test_a_broken_secret_file_is_no_site(self):
        (self.tmp / "secret.json").write_text("{not json", encoding="utf-8")
        self.assertIsNone(supervisor.site_urls())
        self.secret("http://plain.example")
        self.assertIsNone(supervisor.site_urls())


if __name__ == "__main__":
    unittest.main()
