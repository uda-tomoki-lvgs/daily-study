import unittest
from datetime import date, timedelta

from daily_study.config import SlidesConfig
from daily_study.slides import PublishedDates, select_slides
from daily_study.speakerdeck import Deck

from .helpers import BASE, FakeSite, deck_page

TODAY = date(2026, 12, 17)


def deck(author: str, name: str, views: int, rank: int) -> Deck:
    return Deck(url=f"{BASE}/{author}/{name}", title=name, author=author, views=views, rank=rank)


def site_for(decks: list[Deck], ages: dict[str, int] | None = None) -> FakeSite:
    ages = ages or {}
    return FakeSite({d.url: deck_page(TODAY - timedelta(days=ages.get(d.title, 1))) for d in decks})


class SelectSlidesTest(unittest.TestCase):
    def select(self, decks, *, posted=(), ages=None, cfg=None, cache=None):
        cfg = cfg or SlidesConfig()
        self.site = site_for(decks, ages)
        self.cache = {} if cache is None else cache
        dates = PublishedDates(self.cache, self.site.fetch, cfg.max_deck_fetches)
        return [s.deck.title for s in select_slides(decks, set(posted), dates, TODAY, cfg)]

    def test_picks_most_viewed_first(self):
        decks = [deck("a", "low", 50, 0), deck("b", "top", 900, 1), deck("c", "mid", 300, 2), deck("d", "x", 10, 3)]
        self.assertEqual(self.select(decks), ["top", "mid", "low"])

    def test_same_views_prefers_newer(self):
        decks = [deck("a", "newer", 100, 0), deck("b", "older", 100, 1), deck("c", "top", 500, 2)]
        self.assertEqual(self.select(decks), ["top", "newer", "older"])

    def test_skips_posted(self):
        decks = [deck("a", "top", 900, 0), deck("b", "mid", 300, 1), deck("c", "low", 50, 2), deck("d", "x", 10, 3)]
        self.assertEqual(self.select(decks, posted=[decks[0].url]), ["mid", "low", "x"])

    def test_one_slide_per_author(self):
        decks = [deck("a", "a1", 900, 0), deck("a", "a2", 800, 1), deck("b", "b1", 300, 2), deck("c", "c1", 50, 3)]
        self.assertEqual(self.select(decks), ["a1", "b1", "c1"])

    def test_takes_next_slide_of_author_when_top_one_is_old(self):
        decks = [deck("a", "a1", 900, 0), deck("a", "a2", 800, 1), deck("b", "b1", 300, 2)]
        self.assertEqual(self.select(decks, ages={"a1": 60}), ["a2", "b1"])

    def test_allows_same_author_when_rule_is_off(self):
        decks = [deck("a", "a1", 900, 0), deck("a", "a2", 800, 1), deck("b", "b1", 300, 2)]
        self.assertEqual(self.select(decks, cfg=SlidesConfig(one_per_author=False)), ["a1", "a2", "b1"])

    def test_skips_old_slides(self):
        decks = [deck("a", "old", 900, 0), deck("b", "edge", 300, 1), deck("c", "new", 50, 2)]
        self.assertEqual(self.select(decks, ages={"old": 31, "edge": 30}), ["edge", "new"])

    def test_returns_fewer_when_candidates_run_out(self):
        self.assertEqual(self.select([deck("a", "only", 5, 0)]), ["only"])
        self.assertEqual(self.select([]), [])

    def test_low_views_fill_remaining_slots(self):
        decks = [deck("a", "hit", 500, 0), deck("b", "quiet", 3, 1), deck("c", "quieter", 1, 2)]
        self.assertEqual(self.select(decks), ["hit", "quiet", "quieter"])

    def test_cached_dates_are_not_fetched_again(self):
        decks = [deck("a", "top", 900, 0)]
        cache = {decks[0].url: (TODAY - timedelta(days=2)).isoformat()}
        self.assertEqual(self.select(decks, cache=cache), ["top"])
        self.assertEqual(self.site.requested, [])

    def test_old_slide_is_cached_and_stays_excluded(self):
        decks = [deck("a", "old", 900, 0), deck("b", "new", 100, 1)]
        self.assertEqual(self.select(decks, ages={"old": 90}), ["new"])
        self.assertIn(decks[0].url, self.cache)

    def test_fetch_limit(self):
        decks = [deck(f"u{i}", f"old{i}", 900 - i, i) for i in range(5)] + [deck("z", "new", 1, 9)]
        ages = {f"old{i}": 90 for i in range(5)}
        self.assertEqual(self.select(decks, ages=ages, cfg=SlidesConfig(max_deck_fetches=3)), [])
        self.assertEqual(len(self.site.requested), 3)


if __name__ == "__main__":
    unittest.main()
