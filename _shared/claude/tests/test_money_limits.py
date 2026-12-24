"""What the budget must see (second look, 22 Dec 2026): an answer that came too late, the attempt a refusal fallback
replaced, an answer cut by the context window. A small server on this machine and fakes; no call leaves the computer."""
import json
import sys
import threading
import time
import types
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import anthropic  # noqa: E402
import claudekit  # noqa: E402
import test_opus56 as T  # noqa: E402

NS = types.SimpleNamespace


class Slow(unittest.TestCase):
    """The real SDK against a local server."""
    def setUp(self):
        self.hits, self.plan, self.lines = [], [], []
        test = self

        class H(BaseHTTPRequestHandler):
            def do_POST(self):
                self.rfile.read(int(self.headers["content-length"]))
                test.hits.append(1)
                wait, code = test.plan.pop(0) if test.plan else (0, 200)
                time.sleep(wait)
                body = json.dumps({"id": "m", "type": "message", "role": "assistant", "model": claudekit.SONNET,
                                   "stop_reason": "end_turn", "stop_sequence": None, "content": [{"type": "text", "text": "hi"}],
                                   "usage": {"input_tokens": 10, "output_tokens": 5}} if code == 200 else
                                  {"type": "error", "error": {"type": "overloaded_error", "message": "busy"}}).encode()
                try:
                    self.send_response(code)
                    self.send_header("content-type", "application/json")
                    self.send_header("content-length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                except OSError:
                    pass

            def log_message(self, *a):
                pass
        srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        env = {"ANTHROPIC_BASE_URL": f"http://127.0.0.1:{srv.server_port}", "NO_PROXY": "127.0.0.1", "no_proxy": "127.0.0.1"}
        for p in (mock.patch.dict("os.environ", env), mock.patch.object(claudekit, "key", lambda: "made-up"),
                  mock.patch.object(claudekit, "_client", None), mock.patch.object(claudekit, "caps", lambda: {}),
                  mock.patch.object(claudekit, "_budget_check", lambda *a: (None, a[3])),
                  mock.patch.object(claudekit, "_flow_tick", lambda *a: None),
                  mock.patch.object(claudekit, "log_usage", lambda *a, **k: self.lines.append((a, k)) or k.get("usd") or 0.0)):
            p.start()
            self.addCleanup(p.stop)

    def ask(self, model=None, **kw):
        return claudekit.request("equity", "t", "sys", "user" * 300, model=model or claudekit.SONNET, max_tokens=1000, **kw)

    def test_a_late_answer_is_counted_and_never_sent_again(self):
        for model in (claudekit.SONNET, claudekit.HAIKU):
            with self.subTest(model=model):
                self.hits.clear()
                self.lines.clear()
                self.plan = [(1.0, 200)] * 8
                rep = self.ask(model, timeout=0.3)
                self.assertIsNone(rep.data)
                self.assertEqual(len(self.hits), 1, "the same paid question was sent again")
                self.assertEqual(len(self.lines), 1, "the budget never saw it")
                self.assertGreaterEqual(rep.usd, claudekit.cost(model, 0, 1000))
                time.sleep(0.8)

    def test_a_busy_server_is_still_tried_again(self):
        self.plan = [(0, 529), (0, 529)]
        rep = self.ask()
        self.assertEqual((rep.data, len(self.hits), len(self.lines)), ("hi", 3, 1))

    def test_no_connection_costs_nothing(self):
        with mock.patch.dict("os.environ", {"ANTHROPIC_BASE_URL": "http://127.0.0.1:9"}):
            rep = self.ask(max_retries=0)
        self.assertEqual((rep.error, self.lines), ("no connection", []))


class Answers(unittest.TestCase):
    setUp, run_with = T.Opus56.setUp, T.Opus56.run_with

    def test_the_attempt_a_fallback_replaced_is_paid_for_too(self):
        r = T.reply("claude-opus-4-8")
        e = dict(cache_read_input_tokens=0, cache_creation_input_tokens=0)
        r.usage.iterations = [NS(type="message", model=claudekit.OPUS, input_tokens=2000, output_tokens=700, **e),
                              NS(type="fallback_message", model="claude-opus-4-8", input_tokens=10, output_tokens=5, **e)]
        rep, _ = self.run_with([r], T.SCHEMA, model=claudekit.OPUS)
        self.assertEqual(rep.data, {"a": "x"})
        want = claudekit.cost(claudekit.OPUS, 2000, 700) + claudekit.cost("claude-opus-4-8", 10, 5)
        self.assertAlmostEqual(sum(k["usd"] for _, k in self.lines), want)

    def test_search_rounds_are_not_counted_twice(self):
        r = T.reply(claudekit.OPUS)
        e = dict(cache_read_input_tokens=0, cache_creation_input_tokens=0, output_tokens=2)
        r.usage.iterations = [NS(type="message", model=claudekit.OPUS, input_tokens=5, **e)] * 2
        self.run_with([r], T.SCHEMA, model=claudekit.OPUS)
        self.assertAlmostEqual(sum(k["usd"] for _, k in self.lines), claudekit.cost(claudekit.OPUS, 10, 5))

    def test_an_answer_cut_by_the_context_window_is_not_an_answer(self):
        rep, _ = self.run_with([T.reply(claudekit.SONNET, "model_context_window_exceeded", "half a sen")], model=claudekit.SONNET)
        self.assertIsNone(rep.data)
        self.assertIn("cut", rep.error)


if __name__ == "__main__":
    unittest.main()
