from __future__ import annotations

import fcntl
import json
import os
from datetime import date, datetime
from pathlib import Path
from typing import Any


def read_json(path: Path, default: Any) -> Any:
    try:
        with path.open(encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return default


def write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    with tmp.open("w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.write("\n")
    os.replace(tmp, path)


class AlreadyRunning(Exception):
    pass


class RunLock:
    def __init__(self, path: Path):
        self.path = path
        self._file = None

    def __enter__(self) -> "RunLock":
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._file = self.path.open("w")
        try:
            fcntl.flock(self._file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            self._file.close()
            raise AlreadyRunning from None
        return self

    def __exit__(self, *exc) -> None:
        fcntl.flock(self._file, fcntl.LOCK_UN)
        self._file.close()


class History:
    def __init__(self, path: Path):
        self.path = path
        data = read_json(path, {})
        self.posts: dict[str, dict] = data.get("posts", {})
        self.slides: dict[str, dict] = data.get("slides", {})
        self.books: dict[str, dict] = data.get("books", {})
        self.unavailable_books: dict[str, dict] = data.get("unavailable_books", {})

    def save(self) -> None:
        write_json(
            self.path,
            {
                "posts": self.posts,
                "slides": self.slides,
                "books": self.books,
                "unavailable_books": self.unavailable_books,
            },
        )

    def is_posted(self, day: date) -> bool:
        return day.isoformat() in self.posts

    def record_post(self, day: date, posted_at: datetime, slides: list[dict], book: dict) -> None:
        key = day.isoformat()
        for slide in slides:
            self.slides[slide["url"]] = {"title": slide["title"], "posted_on": key}
        self.books[book["id"]] = {"title": book["title"], "author": book["author"], "posted_on": key}
        self.posts[key] = {
            "posted_at": posted_at.isoformat(timespec="seconds"),
            "slides": [slide["url"] for slide in slides],
            "book_id": book["id"],
        }
        self.save()

    def mark_unavailable(self, book: dict, reason: str, day: date) -> None:
        self.unavailable_books[book["id"]] = {
            "title": book["title"],
            "reason": reason,
            "checked_on": day.isoformat(),
        }
        self.save()
