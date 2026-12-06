"""共用的 HTTP 請求：節流、重試與 debug log。"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from urllib.parse import urlparse

import httpx

from stock_report.config import RETRY_WAITS
from stock_report.data.throttle import Throttle

log = logging.getLogger("stock_report.http")


class RequestFailedError(RuntimeError):
    """重試後仍連線失敗、逾時或 5xx。"""


def send(
    http: httpx.Client,
    throttle: Throttle,
    url: str,
    params: dict | None = None,
    headers: dict | None = None,
    sleep: Callable[[float], None] = time.sleep,
) -> httpx.Response:
    """只對連線錯誤、逾時與 5xx 重試；每次重試都經過節流。其他回應原樣交回。"""
    host = urlparse(url).hostname or ""
    waits = (0.0, *RETRY_WAITS)
    last_error = ""
    for attempt, wait in enumerate(waits):
        if wait:
            sleep(wait)
        throttle.wait(host)
        log.debug("GET %s params=%s attempt=%d", url, params, attempt + 1)
        try:
            resp = http.get(url, params=params, headers=headers)
        except (httpx.TransportError,) as exc:
            last_error = f"連線失敗：{type(exc).__name__}"
            continue
        if resp.status_code >= 500:
            last_error = f"伺服器錯誤：HTTP {resp.status_code}"
            continue
        return resp
    raise RequestFailedError(last_error)
