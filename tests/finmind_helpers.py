"""FinMind 測試用的假 transport。"""

from __future__ import annotations

import json
from datetime import datetime

import httpx

from conftest import FIXTURES
from stock_report.config import TAIPEI
from stock_report.data.cache import FileCache
from stock_report.data.finmind import FinMindClient
from stock_report.data.throttle import Throttle


def load(name: str) -> dict:
    return json.loads((FIXTURES / "finmind" / name).read_text(encoding="utf-8"))


def fixture_for(dataset: str, code: str) -> dict:
    """優先用該代號錄製的 fixture；沒有時依序退回 2330、2408 的 fixture。"""
    for c in (code, "2330", "2408"):
        path = FIXTURES / "finmind" / f"{dataset}_{c}.json"
        if path.exists():
            return json.loads(path.read_text(encoding="utf-8"))
    raise FileNotFoundError(f"沒有 {dataset} 的 fixture")


class FakeFinMind:
    def __init__(self) -> None:
        self.requests: list[httpx.Request] = []
        self.override: dict[str, tuple[int, dict]] = {}

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        dataset = request.url.params["dataset"]
        if dataset in self.override:
            status, body = self.override[dataset]
            return httpx.Response(status, json=body)
        return httpx.Response(200, json=fixture_for(dataset, request.url.params.get("data_id", "2330")))

    def datasets(self) -> list[str]:
        return [r.url.params["dataset"] for r in self.requests]


def error(name: str) -> tuple[int, dict]:
    d = load(name)
    return d["http_status"], d["body"]


def make_client(tmp_path, fake: FakeFinMind, token: str | None = None, now: datetime | None = None) -> FinMindClient:
    now = now or datetime(2026, 12, 4, 22, tzinfo=TAIPEI)
    http = httpx.Client(transport=httpx.MockTransport(fake.handler))
    return FinMindClient(
        http, FileCache(tmp_path, now=lambda: now), Throttle(clock=lambda: 0.0, sleep=lambda s: None), token, sleep=lambda s: None
    )
