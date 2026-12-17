import io
import unittest
import urllib.error
from datetime import date

from daily_study.config import SlidesConfig
from daily_study.speakerdeck import (
    FetchError,
    HttpClient,
    ParseError,
    collect_decks,
    has_next_page,
    listing_url,
    parse_listing,
    parse_published,
)

from .helpers import BASE, FakeSite, card, deck_page, listing_page


class ParseTest(unittest.TestCase):
    def test_parse_listing_extracts_fields(self):
        page = listing_page([card("/alice/deck-a", "A &amp; B の話", "4,258"), card("/bob/deck-b", "B", "8")])
        self.assertEqual(
            parse_listing(page),
            [(f"{BASE}/alice/deck-a", "A & B の話", "alice", 4258), (f"{BASE}/bob/deck-b", "B", "bob", 8)],
        )

    def test_parse_listing_without_cards(self):
        self.assertEqual(parse_listing("<html><body>nothing</body></html>"), [])

    def test_has_next_page(self):
        self.assertTrue(has_next_page(listing_page([], next_page=True)))
        self.assertFalse(has_next_page(listing_page([])))

    def test_parse_published(self):
        self.assertEqual(parse_published(deck_page(date(2026, 12, 14))), date(2026, 12, 14))
        self.assertIsNone(parse_published("<html></html>"))

    def test_listing_url(self):
        self.assertEqual(listing_url(1, "ja"), f"{BASE}/c/programming?lang=ja")
        self.assertEqual(listing_url(2, "ja"), f"{BASE}/c/programming?lang=ja&page=2")
        self.assertEqual(listing_url(1, ""), f"{BASE}/c/programming")


class CollectTest(unittest.TestCase):
    def test_follows_pages_until_no_next(self):
        site = FakeSite(
            {
                listing_url(1, "ja"): listing_page([card("/a/1", "1", "10")], next_page=True),
                listing_url(2, "ja"): listing_page([card("/b/2", "2", "20")]),
            }
        )
        decks = collect_decks(site.fetch, SlidesConfig(max_pages=5))
        self.assertEqual([(d.url, d.rank) for d in decks], [(f"{BASE}/a/1", 0), (f"{BASE}/b/2", 1)])
        self.assertEqual(len(site.requested), 2)

    def test_stops_at_max_pages(self):
        site = FakeSite({listing_url(1, "ja"): listing_page([card("/a/1", "1", "10")], next_page=True)})
        self.assertEqual(len(collect_decks(site.fetch, SlidesConfig(max_pages=1))), 1)

    def test_empty_first_page_is_an_error(self):
        site = FakeSite({listing_url(1, "ja"): "<html></html>"})
        with self.assertRaises(ParseError):
            collect_decks(site.fetch, SlidesConfig())


class FakeResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


class HttpClientTest(unittest.TestCase):
    def make(self, outcomes):
        self.sleeps = []
        self.calls = 0

        def opener(request, timeout):
            self.calls += 1
            outcome = outcomes.pop(0)
            if isinstance(outcome, Exception):
                raise outcome
            return FakeResponse(outcome.encode())

        return HttpClient(opener=opener, sleep=self.sleeps.append, clock=lambda: 0.0)

    def test_retries_connection_errors(self):
        client = self.make([urllib.error.URLError("down"), "ok"])
        self.assertEqual(client.get("https://example.com/"), "ok")
        self.assertEqual(self.calls, 2)

    def test_does_not_retry_not_found(self):
        error = urllib.error.HTTPError("https://example.com/", 404, "Not Found", None, FakeResponse(b""))
        client = self.make([error])
        with self.assertRaises(FetchError):
            client.get("https://example.com/")
        self.assertEqual(self.calls, 1)

    def test_gives_up_after_retries(self):
        client = self.make([urllib.error.URLError("down")] * 4)
        with self.assertRaises(FetchError):
            client.get("https://example.com/")
        self.assertEqual(self.calls, 4)

    def test_waits_between_requests(self):
        client = self.make(["a", "b"])
        client.get("https://example.com/1")
        client.get("https://example.com/2")
        self.assertEqual(self.sleeps, [1.0])


if __name__ == "__main__":
    unittest.main()
