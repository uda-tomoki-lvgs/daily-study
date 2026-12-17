import contextlib
import io
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path

from daily_study import books
from daily_study.runner import build_payload, run
from daily_study.slack import SlackError
from daily_study.speakerdeck import listing_url
from daily_study.state import History, RunLock, read_json, write_json

from .helpers import (
    BASE,
    FakeClock,
    FakeSite,
    at,
    card,
    deck_page,
    listing_page,
    make_config,
    make_deps,
    write_pool,
    write_stock,
)

TODAY = date(2026, 12, 17)
LISTING = listing_url(1, "ja")


def site_with(decks: list[tuple[str, int]]) -> FakeSite:
    """decks は (パス, 閲覧数) の一覧。すべて前日に投稿されたものとして返す。"""
    pages = {LISTING: listing_page([card(path, path, f"{views:,}") for path, views in decks])}
    for path, _ in decks:
        pages[BASE + path] = deck_page(TODAY - timedelta(days=1))
    return FakeSite(pages)


DECKS = [("/a/one", 1200), ("/b/two", 300), ("/c/three", 150), ("/d/four", 20)]


class RunTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.cfg = make_config(Path(tmp.name))
        write_pool(self.cfg)
        write_stock(self.cfg, "b001")

    def start(self, when, decks=DECKS, **overrides):
        self.clock = FakeClock(when)
        self.site = site_with(decks)
        self.deps, self.calls = make_deps(self.clock, self.site, **overrides)

    def run_once(self, **kwargs):
        return run(self.cfg, self.deps, **kwargs)

    def test_waits_until_post_time_then_posts(self):
        self.start(at(8, 50))
        self.assertEqual(self.run_once(), "posted")

        url, payload = self.calls["posts"][0]
        self.assertEqual(url, self.cfg.webhook_url)
        self.assertEqual(
            [payload["slido_url1"], payload["slido_url2"], payload["slido_url3"]],
            [f"{BASE}/a/one", f"{BASE}/b/two", f"{BASE}/c/three"],
        )
        self.assertEqual(payload["book_title"], "書籍 b001")
        self.assertTrue(payload["book_content"].startswith("【一言でいうと】"))

        history = History(self.cfg.history_path)
        self.assertEqual(history.posts["2026-12-17"]["posted_at"], "2026-12-17T09:00:30+09:00")
        self.assertEqual(len(history.slides), 3)
        self.assertIn("b001", history.books)
        self.assertTrue((self.cfg.posted_summaries_dir / "2026-12-17_b001.json").exists())
        self.assertEqual(list(self.cfg.queue_dir.glob("*.json")), [])

    def test_refills_stock_after_posting(self):
        self.start(at(8, 50))
        self.run_once()
        stock = books.load_stock(self.cfg)
        self.assertEqual(len(stock), 2)
        self.assertNotIn("b001", [s["id"] for s in stock])

    def test_late_start_posts_without_waiting(self):
        self.start(at(10, 15))
        self.assertEqual(self.run_once(), "posted")
        self.assertEqual(self.clock.slept, 0)

    def test_before_start_time_does_nothing(self):
        self.start(at(8, 49, 59))
        self.assertEqual(self.run_once(), "too_early")
        self.assertEqual(self.site.requested, [])
        self.assertEqual(self.calls["posts"], [])

    def test_after_deadline_does_nothing(self):
        self.start(at(12, 0, 1))
        self.assertEqual(self.run_once(), "too_late")
        self.assertEqual(self.calls["posts"], [])

    def test_posts_only_once_a_day(self):
        self.start(at(8, 50))
        self.assertEqual(self.run_once(), "posted")
        self.assertEqual(self.run_once(), "already_posted")
        self.assertEqual(len(self.calls["posts"]), 1)

    def test_next_day_posts_one_new_item_without_backfilling(self):
        self.start(at(9, 30, day=TODAY - timedelta(days=3)))
        self.run_once()
        self.start(at(9, 30))
        self.assertEqual(self.run_once(), "posted")
        self.assertEqual(len(self.calls["posts"]), 1)
        self.assertEqual(sorted(History(self.cfg.history_path).posts), ["2026-12-14", "2026-12-17"])

    def test_does_not_repeat_slides_or_books(self):
        self.start(at(9, 30, day=TODAY - timedelta(days=1)))
        self.run_once()
        first = self.calls["posts"][0][1]
        self.start(at(9, 30))
        self.run_once()
        second = self.calls["posts"][0][1]
        self.assertEqual(second["slido_url1"], f"{BASE}/d/four")
        self.assertEqual([second["slido_url2"], second["slido_url3"]], ["", ""])
        self.assertNotEqual(first["book_title"], second["book_title"])

    def test_stale_queue_is_discarded(self):
        stale = self.cfg.queue_dir / "2026-12-16.json"
        write_json(stale, {"date": "2026-12-16", "slides": [], "book": {"id": "b001"}, "payload": {"book_title": "古い"}})
        self.start(at(9, 30))
        self.assertEqual(self.run_once(), "posted")
        self.assertFalse(stale.exists())
        self.assertEqual(self.calls["posts"][0][1]["book_title"], "書籍 b001")

    def test_failed_post_keeps_content_for_retry(self):
        def failing_post(url, payload):
            raise SlackError("HTTP 500")

        self.start(at(9, 30), post=failing_post)
        self.assertEqual(self.run_once(), "post_failed")
        self.assertEqual(History(self.cfg.history_path).posts, {})
        self.assertEqual(len(self.calls["notifications"]), 1)
        self.assertEqual([s["id"] for s in books.load_stock(self.cfg)], ["b001"])
        saved = read_json(self.cfg.queue_dir / "2026-12-17.json", None)

        self.start(at(9, 40), decks=[("/z/other", 9999)])
        self.assertEqual(self.run_once(), "posted")
        self.assertEqual(self.calls["posts"][0][1], saved["payload"])
        self.assertEqual(self.site.requested, [])

    def test_does_not_post_when_date_changes_during_wait(self):
        self.start(at(8, 55))
        self.deps.sleep = lambda seconds: setattr(self.clock, "current", at(8, 0, day=TODAY + timedelta(days=1)))
        self.assertEqual(self.run_once(), "date_changed")
        self.assertEqual(self.calls["posts"], [])

    def test_does_not_post_when_deadline_passes_during_wait(self):
        self.start(at(8, 55))
        self.deps.sleep = lambda seconds: setattr(self.clock, "current", at(12, 30))
        self.assertEqual(self.run_once(), "too_late")
        self.assertEqual(self.calls["posts"], [])

    def test_force_ignores_time_window(self):
        self.start(at(15, 0))
        self.assertEqual(self.run_once(force=True), "posted")

    def test_posts_book_only_when_no_slides_qualify(self):
        self.start(at(9, 30), decks=[("/a/one", 10)])
        self.site.pages[f"{BASE}/a/one"] = deck_page(TODAY - timedelta(days=90))
        self.assertEqual(self.run_once(), "posted")
        payload = self.calls["posts"][0][1]
        self.assertEqual([payload["slido_url1"], payload["slido_url2"], payload["slido_url3"]], ["", "", ""])
        self.assertEqual(payload["book_title"], "書籍 b001")

    def test_generates_summary_on_the_spot_when_stock_is_empty(self):
        (self.cfg.summaries_dir / "b001.json").unlink()
        self.start(at(9, 30))
        self.assertEqual(self.run_once(), "posted")
        self.assertTrue(self.calls["posts"][0][1]["book_content"])
        self.assertGreaterEqual(len(self.calls["summarized"]), 1)

    def test_listing_parse_failure_is_reported(self):
        self.start(at(9, 30))
        self.site.pages[LISTING] = "<html>changed</html>"
        self.assertEqual(self.run_once(), "prepare_failed")
        self.assertEqual(self.calls["posts"], [])
        self.assertEqual(len(self.calls["notifications"]), 1)

    def test_summary_failure_is_reported(self):
        def broken(book):
            raise books.ClaudeError("認証エラー")

        (self.cfg.summaries_dir / "b001.json").unlink()
        self.start(at(9, 30), summarize=broken)
        self.assertEqual(self.run_once(), "prepare_failed")
        self.assertEqual(self.calls["posts"], [])

    def test_refill_failure_does_not_undo_post(self):
        def broken(book):
            raise books.ClaudeError("認証エラー")

        self.start(at(9, 30), summarize=broken)
        self.assertEqual(self.run_once(), "posted")
        self.assertEqual(len(self.calls["notifications"]), 1)

    def test_missing_webhook_is_reported(self):
        self.cfg = make_config(self.cfg.root, webhook_url=None)
        self.start(at(9, 30))
        self.assertEqual(self.run_once(), "no_webhook")
        self.assertEqual(self.site.requested, [])

    def test_dry_run_changes_nothing(self):
        self.start(at(15, 0))
        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(self.run_once(dry_run=True), "dry_run")
        self.assertIn(f"{BASE}/a/one", out.getvalue())
        self.assertEqual(self.calls["posts"], [])
        self.assertEqual(self.calls["summarized"], [])
        self.assertFalse(self.cfg.history_path.exists())
        self.assertEqual(list(self.cfg.queue_dir.glob("*.json")), [])
        self.assertEqual(len(books.load_stock(self.cfg)), 1)

    def test_concurrent_run_exits(self):
        self.start(at(9, 30))
        with RunLock(self.cfg.lock_path):
            self.assertEqual(self.run_once(), "locked")
        self.assertEqual(self.calls["posts"], [])

    def test_warns_when_pool_is_running_low(self):
        self.start(at(9, 30))
        self.run_once()
        self.assertTrue(any("候補プール" in message for message in self.calls["notifications"]))


class BuildPayloadTest(unittest.TestCase):
    def test_pads_missing_slides_with_empty_strings(self):
        summary = {"title": "本", "author": "著者", "book_content": "内容"}
        payload = build_payload([{"url": "https://speakerdeck.com/a/1"}], summary)
        self.assertEqual(
            payload,
            {
                "slido_url1": "https://speakerdeck.com/a/1",
                "slido_url2": "",
                "slido_url3": "",
                "book_title": "本",
                "book_author": "著者",
                "book_content": "内容",
            },
        )


if __name__ == "__main__":
    unittest.main()
