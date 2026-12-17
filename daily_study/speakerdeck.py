from __future__ import annotations

import html
import logging
import re
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from urllib.parse import urlencode

from .config import SlidesConfig

log = logging.getLogger(__name__)

BASE = "https://speakerdeck.com"
CATEGORY_PATH = "/c/programming"
USER_AGENT = "Mozilla/5.0 (compatible; daily-study/1.0)"

_CARD_SPLIT = re.compile(r'<div class="card deck-preview"')
_LINK = re.compile(r'class="deck-preview-link" href="(/[^"]+)" title="([^"]*)"')
_VIEWS = re.compile(r'<span title="([\d,]+) views?"')
_NEXT = re.compile(r'rel="next"')
_PUBLISHED = re.compile(r'"datePublished"\s*:\s*"(\d{4}-\d{2}-\d{2})')


class FetchError(Exception):
    pass


class ParseError(Exception):
    pass


@dataclass(frozen=True)
class Deck:
    url: str
    title: str
    author: str
    views: int
    rank: int


class HttpClient:
    def __init__(
        self,
        *,
        min_interval: float = 1.0,
        retries: int = 3,
        retry_wait: float = 5.0,
        timeout: float = 20.0,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
        opener: Callable = urllib.request.urlopen,
    ):
        self.min_interval = min_interval
        self.retries = retries
        self.retry_wait = retry_wait
        self.timeout = timeout
        self.sleep = sleep
        self.clock = clock
        self.opener = opener
        self._last_request: float | None = None

    def _throttle(self) -> None:
        if self._last_request is not None:
            wait = self.min_interval - (self.clock() - self._last_request)
            if wait > 0:
                self.sleep(wait)
        self._last_request = self.clock()

    def get(self, url: str) -> str:
        last_error: Exception | None = None
        for attempt in range(self.retries + 1):
            self._throttle()
            request = urllib.request.Request(
                url, headers={"User-Agent": USER_AGENT, "Accept-Language": "ja,en;q=0.8"}
            )
            try:
                with self.opener(request, timeout=self.timeout) as response:
                    return response.read().decode("utf-8", errors="replace")
            except urllib.error.HTTPError as e:
                e.close()
                if e.code < 500 and e.code != 429:
                    raise FetchError(f"{url}: HTTP {e.code}") from e
                last_error = e
            except OSError as e:
                last_error = e
            if attempt < self.retries:
                self.sleep(self.retry_wait * (attempt + 1))
        raise FetchError(f"{url}: {last_error}")


def listing_url(page: int, lang: str) -> str:
    params = {}
    if lang:
        params["lang"] = lang
    if page > 1:
        params["page"] = page
    query = f"?{urlencode(params)}" if params else ""
    return f"{BASE}{CATEGORY_PATH}{query}"


def parse_listing(page_html: str) -> list[tuple[str, str, str, int]]:
    decks = []
    for card in _CARD_SPLIT.split(page_html)[1:]:
        link = _LINK.search(card)
        if not link:
            continue
        path, title = link.group(1), html.unescape(link.group(2)).strip()
        views = _VIEWS.search(card)
        author = path.strip("/").split("/")[0]
        decks.append((BASE + path, title, author, int(views.group(1).replace(",", "")) if views else 0))
    return decks


def has_next_page(page_html: str) -> bool:
    return bool(_NEXT.search(page_html))


def parse_published(deck_html: str) -> date | None:
    match = _PUBLISHED.search(deck_html)
    return date.fromisoformat(match.group(1)) if match else None


def collect_decks(fetch: Callable[[str], str], cfg: SlidesConfig) -> list[Deck]:
    decks: list[Deck] = []
    for page in range(1, cfg.max_pages + 1):
        page_html = fetch(listing_url(page, cfg.lang))
        rows = parse_listing(page_html)
        if not rows:
            if page == 1:
                raise ParseError("一覧ページからスライドを 1 件も取り出せませんでした（HTML 構造の変更の可能性）")
            break
        for url, title, author, views in rows:
            decks.append(Deck(url=url, title=title, author=author, views=views, rank=len(decks)))
        if not has_next_page(page_html):
            break
    log.info("一覧から %d 件のスライドを取得", len(decks))
    return decks
