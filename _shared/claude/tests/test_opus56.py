"""Opus 5.6 / Sonnet 5.6 request shapes and answers (22 Dec 2026). Fakes only, no call leaves the computer."""
import sys
import types
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import claudekit  # noqa: E402

NS = types.SimpleNamespace
SCHEMA = {"type": "object", "properties": {"a": {"type": "string"}}, "required": ["a"], "additionalProperties": False}


def reply(model, stop="end_turn", text='{"a": "x"}', searches=0, **extra):
    u = NS(input_tokens=10, output_tokens=5, cache_read_input_tokens=0, cache_creation_input_tokens=0,
           server_tool_use=NS(web_search_requests=searches))
    return NS(usage=u, model=model, stop_reason=stop,
              content=[NS(type="thinking", thinking="", signature="s"), NS(type="text", text=text)], **extra)


class Opus56(unittest.TestCase):
    def setUp(self):
        self.lines = []
        for name, val in (("caps", lambda: {}), ("_budget_check", lambda *a: (None, a[3])),
                          ("log_usage", lambda *a, **k: self.lines.append((a, k)) or 0.01), ("_flow_tick", lambda *a: None)):
            p = mock.patch.object(claudekit, name, val)
            p.start()
            self.addCleanup(p.stop)

    def run_with(self, answers, schema=None, **kw):
        sent, left = [], list(answers)

        def create(**k):
            sent.append(k)
            return left.pop(0)
        fake = NS(beta=NS(messages=NS(create=create)))
        with mock.patch.object(claudekit, "client", return_value=fake):
            return claudekit.request("equity", "t", "sys", "user", schema, **kw), sent

    def test_ids_prices_and_old_rows(self):
        self.assertEqual((claudekit.OPUS, claudekit.SONNET, claudekit.HAIKU),
                         ("claude-opus-5-6", "claude-sonnet-5-6", "claude-haiku-5-5"))
        for new, old in ((claudekit.OPUS, "claude-opus-5-5"), (claudekit.SONNET, "claude-sonnet-5-5")):
            self.assertEqual(claudekit.PRICE[new], claudekit.PRICE[old])
            self.assertIs(claudekit._price(new + "-20261222"), claudekit.PRICE[new])     # never the 5 row
        self.assertEqual(claudekit.PRICE[claudekit.OPUS], (4.0, 20.0, 0.20, 5.0))
        self.assertEqual(claudekit.PRICE[claudekit.SONNET], (2.0, 10.0, 0.10, 2.5))

    def test_request_shape(self):
        for model in (claudekit.OPUS, claudekit.SONNET):
            rep, sent = self.run_with([reply(model)], SCHEMA, model=model)
            self.assertEqual(rep.data, {"a": "x"})
            self.assertEqual(sent[0]["output_config"]["effort"], "low")
            for k in ("thinking", "tool_choice", "temperature", "top_p", "top_k", "speed"):
                self.assertNotIn(k, sent[0])
            self.assertEqual("fallbacks" in sent[0], model == claudekit.OPUS)

    def test_an_answer_that_missed_its_schema_is_never_read(self):
        rep, sent = self.run_with([reply(claudekit.SONNET, "schema_enforcement_failed")], SCHEMA, model=claudekit.SONNET)
        self.assertIsNone(rep.data)
        self.assertIn("schema", rep.error)
        self.assertEqual((len(sent), len(self.lines)), (1, 1))                           # billed once, logged, not resent

    def test_resumed_search_keeps_history_and_the_limit(self):
        a = reply(claudekit.OPUS, "pause_turn", "one", searches=1, container=NS(id="box1"))
        b = reply(claudekit.OPUS, "pause_turn", "two", searches=1)
        rep, sent = self.run_with([a, b, reply(claudekit.OPUS, text="done")], model=claudekit.OPUS, web_search=3)
        self.assertEqual(rep.data, "onetwodone")
        self.assertEqual([s["tools"][0]["max_uses"] for s in sent], [3, 2, 1])
        self.assertEqual([len(s["messages"]) for s in sent], [1, 2, 3])
        for prev, cur in zip(sent, sent[1:]):                                            # append-only
            self.assertEqual(cur["messages"][:len(prev["messages"])], prev["messages"])
            self.assertEqual(cur["system"], prev["system"])
        self.assertEqual(sent[1]["messages"][1]["content"], a.content)                   # thinking block sent back too
        self.assertNotIn("thinking", sent[0])
        for s in sent[1:]:                                                               # max_uses changed: no 400
            self.assertEqual(s["thinking"], {"type": "adaptive",
                                             "block_binding": {"prefix_mismatch_behavior": "drop_block"}})
            self.assertEqual(s["betas"], [claudekit.FALLBACK_BETA, claudekit.BINDING_BETA])
            self.assertEqual(s["container"], "box1")

    def test_resume_with_the_same_tools_drops_nothing(self):
        rep, sent = self.run_with([reply(claudekit.SONNET, "pause_turn", "one"), reply(claudekit.SONNET, text="two")],
                                  model=claudekit.SONNET, web_search=3)
        self.assertEqual(rep.data, "onetwo")
        self.assertEqual(sent[0]["tools"], sent[1]["tools"])
        self.assertNotIn("thinking", sent[1])
        self.assertNotIn("betas", sent[1])


if __name__ == "__main__":
    unittest.main()
