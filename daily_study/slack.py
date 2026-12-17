from __future__ import annotations

import json
import logging
import time
import urllib.error
import urllib.request
from collections.abc import Callable

log = logging.getLogger(__name__)

RETRIES = 2
RETRY_WAIT = 10.0


class SlackError(Exception):
    pass


def post(
    url: str,
    payload: dict[str, str],
    *,
    opener: Callable = urllib.request.urlopen,
    sleep: Callable[[float], None] = time.sleep,
) -> None:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    last_error = ""
    for attempt in range(RETRIES + 1):
        request = urllib.request.Request(
            url, data=body, headers={"Content-Type": "application/json"}, method="POST"
        )
        try:
            with opener(request, timeout=30) as response:
                text = response.read().decode("utf-8", errors="replace")
            try:
                ok = json.loads(text).get("ok") is True
            except (ValueError, AttributeError):
                ok = False
            if ok:
                return
            raise SlackError(f"Slack が成功を返しませんでした: {text[:200]}")
        except urllib.error.HTTPError as e:
            detail = e.read().decode("utf-8", errors="replace")[:200]
            e.close()
            if e.code < 500:
                raise SlackError(f"HTTP {e.code}: {detail}") from e
            last_error = f"HTTP {e.code}: {detail}"
        except OSError as e:
            last_error = str(e)
        if attempt < RETRIES:
            log.warning("Slack への送信に失敗（%s）。%d 秒後に再送します", last_error, RETRY_WAIT)
            sleep(RETRY_WAIT)
    raise SlackError(f"再送しても送信できませんでした: {last_error}")
