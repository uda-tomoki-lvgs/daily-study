import json
import unittest
import urllib.error

from daily_study.slack import SlackError, post

from .test_speakerdeck import FakeResponse

URL = "https://hooks.example.com/triggers/x"


class PostTest(unittest.TestCase):
    def send(self, outcomes):
        self.requests = []
        self.sleeps = []

        def opener(request, timeout):
            self.requests.append(request)
            outcome = outcomes.pop(0)
            if isinstance(outcome, Exception):
                raise outcome
            return FakeResponse(outcome.encode())

        post(URL, {"book_title": "本"}, opener=opener, sleep=self.sleeps.append)

    def server_error(self):
        return urllib.error.HTTPError(URL, 503, "Unavailable", None, FakeResponse(b"busy"))

    def test_sends_json(self):
        self.send(['{"ok":true}'])
        request = self.requests[0]
        self.assertEqual(request.get_method(), "POST")
        self.assertEqual(request.get_header("Content-type"), "application/json")
        self.assertEqual(json.loads(request.data.decode("utf-8")), {"book_title": "本"})

    def test_response_without_ok_is_an_error(self):
        with self.assertRaises(SlackError):
            self.send(['{"ok":false,"error":"invalid"}'])
        self.assertEqual(len(self.requests), 1)

    def test_retries_server_errors_then_succeeds(self):
        self.send([self.server_error(), urllib.error.URLError("down"), '{"ok":true}'])
        self.assertEqual(len(self.requests), 3)
        self.assertEqual(self.sleeps, [10.0, 10.0])

    def test_gives_up_after_two_retries(self):
        with self.assertRaises(SlackError):
            self.send([self.server_error(), self.server_error(), self.server_error()])
        self.assertEqual(len(self.requests), 3)

    def test_does_not_retry_client_errors(self):
        error = urllib.error.HTTPError(URL, 400, "Bad Request", None, FakeResponse(b"invalid_payload"))
        with self.assertRaises(SlackError):
            self.send([error])
        self.assertEqual(len(self.requests), 1)


if __name__ == "__main__":
    unittest.main()
