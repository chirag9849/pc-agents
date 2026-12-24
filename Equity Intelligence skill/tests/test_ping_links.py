"""A phone ping opens the exact thing it is about. Equity: a digest ping carries
PAGE#digest-<TICKER>, a news ping with no article link PAGE#stock-<TICKER>; the address holds the ticker only.

    .venv\\Scripts\\python -I -m unittest discover -s tests -t tests
"""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent)); import _sandbox  # noqa: E402,E702  no real data, network or key
from equity import core  # noqa: E402


class PageLink(unittest.TestCase):
    def test_digest_and_stock_addresses(self):
        self.assertEqual(core.page_link("ITC", "digest"), "https://your-site.example/equity/#digest-ITC")
        self.assertEqual(core.page_link("NVDA"), "https://your-site.example/equity/#stock-NVDA")

    def test_odd_tickers_are_encoded(self):
        self.assertTrue(core.page_link("M&M.NS", "digest").endswith("#digest-M%26M.NS"))
        self.assertTrue(core.page_link("BAJAJ-AUTO.NS").endswith("#stock-BAJAJ-AUTO.NS"))
        self.assertNotIn("&", core.page_link("M&M.NS").split("#")[1])

    def test_nothing_private_in_the_address(self):
        u = core.page_link("ITC", "digest")
        self.assertEqual(u.split("#")[0], core.PAGE)
        self.assertRegex(u.split("#")[1], r"^(digest|stock)-[A-Za-z0-9%.\-]+$")


if __name__ == "__main__":
    unittest.main()
