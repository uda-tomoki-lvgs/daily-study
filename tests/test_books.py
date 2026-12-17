import json
import random
import subprocess
import tempfile
import unittest
import urllib.error
from datetime import date
from pathlib import Path
from types import SimpleNamespace

from daily_study import books
from daily_study.config import BookConfig
from daily_study.state import History, read_json

from .helpers import at, make_config, sources, summary_text, write_pool, write_stock
from .test_speakerdeck import FakeResponse

CFG = BookConfig()


def always(value: bool):
    return lambda url: value


class ValidateTest(unittest.TestCase):
    def problems(self, content=None, srcs=None, exists=always(True)):
        result = {"book_content": summary_text() if content is None else content, "sources": sources() if srcs is None else srcs}
        return books.validate(result, CFG, exists)[0]

    def test_accepts_good_summary(self):
        self.assertEqual(self.problems(), [])

    def test_rejects_length_out_of_range(self):
        self.assertEqual(len(self.problems(content=summary_text(1799))), 1)
        self.assertEqual(self.problems(content=summary_text(1800)), [])
        self.assertEqual(self.problems(content=summary_text(3000)), [])
        self.assertEqual(len(self.problems(content=summary_text(3001))), 1)

    def test_rejects_missing_heading(self):
        content = summary_text().replace("【概要】", "概要　　")
        self.assertEqual(self.problems(content=content), ["3 つの見出しがそろっていない"])

    def test_rejects_headings_out_of_order(self):
        content = summary_text().replace("【一言でいうと】", "＠").replace("【概要】", "【一言でいうと】").replace("＠", "【概要】")
        self.assertEqual(len(content), 2000)
        self.assertEqual(self.problems(content=content), ["3 つの見出しがそろっていない"])

    def test_rejects_too_few_sources(self):
        self.assertEqual(len(self.problems(srcs=sources(3))), 1)
        self.assertEqual(self.problems(srcs=sources(4)), [])

    def test_counts_only_sources_that_exist(self):
        exists = lambda url: "site0" not in url and "site1" not in url
        self.assertEqual(len(self.problems(srcs=sources(5), exists=exists)), 1)

    def test_rejects_too_few_domains(self):
        same_site = [{"url": f"https://www.example.com/{i}", "title": "t", "kind": "書評"} for i in range(6)]
        self.assertEqual(len(self.problems(srcs=same_site)), 1)

    def test_duplicate_urls_count_once(self):
        self.assertEqual(len(self.problems(srcs=sources(3) + sources(3))), 1)

    def test_returns_verified_sources(self):
        exists = lambda url: "site0" not in url
        _, verified = books.validate({"book_content": summary_text(), "sources": sources(5)}, CFG, exists)
        self.assertEqual(len(verified), 4)


class UrlExistsTest(unittest.TestCase):
    def check(self, outcome, url="https://example.com/page"):
        def opener(request, timeout):
            if isinstance(outcome, Exception):
                raise outcome
            response = FakeResponse(b"")
            response.status = outcome
            return response

        return books.url_exists(url, opener=opener)

    def http_error(self, code):
        return urllib.error.HTTPError("https://example.com/page", code, "", None, FakeResponse(b""))

    def test_ok(self):
        self.assertTrue(self.check(200))

    def test_not_found(self):
        self.assertFalse(self.check(self.http_error(404)))

    def test_blocked_counts_as_existing(self):
        self.assertTrue(self.check(self.http_error(403)))

    def test_unreachable(self):
        self.assertFalse(self.check(urllib.error.URLError("no route")))

    def test_rejects_non_public_targets_without_requesting(self):
        def opener(request, timeout):
            raise AssertionError("アクセスしてはいけない")

        for url in ("file:///etc/passwd", "http://localhost/x", "http://intranet/x", "http://192.168.0.1/x", "not a url"):
            self.assertFalse(books.url_exists(url, opener=opener), url)


class RunClaudeTest(unittest.TestCase):
    def run_with(self, stdout="", returncode=0, error=None, tools=books.WEB_TOOLS):
        self.seen = {}

        def runner(cmd, **kwargs):
            self.seen.update(cmd=cmd, **kwargs)
            if error:
                raise error
            return SimpleNamespace(returncode=returncode, stdout=stdout, stderr="boom")

        return books.run_claude(CFG, "prompt", {"type": "object"}, tools, runner=runner)

    def test_returns_parsed_result_and_limits_tools(self):
        stdout = json.dumps({"is_error": False, "structured_output": {"book_content": "x"}})
        self.assertEqual(self.run_with(stdout)["structured_output"], {"book_content": "x"})
        cmd = self.seen["cmd"]
        self.assertEqual(cmd[cmd.index("--tools") + 1], "WebSearch,WebFetch")
        self.assertEqual(cmd[cmd.index("--allowedTools") + 1], "WebSearch,WebFetch")
        self.assertEqual(self.seen["input"], "prompt")

    def test_no_tools(self):
        self.run_with(json.dumps({"structured_output": {}}), tools="")
        cmd = self.seen["cmd"]
        self.assertEqual(cmd[cmd.index("--tools") + 1], "")
        self.assertNotIn("--allowedTools", cmd)

    def test_failures_raise_claude_error(self):
        cases = [
            dict(returncode=1),
            dict(stdout="not json"),
            dict(stdout=json.dumps({"is_error": True, "structured_output": {}})),
            dict(stdout=json.dumps({"is_error": False, "result": "text only"})),
            dict(error=subprocess.TimeoutExpired("claude", 1)),
            dict(error=FileNotFoundError("claude")),
        ]
        for case in cases:
            with self.subTest(case=case), self.assertRaises(books.ClaudeError):
                self.run_with(**case)


class StockTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.cfg = make_config(Path(tmp.name))
        self.history = History(self.cfg.history_path)
        self.asked: list[str] = []

    def summarizer(self, *results):
        queue = list(results)

        def summarize(book):
            self.asked.append(book["id"])
            content, count = queue.pop(0) if queue else (summary_text(), 5)
            return {"book_content": content, "sources": sources(count)}

        return summarize

    def refill(self, summarize, target=None):
        return books.refill_stock(
            self.cfg, summarize, always(True), self.history, lambda: at(9, 5), random.Random(0), target=target
        )

    def test_fills_stock_to_target(self):
        write_pool(self.cfg)
        self.assertEqual(self.refill(self.summarizer()), 2)
        stock = books.load_stock(self.cfg)
        self.assertEqual(len(stock), 2)
        self.assertEqual(len({s["id"] for s in stock}), 2)
        self.assertEqual(stock[0]["generated_at"], "2026-12-17T09:05:00+09:00")

    def test_does_nothing_when_stock_is_full(self):
        write_pool(self.cfg)
        write_stock(self.cfg, "b001")
        write_stock(self.cfg, "b002")
        self.assertEqual(self.refill(self.summarizer()), 0)
        self.assertEqual(self.asked, [])

    def test_skips_posted_unavailable_and_stocked_books(self):
        write_pool(self.cfg, 4)
        write_stock(self.cfg, "b001")
        self.history.books["b002"] = {"title": "t", "posted_on": "2026-12-01"}
        self.history.unavailable_books["b003"] = {"title": "t", "reason": "r"}
        self.refill(self.summarizer())
        self.assertEqual(self.asked, ["b004"])

    def test_retries_once_then_accepts(self):
        write_pool(self.cfg, 1)
        self.assertEqual(self.refill(self.summarizer(("短い", 5)), target=1), 1)
        self.assertEqual(self.asked, ["b001", "b001"])
        self.assertEqual(self.history.unavailable_books, {})

    def test_marks_book_unavailable_after_two_failures(self):
        write_pool(self.cfg, 2)
        failing = [(summary_text(), 1), (summary_text(), 1)]
        self.assertEqual(self.refill(self.summarizer(*failing), target=1), 1)
        self.assertEqual(len(self.history.unavailable_books), 1)
        unavailable = next(iter(self.history.unavailable_books))
        self.assertEqual(self.asked, [unavailable, unavailable, books.load_stock(self.cfg)[0]["id"]])
        self.assertIn("ソースが不足", History(self.cfg.history_path).unavailable_books[unavailable]["reason"])

    def test_limits_the_number_of_books_tried(self):
        write_pool(self.cfg, 10)
        failing = [(summary_text(), 0)] * 100
        self.assertEqual(self.refill(self.summarizer(*failing), target=1), 0)
        self.assertEqual(len(self.history.unavailable_books), 3)

    def test_stops_when_pool_is_exhausted(self):
        write_pool(self.cfg, 1)
        self.assertEqual(self.refill(self.summarizer()), 1)

    def test_oldest_summary_comes_first(self):
        write_stock(self.cfg, "b002", "2026-12-02T09:00:00+09:00")
        write_stock(self.cfg, "b001", "2026-12-03T09:00:00+09:00")
        self.assertEqual([s["id"] for s in books.load_stock(self.cfg)], ["b002", "b001"])

    def test_archive_moves_summary_out_of_stock(self):
        write_stock(self.cfg, "b001")
        books.archive_summary(self.cfg, "b001", date(2026, 12, 17))
        self.assertEqual(books.load_stock(self.cfg), [])
        self.assertTrue((self.cfg.posted_summaries_dir / "2026-12-17_b001.json").exists())


class RefillPoolTest(unittest.TestCase):
    def test_appends_new_books_without_duplicates(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = make_config(Path(tmp))
            write_pool(cfg, 2)
            answer = {
                "structured_output": {
                    "books": [
                        {"title": "書籍 1", "author": "重複", "genre": "g"},
                        {"title": "新しい本", "author": "著者", "genre": "g"},
                        {"title": "新しい 本", "author": "空白違いの重複", "genre": "g"},
                    ]
                }
            }
            seen = {}

            def ask(book_cfg, prompt, schema):
                seen["prompt"] = prompt
                return answer

            added = books.refill_pool(cfg, 3, ask=ask)
            self.assertEqual(added, [{"id": "b003", "title": "新しい本", "author": "著者", "genre": "g"}])
            self.assertEqual(len(read_json(cfg.pool_path, None)["books"]), 3)
            self.assertIn("書籍 2", seen["prompt"])


if __name__ == "__main__":
    unittest.main()
