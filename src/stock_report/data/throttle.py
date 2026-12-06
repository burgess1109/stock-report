"""每個主機各自的最小請求間隔。"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable

from stock_report.config import FINMIND_MIN_INTERVAL, TWSE_MIN_INTERVAL

log = logging.getLogger(__name__)

# 證交所網站與 OpenAPI 共用一個計時器
_HOST_GROUPS = {
    "www.twse.com.tw": "twse",
    "openapi.twse.com.tw": "twse",
    "api.finmindtrade.com": "finmind",
}


class Throttle:
    def __init__(
        self,
        twse_interval: float = TWSE_MIN_INTERVAL,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        if twse_interval < TWSE_MIN_INTERVAL:
            log.warning(
                "證交所請求間隔 %.1f 秒低於下限，已套用下限 %.1f 秒", twse_interval, TWSE_MIN_INTERVAL
            )
            twse_interval = TWSE_MIN_INTERVAL
        self.intervals = {"twse": twse_interval, "finmind": FINMIND_MIN_INTERVAL}
        self._clock = clock
        self._sleep = sleep
        self._last: dict[str, float] = {}

    def wait(self, host: str) -> None:
        """送出請求前呼叫：必要時等待，並記錄本次請求時間。"""
        group = _HOST_GROUPS.get(host, host)
        interval = self.intervals.get(group, 0.0)
        last = self._last.get(group)
        if last is not None:
            remaining = interval - (self._clock() - last)
            if remaining > 0:
                self._sleep(remaining)
        self._last[group] = self._clock()
