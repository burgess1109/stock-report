"""本機檔案快取與有效期判斷。

快取保存原始回應；有效期依「取得時間之後是否已經過該資料集的下一個預定更新時間」判斷。
"""

from __future__ import annotations

import json
import os
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Any

from stock_report.config import TAIPEI

# 回傳 True 表示快取仍有效
Policy = Callable[[datetime, datetime], bool]

_SECRET_KEYS = {"token", "authorization"}


def permanent() -> Policy:
    return lambda fetched_at, now: True


def update_at(hour: int, minute: int = 0, weekdays_only: bool = True) -> Policy:
    """在每日（或星期一至五）hh:mm 更新的資料集。國定假日也視為更新點。"""
    at = time(hour, minute)

    def valid(fetched_at: datetime, now: datetime) -> bool:
        if now - fetched_at > timedelta(days=7):
            return False
        day = fetched_at.astimezone(TAIPEI).date()
        last = now.astimezone(TAIPEI).date()
        while day <= last:
            if not weekdays_only or day.weekday() < 5:
                point = datetime.combine(day, at, tzinfo=TAIPEI)
                if fetched_at < point <= now:
                    return False
            day += timedelta(days=1)
        return True

    return valid


def month_policy(year: int, month: int, hour: int = 14, minute: int = 30) -> Policy:
    """某個月份的日成交：月份結束後才取得的永久有效，否則依每日發布時間失效。"""
    next_month = date(year + month // 12, month % 12 + 1, 1)
    month_end = datetime.combine(next_month, time(0), tzinfo=TAIPEI)
    daily = update_at(hour, minute)

    def valid(fetched_at: datetime, now: datetime) -> bool:
        if fetched_at >= month_end:
            return True
        return daily(fetched_at, now)

    return valid


@dataclass
class CacheEntry:
    fetched_at: datetime
    params: dict[str, Any]
    payload: Any


class FileCache:
    def __init__(self, root: Path, now: Callable[[], datetime] | None = None) -> None:
        self.root = Path(root)
        self._now = now or (lambda: datetime.now(TAIPEI))

    def now(self) -> datetime:
        return self._now()

    def _path(self, source: str, dataset: str, key: str) -> Path:
        return self.root / source / dataset / f"{key}.json"

    def get(self, source: str, dataset: str, key: str, policy: Policy) -> CacheEntry | None:
        path = self._path(source, dataset, key)
        if not path.exists():
            return None
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            entry = CacheEntry(
                fetched_at=datetime.fromisoformat(raw["fetched_at"]),
                params=dict(raw.get("params") or {}),
                payload=raw["payload"],
            )
        except (ValueError, KeyError, TypeError, AttributeError, OSError):
            return None  # 損壞或形狀不符的快取視為未命中
        if entry.fetched_at.tzinfo is None:
            return None
        entry.fetched_at = entry.fetched_at.astimezone(TAIPEI)  # 舊快取可能以其他時區寫入；顯示與比較一律用 Asia/Taipei
        if not policy(entry.fetched_at, self.now()):
            return None
        return entry

    def put(
        self, source: str, dataset: str, key: str, params: dict[str, Any], payload: Any
    ) -> CacheEntry:
        """只應在成功的回應呼叫。先寫暫存檔再改名，避免中斷時留下半個檔案。"""
        clean = {k: v for k, v in params.items() if k.lower() not in _SECRET_KEYS}
        entry = CacheEntry(fetched_at=self.now().astimezone(TAIPEI), params=clean, payload=payload)
        path = self._path(source, dataset, key)
        path.parent.mkdir(parents=True, exist_ok=True)
        body = json.dumps(
            {"fetched_at": entry.fetched_at.isoformat(), "params": clean, "payload": payload},
            ensure_ascii=False,
        )
        fd, tmp = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(body)
            os.replace(tmp, path)
        except BaseException:
            Path(tmp).unlink(missing_ok=True)
            raise
        return entry
