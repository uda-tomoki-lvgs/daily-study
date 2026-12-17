from __future__ import annotations

import random
from datetime import date, datetime, timedelta
from pathlib import Path

from daily_study.config import JST, BookConfig, Config, SlidesConfig
from daily_study.runner import Deps
from daily_study.state import write_json

BASE = "https://speakerdeck.com"


def card(path: str, title: str, views: str) -> str:
    return f"""
    <div class="card deck-preview" data-id="x" data-slide-count="10">
      <a class="deck-preview-link" href="{path}" title="{title}">
        <div class="deck-title px-3 pt-3 text-truncate">{title}</div>
      </a>
      <div class="deck-preview-meta d-flex px-2">
        <div class="px-2 py-3"><svg class="icon icon-star "></svg> 0</div>
        <div class="px-1 py-3">
          <span title="{views} views"><svg class="icon icon-eye "></svg> {views}</span>
        </div>
      </div>
    </div>"""


def listing_page(cards: list[str], next_page: bool = False) -> str:
    link = '<a rel="next" href="/c/programming?lang=ja&amp;page=2">Next</a>' if next_page else ""
    return f"<html><body><div class='row'>{''.join(cards)}</div>{link}</body></html>"


def deck_page(published: date) -> str:
    return (
        '<html><script type="application/ld+json">'
        f'{{"@type":"PresentationDigitalDocument","datePublished":"{published.isoformat()}"}}'
        "</script></html>"
    )


def summary_text(chars: int = 4000) -> str:
    head = "【一言でいうと】\n核心。\n\n【主要な論点】\n・論点\n\n【概要】\n■ 見出し\n"
    return head + "あ" * (chars - len(head))


def sources(count: int = 5) -> list[dict]:
    return [
        {"url": f"https://site{i}.example.com/page", "title": f"ソース {i}", "kind": "書評"}
        for i in range(count)
    ]


class FakeClock:
    def __init__(self, start: datetime):
        self.current = start
        self.slept = 0.0

    def now(self) -> datetime:
        return self.current

    def sleep(self, seconds: float) -> None:
        self.slept += seconds
        self.current += timedelta(seconds=seconds)


class FakeSite:
    """一覧ページと個別ページを返す fetch の代役。"""

    def __init__(self, pages: dict[str, str]):
        self.pages = pages
        self.requested: list[str] = []

    def fetch(self, url: str) -> str:
        self.requested.append(url)
        return self.pages[url]


def make_config(root: Path, **overrides) -> Config:
    values = dict(
        root=root,
        slides=SlidesConfig(max_pages=2),
        book=BookConfig(stock_size=2),
        webhook_url="https://hooks.example.com/triggers/x",
    )
    values.update(overrides)
    return Config(**values)


def make_deps(clock: FakeClock, site: FakeSite, **overrides) -> tuple[Deps, dict]:
    calls: dict = {"posts": [], "notifications": [], "summarized": []}

    def summarize(book: dict) -> dict:
        calls["summarized"].append(book["id"])
        return {"book_content": summary_text(), "sources": sources(), "duration_ms": 1, "cost_usd": 0.0}

    values = dict(
        now=clock.now,
        sleep=clock.sleep,
        fetch=site.fetch,
        post=lambda url, payload: calls["posts"].append((url, payload)),
        summarize=summarize,
        url_exists=lambda url: True,
        notify=calls["notifications"].append,
        rng=random.Random(0),
    )
    values.update(overrides)
    return Deps(**values), calls


def write_pool(cfg: Config, count: int = 5) -> None:
    books = [
        {"id": f"b{i:03d}", "title": f"書籍 {i}", "author": f"著者 {i}", "genre": "思考法"}
        for i in range(1, count + 1)
    ]
    write_json(cfg.pool_path, {"books": books})


def write_stock(cfg: Config, book_id: str, generated_at: str = "2026-12-01T09:00:00+09:00") -> None:
    write_json(
        cfg.summaries_dir / f"{book_id}.json",
        {
            "id": book_id,
            "title": f"書籍 {book_id}",
            "author": "著者",
            "book_content": summary_text(),
            "sources": sources(),
            "generated_at": generated_at,
        },
    )


def at(hour: int, minute: int = 0, second: int = 0, day: date = date(2026, 12, 17)) -> datetime:
    return datetime(day.year, day.month, day.day, hour, minute, second, tzinfo=JST)
