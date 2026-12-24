"""Yahoo's search answers 400 "Invalid Search Query" for a name in another script or with emoji ("टाटा मोटर्स", "🚀").
That is an answer (nothing found), not an outage: before this, "+ Add stock" said "Yahoo Finance didn't answer; try again
in a minute" (503), so the website's queue retried the item every few minutes for up to 7 days. Now it is "not found"
(after the usual ticker suggestion), and only a real outage (5xx, timeout) stays retryable. Fake HTTP only.
"""
import sys
import unittest
from pathlib import Path
from unittest import mock

import requests

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent)); import _sandbox  # noqa: E402,E702  no real data, network or key
from equity import core  # noqa: E402


class Resp:
    def __init__(self, code, body=None):
        self.status_code, self.body = code, body or {}

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(f"{self.status_code}")

    def json(self):
        return self.body


class YahooSearch(unittest.TestCase):
    def test_invalid_query_is_no_result(self):
        bad = {"finance": {"result": None, "error": {"code": "Bad Request", "description": "Invalid Search Query"}}}
        with mock.patch.object(core.requests, "get", return_value=Resp(400, bad)):
            self.assertEqual(core.yahoo_search("टाटा मोटर्स"), [])

    def test_outage_stays_retryable(self):
        for r in (Resp(503), requests.ConnectionError("down"), requests.Timeout("slow")):
            with mock.patch.object(core.requests, "get", side_effect=[r] if isinstance(r, Exception) else None,
                                   return_value=r):
                with self.assertRaises(core.LookupDown):
                    core.yahoo_search("Apple")

    def test_results_are_kept(self):
        body = {"quotes": [{"symbol": "AAPL", "exchange": "NMS"}, {"nope": 1}]}
        with mock.patch.object(core.requests, "get", return_value=Resp(200, body)):
            self.assertEqual([x["symbol"] for x in core.yahoo_search("Apple")], ["AAPL"])


if __name__ == "__main__":
    unittest.main()
