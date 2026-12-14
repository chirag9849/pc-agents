"""A 400 naming sites the search cannot read: drop them, try once more, remember (13 Dec 2026). Fakes only."""
import sys
import types
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import anthropic  # noqa: E402
import httpx  # noqa: E402
import claudekit  # noqa: E402

MSG = ("The following domains are not accessible to our user agent: "
       "['economictimes.indiatimes.com', 'bad.example']")


def _err(msg=MSG, status=400):
    req = httpx.Request("POST", "https://api.example/v1/messages")
    return anthropic.BadRequestError(msg, response=httpx.Response(status, request=req), body=None)


def _ok():
    u = types.SimpleNamespace(input_tokens=10, output_tokens=5, cache_read_input_tokens=0,
                              cache_creation_input_tokens=0,
                              server_tool_use=types.SimpleNamespace(web_search_requests=1))
    blk = types.SimpleNamespace(type="text", text="answer", citations=None)
    return types.SimpleNamespace(usage=u, model=claudekit.SONNET, stop_reason="end_turn", content=[blk])


class FakeClient:
    def __init__(self, answers):
        self.answers, self.seen = list(answers), []
        self.beta = types.SimpleNamespace(messages=types.SimpleNamespace(create=self.create))

    def with_options(self, **_):
        return self

    def create(self, **kw):
        self.seen.append([d for d in kw["tools"][0].get("allowed_domains", [])])
        a = self.answers.pop(0)
        if isinstance(a, Exception):
            raise a
        return a


class BlockedDomains(unittest.TestCase):
    def setUp(self):
        claudekit._UNREACHABLE.clear()
        for name, val in (("caps", lambda: {}), ("_budget_check", lambda *a: (None, a[3])),
                          ("log_usage", lambda *a, **k: 0.0), ("_flow_tick", lambda *a: None)):
            p = mock.patch.object(claudekit, name, val)
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(claudekit._UNREACHABLE.clear)

    def run_with(self, answers, domains):
        fake = FakeClient(answers)
        with mock.patch.object(claudekit, "client", return_value=fake):
            rep = claudekit.request("equity_assets", "asset_research", "s", "u", model=claudekit.SONNET,
                                    web_search=3, allowed_domains=domains)
        return rep, fake

    def test_parse(self):
        self.assertEqual(claudekit.refused_domains(MSG), ["economictimes.indiatimes.com", "bad.example"])
        self.assertEqual(claudekit.refused_domains("API 400: something else"), [])
        self.assertEqual(claudekit.refused_domains("not accessible to our user agent: ['economi"), [])

    def test_drop_retry_and_remember(self):
        rep, fake = self.run_with([_err(), _ok()], ["reuters.com", "economictimes.indiatimes.com", "bad.example"])
        self.assertIsNone(rep.error)
        self.assertEqual(rep.data, "answer")
        self.assertEqual(fake.seen[1], ["reuters.com"])
        rep, fake = self.run_with([_ok()], ["reuters.com", "economictimes.indiatimes.com"])
        self.assertEqual(fake.seen[0], ["reuters.com"])

    def test_only_one_domain_retry(self):
        rep, fake = self.run_with([_err(), _err("... not accessible to our user agent: ['reuters.com']")],
                                  ["reuters.com", "economictimes.indiatimes.com", "ft.com"])
        self.assertIsNotNone(rep.error)
        self.assertEqual(len(fake.seen), 2)

    def test_all_refused_never_opens_the_web(self):
        rep, fake = self.run_with([_err()], ["economictimes.indiatimes.com", "bad.example"])
        self.assertEqual(rep.error, "no reachable trusted site")
        self.assertEqual(len(fake.seen), 1)
        rep, fake = self.run_with([], ["bad.example"])
        self.assertEqual(rep.error, "no reachable trusted site")
        self.assertEqual(fake.seen, [])

    def test_other_400_not_retried(self):
        rep, fake = self.run_with([_err("API 400: invalid request")], ["reuters.com"])
        self.assertTrue(rep.error.startswith("API 400"))
        self.assertEqual(len(fake.seen), 1)


if __name__ == "__main__":
    unittest.main()
