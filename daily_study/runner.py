from __future__ import annotations

import json
import logging
import random
import subprocess
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime

from . import books
from .config import JST, Config
from .slack import SlackError
from .slides import SLIDES_PER_POST, PublishedDates, Selected, select_slides
from .speakerdeck import collect_decks
from .state import AlreadyRunning, History, RunLock, read_json, write_json

log = logging.getLogger(__name__)

WAIT_STEP_SECONDS = 5.0


@dataclass
class Deps:
    now: Callable[[], datetime]
    sleep: Callable[[float], None]
    fetch: Callable[[str], str]
    post: Callable[[str, dict], None]
    summarize: Callable[[dict], dict]
    url_exists: Callable[[str], bool]
    notify: Callable[[str], None]
    rng: random.Random


def notify_macos(message: str) -> None:
    script = f"display notification {json.dumps(message, ensure_ascii=False)} with title \"daily-study\""
    try:
        subprocess.run(["/usr/bin/osascript", "-e", script], capture_output=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        log.warning("通知を表示できませんでした")


def build_payload(slides: list[dict], summary: dict) -> dict[str, str]:
    urls = [slide["url"] for slide in slides] + [""] * SLIDES_PER_POST
    payload = {f"slido_url{i + 1}": urls[i] for i in range(SLIDES_PER_POST)}
    payload.update(
        book_title=summary["title"],
        book_author=summary["author"],
        book_content=summary["book_content"],
    )
    return payload


def _slide_record(selected: Selected) -> dict:
    deck = selected.deck
    return {
        "url": deck.url,
        "title": deck.title,
        "author": deck.author,
        "views": deck.views,
        "published": selected.published.isoformat(),
    }


def _clean_queue(cfg: Config, today: date) -> None:
    for path in cfg.queue_dir.glob("*.json"):
        if path.stem != today.isoformat():
            path.unlink()
            log.info("過去の日付の投稿内容を破棄: %s", path.name)


def _pick_slides(cfg: Config, deps: Deps, history: History, today: date) -> list[dict]:
    decks = collect_decks(deps.fetch, cfg.slides)
    cache = read_json(cfg.deck_cache_path, {})
    dates = PublishedDates(cache, deps.fetch, cfg.slides.max_deck_fetches)
    chosen = select_slides(decks, history.slides, dates, today, cfg.slides)
    write_json(cfg.deck_cache_path, cache)
    for selected in chosen:
        if selected.deck.views < cfg.slides.notable_views:
            log.info(
                "閲覧数 %d 回未満のスライドを採用: %s（%d 回）",
                cfg.slides.notable_views,
                selected.deck.url,
                selected.deck.views,
            )
    if len(chosen) < SLIDES_PER_POST:
        log.warning("スライドが %d 件しか見つかりませんでした", len(chosen))
    return [_slide_record(selected) for selected in chosen]


def _pick_book(cfg: Config, deps: Deps, history: History, *, dry_run: bool) -> dict:
    stock = books.load_stock(cfg)
    if not stock and not dry_run:
        log.warning("要約ストックが空のため、その場で生成します")
        books.refill_stock(cfg, deps.summarize, deps.url_exists, history, deps.now, deps.rng, target=1)
        stock = books.load_stock(cfg)
    if stock:
        return stock[0]
    if dry_run:
        return {"id": "", "title": "（要約ストックなし）", "author": "", "book_content": ""}
    raise RuntimeError("投稿できる要約を用意できませんでした")


def _prepare(cfg: Config, deps: Deps, history: History, today: date, *, dry_run: bool) -> dict:
    queue_path = cfg.queue_dir / f"{today.isoformat()}.json"
    item = read_json(queue_path, None)
    if item and (cfg.summaries_dir / f"{item['book']['id']}.json").exists():
        log.info("準備済みの投稿内容を使います: %s", queue_path.name)
        return item

    slides = _pick_slides(cfg, deps, history, today)
    summary = _pick_book(cfg, deps, history, dry_run=dry_run)
    item = {
        "date": today.isoformat(),
        "slides": slides,
        "book": {"id": summary["id"], "title": summary["title"], "author": summary["author"]},
        "payload": build_payload(slides, summary),
    }
    if not dry_run:
        write_json(queue_path, item)
    return item


def _wait_until_post_time(cfg: Config, deps: Deps, today: date) -> None:
    target = datetime.combine(today, cfg.post_time, tzinfo=JST)
    while True:
        now = deps.now()
        remaining = (target - now).total_seconds()
        if remaining <= 0 or now.date() != today:
            return
        deps.sleep(min(remaining, WAIT_STEP_SECONDS))


def _refill(cfg: Config, deps: Deps, history: History) -> None:
    try:
        books.refill_stock(cfg, deps.summarize, deps.url_exists, history, deps.now, deps.rng)
    except Exception as e:
        log.exception("要約ストックの補充に失敗")
        deps.notify(f"要約ストックの補充に失敗しました: {e}")
        return
    stock = books.load_stock(cfg)
    remaining = len(books.available_books(books.load_pool(cfg.pool_path), history, stock))
    log.info("要約ストック %d 冊、候補プールの残り %d 冊", len(stock), remaining)
    if remaining < cfg.book.refill_threshold:
        deps.notify(f"書籍の候補プールが残り {remaining} 冊です。refill-books で補充してください。")


def run(cfg: Config, deps: Deps, *, dry_run: bool = False, force: bool = False) -> str:
    """当日分を 1 回だけ投稿する。結果を表す短い文字列を返す。"""
    try:
        with RunLock(cfg.lock_path):
            return _run(cfg, deps, dry_run=dry_run, force=force)
    except AlreadyRunning:
        log.info("別の実行が進行中のため終了します")
        return "locked"


def _run(cfg: Config, deps: Deps, *, dry_run: bool, force: bool) -> str:
    now = deps.now()
    today = now.date()
    history = History(cfg.history_path)

    if not dry_run:
        _clean_queue(cfg, today)
        if not force and now.time() < cfg.start_time:
            log.info("開始時刻（%s）より前のため終了します", cfg.start_time)
            return "too_early"
        if not force and now.time() > cfg.late_post_deadline:
            log.info("締切（%s）を過ぎているため終了します", cfg.late_post_deadline)
            return "too_late"
        if history.is_posted(today):
            log.info("当日分は投稿済みのため終了します")
            return "already_posted"
        if not cfg.webhook_url:
            log.error("Webhook URL が設定されていません")
            deps.notify("Webhook URL が設定されていません（.env を確認してください）")
            return "no_webhook"

    try:
        item = _prepare(cfg, deps, history, today, dry_run=dry_run)
    except Exception as e:
        log.exception("投稿内容の準備に失敗")
        deps.notify(f"投稿内容の準備に失敗しました: {e}")
        return "prepare_failed"

    if dry_run:
        print(json.dumps(item, ensure_ascii=False, indent=2))
        return "dry_run"

    _wait_until_post_time(cfg, deps, today)

    now = deps.now()
    if now.date() != today:
        log.warning("待機中に日付が変わったため投稿しません")
        return "date_changed"
    if not force and now.time() > cfg.late_post_deadline:
        log.warning("待機中に締切を過ぎたため投稿しません")
        return "too_late"

    try:
        deps.post(cfg.webhook_url, item["payload"])
    except SlackError as e:
        log.error("Slack への投稿に失敗: %s", e)
        deps.notify(f"Slack への投稿に失敗しました: {e}")
        return "post_failed"

    history.record_post(today, deps.now(), item["slides"], item["book"])
    books.archive_summary(cfg, item["book"]["id"], today)
    (cfg.queue_dir / f"{today.isoformat()}.json").unlink(missing_ok=True)
    log.info(
        "投稿しました: スライド %d 件、書籍「%s」",
        len(item["slides"]),
        item["book"]["title"],
    )

    _refill(cfg, deps, history)
    return "posted"


def refill_stock_now(cfg: Config, deps: Deps, target: int | None = None) -> str:
    try:
        with RunLock(cfg.lock_path):
            history = History(cfg.history_path)
            generated = books.refill_stock(
                cfg, deps.summarize, deps.url_exists, history, deps.now, deps.rng, target=target
            )
            log.info("要約を %d 冊生成しました（ストック %d 冊）", generated, len(books.load_stock(cfg)))
            return "refilled"
    except AlreadyRunning:
        log.info("別の実行が進行中のため終了します")
        return "locked"
