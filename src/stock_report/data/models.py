"""資料取得結果的共用結構。"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from enum import Enum

import pandas as pd


class DatasetStatus(Enum):
    OK = "ok"
    UNAVAILABLE_PERMISSION = "unavailable_permission"
    UNAVAILABLE_QUOTA = "unavailable_quota"
    UNAVAILABLE_ERROR = "unavailable_error"


_REASONS = {
    DatasetStatus.UNAVAILABLE_PERMISSION: "FinMind 方案權限不足",
    DatasetStatus.UNAVAILABLE_QUOTA: "FinMind 請求額度已用完",
}


def success_text(from_cache: bool, fetched_at: datetime | None = None, stale_reason: str | None = None) -> str:
    if stale_reason:
        when = fetched_at.strftime("%Y-%m-%d %H:%M") if fetched_at else "不明"
        return f"成功（使用過期快取，取得時間 {when}；本次更新失敗：{stale_reason}）"
    return "成功（來自快取）" if from_cache else "成功（來自網路）"


@dataclass
class SourceMeta:
    """每個資料集的來源中繼資料，供報告標註。"""

    source: str
    start_date: date | None = None
    end_date: date | None = None
    latest_date: date | None = None
    fetched_at: datetime | None = None
    from_cache: bool = False
    error_message: str | None = None
    # 本次更新失敗、改用過期快取時的失敗原因
    stale_reason: str | None = None
    # 供報告標註的補充說明，例如「2026-05 查無成交資料」
    notes: list[str] = field(default_factory=list)


@dataclass
class DatasetResult:
    name: str
    status: DatasetStatus
    meta: SourceMeta
    frame: pd.DataFrame = field(default_factory=pd.DataFrame)

    @property
    def ok(self) -> bool:
        return self.status is DatasetStatus.OK

    @property
    def reason(self) -> str | None:
        """無法取得時的原因文字；成功時為 None。"""
        if self.ok:
            return None
        if self.status in _REASONS:
            return _REASONS[self.status]
        return self.meta.error_message or "取得失敗"

    @property
    def status_text(self) -> str:
        if self.ok:
            return success_text(self.meta.from_cache, self.meta.fetched_at, self.meta.stale_reason)
        return f"無法取得：{self.reason}"

    @classmethod
    def unavailable(
        cls, name: str, status: DatasetStatus, source: str, message: str | None = None
    ) -> DatasetResult:
        return cls(name=name, status=status, meta=SourceMeta(source=source, error_message=message))
