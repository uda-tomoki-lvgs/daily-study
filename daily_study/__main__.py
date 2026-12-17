from __future__ import annotations

import argparse
import logging
import random
import sys
import time
from datetime import datetime

from . import books, slack
from .config import JST, Config, load_config
from .runner import Deps, notify_macos, refill_stock_now, run
from .speakerdeck import HttpClient
from .state import History


def setup_logging(cfg: Config) -> None:
    cfg.logs_dir.mkdir(parents=True, exist_ok=True)
    log_file = cfg.logs_dir / f"{datetime.now(JST):%Y-%m}.log"
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        handlers=[logging.FileHandler(log_file, encoding="utf-8"), logging.StreamHandler(sys.stderr)],
    )


def build_deps(cfg: Config) -> Deps:
    return Deps(
        now=lambda: datetime.now(JST),
        sleep=time.sleep,
        fetch=HttpClient().get,
        post=slack.post,
        summarize=books.claude_summarizer(cfg.book),
        url_exists=books.url_exists,
        notify=notify_macos,
        rng=random.Random(),
    )


def show_status(cfg: Config) -> None:
    history = History(cfg.history_path)
    stock = books.load_stock(cfg)
    pool = books.load_pool(cfg.pool_path)
    print(f"Webhook URL: {'設定済み' if cfg.webhook_url else '未設定'}")
    print(f"投稿済み: {len(history.posts)} 日（最終 {max(history.posts, default='なし')}）")
    print(f"要約ストック: {len(stock)} 冊")
    for summary in stock:
        print(f"  - {summary['title']}（{len(summary['book_content'])} 字）")
    print(f"候補プール: 全 {len(pool)} 冊、未使用 {len(books.available_books(pool, history, stock))} 冊")
    print(f"要約不可: {len(history.unavailable_books)} 冊")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="daily_study")
    commands = parser.add_subparsers(dest="command", required=True)

    run_parser = commands.add_parser("run", help="当日分を投稿する")
    run_parser.add_argument("--dry-run", action="store_true", help="投稿せず、送信内容を表示する")
    run_parser.add_argument("--force", action="store_true", help="開始時刻と締切の判定を行わない")

    stock_parser = commands.add_parser("refill-stock", help="要約ストックを補充する")
    stock_parser.add_argument("--count", type=int, help="ストックの目標冊数（既定は config の stock_size）")

    pool_parser = commands.add_parser("refill-books", help="書籍の候補プールに追加する")
    pool_parser.add_argument("--count", type=int, default=30, help="追加を依頼する冊数")

    commands.add_parser("status", help="ストックと履歴の状態を表示する")

    args = parser.parse_args(argv)
    cfg = load_config()
    setup_logging(cfg)

    if args.command == "run":
        result = run(cfg, build_deps(cfg), dry_run=args.dry_run, force=args.force)
        return 1 if result in ("prepare_failed", "post_failed", "no_webhook") else 0
    if args.command == "refill-stock":
        refill_stock_now(cfg, build_deps(cfg), target=args.count)
        return 0
    if args.command == "refill-books":
        added = books.refill_pool(cfg, args.count)
        for book in added:
            print(f"{book['id']} {book['title']}（{book['author']}）")
        print(f"{len(added)} 冊を追加しました。書名と著者名を確認してください。")
        return 0
    show_status(cfg)
    return 0


if __name__ == "__main__":
    sys.exit(main())
