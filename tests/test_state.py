import tempfile
import unittest
from datetime import date
from pathlib import Path

from daily_study.config import WEBHOOK_ENV, load_config, read_env_file
from daily_study.state import AlreadyRunning, History, RunLock, read_json, write_json

from .helpers import at


class TempDirTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)


class JsonTest(TempDirTest):
    def test_round_trip_creates_parent_and_leaves_no_temp_file(self):
        path = self.root / "nested" / "data.json"
        write_json(path, {"題": "値"})
        self.assertEqual(read_json(path, None), {"題": "値"})
        self.assertEqual([p.name for p in path.parent.iterdir()], ["data.json"])

    def test_missing_file_returns_default(self):
        self.assertEqual(read_json(self.root / "none.json", {"a": 1}), {"a": 1})


class HistoryTest(TempDirTest):
    def test_record_post_persists(self):
        path = self.root / "history.json"
        history = History(path)
        day = date(2026, 12, 17)
        self.assertFalse(history.is_posted(day))
        history.record_post(
            day,
            at(9, 0, 31),
            [{"url": "https://speakerdeck.com/a/1", "title": "one"}],
            {"id": "b001", "title": "本", "author": "著者"},
        )

        reloaded = History(path)
        self.assertTrue(reloaded.is_posted(day))
        self.assertFalse(reloaded.is_posted(date(2026, 12, 18)))
        self.assertIn("https://speakerdeck.com/a/1", reloaded.slides)
        self.assertIn("b001", reloaded.books)
        self.assertEqual(reloaded.posts["2026-12-17"]["book_id"], "b001")

    def test_mark_unavailable_persists(self):
        path = self.root / "history.json"
        History(path).mark_unavailable({"id": "b002", "title": "本"}, "ソース不足", date(2026, 12, 17))
        self.assertEqual(History(path).unavailable_books["b002"]["reason"], "ソース不足")


class RunLockTest(TempDirTest):
    def test_second_holder_is_rejected(self):
        path = self.root / ".lock"
        with RunLock(path):
            with self.assertRaises(AlreadyRunning):
                with RunLock(path):
                    pass
        with RunLock(path):
            pass


class ConfigTest(TempDirTest):
    def test_defaults_without_files(self):
        cfg = load_config(self.root, environ={})
        self.assertEqual(cfg.post_time.isoformat(), "09:00:30")
        self.assertIsNone(cfg.webhook_url)

    def test_reads_toml_and_env_file(self):
        (self.root / "config.toml").write_text(
            'post_time = "09:15:00"\n[slides]\nmax_pages = 3\n[book]\nstock_size = 5\n', encoding="utf-8"
        )
        (self.root / ".env").write_text(f'# comment\n{WEBHOOK_ENV}="https://hooks.example.com/x"\n', encoding="utf-8")
        cfg = load_config(self.root, environ={})
        self.assertEqual(cfg.post_time.isoformat(), "09:15:00")
        self.assertEqual(cfg.slides.max_pages, 3)
        self.assertEqual(cfg.book.stock_size, 5)
        self.assertEqual(cfg.webhook_url, "https://hooks.example.com/x")

    def test_environment_overrides_env_file(self):
        (self.root / ".env").write_text(f"{WEBHOOK_ENV}=https://file.example.com\n", encoding="utf-8")
        cfg = load_config(self.root, environ={WEBHOOK_ENV: "https://env.example.com"})
        self.assertEqual(cfg.webhook_url, "https://env.example.com")

    def test_unknown_key_is_rejected(self):
        (self.root / "config.toml").write_text("[slides]\nmin_views = 100\n", encoding="utf-8")
        with self.assertRaises(ValueError):
            load_config(self.root, environ={})

    def test_env_file_parsing(self):
        path = self.root / ".env"
        path.write_text("export A=1\nB = 'two'\n\nnot a pair\n", encoding="utf-8")
        self.assertEqual(read_env_file(path), {"A": "1", "B": "two"})


if __name__ == "__main__":
    unittest.main()
