from __future__ import annotations

import logging
from collections.abc import Callable, Collection
from dataclasses import dataclass
from datetime import date

from .config import SlidesConfig
from .speakerdeck import Deck, FetchError, parse_published

log = logging.getLogger(__name__)

SLIDES_PER_POST = 3


@dataclass(frozen=True)
class Selected:
    deck: Deck
    published: date


class PublishedDates:
    """スライドの投稿日を返す。一度調べた日付は cache に残し、再取得しない。"""

    def __init__(self, cache: dict[str, str], fetch: Callable[[str], str], max_fetches: int):
        self.cache = cache
        self.fetch = fetch
        self.remaining = max_fetches

    def get(self, url: str) -> date | None:
        if url in self.cache:
            return date.fromisoformat(self.cache[url])
        if self.remaining <= 0:
            return None
        self.remaining -= 1
        try:
            published = parse_published(self.fetch(url))
        except FetchError as e:
            log.warning("投稿日を取得できませんでした: %s", e)
            return None
        if published is None:
            log.warning("投稿日が見つかりませんでした: %s", url)
            return None
        self.cache[url] = published.isoformat()
        return published


def select_slides(
    decks: list[Deck],
    posted_urls: Collection[str],
    dates: PublishedDates,
    today: date,
    cfg: SlidesConfig,
    count: int = SLIDES_PER_POST,
) -> list[Selected]:
    candidates: dict[str, Deck] = {}
    for deck in decks:
        if deck.url not in posted_urls:
            candidates.setdefault(deck.url, deck)

    chosen: list[Selected] = []
    authors: set[str] = set()
    for deck in sorted(candidates.values(), key=lambda d: (-d.views, d.rank)):
        if len(chosen) == count:
            break
        if cfg.one_per_author and deck.author in authors:
            continue
        published = dates.get(deck.url)
        if published is None or (today - published).days > cfg.recent_days:
            continue
        chosen.append(Selected(deck, published))
        authors.add(deck.author)
    return chosen
