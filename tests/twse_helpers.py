"""證交所測試用的假 transport 與時鐘。"""

from __future__ import annotations

import json
from datetime import datetime

import httpx

from conftest import FIXTURES
from stock_report.config import TAIPEI
from stock_report.data.cache import FileCache
from stock_report.data.throttle import Throttle
from stock_report.data.twse import TwseClient

LISTING = json.loads((FIXTURES / "twse" / "listing.json").read_text(encoding="utf-8"))


def stock_day_payload(code: str, ym: str) -> dict:
    path = FIXTURES / "twse" / f"stock_day_{code}_{ym}.json"
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    # 沒錄到的月份：用 2330 2026-11 的資料改日期，產生一個合法月份；2026-12 只到測試的今天 12-04
    base = json.loads((FIXTURES / "twse" / "stock_day_2330_202611.json").read_text(encoding="utf-8"))
    roc_y, m = int(ym[:4]) - 1911, ym[4:]
    last_day = "04" if ym == "202612" else "28"
    base["data"] = [[f"{roc_y}/{m}/{row[0][-2:]}", *row[1:]] for row in base["data"] if row[0][-2:] <= last_day]
    return base


class FakeTwse:
    """記錄請求並依 URL 回應 fixture。"""

    def __init__(self) -> None:
        self.requests: list[httpx.Request] = []
        self.fail_months: set[str] = set()
        self.fail_all = False
        self.status_override: dict[str, dict] = {}

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.fail_all:
            raise httpx.ConnectError("boom", request=request)
        if request.url.host == "openapi.twse.com.tw":
            return httpx.Response(200, json=LISTING)
        ym = request.url.params["date"][:6]
        if ym in self.fail_months:
            raise httpx.ConnectError("boom", request=request)
        if ym in self.status_override:
            return httpx.Response(200, json=self.status_override[ym])
        return httpx.Response(200, json=stock_day_payload(request.url.params["stockNo"], ym))

    def stock_day_months(self) -> list[str]:
        return [r.url.params["date"][:6] for r in self.requests if r.url.host == "www.twse.com.tw"]


class Clock:
    def __init__(self, dt: datetime) -> None:
        self.dt = dt

    def __call__(self) -> datetime:
        return self.dt


def at(*args) -> datetime:
    return datetime(*args, tzinfo=TAIPEI)


def make_client(tmp_path, fake: FakeTwse, now: datetime) -> tuple[TwseClient, list[float], Clock]:
    sleeps: list[float] = []
    clock = Clock(now)
    http = httpx.Client(transport=httpx.MockTransport(fake.handler))
    throttle = Throttle(clock=lambda: 0.0, sleep=sleeps.append)
    client = TwseClient(http, FileCache(tmp_path, now=clock), throttle, sleep=sleeps.append)
    return client, sleeps, clock
