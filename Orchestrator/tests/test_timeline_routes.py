"""The homepage's timeline routes (2026-12-04). Owner-only: the link is in /api/overview (the PC page) and never in
/api/state (which the publisher mirrors to the site). Fakes only: a made-up overview, a fake timeline answer, a server
on a free port of 127.0.0.1. No real index, ledger or settings file is read.
"""
import json
import sys
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from orchestrator import server  # noqa: E402


class Routes(unittest.TestCase):
    def setUp(self):
        self.on = True
        fake_web = mock.Mock()
        fake_web.answer = mock.Mock(return_value=(200, {"events": 7, "sources": {"agents.ledger": {}}}))
        fake_web.PAGE = Path(__file__)                       # any real file stands in for the page
        self.web = fake_web
        for p in (mock.patch.object(server, "timeline_on", lambda: self.on),
                  mock.patch.object(server, "tl_web", fake_web),
                  mock.patch.object(server.CACHE, "get", return_value={"agents": [], "made_up": True})):
            p.start()
            self.addCleanup(p.stop)
        srv = ThreadingHTTPServer(("127.0.0.1", 0), server.H)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        self.base = f"http://127.0.0.1:{srv.server_address[1]}"

    def get(self, path):
        try:
            with urllib.request.urlopen(self.base + path, timeout=5) as r:
                return r.status, r.read()
        except urllib.error.HTTPError as e:
            return e.code, e.read()

    def test_link_only_in_the_pc_overview(self):
        code, body = self.get("/api/overview")
        self.assertEqual((code, json.loads(body)["timeline"]), (200, "/timeline/"))
        code, body = self.get("/api/state")
        self.assertEqual(code, 200)
        self.assertNotIn("timeline", json.loads(body))

    def test_page_and_api_while_on(self):
        code, body = self.get("/timeline/")
        self.assertEqual(code, 200)
        self.assertEqual(body, Path(__file__).read_bytes())
        code, body = self.get("/api/timeline/status")
        self.assertEqual((code, json.loads(body)["events"]), (200, 7))
        self.web.answer.assert_called_with("/api/timeline/status", {})

    def test_off_means_no_link_no_page_no_api(self):
        self.on = False
        self.assertNotIn("timeline", json.loads(self.get("/api/overview")[1]))
        self.assertEqual(self.get("/timeline/")[0], 404)
        self.assertEqual(self.get("/api/timeline/day")[0], 404)
        self.web.answer.assert_not_called()

    # ---- the day's count per other app (the timeline's appfeed): numbers and fixed words only

    APPS = {"day": "2026-12-04", "apps": [{"id": "app_one", "name": "App One", "kind": "made_up", "n": 12,
                                           "counts": {"things": 12}, "label": "did 12 things"}]}

    def test_app_counts_ride_in_both_answers_and_the_site_copy_is_asked_for_as_such(self):
        self.web.apps_today = mock.Mock(return_value=self.APPS)
        self.assertEqual(json.loads(self.get("/api/overview")[1])["apps_today"], self.APPS)
        self.web.apps_today.assert_called_with(site=False)          # the PC's own homepage
        self.assertEqual(json.loads(self.get("/api/state?apps=1")[1])["apps_today"], self.APPS)
        self.web.apps_today.assert_called_with(site=True)           # the copy the publisher mirrors

    def test_a_publisher_that_does_not_ask_never_gets_the_counts(self):
        """An older publisher has no visitor rule for the block: it asks for plain /api/state and must not get it."""
        self.web.apps_today = mock.Mock(return_value=self.APPS)
        for path in ("/api/state", "/api/state?apps=0", "/api/state?apps=", "/api/state?agent=orchestrator"):
            code, body = self.get(path)
            self.assertEqual(code, 200)
            self.assertNotIn("apps_today", json.loads(body), path)
        self.web.apps_today.assert_not_called()

    def test_no_app_counts_means_the_answer_is_as_before(self):
        for nothing in (None, {}, {"day": "2026-12-04", "apps": []}, "words", mock.Mock()):
            self.web.apps_today = mock.Mock(return_value=nothing)
            for path in ("/api/overview", "/api/state?apps=1"):
                code, body = self.get(path)
                self.assertEqual(code, 200)
                self.assertNotIn("apps_today", json.loads(body))

    def test_a_failing_app_reader_never_costs_the_homepage_its_answer(self):
        self.web.apps_today = mock.Mock(side_effect=RuntimeError("boom"))
        code, body = self.get("/api/overview")
        self.assertEqual((code, json.loads(body)["timeline"]), (200, "/timeline/"))
        self.assertNotIn("apps_today", json.loads(body))

    def test_off_means_the_other_apps_are_not_even_asked(self):
        self.on = False
        self.web.apps_today = mock.Mock(return_value=self.APPS)
        for path in ("/api/overview", "/api/state?apps=1"):
            self.assertNotIn("apps_today", json.loads(self.get(path)[1]))
        self.web.apps_today.assert_not_called()

    def test_other_sites_are_refused(self):
        for headers in ({"Origin": "https://evil.example"}, {"Host": "rebind.example"}):
            req = urllib.request.Request(self.base + "/api/timeline/status", headers=headers)
            with self.assertRaises(urllib.error.HTTPError) as e:
                urllib.request.urlopen(req, timeout=5)
            self.assertEqual(e.exception.code, 403)
        self.web.answer.assert_not_called()


class Guarded(unittest.TestCase):
    def test_timeline_on_is_false_when_the_package_is_missing(self):
        real = server.timeline_on
        with mock.patch.object(server, "tl_web", None), mock.patch.object(server, "tl_config", None):
            self.assertFalse(real())
            self.assertIsNone(server.apps_today(site=False))        # and no app counts either


if __name__ == "__main__":
    unittest.main()
