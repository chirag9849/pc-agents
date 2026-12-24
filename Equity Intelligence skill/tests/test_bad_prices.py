"""One odd Yahoo answer is skipped, not raised: the refresh of every other stock goes on. NaN / Infinity
never reach the state (the site push cannot send them). Fake requests.get only; nothing leaves this machine."""
import json
import math
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent)); import _sandbox  # noqa: E402,E702  no real data, network or key
from equity import core  # noqa: E402

META = {"gmtoffset": 19800, "regularMarketPrice": 10, "currency": "INR", "regularMarketTime": 1764700000}


class _R:
    def __init__(self, body):
        self.body = body

    def json(self):
        return json.loads(self.body)          # like requests: Python's json reads NaN / Infinity


def chart(body):
    with mock.patch.object(core.requests, "get", lambda *a, **k: _R(body)):
        return core.chart("X")


class BadPrices(unittest.TestCase):
    def test_nan_and_infinity_are_dropped(self):
        body = ('{"chart":{"result":[{"meta":%s,"timestamp":[1764000000,1764086400,1764172800],'
                '"indicators":{"quote":[{"close":[NaN,100.0,Infinity]}]}}]}}' % json.dumps(dict(META, regularMarketPrice=float("inf"))))
        ch = chart(body)
        self.assertEqual([c for _, c in ch["closes"]], [100.0])
        self.assertIsNone(ch["price"])
        json.dumps(core.moves(ch), allow_nan=False)

    def test_malformed_answers_return_none(self):
        m = json.dumps(META)
        for body in ('{"chart":{"result":[{"meta":%s}]}}' % m,
                     '{"chart":{"result":[{"timestamp":[1],"indicators":{"quote":[{"close":[1]}]}}]}}',
                     '{"chart":{"result":[{"meta":{"gmtoffset":"x"},"timestamp":[1],"indicators":{"quote":[{"close":[1]}]}}]}}',
                     '{"chart":{"result":[{"meta":%s,"timestamp":[1e300],"indicators":{"quote":[{"close":[1]}]}}]}}' % m):
            self.assertIsNone(chart(body), body)

    def test_a_good_answer_is_unchanged(self):
        body = ('{"chart":{"result":[{"meta":%s,"timestamp":[1764000000,1764086400],'
                '"indicators":{"quote":[{"close":[99.5,100.0]}]}}]}}' % json.dumps(META))
        ch = chart(body)
        self.assertEqual(ch["closes"], [("2025-11-24", 99.5), ("2025-11-25", 100.0)])
        self.assertEqual(ch["price"], 10)
        self.assertTrue(math.isfinite(core.moves(ch)["chg_pct"]))


if __name__ == "__main__":
    unittest.main()
