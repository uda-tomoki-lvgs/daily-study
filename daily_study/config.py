from __future__ import annotations

import os
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass, field, fields
from datetime import time
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent.parent
JST = ZoneInfo("Asia/Tokyo")
WEBHOOK_ENV = "SLACK_WORKFLOW_WEBHOOK_URL"


@dataclass(frozen=True)
class SlidesConfig:
    lang: str = "ja"
    notable_views: int = 100
    recent_days: int = 30
    max_pages: int = 10
    max_deck_fetches: int = 20
    one_per_author: bool = True


@dataclass(frozen=True)
class BookConfig:
    model: str = "claude-fable-5-2"
    claude_path: str = "~/.local/bin/claude"
    timeout_seconds: int = 900
    refill_threshold: int = 20
    stock_size: int = 3
    min_sources: int = 4
    min_domains: int = 3
    min_chars: int = 3600
    max_chars: int = 6000


@dataclass(frozen=True)
class Config:
    root: Path = ROOT
    start_time: time = time(8, 50)
    post_time: time = time(9, 0, 30)
    late_post_deadline: time = time(12, 0)
    slides: SlidesConfig = field(default_factory=SlidesConfig)
    book: BookConfig = field(default_factory=BookConfig)
    webhook_url: str | None = None

    @property
    def data_dir(self) -> Path:
        return self.root / "data"

    @property
    def pool_path(self) -> Path:
        return self.data_dir / "books.json"

    @property
    def history_path(self) -> Path:
        return self.data_dir / "history.json"

    @property
    def deck_cache_path(self) -> Path:
        return self.data_dir / "deck_cache.json"

    @property
    def queue_dir(self) -> Path:
        return self.data_dir / "queue"

    @property
    def summaries_dir(self) -> Path:
        return self.data_dir / "summaries"

    @property
    def posted_summaries_dir(self) -> Path:
        return self.summaries_dir / "posted"

    @property
    def lock_path(self) -> Path:
        return self.data_dir / ".lock"

    @property
    def logs_dir(self) -> Path:
        return self.root / "logs"


def read_env_file(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except FileNotFoundError:
        return values
    for line in lines:
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.removeprefix("export ").strip()
        values[key] = value.strip().strip("'\"")
    return values


def _section(cls, raw: Mapping) -> object:
    known = {f.name for f in fields(cls)}
    unknown = set(raw) - known
    if unknown:
        raise ValueError(f"config.toml に未知のキーがあります: {sorted(unknown)}")
    return cls(**raw)


def load_config(root: Path = ROOT, environ: Mapping[str, str] | None = None) -> Config:
    environ = os.environ if environ is None else environ
    raw: dict = {}
    config_path = root / "config.toml"
    if config_path.exists():
        with config_path.open("rb") as f:
            raw = tomllib.load(f)

    slides = _section(SlidesConfig, raw.pop("slides", {}))
    book = _section(BookConfig, raw.pop("book", {}))
    times = {
        key: time.fromisoformat(raw.pop(key))
        for key in ("start_time", "post_time", "late_post_deadline")
        if key in raw
    }
    if raw:
        raise ValueError(f"config.toml に未知のキーがあります: {sorted(raw)}")

    webhook_url = environ.get(WEBHOOK_ENV) or read_env_file(root / ".env").get(WEBHOOK_ENV)
    return Config(root=root, slides=slides, book=book, webhook_url=webhook_url or None, **times)
